import logging
from typing import Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.retrieval import SearchRequest, SearchResponse, SearchResultItem
from app.services.retrieval import HybridRetrievalService, get_retrieval_service

logger = logging.getLogger("app.api.retrieval")

router = APIRouter(prefix="/retrieval", tags=["Academic Retrieval"])


def _resolve_student_context(
    current_user: User,
    branch: Optional[str],
    semester: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    """Resolve branch and semester from query params, student profile, or defaults."""
    resolved_branch = branch
    resolved_semester = semester

    # If student profile exists, use it to populate unspecified filters
    profile = getattr(current_user, "profile", None)
    if not resolved_branch and profile and profile.branch:
        resolved_branch = profile.branch
    if not resolved_semester and profile and profile.active_semester:
        resolved_semester = profile.active_semester

    # Normalize if values present
    if resolved_branch:
        resolved_branch = resolved_branch.strip().upper()
    if resolved_semester:
        resolved_semester = resolved_semester.strip().upper()

    return resolved_branch, resolved_semester


@router.post(
    "/search",
    response_model=SearchResponse,
    status_code=status.HTTP_200_OK,
    summary="Hybrid academic search (POST)",
    description="Retrieve ranked academic document chunks using fused Qdrant vector and BM25 keyword search.",
)
async def search_academic_knowledge_post(
    request: SearchRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    retrieval_service: HybridRetrievalService = Depends(get_retrieval_service),
) -> SearchResponse:
    """Execute hybrid retrieval via POST with JSON body."""
    branch, semester = _resolve_student_context(
        current_user=current_user,
        branch=request.branch,
        semester=request.semester,
    )

    results = await retrieval_service.search(
        query=request.query,
        semester=semester,
        branch=branch,
        subject_code=request.subject_code,
        subject=request.subject,
        document_type=request.document_type,
        top_k=request.top_k,
        vector_weight=request.vector_weight,
        bm25_weight=request.bm25_weight,
        db_session=db,
    )

    items = [
        SearchResultItem(
            content=r["content"],
            metadata=r["metadata"],
            score=r["score"],
        )
        for r in results
    ]
    return SearchResponse(results=items)


@router.get(
    "/search",
    response_model=SearchResponse,
    status_code=status.HTTP_200_OK,
    summary="Hybrid academic search (GET)",
    description="Retrieve ranked academic document chunks using query parameters.",
)
async def search_academic_knowledge_get(
    query: str = Query(..., min_length=1, description="Student search query string"),
    semester: Optional[str] = Query(None, description="Filter by semester (e.g. 'S7')"),
    branch: Optional[str] = Query(None, description="Filter by branch (e.g. 'CSE')"),
    subject_code: Optional[str] = Query(None, description="Filter by subject code (e.g. 'CST401')"),
    subject: Optional[str] = Query(None, description="Filter by subject code or title"),
    document_type: Optional[str] = Query(None, description="Filter by document type (e.g. 'notes')"),
    module: Optional[str] = Query(None, description="Filter by module (e.g. 'Module 1')"),
    top_k: int = Query(5, ge=1, le=50, description="Maximum number of retrieved results"),
    vector_weight: Optional[float] = Query(
        None, ge=0.0, le=1.0, description="Custom weight for dense vector similarity"
    ),
    bm25_weight: Optional[float] = Query(
        None, ge=0.0, le=1.0, description="Custom weight for BM25 keyword score"
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    retrieval_service: HybridRetrievalService = Depends(get_retrieval_service),
) -> SearchResponse:
    """Execute hybrid retrieval via GET with query parameters."""
    resolved_branch, resolved_semester = _resolve_student_context(
        current_user=current_user,
        branch=branch,
        semester=semester,
    )

    results = await retrieval_service.search(
        query=query,
        semester=resolved_semester,
        branch=resolved_branch,
        subject_code=subject_code,
        subject=subject,
        document_type=document_type,
        module=module,
        top_k=top_k,
        vector_weight=vector_weight,
        bm25_weight=bm25_weight,
        db_session=db,
    )

    items = [
        SearchResultItem(
            content=r["content"],
            metadata=r["metadata"],
            score=r["score"],
        )
        for r in results
    ]
    return SearchResponse(results=items)
