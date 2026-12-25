"""Pure matching rules for PAPER execution (fee=0).

Spot compatibility (``apply_buy`` / ``apply_sell``) and the margin model
(``apply_open`` / ``apply_close``) live side by side: the engine picks a path
based on whether the V58/V59 schema is present. At leverage 1 the margin path
reduces to the spot cash flows (margin == notional), which keeps legacy orders
bit-for-bit compatible.

按设计文档的规划假设（用户尚未确认）：逐仓；同一资金桶、同一标的允许 LONG 与
SHORT 各一行；仅加密货币账户可开空和使用 1..10 倍杠杆；PAPER 费用为 0。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext, ROUND_DOWN, ROUND_HALF_UP

_LOT = Decimal("100")
_EIGHTEEN = Decimal("1e-18")
_MAINTENANCE_MARGIN_RATE = Decimal("0.005")
_LEVERAGE_MIN = 1
_LEVERAGE_MAX = 10
_DIRECTIONS = ("LONG", "SHORT")
_EFFECTS = ("OPEN", "CLOSE")
_SIDES = ("BUY", "SELL")

# (direction, position_effect) -> required order side
_SIDE_BY_INTENT = {
    ("LONG", "OPEN"): "BUY",
    ("LONG", "CLOSE"): "SELL",
    ("SHORT", "OPEN"): "SELL",
    ("SHORT", "CLOSE"): "BUY",
}


@dataclass(frozen=True)
class PositionState:
    quantity: Decimal
    avg_price: Decimal
    direction: str = "LONG"
    leverage: int = 1
    margin: Decimal = Decimal("0")


@dataclass(frozen=True)
class MatchState:
    cash: Decimal
    position: PositionState


MatchResult = tuple[MatchState | None, str | None]
IntentResult = tuple[tuple[str, str, str, int] | None, str | None]


def _dec(value: object) -> Decimal:
    return Decimal(str(value))


def _coerce_leverage(value: object) -> tuple[int | None, str | None]:
    """Return (leverage, reason); only integers 1..10 are valid."""
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return 1, None
    if isinstance(value, bool):
        return None, "invalid leverage"
    if isinstance(value, int):
        lev = value
    else:
        try:
            dec = Decimal(str(value).strip())
        except (InvalidOperation, ValueError):
            return None, "invalid leverage"
        if not dec.is_finite() or dec != dec.to_integral_value():
            return None, "invalid leverage"
        lev = int(dec)
    if lev < _LEVERAGE_MIN or lev > _LEVERAGE_MAX:
        return None, "invalid leverage"
    return lev, None


def _is_crypto(asset_class: str | None) -> bool:
    return str(asset_class or "").upper() == "CRYPTO"


def resolve_intent(
    side: str,
    direction: str | None,
    position_effect: str | None,
    leverage: object,
    asset_class: str | None = None,
) -> IntentResult:
    """Resolve an order's (side, direction, effect, leverage) or a reject reason.

    Compatibility: a missing position_effect means BUY=OPEN, SELL=CLOSE and
    direction defaults to LONG, so old callers never open a short implicitly.
    A missing leverage defaults to 1. ``asset_class`` is keyword-only so the
    documented four-argument call shape still works; when given, non-CRYPTO
    (A 股) may not open shorts or use leverage > 1 (按设计文档的规划假设).
    """
    side_u = str(side or "").strip().upper()
    if side_u not in _SIDES:
        return None, "side does not match direction"

    direction_u = str(direction or "LONG").strip().upper()
    if direction_u not in _DIRECTIONS:
        return None, "side does not match direction"

    lev, reason = _coerce_leverage(leverage)
    if reason or lev is None:
        return None, reason or "invalid leverage"

    effect_raw = "" if position_effect is None else str(position_effect).strip().upper()
    if effect_raw:
        if effect_raw not in _EFFECTS:
            return None, "side does not match direction"
        effect = effect_raw
    else:
        effect = "OPEN" if side_u == "BUY" else "CLOSE"

    if side_u != _SIDE_BY_INTENT[(direction_u, effect)]:
        return None, "side does not match direction"

    if asset_class is not None and not _is_crypto(asset_class):
        if direction_u == "SHORT" or lev != 1:
            return None, "short not supported"

    return (side_u, direction_u, effect, lev), None


def position_margin(position: PositionState) -> Decimal:
    """Effective margin of a position, including legacy spot rows.

    Legacy rows written before V59 have leverage=1 and margin=0; per the
    migration backfill口径 their effective margin is quantity * avg_price.
    """
    qty = _dec(position.quantity)
    if qty <= 0:
        return Decimal("0")
    margin = _dec(position.margin)
    if position.leverage == 1 and margin == 0:
        return qty * _dec(position.avg_price)
    return margin


def liquidation_price(avg_price: Decimal, direction: str, leverage: int) -> Decimal:
    """Liquidation price: long avg*(1-1/L+mmr), short avg*(1+1/L-mmr)."""
    avg = _dec(avg_price)
    direction_u = str(direction).upper()
    if direction_u not in _DIRECTIONS:
        raise ValueError(f"unsupported direction: {direction}")
    lev, reason = _coerce_leverage(leverage)
    if reason or lev is None:
        raise ValueError(f"invalid leverage: {leverage}")
    inverse = Decimal(1) / Decimal(lev)
    if direction_u == "LONG":
        factor = Decimal(1) - inverse + _MAINTENANCE_MARGIN_RATE
    else:
        factor = Decimal(1) + inverse - _MAINTENANCE_MARGIN_RATE
    return (avg * factor).quantize(_EIGHTEEN, rounding=ROUND_HALF_UP)


def _divide_down(numerator: Decimal, denominator: Decimal) -> Decimal:
    """numerator / denominator truncated to 18 fraction digits when inexact.

    Exact results keep their natural exponent so leverage-1 long flows stay
    byte-for-byte identical to the legacy spot functions.
    """
    with localcontext() as ctx:
        ctx.prec = 50
        value = numerator / denominator
    if value.as_tuple().exponent < -18:
        return value.quantize(_EIGHTEEN, rounding=ROUND_DOWN)
    return value


def _required_margin(notional: Decimal, leverage: int) -> Decimal:
    if leverage == 1:
        # 杠杆为 1 时不做除法，直接取名义，保证与旧现货记账完全相同。
        return notional
    return _divide_down(notional, Decimal(leverage))


def apply_open(
    cash: Decimal,
    position: PositionState,
    direction: str,
    leverage: int,
    qty: Decimal,
    price: Decimal,
    *,
    asset_class: str,
) -> MatchResult:
    """Open or add to a margin position; cash is reduced by the required margin."""
    qty = _dec(qty)
    price = _dec(price)
    cash = _dec(cash)
    direction_u = str(direction or "LONG").upper()

    reason = validate_quantity(asset_class, qty)
    if reason:
        return None, reason
    if price <= 0:
        return None, "price must be positive"
    if direction_u not in _DIRECTIONS:
        return None, "side does not match direction"

    lev, reason = _coerce_leverage(leverage)
    if reason or lev is None:
        return None, reason or "invalid leverage"
    if not _is_crypto(asset_class) and (direction_u == "SHORT" or lev != 1):
        return None, "short not supported"

    position_qty = _dec(position.quantity)
    if position_qty > 0:
        if position.direction != direction_u:
            # Defensive: the engine always looks the row up by direction.
            return None, "side does not match direction"
        if position.leverage != lev:
            return None, "position leverage mismatch"

    required = _required_margin(qty * price, lev)
    if cash < required:
        return None, "insufficient margin"

    new_cash = cash - required
    if position_qty > 0:
        new_qty = position_qty + qty
        new_avg = (position_qty * _dec(position.avg_price) + qty * price) / new_qty
        new_margin = position_margin(position) + required
    else:
        new_qty = qty
        new_avg = price
        new_margin = required

    return (
        MatchState(
            new_cash,
            PositionState(
                new_qty,
                new_avg,
                direction=direction_u,
                leverage=lev,
                margin=new_margin,
            ),
        ),
        None,
    )


def apply_close(
    cash: Decimal,
    position: PositionState,
    direction: str,
    qty: Decimal,
    price: Decimal,
    *,
    asset_class: str,
) -> MatchResult:
    """Close part or all of a margin position, settling PnL and releasing margin."""
    qty = _dec(qty)
    price = _dec(price)
    cash = _dec(cash)
    direction_u = str(direction or "LONG").upper()

    reason = validate_quantity(asset_class, qty)
    if reason:
        return None, reason
    if price <= 0:
        return None, "price must be positive"
    if direction_u not in _DIRECTIONS:
        return None, "side does not match direction"

    position_qty = _dec(position.quantity)
    if position_qty <= 0 or position_qty < qty:
        return None, "insufficient position"
    if position.direction != direction_u:
        return None, "side does not match direction"

    effective = position_margin(position)
    if qty == position_qty:
        released = effective
    else:
        released = _divide_down(effective * qty, position_qty)

    avg = _dec(position.avg_price)
    if direction_u == "LONG":
        pnl = (price - avg) * qty
    else:
        pnl = (avg - price) * qty

    new_cash = cash + released + pnl
    new_qty = position_qty - qty
    if new_qty > 0:
        new_avg = avg
        new_margin = effective - released
    else:
        # Keep the subtraction result (e.g. Decimal("0.0")) exactly as the
        # legacy apply_sell does, so leverage-1 closes are bit-for-bit equal.
        new_avg = Decimal("0")
        new_margin = Decimal("0")

    return (
        MatchState(
            new_cash,
            PositionState(
                new_qty,
                new_avg,
                direction=direction_u,
                leverage=position.leverage,
                margin=new_margin,
            ),
        ),
        None,
    )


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
