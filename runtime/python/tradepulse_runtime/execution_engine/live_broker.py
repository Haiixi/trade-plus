"""Binance / OKX Spot MARKET orders via httpx + HMAC."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

import httpx

TESTNET_BASE_URL = "https://testnet.binance.vision"
MAINNET_BASE_URL = "https://api.binance.com"
ORDER_PATH = "/api/v3/order"
OKX_DEFAULT_BASE_URL = "https://www.okx.com"
OKX_ORDER_PATH = "/api/v5/trade/order"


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


def parse_okx_spot_symbol(instrument_id: str) -> str:
    parts = str(instrument_id).split(":")
    if len(parts) != 3 or parts[0].upper() != "OKX" or parts[1].upper() != "SPOT":
        raise LiveBrokerError("UNSUPPORTED_INSTRUMENT")
    inst_id = parts[2].strip().upper()
    if not inst_id or "-" not in inst_id:
        raise LiveBrokerError("UNSUPPORTED_INSTRUMENT")
    return inst_id


def live_order_venue(venue: str) -> str:
    venue_u = str(venue).upper()
    if venue_u.startswith("OKX"):
        return "OKX"
    return venue_u


def okx_iso_timestamp(now: datetime | None = None) -> str:
    """Match Java Instant.toString() / OkxSigner.isoTimestamp (UTC, Z, trimmed fraction)."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    micros = moment.microsecond
    if micros == 0:
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    frac = f"{micros:06d}".rstrip("0")
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + f".{frac}Z"


