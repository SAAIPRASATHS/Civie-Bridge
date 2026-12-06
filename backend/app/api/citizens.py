"""Phase 7 citizen portal endpoints.

    POST /api/citizen/complaints                 -> ComplaintSubmissionResponse
    GET  /api/citizen/complaints                 -> CitizenComplaintPage
    GET  /api/citizen/complaints/{reference_id}  -> CitizenComplaintDetail

A signed-in citizen submits a complaint in English or Tamil, optionally picks a
category and a location and attaches evidence images. The endpoint reuses the
Phase 6 versioned workflow for the AI analysis and the Phase 3 persistence layer
for storage; the citizen's own text is written verbatim.

Two boundaries are structural:

* **The citizen's submission is preserved.** ``complaints.description`` holds the
  citizen's words exactly as typed. A citizen-supplied category, location and
  language are stored as *citizen facts* and only ever used where the agent
  could not determine a value.
* **The AI output is a suggestion.** Every classification, priority, department,
  duplicate match and resolution step is returned under a clearly-labelled
  ``analysis`` block with an explicit notice: nothing is approved, assigned,
  merged, resolved or closed here, and an officer decides all of it.

A citizen can only ever read back their own complaints: ``/complaints/{ref}``
answers ``404`` for a reference that belongs to somebody else, so the endpoint
cannot be used to confirm that another citizen's complaint exists.
"""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload

from app.agents.evidence import EvidenceImage
from app.agents.persistence import generate_reference_id, persist_analysis
from app.agents.pipeline import get_pipeline
from app.agents.routing import RoutingAgent, RoutingInput
from app.agents.workflow import WorkflowInputs, get_workflow
from app.api.deps import CitizenUser, SessionDep
from app.core.logging import get_logger
from app.core.storage import resolve_evidence_path, save_evidence_bytes
from app.core.uploads import UploadValidationError, ValidatedUpload, validate_image_upload
from app.models.agent_execution_log import AgentExecutionLog
from app.models.complaint import Complaint
from app.models.complaint_evidence import ComplaintEvidence
from app.models.department import Department
from app.models.enums import (
    AgentName,
    ComplaintCategory,
    ComplaintLanguage,
    ComplaintPriority,
    ComplaintStatus,
    EvidenceVerificationStatus,
)
from app.models.feedback import ComplaintFeedback
from app.models.status_history import ComplaintStatusHistory
from app.schemas.agent import (
    ANALYSIS_PROVENANCE,
    ClassificationResult,
    ComplaintAnalysis,
    EvidenceAnalysisResult,
    IntakeResult,
    ResolutionRecommendation,
    RoutingRecommendation,
)
from app.schemas.workflow import WorkflowOutcome, WorkflowRunResult

logger = get_logger(__name__)

router = APIRouter(prefix="/api/citizen", tags=["citizen"])

#: How many stored complaints are read as duplicate-detection candidates when a
#: citizen submits. Bounded so one submission cannot scan the whole table.
CANDIDATE_SCAN_LIMIT = 100

#: The routing agent is deterministic and holds no model client, so one instance
#: serves the whole process - the same kind of instance the officer view uses.
_ROUTING_AGENT = RoutingAgent()

#: Repeated wherever the AI block is surfaced, so no reader mistakes a
#: suggestion for a decision that has already been taken.
SUGGESTION_NOTICE = (
    "The classification, priority, suggested department, duplicate matches and "
    "resolution steps below are AI-generated suggestions for a human officer to "
    "review. Your complaint has been recorded exactly as you wrote it; nothing "
    "has been approved, assigned, merged, resolved or closed."
)


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------


class CitizenEvidenceInput(BaseModel):
    """One optional evidence image, supplied as base64 bytes."""

    model_config = ConfigDict(extra="forbid")

    file_name: str = Field(min_length=1, max_length=255, description="Original file name.")
    content_base64: str = Field(min_length=1, description="The image bytes, base64-encoded.")
    content_type: str | None = Field(
        default=None, description="The MIME type the uploader believes the file is."
    )

    def validate(self) -> ValidatedUpload:
        """Decode and validate the image: size, declared type, magic bytes and content."""
        try:
            content = base64.b64decode(self.content_base64, validate=True)
        except (ValueError, TypeError) as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"content_base64 for {self.file_name!r} is not valid base64 data",
            ) from exc
        try:
            return validate_image_upload(self.file_name, content, declared_type=self.content_type)
        except UploadValidationError as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"the uploaded file {self.file_name!r} was rejected: {exc}",
            ) from exc

    def to_image(self) -> EvidenceImage:
        validated = self.validate()
        return EvidenceImage.from_bytes(validated.file_name, validated.content)


