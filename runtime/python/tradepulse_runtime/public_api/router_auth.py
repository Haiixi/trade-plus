from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from tradepulse_runtime.public_api.auth_service import AuthService
from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.models import Principal
from tradepulse_runtime.public_api.store import AuthStore

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _invoke(app, action: str, *args: Any) -> Any:
    """Run one use case in a worker thread and commit before returning."""
    with app.state.store_factory.open() as store:
        return getattr(_service(store, app), action)(*args)


def _service(store: AuthStore, app) -> AuthService:
    return AuthService(store, app.state.settings)


def _principal(request: Request) -> Principal:
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, "Authentication required")
    return principal


async def _json_object(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception as ex:  # noqa: BLE001 - malformed JSON mirrors Spring's 400
        raise StarletteHTTPException(status_code=400, detail="Bad Request") from ex
    if not isinstance(body, dict):
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    return body


def _java_length(value: str) -> int:
    """Java String.length counts UTF-16 code units, not Unicode code points."""
    return len(value.encode("utf-16-le")) // 2


def _required_text(body: dict[str, Any], field: str, min_length: int | None = None) -> str:
    value = body.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ApiError(ErrorCode.VALIDATION_ERROR, 400, f"{field} must not be blank")
    if isinstance(value, (int, float, bool)):
        value = str(value)
    if not isinstance(value, str):
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    if min_length is not None and _java_length(value) < min_length:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            400,
            f"{field} size must be between {min_length} and 2147483647",
        )
    return value


@router.post("/register", status_code=201)
async def register(request: Request) -> JSONResponse:
    body = await _json_object(request)
    email = _required_text(body, "email")
    password = _required_text(body, "password", min_length=6)
    content = await run_in_threadpool(_invoke, request.app, "register", email, password)
    return JSONResponse(status_code=201, content=content)


@router.post("/login")
async def login(request: Request) -> JSONResponse:
    body = await _json_object(request)
    email = _required_text(body, "email")
    password = _required_text(body, "password")
    content = await run_in_threadpool(_invoke, request.app, "login", email, password)
    return JSONResponse(status_code=200, content=content)


@router.post("/refresh")
async def refresh(request: Request) -> JSONResponse:
    body = await _json_object(request)
    refresh_token = _required_text(body, "refreshToken")
    content = await run_in_threadpool(_invoke, request.app, "refresh", refresh_token)
    return JSONResponse(status_code=200, content=content)


@router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    principal = _principal(request)
    refresh_token = None
    if await request.body():
        value = (await _json_object(request)).get("refreshToken")
        refresh_token = value if isinstance(value, str) else None
    await run_in_threadpool(_invoke, request.app, "logout", principal, refresh_token)
    return Response(status_code=204)


@router.post("/logout-all", status_code=204)
async def logout_all(request: Request) -> Response:
    principal = _principal(request)
    await run_in_threadpool(_invoke, request.app, "logout_all", principal)
    return Response(status_code=204)


@router.post("/change-password", status_code=204)
async def change_password(request: Request) -> Response:
    principal = _principal(request)
    body = await _json_object(request)
    old_password = _required_text(body, "oldPassword")
    new_password = _required_text(body, "newPassword", min_length=6)
    await run_in_threadpool(
        _invoke, request.app, "change_password", principal, old_password, new_password
    )
    return Response(status_code=204)


@router.get("/me")
async def me(request: Request) -> JSONResponse:
    principal = _principal(request)
    content = await run_in_threadpool(_invoke, request.app, "me", principal)
    return JSONResponse(status_code=200, content=content)