"""LuxAlgo SMC 对齐（第三批）：强/弱高低、结构方向过滤、共振过滤、EQ 归一化阈值。

对照 `LUXALGO-SMC-SETTINGS.md`：
- Strong/Weak High-Low：区间极值按趋势方向判强/弱（TV 的 trailing extremes）
- Bullish/Bearish Structure = All / BOS / CHoCH
- Confluence Filter：内部结构需与摆动趋势同向
- Equal High/Low 的 Threshold 是 (0, 0.5] 的归一化值，乘以 ATR(200)；确认根数 = Bars Confirmation
"""

from __future__ import annotations

import pytest

from chart_testkit import make_bar
from tradepulse_runtime.chart_compute import run_session, validate_source
from tradepulse_runtime.chart_scripts import load_source

SMC_SOURCE = load_source("smc_structure")


def _bars(count: int) -> list[dict[str, str]]:
    """阴阳齐全的锯齿行情（open 取上一根收盘），保证订单块/结构都能触发。"""
    bars = []
    price = 100.0
    previous = price
    for i in range(count):
        price += 1.2 if i % 7 < 4 else -1.0
        bars.append(
            make_bar(
                f"2026-01-{1 + i // 288:02d}T{(i // 12) % 24:02d}:{(i % 12) * 5:02d}:00Z",
                previous,
                max(price, previous) + 0.9,
                min(price, previous) - 0.9,
                price,
                10.0,
            )
        )
        previous = price
    return bars


