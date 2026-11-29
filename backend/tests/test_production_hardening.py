import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import uuid
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.config import Settings, validate_production_config
from app.core.rate_limit import get_global_rate_limiter, InMemoryRateLimiter
from app.core.security import create_access_token, decode_access_token, hash_password
from app.db.models.subject import Subject
from app.db.models.user import User
from app.db.session import async_session_factory
from app.services.llm.base import LLMProviderError
from app.services.llm.service import LLMService
from app.services.processor import acquire_document_lock, release_document_lock
from app.services.storage import sanitize_filename, validate_pdf_file


# Helper to generate test users
async def create_user_fixture(role: str = "student") -> tuple[User, str]:
    uid = uuid.uuid4().hex[:8]
    async with async_session_factory() as session:
        user = User(
            id=uuid.uuid4(),
            username=f"user_{role}_{uid}",
            email=f"{role}_{uid}@ktu.edu",
            password_hash=hash_password("Password123!"),
            role=role,
            is_active=True,
        )
        session.add(user)
        if role == "student":
            from app.db.models.student_profile import StudentProfile
            profile = StudentProfile(user_id=user.id, branch="CSE", active_semester="S7")
            session.add(profile)
        await session.commit()
        await session.refresh(user)

    token = create_access_token({"sub": str(user.id), "role": user.role})
    return user, token


# Helper to create test subject
async def create_subject_fixture() -> Subject:
    async with async_session_factory() as session:
        subject = Subject(
            id=uuid.uuid4(),
            code=f"CST{uuid.uuid4().hex[:3].upper()}",
            name="Distributed Systems Hardening",
            branch="CSE",
            semester="S7",
        )
        session.add(subject)
        await session.commit()
        await session.refresh(subject)
        return subject


# ==============================================================================
# 1. PRODUCTION CONFIGURATION VALIDATION TESTS
# ==============================================================================


def test_production_config_validation_success():
    """Verify valid production settings pass all validation checks without issues."""
    settings = Settings(
        APP_ENV="production",
        JWT_SECRET_KEY="a" * 32,
        CORS_ORIGINS=["https://padam.ktu.edu"],
        DATABASE_URL="postgresql+asyncpg://postgres:pass@db.supabase.co:5432/postgres",
        QDRANT_URL="https://qdrant.cloud.io",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="valid_gemini_key",
    )
    issues = validate_production_config(settings=settings, enforce=False)
    assert len(issues) == 0


def test_production_config_validation_catches_insecure_jwt_secret():
    """Verify that insecure or default JWT keys are rejected in production."""
    settings = Settings(
        APP_ENV="production",
        JWT_SECRET_KEY="dev-secret-key-for-local-testing-only-replace-in-prod-12345",
        CORS_ORIGINS=["https://padam.ktu.edu"],
        DATABASE_URL="postgresql+asyncpg://postgres:pass@db.supabase.co:5432/postgres",
        QDRANT_URL="https://qdrant.cloud.io",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="valid_key",
    )
    with pytest.raises(RuntimeError) as exc_info:
        validate_production_config(settings=settings, enforce=True)
    assert "Insecure or default JWT_SECRET_KEY detected" in str(exc_info.value)
    # Ensure raw secret is not leaked in the error
    assert "dev-secret-key" not in str(exc_info.value)


def test_production_config_validation_catches_wildcard_cors():
    """Verify that wildcard '*' CORS is rejected in production by default."""
    settings = Settings(
        APP_ENV="production",
        JWT_SECRET_KEY="b" * 32,
        CORS_ORIGINS=["*"],
        DATABASE_URL="postgresql+asyncpg://postgres:pass@db.supabase.co:5432/postgres",
        QDRANT_URL="https://qdrant.cloud.io",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="valid_key",
        ALLOW_WILDCARD_CORS_PROD=False,
    )
    with pytest.raises(RuntimeError) as exc_info:
        validate_production_config(settings=settings, enforce=True)
    assert "Wildcard CORS origin ('*') is forbidden in production" in str(exc_info.value)


