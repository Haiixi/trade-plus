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


def core_fair_value_gaps(bars, lookback=None, include_filled=False):
    """三根 K 线 FVG，返回按确认 bar 升序的列表。

    默认只返回尚未回补的缺口（保持原有策略过滤）；``include_filled=True`` 时
    同时返回已回补缺口并带上 ``filled_index``，供区域状态机回放使用。
    """
    out = []
    if len(bars) < 3:
        return out
    start = 2 if lookback is None else max(2, len(bars) - int(lookback))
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
        gap["filled_index"] = None
        for later in range(index + 1, len(bars)):
            if gap["direction"] == "BULL" and _sc_low(bars[later]) <= gap["bottom"]:
                gap["filled"] = True
                gap["filled_index"] = later
                break
            if gap["direction"] == "BEAR" and _sc_high(bars[later]) >= gap["top"]:
                gap["filled"] = True
                gap["filled_index"] = later
                break
        if include_filled or not gap["filled"]:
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


def core_liquidity_sweep(bars, size=3, lookback=12, wick_ratio=0.25):
    """检测最近一次 BSL / SSL 扫流动性（只使用已收盘 bar，无未来函数）。

    BSL：前高流动性池；价格先在前高下方，影线突破前高但收盘收回前高下方。
    SSL：前低流动性池；价格先在前低上方，影线下破前低但收盘收回前低上方。
    返回最近一次满足条件的 Sweep；没有则返回 None。
    """
    if not bars or len(bars) < 2:
        return None
    lookback = int(lookback)
    if lookback <= 0:
        return None
    pivots = core_confirmed_pivots(bars, size)
    if not pivots:
        return None
    n = len(bars)
    start = max(1, n - 1 - lookback)
    best = None
    for i in range(start, n):
        bar = bars[i]
        high = _sc_high(bar)
        low = _sc_low(bar)
        close = _sc_close(bar)
        open_price = _sc_open(bar)
        prev_close = _sc_close(bars[i - 1])
        rng = high - low
        if rng <= 0:
            continue
        for pivot in pivots:
            # 摆动点必须在扫流动性之前已经确认，不能拿当根才确认的点回头套。
            if int(pivot.get("confirm_index", 0)) >= i:
                continue
            level = float(pivot.get("price", 0) or 0)
            if level <= 0:
                continue
            kind = pivot.get("kind")
            if kind == "HIGH" and prev_close <= level < high and close < level:
                wick = high - max(open_price, close)
                ratio = wick / rng
                if ratio + 1e-12 >= float(wick_ratio):
                    candidate = {
                        "kind": "BSL",
                        "direction": "BEAR",
                        "swept_level": level,
                        "sweep_index": i,
                        "sweep_time": _sc_time(bar),
                        "wick_ratio": ratio,
                        "penetration": high - level,
                        "close": close,
                        "age_bars": n - 1 - i,
                    }
                    if best is None or i >= best["sweep_index"]:
                        best = candidate
            if kind == "LOW" and prev_close >= level > low and close > level:
                wick = min(open_price, close) - low
                ratio = wick / rng
                if ratio + 1e-12 >= float(wick_ratio):
                    candidate = {
                        "kind": "SSL",
                        "direction": "BULL",
                        "swept_level": level,
                        "sweep_index": i,
                        "sweep_time": _sc_time(bar),
                        "wick_ratio": ratio,
                        "penetration": level - low,
                        "close": close,
                        "age_bars": n - 1 - i,
                    }
                    if best is None or i >= best["sweep_index"]:
                        best = candidate
    return best


