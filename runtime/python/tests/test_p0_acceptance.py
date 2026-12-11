"""B46：P0 验收 — 同一根 15m K 线稳定产出信号，并按区域止损反推手数。"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR
from pathlib import Path

from chart_testkit import make_bar
from tradepulse_runtime.analysis import core_prelude, core_namespace

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
STRATEGY_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "tradepulse_runtime"
    / "chart_scripts"
    / "trend_smc_combo.py"
).read_text(encoding="utf-8")
NS = core_namespace()


def _time(minutes: int) -> str:
    return (START + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bars_15m(count: int = 420) -> list[dict[str, str]]:
    bars = []
    previous = 100.0
    for index in range(count):
        close = 100.0 + 4.0 * math.sin(index / 8.0) + index * 0.08
        open_ = previous
        high = max(open_, close) + 0.6
        low = min(open_, close) - 0.6
        bars.append(
            make_bar(
                _time(index * 15),
                open_,
                high,
                low,
                close,
                1.0,
                close_time=_time((index + 1) * 15),
            )
        )
        previous = close
    return bars


def _run(bars: list[dict[str, str]]) -> list[tuple[int, dict]]:
    namespace: dict = {}
    exec(core_prelude(), namespace)  # noqa: S102 — trusted core
    exec(STRATEGY_SOURCE, namespace)  # noqa: S102 — platform strategy
    signals = []
    htf_bars = NS["core_resample_bars"](bars, "15m", "1h")
    for index in range(120, len(bars)):
        window = bars[max(0, index - 240): index + 1]
        ctx = {
            "bar": bars[index],
            "bars": window,
            "interval": "15m",
            "htf_interval": "1h",
            "htf_bars": NS["core_resample_bars"](window, "15m", "1h"),
            "params": {},
        }
        out = namespace["on_bar"](ctx)
        if out and out.get("side") in ("BUY", "SELL"):
            signals.append((index, out))
    return signals


def test_same_15m_bar_replay_produces_same_signal() -> None:
    bars = _bars_15m()
    first = _run(bars)
    second = _run(bars)
    assert first
    assert first == second


def test_p0_signal_zone_stop_sizes_position() -> None:
    bars = _bars_15m()
    signals = _run(bars)
    assert signals
    index, signal = signals[0]
    entry = Decimal(bars[index]["close"])
    stop = Decimal(signal["stop"])
    assert signal["stop_source"] == "ZONE"
    assert signal["zone_top"] and signal["zone_bottom"]
    if signal["side"] == "BUY":
        assert stop < entry
    else:
        assert stop > entry
    equity = Decimal("11000")
    risk_amount = equity * Decimal("0.01")
    qty = ((risk_amount / abs(entry - stop)) / Decimal("0.01")).to_integral_value(
        rounding=ROUND_FLOOR
    ) * Decimal("0.01")
    assert qty > 0
    assert qty * entry <= equity * 2
