"""Phase 9 end-to-end backend tests for citizen, officer, evidence, and admin workflows."""

from __future__ import annotations

import base64
import hashlib
import sys
import uuid
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.agents.pipeline import ComplaintPipeline
from app.agents.workflow import ComplaintWorkflow, WorkflowDependencies, build_checkpointer
from app.api.deps import get_optional_user
from app.core.config import settings
from app.core.lifecycle import validate_status_transition
from app.core.storage import resolve_evidence_path, save_evidence_bytes
from app.core.uploads import validate_image_upload
from app.database.session import check_database, get_session_factory
from app.main import app
from app.models.agent_execution_log import AgentExecutionLog
from app.models.complaint import Complaint
from app.models.department import Department
from app.models.enums import ComplaintStatus, UserRole
from app.models.officer import Officer
from app.models.service_guideline import ServiceGuideline
from app.models.user import User

_database_status = check_database()
requires_database = pytest.mark.skipif(
    not _database_status.connected,
    reason="PostgreSQL not reachable; run `python -m app.cli health` first",
)


def _deterministic_workflow() -> ComplaintWorkflow:
    pipeline = ComplaintPipeline.build(settings=settings, use_llm=False)
    deps = WorkflowDependencies.build(settings=settings, pipeline=pipeline)
    return ComplaintWorkflow(deps=deps, checkpointer=build_checkpointer())


def _png_bytes() -> bytes:
    img = np.zeros((48, 64, 3), dtype=np.uint8)
    img[:, :] = (40, 120, 210)
    ok, encoded = cv2.imencode(".png", img)
    assert ok
    return encoded.tobytes()


def _purge_complaint(complaint_id: uuid.UUID) -> None:
    if not _database_status.connected:
        return
    session = get_session_factory()()
    try:
        session.execute(
            delete(AgentExecutionLog).where(AgentExecutionLog.complaint_id == complaint_id)
        )
        session.execute(delete(Complaint).where(Complaint.id == complaint_id))
        session.commit()
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Unit tests (no database required)
# ---------------------------------------------------------------------------


def test_storage_saves_uuid_filename_and_blocks_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "evidence_upload_dir", str(tmp_path))
    raw = _png_bytes()
    validated = validate_image_upload("street photo.png", raw, declared_type="image/png")
    complaint_id = uuid.uuid4()

    stored = save_evidence_bytes(complaint_id, validated)

    assert stored.sha256_digest == hashlib.sha256(raw).hexdigest()
    assert stored.storage_path.startswith(f"{complaint_id}/")
    assert stored.storage_path.endswith(".png")
    assert "street photo" not in stored.storage_path

    resolved = resolve_evidence_path(stored.storage_path)
    assert resolved is not None and resolved.read_bytes() == raw

    assert resolve_evidence_path("../secrets.txt") is None
    assert resolve_evidence_path("/etc/passwd") is None
    assert resolve_evidence_path("C:\\Windows\\System32\\drivers\\etc\\hosts") is None


def test_lifecycle_transition_matrix_enforces_valid_paths() -> None:
    validate_status_transition(ComplaintStatus.SUBMITTED, ComplaintStatus.UNDER_REVIEW)
    validate_status_transition(ComplaintStatus.IN_PROGRESS, ComplaintStatus.RESOLVED)
    validate_status_transition(ComplaintStatus.RESOLVED, ComplaintStatus.CLOSED)

    with pytest.raises(ValueError):
        validate_status_transition(ComplaintStatus.SUBMITTED, ComplaintStatus.SUBMITTED)
    with pytest.raises(ValueError):
        validate_status_transition(ComplaintStatus.CLOSED, ComplaintStatus.IN_PROGRESS)
    with pytest.raises(ValueError):
        validate_status_transition(ComplaintStatus.REJECTED, ComplaintStatus.RESOLVED)


# ---------------------------------------------------------------------------
# Citizen, Officer, Evidence & Lifecycle integration tests
# ---------------------------------------------------------------------------


