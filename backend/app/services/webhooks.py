"""Verify GitHub webhook authenticity before parsing untrusted payloads."""

import hashlib
import hmac
import re

from pydantic import SecretStr

from app.core.errors import AppError


def verify_github_signature(body: bytes, signature: str | None, secret: SecretStr) -> None:
    """Validate HMAC-SHA256 over the exact request bytes using constant-time comparison."""
    if signature is None or re.fullmatch(r"sha256=[0-9a-f]{64}", signature) is None:
        raise AppError("Invalid webhook signature.", status_code=403, code="invalid_signature")
    digest = hmac.new(secret.get_secret_value().encode("utf-8"), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(f"sha256={digest}", signature):
        raise AppError("Invalid webhook signature.", status_code=403, code="invalid_signature")
