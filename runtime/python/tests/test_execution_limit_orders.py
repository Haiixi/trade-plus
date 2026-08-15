"""PAPER LIMIT trigger matching and LIVE LIMIT reject."""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from tradepulse_runtime.execution_engine.engine import process_order
from tradepulse_runtime.execution_engine.matching import limit_should_fill


def test_limit_should_fill_buy_at_or_below():
    assert limit_should_fill("BUY", Decimal("99"), Decimal("100")) is True
    assert limit_should_fill("BUY", Decimal("100"), Decimal("100")) is True
    assert limit_should_fill("BUY", Decimal("101"), Decimal("100")) is False


def test_limit_should_fill_sell_at_or_above():
    assert limit_should_fill("SELL", Decimal("101"), Decimal("100")) is True
    assert limit_should_fill("SELL", Decimal("100"), Decimal("100")) is True
    assert limit_should_fill("SELL", Decimal("99"), Decimal("100")) is False


def _paper_limit_order(**overrides):
    row = {
        "id": 11,
        "account_id": 3,
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "side": "BUY",
        "quantity": Decimal("0.01"),
        "price": Decimal("65000"),
        "order_type": "LIMIT",
        "limit_price": Decimal("65000"),
        "mode": "PAPER",
        "instrument_asset_class": "CRYPTO",
        "account_asset_class": "CRYPTO",
        "strategy_id": None,
    }
    row.update(overrides)
    return row


def test_paper_limit_fills_at_close_when_touched():
    conn = MagicMock()
    order = _paper_limit_order()

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_latest_candle_close",
            return_value=Decimal("64000"),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_account_position",
            return_value=(Decimal("10000"), Decimal("0"), Decimal("0")),
        ),
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill") as fill,
        patch("tradepulse_runtime.execution_engine.engine.db.revert_to_new") as revert,
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order") as reject,
    ):
        process_order(conn, order)

    reject.assert_not_called()
    revert.assert_not_called()
    fill.assert_called_once()
    assert fill.call_args.args[4] == Decimal("0.01")
    assert fill.call_args.args[5] == Decimal("64000")
    conn.commit.assert_called()


def test_paper_limit_reverts_to_new_when_not_touched():
    conn = MagicMock()
    order = _paper_limit_order(side="BUY", limit_price=Decimal("65000"))

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_latest_candle_close",
            return_value=Decimal("66000"),
        ),
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill") as fill,
        patch("tradepulse_runtime.execution_engine.engine.db.revert_to_new") as revert,
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order") as reject,
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_account_position"
        ) as load_pos,
    ):
        process_order(conn, order)

    load_pos.assert_not_called()
    fill.assert_not_called()
    reject.assert_not_called()
    revert.assert_called_once_with(conn, 11)
    conn.commit.assert_called()


def test_live_limit_rejected():
    conn = MagicMock()
    order = _paper_limit_order(mode="LIVE", connection_id=9)

    with (
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order") as reject,
        patch("tradepulse_runtime.execution_engine.engine.process_live_order") as live,
        patch("tradepulse_runtime.execution_engine.engine.db.apply_fill") as fill,
    ):
        process_order(conn, order)

    live.assert_not_called()
    fill.assert_not_called()
    reject.assert_called_once_with(conn, 11, "LIMIT_LIVE_NOT_ENABLED")
    conn.commit.assert_called()
