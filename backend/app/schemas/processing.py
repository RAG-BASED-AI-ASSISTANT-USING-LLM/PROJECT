from datetime import datetime
from typing import Optional, Any, Dict
from uuid import UUID
from pydantic import BaseModel, Field, ConfigDict


class DocumentProcessingJobResponse(BaseModel):
    """Schema representing a document background processing job."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    status: str
    processing_started_at: Optional[datetime] = None
    processing_completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class ProcessingStatusResponse(BaseModel):
    """Detailed document processing status response."""

    document_id: UUID
    job_id: Optional[UUID] = None
    status: str = Field(description="Processing status: UPLOADED, PROCESSING, COMPLETED, FAILED")
    chunk_count: int = Field(default=0, description="Number of extracted and embedded chunks")
    processing_started_at: Optional[datetime] = None
    processing_completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    collection_name: Optional[str] = None


class DocumentChunkResponse(BaseModel):
    """Schema representing an extracted document chunk stored in DB."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    chunk_index: int
    content: str
    metadata_json: Optional[Dict[str, Any]] = None
    created_at: datetime