def okx_sign(timestamp: str, method: str, request_path: str, body: str, secret: str) -> str:
    prehash = f"{timestamp}{method.upper()}{request_path}{body or ''}"
    digest = hmac.new(secret.encode("utf-8"), prehash.encode("utf-8"), hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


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


def _okx_base_url() -> str:
    raw = os.environ.get("TRADEPULSE_OKX_BASE_URL", OKX_DEFAULT_BASE_URL).strip()
    return (raw or OKX_DEFAULT_BASE_URL).rstrip("/")


def _okx_simulated(venue: str, network: str) -> bool:
    return str(venue).upper() == "OKX_DEMO" or str(network).upper() == "TESTNET"


def _require_live_base_url(venue: str, network: str) -> str:
    if not live_trading_enabled():
        raise LiveBrokerError("LIVE_TRADING_DISABLED")
    venue_u = str(venue).upper()
    network_u = str(network).upper()
    if network_u not in ("TESTNET", "MAINNET"):
        raise LiveBrokerError(f"UNSUPPORTED_NETWORK:{network}")
    if _okx_venue(venue_u):
        if venue_u == "OKX" and network_u == "MAINNET" and not allow_mainnet():
            raise LiveBrokerError("MAINNET_NOT_ALLOWED")
        return _okx_base_url()
    if venue_u != "BINANCE":
        raise LiveBrokerError(f"UNSUPPORTED_VENUE:{venue}")
    if network_u == "MAINNET" and not allow_mainnet():
        raise LiveBrokerError("MAINNET_NOT_ALLOWED")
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


def parse_okx_fill(row: dict[str, Any]) -> MarketFill:
    order_id = row.get("ordId")
    if order_id is None or str(order_id) == "":
        raise LiveBrokerError("OKX_RESPONSE_MISSING_ORDER_ID")
    try:
        qty = Decimal(str(row.get("accFillSz") or "0"))
        price = Decimal(str(row.get("avgPx") or "0"))
    except (InvalidOperation, ValueError) as ex:
        raise LiveBrokerError("OKX_RESPONSE_BAD_FILL") from ex
    if qty <= 0 or price <= 0:
        raise LiveBrokerError("OKX_RESPONSE_NO_FILL")
    return MarketFill(str(order_id), qty, price)


def parse_okx_order_query(row: dict[str, Any]) -> OrderQuery:
    state = str(row.get("state") or "").lower()
    if not state:
        raise LiveBrokerError("OKX_RESPONSE_MISSING_STATUS")
    mapped = {"filled": "FILLED", "canceled": "CANCELED", "cancelled": "CANCELED"}
    status = mapped.get(state, state.upper())
    fill = parse_okx_fill(row) if status == "FILLED" else None
    return OrderQuery(status=status, fill=fill)


def _okx_data_row(payload: dict[str, Any]) -> dict[str, Any]:
    if str(payload.get("code")) != "0":
        raise LiveBrokerError(f"OKX_API:{payload.get('code')}:{payload.get('msg') or ''}")
    data = payload.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise LiveBrokerError("OKX_RESPONSE_EMPTY_DATA")
    row = data[0]
    scode = row.get("sCode")
    if scode not in (None, "", "0"):
        raise LiveBrokerError(f"OKX_API:{scode}:{row.get('sMsg') or ''}")
    return row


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


def _okx_request_json(
    *,
    method: str,
    url: str,
    request_path: str,
    body: str,
    api_key: str,
    api_secret: str,
    passphrase: str,
    simulated: bool,
    client: httpx.Client | None,
) -> dict[str, Any]:
    timestamp = okx_iso_timestamp()
    sign = okx_sign(timestamp, method, request_path, body, api_secret)
    headers = {
        "OK-ACCESS-KEY": api_key,
        "OK-ACCESS-SIGN": sign,
        "OK-ACCESS-TIMESTAMP": timestamp,
        "OK-ACCESS-PASSPHRASE": passphrase,
        "Content-Type": "application/json",
    }
    if simulated:
        headers["x-simulated-trading"] = "1"

    close_client = client is None
    http = client or httpx.Client(timeout=10.0)
    try:
        response = http.request(
            method,
            url,
            content=body.encode("utf-8") if method.upper() != "GET" else None,
            headers=headers,
        )
    except httpx.HTTPError as ex:
        raise LiveBrokerError(f"OKX_HTTP:{ex}") from ex
    finally:
        if close_client:
            http.close()

    if response.status_code != 200:
        text = (response.text or "")[:500]
        raise LiveBrokerError(f"OKX_{response.status_code}:{text}")
    try:
        payload = response.json()
    except ValueError as ex:
        raise LiveBrokerError("OKX_RESPONSE_NOT_JSON") from ex
    if not isinstance(payload, dict):
        raise LiveBrokerError("OKX_RESPONSE_NOT_OBJECT")
    return payload


def _require_okx_passphrase(passphrase: str | None) -> str:
    if passphrase is None or not str(passphrase).strip():
        raise LiveBrokerError("OKX_PASSPHRASE_MISSING")
    return str(passphrase)


def _place_okx_market(
    *,
    venue: str,
    network: str,
    api_key: str,
    api_secret: str,
    passphrase: str,
    instrument_id: str,
    side: str,
    quantity: Decimal,
    client: httpx.Client | None,
) -> MarketFill:
    base = _require_live_base_url(venue, network)
    inst_id = parse_okx_spot_symbol(instrument_id)
    side_l = str(side).lower()
    if side_l not in ("buy", "sell"):
        raise LiveBrokerError(f"unsupported side: {side}")

    # Spot cash market: sz is the order qty. OKX defaults market-buy sz to quote_ccy;
    # tgtCcy=base_ccy keeps sz in base (BTC) for both buy and sell, matching our qty.
    payload = {
        "instId": inst_id,
        "tdMode": "cash",
        "side": side_l,
        "ordType": "market",
        "sz": _decimal_str(quantity),
        "tgtCcy": "base_ccy",
    }
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    raw = _okx_request_json(
        method="POST",
        url=f"{base}{OKX_ORDER_PATH}",
        request_path=OKX_ORDER_PATH,
        body=body,
        api_key=api_key,
        api_secret=api_secret,
        passphrase=passphrase,
        simulated=_okx_simulated(venue, network),
        client=client,
    )
    return parse_okx_fill(_okx_data_row(raw))


def _query_okx_order(
    *,
    venue: str,
    network: str,
    api_key: str,
    api_secret: str,
    passphrase: str,
    instrument_id: str,
    venue_order_id: str,
    client: httpx.Client | None,
) -> OrderQuery:
    base = _require_live_base_url(venue, network)
    inst_id = parse_okx_spot_symbol(instrument_id)
    query = urlencode({"instId": inst_id, "ordId": str(venue_order_id)})
    request_path = f"{OKX_ORDER_PATH}?{query}"
    raw = _okx_request_json(
        method="GET",
        url=f"{base}{request_path}",
        request_path=request_path,
        body="",
        api_key=api_key,
        api_secret=api_secret,
        passphrase=passphrase,
        simulated=_okx_simulated(venue, network),
        client=client,
    )
    return parse_okx_order_query(_okx_data_row(raw))


def place_market_order(
    *,
    venue: str,
    network: str,
    api_key: str,
    api_secret: str,
    instrument_id: str,
    side: str,
    quantity: Decimal,
    passphrase: str | None = None,
    client: httpx.Client | None = None,
) -> MarketFill:
    if _okx_venue(venue):
        return _place_okx_market(
            venue=venue,
            network=network,
            api_key=api_key,
            api_secret=api_secret,
            passphrase=_require_okx_passphrase(passphrase),
            instrument_id=instrument_id,
            side=side,
            quantity=quantity,
            client=client,
        )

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
    passphrase: str | None = None,
    client: httpx.Client | None = None,
) -> OrderQuery:
    if _okx_venue(venue):
        return _query_okx_order(
            venue=venue,
            network=network,
            api_key=api_key,
            api_secret=api_secret,
            passphrase=_require_okx_passphrase(passphrase),
            instrument_id=instrument_id,
            venue_order_id=venue_order_id,
            client=client,
        )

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
