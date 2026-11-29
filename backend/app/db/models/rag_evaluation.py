import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.chat_message import ChatMessage
    from app.db.models.chat_session import ChatSession
    from app.db.models.subject import Subject
    from app.db.models.user import User


class RAGEvaluation(Base):
    """Captures granular RAG retrieval and answer-grounding quality metrics per chat query."""

    __tablename__ = "rag_evaluations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    query: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    subject_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("subjects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    session_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    chat_message_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("chat_messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Retrieval Quality Indicators
    retrieval_sufficient: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        index=True,
    )
    retrieved_chunk_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )
    top_score: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )
    average_retrieval_score: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )
    retrieved_document_ids: Mapped[Optional[List[str]]] = mapped_column(
        JSON,
        nullable=True,
        default=list,
    )
    retrieved_chunk_ids: Mapped[Optional[List[str]]] = mapped_column(
        JSON,
        nullable=True,
        default=list,
    )
    retrieved_subjects: Mapped[Optional[List[str]]] = mapped_column(
        JSON,
        nullable=True,
        default=list,
    )

    # Latency Metrics (milliseconds)
    retrieval_latency_ms: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )
    llm_latency_ms: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )
    total_latency_ms: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True,
    )

    # Grounding and Output Signals
    answer_generated: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        index=True,
    )
    grounding_status: Mapped[str] = mapped_column(
        String(50),
        default="INSUFFICIENT_CONTEXT",
        nullable=False,
        index=True,
    )
    citation_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        default=dict,
    )

    # Relationships
    user: Mapped[Optional["User"]] = relationship(
        "User",
        lazy="joined",
    )
    subject: Mapped[Optional["Subject"]] = relationship(
        "Subject",
        lazy="joined",
    )
    session: Mapped[Optional["ChatSession"]] = relationship(
        "ChatSession",
        lazy="selectin",
    )
    message: Mapped[Optional["ChatMessage"]] = relationship(
        "ChatMessage",
        lazy="selectin",
    )


class RAGBenchmarkItem(Base):
    """Controlled benchmark reference questions for academic RAG evaluation."""

    __tablename__ = "rag_benchmark_items"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    question: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    expected_subject_code: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
        index=True,
    )
    expected_topic: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
    )
    expected_module: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
    )
    expected_document_ids: Mapped[Optional[List[str]]] = mapped_column(
        JSON,
        nullable=True,
        default=list,
    )
    expected_chunk_ids: Mapped[Optional[List[str]]] = mapped_column(
        JSON,
        nullable=True,
        default=list,
    )
    expected_answer: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )
    category: Mapped[Optional[str]] = mapped_column(
        String(50),
        default="CONCEPT",
        nullable=True,
    )
    difficulty: Mapped[Optional[str]] = mapped_column(
        String(20),
        default="MEDIUM",
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        default=dict,
    )
