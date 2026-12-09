"""Tests for the FastAPI skeleton, health endpoints, logging, and error handling."""

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr, field_validator

from app.core.config import Settings
from app.core.errors import AppError
from app.core.logging import JsonFormatter, request_id_ctx
from app.main import create_app


def _make_test_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        claude_api_enabled=True,  # All provider transports in tests are mocked.
        database_url="postgresql+psycopg://codereview:codereview@localhost:5432/codereview",
        celery_broker_url="redis://localhost:6379/0",
        session_secret=SecretStr("x" * 32),
        frontend_url="http://localhost:5173",
        public_api_url="http://localhost:8000",
    )


class _FakeSession:
    def __init__(self, *, should_fail: bool = False) -> None:
        self._should_fail = should_fail

    async def execute(self, _statement: Any) -> int:
        if self._should_fail:
            raise RuntimeError("db unavailable")
        return 1


class _FakeSessionFactory:
    def __init__(self, *, should_fail: bool = False) -> None:
        self._should_fail = should_fail

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[_FakeSession]:
        yield _FakeSession(should_fail=self._should_fail)


class _FakeRedis:
    def __init__(self, *, should_fail: bool = False) -> None:
        self._should_fail = should_fail

    async def ping(self) -> bool:
        if self._should_fail:
            raise RuntimeError("redis unavailable")
        return True


def test_dependency_failure_logs_do_not_include_connection_details(capsys: Any) -> None:
    from unittest.mock import AsyncMock

    app = create_app(_make_test_settings())
    with TestClient(app) as client:
        private = "postgresql://user:private-password@host/database"
        redis = _FakeRedis()
        redis.ping = AsyncMock(side_effect=RuntimeError(private))  # type: ignore[method-assign]
        app.state.async_session_factory = _FakeSessionFactory()
        app.state.redis_client = redis
        response = client.get("/health/ready")
        assert response.status_code == 503
    output = capsys.readouterr().out
    assert "Redis readiness check failed" in output
    assert "private-password" not in output


def test_health_live_and_docs_work() -> None:
    app = create_app(_make_test_settings())
    with TestClient(app) as client:
        live = client.get("/health/live", headers={"X-Request-ID": "req-123"})
        assert live.status_code == 200
        assert live.json() == {"status": "ok"}
        assert live.headers["X-Request-ID"] == "req-123"

        docs = client.get("/docs")
        assert docs.status_code == 200

        openapi = client.get("/openapi.json")
        assert openapi.status_code == 200
        assert openapi.json()["info"]["title"] == "AI Code Review Agent API"


def test_health_ready_returns_200_when_dependencies_ok() -> None:
    app = create_app(_make_test_settings())
    with TestClient(app) as client:
        app.state.async_session_factory = _FakeSessionFactory()
        app.state.redis_client = _FakeRedis()

        response = client.get("/health/ready")
        assert response.status_code == 200
        assert response.json() == {
            "status": "ready",
            "checks": {
                "postgres": {"status": "ok", "detail": None},
                "redis": {"status": "ok", "detail": None},
            },
        }


def test_health_ready_returns_503_when_dependency_fails() -> None:
    app = create_app(_make_test_settings())
    with TestClient(app) as client:
        app.state.async_session_factory = _FakeSessionFactory()
        app.state.redis_client = _FakeRedis(should_fail=True)

        response = client.get("/health/ready")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "degraded"
        assert body["checks"]["postgres"]["status"] == "ok"
        assert body["checks"]["redis"]["status"] == "error"


def test_exception_handlers_return_structured_error_payload() -> None:
    app = create_app(_make_test_settings())

    @app.get("/_test/app-error")
    async def raise_app_error() -> None:
        raise AppError("Repository not found", status_code=404, code="not_found")

    @app.get("/_test/crash")
    async def raise_unexpected() -> None:
        raise RuntimeError("sensitive internal detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        res_app = client.get("/_test/app-error", headers={"X-Request-ID": "req-404"})
        assert res_app.status_code == 404
        assert res_app.json() == {
            "error": {
                "code": "not_found",
                "message": "Repository not found",
                "request_id": "req-404",
            }
        }

        res_crash = client.get("/_test/crash", headers={"X-Request-ID": "req-500"})
        assert res_crash.status_code == 500
        assert res_crash.json() == {
            "error": {
                "code": "internal_error",
                "message": "An unexpected internal error occurred.",
                "request_id": "req-500",
            }
        }
        assert "sensitive internal detail" not in res_crash.text
        assert res_crash.headers["X-Request-ID"] == "req-500"


class _ValidatedBody(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if value != "allowed":
            raise ValueError("Name is not allowed")
        return value


def test_framework_errors_and_validation_are_consistent() -> None:
    app = create_app(_make_test_settings())

    @app.get("/_test/unauthorized")
    async def unauthorized() -> None:
        raise HTTPException(
            status_code=401, detail="Login required", headers={"WWW-Authenticate": "Bearer"}
        )

    @app.post("/_test/validate")
    async def validate(body: _ValidatedBody) -> dict[str, str]:
        return {"name": body.name}

    with TestClient(app, raise_server_exceptions=False) as client:
        missing = client.get("/does-not-exist")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "http_error"
        method = client.post("/health/live")
        assert method.status_code == 405
        assert method.headers["Allow"] == "GET"
        unauthorized_response = client.get("/_test/unauthorized")
        assert unauthorized_response.status_code == 401
        assert unauthorized_response.headers["WWW-Authenticate"] == "Bearer"
        invalid = client.post("/_test/validate", json={"name": "private-input"})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "validation_error"
        assert "private-input" not in invalid.text


def test_json_formatter_includes_request_id() -> None:
    formatter = JsonFormatter()
    token = request_id_ctx.set("req-abc")
    try:
        record = logging.LogRecord(
            name="app.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello %s",
            args=("world",),
            exc_info=None,
        )
        parsed = json.loads(formatter.format(record))
    finally:
        request_id_ctx.reset(token)

    assert parsed["level"] == "INFO"
    assert parsed["message"] == "hello world"
    assert parsed["request_id"] == "req-abc"
