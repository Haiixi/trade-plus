"""超级趋势特殊形态策略 — hand-written Python port of the Pine v5 strategy.

This module is a **user chart script**, not a normal importable library: the
chart host (``tradepulse_runtime.chart_compute``) loads it as *source text*,
validates its AST, and executes ``init``/``step`` inside a sandbox. It is a
manual, faithful port of ``docs/references/strategy/超级趋势特殊形态策略.txt``
(Pine v5 ``strategy(...)``, 213 lines). Statements are executed bar by bar,
top to bottom, mirroring Pine's per-bar evaluation order.

Faithful to the source (verified line by line):

- Wilder ATR(10) recursion (``ta.atr`` reference behaviour): ``na`` for the
  first 9 bars, bar 9 is the simple mean of the first ten true ranges, later
  bars use ``atr = (tr + 9 * prev_atr) / 10``. The first bar's true range is
  ``high - low``. Length 10 is fixed, matching the source (not a param).
- Band pivot ratchet with ``nz`` seeds: raw bands are ``na`` while ATR is
  ``na``; each pivot condition is two independent disjuncts and comparisons
  against ``na`` are false, exactly as in Pine. When either disjunct holds,
  the raw band is selected verbatim — which is itself ``na`` during the ATR
  warmup whenever ``close[1]`` is beyond the ``nz``'d ``0.0`` seed. With
  positive prices: the lower band is ``0.0`` on bars 0..8, the upper band is
  ``0.0`` on bar 0 and ``na`` on bars 1..8. From bar 9 the bands are real.
- Direction logic including ``na(atr[1])`` forcing ``direction = 1`` on bars
  0..9, evaluated against the final (ratcheted) bands of the current bar.
  ``direction == 1`` plots the bear/upper line (趋势看跌), ``direction == -1``
  plots the bull/lower line (趋势看涨). Faithful quirk kept: on bar 0 the
  ``bear`` line emits ``0.0`` (direction is 1 and the final upper band is
  ``0.0``) while bars 1..8 emit ``None`` (the selected upper band is na);
  ``bull`` emits ``None`` throughout the warmup.
- Pattern confirmed at bar t for bar t-5 (``high[5] == ta.highest(high, 15)``,
  exact float equality; ``na`` until 15 bars exist). Markers anchor on bar t.
- Wave tracking (50-bar highest/lowest, 50-bar SMA of bar range, 120-bar SMA
  of volume) and the ``signal[1..4]`` re-arm guard.
- Magic 9 (TD setup) and countdown 13, including the faithful quirk that a
  countdown is never reset once it reaches 13 (only ``setupCount == ∓9``
  re-arms/resets the *other* side's counter), so ``buy_e`` / ``sell_e`` keep
  evaluating true for long stretches.
- Position management and all four stop conditions per side, evaluated with
  the position counts as of the start of the bar, in the source's statement
  order. ``long_stop_three`` / ``short_stop_three`` compare the profit against
  ``other_profit_limit`` with exact decimal arithmetic (the host injects
  :class:`decimal.Decimal`): the source means *strictly greater than* the
  threshold, and the float expression ``(close / entry - 1) * 100`` yields
  ``1.200000000000001`` when the decimal profit is exactly 1.2%, which would
  close one bar early (review E3). The stored ``long_profit`` /
  ``short_profit`` series stay floats for reporting; only the comparison is
  decimal. Faithful quirks kept: with default params the stored short stop
  profit always collapses to ``short_price * (1 - max_profit)`` =
  ``short_price * 0.964`` regardless of ATR, because the ``min_profit`` floor
  (0.8%) is always above the ``max_profit`` cap (3.6%) after the ``max``.
- Events are emitted in the source order of the six ``plotshape`` calls:
  buy_c → reversalUp, sell_c → reversalDown, long → openLong,
  short → openShort, long_stop → closeLong, short_stop → closeShort.
  Several can fire on one bar; no event is synthesised beyond those plots.

Deliberate mapping differences (visual only, no numeric impact): Pine's
``strategy.entry`` / ``strategy.close`` calls become ``openLong`` /
``closeLong`` / ``openShort`` / ``closeShort`` events; the fills use the
hidden ``hl2`` series (``plot(src, display=display.none)``). Broker-side fill
assumptions (next-bar market fills, commissions) are out of scope: this study
only reports chart-anchored conditions, as the design requires zero trading
side effects.

State keys (carried across bars; every value is JSON-serialisable and finite;
``None`` stands for Pine ``na``):

- ``atr``: float | None — final Wilder ATR(10) at the end of the last
  processed bar (Pine ``atrValue[1]`` for the next bar). ``None`` for bars 0..8.
- ``tr_seed``: list[float] — first ten true ranges while ATR is still ``na``;
  cleared once ATR is seeded (then stays ``[]`` forever).
- ``lower_band``: float | None — final ratcheted lower band of the last bar
  (``0.0`` through the ATR warmup, real from bar 9).
- ``upper_band``: float | None — final ratcheted upper band of the last bar
  (``0.0`` on bar 0, ``None`` on warmup bars 1..8, real from bar 9).
- ``direction``: int | None — SuperTrend direction at the end of the last bar
  (Pine ``direction[1]`` for the next bar). 1 = bearish/upper line,
  -1 = bullish/lower line. ``None`` before the first bar.
- ``bull_run``: int — counter of completed/ongoing contiguous non-None runs of
  the ``bull`` line; segment ids are ``"bull-<n>"``.
- ``bear_run``: int — same for the ``bear`` line (``"bear-<n>"``).
- ``hl2_run``: int — same for the hidden ``hl2`` line (``"hl2-<n>"``).
- ``signal_hist``: list[bool|int] — last four ``signal`` values, oldest first
  (Pine ``signal[4]..signal[1]``); drives the wave re-arm guard.
- ``new_high_end_hist``: list[bool] — last four ``newHighEnd`` values, oldest
  first; feeds the ``newHighEnd[1..4]`` lookback.
- ``new_low_end_hist``: list[bool] — last four ``newLowEnd`` values, oldest
  first; feeds the ``newLowEnd[1..4]`` lookback.
- ``prev_new_high``: bool — previous bar's raw ``newHigh`` boolean (Pine
  ``newHigh[1]`` inside the ``newHighEnd`` expression). ``False`` before the
  second bar; checkpoints saved without this key resume as ``False``.
- ``prev_new_low``: bool — same for ``newLow`` / ``newLowEnd``.
- ``setup_count``: int — TD setup count (Pine ``var int setupCount``).
- ``buy_cd``: int — TD buy countdown (Pine ``var int buyCd``).
- ``sell_cd``: int — TD sell countdown (Pine ``var int sellCd``).
- ``buy_cd_active``: bool — buy countdown armed (Pine ``var bool buyCdActive``).
- ``sell_cd_active``: bool — sell countdown armed (Pine ``var bool sellCdActive``).
- ``long_count``: int — 0 or 1, long position open (Pine ``var int long_count``).
- ``short_count``: int — 0 or 1, short position open.
- ``long_price``: float | None — long entry price (``na`` when flat).
- ``short_price``: float | None — short entry price (``na`` when flat).
- ``long_profit``: float — last computed long profit percent (reset to 0 on close).
- ``short_profit``: float — last computed short profit percent (reset to 0 on close).
- ``long_stop_profit``: float | None — long stop-profit target (``na`` when flat).
- ``short_stop_profit``: float | None — short stop-profit target (``na`` when flat).
"""

