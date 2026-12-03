"""LuxAlgo SMC 对齐（第一批）：默认值、标签文案、线型/配色开关与可见性门控。

对照 `docs/handoff/indicator-strategy-chart/LUXALGO-SMC-SETTINGS.md` 的实测值：
- swingsLength = 50（旧默认 5）
- 结构标签 BOS / CHoCH，摆动点 HH/HL/LH/LL
- 内部结构虚线、摆动结构实线；多空颜色可配
- Color Candles 默认关；Monochrome 时多空同色
- Show Internal / Show Swing / Show Swings Points 三个开关生效
"""

from __future__ import annotations

from chart_testkit import make_bar
from tradepulse_runtime.chart_compute import run_session, validate_source
from tradepulse_runtime.chart_scripts import load_source

SMC_SOURCE = load_source("smc_structure")


def _zigzag(count: int) -> list[dict[str, str]]:
    """双尺度锯齿：19 根大波（内嵌短回撤）+ 严格局部极值影线，
    使 LuxAlgo 严格右窗口 leg(size) 在不同长度（2/5/50）下都能形成独立高低点。"""
    pattern = (
        1.2, 1.3, 1.4, -0.9, -0.8, 1.5, 1.6, 1.7, 1.8, -1.1,
        -1.3, -1.4, -1.5, 0.8, 0.9, -1.2, -1.3, -1.0, 1.4,
    )
    bars = []
    price = 100.0
    previous_close = price
    n = len(pattern)
    for i in range(count):
        delta = pattern[i % n]
        next_delta = pattern[(i + 1) % n]
        price += delta
        is_peak = delta > 0 and next_delta < 0
        is_trough = delta < 0 and next_delta > 0
        high_wick = 1.1 if is_peak else 0.3
        low_wick = 1.1 if is_trough else 0.3
        bars.append(
            make_bar(
                f"2026-01-{1 + i // 288:02d}T{(i // 12) % 24:02d}:{(i % 12) * 5:02d}:00Z",
                previous_close,
                max(price, previous_close) + high_wick,
                min(price, previous_close) - low_wick,
                price,
                10.0,
            )
        )
        previous_close = price
    return bars


def _objects(result: dict) -> list[dict]:
    return result["objects"]


def test_meta_declares_tv_defaults_and_bilingual_labels() -> None:
    meta = validate_source(SMC_SOURCE)["meta"]
    params = {p["key"]: p for p in meta["params"]}
    assert params["swingLength"]["default"] == 50
    assert params["colorCandles"]["default"] is False
    assert params["showInternal"]["default"] is True
    assert params["showSwing"]["default"] is True
    assert params["showSwingsPoints"]["default"] is False
    assert params["showStrongWeak"]["default"] is True
    assert params["internalStyle"]["default"] == "dashed"
    assert params["swingStyle"]["default"] == "solid"
    assert params["labelLang"]["default"] == "en"
    # 每个参数都有中英双语名
    for spec in meta["params"]:
        assert spec["labels"]["zh"] and spec["labels"]["en"], spec["key"]


