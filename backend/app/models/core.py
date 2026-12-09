"""Initial persistent identities, repositories, PRs, and commit-specific review runs."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdentityMixin, TimestampMixin


class ReviewStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"
    SUPERSEDED = "superseded"


class User(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("github_user_id > 0", name="positive_github_id"),)

    github_user_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    username: Mapped[str] = mapped_column(String(255))


class Installation(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "installations"
    __table_args__ = (
        CheckConstraint("github_installation_id > 0", name="positive_github_id"),
        CheckConstraint("owner_github_id > 0", name="positive_owner_id"),
    )

    github_installation_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    owner_github_id: Mapped[int] = mapped_column(BigInteger)
    owner_login: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class Repository(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "repositories"
    __table_args__ = (CheckConstraint("github_repository_id > 0", name="positive_github_id"),)

    github_repository_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    installation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("installations.id", ondelete="CASCADE"), index=True
    )
    owner: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255))
    private: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class PullRequest(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "pull_requests"
    __table_args__ = (
        UniqueConstraint("repository_id", "number", name="uq_pull_requests_repository_number"),
        CheckConstraint("number > 0", name="positive_number"),
        CheckConstraint("state IN ('open', 'closed')", name="valid_state"),
    )

    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16), server_default="open")
    draft: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    head_sha: Mapped[str] = mapped_column(String(64))
    base_sha: Mapped[str] = mapped_column(String(64))


class ReviewRun(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "review_runs"
    __table_args__ = (
        UniqueConstraint(
            "pull_request_id",
            "head_sha",
            "config_version",
            "attempt",
            name="uq_review_runs_commit_config_attempt",
        ),
        CheckConstraint("attempt > 0", name="positive_attempt"),
    )

    pull_request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pull_requests.id", ondelete="CASCADE"), index=True
    )
    head_sha: Mapped[str] = mapped_column(String(64))
    base_sha: Mapped[str] = mapped_column(String(64))
    config_version: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(255))
    attempt: Mapped[int] = mapped_column(Integer, server_default="1")
    status: Mapped[ReviewStatus] = mapped_column(
        Enum(
            ReviewStatus,
            values_callable=lambda members: [member.value for member in members],
            native_enum=False,
            create_constraint=True,
            name="review_status",
            length=16,
        ),
        server_default="queued",
        index=True,
    )
    stage: Mapped[str] = mapped_column(String(64), server_default="queued")
    summary: Mapped[str | None] = mapped_column(Text)
    # Assign new dictionaries when updating; in-place JSON edits are not tracked by the ORM.
    token_usage: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    coverage: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    worker_token: Mapped[uuid.UUID | None] = mapped_column()
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovery_count: Mapped[int] = mapped_column(Integer, server_default="0")
