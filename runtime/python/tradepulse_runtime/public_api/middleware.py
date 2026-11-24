"""JWT filter semantics of ``JwtAuthenticationFilter`` + ``SecurityConfig``."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

import anyio
from starlette.types import ASGIApp, Receive, Scope, Send

from tradepulse_runtime.public_api.config import Settings
from tradepulse_runtime.public_api.errors import ErrorCode, default_error_body, error_body
from tradepulse_runtime.public_api.models import DISABLED, Principal
from tradepulse_runtime.public_api.security import TokenError, parse_access_token
from tradepulse_runtime.public_api.store import StoreFactory

logger = logging.getLogger(__name__)

_PERMIT_ALL_POST = {
    "/api/v1/auth/register",
    "/api/v1/auth/login",
    "/api/v1/auth/refresh",
}
_PERMIT_ALL_EXACT = {"/actuator/health", "/actuator/info", "/ws/marketdata"}
_PERMIT_ALL_PREFIXES = (
    "/internal/v1/marketdata/binance-futures/",
    "/internal/v1/marketdata/crypto/",
)
_PROTECTED_PREFIXES = ("/api/v1/", "/mcp", "/sse", "/message")


def is_permit_all(path: str, method: str) -> bool:
    if method == "POST" and path in _PERMIT_ALL_POST:
        return True
    if path in _PERMIT_ALL_EXACT:
        return True
    if path.startswith(_PERMIT_ALL_PREFIXES):
        return True
    return not path.startswith(_PROTECTED_PREFIXES)


class JwtAuthMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings, store_factory: StoreFactory) -> None:
        self.app = app
        self.settings = settings
        self.store_factory = store_factory

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "GET")
        if method == "OPTIONS" or is_permit_all(path, method):
            await self.app(scope, receive, send)
            return

        try:
            principal = await anyio.to_thread.run_sync(self._resolve, scope.get("headers", []))
        except _AuthFailure as failure:
            await _send_json(send, failure.status, error_body(failure.code, failure.message))
            return
        except Exception:  # noqa: BLE001 - keep the process serving other requests
            logger.exception("public API authentication lookup failed")
            await _send_json(send, 500, default_error_body(500, "Internal Server Error", path))
            return

        scope.setdefault("state", {})["principal"] = principal
        await self.app(scope, receive, send)

    def _resolve(self, headers: list[tuple[bytes, bytes]]) -> Principal:
        header = next(
            (value.decode("latin-1") for key, value in headers if key.lower() == b"authorization"),
            None,
        )
        if header is None or not header.startswith("Bearer "):
            raise _AuthFailure(ErrorCode.UNAUTHORIZED, 401, "Authentication required")
        token = header[len("Bearer ") :].strip()
        if not token:
            raise _AuthFailure(ErrorCode.UNAUTHORIZED, 401, "Authentication required")

        try:
            parsed = parse_access_token(self.settings, token)
        except TokenError as ex:
            raise _AuthFailure(ErrorCode.UNAUTHORIZED, 401, "Invalid access token") from ex
        if parsed.exp < datetime.now(timezone.utc):
            raise _AuthFailure(ErrorCode.UNAUTHORIZED, 401, "Access token expired")

        with self.store_factory.open() as store:
            user = store.find_user_by_public_id(parsed.subject)
        if user is None:
            raise _AuthFailure(ErrorCode.UNAUTHORIZED, 401, "Invalid access token")
        if user.status == DISABLED:
            raise _AuthFailure(ErrorCode.USER_DISABLED, 401, "User is disabled")
        if user.token_version != parsed.token_version:
            raise _AuthFailure(
                ErrorCode.TOKEN_VERSION_MISMATCH, 401, "Token version mismatch"
            )
        return Principal(
            public_id=user.public_id,
            user_id=user.id,
            role=user.role,
            token_version=user.token_version,
        )


class _AuthFailure(Exception):
    def __init__(self, code: ErrorCode, status: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message


async def _send_json(send: Send, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": body})