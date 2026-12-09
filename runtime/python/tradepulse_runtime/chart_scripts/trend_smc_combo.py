"""趋势 + SMC 联动策略（P0，服务端唯一事实源）。

设计依据：docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md

规则（只使用已收盘 K 线，禁止未来函数）：
1. 执行周期 Supertrend(ATR 14, 3.0) 给出方向；
2. 用慢速 Supertrend(ATR 56, 3.0) 作为高周期偏置的代理（P0 不额外拉 HTF K 线）；
3. SMC 结构：3+3 根确认的摆动高低点；收盘突破摆动高点 = bullish BOS，
   突破摆动低点 = bearish BOS；
4. 三者同向才出信号；
5. 止损取最近有效订单块外沿（没有订单块则用最近摆动点），
   缓冲 = max(0.25×ATR, 10%×区域高度, 0.02%×价格)；
6. 止盈 = 2R；止损距离超过 8% 放弃（避免区域太远导致手数过小）。

payload 额外字段：stop / target / zone_type / zone_top / zone_bottom / trend_exec /
trend_htf / atr，供计划与「以损定仓」直接使用。
"""

from __future__ import annotations

from datetime import datetime

ATR_PERIOD = 14
ST_MULT = 3.0
SLOW_ATR_PERIOD = 56
SLOW_MULT = 3.0
PIVOT_LEFT = 3
PIVOT_RIGHT = 3
MAX_STOP_PCT = 0.08
RR = 2.0
LOOKBACK = 240
COOLDOWN_BARS = 8

_last_bar_time = None
_last_signal_at = None


