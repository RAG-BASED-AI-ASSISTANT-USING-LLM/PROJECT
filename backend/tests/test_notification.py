import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.auth import create_access_token, hash_password
from app.services.notification import get_notification_service


async def create_test_student(username: str, email: str, branch: str = "CSE", semester: str = "S7"):
    async with async_session_factory() as session:
        user = User(
            username=username,
            email=email.lower(),
            password_hash=hash_password("Password123!"),
            role="student",
            is_active=True,
            is_verified=True,
        )
        from app.db.models.student_profile import StudentProfile
        profile = StudentProfile(
            branch=branch,
            active_semester=semester,
            user=user,
        )
        session.add(user)
        session.add(profile)
        await session.commit()
        await session.refresh(user, attribute_names=["profile"])
        token = create_access_token({"sub": str(user.id), "role": user.role, "username": user.username})
        return user, token


@pytest.mark.asyncio
async def test_notifications_full_lifecycle_and_isolation(async_client: AsyncClient):
    """Verify notifications creation, retrieval, mark read, and cross-user isolation."""
    u1, token1 = await create_test_student("notif_stud_1", "notif1@test.ktu.edu", "CSE", "S7")
    u2, token2 = await create_test_student("notif_stud_2", "notif2@test.ktu.edu", "ECE", "S5")

    h1 = {"Authorization": f"Bearer {token1}"}
    h2 = {"Authorization": f"Bearer {token2}"}

    # 1. Initial list empty
    res1 = await async_client.get("/api/v1/notifications?limit=20", headers=h1)
    assert res1.status_code == 200
    assert res1.json()["unread_count"] == 0
    assert len(res1.json()["items"]) == 0

    # 2. Dispatch notification for User 1
    notif_svc = get_notification_service()
    async with async_session_factory() as db:
        n = await notif_svc.create_notification_if_not_exists(
            user_id=u1.id,
            type="BADGE_UNLOCKED",
            title="Badge unlocked: First Step",
            message="Unlocked First Step!",
            link="/achievements",
            reference_id="badge_first_step",
            db=db,
        )
        assert n is not None

        # Verify duplicate reference_id is ignored (idempotent)
        dup = await notif_svc.create_notification_if_not_exists(
            user_id=u1.id,
            type="BADGE_UNLOCKED",
            title="Badge unlocked: First Step",
            message="Unlocked First Step!",
            link="/achievements",
            reference_id="badge_first_step",
            db=db,
        )
        assert dup is None

    # 3. User 1 sees notification
    res1_after = await async_client.get("/api/v1/notifications?limit=20", headers=h1)
    assert res1_after.status_code == 200
    data1 = res1_after.json()
    assert data1["unread_count"] == 1
    assert len(data1["items"]) == 1
    notif_id = data1["items"][0]["id"]

    # 4. User 2 cannot see User 1's notification (User isolation)
    res2 = await async_client.get("/api/v1/notifications?limit=20", headers=h2)
    assert res2.status_code == 200
    assert res2.json()["unread_count"] == 0
    assert len(res2.json()["items"]) == 0

    # 5. User 2 cannot mark User 1's notification read (Security validation)
    res_tamper = await async_client.patch(f"/api/v1/notifications/{notif_id}/read", headers=h2)
    assert res_tamper.status_code == 404

    # 6. User 1 marks read
    res_read = await async_client.patch(f"/api/v1/notifications/{notif_id}/read", headers=h1)
    assert res_read.status_code == 200
    res1_marked = await async_client.get("/api/v1/notifications?limit=20", headers=h1)
    assert res1_marked.json()["unread_count"] == 0
    assert res1_marked.json()["items"][0]["is_read"] is True

    # 7. Mark all read
    res_all = await async_client.post("/api/v1/notifications/mark-all-read", headers=h1)
    assert res_all.status_code == 200
