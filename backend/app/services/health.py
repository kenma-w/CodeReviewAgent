"""Health and dependency readiness checks."""

import asyncio
import logging
from typing import Literal

from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)


class DependencyStatus(BaseModel):
    """Health check status for an external backing service."""

    status: Literal["ok", "error"]
    detail: str | None = None


class LivenessResponse(BaseModel):
    """Process liveness payload."""

    status: Literal["ok"] = "ok"


class ReadinessResponse(BaseModel):
    """Dependency readiness payload."""

    status: Literal["ready", "degraded"]
    checks: dict[str, DependencyStatus]


async def check_postgres(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    timeout_seconds: float = 2.0,
) -> DependencyStatus:
    """Verify PostgreSQL accepts queries within the given timeout."""
    try:
        async with asyncio.timeout(timeout_seconds):
            async with session_factory() as session:
                await session.execute(text("SELECT 1"))
        return DependencyStatus(status="ok")
    except Exception as exc:
        logger.warning(
            "PostgreSQL readiness check failed", extra={"error_type": type(exc).__name__}
        )
        return DependencyStatus(status="error", detail="PostgreSQL connection failed.")


async def check_redis(
    redis_client: Redis,
    *,
    timeout_seconds: float = 2.0,
) -> DependencyStatus:
    """Verify Redis responds to PING within the given timeout."""
    try:
        async with asyncio.timeout(timeout_seconds):
            pong = await redis_client.ping()
        if not pong:
            return DependencyStatus(status="error", detail="Redis PING returned false.")
        return DependencyStatus(status="ok")
    except Exception as exc:
        logger.warning("Redis readiness check failed", extra={"error_type": type(exc).__name__})
        return DependencyStatus(status="error", detail="Redis connection failed.")


async def evaluate_readiness(
    session_factory: async_sessionmaker[AsyncSession],
    redis_client: Redis,
) -> ReadinessResponse:
    """Run PostgreSQL and Redis readiness checks concurrently."""
    pg_status, redis_status = await asyncio.gather(
        check_postgres(session_factory),
        check_redis(redis_client),
    )
    is_ready = pg_status.status == "ok" and redis_status.status == "ok"
    return ReadinessResponse(
        status="ready" if is_ready else "degraded",
        checks={
            "postgres": pg_status,
            "redis": redis_status,
        },
    )
