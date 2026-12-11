"""B47：8 组区域止损 + 以损定仓手算用例。

覆盖 2x ETH 三档风险、短线/波段、窄/常规/过宽区域、做多/做空。
公式与设计 §7.2 一致：

    riskAmount = equity × riskPct
    stopDistance = |entry - stop|
    qty = floor(qtyRaw / qtyStep) × qtyStep
"""

from __future__ import annotations

from decimal import Decimal, ROUND_FLOOR

from tradepulse_runtime.analysis import core_namespace

NS = core_namespace()
resolve_stop = NS["core_resolve_stop_zone"]


def _zone(direction: str, top: str, bottom: str) -> dict:
    return {
        "zone_type": "ORDER_BLOCK",
        "type": "ORDER_BLOCK",
        "direction": direction,
        "top": Decimal(top),
        "bottom": Decimal(bottom),
        "status": "ACTIVE",
        "anchor_index": 1,
    }


def _qty(equity: str, risk_pct: str, entry: str, stop: str, step: str = "0.01") -> Decimal:
    equity_d = Decimal(equity)
    risk = equity_d * Decimal(risk_pct)
    distance = abs(Decimal(entry) - Decimal(stop))
    raw = risk / distance
    step_d = Decimal(step)
    return (raw / step_d).to_integral_value(rounding=ROUND_FLOOR) * step_d


CASES = [
    # id, direction, riskPct, entry, zoneTop, zoneBottom, atr, expectedStop, expectedQty, period
    ("eth-low-scalp", 1, "0.005", "2000", "2000", "1900", None, "1890", "0.5", "SCALP"),
    ("eth-medium-intraday", 1, "0.010", "2000", "2000", "1900", None, "1890", "1.0", "INTRADAY"),
    ("eth-high-swing", 1, "0.015", "2000", "2000", "1900", None, "1890", "1.5", "SWING"),
    ("eth-short-swing", -1, "0.015", "2000", "2100", "2000", None, "2110", "1.5", "SWING"),
    ("narrow-zone", 1, "0.005", "2000", "2000", "1995", "4", "1994", "9.16", "SCALP"),
    ("normal-zone", 1, "0.005", "2000", "2000", "1950", None, "1945", "1.0", "SCALP"),
    ("wide-zone", 1, "0.005", "2000", "2000", "1800", None, "1780", "0.25", "SCALP"),
    ("eth-short-scalp", -1, "0.005", "2000", "2005", "2000", "4", "2006", "9.16", "SCALP"),
]


def test_eight_hand_calculated_cases() -> None:
    equity = "11000"
    for case_id, direction, risk_pct, entry, top, bottom, atr, expected_stop, expected_qty, period in CASES:
        zone = _zone("BULL" if direction > 0 else "BEAR", top, bottom)
        resolved = resolve_stop(
            [zone],
            Decimal(entry),
            None,
            direction,
            atr=None if atr is None else Decimal(atr),
            tick_size=None,
        )
        assert resolved is not None, case_id
        assert resolved["stop"] == Decimal(expected_stop), case_id
        qty = _qty(equity, risk_pct, entry, expected_stop)
        assert qty == Decimal(expected_qty), (case_id, qty, period)
        assert qty > 0
        notional = qty * Decimal(entry)
        assert notional <= Decimal(equity) * 2, case_id


def test_zone_stop_never_on_wrong_side() -> None:
    long_zone = _zone("BULL", "2000", "1900")
    # 入场在区域上方：做多止损在下方，合格
    assert resolve_stop([long_zone], Decimal("2100"), None, 1) is not None
    # 入场在区域下方：区域在入场上方，不能作为多头止损
    assert resolve_stop([long_zone], Decimal("1800"), None, 1) is None
    short_zone = _zone("BEAR", "2100", "2000")
    # 入场在区域下方：做空止损在上方，合格
    assert resolve_stop([short_zone], Decimal("1900"), None, -1) is not None
    # 入场在区域上方：区域在入场下方，不能作为空头止损
    assert resolve_stop([short_zone], Decimal("2200"), None, -1) is None
