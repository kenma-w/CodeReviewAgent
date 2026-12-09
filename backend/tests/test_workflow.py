"""Exercise the real graph with fake integrations; zero provider/network requests."""

import json
from typing import Any
from unittest.mock import AsyncMock

import pytest

from app.integrations.claude import ClaudeResult
from app.integrations.github import GitHubClient
from app.schemas.findings import FileAnalysis
from app.workflows.review_graph import ReviewRuntime, build_review_graph
from tests.review_fixtures import FINDING, SOURCE, file_data, pr_data
from tests.test_github import run
from tests.test_health import _make_test_settings


def runtime() -> tuple[ReviewRuntime, Any, Any]:
    github = AsyncMock(spec=GitHubClient)
    github.installation_token.return_value = "installation-token"
    github.pull_request.return_value = pr_data()
    github.changed_files.return_value = [file_data()]
    github.file_content.return_value = SOURCE
    provider = AsyncMock()
    provider.analyse.return_value = ClaudeResult(
        usage={"input_tokens": 100, "output_tokens": 50},
        analysis=FileAnalysis.model_validate(
            {"summary": "Empty input fails", "findings": [FINDING]}
        ),
    )
    return (
        ReviewRuntime(
            _make_test_settings(),
            github,
            provider,
            "octocat",
            "example",
            1,
            2,
            "a" * 40,
            "b" * 40,
            {},
        ),
        github,
        provider,
    )


@pytest.mark.parametrize(
    "mode,status,calls",
    [
        ("supported", "completed", 1),
        ("disabled", "skipped", 0),
        ("draft", "skipped", 0),
        ("unsupported", "skipped", 0),
        ("invalid", "failed", 2),
        ("retry", "completed", 2),
        ("superseded", "superseded", 0),
        ("budget", "skipped", 0),
    ],
)
def test_graph_routes_and_fixed_retry_limit(mode: str, status: str, calls: int) -> None:
    rt, github, provider = runtime()
    if mode == "disabled":
        rt.settings.claude_api_enabled = False
    if mode == "draft":
        github.pull_request.return_value = pr_data(draft=True)
    if mode == "unsupported":
        github.changed_files.return_value = [file_data(filename="notes.md")]
    if mode == "superseded":
        github.pull_request.return_value = pr_data(head={"sha": "c" * 40})
    if mode == "budget":
        rt.settings.review_max_input_tokens = 1000
    invalid = ClaudeResult(usage={"input_tokens": 10}, error="claude_invalid_output")
    if mode == "invalid":
        provider.analyse.return_value = invalid
    if mode == "retry":
        provider.analyse.side_effect = [invalid, provider.analyse.return_value]

    async def scenario() -> None:
        result = await build_review_graph(rt).ainvoke({}, {"recursion_limit": 60})
        assert result["status"] == status
        assert provider.analyse.await_count == calls
        if mode == "disabled":
            github.installation_token.assert_not_awaited()
        if mode == "retry":
            assert result["usage"]["input_tokens"] == 110

    run(scenario())


def test_multiple_files_checkpoint_each_result() -> None:
    rt, github, provider = runtime()
    github.changed_files.return_value = [file_data(), file_data(filename="other.py")]
    github.pull_request.return_value = pr_data(changed_files=2)
    checkpoint = AsyncMock()
    rt.on_result = checkpoint

    async def analyse(context: str) -> ClaudeResult:
        path = json.loads(context)["file_path"]
        return ClaudeResult(
            usage={"input_tokens": 100},
            analysis=FileAnalysis.model_validate(
                {
                    "summary": "Example",
                    "findings": [{**FINDING, "file_path": path}],
                }
            ),
        )

    provider.analyse.side_effect = analyse

    async def scenario() -> None:
        result = await build_review_graph(rt).ainvoke({}, {"recursion_limit": 60})
        assert result["status"] == "completed"
        assert len(result["analyses"]) == 2
        assert checkpoint.await_count == 2

    run(scenario())
