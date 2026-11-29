"""SMC/order-block core engine.

Scope of this first pass: swing/internal pivots, BOS/CHoCH, order blocks,
EQH/EQL, strong/weak highs and lows, premium/discount zones. FVG and MTF
levels remain for a later phase because they depend on request.security.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, Literal

from tradepulse_runtime.quant.contract import Band, ChartSpec, Level, Marker
from tradepulse_runtime.quant.mathutil import RMA, bar_float, true_range

BULLISH = 1
BEARISH = -1

GREEN = "#089981"
RED = "#F23645"
BLUE = "#2157f3"
GRAY = "#878b94"

INTERNAL_BULL_OB = "#3179f5"
INTERNAL_BEAR_OB = "#f77c80"
SWING_BULL_OB = "#1848cc"
SWING_BEAR_OB = "#b22833"


@dataclass(frozen=True)
class SMCConfig:
    swing_length: int = 50
    internal_length: int = 5
    equal_length: int = 3
    equal_threshold: float = 0.1
    atr_length: int = 200
    show_internal: bool = True
    show_swing: bool = True
    show_equal: bool = True
    show_swings: bool = False
    show_strong_weak: bool = True
    show_premium_discount: bool = False
    internal_ob_count: int = 5
    swing_ob_count: int = 5
    ob_filter: Literal["ATR", "RANGE"] = "ATR"
    ob_mitigation: Literal["CLOSE", "HIGHLOW"] = "HIGHLOW"
    confluence_filter: bool = False


@dataclass
class Pivot:
    current_level: float | None = None
    last_level: float | None = None
    crossed: bool = False
    bar_time: str | None = None
    bar_index: int | None = None


class PivotTracker:
    def __init__(self, size: int):
        if size < 1:
            raise ValueError("pivot size must be >= 1")
        self.size = size
        self.leg = 0
        self.high = Pivot()
        self.low = Pivot()

    def update(self, bars: list[dict[str, str]]) -> list[dict[str, Any]]:
        if len(bars) < self.size + 1:
            return []
        ref = bars[-1 - self.size]
        window = bars[-self.size :]
        ref_high = bar_float(ref, "high")
        ref_low = bar_float(ref, "low")
        new_leg_high = ref_high > max(bar_float(b, "high") for b in window)
        new_leg_low = ref_low < min(bar_float(b, "low") for b in window)
        new_leg = 0 if new_leg_high else 1 if new_leg_low else self.leg
        start_bull = self.leg == 0 and new_leg == 1
        start_bear = self.leg == 1 and new_leg == 0
        self.leg = new_leg

        index = len(bars) - 1 - self.size
        time = ref["openTime"]
        events: list[dict[str, Any]] = []
        if start_bull:
            events.append(
                {
                    "type": "pivot_low",
                    "level": ref_low,
                    "time": time,
                    "index": index,
                    "previous": self.low.current_level,
                }
            )
            self.low.last_level = self.low.current_level
            self.low.current_level = ref_low
            self.low.crossed = False
            self.low.bar_time = time
            self.low.bar_index = index
        elif start_bear:
            events.append(
                {
                    "type": "pivot_high",
                    "level": ref_high,
                    "time": time,
                    "index": index,
                    "previous": self.high.current_level,
                }
            )
            self.high.last_level = self.high.current_level
            self.high.current_level = ref_high
            self.high.crossed = False
            self.high.bar_time = time
            self.high.bar_index = index
        return events


class StructureTracker:
    def __init__(self) -> None:
        self.bias = 0

    def update(
        self,
        *,
        pivot_high: Pivot,
        pivot_low: Pivot,
        close: float,
        prev_close: float | None,
        internal: bool = False,
        extra_bull: bool = True,
        extra_bear: bool = True,
    ) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        if (
            pivot_high.current_level is not None
            and not pivot_high.crossed
            and prev_close is not None
            and prev_close < pivot_high.current_level < close
            and extra_bull
        ):
            tag = "CHoCH" if self.bias == BEARISH else "BOS"
            pivot_high.crossed = True
            self.bias = BULLISH
            events.append(
                {
                    "type": "structure",
                    "tag": tag,
                    "bias": BULLISH,
                    "level": pivot_high.current_level,
                    "time": pivot_high.bar_time,
                    "index": pivot_high.bar_index,
                    "internal": internal,
                }
            )
        if (
            pivot_low.current_level is not None
            and not pivot_low.crossed
            and prev_close is not None
            and prev_close > pivot_low.current_level > close
            and extra_bear
        ):
            tag = "CHoCH" if self.bias == BULLISH else "BOS"
            pivot_low.crossed = True
            self.bias = BEARISH
            events.append(
                {
                    "type": "structure",
                    "tag": tag,
                    "bias": BEARISH,
                    "level": pivot_low.current_level,
                    "time": pivot_low.bar_time,
                    "index": pivot_low.bar_index,
                    "internal": internal,
                }
            )
        return events


@dataclass
class OrderBlock:
    bar_high: float
    bar_low: float
    bar_time: str
    bias: int


class OrderBlockTracker:
    def __init__(self) -> None:
        self.blocks: list[OrderBlock] = []

    def add(
        self,
        bias: int,
        pivot_index: int | None,
        bars: list[dict[str, str]],
        parsed_highs: list[float],
        parsed_lows: list[float],
    ) -> OrderBlock | None:
        if pivot_index is None:
            return None
        start = max(0, pivot_index)
        end = len(bars)  # Pine slice(pivot.barIndex, bar_index) is end-exclusive
        if end <= start:
            return None
        if bias == BEARISH:
            values = parsed_highs[start:end]
            idx = start + values.index(max(values))
        else:
            values = parsed_lows[start:end]
            idx = start + values.index(min(values))
        block = OrderBlock(
            bar_high=parsed_highs[idx],
            bar_low=parsed_lows[idx],
            bar_time=bars[idx]["openTime"],
            bias=bias,
        )
        self.blocks.insert(0, block)
        if len(self.blocks) > 100:
            self.blocks.pop()
        return block

    def mitigate(self, bearish_source: float, bullish_source: float) -> list[OrderBlock]:
        removed: list[OrderBlock] = []
        kept: list[OrderBlock] = []
        for block in self.blocks:
            crossed = (block.bias == BEARISH and bearish_source > block.bar_high) or (
                block.bias == BULLISH and bullish_source < block.bar_low
            )
            (removed if crossed else kept).append(block)
        self.blocks = kept
        return removed

    def active(self, count: int) -> list[OrderBlock]:
        if count <= 0:
            return []
        return self.blocks[:count]


class SMCEngine:
    def __init__(self, cfg: SMCConfig | None = None):
        self.cfg = cfg or SMCConfig()
        c = self.cfg

        self._bars: list[dict[str, str]] = []
        self._parsed_highs: list[float] = []
        self._parsed_lows: list[float] = []
        self._atr = RMA(c.atr_length)
        self._tr_sum = 0.0
        self._count = 0
        self._prev_close: float | None = None

        self._swing = PivotTracker(c.swing_length)
        self._internal = PivotTracker(c.internal_length)
        self._equal = PivotTracker(c.equal_length)
        self._swing_structure = StructureTracker()
        self._internal_structure = StructureTracker()
        self._swing_ob = OrderBlockTracker()
        self._internal_ob = OrderBlockTracker()

        self._trailing_top: float | None = None
        self._trailing_bottom: float | None = None
        self._trailing_top_time: str | None = None
        self._trailing_bottom_time: str | None = None

        self._markers: list[Marker] = []
        self._alerts: list[dict[str, Any]] = []

    @classmethod
    def from_params(cls, params: dict[str, Any]) -> "SMCEngine":
        valid = {f.name for f in fields(SMCConfig)}
        unknown = set(params) - valid
        if unknown:
            raise ValueError(f"unknown smc params: {sorted(unknown)}")
        return cls(SMCConfig(**params))

    # ------------------------------------------------------------------
    # Execution

    def on_bar(self, bar: dict[str, str]) -> None:
        cfg = self.cfg
        t = bar["openTime"]
        o = bar_float(bar, "open")
        h = bar_float(bar, "high")
        low = bar_float(bar, "low")
        c = bar_float(bar, "close")

        self._bars.append(bar)
        self._count += 1
        tr = true_range(h, low, self._prev_close)
        self._tr_sum += tr
        atr_value = self._atr.update(tr)
        atr_measure = atr_value if self._atr.value is not None else None
        range_measure = self._tr_sum / self._count
        volatility = atr_measure if cfg.ob_filter == "ATR" and atr_measure else range_measure
        high_volatility = (h - low) >= 2 * volatility if volatility else False
        parsed_high = low if high_volatility else h
        parsed_low = h if high_volatility else low
        self._parsed_highs.append(parsed_high)
        self._parsed_lows.append(parsed_low)

        if self._trailing_top is None or h > self._trailing_top:
            self._trailing_top = h
            self._trailing_top_time = t
        if self._trailing_bottom is None or low < self._trailing_bottom:
            self._trailing_bottom = low
            self._trailing_bottom_time = t

        swing_events = self._swing.update(self._bars)
        internal_events = self._internal.update(self._bars)
        equal_events = self._equal.update(self._bars)

        self._handle_equal_events(equal_events, atr_measure)
        self._handle_swing_labels(swing_events)

        prev_close = self._prev_close
        confluence_bull = True
        confluence_bear = True
        if cfg.confluence_filter:
            confluence_bull = h - max(c, o) > min(c, o - low)
            confluence_bear = h - max(c, o) < min(c, o - low)

        internal_extra_bull = (
            self._internal.high.current_level != self._swing.high.current_level
            and confluence_bull
        )
        internal_extra_bear = (
            self._internal.low.current_level != self._swing.low.current_level
            and confluence_bear
        )
        internal_structure = (
            self._internal_structure.update(
                pivot_high=self._internal.high,
                pivot_low=self._internal.low,
                close=c,
                prev_close=prev_close,
                internal=True,
                extra_bull=internal_extra_bull,
                extra_bear=internal_extra_bear,
            )
            if cfg.show_internal
            else []
        )
        swing_structure = (
            self._swing_structure.update(
                pivot_high=self._swing.high,
                pivot_low=self._swing.low,
                close=c,
                prev_close=prev_close,
                internal=False,
            )
            if cfg.show_swing
            else []
        )

        for event in internal_structure:
            self._handle_structure(event, self._internal_ob, cfg.internal_ob_count)
        for event in swing_structure:
            self._handle_structure(event, self._swing_ob, cfg.swing_ob_count)

        bearish_source = c if cfg.ob_mitigation == "CLOSE" else h
        bullish_source = c if cfg.ob_mitigation == "CLOSE" else low
        for removed in self._internal_ob.mitigate(bearish_source, bullish_source):
            self._handle_ob_break(removed, internal=True, time=t)
        for removed in self._swing_ob.mitigate(bearish_source, bullish_source):
            self._handle_ob_break(removed, internal=False, time=t)

        self._prev_close = c

    def _handle_equal_events(self, events: list[dict[str, Any]], atr: float | None) -> None:
        cfg = self.cfg
        if not cfg.show_equal or not atr:
            return
        for event in events:
            previous = event.get("previous")
            level = event["level"]
            if previous is None or abs(previous - level) >= cfg.equal_threshold * atr:
                continue
            is_high = event["type"] == "pivot_high"
            self._markers.append(
                Marker(
                    open_time=event["time"],
                    key="equal_high" if is_high else "equal_low",
                    text="EQH" if is_high else "EQL",
                    shape="label_down" if is_high else "label_up",
                    location="above" if is_high else "below",
                    color=RED if is_high else GREEN,
                )
            )
            self._alerts.append(
                {"key": "equal_highs" if is_high else "equal_lows", "openTime": event["time"]}
            )

    def _handle_swing_labels(self, events: list[dict[str, Any]]) -> None:
        if not self.cfg.show_swings:
            return
        for event in events:
            previous = event.get("previous")
            level = event["level"]
            if event["type"] == "pivot_low":
                text = "LL" if previous is not None and level < previous else "HL"
                self._markers.append(
                    Marker(
                        open_time=event["time"],
                        key="swing_low",
                        text=text,
                        shape="label_up",
                        location="below",
                        color=GREEN,
                    )
                )
            else:
                text = "HH" if previous is not None and level > previous else "LH"
                self._markers.append(
                    Marker(
                        open_time=event["time"],
                        key="swing_high",
                        text=text,
                        shape="label_down",
                        location="above",
                        color=RED,
                    )
                )

    def _handle_structure(
        self,
        event: dict[str, Any],
        tracker: OrderBlockTracker,
        max_blocks: int,
    ) -> None:
        internal = bool(event["internal"])
        if internal and not self.cfg.show_internal:
            return
        if not internal and not self.cfg.show_swing:
            return
        bullish = event["bias"] == BULLISH
        self._markers.append(
            Marker(
                open_time=event["time"] or "",
                key="internal_" + event["tag"].lower() if internal else event["tag"].lower(),
                text=event["tag"],
                shape="label_down" if bullish else "label_up",
                location="above" if bullish else "below",
                color=GREEN if bullish else RED,
            )
        )
        self._alerts.append(
            {
                "key": f"{'internal' if internal else 'swing'}_{'bullish' if bullish else 'bearish'}_{event['tag'].lower()}",
                "openTime": event["time"],
            }
        )
        if max_blocks > 0:
            tracker.add(
                event["bias"],
                event.get("index"),
                self._bars,
                self._parsed_highs,
                self._parsed_lows,
            )

    def _handle_ob_break(self, block: OrderBlock, *, internal: bool, time: str) -> None:
        self._markers.append(
            Marker(
                open_time=time,
                key="internal_ob_break" if internal else "swing_ob_break",
                text="OB",
                shape="circle",
                location="at",
                color=RED if block.bias == BEARISH else GREEN,
            )
        )
        self._alerts.append(
            {
                "key": f"{'internal' if internal else 'swing'}_{'bearish' if block.bias == BEARISH else 'bullish'}_ob_break",
                "openTime": time,
            }
        )

    # ------------------------------------------------------------------
    # Snapshot

    def snapshot(self) -> ChartSpec:
        cfg = self.cfg
        current_time = self._bars[-1]["openTime"] if self._bars else ""
        bands: list[Band] = []

        for index, block in enumerate(self._internal_ob.active(cfg.internal_ob_count)):
            bullish = block.bias == BULLISH
            bands.append(
                Band(
                    key=f"ob_internal_{'bull' if bullish else 'bear'}_{index}",
                    start_time=block.bar_time,
                    end_time=current_time,
                    top=block.bar_high,
                    bottom=block.bar_low,
                    color=INTERNAL_BULL_OB if bullish else INTERNAL_BEAR_OB,
                    opacity=0.2,
                    border="none",
                )
            )
        for index, block in enumerate(self._swing_ob.active(cfg.swing_ob_count)):
            bullish = block.bias == BULLISH
            bands.append(
                Band(
                    key=f"ob_swing_{'bull' if bullish else 'bear'}_{index}",
                    start_time=block.bar_time,
                    end_time=current_time,
                    top=block.bar_high,
                    bottom=block.bar_low,
                    color=SWING_BULL_OB if bullish else SWING_BEAR_OB,
                    opacity=0.2,
                    border=SWING_BULL_OB if bullish else SWING_BEAR_OB,
                )
            )

        levels: list[Level] = []
        if (
            cfg.show_strong_weak
            and self._trailing_top is not None
            and self._trailing_bottom is not None
        ):
            top_strong = self._swing_structure.bias == BEARISH
            bottom_strong = self._swing_structure.bias == BULLISH
            levels.append(
                Level(
                    key="strong_high" if top_strong else "weak_high",
                    value=self._trailing_top,
                    start_time=self._trailing_top_time or current_time,
                    end_time=current_time,
                    style="solid",
                    color=RED,
                    label="Strong High" if top_strong else "Weak High",
                )
            )
            levels.append(
                Level(
                    key="strong_low" if bottom_strong else "weak_low",
                    value=self._trailing_bottom,
                    start_time=self._trailing_bottom_time or current_time,
                    end_time=current_time,
                    style="solid",
                    color=GREEN,
                    label="Strong Low" if bottom_strong else "Weak Low",
                )
            )

        if (
            cfg.show_premium_discount
            and self._trailing_top is not None
            and self._trailing_bottom is not None
        ):
            top = self._trailing_top
            bottom = self._trailing_bottom
            start = min(
                self._trailing_top_time or current_time,
                self._trailing_bottom_time or current_time,
            )
            bands.extend(
                [
                    Band(
                        key="premium",
                        start_time=start,
                        end_time=current_time,
                        top=top,
                        bottom=0.95 * top + 0.05 * bottom,
                        color=RED,
                        opacity=0.1,
                        border="none",
                    ),
                    Band(
                        key="equilibrium",
                        start_time=start,
                        end_time=current_time,
                        top=0.525 * top + 0.475 * bottom,
                        bottom=0.525 * bottom + 0.475 * top,
                        color=GRAY,
                        opacity=0.1,
                        border="none",
                    ),
                    Band(
                        key="discount",
                        start_time=start,
                        end_time=current_time,
                        top=0.95 * bottom + 0.05 * top,
                        bottom=bottom,
                        color=GREEN,
                        opacity=0.1,
                        border="none",
                    ),
                ]
            )
            levels.append(
                Level(
                    key="equilibrium",
                    value=(top + bottom) / 2,
                    start_time=start,
                    end_time=current_time,
                    style="dotted",
                    color=GRAY,
                    label="Equilibrium",
                )
            )

        return ChartSpec(
            markers=list(self._markers),
            bands=bands,
            levels=levels,
            alerts=list(self._alerts),
            meta={
                "engine": "smc",
                "bars": self._count,
                "swingBias": self._swing_structure.bias,
                "internalBias": self._internal_structure.bias,
                "swingPivotHigh": self._swing.high.current_level,
                "swingPivotLow": self._swing.low.current_level,
                "internalPivotHigh": self._internal.high.current_level,
                "internalPivotLow": self._internal.low.current_level,
                "swingOrderBlocks": len(self._swing_ob.blocks),
                "internalOrderBlocks": len(self._internal_ob.blocks),
            },
        )