"""Durable scheduling, webhook deliveries, settings, feedback and publication state."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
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


class RepositorySettings(TimestampMixin, Base):
    __tablename__ = "repository_settings"
    repository_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    auto_review: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    publish: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    severity_threshold: Mapped[str] = mapped_column(String(8), server_default="medium")
    ignored_paths: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    __table_args__ = (
        CheckConstraint(
            "severity_threshold IN ('critical','high','medium','low')", name="valid_threshold"
        ),
    )


class OutboxEvent(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "outbox_events"
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_runs.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16), server_default="analyse")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), index=True
    )
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")


class WebhookEvent(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "webhook_events"
    delivery_id: Mapped[str] = mapped_column(String(128), unique=True)
    event: Mapped[str] = mapped_column(String(64))
    action: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), server_default="processed")


class FindingFeedback(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "finding_feedback"
    finding_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    verdict: Mapped[str] = mapped_column(String(16))
    __table_args__ = (
        UniqueConstraint("finding_id", "user_id", name="uq_finding_feedback_user"),
        CheckConstraint("verdict IN ('helpful','incorrect')", name="valid_verdict"),
    )


class PublicationAttempt(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "publication_attempts"
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_runs.id", ondelete="CASCADE"), unique=True
    )
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    github_review_id: Mapped[int | None] = mapped_column(BigInteger)
    error: Mapped[str | None] = mapped_column(Text)
    marker: Mapped[str] = mapped_column(String(128), unique=True)
    worker_token: Mapped[uuid.UUID | None] = mapped_column()
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovery_count: Mapped[int] = mapped_column(Integer, server_default="0")
