"""PostgreSQL access for PAPER execution engine."""

from __future__ import annotations

import os
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

_ORDER_COLUMNS = """
    o.id,
    o.public_id,
    o.account_id,
    o.instrument_id,
    o.side,
    o.quantity,
    o.price,
    o.status,
    o.mode,
    o.strategy_id,
    o.client_order_id,
    o.created_at,
    o.updated_at,
    a.asset_class AS account_asset_class,
    i.asset_class AS instrument_asset_class
"""


def connect(dsn: str | None = None) -> psycopg.Connection:
    dsn = dsn or os.environ["PG_DSN"]
    return psycopg.connect(dsn, row_factory=dict_row)


def _fetch_order(cur: psycopg.Cursor, order_id: int) -> dict[str, Any]:
    cur.execute(
        f"""
        SELECT {_ORDER_COLUMNS}
        FROM orders o
        JOIN accounts a ON a.id = o.account_id
        JOIN instruments i ON i.instrument_id = o.instrument_id
        WHERE o.id = %s
        """,
        (order_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise RuntimeError(f"order id={order_id} not found")
    return dict(row)


def claim_one(conn: psycopg.Connection, runner_id: str) -> dict[str, Any] | None:
    del runner_id  # reserved for logging / future heartbeat columns
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id
            FROM orders o
            WHERE o.status = 'NEW' AND o.mode = 'PAPER'
            ORDER BY o.id
            FOR UPDATE SKIP LOCKED
            LIMIT 1
            """
        )
        row = cur.fetchone()
        if row is None:
            conn.commit()
            return None
        return _fetch_order(cur, int(row["id"]))


def claim_public_id(conn: psycopg.Connection, public_id: str) -> dict[str, Any] | None:
    """Claim a specific NEW order (smoke / tests)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id
            FROM orders o
            WHERE o.public_id = %s::uuid
              AND o.status = 'NEW'
              AND o.mode = 'PAPER'
            FOR UPDATE
            """,
            (public_id,),
        )
        row = cur.fetchone()
        if row is None:
            conn.commit()
            return None
        return _fetch_order(cur, int(row["id"]))


def load_account_position(
    conn: psycopg.Connection, account_id: int, instrument_id: str
) -> tuple[Decimal, Decimal, Decimal]:
    """Lock account and optional position; return (cash, qty, avg_price)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT cash FROM accounts WHERE id = %s FOR UPDATE",
            (account_id,),
        )
        acct = cur.fetchone()
        if acct is None:
            raise RuntimeError(f"account id={account_id} not found")
        cash = Decimal(str(acct["cash"]))

        cur.execute(
            """
            SELECT quantity, avg_price
            FROM positions
            WHERE account_id = %s AND instrument_id = %s
            FOR UPDATE
            """,
            (account_id, instrument_id),
        )
        pos = cur.fetchone()
        if pos is None:
            return cash, Decimal("0"), Decimal("0")
        return (
            cash,
            Decimal(str(pos["quantity"])),
            Decimal(str(pos["avg_price"])),
        )


def reject_order(conn: psycopg.Connection, order_id: int, reason: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET status = 'REJECTED',
                reject_reason = %s,
                updated_at = NOW()
            WHERE id = %s AND status = 'NEW'
            """,
            (reason[:4000], order_id),
        )


def apply_fill(
    conn: psycopg.Connection,
    order_id: int,
    account_id: int,
    instrument_id: str,
    fill_qty: Decimal,
    fill_price: Decimal,
    cash: Decimal,
    position_qty: Decimal,
    position_avg: Decimal,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE accounts SET cash = %s WHERE id = %s",
            (cash, account_id),
        )
        if position_qty > 0:
            cur.execute(
                """
                INSERT INTO positions (account_id, instrument_id, quantity, avg_price)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (account_id, instrument_id) DO UPDATE SET
                    quantity = EXCLUDED.quantity,
                    avg_price = EXCLUDED.avg_price
                """,
                (account_id, instrument_id, position_qty, position_avg),
            )
        else:
            cur.execute(
                """
                DELETE FROM positions
                WHERE account_id = %s AND instrument_id = %s
                """,
                (account_id, instrument_id),
            )
        cur.execute(
            """
            UPDATE orders
            SET status = 'FILLED',
                reject_reason = NULL,
                updated_at = NOW()
            WHERE id = %s AND status = 'NEW'
            """,
            (order_id,),
        )
        cur.execute(
            """
            INSERT INTO fills (order_id, quantity, price, fee)
            VALUES (%s, %s, %s, 0)
            """,
            (order_id, fill_qty, fill_price),
        )
