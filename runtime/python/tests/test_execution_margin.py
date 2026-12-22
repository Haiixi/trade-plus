"""Margin/short matching pure functions and the engine's two-path dispatch.

Covers the V58/V59 margin model without a database: intent resolution,
leverage-1 equivalence with the legacy spot functions, isolated margin
open/close bookkeeping, legacy-row compatibility, the liquidation-price
formula, and the schema-readiness cache used to pick the engine path.

按设计文档的规划假设（用户尚未确认）：逐仓；同一资金桶、同一标的允许 LONG 与
SHORT 各一行；仅加密货币账户可开空和使用 1..10 倍杠杆；PAPER 费用为 0。
"""

from __future__ import annotations

import time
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
    engine._reset_trade_scope_wait_log()
    db._reset_position_trade_task_schema_cache()
    yield
    engine._reset_margin_schema_cache()
    engine._reset_trade_scope_wait_log()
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


def test_paper_fill_paths_take_account_gate_before_load_position():
    conn = MagicMock()
    order = _paper_order()

    # Spot path (margin schema not ready).
    events: list[tuple[str, object]] = []
    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.lock_execution_accounts",
            side_effect=lambda c, ids: events.append(("lock", tuple(ids))),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            return_value=False,
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_order_trade_task_id",
            return_value=None,
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_account_position",
            side_effect=lambda *a, **k: (
                events.append(("load_spot", None)),
                (D("10000"), D("0"), D("0")),
            )[1],
        ),
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill"),
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order"),
    ):
        engine.process_order(conn, order)

    load_index = next(
        index for index, event in enumerate(events) if event[0] == "load_spot"
    )
    assert load_index > 0
    assert all(
        event == ("lock", (3,)) for event in events[:load_index]
    )

    # Margin path (margin schema ready).
    engine._reset_margin_schema_cache()
    events.clear()
    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.lock_execution_accounts",
            side_effect=lambda c, ids: events.append(("lock", tuple(ids))),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_fields",
            side_effect=lambda c, oid: (
                events.append(("load_fields", None)),
                {
                    "direction": None,
                    "position_effect": None,
                    "leverage": None,
                    "margin": None,
                    "order_source": "MANUAL",
                    "trade_task_id": None,
                },
            )[1],
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_position",
            side_effect=lambda *a, **k: (
                events.append(("load_margin", None)),
                (D("10000"), PositionState(D("0"), D("0"), direction="LONG", leverage=1)),
            )[1],
        ),
        patch("tradepulse_runtime.execution_engine.engine.db.apply_margin_fill"),
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order"),
    ):
        engine.process_order(conn, order)

    load_fields_index = next(
        index for index, event in enumerate(events) if event[0] == "load_fields"
    )
    load_margin_index = next(
        index for index, event in enumerate(events) if event[0] == "load_margin"
    )
    assert load_fields_index > 0
    assert load_fields_index < load_margin_index
    assert all(
        event == ("lock", (3,)) for event in events[:load_fields_index]
    )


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


# ---------------------------------------------------------------------------
# 8. R18-3: V66 trade-scope schema confirmation for trade-attributed fills
# ---------------------------------------------------------------------------


class _RecordingCursor:
    """Cursor stub that records SQL and replays queued fetch results."""

    def __init__(self, conn):
        self._conn = conn
        self.rowcount = 1
        self._last_sql = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        text = " ".join(str(sql).split())
        self._last_sql = text
        self._conn.statements.append((text, params))
        self.rowcount = (
            self._conn.rowcounts.pop(0) if self._conn.rowcounts else 1
        )

    def fetchone(self):
        # Account/bucket advisory gate reads current_setting('lock_timeout')
        # before SET LOCAL; reply without consuming queued business rows.
        if "current_setting('lock_timeout')" in self._last_sql:
            return {"previous_timeout": "3s"}
        if self._conn.fetchone_values:
            return self._conn.fetchone_values.pop(0)
        return None

    def fetchall(self):
        if self._conn.fetchall_values:
            return self._conn.fetchall_values.pop(0)
        return []


class _RecordingConn:
    """Minimal psycopg-like connection capturing every SQL statement."""

    def __init__(
        self,
        *,
        fetchone_values=None,
        fetchall_values=None,
        rowcounts=None,
    ):
        self.statements: list[tuple[str, object]] = []
        self.fetchone_values = list(fetchone_values or [])
        self.fetchall_values = list(fetchall_values or [])
        self.rowcounts = list(rowcounts or [])
        self.commits = 0
        self.rollbacks = 0

    def cursor(self, *args, **kwargs):
        return _RecordingCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _set_trade_task_cache(*, known: bool, ready: bool, checked_at: float | None = None):
    db._trade_task_schema_cache.update(
        known=known,
        ready=ready,
        checked_at=time.monotonic() if checked_at is None else checked_at,
    )


