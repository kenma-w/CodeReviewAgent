"""GitHub login, logout, current identity and verified repository discovery."""

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import delete

from app.api.dependencies import (
    OAUTH_COOKIE,
    SESSION_COOKIE,
    Authenticated,
    Database,
    github_for,
    settings_for,
)
from app.models import UserSession
from app.services import auth
from app.services.access import refresh_access

router = APIRouter(tags=["authentication"])


@router.get("/auth/github/start")
async def start(request: Request, db: Database) -> RedirectResponse:
    settings = settings_for(request)
    url, browser_token = await auth.start_login(db, settings)
    response = RedirectResponse(url, status_code=302)
    response.set_cookie(
        OAUTH_COOKIE,
        browser_token,
        max_age=600,
        httponly=True,
        secure=settings.public_api_url.startswith("https://") or settings.app_env == "production",
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/auth/github/callback")
async def callback(
    request: Request,
    db: Database,
    code: Annotated[str | None, Query(max_length=512)] = None,
    state: Annotated[str | None, Query(max_length=128)] = None,
    error: Annotated[str | None, Query(max_length=128)] = None,
) -> RedirectResponse:
    settings = settings_for(request)
    token = await auth.finish_login(
        db,
        github_for(request),
        settings,
        state=state,
        code=code,
        error=error,
        browser_token=request.cookies.get(OAUTH_COOKIE),
        old_token=request.cookies.get(SESSION_COOKIE),
    )
    response = RedirectResponse(settings.frontend_url, status_code=302)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        secure=settings.public_api_url.startswith("https://") or settings.app_env == "production",
        samesite="lax",
        path="/",
    )
    response.delete_cookie(OAUTH_COOKIE, path="/")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/me")
async def me(response: Response, current: Authenticated) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return {
        "id": str(current.user.id),
        "username": current.user.username,
        "github_user_id": current.user.github_user_id,
        "csrf_token": current.session.csrf_token,
    }


@router.post("/auth/logout", status_code=204)
async def logout(db: Database, current: Authenticated, response: Response) -> None:
    async with db.begin():
        await db.execute(delete(UserSession).where(UserSession.id == current.session.id))
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.headers["Cache-Control"] = "no-store"


@router.get("/installations")
async def installations(
    request: Request, db: Database, current: Authenticated, response: Response
) -> list[dict[str, Any]]:
    response.headers["Cache-Control"] = "no-store"
    items, _ = await refresh_access(db, github_for(request), current.user, current.github_token)
    return [
        {
            "id": str(v.id),
            "github_installation_id": v.github_installation_id,
            "owner": v.owner_login,
            "active": v.active,
        }
        for v in items
    ]


@router.get("/repositories")
async def repositories(
    request: Request, db: Database, current: Authenticated, response: Response
) -> list[dict[str, Any]]:
    response.headers["Cache-Control"] = "no-store"
    _, items = await refresh_access(db, github_for(request), current.user, current.github_token)
    return [
        {
            "id": str(v.id),
            "github_repository_id": v.github_repository_id,
            "owner": v.owner,
            "name": v.name,
            "private": v.private,
        }
        for v in items
    ]
