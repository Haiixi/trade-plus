"""StrategyBook fusion policies: PRIORITY and WEIGHT."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Sequence

ACTIONABLE_SIDES = frozenset({"BUY", "SELL"})


def is_actionable(side: Any) -> bool:
    return str(side or "").upper() in ACTIONABLE_SIDES


def pick_priority_winner(member_signals: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the actionable signal with the lowest sort_order (then strategy_id)."""
    actionable = [row for row in member_signals if is_actionable(row.get("side"))]
    if not actionable:
        return None
    return min(actionable, key=lambda row: (int(row["sort_order"]), int(row["strategy_id"])))


def _side_score(side: Any) -> Decimal:
    normalized = str(side or "").upper()
    if normalized == "BUY":
        return Decimal("1")
    if normalized == "SELL":
        return Decimal("-1")
    return Decimal("0")


def _as_decimal(value: Any) -> Decimal:
    if value is None or value == "":
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def weighted_score(member_signals: Sequence[dict[str, Any]]) -> Decimal:
    """BUY=+1, SELL=-1, else 0; each multiplied by member weight and summed."""
    total = Decimal("0")
    for row in member_signals:
        total += _side_score(row.get("side")) * _as_decimal(row.get("weight"))
    return total


def pick_weight_side(score: Any, threshold: float = 0.0) -> str | None:
    """BUY if score > threshold, SELL if score < -threshold, else no write."""
    if score > threshold:
        return "BUY"
    if score < -threshold:
        return "SELL"
    return None
