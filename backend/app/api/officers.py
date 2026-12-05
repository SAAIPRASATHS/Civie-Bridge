"""Phase 7 officer dashboard endpoints.

    GET /api/officer/complaints                          -> OfficerComplaintPage
    GET /api/officer/complaints/{complaint_id}           -> OfficerComplaintDetail
    GET /api/officer/complaints/{complaint_id}/audit     -> OfficerAuditTrail
    GET /api/officer/review-queue                        -> OfficerComplaintPage
    GET /api/officer/departments                         -> DepartmentDirectoryPage

Every route is guarded by :data:`~app.api.deps.OfficerUser`, so the caller is
resolved from the signed session cookie and re-checked against the database
before the handler body runs. A citizen (or an anonymous caller) is refused on
the server regardless of what the browser chooses to render.

The dashboard is **read-only**. It surfaces exactly what the agent pipeline
recorded - the category, the priority, the suggested department, the potential
duplicate matches with their similarity reasons, the evidence analysis, the
pending human-review queue and the audit trail - and it never approves,
rejects, assigns, merges, resolves or closes anything. Those decisions remain
the exclusive job of the explicit Phase 4/5 officer action endpoints:

* ``POST /api/complaints/{id}/duplicates/review``  - the only writer of ``duplicate_of_id``
* ``POST /api/complaints/{id}/routing/decision``   - the only writer of ``current_department_id``
* ``POST /api/v1/workflow/{run_id}/resume``        - an acknowledgement, not an authorisation

Everything returned here is advisory and carries an explicit suggestion notice.
"""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.agents.duplicate import ComplaintSnapshot, DuplicateDetectionAgent
from app.agents.evidence import EvidenceImage
from app.agents.pipeline import get_pipeline
from app.agents.resolution import ResolutionAgent, ResolutionInput
from app.agents.routing import RoutingAgent, RoutingInput
from app.api.deps import OfficerUser, SessionDep
from app.core.lifecycle import validate_status_transition
from app.core.logging import get_logger
from app.core.storage import resolve_evidence_path, save_evidence_bytes
from app.core.uploads import UploadValidationError, validate_image_upload
from app.models.agent_execution_log import AgentExecutionLog
from app.models.assignment import ComplaintAssignment
from app.models.complaint import Complaint
from app.models.complaint_evidence import ComplaintEvidence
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
    EvidenceVerificationStatus,
)
from app.models.escalation import EscalationRecord
from app.models.feedback import ComplaintFeedback
from app.models.officer import Officer
from app.models.status_history import ComplaintStatusHistory
from app.models.user import User
from app.schemas.agent import (
    ANALYSIS_PROVENANCE,
    ClassificationResult,
    DuplicateDetectionResult,
    EvidenceAnalysisResult,
    IntakeResult,
    ResolutionRecommendation,
    RoutingRecommendation,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/api/officer", tags=["officer"])

#: Both routing and resolution are deterministic and hold no model client, so
#: one instance each is enough for the whole process.
_ROUTING_AGENT = RoutingAgent()
_RESOLUTION_AGENT = ResolutionAgent()

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100

#: Stored complaints read as the duplicate comparison set for one detail view.
CANDIDATE_SCAN_LIMIT = 100

#: Statuses that already reflect a human decision. Anything outside this set is
#: still waiting for an officer and therefore belongs in the review queue.
DECIDED_STATUSES: frozenset[ComplaintStatus] = frozenset(
    {
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.CLOSED,
        ComplaintStatus.REJECTED,
        ComplaintStatus.DUPLICATE,
    }
)

SUGGESTION_NOTICE = (
    "Everything shown here is AI-generated advisory output recorded by the agent "
    "pipeline. Category, priority, suggested department, duplicate matches and "
    "resolution steps are suggestions for a human officer. Nothing has been "
    "approved, rejected, assigned, merged, resolved or closed automatically."
)


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class OfficerComplaintSummary(BaseModel):
    """One complaint as it appears in the officer list and queue."""

    model_config = ConfigDict(extra="forbid")

    complaint_id: uuid.UUID
    reference_id: str
    title: str | None = None
    status: ComplaintStatus
    pending_human_review: bool = Field(
        description="True when this complaint still awaits an officer decision."
    )

    category: ComplaintCategory | None = None
    priority: ComplaintPriority | None = None
    language: ComplaintLanguage
    ward: str | None = None
    location_text: str | None = None

    #: AI-suggested / approved department, with the column it came from.
    recommended_department_code: str | None = None
    recommended_department_name: str | None = None
    department_is_approved: bool = Field(
        default=False, description="True when an officer has approved the routing."
    )

    classification_confidence: float | None = None
    urgency_score: float | None = None

    reported_at: datetime | None = None
    submitted_at: datetime | None = None
    sla_due_at: datetime | None = None
    sla_breached: bool = False

    is_duplicate: bool = False
    duplicate_of_reference: str | None = None
    duplicate_similarity: float | None = None
    needs_clarification: bool = False
    evidence_count: int = 0


class OfficerComplaintPage(BaseModel):
    """A page of complaints, newest first."""

    model_config = ConfigDict(extra="forbid")

    total: int
    limit: int
    offset: int
    returned: int
    items: list[OfficerComplaintSummary] = Field(default_factory=list)
    suggestion_notice: str = SUGGESTION_NOTICE


class OfficerCitizenAccount(BaseModel):
    """The complaint's author, limited to what the dashboard needs.

    Deliberately excludes the email address and any credential field: an officer
    does not need a citizen's sign-in identity to triage a complaint.
    """

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID | None = None
    display_name: str | None = None
    preferred_language: str | None = None
    is_synthetic: bool = Field(
        description="True for a seeded prototype account, false for a real portal registration."
    )


class OfficerEvidenceItem(BaseModel):
    """Stored evidence metadata joined to its AI analysis, when one exists."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: uuid.UUID
    file_name: str
    evidence_kind: str = "submission"
    mime_type: str | None = None
    file_size_bytes: int | None = None
    sha256_digest: str | None = None
    caption: str | None = None

    verification_status: EvidenceVerificationStatus
    relevance_score: float | None = None
    requires_manual_review: bool = False
    verification_notes: str | None = None
    agent_explanation: str | None = None
    analysis_model: str | None = None
    reviewed_by_user_id: uuid.UUID | None = None
    uploaded_at: datetime | None = None
    file_available: bool = False
    download_url: str | None = None

    analysis: EvidenceAnalysisResult | None = Field(
        default=None, description="The full analysis record from the agent step, when stored."
    )


class OfficerFeedbackItem(BaseModel):
    """Citizen satisfaction feedback attached after resolution."""

    model_config = ConfigDict(extra="forbid")

    feedback_id: uuid.UUID
    rating: int
    comment: str | None = None
    would_reopen: bool = False
    submitted_at: datetime


class OfficerAssignmentItem(BaseModel):
    """One routing recommendation and its recorded human outcome."""

    model_config = ConfigDict(extra="forbid")

    assignment_id: uuid.UUID
    department_code: str | None = None
    department_name: str | None = None
    officer_id: uuid.UUID | None = None

    ai_recommended_department_code: str | None = None
    ai_confidence: float | None = None
    ai_explanation: str | None = None

    approval_status: AssignmentApprovalStatus
    assigned_by_user_id: uuid.UUID | None = None
    approved_by_user_id: uuid.UUID | None = None
    approved_at: datetime | None = None
    rejection_reason: str | None = None
    notes: str | None = None
    created_at: datetime | None = None


class OfficerAgentStep(BaseModel):
    """One recorded agent step, for the dashboard's observability panel."""

    model_config = ConfigDict(extra="forbid")

    agent_name: AgentName
    step_index: int | None = None
    status: AgentExecutionStatus
    explanation: str | None = None
    confidence: float | None = None
    model_name: str | None = None
    duration_ms: int | None = None
    workflow_run_id: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class OfficerStatusEvent(BaseModel):
    """One append-only status transition from the audit trail."""

    model_config = ConfigDict(extra="forbid")

    history_id: uuid.UUID
    from_status: ComplaintStatus | None = None
    to_status: ComplaintStatus
    changed_by_user_id: uuid.UUID | None = None
    changed_by_agent: str | None = None
    reason: str | None = None
    notes: str | None = None
    changed_at: datetime | None = None


class OfficerAuditTrail(BaseModel):
    """The complaint's full audit history and status information."""

    model_config = ConfigDict(extra="forbid")

    complaint_id: uuid.UUID
    reference_id: str
    current_status: ComplaintStatus
    status_history: list[OfficerStatusEvent] = Field(default_factory=list)
    assignments: list[OfficerAssignmentItem] = Field(default_factory=list)
    agent_steps: list[OfficerAgentStep] = Field(default_factory=list)


class OfficerComplaintDetail(BaseModel):
    """One complaint with every stored agent result, for the officer dashboard."""

    model_config = ConfigDict(extra="forbid")

    complaint: OfficerComplaintSummary
    citizen_account: OfficerCitizenAccount

    original_text: str = Field(description="The citizen's words, preserved verbatim.")
    normalized_text: str | None = None
    clarification_question: str | None = None
    clarification_response: str | None = None
    clarification_responded_at: datetime | None = None
    resolution_notes: str | None = None
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    feedback: OfficerFeedbackItem | None = None

    intake: IntakeResult | None = None
    classification: ClassificationResult | None = None
    recommended_department: RoutingRecommendation | None = None
    resolution: ResolutionRecommendation | None = None
    duplicate_matches: DuplicateDetectionResult | None = None

    evidence: list[OfficerEvidenceItem] = Field(default_factory=list)
    assignments: list[OfficerAssignmentItem] = Field(default_factory=list)
    status_history: list[OfficerStatusEvent] = Field(default_factory=list)
    agent_steps: list[OfficerAgentStep] = Field(default_factory=list)

    #: Route the officer must call to actually approve or reject a decision.
    decision_endpoints: dict[str, str] = Field(default_factory=dict)

    suggestion_notice: str = SUGGESTION_NOTICE
    provenance: str = ANALYSIS_PROVENANCE


class OfficerDirectorySummary(BaseModel):
    """Active available officer option within a department, for assignment dropdowns."""

    model_config = ConfigDict(extra="forbid")

    officer_id: uuid.UUID
    user_id: uuid.UUID
    full_name: str
    employee_code: str
    designation: str | None = None
    is_available: bool
    active_load: int = 0
    max_active_cases: int


class DepartmentDirectoryItem(BaseModel):
    """One prototype department, for the dashboard's filter and display."""

    model_config = ConfigDict(extra="forbid")

    department_id: uuid.UUID
    code: str
    name: str
    category: ComplaintCategory
    jurisdiction: str | None = None
    is_active: bool
    is_prototype_data: bool = True
    officers: list[OfficerDirectorySummary] = Field(default_factory=list)


class DepartmentDirectoryPage(BaseModel):
    """The controlled routing directory. Never invented - read from the table."""

    model_config = ConfigDict(extra="forbid")

    total: int
    items: list[DepartmentDirectoryItem] = Field(default_factory=list)
    provenance: str = ANALYSIS_PROVENANCE


class AnalyticsBucket(BaseModel):
    """One labelled count in an analytics breakdown."""

    model_config = ConfigDict(extra="forbid")

    key: str
    label: str
    count: int


class AnalyticsTrendPoint(BaseModel):
    """One day's count in a time series."""

    model_config = ConfigDict(extra="forbid")

    period: str = Field(description="The day, as an ISO-8601 date.")
    count: int


class OfficerAnalytics(BaseModel):
    """Aggregate workload and outcome figures for the dashboard charts.

    Every figure is a straight count over the stored complaints; none of them is
    a verified government statistic and the prototype provenance notice is
    returned alongside them.
    """

    model_config = ConfigDict(extra="forbid")

    generated_at: datetime
    window_days: int = Field(description="The trend window, in days.")
    total_complaints: int
    pending_review: int = Field(description="Complaints still awaiting an officer decision.")
    decided: int = Field(description="Complaints already carrying a human decision.")
    sla_breached: int
    awaiting_triage: int = Field(
        description="Complaints with no recorded category; a human must triage them."
    )
    unassigned: int = Field(description="Complaints with no approved department.")
    by_status: list[AnalyticsBucket] = Field(default_factory=list)
    by_category: list[AnalyticsBucket] = Field(default_factory=list)
    by_priority: list[AnalyticsBucket] = Field(default_factory=list)
    by_language: list[AnalyticsBucket] = Field(default_factory=list)
    by_department: list[AnalyticsBucket] = Field(default_factory=list)
    submitted_trend: list[AnalyticsTrendPoint] = Field(default_factory=list)
    resolved_trend: list[AnalyticsTrendPoint] = Field(default_factory=list)
    provenance: str = ANALYSIS_PROVENANCE


class ResolutionEvidenceUpload(BaseModel):
    """Optional resolution proof image attached by an officer when resolving."""

    model_config = ConfigDict(extra="forbid")

    file_name: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1)
    content_type: str | None = None


