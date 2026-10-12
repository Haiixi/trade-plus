from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from tradepulse_runtime.indicator_compute import IndicatorError
from tradepulse_runtime.indicator_compute import compute_series
from tradepulse_runtime.indicator_compute import validate_source
from tradepulse_runtime.transpile.aiscript import TranspileError
from tradepulse_runtime.transpile.service import transpile

app = FastAPI(title="TradePulse Python Runtime", version="0.1.0")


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


class IndicatorMetaParams(BaseModel):
    key: str
    type: str = "float"
    default: float
    min: float | None = None
    max: float | None = None
    step: float | None = None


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
          response_model_exclude_none=True)
def indicator_validate_endpoint(body: IndicatorValidateRequest) -> IndicatorValidateResponse:
    result = validate_source(body.sourceText)
    meta = IndicatorMeta(**result["meta"]) if result.get("meta") else None
    return IndicatorValidateResponse(status=result["status"], error=result.get("error"), meta=meta)


class IndicatorComputeBar(BaseModel):
    openTime: str
    open: str
    high: str
    low: str
    close: str
    volume: str


class IndicatorComputeRequest(BaseModel):
    sourceText: str
    bars: list[IndicatorComputeBar]
    params: dict[str, float] = Field(default_factory=dict)
    seriesKeys: list[str]
    limit: int | None = None
    timeout: float | None = None
    contractVersion: str = Field(default="1")


class IndicatorPoint(BaseModel):
    openTime: str
    values: dict[str, str]


class IndicatorComputeResponse(BaseModel):
    points: list[IndicatorPoint]


@app.post("/v1/indicators/compute", response_model=IndicatorComputeResponse)
def indicator_compute_endpoint(body: IndicatorComputeRequest) -> IndicatorComputeResponse:
    bars = [b.model_dump() for b in body.bars]
    try:
        points = compute_series(
            body.sourceText,
            bars,
            body.params,
            body.limit,
            set(body.seriesKeys),
            timeout=body.timeout if body.timeout is not None else 5.0,
        )
    except IndicatorError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    return IndicatorComputeResponse(points=points)
