import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.user import User


class Badge(Base):
    """Catalogue of achievable learning milestones and achievements."""

    __tablename__ = "badges"

    id: Mapped[str] = mapped_column(
        String(50),
        primary_key=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )  # STREAK, PRACTICE, MASTERY, CURRICULUM, COHORT
    rarity: Mapped[str] = mapped_column(
        String(50),
        default="COMMON",
        nullable=False,
    )  # COMMON, RARE, EPIC, LEGENDARY
    icon: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )
    bonus_points: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )
    criteria_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        default=dict,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    student_badges: Mapped[List["StudentBadge"]] = relationship(
        "StudentBadge",
        back_populates="badge",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Badge id='{self.id}' name='{self.name}' category='{self.category}'>"


class StudentBadge(Base):
    """Student badge unlocks and milestone progress."""

    __tablename__ = "student_badges"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    badge_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("badges.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    unlocked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    progress_pct: Mapped[float] = mapped_column(
        Float,
        default=100.0,
        nullable=False,
    )

    # Relationships
    user: Mapped["User"] = relationship(
        "User",
        lazy="selectin",
    )
    badge: Mapped["Badge"] = relationship(
        "Badge",
        back_populates="student_badges",
        lazy="joined",
    )

    __table_args__ = (
        UniqueConstraint("user_id", "badge_id", name="uq_student_badge"),
        Index("ix_student_badges_user_badge", "user_id", "badge_id"),
    )

    def __repr__(self) -> str:
        return f"<StudentBadge user={self.user_id} badge='{self.badge_id}' unlocked_at={self.unlocked_at}>"
