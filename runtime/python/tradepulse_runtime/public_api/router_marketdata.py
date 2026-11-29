from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.marketdata_service import (
    ASSET_CLASSES,
    CATEGORY_SCOPES,
    MarketDataService,
)
from tradepulse_runtime.public_api.models import Principal
from tradepulse_runtime.public_api.spring_binding import (
    parse_spring_enum,
    parse_spring_instant,
    parse_spring_int,
)

router = APIRouter(prefix="/api/v1/marketdata", tags=["marketdata"])


def _invoke(app, action: str, *args: Any) -> Any:
    with app.state.store_factory.open() as store:
        return getattr(MarketDataService(store), action)(*args)


def _first(params, name: str) -> str | None:
    values = params.getlist(name)
    return values[0] if values else None


def _csv_param(params, name: str) -> str | None:
    # Spring binds String from repeated query values by joining them with commas.
    values = params.getlist(name)
    return ",".join(values) if values else None


def _int_param(params, name: str, default: int | None) -> int | None:
    raw = _first(params, name)
    # Spring uses defaultValue for an absent or empty request parameter and
    # converts an empty value to null for Integer targets without a default.
    if raw is None or raw == "":
        return default
    try:
        return parse_spring_int(raw)
    except ValueError as ex:
        raise StarletteHTTPException(status_code=400, detail="Bad Request") from ex


def _instant_param(params, name: str) -> datetime | None:
    raw = _first(params, name)
    # Spring binds an absent or EMPTY query value of an Instant target
    # without a default to null (measured on CandleController: `to=` answers
    # the unfiltered full series); only non-empty values are parsed with the
    # ISO_DATE_TIME + Instant.from rules (offset required and respected).
    if raw is None or raw == "":
        return None
    try:
        return parse_spring_instant(raw)
    except ValueError as ex:
        raise StarletteHTTPException(status_code=400, detail="Bad Request") from ex


def _enum_param(raw: str | None, allowed: frozenset[str], required: bool) -> str | None:
    try:
        value = parse_spring_enum(raw, allowed)
    except ValueError as ex:
        raise StarletteHTTPException(status_code=400, detail="Bad Request") from ex
    if required and value is None:
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    return value


def _principal(request: Request) -> Principal:
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, "Authentication required")
    return principal


@router.get("/instruments")
async def list_instruments(request: Request) -> JSONResponse:
    params = request.query_params
    asset_class = _enum_param(_first(params, "assetClass"), ASSET_CLASSES, required=True)
    content = await run_in_threadpool(
        _invoke,
        request.app,
        "list_instruments",
        asset_class,
        _csv_param(params, "q"),
        _csv_param(params, "categoryId"),
        _int_param(params, "page", 0),
        _int_param(params, "size", 50),
    )
    return JSONResponse(status_code=200, content=content)


@router.get("/instruments/{instrumentId}")
async def get_instrument(request: Request, instrumentId: str) -> JSONResponse:
    content = await run_in_threadpool(_invoke, request.app, "get_instrument", instrumentId)
    return JSONResponse(status_code=200, content=content)


@router.get("/candles")
async def list_candles(request: Request) -> JSONResponse:
    params = request.query_params
    # A required @RequestParam String missing from the query fails binding
    # (Spring default error body); an empty value still binds and reaches the
    # business validation.
    instrument_id = _first(params, "instrumentId")
    if instrument_id is None:
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    interval = _first(params, "interval")
    if interval is None:
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    content = await run_in_threadpool(
        _invoke,
        request.app,
        "list_candles",
        instrument_id,
        interval,
        _instant_param(params, "from"),
        _instant_param(params, "to"),
        _int_param(params, "limit", None),
    )
    return JSONResponse(status_code=200, content=content)


@router.get("/categories")
async def list_categories(request: Request) -> JSONResponse:
    params = request.query_params
    asset_class = _enum_param(_first(params, "assetClass"), ASSET_CLASSES, required=True)
    scope = _enum_param(_first(params, "scope"), CATEGORY_SCOPES, required=False)
    content = await run_in_threadpool(
        _invoke, request.app, "list_categories", _principal(request).user_id, asset_class, scope
    )
    return JSONResponse(status_code=200, content=content)


