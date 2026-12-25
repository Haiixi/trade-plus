"""Counterexamples for the two R1 per-bar computation defects, via the host.

Covers the review's independently hand-derived expectations:

- Warmup (defect 2): with default params and ten identical bars
  (100, 101, 99, 100, 100) the upper band is ``[0, na x8, 112]`` -- the
  pivot rule selects the raw band (itself na) whenever ``close[1]`` is
  beyond the nz'd 0.0 seed, instead of collapsing the whole warmup to 0.0.
- Wave end detection (defect 1): Pine ``newHighEnd`` / ``newLowEnd`` read
  the previous bar's *raw* ``newHigh`` / ``newLow`` booleans. On the 129-bar
  factor=0.5 counterexample the last bar must fire the wave signal (sell_d /
  buy_d) and close the position opened at 10:25 UTC. The mirrored short-side
  dataset exercises the symmetric ``newLow[1]`` branch.
- Missing values and recovery: fewer than 10 bars, checkpoint resume inside
  the warmup, and checkpoints saved before the ``prev_new_high`` /
  ``prev_new_low`` state keys existed (resumed as False, no exception).

Every expectation below was derived from the Pine source first (see
docs/references/strategy/超级趋势特殊形态策略.txt lines 20-31 and 52-75),
then asserted; float tolerance 1e-9. Everything runs through the host.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from chart_testkit import make_bar, run_reference, capture_states

# approx(..., rel=1e-12, abs=1e-9): the review's stated 1e-9 tolerance.
APPROX = dict(rel=1e-12, abs=1e-9)

B_PARAMS = {"factor": 0.5}

# (open, high, low, close, volume): 120 flat bars, then the nine review bars.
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
B_OHLCV = [(100.0, 100.3, 99.7, 100.0, 100.0)] * 120 + B_TAIL

# Hand-derived per-bar expectations. One row per bar range:
# (first_bar, last_bar, atr, lowerBand, upperBand, direction).
B_ROWS = [
    (0, 0, None, 0.0, 0.0, 1),
    (1, 8, None, 0.0, None, 1),
    (9, 119, 0.6, 99.7, 100.3, 1),
    (120, 120, 0.7, 99.7, 99.65, -1),
    (121, 121, 0.72, 99.99, 100.71, -1),
    (122, 122, 0.698, 100.301, 100.71, -1),
    (123, 123, 0.6782, 100.3109, 100.9891, -1),
    (124, 124, 0.66038, 100.31981, 100.98019, -1),
    (125, 125, 0.644342, 100.327829, 100.972171, -1),
    (126, 126, 0.6999078, 100.8500461, 100.972171, -1),
    (127, 127, 0.75991702, 101.87004149, 102.62995851, -1),
    (128, 128, 0.778925318, 101.985537341, 102.764462659, -1),
]

# Mirror image of B: p' = 200 - p (O' = 200-O, H' = 200-L, L' = 200-H,
# C' = 200-C, volume unchanged). ATR is identical; bands swap and mirror.
# Warmup direction is forced to 1 and the price then falls, so the whole run
# stays direction == 1 (the short-side mirror of B's long scenario).
C_ROWS = [
    (0, 0, None, 0.0, 0.0, 1),
    (1, 8, None, 0.0, None, 1),
    (9, 119, 0.6, 99.7, 100.3, 1),
    (120, 120, 0.7, 100.35, 100.3, 1),
    (121, 121, 0.72, 99.29, 100.01, 1),
    (122, 122, 0.698, 99.29, 99.699, 1),
    (123, 123, 0.6782, 99.0109, 99.6891, 1),
    (124, 124, 0.66038, 99.01981, 99.68019, 1),
    (125, 125, 0.644342, 99.027829, 99.672171, 1),
    (126, 126, 0.6999078, 99.027829, 99.1499539, 1),
    (127, 127, 0.75991702, 97.37004149, 98.12995851, 1),
    (128, 128, 0.778925318, 97.235537341, 98.014462659, 1),
]

B_EVENTS = [
    ("reversalUp", 125, 0),
    ("openLong", 125, 1),
    ("closeLong", 128, 0),
]

C_EVENTS = [
    ("reversalDown", 125, 0),
    ("openShort", 125, 1),
    ("closeShort", 128, 0),
]


def _iso(i: int) -> str:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return (start + timedelta(minutes=5 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bar(i, o, h, l, c, v=100.0):
    return make_bar(_iso(i), o, h, l, c, v)


def warmup_bars(count: int = 10):
    """Scenario A input: identical OHLCV = (100, 101, 99, 100, 100)."""
    return [_bar(i, 100.0, 101.0, 99.0, 100.0, 100.0) for i in range(count)]


def b_bars():
    return [_bar(i, o, h, l, c, v) for i, (o, h, l, c, v) in enumerate(B_OHLCV)]


def c_bars():
    return [
        _bar(i, 200.0 - o, 200.0 - l, 200.0 - h, 200.0 - c, v)
        for i, (o, h, l, c, v) in enumerate(B_OHLCV)
    ]


def _assert_rows(rows, states):
    """Assert the hand-derived (atr, lower, upper, direction) table per bar."""
    seen = 0
    for first, last, atr, lower, upper, direction in rows:
        for i in range(first, last + 1):
            s = states[i]
            if atr is None:
                assert s["atr"] is None, (i, "atr", s["atr"])
            else:
                assert s["atr"] == pytest.approx(atr, **APPROX), (i, "atr")
            assert s["lower_band"] == pytest.approx(lower, **APPROX), (i, "lower")
            if upper is None:
                assert s["upper_band"] is None, (i, "upper", s["upper_band"])
            else:
                assert s["upper_band"] == pytest.approx(upper, **APPROX), (i, "upper")
            assert s["direction"] == direction, (i, "direction")
            seen += 1
    assert seen == len(states)


# ---------------------------------------------------------------------------
# A: warmup upper band is na, not zero (defect 2)


def test_warmup_upper_band_is_na_not_zero():
    bars = warmup_bars(10)
    states = capture_states(bars)
    assert [s["upper_band"] for s in states] == [0.0] + [None] * 8 + [112.0]
    assert [s["lower_band"] for s in states] == [0.0] * 9 + [88.0]
    assert all(s["direction"] == 1 for s in states)
    assert states[9]["atr"] == pytest.approx(2.0, **APPROX)

    result = run_reference(bars)
    bear = result["series"]["bear"]
    assert [p["v"] for p in bear] == ["0.0"] + [None] * 8 + ["112.0"]
    assert all(p["v"] is None for p in result["series"]["bull"])
    assert [p["v"] for p in result["series"]["hl2"]] == ["100.0"] * 10


def test_fewer_than_ten_bars_stay_in_warmup():
    bars = warmup_bars(3)
    states = capture_states(bars)
    assert [s["upper_band"] for s in states] == [0.0, None, None]
    assert [s["lower_band"] for s in states] == [0.0, 0.0, 0.0]
    assert all(s["direction"] == 1 for s in states)
    result = run_reference(bars)
    assert [p["v"] for p in result["series"]["bear"]] == ["0.0", None, None]
    assert result["events"] == []


# ---------------------------------------------------------------------------
# Checkpoint resume inside the warmup


def test_checkpoint_resume_during_warmup_matches_batch():
    bars = warmup_bars(10)
    whole = run_reference(bars)
    head = run_reference(bars[:3])
    checkpoint = json.loads(json.dumps(head["state"]))

    # One resume call folding bars 3..9; the head bars come from the checkpoint
    # run itself.
    resumed = run_reference(
        bars, start_state=checkpoint, consumed_count=3, step_from=3
    )
    assert resumed["state"] == whole["state"]
    for sid in whole["series"]:
        assert head["series"][sid] == whole["series"][sid][:3], sid
        assert resumed["series"][sid] == whole["series"][sid][3:], sid
    assert head["events"] + resumed["events"] == whole["events"]

    # Same via a one-bar-at-a-time walk from the same checkpoint.
    state = checkpoint
    series: dict[str, list] = {}
    events: list = []
    for i in range(3, 10):
        window = bars[max(0, i - 120): i + 1]
        result = run_reference(
            window,
            start_state=state,
            consumed_count=i,
            step_from=len(window) - 1,
        )
        state = result["state"]
        for sid, points in result["series"].items():
            series.setdefault(sid, []).extend(points)
        events.extend(result["events"])
    assert state == whole["state"]
    for sid in whole["series"]:
        assert series[sid] == whole["series"][sid][3:], sid
    assert events == whole["events"][len(head["events"]):]


def test_checkpoint_without_new_extreme_keys_resumes_as_false():
    # A checkpoint saved before prev_new_high / prev_new_low existed must
    # resume without raising, treating the missing booleans as False and
    # identically to a state where they are explicitly False.
    bars = b_bars()
    states = capture_states(bars[:128], params=B_PARAMS)
    checkpoint = json.loads(json.dumps(states[-1]))
    assert checkpoint["prev_new_high"] is True  # bar 127: 50-bar high
    assert checkpoint["prev_new_low"] is False
    legacy = {
        k: v for k, v in checkpoint.items()
        if k not in ("prev_new_high", "prev_new_low")
    }
    filled = dict(checkpoint, prev_new_high=False, prev_new_low=False)

    window = bars[8:129]  # trailing 120-bar context + bar 128
    r_legacy = run_reference(window, start_state=legacy, consumed_count=128, step_from=120)
    r_filled = run_reference(window, start_state=filled, consumed_count=128, step_from=120)
    assert r_legacy["state"] == r_filled["state"]
    assert r_legacy["state"]["prev_new_high"] is False  # bar 128 high 102.85
    assert r_legacy["state"]["prev_new_low"] is False
    assert r_legacy["events"] == r_filled["events"]
    for sid in r_legacy["series"]:
        assert r_legacy["series"][sid] == r_filled["series"][sid], sid


# ---------------------------------------------------------------------------
# B: 129-bar long-side counterexample (defect 1)


def test_b_counterexample_per_bar_table():
    states = capture_states(b_bars(), params=B_PARAMS)
    assert len(states) == 129
    _assert_rows(B_ROWS, states)


def test_b_counterexample_events_and_position():
    bars = b_bars()
    result = run_reference(bars, params=B_PARAMS)
    events = [(e["kind"], e["anchorTime"], e["order"]) for e in result["events"]]
    assert events == [(kind, _iso(i), order) for kind, i, order in B_EVENTS]
    # Nothing else fires anywhere in the run.
    assert len(result["events"]) == 3

    states = capture_states(bars, params=B_PARAMS)
    st125 = states[125]
    assert st125["long_count"] == 1
    assert st125["long_price"] == pytest.approx(100.7, **APPROX)
    assert st125["long_stop_profit"] == pytest.approx(102.8263286, **APPROX)
    # The wave signal on the last bar: sell_d drives long_stop_three.
    assert states[128]["signal_hist"][-1] == -1
    # Held through bars 126..127 (profit 0.99% < the 1.2 limit), closed on 128.
    assert all(states[i]["long_count"] == 1 for i in (126, 127))
    final = result["state"]
    assert final["long_count"] == 0
    assert final["long_price"] is None
    assert final["long_profit"] == 0.0
    assert final["long_stop_profit"] is None
    # long_stop_two must NOT be the closer: 102.35 < 102.8263286.
    assert 102.35 < 102.8263286
    assert final["short_count"] == 0


def test_b_counterexample_series():
    bars = b_bars()
    result = run_reference(bars, params=B_PARAMS)
    bull = {p["t"]: p["v"] for p in result["series"]["bull"]}
    bear = {p["t"]: p["v"] for p in result["series"]["bear"]}
    lower_by_bar = {}
    for first, last, _atr, lower, _upper, direction in B_ROWS:
        if direction == -1:
            for i in range(first, last + 1):
                lower_by_bar[i] = lower
    for i in range(129):
        t = _iso(i)
        # bull = lowerBand while direction == -1 (bars 120..128), else na
        # (point values arrive as repr() strings from the host).
        if 120 <= i <= 128:
            assert float(bull[t]) == pytest.approx(lower_by_bar[i], **APPROX), (i, "bull")
        else:
            assert bull[t] is None, (i, "bull")
        # bear = upperBand while direction == 1.
        if i == 0:
            assert float(bear[t]) == pytest.approx(0.0, **APPROX), (i, "bear")
        elif 1 <= i <= 8 or i >= 120:
            assert bear[t] is None, (i, "bear")
        else:
            assert float(bear[t]) == pytest.approx(100.3, **APPROX), (i, "bear")


# ---------------------------------------------------------------------------
# C: mirrored short-side counterexample (symmetric newLow[1] branch)


def test_c_mirror_per_bar_table():
    states = capture_states(c_bars(), params=B_PARAMS)
    assert len(states) == 129
    _assert_rows(C_ROWS, states)


def test_c_mirror_events_and_position():
    bars = c_bars()
    result = run_reference(bars, params=B_PARAMS)
    events = [(e["kind"], e["anchorTime"], e["order"]) for e in result["events"]]
    assert events == [(kind, _iso(i), order) for kind, i, order in C_EVENTS]
    assert len(result["events"]) == 3

    states = capture_states(bars, params=B_PARAMS)
    st125 = states[125]
    assert st125["short_count"] == 1
    assert st125["short_price"] == pytest.approx(99.3, **APPROX)
    assert st125["short_stop_profit"] == pytest.approx(95.7252, **APPROX)
    assert states[128]["signal_hist"][-1] == 1
    # Held through 126 (profit (1 - 98.3/99.3)*100 ~ 1.007% < 1.2) and 127
    # (volume too low to signal), closed on 128.
    assert states[126]["short_profit"] == pytest.approx(100.0 * (99.3 - 98.3) / 99.3, **APPROX)
    assert all(states[i]["short_count"] == 1 for i in (126, 127))
    final = result["state"]
    assert final["short_count"] == 0
    assert final["short_price"] is None
    assert final["short_profit"] == 0.0
    assert final["short_stop_profit"] is None
    assert final["long_count"] == 0
    assert all(s["direction"] == 1 for s in states)


# ---------------------------------------------------------------------------
# D: strict profit threshold (review E3)
#
# The Pine source writes ``long_profit > other_profit_limit`` with
# ``long_profit = (close / long_price - 1) * 100``. In float64 that expression
# returns 1.200000000000001 when the decimal profit is exactly 1.2%, so the
# comment "strictly more than 1.2%" (平仓需严格超过) closed one bar early. The
# expectations below are derived independently with Decimal, then asserted
# through the host: only a decimal profit strictly above the limit closes.


def _dec_profit_long(close: str, entry: str) -> Decimal:
    return (Decimal(close) / Decimal(entry) - 1) * 100


def _dec_profit_short(close: str, entry: str) -> Decimal:
    return (1 - Decimal(close) / Decimal(entry)) * 100


def _tail_with_last_close(close: float) -> list[dict[str, str]]:
    rows = [*B_OHLCV[:-1], (*B_OHLCV[-1][:3], close, B_OHLCV[-1][4])]
    return [_bar(i, o, h, lo, c, v) for i, (o, h, lo, c, v) in enumerate(rows)]


# factor=0.6 is the review's replay setting: the entry at bar 125 is 100.7.
D_PARAMS = {"factor": 0.6}
REVIEW_CLOSES = (101.9083, 101.9084, 101.9085)


def test_long_profit_threshold_is_strict_on_review_three_point_replay():
    def position_series(bars) -> list[int]:
        """long_count after bars 126, 127, 128 (batch prefixes, one call each)."""
        return [
            run_reference(bars[:n], params=D_PARAMS)["state"]["long_count"]
            for n in (127, 128, 129)
        ]

    runs = {}
    for close in REVIEW_CLOSES:
        bars = _tail_with_last_close(close)
        runs[close] = (position_series(bars), run_reference(bars, params=D_PARAMS))

    # Entry price / bar are the review's: 10:25 at 100.7, so the last close
    # 101.9084 is exactly +1.2%.
    entry = run_reference(_tail_with_last_close(REVIEW_CLOSES[0])[:126], params=D_PARAMS)["state"]
    assert entry["long_price"] == pytest.approx(100.7, **APPROX)
    assert entry["long_count"] == 1

    # Independent decimal expectation: only 101.9085 exceeds 1.2% strictly.
    # The middle close is exactly +1.2% in decimal, while the float expression
    # the script used to compare with overshoots it — that is the defect.
    assert _dec_profit_long("101.9083", "100.7") < Decimal("1.2")
    assert _dec_profit_long("101.9084", "100.7") == Decimal("1.2")
    assert _dec_profit_long("101.9085", "100.7") > Decimal("1.2")
    assert (101.9084 / 100.7 - 1) * 100 > 1.2
    expected_hold = [
        _dec_profit_long(str(c), "100.7") > Decimal("1.2") for c in REVIEW_CLOSES
    ]
    assert expected_hold == [False, False, True]

    # Held through 126/127 in every variant; the last bar is the review's
    # expected [1, 1, 0] and the previous implementation's wrong [1, 0, 0].
    for close in REVIEW_CLOSES:
        assert runs[close][0][:2] == [1, 1], close
    assert [runs[c][0][2] for c in REVIEW_CLOSES] == [1, 1, 0]
    # No closeLong event for the two held variants; exactly one for 101.9085.
    for close, want_close in zip(REVIEW_CLOSES, (False, False, True)):
        _positions, result = runs[close]
        closed = [(e["kind"], e["anchorTime"]) for e in result["events"]
                  if e["kind"] == "closeLong"]
        assert closed == ([("closeLong", _iso(128))] if want_close else []), close


def test_short_profit_threshold_is_strict_on_synthetic_state():
    # Entry 100; (1 - close/100)*100 is exactly 1.2% at 98.8.
    expected = {c: _dec_profit_short(c, "100") for c in ("98.8001", "98.8", "98.7999")}
    assert expected["98.8001"] == Decimal("1.1999")
    assert expected["98.8"] == Decimal("1.2")
    assert expected["98.7999"] == Decimal("1.2001")
    assert [expected[c] > Decimal("1.2") for c in ("98.8001", "98.8", "98.7999")] == [
        False, False, True,
    ]
    for close, want_closed in zip((98.8001, 98.8, 98.7999), (False, False, True)):
        state = _synthetic_state(short_count=1, short_price=100.0)
        result = _resume_synthetic(state, close)
        assert result["state"]["short_count"] == (0 if want_closed else 1), close
        closed = [e["kind"] for e in result["events"] if e["kind"] == "closeShort"]
        assert closed == (["closeShort"] if want_closed else []), close


def test_long_profit_threshold_is_strict_on_synthetic_state():
    # Mirror of the short case: entry 100, long profit 1.2% exactly at 101.2.
    expected = {c: _dec_profit_long(c, "100") for c in ("101.1999", "101.2", "101.2001")}
    assert expected["101.1999"] == Decimal("1.1999")
    assert expected["101.2"] == Decimal("1.2")
    assert expected["101.2001"] == Decimal("1.2001")
    for close, want_closed in zip((101.1999, 101.2, 101.2001), (False, False, True)):
        state = _synthetic_state(long_count=1, long_price=100.0)
        result = _resume_synthetic(state, close)
        assert result["state"]["long_count"] == (0 if want_closed else 1), close
        closed = [e["kind"] for e in result["events"] if e["kind"] == "closeLong"]
        assert closed == (["closeLong"] if want_closed else []), close


def _synthetic_state(**overrides) -> dict:
    """One open position, no other stop armed, and a live TD countdown flag.

    ``sell_cd == 13`` (long case) / ``buy_cd == 13`` (short case) keeps
    ``sell_e`` / ``buy_e`` true, so ``*_stop_three`` is the only stop that can
    fire; ``long_stop_profit`` / ``short_stop_profit`` are na and the flat bar
    has no wick, so the other three stops stay false.
    """
    state = {
        "atr": 0.5,
        "tr_seed": [],
        "lower_band": 90.0,
        "upper_band": 110.0,
        "direction": -1,
        "bull_run": 1,
        "bear_run": 0,
        "hl2_run": 1,
        "signal_hist": [0, 0, 0, 0],
        "new_high_end_hist": [False, False, False, False],
        "new_low_end_hist": [False, False, False, False],
        "prev_new_high": False,
        "prev_new_low": False,
        "setup_count": 0,
        "buy_cd": 0,
        "sell_cd": 0,
        "buy_cd_active": False,
        "sell_cd_active": False,
        "long_count": 0,
        "short_count": 0,
        "long_price": None,
        "short_price": None,
        "long_profit": 0.0,
        "short_profit": 0.0,
        "long_stop_profit": None,
        "short_stop_profit": None,
    }
    if overrides.get("long_count"):
        state["sell_cd"] = 13
    if overrides.get("short_count"):
        state["buy_cd"] = 13
    state.update(overrides)
    return state


def _resume_synthetic(state: dict, close: float) -> dict:
    """Step one flat bar at ``close`` from ``state`` through the host."""
    flat = [(close, close, close, close, 1.0)]
    context = [(close, close, close, close, 1.0)] * 30
    bars = [_bar(i, o, h, lo, c, v) for i, (o, h, lo, c, v) in enumerate(context + flat)]
    return run_reference(
        bars,
        start_state=json.loads(json.dumps(state)),
        consumed_count=30,
        step_from=30,
    )
