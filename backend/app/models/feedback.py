"""Citizen resolution satisfaction feedback for closed or resolved complaints."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.complaint import Complaint
    from app.models.user import User


class ComplaintFeedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Single post-resolution satisfaction feedback submitted by the owning citizen."""

    __tablename__ = "complaint_feedback"

    complaint_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("complaints.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    citizen_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    would_reopen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    complaint: Mapped[Complaint] = relationship(back_populates="feedback")
    citizen: Mapped[User | None] = relationship()

    __table_args__ = (
        CheckConstraint(
            "rating >= 1 AND rating <= 5",
            name="ck_complaint_feedback_rating_range",
        ),
        Index("ix_complaint_feedback_rating", "rating"),
        Index("ix_complaint_feedback_citizen", "citizen_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ComplaintFeedback complaint={self.complaint_id} rating={self.rating}>"
