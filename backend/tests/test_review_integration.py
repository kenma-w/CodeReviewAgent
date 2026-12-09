"""Seeded defect -> real SDK mock -> validated finding -> PostgreSQL persistence."""

import base64
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import anthropic
import httpx
import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.engine import URL

from app.db.session import create_async_db_engine, create_async_session_factory
from app.integrations.claude import ClaudeClient
from app.integrations.github import GitHubClient
from app.models import ReviewFile, ReviewRun, ReviewStatus, StoredFinding
from app.services.review_one import review_one
from tests.review_fixtures import FINDING, INSTALLATION, REPOSITORY, SOURCE, file_data, pr_data
from tests.test_claude import message
from tests.test_github import run
from tests.test_health import _make_test_settings

pytestmark = pytest.mark.postgres


def review_transport(
    *,
    extra_file: bool = False,
    invalid_location: bool = False,
    supersede: bool = False,
    draft: bool = False,
    empty: bool = False,
) -> Callable[[httpx.Request], httpx.Response]:
    snapshots = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal snapshots
        if request.url.host == "api.anthropic.com":
            findings: list[dict[str, Any]] = (
                []
                if empty
                else [
                    {
                        **FINDING,
                        **({"line_start": 999, "line_end": 999} if invalid_location else {}),
                    }
                ]
            )
            return httpx.Response(
                200,
                json=message(json.dumps({"summary": "Single-file review", "findings": findings})),
            )
        path = request.url.path
        if path.endswith("/installation"):
            return httpx.Response(200, json=INSTALLATION)
        if path == "/repos/octocat/example":
            return httpx.Response(200, json=REPOSITORY)
        if path == "/repos/octocat/example/pulls/1":
            snapshots += 1
            sha = "c" * 40 if supersede and snapshots >= 3 else "a" * 40
            return httpx.Response(
                200,
                json=pr_data(
                    head={"sha": sha}, draft=draft, changed_files=2 if extra_file else 1
                ).model_dump(),
            )
        if path.endswith("/files"):
            files = [file_data().model_dump()]
            if extra_file:
                files.append(file_data(filename="other.py").model_dump())
            return httpx.Response(200, json=files)
        if path.endswith("/contents/average.py"):
            assert request.url.params["ref"] == "a" * 40
            return httpx.Response(
                200,
                json={
                    "type": "file",
                    "encoding": "base64",
                    "size": len(SOURCE),
                    "content": base64.b64encode(SOURCE.encode()).decode(),
                },
            )
        raise AssertionError(f"Unexpected mock path: {path}")

    return handler


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("normal", ReviewStatus.COMPLETED),
        ("partial", ReviewStatus.PARTIAL),
        ("invalid", ReviewStatus.FAILED),
        ("superseded", ReviewStatus.SUPERSEDED),
        ("draft", ReviewStatus.SKIPPED),
        ("empty", ReviewStatus.COMPLETED),
    ],
)
def test_single_file_review_persists_only_valid_findings(
    postgres_url: URL,
    mode: str,
    expected: ReviewStatus,
) -> None:
    async def scenario() -> None:
        settings = _make_test_settings()
        settings.database_url = postgres_url.render_as_string(hide_password=False)
        engine = create_async_db_engine(settings.database_url)
        transport = httpx.MockTransport(
            review_transport(
                extra_file=mode == "partial",
                invalid_location=mode == "invalid",
                supersede=mode == "superseded",
                draft=mode == "draft",
                empty=mode == "empty",
            )
        )
        try:
            async with httpx.AsyncClient(transport=transport) as http:
                github = GitHubClient(settings, http)
                github.app_token = lambda: "app-jwt"  # type: ignore[method-assign]
                github._installation_tokens[2] = (
                    "installation-token",
                    (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
                )

                def ai_handler(request: httpx2.Request) -> httpx2.Response:
                    finding_list = (
                        []
                        if mode == "empty"
                        else [
                            {
                                **FINDING,
                                **(
                                    {"line_start": 999, "line_end": 999}
                                    if mode == "invalid"
                                    else {}
                                ),
                            }
                        ]
                    )
                    return httpx2.Response(
                        200,
                        json=message(
                            json.dumps(
                                {
                                    "summary": "Single-file review",
                                    "findings": finding_list,
                                }
                            )
                        ),
                    )

                async with (
                    httpx2.AsyncClient(transport=httpx2.MockTransport(ai_handler)) as ai_http,
                    anthropic.AsyncAnthropic(
                        api_key="fake", http_client=ai_http, max_retries=0
                    ) as sdk,
                ):
                    factory = create_async_session_factory(engine)
                    async with factory() as db:
                        result = await review_one(
                            db,
                            github,
                            ClaudeClient(settings, sdk),
                            settings,
                            owner="octocat",
                            name="example",
                            number=1,
                            path="average.py",
                        )
                        review_id = result.id
                    # A fresh session proves results survive the service's session closing.
                    async with factory() as db:
                        saved = await db.get(ReviewRun, review_id)
                        assert saved is not None and saved.status == expected
                        findings = (
                            await db.scalars(
                                select(StoredFinding).where(StoredFinding.run_id == review_id)
                            )
                        ).all()
                        assert len(findings) == (0 if mode in {"invalid", "draft", "empty"} else 1)
                        if mode != "draft":
                            assert saved.token_usage["input_tokens"] == 100
                        assert saved.head_sha == "a" * 40
                        assert saved.coverage["complete"] == (expected == ReviewStatus.COMPLETED)
                        if mode == "partial":
                            files = (
                                await db.scalars(
                                    select(ReviewFile).where(ReviewFile.run_id == review_id)
                                )
                            ).all()
                            assert any(v.reason == "single_file_milestone" for v in files)
                        if mode == "invalid":
                            assert saved.error_message == "invalid_findings"
        finally:
            await engine.dispose()

    run(scenario())
