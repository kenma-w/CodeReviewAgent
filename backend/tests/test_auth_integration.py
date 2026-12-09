"""Real PostgreSQL auth/access tests with all GitHub requests mocked."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, select, update
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.api.dependencies import SESSION_COOKIE
from app.integrations.github import GitHubClient
from app.main import create_app
from app.models import LoginState, PullRequest, Repository, ReviewRun, StoredFinding, UserSession
from tests.review_fixtures import ACCOUNT, FINDING, INSTALLATION, REPOSITORY, pr_data
from tests.test_health import _make_test_settings

pytestmark = pytest.mark.postgres


class MockGitHub:
    def __init__(self) -> None:
        self.revoked = False
        self.account: dict[str, Any] = dict(ACCOUNT)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/login/oauth/access_token":
            assert b"code_verifier=" in request.content
            return httpx.Response(200, json={"access_token": "user-token", "expires_in": 3600})
        if path == "/user":
            return httpx.Response(200, json=self.account)
        if path == "/user/installations":
            # The second installation must never become accessible to this personal owner.
            other = {"id": 200, "account": {"id": 99, "login": "someone-else", "type": "User"}}
            return httpx.Response(
                200, json={"installations": [] if self.revoked else [INSTALLATION, other]}
            )
        if path == "/user/installations/2/repositories":
            return httpx.Response(200, json={"repositories": [REPOSITORY]})
        if path == "/repositories/3":
            return httpx.Response(200, json=REPOSITORY)
        if path == "/repos/octocat/example/pulls":
            return httpx.Response(200, json=[pr_data().model_dump()])
        raise AssertionError(f"Unexpected mocked GitHub path: {path}")


@contextmanager
def api(url: URL, *, browser_origin: str | None = None) -> Iterator[tuple[TestClient, MockGitHub]]:
    settings = _make_test_settings()
    settings.database_url = url.render_as_string(hide_password=False)
    settings.github_client_id = "test-client"
    settings.github_client_secret = SecretStr("test-client-secret")
    if browser_origin:
        settings.frontend_url = settings.public_api_url = browser_origin
    handler = MockGitHub()
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(settings)
    with TestClient(app, base_url=browser_origin or "http://testserver") as client:
        github = GitHubClient(settings, http)
        # The PR list must use installation authentication, separate from the dashboard user token.
        import time

        github._installation_tokens[2] = ("installation-token", time.time() + 3600)
        app.state.github = github
        try:
            yield client, handler
        finally:
            assert client.portal is not None
            client.portal.call(http.aclose)


def begin(client: TestClient) -> str:
    response = client.get("/api/v1/auth/github/start", follow_redirects=False)
    assert response.status_code == 302
    params = parse_qs(urlsplit(response.headers["location"]).query)
    assert params["code_challenge_method"] == ["S256"]
    return params["state"][0]


def login(client: TestClient) -> str:
    state = begin(client)
    response = client.get(
        "/api/v1/auth/github/callback",
        params={"state": state, "code": "test-code"},
        follow_redirects=False,
    )
    assert response.status_code == 302, response.text
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "user-token" not in cookie
    return state


def test_https_proxy_login_keeps_host_only_cookies_and_csrf(postgres_url: URL) -> None:
    origin = "https://review.vercel.app"
    with api(postgres_url, browser_origin=origin) as (client, _):
        start = client.get("/api/v1/auth/github/start", follow_redirects=False)
        query = parse_qs(urlsplit(start.headers["location"]).query)
        assert query["redirect_uri"] == [origin + "/api/v1/auth/github/callback"]
        assert "Secure" in start.headers["set-cookie"]
        assert "Domain=" not in start.headers["set-cookie"]
        callback = client.get(
            "/api/v1/auth/github/callback",
            params={"state": query["state"][0], "code": "test-code"},
            follow_redirects=False,
        )
        assert callback.status_code == 302
        assert callback.headers["location"] == origin
        cookie = callback.headers.get_list("set-cookie")[0]
        assert all(flag in cookie for flag in ("Secure", "HttpOnly", "SameSite=lax"))
        assert "Domain=" not in cookie
        current = client.get("/api/v1/me")
        assert current.status_code == 200
        csrf = current.json()["csrf_token"]
        assert client.post(
            "/api/v1/auth/logout",
            headers={"Origin": "https://other.vercel.app", "X-CSRF-Token": csrf},
        ).status_code == 403
        assert client.post(
            "/api/v1/auth/logout", headers={"Origin": origin, "X-CSRF-Token": csrf}
        ).status_code == 204
        assert client.get("/api/v1/me").status_code == 401


def test_login_state_csrf_logout_and_encrypted_sessions(postgres_url: URL) -> None:
    with api(postgres_url) as (client, _):
        state = begin(client)
        mismatch = client.get(
            "/api/v1/auth/github/callback", params={"state": "wrong", "code": "code"}
        )
        assert mismatch.status_code == 400
        wrong_browser = client.get(
            "/api/v1/auth/github/callback",
            params={"state": state, "code": "code"},
            headers={"Cookie": "cra_oauth=another-browser"},
        )
        assert wrong_browser.status_code == 400
        callback = client.get(
            "/api/v1/auth/github/callback",
            params={"state": state, "code": "code"},
            follow_redirects=False,
        )
        assert callback.status_code == 302
        response = client.get("/api/v1/me")
        assert response.status_code == 200
        identity = response.json()
        assert identity["username"] == "octocat" and "github_token" not in identity
        assert response.headers["cache-control"] == "no-store"
        engine = create_engine(postgres_url)
        try:
            with Session(engine) as db:
                session = db.scalars(select(UserSession)).one()
                assert session.token_hash != client.cookies.get(SESSION_COOKIE)
                assert session.github_token_encrypted != "user-token"
                assert "user-token" not in session.github_token_encrypted
        finally:
            engine.dispose()
        replay = client.get("/api/v1/auth/github/callback", params={"state": state, "code": "code"})
        assert replay.status_code == 400
        assert client.post("/api/v1/auth/logout").status_code == 403
        assert (
            client.post(
                "/api/v1/auth/logout",
                headers={"X-CSRF-Token": identity["csrf_token"], "Origin": "https://evil.test"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/auth/logout",
                headers={"X-CSRF-Token": identity["csrf_token"], "Origin": "http://localhost:5173"},
            ).status_code
            == 204
        )
        assert client.get("/api/v1/me").status_code == 401


def test_expired_states_and_sessions_are_rejected(postgres_url: URL) -> None:
    with api(postgres_url) as (client, _):
        state = begin(client)
        engine = create_engine(postgres_url)
        try:
            with engine.begin() as connection:
                connection.execute(
                    update(LoginState).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
                )
            response = client.get(
                "/api/v1/auth/github/callback", params={"state": state, "code": "code"}
            )
            assert response.status_code == 400
            login(client)
            with engine.begin() as connection:
                connection.execute(
                    update(UserSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
                )
            assert client.get("/api/v1/me").status_code == 401
        finally:
            engine.dispose()


def test_verified_access_excludes_other_installations_and_rejects_revocation(
    postgres_url: URL,
) -> None:
    with api(postgres_url) as (client, github):
        assert client.get("/api/v1/repositories").status_code == 401
        login(client)
        installations = client.get("/api/v1/installations").json()
        assert [v["github_installation_id"] for v in installations] == [2]
        repositories = client.get("/api/v1/repositories").json()
        assert len(repositories) == 1
        repo_id = repositories[0]["id"]
        response = client.get(f"/api/v1/repositories/{repo_id}/pull-requests")
        assert response.status_code == 200
        assert response.json()[0]["number"] == 1
        engine = create_engine(postgres_url)
        try:
            with Session(engine) as db, db.begin():
                repository = db.scalars(select(Repository)).one()
                pr = PullRequest(
                    repository_id=repository.id,
                    number=1,
                    title="Private PR",
                    head_sha="a" * 40,
                    base_sha="b" * 40,
                )
                db.add(pr)
                db.flush()
                saved_run = ReviewRun(
                    pull_request_id=pr.id,
                    head_sha=pr.head_sha,
                    base_sha=pr.base_sha,
                    config_version="1",
                    prompt_version="1",
                    model="test-model",
                    summary="Private findings",
                )
                db.add(saved_run)
                db.flush()
                run_id = saved_run.id
                db.add(StoredFinding(run_id=run_id, **FINDING))
        finally:
            engine.dispose()
        assert client.get(f"/api/v1/reviews/{run_id}").status_code == 200
        result = client.get(f"/api/v1/reviews/{run_id}/findings").json()[0]
        assert result["file_path"] == "average.py" and result["feedback"] is None
        csrf = client.get("/api/v1/me").json()["csrf_token"]
        feedback = client.post(
            f"/api/v1/findings/{result['id']}/feedback",
            json={"verdict": "helpful"},
            headers={"X-CSRF-Token": csrf},
        )
        assert feedback.status_code == 200
        assert client.get(f"/api/v1/reviews/{run_id}/findings").json()[0]["feedback"] == "helpful"
        assert client.get(f"/api/v1/reviews/{run_id}/findings?severity=critical").json() == []
        assert client.get(f"/api/v1/reviews/{run_id}/findings?category=security").json() == []
        assert client.get(f"/api/v1/reviews/{run_id}/findings?severity=invalid").status_code == 422
        assert client.get(f"/api/v1/repositories/{uuid.uuid4()}/pull-requests").status_code == 404
        # A second signed-in user cannot read a locally known private repository UUID.
        github.account = {"id": 99, "login": "someone-else", "type": "User"}
        login(client)
        assert client.get(f"/api/v1/repositories/{repo_id}/pull-requests").status_code == 404
        assert client.get(f"/api/v1/reviews/{run_id}").status_code == 404
        assert client.get(f"/api/v1/reviews/{run_id}/findings").status_code == 404
        github.account = dict(ACCOUNT)
        login(client)
        github.revoked = True
        assert client.get(f"/api/v1/repositories/{repo_id}/pull-requests").status_code == 403
        assert client.get(f"/api/v1/reviews/{run_id}").status_code == 403
