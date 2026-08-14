from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


ALLOWED_SYMBOLS = frozenset({"BTCUSDT", "ETHUSDT"})


@dataclass(frozen=True)
class CollectorConfig:
    ingest_base_url: str
    ingest_secret: str
    outbox_path: Path
    symbols: tuple[str, ...]
    interval: str
    binance_rest_url: str
    binance_ws_url: str
    bootstrap_lookback_hours: int
    reconcile_interval_seconds: float
    flush_interval_seconds: float
    request_timeout_seconds: float
    ca_file: str | None

    @classmethod
    def from_env(cls) -> "CollectorConfig":
        ingest_base_url = _required("TRADEPULSE_INGEST_BASE_URL").rstrip("/")
        ingest_secret = _required("TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET")
        symbols = tuple(
            dict.fromkeys(
                value.strip().upper()
                for value in os.getenv("BINANCE_FUTURES_SYMBOLS", "BTCUSDT,ETHUSDT").split(",")
                if value.strip()
            )
        )
        if not symbols or any(symbol not in ALLOWED_SYMBOLS for symbol in symbols):
            raise ValueError("BINANCE_FUTURES_SYMBOLS may only contain BTCUSDT and ETHUSDT")

        interval = os.getenv("BINANCE_FUTURES_INTERVAL", "5m")
        if interval != "5m":
            raise ValueError("BINANCE_FUTURES_INTERVAL currently only supports 5m")

        return cls(
            ingest_base_url=ingest_base_url,
            ingest_secret=ingest_secret,
            outbox_path=Path(
                os.getenv("COLLECTOR_OUTBOX_PATH", "/var/lib/tradepulse-collector/outbox.sqlite3")
            ),
            symbols=symbols,
            interval=interval,
            binance_rest_url=os.getenv(
                "BINANCE_FUTURES_REST_URL", "https://fapi.binance.com"
            ).rstrip("/"),
            binance_ws_url=os.getenv(
                "BINANCE_FUTURES_WS_URL", "wss://fstream.binance.com"
            ).rstrip("/"),
            bootstrap_lookback_hours=_positive_int("BOOTSTRAP_LOOKBACK_HOURS", 17_568),
            reconcile_interval_seconds=_positive_float("RECONCILE_INTERVAL_SECONDS", 300.0),
            flush_interval_seconds=_positive_float("FLUSH_INTERVAL_SECONDS", 2.0),
            request_timeout_seconds=_positive_float("REQUEST_TIMEOUT_SECONDS", 20.0),
            ca_file=os.getenv("TRADEPULSE_CA_FILE") or None,
        )


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"{name} is required")
    return value


def _positive_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _positive_float(name: str, default: float) -> float:
    value = float(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be positive")
    return value
