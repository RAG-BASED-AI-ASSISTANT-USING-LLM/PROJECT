"""In-memory sliding-window rate limiting module for production endpoint abuse protection.

Architectural Note:
This implementation provides in-process, sliding-window rate limiting per client IP or
authenticated user ID. It requires no external dependencies (like Redis), preserving
PADAM's lean architecture. For horizontal multi-instance scaling in clustered environments,
rate limiting should be augmented at the edge/gateway layer (e.g. Cloudflare, AWS WAF, NGINX).
"""

import asyncio
from collections import defaultdict
import logging
import time
from typing import Callable, Dict, List, Optional
from fastapi import HTTPException, Request, status

from app.core.config import get_settings

logger = logging.getLogger("app.rate_limit")


class InMemoryRateLimiter:
    """Sliding-window request counter maintaining per-client request timestamps in memory."""

    def __init__(self):
        self._history: Dict[str, List[float]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def check_rate_limit(
        self,
        key: str,
        max_requests: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """Check if request within rate limit and record timestamp if allowed.

        Args:
            key: Rate limit partition key (IP address or user UUID).
            max_requests: Maximum allowed requests within the time window.
            window_seconds: Sliding window duration in seconds.

        Returns:
            tuple[bool, int]: (is_allowed, retry_after_seconds)
        """
        now = time.time()
        window_start = now - window_seconds

        async with self._lock:
            # Clean old entries outside sliding window
            timestamps = self._history[key]
            valid_timestamps = [t for t in timestamps if t > window_start]

            if len(valid_timestamps) >= max_requests:
                earliest_valid = valid_timestamps[0]
                retry_after = max(1, int(window_seconds - (now - earliest_valid)))
                self._history[key] = valid_timestamps
                return False, retry_after

            valid_timestamps.append(now)
            self._history[key] = valid_timestamps
            return True, 0

    async def reset(self) -> None:
        """Reset rate limiter state (useful for test isolation)."""
        async with self._lock:
            self._history.clear()


# Global in-memory rate limiter instance
_global_limiter = InMemoryRateLimiter()


def get_client_identifier(request: Request) -> str:
    """Derive unique client identifier from authenticated token, forwarded header, or client IP."""
    # Check for authenticated Bearer token subject if already parsed or present
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        if token:
            # Use token prefix as client partition
            return f"token_{token[:24]}"

    # Fallback to forwarded IP or direct client host
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        return f"ip_{forwarded_for.split(',')[0].strip()}"

    client_ip = request.client.host if request.client else "unknown"
    return f"ip_{client_ip}"


def rate_limit(
    max_requests: Optional[int] = None,
    window_seconds: int = 60,
    endpoint_tag: Optional[str] = None,
) -> Callable:
    """FastAPI dependency factory enforcing rate limits on endpoints.

    Args:
        max_requests: Max allowed calls per window (defaults to settings.RATE_LIMIT_REQUESTS_PER_MINUTE).
        window_seconds: Sliding window size in seconds (default: 60).
        endpoint_tag: Optional endpoint identifier for separate counter buckets.
    """

    async def dependency(request: Request) -> None:
        settings = get_settings()
        if not settings.RATE_LIMIT_ENABLED:
            return

        limit = max_requests or settings.RATE_LIMIT_REQUESTS_PER_MINUTE
        client_id = get_client_identifier(request)
        bucket_key = f"{endpoint_tag or request.url.path}:{client_id}"

        allowed, retry_after = await _global_limiter.check_rate_limit(
            key=bucket_key,
            max_requests=limit,
            window_seconds=window_seconds,
        )

        if not allowed:
            logger.warning(
                f"Rate limit exceeded for client {client_id} on {request.url.path}. "
                f"Limit: {limit}/{window_seconds}s. Retry-After: {retry_after}s"
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please wait a moment before trying again.",
                headers={"Retry-After": str(retry_after)},
            )

    return dependency


def get_global_rate_limiter() -> InMemoryRateLimiter:
    """Retrieve global InMemoryRateLimiter instance."""
    return _global_limiter