META = {
    "schemaVersion": 2,
    "kind": "strategy",
    "name": "超级趋势特殊形态策略",
    "overlay": True,
    "warmup": 120,
    "params": [
        {"key": "factor", "type": "float", "default": 6.0, "min": 0.1, "max": 100.0, "step": 0.1,
         "group": "trend", "groupLabels": {"zh": "超级趋势", "en": "SUPERTREND"},
         "labels": {"zh": "ATR 倍数", "en": "ATR Factor"},
         "tooltip": {"zh": "超级趋势通道的 ATR 倍数，数值越大反转越迟钝",
                     "en": "ATR multiplier of the SuperTrend bands"}},
        {"key": "usually_profit", "type": "float", "default": 3.3, "min": 0.0, "max": 100.0, "step": 0.1,
         "group": "risk", "groupLabels": {"zh": "止盈与风控", "en": "PROFIT & RISK"},
         "labels": {"zh": "常规止盈倍数", "en": "Normal Profit Multiplier"},
         "tooltip": {"zh": "常规止盈的 ATR 倍数", "en": "ATR multiplier for the normal take-profit"}},
        {"key": "min_profit_pct", "type": "float", "default": 0.8, "min": 0.0, "max": 100.0, "step": 0.1,
         "group": "risk", "groupLabels": {"zh": "止盈与风控", "en": "PROFIT & RISK"},
         "labels": {"zh": "最小止盈 (%)", "en": "Min Profit (%)"},
         "tooltip": {"zh": "动态止盈的下限（百分比）", "en": "Lower bound (%) of the dynamic take-profit"}},
        {"key": "max_profit_pct", "type": "float", "default": 3.6, "min": 0.0, "max": 100.0, "step": 0.1,
         "group": "risk", "groupLabels": {"zh": "止盈与风控", "en": "PROFIT & RISK"},
         "labels": {"zh": "最大止盈 (%)", "en": "Max Profit (%)"},
         "tooltip": {"zh": "动态止盈的上限（百分比）", "en": "Upper bound (%) of the dynamic take-profit"}},
        {"key": "other_profit_limit", "type": "float", "default": 1.2, "min": 0.0, "max": 100.0, "step": 0.1,
         "group": "risk", "groupLabels": {"zh": "止盈与风控", "en": "PROFIT & RISK"},
         "labels": {"zh": "反转平仓门槛 (%)", "en": "Reversal Exit Threshold (%)"},
         "tooltip": {"zh": "浮盈超过该百分比后，反向信号触发平仓（百分比）",
                     "en": "Profit (%) above which a reversal signal closes the position"}},
    ],
    "series": [
        {"id": "bull", "kind": "line", "title": "趋势看涨", "visible": True, "color": "#E84A54", "width": 2},
        {"id": "bear", "kind": "line", "title": "趋势看跌", "visible": True, "color": "#00B883", "width": 2},
        {"id": "hl2", "kind": "line", "title": "HL2", "visible": False, "color": "#808080", "width": 1},
    ],
    "fills": [
        {"id": "bullFill", "a": "bull", "b": "hl2", "color": "#E84A54", "opacity": 0.10},
        {"id": "bearFill", "a": "bear", "b": "hl2", "color": "#00B883", "opacity": 0.10},
    ],
    "events": [
        {"kind": "reversalUp", "title": "反转买进", "marker": {"position": "belowBar", "shape": "labelUp", "text": "进", "color": "#4CAF50", "textColor": "#FFFFFF", "size": "small"}},
        {"kind": "reversalDown", "title": "反转卖出", "marker": {"position": "aboveBar", "shape": "labelDown", "text": "出", "color": "#FF5252", "textColor": "#FFFFFF", "size": "small"}},
        {"kind": "openLong", "title": "开多", "marker": {"position": "belowBar", "shape": "labelUp", "text": "开多", "color": "#4CAF50", "textColor": "#FFFFFF", "size": "small"}},
        {"kind": "openShort", "title": "开空", "marker": {"position": "aboveBar", "shape": "labelDown", "text": "开空", "color": "#FF5252", "textColor": "#FFFFFF", "size": "small"}},
        {"kind": "closeLong", "title": "平多", "marker": {"position": "aboveBar", "shape": "labelDown", "text": "平多", "color": "#FF5252", "textColor": "#FFFFFF", "size": "tiny"}},
        {"kind": "closeShort", "title": "平空", "marker": {"position": "belowBar", "shape": "labelUp", "text": "平空", "color": "#4CAF50", "textColor": "#FFFFFF", "size": "tiny"}},
    ],
    "capabilities": ["line", "segments", "fillBetween", "marker"],
}

