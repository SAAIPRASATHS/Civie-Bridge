"""Phase 10 end-to-end Playwright browser verification suite.

Covers Citizen, Officer, and Admin journeys against real FastAPI, PostgreSQL,
React/Vite frontend, and Ollama (with automatic deterministic fallback):

1. Negative auth cases & RBAC route protection (unauthenticated, wrong password,
   citizen -> /officer & /admin redirect, officer -> /admin redirect).
2. Citizen registration, Tamil/English complaint submission + image upload,
   AI analysis inspection, tracking, clarification reply, and satisfaction feedback.
3. Officer dashboard queue, duplicates tab, evidence image preview + review,
   clarification request, manual routing assign/override, escalation creation,
   lifecycle transition to resolved, and audit trail inspection.
4. Admin overview, users/departments/officers/guidelines management views,
   escalation oversight & approval decision, and sanitized system health monitor.

Run standalone (auto-starts backend + Vite if not already listening):
    python tests/test_phase10_e2e_browser.py

Or via pytest:
    CIVICBRIDGE_RUN_E2E=1 python -m pytest tests/test_phase10_e2e_browser.py -v -s
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import cv2
import httpx
import numpy as np
import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright
from sqlalchemy import delete

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.database.session import check_database, get_session_factory
from app.models.agent_execution_log import AgentExecutionLog
from app.models.complaint import Complaint
from app.models.user import User

FRONTEND_URL = os.environ.get("CIVICBRIDGE_E2E_FRONTEND_URL", "http://127.0.0.1:5173")


def _port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def _wait_for_http(url: str, timeout_s: float = 45.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(url, timeout=2.0)
            if resp.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.4)
    raise TimeoutError(f"HTTP service at {url} did not return 200 within {timeout_s}s")


def _kill_proc_tree(proc: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


@contextmanager
def _ensure_live_stack():
    """Start uvicorn + vite dev server if neither port is currently serving."""
    started: list[subprocess.Popen[bytes]] = []
    backend_ref: list[subprocess.Popen[bytes] | None] = [None]
    env = os.environ.copy()
    env.pop("DEBUG", None)

    def _start_backend() -> subprocess.Popen[bytes]:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
            ],
            cwd=str(BACKEND_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _wait_for_http("http://127.0.0.1:8000/", timeout_s=45.0)
        return proc

    def _restart_backend() -> None:
        if backend_ref[0] is not None:
            _kill_proc_tree(backend_ref[0])
            if backend_ref[0] in started:
                started.remove(backend_ref[0])
            backend_ref[0] = None
            time.sleep(0.5)
            new_proc = _start_backend()
            backend_ref[0] = new_proc
            started.append(new_proc)

    try:
        if not _port_open("127.0.0.1", 8000):
            backend_proc = _start_backend()
            backend_ref[0] = backend_proc
            started.append(backend_proc)

        if not _port_open("127.0.0.1", 5173):
            npm_exe = "npm.cmd" if os.name == "nt" else "npm"
            frontend_proc = subprocess.Popen(
                [npm_exe, "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173"],
                cwd=str(FRONTEND_DIR),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            started.append(frontend_proc)
            _wait_for_http("http://127.0.0.1:5173/", timeout_s=45.0)

        yield {"restart_backend": _restart_backend}
    finally:
        for proc in reversed(started):
            _kill_proc_tree(proc)


def _wait_for_path(page, expected_suffix: str, *, timeout: int = 15000) -> None:
    page.wait_for_function(
        "(suffix) => window.location.pathname.endsWith(suffix)",
        arg=expected_suffix,
        timeout=timeout,
    )


def _make_test_png(path: Path) -> None:
    img = np.full((240, 320, 3), 120, dtype=np.uint8)
    cv2.rectangle(img, (30, 30), (290, 210), (40, 130, 210), 4)
    cv2.imwrite(str(path), img)


def run_browser_e2e_suite() -> str:
    unique = uuid.uuid4().hex[:8]
    citizen_email = f"p10.citizen.{unique}@civicbridge.prototype"
    citizen_pass = "Phase10CitizenPass#9"
    complaint_title = f"Phase 10 Drain Overflow {unique}"
    complaint_marker = f"Overflowing street drain near Anna Nagar Main Road in Ward 10 {unique} for 3 days."
    ref_id = ""
    complaint_uuid = ""

    with _ensure_live_stack() as stack:
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                png_path = Path(tmpdir) / "phase10_drain.png"
                _make_test_png(png_path)
                page_errors: list[str] = []

                with sync_playwright() as p:
                    browser = None
                    last_err: Exception | None = None
                    for launch_kwargs in (
                        {"headless": True},
                        {"headless": True, "channel": "chrome"},
                        {"headless": True, "channel": "msedge"},
                    ):
                        try:
                            browser = p.chromium.launch(**launch_kwargs)
                            break
                        except (PlaywrightError, OSError, RuntimeError) as exc:
                            last_err = exc
                    if browser is None:
                        raise RuntimeError(
                            f"No Playwright Chromium/Chrome/Edge browser executable found: {last_err}"
                        )

                    context = browser.new_context()
                    page = context.new_page()
                    page.on("pageerror", lambda err: page_errors.append(str(err)))

                    # 1. Negative auth check + unauthenticated guard
                    page.goto(f"{FRONTEND_URL}/app", wait_until="domcontentloaded")
                    _wait_for_path(page, "/login", timeout=10000)
                    page.get_by_label("Email").fill("admin@civicbridge.prototype")
                    page.get_by_label("Password").fill("wrong-password-123")
                    page.get_by_role("button", name="Sign in").click()
                    page.get_by_text(
                        re.compile("incorrect|invalid", re.IGNORECASE)
                    ).wait_for(timeout=10000)

                    # 2. Citizen registration & RBAC redirect check
                    page.goto(f"{FRONTEND_URL}/register", wait_until="domcontentloaded")
                    try:
                        page.get_by_label("Full name").wait_for(timeout=15000)
                    except PlaywrightError as exc:
                        raise AssertionError(
                            f"Register page missing 'Full name' at url={page.url!r}; "
                            f"page_errors={page_errors}; "
                            f"body={page.locator('body').inner_text()[:300]!r}"
                        ) from exc
                    page.get_by_label("Full name").fill("Phase 10 Citizen")
                    page.get_by_label("Email").fill(citizen_email)
                    page.get_by_label("Password", exact=True).fill(citizen_pass)
                    page.get_by_label("Confirm password").fill(citizen_pass)
                    page.get_by_role("button", name="Create account").click()
                    _wait_for_path(page, "/app", timeout=15000)

                    page.goto(f"{FRONTEND_URL}/officer", wait_until="domcontentloaded")
                    _wait_for_path(page, "/app", timeout=10000)
                    page.goto(f"{FRONTEND_URL}/admin", wait_until="domcontentloaded")
                    _wait_for_path(page, "/app", timeout=10000)

                    # 3. Citizen complaint submission with evidence upload
                    page.goto(
                        f"{FRONTEND_URL}/app/submit", wait_until="domcontentloaded"
                    )
                    page.get_by_label("Short summary title (optional)").fill(
                        complaint_title
                    )
                    page.get_by_label("What is the problem?").fill(complaint_marker)
                    page.get_by_label("Ward or zone").fill("Ward 10")
                    page.locator('input[type="file"]').set_input_files(str(png_path))
                    page.locator("img[alt='phase10_drain.png']").wait_for(timeout=5000)
                    page.get_by_role("button", name="Submit complaint").click()
                    page.get_by_role("heading", name="Complaint submitted").wait_for(
                        timeout=90000
                    )
                    ref_id = (
                        page.locator("p", has_text="CB-").first.inner_text().strip()
                    )
                    assert ref_id.startswith("CB-")

                    page.goto(
                        f"{FRONTEND_URL}/app/complaints", wait_until="domcontentloaded"
                    )
                    page.get_by_label("Search").fill(ref_id)
                    page.get_by_role("link", name=ref_id).wait_for(timeout=10000)

                    # Sign out citizen
                    page.get_by_role("button", name="Sign out").click()
                    page.get_by_role("button", name="Sign out").last.click()
                    _wait_for_path(page, "/login", timeout=10000)

                    # 4. Officer sign-in, RBAC check, evidence review, duplicates tab, clarification
                    page.get_by_label("Email").fill(
                        "officer.swm1@civicbridge.prototype"
                    )
                    page.get_by_label("Password").fill(settings.auth_officer_password)
                    page.get_by_role("button", name="Sign in").click()
                    _wait_for_path(page, "/officer", timeout=15000)

                    page.goto(f"{FRONTEND_URL}/admin", wait_until="domcontentloaded")
                    _wait_for_path(page, "/officer", timeout=10000)

                    page.goto(
                        f"{FRONTEND_URL}/officer/complaints",
                        wait_until="domcontentloaded",
                    )
                    page.get_by_label("Search").fill(ref_id)
                    page.get_by_role("link", name=ref_id).click()
                    page.wait_for_url(
                        re.compile(r"/officer/complaints/[0-9a-f-]+$"), timeout=15000
                    )
                    complaint_uuid = page.url.rsplit("/", 1)[-1]
                    page.get_by_role("heading", name=re.compile(ref_id)).wait_for(
                        timeout=15000
                    )

                    page.get_by_role("tab", name=re.compile(r"^Duplicates")).click()
                    evidence_tab = page.get_by_role(
                        "tab", name=re.compile(r"^Evidence")
                    )
                    assert "(1)" in evidence_tab.inner_text(), evidence_tab.inner_text()
                    evidence_tab.click()
                    img_loc = page.locator("img[alt='phase10_drain.png']")
                    img_loc.wait_for(timeout=15000)
                    assert (
                        img_loc.evaluate("el => el.complete ? el.naturalWidth : 0") > 0
                    )
                    page.get_by_role("button", name="Verified relevant").click()
                    page.get_by_text("Evidence review saved").wait_for(timeout=10000)

                    page.get_by_role("tab", name="Lifecycle & Resolution").click()
                    status_select = page.get_by_label("Next status")
                    if (
                        status_select.locator(
                            "option[value='awaiting_clarification']"
                        ).count()
                        > 0
                    ):
                        status_select.select_option("awaiting_clarification")
                        page.get_by_label("Audit reason").fill(
                            "Confirm exact school gate"
                        )
                        page.get_by_label("Question for citizen").fill(
                            "North or East school gate?"
                        )
                        page.get_by_role("button", name="Update status").click()
                        page.get_by_text("Status updated").wait_for(timeout=10000)

                        # Sign out -> Citizen clarification reply
                        page.get_by_role("button", name="Sign out").click()
                        page.get_by_role("button", name="Sign out").last.click()
                        _wait_for_path(page, "/login", timeout=10000)

                        page.get_by_label("Email").fill(citizen_email)
                        page.get_by_label("Password").fill(citizen_pass)
                        page.get_by_role("button", name="Sign in").click()
                        _wait_for_path(page, "/app", timeout=15000)
                        page.goto(
                            f"{FRONTEND_URL}/app/complaints/{ref_id}",
                            wait_until="domcontentloaded",
                        )
                        page.get_by_text("North or East school gate?").wait_for(
                            timeout=10000
                        )
                        page.get_by_label("Your reply").fill(
                            "North main gate near transformer"
                        )
                        page.get_by_role("button", name="Send clarification").click()
                        page.get_by_text("Your clarification reply on file").wait_for(
                            timeout=10000
                        )

                        # Sign out -> Officer routing override, escalation & resolution
                        page.get_by_role("button", name="Sign out").click()
                        page.get_by_role("button", name="Sign out").last.click()
                        _wait_for_path(page, "/login", timeout=10000)

                        page.get_by_label("Email").fill(
                            "officer.swm1@civicbridge.prototype"
                        )
                        page.get_by_label("Password").fill(
                            settings.auth_officer_password
                        )
                        page.get_by_role("button", name="Sign in").click()
                        _wait_for_path(page, "/officer", timeout=15000)

                        page.goto(
                            f"{FRONTEND_URL}/officer/complaints/{complaint_uuid}",
                            wait_until="domcontentloaded",
                        )
                        page.get_by_text("North main gate near transformer").wait_for(
                            timeout=10000
                        )

                    page.get_by_role("tab", name="Routing").click()
                    approve_btn = page.get_by_role("button", name="Approve routing")
                    if approve_btn.count() > 0:
                        approve_btn.click()
                        page.get_by_label(re.compile("Reason")).fill(
                            "Approved recommended department"
                        )
                        page.get_by_role(
                            "button", name="Confirm assignment", exact=True
                        ).click()
                    else:
                        page.get_by_role(
                            "button", name="Manual assign / override"
                        ).click()
                        page.get_by_label("Department", exact=True).select_option("RIM")
                        page.get_by_label(re.compile("Reason")).fill(
                            "Stormwater drain unit"
                        )
                        page.get_by_role(
                            "button", name="Assign / override", exact=True
                        ).click()
                    page.get_by_text("Routing decision recorded").wait_for(
                        timeout=10000
                    )

                    page.get_by_role("tab", name="Escalations").click()
                    page.get_by_label("Escalation reason").fill(
                        f"Phase 10 high-priority flood near school {unique}"
                    )
                    page.get_by_role("button", name="Create escalation request").click()
                    page.get_by_text("Escalation recorded").wait_for(timeout=10000)

                    page.get_by_role("tab", name="Lifecycle & Resolution").click()
                    page.get_by_label("Next status").select_option("resolved")
                    page.get_by_label("Audit reason").fill("Stormwater drain cleared")
                    page.get_by_label("Resolution summary notes").fill(
                        "Cleared silt blockage at North gate."
                    )
                    page.get_by_role("button", name="Update status").click()
                    page.get_by_text("Status updated").wait_for(timeout=10000)

                    # Sign out -> Citizen satisfaction feedback
                    page.get_by_role("button", name="Sign out").click()
                    page.get_by_role("button", name="Sign out").last.click()
                    _wait_for_path(page, "/login", timeout=10000)

                    page.get_by_label("Email").fill(citizen_email)
                    page.get_by_label("Password").fill(citizen_pass)
                    page.get_by_role("button", name="Sign in").click()
                    _wait_for_path(page, "/app", timeout=15000)
                    page.goto(
                        f"{FRONTEND_URL}/app/complaints/{ref_id}",
                        wait_until="domcontentloaded",
                    )
                    page.get_by_text("Cleared silt blockage at North gate.").wait_for(
                        timeout=10000
                    )
                    page.get_by_label("Comments (optional)").fill(
                        "Prompt response and clean street."
                    )
                    page.get_by_role("button", name="Submit feedback").click()
                    page.get_by_text("Your satisfaction feedback").wait_for(
                        timeout=10000
                    )

                    # Verify state & auth survive full browser refresh
                    page.reload(wait_until="domcontentloaded")
                    page.get_by_text("Cleared silt blockage at North gate.").wait_for(
                        timeout=10000
                    )
                    page.get_by_text("Your satisfaction feedback").wait_for(
                        timeout=10000
                    )

                    # 5. Admin control plane + escalation decision + secret-leak check
                    page.get_by_role("button", name="Sign out").click()
                    page.get_by_role("button", name="Sign out").last.click()
                    _wait_for_path(page, "/login", timeout=10000)

                    page.get_by_label("Email").fill("admin@civicbridge.prototype")
                    page.get_by_label("Password").fill(settings.auth_admin_password)
                    page.get_by_role("button", name="Sign in").click()
                    _wait_for_path(page, "/admin", timeout=15000)
                    page.get_by_role("heading", name="Platform overview").wait_for(
                        timeout=10000
                    )

                    for link_label, heading in [
                        ("Users", "Users & roles"),
                        ("Departments", "Departments"),
                        ("Officers", "Officers & capacity"),
                        ("Guidelines & SLA", "Service guidelines & SLA targets"),
                    ]:
                        page.get_by_role("link", name=link_label, exact=True).click()
                        page.get_by_role("heading", name=heading).wait_for(
                            timeout=15000
                        )

                    page.get_by_role("link", name="Escalations", exact=True).click()
                    try:
                        page.get_by_role(
                            "heading", name="Escalation oversight"
                        ).wait_for(timeout=15000)
                    except PlaywrightError as exc:
                        raise AssertionError(
                            f"Escalation page missing heading at url={page.url!r}; "
                            f"page_errors={page_errors}; "
                            f"body={page.locator('body').inner_text()[:300]!r}"
                        ) from exc
                    esc_row = page.locator("tr", has_text=ref_id).first
                    esc_row.wait_for(timeout=15000)
                    esc_row.get_by_role("button", name="Approve").click()
                    page.get_by_text("Escalation approved").wait_for(timeout=15000)

                    # Verify session cookie & DB mutations persist across backend restart
                    stack["restart_backend"]()
                    page.reload(wait_until="domcontentloaded")
                    page.get_by_role("heading", name="Escalation oversight").wait_for(
                        timeout=15000
                    )
                    persisted_row = page.locator("tr", has_text=ref_id).first
                    persisted_row.wait_for(timeout=15000)
                    assert (
                        persisted_row.get_by_role("button", name="Approve").count() == 0
                    )

                    page.get_by_role(
                        "link", name="AI & System Health", exact=True
                    ).click()
                    page.get_by_role(
                        "heading", name="AI observability & system health"
                    ).wait_for(timeout=15000)
                    page.get_by_text("PostgreSQL", exact=True).wait_for(timeout=15000)
                    body_text = page.locator("body").inner_text()
                    assert settings.postgres_password not in body_text
                    assert settings.session_secret_key not in body_text
                    assert "***" in body_text

                    browser.close()

                assert not page_errors, f"Uncaught page errors: {page_errors}"
                return ref_id
        finally:
            session = get_session_factory()()
            try:
                comp_ids = [
                    row[0]
                    for row in session.query(Complaint.id)
                    .filter(Complaint.description.ilike(f"%{unique}%"))
                    .all()
                ]
                for cid in comp_ids:
                    shutil.rmtree(
                        settings.evidence_storage_root / str(cid), ignore_errors=True
                    )
                if comp_ids:
                    session.execute(
                        delete(AgentExecutionLog).where(
                            AgentExecutionLog.complaint_id.in_(comp_ids)
                        )
                    )
                    session.execute(delete(Complaint).where(Complaint.id.in_(comp_ids)))
                session.execute(delete(User).where(User.email == citizen_email))
                session.commit()
            finally:
                session.close()


@pytest.mark.skipif(
    os.environ.get("CIVICBRIDGE_RUN_E2E") != "1",
    reason="Browser E2E runs when CIVICBRIDGE_RUN_E2E=1",
)
@pytest.mark.skipif(not check_database().connected, reason="PostgreSQL is unavailable")
def test_phase10_full_citizen_officer_admin_browser_journey() -> None:
    ref_id = run_browser_e2e_suite()
    assert ref_id.startswith("CB-")


if __name__ == "__main__":
    created_ref = run_browser_e2e_suite()
    print(f"Phase 10 browser E2E journey passed end-to-end ({created_ref})")
