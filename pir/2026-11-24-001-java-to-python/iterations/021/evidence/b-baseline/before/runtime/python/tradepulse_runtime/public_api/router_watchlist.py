from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.models import Principal
from tradepulse_runtime.public_api.watchlist_service import WatchlistService

router = APIRouter(prefix="/api/v1/watchlists/groups", tags=["watchlists"])


def _invoke(app, action: str, *args: Any) -> Any:
    with app.state.store_factory.open() as store:
        return getattr(WatchlistService(store), action)(*args)


def _principal(request: Request) -> Principal:
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, "Authentication required")
    return principal


async def _json_object(request: Request) -> dict[str, Any]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json" and not (
        content_type.startswith("application/") and content_type.endswith("+json")
    ):
        raise StarletteHTTPException(status_code=415, detail="Unsupported Media Type")
    try:
        body = await request.json()
    except Exception as ex:  # noqa: BLE001 - malformed JSON mirrors Spring's 400
        raise StarletteHTTPException(status_code=400, detail="Bad Request") from ex
    if not isinstance(body, dict):
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    return body


def _java_length(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def _text_field(
    body: dict[str, Any], field: str, *, required: bool, max_length: int
) -> str | None:
    value = body.get(field)
    if value is None:
        if required:
            raise ApiError(ErrorCode.VALIDATION_ERROR, 400, f"{field} must not be blank")
        return None
    if isinstance(value, bool):
        value = "true" if value else "false"
    elif isinstance(value, (int, float)):
        value = str(value)
    if not isinstance(value, str):
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    if required and not value.strip():
        raise ApiError(ErrorCode.VALIDATION_ERROR, 400, f"{field} must not be blank")
    if _java_length(value) > max_length:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            400,
            f"{field} size must be between 0 and {max_length}",
        )
    return value


def _sort_order(body: dict[str, Any]) -> int | None:
    value = body.get("sortOrder")
    if value is None:
        return None
    if isinstance(value, bool):
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        sign = -1 if text.startswith("-") else 1
        digits = text[1:] if text[:1] in "+-" else text
        if not digits or not digits.isdecimal():
            raise StarletteHTTPException(status_code=400, detail="Bad Request")
        parsed = sign * int(digits, 10)
    elif isinstance(value, int):
        parsed = value
    elif isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise StarletteHTTPException(status_code=400, detail="Bad Request")
        parsed = int(value)
    else:
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    if not -(2**31) <= parsed <= 2**31 - 1:
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    return parsed


@router.get("")
async def list_groups(request: Request) -> JSONResponse:
    content = await run_in_threadpool(
        _invoke, request.app, "list_groups", _principal(request).user_id
    )
    return JSONResponse(status_code=200, content=content)


@router.post("", status_code=201)
async def create_group(request: Request) -> JSONResponse:
    body = await _json_object(request)
    name = _text_field(body, "name", required=True, max_length=64)
    content = await run_in_threadpool(
        _invoke,
        request.app,
        "create_group",
        _principal(request).user_id,
        name,
        _sort_order(body),
    )
    return JSONResponse(status_code=201, content=content)


@router.patch("/{groupId}")
async def update_group(request: Request, groupId: str) -> JSONResponse:
    body = await _json_object(request)
    name = _text_field(body, "name", required=False, max_length=64)
    content = await run_in_threadpool(
        _invoke,
        request.app,
        "update_group",
        _principal(request).user_id,
        groupId,
        name,
        _sort_order(body),
    )
    return JSONResponse(status_code=200, content=content)


@router.delete("/{groupId}", status_code=204)
async def delete_group(request: Request, groupId: str) -> Response:
    await run_in_threadpool(
        _invoke, request.app, "delete_group", _principal(request).user_id, groupId
    )
    return Response(status_code=204)


@router.get("/{groupId}/items")
async def list_items(request: Request, groupId: str) -> JSONResponse:
    content = await run_in_threadpool(
        _invoke, request.app, "list_items", _principal(request).user_id, groupId
    )
    return JSONResponse(status_code=200, content=content)


@router.post("/{groupId}/items")
async def add_item(request: Request, groupId: str) -> Response:
    body = await _json_object(request)
    instrument_id = _text_field(body, "instrumentId", required=True, max_length=64)
    created, content = await run_in_threadpool(
        _invoke,
        request.app,
        "add_item",
        _principal(request).user_id,
        groupId,
        instrument_id,
    )
    if created:
        return JSONResponse(status_code=201, content=content)
    return Response(status_code=204)


@router.delete("/{groupId}/items/{instrumentId}", status_code=204)
async def remove_item(request: Request, groupId: str, instrumentId: str) -> Response:
    await run_in_threadpool(
        _invoke,
        request.app,
        "remove_item",
        _principal(request).user_id,
        groupId,
        instrumentId,
    )
    return Response(status_code=204)