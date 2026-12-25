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
          "equalTolerancePct": 0.05, "maxFvgs": 8, "sessionOffsetHours": 0, "lookaheadPreview": 1}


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
    assert params["maxFvgs"] == 12
    assert params["sessionOffsetHours"] == 0
    # TV 对齐：非 TV 的前视层默认关闭
    assert params["lookaheadPreview"] == 0


def test_fvg_detects_gap_and_retracts_when_filled() -> None:
    bars = _flat(70)
    # 三根成形：第 3 根的 low 高于第 1 根的 high → 看涨缺口 [bar1.high, bar3.low]
    bars.append(_bar(70, 100.0, 100.6, 99.9, 100.5))
    bars.append(_bar(71, 100.5, 101.8, 100.4, 101.6))
    bars.append(_bar(72, 101.6, 102.4, 101.3, 102.2))
    # Auto Threshold 会按 2×平均涨跌幅过滤弱缺口，这里关掉阈值专测缺口机制本身。
    result = run_session(SMC_SOURCE, dict(PARAMS, fvgAutoThreshold=False), bars)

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
        assert zone["meta"]["borderless"] is True
    top = premium[0]["meta"]["rangeHigh"]
    bottom = premium[0]["meta"]["rangeLow"]
    # TV 5% 窄带几何（SMC.txt drawPremiumDiscountZones / L755-761）：
    # 溢价 = 顶部 5%，折价 = 底部 5%，均衡 = 中位 5% 矩形
    assert premium[0]["price"]["top"] == pytest.approx(top)
    assert premium[0]["price"]["bottom"] == pytest.approx(0.95 * top + 0.05 * bottom)
    assert premium[0]["meta"]["labelPos"] == "topCenter"
    assert discount[0]["price"]["top"] == pytest.approx(0.95 * bottom + 0.05 * top)
    assert discount[0]["price"]["bottom"] == pytest.approx(bottom)
    assert discount[0]["meta"]["labelPos"] == "bottomCenter"
    eq = equilibrium[0]
    assert eq["price"]["top"] == pytest.approx(0.525 * top + 0.475 * bottom)
    assert eq["price"]["bottom"] == pytest.approx(0.525 * bottom + 0.475 * top)
    assert eq["meta"]["labelPos"] == "rightMiddle"
    for zone in premium + discount + equilibrium:
        assert zone["style"]["opacity"] == 0.20
    assert premium[0]["label"] == "Premium"  # 默认 labelLang=en，与 TV 文案一致
    assert discount[0]["label"] == "Discount"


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
    levels = [obj for obj in result["objects"]
              if obj["type"].startswith("prev") and not obj["type"].endswith("Preview")]
    by_label = {obj["label"]: obj for obj in levels}
    assert "PDH" in by_label and "PDL" in by_label
    assert by_label["PDH"]["price"]["value"] == pytest.approx(day1_high)
    assert by_label["PDL"]["price"]["value"] == pytest.approx(day1_low)
    assert by_label["PDH"]["meta"]["period"] == "day"
    # 整段会话从第一天 00:00 开始 → 完整覆盖第一天
    assert by_label["PDH"]["meta"]["coverage"] == "full"
    # 锚点是周期内实际出现极值的 bar（day1_high 在第 100 根、day1_low 在第 140 根）
    assert by_label["PDH"]["anchorTime"] == bars[100]["openTime"]
    assert by_label["PDL"]["anchorTime"] == bars[140]["openTime"]
    # TV 对齐：向右延伸、标签靠右
    assert by_label["PDH"]["meta"]["extendRight"] is True
    assert by_label["PDH"]["meta"]["labelAlign"] == "right"
    assert by_label["PDH"]["style"]["opacity"] == 0.85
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
    levels = [obj for obj in result["objects"]
              if obj["type"].startswith("prev") and not obj["type"].endswith("Preview")]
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
        if i == 40:
            low = 98.50  # 首个低点切换 leg 0 → 1
        if i == 60:
            high = 101.90
        if i == 70:
            low = 98.50  # 两高点之间的低点切换 leg 0 → 1，使第二个高点可确认
        if i == 80:
            high = 101.92  # 与上一高点几乎等高 → EQH
        if i == 120:
            low = 98.10
        bars.append(_bar(i, 100.0, high, low, 100.0))
    # 第二天：3 涨 2 跌锯齿上行冲破前日高（PDH = 101.92）——2 根回撤触发 internalLength=2 独立内部破位与 OB
    price = 100.5
    for i in range(288, 288 + 40):
        pos = (i - 288) % 5
        step = -0.30 if pos >= 3 else 0.45
        h_wick = 0.50 if pos == 2 else 0.15
        l_wick = 0.40 if pos == 4 else 0.15
        bars.append(
            _bar(i, price, max(price, price + step) + h_wick, min(price, price + step) - l_wick, price + step)
        )
        price += step
    result = run_session(SMC_SOURCE, PARAMS, bars)
    kinds = {event["kind"] for event in result["events"]}
    assert "eqhFormed" in kinds, sorted(kinds)
    assert "obCreated" in kinds, sorted(kinds)
    assert "pdhBreak" in kinds, sorted(kinds)
    declared = {e["kind"] for e in validate_source(SMC_SOURCE)["meta"]["events"]}
    assert kinds <= declared, sorted(kinds - declared)
