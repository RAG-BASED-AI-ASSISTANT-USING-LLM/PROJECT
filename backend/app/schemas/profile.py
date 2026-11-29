import re
import uuid
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

VALID_SEMESTERS = {"S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"}


class ProfileResponse(BaseModel):
    """Student profile response schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(..., description="Unique user identifier")
    username: str = Field(..., description="Student username")
    email: str = Field(..., description="Registered email address")
    role: str = Field(..., description="User role")
    branch: str = Field(..., description="Branch of engineering")
    active_semester: str = Field(..., description="Current active semester (S1-S8)")
    total_points: int = Field(default=0, description="Server-authoritative total gamification points")
    current_streak: int = Field(default=0, description="Consecutive active learning days streak")


class ProfileUpdateRequest(BaseModel):
    """Payload for updating student profile details."""

    username: Optional[str] = Field(
        None,
        min_length=3,
        max_length=50,
        pattern=r"^[a-zA-Z0-9_\.]+$",
        description="Updated username",
    )
    active_semester: Optional[str] = Field(
        None,
        description="Target active semester (S1-S8 or S[1-8] CSE)",
        examples=["S7", "S7 CSE"],
    )

    @field_validator("active_semester")
    @classmethod
    def validate_semester(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v_clean = v.strip().upper()
        # Match S1-S8 optionally followed by branch e.g. "S7" or "S7 CSE"
        match = re.match(r"^(S[1-8])(?:\s+[A-Z]+)?$", v_clean)
        if not match:
            raise ValueError(f"Invalid semester '{v}'. Must be one of {sorted(list(VALID_SEMESTERS))}")
        # Return canonical semester code (e.g. S7)
        return match.group(1)
