"""Publication uses a fake GitHub transport and reconciles an ambiguous POST once."""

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


@pytest.mark.parametrize("ambiguous", [False, True])
def test_publication_posts_once_and_preserves_analysis(
    postgres_url: URL, monkeypatch: pytest.MonkeyPatch, ambiguous: bool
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
    posts = 0
    published = False
    marker = f"<!-- code-review-agent:{identifier} -->"

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal posts, published
        if request.url.path.endswith("/reviews"):
            if request.method == "POST":
                import json

                body = json.loads(request.content)
                assert body["event"] == "COMMENT" and body["commit_id"] == "a" * 40
                assert body["comments"][0]["line"] == 2
                posts += 1
                published = True
                if ambiguous:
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
        return httpx.Response(200, json=pr_data().model_dump())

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
        run(publish_run(identifier))
        assert posts == 1
        with Session(engine) as db:
            attempt = db.scalars(select(PublicationAttempt)).one()
            assert attempt.status == "published" and attempt.github_review_id == 555
            saved = db.get(ReviewRun, identifier)
            assert saved and saved.status == ReviewStatus.COMPLETED
    finally:
        engine.dispose()
