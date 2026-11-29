import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_get_profile_authenticated(async_client: AsyncClient):
    """Verify authenticated user can retrieve their student profile."""
    reg = {
        "username": "profile_student",
        "email": "profile@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res = await async_client.post("/api/v1/auth/register", json=reg)
    token = res.json()["access_token"]

    profile_res = await async_client.get(
        "/api/v1/profile",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert profile_res.status_code == 200
    data = profile_res.json()
    assert data["username"] == "profile_student"
    assert data["email"] == "profile@ktu.edu.in"
    assert data["branch"] == "CSE"
    assert data["active_semester"] == "S7"


@pytest.mark.asyncio
async def test_update_profile_semester(async_client: AsyncClient):
    """Verify student can switch active semester (e.g., from S7 to S8)."""
    reg = {
        "username": "semester_student",
        "email": "semester@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res = await async_client.post("/api/v1/auth/register", json=reg)
    token = res.json()["access_token"]

    # 1. Update semester to S8
    update_res = await async_client.patch(
        "/api/v1/profile",
        json={"active_semester": "S8"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert update_res.status_code == 200
    assert update_res.json()["active_semester"] == "S8"

    # 2. Verify persistence on subsequent retrieval
    get_res = await async_client.get(
        "/api/v1/profile",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert get_res.status_code == 200
    assert get_res.json()["active_semester"] == "S8"


@pytest.mark.asyncio
async def test_update_profile_semester_with_branch_suffix(async_client: AsyncClient):
    """Verify semester string like 'S6 CSE' is accepted and normalized to S6."""
    reg = {
        "username": "suffix_student",
        "email": "suffix@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res = await async_client.post("/api/v1/auth/register", json=reg)
    token = res.json()["access_token"]

    update_res = await async_client.patch(
        "/api/v1/profile",
        json={"active_semester": "S6 CSE"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert update_res.status_code == 200
    assert update_res.json()["active_semester"] == "S6"


@pytest.mark.asyncio
async def test_update_profile_invalid_semester_rejected(async_client: AsyncClient):
    """Verify invalid semester values like S10 or XYZ are rejected with 422."""
    reg = {
        "username": "invalid_sem_student",
        "email": "invalidsem@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res = await async_client.post("/api/v1/auth/register", json=reg)
    token = res.json()["access_token"]

    bad_update = await async_client.patch(
        "/api/v1/profile",
        json={"active_semester": "S99"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert bad_update.status_code == 422


@pytest.mark.asyncio
async def test_update_profile_username(async_client: AsyncClient):
    """Verify student can update their username."""
    reg = {
        "username": "orig_user",
        "email": "orig@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res = await async_client.post("/api/v1/auth/register", json=reg)
    token = res.json()["access_token"]

    update_res = await async_client.patch(
        "/api/v1/profile",
        json={"username": "new_distinct_user"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert update_res.status_code == 200
    assert update_res.json()["username"] == "new_distinct_user"


@pytest.mark.asyncio
async def test_update_profile_duplicate_username_conflict(async_client: AsyncClient):
    """Verify updating username to an already existing username raises 409 Conflict."""
    # Register user A
    await async_client.post(
        "/api/v1/auth/register",
        json={"username": "user_alpha", "email": "alpha@ktu.edu.in", "password": "Password123!"},
    )
    # Register user B
    b_res = await async_client.post(
        "/api/v1/auth/register",
        json={"username": "user_beta", "email": "beta@ktu.edu.in", "password": "Password123!"},
    )
    b_token = b_res.json()["access_token"]

    # User B attempts to take user_alpha's name
    conflict_res = await async_client.patch(
        "/api/v1/profile",
        json={"username": "user_alpha"},
        headers={"Authorization": f"Bearer {b_token}"},
    )
    assert conflict_res.status_code == 409
    assert "already in use" in conflict_res.json()["error"]["message"]


@pytest.mark.asyncio
async def test_profile_unauthenticated_rejected(async_client: AsyncClient):
    """Verify unauthenticated requests to /profile are rejected with 401."""
    res1 = await async_client.get("/api/v1/profile")
    assert res1.status_code == 401

    res2 = await async_client.patch("/api/v1/profile", json={"active_semester": "S5"})
    assert res2.status_code == 401


@pytest.mark.asyncio
async def test_user_data_isolation(async_client: AsyncClient):
    """Verify updates made by user B do not affect user A."""
    # User A
    a_res = await async_client.post(
        "/api/v1/auth/register",
        json={"username": "student_a", "email": "a@ktu.edu.in", "password": "Password123!"},
    )
    a_token = a_res.json()["access_token"]

    # User B
    b_res = await async_client.post(
        "/api/v1/auth/register",
        json={"username": "student_b", "email": "b@ktu.edu.in", "password": "Password123!"},
    )
    b_token = b_res.json()["access_token"]

    # User B switches to S5
    await async_client.patch(
        "/api/v1/profile",
        json={"active_semester": "S5"},
        headers={"Authorization": f"Bearer {b_token}"},
    )

    # Check User A's profile - must remain S7
    a_profile = await async_client.get(
        "/api/v1/profile",
        headers={"Authorization": f"Bearer {a_token}"},
    )
    assert a_profile.json()["active_semester"] == "S7"
    assert a_profile.json()["username"] == "student_a"
