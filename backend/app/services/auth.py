"""Single-use login states and server-side sessions; GitHub tokens never reach the browser."""

import base64
import hashlib
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import decrypt, encrypt, random_token, token_hash
from app.core.config import ConfigurationError, Settings
from app.core.errors import AppError
from app.integrations.github import GitHubClient
from app.models import LoginState, User, UserSession
from app.schemas.github import GitHubAccount


async def start_login(db: AsyncSession, settings: Settings) -> tuple[str, str]:
    if not settings.github_client_id or not settings.github_client_secret:
        raise ConfigurationError("GitHub OAuth client ID and secret are required.")
    state, browser_token, verifier = random_token(), random_token(), random_token()
    async with db.begin():
        await db.execute(delete(LoginState).where(LoginState.expires_at <= datetime.now(UTC)))
        db.add(
            LoginState(
                state_hash=token_hash(state),
                browser_hash=token_hash(browser_token),
                verifier_encrypted=encrypt(verifier, settings),
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
        )
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    query = urlencode(
        {
            "client_id": settings.github_client_id,
            "redirect_uri": settings.public_api_url + "/api/v1/auth/github/callback",
            "state": state,
            "code_challenge": challenge.decode(),
            "code_challenge_method": "S256",
        }
    )
    return "https://github.com/login/oauth/authorize?" + query, browser_token


async def finish_login(
    db: AsyncSession,
    github: GitHubClient,
    settings: Settings,
    *,
    state: str | None,
    browser_token: str | None,
    code: str | None,
    error: str | None,
    old_token: str | None,
) -> str:
    if not state or not browser_token or len(state) > 128 or len(browser_token) > 128:
        raise AppError("Login state is invalid. Start sign-in again.", code="invalid_oauth_state")
    # Atomic deletion makes a state single-use, even if callbacks race.
    async with db.begin():
        saved = (
            await db.scalars(
                delete(LoginState)
                .where(
                    LoginState.state_hash == token_hash(state),
                    LoginState.browser_hash == token_hash(browser_token),
                    LoginState.expires_at > datetime.now(UTC),
                )
                .returning(LoginState)
            )
        ).one_or_none()
    if saved is None:
        raise AppError("Login state is invalid or expired.", code="invalid_oauth_state")
    if error or not code:
        raise AppError(
            "GitHub authorization was declined. Start sign-in again.", code="oauth_failed"
        )
    credentials = await github.exchange_code(code, decrypt(saved.verifier_encrypted, settings))
    account = GitHubAccount.model_validate(await github.object("/user", credentials.access_token))
    raw_session = random_token()
    async with db.begin():
        stmt = insert(User).values(github_user_id=account.id, username=account.login)
        user = (
            await db.scalars(
                stmt.on_conflict_do_update(
                    index_elements=[User.github_user_id], set_={"username": account.login}
                ).returning(User)
            )
        ).one()
        if old_token:
            await db.execute(
                delete(UserSession).where(UserSession.token_hash == token_hash(old_token))
            )
        await db.execute(delete(UserSession).where(UserSession.expires_at <= datetime.now(UTC)))
        db.add(
            UserSession(
                user_id=user.id,
                token_hash=token_hash(raw_session),
                csrf_token=random_token(),
                github_token_encrypted=encrypt(credentials.access_token, settings),
                expires_at=datetime.now(UTC)
                + timedelta(seconds=min(settings.session_hours * 3600, credentials.expires_in)),
            )
        )
    return raw_session