def test_meta_params_follow_the_eight_tv_groups_in_order() -> None:
    """TV 6 张设置截图对齐：8 个分组、精确顺序与默认值；hidden 兼容参数不进 TV 表单。"""
    meta = validate_source(SMC_SOURCE)["meta"]
    specs = meta["params"]
    params = {p["key"]: p for p in specs}

    # 分组按 TV 出现顺序排列（8 个 TV 分组 + display + advanced 兼容组）
    group_order = []
    for spec in specs:
        if not group_order or group_order[-1] != spec["group"]:
            group_order.append(spec["group"])
    assert group_order == [
        "smart", "internal", "swing", "blocks", "equal", "fvg", "levels", "zones",
        "display", "advanced",
    ]

    group_titles = {
        "smart": {"zh": "聪明钱概念", "en": "SMART MONEY CONCEPTS"},
        "internal": {"zh": "实时内部结构", "en": "REAL TIME INTERNAL STRUCTURE"},
        "swing": {"zh": "实时摆动结构", "en": "REAL TIME SWING STRUCTURE"},
        "blocks": {"zh": "订单块", "en": "ORDER BLOCKS"},
        "equal": {"zh": "等高 / 等低", "en": "EQH/EQL"},
        "fvg": {"zh": "公允价值缺口", "en": "FAIR VALUE GAPS"},
        "levels": {"zh": "多周期高低点", "en": "HIGHS & LOWS MTF"},
        "zones": {"zh": "溢价与折价区", "en": "PREMIUM & DISCOUNT ZONES"},
        "display": {"zh": "显示", "en": "DISPLAY"},
    }
    tv_groups = set(group_titles) - {"display"}
    visible = [s for s in specs if s["group"] in tv_groups]
    # TV 表单 52 个可见参数（LuxAlgo SMC 的 52 项输入）
    assert len(visible) == 52
    for spec in specs:
        assert not spec.get("hidden") or spec["group"] == "advanced", spec["key"]
        if spec["group"] in group_titles:
            # 全部可见参数带 group/groupLabels/labels/tooltip（截图里的信息图标）
            assert spec["groupLabels"] == group_titles[spec["group"]], spec["key"]
            assert spec["labels"]["zh"] and spec["labels"]["en"], spec["key"]
            assert spec["tooltip"] and spec["tooltip"]["zh"] and spec["tooltip"]["en"], spec["key"]

    # 各组内的参数与顺序（与 6 张截图一一对应）
    def group_keys(group: str) -> list[str]:
        return [s["key"] for s in specs if s["group"] == group and not s.get("hidden")]

    assert group_keys("smart") == ["mode", "styleMode", "colorCandles"]
    assert group_keys("internal") == [
        "showInternal", "internalBullFilter", "internalBullColor",
        "internalBearFilter", "internalBearColor", "confluence", "internalLabelSize",
    ]
    assert group_keys("swing") == [
        "showSwing", "swingBullFilter", "swingBullColor", "swingBearFilter",
        "swingBearColor", "swingLabelSize", "showSwingsPoints", "swingLength",
        "showStrongWeak",
    ]
    assert group_keys("blocks") == [
        "showInternalOb", "internalObCount", "showSwingOb", "swingObCount",
        "obFilter", "obMitigation", "internalObBullColor", "internalObBearColor",
        "swingObBullColor", "swingObBearColor",
    ]
    assert group_keys("equal") == [
        "showEqualHighsLows", "equalBars", "equalThreshold", "equalLabelSize",
    ]
    assert group_keys("fvg") == [
        "showFvgs", "fvgAutoThreshold", "fvgTimeframe", "fvgBullColor",
        "fvgBearColor", "fvgExtend",
    ]
    assert group_keys("levels") == [
        "showDailyLevels", "dailyLevelsStyle", "dailyLevelsColor",
        "showWeeklyLevels", "weeklyLevelsStyle", "weeklyLevelsColor",
        "showMonthlyLevels", "monthlyLevelsStyle", "monthlyLevelsColor",
    ]
    assert group_keys("zones") == ["showZones", "premiumColor", "equilibriumColor", "discountColor"]

    # 截图默认值（输入 tab 从上到下）
    expected_defaults = {
        "mode": "Historical", "styleMode": "Colored", "colorCandles": False,
        "showInternal": True,
        "internalBullFilter": "All", "internalBullColor": "#089981",
        "internalBearFilter": "All", "internalBearColor": "#F23645",
        "confluence": False, "internalLabelSize": "tiny",
        "showSwing": True,
        "swingBullFilter": "All", "swingBullColor": "#089981",
        "swingBearFilter": "All", "swingBearColor": "#F23645",
        "swingLabelSize": "small", "showSwingsPoints": False, "swingLength": 50,
        "showStrongWeak": True,
        "showInternalOb": True, "internalObCount": 10,
        "showSwingOb": False, "swingObCount": 5,
        "obFilter": "Atr", "obMitigation": "High/Low",
        "internalObBullColor": "#3179F5", "internalObBearColor": "#F77C80",
        "swingObBullColor": "#1848CC", "swingObBearColor": "#B22833",
        "showEqualHighsLows": True, "equalBars": 3, "equalThreshold": 0.1,
        "equalLabelSize": "tiny",
        "showFvgs": True, "fvgAutoThreshold": True, "fvgTimeframe": "",
        "fvgBullColor": "#00FF68", "fvgBearColor": "#FF0008", "fvgExtend": 1,
        "showDailyLevels": True, "dailyLevelsStyle": "solid", "dailyLevelsColor": "#2962FF",
        "showWeeklyLevels": True, "weeklyLevelsStyle": "solid", "weeklyLevelsColor": "#2962FF",
        "showMonthlyLevels": True, "monthlyLevelsStyle": "solid", "monthlyLevelsColor": "#2962FF",
        "showZones": True, "premiumColor": "#F23645",
        "equilibriumColor": "#878B94", "discountColor": "#089981",
    }
    for key, value in expected_defaults.items():
        assert params[key]["default"] == value, key

    # TV 的 inline 组合（同一行控件）
    inlines = {
        "internalBullFilter": "ibull", "internalBullColor": "ibull",
        "internalBearFilter": "ibear", "internalBearColor": "ibear",
        "swingBullFilter": "sbull", "swingBullColor": "sbull",
        "swingBearFilter": "sbear", "swingBearColor": "sbear",
        "showSwingsPoints": "swings", "swingLength": "swings",
        "showInternalOb": "iob", "internalObCount": "iob",
        "showSwingOb": "sob", "swingObCount": "sob",
        "showDailyLevels": "daily", "dailyLevelsStyle": "daily", "dailyLevelsColor": "daily",
        "showWeeklyLevels": "weekly", "weeklyLevelsStyle": "weekly", "weeklyLevelsColor": "weekly",
        "showMonthlyLevels": "monthly", "monthlyLevelsStyle": "monthly", "monthlyLevelsColor": "monthly",
    }
    for key, inline in inlines.items():
        assert params[key]["inline"] == inline, key

    # hidden 兼容参数：后端照常接受与校验，但不在默认 TV 表单平铺
    hidden_keys = {s["key"] for s in specs if s.get("hidden")}
    assert hidden_keys == {
        "internalLength", "maxOrderBlocks", "equalTolerancePct", "maxFvgs",
        "sessionOffsetHours", "lookaheadPreview", "maxSwingPoints",
        "maxStructureLines", "maxEqualZones", "internalStyle", "swingStyle",
        "bullColor", "bearColor", "labelSize",
    }
    assert params["internalLength"]["default"] == 5
    assert params["maxOrderBlocks"]["default"] == 20
    assert params["maxFvgs"]["default"] == 12
    assert params["lookaheadPreview"]["default"] == 0
    assert params["maxStructureLines"]["default"] == 50
    assert params["maxEqualZones"]["default"] == 20
    # 参数总量在上限内
    assert len(specs) <= 96


