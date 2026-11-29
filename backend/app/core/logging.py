import logging
import re
import sys
import time
import uuid
from contextvars import ContextVar
from typing import Callable
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

# Context variable to track request id across async execution contexts
request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

SENSITIVE_PATTERNS = [
    re.compile(r"(password[=:]\s*['\"]?)[^&\s'\"]+", re.IGNORECASE),
    re.compile(r"(token[=:]\s*['\"]?)[^&\s'\"]+", re.IGNORECASE),
    re.compile(r"(secret[=:]\s*['\"]?)[^&\s'\"]+", re.IGNORECASE),
    re.compile(r"(api[_-]?key[=:]\s*['\"]?)[^&\s'\"]+", re.IGNORECASE),
    re.compile(r"(bearer\s+)[a-zA-Z0-9_\-\.]+", re.IGNORECASE),
    re.compile(r"(postgresql(?:\+asyncpg)?://[^:]+:)[^@]+(@)", re.IGNORECASE),
]


class SecretMaskingFilter(logging.Filter):
    """Filter that masks sensitive tokens, passwords, and secrets in log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            masked = record.msg
            for pattern in SENSITIVE_PATTERNS:
                if pattern.groups == 2:
                    masked = pattern.sub(r"\g<1>[MASKED]\g<2>", masked)
                else:
                    masked = pattern.sub(r"\1[MASKED]", masked)
            record.msg = masked
        return True


class StructuredFormatter(logging.Formatter):
    """Custom formatter that automatically attaches request ID to log records."""

    def format(self, record: logging.LogRecord) -> str:
        record.request_id = request_id_ctx.get("-")
        return super().format(record)


def setup_logging(log_level: str = "INFO") -> None:
    """Configure root logger with structured formatting and sensitive data masking."""
    level = getattr(logging, log_level.upper(), logging.INFO)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # Avoid duplicate handlers if setup is called multiple times
    if not root_logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        formatter = StructuredFormatter(
            fmt="%(asctime)s [%(levelname)s] [req:%(request_id)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        handler.setFormatter(formatter)
        handler.addFilter(SecretMaskingFilter())
        root_logger.addHandler(handler)
    else:
        for handler in root_logger.handlers:
            handler.addFilter(SecretMaskingFilter())


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Middleware to inject unique request IDs and log incoming requests and durations."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = request_id_ctx.set(req_id)
        start_time = time.perf_counter()

        logger = logging.getLogger("app.access")
        logger.info(f"Incoming {request.method} {request.url.path}")

        try:
            response = await call_next(request)
            duration_ms = (time.perf_counter() - start_time) * 1000
            response.headers["X-Request-ID"] = req_id
            logger.info(
                f"Completed {request.method} {request.url.path} with status {response.status_code} in {duration_ms:.2f}ms"
            )
            return response
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.error(
                f"Failed {request.method} {request.url.path} after {duration_ms:.2f}ms with error: {str(exc)}",
                exc_info=True,
            )
            raise
        finally:
            request_id_ctx.reset(token)
