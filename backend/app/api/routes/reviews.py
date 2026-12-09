"""Read stored one-file results through fresh repository authorization checks."""

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request, Response
from sqlalchemy import select

from app.api.dependencies import AuthContext, Authenticated, Database, github_for
from app.core.errors import AppError
from app.models import (
    FindingFeedback,
    Installation,
    PublicationAttempt,
    PullRequest,
    Repository,
    ReviewFile,
    ReviewRun,
    StoredFinding,
    UserInstallation,
)
from app.schemas.findings import Category, Severity
from app.services.access import require_repository

router = APIRouter(prefix="/reviews", tags=["reviews"])


async def authorized_review(
    review_id: uuid.UUID, request: Request, db: Database, current: AuthContext
) -> ReviewRun:
    result = (
        await db.execute(
            select(ReviewRun, Repository.id)
            .join(PullRequest, ReviewRun.pull_request_id == PullRequest.id)
            .join(Repository, PullRequest.repository_id == Repository.id)
            .join(Installation, Repository.installation_id == Installation.id)
            .join(UserInstallation, UserInstallation.installation_id == Installation.id)
            .where(
                ReviewRun.id == review_id,
                UserInstallation.user_id == current.user.id,
                Installation.active.is_(True),
            )
        )
    ).first()
    await db.commit()
    if result is None:
        raise AppError("Review not found.", status_code=404, code="not_found")
    run, repository_id = result
    await require_repository(
        db, github_for(request), current.user, current.github_token, repository_id
    )
    return run


@router.get("/{review_id}")
async def review(
    review_id: uuid.UUID,
    request: Request,
    response: Response,
    db: Database,
    current: Authenticated,
) -> dict[str, Any]:
    run = await authorized_review(review_id, request, db, current)
    files = (await db.scalars(select(ReviewFile).where(ReviewFile.run_id == run.id))).all()
    pr = await db.get(PullRequest, run.pull_request_id)
    assert pr
    repo = await db.get(Repository, pr.repository_id)
    assert repo
    publication = await db.scalar(
        select(PublicationAttempt).where(PublicationAttempt.run_id == run.id)
    )
    response.headers["Cache-Control"] = "no-store"
    return {
        "id": str(run.id),
        "repository": repo.owner + "/" + repo.name,
        "repository_id": str(repo.id),
        "pr_number": pr.number,
        "title": pr.title,
        "author": run.config_snapshot.get("pr_author"),
        "github_url": f"https://github.com/{repo.owner}/{repo.name}/pull/{pr.number}",
        "outdated": pr.head_sha != run.head_sha or run.status.value == "superseded",
        "publication": {"status": publication.status, "error": publication.error}
        if publication
        else {"status": "not_requested"},
        "status": run.status.value,
        "stage": run.stage,
        "head_sha": run.head_sha,
        "base_sha": run.base_sha,
        "summary": run.summary,
        "coverage": run.coverage,
        "token_usage": run.token_usage,
        "config_snapshot": run.config_snapshot,
        "model": run.model,
        "attempt": run.attempt,
        "error": run.error_message,
        "files": [
            {
                "path": v.path,
                "status": v.status,
                "reason": v.reason,
                "context_lines": v.context_lines
                if v.context_expires_at and v.context_expires_at > datetime.now(UTC)
                else None,
            }
            for v in files
        ],
    }


@router.get("/{review_id}/findings")
async def findings(
    review_id: uuid.UUID,
    request: Request,
    response: Response,
    db: Database,
    current: Authenticated,
    severity: Severity | None = None,
    category: Category | None = None,
) -> list[dict[str, Any]]:
    run = await authorized_review(review_id, request, db, current)
    query = select(StoredFinding).where(StoredFinding.run_id == run.id)
    if severity is not None:
        query = query.where(StoredFinding.severity == severity.value)
    if category is not None:
        query = query.where(StoredFinding.category == category.value)
    items = (
        await db.scalars(query.order_by(StoredFinding.file_path, StoredFinding.line_start))
    ).all()
    feedback_rows = (
        await db.scalars(
            select(FindingFeedback).where(
                FindingFeedback.user_id == current.user.id,
                FindingFeedback.finding_id.in_([v.id for v in items]),
            )
        )
    ).all()
    feedback_by_id = {v.finding_id: v.verdict for v in feedback_rows}
    response.headers["Cache-Control"] = "no-store"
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
    return [
        {
            "id": str(v.id),
            "feedback": feedback_by_id.get(v.id),
            **{key: getattr(v, key) for key in fields},
        }
        for v in items
    ]
