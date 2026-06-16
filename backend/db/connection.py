"""
PostgreSQL connection pool using SQLAlchemy async engine.
Uses a read-only database user for maximum safety.
"""
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    create_async_engine,
)

from backend.utils.config import get_settings
from backend.utils.logger import get_logger

logger = get_logger(__name__)

_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    """Get (or lazily create) the shared async engine."""
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_pre_ping=True,          # detect stale connections
            pool_recycle=3600,           # recycle connections every hour
            echo=settings.app_env == "development",
        )
        logger.info("Database engine created", host=settings.db_host, db=settings.db_name)
    return _engine


@asynccontextmanager
async def get_connection() -> AsyncGenerator[AsyncConnection, None]:
    """Yield a database connection from the pool."""
    engine = get_engine()
    async with engine.connect() as conn:
        yield conn


async def check_connection() -> bool:
    """Verify database connectivity — used in health checks."""
    try:
        async with get_connection() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.error("Database connectivity check failed", error=str(exc))
        return False


async def dispose_engine() -> None:
    """Gracefully close all pooled connections (call on shutdown)."""
    global _engine
    if _engine:
        await _engine.dispose()
        _engine = None
        logger.info("Database engine disposed")
