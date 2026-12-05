"""Complaint lifecycle transition matrix and validation rules."""

from __future__ import annotations

from app.models.enums import ComplaintStatus

ALLOWED_STATUS_TRANSITIONS: dict[ComplaintStatus, frozenset[ComplaintStatus]] = {
    ComplaintStatus.SUBMITTED: frozenset(
        {
            ComplaintStatus.UNDER_REVIEW,
            ComplaintStatus.AWAITING_CLARIFICATION,
            ComplaintStatus.AWAITING_APPROVAL,
            ComplaintStatus.IN_PROGRESS,
            ComplaintStatus.ESCALATED,
            ComplaintStatus.REJECTED,
            ComplaintStatus.DUPLICATE,
        }
    ),
    ComplaintStatus.AWAITING_CLARIFICATION: frozenset(
        {
            ComplaintStatus.UNDER_REVIEW,
            ComplaintStatus.AWAITING_APPROVAL,
            ComplaintStatus.IN_PROGRESS,
            ComplaintStatus.ESCALATED,
            ComplaintStatus.REJECTED,
        }
    ),
    ComplaintStatus.UNDER_REVIEW: frozenset(
        {
            ComplaintStatus.AWAITING_CLARIFICATION,
            ComplaintStatus.AWAITING_APPROVAL,
            ComplaintStatus.ASSIGNED,
            ComplaintStatus.IN_PROGRESS,
            ComplaintStatus.RESOLVED,
            ComplaintStatus.ESCALATED,
            ComplaintStatus.REJECTED,
            ComplaintStatus.DUPLICATE,
        }
    ),
    ComplaintStatus.AWAITING_APPROVAL: frozenset(
        {
            ComplaintStatus.UNDER_REVIEW,
            ComplaintStatus.AWAITING_CLARIFICATION,
            ComplaintStatus.ASSIGNED,
            ComplaintStatus.IN_PROGRESS,
            ComplaintStatus.ESCALATED,
            ComplaintStatus.REJECTED,
            ComplaintStatus.DUPLICATE,
        }
    ),
    ComplaintStatus.ASSIGNED: frozenset(
        {
            ComplaintStatus.IN_PROGRESS,
            ComplaintStatus.AWAITING_CLARIFICATION,
            ComplaintStatus.UNDER_REVIEW,
            ComplaintStatus.RESOLVED,
            ComplaintStatus.ESCALATED,
            ComplaintStatus.REJECTED,
        }
    ),
    ComplaintStatus.IN_PROGRESS: frozenset(
        {
            ComplaintStatus.AWAITING_CLARIFICATION,
            ComplaintStatus.RESOLVED,
            ComplaintStatus.ESCALATED,
            ComplaintStatus.REJECTED,
        }
    ),
    ComplaintStatus.ESCALATED: frozenset(
        {
            ComplaintStatus.UNDER_REVIEW,
            ComplaintStatus.ASSIGNED,
            ComplaintStatus.IN_PROGRESS,
            ComplaintStatus.RESOLVED,
            ComplaintStatus.REJECTED,
        }
    ),
    ComplaintStatus.RESOLVED: frozenset(
        {
            ComplaintStatus.CLOSED,
            ComplaintStatus.IN_PROGRESS,
        }
    ),
    ComplaintStatus.CLOSED: frozenset(),
    ComplaintStatus.REJECTED: frozenset(),
    ComplaintStatus.DUPLICATE: frozenset(),
}


def validate_status_transition(
    current: ComplaintStatus,
    target: ComplaintStatus,
) -> None:
    """Validate an officer-initiated status transition or raise ValueError."""
    if current == target:
        raise ValueError(f"Complaint is already in '{current.value}' status.")
    allowed = ALLOWED_STATUS_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        allowed_labels = ", ".join(sorted(status.value for status in allowed)) or "none (terminal)"
        raise ValueError(
            f"Transition from '{current.value}' to '{target.value}' is not allowed. "
            f"Allowed next statuses: {allowed_labels}."
        )