def test_production_config_validation_catches_sqlite_in_production():
    """Verify that SQLite is rejected for production deployments."""
    settings = Settings(
        APP_ENV="production",
        JWT_SECRET_KEY="c" * 32,
        CORS_ORIGINS=["https://app.ktu.edu"],
        DATABASE_URL="sqlite+aiosqlite:///./test.db",
        QDRANT_URL="https://qdrant.cloud.io",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="valid_key",
    )
    with pytest.raises(RuntimeError) as exc_info:
        validate_production_config(settings=settings, enforce=True)
    assert "SQLite is not supported for production deployments" in str(exc_info.value)


def test_production_config_validation_catches_missing_qdrant_url():
    """Verify that missing Qdrant configuration is caught in production."""
    settings = Settings(
        APP_ENV="production",
        JWT_SECRET_KEY="d" * 32,
        CORS_ORIGINS=["https://app.ktu.edu"],
        DATABASE_URL="postgresql+asyncpg://postgres:pass@db.supabase.co:5432/postgres",
        QDRANT_URL="",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="valid_key",
    )
    with pytest.raises(RuntimeError) as exc_info:
        validate_production_config(settings=settings, enforce=True)
    assert "QDRANT_URL is not configured" in str(exc_info.value)


def test_production_config_validation_catches_missing_llm_key():
    """Verify that missing primary LLM API keys trigger validation errors in production."""
    settings = Settings(
        APP_ENV="production",
        JWT_SECRET_KEY="e" * 32,
        CORS_ORIGINS=["https://app.ktu.edu"],
        DATABASE_URL="postgresql+asyncpg://postgres:pass@db.supabase.co:5432/postgres",
        QDRANT_URL="https://qdrant.cloud.io",
        LLM_PROVIDER="gemini",
        GEMINI_API_KEY="",
    )
    with pytest.raises(RuntimeError) as exc_info:
        validate_production_config(settings=settings, enforce=True)
    assert "GEMINI_API_KEY is not configured" in str(exc_info.value)


# ==============================================================================
# 2. HEALTH & READINESS ENDPOINT TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_root_and_api_health_endpoints(async_client: AsyncClient):
    """Verify both /health and /api/v1/health endpoints report healthy liveness."""
    for path in ("/health", "/api/v1/health"):
        res = await async_client.get(path)
        assert res.status_code == 200
        data = res.json()
        assert data["status"] in ("healthy", "alive")
        assert "version" in data
        assert "environment" in data
        assert "X-Request-ID" in res.headers


@pytest.mark.asyncio
async def test_root_and_api_ready_endpoints(async_client: AsyncClient):
    """Verify both /ready and /api/v1/ready verify database, qdrant, and config."""
    for path in ("/ready", "/api/v1/ready"):
        res = await async_client.get(path)
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "ready"
        assert data["checks"]["database"] == "ok"
        assert data["checks"]["qdrant"] == "ok"
        assert data["checks"]["configuration"] == "ok"


@pytest.mark.asyncio
async def test_readiness_failure_on_database_outage(async_client: AsyncClient):
    """Verify /ready returns 503 Service Unavailable when database probe fails."""
    with patch(
        "app.services.health.check_database_health",
        new=AsyncMock(return_value={"status": "unhealthy", "error": "Connection timed out"}),
    ):
        res = await async_client.get("/ready")
        assert res.status_code == 503
        data = res.json()
        assert data["status"] == "not_ready"
        assert data["checks"]["database"] == "error"


@pytest.mark.asyncio
async def test_readiness_failure_on_qdrant_outage(async_client: AsyncClient):
    """Verify /ready returns 503 Service Unavailable when Qdrant is unreachable."""
    mock_qdrant = MagicMock()
    mock_qdrant.client.get_collections.side_effect = Exception("Cluster connection timeout")
    with patch("app.services.health.get_qdrant_service", return_value=mock_qdrant):
        res = await async_client.get("/ready")
        assert res.status_code == 503
        data = res.json()
        assert data["status"] == "not_ready"
        assert data["checks"]["qdrant"] == "error"


