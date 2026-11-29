import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.db.models.user import User
from app.schemas.progress import (
    ProgressOverviewResponse,
    QuizPerformanceResponse,
    RecentActivityResponse,
    SubjectDetailResponse,
    SubjectProgressResponse,
    TaskPerformanceResponse,
    TopicsProgressResponse,
    WeakTopicsResponse,
)
from app.services.progress import progress_service

router = APIRouter(prefix="/progress", tags=["Student Progress & Learning Intelligence"])


@router.get(
    "/overview",
    response_model=ProgressOverviewResponse,
    summary="Get student learning overview metrics",
)
async def get_overview(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return high-level deterministic progress metrics and academic recommendations for the authenticated student."""
    return await progress_service.get_overview(user=current_user, db=db)


@router.get(
    "/subjects",
    response_model=SubjectProgressResponse,
    summary="Get student progress across KTU subjects",
)
async def get_subject_progress(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return subject-level progress metrics distinguishing active and available subjects for the student."""
    return await progress_service.get_subject_progress(user=current_user, db=db)


@router.get(
    "/subjects/{subject_id}",
    response_model=SubjectDetailResponse,
    summary="Get detailed progress breakdown for a single subject",
)
async def get_subject_detail(
    subject_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return comprehensive subject statistics, topic progress, and recent activity for a specific KTU subject."""
    return await progress_service.get_subject_detail(
        subject_id=subject_id,
        user=current_user,
        db=db,
    )


@router.get(
    "/topics",
    response_model=TopicsProgressResponse,
    summary="Get topic-level learning and performance progress",
)
async def get_topic_progress(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return topic-level learning activities, quiz scores, and review status across all studied topics."""
    return await progress_service.get_topic_progress(user=current_user, db=db)


@router.get(
    "/weak-topics",
    response_model=WeakTopicsResponse,
    summary="Get topics requiring review",
)
async def get_weak_topics(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return topics flagged for academic review based strictly on quiz evaluation performance."""
    return await progress_service.get_weak_topics(user=current_user, db=db)


@router.get(
    "/recent",
    response_model=RecentActivityResponse,
    summary="Get student recent learning activity feed",
)
async def get_recent_activity(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return recent grounded learning actions, quiz attempts, and daily tasks for the authenticated student."""
    return await progress_service.get_recent_activity(
        user=current_user,
        db=db,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/quiz-performance",
    response_model=QuizPerformanceResponse,
    summary="Get deterministic knowledge check analytics",
)
async def get_quiz_performance(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return quiz performance metrics, attempt history summaries, and subject-level quiz averages."""
    return await progress_service.get_quiz_performance(user=current_user, db=db)


@router.get(
    "/task-performance",
    response_model=TaskPerformanceResponse,
    summary="Get deterministic daily task analytics",
)
async def get_task_performance(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return daily task completion statistics, skip rates, and recent completed tasks."""
    return await progress_service.get_task_performance(user=current_user, db=db)
