import logging
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.db.models.user import User
from app.schemas.notification import NotificationListResponse
from app.services.notification import NotificationService, get_notification_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Notifications"])


@router.get(
    "/notifications",
    response_model=NotificationListResponse,
    summary="Get user-scoped notifications and unread badge count",
    description="Returns recent notifications and unread count for the authenticated student.",
)
async def get_notifications(
    limit: int = Query(default=20, ge=1, le=50, description="Max notifications to retrieve"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: NotificationService = Depends(get_notification_service),
) -> NotificationListResponse:
    """Retrieve user-scoped notifications."""
    return await service.get_user_notifications(
        user_id=user.id,
        db=db,
        limit=limit,
    )


@router.patch(
    "/notifications/{notification_id}/read",
    summary="Mark a notification as read",
    description="Marks a specific notification as read, ensuring strict ownership by the authenticated student.",
)
async def mark_notification_read(
    notification_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: NotificationService = Depends(get_notification_service),
):
    """Mark a notification as read."""
    success = await service.mark_as_read(
        notification_id=notification_id,
        user_id=user.id,
        db=db,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found",
        )
    return {"status": "success", "id": str(notification_id), "is_read": True}


@router.post(
    "/notifications/mark-all-read",
    summary="Mark all notifications as read",
    description="Marks all unread notifications as read for the authenticated student.",
)
async def mark_all_notifications_read(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: NotificationService = Depends(get_notification_service),
):
    """Mark all unread notifications as read."""
    count = await service.mark_all_as_read(user_id=user.id, db=db)
    return {"status": "success", "marked_read_count": count}