class ComplaintSubmissionRequest(BaseModel):
    """A citizen's complaint, with optional category, location and evidence."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(
        default=None,
        max_length=200,
        description="Optional short summary title for the complaint.",
    )
    text: str = Field(
        min_length=1,
        max_length=5000,
        description="The complaint in English or Tamil, kept verbatim.",
    )
    language: ComplaintLanguage | None = Field(
        default=None,
        description="Optional; the citizen's declared language. Detected when omitted.",
    )
    category: ComplaintCategory | None = Field(
        default=None,
        description="Optional; the citizen's own category selection, if they made one.",
    )
    location_text: str | None = Field(default=None, max_length=255)
    ward: str | None = Field(default=None, max_length=80)
    latitude: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude: float | None = Field(default=None, ge=-180.0, le=180.0)
    evidence: list[CitizenEvidenceInput] = Field(default_factory=list)

    request_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional idempotency key; a repeat with the same key is not re-recorded.",
    )

    @model_validator(mode="after")
    def _validate(self) -> ComplaintSubmissionRequest:
        if not self.text.strip():
            raise ValueError("the complaint text must not be blank")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be provided together")
        return self

    def to_inputs(self, candidates: list) -> tuple[WorkflowInputs, list[ValidatedUpload]]:
        uploads = [item.validate() for item in self.evidence]
        inputs = WorkflowInputs(
            candidates=candidates,
            images=[
                EvidenceImage.from_bytes(upload.file_name, upload.content) for upload in uploads
            ],
            interrupt_for_review=False,
            persist=False,
        )
        return inputs, uploads


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class CitizenComplaintSummary(BaseModel):
    """A citizen-facing view of one of their own complaints."""

    model_config = ConfigDict(extra="forbid")

    complaint_id: uuid.UUID
    reference_id: str
    title: str | None = None
    status: ComplaintStatus
    category: ComplaintCategory | None = None
    priority: ComplaintPriority | None = None
    language: ComplaintLanguage
    location_text: str | None = None
    ward: str | None = None
    department_code: str | None = None
    department_name: str | None = None
    submitted_at: datetime | None = None
    is_duplicate: bool = False
    duplicate_of_reference: str | None = None
    needs_clarification: bool = False
    clarification_question: str | None = None


class CitizenDashboardStats(BaseModel):
    """Database-backed status counts across all of the citizen's complaints."""

    model_config = ConfigDict(extra="forbid")

    total: int
    open_count: int
    awaiting_clarification: int
    resolved_count: int
    closed_count: int
    rejected_or_duplicate: int
    status_breakdown: dict[str, int] = Field(default_factory=dict)


class CitizenClarificationRequest(BaseModel):
    """Citizen reply to an officer's or intake agent's clarification prompt."""

    model_config = ConfigDict(extra="forbid")

    response_text: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _validate_non_blank(self) -> CitizenClarificationRequest:
        if not self.response_text.strip():
            raise ValueError("clarification response must not be blank")
        return self


class CitizenFeedbackRequest(BaseModel):
    """Post-resolution satisfaction rating and comment from the owning citizen."""

    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=2000)
    would_reopen: bool = False


class CitizenFeedbackOut(BaseModel):
    """Stored satisfaction feedback attached to a resolved/closed complaint."""

    model_config = ConfigDict(extra="forbid")

    feedback_id: uuid.UUID
    rating: int
    comment: str | None = None
    would_reopen: bool = False
    submitted_at: datetime


class CitizenEvidenceUploadResponse(BaseModel):
    """Response after attaching an additional evidence image to an existing complaint."""

    model_config = ConfigDict(extra="forbid")

    evidence: dict
    analysis: EvidenceAnalysisResult
    message: str


