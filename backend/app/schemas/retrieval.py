from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class STAIRMetadata(BaseModel):
    """Structured Academic Information Retrieval (STAIR) metadata model."""

    model_config = ConfigDict(extra="allow")

    branch: str = Field(default="", description="Engineering branch (e.g. 'CSE')")
    semester: str = Field(default="", description="Academic semester (e.g. 'S7')")
    subject_code: str = Field(default="", description="KTU Subject code (e.g. 'CST401')")
    subject_name: str = Field(default="", description="Subject title (e.g. 'Artificial Intelligence')")
    module: str = Field(default="", description="Academic module identifier (e.g. 'Module 1')")
    topic: str = Field(default="", description="Chapter title or topic heading (e.g. 'Introduction to AI')")
    document_type: str = Field(default="", description="Document category ('notes', 'syllabus', 'previous_question')")
    document_id: str = Field(default="", description="Parent document UUID string")
    chunk_index: int = Field(default=0, description="Zero-based sequential chunk index")


class SearchRequest(BaseModel):
    """Payload schema for POST /api/v1/retrieval/search."""

    query: str = Field(..., min_length=1, description="Student search query string")
    semester: Optional[str] = Field(None, description="Filter by semester (e.g. 'S7')")
    branch: Optional[str] = Field(None, description="Filter by branch (e.g. 'CSE')")
    subject_code: Optional[str] = Field(None, description="Filter by subject code (e.g. 'CST401')")
    subject: Optional[str] = Field(None, description="Filter by subject code or title")
    document_type: Optional[str] = Field(None, description="Filter by document type (e.g. 'notes')")
    top_k: int = Field(default=5, ge=1, le=50, description="Maximum number of retrieved results")
    vector_weight: Optional[float] = Field(
        default=None, ge=0.0, le=1.0, description="Custom weight for dense vector similarity"
    )
    bm25_weight: Optional[float] = Field(
        default=None, ge=0.0, le=1.0, description="Custom weight for BM25 keyword score"
    )


class SearchResultItem(BaseModel):
    """Single ranked search result."""

    content: str = Field(..., description="Text content of retrieved academic chunk")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="STAIR metadata dictionary")
    score: float = Field(..., description="Normalized hybrid retrieval score")


class SearchResponse(BaseModel):
    """Standardized response schema for /api/v1/retrieval/search."""

    results: List[SearchResultItem] = Field(
        default_factory=list, description="Ranked retrieved academic knowledge chunks"
    )
