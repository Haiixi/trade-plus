"""Pure matching rules for PAPER execution (fee=0)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

_LOT = Decimal("100")


@dataclass(frozen=True)
class PositionState:
    quantity: Decimal
    avg_price: Decimal


@dataclass(frozen=True)
class MatchState:
    cash: Decimal
    position: PositionState


MatchResult = tuple[MatchState | None, str | None]


def limit_should_fill(side: str, close: Decimal, limit_price: Decimal) -> bool:
    """PAPER LIMIT trigger: BUY if close<=limit, SELL if close>=limit."""
    close = Decimal(close)
    limit_price = Decimal(limit_price)
    side_u = str(side).upper()
    if side_u == "BUY":
        return close <= limit_price
    if side_u == "SELL":
        return close >= limit_price
    return False


def validate_quantity(asset_class: str, quantity: Decimal) -> str | None:
    quantity = Decimal(quantity)
    if quantity <= 0:
        return "quantity must be positive"
    if asset_class == "CN_STOCK":
        if quantity % _LOT != 0:
            return "CN_STOCK quantity must be a positive multiple of 100"
    return None


def apply_buy(
    cash: Decimal,
    position_qty: Decimal,
    position_avg: Decimal,
    qty: Decimal,
    price: Decimal,
    *,
    asset_class: str,
) -> MatchResult:
    qty = Decimal(qty)
    price = Decimal(price)
    cash = Decimal(cash)
    position_qty = Decimal(position_qty)
    position_avg = Decimal(position_avg)

    reason = validate_quantity(asset_class, qty)
    if reason:
        return None, reason
    if price <= 0:
        return None, "price must be positive"

    cost = qty * price
    if cash < cost:
        return None, "insufficient cash"

    new_cash = cash - cost
    if position_qty > 0:
        new_qty = position_qty + qty
        new_avg = (position_qty * position_avg + qty * price) / new_qty
    else:
        new_qty = qty
        new_avg = price

    return MatchState(new_cash, PositionState(new_qty, new_avg)), None


def apply_sell(
    cash: Decimal,
    position_qty: Decimal,
    position_avg: Decimal,
    qty: Decimal,
    price: Decimal,
    *,
    asset_class: str,
) -> MatchResult:
    qty = Decimal(qty)
    price = Decimal(price)
    cash = Decimal(cash)
    position_qty = Decimal(position_qty)
    position_avg = Decimal(position_avg)

    reason = validate_quantity(asset_class, qty)
    if reason:
        return None, reason
    if price <= 0:
        return None, "price must be positive"
    if position_qty < qty:
        return None, "insufficient position"

    new_cash = cash + qty * price
    new_qty = position_qty - qty
    if new_qty > 0:
        new_avg = position_avg
    else:
        new_avg = Decimal("0")

    return MatchState(new_cash, PositionState(new_qty, new_avg)), None