class OfficerStatusUpdateRequest(BaseModel):
    """Officer-initiated complaint status transition with mandatory audit reason."""

    model_config = ConfigDict(extra="forbid")

    target_status: ComplaintStatus
    reason: str = Field(min_length=1, max_length=1000)
    notes: str | None = Field(default=None, max_length=4000)
    clarification_question: str | None = Field(default=None, max_length=2000)
    resolution_notes: str | None = Field(default=None, max_length=4000)
    resolution_evidence: ResolutionEvidenceUpload | None = None

    @model_validator(mode="after")
    def _validate_requirements(self) -> OfficerStatusUpdateRequest:
        if not self.reason.strip():
            raise ValueError("reason must not be blank")
        if self.target_status == ComplaintStatus.AWAITING_CLARIFICATION and not (
            self.clarification_question and self.clarification_question.strip()
        ):
            raise ValueError(
                "clarification_question is required when moving to awaiting_clarification"
            )
        if self.target_status == ComplaintStatus.RESOLVED and not (
            self.resolution_notes and self.resolution_notes.strip()
        ):
            raise ValueError("resolution_notes is required when resolving a complaint")
        return self


class OfficerStatusUpdateResponse(BaseModel):
    """Recorded status transition outcome."""

    model_config = ConfigDict(extra="forbid")

    complaint_id: uuid.UUID
    reference_id: str
    previous_status: ComplaintStatus
    status: ComplaintStatus
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    history_id: uuid.UUID
    resolution_evidence_id: uuid.UUID | None = None
    message: str


