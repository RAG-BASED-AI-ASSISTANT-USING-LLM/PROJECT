import uuid
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class DocumentTypeEnum(str, Enum):
    NOTES = "notes"
    SYLLABUS = "syllabus"
    PYQ = "pyq"


class DocumentVersionResponse(BaseModel):
    """Schema representing historical versions of an academic document."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    version_number: int
    storage_path: str
    created_at: datetime


class AcademicDocumentBase(BaseModel):
    """Base fields for KTU academic document."""

    title: str = Field(..., min_length=2, max_length=255, description="Document display title")
    document_type: str = Field(..., description="Document category: notes, syllabus, or pyq")

    @field_validator("document_type")
    @classmethod
    def validate_document_type(cls, v: str) -> str:
        clean = v.strip().lower()
        allowed = {t.value for t in DocumentTypeEnum}
        if clean not in allowed:
            raise ValueError(f"Invalid document_type '{v}'. Must be one of: {', '.join(sorted(allowed))}")
        return clean


class AdminDocumentResponse(AcademicDocumentBase):
    """Comprehensive document representation for administrators."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subject_id: uuid.UUID
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    file_name: str
    storage_path: str
    file_url: str
    uploaded_by: Optional[uuid.UUID] = None
    processing_status: Optional[str] = "UPLOADED"
    readiness_status: Optional[str] = None
    chunk_count: int = 0
    embedded_chunk_count: int = 0
    readiness: bool = False
    issues: List[Dict[str, Any]] = []
    created_at: datetime
    updated_at: datetime
    versions: List[DocumentVersionResponse] = []


class StudentDocumentResponse(AcademicDocumentBase):
    """Sanitized document representation for students without admin-only metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subject_id: uuid.UUID
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    file_name: str
    file_url: str
    created_at: datetime


class DocumentListResponse(BaseModel):
    """Paginated list of documents."""

    items: List[AdminDocumentResponse]
    total: int


class StudentDocumentListResponse(BaseModel):
    """Student view list of documents."""

    items: List[StudentDocumentResponse]
    total: int
