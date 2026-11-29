import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.academic_document import AcademicDocument
    from app.db.models.learning_activity import LearningActivity
    from app.db.models.subject import Subject
    from app.db.models.user import User


class Quiz(Base):
    """AI Knowledge Check / Quiz grounded in KTU academic materials."""

    __tablename__ = "quizzes"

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
    module: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    topic: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        index=True,
    )
    quiz_type: Mapped[str] = mapped_column(
        String(50),
        default="KNOWLEDGE_CHECK",
        nullable=False,
        index=True,
    )  # KNOWLEDGE_CHECK, EXAM_PRACTICE, PYQ_PRACTICE
    status: Mapped[str] = mapped_column(
        String(50),
        default="PENDING",
        nullable=False,
        index=True,
    )  # PENDING, IN_PROGRESS, COMPLETED, EXPIRED, SKIPPED
    question_count: Mapped[int] = mapped_column(
        Integer,
        default=5,
        nullable=False,
    )
    estimated_minutes: Mapped[int] = mapped_column(
        Integer,
        default=15,
        nullable=False,
    )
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
        back_populates="quizzes",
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
    questions: Mapped[List["QuizQuestion"]] = relationship(
        "QuizQuestion",
        back_populates="quiz",
        cascade="all, delete-orphan",
        order_by="QuizQuestion.question_order",
        lazy="selectin",
    )
    attempts: Mapped[List["QuizAttempt"]] = relationship(
        "QuizAttempt",
        back_populates="quiz",
        cascade="all, delete-orphan",
        order_by="QuizAttempt.started_at.desc()",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_quizzes_user_created", "user_id", "created_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<Quiz id={self.id} user={self.user_id} "
            f"title='{self.title}' status='{self.status}' questions={self.question_count}>"
        )


class QuizQuestion(Base):
    """Individual question within a Quiz."""

    __tablename__ = "quiz_questions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    quiz_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("quizzes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    question_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
    )
    question_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )  # MCQ, TRUE_FALSE, SHORT_ANSWER
    question_text: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    options_json: Mapped[Optional[List[str]]] = mapped_column(
        JSON,
        nullable=True,
    )  # List of options for MCQ / True_False
    correct_answer: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )  # Server-side ground truth, never exposed to student before submission
    explanation: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    source_chunk_ids: Mapped[Optional[List[str]]] = mapped_column(
        JSON,
        nullable=True,
    )
    module: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
    )
    topic: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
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
    )

    # Relationships
    quiz: Mapped["Quiz"] = relationship(
        "Quiz",
        back_populates="questions",
    )
    answers: Mapped[List["QuizAnswer"]] = relationship(
        "QuizAnswer",
        back_populates="question",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_quiz_questions_quiz_order", "quiz_id", "question_order"),
    )

    def __repr__(self) -> str:
        return (
            f"<QuizQuestion id={self.id} quiz={self.quiz_id} "
            f"type='{self.question_type}' order={self.question_order}>"
        )


class QuizAttempt(Base):
    """A student's attempt / submission of a Quiz."""

    __tablename__ = "quiz_attempts"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    quiz_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("quizzes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    score: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        nullable=False,
    )
    total_questions: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )
    correct_answers: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )
    percentage: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        default=dict,
        nullable=True,
    )

    # Relationships
    quiz: Mapped["Quiz"] = relationship(
        "Quiz",
        back_populates="attempts",
    )
    user: Mapped["User"] = relationship(
        "User",
        lazy="selectin",
    )
    answers: Mapped[List["QuizAnswer"]] = relationship(
        "QuizAnswer",
        back_populates="attempt",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_quiz_attempts_user_quiz", "user_id", "quiz_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<QuizAttempt id={self.id} user={self.user_id} quiz={self.quiz_id} "
            f"score={self.score}/{self.total_questions} ({self.percentage}%)>"
        )


class QuizAnswer(Base):
    """Student's submitted answer and evaluation for a specific QuizQuestion."""

    __tablename__ = "quiz_answers"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("quiz_attempts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("quiz_questions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    answer_text: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    is_correct: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    score: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        nullable=False,
    )
    feedback: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    evaluated_by: Mapped[str] = mapped_column(
        String(50),
        default="DETERMINISTIC",
        nullable=False,
    )  # DETERMINISTIC, LLM
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relationships
    attempt: Mapped["QuizAttempt"] = relationship(
        "QuizAttempt",
        back_populates="answers",
    )
    question: Mapped["QuizQuestion"] = relationship(
        "QuizQuestion",
        back_populates="answers",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_quiz_answers_attempt_question", "attempt_id", "question_id"),
    )

    def __repr__(self) -> str:
        return (
            f"<QuizAnswer id={self.id} attempt={self.attempt_id} question={self.question_id} "
            f"is_correct={self.is_correct} score={self.score}>"
        )