def core_detect_idm(bars, sweep, internal_size=2, lookback=24):
    """检测 Sweep 前的诱导结构（IDM）：小级别结构先被突破，再扫主流动性。

    BSL sweep（空头模型）：主前高下方有一个内部高点，且该内部高点在 sweep 前被突破。
    SSL sweep（多头模型）：主前低上方有一个内部低点，且该内部低点在 sweep 前被跌破。
    这是对教学模型「IDM → Sweep → CHoCH」的确定性近似，只使用已收盘数据。
    """
    empty = {
        "found": False,
        "side": None,
        "idm_level": None,
        "idm_time": None,
        "idm_index": None,
        "confirm_index": None,
    }
    if not bars or not sweep:
        return empty
    sweep_index = int(sweep.get("sweep_index", -1))
    if sweep_index < 1 or sweep_index >= len(bars):
        return empty
    level = float(sweep.get("swept_level", 0) or 0)
    if level <= 0:
        return empty
    kind = sweep.get("kind")
    internal_pivots = core_confirmed_pivots(bars, internal_size)
    start = max(0, sweep_index - int(lookback))
    best = None
    for pivot in internal_pivots:
        confirm_index = int(pivot.get("confirm_index", 0))
        pivot_index = int(pivot.get("index", 0))
        if confirm_index >= sweep_index or pivot_index < start:
            continue
        price = float(pivot.get("price", 0) or 0)
        if price <= 0:
            continue
        pkind = pivot.get("kind")
        if kind == "BSL" and pkind == "HIGH" and price < level:
            broken = any(
                _sc_high(bars[j]) > price for j in range(confirm_index, sweep_index + 1)
            )
            if not broken:
                continue
            candidate = {
                "found": True,
                "side": "SHORT",
                "idm_level": price,
                "idm_time": pivot.get("time"),
                "idm_index": pivot_index,
                "confirm_index": confirm_index,
                "sweep_time": sweep.get("sweep_time"),
            }
            if best is None or pivot_index >= best["idm_index"]:
                best = candidate
        if kind == "SSL" and pkind == "LOW" and price > level:
            broken = any(
                _sc_low(bars[j]) < price for j in range(confirm_index, sweep_index + 1)
            )
            if not broken:
                continue
            candidate = {
                "found": True,
                "side": "LONG",
                "idm_level": price,
                "idm_time": pivot.get("time"),
                "idm_index": pivot_index,
                "confirm_index": confirm_index,
                "sweep_time": sweep.get("sweep_time"),
            }
            if best is None or pivot_index >= best["idm_index"]:
                best = candidate
    return best or empty


def core_entry_confirmation(bars, direction, zone_top=None, zone_bottom=None):
    """回踩区域后的精确入场确认：Pin Bar / 吞没 / 收盘收回区域外侧。

    direction：1 做多，-1 做空。只使用已收盘的最近两根 bar。
    """
    result = {
        "confirmed": False,
        "pattern": None,
        "close": None,
        "open": None,
        "direction": "LONG" if int(direction) > 0 else "SHORT",
    }
    if not bars or len(bars) < 2:
        return result
    current = bars[-1]
    previous = bars[-2]
    o = _sc_open(current)
    h = _sc_high(current)
    l = _sc_low(current)
    c = _sc_close(current)
    po = _sc_open(previous)
    pc = _sc_close(previous)
    rng = h - l
    body = abs(c - o)
    result.update({"close": c, "open": o})
    if rng <= 0:
        return result
    top = float(zone_top) if zone_top is not None else None
    bottom = float(zone_bottom) if zone_bottom is not None else None
    if int(direction) > 0:
        bullish_engulf = c > o and po > pc and o <= pc and c >= po
        lower_wick = min(o, c) - l
        hammer = (
            lower_wick + 1e-12 >= max(body * 2.0, rng * 0.5)
            and c >= l + rng * 0.6
            and c >= o
        )
        reclaim = top is not None and c > top and pc <= top
        if bullish_engulf:
            result.update({"confirmed": True, "pattern": "bullish_engulfing"})
        elif hammer:
            result.update({"confirmed": True, "pattern": "hammer_pin"})
        elif reclaim:
            result.update({"confirmed": True, "pattern": "close_reclaim"})
    else:
        bearish_engulf = c < o and po < pc and o >= pc and c <= po
        upper_wick = h - max(o, c)
        shooting = (
            upper_wick + 1e-12 >= max(body * 2.0, rng * 0.5)
            and c <= h - rng * 0.6
            and c <= o
        )
        reject = bottom is not None and c < bottom and pc >= bottom
        if bearish_engulf:
            result.update({"confirmed": True, "pattern": "bearish_engulfing"})
        elif shooting:
            result.update({"confirmed": True, "pattern": "shooting_pin"})
        elif reject:
            result.update({"confirmed": True, "pattern": "close_reject"})
    return result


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
    """区域缓冲（B14）：max(0.25×ATR, 10%×区域高度, 2×tickSize)。"""
    entry = float(entry)
    top = float(zone_top)
    bottom = float(zone_bottom)
    height = top - bottom
    candidates = []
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
    return max(candidates) if candidates else 0.0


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
    """多区域选择（B12/B13）：离入场最近且在入场后方；同距离取优先级高、锚点新者。

    只接受 ``ACTIVE`` / ``MITIGATED``（缺少 status 的旧数据视为可用），并过滤方向
    冲突与只做过滤的 ``PREMIUM_DISCOUNT``。
    """
    entry = float(entry)
    priority = {"ORDER_BLOCK": 1, "FVG": 2, "SWING": 3, "STRUCTURE": 4}
    candidates = []
    for zone in zones or []:
        zone_type = str(zone.get("type", "SWING")).upper()
        if zone_type == "PREMIUM_DISCOUNT":
            continue
        status = str(zone.get("status", "ACTIVE")).upper()
        if status not in ("ACTIVE", "MITIGATED"):
            continue
        zone_direction = str(zone.get("direction", "")).upper()
        if zone_direction in ("BULL", "BEAR"):
            if (direction > 0 and zone_direction != "BULL") or (
                direction < 0 and zone_direction != "BEAR"
            ):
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


