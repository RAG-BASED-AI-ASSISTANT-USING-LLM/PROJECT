from typing import Tuple
from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.security import create_access_token, hash_password, verify_password
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.schemas.auth import UserLoginRequest, UserRegisterRequest


async def register_user(db: AsyncSession, payload: UserRegisterRequest) -> Tuple[User, str]:
    """Register a new student user, seed default CSE/S7 academic profile, and generate access token."""
    # 1. Check for existing username or email
    stmt = select(User).where(
        or_(
            User.username == payload.username,
            User.email == payload.email.lower(),
        )
    )
    result = await db.execute(stmt)
    existing_user = result.scalar_one_or_none()

    if existing_user:
        if existing_user.username.lower() == payload.username.lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A student account with this username already exists",
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A student account with this email address already exists",
            )

    # 2. Hash password securely
    hashed_pwd = hash_password(payload.password)

    # 3. Create user entity
    new_user = User(
        username=payload.username,
        email=payload.email.lower(),
        password_hash=hashed_pwd,
        role="student",
        is_active=True,
        is_verified=False,
    )

    # 4. Create default student profile for V1 (Branch: CSE, Semester: S7)
    profile = StudentProfile(
        branch="CSE",
        active_semester="S7",
        user=new_user,
    )

    db.add(new_user)
    db.add(profile)
    await db.commit()
    await db.refresh(new_user, attribute_names=["profile"])

    # 5. Issue JWT access token
    access_token = create_access_token(
        data={"sub": str(new_user.id), "role": new_user.role, "username": new_user.username}
    )

    return new_user, access_token


async def authenticate_user(db: AsyncSession, payload: UserLoginRequest) -> Tuple[User, str]:
    """Verify login credentials and return authenticated user with JWT access token."""
    login_ident = payload.username_or_email.strip()

    stmt = (
        select(User)
        .where(
            or_(
                User.username == login_ident,
                User.email == login_ident.lower(),
            )
        )
        .options(joinedload(User.profile))
    )
    result = await db.execute(stmt)
    user = result.unique().scalar_one_or_none()

    generic_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid username/email or password",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not user:
        raise generic_error

    if not verify_password(payload.password, user.password_hash):
        raise generic_error

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive or disabled. Contact administrator.",
        )

    access_token = create_access_token(
        data={"sub": str(user.id), "role": user.role, "username": user.username}
    )

    return user, access_token
