#!/usr/bin/env python3
"""Cross-platform PostgreSQL backup, verification, and restore CLI.

Uses PostgreSQL custom archive format (``-Fc``), passes credentials solely via
child-process environment variables (``PGPASSWORD``), and writes a SHA-256
manifest sidecar so archive corruption is caught before restoration.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402


def find_pg_binary(tool: str) -> str:
    """Locate ``pg_dump`` or ``pg_restore`` on PATH or standard Windows dirs."""
    found = shutil.which(tool)
    if found:
        return found

    if os.name == "nt":
        for version_dir in sorted(Path("C:/Program Files/PostgreSQL").glob("*/bin"), reverse=True):
            candidate = version_dir / f"{tool}.exe"
            if candidate.is_file():
                return str(candidate)

    raise FileNotFoundError(f"PostgreSQL client tool '{tool}' was not found on PATH")


def compute_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pg_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PGPASSWORD"] = settings.postgres_password
    return env


def create_backup(output_dir: Path) -> tuple[Path, Path]:
    pg_dump = find_pg_binary("pg_dump")
    pg_restore = find_pg_binary("pg_restore")
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%SZ")
    dump_path = output_dir / f"{settings.postgres_db}_{stamp}.dump"

    cmd = [
        pg_dump,
        "--host",
        settings.postgres_host,
        "--port",
        str(settings.postgres_port),
        "--username",
        settings.postgres_user,
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--file",
        str(dump_path),
        settings.postgres_db,
    ]
    subprocess.run(cmd, env=_pg_env(), check=True)

    # Validate archive readability before emitting the checksum sidecar.
    subprocess.run(
        [pg_restore, "--list", str(dump_path)],
        stdout=subprocess.DEVNULL,
        check=True,
    )

    digest = compute_sha256(dump_path)
    sha_path = dump_path.with_suffix(".dump.sha256")
    sha_path.write_text(f"{digest}  {dump_path.name}\n", encoding="utf-8")
    return dump_path, sha_path


def verify_backup(dump_path: Path) -> int:
    pg_restore = find_pg_binary("pg_restore")
    sha_path = dump_path.with_suffix(".dump.sha256")
    if sha_path.is_file():
        expected = sha_path.read_text(encoding="utf-8").strip().split()[0]
        actual = compute_sha256(dump_path)
        if expected != actual:
            raise ValueError(f"Checksum mismatch for {dump_path.name}")

    proc = subprocess.run(
        [pg_restore, "--list", str(dump_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    toc_lines = [line for line in proc.stdout.splitlines() if line and not line.startswith(";")]
    return len(toc_lines)


def restore_backup(dump_path: Path, *, target_db: str | None = None) -> None:
    verify_backup(dump_path)
    pg_restore = find_pg_binary("pg_restore")
    db_name = target_db or settings.postgres_db
    cmd = [
        pg_restore,
        "--host",
        settings.postgres_host,
        "--port",
        str(settings.postgres_port),
        "--username",
        settings.postgres_user,
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-privileges",
        "--dbname",
        db_name,
        str(dump_path),
    ]
    subprocess.run(cmd, env=_pg_env(), check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CivicBridge PostgreSQL backup/restore CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_backup = sub.add_parser("backup", help="Create and verify a PostgreSQL custom dump")
    p_backup.add_argument("--out", type=Path, default=BACKEND_DIR / "backups")

    p_verify = sub.add_parser("verify", help="Verify checksum and pg_restore archive TOC")
    p_verify.add_argument("dump_file", type=Path)

    p_restore = sub.add_parser("restore", help="Restore a verified dump archive")
    p_restore.add_argument("dump_file", type=Path)
    p_restore.add_argument("--target-db", default=None)

    args = parser.parse_args(argv)
    if args.command == "backup":
        dump_path, sha_path = create_backup(args.out)
        print(f"Backup created and verified: {dump_path} (sha256: {sha_path})")
        return 0
    if args.command == "verify":
        items = verify_backup(args.dump_file)
        print(f"Archive verified: {args.dump_file} ({items} TOC entries)")
        return 0
    if args.command == "restore":
        restore_backup(args.dump_file, target_db=args.target_db)
        print(f"Restore completed from {args.dump_file}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
