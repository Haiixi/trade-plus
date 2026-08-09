"""Run a single claimed backtest job."""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from typing import Any

from tradepulse_runtime.backtest import coverage, db
from tradepulse_runtime.backtest.state import BacktestState
from tradepulse_runtime.strategy_runner.executor import clear_module_cache, run_on_bar

logger = logging.getLogger(__name__)

_BARS_WINDOW = 300
_FLUSH_EVERY = 500


def run_job(conn: Any, job: dict[str, Any], *, runner_id: str) -> None:
    job_id = int(job["id"])
    strategy_id = int(job["strategy_id"])
    instrument_id = str(job["instrument_id"])
    interval = str(job["interval"])
    start = job["start_time"]
    end = job["end_time"]
    allow_gaps = bool(job["allow_gaps"])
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

    for i, bar in enumerate(bars):
        if i % 50 == 0:
            status = db.heartbeat(conn, job_id)
            if status == "CANCELLED":
                logger.info("job %s cancelled mid-run", job_id)
                return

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
            window = window[-_BARS_WINDOW:]

        ctx = {
            "bar": slim,
            "bars": list(window),
            "instrument_id": instrument_id,
            "interval": interval,
            "params": {},
        }
        try:
            sig = run_on_bar(source, ctx, strategy_id=strategy_id)
        except Exception as exc:  # noqa: BLE001 — fail job with message
            db.fail_job(conn, job_id, f"on_bar failed: {exc}")
            return

        if sig is not None:
            state.apply_signal(sig["side"], Decimal(slim["close"]))
        state.mark(Decimal(slim["close"]))

        ts = bar["_open_time"]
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

    db.upsert_result(
        conn,
        job_id,
        equity=state.equity,
        pnl=state.pnl,
        max_drawdown=state.max_drawdown,
        trade_count=state.trade_count,
        gaps=gaps if allow_gaps and gaps else None,
    )
    db.succeed_job(conn, job_id, bar_count=len(bars), data_as_of=data_as_of)
    logger.info(
        "job %s SUCCEEDED bars=%s equity=%s trades=%s runner=%s",
        job_id,
        len(bars),
        state.equity,
        state.trade_count,
        runner_id,
    )
