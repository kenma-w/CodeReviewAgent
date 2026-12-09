"""Real SDK calls over a fake transport; never use a paid provider in this suite."""

import json
from typing import Any

import anthropic
import httpx2 as httpx
import pytest

from app.integrations.claude import ClaudeClient
from tests.review_fixtures import FINDING
from tests.test_github import run
from tests.test_health import _make_test_settings


def message(text: str, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "test",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 100,
            "output_tokens": 50,
            "cache_read_input_tokens": 20,
            "cache_creation_input_tokens": 10,
        },
    }


@pytest.mark.parametrize(
    "output,stop,error",
    [
        (json.dumps({"summary": "Empty input crashes", "findings": [FINDING]}), "end_turn", None),
        (json.dumps({"summary": "No issues", "findings": []}), "end_turn", None),
        ("not json", "end_turn", "claude_invalid_output"),
        ("{}", "max_tokens", "claude_incomplete_output"),
    ],
)
def test_structured_outputs_and_usage_are_validated(
    output: str,
    stop: str,
    error: str | None,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["output_config"]["format"]["type"] == "json_schema"
        assert "tools" not in payload
        assert "UNTRUSTED DATA" in payload["system"][0]["text"]
        assert "fake-provider-key" not in json.dumps(payload)
        return httpx.Response(200, json=message(output, stop))

    async def scenario() -> None:
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http,
            anthropic.AsyncAnthropic(
                api_key="fake-provider-key", http_client=http, max_retries=0
            ) as sdk,
        ):
            result = await ClaudeClient(_make_test_settings(), sdk).analyse('{"code":"data"}')
        assert result.error == error
        assert result.usage["input_tokens"] == 100
        assert result.usage["cache_read_input_tokens"] == 20
        assert (result.analysis is not None) == (error is None)

    run(scenario())


@pytest.mark.parametrize(
    "status,code",
    [
        (400, "claude_billing_required"),
        (401, "claude_authentication_failed"),
        (403, "claude_permission_denied"),
        (404, "claude_model_unavailable"),
        (429, "claude_rate_limited"),
    ],
)
def test_provider_failures_are_safe_and_actionable(status: int, code: str) -> None:
    async def scenario() -> None:
        transport = httpx.MockTransport(
            lambda request: httpx.Response(
                status,
                json={
                    "type": "error",
                    "error": {
                        "type": "api_error",
                        "message": "Your credit balance is too low"
                        if status == 400
                        else "private-provider-detail",
                    },
                },
            )
        )
        async with (
            httpx.AsyncClient(transport=transport) as http,
            anthropic.AsyncAnthropic(api_key="fake", http_client=http, max_retries=0) as sdk,
        ):
            result = await ClaudeClient(_make_test_settings(), sdk).analyse("{}")
        assert result.error == code
        assert result.analysis is None and result.usage == {}
        assert "private-provider-detail" not in str(result)

    run(scenario())


def test_disabled_provider_never_calls_transport() -> None:
    def forbidden(request: httpx.Request) -> httpx.Response:
        raise AssertionError("A disabled provider must not issue requests")

    async def scenario() -> None:
        settings = _make_test_settings()
        settings.claude_api_enabled = False
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(forbidden)) as http,
            anthropic.AsyncAnthropic(api_key="fake", http_client=http) as sdk,
        ):
            result = await ClaudeClient(settings, sdk).analyse("{}")
        assert result.error == "claude_disabled"

    run(scenario())
