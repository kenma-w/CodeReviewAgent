"""Signed event effects and outbox intents share a transaction and delivery-ID constraint."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Installation, PullRequest, Repository, ReviewRun, ReviewStatus, WebhookEvent
from app.schemas.github import GitHubPullRequest
from app.services.jobs import enqueue_review


async def process_event(
    db: AsyncSession, settings: Settings, delivery: str, event: str, payload: dict[str, Any]
) -> str | None:
    async with db.begin():
        action = payload.get("action")
        created = await db.scalar(
            insert(WebhookEvent)
            .values(
                delivery_id=delivery,
                event=event,
                action=action if isinstance(action, str) else None,
            )
            .on_conflict_do_nothing(index_elements=[WebhookEvent.delivery_id])
            .returning(WebhookEvent.id)
        )
        if not created:
            return None
        installation_id = payload.get("installation", {}).get("id")
        installation = await db.scalar(
            select(Installation).where(Installation.github_installation_id == installation_id)
        )
        if not installation:
            return None
        repositories = select(Repository.id).where(Repository.installation_id == installation.id)
        if event == "installation" and action in {"deleted", "suspend", "unsuspend"}:
            installation.active = action == "unsuspend"
            if not installation.active:
                await db.execute(
                    update(ReviewRun)
                    .where(
                        ReviewRun.pull_request_id.in_(
                            select(PullRequest.id).where(
                                PullRequest.repository_id.in_(repositories)
                            )
                        ),
                        ReviewRun.status.in_([ReviewStatus.QUEUED, ReviewStatus.RUNNING]),
                    )
                    .values(status=ReviewStatus.SUPERSEDED, finished_at=datetime.now(UTC))
                )
        elif event == "installation_repositories":
            removed = [
                v["id"]
                for v in payload.get("repositories_removed", [])
                if isinstance(v, dict) and "id" in v
            ]
            if removed:
                ids = select(Repository.id).where(
                    Repository.installation_id == installation.id,
                    Repository.github_repository_id.in_(removed),
                )
                await db.execute(
                    update(ReviewRun)
                    .where(
                        ReviewRun.pull_request_id.in_(
                            select(PullRequest.id).where(PullRequest.repository_id.in_(ids))
                        ),
                        ReviewRun.status.in_([ReviewStatus.QUEUED, ReviewStatus.RUNNING]),
                    )
                    .values(status=ReviewStatus.SUPERSEDED, finished_at=datetime.now(UTC))
                )
                await db.execute(
                    update(Repository).where(Repository.id.in_(ids)).values(active=False)
                )
        elif event == "pull_request":
            repo_id = payload.get("repository", {}).get("id")
            repo = await db.scalar(
                select(Repository).where(
                    Repository.github_repository_id == repo_id,
                    Repository.installation_id == installation.id,
                    Repository.active.is_(True),
                )
            )
            if not repo or not installation.active:
                return None
            pr = GitHubPullRequest.model_validate(payload["pull_request"])
            if action in {"closed", "converted_to_draft"} or pr.draft:
                await db.execute(
                    update(PullRequest)
                    .where(PullRequest.repository_id == repo.id, PullRequest.number == pr.number)
                    .values(
                        state=pr.state, draft=pr.draft, head_sha=pr.head.sha, base_sha=pr.base.sha
                    )
                )
                await db.execute(
                    update(ReviewRun)
                    .where(
                        ReviewRun.pull_request_id.in_(
                            select(PullRequest.id).where(
                                PullRequest.repository_id == repo.id,
                                PullRequest.number == pr.number,
                            )
                        ),
                        ReviewRun.status.in_([ReviewStatus.QUEUED, ReviewStatus.RUNNING]),
                    )
                    .values(status=ReviewStatus.SUPERSEDED, finished_at=datetime.now(UTC))
                )
            elif (
                action in {"opened", "reopened", "synchronize", "ready_for_review"}
                and not pr.draft
                and pr.state == "open"
            ):
                run = await enqueue_review(db, repo, pr, settings, automatic=True)
                return str(run.id) if run else None
    return None
