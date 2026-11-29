import logging
import time
import uuid
from typing import Dict, List, Optional, Tuple
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.notification import Notification
from app.schemas.notification import NotificationListResponse, NotificationResponse

logger = logging.getLogger("app.notification")

# In-memory short-TTL cache: user_id -> (timestamp, NotificationListResponse)
_notification_cache: Dict[str, Tuple[float, NotificationListResponse]] = {}


def invalidate_user_notifications_cache(user_id: uuid.UUID) -> None:
    """Clear cached notifications for a specific user."""
    _notification_cache.pop(str(user_id), None)


class NotificationService:
    """Production service for managing user-scoped in-app notifications."""

    async def get_user_notifications(
        self,
        user_id: uuid.UUID,
        db: AsyncSession,
        limit: int = 20,
    ) -> NotificationListResponse:
        """Fetch unread count and latest notifications with user isolation and fast execution."""
        user_key = str(user_id)
        now = time.time()

        if user_key in _notification_cache:
            cache_ts, cached_res = _notification_cache[user_key]
            if (now - cache_ts) < 5.0:
                return cached_res

        # 1. Consolidated count query (unread and total in a single database roundtrip)
        counts_stmt = (
            select(
                func.count().label("total"),
                func.count().filter(Notification.is_read == False).label("unread"),  # noqa: E712
            )
            .select_from(Notification)
            .where(Notification.user_id == user_id)
        )
        counts_row = (await db.execute(counts_stmt)).one()
        total_count = counts_row[0] or 0
        unread_count = counts_row[1] or 0

        # 3. Latest notifications
        items_stmt = (
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc())
            .limit(limit)
        )
        notifications = (await db.execute(items_stmt)).scalars().all()

        response = NotificationListResponse(
            items=[NotificationResponse.model_validate(n) for n in notifications],
            unread_count=unread_count,
            total=total_count,
        )

        _notification_cache[user_key] = (now, response)
        return response

    async def create_notification_if_not_exists(
        self,
        user_id: uuid.UUID,
        type: str,
        title: str,
        message: str,
        link: Optional[str] = None,
        reference_id: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> Optional[Notification]:
        """Create a notification idempotently, strictly scoped to user_id."""
        if db is None:
            return None

        # Check deduplication reference
        if reference_id:
            check_stmt = (
                select(Notification.id)
                .where(
                    Notification.user_id == user_id,
                    Notification.reference_id == reference_id,
                )
                .limit(1)
            )
            existing = (await db.execute(check_stmt)).scalar_one_or_none()
            if existing:
                return None

        notification = Notification(
            user_id=user_id,
            type=type,
            title=title,
            message=message,
            link=link,
            reference_id=reference_id,
            is_read=False,
        )
        db.add(notification)
        await db.commit()
        await db.refresh(notification)

        invalidate_user_notifications_cache(user_id)
        logger.info(f"Created notification '{title}' for user {user_id}")
        return notification

    async def mark_as_read(
        self,
        notification_id: uuid.UUID,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> bool:
        """Mark a specific notification as read, strictly validating user ownership."""
        stmt = (
            update(Notification)
            .where(
                Notification.id == notification_id,
                Notification.user_id == user_id,
            )
            .values(is_read=True)
        )
        result = await db.execute(stmt)
        await db.commit()
        invalidate_user_notifications_cache(user_id)
        return (result.rowcount or 0) > 0

    async def mark_all_as_read(
        self,
        user_id: uuid.UUID,
        db: AsyncSession,
    ) -> int:
        """Mark all unread notifications as read for the user."""
        stmt = (
            update(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.is_read == False,  # noqa: E712
            )
            .values(is_read=True)
        )
        result = await db.execute(stmt)
        await db.commit()
        invalidate_user_notifications_cache(user_id)
        return result.rowcount or 0


_notification_service = NotificationService()


def get_notification_service() -> NotificationService:
    return _notification_service
