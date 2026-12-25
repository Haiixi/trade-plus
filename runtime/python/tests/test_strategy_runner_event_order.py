"""Event-ordered strategy state: late / duplicate notifications (no DB).

Covers AC-2 / R2-2: a stateful strategy must make the same per-bar decision
whether notifications arrive in order, late, or duplicated. Fixtures are reused
from ``test_strategy_runner_indicator_ctx.py`` via ``runpy`` so names there stay
untouched (the review reproduction script imports them too).
"""

from __future__ import annotations

import asyncio
import runpy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.engine import handle_candle
from tradepulse_runtime.strategy_runner.executor import clear_module_cache
from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

_FIXTURE = runpy.run_path(
    str(Path(__file__).with_name("test_strategy_runner_indicator_ctx.py"))
)
_Recorder = _FIXTURE["_Recorder"]
_bars = _FIXTURE["_bars"]
_cutoff_fetch_bars = _FIXTURE["_cutoff_fetch_bars"]
_event_time = _FIXTURE["_event_time"]
_patch_db = _FIXTURE["_patch_db"]
_sma_indicators = _FIXTURE["_sma_indicators"]

INSTRUMENT = "BINANCE:SPOT:BTCUSDT"

# The review reproduction strategy: previous SMA is module-level state.
PREV_SMA_SOURCE = """
previous_sma = None
def on_bar(ctx):
    global previous_sma
    points = ctx['indicator']('My SMA')
    if not points:
        return None
    current = float(points[-1]['values']['sma'])
    previous = previous_sma
    previous_sma = current
    if previous is not None and previous > 12 and current < 12:
        return {'side': 'SELL', 'strength': '1', 'previous': previous, 'current': current}
"""

COUNT_SOURCE = """
_n = 0
def on_bar(ctx):
    global _n
    _n += 1
    return {"side": "BUY", "strength": "0.5", "n": _n}
"""

# Probe for the engine-side window guarantee: writes the event ctx length, the
# SMA tail it saw and the largest ctx length any earlier (warmup) call saw.
PROBE_SOURCE = """
_seen_max = 0
def on_bar(ctx):
    global _seen_max
    n = len(ctx['bars'])
    before = _seen_max
    if n > _seen_max:
        _seen_max = n
    points = ctx['indicator']('My SMA')
    sma = float(points[-1]['values']['sma']) if points else None
    return {
        'side': 'BUY',
        'strength': '0.5',
        'n_bars': n,
        'sma': sma,
        'warmup_max_before': before,
    }
"""


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_module_cache()
    yield
    clear_module_cache()


def _bars_with_closes(closes: list[float], count: int | None = None) -> list[dict[str, str]]:
    bars = _bars(count if count is not None else len(closes))
    for bar, close in zip(bars, closes):
        bar["close"] = str(close)
    return bars


def _decisions(recorder: Any) -> list[tuple[Any, str, Any, Any]]:
    return [
        (
            s["bar_time"].day,
            s["side"],
            s["payload"].get("previous"),
            s["payload"].get("current"),
        )
        for s in recorder.signals
    ]


def _replay(
    monkeypatch,
    days: list[int],
    *,
    source: str = PREV_SMA_SOURCE,
    closes: list[float] | None = None,
    instrument: str = INSTRUMENT,
    indicators: dict[int, list[dict[str, Any]]] | None = None,
    fetch_bars=None,
) -> Any:
    """Run one independent engine replay and return its recorder (asserts no error)."""
    clear_module_cache()
    recorder = _Recorder()
    bars = _bars_with_closes(closes) if closes is not None else _bars()
    strategies = [dict(strategy_id=1, user_id=7, source_text=source)]
    _patch_db(
        monkeypatch,
        recorder,
        strategies,
        _sma_indicators() if indicators is None else indicators,
        bars,
        fetch_bars=fetch_bars if fetch_bars is not None else _cutoff_fetch_bars(bars),
    )
    registry = StrategyRegistry()
    for day in days:
        handle_candle(object(), registry, instrument, "1h", _event_time(day))
    assert recorder.errors == {}, recorder.errors
    return recorder


def test_out_of_order_decisions_match_ordered_review_scenario(monkeypatch):
    """Review case: 1→2→4→5→3 must not use bar 5's SMA as bar 3's previous."""
    ordered = _replay(monkeypatch, [1, 2, 3, 4, 5])
    delayed = _replay(monkeypatch, [1, 2, 4, 5, 3])

    assert _decisions(ordered) == []
    assert _decisions(delayed) == _decisions(ordered)


