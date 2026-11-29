"""SuperTrend special-pattern strategy, ported from the user-provided Pine v5 source."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, fields
from typing import Any, Literal

from tradepulse_runtime.quant.contract import Action, ActionType, ChartSpec, Level, Marker, Series
from tradepulse_runtime.quant.mathutil import RMA, bar_float, mean, true_range

Position = Literal["LONG", "SHORT"] | None

GREEN = "#089981"
RED = "#F23645"


@dataclass(frozen=True)
class SupertrendConfig:
    factor: float = 6.0
    atr_period: int = 10
    usually_profit_atr: float = 3.3
    min_profit_pct: float = 0.008
    max_profit_pct: float = 0.036
    other_profit_limit_pct: float = 1.2
    special_bars: int = 5
    swing_lookback: int = 50
    volume_ma_period: int = 120
    degree_threshold: float = 0.2
    # The Pine source has a few quirks. Defaults keep the intended behaviour;
    # flip these to True to reproduce the source literally.
    legacy_short_target: bool = False
    legacy_td_sticky: bool = False


def long_take_profit(entry: float, atr: float, cfg: SupertrendConfig) -> float:
    raw = entry + cfg.usually_profit_atr * atr
    return min(max(raw, entry * (1 + cfg.min_profit_pct)), entry * (1 + cfg.max_profit_pct))


def short_take_profit(entry: float, atr: float, cfg: SupertrendConfig) -> float:
    raw = entry - cfg.usually_profit_atr * atr
    if cfg.legacy_short_target:
        # Matches the source literally: min() picks the max-profit boundary.
        return min(max(raw, entry * (1 - cfg.min_profit_pct)), entry * (1 - cfg.max_profit_pct))
    return max(min(raw, entry * (1 - cfg.min_profit_pct)), entry * (1 - cfg.max_profit_pct))


class SupertrendStrategy:
    def __init__(self, cfg: SupertrendConfig | None = None):
        self.cfg = cfg or SupertrendConfig()
        c = self.cfg

        self._atr = RMA(c.atr_period)
        self._atr_value: float | None = None
        self._prev_atr: float | None = None
        self._upper: float | None = None
        self._lower: float | None = None
        self._prev_upper: float | None = None
        self._prev_lower: float | None = None
        self._direction: float | None = None
        self._prev_direction: float | None = None
        self._prev_close: float | None = None
        self._count = 0

        self._highs: deque[float] = deque(maxlen=max(c.swing_lookback, c.special_bars * 3, 15))
        self._lows: deque[float] = deque(maxlen=max(c.swing_lookback, c.special_bars * 3, 15))
        self._closes: deque[float] = deque(maxlen=6)
        self._volumes: deque[float] = deque(maxlen=c.volume_ma_period)
        self._lengths: deque[float] = deque(maxlen=c.swing_lookback)
        self._new_high_end_hist: deque[bool] = deque(maxlen=5)
        self._new_low_end_hist: deque[bool] = deque(maxlen=5)
        self._signal_hist: deque[int] = deque(maxlen=4)
        self._prev_new_high = False
        self._prev_new_low = False

        self._signal = 0
        self._setup_count = 0
        self._buy_cd = 0
        self._sell_cd = 0
        self._buy_cd_active = False
        self._sell_cd_active = False

        self._position: Position = None
        self._entry_price: float | None = None
        self._take_profit: float | None = None
        self._long_profit = 0.0
        self._short_profit = 0.0
        self._levels: list[Level] = []

        self._series_bull = Series(key="trend_bull", color=RED)
        self._series_bear = Series(key="trend_bear", color=GREEN)
        self._markers: list[Marker] = []
        self._actions: list[Action] = []
        self._alerts: list[dict[str, Any]] = []

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> "SupertrendStrategy":
        valid = {f.name for f in fields(SupertrendConfig)}
        unknown = set(params) - valid
        if unknown:
            raise ValueError(f"unknown supertrend params: {sorted(unknown)}")
        return cls(SupertrendConfig(**params))

    # ------------------------------------------------------------------
    # Execution

    def on_bar(self, bar: dict[str, str]) -> None:
        cfg = self.cfg
        t = bar["openTime"]
        o = bar_float(bar, "open")
        h = bar_float(bar, "high")
        low = bar_float(bar, "low")
        c = bar_float(bar, "close")
        v = bar_float(bar, "volume")

        self._count += 1
        tr = true_range(h, low, self._prev_close)
        atr = self._atr.update(tr)
        self._prev_atr = self._atr_value
        self._atr_value = atr

        src = (h + low) / 2
        upper_raw = src + cfg.factor * atr
        lower_raw = src - cfg.factor * atr
        if self._prev_upper is None or self._prev_lower is None or self._prev_close is None:
            upper, lower = upper_raw, lower_raw
        else:
            upper = (
                upper_raw
                if (upper_raw < self._prev_upper or self._prev_close > self._prev_upper)
                else self._prev_upper
            )
            lower = (
                lower_raw
                if (lower_raw > self._prev_lower or self._prev_close < self._prev_lower)
                else self._prev_lower
            )

        if self._prev_atr is None:
            direction = 1.0
        elif self._prev_direction == 1:
            direction = -1.0 if c > upper else 1.0
        else:
            direction = 1.0 if c < lower else -1.0

        buy_flip = direction == -1 and self._prev_direction == 1
        sell_flip = direction == 1 and self._prev_direction == -1

        self._highs.append(h)
        self._lows.append(low)
        self._closes.append(c)
        self._volumes.append(v)
        self._lengths.append(abs(h - low))

        highs = list(self._highs)
        lows = list(self._lows)
        closes = list(self._closes)

        bars = cfg.special_bars
        high_appear = low_appear = False
        if len(highs) >= bars * 3:
            high_appear = highs[-1 - bars] == max(highs[-bars * 3 :]) and highs[-1 - bars] > max(
                highs[-bars:]
            )
            low_appear = lows[-1 - bars] == min(lows[-bars * 3 :]) and lows[-1 - bars] < min(
                lows[-bars:]
            )
        buy_c = low_appear and direction == -1
        sell_c = high_appear and direction == 1

        new_high = new_low = False
        len_limit = False
        if len(highs) >= cfg.swing_lookback:
            new_high = h == max(highs)
            new_low = low == min(lows)
            avg_len = mean(self._lengths)
            len_limit = avg_len is not None and abs(h - low) > avg_len
        change = c - o
        new_high_end = ((self._prev_new_high and not new_high) or new_high) and change < 0 and len_limit
        new_low_end = ((self._prev_new_low and not new_low) or new_low) and change > 0 and len_limit
        self._prev_new_high = new_high
        self._prev_new_low = new_low

        degree = ((c - o) / o) * 100 if o else 0.0
        vol_up = vol_down = False
        if len(self._volumes) >= cfg.volume_ma_period:
            vol_ma = mean(self._volumes)
            if vol_ma is not None:
                vol_up = v > vol_ma and degree >= cfg.degree_threshold
                vol_down = v > vol_ma and degree <= -cfg.degree_threshold

        self._new_high_end_hist.append(new_high_end)
        self._new_low_end_hist.append(new_low_end)
        if vol_up and any(self._new_low_end_hist) and all(s != 1 for s in self._signal_hist):
            signal = 1
        elif vol_down and any(self._new_high_end_hist) and all(s != -1 for s in self._signal_hist):
            signal = -1
        else:
            signal = 0
        self._signal = signal
        self._signal_hist.append(signal)

        buy_e, sell_e = self._update_td(closes, lows, highs, c)

        buy_f = low <= 0.982 * min(o, c)
        sell_f = h >= 1.018 * max(o, c)

        if self._position == "LONG" and self._entry_price:
            self._long_profit = (c / self._entry_price - 1) * 100
        elif self._position == "SHORT" and self._entry_price:
            self._short_profit = (1 - c / self._entry_price) * 100

        long_stop = self._position == "LONG" and (
            sell_flip
            or (self._take_profit is not None and c > self._take_profit)
            or ((signal == -1 or sell_e) and self._long_profit > cfg.other_profit_limit_pct)
            or sell_f
        )
        short_stop = self._position == "SHORT" and (
            buy_flip
            or (self._take_profit is not None and c < self._take_profit)
            or ((signal == 1 or buy_e) and self._short_profit > cfg.other_profit_limit_pct)
            or buy_f
        )

        long_entry = buy_c and self._position != "LONG"
        short_entry = sell_c and self._position != "SHORT"

        if long_entry and self._position == "SHORT":
            self._close(t, c, "reverse")
        if short_entry and self._position == "LONG":
            self._close(t, c, "reverse")
        if long_entry:
            self._open(t, c, "LONG")
        if short_entry:
            self._open(t, c, "SHORT")
        if long_stop and self._position == "LONG":
            self._close(t, c, "stop")
        if short_stop and self._position == "SHORT":
            self._close(t, c, "stop")

        if buy_c:
            self._marker(t, "reversal_buy", "进", "label_up", "below", GREEN)
        if sell_c:
            self._marker(t, "reversal_sell", "出", "label_down", "above", RED)

        if self._position and self._levels:
            self._levels[-1].end_time = t

        self._series_bull.add(t, lower if direction == -1 else None)
        self._series_bear.add(t, upper if direction == 1 else None)

        self._prev_close = c
        self._prev_upper = upper
        self._prev_lower = lower
        self._prev_direction = direction

    def _update_td(
        self,
        closes: list[float],
        lows: list[float],
        highs: list[float],
        close: float,
    ) -> tuple[bool, bool]:
        cfg = self.cfg
        buy_e = sell_e = False
        if len(closes) >= 5:
            c4 = closes[-5]
            if close < c4:
                self._setup_count = self._setup_count - 1 if self._setup_count < 0 else -1
            elif close > c4:
                self._setup_count = self._setup_count + 1 if self._setup_count > 0 else 1
            else:
                self._setup_count = 0

            just_buy = just_sell = False
            if self._setup_count == -9:
                self._buy_cd = 0
                self._sell_cd = 0
                self._buy_cd_active = True
                self._sell_cd_active = False
                buy_e = True
                just_buy = True
            elif self._setup_count == 9:
                self._sell_cd = 0
                self._buy_cd = 0
                self._sell_cd_active = True
                self._buy_cd_active = False
                sell_e = True
                just_sell = True

            if len(lows) >= 3 and self._buy_cd_active:
                if not just_buy or cfg.legacy_td_sticky:
                    if close <= lows[-3]:
                        self._buy_cd += 1
                        if self._buy_cd >= 13:
                            self._buy_cd_active = False
                            buy_e = True
            if len(highs) >= 3 and self._sell_cd_active:
                if not just_sell or cfg.legacy_td_sticky:
                    if close >= highs[-3]:
                        self._sell_cd += 1
                        if self._sell_cd >= 13:
                            self._sell_cd_active = False
                            sell_e = True

            if cfg.legacy_td_sticky:
                buy_e = self._setup_count == -9 or self._buy_cd == 13
                sell_e = self._setup_count == 9 or self._sell_cd == 13
        return buy_e, sell_e

    def _open(self, t: str, price: float, side: Literal["LONG", "SHORT"]) -> None:
        atr = self._atr_value or 0.0
        self._position = side
        self._entry_price = price
        if side == "LONG":
            self._take_profit = long_take_profit(price, atr, self.cfg)
            self._action(t, "OPEN_LONG", price, "special_pattern")
            self._marker(t, "entry_long", "开多", "label_up", "below", GREEN)
            color = GREEN
        else:
            self._take_profit = short_take_profit(price, atr, self.cfg)
            self._action(t, "OPEN_SHORT", price, "special_pattern")
            self._marker(t, "entry_short", "开空", "label_down", "above", RED)
            color = RED
        self._levels.append(
            Level(
                key="take_profit",
                value=self._take_profit,
                start_time=t,
                end_time=t,
                style="dashed",
                color=color,
                label="止盈",
            )
        )

    def _close(self, t: str, price: float, reason: str) -> None:
        if self._position == "LONG":
            self._action(t, "CLOSE_LONG", price, reason)
            self._marker(t, "exit_long", "平多", "label_down", "above", RED)
            self._alerts.append({"key": "long_clear", "openTime": t})
        elif self._position == "SHORT":
            self._action(t, "CLOSE_SHORT", price, reason)
            self._marker(t, "exit_short", "平空", "label_up", "below", GREEN)
            self._alerts.append({"key": "short_clear", "openTime": t})
        self._position = None
        self._entry_price = None
        self._take_profit = None
        self._long_profit = 0.0
        self._short_profit = 0.0

    def _action(self, t: str, action: ActionType, price: float, reason: str) -> None:
        self._actions.append(Action(open_time=t, action=action, price=price, reason=reason))
        self._alerts.append({"key": action.lower(), "openTime": t})

    def _marker(
        self,
        t: str,
        key: str,
        text: str,
        shape: str,
        location: str,
        color: str,
    ) -> None:
        self._markers.append(
            Marker(open_time=t, key=key, text=text, shape=shape, location=location, color=color)
        )

    def snapshot(self) -> ChartSpec:
        return ChartSpec(
            series=[self._series_bull, self._series_bear],
            markers=list(self._markers),
            levels=list(self._levels),
            actions=list(self._actions),
            alerts=list(self._alerts),
            meta={
                "engine": "supertrend",
                "bars": self._count,
                "position": self._position,
                "direction": self._direction,
                "signal": self._signal,
                "setupCount": self._setup_count,
                "buyCountdown": self._buy_cd,
                "sellCountdown": self._sell_cd,
            },
        )