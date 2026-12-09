"""Signed deliveries and settings create one durable automatic run per commit/config."""

import json
from datetime import UTC, datetime
from typing import cast

import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.models import OutboxEvent, ReviewRun, ReviewStatus, WebhookEvent
from tests.review_fixtures import INSTALLATION, REPOSITORY, pr_data
from tests.test_auth_integration import api, login
from tests.test_webhooks import SECRET, headers
from tests.test_webhooks import URL as WEBHOOK_URL

pytestmark = pytest.mark.postgres


def test_duplicate_deliveries_and_new_heads_are_safe(postgres_url: URL) -> None:
    with api(postgres_url) as (client, _):
        cast(FastAPI, client.app).state.settings.github_webhook_secret = SECRET
        login(client)
        repo_id = client.get("/api/v1/repositories").json()[0]["id"]
        csrf = client.get("/api/v1/me").json()["csrf_token"]
        prefs = {
            "auto_review": True,
            "publish": False,
            "ignored_paths": ["dist/**"],
            "severity_threshold": "medium",
        }
        response = client.patch(
            f"/api/v1/repositories/{repo_id}/settings", json=prefs, headers={"X-CSRF-Token": csrf}
        )
        assert response.status_code == 200

        def event(
            sha: str, reuse: dict[str, str] | None = None, *, draft: bool = False
        ) -> dict[str, str]:
            body = json.dumps(
                {
                    "action": "converted_to_draft" if draft else "synchronize",
                    "installation": INSTALLATION,
                    "repository": REPOSITORY,
                    "pull_request": pr_data(head={"sha": sha}, draft=draft).model_dump(),
                }
            ).encode()
            signed = reuse or headers(body, "pull_request")
            result = client.post(WEBHOOK_URL, content=body, headers=signed)
            assert result.status_code == 200, result.text
            return signed

        signed = event("a" * 40)
        event("a" * 40, signed)
        event("a" * 40)
        engine = create_engine(postgres_url)
        try:
            with Session(engine) as db, db.begin():
                runs = db.scalars(select(ReviewRun)).all()
                assert len(runs) == 1
                assert len(db.scalars(select(OutboxEvent)).all()) == 1
                assert len(db.scalars(select(WebhookEvent)).all()) == 2
                runs[0].status = ReviewStatus.RUNNING
                runs[0].heartbeat_at = datetime.now(UTC)
                snapshot = dict(runs[0].config_snapshot)
            event("c" * 40)
            with Session(engine) as db:
                runs = db.scalars(select(ReviewRun).order_by(ReviewRun.created_at)).all()
                assert len(runs) == 2 and runs[0].status == ReviewStatus.SUPERSEDED
                assert runs[1].status == ReviewStatus.QUEUED
                assert runs[0].config_snapshot == snapshot
            event("c" * 40, draft=True)
            with Session(engine) as db:
                assert all(
                    v.status == ReviewStatus.SUPERSEDED for v in db.scalars(select(ReviewRun))
                )
            body = json.dumps({"action": "deleted", "installation": INSTALLATION}).encode()
            response = client.post(WEBHOOK_URL, content=body, headers=headers(body, "installation"))
            assert response.status_code == 200
            assert client.get(f"/api/v1/repositories/{repo_id}/pull-requests").status_code == 404
        finally:
            engine.dispose()
