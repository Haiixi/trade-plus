"""LIVE broker guards: no network on MAINNET / missing gate."""

from decimal import Decimal
from unittest.mock import MagicMock

import pytest

import httpx

from tradepulse_runtime.execution_engine.live_broker import (
    LiveBrokerError,
    parse_binance_spot_symbol,
    parse_fill,
    parse_order_query,
    place_market_order,
    query_order,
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


def test_okx_mainnet_gate_does_not_touch_network(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="MAINNET_NOT_ALLOWED"):
        _place(
            venue="OKX",
            network="MAINNET",
            passphrase="p",
            instrument_id="OKX:SPOT:BTC-USDT",
            client=client,
        )
    client.request.assert_not_called()
    client.post.assert_not_called()


def test_okx_demo_disabled_does_not_touch_network(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="LIVE_TRADING_DISABLED"):
        _place(
            venue="OKX_DEMO",
            passphrase="p",
            instrument_id="OKX:SPOT:BTC-USDT",
            client=client,
        )
    client.request.assert_not_called()
    client.post.assert_not_called()


def test_query_order_okx_disabled_does_not_touch_network(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="LIVE_TRADING_DISABLED"):
        query_order(
            venue="OKX",
            network="TESTNET",
            api_key="k",
            api_secret="s",
            passphrase="p",
            instrument_id="OKX:SPOT:BTC-USDT",
            venue_order_id="28",
            client=client,
        )
    client.request.assert_not_called()
    client.get.assert_not_called()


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


def test_parse_order_query_filled_uses_cumulative():
    queried = parse_order_query(
        {
            "orderId": 28,
            "status": "FILLED",
            "executedQty": "0.5",
            "cummulativeQuoteQty": "50",
        }
    )
    assert queried.status == "FILLED"
    assert queried.fill is not None
    assert queried.fill.venue_order_id == "28"
    assert queried.fill.fill_qty == Decimal("0.5")
    assert queried.fill.fill_price == Decimal("100")


def test_parse_order_query_canceled_has_no_fill():
    queried = parse_order_query({"orderId": 7, "status": "CANCELED"})
    assert queried.status == "CANCELED"
    assert queried.fill is None


def test_query_order_disabled_does_not_touch_network(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="LIVE_TRADING_DISABLED"):
        query_order(
            venue="BINANCE",
            network="TESTNET",
            api_key="k",
            api_secret="s",
            instrument_id="BINANCE:SPOT:BTCUSDT",
            venue_order_id="28",
            client=client,
        )
    client.get.assert_not_called()


def test_query_order_rejects_mainnet_unless_allowed(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="MAINNET_NOT_ALLOWED"):
        query_order(
            venue="BINANCE",
            network="MAINNET",
            api_key="k",
            api_secret="s",
            instrument_id="BINANCE:SPOT:BTCUSDT",
            venue_order_id="28",
            client=client,
        )
    client.get.assert_not_called()


def test_query_order_get_hmac_no_real_network(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url).startswith("https://testnet.binance.vision/api/v3/order")
        assert request.headers["X-MBX-APIKEY"] == "k"
        params = dict(request.url.params)
        assert params["symbol"] == "BTCUSDT"
        assert params["orderId"] == "28"
        assert "timestamp" in params
        assert "signature" in params
        return httpx.Response(
            200,
            json={
                "orderId": 28,
                "status": "FILLED",
                "executedQty": "1",
                "cummulativeQuoteQty": "100",
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    queried = query_order(
        venue="BINANCE",
        network="TESTNET",
        api_key="k",
        api_secret="s",
        instrument_id="BINANCE:SPOT:BTCUSDT",
        venue_order_id="28",
        client=client,
    )
    assert queried.status == "FILLED"
    assert queried.fill is not None
    assert queried.fill.fill_qty == Decimal("1")
    assert queried.fill.fill_price == Decimal("100")
