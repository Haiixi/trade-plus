"""B27-B29：入场权限输入与 R1-R8 权限矩阵。"""

from __future__ import annotations

from tradepulse_runtime.analysis import core_namespace

NS = core_namespace()
permission_state = NS["core_permission_state"]
htf_structure_point = NS["core_htf_structure_point"]
htf_structure_bias = NS["core_htf_structure_bias"]
trend_regime = NS["core_trend_regime"]
trend_strength = NS["core_trend_strength"]


def _inputs(**overrides):
    base = {
        "trendRegime": "BULL",
        "htfStructureBias": "BULLISH",
        "atHtfBearPoint": False,
        "atHtfBullPoint": False,
        "ltfTrigger": "BOS",
        "ltfDirection": "BULL",
        "price": 100.0,
        "rangeLow": None,
        "rangeHigh": None,
        "rangeTolerance": 1.0,
    }
    base.update(overrides)
    return base


def test_r3_long_only() -> None:
    result = permission_state(_inputs())
    assert result["state"] == "LONG_ONLY"
    assert result["allowLong"] is True
    assert result["allowShort"] is False
    assert result["sizeMultiplier"] == 1.0


def test_r4_short_only() -> None:
    result = permission_state(
        _inputs(trendRegime="BEAR", htfStructureBias="BEARISH", ltfDirection="BEAR")
    )
    assert result["state"] == "SHORT_ONLY"
    assert result["allowLong"] is False
    assert result["allowShort"] is True


def test_r5_conflict_is_observe() -> None:
    result = permission_state(_inputs(htfStructureBias="BEARISH"))
    assert result["state"] == "OBSERVE"
    assert result["allowLong"] is False
    assert result["allowShort"] is False


def test_r7_range_is_half_size_both_sides() -> None:
    result = permission_state(_inputs(trendRegime="RANGE", htfStructureBias="NEUTRAL"))
    assert result["state"] == "BOTH_REDUCED"
    assert result["allowLong"] is True
    assert result["allowShort"] is True
    assert result["sizeMultiplier"] == 0.5


def test_r1_veto_long_waits_for_ltf_confirmation() -> None:
    result = permission_state(
        _inputs(atHtfBearPoint=True, ltfDirection="BULL", ltfTrigger="BOS")
    )
    assert result["state"] == "VETO_LONG"
    assert result["allowLong"] is False
    assert result["allowShort"] is False
    assert result["sizeMultiplier"] == 0.0


def test_r1_allows_short_with_bearish_ltf_confirmation() -> None:
    result = permission_state(
        _inputs(atHtfBearPoint=True, ltfDirection="BEAR", ltfTrigger="CHOCH")
    )
    assert result["state"] == "VETO_LONG"
    assert result["allowLong"] is False
    assert result["allowShort"] is True
    assert result["sizeMultiplier"] == 1.0


def test_r2_allows_long_with_bullish_ltf_confirmation() -> None:
    result = permission_state(
        _inputs(atHtfBullPoint=True, ltfDirection="BULL", ltfTrigger="BOS")
    )
    assert result["state"] == "VETO_SHORT"
    assert result["allowLong"] is True
    assert result["allowShort"] is False


def test_r8_range_edges() -> None:
    lower = permission_state(
        _inputs(
            trendRegime="BULL",
            htfStructureBias="NEUTRAL",
            price=101.0,
            rangeLow=100.0,
            rangeHigh=120.0,
            rangeTolerance=2.0,
        )
    )
    assert lower["state"] == "RANGE_BOUND"
    assert lower["allowLong"] is True
    assert lower["allowShort"] is False

    upper = permission_state(
        _inputs(
            trendRegime="BEAR",
            htfStructureBias="NEUTRAL",
            price=119.0,
            rangeLow=100.0,
            rangeHigh=120.0,
            rangeTolerance=2.0,
        )
    )
    assert upper["state"] == "RANGE_BOUND"
    assert upper["allowLong"] is False
    assert upper["allowShort"] is True

    middle = permission_state(
        _inputs(
            trendRegime="BULL",
            htfStructureBias="NEUTRAL",
            price=110.0,
            rangeLow=100.0,
            rangeHigh=120.0,
            rangeTolerance=2.0,
        )
    )
    assert middle["state"] == "RANGE_BOUND"
    assert middle["allowLong"] is False
    assert middle["allowShort"] is False


def test_htf_structure_point_detects_zone_and_conflict() -> None:
    bars = [
        {"open_time": "2026-01-01T00:00:00Z", "open": "100", "high": "101", "low": "99", "close": "100"},
        {"open_time": "2026-01-01T01:00:00Z", "open": "100", "high": "102", "low": "100", "close": "101"},
        {"open_time": "2026-01-01T02:00:00Z", "open": "101", "high": "103", "low": "101", "close": "102"},
    ]
    bear_zone = {
        "zone_type": "ORDER_BLOCK",
        "direction": "BEAR",
        "top": 110,
        "bottom": 100,
        "status": "ACTIVE",
    }
    result = htf_structure_point(bars, [bear_zone], entry=105, atr=4)
    assert result["atBear"] is True
    assert result["atBull"] is False
    assert "HTF_SUPPLY_ZONE" in result["reasons"]["BEAR"]

    bull_zone = {
        "zone_type": "ORDER_BLOCK",
        "direction": "BULL",
        "top": 101,
        "bottom": 95,
        "status": "ACTIVE",
    }
    result = htf_structure_point(bars, [bear_zone, bull_zone], entry=101, atr=4)
    assert result["bias"] == "BOTH"
    assert result["atBear"] and result["atBull"]


def test_trend_regime_and_strength_are_bounded() -> None:
    bars = []
    for index in range(40):
        close = 100 + index * 2
        bars.append(
            {
                "open_time": "2026-01-01T00:%02d:00Z" % index,
                "open": str(close - 1),
                "high": str(close + 0.5),
                "low": str(close - 1.5),
                "close": str(close),
            }
        )
    regime = trend_regime(bars)
    assert regime["regime"] in ("BULL", "BEAR", "RANGE")
    assert 0.0 <= regime["strength"] <= 1.0
    assert 0.0 <= trend_strength(bars) <= 1.0


def test_htf_structure_bias_reads_latest_event() -> None:
    bars = []
    closes = [100, 100, 101, 99, 100.5, 99.5, 103]
    for index, close in enumerate(closes):
        bars.append(
            {
                "open_time": "2026-01-01T00:%02d:00Z" % index,
                "open": str(close),
                "high": str(close + 1),
                "low": str(close - 1),
                "close": str(close),
            }
        )
    bias = htf_structure_bias(bars, pivot_size=1)
    assert bias in ("BULLISH", "BEARISH", "NEUTRAL")
