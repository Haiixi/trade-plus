"""PostgreSQL access for backtest worker."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json

from tradepulse_runtime.strategy_runner.db import _bar_from_row


def connect(dsn: str | None = None) -> psycopg.Connection:
    dsn = dsn or os.environ["PG_DSN"]
    return psycopg.connect(dsn, row_factory=dict_row)


def _mark_running(
    conn: psycopg.Connection, job_id: int, runner_id: str
) -> dict[str, Any] | None:
    now = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE backtest_jobs
            SET status = 'RUNNING',
                runner_id = %s,
                heartbeat_at = %s,
                updated_at = %s,
                error_message = NULL
            WHERE id = %s
            RETURNING *
            """,
            (runner_id, now, now, job_id),
        )
        job = cur.fetchone()
        conn.commit()
        return dict(job) if job else None


def claim_one(conn: psycopg.Connection, runner_id: str) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id FROM backtest_jobs
            WHERE status = 'PENDING'
            ORDER BY id
            FOR UPDATE SKIP LOCKED
            LIMIT 1
            """
        )
        row = cur.fetchone()
        if row is None:
            conn.commit()
            return None
        return _mark_running(conn, int(row["id"]), runner_id)


def claim_public_id(
    conn: psycopg.Connection, public_id: str, runner_id: str
) -> dict[str, Any] | None:
    """Claim a specific PENDING job (smoke / tests)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id FROM backtest_jobs
            WHERE public_id = %s::uuid AND status = 'PENDING'
            FOR UPDATE
            """,
            (public_id,),
        )
        row = cur.fetchone()
        if row is None:
            conn.commit()
            return None
        return _mark_running(conn, int(row["id"]), runner_id)


def reset_stale_running(conn: psycopg.Connection, timeout_sec: float = 60.0) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE backtest_jobs
            SET status = 'PENDING',
                runner_id = NULL,
                heartbeat_at = NULL,
                updated_at = NOW()
            WHERE status = 'RUNNING'
              AND (heartbeat_at IS NULL OR heartbeat_at < NOW() - (%s || ' seconds')::interval)
            """,
            (str(int(timeout_sec)),),
        )
        n = cur.rowcount
        conn.commit()
        return n


def heartbeat(conn: psycopg.Connection, job_id: int) -> str | None:
    """Touch heartbeat; return current status (CANCELLED stops worker)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE backtest_jobs
            SET heartbeat_at = NOW(), updated_at = NOW()
            WHERE id = %s
            RETURNING status
            """,
            (job_id,),
        )
        row = cur.fetchone()
        conn.commit()
        return row["status"] if row else None


def load_job_source(conn: psycopg.Connection, strategy_id: int) -> tuple[str, int]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, COALESCE(executable_source, source_text) AS source_text
            FROM strategy_versions
            WHERE strategy_id = %s
            ORDER BY version_no DESC
            LIMIT 1
            """,
            (strategy_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise RuntimeError(f"no strategy_versions for strategy_id={strategy_id}")
        return str(row["source_text"]), int(row["id"])


def load_bars(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    start: datetime,
    end: datetime,
) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (open_time)
                   open_time, open, high, low, close, volume, as_of
            FROM candles
            WHERE instrument_id = %s
              AND interval = %s
              AND open_time >= %s
              AND open_time <= %s
            ORDER BY open_time ASC, as_of DESC
            """,
            (instrument_id, interval, start, end),
        )
        rows = list(cur.fetchall())
    out: list[dict[str, Any]] = []
    for row in rows:
        bar = _bar_from_row(row)
        bar["_as_of"] = row["as_of"]
        bar["_open_time"] = row["open_time"]
        out.append(bar)
    return out


def fail_job(conn: psycopg.Connection, job_id: int, message: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE backtest_jobs
            SET status = 'FAILED',
                error_message = %s,
                updated_at = NOW()
            WHERE id = %s AND status = 'RUNNING'
            """,
            (message[:4000], job_id),
        )
        conn.commit()


def succeed_job(
    conn: psycopg.Connection,
    job_id: int,
    *,
    bar_count: int,
    data_as_of: datetime | None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE backtest_jobs
            SET status = 'SUCCEEDED',
                bar_count = %s,
                data_as_of = %s,
                updated_at = NOW(),
                error_message = NULL
            WHERE id = %s AND status = 'RUNNING'
            """,
            (bar_count, data_as_of, job_id),
        )
        conn.commit()