class OfficerEvidenceReviewRequest(BaseModel):
    """Manual human review decision on an evidence attachment."""

    model_config = ConfigDict(extra="forbid")

    verification_status: EvidenceVerificationStatus
    requires_manual_review: bool | None = None
    verification_notes: str | None = Field(default=None, max_length=2000)


class OfficerEscalationCreateRequest(BaseModel):
    """Manual officer request to escalate a complaint for supervisor/admin review."""

    model_config = ConfigDict(extra="forbid")

    trigger: EscalationTrigger = EscalationTrigger.MANUAL
    level: int = Field(default=1, ge=1, le=5)
    reason: str = Field(min_length=1, max_length=1000)
    recommended_action: str | None = Field(default=None, max_length=1000)
    escalated_to_department_code: str | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _validate_reason(self) -> OfficerEscalationCreateRequest:
        if not self.reason.strip():
            raise ValueError("reason must not be blank")
        return self


class OfficerEscalationItem(BaseModel):
    """One recorded escalation entry attached to a complaint."""

    model_config = ConfigDict(extra="forbid")

    escalation_id: uuid.UUID
    complaint_id: uuid.UUID
    level: int
    trigger: EscalationTrigger
    status: EscalationStatus
    reason: str
    recommended_action: str | None = None
    escalated_from_department_code: str | None = None
    escalated_to_department_code: str | None = None
    approved_by_user_id: uuid.UUID | None = None
    rejection_reason: str | None = None
    escalated_at: datetime
    approved_at: datetime | None = None
    executed_at: datetime | None = None


class OfficerEscalationPage(BaseModel):
    """Escalation history for one complaint."""

    model_config = ConfigDict(extra="forbid")

    total: int
    items: list[OfficerEscalationItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _database_unavailable(exc: SQLAlchemyError) -> HTTPException:
    logger.warning("Officer endpoint database error: %s", exc)
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"database unavailable: {type(exc).__name__}",
    )


def _duplicate_agent() -> DuplicateDetectionAgent:
    """The shared pipeline's duplicate agent, so inference state is not duplicated."""
    return get_pipeline().duplicate


def _snapshot_of(complaint: Complaint) -> ComplaintSnapshot:
    return ComplaintSnapshot(
        text=complaint.normalized_description or complaint.description,
        reference_id=complaint.reference_id,
        category=complaint.category,
        ward=complaint.ward,
        latitude=complaint.latitude,
        longitude=complaint.longitude,
    )


def _summary(
    complaint: Complaint,
    *,
    department: Department | None = None,
    duplicate_reference: str | None = None,
    evidence_count: int = 0,
    department_is_approved: bool = False,
) -> OfficerComplaintSummary:
    return OfficerComplaintSummary(
        complaint_id=complaint.id,
        reference_id=complaint.reference_id,
        title=complaint.title,
        status=complaint.status,
        pending_human_review=complaint.status not in DECIDED_STATUSES,
        category=complaint.category,
        priority=complaint.priority,
        language=complaint.language,
        ward=complaint.ward,
        location_text=complaint.location_text,
        recommended_department_code=department.code if department else None,
        recommended_department_name=department.name if department else None,
        department_is_approved=department_is_approved,
        classification_confidence=complaint.classification_confidence,
        urgency_score=complaint.urgency_score,
        reported_at=complaint.reported_at,
        submitted_at=complaint.submitted_at,
        sla_due_at=complaint.sla_due_at,
        sla_breached=complaint.sla_breached,
        is_duplicate=complaint.duplicate_of_id is not None,
        duplicate_of_reference=duplicate_reference,
        duplicate_similarity=complaint.duplicate_similarity,
        needs_clarification=complaint.needs_clarification,
        evidence_count=evidence_count,
    )


def _status_event(row: ComplaintStatusHistory) -> OfficerStatusEvent:
    return OfficerStatusEvent(
        history_id=row.id,
        from_status=row.from_status,
        to_status=row.to_status,
        changed_by_user_id=row.changed_by_user_id,
        changed_by_agent=row.changed_by_agent,
        reason=row.reason,
        notes=row.notes,
        changed_at=row.changed_at,
    )


def _agent_step(row: AgentExecutionLog) -> OfficerAgentStep:
    return OfficerAgentStep(
        agent_name=row.agent_name,
        step_index=row.step_index,
        status=row.status,
        explanation=row.explanation,
        confidence=row.confidence,
        model_name=row.model_name,
        duration_ms=row.duration_ms,
        workflow_run_id=row.workflow_run_id,
        started_at=row.started_at,
        completed_at=row.completed_at,
    )


def _parse(entry: AgentExecutionLog | None, model: type[BaseModel]):
    """Rebuild a stored agent result, or ``None`` when it is absent or malformed."""
    if entry is None or entry.output_payload is None:
        return None
    try:
        return model.model_validate(entry.output_payload)
    except ValueError:
        return None


def _stored_results(rows: list[AgentExecutionLog]) -> dict[AgentName, AgentExecutionLog]:
    """Index the last stored result per agent; evidence steps are read separately."""
    return {row.agent_name: row for row in rows if row.output_payload}


def _stored_evidence_results(rows: list[AgentExecutionLog]) -> list[EvidenceAnalysisResult]:
    """Every evidence step, in order: one image produces one analysis record."""
    results = []
    for row in rows:
        if row.agent_name is not AgentName.EVIDENCE_VERIFICATION:
            continue
        parsed = _parse(row, EvidenceAnalysisResult)
        if parsed is not None:
            results.append(parsed)
    return results


