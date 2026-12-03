"""SMC 图表脚本的对象生命周期（登记表只增不删会撞宿主 2000 上限）。

覆盖（对应本次生命周期修复）：
1. 跨入新交易日后，上一组前日高低（base 与前视层）从结果中消失，只剩当前一组；
2. 摆动区间变化后，premiumZone/discountZone/equilibrium 各只剩 1 个，且是新区间的一组；
3. 摆动点被突破后带 invalidateTime 且等于突破 bar 的 openTime；
4. 结构对象满足 anchorTime=被突破摆动点时间、invalidateTime=突破 bar 的 openTime、
   firstVisibleTime=confirmTime（突破确认后才可见）；
5. maxSwingPoints / maxStructureLines 调小时，最旧的被淘汰、数量不超限；
   maxStructureLines=0 时不画结构对象但事件照发。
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
          "equalTolerancePct": 0.05, "maxFvgs": 8, "sessionOffsetHours": 0, "lookaheadPreview": 1,
          "showSwingsPoints": True}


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


def _trend_bars(count: int, segments: list[tuple[float, int, float]]) -> list[dict[str, str]]:
    """与 test_chart_smc_structure 相同形状的合成行情：分段直线趋势。"""
    rows: list[tuple[float, float, float, float, float]] = []
    for start, length, drift in segments:
        price = start
        for _ in range(length):
            open_price = price
            close_price = price + drift
            high = max(open_price, close_price) + 0.15
            low = min(open_price, close_price) - 0.15
            rows.append((open_price, high, low, close_price, 10.0))
            price = close_price
    rows = rows[:count]
    out = []
    for index, (open_price, high, low, close_price, volume) in enumerate(rows):
        hours = index // 12
        minutes = (index % 12) * 5
        open_time = "2026-01-01T%02d:%02d:00Z" % (hours, minutes)
        close_minutes = minutes + 5
        close_time = "2026-01-01T%02d:%02d:00Z" % (hours + close_minutes // 60, close_minutes % 60)
        out.append(make_bar(open_time, round(open_price, 4), round(high, 4), round(low, 4),
                            round(close_price, 4), volume, close_time=close_time))
    return out


# 先跌后涨再回落再涨：有摆动点、有 BOS/CHoCH、有订单块
SEGMENTS = [
    (110.0, 30, -0.20),
    (104.0, 20, 0.05),
    (103.0, 12, 0.45),
    (108.4, 10, -0.30),
    (105.4, 10, 0.50),
    (110.4, 14, -0.35),
    (105.5, 10, 0.60),
    (111.5, 22, -0.55),
]


# ---------------------------------------------------------------------------
# 1) 前日/周/月高低：只保留当前生效的一组


def test_prev_day_group_is_retracted_when_a_new_day_starts() -> None:
    day1_high, day1_low = 101.9, 99.1
    bars: list[dict[str, str]] = []
    for i in range(288):
        high = day1_high if i == 100 else 100.4
        low = day1_low if i == 140 else 99.6
        bars.append(_bar(i, 100.0, high, low, 100.0))
    # 第二天整天
    for i in range(288, 576):
        bars.append(_bar(i, 100.0, 100.6, 99.9, 100.2))
    # 跑完第二天：day1 的那组 prev:day（base + 前视层，共 4 条）在登记表里
    mid = run_session(SMC_SOURCE, PARAMS, bars[:576])
    mid_day = [o for o in mid["objects"] if ":day:" in o["id"]]
    assert len(mid_day) == 4
    assert len({o["id"].rsplit(":", 1)[-1] for o in mid_day}) == 1  # 同一周期 key
    # base 层锚点 = 周期内实际出现极值的 bar（TV drawLevels）；前视层锚点 = 桶首 bar
    mid_high = next(o for o in mid_day if o["id"].startswith("prev:day:high:"))
    mid_low = next(o for o in mid_day if o["id"].startswith("prev:day:low:"))
    assert mid_high["anchorTime"] == bars[100]["openTime"]
    assert mid_low["anchorTime"] == bars[140]["openTime"]
    assert all(
        o["anchorTime"] == bars[0]["openTime"] for o in mid_day if o["type"].endswith("Preview")
    )

    # 跨入第三天：day1 那组（base 与前视层）必须被撤销，只剩 day2 的一组
    for i in range(576, 576 + 12):
        bars.append(_bar(i, 100.0, 100.6, 99.9, 100.2))
    result = run_session(SMC_SOURCE, PARAMS, bars)
    day_objs = [o for o in result["objects"] if ":day:" in o["id"]]
    assert len(day_objs) == 4, [o["id"] for o in day_objs]
    assert all(o["anchorTime"] == bars[288]["openTime"] for o in day_objs)
    base_ids = {o["id"] for o in day_objs if not o["type"].endswith("Preview")}
    preview_ids = {o["id"] for o in day_objs if o["type"].endswith("Preview")}
    assert len(base_ids) == 2 and len(preview_ids) == 2
    # 前视层与 base 层一一对应（lookahead:prev:day:<side>:<key> ↔ prev:day:<side>:<key>）
    assert {pid.replace("lookahead:", "", 1) for pid in preview_ids} == base_ids
    # 周组不受日切换影响（同一周内不重发、不撤销）
    assert len([o for o in result["objects"] if ":week:" in o["id"]]) == 4


def test_prev_day_group_survives_inside_the_same_day() -> None:
    # 同一天内不重发也不撤销：整段第二天没有跨日 → 始终只有 day1 的一组
    bars = [_bar(i, 100.0, 100.6, 99.9, 100.2) for i in range(576)]
    result = run_session(SMC_SOURCE, PARAMS, bars)
    day_objs = [o for o in result["objects"] if ":day:" in o["id"]]
    assert len(day_objs) == 4
    assert all(o["anchorTime"] == bars[0]["openTime"] for o in day_objs)


# ---------------------------------------------------------------------------
# 2) 溢价/折价/均衡：只保留最近一个摆动区间的一组


def _range_bars() -> list[dict[str, str]]:
    """两个摆动区间：区间 A（低 98.5 → 高 104.0），随后更浅的低点 99.2 形成区间 B。

    上升/下降段保持单调，避免内部枢轴把区间搅乱：全程只有一次区间切换。"""
    rows: list[tuple[float, float, float, float]] = []
    # 平台期（20 根）
    rows += [(100.0, 100.5, 99.5, 100.0)] * 20
    # 低点 A：idx 20 low=98.5
    rows.append((100.0, 100.2, 98.5, 99.0))
    # 单调回升（idx 21-25），低点逐根抬高
    price = 99.0
    for _ in range(5):
        rows.append((price, price + 0.7, price, price + 0.5))
        price += 0.5
    # 冲高：idx 26 high=104.0
    rows.append((101.5, 104.0, 101.5, 103.5))
    # 高位平台（idx 27-32，high 全部相等且 < 104.0）
    rows += [(103.5, 103.8, 103.4, 103.6)] * 6
    # 单回落（idx 33-44），低点逐根走低但始终 > 99.2
    price = 103.6
    for step in range(12):
        close = price - 0.35
        rows.append((price, price + 0.05, close, close))
        price = close
    # 低点 B：idx 45 low=99.2
    rows.append((99.5, 99.6, 99.2, 99.4))
    # 单调回升（idx 46-52），低点逐根抬高且 > 99.2
    price = 99.4
    for _ in range(7):
        rows.append((price, price + 0.3, price, price + 0.2))
        price += 0.2
    bars = []
    for index, (open_, high, low, close) in enumerate(rows):
        start = BASE + timedelta(minutes=5 * index)
        bars.append(make_bar(start.strftime("%Y-%m-%dT%H:%M:%SZ"), round(open_, 6),
                             round(high, 6), round(low, 6), round(close, 6), 10.0))
    return bars


def test_zones_keep_only_the_latest_swing_range() -> None:
    bars = _range_bars()
    # 区间 B 的低点确认后（内部枢轴在 idx 45+2 确认）区间切换；取其后一段做 mid 检查
    mid = run_session(SMC_SOURCE, PARAMS, bars[:44])
    mid_zones = [o for o in mid["objects"] if o["type"] in ("premiumZone", "discountZone", "equilibrium")]
    assert len(mid_zones) == 3
    assert all(o["meta"]["rangeLow"] == pytest.approx(98.5) for o in mid_zones if o["type"] != "equilibrium")
    assert all(o["meta"]["rangeHigh"] == pytest.approx(104.0) for o in mid_zones if o["type"] != "equilibrium")

    result = run_session(SMC_SOURCE, PARAMS, bars)
    for obj_type in ("premiumZone", "discountZone", "equilibrium"):
        zones = [o for o in result["objects"] if o["type"] == obj_type]
        assert len(zones) == 1, (obj_type, [o["id"] for o in zones])
    premium = next(o for o in result["objects"] if o["type"] == "premiumZone")
    discount = next(o for o in result["objects"] if o["type"] == "discountZone")
    # 新的一组是区间 B（低 99.2），旧的一组（98.5）已被 trailing 重置替换
    assert premium["meta"]["rangeLow"] == pytest.approx(99.2)
    assert premium["meta"]["rangeHigh"] == pytest.approx(104.0)
    assert discount["meta"]["rangeLow"] == pytest.approx(99.2)
    # 固定 id 原地 upsert：zone:* 前缀、每个类型恰好一条
    assert premium["id"] == "zone:premium"
    assert discount["id"] == "zone:discount"
    equilibrium = next(o for o in result["objects"] if o["type"] == "equilibrium")
    assert equilibrium["id"] == "zone:equilibrium"
    # TV 5% 均衡窄带：0.525/0.475 权重的矩形（不再是中位虚线）
    top, bottom = 104.0, 99.2
    assert equilibrium["price"]["top"] == pytest.approx(0.525 * top + 0.475 * bottom)
    assert equilibrium["price"]["bottom"] == pytest.approx(0.525 * bottom + 0.475 * top)
    assert equilibrium["meta"]["borderless"] is True
    assert equilibrium["meta"]["labelPos"] == "rightMiddle"


# ---------------------------------------------------------------------------
# 3) + 4) 被突破的摆动点止于突破 bar；结构线是有限线段


def test_swept_swing_stops_at_the_break_bar() -> None:
    bars = _trend_bars(120, SEGMENTS)
    result = run_session(SMC_SOURCE, PARAMS, bars)
    swept = [o for o in result["objects"]
             if o["type"] in ("swingHigh", "swingLow")
             and (o.get("meta") or {}).get("strength") == "weak"]
    assert swept, "被突破的摆动点必须标记为 weak"
    by_time = {b["openTime"]: b for b in bars}
    for obj in swept:
        assert obj["invalidateTime"] in by_time, obj["id"]
        break_bar = by_time[obj["invalidateTime"]]
        # 突破 bar 的收盘价确实越过了该摆动点（方向一致）
        if obj["type"] == "swingHigh":
            assert float(break_bar["close"]) > obj["price"]["value"]
        else:
            assert float(break_bar["close"]) < obj["price"]["value"]
        # 线段止于突破 bar：锚点 < 失效时间
        assert obj["anchorTime"] < obj["invalidateTime"]


def test_structure_line_anchors_at_the_broken_swing_and_ends_at_the_break_bar() -> None:
    bars = _trend_bars(120, SEGMENTS)
    result = run_session(SMC_SOURCE, PARAMS, bars)
    structures = [o for o in result["objects"] if o["type"] in ("bos", "choch")]
    assert structures, "必须有结构对象"
    swept = {}
    for obj in result["objects"]:
        if obj["type"] in ("swingHigh", "swingLow") and (obj.get("meta") or {}).get("strength") == "weak":
            swept[(obj["scope"], obj["type"], obj["anchorTime"])] = obj
    for st in structures:
        # 无前视：不设 firstVisibleTime（由 confirmTime 表达「确认后出现」；若设
        # firstVisibleTime=confirmTime 会晚于 invalidateTime，前端可见区间为空不画）
        assert "firstVisibleTime" not in st
        assert st["invalidateTime"] is not None
        assert st["anchorTime"] < st["invalidateTime"]
        # 枢轴点对象只存在于 swing 级别（internal 枢轴不发对象），同价位的内部突破
        # 会被 TV 的 internalHigh != swingHigh 条件跳过，不产生重复结构线
        if st["scope"] != "swing":
            continue
        # 锚点 = 被突破摆动点的时间；失效时间 = 同一次突破的突破 bar openTime
        side_type = "swingHigh" if st["direction"] == "bullish" else "swingLow"
        level = swept.get((st["scope"], side_type, st["anchorTime"]))
        assert level is not None, (st["id"], st["anchorTime"])
        assert st["invalidateTime"] == level["invalidateTime"]
        assert st["price"]["value"] == pytest.approx(level["price"]["value"])


# ---------------------------------------------------------------------------
# 5) 数量上限：最旧的先被淘汰


def test_caps_evict_the_oldest_objects() -> None:
    bars = _trend_bars(120, SEGMENTS)
    reference = run_session(
        SMC_SOURCE, dict(PARAMS, maxSwingPoints=100, maxStructureLines=200), bars
    )
    ref_swing: dict[tuple[str, str], list[str]] = {}
    for obj in reference["objects"]:
        if obj["type"] in ("swingHigh", "swingLow"):
            ref_swing.setdefault((obj["type"], obj["scope"]), []).append(obj["id"])
    ref_structures = [o["id"] for o in reference["objects"] if o["type"] in ("bos", "choch")]
    assert ref_structures, "参考跑必须产出结构线"
    for ids in ref_swing.values():
        assert len(ids) > 2, "参考跑每个 (scope, side) 要有超过上限的摆动点"

    result = run_session(SMC_SOURCE, dict(PARAMS, maxSwingPoints=2, maxStructureLines=3), bars)
    # Strong/Weak 的 trailing 层是「每根 bar 原地更新」的常驻对象（id 固定），
    # 不参与摆动点/结构线的数量淘汰，单独排除后再校验上限语义。
    objects = [o for o in result["objects"] if not (o.get("meta") or {}).get("trailing")]
    for (obj_type, scope), ids in ref_swing.items():
        surviving = sorted(o["id"] for o in objects if o["type"] == obj_type and o.get("scope") == scope)
        # 只保留最近 2 个（与参考跑的创建顺序末尾一致），数量不超限
        assert surviving == sorted(ids[-2:]), (obj_type, scope, surviving, ids[-2:])
    surviving_structures = {o["id"] for o in objects if o["type"] in ("bos", "choch")}
    assert len(ref_structures) > 3
    assert surviving_structures == set(ref_structures[-3:])


def test_zero_structure_lines_keeps_events_and_swept_swings() -> None:
    bars = _trend_bars(120, SEGMENTS)
    result = run_session(SMC_SOURCE, dict(PARAMS, maxStructureLines=0), bars)
    assert [o for o in result["objects"] if o["type"] in ("bos", "choch")] == []
    # 事件与被扫摆动点不受影响
    assert any(e["kind"].startswith(("bos", "choch")) for e in result["events"])
    swept = [o for o in result["objects"]
             if o["type"] in ("swingHigh", "swingLow") and (o.get("meta") or {}).get("strength") == "weak"]
    assert swept
    for obj in swept:
        assert obj["invalidateTime"]


def test_meta_declares_the_lifecycle_params() -> None:
    meta = validate_source(SMC_SOURCE)["meta"]
    params = {p["key"]: p for p in meta["params"]}
    assert params["maxSwingPoints"]["default"] == 10
    assert params["maxSwingPoints"]["min"] == 1 and params["maxSwingPoints"]["max"] == 100
    assert params["maxStructureLines"]["default"] == 50
    assert params["maxStructureLines"]["min"] == 0 and params["maxStructureLines"]["max"] == 200
    assert params["maxEqualZones"]["default"] == 20
    assert params["maxEqualZones"]["min"] == 0 and params["maxEqualZones"]["max"] == 50
    # hidden 兼容参数照常声明（不在默认 TV 表单平铺显示）
    for key in ("maxSwingPoints", "maxStructureLines", "maxEqualZones", "lookaheadPreview"):
        assert params[key]["hidden"] is True, key
    # 参数数量：52 个 TV 可见参数 + labelLang + hidden 兼容参数，上限见 MAX_PARAMS
    assert 10 < len(params) <= 96


def test_equal_zones_cap_evicts_the_oldest() -> None:
    # 独立 leg(equalBars) 检测器：三次等高 + 三次等低 → 产出 4 条 EQH/EQL（超过上限 2）
    equal_segments = [
        (100.0, 30, 0.02),
        (100.6, 20, 0.20),
        (104.6, 8, -0.25),
        (102.6, 10, 0.20),
        (104.6, 8, -0.25),
        (102.6, 10, 0.20),
        (104.6, 8, -0.25),
        (102.6, 24, 0.25),
        (108.6, 12, -0.20),
    ]
    bars = _trend_bars(130, equal_segments)
    reference = run_session(SMC_SOURCE, dict(PARAMS, maxEqualZones=50), bars)
    ref_equal_ids = [o["id"] for o in reference["objects"]
                     if o["type"] in ("equalHighs", "equalLows")]
    assert len(ref_equal_ids) >= 3, "参考跑要有超过上限的等高/等低对象"

    result = run_session(SMC_SOURCE, dict(PARAMS, maxEqualZones=2), bars)
    equal = [o for o in result["objects"] if o["type"] in ("equalHighs", "equalLows")]
    # 只保留最近 2 条（与参考跑的创建顺序末尾一致），数量不超限
    assert sorted(o["id"] for o in equal) == sorted(ref_equal_ids[-2:])

    # maxEqualZones=0：不画等高/等低对象，事件照发
    zero = run_session(SMC_SOURCE, dict(PARAMS, maxEqualZones=0), bars)
    assert [o for o in zero["objects"] if o["type"] in ("equalHighs", "equalLows")] == []
    assert any(e["kind"] in ("eqhFormed", "eqlFormed") for e in zero["events"])


def test_order_block_pool_reveals_older_ob_and_allows_high_vol_breakout() -> None:
    """回归 2：突破柱本身高波动时 OB 不被跳过、带 extendRight=True；
    且 100-OB 池在较新 OB 失效后能露回旧未失效 OB 而不触发 deleted ID 复活错误。"""
    # 构造 3 次连续下跌的内部破位（形成 3 个看跌 OB，自上而下排列），随后强力反抽依次击穿最新的 OB
    bars: list[dict[str, str]] = []
    idx = 0
    price = 200.0
    # 热身稳态波动（小波幅，让 ATR/CMR 较小）
    for _ in range(30):
        bars.append(_bar(idx, price, price + 0.4, price - 0.4, price))
        idx += 1

    # 3 轮下跌台阶：每次回弹形成局部高/低点，再以高波动大阴线跌破前低创建看跌内部 OB
    for wave in range(3):
        # 下探形成低点
        for _ in range(4):
            o = price
            price -= 2.0
            bars.append(_bar(idx, o, o + 0.2, price - 0.3, price))
            idx += 1
        trough_low = price - 0.8
        bars.append(_bar(idx, price, price + 0.2, trough_low, price - 0.4))
        idx += 1
        # 反弹 4 根确认低点枢轴并形成局部高点
        bounce = price - 0.2
        for step in range(4):
            o = bounce
            bounce += 1.2
            h = bounce + (0.6 if step == 3 else 0.2)
            bars.append(_bar(idx, o, h, o - 0.1, bounce))
            idx += 1
        # 突破柱本身做成超大波幅高波动柱（range >= 2 * volatility），跌破 trough_low
        break_open = bounce
        break_close = trough_low - 3.0
        break_high = break_open + 0.2
        break_low = break_close - 6.0  # 极大下影制造高波动柱
        bars.append(_bar(idx, break_open, break_high, break_low, break_close))
        idx += 1
        price = break_close
        # 稳住 2 根避免马上反抽
        for _ in range(2):
            bars.append(_bar(idx, price, price + 0.3, price - 0.3, price - 0.2))
            price -= 0.2
            idx += 1

    params = {
        "swingLength": 50,
        "internalLength": 2,
        "showInternalOb": True,
        "internalObCount": 2,
        "obFilter": "Range",
        "obMitigation": "High/Low",
    }
    before_rally = run_session(SMC_SOURCE, params, bars)
    obs_before = [o for o in before_rally["objects"] if o["type"] == "orderBlock"]
    # 3 个看跌 OB 中，Top-2 展示，最旧的第 1 个被顶出隐藏在 100 池中
    assert len(obs_before) == 2
    assert len(before_rally["state"]["obPool"]["internal"]) >= 3
    for ob in obs_before:
        assert ob["meta"]["extendRight"] is True
        assert ob["scope"] == "internal"
        assert ob["direction"] == "bearish"

    # 取当前展示的最低（最新）那个看跌 OB 的 top，反抽刚好突破它但低于最旧 OB 的 bottom
    tops_before = sorted(o["price"]["top"] for o in obs_before)
    oldest_in_pool = before_rally["state"]["obPool"]["internal"][-1]
    assert oldest_in_pool["displayId"] is None
    assert oldest_in_pool["wasShown"] is True

    rally_target = tops_before[0] + 0.5
    assert rally_target < oldest_in_pool["top"]
    rally_bars = list(bars)
    rally_bars.append(_bar(idx, price, rally_target, price - 0.2, rally_target - 0.1))

    # 不得触发 deleted ID resurrection 错误，且旧 OB 必须以 :rN 新 ID 露回展示集
    after_rally = run_session(SMC_SOURCE, params, rally_bars)
    obs_after = [o for o in after_rally["objects"] if o["type"] == "orderBlock"]
    assert len(obs_after) == 2
    revealed = [o for o in obs_after if ":r" in o["id"]]
    assert revealed, [o["id"] for o in obs_after]
    assert revealed[0]["anchorTime"] == oldest_in_pool["anchorTime"]
    assert revealed[0]["meta"]["extendRight"] is True
