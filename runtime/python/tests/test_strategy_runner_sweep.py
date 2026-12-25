"""Sweep cursor as contiguous completed progress: gap backfill + bounded retries.

The cursor must only cross bars that really completed. A notification that
leapfrogs a gap (missed notification, failed write) first walks the gap in
ascending order. Every formally received bar whose write failed is booked:
forward entries fence the cursor and are listed by the walk, while behind
entries (late events, or a cold-start event a later notification leapfrogged)
never block the cursor and are retried by the sweep's owed pass until
``SWEEP_MAX_ATTEMPTS`` gives up on them.

All DB access is monkeypatched: the fixtures (engine/executor strategies,
recorder, bar helpers) are reused from ``test_strategy_runner_event_order.py``
via ``runpy`` so that file stays untouched, while the real
``RunnerApp.handle_candle_async`` / ``RunnerApp._sweep_once`` entry points run.
"""

from __future__ import annotations

import asyncio
import json
import runpy
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import pytest

from tradepulse_runtime.strategy_runner import app as app_module
from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.app import RunnerApp, _parse_open_time
from tradepulse_runtime.strategy_runner.executor import clear_module_cache

_FIXTURE = runpy.run_path(
    str(Path(__file__).with_name("test_strategy_runner_event_order.py"))
)
INSTRUMENT = _FIXTURE["INSTRUMENT"]
OTHER_INSTRUMENT = "BINANCE:SPOT:ETHUSDT"
INTERVAL = "5m"
BASE = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)

_Recorder = _FIXTURE["_Recorder"]
_bars_with_closes = _FIXTURE["_bars_with_closes"]
_cutoff_fetch_bars = _FIXTURE["_cutoff_fetch_bars"]
_patch_db = _FIXTURE["_patch_db"]
_sma_indicators = _FIXTURE["_sma_indicators"]
PREV_SMA_SOURCE = _FIXTURE["PREV_SMA_SOURCE"]
COUNT_SOURCE = _FIXTURE["COUNT_SOURCE"]


@pytest.fixture(autouse=True)
def _fresh_module_cache():
    clear_module_cache()
    yield
    clear_module_cache()


def event(index: int) -> datetime:
    return BASE + timedelta(minutes=5 * (index - 1))


def bars_for(closes: list[float]) -> list[dict[str, str]]:
    bars = _bars_with_closes(closes)
    for index, bar in enumerate(bars, 1):
        bar.update(open_time=event(index).isoformat(), high="15", low="8")
    return bars


def _times(bars: list[dict[str, str]]) -> list[datetime]:
    return sorted(_parse_open_time(bar["open_time"]) for bar in bars)


def _fail_once() -> Callable[[list[dict[str, Any]]], bool]:
    state = {"remaining": 1}

    def fail(rows: list[dict[str, Any]]) -> bool:
        if state["remaining"] > 0:
            state["remaining"] -= 1
            return True
        return False

    return fail


def _raise_for(
    harness: Harness,
    index: int,
    *,
    times: int | None = None,
    instrument: str = INSTRUMENT,
) -> Callable[[str, str, Any], Any]:
    """Override ``_handle_candle_sync`` to raise for ``event(index)``.

    ``times=None`` fails on every call for ``instrument``; otherwise only the
    first ``times`` calls fail and later calls fall through to the recorded
    handler. Failed calls are still recorded in ``sync_calls`` so call counts
    stay meaningful.
    """
    state = {"remaining": times}

    def sync(instrument_id: str, interval: str, open_time: Any) -> Any:
        ot = _parse_open_time(open_time)
        if (
            instrument_id == instrument
            and ot == event(index)
            and (state["remaining"] is None or state["remaining"] > 0)
        ):
            if state["remaining"] is not None:
                state["remaining"] -= 1
            exc = RuntimeError(f"simulated failure for bar {index}")
            harness.sync_calls.append((instrument_id, ot))
            harness.sync_results.append((instrument_id, ot, exc))
            raise exc
        return harness.recording_sync(instrument_id, interval, open_time)

    return sync


def _install_insert(
    monkeypatch,
    recorder,
    fail: Callable[[list[dict[str, Any]]], bool] | None = None,
) -> None:
    """Mirror the signals unique key with ON CONFLICT DO NOTHING (+ failure hook)."""
    seen: set[tuple[Any, ...]] = set()

    def insert(conn, rows):
        if fail is not None and fail(rows):
            raise ConnectionError("simulated insert failure before commit")
        for row in rows:
            key = (
                row["strategy_id"],
                row["instrument_id"],
                row["interval"],
                row["bar_time"],
            )
            if key not in seen:
                seen.add(key)
                recorder.signals.append(row)
        return len(rows)

    monkeypatch.setattr(db, "insert_signals", insert)


