import time
from typing import AsyncGenerator, Dict, Any
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from app.core.config import get_settings


def create_engine_instance() -> AsyncEngine:
    """Create async SQLAlchemy engine configured for production or development."""
    settings = get_settings()
    db_url = settings.DATABASE_URL
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    is_sqlite = db_url.startswith("sqlite")
    
    engine_kwargs: Dict[str, Any] = {
        "echo": settings.DEBUG,
    }

    if is_sqlite:
        engine_kwargs["pool_pre_ping"] = True
        if ":memory:" in settings.DATABASE_URL:
            from sqlalchemy.pool import StaticPool
            engine_kwargs.update({
                "connect_args": {"check_same_thread": False},
                "poolclass": StaticPool,
            })
    else:
        # For remote cloud databases (e.g. Supabase), pool_pre_ping=True adds a 250ms+
        # sequential round trip to EVERY query checkout. pool_recycle=300 (5 minutes)
        # safely refreshes idle connections without penalizing active requests.
        engine_kwargs.update({
            "pool_pre_ping": False,
            "pool_size": settings.DATABASE_POOL_SIZE,
            "max_overflow": settings.DATABASE_MAX_OVERFLOW,
            "pool_timeout": settings.DATABASE_POOL_TIMEOUT,
            "pool_recycle": min(settings.DATABASE_POOL_RECYCLE, 300),
        })

    return create_async_engine(db_url, **engine_kwargs)


engine: AsyncEngine = create_engine_instance()

async_session_factory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency yielding an active asynchronous database session with automatic transaction management."""
    async with async_session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def check_database_health() -> Dict[str, Any]:
    """Execute a lightweight probe ('SELECT 1') to verify database connectivity and measure latency."""
    start_time = time.perf_counter()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return {
            "status": "healthy",
            "latency_ms": latency_ms,
            "error": None,
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        return {
            "status": "unhealthy",
            "latency_ms": latency_ms,
            "error": str(exc),
        }


async def close_database_connection() -> None:
    """Safely dispose of connection pools on application shutdown."""
    await engine.dispose()
