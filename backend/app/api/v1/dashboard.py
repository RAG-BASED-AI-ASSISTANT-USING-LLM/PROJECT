import logging
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.schemas.dashboard import DashboardSummaryResponse
from app.schemas.daily_task import DailyTaskResponse
from app.services.daily_task import DailyTaskService, get_daily_task_service
from app.services.progress import ProgressService, get_progress_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])

# In-memory dashboard summary cache with 60s TTL
_dashboard_summary_cache: Dict[str, Tuple[float, DashboardSummaryResponse]] = {}


def invalidate_dashboard_cache(user_id: Optional[Any] = None) -> None:
    """Invalidate cached dashboard summary for a specific student or all students."""
    if user_id:
        _dashboard_summary_cache.pop(str(user_id), None)
    else:
        _dashboard_summary_cache.clear()


@router.get(
    "/summary",
    response_model=DashboardSummaryResponse,
    summary="Get optimized dashboard summary",
    description="Returns single consolidated summary of student academic overview, active subjects, today's daily task, points, and recent activity.",
)
async def get_dashboard_summary(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    progress_service: ProgressService = Depends(get_progress_service),
    daily_task_service: DailyTaskService = Depends(get_daily_task_service),
) -> DashboardSummaryResponse:
    """Consolidated lightweight dashboard summary endpoint."""
    now_ts = time.time()
    user_key = str(user.id)
    if user_key in _dashboard_summary_cache:
        cache_ts, cached_res = _dashboard_summary_cache[user_key]
        if (now_ts - cache_ts) < 60.0:
            return cached_res
    # 1. Profile information (pre-loaded on user via joinedload in get_current_user)
    profile = user.profile
    if not profile:
        prof_stmt = select(StudentProfile).where(StudentProfile.user_id == user.id)
        profile = (await db.execute(prof_stmt)).scalar_one_or_none()

    active_sem = profile.active_semester if profile else "S7"
    branch = profile.branch if profile else "CSE"
    total_pts = profile.total_points if profile else 0
    current_streak = profile.current_streak if profile else 0

    # 2. Subject progress summary (computed once and reused across overview and cards)
    subj_res = await progress_service.get_subject_progress(user=user, db=db)
    active_subjects = [s for s in subj_res.items if s.status == "ACTIVE" or s.semester == active_sem]

    # 3. Overview metrics (reuses pre-computed subj_res to avoid duplicate queries)
    overview = await progress_service.get_overview(user=user, db=db, subj_res=subj_res)

    # 4. Today's daily task
    today_task_model = await daily_task_service.get_today_task(user_id=user.id, db=db)
    today_task = None
    if today_task_model:
        today_task = DailyTaskResponse.model_validate(today_task_model)

    # 5. Recent activity (limit 5 for fast initial render)
    recent_act_res = await progress_service.get_recent_activity(user=user, db=db, limit=5)

    response = DashboardSummaryResponse(
        active_semester=active_sem,
        branch=branch,
        overview=overview,
        active_subjects=active_subjects,
        today_task=today_task,
        recent_activity=recent_act_res.items,
        total_points=total_pts,
        current_streak=current_streak,
    )
    _dashboard_summary_cache[user_key] = (time.time(), response)
    return response
