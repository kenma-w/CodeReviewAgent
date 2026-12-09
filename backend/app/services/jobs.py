"""One transaction persists a run and its outbox job; broker delivery happens later."""

import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import (
    OutboxEvent,
    PullRequest,
    Repository,
    RepositorySettings,
    ReviewRun,
    ReviewStatus,
)
from app.schemas.github import GitHubPullRequest


async def enqueue_review(
    db: AsyncSession,
    repository: Repository,
    pr: GitHubPullRequest,
    settings: Settings,
    *,
    automatic: bool = False,
) -> ReviewRun | None:
    async with db.begin_nested() if db.in_transaction() else db.begin():
        values = dict(
            repository_id=repository.id,
            number=pr.number,
            title=pr.title,
            state=pr.state,
            draft=pr.draft,
            head_sha=pr.head.sha,
            base_sha=pr.base.sha,
        )
        stmt = insert(PullRequest).values(**values)
        saved = (
            await db.scalars(
                stmt.on_conflict_do_update(
                    constraint="uq_pull_requests_repository_number", set_=values
                ).returning(PullRequest)
            )
        ).one()
        prefs = await db.get(RepositorySettings, repository.id)
        await db.execute(
            update(ReviewRun)
            .where(
                ReviewRun.pull_request_id == saved.id,
                ReviewRun.status.in_([ReviewStatus.QUEUED, ReviewStatus.RUNNING]),
                (ReviewRun.head_sha != pr.head.sha) | (ReviewRun.base_sha != pr.base.sha),
            )
            .values(status=ReviewStatus.SUPERSEDED, finished_at=datetime.now(UTC))
        )
        if automatic and (not prefs or not prefs.auto_review):
            return None
        config = {
            "model": settings.claude_model,
            "prompt_version": "graph-v1",
            "max_files": settings.review_max_files,
            "max_changed_lines": settings.review_max_changed_lines,
            "review_max_context_bytes": settings.review_max_context_bytes,
            "review_max_output_tokens": settings.review_max_output_tokens,
            "review_max_input_tokens": settings.review_max_input_tokens,
            "review_max_total_output_tokens": settings.review_max_total_output_tokens,
            "review_timeout_seconds": settings.review_timeout_seconds,
            "ignored_paths": prefs.ignored_paths if prefs else [],
            "severity_threshold": prefs.severity_threshold if prefs else "medium",
            "publish": prefs.publish if prefs else False,
            "version": prefs.version if prefs else 1,
        }
        version = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        config["pr_author"] = pr.user.login
        query = select(ReviewRun).where(
            ReviewRun.pull_request_id == saved.id,
            ReviewRun.head_sha == pr.head.sha,
            ReviewRun.config_version == version,
        )
        if automatic:
            existing = (await db.scalars(query.where(ReviewRun.attempt == 1))).first()
            if existing:
                return existing
        previous = await db.scalar(
            select(func.max(ReviewRun.attempt)).where(
                ReviewRun.pull_request_id == saved.id,
                ReviewRun.head_sha == pr.head.sha,
                ReviewRun.config_version == version,
            )
        )
        run = ReviewRun(
            pull_request_id=saved.id,
            head_sha=pr.head.sha,
            base_sha=pr.base.sha,
            config_version=version,
            config_snapshot=config,
            prompt_version="graph-v1",
            model=settings.claude_model,
            attempt=1 if automatic else (previous or 0) + 1,
        )
        db.add(run)
        await db.flush()
        db.add(OutboxEvent(run_id=run.id, kind="analyse"))
    return run
