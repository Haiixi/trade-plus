from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter(tags=["actuator"])


@router.get("/actuator/health")
def health(request: Request) -> JSONResponse:
    try:
        with request.app.state.store_factory.open() as store:
            store.ping()
            # The Python entry relies on the external Flyway runner; without the
            # migrated schema the service is not ready to replace Java.
            ready = store.schema_ready()
    except Exception:  # noqa: BLE001 - actuator reports DOWN instead of failing the process
        return JSONResponse(status_code=503, content={"status": "DOWN"})
    return JSONResponse(status_code=200 if ready else 503, content={"status": "UP" if ready else "DOWN"})


@router.get("/actuator/info")
def info() -> dict:
    return {}