from fastapi import APIRouter, Response, status
from app.schemas.health import HealthResponse, ReadinessResponse
from app.services.health import evaluate_system_health, evaluate_system_readiness

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Service Health Check",
    description="Returns service availability, active environment, version, and database connection status.",
)
async def get_health() -> HealthResponse:
    """Check application and database health status."""
    return await evaluate_system_health()


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Service Readiness Check",
    description="Returns readiness status verifying database, vector store, and configuration.",
)
async def get_ready(response: Response) -> ReadinessResponse:
    """Check if all critical dependencies are ready for serving traffic."""
    is_ready, result = await evaluate_system_readiness()
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result