def test_legacy_bull_bear_colors_fill_unchanged_scope_defaults() -> None:
    """旧 bullColor/bearColor 显式传入时只回填到仍为默认值的级别配色。"""
    bars = _zigzag(300)
    result = run_session(
        SMC_SOURCE, {"bullColor": "#123456", "swingLength": 2, "maxStructureLines": 50}, bars
    )
    bullish = [o for o in result["objects"] if o["type"] in ("bos", "choch") and o["direction"] == "bullish"]
    assert bullish
    assert {o["style"]["color"] for o in bullish} == {"#123456"}
    # 显式配置的级别颜色优先于旧参数
    overridden = run_session(
        SMC_SOURCE,
        {
            "bullColor": "#123456", "swingBullColor": "#223344",
            "swingLength": 5, "internalLength": 2, "maxStructureLines": 200,
        },
        _zigzag(600),
    )
    for o in overridden["objects"]:
        if o["type"] in ("bos", "choch") and o["direction"] == "bullish":
            assert o["style"]["color"] == ("#223344" if o["scope"] == "swing" else "#123456")


def test_structure_labels_are_bos_and_choch_with_line_styles() -> None:
    result = run_session(SMC_SOURCE, None, _zigzag(600))
    structures = [o for o in _objects(result) if o["type"] in ("bos", "choch")]
    assert structures, "expected at least one structure object"
    labels = {o["label"] for o in structures}
    assert labels <= {"BOS", "CHoCH"}
    for o in structures:
        style = o["style"]
        expected_line = "dashed" if o["scope"] == "internal" else "solid"
        assert style["lineStyle"] == expected_line, (o["scope"], style)
        expected_color = "#089981" if o["direction"] == "bullish" else "#F23645"
        assert style["color"] == expected_color