# ==============================================================================
# 3. SECURITY HEADERS & CORS TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_security_headers_present_on_responses(async_client: AsyncClient):
    """Verify standard security headers are attached by SecurityHeadersMiddleware."""
    res = await async_client.get("/health")
    assert res.status_code == 200
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
    assert res.headers.get("X-Frame-Options") == "DENY"
    assert res.headers.get("X-XSS-Protection") == "1; mode=block"
    assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"


@pytest.mark.asyncio
async def test_no_cache_on_dynamic_api_responses(async_client: AsyncClient):
    """Verify dynamic JSON API endpoints include Cache-Control no-cache."""
    res = await async_client.get("/api/v1/health")
    assert res.status_code == 200
    cache_control = res.headers.get("Cache-Control", "")
    assert "no-store" in cache_control or "no-cache" in cache_control


# ==============================================================================
# 4. AUTH & AUTHORIZATION HARDENING TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_unauthenticated_request_rejected_with_401(async_client: AsyncClient):
    """Verify protected endpoints reject unauthenticated access with HTTP 401."""
    res = await async_client.get("/api/v1/admin/content-health")
    assert res.status_code == 401
    data = res.json()
    assert data["error"]["code"] == 401


@pytest.mark.asyncio
async def test_student_accessing_admin_rejected_with_403(async_client: AsyncClient):
    """Verify student role attempting admin access receives HTTP 403 Forbidden."""
    _, student_token = await create_user_fixture(role="student")
    res = await async_client.get(
        "/api/v1/admin/content-health",
        headers={"Authorization": f"Bearer {student_token}"},
    )
    assert res.status_code == 403
    data = res.json()
    assert data["error"]["code"] == 403


@pytest.mark.asyncio
async def test_admin_authorized_for_admin_endpoints(async_client: AsyncClient):
    """Verify admin role can access admin endpoints with HTTP 200."""
    _, admin_token = await create_user_fixture(role="admin")
    res = await async_client.get(
        "/api/v1/admin/content-health",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200


@pytest.mark.asyncio
async def test_jwt_token_expiration():
    """Verify expired tokens are rejected with 401."""
    expired_token = create_access_token(
        data={"sub": str(uuid.uuid4()), "role": "student"},
        expires_delta=timedelta(seconds=-10),
    )
    with pytest.raises(Exception) as exc_info:
        decode_access_token(expired_token)
    assert "Token has expired" in str(exc_info.value)


# ==============================================================================
# 5. RATE LIMITING & 429 TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_rate_limiter_blocks_excessive_requests():
    """Verify InMemoryRateLimiter sliding window rejects requests exceeding threshold with retry-after."""
    limiter = InMemoryRateLimiter()
    key = "test_client_key"

    # Make 5 allowed requests
    for _ in range(5):
        allowed, retry_after = await limiter.check_rate_limit(key=key, max_requests=5, window_seconds=60)
        assert allowed is True
        assert retry_after == 0

    # 6th request must be rejected
    allowed, retry_after = await limiter.check_rate_limit(key=key, max_requests=5, window_seconds=60)
    assert allowed is False
    assert retry_after > 0


@pytest.mark.asyncio
async def test_rate_limited_chat_endpoint(async_client: AsyncClient):
    """Verify chat endpoint returns HTTP 429 when rate limit is exceeded."""
    user, token = await create_user_fixture(role="student")
    limiter = get_global_rate_limiter()
    await limiter.reset()

    # Artificially trigger rate limit by exhausting the quota
    bucket_key = f"chat:token_{token[:24]}"
    for _ in range(20):
        await limiter.check_rate_limit(key=bucket_key, max_requests=20, window_seconds=60)

    # Next chat call must receive HTTP 429
    res = await async_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "What is an operating system kernel?", "stream": False},
    )
    assert res.status_code == 429
    data = res.json()
    assert data["error"]["code"] == 429
    assert "Rate limit exceeded" in data["error"]["message"]
    assert "Retry-After" in res.headers

    # Reset limiter after test
    await limiter.reset()