class ComplaintSubmissionResponse(BaseModel):
    """The citizen's recorded complaint plus the AI's clearly-labelled suggestions."""

    model_config = ConfigDict(extra="forbid")

    complaint: CitizenComplaintSummary
    original_text: str = Field(description="The citizen's text, preserved verbatim.")

    analysis: WorkflowRunResult | None = Field(
        default=None,
        description="The AI suggestion block, or null when it could not be produced.",
    )
    analysis_outcome: WorkflowOutcome | str
    replayed: bool = Field(
        default=False, description="True when an identical request_id was already recorded."
    )

    suggestion_notice: str = SUGGESTION_NOTICE
    provenance: str = ANALYSIS_PROVENANCE
    message: str


class CitizenComplaintPage(BaseModel):
    """A page of a citizen's own complaints, newest first."""

    model_config = ConfigDict(extra="forbid")

    total: int
    limit: int
    offset: int
    returned: int
    items: list[CitizenComplaintSummary] = Field(default_factory=list)


class CitizenComplaintDetail(BaseModel):
    """One of the citizen's own complaints with its visible audit trail."""

    model_config = ConfigDict(extra="forbid")

    complaint: CitizenComplaintSummary
    original_text: str
    clarification_response: str | None = None
    clarification_responded_at: datetime | None = None
    resolution_notes: str | None = None
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    feedback: CitizenFeedbackOut | None = None
    status_history: list[dict] = Field(default_factory=list)
    evidence: list[dict] = Field(default_factory=list)
    suggestion_notice: str = SUGGESTION_NOTICE


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _database_unavailable(exc: SQLAlchemyError) -> HTTPException:
    logger.warning("Citizen endpoint database error: %s", exc)
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"database unavailable: {type(exc).__name__}",
    )


_OPEN_STATUSES: frozenset[ComplaintStatus] = frozenset(
    {
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.AWAITING_CLARIFICATION,
        ComplaintStatus.UNDER_REVIEW,
        ComplaintStatus.AWAITING_APPROVAL,
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.ESCALATED,
    }
)


def _summary(
    row: Complaint,
    *,
    duplicate_reference: str | None = None,
    department: Department | None = None,
) -> CitizenComplaintSummary:
    dept = department or (row.current_department if row.current_department_id else None)
    return CitizenComplaintSummary(
        complaint_id=row.id,
        reference_id=row.reference_id,
        title=row.title,
        status=row.status,
        category=row.category,
        priority=row.priority,
        language=row.language,
        location_text=row.location_text,
        ward=row.ward,
        department_code=dept.code if dept else None,
        department_name=dept.name if dept else None,
        submitted_at=row.submitted_at,
        is_duplicate=row.duplicate_of_id is not None,
        duplicate_of_reference=duplicate_reference,
        needs_clarification=row.needs_clarification,
        clarification_question=row.clarification_question,
    )


def _evidence_dict(row: ComplaintEvidence) -> dict:
    available = resolve_evidence_path(row.storage_path) is not None
    return {
        "evidence_id": str(row.id),
        "file_name": row.file_name,
        "evidence_kind": row.evidence_kind,
        "mime_type": row.mime_type,
        "file_size_bytes": row.file_size_bytes,
        "sha256_digest": row.sha256_digest,
        "verification_status": row.verification_status.value,
        "verification_notes": row.verification_notes,
        "requires_manual_review": row.requires_manual_review,
        "uploaded_at": row.uploaded_at.isoformat() if row.uploaded_at else None,
        "file_available": available,
        "download_url": f"/api/evidence/{row.id}/file" if available else None,
    }


def _feedback_out(row: ComplaintFeedback | None) -> CitizenFeedbackOut | None:
    if row is None:
        return None
    return CitizenFeedbackOut(
        feedback_id=row.id,
        rating=row.rating,
        comment=row.comment,
        would_reopen=row.would_reopen,
        submitted_at=row.created_at,
    )


def _load_candidates(session) -> list:
    from app.agents.duplicate import ComplaintSnapshot

    rows = (
        session.execute(
            select(Complaint).order_by(Complaint.reported_at.desc()).limit(CANDIDATE_SCAN_LIMIT)
        )
        .scalars()
        .all()
    )
    return [
        ComplaintSnapshot(
            text=row.normalized_description or row.description,
            reference_id=row.reference_id,
            category=row.category,
            ward=row.ward,
            latitude=row.latitude,
            longitude=row.longitude,
        )
        for row in rows
    ]


