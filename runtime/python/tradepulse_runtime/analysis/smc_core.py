"""SMC 结构纯函数（服务端唯一事实源，图表与策略共用）。

与 ``trend_core.py`` 一样，本文件会被注入沙箱执行，不能写 import。只提供
无 IO 的确定性计算：已确认摆动点、BOS/CHoCH、订单块、FVG、等高/等低、
溢价/折价、区域选择与区域止损。所有函数只使用已收盘 K 线，不读取未来数据。

bar 字段同时兼容策略侧 ``open_time`` 与图表侧 ``openTime``。
"""


def _sc_value(bar, *keys):
    for key in keys:
        if key in bar:
            return bar[key]
    return None


def _sc_float(bar, *keys):
    value = _sc_value(bar, *keys)
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _sc_time(bar):
    return _sc_value(bar, "open_time", "openTime")


def _sc_high(bar):
    return _sc_float(bar, "high", "high")


def _sc_low(bar):
    return _sc_float(bar, "low", "low")


def _sc_open(bar):
    return _sc_float(bar, "open", "open")


def _sc_close(bar):
    return _sc_float(bar, "close", "close")


def core_leg_transition(candidate_high, candidate_low, max_right, min_right, current_leg):
    """图表 leg(size) 的单步判定：候选高点创新高→0，低点创新低→1，否则不变。

    图表 ``smc_structure.py`` 与策略共用这个判定，保证同根 K 线得到相同的
    交替摆动腿（LuxAlgo 口径：右侧 N 根确认，不要求左侧也确认）。
    """
    if float(candidate_high) > float(max_right):
        return 0
    if float(candidate_low) < float(min_right):
        return 1
    return int(current_leg)


def core_confirmed_pivots(bars, size=3):
    """右侧 N 根确认的交替摆动高低点（与图表 leg(size) 同一状态机）。

    返回按 ``confirm_index`` 升序排列的列表，每项：
    ``{index, kind: HIGH|LOW, price, time, confirm_index}``。
    同一根同时满足高低时按图表口径取高点。
    """
    size = int(size)
    out = []
    if size <= 0 or len(bars) <= size:
        return out
    leg = 0
    previous_leg = None
    for bar_index in range(size, len(bars)):
        candidate = bars[bar_index - size]
        candidate_high = _sc_high(candidate)
        candidate_low = _sc_low(candidate)
        right_start = bar_index - size + 1
        max_right = _sc_high(bars[right_start])
        min_right = _sc_low(bars[right_start])
        for right_index in range(right_start + 1, bar_index + 1):
            right_high = _sc_high(bars[right_index])
            right_low = _sc_low(bars[right_index])
            if right_high > max_right:
                max_right = right_high
            if right_low < min_right:
                min_right = right_low
        leg = core_leg_transition(
            candidate_high, candidate_low, max_right, min_right, leg
        )
        if previous_leg is not None and leg != previous_leg:
            is_high = leg == 0
            out.append(
                {
                    "index": bar_index - size,
                    "kind": "HIGH" if is_high else "LOW",
                    "price": candidate_high if is_high else candidate_low,
                    "time": _sc_time(candidate),
                    "confirm_index": bar_index,
                }
            )
        previous_leg = leg
    return out


def core_break_direction(previous_close, close, level):
    """收盘突破判定：上破返回 1、下破返回 -1，否则 0。"""
    previous_close = float(previous_close)
    close = float(close)
    level = float(level)
    if previous_close <= level < close:
        return 1
    if previous_close >= level > close:
        return -1
    return 0


def core_break_kind(direction, current_trend):
    """按当前结构趋势区分 BOS（顺势）与 CHoCH（逆势翻转）。"""
    direction = int(direction)
    current_trend = int(current_trend)
    if direction > 0 and current_trend < 0:
        return "choch"
    if direction < 0 and current_trend > 0:
        return "choch"
    return "bos"