def _irregular_bars() -> list[dict[str, str]]:
    """不规则腿长的分段行情：短腿顶部只被 2 根 bar 隔离（internal 枢轴）、不被
    5 根隔离（非 swing 枢轴），swing 与 internal 才会各自产生不同价位的结构
    （同价位的内部突破会被 TV 的 internalHigh != swingHigh 条件跳过，不重复画线）。"""
    segments = [
        (110.0, 25, -0.20),
        (104.0, 15, 0.05),
        (103.0, 6, 0.45),
        (105.4, 5, -0.30),
        (103.6, 4, 0.15),
        (104.2, 12, -0.30),
        (100.4, 10, 0.50),
        (105.4, 14, -0.35),
        (100.5, 10, 0.60),
        (111.5, 22, -0.55),
    ]
    rows: list[tuple[float, float, float, float]] = []
    for start, length, drift in segments:
        price = start
        for _ in range(length):
            open_price = price
            close_price = price + drift
            high = max(open_price, close_price) + 0.15
            low = min(open_price, close_price) - 0.15
            rows.append((open_price, high, low, close_price))
            price = close_price
    bars = []
    for index, (open_price, high, low, close_price) in enumerate(rows):
        hours = index // 12
        minutes = (index % 12) * 5
        open_time = "2026-01-01T%02d:%02d:00Z" % (hours, minutes)
        close_minutes = minutes + 5
        close_time = "2026-01-01T%02d:%02d:00Z" % (hours + close_minutes // 60, close_minutes % 60)
        bars.append(
            make_bar(open_time, round(open_price, 4), round(high, 4), round(low, 4),
                     round(close_price, 4), 10.0, close_time=close_time)
        )
    return bars


def _trailing(result: dict) -> dict[str, dict]:
    return {
        o["id"]: o
        for o in result["objects"]
        if (o.get("meta") or {}).get("trailing") and o["id"].startswith("trailing")
    }


def test_meta_declares_third_batch_settings() -> None:
    params = {p["key"]: p for p in validate_source(SMC_SOURCE)["meta"]["params"]}
    assert params["equalBars"]["default"] == 3
    assert params["equalThreshold"]["default"] == 0.1
    assert params["equalThreshold"]["max"] == 0.5
    assert params["confluence"]["default"] is False
    for key in ("swingBullFilter", "swingBearFilter", "internalBullFilter", "internalBearFilter"):
        assert params[key]["options"] == ["All", "BOS", "CHoCH"], key
        assert params[key]["default"] == "All"


def test_strong_weak_layer_follows_the_swing_trend() -> None:
    result = run_session(SMC_SOURCE, {"swingLength": 2}, _bars(600))
    trailing = _trailing(result)
    assert set(trailing) == {"trailing-high", "trailing-low"}
    high = trailing["trailing-high"]
    low = trailing["trailing-low"]
    assert high["label"] in {"Strong High", "Weak High"}
    assert low["label"] in {"Strong Low", "Weak Low"}
    # 强/弱由摆动趋势决定：趋势向上时低点是强、高点是弱；反之相反
    assert (high["label"] == "Strong High") != (low["label"] == "Strong Low")
    assert high["meta"]["extremes"] in {"strong", "weak"}
    # TV 对齐：trailing 线是实线、向右延伸、标签靠右，颜色取摆动级别配色
    assert high["style"]["lineStyle"] == "solid"
    assert low["style"]["lineStyle"] == "solid"
    assert high["style"]["color"] == "#F23645"
    assert low["style"]["color"] == "#089981"
    assert high["meta"]["extendRight"] is True
    assert high["meta"]["labelAlign"] == "right"


def test_trailing_resets_when_a_new_swing_pivot_confirms() -> None:
    """新摆动枢轴确认时 trailing 重置为枢轴值，锚点时间也切换到枢轴 bar。"""
    from datetime import datetime, timedelta, timezone

    base = datetime(2026, 3, 1, tzinfo=timezone.utc)
    rows = [(100.0, 100.3, 99.7, 100.0)] * 20
    rows.append((99.5, 99.8, 98.5, 99.0))            # swing low 98.5（idx 20）
    rows += [(99.0, 99.9, 98.8, 99.4)] * 8
    rows.append((99.4, 103.0, 99.3, 102.5))          # swing high 103.0（idx 29）
    rows += [(102.5, 102.8, 102.2, 102.4)] * 10      # 冲高后横盘，trailing.top 保持 103
    bars = []
    for index, (open_, high, low, close) in enumerate(rows):
        start = base + timedelta(minutes=5 * index)
        bars.append(make_bar(start.strftime("%Y-%m-%dT%H:%M:%SZ"), round(open_, 6),
                             round(high, 6), round(low, 6), round(close, 6), 10.0))
    result = run_session(SMC_SOURCE, {"swingLength": 2}, bars)
    trailing = _trailing(result)
    high_obj = trailing["trailing-high"]
    low_obj = trailing["trailing-low"]
    # 摆动高点确认后 trailing.top 被重置为枢轴值（不是历史滚动最高）
    assert high_obj["price"]["value"] == pytest.approx(103.0)
    # 锚点 = 枢轴 bar 的 openTime（idx 29），而不是最早那根 bar
    assert high_obj["anchorTime"] == bars[29]["openTime"]
    assert low_obj["price"]["value"] == pytest.approx(98.5)
    assert low_obj["anchorTime"] == bars[20]["openTime"]


def test_strong_weak_layer_can_be_switched_off() -> None:
    result = run_session(SMC_SOURCE, {"showStrongWeak": False}, _bars(600))
    assert _trailing(result) == {}


def test_structure_direction_filter_keeps_only_the_requested_kind() -> None:
    only_choch = run_session(
        SMC_SOURCE,
        {"swingLength": 2, "swingBullFilter": "CHoCH", "swingBearFilter": "CHoCH"},
        _bars(600),
    )
    swing_kinds = {
        o["type"]
        for o in only_choch["objects"]
        if o["type"] in ("bos", "choch") and o.get("scope") == "swing"
    }
    assert swing_kinds <= {"choch"}

    only_bos = run_session(
        SMC_SOURCE,
        {"swingLength": 2, "swingBullFilter": "BOS", "swingBearFilter": "BOS"},
        _bars(600),
    )
    bos_kinds = {
        o["type"]
        for o in only_bos["objects"]
        if o["type"] in ("bos", "choch") and o.get("scope") == "swing"
    }
    assert bos_kinds <= {"bos"}


def test_confluence_filter_drops_internal_breaks_against_the_swing_trend() -> None:
    bars = _irregular_bars()
    plain = run_session(SMC_SOURCE, {"swingLength": 5, "internalLength": 2, "maxStructureLines": 200}, bars)
    filtered = run_session(
        SMC_SOURCE,
        {"swingLength": 5, "internalLength": 2, "maxStructureLines": 200, "confluence": True},
        bars,
    )
    plain_internal = [o for o in plain["objects"] if o["type"] in ("bos", "choch") and o.get("scope") == "internal"]
    filtered_internal = [
        o for o in filtered["objects"] if o["type"] in ("bos", "choch") and o.get("scope") == "internal"
    ]
    assert plain_internal, "未开共振时应有内部结构"
    assert len(filtered_internal) <= len(plain_internal)
    # 共振开时，内部结构与摆动趋势（若存在）同向
    swing_trend = (filtered.get("state") or {}).get("swing", {}).get("trend")
    if swing_trend:
        for o in filtered_internal:
            assert (o["direction"] == "bullish") == (swing_trend > 0)


def _eq_objects(result: dict) -> list[dict]:
    return [o for o in result["objects"] if o["type"] in ("equalHighs", "equalLows")]


def test_equal_threshold_is_normalised_by_atr() -> None:
    """两次冲高相差 0.1：0.1*ATR（≈0.22）认作等高，0.005*ATR（≈0.011）认不出。"""
    from chart_fixtures_eq import equal_bars

    bars = equal_bars(110.0, 110.1, 100.0, 100.1, rounds=3)
    loose = run_session(
        SMC_SOURCE, {"swingLength": 2, "equalThreshold": 0.1, "equalBars": 3}, bars
    )
    tight = run_session(
        SMC_SOURCE, {"swingLength": 2, "equalThreshold": 0.005, "equalBars": 3}, bars
    )
    assert _eq_objects(loose), "0.1*ATR 的阈值下应识别出等高等低"
    assert _eq_objects(tight) == [], "阈值收紧到 0.005*ATR 后不应再识别等高等低"
    for obj in _eq_objects(loose):
        # TV 对齐：等高/等低是连接两个枢轴的点线段（price.value）
        assert obj["price"]["value"] > 0
        assert obj["style"]["lineStyle"] == "dotted"
        assert obj["meta"]["tolerancePct"] >= 0


def test_percent_fallback_when_threshold_is_zero() -> None:
    """equalThreshold=0 时退回旧的百分比模式（保证历史数据/旧参数仍可用）。"""
    bars = _bars(600)
    percent = run_session(
        SMC_SOURCE,
        {"swingLength": 2, "equalThreshold": 0.0, "equalTolerancePct": 5.0},
        bars,
    )
    strict = run_session(
        SMC_SOURCE,
        {"swingLength": 2, "equalThreshold": 0.0, "equalTolerancePct": 0.0},
        bars,
    )
    loose_count = len([o for o in percent["objects"] if o["type"] in ("equalHighs", "equalLows")])
    strict_count = len([o for o in strict["objects"] if o["type"] in ("equalHighs", "equalLows")])
    assert loose_count >= strict_count


def _gap_bars() -> list[dict[str, str]]:
    """平整行情 + 一根强力跳空 bar：必然形成 3 根缺口。"""
    bars = []
    for i in range(30):
        bars.append(
            make_bar(
                f"2026-03-{1 + i // 288:02d}T{(i // 12) % 24:02d}:{(i % 12) * 5:02d}:00Z",
                100.0,
                100.6,
                99.9,
                100.2,
                10.0,
            )
        )
    bars.append(
        make_bar("2026-03-01T02:30:00Z", 100.2, 102.4, 101.0, 102.0, 10.0)
    )
    bars.append(
        make_bar("2026-03-01T02:35:00Z", 102.0, 102.6, 101.6, 102.2, 10.0)
    )
    return bars


def test_fvg_auto_threshold_records_meta_and_filters_weak_gaps() -> None:
    bars = _gap_bars()
    off = run_session(SMC_SOURCE, {"swingLength": 2, "fvgAutoThreshold": False}, bars)
    on = run_session(SMC_SOURCE, {"swingLength": 2, "fvgAutoThreshold": True}, bars)
    off_fvgs = [o for o in off["objects"] if o["type"] in ("fvgUp", "fvgDown")]
    on_fvgs = [o for o in on["objects"] if o["type"] in ("fvgUp", "fvgDown")]
    assert off_fvgs, "关闭阈值时应照常产出缺口"
    assert on_fvgs is not None
    assert len(on_fvgs) <= len(off_fvgs), "Auto Threshold 只会收紧缺口条件"
    for obj in on_fvgs:
        assert obj["meta"]["autoThreshold"] is True
        assert obj["meta"]["threshold"] >= 0
        assert obj["meta"]["extendBars"] == 1
        assert obj["meta"]["hideLabel"] is True
        assert obj["meta"]["borderless"] is True
        assert obj["style"]["opacity"] == 0.30
        assert "label" not in obj

def test_bilingual_names_and_titles_carry_both_languages() -> None:
    """中英双语展示：指标名、序列名、事件名都同时带中文与英文。"""
    meta = validate_source(SMC_SOURCE)["meta"]
    assert "SMC" in meta["name"] and "Smart Money Concepts" in meta["name"]
    for series in meta["series"]:
        assert any("\u4e00" <= ch <= "\u9fff" for ch in series["title"]), series
        assert any("A" <= ch <= "z" for ch in series["title"]), series
    for event in meta["events"]:
        title = event["title"]
        assert any("\u4e00" <= ch <= "\u9fff" for ch in title), title
        assert any("A" <= ch <= "z" for ch in title), title

def test_levels_style_and_colour_are_configurable() -> None:
    """日/周/月高低：线型与颜色可配，标签按语言切 PDH/PWH/PMH。"""
    params = {p["key"]: p for p in validate_source(SMC_SOURCE)["meta"]["params"]}
    for key in ("dailyLevelsStyle", "weeklyLevelsStyle", "monthlyLevelsStyle"):
        assert params[key]["options"] == ["solid", "dashed", "dotted"], key
        assert params[key]["default"] == "solid"
    for key in ("dailyLevelsColor", "weeklyLevelsColor", "monthlyLevelsColor"):
        assert params[key]["type"] == "color"
    for key in ("showDailyLevels", "showWeeklyLevels", "showMonthlyLevels"):
        assert params[key]["default"] is True

    meta = validate_source(SMC_SOURCE)["meta"]
    # 52 个 TV 可见参数 + labelLang（display 组）+ 14 个 hidden 兼容参数
    assert len(meta["params"]) == 67


def test_labelswitch_and_label_size_reach_objects() -> None:
    # 结构字号按 scope 分别配置（TV 的 Internal / Swing Label Size）
    meta = validate_source(SMC_SOURCE)["meta"]
    params = {p["key"]: p for p in meta["params"]}
    assert params["internalLabelSize"]["default"] == "tiny"
    assert params["swingLabelSize"]["default"] == "small"

    result = run_session(
        SMC_SOURCE,
        {
            "swingLength": 5,
            "internalLength": 2,
            "labelLang": "en",
            "internalLabelSize": "normal",
            "swingLabelSize": "tiny",
            "maxStructureLines": 200,
        },
        _irregular_bars(),
    )
    structures = [o for o in result["objects"] if o["type"] in ("bos", "choch")]
    assert structures
    assert {o["label"] for o in structures} <= {"BOS", "CHoCH"}
    sizes = {o["scope"]: o["style"]["labelSize"] for o in structures}
    assert sizes.get("internal") == "normal"
    assert sizes.get("swing") == "tiny"

def test_zone_and_fvg_switches_and_colours() -> None:
    """区域开关/三色、FVG 开关/双色：关掉时不画对象，颜色取配置。"""
    params = {p["key"]: p for p in validate_source(SMC_SOURCE)["meta"]["params"]}
    assert params["showZones"]["default"] is True
    assert params["showFvgs"]["default"] is True
    for key in ("premiumColor", "equilibriumColor", "discountColor", "fvgBullColor", "fvgBearColor"):
        assert params[key]["type"] == "color", key

    from chart_fixtures_eq import equal_bars

    zone_bars = equal_bars(110.0, 110.0, 100.0, 100.0, rounds=1)
    plain = run_session(SMC_SOURCE, {"swingLength": 2}, zone_bars)
    assert [o for o in plain["objects"] if o["type"] in ("premiumZone", "discountZone", "equilibrium")]
    custom = run_session(
        SMC_SOURCE,
        {
            "swingLength": 2,
            "premiumColor": "#112233",
            "equilibriumColor": "#445566",
            "discountColor": "#778899",
        },
        zone_bars,
    )
    colours = {o["type"]: o["style"]["color"] for o in custom["objects"] if o["type"] in ("premiumZone", "discountZone", "equilibrium")}
    assert colours.get("premiumZone") == "#112233"
    assert colours.get("equilibrium") == "#445566"
    assert colours.get("discountZone") == "#778899"

    hidden = run_session(SMC_SOURCE, {"swingLength": 2, "showZones": False}, zone_bars)
    assert [o for o in hidden["objects"] if o["type"] in ("premiumZone", "discountZone", "equilibrium")] == []

    gap_result = run_session(SMC_SOURCE, {"swingLength": 2, "showFvgs": False}, _gap_bars())
    assert [o for o in gap_result["objects"] if o["type"] in ("fvgUp", "fvgDown")] == []

def test_internal_and_swing_structures_coexist_with_own_colours() -> None:
    """swing 与 internal 各自成对象（id 带 scope），且颜色/字号按各自配置。

    注意 internalLength 不能与 swingLength 相等：internal 被突破位与 swing 同价时
    会被 TV 的 ``internalHigh != swingHigh`` 条件整段跳过（对齐后不再重复画线）。
    """
    result = run_session(
        SMC_SOURCE,
        {
            "swingLength": 5,
            "internalLength": 2,
            "maxStructureLines": 200,
            "internalBullColor": "#111111",
            "swingBullColor": "#222222",
            "internalLabelSize": "normal",
            "swingLabelSize": "tiny",
        },
        _irregular_bars(),
    )
    structures = [
        o for o in result["objects"] if o["type"] in ("bos", "choch") and o["direction"] == "bullish"
    ]
    by_scope = {o["scope"]: o for o in structures}
    assert set(by_scope) == {"swing", "internal"}
    assert by_scope["internal"]["style"]["color"] == "#111111"
    assert by_scope["swing"]["style"]["color"] == "#222222"
    assert by_scope["internal"]["style"]["labelSize"] == "normal"
    assert by_scope["swing"]["style"]["labelSize"] == "tiny"
    assert ":internal:" in by_scope["internal"]["id"]
    assert ":swing:" in by_scope["swing"]["id"]


def test_internal_break_at_the_swing_level_is_skipped() -> None:
    """TV 对齐：internal 被突破位与 swing 同价时，该次内部突破不重复画结构线。"""
    bars = _irregular_bars()
    plain = run_session(
        SMC_SOURCE,
        {"swingLength": 5, "internalLength": 2, "maxStructureLines": 200},
        bars,
    )
    swing_structures = [o for o in plain["objects"] if o["type"] in ("bos", "choch") and o.get("scope") == "swing"]
    internal_structures = [o for o in plain["objects"] if o["type"] in ("bos", "choch") and o.get("scope") == "internal"]
    assert swing_structures, "swing 结构必须存在"
    assert internal_structures, "不同价位的内部突破必须照常画出内部结构"
    swing_levels = {(o["type"], o["price"]["value"], o["invalidateTime"]) for o in swing_structures}
    for o in internal_structures:
        # 内部结构线不得与摆动结构线同价同突破 bar 重复
        assert (o["type"], o["price"]["value"], o["invalidateTime"]) not in swing_levels, o["id"]

def test_fvg_timeframe_aggregates_and_only_confirms_on_bucket_close() -> None:
    """FVG 周期：设为 15m 后，缺口只在 15m 桶收完时出现，且比图表周期更少。"""
    params = {p["key"]: p for p in validate_source(SMC_SOURCE)["meta"]["params"]}
    assert params["fvgTimeframe"]["type"] == "timeframe"
    assert params["fvgTimeframe"]["default"] == ""

    # 60 根 5 分钟 bar，每根都向上跳空一点 → 图表周期几乎每根都有缺口
    bars = []
    price = 100.0
    for i in range(60):
        previous = price
        price += 1.0
        bars.append(
            make_bar(
                f"2026-04-{1 + i // 288:02d}T{(i // 12) % 24:02d}:{(i % 12) * 5:02d}:00Z",
                previous,
                price + 0.3,
                price - 0.1,
                price,
                10.0,
            )
        )
    chart = run_session(SMC_SOURCE, {"swingLength": 2, "fvgAutoThreshold": False}, bars)
    chart_fvgs = [o for o in chart["objects"] if o["type"] in ("fvgUp", "fvgDown")]
    htf = run_session(
        SMC_SOURCE,
        {"swingLength": 2, "fvgAutoThreshold": False, "fvgTimeframe": "15m"},
        bars,
    )
    htf_fvgs = [o for o in htf["objects"] if o["type"] in ("fvgUp", "fvgDown")]
    assert chart_fvgs, "图表周期应识别大量缺口"
    assert htf_fvgs, "15m 周期也应识别到缺口"
    assert len(htf_fvgs) <= len(chart_fvgs), "更高周期只会更少"
    # 聚合后的缺口锚点必须落在 15 分钟边界上
    for obj in htf_fvgs:
        minute = int(obj["anchorTime"][14:16])
        assert minute % 15 == 0, obj["anchorTime"]

def test_mode_present_keeps_only_the_most_recent_structure() -> None:
    """Mode：Historical 保留全部历史，Present 只保留最近一组（结构与摆动点都被压到很小）。"""
    bars = _bars(600)
    params = {"swingLength": 2, "showSwingsPoints": True}
    historical = run_session(SMC_SOURCE, dict(params, mode="Historical"), bars)
    present = run_session(SMC_SOURCE, dict(params, mode="Present"), bars)
    hist_structures = [o for o in historical["objects"] if o["type"] in ("bos", "choch")]
    present_structures = [o for o in present["objects"] if o["type"] in ("bos", "choch")]
    assert len(hist_structures) > 4
    assert 0 < len(present_structures) <= 2
    hist_pivots = [o for o in historical["objects"] if o["type"] in ("swingHigh", "swingLow")]
    present_pivots = [o for o in present["objects"] if o["type"] in ("swingHigh", "swingLow")]
    assert len(present_pivots) < len(hist_pivots)


def test_default_swing_length_50_works_past_warmup_60_and_drives_trailing_zones() -> None:
    """回归 1：默认参数 swingLength=50 下（>=120 根趋势行情）不再被 warmup=60 截断：
    能正确检测摆动枢轴、更新 swing.trend、生成 Strong/Weak High/Low 与基于 trailing 的溢价/均衡/折价区；
    且在摆动枢轴出现前不得用普通 K 线初始化 trailing 或回退 lastHigh/lastLow 生成区域。"""
    from datetime import datetime, timedelta, timezone

    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    # 构造明确的大周期摆动波（每段 > 55 根，让 default swingLength=50 完整触发低点→高点→向上突破）：
    # 0..19: 下跌至 idx=20 低点 100.0
    # 21..89: 反弹至 idx=90 高点 180.0（右侧 55 根均低于 180，于 idx=140 确认摆动高点）
    # 91..154: 回踩至 idx=155 低点 125.0
    # 156..235: 强势突破 180.0（触发摆动 BOS/CHoCH，更新 swing.trend=+1）并冲至 210.0
    closes = []
    for i in range(240):
        if i <= 20:
            c = 130.0 - i * 1.5
        elif i <= 90:
            c = 100.0 + (i - 20) * (80.0 / 70.0)
        elif i <= 155:
            c = 180.0 - (i - 90) * (55.0 / 65.0)
        else:
            c = 125.0 + (i - 155) * (85.0 / 84.0)
        closes.append(c)

    bars = []
    for i, c in enumerate(closes):
        o = closes[i - 1] if i > 0 else c
        h = max(o, c) + (2.0 if i == 90 else 0.4)
        l = min(o, c) - (2.0 if i in (20, 155) else 0.4)
        start = base + timedelta(days=i)
        end = start + timedelta(days=1)
        bars.append(
            make_bar(
                start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                round(o, 4),
                round(h, 4),
                round(l, 4),
                round(c, 4),
                100.0,
                close_time=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
        )

    # 在前 45 根（尚未达到 swingLength=50，任何摆动枢轴都不可能确认）不得伪造 trailing 或 zones
    early = run_session(SMC_SOURCE, None, bars[:45])
    assert _trailing(early) == {}, "摆动枢轴未确认前不得用普通 K 线初始化 trailing"
    assert [
        o for o in early["objects"] if o["type"] in ("premiumZone", "equilibrium", "discountZone")
    ] == [], "无 trailing 摆动区间时不得回退 lastHigh/lastLow 生成溢价折价区"

    # 全量 240 根（使用默认参数 None → swingLength=50）
    full = run_session(SMC_SOURCE, None, bars)
    assert full["state"]["swing"]["trend"] == 1
    swing_structs = [
        o for o in full["objects"] if o["type"] in ("bos", "choch") and o.get("scope") == "swing"
    ]
    assert swing_structs, "默认 swingLength=50 必须产出摆动结构突破"
    trailing = _trailing(full)
    assert set(trailing) == {"trailing-high", "trailing-low"}
    assert trailing["trailing-high"]["label"] == "Weak High"
    assert trailing["trailing-low"]["label"] == "Strong Low"
    assert trailing["trailing-high"]["price"]["value"] == pytest.approx(float(bars[-1]["high"]))
    assert trailing["trailing-low"]["price"]["value"] == pytest.approx(float(bars[155]["low"]))

    zones = {
        o["id"]: o
        for o in full["objects"]
        if o["type"] in ("premiumZone", "equilibrium", "discountZone")
    }
    assert set(zones) == {"zone:premium", "zone:equilibrium", "zone:discount"}
    expected_top = trailing["trailing-high"]["price"]["value"]
    expected_bottom = trailing["trailing-low"]["price"]["value"]
    assert zones["zone:premium"]["anchorTime"] == bars[155]["openTime"]
    assert zones["zone:premium"]["meta"]["rangeHigh"] == pytest.approx(expected_top)
    assert zones["zone:premium"]["meta"]["rangeLow"] == pytest.approx(expected_bottom)
    assert zones["zone:discount"]["price"]["bottom"] == pytest.approx(expected_bottom)