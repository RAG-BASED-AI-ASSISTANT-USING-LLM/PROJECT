from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID
from pydantic import BaseModel, Field


class PointTransactionResponse(BaseModel):
    """Point transaction representation."""
    id: UUID
    points: int
    category: str
    reference_id: Optional[UUID] = None
    description: str
    created_at: datetime

    class Config:
        from_attributes = True


class PointHistoryItem(BaseModel):
    """Human-friendly point transaction entry for student point history."""
    id: UUID
    points: int
    category: str
    activity_label: str
    description: str
    created_at: datetime
    running_balance: Optional[int] = None

    class Config:
        from_attributes = True


class PointHistoryResponse(BaseModel):
    """Paginated point transaction audit history for authenticated student."""
    current_points: int
    transactions: List[PointHistoryItem]
    total: int
    limit: int
    offset: int
    has_more: bool



class BadgeItem(BaseModel):
    """Badge catalogue item with student unlock state."""
    id: str
    name: str
    description: str
    category: str
    rarity: str
    icon: str
    bonus_points: int
    unlocked: bool = False
    unlocked_at: Optional[datetime] = None
    progress_pct: float = 0.0

    class Config:
        from_attributes = True


class BadgesListResponse(BaseModel):
    """List of all badges and user unlock statuses."""
    badges: List[BadgeItem]
    total_unlocked: int
    total_badges: int


class LeaderboardEntry(BaseModel):
    """Public leaderboard rank item without private PII."""
    rank: int
    user_id: UUID
    display_name: str
    total_points: int
    current_streak: int
    accuracy_pct: float
    is_current_user: bool = False


class LeaderboardResponse(BaseModel):
    """Rankings response scoped to branch and semester."""
    semester: str
    branch: str
    cohort_size: int
    top_entries: List[LeaderboardEntry]
    current_user_entry: Optional[LeaderboardEntry] = None


class SubmissionGamificationResult(BaseModel):
    """Gamification rewards returned upon quiz / task submission."""
    earned_points: int
    streak_bonus: int = 0
    new_streak: int = 0
    updated_total_points: int
    newly_unlocked_badges: List[BadgeItem] = Field(default_factory=list)
