"""Health endpoints for process liveness and dependency readiness."""

from typing import cast

from fastapi import APIRouter, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.health import LivenessResponse, ReadinessResponse, evaluate_readiness

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live", response_model=LivenessResponse)
async def liveness() -> LivenessResponse:
    """Return 200 when the API process is alive."""
    return LivenessResponse()


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse}},
)
async def readiness(request: Request, response: Response) -> ReadinessResponse:
    """Return 200 when PostgreSQL and Redis are reachable, or 503 otherwise."""
    session_factory = cast(
        async_sessionmaker[AsyncSession],
        request.app.state.async_session_factory,
    )
    redis_client = cast(Redis, request.app.state.redis_client)

    report = await evaluate_readiness(session_factory, redis_client)
    if report.status != "ready":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