def test_late_bar_that_should_signal_still_signals(monkeypatch):
    """Late bar 4 (13→11.67) must emit SELL exactly like ordered processing.

    Dropping late events would silently lose this legitimate signal.
    """
    closes = [13, 13, 13, 9, 14]
    ordered = _replay(monkeypatch, [1, 2, 3, 4, 5], closes=closes)
    delayed = _replay(monkeypatch, [1, 2, 3, 5, 4], closes=closes)

    assert len(ordered.signals) == 1
    assert ordered.signals[0]["bar_time"].day == 4
    assert ordered.signals[0]["side"] == "SELL"
    assert delayed.signals == ordered.signals
    assert _decisions(delayed) == [(4, "SELL", 13.0, pytest.approx(35 / 3))]


def test_duplicate_notifications_do_not_double_accumulate(monkeypatch):
    """Counter strategy: duplicates of bar 3 are no-ops, n stays 1,2,3,4."""
    recorder = _replay(
        monkeypatch,
        [1, 2, 3, 3, 3, 4],
        source=COUNT_SOURCE,
        closes=[10, 11, 12, 13],
        indicators={},
    )

    assert [s["payload"]["n"] for s in recorder.signals] == [1, 2, 3, 4]


def test_late_bar_does_not_pollute_later_decision(monkeypatch):
    """1→2→4→5→3→6 bar 6 decision must equal the ordered 1..6 decision."""
    closes = [15, 15, 13, 10, 10, 1]
    ordered = _replay(monkeypatch, [1, 2, 3, 4, 5, 6], closes=closes)
    late = _replay(monkeypatch, [1, 2, 4, 5, 3, 6], closes=closes)

    assert _decisions(ordered) == [(5, "SELL", pytest.approx(38 / 3), 11.0)]
    assert _decisions(late) == _decisions(ordered)


def test_notification_skipping_persisted_bar_rebuilds_instead_of_double_signal(
    monkeypatch,
):
    """R3-2: 1,2,3,5,4 must not run bar 5 on bar 3's state (extra SELL 13→10.33).

    Bar 4 is already persisted when the notification for bar 5 arrives, so the
    engine reports bar 4 as the predecessor and the executor rebuilds history:
    only bar 4 sells (13→11.67), exactly as ordered processing.
    """
    closes = [13, 13, 13, 9, 9]
    ordered = _replay(monkeypatch, [1, 2, 3, 4, 5], closes=closes)
    delayed = _replay(monkeypatch, [1, 2, 3, 5, 4], closes=closes)

    assert _decisions(ordered) == [(4, "SELL", 13.0, pytest.approx(35 / 3))]
    assert _decisions(delayed) == _decisions(ordered)
    assert len(ordered.signals) == 1
    assert len(delayed.signals) == 1


def test_bar_after_skipped_bar_matches_ordered_decision(monkeypatch):
    """R3-2: after the skipped-bar replay, bar 6 matches ordered 1..6."""
    closes = [13, 13, 13, 9, 9, 1]
    ordered = _replay(monkeypatch, [1, 2, 3, 4, 5, 6], closes=closes)
    delayed = _replay(monkeypatch, [1, 2, 3, 5, 4, 6], closes=closes)

    assert _decisions(ordered) == [(4, "SELL", 13.0, pytest.approx(35 / 3))]
    assert _decisions(delayed) == _decisions(ordered)
    assert len(ordered.signals) == len(delayed.signals) == 1


def _flaky_insert(monkeypatch, *, failures: int = 1):
    """Fail the next ``failures`` db.insert_signals calls, then record rows."""
    real_insert = db.insert_signals
    remaining = {"n": failures}

    def insert(conn, rows):
        if remaining["n"] > 0:
            remaining["n"] -= 1
            raise ConnectionError("simulated insert failure before commit")
        return real_insert(conn, rows)

    monkeypatch.setattr(db, "insert_signals", insert)


def test_insert_failure_retry_emits_exactly_one_signal(monkeypatch):
    """R3-3: state advanced before the failed batch write must be recomputed."""
    clear_module_cache()
    recorder = _Recorder()
    bars = _bars_with_closes([13, 13, 13, 9, 14])
    strategies = [dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE)]
    _patch_db(
        monkeypatch,
        recorder,
        strategies,
        _sma_indicators(),
        bars,
        fetch_bars=_cutoff_fetch_bars(bars),
    )
    registry = StrategyRegistry()
    for day in (1, 2, 3):
        handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(day))

    _flaky_insert(monkeypatch)
    with pytest.raises(ConnectionError):
        handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(4))
    assert recorder.signals == []
    assert recorder.errors == {}

    handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(4))
    assert _decisions(recorder) == [(4, "SELL", 13.0, pytest.approx(35 / 3))]
    assert len(recorder.signals) == 1

    # Same event again: clean state, same open_time → early return, no duplicate.
    handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(4))
    assert len(recorder.signals) == 1
    assert recorder.errors == {}


