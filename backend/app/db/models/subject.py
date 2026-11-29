import uuid
from typing import TYPE_CHECKING, List, Optional
from sqlalchemy import String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.db.models.academic_document import AcademicDocument


class Subject(Base, TimestampMixin):
    """Subject model representing a KTU course under a branch and semester."""

    __tablename__ = "subjects"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        nullable=False,
    )
    branch: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )
    semester: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        index=True,
        nullable=False,
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    description: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
    )

    # Relationship to academic documents
    documents: Mapped[List["AcademicDocument"]] = relationship(
        "AcademicDocument",
        back_populates="subject",
        cascade="all, delete-orphan",
        lazy="select",
    )

    def __repr__(self) -> str:
        return f"<Subject id={self.id} code='{self.code}' name='{self.name}' semester='{self.semester}'>"
