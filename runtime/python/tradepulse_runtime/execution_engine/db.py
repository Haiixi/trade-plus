"""PostgreSQL access for PAPER execution engine."""

from __future__ import annotations

import json
import os
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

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
    o.order_type,
    o.limit_price,
    o.status,
    o.mode,
    o.strategy_id,
      o.allocation_id,
    o.client_order_id,
    o.connection_id,
    o.venue_order_id,
    o.venue,
    o.reject_reason,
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
            WHERE o.status = 'NEW' AND o.mode IN ('PAPER', 'LIVE')
              AND (
                COALESCE(o.order_type, 'MARKET') <> 'LIMIT'
                OR o.updated_at <= NOW() - INTERVAL '2 seconds'
              )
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
              AND o.mode IN ('PAPER', 'LIVE')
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
    conn: psycopg.Connection,
    account_id: int,
    instrument_id: str,
    allocation_id: int | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    """Lock account and optional bucket position; return (cash, qty, avg_price)."""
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
            WHERE account_id = %s
              AND instrument_id = %s
              AND (allocation_id = %s::bigint
                   OR (%s::bigint IS NULL AND allocation_id IS NULL))
            FOR UPDATE
            """,
            (account_id, instrument_id, allocation_id, allocation_id),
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
            WHERE id = %s AND status IN ('NEW', 'SUBMITTED')
            """,
            (reason[:4000], order_id),
        )


def find_submitted_live_order_by_venue_order_id(
    conn: psycopg.Connection, venue_order_id: str
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_ORDER_COLUMNS}
            FROM orders o
            JOIN accounts a ON a.id = o.account_id
            JOIN instruments i ON i.instrument_id = o.instrument_id
            WHERE o.mode = 'LIVE'
              AND o.status = 'SUBMITTED'
              AND o.venue_order_id = %s
            ORDER BY o.id
            LIMIT 1
            """,
            (str(venue_order_id),),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def list_submitted_live_orders(
    conn: psycopg.Connection, limit: int = 50
) -> list[dict[str, Any]]:
    capped = max(1, min(int(limit), 200))
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_ORDER_COLUMNS}
            FROM orders o
            JOIN accounts a ON a.id = o.account_id
            JOIN instruments i ON i.instrument_id = o.instrument_id
            WHERE o.mode = 'LIVE'
              AND o.status = 'SUBMITTED'
              AND o.venue_order_id IS NOT NULL
            ORDER BY o.id
            LIMIT %s
            """,
            (capped,),
        )
        return [dict(row) for row in cur.fetchall()]


