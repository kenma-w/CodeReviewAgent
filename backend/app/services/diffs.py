"""Normalize GitHub patches without executing or checking out submitted code."""

import fnmatch
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from unidiff.errors import UnidiffParseError
from unidiff.patch import PatchSet

from app.schemas.github import GitHubFile

SUPPORTED_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
IGNORED_PARTS = {
    "node_modules",
    "vendor",
    "dist",
    "build",
    "__pycache__",
    ".git",
    ".venv",
    "coverage",
    "generated",
    "__generated__",
}


def validate_path(value: str) -> str:
    parts = value.split("/")
    if (
        not value
        or value.startswith("/")
        or "\\" in value
        or ":" in value
        or any(p in {"", ".", ".."} for p in parts)
        or any(ord(c) < 32 or ord(c) == 127 for c in value)
    ):
        raise ValueError("Invalid repository-relative file path")
    return value


@dataclass
class NormalizedFile:
    path: str
    status: str
    previous_path: str | None = None
    patch: str = field(default="", repr=False)
    lines: dict[str, set[int]] = field(default_factory=lambda: {"LEFT": set(), "RIGHT": set()})
    changed: dict[str, set[int]] = field(default_factory=lambda: {"LEFT": set(), "RIGHT": set()})
    skip_reason: str | None = None
    incomplete: bool = False

    @property
    def changed_lines(self) -> int:
        return sum(len(v) for v in self.changed.values())


def normalize_file(item: GitHubFile, ignored_paths: tuple[str, ...] = ()) -> NormalizedFile:
    file = NormalizedFile(item.filename, item.status, item.previous_filename)
    try:
        validate_path(item.filename)
        if item.previous_filename:
            validate_path(item.previous_filename)
    except ValueError:
        file.skip_reason, file.incomplete = "invalid_path", True
        return file
    path = PurePosixPath(item.filename)
    if (
        any(part.lower() in IGNORED_PARTS for part in path.parts)
        or any(fnmatch.fnmatchcase(item.filename, pattern) for pattern in ignored_paths)
        or path.name.endswith((".min.js", ".min.ts", ".generated.js", ".generated.ts"))
    ):
        file.skip_reason = "ignored_path"
        return file
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        file.skip_reason = "unsupported_file"
        return file
    if item.additions + item.deletions == 0:
        file.skip_reason = "no_content_changes"
        return file
    if not item.patch:
        file.skip_reason, file.incomplete = "missing_patch", True
        return file
    if len(item.patch.encode()) > 200000:
        file.skip_reason, file.incomplete = "patch_too_large", True
        return file
    source = (
        "/dev/null" if item.status == "added" else "a/" + (item.previous_filename or item.filename)
    )
    target = "/dev/null" if item.status == "removed" else "b/" + item.filename
    try:
        parsed = PatchSet(f"--- {source}\n+++ {target}\n{item.patch}\n")
        if len(parsed) != 1 or not parsed[0]:
            raise ValueError
        if parsed[0].added != item.additions or parsed[0].removed != item.deletions:
            raise ValueError
        for hunk in parsed[0]:
            for line in hunk:
                if line.source_line_no is not None:
                    file.lines["LEFT"].add(line.source_line_no)
                    if line.is_removed:
                        file.changed["LEFT"].add(line.source_line_no)
                if line.target_line_no is not None:
                    file.lines["RIGHT"].add(line.target_line_no)
                    if line.is_added:
                        file.changed["RIGHT"].add(line.target_line_no)
        file.patch = item.patch
    except (UnidiffParseError, ValueError, IndexError):
        file.skip_reason, file.incomplete = "invalid_or_truncated_patch", True
    return file


def normalize_files(
    items: list[GitHubFile],
    *,
    max_files: int,
    max_changed_lines: int,
    ignored_paths: tuple[str, ...] = (),
) -> list[NormalizedFile]:
    files = [normalize_file(v, ignored_paths) for v in items]
    count = lines = 0
    for file in files:
        if file.skip_reason:
            continue
        if count >= max_files or lines + file.changed_lines > max_changed_lines:
            file.skip_reason, file.incomplete = "review_size_limit", True
            continue
        count += 1
        lines += file.changed_lines
    return files