def core_structure_events(bars, size=3):
    """按 bar close 回放 BOS/CHoCH。

    只使用已确认摆动点；事件在收盘突破的当根 bar 产生：
    ``{index, time, kind: bos|choch, direction: BULL|BEAR, level,
    anchor_index, anchor_time, confirm_index}``。
    """
    size = int(size)
    events = []
    if size <= 0 or len(bars) < 2:
        return events
    pivots = core_confirmed_pivots(bars, size)
    by_confirm = {}
    for pivot in pivots:
        by_confirm.setdefault(pivot["confirm_index"], []).append(pivot)

    active_high = None
    active_low = None
    trend = 0
    for index in range(len(bars)):
        for pivot in by_confirm.get(index, []):
            level = {
                "price": pivot["price"],
                "index": pivot["index"],
                "time": pivot["time"],
                "crossed": False,
            }
            if pivot["kind"] == "HIGH":
                active_high = level
            else:
                active_low = level
        if index == 0:
            continue
        close = _sc_close(bars[index])
        previous_close = _sc_close(bars[index - 1])
        if active_high is not None and not active_high["crossed"]:
            direction = core_break_direction(
                previous_close, close, active_high["price"]
            )
            if direction > 0:
                kind = core_break_kind(direction, trend)
                active_high["crossed"] = True
                trend = 1
                events.append(
                    {
                        "index": index,
                        "time": _sc_time(bars[index]),
                        "kind": kind,
                        "direction": "BULL",
                        "level": active_high["price"],
                        "anchor_index": active_high["index"],
                        "anchor_time": active_high["time"],
                        "confirm_index": index,
                    }
                )
        if active_low is not None and not active_low["crossed"]:
            direction = core_break_direction(
                previous_close, close, active_low["price"]
            )
            if direction < 0:
                kind = core_break_kind(direction, trend)
                active_low["crossed"] = True
                trend = -1
                events.append(
                    {
                        "index": index,
                        "time": _sc_time(bars[index]),
                        "kind": kind,
                        "direction": "BEAR",
                        "level": active_low["price"],
                        "anchor_index": active_low["index"],
                        "anchor_time": active_low["time"],
                        "confirm_index": index,
                    }
                )
    return events


def core_latest_event(events, bars, max_age=0):
    """取最近一根（或最近 ``max_age + 1`` 根内）的结构事件。"""
    if not events or not bars:
        return None
    event = events[-1]
    if int(event.get("index", -1)) < len(bars) - 1 - int(max_age):
        return None
    return event


def core_order_block_for_event(bars, event, atr=None, lookback=20, displacement_atr=0.5):
    """突破前的最后一根反向 K 线作为订单块，并要求突破 K 线有位移确认（B04）。

    ``displacement_atr``：突破 K 线实体至少为 ``displacement_atr × ATR``；
    ATR 缺失时退化为「实体 > 0」。找不到合格订单块返回 None，由调用方回退到
    摆动结构位。
    """
    if not bars or not event:
        return None
    direction = 1 if str(event.get("direction", "")).upper() == "BULL" else -1
    break_index = int(event.get("index", len(bars) - 1))
    if break_index <= 0 or break_index >= len(bars):
        return None
    break_bar = bars[break_index]
    body = abs(_sc_close(break_bar) - _sc_open(break_bar))
    try:
        atr_value = float(atr) if atr is not None else 0.0
    except (TypeError, ValueError):
        atr_value = 0.0
    if atr_value > 0:
        if body < float(displacement_atr) * atr_value:
            return None
    elif body <= 0:
        return None

    start = max(0, break_index - int(lookback))
    for index in range(break_index - 1, start - 1, -1):
        bar = bars[index]
        open_price = _sc_open(bar)
        close = _sc_close(bar)
        if direction > 0 and close < open_price:
            return {
                "type": "ORDER_BLOCK",
                "direction": "BULL" if direction > 0 else "BEAR",
                "top": _sc_high(bar),
                "bottom": _sc_low(bar),
                "anchor_index": index,
                "anchor_time": _sc_time(bar),
            }
        if direction < 0 and close > open_price:
            return {
                "type": "ORDER_BLOCK",
                "direction": "BULL" if direction > 0 else "BEAR",
                "top": _sc_high(bar),
                "bottom": _sc_low(bar),
                "anchor_index": index,
                "anchor_time": _sc_time(bar),
            }
    return None


def core_fair_value_gaps(bars, lookback=100):
    """未回补 FVG（三根 K 线缺口），返回按确认 bar 升序的列表。"""
    out = []
    if len(bars) < 3:
        return out
    start = max(2, len(bars) - int(lookback))
    for index in range(start, len(bars)):
        first_high = _sc_high(bars[index - 2])
        first_low = _sc_low(bars[index - 2])
        third_high = _sc_high(bars[index])
        third_low = _sc_low(bars[index])
        if third_low > first_high:
            gap = {
                "type": "FVG",
                "direction": "BULL",
                "top": third_low,
                "bottom": first_high,
                "anchor_index": index - 1,
                "anchor_time": _sc_time(bars[index - 1]),
                "confirm_index": index,
                "filled": False,
            }
        elif third_high < first_low:
            gap = {
                "type": "FVG",
                "direction": "BEAR",
                "top": first_low,
                "bottom": third_high,
                "anchor_index": index - 1,
                "anchor_time": _sc_time(bars[index - 1]),
                "confirm_index": index,
                "filled": False,
            }
        else:
            continue
        for later in range(index + 1, len(bars)):
            if gap["direction"] == "BULL" and _sc_low(bars[later]) <= gap["bottom"]:
                gap["filled"] = True
                break
            if gap["direction"] == "BEAR" and _sc_high(bars[later]) >= gap["top"]:
                gap["filled"] = True
                break
        if not gap["filled"]:
            out.append(gap)
    return out