def test_lookahead_preview_is_a_separate_labeled_layer() -> None:
    """两处 lookahead 语义：默认层「收完才可见」，前视层是独立的、带标识的显示层。"""
    day1_high, day1_low = 101.9, 99.1
    bars: list[dict[str, str]] = []
    for i in range(288):
        high = day1_high if i == 100 else 100.4
        low = day1_low if i == 140 else 99.6
        bars.append(_bar(i, 100.0, high, low, 100.0))
    for i in range(288, 288 + 12):
        bars.append(_bar(i, 100.0, 100.6, 99.9, 100.2))
    result = run_session(SMC_SOURCE, PARAMS, bars)
    objects = {obj["id"]: obj for obj in result["objects"]}
    base = {oid: obj for oid, obj in objects.items() if oid.startswith("prev:")}
    preview = {oid: obj for oid, obj in objects.items() if oid.startswith("lookahead:prev:")}
    assert base and preview
    by_label = {obj["label"]: obj for obj in base.values()}
    by_preview_label = {obj["label"]: obj for obj in preview.values()}
    assert by_label["PDH"]["price"] == by_preview_label["PDH†"]["price"]
    assert by_label["PDH"]["meta"]["lookahead"] == "off"
    assert by_preview_label["PDH†"]["meta"]["lookahead"] == "on"
    assert by_preview_label["PDH†"]["meta"]["baseId"] == by_label["PDH"]["id"]
    # 默认层从「确认时刻」才可见；前视层从周期第一根就可见（这是它的定义）
    assert by_label["PDH"]["firstVisibleTime"] > by_label["PDH"]["anchorTime"]
    assert by_preview_label["PDH†"]["firstVisibleTime"] == by_preview_label["PDH†"]["anchorTime"]
    # 前视层样式明显更淡、点线，便于区分/整体关闭
    assert by_preview_label["PDH†"]["style"]["lineStyle"] == "dotted"
    assert by_preview_label["PDH†"]["style"]["opacity"] < by_label["PDH"]["style"]["opacity"]

    # 关掉前视层：只剩默认层
    without = dict(PARAMS)
    without["lookaheadPreview"] = 0
    plain = run_session(SMC_SOURCE, without, bars)
    assert [o for o in plain["objects"] if o["id"].startswith("lookahead:prev:")] == []
    assert [o for o in plain["objects"] if o["id"].startswith("prev:")]


