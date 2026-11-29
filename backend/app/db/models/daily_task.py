import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, Optional
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.academic_document import AcademicDocument
    from app.db.models.learning_activity import LearningActivity
    from app.db.models.subject import Subject
    from app.db.models.user import User


class DailyTask(Base):
    """Personalized AI daily study task generated from student learning activity and KTU curriculum."""

    __tablename__ = "daily_tasks"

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
    subject_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subjects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    document_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("academic_documents.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    task_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )  # REVIEW, EXPLAIN, RECALL, APPLICATION
    module: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    topic: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        index=True,
    )
    estimated_minutes: Mapped[int] = mapped_column(
        Integer,
        default=10,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20),
        default="PENDING",
        nullable=False,
        index=True,
    )  # PENDING, COMPLETED, SKIPPED
    generated_from_activity_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("learning_activities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        default=dict,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    user: Mapped["User"] = relationship(
        "User",
        back_populates="daily_tasks",
    )
    subject: Mapped[Optional["Subject"]] = relationship(
        "Subject",
        lazy="selectin",
    )
    document: Mapped[Optional["AcademicDocument"]] = relationship(
        "AcademicDocument",
        lazy="selectin",
    )
    activity: Mapped[Optional["LearningActivity"]] = relationship(
        "LearningActivity",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return (
            f"<DailyTask id={self.id} user={self.user_id} "
            f"type='{self.task_type}' status='{self.status}' title='{self.title}'>"
        )
