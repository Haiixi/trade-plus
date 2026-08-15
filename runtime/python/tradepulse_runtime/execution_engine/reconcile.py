"""Reconcile LIVE SUBMITTED orders against Binance / OKX Spot REST."""

from __future__ import annotations

import logging
from typing import Any, Literal

import httpx

from tradepulse_runtime.execution_engine import db, live_broker, secrets_crypto
from tradepulse_runtime.execution_engine.engine import apply_live_fill

logger = logging.getLogger(__name__)

TERMINAL_REJECT_STATUSES = frozenset(
    {"CANCELED", "CANCELLED", "EXPIRED", "REJECTED", "EXPIRED_IN_MATCH"}
)

VenueDecision = Literal["fill", "reject", "pending"]


def venue_decision(status: str) -> VenueDecision:
    upper = str(status).upper()
    if upper == "FILLED":
        return "fill"
    if upper in TERMINAL_REJECT_STATUSES:
        return "reject"
    return "pending"


def reconcile_submitted_live_orders(
    conn: Any,
    *,
    client: httpx.Client | None = None,
    limit: int = 50,
) -> int:
    if not live_broker.live_trading_enabled():
        logger.info("live reconcile skipped: LIVE_TRADING_DISABLED")
        return 0

    orders = db.list_submitted_live_orders(conn, limit=limit)
    updated = 0
    for order in orders:
        try:
            if _reconcile_one(conn, order, client=client):
                updated += 1
        except Exception:  # noqa: BLE001
            conn.rollback()
            logger.exception("reconcile order %s failed", order.get("id"))
    return updated


def _reconcile_one(
    conn: Any,
    order: dict[str, Any],
    *,
    client: httpx.Client | None,
) -> bool:
    order_id = int(order["id"])
    connection_id = order.get("connection_id")
    venue_order_id = order.get("venue_order_id")
    if connection_id is None or not venue_order_id:
        logger.info("order %s reconcile skip: missing connection or venue_order_id", order_id)
        return False

    secret_row = db.load_connection_secret(conn, int(connection_id))
    if secret_row is None:
        logger.info("order %s reconcile skip: connection secrets not found", order_id)
        return False

    network = str(secret_row.get("network") or "")
    venue = str(secret_row.get("venue") or "")
    venue_u = venue.upper()
    needs_mainnet_gate = network.upper() == "MAINNET" and venue_u != "OKX_DEMO"
    if needs_mainnet_gate and not live_broker.allow_mainnet():
        logger.info("order %s reconcile skip: MAINNET_NOT_ALLOWED", order_id)
        return False

    try:
        api_key = secrets_crypto.open(str(secret_row["api_key_enc"]))
        api_secret = secrets_crypto.open(str(secret_row["api_secret_enc"]))
        passphrase = None
        if venue_u.startswith("OKX"):
            enc = secret_row.get("passphrase_enc")
            if not enc:
                logger.info("order %s reconcile skip: OKX_PASSPHRASE_MISSING", order_id)
                return False
            passphrase = secrets_crypto.open(str(enc))
    except secrets_crypto.CryptoError as ex:
        logger.info("order %s reconcile skip: decrypt failed: %s", order_id, ex)
        return False

    try:
        queried = live_broker.query_order(
            venue=venue,
            network=network,
            api_key=api_key,
            api_secret=api_secret,
            passphrase=passphrase,
            instrument_id=str(order["instrument_id"]),
            venue_order_id=str(venue_order_id),
            client=client,
        )
    except live_broker.LiveBrokerError as ex:
        logger.info("order %s reconcile query failed: %s", order_id, ex.reason)
        return False

    return apply_venue_decision(
        conn,
        order,
        queried.status,
        queried.fill,
        venue=live_broker.live_order_venue(venue),
    )


def apply_venue_decision(
    conn: Any,
    order: dict[str, Any],
    status: str,
    fill: live_broker.MarketFill | None,
    *,
    venue: str,
) -> bool:
    """Apply FILLED / terminal-reject bookkeeping shared by REST reconcile and WS."""
    decision = venue_decision(status)
    order_id = int(order["id"])
    if decision == "pending":
        return False
    if decision == "reject":
        db.reject_order(conn, order_id, f"VENUE_{status}")
        conn.commit()
        logger.info("order %s REJECTED: VENUE_%s", order_id, status)
        return True
    if fill is None:
        logger.info("order %s skip: FILLED without parseable fill", order_id)
        return False
    apply_live_fill(conn, order, fill, venue=venue)
    return True