def _attributed_db_calls(conn):
    """The five DB entry points that must refuse an unconfirmed V66 write."""
    position = PositionState(
        D("1"), D("100"), direction="LONG", leverage=1, margin=D("100")
    )
    return {
        "load_account_position": lambda: db.load_account_position(
            conn, 1, "BINANCE:SPOT:BTCUSDT", None, trade_task_id=9
        ),
        "load_margin_position": lambda: db.load_margin_position(
            conn, 1, "BINANCE:SPOT:BTCUSDT", None, "LONG", trade_task_id=9
        ),
        "apply_fill": lambda: db.apply_fill(
            conn,
            5,
            1,
            "BINANCE:SPOT:BTCUSDT",
            D("1"),
            D("100"),
            D("900"),
            D("1"),
            D("100"),
            trade_task_id=9,
        ),
        "apply_margin_fill": lambda: db.apply_margin_fill(
            conn,
            5,
            1,
            "BINANCE:SPOT:BTCUSDT",
            D("1"),
            D("100"),
            D("900"),
            position,
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            trade_task_id=9,
        ),
        "insert_liquidation_order": lambda: db.insert_liquidation_order(
            conn,
            public_id="00000000-0000-0000-0000-000000000001",
            account_id=1,
            instrument_id="BINANCE:SPOT:BTCUSDT",
            side="BUY",
            quantity=D("1"),
            price=D("100"),
            direction="LONG",
            position_effect="CLOSE",
            leverage=2,
            order_source="LIQUIDATION",
            client_order_id="liq:1",
            trade_task_id=9,
        ),
    }


def test_confirm_position_trade_task_schema_bypasses_ttl_and_caches_true():
    conn = MagicMock()
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, True)
    ) as probe:
        assert db.confirm_position_trade_task_schema(conn) is True

    probe.assert_called_once()
    assert db._trade_task_schema_cache["known"] is True
    assert db._trade_task_schema_cache["ready"] is True


def test_confirm_position_trade_task_schema_reuses_cached_ready():
    conn = MagicMock()
    _set_trade_task_cache(known=True, ready=True, checked_at=0.0)

    with patch.object(db, "_trade_task_columns_present") as probe:
        assert db.confirm_position_trade_task_schema(conn) is True

    probe.assert_not_called()


def test_confirm_position_trade_task_schema_confirmed_absent_returns_false():
    conn = MagicMock()

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, False)
    ) as probe:
        assert db.confirm_position_trade_task_schema(conn) is False

    probe.assert_called_once()
    assert db._trade_task_schema_cache["known"] is True
    assert db._trade_task_schema_cache["ready"] is False


def test_confirm_position_trade_task_schema_probe_error_returns_none_and_caches_false():
    conn = MagicMock()

    with patch.object(
        db, "_trade_task_columns_present", side_effect=RuntimeError("catalog down")
    ) as probe:
        assert db.confirm_position_trade_task_schema(conn) is None
        # Not-ready cache never suppresses a fresh probe on the next call.
        assert db.confirm_position_trade_task_schema(conn) is None
        assert probe.call_count == 2

    assert db._trade_task_schema_cache["known"] is True
    assert db._trade_task_schema_cache["ready"] is False


def test_cached_not_ready_ttl_fresh_probe_ready_loads_margin_position_by_trade():
    conn = _RecordingConn(
        fetchone_values=[
            {"cash": D("1000")},
            {
                "quantity": D("2"),
                "avg_price": D("100"),
                "direction": "LONG",
                "leverage": 2,
                "margin": D("100"),
            },
        ]
    )
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, True)
    ) as probe:
        cash, position = db.load_margin_position(
            conn, 1, "BINANCE:SPOT:BTCUSDT", None, "LONG", trade_task_id=55
        )

    assert cash == D("1000")
    assert position.quantity == D("2")
    probe.assert_called_once()
    assert db._trade_task_schema_cache["ready"] is True
    select_sql, select_params = conn.statements[1]
    assert "trade_task_id IS NOT DISTINCT FROM %s::bigint" in select_sql
    assert select_params[-1] == 55


