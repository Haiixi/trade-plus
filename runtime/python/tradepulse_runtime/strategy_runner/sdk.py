"""Parse and normalize on_bar return values."""

from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation
from typing import Any

logger = logging.getLogger(__name__)

_VALID_SIDES = frozenset({"BUY", "SELL", "FLAT"})


def normalize_signal(raw: Any) -> dict[str, Any] | None:
    """
    Convert an on_bar return value into a persistable signal dict, or None for FLAT.

    Legal result: {"side": "BUY"|"SELL", "strength": "<decimal str>", "payload": {...}}.
    Invalid / FLAT / None → None.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        logger.debug("on_bar return is not a dict: %r", type(raw))
        return None

    side = raw.get("side")
    if not isinstance(side, str) or side not in _VALID_SIDES:
        logger.debug("on_bar return has invalid side: %r", side)
        return None
    if side == "FLAT":
        return None

    strength = _clamp_strength(raw.get("strength"))
    payload = {k: v for k, v in raw.items() if k not in ("side", "strength")}
    return {"side": side, "strength": strength, "payload": payload}


def _clamp_strength(value: Any) -> str:
    if value is None or value == "":
        return "0"
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return "0"
    if d < 0:
        d = Decimal("0")
    elif d > 1:
        d = Decimal("1")
    # Normalize trailing zeros for stable string form
    text = format(d, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"