def park_follow_live(
    conn: psycopg.Connection,
    job_id: int,
    *,
    bar_count: int,
    data_as_of: datetime | None,
    cursor_time: datetime | None,
) -> None:
    """Keep RUNNING after historical replay for incremental follow-live."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE backtest_jobs
            SET status = 'RUNNING',
                bar_count = %s,
                data_as_of = %s,
                cursor_time = %s,
                heartbeat_at = NOW(),
                updated_at = NOW(),
                error_message = NULL
            WHERE id = %s AND status = 'RUNNING'
            """,
            (bar_count, data_as_of, cursor_time, job_id),
        )
        conn.commit()


def advance_cursor(
    conn: psycopg.Connection,
    job_id: int,
    *,
    cursor_time: datetime,
    bar_count: int,
    data_as_of: datetime | None,
) -> str | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE backtest_jobs
            SET cursor_time = %s,
                bar_count = %s,
                data_as_of = COALESCE(%s, data_as_of),
                heartbeat_at = NOW(),
                updated_at = NOW()
            WHERE id = %s
            RETURNING status
            """,
            (cursor_time, bar_count, data_as_of, job_id),
        )
        row = cur.fetchone()
        conn.commit()
        return row["status"] if row else None


def load_bars_after(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    after: datetime,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (open_time)
                   open_time, open, high, low, close, volume, as_of
            FROM candles
            WHERE instrument_id = %s
              AND interval = %s
              AND open_time > %s
            ORDER BY open_time ASC, as_of DESC
            LIMIT %s
            """,
            (instrument_id, interval, after, limit),
        )
        rows = list(cur.fetchall())
    out: list[dict[str, Any]] = []
    for row in rows:
        bar = _bar_from_row(row)
        bar["_as_of"] = row["as_of"]
        bar["_open_time"] = row["open_time"]
        out.append(bar)
    return out


def clear_equity_points(conn: psycopg.Connection, job_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM backtest_equity_points WHERE job_id = %s", (job_id,))
        conn.commit()


def insert_equity_batch(
    conn: psycopg.Connection,
    job_id: int,
    points: list[tuple[datetime, Decimal]],
) -> None:
    if not points:
        return
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO backtest_equity_points (job_id, ts, equity)
            VALUES (%s, %s, %s)
            ON CONFLICT (job_id, ts) DO UPDATE SET equity = EXCLUDED.equity
            """,
            [(job_id, ts, equity) for ts, equity in points],
        )
        conn.commit()


def upsert_result(
    conn: psycopg.Connection,
    job_id: int,
    *,
    equity: Decimal,
    pnl: Decimal,
    max_drawdown: Decimal,
    trade_count: int,
    win_count: int,
    closed_trades: int,
    gaps: list[str] | None,
    signal_count: int = 0,
    skipped_signals: int = 0,
    rejection_count: int = 0,
    rejection_rate: Decimal | None = None,
    average_r: Decimal | None = None,
    expectancy: Decimal | None = None,
    total_r: Decimal | None = None,
    profit_factor: Decimal | None = None,
    closed_pnls: list[Decimal] | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO backtest_results
                (job_id, equity, pnl, max_drawdown, trade_count, win_count,
                 closed_trades, gaps, signal_count, skipped_signals,
                 rejection_count, rejection_rate, average_r, expectancy,
                 total_r, profit_factor, closed_pnls, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (job_id) DO UPDATE SET
                equity = EXCLUDED.equity,
                pnl = EXCLUDED.pnl,
                max_drawdown = EXCLUDED.max_drawdown,
                trade_count = EXCLUDED.trade_count,
                win_count = EXCLUDED.win_count,
                closed_trades = EXCLUDED.closed_trades,
                gaps = EXCLUDED.gaps,
                signal_count = EXCLUDED.signal_count,
                skipped_signals = EXCLUDED.skipped_signals,
                rejection_count = EXCLUDED.rejection_count,
                rejection_rate = EXCLUDED.rejection_rate,
                average_r = EXCLUDED.average_r,
                expectancy = EXCLUDED.expectancy,
                total_r = EXCLUDED.total_r,
                profit_factor = EXCLUDED.profit_factor,
                closed_pnls = EXCLUDED.closed_pnls,
                updated_at = NOW()
            """,
            (
                job_id,
                equity,
                pnl,
                max_drawdown,
                trade_count,
                win_count,
                closed_trades,
                Json(gaps) if gaps is not None else None,
                signal_count,
                skipped_signals,
                rejection_count,
                rejection_rate,
                average_r,
                expectancy,
                total_r,
                profit_factor,
                Json([str(value) for value in closed_pnls])
                if closed_pnls is not None
                else None,
            ),
        )
        conn.commit()
