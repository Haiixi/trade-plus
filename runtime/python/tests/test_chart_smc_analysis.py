"""AC-09：FVG、溢价/折价/均衡、前一交易日/周/月高低。

覆盖：三根缺口 → band 对象 + 事件、回补删除；摆动区间 → 溢价/折价/均衡三段；
按 bar 流增量聚合的 PDH/PDL/PWH/PWL/PMH/PML（只用已收完的周期、无 lookahead、
会话中途开始时标注 coverage=partial、交易时区偏移生效）。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from chart_testkit import make_bar
from tradepulse_runtime.chart_compute import run_session, validate_source
from tradepulse_runtime.chart_scripts import load_source

SMC_SOURCE = load_source("smc_structure")
BASE = datetime(2026, 3, 1, tzinfo=timezone.utc)  # 2026-03-01 是周日
PARAMS = {"swingLength": 5, "internalLength": 2, "maxOrderBlocks": 6,
          "equalTolerancePct": 0.05, "maxFvgs": 8, "sessionOffsetHours": 0}


def _bar(index: int, open_: float, high: float, low: float, close: float, step_minutes: int = 5,
         base: datetime = BASE) -> dict[str, str]:
    start = base + timedelta(minutes=step_minutes * index)
    finish = start + timedelta(minutes=step_minutes)
    return make_bar(
        start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        round(open_, 6),
        round(high, 6),
        round(low, 6),
        round(close, 6),
        10.0,
        close_time=finish.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def _flat(count: int, price: float = 100.0, start: int = 0, step_minutes: int = 5,
          base: datetime = BASE) -> list[dict[str, str]]:
    return [_bar(start + i, price, price + 0.5, price - 0.5, price, step_minutes, base) for i in range(count)]


def test_script_passes_sandbox_and_declares_analysis_kinds() -> None:
    result = validate_source(SMC_SOURCE)
    assert result["status"] == "OK", result.get("error")
    kinds = [e["kind"] for e in result["meta"]["events"]]
    assert len(kinds) == 16, kinds
    assert kinds[:6] == ["bosUp", "bosDown", "chochUp", "chochDown", "fvgUp", "fvgDown"]
    assert kinds[6:] == [
        "eqhFormed", "eqlFormed", "obCreated", "obMitigated",
        "pdhBreak", "pdlBreak", "pwhBreak", "pwlBreak", "pmhBreak", "pmlBreak",
    ]
    params = {p["key"]: p["default"] for p in result["meta"]["params"]}
    assert params["maxFvgs"] == 8
    assert params["sessionOffsetHours"] == 0


def test_fvg_detects_gap_and_retracts_when_filled() -> None:
    bars = _flat(70)
    # 三根成形：第 3 根的 low 高于第 1 根的 high → 看涨缺口 [bar1.high, bar3.low]
    bars.append(_bar(70, 100.0, 100.6, 99.9, 100.5))
    bars.append(_bar(71, 100.5, 101.8, 100.4, 101.6))
    bars.append(_bar(72, 101.6, 102.4, 101.3, 102.2))
    result = run_session(SMC_SOURCE, PARAMS, bars)
    fvgs = [obj for obj in result["objects"] if obj["type"] in ("fvgUp", "fvgDown")]
    assert fvgs, "three-bar imbalance must publish a FVG object"
    gap = fvgs[0]
    assert gap["price"]["top"] > gap["price"]["bottom"]
    assert gap["id"].startswith("fvg:")
    assert gap["anchorTime"] <= gap["confirmTime"]
    assert gap["meta"]["bars"] == 3
    assert any(e["kind"] == "fvgUp" for e in result["events"])

    # 收盘跌穿缺口下沿 → 回补，对象从快照移除
    filled = list(bars)
    filled.append(_bar(73, 102.2, 102.2, 100.0, 100.1))
    after = run_session(SMC_SOURCE, PARAMS, filled)
    ids_after = {obj["id"] for obj in after["objects"]}
    assert gap["id"] not in ids_after


def test_premium_discount_and_equilibrium_from_swing_range() -> None:
    # 明确的摆动低点（第 21 根探底）与摆动高点（之后的冲高），各有 5 根以上的左右邻居
    rows = [(100.0, 100.3, 99.7, 100.0)] * 20
    rows.append((100.0, 100.2, 98.5, 99.0))
    rows += [(99.0, 100.3, 99.0, 100.0)] * 8
    rows.append((100.0, 102.0, 99.8, 101.5))
    rows += [(101.0, 101.6, 100.4, 100.8)] * 8
    bars = []
    for index, (open_, high, low, close) in enumerate(rows):
        start = BASE + timedelta(minutes=5 * index)
        bars.append(
            make_bar(
                start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                round(open_, 6),
                round(high, 6),
                round(low, 6),
                round(close, 6),
                10.0,
            )
        )
    result = run_session(SMC_SOURCE, PARAMS, bars)
    objects = {obj["id"]: obj for obj in result["objects"]}
    premium = [obj for obj in objects.values() if obj["type"] == "premiumZone"]
    discount = [obj for obj in objects.values() if obj["type"] == "discountZone"]
    equilibrium = [obj for obj in objects.values() if obj["type"] == "equilibrium"]
    assert premium and discount and equilibrium
    for zone in premium + discount:
        assert zone["price"]["top"] > zone["price"]["bottom"]
        assert zone["meta"]["rangeHigh"] > zone["meta"]["rangeLow"]
    eq = equilibrium[0]["price"]["value"]
    assert eq == pytest.approx((premium[0]["meta"]["rangeHigh"] + premium[0]["meta"]["rangeLow"]) / 2)
    assert premium[0]["price"]["bottom"] == pytest.approx(eq)
    assert discount[0]["price"]["top"] == pytest.approx(eq)
    assert premium[0]["label"] == "溢价"
    assert discount[0]["label"] == "折价"


def test_previous_period_levels_use_only_completed_periods() -> None:
    # 两天半的 5 分钟 bar（每根 5 分钟 = 288 根/天）：第 2 天开始时应产出第 1 天的 PDH/PDL
    day1_high, day1_low = 101.9, 99.1
    bars: list[dict[str, str]] = []
    for i in range(288):
        high = day1_high if i == 100 else 100.4
        low = day1_low if i == 140 else 99.6
        bars.append(_bar(i, 100.0, high, low, 100.0))
    # 第二天：先动一下，让 PDH/PDL 的聚合发生
    for i in range(288, 288 + 40):
        bars.append(_bar(i, 100.0, 100.6, 99.9, 100.2))
    result = run_session(SMC_SOURCE, PARAMS, bars)
    levels = [obj for obj in result["objects"] if obj["type"].startswith("prev")]
    by_label = {obj["label"]: obj for obj in levels}
    assert "PDH" in by_label and "PDL" in by_label
    assert by_label["PDH"]["price"]["value"] == pytest.approx(day1_high)
    assert by_label["PDL"]["price"]["value"] == pytest.approx(day1_low)
    assert by_label["PDH"]["meta"]["period"] == "day"
    # 整段会话从第一天 00:00 开始 → 完整覆盖第一天
    assert by_label["PDH"]["meta"]["coverage"] == "full"
    # 锚点是统计周期内第一根 bar（不早于周期起点，也不晚于下一根）
    assert by_label["PDH"]["anchorTime"] == bars[0]["openTime"]
    # 3/1 是周日、3/2 是周一：周一之后「上一周」只剩 3/1 一天被看到 → 覆盖不完整
    assert "PWH" in by_label
    assert by_label["PWH"]["meta"]["coverage"] == "partial"
    # 月级别：3 月 1 日之后「上一月」（2 月）一根都没看到 → 不产出
    assert "PMH" not in by_label and "PML" not in by_label


def test_previous_day_coverage_is_partial_when_session_starts_mid_period() -> None:
    # 从第一天 12:00 开始，第二天 00:05 之后应产出 coverage=partial 的 PDH
    start = BASE + timedelta(hours=12)
    bars: list[dict[str, str]] = []
    for i in range(200):
        bars.append(_bar(i, 100.0, 100.8, 99.4, 100.0, base=start))
    result = run_session(SMC_SOURCE, PARAMS, bars)
    levels = [obj for obj in result["objects"] if obj["type"].startswith("prev")]
    by_label = {obj["label"]: obj for obj in levels}
    assert "PDH" in by_label
    assert by_label["PDH"]["meta"]["coverage"] == "partial"


def test_session_offset_shifts_day_boundaries() -> None:
    # 交易时区 +8：UTC 16:00 之后才算新的一天（同一批 bar 的日界不同）
    start = BASE + timedelta(hours=15, minutes=55)
    bars = [_bar(i, 100.0, 100.5, 99.5, 100.0, base=start) for i in range(60)]
    utc = dict(PARAMS)
    utc["sessionOffsetHours"] = 0
    shifted = dict(PARAMS)
    shifted["sessionOffsetHours"] = 8
    utc_levels = [o for o in run_session(SMC_SOURCE, utc, bars)["objects"] if o["type"].startswith("prev")]
    shifted_levels = [o for o in run_session(SMC_SOURCE, shifted, bars)["objects"] if o["type"].startswith("prev")]
    # 同一批 bar（UTC 15:55 起 5 小时）：UTC 日界在 00:00、这段没有跨越 → 不产出；
    # +8 时区的日界落在 UTC 16:00，这段跨过了 → 产出上一「交易日」（只看到 5 分钟，coverage=partial）
    assert utc_levels == []
    assert shifted_levels, "sessionOffsetHours=8 的日界应落在 UTC 16:00"
    assert {"PDH", "PDL"} <= {o["label"] for o in shifted_levels}
    assert all(o["meta"]["coverage"] == "partial" for o in shifted_levels)

def test_sixteen_event_kinds_are_observable() -> None:
    """16 类分析事件：结构性（BOS/CHoCH/OB）、缺口、等高/等低、周期高低破位都要能出现。"""
    bars: list[dict[str, str]] = []
    for i in range(288):
        high = 100.4
        low = 99.6
        if i == 60:
            high = 101.90
        if i == 80:
            high = 101.92  # 与上一高点几乎等高 → EQH
        if i == 120:
            low = 98.10
        bars.append(_bar(i, 100.0, high, low, 100.0))
    # 第二天：锯齿上行冲破前日高（PDH = 101.92）——保留阴线，突破前 12 根内才有订单块候选
    price = 100.5
    for i in range(288, 288 + 40):
        step = -0.28 if i % 3 == 0 else 0.42
        bars.append(_bar(i, price, price + 0.45, price - 0.3, price + step))
        price += step
    result = run_session(SMC_SOURCE, PARAMS, bars)
    kinds = {event["kind"] for event in result["events"]}
    assert "eqhFormed" in kinds, sorted(kinds)
    assert "obCreated" in kinds, sorted(kinds)
    assert "pdhBreak" in kinds, sorted(kinds)
    declared = {e["kind"] for e in validate_source(SMC_SOURCE)["meta"]["events"]}
    assert kinds <= declared, sorted(kinds - declared)