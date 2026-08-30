"""Binance listenKey user stream: parse, REST, and event mapping (no real network)."""

from decimal import Decimal
from unittest.mock import MagicMock, patch

import httpx
import pytest

from tradepulse_runtime.execution_engine.live_broker import LiveBrokerError, MarketFill
from tradepulse_runtime.execution_engine.reconcile import venue_decision
from tradepulse_runtime.execution_engine.user_stream import (
    USER_DATA_STREAM_PATH,
    binance_ws_url,
    create_listen_key,
    handle_user_stream_event,
    keepalive_listen_key,
    maybe_start_user_stream_thread,
    parse_execution_report,
    user_stream_enabled,
)


def _report(**overrides):
    payload = {
        "e": "executionReport",
        "E": 1499405658658,
        "s": "BTCUSDT",
        "S": "BUY",
        "i": 4293153,
        "X": "FILLED",
        "x": "TRADE",
        "z": "0.01",
        "Z": "1000.00",
        "L": "100000.00",
        "l": "0.01",
    }
    payload.update(overrides)
    return payload


def test_user_stream_disabled_by_default(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_BINANCE_USER_STREAM", raising=False)
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    assert user_stream_enabled() is False


def test_user_stream_follows_live_when_unset(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_BINANCE_USER_STREAM", raising=False)
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    assert user_stream_enabled() is True


def test_user_stream_explicit_off(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    monkeypatch.setenv("TRADEPULSE_BINANCE_USER_STREAM", "0")
    assert user_stream_enabled() is False


def test_user_stream_enabled_flag(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_BINANCE_USER_STREAM", "1")
    assert user_stream_enabled() is True


def test_maybe_start_thread_noop_when_flag_off(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_BINANCE_USER_STREAM", "0")
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    assert maybe_start_user_stream_thread() is None


def test_maybe_start_thread_noop_when_live_trading_off(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_BINANCE_USER_STREAM", "1")
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    assert maybe_start_user_stream_thread() is None


def test_parse_execution_report_filled():
    event = parse_execution_report(_report())
    assert event is not None
    assert event.venue_order_id == "4293153"
    assert event.status == "FILLED"
    assert event.fill is not None
    assert event.fill.venue_order_id == "4293153"
    assert event.fill.fill_qty == Decimal("0.01")
    assert event.fill.fill_price == Decimal("100000")
    assert venue_decision(event.status) == "fill"


def test_parse_execution_report_canceled_has_no_fill():
    event = parse_execution_report(_report(X="CANCELED", z="0", Z="0"))
    assert event is not None
    assert event.status == "CANCELED"
    assert event.fill is None
    assert venue_decision(event.status) == "reject"


def test_parse_execution_report_rejected_and_expired():
    assert venue_decision(parse_execution_report(_report(X="REJECTED")).status) == "reject"
    assert venue_decision(parse_execution_report(_report(X="EXPIRED")).status) == "reject"


def test_parse_execution_report_new_is_pending():
    event = parse_execution_report(_report(X="NEW", z="0", Z="0"))
    assert event is not None
    assert venue_decision(event.status) == "pending"
    assert event.fill is None


def test_parse_execution_report_ignores_other_events():
    assert parse_execution_report({"e": "outboundAccountPosition"}) is None
    assert parse_execution_report({"e": "listenKeyExpired"}) is None
    assert parse_execution_report({"foo": "bar"}) is None
    assert parse_execution_report("not-a-dict") is None


def test_binance_ws_url_testnet_and_override(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_BINANCE_WS_BASE", raising=False)
    assert (
        binance_ws_url("abc", "TESTNET")
        == "wss://stream.testnet.binance.vision/ws/abc"
    )
    monkeypatch.setenv("TRADEPULSE_BINANCE_WS_BASE", "wss://example.test/")
    assert binance_ws_url("abc", "TESTNET") == "wss://example.test/ws/abc"


def test_binance_ws_url_mainnet_gated(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_BINANCE_WS_BASE", raising=False)
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    with pytest.raises(LiveBrokerError, match="MAINNET_NOT_ALLOWED"):
        binance_ws_url("abc", "MAINNET")
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", "1")
    assert binance_ws_url("abc", "MAINNET") == "wss://stream.binance.com:9443/ws/abc"


def test_create_listen_key_posts_user_data_stream(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://testnet.binance.vision/api/v3/userDataStream"
        assert request.headers["X-MBX-APIKEY"] == "k"
        return httpx.Response(200, json={"listenKey": "pqia91"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert create_listen_key(api_key="k", network="TESTNET", client=client) == "pqia91"


def test_create_listen_key_skips_network_when_live_off(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="LIVE_TRADING_DISABLED"):
        create_listen_key(api_key="k", network="TESTNET", client=client)
    client.request.assert_not_called()


def test_create_listen_key_mainnet_blocked(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    client = MagicMock()
    with pytest.raises(LiveBrokerError, match="MAINNET_NOT_ALLOWED"):
        create_listen_key(api_key="k", network="MAINNET", client=client)
    client.request.assert_not_called()


def test_keepalive_listen_key_puts(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PUT"
        assert request.url.path == USER_DATA_STREAM_PATH
        assert dict(request.url.params)["listenKey"] == "pqia91"
        assert request.headers["X-MBX-APIKEY"] == "k"
        return httpx.Response(200, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    keepalive_listen_key(
        api_key="k", listen_key="pqia91", network="TESTNET", client=client
    )


def _submitted_order(**overrides):
    row = {
        "id": 11,
        "account_id": 3,
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "side": "BUY",
        "quantity": "0.01",
        "connection_id": 9,
        "venue_order_id": "4293153",
        "strategy_id": None,
        "instrument_asset_class": "CRYPTO",
        "account_asset_class": "CRYPTO",
        "venue": "BINANCE",
    }
    row.update(overrides)
    return row


def test_handle_filled_applies_live_fill():
    conn = MagicMock()
    fill = MarketFill("4293153", Decimal("0.01"), Decimal("100000"))
    with (
        patch(
            "tradepulse_runtime.execution_engine.user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=_submitted_order(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.user_stream.apply_venue_decision",
            return_value=True,
        ) as applied,
    ):
        assert handle_user_stream_event(conn, _report()) is True
    applied.assert_called_once()
    args, kwargs = applied.call_args
    assert args[0] is conn
    assert args[1]["id"] == 11
    assert args[2] == "FILLED"
    assert args[3] == fill
    assert kwargs["venue"] == "BINANCE"


def test_handle_canceled_maps_to_reject_decision():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=_submitted_order(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.user_stream.apply_venue_decision",
            return_value=True,
        ) as applied,
    ):
        assert handle_user_stream_event(conn, _report(X="CANCELED", z="0", Z="0")) is True
    assert applied.call_args.args[2] == "CANCELED"
    assert applied.call_args.args[3] is None


def test_handle_unknown_venue_order_id_skips():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=None,
        ),
        patch(
            "tradepulse_runtime.execution_engine.user_stream.apply_venue_decision"
        ) as applied,
    ):
        assert handle_user_stream_event(conn, _report()) is False
    applied.assert_not_called()


def test_handle_non_report_skips():
    conn = MagicMock()
    with patch(
        "tradepulse_runtime.execution_engine.user_stream.apply_venue_decision"
    ) as applied:
        assert handle_user_stream_event(conn, {"e": "outboundAccountPosition"}) is False
    applied.assert_not_called()


def test_handle_new_status_still_calls_decision_pending():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=_submitted_order(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.user_stream.apply_venue_decision",
            return_value=False,
        ) as applied,
    ):
        assert handle_user_stream_event(conn, _report(X="NEW", z="0", Z="0")) is False
    applied.assert_called_once()
    assert applied.call_args.args[2] == "NEW"


def test_handle_filled_reuses_reconcile_fill_path():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=_submitted_order(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.apply_live_fill"
        ) as filled,
        patch("tradepulse_runtime.execution_engine.reconcile.db.reject_order") as rejected,
    ):
        assert handle_user_stream_event(conn, _report()) is True
    filled.assert_called_once()
    assert filled.call_args.args[2] == MarketFill(
        "4293153", Decimal("0.01"), Decimal("100000")
    )
    rejected.assert_not_called()


def test_handle_canceled_reuses_reconcile_reject_path():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=_submitted_order(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.reconcile.apply_live_fill"
        ) as filled,
        patch("tradepulse_runtime.execution_engine.reconcile.db.reject_order") as rejected,
    ):
        assert handle_user_stream_event(conn, _report(X="CANCELED", z="0", Z="0")) is True
    filled.assert_not_called()
    rejected.assert_called_once()
    assert rejected.call_args.args[1] == 11
    assert "CANCELED" in rejected.call_args.args[2]
