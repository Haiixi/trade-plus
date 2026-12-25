"""Shared helpers for chart-study tests (module name must not start with test_).

Everything here is pure/deterministic: the dataset generator is seeded, the
convenience runners execute the reference source through the host
(``tradepulse_runtime.chart_compute``), never by importing the script module.
"""

from __future__ import annotations

import csv
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from tradepulse_runtime.chart_compute import run_session
from tradepulse_runtime.chart_scripts import load_source

REFERENCE_NAME = "supertrend_special_patterns"
DEFAULT_SEED = 20261127
DATASET_START = "2026-01-01T00:00:00Z"
DATASET_INTERVAL_MIN = 5


# ---------------------------------------------------------------------------
# Bars


def make_bar(
    open_time: str,
    open_: float,
    high: float,
    low: float,
    close: float,
    volume: float,
    close_time: str | None = None,
) -> dict[str, str]:
    """Build one wire-format bar (all values are strings)."""
    if close_time is None:
        t = datetime.fromisoformat(open_time.replace("Z", "+00:00"))
        close_time = (t + timedelta(minutes=DATASET_INTERVAL_MIN)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
    return {
        "openTime": open_time,
        "closeTime": close_time,
        "open": repr(float(open_)),
        "high": repr(float(high)),
        "low": repr(float(low)),
        "close": repr(float(close)),
        "volume": repr(float(volume)),
    }


def _iso(minute_index: int) -> str:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return (start + timedelta(minutes=DATASET_INTERVAL_MIN * minute_index)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


# ---------------------------------------------------------------------------
# Deterministic dataset generator
#
# Cycle layout (about 56-64 bars): a rising leg, a blow-off spike top, a
# 6-bar crash (creates the t-5 high pattern and flips SuperTrend bearish), a
# falling leg with a TD -9 setup + countdown, a spike bottom, a 6-bar rally
# (creates the t-5 low pattern and flips SuperTrend bullish) and a rising leg
# with a TD +9 setup + countdown. Volume bursts on the strong bars make
# volUp/volDown and the wave signal fire. Deep wicks on a couple of bars
# exercise the extreme conditions (buy_f / sell_f).


def generate_dataset(count: int, seed: int = DEFAULT_SEED) -> list[dict[str, str]]:
    rng = random.Random(seed)
    bars: list[dict[str, str]] = []
    price = 100.0
    phase = "rise"
    left = rng.randint(18, 24)
    drift = rng.uniform(0.16, 0.26)
    crash_step = rng.uniform(1.35, 1.55)
    spike_high = 0.0
    spike_low = 0.0
    transition_highs: list[float] = []
    transition_lows: list[float] = []

    while len(bars) < count:
        i = len(bars)
        base_volume = 900.0 + rng.uniform(-250.0, 350.0)
        open_ = price
        if phase == "rise":
            close = open_ + drift + rng.uniform(-0.22, 0.22)
            high = max(open_, close) + rng.uniform(0.08, 0.35)
            low = min(open_, close) - rng.uniform(0.05, 0.25)
            volume = base_volume * (rng.uniform(1.0, 2.2) if rng.random() < 0.3 else 1.0)
            price = close
            left -= 1
            if left <= 0:
                # Blow-off spike top: wide range, close below open (newHighEnd),
                # huge volume (volDown path), high far above everything nearby.
                spike_high = price + rng.uniform(2.6, 3.4)
                high = spike_high
                low = open_ - rng.uniform(0.1, 0.3)
                close = open_ - rng.uniform(0.25, 0.5)
                price = close
                volume = base_volume * rng.uniform(4.0, 6.0)
                transition_highs = [
                    spike_high - rng.uniform(0.35, 0.6) * (j + 1) for j in range(6)
                ]
                phase = "crash"
                left = 6
        elif phase == "crash":
            close = open_ - crash_step + rng.uniform(-0.18, 0.18)
            high = transition_highs[6 - left] if left > 1 else max(open_, close) + rng.uniform(0.05, 0.2)
            high = max(high, close + 0.02)
            low = min(open_, close) - rng.uniform(0.1, 0.3)
            volume = base_volume * rng.uniform(1.6, 3.0)
            price = close
            left -= 1
            if left <= 0:
                phase = "fall"
                left = rng.randint(16, 22)
                drift = rng.uniform(0.16, 0.26)
        elif phase == "fall":
            close = open_ - drift - rng.uniform(-0.2, 0.2)
            high = max(open_, close) + rng.uniform(0.05, 0.25)
            low = min(open_, close) - rng.uniform(0.08, 0.3)
            volume = base_volume * (rng.uniform(1.0, 2.2) if rng.random() < 0.3 else 1.0)
            price = close
            left -= 1
            if left <= 0:
                # Spike bottom: wide range, close above open (newLowEnd), huge
                # volume (volUp path), low far below everything nearby.
                spike_low = price - rng.uniform(2.6, 3.4)
                low = spike_low
                high = open_ + rng.uniform(0.1, 0.3)
                close = open_ + rng.uniform(0.25, 0.5)
                price = close
                volume = base_volume * rng.uniform(4.5, 6.5)
                transition_lows = [
                    spike_low + rng.uniform(0.35, 0.6) * (j + 1) for j in range(6)
                ]
                phase = "rally"
                left = 6
        elif phase == "rally":
            close = open_ + crash_step - rng.uniform(-0.18, 0.18)
            low = transition_lows[6 - left] if left > 1 else min(open_, close) - rng.uniform(0.05, 0.2)
            low = min(low, close - 0.02)
            high = max(open_, close) + rng.uniform(0.1, 0.3)
            volume = base_volume * rng.uniform(1.6, 3.0)
            price = close
            left -= 1
            if left <= 0:
                phase = "rise"
                left = rng.randint(16, 22)
                drift = rng.uniform(0.16, 0.26)
        else:  # pragma: no cover - phase is always one of the above
            raise AssertionError(phase)
        bars.append(
            {
                "openTime": _iso(i),
                "closeTime": _iso(i + 1),
                "open": repr(open_),
                "high": repr(high),
                "low": repr(low),
                "close": repr(close),
                "volume": repr(volume),
            }
        )
    return bars


# ---------------------------------------------------------------------------
# Convenience runners (always through the host, never by importing the script)


def reference_source() -> str:
    return load_source(REFERENCE_NAME)


def run_reference(
    bars: list[dict[str, str]],
    params: dict[str, float] | None = None,
    start_state: Any = None,
    consumed_count: int = 0,
    step_from: int = 0,
    timeout: float | None = None,
) -> dict:
    """One batch (or resume) call of run_session with the reference source."""
    return run_session(
        reference_source(),
        params,
        bars,
        start_state=start_state,
        consumed_count=consumed_count,
        step_from=step_from,
        timeout=timeout,
    )


def run_reference_incremental(
    all_bars: list[dict[str, str]],
    start_index: int = 0,
    checkpoint: dict | None = None,
    consumed_count: int = 0,
    params: dict[str, float] | None = None,
):
    """Fold ``all_bars[start_index:]`` one bar at a time.

    Each call passes a trailing 120-bar context window ending at the current
    bar (``step_from = len(window) - 1``). ``checkpoint``/``consumed_count``
    describe the state before ``all_bars[start_index]``. Returns
    ``(final_state, consumed_count, series, events)`` where series and events
    cover the folded bars only.
    """
    assert checkpoint is None or consumed_count > 0
    warmup = 120
    state = checkpoint
    series: dict[str, list[dict]] = {}
    events: list[dict] = []
    for i in range(start_index, len(all_bars)):
        window = all_bars[max(0, i - warmup): i + 1]
        step_from = len(window) - 1
        if state is None:
            result = run_reference(window, params=params)
        else:
            result = run_reference(
                window,
                params=params,
                start_state=state,
                consumed_count=i,
                step_from=step_from,
            )
        state = result["state"]
        for sid, points in result["series"].items():
            series.setdefault(sid, []).extend(points)
        events.extend(result["events"])
    return state, len(all_bars), series, events


def capture_states(
    bars: list[dict[str, str]], params: dict[str, float] | None = None
) -> list[dict]:
    """Run bar-by-bar from scratch and return the state after each bar."""
    states: list[dict] = []
    state = None
    warmup = 120
    for i, _bar in enumerate(bars):
        window = bars[max(0, i - warmup): i + 1]
        step_from = len(window) - 1
        if state is None:
            result = run_reference(window, params=params)
        else:
            result = run_reference(
                window,
                params=params,
                start_state=state,
                consumed_count=i,
                step_from=step_from,
            )
        state = result["state"]
        states.append(state)
    return states


# Expensive results shared between tests of one pytest process. Callers must
# treat the returned objects as read-only.
_CACHED: dict[tuple, Any] = {}


def cached_dataset(count: int, seed: int = DEFAULT_SEED) -> list[dict[str, str]]:
    key = ("dataset", count, seed)
    if key not in _CACHED:
        _CACHED[key] = generate_dataset(count, seed)
    return _CACHED[key]


def cached_states(count: int, seed: int = DEFAULT_SEED) -> list[dict]:
    key = ("states", count, seed)
    if key not in _CACHED:
        _CACHED[key] = capture_states(cached_dataset(count, seed))
    return _CACHED[key]


# ---------------------------------------------------------------------------
# Reference run export (readable per-bar time series + summary)


def _buy_e(state: dict) -> bool:
    return state["setup_count"] == -9 or state["buy_cd"] == 13


def _sell_e(state: dict) -> bool:
    return state["setup_count"] == 9 or state["sell_cd"] == 13


def summarize_run(bars: list[dict[str, str]], params: dict[str, float] | None = None) -> dict:
    """Batch-run the reference and summarise the whole run."""
    result = run_reference(bars, params=params)
    states = capture_states(bars, params=params)
    kind_counts: dict[str, int] = {}
    for event in result["events"]:
        kind_counts[event["kind"]] = kind_counts.get(event["kind"], 0) + 1

    def longest_run(predicate) -> int:
        best = current = 0
        for state in states:
            if predicate(state):
                current += 1
                best = max(best, current)
            else:
                current = 0
        return best

    first_atr = next(
        (i for i, state in enumerate(states) if state["atr"] is not None), None
    )
    return {
        "eventCounts": kind_counts,
        "firstBar": bars[0]["openTime"] if bars else None,
        "lastBar": bars[-1]["openTime"] if bars else None,
        "firstAtrIndex": first_atr,
        "longestBuyERun": longest_run(_buy_e),
        "longestSellERun": longest_run(_sell_e),
        "consumedCount": result["consumedCount"],
    }


def export_reference_run(
    bars: list[dict[str, str]], out_dir: str | Path
) -> tuple[Path, Path]:
    """Write a per-bar CSV and a JSON summary for the reference run on ``bars``."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    result = run_reference(bars)
    events_by_time: dict[str, list[str]] = {}
    for event in result["events"]:
        events_by_time.setdefault(event["anchorTime"], []).append(event["kind"])
    states = capture_states(bars)
    assert len(states) == len(bars)
    series = result["series"]
    bull_by_time = {p["t"]: p["v"] for p in series["bull"]}
    bear_by_time = {p["t"]: p["v"] for p in series["bear"]}
    hl2_by_time = {p["t"]: p["v"] for p in series["hl2"]}

    csv_path = out_path / "reference_run.csv"
    fieldnames = [
        "openTime", "open", "high", "low", "close", "volume",
        "atr", "upperBand", "lowerBand", "direction", "bull", "bear", "hl2",
        "setupCount", "buyCd", "sellCd",
        "long_count", "short_count", "long_stop_profit", "short_stop_profit",
        "events",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for bar, state in zip(bars, states):
            t = bar["openTime"]
            writer.writerow(
                {
                    "openTime": t,
                    "open": bar["open"],
                    "high": bar["high"],
                    "low": bar["low"],
                    "close": bar["close"],
                    "volume": bar["volume"],
                    "atr": state["atr"],
                    "upperBand": state["upper_band"],
                    "lowerBand": state["lower_band"],
                    "direction": state["direction"],
                    "bull": bull_by_time.get(t),
                    "bear": bear_by_time.get(t),
                    "hl2": hl2_by_time.get(t),
                    "setupCount": state["setup_count"],
                    "buyCd": state["buy_cd"],
                    "sellCd": state["sell_cd"],
                    "long_count": state["long_count"],
                    "short_count": state["short_count"],
                    "long_stop_profit": state["long_stop_profit"],
                    "short_stop_profit": state["short_stop_profit"],
                    "events": ";".join(events_by_time.get(t, [])),
                }
            )

    summary = summarize_run(bars)
    summary["buyE"] = [_buy_e(s) for s in states]
    summary["sellE"] = [_sell_e(s) for s in states]
    summary_path = out_path / "reference_summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return csv_path, summary_path
