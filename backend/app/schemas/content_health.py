import uuid
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class QualitySeverity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class DocumentReadinessStatus(str, Enum):
    READY = "READY"
    PROCESSING = "PROCESSING"
    FAILED = "FAILED"
    EMPTY = "EMPTY"
    OUTDATED = "OUTDATED"
    DUPLICATE_CANDIDATE = "DUPLICATE_CANDIDATE"


class QualityIssue(BaseModel):
    """Structured quality issue representing metadata, embedding, or consistency discrepancies."""
    code: str = Field(..., description="Unique issue code (e.g. MISSING_METADATA, SUBJECT_MISMATCH)")
    severity: QualitySeverity = Field(..., description="Severity level: LOW, MEDIUM, or HIGH")
    message: str = Field(..., description="Human-readable explanation of the issue")

    model_config = ConfigDict(from_attributes=True)


class StairMetadataSummary(BaseModel):
    """Validation summary of STAIR metadata extracted from document chunks."""
    branch: Optional[str] = None
    semester: Optional[str] = None
    subject: Optional[str] = None
    subject_code: Optional[str] = None
    module: Optional[Any] = None
    document_type: Optional[str] = None
    is_valid: bool = True
    errors: List[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class DocumentVersionInfo(BaseModel):
    """Version tracking item for an academic document."""
    id: uuid.UUID
    version_number: int
    storage_path: str
    created_at: datetime
    is_active: bool = False

    model_config = ConfigDict(from_attributes=True)


class DocumentQualityResponse(BaseModel):
    """Detailed quality and readiness assessment for a specific academic document."""
    document_id: uuid.UUID
    title: str
    file_name: Optional[str] = None
    subject: str
    subject_id: uuid.UUID
    document_type: str
    version: int = 1
    status: DocumentReadinessStatus
    processing_status: str = "UPLOADED"
    chunks: int = 0
    embedded_chunks: int = 0
    readiness: bool = False
    stair: StairMetadataSummary
    issues: List[QualityIssue] = Field(default_factory=list)
    processing_error: Optional[str] = None
    uploaded_at: datetime
    processed_at: Optional[datetime] = None
    storage_path: Optional[str] = None
    file_url: Optional[str] = None
    versions: List[DocumentVersionInfo] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class ContentHealthDocuments(BaseModel):
    total: int = 0
    completed: int = 0
    processing: int = 0
    failed: int = 0


class ContentHealthChunks(BaseModel):
    total: int = 0
    embedded: int = 0


class ContentHealthSubjects(BaseModel):
    with_content: int = 0
    without_content: int = 0


class ContentHealthIssues(BaseModel):
    duplicate_candidates: int = 0
    outdated_candidates: int = 0


class ContentHealthSummary(BaseModel):
    processing_success_rate: float = 1.0
    documents_without_chunks: int = 0
    documents_with_failed_processing: int = 0
    ready_documents: int = 0


class ContentHealthResponse(BaseModel):
    """Top-level health and quality intelligence metrics for the KTU knowledge base."""
    documents: ContentHealthDocuments
    chunks: ContentHealthChunks
    subjects: ContentHealthSubjects
    issues: ContentHealthIssues
    summary: ContentHealthSummary

    model_config = ConfigDict(from_attributes=True)


class QdrantConsistencyResponse(BaseModel):
    """Vector database consistency verification report for a document."""
    document_id: uuid.UUID
    title: str
    db_chunks: int
    qdrant_points: int
    is_consistent: bool
    issues: List[QualityIssue] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class ReprocessRequest(BaseModel):
    """Optional payload for triggering document reprocessing."""
    sync: bool = Field(False, description="Whether to execute synchronously instead of background task")