def _existing_complaint_id(session, workflow_run_id: str) -> uuid.UUID | None:
    """Idempotency guard: a run id that already wrote a complaint is reused."""
    row = session.execute(
        select(AgentExecutionLog.complaint_id)
        .where(
            AgentExecutionLog.workflow_run_id == workflow_run_id,
            AgentExecutionLog.complaint_id.is_not(None),
        )
        .limit(1)
    ).first()
    return row[0] if row else None


def _analysis_from_logs(session, complaint: Complaint) -> WorkflowRunResult | None:
    """Rebuild the suggestion block from the stored agent logs, without re-running."""
    logs = (
        session.execute(
            select(AgentExecutionLog)
            .where(AgentExecutionLog.complaint_id == complaint.id)
            .order_by(AgentExecutionLog.step_index)
        )
        .scalars()
        .all()
    )
    by_agent = {log.agent_name: log for log in logs if log.output_payload}

    def parse(agent: AgentName, model: type[BaseModel]):
        entry = by_agent.get(agent)
        if entry is None or entry.output_payload is None:
            return None
        try:
            return model.model_validate(entry.output_payload)
        except ValueError:
            return None

    intake = parse(AgentName.INTAKE, IntakeResult)
    if intake is None:
        return None
    classification = parse(AgentName.CLASSIFICATION, ClassificationResult)
    routing = parse(AgentName.DEPARTMENT_ROUTING, RoutingRecommendation)
    resolution = parse(AgentName.RESOLUTION_RECOMMENDATION, ResolutionRecommendation)

    run_id = next((log.workflow_run_id for log in logs if log.workflow_run_id), None)
    return WorkflowRunResult(
        workflow_run_id=run_id or f"replay-{complaint.id}",
        outcome=WorkflowOutcome.COMPLETED,
        complaint_id=str(complaint.id),
        reference_id=complaint.reference_id,
        intake=intake,
        classification=classification,
        routing=routing,
        resolution=resolution,
        persisted=True,
        total_latency_ms=0.0,
    )


def _persist_minimal(
    session,
    payload: ComplaintSubmissionRequest,
    citizen_id: uuid.UUID,
    intake: IntakeResult | None = None,
) -> Complaint:
    """Record the citizen's complaint even when the agent pipeline was unusable.

    The complaint text is stored verbatim and the row is left unclassified; the
    officer dashboard shows it as needing manual triage. When the intake agent
    did run, its detected language and clarification need are persisted too, so a
    Tamil (or transliterated) complaint is not silently recorded as English.
    """
    detected_language = (
        payload.language or (intake.language if intake else None) or ComplaintLanguage.EN
    )
    cleaned_title = payload.title.strip() if payload.title and payload.title.strip() else None
    complaint = Complaint(
        reference_id=generate_reference_id(session),
        citizen_id=citizen_id,
        title=cleaned_title,
        description=payload.text,
        language=detected_language,
        location_text=payload.location_text,
        ward=payload.ward,
        latitude=payload.latitude,
        longitude=payload.longitude,
        status=ComplaintStatus.SUBMITTED,
        category=payload.category,
        is_synthetic=False,
    )
    if intake is not None:
        complaint.needs_clarification = intake.needs_clarification
        if intake.clarification_questions:
            complaint.clarification_question = intake.clarification_questions[0]
    session.add(complaint)
    session.flush()
    return complaint


def _routing_for(complaint: Complaint) -> RoutingRecommendation:
    """The live routing recommendation for a stored complaint.

    Computed from the same stored fields the officer view reads, so the citizen's
    submission response and the officer's detail agree. It is used only to fill
    the gap when the orchestration workflow did not itself produce a
    recommendation - for example a complaint it sent straight to human review.
    """
    return _ROUTING_AGENT.run(
        RoutingInput(
            text=complaint.normalized_description or complaint.description,
            category=complaint.category,
            ward=complaint.ward,
            location_text=complaint.location_text,
            latitude=complaint.latitude,
            longitude=complaint.longitude,
        )
    )


def _record_initial_history(session, complaint: Complaint) -> None:
    session.add(
        ComplaintStatusHistory(
            complaint_id=complaint.id,
            from_status=None,
            to_status=ComplaintStatus.SUBMITTED,
            changed_by_agent="citizen_portal",
            reason="Complaint submitted through the citizen portal",
        )
    )


