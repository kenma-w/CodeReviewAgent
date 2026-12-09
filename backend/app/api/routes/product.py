"""Dashboard, review requests, versioned settings, feedback and explicit publication."""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.api.dependencies import Authenticated, Database, github_for, settings_for
from app.api.routes.reviews import authorized_review
from app.core.errors import AppError
from app.models import (
    FindingFeedback,
    OutboxEvent,
    PublicationAttempt,
    PullRequest,
    Repository,
    RepositorySettings,
    ReviewRun,
    ReviewStatus,
    StoredFinding,
)
from app.services.access import require_repository
from app.services.jobs import enqueue_review

router = APIRouter(tags=["dashboard"])


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_review: bool
    publish: bool
    severity_threshold: Literal["critical", "high", "medium", "low"]
    ignored_paths: list[str] = Field(max_length=100)

    @field_validator("ignored_paths")
    @classmethod
    def validate_patterns(cls, values: list[str]) -> list[str]:
        if any(not v.strip() or len(v) > 256 or "\\" in v or "\n" in v for v in values):
            raise ValueError("Use non-empty repository glob patterns, at most 256 characters each")
        return list(dict.fromkeys(v.strip() for v in values))


class Feedback(BaseModel):
    verdict: Literal["helpful", "incorrect"]


@router.get("/runtime")
async def runtime(request: Request) -> dict[str, Any]:
    settings = settings_for(request)
    return {
        "analysis_enabled": settings.claude_api_enabled,
        "github_install_url": f"https://github.com/apps/{settings.github_app_slug}/installations/new",
    }


