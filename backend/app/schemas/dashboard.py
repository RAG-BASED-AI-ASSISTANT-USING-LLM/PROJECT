import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.daily_task import DailyTaskResponse
from app.schemas.progress import ProgressOverviewResponse, RecentActivityItem, SubjectProgressItem


class DashboardSummaryResponse(BaseModel):
    """High-performance single round-trip dashboard summary."""

    active_semester: str
    branch: str
    overview: ProgressOverviewResponse
    active_subjects: List[SubjectProgressItem]
    today_task: Optional[DailyTaskResponse] = None
    recent_activity: List[RecentActivityItem] = Field(default_factory=list)
    total_points: int = 0
    current_streak: int = 0
