"""Commit-specific COMMENT publication; reconcile uncertain outcomes before any retry."""

import asyncio
import uuid
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import load_settings
from app.integrations.github import GitHubClient
from app.models import (
    Installation,
    PublicationAttempt,
    PullRequest,
    Repository,
    ReviewRun,
    ReviewStatus,
    StoredFinding,
)
from app.schemas.findings import FileAnalysis, Finding, validate_locations
from app.services.diffs import normalize_files
from app.tasks.celery_app import task
from app.tasks.worker import engine_for_worker

RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}


def safe_text(value: str) -> str:
    return value.replace("@", "@\u200b").replace("<", "&lt;").replace(">", "&gt;")


async def publish_run(identifier: uuid.UUID) -> None:
    engine, settings = engine_for_worker(), load_settings()
    with Session(engine) as db, db.begin():
        run = db.get(ReviewRun, identifier)
        if not run or run.status not in {ReviewStatus.COMPLETED, ReviewStatus.PARTIAL}:
            return
        pr = db.get(PullRequest, run.pull_request_id)
        assert pr
        repo = db.get(Repository, pr.repository_id)
        assert repo
        install = db.get(Installation, repo.installation_id)
        if not install or not install.active or not repo.active:
            return
        attempt = db.scalar(
            select(PublicationAttempt)
            .where(PublicationAttempt.run_id == identifier)
            .with_for_update()
        )
        if attempt and attempt.status == "published":
            return
        if attempt is None:
            attempt = PublicationAttempt(
                run_id=identifier, marker=f"<!-- code-review-agent:{identifier} -->"
            )
            db.add(attempt)
            db.flush()
        attempt_id, previous, marker = attempt.id, attempt.status, attempt.marker
        attempt.status = "publishing"
        owner, name, number, head, base = (
            repo.owner,
            repo.name,
            pr.number,
            run.head_sha,
            run.base_sha,
        )
        installation_id, summary, config = (
            install.github_installation_id,
            run.summary or "",
            run.config_snapshot,
        )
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
        findings = [
            Finding.model_validate({key: getattr(v, key) for key in fields})
            for v in db.scalars(select(StoredFinding).where(StoredFinding.run_id == identifier))
        ]
    status, review_id, error = "failed", None, None
    try:
        async with httpx.AsyncClient() as http:
            github = GitHubClient(settings, http)
            token = await github.installation_token(installation_id)
            path = f"/repos/{owner}/{name}/pulls/{number}/reviews"
            existing = await github.paginate(path, token)
            found = next(
                (
                    v
                    for v in existing
                    if marker in (v.get("body") or "")
                    and v.get("user", {}).get("login") == settings.github_app_slug + "[bot]"
                ),
                None,
            )
            if found:
                status, review_id = "published", found["id"]
            elif previous in {"publishing", "uncertain"}:
                status, error = "uncertain", "publication_outcome_unknown"
            else:
                snapshot = await github.pull_request(owner, name, number, token)
                if (
                    snapshot.head.sha != head
                    or snapshot.base.sha != base
                    or snapshot.state != "open"
                    or snapshot.draft
                ):
                    status, error = "superseded", "pr_changed"
                else:
                    files = normalize_files(
                        await github.changed_files(owner, name, number, token),
                        max_files=100,
                        max_changed_lines=20000,
                    )
                    locations = {v.path: v for v in files}
                    comments: list[dict[str, Any]] = []
                    selected = [
                        v
                        for v in findings
                        if RANK[v.severity]
                        >= RANK.get(config.get("severity_threshold", "medium"), 1)
                    ]
                    body = marker + "\n## AI review\n" + safe_text(summary) + "\n\n"
                    for finding in selected:
                        text = safe_text(
                            f"**{finding.severity.upper()}: {finding.title}**\n\n"
                            f"{finding.explanation}\n\nRecommendation: {finding.recommendation}"
                        )
                        body += (
                            f"- {safe_text(finding.file_path)}:{finding.line_start} "
                            f"— {safe_text(finding.title)}\n"
                        )
                        try:
                            validate_locations(
                                FileAnalysis(summary="Location validation", findings=[finding]),
                                locations[finding.file_path],
                            )
                            comment = {
                                "path": finding.file_path,
                                "line": finding.line_end,
                                "side": finding.side,
                                "body": text[:12000],
                            }
                            if finding.line_end != finding.line_start:
                                comment.update(
                                    start_line=finding.line_start, start_side=finding.side
                                )
                            if len(comments) < 30:
                                comments.append(comment)
                            else:
                                body += "\n" + text + "\n"
                        except (ValueError, KeyError):
                            body += "\n" + text + "\n"
                    # Record uncertainty before submitting to prevent blind reposting after a crash.
                    with Session(engine) as db, db.begin():
                        current = db.get(PublicationAttempt, attempt_id)
                        assert current
                        current.status = "publishing"
                    latest = await github.pull_request(owner, name, number, token)
                    if (
                        latest.head.sha != head
                        or latest.base.sha != base
                        or latest.state != "open"
                        or latest.draft
                    ):
                        status, error = "superseded", "pr_changed"
                    else:
                        # POST publication is deliberately never retried by the generic REST client.
                        response = await http.post(
                            "https://api.github.com" + path,
                            headers={
                                "Authorization": "Bearer " + token,
                                "Accept": "application/vnd.github+json",
                                "X-GitHub-Api-Version": "2026-03-10",
                            },
                            json={
                                "event": "COMMENT",
                                "commit_id": head,
                                "body": body[:60000],
                                "comments": comments,
                            },
                            timeout=20,
                        )
                        if response.status_code == 200 or response.status_code == 201:
                            status, review_id = "published", response.json()["id"]
                        else:
                            status, error = (
                                ("uncertain", "github_publication_uncertain")
                                if response.status_code >= 500
                                else ("failed", "github_publication_rejected")
                            )
    except Exception:
        status, error = "uncertain", "github_publication_uncertain"
    with Session(engine) as db, db.begin():
        current = db.get(PublicationAttempt, attempt_id)
        assert current
        if current.status != "published" or status == "published":
            current.status, current.github_review_id, current.error = status, review_id, error
        if status == "superseded":
            stale = db.get(ReviewRun, identifier)
            if stale:
                stale.status = ReviewStatus.SUPERSEDED


@task("reviews.publish")
def publish_task(review_id: str) -> None:
    asyncio.run(publish_run(uuid.UUID(review_id)))
