"""Process a single claimed PAPER order."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from tradepulse_runtime.execution_engine import db, matching

logger = logging.getLogger(__name__)


def process_order(conn: Any, order: dict[str, Any]) -> None:
    order_id = int(order["id"])
    account_id = int(order["account_id"])
    instrument_id = str(order["instrument_id"])
    side = str(order["side"]).upper()
    qty = Decimal(str(order["quantity"]))
    price = Decimal(str(order["price"]))
    asset_class = str(
        order.get("instrument_asset_class") or order.get("account_asset_class")
    )

    try:
        cash, pos_qty, pos_avg = db.load_account_position(
            conn, account_id, instrument_id
        )

        if side == "BUY":
            new_state, reason = matching.apply_buy(
                cash,
                pos_qty,
                pos_avg,
                qty,
                price,
                asset_class=asset_class,
            )
        elif side == "SELL":
            new_state, reason = matching.apply_sell(
                cash,
                pos_qty,
                pos_avg,
                qty,
                price,
                asset_class=asset_class,
            )
        else:
            new_state, reason = None, f"unsupported side: {side}"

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