def _f(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _true_ranges(bars):
    out = []
    for i in range(1, len(bars)):
        high = _f(bars[i].get("high"))
        low = _f(bars[i].get("low"))
        prev_close = _f(bars[i - 1].get("close"))
        out.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    return out


def _atr(bars, period):
    trs = _true_ranges(bars)
    if len(trs) < period or period <= 0:
        return None
    value = sum(trs[:period]) / period
    for tr in trs[period:]:
        value = (value * (period - 1) + tr) / period
    return value


def _supertrend_direction(bars, atr_period, multiplier):
    """返回最后一根 bar 的方向：1=多头，-1=空头；数据不足返回 0。"""
    if len(bars) < atr_period + 2:
        return 0
    trs = _true_ranges(bars)
    atr = sum(trs[:atr_period]) / atr_period
    final_upper = None
    final_lower = None
    direction = 1
    for i in range(atr_period, len(bars)):
        if i > atr_period:
            atr = (atr * (atr_period - 1) + trs[i - 1]) / atr_period
        high = _f(bars[i].get("high"))
        low = _f(bars[i].get("low"))
        close = _f(bars[i].get("close"))
        hl2 = (high + low) / 2.0
        upper = hl2 + multiplier * atr
        lower = hl2 - multiplier * atr
        prev_close = _f(bars[i - 1].get("close"))
        if final_upper is None or upper < final_upper or prev_close > final_upper:
            final_upper = upper
        if final_lower is None or lower > final_lower or prev_close < final_lower:
            final_lower = lower
        if direction > 0 and close < final_lower:
            direction = -1
        elif direction < 0 and close > final_upper:
            direction = 1
    return direction


def _pivots(bars):
    """3+3 确认的摆动点，返回 [(index, 'HIGH'|'LOW', price)]。"""
    pivots = []
    start = PIVOT_LEFT
    end = len(bars) - PIVOT_RIGHT
    for i in range(start, end):
        high = _f(bars[i].get("high"))
        low = _f(bars[i].get("low"))
        is_high = all(high >= _f(bars[j].get("high")) for j in range(i - PIVOT_LEFT, i + PIVOT_RIGHT + 1) if j != i)
        is_low = all(low <= _f(bars[j].get("low")) for j in range(i - PIVOT_LEFT, i + PIVOT_RIGHT + 1) if j != i)
        if is_high:
            pivots.append((i, "HIGH", high))
        elif is_low:
            pivots.append((i, "LOW", low))
    return pivots


def _recent_swing(pivots, kind, before_index):
    for index, pivot_kind, price in reversed(pivots):
        if index < before_index and pivot_kind == kind:
            return price
    return None


def _order_block(bars, break_index, direction):
    """突破前最后一根反向 K 线作为订单块，返回 (top, bottom) 或 None。"""
    start = max(0, break_index - 20)
    for i in range(break_index - 1, start - 1, -1):
        open_price = _f(bars[i].get("open"))
        close = _f(bars[i].get("close"))
        if direction > 0 and close < open_price:
            return _f(bars[i].get("high")), _f(bars[i].get("low"))
        if direction < 0 and close > open_price:
            return _f(bars[i].get("high")), _f(bars[i].get("low"))
    return None


def _break_direction(bars, pivots):
    """最后一根收盘是否突破最近摆动点：1 / -1 / 0。"""
    if len(bars) < 2:
        return 0
    last = len(bars) - 1
    close = _f(bars[last].get("close"))
    prev_close = _f(bars[last - 1].get("close"))
    swing_high = _recent_swing(pivots, "HIGH", last)
    swing_low = _recent_swing(pivots, "LOW", last)
    if swing_high is not None and prev_close <= swing_high < close:
        return 1
    if swing_low is not None and prev_close >= swing_low > close:
        return -1
    return 0


def _round(value):
    return f"{value:.8f}"


def _parse_time(value):
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _cooldown_seconds(interval):
    table = {
        "1m": 60,
        "5m": 300,
        "15m": 900,
        "1h": 3600,
        "4h": 14400,
        "1d": 86400,
    }
    return table.get(str(interval), 900) * COOLDOWN_BARS


def on_bar(ctx):
    global _last_bar_time

    bars = ctx.get("bars") or []
    if len(bars) < LOOKBACK:
        bars = bars[-LOOKBACK:]
    if len(bars) < SLOW_ATR_PERIOD + 10:
        return {"side": "FLAT"}

    bar_time = ctx.get("bar", {}).get("open_time")
    if bar_time is not None and bar_time == _last_bar_time:
        return {"side": "FLAT"}
    _last_bar_time = bar_time

    trend_exec = _supertrend_direction(bars, ATR_PERIOD, ST_MULT)
    trend_htf = _supertrend_direction(bars, SLOW_ATR_PERIOD, SLOW_MULT)
    if trend_exec == 0 or trend_exec != trend_htf:
        return {"side": "FLAT"}

    pivots = _pivots(bars)
    break_dir = _break_direction(bars, pivots)
    if break_dir == 0 or break_dir != trend_exec:
        return {"side": "FLAT"}

    global _last_signal_at
    current_at = _parse_time(bars[-1].get("open_time"))
    if current_at is not None and _last_signal_at is not None:
        if (current_at - _last_signal_at).total_seconds() < _cooldown_seconds(ctx.get("interval")):
            return {"side": "FLAT"}

    last = len(bars) - 1
    entry = _f(bars[last].get("close"))
    atr = _atr(bars, ATR_PERIOD)
    if atr is None or entry <= 0:
        return {"side": "FLAT"}

    zone = _order_block(bars, last, break_dir)
    zone_type = "ORDER_BLOCK"
    if zone is None:
        swing = _recent_swing(pivots, "LOW" if break_dir > 0 else "HIGH", last)
        if swing is None:
            return {"side": "FLAT"}
        zone = (swing, swing)
        zone_type = "SWING"

    zone_top, zone_bottom = zone
    if break_dir > 0:
        if zone_bottom >= entry:
            return {"side": "FLAT"}
        buffer = max(0.25 * atr, 0.10 * (zone_top - zone_bottom), entry * 0.0002)
        stop = zone_bottom - buffer
        risk = entry - stop
    else:
        if zone_top <= entry:
            return {"side": "FLAT"}
        buffer = max(0.25 * atr, 0.10 * (zone_top - zone_bottom), entry * 0.0002)
        stop = zone_top + buffer
        risk = stop - entry

    if risk <= 0 or risk / entry > MAX_STOP_PCT or risk < 0.0005 * entry:
        return {"side": "FLAT"}

    target = entry + RR * risk if break_dir > 0 else entry - RR * risk
    if current_at is not None:
        _last_signal_at = current_at
    return {
        "side": "BUY" if break_dir > 0 else "SELL",
        "strength": "0.8",
        "reason": "trend_smc_bos",
        "stop": _round(stop),
        "target": _round(target),
        "zone_type": zone_type,
        "zone_top": _round(zone_top),
        "zone_bottom": _round(zone_bottom),
        "trend_exec": "BULL" if trend_exec > 0 else "BEAR",
        "trend_htf": "BULL" if trend_htf > 0 else "BEAR",
        "atr": _round(atr),
    }
