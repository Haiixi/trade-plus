from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from tradepulse_runtime.public_api.backtest_service import BacktestService
from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.models import Principal

router = APIRouter(prefix="/api/v1/backtests", tags=["backtests"])


def _invoke(app, action: str, *args: Any) -> Any:
    with app.state.store_factory.open() as store:
        return getattr(BacktestService(store), action)(*args)


def _principal(request: Request) -> Principal:
    principal = getattr(request.state, "principal", None)
    if principal is None:
        raise ApiError(ErrorCode.UNAUTHORIZED, 401, "Authentication required")
    return principal


def _csv_param(params, name: str) -> str | None:
    values = params.getlist(name)
    return ",".join(values) if values else None


@router.get("")
async def list_backtests(request: Request) -> JSONResponse:
    content = await run_in_threadpool(
        _invoke,
        request.app,
        "list",
        _principal(request).user_id,
        _csv_param(request.query_params, "status"),
    )
    return JSONResponse(status_code=200, content=content)


@router.get("/{publicId}")
async def get_backtest(request: Request, publicId: str) -> JSONResponse:
    content = await run_in_threadpool(
        _invoke, request.app, "get", _principal(request).user_id, publicId
    )
    return JSONResponse(status_code=200, content=content)
