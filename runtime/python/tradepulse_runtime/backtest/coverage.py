"""Candle coverage / gap detection for backtest windows."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


def interval_step(interval: str) -> timedelta | None:
    """Return fixed step for gap detection; None if calendar-aware (treat as adjacent-only)."""
    mapping = {
        "1h": timedelta(hours=1),
        "1d": timedelta(days=1),
        "1w": timedelta(days=7),
        # 1M / 1y: variable; only flag gaps larger than a conservative lower bound
        "1M": timedelta(days=28),
        "1y": timedelta(days=365),
    }
    return mapping.get(interval)


def find_gaps(
    open_times: list[datetime],
    interval: str,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[str]:
    """
    Return gap descriptors ``from/to`` ISO strings when adjacent bars skip > 1.5× step.

    Empty series with a requested window → one gap covering the window.
    """
    step = interval_step(interval)
    if step is None:
        return []

    def _aware(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    times = sorted(_aware(t) for t in open_times)
    gaps: list[str] = []

    if not times:
        if start is not None and end is not None:
            gaps.append(f"{_iso(start)}/{_iso(end)}")
        return gaps

    threshold = step * 1.5
    for a, b in zip(times, times[1:], strict=False):
        if b - a > threshold:
            gaps.append(f"{_iso(a + step)}/{_iso(b)}")
    return gaps


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def summarize_gaps(gaps: list[str], *, max_items: int = 20) -> str:
    if not gaps:
        return "no gaps"
    shown = gaps[:max_items]
    suffix = "" if len(gaps) <= max_items else f" …(+{len(gaps) - max_items})"
    return "missing intervals: " + ", ".join(shown) + suffix
