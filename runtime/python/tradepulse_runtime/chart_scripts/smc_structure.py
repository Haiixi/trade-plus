"""SMC 结构层（AC-08）：swing / internal BOS、CHoCH 与订单块生命周期。

按计划 §4 的默认视图移植：以「枢轴确认」判定结构，方向翻转区分 BOS（顺势突破）与
CHoCH（逆势翻转）；突破发生时把突破前最后一根反向蜡烛记成订单块，随后按价格是否
回踩（mitigated）与是否被反向收盘击穿（invalidated）更新，失活后删除。

对象与事件都带稳定 ID：同一个对象在后续 bar 上重发即更新（价格、状态、失效时间），
``status="deleted"`` 表示撤销——宿主会把它从快照里移除，且同一会话内不允许复活，
这样「历史被更正后对象消失」与「重连重建同一集合」都能成立。

图层只使用当前可见的历史窗口（``ctx["bars"]``），不看未来的 bar：枢轴必须等右侧
``len`` 根收盘后才确认，确认时间记在 ``confirmTime``，锚点时间记在 ``anchorTime``。
沙箱只允许 META 和 init/step 出现在顶层，因此所有辅助函数都定义在 ``step`` 内。
"""

META = {
    "schemaVersion": 2,
    "kind": "strategy",
    "name": "SMC 结构（BOS/CHoCH/订单块）",
    "overlay": True,
    "warmup": 60,
    "params": [
        {"key": "swingLength", "type": "int", "default": 5, "min": 2, "max": 30},
        {"key": "internalLength", "type": "int", "default": 2, "min": 1, "max": 15},
        {"key": "maxOrderBlocks", "type": "int", "default": 6, "min": 0, "max": 20},
        {"key": "equalTolerancePct", "type": "float", "default": 0.05, "min": 0.0, "max": 5.0, "step": 0.01},
    ],
    "series": [
        {
            "id": "swingHigh",
            "kind": "line",
            "title": "摆动高点",
            "visible": True,
            "color": "#E84A54",
            "width": 1,
            "gapPolicy": "segments",
        },
        {
            "id": "swingLow",
            "kind": "line",
            "title": "摆动低点",
            "visible": True,
            "color": "#00B883",
            "width": 1,
            "gapPolicy": "segments",
        },
    ],
    "fills": [],
    "events": [
        {
            "kind": "bosUp",
            "title": "BOS 向上",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "BOS", "size": "tiny"},
        },
        {
            "kind": "bosDown",
            "title": "BOS 向下",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "BOS", "size": "tiny"},
        },
        {
            "kind": "chochUp",
            "title": "CHoCH 向上",
            "marker": {"position": "belowBar", "shape": "labelUp", "text": "CHoCH", "size": "small"},
        },
        {
            "kind": "chochDown",
            "title": "CHoCH 向下",
            "marker": {"position": "aboveBar", "shape": "labelDown", "text": "CHoCH", "size": "small"},
        },
    ],
    "capabilities": ["line", "segments", "marker", "objects"],
}


def init(params):
    return {
        "swing": {"high": None, "low": None, "trend": 0, "prevHigh": None, "prevLow": None},
        "internal": {"high": None, "low": None, "trend": 0, "prevHigh": None, "prevLow": None},
        "orderBlocks": [],
        "nextObId": 1,
        "nextEqualId": 1,
    }


