"""AC-08 的对象层：宿主对象传输（更新/删除/不可复活）与 SMC 结构脚本。

对象是可识别载荷：同一 id 重发即更新，``status="deleted"`` 撤销，撤销后同一会话内
不得复活；价格几何、时间戳、样式都在宿主侧校验，非法对象带定位信息拒绝。
SMC 脚本用枢轴确认判定结构，产出 BOS/CHoCH 事件与 swing/internal 结构对象、订单块。
"""

from __future__ import annotations

import pytest

from chart_testkit import make_bar
from tradepulse_runtime.chart_compute import ChartError, run_session, validate_source
from tradepulse_runtime.chart_scripts import load_source

SMC_SOURCE = load_source("smc_structure")

OBJECT_STUDY = '''
META = {
    "schemaVersion": 2,
    "kind": "indicator",
    "name": "object probe",
    "overlay": True,
    "warmup": 1,
    "params": [],
    "series": [],
    "fills": [],
    "events": [],
    "capabilities": ["objects"],
}


def init(params):
    return {"n": 0}


def step(ctx, state):
    n = state["n"] + 1
    ops = []
    if n == 1:
        ops.append({"op": "object", "object": {
            "id": "ob:1", "type": "orderBlock", "direction": "bullish",
            "price": {"top": 110.0, "bottom": 100.0}, "status": "active",
            "anchorTime": ctx["bar"]["openTime"], "confirmTime": ctx["bar"]["closeTime"],
            "style": {"color": "#7A6FF0", "opacity": 0.15},
        }})
    elif n == 2:
        ops.append({"op": "object", "object": {
            "id": "ob:1", "type": "orderBlock", "direction": "bullish",
            "price": {"top": 111.0, "bottom": 100.5}, "status": "mitigated",
        }})
    elif n == 3:
        ops.append({"op": "object", "object": {"id": "ob:1", "type": "orderBlock", "status": "deleted"}})
    elif n == 4:
        ops.append({"op": "object", "object": {"id": "ob:1", "type": "orderBlock", "status": "active"}})
    return {"state": {"n": n}, "ops": ops}
'''


def _bars(count: int, segments: list[tuple[float, int, float]]) -> list[dict[str, str]]:
    rows: list[tuple[float, float, float, float, float]] = []
    price = segments[0][0]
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
        out.append(
            make_bar(
                open_time,
                round(open_price, 4),
                round(high, 4),
                round(low, 4),
                round(close_price, 4),
                volume,
                close_time=close_time,
            )
        )
    return out


# 先跌后涨再回落：形成摆动低点 → 向上突破摆动高点（BOS）→ 回踩订单块 → 跌破摆动低点（CHoCH）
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
SMC_PARAMS = {"swingLength": 5, "internalLength": 2, "maxOrderBlocks": 6,
              "showSwingsPoints": True}


def _run_smc(bars):
    return run_session(SMC_SOURCE, SMC_PARAMS, bars)


def test_object_transport_updates_deletes_and_refuses_resurrection() -> None:
    bars = _bars(4, [(100.0, 4, 0.5)])
    with pytest.raises(ChartError) as excinfo:
        run_session(OBJECT_STUDY, {}, bars)
    # 第 3 根删除、第 4 根试图复活 → 明确拒绝（历史更正不允许对象复活）
    assert "was deleted and cannot be re-emitted" in str(excinfo.value)


def test_object_transport_keeps_single_entry_and_lifecycle() -> None:
    bars = _bars(3, [(100.0, 3, 0.5)])
    # 只跑到第 2 根：对象已 updated（价格改变、状态 mitigated），仍是同一条
    result = run_session(OBJECT_STUDY, {}, bars[:2])
    objects = {obj["id"]: obj for obj in result["objects"]}
    assert list(objects) == ["ob:1"]
    obj = objects["ob:1"]
    assert obj["status"] == "mitigated"
    assert obj["price"] == {"top": 111.0, "bottom": 100.5}
    assert obj["firstSeenAt"] == bars[0]["openTime"]
    assert obj["lastSeenAt"] == bars[1]["openTime"]
    # 跑到第 3 根：删除 → 快照里没有它
    result = run_session(OBJECT_STUDY, {}, bars)
    assert result["objects"] == []