# ---------------------------------------------------------------------------
# 区域（Zone）引擎：类型、状态机、有效期、缓冲、多区域选择与止损（B06-B16）
# ---------------------------------------------------------------------------

ZONE_PRIORITY = {"ORDER_BLOCK": 1, "FVG": 2, "SWING": 3, "STRUCTURE": 4}
ZONE_TTL_BARS = {
    "1m": 288,
    "3m": 192,
    "5m": 144,
    "15m": 96,
    "30m": 96,
    "1h": 72,
    "2h": 72,
    "4h": 48,
    "6h": 48,
    "12h": 36,
    "1d": 30,
    "1w": 24,
}


def core_zone_ttl(interval):
    """区域有效期（按执行周期，根数；B09）。"""
    raw = str(interval or "").strip()
    if raw in ZONE_TTL_BARS:
        return ZONE_TTL_BARS[raw]
    span = core_interval_seconds(raw)
    if span <= 0:
        return 96
    if span <= 300:
        return 144
    if span <= 900:
        return 96
    if span <= 3600:
        return 72
    if span <= 14400:
        return 48
    return 30


def _zone_new(
    zone_type,
    direction,
    top,
    bottom,
    anchor_index,
    anchor_time,
    confirm_index,
    confirm_time,
    strength,
    meta,
):
    top = float(top)
    bottom = float(bottom)
    if top < bottom:
        top, bottom = bottom, top
    if top <= 0 or bottom <= 0 or top <= bottom:
        return None
    return {
        "zone_type": zone_type,
        "type": zone_type,
        "direction": direction,
        "top": top,
        "bottom": bottom,
        "anchor_index": int(anchor_index),
        "anchor_time": anchor_time,
        "confirm_index": int(confirm_index),
        "confirmed_at": confirm_time,
        "status": "PROVISIONAL",
        "status_index": int(confirm_index),
        "expires_index": None,
        "expires_at": None,
        "touches": 0,
        "last_touch_index": None,
        "invalidated_index": None,
        "invalidated_at": None,
        "strength": float(strength),
        "source": "SMC",
        "meta": meta or {},
    }


def _zone_replay(zone, bars, interval, ttl, atr_series, tick_size):
    """按已收盘 bar 逐根回放 PROVISIONAL → ACTIVE → MITIGATED/INVALIDATED/EXPIRED。"""
    confirm_index = int(zone["confirm_index"])
    ttl = int(ttl)
    zone["expires_index"] = confirm_index + ttl
    span = core_interval_seconds(interval)
    confirm_epoch = core_epoch(zone.get("confirmed_at"))
    if confirm_epoch is not None and span > 0:
        zone["expires_at"] = core_format_time(confirm_epoch + ttl * span)

    status = "PROVISIONAL"
    status_index = confirm_index
    direction = str(zone["direction"]).upper()
    top = float(zone["top"])
    bottom = float(zone["bottom"])
    mid = (top + bottom) / 2.0
    for index in range(confirm_index + 1, len(bars)):
        if index - confirm_index > ttl:
            status = "EXPIRED"
            status_index = index
            break
        if status == "PROVISIONAL":
            status = "ACTIVE"
            status_index = index
        bar = bars[index]
        atr = atr_series[index] if index < len(atr_series) else None
        if atr is None:
            atr = atr_series[confirm_index] if confirm_index < len(atr_series) else None
        buffer = core_zone_buffer(mid, top, bottom, atr=atr, tick_size=tick_size)
        close = _sc_close(bar)
        high = _sc_high(bar)
        low = _sc_low(bar)
        if direction == "BULL":
            if close < bottom - buffer or low < bottom - 2.0 * buffer:
                status = "INVALIDATED"
                status_index = index
                zone["invalidated_index"] = index
                zone["invalidated_at"] = _sc_time(bar)
                break
            if low <= top and high >= bottom:
                zone["touches"] = int(zone.get("touches") or 0) + 1
                zone["last_touch_index"] = index
                if status == "ACTIVE":
                    status = "MITIGATED"
                    status_index = index
        else:
            if close > top + buffer or high > top + 2.0 * buffer:
                status = "INVALIDATED"
                status_index = index
                zone["invalidated_index"] = index
                zone["invalidated_at"] = _sc_time(bar)
                break
            if high >= bottom and low <= top:
                zone["touches"] = int(zone.get("touches") or 0) + 1
                zone["last_touch_index"] = index
                if status == "ACTIVE":
                    status = "MITIGATED"
                    status_index = index
    zone["status"] = status
    zone["status_index"] = status_index
    return zone


