"""Phase 10 PostgreSQL migration, indexing, pooling, and backup/restore tests."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import inspect, text

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(BACKEND_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))

import db_backup
from app.core.config import settings
from app.database.session import check_database, get_engine

_DB_STATUS = check_database()
_HAS_PG_DUMP = False
_HAS_PSQL = False
try:
    db_backup.find_pg_binary("pg_dump")
    db_backup.find_pg_binary("pg_restore")
    _HAS_PG_DUMP = True
    db_backup.find_pg_binary("psql")
    _HAS_PSQL = True
except FileNotFoundError:
    pass


def test_engine_uses_production_safe_pool_defaults() -> None:
    engine = get_engine()
    assert engine.pool._pre_ping is True
    assert settings.db_pool_size >= 1
    assert settings.db_max_overflow >= 0
    assert settings.db_pool_recycle >= 30


@pytest.mark.skipif(not _DB_STATUS.connected, reason="PostgreSQL is unavailable")
def test_phase10_query_indexes_present_in_database() -> None:
    inspector = inspect(get_engine())
    complaint_indexes = {idx["name"] for idx in inspector.get_indexes("complaints")}
    escalation_indexes = {
        idx["name"] for idx in inspector.get_indexes("escalation_records")
    }
    feedback_indexes = {
        idx["name"] for idx in inspector.get_indexes("complaint_feedback")
    }

    assert "ix_complaints_status_reported" in complaint_indexes
    assert "ix_complaints_citizen_reported" in complaint_indexes
    assert "ix_complaints_department" in complaint_indexes
    assert "ix_escalations_status_created" in escalation_indexes
    assert "ix_complaint_feedback_citizen" in feedback_indexes


@pytest.mark.skipif(not _DB_STATUS.connected, reason="PostgreSQL is unavailable")
def test_clean_schema_alembic_upgrade_and_downgrade_cycle() -> None:
    schema_name = "_phase10_mig_verify"
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA {schema_name}"))

    env = os.environ.copy()
    env.pop("DEBUG", None)
    env["PGOPTIONS"] = f"-c search_path={schema_name}"

    try:
        up = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert (
            "1c2d3e4f5a6b" in up.stdout
            or "Running upgrade" in up.stderr
            or up.returncode == 0
        )

        with engine.connect() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = :schema"
                    ),
                    {"schema": schema_name},
                )
            }
        assert {
            "alembic_version",
            "complaints",
            "complaint_evidence",
            "complaint_feedback",
            "complaint_status_history",
            "escalation_records",
            "users",
        }.issubset(tables)

        # Verify rollback one step and forward re-upgrade succeed cleanly
        subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade", "9a4c2d8f1b01"],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE"))


@pytest.mark.skipif(
    not (_DB_STATUS.connected and _HAS_PG_DUMP),
    reason="PostgreSQL or pg_dump/pg_restore is unavailable",
)
def test_database_backup_verify_and_checksum_tamper_detection(tmp_path: Path) -> None:
    dump_path, sha_path = db_backup.create_backup(tmp_path)
    assert dump_path.is_file() and dump_path.stat().st_size > 0
    assert sha_path.is_file()

    toc_count = db_backup.verify_backup(dump_path)
    assert toc_count > 10

    # Tampering with dump bytes must invalidate verification before restore runs
    raw = bytearray(dump_path.read_bytes())
    raw[-1] ^= 0xFF
    dump_path.write_bytes(bytes(raw))
    with pytest.raises(ValueError, match="Checksum mismatch"):
        db_backup.verify_backup(dump_path)


@pytest.mark.skipif(
    not (_DB_STATUS.connected and _HAS_PG_DUMP and _HAS_PSQL),
    reason="PostgreSQL or pg_dump/pg_restore/psql is unavailable",
)
def test_database_restore_into_disposable_schema(tmp_path: Path) -> None:
    """Restore a real pg_dump custom archive into an isolated schema and verify counts."""
    dump_path, _ = db_backup.create_backup(tmp_path)
    pg_restore = db_backup.find_pg_binary("pg_restore")
    psql = db_backup.find_pg_binary("psql")

    raw_sql = subprocess.check_output(
        [pg_restore, "--no-owner", "--no-privileges", "-f", "-", str(dump_path)],
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    schema_name = "_phase10_restore_verify"
    filtered_lines = [
        line.replace("public.", f"{schema_name}.")
        for line in raw_sql.splitlines()
        if not (
            line.startswith(("CREATE EXTENSION", "COMMENT ON EXTENSION"))
            or "pg_catalog.set_config('search_path'" in line
        )
    ]
    restore_sql_path = tmp_path / "disposable_restore.sql"
    restore_sql_path.write_text(
        f"SET search_path = {schema_name}, pg_catalog;\n"
        + "\n".join(filtered_lines)
        + "\n",
        encoding="utf-8",
    )

    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA {schema_name}"))

    env = os.environ.copy()
    env.pop("DEBUG", None)
    env["PGPASSWORD"] = settings.postgres_password

    try:
        subprocess.run(
            [
                psql,
                "--host",
                settings.postgres_host,
                "--port",
                str(settings.postgres_port),
                "--username",
                settings.postgres_user,
                "--dbname",
                settings.postgres_db,
                "--set",
                "ON_ERROR_STOP=1",
                "--file",
                str(restore_sql_path),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        with engine.connect() as conn:
            live_count = int(
                conn.execute(
                    text("SELECT count(*) FROM public.complaints")
                ).scalar_one()
            )
            restored_count = int(
                conn.execute(
                    text(f"SELECT count(*) FROM {schema_name}.complaints")
                ).scalar_one()
            )
            assert restored_count == live_count
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE"))