@router.get("/reviews")
async def history(
    request: Request,
    response: Response,
    db: Database,
    current: Authenticated,
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
) -> dict[str, Any]:
    # Refresh the verified set before listing private historical metadata.
    from app.services.access import refresh_access

    _, repos = await refresh_access(db, github_for(request), current.user, current.github_token)
    rows = (
        await db.execute(
            select(ReviewRun, PullRequest, Repository)
            .join(PullRequest, ReviewRun.pull_request_id == PullRequest.id)
            .join(Repository, PullRequest.repository_id == Repository.id)
            .where(Repository.id.in_([v.id for v in repos]))
            .order_by(ReviewRun.created_at.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    ).all()
    response.headers["Cache-Control"] = "no-store"
    severity_counts = {key: 0 for key in ("critical", "high", "medium", "low")}
    totals = (
        await db.execute(
            select(StoredFinding.severity, func.count(StoredFinding.id))
            .where(StoredFinding.run_id.in_([run.id for run, _, _ in rows[:limit]]))
            .group_by(StoredFinding.severity)
        )
    ).all()
    severity_counts.update({severity: count for severity, count in totals})
    return {
        "severity_counts": severity_counts,
        "items": [
            {
                "id": str(run.id),
                "repository_id": str(repo.id),
                "repository": repo.owner + "/" + repo.name,
                "pr_number": pr.number,
                "title": pr.title,
                "status": run.status.value,
                "stage": run.stage,
                "head_sha": run.head_sha,
                "created_at": run.created_at.isoformat(),
                "coverage": run.coverage,
                "error": run.error_message,
            }
            for run, pr, repo in rows[:limit]
        ],
        "has_more": len(rows) > limit,
    }


@router.post("/repositories/{repository_id}/pull-requests/{number}/reviews", status_code=202)
async def request_review(
    repository_id: uuid.UUID, number: int, request: Request, db: Database, current: Authenticated
) -> dict[str, str]:
    settings = settings_for(request)
    if not settings.claude_api_enabled:
        raise AppError(
            "Live analysis is disabled. Mocked development remains available.",
            status_code=503,
            code="claude_disabled",
        )
    if number < 1:
        raise AppError("PR number must be positive.")
    github = github_for(request)
    repo, install = await require_repository(
        db, github, current.user, current.github_token, repository_id
    )
    token = await github.installation_token(install.github_installation_id)
    pr = await github.pull_request(repo.owner, repo.name, number, token)
    if pr.draft or pr.state != "open":
        raise AppError("Only open, ready PRs can be reviewed.")
    run = await enqueue_review(db, repo, pr, settings)
    assert run
    return {"id": str(run.id), "status_url": f"/api/v1/reviews/{run.id}"}


@router.get("/repositories/{repository_id}/settings")
async def get_settings(
    repository_id: uuid.UUID, request: Request, db: Database, current: Authenticated
) -> dict[str, Any]:
    await require_repository(
        db, github_for(request), current.user, current.github_token, repository_id
    )
    prefs = await db.get(RepositorySettings, repository_id)
    return {
        "auto_review": prefs.auto_review if prefs else False,
        "publish": prefs.publish if prefs else False,
        "severity_threshold": prefs.severity_threshold if prefs else "medium",
        "ignored_paths": prefs.ignored_paths if prefs else [],
        "version": prefs.version if prefs else 1,
    }


@router.patch("/repositories/{repository_id}/settings")
async def update_settings(
    repository_id: uuid.UUID,
    body: SettingsUpdate,
    request: Request,
    db: Database,
    current: Authenticated,
) -> dict[str, Any]:
    await require_repository(
        db, github_for(request), current.user, current.github_token, repository_id
    )
    async with db.begin():
        stmt = insert(RepositorySettings).values(repository_id=repository_id, **body.model_dump())
        prefs = (
            await db.scalars(
                stmt.on_conflict_do_update(
                    index_elements=[RepositorySettings.repository_id],
                    set_={**body.model_dump(), "version": RepositorySettings.version + 1},
                ).returning(RepositorySettings)
            )
        ).one()
    return {**body.model_dump(), "version": prefs.version}


@router.post("/findings/{finding_id}/feedback")
async def feedback(
    finding_id: uuid.UUID, body: Feedback, request: Request, db: Database, current: Authenticated
) -> dict[str, str]:
    finding = await db.get(StoredFinding, finding_id)
    await db.commit()
    if not finding:
        raise AppError("Finding not found.", status_code=404, code="not_found")
    await authorized_review(finding.run_id, request, db, current)
    async with db.begin():
        stmt = insert(FindingFeedback).values(
            finding_id=finding_id, user_id=current.user.id, verdict=body.verdict
        )
        await db.execute(
            stmt.on_conflict_do_update(
                constraint="uq_finding_feedback_user", set_={"verdict": body.verdict}
            )
        )
    return {"verdict": body.verdict}


@router.post("/reviews/{review_id}/publish", status_code=202)
async def publish(
    review_id: uuid.UUID, request: Request, db: Database, current: Authenticated
) -> dict[str, str]:
    run = await authorized_review(review_id, request, db, current)
    if run.status not in {ReviewStatus.COMPLETED, ReviewStatus.PARTIAL}:
        raise AppError("Only usable completed results can be published.")
    async with db.begin():
        stmt = insert(PublicationAttempt).values(
            run_id=review_id, marker=f"<!-- code-review-agent:{review_id} -->"
        )
        await db.execute(stmt.on_conflict_do_nothing(index_elements=[PublicationAttempt.run_id]))
        existing = await db.scalar(
            select(PublicationAttempt)
            .where(PublicationAttempt.run_id == review_id)
            .with_for_update()
        )
        assert existing
        if existing.status != "published":
            if (
                existing.worker_token
                and existing.lease_expires_at
                and existing.lease_expires_at > datetime.now(UTC)
            ):
                return {"status": existing.status}
            existing.status = (
                "reconciling"
                if existing.status in {"publishing", "uncertain", "reconciling"}
                else "queued"
            )
            existing.error = None
            existing.worker_token, existing.lease_expires_at = None, None
            pending = await db.scalar(
                select(OutboxEvent.id).where(
                    OutboxEvent.run_id == review_id,
                    OutboxEvent.kind == "publish",
                    OutboxEvent.sent_at.is_(None),
                )
            )
            if not pending:
                db.add(OutboxEvent(run_id=review_id, kind="publish"))
    return {"status": existing.status}
