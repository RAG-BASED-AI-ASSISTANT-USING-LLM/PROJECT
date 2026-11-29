import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.adaptive import (
    AdaptiveNextResponse,
    AdaptiveRecommendationsResponse,
    AdaptiveStudyPlanResponse,
)
from app.services.adaptive_learning import (
    AdaptiveLearningService,
    get_adaptive_learning_service,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/adaptive", tags=["Adaptive Learning & Personalized Study Plan"])


@router.get(
    "/next",
    response_model=AdaptiveNextResponse,
    status_code=status.HTTP_200_OK,
    summary="Get personalized next learning recommendation",
    description="Deterministically computes the student's highest-priority next learning action based on weak topics, recent activity, and KTU curriculum.",
)
async def get_next_action(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    adaptive_service: AdaptiveLearningService = Depends(get_adaptive_learning_service),
) -> AdaptiveNextResponse:
    """Return the student's highest-priority recommended next learning action."""
    return await adaptive_service.get_next_recommendation(user=current_user, db=db)


@router.get(
    "/recommendations",
    response_model=AdaptiveRecommendationsResponse,
    status_code=status.HTTP_200_OK,
    summary="Get ordered personalized recommendations",
    description="Returns a prioritized, non-repeating list of study recommendations for the authenticated student.",
)
async def get_recommendations(
    limit: Optional[int] = Query(default=3, ge=1, le=10, description="Maximum number of recommendations to return"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    adaptive_service: AdaptiveLearningService = Depends(get_adaptive_learning_service),
) -> AdaptiveRecommendationsResponse:
    """Return a small ordered list of personalized recommendations."""
    return await adaptive_service.get_recommendations(user=current_user, db=db, limit=limit)


@router.get(
    "/study-plan",
    response_model=AdaptiveStudyPlanResponse,
    status_code=status.HTTP_200_OK,
    summary="Get personalized day-by-day study plan",
    description="Generates a deterministic study plan covering a short horizon (default 7 days) grounded in KTU curriculum and student history.",
)
async def get_study_plan(
    duration_days: Optional[int] = Query(default=7, ge=1, le=14, description="Horizon duration in days"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    adaptive_service: AdaptiveLearningService = Depends(get_adaptive_learning_service),
) -> AdaptiveStudyPlanResponse:
    """Return a lightweight personalized study plan for the authenticated student."""
    return await adaptive_service.get_study_plan(user=current_user, db=db, duration_days=duration_days)
