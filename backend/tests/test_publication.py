"""Publication uses a fake GitHub transport and reconciles an ambiguous POST once."""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.models import (
    Installation,
    PublicationAttempt,
    PullRequest,
    Repository,
    ReviewRun,
    ReviewStatus,
    StoredFinding,
)
from app.tasks.publish import publish_run
from tests.review_fixtures import FINDING, file_data, pr_data
from tests.test_github import run

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize(
    "mode",
    [
        "normal",
        "ambiguous",
        "preflight",
        "duplicate",
        "superseded",
        "draft",
        "revoked",
        "stale_lease",
        "uncertain_missing",
    ],
)
def test_publication_posts_once_and_preserves_analysis(
    postgres_url: URL, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    engine = create_engine(postgres_url)
    with Session(engine) as db, db.begin():
        installation = Installation(
            github_installation_id=2, owner_github_id=1, owner_login="octocat"
        )
        db.add(installation)
        db.flush()
        repo = Repository(
            github_repository_id=3, installation_id=installation.id, owner="octocat", name="example"
        )
        db.add(repo)
        db.flush()
        pr = PullRequest(
            repository_id=repo.id, number=1, title="Example", head_sha="a" * 40, base_sha="b" * 40
        )
        db.add(pr)
        db.flush()
        review = ReviewRun(
            pull_request_id=pr.id,
            head_sha=pr.head_sha,
            base_sha=pr.base_sha,
            model="fake",
            config_version="1",
            prompt_version="1",
            status=ReviewStatus.COMPLETED,
            summary="One actionable issue.",
            config_snapshot={"severity_threshold": "medium"},
        )
        db.add(review)
        db.flush()
        identifier = review.id
        db.add(StoredFinding(run_id=identifier, **FINDING))
        if mode == "revoked":
            installation.active = False
        if mode in {"stale_lease", "uncertain_missing"}:
            db.add(
                PublicationAttempt(
                    run_id=identifier,
                    marker=f"<!-- code-review-agent:{identifier} -->",
                    status="publishing" if mode == "uncertain_missing" else "preparing",
                    worker_token=uuid.uuid4(),
                    lease_expires_at=datetime.now(UTC) - timedelta(minutes=1),
                )
            )
    posts = 0
    published = False
    blocked = mode == "preflight"
    duplicate_checked = False
    marker = f"<!-- code-review-agent:{identifier} -->"

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal posts, published, duplicate_checked
        if request.url.path.endswith("/reviews"):
            if blocked:
                return httpx.Response(403, json={"message": "Temporarily unavailable"})
            if mode == "duplicate" and not duplicate_checked:
                duplicate_checked = True
                await publish_run(identifier)
            if request.method == "POST":
                import json

                body = json.loads(request.content)
                assert body["event"] == "COMMENT" and body["commit_id"] == "a" * 40
                assert body["comments"][0]["line"] == 2
                posts += 1
                published = True
                if mode == "ambiguous":
                    raise httpx.ReadTimeout("ambiguous response", request=request)
                return httpx.Response(200, json={"id": 555})
            return httpx.Response(
                200,
                json=[
                    {"id": 555, "body": marker, "user": {"login": "sameer-code-review-agent[bot]"}}
                ]
                if published
                else [],
            )
        if request.url.path.endswith("/files"):
            return httpx.Response(200, json=[file_data().model_dump()])
        return httpx.Response(
            200,
            json=pr_data(
                head={"sha": "c" * 40} if mode == "superseded" else {"sha": "a" * 40},
                draft=mode == "draft",
            ).model_dump(),
        )

    original = httpx.AsyncClient
    monkeypatch.setattr(
        "app.tasks.publish.httpx.AsyncClient",
        lambda: original(transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(
        "app.tasks.publish.GitHubClient.installation_token",
        AsyncMock(return_value="installation-token"),
    )
    monkeypatch.setattr("app.tasks.publish.engine_for_worker", lambda: engine)
    try:
        run(publish_run(identifier))
        if mode == "preflight":
            with Session(engine) as db:
                attempt = db.scalars(select(PublicationAttempt)).one()
                assert attempt.status == "failed" and attempt.worker_token is None
                assert posts == 0
            blocked = False
        run(publish_run(identifier))
        withheld = mode in {"superseded", "draft", "revoked", "uncertain_missing"}
        assert posts == (0 if withheld else 1)
        with Session(engine) as db:
            attempt = db.scalars(select(PublicationAttempt)).one()
            expected = {
                "superseded": "superseded",
                "draft": "superseded",
                "revoked": "failed",
                "uncertain_missing": "uncertain",
            }.get(mode, "published")
            assert attempt.status == expected
            assert attempt.github_review_id == (None if withheld else 555)
            assert attempt.worker_token is None
            saved = db.get(ReviewRun, identifier)
            assert saved and saved.status == (
                ReviewStatus.SUPERSEDED
                if mode in {"superseded", "draft"}
                else ReviewStatus.COMPLETED
            )
    finally:
        engine.dispose()
