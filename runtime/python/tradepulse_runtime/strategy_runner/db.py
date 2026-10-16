"""PostgreSQL access for strategy_runner (runtime_sandbox role)."""

from __future__ import annotations

import json
import os
from datetime import datetime
from decimal import Decimal
from typing import Any, Iterable, Sequence

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json

_ERROR_THRESHOLD = 5
_LAST_ERROR_MAX = 2000


def connect(dsn: str | None = None) -> psycopg.Connection:
    dsn = dsn or os.environ["PG_DSN"]
    return psycopg.connect(dsn, row_factory=dict_row)


def _dec_str(value: Any) -> str:
    if isinstance(value, Decimal):
        text = format(value, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"
    return str(value)


def _bar_from_row(row: dict[str, Any]) -> dict[str, str]:
    open_time = row["open_time"]
    if isinstance(open_time, datetime):
        open_time_s = open_time.isoformat().replace("+00:00", "Z")
    else:
        open_time_s = str(open_time)
    return {
        "open_time": open_time_s,
        "open": _dec_str(row["open"]),
        "high": _dec_str(row["high"]),
        "low": _dec_str(row["low"]),
        "close": _dec_str(row["close"]),
        "volume": _dec_str(row["volume"]),
    }


def fetch_bars(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    limit: int,
) -> list[dict[str, str]]:
    """
    Return bars oldest→newest (numeric fields as decimal strings).

    One row per ``open_time`` (prefer latest ``as_of`` when multi-venue dupes),
    then the last ``limit`` unique times ascending.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT open_time, open, high, low, close, volume, as_of
            FROM candles
            WHERE instrument_id = %s AND interval = %s
            ORDER BY open_time DESC, as_of DESC
            LIMIT %s
            """,
            # Over-fetch so post-dedupe still yields up to ``limit`` unique times
            # when the same open_time appears for multiple venues.
            (instrument_id, interval, max(limit * 8, limit)),
        )
        rows = list(cur.fetchall())

    # Prefer latest as_of per open_time (rows already ordered open_time DESC, as_of DESC).
    seen: set[Any] = set()
    unique_desc: list[dict[str, Any]] = []
    for row in rows:
        ot = row["open_time"]
        if ot in seen:
            continue
        seen.add(ot)
        unique_desc.append(row)
        if len(unique_desc) >= limit:
            break

    return [_bar_from_row(r) for r in reversed(unique_desc)]


def fetch_active_strategies(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
) -> list[dict[str, Any]]:
    """ACTIVE subscription + ACTIVE strategy bindings for (instrument, interval)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.id AS strategy_id,
                   s.user_id AS user_id,
                   COALESCE(sv.executable_source, sv.source_text) AS source_text,
                   sub.id AS subscription_id,
                   sub.public_id AS subscription_public_id
            FROM strategy_subscriptions sub
            JOIN strategies s ON s.id = sub.strategy_id
            JOIN LATERAL (
                SELECT source_text, executable_source
                FROM strategy_versions
                WHERE strategy_id = s.id
                ORDER BY version_no DESC
                LIMIT 1
            ) sv ON TRUE
            WHERE sub.status = 'ACTIVE'
              AND s.status = 'ACTIVE'
              AND sub.instrument_id = %s
              AND sub.interval = %s
            """,
            (instrument_id, interval),
        )
        rows = cur.fetchall()
    return [
        {
            "strategy_id": int(r["strategy_id"]),
            "user_id": int(r["user_id"]),
            "source_text": r["source_text"],
            "subscription_id": int(r["subscription_id"]),
            "subscription_public_id": str(r["subscription_public_id"]),
        }
        for r in rows
    ]


def fetch_active_indicator_sources(
    conn: psycopg.Connection,
    user_id: int,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """该用户的 ACTIVE 自定义指标（策略 ctx["indicator"] 引用源），按名称升序封顶 limit 条。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT name, source_text, series, params_schema
            FROM custom_indicators
            WHERE user_id = %s AND status = 'ACTIVE'
            ORDER BY name
            LIMIT %s
            """,
            (user_id, limit),
        )
        rows = cur.fetchall()
    return [
        {
            "name": r["name"],
            "source_text": r["source_text"],
            "series": r["series"] or [],
            "params_schema": r["params_schema"] or [],
        }
        for r in rows
    ]


