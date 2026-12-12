"""纯趋势对照策略（B44）：只使用执行周期 Supertrend，不读取 SMC 结构/区域。

用途：B42 三组对照实验中的「纯趋势」基线。信号在 Supertrend 方向翻转时产生，
止损 = 1.5×ATR，止盈 = 2.0R；所有计算只使用已收盘 K 线。
"""

ATR_PERIOD = 14
ST_MULT = 3.0
LOOKBACK = 240
RR = 2.0
ATR_STOP_MULT = 1.5
MAX_STOP_PCT = 0.08
STRATEGY_ROLE = "TREND"

_last_bar_time = None


def _f(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _round(value):
    return "%.8f" % float(value)


def on_bar(ctx):
    global _last_bar_time

    bars = (ctx.get("bars") or [])[-LOOKBACK:]
    if len(bars) < ATR_PERIOD + 4:
        return {"side": "FLAT"}

    bar_time = ctx.get("bar", {}).get("open_time")
    if bar_time is None:
        bar_time = ctx.get("bar", {}).get("openTime")
    if bar_time is not None and bar_time == _last_bar_time:
        return {"side": "FLAT"}
    _last_bar_time = bar_time

    directions = core_supertrend_directions(bars, ATR_PERIOD, ST_MULT)
    if len(directions) < 2:
        return {"side": "FLAT"}
    direction = int(directions[-1])
    previous = int(directions[-2])
    if direction == 0 or direction == previous:
        return {"side": "FLAT"}

    entry = _f(bars[-1].get("close"))
    atr = core_atr(bars, ATR_PERIOD)
    if entry <= 0 or atr is None or atr <= 0:
        return {"side": "FLAT"}

    stop = entry - ATR_STOP_MULT * atr if direction > 0 else entry + ATR_STOP_MULT * atr
    risk = abs(entry - stop)
    if risk <= 0 or risk / entry > MAX_STOP_PCT:
        return {"side": "FLAT"}
    target = entry + RR * risk if direction > 0 else entry - RR * risk
    trend = "BULL" if direction > 0 else "BEAR"
    return {
        "side": "BUY" if direction > 0 else "SELL",
        "strength": "0.6",
        "reason": "pure_trend_supertrend_%s" % trend.lower(),
        "stop": _round(stop),
        "target": _round(target),
        "stop_source": "ATR",
        "atr": _round(atr),
        "stop_pct": _round(risk / entry),
        "max_stop_pct": _round(MAX_STOP_PCT),
        "strategy_role": STRATEGY_ROLE,
        "trend_state": {"exec": trend, "htf": None, "htfInterval": None},
        "trigger": {"type": "SUPERTREND_FLIP", "anchorTime": bar_time, "level": _round(entry)},
    }
