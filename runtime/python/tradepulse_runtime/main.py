from __future__ import annotations

import os

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from tradepulse_runtime.indicator_compute import IndicatorError
from tradepulse_runtime.indicator_compute import IndicatorRuntimeUnavailable
from tradepulse_runtime.indicator_compute import compute_series_isolated
from tradepulse_runtime.indicator_compute import validate_source_isolated
from tradepulse_runtime.transpile.aiscript import TranspileError
from tradepulse_runtime.transpile.service import transpile

app = FastAPI(title="TradePulse Python Runtime", version="0.1.0")

_RUNTIME_TOKEN = os.environ.get("TRADEPULSE_RUNTIME_TOKEN", "")


async def require_runtime_token(x_runtime_token: str = Header(default="")) -> None:
    """与 Java 侧共享的内网 token；未配置（本地开发）时不设防。"""
    if _RUNTIME_TOKEN and x_runtime_token != _RUNTIME_TOKEN:
        raise HTTPException(status_code=403, detail="invalid runtime token")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP", "contractVersion": "1"}


class TranspileRequest(BaseModel):
    dialect: str
    sourceText: str = Field(default="")
    contractVersion: str = Field(default="1")


class TranspileResponse(BaseModel):
    executableSource: str
    contractVersion: str = "1"


@app.post("/v1/transpile", response_model=TranspileResponse)
def transpile_endpoint(body: TranspileRequest) -> TranspileResponse:
    try:
        executable = transpile(body.dialect, body.sourceText)
    except TranspileError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    return TranspileResponse(executableSource=executable, contractVersion="1")


class IndicatorValidateRequest(BaseModel):
    sourceText: str
    contractVersion: str = Field(default="1")


class IndicatorTranspileRequest(BaseModel):
    sourceText: str = Field(max_length=262144)
    dialect: str = Field(default="AUTO")
    contractVersion: str = Field(default="1")


class IndicatorMetaParams(BaseModel):
    key: str
    type: str = "float"
    default: int | float
    min: int | float | None = None
    max: int | float | None = None
    step: int | float | None = None


class IndicatorSeriesSpec(BaseModel):
    key: str
    type: str = "line"
    color: str | None = None


class IndicatorMeta(BaseModel):
    overlay: bool = False
    warmup: int = 250
    params: list[IndicatorMetaParams] = []
    series: list[IndicatorSeriesSpec] = []


class IndicatorValidateResponse(BaseModel):
    status: str
    error: str | None = None
    meta: IndicatorMeta | None = None


@app.post("/v1/indicators/validate", response_model=IndicatorValidateResponse,
          response_model_exclude_none=True, dependencies=[Depends(require_runtime_token)])
def indicator_validate_endpoint(body: IndicatorValidateRequest) -> IndicatorValidateResponse:
    # 用户代码只在可终止的 worker 进程里试跑，不在本服务进程执行（评审 E2）
    result = validate_source_isolated(body.sourceText)
    meta = IndicatorMeta(**result["meta"]) if result.get("meta") else None
    return IndicatorValidateResponse(status=result["status"], error=result.get("error"), meta=meta)


@app.post("/v1/indicators/transpile", dependencies=[Depends(require_runtime_token)])
def indicator_transpile_endpoint(body: IndicatorTranspileRequest) -> dict:
    from tradepulse_runtime.indicator_transpile import transpile

    return transpile(body.sourceText, body.dialect)


class ChartStrategyTranspileRequest(BaseModel):
    sourceText: str = Field(max_length=262144)
    contractVersion: str = Field(default="1")


@app.post("/v1/chart-strategy/transpile", dependencies=[Depends(require_runtime_token)])
def chart_strategy_transpile_endpoint(body: ChartStrategyTranspileRequest) -> dict:
    """Pine v5 策略原稿 → 图表策略脚本（AC-06）。纯静态转译，不执行用户代码。"""
    from tradepulse_runtime.chart_strategy_transpile import transpile_strategy

    return transpile_strategy(body.sourceText)


class IndicatorComputeBar(BaseModel):
    openTime: str = Field(max_length=64)
    open: str = Field(max_length=64)
    high: str = Field(max_length=64)
    low: str = Field(max_length=64)
    close: str = Field(max_length=64)
    volume: str = Field(max_length=64)


class IndicatorComputeRequest(BaseModel):
    sourceText: str
    bars: list[IndicatorComputeBar] = Field(max_length=50_000)
    # int 保持 int（pydantic smart union）；float 亦可
    params: dict[str, int | float] = Field(default_factory=dict)
    seriesKeys: list[str]
    limit: int | None = None
    # 服务端钳制，不信任调用方传入的超时
    timeout: float | None = Field(default=None, ge=0.1, le=10)
    contractVersion: str = Field(default="1")


class IndicatorPoint(BaseModel):
    openTime: str
    values: dict[str, str]


class IndicatorComputeResponse(BaseModel):
    points: list[IndicatorPoint]


@app.post("/v1/indicators/compute", response_model=IndicatorComputeResponse,
          dependencies=[Depends(require_runtime_token)])
def indicator_compute_endpoint(body: IndicatorComputeRequest) -> IndicatorComputeResponse:
    bars = [b.model_dump() for b in body.bars]
    try:
        # 计算在独立、可终止的 worker 进程里执行：超时即杀进程并回收，
        # 不占用服务进程线程，也读不到服务进程的环境变量（评审 E2）。
        points = compute_series_isolated(
            body.sourceText,
            bars,
            body.params,
            body.limit,
            set(body.seriesKeys),
            timeout=min(body.timeout or 5.0, 10.0),
        )
    except IndicatorRuntimeUnavailable as ex:
        # 基础设施故障：非 4xx，让 Java 侧的子进程兜底通道接手
        raise HTTPException(status_code=503, detail=str(ex)) from ex
    except IndicatorError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    return IndicatorComputeResponse(points=points)