class Harness:
    """Drive the real RunnerApp against recording DB stand-ins."""

    def __init__(
        self,
        monkeypatch,
        recorder,
        bars_by_instrument: dict[str, list[dict[str, str]]],
        *,
        keys: list[tuple[str, str]] | None = None,
        strategies: list[dict[str, Any]] | None = None,
        indicators: dict[int, list[dict[str, Any]]] | None = None,
        insert_fail: Callable[[list[dict[str, Any]]], bool] | None = None,
        cold_start_max_age: int = 0,
    ) -> None:
        monkeypatch.setenv("PG_DSN", "unused")
        # Direct RunnerApp() defaults to full replay: only set the env var when a
        # test opts into cold-start skipping, mirroring the review scripts.
        if cold_start_max_age:
            monkeypatch.setenv(
                "RUNNER_COLD_START_MAX_AGE_SEC", str(cold_start_max_age)
            )
        else:
            monkeypatch.delenv("RUNNER_COLD_START_MAX_AGE_SEC", raising=False)
        self.app = RunnerApp()
        self.recorder = recorder
        monkeypatch.setattr(self.app, "_sync_conn", lambda: nullcontext(object()))
        self.progress: list[tuple[str, str, datetime]] = []

        def record_progress(conn, instrument_id, interval, open_time):
            self.progress.append((instrument_id, interval, open_time))

        monkeypatch.setattr(db, "record_runner_progress", record_progress)
        keys = keys or [(INSTRUMENT, INTERVAL)]
        monkeypatch.setattr(self.app.registry, "active_keys", lambda: list(keys))

        times = {
            instrument: _times(bars) for instrument, bars in bars_by_instrument.items()
        }
        self.queries: list[tuple[str, datetime | None, list[datetime]]] = []
        self.sync_calls: list[tuple[str, datetime]] = []
        self.sync_results: list[tuple[str, datetime, Any]] = []

        def open_times(conn, instrument_id, interval, after, limit):
            # Positional signature matches db.fetch_open_times_after; ORDER BY
            # open_time ASC LIMIT is mirrored here.
            found = [
                t for t in times.get(instrument_id, []) if after is None or t > after
            ]
            page = found[:limit]
            self.queries.append((instrument_id, after, list(page)))
            return page

        monkeypatch.setattr(db, "fetch_open_times_after", open_times)

        def fetch_bars(conn, instrument_id, interval, limit, *, up_to=None):
            bars = bars_by_instrument.get(instrument_id) or []
            return _cutoff_fetch_bars(bars)(
                conn, instrument_id, interval, limit, up_to=up_to
            )

        strategies = strategies or [
            dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE)
        ]
        indicators = _sma_indicators() if indicators is None else indicators
        first_bars = bars_by_instrument[next(iter(bars_by_instrument))]
        _patch_db(
            monkeypatch,
            recorder,
            strategies,
            indicators,
            first_bars,
            fetch_bars=fetch_bars,
        )
        _install_insert(monkeypatch, recorder, fail=insert_fail)

        real_sync = self.app._handle_candle_sync

        def sync(instrument_id, interval, open_time):
            ot = _parse_open_time(open_time)
            self.sync_calls.append((instrument_id, ot))
            try:
                result = real_sync(instrument_id, interval, open_time)
            except Exception as exc:  # noqa: BLE001 — recorded, then re-raised
                self.sync_results.append((instrument_id, ot, exc))
                raise
            self.sync_results.append((instrument_id, ot, result))
            return result

        monkeypatch.setattr(self.app, "_handle_candle_sync", sync)
        self.sync = real_sync
        self.recording_sync = sync

    async def notify(self, index: int, instrument: str = INSTRUMENT) -> None:
        payload = dict(
            instrumentId=instrument,
            interval=INTERVAL,
            openTime=event(index).isoformat(),
        )
        await self.app._on_notify("candle_updated", json.dumps(payload))

    def cursor(self, instrument: str = INSTRUMENT) -> datetime | None:
        return self.app._cursors.get((instrument, INTERVAL))

    def attempts(self, instrument: str = INSTRUMENT) -> dict[datetime, int]:
        return dict(self.app._attempts.get((instrument, INTERVAL), {}))

    def calls_for(self, index: int, instrument: str = INSTRUMENT) -> int:
        return sum(
            1
            for symbol, ot in self.sync_calls
            if symbol == instrument and ot == event(index)
        )


def _decisions(rows: list[dict[str, Any]]) -> list[tuple[Any, str, int]]:
    return [
        (row["bar_time"], row["side"], row["strategy_id"])
        for row in sorted(rows, key=lambda r: (r["bar_time"], r["strategy_id"]))
    ]


def _snapshot(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            row["strategy_id"],
            row["instrument_id"],
            row["interval"],
            row["bar_time"],
            row["side"],
            row["payload"].get("previous"),
            row["payload"].get("current"),
        )
        for row in sorted(rows, key=lambda r: (r["bar_time"], r["strategy_id"]))
    ]


def test_sweep_first_recovers_failed_bar_before_next_notification(monkeypatch):
    """Review case 1: bar 4 write fails, sweep runs, then bar 5 notifies."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        insert_fail=_fail_once(),
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        assert harness.cursor() == event(3)

        await harness.notify(4)  # insert fails once
        assert recorder.signals == []
        assert harness.cursor() == event(3)
        assert harness.calls_for(4) == 1

        await harness.app._sweep_once()  # retries bar 4, then walks bar 5
        assert harness.calls_for(4) == 2
        assert harness.cursor() == event(5)

        await harness.notify(5)
        await harness.app._sweep_once()
        await harness.app._sweep_once()

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_notify_first_backfills_gap_before_processing_notification(monkeypatch):
    """Review case 2: bar 4 fails, bar 5 notifies first, then sweeps."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        insert_fail=_fail_once(),
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        await harness.notify(4)  # insert fails once
        assert recorder.signals == []
        assert harness.cursor() == event(3)

        before = len(harness.queries)
        await harness.notify(5)
        instrument_id, after, page = harness.queries[before]
        # The notification must look back from bar 3, not from bar 5.
        assert instrument_id == INSTRUMENT
        assert after == event(3)
        assert page == [event(4), event(5)]
        assert harness.cursor() == event(5)
        assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]

        await harness.app._sweep_once()
        await harness.app._sweep_once()
        # The recovery query used bar 3 as its lower bound; later sweeps start
        # from the completed cursor (bar 5), never from a bound past the gap
        # while the gap was still open.
        assert all(
            after in (event(1), event(2), event(3), event(5))
            for _, after, _ in harness.queries
        )

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_skipped_notification_backfills_listed_gap(monkeypatch):
    """Review case 3: 1,2,3,5 notify; bar 4 only persisted, recovered on notify 5."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 9])},
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        before = len(harness.queries)
        await harness.notify(5)
        instrument_id, after, page = harness.queries[before]
        assert instrument_id == INSTRUMENT
        assert after == event(3)
        assert page == [event(4), event(5)]
        assert harness.cursor() == event(5)
        assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]

        await harness.app._sweep_once()
        await harness.app._sweep_once()

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_immediate_retry_and_full_replay_stay_unique(monkeypatch):
    """Same event notified again retries once; replaying 1..5 twice adds nothing."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        insert_fail=_fail_once(),
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        await harness.notify(4)  # fails once
        assert recorder.signals == []
        await harness.notify(4)  # same event again: retried and persisted
        assert harness.cursor() == event(4)
        assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]

        for _ in range(2):
            for day in (1, 2, 3, 4, 5):
                await harness.notify(day)
        await harness.app._sweep_once()

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_two_strategies_batch_failure_recovers_once_per_strategy(monkeypatch):
    """One failed batch write must re-emit exactly one row per strategy."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        strategies=[
            dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE),
            dict(strategy_id=2, user_id=7, source_text=PREV_SMA_SOURCE),
        ],
        insert_fail=_fail_once(),
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        await harness.notify(4)  # batch of two rows fails once
        assert recorder.signals == []

        await harness.notify(5)  # backfill retries bar 4 before bar 5
        assert harness.cursor() == event(5)
        await harness.app._sweep_once()

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [
        (event(4), "SELL", 1),
        (event(4), "SELL", 2),
    ]


def test_first_rebuild_failure_is_recovered_by_sweep(monkeypatch):
    """Cold start: the very first event's write fails, then the sweep recovers it."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        strategies=[dict(strategy_id=1, user_id=7, source_text=COUNT_SOURCE)],
        indicators={},
        insert_fail=_fail_once(),
    )

    async def drive() -> None:
        await harness.notify(1)  # first event rebuilds, then the insert fails
        assert recorder.signals == []
        assert harness.cursor() is None

        await harness.app._sweep_once()
        assert harness.cursor() == event(5)

    asyncio.run(drive())
    assert [row["payload"]["n"] for row in recorder.signals] == [1, 2, 3, 4, 5]
    assert [row["bar_time"] for row in recorder.signals] == [
        event(i) for i in range(1, 6)
    ]


