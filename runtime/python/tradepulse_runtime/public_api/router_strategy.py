from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.models import Principal
from tradepulse_runtime.public_api.strategy_service import StrategyService

router = APIRouter(prefix="/api/v1/strategies", tags=["strategies"])


def _invoke(app, action: str, *args: Any) -> Any:
    with app.state.store_factory.open() as store:
        return getattr(StrategyService(store), action)(*args)


def _principal(request: Request) -> Principal:
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, "Authentication required")
    return principal


@router.get("")
async def list_strategies(request: Request) -> JSONResponse:
    content = await run_in_threadpool(
        _invoke, request.app, "list", _principal(request).user_id
    )
    return JSONResponse(status_code=200, content=content)


@router.get("/{publicId}")
async def get_strategy(request: Request, publicId: str) -> JSONResponse:
    content = await run_in_threadpool(
        _invoke, request.app, "get", _principal(request).user_id, publicId
    )
    return JSONResponse(status_code=200, content=content)