# Pine literals kept as named constants (ta.atr(10), bars = 5, 3 * bars, 50,
# 120, degreeThrehold = 0.2, setup 9, countdown 13, wick factors 0.982/1.018).
ATR_LENGTH = 10
PATTERN_OFFSET = 5
PATTERN_WINDOW = 15
WAVE_WINDOW = 50
VOLUME_WINDOW = 120
DEGREE_THRESHOLD = 0.2
TD_SETUP = 9
TD_COUNTDOWN = 13
WICK_DOWN_FACTOR = 0.982
WICK_UP_FACTOR = 1.018


def init(params):
    return {
        "atr": None,
        "tr_seed": [],
        "lower_band": None,
        "upper_band": None,
        "direction": None,
        "bull_run": 0,
        "bear_run": 0,
        "hl2_run": 0,
        "signal_hist": [],
        "new_high_end_hist": [],
        "new_low_end_hist": [],
        "prev_new_high": False,
        "prev_new_low": False,
        "setup_count": 0,
        "buy_cd": 0,
        "sell_cd": 0,
        "buy_cd_active": False,
        "sell_cd_active": False,
        "long_count": 0,
        "short_count": 0,
        "long_price": None,
        "short_price": None,
        "long_profit": 0.0,
        "short_profit": 0.0,
        "long_stop_profit": None,
        "short_stop_profit": None,
    }


