"""EQH/EQL 用夹具：两次冲高、两次探低，第二组相对第一组有可控的价差。

- `gap` 是第二组相对第一组的价差（0 表示完全等高）。
- 每条腿 6 根 bar，保证 swingLength=2 / equalBars=3 都能确认枢轴。
"""

from __future__ import annotations

from chart_testkit import make_bar


def _leg(bars: list[dict[str, str]], start_index: int, start_price: float, end_price: float) -> int:
    steps = 6
    price = start_price
    index = start_index
    for step in range(steps):
        price += (end_price - start_price) / steps
        previous = float(bars[-1]["close"]) if bars else price - 0.2
        bars.append(
            make_bar(
                f"2026-02-{1 + index // 288:02d}T{(index // 12) % 24:02d}:{(index % 12) * 5:02d}:00Z",
                previous,
                max(price, previous) + 0.3,
                min(price, previous) - 0.3,
                price,
                10.0,
            )
        )
        index += 1
    return index


def equal_bars(
    first_peak: float = 110.0,
    second_peak: float = 110.0,
    first_trough: float = 100.0,
    second_trough: float = 100.0,
    rounds: int = 3,
) -> list[dict[str, str]]:
    bars: list[dict[str, str]] = []
    index = 0
    price = 100.0
    for _ in range(rounds):
        index = _leg(bars, index, price, first_peak)
        index = _leg(bars, index, first_peak, first_trough)
        index = _leg(bars, index, first_trough, second_peak)
        index = _leg(bars, index, second_peak, second_trough)
        price = second_trough
    return bars