def core_build_zones(
    bars,
    interval="",
    pivot_size=3,
    atr_period=14,
    max_zones=200,
    ttl_bars=None,
    tick_size=None,
):
    """从已收盘 K 线构建区域快照（OB/FVG/SWING/STRUCTURE）。

    纯函数、确定性：同一段 K 线得到完全相同的区域几何与状态（B16）；状态机
    按 bar close 回放，不使用未来数据。返回按确认顺序升序的区域列表。
    """
    if not bars or len(bars) < 3:
        return []
    size = int(pivot_size)
    if size <= 0:
        return []
    n = len(bars)
    ttl = int(ttl_bars) if ttl_bars is not None else core_zone_ttl(interval)
    atr_series = core_atr_series(bars, atr_period)
    zones = []

    events = core_structure_events(bars, size)
    for event in events:
        event_index = int(event["index"])
        event_atr = atr_series[event_index] if event_index < len(atr_series) else None
        if event_atr is None and len(atr_series) > 0:
            event_atr = atr_series[-1]
        event_atr = event_atr or 0.0
        block = core_order_block_for_event(
            bars, event, atr=event_atr, lookback=20, displacement_atr=0.5
        )
        if block is not None:
            break_bar = bars[event_index]
            body = abs(_sc_close(break_bar) - _sc_open(break_bar))
            strength = 1.0 if event_atr <= 0 else min(1.0, body / (event_atr * 2.0))
            zone = _zone_new(
                "ORDER_BLOCK",
                event["direction"],
                block["top"],
                block["bottom"],
                block["anchor_index"],
                block["anchor_time"],
                event_index,
                event["time"],
                strength,
                {
                    "eventKind": event["kind"],
                    "eventDirection": event["direction"],
                    "eventLevel": float(event["level"]),
                    "anchorIndex": int(block["anchor_index"]),
                },
            )
            if zone is not None:
                zones.append(zone)

        level = float(event["level"])
        pad = max(event_atr * 0.10, level * 0.0005)
        if str(event["direction"]).upper() == "BULL":
            zone_top = level
            zone_bottom = level - pad
        else:
            zone_top = level + pad
            zone_bottom = level
        zone = _zone_new(
            "STRUCTURE",
            event["direction"],
            zone_top,
            zone_bottom,
            event["anchor_index"],
            event["anchor_time"],
            event_index,
            event["time"],
            0.9,
            {
                "eventKind": event["kind"],
                "eventDirection": event["direction"],
                "eventLevel": level,
            },
        )
        if zone is not None:
            zones.append(zone)

    pivots = core_confirmed_pivots(bars, size)
    for pivot in pivots:
        pivot_bar = bars[int(pivot["index"])]
        zone = _zone_new(
            "SWING",
            "BULL" if pivot["kind"] == "LOW" else "BEAR",
            _sc_high(pivot_bar),
            _sc_low(pivot_bar),
            pivot["index"],
            pivot["time"],
            pivot["confirm_index"],
            _sc_time(bars[int(pivot["confirm_index"])]),
            0.8,
            {"pivotKind": pivot["kind"], "pivotPrice": float(pivot["price"])},
        )
        if zone is not None:
            zones.append(zone)

    for gap in core_fair_value_gaps(bars, lookback=None, include_filled=True):
        confirm_index = int(gap["confirm_index"])
        confirm_atr = atr_series[confirm_index] if confirm_index < len(atr_series) else None
        confirm_atr = confirm_atr or 0.0
        height = float(gap["top"]) - float(gap["bottom"])
        strength = 1.0 if confirm_atr <= 0 else min(1.0, height / confirm_atr)
        zone = _zone_new(
            "FVG",
            gap["direction"],
            gap["top"],
            gap["bottom"],
            gap["anchor_index"],
            gap["anchor_time"],
            confirm_index,
            _sc_time(bars[confirm_index]),
            strength,
            {
                "gapDirection": gap["direction"],
                "filledIndex": gap.get("filled_index"),
            },
        )
        if zone is not None:
            zones.append(zone)

    for zone in zones:
        _zone_replay(zone, bars, interval, ttl, atr_series, tick_size)

    zones.sort(
        key=lambda item: (
            item["confirm_index"],
            item["anchor_index"],
            ZONE_PRIORITY.get(item["zone_type"], 9),
            item["bottom"],
        )
    )
    limit = int(max_zones)
    if limit > 0 and len(zones) > limit:
        zones = zones[-limit:]
    return zones


