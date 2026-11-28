"""AC-06：完整 Pine 策略原稿 → 图表策略脚本的转译与逐根一致性。

覆盖：

1. 原稿（``docs/references/strategy/超级趋势特殊形态策略.txt``）能被转译、通过图表沙箱校验，
   META 的参数/序列/填充/事件与手写移植一一对应；
2. 129 根反例与生成数据集切片上，**自动实现与手写移植逐根一致**：序列值（容差 1e-9）、
   六类事件的 kind/锚点根/同根顺序、以及仓位管理状态；
3. 超出子集时给出带行号的明确拒绝（不静默降级）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from chart_testkit import generate_dataset, make_bar, run_reference
from tradepulse_runtime.chart_compute import run_session, validate_source
from tradepulse_runtime.chart_strategy_transpile import transpile_strategy

REFERENCE_PATH = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "references"
    / "strategy"
    / "超级趋势特殊形态策略.txt"
)

# 手写移植的默认参数（Pine 原稿的默认值）
HAND_PARAMS = {"factor": 0.6}
# Pine 输入默认值：min_profit/max_profit 是百分比，脚本内部再乘 0.01
AUTO_PARAMS = {
    "factor": 0.6,
    "usually_profit": 3.3,
    "min_profit": 0.8,
    "max_profit": 3.6,
    "other_profit_limit": 1.2,
}

SERIES_MAP = {"bull": "p1", "bear": "p2", "hl2": "p3"}
# 手写移植的 state 键 → Pine 变量名
STATE_MAP = {
    "direction": "direction",
    "setup_count": "setupCount",
    "buy_cd": "buyCd",
    "sell_cd": "sellCd",
    "buy_cd_active": "buyCdActive",
    "sell_cd_active": "sellCdActive",
    "long_count": "long_count",
    "short_count": "short_count",
    "long_price": "long_price",
    "short_price": "short_price",
    "long_stop_profit": "long_stop_profit",
    "short_stop_profit": "short_stop_profit",
}

B_TAIL = [
    (100.0, 100.1, 98.5, 100.0, 100.0),
    (100.0, 100.8, 99.9, 100.6, 100.0),
    (100.6, 100.9, 100.4, 100.8, 100.0),
    (100.8, 100.9, 100.4, 100.7, 100.0),
    (100.7, 100.9, 100.4, 100.7, 100.0),
    (100.7, 100.9, 100.4, 100.7, 100.0),
    (100.7, 101.8, 100.6, 101.7, 100.0),
    (101.7, 102.9, 101.6, 102.8, 100.0),
    (102.8, 102.85, 101.9, 102.35, 300.0),
]
B_ROWS = [(100.0, 100.3, 99.7, 100.0, 100.0)] * 120 + B_TAIL


@pytest.fixture(scope="module")
def generated() -> dict:
    result = transpile_strategy(REFERENCE_PATH.read_text(encoding="utf-8"))
    assert result["status"] == "OK", result["error"]
    return result


def _bars(rows, step_minutes=5):
    from datetime import datetime, timedelta, timezone

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    out = []
    for i, (o, h, low, c, v) in enumerate(rows):
        t = (start + timedelta(minutes=step_minutes * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(make_bar(t, o, h, low, c, v))
    return out


def _capture_auto_states(source: str, bars: list[dict[str, str]], params: dict) -> list[dict]:
    """逐根跑自动实现，返回每根的 state（与 chart_testkit.capture_states 同法）。"""
    states: list[dict] = []
    state = None
    warmup = 120
    for i in range(len(bars)):
        window = bars[max(0, i - warmup): i + 1]
        step_from = len(window) - 1
        kwargs = {"params": params, "step_from": step_from}
        if state is not None:
            kwargs["start_state"] = state
            kwargs["consumed_count"] = i
        result = run_session(source, **kwargs, bars=window)
        state = result["state"]
        states.append(state)
    return states


def _value_or_none(point: dict):
    return point["v"]


def _approx_equal(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)), abs(float(b)))


def _assert_series_match(hand_bars: list[dict], auto_bars: list[dict]) -> None:
    for hand_id, auto_id in SERIES_MAP.items():
        hand_points = hand_bars["series"][hand_id]
        auto_points = auto_bars["series"][auto_id]
        assert len(hand_points) == len(auto_points)
        for index, (hand_point, auto_point) in enumerate(zip(hand_points, auto_points)):
            assert hand_point["t"] == auto_point["t"], (hand_id, index)
            assert _approx_equal(hand_point["v"], auto_point["v"]), (
                hand_id,
                index,
                hand_point["t"],
                hand_point["v"],
                auto_point["v"],
            )


def _assert_events_match(hand_bars: list[dict], auto_bars: list[dict]) -> None:
    hand_events = [(e["kind"], e["anchorTime"], e["order"]) for e in hand_bars["events"]]
    auto_events = [(e["kind"], e["anchorTime"], e["order"]) for e in auto_bars["events"]]
    assert auto_events == hand_events


def _assert_states_match(hand_states: list[dict], auto_states: list[dict]) -> None:
    assert len(hand_states) == len(auto_states)
    for index, (hand_state, auto_state) in enumerate(zip(hand_states, auto_states)):
        for hand_key, auto_key in STATE_MAP.items():
            hand_value = hand_state.get(hand_key)
            auto_value = auto_state.get(auto_key)
            assert _approx_equal(hand_value, auto_value), (
                index,
                hand_key,
                hand_value,
                auto_value,
            )
        # 波段信号：手写移植记 signal_hist[-1]，Pine 记 signal
        hand_signal = hand_state["signal_hist"][-1] if hand_state.get("signal_hist") else 0
        assert auto_state.get("signal") == hand_signal, (index, hand_signal, auto_state.get("signal"))
        # ATR：手写移植 atr，自动实现把它放在 atr_0_prev（ta.atr 调用槽位）
        assert _approx_equal(hand_state.get("atr"), auto_state.get("atr_0_prev")), index


def test_reference_source_transpiles_with_expected_meta(generated: dict) -> None:
    meta = generated["meta"]
    assert meta["kind"] == "strategy"
    assert meta["overlay"] is True
    assert [p["key"] for p in meta["params"]] == [
        "factor",
        "usually_profit",
        "min_profit",
        "max_profit",
        "other_profit_limit",
    ]
    defaults = {p["key"]: p["default"] for p in meta["params"]}
    assert defaults == {
        "factor": 6.0,
        "usually_profit": 3.3,
        "min_profit": 0.8,
        "max_profit": 3.6,
        "other_profit_limit": 1.2,
    }
    assert [s["title"] for s in meta["series"]] == ["趋势看涨", "趋势看跌", "pS"]
    assert [s["visible"] for s in meta["series"]] == [True, True, False]
    assert [(f["a"], f["b"]) for f in meta["fills"]] == [("p1", "p3"), ("p2", "p3")]
    assert [e["kind"] for e in meta["events"]] == [
        "reversalUp",
        "reversalDown",
        "openLong",
        "openShort",
        "closeLong",
        "closeShort",
    ]
    # 生成的源码必须通过图表沙箱（含 META 校验与合成 bar 试跑）
    validation = validate_source(generated["sourceText"])
    assert validation["status"] == "OK", validation.get("error")


def test_129_bar_counterexample_matches_hand_written_port(generated: dict) -> None:
    bars = _bars(B_ROWS)
    hand = run_reference(bars, params=HAND_PARAMS)
    auto = run_session(generated["sourceText"], AUTO_PARAMS, bars)
    _assert_series_match(hand, auto)
    _assert_events_match(hand, auto)
    # 该样本的关键结论：10:25 开多、10:40 平多
    auto_events = [(e["kind"], e["anchorTime"]) for e in auto["events"]]
    assert ("openLong", "2026-01-01T10:25:00Z") in auto_events
    assert ("closeLong", "2026-01-01T10:40:00Z") in auto_events


def test_generated_dataset_matches_per_bar(generated: dict) -> None:
    rows = generate_dataset(240)
    bars = [
        {
            "openTime": row["openTime"],
            "closeTime": row["closeTime"],
            "open": row["open"],
            "high": row["high"],
            "low": row["low"],
            "close": row["close"],
            "volume": row["volume"],
        }
        for row in rows
    ]
    hand = run_reference(bars, params=HAND_PARAMS)
    auto = run_session(generated["sourceText"], AUTO_PARAMS, bars)
    _assert_series_match(hand, auto)
    _assert_events_match(hand, auto)

    hand_states: list[dict] = []
    state = None
    for i in range(len(bars)):
        window = bars[max(0, i - 120): i + 1]
        kwargs = {"params": HAND_PARAMS, "step_from": len(window) - 1}
        if state is not None:
            kwargs["start_state"] = state
            kwargs["consumed_count"] = i
        result = run_reference(window, **kwargs)
        state = result["state"]
        hand_states.append(state)
    auto_states = _capture_auto_states(generated["sourceText"], bars, AUTO_PARAMS)
    _assert_states_match(hand_states, auto_states)


@pytest.mark.parametrize(
    "source, needle",
    [
        ("//@version=5\nplot(close)\n", "strategy(...) header is required"),
        (
            '//@version=5\nstrategy("t")\nx = request.security("B","1",close)\nplot(close)\n',
            "request.security is outside the strategy subset",
        ),
        (
            '//@version=5\nstrategy("t")\nx = input.string("a","b")\nplot(close)\n',
            "input.string is outside the strategy subset",
        ),
        (
            '//@version=5\nstrategy("t")\nvar float a = na\ny = a[close]\nplot(close)\n',
            "dynamic history index on script variable 'a'",
        ),
    ],
)
def test_out_of_subset_is_rejected_with_a_reason(source: str, needle: str) -> None:
    result = transpile_strategy(source)
    assert result["status"] == "FAILED", result
    assert needle in result["error"], result["error"]
    assert "internal error" not in result["error"]


def test_rejects_non_v5_and_missing_plot() -> None:
    assert transpile_strategy("//@version=4\nstrategy('x')\nplot(close)\n")["status"] == "FAILED"
    no_plot = transpile_strategy('//@version=5\nstrategy("t")\nx = close\n')
    assert no_plot["status"] == "FAILED"
    assert "no plot() outputs found" in no_plot["error"]