def test_chinese_labels_when_label_lang_is_zh() -> None:
    result = run_session(SMC_SOURCE, {"labelLang": "zh"}, _zigzag(600))
    structures = [o for o in _objects(result) if o["type"] in ("bos", "choch")]
    assert structures
    assert {o["label"] for o in structures} <= {"突破", "反转"}


def test_swing_points_labels_hh_hl_lh_ll_toggle() -> None:
    def pivots(result: dict) -> list[dict]:
        return [
            o
            for o in _objects(result)
            if o["type"].startswith("swing") and not (o.get("meta") or {}).get("trailing")
        ]

    # Show Swings Points 默认关：不发枢轴对象，更不会画满横线
    off = run_session(SMC_SOURCE, None, _zigzag(600))
    assert pivots(off) == [], "Show Swings Points 默认关时不发摆动点对象"

    on = run_session(SMC_SOURCE, {"showSwingsPoints": True, "swingLength": 2}, _zigzag(600))
    on_pivots = pivots(on)
    on_labels = {o.get("label") for o in on_pivots if o.get("label")}
    assert on_labels, "打开后应出现摆动点标签"
    assert on_labels <= {"HH", "HL", "LH", "LL", "H", "L"}
    for o in on_pivots:
        # pointOnly：前端只画干净的枢轴文字标签，不画贯穿全图的横线
        assert (o.get("meta") or {}).get("pointOnly") is True


STRUCTURE_TYPES = ("bos", "choch", "swingHigh", "swingLow", "equalHighs", "equalLows")


def _structure_objects(result: dict, scope: str) -> list[dict]:
    return [
        o
        for o in _objects(result)
        if o["type"] in STRUCTURE_TYPES
        and o.get("scope") == scope
        and not (o.get("meta") or {}).get("trailing")
    ]


def test_visibility_toggles_hide_scopes() -> None:
    no_internal = run_session(
        SMC_SOURCE, {"showInternal": False, "showSwing": True, "swingLength": 2}, _zigzag(600)
    )
    assert not _structure_objects(no_internal, "internal")
    assert _structure_objects(no_internal, "swing")

    no_swing = run_session(
        SMC_SOURCE, {"showSwing": False, "showInternal": True, "swingLength": 2}, _zigzag(600)
    )
    assert not _structure_objects(no_swing, "swing")
    assert _structure_objects(no_swing, "internal")


def test_monochrome_style_collapses_direction_colours() -> None:
    result = run_session(SMC_SOURCE, {"styleMode": "Monochrome"}, _zigzag(600))
    structures = [o for o in _objects(result) if o["type"] in ("bos", "choch")]
    assert structures
    assert {o["style"]["color"] for o in structures} == {"#787B86"}


def test_colour_candles_off_by_default_and_on_when_enabled() -> None:
    default = run_session(SMC_SOURCE, None, _zigzag(600))
    assert default.get("candleColors") == {}

    # 锯齿行情在默认 swingLength=50 下不会产生摆动破位，这里用短长度让趋势真正翻转。
    enabled = run_session(SMC_SOURCE, {"colorCandles": True, "swingLength": 2}, _zigzag(600))
    colours = enabled.get("candleColors") or {}
    assert colours, "打开 Color Candles 后应逐 bar 给出颜色"
    assert set(colours.values()) <= {"#089981", "#F23645"}


def test_meta_declares_order_block_and_fvg_settings() -> None:
    meta = validate_source(SMC_SOURCE)["meta"]
    params = {p["key"]: p for p in meta["params"]}
    assert params["obFilter"]["default"] == "Atr"
    assert params["obFilter"]["options"] == ["Atr", "Range"]
    assert params["obMitigation"]["default"] == "High/Low"
    assert params["obMitigation"]["options"] == ["High/Low", "Close"]
    assert params["fvgAutoThreshold"]["default"] is True
    assert params["fvgExtend"]["default"] == 1


def _order_blocks(result: dict) -> list[dict]:
    return [o for o in _objects(result) if o["type"] == "orderBlock"]


