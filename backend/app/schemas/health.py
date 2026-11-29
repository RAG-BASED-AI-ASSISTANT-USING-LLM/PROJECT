from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class DatabaseHealthStatus(BaseModel):
    """Database connectivity status schema."""

    status: str = Field(..., description="Status indicator: healthy or unhealthy")
    latency_ms: Optional[float] = Field(None, description="Probe response latency in milliseconds")
    error: Optional[str] = Field(None, description="Error message if probe failed")


class HealthResponse(BaseModel):
    """Comprehensive service health response schema."""

    status: str = Field(..., description="Overall service status: healthy or degraded")
    environment: str = Field(..., description="Active runtime environment")
    version: str = Field(..., description="Application version")
    timestamp: datetime = Field(..., description="Health check evaluation timestamp")
    database: DatabaseHealthStatus = Field(..., description="Underlying database subsystem status")


class LivenessResponse(BaseModel):
    """Process liveness probe response."""

    status: str = Field(default="alive", description="Process liveness status")
    environment: str = Field(..., description="Active runtime environment")
    version: str = Field(..., description="Application version")
    timestamp: datetime = Field(..., description="Evaluation timestamp")


class ReadinessChecks(BaseModel):
    """Dependency check results for readiness probe."""

    database: str = Field(..., description="Database readiness: ok or error")
    qdrant: str = Field(..., description="Qdrant readiness: ok or error")
    configuration: str = Field(..., description="Configuration validation: ok or error")


class ReadinessResponse(BaseModel):
    """Production readiness probe response."""

    status: str = Field(..., description="Readiness status: ready or not_ready")
    environment: str = Field(..., description="Active runtime environment")
    version: str = Field(..., description="Application version")
    timestamp: datetime = Field(..., description="Evaluation timestamp")
    checks: ReadinessChecks = Field(..., description="Subsystem readiness checks")
    details: Optional[dict] = Field(default=None, description="Safe diagnostics without secrets")