def step(ctx, state):
    # Only lists are nested; a shallow copy plus list copies keeps the caller's
    # checkpoint untouched (state passed in must never be mutated in place).
    s = {}
    for key in state:
        value = state[key]
        s[key] = list(value) if isinstance(value, list) else value

    p = ctx["params"]
    factor = float(p["factor"])
    usually_profit = float(p["usually_profit"])
    min_profit = float(p["min_profit_pct"]) * 0.01
    max_profit = float(p["max_profit_pct"]) * 0.01
    other_profit_limit = float(p["other_profit_limit"])

    bars = ctx["bars"]
    bar = ctx["bar"]
    n = len(bars)
    opens = [float(b["open"]) for b in bars]
    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]
    closes = [float(b["close"]) for b in bars]
    volumes = [float(b["volume"]) for b in bars]
    o = opens[-1]
    h = highs[-1]
    low = lows[-1]
    c = closes[-1]
    vol = volumes[-1]

    # Pine series subscripts: close[4], low[2], high[2], high[5], low[5],
    # close[1]. na (missing) until the window is long enough.
    prev_close = closes[-2] if n >= 2 else None
    close4 = closes[-5] if n >= 5 else None
    low2 = lows[-3] if n >= 3 else None
    high2 = highs[-3] if n >= 3 else None
    high5 = highs[-6] if n >= 6 else None
    low5 = lows[-6] if n >= 6 else None

    # --- SuperTrend: ATR (Wilder/RMA), bands, direction ---------------------
    # ta.atr: na while fewer than 10 bars; bar 9 = simple mean of the ten true
    # ranges; then (tr + 9 * prev) / 10. First bar's true range = high - low.
    prev_atr = s["atr"]
    if prev_close is None:
        tr = h - low
    else:
        tr = max(h - low, abs(h - prev_close), abs(low - prev_close))
    atr = None
    if prev_atr is None:
        s["tr_seed"].append(tr)
        if len(s["tr_seed"]) == ATR_LENGTH:
            atr = sum(s["tr_seed"]) / ATR_LENGTH
            s["tr_seed"] = []
    else:
        atr = (tr + (ATR_LENGTH - 1) * prev_atr) / ATR_LENGTH

    src = (h + low) / 2
    # Raw bands are na while atr is na; comparisons with na are false in Pine.
    raw_upper = src + factor * atr if atr is not None else None
    raw_lower = src - factor * atr if atr is not None else None
    prev_lower = 0.0 if s["lower_band"] is None else s["lower_band"]
    prev_upper = 0.0 if s["upper_band"] is None else s["upper_band"]
    # Each pivot condition is two independent disjuncts; when either holds the
    # raw band is kept verbatim -- during the ATR warmup that selected band is
    # na itself (close[1] beyond the nz'd 0.0 seed), otherwise the band goes
    # stale at the nz'd previous value.
    lower_raw = (raw_lower is not None and raw_lower > prev_lower) or (
        prev_close is not None and prev_close < prev_lower
    )
    lower_band = raw_lower if lower_raw else prev_lower
    upper_raw = (raw_upper is not None and raw_upper < prev_upper) or (
        prev_close is not None and prev_close > prev_upper
    )
    upper_band = raw_upper if upper_raw else prev_upper

    # na(atr[1]) is true while the previous bar had no ATR (bars 0..9).
    if prev_atr is None:
        direction = 1
    elif s["direction"] == 1:
        direction = -1 if c > upper_band else 1
    else:
        direction = 1 if c < lower_band else -1

    buy = direction == -1 and s["direction"] == 1
    sell = direction == 1 and s["direction"] == -1

    # --- Special pattern confirmed at bar t for bar t-5 ---------------------
    hh15 = max(highs[-PATTERN_WINDOW:]) if n >= PATTERN_WINDOW else None
    hh5 = max(highs[-PATTERN_OFFSET:]) if n >= PATTERN_OFFSET else None
    ll15 = min(lows[-PATTERN_WINDOW:]) if n >= PATTERN_WINDOW else None
    ll5 = min(lows[-PATTERN_OFFSET:]) if n >= PATTERN_OFFSET else None
    high_appear = (
        high5 is not None
        and hh15 is not None
        and hh5 is not None
        and high5 == hh15
        and high5 > hh5
    )
    low_appear = (
        low5 is not None
        and ll15 is not None
        and ll5 is not None
        and low5 == ll15
        and low5 < ll5
    )
    buy_c = low_appear and direction == -1
    sell_c = high_appear and direction == 1

    # --- Wave tracking (50-bar extremes / range SMA, 120-bar volume SMA) ----
    hhv = max(highs[-WAVE_WINDOW:]) if n >= WAVE_WINDOW else None
    llv = min(lows[-WAVE_WINDOW:]) if n >= WAVE_WINDOW else None
    new_high = hhv is not None and h == hhv
    new_low = llv is not None and low == llv
    lens = [abs(highs[i] - lows[i]) for i in range(n)]
    ma_len = sum(lens[-WAVE_WINDOW:]) / WAVE_WINDOW if n >= WAVE_WINDOW else None
    degree = ((c - o) / o) * 100
    change = c - o
    len_limit = ma_len is not None and (h - low) > ma_len
    # Pine newHigh[1] / newLow[1]: the previous bar's raw extreme booleans
    # (checkpoints saved before these keys existed resume as False).
    nh1 = bool(s.get("prev_new_high", False))
    new_high_end = ((nh1 and not new_high) or new_high) and change < 0 and len_limit
    nl1 = bool(s.get("prev_new_low", False))
    new_low_end = ((nl1 and not new_low) or new_low) and change > 0 and len_limit

    ma_vol = sum(volumes[-VOLUME_WINDOW:]) / VOLUME_WINDOW if n >= VOLUME_WINDOW else None
    volume_condition = ma_vol is not None and vol > ma_vol
    vol_up = volume_condition and degree >= DEGREE_THRESHOLD
    vol_down = volume_condition and degree <= -DEGREE_THRESHOLD

    sig_hist = s["signal_hist"]
    if (
        vol_up
        and (new_low_end or any(s["new_low_end_hist"]))
        and all(x != 1 for x in sig_hist)
    ):
        signal = 1
    elif (
        vol_down
        and (new_high_end or any(s["new_high_end_hist"]))
        and all(x != -1 for x in sig_hist)
    ):
        signal = -1
    else:
        signal = 0
    buy_d = signal == 1
    sell_d = signal == -1

    # --- Magic 9 setup + countdown 13 ---------------------------------------
    prev_setup = s["setup_count"]
    if close4 is None:
        setup_count = 0
    elif c < close4:
        setup_count = prev_setup - 1 if prev_setup < 0 else -1
    elif c > close4:
        setup_count = prev_setup + 1 if prev_setup > 0 else 1
    else:
        setup_count = 0

    buy_cd = s["buy_cd"]
    sell_cd = s["sell_cd"]
    buy_cd_active = s["buy_cd_active"]
    sell_cd_active = s["sell_cd_active"]
    if setup_count == -TD_SETUP:
        buy_cd = 0
        buy_cd_active = True
        sell_cd_active = False
    if setup_count == TD_SETUP:
        sell_cd = 0
        sell_cd_active = True
        buy_cd_active = False
    if buy_cd_active and low2 is not None and c <= low2:
        buy_cd += 1
    if sell_cd_active and high2 is not None and c >= high2:
        sell_cd += 1
    if buy_cd >= TD_COUNTDOWN:
        buy_cd_active = False
    if sell_cd >= TD_COUNTDOWN:
        sell_cd_active = False
    buy_e = setup_count == -TD_SETUP or buy_cd == TD_COUNTDOWN
    sell_e = setup_count == TD_SETUP or sell_cd == TD_COUNTDOWN

    # --- Extremes (long wicks) ----------------------------------------------
    buy_f = low <= WICK_DOWN_FACTOR * min(o, c)
    sell_f = h >= WICK_UP_FACTOR * max(o, c)

    # --- Position management (source statement order) -----------------------
    long_count = s["long_count"]
    short_count = s["short_count"]
    long_price = s["long_price"]
    short_price = s["short_price"]
    long_profit = s["long_profit"]
    short_profit = s["short_profit"]
    long_stop_profit = s["long_stop_profit"]
    short_stop_profit = s["short_stop_profit"]

    if long_count > 0:
        long_profit = (c / long_price - 1) * 100
        # 阈值比较用十进制精确算术（宿主注入 Decimal）：价格是十进制串，
        # float 的 (close/long_price-1)*100 在数学上恰好等于阈值时会给出
        # 1.200000000000001，把「严格超过」误判成「已超过」（评审 E3）。
        # 比较等价于 (close-long_price)*100 > limit*long_price，无容差。
        long_profit_exceeds = (
            (Decimal(str(c)) - Decimal(str(long_price))) * 100
            > Decimal(str(other_profit_limit)) * Decimal(str(long_price))
        )
    else:
        long_profit_exceeds = False
    if short_count > 0:
        short_profit = (1 - c / short_price) * 100
        # 同上的十进制精确比较：数学上等于阈值时不触发平仓。
        short_profit_exceeds = (
            (Decimal(str(short_price)) - Decimal(str(c))) * 100
            > Decimal(str(other_profit_limit)) * Decimal(str(short_price))
        )
    else:
        short_profit_exceeds = False

    long = buy_c and long_count == 0
    short = sell_c and short_count == 0

    # Stop conditions use the position counts as of the start of the bar.
    long_stop_one = sell and long_count > 0
    long_stop_two = (
        long_stop_profit is not None and c > long_stop_profit and long_count > 0
    )
    long_stop_three = (
        (sell_d or sell_e) and long_profit_exceeds and long_count > 0
    )
    long_stop_four = sell_f and long_count > 0
    long_stop = long_stop_one or long_stop_two or long_stop_three or long_stop_four

    short_stop_one = buy and short_count > 0
    short_stop_two = (
        short_stop_profit is not None and c < short_stop_profit and short_count > 0
    )
    short_stop_three = (
        (buy_d or buy_e) and short_profit_exceeds and short_count > 0
    )
    short_stop_four = buy_f and short_count > 0
    short_stop = (
        short_stop_one or short_stop_two or short_stop_three or short_stop_four
    )

    if long:
        long_price = c
        long_count = 1
        long_stop_profit = max(
            long_price + usually_profit * atr, long_price * (1 + min_profit)
        )
        long_stop_profit = min(long_stop_profit, long_price * (1 + max_profit))
    if short:
        short_price = c
        short_count = 1
        short_stop_profit = max(
            short_price - usually_profit * atr, short_price * (1 - min_profit)
        )
        short_stop_profit = min(short_stop_profit, short_price * (1 - max_profit))
    if long_stop:
        long_price = None
        long_count = 0
        long_profit = 0.0
        long_stop_profit = None
    if short_stop:
        short_price = None
        short_count = 0
        short_profit = 0.0
        short_stop_profit = None

    # --- Plotted lines (na gaps -> separate segments) -----------------------
    bull_value = lower_band if direction == -1 else None
    bear_value = upper_band if direction == 1 else None
    hl2_value = src
    if bull_value is None:
        bull_segment = None
    elif s["direction"] == -1 and s["bull_run"] > 0:
        bull_segment = f"bull-{s['bull_run']}"
    else:
        s["bull_run"] = s["bull_run"] + 1
        bull_segment = f"bull-{s['bull_run']}"
    if bear_value is None:
        bear_segment = None
    elif s["direction"] == 1 and s["bear_run"] > 0:
        bear_segment = f"bear-{s['bear_run']}"
    else:
        s["bear_run"] = s["bear_run"] + 1
        bear_segment = f"bear-{s['bear_run']}"
    if s["hl2_run"] == 0:
        s["hl2_run"] = 1
    hl2_segment = f"hl2-{s['hl2_run']}"

    # --- Roll the four-slot histories ---------------------------------------
    s["new_high_end_hist"] = (s["new_high_end_hist"] + [new_high_end])[-4:]
    s["new_low_end_hist"] = (s["new_low_end_hist"] + [new_low_end])[-4:]
    s["signal_hist"] = (sig_hist + [signal])[-4:]
    s["prev_new_high"] = new_high
    s["prev_new_low"] = new_low

    s["atr"] = atr
    s["lower_band"] = lower_band
    s["upper_band"] = upper_band
    s["direction"] = direction
    s["setup_count"] = setup_count
    s["buy_cd"] = buy_cd
    s["sell_cd"] = sell_cd
    s["buy_cd_active"] = buy_cd_active
    s["sell_cd_active"] = sell_cd_active
    s["long_count"] = long_count
    s["short_count"] = short_count
    s["long_price"] = long_price
    s["short_price"] = short_price
    s["long_profit"] = long_profit
    s["short_profit"] = short_profit
    s["long_stop_profit"] = long_stop_profit
    s["short_stop_profit"] = short_stop_profit

    ops = [
        {"op": "point", "layer": "bull", "value": bull_value, "segment": bull_segment},
        {"op": "point", "layer": "bear", "value": bear_value, "segment": bear_segment},
        {"op": "point", "layer": "hl2", "value": hl2_value, "segment": hl2_segment},
    ]
    # Source order of the six plotshape calls = same-bar emission order.
    if buy_c:
        ops.append({"op": "event", "kind": "reversalUp"})
    if sell_c:
        ops.append({"op": "event", "kind": "reversalDown"})
    if long:
        ops.append({"op": "event", "kind": "openLong"})
    if short:
        ops.append({"op": "event", "kind": "openShort"})
    if long_stop:
        ops.append({"op": "event", "kind": "closeLong"})
    if short_stop:
        ops.append({"op": "event", "kind": "closeShort"})
    return {"state": s, "ops": ops}
