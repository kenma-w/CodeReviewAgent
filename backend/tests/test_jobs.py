"""Transactional outbox, duplicate deliveries and lease tests on disposable PostgreSQL."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.models import OutboxEvent, ReviewRun, ReviewStatus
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
