"""Binance Spot TESTNET MARKET orders via httpx + HMAC SHA256."""

from __future__ import annotations

import hashlib
import hmac
import os
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

import httpx

TESTNET_BASE_URL = "https://testnet.binance.vision"
MAINNET_BASE_URL = "https://api.binance.com"
ORDER_PATH = "/api/v3/order"


class LiveBrokerError(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class MarketFill:
    venue_order_id: str
    fill_qty: Decimal
    fill_price: Decimal


@dataclass(frozen=True)
class OrderQuery:
    status: str
    fill: MarketFill | None = None


def live_trading_enabled() -> bool:
    return os.environ.get("TRADEPULSE_LIVE_TRADING", "").strip() in ("1", "true", "TRUE")


def allow_mainnet() -> bool:
    return os.environ.get("TRADEPULSE_ALLOW_MAINNET", "").strip() in ("1", "true", "TRUE")


def parse_binance_spot_symbol(instrument_id: str) -> str:
    parts = str(instrument_id).split(":")
    if len(parts) != 3 or parts[0].upper() != "BINANCE" or parts[1].upper() != "SPOT":
        raise LiveBrokerError(f"unsupported instrument_id: {instrument_id}")
    symbol = parts[2].replace("-", "").strip().upper()
    if not symbol:
        raise LiveBrokerError(f"unsupported instrument_id: {instrument_id}")
    return symbol


def _decimal_str(value: Decimal) -> str:
    formatted = format(value, "f")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted or "0"


def _signed_params(api_secret: str, params: dict[str, Any]) -> dict[str, Any]:
    query = urlencode(params)
    signature = hmac.new(
        api_secret.encode("utf-8"),
        query.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return {**params, "signature": signature}


def _okx_venue(venue: str) -> bool:
    return str(venue).upper().startswith("OKX")


def _require_live_base_url(venue: str, network: str) -> str:
    if _okx_venue(venue):
        raise LiveBrokerError("OKX_BROKER_NOT_ENABLED")
    if not live_trading_enabled():
        raise LiveBrokerError("LIVE_TRADING_DISABLED")
    if str(venue).upper() != "BINANCE":
        raise LiveBrokerError(f"UNSUPPORTED_VENUE:{venue}")
    network_u = str(network).upper()
    if network_u == "MAINNET" and not allow_mainnet():
        raise LiveBrokerError("MAINNET_NOT_ALLOWED")
    if network_u not in ("TESTNET", "MAINNET"):
        raise LiveBrokerError(f"UNSUPPORTED_NETWORK:{network}")
    return MAINNET_BASE_URL if network_u == "MAINNET" else TESTNET_BASE_URL


def parse_fill(payload: dict[str, Any]) -> MarketFill:
    order_id = payload.get("orderId")
    if order_id is None:
        raise LiveBrokerError("BINANCE_RESPONSE_MISSING_ORDER_ID")
    fills = payload.get("fills") or []
    total_qty = Decimal("0")
    total_quote = Decimal("0")
    for fill in fills:
        try:
            qty = Decimal(str(fill.get("qty", "0")))
            price = Decimal(str(fill.get("price", "0")))
        except (InvalidOperation, ValueError) as ex:
            raise LiveBrokerError("BINANCE_RESPONSE_BAD_FILL") from ex
        total_qty += qty
        total_quote += qty * price
    if total_qty > 0:
        return MarketFill(str(order_id), total_qty, total_quote / total_qty)
    try:
        executed = Decimal(str(payload.get("executedQty") or "0"))
        quote = Decimal(str(payload.get("cummulativeQuoteQty") or "0"))
    except (InvalidOperation, ValueError) as ex:
        raise LiveBrokerError("BINANCE_RESPONSE_BAD_CUMULATIVE") from ex
    if executed <= 0:
        raise LiveBrokerError("BINANCE_RESPONSE_NO_FILL")
    return MarketFill(str(order_id), executed, quote / executed)


def parse_order_query(payload: dict[str, Any]) -> OrderQuery:
    status = str(payload.get("status") or "").upper()
    if not status:
        raise LiveBrokerError("BINANCE_RESPONSE_MISSING_STATUS")
    fill = parse_fill(payload) if status == "FILLED" else None
    return OrderQuery(status=status, fill=fill)


def _request_json(
    *,
    method: str,
    url: str,
    params: dict[str, Any],
    api_key: str,
    client: httpx.Client | None,
) -> dict[str, Any]:
    close_client = client is None
    http = client or httpx.Client(timeout=10.0)
    try:
        response = http.request(
            method,
            url,
            params=params,
            headers={"X-MBX-APIKEY": api_key},
        )
    except httpx.HTTPError as ex:
        raise LiveBrokerError(f"BINANCE_HTTP:{ex}") from ex
    finally:
        if close_client:
            http.close()

    if response.status_code != 200:
        body = (response.text or "")[:500]
        raise LiveBrokerError(f"BINANCE_{response.status_code}:{body}")
    try:
        payload = response.json()
    except ValueError as ex:
        raise LiveBrokerError("BINANCE_RESPONSE_NOT_JSON") from ex
    if not isinstance(payload, dict):
        raise LiveBrokerError("BINANCE_RESPONSE_NOT_OBJECT")
    return payload


def place_market_order(
    *,
    venue: str,
    network: str,
    api_key: str,
    api_secret: str,
    instrument_id: str,
    side: str,
    quantity: Decimal,
    client: httpx.Client | None = None,
) -> MarketFill:
    base = _require_live_base_url(venue, network)
    symbol = parse_binance_spot_symbol(instrument_id)
    side_u = str(side).upper()
    if side_u not in ("BUY", "SELL"):
        raise LiveBrokerError(f"unsupported side: {side}")

    params = _signed_params(
        api_secret,
        {
            "symbol": symbol,
            "side": side_u,
            "type": "MARKET",
            "quantity": _decimal_str(quantity),
            "timestamp": int(time.time() * 1000),
        },
    )
    payload = _request_json(
        method="POST",
        url=f"{base}{ORDER_PATH}",
        params=params,
        api_key=api_key,
        client=client,
    )
    return parse_fill(payload)


def query_order(
    *,
    venue: str,
    network: str,
    api_key: str,
    api_secret: str,
    instrument_id: str,
    venue_order_id: str,
    client: httpx.Client | None = None,
) -> OrderQuery:
    base = _require_live_base_url(venue, network)
    symbol = parse_binance_spot_symbol(instrument_id)
    params = _signed_params(
        api_secret,
        {
            "symbol": symbol,
            "orderId": str(venue_order_id),
            "timestamp": int(time.time() * 1000),
        },
    )
    payload = _request_json(
        method="GET",
        url=f"{base}{ORDER_PATH}",
        params=params,
        api_key=api_key,
        client=client,
    )
    return parse_order_query(payload)
