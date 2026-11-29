from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_role
from app.db.models.user import User
from app.db.session import get_db
from app.schemas.auth import (
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserSafeResponse,
)
from app.services.auth import authenticate_user, register_user

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register New Student Account",
    description="Creates a new student account, initializes a CSE S7 academic profile, and returns an access token.",
)
async def register(
    payload: UserRegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Register a new student account and issue authentication credentials."""
    user, token = await register_user(db, payload)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserSafeResponse(
            id=user.id,
            username=user.username,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
            branch=user.profile.branch if user.profile else "CSE",
            active_semester=user.profile.active_semester if user.profile else "S7",
            total_points=user.profile.total_points if user.profile else 0,
            current_streak=user.profile.current_streak if user.profile else 0,
            created_at=user.created_at,
        ),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="User Login",
    description="Authenticate with username/email and password to receive an access token.",
)
async def login(
    payload: UserLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Authenticate student credentials and generate JWT token."""
    user, token = await authenticate_user(db, payload)
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserSafeResponse(
            id=user.id,
            username=user.username,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
            branch=user.profile.branch if user.profile else "CSE",
            active_semester=user.profile.active_semester if user.profile else "S7",
            total_points=user.profile.total_points if user.profile else 0,
            current_streak=user.profile.current_streak if user.profile else 0,
            created_at=user.created_at,
        ),
    )


@router.get(
    "/me",
    response_model=UserSafeResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Current Authenticated User",
    description="Returns the currently authenticated user identity and basic profile information.",
)
async def get_me(
    current_user: User = Depends(get_current_user),
) -> UserSafeResponse:
    """Retrieve identity and active context of the authenticated user."""
    return UserSafeResponse(
        id=current_user.id,
        username=current_user.username,
        email=current_user.email,
        role=current_user.role,
        is_active=current_user.is_active,
        branch=current_user.profile.branch if current_user.profile else "CSE",
        active_semester=current_user.profile.active_semester if current_user.profile else "S7",
        total_points=current_user.profile.total_points if current_user.profile else 0,
        current_streak=current_user.profile.current_streak if current_user.profile else 0,
        created_at=current_user.created_at,
    )


@router.get(
    "/admin-test",
    status_code=status.HTTP_200_OK,
    summary="Admin Authorization Verification Route",
    description="Endpoint restricted to administrators used to verify role enforcement.",
)
async def admin_test_route(
    current_admin: User = Depends(require_role("admin")),
):
    """Endpoint accessible only by administrators."""
    return {"status": "ok", "message": f"Welcome Admin {current_admin.username}"}