def set_venue_order_id(
    conn: psycopg.Connection,
    order_id: int,
    venue_order_id: str,
    venue: str | None = "BINANCE",
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET venue_order_id = %s,
                venue = COALESCE(%s, venue),
                updated_at = NOW()
            WHERE id = %s AND status = 'SUBMITTED'
            """,
            (venue_order_id, venue, order_id),
        )


def revert_to_new(conn: psycopg.Connection, order_id: int) -> None:
    """Release a claimed LIMIT back to NEW so the next claim can retry."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET status = 'NEW',
                updated_at = NOW()
            WHERE id = %s AND status IN ('NEW', 'SUBMITTED')
            """,
            (order_id,),
        )


def load_latest_candle_close(
    conn: psycopg.Connection, instrument_id: str
) -> Decimal | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT close
            FROM candles
            WHERE instrument_id = %s
            ORDER BY open_time DESC, as_of DESC
            LIMIT 1
            """,
            (instrument_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return Decimal(str(row["close"]))


def mark_submitted(conn: psycopg.Connection, order_id: int) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET status = 'SUBMITTED',
                updated_at = NOW()
            WHERE id = %s AND status = 'NEW'
            """,
            (order_id,),
        )
        return cur.rowcount > 0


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
    strategy_id: int | None = None,
    allocation_id: int | None = None,
    venue_order_id: str | None = None,
    venue: str | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE accounts SET cash = %s WHERE id = %s",
            (cash, account_id),
        )
        if position_qty > 0:
            if allocation_id is not None:
                cur.execute(
                    """
                    UPDATE positions
                    SET quantity = %s, avg_price = %s, strategy_id = %s
                    WHERE allocation_id = %s AND instrument_id = %s
                    """,
                    (position_qty, position_avg, strategy_id, allocation_id, instrument_id),
                )
                if cur.rowcount == 0:
                    cur.execute(
                        """
                        INSERT INTO positions (
                            account_id, instrument_id, allocation_id, quantity, avg_price, strategy_id
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (account_id, instrument_id, allocation_id, position_qty, position_avg, strategy_id),
                    )
            else:
                cur.execute(
                    """
                    UPDATE positions
                    SET quantity = %s, avg_price = %s, strategy_id = %s
                    WHERE account_id = %s AND instrument_id = %s AND allocation_id IS NULL
                    """,
                    (position_qty, position_avg, strategy_id, account_id, instrument_id),
                )
                if cur.rowcount == 0:
                    cur.execute(
                        """
                        INSERT INTO positions (
                            account_id, instrument_id, quantity, avg_price, strategy_id
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (account_id, instrument_id, position_qty, position_avg, strategy_id),
                    )
        else:
            if allocation_id is not None:
                cur.execute(
                    "DELETE FROM positions WHERE allocation_id = %s AND instrument_id = %s",
                    (allocation_id, instrument_id),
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
                venue_order_id = COALESCE(%s, venue_order_id),
                venue = COALESCE(%s, venue),
                updated_at = NOW()
            WHERE id = %s AND status IN ('NEW', 'SUBMITTED')
            """,
            (venue_order_id, venue, order_id),
        )
        cur.execute(
            """
            INSERT INTO fills (order_id, quantity, price, fee)
            VALUES (%s, %s, %s, 0)
            """,
            (order_id, fill_qty, fill_price),
        )


def list_recent_unprocessed_book_signals(
    conn: psycopg.Connection,
    *,
    lookback: str = "1 hour",
) -> list[dict[str, Any]]:
    """
    Recent fusion signals for execution-subscribed books without a matching order.

    Idempotency: UNIQUE ``client_order_id`` = ``sig:{book.public_id}:{bar_time}``.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                s.id,
                s.strategy_id,
                s.book_id,
                s.instrument_id,
                s.interval,
                s.side,
                s.bar_time,
                s.created_at,
                b.public_id AS book_public_id
            FROM signals s
            JOIN strategy_books b ON b.id = s.book_id
            WHERE s.book_id IS NOT NULL
              AND s.strategy_id IS NULL
              AND b.execution_enabled = TRUE
              AND s.created_at > NOW() - (%s)::interval
              AND NOT EXISTS (
                SELECT 1
                FROM orders o
                WHERE o.client_order_id = (
                    'sig:' || b.public_id::text || ':' ||
                    to_char(s.bar_time AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')
                )
              )
            ORDER BY s.id
            """,
            (lookback,),
        )
        return [dict(row) for row in cur.fetchall()]


def load_book(conn: psycopg.Connection, book_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id,
                public_id,
                user_id,
                asset_class,
                execution_enabled,
                account_id,
                execution_mode,
                connection_id
            FROM strategy_books
            WHERE id = %s
            """,
            (book_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_account(conn: psycopg.Connection, account_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, user_id, mode, asset_class, currency, cash
            FROM accounts
            WHERE id = %s
            """,
            (account_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


class RiskStatesUnavailable(RuntimeError):
    """risk_states table does not exist (migration V31 not applied)."""


_RISK_TABLE_OK = False  # cached once the probe confirms the table exists


def _risk_states_table_exists(conn: psycopg.Connection) -> bool:
    """
    Probe ``public.risk_states`` via ``to_regclass``.

    ``to_regclass`` returns NULL (never raises) for a missing relation, so
    the probe does not abort the caller's transaction the way a failed
    SELECT against the table would. Only a confirmed-existing table is
    cached (per process): a missing table is re-probed on every call, so a
    worker that started before the V31 migration picks the check up as soon
    as the table appears.
    """
    global _RISK_TABLE_OK
    if not _RISK_TABLE_OK:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.risk_states') AS reg")
            row = cur.fetchone()
        _RISK_TABLE_OK = row is not None and row["reg"] is not None
    return _RISK_TABLE_OK


def load_risk_block(conn: psycopg.Connection, account_id: int) -> dict[str, Any] | None:
    """
    Account risk state when trading is blocked (risk_states, migration V31).

    Returns the row if the account is kill-switched (``kill_triggered_at``
    set) or in cooldown (``cooldown_until`` in the future, compared against
    the database clock via NOW()), else None.

    Raises RiskStatesUnavailable when the risk_states table does not exist
    yet (migration V31 not applied). Existence is probed with ``to_regclass``
    and only a confirmed-existing table is cached, so no query against the
    table ever fails and the caller's transaction is left untouched.
    """
    if not _risk_states_table_exists(conn):
        raise RiskStatesUnavailable(
            "risk_states table missing (migration V31 not applied)"
        )
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT kill_triggered_at, cooldown_until
            FROM risk_states
            WHERE account_id = %s
              AND (
                kill_triggered_at IS NOT NULL
                OR cooldown_until > NOW()
              )
            """,
            (account_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_connection(conn: psycopg.Connection, connection_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, user_id, venue, network, status
            FROM exchange_connections
            WHERE id = %s
            """,
            (connection_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def list_recent_unprocessed_signals(
    conn: psycopg.Connection,
    *,
    lookback: str = "1 hour",
) -> list[dict[str, Any]]:
    """
    Recent strategy signals that do not yet have a matching ``client_order_id`` order.

    MVP: no cursor table; idempotency still relies on UNIQUE ``client_order_id``.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                s.id,
                s.strategy_id,
                s.subscription_id,
                s.instrument_id,
                s.interval,
                s.side,
                s.bar_time,
                s.created_at,
                st.public_id AS strategy_public_id,
                sub.public_id AS subscription_public_id
            FROM signals s
            JOIN strategies st ON st.id = s.strategy_id
            LEFT JOIN strategy_subscriptions sub ON sub.id = s.subscription_id
            WHERE s.strategy_id IS NOT NULL
              AND s.created_at > NOW() - (%s)::interval
              AND NOT EXISTS (
                SELECT 1
                FROM orders o
                WHERE o.client_order_id = (
                    'sig:' || COALESCE(sub.public_id, st.public_id)::text || ':' ||
                    to_char(s.bar_time AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')
                )
              )
            ORDER BY s.id
            """,
            (lookback,),
        )
        return [dict(row) for row in cur.fetchall()]


def load_subscription(
    conn: psycopg.Connection, subscription_id: int
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id,
                public_id,
                strategy_id,
                user_id,
                instrument_id,
                interval,
                status,
                execution_json
            FROM strategy_subscriptions
            WHERE id = %s
            """,
            (subscription_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_strategy(conn: psycopg.Connection, strategy_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id,
                public_id,
                user_id,
                asset_class,
                instrument_id,
                interval,
                status,
                execution_json
            FROM strategies
            WHERE id = %s
            """,
            (strategy_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_account_by_public_id(
    conn: psycopg.Connection, public_id: str
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, user_id, mode, asset_class, currency, cash
            FROM accounts
            WHERE public_id = %s::uuid
            """,
            (public_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_connection_by_public_id(
    conn: psycopg.Connection, public_id: str
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, user_id, venue, network, status
            FROM exchange_connections
            WHERE public_id = %s::uuid
            """,
            (public_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_connection_secret(
    conn: psycopg.Connection, connection_id: int
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.venue, c.network, s.api_key_enc, s.api_secret_enc, s.passphrase_enc
            FROM exchange_connections c
            JOIN exchange_secrets s ON s.connection_id = c.id
            WHERE c.id = %s
            """,
            (connection_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_candle_close(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    open_time: datetime,
) -> Decimal | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT close
            FROM candles
            WHERE instrument_id = %s
              AND interval = %s
              AND open_time = %s
            ORDER BY as_of DESC
            LIMIT 1
            """,
            (instrument_id, interval, open_time),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return Decimal(str(row["close"]))


def insert_signal_order(
    conn: psycopg.Connection,
    *,
    account_id: int,
    instrument_id: str,
    side: str,
    quantity: Decimal,
    price: Decimal,
    strategy_id: int | None = None,
    book_id: int | None = None,
    client_order_id: str,
    mode: str = "PAPER",
    connection_id: int | None = None,
) -> bool:
    """
    INSERT NEW PAPER/LIVE order. Returns True if a row was inserted.

    ON CONFLICT (client_order_id) DO NOTHING for idempotency.
    """
    public_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO orders (
                public_id,
                account_id,
                instrument_id,
                side,
                quantity,
                price,
                status,
                mode,
                strategy_id,
                book_id,
                client_order_id,
                connection_id,
                created_at,
                updated_at
            ) VALUES (
                %s::uuid, %s, %s, %s, %s, %s,
                'NEW', %s, %s, %s, %s, %s, NOW(), NOW()
            )
            ON CONFLICT (client_order_id) DO NOTHING
            RETURNING id, public_id
            """,
            (
                public_id,
                account_id,
                instrument_id,
                side,
                quantity,
                price,
                mode,
                strategy_id,
                book_id,
                client_order_id,
                connection_id,
            ),
        )
        row = cur.fetchone()
        if row is None:
            conn.commit()
            return False
        try:
            cur.execute(
                "SELECT pg_notify('order_created', %s)",
                (json.dumps({"publicId": str(row["public_id"])}),),
            )
        except Exception:  # noqa: BLE001
            # Optional notify; order insert already succeeded
            pass
    conn.commit()
    return True