def core_equal_highs_lows(pivots, tolerance_pct=0.05):
    """等高 / 等低：同类型相邻摆动点价格差在容差内即配对。"""
    pairs = []
    last = {"HIGH": None, "LOW": None}
    tolerance_pct = float(tolerance_pct)
    for pivot in pivots:
        kind = pivot.get("kind")
        if kind not in ("HIGH", "LOW"):
            continue
        previous = last[kind]
        if previous is not None:
            base = previous["price"] if previous["price"] > 0 else 1.0
            gap_pct = abs(previous["price"] - pivot["price"]) / base * 100.0
            if gap_pct <= tolerance_pct:
                pairs.append(
                    {
                        "kind": "EQH" if kind == "HIGH" else "EQL",
                        "first": previous,
                        "second": pivot,
                        "gapPct": gap_pct,
                    }
                )
        last[kind] = pivot
    return pairs


def core_premium_discount(bars, lookback=100):
    """溢价 / 折价区间（与图表 95%/5% 几何一致）。

    溢价区 = 区间顶部 5%，折价区 = 区间底部 5%，中间为均衡带。策略只把
    溢价区追多 / 折价区追空当作过滤条件，不把该区域当止损区。
    """
    if not bars:
        return None
    window = bars[-int(lookback):] if lookback else bars
    high = max(_sc_high(bar) for bar in window)
    low = min(_sc_low(bar) for bar in window)
    close = _sc_close(bars[-1])
    equilibrium = (high + low) / 2.0
    premium_start = 0.95 * high + 0.05 * low
    discount_end = 0.95 * low + 0.05 * high
    if close >= premium_start:
        zone = "PREMIUM"
    elif close <= discount_end:
        zone = "DISCOUNT"
    else:
        zone = "EQUILIBRIUM"
    return {
        "high": high,
        "low": low,
        "equilibrium": equilibrium,
        "zone": zone,
        "premiumStart": premium_start,
        "discountEnd": discount_end,
    }


def core_zone_buffer(entry, zone_top, zone_bottom, atr=None, tick_size=None):
    """区域缓冲：max(0.25×ATR, 10%×区域高度, 2×tickSize, 0.02%×价格)。"""
    entry = float(entry)
    top = float(zone_top)
    bottom = float(zone_bottom)
    height = top - bottom
    candidates = [abs(entry) * 0.0002]
    try:
        atr_value = float(atr) if atr is not None else 0.0
    except (TypeError, ValueError):
        atr_value = 0.0
    if atr_value > 0:
        candidates.append(atr_value * 0.25)
    if height > 0:
        candidates.append(height * 0.10)
    try:
        tick_value = float(tick_size) if tick_size is not None else 0.0
    except (TypeError, ValueError):
        tick_value = 0.0
    if tick_value > 0:
        candidates.append(tick_value * 2.0)
    return max(candidates)


def core_stop_for_zone(entry, zone_top, zone_bottom, direction, atr=None, tick_size=None):
    """区域止损：LONG 用下沿减缓冲，SHORT 用上沿加缓冲。

    返回 ``(stop, buffer)``；区域在入场错误一侧或价格非正时返回 None。
    """
    entry = float(entry)
    top = float(zone_top)
    bottom = float(zone_bottom)
    if entry <= 0 or top <= 0 or bottom <= 0 or top < bottom:
        return None
    buffer = core_zone_buffer(entry, top, bottom, atr=atr, tick_size=tick_size)
    if direction > 0:
        if bottom >= entry:
            return None
        stop = bottom - buffer
    else:
        if top <= entry:
            return None
        stop = top + buffer
    if stop <= 0:
        return None
    return stop, buffer


def core_select_zone(zones, entry, direction):
    """多区域选择（B12/B13）：离入场最近且在入场后方；同距离取优先级高、锚点新者。"""
    entry = float(entry)
    priority = {"ORDER_BLOCK": 1, "FVG": 2, "SWING": 3, "STRUCTURE": 4}
    candidates = []
    for zone in zones or []:
        zone_type = str(zone.get("type", "SWING")).upper()
        if zone_type == "PREMIUM_DISCOUNT":
            continue
        top = float(zone.get("top", 0))
        bottom = float(zone.get("bottom", 0))
        if top <= 0 or bottom <= 0 or top < bottom:
            continue
        if direction > 0:
            if bottom >= entry:
                continue
            distance = entry - top if entry > top else 0.0
        else:
            if top <= entry:
                continue
            distance = bottom - entry if entry < bottom else 0.0
        candidates.append(
            (
                distance,
                priority.get(zone_type, 9),
                -int(zone.get("anchor_index", 0)),
                zone,
            )
        )
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return candidates[0][3]
