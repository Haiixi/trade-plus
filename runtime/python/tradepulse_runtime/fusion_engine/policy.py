"""PRIORITY fusion: lowest sort_order with an actionable (non-FLAT) side wins."""

from __future__ import annotations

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
