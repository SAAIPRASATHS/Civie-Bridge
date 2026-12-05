"""Phase 9 administrator control-plane endpoints.

Every route under ``/api/admin`` enforces :data:`~app.api.deps.AdminUser` on
the server (signed session cookie + fresh database check for ``role == admin``).
Citizens and non-admin officers receive ``403 Forbidden``.

No secret field (``password_hash``, ``session_secret_key``, database password)
is ever serialized in an API response. Prototype provenance is preserved on
departments and service guidelines.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import AdminUser, SessionDep
from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import hash_password
from app.database.session import check_database
from app.models.agent_execution_log import AgentExecutionLog
from app.models.assignment import ComplaintAssignment
from app.models.complaint import Complaint
from app.models.department import Department
from app.models.enums import (
    AgentExecutionStatus,
    AgentName,
    AssignmentApprovalStatus,
    ComplaintCategory,
    ComplaintLanguage,
    ComplaintPriority,
    ComplaintStatus,
    EscalationStatus,
    EscalationTrigger,
    UserRole,
)
from app.models.escalation import EscalationRecord
from app.models.feedback import ComplaintFeedback
from app.models.officer import Officer
from app.models.service_guideline import ServiceGuideline
from app.models.status_history import ComplaintStatusHistory
from app.models.user import User
from app.schemas.agent import ANALYSIS_PROVENANCE
from app.services.ollama_service import check_ollama_service, find_model

logger = get_logger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin"])

TERMINAL_OR_SETTLED_STATUSES: frozenset[ComplaintStatus] = frozenset(
    {
        ComplaintStatus.RESOLVED,
        ComplaintStatus.CLOSED,
        ComplaintStatus.REJECTED,
        ComplaintStatus.DUPLICATE,
    }
)


def _database_unavailable(exc: SQLAlchemyError) -> HTTPException:
    logger.warning("Admin endpoint database error: %s", exc)
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"database unavailable: {type(exc).__name__}",
    )


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class AdminOverviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    total_users: int
    active_users: int
    total_citizens: int
    total_officers: int
    total_admins: int
    total_departments: int
    active_departments: int
    total_complaints: int
    open_complaints: int
    sla_breached_complaints: int
    pending_escalations: int
    active_guidelines: int
    total_feedback: int
    average_feedback_rating: float | None = None
    complaints_by_status: dict[str, int] = Field(default_factory=dict)
    complaints_by_category: dict[str, int] = Field(default_factory=dict)
    provenance: str = ANALYSIS_PROVENANCE


class AdminUserItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    email: str
    full_name: str
    phone: str | None = None
    role: UserRole
    preferred_language: ComplaintLanguage
    is_active: bool
    officer_id: uuid.UUID | None = None
    officer_department_code: str | None = None
    employee_code: str | None = None
    created_at: datetime


class AdminUserPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    limit: int
    offset: int
    returned: int
    items: list[AdminUserItem] = Field(default_factory=list)


class AdminUserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=2, max_length=150)
    password: str = Field(min_length=8, max_length=128)
    phone: str | None = Field(default=None, max_length=20)
    role: UserRole = UserRole.CITIZEN
    preferred_language: ComplaintLanguage = ComplaintLanguage.EN
    is_active: bool = True

    department_id: uuid.UUID | None = None
    employee_code: str | None = Field(default=None, max_length=40)
    designation: str | None = Field(default=None, max_length=120)
    max_active_cases: int = Field(default=25, ge=1, le=500)

    @model_validator(mode="after")
    def _validate_fields(self) -> AdminUserCreateRequest:
        if "@" not in self.email or not self.email.strip():
            raise ValueError("a valid email address is required")
        if not self.full_name.strip():
            raise ValueError("full_name must not be blank")
        if (
            self.role == UserRole.OFFICER
            and self.department_id is not None
            and not (self.employee_code and self.employee_code.strip())
        ):
            raise ValueError("employee_code is required when creating an officer profile")
        return self


class AdminUserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, max_length=20)
    role: UserRole | None = None
    preferred_language: ComplaintLanguage | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class AdminDepartmentItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID
    code: str
    name: str
    description: str | None = None
    category: ComplaintCategory
    contact_email: str | None = None
    contact_phone: str | None = None
    office_address: str | None = None
    jurisdiction: str | None = None
    is_active: bool
    is_prototype_data: bool
    officer_count: int = 0
    open_complaint_count: int = 0


class AdminDepartmentPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    items: list[AdminDepartmentItem] = Field(default_factory=list)
    provenance: str = ANALYSIS_PROVENANCE


class AdminDepartmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=2, max_length=30)
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    category: ComplaintCategory
    contact_email: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=30)
    office_address: str | None = Field(default=None, max_length=255)
    jurisdiction: str | None = Field(default=None, max_length=150)
    is_active: bool = True

    @model_validator(mode="after")
    def _validate_non_blank(self) -> AdminDepartmentCreateRequest:
        if not self.code.strip() or not self.name.strip():
            raise ValueError("code and name must not be blank")
        return self


class AdminDepartmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = None
    category: ComplaintCategory | None = None
    contact_email: str | None = Field(default=None, max_length=255)
    contact_phone: str | None = Field(default=None, max_length=30)
    office_address: str | None = Field(default=None, max_length=255)
    jurisdiction: str | None = Field(default=None, max_length=150)
    is_active: bool | None = None


class AdminOfficerItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    officer_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    department_id: uuid.UUID
    department_code: str
    department_name: str
    employee_code: str
    designation: str | None = None
    jurisdiction: str | None = None
    max_active_cases: int
    active_load: int = 0
    is_available: bool
    user_is_active: bool


class AdminOfficerPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    items: list[AdminOfficerItem] = Field(default_factory=list)


class AdminOfficerCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID | None = None
    email: str | None = Field(default=None, max_length=255)
    full_name: str | None = Field(default=None, max_length=150)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    department_id: uuid.UUID
    employee_code: str = Field(min_length=1, max_length=40)
    designation: str | None = Field(default=None, max_length=120)
    jurisdiction: str | None = Field(default=None, max_length=150)
    max_active_cases: int = Field(default=25, ge=1, le=500)
    is_available: bool = True

    @model_validator(mode="after")
    def _validate_target(self) -> AdminOfficerCreateRequest:
        if not self.employee_code.strip():
            raise ValueError("employee_code must not be blank")
        if self.user_id is None and not (
            self.email and "@" in self.email and self.full_name and self.password
        ):
            raise ValueError("either user_id or (email, full_name, password) is required")
        return self


class AdminOfficerUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID | None = None
    designation: str | None = Field(default=None, max_length=120)
    jurisdiction: str | None = Field(default=None, max_length=150)
    max_active_cases: int | None = Field(default=None, ge=1, le=500)
    is_available: bool | None = None


class AdminGuidelineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guideline_id: uuid.UUID
    department_id: uuid.UUID
    department_code: str
    department_name: str
    category: ComplaintCategory
    code: str
    title: str
    description: str | None = None
    sla_hours: int
    resolution_steps: list[Any] | None = None
    escalation_matrix: dict[str, Any] | None = None
    required_evidence: list[Any] | None = None
    applicable_priority: str | None = None
    citizen_response_template: str | None = None
    is_verified: bool
    verification_source: str | None = None
    verification_notes: str | None = None
    is_active: bool


class AdminGuidelinePage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    items: list[AdminGuidelineItem] = Field(default_factory=list)
    provenance: str = (
        "Prototype service guidelines and SLA hour assumptions. Unverified rows "
        "must not be treated as officially published municipal rules."
    )


class AdminGuidelineCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID
    category: ComplaintCategory
    code: str = Field(min_length=2, max_length=40)
    title: str = Field(min_length=2, max_length=200)
    description: str | None = None
    sla_hours: int = Field(ge=1, le=24 * 365)
    resolution_steps: list[Any] | None = None
    escalation_matrix: dict[str, Any] | None = None
    required_evidence: list[Any] | None = None
    applicable_priority: str | None = Field(default=None, max_length=20)
    citizen_response_template: str | None = None
    is_verified: bool = False
    verification_source: str | None = Field(
        default="Prototype unverified configuration", max_length=255
    )
    verification_notes: str | None = None
    is_active: bool = True


class AdminGuidelineUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    sla_hours: int | None = Field(default=None, ge=1, le=24 * 365)
    resolution_steps: list[Any] | None = None
    escalation_matrix: dict[str, Any] | None = None
    required_evidence: list[Any] | None = None
    applicable_priority: str | None = Field(default=None, max_length=20)
    citizen_response_template: str | None = None
    is_verified: bool | None = None
    verification_source: str | None = Field(default=None, max_length=255)
    verification_notes: str | None = None
    is_active: bool | None = None


class AdminEscalationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    escalation_id: uuid.UUID
    complaint_id: uuid.UUID
    complaint_reference_id: str
    complaint_title: str | None = None
    complaint_status: ComplaintStatus
    complaint_priority: ComplaintPriority | None = None
    escalation_level: int
    trigger: EscalationTrigger
    status: EscalationStatus
    reason: str
    recommended_action: str | None = None
    escalated_from_department_code: str | None = None
    escalated_to_department_code: str | None = None
    approved_by_user_id: uuid.UUID | None = None
    rejection_reason: str | None = None
    created_at: datetime
    approved_at: datetime | None = None
    executed_at: datetime | None = None


class AdminEscalationPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    limit: int
    offset: int
    returned: int
    items: list[AdminEscalationItem] = Field(default_factory=list)


class AdminEscalationDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "execute"]
    reason: str | None = Field(default=None, max_length=1000)
    target_department_code: str | None = Field(default=None, max_length=30)


class AdminAgentLogItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    log_id: uuid.UUID
    complaint_id: uuid.UUID | None = None
    workflow_run_id: str | None = None
    agent_name: AgentName
    step_index: int | None = None
    status: AgentExecutionStatus
    explanation: str | None = None
    confidence: float | None = None
    model_name: str | None = None
    duration_ms: int | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AdminAgentSummaryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_name: AgentName
    total_runs: int
    succeeded: int
    failed: int
    awaiting_human: int
    avg_duration_ms: float | None = None


class AdminAgentLogPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    limit: int
    offset: int
    returned: int
    summary: list[AdminAgentSummaryItem] = Field(default_factory=list)
    items: list[AdminAgentLogItem] = Field(default_factory=list)


class AdminSystemHealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checked_at: datetime
    environment: str
    database_connected: bool
    database_name: str
    database_version: str | None = None
    database_url_masked: str
    database_detail: str
    ollama_reachable: bool
    ollama_version: str | None = None
    ollama_model_configured: str
    ollama_model_present: bool
    ollama_detail: str
    agent_use_llm: bool
    orchestration_enabled: bool
    evidence_storage_dir_exists: bool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _serialize_user(
    user_row: User,
    officer_row: Officer | None,
    dept_codes: dict[uuid.UUID, str],
) -> AdminUserItem:
    return AdminUserItem(
        user_id=user_row.id,
        email=user_row.email,
        full_name=user_row.full_name,
        phone=user_row.phone,
        role=user_row.role,
        preferred_language=user_row.preferred_language,
        is_active=user_row.is_active,
        officer_id=officer_row.id if officer_row else None,
        officer_department_code=(
            dept_codes.get(officer_row.department_id) if officer_row else None
        ),
        employee_code=officer_row.employee_code if officer_row else None,
        created_at=user_row.created_at,
    )


def _serialize_officer(
    officer_row: Officer,
    user_row: User,
    dept_row: Department,
    active_load: int,
) -> AdminOfficerItem:
    return AdminOfficerItem(
        officer_id=officer_row.id,
        user_id=user_row.id,
        email=user_row.email,
        full_name=user_row.full_name,
        department_id=dept_row.id,
        department_code=dept_row.code,
        department_name=dept_row.name,
        employee_code=officer_row.employee_code,
        designation=officer_row.designation,
        jurisdiction=officer_row.jurisdiction,
        max_active_cases=officer_row.max_active_cases,
        active_load=active_load,
        is_available=officer_row.is_available,
        user_is_active=user_row.is_active,
    )


def _officer_loads(session) -> dict[uuid.UUID, int]:
    rows = session.execute(
        select(ComplaintAssignment.officer_id, func.count())
        .join(Complaint, ComplaintAssignment.complaint_id == Complaint.id)
        .where(
            ComplaintAssignment.officer_id.is_not(None),
            ComplaintAssignment.approval_status.in_(
                (AssignmentApprovalStatus.APPROVED, AssignmentApprovalStatus.REASSIGNED)
            ),
            Complaint.status.notin_(TERMINAL_OR_SETTLED_STATUSES),
        )
        .group_by(ComplaintAssignment.officer_id)
    ).all()
    return {officer_id: int(count) for officer_id, count in rows}


def _active_admin_count(session) -> int:
    return int(
        session.execute(
            select(func.count())
            .select_from(User)
            .where(User.role == UserRole.ADMIN, User.is_active.is_(True))
        ).scalar_one()
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/overview", response_model=AdminOverviewResponse)
def get_admin_overview(session: SessionDep, admin: AdminUser) -> AdminOverviewResponse:
    try:
        total_users = int(session.execute(select(func.count()).select_from(User)).scalar_one())
        active_users = int(
            session.execute(
                select(func.count()).select_from(User).where(User.is_active.is_(True))
            ).scalar_one()
        )
        role_rows = session.execute(select(User.role, func.count()).group_by(User.role)).all()
        role_counts = {role: int(cnt) for role, cnt in role_rows}

        total_departments = int(
            session.execute(select(func.count()).select_from(Department)).scalar_one()
        )
        active_departments = int(
            session.execute(
                select(func.count()).select_from(Department).where(Department.is_active.is_(True))
            ).scalar_one()
        )

        status_rows = session.execute(
            select(Complaint.status, func.count()).group_by(Complaint.status)
        ).all()
        category_rows = session.execute(
            select(Complaint.category, func.count()).group_by(Complaint.category)
        ).all()
        status_map = {st.value: int(cnt) for st, cnt in status_rows}
        category_map = {
            (cat.value if cat is not None else "unspecified"): int(cnt)
            for cat, cnt in category_rows
        }
        total_complaints = sum(status_map.values())
        open_complaints = sum(
            cnt for st, cnt in status_rows if st not in TERMINAL_OR_SETTLED_STATUSES
        )
        sla_breached = int(
            session.execute(
                select(func.count()).select_from(Complaint).where(Complaint.sla_breached.is_(True))
            ).scalar_one()
        )
        pending_escalations = int(
            session.execute(
                select(func.count())
                .select_from(EscalationRecord)
                .where(
                    EscalationRecord.status.in_(
                        (EscalationStatus.RECOMMENDED, EscalationStatus.PENDING_APPROVAL)
                    )
                )
            ).scalar_one()
        )
        active_guidelines = int(
            session.execute(
                select(func.count())
                .select_from(ServiceGuideline)
                .where(ServiceGuideline.is_active.is_(True))
            ).scalar_one()
        )
        feedback_stats = session.execute(
            select(func.count(), func.avg(ComplaintFeedback.rating))
        ).one()
        total_feedback = int(feedback_stats[0] or 0)
        avg_rating = float(round(feedback_stats[1], 2)) if feedback_stats[1] is not None else None
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return AdminOverviewResponse(
        generated_at=datetime.now(UTC),
        total_users=total_users,
        active_users=active_users,
        total_citizens=role_counts.get(UserRole.CITIZEN, 0),
        total_officers=role_counts.get(UserRole.OFFICER, 0),
        total_admins=role_counts.get(UserRole.ADMIN, 0),
        total_departments=total_departments,
        active_departments=active_departments,
        total_complaints=total_complaints,
        open_complaints=open_complaints,
        sla_breached_complaints=sla_breached,
        pending_escalations=pending_escalations,
        active_guidelines=active_guidelines,
        total_feedback=total_feedback,
        average_feedback_rating=avg_rating,
        complaints_by_status=status_map,
        complaints_by_category=category_map,
    )


@router.get("/users", response_model=AdminUserPage)
def list_users(
    session: SessionDep,
    admin: AdminUser,
    role: Annotated[UserRole | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminUserPage:
    conditions = []
    if role is not None:
        conditions.append(User.role == role)
    if is_active is not None:
        conditions.append(User.is_active.is_(is_active))
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                User.email.ilike(pattern),
                User.full_name.ilike(pattern),
                func.coalesce(User.phone, "").ilike(pattern),
            )
        )

    try:
        count_stmt = select(func.count()).select_from(User)
        list_stmt = select(User, Officer).outerjoin(Officer, Officer.user_id == User.id)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            list_stmt = list_stmt.where(*conditions)

        total = int(session.execute(count_stmt).scalar_one())
        rows = session.execute(
            list_stmt.order_by(User.created_at.desc()).offset(offset).limit(limit)
        ).all()
        dept_rows = session.execute(select(Department.id, Department.code)).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    dept_codes = dict(dept_rows)
    items = [_serialize_user(user_row, off_row, dept_codes) for user_row, off_row in rows]
    return AdminUserPage(total=total, limit=limit, offset=offset, returned=len(items), items=items)


@router.post("/users", response_model=AdminUserItem, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: AdminUserCreateRequest,
    session: SessionDep,
    admin: AdminUser,
) -> AdminUserItem:
    cleaned_email = payload.email.strip().lower()
    try:
        existing = session.execute(
            select(User).where(func.lower(User.email) == cleaned_email)
        ).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"email {cleaned_email} is already registered",
            )

        user_row = User(
            email=cleaned_email,
            full_name=payload.full_name.strip(),
            phone=payload.phone.strip() if payload.phone and payload.phone.strip() else None,
            password_hash=hash_password(payload.password),
            role=payload.role,
            preferred_language=payload.preferred_language,
            is_active=payload.is_active,
        )
        session.add(user_row)
        session.flush()

        officer_row: Officer | None = None
        if payload.role == UserRole.OFFICER and payload.department_id is not None:
            dept = session.get(Department, payload.department_id)
            if dept is None:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND,
                    detail=f"department {payload.department_id} not found",
                )
            emp_code = (payload.employee_code or "").strip().upper()
            dup_emp = session.execute(
                select(Officer).where(Officer.employee_code == emp_code)
            ).scalar_one_or_none()
            if dup_emp is not None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail=f"employee_code {emp_code} already exists",
                )
            officer_row = Officer(
                user_id=user_row.id,
                department_id=dept.id,
                employee_code=emp_code,
                designation=(
                    payload.designation.strip()
                    if payload.designation and payload.designation.strip()
                    else None
                ),
                max_active_cases=payload.max_active_cases,
                is_available=True,
            )
            session.add(officer_row)

        session.commit()
        session.refresh(user_row)
        if officer_row is not None:
            session.refresh(officer_row)
        dept_rows = session.execute(select(Department.id, Department.code)).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    dept_codes = dict(dept_rows)
    return _serialize_user(user_row, officer_row, dept_codes)


@router.patch("/users/{user_id}", response_model=AdminUserItem)
def update_user(
    user_id: uuid.UUID,
    payload: AdminUserUpdateRequest,
    session: SessionDep,
    admin: AdminUser,
) -> AdminUserItem:
    try:
        user_row = session.get(User, user_id)
        if user_row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"user {user_id} not found")

        if user_row.id == admin.id:
            if payload.is_active is False:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail="administrators cannot deactivate their own active session account",
                )
            if payload.role is not None and payload.role != UserRole.ADMIN:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail="administrators cannot demote their own role",
                )

        losing_admin_power = (
            user_row.role == UserRole.ADMIN
            and user_row.is_active
            and (
                payload.is_active is False
                or (payload.role is not None and payload.role != UserRole.ADMIN)
            )
        )
        if losing_admin_power and _active_admin_count(session) <= 1:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="cannot deactivate or demote the last active administrator",
            )

        if payload.full_name is not None:
            cleaned_name = payload.full_name.strip()
            if not cleaned_name:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="full_name must not be blank",
                )
            user_row.full_name = cleaned_name
        if payload.phone is not None:
            user_row.phone = payload.phone.strip() or None
        if payload.role is not None:
            user_row.role = payload.role
        if payload.preferred_language is not None:
            user_row.preferred_language = payload.preferred_language
        if payload.is_active is not None:
            user_row.is_active = payload.is_active
        if payload.password is not None:
            user_row.password_hash = hash_password(payload.password)

        session.commit()
        session.refresh(user_row)
        officer_row = session.execute(
            select(Officer).where(Officer.user_id == user_row.id)
        ).scalar_one_or_none()
        dept_rows = session.execute(select(Department.id, Department.code)).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    dept_codes = dict(dept_rows)
    return _serialize_user(user_row, officer_row, dept_codes)


@router.get("/departments", response_model=AdminDepartmentPage)
def list_admin_departments(session: SessionDep, admin: AdminUser) -> AdminDepartmentPage:
    try:
        rows = session.execute(select(Department).order_by(Department.code)).scalars().all()
        off_counts = dict(
            session.execute(
                select(Officer.department_id, func.count()).group_by(Officer.department_id)
            ).all()
        )
        open_counts = dict(
            session.execute(
                select(Complaint.current_department_id, func.count())
                .where(
                    Complaint.current_department_id.is_not(None),
                    Complaint.status.notin_(TERMINAL_OR_SETTLED_STATUSES),
                )
                .group_by(Complaint.current_department_id)
            ).all()
        )
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return AdminDepartmentPage(
        total=len(rows),
        items=[
            AdminDepartmentItem(
                department_id=row.id,
                code=row.code,
                name=row.name,
                description=row.description,
                category=row.category,
                contact_email=row.contact_email,
                contact_phone=row.contact_phone,
                office_address=row.office_address,
                jurisdiction=row.jurisdiction,
                is_active=row.is_active,
                is_prototype_data=row.is_prototype_data,
                officer_count=int(off_counts.get(row.id, 0)),
                open_complaint_count=int(open_counts.get(row.id, 0)),
            )
            for row in rows
        ],
    )


@router.post(
    "/departments", response_model=AdminDepartmentItem, status_code=status.HTTP_201_CREATED
)
def create_department(
    payload: AdminDepartmentCreateRequest,
    session: SessionDep,
    admin: AdminUser,
) -> AdminDepartmentItem:
    code = payload.code.strip().upper()
    try:
        existing = session.execute(
            select(Department).where(Department.code == code)
        ).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"department code {code} already exists",
            )
        dept = Department(
            code=code,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            category=payload.category,
            contact_email=payload.contact_email.strip() if payload.contact_email else None,
            contact_phone=payload.contact_phone.strip() if payload.contact_phone else None,
            office_address=payload.office_address.strip() if payload.office_address else None,
            jurisdiction=payload.jurisdiction.strip() if payload.jurisdiction else None,
            is_active=payload.is_active,
            is_prototype_data=True,
            data_source="Administrator portal directory management",
        )
        session.add(dept)
        session.commit()
        session.refresh(dept)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return AdminDepartmentItem(
        department_id=dept.id,
        code=dept.code,
        name=dept.name,
        description=dept.description,
        category=dept.category,
        contact_email=dept.contact_email,
        contact_phone=dept.contact_phone,
        office_address=dept.office_address,
        jurisdiction=dept.jurisdiction,
        is_active=dept.is_active,
        is_prototype_data=dept.is_prototype_data,
        officer_count=0,
        open_complaint_count=0,
    )


@router.patch("/departments/{department_id}", response_model=AdminDepartmentItem)
def update_department(
    department_id: uuid.UUID,
    payload: AdminDepartmentUpdateRequest,
    session: SessionDep,
    admin: AdminUser,
) -> AdminDepartmentItem:
    try:
        dept = session.get(Department, department_id)
        if dept is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"department {department_id} not found"
            )
        if payload.name is not None:
            cleaned = payload.name.strip()
            if not cleaned:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY, detail="name must not be blank"
                )
            dept.name = cleaned
        if payload.description is not None:
            dept.description = payload.description.strip() or None
        if payload.category is not None:
            dept.category = payload.category
        if payload.contact_email is not None:
            dept.contact_email = payload.contact_email.strip() or None
        if payload.contact_phone is not None:
            dept.contact_phone = payload.contact_phone.strip() or None
        if payload.office_address is not None:
            dept.office_address = payload.office_address.strip() or None
        if payload.jurisdiction is not None:
            dept.jurisdiction = payload.jurisdiction.strip() or None
        if payload.is_active is not None:
            dept.is_active = payload.is_active

        session.commit()
        session.refresh(dept)
        officer_count = int(
            session.execute(
                select(func.count()).select_from(Officer).where(Officer.department_id == dept.id)
            ).scalar_one()
        )
        open_complaint_count = int(
            session.execute(
                select(func.count())
                .select_from(Complaint)
                .where(
                    Complaint.current_department_id == dept.id,
                    Complaint.status.notin_(TERMINAL_OR_SETTLED_STATUSES),
                )
            ).scalar_one()
        )
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return AdminDepartmentItem(
        department_id=dept.id,
        code=dept.code,
        name=dept.name,
        description=dept.description,
        category=dept.category,
        contact_email=dept.contact_email,
        contact_phone=dept.contact_phone,
        office_address=dept.office_address,
        jurisdiction=dept.jurisdiction,
        is_active=dept.is_active,
        is_prototype_data=dept.is_prototype_data,
        officer_count=officer_count,
        open_complaint_count=open_complaint_count,
    )


@router.get("/officers", response_model=AdminOfficerPage)
def list_admin_officers(
    session: SessionDep,
    admin: AdminUser,
    department_id: Annotated[uuid.UUID | None, Query()] = None,
    is_available: Annotated[bool | None, Query()] = None,
    search: Annotated[str | None, Query(max_length=120)] = None,
) -> AdminOfficerPage:
    conditions = []
    if department_id is not None:
        conditions.append(Officer.department_id == department_id)
    if is_available is not None:
        conditions.append(Officer.is_available.is_(is_available))
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                User.full_name.ilike(pattern),
                User.email.ilike(pattern),
                Officer.employee_code.ilike(pattern),
            )
        )

    try:
        stmt = (
            select(Officer, User, Department)
            .join(User, Officer.user_id == User.id)
            .join(Department, Officer.department_id == Department.id)
        )
        if conditions:
            stmt = stmt.where(*conditions)
        rows = session.execute(stmt.order_by(Department.code, User.full_name)).all()
        loads = _officer_loads(session)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    items = [
        _serialize_officer(off_row, user_row, dept_row, loads.get(off_row.id, 0))
        for off_row, user_row, dept_row in rows
    ]
    return AdminOfficerPage(total=len(items), items=items)


@router.post("/officers", response_model=AdminOfficerItem, status_code=status.HTTP_201_CREATED)
def create_officer(
    payload: AdminOfficerCreateRequest,
    session: SessionDep,
    admin: AdminUser,
) -> AdminOfficerItem:
    emp_code = payload.employee_code.strip().upper()
    try:
        dept = session.get(Department, payload.department_id)
        if dept is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                detail=f"department {payload.department_id} not found",
            )
        dup_emp = session.execute(
            select(Officer).where(Officer.employee_code == emp_code)
        ).scalar_one_or_none()
        if dup_emp is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"employee_code {emp_code} already exists",
            )

        if payload.user_id is not None:
            user_row = session.get(User, payload.user_id)
            if user_row is None:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND, detail=f"user {payload.user_id} not found"
                )
            existing_profile = session.execute(
                select(Officer).where(Officer.user_id == user_row.id)
            ).scalar_one_or_none()
            if existing_profile is not None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail="user already has an officer profile",
                )
            if user_row.role == UserRole.CITIZEN:
                user_row.role = UserRole.OFFICER
        else:
            cleaned_email = (payload.email or "").strip().lower()
            if session.execute(
                select(User).where(func.lower(User.email) == cleaned_email)
            ).scalar_one_or_none():
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail=f"email {cleaned_email} is already registered",
                )
            user_row = User(
                email=cleaned_email,
                full_name=(payload.full_name or "").strip(),
                password_hash=hash_password(payload.password or ""),
                role=UserRole.OFFICER,
                preferred_language=ComplaintLanguage.EN,
                is_active=True,
            )
            session.add(user_row)
            session.flush()

        officer_row = Officer(
            user_id=user_row.id,
            department_id=dept.id,
            employee_code=emp_code,
            designation=payload.designation.strip() if payload.designation else None,
            jurisdiction=payload.jurisdiction.strip() if payload.jurisdiction else None,
            max_active_cases=payload.max_active_cases,
            is_available=payload.is_available,
        )
        session.add(officer_row)
        session.commit()
        session.refresh(officer_row)
        session.refresh(user_row)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return _serialize_officer(officer_row, user_row, dept, 0)


@router.patch("/officers/{officer_id}", response_model=AdminOfficerItem)
def update_officer(
    officer_id: uuid.UUID,
    payload: AdminOfficerUpdateRequest,
    session: SessionDep,
    admin: AdminUser,
) -> AdminOfficerItem:
    try:
        officer_row = session.get(Officer, officer_id)
        if officer_row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"officer {officer_id} not found")
        if payload.department_id is not None:
            if session.get(Department, payload.department_id) is None:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND,
                    detail=f"department {payload.department_id} not found",
                )
            officer_row.department_id = payload.department_id
        if payload.designation is not None:
            officer_row.designation = payload.designation.strip() or None
        if payload.jurisdiction is not None:
            officer_row.jurisdiction = payload.jurisdiction.strip() or None
        if payload.max_active_cases is not None:
            officer_row.max_active_cases = payload.max_active_cases
        if payload.is_available is not None:
            officer_row.is_available = payload.is_available

        session.commit()
        session.refresh(officer_row)
        user_row = session.get(User, officer_row.user_id)
        dept_row = session.get(Department, officer_row.department_id)
        loads = _officer_loads(session)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    assert user_row is not None and dept_row is not None
    return _serialize_officer(officer_row, user_row, dept_row, loads.get(officer_row.id, 0))


@router.get("/guidelines", response_model=AdminGuidelinePage)
def list_guidelines(session: SessionDep, admin: AdminUser) -> AdminGuidelinePage:
    try:
        rows = session.execute(
            select(ServiceGuideline, Department)
            .join(Department, ServiceGuideline.department_id == Department.id)
            .order_by(ServiceGuideline.category, ServiceGuideline.code)
        ).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return AdminGuidelinePage(
        total=len(rows),
        items=[
            AdminGuidelineItem(
                guideline_id=g.id,
                department_id=d.id,
                department_code=d.code,
                department_name=d.name,
                category=g.category,
                code=g.code,
                title=g.title,
                description=g.description,
                sla_hours=g.sla_hours,
                resolution_steps=g.resolution_steps,
                escalation_matrix=g.escalation_matrix,
                required_evidence=g.required_evidence,
                applicable_priority=g.applicable_priority,
                citizen_response_template=g.citizen_response_template,
                is_verified=g.is_verified,
                verification_source=g.verification_source,
                verification_notes=g.verification_notes,
                is_active=g.is_active,
            )
            for g, d in rows
        ],
    )


@router.post("/guidelines", response_model=AdminGuidelineItem, status_code=status.HTTP_201_CREATED)
def create_guideline(
    payload: AdminGuidelineCreateRequest,
    session: SessionDep,
    admin: AdminUser,
) -> AdminGuidelineItem:
    code = payload.code.strip().upper()
    try:
        dept = session.get(Department, payload.department_id)
        if dept is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                detail=f"department {payload.department_id} not found",
            )
        if session.execute(
            select(ServiceGuideline).where(ServiceGuideline.code == code)
        ).scalar_one_or_none():
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"guideline code {code} already exists",
            )

        g = ServiceGuideline(
            department_id=dept.id,
            category=payload.category,
            code=code,
            title=payload.title.strip(),
            description=payload.description.strip() if payload.description else None,
            sla_hours=payload.sla_hours,
            resolution_steps=payload.resolution_steps,
            escalation_matrix=payload.escalation_matrix,
            required_evidence=payload.required_evidence,
            applicable_priority=payload.applicable_priority,
            citizen_response_template=payload.citizen_response_template,
            is_verified=payload.is_verified,
            verification_source=payload.verification_source,
            verification_notes=payload.verification_notes,
            is_active=payload.is_active,
        )
        session.add(g)
        session.commit()
        session.refresh(g)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return AdminGuidelineItem(
        guideline_id=g.id,
        department_id=dept.id,
        department_code=dept.code,
        department_name=dept.name,
        category=g.category,
        code=g.code,
        title=g.title,
        description=g.description,
        sla_hours=g.sla_hours,
        resolution_steps=g.resolution_steps,
        escalation_matrix=g.escalation_matrix,
        required_evidence=g.required_evidence,
        applicable_priority=g.applicable_priority,
        citizen_response_template=g.citizen_response_template,
        is_verified=g.is_verified,
        verification_source=g.verification_source,
        verification_notes=g.verification_notes,
        is_active=g.is_active,
    )


@router.patch("/guidelines/{guideline_id}", response_model=AdminGuidelineItem)
def update_guideline(
    guideline_id: uuid.UUID,
    payload: AdminGuidelineUpdateRequest,
    session: SessionDep,
    admin: AdminUser,
) -> AdminGuidelineItem:
    try:
        g = session.get(ServiceGuideline, guideline_id)
        if g is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"guideline {guideline_id} not found"
            )
        if payload.title is not None:
            cleaned = payload.title.strip()
            if not cleaned:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY, detail="title must not be blank"
                )
            g.title = cleaned
        if payload.description is not None:
            g.description = payload.description.strip() or None
        if payload.sla_hours is not None:
            g.sla_hours = payload.sla_hours
        if payload.resolution_steps is not None:
            g.resolution_steps = payload.resolution_steps
        if payload.escalation_matrix is not None:
            g.escalation_matrix = payload.escalation_matrix
        if payload.required_evidence is not None:
            g.required_evidence = payload.required_evidence
        if payload.applicable_priority is not None:
            g.applicable_priority = payload.applicable_priority
        if payload.citizen_response_template is not None:
            g.citizen_response_template = payload.citizen_response_template
        if payload.is_verified is not None:
            g.is_verified = payload.is_verified
        if payload.verification_source is not None:
            g.verification_source = payload.verification_source
        if payload.verification_notes is not None:
            g.verification_notes = payload.verification_notes
        if payload.is_active is not None:
            g.is_active = payload.is_active

        session.commit()
        session.refresh(g)
        dept = session.get(Department, g.department_id)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    assert dept is not None
    return AdminGuidelineItem(
        guideline_id=g.id,
        department_id=dept.id,
        department_code=dept.code,
        department_name=dept.name,
        category=g.category,
        code=g.code,
        title=g.title,
        description=g.description,
        sla_hours=g.sla_hours,
        resolution_steps=g.resolution_steps,
        escalation_matrix=g.escalation_matrix,
        required_evidence=g.required_evidence,
        applicable_priority=g.applicable_priority,
        citizen_response_template=g.citizen_response_template,
        is_verified=g.is_verified,
        verification_source=g.verification_source,
        verification_notes=g.verification_notes,
        is_active=g.is_active,
    )


@router.get("/escalations", response_model=AdminEscalationPage)
def list_escalations(
    session: SessionDep,
    admin: AdminUser,
    esc_status: Annotated[EscalationStatus | None, Query(alias="status")] = None,
    trigger: Annotated[EscalationTrigger | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminEscalationPage:
    conditions = []
    if esc_status is not None:
        conditions.append(EscalationRecord.status == esc_status)
    if trigger is not None:
        conditions.append(EscalationRecord.trigger == trigger)

    try:
        count_stmt = select(func.count()).select_from(EscalationRecord)
        stmt = select(EscalationRecord, Complaint).join(
            Complaint, EscalationRecord.complaint_id == Complaint.id
        )
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            stmt = stmt.where(*conditions)

        total = int(session.execute(count_stmt).scalar_one())
        rows = session.execute(
            stmt.order_by(EscalationRecord.created_at.desc()).offset(offset).limit(limit)
        ).all()
        dept_rows = session.execute(select(Department.id, Department.code)).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    dept_codes = dict(dept_rows)
    items = [
        AdminEscalationItem(
            escalation_id=esc.id,
            complaint_id=comp.id,
            complaint_reference_id=comp.reference_id,
            complaint_title=comp.title,
            complaint_status=comp.status,
            complaint_priority=comp.priority,
            escalation_level=esc.escalation_level,
            trigger=esc.trigger,
            status=esc.status,
            reason=esc.reason,
            recommended_action=esc.recommended_action,
            escalated_from_department_code=(
                dept_codes.get(esc.escalated_from_department_id)
                if esc.escalated_from_department_id
                else None
            ),
            escalated_to_department_code=(
                dept_codes.get(esc.escalated_to_department_id)
                if esc.escalated_to_department_id
                else None
            ),
            approved_by_user_id=esc.approved_by_user_id,
            rejection_reason=esc.rejection_reason,
            created_at=esc.created_at,
            approved_at=esc.approved_at,
            executed_at=esc.executed_at,
        )
        for esc, comp in rows
    ]
    return AdminEscalationPage(
        total=total, limit=limit, offset=offset, returned=len(items), items=items
    )


@router.post("/escalations/{escalation_id}/decision", response_model=AdminEscalationItem)
def decide_escalation(
    escalation_id: uuid.UUID,
    payload: AdminEscalationDecisionRequest,
    session: SessionDep,
    admin: AdminUser,
) -> AdminEscalationItem:
    cleaned_reason = payload.reason.strip() if payload.reason and payload.reason.strip() else None
    try:
        esc = session.get(EscalationRecord, escalation_id)
        if esc is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"escalation {escalation_id} not found"
            )
        comp = session.get(Complaint, esc.complaint_id)
        if comp is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"complaint {esc.complaint_id} not found"
            )
        if esc.status in {
            EscalationStatus.REJECTED,
            EscalationStatus.CANCELLED,
            EscalationStatus.EXECUTED,
        }:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"escalation in '{esc.status.value}' state cannot be modified",
            )

        target_dept_id = esc.escalated_to_department_id
        if payload.target_department_code:
            code = payload.target_department_code.strip().upper()
            target_dept = session.execute(
                select(Department).where(Department.code == code)
            ).scalar_one_or_none()
            if target_dept is None:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND, detail=f"department {code} not found"
                )
            target_dept_id = target_dept.id
            esc.escalated_to_department_id = target_dept_id

        now = datetime.now(UTC)
        previous_comp_status = comp.status
        if payload.decision == "approve":
            esc.status = EscalationStatus.APPROVED
            esc.approved_by_user_id = admin.id
            esc.approved_at = now
            if previous_comp_status not in TERMINAL_OR_SETTLED_STATUSES:
                comp.status = ComplaintStatus.ESCALATED
            summary_reason = f"Escalation level {esc.escalation_level} approved by admin" + (
                f": {cleaned_reason}" if cleaned_reason else ""
            )
        elif payload.decision == "execute":
            esc.status = EscalationStatus.EXECUTED
            esc.approved_by_user_id = esc.approved_by_user_id or admin.id
            esc.approved_at = esc.approved_at or now
            esc.executed_at = now
            if previous_comp_status not in TERMINAL_OR_SETTLED_STATUSES:
                comp.status = ComplaintStatus.ESCALATED
            if target_dept_id is not None:
                comp.current_department_id = target_dept_id
            summary_reason = f"Escalation level {esc.escalation_level} executed by admin" + (
                f": {cleaned_reason}" if cleaned_reason else ""
            )
        else:
            esc.status = EscalationStatus.REJECTED
            esc.rejection_reason = cleaned_reason or "Escalation rejected by administrator"
            summary_reason = (
                f"Escalation level {esc.escalation_level} rejected by admin: {esc.rejection_reason}"
            )

        session.add(
            ComplaintStatusHistory(
                complaint_id=comp.id,
                from_status=previous_comp_status,
                to_status=comp.status,
                changed_by_user_id=admin.id,
                reason=summary_reason,
                notes=cleaned_reason,
            )
        )
        session.commit()
        session.refresh(esc)
        session.refresh(comp)
        dept_rows = session.execute(select(Department.id, Department.code)).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    dept_codes = dict(dept_rows)
    return AdminEscalationItem(
        escalation_id=esc.id,
        complaint_id=comp.id,
        complaint_reference_id=comp.reference_id,
        complaint_title=comp.title,
        complaint_status=comp.status,
        complaint_priority=comp.priority,
        escalation_level=esc.escalation_level,
        trigger=esc.trigger,
        status=esc.status,
        reason=esc.reason,
        recommended_action=esc.recommended_action,
        escalated_from_department_code=(
            dept_codes.get(esc.escalated_from_department_id)
            if esc.escalated_from_department_id
            else None
        ),
        escalated_to_department_code=(
            dept_codes.get(esc.escalated_to_department_id)
            if esc.escalated_to_department_id
            else None
        ),
        approved_by_user_id=esc.approved_by_user_id,
        rejection_reason=esc.rejection_reason,
        created_at=esc.created_at,
        approved_at=esc.approved_at,
        executed_at=esc.executed_at,
    )


@router.get("/agent-logs", response_model=AdminAgentLogPage)
def list_agent_logs(
    session: SessionDep,
    admin: AdminUser,
    agent_name: Annotated[AgentName | None, Query()] = None,
    log_status: Annotated[AgentExecutionStatus | None, Query(alias="status")] = None,
    complaint_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AdminAgentLogPage:
    conditions = []
    if agent_name is not None:
        conditions.append(AgentExecutionLog.agent_name == agent_name)
    if log_status is not None:
        conditions.append(AgentExecutionLog.status == log_status)
    if complaint_id is not None:
        conditions.append(AgentExecutionLog.complaint_id == complaint_id)

    try:
        count_stmt = select(func.count()).select_from(AgentExecutionLog)
        stmt = select(AgentExecutionLog)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            stmt = stmt.where(*conditions)

        total = int(session.execute(count_stmt).scalar_one())
        rows = (
            session.execute(
                stmt.order_by(AgentExecutionLog.created_at.desc()).offset(offset).limit(limit)
            )
            .scalars()
            .all()
        )
        agg_rows = session.execute(
            select(
                AgentExecutionLog.agent_name,
                AgentExecutionLog.status,
                func.count(),
                func.avg(AgentExecutionLog.duration_ms),
            ).group_by(AgentExecutionLog.agent_name, AgentExecutionLog.status)
        ).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    summary_map: dict[AgentName, dict[str, Any]] = {}
    for ag_name, ag_status, cnt, avg_ms in agg_rows:
        entry = summary_map.setdefault(
            ag_name,
            {
                "agent_name": ag_name,
                "total_runs": 0,
                "succeeded": 0,
                "failed": 0,
                "awaiting_human": 0,
                "durations": [],
            },
        )
        entry["total_runs"] += int(cnt)
        if ag_status == AgentExecutionStatus.SUCCEEDED:
            entry["succeeded"] += int(cnt)
        elif ag_status == AgentExecutionStatus.FAILED:
            entry["failed"] += int(cnt)
        elif ag_status == AgentExecutionStatus.AWAITING_HUMAN:
            entry["awaiting_human"] += int(cnt)
        if avg_ms is not None:
            entry["durations"].append(float(avg_ms))

    summary_items = [
        AdminAgentSummaryItem(
            agent_name=val["agent_name"],
            total_runs=val["total_runs"],
            succeeded=val["succeeded"],
            failed=val["failed"],
            awaiting_human=val["awaiting_human"],
            avg_duration_ms=(
                round(sum(val["durations"]) / len(val["durations"]), 1)
                if val["durations"]
                else None
            ),
        )
        for val in sorted(summary_map.values(), key=lambda x: x["agent_name"].value)
    ]

    return AdminAgentLogPage(
        total=total,
        limit=limit,
        offset=offset,
        returned=len(rows),
        summary=summary_items,
        items=[
            AdminAgentLogItem(
                log_id=row.id,
                complaint_id=row.complaint_id,
                workflow_run_id=row.workflow_run_id,
                agent_name=row.agent_name,
                step_index=row.step_index,
                status=row.status,
                explanation=row.explanation,
                confidence=row.confidence,
                model_name=row.model_name,
                duration_ms=row.duration_ms,
                error_message=row.error_message,
                started_at=row.started_at,
                completed_at=row.completed_at,
            )
            for row in rows
        ],
    )


@router.get("/system-health", response_model=AdminSystemHealthResponse)
def get_admin_system_health(admin: AdminUser) -> AdminSystemHealthResponse:
    db_status = check_database()
    ollama = check_ollama_service()
    model_info = find_model(ollama, settings.ollama_model) if ollama.reachable else None

    return AdminSystemHealthResponse(
        checked_at=datetime.now(UTC),
        environment=settings.environment,
        database_connected=db_status.connected,
        database_name=db_status.database_name or settings.postgres_db,
        database_version=db_status.server_version,
        database_url_masked=settings.safe_database_url,
        database_detail=(
            db_status.error
            if db_status.error
            else ("PostgreSQL connected" if db_status.connected else "PostgreSQL unavailable")
        ),
        ollama_reachable=ollama.reachable,
        ollama_version=ollama.version,
        ollama_model_configured=settings.ollama_model,
        ollama_model_present=model_info is not None,
        ollama_detail=(
            ollama.error
            if ollama.error
            else (
                "Ollama reachable and model available"
                if model_info is not None
                else (
                    "Ollama reachable (configured model not present)"
                    if ollama.reachable
                    else "Ollama unavailable"
                )
            )
        ),
        agent_use_llm=settings.agent_use_llm,
        orchestration_enabled=settings.orchestration_enabled,
        evidence_storage_dir_exists=settings.evidence_storage_root.exists(),
    )


__all__ = [
    "AdminAgentLogItem",
    "AdminAgentLogPage",
    "AdminDepartmentItem",
    "AdminDepartmentPage",
    "AdminEscalationItem",
    "AdminEscalationPage",
    "AdminGuidelineItem",
    "AdminGuidelinePage",
    "AdminOfficerItem",
    "AdminOfficerPage",
    "AdminOverviewResponse",
    "AdminSystemHealthResponse",
    "AdminUserItem",
    "AdminUserPage",
    "router",
]
