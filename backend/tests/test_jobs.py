"""Transactional outbox, duplicate deliveries and lease tests on disposable PostgreSQL."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.models import (
    OutboxEvent,
    PublicationAttempt,
    PullRequest,
    Repository,
    ReviewRun,
    ReviewStatus,
)
from app.tasks.dispatcher import dispatch, reconcile
from app.tasks.worker import claim
from tests.test_auth_integration import MockGitHub, api, login

pytestmark = pytest.mark.postgres


def queue(client: TestClient) -> str:
    login(client)
    return str(client.get("/api/v1/repositories").json()[0]["id"])


def test_manual_review_is_durable_and_claims_only_once(
    postgres_url: URL, monkeypatch: pytest.MonkeyPatch
) -> None:
    with api(postgres_url) as (client, github):
        original = github.__class__.__call__

        def handler(self: MockGitHub, request: httpx.Request) -> httpx.Response:
            from tests.review_fixtures import pr_data

            if request.url.path == "/repos/octocat/example/pulls/1":
                return httpx.Response(200, json=pr_data().model_dump())
            return original(self, request)

        monkeypatch.setattr(github.__class__, "__call__", handler)
        repo_id = queue(client)
        csrf = client.get("/api/v1/me").json()["csrf_token"]
        response = client.post(
            f"/api/v1/repositories/{repo_id}/pull-requests/1/reviews",
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 202, response.text
        import uuid

        identifier = uuid.UUID(response.json()["id"])
        engine = create_engine(postgres_url)
        try:
            with Session(engine) as db:
                assert (
                    db.scalar(select(OutboxEvent).where(OutboxEvent.run_id == identifier))
                    is not None
                )
            first = claim(identifier, engine)
            assert first is not None and claim(identifier, engine) is None
            with Session(engine) as db, db.begin():
                original_run = db.get(ReviewRun, identifier)
                assert original_run
                additional = [
                    ReviewRun(
                        pull_request_id=original_run.pull_request_id,
                        head_sha=original_run.head_sha,
                        base_sha=original_run.base_sha,
                        config_version=original_run.config_version,
                        prompt_version="graph-v1",
                        model="fake",
                        attempt=n,
                    )
                    for n in (2, 3)
                ]
                db.add_all(additional)
                db.flush()
                second_id, third_id = additional[0].id, additional[1].id
            assert claim(second_id, engine) is not None
            assert claim(third_id, engine) is None  # Global capacity is two, across deliveries.
            with Session(engine) as db, db.begin():
                row = db.get(ReviewRun, identifier)
                assert row
                row.heartbeat_at = datetime.now(UTC) - timedelta(minutes=10)
                for event in db.scalars(select(OutboxEvent)):
                    event.sent_at = datetime.now(UTC)
            monkeypatch.setattr("app.tasks.dispatcher.engine_for_worker", lambda: engine)
            reconcile()
            reconcile()
            with Session(engine) as db:
                row = db.get(ReviewRun, identifier)
                assert row and row.status == ReviewStatus.QUEUED and row.worker_token is None
                pending = db.scalars(select(OutboxEvent).where(OutboxEvent.sent_at.is_(None))).all()
                assert len(pending) == 1
            from tests.test_health import _make_test_settings

            monkeypatch.setattr("app.tasks.dispatcher.load_settings", _make_test_settings)
            monkeypatch.setattr(
                "app.tasks.dispatcher.celery_app.send_task",
                Mock(side_effect=OSError("broker down")),
            )
            dispatch()
            with Session(engine) as db:
                pending = db.scalars(select(OutboxEvent).where(OutboxEvent.sent_at.is_(None))).all()
                assert len(pending) == 1 and pending[0].attempts == 1
        finally:
            engine.dispose()


@pytest.mark.parametrize("state", ["queued", "preparing", "publishing", "reconciling"])
@pytest.mark.parametrize("exhausted", [False, True])
def test_publication_recovery_is_bounded_and_preserves_uncertainty(
    postgres_url: URL,
    monkeypatch: pytest.MonkeyPatch,
    state: str,
    exhausted: bool,
) -> None:
    import uuid

    with api(postgres_url) as (client, _):
        queue(client)
        engine = create_engine(postgres_url)
        old = datetime.now(UTC) - timedelta(minutes=10)
        try:
            with Session(engine) as db, db.begin():
                repo = db.scalars(select(Repository)).one()
                pr = PullRequest(
                    repository_id=repo.id,
                    number=1,
                    title="Example",
                    head_sha="a" * 40,
                    base_sha="b" * 40,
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
                )
                db.add(review)
                db.flush()
                identifier = review.id
                db.add(
                    PublicationAttempt(
                        run_id=identifier,
                        marker=f"<!-- code-review-agent:{identifier} -->",
                        status=state,
                        worker_token=uuid.uuid4(),
                        lease_expires_at=old,
                        updated_at=old,
                        recovery_count=3 if exhausted else 0,
                    )
                )
                db.add(OutboxEvent(run_id=identifier, kind="publish", sent_at=old))
            monkeypatch.setattr("app.tasks.dispatcher.engine_for_worker", lambda: engine)
            reconcile()
            reconcile()
            with Session(engine) as db:
                publication = db.scalars(select(PublicationAttempt)).one()
                pending = db.scalars(select(OutboxEvent).where(OutboxEvent.sent_at.is_(None))).all()
                assert publication.worker_token is None
                assert len(pending) == (0 if exhausted else 1)
                if exhausted:
                    assert publication.status == (
                        "uncertain" if state in {"publishing", "reconciling"} else "failed"
                    )
                else:
                    assert publication.status == state and publication.recovery_count == 1
            if not exhausted:
                csrf = client.get("/api/v1/me").json()["csrf_token"]
                response = client.post(
                    f"/api/v1/reviews/{identifier}/publish", headers={"X-CSRF-Token": csrf}
                )
                assert response.status_code == 202
                assert response.json()["status"] == (
                    "reconciling" if state in {"publishing", "reconciling"} else "queued"
                )
                with Session(engine) as db:
                    assert (
                        len(
                            db.scalars(
                                select(OutboxEvent).where(OutboxEvent.sent_at.is_(None))
                            ).all()
                        )
                        == 1
                    )
        finally:
            engine.dispose()
