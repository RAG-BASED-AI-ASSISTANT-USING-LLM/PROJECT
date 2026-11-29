import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class LearningActivityResponse(BaseModel):
    """Schema representing a single student learning activity record."""

    id: uuid.UUID
    user_id: uuid.UUID
    subject_id: Optional[uuid.UUID] = None
    document_id: Optional[uuid.UUID] = None
    topic: Optional[str] = None
    module: Optional[str] = None
    activity_type: str
    source: str = "ASSISTANT"
    query: Optional[str] = None
    duration_seconds: Optional[int] = None
    metadata_json: Optional[Dict[str, Any]] = None
    created_at: datetime
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class LearningActivityListResponse(BaseModel):
    """Paginated collection of student learning activities."""

    items: List[LearningActivityResponse]
    total: int
    limit: int
    offset: int


class RecentSubjectItem(BaseModel):
    """Subject summary entry for recently engaged subjects."""

    id: Optional[uuid.UUID] = None
    code: Optional[str] = None
    name: Optional[str] = None


class SubjectSummaryItem(BaseModel):
    """Aggregated activity count for a specific academic subject."""

    subject_id: Optional[uuid.UUID] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    activity_count: int


class LearningSummaryResponse(BaseModel):
    """Aggregated summary of student learning progress and activity history."""

    total_activities: int = Field(..., description="Total count of recorded learning activities")
    subjects_studied: int = Field(..., description="Count of distinct subjects studied")
    topics_studied: int = Field(..., description="Count of distinct topics engaged with")
    recent_subjects: List[RecentSubjectItem] = Field(
        default_factory=list, description="Recently studied academic subjects"
    )
    recent_topics: List[str] = Field(
        default_factory=list, description="Recently studied topics"
    )
    last_activity_at: Optional[datetime] = Field(
        None, description="Timestamp of the most recent learning activity"
    )
    activity_by_subject: List[SubjectSummaryItem] = Field(
        default_factory=list, description="Breakdown of learning activities grouped by subject"
    )
