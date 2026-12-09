"""Request-scoped database, GitHub, login, and CSRF dependencies."""

import hmac
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, cast

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import decrypt, token_hash
from app.core.config import Settings
from app.core.errors import AppError
from app.db.session import get_db_session
from app.integrations.github import GitHubClient
from app.models import User, UserSession

Database = Annotated[AsyncSession, Depends(get_db_session)]
SESSION_COOKIE = "cra_session"
OAUTH_COOKIE = "cra_oauth"


def settings_for(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def github_for(request: Request) -> GitHubClient:
    return cast(GitHubClient, request.app.state.github)


@dataclass
class AuthContext:
    user: User
    session: UserSession
    github_token: str = field(repr=False)


async def get_auth(request: Request, db: Database) -> AuthContext:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 128:
        raise AppError("Sign in with GitHub.", status_code=401, code="unauthenticated")
    row = (
        await db.execute(
            select(UserSession, User)
            .join(User, UserSession.user_id == User.id)
            .where(
                UserSession.token_hash == token_hash(token),
                UserSession.expires_at > datetime.now(UTC),
            )
        )
    ).first()
    await db.commit()
    if row is None:
        raise AppError("Session expired. Sign in again.", status_code=401, code="unauthenticated")
    saved_session, user = row
    settings = settings_for(request)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        supplied = request.headers.get("X-CSRF-Token", "")
        origin = request.headers.get("Origin")
        if (
            origin is not None and origin not in {settings.frontend_url, settings.public_api_url}
        ) or (
            len(supplied) > 128
            or not hmac.compare_digest(supplied.encode(), saved_session.csrf_token.encode())
        ):
            raise AppError("CSRF validation failed.", status_code=403, code="csrf_failed")
    return AuthContext(user, saved_session, decrypt(saved_session.github_token_encrypted, settings))


Authenticated = Annotated[AuthContext, Depends(get_auth)]
