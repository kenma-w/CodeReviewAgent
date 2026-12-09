"""Commit-specific COMMENT publication; reconcile uncertain outcomes before any retry."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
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
        if not run:
            return
        if run.status not in {ReviewStatus.COMPLETED, ReviewStatus.PARTIAL}:
            obsolete = db.scalar(
                select(PublicationAttempt)
                .where(PublicationAttempt.run_id == identifier)
                .with_for_update()
            )
            if (
                obsolete
                and obsolete.status != "published"
                and (
                    not obsolete.worker_token
                    or not obsolete.lease_expires_at
                    or obsolete.lease_expires_at <= datetime.now(UTC)
                )
            ):
                obsolete.status, obsolete.error = "superseded", "analysis_no_longer_publishable"
                obsolete.worker_token, obsolete.lease_expires_at = None, None
            return
        pr = db.get(PullRequest, run.pull_request_id)
        assert pr
        repo = db.get(Repository, pr.repository_id)
        assert repo
        install = db.get(Installation, repo.installation_id)
        db.execute(
            insert(PublicationAttempt)
            .values(run_id=identifier, marker=f"<!-- code-review-agent:{identifier} -->")
            .on_conflict_do_nothing(index_elements=[PublicationAttempt.run_id])
        )
        attempt = db.scalar(
            select(PublicationAttempt)
            .where(PublicationAttempt.run_id == identifier)
            .with_for_update()
        )
        assert attempt
        if attempt.status == "published":
            return
        if (
            attempt.worker_token
            and attempt.lease_expires_at
            and attempt.lease_expires_at > datetime.now(UTC)
        ):
            return
        if not install or not install.active or not repo.active:
            attempt.status = (
                "uncertain"
                if attempt.status in {"publishing", "uncertain", "reconciling"}
                else "failed"
            )
            attempt.error = "repository_access_revoked"
            attempt.worker_token, attempt.lease_expires_at = None, None
            return
        attempt_id, previous, marker = attempt.id, attempt.status, attempt.marker
        uncertain = previous in {"publishing", "uncertain", "reconciling"}
        lease = uuid.uuid4()
        attempt.worker_token, attempt.lease_expires_at = (
            lease,
            datetime.now(UTC) + timedelta(minutes=5),
        )
        attempt.status, attempt.error = "reconciling" if uncertain else "preparing", None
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
        repository_id, internal_installation_id = repo.id, install.id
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
    post_started = False
    try:
        async with asyncio.timeout(120), httpx.AsyncClient() as http:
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
            elif uncertain:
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
                    latest = await github.pull_request(owner, name, number, token)
                    if (
                        latest.head.sha != head
                        or latest.base.sha != base
                        or latest.state != "open"
                        or latest.draft
                    ):
                        status, error = "superseded", "pr_changed"
                    else:
                        with Session(engine) as db, db.begin():
                            owned = db.scalar(
                                select(PublicationAttempt)
                                .where(PublicationAttempt.id == attempt_id)
                                .with_for_update()
                            )
                            current_run = db.get(ReviewRun, identifier)
                            current_repo = db.get(Repository, repository_id)
                            current_install = db.get(Installation, internal_installation_id)
                            if not owned or owned.worker_token != lease:
                                return
                            if (
                                not current_run
                                or current_run.status
                                not in {ReviewStatus.COMPLETED, ReviewStatus.PARTIAL}
                                or not current_repo
                                or not current_repo.active
                                or not current_install
                                or not current_install.active
                            ):
                                owned.status, owned.error = (
                                    "failed",
                                    "publication_no_longer_allowed",
                                )
                                owned.worker_token, owned.lease_expires_at = None, None
                                return
                            # Commit this phase before the POST so a crash triggers reconciliation.
                            owned.status = "publishing"
                        # POST publication is deliberately never retried by the generic REST client.
                        post_started = True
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
        status, error = (
            ("uncertain", "github_publication_uncertain")
            if post_started or uncertain
            else ("failed", "github_publication_preflight_failed")
        )
    with Session(engine) as db, db.begin():
        current = db.scalar(
            select(PublicationAttempt).where(PublicationAttempt.id == attempt_id).with_for_update()
        )
        assert current
        if current.worker_token != lease:
            return
        current.status, current.github_review_id, current.error = status, review_id, error
        current.worker_token, current.lease_expires_at = None, None
        if status == "superseded":
            stale = db.get(ReviewRun, identifier)
            if stale:
                stale.status = ReviewStatus.SUPERSEDED


@task("reviews.publish")
def publish_task(review_id: str) -> None:
    asyncio.run(publish_run(uuid.UUID(review_id)))
