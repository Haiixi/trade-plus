from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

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
