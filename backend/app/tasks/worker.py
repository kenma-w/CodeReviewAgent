"""Claim each delivery once, run the bounded graph and persist only under its lease."""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import anthropic
import httpx
from sqlalchemy import Engine, delete, exists, func, select, text
from sqlalchemy.orm import Session

from app.core.config import load_settings
from app.db.session import create_sync_db_engine
from app.integrations.claude import ClaudeClient
from app.integrations.github import GitHubClient
from app.models import (
    Installation,
    OutboxEvent,
    PublicationAttempt,
    PullRequest,
    Repository,
    ReviewFile,
    ReviewRun,
    ReviewStatus,
    StoredFinding,
)
from app.schemas.findings import FileAnalysis
from app.tasks.celery_app import task
from app.workflows.review_graph import ReviewRuntime, ReviewState, build_review_graph

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def engine_for_worker() -> Engine:
    return create_sync_db_engine(load_settings().database_url)


def claim(run_id: uuid.UUID, engine: Engine) -> uuid.UUID | None:
    with Session(engine) as db, db.begin():
        # Serialize capacity decisions across worker processes and replicas.
        db.execute(text("SELECT pg_advisory_xact_lock(1129464146)"))
        run = db.scalar(
            select(ReviewRun).where(ReviewRun.id == run_id).with_for_update(skip_locked=True)
        )
        if run is None or run.status != ReviewStatus.QUEUED:
            return None
        active = (
            db.scalar(
                select(func.count())
                .select_from(ReviewRun)
                .where(ReviewRun.status == ReviewStatus.RUNNING)
            )
            or 0
        )
        if active >= load_settings().review_concurrency:
            return None
        lease = uuid.uuid4()
        run.worker_token, run.status = lease, ReviewStatus.RUNNING
        run.started_at, run.heartbeat_at = datetime.now(UTC), datetime.now(UTC)
        return lease