def test_insert_failure_retry_recomputes_every_strategy_in_event(monkeypatch):
    """R3-3: one failed batch invalidates all strategies that produced rows."""
    clear_module_cache()
    recorder = _Recorder()
    bars = _bars_with_closes([13, 13, 13, 9, 14])
    strategies = [
        dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE),
        dict(strategy_id=2, user_id=7, source_text=PREV_SMA_SOURCE),
    ]
    _patch_db(
        monkeypatch,
        recorder,
        strategies,
        _sma_indicators(),
        bars,
        fetch_bars=_cutoff_fetch_bars(bars),
    )
    registry = StrategyRegistry()
    for day in (1, 2, 3):
        handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(day))

    _flaky_insert(monkeypatch)
    with pytest.raises(ConnectionError):
        handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(4))
    assert recorder.signals == []

    handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(4))
    rows = sorted(recorder.signals, key=lambda r: r["strategy_id"])
    assert [r["strategy_id"] for r in rows] == [1, 2]
    assert [r["bar_time"].day for r in rows] == [4, 4]
    assert [r["side"] for r in rows] == ["SELL", "SELL"]
    assert [r["payload"].get("previous") for r in rows] == [13.0, 13.0]

    handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(4))
    assert len(recorder.signals) == 2


def test_notify_then_sweep_replay_does_not_double_accumulate(monkeypatch):
    """R3-2/R3-3: replaying the whole sequence after notifications stays unique."""
    clear_module_cache()
    recorder = _Recorder()
    bars = _bars_with_closes([13, 13, 13, 9, 9])
    strategies = [dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE)]
    _patch_db(
        monkeypatch,
        recorder,
        strategies,
        _sma_indicators(),
        bars,
        fetch_bars=_cutoff_fetch_bars(bars),
    )

    # Mirror the DB unique key (strategy_id, instrument_id, interval, bar_time)
    # + ON CONFLICT DO NOTHING so a replayed bar cannot accumulate rows.
    seen: set[tuple[Any, ...]] = set()

    def dedupe_insert(conn, rows):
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

    monkeypatch.setattr(db, "insert_signals", dedupe_insert)
    registry = StrategyRegistry()

    for day in (1, 2, 3, 5, 4):
        handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(day))
    assert recorder.errors == {}
    assert _decisions(recorder) == [(4, "SELL", 13.0, pytest.approx(35 / 3))]

    for day in (1, 2, 3, 4, 5):
        handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(day))
    for day in (4, 4, 5):
        handle_candle(object(), registry, INSTRUMENT, "1h", _event_time(day))

    assert recorder.errors == {}
    assert len(recorder.signals) == 1
    assert _decisions(recorder) == [(4, "SELL", 13.0, pytest.approx(35 / 3))]


def _ctx_at(stamp: datetime, *, event: bool = False) -> dict[str, Any]:
    bar = {
        "open_time": stamp.isoformat(),
        "open": "10",
        "high": "11",
        "low": "9",
        "close": "10",
        "volume": "1",
    }
    ctx: dict[str, Any] = {
        "instrument_id": INSTRUMENT,
        "interval": "1h",
        "bar": bar,
        "bars": [bar],
        "params": {},
    }
    if event:
        ctx["event"] = True
    return ctx


