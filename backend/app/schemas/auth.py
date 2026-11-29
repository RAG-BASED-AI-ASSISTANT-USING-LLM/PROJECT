from datetime import datetime
import uuid
from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRegisterRequest(BaseModel):
    """Registration payload for creating a new user and student profile."""

    username: str = Field(
        ...,
        min_length=3,
        max_length=50,
        pattern=r"^[a-zA-Z0-9_\.]+$",
        description="Unique username containing letters, numbers, dots, or underscores",
        examples=["ashwath_ktu"],
    )
    email: EmailStr = Field(
        ...,
        description="Valid student or academic email address",
        examples=["ashwath@ktu.edu.in"],
    )
    password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Secure password with a minimum length of 8 characters",
        examples=["Ktupassword123!"],
    )


class UserLoginRequest(BaseModel):
    """Login payload accepting either username or email with password."""

    username_or_email: str = Field(
        ...,
        min_length=3,
        max_length=255,
        description="Registered username or email address",
        examples=["ashwath_ktu"],
    )
    password: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Plaintext password for verification",
        examples=["Ktupassword123!"],
    )


class UserSafeResponse(BaseModel):
    """Safe user profile response omitting credentials and internal hashes."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(..., description="Unique public identifier (UUID)")
    username: str = Field(..., description="Unique student username")
    email: str = Field(..., description="Registered email address")
    role: str = Field(..., description="User access role (e.g., student, admin)")
    is_active: bool = Field(..., description="Account active status")
    branch: str = Field(default="CSE", description="Academic engineering branch")
    active_semester: str = Field(default="S7", description="Currently active academic semester")
    total_points: int = Field(default=0, description="Total gamification points")
    current_streak: int = Field(default=0, description="Current learning streak in days")
    created_at: datetime = Field(..., description="Account creation timestamp")


class TokenResponse(BaseModel):
    """Authentication token response payload."""

    access_token: str = Field(..., description="HMAC-SHA256 signed JWT Bearer access token")
    token_type: str = Field(default="bearer", description="Token authentication scheme")
    user: UserSafeResponse = Field(..., description="Authenticated user profile summary")
