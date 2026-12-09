"""Persist per-file coverage and validated structured review findings."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdentityMixin, TimestampMixin


class ReviewFile(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "review_files"
    __table_args__ = (
        UniqueConstraint("run_id", "path", name="uq_review_files_run_path"),
        CheckConstraint("status IN ('analysed', 'skipped', 'failed')", name="valid_status"),
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_runs.id", ondelete="CASCADE"), index=True
    )
    path: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(128))
    context_lines: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    context_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StoredFinding(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "findings"
    __table_args__ = (
        CheckConstraint("line_start > 0 AND line_end >= line_start", name="valid_lines"),
        CheckConstraint("side IN ('LEFT', 'RIGHT')", name="valid_side"),
        CheckConstraint("severity IN ('critical', 'high', 'medium', 'low')", name="valid_severity"),
        CheckConstraint(
            "category IN ('correctness','security','performance','reliability','maintainability')",
            name="valid_category",
        ),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="valid_confidence"),
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_runs.id", ondelete="CASCADE"), index=True
    )
    file_path: Mapped[str] = mapped_column(Text)
    line_start: Mapped[int] = mapped_column(Integer)
    line_end: Mapped[int] = mapped_column(Integer)
    side: Mapped[str] = mapped_column(String(5))
    severity: Mapped[str] = mapped_column(String(8))
    category: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    explanation: Mapped[str] = mapped_column(Text)
    recommendation: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
