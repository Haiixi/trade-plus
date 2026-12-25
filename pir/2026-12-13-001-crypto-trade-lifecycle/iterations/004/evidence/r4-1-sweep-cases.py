"""R4-1 step-by-step evidence for the strategy-runner sweep/backfill fix.

Run from the repository root with:

    runtime/python/.venv/bin/python -B \
        pir/2026-12-13-001-crypto-trade-lifecycle/iterations/004/evidence/r4-1-sweep-cases.py

No network, no real database: the connection and every db.* call used by the
real ``handle_candle`` engine are replaced with in-memory stand-ins. Strategy
fixtures are loaded from ``test_strategy_runner_event_order.py`` with
``runpy`` (that file is not modified). For each step the log records the
persisted bar times, the receive order (notification / sweep), the sweep query
lower bound and its result, the ``handle_candle`` result or exception, the
insert outcome (unique-key dedupe like the real ON CONFLICT DO NOTHING), the
cursor, and the currently persisted signal rows.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import runpy
from pytest import MonkeyPatch

ROOT = Path(__file__).resolve().parents[5]
RUNTIME = ROOT / "runtime/python"
sys.path.insert(0, str(RUNTIME))

from tradepulse_runtime.strategy_runner import db  # noqa: E402
from tradepulse_runtime.strategy_runner.app import RunnerApp, _parse_open_time  # noqa: E402
from tradepulse_runtime.strategy_runner.executor import clear_module_cache  # noqa: E402

FIXTURE = runpy.run_path(str(RUNTIME / "tests/test_strategy_runner_event_order.py"))
INSTRUMENT = FIXTURE["INSTRUMENT"]
INTERVAL = "5m"
BASE = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)
Recorder = FIXTURE["_Recorder"]
bars_with_closes = FIXTURE["_bars_with_closes"]
cutoff_fetch_bars = FIXTURE["_cutoff_fetch_bars"]
patch_db = FIXTURE["_patch_db"]
sma_indicators = FIXTURE["_sma_indicators"]
PREV_SMA_SOURCE = FIXTURE["PREV_SMA_SOURCE"]
COUNT_SOURCE = FIXTURE["COUNT_SOURCE"]

FAILURES: list[str] = []


def event(index: int) -> datetime:
    return BASE + timedelta(minutes=5 * (index - 1))


def index_of(stamp: datetime | None) -> Any:
    if stamp is None:
        return None
    delta = _parse_open_time(stamp) - BASE
    return 1 + delta // timedelta(minutes=5)


def bars_for(closes: list[float]) -> list[dict[str, str]]:
    bars = bars_with_closes(closes)
    for index, bar in enumerate(bars, 1):
        bar.update(open_time=event(index).isoformat(), high="15", low="8")
    return bars


def snapshot(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            index_of(row["bar_time"]),
            row["side"],
            row["strategy_id"],
        )
        for row in sorted(rows, key=lambda r: (r["bar_time"], r["strategy_id"]))
    ]


def check(case: str, actual: Any, expected: Any) -> None:
    status = "PASS" if actual == expected else "FAIL"
    print(f"CASE {case}: {status} expected={expected} actual={actual}")
    if status == "FAIL":
        FAILURES.append(case)


class StepHarness:
    """RunnerApp wired to recording in-memory DB stand-ins."""

    def __init__(
        self,
        monkeypatch: MonkeyPatch,
        bars: list[dict[str, str]],
        *,
        strategies: list[dict[str, Any]] | None = None,
        indicators: dict[int, list[dict[str, Any]]] | None = None,
        fail_insert: Callable[[list[dict[str, Any]]], bool] | None = None,
    ) -> None:
        clear_module_cache()
        monkeypatch.setenv("PG_DSN", "unused")
        self.app = RunnerApp()
        self.recorder = Recorder()
        monkeypatch.setattr(self.app, "_sync_conn", lambda: nullcontext(object()))
        monkeypatch.setattr(
            self.app.registry, "active_keys", lambda: [(INSTRUMENT, INTERVAL)]
        )

        self.bar_times = sorted(_parse_open_time(bar["open_time"]) for bar in bars)

        def open_times(conn, instrument_id, interval, after, limit):
            found = [
                t
                for t in self.bar_times
                if after is None or t > after
            ]
            page = found[:limit]
            print(
                "  query fetch_open_times_after after=%s returned=%s"
                % (index_of(after), [index_of(t) for t in page])
            )
            return page

        monkeypatch.setattr(db, "fetch_open_times_after", open_times)

        def fetch_bars(conn, instrument_id, interval, limit, *, up_to=None):
            return cutoff_fetch_bars(bars)(
                conn, instrument_id, interval, limit, up_to=up_to
            )

        strategies = strategies or [
            dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE)
        ]
        patch_db(
            monkeypatch,
            self.recorder,
            strategies,
            sma_indicators() if indicators is None else indicators,
            bars,
            fetch_bars=fetch_bars,
        )

        seen: set[tuple[Any, ...]] = set()
        self.dedupe_count = 0
        self.fail_count = 0

        def insert(conn, rows):
            label = [
                "bar %s strategy %s" % (index_of(row["bar_time"]), row["strategy_id"])
                for row in rows
            ]
            if fail_insert is not None and fail_insert(rows):
                self.fail_count += 1
                print(f"  insert attempt {label} -> FAILED ConnectionError (before commit)")
                raise ConnectionError("simulated insert failure before commit")
            new = 0
            for row in rows:
                key = (
                    row["strategy_id"],
                    row["instrument_id"],
                    row["interval"],
                    row["bar_time"],
                )
                if key not in seen:
                    seen.add(key)
                    self.recorder.signals.append(row)
                    new += 1
            self.dedupe_count += len(rows) - new
            print(
                f"  insert attempt {label} -> committed rows={len(rows)} new={new} "
                f"deduped={len(rows) - new}"
            )
            return len(rows)

        monkeypatch.setattr(db, "insert_signals", insert)

        real_sync = self.app._handle_candle_sync

        def sync(instrument_id, interval, open_time):
            ot = _parse_open_time(open_time)
            try:
                result = real_sync(instrument_id, interval, open_time)
            except Exception as exc:  # noqa: BLE001
                print(
                    "  handle_candle bar=%s -> raised %s: %s"
                    % (index_of(ot), type(exc).__name__, exc)
                )
                raise
            print("  handle_candle bar=%s -> signals=%s" % (index_of(ot), result))
            return result

        monkeypatch.setattr(self.app, "_handle_candle_sync", sync)

    def cursor(self) -> Any:
        return index_of(self.app._cursors.get((INSTRUMENT, INTERVAL)))

    def attempts(self) -> dict[int, int]:
        return {
            index_of(t): n
            for t, n in self.app._attempts.get((INSTRUMENT, INTERVAL), {}).items()
        }

    def show_state(self) -> None:
        print(
            "  cursor=%s attempts=%s rows=%s"
            % (self.cursor(), self.attempts(), snapshot(self.recorder.signals))
        )

    async def notify(self, index: int) -> None:
        print(f"  notify bar={index}")
        payload = dict(
            instrumentId=INSTRUMENT,
            interval=INTERVAL,
            openTime=event(index).isoformat(),
        )
        await self.app._on_notify("candle_updated", json.dumps(payload))

    async def sweep(self, number: int) -> None:
        print(f"  sweep #{number}")
        await self.app._sweep_once()


def fail_once() -> Callable[[list[dict[str, Any]]], bool]:
    state = {"remaining": 1}

    def fail(rows: list[dict[str, Any]]) -> bool:
        if state["remaining"]:
            state["remaining"] -= 1
            return True
        return False

    return fail


def case_sweep_first() -> None:
    print("\n=== case sweep-first: closes 13,13,13,9,14; bar 4 fails; sweep before notify 5")
    bars = bars_for([13, 13, 13, 9, 14])
    print("  persisted candles=%s" % [index_of(t) for t in sorted(
        _parse_open_time(b["open_time"]) for b in bars
    )])
    with MonkeyPatch.context() as mp:
        harness = StepHarness(mp, bars, fail_insert=fail_once())

        async def drive() -> None:
            for day in (1, 2, 3):
                await harness.notify(day)
                harness.show_state()
            await harness.notify(4)
            harness.show_state()
            await harness.sweep(1)
            harness.show_state()
            await harness.notify(5)
            harness.show_state()
            await harness.sweep(2)
            await harness.sweep(3)
            harness.show_state()

        asyncio.run(drive())
        check("sweep-first", snapshot(harness.recorder.signals), [(4, "SELL", 1)])


def case_notify_first() -> None:
    print("\n=== case notify-first: closes 13,13,13,9,14; bar 4 fails; notify 5 first")
    bars = bars_for([13, 13, 13, 9, 14])
    print("  persisted candles=%s" % [index_of(t) for t in sorted(
        _parse_open_time(b["open_time"]) for b in bars
    )])
    with MonkeyPatch.context() as mp:
        harness = StepHarness(mp, bars, fail_insert=fail_once())

        async def drive() -> None:
            for day in (1, 2, 3):
                await harness.notify(day)
                harness.show_state()
            await harness.notify(4)
            harness.show_state()
            await harness.notify(5)
            harness.show_state()
            await harness.sweep(1)
            await harness.sweep(2)
            harness.show_state()

        asyncio.run(drive())
        check("notify-first", snapshot(harness.recorder.signals), [(4, "SELL", 1)])


def case_skipped() -> None:
    print("\n=== case skipped: closes 13,13,13,9,9; bar 4 persisted but never notified")
    bars = bars_for([13, 13, 13, 9, 9])
    print("  persisted candles=%s" % [index_of(t) for t in sorted(
        _parse_open_time(b["open_time"]) for b in bars
    )])
    with MonkeyPatch.context() as mp:
        harness = StepHarness(mp, bars)

        async def drive() -> None:
            for day in (1, 2, 3, 5):
                await harness.notify(day)
                harness.show_state()
            await harness.sweep(1)
            await harness.sweep(2)
            harness.show_state()

        asyncio.run(drive())
        check("skipped", snapshot(harness.recorder.signals), [(4, "SELL", 1)])


def case_two_strategies() -> None:
    print("\n=== case two-strategies: same two strategies SELL on bar 4; one batch write fails")
    bars = bars_for([13, 13, 13, 9, 14])
    strategies = [
        dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE),
        dict(strategy_id=2, user_id=7, source_text=PREV_SMA_SOURCE),
    ]
    with MonkeyPatch.context() as mp:
        harness = StepHarness(
            mp, bars, strategies=strategies, fail_insert=fail_once()
        )

        async def drive() -> None:
            for day in (1, 2, 3):
                await harness.notify(day)
            await harness.notify(4)
            harness.show_state()
            await harness.notify(5)
            harness.show_state()
            await harness.sweep(1)
            harness.show_state()

        asyncio.run(drive())
        check(
            "two-strategies",
            snapshot(harness.recorder.signals),
            [(4, "SELL", 1), (4, "SELL", 2)],
        )


def case_first_rebuild_failure() -> None:
    print("\n=== case first-rebuild-failure: cold-start rebuild for bar 4; write fails")
    bars = bars_for([13, 13, 13, 9, 14])
    with MonkeyPatch.context() as mp:
        harness = StepHarness(mp, bars, fail_insert=fail_once())

        async def drive() -> None:
            await harness.notify(4)  # no cursor yet: first event rebuilds 1..4
            harness.show_state()
            await harness.sweep(1)
            harness.show_state()

        asyncio.run(drive())
        check(
            "first-rebuild-failure",
            snapshot(harness.recorder.signals),
            [(4, "SELL", 1)],
        )


def case_incremental_failure() -> None:
    print("\n=== case incremental-failure: 1,2,3 incremental; bar 4 write fails")
    bars = bars_for([13, 13, 13, 9, 14])
    with MonkeyPatch.context() as mp:
        harness = StepHarness(mp, bars, fail_insert=fail_once())

        async def drive() -> None:
            for day in (1, 2, 3):
                await harness.notify(day)
            await harness.notify(4)
            harness.show_state()
            await harness.sweep(1)
            harness.show_state()

        asyncio.run(drive())
        check(
            "incremental-failure",
            snapshot(harness.recorder.signals),
            [(4, "SELL", 1)],
        )


def case_sixth_bar() -> None:
    print("\n=== case sixth-bar: recovery then bar 6 must equal ordered 1..6 decisions")
    bars = bars_for([13, 13, 13, 9, 15, 9])
    with MonkeyPatch.context() as mp:
        recovered = StepHarness(mp, bars, fail_insert=fail_once())

        async def drive_recovered() -> None:
            for day in (1, 2, 3):
                await recovered.notify(day)
            await recovered.notify(4)
            recovered.show_state()
            await recovered.notify(5)
            await recovered.notify(6)
            await recovered.sweep(1)
            recovered.show_state()

        asyncio.run(drive_recovered())
        recovered_rows = snapshot(recovered.recorder.signals)

        print("  --- ordered reference: fresh RunnerApp, notifications 1..6 ---")
        ordered = StepHarness(mp, bars)

        async def drive_ordered() -> None:
            for day in range(1, 7):
                await ordered.notify(day)
            ordered.show_state()

        asyncio.run(drive_ordered())
        ordered_rows = snapshot(ordered.recorder.signals)

        print(f"  recovered rows={recovered_rows}")
        print(f"  ordered   rows={ordered_rows}")
        check("sixth-bar", recovered_rows, ordered_rows)
        check("sixth-bar-shape", recovered_rows, [(4, "SELL", 1), (6, "SELL", 1)])


CASES = [
    case_sweep_first,
    case_notify_first,
    case_skipped,
    case_two_strategies,
    case_first_rebuild_failure,
    case_incremental_failure,
    case_sixth_bar,
]


def main() -> int:
    logging.disable(logging.CRITICAL)
    for case in CASES:
        case()
    if FAILURES:
        print("\nRESULT: FAIL %s" % FAILURES)
        return 1
    print("\nRESULT: PASS all %d cases" % len(CASES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
