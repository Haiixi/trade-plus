"""PostgreSQL access for StrategyBook fusion (runtime_executor role)."""

from __future__ import annotations

import os
from typing import Any, Sequence

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json


def connect(dsn: str | None = None) -> psycopg.Connection:
    dsn = dsn or os.environ["PG_DSN"]
    return psycopg.connect(dsn, row_factory=dict_row)


def list_books(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """All books. V15 has no status column; every book is treated as active."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, fusion_policy, asset_class
            FROM strategy_books
            ORDER BY id
            """
        )
        return [dict(row) for row in cur.fetchall()]


def list_members(conn: psycopg.Connection, book_id: int) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                m.book_id,
                m.strategy_id,
                m.sort_order,
                m.weight,
                s.instrument_id,
                s.interval,
                s.public_id AS strategy_public_id,
                s.status AS strategy_status
            FROM strategy_book_members m
            JOIN strategies s ON s.id = m.strategy_id
            WHERE m.book_id = %s
            ORDER BY m.sort_order ASC, m.strategy_id ASC
            """,
            (book_id,),
        )
        return [dict(row) for row in cur.fetchall()]


def list_member_signals(
    conn: psycopg.Connection,
    strategy_ids: Sequence[int],
    lookback: str,
) -> list[dict[str, Any]]:
    if not strategy_ids:
        return []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                sig.strategy_id,
                sig.instrument_id,
                sig.interval,
                sig.bar_time,
                sig.side,
                sig.strength,
                sig.payload,
                st.public_id AS strategy_public_id
            FROM signals sig
            JOIN strategies st ON st.id = sig.strategy_id
            WHERE sig.strategy_id = ANY(%s)
              AND sig.book_id IS NULL
              AND sig.bar_time > NOW() - (%s)::interval
            """,
            (list(strategy_ids), lookback),
        )
        return [dict(row) for row in cur.fetchall()]


def insert_fusion_signal(conn: psycopg.Connection, row: dict[str, Any]) -> bool:
    """
    Insert a book-attributed fusion signal.

    ``strategy_id`` stays NULL (chk_signals_source XOR). Winning member id lives
    in payload. Idempotent via uq_signals_book.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO signals (
                strategy_id, book_id, instrument_id, interval,
                side, strength, bar_time, payload, runner_id
            ) VALUES (
                NULL, %s, %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (book_id, instrument_id, interval, bar_time)
                WHERE book_id IS NOT NULL
            DO NOTHING
            RETURNING id
            """,
            (
                row["book_id"],
                row["instrument_id"],
                row["interval"],
                row["side"],
                row.get("strength"),
                row["bar_time"],
                Json(row.get("payload") or {}),
                row.get("runner_id"),
            ),
        )
        inserted = cur.fetchone() is not None
    conn.commit()
    return inserted
