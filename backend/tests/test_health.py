import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_root_endpoint(async_client: AsyncClient):
    """Verify that root endpoint returns application running status."""
    response = await async_client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "running"
    assert "version" in data
    assert "environment" in data


@pytest.mark.asyncio
async def test_health_check_endpoint(async_client: AsyncClient):
    """Verify that GET /api/v1/health returns healthy status and DB probe results."""
    response = await async_client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ("healthy", "degraded")
    assert "version" in data
    assert "environment" in data
    assert "timestamp" in data
    assert "database" in data
    assert data["database"]["status"] in ("healthy", "unhealthy")
    assert "latency_ms" in data["database"]
    assert "X-Request-ID" in response.headers


@pytest.mark.asyncio
async def test_not_found_structured_error(async_client: AsyncClient):
    """Verify 404 returns uniform structured JSON error response with request id."""
    response = await async_client.get("/api/v1/non-existent-endpoint")
    assert response.status_code == 404
    data = response.json()
    assert "error" in data
    assert data["error"]["code"] == 404
    assert "request_id" in data["error"]
    assert "X-Request-ID" in response.headers
