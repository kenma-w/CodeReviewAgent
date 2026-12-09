"""Repository operations require both a local grant and fresh GitHub user access."""

import uuid
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Request, Response

from app.api.dependencies import Authenticated, Database, github_for
from app.schemas.github import GitHubPullRequest
from app.services.access import require_repository

router = APIRouter(prefix="/repositories", tags=["repositories"])


@router.get("/{repository_id}/pull-requests")
async def pull_requests(
    repository_id: uuid.UUID,
    request: Request,
    response: Response,
    db: Database,
    current: Authenticated,
) -> list[dict[str, Any]]:
    github = github_for(request)
    repository, installation = await require_repository(
        db, github, current.user, current.github_token, repository_id
    )
    token = await github.installation_token(installation.github_installation_id)
    owner, name = quote(repository.owner, safe=""), quote(repository.name, safe="")
    path = f"/repos/{owner}/{name}/pulls?state=open"
    items = [GitHubPullRequest.model_validate(v) for v in await github.paginate(path, token)]
    response.headers["Cache-Control"] = "no-store"
    return [
        {
            "number": v.number,
            "title": v.title,
            "draft": v.draft,
            "head_sha": v.head.sha,
            "base_sha": v.base.sha,
            "author": v.user.login,
        }
        for v in items
    ]
