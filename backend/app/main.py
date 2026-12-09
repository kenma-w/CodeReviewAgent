"""FastAPI application factory, lifespan wiring, and HTTP middleware."""

import asyncio
import logging
import sys
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from app.api.router import api_router
from app.api.routes import health
from app.core.config import Settings, load_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, request_id_ctx
from app.db.session import create_async_db_engine, create_async_session_factory
from app.frontend import DashboardFiles
from app.integrations.github import GitHubClient

logger = logging.getLogger(__name__)


def ensure_compatible_event_loop_policy() -> None:
    """Psycopg 3 async requires SelectorEventLoop rather than ProactorEventLoop on Windows."""
    if sys.platform == "win32":
        policy_cls = getattr(asyncio, "WindowsSelectorEventLoopPolicy", None)
        if policy_cls is not None and not isinstance(asyncio.get_event_loop_policy(), policy_cls):
            asyncio.set_event_loop_policy(policy_cls())


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    ensure_compatible_event_loop_policy()
    resolved_settings = settings or load_settings()
    configure_logging(resolved_settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db_engine = create_async_db_engine(resolved_settings.database_url)
        redis_client = Redis.from_url(
            resolved_settings.celery_broker_url,
            decode_responses=True,
        )

        app.state.settings = resolved_settings
        app.state.db_engine = db_engine
        app.state.async_session_factory = create_async_session_factory(db_engine)
        app.state.redis_client = redis_client
        http = httpx.AsyncClient()
        app.state.github = GitHubClient(resolved_settings, http)

        logger.info("Application startup complete", extra={"app_env": resolved_settings.app_env})
        try:
            yield
        finally:
            try:
                await http.aclose()
            finally:
                try:
                    await redis_client.aclose()
                finally:
                    await db_engine.dispose()
            logger.info("Application shutdown complete")

    app = FastAPI(
        title="AI Code Review Agent API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[resolved_settings.frontend_url],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        token = request_id_ctx.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "HTTP request completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": duration_ms,
                },
            )
            request_id_ctx.reset(token)

        response.headers["X-Request-ID"] = request_id
        return response

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(api_router)
    if resolved_settings.frontend_dist_path is not None:
        app.mount("/", DashboardFiles(resolved_settings.frontend_dist_path), name="dashboard")
    return app
