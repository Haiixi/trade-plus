from fastapi import FastAPI

app = FastAPI(title="TradePulse Python Runtime", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "UP", "contractVersion": "1"}