OB_COLOURS = {
    ("bullish", "internal"): "#3179F5",
    ("bearish", "internal"): "#F77C80",
    ("bullish", "swing"): "#1848CC",
    ("bearish", "swing"): "#B22833",
}


def test_order_blocks_record_filter_and_style() -> None:
    # 默认内部订单块开着、摆动关着：只应出现 internal 组，颜色取内部组的配色。
    result = run_session(SMC_SOURCE, {"swingLength": 10, "internalLength": 2}, _zigzag(600))
    blocks = _order_blocks(result)
    assert blocks, "expected order blocks on a trending zigzag"
    for ob in blocks:
        assert ob["meta"]["filter"] == "Atr"
        assert ob["meta"]["group"] == ob["scope"]
        assert ob["meta"]["hideLabel"] is True
        assert ob["meta"]["borderless"] is True
        assert ob["meta"]["extendRight"] is True
        assert ob["style"]["color"] == OB_COLOURS[(ob["direction"], ob["scope"])]
        assert ob["style"]["opacity"] == 0.20
        # 干净的半透明矩形：不堆叠多余文字
        assert "label" not in ob

    swing_only = run_session(
        SMC_SOURCE, {"swingLength": 10, "showInternalOb": False, "showSwingOb": True}, _zigzag(600)
    )
    swing_blocks = _order_blocks(swing_only)
    assert swing_blocks, "打开摆动订单块后应有 swing 组"
    for ob in swing_blocks:
        assert ob["scope"] == "swing"
        assert ob["meta"]["extendRight"] is True
        assert ob["style"]["color"] == OB_COLOURS[(ob["direction"], "swing")]


def test_close_mitigation_keeps_order_blocks_longer_than_high_low() -> None:
    """High/Low 用极值判定失效，Close 用收盘：同一段行情里 High/Low 更早删块。"""
    bars = _zigzag(600)
    hl_res = run_session(SMC_SOURCE, {"swingLength": 10, "internalLength": 2}, bars)
    cl_res = run_session(
        SMC_SOURCE, {"swingLength": 10, "internalLength": 2, "obMitigation": "Close"}, bars
    )
    high_low_pool = {ob["baseId"] for ob in hl_res["state"]["obPool"]["internal"]}
    close_pool = {ob["baseId"] for ob in cl_res["state"]["obPool"]["internal"]}
    assert _order_blocks(cl_res), "close mode should still produce order blocks"
    assert high_low_pool <= close_pool
    assert len(high_low_pool) <= len(close_pool)


def test_internal_ob_count_is_not_truncated_by_the_legacy_cap() -> None:
    """internalObCount（默认 10）与 swingObCount（默认 5）各自独立计数。

    旧默认 maxOrderBlocks=6 会把内部订单块截断成 6 个；TV 对齐后默认 20 只作
    全局兜底，显式调小仍然生效。"""
    bars = _zigzag(600)
    default_run = run_session(
        SMC_SOURCE, {"swingLength": 50, "internalLength": 2, "maxStructureLines": 200}, bars
    )
    internal_blocks = [
        o for o in _order_blocks(default_run) if o["meta"]["group"] == "internal"
    ]
    # 行情要能产出超过旧上限 6 的内部订单块，测试才有区分度
    assert len(internal_blocks) > 6, len(internal_blocks)
    assert len(internal_blocks) <= 10  # internalObCount 默认 10

    capped = run_session(
        SMC_SOURCE,
        {"swingLength": 50, "internalLength": 2, "maxStructureLines": 200, "maxOrderBlocks": 6},
        bars,
    )
    assert len(_order_blocks(capped)) <= 6, "显式调小 maxOrderBlocks 时仍作兜底上限"

    swing_only = run_session(
        SMC_SOURCE,
        {
            "swingLength": 5, "internalLength": 2, "maxStructureLines": 200,
            "showInternalOb": False, "showSwingOb": True,
        },
        bars,
    )
    swing_blocks = [o for o in _order_blocks(swing_only) if o["meta"]["group"] == "swing"]
    assert swing_blocks
    assert len(swing_blocks) <= 5  # swingObCount 默认 5
    assert all(o["meta"]["group"] == "swing" for o in _order_blocks(swing_only))