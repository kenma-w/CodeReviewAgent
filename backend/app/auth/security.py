"""Opaque session tokens and purpose-separated encryption of GitHub credentials."""

import base64
import hashlib
import secrets

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings
from app.core.errors import AppError


def random_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def cipher(settings: Settings) -> Fernet:
    material = (
        "github-token-encryption-v1\0" + settings.session_secret.get_secret_value()
    ).encode()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(material).digest()))


def encrypt(value: str, settings: Settings) -> str:
    return cipher(settings).encrypt(value.encode()).decode()


def decrypt(value: str, settings: Settings) -> str:
    try:
        return cipher(settings).decrypt(value.encode()).decode()
    except (InvalidToken, ValueError):
        raise AppError(
            "Session is invalid. Sign in again.", status_code=401, code="invalid_session"
        ) from None
