from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.profile import ProfileResponse, ProfileUpdateRequest
from app.services.profile import build_profile_response, update_user_profile

router = APIRouter(prefix="/profile", tags=["Student Profile"])


@router.get(
    "",
    response_model=ProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Student Profile",
    description="Retrieve the authenticated student's profile, engineering branch, and active semester.",
)
async def get_profile(
    current_user: User = Depends(get_current_user),
) -> ProfileResponse:
    """Retrieve profile details for currently logged-in student."""
    return build_profile_response(current_user)


@router.patch(
    "",
    response_model=ProfileResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Student Profile",
    description="Update username or change active semester (S1-S8).",
)
async def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProfileResponse:
    """Update profile fields such as username or active semester for authenticated user."""
    return await update_user_profile(db, current_user, payload)