def _record_evidence(
    session,
    complaint: Complaint,
    analyses,
    uploads: list[ValidatedUpload],
    *,
    uploaded_by_user_id: uuid.UUID | None = None,
) -> None:
    """Persist every validated upload to disk and DB, attaching AI analysis if available."""
    by_name = {getattr(item, "file_name", None): item for item in analyses}
    for index, upload in enumerate(uploads):
        analysis = analyses[index] if index < len(analyses) else by_name.get(upload.file_name)
        stored = save_evidence_bytes(complaint.id, upload)
        session.add(
            ComplaintEvidence(
                complaint_id=complaint.id,
                file_name=upload.file_name,
                storage_path=stored.storage_path,
                mime_type=upload.mime_type,
                file_size_bytes=upload.size_bytes,
                sha256_digest=stored.sha256_digest,
                uploaded_by_user_id=uploaded_by_user_id,
                evidence_kind="submission",
                caption=None,
                verification_status=(
                    analysis.verification_status
                    if analysis is not None
                    else EvidenceVerificationStatus.MANUAL_REVIEW_REQUIRED
                ),
                relevance_score=analysis.relevance_score if analysis is not None else None,
                requires_manual_review=(
                    analysis.requires_manual_review if analysis is not None else True
                ),
                verification_notes=(
                    analysis.verification_notes
                    if analysis is not None
                    else "Automated evidence analysis was skipped during triage; manual officer review required."
                ),
                agent_explanation=analysis.reasoning if analysis is not None else None,
                analysis_model=analysis.model_name if analysis is not None else None,
            )
        )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/complaints",
    response_model=ComplaintSubmissionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a complaint (English or Tamil)",
    description=(
        "Records the citizen's complaint verbatim, then runs the versioned "
        "orchestration workflow to produce AI *suggestions*: a category, a "
        "priority, a suggested department, potential duplicates and resolution "
        "steps. The suggestions are advisory only and are labelled as such. "
        "Requires a signed-in citizen. Repeating the same request_id does not "
        "create a second complaint."
    ),
)
def submit_complaint(
    payload: ComplaintSubmissionRequest, session: SessionDep, citizen: CitizenUser
) -> ComplaintSubmissionResponse:
    run_id = payload.request_id

    try:
        if run_id:
            existing_id = _existing_complaint_id(session, run_id)
            if existing_id is not None:
                existing = session.get(Complaint, existing_id)
                if existing is not None and existing.citizen_id == citizen.id:
                    return ComplaintSubmissionResponse(
                        complaint=_summary(existing),
                        original_text=existing.description,
                        analysis=_analysis_from_logs(session, existing),
                        analysis_outcome="replayed",
                        replayed=True,
                        message=(
                            "this request was already recorded; returning the existing "
                            f"complaint {existing.reference_id}"
                        ),
                    )

        candidates = _load_candidates(session)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    workflow = get_workflow()
    inputs, uploads = payload.to_inputs(candidates)
    result = workflow.invoke(
        text=payload.text,
        inputs=inputs,
        request_id=run_id,
        latitude=payload.latitude,
        longitude=payload.longitude,
    )

    try:
        if result.intake is not None and result.classification is not None:
            analysis = ComplaintAnalysis(
                source_text=payload.text,
                intake=result.intake,
                classification=result.classification,
                duplicate=result.duplicate,
                evidence=result.evidence,
                llm_calls=sum(
                    int(bool(item.llm_used))
                    for item in (result.intake, result.classification, result.duplicate)
                    if item is not None
                )
                + sum(int(bool(item.llm_used)) for item in result.evidence),
                total_latency_ms=result.total_latency_ms,
                steps=[entry.node for entry in result.nodes],
                generated_at=datetime.now(UTC),
            )
            complaint = persist_analysis(
                session,
                analysis,
                citizen_id=citizen.id,
                is_synthetic=False,
                workflow_run_id=result.workflow_run_id,
            )
            # Citizen-supplied facts win where the agent could not determine a value.
            if payload.title and payload.title.strip():
                complaint.title = payload.title.strip()
            if payload.category is not None and complaint.category is None:
                complaint.category = payload.category
            if payload.location_text and not complaint.location_text:
                complaint.location_text = payload.location_text
            if payload.ward and not complaint.ward:
                complaint.ward = payload.ward
            if payload.latitude is not None and complaint.latitude is None:
                complaint.latitude = payload.latitude
                complaint.longitude = payload.longitude
            if payload.language is not None:
                complaint.language = payload.language
            _record_evidence(
                session,
                complaint,
                result.evidence,
                uploads,
                uploaded_by_user_id=citizen.id,
            )
        else:
            complaint = _persist_minimal(session, payload, citizen.id, intake=result.intake)
            if uploads:
                _record_evidence(
                    session,
                    complaint,
                    result.evidence,
                    uploads,
                    uploaded_by_user_id=citizen.id,
                )

        _record_initial_history(session, complaint)
        session.commit()
        session.refresh(complaint)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    if result.routing is None:
        # The workflow short-circuited to human review without ever routing (for
        # example a complaint flagged for review, or too thin to classify), yet
        # the officer view still shows a recommendation. Populate the same one
        # here from the stored complaint so the two responses agree.
        result = result.model_copy(update={"routing": _routing_for(complaint)})

    logger.info(
        "Citizen %s recorded complaint %s (outcome=%s)",
        citizen.id,
        complaint.reference_id,
        result.outcome.value,
    )
    return ComplaintSubmissionResponse(
        complaint=_summary(complaint),
        original_text=complaint.description,
        analysis=result,
        analysis_outcome=result.outcome,
        message=(
            f"complaint {complaint.reference_id} recorded with status "
            f"'{complaint.status.value}'. The AI suggestions are advisory only."
        ),
    )