@requires_database
def test_full_citizen_officer_lifecycle_evidence_clarify_and_feedback(
    citizen_user: User,
    officer_user: User,
    admin_user: User,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "evidence_upload_dir", str(tmp_path))
    workflow = _deterministic_workflow()
    monkeypatch.setattr("app.api.citizens.get_workflow", lambda: workflow)
    client = TestClient(app)

    raw_png = _png_bytes()
    b64_png = base64.b64encode(raw_png).decode("ascii")
    created_id: uuid.UUID | None = None

    app.dependency_overrides[get_optional_user] = lambda: citizen_user
    try:
        # 1. Submit with title and evidence photo
        submit = client.post(
            "/api/citizen/complaints",
            json={
                "title": "Burst water main near Ward 8 market",
                "text": "Water pipe leaked heavily near the Ward 8 vegetable market since 3 days ago.",
                "ward": "Ward 8",
                "location_text": "Market Square",
                "request_id": f"p9-{uuid.uuid4().hex[:10]}",
                "evidence": [
                    {
                        "file_name": "leak.png",
                        "content_base64": b64_png,
                        "content_type": "image/png",
                    }
                ],
            },
        )
        assert submit.status_code == 201, submit.text
        sub_body = submit.json()
        created_id = uuid.UUID(sub_body["complaint"]["complaint_id"])
        ref_id = sub_body["complaint"]["reference_id"]
        assert sub_body["complaint"]["title"] == "Burst water main near Ward 8 market"

        # 2. Citizen stats and filtered listing
        stats = client.get("/api/citizen/stats")
        assert stats.status_code == 200
        assert stats.json()["total"] >= 1
        assert stats.json()["open_count"] >= 1

        filtered = client.get(
            "/api/citizen/complaints",
            params={"search": "Burst water main", "status": sub_body["complaint"]["status"]},
        )
        assert filtered.status_code == 200
        assert any(item["reference_id"] == ref_id for item in filtered.json()["items"])

        # 3. Post-submit evidence upload and file preview
        extra = client.post(
            f"/api/citizen/complaints/{ref_id}/evidence",
            json={
                "file_name": "closeup.png",
                "content_base64": b64_png,
                "content_type": "image/png",
            },
        )
        assert extra.status_code == 201, extra.text
        ev_id = extra.json()["evidence"]["evidence_id"]
        assert extra.json()["evidence"]["file_available"] is True

        dl = client.get(f"/api/evidence/{ev_id}/file")
        assert dl.status_code == 200
        assert dl.content == raw_png

        # Another citizen must receive 404 on the file download
        other_citizen = User(
            id=uuid.uuid4(),
            email="other@civicbridge.prototype",
            full_name="Other Citizen",
            password_hash="x",
            role=UserRole.CITIZEN,
            is_active=True,
        )
        app.dependency_overrides[get_optional_user] = lambda: other_citizen
        assert client.get(f"/api/evidence/{ev_id}/file").status_code == 404

        # Pre-resolution feedback is rejected with 409
        app.dependency_overrides[get_optional_user] = lambda: citizen_user
        early_fb = client.post(
            f"/api/citizen/complaints/{ref_id}/feedback",
            json={"rating": 5, "comment": "Too early"},
        )
        assert early_fb.status_code == 409

        # 4. Officer requests clarification
        app.dependency_overrides[get_optional_user] = lambda: officer_user
        ask = client.post(
            f"/api/officer/complaints/{created_id}/status",
            json={
                "target_status": "awaiting_clarification",
                "reason": "Need gate landmark",
                "clarification_question": "Which entrance gate is closest to the leak?",
            },
        )
        assert ask.status_code == 200, ask.text
        assert ask.json()["status"] == "awaiting_clarification"

        # 5. Citizen replies to clarification -> moves to under_review
        app.dependency_overrides[get_optional_user] = lambda: citizen_user
        reply = client.post(
            f"/api/citizen/complaints/{ref_id}/clarify",
            json={"response_text": "North entrance opposite the bus bay."},
        )
        assert reply.status_code == 200, reply.text
        assert reply.json()["complaint"]["status"] == "under_review"
        assert reply.json()["clarification_response"] == "North entrance opposite the bus bay."

        # 6. Officer reviews evidence manually, checks department list, overrides routing, escalates & resolves
        app.dependency_overrides[get_optional_user] = lambda: officer_user
        ev_review = client.patch(
            f"/api/officer/complaints/{created_id}/evidence/{ev_id}",
            json={
                "verification_status": "verified_relevant",
                "verification_notes": "Leak confirmed",
            },
        )
        assert ev_review.status_code == 200, ev_review.text
        assert ev_review.json()["verification_status"] == "verified_relevant"
        assert ev_review.json()["requires_manual_review"] is False

        # Manual routing override without reason -> 422
        bad_reassign = client.post(
            f"/api/complaints/{created_id}/routing/decision",
            json={"decision": "reassign", "department_code": "RIM", "reason": "   "},
        )
        assert bad_reassign.status_code == 422

        # Valid manual routing reassignment with officer lookup
        depts = client.get("/api/officer/departments").json()["items"]
        target_dept = next((d for d in depts if d["is_active"]), None)
        assert target_dept is not None
        first_officer_id = (
            target_dept["officers"][0]["officer_id"] if target_dept["officers"] else None
        )
        reassign = client.post(
            f"/api/complaints/{created_id}/routing/decision",
            json={
                "decision": "reassign",
                "department_code": target_dept["code"],
                "officer_id": first_officer_id,
                "reason": "Joint inspection team covers this junction",
            },
        )
        assert reassign.status_code == 200, reassign.text
        assert reassign.json()["approval_status"] == "reassigned"
        assert reassign.json()["assigned"] is True

        # Escalation creation & admin decision
        esc_create = client.post(
            f"/api/officer/complaints/{created_id}/escalations",
            json={
                "level": 1,
                "reason": "High pressure main rupture",
                "escalated_to_department_code": target_dept["code"],
            },
        )
        assert esc_create.status_code == 201, esc_create.text
        esc_id = esc_create.json()["escalation_id"]

        app.dependency_overrides[get_optional_user] = lambda: admin_user
        esc_exec = client.post(
            f"/api/admin/escalations/{esc_id}/decision",
            json={"decision": "execute", "reason": "Prioritized emergency crew"},
        )
        assert esc_exec.status_code == 200, esc_exec.text
        assert esc_exec.json()["status"] == "executed"

        # Officer resolves with resolution proof image, then closes
        app.dependency_overrides[get_optional_user] = lambda: officer_user
        resolved = client.post(
            f"/api/officer/complaints/{created_id}/status",
            json={
                "target_status": "resolved",
                "reason": "Valve replaced and tested",
                "resolution_notes": "Replaced broken 4-inch coupling and restored water supply.",
                "resolution_evidence": {
                    "file_name": "fixed.png",
                    "content_base64": b64_png,
                    "content_type": "image/png",
                },
            },
        )
        assert resolved.status_code == 200, resolved.text
        assert resolved.json()["status"] == "resolved"
        assert resolved.json()["resolution_evidence_id"] is not None

        # 7. Citizen submits satisfaction feedback (and duplicate is rejected with 409)
        app.dependency_overrides[get_optional_user] = lambda: citizen_user
        fb = client.post(
            f"/api/citizen/complaints/{ref_id}/feedback",
            json={"rating": 5, "comment": "Fixed quickly!", "would_reopen": False},
        )
        assert fb.status_code == 201, fb.text
        assert (
            client.post(
                f"/api/citizen/complaints/{ref_id}/feedback",
                json={"rating": 4},
            ).status_code
            == 409
        )

        # Officer closes complaint and sees feedback + resolution notes in detail
        app.dependency_overrides[get_optional_user] = lambda: officer_user
        closed = client.post(
            f"/api/officer/complaints/{created_id}/status",
            json={"target_status": "closed", "reason": "Citizen confirmed resolution"},
        )
        assert closed.status_code == 200
        detail = client.get(f"/api/officer/complaints/{created_id}").json()
        assert detail["resolution_notes"].startswith("Replaced broken")
        assert detail["feedback"]["rating"] == 5
        assert any(ev["evidence_kind"] == "resolution" for ev in detail["evidence"])
    finally:
        app.dependency_overrides.pop(get_optional_user, None)
        if created_id is not None:
            _purge_complaint(created_id)


