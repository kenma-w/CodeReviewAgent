"""LangGraph file loop with eligibility, context limits and one validation retry."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph

from app.core.config import Settings
from app.integrations.claude import SYSTEM_PROMPT, ClaudeResult
from app.integrations.github import GitHubClient
from app.schemas.findings import FileAnalysis, validate_locations
from app.schemas.github import GitHubPullRequest
from app.services.context import build_context, context_side
from app.services.diffs import NormalizedFile, normalize_files


class AnalysisProvider(Protocol):
    async def analyse(self, context: str) -> ClaudeResult: ...


class ReviewState(TypedDict, total=False):
    status: str
    stage: str
    snapshot: GitHubPullRequest
    files: list[NormalizedFile]
    cursor: int
    current: NormalizedFile | None
    context: str
    retry: int
    result: ClaudeResult
    analyses: dict[str, FileAnalysis]
    file_status: dict[str, tuple[str, str | None]]
    usage: dict[str, int]
    summary: str
    errors: list[str]
    incomplete: bool
    next: str
    contexts: dict[str, list[dict[str, Any]]]


@dataclass
class ReviewRuntime:
    settings: Settings
    github: GitHubClient
    provider: AnalysisProvider
    owner: str
    name: str
    number: int
    installation_id: int
    head_sha: str
    base_sha: str
    config: dict[str, Any]
    on_stage: Callable[[str], Awaitable[None]] | None = None
    on_result: (
        Callable[[str, FileAnalysis, list[dict[str, Any]], dict[str, int]], Awaitable[None]] | None
    ) = None
    previous_analyses: dict[str, FileAnalysis] = field(default_factory=dict)
    previous_usage: dict[str, int] = field(default_factory=dict)
    previous_contexts: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


def build_review_graph(runtime: ReviewRuntime) -> Any:
    token = ""

    async def stage(name: str) -> None:
        if runtime.on_stage:
            await runtime.on_stage(name)

    async def load(state: ReviewState) -> ReviewState:
        nonlocal token
        await stage("loading_snapshot")
        state.update(
            {
                "analyses": dict(runtime.previous_analyses),
                "contexts": dict(runtime.previous_contexts),
                "file_status": {path: ("analysed", None) for path in runtime.previous_analyses},
                "usage": dict(runtime.previous_usage),
                "errors": [],
                "cursor": 0,
                "incomplete": False,
            }
        )
        if not runtime.settings.claude_api_enabled:
            state.update(
                {
                    "status": "skipped",
                    "summary": "Live Claude calls are disabled.",
                    "next": "summary",
                }
            )
            return state
        token = await runtime.github.installation_token(runtime.installation_id)
        pr = await runtime.github.pull_request(runtime.owner, runtime.name, runtime.number, token)
        state["snapshot"] = pr
        if pr.head.sha != runtime.head_sha or pr.base.sha != runtime.base_sha:
            state.update(
                {"status": "superseded", "summary": "PR snapshot changed.", "next": "summary"}
            )
        elif pr.draft or pr.state != "open":
            state.update(
                {"status": "skipped", "summary": "PR is a draft or closed.", "next": "summary"}
            )
        else:
            state["next"] = "files"
        return state

    async def fetch_files(state: ReviewState) -> ReviewState:
        await stage("fetching_files")
        items = await runtime.github.changed_files(
            runtime.owner, runtime.name, runtime.number, token
        )
        state["files"] = normalize_files(
            items,
            max_files=runtime.config.get("max_files", runtime.settings.review_max_files),
            max_changed_lines=runtime.config.get(
                "max_changed_lines", runtime.settings.review_max_changed_lines
            ),
            ignored_paths=tuple(runtime.config.get("ignored_paths", [])),
        )
        state["incomplete"] = len(items) != state["snapshot"].changed_files
        for file in state["files"]:
            if file.path in state["analyses"]:
                continue
            if file.skip_reason:
                state["file_status"][file.path] = ("skipped", file.skip_reason)
                state["incomplete"] |= file.incomplete
        return state

    async def context(state: ReviewState) -> ReviewState:
        await stage("building_context")
        files = state.get("files", [])
        state["next"] = "summary"
        while state["cursor"] < len(files):
            file = files[state["cursor"]]
            state["cursor"] += 1
            if file.skip_reason or file.path in state["analyses"]:
                continue
            state.update({"current": file, "retry": 0})
            try:
                side = context_side(file)
                ref = runtime.base_sha if side == "LEFT" else runtime.head_sha
                path = (file.previous_path or file.path) if side == "LEFT" else file.path
                content = await runtime.github.file_content(
                    runtime.owner, runtime.name, path, ref, token
                )
                state["context"] = build_context(
                    file, content, state["snapshot"], runtime.settings.review_max_context_bytes
                )
                payload = json.loads(state["context"])
                state["contexts"][file.path] = [
                    {**line, "side": payload["context_side"]} for line in payload["context"]
                ]
                state["next"] = "analyse"
                break
            except Exception:
                state["file_status"][file.path] = ("failed", "context_unavailable")
                state["incomplete"] = True
        return state

    async def analyse(state: ReviewState) -> ReviewState:
        await stage("analysing_files")
        file = state["current"]
        assert file is not None
        usage = state["usage"]
        used_input = sum(
            usage.get(k, 0)
            for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        )
        # UTF-8 byte count plus overhead is a deliberately conservative token upper bound.
        reserve = len(state["context"].encode()) + len(SYSTEM_PROMPT.encode()) + 2048
        if (
            used_input + reserve > runtime.settings.review_max_input_tokens
            or usage.get("output_tokens", 0) + runtime.settings.review_max_output_tokens
            > runtime.settings.review_max_total_output_tokens
        ):
            state["file_status"][file.path] = ("skipped", "token_budget")
            state.update({"incomplete": True, "next": "context"})
            return state
        result = await runtime.provider.analyse(state["context"])
        state["result"] = result
        for key, value in result.usage.items():
            if isinstance(value, int) and not isinstance(value, bool):
                usage[key] = usage.get(key, 0) + value
        state["next"] = "validate"
        return state

    async def validate(state: ReviewState) -> ReviewState:
        await stage("validating_findings")
        file, result = state["current"], state["result"]
        assert file is not None
        error = result.error
        if result.analysis is not None:
            try:
                state["analyses"][file.path] = validate_locations(result.analysis, file)
                state["file_status"][file.path] = ("analysed", None)
                if runtime.on_result:
                    await runtime.on_result(
                        file.path,
                        state["analyses"][file.path],
                        state["contexts"].get(file.path, []),
                        state["usage"],
                    )
                state["next"] = "context"
                return state
            except ValueError:
                error = "invalid_findings"
        if state["retry"] < 1 and error in {
            "invalid_findings",
            "claude_invalid_output",
            "claude_incomplete_output",
        }:
            state["retry"] += 1
            state["next"] = "analyse"
        else:
            state["file_status"][file.path] = ("failed", error or "invalid_findings")
            state["errors"].append(error or "invalid_findings")
            state.update({"incomplete": True, "next": "context"})
            if error in {
                "claude_billing_required",
                "claude_authentication_failed",
                "claude_permission_denied",
                "claude_disabled",
                "claude_model_unavailable",
            }:
                state["next"] = "summary"
                for remaining in state.get("files", []):
                    if remaining.path not in state["file_status"]:
                        state["file_status"][remaining.path] = ("skipped", "provider_blocked")
        return state

    async def summary(state: ReviewState) -> ReviewState:
        await stage("summarising")
        if "status" not in state:
            analysed = len(state["analyses"])
            state["status"] = (
                ("partial" if state["incomplete"] else "completed")
                if analysed
                else (
                    "failed"
                    if any(v[0] == "failed" for v in state["file_status"].values())
                    else "skipped"
                )
            )
            count = sum(len(v.findings) for v in state["analyses"].values())
            state["summary"] = f"Analysed {analysed} file(s); found {count} actionable issue(s)."
            if state["incomplete"]:
                state["summary"] += " Coverage is incomplete; see skipped and failed files."
            latest = await runtime.github.pull_request(
                runtime.owner, runtime.name, runtime.number, token
            )
            if (
                latest.head.sha != runtime.head_sha
                or latest.base.sha != runtime.base_sha
                or latest.state != "open"
                or latest.draft
            ):
                state["status"] = "superseded"
        return state

    graph = StateGraph(ReviewState)
    graph.add_node("load", load)
    graph.add_node("files", fetch_files)
    graph.add_node("context", context)
    graph.add_node("analyse", analyse)
    graph.add_node("validate", validate)
    graph.add_node("summary", summary)
    graph.add_edge(START, "load")
    graph.add_conditional_edges(
        "load", lambda s: s["next"], {"files": "files", "summary": "summary"}
    )
    graph.add_edge("files", "context")
    graph.add_conditional_edges(
        "context", lambda s: s["next"], {"analyse": "analyse", "summary": "summary"}
    )
    graph.add_conditional_edges(
        "analyse", lambda s: s["next"], {"validate": "validate", "context": "context"}
    )
    graph.add_conditional_edges(
        "validate",
        lambda s: s["next"],
        {"analyse": "analyse", "context": "context", "summary": "summary"},
    )
    graph.add_edge("summary", END)
    return graph.compile()
