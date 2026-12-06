"""Phase 10 security hardening regression tests."""

from __future__ import annotations

import base64
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.deps import get_optional_user
from app.core.config import Settings, settings
from app.core.rate_limit import (
    SlidingWindowRateLimiter,
    classify_rate_limit_bucket,
    resolve_client_ip,
)
from app.core.storage import resolve_evidence_path
from app.core.uploads import UploadValidationError, validate_image_upload
from app.main import app
from app.models.enums import ComplaintLanguage, UserRole
from app.models.user import User


def _stand_in(role: UserRole) -> User:
    return User(
        id=uuid.uuid4(),
        email=f"{role.value}.phase10@civicbridge.test",
        full_name=f"Phase10 {role.value.title()}",
        password_hash="scrypt$16384$8$1$dummy$dummy",
        role=role,
        preferred_language=ComplaintLanguage.EN,
        is_active=True,
    )


@pytest.fixture()
def role_client() -> Iterator[tuple[TestClient, dict[str, User | None]]]:
    state: dict[str, User | None] = {"user": None}
    app.dependency_overrides[get_optional_user] = lambda: state["user"]
    try:
        with TestClient(app) as client:
            yield client, state
    finally:
        app.dependency_overrides.clear()


def test_security_headers_attached_to_health_and_api(
    role_client: tuple[TestClient, dict[str, User | None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = role_client
    monkeypatch.setattr(settings, "security_hsts_enabled", True)

    health_res = client.get("/health")
    assert health_res.status_code == 200
    assert health_res.headers["x-content-type-options"] == "nosniff"
    assert health_res.headers["x-frame-options"] == "DENY"
    assert health_res.headers["referrer-policy"] == "same-origin"
    assert health_res.headers["x-xss-protection"] == "0"
    assert health_res.headers["cross-origin-opener-policy"] == "same-origin"
    assert health_res.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in health_res.headers["content-security-policy"]
    assert "max-age=31536000" in health_res.headers["strict-transport-security"]


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", "/api/citizen/complaints", None),
        ("POST", "/api/citizen/complaints", {"text": "Water leak on 4th Cross Street"}),
        ("GET", "/api/officer/complaints", None),
        ("GET", "/api/officer/review-queue", None),
        ("GET", "/api/admin/overview", None),
        ("GET", "/api/admin/users", None),
        ("GET", "/api/admin/system-health", None),
        ("POST", "/api/agents/intake", {"text": "Streetlight broken"}),
        ("POST", "/api/v1/workflow/run", {"text": "Drain blocked"}),
        ("POST", "/api/routing/recommend", {"text": "Garbage uncollected"}),
    ],
)
def test_anonymous_caller_rejected_with_401(
    role_client: tuple[TestClient, dict[str, User | None]],
    method: str,
    path: str,
    payload: dict[str, object] | None,
) -> None:
    client, state = role_client
    state["user"] = None
    response = client.request(method, path, json=payload)
    assert response.status_code == 401
    assert response.headers["x-content-type-options"] == "nosniff"


def test_rbac_blocks_citizen_from_officer_and_admin_and_blocks_officer_from_admin(
    role_client: tuple[TestClient, dict[str, User | None]],
) -> None:
    client, state = role_client

    state["user"] = _stand_in(UserRole.CITIZEN)
    assert client.get("/api/officer/complaints").status_code == 403
    assert client.get("/api/officer/review-queue").status_code == 403
    assert client.get("/api/admin/overview").status_code == 403
    assert client.get("/api/admin/users").status_code == 403
    assert (
        client.post(
            "/api/agents/analyze-complaint",
            json={"text": "Broken water pipe near market", "persist": True},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/workflow/run",
            json={"text": "Broken water pipe near market", "persist": True},
        ).status_code
        == 403
    )

    state["user"] = _stand_in(UserRole.OFFICER)
    assert client.get("/api/admin/overview").status_code == 403
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/admin/escalations").status_code == 403
    assert client.get("/api/admin/system-health").status_code == 403


def test_production_settings_reject_insecure_defaults() -> None:
    with pytest.raises(ValueError, match="Refusing to start in production"):
        Settings(_env_file=None, environment="production")

    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        Settings(
            _env_file=None,
            environment="production",
            debug=False,
            session_secret_key="x" * 48,
            postgres_password="strong-prod-db-password",
            auth_citizen_password="strong-citizen-password",
            auth_officer_password="strong-officer-password",
            auth_admin_password="strong-admin-password",
            session_cookie_secure=True,
            cors_origins="*",
        )

    secure_cfg = Settings(
        _env_file=None,
        environment="production",
        debug=False,
        session_secret_key="prod-random-session-key-minimum-32-chars-ok",
        postgres_password="strong-prod-db-password",
        auth_citizen_password="strong-citizen-password",
        auth_officer_password="strong-officer-password",
        auth_admin_password="strong-admin-password",
        session_cookie_secure=True,
        cors_origins="https://civicbridge.example.gov",
    )
    assert secure_cfg.is_production is True
    assert secure_cfg.production_security_issues() == []


def test_health_endpoint_sanitizes_diagnostics_in_production(
    role_client: tuple[TestClient, dict[str, User | None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = role_client
    monkeypatch.setattr(settings, "environment", "production")

    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["ollama"]["models"] == []
    assert body["ollama"]["base_url"] is None
    assert body["database"]["server_version"] is None


def test_sliding_window_rate_limiter_and_proxy_ip_isolation() -> None:
    limiter = SlidingWindowRateLimiter()
    now = 1000.0
    d1 = limiter.check(
        bucket="auth", client_key="10.0.0.1", limit=2, window_seconds=60, now=now
    )
    d2 = limiter.check(
        bucket="auth", client_key="10.0.0.1", limit=2, window_seconds=60, now=now + 1
    )
    d3 = limiter.check(
        bucket="auth", client_key="10.0.0.1", limit=2, window_seconds=60, now=now + 2
    )
    other_ip = limiter.check(
        bucket="auth", client_key="10.0.0.2", limit=2, window_seconds=60, now=now + 2
    )
    after_window = limiter.check(
        bucket="auth", client_key="10.0.0.1", limit=2, window_seconds=60, now=now + 61
    )

    assert d1.allowed and d1.remaining == 1
    assert d2.allowed and d2.remaining == 0
    assert not d3.allowed and d3.reset_after_seconds >= 58
    assert other_ip.allowed
    assert after_window.allowed

    cfg = Settings(_env_file=None)
    assert classify_rate_limit_bucket("POST", "/api/auth/login", cfg) == ("auth", 20)
    assert classify_rate_limit_bucket("POST", "/api/citizen/complaints", cfg) == (
        "ai",
        30,
    )
    assert classify_rate_limit_bucket("GET", "/health", cfg) is None


def test_http_rate_limiting_middleware_returns_429_and_headers(
    role_client: tuple[TestClient, dict[str, User | None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = role_client
    app.state.rate_limiter.reset()
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_apply_to_testclient", True)
    monkeypatch.setattr(settings, "rate_limit_auth_requests", 2)
    monkeypatch.setattr(settings, "rate_limit_window_seconds", 60)

    try:
        r1 = client.post("/api/auth/login", json={"email": "", "password": ""})
        r2 = client.post("/api/auth/login", json={"email": "", "password": ""})
        r3 = client.post("/api/auth/login", json={"email": "", "password": ""})

        assert r1.status_code != 429
        assert r2.status_code != 429
        assert r3.status_code == 429
        assert r3.json()["detail"] == "too many requests; please retry shortly"
        assert int(r3.headers["retry-after"]) >= 1
        assert r3.headers["x-ratelimit-remaining"] == "0"
        assert r3.headers["x-content-type-options"] == "nosniff"
    finally:
        app.state.rate_limiter.reset()


def test_upload_validation_and_evidence_path_traversal_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "evidence_upload_dir", str(tmp_path))

    # Reject mismatched magic bytes masquerading as .png
    with pytest.raises(UploadValidationError):
        validate_image_upload(
            "fake.png", b"%PDF-1.7\nmalicious", declared_type="image/png"
        )

    # Reject path traversal keys when resolving evidence on disk
    secret_outside = tmp_path.parent / "outside.txt"
    secret_outside.write_text("secret", encoding="utf-8")
    assert resolve_evidence_path("../outside.txt") is None
    assert resolve_evidence_path("..\\outside.txt") is None
    assert resolve_evidence_path("/etc/passwd") is None


def test_proxy_header_ip_ignored_unless_explicitly_trusted() -> None:
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/auth/me",
        "headers": [(b"x-forwarded-for", b"203.0.113.9, 10.0.0.5")],
        "client": ("172.18.0.10", 54321),
    }
    req = Request(scope)
    assert resolve_client_ip(req, trust_proxy_headers=False) == "172.18.0.10"
    assert resolve_client_ip(req, trust_proxy_headers=True) == "203.0.113.9"


def test_auth_me_never_exposes_secret_fields(
    role_client: tuple[TestClient, dict[str, User | None]],
) -> None:
    client, state = role_client
    state["user"] = _stand_in(UserRole.ADMIN)
    res = client.get("/api/auth/me")
    assert res.status_code == 200
    body = res.json()
    assert "password_hash" not in body
    assert "session_secret_key" not in body
    # Ensure base64/text search cannot leak credentials
    assert base64.b64encode(b"civicbridge").decode() not in res.text
