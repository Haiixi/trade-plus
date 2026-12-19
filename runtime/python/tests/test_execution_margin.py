"""Margin/short matching pure functions and the engine's two-path dispatch.

Covers the V58/V59 margin model without a database: intent resolution,
leverage-1 equivalence with the legacy spot functions, isolated margin
open/close bookkeeping, legacy-row compatibility, the liquidation-price
formula, and the schema-readiness cache used to pick the engine path.

按设计文档的规划假设（用户尚未确认）：逐仓；同一资金桶、同一标的允许 LONG 与
SHORT 各一行；仅加密货币账户可开空和使用 1..10 倍杠杆；PAPER 费用为 0。
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from tradepulse_runtime.execution_engine import db, engine
from tradepulse_runtime.execution_engine import matching
from tradepulse_runtime.execution_engine.matching import (
    PositionState,
    apply_buy,
    apply_close,
    apply_open,
    apply_sell,
    liquidation_price,
    position_margin,
    resolve_intent,
)

D = Decimal


@pytest.fixture(autouse=True)
def _clear_engine_schema_cache():
    engine._reset_margin_schema_cache()
    db._reset_position_trade_task_schema_cache()
    yield
    engine._reset_margin_schema_cache()
    db._reset_position_trade_task_schema_cache()


# ---------------------------------------------------------------------------
# 1. resolve_intent: direction × effect mapping, defaults, scope, leverage
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "direction", "effect", "expected"),
    [
        ("BUY", "LONG", "OPEN", ("BUY", "LONG", "OPEN", 1)),
        ("SELL", "LONG", "CLOSE", ("SELL", "LONG", "CLOSE", 1)),
        ("SELL", "SHORT", "OPEN", ("SELL", "SHORT", "OPEN", 1)),
        ("BUY", "SHORT", "CLOSE", ("BUY", "SHORT", "CLOSE", 1)),
    ],
)
def test_resolve_intent_four_combinations(side, direction, effect, expected):
    assert resolve_intent(side, direction, effect, 1) == (expected, None)


def test_resolve_intent_defaults_never_open_short_implicitly():
    assert resolve_intent("BUY", None, None, None) == (
        ("BUY", "LONG", "OPEN", 1),
        None,
    )
    assert resolve_intent("SELL", None, None, None) == (
        ("SELL", "LONG", "CLOSE", 1),
        None,
    )
    # Explicit direction without an effect keeps the legacy inference.
    assert resolve_intent("BUY", "LONG", None, 2) == (
        ("BUY", "LONG", "OPEN", 2),
        None,
    )


@pytest.mark.parametrize(
    ("side", "direction", "effect"),
    [
        ("BUY", "LONG", "CLOSE"),
        ("SELL", "LONG", "OPEN"),
        ("BUY", "SHORT", "OPEN"),
        ("SELL", "SHORT", "CLOSE"),
    ],
)
def test_resolve_intent_rejects_side_mismatch(side, direction, effect):
    intent, reason = resolve_intent(side, direction, effect, 1)
    assert intent is None
    assert reason == "side does not match direction"


def test_resolve_intent_rejects_bad_direction_or_effect():
    assert resolve_intent("BUY", "SIDEWAYS", "OPEN", 1)[1] == (
        "side does not match direction"
    )
    assert resolve_intent("BUY", "LONG", "FLIP", 1)[1] == (
        "side does not match direction"
    )


def test_resolve_intent_cn_stock_cannot_short_or_leverage():
    assert resolve_intent("SELL", "SHORT", "OPEN", 1, "CN_STOCK") == (
        None,
        "short not supported",
    )
    assert resolve_intent("BUY", "LONG", "OPEN", 2, "CN_STOCK") == (
        None,
        "short not supported",
    )
    # 1x long remains fine on A 股.
    assert resolve_intent("BUY", "LONG", "OPEN", 1, "CN_STOCK") == (
        ("BUY", "LONG", "OPEN", 1),
        None,
    )


def test_resolve_intent_crypto_allows_short_and_leverage():
    assert resolve_intent("SELL", "SHORT", "OPEN", 10, "CRYPTO") == (
        ("SELL", "SHORT", "OPEN", 10),
        None,
    )


@pytest.mark.parametrize("leverage", [0, 11, -1, Decimal("2.5"), "1.5", "abc", True])
def test_resolve_intent_rejects_invalid_leverage(leverage):
    intent, reason = resolve_intent("BUY", "LONG", "OPEN", leverage)
    assert intent is None
    assert reason == "invalid leverage"


@pytest.mark.parametrize("leverage", [1, 2, 10, "3", Decimal("4")])
def test_resolve_intent_accepts_integer_leverage(leverage):
    intent, reason = resolve_intent("BUY", "LONG", "OPEN", leverage)
    assert reason is None
    assert intent is not None
    assert intent[3] in (1, 2, 3, 4, 10)


# ---------------------------------------------------------------------------
# 2. apply_open: isolated margin, cash, add-to-position, leverage mismatch
# ---------------------------------------------------------------------------


def _flat(direction: str = "LONG", leverage: int = 1) -> PositionState:
    return PositionState(D("0"), D("0"), direction=direction, leverage=leverage)


def test_apply_open_long_leverage_1_charges_full_notional():
    state, reason = apply_open(
        D("1000"), _flat(), "LONG", 1, D("2"), D("100"), asset_class="CRYPTO"
    )
    assert reason is None
    assert state is not None
    assert state.cash == D("800")
    assert state.position.quantity == D("2")
    assert state.position.avg_price == D("100")
    assert state.position.margin == D("200")
    assert state.position.leverage == 1
    assert state.position.direction == "LONG"


@pytest.mark.parametrize(("leverage", "margin"), [(2, D("100")), (10, D("20"))])
def test_apply_open_long_leverage_charges_notional_over_leverage(leverage, margin):
    state, reason = apply_open(
        D("1000"), _flat(), "LONG", leverage, D("2"), D("100"), asset_class="CRYPTO"
    )
    assert reason is None
    assert state is not None
    assert state.position.margin == margin
    assert state.cash == D("1000") - margin


def test_apply_open_short_leverage_2():
    state, reason = apply_open(
        D("1000"), _flat("SHORT", 2), "SHORT", 2, D("2"), D("100"), asset_class="CRYPTO"
    )
    assert reason is None
    assert state is not None
    assert state.cash == D("900")
    assert state.position.quantity == D("2")
    assert state.position.avg_price == D("100")
    assert state.position.margin == D("100")
    assert state.position.direction == "SHORT"


def test_apply_open_insufficient_margin():
    state, reason = apply_open(
        D("99.99"), _flat(), "LONG", 2, D("2"), D("100"), asset_class="CRYPTO"
    )
    assert state is None
    assert reason == "insufficient margin"


def test_apply_open_insufficient_margin_short():
    state, reason = apply_open(
        D("99.99"), _flat("SHORT", 2), "SHORT", 2, D("2"), D("100"), asset_class="CRYPTO"
    )
    assert state is None
    assert reason == "insufficient margin"


def test_apply_open_adds_same_direction_position():
    existing = PositionState(D("1"), D("100"), direction="LONG", leverage=2, margin=D("50"))
    state, reason = apply_open(
        D("1000"), existing, "LONG", 2, D("1"), D("120"), asset_class="CRYPTO"
    )
    assert reason is None
    assert state is not None
    assert state.cash == D("940")
    assert state.position.quantity == D("2")
    assert state.position.avg_price == D("110")
    assert state.position.margin == D("110")
    assert state.position.leverage == 2


def test_apply_open_add_requires_same_leverage():
    existing = PositionState(D("1"), D("100"), direction="LONG", leverage=2, margin=D("50"))
    state, reason = apply_open(
        D("1000"), existing, "LONG", 3, D("1"), D("120"), asset_class="CRYPTO"
    )
    assert state is None
    assert reason == "position leverage mismatch"


def test_apply_open_legacy_zero_margin_row_keeps_effective_margin():
    # Pre-V59 row: leverage 1, margin 0, effective margin = qty * avg.
    existing = PositionState(D("2"), D("100"), direction="LONG", leverage=1, margin=D("0"))
    state, reason = apply_open(
        D("1000"), existing, "LONG", 1, D("1"), D("100"), asset_class="CRYPTO"
    )
    assert reason is None
    assert state is not None
    assert state.position.margin == D("300")
    assert state.cash == D("900")


def test_apply_open_rejects_opposite_direction_position():
    existing = PositionState(D("1"), D("100"), direction="LONG", leverage=1, margin=D("100"))
    state, reason = apply_open(
        D("1000"), existing, "SHORT", 1, D("1"), D("100"), asset_class="CRYPTO"
    )
    assert state is None
    assert reason == "side does not match direction"


# ---------------------------------------------------------------------------
# 3. apply_close: direction-aware PnL, margin release, partial/full
# ---------------------------------------------------------------------------


def test_apply_close_long_profit_and_loss():
    position = PositionState(D("2"), D("100"), direction="LONG", leverage=2, margin=D("100"))

    profit, reason = apply_close(
        D("900"), position, "LONG", D("2"), D("110"), asset_class="CRYPTO"
    )
    assert reason is None
    assert profit is not None
    # released 100 + pnl 20
    assert profit.cash == D("1020")
    assert profit.position.quantity == D("0")
    assert profit.position.margin == D("0")

    loss, reason = apply_close(
        D("900"), position, "LONG", D("2"), D("90"), asset_class="CRYPTO"
    )
    assert reason is None
    assert loss is not None
    # released 100 + pnl -20
    assert loss.cash == D("980")


def test_apply_close_short_profit_and_loss():
    position = PositionState(D("2"), D("100"), direction="SHORT", leverage=2, margin=D("100"))

    profit, reason = apply_close(
        D("900"), position, "SHORT", D("2"), D("90"), asset_class="CRYPTO"
    )
    assert reason is None
    assert profit is not None
    # released 100 + (100-90)*2
    assert profit.cash == D("1020")

    loss, reason = apply_close(
        D("900"), position, "SHORT", D("2"), D("110"), asset_class="CRYPTO"
    )
    assert reason is None
    assert loss is not None
    # released 100 + (100-110)*2
    assert loss.cash == D("980")


def test_apply_close_partial_keeps_avg_and_releases_pro_rata_margin():
    position = PositionState(D("2"), D("100"), direction="LONG", leverage=2, margin=D("100"))
    state, reason = apply_close(
        D("900"), position, "LONG", D("1"), D("110"), asset_class="CRYPTO"
    )
    assert reason is None
    assert state is not None
    assert state.cash == D("960")  # released 50 + pnl 10
    assert state.position.quantity == D("1")
    assert state.position.avg_price == D("100")
    assert state.position.margin == D("50")
    assert state.position.leverage == 2


def test_apply_close_full_zeroes_quantity_and_margin():
    position = PositionState(D("1.5"), D("50"), direction="LONG", leverage=1, margin=D("75"))
    state, reason = apply_close(
        D("0"), position, "LONG", D("1.5"), D("70"), asset_class="CRYPTO"
    )
    assert reason is None
    assert state is not None
    assert state.position.quantity == D("0")
    assert state.position.avg_price == D("0")
    assert state.position.margin == D("0")
    # Released margin 75 + long pnl (70-50)*1.5 = 30.
    assert state.cash == D("105")


def test_apply_close_insufficient_position():
    position = PositionState(D("1"), D("100"), direction="LONG", leverage=1, margin=D("100"))
    state, reason = apply_close(
        D("1000"), position, "LONG", D("2"), D("100"), asset_class="CRYPTO"
    )
    assert state is None
    assert reason == "insufficient position"


def test_apply_close_direction_mismatch():
    position = PositionState(D("1"), D("100"), direction="LONG", leverage=1, margin=D("100"))
    state, reason = apply_close(
        D("1000"), position, "SHORT", D("1"), D("100"), asset_class="CRYPTO"
    )
    assert state is None
    assert reason == "side does not match direction"


# ---------------------------------------------------------------------------
# 4. Legacy-row effective margin
# ---------------------------------------------------------------------------


def test_position_margin_legacy_row_uses_quantity_times_avg():
    legacy = PositionState(D("2"), D("100"), direction="LONG", leverage=1, margin=D("0"))
    assert position_margin(legacy) == D("200")


def test_position_margin_new_row_uses_stored_margin():
    row = PositionState(D("2"), D("100"), direction="LONG", leverage=2, margin=D("100"))
    assert position_margin(row) == D("100")


def test_position_margin_zero_quantity_is_zero():
    assert position_margin(PositionState(D("0"), D("0"))) == D("0")


# ---------------------------------------------------------------------------
# 5. Leverage-1 long equivalence with the legacy spot functions
# ---------------------------------------------------------------------------

# Values taken from test_execution_matching.py. Successful rows assert the
# cash/quantity/avg are identical to the legacy spot result; rejection rows
# assert both paths reject (the reason wordings differ by design: the spot path
# keeps "insufficient cash", the margin path says "insufficient margin").
_LEGACY_OPEN_CASES = [
    # cash, pos_qty, pos_avg, qty, price, spot_reason
    (D("1000"), D("0"), D("0"), D("0.5"), D("100"), None),
    (D("10000"), D("10"), D("100"), D("5"), D("120"), None),
    (D("1000"), D("0.1"), D("100"), D("0.2"), D("110"), None),
    (D("100"), D("0"), D("0"), D("1"), D("200"), "insufficient cash"),
    (D("0"), D("2"), D("50"), D("0.5"), D("60"), "insufficient cash"),
]

_LEGACY_CLOSE_CASES = [
    # cash, pos_qty, pos_avg, qty, price, spot_reason
    (D("0"), D("2"), D("50"), D("0.5"), D("60"), None),
    (D("30"), D("1.5"), D("50"), D("1.5"), D("70"), None),
    (D("1000"), D("10"), D("100"), D("5"), D("120"), None),
    (D("1000"), D("0.1"), D("100"), D("0.2"), D("110"), "insufficient position"),
]


@pytest.mark.parametrize(
    ("cash", "pos_qty", "pos_avg", "qty", "price", "spot_reason"), _LEGACY_OPEN_CASES
)
def test_leverage_1_long_open_matches_apply_buy(
    cash, pos_qty, pos_avg, qty, price, spot_reason
):
    legacy, legacy_reason = apply_buy(
        cash, pos_qty, pos_avg, qty, price, asset_class="CRYPTO"
    )
    margin, margin_reason = apply_open(
        cash,
        PositionState(pos_qty, pos_avg, direction="LONG", leverage=1, margin=D("0")),
        "LONG",
        1,
        qty,
        price,
        asset_class="CRYPTO",
    )
    if spot_reason is not None:
        assert legacy is None and legacy_reason == spot_reason
        assert margin is None and margin_reason == "insufficient margin"
        return
    assert legacy_reason is None and margin_reason is None
    assert legacy is not None and margin is not None
    assert str(margin.cash) == str(legacy.cash)
    assert str(margin.position.quantity) == str(legacy.position.quantity)
    assert str(margin.position.avg_price) == str(legacy.position.avg_price)


@pytest.mark.parametrize(
    ("cash", "pos_qty", "pos_avg", "qty", "price", "spot_reason"), _LEGACY_CLOSE_CASES
)
def test_leverage_1_long_close_matches_apply_sell(
    cash, pos_qty, pos_avg, qty, price, spot_reason
):
    legacy, legacy_reason = apply_sell(
        cash, pos_qty, pos_avg, qty, price, asset_class="CRYPTO"
    )
    margin, margin_reason = apply_close(
        cash,
        PositionState(pos_qty, pos_avg, direction="LONG", leverage=1, margin=D("0")),
        "LONG",
        qty,
        price,
        asset_class="CRYPTO",
    )
    if spot_reason is not None:
        assert legacy is None and legacy_reason == spot_reason
        assert margin is None and margin_reason == "insufficient position"
        return
    assert legacy_reason is None and margin_reason is None
    assert legacy is not None and margin is not None
    assert str(margin.cash) == str(legacy.cash)
    assert str(margin.position.quantity) == str(legacy.position.quantity)
    assert str(margin.position.avg_price) == str(legacy.position.avg_price)


def test_leverage_1_round_trip_matches_spot_cash():
    buy, _ = apply_open(
        D("1000"), _flat(), "LONG", 1, D("2"), D("100"), asset_class="CRYPTO"
    )
    assert buy is not None
    sell, _ = apply_close(
        buy.cash, buy.position, "LONG", D("2"), D("130"), asset_class="CRYPTO"
    )
    assert sell is not None
    # Full notional back plus profit: 800 + 200 + 60.
    assert sell.cash == D("1060")


# ---------------------------------------------------------------------------
# 6. Liquidation price formula (maintenance margin 0.5%)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("avg", "direction", "leverage", "expected"),
    [
        (D("100"), "LONG", 1, D("0.5")),
        (D("100"), "LONG", 2, D("50.5")),
        (D("100"), "LONG", 10, D("90.5")),
        (D("100"), "SHORT", 1, D("199.5")),
        (D("100"), "SHORT", 2, D("149.5")),
        (D("100"), "SHORT", 10, D("109.5")),
        (D("110"), "LONG", 2, D("55.550000000000000000")),
    ],
)
def test_liquidation_price_formula(avg, direction, leverage, expected):
    assert liquidation_price(avg, direction, leverage) == expected


def test_liquidation_price_rejects_bad_inputs():
    with pytest.raises(ValueError):
        liquidation_price(D("100"), "FLAT", 2)
    with pytest.raises(ValueError):
        liquidation_price(D("100"), "LONG", 0)
    with pytest.raises(ValueError):
        liquidation_price(D("100"), "LONG", 11)


# ---------------------------------------------------------------------------
# 7. Engine dispatch: spot path vs margin path, and the not-ready cache TTL
# ---------------------------------------------------------------------------


def _paper_order(**overrides):
    row = {
        "id": 11,
        "account_id": 3,
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "side": "BUY",
        "quantity": D("0.01"),
        "price": D("65000"),
        "order_type": "MARKET",
        "limit_price": None,
        "mode": "PAPER",
        "instrument_asset_class": "CRYPTO",
        "account_asset_class": "CRYPTO",
        "strategy_id": None,
        "allocation_id": None,
    }
    row.update(overrides)
    return row


def test_dispatch_not_ready_uses_spot_functions_and_no_new_columns():
    conn = MagicMock()
    order = _paper_order()

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            return_value=False,
        ) as probe,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_order_trade_task_id",
            return_value=None,
        ) as load_trade_task,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_account_position",
            return_value=(D("10000"), D("0"), D("0")),
        ) as load_spot,
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill") as fill,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_fields"
        ) as load_fields,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_position"
        ) as load_margin,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.apply_margin_fill"
        ) as margin_fill,
    ):
        engine.process_order(conn, order)

    probe.assert_called_once()
    load_trade_task.assert_called_once_with(conn, 11)
    load_spot.assert_called_once()
    assert load_spot.call_args.kwargs["trade_task_id"] is None
    fill.assert_called_once()
    assert fill.call_args.kwargs["trade_task_id"] is None
    load_fields.assert_not_called()
    load_margin.assert_not_called()
    margin_fill.assert_not_called()
    conn.commit.assert_called()


def test_dispatch_ready_uses_margin_functions():
    conn = MagicMock()
    order = _paper_order()

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_account_position"
        ) as load_spot,
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill") as spot_fill,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_fields",
            return_value={
                "direction": None,
                "position_effect": None,
                "leverage": None,
                "margin": None,
                "order_source": "MANUAL",
                "trade_task_id": 77,
            },
        ) as load_fields,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_position",
            return_value=(
                D("10000"),
                PositionState(D("0"), D("0"), direction="LONG", leverage=1),
            ),
        ) as load_margin,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.apply_margin_fill"
        ) as margin_fill,
    ):
        engine.process_order(conn, order)

    load_fields.assert_called_once()
    load_margin.assert_called_once()
    margin_fill.assert_called_once()
    load_spot.assert_not_called()
    spot_fill.assert_not_called()
    assert load_margin.call_args.kwargs["trade_task_id"] == 77
    kwargs = margin_fill.call_args.kwargs
    assert kwargs["direction"] == "LONG"
    assert kwargs["position_effect"] == "OPEN"
    assert kwargs["leverage"] == 1
    assert kwargs["order_margin"] is not None
    assert kwargs["order_margin"] > 0
    assert kwargs["trade_task_id"] == 77
    conn.commit.assert_called()


def test_dispatch_ready_margin_rejection_skips_fill():
    conn = MagicMock()
    order = _paper_order(side="SELL", quantity=D("2"), price=D("100"))

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_fields",
            return_value={
                "direction": "SHORT",
                "position_effect": "OPEN",
                "leverage": 2,
                "margin": None,
                "order_source": "MANUAL",
                "trade_task_id": None,
            },
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_position",
            return_value=(
                D("50"),
                PositionState(D("0"), D("0"), direction="SHORT", leverage=2),
            ),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.apply_margin_fill"
        ) as margin_fill,
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order") as reject,
    ):
        engine.process_order(conn, order)

    reject.assert_called_once_with(conn, 11, "insufficient margin")
    margin_fill.assert_not_called()


def test_not_ready_cache_reprobes_after_ttl_and_keeps_ready_forever():
    conn = MagicMock()
    monotonic_values = iter([1000.0, 1030.0, 1061.0, 5000.0])

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            side_effect=[False, True],
        ) as probe,
        patch(
            "tradepulse_runtime.execution_engine.engine.time.monotonic",
            side_effect=lambda: next(monotonic_values),
        ),
    ):
        assert engine._margin_schema_ready(conn) is False
        # Within the 60s TTL the not-ready result is reused without probing.
        assert engine._margin_schema_ready(conn) is False
        assert probe.call_count == 1
        # After 60s the probe runs again and the migration is observed.
        assert engine._margin_schema_ready(conn) is True
        assert probe.call_count == 2
        # Once ready, later calls never probe again.
        assert engine._margin_schema_ready(conn) is True
        assert probe.call_count == 2


def test_dispatch_spot_passes_trade_task_id_to_load_and_apply():
    conn = MagicMock()
    order = _paper_order(side="BUY", quantity=D("1"), price=D("100"))

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            return_value=False,
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_order_trade_task_id",
            return_value=55,
        ) as load_trade_task,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_account_position",
            return_value=(D("1000"), D("0"), D("0")),
        ) as load_spot,
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill") as fill,
    ):
        engine.process_order(conn, order)

    load_trade_task.assert_called_once_with(conn, 11)
    assert load_spot.call_args.kwargs["trade_task_id"] == 55
    assert fill.call_args.kwargs["trade_task_id"] == 55


def test_position_trade_task_probe_cache_reprobes_after_ttl_and_logs_switch(caplog):
    conn = MagicMock()
    monotonic_values = iter([1000.0, 1030.0, 1061.0, 5000.0])
    caplog.set_level("INFO", logger="tradepulse_runtime.execution_engine.db")

    with (
        patch(
            "tradepulse_runtime.execution_engine.db._position_trade_task_column_exists",
            side_effect=[False, True],
        ) as probe,
        patch(
            "tradepulse_runtime.execution_engine.db.time.monotonic",
            side_effect=lambda: next(monotonic_values),
        ),
    ):
        assert db.position_trade_task_schema_ready(conn) is False
        # Within the 60s TTL the not-ready result is reused without probing.
        assert db.position_trade_task_schema_ready(conn) is False
        assert probe.call_count == 1
        # After 60s the probe runs again and picks up V66 without a restart.
        assert db.position_trade_task_schema_ready(conn) is True
        assert probe.call_count == 2
        # Once ready, later calls never probe again.
        assert db.position_trade_task_schema_ready(conn) is True
        assert probe.call_count == 2

    messages = [r.getMessage() for r in caplog.records]
    assert sum("not ready: using legacy position key" in m for m in messages) == 1
    assert sum("schema ready: switching to trade-scoped positions" in m for m in messages) == 1


def test_position_trade_task_probe_error_keeps_legacy_key_and_reprobes():
    conn = MagicMock()

    with patch(
        "tradepulse_runtime.execution_engine.db._position_trade_task_column_exists",
        side_effect=RuntimeError("probe failed"),
    ) as probe:
        assert db.position_trade_task_schema_ready(conn) is False
        # Cached not-ready for the TTL: no immediate second probe.
        assert db.position_trade_task_schema_ready(conn) is False
        assert probe.call_count == 1
