"""Run a single claimed backtest job (optional follow-live tail)."""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime
from decimal import Decimal
from typing import Any

from tradepulse_runtime.analysis.trend_core import core_htf_interval, core_resample_bars
from tradepulse_runtime.backtest import coverage, db
from tradepulse_runtime.backtest.state import BacktestState
from tradepulse_runtime.strategy_runner.executor import clear_module_cache, run_on_bar

logger = logging.getLogger(__name__)

_BARS_WINDOW = 300
_FLUSH_EVERY = 500
_LIVE_POLL = float(os.environ.get("FOLLOW_LIVE_POLL_SEC", "2"))


def _process_bar(
    *,
    source: str,
    strategy_id: int,
    instrument_id: str,
    interval: str,
    bar: dict[str, Any],
    state: BacktestState,
    window: list[dict[str, str]],
) -> None:
    slim = {
        "open_time": bar["open_time"],
        "open": bar["open"],
        "high": bar["high"],
        "low": bar["low"],
        "close": bar["close"],
        "volume": bar["volume"],
    }
    window.append(slim)
    if len(window) > _BARS_WINDOW:
        del window[: len(window) - _BARS_WINDOW]

    ctx = {
        "bar": slim,
        "bars": list(window),
        "instrument_id": instrument_id,
        "interval": interval,
        "params": {},
        "htf_interval": core_htf_interval(interval),
        "htf_bars": core_resample_bars(window, interval),
    }
    sig = run_on_bar(source, ctx, strategy_id=strategy_id)
    if sig is not None:
        payload = sig.get("payload") or {}
        state.apply_signal(sig["side"], Decimal(slim["close"]), payload.get("stop"))
    state.mark(Decimal(slim["close"]))


def _follow_live_loop(
    conn: Any,
    job: dict[str, Any],
    *,
    source: str,
    state: BacktestState,
    window: list[dict[str, str]],
    cursor: datetime,
    bar_count: int,
    data_as_of: datetime | None,
    gaps: list[str] | None,
    runner_id: str,
) -> None:
    job_id = int(job["id"])
    strategy_id = int(job["strategy_id"])
    instrument_id = str(job["instrument_id"])
    interval = str(job["interval"])
    logger.info(
        "job %s entering follow-live cursor=%s bars=%s runner=%s",
        job_id,
        cursor,
        bar_count,
        runner_id,
    )
    while True:
        status = db.heartbeat(conn, job_id)
        if status == "CANCELLED":
            logger.info("job %s follow-live cancelled", job_id)
            return
        if status != "RUNNING":
            return

        bars = db.load_bars_after(conn, instrument_id, interval, cursor, limit=50)
        if not bars:
            time.sleep(_LIVE_POLL)
            continue

        batch: list[tuple[datetime, Decimal]] = []
        try:
            for bar in bars:
                status = db.heartbeat(conn, job_id)
                if status == "CANCELLED":
                    return
                _process_bar(
                    source=source,
                    strategy_id=strategy_id,
                    instrument_id=instrument_id,
                    interval=interval,
                    bar=bar,
                    state=state,
                    window=window,
                )
                ts = bar["_open_time"]
                batch.append((ts, state.equity))
                cursor = ts
                bar_count += 1
                as_of = bar.get("_as_of")
                if isinstance(as_of, datetime):
                    if data_as_of is None or as_of > data_as_of:
                        data_as_of = as_of
        except Exception as exc:  # noqa: BLE001
            db.fail_job(conn, job_id, f"on_bar failed: {exc}")
            return

        if batch:
            db.insert_equity_batch(conn, job_id, batch)
        db.upsert_result(
            conn,
            job_id,
            equity=state.equity,
            pnl=state.pnl,
            max_drawdown=state.max_drawdown,
            trade_count=state.trade_count,
            win_count=state.win_count,
            closed_trades=state.closed_trades,
            gaps=gaps,
            signal_count=state.signal_count,
            skipped_signals=state.skipped_signals,
            rejection_count=state.skipped_signals,
            rejection_rate=state.rejection_rate,
            average_r=state.average_r,
            expectancy=state.expectancy,
            total_r=state.total_r,
            profit_factor=state.profit_factor,
            closed_pnls=state.closed_pnls,
        )
        status = db.advance_cursor(
            conn,
            job_id,
            cursor_time=cursor,
            bar_count=bar_count,
            data_as_of=data_as_of,
        )
        if status == "CANCELLED":
            return


