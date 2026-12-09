"""GitHub token separation, bounded retries, pagination and response validation."""

import asyncio
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr

from app.core.errors import AppError
from app.integrations.github import GitHubClient
from tests.test_health import _make_test_settings


def run[T](awaitable: Coroutine[Any, Any, T]) -> T:
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(awaitable)


def test_pagination_follows_all_pages_and_keeps_token() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json={"repositories": [{"id": 2}]})
        return httpx.Response(
            200,
            json={"repositories": [{"id": 1}]},
            headers={"Link": '<https://api.github.com/items?page=2>; rel="next"'},
        )

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            items = await GitHubClient(_make_test_settings(), http).paginate(
                "/items", "user-token", key="repositories"
            )
        assert items == [{"id": 1}, {"id": 2}]
        assert all(v.headers["Authorization"] == "Bearer user-token" for v in calls)

    run(scenario())


def test_pagination_never_forwards_a_token_to_another_host() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=[], headers={"Link": '<https://evil.test/>; rel="next"'})

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(AppError) as error:
                await GitHubClient(_make_test_settings(), http).paginate("/items", "secret")
            assert error.value.code == "github_invalid_response"
        assert calls == 1

    run(scenario())


def test_long_rate_limit_is_returned_promptly() -> None:
    async def scenario() -> None:
        transport = httpx.MockTransport(
            lambda request: httpx.Response(
                403, headers={"X-RateLimit-Remaining": "0", "Retry-After": "300"}
            )
        )
        async with httpx.AsyncClient(transport=transport) as http:
            with pytest.raises(AppError) as error:
                await GitHubClient(_make_test_settings(), http).object("/user", "token")
            assert error.value.code == "github_rate_limited"

    run(scenario())


def test_response_size_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.integrations.github.MAX_RESPONSE_BYTES", 8)

    async def scenario() -> None:
        transport = httpx.MockTransport(lambda request: httpx.Response(200, content=b"x" * 9))
        async with httpx.AsyncClient(transport=transport) as http:
            with pytest.raises(AppError) as error:
                await GitHubClient(_make_test_settings(), http).object("/user", "token")
            assert error.value.code == "github_response_limit"

    run(scenario())


def test_transient_failure_retries_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def no_sleep(seconds: float) -> None:
        assert seconds <= 2

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    monkeypatch.setattr("app.integrations.github.asyncio.sleep", no_sleep)

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(AppError):
                await GitHubClient(_make_test_settings(), http).object("/user", "token")
        assert calls == 3

    run(scenario())


@pytest.mark.parametrize("key_source", ["file", "environment"])
def test_installation_jwt_is_signed_and_tokens_are_cached(tmp_path: Path, key_source: str) -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key_path = tmp_path / "app.pem"
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    settings = _make_test_settings()
    settings.github_app_id, settings.github_private_key_path = "123", key_path
    if key_source == "environment":
        settings.github_private_key = SecretStr(key_path.read_text())
        settings.github_private_key_path = None
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        token = request.headers["Authorization"].removeprefix("Bearer ")
        claims = jwt.decode(token, key.public_key(), algorithms=["RS256"])
        assert claims["iss"] == "123" and claims["exp"] - claims["iat"] <= 600
        return httpx.Response(
            201,
            json={
                "token": "installation-token",
                "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            },
        )

    async def scenario() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = GitHubClient(settings, http)
            assert await client.installation_token(2) == "installation-token"
            assert await client.installation_token(2) == "installation-token"
        assert calls == 1

    run(scenario())