# ==============================================================================
# 6. PROVIDER RESILIENCE & FALLBACK TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_llm_provider_failover():
    """Verify LLMService automatically falls back when primary provider fails."""
    primary_mock = MagicMock()
    primary_mock.name = "gemini"
    primary_mock.is_available.return_value = True
    primary_mock.generate_response = AsyncMock(side_effect=Exception("Gemini quota 429 exceeded"))

    fallback_mock = MagicMock()
    fallback_mock.name = "groq"
    fallback_mock.is_available.return_value = True
    fallback_mock.generate_response = AsyncMock(return_value="Response generated via Groq fallback")

    service = LLMService(
        providers={
            "gemini": primary_mock,
            "groq": fallback_mock,
        }
    )

    text, provider_used = await service.generate(
        messages=[{"role": "user", "content": "Explain pipeline hazards."}],
        system_prompt="KTU Academic Assistant",
    )
    assert provider_used == "groq"
    assert "Groq fallback" in text


@pytest.mark.asyncio
async def test_llm_provider_safe_mock_fallback():
    """Verify that if all external providers fail, mock provider provides a safe response."""
    primary_mock = MagicMock()
    primary_mock.name = "gemini"
    primary_mock.is_available.return_value = True
    primary_mock.generate_response = AsyncMock(side_effect=Exception("503 Backend unavailable"))

    mock_mock = MagicMock()
    mock_mock.name = "mock"
    mock_mock.is_available.return_value = True
    mock_mock.generate_response = AsyncMock(return_value="Mock safe fallback response")

    service = LLMService(
        providers={
            "gemini": primary_mock,
            "mock": mock_mock,
        }
    )

    text, provider_used = await service.generate(
        messages=[{"role": "user", "content": "Explain paging"}],
        system_prompt="KTU Assistant",
    )
    assert provider_used == "mock"
    assert "Mock safe fallback" in text


# ==============================================================================
# 7. FILE SAFETY & UPLOAD VALIDATION TESTS
# ==============================================================================


def test_sanitize_filename_strips_traversal():
    """Verify directory traversal and dangerous characters are stripped from filenames."""
    assert sanitize_filename("../../etc/passwd.pdf") == "passwd.pdf"
    assert sanitize_filename("..\\..\\windows\\system32\\calc.pdf") == "calc.pdf"
    assert sanitize_filename("normal_file.pdf") == "normal_file.pdf"
    assert sanitize_filename("../bad/path/file.exe.pdf") == "file.exe.pdf"


def test_validate_pdf_file_checks_size_and_signature():
    """Verify validate_pdf_file enforces 50MB limit and %PDF- magic signature."""
    # Non-pdf extension
    with pytest.raises(Exception) as exc:
        validate_pdf_file("test.exe", "application/pdf", b"%PDF-valid", 50 * 1024 * 1024)
    assert "Only PDF documents are allowed" in str(exc.value)

    # Empty file
    with pytest.raises(Exception) as exc:
        validate_pdf_file("test.pdf", "application/pdf", b"", 50 * 1024 * 1024)
    assert "Uploaded file is empty" in str(exc.value)

    # Exceeds max size
    with pytest.raises(Exception) as exc:
        validate_pdf_file("large.pdf", "application/pdf", b"%PDF-" + b"0" * 100, max_size_bytes=50)
    assert "File exceeds maximum allowed size" in str(exc.value)

    # Corrupt PDF missing header
    with pytest.raises(Exception) as exc:
        validate_pdf_file("corrupt.pdf", "application/pdf", b"NOT_A_PDF", 50 * 1024 * 1024)
    assert "Missing '%PDF-' header signature" in str(exc.value)