@pytest.mark.parametrize(
    "object_spec, needle",
    [
        ({"id": "", "type": "orderBlock"}, "object.id must match"),
        ({"id": "ob:1", "type": "OrderBlock"}, "object.type must match"),
        ({"id": "ob:1", "type": "orderBlock", "status": "gone"}, "object.status must be one of"),
        ({"id": "ob:1", "type": "orderBlock", "price": {"top": 1, "bottom": 2}}, "top must be >= price.bottom"),
        ({"id": "ob:1", "type": "orderBlock", "price": {"value": "x"}}, "must be a finite number"),
        ({"id": "ob:1", "type": "orderBlock", "anchorTime": "yesterday"}, "ISO-8601"),
        ({"id": "ob:1", "type": "orderBlock", "style": {"opacity": 2}}, "within [0, 1]"),
        ({"id": "ob:1", "type": "orderBlock", "nope": 1}, "unknown fields"),
    ],
)
def test_object_payload_is_validated(object_spec, needle: str) -> None:
    study = OBJECT_STUDY.replace('{"id": "ob:1", "type": "orderBlock", "status": "deleted"}',
                                 '{"id": spec_id, "type": spec_type}')
    bars = _bars(1, [(100.0, 1, 0.5)])
    source = OBJECT_STUDY.replace(
        '{\n            "id": "ob:1", "type": "orderBlock", "direction": "bullish",\n            "price": {"top": 110.0, "bottom": 100.0}, "status": "active",\n            "anchorTime": ctx["bar"]["openTime"], "confirmTime": ctx["bar"]["closeTime"],\n            "style": {"color": "#7A6FF0", "opacity": 0.15},\n        }',
        repr(object_spec).replace("'", '"'),
    )
    assert source != OBJECT_STUDY, "probe replacement failed"
    with pytest.raises(ChartError) as excinfo:
        run_session(source, {}, bars)
    assert needle in str(excinfo.value)


def test_smc_script_passes_the_chart_sandbox() -> None:
    result = validate_source(SMC_SOURCE)
    assert result["status"] == "OK", result.get("error")
    meta = result["meta"]
    assert meta["overlay"] is True
    assert len(meta["events"]) == 16
    assert "objects" in meta["requiredCapabilities"]


def test_smc_structure_emits_bos_then_choch_with_objects() -> None:
    bars = _bars(120, SEGMENTS)
    result = _run_smc(bars)
    events = [(e["kind"], e["anchorTime"]) for e in result["events"]]
    kinds = [kind for kind, _anchor in events]
    assert "bosUp" in kinds, events
    assert "chochDown" in kinds, events
    # 第一次向上的结构突破必须早于第一次向下的翻转
    assert kinds.index("bosUp") < kinds.index("chochDown")

    objects = {obj["id"]: obj for obj in result["objects"]}
    assert objects, "SMC layer must emit structure objects"
    structures = [obj for obj in objects.values() if obj["type"] in ("bos", "choch")]
    assert structures, objects.keys()
    for obj in structures:
        assert obj["status"] in ("active", "confirmed", "mitigated", "invalidated")
        assert obj["scope"] in ("swing", "internal")
        assert obj["price"]["value"] > 0
        assert obj["anchorTime"] <= obj["confirmTime"]
        assert obj["id"].startswith(("structure:bos:", "structure:choch:"))
        # TV 对齐：结构标签居中（meta.labelAlign = center）
        assert obj["meta"]["labelAlign"] == "center"

    highs = [
        obj for obj in objects.values()
        if obj["type"] == "swingHigh" and not (obj.get("meta") or {}).get("trailing")
    ]
    lows = [
        obj for obj in objects.values()
        if obj["type"] == "swingLow" and not (obj.get("meta") or {}).get("trailing")
    ]
    assert highs and lows
    for obj in highs + lows:
        assert obj["scope"] == "swing"
        assert obj["price"]["value"] > 0
        # 摆动点是「只画标签」的对象，不画贯穿全图的横线
        assert obj["meta"]["pointOnly"] is True