def test_fast_path_skips_warmup_and_late_forces_rebuild():
    """First event builds once; an on-time bar with a matching predecessor is
    incremental; late and predecessor-unknown events rebuild."""
    from tradepulse_runtime.strategy_runner.executor import run_on_bar_window

    t0, t1, t_half, t1h = (
        datetime(2026, 8, 1, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 8, 1, 1, 0, tzinfo=timezone.utc),
        datetime(2026, 8, 1, 0, 30, tzinfo=timezone.utc),
        datetime(2026, 8, 1, 1, 30, tzinfo=timezone.utc),
    )
    built_at: list[datetime] = []

    def run_event(
        stamp: datetime, *, previous: datetime | None = None
    ) -> dict[str, Any] | None:
        def factory():
            built_at.append(stamp)
            return [_ctx_at(earlier) for earlier in (t0, t1) if earlier < stamp]

        return run_on_bar_window(
            COUNT_SOURCE,
            _ctx_at(stamp, event=True),
            factory,
            strategy_id=1,
            timeout=1.0,
            previous_open_time=previous,
        )

    out_first = run_event(t0)
    calls_after_first = len(built_at)
    out_second = run_event(t1, previous=t0)
    calls_after_second = len(built_at)
    out_late = run_event(t_half, previous=t0)
    calls_after_late = len(built_at)
    # Duplicate of the late bar while the live state is dirty rebuilds again
    # (it is not treated as the clean-state duplicate no-op).
    run_event(t_half, previous=t0)
    calls_after_late_duplicate = len(built_at)
    out_after_dirty = run_event(t1h, previous=t1)

    # First event rebuilds, the following on-time bar with the matching
    # predecessor is the fast path.
    assert calls_after_first == 1
    assert calls_after_second == 1
    # The late bar rebuilds for itself; its repeat does too; the next on-time
    # bar rebuilds because the live state was left dirty by the late replay.
    assert calls_after_late == 2
    assert calls_after_late_duplicate == 3
    assert len(built_at) == 4

    assert out_first is not None and out_first["payload"]["n"] == 1
    assert out_second is not None and out_second["payload"]["n"] == 2
    # Late bar 00:30 replays only 00:00 then itself.
    assert out_late is not None and out_late["payload"]["n"] == 2
    # 01:30 replays 00:00, 01:00, then itself.
    assert out_after_dirty is not None and out_after_dirty["payload"]["n"] == 3


def test_predecessor_gate_rebuilds_on_unknown_or_mismatch_and_logs_reason(caplog):
    """R3-2: only a matching persisted predecessor allows the incremental path."""
    from tradepulse_runtime.strategy_runner.executor import run_on_bar_window

    t0 = datetime(2026, 8, 1, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 8, 1, 1, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 8, 1, 2, 0, tzinfo=timezone.utc)
    t_half = datetime(2026, 8, 1, 0, 30, tzinfo=timezone.utc)
    built: list[datetime] = []

    def run_event(stamp: datetime, previous: datetime | None):
        def factory():
            built.append(stamp)
            return [_ctx_at(t0)] if stamp > t0 else []

        return run_on_bar_window(
            COUNT_SOURCE,
            _ctx_at(stamp, event=True),
            factory,
            strategy_id=3,
            timeout=1.0,
            previous_open_time=previous,
        )

    with caplog.at_level(
        "DEBUG", logger="tradepulse_runtime.strategy_runner.executor"
    ):
        run_event(t0, None)  # first event: rebuild, no gate logging
        run_event(t1, None)  # precondition unknown → rebuild
        assert "predecessor unknown" in caplog.text
        assert len(built) == 2

        run_event(t2, t0)  # persisted predecessor says bar 1 is missing → rebuild
        assert "skipped persisted predecessor" in caplog.text
        assert len(built) == 3

        run_event(t_half, t0)  # late bar → rebuild
        assert "late event" in caplog.text
        assert len(built) == 4


def test_window_with_future_bars_is_truncated_at_event(monkeypatch):
    """R3: a fetch_bars stand-in that ignores ``up_to`` must not leak future bars.

    The engine must locate the event bar inside the returned window and cut the
    window there, so the event is the last bar even when a caller breaks the
    ``up_to`` contract. Otherwise ``bars[-2]`` is a bar *after* the event and
    warmup replays future bars.
    """
    closes = [13, 13, 13, 9, 14]
    bars = _bars_with_closes(closes)

    def ignoring_cutoff(conn, instrument_id, interval, limit, *, up_to=None):
        return bars[-limit:]

    at_four = _replay(
        monkeypatch, [4], closes=closes, fetch_bars=ignoring_cutoff
    )
    assert _decisions(at_four) == [(4, "SELL", 13.0, pytest.approx(35 / 3))]
    assert len(at_four.signals) == 1

    at_three = _replay(
        monkeypatch, [3], closes=closes, fetch_bars=ignoring_cutoff
    )
    assert at_three.signals == []

    probe_three = _replay(
        monkeypatch,
        [3],
        source=PROBE_SOURCE,
        closes=closes,
        fetch_bars=ignoring_cutoff,
    )
    probe_payload = probe_three.signals[0]["payload"]
    assert probe_payload["n_bars"] == 3
    # Only closes 13,13,13 are visible at bar 3 (untruncated would see bar 5 → 12).
    assert probe_payload["sma"] == pytest.approx(13.0)

    probe_four = _replay(
        monkeypatch,
        [4],
        source=PROBE_SOURCE,
        closes=closes,
        fetch_bars=ignoring_cutoff,
    )
    probe_payload = probe_four.signals[0]["payload"]
    assert probe_payload["n_bars"] == 4
    # Warmup must replay bars 1..3 only; seeing length 4 means the event bar was
    # replayed as warmup from a window that still contained bar 5.
    assert probe_payload["warmup_max_before"] <= 3