def test_incremental_failure_is_recovered_by_sweep(monkeypatch):
    """1,2,3 incremental, bar 4 fails, the sweep retries bar 4 itself."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        insert_fail=_fail_once(),
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        await harness.notify(4)  # fails once
        assert recorder.signals == []
        await harness.app._sweep_once()
        await harness.app._sweep_once()

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_sixth_bar_after_recovery_matches_ordered_processing(monkeypatch):
    """Bar 6 decision after recovery equals a clean ordered 1..6 RunnerApp run."""
    closes = [13, 13, 13, 9, 15, 9]
    bars = bars_for(closes)

    recovered = _Recorder()
    harness = Harness(
        monkeypatch, recovered, {INSTRUMENT: bars}, insert_fail=_fail_once()
    )

    async def drive_recovered() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        await harness.notify(4)  # fails once
        assert recovered.signals == []
        await harness.notify(5)  # backfill retries bar 4
        await harness.notify(6)
        await harness.app._sweep_once()

    asyncio.run(drive_recovered())

    clear_module_cache()
    ordered = _Recorder()
    ordered_harness = Harness(monkeypatch, ordered, {INSTRUMENT: bars})

    async def drive_ordered() -> None:
        for day in (1, 2, 3, 4, 5, 6):
            await ordered_harness.notify(day)

    asyncio.run(drive_ordered())

    assert _snapshot(recovered.signals) == _snapshot(ordered.signals)
    assert [row["bar_time"] for row in recovered.signals] == [event(4), event(6)]


def test_timely_notifications_execute_each_bar_once(monkeypatch):
    """Ordered notifications: exactly one engine run per bar, cursor after each."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 15, 9])}
    )

    async def drive() -> None:
        for day in range(1, 7):
            await harness.notify(day)
            assert harness.cursor() == event(day)
            assert harness.calls_for(day) == 1

    asyncio.run(drive())

    assert len(harness.sync_calls) == 6
    assert harness.queries == [
        (
            INSTRUMENT,
            event(day),
            [event(other) for other in range(day + 1, 7)],
        )
        for day in range(1, 6)
    ]
    assert _decisions(recorder.signals) == [
        (event(4), "SELL", 1),
        (event(6), "SELL", 1),
    ]


def test_retry_ceiling_gives_up_after_max_attempts(monkeypatch):
    """SWEEP_MAX_ATTEMPTS=3: a permanently failing bar runs 3 times, then is skipped."""
    monkeypatch.setenv("SWEEP_MAX_ATTEMPTS", "3")
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 15, 9])},
        insert_fail=lambda rows: any(row["bar_time"] == event(4) for row in rows),
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        await harness.notify(4)  # attempt 1
        assert harness.calls_for(4) == 1
        await harness.app._sweep_once()  # attempt 2 (raises, isolated per key)
        assert harness.calls_for(4) == 2
        await harness.app._sweep_once()  # attempt 3: give up, then bars 5 and 6
        assert harness.calls_for(4) == 3
        assert harness.cursor() == event(6)

        await harness.app._sweep_once()  # the given-up bar is not retried
        assert harness.calls_for(4) == 3
        assert event(4) not in harness.attempts()

    asyncio.run(drive())
    # Bar 4's signal is lost by design; later bars still decide from history.
    assert _decisions(recorder.signals) == [(event(6), "SELL", 1)]


def test_late_notification_does_not_rewind_or_block(monkeypatch):
    """A late bar 3 notification (even failing) must not move or wedge the cursor.

    The failed late event is booked as owed so the sweep can retry it, but it
    never blocks the cursor: bar 6 still advances it, and the sweep's owed pass
    re-runs bar 3 once, persisting nothing for it and clearing the record.
    """
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 15, 9])}
    )

    async def drive() -> None:
        for day in range(1, 6):
            await harness.notify(day)
        assert harness.cursor() == event(5)
        assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 3)
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(3))
        assert harness.cursor() == event(5)
        assert harness.attempts() == {event(3): 1}

        await harness.notify(6)
        assert harness.cursor() == event(6)
        assert harness.attempts() == {event(3): 1}
        assert harness.calls_for(3) == 2

        monkeypatch.setattr(harness.app, "_handle_candle_sync", harness.recording_sync)
        await harness.app._sweep_once()
        assert harness.calls_for(3) == 3
        assert harness.attempts() == {}
        assert harness.cursor() == event(6)

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [
        (event(4), "SELL", 1),
        (event(6), "SELL", 1),
    ]


def test_capped_backfill_page_fences_event_cursor(monkeypatch):
    """SWEEP_BACKFILL_LIMIT=3: the event is fenced until the remaining gap is swept."""
    monkeypatch.setenv("SWEEP_BACKFILL_LIMIT", "3")
    closes = [13, 13, 13, 9, 14, 13, 13, 9, 14]
    recovered = _Recorder()
    harness = Harness(monkeypatch, recovered, {INSTRUMENT: bars_for(closes)})

    async def drive_recovered() -> None:
        await harness.notify(1)
        await harness.notify(9)  # only 3 of the 7 missing bars fit on the page
        assert harness.cursor() == event(4)
        assert harness.attempts() == {event(9): 0}
        for day in (5, 6, 7, 8):
            assert harness.calls_for(day) == 0
        assert harness.queries[0] == (
            INSTRUMENT,
            event(1),
            [event(2), event(3), event(4)],
        )

        await harness.app._sweep_once()  # 5,6,7
        assert harness.cursor() == event(7)
        await harness.app._sweep_once()  # 8, then bar 9 completes
        assert harness.cursor() == event(9)

    asyncio.run(drive_recovered())

    clear_module_cache()
    ordered = _Recorder()
    ordered_harness = Harness(monkeypatch, ordered, {INSTRUMENT: bars_for(closes)})

    async def drive_ordered() -> None:
        for day in range(1, 10):
            await ordered_harness.notify(day)

    asyncio.run(drive_ordered())

    assert _snapshot(recovered.signals) == _snapshot(ordered.signals)
    assert [row["bar_time"] for row in recovered.signals] == [event(4), event(8)]