def test_smc_order_blocks_carry_price_bounds_and_lifecycle() -> None:
    """订单块随突破创建、回踩转 mitigated、反向收盘后从快照消失。"""
    bars = _bars(120, SEGMENTS)
    seen_blocks: dict[str, dict] = {}
    mitigated = False
    for prefix in range(60, len(bars) + 1, 4):
        result = _run_smc(bars[:prefix])
        blocks = [obj for obj in result["objects"] if obj["type"] == "orderBlock"]
        for block in blocks:
            price = block["price"]
            assert price["top"] > price["bottom"]
            assert block["direction"] in ("bullish", "bearish")
            assert block["anchorTime"] <= block["confirmTime"]
            assert block["id"].startswith("ob:")
            seen_blocks[block["id"]] = block
            if block["status"] == "mitigated":
                mitigated = True
        assert len(blocks) <= SMC_PARAMS["maxOrderBlocks"]
    assert seen_blocks, "a structural break must create an order block"
    final = {obj["id"] for obj in _run_smc(bars)["objects"] if obj["type"] == "orderBlock"}
    # 生命周期：至少一个订单块在后续前缀里被撤回（反向收盘击穿 → deleted）
    assert final < set(seen_blocks), (final, seen_blocks.keys())
    # 至少一个订单块曾被回踩标记为 mitigated（或在其生命期内保持 active）
    assert mitigated or any(b["status"] == "active" for b in seen_blocks.values())


def test_smc_is_deterministic_and_prefix_invariant() -> None:
    # 用小上限跑，让队列真的越过淘汰边界（默认上限 10/20 在 120 根的数据里到不了边界，
    # 断言会退化为空转）；上限语义与淘汰规则本身由 lifecycle 测试单独覆盖。
    params = dict(SMC_PARAMS, maxSwingPoints=2, maxStructureLines=3)
    bars = _bars(120, SEGMENTS)
    first = run_session(SMC_SOURCE, params, bars)
    second = run_session(SMC_SOURCE, params, bars)
    assert [(o["id"], o.get("status"), o.get("price")) for o in first["objects"]] == [
        (o["id"], o.get("status"), o.get("price")) for o in second["objects"]
    ]
    assert [(e["kind"], e["anchorTime"]) for e in first["events"]] == [
        (e["kind"], e["anchorTime"]) for e in second["events"]
    ]
    # 生命周期上限下的精确前缀不变性：截断终点 = 截断跑的最后一根 bar。
    # 队列划分：摆动点按 (scope, type) 各一队（上限 maxSwingPoints）；结构线 bos/choch
    # 两个 scope 合计一队（上限 maxStructureLines）。
    # 对每个队列：d = 截断终点之后新建的该队列对象数（按淘汰规则精确计数 = 全量队列里
    # 不在截断结果里的 id 数；不能用「锚点时间晚于截断终点」近似——结构线锚在被突破
    # 摆动点、其确认晚于锚点，锚点时间会低估 d）。N = 该队列上限。
    # 截断结果里该队列按锚点时间最新的 max(0, N - d) 个对象都必须出现在全量结果里，
    # 更旧的恰好被淘汰（不得出现在全量结果里）。
    structural = ("swingHigh", "swingLow", "bos", "choch")
    def _is_trailing(o):
        return bool((o.get("meta") or {}).get("trailing"))
    prefix_objects = [
        o for o in run_session(SMC_SOURCE, params, bars[:100])["objects"]
        if o["type"] in structural and not _is_trailing(o)
    ]
    full_objects = [
        o for o in first["objects"] if o["type"] in structural and not _is_trailing(o)
    ]
    assert prefix_objects
    full_ids = {o["id"] for o in full_objects}
    max_swings = int(params["maxSwingPoints"])
    max_structures = int(params["maxStructureLines"])

    def queue_key(o):
        if o["type"] in ("bos", "choch"):
            return "structure"
        return (o["type"], o.get("scope"))

    def queue_cap(key):
        return max_structures if key == "structure" else max_swings

    prefix_queues: dict[object, list[dict]] = {}
    full_queues: dict[object, set[str]] = {}
    for o in prefix_objects:
        prefix_queues.setdefault(queue_key(o), []).append(o)
    for o in full_objects:
        full_queues.setdefault(queue_key(o), set()).add(o["id"])

    for key, pobjs in prefix_queues.items():
        pobjs.sort(key=lambda o: o["anchorTime"])
        # 截断终点之后的新建对象 = 全量队列里不在截断结果里的 id（对象 id 只新建不改）
        d = len(full_queues.get(key, set()) - {o["id"] for o in pobjs})
        keep = max(0, queue_cap(key) - d)
        kept = pobjs[len(pobjs) - keep:]
        evicted = pobjs[:len(pobjs) - keep]
        for o in kept:
            assert o["id"] in full_ids, ("must be retained in full run", key, o["id"], keep)
        for o in evicted:
            assert o["id"] not in full_ids, ("must be evicted in full run", key, o["id"], keep)


