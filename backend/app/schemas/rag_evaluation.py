import uuid
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class RAGGroundingStatus(str, Enum):
    GROUNDED = "GROUNDED"
    INSUFFICIENT_CONTEXT = "INSUFFICIENT_CONTEXT"
    REJECTED = "REJECTED"
    LLM_GENERATED = "LLM_GENERATED"


class RAGEvaluationResponse(BaseModel):
    id: uuid.UUID
    query: str
    user_id: Optional[uuid.UUID] = None
    subject_id: Optional[uuid.UUID] = None
    session_id: Optional[uuid.UUID] = None
    chat_message_id: Optional[uuid.UUID] = None
    retrieval_sufficient: bool
    retrieved_chunk_count: int
    top_score: Optional[float] = None
    average_retrieval_score: Optional[float] = None
    retrieved_document_ids: Optional[List[str]] = None
    retrieved_chunk_ids: Optional[List[str]] = None
    retrieved_subjects: Optional[List[str]] = None
    retrieval_latency_ms: Optional[float] = None
    llm_latency_ms: Optional[float] = None
    total_latency_ms: Optional[float] = None
    answer_generated: bool
    grounding_status: str
    citation_count: int
    created_at: datetime
    metadata_json: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


class RAGOverviewResponse(BaseModel):
    total_evaluated_queries: int
    grounded_queries: int
    insufficient_context_queries: int
    rejected_queries: int
    answer_generation_rate: float
    average_retrieval_latency_ms: float
    average_llm_latency_ms: float
    average_total_latency_ms: float
    average_top_retrieval_score: float
    average_retrieved_chunks: float
    unique_documents_used: int
    subjects_with_activity: int
    subjects_with_insufficient_retrieval: int


class RAGQueryResponse(BaseModel):
    id: uuid.UUID
    query: str
    user_id: Optional[uuid.UUID] = None
    username: Optional[str] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    retrieval_sufficient: bool
    retrieved_chunk_count: int
    top_score: Optional[float] = None
    average_retrieval_score: Optional[float] = None
    retrieval_latency_ms: Optional[float] = None
    llm_latency_ms: Optional[float] = None
    total_latency_ms: Optional[float] = None
    grounding_status: str
    citation_count: int
    created_at: datetime
    rejection_reason: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class RAGQueryListResponse(BaseModel):
    items: List[RAGQueryResponse]
    total: int
    limit: int
    offset: int


class RAGFailuresResponse(BaseModel):
    total_failures: int
    frequently_rejected_queries: List[Dict[str, Any]]
    insufficient_context_queries: List[Dict[str, Any]]
    low_scoring_queries: List[Dict[str, Any]]


class RAGSubjectCoverageResponse(BaseModel):
    subject_id: Optional[uuid.UUID] = None
    subject_code: str
    subject_name: str
    branch: Optional[str] = None
    semester: Optional[str] = None
    total_documents: int
    ready_documents: int
    total_chunks: int
    evaluated_queries: int
    grounded_queries: int
    insufficient_queries: int
    grounding_rate: float


class RAGDocumentCoverageItem(BaseModel):
    document_id: uuid.UUID
    title: str
    subject_code: Optional[str] = None
    retrieval_count: int
    last_retrieved_at: Optional[datetime] = None
    is_never_retrieved: bool


class RAGDocumentCoverageResponse(BaseModel):
    total_documents: int
    never_retrieved_count: int
    top_retrieved_documents: List[RAGDocumentCoverageItem]
    never_retrieved_documents: List[RAGDocumentCoverageItem]


class RAGLatencyPercentiles(BaseModel):
    average: float
    min: float
    max: float
    p50: float
    p95: float


class RAGLatencyResponse(BaseModel):
    retrieval_latency: RAGLatencyPercentiles
    llm_latency: RAGLatencyPercentiles
    total_latency: RAGLatencyPercentiles
    sample_count: int


class RAGTopicCoverageItem(BaseModel):
    module: Optional[str] = None
    topic: Optional[str] = None
    query_count: int
    grounded_count: int
    insufficient_count: int


class RAGCoverageResponse(BaseModel):
    subjects: List[RAGSubjectCoverageResponse]
    topics: List[RAGTopicCoverageItem]


# Benchmark Schemas
class RAGBenchmarkItemCreate(BaseModel):
    question: str
    expected_subject_code: Optional[str] = None
    expected_topic: Optional[str] = None
    expected_module: Optional[str] = None
    expected_document_ids: Optional[List[str]] = None
    expected_chunk_ids: Optional[List[str]] = None
    expected_answer: Optional[str] = None
    category: Optional[str] = "CONCEPT"
    difficulty: Optional[str] = "MEDIUM"
    is_active: bool = True
    metadata_json: Optional[Dict[str, Any]] = None


class RAGBenchmarkItemResponse(BaseModel):
    id: uuid.UUID
    question: str
    expected_subject_code: Optional[str] = None
    expected_topic: Optional[str] = None
    expected_module: Optional[str] = None
    expected_document_ids: Optional[List[str]] = None
    expected_chunk_ids: Optional[List[str]] = None
    expected_answer: Optional[str] = None
    category: Optional[str] = None
    difficulty: Optional[str] = None
    is_active: bool
    created_at: datetime
    metadata_json: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


class RAGBenchmarkRunRequest(BaseModel):
    benchmark_ids: Optional[List[uuid.UUID]] = None
    limit: int = Field(default=10, ge=1, le=50)


class RAGBenchmarkItemResult(BaseModel):
    benchmark_id: uuid.UUID
    question: str
    expected_subject: Optional[str] = None
    retrieved_subjects: List[str]
    top_score: Optional[float] = None
    retrieval_sufficient: bool
    grounding_status: str
    citation_count: int
    is_subject_matched: bool
    retrieval_latency_ms: float


class RAGBenchmarkRunResponse(BaseModel):
    total_evaluated: int
    sufficient_retrieval_count: int
    grounded_count: int
    subject_match_count: int
    average_retrieval_latency_ms: float
    average_score: float
    results: List[RAGBenchmarkItemResult]
    note: str = "Benchmark run evaluates deterministic retrieval and grounding metrics against configured test items."