def test_sweep_failure_on_one_key_does_not_starve_another(monkeypatch):
    """A key whose bar keeps failing must not stop the other key's catch-up."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {
            INSTRUMENT: bars_for([13, 13, 13, 9, 14]),
            OTHER_INSTRUMENT: bars_for([13, 13, 13, 9, 14]),
        },
        keys=[(INSTRUMENT, INTERVAL), (OTHER_INSTRUMENT, INTERVAL)],
        insert_fail=lambda rows: any(
            row["instrument_id"] == INSTRUMENT and row["bar_time"] == event(4)
            for row in rows
        ),
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day, INSTRUMENT)
        await harness.notify(1, OTHER_INSTRUMENT)

        await harness.app._sweep_once()
        assert harness.cursor(INSTRUMENT) == event(3)
        assert harness.attempts(INSTRUMENT) == {event(4): 1}
        assert harness.cursor(OTHER_INSTRUMENT) == event(5)

        await harness.app._sweep_once()
        assert harness.attempts(INSTRUMENT) == {event(4): 2}
        assert harness.cursor(OTHER_INSTRUMENT) == event(5)

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [
        (event(4), "SELL", 1),
    ]
    assert recorder.signals[0]["instrument_id"] == OTHER_INSTRUMENT


def test_given_up_bar_is_listed_but_not_executed(monkeypatch):
    """A given-up bar is crossed when listed, without another engine run."""
    monkeypatch.setenv("SWEEP_MAX_ATTEMPTS", "1")
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 15, 9])},
        insert_fail=lambda rows: any(row["bar_time"] == event(4) for row in rows),
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        await harness.notify(4)  # attempt 1 == ceiling: given up, no raise
        assert harness.calls_for(4) == 1
        assert harness.attempts() == {event(4): 1}
        assert harness.cursor() == event(3)

        await harness.app._sweep_once()  # bar 4 is crossed without executing
        assert harness.calls_for(4) == 1
        assert harness.cursor() == event(6)
        assert event(4) not in harness.attempts()

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(6), "SELL", 1)]


def test_failure_bookkeeping_survives_concurrent_cursor_advance(monkeypatch):
    """A failure racing a concurrent cursor advance must still be recorded.

    Interleaving: W (bar 4, succeeds) and B (bar 5, insert fails) both wait on
    the DB lock. W finishes first and empties/drops the attempts dict for the
    key; B then fails. If B writes into the dict reference captured before its
    await, the failure is lost, the cursor crosses bar 5, and the sweep never
    retries it.
    """
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 13, 8])},
        insert_fail=_fail_once(),
    )
    key = (INSTRUMENT, INTERVAL)

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        assert harness.cursor() == event(3)
        assert harness.attempts() == {}

        release = asyncio.Event()
        locked = asyncio.Event()

        async def holder() -> None:
            async with harness.app._db_lock:
                locked.set()
                await release.wait()

        hold = asyncio.create_task(holder())
        await locked.wait()

        w = asyncio.create_task(
            harness.app._process(
                INSTRUMENT, INTERVAL, event(4), listed=True, retry_raise=False
            )
        )
        await asyncio.sleep(0)
        b = asyncio.create_task(
            harness.app._process(
                INSTRUMENT, INTERVAL, event(5), listed=True, retry_raise=False
            )
        )
        await asyncio.sleep(0)

        release.set()
        await hold
        await asyncio.gather(w, b)

        # W completed bar 4 and dropped the (then empty) dict; B's failure must
        # still be visible on the current self._attempts dict.
        assert harness.app._attempts.get(key, {}).get(event(5)) == 1
        assert harness.cursor() == event(4)

        await harness.app._sweep_once()  # retries bar 5 and persists its SELL
        assert harness.calls_for(5) == 2
        await harness.app._sweep_once()
        assert harness.calls_for(5) == 2
        assert len(recorder.signals) == 1

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(5), "SELL", 1)]


def test_vanishing_listed_bar_is_given_up_after_max_attempts(monkeypatch, caplog):
    """A listed bar that is never found is counted, logged, then crossed."""
    monkeypatch.setenv("SWEEP_MAX_ATTEMPTS", "2")
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 13, 8, 13])},
    )

    def vanishing(instrument_id, interval, open_time):
        ot = _parse_open_time(open_time)
        if ot == event(4):
            harness.sync_calls.append((instrument_id, ot))
            harness.sync_results.append((instrument_id, ot, None))
            return None
        return harness.sync(instrument_id, interval, open_time)

    monkeypatch.setattr(harness.app, "_handle_candle_sync", vanishing)

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        assert harness.cursor() == event(3)

        with caplog.at_level("WARNING", logger="strategy_runner"):
            await harness.app._sweep_once()  # bar 4: attempt 1, still fenced
            assert harness.attempts() == {event(4): 1}
            assert harness.cursor() == event(3)

            await harness.app._sweep_once()  # bar 4: attempt 2 hits the ceiling
            assert harness.cursor() == event(6)

            await harness.app._sweep_once()  # given up: no further execution
            assert harness.calls_for(4) == 2

        assert "giving up on" in caplog.text
        assert "not found in window" in caplog.text

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(5), "SELL", 1)]


def test_first_write_failure_then_later_notification_is_retried(monkeypatch):
    """Cold start: bar 4 fails with no cursor, then bar 5 notifies and moves it.

    The failed first event is booked while the cursor is still empty; bar 5's
    notification may still advance the cursor (a behind entry never blocks),
    and the sweep's owed pass retries bar 4 exactly once.
    """
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        insert_fail=_fail_once(),
    )

    async def drive() -> None:
        await harness.notify(4)  # first event: rebuilds, insert fails once
        assert recorder.signals == []
        assert harness.cursor() is None
        assert harness.attempts() == {event(4): 1}
        assert harness.calls_for(4) == 1

        await harness.notify(5)
        assert harness.cursor() == event(5)
        assert harness.attempts() == {event(4): 1}

        await harness.app._sweep_once()
        await harness.app._sweep_once()
        assert harness.attempts() == {}
        assert harness.calls_for(4) == 2

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_late_event_write_failure_is_retried(monkeypatch):
    """Bar 5 first, then a late failing bar 4: booked and retried by the sweep."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 14])}
    )

    async def drive() -> None:
        await harness.notify(5)  # cold start rebuilds 1..5; bar 5 emits nothing
        assert harness.cursor() == event(5)
        assert recorder.signals == []

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 4)
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(4))
        assert harness.cursor() == event(5)
        assert harness.attempts() == {event(4): 1}

        await harness.notify(5)
        assert harness.cursor() == event(5)
        assert harness.attempts() == {event(4): 1}

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", harness.recording_sync
        )
        await harness.app._sweep_once()
        await harness.app._sweep_once()
        assert harness.attempts() == {}
        assert harness.calls_for(4) == 2

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_incremental_then_notify_first_recovers_failed_bar(monkeypatch):
    """Review row 1: notify 1,2,3, bar 4 fails, bar 5 arrives, then sweeps."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        insert_fail=_fail_once(),
    )

    async def drive() -> None:
        for day in (1, 2, 3):
            await harness.notify(day)
        await harness.notify(4)
        assert harness.cursor() == event(3)
        assert harness.attempts() == {event(4): 1}

        await harness.notify(5)
        assert harness.cursor() == event(5)
        await harness.app._sweep_once()
        await harness.app._sweep_once()

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_cold_start_failure_sweeps_before_next_notification(monkeypatch):
    """Review row 2: cold-start bar 4 fails, sweep first, then bar 5 notifies."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        insert_fail=_fail_once(),
    )

    async def drive() -> None:
        await harness.notify(4)
        assert harness.cursor() is None
        assert harness.attempts() == {event(4): 1}

        await harness.app._sweep_once()
        assert harness.cursor() == event(5)
        assert harness.attempts() == {}

        await harness.notify(5)
        await harness.app._sweep_once()
        await harness.app._sweep_once()

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_two_strategies_write_failure_recovers_each_once(monkeypatch):
    """Two strategies: cold-start-first and late-failure paths each emit one row each.

    Each scenario activates both strategies; every strategy must end with
    exactly one bar-4 SELL and no duplicates.
    """
    bars = bars_for([13, 13, 13, 9, 14])
    strategies = [
        dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE),
        dict(strategy_id=2, user_id=7, source_text=PREV_SMA_SOURCE),
    ]

    def cold_start_first() -> list[dict[str, Any]]:
        clear_module_cache()
        recorder = _Recorder()
        harness = Harness(
            monkeypatch,
            recorder,
            {INSTRUMENT: bars},
            strategies=strategies,
            insert_fail=_fail_once(),
        )

        async def drive() -> None:
            await harness.notify(4)  # batch of two rows fails once
            assert harness.cursor() is None
            assert harness.attempts() == {event(4): 1}
            await harness.notify(5)
            assert harness.cursor() == event(5)
            await harness.app._sweep_once()
            await harness.app._sweep_once()

        asyncio.run(drive())
        return _decisions(recorder.signals)

    def late_failure() -> list[dict[str, Any]]:
        clear_module_cache()
        recorder = _Recorder()
        harness = Harness(
            monkeypatch,
            recorder,
            {INSTRUMENT: bars},
            strategies=strategies,
            insert_fail=_fail_once(),
        )

        async def drive() -> None:
            await harness.notify(5)  # cold start event 5 only; no signal, no write
            assert harness.cursor() == event(5)
            assert recorder.signals == []
            await harness.notify(4)  # late event 4: two-row batch fails once
            assert harness.attempts() == {event(4): 1}
            assert harness.cursor() == event(5)
            await harness.app._sweep_once()
            await harness.app._sweep_once()

        asyncio.run(drive())
        return _decisions(recorder.signals)

    assert cold_start_first() == [
        (event(4), "SELL", 1),
        (event(4), "SELL", 2),
    ]
    assert late_failure() == [
        (event(4), "SELL", 1),
        (event(4), "SELL", 2),
    ]