@router.get(
    "/stats",
    response_model=CitizenDashboardStats,
    summary="Return database-backed counts of the caller's complaints",
)
def get_my_stats(session: SessionDep, citizen: CitizenUser) -> CitizenDashboardStats:
    try:
        grouped = session.execute(
            select(Complaint.status, func.count())
            .where(Complaint.citizen_id == citizen.id)
            .group_by(Complaint.status)
        ).all()
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    breakdown: dict[str, int] = {status_val.value: int(cnt) for status_val, cnt in grouped}
    total = sum(breakdown.values())
    open_count = sum(breakdown.get(s.value, 0) for s in _OPEN_STATUSES)
    return CitizenDashboardStats(
        total=total,
        open_count=open_count,
        awaiting_clarification=breakdown.get(ComplaintStatus.AWAITING_CLARIFICATION.value, 0),
        resolved_count=breakdown.get(ComplaintStatus.RESOLVED.value, 0),
        closed_count=breakdown.get(ComplaintStatus.CLOSED.value, 0),
        rejected_or_duplicate=(
            breakdown.get(ComplaintStatus.REJECTED.value, 0)
            + breakdown.get(ComplaintStatus.DUPLICATE.value, 0)
        ),
        status_breakdown=breakdown,
    )


@router.get(
    "/complaints",
    response_model=CitizenComplaintPage,
    summary="List the caller's own complaints",
    description="Returns only the complaints submitted by the signed-in citizen.",
)
def list_my_complaints(
    session: SessionDep,
    citizen: CitizenUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    status_filter: Annotated[ComplaintStatus | None, Query(alias="status")] = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
) -> CitizenComplaintPage:
    filters = [Complaint.citizen_id == citizen.id]
    if status_filter is not None:
        filters.append(Complaint.status == status_filter)
    cleaned_search = (search or "").strip()
    if cleaned_search:
        pattern = f"%{cleaned_search}%"
        filters.append(
            or_(
                Complaint.reference_id.ilike(pattern),
                Complaint.title.ilike(pattern),
                Complaint.description.ilike(pattern),
                Complaint.location_text.ilike(pattern),
                Complaint.ward.ilike(pattern),
            )
        )

    try:
        total = session.execute(
            select(func.count()).select_from(Complaint).where(*filters)
        ).scalar_one()
        rows = (
            session.execute(
                select(Complaint)
                .options(selectinload(Complaint.current_department))
                .where(*filters)
                .order_by(Complaint.submitted_at.desc())
                .offset(offset)
                .limit(limit)
            )
            .scalars()
            .all()
        )
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return CitizenComplaintPage(
        total=total,
        limit=limit,
        offset=offset,
        returned=len(rows),
        items=[_summary(row) for row in rows],
    )


