"""R5-1 step-by-step evidence for retrying formally received failed events.

Run from the repository root with:

    runtime/python/.venv/bin/python -B \
        pir/2026-12-13-001-crypto-trade-lifecycle/iterations/005/evidence/r5-1-sweep-cases.py

No network, no real database: the connection and every db.* call used by the
real ``handle_candle`` engine are replaced with in-memory stand-ins. Strategy
fixtures are loaded from ``test_strategy_runner_sweep.py`` with ``runpy`` (that
file is only read). For each step the log records the receive order
(notification / sweep), the sweep query lower bound and result, the
``handle_candle`` result or exception, the insert outcome (unique-key dedupe
like the real ON CONFLICT DO NOTHING), the cursor, the owed retry records and
the currently persisted signal rows.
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

FIXTURE = runpy.run_path(str(RUNTIME / "tests/test_strategy_runner_sweep.py"))
INSTRUMENT = FIXTURE["INSTRUMENT"]
OTHER_INSTRUMENT = FIXTURE["OTHER_INSTRUMENT"]
INTERVAL = FIXTURE["INTERVAL"]
BASE = FIXTURE["BASE"]
Recorder = FIXTURE["_Recorder"]
bars_for = FIXTURE["bars_for"]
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


def snapshot(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            row["instrument_id"],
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


class FailPlan:
    """Fail the next N inserts that match ``predicate`` (then let them through)."""

    def __init__(
        self,
        predicate: Callable[[list[dict[str, Any]]], bool],
        remaining: int | None = 1,
    ) -> None:
        self.predicate = predicate
        self.remaining = remaining
        self.attempts = 0

    def __call__(self, rows: list[dict[str, Any]]) -> bool:
        self.attempts += 1
        if self.remaining is None:
            return bool(self.predicate(rows))
        if self.remaining > 0 and self.predicate(rows):
            self.remaining -= 1
            return True
        return False


def bar4_rows(rows: list[dict[str, Any]], instrument: str | None = None) -> bool:
    return any(
        row["bar_time"] == event(4)
        and (instrument is None or row["instrument_id"] == instrument)
        for row in rows
    )


class StepHarness:
    """RunnerApp wired to recording in-memory DB stand-ins."""

    def __init__(
        self,
        monkeypatch: MonkeyPatch,
        bars_by_instrument: dict[str, list[dict[str, str]]],
        *,
        keys: list[tuple[str, str]] | None = None,
        strategies: list[dict[str, Any]] | None = None,
        indicators: dict[int, list[dict[str, Any]]] | None = None,
        fail_insert: Callable[[list[dict[str, Any]]], bool] | None = None,
    ) -> None:
        clear_module_cache()
        monkeypatch.setenv("PG_DSN", "unused")
        self.app = RunnerApp()
        self.recorder = Recorder()
        self.receive_order: list[str] = []
        monkeypatch.setattr(self.app, "_sync_conn", lambda: nullcontext(object()))
        self.keys = keys or [(INSTRUMENT, INTERVAL)]
        monkeypatch.setattr(self.app.registry, "active_keys", lambda: list(self.keys))

        self.bar_times = {
            instrument: sorted(
                _parse_open_time(bar["open_time"]) for bar in bars
            )
            for instrument, bars in bars_by_instrument.items()
        }

        def open_times(conn, instrument_id, interval, after, limit):
            found = [
                t
                for t in self.bar_times.get(instrument_id, [])
                if after is None or t > after
            ]
            page = found[:limit]
            print(
                "  query fetch_open_times_after %s after=%s returned=%s"
                % (
                    instrument_id.split(":")[-1],
                    index_of(after),
                    [index_of(t) for t in page],
                )
            )
            return page

        monkeypatch.setattr(db, "fetch_open_times_after", open_times)

        def fetch_bars(conn, instrument_id, interval, limit, *, up_to=None):
            return FIXTURE["_cutoff_fetch_bars"](bars_by_instrument[instrument_id])(
                conn, instrument_id, interval, limit, up_to=up_to
            )

        strategies = strategies or [
            dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE)
        ]
        first_bars = bars_by_instrument[next(iter(bars_by_instrument))]
        patch_db(
            monkeypatch,
            self.recorder,
            strategies,
            sma_indicators() if indicators is None else indicators,
            first_bars,
            fetch_bars=fetch_bars,
        )

        seen: set[tuple[Any, ...]] = set()

        def insert(conn, rows):
            label = [
                "%s bar %s strategy %s"
                % (
                    row["instrument_id"].split(":")[-1],
                    index_of(row["bar_time"]),
                    row["strategy_id"],
                )
                for row in rows
            ]
            if fail_insert is not None and fail_insert(rows):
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
                    "  handle_candle %s bar=%s -> raised %s: %s"
                    % (instrument_id.split(":")[-1], index_of(ot), type(exc).__name__, exc)
                )
                raise
            print(
                "  handle_candle %s bar=%s -> signals=%s"
                % (instrument_id.split(":")[-1], index_of(ot), result)
            )
            return result

        monkeypatch.setattr(self.app, "_handle_candle_sync", sync)
        self.sync = sync
        self.fail_sync_for: dict[tuple[str, int], int] = {}
        self.fail_sync_calls: dict[tuple[str, int], int] = {}

    def _sync_with_failures(self, instrument_id, interval, open_time):
        ot = _parse_open_time(open_time)
        key = (instrument_id, index_of(ot))
        remaining = self.fail_sync_for.get(key)
        if remaining is not None and remaining > 0:
            self.fail_sync_for[key] = remaining - 1
            self.fail_sync_calls[key] = self.fail_sync_calls.get(key, 0) + 1
            print(
                "  handle_candle %s bar=%s -> injected RuntimeError (remaining=%d)"
                % (instrument_id.split(":")[-1], index_of(ot), remaining - 1)
            )
            raise RuntimeError(f"injected failure for {key}")
        return self.sync(instrument_id, interval, open_time)

    def install(self, monkeypatch: MonkeyPatch) -> None:
        monkeypatch.setattr(self.app, "_handle_candle_sync", self._sync_with_failures)

    def cursor(self, instrument: str = INSTRUMENT) -> Any:
        return index_of(self.app._cursors.get((instrument, INTERVAL)))

    def attempts(self, instrument: str = INSTRUMENT) -> dict[int, int]:
        return {
            index_of(t): n
            for t, n in self.app._attempts.get((instrument, INTERVAL), {}).items()
        }

    def show_state(self) -> None:
        print(
            "  state receive=%s cursor=%s attempts=%s rows=%s"
            % (
                self.receive_order,
                self.cursor(),
                self.attempts(),
                snapshot(self.recorder.signals),
            )
        )

    async def notify(self, index: int, instrument: str = INSTRUMENT) -> None:
        self.receive_order.append(f"notify {instrument.split(':')[-1]} {index}")
        print(f"  notify {instrument.split(':')[-1]} bar={index}")
        payload = dict(
            instrumentId=instrument,
            interval=INTERVAL,
            openTime=event(index).isoformat(),
        )
        await self.app._on_notify("candle_updated", json.dumps(payload))

    async def sweep(self, number: int) -> None:
        self.receive_order.append(f"sweep #{number}")
        print(f"  sweep #{number}")
        await self.app._sweep_once()


def case_review_rows() -> None:
    print("\n=== review rows 1-4: closes 13,13,13,9,14; bar 4 insert fails once")
    bars = bars_for([13, 13, 13, 9, 14])

    def scenario(name: str, steps: Callable[[StepHarness], Any]) -> None:
        print(f"\n--- {name}")
        with MonkeyPatch.context() as mp:
            harness = StepHarness(
                mp, {INSTRUMENT: bars}, fail_insert=FailPlan(bar4_rows)
            )
            asyncio.run(steps(harness))
            harness.show_state()
            print("  receive order: %s" % harness.receive_order)
            check(name, snapshot(harness.recorder.signals), [(INSTRUMENT, 4, "SELL", 1)])
            check(f"{name}-cursor", harness.cursor(), 5)
            check(f"{name}-attempts", harness.attempts(), {})

    async def incremental(h: StepHarness) -> None:
        for day in (1, 2, 3):
            await h.notify(day)
            h.show_state()
        await h.notify(4)
        h.show_state()
        await h.notify(5)
        h.show_state()
        await h.sweep(1)
        await h.sweep(2)
        h.show_state()

    async def sweep_first(h: StepHarness) -> None:
        await h.notify(4)
        h.show_state()
        await h.sweep(1)
        h.show_state()
        await h.notify(5)
        h.show_state()
        await h.sweep(2)
        await h.sweep(3)
        h.show_state()

    async def notify_first(h: StepHarness) -> None:
        await h.notify(4)  # cold start: cursor stays None
        h.show_state()
        await h.notify(5)
        h.show_state()
        await h.sweep(1)
        await h.sweep(2)
        h.show_state()

    async def late(h: StepHarness) -> None:
        await h.notify(5)
        h.show_state()
        await h.notify(4)
        h.show_state()
        await h.notify(5)
        h.show_state()
        await h.sweep(1)
        await h.sweep(2)
        h.show_state()

    scenario("row1-incremental", incremental)
    scenario("row2-sweep-first", sweep_first)
    scenario("row3-notify-first", notify_first)
    scenario("row4-late", late)


def case_two_strategies() -> None:
    print("\n=== two strategies: both paths, one batch write fails once")
    bars = bars_for([13, 13, 13, 9, 14])
    strategies = [
        dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE),
        dict(strategy_id=2, user_id=7, source_text=PREV_SMA_SOURCE),
    ]

    with MonkeyPatch.context() as mp:
        harness = StepHarness(
            mp,
            {INSTRUMENT: bars},
            strategies=strategies,
            fail_insert=FailPlan(bar4_rows),
        )

        async def drive() -> None:
            await harness.notify(4)  # cold-start batch of two rows fails once
            harness.show_state()
            await harness.notify(5)
            harness.show_state()
            await harness.sweep(1)
            await harness.sweep(2)
            harness.show_state()

        asyncio.run(drive())
        check(
            "two-strategies-cold-start",
            snapshot(harness.recorder.signals),
            [(INSTRUMENT, 4, "SELL", 1), (INSTRUMENT, 4, "SELL", 2)],
        )
        check("two-strategies-cursor", harness.cursor(), 5)
        check("two-strategies-attempts", harness.attempts(), {})

    with MonkeyPatch.context() as mp:
        harness = StepHarness(
            mp,
            {INSTRUMENT: bars},
            strategies=strategies,
            fail_insert=FailPlan(bar4_rows),
        )
        harness.install(mp)

        async def drive() -> None:
            await harness.notify(5)  # cold start; bar 4 only replayed as warmup
            harness.show_state()
            harness.fail_sync_for[(INSTRUMENT, 4)] = 1
            await harness.notify(4)  # late event: injected failure
            harness.show_state()
            await harness.sweep(1)
            await harness.sweep(2)
            harness.show_state()

        asyncio.run(drive())
        check(
            "two-strategies-late",
            snapshot(harness.recorder.signals),
            [(INSTRUMENT, 4, "SELL", 1), (INSTRUMENT, 4, "SELL", 2)],
        )
        check("two-strategies-late-cursor", harness.cursor(), 5)
        check("two-strategies-late-attempts", harness.attempts(), {})


def case_repeated_failure() -> None:
    print("\n=== repeated failure: late bar 4 fails twice, succeeds on the third retry")
    bars = bars_for([13, 13, 13, 9, 15, 9])
    with MonkeyPatch.context() as mp:
        harness = StepHarness(mp, {INSTRUMENT: bars})
        harness.install(mp)

        async def drive() -> None:
            for day in (1, 2, 3, 5):
                await harness.notify(day)
            harness.show_state()
            harness.fail_sync_for[(INSTRUMENT, 4)] = 2
            await harness.notify(4)  # late duplicate: attempt 1 fails
            harness.show_state()
            await harness.notify(4)  # late duplicate: attempt 2 fails
            harness.show_state()
            await harness.sweep(1)  # attempt 3 succeeds
            harness.show_state()
            for _ in range(2):
                for day in range(1, 7):
                    await harness.notify(day)
                await harness.sweep(2)
            harness.show_state()

        asyncio.run(drive())
        check(
            "repeated-failure",
            snapshot(harness.recorder.signals),
            [(INSTRUMENT, 4, "SELL", 1), (INSTRUMENT, 6, "SELL", 1)],
        )
        check("repeated-failure-cursor", harness.cursor(), 6)
        check("repeated-failure-attempts", harness.attempts(), {})


def case_interleaving() -> None:
    print("\n=== interleaving A: cold-start bar 4 fails, sweep retry fails, bar 5 arrives")
    bars = bars_for([13, 13, 13, 9, 14])
    with MonkeyPatch.context() as mp:
        harness = StepHarness(
            mp, {INSTRUMENT: bars}, fail_insert=FailPlan(bar4_rows, remaining=2)
        )

        async def drive() -> None:
            await harness.notify(4)
            harness.show_state()
            await harness.sweep(1)  # walk from empty cursor: bar 4 fails again
            harness.show_state()
            await harness.notify(5)
            harness.show_state()
            await harness.sweep(2)
            await harness.sweep(3)
            harness.show_state()

        asyncio.run(drive())
        check(
            "interleave-cold-start",
            snapshot(harness.recorder.signals),
            [(INSTRUMENT, 4, "SELL", 1)],
        )
        check("interleave-cold-start-cursor", harness.cursor(), 5)
        check("interleave-cold-start-attempts", harness.attempts(), {})

    print("\n=== interleaving B: bar 5 first, late bar 4 fails, sweep retry fails, next sweep succeeds")
    with MonkeyPatch.context() as mp:
        harness = StepHarness(
            mp, {INSTRUMENT: bars}, fail_insert=FailPlan(bar4_rows, remaining=2)
        )

        async def drive() -> None:
            await harness.notify(5)
            harness.show_state()
            await harness.notify(4)  # late duplicate: attempt 1 fails
            harness.show_state()
            await harness.sweep(1)  # owed retry: attempt 2 fails
            harness.show_state()
            await harness.sweep(2)  # owed retry succeeds
            harness.show_state()

        asyncio.run(drive())
        check(
            "interleave-late",
            snapshot(harness.recorder.signals),
            [(INSTRUMENT, 4, "SELL", 1)],
        )
        check("interleave-late-cursor", harness.cursor(), 5)
        check("interleave-late-attempts", harness.attempts(), {})


def case_sixth_bar() -> None:
    print("\n=== sixth bar: recovered paths must equal ordered 1..6 decisions")
    bars = bars_for([13, 13, 13, 9, 15, 9])

    def run(scenario: str) -> list[tuple[Any, ...]]:
        with MonkeyPatch.context() as mp:
            fail_insert = FailPlan(bar4_rows) if scenario == "cold-start" else None
            harness = StepHarness(
                mp, {INSTRUMENT: bars}, fail_insert=fail_insert
            )
            if scenario == "late":
                harness.install(mp)

            async def drive() -> None:
                if scenario == "cold-start":
                    await harness.notify(4)
                    await harness.notify(5)
                    await harness.sweep(1)
                    await harness.notify(6)
                    await harness.sweep(2)
                elif scenario == "late":
                    await harness.notify(5)
                    harness.fail_sync_for[(INSTRUMENT, 4)] = 1
                    await harness.notify(4)
                    await harness.sweep(1)
                    await harness.notify(6)
                    await harness.sweep(2)
                else:
                    for day in range(1, 7):
                        await harness.notify(day)

            asyncio.run(drive())
            harness.show_state()
            return [
                (
                    index_of(row["bar_time"]),
                    row["side"],
                    row["strategy_id"],
                    row["payload"].get("previous"),
                    row["payload"].get("current"),
                )
                for row in sorted(
                    harness.recorder.signals, key=lambda r: r["bar_time"]
                )
            ]

    ordered = run("ordered")
    cold = run("cold-start")
    late = run("late")
    print(f"  ordered={ordered}")
    print(f"  cold-start={cold}")
    print(f"  late={late}")
    check("sixth-bar-cold-start", cold, ordered)
    check("sixth-bar-late", late, ordered)
    check(
        "sixth-bar-shape",
        ordered,
        [(4, "SELL", 1, 13.0, 35 / 3), (6, "SELL", 1, 37 / 3, 11.0)],
    )


def case_count_warmup() -> None:
    print("\n=== count strategy: late retry writes only the event signal, never warmup")
    bars = bars_for([13, 13, 13, 9, 14])
    with MonkeyPatch.context() as mp:
        harness = StepHarness(
            mp,
            {INSTRUMENT: bars},
            strategies=[dict(strategy_id=1, user_id=7, source_text=COUNT_SOURCE)],
            indicators={},
        )
        harness.install(mp)

        async def drive() -> None:
            await harness.notify(5)  # rebuild: warmup 1..4 discarded
            harness.show_state()
            harness.fail_sync_for[(INSTRUMENT, 3)] = 1
            await harness.notify(3)
            harness.show_state()
            await harness.sweep(1)
            harness.show_state()

        asyncio.run(drive())
        wrote = sorted(
            (index_of(row["bar_time"]), row["payload"]["n"])
            for row in harness.recorder.signals
        )
        check("count-warmup", wrote, [(3, 3), (5, 5)])
        check("count-warmup-cursor", harness.cursor(), 5)
        check("count-warmup-attempts", harness.attempts(), {})


CASES = [
    case_review_rows,
    case_two_strategies,
    case_repeated_failure,
    case_interleaving,
    case_sixth_bar,
    case_count_warmup,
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
