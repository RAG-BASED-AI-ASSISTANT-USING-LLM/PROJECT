import pytest
from pydantic import ValidationError
from app.core.config import Settings


def test_settings_default_values():
    """Verify default configuration attributes are correctly populated."""
    settings = Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        JWT_SECRET_KEY="test-super-secret-key-32-chars-long",
    )
    assert settings.APP_NAME == "KTU AI Academic Assistant Backend"
    assert settings.PORT == 8000
    assert settings.JWT_ALGORITHM == "HS256"
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES == 60


def test_cors_origins_parsing_comma_separated():
    """Verify CORS origins string is parsed into a list."""
    settings = Settings(
        CORS_ORIGINS="http://localhost:3000, http://example.com",
        JWT_SECRET_KEY="test-super-secret-key-32-chars-long",
    )
    assert settings.CORS_ORIGINS == ["http://localhost:3000", "http://example.com"]


def test_cors_origins_parsing_json_array():
    """Verify CORS origins JSON array string is parsed properly."""
    settings = Settings(
        CORS_ORIGINS='["http://localhost:5173", "http://ktu-ai.edu"]',
        JWT_SECRET_KEY="test-super-secret-key-32-chars-long",
    )
    assert settings.CORS_ORIGINS == ["http://localhost:5173", "http://ktu-ai.edu"]


def test_empty_jwt_secret_rejected():
    """Verify that an empty or blank JWT_SECRET_KEY raises a validation error."""
    with pytest.raises(ValidationError):
        Settings(JWT_SECRET_KEY="")