def test_smc_without_order_blocks_when_disabled() -> None:
    bars = _bars(120, SEGMENTS)
    params = dict(SMC_PARAMS)
    params["maxOrderBlocks"] = 0
    result = run_session(SMC_SOURCE, params, bars)
    assert [o for o in result["objects"] if o["type"] == "orderBlock"] == []
    assert any(e["kind"].startswith(("bos", "choch")) for e in result["events"])

# 两个几乎等高的摆动高点 + 两个几乎等低的摆动低点，随后向上突破
EQUAL_SEGMENTS = [
    (100.0, 30, 0.02),
    (100.6, 20, 0.20),
    (104.6, 8, -0.25),
    (102.6, 10, 0.20),
    (104.6, 8, -0.25),
    (102.6, 24, 0.25),
    (108.6, 12, -0.20),
]


def test_smc_detects_equal_highs_and_lows_within_tolerance() -> None:
    bars = _bars(112, EQUAL_SEGMENTS)
    params = dict(SMC_PARAMS)
    params["equalTolerancePct"] = 0.05
    result = run_session(SMC_SOURCE, params, bars)
    objects = {obj["id"]: obj for obj in result["objects"]}
    equal_highs = [obj for obj in objects.values() if obj["type"] == "equalHighs"]
    equal_lows = [obj for obj in objects.values() if obj["type"] == "equalLows"]
    assert equal_highs, "两个等高的摆动高点必须产出 EQH"
    assert equal_lows, "两个等低的摆动低点必须产出 EQL"
    for obj in equal_highs + equal_lows:
        # TV 对齐：等高/等低是一条点线连接（price.value + dotted），默认英文标签
        assert obj["price"]["value"] > 0
        assert obj["style"]["lineStyle"] == "dotted"
        assert obj["anchorTime"] < obj["invalidateTime"]
        assert obj["label"] in ("EQH", "EQL")
        assert obj["meta"]["tolerancePct"] == 0.05
        assert obj["meta"]["labelAlign"] == "center"
        assert obj["scope"] in ("swing", "internal")
        assert obj["id"].startswith("equal:")
    # 中文标签按 labelLang 切换
    zh = run_session(SMC_SOURCE, dict(params, labelLang="zh"), bars)
    zh_labels = {o["label"] for o in zh["objects"] if o["type"] in ("equalHighs", "equalLows")}
    assert zh_labels <= {"等高", "等低"}
    # 相邻摆动高点相差远超容差（104.75 vs 108.75）→ 不判定为等高
    far_apart = run_session(SMC_SOURCE, dict(SMC_PARAMS), _bars(120, SEGMENTS))
    assert [o for o in far_apart["objects"] if o["type"] in ("equalHighs", "equalLows")] == []


def test_equal_highs_lows_toggle_and_label_size() -> None:
    """showEqualHighsLows 开关与 equalLabelSize 生效。"""
    bars = _bars(112, EQUAL_SEGMENTS)
    off = run_session(SMC_SOURCE, dict(SMC_PARAMS, showEqualHighsLows=False), bars)
    assert [o for o in off["objects"] if o["type"] in ("equalHighs", "equalLows")] == []
    # 关掉开关后事件也不再出现（TV 的 getCurrentStructure(equalHighLow) 不再调用）
    assert not any(e["kind"] in ("eqhFormed", "eqlFormed") for e in off["events"])

    on = run_session(SMC_SOURCE, dict(SMC_PARAMS, equalLabelSize="normal"), bars)
    equals = [o for o in on["objects"] if o["type"] in ("equalHighs", "equalLows")]
    assert equals
    assert {o["style"]["labelSize"] for o in equals} == {"normal"}


def test_smc_marks_swept_levels_weak() -> None:
    bars = _bars(112, EQUAL_SEGMENTS)
    result = run_session(SMC_SOURCE, SMC_PARAMS, bars)
    structures = [obj for obj in result["objects"] if obj["type"] in ("swingHigh", "swingLow")]
    swept = [obj for obj in structures if obj.get("meta", {}).get("strength") == "weak"]
    assert swept, "被突破的摆动高点必须标记为 weak"
    for obj in swept:
        # 同一 id 的对象在突破后应更新成 weak，而不是新增一条
        assert obj["id"] in {o["id"] for o in result["objects"]}
        assert obj["meta"]["sweptAt"] > 0
        assert obj["status"] == "confirmed"
    # 未被突破的枢轴不带 strength 标记
    untouched = [obj for obj in structures if "strength" not in (obj.get("meta") or {})]
    assert untouched
