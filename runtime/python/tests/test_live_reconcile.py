"""LIVE SUBMITTED reconcile: parse decisions and bookkeeping branches (no network)."""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from tradepulse_runtime.execution_engine.live_broker import MarketFill, OrderQuery
from tradepulse_runtime.execution_engine.reconcile import (
    reconcile_submitted_live_orders,
    venue_decision,
)


def test_venue_decision_filled_reject_pending():
    assert venue_decision("FILLED") == "fill"
    assert venue_decision("CANCELED") == "reject"
    assert venue_decision("EXPIRED") == "reject"
    assert venue_decision("REJECTED") == "reject"
    assert venue_decision("NEW") == "pending"
    assert venue_decision("PARTIALLY_FILLED") == "pending"


def test_reconcile_skips_network_when_live_trading_off(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    conn = MagicMock()
    client = MagicMock()
    with patch(
        "tradepulse_runtime.execution_engine.reconcile.db.list_submitted_live_orders"
    ) as listed:
        assert reconcile_submitted_live_orders(conn, client=client) == 0
    listed.assert_not_called()
    client.get.assert_not_called()


def _submitted_order(**overrides):
    row = {
        "id": 11,
        "account_id": 3,
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "side": "BUY",
        "quantity": "0.01",
        "connection_id": 9,
        "venue_order_id": "28",
        "strategy_id": None,
        "instrument_asset_class": "CRYPTO",
        "account_asset_class": "CRYPTO",
    }
    row.update(overrides)
    return row


def _secret(**overrides):
    row = {
        "venue": "BINANCE",
        "network": "TESTNET",
        "api_key_enc": "enc-key",
        "api_secret_enc": "enc-secret",
    }
    row.update(overrides)
    return row


def test_reconcile_filled_applies_live_bookkeeping(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    conn = MagicMock()
    fill = MarketFill("28", Decimal("0.01"), Decimal("100"))
    with (
        patch(
            "tradepulse_runtime.execution_engine.reconcile.db.list_submitted_live_orders",
            return_value=[_submitted_order()],
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.db.load_connection_secret",
            return_value=_secret(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.secrets_crypto.open",
            return_value="plain",
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.live_broker.query_order",
            return_value=OrderQuery("FILLED", fill),
        ) as queried,
        patch(
            "tradepulse_runtime.execution_engine.reconcile.apply_live_fill"
        ) as applied,
        patch(
            "tradepulse_runtime.execution_engine.reconcile.db.reject_order"
        ) as rejected,
    ):
        assert reconcile_submitted_live_orders(conn, client=MagicMock()) == 1
    queried.assert_called_once()
    applied.assert_called_once()
    assert applied.call_args.args[2] == fill
    rejected.assert_not_called()


def test_reconcile_canceled_marks_rejected(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.reconcile.db.list_submitted_live_orders",
            return_value=[_submitted_order()],
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.db.load_connection_secret",
            return_value=_secret(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.secrets_crypto.open",
            return_value="plain",
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.live_broker.query_order",
            return_value=OrderQuery("CANCELED", None),
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.apply_live_fill"
        ) as applied,
        patch(
            "tradepulse_runtime.execution_engine.reconcile.db.reject_order"
        ) as rejected,
    ):
        assert reconcile_submitted_live_orders(conn, client=MagicMock()) == 1
    applied.assert_not_called()
    rejected.assert_called_once()
    assert rejected.call_args.args[1] == 11
    assert "CANCELED" in rejected.call_args.args[2]


def test_reconcile_skips_mainnet_without_allow(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.reconcile.db.list_submitted_live_orders",
            return_value=[_submitted_order()],
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.db.load_connection_secret",
            return_value=_secret(network="MAINNET"),
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.live_broker.query_order"
        ) as queried,
        patch(
            "tradepulse_runtime.execution_engine.reconcile.apply_live_fill"
        ) as applied,
    ):
        assert reconcile_submitted_live_orders(conn, client=MagicMock()) == 0
    queried.assert_not_called()
    applied.assert_not_called()
