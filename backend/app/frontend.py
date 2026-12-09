"""Serve the built dashboard on the API origin when deploying a single web service."""

from pathlib import Path, PurePosixPath

from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from app.core.config import ConfigurationError


class DashboardFiles(StaticFiles):
    def __init__(self, directory: Path) -> None:
        if not (directory / "index.html").is_file():
            raise ConfigurationError(
                "FRONTEND_DIST_PATH must contain the built dashboard index.html"
            )
        super().__init__(directory=directory, html=True)

    async def get_response(self, path: str, scope: Scope) -> Response:
        path = path.replace("\\", "/")
        # Unknown API/health endpoints must remain errors, never successful HTML responses.
        section = path.split("/", 1)[0]
        if section in {"api", "health"}:
            raise HTTPException(status_code=404)
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            if (
                exc.status_code != 404
                or scope["method"] not in {"GET", "HEAD"}
                or section not in {"repositories", "reviews", "account"}
                or PurePosixPath(path).suffix
            ):
                raise
            response = await super().get_response("index.html", scope)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'self'; frame-ancestors 'none'; object-src 'none'; "
            "form-action 'self'; connect-src 'self'; img-src 'self' data:; "
            "style-src 'self'; script-src 'self'"
        )
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Cache-Control"] = "no-cache"
        elif section == "assets":
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