def _summarize_page_rows(
    session, rows: list[tuple[Complaint, Department | None]]
) -> list[OfficerComplaintSummary]:
    identifiers = [complaint.id for complaint, _ in rows]
    evidence_counts: dict[uuid.UUID, int] = {}
    approved_ids: set[uuid.UUID] = set()
    if identifiers:
        evidence_counts = dict(
            session.execute(
                select(ComplaintEvidence.complaint_id, func.count())
                .where(ComplaintEvidence.complaint_id.in_(identifiers))
                .group_by(ComplaintEvidence.complaint_id)
            ).all()
        )
        approved_ids = set(
            session.execute(
                select(ComplaintAssignment.complaint_id)
                .where(
                    ComplaintAssignment.complaint_id.in_(identifiers),
                    ComplaintAssignment.approval_status == AssignmentApprovalStatus.APPROVED,
                )
                .distinct()
            ).scalars()
        )
    return [
        _summary(
            complaint,
            department=department,
            evidence_count=evidence_counts.get(complaint.id, 0),
            department_is_approved=complaint.id in approved_ids,
        )
        for complaint, department in rows
    ]


def _duplicate_reference_for(session, complaint: Complaint) -> str | None:
    if complaint.duplicate_of_id is None:
        return None
    return session.execute(
        select(Complaint.reference_id).where(Complaint.id == complaint.duplicate_of_id)
    ).scalar_one_or_none()


def _department_of(session, department_id: uuid.UUID | None) -> Department | None:
    if department_id is None:
        return None
    return session.get(Department, department_id)


