import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class ProgressOverviewResponse(BaseModel):
    """Overall learning intelligence metrics for a student."""

    model_config = ConfigDict(from_attributes=True)

    subjects_active: int = Field(..., description="Count of distinct subjects with active learning activity")
    topics_studied: int = Field(..., description="Count of distinct topics studied in grounded sessions")
    grounded_activities: int = Field(..., description="Total count of grounded learning activities")
    tasks_completed: int = Field(..., description="Total completed daily tasks")
    tasks_generated: int = Field(..., description="Total generated daily tasks")
    quizzes_completed: int = Field(..., description="Total completed knowledge checks")
    average_quiz_percentage: Optional[float] = Field(None, description="Average quiz percentage (null if none completed)")
    exam_practices_completed: int = Field(default=0, description="Total completed exam practice sessions")
    pyqs_completed: int = Field(default=0, description="Total completed PYQ practice sessions")
    average_exam_practice_percentage: Optional[float] = Field(None, description="Average exam practice percentage (null if none completed)")
    weak_topics_count: int = Field(..., description="Count of topics currently flagged for review")
    recommendations: List[str] = Field(default_factory=list, description="Deterministic academic recommendations")
    overall_mastery_percentage: Optional[float] = Field(default=None, description="Average demonstrated academic mastery across active semester subjects")


class SubjectProgressItem(BaseModel):
    """Progress metrics for a specific KTU subject."""

    model_config = ConfigDict(from_attributes=True)

    subject_id: uuid.UUID
    subject_code: str
    subject_name: str
    semester: Optional[str] = None
    branch: Optional[str] = None
    status: str = Field(..., description="'ACTIVE' if student has learning activity, else 'NOT_STARTED'")
    topics_studied: int = 0
    grounded_activity_count: int = 0
    tasks_completed: int = 0
    quizzes_completed: int = 0
    average_quiz_percentage: Optional[float] = None
    last_activity_at: Optional[datetime] = None
    weak_topic_count: int = 0
    practice_attempts: int = 0
    practice_completed: int = 0
    practice_average_score: Optional[float] = None
    mastery_percentage: float = Field(default=0.0, description="Composite demonstrated academic mastery (0-100%)")
    practice_competency: float = Field(default=0.0, description="Damped practice competency score")
    topic_coverage: float = Field(default=0.0, description="Grounded syllabus topic coverage")
    topics_covered: int = Field(default=0, description="Count of syllabus modules/topics with verified assessment evidence")
    topics_total: int = Field(default=5, description="Total canonical syllabus modules/topics in the subject")
    modules_breakdown: Optional[List[Dict[str, Any]]] = Field(default=None, description="Per-module evidence and mastery breakdown")
    pyq_readiness: Optional[float] = Field(default=None, description="PYQ performance (redistributed if no PYQ documents exist)")
    weak_topic_recovery: float = Field(default=100.0, description="Remediation percentage of identified weak topics")
    pyq_available: bool = Field(default=False, description="Whether authentic PYQ materials exist for this subject")


class SubjectProgressResponse(BaseModel):
    """List of subject progress items for the student."""

    items: List[SubjectProgressItem]
    total: int


class SubjectInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    semester: Optional[str] = None
    branch: Optional[str] = None
    description: Optional[str] = None


class SubjectStatistics(BaseModel):
    topics_studied: int
    grounded_activities: int
    tasks_completed: int
    quizzes_completed: int
    average_quiz_percentage: Optional[float] = None
    weak_topic_count: int = 0
    last_activity_at: Optional[datetime] = None
    practice_attempts: int = 0
    practice_completed: int = 0
    practice_average_score: Optional[float] = None


class SubjectTopicProgress(BaseModel):
    topic: str
    module: Optional[str] = None
    activity_count: int = 0
    quiz_count: int = 0
    average_quiz_percentage: Optional[float] = None
    needs_review: bool = False
    last_studied_at: Optional[datetime] = None


class RecentActivityItem(BaseModel):
    """Single recent learning activity record for student-facing feed."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    activity_type: str
    source: str
    subject_code: Optional[str] = None
    subject_name: Optional[str] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    query: Optional[str] = None
    created_at: datetime
    metadata: Optional[Dict[str, Any]] = None


class SubjectDetailResponse(BaseModel):
    """Detailed progress breakdown for a single KTU subject."""

    subject: SubjectInfo
    statistics: SubjectStatistics
    topics: List[SubjectTopicProgress]
    recent_activities: List[RecentActivityItem] = Field(default_factory=list)
    weak_topics: List[str] = Field(default_factory=list)


class TopicProgressItem(BaseModel):
    """Topic-level aggregation metrics."""

    model_config = ConfigDict(from_attributes=True)

    topic: str
    subject_id: Optional[uuid.UUID] = None
    subject_code: Optional[str] = None
    module: Optional[str] = None
    activity_count: int = 0
    quiz_attempt_count: int = 0
    quiz_average_percentage: Optional[float] = None
    tasks_completed: int = 0
    last_studied_at: Optional[datetime] = None
    incorrect_answer_count: int = 0
    needs_review: bool = False
    review_reason: Optional[str] = None


class TopicsProgressResponse(BaseModel):
    items: List[TopicProgressItem]
    total: int


class WeakTopicItem(BaseModel):
    """Topic requiring academic review based on deterministic evaluation."""

    model_config = ConfigDict(from_attributes=True)

    topic: str
    subject_code: Optional[str] = None
    module: Optional[str] = None
    quiz_average_percentage: Optional[float] = None
    incorrect_answers: int = 0
    reason: str
    detected_at: Optional[datetime] = None


class WeakTopicsResponse(BaseModel):
    items: List[WeakTopicItem]
    total: int


class RecentActivityResponse(BaseModel):
    items: List[RecentActivityItem]
    total: int


class QuizAttemptSummary(BaseModel):
    attempt_id: uuid.UUID
    quiz_id: uuid.UUID
    title: str
    subject_code: Optional[str] = None
    score: float
    total_questions: int
    percentage: float
    completed_at: Optional[datetime] = None
    weak_topics: List[str] = Field(default_factory=list)


class SubjectQuizPerformance(BaseModel):
    subject_code: str
    subject_name: Optional[str] = None
    quizzes_completed: int
    average_percentage: float


class QuizPerformanceResponse(BaseModel):
    """Deterministic quiz analytics for the authenticated student."""

    total_quizzes_generated: int
    quizzes_completed: int
    average_score: Optional[float] = None
    average_percentage: Optional[float] = None
    highest_percentage: Optional[float] = None
    lowest_percentage: Optional[float] = None
    recent_attempts: List[QuizAttemptSummary] = Field(default_factory=list)
    subject_performance: List[SubjectQuizPerformance] = Field(default_factory=list)
    weak_topics: List[str] = Field(default_factory=list)


class DailyTaskSummary(BaseModel):
    task_id: uuid.UUID
    title: str
    task_type: str
    subject_code: Optional[str] = None
    module: Optional[str] = None
    topic: Optional[str] = None
    status: str
    completed_at: Optional[datetime] = None


class TaskPerformanceResponse(BaseModel):
    """Deterministic daily task progress analytics."""

    tasks_generated: int
    tasks_completed: int
    tasks_skipped: int
    tasks_pending: int
    completion_percentage: Optional[float] = None
    recent_completed_tasks: List[DailyTaskSummary] = Field(default_factory=list)
