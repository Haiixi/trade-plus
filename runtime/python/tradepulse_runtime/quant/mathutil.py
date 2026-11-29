"""Small numeric helpers shared by quant engines."""

from __future__ import annotations

from collections.abc import Sequence


def bar_float(bar: dict[str, str], key: str) -> float:
    return float(bar[key])


def mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def true_range(high: float, low: float, prev_close: float | None) -> float:
    if prev_close is None:
        return high - low
    return max(high - low, abs(high - prev_close), abs(low - prev_close))


class RMA:
    """Wilder's smoothing (Pine ta.rma / ta.atr)."""

    def __init__(self, period: int):
        if period < 1:
            raise ValueError("period must be >= 1")
        self.period = period
        self.value: float | None = None
        self._seed_sum = 0.0
        self._count = 0

    def update(self, value: float) -> float:
        if self.value is None:
            self._seed_sum += value
            self._count += 1
            if self._count >= self.period:
                self.value = self._seed_sum / self.period
            return self.value if self.value is not None else 0.0
        self.value = (self.value * (self.period - 1) + value) / self.period
        return self.value