def _approved_assignment(session, complaint_id: uuid.UUID) -> ComplaintAssignment | None:
    return session.execute(
        select(ComplaintAssignment)
        .where(
            ComplaintAssignment.complaint_id == complaint_id,
            ComplaintAssignment.approval_status == AssignmentApprovalStatus.APPROVED,
        )
        .order_by(ComplaintAssignment.approved_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def _assignment_item(
    session, row: ComplaintAssignment, department: Department | None
) -> OfficerAssignmentItem:
    recommended = _department_of(session, row.ai_recommended_department_id)
    return OfficerAssignmentItem(
        assignment_id=row.id,
        department_code=department.code if department else None,
        department_name=department.name if department else None,
        officer_id=row.officer_id,
        ai_recommended_department_code=recommended.code if recommended else None,
        ai_confidence=row.ai_confidence,
        ai_explanation=row.ai_explanation,
        approval_status=row.approval_status,
        assigned_by_user_id=row.assigned_by_user_id,
        approved_by_user_id=row.approved_by_user_id,
        approved_at=row.approved_at,
        rejection_reason=row.rejection_reason,
        notes=row.notes,
        created_at=row.created_at,
    )


def _citizen_account(session, complaint: Complaint) -> OfficerCitizenAccount:
    if complaint.citizen_id is None:
        return OfficerCitizenAccount(is_synthetic=complaint.is_synthetic)
    user = session.get(User, complaint.citizen_id)
    if user is None:
        return OfficerCitizenAccount(is_synthetic=complaint.is_synthetic)
    return OfficerCitizenAccount(
        user_id=user.id,
        display_name=user.full_name,
        preferred_language=user.preferred_language,
        is_synthetic=complaint.is_synthetic,
    )


def _humanize(value: str) -> str:
    """Turn a stored enum value into a short display label."""
    return value.replace("_", " ").replace("-", " ").title()


def _buckets(counts: dict) -> list[AnalyticsBucket]:
    """Convert a ``{column_value: count}`` mapping into count-ordered buckets.

    A ``None`` key - an unclassified category or an unassigned priority - is
    surfaced explicitly rather than dropped, so the dashboard can show the
    complaints that still need a human's judgement.
    """
    buckets = []
    for key, count in counts.items():
        if key is None:
            buckets.append(AnalyticsBucket(key="unspecified", label="Unspecified", count=count))
        else:
            value = key.value if hasattr(key, "value") else str(key)
            buckets.append(AnalyticsBucket(key=value, label=_humanize(value), count=count))
    buckets.sort(key=lambda bucket: bucket.count, reverse=True)
    return buckets


def _trend(rows) -> list[AnalyticsTrendPoint]:
    """Convert ``(day, count)`` rows into ISO-dated trend points, oldest first."""
    return [
        AnalyticsTrendPoint(period=period.date().isoformat(), count=count)
        for period, count in rows
        if period is not None
    ]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/complaints",
    response_model=OfficerComplaintPage,
    summary="List complaints for the officer dashboard",
    description=(
        "Paginated, filterable list of complaints, newest first. Filters cover "
        "status, priority, category, department, ward, language, the assigned "
        "department, and free-text search over the reference id and location. "
        "Read-only: no filter changes a complaint."
    ),
)
def list_complaints(
    session: SessionDep,
    officer: OfficerUser,
    complaint_status: Annotated[list[ComplaintStatus] | None, Query(alias="status")] = None,
    priority: Annotated[ComplaintPriority | None, Query()] = None,
    category: Annotated[ComplaintCategory | None, Query()] = None,
    department_id: Annotated[uuid.UUID | None, Query()] = None,
    ward: Annotated[str | None, Query(max_length=80)] = None,
    language: Annotated[ComplaintLanguage | None, Query()] = None,
    pending_review_only: Annotated[
        bool,
        Query(description="Restrict to complaints still awaiting an officer decision."),
    ] = False,
    search: Annotated[
        str | None,
        Query(
            max_length=120, description="Match reference id, title, description, ward or location."
        ),
    ] = None,
    date_from: Annotated[
        datetime | None, Query(description="Filter reported_at >= ISO-8601 timestamp.")
    ] = None,
    date_to: Annotated[
        datetime | None, Query(description="Filter reported_at <= ISO-8601 timestamp.")
    ] = None,
    sort_by: Annotated[
        Literal["reported_at", "submitted_at", "priority", "sla_due_at", "status"],
        Query(description="Column to sort results by."),
    ] = "reported_at",
    sort_dir: Annotated[Literal["asc", "desc"], Query(description="Sort direction.")] = "desc",
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OfficerComplaintPage:
    statement = select(Complaint, Department).outerjoin(
        Department, Complaint.current_department_id == Department.id
    )
    count_statement = select(func.count()).select_from(Complaint)

    conditions = []
    if complaint_status:
        conditions.append(Complaint.status.in_(complaint_status))
    if pending_review_only:
        conditions.append(Complaint.status.notin_(DECIDED_STATUSES))
    if priority is not None:
        conditions.append(Complaint.priority == priority)
    if category is not None:
        conditions.append(Complaint.category == category)
    if department_id is not None:
        conditions.append(Complaint.current_department_id == department_id)
    if ward is not None:
        conditions.append(Complaint.ward == ward)
    if language is not None:
        conditions.append(Complaint.language == language)
    if date_from is not None:
        conditions.append(Complaint.reported_at >= date_from)
    if date_to is not None:
        conditions.append(Complaint.reported_at <= date_to)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                Complaint.reference_id.ilike(pattern),
                func.coalesce(Complaint.title, "").ilike(pattern),
                Complaint.description.ilike(pattern),
                func.coalesce(Complaint.location_text, "").ilike(pattern),
                func.coalesce(Complaint.ward, "").ilike(pattern),
            )
        )
    if conditions:
        statement = statement.where(*conditions)
        count_statement = count_statement.where(*conditions)

    sort_columns = {
        "reported_at": Complaint.reported_at,
        "submitted_at": Complaint.submitted_at,
        "priority": Complaint.priority,
        "sla_due_at": Complaint.sla_due_at,
        "status": Complaint.status,
    }
    sort_col = sort_columns[sort_by]
    order_clause = (
        sort_col.asc().nulls_last() if sort_dir == "asc" else sort_col.desc().nulls_last()
    )

    try:
        total = session.execute(count_statement).scalar_one()
        rows = session.execute(
            statement.order_by(order_clause, Complaint.reported_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        items = _summarize_page_rows(session, rows)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return OfficerComplaintPage(
        total=total,
        limit=limit,
        offset=offset,
        returned=len(items),
        items=items,
    )


@router.get(
    "/review-queue",
    response_model=OfficerComplaintPage,
    summary="Complaints awaiting a human decision",
    description=(
        "The pending human-review queue: every complaint whose status is not yet "
        "a decided state. Read-only - it lists what a human still has to look at "
        "and changes nothing."
    ),
)
def review_queue(
    session: SessionDep,
    officer: OfficerUser,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OfficerComplaintPage:
    try:
        total = session.execute(
            select(func.count())
            .select_from(Complaint)
            .where(Complaint.status.notin_(DECIDED_STATUSES))
        ).scalar_one()
        rows = session.execute(
            select(Complaint, Department)
            .outerjoin(Department, Complaint.current_department_id == Department.id)
            .where(Complaint.status.notin_(DECIDED_STATUSES))
            .order_by(Complaint.reported_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        items = _summarize_page_rows(session, rows)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return OfficerComplaintPage(
        total=total, limit=limit, offset=offset, returned=len(items), items=items
    )


@router.get(
    "/departments",
    response_model=DepartmentDirectoryPage,
    summary="The prototype department directory",
    description=(
        "The controlled directory the routing agent reads from. Returned so the "
        "dashboard can populate its filters and label a recommended department. "
        "Every row is prototype data, flagged as such."
    ),
)
def list_departments(session: SessionDep, officer: OfficerUser) -> DepartmentDirectoryPage:
    try:
        rows = session.execute(select(Department).order_by(Department.code)).scalars().all()
        officer_rows = session.execute(
            select(Officer, User)
            .join(User, Officer.user_id == User.id)
            .where(Officer.is_available.is_(True), User.is_active.is_(True))
            .order_by(User.full_name)
        ).all()
        load_rows = session.execute(
            select(ComplaintAssignment.officer_id, func.count())
            .join(Complaint, ComplaintAssignment.complaint_id == Complaint.id)
            .where(
                ComplaintAssignment.officer_id.is_not(None),
                ComplaintAssignment.approval_status.in_(
                    (AssignmentApprovalStatus.APPROVED, AssignmentApprovalStatus.REASSIGNED)
                ),
                Complaint.status.notin_(
                    (
                        ComplaintStatus.RESOLVED,
                        ComplaintStatus.CLOSED,
                        ComplaintStatus.REJECTED,
                        ComplaintStatus.DUPLICATE,
                    )
                ),
            )
            .group_by(ComplaintAssignment.officer_id)
        ).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    load_by_officer = {off_id: int(cnt) for off_id, cnt in load_rows}
    officers_by_dept: dict[uuid.UUID, list[OfficerDirectorySummary]] = {}
    for officer_row, user_row in officer_rows:
        officers_by_dept.setdefault(officer_row.department_id, []).append(
            OfficerDirectorySummary(
                officer_id=officer_row.id,
                user_id=user_row.id,
                full_name=user_row.full_name,
                employee_code=officer_row.employee_code,
                designation=officer_row.designation,
                is_available=officer_row.is_available,
                active_load=load_by_officer.get(officer_row.id, 0),
                max_active_cases=officer_row.max_active_cases,
            )
        )

    return DepartmentDirectoryPage(
        total=len(rows),
        items=[
            DepartmentDirectoryItem(
                department_id=row.id,
                code=row.code,
                name=row.name,
                category=row.category,
                jurisdiction=row.jurisdiction,
                is_active=row.is_active,
                is_prototype_data=row.is_prototype_data,
                officers=officers_by_dept.get(row.id, []),
            )
            for row in rows
        ],
    )


@router.get(
    "/analytics",
    response_model=OfficerAnalytics,
    summary="Aggregate workload and outcome figures",
    description=(
        "Server-side aggregation over the whole complaint table: totals, the "
        "pending-review count, the status, category, priority and language "
        "breakdowns, per-department workload and a daily submitted/resolved "
        "trend. Read-only, and the figures describe the stored prototype data "
        "rather than any verified government statistic."
    ),
)
def get_analytics(
    session: SessionDep,
    officer: OfficerUser,
    window_days: Annotated[int, Query(ge=7, le=365, description="Trend window in days.")] = 30,
) -> OfficerAnalytics:
    since = datetime.now(UTC) - timedelta(days=window_days)
    try:

        def count_where(*conditions) -> int:
            statement = select(func.count()).select_from(Complaint)
            if conditions:
                statement = statement.where(*conditions)
            return session.execute(statement).scalar_one()

        def breakdown(column) -> dict:
            return dict(session.execute(select(column, func.count()).group_by(column)).all())

        total = count_where()
        pending = count_where(Complaint.status.notin_(DECIDED_STATUSES))
        sla_breached = count_where(Complaint.sla_breached.is_(True))
        awaiting_triage = count_where(Complaint.category.is_(None))
        unassigned = count_where(Complaint.current_department_id.is_(None))

        by_status = breakdown(Complaint.status)
        by_category = breakdown(Complaint.category)
        by_priority = breakdown(Complaint.priority)
        by_language = breakdown(Complaint.language)

        department_rows = session.execute(
            select(Department.code, Department.name, func.count(Complaint.id))
            .join(Complaint, Complaint.current_department_id == Department.id)
            .group_by(Department.code, Department.name)
            .order_by(func.count(Complaint.id).desc())
        ).all()

        submitted_expr = func.date_trunc("day", Complaint.reported_at)
        submitted_rows = session.execute(
            select(submitted_expr, func.count())
            .where(Complaint.reported_at >= since)
            .group_by(submitted_expr)
            .order_by(submitted_expr)
        ).all()

        resolved_expr = func.date_trunc("day", ComplaintStatusHistory.changed_at)
        resolved_rows = session.execute(
            select(resolved_expr, func.count())
            .where(
                ComplaintStatusHistory.to_status.in_(
                    [ComplaintStatus.RESOLVED, ComplaintStatus.CLOSED]
                ),
                ComplaintStatusHistory.changed_at >= since,
            )
            .group_by(resolved_expr)
            .order_by(resolved_expr)
        ).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return OfficerAnalytics(
        generated_at=datetime.now(UTC),
        window_days=window_days,
        total_complaints=total,
        pending_review=pending,
        decided=total - pending,
        sla_breached=sla_breached,
        awaiting_triage=awaiting_triage,
        unassigned=unassigned,
        by_status=_buckets(by_status),
        by_category=_buckets(by_category),
        by_priority=_buckets(by_priority),
        by_language=_buckets(by_language),
        by_department=[
            AnalyticsBucket(key=code, label=name, count=count)
            for code, name, count in department_rows
        ],
        submitted_trend=_trend(submitted_rows),
        resolved_trend=_trend(resolved_rows),
    )


def _evidence_item(
    row: ComplaintEvidence,
    analysis: EvidenceAnalysisResult | None = None,
) -> OfficerEvidenceItem:
    available = resolve_evidence_path(row.storage_path) is not None
    return OfficerEvidenceItem(
        evidence_id=row.id,
        file_name=row.file_name,
        evidence_kind=row.evidence_kind,
        mime_type=row.mime_type,
        file_size_bytes=row.file_size_bytes,
        sha256_digest=row.sha256_digest,
        caption=row.caption,
        verification_status=row.verification_status,
        relevance_score=row.relevance_score,
        requires_manual_review=row.requires_manual_review,
        verification_notes=row.verification_notes,
        agent_explanation=row.agent_explanation,
        analysis_model=row.analysis_model,
        reviewed_by_user_id=row.reviewed_by_user_id,
        uploaded_at=row.uploaded_at,
        file_available=available,
        download_url=f"/api/evidence/{row.id}/file" if available else None,
        analysis=analysis,
    )


def _escalation_item(
    row: EscalationRecord,
    dept_codes: dict[uuid.UUID, str],
) -> OfficerEscalationItem:
    return OfficerEscalationItem(
        escalation_id=row.id,
        complaint_id=row.complaint_id,
        level=row.escalation_level,
        trigger=row.trigger,
        status=row.status,
        reason=row.reason,
        recommended_action=row.recommended_action,
        escalated_from_department_code=(
            dept_codes.get(row.escalated_from_department_id)
            if row.escalated_from_department_id
            else None
        ),
        escalated_to_department_code=(
            dept_codes.get(row.escalated_to_department_id)
            if row.escalated_to_department_id
            else None
        ),
        approved_by_user_id=row.approved_by_user_id,
        rejection_reason=row.rejection_reason,
        escalated_at=row.created_at,
        approved_at=row.approved_at,
        executed_at=row.executed_at,
    )


@router.get(
    "/complaints/{complaint_id}",
    response_model=OfficerComplaintDetail,
    summary="Full detail view of one complaint",
    description=(
        "Bundles the citizen's verbatim text, the stored intake and classification "
        "results, a fresh routing and resolution recommendation, the ranked "
        "potential duplicate matches with their similarity reasons, the evidence "
        "analysis, the assignment history and the audit trail. Read-only - the "
        "approval and rejection routes are named in ``decision_endpoints`` but "
        "are never called from here."
    ),
)
def get_complaint_detail(
    complaint_id: uuid.UUID, session: SessionDep, officer: OfficerUser
) -> OfficerComplaintDetail:
    try:
        complaint = session.get(Complaint, complaint_id)
        if complaint is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"complaint {complaint_id} not found"
            )

        department = _department_of(session, complaint.current_department_id)
        approved = _approved_assignment(session, complaint.id)

        logs = (
            session.execute(
                select(AgentExecutionLog)
                .where(AgentExecutionLog.complaint_id == complaint.id)
                .order_by(AgentExecutionLog.step_index)
            )
            .scalars()
            .all()
        )
        evidence_rows = (
            session.execute(
                select(ComplaintEvidence)
                .where(ComplaintEvidence.complaint_id == complaint.id)
                .order_by(ComplaintEvidence.uploaded_at)
            )
            .scalars()
            .all()
        )
        assignment_rows = (
            session.execute(
                select(ComplaintAssignment)
                .where(ComplaintAssignment.complaint_id == complaint.id)
                .order_by(ComplaintAssignment.created_at)
            )
            .scalars()
            .all()
        )
        history_rows = (
            session.execute(
                select(ComplaintStatusHistory)
                .where(ComplaintStatusHistory.complaint_id == complaint.id)
                .order_by(ComplaintStatusHistory.changed_at)
            )
            .scalars()
            .all()
        )
        feedback_row = session.execute(
            select(ComplaintFeedback).where(ComplaintFeedback.complaint_id == complaint.id)
        ).scalar_one_or_none()

        candidates = (
            session.execute(
                select(Complaint)
                .where(Complaint.id != complaint.id)
                .order_by(Complaint.reported_at.desc())
                .limit(CANDIDATE_SCAN_LIMIT)
            )
            .scalars()
            .all()
        )
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    stored = _stored_results(logs)
    duplicate_result = _duplicate_agent().run(
        _snapshot_of(complaint), [_snapshot_of(row) for row in candidates]
    )
    routing_result = _ROUTING_AGENT.run(
        RoutingInput(
            text=complaint.normalized_description or complaint.description,
            category=complaint.category,
            ward=complaint.ward,
            location_text=complaint.location_text,
            latitude=complaint.latitude,
            longitude=complaint.longitude,
        )
    )
    resolution_result = _RESOLUTION_AGENT.run(
        ResolutionInput(
            text=complaint.normalized_description or complaint.description,
            category=complaint.category,
            ward=complaint.ward,
            available_evidence=tuple(row.file_name for row in evidence_rows),
        )
    )

    analyses_by_file = {}
    for analysis in _stored_evidence_results(logs):
        if analysis.file_name:
            analyses_by_file[analysis.file_name] = analysis
    evidence_items = [
        _evidence_item(row, analyses_by_file.get(row.file_name)) for row in evidence_rows
    ]

    assignment_items = []
    for row in assignment_rows:
        assignment_items.append(
            _assignment_item(session, row, _department_of(session, row.department_id))
        )

    return OfficerComplaintDetail(
        complaint=_summary(
            complaint,
            department=department,
            duplicate_reference=_duplicate_reference_for(session, complaint),
            evidence_count=len(evidence_rows),
            department_is_approved=approved is not None,
        ),
        citizen_account=_citizen_account(session, complaint),
        original_text=complaint.description,
        normalized_text=complaint.normalized_description,
        clarification_question=complaint.clarification_question,
        clarification_response=complaint.clarification_response,
        clarification_responded_at=complaint.clarification_responded_at,
        resolution_notes=complaint.resolution_notes,
        resolved_at=complaint.resolved_at,
        closed_at=complaint.closed_at,
        feedback=(
            OfficerFeedbackItem(
                feedback_id=feedback_row.id,
                rating=feedback_row.rating,
                comment=feedback_row.comment,
                would_reopen=feedback_row.would_reopen,
                submitted_at=feedback_row.created_at,
            )
            if feedback_row is not None
            else None
        ),
        intake=_parse(stored.get(AgentName.INTAKE), IntakeResult),
        classification=_parse(stored.get(AgentName.CLASSIFICATION), ClassificationResult),
        recommended_department=routing_result,
        resolution=resolution_result,
        duplicate_matches=duplicate_result,
        evidence=evidence_items,
        assignments=assignment_items,
        status_history=[_status_event(row) for row in history_rows],
        agent_steps=[_agent_step(row) for row in logs],
        decision_endpoints={
            "duplicate_review": f"/api/complaints/{complaint.id}/duplicates/review",
            "routing_decision": f"/api/complaints/{complaint.id}/routing/decision",
            "routing_recommendation": f"/api/complaints/{complaint.id}/routing",
            "duplicate_matches": f"/api/complaints/{complaint.id}/duplicates",
            "status_update": f"/api/officer/complaints/{complaint.id}/status",
            "evidence_review": f"/api/officer/complaints/{complaint.id}/evidence",
            "escalations": f"/api/officer/complaints/{complaint.id}/escalations",
        },
    )


@router.get(
    "/complaints/{complaint_id}/audit",
    response_model=OfficerAuditTrail,
    summary="Audit history and status information for one complaint",
    description=(
        "The append-only status transitions, every routing decision and the "
        "recorded agent steps. Read-only."
    ),
)
def get_complaint_audit(
    complaint_id: uuid.UUID, session: SessionDep, officer: OfficerUser
) -> OfficerAuditTrail:
    try:
        complaint = session.get(Complaint, complaint_id)
        if complaint is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"complaint {complaint_id} not found"
            )
        history_rows = (
            session.execute(
                select(ComplaintStatusHistory)
                .where(ComplaintStatusHistory.complaint_id == complaint.id)
                .order_by(ComplaintStatusHistory.changed_at)
            )
            .scalars()
            .all()
        )
        assignment_rows = (
            session.execute(
                select(ComplaintAssignment)
                .where(ComplaintAssignment.complaint_id == complaint.id)
                .order_by(ComplaintAssignment.created_at)
            )
            .scalars()
            .all()
        )
        log_rows = (
            session.execute(
                select(AgentExecutionLog)
                .where(AgentExecutionLog.complaint_id == complaint.id)
                .order_by(AgentExecutionLog.step_index)
            )
            .scalars()
            .all()
        )
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return OfficerAuditTrail(
        complaint_id=complaint.id,
        reference_id=complaint.reference_id,
        current_status=complaint.status,
        status_history=[_status_event(row) for row in history_rows],
        assignments=[
            _assignment_item(session, row, _department_of(session, row.department_id))
            for row in assignment_rows
        ],
        agent_steps=[_agent_step(row) for row in log_rows],
    )


@router.post(
    "/complaints/{complaint_id}/status",
    response_model=OfficerStatusUpdateResponse,
    summary="Advance or update complaint lifecycle status with an audit record",
)
def update_complaint_status(
    complaint_id: uuid.UUID,
    payload: OfficerStatusUpdateRequest,
    session: SessionDep,
    officer: OfficerUser,
) -> OfficerStatusUpdateResponse:
    validated_upload = None
    if payload.resolution_evidence is not None:
        try:
            raw_bytes = base64.b64decode(payload.resolution_evidence.content_base64, validate=True)
        except (ValueError, TypeError) as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="resolution_evidence.content_base64 is not valid base64 data",
            ) from exc
        try:
            validated_upload = validate_image_upload(
                payload.resolution_evidence.file_name,
                raw_bytes,
                declared_type=payload.resolution_evidence.content_type,
            )
        except UploadValidationError as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"resolution evidence file rejected: {exc}",
            ) from exc

    cleaned_reason = payload.reason.strip()
    cleaned_notes = payload.notes.strip() if payload.notes and payload.notes.strip() else None

    try:
        complaint = session.get(Complaint, complaint_id)
        if complaint is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"complaint {complaint_id} not found"
            )

        previous_status = complaint.status
        target = payload.target_status
        try:
            validate_status_transition(previous_status, target)
        except ValueError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc

        if target == ComplaintStatus.ASSIGNED and complaint.current_department_id is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=(
                    "use POST /api/complaints/{id}/routing/decision to assign a "
                    "department before moving a complaint to assigned"
                ),
            )

        now = datetime.now(UTC)
        complaint.status = target
        if target == ComplaintStatus.AWAITING_CLARIFICATION:
            complaint.needs_clarification = True
            complaint.clarification_question = (payload.clarification_question or "").strip()
        elif previous_status == ComplaintStatus.AWAITING_CLARIFICATION:
            complaint.needs_clarification = False

        if target == ComplaintStatus.RESOLVED:
            complaint.resolution_notes = (payload.resolution_notes or "").strip()
            complaint.resolved_at = now
            complaint.resolved_by_user_id = officer.id
        elif target == ComplaintStatus.CLOSED:
            complaint.closed_at = now
            if complaint.resolved_at is None:
                complaint.resolved_at = now

        resolution_evidence_id: uuid.UUID | None = None
        if validated_upload is not None:
            image = EvidenceImage.from_bytes(validated_upload.file_name, validated_upload.content)
            analysis = get_pipeline().evidence.run(
                image,
                category=complaint.category,
                complaint_text=complaint.description,
            )
            stored = save_evidence_bytes(complaint.id, validated_upload)
            ev_row = ComplaintEvidence(
                complaint_id=complaint.id,
                file_name=validated_upload.file_name,
                storage_path=stored.storage_path,
                mime_type=validated_upload.mime_type,
                file_size_bytes=validated_upload.size_bytes,
                sha256_digest=stored.sha256_digest,
                uploaded_by_user_id=officer.id,
                evidence_kind="resolution",
                caption="Officer resolution proof",
                verification_status=EvidenceVerificationStatus.VERIFIED_RELEVANT,
                relevance_score=analysis.relevance_score,
                requires_manual_review=False,
                verification_notes="Attached by officer during resolution",
                agent_explanation=analysis.reasoning,
                analysis_model=analysis.model_name,
                reviewed_by_user_id=officer.id,
                verified_at=now,
            )
            session.add(ev_row)
            session.flush()
            resolution_evidence_id = ev_row.id

        history = ComplaintStatusHistory(
            complaint_id=complaint.id,
            from_status=previous_status,
            to_status=target,
            changed_by_user_id=officer.id,
            reason=cleaned_reason,
            notes=cleaned_notes
            or (complaint.resolution_notes if target == ComplaintStatus.RESOLVED else None),
        )
        session.add(history)
        session.commit()
        session.refresh(complaint)
        session.refresh(history)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return OfficerStatusUpdateResponse(
        complaint_id=complaint.id,
        reference_id=complaint.reference_id,
        previous_status=previous_status,
        status=complaint.status,
        resolved_at=complaint.resolved_at,
        closed_at=complaint.closed_at,
        history_id=history.id,
        resolution_evidence_id=resolution_evidence_id,
        message=(
            f"updated {complaint.reference_id} from '{previous_status.value}' "
            f"to '{complaint.status.value}'"
        ),
    )


