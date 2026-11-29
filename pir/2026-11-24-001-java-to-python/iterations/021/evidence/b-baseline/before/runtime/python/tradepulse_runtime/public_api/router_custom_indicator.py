from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from tradepulse_runtime.public_api.custom_indicator_service import CustomIndicatorService
from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.models import Principal
from tradepulse_runtime.public_api.spring_binding import parse_spring_uuid_param

router = APIRouter(prefix="/api/v1/custom-indicators", tags=["custom-indicators"])


def _invoke(app, action: str, *args: Any) -> Any:
    with app.state.store_factory.open() as store:
        return getattr(CustomIndicatorService(store), action)(*args)


def _principal(request: Request) -> Principal:
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, "Authentication required")
    return principal


@router.get("")
async def list_indicators(request: Request) -> JSONResponse:
    content = await run_in_threadpool(
        _invoke, request.app, "list", _principal(request).user_id
    )
    return JSONResponse(status_code=200, content=content)


@router.get("/{publicId}")
async def get_indicator(request: Request, publicId: str) -> JSONResponse:
    try:
        indicator_id = parse_spring_uuid_param(publicId)
    except ValueError as ex:
        # The Java controller binds @PathVariable UUID, so malformed IDs are a
        # request-binding failure (400) rather than a business 404.
        raise StarletteHTTPException(status_code=400, detail="Bad Request") from ex
    content = await run_in_threadpool(
        _invoke, request.app, "get", _principal(request).user_id, indicator_id
    )
    return JSONResponse(status_code=200, content=content)