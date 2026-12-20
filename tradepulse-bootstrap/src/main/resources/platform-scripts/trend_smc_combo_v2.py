"""趋势 + SMC 联动策略（P0，服务端唯一事实源）。

设计依据：docs/superpowers/specs/2026-12-09-trend-smc-signal-risk-design.md

规则（只使用已收盘 K 线，禁止未来函数）：
1. 执行周期 Supertrend(ATR 14, 3.0) 给出方向；
2. 高周期取执行周期的 4 倍周期真实 K 线（5m→15m、15m→1h、1h→4h、4h→1d），
   在 HTF 已收盘 K 线上跑 Supertrend(ATR 14, 3.0) 得到真正的 HTF bias；
3. SMC 结构：右侧 3 根确认的交替摆动高低点；收盘突破摆动高点 = bullish BOS/CHoCH，
   突破摆动低点 = bearish BOS/CHoCH；触发必须发生在当前收盘 bar；
4. 趋势执行周期、HTF、结构触发三者同向才出信号；
5. 区域（B06-B16）：共享 `core_build_zones` 生成 OB/FVG/SWING/STRUCTURE，按
   「离入场最近且在入场后方 → 优先级 → 锚点最新」选择；重叠区域取最外沿，
   方向冲突或目标落入止损区则放弃；止损 = 区域外沿 ∓ 缓冲（B14）；
6. 溢价/折价用于过滤逆势 CHoCH（溢价不追多、折价不追空），BOS 顺势不受影响；
   强/弱高低与 EQH/EQL 用于检查入场前方是否还有足够空间；
7. 止盈 = 2.5R；止损距离超过 8% 放弃；数据缺口（缺 K 线）时不出信号（B05）。

payload 额外字段：stop / target / zone_type / zone_top / zone_bottom / zoneTop /
zoneBottom / zone_key / zone_anchor_time / stop_source / trend_exec / trend_htf /
trend_state / trigger / thesis / atr，供计划、图表与「以损定仓」直接使用。
"""

# V2 实验副本：基于 trend_smc_combo.py 原样复制，当前未启用任何新规则。
# 约定：后续只在 V2 上做实验；trend_smc_combo.py 与 TREND_SMC_COMBO 保持不变。

ATR_PERIOD = 14
ST_MULT = 3.0
HTF_ATR_PERIOD = 14
HTF_MULT = 3.0
PIVOT_SIZE = 3
MAX_STOP_PCT = 0.08
RR = 2.5
LOOKBACK = 240
MAX_ZONES = 200
COOLDOWN_BARS = 8
DEFAULT_INTERVAL_SECONDS = 900
STRATEGY_ROLE = "TREND_STRUCTURE"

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


def _round_optional(value):
    return None if value is None else _round(value)


def _zone_type(zone):
    return str(zone.get("zone_type") or zone.get("type") or "SWING").upper()


def _nearest_above(values, price):
    candidates = [float(v) for v in values if v is not None and float(v) > price]
    return min(candidates) if candidates else None


def _nearest_below(values, price):
    candidates = [float(v) for v in values if v is not None and float(v) < price]
    return max(candidates) if candidates else None


def _structure_profile(pivots, eq_pairs, entry):
    highs = [p["price"] for p in pivots if p["kind"] == "HIGH"]
    lows = [p["price"] for p in pivots if p["kind"] == "LOW"]
    eqh_levels = [pair["second"]["price"] for pair in eq_pairs if pair["kind"] == "EQH"]
    eql_levels = [pair["second"]["price"] for pair in eq_pairs if pair["kind"] == "EQL"]
    strong_high = _nearest_above(highs, entry)
    strong_low = _nearest_below(lows, entry)
    weak_high = _nearest_below(highs, entry)
    weak_low = _nearest_above(lows, entry)
    return {
        "strongHigh": strong_high,
        "strongLow": strong_low,
        "weakHigh": weak_high,
        "weakLow": weak_low,
        "nearestEqh": _nearest_above(eqh_levels, entry),
        "nearestEql": _nearest_below(eql_levels, entry),
        "eqh": eqh_levels[-3:],
        "eql": eql_levels[-3:],
    }