@router.patch(
    "/complaints/{complaint_id}/evidence/{evidence_id}",
    response_model=OfficerEvidenceItem,
    summary="Record a human officer review decision on an evidence attachment",
)
def review_evidence(
    complaint_id: uuid.UUID,
    evidence_id: uuid.UUID,
    payload: OfficerEvidenceReviewRequest,
    session: SessionDep,
    officer: OfficerUser,
) -> OfficerEvidenceItem:
    try:
        complaint = session.get(Complaint, complaint_id)
        if complaint is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"complaint {complaint_id} not found"
            )
        evidence = session.get(ComplaintEvidence, evidence_id)
        if evidence is None or evidence.complaint_id != complaint.id:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"evidence {evidence_id} not found"
            )

        now = datetime.now(UTC)
        evidence.verification_status = payload.verification_status
        evidence.requires_manual_review = (
            payload.requires_manual_review
            if payload.requires_manual_review is not None
            else payload.verification_status
            in {
                EvidenceVerificationStatus.UNCERTAIN,
                EvidenceVerificationStatus.MANUAL_REVIEW_REQUIRED,
            }
        )
        if payload.verification_notes is not None:
            evidence.verification_notes = payload.verification_notes.strip() or None
        evidence.reviewed_by_user_id = officer.id
        evidence.verified_at = now

        session.add(
            ComplaintStatusHistory(
                complaint_id=complaint.id,
                from_status=complaint.status,
                to_status=complaint.status,
                changed_by_user_id=officer.id,
                reason=(
                    f"Evidence '{evidence.file_name}' reviewed as "
                    f"{payload.verification_status.value}"
                ),
                notes=evidence.verification_notes,
            )
        )
        session.commit()
        session.refresh(evidence)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return _evidence_item(evidence)