def run_job(conn: Any, job: dict[str, Any], *, runner_id: str) -> None:
    job_id = int(job["id"])
    strategy_id = int(job["strategy_id"])
    instrument_id = str(job["instrument_id"])
    interval = str(job["interval"])
    start = job["start_time"]
    end = job["end_time"]
    allow_gaps = bool(job["allow_gaps"])
    follow_live = bool(job.get("follow_live"))
    initial_cash = Decimal(str(job["initial_cash"]))

    status = db.heartbeat(conn, job_id)
    if status == "CANCELLED":
        return

    source, _version_id = db.load_job_source(conn, strategy_id)
    bars = db.load_bars(conn, instrument_id, interval, start, end)
    open_times = [b["_open_time"] for b in bars]
    gaps = coverage.find_gaps(open_times, interval, start=start, end=end)

    if gaps and not allow_gaps:
        db.fail_job(conn, job_id, coverage.summarize_gaps(gaps))
        return

    db.clear_equity_points(conn, job_id)
    clear_module_cache()
    state = BacktestState(initial_cash)
    buffer: list[tuple[datetime, Decimal]] = []
    data_as_of: datetime | None = None
    window: list[dict[str, str]] = []
    cursor: datetime | None = None

    for i, bar in enumerate(bars):
        if i % 50 == 0:
            status = db.heartbeat(conn, job_id)
            if status == "CANCELLED":
                logger.info("job %s cancelled mid-run", job_id)
                return

        try:
            _process_bar(
                source=source,
                strategy_id=strategy_id,
                instrument_id=instrument_id,
                interval=interval,
                bar=bar,
                state=state,
                window=window,
            )
        except Exception as exc:  # noqa: BLE001
            db.fail_job(conn, job_id, f"on_bar failed: {exc}")
            return

        ts = bar["_open_time"]
        cursor = ts
        buffer.append((ts, state.equity))
        as_of = bar.get("_as_of")
        if isinstance(as_of, datetime):
            if data_as_of is None or as_of > data_as_of:
                data_as_of = as_of

        if len(buffer) >= _FLUSH_EVERY:
            db.insert_equity_batch(conn, job_id, buffer)
            buffer.clear()

    if buffer:
        db.insert_equity_batch(conn, job_id, buffer)

    gaps_out = gaps if allow_gaps and gaps else None
    db.upsert_result(
        conn,
        job_id,
        equity=state.equity,
        pnl=state.pnl,
        max_drawdown=state.max_drawdown,
        trade_count=state.trade_count,
        win_count=state.win_count,
        closed_trades=state.closed_trades,
        gaps=gaps_out,
        signal_count=state.signal_count,
        skipped_signals=state.skipped_signals,
        rejection_count=state.skipped_signals,
        rejection_rate=state.rejection_rate,
        average_r=state.average_r,
        expectancy=state.expectancy,
        total_r=state.total_r,
        profit_factor=state.profit_factor,
        closed_pnls=state.closed_pnls,
    )

    if follow_live:
        if cursor is None:
            # no historical bars — wait for first bar after end
            cursor = end if isinstance(end, datetime) else start
        db.park_follow_live(
            conn,
            job_id,
            bar_count=len(bars),
            data_as_of=data_as_of,
            cursor_time=cursor,
        )
        _follow_live_loop(
            conn,
            job,
            source=source,
            state=state,
            window=window,
            cursor=cursor,
            bar_count=len(bars),
            data_as_of=data_as_of,
            gaps=gaps_out,
            runner_id=runner_id,
        )
        return

    db.succeed_job(conn, job_id, bar_count=len(bars), data_as_of=data_as_of)
    logger.info(
        "job %s SUCCEEDED bars=%s equity=%s trades=%s runner=%s",
        job_id,
        len(bars),
        state.equity,
        state.trade_count,
        runner_id,
    )
