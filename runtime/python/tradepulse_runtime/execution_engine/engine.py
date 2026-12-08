"""Process a single claimed PAPER or LIVE order."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from tradepulse_runtime.execution_engine import db, live_broker, matching, secrets_crypto
from tradepulse_runtime.execution_engine import risk as risk_mod

logger = logging.getLogger(__name__)


def process_order(conn: Any, order: dict[str, Any]) -> None:
    mode = str(order.get("mode") or "PAPER").upper()
    order_type = str(order.get("order_type") or "MARKET").upper()
    if order_type == "LIMIT" and mode == "LIVE":
        db.reject_order(conn, int(order["id"]), "LIMIT_LIVE_NOT_ENABLED")
        conn.commit()
        logger.info("order %s REJECTED: LIMIT_LIVE_NOT_ENABLED", order["id"])
        return
    if mode == "LIVE":
        process_live_order(conn, order)
        return
    _process_paper_order(conn, order)


def _match_side(
    side: str,
    cash: Decimal,
    pos_qty: Decimal,
    pos_avg: Decimal,
    qty: Decimal,
    price: Decimal,
    asset_class: str,
) -> matching.MatchResult:
    if side == "BUY":
        return matching.apply_buy(
            cash, pos_qty, pos_avg, qty, price, asset_class=asset_class
        )
    if side == "SELL":
        return matching.apply_sell(
            cash, pos_qty, pos_avg, qty, price, asset_class=asset_class
        )
    return None, f"unsupported side: {side}"


def _process_paper_order(conn: Any, order: dict[str, Any]) -> None:
    order_id = int(order["id"])
    account_id = int(order["account_id"])
    instrument_id = str(order["instrument_id"])
    side = str(order["side"]).upper()
    qty = Decimal(str(order["quantity"]))
    order_type = str(order.get("order_type") or "MARKET").upper()
    asset_class = str(
        order.get("instrument_asset_class") or order.get("account_asset_class")
    )
    allocation_id = order.get("allocation_id")

    try:
        if order_type == "LIMIT":
            raw_limit = order.get("limit_price")
            if raw_limit is None:
                db.reject_order(conn, order_id, "limit_price is required")
                conn.commit()
                logger.info("order %s REJECTED: limit_price is required", order_id)
                return
            limit_price = Decimal(str(raw_limit))
            close = db.load_latest_candle_close(conn, instrument_id)
            if close is None or not matching.limit_should_fill(side, close, limit_price):
                db.revert_to_new(conn, order_id)
                conn.commit()
                logger.info(
                    "order %s LIMIT not triggered close=%s limit=%s",
                    order_id,
                    close,
                    limit_price,
                )
                return
            price = close
        else:
            price = Decimal(str(order["price"]))

        cash, pos_qty, pos_avg = db.load_account_position(
            conn, account_id, instrument_id, allocation_id
        )
        new_state, reason = _match_side(
            side, cash, pos_qty, pos_avg, qty, price, asset_class
        )
        if reason:
            db.reject_order(conn, order_id, reason)
            conn.commit()
            logger.info("order %s REJECTED: %s", order_id, reason)
            return

        assert new_state is not None
        raw_strategy_id = order.get("strategy_id")
        fill_strategy_id = int(raw_strategy_id) if raw_strategy_id is not None else None
        db.apply_fill(
            conn,
            order_id,
            account_id,
            instrument_id,
            qty,
            price,
            new_state.cash,
            new_state.position.quantity,
            new_state.position.avg_price,
            strategy_id=fill_strategy_id,
              allocation_id=order.get("allocation_id"),
        )
        conn.commit()
        logger.info(
            "order %s FILLED %s %s @ %s cash=%s",
            order_id,
            side,
            qty,
            price,
            new_state.cash,
        )
    except Exception:
        conn.rollback()
        raise


def apply_live_fill(
    conn: Any,
    order: dict[str, Any],
    fill: live_broker.MarketFill,
    *,
    venue: str = "BINANCE",
) -> None:
    order_id = int(order["id"])
    account_id = int(order["account_id"])
    instrument_id = str(order["instrument_id"])
    side = str(order["side"]).upper()
    asset_class = str(
        order.get("instrument_asset_class") or order.get("account_asset_class") or "CRYPTO"
    )
    cash, pos_qty, pos_avg = db.load_account_position(conn, account_id, instrument_id, allocation_id)
    new_state, reason = _match_side(
        side, cash, pos_qty, pos_avg, fill.fill_qty, fill.fill_price, asset_class
    )
    if reason or new_state is None:
        logger.warning(
            "order %s live fill bookkeeping warning: %s; applying exchange fill anyway",
            order_id,
            reason,
        )
        if side == "BUY":
            cost = fill.fill_qty * fill.fill_price
            new_cash = cash - cost
            if pos_qty > 0:
                new_qty = pos_qty + fill.fill_qty
                new_avg = (pos_qty * pos_avg + fill.fill_qty * fill.fill_price) / new_qty
            else:
                new_qty = fill.fill_qty
                new_avg = fill.fill_price
        else:
            new_cash = cash + fill.fill_qty * fill.fill_price
            new_qty = pos_qty - fill.fill_qty
            new_avg = pos_avg if new_qty > 0 else Decimal("0")
        new_state = matching.MatchState(
            new_cash, matching.PositionState(new_qty, new_avg)
        )

    raw_strategy_id = order.get("strategy_id")
    fill_strategy_id = int(raw_strategy_id) if raw_strategy_id is not None else None
    db.apply_fill(
        conn,
        order_id,
        account_id,
        instrument_id,
        fill.fill_qty,
        fill.fill_price,
        new_state.cash,
        new_state.position.quantity,
        new_state.position.avg_price,
        strategy_id=fill_strategy_id,
              allocation_id=order.get("allocation_id"),
        venue_order_id=fill.venue_order_id,
        venue=venue,
    )
    conn.commit()
    logger.info(
        "order %s FILLED LIVE %s %s @ %s venue_order_id=%s cash=%s",
        order_id,
        side,
        fill.fill_qty,
        fill.fill_price,
        fill.venue_order_id,
        new_state.cash,
    )


def process_live_order(conn: Any, order: dict[str, Any]) -> None:
    order_id = int(order["id"])
    instrument_id = str(order["instrument_id"])
    side = str(order["side"]).upper()
    qty = Decimal(str(order["quantity"]))
    connection_id = order.get("connection_id")

    try:
        if not live_broker.live_trading_enabled():
            db.reject_order(conn, order_id, "LIVE_TRADING_DISABLED")
            conn.commit()
            logger.info("order %s REJECTED: LIVE_TRADING_DISABLED", order_id)
            return
        parts = instrument_id.split(":")
        if len(parts) != 3 or parts[1].upper() != "SPOT":
            db.reject_order(conn, order_id, "LIVE_SPOT_ONLY")
            conn.commit()
            logger.info("order %s REJECTED: LIVE_SPOT_ONLY instrument=%s", order_id, instrument_id)
            return
        reason = risk_mod.check_live_risk(
            conn,
            account_id=int(order["account_id"]),
            instrument_id=instrument_id,
            side=side,
            quantity=qty,
            price=Decimal(str(order.get("price") or "0")),
        )
        if reason:
            db.reject_order(conn, order_id, reason)
            conn.commit()
            logger.info("order %s REJECTED: %s", order_id, reason)
            return
        if connection_id is None:
            db.reject_order(conn, order_id, "missing connection_id")
            conn.commit()
            logger.info("order %s REJECTED: missing connection_id", order_id)
            return

        secret_row = db.load_connection_secret(conn, int(connection_id))
        if secret_row is None:
            db.reject_order(conn, order_id, "connection secrets not found")
            conn.commit()
            logger.info("order %s REJECTED: connection secrets not found", order_id)
            return

        network = str(secret_row.get("network") or "")
        venue = str(secret_row.get("venue") or "")
        venue_u = venue.upper()
        if venue_u.startswith("OKX") and not secret_row.get("passphrase_enc"):
            db.reject_order(conn, order_id, "OKX_PASSPHRASE_MISSING")
            conn.commit()
            logger.info("order %s REJECTED: OKX_PASSPHRASE_MISSING", order_id)
            return
        needs_mainnet_gate = network.upper() == "MAINNET" and venue_u != "OKX_DEMO"
        if needs_mainnet_gate and not live_broker.allow_mainnet():
            db.reject_order(conn, order_id, "MAINNET_NOT_ALLOWED")
            conn.commit()
            logger.info("order %s REJECTED: MAINNET_NOT_ALLOWED", order_id)
            return

        if not db.mark_submitted(conn, order_id):
            conn.commit()
            logger.info("order %s not marked SUBMITTED (status changed)", order_id)
            return
        conn.commit()

        try:
            api_key = secrets_crypto.open(str(secret_row["api_key_enc"]))
            api_secret = secrets_crypto.open(str(secret_row["api_secret_enc"]))
            passphrase = None
            if venue_u.startswith("OKX"):
                passphrase = secrets_crypto.open(str(secret_row["passphrase_enc"]))
        except secrets_crypto.CryptoError as ex:
            db.reject_order(conn, order_id, f"decrypt failed: {ex}")
            conn.commit()
            logger.info("order %s REJECTED: decrypt failed", order_id)
            return

        try:
            fill = live_broker.place_market_order(
                venue=venue,
                network=network,
                api_key=api_key,
                api_secret=api_secret,
                passphrase=passphrase,
                instrument_id=instrument_id,
                side=side,
                quantity=qty,
            )
        except live_broker.LiveBrokerError as ex:
            db.reject_order(conn, order_id, ex.reason)
            conn.commit()
            logger.info("order %s REJECTED: %s", order_id, ex.reason)
            return

        order_venue = live_broker.live_order_venue(venue)
        db.set_venue_order_id(conn, order_id, fill.venue_order_id, order_venue)
        conn.commit()
        apply_live_fill(conn, order, fill, venue=order_venue)
    except Exception:
        conn.rollback()
        raise
