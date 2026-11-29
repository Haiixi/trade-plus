"""Error contract compatible with ``com.tradepulse.web.ErrorResponse``."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ErrorCode(str, Enum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    EMAIL_TAKEN = "EMAIL_TAKEN"
    UNAUTHORIZED = "UNAUTHORIZED"
    TOKEN_VERSION_MISMATCH = "TOKEN_VERSION_MISMATCH"
    REFRESH_REVOKED = "REFRESH_REVOKED"
    REFRESH_EXPIRED = "REFRESH_EXPIRED"
    USER_DISABLED = "USER_DISABLED"
    NOT_FOUND = "NOT_FOUND"
    FORBIDDEN = "FORBIDDEN"
    CONFLICT = "CONFLICT"
    DEFAULT_GROUP_IMMUTABLE = "DEFAULT_GROUP_IMMUTABLE"
    RECOMPUTE_IN_PROGRESS = "RECOMPUTE_IN_PROGRESS"
    UPSTREAM_ERROR = "UPSTREAM_ERROR"
    # Python-only transitional marker for Java behavior not yet migrated
    # (e.g. 1d -> higher-timeframe candle aggregation), answered with 501.
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"


class ApiError(Exception):
    def __init__(self, code: ErrorCode, status: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message


def error_body(code: ErrorCode | str, message: str) -> dict[str, Any]:
    return {"code": code.value if isinstance(code, ErrorCode) else code, "message": message}


def api_error_response(error: ApiError) -> JSONResponse:
    return JSONResponse(status_code=error.status, content=error_body(error.code, error.message))


def default_error_body(status: int, message: str, path: str) -> dict[str, Any]:
    return {
        # Spring Boot's DefaultErrorAttributes stores a java.util.Date which
        # Jackson renders as ISO-8601 with exactly 3 millisecond digits and a
        # "Z" suffix (UTC), e.g. "2026-11-27T09:46:32.864Z"; mirror that shape.
        "timestamp": datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z"),
        "status": status,
        "error": message,
        "path": path,
    }


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(_: Request, error: ApiError) -> JSONResponse:
        return api_error_response(error)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
        # Spring MVC's default error body for routing/status failures.
        message = error.detail if isinstance(error.detail, str) else "HTTP error"
        headers = dict(error.headers or {})
        return JSONResponse(
            status_code=error.status_code,
            content=default_error_body(error.status_code, message, request.url.path),
            headers=headers,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content=default_error_body(500, "Internal Server Error", request.url.path),
        )