def _load_owned_complaint(session, reference_id: str, citizen_id: uuid.UUID) -> Complaint:
    reference = reference_id.strip().upper()
    complaint = session.execute(
        select(Complaint)
        .options(selectinload(Complaint.current_department))
        .where(Complaint.reference_id == reference)
    ).scalar_one_or_none()
    if complaint is None or complaint.citizen_id != citizen_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"complaint {reference} not found",
        )
    return complaint


def _build_detail(session, complaint: Complaint) -> CitizenComplaintDetail:
    history = (
        session.execute(
            select(ComplaintStatusHistory)
            .where(ComplaintStatusHistory.complaint_id == complaint.id)
            .order_by(ComplaintStatusHistory.changed_at)
        )
        .scalars()
        .all()
    )
    evidence = (
        session.execute(
            select(ComplaintEvidence)
            .where(ComplaintEvidence.complaint_id == complaint.id)
            .order_by(ComplaintEvidence.uploaded_at)
        )
        .scalars()
        .all()
    )
    feedback = session.execute(
        select(ComplaintFeedback).where(ComplaintFeedback.complaint_id == complaint.id)
    ).scalar_one_or_none()
    duplicate_reference = None
    if complaint.duplicate_of_id is not None:
        duplicate_reference = session.execute(
            select(Complaint.reference_id).where(Complaint.id == complaint.duplicate_of_id)
        ).scalar_one_or_none()

    return CitizenComplaintDetail(
        complaint=_summary(complaint, duplicate_reference=duplicate_reference),
        original_text=complaint.description,
        clarification_response=complaint.clarification_response,
        clarification_responded_at=complaint.clarification_responded_at,
        resolution_notes=complaint.resolution_notes,
        resolved_at=complaint.resolved_at,
        closed_at=complaint.closed_at,
        feedback=_feedback_out(feedback),
        status_history=[
            {
                "from_status": row.from_status.value if row.from_status else None,
                "to_status": row.to_status.value,
                "changed_at": row.changed_at.isoformat() if row.changed_at else None,
                "reason": row.reason,
                "notes": row.notes,
                "by_agent": row.changed_by_agent,
            }
            for row in history
        ],
        evidence=[_evidence_dict(row) for row in evidence],
    )


@router.get(
    "/complaints/{reference_id}",
    response_model=CitizenComplaintDetail,
    summary="Look up one of the caller's complaints by reference",
    description=(
        "Returns the complaint, its status and its visible audit trail. A "
        "reference belonging to another citizen answers 404 so the endpoint "
        "cannot confirm that somebody else's complaint exists."
    ),
)
def get_my_complaint(
    reference_id: str, session: SessionDep, citizen: CitizenUser
) -> CitizenComplaintDetail:
    try:
        complaint = _load_owned_complaint(session, reference_id, citizen.id)
        return _build_detail(session, complaint)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc


@router.post(
    "/complaints/{reference_id}/clarify",
    response_model=CitizenComplaintDetail,
    summary="Submit a clarification reply for one of the caller's complaints",
)
def submit_clarification(
    reference_id: str,
    payload: CitizenClarificationRequest,
    session: SessionDep,
    citizen: CitizenUser,
) -> CitizenComplaintDetail:
    cleaned = payload.response_text.strip()
    try:
        complaint = _load_owned_complaint(session, reference_id, citizen.id)
        if complaint.status in {
            ComplaintStatus.RESOLVED,
            ComplaintStatus.CLOSED,
            ComplaintStatus.REJECTED,
            ComplaintStatus.DUPLICATE,
        }:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"clarification is not accepted when status is '{complaint.status.value}'",
            )
        if (
            complaint.status != ComplaintStatus.AWAITING_CLARIFICATION
            and not complaint.needs_clarification
        ):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="complaint does not currently have an open clarification request",
            )

        previous_status = complaint.status
        next_status = (
            ComplaintStatus.UNDER_REVIEW
            if previous_status == ComplaintStatus.AWAITING_CLARIFICATION
            else previous_status
        )
        complaint.clarification_response = cleaned
        complaint.clarification_responded_at = datetime.now(UTC)
        complaint.needs_clarification = False
        complaint.status = next_status
        session.add(
            ComplaintStatusHistory(
                complaint_id=complaint.id,
                from_status=previous_status,
                to_status=next_status,
                changed_by_user_id=citizen.id,
                changed_by_agent=None,
                reason="Citizen provided requested clarification",
                notes=cleaned,
            )
        )
        session.commit()
        session.refresh(complaint)
        return _build_detail(session, complaint)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc


