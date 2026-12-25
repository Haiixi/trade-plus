"""Forced liquidation of PAPER margin/short positions.

按设计文档的规划假设（用户尚未确认）：逐仓；按强平价成交、不收强平费、
剩余保证金退回现金；仅加密货币账户可开空和使用杠杆。

The scan runs after each order-processing round (throttled by
``LIQUIDATION_SCAN_SEC`` in the worker). A position is a candidate when it is
a PAPER row with ``leverage > 1`` or ``direction = 'SHORT'``, a non-null
``liquidation_price`` and positive quantity. The trigger uses the latest
candle's low (long) / high (short), the same ``open_time DESC, as_of DESC``
source as LIMIT-order triggers.

Liquidation is a risk-reducing action: it deliberately bypasses the circuit
breaker, freeze gates, limit matrix and margin pre-check. Each position is
closed in its own transaction so one failure never blocks the rest.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any
from uuid import uuid4

import psycopg

from tradepulse_runtime.execution_engine import db, matching

logger = logging.getLogger(__name__)

_SIDE_BY_POSITION_DIRECTION = {"LONG": "SELL", "SHORT": "BUY"}


def participates_in_liquidation(
    *,
    direction: object,
    leverage: object,
    liquidation_price: object,
    quantity: object,
    account_mode: object,
) -> bool:
    """Whether a position row belongs to the forced-liquidation scan.

    PAPER only; leverage > 1 or SHORT; a known liquidation price; quantity > 0.
    A 1x long never participates even if a stale liquidation price is present.
    """
    if str(account_mode or "").upper() != "PAPER":
        return False
    if liquidation_price is None:
        return False
    try:
        qty = Decimal(str(quantity))
        lev = int(leverage)
    except (ArithmeticError, TypeError, ValueError):
        return False
    if qty <= 0:
        return False
    direction_u = str(direction or "").upper()
    return lev > 1 or direction_u == "SHORT"


def liquidation_triggered(
    direction: object,
    liquidation_price: object,
    candle: dict[str, Any] | None,
) -> bool:
    """Long triggers when low <= liquidation price; SHORT when high >= it.

    Missing candle or missing high/low never triggers.
    """
    if candle is None:
        return False
    high = candle.get("high")
    low = candle.get("low")
    if high is None or low is None:
        return False
    try:
        price = Decimal(str(liquidation_price))
        high_dec = Decimal(str(high))
        low_dec = Decimal(str(low))
    except (ArithmeticError, TypeError, ValueError):
        return False

    direction_u = str(direction or "").upper()
    if direction_u == "LONG":
        return low_dec <= price
    if direction_u == "SHORT":
        return high_dec >= price
    return False


def _candle_open_time_ms(open_time: Any) -> int:
    """Epoch milliseconds for the idempotency key ``liq:{id}:{ms}``."""
    return int(open_time.timestamp() * 1000)


def _optional_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _liquidate_position(conn: psycopg.Connection, candidate: dict[str, Any]) -> bool:
    """Run the liquidation for one candidate in the caller's transaction.

    Returns False when the position is not (or no longer) liquidatable; raises
    on real failures so the caller can roll back and continue with the rest.
    """
    if not participates_in_liquidation(
        direction=candidate.get("direction"),
        leverage=candidate.get("leverage"),
        liquidation_price=candidate.get("liquidation_price"),
        quantity=candidate.get("quantity"),
        account_mode=candidate.get("account_mode"),
    ):
        return False

    instrument_id = str(candidate["instrument_id"])
    direction = str(candidate["direction"]).upper()
    liquidation_price = Decimal(str(candidate["liquidation_price"]))

    candle = db.load_latest_candle_high_low(conn, instrument_id)
    if not liquidation_triggered(direction, liquidation_price, candle):
        return False

    position_id = int(candidate["position_id"])
    account_id = int(candidate["account_id"])
    allocation_id = _optional_int(candidate.get("allocation_id"))
    trade_task_id = _optional_int(candidate.get("trade_task_id"))

    # F-42: take the account-level advisory gate before load_margin_position
    # acquires FOR UPDATE row locks on accounts/positions; db.apply_margin_fill
    # re-enters the same account gate later in this transaction (idempotent).
    # The candle trigger check above is lock-free and does not touch cash.
    db.lock_execution_accounts(conn, [account_id])
    # Lock the account and the position row, then re-read the authoritative
    # state: the row may have been closed after the candidate query.
    cash, position = db.load_margin_position(
        conn,
        account_id,
        instrument_id,
        allocation_id,
        direction,
        trade_task_id=trade_task_id,
    )
    if position.quantity <= 0:
        logger.info(
            "liquidation skipped: position %s no longer exists", position_id
        )
        conn.rollback()
        return False

    asset_class = str(
        candidate.get("instrument_asset_class")
        or candidate.get("account_asset_class")
        or ""
    )
    quantity = position.quantity
    new_state, reason = matching.apply_close(
        cash,
        position,
        direction,
        quantity,
        liquidation_price,
        asset_class=asset_class,
    )
    if reason or new_state is None:
        raise RuntimeError(f"liquidation close rejected: {reason}")

    refund = new_state.cash - cash
    open_time = candle["open_time"]
    client_order_id = f"liq:{position_id}:{_candle_open_time_ms(open_time)}"
    order_id = db.insert_liquidation_order(
        conn,
        public_id=str(uuid4()),
        account_id=account_id,
        instrument_id=instrument_id,
        side=_SIDE_BY_POSITION_DIRECTION[direction],
        quantity=quantity,
        price=liquidation_price,
        direction=direction,
        position_effect="CLOSE",
        leverage=int(position.leverage),
        order_source="LIQUIDATION",
        client_order_id=client_order_id,
        status="NEW",
        mode="PAPER",
        auto_executed=False,
        strategy_id=_optional_int(candidate.get("strategy_id")),
        allocation_id=allocation_id,
        trade_task_id=trade_task_id,
    )
    if order_id is None:
        # UNIQUE (client_order_id): this position already has a liquidation
        # order for the same candle. Release the row locks and move on.
        logger.info(
            "liquidation already recorded position=%s candle_open_time=%s",
            position_id,
            open_time,
        )
        conn.rollback()
        return False

    db.apply_margin_fill(
        conn,
        order_id,
        account_id,
        instrument_id,
        quantity,
        liquidation_price,
        new_state.cash,
        new_state.position,
        direction=direction,
        position_effect="CLOSE",
        leverage=int(position.leverage),
        order_margin=None,
        strategy_id=_optional_int(candidate.get("strategy_id")),
        allocation_id=allocation_id,
        trade_task_id=trade_task_id,
    )
    # On a liquidation order the margin column records the refunded cash
    # (per the implementation instruction; slightly different from the design).
    db.set_order_margin(conn, order_id, refund)
    conn.commit()

    logger.info(
        "position %s LIQUIDATED instrument=%s direction=%s leverage=%s "
        "liquidation_price=%s quantity=%s refunded=%s order=%s",
        position_id,
        instrument_id,
        direction,
        position.leverage,
        liquidation_price,
        quantity,
        refund,
        order_id,
    )
    return True


def run_liquidation_scan(conn: psycopg.Connection) -> int:
    """Liquidate every triggered PAPER margin/short position; return the count.

    Never raises: schema-not-ready returns 0 and per-position failures roll
    back only that position's transaction.
    """
    try:
        if not db.margin_schema_ready(conn):
            return 0
    except Exception:  # noqa: BLE001
        logger.warning(
            "liquidation scan skipped: margin schema probe failed", exc_info=True
        )
        conn.rollback()
        return 0

    try:
        candidates = db.list_liquidation_candidates(conn)
    except Exception:  # noqa: BLE001
        logger.exception("liquidation candidate query failed")
        conn.rollback()
        return 0

    liquidated = 0
    for candidate in candidates:
        try:
            if _liquidate_position(conn, candidate):
                liquidated += 1
        except Exception:  # noqa: BLE001
            logger.exception(
                "liquidation failed position=%s instrument=%s; continuing",
                candidate.get("position_id"),
                candidate.get("instrument_id"),
            )
            conn.rollback()
    return liquidated
