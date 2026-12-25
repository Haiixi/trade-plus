"""Binance user data stream (listenKey) for SUBMITTED LIVE fills.

On when TRADEPULSE_LIVE_TRADING=1 (or TRADEPULSE_BINANCE_USER_STREAM=1);
set TRADEPULSE_BINANCE_USER_STREAM=0 to force off. REST 60s reconcile stays
the source of truth; this is the fast path.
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

import httpx
import websockets

from tradepulse_runtime.execution_engine import db, live_broker, secrets_crypto
from tradepulse_runtime.execution_engine.live_broker import LiveBrokerError, MarketFill
from tradepulse_runtime.execution_engine.reconcile import apply_venue_decision

logger = logging.getLogger(__name__)

USER_DATA_STREAM_PATH = "/api/v3/userDataStream"
TESTNET_WS_BASE = "wss://stream.testnet.binance.vision"
MAINNET_WS_BASE = "wss://stream.binance.com:9443"


@dataclass(frozen=True)
class ExecutionEvent:
    venue_order_id: str
    status: str
    fill: MarketFill | None = None


@dataclass
class _Session:
    connection_id: int
    network: str
    api_key: str
    listen_key: str
    last_put: float


def user_stream_enabled() -> bool:
    """On when LIVE trading is enabled, unless explicitly disabled with =0."""
    raw = os.environ.get("TRADEPULSE_BINANCE_USER_STREAM", "").strip()
    if raw in ("0", "false", "FALSE", "off", "OFF"):
        return False
    if raw in ("1", "true", "TRUE", "on", "ON"):
        return True
    return live_broker.live_trading_enabled()


def listen_key_put_sec() -> float:
    raw = os.environ.get("BINANCE_LISTEN_KEY_PUT_SEC", "")
    if raw is None or raw == "":
        return 1800.0
    return float(raw)


def binance_ws_base(network: str) -> str:
    override = os.environ.get("TRADEPULSE_BINANCE_WS_BASE", "").strip()
    if override:
        return override.rstrip("/")
    network_u = str(network).upper()
    if network_u == "MAINNET":
        if not live_broker.allow_mainnet():
            raise LiveBrokerError("MAINNET_NOT_ALLOWED")
        return MAINNET_WS_BASE
    return TESTNET_WS_BASE


def binance_ws_url(listen_key: str, network: str) -> str:
    return f"{binance_ws_base(network)}/ws/{listen_key}"


def _rest_base(network: str) -> str:
    if not live_broker.live_trading_enabled():
        raise LiveBrokerError("LIVE_TRADING_DISABLED")
    network_u = str(network).upper()
    if network_u == "MAINNET":
        if not live_broker.allow_mainnet():
            raise LiveBrokerError("MAINNET_NOT_ALLOWED")
        return live_broker.MAINNET_BASE_URL
    if network_u != "TESTNET":
        raise LiveBrokerError(f"UNSUPPORTED_NETWORK:{network}")
    return live_broker.TESTNET_BASE_URL


def _stream_request(
    *,
    method: str,
    network: str,
    api_key: str,
    params: dict[str, Any] | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    base = _rest_base(network)
    close_client = client is None
    http = client or httpx.Client(timeout=10.0)
    try:
        response = http.request(
            method,
            f"{base}{USER_DATA_STREAM_PATH}",
            params=params or {},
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
    if not (response.text or "").strip():
        return {}
    try:
        payload = response.json()
    except ValueError as ex:
        raise LiveBrokerError("BINANCE_RESPONSE_NOT_JSON") from ex
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise LiveBrokerError("BINANCE_RESPONSE_NOT_OBJECT")
    return payload


def create_listen_key(
    api_key: str,
    network: str,
    *,
    client: httpx.Client | None = None,
) -> str:
    payload = _stream_request(
        method="POST", network=network, api_key=api_key, client=client
    )
    key = payload.get("listenKey")
    if not key:
        raise LiveBrokerError("BINANCE_RESPONSE_MISSING_LISTEN_KEY")
    return str(key)


def keepalive_listen_key(
    api_key: str,
    listen_key: str,
    network: str,
    *,
    client: httpx.Client | None = None,
) -> None:
    _stream_request(
        method="PUT",
        network=network,
        api_key=api_key,
        params={"listenKey": listen_key},
        client=client,
    )


def parse_execution_report(payload: Any) -> ExecutionEvent | None:
    if not isinstance(payload, dict):
        return None
    if str(payload.get("e") or "") != "executionReport":
        return None
    order_id = payload.get("i")
    if order_id is None or str(order_id) == "":
        return None
    status = str(payload.get("X") or "").upper()
    if not status:
        return None
    fill = _fill_from_report(str(order_id), payload) if status == "FILLED" else None
    return ExecutionEvent(venue_order_id=str(order_id), status=status, fill=fill)


def _fill_from_report(venue_order_id: str, payload: dict[str, Any]) -> MarketFill | None:
    try:
        qty = Decimal(str(payload.get("z") or "0"))
        quote = Decimal(str(payload.get("Z") or "0"))
    except (InvalidOperation, ValueError):
        return None
    if qty <= 0:
        return None
    if quote > 0:
        return MarketFill(venue_order_id, qty, quote / qty)
    try:
        last = Decimal(str(payload.get("L") or "0"))
    except (InvalidOperation, ValueError):
        return None
    if last <= 0:
        return None
    return MarketFill(venue_order_id, qty, last)


def handle_user_stream_event(conn: Any, payload: Any) -> bool:
    event = parse_execution_report(payload)
    if event is None:
        return False
    order = db.find_submitted_live_order_by_venue_order_id(conn, event.venue_order_id)
    if order is None:
        return False
    if str(order.get("venue") or "").upper() == "DEEPCOIN":
        return False
    return apply_venue_decision(
        conn,
        order,
        event.status,
        event.fill,
        venue=live_broker.live_order_venue(str(order.get("venue") or "BINANCE")),
    )


def maybe_start_user_stream_thread() -> threading.Thread | None:
    if not user_stream_enabled() or not live_broker.live_trading_enabled():
        logger.info("binance user stream disabled")
        return None
    thread = threading.Thread(
        target=_thread_main, name="binance-user-stream", daemon=True
    )
    thread.start()
    logger.info("binance user stream thread started")
    return thread


def _thread_main() -> None:
    while True:
        try:
            asyncio.run(_supervise())
        except Exception:  # noqa: BLE001
            logger.exception("binance user stream crashed; reconnecting")
        time.sleep(5)


async def _supervise() -> None:
    sessions: dict[int, _Session] = {}
    tasks: dict[int, asyncio.Task[None]] = {}
    while True:
        wanted = await asyncio.to_thread(_load_binance_submitted_connections)
        for cid in list(sessions):
            if cid not in wanted:
                task = tasks.pop(cid, None)
                if task is not None:
                    task.cancel()
                sessions.pop(cid, None)
                logger.info("user stream dropped connection_id=%s (no SUBMITTED)", cid)

        put_sec = listen_key_put_sec()
        now = time.monotonic()
        for cid, meta in wanted.items():
            session = sessions.get(cid)
            if session is None:
                try:
                    listen_key = await asyncio.to_thread(
                        create_listen_key, meta.api_key, meta.network
                    )
                except Exception:  # noqa: BLE001
                    logger.exception(
                        "create listenKey failed connection_id=%s", cid
                    )
                    continue
                session = _Session(
                    connection_id=cid,
                    network=meta.network,
                    api_key=meta.api_key,
                    listen_key=listen_key,
                    last_put=time.monotonic(),
                )
                sessions[cid] = session
                tasks[cid] = asyncio.create_task(_ws_loop(session))
                logger.info(
                    "listenKey created connection_id=%s network=%s", cid, meta.network
                )
            elif now - session.last_put >= put_sec:
                try:
                    await asyncio.to_thread(
                        keepalive_listen_key,
                        session.api_key,
                        session.listen_key,
                        session.network,
                    )
                    session.last_put = time.monotonic()
                    logger.info("listenKey keepalive connection_id=%s", cid)
                except Exception:  # noqa: BLE001
                    logger.exception(
                        "listenKey keepalive failed connection_id=%s", cid
                    )
                    task = tasks.pop(cid, None)
                    if task is not None:
                        task.cancel()
                    sessions.pop(cid, None)

        for cid, task in list(tasks.items()):
            if task.done():
                exc = task.exception() if not task.cancelled() else None
                if exc is not None:
                    logger.info(
                        "user stream ws ended connection_id=%s: %s", cid, exc
                    )
                sessions.pop(cid, None)
                tasks.pop(cid, None)

        await asyncio.sleep(5)


@dataclass(frozen=True)
class _ConnMeta:
    connection_id: int
    network: str
    api_key: str


def _load_binance_submitted_connections() -> dict[int, _ConnMeta]:
    out: dict[int, _ConnMeta] = {}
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
            if str(secret.get("venue") or "").upper() != "BINANCE":
                continue
            network = str(secret.get("network") or "")
            if network.upper() == "MAINNET" and not live_broker.allow_mainnet():
                logger.info(
                    "user stream skip connection %s: MAINNET_NOT_ALLOWED",
                    connection_id,
                )
                continue
            try:
                api_key = secrets_crypto.open(str(secret["api_key_enc"]))
            except secrets_crypto.CryptoError as ex:
                logger.info(
                    "user stream skip connection %s: decrypt failed: %s",
                    connection_id,
                    ex,
                )
                continue
            out[connection_id] = _ConnMeta(connection_id, network, api_key)
    return out


async def _ws_loop(session: _Session) -> None:
    url = binance_ws_url(session.listen_key, session.network)
    logger.info(
        "user stream connecting connection_id=%s", session.connection_id
    )
    async with websockets.connect(
        url,
        ping_interval=20,
        ping_timeout=20,
        close_timeout=10,
    ) as socket:
        logger.info("user stream connected connection_id=%s", session.connection_id)
        async for raw in socket:
            await asyncio.to_thread(_dispatch_raw, raw)


def _dispatch_raw(raw: str | bytes) -> None:
    try:
        payload = json.loads(raw)
    except ValueError:
        logger.info("user stream ignore non-json message")
        return
    try:
        with db.connect() as conn:
            handle_user_stream_event(conn, payload)
    except Exception:  # noqa: BLE001
        logger.exception("user stream handle failed")