@router.post(
    "/complaints/{reference_id}/evidence",
    response_model=CitizenEvidenceUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Attach an additional evidence image to one of the caller's complaints",
)
def upload_my_evidence(
    reference_id: str,
    payload: CitizenEvidenceInput,
    session: SessionDep,
    citizen: CitizenUser,
) -> CitizenEvidenceUploadResponse:
    upload = payload.validate()
    try:
        complaint = _load_owned_complaint(session, reference_id, citizen.id)
        if complaint.status in {
            ComplaintStatus.CLOSED,
            ComplaintStatus.REJECTED,
            ComplaintStatus.DUPLICATE,
        }:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"cannot attach evidence when status is '{complaint.status.value}'",
            )

        image = EvidenceImage.from_bytes(upload.file_name, upload.content)
        analysis = get_pipeline().evidence.run(
            image,
            category=complaint.category,
            complaint_text=complaint.description,
        )
        stored = save_evidence_bytes(complaint.id, upload)
        evidence_row = ComplaintEvidence(
            complaint_id=complaint.id,
            file_name=upload.file_name,
            storage_path=stored.storage_path,
            mime_type=upload.mime_type,
            file_size_bytes=upload.size_bytes,
            sha256_digest=stored.sha256_digest,
            uploaded_by_user_id=citizen.id,
            evidence_kind="submission",
            caption=None,
            verification_status=analysis.verification_status,
            relevance_score=analysis.relevance_score,
            requires_manual_review=analysis.requires_manual_review,
            verification_notes=analysis.verification_notes,
            agent_explanation=analysis.reasoning,
            analysis_model=analysis.model_name,
        )
        session.add(evidence_row)
        session.commit()
        session.refresh(evidence_row)
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc

    return CitizenEvidenceUploadResponse(
        evidence=_evidence_dict(evidence_row),
        analysis=analysis,
        message=(
            f"attached evidence image {evidence_row.file_name} to {complaint.reference_id}; "
            "a human officer will still review the upload"
        ),
    )


@router.post(
    "/complaints/{reference_id}/feedback",
    response_model=CitizenFeedbackOut,
    status_code=status.HTTP_201_CREATED,
    summary="Submit post-resolution satisfaction feedback for a complaint",
)
def submit_feedback(
    reference_id: str,
    payload: CitizenFeedbackRequest,
    session: SessionDep,
    citizen: CitizenUser,
) -> CitizenFeedbackOut:
    cleaned_comment = (
        payload.comment.strip() if payload.comment and payload.comment.strip() else None
    )
    try:
        complaint = _load_owned_complaint(session, reference_id, citizen.id)
        if complaint.status not in {ComplaintStatus.RESOLVED, ComplaintStatus.CLOSED}:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="feedback can only be submitted once a complaint is resolved or closed",
            )
        existing = session.execute(
            select(ComplaintFeedback).where(ComplaintFeedback.complaint_id == complaint.id)
        ).scalar_one_or_none()
        if existing is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="feedback has already been recorded for this complaint",
            )

        feedback_row = ComplaintFeedback(
            complaint_id=complaint.id,
            citizen_id=citizen.id,
            rating=payload.rating,
            comment=cleaned_comment,
            would_reopen=payload.would_reopen,
        )
        session.add(feedback_row)
        session.commit()
        session.refresh(feedback_row)
        return _feedback_out(feedback_row)  # type: ignore[return-value]
    except SQLAlchemyError as exc:
        session.rollback()
        raise _database_unavailable(exc) from exc


__all__ = [
    "CitizenClarificationRequest",
    "CitizenComplaintDetail",
    "CitizenComplaintPage",
    "CitizenComplaintSummary",
    "CitizenDashboardStats",
    "CitizenEvidenceInput",
    "CitizenEvidenceUploadResponse",
    "CitizenFeedbackOut",
    "CitizenFeedbackRequest",
    "ComplaintSubmissionRequest",
    "ComplaintSubmissionResponse",
    "router",
]