def test_repeated_failure_and_redelivery_stay_unique(monkeypatch):
    """A late bar 4 fails twice, succeeds on the third retry, then replay is a no-op."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 15, 9])}
    )

    async def drive() -> None:
        for day in (1, 2, 3, 5):
            await harness.notify(day)
        assert harness.cursor() == event(5)
        assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]

        # A late notification for bar 4 fails twice in a row.
        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 4, times=2)
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(4))
        assert harness.attempts() == {event(4): 1}
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(4))
        assert harness.attempts() == {event(4): 2}

        # Third attempt succeeds through the sweep.
        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", harness.recording_sync
        )
        await harness.app._sweep_once()
        assert harness.attempts() == {}

        await harness.notify(6)
        baseline = _decisions(recorder.signals)
        assert baseline == [
            (event(4), "SELL", 1),
            (event(6), "SELL", 1),
        ]

        # Redelivering everything twice plus sweeps adds no rows.
        for _ in range(2):
            for day in range(1, 7):
                await harness.notify(day)
            await harness.app._sweep_once()
        assert _decisions(recorder.signals) == baseline

        # A late redelivery that fails again is booked and retried, still unique.
        monkeypatch.setattr(
            harness.app,
            "_handle_candle_sync",
            _raise_for(harness, 4, times=1),
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(4))
        assert harness.attempts() == {event(4): 1}
        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", harness.recording_sync
        )
        await harness.app._sweep_once()
        await harness.app._sweep_once()
        assert harness.attempts() == {}

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [
        (event(4), "SELL", 1),
        (event(6), "SELL", 1),
    ]


def test_sixth_bar_after_behind_retry_matches_ordered(monkeypatch):
    """Bars 6 after a cold-start-first or late behind-retry equals ordered 1..6."""
    closes = [13, 13, 13, 9, 15, 9]
    bars = bars_for(closes)

    def run_ordered() -> list[dict[str, Any]]:
        clear_module_cache()
        recorder = _Recorder()
        harness = Harness(monkeypatch, recorder, {INSTRUMENT: bars})

        async def drive() -> None:
            for day in range(1, 7):
                await harness.notify(day)

        asyncio.run(drive())
        return _snapshot(recorder.signals)

    expected = run_ordered()

    def cold_start_first() -> list[dict[str, Any]]:
        clear_module_cache()
        recorder = _Recorder()
        harness = Harness(
            monkeypatch, recorder, {INSTRUMENT: bars}, insert_fail=_fail_once()
        )

        async def drive() -> None:
            await harness.notify(4)  # cold-start failure
            await harness.notify(5)
            await harness.app._sweep_once()
            await harness.notify(6)
            await harness.app._sweep_once()

        asyncio.run(drive())
        return _snapshot(recorder.signals)

    def late_behind() -> list[dict[str, Any]]:
        clear_module_cache()
        recorder = _Recorder()
        harness = Harness(monkeypatch, recorder, {INSTRUMENT: bars})

        async def drive() -> None:
            await harness.notify(5)  # cold start rebuilds 1..5
            monkeypatch.setattr(
                harness.app, "_handle_candle_sync", _raise_for(harness, 4)
            )
            with pytest.raises(RuntimeError):
                await harness.app.handle_candle_async(
                    INSTRUMENT, INTERVAL, event(4)
                )
            monkeypatch.setattr(
                harness.app, "_handle_candle_sync", harness.recording_sync
            )
            await harness.app._sweep_once()
            await harness.notify(6)
            await harness.app._sweep_once()

        asyncio.run(drive())
        return _snapshot(recorder.signals)

    assert cold_start_first() == expected
    assert late_behind() == expected
    assert [row[3] for row in expected] == [event(4), event(6)]


def test_late_retry_writes_only_event_signal_not_warmup(monkeypatch):
    """Retrying a late event re-emits only its own signal; warmup bars stay silent."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        strategies=[dict(strategy_id=1, user_id=7, source_text=COUNT_SOURCE)],
        indicators={},
    )

    async def drive() -> None:
        await harness.notify(5)  # rebuild: warmup 1..4 discarded, bar 5 persists
        assert [row["bar_time"] for row in recorder.signals] == [event(5)]
        assert [row["payload"]["n"] for row in recorder.signals] == [5]

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 3)
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(3))
        assert harness.attempts() == {event(3): 1}

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", harness.recording_sync
        )
        await harness.app._sweep_once()
        assert harness.attempts() == {}

    asyncio.run(drive())
    wrote = sorted(
        (row["bar_time"], row["payload"]["n"]) for row in recorder.signals
    )
    # Only the event bar's own signal: warmup bars 1, 2 and 4 wrote nothing.
    assert wrote == [(event(3), 3), (event(5), 5)]
    assert {row["bar_time"] for row in recorder.signals} == {event(3), event(5)}


