"""OKX private WS: login sign, order-push parse, and event mapping (no real network)."""

import base64
import hashlib
import hmac
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from tradepulse_runtime.execution_engine.live_broker import LiveBrokerError, MarketFill
from tradepulse_runtime.execution_engine.reconcile import venue_decision
from tradepulse_runtime.execution_engine.okx_user_stream import (
    handle_okx_user_stream_event,
    maybe_start_okx_user_stream_thread,
    okx_login_payload,
    okx_private_ws_enabled,
    okx_ws_url,
    parse_okx_order_push,
)


def _order_row(**overrides):
    row = {
        "instType": "SPOT",
        "instId": "BTC-USDT",
        "ordId": "312269865356374016",
        "state": "filled",
        "accFillSz": "0.001",
        "avgPx": "39412.9",
        "sz": "0.001",
        "side": "buy",
        "ordType": "market",
    }
    row.update(overrides)
    return row


def _orders_push(*rows, **arg_overrides):
    arg = {"channel": "orders", "instType": "SPOT", "uid": "1"}
    arg.update(arg_overrides)
    return {"arg": arg, "data": list(rows)}


def test_okx_private_ws_disabled_by_default(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_OKX_PRIVATE_WS", raising=False)
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    assert okx_private_ws_enabled() is False


def test_okx_private_ws_follows_live(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_OKX_PRIVATE_WS", raising=False)
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    assert okx_private_ws_enabled() is True


def test_okx_private_ws_explicit_off(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    monkeypatch.setenv("TRADEPULSE_OKX_PRIVATE_WS", "0")
    assert okx_private_ws_enabled() is False


def test_okx_private_ws_enabled_flag(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_OKX_PRIVATE_WS", "1")
    assert okx_private_ws_enabled() is True


def test_maybe_start_thread_noop_when_flag_off(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_OKX_PRIVATE_WS", "0")
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "1")
    assert maybe_start_okx_user_stream_thread() is None


def test_maybe_start_thread_noop_when_live_trading_off(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_OKX_PRIVATE_WS", "1")
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    assert maybe_start_okx_user_stream_thread() is None


def test_okx_login_payload_signs_get_users_self_verify():
    timestamp = "1538054050"
    secret = "secretKey"
    expected_sign = base64.b64encode(
        hmac.new(
            secret.encode("utf-8"),
            f"{timestamp}GET/users/self/verify".encode("utf-8"),
            hashlib.sha256,
        ).digest()
    ).decode("ascii")

    payload = okx_login_payload(
        api_key="key",
        api_secret=secret,
        passphrase="pass",
        timestamp=timestamp,
    )
    assert payload == {
        "op": "login",
        "args": [
            {
                "apiKey": "key",
                "passphrase": "pass",
                "timestamp": timestamp,
                "sign": expected_sign,
            }
        ],
    }


def test_parse_okx_order_push_filled():
    events = parse_okx_order_push(_orders_push(_order_row()))
    assert len(events) == 1
    event = events[0]
    assert event.venue_order_id == "312269865356374016"
    assert event.status == "FILLED"
    assert event.fill == MarketFill(
        "312269865356374016", Decimal("0.001"), Decimal("39412.9")
    )
    assert venue_decision(event.status) == "fill"


def test_parse_okx_order_push_canceled_is_reject():
    events = parse_okx_order_push(
        _orders_push(_order_row(state="canceled", accFillSz="0", avgPx="0"))
    )
    assert len(events) == 1
    assert events[0].status == "CANCELED"
    assert events[0].fill is None
    assert venue_decision(events[0].status) == "reject"


def test_parse_okx_order_push_rejected_is_reject():
    events = parse_okx_order_push(
        _orders_push(_order_row(state="rejected", accFillSz="0", avgPx="0"))
    )
    assert len(events) == 1
    assert events[0].status == "REJECTED"
    assert venue_decision(events[0].status) == "reject"


def test_parse_okx_order_push_ignores_login_and_other_channels():
    assert parse_okx_order_push({"event": "login", "code": "0", "msg": ""}) == []
    assert parse_okx_order_push(
        {"event": "subscribe", "arg": {"channel": "orders", "instType": "SPOT"}}
    ) == []
    assert parse_okx_order_push(
        {"arg": {"channel": "account"}, "data": [_order_row()]}
    ) == []
    assert parse_okx_order_push("not-a-dict") == []


def test_okx_ws_url_default_and_override(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_OKX_WS_URL", raising=False)
    assert okx_ws_url("OKX_DEMO", "TESTNET") == "wss://ws.okx.com:8443/ws/v5/private"
    assert okx_ws_url("OKX", "TESTNET") == "wss://ws.okx.com:8443/ws/v5/private"
    monkeypatch.setenv("TRADEPULSE_OKX_WS_URL", "wss://example.test/ws")
    assert okx_ws_url("OKX", "MAINNET") == "wss://example.test/ws"


def test_okx_ws_url_mainnet_gated_for_okx_not_demo(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_OKX_WS_URL", raising=False)
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    with pytest.raises(LiveBrokerError, match="MAINNET_NOT_ALLOWED"):
        okx_ws_url("OKX", "MAINNET")
    assert okx_ws_url("OKX_DEMO", "MAINNET") == "wss://ws.okx.com:8443/ws/v5/private"
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", "1")
    assert okx_ws_url("OKX", "MAINNET") == "wss://ws.okx.com:8443/ws/v5/private"


def _submitted_order(**overrides):
    row = {
        "id": 22,
        "account_id": 3,
        "instrument_id": "OKX:SPOT:BTC-USDT",
        "side": "BUY",
        "quantity": "0.001",
        "connection_id": 8,
        "venue_order_id": "312269865356374016",
        "strategy_id": None,
        "instrument_asset_class": "CRYPTO",
        "account_asset_class": "CRYPTO",
        "venue": "OKX",
    }
    row.update(overrides)
    return row


def test_handle_filled_applies_live_fill():
    conn = MagicMock()
    fill = MarketFill("312269865356374016", Decimal("0.001"), Decimal("39412.9"))
    with (
        patch(
            "tradepulse_runtime.execution_engine.okx_user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=_submitted_order(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.okx_user_stream.apply_venue_decision",
            return_value=True,
        ) as applied,
    ):
        assert handle_okx_user_stream_event(conn, _orders_push(_order_row())) is True
    applied.assert_called_once()
    args, kwargs = applied.call_args
    assert args[0] is conn
    assert args[1]["id"] == 22
    assert args[2] == "FILLED"
    assert args[3] == fill
    assert kwargs["venue"] == "OKX"


def test_handle_canceled_maps_to_reject_decision():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.okx_user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=_submitted_order(),
        ),
        patch(
            "tradepulse_runtime.execution_engine.okx_user_stream.apply_venue_decision",
            return_value=True,
        ) as applied,
    ):
        assert (
            handle_okx_user_stream_event(
                conn, _orders_push(_order_row(state="canceled", accFillSz="0", avgPx="0"))
            )
            is True
        )
    assert applied.call_args.args[2] == "CANCELED"
    assert applied.call_args.args[3] is None


def test_handle_unknown_venue_order_id_skips():
    conn = MagicMock()
    with (
        patch(
            "tradepulse_runtime.execution_engine.okx_user_stream.db.find_submitted_live_order_by_venue_order_id",
            return_value=None,
        ),
        patch(
            "tradepulse_runtime.execution_engine.okx_user_stream.apply_venue_decision"
        ) as applied,
    ):
        assert handle_okx_user_stream_event(conn, _orders_push(_order_row())) is False
    applied.assert_not_called()


def test_handle_login_ack_skips():
    conn = MagicMock()
    with patch(
        "tradepulse_runtime.execution_engine.okx_user_stream.apply_venue_decision"
    ) as applied:
        assert handle_okx_user_stream_event(conn, {"event": "login", "code": "0"}) is False
    applied.assert_not_called()
