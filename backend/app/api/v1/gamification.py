import logging
from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.db.models.user import User
from app.schemas.gamification import BadgesListResponse, LeaderboardResponse, PointHistoryResponse
from app.services.gamification import GamificationService, get_gamification_service
from app.services.leaderboard import LeaderboardService, get_leaderboard_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Gamification & Leaderboard"])


@router.get(
    "/gamification/point-history",
    response_model=PointHistoryResponse,
    summary="Get student point transaction audit history",
    description="Returns server-authoritative audit history of all point transactions with activity labels and running balance.",
)
async def get_point_history(
    limit: int = Query(default=20, ge=1, le=100, description="Items per page"),
    offset: int = Query(default=0, ge=0, description="Offset for pagination"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    gamification_service: GamificationService = Depends(get_gamification_service),
) -> PointHistoryResponse:
    """Retrieve paginated student point transaction history."""
    return await gamification_service.get_point_history(
        user_id=user.id,
        limit=limit,
        offset=offset,
        db=db,
    )


@router.get(
    "/gamification/badges",
    response_model=BadgesListResponse,
    summary="Get all badges and student unlock progress",
    description="Returns the full badge catalogue with unlock status, criteria, and completion percentage for the student.",
)
async def get_badges(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    gamification_service: GamificationService = Depends(get_gamification_service),
) -> BadgesListResponse:
    """Retrieve full badge catalogue and current unlock status for student."""
    return await gamification_service.get_student_badges(user=user, db=db)



@router.get(
    "/leaderboard",
    response_model=LeaderboardResponse,
    summary="Get branch and semester cohort leaderboard",
    description="Ranks students within the same KTU branch and semester based on server-authoritative points and accuracy.",
)
async def get_leaderboard(
    semester: Optional[str] = Query(default=None, description="Filter by KTU semester (e.g. S7)"),
    branch: Optional[str] = Query(default=None, description="Filter by engineering branch (e.g. CSE)"),
    limit: int = Query(default=50, ge=1, le=100, description="Max leaderboard entries to return"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    leaderboard_service: LeaderboardService = Depends(get_leaderboard_service),
) -> LeaderboardResponse:
    """Retrieve privacy-safe cohort leaderboard."""
    return await leaderboard_service.get_cohort_leaderboard(
        current_user=user,
        db=db,
        semester=semester,
        branch=branch,
        limit=limit,
    )
