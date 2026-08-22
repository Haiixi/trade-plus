from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re


SUPPORTED_VENUES = frozenset({"BINANCE", "OKX"})
SUPPORTED_PRODUCT_TYPES = frozenset({"SPOT", "SWAP"})
DEFAULT_OUTBOX_MAX_ATTEMPTS = 20
BINANCE_SYMBOL = re.compile(r"^[A-Z0-9]{2,32}$")
OKX_SPOT_SYMBOL = re.compile(r"^[A-Z0-9]+-[A-Z0-9]+$")
OKX_SWAP_SYMBOL = re.compile(r"^[A-Z0-9]+-[A-Z0-9]+-SWAP$")


@dataclass(frozen=True)
class CollectorConfig:
    ingest_base_url: str
    ingest_secret: str
    outbox_path: Path
    venue: str
    product_type: str
    symbols: tuple[str, ...]
    interval: str
    rest_url: str
    ws_url: str
    bootstrap_lookback_hours: int
    reconcile_lookback_hours: int
    reconcile_interval_seconds: float
    flush_interval_seconds: float
    request_timeout_seconds: float
    ca_file: str | None
    health_path: Path
    health_max_reconcile_age_seconds: int
    outbox_max_attempts: int = DEFAULT_OUTBOX_MAX_ATTEMPTS

    @classmethod
    def from_env(cls) -> "CollectorConfig":
        ingest_base_url = _required("TRADEPULSE_INGEST_BASE_URL").rstrip("/")
        ingest_secret = (
            os.getenv("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
            or _required("TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET")
        )
        venue = os.getenv("CRYPTO_MARKETDATA_VENUE", "BINANCE").strip().upper()
        product_type = os.getenv("CRYPTO_MARKETDATA_PRODUCT_TYPE", "SWAP").strip().upper()
        if venue not in SUPPORTED_VENUES:
            raise ValueError("CRYPTO_MARKETDATA_VENUE must be BINANCE or OKX")
        if product_type not in SUPPORTED_PRODUCT_TYPES:
            raise ValueError("CRYPTO_MARKETDATA_PRODUCT_TYPE must be SPOT or SWAP")

        default_symbols = _default_symbols(venue, product_type)
        raw_symbols = os.getenv("CRYPTO_MARKETDATA_SYMBOLS")
        if raw_symbols is None and venue == "BINANCE" and product_type == "SWAP":
            raw_symbols = os.getenv("BINANCE_FUTURES_SYMBOLS")
        symbols = tuple(
            dict.fromkeys(
                value.strip().upper()
                for value in (raw_symbols or default_symbols).split(",")
                if value.strip()
            )
        )
        if not symbols or any(not _valid_symbol(venue, product_type, symbol) for symbol in symbols):
            raise ValueError(f"invalid {venue} {product_type} symbol list")

        interval = os.getenv(
            "CRYPTO_MARKETDATA_INTERVAL",
            os.getenv("BINANCE_FUTURES_INTERVAL", "5m"),
        )
        if interval != "5m":
            raise ValueError("crypto marketdata collector currently only supports 5m")

        default_rest_url, default_ws_url = _default_urls(venue, product_type)
        rest_url = os.getenv("CRYPTO_MARKETDATA_REST_URL")
        ws_url = os.getenv("CRYPTO_MARKETDATA_WS_URL")
        if venue == "BINANCE" and product_type == "SWAP":
            rest_url = rest_url or os.getenv("BINANCE_FUTURES_REST_URL")
            ws_url = ws_url or os.getenv("BINANCE_FUTURES_WS_URL")

        return cls(
            ingest_base_url=ingest_base_url,
            ingest_secret=ingest_secret,
            outbox_path=Path(
                os.getenv("COLLECTOR_OUTBOX_PATH", "/var/lib/tradepulse-collector/outbox.sqlite3")
            ),
            venue=venue,
            product_type=product_type,
            symbols=symbols,
            interval=interval,
            rest_url=(rest_url or default_rest_url).rstrip("/"),
            ws_url=(ws_url or default_ws_url).rstrip("/"),
            bootstrap_lookback_hours=_positive_int("BOOTSTRAP_LOOKBACK_HOURS", 17_568),
            reconcile_lookback_hours=_positive_int("RECONCILE_LOOKBACK_HOURS", 72),
            reconcile_interval_seconds=_positive_float("RECONCILE_INTERVAL_SECONDS", 300.0),
            flush_interval_seconds=_positive_float("FLUSH_INTERVAL_SECONDS", 2.0),
            request_timeout_seconds=_positive_float("REQUEST_TIMEOUT_SECONDS", 20.0),
            ca_file=os.getenv("TRADEPULSE_CA_FILE") or None,
            health_path=Path(
                os.getenv("COLLECTOR_HEALTH_PATH", "/var/lib/tradepulse-collector/health.json")
            ),
            health_max_reconcile_age_seconds=_positive_int(
                "HEALTH_MAX_RECONCILE_AGE_SECONDS", 900
            ),
            outbox_max_attempts=_positive_int("OUTBOX_MAX_ATTEMPTS", DEFAULT_OUTBOX_MAX_ATTEMPTS),
        )


def _default_symbols(venue: str, product_type: str) -> str:
    if venue == "OKX":
        suffix = "-SWAP" if product_type == "SWAP" else ""
        return f"BTC-USDT{suffix},ETH-USDT{suffix}"
    return "BTCUSDT,ETHUSDT"


def _default_urls(venue: str, product_type: str) -> tuple[str, str]:
    if venue == "OKX":
        return "https://www.okx.com", "wss://ws.okx.com:8443/ws/v5/business"
    if product_type == "SWAP":
        return "https://fapi.binance.com", "wss://fstream.binance.com"
    return "https://api.binance.com", "wss://stream.binance.com:9443"


def _valid_symbol(venue: str, product_type: str, symbol: str) -> bool:
    if venue == "BINANCE":
        return BINANCE_SYMBOL.fullmatch(symbol) is not None
    pattern = OKX_SWAP_SYMBOL if product_type == "SWAP" else OKX_SPOT_SYMBOL
    return pattern.fullmatch(symbol) is not None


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
