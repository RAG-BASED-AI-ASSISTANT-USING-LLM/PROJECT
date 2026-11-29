import logging
from datetime import datetime, timezone
from typing import Tuple
from app.core.config import get_settings, validate_production_config
from app.db.session import check_database_health
from app.schemas.health import (
    DatabaseHealthStatus,
    HealthResponse,
    LivenessResponse,
    ReadinessChecks,
    ReadinessResponse,
)
from app.services.qdrant import get_qdrant_service

logger = logging.getLogger("app.health")


async def evaluate_system_health() -> HealthResponse:
    """Evaluate health status of application server and backing database."""
    settings = get_settings()
    db_result = await check_database_health()

    db_status = DatabaseHealthStatus(
        status=db_result["status"],
        latency_ms=db_result.get("latency_ms"),
        error=db_result.get("error"),
    )

    overall_status = "healthy" if db_status.status == "healthy" else "degraded"

    return HealthResponse(
        status=overall_status,
        environment=settings.APP_ENV,
        version=settings.APP_VERSION,
        timestamp=datetime.now(timezone.utc),
        database=db_status,
    )


def evaluate_system_liveness() -> LivenessResponse:
    """Check process liveness."""
    settings = get_settings()
    return LivenessResponse(
        status="alive",
        environment=settings.APP_ENV,
        version=settings.APP_VERSION,
        timestamp=datetime.now(timezone.utc),
    )


async def evaluate_system_readiness() -> Tuple[bool, ReadinessResponse]:
    """Verify critical external dependencies required to serve requests.

    Checks:
    - Database connectivity
    - Qdrant vector database connectivity
    - Application configuration validity
    """
    settings = get_settings()
    details = {}

    # 1. Database check
    db_ok = True
    try:
        db_res = await check_database_health()
        if db_res["status"] != "healthy":
            db_ok = False
            details["database_error"] = db_res.get("error") or "Unhealthy database probe"
    except Exception:
        db_ok = False
        details["database_error"] = "Database connection probe failed"

    # 2. Qdrant check (lightweight, no expensive RAG queries)
    qdrant_ok = True
    try:
        qdrant = get_qdrant_service()
        if hasattr(qdrant.client, "get_collections"):
            qdrant.client.get_collections()
        else:
            qdrant.client.collection_exists(qdrant.collection_name)
    except Exception:
        qdrant_ok = False
        details["qdrant_error"] = "Vector database cluster connectivity failed"

    # 3. Configuration check
    config_ok = True
    try:
        issues = validate_production_config(settings, enforce=False)
        if issues and settings.APP_ENV == "production":
            config_ok = False
            details["configuration_issues"] = issues
    except Exception:
        config_ok = False
        details["configuration_issues"] = ["Configuration validation failed"]

    is_ready = db_ok and qdrant_ok and config_ok
    status_str = "ready" if is_ready else "not_ready"

    response = ReadinessResponse(
        status=status_str,
        environment=settings.APP_ENV,
        version=settings.APP_VERSION,
        timestamp=datetime.now(timezone.utc),
        checks=ReadinessChecks(
            database="ok" if db_ok else "error",
            qdrant="ok" if qdrant_ok else "error",
            configuration="ok" if config_ok else "error",
        ),
        details=details if not is_ready else None,
    )
    return is_ready, response
