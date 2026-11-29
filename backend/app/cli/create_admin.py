import argparse
import asyncio
import sys
from sqlalchemy import select

from app.core.security import hash_password
from app.db.models.student_profile import StudentProfile
from app.db.models.user import User
from app.db.session import async_session_factory, engine


async def create_admin_user(username: str, email: str, password: str, branch: str = "CSE", semester: str = "S7"):
    """Create or promote a user to administrator role."""
    async with async_session_factory() as session:
        # Check if user already exists
        stmt = select(User).where((User.username == username) | (User.email == email))
        existing = (await session.execute(stmt)).scalar_one_or_none()

        if existing:
            print(f"User '{username}' / '{email}' already exists. Promoting to 'admin' role...")
            existing.role = "admin"
            existing.is_active = True
            existing.is_verified = True
            existing.password_hash = hash_password(password)
            await session.commit()
            print(f"Successfully promoted user '{existing.username}' (ID: {existing.id}) to admin.")
            return

        user = User(
            username=username,
            email=email,
            password_hash=hash_password(password),
            role="admin",
            is_active=True,
            is_verified=True,
        )
        session.add(user)
        await session.flush()

        profile = StudentProfile(
            user_id=user.id,
            branch=branch,
            active_semester=semester,
        )
        session.add(profile)
        await session.commit()
        print(f"Admin user '{username}' created successfully! (User ID: {user.id})")


def main():
    parser = argparse.ArgumentParser(description="Create or promote an administrator account for KTU AI Assistant.")
    parser.add_argument("username", help="Administrator username")
    parser.add_argument("email", help="Administrator email address")
    parser.add_argument("password", help="Administrator password (min 8 chars)")
    parser.add_argument("--branch", default="CSE", help="Associated branch (default: CSE)")
    parser.add_argument("--semester", default="S7", help="Associated semester (default: S7)")

    args = parser.parse_args()

    if len(args.password) < 8:
        print("Error: Password must be at least 8 characters long.", file=sys.stderr)
        sys.exit(1)

    asyncio.run(create_admin_user(args.username, args.email, args.password, args.branch, args.semester))


if __name__ == "__main__":
    main()
