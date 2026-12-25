"""OKX private WebSocket (login + orders channel) for SUBMITTED LIVE fills.

On when TRADEPULSE_LIVE_TRADING=1 (or TRADEPULSE_OKX_PRIVATE_WS=1);
set TRADEPULSE_OKX_PRIVATE_WS=0 to force off. REST 60s reconcile stays the
source of truth; this is the fast path.

DEMO / TESTNET: connect the same private WS URL with demo-trading API keys.
OKX REST uses header x-simulated-trading; that header is not applied on this
WebSocket. Override TRADEPULSE_OKX_WS_URL (e.g. wspap) when a separate demo
endpoint is required. OKX_DEMO still connects; MAINNET is gated only for
venue=OKX (not DEMO) via TRADEPULSE_ALLOW_MAINNET.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

import websockets

from tradepulse_runtime.execution_engine import db, live_broker, secrets_crypto
from tradepulse_runtime.execution_engine.live_broker import LiveBrokerError, MarketFill
from tradepulse_runtime.execution_engine.reconcile import apply_venue_decision
from tradepulse_runtime.execution_engine.user_stream import ExecutionEvent

logger = logging.getLogger(__name__)

OKX_PRIVATE_WS_URL = "wss://ws.okx.com:8443/ws/v5/private"
OKX_WS_LOGIN_PATH = "/users/self/verify"

_STATE_MAP = {
    "filled": "FILLED",
    "canceled": "CANCELED",
    "cancelled": "CANCELED",
    "rejected": "REJECTED",
}


@dataclass
class _Session:
    connection_id: int
    venue: str
    network: str
    api_key: str
    api_secret: str
    passphrase: str


def okx_private_ws_enabled() -> bool:
    """On when LIVE trading is enabled, unless explicitly disabled with =0."""
    raw = os.environ.get("TRADEPULSE_OKX_PRIVATE_WS", "").strip()
    if raw in ("0", "false", "FALSE", "off", "OFF"):
        return False
    if raw in ("1", "true", "TRUE", "on", "ON"):
        return True
    return live_broker.live_trading_enabled()


def okx_ws_url(venue: str, network: str) -> str:
    override = os.environ.get("TRADEPULSE_OKX_WS_URL", "").strip()
    if override:
        return override.rstrip("/")
    venue_u = str(venue).upper()
    network_u = str(network).upper()
    if venue_u == "OKX" and network_u == "MAINNET" and not live_broker.allow_mainnet():
        raise LiveBrokerError("MAINNET_NOT_ALLOWED")
    return OKX_PRIVATE_WS_URL


def okx_login_payload(
    *,
    api_key: str,
    api_secret: str,
    passphrase: str,
    timestamp: str,
) -> dict[str, Any]:
    sign = live_broker.okx_sign(timestamp, "GET", OKX_WS_LOGIN_PATH, "", api_secret)
    return {
        "op": "login",
        "args": [
            {
                "apiKey": api_key,
                "passphrase": passphrase,
                "timestamp": str(timestamp),
                "sign": sign,
            }
        ],
    }


def okx_subscribe_orders_payload() -> dict[str, Any]:
    return {"op": "subscribe", "args": [{"channel": "orders", "instType": "SPOT"}]}


def parse_okx_order_push(payload: Any) -> list[ExecutionEvent]:
    if not isinstance(payload, dict):
        return []
    arg = payload.get("arg")
    if not isinstance(arg, dict) or str(arg.get("channel") or "") != "orders":
        return []
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    events: list[ExecutionEvent] = []
    for row in data:
        event = _event_from_row(row)
        if event is not None:
            events.append(event)
    return events


def _event_from_row(row: Any) -> ExecutionEvent | None:
    if not isinstance(row, dict):
        return None
    order_id = row.get("ordId")
    if order_id is None or str(order_id) == "":
        return None
    state = str(row.get("state") or "").lower()
    if not state:
        return None
    status = _STATE_MAP.get(state, state.upper())
    fill = _fill_from_row(str(order_id), row) if status == "FILLED" else None
    return ExecutionEvent(venue_order_id=str(order_id), status=status, fill=fill)


def _fill_from_row(venue_order_id: str, row: dict[str, Any]) -> MarketFill | None:
    try:
        qty = Decimal(str(row.get("accFillSz") or "0"))
        price = Decimal(str(row.get("avgPx") or "0"))
    except (InvalidOperation, ValueError):
        return None
    if qty <= 0 or price <= 0:
        return None
    return MarketFill(venue_order_id, qty, price)


def handle_okx_user_stream_event(conn: Any, payload: Any) -> bool:
    events = parse_okx_order_push(payload)
    applied = False
    for event in events:
        order = db.find_submitted_live_order_by_venue_order_id(conn, event.venue_order_id)
        if order is None:
            continue
        if str(order.get("venue") or "").upper() == "DEEPCOIN":
            continue
        if apply_venue_decision(
            conn,
            order,
            event.status,
            event.fill,
            venue=live_broker.live_order_venue(str(order.get("venue") or "OKX")),
        ):
            applied = True
    return applied


def maybe_start_okx_user_stream_thread() -> threading.Thread | None:
    if not okx_private_ws_enabled() or not live_broker.live_trading_enabled():
        logger.info("okx private ws disabled")
        return None
    thread = threading.Thread(
        target=_thread_main, name="okx-private-ws", daemon=True
    )
    thread.start()
    logger.info("okx private ws thread started")
    return thread


def _thread_main() -> None:
    while True:
        try:
            asyncio.run(_supervise())
        except Exception:  # noqa: BLE001
            logger.exception("okx private ws crashed; reconnecting")
        time.sleep(5)


async def _supervise() -> None:
    sessions: dict[int, _Session] = {}
    tasks: dict[int, asyncio.Task[None]] = {}
    while True:
        wanted = await asyncio.to_thread(_load_okx_submitted_connections)
        for cid in list(sessions):
            if cid not in wanted:
                task = tasks.pop(cid, None)
                if task is not None:
                    task.cancel()
                sessions.pop(cid, None)
                logger.info("okx private ws dropped connection_id=%s (no SUBMITTED)", cid)

        for cid, meta in wanted.items():
            if cid in sessions:
                continue
            sessions[cid] = meta
            tasks[cid] = asyncio.create_task(_ws_loop(meta))
            logger.info(
                "okx private ws starting connection_id=%s venue=%s network=%s",
                cid,
                meta.venue,
                meta.network,
            )

        for cid, task in list(tasks.items()):
            if task.done():
                exc = task.exception() if not task.cancelled() else None
                if exc is not None:
                    logger.info("okx private ws ended connection_id=%s: %s", cid, exc)
                sessions.pop(cid, None)
                tasks.pop(cid, None)

        await asyncio.sleep(5)


def _load_okx_submitted_connections() -> dict[int, _Session]:
    out: dict[int, _Session] = {}
    with db.connect() as conn:
        orders = db.list_submitted_live_orders(conn, limit=200)
        seen: set[int] = set()
        for order in orders:
            cid = order.get("connection_id")
            if cid is None:
                continue
            connection_id = int(cid)
            if connection_id in seen:
                continue
            seen.add(connection_id)
            secret = db.load_connection_secret(conn, connection_id)
            if secret is None:
                continue
            venue = str(secret.get("venue") or "").upper()
            if not venue.startswith("OKX"):
                continue
            network = str(secret.get("network") or "")
            needs_mainnet_gate = network.upper() == "MAINNET" and venue != "OKX_DEMO"
            if needs_mainnet_gate and not live_broker.allow_mainnet():
                logger.info(
                    "okx private ws skip connection %s: MAINNET_NOT_ALLOWED",
                    connection_id,
                )
                continue
            enc_pass = secret.get("passphrase_enc")
            if not enc_pass:
                logger.info(
                    "okx private ws skip connection %s: OKX_PASSPHRASE_MISSING",
                    connection_id,
                )
                continue
            try:
                api_key = secrets_crypto.open(str(secret["api_key_enc"]))
                api_secret = secrets_crypto.open(str(secret["api_secret_enc"]))
                passphrase = secrets_crypto.open(str(enc_pass))
            except secrets_crypto.CryptoError as ex:
                logger.info(
                    "okx private ws skip connection %s: decrypt failed: %s",
                    connection_id,
                    ex,
                )
                continue
            out[connection_id] = _Session(
                connection_id=connection_id,
                venue=venue,
                network=network,
                api_key=api_key,
                api_secret=api_secret,
                passphrase=passphrase,
            )
    return out


def _login_ok(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    return str(payload.get("event") or "") == "login" and str(payload.get("code") or "") == "0"


async def _ws_loop(session: _Session) -> None:
    url = okx_ws_url(session.venue, session.network)
    logger.info("okx private ws connecting connection_id=%s", session.connection_id)
    async with websockets.connect(
        url,
        ping_interval=20,
        ping_timeout=20,
        close_timeout=10,
    ) as socket:
        timestamp = str(int(time.time()))
        login = okx_login_payload(
            api_key=session.api_key,
            api_secret=session.api_secret,
            passphrase=session.passphrase,
            timestamp=timestamp,
        )
        await socket.send(json.dumps(login))
        raw = await socket.recv()
        try:
            ack = json.loads(raw)
        except ValueError as ex:
            raise LiveBrokerError("OKX_WS_LOGIN_NOT_JSON") from ex
        if not _login_ok(ack):
            raise LiveBrokerError(f"OKX_WS_LOGIN_FAILED:{ack}")
        await socket.send(json.dumps(okx_subscribe_orders_payload()))
        logger.info("okx private ws connected connection_id=%s", session.connection_id)
        async for raw in socket:
            if raw in ("ping", b"ping"):
                await socket.send("pong")
                continue
            await asyncio.to_thread(_dispatch_raw, raw)


def _dispatch_raw(raw: str | bytes) -> None:
    try:
        payload = json.loads(raw)
    except ValueError:
        logger.info("okx private ws ignore non-json message")
        return
    try:
        with db.connect() as conn:
            handle_okx_user_stream_event(conn, payload)
    except Exception:  # noqa: BLE001
        logger.exception("okx private ws handle failed")