@router.get(
    "/complaints/{complaint_id}/escalations",
    response_model=OfficerEscalationPage,
    summary="List escalation records for one complaint",
)
def list_complaint_escalations(
    complaint_id: uuid.UUID,
    session: SessionDep,
    officer: OfficerUser,
) -> OfficerEscalationPage:
    try:
        complaint = session.get(Complaint, complaint_id)
        if complaint is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"complaint {complaint_id} not found"
            )
        rows = (
            session.execute(
                select(EscalationRecord)
                .where(EscalationRecord.complaint_id == complaint.id)
                .order_by(EscalationRecord.escalation_level, EscalationRecord.created_at)
            )
            .scalars()
            .all()
        )
        dept_rows = session.execute(select(Department.id, Department.code)).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    dept_codes = dict(dept_rows)
    return OfficerEscalationPage(
        total=len(rows),
        items=[_escalation_item(row, dept_codes) for row in rows],
    )


@router.post(
    "/complaints/{complaint_id}/escalations",
    response_model=OfficerEscalationItem,
    status_code=status.HTTP_201_CREATED,
    summary="Recommend/create a complaint escalation for supervisor/admin review",
)
def create_complaint_escalation(
    complaint_id: uuid.UUID,
    payload: OfficerEscalationCreateRequest,
    session: SessionDep,
    officer: OfficerUser,
) -> OfficerEscalationItem:
    cleaned_reason = payload.reason.strip()
    try:
        complaint = session.get(Complaint, complaint_id)
        if complaint is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"complaint {complaint_id} not found"
            )
        if complaint.status in {
            ComplaintStatus.CLOSED,
            ComplaintStatus.REJECTED,
            ComplaintStatus.DUPLICATE,
        }:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"cannot escalate a complaint in '{complaint.status.value}' status",
            )

        existing = session.execute(
            select(EscalationRecord).where(
                EscalationRecord.complaint_id == complaint.id,
                EscalationRecord.escalation_level == payload.level,
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"escalation level {payload.level} already exists for this complaint",
            )

        target_dept_id = None
        if payload.escalated_to_department_code:
            code = payload.escalated_to_department_code.strip().upper()
            target_dept = session.execute(
                select(Department).where(Department.code == code)
            ).scalar_one_or_none()
            if target_dept is None:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND,
                    detail=f"department {code} not found",
                )
            target_dept_id = target_dept.id

        escalation = EscalationRecord(
            complaint_id=complaint.id,
            escalation_level=payload.level,
            trigger=payload.trigger,
            status=EscalationStatus.PENDING_APPROVAL,
            reason=cleaned_reason,
            recommended_action=(
                payload.recommended_action.strip()
                if payload.recommended_action and payload.recommended_action.strip()
                else None
            ),
            escalated_from_department_id=complaint.current_department_id,
            escalated_to_department_id=target_dept_id,
        )
        session.add(escalation)

        previous_status = complaint.status
        if previous_status not in {ComplaintStatus.ESCALATED, ComplaintStatus.RESOLVED}:
            complaint.status = ComplaintStatus.ESCALATED
        session.add(
            ComplaintStatusHistory(
                complaint_id=complaint.id,
                from_status=previous_status,
                to_status=complaint.status,
                changed_by_user_id=officer.id,
                reason=f"Escalation requested at level {payload.level}: {cleaned_reason}",
            )
        )
        session.commit()
        session.refresh(escalation)
        dept_rows = session.execute(select(Department.id, Department.code)).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    dept_codes = dict(dept_rows)
    return _escalation_item(escalation, dept_codes)


__all__ = [
    "DECIDED_STATUSES",
    "SUGGESTION_NOTICE",
    "DepartmentDirectoryPage",
    "OfficerAnalytics",
    "OfficerAuditTrail",
    "OfficerComplaintDetail",
    "OfficerComplaintPage",
    "OfficerComplaintSummary",
    "OfficerEscalationCreateRequest",
    "OfficerEscalationItem",
    "OfficerEscalationPage",
    "OfficerEvidenceReviewRequest",
    "OfficerFeedbackItem",
    "OfficerStatusUpdateRequest",
    "OfficerStatusUpdateResponse",
    "router",
]
