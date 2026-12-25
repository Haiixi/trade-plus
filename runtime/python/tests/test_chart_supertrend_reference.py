"""SuperTrend reference chart study: semantics tests, always through the host.

The crafted series in this file are hand-derived: the expected ATR values,
band pivots, flip bars and events below were computed from the Pine
semantics (see the reference module docstring) before being asserted here.
Crafted-state single-step cases build on a real state produced by one flat
bar, with selected keys overridden.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from tradepulse_runtime.chart_compute import run_isolated
from chart_testkit import (
    DEFAULT_SEED,
    cached_dataset,
    cached_states,
    capture_states,
    export_reference_run,
    generate_dataset,
    run_reference,
)


def reference_source() -> str:
    from tradepulse_runtime.chart_scripts import load_source

    return load_source("supertrend_special_patterns")


def _iso(i: int) -> str:
    start = datetime(2026, 3, 1, tzinfo=timezone.utc)
    return (start + timedelta(minutes=5 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bar(i, o, h, l, c, v=100.0):
    return {
        "openTime": _iso(i),
        "closeTime": _iso(i + 1),
        "open": repr(float(o)),
        "high": repr(float(h)),
        "low": repr(float(l)),
        "close": repr(float(c)),
        "volume": repr(float(v)),
    }


def _flat_bar(i):
    return _bar(i, 100.0, 100.2, 99.8, 100.0)


def peak_pattern_bars():
    """Gentle rise, blow-off spike at bar 21, five declining bars after it.

    At bar 26: high[5] (bar 21, 106.0) == highest(high, 15) and >
    highest(high, 5); direction stays 1 (the gentle rise never crosses the
    stale upper band), so sell_c fires exactly at bar 26.
    """
    bars = []
    for i in range(21):
        c = 100 + 0.1 * i
        bars.append(_bar(i, c - 0.05, c + 0.3, c - 0.3, c))
    bars.append(_bar(21, 102.1, 106.0, 101.7, 101.9, 500.0))
    for j in range(22, 27):
        c = 101.9 - 0.2 * (j - 21)
        bars.append(_bar(j, c + 0.05, c + 0.15, c - 0.3, c))
    return bars


def trough_pattern_bars():
    """Gentle rise, sharp rally (SuperTrend flips bullish), decline into a
    trough at bar 21 that undercuts every low of the trailing window, five
    rising bars after it. buy_c fires exactly at bar 26 with direction -1."""
    bars = []
    for i in range(10):
        c = 100 + 0.1 * i
        bars.append(_bar(i, c - 0.05, c + 0.3, c - 0.3, c))
    for i, c in zip(range(10, 15), (103.0, 106.0, 109.0, 112.0, 115.0)):
        bars.append(_bar(i, c - 3.0, c + 0.5, c - 0.5, c, 400.0))
    for i, c in zip(range(15, 22), (114.6, 113.4, 112.2, 111.0, 109.8, 108.6, 107.4)):
        bars.append(_bar(i, c + 1.2, c + 0.4, c - 0.5, c))
    for i, c in zip(range(22, 27), (107.8, 108.2, 108.6, 109.0, 109.4)):
        bars.append(_bar(i, c - 0.4, c + 0.3, c - 0.4, c))
    return bars


def flip_bars():
    """Flat, sharp rally (flip 1 -> -1 at bar 12), mild decline, crash
    (flip -1 -> 1 at bar 24, lower band jumps to raw at bar 25)."""
    bars = []
    for i in range(10):
        bars.append(_bar(i, 100.0, 100.5, 99.5, 100.0))
    for i, c in zip(range(10, 14), (102.5, 105.0, 107.5, 110.0)):
        bars.append(_bar(i, c - 2.5, c + 0.5, c - 0.5, c, 400.0))
    for i, c in zip(range(14, 17), (110.2, 110.4, 110.6)):
        bars.append(_bar(i, c - 0.2, c + 0.3, c - 0.3, c))
    for i, c in zip(range(17, 22), (110.0, 109.6, 109.2, 108.8, 108.4)):
        bars.append(_bar(i, c + 0.2, c + 0.3, c - 0.4, c))
    for i, c in zip(range(22, 28), (106.4, 104.2, 102.0, 99.8, 97.6, 95.4)):
        bars.append(_bar(i, c + 2.2, c + 0.3, c - 0.3, c, 300.0))
    return bars


def atr_hand_bars():
    """Twelve rising bars; bar 10 carries a wider wick so the Wilder
    recursion shows a non-trivial step. TRs are 4 except bar 10 (= 6)."""
    bars = []
    for i in range(12):
        c = 100 + 2 * i
        h = c + 4 if i == 10 else c + 2
        bars.append(_bar(i, c - 1, h, c - 2, c, 500.0))
    return bars


def crafted_state(**overrides):
    """A real post-bar state with selected keys overridden."""
    base = run_reference([_flat_bar(0)])["state"]
    assert base is not None
    base.update(overrides)
    return json.loads(json.dumps(base))


def _true_range(prev_bar, bar):
    pc = float(prev_bar["close"])
    h, l = float(bar["high"]), float(bar["low"])
    return max(h - l, abs(h - pc), abs(l - pc))


# ---------------------------------------------------------------------------
# ATR / bands / direction on a hand-derived series


def test_atr_wilder_recursion_hand_derived():
    bars = atr_hand_bars()
    states = capture_states(bars)
    assert all(s["atr"] is None for s in states[:9])
    # TRs: 4 on bars 0..8, bar 9 tr = 4 -> atr[9] = mean of ten 4s.
    assert states[9]["atr"] == pytest.approx(4.0)
    # bar 10 tr = 6 -> atr[10] = (6 + 9*4)/10.
    assert states[10]["atr"] == pytest.approx(4.2)
    # bar 11 tr = 4 -> atr[11] = (4 + 9*4.2)/10.
    assert states[11]["atr"] == pytest.approx((4 + 9 * 4.2) / 10)

    # Warmup bands: bar 0 has no close[1], so both final bands are the nz seed
    # 0.0. From bar 1 the close[1] > nz(0) disjunct selects the raw band, which
    # is na itself until ATR exists (upper na, lower kept at 0.0 because
    # close[1] < 0 never holds for positive prices).
    assert states[0]["lower_band"] == 0.0 and states[0]["upper_band"] == 0.0
    assert all(
        s["lower_band"] == 0.0 and s["upper_band"] is None for s in states[1:9]
    )
    assert states[9]["lower_band"] == pytest.approx(94.0)  # 118 - 6*4, raw > nz(0)
    assert states[9]["upper_band"] == pytest.approx(142.0)  # 118 + 6*4, close[1] > nz(0)
    # Bar 10: raw upper (121 + 6*4.2 = 146.2) is NOT below prev and close[1]
    # did not break above -> band stays stale at 142. Lower keeps the raw band
    # because raw > prev (pivot disjunct one).
    assert states[10]["upper_band"] == pytest.approx(142.0)
    assert states[10]["lower_band"] == pytest.approx(121 - 6 * 4.2)
    assert all(s["direction"] == 1 for s in states)

    result = run_reference(bars)
    bear = result["series"]["bear"]
    # Faithful quirk: the line is 0.0 on bar 0, na on warmup bars 1..8 (the
    # pivot rule selects the raw band, which is na), then real from bar 9.
    assert [p["v"] for p in bear[:9]] == ["0.0"] + [None] * 8
    assert all(p["v"] == "142.0" for p in bear[9:])
    assert all(p["segmentId"] == "bear-1" for p in bear if p["v"] is not None)
    assert all(p["segmentId"] is None for p in bear[1:9])
    assert all(p["v"] is None for p in result["series"]["bull"])


def test_band_pivot_rule_and_direction_flip():
    bars = flip_bars()
    states = capture_states(bars)
    result = run_reference(bars)

    directions = [s["direction"] for s in states]
    # buy (flip to bullish -1) exactly at bar 12; sell (flip to bearish 1) at bar 24.
    assert directions == [1] * 12 + [-1] * 12 + [1] * 4

    # Lower band pivot: rises with raw while raw > prev (bars 12..16)...
    lowers = [s["lower_band"] for s in states]
    assert all(lowers[i] < lowers[i + 1] for i in range(12, 16))
    # ...then goes stale when the source falls (identical value)...
    assert lowers[17] == lowers[23]
    # ...and jumps down to the raw band once close[1] breaks below prev.
    assert lowers[24] == lowers[23]  # flip bar itself keeps the stale band
    bar25 = bars[25]
    h, l = float(bar25["high"]), float(bar25["low"])
    pc = float(bars[24]["close"])
    tr25 = max(h - l, abs(h - pc), abs(l - pc))
    atr25 = (tr25 + 9 * states[24]["atr"]) / 10
    raw25 = (h + l) / 2 - 6.0 * atr25
    assert lowers[25] == pytest.approx(raw25)

    # Upper band pivot: stale during the gentle rise (neither disjunct)...
    uppers = [s["upper_band"] for s in states]
    assert uppers[9] == uppers[10] == uppers[11]
    # ...and ratchets down with raw while raw < prev during the crash.
    assert uppers[24] > uppers[25] > uppers[26] > uppers[27]

    # Incidental but deterministic: the rally opens a long, the flip to 1
    # (sell) closes it via the trend stop.
    events = [(e["kind"], e["anchorTime"]) for e in result["events"]]
    assert events == [
        ("reversalUp", _iso(14)),
        ("openLong", _iso(14)),
        ("closeLong", _iso(24)),
    ]


def test_line_segments_change_per_run():
    bars = flip_bars()
    result = run_reference(bars)
    bear = result["series"]["bear"]
    bull = result["series"]["bull"]

    def run_changes(points):
        return [
            (i, p["segmentId"])
            for i, p in enumerate(points)
            if i == 0 or points[i - 1]["segmentId"] != p["segmentId"]
        ]

    assert run_changes(bear) == [
        (0, "bear-1"),
        (1, None),  # warmup bars 1..8: selected upper band is na
        (9, "bear-1"),  # run counter does not advance across the na gap
        (12, None),
        (24, "bear-2"),
    ]
    assert run_changes(bull) == [(0, None), (12, "bull-1"), (24, None)]
    # None values exactly where the line is inactive.
    assert all(p["v"] is None for p in bear[12:24])
    assert all(p["v"] is None for p in bear[1:9])
    assert bear[0]["v"] is not None
    assert not any(p["v"] is None for p in bear[9:12])
    assert not any(p["v"] is None for p in bear[24:])
    assert all(p["v"] is None for p in bull[:12])
    assert all(p["v"] is None for p in bull[24:])
    assert not any(p["v"] is None for p in bull[12:24])


# ---------------------------------------------------------------------------
# Pattern confirmed at t for t-5; reversal + entry on the same bar


def test_high_pattern_emits_reversal_down_and_open_short_together():
    bars = peak_pattern_bars()
    states = capture_states(bars)
    assert all(s["direction"] == 1 for s in states)  # gentle rise never flips
    result = run_reference(bars)
    events = result["events"]
    assert [(e["kind"], e["anchorTime"], e["order"]) for e in events] == [
        ("reversalDown", _iso(26), 0),
        ("openShort", _iso(26), 1),
    ]
    # t-1 carries no marker; the pattern and the entry land on bar t together.
    assert all(e["anchorTime"] == _iso(26) for e in events)
    assert result["state"]["short_count"] == 1
    assert result["state"]["short_price"] == float(bars[26]["close"])
    assert not any(e["kind"] == "closeShort" for e in events)


def test_low_pattern_emits_reversal_up_and_open_long_together():
    bars = trough_pattern_bars()
    states = capture_states(bars)
    assert states[26]["direction"] == -1
    result = run_reference(bars)
    events = result["events"]
    assert [(e["kind"], e["anchorTime"], e["order"]) for e in events] == [
        ("reversalUp", _iso(26), 0),
        ("openLong", _iso(26), 1),
    ]
    assert result["state"]["long_count"] == 1
    assert result["state"]["long_price"] == float(bars[26]["close"])
    assert not any(e["kind"] == "closeLong" for e in events)


def test_open_long_and_open_short_never_share_a_bar():
    for bars in (peak_pattern_bars(), trough_pattern_bars(), flip_bars()):
        result = run_reference(bars)
        anchors = {}
        for e in result["events"]:
            anchors.setdefault(e["anchorTime"], set()).add(e["kind"])
        for kinds in anchors.values():
            assert not {"openLong", "openShort"} <= kinds


# ---------------------------------------------------------------------------
# Stop-profit targets on the entry bar (crafted state + one fed bar)


def _entry_window(bars):
    """Trailing 15-bar context plus the pattern bar (index 26) as fed bar."""
    return bars[11:27]


def test_short_stop_profit_is_entry_price_minus_3_6_percent():
    bars = peak_pattern_bars()
    window = _entry_window(bars)
    entry_close = float(window[-1]["close"])
    stops = []
    for atr in (1.0, 5.0):
        state = crafted_state(direction=1, atr=atr, upper_band=106.0, lower_band=94.0)
        result = run_reference(
            window, start_state=state, consumed_count=15, step_from=15
        )
        assert [(e["kind"], e["order"]) for e in result["events"]] == [
            ("reversalDown", 0),
            ("openShort", 1),
        ]
        st = result["state"]
        assert st["short_count"] == 1
        assert st["short_price"] == entry_close
        stops.append(st["short_stop_profit"])
    # Defaults: the min_profit floor (0.8%) is always above the max_profit cap
    # (3.6%) after the max(), so the stored target collapses to price * 0.964
    # regardless of ATR.
    for stop in stops:
        assert stop == pytest.approx(entry_close * 0.964, rel=1e-12)
    assert stops[0] == pytest.approx(stops[1], rel=1e-12)


def test_long_stop_profit_clamped_by_max_and_floored_by_min():
    bars = trough_pattern_bars()
    window = _entry_window(bars)
    entry_close = float(window[-1]["close"])
    tr = _true_range(window[-2], window[-1])
    min_profit = 0.8 * 0.01
    max_profit = 3.6 * 0.01

    # Large ATR: 3.3 * ATR exceeds 3.6% of price -> target capped at +3.6%.
    state = crafted_state(direction=-1, atr=2.0, upper_band=130.0, lower_band=94.0)
    result = run_reference(window, start_state=state, consumed_count=15, step_from=15)
    atr_now = (tr + 9 * 2.0) / 10
    expected = min(
        max(entry_close + 3.3 * atr_now, entry_close * (1 + min_profit)),
        entry_close * (1 + max_profit),
    )
    assert expected == pytest.approx(entry_close * (1 + max_profit), rel=1e-12)
    assert result["state"]["long_stop_profit"] == pytest.approx(expected, rel=1e-12)
    assert [(e["kind"], e["order"]) for e in result["events"]] == [
        ("reversalUp", 0),
        ("openLong", 1),
    ]

    # Tiny ATR: 3.3 * ATR is below the 0.8% floor -> target floored at +0.8%.
    state = crafted_state(direction=-1, atr=0.01, upper_band=130.0, lower_band=94.0)
    result = run_reference(window, start_state=state, consumed_count=15, step_from=15)
    atr_now = (tr + 9 * 0.01) / 10
    expected = min(
        max(entry_close + 3.3 * atr_now, entry_close * (1 + min_profit)),
        entry_close * (1 + max_profit),
    )
    assert expected == pytest.approx(entry_close * (1 + min_profit), rel=1e-12)
    assert result["state"]["long_stop_profit"] == pytest.approx(expected, rel=1e-12)


# ---------------------------------------------------------------------------
# TD setup / countdown (crafted-state single steps)


def _td_window(fed_bar):
    return [_flat_bar(i) for i in range(6)] + [fed_bar]


def _step_with_state(fed_bar, **overrides):
    state = crafted_state(**overrides)
    return run_reference(
        _td_window(fed_bar), start_state=state, consumed_count=6, step_from=6
    )


def test_td_setup_count_transitions():
    up = _bar(6, 100.4, 100.7, 100.1, 101.0)  # close > close[4] (= 100)
    same = _bar(6, 100.4, 100.7, 100.1, 100.0)  # close == close[4]
    down = _bar(6, 99.6, 99.9, 99.3, 99.0)  # close < close[4]

    assert _step_with_state(up, setup_count=3)["state"]["setup_count"] == 4
    assert _step_with_state(up, setup_count=-3)["state"]["setup_count"] == 1
    assert _step_with_state(same, setup_count=3)["state"]["setup_count"] == 0
    assert _step_with_state(same, setup_count=-3)["state"]["setup_count"] == 0
    assert _step_with_state(down, setup_count=-3)["state"]["setup_count"] == -4
    assert _step_with_state(down, setup_count=3)["state"]["setup_count"] == -1
    assert _step_with_state(down, setup_count=0)["state"]["setup_count"] == -1


def test_td_activation_at_nine_and_mirror():
    # Close below close[4] but above low[2], so activation (which happens
    # first within the bar) is not immediately followed by a countdown tick.
    down = _bar(6, 99.9, 100.1, 99.6, 99.9)
    result = _step_with_state(down, setup_count=-8)
    st = result["state"]
    assert st["setup_count"] == -9
    assert st["buy_cd_active"] is True
    assert st["buy_cd"] == 0
    assert st["sell_cd_active"] is False

    up = _bar(6, 100.4, 100.7, 100.1, 101.0)
    result = _step_with_state(up, setup_count=8)
    st = result["state"]
    assert st["setup_count"] == 9
    assert st["sell_cd_active"] is True
    assert st["buy_cd_active"] is False


def test_td_countdown_increments_and_deactivates_at_13():
    # buy countdown ticks while close <= low[2] (= 99.8 on flat bars).
    tick_down = _bar(6, 99.7, 99.9, 99.4, 99.5)
    result = _step_with_state(tick_down, buy_cd_active=True, buy_cd=5)
    st = result["state"]
    assert st["buy_cd"] == 6 and st["buy_cd_active"] is True

    no_tick = _bar(6, 100.4, 100.7, 100.1, 100.5)  # close > low[2]
    result = _step_with_state(no_tick, buy_cd_active=True, buy_cd=5)
    assert result["state"]["buy_cd"] == 5

    result = _step_with_state(tick_down, buy_cd_active=True, buy_cd=12)
    st = result["state"]
    assert st["buy_cd"] == 13 and st["buy_cd_active"] is False

    # Once at 13 the count is never reduced (buy_e stays true) ...
    result = _step_with_state(no_tick, buy_cd=13, buy_cd_active=False)
    st = result["state"]
    assert st["buy_cd"] == 13 and st["buy_cd_active"] is False

    # ... until the next -9 setup resets and re-arms it (no tick on that bar).
    result = _step_with_state(_bar(6, 99.9, 100.1, 99.6, 99.9), setup_count=-8, buy_cd=13)
    st = result["state"]
    assert st["setup_count"] == -9 and st["buy_cd"] == 0 and st["buy_cd_active"] is True

    # sell countdown ticks while close >= high[2] (= 100.2 on flat bars).
    tick_up = _bar(6, 100.5, 100.8, 100.2, 100.6)
    result = _step_with_state(tick_up, sell_cd_active=True, sell_cd=12)
    st = result["state"]
    assert st["sell_cd"] == 13 and st["sell_cd_active"] is False
    sell_no_tick = _bar(6, 100.0, 100.15, 99.85, 100.0)  # close < high[2]
    result = _step_with_state(sell_no_tick, sell_cd_active=True, sell_cd=7)
    assert result["state"]["sell_cd"] == 7


# ---------------------------------------------------------------------------
# TD sub-condition persistence: closeShort only when profit clears the limit


def test_short_close_requires_profit_over_limit_while_buy_e_stuck():
    # short_stop_three = (buy_d or buy_e) and short_profit > 1.2. With the buy
    # countdown stuck at 13 (buy_e permanently true) a short position must NOT
    # close while profit <= 1.2, and MUST close on the first bar whose profit
    # clears 1.2 -- without any reset of the count.
    context = [_flat_bar(i) for i in range(6)]
    fed_under = _bar(7, 99.6, 99.7, 99.4, 99.5)  # profit +0.5
    fed_over = _bar(8, 98.6, 98.7, 98.4, 98.5)  # profit +1.5

    state = crafted_state(direction=1, atr=1.0, upper_band=106.0, lower_band=94.0)
    state["short_count"] = 1
    state["short_price"] = 100.0
    state["buy_cd"] = 13
    state["buy_cd_active"] = False
    current = json.loads(json.dumps(state))

    # Three bars with profit below the limit: no closeShort, count still 13.
    events = []
    for i in range(3):
        window = context[-5:] + [fed_under]
        result = run_reference(
            window, start_state=current, consumed_count=7 + i, step_from=5
        )
        current = result["state"]
        events.extend(result["events"])
        assert current["short_count"] == 1
        assert current["buy_cd"] == 13
        assert current["short_profit"] == pytest.approx(0.5, rel=1e-12)
    assert events == []

    # First bar with profit > 1.2 closes the short; buy_cd is still 13.
    window = context[-5:] + [fed_over]
    result = run_reference(
        window, start_state=current, consumed_count=10, step_from=5
    )
    kinds = [e["kind"] for e in result["events"]]
    assert kinds == ["closeShort"]
    st = result["state"]
    assert st["short_count"] == 0
    assert st["short_price"] is None
    assert st["short_profit"] == 0.0
    assert st["short_stop_profit"] is None
    assert st["buy_cd"] == 13  # no reset


# ---------------------------------------------------------------------------
# Each stop reason for long and for short (crafted state + one bar)


def _stop_case(state_overrides, fed_bar, expected_kind, side):
    state = crafted_state(**state_overrides)
    result = run_reference(
        _td_window(fed_bar), start_state=state, consumed_count=6, step_from=6
    )
    kinds = [e["kind"] for e in result["events"]]
    assert kinds == [expected_kind]
    st = result["state"]
    if side == "long":
        assert st["long_count"] == 0 and st["long_price"] is None
        assert st["long_profit"] == 0.0 and st["long_stop_profit"] is None
        assert st["short_count"] == state_overrides.get("short_count", 0)
    else:
        assert st["short_count"] == 0 and st["short_price"] is None
        assert st["short_profit"] == 0.0 and st["short_stop_profit"] is None
        assert st["long_count"] == state_overrides.get("long_count", 0)
    return result


def test_long_stop_reasons():
    # 1: trend flip (sell) while long. The context keeps close[1] above the
    # stale lower band so the band does not jump before the flip.
    window = [_bar(i, 105.6, 105.9, 105.4, 105.8) for i in range(6)] + [
        _bar(6, 100.4, 100.6, 99.9, 100.0)
    ]
    state = crafted_state(
        direction=-1, atr=1.0, lower_band=105.0, upper_band=112.0,
        long_count=1, long_price=100.0,
    )
    result = run_reference(window, start_state=state, consumed_count=6, step_from=6)
    assert [e["kind"] for e in result["events"]] == ["closeLong"]
    st = result["state"]
    assert st["long_count"] == 0 and st["long_price"] is None
    assert st["direction"] == 1  # sell fired

    # 2: close above the stop-profit target.
    _stop_case(
        dict(direction=1, atr=1.0, upper_band=110.0, lower_band=90.0,
             long_count=1, long_price=100.0, long_stop_profit=101.0),
        _bar(6, 101.2, 101.6, 100.9, 101.5), "closeLong", "long",
    )

    # 3: sell_e (stuck sell countdown) with profit above 1.2.
    _stop_case(
        dict(direction=1, atr=1.0, upper_band=110.0, lower_band=90.0,
             long_count=1, long_price=100.0, sell_cd=13),
        _bar(6, 101.4, 101.7, 101.1, 102.0), "closeLong", "long",
    )

    # 4: long upper wick (sell_f).
    _stop_case(
        dict(direction=1, atr=1.0, upper_band=110.0, lower_band=90.0,
             long_count=1, long_price=100.0),
        _bar(6, 100.0, 102.5, 99.9, 100.2), "closeLong", "long",
    )


def test_short_stop_reasons():
    # 1: trend flip (buy) while short. The context keeps close[1] below the
    # stale upper band so the band does not jump before the flip.
    window = [_bar(i, 104.2, 104.4, 104.0, 104.2) for i in range(6)] + [
        _bar(6, 109.4, 110.2, 109.2, 110.0)
    ]
    state = crafted_state(
        direction=1, atr=1.0, upper_band=105.0, lower_band=95.0,
        short_count=1, short_price=110.0,
    )
    result = run_reference(window, start_state=state, consumed_count=6, step_from=6)
    assert [e["kind"] for e in result["events"]] == ["closeShort"]
    st = result["state"]
    assert st["short_count"] == 0 and st["short_price"] is None
    assert st["direction"] == -1  # buy fired

    # 2: close below the stop-profit target.
    _stop_case(
        dict(direction=1, atr=1.0, upper_band=110.0, lower_band=90.0,
             short_count=1, short_price=110.0, short_stop_profit=105.0),
        _bar(6, 104.2, 104.4, 104.0, 104.0), "closeShort", "short",
    )

    # 3: buy_e (stuck buy countdown) with profit above 1.2.
    _stop_case(
        dict(direction=1, atr=1.0, upper_band=110.0, lower_band=90.0,
             short_count=1, short_price=110.0, buy_cd=13),
        _bar(6, 104.2, 104.4, 104.0, 104.0), "closeShort", "short",
    )

    # 4: long lower wick (buy_f).
    _stop_case(
        dict(direction=1, atr=1.0, upper_band=110.0, lower_band=90.0,
             short_count=1, short_price=110.0),
        _bar(6, 104.0, 104.2, 101.5, 103.8), "closeShort", "short",
    )


def test_both_sides_close_on_one_bar_in_source_order():
    fed = _bar(6, 102.8, 103.2, 102.7, 103.0)
    result = _step_with_state(
        fed,
        direction=1, atr=1.0, upper_band=110.0, lower_band=90.0,
        long_count=1, long_price=100.0, long_stop_profit=101.0,
        short_count=1, short_price=110.0, short_stop_profit=105.64,
    )
    events = result["events"]
    assert [(e["kind"], e["order"], e["id"]) for e in events] == [
        ("closeLong", 0, f"closeLong@{_iso(6)}"),
        ("closeShort", 1, f"closeShort@{_iso(6)}"),
    ]
    st = result["state"]
    assert st["long_count"] == 0 and st["short_count"] == 0


# ---------------------------------------------------------------------------
# Whole run vs bar-by-bar vs subprocess-per-bar equality


def _per_bar_windows(bars, start_index):
    for i in range(start_index, len(bars)):
        yield i, bars[max(0, i - 120): i + 1]


def _run_path_inproc(bars, start_index=0, checkpoint=None):
    state = checkpoint
    series = {}
    events = []
    for i, window in _per_bar_windows(bars, start_index):
        if state is None:
            result = run_reference(window)
        else:
            result = run_reference(
                window, start_state=state, consumed_count=i, step_from=len(window) - 1
            )
        state = result["state"]
        for sid, points in result["series"].items():
            series.setdefault(sid, []).extend(points)
        events.extend(result["events"])
    return state, series, events


def _run_path_isolated(bars, start_index=0, checkpoint=None):
    state = checkpoint
    series = {}
    events = []
    source = reference_source()
    for i, window in _per_bar_windows(bars, start_index):
        resuming = state is not None
        request = {
            "mode": "compute",
            "sourceText": source,
            "params": None,
            "startState": state,
            "consumedCount": i if resuming else 0,
            "stepFrom": len(window) - 1 if resuming else 0,
            "bars": window,
        }
        result = run_isolated(request, timeout=60.0)
        state = result["state"]
        for sid, points in result["series"].items():
            series.setdefault(sid, []).extend(points)
        events.extend(result["events"])
    return state, series, events


def _event_keys(events):
    return [
        (e["id"], e["kind"], e["order"], e["anchorTime"], e["observedAt"])
        for e in events
    ]


def test_whole_run_equals_incremental_equals_subprocess_per_bar():
    # (a) one batch over all bars; (b) batch over the first 400 bars, then a
    # fully in-process incremental path of one bar each with a 120-bar
    # trailing context; (c) a subprocess-per-bar walk (`run_isolated`, one
    # process per bar) over the LAST 150 bars from an in-process checkpoint at
    # bar 1350, ending at the same endpoint as the batch. All must agree on
    # the endpoint: every series value including None positions and segment
    # ids, and every event id/kind/order/anchorTime/observedAt.
    bars = generate_dataset(1500, seed=DEFAULT_SEED)

    whole = run_reference(bars)

    head = run_reference(bars[:400])
    checkpoint = json.loads(json.dumps(head["state"]))

    inc_state, inc_series, inc_events = _run_path_inproc(bars, 400, checkpoint)
    assert inc_state == whole["state"]
    for sid in whole["series"]:
        assert inc_series[sid] == whole["series"][sid][400:], sid
    assert _event_keys(head["events"] + inc_events) == _event_keys(whole["events"])

    tail_head = run_reference(bars[:1350])
    tail_checkpoint = json.loads(json.dumps(tail_head["state"]))
    iso_state, iso_series, iso_events = _run_path_isolated(
        bars, 1350, tail_checkpoint
    )
    assert iso_state == whole["state"]
    for sid in whole["series"]:
        assert iso_series[sid] == whole["series"][sid][1350:], sid
    assert _event_keys(tail_head["events"] + iso_events) == _event_keys(whole["events"])


def test_subprocess_walk_from_scratch_matches_batch():
    # The subprocess path starts from bar 0 with no checkpoint (fresh init
    # inside each worker) and resumes bar by bar; the first 120 bars prove
    # both. Long-horizon subprocess equality is covered by the 150-bar
    # checkpointed tail walk at bar 1350 in
    # test_whole_run_equals_incremental_equals_subprocess_per_bar.
    bars = generate_dataset(120, seed=DEFAULT_SEED)
    whole = run_reference(bars)
    iso_state, iso_series, iso_events = _run_path_isolated(bars)
    assert iso_state == whole["state"]
    for sid in whole["series"]:
        assert iso_series[sid] == whole["series"][sid], sid
    assert _event_keys(iso_events) == _event_keys(whole["events"])


# ---------------------------------------------------------------------------
# Coverage of the fixed dataset


def test_fixed_dataset_coverage():
    bars = cached_dataset(1500)
    result = run_reference(bars)
    counts = {}
    for e in result["events"]:
        counts[e["kind"]] = counts.get(e["kind"], 0) + 1
    assert counts.get("reversalUp", 0) >= 2
    assert counts.get("reversalDown", 0) >= 2
    for kind in ("reversalUp", "reversalDown", "openLong", "openShort", "closeLong", "closeShort"):
        assert counts.get(kind, 0) >= 1, kind

    # openLong and openShort never share a bar; an entry bar never closes the
    # same side.
    per_bar = {}
    for e in result["events"]:
        per_bar.setdefault(e["anchorTime"], set()).add(e["kind"])
    for kinds in per_bar.values():
        assert not {"openLong", "openShort"} <= kinds
        assert not {"openLong", "closeLong"} <= kinds
        assert not {"openShort", "closeShort"} <= kinds


def test_fixed_dataset_td_and_wave_internals():
    states = cached_states(1500)

    def buy_e(s):
        return s["setup_count"] == -9 or s["buy_cd"] == 13

    def sell_e(s):
        return s["setup_count"] == 9 or s["sell_cd"] == 13

    def longest(pred):
        best = cur = 0
        for s in states:
            cur = cur + 1 if pred(s) else 0
            best = max(best, cur)
        return best

    buy_run = longest(buy_e)
    sell_run = longest(sell_e)
    # The countdown is never reset after reaching 13, so buy_e/sell_e stay
    # true far beyond 13 bars (known source behaviour).
    assert buy_run > 20, buy_run
    assert sell_run > 20, sell_run

    # Wave signal: the signal[1..4] guard blocks re-arming within 4 bars.
    ones = [i for i, s in enumerate(states) if s["signal_hist"] and s["signal_hist"][-1] == 1]
    minus_ones = [i for i, s in enumerate(states) if s["signal_hist"] and s["signal_hist"][-1] == -1]
    assert len(ones) >= 3 and len(minus_ones) >= 3
    for seq in (ones, minus_ones):
        for a, b in zip(seq, seq[1:]):
            assert b - a >= 5


def test_first_atr_index_on_dataset():
    states = cached_states(1500)
    first = next(i for i, s in enumerate(states) if s["atr"] is not None)
    assert first == 9  # ATR(10): None through bar 8, first value at bar 9


def test_export_reference_run(tmp_path):
    bars = generate_dataset(200)
    csv_path, summary_path = export_reference_run(bars, tmp_path)
    lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 201  # header + 200 bars
    header = lines[0].split(",")
    assert header[:7] == ["openTime", "open", "high", "low", "close", "volume", "atr"]
    assert "setupCount" in header and "events" in header
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["firstAtrIndex"] == 9
    assert summary["firstBar"] == bars[0]["openTime"]
    assert summary["lastBar"] == bars[-1]["openTime"]
    assert summary["longestBuyERun"] >= 1
    assert isinstance(summary["eventCounts"], dict)


def test_params_change_band_width():
    bars = generate_dataset(80)
    tight = run_reference(bars, params={"factor": 2.0})
    wide = run_reference(bars, params={"factor": 6.0})
    tight_values = [p["v"] for p in tight["series"]["bull"] if p["v"] is not None]
    wide_values = [p["v"] for p in wide["series"]["bull"] if p["v"] is not None]
    assert tight_values and wide_values and tight_values != wide_values
