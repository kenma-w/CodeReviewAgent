"""Bounded GitHub REST client with separate user and installation authentication."""

import asyncio
import base64
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
import jwt
from pydantic import ValidationError

from app.core.config import ConfigurationError, Settings
from app.core.errors import AppError
from app.schemas.github import GitHubFile, GitHubPullRequest, OAuthToken

API_ROOT = "https://api.github.com"
API_VERSION = "2026-03-10"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_PAGINATION_BYTES = 32 * 1024 * 1024


class GitHubClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self.settings = settings
        self.http = http
        self._installation_tokens: dict[int, tuple[str, float]] = {}

    async def request(
        self, method: str, path: str, token: str, *, data: dict[str, Any] | None = None
    ) -> httpx.Response:
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("GitHub paths must be absolute API paths")
        for attempt in range(3):
            try:
                async with self.http.stream(
                    method,
                    API_ROOT + path,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": API_VERSION,
                    },
                    json=data,
                    timeout=15,
                    follow_redirects=False,
                ) as incoming:
                    body = bytearray()
                    async for chunk in incoming.aiter_bytes():
                        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise AppError(
                                "GitHub response exceeds the size limit.",
                                status_code=422,
                                code="github_response_limit",
                            )
                        body.extend(chunk)
                    headers = dict(incoming.headers)
                    # aiter_bytes already decoded compression; do not decode it a second time.
                    headers.pop("content-encoding", None)
                    headers.pop("content-length", None)
                    response = httpx.Response(
                        incoming.status_code,
                        headers=headers,
                        content=bytes(body),
                        request=incoming.request,
                    )
            except httpx.TransportError:
                if attempt == 2:
                    raise AppError(
                        "GitHub is unavailable.", status_code=502, code="github_unavailable"
                    ) from None
                await asyncio.sleep(0.25 * 2**attempt)
                continue
            limited = response.status_code == 429 or (
                response.status_code == 403
                and (
                    response.headers.get("x-ratelimit-remaining") == "0"
                    or "retry-after" in response.headers
                )
            )
            if limited:
                # Surface long reset windows promptly instead of occupying an HTTP worker.
                try:
                    delay = float(response.headers.get("retry-after", "1"))
                    if reset := response.headers.get("x-ratelimit-reset"):
                        delay = max(delay, float(reset) - time.time())
                except ValueError:
                    delay = 3
                if delay > 2 or attempt == 2:
                    raise AppError(
                        "GitHub rate limit reached. Try again later.",
                        status_code=503,
                        code="github_rate_limited",
                    )
                await asyncio.sleep(max(0.25, delay))
                continue
            if response.status_code >= 500 and attempt < 2:
                await asyncio.sleep(0.25 * 2**attempt)
                continue
            if response.status_code in (401, 403, 404):
                raise AppError(
                    "GitHub access is no longer available.",
                    status_code=403,
                    code="github_access_denied",
                )
            if not response.is_success:
                raise AppError("GitHub request failed.", status_code=502, code="github_error")
            return response
        raise AppError("GitHub is unavailable.", status_code=502, code="github_unavailable")

    async def object(self, path: str, token: str) -> dict[str, Any]:
        response = await self.request("GET", path, token)
        try:
            value = response.json()
            if not isinstance(value, dict):
                raise ValueError
            return value
        except ValueError:
            raise AppError(
                "Invalid GitHub response.", status_code=502, code="github_invalid_response"
            ) from None

    async def paginate(
        self, path: str, token: str, *, key: str | None = None, max_pages: int = 100
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        separator = "&" if "?" in path else "?"
        next_path = f"{path}{separator}per_page=100"
        seen: set[str] = set()
        transferred = 0
        for _ in range(max_pages):
            if next_path in seen:
                break
            seen.add(next_path)
            response = await self.request("GET", next_path, token)
            transferred += len(response.content)
            if transferred > MAX_PAGINATION_BYTES:
                raise AppError(
                    "GitHub pagination exceeds the size limit.",
                    status_code=422,
                    code="github_response_limit",
                )
            try:
                payload = response.json()
                items = payload[key] if key else payload
                if not isinstance(items, list) or any(not isinstance(v, dict) for v in items):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                raise AppError(
                    "Invalid GitHub page.", status_code=502, code="github_invalid_response"
                ) from None
            result.extend(items)
            following = response.links.get("next", {}).get("url")
            if not following:
                return result
            parsed = urlsplit(following)
            # Never forward an access token to a Link header's arbitrary host.
            if parsed.scheme != "https" or parsed.netloc != "api.github.com":
                raise AppError(
                    "Invalid GitHub pagination link.",
                    status_code=502,
                    code="github_invalid_response",
                )
            next_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        raise AppError(
            "GitHub pagination limit exceeded.", status_code=502, code="github_pagination_limit"
        )

    async def exchange_code(self, code: str, verifier: str) -> OAuthToken:
        if not self.settings.github_client_id or not self.settings.github_client_secret:
            raise ConfigurationError("GitHub OAuth credentials are missing.")
        try:
            response = await self.http.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": self.settings.github_client_id,
                    "client_secret": self.settings.github_client_secret.get_secret_value(),
                    "code": code,
                    "code_verifier": verifier,
                    "redirect_uri": self.settings.public_api_url + "/api/v1/auth/github/callback",
                },
                timeout=15,
                follow_redirects=False,
            )
            response.raise_for_status()
            payload = response.json()
            if "error" in payload:
                raise ValueError
            return OAuthToken.model_validate(payload)
        except (httpx.HTTPError, ValueError, ValidationError):
            raise AppError(
                "GitHub login failed. Start sign-in again.", status_code=400, code="oauth_failed"
            ) from None

    def app_token(self) -> str:
        if not self.settings.github_app_id or not (
            self.settings.github_private_key or self.settings.github_private_key_path
        ):
            raise ConfigurationError("GitHub App ID and private key are required.")
        try:
            if self.settings.github_private_key:
                private_key = self.settings.github_private_key.get_secret_value().encode()
            else:
                assert self.settings.github_private_key_path is not None
                private_key = self.settings.github_private_key_path.read_bytes()
            now = int(time.time())
            return jwt.encode(
                {"iat": now - 60, "exp": now + 540, "iss": self.settings.github_app_id},
                private_key,
                algorithm="RS256",
            )
        except (OSError, ValueError, jwt.PyJWTError):
            raise ConfigurationError("The GitHub App private key could not be loaded.") from None

    async def installation_token(self, installation_id: int) -> str:
        cached = self._installation_tokens.get(installation_id)
        if cached and cached[1] > time.time() + 60:
            return cached[0]
        response = await self.request(
            "POST", f"/app/installations/{installation_id}/access_tokens", self.app_token()
        )
        try:
            payload = response.json()
            token = payload["token"]
            expires = datetime.fromisoformat(payload["expires_at"].replace("Z", "+00:00"))
            if not isinstance(token, str) or not token or expires.tzinfo is None:
                raise ValueError
        except (ValueError, TypeError, KeyError):
            raise AppError(
                "Invalid installation token response.",
                status_code=502,
                code="github_invalid_response",
            ) from None
        self._installation_tokens[installation_id] = (token, expires.astimezone(UTC).timestamp())
        return token

    async def pull_request(
        self, owner: str, repo: str, number: int, token: str
    ) -> GitHubPullRequest:
        path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/pulls/{number}"
        return GitHubPullRequest.model_validate(await self.object(path, token))

    async def changed_files(
        self, owner: str, repo: str, number: int, token: str
    ) -> list[GitHubFile]:
        path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/pulls/{number}/files"
        return [
            GitHubFile.model_validate(v) for v in await self.paginate(path, token, max_pages=30)
        ]

    async def file_content(self, owner: str, repo: str, path: str, sha: str, token: str) -> str:
        owner, repo, path = quote(owner, safe=""), quote(repo, safe=""), quote(path, safe="/")
        payload = await self.object(
            f"/repos/{owner}/{repo}/contents/{path}?ref={quote(sha)}", token
        )
        try:
            if (
                payload.get("type") != "file"
                or payload.get("encoding") != "base64"
                or not isinstance(payload.get("size"), int)
                or payload["size"] > 1024 * 1024
            ):
                raise ValueError
            encoded = payload["content"]
            if not isinstance(encoded, str) or len(encoded) > 1500000:
                raise ValueError
            content = base64.b64decode(encoded.replace("\n", ""), validate=True)
            if len(content) != payload["size"] or len(content) > 1024 * 1024:
                raise ValueError
            return content.decode("utf-8")
        except (ValueError, TypeError, KeyError):
            raise AppError(
                "File context is unavailable within the size limit.",
                status_code=422,
                code="incomplete_content",
            ) from None
