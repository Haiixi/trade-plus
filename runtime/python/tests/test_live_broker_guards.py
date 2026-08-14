"""LIVE broker guards: no network on MAINNET / missing gate."""

from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from tradepulse_runtime.execution_engine.live_broker import (
    LiveBrokerError,
    parse_binance_spot_symbol,
    parse_fill,
    place_market_order,
)


def _place(**overrides):
    kwargs = {
        "venue": "BINANCE",
        "network": "TESTNET",
        "api_key": "k",
        "api_secret": "s",
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "side": "BUY",
        "quantity": Decimal("0.001"),
        "client": MagicMock(),
    }
    kwargs.update(overrides)
    return place_market_order(**kwargs)


def test_rejects_when_live_trading_off(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="LIVE_TRADING_DISABLED"):
        _place(client=client)
    client.post.assert_not_called()


def test_rejects_mainnet_unless_allowed(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="MAINNET_NOT_ALLOWED"):
        _place(network="MAINNET", client=client)
    client.post.assert_not_called()


def test_rejects_non_binance_venue(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="UNSUPPORTED_VENUE"):
        _place(venue="OKX", client=client)
    client.post.assert_not_called()


def test_parse_binance_spot_symbol():
    assert parse_binance_spot_symbol("BINANCE:SPOT:BTCUSDT") == "BTCUSDT"
    assert parse_binance_spot_symbol("BINANCE:SPOT:BTC-USDT") == "BTCUSDT"
    with pytest.raises(LiveBrokerError):
        parse_binance_spot_symbol("OKX:SPOT:BTCUSDT")
    with pytest.raises(LiveBrokerError):
        parse_binance_spot_symbol("BINANCE:SWAP:BTCUSDT")


def test_parse_fill_from_fills_array():
    fill = parse_fill(
        {
            "orderId": 28,
            "fills": [
                {"price": "100", "qty": "0.4"},
                {"price": "200", "qty": "0.6"},
            ],
        }
    )
    assert fill.venue_order_id == "28"
    assert fill.fill_qty == Decimal("1.0")
    assert fill.fill_price == Decimal("160")


def test_parse_fill_from_cumulative_quote():
    fill = parse_fill(
        {
            "orderId": 9,
            "executedQty": "2",
            "cummulativeQuoteQty": "200",
            "fills": [],
        }
    )
    assert fill.fill_qty == Decimal("2")
    assert fill.fill_price == Decimal("100")
