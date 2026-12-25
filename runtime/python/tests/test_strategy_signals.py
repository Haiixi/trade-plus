"""AC-05：只读策略源 → 图表信号（运行时适配层）。

覆盖：逐 bar 的 side 序列、方向变化事件（含平仓+反向同根）、None=不变、非法返回值拒绝、
缺少 on_bar 拒绝、静态防护拒绝 import，以及「固定版本原文」这一层只吃源码文本、不碰策略可写字段。
"""

from __future__ import annotations

import pytest

from tradepulse_runtime.indicator_compute import IndicatorError
from tradepulse_runtime.strategy_signals import compute_strategy_signals

SIDE_STRATEGY = """
def on_bar(ctx):
    i = ctx["index"]
    if i < 2:
        return {"side": "FLAT"}
    if i < 4:
        return {"side": "LONG"}
    return {"side": "SHORT"}
"""


def _bars(count: int) -> list[dict[str, str]]:
    out = []
    for i in range(count):
        out.append(
            {
                "openTime": "2026-01-01T00:%02d:00Z" % i,
                "closeTime": "2026-01-01T00:%02d:30Z" % i,
                "open": "100",
                "high": "101",
                "low": "99",
                "close": "100.5",
                "volume": "10",
            }
        )
    return out


def test_side_series_and_transition_events() -> None:
    result = compute_strategy_signals(SIDE_STRATEGY, _bars(6))
    assert [p["values"]["side"] for p in result["points"]] == [0, 0, 1, 1, -1, -1]
    assert [(e["kind"], e["anchorTime"]) for e in result["events"]] == [
        ("openLong", "2026-01-01T00:02:00Z"),
        ("closeLong", "2026-01-01T00:04:00Z"),
        ("openShort", "2026-01-01T00:04:00Z"),
    ]


def test_none_keeps_the_previous_side() -> None:
    source = """
def on_bar(ctx):
    i = ctx["index"]
    if i == 0:
        return {"side": "LONG"}
    return None
"""
    result = compute_strategy_signals(source, _bars(3))
    assert [p["values"]["side"] for p in result["points"]] == [1, 1, 1]
    assert [e["kind"] for e in result["events"]] == ["openLong"]


@pytest.mark.parametrize(
    "source, needle",
    [
        ("def compute(ctx):\n    return []\n", "must define on_bar(ctx)"),
        ("def on_bar(ctx):\n    return 1\n", "must return an object or None"),
        ("def on_bar(ctx):\n    return {'side': 'SIDEWAYS'}\n", "must be LONG/SHORT/FLAT"),
        ("def on_bar(ctx):\n    return {'side': 1}\n", "must be a string"),
    ],
)
def test_invalid_strategy_sources_are_rejected(source: str, needle: str) -> None:
    with pytest.raises(IndicatorError) as excinfo:
        compute_strategy_signals(source, _bars(2))
    assert needle in str(excinfo.value)


def test_import_is_blocked_by_the_sandbox_guard() -> None:
    source = "import os\n\ndef on_bar(ctx):\n    return None\n"
    with pytest.raises(IndicatorError):
        compute_strategy_signals(source, _bars(2))


def test_params_and_window_are_exposed_to_on_bar() -> None:
    source = """
def on_bar(ctx):
    limit = int(ctx["params"].get("limit", 0))
    if ctx["index"] >= limit:
        return {"side": "LONG"}
    return {"side": "FLAT"}
"""
    result = compute_strategy_signals(source, _bars(5), {"limit": 3})
    assert [p["values"]["side"] for p in result["points"]] == [0, 0, 0, 1, 1]
    assert result["events"] == [{"kind": "openLong", "anchorTime": "2026-01-01T00:03:00Z"}]


def test_empty_bars_return_empty_result() -> None:
    assert compute_strategy_signals(SIDE_STRATEGY, []) == {"points": [], "events": []}