def core_zone_is_usable(zone, direction):
    """区域是否可作为该方向的止损依据（B07/B08）。"""
    if not zone:
        return False
    status = str(zone.get("status", "ACTIVE")).upper()
    if status not in ("ACTIVE", "MITIGATED"):
        return False
    zone_direction = str(zone.get("direction", "")).upper()
    if zone_direction not in ("BULL", "BEAR"):
        return True
    return (direction > 0 and zone_direction == "BULL") or (
        direction < 0 and zone_direction == "BEAR"
    )


def core_resolve_stop_zone(zones, entry, target, direction, atr=None, tick_size=None):
    """多区域止损解析（B12/B13）：重叠区域取最外沿，方向冲突/目标重叠拒绝。

    ``target=None`` 时跳过目标重叠检查（策略先算止损再推目标，随后自行复查）。
    返回 ``{zone, primary, stop, buffer, overlap_count}``；``zone`` 是合并后的
    几何（top/bottom 取重叠区域并集），``primary`` 是最近/优先级最高的区域。
    """
    entry = float(entry)
    direction = int(direction)
    primary = core_select_zone(zones, entry, direction)
    if primary is None:
        return None

    merged = [primary]
    top = float(primary.get("top", 0))
    bottom = float(primary.get("bottom", 0))
    changed = True
    while changed:
        changed = False
        for zone in zones or []:
            if zone in merged or not core_zone_is_usable(zone, direction):
                continue
            zone_type = str(zone.get("type", "")).upper()
            if zone_type == "PREMIUM_DISCOUNT":
                continue
            zone_top = float(zone.get("top", 0))
            zone_bottom = float(zone.get("bottom", 0))
            if zone_top <= 0 or zone_bottom <= 0 or zone_top < zone_bottom:
                continue
            if zone_bottom <= top and zone_top >= bottom:
                top = max(top, zone_top)
                bottom = min(bottom, zone_bottom)
                merged.append(zone)
                changed = True

    # 同方向止损区与反方向区域重叠 = 方向冲突（B13）。
    for zone in zones or []:
        zone_direction = str(zone.get("direction", "")).upper()
        if direction > 0 and zone_direction != "BEAR":
            continue
        if direction < 0 and zone_direction != "BULL":
            continue
        status = str(zone.get("status", "ACTIVE")).upper()
        if status not in ("ACTIVE", "MITIGATED"):
            continue
        zone_top = float(zone.get("top", 0))
        zone_bottom = float(zone.get("bottom", 0))
        if zone_top <= 0 or zone_bottom <= 0 or zone_top < zone_bottom:
            continue
        if zone_bottom <= top and zone_top >= bottom:
            return None

    if target is not None:
        target = float(target)
        if bottom <= target <= top:
            return None

    buffer = core_zone_buffer(entry, top, bottom, atr=atr, tick_size=tick_size)
    if direction > 0:
        stop = bottom - buffer
    else:
        stop = top + buffer
    if stop <= 0:
        return None
    if direction > 0 and stop >= entry:
        return None
    if direction < 0 and stop <= entry:
        return None

    merged_zone = dict(primary)
    merged_zone["top"] = top
    merged_zone["bottom"] = bottom
    merged_zone["meta"] = dict(primary.get("meta") or {})
    merged_zone["meta"]["overlapCount"] = len(merged)
    merged_zone["meta"]["overlapZoneIds"] = [
        zone.get("public_id") or zone.get("id") for zone in merged if zone.get("public_id") or zone.get("id")
    ]
    return {
        "zone": merged_zone,
        "primary": primary,
        "stop": stop,
        "buffer": buffer,
        "overlap_count": len(merged),
    }
