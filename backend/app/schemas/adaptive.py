import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class AdaptiveSubjectInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Optional[uuid.UUID] = None
    code: str
    name: str


class AdaptiveRecommendation(BaseModel):
    """Structured deterministic recommendation produced by the Adaptive Learning Engine."""

    model_config = ConfigDict(from_attributes=True)

    recommendation_type: str = Field(
        ...,
        description="Type of recommendation: REVIEW_WEAK_TOPIC, REINFORCE_RECENT_TOPIC, START_NEW_SUBJECT, REVIEW_OLD_TOPIC, PRACTICE_TOPIC",
    )
    priority: str = Field(
        ...,
        description="Priority level: HIGH, MEDIUM, LOW",
    )
    subject_id: Optional[uuid.UUID] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    subject: Optional[AdaptiveSubjectInfo] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    reason: str
    suggested_activity: str = Field(
        ...,
        description="Suggested activity: QUIZ, REVIEW, RECALL, EXPLAIN, APPLICATION",
    )
    estimated_minutes: int = 15
    source: str = Field(
        ...,
        description="Underlying source: QUIZ_PERFORMANCE, RECENT_LEARNING, CURRICULUM_SYLLABUS, HISTORICAL_ACTIVITY",
    )
    generated_from: Optional[str] = None


class AdaptiveNextResponse(BaseModel):
    """Student's highest-priority recommended next learning action."""

    model_config = ConfigDict(from_attributes=True)

    has_recommendation: bool = True
    recommendation_type: Optional[str] = None
    priority: Optional[str] = None
    subject_id: Optional[uuid.UUID] = None
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    subject: Optional[AdaptiveSubjectInfo] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    reason: Optional[str] = None
    suggested_activity: Optional[str] = None
    estimated_minutes: int = 15
    source: Optional[str] = None
    generated_from: Optional[str] = None
    message: Optional[str] = None


class AdaptiveRecommendationsResponse(BaseModel):
    """Ordered list of personalized recommendations."""

    items: List[AdaptiveRecommendation]
    total: int


class AdaptiveStudyPlanDay(BaseModel):
    """Single-day recommendation in a multi-day personalized study plan."""

    day: int
    subject_code: str
    subject_name: Optional[str] = None
    module: Optional[str] = None
    topic: str
    activity: str
    estimated_minutes: int = 15
    reason: Optional[str] = None


class AdaptiveStudyPlanResponse(BaseModel):
    """Personalized day-by-day study plan covering a short horizon."""

    duration_days: int
    days: List[AdaptiveStudyPlanDay]