def fetch_all_active_bindings(
    conn: psycopg.Connection,
) -> list[dict[str, Any]]:
    """ACTIVE subscription + ACTIVE strategy bindings for registry/sweep."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.id AS strategy_id,
                   s.user_id AS user_id,
                   sub.instrument_id,
                   sub.interval,
                   COALESCE(sv.executable_source, sv.source_text) AS source_text,
                   sub.id AS subscription_id,
                   sub.public_id AS subscription_public_id
            FROM strategy_subscriptions sub
            JOIN strategies s ON s.id = sub.strategy_id
            JOIN LATERAL (
                SELECT source_text, executable_source
                FROM strategy_versions
                WHERE strategy_id = s.id
                ORDER BY version_no DESC
                LIMIT 1
            ) sv ON TRUE
            WHERE sub.status = 'ACTIVE'
              AND s.status = 'ACTIVE'
            """
        )
        rows = cur.fetchall()
    return [
        {
            "strategy_id": int(r["strategy_id"]),
            "user_id": int(r["user_id"]),
            "instrument_id": r["instrument_id"],
            "interval": r["interval"],
            "source_text": r["source_text"],
            "subscription_id": int(r["subscription_id"]),
            "subscription_public_id": str(r["subscription_public_id"]),
        }
        for r in rows
    ]


def fetch_max_open_time(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
) -> datetime | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT MAX(open_time) AS max_ot
            FROM candles
            WHERE instrument_id = %s AND interval = %s
            """,
            (instrument_id, interval),
        )
        row = cur.fetchone()
    if not row:
        return None
    return row["max_ot"]


def fetch_open_times_after(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    after: datetime | None,
    limit: int,
) -> list[datetime]:
    """
    Unique open_times strictly after ``after`` (or all if after is None),
    ascending, capped at ``limit``.
    """
    with conn.cursor() as cur:
        if after is None:
            cur.execute(
                """
                SELECT DISTINCT open_time
                FROM candles
                WHERE instrument_id = %s AND interval = %s
                ORDER BY open_time ASC
                LIMIT %s
                """,
                (instrument_id, interval, limit),
            )
        else:
            cur.execute(
                """
                SELECT DISTINCT open_time
                FROM candles
                WHERE instrument_id = %s AND interval = %s AND open_time > %s
                ORDER BY open_time ASC
                LIMIT %s
                """,
                (instrument_id, interval, after, limit),
            )
        rows = cur.fetchall()
    return [r["open_time"] for r in rows if r["open_time"] is not None]


def insert_signals(conn: psycopg.Connection, rows: Sequence[dict[str, Any]]) -> int:
    """
    Batch-insert signals. ON CONFLICT DO NOTHING against uq_signals_strategy.
    Returns number of rows attempted (not necessarily inserted).
    """
    if not rows:
        return 0
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                """
                INSERT INTO signals (
                    strategy_id, book_id, instrument_id, interval,
                    side, strength, bar_time, payload, runner_id, subscription_id
                ) VALUES (
                    %s, NULL, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (strategy_id, instrument_id, interval, bar_time)
                    WHERE strategy_id IS NOT NULL
                DO NOTHING
                """,
                (
                    row["strategy_id"],
                    row["instrument_id"],
                    row["interval"],
                    row["side"],
                    row.get("strength"),
                    row["bar_time"],
                    Json(row.get("payload") or {}),
                    row.get("runner_id"),
                    row.get("subscription_id"),
                ),
            )
    conn.commit()
    return len(rows)


def notify_signal_created(
    conn: psycopg.Connection,
    payloads: Iterable[dict[str, Any]],
) -> None:
    with conn.cursor() as cur:
        for payload in payloads:
            cur.execute(
                "SELECT pg_notify('signal_created', %s)",
                (json.dumps(payload, default=str),),
            )
    conn.commit()


def bump_error(conn: psycopg.Connection, strategy_id: int, message: str) -> bool:
    """
    Increment consecutive error_count; set status=ERROR at threshold.

    Returns True if the strategy transitioned to (or is already) ERROR.
    """
    truncated = (message or "")[:_LAST_ERROR_MAX]
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE strategies
            SET error_count = error_count + 1,
                last_error = %s,
                updated_at = now(),
                status = CASE
                    WHEN error_count + 1 >= %s THEN 'ERROR'
                    ELSE status
                END
            WHERE id = %s
            RETURNING status
            """,
            (truncated, _ERROR_THRESHOLD, strategy_id),
        )
        row = cur.fetchone()
    conn.commit()
    return bool(row and row["status"] == "ERROR")


def clear_error(conn: psycopg.Connection, strategy_id: int) -> None:
    """Reset consecutive error_count after a successful on_bar (incl. FLAT)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE strategies
            SET error_count = 0,
                last_error = NULL,
                updated_at = now()
            WHERE id = %s AND status = 'ACTIVE' AND error_count > 0
            """,
            (strategy_id,),
        )
    conn.commit()


def notify_strategy_changed(
    conn: psycopg.Connection,
    strategy_id: int,
    status: str,
) -> None:
    payload = json.dumps({"strategyId": strategy_id, "status": status})
    with conn.cursor() as cur:
        cur.execute("SELECT pg_notify('strategy_changed', %s)", (payload,))
    conn.commit()