def test_cached_not_ready_ttl_fresh_probe_ready_loads_account_position_by_trade():
    conn = _RecordingConn(fetchone_values=[{"cash": D("1000")}, None])
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, True)
    ) as probe:
        cash, qty, avg = db.load_account_position(
            conn, 1, "BINANCE:SPOT:BTCUSDT", None, trade_task_id=55
        )

    assert (cash, qty, avg) == (D("1000"), D("0"), D("0"))
    probe.assert_called_once()
    select_sql, select_params = conn.statements[1]
    assert "direction = 'LONG'" in select_sql
    assert "trade_task_id IS NOT DISTINCT FROM %s::bigint" in select_sql
    assert select_params[-1] == 55


def test_cached_not_ready_ttl_fresh_probe_ready_apply_fill_writes_trade_share():
    conn = _RecordingConn()
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, True)
    ) as probe:
        db.apply_fill(
            conn,
            5,
            1,
            "BINANCE:SPOT:BTCUSDT",
            D("2"),
            D("100"),
            D("800"),
            D("2"),
            D("100"),
            allocation_id=None,
            trade_task_id=55,
        )

    probe.assert_called_once()
    pos_sql, pos_params = next(
        (sql, params) for sql, params in conn.statements if "UPDATE positions" in sql
    )
    assert "direction = 'LONG'" in pos_sql
    assert "trade_task_id IS NOT DISTINCT FROM %s::bigint" in pos_sql
    assert pos_params[-1] == 55
    assert not any("INSERT INTO positions" in sql for sql, _ in conn.statements)


def test_cached_not_ready_ttl_fresh_probe_ready_apply_margin_fill_writes_trade_share():
    conn = _RecordingConn()
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())
    position = PositionState(
        D("2"), D("100"), direction="LONG", leverage=2, margin=D("100")
    )

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, True)
    ) as probe:
        db.apply_margin_fill(
            conn,
            5,
            1,
            "BINANCE:SPOT:BTCUSDT",
            D("2"),
            D("100"),
            D("900"),
            position,
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            trade_task_id=55,
        )

    probe.assert_called_once()
    assert db._trade_task_schema_cache["ready"] is True
    pos_sql, pos_params = next(
        (sql, params) for sql, params in conn.statements if "UPDATE positions" in sql
    )
    assert "trade_task_id IS NOT DISTINCT FROM %s::bigint" in pos_sql
    assert pos_params[-1] == 55
    assert not any("INSERT INTO positions" in sql for sql, _ in conn.statements)


def test_cached_not_ready_ttl_fresh_probe_ready_insert_liquidation_order_writes_task():
    conn = _RecordingConn(fetchone_values=[{"id": 42}])
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, True)
    ) as probe:
        order_id = db.insert_liquidation_order(
            conn,
            public_id="00000000-0000-0000-0000-000000000001",
            account_id=1,
            instrument_id="BINANCE:SPOT:BTCUSDT",
            side="BUY",
            quantity=D("1"),
            price=D("100"),
            direction="LONG",
            position_effect="CLOSE",
            leverage=2,
            order_source="LIQUIDATION",
            client_order_id="liq:1",
            trade_task_id=55,
        )

    assert order_id == 42
    probe.assert_called_once()
    insert_sql, insert_params = conn.statements[0]
    assert "INSERT INTO orders" in insert_sql
    assert "trade_task_id" in insert_sql
    assert insert_params[-1] == 55


@pytest.mark.parametrize("name", list(_attributed_db_calls(_RecordingConn()).keys()))
@pytest.mark.parametrize("columns", [(True, False), (False, False)])
def test_trade_attributed_db_calls_refuse_when_schema_confirmed_absent(name, columns):
    conn = _RecordingConn()

    with patch.object(
        db, "_trade_task_columns_present", return_value=columns
    ) as probe:
        with pytest.raises(db.TradeScopeSchemaNotReady):
            _attributed_db_calls(conn)[name]()

    probe.assert_called_once()
    assert conn.statements == []
    assert db._trade_task_schema_cache["known"] is True
    assert db._trade_task_schema_cache["ready"] is False


@pytest.mark.parametrize("name", list(_attributed_db_calls(_RecordingConn()).keys()))
def test_trade_attributed_db_calls_refuse_when_probe_raises(name):
    conn = _RecordingConn()

    with patch.object(
        db, "_trade_task_columns_present", side_effect=RuntimeError("catalog down")
    ) as probe:
        with pytest.raises(db.TradeScopeSchemaNotReady):
            _attributed_db_calls(conn)[name]()

    probe.assert_called_once()
    assert conn.statements == []
    assert db._trade_task_schema_cache["known"] is True
    assert db._trade_task_schema_cache["ready"] is False


