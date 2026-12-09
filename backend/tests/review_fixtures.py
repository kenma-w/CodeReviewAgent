"""Synthetic code as data only; never import or execute the submitted example."""

from typing import Any

from app.schemas.github import GitHubFile, GitHubPullRequest

SOURCE = "def average(numbers):\n    return sum(numbers) / len(numbers)\n"
PATCH = "@@ -0,0 +1,2 @@\n+def average(numbers):\n+    return sum(numbers) / len(numbers)"
ACCOUNT = {"id": 1, "login": "octocat", "type": "User"}
REPOSITORY = {"id": 3, "name": "example", "owner": ACCOUNT, "private": True}
INSTALLATION = {"id": 2, "account": ACCOUNT, "suspended_at": None}
FINDING: dict[str, Any] = {
    "file_path": "average.py",
    "line_start": 2,
    "line_end": 2,
    "side": "RIGHT",
    "severity": "medium",
    "category": "correctness",
    "title": "Empty input divides by zero",
    "explanation": "An empty numbers list makes len(numbers) zero and raises ZeroDivisionError.",
    "recommendation": "Handle an empty list before dividing.",
    "confidence": 0.95,
}


def file_data(**updates: Any) -> GitHubFile:
    return GitHubFile.model_validate(
        {
            "filename": "average.py",
            "status": "added",
            "additions": 2,
            "deletions": 0,
            "patch": PATCH,
            **updates,
        }
    )


def pr_data(**updates: Any) -> GitHubPullRequest:
    return GitHubPullRequest.model_validate(
        {
            "number": 1,
            "title": "Add average helper",
            "body": "A seeded fixture defect",
            "state": "open",
            "draft": False,
            "head": {"sha": "a" * 40},
            "base": {"sha": "b" * 40},
            "user": ACCOUNT,
            "changed_files": 1,
            **updates,
        }
    )
