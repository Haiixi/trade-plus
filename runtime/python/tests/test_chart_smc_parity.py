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
    """规则锯齿：每 7 根里 4 涨 3 跌，保证既有摆动高点也有摆动低点。"""
    bars = []
    price = 100.0
    previous_close = price
    for i in range(count):
        price += 1.2 if i % 7 < 4 else -1.0
        # open 取上一根收盘：阴阳蜡烛都会出现，订单块的「反向蜡烛」才找得到。
        bars.append(
            make_bar(
                f"2026-01-{1 + i // 288:02d}T{(i // 12) % 24:02d}:{(i % 12) * 5:02d}:00Z",
                previous_close,
                max(price, previous_close) + 0.9,
                min(price, previous_close) - 0.9,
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
        expected_color = "#00B883" if o["direction"] == "bullish" else "#F23645"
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

    off = run_session(SMC_SOURCE, None, _zigzag(600))
    assert {o.get("label") for o in pivots(off)} == {None}, "Show Swings Points 默认关时不画摆动点标签"

    on = run_session(SMC_SOURCE, {"showSwingsPoints": True}, _zigzag(600))
    on_labels = {o.get("label") for o in pivots(on) if o.get("label")}
    assert on_labels, "打开后应出现摆动点标签"
    assert on_labels <= {"HH", "HL", "LH", "LL", "H", "L"}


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
    assert set(colours.values()) <= {"#00B883", "#F23645"}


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
    result = run_session(SMC_SOURCE, {"swingLength": 2}, _zigzag(600))
    blocks = _order_blocks(result)
    assert blocks, "expected order blocks on a trending zigzag"
    for ob in blocks:
        assert ob["meta"]["filter"] == "Atr"
        assert ob["meta"]["group"] == ob["scope"]
        assert ob["style"]["color"] == OB_COLOURS[(ob["direction"], ob["scope"])]
        assert ob["style"]["opacity"] == 0.18
        assert ob["label"] in {"OB", "订单块"}

    swing_only = run_session(
        SMC_SOURCE, {"swingLength": 2, "showInternalOb": False, "showSwingOb": True}, _zigzag(600)
    )
    swing_blocks = _order_blocks(swing_only)
    assert swing_blocks, "打开摆动订单块后应有 swing 组"
    for ob in swing_blocks:
        assert ob["scope"] == "swing"
        assert ob["style"]["color"] == OB_COLOURS[(ob["direction"], "swing")]


def test_close_mitigation_keeps_order_blocks_longer_than_high_low() -> None:
    """High/Low 用极值判定失效，Close 用收盘：同一段行情里 High/Low 更早删块。"""
    bars = _zigzag(600)
    high_low = {o["id"] for o in _order_blocks(run_session(SMC_SOURCE, {"swingLength": 2}, bars))}
    close_mode = {
        o["id"]
        for o in _order_blocks(
            run_session(SMC_SOURCE, {"swingLength": 2, "obMitigation": "Close"}, bars)
        )
    }
    assert close_mode, "close mode should still produce order blocks"
    assert high_low <= close_mode
    assert len(high_low) <= len(close_mode)