def _permission_analysis(
    bars, htf_bars, htf_interval, event, profile, entry, atr, tick_size
):
    """B27-B29：权限输入 + R1-R8 输出；执行闸门由平台 Java 侧负责。"""
    trend = core_trend_regime(bars, ATR_PERIOD, ST_MULT)
    htf_bias = core_htf_structure_bias(htf_bars, PIVOT_SIZE)
    htf_atr = core_atr(htf_bars, HTF_ATR_PERIOD)
    htf_zones = core_build_zones(
        htf_bars, htf_interval, PIVOT_SIZE, HTF_ATR_PERIOD, MAX_ZONES,
        tick_size=tick_size,
    )
    point = core_htf_structure_point(
        htf_bars, htf_zones, entry, htf_atr, PIVOT_SIZE
    )
    trigger = core_ltf_trigger([event], bars, max_age=0)
    inputs = {
        "trendRegime": trend["regime"],
        "trendStrength": "%.8f" % trend["strength"],
        "htfStructureBias": htf_bias,
        "atHtfStructurePoint": point["bias"] != "NONE",
        "atHtfBearPoint": point["atBear"],
        "atHtfBullPoint": point["atBull"],
        "htfStructureReasons": point["reasons"],
        "mtfZone": core_mtf_zone(htf_bars, 100),
        "ltfTrigger": trigger["type"],
        "ltfDirection": trigger["direction"],
        "price": _round(entry),
        "rangeLow": _round_optional(profile["strongLow"]),
        "rangeHigh": _round_optional(profile["strongHigh"]),
        "rangeTolerance": _round(max(atr * 0.25, entry * 0.0005)),
    }
    permission = core_permission_state(inputs)
    permission["inputs"] = inputs
    return permission


