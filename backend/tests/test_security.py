from datetime import timedelta
import pytest
from fastapi import HTTPException
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_hashing_and_verification():
    """Verify password hashing produces bcrypt format and verifies correctly."""
    plain = "SuperSecretKtupassword123!"
    hashed = hash_password(plain)

    assert hashed.startswith("$2b$") or hashed.startswith("$2a$")
    assert hashed != plain
    assert verify_password(plain, hashed) is True
    assert verify_password("WrongPassword!", hashed) is False
    assert verify_password("", hashed) is False


def test_empty_password_hashing_rejected():
    """Verify that empty password cannot be hashed."""
    with pytest.raises(ValueError):
        hash_password("")


def test_jwt_create_and_decode():
    """Verify JWT access token generation and successful decoding."""
    data = {"sub": "student_ktu_12345", "role": "student"}
    token = create_access_token(data=data, expires_delta=timedelta(minutes=15))

    decoded = decode_access_token(token)
    assert decoded["sub"] == "student_ktu_12345"
    assert decoded["role"] == "student"
    assert "exp" in decoded
    assert "iat" in decoded


def test_jwt_expired_token():
    """Verify that an expired JWT token raises 401 HTTPException."""
    data = {"sub": "student_ktu_expired"}
    token = create_access_token(data=data, expires_delta=timedelta(seconds=-10))

    with pytest.raises(HTTPException) as exc_info:
        decode_access_token(token)
    assert exc_info.value.status_code == 401
    assert "expired" in exc_info.value.detail.lower()


def test_jwt_invalid_token():
    """Verify that a malformed JWT token raises 401 HTTPException."""
    with pytest.raises(HTTPException) as exc_info:
        decode_access_token("not-a-valid-token-string")
    assert exc_info.value.status_code == 401
