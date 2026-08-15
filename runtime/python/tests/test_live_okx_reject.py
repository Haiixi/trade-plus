"""LIVE engine OKX path: decrypt passphrase, place, set venue OKX."""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from tradepulse_runtime.execution_engine.engine import process_live_order
from tradepulse_runtime.execution_engine.live_broker import MarketFill


def _okx_order():
    return {
        "id": 41,
        "account_id": 7,
        "instrument_id": "OKX:SPOT:BTC-USDT",
        "side": "BUY",
        "quantity": Decimal("0.001"),
        "connection_id": 9,
        "mode": "LIVE",
        "instrument_asset_class": "CRYPTO",
        "account_asset_class": "CRYPTO",
    }


def _okx_secret(**overrides):
    row = {
        "venue": "OKX",
        "network": "TESTNET",
        "api_key_enc": "enc-key",
        "api_secret_enc": "enc-secret",
        "passphrase_enc": "enc-pass",
    }
    row.update(overrides)
    return row


def test_process_live_order_places_okx_and_sets_venue(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    conn = MagicMock()
    fill = MarketFill("okx-99", Decimal("0.001"), Decimal("50000"))

    def decrypt(value: str) -> str:
        return {"enc-key": "k", "enc-secret": "s", "enc-pass": "phrase"}[value]

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_connection_secret",
            return_value=_okx_secret(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.engine.db.mark_submitted",
            return_value=True,
        ),
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order") as reject,
        patch("tradepulse_runtime.execution_engine.engine.db.set_venue_order_id") as set_vid,
        patch(
            "tradepulse_runtime.execution_engine.engine.live_broker.place_market_order",
            return_value=fill,
        ) as place,
        patch(
            "tradepulse_runtime.execution_engine.engine.secrets_crypto.open",
            side_effect=decrypt,
        ),
        patch("tradepulse_runtime.execution_engine.engine.apply_live_fill") as applied,
    ):
        process_live_order(conn, _okx_order())

    reject.assert_not_called()
    place.assert_called_once()
    assert place.call_args.kwargs["passphrase"] == "phrase"
    assert place.call_args.kwargs["venue"] == "OKX"
    set_vid.assert_called_once_with(conn, 41, "okx-99", "OKX")
    applied.assert_called_once()
    assert applied.call_args.kwargs.get("venue") == "OKX" or applied.call_args.args[-1] == "OKX"


def test_process_live_order_rejects_okx_without_passphrase(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    conn = MagicMock()

    with (
        patch(
            "tradepulse_runtime.execution_engine.engine.db.load_connection_secret",
            return_value=_okx_secret(passphrase_enc=None),
        ),
        patch("tradepulse_runtime.execution_engine.engine.db.reject_order") as reject,
        patch("tradepulse_runtime.execution_engine.engine.db.mark_submitted") as submitted,
        patch("tradepulse_runtime.execution_engine.engine.live_broker.place_market_order") as place,
        patch("tradepulse_runtime.execution_engine.engine.secrets_crypto.open") as decrypt,
    ):
        process_live_order(conn, _okx_order())

    reject.assert_called_once_with(conn, 41, "OKX_PASSPHRASE_MISSING")
    submitted.assert_not_called()
    place.assert_not_called()
    decrypt.assert_not_called()