def step(ctx, state):
    def epoch(timestamp):
        # ISO-8601 UTC → 秒级整数（沙箱里没有 datetime，用 days_from_civil）
        year = int(timestamp[0:4])
        month = int(timestamp[5:7])
        day = int(timestamp[8:10])
        adjusted = year - (1 if month <= 2 else 0)
        era = (adjusted if adjusted >= 0 else adjusted - 399) // 400
        year_of_era = adjusted - era * 400
        doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
        doe = year_of_era * 365 + year_of_era // 4 - year_of_era // 100 + doy
        days = era * 146097 + doe - 719468
        return (
            days * 86400
            + int(timestamp[11:13]) * 3600
            + int(timestamp[14:16]) * 60
            + int(timestamp[17:19])
        )

    def pivot(length, side):
        """第 -1-length 根是否为枢轴（左右各 length 根都不越界）。"""
        if len(bars) < 2 * length + 1:
            return None
        index = len(bars) - 1 - length
        candidate = bars[index]
        value = float(candidate[side])
        for offset in range(1, length + 1):
            left = bars[index - offset]
            right = bars[index + offset]
            if side == "high":
                if float(left["high"]) >= value or float(right["high"]) > value:
                    return None
            else:
                if float(left["low"]) <= value or float(right["low"]) < value:
                    return None
        return {"time": candidate["openTime"], "price": value}

    def obj(object_id, obj_type, **fields):
        payload = {"id": object_id, "type": obj_type}
        payload.update(fields)
        return {"op": "object", "object": payload}

    def emit_break(structure, direction, level, scope):
        """方向突破：写结构对象、发事件、清掉被突破的一侧。"""
        kind = "choch" if (direction > 0 and structure["trend"] < 0) or (
            direction < 0 and structure["trend"] > 0
        ) else "bos"
        structure["trend"] = direction
        if scope == "swing":
            # 事件标记只来自 swing 结构：internal 结构作为更轻的对象图层存在，
            # 避免同一次破位在两个层级各打一个标记、把默认视图塞满。
            ops.append({"op": "event", "kind": kind + ("Up" if direction > 0 else "Down")})
        ops.append(
            obj(
                "structure:%s:%s:%d" % (kind, "bull" if direction > 0 else "bear", epoch(open_time)),
                kind,
                scope=scope,
                direction="bullish" if direction > 0 else "bearish",
                label="BOS" if kind == "bos" else "CHoCH",
                price={"value": level["price"]},
                anchorTime=open_time,
                confirmTime=close_time,
                status="confirmed",
            )
        )
        # 被突破的一侧在突破时标记为 weak（已被扫）：id 与枢轴对象一致，宿主按 id 更新同一条
        ops.append(
            obj(
                "%s-%s:%d" % (scope, "high" if direction > 0 else "low", epoch(level["time"])),
                "swingHigh" if direction > 0 else "swingLow",
                scope=scope,
                direction="bearish" if direction > 0 else "bullish",
                label="H" if direction > 0 else "L",
                price={"value": level["price"]},
                anchorTime=level["time"],
                confirmTime=close_time,
                firstVisibleTime=level["time"],
                status="confirmed",
                meta={"strength": "weak", "sweptAt": epoch(open_time)},
            )
        )
        if direction > 0:
            structure["high"] = None
        else:
            structure["low"] = None
        return kind

    s = {
        "swing": dict(state["swing"]),
        "internal": dict(state["internal"]),
        "orderBlocks": [dict(ob) for ob in state["orderBlocks"]],
        "nextObId": state["nextObId"],
        "nextEqualId": state["nextEqualId"],
    }
    params = ctx["params"]
    swing_length = int(params.get("swingLength", 5))
    internal_length = int(params.get("internalLength", 2))
    max_ob = int(params.get("maxOrderBlocks", 6))
    equal_tolerance = float(params.get("equalTolerancePct", 0.05))
    bars = ctx["bars"]
    bar = ctx["bar"]
    open_time = bar["openTime"]
    close_time = bar["closeTime"]
    close = float(bar["close"])
    ops = []

    for scope, length in (("swing", swing_length), ("internal", internal_length)):
        structure = s[scope]
        for side in ("high", "low"):
            found = pivot(length, side)
            if found is None:
                continue
            current = structure[side]
            if current is not None and current["time"] == found["time"]:
                continue
            structure["prevHigh" if side == "high" else "prevLow"] = current
            structure[side] = found
            ops.append(
                obj(
                    "%s-%s:%d" % (scope, side, epoch(found["time"])),
                    "swingHigh" if side == "high" else "swingLow",
                    scope=scope,
                    direction="bearish" if side == "high" else "bullish",
                    label="H" if side == "high" else "L",
                    price={"value": found["price"]},
                    anchorTime=found["time"],
                    confirmTime=close_time,
                    firstVisibleTime=found["time"],
                    status="confirmed",
                )
            )
        # EQH/EQL：相邻两个同向枢轴在容差内 → 一条等高等低带（band），锚点取较新的一根
        for side, obj_type, label in (("high", "equalHighs", "EQH"), ("low", "equalLows", "EQL")):
            current = structure[side]
            previous = structure["prevHigh" if side == "high" else "prevLow"]
            if current is None or previous is None:
                continue
            if previous.get("equalWith") == current["time"]:
                continue
            base = previous["price"] if previous["price"] > 0 else 1.0
            if abs(current["price"] - previous["price"]) / base * 100.0 > equal_tolerance:
                continue
            previous["equalWith"] = current["time"]
            equal_id = "equal:%s:%s:%d" % (
                "high" if side == "high" else "low",
                scope,
                epoch(current["time"]),
            )
            ops.append(
                obj(
                    equal_id,
                    obj_type,
                    scope=scope,
                    direction="bearish" if side == "high" else "bullish",
                    label=label,
                    price={
                        "top": max(current["price"], previous["price"]),
                        "bottom": min(current["price"], previous["price"]),
                    },
                    anchorTime=current["time"],
                    confirmTime=close_time,
                    firstVisibleTime=current["time"],
                    status="confirmed",
                    meta={"tolerancePct": equal_tolerance},
                )
            )

        direction = 0
        if structure["high"] is not None and close > structure["high"]["price"]:
            direction = 1
        elif structure["low"] is not None and close < structure["low"]["price"]:
            direction = -1
        if direction != 0:
            level = structure["high"] if direction > 0 else structure["low"]
            emit_break(structure, direction, level, scope)
            if scope == "swing" and max_ob > 0:
                # 订单块：突破前最后一根反向蜡烛（向上取阴线、向下取阳线）
                for offset in range(1, min(len(bars), 12) + 1):
                    candidate = bars[-offset]
                    is_down = float(candidate["close"]) < float(candidate["open"])
                    if (direction > 0 and is_down) or (direction < 0 and not is_down):
                        ob_id = "ob:%s:%d" % ("bull" if direction > 0 else "bear", s["nextObId"])
                        s["nextObId"] += 1
                        ob = {
                            "id": ob_id,
                            "direction": "bullish" if direction > 0 else "bearish",
                            "top": float(candidate["high"]),
                            "bottom": float(candidate["low"]),
                            "anchorTime": candidate["openTime"],
                            "confirmTime": close_time,
                        }
                        s["orderBlocks"].append(ob)
                        ops.append(
                            obj(
                                ob_id,
                                "orderBlock",
                                scope="swing",
                                direction=ob["direction"],
                                label="OB",
                                price={"top": ob["top"], "bottom": ob["bottom"]},
                                anchorTime=ob["anchorTime"],
                                confirmTime=close_time,
                                status="active",
                                meta={"origin": "break"},
                            )
                        )
                        break

    bar_high = float(bar["high"])
    bar_low = float(bar["low"])
    for ob in list(s["orderBlocks"]):
        top = ob["top"]
        bottom = ob["bottom"]
        if ob["direction"] == "bullish":
            touched = bar_low <= top
            invalidated = close < bottom
        else:
            touched = bar_high >= bottom
            invalidated = close > top
        if touched and not ob.get("mitigated"):
            ob["mitigated"] = True
            ops.append(
                obj(
                    ob["id"],
                    "orderBlock",
                    scope="swing",
                    direction=ob["direction"],
                    label="OB",
                    price={"top": top, "bottom": bottom},
                    anchorTime=ob["anchorTime"],
                    confirmTime=ob["confirmTime"],
                    status="mitigated",
                )
            )
        if invalidated:
            ops.append(
                {"op": "object", "object": {"id": ob["id"], "type": "orderBlock", "status": "deleted"}}
            )
            s["orderBlocks"].remove(ob)

    if len(s["orderBlocks"]) > max_ob:
        excess = len(s["orderBlocks"]) - max_ob
        for ob in s["orderBlocks"][:excess]:
            ops.append(
                {"op": "object", "object": {"id": ob["id"], "type": "orderBlock", "status": "deleted"}}
            )
        s["orderBlocks"] = s["orderBlocks"][excess:]

    swing_high = s["swing"]["high"]
    swing_low = s["swing"]["low"]
    ops.append(
        {
            "op": "point",
            "layer": "swingHigh",
            "value": None if swing_high is None else swing_high["price"],
            "segment": None,
        }
    )
    ops.append(
        {
            "op": "point",
            "layer": "swingLow",
            "value": None if swing_low is None else swing_low["price"],
            "segment": None,
        }
    )
    return {"state": s, "ops": ops}
