from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from tradepulse_runtime.public_api.marketdata_service import ASSET_CLASSES, MarketDataService

router = APIRouter(prefix="/api/v1/marketdata", tags=["marketdata"])


def _invoke(app, action: str, *args: Any) -> Any:
    with app.state.store_factory.open() as store:
        return getattr(MarketDataService(store), action)(*args)


def _int_param(params, name: str, default: int) -> int:
    raw = params.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as ex:
        raise StarletteHTTPException(status_code=400, detail="Bad Request") from ex


@router.get("/instruments")
async def list_instruments(request: Request) -> JSONResponse:
    params = request.query_params
    asset_class = params.get("assetClass")
    if asset_class not in ASSET_CLASSES:
        raise StarletteHTTPException(status_code=400, detail="Bad Request")
    content = await run_in_threadpool(
        _invoke,
        request.app,
        "list_instruments",
        asset_class,
        params.get("q"),
        params.get("categoryId"),
        _int_param(params, "page", 0),
        _int_param(params, "size", 50),
    )
    return JSONResponse(status_code=200, content=content)


@router.get("/instruments/{instrumentId}")
async def get_instrument(request: Request, instrumentId: str) -> JSONResponse:
    content = await run_in_threadpool(_invoke, request.app, "get_instrument", instrumentId)
    return JSONResponse(status_code=200, content=content)