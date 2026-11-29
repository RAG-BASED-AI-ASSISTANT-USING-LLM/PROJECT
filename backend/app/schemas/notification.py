import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class NotificationResponse(BaseModel):
    """User notification data model."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    title: str
    message: str
    link: Optional[str] = None
    reference_id: Optional[str] = None
    is_read: bool
    created_at: datetime


class NotificationListResponse(BaseModel):
    """List of recent user notifications and unread badge count."""

    items: List[NotificationResponse] = Field(default_factory=list)
    unread_count: int = 0
    total: int = 0
