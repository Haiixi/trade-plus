"""纯 SMC 对照策略（B45）：只使用结构 BOS/CHoCH + 区域止损，不读取趋势方向。

用途：B42 三组对照实验中的「纯 SMC」基线。当前收盘出现 BOS/CHoCH 时，
从共享区域引擎选择入场后方的有效区域，止损 = 区域外沿 ∓ buffer，止盈 = 2.0R。
"""

PIVOT_SIZE = 3
ATR_PERIOD = 14
LOOKBACK = 240
MAX_ZONES = 200
RR = 2.0
MAX_STOP_PCT = 0.08
STRATEGY_ROLE = "STRUCTURE"

_last_bar_time = None


def _f(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _round(value):
    return "%.8f" % float(value)


def _interval(ctx):
    interval = ctx.get("interval") or ""
    if not interval:
        interval = core_infer_interval(ctx.get("bars") or [])
    return interval or ""


def on_bar(ctx):
    global _last_bar_time

    bars = (ctx.get("bars") or [])[-LOOKBACK:]
    if len(bars) < ATR_PERIOD + 8:
        return {"side": "FLAT"}

    bar_time = ctx.get("bar", {}).get("open_time")
    if bar_time is None:
        bar_time = ctx.get("bar", {}).get("openTime")
    if bar_time is not None and bar_time == _last_bar_time:
        return {"side": "FLAT"}
    _last_bar_time = bar_time

    interval = _interval(ctx)
    if core_has_gap(bars, interval):
        return {"side": "FLAT"}

    event = core_latest_event(core_structure_events(bars, PIVOT_SIZE), bars, 0)
    if event is None:
        return {"side": "FLAT"}
    direction = 1 if event.get("direction") == "BULL" else -1
    entry = _f(bars[-1].get("close"))
    atr = core_atr(bars, ATR_PERIOD)
    if entry <= 0 or atr is None or atr <= 0:
        return {"side": "FLAT"}

    tick_size = ctx.get("tick_size")
    if tick_size is None:
        tick_size = ctx.get("tickSize")
    zones = core_build_zones(
        bars, interval, PIVOT_SIZE, ATR_PERIOD, MAX_ZONES, tick_size=tick_size
    )
    resolved = core_resolve_stop_zone(
        zones, entry, None, direction, atr=atr, tick_size=tick_size
    )
    if resolved is None:
        return {"side": "FLAT"}
    zone = resolved["zone"]
    primary = resolved["primary"]
    stop = _f(resolved.get("stop"))
    risk = entry - stop if direction > 0 else stop - entry
    if stop <= 0 or risk <= 0 or risk / entry > MAX_STOP_PCT:
        return {"side": "FLAT"}
    target = entry + RR * risk if direction > 0 else entry - RR * risk
    zone_top = _f(zone.get("top"))
    zone_bottom = _f(zone.get("bottom"))
    if zone_bottom <= target <= zone_top:
        return {"side": "FLAT"}

    event_kind = str(event.get("kind", "")).upper()
    trend = "BULL" if direction > 0 else "BEAR"
    zone_type = str(primary.get("zone_type") or primary.get("type") or "SWING").upper()
    anchor_time = primary.get("anchor_time") or zone.get("anchor_time")
    zone_key = "%s|%s|%s|%s" % (
        ctx.get("instrument_id") or "",
        interval,
        zone_type,
        anchor_time or "",
    )
    return {
        "side": "BUY" if direction > 0 else "SELL",
        "strength": "0.7",
        "reason": "pure_smc_%s" % event_kind.lower(),
        "stop": _round(stop),
        "target": _round(target),
        "stop_source": "ZONE",
        "stop_pct": _round(risk / entry),
        "max_stop_pct": _round(MAX_STOP_PCT),
        "zone_type": zone_type,
        "zone_top": _round(zone_top),
        "zone_bottom": _round(zone_bottom),
        "zoneTop": _round(zone_top),
        "zoneBottom": _round(zone_bottom),
        "zone_key": zone_key,
        "zone_anchor_time": anchor_time,
        "zone_status": zone.get("status") or primary.get("status") or "ACTIVE",
        "atr": _round(atr),
        "strategy_role": STRATEGY_ROLE,
        "trend_state": {"exec": trend, "htf": None, "htfInterval": None},
        "trigger": {
            "type": event_kind,
            "anchorTime": event.get("anchor_time"),
            "level": _round(event.get("level", 0)),
        },
        "thesis": {
            "trend": {"exec": trend, "htf": None},
            "trigger": {
                "type": event_kind,
                "anchor": event.get("anchor_time"),
                "level": _round(event.get("level", 0)),
            },
            "zone": {
                "type": zone_type,
                "top": _round(zone_top),
                "bottom": _round(zone_bottom),
                "status": zone.get("status") or primary.get("status") or "ACTIVE",
                "anchorTime": anchor_time,
                "overlapCount": int(resolved.get("overlap_count") or 1),
                "zoneKey": zone_key,
            },
        },
    }
