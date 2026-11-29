import re
import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class SubjectBase(BaseModel):
    """Base schema for KTU academic subject."""

    branch: str = Field(default="CSE", min_length=2, max_length=50, description="Engineering branch")
    semester: str = Field(default="S7", min_length=2, max_length=10, description="Academic semester (e.g. S1-S8)")
    code: str = Field(..., min_length=2, max_length=30, description="KTU Course code (e.g. CS701, CST401)")
    name: str = Field(..., min_length=2, max_length=255, description="Full subject course title")
    description: Optional[str] = Field(None, description="Course summary or syllabus outline")

    @field_validator("semester")
    @classmethod
    def validate_semester(cls, v: str) -> str:
        clean = v.strip().upper()
        match = re.match(r"^(S[1-8])(?:\s+[A-Z]+)?$", clean)
        if not match:
            raise ValueError(f"Invalid semester '{v}'. Must be S1 through S8")
        return match.group(1)

    @field_validator("code")
    @classmethod
    def format_code(cls, v: str) -> str:
        clean = v.strip().upper()
        if not clean:
            raise ValueError("Subject code cannot be empty")
        return clean


class SubjectCreate(SubjectBase):
    """Schema for administrator creating a new subject."""
    pass


class SubjectUpdate(BaseModel):
    """Schema for updating subject attributes."""

    branch: Optional[str] = Field(None, min_length=2, max_length=50)
    semester: Optional[str] = Field(None, min_length=2, max_length=10)
    code: Optional[str] = Field(None, min_length=2, max_length=30)
    name: Optional[str] = Field(None, min_length=2, max_length=255)
    description: Optional[str] = None

    @field_validator("semester")
    @classmethod
    def validate_semester(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        clean = v.strip().upper()
        match = re.match(r"^(S[1-8])(?:\s+[A-Z]+)?$", clean)
        if not match:
            raise ValueError(f"Invalid semester '{v}'. Must be S1 through S8")
        return match.group(1)

    @field_validator("code")
    @classmethod
    def format_code(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        clean = v.strip().upper()
        if not clean:
            raise ValueError("Subject code cannot be empty")
        return clean


class SubjectResponse(SubjectBase):
    """Response schema representing an academic subject."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    document_count: Optional[int] = 0


class SubjectListResponse(BaseModel):
    """Paginated or listed subjects response."""

    items: List[SubjectResponse]
    total: int
