"""StrategyBook fusion policies: PRIORITY, WEIGHT, VOTE, CONFLICT_DROP, SAME_DIRECTION_SUM."""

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


def count_votes(member_signals: Sequence[dict[str, Any]]) -> tuple[int, int]:
    """Count BUY vs SELL; Flat and other sides are ignored."""
    buy = 0
    sell = 0
    for row in member_signals:
        side = str(row.get("side") or "").upper()
        if side == "BUY":
            buy += 1
        elif side == "SELL":
            sell += 1
    return buy, sell


def pick_vote_side(buy_votes: int, sell_votes: int) -> str | None:
    """Majority of BUY vs SELL wins; tie or no votes → no write."""
    if buy_votes > sell_votes:
        return "BUY"
    if sell_votes > buy_votes:
        return "SELL"
    return None


def pick_unanimous_side(member_signals: Sequence[dict[str, Any]]) -> str | None:
    """Write the only actionable direction; both BUY and SELL present → no write."""
    buy, sell = count_votes(member_signals)
    if buy > 0 and sell > 0:
        return None
    if buy > 0:
        return "BUY"
    if sell > 0:
        return "SELL"
    return None