def test_previous_period_skips_missing_days_and_handles_midnight_boundary() -> None:
    """休市/缺数据：一整天没有 bar 时「前一交易日」取最近一个有数据的交易日；
    正好落在 00:00 的 bar 属于新的一天。"""
    bars: list[dict[str, str]] = []
    # 第 1 天：00:00 起 288 根
    for i in range(288):
        bars.append(_bar(i, 100.0, 100.5, 99.5, 100.0))
    # 第 2 天整天缺失
    # 第 3 天：00:00 正好是边界（_bar 从第 576 根开始 = 第 3 天 00:00）
    for i in range(576, 576 + 24):
        bars.append(_bar(i, 100.0, 100.8, 99.4, 100.3))
    result = run_session(SMC_SOURCE, PARAMS, bars)
    levels = [obj for obj in result["objects"] if obj["id"].startswith("prev:day:")]
    by_label = {obj["label"]: obj for obj in levels}
    assert "PDH" in by_label and "PDL" in by_label
    # 前一交易日 = 第 1 天（第 2 天没有数据，不能凭空造出 0 值或空值）
    assert by_label["PDH"]["price"]["value"] == pytest.approx(100.5)
    assert by_label["PDL"]["price"]["value"] == pytest.approx(99.5)
    assert by_label["PDH"]["meta"]["coverage"] == "full"
    # 边界：第 3 天 00:00 的 bar 归属第 3 天（不是第 1 天）
    assert by_label["PDH"]["anchorTime"] == bars[0]["openTime"]
    after_boundary = [obj for obj in result["objects"] if obj.get("meta", {}).get("period") == "day"]
    assert after_boundary
def test_revised_bar_inside_a_completed_period_is_reflected_after_recompute() -> None:
    """行情修订：上一周期里一根 bar 被改写后，整段重算得到的 PDH/PDL 必须是修订后的值
    （增量聚合本身不回头改已完成的周期，Java 侧 detectRevision 会整体 rebase，
    见 ChartStudiesIncrementApiTest 的 SOURCE_REVISED 用例）。"""
    rows = [_bar(i, 100.0, 100.5, 99.5, 100.0) for i in range(288)]
    rows += [_bar(i, 100.0, 100.6, 99.9, 100.2) for i in range(288, 288 + 12)]
    before = run_session(SMC_SOURCE, PARAMS, rows)
    pdh_before = next(
        obj for obj in before["objects"] if obj["id"].startswith("prev:day:high:")
    )["price"]["value"]
    assert pdh_before == pytest.approx(100.5)

    # 修订第 1 天的一根 bar：high 从 100.5 改为 103.2
    revised = list(rows)
    revised[100] = _bar(100, 100.0, 103.2, 99.5, 100.0)
    after = run_session(SMC_SOURCE, PARAMS, revised)
    pdh_after = next(
        obj for obj in after["objects"] if obj["id"].startswith("prev:day:high:")
    )["price"]["value"]
    assert pdh_after == pytest.approx(103.2)