def test_unattributed_legacy_margin_load_keeps_old_path_when_v66_not_ready():
    conn = _RecordingConn(
        fetchone_values=[
            {"cash": D("1000")},
            {
                "quantity": D("1"),
                "avg_price": D("100"),
                "direction": "LONG",
                "leverage": 1,
                "margin": D("100"),
            },
        ]
    )
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(db, "_trade_task_columns_present") as probe:
        cash, position = db.load_margin_position(
            conn, 1, "BINANCE:SPOT:BTCUSDT", None, "LONG", trade_task_id=None
        )

    probe.assert_not_called()
    assert cash == D("1000")
    assert position.quantity == D("1")
    select_sql, select_params = conn.statements[1]
    assert "trade_task_id" not in select_sql
    assert len(select_params) == 4


def test_unattributed_legacy_margin_fill_keeps_old_writes_when_v66_not_ready():
    conn = _RecordingConn()
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())
    position = PositionState(
        D("1"), D("100"), direction="LONG", leverage=1, margin=D("100")
    )

    with patch.object(db, "_trade_task_columns_present") as probe:
        db.apply_margin_fill(
            conn,
            5,
            1,
            "BINANCE:SPOT:BTCUSDT",
            D("1"),
            D("100"),
            D("900"),
            position,
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            trade_task_id=None,
        )

    probe.assert_not_called()
    assert any("UPDATE accounts" in sql for sql, _ in conn.statements)
    assert any("UPDATE positions" in sql for sql, _ in conn.statements)
    assert any("INSERT INTO fills" in sql for sql, _ in conn.statements)
    assert all("trade_task_id" not in sql for sql, _ in conn.statements)


def test_unattributed_legacy_spot_fill_keeps_old_writes_when_v66_not_ready():
    conn = _RecordingConn(fetchone_values=[{"cash": D("1000")}, None])
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(db, "_trade_task_columns_present") as probe:
        cash, qty, avg = db.load_account_position(
            conn, 1, "BINANCE:SPOT:BTCUSDT", None, trade_task_id=None
        )
        db.apply_fill(
            conn,
            5,
            1,
            "BINANCE:SPOT:BTCUSDT",
            D("1"),
            D("100"),
            D("900"),
            D("1"),
            D("100"),
            trade_task_id=None,
        )

    probe.assert_not_called()
    assert (cash, qty, avg) == (D("1000"), D("0"), D("0"))
    assert any("UPDATE positions" in sql for sql, _ in conn.statements)
    assert all("trade_task_id" not in sql for sql, _ in conn.statements)


def test_load_order_trade_task_id_reads_real_attribution_before_v66_confirmed():
    conn = _RecordingConn(fetchone_values=[{"trade_task_id": 77}])
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, False)
    ) as probe:
        assert db.load_order_trade_task_id(conn, 11) == 77

    probe.assert_called_once()
    assert conn.statements[0][0].startswith("SELECT trade_task_id FROM orders")


def test_load_order_trade_task_id_returns_none_when_orders_column_absent():
    conn = _RecordingConn()

    with patch.object(
        db, "_trade_task_columns_present", return_value=(False, False)
    ) as probe:
        assert db.load_order_trade_task_id(conn, 11) is None

    probe.assert_called_once()
    assert conn.statements == []


def test_load_order_trade_task_id_returns_none_for_unattributed_order():
    conn = _RecordingConn(fetchone_values=[{"trade_task_id": None}])

    with patch.object(db, "_trade_task_columns_present", return_value=(True, False)):
        assert db.load_order_trade_task_id(conn, 11) is None


def test_load_order_trade_task_id_uses_cached_ready_without_probe():
    conn = _RecordingConn(fetchone_values=[{"trade_task_id": 77}])
    _set_trade_task_cache(known=True, ready=True, checked_at=0.0)

    with patch.object(db, "_trade_task_columns_present") as probe:
        assert db.load_order_trade_task_id(conn, 11) == 77

    probe.assert_not_called()


def test_load_order_trade_task_id_probe_error_raises_controlled_wait():
    conn = _RecordingConn()

    with patch.object(
        db, "_trade_task_columns_present", side_effect=RuntimeError("catalog down")
    ):
        with pytest.raises(db.TradeScopeSchemaNotReady):
            db.load_order_trade_task_id(conn, 11)

    assert conn.statements == []