# ==============================================================================
# 8. BACKGROUND PROCESSING CONCURRENCY TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_concurrent_document_processing_lock():
    """Verify acquire_document_lock prevents concurrent processing runs on the same document."""
    doc_id = uuid.uuid4()
    # First acquisition succeeds
    assert await acquire_document_lock(doc_id) is True

    # Second concurrent acquisition must fail
    assert await acquire_document_lock(doc_id) is False

    # After release, acquisition succeeds again
    await release_document_lock(doc_id)
    assert await acquire_document_lock(doc_id) is True
    await release_document_lock(doc_id)


# ==============================================================================
# 9. RAG GROUNDING & STRICT REJECTION TESTS
# ==============================================================================


@pytest.mark.asyncio
async def test_unsupported_blockchain_query_rejected(async_client: AsyncClient):
    """Verify non-curriculum queries (e.g. blockchain) are strictly rejected without hallucinations."""
    user, token = await create_user_fixture(role="student")
    res = await async_client.post(
        "/api/v1/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "How do blockchain smart contracts execute on Ethereum?", "stream": False},
    )
    assert res.status_code == 200
    data = res.json()
    assert (
        "not covered" in data["answer"].lower()
        or "does not contain" in data["answer"].lower()
        or "could not find" in data["answer"].lower()
    )


# ==============================================================================
# 10. SYSTEM INTEGRATION / BASELINE REGRESSION CHECKS
# ==============================================================================


@pytest.mark.asyncio
async def test_phase7a_content_health_accessible(async_client: AsyncClient):
    """Verify Phase 7A content health endpoint remains intact."""
    _, admin_token = await create_user_fixture(role="admin")
    res = await async_client.get(
        "/api/v1/admin/content-health",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "documents" in data
    assert "chunks" in data
    assert "subjects" in data
    assert "summary" in data


@pytest.mark.asyncio
async def test_phase7b_rag_overview_accessible(async_client: AsyncClient):
    """Verify Phase 7B RAG evaluation overview endpoint remains intact."""
    _, admin_token = await create_user_fixture(role="admin")
    res = await async_client.get(
        "/api/v1/admin/rag/overview",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "total_evaluated_queries" in data
    assert "average_total_latency_ms" in data


@pytest.mark.asyncio
async def test_daily_task_generation(async_client: AsyncClient):
    """Verify daily task generation functions properly."""
    user, token = await create_user_fixture(role="student")
    subject = await create_subject_fixture()

    res = await async_client.post(
        "/api/v1/daily-tasks/generate",
        headers={"Authorization": f"Bearer {token}"},
    )
    # 200 or 400 depending on syllabus docs in db, but endpoint handles it gracefully
    assert res.status_code in (200, 400)


@pytest.mark.asyncio
async def test_quiz_generation(async_client: AsyncClient):
    """Verify quiz generation endpoint functions properly."""
    user, token = await create_user_fixture(role="student")
    res = await async_client.post(
        "/api/v1/quizzes/generate",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "message" in data


@pytest.mark.asyncio
async def test_exam_practice_weak_topics(async_client: AsyncClient):
    """Verify exam practice weak topics endpoint functions properly."""
    user, token = await create_user_fixture(role="student")
    res = await async_client.get(
        "/api/v1/exam-practice/weak-topics",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "items" in data
    assert "total" in data


@pytest.mark.asyncio
async def test_exam_practice_subject_availability(async_client: AsyncClient):
    """Verify exam practice subject availability endpoint functions properly."""
    user, token = await create_user_fixture(role="student")
    subject = await create_subject_fixture()
    res = await async_client.get(
        f"/api/v1/exam-practice/subjects/{subject.id}/available",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "subject_id" in data
    assert "modules" in data