# ---------------------------------------------------------------------------
# Admin RBAC & control-plane CRUD tests
# ---------------------------------------------------------------------------


def test_admin_endpoints_enforce_strict_rbac(
    anonymous_client: TestClient,
    citizen_user: User,
    officer_user: User,
) -> None:
    admin_paths = [
        ("GET", "/api/admin/overview"),
        ("GET", "/api/admin/users"),
        ("GET", "/api/admin/departments"),
        ("GET", "/api/admin/officers"),
        ("GET", "/api/admin/guidelines"),
        ("GET", "/api/admin/escalations"),
        ("GET", "/api/admin/agent-logs"),
        ("GET", "/api/admin/system-health"),
    ]
    for method, path in admin_paths:
        assert anonymous_client.request(method, path).status_code == 401

    client = TestClient(app)
    for non_admin in (citizen_user, officer_user):
        app.dependency_overrides[get_optional_user] = lambda u=non_admin: u
        try:
            for method, path in admin_paths:
                assert client.request(method, path).status_code == 403
        finally:
            app.dependency_overrides.pop(get_optional_user, None)


@requires_database
def test_admin_crud_and_safety_guards(admin_user: User) -> None:
    client = TestClient(app)
    app.dependency_overrides[get_optional_user] = lambda: admin_user

    created_user_id: uuid.UUID | None = None
    created_dept_id: uuid.UUID | None = None
    created_guide_id: uuid.UUID | None = None
    dept_code = f"T{uuid.uuid4().hex[:5].upper()}"
    guide_code = f"G-{uuid.uuid4().hex[:6].upper()}"
    temp_email = f"p9admin.{uuid.uuid4().hex[:8]}@civicbridge.prototype"

    try:
        # 1. Overview & sanitized health check (must never contain secret keys/passwords)
        ov = client.get("/api/admin/overview")
        assert ov.status_code == 200
        assert ov.json()["total_departments"] >= 1

        health = client.get("/api/admin/system-health")
        assert health.status_code == 200
        hbody = health.json()
        assert "***" in hbody["database_url_masked"]
        assert settings.postgres_password not in str(hbody)
        assert settings.session_secret_key not in str(hbody)

        # 2. Admin self-deactivation and last-admin protection
        self_off = client.patch(
            f"/api/admin/users/{admin_user.id}",
            json={"is_active": False},
        )
        assert self_off.status_code == 409

        # 3. Create user + update user
        u_res = client.post(
            "/api/admin/users",
            json={
                "email": temp_email,
                "full_name": "Phase 9 Temp",
                "password": "temp-password-123",
                "role": "citizen",
            },
        )
        assert u_res.status_code == 201, u_res.text
        created_user_id = uuid.UUID(u_res.json()["user_id"])
        assert "password_hash" not in u_res.json()

        u_upd = client.patch(
            f"/api/admin/users/{created_user_id}",
            json={"is_active": False},
        )
        assert u_upd.status_code == 200
        assert u_upd.json()["is_active"] is False

        # 4. Create department + guideline + update SLA
        d_res = client.post(
            "/api/admin/departments",
            json={"code": dept_code, "name": "Temp Test Dept", "category": "road_maintenance"},
        )
        assert d_res.status_code == 201, d_res.text
        created_dept_id = uuid.UUID(d_res.json()["department_id"])

        g_res = client.post(
            "/api/admin/guidelines",
            json={
                "department_id": str(created_dept_id),
                "category": "road_maintenance",
                "code": guide_code,
                "title": "Temp SLA Guide",
                "sla_hours": 24,
            },
        )
        assert g_res.status_code == 201, g_res.text
        created_guide_id = uuid.UUID(g_res.json()["guideline_id"])
        assert g_res.json()["is_verified"] is False

        g_upd = client.patch(
            f"/api/admin/guidelines/{created_guide_id}",
            json={"sla_hours": 36},
        )
        assert g_upd.status_code == 200
        assert g_upd.json()["sla_hours"] == 36
    finally:
        app.dependency_overrides.pop(get_optional_user, None)
        session = get_session_factory()()
        try:
            if created_guide_id is not None:
                session.execute(
                    delete(ServiceGuideline).where(ServiceGuideline.id == created_guide_id)
                )
            if created_dept_id is not None:
                session.execute(delete(Officer).where(Officer.department_id == created_dept_id))
                session.execute(delete(Department).where(Department.id == created_dept_id))
            if created_user_id is not None:
                session.execute(delete(User).where(User.id == created_user_id))
            session.commit()
        finally:
            session.close()
