"""Application configuration loading and fail-fast secret validation."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"


class ConfigurationError(RuntimeError):
    """Raised when required environment settings are missing or invalid."""


def _format_validation_error(exc: ValidationError) -> str:
    """Turn a Pydantic ValidationError into a concise, secret-safe startup message."""
    lines = ["Invalid or missing application configuration:"]
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        env_name = loc.upper() if loc else "ENVIRONMENT"
        msg = err.get("msg", "Invalid value")
        lines.append(f"  - {env_name}: {msg}")
    lines.append("Check your .env file against .env.example.")
    return "\n".join(lines)


def _is_blank_secret(value: SecretStr | None) -> bool:
    return value is None or not value.get_secret_value().strip()


class Settings(BaseSettings):
    """Validated runtime settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=DEFAULT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Environment & logging
    app_env: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Core infrastructure (always required)
    database_url: str = Field(..., min_length=1)
    celery_broker_url: str = Field(..., min_length=1)
    session_secret: SecretStr = Field(..., min_length=32)

    # Public URLs
    frontend_url: str = "http://localhost:5173"
    public_api_url: str = "http://localhost:8000"
    frontend_dist_path: Path | None = None

    # Anthropic / Claude
    anthropic_api_key: SecretStr | None = None
    claude_model: str = "claude-sonnet-5-5"
    claude_api_enabled: bool = False
    github_app_slug: str = "sameer-code-review-agent"
    review_timeout_seconds: int = Field(default=180, ge=30, le=600)
    review_concurrency: int = Field(default=2, ge=1, le=8)
    review_max_input_tokens: int = Field(default=30000, ge=1000, le=100000)
    review_max_total_output_tokens: int = Field(default=16000, ge=256, le=64000)

    # Review guardrails
    review_max_files: int = Field(default=25, ge=1, le=100)
    review_max_changed_lines: int = Field(default=1500, ge=50, le=20000)
    review_max_context_bytes: int = Field(default=60000, ge=1000, le=200000)
    review_max_output_tokens: int = Field(default=4096, ge=256, le=8192)
    session_hours: int = Field(default=8, ge=1, le=24)

    # GitHub App & OAuth
    github_app_id: str | None = None
    github_client_id: str | None = None
    github_client_secret: SecretStr | None = None
    github_private_key: SecretStr | None = None
    github_private_key_path: Path | None = None
    github_webhook_secret: SecretStr | None = None

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith(("postgresql://", "postgresql+psycopg://")):
            raise ValueError("must start with 'postgresql+psycopg://' or 'postgresql://'")
        try:
            url = make_url(cleaned)
            if (
                not url.host
                or not url.database
                or (url.port is not None and not 1 <= url.port <= 65535)
            ):
                raise ValueError
        except (ArgumentError, ValueError):
            raise ValueError("must contain a valid host, port, and database name") from None
        return url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)

    @field_validator("celery_broker_url")
    @classmethod
    def _validate_broker_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.startswith(("redis://", "rediss://")):
            raise ValueError("must start with 'redis://' or 'rediss://'")
        return cleaned

    @field_validator("frontend_url", "public_api_url")
    @classmethod
    def _normalize_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("must start with 'http://' or 'https://'")
        parsed = urlsplit(cleaned)
        if (
            not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("must be an HTTP origin without credentials, query, or fragment")
        if parsed.path:
            raise ValueError("must be an HTTP origin without a path")
        return cleaned

    @field_validator(
        "anthropic_api_key",
        "github_client_secret",
        "github_private_key",
        "github_webhook_secret",
        mode="before",
    )
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("github_app_id", "github_client_id", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    @field_validator("github_private_key_path", mode="before")
    @classmethod
    def _empty_path_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> "Settings":
        if self.app_env == "production":
            if not all(
                url.startswith("https://") for url in (self.frontend_url, self.public_api_url)
            ):
                raise ValueError("FRONTEND_URL and PUBLIC_API_URL must use HTTPS in production")
            if self.session_secret.get_secret_value().lower().startswith(("replace-", "change-me")):
                raise ValueError("SESSION_SECRET must be generated before production startup")
            if self.claude_api_enabled:
                self.require_claude_settings()
            self.require_github_settings()
        return self

    def require_claude_settings(self) -> None:
        """Ensure Anthropic API credentials are configured before running AI reviews."""
        if _is_blank_secret(self.anthropic_api_key):
            raise ConfigurationError(
                "Missing required Claude configuration:\n"
                "  - ANTHROPIC_API_KEY: must be set to call Claude"
            )

    def require_webhook_settings(self) -> None:
        """Allow signature verification before the rest of the GitHub App is configured."""
        if _is_blank_secret(self.github_webhook_secret):
            raise ConfigurationError(
                "Missing required webhook configuration:\n"
                "  - GITHUB_WEBHOOK_SECRET: must be set to verify GitHub deliveries"
            )

    def require_github_settings(self) -> None:
        """Ensure GitHub App and OAuth credentials are configured before GitHub calls."""
        missing: list[str] = []
        if not self.github_app_id:
            missing.append("GITHUB_APP_ID")
        if not self.github_client_id:
            missing.append("GITHUB_CLIENT_ID")
        if _is_blank_secret(self.github_client_secret):
            missing.append("GITHUB_CLIENT_SECRET")
        if _is_blank_secret(self.github_private_key):
            if self.github_private_key_path is None:
                missing.append("GITHUB_PRIVATE_KEY or GITHUB_PRIVATE_KEY_PATH")
            elif not self.github_private_key_path.is_file():
                missing.append(
                    f"GITHUB_PRIVATE_KEY_PATH (file not found: {self.github_private_key_path})"
                )
        if _is_blank_secret(self.github_webhook_secret):
            missing.append("GITHUB_WEBHOOK_SECRET")

        if missing:
            details = "\n".join(f"  - {item}" for item in missing)
            raise ConfigurationError(f"Missing or invalid GitHub configuration:\n{details}")


def load_settings(env_file: Path | None = DEFAULT_ENV_FILE) -> Settings:
    """Load and validate application settings, wrapping errors into ConfigurationError."""
    try:
        return Settings(_env_file=env_file)
    except ValidationError as exc:
        raise ConfigurationError(_format_validation_error(exc)) from exc


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings for the running process."""
    return load_settings()
