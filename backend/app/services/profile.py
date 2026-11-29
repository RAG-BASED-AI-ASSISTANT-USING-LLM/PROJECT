from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.schemas.profile import ProfileResponse, ProfileUpdateRequest


def build_profile_response(user: User) -> ProfileResponse:
    """Format user model and related student profile into API response."""
    branch = user.profile.branch if user.profile else "CSE"
    active_semester = user.profile.active_semester if user.profile else "S7"
    total_points = user.profile.total_points if user.profile else 0
    current_streak = user.profile.current_streak if user.profile else 0

    return ProfileResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        role=user.role,
        branch=branch,
        active_semester=active_semester,
        total_points=total_points,
        current_streak=current_streak,
    )


async def update_user_profile(
    db: AsyncSession,
    user: User,
    payload: ProfileUpdateRequest,
) -> ProfileResponse:
    """Update authenticated student username or active academic semester."""
    # 1. Update username if supplied and different
    if payload.username and payload.username != user.username:
        # Check uniqueness
        stmt = select(User).where(User.username == payload.username)
        res = await db.execute(stmt)
        conflict = res.scalar_one_or_none()
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Username '{payload.username}' is already in use",
            )
        user.username = payload.username

    # 2. Update active semester if supplied
    if payload.active_semester:
        if not user.profile:
            # Create profile if not already existing
            user.profile = StudentProfile(
                user_id=user.id,
                branch="CSE",
                active_semester=payload.active_semester,
            )
            db.add(user.profile)
        else:
            user.profile.active_semester = payload.active_semester

    await db.commit()
    await db.refresh(user, attribute_names=["profile"])

    return build_profile_response(user)
