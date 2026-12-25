"""Run with runtime/python/.venv/bin/python -B from the task root. No network."""
import asyncio
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import runpy
import sys

from pytest import MonkeyPatch

runtime = Path("runtime/python").resolve()
sys.path.insert(0, str(runtime))
from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.app import RunnerApp

fixture = runpy.run_path(str(runtime / "tests/test_strategy_runner_event_order.py"))
instrument = fixture["INSTRUMENT"]
base = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)


def event(index):
    return base + timedelta(minutes=5 * (index - 1))


def index_of(stamp):
    return 1 + (stamp - base) // timedelta(minutes=5)


async def run(case):
    fixture["clear_module_cache"]()
    recorder = fixture["_Recorder"]()
    closes = [13, 13, 13, 9, 9 if case == "skipped" else 14]
    bars = fixture["_bars_with_closes"](closes)
    for index, bar in enumerate(bars, 1):
        bar.update(open_time=event(index).isoformat(), high="15", low="8")
    sweeps = []

    def open_times(conn, symbol, interval, after, limit):
        # Mirrors db.fetch_open_times_after ORDER BY open_time ASC LIMIT ...
        found = [event(i) for i in range(1, 6) if after is None or event(i) > after]
        sweeps.append((index_of(after) if after else None, [index_of(t) for t in found[:limit]]))
        return found[:limit]

    with MonkeyPatch.context() as patch:
        patch.setenv("PG_DSN", "unused")
        app = RunnerApp()
        patch.setattr(app, "_sync_conn", lambda: nullcontext(object()))
        patch.setattr(app.registry, "active_keys", lambda: [(instrument, "5m")])
        patch.setattr(db, "fetch_open_times_after", open_times)
        fixture["_patch_db"](patch, recorder,
            [dict(strategy_id=1, user_id=7, source_text=fixture["PREV_SMA_SOURCE"])],
            fixture["_sma_indicators"](), bars, fetch_bars=fixture["_cutoff_fetch_bars"](bars))

        async def notify(day):
            payload = dict(instrumentId=instrument, interval="5m", openTime=event(day).isoformat())
            await app._on_notify("candle_updated", json.dumps(payload))

        for day in (1, 2, 3):
            await notify(day)
        if case != "skipped":
            fixture["_flaky_insert"](patch)
            await notify(4)
            assert not recorder.signals
        if case == "sweep-first":
            await app._sweep_once()
        await notify(5)
        await app._sweep_once()
        await app._sweep_once()
        rows = [(index_of(row["bar_time"]), row["side"]) for row in recorder.signals]
        print(case, "sweeps (after, returned)", sweeps, "rows", rows)
        return rows


if __name__ == "__main__":
    logging.disable(logging.ERROR)
    cases = ("sweep-first", "notify-first", "skipped")
    results = [asyncio.run(run(case)) for case in cases]
    assert results == [[(4, "SELL")]] * len(cases), "expected one SELL on bar 4"