def test_claim_one_skips_attributed_paper_orders_when_v66_absent():
    conn = _RecordingConn(
        fetchone_values=[{"id": 7}, {"id": 7, "public_id": "legacy-order"}]
    )
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, False)
    ) as probe:
        order = db.claim_one(conn, "runner-1")

    probe.assert_called_once()
    sql, params = conn.statements[0]
    assert "AND (o.mode <> 'PAPER' OR o.trade_task_id IS NULL)" in sql
    assert "pg_try_advisory_lock" in sql
    assert "FOR UPDATE" not in sql
    assert "SKIP LOCKED" not in sql
    assert params == (db.ORDER_CLAIM_LEASE_PREFIX,)
    assert order == {"id": 7, "public_id": "legacy-order"}
    assert conn.commits == 0


def test_claim_one_returns_none_and_commits_when_only_attributed_orders_wait():
    conn = _RecordingConn(fetchone_values=[None])
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, False)
    ):
        assert db.claim_one(conn, "runner-1") is None

    sql, params = conn.statements[0]
    assert "pg_try_advisory_lock" in sql
    assert "FOR UPDATE" not in sql
    assert params == (db.ORDER_CLAIM_LEASE_PREFIX,)
    assert conn.commits == 1


def test_claim_one_without_orders_column_adds_no_predicate():
    conn = _RecordingConn(fetchone_values=[None])

    with patch.object(
        db, "_trade_task_columns_present", return_value=(False, False)
    ) as probe:
        assert db.claim_one(conn, "runner-1") is None

    probe.assert_called_once()
    sql, params = conn.statements[0]
    assert "o.trade_task_id" not in sql
    assert "pg_try_advisory_lock" in sql
    assert "FOR UPDATE" not in sql
    assert params == (db.ORDER_CLAIM_LEASE_PREFIX,)


def test_claim_one_fresh_probe_ready_confirms_without_predicate():
    conn = _RecordingConn(fetchone_values=[None])

    with patch.object(
        db, "_trade_task_columns_present", return_value=(True, True)
    ) as probe:
        assert db.claim_one(conn, "runner-1") is None

    probe.assert_called_once()
    sql, params = conn.statements[0]
    assert "o.trade_task_id" not in sql
    assert "pg_try_advisory_lock" in sql
    assert "FOR UPDATE" not in sql
    assert params == (db.ORDER_CLAIM_LEASE_PREFIX,)
    assert db._trade_task_schema_cache["ready"] is True


def test_claim_one_probe_error_propagates_for_main_loop_retry():
    conn = _RecordingConn()
    _set_trade_task_cache(known=True, ready=False, checked_at=time.monotonic())

    with patch.object(
        db, "_trade_task_columns_present", side_effect=RuntimeError("catalog down")
    ) as probe:
        with pytest.raises(db.TradeScopeSchemaNotReady):
            db.claim_one(conn, "runner-1")

    probe.assert_called_once()
    assert conn.statements == []


def test_claim_one_ready_skips_probe_and_adds_no_predicate():
    conn = _RecordingConn(fetchone_values=[{"id": 5}, {"id": 5}])
    _set_trade_task_cache(known=True, ready=True, checked_at=0.0)

    with patch.object(db, "_trade_task_columns_present") as probe:
        order = db.claim_one(conn, "runner-1")

    assert order == {"id": 5}
    probe.assert_not_called()
    sql, params = conn.statements[0]
    assert "o.trade_task_id" not in sql
    assert "pg_try_advisory_lock" in sql
    assert "FOR UPDATE" not in sql
    assert "SKIP LOCKED" not in sql
    assert params == (db.ORDER_CLAIM_LEASE_PREFIX,)


def test_claim_one_fetch_order_error_releases_session_claim_lease():
    conn = _RecordingConn(
        fetchone_values=[{"id": 7}, None, {"released": True}]
    )
    _set_trade_task_cache(known=True, ready=True, checked_at=0.0)

    with pytest.raises(RuntimeError, match="order id=7 not found"):
        db.claim_one(conn, "runner-1")

    assert conn.commits == 0
    assert conn.rollbacks == 1
    assert len(conn.statements) == 3
    claim_sql, claim_params = conn.statements[0]
    assert "pg_try_advisory_lock" in claim_sql
    assert claim_params == (db.ORDER_CLAIM_LEASE_PREFIX,)
    assert "FROM orders o" in conn.statements[1][0]
    release_sql, release_params = conn.statements[2]
    assert "pg_advisory_unlock(hashtextextended(%s::text, 0))" in release_sql
    assert release_params == (db.order_claim_key(7),)


