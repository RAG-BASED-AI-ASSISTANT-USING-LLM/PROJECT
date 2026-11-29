import uuid
from datetime import date
from typing import TYPE_CHECKING, Optional
from sqlalchemy import Date, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.user import User


class StudentProfile(Base, TimestampMixin):
    """Student profile model storing academic context, branch, active semester, and gamification state."""

    __tablename__ = "student_profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    branch: Mapped[str] = mapped_column(
        String(50),
        default="CSE",
        nullable=False,
    )
    active_semester: Mapped[str] = mapped_column(
        String(10),
        default="S7",
        nullable=False,
    )
    total_points: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
        index=True,
    )
    current_streak: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )
    last_active_date: Mapped[Optional[date]] = mapped_column(
        Date,
        nullable=True,
    )

    # Relationship to parent user
    user: Mapped["User"] = relationship(
        "User",
        back_populates="profile",
    )

    __table_args__ = (
        Index("ix_student_profiles_cohort_points", "active_semester", "branch", "total_points"),
    )

    def __repr__(self) -> str:
        return f"<StudentProfile id={self.id} user_id={self.user_id} branch='{self.branch}' semester='{self.active_semester}' points={self.total_points}>"