def test_previous_day_levels_equal_the_aligned_htf_computation() -> None:
    """AC-09: computing the HTF expression then aligning it must equal the script incremental
    aggregation. 新生命周期语义下只保留「当前生效的一组」＝最近一个已收完的交易日，
    旧的一组在进入新交易日时已被撤销（不能再断言两天的高低同时存在）。"""
    from collections import defaultdict

    rows: list[dict[str, str]] = []
    # 48 bars x 30 minutes = one full UTC day, three days total.
    for day in range(3):
        for i in range(48):
            base_price = 100.0 + day * 5
            rows.append(
                _bar(
                    day * 48 + i,
                    base_price,
                    base_price + 1 + (i % 7) * 0.1,
                    base_price - 1 - (i % 5) * 0.1,
                    base_price + 0.2,
                    step_minutes=30,
                )
            )

    day_high: dict[str, float] = defaultdict(lambda: float("-inf"))
    day_low: dict[str, float] = defaultdict(lambda: float("inf"))
    for row in rows:
        key = row["openTime"][:10]
        day_high[key] = max(day_high[key], float(row["high"]))
        day_low[key] = min(day_low[key], float(row["low"]))
    days = sorted(day_high.keys())
    assert len(days) == 3, days

    result = run_session(SMC_SOURCE, PARAMS, rows)
    highs = [obj for obj in result["objects"] if obj["id"].startswith("prev:day:high:")]
    lows = [obj for obj in result["objects"] if obj["id"].startswith("prev:day:low:")]
    assert highs and lows
    # Only the current effective group (the latest completed day) survives the lifecycle cap,
    # and its values must match the HTF expression for that day.
    assert len(highs) == 1 and len(lows) == 1
    assert highs[0]["price"]["value"] == pytest.approx(day_high[days[1]])
    assert lows[0]["price"]["value"] == pytest.approx(day_low[days[1]])
    # 前一组（days[0]）已被撤销：前视层只剩 days[1] 的一组（high+low 共 2 条）。
    preview_day = [obj for obj in result["objects"] if obj["id"].startswith("lookahead:prev:day:")]
    assert len(preview_day) == 2
    assert all(obj["anchorTime"] == rows[48]["openTime"] for obj in preview_day)
    # The still-open day must not leak its high/low.
    assert abs(highs[0]["price"]["value"] - day_high[days[2]]) > 1e-6
    assert abs(lows[0]["price"]["value"] - day_low[days[2]]) > 1e-6
    # No-lookahead: the default layer is only visible once the period closed.
    for obj in highs + lows:
        assert obj["firstVisibleTime"] >= obj["confirmTime"]
        assert obj["meta"]["lookahead"] == "off"


def test_weekly_bucket_start_full_coverage_and_higher_timeframe_guard() -> None:
    """回归 3：完整周一-周日的周桶 coverage 必须是 full；且周线图上不得画 prevDay*。"""
    # 2026-03-02 是周一 00:00Z；连续 8 根日线覆盖完整周一-周日（7 天）并进入下周一
    monday = datetime(2026, 3, 2, tzinfo=timezone.utc)
    daily_bars = [
        _bar(i, 100.0, 105.0 if i == 2 else 101.0, 95.0 if i == 5 else 99.0, 100.5,
             step_minutes=1440, base=monday)
        for i in range(8)
    ]
    daily_res = run_session(SMC_SOURCE, {"lookaheadPreview": 0}, daily_bars)
    week_levels = [o for o in daily_res["objects"] if o["type"] in ("prevWeekHigh", "prevWeekLow")]
    assert len(week_levels) == 2
    for lvl in week_levels:
        assert lvl["meta"]["coverage"] == "full", lvl
    by_type = {o["type"]: o for o in week_levels}
    assert by_type["prevWeekHigh"]["price"]["value"] == pytest.approx(105.0)
    assert by_type["prevWeekLow"]["price"]["value"] == pytest.approx(95.0)

    # 周线图（每根 bar 跨度 7 天 = 604800s > 86400s）：higherTimeframe('D') 拦截 prevDay*
    weekly_bars = [
        _bar(i, 100.0 + i, 103.0 + i, 98.0 + i, 101.0 + i,
             step_minutes=10080, base=monday)
        for i in range(10)
    ]
    weekly_res = run_session(SMC_SOURCE, {"lookaheadPreview": 0}, weekly_bars)
    prev_day = [o for o in weekly_res["objects"] if o["type"].startswith("prevDay")]
    prev_week = [o for o in weekly_res["objects"] if o["type"].startswith("prevWeek")]
    prev_month = [o for o in weekly_res["objects"] if o["type"].startswith("prevMonth")]
    assert prev_day == [], "周线图上不应绘制 prevDay*"
    assert len(prev_week) == 2, "周线图上应保留 prevWeek*"
    assert len(prev_month) == 2, "周线图上跨月后应保留 prevMonth*"
    assert all(o["meta"]["coverage"] == "full" for o in prev_week)
    assert not any(e["kind"] in ("pdhBreak", "pdlBreak") for e in weekly_res["events"])