def test_claim_public_id_uses_session_lease_without_order_row_lock():
    public_id = "00000000-0000-0000-0000-000000000009"
    conn = _RecordingConn(
        fetchone_values=[{"id": 9}, {"id": 9, "public_id": public_id}]
    )

    order = db.claim_public_id(conn, public_id)

    assert order == {"id": 9, "public_id": public_id}
    assert conn.commits == 0
    sql, params = conn.statements[0]
    assert "pg_try_advisory_lock" in sql
    assert "o.status = 'NEW'" in sql
    assert "FOR UPDATE" not in sql
    assert "SKIP LOCKED" not in sql
    assert params == (public_id, db.ORDER_CLAIM_LEASE_PREFIX)


def test_claim_public_id_returns_none_and_commits_when_lease_is_held():
    public_id = "00000000-0000-0000-0000-000000000009"
    conn = _RecordingConn(fetchone_values=[None])

    assert db.claim_public_id(conn, public_id) is None

    assert conn.commits == 1
    sql, params = conn.statements[0]
    assert "pg_try_advisory_lock" in sql
    assert "FOR UPDATE" not in sql
    assert params == (public_id, db.ORDER_CLAIM_LEASE_PREFIX)


def test_release_order_claim_unlocks_claim_key_and_never_raises():
    conn = _RecordingConn(fetchone_values=[{"released": True}])

    assert db.release_order_claim(conn, 7) is True

    sql, params = conn.statements[0]
    assert "SELECT pg_advisory_unlock(hashtextextended(%s::text, 0))" in sql
    assert params == (db.order_claim_key(7),)
    assert db.order_claim_key(7) == "tradepulse:execution-order-claim:v1:7"
    assert db.ORDER_CLAIM_LEASE_PREFIX != db.BUCKET_GATE_PREFIX
    assert db.order_claim_key(7) not in db.bucket_gate_key(7, 7)

    missing = _RecordingConn(fetchone_values=[None])
    assert db.release_order_claim(missing, 7) is False

    class _BrokenCursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, *args, **kwargs):
            raise RuntimeError("connection lost")

    class _BrokenConn:
        def cursor(self, *args, **kwargs):
            return _BrokenCursor()

    assert db.release_order_claim(_BrokenConn(), 7) is False


def test_resolve_intent_bucket_keys_includes_task_identity_and_all_explicit_buckets():
    conn = _RecordingConn(
        fetchone_values=[
            {"allocation_id": 30, "account_id": 5, "strategy_id": 11},
            {"account_id": 5, "strategy_id": 12},
            {"account_id": 5, "strategy_id": 13},
        ]
    )
    intent = {
        "id": 1,
        "account_id": 5,
        "allocation_id": 20,
        "trade_task_id": 7,
    }

    keys = db.resolve_intent_bucket_keys(conn, intent)

    assert keys == ((5, 11), (5, 12), (5, 13))
    assert len(conn.statements) == 3
    assert "FROM trade_tasks" in conn.statements[0][0]
    assert conn.statements[0][1] == (7,)
    assert "strategy_allocations" in conn.statements[1][0]
    assert conn.statements[1][1] == (20,)
    assert "strategy_allocations" in conn.statements[2][0]
    assert conn.statements[2][1] == (30,)


def test_resolve_intent_bucket_keys_prefers_task_account_for_identity_and_owner_check():
    conn = _RecordingConn(
        fetchone_values=[
            {"allocation_id": 30, "account_id": 5, "strategy_id": 11},
            {"account_id": 5, "strategy_id": 12},
            {"account_id": 5, "strategy_id": 13},
        ]
    )
    intent = {
        "id": 1,
        "account_id": 9,
        "allocation_id": 20,
        "trade_task_id": 7,
    }

    assert db.resolve_intent_bucket_keys(conn, intent) == (
        (5, 11),
        (5, 12),
        (5, 13),
    )


def test_resolve_intent_bucket_keys_task_identity_falls_back_to_intent_account():
    conn = _RecordingConn(
        fetchone_values=[
            {"allocation_id": None, "account_id": None, "strategy_id": 11},
        ]
    )
    intent = {
        "id": 1,
        "account_id": 5,
        "allocation_id": None,
        "trade_task_id": 7,
    }

    assert db.resolve_intent_bucket_keys(conn, intent) == ((5, 11),)
    assert len(conn.statements) == 1


