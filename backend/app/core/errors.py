"""Application error types and centralized FastAPI exception handlers."""

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from app.core.config import ConfigurationError
from app.core.logging import request_id_ctx

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base domain/application error translated into a structured HTTP JSON response."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = "bad_request",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def _get_request_id(request: Request) -> str | None:
    return request_id_ctx.get() or getattr(request.state, "request_id", None)


def _error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    error_body: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": _get_request_id(request),
    }
    if details is not None:
        error_body["details"] = details
    response_headers = dict(headers or {})
    if request_id := _get_request_id(request):
        response_headers["X-Request-ID"] = request_id
    return JSONResponse(
        status_code=status_code, content={"error": error_body}, headers=response_headers
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach consistent JSON exception handlers to the FastAPI app."""

    @app.exception_handler(ValidationError)
    async def handle_external_validation(request: Request, exc: ValidationError) -> JSONResponse:
        # ValidationError strings include raw input; upstream data can contain private code.
        logger.warning("External response validation failed")
        return _error_response(
            request,
            status_code=502,
            code="invalid_external_response",
            message="An external response could not be validated.",
        )

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return _error_response(
            request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        return _error_response(
            request,
            status_code=exc.status_code,
            code="http_error",
            message=str(exc.detail),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return _error_response(
            request,
            status_code=422,
            code="validation_error",
            message="Request validation failed.",
            details=[
                {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
                for error in exc.errors()
            ],
        )

    @app.exception_handler(ConfigurationError)
    async def handle_configuration_error(
        request: Request,
        exc: ConfigurationError,
    ) -> JSONResponse:
        logger.error(
            "Configuration error during request handling: %s",
            exc,
            extra={"request_id": _get_request_id(request)},
        )
        return _error_response(
            request,
            status_code=500,
            code="configuration_error",
            message="Server configuration is incomplete.",
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Unhandled error processing %s %s",
            request.method,
            request.url.path,
            extra={"request_id": _get_request_id(request), "error_type": type(exc).__name__},
        )
        return _error_response(
            request,
            status_code=500,
            code="internal_error",
            message="An unexpected internal error occurred.",
        )
