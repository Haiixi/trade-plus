"""OKX DEMO/TESTNET MARKET place + query (mocked httpx)."""

from decimal import Decimal
from unittest.mock import MagicMock

import httpx
import pytest

from tradepulse_runtime.execution_engine.live_broker import (
    LiveBrokerError,
    okx_sign,
    parse_okx_spot_symbol,
    place_market_order,
    query_order,
)


def _place_okx(**overrides):
    kwargs = {
        "venue": "OKX_DEMO",
        "network": "TESTNET",
        "api_key": "k",
        "api_secret": "s",
        "passphrase": "p",
        "instrument_id": "OKX:SPOT:BTC-USDT",
        "side": "BUY",
        "quantity": Decimal("0.001"),
        "client": MagicMock(),
    }
    kwargs.update(overrides)
    return place_market_order(**kwargs)


def test_okx_sign_matches_java_vector():
    assert (
        okx_sign(
            "2020-12-08T09:08:57.715Z",
            "GET",
            "/api/v5/account/balance",
            "",
            "secretKey",
        )
        == "7LUfwTZVITlRERwHAoltpL5+YJn3IpYhdbNotYSCpdw="
    )


def test_parse_okx_spot_symbol_keeps_hyphen():
    assert parse_okx_spot_symbol("OKX:SPOT:BTC-USDT") == "BTC-USDT"
    with pytest.raises(LiveBrokerError, match="UNSUPPORTED_INSTRUMENT"):
        parse_okx_spot_symbol("BINANCE:SPOT:BTCUSDT")
    with pytest.raises(LiveBrokerError, match="UNSUPPORTED_INSTRUMENT"):
        parse_okx_spot_symbol("OKX:SWAP:BTC-USDT")


def test_place_okx_missing_passphrase_does_not_touch_network(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="OKX_PASSPHRASE_MISSING"):
        _place_okx(passphrase="", client=client)
    client.request.assert_not_called()
    client.post.assert_not_called()


def test_place_okx_mainnet_not_allowed_does_not_touch_network(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="MAINNET_NOT_ALLOWED"):
        _place_okx(venue="OKX", network="MAINNET", client=client)
    client.request.assert_not_called()
    client.post.assert_not_called()


def test_place_okx_disabled_does_not_touch_network(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="LIVE_TRADING_DISABLED"):
        _place_okx(client=client)
    client.request.assert_not_called()
    client.post.assert_not_called()


def test_place_okx_demo_parses_fill_and_sends_simulated_header(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://www.okx.com/api/v5/trade/order"
        assert request.headers["OK-ACCESS-KEY"] == "k"
        assert request.headers["OK-ACCESS-PASSPHRASE"] == "p"
        assert request.headers["OK-ACCESS-TIMESTAMP"]
        assert request.headers["OK-ACCESS-SIGN"]
        assert request.headers["x-simulated-trading"] == "1"
        body = request.content.decode("utf-8")
        assert '"instId":"BTC-USDT"' in body
        assert '"tdMode":"cash"' in body
        assert '"side":"buy"' in body
        assert '"ordType":"market"' in body
        assert '"sz":"0.001"' in body
        assert '"tgtCcy":"base_ccy"' in body
        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": [
                    {
                        "ordId": "okx-99",
                        "avgPx": "50000",
                        "accFillSz": "0.001",
                        "sCode": "0",
                    }
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fill = _place_okx(client=client)
    assert fill.venue_order_id == "okx-99"
    assert fill.fill_qty == Decimal("0.001")
    assert fill.fill_price == Decimal("50000")


def test_place_okx_testnet_sends_simulated_header(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-simulated-trading"] == "1"
        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": [{"ordId": "1", "avgPx": "1", "accFillSz": "0.001", "sCode": "0"}],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fill = _place_okx(venue="OKX", network="TESTNET", client=client)
    assert fill.venue_order_id == "1"


def test_query_okx_filled(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url).startswith("https://www.okx.com/api/v5/trade/order")
        params = dict(request.url.params)
        assert params["instId"] == "BTC-USDT"
        assert params["ordId"] == "okx-99"
        assert request.headers["x-simulated-trading"] == "1"
        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": [
                    {
                        "ordId": "okx-99",
                        "state": "filled",
                        "avgPx": "42000",
                        "accFillSz": "0.002",
                    }
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    queried = query_order(
        venue="OKX_DEMO",
        network="TESTNET",
        api_key="k",
        api_secret="s",
        passphrase="p",
        instrument_id="OKX:SPOT:BTC-USDT",
        venue_order_id="okx-99",
        client=client,
    )
    assert queried.status == "FILLED"
    assert queried.fill is not None
    assert queried.fill.venue_order_id == "okx-99"
    assert queried.fill.fill_qty == Decimal("0.002")
    assert queried.fill.fill_price == Decimal("42000")