@pytest.mark.parametrize(
    "intent_account, task_row",
    [
        (None, {"allocation_id": 30, "account_id": None, "strategy_id": 11}),
        (5, {"allocation_id": 30, "account_id": 5, "strategy_id": None}),
        (5, {"allocation_id": 30, "account_id": 5, "strategy_id": 0}),
    ],
)
def test_resolve_intent_bucket_keys_fails_closed_when_task_lacks_identity(
    intent_account, task_row
):
    conn = _RecordingConn(fetchone_values=[task_row])
    intent = {
        "id": 1,
        "account_id": intent_account,
        "allocation_id": None,
        "trade_task_id": 7,
    }

    with pytest.raises(db.BucketGateError):
        db.resolve_intent_bucket_keys(conn, intent)


def test_resolve_intent_bucket_keys_fails_closed_for_missing_explicit_allocation():
    conn = _RecordingConn(fetchone_values=[None])
    intent = {
        "id": 1,
        "account_id": 5,
        "allocation_id": 99,
        "trade_task_id": None,
    }
    with pytest.raises(db.BucketGateError, match="not found in strategy_allocations"):
        db.resolve_intent_bucket_keys(conn, intent)

    task_conn = _RecordingConn(
        fetchone_values=[
            {"allocation_id": 99, "account_id": 5, "strategy_id": 11},
            None,
        ]
    )
    intent_task = {
        "id": 2,
        "account_id": 5,
        "allocation_id": None,
        "trade_task_id": 7,
    }
    with pytest.raises(db.BucketGateError, match="not found in strategy_allocations"):
        db.resolve_intent_bucket_keys(task_conn, intent_task)


def test_resolve_intent_bucket_keys_fails_closed_for_cross_account_allocation():
    intent_conn = _RecordingConn(
        fetchone_values=[{"account_id": 6, "strategy_id": 12}]
    )
    intent = {
        "id": 1,
        "account_id": 5,
        "allocation_id": 20,
        "trade_task_id": None,
    }
    with pytest.raises(db.BucketGateError, match="belongs to account"):
        db.resolve_intent_bucket_keys(intent_conn, intent)

    task_conn = _RecordingConn(
        fetchone_values=[
            {"allocation_id": 30, "account_id": 5, "strategy_id": 11},
            {"account_id": 6, "strategy_id": 13},
        ]
    )
    intent_task = {
        "id": 2,
        "account_id": 5,
        "allocation_id": None,
        "trade_task_id": 7,
    }
    with pytest.raises(db.BucketGateError, match="belongs to account"):
        db.resolve_intent_bucket_keys(task_conn, intent_task)


def test_resolve_intent_bucket_keys_legacy_without_allocation_or_task_returns_empty():
    conn = _RecordingConn()

    assert (
        db.resolve_intent_bucket_keys(
            conn,
            {
                "id": 1,
                "account_id": 5,
                "allocation_id": None,
                "trade_task_id": None,
            },
        )
        == ()
    )
    assert conn.statements == []


@pytest.mark.parametrize(
    "owner_row, match",
    [
        (None, "not found in strategy_allocations"),
        ({"account_id": 6, "strategy_id": 12}, "belongs to account"),
    ],
)
def test_acquire_intent_bucket_gate_fails_closed_on_bad_explicit_allocation(
    owner_row, match
):
    conn = _RecordingConn(
        fetchone_values=[
            {"reg": "order_submit_intents"},
            {
                "id": 1,
                "account_id": 5,
                "allocation_id": 20,
                "trade_task_id": None,
            },
            owner_row,
        ]
    )

    with pytest.raises(db.BucketGateError, match=match):
        db.acquire_intent_bucket_gate(conn, 1)

    assert conn.rollbacks == 1
    assert not any(
        "pg_advisory_xact_lock" in sql for sql, _ in conn.statements
    )


