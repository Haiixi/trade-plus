"""Risk rule checks for LIVE orders."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

logger = logging.getLogger(__name__)


def load_risk_rule(conn: Any, account_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT max_order_value,
                   max_position_value_per_instrument,
                   max_total_position_value,
                   max_orders_per_minute
            FROM risk_rules
            WHERE account_id = %s
            """,
            (account_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def check_live_risk(
    conn: Any,
    *,
    account_id: int,
    instrument_id: str,
    side: str,
    quantity: Decimal,
    price: Decimal,
) -> str | None:
    """Return reject reason or None if allowed."""
    rule = load_risk_rule(conn, account_id)
    if rule is None:
        # Conservative defaults when row missing
        rule = {
            "max_order_value": Decimal("10000"),
            "max_position_value_per_instrument": None,
            "max_total_position_value": None,
            "max_orders_per_minute": 10,
        }

    notional = quantity * price
    max_order = rule.get("max_order_value")
    if max_order is not None and notional > Decimal(str(max_order)):
        return "RISK_MAX_ORDER_VALUE"

    max_per_min = int(rule.get("max_orders_per_minute") or 10)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) AS c
            FROM orders
            WHERE account_id = %s
              AND created_at >= NOW() - INTERVAL '1 minute'
            """,
            (account_id,),
        )
        count = int(cur.fetchone()["c"])
    if count >= max_per_min:
        return "RISK_MAX_ORDERS_PER_MINUTE"

    if side.upper() == "BUY":
        max_pos = rule.get("max_position_value_per_instrument")
        if max_pos is not None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COALESCE(quantity, 0) AS qty
                    FROM positions
                    WHERE account_id = %s AND instrument_id = %s
                    """,
                    (account_id, instrument_id),
                )
                row = cur.fetchone()
                pos_qty = Decimal(str(row["qty"])) if row else Decimal("0")
            projected = (pos_qty + quantity) * price
            if projected > Decimal(str(max_pos)):
                return "RISK_MAX_POSITION_VALUE_PER_INSTRUMENT"

        max_total = rule.get("max_total_position_value")
        if max_total is not None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COALESCE(SUM(ABS(quantity) * COALESCE(avg_price, 0)), 0) AS total
                    FROM positions
                    WHERE account_id = %s
                    """,
                    (account_id,),
                )
                total = Decimal(str(cur.fetchone()["total"])) + notional
            if total > Decimal(str(max_total)):
                return "RISK_MAX_TOTAL_POSITION_VALUE"

    return None
