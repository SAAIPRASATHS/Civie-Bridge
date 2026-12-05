"""Phase 9: clarification responses, resolution notes, evidence metadata, and feedback."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "9a4c2d8f1b01"
down_revision = "0255b8fcf1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("complaints", sa.Column("clarification_response", sa.Text(), nullable=True))
    op.add_column(
        "complaints",
        sa.Column("clarification_responded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("complaints", sa.Column("resolution_notes", sa.Text(), nullable=True))
    op.add_column(
        "complaints",
        sa.Column(
            "resolved_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    op.add_column(
        "complaint_evidence",
        sa.Column("sha256_digest", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "complaint_evidence",
        sa.Column(
            "uploaded_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "complaint_evidence",
        sa.Column(
            "evidence_kind",
            sa.String(length=32),
            nullable=False,
            server_default="submission",
        ),
    )
    op.add_column(
        "complaint_evidence",
        sa.Column(
            "reviewed_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    op.create_table(
        "complaint_feedback",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "complaint_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("complaints.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "citizen_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "would_reopen",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.CheckConstraint(
            "rating >= 1 AND rating <= 5",
            name="ck_complaint_feedback_rating_range",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("complaint_id"),
    )
    op.create_index("ix_complaint_feedback_rating", "complaint_feedback", ["rating"])
    op.create_index("ix_complaint_feedback_citizen", "complaint_feedback", ["citizen_id"])


def downgrade() -> None:
    op.drop_index("ix_complaint_feedback_citizen", table_name="complaint_feedback")
    op.drop_index("ix_complaint_feedback_rating", table_name="complaint_feedback")
    op.drop_table("complaint_feedback")

    op.drop_column("complaint_evidence", "reviewed_by_user_id")
    op.drop_column("complaint_evidence", "evidence_kind")
    op.drop_column("complaint_evidence", "uploaded_by_user_id")
    op.drop_column("complaint_evidence", "sha256_digest")

    op.drop_column("complaints", "resolved_by_user_id")
    op.drop_column("complaints", "resolution_notes")
    op.drop_column("complaints", "clarification_responded_at")
    op.drop_column("complaints", "clarification_response")
