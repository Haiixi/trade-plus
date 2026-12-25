"""趋势纯函数（服务端唯一事实源，图表与策略共用）。

这个文件会被 ``tradepulse_runtime.analysis.core_prelude()`` 原样注入到
图表 / 策略沙箱里执行，因此 **不能写 import**，只能使用宿主提供的白名单
内置函数。所有函数都是无 IO 的纯计算，输入 bar 支持策略侧的 snake_case
（``open_time``）与图表侧的 camelCase（``openTime``）。
"""


def _tc_value(bar, *keys):
    for key in keys:
        if key in bar:
            return bar[key]
    return None


def _tc_float(bar, *keys):
    value = _tc_value(bar, *keys)
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def core_bar_open_time(bar):
    return _tc_value(bar, "open_time", "openTime")


def core_bar_open(bar):
    return _tc_float(bar, "open")


def core_bar_high(bar):
    return _tc_float(bar, "high", "high")


def core_bar_low(bar):
    return _tc_float(bar, "low", "low")


def core_bar_close(bar):
    return _tc_float(bar, "close", "close")


def core_interval_seconds(interval):
    """把 1m / 15m / 1h / 4h / 1d / 1w 或裸数字（分钟）转成秒。"""
    raw = str(interval or "").strip()
    if not raw:
        return 0
    suffix = raw[-1]
    if suffix in ("m", "h", "H", "d", "D", "w", "W"):
        amount_text = raw[:-1]
        if not amount_text.isdigit():
            return 0
        amount = int(amount_text)
        if suffix == "m":
            return amount * 60
        if suffix in ("h", "H"):
            return amount * 3600
        if suffix in ("d", "D"):
            return amount * 86400
        return amount * 604800
    if raw.isdigit():
        return int(raw) * 60
    if raw == "D":
        return 86400
    if raw == "W":
        return 604800
    return 0