def test_pending_pass_runs_without_walk_results_and_despite_walk_failure(monkeypatch):
    """The owed pass retries behind entries even if the forward walk is empty/fails."""
    # (a) Cursor at the last persisted bar: the walk returns nothing, yet the
    # behind entry is still retried.
    clear_module_cache()
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 15])}
    )

    async def drive_empty_walk() -> None:
        for day in (1, 2, 3, 5):
            await harness.notify(day)
        assert harness.cursor() == event(5)

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 4)
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(4))
        assert harness.attempts() == {event(4): 1}
        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", harness.recording_sync
        )
        before = len(harness.queries)

        await harness.app._sweep_once()
        assert harness.attempts() == {}
        assert harness.calls_for(4) == 3
        assert harness.queries[before] == (INSTRUMENT, event(5), [])

    asyncio.run(drive_empty_walk())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]

    # (b) A forward bar that always fails makes the walk raise, but the owed
    # pass for the behind entry still runs first and clears it.
    clear_module_cache()
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 15, 9])}
    )

    async def drive_failing_walk() -> None:
        for day in (1, 2, 3, 5):
            await harness.notify(day)
        assert harness.cursor() == event(5)

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 3)
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(3))
        assert harness.attempts() == {event(3): 1}
        calls_before = harness.calls_for(3)

        # Bar 6 fails the walk; the owed retry of bar 3 must still happen.
        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 6)
        )
        await harness.app._sweep_once()
        assert harness.attempts() == {event(6): 1}
        assert harness.calls_for(3) == calls_before + 1
        assert harness.calls_for(6) == 1
        assert harness.cursor() == event(5)

    asyncio.run(drive_failing_walk())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]

    # (c) The owed pass failing must not skip the forward walk: bar 3 keeps
    # failing, yet bar 6 is still walked and persisted.
    clear_module_cache()
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 15, 9])}
    )

    async def drive_failing_owed_pass() -> None:
        for day in (1, 2, 3, 5):
            await harness.notify(day)
        assert harness.cursor() == event(5)

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 3)
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(3))
        assert harness.attempts() == {event(3): 1}

        await harness.app._sweep_once()
        assert harness.attempts() == {event(3): 2}
        assert harness.cursor() == event(6)
        assert harness.calls_for(6) == 1

    asyncio.run(drive_failing_owed_pass())
    assert _decisions(recorder.signals) == [
        (event(4), "SELL", 1),
        (event(6), "SELL", 1),
    ]


def test_owed_retry_failure_on_one_key_does_not_starve_another(monkeypatch):
    """A key whose behind retry keeps failing must not block another key's retry."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {
            INSTRUMENT: bars_for([13, 13, 13, 9, 14]),
            OTHER_INSTRUMENT: bars_for([13, 13, 13, 9, 14]),
        },
        keys=[(INSTRUMENT, INTERVAL), (OTHER_INSTRUMENT, INTERVAL)],
    )

    async def drive() -> None:
        # OTHER_INSTRUMENT: cold-start bar 4 fails, bar 5 moves the cursor.
        monkeypatch.setattr(
            harness.app,
            "_handle_candle_sync",
            _raise_for(harness, 4, instrument=OTHER_INSTRUMENT),
        )
        await harness.notify(4, OTHER_INSTRUMENT)
        assert harness.attempts(OTHER_INSTRUMENT) == {event(4): 1}
        await harness.notify(5, OTHER_INSTRUMENT)
        assert harness.cursor(OTHER_INSTRUMENT) == event(5)

        # INSTRUMENT: same shape, but its behind retry keeps failing.
        monkeypatch.setattr(
            harness.app,
            "_handle_candle_sync",
            _raise_for(harness, 4, instrument=INSTRUMENT),
        )
        await harness.notify(4, INSTRUMENT)
        assert harness.attempts(INSTRUMENT) == {event(4): 1}
        await harness.notify(5, INSTRUMENT)
        assert harness.cursor(INSTRUMENT) == event(5)

        # INSTRUMENT is swept first and its owed retry fails again; the sweep
        # must still run OTHER_INSTRUMENT's owed pass in the same round.
        await harness.app._sweep_once()
        assert harness.attempts(INSTRUMENT) == {event(4): 2}
        assert harness.attempts(OTHER_INSTRUMENT) == {}
        assert harness.cursor(INSTRUMENT) == event(5)
        assert harness.cursor(OTHER_INSTRUMENT) == event(5)

    asyncio.run(drive())
    assert [
        (row["instrument_id"], row["bar_time"], row["side"])
        for row in recorder.signals
    ] == [(OTHER_INSTRUMENT, event(4), "SELL")]


def test_behind_entry_gives_up_at_ceiling_and_is_pruned(monkeypatch, caplog):
    """SWEEP_MAX_ATTEMPTS=3: a permanently failing behind entry is pruned at the ceiling."""
    monkeypatch.setenv("SWEEP_MAX_ATTEMPTS", "3")
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 15, 9])}
    )

    async def drive() -> None:
        for day in (1, 2, 3, 5):
            await harness.notify(day)
        assert harness.cursor() == event(5)

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 4)
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(4))
        assert harness.attempts() == {event(4): 1}

        with caplog.at_level("ERROR", logger="strategy_runner"):
            await harness.app._sweep_once()  # attempt 2 fails, still owed
            assert harness.attempts() == {event(4): 2}
            assert harness.calls_for(4) == 3
            await harness.app._sweep_once()  # attempt 3 hits the ceiling
            assert harness.attempts() == {}
            assert harness.calls_for(4) == 4

            await harness.app._sweep_once()  # pruned: never executed again
            assert harness.calls_for(4) == 4

        assert "giving up on" in caplog.text
        # Bar 6 was walked successfully while bar 4 was still owed; the cursor
        # is unaffected by the behind entry being pruned.
        assert harness.cursor() == event(6)

        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", harness.recording_sync
        )
        await harness.notify(6)
        assert harness.cursor() == event(6)

    asyncio.run(drive())
    # Bar 4's row came from the backfill walk before the late duplicate; the
    # duplicate's failed retries never add a second row.
    assert _decisions(recorder.signals) == [
        (event(4), "SELL", 1),
        (event(6), "SELL", 1),
    ]


def test_cold_start_owed_entry_becomes_fence_when_cursor_lands_before_it(monkeypatch):
    """Cold-start bar 5 failure, then bar 3 notifies: the entry fences bar 5."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 14])}
    )

    async def drive() -> None:
        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", _raise_for(harness, 5)
        )
        with pytest.raises(RuntimeError):
            await harness.app.handle_candle_async(INSTRUMENT, INTERVAL, event(5))
        assert harness.cursor() is None
        assert harness.attempts() == {event(5): 1}

        # Bar 3 is processed normally; the bar-5 failure stays injected.
        await harness.notify(3)
        assert harness.cursor() == event(3)
        assert harness.attempts() == {event(5): 1}

        # The sweep retries bar 5 (fails) and walks bar 4; the owed entry now
        # sits after the cursor and fences it short of bar 5.
        await harness.app._sweep_once()
        assert harness.cursor() == event(4)
        assert event(5) in harness.attempts()

        # Once the failure is removed, the retry clears the entry and the
        # cursor reaches bar 5.
        monkeypatch.setattr(
            harness.app, "_handle_candle_sync", harness.recording_sync
        )
        await harness.app._sweep_once()
        assert harness.cursor() == event(5)
        assert harness.attempts() == {}

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]


