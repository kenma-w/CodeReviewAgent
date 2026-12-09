"""Build bounded, labelled context from an exact-commit file and its diff."""

import json

from app.core.errors import AppError
from app.schemas.github import GitHubPullRequest
from app.services.diffs import NormalizedFile


def context_side(file: NormalizedFile) -> str:
    return "LEFT" if file.status == "removed" or not file.changed["RIGHT"] else "RIGHT"


def build_context(file: NormalizedFile, content: str, pr: GitHubPullRequest, max_bytes: int) -> str:
    side = context_side(file)
    source_lines = content.splitlines()
    changed = file.changed[side]
    if not changed or any(line > len(source_lines) for line in file.lines[side]):
        raise AppError("Diff and commit content do not match.", code="incomplete_content")
    wanted: set[int] = set()
    for line in changed:
        wanted.update(range(max(1, line - 5), min(len(source_lines), line + 5) + 1))
    payload = {
        "file_path": file.path,
        "status": file.status,
        "previous_path": file.previous_path,
        "head_sha": pr.head.sha,
        "base_sha": pr.base.sha,
        "diff": file.patch,
        "context_side": side,
        "context": [{"line": i, "text": source_lines[i - 1]} for i in sorted(wanted)],
        "pull_request": {"title": pr.title[:300], "description": (pr.body or "")[:4000]},
    }
    text = json.dumps(payload, ensure_ascii=False)
    if len(text.encode()) > max_bytes:
        raise AppError("File context exceeds the review budget.", code="context_limit")
    return text
