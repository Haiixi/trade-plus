"""入场权限纯函数（B27-B29，图表/策略沙箱共享，禁止 import）。

规则优先级：HTF 结构点 > HTF 趋势 > MTF 结构 > LTF 触发。
本模块只做确定性计算，不读写数据库；输出 ``permission`` 字典由策略写入信号
payload，执行侧（Java）再做持久化与闸门。
"""

PERMISSION_STATES = (
    "VETO_LONG",
    "VETO_SHORT",
    "LONG_ONLY",
    "SHORT_ONLY",
    "OBSERVE",
    "BOTH_REDUCED",
    "RANGE_BOUND",
)


def _pc_float(value, fallback=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _pc_optional_float(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _pc_clamp(value, low=0.0, high=1.0):
    value = _pc_float(value, low)
    if value < low:
        return low
    if value > high:
        return high
    return value


def _pc_text(value, fallback=""):
    if value is None:
        return fallback
    return str(value).strip().upper() or fallback


def _pc_trigger_type(value):
    text = _pc_text(value)
    if text in ("BOS", "CHOCH"):
        return text
    return ""


def _pc_trigger_direction(value):
    text = _pc_text(value)
    if text in ("BULL", "BULLISH", "LONG", "BUY"):
        return "BULL"
    if text in ("BEAR", "BEARISH", "SHORT", "SELL"):
        return "BEAR"
    return ""


def _pc_result(state, allow_long, allow_short, size, reason, checks=None):
    return {
        "state": state,
        "allowLong": bool(allow_long),
        "allowShort": bool(allow_short),
        "sizeMultiplier": float(size),
        "reason": reason,
        "checks": checks or [],
    }


def core_trend_regime(bars, atr_period=14, multiplier=3.0, lookback=20):
    """执行周期趋势与强度（B27）。

    ``regime``：BULL / BEAR / RANGE；``strength``：0..1，按 ATR 归一化斜率。
    """
    direction = core_supertrend_direction(bars, atr_period, multiplier)
    if direction > 0:
        regime = "BULL"
    elif direction < 0:
        regime = "BEAR"
    else:
        regime = "RANGE"
    return {
        "regime": regime,
        "direction": int(direction),
        "strength": core_trend_strength(bars, lookback=lookback, atr_period=atr_period),
    }


def core_trend_strength(bars, lookback=20, atr_period=14):
    """ATR 归一化的趋势强度（0..1），不做未来函数。"""
    lookback = int(lookback)
    if not bars or lookback <= 0 or len(bars) <= lookback:
        return 0.0
    atr = core_atr(bars, atr_period)
    if atr is None or atr <= 0:
        return 0.0
    move = abs(_sc_close(bars[-1]) - _sc_close(bars[-1 - lookback]))
    scale = atr * (lookback ** 0.5)
    if scale <= 0:
        return 0.0
    return _pc_clamp(move / scale, 0.0, 1.0)


def core_htf_structure_bias(htf_bars, pivot_size=3):
    """HTF 结构偏向（B27）：最近结构事件优先，否则用 HH/HL、LH/LL。"""
    if not htf_bars or len(htf_bars) < 3:
        return "NEUTRAL"
    events = core_structure_events(htf_bars, pivot_size)
    latest = core_latest_event(events, htf_bars, max_age=len(htf_bars))
    if latest is not None:
        return "BULLISH" if latest.get("direction") == "BULL" else "BEARISH"
    pivots = core_confirmed_pivots(htf_bars, pivot_size)
    highs = [pivot["price"] for pivot in pivots if pivot["kind"] == "HIGH"]
    lows = [pivot["price"] for pivot in pivots if pivot["kind"] == "LOW"]
    if len(highs) >= 2 and len(lows) >= 2:
        if highs[-1] > highs[-2] and lows[-1] > lows[-2]:
            return "BULLISH"
        if highs[-1] < highs[-2] and lows[-1] < lows[-2]:
            return "BEARISH"
    return "NEUTRAL"


def core_htf_structure_point(
    htf_bars,
    htf_zones,
    entry,
    atr,
    pivot_size=3,
    tolerance_atr=0.25,
):
    """大级别结构点（B29）：HTF 供需区、前高/前低拒绝、CHoCH、LH+LL/HH+HL。

    返回 ``{"bias": BEAR|BULL|BOTH|NONE, "atBear": bool, "atBull": bool,
    "reasons": {"BEAR": [...], "BULL": [...]}}``。
    """
    entry = _pc_float(entry)
    atr = _pc_float(atr)
    tolerance = max(atr * _pc_float(tolerance_atr, 0.25), entry * 0.0005)
    reasons = {"BEAR": [], "BULL": []}
    if entry <= 0:
        return {"bias": "NONE", "atBear": False, "atBull": False, "reasons": reasons}

    for zone in htf_zones or []:
        if not core_zone_is_usable(zone, 1) and not core_zone_is_usable(zone, -1):
            continue
        zone_top = _pc_float(zone.get("top"))
        zone_bottom = _pc_float(zone.get("bottom"))
        if zone_top <= 0 or zone_bottom <= 0 or zone_top < zone_bottom:
            continue
        if zone_bottom - tolerance <= entry <= zone_top + tolerance:
            direction = _pc_text(zone.get("direction"))
            if direction == "BEAR":
                reasons["BEAR"].append("HTF_SUPPLY_ZONE")
            elif direction == "BULL":
                reasons["BULL"].append("HTF_DEMAND_ZONE")

    events = core_structure_events(htf_bars, pivot_size) if htf_bars else []
    latest = core_latest_event(events, htf_bars or [], max_age=len(htf_bars or []))
    if latest is not None and _pc_text(latest.get("kind")) == "CHOCH":
        if latest.get("direction") == "BEAR":
            reasons["BEAR"].append("HTF_BEAR_CHOCH")
        elif latest.get("direction") == "BULL":
            reasons["BULL"].append("HTF_BULL_CHOCH")

    pivots = core_confirmed_pivots(htf_bars, pivot_size) if htf_bars else []
    highs = [pivot for pivot in pivots if pivot["kind"] == "HIGH"]
    lows = [pivot for pivot in pivots if pivot["kind"] == "LOW"]
    if htf_bars:
        last_bar = htf_bars[-1]
        last_close = _sc_close(last_bar)
        if len(highs) >= 2:
            prior_high = _pc_float(highs[-2]["price"])
            if _sc_high(last_bar) > prior_high and last_close < prior_high:
                reasons["BEAR"].append("HTF_HIGH_REJECTION")
        if len(lows) >= 2:
            prior_low = _pc_float(lows[-2]["price"])
            if _sc_low(last_bar) < prior_low and last_close > prior_low:
                reasons["BULL"].append("HTF_LOW_REJECTION")
        if len(highs) >= 2 and len(lows) >= 2:
            lower_highs = highs[-1]["price"] < highs[-2]["price"]
            lower_lows = lows[-1]["price"] < lows[-2]["price"]
            if lower_highs and lower_lows and last_close < _pc_float(lows[-2]["price"]):
                reasons["BEAR"].append("HTF_LH_LL_BREAKDOWN")
            higher_highs = highs[-1]["price"] > highs[-2]["price"]
            higher_lows = lows[-1]["price"] > lows[-2]["price"]
            if higher_highs and higher_lows and last_close > _pc_float(highs[-2]["price"]):
                reasons["BULL"].append("HTF_HH_HL_BREAKOUT")

    at_bear = bool(reasons["BEAR"])
    at_bull = bool(reasons["BULL"])
    if at_bear and at_bull:
        bias = "BOTH"
    elif at_bear:
        bias = "BEAR"
    elif at_bull:
        bias = "BULL"
    else:
        bias = "NONE"
    return {"bias": bias, "atBear": at_bear, "atBull": at_bull, "reasons": reasons}


def core_mtf_zone(htf_bars, lookback=100):
    """MTF 溢价/折价（B27），与图表同一套 95%/5% 几何。"""
    premium_discount = core_premium_discount(htf_bars, lookback)
    if not premium_discount:
        return "EQUILIBRIUM"
    return premium_discount["zone"]


def core_ltf_trigger(events, bars, max_age=0):
    """LTF 触发（B27）：最近 BOS/CHoCH 的类型、方向与锚点。"""
    event = core_latest_event(events, bars, max_age=max_age)
    if event is None:
        return {"type": "", "direction": "", "anchorTime": None, "level": None}
    return {
        "type": _pc_trigger_type(event.get("kind")),
        "direction": _pc_trigger_direction(event.get("direction")),
        "anchorTime": event.get("anchor_time"),
        "level": _pc_optional_float(event.get("level")),
    }


def core_permission_state(inputs):
    """R1-R8 权限矩阵（B28）。

    输入兼容 camelCase / snake_case；返回 ``state``、``allowLong``、
    ``allowShort``、``sizeMultiplier``、``reason`` 与逐条 checks。
    """
    inputs = inputs or {}
    trend = _pc_text(inputs.get("trendRegime") or inputs.get("trend_regime"), "RANGE")
    structure = _pc_text(
        inputs.get("htfStructureBias") or inputs.get("structure_bias"), "NEUTRAL"
    )
    at_bear = bool(inputs.get("atHtfBearPoint", inputs.get("at_htf_bear", False)))
    at_bull = bool(inputs.get("atHtfBullPoint", inputs.get("at_htf_bull", False)))
    ltf_type = _pc_trigger_type(inputs.get("ltfTrigger") or inputs.get("ltf_trigger"))
    ltf_direction = _pc_trigger_direction(
        inputs.get("ltfDirection") or inputs.get("ltf_direction")
    )
    price = _pc_float(inputs.get("price") or inputs.get("entry"))
    range_low = _pc_optional_float(
        inputs.get("rangeLow") if inputs.get("rangeLow") is not None else inputs.get("range_low")
    )
    range_high = _pc_optional_float(
        inputs.get("rangeHigh") if inputs.get("rangeHigh") is not None else inputs.get("range_high")
    )
    tolerance = _pc_float(
        inputs.get("rangeTolerance")
        if inputs.get("rangeTolerance") is not None
        else inputs.get("range_tolerance"),
        0.0,
    )
    confirmed_bear = ltf_type in ("BOS", "CHOCH") and ltf_direction == "BEAR"
    confirmed_bull = ltf_type in ("BOS", "CHOCH") and ltf_direction == "BULL"

    if at_bear and at_bull:
        return _pc_result(
            "OBSERVE", False, False, 0.0,
            "R1/R2：HTF 多空结构点同时成立，只观察",
            [{"rule": "R1/R2", "pass": False, "detail": "HTF structure point conflict"}],
        )
    if at_bear:
        allow_short = confirmed_bear
        return _pc_result(
            "VETO_LONG", False, allow_short, 1.0 if allow_short else 0.0,
            "R1：HTF 空结构点，禁止做多" + ("；LTF 空头确认" if allow_short else "；等待 LTF 确认"),
            [{"rule": "R1", "pass": allow_short, "detail": "HTF bear point; long veto"}],
        )
    if at_bull:
        allow_long = confirmed_bull
        return _pc_result(
            "VETO_SHORT", allow_long, False, 1.0 if allow_long else 0.0,
            "R2：HTF 多结构点，禁止做空" + ("；LTF 多头确认" if allow_long else "；等待 LTF 确认"),
            [{"rule": "R2", "pass": allow_long, "detail": "HTF bull point; short veto"}],
        )

    if trend == "BULL" and structure == "BULLISH":
        return _pc_result(
            "LONG_ONLY", True, False, 1.0,
            "R3：趋势 BULL + 结构 BULLISH，只允许做多",
            [{"rule": "R3", "pass": True, "detail": "trend/structure aligned long"}],
        )
    if trend == "BEAR" and structure == "BEARISH":
        return _pc_result(
            "SHORT_ONLY", False, True, 1.0,
            "R4：趋势 BEAR + 结构 BEARISH，只允许做空",
            [{"rule": "R4", "pass": True, "detail": "trend/structure aligned short"}],
        )
    if (trend == "BULL" and structure == "BEARISH") or (
        trend == "BEAR" and structure == "BULLISH"
    ):
        return _pc_result(
            "OBSERVE", False, False, 0.0,
            "R5/R6：趋势与结构冲突，只观察",
            [{"rule": "R5/R6", "pass": False, "detail": "trend/structure conflict"}],
        )
    if trend == "RANGE":
        return _pc_result(
            "BOTH_REDUCED", True, True, 0.5,
            "R7：趋势 RANGE，多空均半仓",
            [{"rule": "R7", "pass": True, "detail": "range regime; half size"}],
        )
    if (
        structure == "NEUTRAL"
        and range_low is not None
        and range_high is not None
        and range_low < range_high
    ):
        if price <= range_low + tolerance:
            return _pc_result(
                "RANGE_BOUND", True, False, 0.5,
                "R8：区间下沿，只允许做多",
                [{"rule": "R8", "pass": True, "detail": "range lower edge long"}],
            )
        if price >= range_high - tolerance:
            return _pc_result(
                "RANGE_BOUND", False, True, 0.5,
                "R8：区间上沿，只允许做空",
                [{"rule": "R8", "pass": True, "detail": "range upper edge short"}],
            )
        return _pc_result(
            "RANGE_BOUND", False, False, 0.0,
            "R8：区间中部，等待边缘",
            [{"rule": "R8", "pass": False, "detail": "range middle"}],
        )

    return _pc_result(
        "OBSERVE", False, False, 0.0,
        "无匹配权限规则，只观察",
        [{"rule": "DEFAULT", "pass": False, "detail": "no permission match"}],
    )
