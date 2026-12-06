"""Phase 10: composite query indexes for citizen dashboards and escalation queues."""

from __future__ import annotations

from alembic import op

revision = "1c2d3e4f5a6b"
down_revision = "9a4c2d8f1b01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_complaints_citizen_reported",
        "complaints",
        ["citizen_id", "reported_at"],
        unique=False,
        if_not_exists=True,
    )
    op.create_index(
        "ix_escalations_status_created",
        "escalation_records",
        ["status", "created_at"],
        unique=False,
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_escalations_status_created",
        table_name="escalation_records",
        if_exists=True,
    )
    op.drop_index(
        "ix_complaints_citizen_reported",
        table_name="complaints",
        if_exists=True,
    )
