"""Run the actual worker and database persistence with integrations replaced by fakes."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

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
from app.tasks.worker import claim, execute
from tests.review_fixtures import FINDING
from tests.test_github import run
from tests.test_workflow import runtime

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize("resume", [False, True])
def test_worker_saves_results_and_resumes_without_reanalysing_completed_files(
    postgres_url: URL,
    monkeypatch: pytest.MonkeyPatch,
    resume: bool,
) -> None:
    engine = create_engine(postgres_url)
    rt, github, provider = runtime()
    rt.settings.database_url = postgres_url.render_as_string(hide_password=False)
    rt.settings.anthropic_api_key = SecretStr("fake-test-key")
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
            repository_id=repo.id,
            number=1,
            title="Example",
            head_sha=rt.head_sha,
            base_sha=rt.base_sha,
        )
        db.add(pr)
        db.flush()
        review = ReviewRun(
            pull_request_id=pr.id,
            head_sha=pr.head_sha,
            base_sha=pr.base_sha,
            model="fake",
            config_version="1",
            prompt_version="graph-v1",
            config_snapshot={"publish": True},
        )
        db.add(review)
        db.flush()
        identifier = review.id
        original_finding_id = None
        if resume:
            db.add(
                ReviewFile(
                    run_id=identifier,
                    path="average.py",
                    status="analysed",
                    context_lines=[{"line": 2, "text": "previous context", "side": "RIGHT"}],
                    context_expires_at=datetime.now(UTC) + timedelta(days=14),
                )
            )
            stored = StoredFinding(run_id=identifier, **FINDING)
            db.add(stored)
            db.flush()
            original_finding_id = stored.id
            review.token_usage = {"input_tokens": 100, "output_tokens": 50}
    sdk = AsyncMock()
    monkeypatch.setattr("app.tasks.worker.load_settings", lambda: rt.settings)
    monkeypatch.setattr("app.tasks.worker.GitHubClient", Mock(return_value=github))
    monkeypatch.setattr("app.tasks.worker.ClaudeClient", Mock(return_value=provider))
    monkeypatch.setattr("app.tasks.worker.anthropic.AsyncAnthropic", Mock(return_value=sdk))
    try:
        lease = claim(identifier, engine)
        assert lease
        run(execute(identifier, lease, engine))
        assert provider.analyse.await_count == (0 if resume else 1)
        with Session(engine) as db:
            saved = db.get(ReviewRun, identifier)
            assert saved and saved.status == ReviewStatus.COMPLETED and saved.worker_token is None
            assert saved.token_usage["input_tokens"] == 100
            assert saved.coverage["analysed"] == 1
            assert len(db.scalars(select(StoredFinding)).all()) == 1
            if resume:
                assert db.scalars(select(StoredFinding)).one().id == original_finding_id
            assert db.scalars(select(ReviewFile)).one().context_lines
            assert db.scalars(select(PublicationAttempt)).one().status == "queued"
            assert db.scalars(select(OutboxEvent)).one().kind == "publish"
    finally:
        engine.dispose()
