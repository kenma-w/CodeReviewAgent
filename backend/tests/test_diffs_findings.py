"""Diff location and schema regressions, including rename, deletion and truncated coverage."""

import pytest
from pydantic import ValidationError

from app.core.errors import AppError
from app.schemas.findings import FileAnalysis, Finding, validate_locations
from app.services.context import build_context, context_side
from app.services.diffs import normalize_file, normalize_files, validate_path
from tests.review_fixtures import FINDING, SOURCE, file_data, pr_data


def test_added_file_has_correct_right_lines_and_bounded_context() -> None:
    file = normalize_file(file_data())
    assert file.lines == {"LEFT": set(), "RIGHT": {1, 2}}
    assert file.changed_lines == 2
    context = build_context(file, SOURCE, pr_data(), 60000)
    assert '"line": 2' in context
    with pytest.raises(AppError, match="budget"):
        build_context(file, SOURCE, pr_data(), 10)


def test_renamed_file_retains_old_path_and_diff_sides() -> None:
    file = normalize_file(
        file_data(
            filename="new helper.py",
            previous_filename="old helper.py",
            status="renamed",
            additions=1,
            deletions=1,
            patch="@@ -1,2 +1,2 @@\n def helper():\n-    return 1\n+    return 2",
        )
    )
    assert file.skip_reason is None
    assert file.previous_path == "old helper.py"
    assert file.changed == {"LEFT": {2}, "RIGHT": {2}}


def test_removed_file_uses_left_side_and_old_commit_context() -> None:
    file = normalize_file(
        file_data(
            status="removed",
            additions=0,
            deletions=2,
            patch="@@ -1,2 +0,0 @@\n-def average(numbers):\n-    return 1",
        )
    )
    assert file.skip_reason is None
    assert file.lines == {"LEFT": {1, 2}, "RIGHT": set()}
    assert context_side(file) == "LEFT"
    analysis = FileAnalysis(
        summary="Removed helper",
        findings=[
            Finding.model_validate(
                {
                    **FINDING,
                    "side": "LEFT",
                }
            )
        ],
    )
    assert validate_locations(analysis, file).findings[0].side == "LEFT"


@pytest.mark.parametrize(
    "path",
    [
        "../secret.py",
        "/etc/secret.py",
        "a/../b.py",
        "a\\b.py",
        "C:/secret.py",
        "a\nb.py",
        "a//b.py",
        "./a.py",
    ],
)
def test_unsafe_paths_are_rejected(path: str) -> None:
    with pytest.raises(ValueError):
        validate_path(path)


@pytest.mark.parametrize(
    "updates,reason,incomplete",
    [
        ({"filename": "node_modules/lib.js"}, "ignored_path", False),
        ({"filename": "bundle.min.js"}, "ignored_path", False),
        ({"filename": "image.png", "patch": None}, "unsupported_file", False),
        ({"patch": None}, "missing_patch", True),
        ({"additions": 3}, "invalid_or_truncated_patch", True),
        ({"patch": "@@ -0,0 +1,3 @@\n+only one line"}, "invalid_or_truncated_patch", True),
        ({"additions": 0}, "no_content_changes", False),
    ],
)
def test_coverage_records_skipped_and_incomplete_files(
    updates: dict[str, object],
    reason: str,
    incomplete: bool,
) -> None:
    file = normalize_file(file_data(**updates))
    assert file.skip_reason == reason
    assert file.incomplete == incomplete


def test_ignored_paths_and_size_limits_are_enforced() -> None:
    files = normalize_files(
        [file_data(), file_data(filename="other.py")], max_files=1, max_changed_lines=1500
    )
    assert files[1].skip_reason == "review_size_limit" and files[1].incomplete
    assert normalize_file(file_data(), ("*.py",)).skip_reason == "ignored_path"


@pytest.mark.parametrize(
    "changes",
    [
        {"line_start": 0},
        {"line_start": True},
        {"line_end": 1},
        {"line_start": "2"},
        {"line_end": 100},
        {"side": "OTHER"},
        {"severity": "urgent"},
        {"category": "style"},
        {"confidence": float("nan")},
        {"confidence": 1.1},
        {"title": " "},
        {"file_path": "../secrets.py"},
        {"unexpected": "field"},
    ],
)
def test_malformed_findings_are_rejected(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Finding.model_validate({**FINDING, **changes})


@pytest.mark.parametrize(
    "changes", [{"file_path": "other.py"}, {"line_start": 3, "line_end": 3}, {"side": "LEFT"}]
)
def test_nonexistent_locations_are_rejected(changes: dict[str, object]) -> None:
    analysis = FileAnalysis.model_validate(
        {"summary": "Example", "findings": [{**FINDING, **changes}]}
    )
    with pytest.raises(ValueError, match="changed location"):
        validate_locations(analysis, normalize_file(file_data()))


def test_empty_findings_and_duplicate_findings() -> None:
    file = normalize_file(file_data())
    assert validate_locations(FileAnalysis(summary="No issues", findings=[]), file).findings == []
    analysis = FileAnalysis.model_validate({"summary": "Example", "findings": [FINDING, FINDING]})
    assert len(validate_locations(analysis, file).findings) == 1