async def execute(run_id: uuid.UUID, lease: uuid.UUID, engine: Engine) -> None:
    settings = load_settings()
    with Session(engine) as db:
        run = db.get(ReviewRun, run_id)
        assert run is not None
        pr = db.get(PullRequest, run.pull_request_id)
        assert pr is not None
        repo = db.get(Repository, pr.repository_id)
        assert repo is not None
        installation = db.get(Installation, repo.installation_id)
        assert installation is not None
        owner, name, number = repo.owner, repo.name, pr.number
        install_id, head, base, config = (
            installation.github_installation_id,
            run.head_sha,
            run.base_sha,
            run.config_snapshot,
        )
        if not installation.active or not repo.active:
            raise RuntimeError("installation_inactive")
        previous_usage = dict(run.token_usage)
        previous_files = db.scalars(
            select(ReviewFile).where(ReviewFile.run_id == run_id, ReviewFile.status == "analysed")
        ).all()
        previous_contexts = {v.path: v.context_lines or [] for v in previous_files}
        previous_analyses: dict[str, FileAnalysis] = {}
        fields = (
            "file_path",
            "line_start",
            "line_end",
            "side",
            "severity",
            "category",
            "title",
            "explanation",
            "recommendation",
            "confidence",
        )
        for file in previous_files:
            findings = db.scalars(
                select(StoredFinding).where(
                    StoredFinding.run_id == run_id, StoredFinding.file_path == file.path
                )
            ).all()
            previous_analyses[file.path] = FileAnalysis.model_validate(
                {
                    "summary": "Recovered validated file results",
                    "findings": [{key: getattr(v, key) for key in fields} for v in findings],
                }
            )

    async def report(stage: str) -> None:
        with Session(engine) as db, db.begin():
            current = db.scalar(select(ReviewRun).where(ReviewRun.id == run_id).with_for_update())
            if (
                current is None
                or current.worker_token != lease
                or current.status != ReviewStatus.RUNNING
            ):
                raise RuntimeError("lease_lost")
            current.stage, current.heartbeat_at = stage, datetime.now(UTC)
        logger.info("Review stage changed", extra={"review_id": str(run_id), "stage": stage})

    async def checkpoint(
        path: str, analysis: FileAnalysis, lines: list[dict[str, Any]], usage: dict[str, int]
    ) -> None:
        with Session(engine) as db, db.begin():
            current = db.scalar(select(ReviewRun).where(ReviewRun.id == run_id).with_for_update())
            if (
                not current
                or current.worker_token != lease
                or current.status != ReviewStatus.RUNNING
            ):
                raise RuntimeError("lease_lost")
            db.execute(
                delete(ReviewFile).where(ReviewFile.run_id == run_id, ReviewFile.path == path)
            )
            db.execute(
                delete(StoredFinding).where(
                    StoredFinding.run_id == run_id, StoredFinding.file_path == path
                )
            )
            db.add(
                ReviewFile(
                    run_id=run_id,
                    path=path,
                    status="analysed",
                    context_lines=lines,
                    context_expires_at=datetime.now(UTC) + timedelta(days=14),
                )
            )
            for finding in analysis.findings:
                db.add(StoredFinding(run_id=run_id, **finding.model_dump(mode="json")))
            current.token_usage, current.heartbeat_at = dict(usage), datetime.now(UTC)

    # Disabled jobs never instantiate a provider client or perform external I/O.
    if not settings.claude_api_enabled:
        result: ReviewState = {
            "status": "partial" if previous_analyses else "skipped",
            "summary": "Live Claude calls are disabled.",
            "analyses": previous_analyses,
            "files": [],
            "file_status": {path: ("analysed", None) for path in previous_analyses},
            "contexts": previous_contexts,
            "usage": previous_usage,
            "errors": [],
        }
    else:
        settings.require_claude_settings()
        assert settings.anthropic_api_key is not None
        overrides = {
            key: value
            for key, value in config.items()
            if key.startswith("review_") and hasattr(settings, key)
        }
        model_settings = settings.model_copy(
            update={**overrides, "claude_model": config.get("model", settings.claude_model)}
        )
        async with (
            httpx.AsyncClient() as http,
            anthropic.AsyncAnthropic(
                api_key=settings.anthropic_api_key.get_secret_value(), max_retries=2, timeout=30
            ) as sdk,
        ):
            runtime = ReviewRuntime(
                model_settings,
                GitHubClient(settings, http),
                ClaudeClient(model_settings, sdk),
                owner,
                name,
                number,
                install_id,
                head,
                base,
                config,
                report,
                checkpoint,
                previous_analyses,
                previous_usage,
                previous_contexts,
            )
            async with asyncio.timeout(model_settings.review_timeout_seconds):
                result = await build_review_graph(runtime).ainvoke(
                    {},
                    {
                        "recursion_limit": config.get("max_files", settings.review_max_files) * 8
                        + 30
                    },
                )
    with Session(engine) as db, db.begin():
        current = db.scalar(select(ReviewRun).where(ReviewRun.id == run_id).with_for_update())
        if (
            current is None
            or current.worker_token != lease
            or current.status != ReviewStatus.RUNNING
        ):
            return
        db.execute(delete(ReviewFile).where(ReviewFile.run_id == run_id))
        # Validated findings were committed by on_result. Keep their IDs and feedback.
        db.execute(
            delete(StoredFinding).where(
                StoredFinding.run_id == run_id,
                StoredFinding.file_path.not_in(list(result.get("analyses", {}))),
            )
        )
        for path, (status, reason) in result.get("file_status", {}).items():
            lines = result.get("contexts", {}).get(path) if status == "analysed" else None
            db.add(
                ReviewFile(
                    run_id=run_id,
                    path=path,
                    status=status,
                    reason=reason,
                    context_lines=lines,
                    context_expires_at=datetime.now(UTC) + timedelta(days=14) if lines else None,
                )
            )
        current.status = ReviewStatus(result["status"])
        current.summary, current.token_usage = result["summary"], result.get("usage", {})
        statuses = list(result.get("file_status", {}).values())
        current.coverage = {
            "scope": "pull_request",
            "files_total": max(len(result.get("files", [])), len(statuses)),
            **{k: sum(s[0] == k for s in statuses) for k in ("analysed", "skipped", "failed")},
            "complete": current.status == ReviewStatus.COMPLETED,
        }
        current.error_message = ",".join(result.get("errors", [])) or None
        current.stage, current.finished_at = "finished", datetime.now(UTC)
        current.worker_token = None
        if config.get("publish") and current.status in {
            ReviewStatus.COMPLETED,
            ReviewStatus.PARTIAL,
        }:
            db.add(PublicationAttempt(run_id=run_id, marker=f"<!-- code-review-agent:{run_id} -->"))
            db.add(OutboxEvent(run_id=run_id, kind="publish"))
        logger.info(
            "Review finished",
            extra={
                "review_id": str(run_id),
                "status": current.status.value,
                "recovery_count": current.recovery_count,
                "token_usage": current.token_usage,
                "duration_seconds": (current.finished_at - current.started_at).total_seconds()
                if current.finished_at and current.started_at
                else None,
            },
        )


@task("reviews.analyse")
def analyse_task(review_id: str) -> None:
    run_id, engine = uuid.UUID(review_id), engine_for_worker()
    lease = claim(run_id, engine)
    if lease is None:
        with Session(engine) as db, db.begin():
            waiting = db.scalar(select(ReviewRun).where(ReviewRun.id == run_id).with_for_update())
            pending = db.scalar(
                select(exists().where(OutboxEvent.run_id == run_id, OutboxEvent.sent_at.is_(None)))
            )
            if waiting and waiting.status == ReviewStatus.QUEUED and not pending:
                db.add(
                    OutboxEvent(
                        run_id=run_id,
                        kind="analyse",
                        available_at=datetime.now(UTC) + timedelta(seconds=5),
                    )
                )
        return
    try:
        asyncio.run(execute(run_id, lease, engine))
    except Exception as exc:
        logger.warning(
            "Review worker interrupted",
            extra={"review_id": str(run_id), "error_type": type(exc).__name__},
        )
        with Session(engine) as db, db.begin():
            run = db.scalar(select(ReviewRun).where(ReviewRun.id == run_id).with_for_update())
            if run and run.worker_token == lease and run.status == ReviewStatus.RUNNING:
                count = db.scalar(
                    select(ReviewFile.id)
                    .where(ReviewFile.run_id == run_id, ReviewFile.status == "analysed")
                    .limit(1)
                )
                run.status, run.stage = (
                    ReviewStatus.PARTIAL if count else ReviewStatus.FAILED,
                    "finished",
                )
                run.coverage = {"complete": False, "scope": "pull_request", "error": "interrupted"}
                run.error_message, run.finished_at = (
                    "review_timeout" if isinstance(exc, TimeoutError) else "worker_failure",
                    datetime.now(UTC),
                )
                run.worker_token = None
