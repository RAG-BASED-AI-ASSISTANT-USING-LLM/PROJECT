import uuid
from typing import TYPE_CHECKING, List, Optional
from sqlalchemy import Boolean, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.student_profile import StudentProfile
    from app.db.models.academic_document import AcademicDocument
    from app.db.models.chat_session import ChatSession
    from app.db.models.learning_activity import LearningActivity
    from app.db.models.daily_task import DailyTask
    from app.db.models.quiz import Quiz



class User(Base, TimestampMixin):
    """User account model for authentication and access control."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    username: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        index=True,
        nullable=False,
    )
    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
    )
    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(
        String(20),
        default="student",
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )
    is_verified: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    # Relationship to student profile
    profile: Mapped[Optional["StudentProfile"]] = relationship(
        "StudentProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    # Relationship to uploaded documents (for admin/uploaders)
    uploaded_documents: Mapped[List["AcademicDocument"]] = relationship(
        "AcademicDocument",
        back_populates="uploader",
        lazy="selectin",
    )

    # Relationship to chat sessions
    chat_sessions: Mapped[List["ChatSession"]] = relationship(
        "ChatSession",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    # Relationship to learning activities
    learning_activities: Mapped[List["LearningActivity"]] = relationship(
        "LearningActivity",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    # Relationship to daily tasks
    daily_tasks: Mapped[List["DailyTask"]] = relationship(
        "DailyTask",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    # Relationship to quizzes
    quizzes: Mapped[List["Quiz"]] = relationship(
        "Quiz",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:

        return f"<User id={self.id} username='{self.username}' role='{self.role}'>"
