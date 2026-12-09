"""Tests for configuration loading and secret validation."""

from pathlib import Path

import pytest

from app.core.config import ConfigurationError, load_settings

VALID_SECRET = "a" * 32


def _set_core_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://codereview:codereview@localhost:5432/codereview",
    )
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("SESSION_SECRET", VALID_SECRET)


def test_load_settings_succeeds_with_core_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_core_env(monkeypatch)

    settings = load_settings(env_file=None)

    assert settings.app_env == "local"
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.celery_broker_url == "redis://localhost:6379/0"
    assert settings.frontend_url == "http://localhost:5173"
    assert settings.anthropic_api_key is None


def test_missing_required_settings_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in ("DATABASE_URL", "CELERY_BROKER_URL", "SESSION_SECRET"):
        monkeypatch.delenv(key, raising=False)

    with pytest.raises(ConfigurationError) as exc_info:
        load_settings(env_file=None)

    message = str(exc_info.value)
    assert "DATABASE_URL" in message
    assert "CELERY_BROKER_URL" in message
    assert "SESSION_SECRET" in message


def test_short_session_secret_is_rejected_without_leaking_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_core_env(monkeypatch)
    monkeypatch.setenv("SESSION_SECRET", "too-short-secret-value")

    with pytest.raises(ConfigurationError) as exc_info:
        load_settings(env_file=None)

    message = str(exc_info.value)
    assert "SESSION_SECRET" in message
    assert "too-short-secret-value" not in message


def test_invalid_database_scheme_raises_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_core_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///local.db")

    with pytest.raises(ConfigurationError) as exc_info:
        load_settings(env_file=None)

    assert "DATABASE_URL" in str(exc_info.value)


def test_postgres_url_uses_the_installed_psycopg3_driver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_core_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:p%40ss@localhost:5432/reviews")
    settings = load_settings(env_file=None)
    assert settings.database_url == "postgresql+psycopg://user:p%40ss@localhost:5432/reviews"


@pytest.mark.parametrize(
    "url",
    ["postgresql://", "postgresql://localhost", "postgresql://user:secret@localhost:bad/reviews"],
)
def test_invalid_database_address_fails_at_configuration(
    monkeypatch: pytest.MonkeyPatch,
    url: str,
) -> None:
    _set_core_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", url)
    with pytest.raises(ConfigurationError) as exc_info:
        load_settings(env_file=None)
    assert "DATABASE_URL" in str(exc_info.value)
    assert "secret@" not in str(exc_info.value)


def test_require_claude_and_github_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _set_core_env(monkeypatch)
    settings = load_settings(env_file=None)

    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        settings.require_claude_settings()

    with pytest.raises(ConfigurationError, match="GITHUB_APP_ID"):
        settings.require_github_settings()

    pem_file = tmp_path / "app.pem"
    pem_file.write_text("dummy-key", encoding="utf-8")

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("GITHUB_APP_ID", "12345")
    monkeypatch.setenv("GITHUB_CLIENT_ID", "Iv1.test")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GITHUB_PRIVATE_KEY_PATH", str(pem_file))
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "whsec")

    configured = load_settings(env_file=None)
    configured.require_claude_settings()
    configured.require_github_settings()


def test_production_env_requires_all_secrets_on_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_core_env(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FRONTEND_URL", "https://review.example.com")
    monkeypatch.setenv("PUBLIC_API_URL", "https://review.example.com")
    monkeypatch.setenv("CLAUDE_API_ENABLED", "true")

    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        load_settings(env_file=None)


def test_production_refuses_plain_http_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_core_env(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ConfigurationError, match="HTTPS"):
        load_settings(env_file=None)


def test_production_can_start_without_claude_while_analysis_is_paused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _set_core_env(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FRONTEND_URL", "https://review.example.com")
    monkeypatch.setenv("PUBLIC_API_URL", "https://review.example.com")
    monkeypatch.setenv("CLAUDE_API_ENABLED", "false")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    key = tmp_path / "app.pem"
    key.write_text("test-key", encoding="utf-8")
    for name, value in {
        "GITHUB_APP_ID": "123",
        "GITHUB_CLIENT_ID": "Iv1.test",
        "GITHUB_CLIENT_SECRET": "test-secret",
        "GITHUB_WEBHOOK_SECRET": "test-webhook",
        "GITHUB_PRIVATE_KEY_PATH": str(key),
    }.items():
        monkeypatch.setenv(name, value)
    settings = load_settings(env_file=None)
    assert settings.anthropic_api_key is None and not settings.claude_api_enabled


def test_production_accepts_a_secret_key_variable_without_a_mounted_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_core_env(monkeypatch)
    for name, value in {
        "APP_ENV": "production",
        "FRONTEND_URL": "https://review.vercel.app",
        "PUBLIC_API_URL": "https://review.vercel.app",
        "CLAUDE_API_ENABLED": "true",
        "ANTHROPIC_API_KEY": "fake-provider-key",
        "GITHUB_APP_ID": "123",
        "GITHUB_CLIENT_ID": "Iv1.test",
        "GITHUB_CLIENT_SECRET": "fake-secret",
        "GITHUB_WEBHOOK_SECRET": "fake-webhook",
        "GITHUB_PRIVATE_KEY": "fake-private-key",
        "GITHUB_PRIVATE_KEY_PATH": "not-a-mounted-file.pem",
    }.items():
        monkeypatch.setenv(name, value)
    settings = load_settings(env_file=None)
    settings.require_github_settings()
    assert settings.claude_api_enabled
    assert "fake-private-key" not in repr(settings)