def test_two_instruments_keep_independent_state(monkeypatch):
    """Same strategy id bound to two instruments: each decision equals solo replay."""
    instrument_a = "BINANCE:SPOT:BTCUSDT"
    instrument_b = "BINANCE:SPOT:ETHUSDT"
    closes_a = [13, 13, 13, 9, 14]  # SELL on bar 4
    closes_b = [14, 14, 14, 10, 10]  # SELL on bar 5
    bars_a = _bars_with_closes(closes_a)
    bars_b = _bars_with_closes(closes_b)
    by_instrument = {instrument_a: bars_a, instrument_b: bars_b}

    def fetch(conn, instrument_id, interval, limit, *, up_to=None):
        return _cutoff_fetch_bars(by_instrument[instrument_id])(
            conn, instrument_id, interval, limit, up_to=up_to
        )

    clear_module_cache()
    interleaved = _Recorder()
    _patch_db(
        monkeypatch,
        interleaved,
        [dict(strategy_id=1, user_id=7, source_text=PREV_SMA_SOURCE)],
        _sma_indicators(),
        bars_a,
        fetch_bars=fetch,
    )
    registry = StrategyRegistry()
    for day in range(1, 6):
        handle_candle(object(), registry, instrument_a, "1h", _event_time(day))
        handle_candle(object(), registry, instrument_b, "1h", _event_time(day))
    assert interleaved.errors == {}

    solo_a = _replay(
        monkeypatch, [1, 2, 3, 4, 5], closes=closes_a, instrument=instrument_a
    )
    solo_b = _replay(
        monkeypatch, [1, 2, 3, 4, 5], closes=closes_b, instrument=instrument_b
    )

    def only(recorder, instrument):
        return [s for s in recorder.signals if s["instrument_id"] == instrument]

    assert only(interleaved, instrument_a) == only(solo_a, instrument_a)
    assert only(interleaved, instrument_b) == only(solo_b, instrument_b)
    # If state leaked across instruments, B's bar 5 would reuse A's SMA history.
    assert [s["bar_time"].day for s in only(interleaved, instrument_a)] == [4]
    assert [s["bar_time"].day for s in only(interleaved, instrument_b)] == [5]
    assert only(interleaved, instrument_b)[0]["payload"]["previous"] == pytest.approx(
        38 / 3
    )


def test_cursor_only_moves_forward(monkeypatch):
    """Late notification must not move the sweep cursor back to bar 3."""
    monkeypatch.setenv("PG_DSN", "postgresql://placeholder/placeholder")
    from tradepulse_runtime.strategy_runner.app import RunnerApp

    app = RunnerApp()
    handled: list[datetime] = []

    def fake_sync(instrument_id: str, interval: str, open_time) -> int:
        handled.append(open_time)
        return 0

    monkeypatch.setattr(app, "_handle_candle_sync", fake_sync)
    key = (INSTRUMENT, "1h")

    async def drive() -> None:
        await app.handle_candle_async(INSTRUMENT, "1h", _event_time(5))
        assert app._cursors[key] == _event_time(5)
        await app.handle_candle_async(INSTRUMENT, "1h", _event_time(3))
        assert app._cursors[key] == _event_time(5)

    asyncio.run(drive())
    assert handled == [_event_time(5), _event_time(3)]


def test_rebuild_step_timeout_still_raises():
    """A slow warmup step in the rebuild path must still surface TimeoutError."""
    from tradepulse_runtime.strategy_runner.executor import run_on_bar_window

    slow_warmup_source = """
import time
def on_bar(ctx):
    if not ctx.get("event"):
        time.sleep(0.6)
    return None
"""
    calls: list[int] = []
    event = _ctx_at(datetime(2026, 8, 1, 2, 0, tzinfo=timezone.utc), event=True)

    def factory():
        calls.append(1)
        return [_ctx_at(datetime(2026, 8, 1, 1, 0, tzinfo=timezone.utc))]

    with pytest.raises(TimeoutError):
        run_on_bar_window(
            slow_warmup_source,
            event,
            factory,
            strategy_id=9,
            timeout=0.1,
        )
    assert calls == [1]
