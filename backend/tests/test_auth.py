import pytest
from httpx import AsyncClient
from app.core.security import create_access_token


@pytest.mark.asyncio
async def test_registration_success(async_client: AsyncClient):
    """Verify successful student registration seeds default CSE/S7 profile and returns token."""
    payload = {
        "username": "ashwath_ktu",
        "email": "ashwath@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    response = await async_client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    data = response.json()

    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert "user" in data
    user = data["user"]
    assert user["username"] == "ashwath_ktu"
    assert user["email"] == "ashwath@ktu.edu.in"
    assert user["role"] == "student"
    assert user["branch"] == "CSE"
    assert user["active_semester"] == "S7"
    assert user["is_active"] is True

    # Security check: verify no password hashes leak in response
    assert "password" not in user
    assert "password_hash" not in user
    assert "password" not in data
    assert "password_hash" not in data


@pytest.mark.asyncio
async def test_registration_duplicate_username(async_client: AsyncClient):
    """Verify that registering an existing username raises 409 Conflict."""
    payload1 = {
        "username": "same_user",
        "email": "user1@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res1 = await async_client.post("/api/v1/auth/register", json=payload1)
    assert res1.status_code == 201

    payload2 = {
        "username": "same_user",
        "email": "user2@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res2 = await async_client.post("/api/v1/auth/register", json=payload2)
    assert res2.status_code == 409
    data = res2.json()
    assert "username" in data["error"]["message"].lower()


@pytest.mark.asyncio
async def test_registration_duplicate_email(async_client: AsyncClient):
    """Verify that registering an existing email raises 409 Conflict."""
    payload1 = {
        "username": "user_one",
        "email": "duplicate@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res1 = await async_client.post("/api/v1/auth/register", json=payload1)
    assert res1.status_code == 201

    payload2 = {
        "username": "user_two",
        "email": "duplicate@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res2 = await async_client.post("/api/v1/auth/register", json=payload2)
    assert res2.status_code == 409
    data = res2.json()
    assert "email" in data["error"]["message"].lower()


@pytest.mark.asyncio
async def test_registration_short_password(async_client: AsyncClient):
    """Verify password shorter than 8 characters is rejected with 422."""
    payload = {
        "username": "short_pwd_user",
        "email": "short@ktu.edu.in",
        "password": "123",
    }
    response = await async_client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_registration_invalid_email(async_client: AsyncClient):
    """Verify malformed email is rejected with 422."""
    payload = {
        "username": "invalid_email_user",
        "email": "not-an-email",
        "password": "SecurePassword123!",
    }
    response = await async_client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_login_success_with_username(async_client: AsyncClient):
    """Verify login using username and password returns access token."""
    reg = {
        "username": "login_user",
        "email": "login@ktu.edu.in",
        "password": "CorrectPassword123!",
    }
    await async_client.post("/api/v1/auth/register", json=reg)

    login_res = await async_client.post(
        "/api/v1/auth/login",
        json={"username_or_email": "login_user", "password": "CorrectPassword123!"},
    )
    assert login_res.status_code == 200
    data = login_res.json()
    assert "access_token" in data
    assert data["user"]["username"] == "login_user"
    assert "password_hash" not in data["user"]


@pytest.mark.asyncio
async def test_login_success_with_email(async_client: AsyncClient):
    """Verify login using email and password returns access token."""
    reg = {
        "username": "login_email_user",
        "email": "student@ktu.edu.in",
        "password": "CorrectPassword123!",
    }
    await async_client.post("/api/v1/auth/register", json=reg)

    login_res = await async_client.post(
        "/api/v1/auth/login",
        json={"username_or_email": "student@ktu.edu.in", "password": "CorrectPassword123!"},
    )
    assert login_res.status_code == 200
    data = login_res.json()
    assert "access_token" in data
    assert data["user"]["username"] == "login_email_user"


@pytest.mark.asyncio
async def test_login_invalid_password(async_client: AsyncClient):
    """Verify incorrect password returns generic 401 error."""
    reg = {
        "username": "wrong_pwd_user",
        "email": "wrongpwd@ktu.edu.in",
        "password": "CorrectPassword123!",
    }
    await async_client.post("/api/v1/auth/register", json=reg)

    login_res = await async_client.post(
        "/api/v1/auth/login",
        json={"username_or_email": "wrong_pwd_user", "password": "WrongPassword!"},
    )
    assert login_res.status_code == 401
    assert "invalid username/email or password" in login_res.json()["error"]["message"].lower()


@pytest.mark.asyncio
async def test_login_nonexistent_user(async_client: AsyncClient):
    """Verify non-existent user returns generic 401 error without revealing existence."""
    login_res = await async_client.post(
        "/api/v1/auth/login",
        json={"username_or_email": "ghost_student", "password": "SomePassword123!"},
    )
    assert login_res.status_code == 401
    assert "invalid username/email or password" in login_res.json()["error"]["message"].lower()


@pytest.mark.asyncio
async def test_get_me_authenticated(async_client: AsyncClient):
    """Verify /auth/me returns current user profile with valid Bearer token."""
    reg = {
        "username": "me_student",
        "email": "me@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res = await async_client.post("/api/v1/auth/register", json=reg)
    token = res.json()["access_token"]

    me_res = await async_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_res.status_code == 200
    data = me_res.json()
    assert data["username"] == "me_student"
    assert data["email"] == "me@ktu.edu.in"
    assert data["branch"] == "CSE"
    assert data["active_semester"] == "S7"
    assert "password_hash" not in data


@pytest.mark.asyncio
async def test_get_me_missing_or_invalid_token(async_client: AsyncClient):
    """Verify /auth/me rejects missing or corrupted Bearer token with 401."""
    # Missing token
    res1 = await async_client.get("/api/v1/auth/me")
    assert res1.status_code == 401

    # Invalid token
    res2 = await async_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer bad.token.value"},
    )
    assert res2.status_code == 401


@pytest.mark.asyncio
async def test_admin_authorization_enforcement(async_client: AsyncClient):
    """Verify students are blocked from admin-only routes with 403 Forbidden."""
    reg = {
        "username": "student_normal",
        "email": "student_normal@ktu.edu.in",
        "password": "SecurePassword123!",
    }
    res = await async_client.post("/api/v1/auth/register", json=reg)
    student_token = res.json()["access_token"]
    user_id = res.json()["user"]["id"]

    # Student accessing admin route -> 403 Forbidden
    admin_probe = await async_client.get(
        "/api/v1/auth/admin-test",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert admin_probe.status_code == 403

    # Promote user to 'admin' in database to test authorized access
    import uuid
    from sqlalchemy import update
    from app.db.session import async_session_factory
    from app.db.models.user import User

    async with async_session_factory() as session:
        await session.execute(
            update(User).where(User.id == uuid.UUID(user_id)).values(role="admin")
        )
        await session.commit()

    admin_token = create_access_token({"sub": user_id, "role": "admin"})
    admin_success = await async_client.get(
        "/api/v1/auth/admin-test",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_success.status_code == 200
    assert "Welcome Admin" in admin_success.json()["message"]
