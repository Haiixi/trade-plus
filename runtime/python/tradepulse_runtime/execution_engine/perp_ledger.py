"""Deepcoin 永续成交账务规则（纯 Decimal 计算，无数据库依赖）。

口径见第 20 轮规格 §5.4：
- ``base = contracts × ctVal``；``L`` = 意图杠杆；``f`` = 该笔手续费。
- 开仓：名义 ``base × px``，保证金 ``notional / L``，现金减 ``marginAdd + f``，
  持仓数量累加、均价加权、保证金累加；已实现盈亏为 0。
- 平仓：``closedQty = min(base, 持仓 qty)``，释放保证金按比例，
  多头 ``pnl = (px - avg) × closedQty``，空头 ``pnl = (avg - px) × closedQty``，
  现金加 ``marginRelease + pnl - f``；数量归零删除持仓行。
- 不支持的手续费币种、超量成交、单号/方向不一致一律拒绝（调用方回滚并置
  ``BOOKING_HELD``），不静默算错。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_DOWN, localcontext
from typing import Any, Mapping

from tradepulse_runtime.execution_engine.deepcoin import ORDER_COMBO_MAP

_EIGHTEEN = Decimal("1e-18")


class BookingError(ValueError):
    """成交无法正确入账（带稳定原因码，调用方据此置 BOOKING_HELD）。"""

    def __init__(self, code: str, detail: str | None = None):
        self.code = code
        self.detail = detail or code
        super().__init__(detail or code)


@dataclass(frozen=True)
class FillData:
    trade_id: str
    ord_id: str
    cl_ord_id: str
    contracts: Decimal
    base_qty: Decimal
    price: Decimal
    fee: Decimal
    fee_ccy: str
    side: str
    pos_side: str


@dataclass(frozen=True)
class PerpPosition:
    quantity: Decimal
    avg_price: Decimal
    direction: str
    leverage: int
    margin: Decimal


@dataclass(frozen=True)
class PerpBookResult:
    position: PerpPosition | None
    cash: Decimal
    order_margin_add: Decimal
    realized_pnl: Decimal
    fill: FillData


@dataclass(frozen=True)
class IntentTotals:
    filled_contracts: Decimal
    avg_fill_px: Decimal | None
    fee_total: Decimal
    realized_pnl: Decimal


def _dec(value: Any, code: str) -> Decimal:
    if value is None or isinstance(value, bool):
        raise BookingError(code)
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError) as ex:
        raise BookingError(code, f"invalid decimal for {code}") from ex
    if not dec.is_finite():
        raise BookingError(code, f"non-finite decimal for {code}")
    return dec


def _divide_down(numerator: Decimal, denominator: Decimal) -> Decimal:
    """高精度除法，超过 18 位小数时向下截断（与 numeric(36,18) 列一致）。"""
    if denominator == 0:
        raise BookingError("DIVISION_BY_ZERO")
    with localcontext() as ctx:
        ctx.prec = 60
        value = numerator / denominator
    if value.as_tuple().exponent < -18:
        return value.quantize(_EIGHTEEN, rounding=ROUND_DOWN)
    return value


def parse_fill(
    intent: Mapping[str, Any], row: Mapping[str, Any]
) -> tuple[FillData, str, str, int]:
    """校验交易所成交回执与意图一致，返回 (FillData, direction, effect, leverage)。"""
    if not isinstance(row, Mapping):
        raise BookingError("FILL_INVALID", "fill is not an object")
    fee_ccy = str(row.get("feeCcy") or "")
    if fee_ccy != "USDT":
        raise BookingError("FEE_CCY_UNSUPPORTED", f"feeCcy={fee_ccy!r}")

    trade_id = str(row.get("tradeId") or "").strip()
    if not trade_id:
        raise BookingError("FILL_INVALID", "missing tradeId")

    expected_cl = str(intent.get("client_order_id") or "")
    cl_ord_id = str(row.get("clOrdId") or "")
    if not expected_cl or cl_ord_id != expected_cl:
        raise BookingError(
            "CL_ORD_ID_MISMATCH",
            f"clOrdId={cl_ord_id!r} does not match intent",
        )

    expected_ord = str(intent.get("venue_order_id") or "")
    ord_id = str(row.get("ordId") or "")
    if not expected_ord or ord_id != expected_ord:
        raise BookingError(
            "ORD_ID_MISMATCH",
            f"ordId={ord_id!r} does not match intent",
        )

    direction = str(intent.get("direction") or "").strip().upper()
    effect = str(intent.get("position_effect") or "").strip().upper()
    combo = ORDER_COMBO_MAP.get((direction, effect))
    if combo is None:
        raise BookingError("INTENT_INVALID", f"unsupported intent combo {direction}/{effect}")
    expected_side, expected_pos_side = combo
    side = str(row.get("side") or "").strip().lower()
    pos_side = str(row.get("posSide") or "").strip().lower()
    if side != expected_side or pos_side != expected_pos_side:
        raise BookingError(
            "DIRECTION_MISMATCH",
            f"fill side/posSide={side}/{pos_side} does not match {expected_side}/{expected_pos_side}",
        )

    contracts_total = _dec(intent.get("contracts"), "INTENT_INVALID")
    contract_value = _dec(intent.get("contract_value"), "INTENT_INVALID")
    filled_contracts = _dec(intent.get("filled_contracts") or 0, "INTENT_INVALID")
    if contracts_total <= 0 or contract_value <= 0:
        raise BookingError("INTENT_INVALID", "intent contracts/contract_value must be positive")
    try:
        leverage = int(intent.get("leverage"))
    except (TypeError, ValueError) as ex:
        raise BookingError("INTENT_INVALID", "invalid intent leverage") from ex
    if leverage < 1 or leverage > 10:
        raise BookingError("INTENT_INVALID", f"invalid intent leverage {leverage}")

    fill_sz = _dec(row.get("fillSz"), "FILL_SIZE_INVALID")
    if fill_sz <= 0 or fill_sz != fill_sz.to_integral_value():
        raise BookingError("FILL_SIZE_INVALID", f"fillSz={fill_sz} must be a positive integer")
    remaining = contracts_total - filled_contracts
    if remaining < 0:
        raise BookingError("OVERFILL", "intent already filled beyond contracts")
    if fill_sz > remaining:
        raise BookingError(
            "OVERFILL",
            f"fillSz={fill_sz} exceeds remaining contracts {remaining}",
        )

    price = _dec(row.get("fillPx"), "FILL_INVALID")
    if price <= 0:
        raise BookingError("FILL_INVALID", f"fillPx={price} must be positive")
    fee = _dec(row.get("fee"), "FILL_INVALID")
    if fee < 0:
        raise BookingError("FILL_INVALID", f"fee={fee} must be non-negative")
    with localcontext() as ctx:
        ctx.prec = 60
        base_qty = fill_sz * contract_value
    return (
        FillData(
            trade_id=trade_id,
            ord_id=ord_id,
            cl_ord_id=cl_ord_id,
            contracts=fill_sz,
            base_qty=base_qty,
            price=price,
            fee=fee,
            fee_ccy=fee_ccy,
            side=side,
            pos_side=pos_side,
        ),
        direction,
        effect,
        leverage,
    )


def compute_perp_fill(
    *,
    intent: Mapping[str, Any],
    fill: Mapping[str, Any],
    cash: Decimal | Any,
    position: PerpPosition | None,
) -> PerpBookResult:
    """计算一笔永续成交后的现金、持仓、订单保证金增量与已实现盈亏。"""
    data, direction, effect, leverage = parse_fill(intent, fill)
    cash_dec = _dec(cash, "ACCOUNT_INVALID")
    base = data.base_qty
    px = data.price
    fee = data.fee

    if position is not None:
        pos_qty = _dec(position.quantity, "POSITION_INVALID")
        pos_avg = _dec(position.avg_price, "POSITION_INVALID")
        pos_margin = _dec(position.margin, "POSITION_INVALID")
        pos_direction = str(position.direction or direction).upper()
        pos_leverage = int(position.leverage or leverage)
    else:
        pos_qty = Decimal("0")
        pos_avg = Decimal("0")
        pos_margin = Decimal("0")
        pos_direction = direction
        pos_leverage = leverage

    if effect == "OPEN":
        if pos_qty > 0 and pos_direction != direction:
            raise BookingError(
                "POSITION_DIRECTION_MISMATCH",
                f"position direction {pos_direction} != {direction}",
            )
        with localcontext() as ctx:
            ctx.prec = 60
            notional = base * px
        margin_add = _divide_down(notional, Decimal(leverage)) if leverage != 1 else notional
        if pos_qty > 0:
            new_qty = pos_qty + base
            new_avg = _divide_down(pos_qty * pos_avg + base * px, new_qty)
            new_margin = pos_margin + margin_add
        else:
            new_qty = base
            new_avg = px
            new_margin = margin_add
        new_cash = cash_dec - (margin_add + fee)
        new_position: PerpPosition | None = PerpPosition(
            quantity=new_qty,
            avg_price=new_avg,
            direction=direction,
            leverage=leverage,
            margin=new_margin,
        )
        return PerpBookResult(
            position=new_position,
            cash=new_cash,
            order_margin_add=margin_add,
            realized_pnl=Decimal("0"),
            fill=data,
        )

    # CLOSE：本地持仓缺失、方向不符或成交基础数量超过本地持仓都不得静默算错。
    if position is None or pos_qty <= 0:
        raise BookingError(
            "POSITION_MISSING", "close fill but no local position for this intent"
        )
    if base > pos_qty + Decimal("1e-12"):
        raise BookingError(
            "OVERCLOSE",
            f"fill base qty {base} exceeds local position {pos_qty}",
        )
    if pos_direction != direction:
        raise BookingError(
            "POSITION_DIRECTION_MISMATCH",
            f"position direction {pos_direction} != {direction}",
        )
    closed_qty = min(base, pos_qty)
    margin_release = _divide_down(pos_margin * closed_qty, pos_qty)
    if direction == "LONG":
        pnl = (px - pos_avg) * closed_qty
    else:
        pnl = (pos_avg - px) * closed_qty
    new_cash = cash_dec + margin_release + pnl - fee
    new_qty = pos_qty - closed_qty
    if new_qty <= 0:
        new_position = None
    else:
        new_margin = pos_margin - margin_release
        if new_margin < 0:
            new_margin = Decimal("0")
        new_position = PerpPosition(
            quantity=new_qty,
            avg_price=pos_avg,
            direction=pos_direction,
            leverage=pos_leverage,
            margin=new_margin,
        )
    return PerpBookResult(
        position=new_position,
        cash=new_cash,
        order_margin_add=Decimal("0"),
        realized_pnl=pnl,
        fill=data,
    )


def merge_intent_totals(
    *,
    filled_contracts: Any,
    avg_fill_px: Any,
    fee_total: Any,
    realized_pnl: Any,
    add_contracts: Any,
    fill_px: Any,
    add_fee: Any,
    add_realized_pnl: Any,
) -> IntentTotals:
    """累加意图上的成交量/均价/手续费/已实现盈亏。"""
    old_filled = _dec(filled_contracts or 0, "INTENT_INVALID")
    old_avg = (
        None
        if avg_fill_px is None
        else _dec(avg_fill_px, "INTENT_INVALID")
    )
    old_fee = _dec(fee_total or 0, "INTENT_INVALID")
    old_pnl = _dec(realized_pnl or 0, "INTENT_INVALID")
    fill_contracts = _dec(add_contracts, "FILL_SIZE_INVALID")
    px = _dec(fill_px, "FILL_INVALID")
    add_fee_dec = _dec(add_fee, "FILL_INVALID")
    add_pnl_dec = _dec(add_realized_pnl, "INTENT_INVALID")
    new_filled = old_filled + fill_contracts
    if new_filled > 0:
        if old_filled > 0 and old_avg is not None:
            new_avg = _divide_down(old_filled * old_avg + fill_contracts * px, new_filled)
        else:
            new_avg = px
    else:
        new_avg = None
    return IntentTotals(
        filled_contracts=new_filled,
        avg_fill_px=new_avg,
        fee_total=old_fee + add_fee_dec,
        realized_pnl=old_pnl + add_pnl_dec,
    )
