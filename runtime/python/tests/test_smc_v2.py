"""V2 实验模块：Sweep / IDM / 入场确认 / 分批目标的确定性测试。"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

from chart_testkit import make_bar
from tradepulse_runtime.analysis import core_namespace, core_prelude
from tradepulse_runtime.analysis.smc_core import (
    core_detect_idm,
    core_entry_confirmation,
    core_liquidity_sweep,
)

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
V2_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "tradepulse_runtime"
    / "chart_scripts"
    / "trend_smc_combo_v2.py"
).read_text(encoding="utf-8")


def _time(minutes: int) -> str:
    return (START + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mk(i: int, o: float, h: float, l: float, c: float, interval_min: int = 15) -> dict[str, str]:
    return make_bar(
        _time(i * interval_min),
        o,
        h,
        l,
        c,
        1.0,
        close_time=_time((i + 1) * interval_min),
    )


_ROWS = [
    (100, 101, 99, 100),
    (100, 103, 100, 102),
    (102, 105, 102, 104),
    (104, 104, 101, 102),
    (102, 104, 100, 101),
    (101, 107, 101, 106),
    (106, 106, 103, 104),
    (104, 105, 102, 103),
    (103, 107, 103, 105),
    (105, 110, 105, 109),
    (109, 108, 104, 105),
    (105, 107, 102, 104),
    (104, 106, 100, 102),
    (102, 105, 99, 100),
    (100, 108, 100, 106),
    (106, 109, 103, 104),
    (104, 108, 102, 103),
    (103, 111, 103, 104),
]


def _bars(rows=_ROWS) -> list[dict[str, str]]:
    return [_mk(i, *row) for i, row in enumerate(rows)]


def test_liquidity_sweep_and_idm_detect_bsl_sequence() -> None:
    bars = _bars()
    sweep = core_liquidity_sweep(bars, size=3, lookback=12)
    assert sweep is not None
    assert sweep["kind"] == "BSL"
    assert sweep["direction"] == "BEAR"
    assert sweep["sweep_index"] == 17
    assert sweep["swept_level"] == 110.0
    assert sweep["wick_ratio"] >= 0.25

    idm = core_detect_idm(bars, sweep, internal_size=2, lookback=24)
    assert idm["found"] is True
    assert idm["side"] == "SHORT"
    assert idm["idm_level"] == 107.0


def test_liquidity_sweep_and_idm_mirror_for_ssl() -> None:
    mirrored = []
    for o, h, l, c in _ROWS:
        mirrored.append((200 - o, 200 - l, 200 - h, 200 - c))
    bars = _bars(mirrored)
    sweep = core_liquidity_sweep(bars, size=3, lookback=12)
    assert sweep is not None
    assert sweep["kind"] == "SSL"
    assert sweep["direction"] == "BULL"
    assert sweep["swept_level"] == 90.0

    idm = core_detect_idm(bars, sweep, internal_size=2, lookback=24)
    assert idm["found"] is True
    assert idm["side"] == "LONG"
    assert idm["idm_level"] == 95.0


def test_entry_confirmation_patterns() -> None:
    # 多头吞没：前一根阴线，当前阳线吞掉前一根实体
    bars = [_mk(0, 102, 103, 99, 100), _mk(1, 99, 104, 98, 103)]
    res = core_entry_confirmation(bars, 1)
    assert res["confirmed"] is True
    assert res["pattern"] == "bullish_engulfing"

    # 空头吞没
    bars = [_mk(0, 98, 101, 97, 100), _mk(1, 101, 102, 96, 97)]
    res = core_entry_confirmation(bars, -1)
    assert res["confirmed"] is True
    assert res["pattern"] == "bearish_engulfing"

    # 锤子线：长下影 + 收在上方
    bars = [_mk(0, 101, 102, 100, 100.5), _mk(1, 98.5, 100, 96, 99.5)]
    res = core_entry_confirmation(bars, 1)
    assert res["confirmed"] is True
    assert res["pattern"] == "hammer_pin"

    # 收盘收回区域上方
    bars = [_mk(0, 99, 99.5, 97.5, 98), _mk(1, 99, 102, 98.5, 101.5)]
    res = core_entry_confirmation(bars, 1, zone_top=100, zone_bottom=98)
    assert res["confirmed"] is True
    assert res["pattern"] in ("close_reclaim", "hammer_pin")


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


def test_v2_strategy_emits_metadata_and_targets() -> None:
    namespace: dict = {}
    exec(core_prelude(), namespace)  # noqa: S102 — trusted core
    exec(V2_SOURCE, namespace)  # noqa: S102 — strategy source

    bars = _bars_15m()
    signals = []
    params = {
        "eventMaxAge": 0,
        "requireSweep": False,
        "requireIdm": False,
        "requireConfirmation": False,
        "requireZoneProximity": False,
    }
    for index in range(120, len(bars)):
        window = bars[max(0, index - 240): index + 1]
        out = namespace["on_bar"](
            {
                "bar": bars[index],
                "bars": window,
                "interval": "15m",
                "htf_interval": "1h",
                "params": params,
            }
        )
        if out and out.get("side") in ("BUY", "SELL"):
            signals.append((index, out))
    assert signals
    _, signal = signals[0]
    assert signal["entry_mode"] == "V2_CONFIRM_CLOSE"
    assert signal["entry"]
    assert len(signal["targets"]) == 3
    assert signal["targets"][1]["price"] == signal["target"]
    assert signal["v2"]["sequence"].keys() == {
        "sweep",
        "idm",
        "event",
        "zone",
        "confirmation",
    }
    assert signal["stop_source"] == "ZONE"


def test_core_namespace_contains_v2_primitives() -> None:
    ns = core_namespace()
    assert callable(ns["core_liquidity_sweep"])
    assert callable(ns["core_detect_idm"])
    assert callable(ns["core_entry_confirmation"])