def core_htf_interval(interval):
    """执行周期 → 高周期（按设计稿约定：5m→15m、15m→1h、1h→4h、4h→1d）。"""
    raw = str(interval or "").strip()
    table = {
        "1m": "5m",
        "5m": "15m",
        "15m": "1h",
        "1h": "4h",
        "4h": "1d",
        "1d": "1w",
        "1w": "1w",
    }
    if raw in table:
        return table[raw]
    span = core_interval_seconds(raw)
    if span <= 0:
        return "1h"
    target = span * 4
    if target % 604800 == 0:
        return str(target // 604800) + "w"
    if target % 86400 == 0:
        return str(target // 86400) + "d"
    if target % 3600 == 0:
        return str(target // 3600) + "h"
    return str(max(1, target // 60)) + "m"


def core_interval_label(seconds):
    value = int(seconds or 0)
    if value <= 0:
        return ""
    if value % 604800 == 0:
        return str(value // 604800) + "w"
    if value % 86400 == 0:
        return str(value // 86400) + "d"
    if value % 3600 == 0:
        return str(value // 3600) + "h"
    return str(max(1, value // 60)) + "m"


def core_infer_interval(bars):
    """从相邻 bar 的 open_time 中位数推断周期（图表预览没有 interval 入参时使用）。"""
    if not bars or len(bars) < 2:
        return ""
    deltas = []
    previous = core_epoch(core_bar_open_time(bars[0]))
    for bar in bars[1:]:
        current = core_epoch(core_bar_open_time(bar))
        if previous is None or current is None:
            continue
        delta = current - previous
        if delta > 0:
            deltas.append(delta)
        previous = current
    if not deltas:
        return ""
    deltas.sort()
    return core_interval_label(deltas[len(deltas) // 2])


def core_epoch(timestamp):
    """ISO-8601 UTC → 秒级整数（沙箱无 datetime，用 civil-from-days）。"""
    if timestamp is None:
        return None
    text = str(timestamp).strip()
    if not text:
        return None
    try:
        year = int(text[0:4])
        month = int(text[5:7])
        day = int(text[8:10])
        hour = int(text[11:13]) if len(text) >= 13 else 0
        minute = int(text[14:16]) if len(text) >= 16 else 0
        second = int(text[17:19]) if len(text) >= 19 else 0
    except (TypeError, ValueError):
        return None
    adjusted = year - (1 if month <= 2 else 0)
    era = (adjusted if adjusted >= 0 else adjusted - 399) // 400
    year_of_era = adjusted - era * 400
    day_of_year = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    day_of_era = year_of_era * 365 + year_of_era // 4 - year_of_era // 100 + day_of_year
    days = era * 146097 + day_of_era - 719468
    return days * 86400 + hour * 3600 + minute * 60 + second


def core_format_time(epoch_seconds):
    """秒级整数 → ISO-8601 UTC（仅用于重采样后的 open_time）。"""
    days = int(epoch_seconds) // 86400
    seconds = int(epoch_seconds) % 86400
    z = days + 719468
    era = (z if z >= 0 else z - 146096) // 146097
    day_of_era = z - era * 146097
    year_of_era = (day_of_era - day_of_era // 1460 + day_of_era // 36524 - day_of_era // 146096) // 365
    year = year_of_era + era * 400
    day_of_year = day_of_era - (365 * year_of_era + year_of_era // 4 - year_of_era // 100)
    month_prime = (5 * day_of_year + 2) // 153
    day = day_of_year - (153 * month_prime + 2) // 5 + 1
    month = month_prime + (3 if month_prime < 10 else -9)
    year = year + (1 if month <= 2 else 0)
    hour = seconds // 3600
    minute = (seconds % 3600) // 60
    second = seconds % 60
    return "%04d-%02d-%02dT%02d:%02d:%02dZ" % (year, month, day, hour, minute, second)


def _tc_fmt(value):
    text = "%.12f" % float(value)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def core_resample_bars(bars, interval=None, target_interval=None):
    """把执行周期 bar 聚合为高周期已收盘 bar（禁止使用未完成的当前 HTF bar）。"""
    if not bars:
        return []
    source_interval = interval or core_infer_interval(bars)
    target = target_interval or core_htf_interval(source_interval)
    source_span = core_interval_seconds(source_interval)
    target_span = core_interval_seconds(target)
    if source_span <= 0 or target_span <= 0 or target_span <= source_span:
        return list(bars)

    buckets = []
    current = None
    for bar in bars:
        stamp = core_epoch(core_bar_open_time(bar))
        if stamp is None:
            continue
        key = stamp // target_span
        if current is None or current["key"] != key:
            if current is not None:
                buckets.append(current)
            current = {
                "key": key,
                "open_time": core_format_time(key * target_span),
                "open": core_bar_open(bar),
                "high": core_bar_high(bar),
                "low": core_bar_low(bar),
                "close": core_bar_close(bar),
                "volume": 0.0,
            }
        else:
            current["high"] = max(current["high"], core_bar_high(bar))
            current["low"] = min(current["low"], core_bar_low(bar))
            current["close"] = core_bar_close(bar)
        volume = _tc_value(bar, "volume")
        try:
            current["volume"] += float(volume)
        except (TypeError, ValueError):
            pass
    if current is not None:
        buckets.append(current)

    # 最后一根执行 bar 若没有走完 HTF 桶，则该桶仍是「未收盘」，不能用于趋势判断。
    last_stamp = core_epoch(core_bar_open_time(bars[-1]))
    if last_stamp is not None and (last_stamp + source_span) % target_span != 0:
        buckets = buckets[:-1] if len(buckets) > 1 else []

    return [
        {
            "open_time": bucket["open_time"],
            "open": _tc_fmt(bucket["open"]),
            "high": _tc_fmt(bucket["high"]),
            "low": _tc_fmt(bucket["low"]),
            "close": _tc_fmt(bucket["close"]),
            "volume": _tc_fmt(bucket["volume"]),
        }
        for bucket in buckets
    ]


def core_has_gap(bars, interval, tolerance=1.5):
    """检测相邻 bar 是否缺根；数据缺口时不出信号（B05）。"""
    span = core_interval_seconds(interval) if interval else 0
    if span <= 0 or len(bars) < 2:
        return False
    previous = core_epoch(core_bar_open_time(bars[0]))
    for bar in bars[1:]:
        current = core_epoch(core_bar_open_time(bar))
        if previous is None or current is None:
            return True
        delta = current - previous
        if delta <= 0 or delta > span * float(tolerance):
            return True
        previous = current
    return False


def core_true_ranges(bars):
    out = []
    for index in range(1, len(bars)):
        high = core_bar_high(bars[index])
        low = core_bar_low(bars[index])
        previous_close = core_bar_close(bars[index - 1])
        out.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
    return out


def core_atr(bars, period):
    """Wilder RMA ATR（与图表 / 策略旧实现同口径）。"""
    period = int(period)
    if period <= 0:
        return None
    trs = core_true_ranges(bars)
    if len(trs) < period:
        return None
    value = sum(trs[:period]) / period
    for tr in trs[period:]:
        value = (value * (period - 1) + tr) / period
    return value


def core_atr_series(bars, period):
    """逐 bar Wilder ATR（与 ``core_atr(bars[:i+1], period)`` 同值，预热段为 None）。"""
    period = int(period)
    out = [None] * len(bars)
    if period <= 0 or len(bars) < period + 1:
        return out
    trs = core_true_ranges(bars)
    if len(trs) < period:
        return out
    value = sum(trs[:period]) / period
    out[period] = value
    for index in range(period + 1, len(bars)):
        value = (value * (period - 1) + trs[index - 1]) / period
        out[index] = value
    return out


def core_supertrend_directions(bars, atr_period=14, multiplier=3.0):
    """逐 bar Supertrend 方向：1=多头、-1=空头；warmup 不足为 0。"""
    atr_period = int(atr_period)
    multiplier = float(multiplier)
    count = len(bars)
    out = [0] * count
    if atr_period <= 0 or count < atr_period + 2:
        return out
    trs = core_true_ranges(bars)
    if len(trs) < atr_period:
        return out
    atr = sum(trs[:atr_period]) / atr_period
    final_upper = None
    final_lower = None
    direction = 1
    for index in range(atr_period, count):
        if index > atr_period:
            atr = (atr * (atr_period - 1) + trs[index - 1]) / atr_period
        high = core_bar_high(bars[index])
        low = core_bar_low(bars[index])
        close = core_bar_close(bars[index])
        hl2 = (high + low) / 2.0
        upper = hl2 + multiplier * atr
        lower = hl2 - multiplier * atr
        previous_close = core_bar_close(bars[index - 1])
        if final_upper is None or upper < final_upper or previous_close > final_upper:
            final_upper = upper
        if final_lower is None or lower > final_lower or previous_close < final_lower:
            final_lower = lower
        if direction > 0 and close < final_lower:
            direction = -1
        elif direction < 0 and close > final_upper:
            direction = 1
        out[index] = direction
    return out


def core_supertrend_direction(bars, atr_period=14, multiplier=3.0):
    directions = core_supertrend_directions(bars, atr_period, multiplier)
    return directions[-1] if directions else 0