def test_record_runner_progress_uses_epoch_seconds_and_cursor_name():
    """db.record_runner_progress: cursor name + open_time epoch seconds, monotonic SQL."""
    calls: list[tuple[str, tuple[Any, ...]]] = []

    class _Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql: str, params: tuple[Any, ...]) -> None:
            calls.append((sql, params))

    class _Conn:
        committed = False

        def cursor(self):
            return _Cursor()

        def commit(self) -> None:
            self.committed = True

    conn = _Conn()
    ot = event(1)
    db.record_runner_progress(conn, INSTRUMENT, INTERVAL, ot)

    assert conn.committed
    assert len(calls) == 1
    sql, params = calls[0]
    assert "INSERT INTO execution_task_cursors" in sql
    assert "GREATEST" in sql
    assert "updated_at = CASE" in sql
    assert params == (
        f"strategy_runner:{INSTRUMENT}:{INTERVAL}",
        int(ot.timestamp()),
    )


def test_cold_start_skips_stale_bar_and_records_progress(monkeypatch, caplog):
    """Cold start: a bar that closed before now - max_age is skipped, progress only."""
    now = event(3) + timedelta(seconds=300)  # 09:15 UTC
    monkeypatch.setattr(app_module, "_now", lambda: now)
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        cold_start_max_age=300,
    )

    async def drive() -> None:
        with caplog.at_level("INFO", logger="strategy_runner"):
            await harness.notify(1)
        assert harness.cursor() is None
        assert harness.sync_calls == []
        assert recorder.signals == []
        assert harness.progress == [(INSTRUMENT, INTERVAL, event(1))]
        assert "cold start skip" in caplog.text

    asyncio.run(drive())


def test_cold_start_evaluates_fresh_bar_and_records_progress(monkeypatch):
    """Cold start: a fresh bar is evaluated normally and progress is recorded."""
    now = event(3) + timedelta(seconds=420)  # 09:17 UTC
    monkeypatch.setattr(app_module, "_now", lambda: now)
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        cold_start_max_age=300,
    )

    async def drive() -> None:
        await harness.notify(3)
        # event(2) is after the cold-start walk bound but stale: progress only.
        # event(3) is fresh: evaluated normally and progress recorded.
        assert harness.sync_calls == [(INSTRUMENT, event(3))]
        assert harness.cursor() == event(3)
        assert harness.progress == [
            (INSTRUMENT, INTERVAL, event(2)),
            (INSTRUMENT, INTERVAL, event(3)),
        ]

    asyncio.run(drive())


