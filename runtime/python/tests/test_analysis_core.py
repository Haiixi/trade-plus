"""Shared trend/SMC pure functions (B01/B02/B04/B05).

The modules under ``tradepulse_runtime.analysis`` are injected into chart and
strategy sandboxes, so they must stay import-free. These tests cover the
deterministic primitives directly and do not need a database.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from chart_testkit import make_bar
from tradepulse_runtime.analysis import core_namespace
from tradepulse_runtime.analysis.smc_core import (
    core_break_direction,
    core_break_kind,
    core_confirmed_pivots,
    core_equal_highs_lows,
    core_fair_value_gaps,
    core_order_block_for_event,
    core_premium_discount,
    core_select_zone,
    core_stop_for_zone,
    core_structure_events,
    core_zone_buffer,
)
from tradepulse_runtime.analysis.trend_core import (
    core_atr,
    core_atr_series,
    core_bar_close,
    core_epoch,
    core_has_gap,
    core_htf_interval,
    core_interval_label,
    core_interval_seconds,
    core_infer_interval,
    core_resample_bars,
    core_supertrend_direction,
    core_true_ranges,
)

START = datetime(2026, 1, 1, tzinfo=timezone.utc)

_CORE = core_namespace()
core_build_zones = _CORE["core_build_zones"]
core_resolve_stop_zone = _CORE["core_resolve_stop_zone"]
core_zone_ttl = _CORE["core_zone_ttl"]


def _time(minutes: int) -> str:
    return (START + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bars(prices: list[tuple[float, float]], interval_min: int = 5) -> list[dict[str, str]]:
    """``prices`` is [(high, low)]; open/close sit at the midpoint."""
    out = []
    for index, (high, low) in enumerate(prices):
        mid = (high + low) / 2.0
        out.append(
            make_bar(
                _time(index * interval_min),
                mid,
                high,
                low,
                mid,
                1.0,
                close_time=_time((index + 1) * interval_min),
            )
        )
    return out


def test_interval_helpers_and_htf_mapping() -> None:
    assert core_interval_seconds("5m") == 300
    assert core_interval_seconds("1h") == 3600
    assert core_interval_seconds("4h") == 14400
    assert core_interval_seconds("1d") == 86400
    assert core_interval_seconds("15") == 900
    assert core_htf_interval("15m") == "1h"
    assert core_htf_interval("1h") == "4h"
    assert core_htf_interval("4h") == "1d"
    assert core_interval_label(3600) == "1h"
    bars = _bars([(101, 99)] * 6)
    assert core_infer_interval(bars) == "5m"
    assert core_epoch("2026-01-01T00:05:00Z") - core_epoch("2026-01-01T00:00:00Z") == 300


def test_resample_uses_only_closed_htf_buckets() -> None:
    bars = _bars([(100 + i, 99 + i) for i in range(10)])
    resampled = core_resample_bars(bars, "5m", "15m")
    # 10 x 5m bars cover 00:00..00:45; 00:45 bucket is not closed yet.
    assert [b["open_time"] for b in resampled] == [
        "2026-01-01T00:00:00Z",
        "2026-01-01T00:15:00Z",
        "2026-01-01T00:30:00Z",
    ]
    assert resampled[0]["open"] == "99.5"
    assert resampled[0]["close"] == "101.5"
    assert resampled[0]["high"] == "102"


def test_gap_gate_rejects_missing_intervals() -> None:
    bars = _bars([(101, 99)] * 2) + [
        make_bar(_time(15), 100, 101, 99, 100, 1, close_time=_time(20))
    ]
    assert core_has_gap(bars, "5m") is True
    assert core_has_gap(_bars([(101, 99)] * 4), "5m") is False


def test_atr_and_supertrend_direction() -> None:
    up = _bars([(100 + i * 2, 99 + i * 2) for i in range(80)])
    down = _bars([(200 - i * 2, 199 - i * 2) for i in range(80)])
    assert core_true_ranges(up)[0] > 0
    assert core_atr(up, 14) is not None
    assert core_supertrend_direction(up, 14, 3.0) == 1
    assert core_supertrend_direction(down, 14, 3.0) == -1
    assert core_bar_close(up[-1]) == 257.5


def test_confirmed_pivots_are_alternating_and_right_confirmed() -> None:
    prices = [
        (11, 10), (13, 12), (12, 11), (14, 13), (12, 11), (13, 12),
        (11, 10), (12.5, 11.5), (10.5, 9.5), (12, 11), (10, 9), (13, 12),
        (11.5, 10.5),
    ]
    bars = _bars(prices)
    pivots = core_confirmed_pivots(bars, 2)
    assert pivots
    assert all(p["confirm_index"] - p["index"] == 2 for p in pivots)
    assert all(p["kind"] in ("HIGH", "LOW") for p in pivots)
    assert all(a["kind"] != b["kind"] for a, b in zip(pivots, pivots[1:]))


def test_break_helpers_match_bos_choch_semantics() -> None:
    assert core_break_direction(100, 101, 100.5) == 1
    assert core_break_direction(101, 100, 100.5) == -1
    assert core_break_direction(100, 101, 102) == 0
    assert core_break_kind(1, 0) == "bos"
    assert core_break_kind(1, 1) == "bos"
    assert core_break_kind(1, -1) == "choch"
    assert core_break_kind(-1, 1) == "choch"


def test_structure_events_use_confirmed_swings_only() -> None:
    prices = (
        [(200 - i, 199 - i) for i in range(10)]
        + [(192 + i * 3, 191 + i * 3) for i in range(10)]
        + [(218 - i * 3, 217 - i * 3) for i in range(10)]
        + [(190 + i * 3, 189 + i * 3) for i in range(16)]
    )
    bars = _bars(prices)
    events = core_structure_events(bars, 2)
    assert events
    assert all(e["index"] >= 2 for e in events)
    assert {e["kind"] for e in events} <= {"bos", "choch"}
    assert all(e["direction"] in ("BULL", "BEAR") for e in events)
    # A break must be confirmed on the current close, never on a future bar.
    assert all(e["confirm_index"] == e["index"] for e in events)


def test_order_block_requires_displacement_and_finds_reverse_candle() -> None:
    bars = _bars([(101, 99)] * 4 + [(106, 99), (112, 107)])
    bars[4]["open"] = "105"
    bars[4]["close"] = "100"
    bars[5]["open"] = "105"
    bars[5]["close"] = "112"
    event = {"index": 5, "direction": "BULL"}
    atr = 2.0
    block = core_order_block_for_event(bars, event, atr=atr, displacement_atr=0.5)
    assert block is not None
    assert block["type"] == "ORDER_BLOCK"
    assert block["top"] == 106.0
    assert block["bottom"] == 99.0
    # Small breakout body (< 0.5 ATR) must not create an order block.
    bars[5]["open"] = "108"
    bars[5]["close"] = "108.5"
    assert core_order_block_for_event(bars, event, atr=atr, displacement_atr=0.5) is None


def test_fvg_eq_premium_discount_and_zone_math() -> None:
    bars = _bars([(100, 99), (105, 101), (104, 102), (103, 101)])
    gaps = core_fair_value_gaps(bars)
    assert len(gaps) == 1
    assert gaps[0]["direction"] == "BULL"
    assert gaps[0]["bottom"] == 100.0
    assert gaps[0]["top"] == 102.0

    pivots = [
        {"kind": "HIGH", "price": 100.0, "time": _time(0), "index": 0},
        {"kind": "LOW", "price": 99.0, "time": _time(1), "index": 1},
        {"kind": "HIGH", "price": 100.04, "time": _time(2), "index": 2},
    ]
    pairs = core_equal_highs_lows(pivots, tolerance_pct=0.05)
    assert len(pairs) == 1
    assert pairs[0]["kind"] == "EQH"

    high_low = _bars([(200, 100)] * 5)
    high_low[-1]["close"] = "199"
    assert core_premium_discount(high_low)["zone"] == "PREMIUM"
    high_low[-1]["close"] = "101"
    assert core_premium_discount(high_low)["zone"] == "DISCOUNT"
    high_low[-1]["close"] = "150"
    assert core_premium_discount(high_low)["zone"] == "EQUILIBRIUM"

    assert core_zone_buffer(100, 95, 90, atr=4) == 1.0
    assert core_stop_for_zone(100, 95, 90, 1, atr=4) == (89.0, 1.0)
    assert core_stop_for_zone(100, 110, 105, -1, atr=4) == (111.0, 1.0)
    assert core_stop_for_zone(100, 95, 90, -1, atr=4) is None

    zones = [
        {"type": "SWING", "top": 97, "bottom": 96, "anchor_index": 3},
        {"type": "ORDER_BLOCK", "top": 98, "bottom": 95, "anchor_index": 2},
    ]
    selected = core_select_zone(zones, 100, 1)
    assert selected["type"] == "ORDER_BLOCK"


def test_atr_series_matches_incremental_atr() -> None:
    bars = _bars([(100 + i * 2, 99 + i * 2) for i in range(40)])
    series = core_atr_series(bars, 14)
    assert series[13] is None
    assert series[14] == core_atr(bars[:15], 14)
    assert series[-1] == core_atr(bars, 14)


def test_zone_ttl_follows_interval() -> None:
    assert core_zone_ttl("5m") == 144
    assert core_zone_ttl("15m") == 96
    assert core_zone_ttl("1h") == 72
    assert core_zone_ttl("4h") == 48
    assert core_zone_ttl("2h") == 72
    assert core_zone_ttl("") == 96


def _zone_fixture() -> list[dict[str, str]]:
    prices = (
        [(200 - i, 199 - i) for i in range(12)]
        + [(188 + i * 2, 187 + i * 2) for i in range(10)]
        + [(206 - i * 3, 205 - i * 3) for i in range(10)]
        + [(178 + i * 3, 177 + i * 3) for i in range(16)]
        + [(225 - i * 2, 224 - i * 2) for i in range(12)]
        + [(201, 190), (214, 209), (226, 221)]
    )
    return _bars(prices)


def test_build_zones_is_deterministic_and_causal() -> None:
    bars = _zone_fixture()
    first = core_build_zones(bars, "5m", pivot_size=2, atr_period=14)
    second = core_build_zones(bars, "5m", pivot_size=2, atr_period=14)
    assert first
    assert first == second
    assert {zone["zone_type"] for zone in first} <= {
        "ORDER_BLOCK",
        "FVG",
        "SWING",
        "STRUCTURE",
    }
    for zone in first:
        assert zone["anchor_index"] <= zone["confirm_index"] < len(bars)
        assert zone["top"] > zone["bottom"] > 0
        assert zone["status"] in {
            "PROVISIONAL",
            "ACTIVE",
            "MITIGATED",
            "INVALIDATED",
            "EXPIRED",
        }
        assert zone["expires_index"] == zone["confirm_index"] + core_zone_ttl("5m")
        assert zone["source"] == "SMC"


def test_build_zones_contains_fvg_and_swing_objects() -> None:
    bars = _zone_fixture()
    zones = core_build_zones(bars, "5m", pivot_size=2, atr_period=14)
    types = {zone["zone_type"] for zone in zones}
    assert "FVG" in types
    assert "SWING" in types
    gaps = [zone for zone in zones if zone["zone_type"] == "FVG"]
    assert all(zone["top"] > zone["bottom"] for zone in gaps)


def test_resolve_stop_zone_merges_overlaps_and_rejects_conflicts() -> None:
    demand_ob = {
        "type": "ORDER_BLOCK",
        "direction": "BULL",
        "top": 100,
        "bottom": 90,
        "anchor_index": 5,
        "status": "ACTIVE",
    }
    demand_swing = {
        "type": "SWING",
        "direction": "BULL",
        "top": 99,
        "bottom": 85,
        "anchor_index": 3,
        "status": "MITIGATED",
    }
    resolved = core_resolve_stop_zone(
        [demand_ob, demand_swing], entry=105, target=120, direction=1, atr=4
    )
    assert resolved is not None
    assert resolved["zone"]["bottom"] == 85
    assert resolved["zone"]["top"] == 100
    assert resolved["stop"] < 85
    assert resolved["overlap_count"] == 2

    opposite = {
        "type": "ORDER_BLOCK",
        "direction": "BEAR",
        "top": 95,
        "bottom": 80,
        "anchor_index": 7,
        "status": "ACTIVE",
    }
    assert core_resolve_stop_zone(
        [demand_ob, demand_swing, opposite], entry=105, target=120, direction=1, atr=4
    ) is None
    assert core_resolve_stop_zone(
        [demand_ob], entry=105, target=95, direction=1, atr=4
    ) is None
    demand_ob["status"] = "INVALIDATED"
    assert core_resolve_stop_zone([demand_ob], entry=105, target=120, direction=1) is None
