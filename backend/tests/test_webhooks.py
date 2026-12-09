"""Webhook signature, raw-byte, malformed-payload, and body-limit regression tests."""

import hashlib
import hmac
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.routes import webhooks
from app.core.errors import AppError
from app.main import create_app
from app.services.webhooks import verify_github_signature
from tests.test_health import _make_test_settings

SECRET = SecretStr("test-webhook-secret")
URL = "/api/v1/webhooks/github"


def headers(body: bytes, event: str = "ping") -> dict[str, str]:
    digest = hmac.new(SECRET.get_secret_value().encode(), body, hashlib.sha256).hexdigest()
    return {
        "X-Hub-Signature-256": f"sha256={digest}",
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": str(uuid4()),
        "Content-Type": "application/json",
    }


def test_signature_matches_github_documented_vector() -> None:
    verify_github_signature(
        b"Hello, World!",
        "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17",
        SecretStr("It's a Secret to Everybody"),
    )


@pytest.mark.parametrize("signature", [None, "", "sha1=123", "sha256=" + "0" * 64, "sha256=\u00e9"])
def test_missing_or_invalid_signature_is_rejected(signature: str | None) -> None:
    with pytest.raises(AppError) as exc_info:
        verify_github_signature(b"{}", signature, SECRET)
    assert exc_info.value.status_code == 403


def test_ping_uses_original_bytes_and_supports_unicode() -> None:
    settings = _make_test_settings()
    settings.github_webhook_secret = SECRET
    body = '{ "zen": "Review caf\u00e9 code", "hook_id": 123 }\n'.encode()
    request_headers = headers(body)
    with TestClient(create_app(settings)) as client:
        response = client.post(URL, content=body, headers=request_headers)
        assert response.status_code == 200
        assert response.json() == {
            "status": "ok",
            "event": "ping",
            "delivery_id": request_headers["X-GitHub-Delivery"],
        }
        tampered = client.post(URL, content=body + b" ", headers=request_headers)
        assert tampered.status_code == 403


@pytest.mark.parametrize("body", [b"not JSON", b"[]", b"null", b'{"zen": "\xff"}'])
def test_invalid_signed_json_is_rejected(body: bytes) -> None:
    settings = _make_test_settings()
    settings.github_webhook_secret = SECRET
    with TestClient(create_app(settings)) as client:
        response = client.post(URL, content=body, headers=headers(body))
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_payload"


def test_verify_signature_before_parsing_json() -> None:
    settings = _make_test_settings()
    settings.github_webhook_secret = SECRET
    body = b"not JSON"
    request_headers = headers(body)
    request_headers["X-Hub-Signature-256"] = "sha256=" + "0" * 64
    with TestClient(create_app(settings)) as client:
        response = client.post(URL, content=body, headers=request_headers)
        assert response.status_code == 403


def test_unsupported_events_are_explicitly_ignored() -> None:
    settings = _make_test_settings()
    settings.github_webhook_secret = SECRET
    body = b'{"action":"opened"}'
    with TestClient(create_app(settings)) as client:
        response = client.post(URL, content=body, headers=headers(body, "pull_request"))
        assert response.status_code == 202
        assert response.json()["status"] == "ignored"


def test_body_limit_is_enforced_without_content_length(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(webhooks, "MAX_BODY_BYTES", 8)
    settings = _make_test_settings()
    settings.github_webhook_secret = SECRET
    body = b'{"zen":"too large"}'
    with TestClient(create_app(settings)) as client:
        response = client.post(URL, content=iter([body[:8], body[8:]]), headers=headers(body))
        assert response.status_code == 413


def test_missing_configuration_fails_closed() -> None:
    with TestClient(create_app(_make_test_settings())) as client:
        body = b"{}"
        response = client.post(URL, content=body, headers=headers(body))
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "configuration_error"
        assert SECRET.get_secret_value() not in response.text
