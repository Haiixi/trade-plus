"""趋势 + SMC 联动策略（P0，服务端唯一事实源）。

设计依据：docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md

规则（只使用已收盘 K 线，禁止未来函数）：
1. 执行周期 Supertrend(ATR 14, 3.0) 给出方向；
2. 高周期取执行周期的 4 倍周期真实 K 线（5m→15m、15m→1h、1h→4h、4h→1d），
   在 HTF 已收盘 K 线上跑 Supertrend(ATR 14, 3.0) 得到真正的 HTF bias；
3. SMC 结构：右侧 3 根确认的交替摆动高低点；收盘突破摆动高点 = bullish BOS/CHoCH，
   突破摆动低点 = bearish BOS/CHoCH；触发必须发生在当前收盘 bar；
4. 趋势执行周期、HTF、结构触发三者同向才出信号；
5. 止损优先取触发前最后一根反向订单块外沿，没有合格订单块则回退最近摆动点，
   缓冲 = max(0.25×ATR, 10%×区域高度, 0.02%×价格)；
6. 止盈 = 2.5R；止损距离超过 8% 放弃；溢价/折价写入 thesis 供权限矩阵与前端使用；
7. 数据缺口（缺 K 线）时不出信号（B05）。

payload 额外字段：stop / target / zone_type / zone_top / zone_bottom / zoneTop /
zoneBottom / trend_exec / trend_htf / trend_state / trigger / thesis / atr，
供计划、图表与「以损定仓」直接使用。
"""

ATR_PERIOD = 14
ST_MULT = 3.0
HTF_ATR_PERIOD = 14
HTF_MULT = 3.0
PIVOT_SIZE = 3
MAX_STOP_PCT = 0.08
RR = 2.5
LOOKBACK = 240
COOLDOWN_BARS = 8
DEFAULT_INTERVAL_SECONDS = 900

_last_bar_time = None
_last_signal_at = None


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


def _htf_bars(ctx, bars, interval):
    # 必须在截断后的 bars 上重采样：runner 的 ctx.htf_bars 来自完整窗口（300 根），
    # 而本策略只用最近 LOOKBACK 根；混用会让图表预览与执行链路的 HTF bias 不一致。
    htf_interval = ctx.get("htf_interval") or core_htf_interval(interval)
    return core_resample_bars(bars, interval, htf_interval), htf_interval


def _cooldown_seconds(interval):
    span = core_interval_seconds(interval)
    if span <= 0:
        span = DEFAULT_INTERVAL_SECONDS
    return span * COOLDOWN_BARS


def _recent_swing(pivots, kind, before_index):
    for pivot in reversed(pivots):
        if pivot["index"] < before_index and pivot["kind"] == kind:
            return pivot
    return None


def on_bar(ctx):
    global _last_bar_time, _last_signal_at

    bars = ctx.get("bars") or []
    bars = bars[-LOOKBACK:]
    if len(bars) < HTF_ATR_PERIOD + 8:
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

    trend_exec = core_supertrend_direction(bars, ATR_PERIOD, ST_MULT)
    if trend_exec == 0:
        return {"side": "FLAT"}

    htf_bars, htf_interval = _htf_bars(ctx, bars, interval)
    if len(htf_bars) < HTF_ATR_PERIOD + 2:
        return {"side": "FLAT"}
    trend_htf = core_supertrend_direction(htf_bars, HTF_ATR_PERIOD, HTF_MULT)
    if trend_htf == 0 or trend_exec != trend_htf:
        return {"side": "FLAT"}

    events = core_structure_events(bars, PIVOT_SIZE)
    event = core_latest_event(events, bars, 0)
    if event is None:
        return {"side": "FLAT"}
    event_direction = 1 if event["direction"] == "BULL" else -1
    if event_direction != trend_exec:
        return {"side": "FLAT"}

    last = len(bars) - 1
    entry = _f(bars[last].get("close"))
    atr = core_atr(bars, ATR_PERIOD)
    if atr is None or entry <= 0:
        return {"side": "FLAT"}

    zone = core_order_block_for_event(
        bars, event, atr=atr, lookback=20, displacement_atr=0.5
    )
    zone_type = "ORDER_BLOCK"
    if zone is None:
        pivots = core_confirmed_pivots(bars, PIVOT_SIZE)
        swing = _recent_swing(
            pivots, "LOW" if trend_exec > 0 else "HIGH", event["index"]
        )
        if swing is None:
            return {"side": "FLAT"}
        zone = {
            "type": "SWING",
            "direction": "BULL" if trend_exec > 0 else "BEAR",
            "top": swing["price"],
            "bottom": swing["price"],
            "anchor_index": swing["index"],
            "anchor_time": swing["time"],
        }
        zone_type = "SWING"

    zone_top = _f(zone.get("top"))
    zone_bottom = _f(zone.get("bottom"))
    resolved = core_stop_for_zone(
        entry, zone_top, zone_bottom, trend_exec, atr=atr
    )
    if resolved is None:
        return {"side": "FLAT"}
    stop, _buffer = resolved
    risk = entry - stop if trend_exec > 0 else stop - entry
    if risk <= 0 or risk / entry > MAX_STOP_PCT or risk < 0.0005 * entry:
        return {"side": "FLAT"}

    premium_discount = core_premium_discount(bars, 100)

    current_at = core_epoch(bar_time)
    if current_at is not None and _last_signal_at is not None:
        if current_at - _last_signal_at < _cooldown_seconds(interval):
            return {"side": "FLAT"}

    target = entry + RR * risk if trend_exec > 0 else entry - RR * risk
    if current_at is not None:
        _last_signal_at = current_at

    trend_name = "BULL" if trend_exec > 0 else "BEAR"
    event_kind = str(event.get("kind", "bos")).upper()
    trend_state = {
        "exec": trend_name,
        "htf": "BULL" if trend_htf > 0 else "BEAR",
        "htfInterval": htf_interval,
    }
    trigger = {
        "type": event_kind,
        "anchorTime": event.get("anchor_time"),
        "level": _round(event.get("level", 0)),
    }
    thesis = {
        "trend": {"exec": trend_state["exec"], "htf": trend_state["htf"]},
        "trigger": {
            "type": event_kind,
            "anchor": event.get("anchor_time"),
            "level": _round(event.get("level", 0)),
        },
        "zone": {
            "type": zone_type,
            "top": _round(zone_top),
            "bottom": _round(zone_bottom),
            "status": "ACTIVE",
            "anchorTime": zone.get("anchor_time"),
        },
        "premiumDiscount": premium_discount["zone"] if premium_discount else None,
    }
    return {
        "side": "BUY" if trend_exec > 0 else "SELL",
        "strength": "0.8",
        "reason": "trend_%s+smc_%s" % (trend_name.lower(), event_kind.lower()),
        "stop": _round(stop),
        "target": _round(target),
        "stop_source": "ZONE",
        "zone_type": zone_type,
        "zone_top": _round(zone_top),
        "zone_bottom": _round(zone_bottom),
        "zoneTop": _round(zone_top),
        "zoneBottom": _round(zone_bottom),
        "trend_exec": trend_state["exec"],
        "trend_htf": trend_state["htf"],
        "trend_state": trend_state,
        "trigger": trigger,
        "thesis": thesis,
        "atr": _round(atr),
    }