@router.get("/categories/{categoryId}/instruments")
async def list_category_instruments(request: Request, categoryId: str) -> JSONResponse:
    params = request.query_params
    content = await run_in_threadpool(
        _invoke,
        request.app,
        "list_category_instruments",
        _principal(request).user_id,
        categoryId,
        _int_param(params, "page", 0),
        _int_param(params, "size", 50),
    )
    return JSONResponse(status_code=200, content=content)



async def _json_object(request: Request) -> dict[str, Any]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json" and not (
        content_type.startswith("application/") and content_type.endswith("+json")
    ):
        raise StarletteHTTPException(status_code=415, detail="Unsupported Media Type")
    try:
        body = await request.json()
    except Exception as ex:  # noqa: BLE001
        raise StarletteHTTPException(status_code=400, detail="Bad Request") from ex
    if not isinstance(body, dict):
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    return body


def _java_length(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def _text_value(value: Any, field: str, *, required: bool, max_length: int) -> str | None:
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
            ErrorCode.VALIDATION_ERROR, 400, f"{field} size must be between 0 and {max_length}"
        )
    return value


def _integer_value(value: Any) -> int | None:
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


def _enum_value(value: Any, allowed: frozenset[str], field: str) -> str:
    if value is None:
        raise ApiError(ErrorCode.VALIDATION_ERROR, 400, f"{field} must not be null")
    if not isinstance(value, str):
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    text = value.strip()
    if text not in allowed:
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    return text


@router.post("/categories", status_code=201)
async def create_category(request: Request) -> JSONResponse:
    body = await _json_object(request)
    scope = _enum_value(body.get("scope"), CATEGORY_SCOPES, "scope")
    asset_class = _enum_value(body.get("assetClass"), ASSET_CLASSES, "assetClass")
    name = _text_value(body.get("name"), "name", required=True, max_length=64)
    slug = _text_value(body.get("slug"), "slug", required=True, max_length=64)
    description = _text_value(
        body.get("description"), "description", required=False, max_length=256
    )
    content = await run_in_threadpool(
        _invoke,
        request.app,
        "create_category",
        _principal(request).user_id,
        scope,
        asset_class,
        name,
        slug,
        description,
        _integer_value(body.get("sortOrder")),
    )
    return JSONResponse(status_code=201, content=content)


@router.patch("/categories/{categoryId}")
async def update_category(request: Request, categoryId: str) -> JSONResponse:
    body = await _json_object(request)
    content = await run_in_threadpool(
        _invoke,
        request.app,
        "update_category",
        _principal(request).user_id,
        categoryId,
        _text_value(body.get("name"), "name", required=False, max_length=64),
        _text_value(body.get("description"), "description", required=False, max_length=256),
        _integer_value(body.get("sortOrder")),
    )
    return JSONResponse(status_code=200, content=content)


@router.delete("/categories/{categoryId}", status_code=204)
async def delete_category(request: Request, categoryId: str) -> Response:
    await run_in_threadpool(
        _invoke, request.app, "delete_category", _principal(request).user_id, categoryId
    )
    return Response(status_code=204)


@router.post("/categories/{categoryId}/instruments", status_code=204)
async def add_category_instruments(request: Request, categoryId: str) -> Response:
    body = await _json_object(request)
    instrument_ids = body.get("instrumentIds")
    if not isinstance(instrument_ids, list) or not instrument_ids:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR, 400, "instrumentIds must not be empty"
        )
    cleaned = []
    for index, item in enumerate(instrument_ids):
        if isinstance(item, bool):
            item = "true" if item else "false"
        elif isinstance(item, (int, float)):
            item = str(item)
        if not isinstance(item, str) or not item.strip():
            raise ApiError(
                ErrorCode.VALIDATION_ERROR,
                400,
                f"instrumentIds[{index}] must not be blank",
            )
        cleaned.append(item)
    await run_in_threadpool(
        _invoke,
        request.app,
        "add_category_instruments",
        _principal(request).user_id,
        categoryId,
        cleaned,
    )
    return Response(status_code=204)


@router.delete("/categories/{categoryId}/instruments/{instrumentId}", status_code=204)
async def remove_category_instrument(
    request: Request, categoryId: str, instrumentId: str
) -> Response:
    await run_in_threadpool(
        _invoke,
        request.app,
        "remove_category_instrument",
        _principal(request).user_id,
        categoryId,
        instrumentId,
    )
    return Response(status_code=204)