def test_ready_cache_apply_margin_fill_uses_trade_key_without_probe():
    conn = _RecordingConn()
    _set_trade_task_cache(known=True, ready=True, checked_at=0.0)
    position = PositionState(
        D("1"), D("100"), direction="LONG", leverage=2, margin=D("50")
    )

    with patch.object(db, "_trade_task_columns_present") as probe:
        db.apply_margin_fill(
            conn,
            5,
            1,
            "BINANCE:SPOT:BTCUSDT",
            D("1"),
            D("100"),
            D("950"),
            position,
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            trade_task_id=55,
        )

    probe.assert_not_called()
    pos_sql, pos_params = next(
        (sql, params) for sql, params in conn.statements if "UPDATE positions" in sql
    )
    assert "trade_task_id IS NOT DISTINCT FROM %s::bigint" in pos_sql
    assert pos_params[-1] == 55


def test_apply_fill_and_margin_fill_account_gate_precedes_update_accounts():
    position = PositionState(
        D("1"), D("100"), direction="LONG", leverage=1, margin=D("100")
    )
    for name in ("apply_fill", "apply_margin_fill"):
        conn = _RecordingConn()
        _set_trade_task_cache(known=True, ready=True, checked_at=0.0)
        with patch.object(db, "_trade_task_columns_present") as probe:
            if name == "apply_fill":
                db.apply_fill(
                    conn,
                    5,
                    1,
                    "BINANCE:SPOT:BTCUSDT",
                    D("1"),
                    D("100"),
                    D("900"),
                    D("1"),
                    D("100"),
                    trade_task_id=None,
                )
            else:
                db.apply_margin_fill(
                    conn,
                    5,
                    1,
                    "BINANCE:SPOT:BTCUSDT",
                    D("1"),
                    D("100"),
                    D("900"),
                    position,
                    direction="LONG",
                    position_effect="OPEN",
                    leverage=1,
                    trade_task_id=None,
                )
        probe.assert_not_called()
        sqls = [sql for sql, _ in conn.statements]
        lock_index = next(
            index
            for index, sql in enumerate(sqls)
            if "pg_advisory_xact_lock" in sql
        )
        update_index = next(
            index
            for index, sql in enumerate(sqls)
            if "UPDATE accounts SET cash" in sql
        )
        assert conn.statements[lock_index][1] == (
            "tradepulse:execution-account:v1:1",
        )
        assert lock_index < update_index
        assert any(
            sql == "SET LOCAL lock_timeout = '3s'" for sql in sqls[:lock_index]
        )
        assert any(
            sql == "SELECT set_config('lock_timeout', %s, true)"
            and params == ("3s",)
            for sql, params in conn.statements[lock_index + 1 :]
        )


def test_process_paper_order_waits_and_rolls_back_on_trade_scope_not_ready(caplog):
    conn = MagicMock()
    order = _paper_order()
    caplog.set_level("WARNING", logger="tradepulse_runtime.execution_engine.engine")

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            return_value=True,
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_fields",
            return_value={
                "direction": "LONG",
                "position_effect": "OPEN",
                "leverage": 1,
                "margin": None,
                "order_source": "TRADE_TASK",
                "trade_task_id": 77,
            },
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_position",
            side_effect=db.TradeScopeSchemaNotReady("schema unknown"),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.apply_margin_fill"
        ) as fill,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.reject_order"
        ) as reject,
    ):
        engine.process_order(conn, order)
        engine.process_order(conn, order)

    fill.assert_not_called()
    reject.assert_not_called()
    assert conn.rollback.call_count == 2
    conn.commit.assert_not_called()
    messages = [
        r.getMessage()
        for r in caplog.records
        if "waiting: positions.trade_task_id schema not confirmed" in r.getMessage()
    ]
    assert len(messages) == 1
    assert "order 11 waiting" in messages[0]


def test_process_paper_order_waits_when_apply_margin_fill_refuses_schema():
    conn = MagicMock()
    order = _paper_order()

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            return_value=True,
        ),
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
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_margin_position",
            return_value=(
                D("10000"),
                PositionState(D("0"), D("0"), direction="LONG", leverage=1),
            ),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.apply_margin_fill",
            side_effect=db.TradeScopeSchemaNotReady("schema unknown"),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.reject_order"
        ) as reject,
    ):
        engine.process_order(conn, order)

    reject.assert_not_called()
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()


def test_process_paper_order_spot_waits_on_trade_scope_not_ready():
    conn = MagicMock()
    order = _paper_order()

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.margin_schema_ready",
            return_value=False,
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_order_trade_task_id",
            side_effect=db.TradeScopeSchemaNotReady("schema unknown"),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_account_position"
        ) as load_spot,
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill") as fill,
    ):
        engine.process_order(conn, order)

    load_spot.assert_not_called()
    fill.assert_not_called()
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()
