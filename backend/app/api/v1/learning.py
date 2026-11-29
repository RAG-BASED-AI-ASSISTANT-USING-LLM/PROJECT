import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.learning_activity import (
    LearningActivityListResponse,
    LearningActivityResponse,
    LearningSummaryResponse,
)
from app.services.learning_activity import (
    LearningActivityService,
    get_learning_activity_service,
)

router = APIRouter(prefix="/learning", tags=["Student Learning Activity"])


@router.get(
    "/activity",
    response_model=LearningActivityListResponse,
    status_code=status.HTTP_200_OK,
    summary="Get student learning activities (paginated)",
    description="Retrieve paginated history of study and chat interactions for the authenticated student.",
)
async def get_learning_activities(
    limit: int = Query(20, ge=1, le=100, description="Number of activities to return per page"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    activity_type: Optional[str] = Query(None, description="Filter by activity type (e.g., CHAT, TOPIC_STUDIED)"),
    subject_id: Optional[uuid.UUID] = Query(None, description="Filter by subject UUID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    learning_service: LearningActivityService = Depends(get_learning_activity_service),
) -> LearningActivityListResponse:
    """Retrieve user-isolated paginated learning activity history."""
    activities, total = await learning_service.get_user_activities(
        user_id=current_user.id,
        activity_type=activity_type,
        subject_id=subject_id,
        limit=limit,
        offset=offset,
        db=db,
    )
    return LearningActivityListResponse(
        items=[learning_service.to_response(a) for a in activities],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/activity/recent",
    response_model=List[LearningActivityResponse],
    status_code=status.HTTP_200_OK,
    summary="Get recent student learning activities",
    description="Retrieve the latest learning and study events for the authenticated student.",
)
async def get_recent_activities(
    limit: int = Query(10, ge=1, le=50, description="Number of recent activities to return"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    learning_service: LearningActivityService = Depends(get_learning_activity_service),
) -> List[LearningActivityResponse]:
    """Retrieve most recent learning activities ensuring user isolation."""
    activities = await learning_service.get_recent_activity(
        user_id=current_user.id,
        limit=limit,
        db=db,
    )
    return [learning_service.to_response(a) for a in activities]


@router.get(
    "/activity/subjects/{subject_id}",
    response_model=LearningActivityListResponse,
    status_code=status.HTTP_200_OK,
    summary="Get student learning activities for a specific subject",
    description="Retrieve paginated learning events for a subject belonging to the authenticated student.",
)
async def get_subject_activities(
    subject_id: uuid.UUID,
    limit: int = Query(20, ge=1, le=100, description="Page limit"),
    offset: int = Query(0, ge=0, description="Page offset"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    learning_service: LearningActivityService = Depends(get_learning_activity_service),
) -> LearningActivityListResponse:
    """Retrieve activities filtered by academic subject for the student."""
    activities, total = await learning_service.get_subject_activity(
        user_id=current_user.id,
        subject_id=subject_id,
        limit=limit,
        offset=offset,
        db=db,
    )
    return LearningActivityListResponse(
        items=[learning_service.to_response(a) for a in activities],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/activity/topics/{topic}",
    response_model=LearningActivityListResponse,
    status_code=status.HTTP_200_OK,
    summary="Get student learning activities for a specific topic",
    description="Retrieve paginated learning events matching a topic for the authenticated student.",
)
async def get_topic_activities(
    topic: str,
    limit: int = Query(20, ge=1, le=100, description="Page limit"),
    offset: int = Query(0, ge=0, description="Page offset"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    learning_service: LearningActivityService = Depends(get_learning_activity_service),
) -> LearningActivityListResponse:
    """Retrieve activities filtered by topic for the authenticated student."""
    activities, total = await learning_service.get_topic_activity(
        user_id=current_user.id,
        topic=topic,
        limit=limit,
        offset=offset,
        db=db,
    )
    return LearningActivityListResponse(
        items=[learning_service.to_response(a) for a in activities],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/summary",
    response_model=LearningSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get student learning activity summary",
    description="Aggregates student study history, recent subjects, topics, and counts.",
)
async def get_learning_summary(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    learning_service: LearningActivityService = Depends(get_learning_activity_service),
) -> LearningSummaryResponse:
    """Retrieve aggregated learning summary strictly isolated to the authenticated student."""
    return await learning_service.get_activity_summary(
        user_id=current_user.id,
        db=db,
    )