def _strategy_timeframes(ctx, interval, htf_interval):
    mtf_interval = ctx.get("mtf_interval") or ctx.get("mtfInterval")
    return {
        "execution": interval,
        "mtf": mtf_interval,
        "htf": htf_interval,
    }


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

    tick_size = ctx.get("tick_size")
    if tick_size is None:
        tick_size = ctx.get("tickSize")

    zones = core_build_zones(
        bars, interval, PIVOT_SIZE, ATR_PERIOD, MAX_ZONES, tick_size=tick_size
    )
    resolved = core_resolve_stop_zone(
        zones, entry, None, trend_exec, atr=atr, tick_size=tick_size
    )
    if resolved is None:
        return {"side": "FLAT"}
    zone = resolved["zone"]
    primary = resolved["primary"]
    zone_top = _f(zone.get("top"))
    zone_bottom = _f(zone.get("bottom"))
    zone_type = _zone_type(primary)
    stop = _f(resolved.get("stop"))
    if stop <= 0:
        return {"side": "FLAT"}
    risk = entry - stop if trend_exec > 0 else stop - entry
    max_stop_pct = _f((ctx.get("params") or {}).get("max_stop_pct", MAX_STOP_PCT))
    if max_stop_pct <= 0:
        max_stop_pct = MAX_STOP_PCT
    if risk <= 0 or risk / entry > max_stop_pct or risk < 0.0005 * entry:
        return {"side": "FLAT"}

    target = entry + RR * risk if trend_exec > 0 else entry - RR * risk
    # B13：目标落在止损区域内说明风险收益结构冲突，放弃。
    if zone_bottom <= target <= zone_top:
        return {"side": "FLAT"}

    pivots = core_confirmed_pivots(bars, PIVOT_SIZE)
    eq_pairs = core_equal_highs_lows(pivots, tolerance_pct=0.05)
    profile = _structure_profile(pivots, eq_pairs, entry)
    permission = _permission_analysis(
        bars, htf_bars, htf_interval, event, profile, entry, atr, tick_size
    )

    # B03：强/弱高低与等高/等低检查——入场前方至少要有 0.5 ATR 或 1R 的空间，
    # 避免刚突破就撞上未消化的阻力/支撑。
    required_room = max(atr * 0.5, risk)
    if trend_exec > 0:
        if profile["strongHigh"] is not None and profile["strongHigh"] - entry < required_room:
            return {"side": "FLAT"}
        if profile["nearestEqh"] is not None and profile["nearestEqh"] - entry < required_room:
            return {"side": "FLAT"}
    else:
        if profile["strongLow"] is not None and entry - profile["strongLow"] < required_room:
            return {"side": "FLAT"}
        if profile["nearestEql"] is not None and entry - profile["nearestEql"] < required_room:
            return {"side": "FLAT"}

    premium_discount = core_premium_discount(bars, 100)
    event_kind = str(event.get("kind", "bos")).upper()
    # B03：溢价不追多、折价不追空；只约束逆势 CHoCH，顺势 BOS 不受影响。
    if event_kind == "CHOCH" and premium_discount:
        pd_zone = premium_discount["zone"]
        if trend_exec > 0 and pd_zone == "PREMIUM":
            return {"side": "FLAT"}
        if trend_exec < 0 and pd_zone == "DISCOUNT":
            return {"side": "FLAT"}

    fvg_zones = [
        item
        for item in zones
        if _zone_type(item) == "FVG" and core_zone_is_usable(item, trend_exec)
    ]
    fvg_confluence = False
    for item in fvg_zones:
        item_top = _f(item.get("top"))
        item_bottom = _f(item.get("bottom"))
        if trend_exec > 0 and item_top >= stop and item_bottom <= entry:
            fvg_confluence = True
            break
        if trend_exec < 0 and item_top >= entry and item_bottom <= stop:
            fvg_confluence = True
            break

    current_at = core_epoch(bar_time)
    if current_at is not None and _last_signal_at is not None:
        if current_at - _last_signal_at < _cooldown_seconds(interval):
            return {"side": "FLAT"}
    if current_at is not None:
        _last_signal_at = current_at

    trend_name = "BULL" if trend_exec > 0 else "BEAR"
    anchor_time = primary.get("anchor_time") or zone.get("anchor_time")
    zone_key = "%s|%s|%s|%s" % (
        ctx.get("instrument_id") or "",
        interval,
        zone_type,
        anchor_time or "",
    )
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
    zone_status = zone.get("status") or primary.get("status") or "ACTIVE"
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
            "status": zone_status,
            "anchorTime": anchor_time,
            "overlapCount": int(resolved.get("overlap_count") or 1),
            "zoneKey": zone_key,
        },
        "premiumDiscount": premium_discount["zone"] if premium_discount else None,
        "premiumDiscountRange": (
            {
                "premiumStart": _round(premium_discount["premiumStart"]),
                "discountEnd": _round(premium_discount["discountEnd"]),
                "equilibrium": _round(premium_discount["equilibrium"]),
            }
            if premium_discount
            else None
        ),
        "structure": {
            "strongHigh": _round_optional(profile["strongHigh"]),
            "strongLow": _round_optional(profile["strongLow"]),
            "weakHigh": _round_optional(profile["weakHigh"]),
            "weakLow": _round_optional(profile["weakLow"]),
            "eqh": [_round_optional(value) for value in profile["eqh"]],
            "eql": [_round_optional(value) for value in profile["eql"]],
        },
        "fvg": {"count": len(fvg_zones), "confluence": fvg_confluence},
        "permission": {
            "state": permission["state"],
            "sizeMultiplier": permission["sizeMultiplier"],
            "reason": permission["reason"],
        },
    }
    return {
        "side": "BUY" if trend_exec > 0 else "SELL",
        "strength": "0.9" if fvg_confluence else "0.8",
        "reason": "trend_%s+smc_%s" % (trend_name.lower(), event_kind.lower()),
        "stop": _round(stop),
        "target": _round(target),
        "stop_source": "ZONE",
        "stop_pct": _round(risk / entry),
        "max_stop_pct": _round(max_stop_pct),
        "size_multiplier": permission["sizeMultiplier"],
        "strategy_role": STRATEGY_ROLE,
        "timeframes": _strategy_timeframes(ctx, interval, htf_interval),
        "permission": permission,
        "zone_type": zone_type,
        "zone_top": _round(zone_top),
        "zone_bottom": _round(zone_bottom),
        "zoneTop": _round(zone_top),
        "zoneBottom": _round(zone_bottom),
        "zone_key": zone_key,
        "zone_anchor_time": anchor_time,
        "zone_status": zone_status,
        "trend_exec": trend_state["exec"],
        "trend_htf": trend_state["htf"],
        "trend_state": trend_state,
        "trigger": trigger,
        "thesis": thesis,
        "atr": _round(atr),
        "tick_size": _round_optional(tick_size),
        "tickSize": _round_optional(tick_size),
    }
