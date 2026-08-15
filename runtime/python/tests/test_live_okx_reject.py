"""LIVE engine rejects OKX connections without calling the trade API."""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from tradepulse_runtime.execution_engine.engine import process_live_order


def test_process_live_order_rejects_okx_before_place(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    conn = MagicMock()
    order = {
        "id": 41,
        "account_id": 7,
        "instrument_id": "OKX:SPOT:BTC-USDT",
        "side": "BUY",
        "quantity": Decimal("0.001"),
        "connection_id": 9,
        "mode": "LIVE",
    }

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_connection_secret",
            return_value={
                "venue": "OKX",
                "network": "TESTNET",
                "api_key_enc": "enc-key",
                "api_secret_enc": "enc-secret",
            },
        ),
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order") as reject,
        patch("tradepulse_runtime.execution_engine.engine.db.mark_submitted") as submitted,
        patch("tradepulse_runtime.execution_engine.engine.live_broker.place_market_order") as place,
        patch("tradepulse_runtime.execution_engine.engine.secrets_crypto.open") as decrypt,
    ):
        process_live_order(conn, order)

    reject.assert_called_once_with(conn, 41, "OKX_BROKER_NOT_ENABLED")
    submitted.assert_not_called()
    place.assert_not_called()
    decrypt.assert_not_called()
