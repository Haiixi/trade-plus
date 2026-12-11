"""B01 parity: chart SMC swing structure and strategy core must agree.

The chart indicator and the platform strategy now consume the same
``tradepulse_runtime.analysis`` functions (injected as an import-free prelude).
This test runs both paths over the same bars and compares their BOS/CHoCH
sequences, then smoke-runs the real strategy source through the restricted
strategy-preview sandbox (which rejects imports).
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

from chart_testkit import make_bar
from tradepulse_runtime.analysis import core_prelude
from tradepulse_runtime.chart_compute import run_session
from tradepulse_runtime.chart_scripts import load_source
from tradepulse_runtime.strategy_signals import compute_strategy_signals

from tradepulse_runtime.analysis.smc_core import core_structure_events
from tradepulse_runtime.analysis.trend_core import core_resample_bars

SMC_SOURCE = load_source("smc_structure")
STRATEGY_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "tradepulse_runtime"
    / "chart_scripts"
    / "trend_smc_combo.py"
).read_text(encoding="utf-8")

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
PARAMS = {
    "swingLength": 3,
    "internalLength": 3,
    "showInternal": False,
    "showSwing": True,
    "showSwingsPoints": False,
    "showEqualHighsLows": False,
    "showFvgs": False,
    "showZones": False,
    "showStrongWeak": False,
    "showInternalOb": False,
    "showSwingOb": False,
    "maxOrderBlocks": 0,
}


def _time(minutes: int) -> str:
    return (START + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _oscillating_bars(count: int = 140) -> list[dict[str, str]]:
    bars = []
    previous = 100.0
    for index in range(count):
        close = 100.0 + 6.0 * math.sin(index / 5.0) + index * 0.03
        open_ = previous
        high = max(open_, close) + 0.4
        low = min(open_, close) - 0.4
        bars.append(
            make_bar(
                _time(index * 5),
                open_,
                high,
                low,
                close,
                1.0,
                close_time=_time((index + 1) * 5),
            )
        )
        previous = close
    return bars


def _trending_bars(count: int = 420) -> list[dict[str, str]]:
    bars = []
    previous = 100.0
    for index in range(count):
        close = 100.0 + 3.0 * math.sin(index / 6.0) + index * 0.10
        open_ = previous
        high = max(open_, close) + 0.4
        low = min(open_, close) - 0.4
        bars.append(
            make_bar(
                _time(index * 5),
                open_,
                high,
                low,
                close,
                1.0,
                close_time=_time((index + 1) * 5),
            )
        )
        previous = close
    return bars


def _expected_chart_kind(event: dict) -> str:
    suffix = "Up" if event["direction"] == "BULL" else "Down"
    return event["kind"] + suffix


def test_chart_swing_structure_matches_shared_core() -> None:
    bars = _oscillating_bars()
    chart = run_session(SMC_SOURCE, PARAMS, bars)
    chart_events = [
        (event["anchorTime"], event["kind"])
        for event in chart["events"]
        if event["kind"] in ("bosUp", "bosDown", "chochUp", "chochDown")
    ]
    core_events = [
        (event["time"], _expected_chart_kind(event))
        for event in core_structure_events(bars, 3)
    ]
    assert chart_events
    assert chart_events == core_events


def test_strategy_source_runs_in_the_import_free_preview_sandbox() -> None:
    bars = _oscillating_bars(80)
    result = compute_strategy_signals(STRATEGY_SOURCE, bars, warmup=60)
    assert len(result["points"]) == len(bars)
    assert all(point["values"]["side"] in (-1, 0, 1) for point in result["points"])
    assert all(
        event["kind"] in ("openLong", "openShort", "closeLong", "closeShort")
        for event in result["events"]
    )


def test_strategy_emits_zone_stop_and_real_htf_bias() -> None:
    bars = _trending_bars()
    namespace: dict = {}
    exec(core_prelude(), namespace)  # noqa: S102 — trusted import-free core
    exec(STRATEGY_SOURCE, namespace)  # noqa: S102 — test harness for the strategy source
    signals = []
    for index in range(100, len(bars)):
        window = bars[max(0, index - 240): index + 1]
        htf_bars = core_resample_bars(window, "5m", "15m")
        ctx = {
            "bar": bars[index],
            "bars": window,
            "interval": "5m",
            "htf_interval": "15m",
            "htf_bars": htf_bars,
            "params": {},
        }
        out = namespace["on_bar"](ctx)
        if out.get("side") in ("BUY", "SELL"):
            signals.append(out)
    assert signals
    signal = signals[0]
    assert signal["trend_state"] == {
        "exec": "BULL",
        "htf": "BULL",
        "htfInterval": "15m",
    }
    assert signal["stop_source"] == "ZONE"
    assert signal["zone_type"] in ("ORDER_BLOCK", "FVG", "SWING", "STRUCTURE")
    assert signal["zone_key"]
    assert signal["zone_anchor_time"]
    assert signal["zone_status"] in ("ACTIVE", "MITIGATED")
    assert signal["thesis"]["zone"]["zoneKey"] == signal["zone_key"]
    assert "structure" in signal["thesis"]
    assert "fvg" in signal["thesis"]
    assert signal["thesis"]["premiumDiscount"] in (
        "PREMIUM",
        "DISCOUNT",
        "EQUILIBRIUM",
        None,
    )
    if signal["side"] == "BUY":
        assert float(signal["stop"]) < float(signal["target"])
    else:
        assert float(signal["stop"]) > float(signal["target"])
    assert signal["thesis"]["trigger"]["type"] in ("BOS", "CHOCH")
    assert signal["trigger"]["level"] == signal["thesis"]["trigger"]["level"]
    permission = signal["permission"]
    assert permission["state"] in (
        "VETO_LONG",
        "VETO_SHORT",
        "LONG_ONLY",
        "SHORT_ONLY",
        "OBSERVE",
        "BOTH_REDUCED",
        "RANGE_BOUND",
    )
    assert 0.0 <= permission["sizeMultiplier"] <= 1.0
    assert permission["inputs"]["trendRegime"] in ("BULL", "BEAR", "RANGE")
    assert permission["inputs"]["htfStructureBias"] in (
        "BULLISH",
        "BEARISH",
        "NEUTRAL",
    )
    assert permission["inputs"]["mtfZone"] in (
        "PREMIUM",
        "DISCOUNT",
        "EQUILIBRIUM",
    )
    assert permission["inputs"]["ltfTrigger"] in ("BOS", "CHOCH")
    assert signal["strategy_role"] == "TREND_STRUCTURE"
    assert signal["timeframes"]["execution"] == "5m"
    assert signal["timeframes"]["htf"] == "15m"
    assert signal["size_multiplier"] == permission["sizeMultiplier"]
    assert signal["thesis"]["permission"]["state"] == permission["state"]
    assert 0.0 < float(signal["stop_pct"]) <= float(signal["max_stop_pct"]) <= 0.08


def _run_strategy(bars: list[dict[str, str]]) -> list[dict]:
    namespace: dict = {}
    exec(core_prelude(), namespace)  # noqa: S102 — trusted import-free core
    exec(STRATEGY_SOURCE, namespace)  # noqa: S102 — test harness for the strategy source
    signals = []
    for index in range(100, len(bars)):
        window = bars[max(0, index - 240): index + 1]
        ctx = {
            "bar": bars[index],
            "bars": window,
            "interval": "5m",
            "htf_interval": "15m",
            "htf_bars": core_resample_bars(window, "5m", "15m"),
            "params": {},
        }
        out = namespace["on_bar"](ctx)
        if out.get("side") in ("BUY", "SELL"):
            signals.append(out)
    return signals


def test_zone_and_signal_replay_is_deterministic() -> None:
    bars = _trending_bars()
    first = _run_strategy(bars)
    second = _run_strategy(bars)
    assert first
    assert first == second