def test_successful_evaluation_records_progress_epoch_seconds(monkeypatch):
    """Progress open_time matches the event bar's epoch seconds."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        strategies=[dict(strategy_id=1, user_id=7, source_text=COUNT_SOURCE)],
        indicators={},
    )

    async def drive() -> None:
        await harness.notify(1)
        assert harness.cursor() == event(1)
        assert [row["bar_time"] for row in recorder.signals] == [event(1)]
        assert len(harness.progress) == 1
        instrument_id, interval, open_time = harness.progress[0]
        assert (instrument_id, interval) == (INSTRUMENT, INTERVAL)
        assert int(open_time.timestamp()) == int(event(1).timestamp())

    asyncio.run(drive())


def test_progress_write_failure_does_not_affect_event_processing(monkeypatch, caplog):
    """A failing progress write is logged as warning; the event still completes."""
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        strategies=[dict(strategy_id=1, user_id=7, source_text=COUNT_SOURCE)],
        indicators={},
    )

    def failing_progress(conn, instrument_id, interval, open_time):
        raise ConnectionError("simulated progress write failure")

    monkeypatch.setattr(db, "record_runner_progress", failing_progress)

    async def drive() -> None:
        with caplog.at_level("WARNING", logger="strategy_runner"):
            await harness.notify(1)
        assert harness.cursor() == event(1)
        assert [row["bar_time"] for row in recorder.signals] == [event(1)]
        assert "record_runner_progress failed" in caplog.text

    asyncio.run(drive())


def test_cold_start_max_age_zero_replays_all_history(monkeypatch):
    """RUNNER_COLD_START_MAX_AGE_SEC=0: old bars are still evaluated (full replay)."""
    monkeypatch.setattr(
        app_module, "_now", lambda: event(6) + timedelta(days=1)
    )
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        strategies=[dict(strategy_id=1, user_id=7, source_text=COUNT_SOURCE)],
        indicators={},
        cold_start_max_age=0,
    )

    async def drive() -> None:
        await harness.notify(1)
        assert harness.sync_calls == [(INSTRUMENT, event(1))]
        assert harness.cursor() == event(1)
        assert [row["bar_time"] for row in recorder.signals] == [event(1)]

    asyncio.run(drive())


def test_existing_cursor_evaluates_old_bar_normally(monkeypatch):
    """Once the in-memory cursor exists, old bars are still evaluated as before."""
    now = event(6) + timedelta(seconds=420)  # 09:32 UTC
    monkeypatch.setattr(app_module, "_now", lambda: now)
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14, 13])},
        cold_start_max_age=300,
    )

    async def drive() -> None:
        await harness.notify(6)
        assert harness.sync_calls == [(INSTRUMENT, event(6))]
        assert harness.cursor() == event(6)
        # Bar 1 is far older than the freshness window, yet with a cursor
        # present it is evaluated normally (no cold-start skip).
        await harness.notify(1)
        assert harness.sync_calls == [
            (INSTRUMENT, event(6)),
            (INSTRUMENT, event(1)),
        ]
        assert harness.cursor() == event(6)
        assert harness.progress[-1] == (INSTRUMENT, INTERVAL, event(1))

    asyncio.run(drive())


def test_cold_start_notification_backfills_fresh_bars_before_event(monkeypatch):
    """Cold start + notification first: walk from the freshness lower bound.

    Bars after the bound but outside the freshness window only record progress;
    fresh bars before the notified event are evaluated in ascending order, and
    the event itself runs last.
    """
    now = event(6) + timedelta(seconds=150)  # 09:27:30 UTC
    monkeypatch.setattr(app_module, "_now", lambda: now)
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14, 13])},
        strategies=[dict(strategy_id=1, user_id=7, source_text=COUNT_SOURCE)],
        indicators={},
        cold_start_max_age=300,
    )

    async def drive() -> None:
        await harness.notify(6)
        # event(4) closed 09:20 < now - 300s (09:22:30) -> progress only;
        # events 5 and 6 are fresh -> evaluated in order, event last.
        assert harness.sync_calls == [
            (INSTRUMENT, event(5)),
            (INSTRUMENT, event(6)),
        ]
        assert harness.progress == [
            (INSTRUMENT, INTERVAL, event(4)),
            (INSTRUMENT, INTERVAL, event(5)),
            (INSTRUMENT, INTERVAL, event(6)),
        ]
        assert [row["bar_time"] for row in recorder.signals] == [
            event(5),
            event(6),
        ]
        instrument_id, after, page = harness.queries[0]
        assert instrument_id == INSTRUMENT
        assert after == event(4) - timedelta(seconds=150)
        assert page == [event(4), event(5), event(6)]
        assert harness.cursor() == event(6)

    asyncio.run(drive())


def test_sweep_cold_start_walk_starts_at_freshness_window(monkeypatch):
    """Cold-start sweep walk starts from now - (max_age + 2 * interval)."""
    now = event(3) + timedelta(seconds=300)  # 09:15 UTC
    monkeypatch.setattr(app_module, "_now", lambda: now)
    recorder = _Recorder()
    harness = Harness(
        monkeypatch,
        recorder,
        {INSTRUMENT: bars_for([13, 13, 13, 9, 14])},
        cold_start_max_age=300,
    )

    async def drive() -> None:
        await harness.app._sweep_once()
        assert harness.queries == [
            (
                INSTRUMENT,
                event(1),  # now - (300 + 2 * 300) = 09:00
                [event(2), event(3), event(4), event(5)],
            )
        ]
        assert harness.cursor() == event(5)
        assert event(1) not in {ot for _, ot in harness.sync_calls}

    asyncio.run(drive())


def test_run_entry_enables_cold_start_default_when_env_unset(monkeypatch):
    """Formal runner entry (run()): unset env → _apply_runtime_defaults gives 300.

    Direct RunnerApp() construction keeps full replay (0); only the formal
    runner process opts into cold-start skipping by default.
    """
    monkeypatch.setenv("PG_DSN", "unused")
    monkeypatch.delenv("RUNNER_COLD_START_MAX_AGE_SEC", raising=False)
    app = RunnerApp()
    assert app.cold_start_max_age == 0

    seen: list[int] = []

    async def fake_refresh_registry() -> None:
        seen.append(app.cold_start_max_age)
        app.request_stop()

    monkeypatch.setattr(app, "refresh_registry", fake_refresh_registry)
    asyncio.run(app.run())

    assert seen == [300]
    assert app.cold_start_max_age == 300


def test_runtime_defaults_respect_explicit_env(monkeypatch):
    """Explicit RUNNER_COLD_START_MAX_AGE_SEC (including 0) is respected."""
    monkeypatch.setenv("PG_DSN", "unused")
    for value, expected in (("0", 0), ("600", 600)):
        monkeypatch.setenv("RUNNER_COLD_START_MAX_AGE_SEC", value)
        app = RunnerApp()
        assert app.cold_start_max_age == expected
        app._apply_runtime_defaults()
        assert app.cold_start_max_age == expected


def test_listed_bar_not_found_counts_at_cold_start(monkeypatch, caplog):
    """SWEEP_MAX_ATTEMPTS=2: a listed bar missing from the window is counted and given up."""
    monkeypatch.setenv("SWEEP_MAX_ATTEMPTS", "2")
    recorder = _Recorder()
    harness = Harness(
        monkeypatch, recorder, {INSTRUMENT: bars_for([13, 13, 13, 9, 14])}
    )

    def vanishing(instrument_id, interval, open_time):
        ot = _parse_open_time(open_time)
        if ot == event(3):
            harness.sync_calls.append((instrument_id, ot))
            harness.sync_results.append((instrument_id, ot, None))
            return None
        return harness.recording_sync(instrument_id, interval, open_time)

    monkeypatch.setattr(harness.app, "_handle_candle_sync", vanishing)

    async def drive() -> None:
        with caplog.at_level("WARNING", logger="strategy_runner"):
            await harness.app._sweep_once()  # cold start: bars 1..5 listed
            assert harness.cursor() == event(2)
            assert harness.attempts() == {event(3): 1}

            await harness.app._sweep_once()  # bar 3: attempt 2 hits the ceiling
            assert harness.cursor() == event(5)
            assert harness.attempts() == {}

            await harness.app._sweep_once()  # given up: no further execution
            assert harness.calls_for(3) == 2

        assert "giving up on" in caplog.text
        assert "not found in window" in caplog.text

    asyncio.run(drive())
    assert _decisions(recorder.signals) == [(event(4), "SELL", 1)]
