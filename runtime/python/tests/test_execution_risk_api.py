"""Unit tests for the internal risk-evaluation API client (risk_api).

All HTTP traffic goes through ``httpx.MockTransport``; no network access.
"""

from __future__ import annotations

import json
from decimal import Decimal
from unittest.mock import patch

import httpx
import pytest

from tradepulse_runtime.execution_engine import risk_api
from tradepulse_runtime.execution_engine.risk_api import RiskApiUnavailable

TOKEN = "test-token-123"

ALLOWED_TRUE = {
    "allowed": True,
    "reducing": False,
    "riskTier": "LOW",
    "equity": "10000",
    "notional": "947.6",
    "margin": "473.8",
    "marginUsagePct": "4.74",
    "exposureMultiple": "0.09",
    "riskPct": None,
    "checks": [],
    "suggestions": [],
}


@pytest.fixture(autouse=True)
def _env_and_client(monkeypatch):
    """Deterministic config; a fresh (never real-network) client per test."""
    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", TOKEN)
    monkeypatch.delenv("TRADEPULSE_RISK_API_BASE_URL", raising=False)
    monkeypatch.delenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", raising=False)
    risk_api.reset_client()
    yield
    risk_api.reset_client()


def _use_transport(monkeypatch, handler) -> None:
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        risk_api,
        "_create_client",
        lambda: httpx.Client(transport=transport, timeout=1.0),
    )
    risk_api.reset_client()


def _capture_handler(response: httpx.Response) -> tuple[dict, object]:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.read().decode("utf-8"))
        return response

    return captured, handler


def _evaluate(**overrides):
    kwargs = {
        "account_id": 12,
        "instrument_id": "BINANCE:SPOT:ETHUSDT",
        "side": "BUY",
        "qty": Decimal("0.5"),
        "price": Decimal("1895.2"),
    }
    kwargs.update(overrides)
    return risk_api.evaluate_order(**kwargs)


def test_evaluate_order_sends_contract_request_and_parses_response(monkeypatch):
    captured, handler = _capture_handler(httpx.Response(200, json=ALLOWED_TRUE))
    _use_transport(monkeypatch, handler)

    result = _evaluate(source="SIGNAL")

    assert result == ALLOWED_TRUE
    assert captured["url"] == "http://127.0.0.1:8080/internal/v1/risk/evaluate"
    assert captured["headers"]["x-internal-token"] == TOKEN
    assert captured["body"] == {
        "accountId": 12,
        "instrumentId": "BINANCE:SPOT:ETHUSDT",
        "side": "BUY",
        "qty": "0.5",
        "price": "1895.2",
        "stop": None,
        "leverage": None,
        "period": None,
        "source": "SIGNAL",
        "clientOrderId": None,
        "strategyId": None,
        "mode": None,
        "interval": None,
    }


def test_evaluate_order_account_id_is_json_integer(monkeypatch):
    captured, handler = _capture_handler(httpx.Response(200, json=ALLOWED_TRUE))
    _use_transport(monkeypatch, handler)

    _evaluate(account_id="99")

    assert captured["body"]["accountId"] == 99
    assert isinstance(captured["body"]["accountId"], int)


def test_evaluate_order_sends_context_fields_when_given(monkeypatch):
    # clientOrderId/strategyId/mode/interval are context fields for the
    # backend's blocked-signal alert dedup and snapshot rendering.
    captured, handler = _capture_handler(httpx.Response(200, json=ALLOWED_TRUE))
    _use_transport(monkeypatch, handler)

    _evaluate(
        client_order_id="sig:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee:2026-08-10T12:00:00Z",
        strategy_id=10,
        mode="paper",
        interval="1h",
    )

    body = captured["body"]
    assert body["clientOrderId"] == (
        "sig:aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee:2026-08-10T12:00:00Z"
    )
    assert body["strategyId"] == 10
    assert isinstance(body["strategyId"], int)  # JSON integer, not a string
    assert body["mode"] == "PAPER"  # normalized to uppercase
    assert body["interval"] == "1h"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (Decimal("0.5"), "0.5"),
        (Decimal("42000"), "42000"),
        (Decimal("1E+2"), "100"),  # never scientific notation
        (Decimal("0.000001"), "0.000001"),
        ("1895.20", "1895.20"),
        (7, "7"),
    ],
)
def test_decimal_str_plain_format(raw, expected):
    assert risk_api.decimal_str(raw) == expected


def test_evaluate_order_qty_price_are_plain_decimal_strings(monkeypatch):
    captured, handler = _capture_handler(httpx.Response(200, json=ALLOWED_TRUE))
    _use_transport(monkeypatch, handler)

    _evaluate(qty=Decimal("1E+2"), price=Decimal("1895.20"))

    assert captured["body"]["qty"] == "100"
    assert captured["body"]["price"] == "1895.20"
    assert "E" not in captured["body"]["qty"]
    assert "E" not in captured["body"]["price"]


def test_evaluate_order_base_url_override(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", "http://risk.internal:9090/")
    captured, handler = _capture_handler(httpx.Response(200, json=ALLOWED_TRUE))
    _use_transport(monkeypatch, handler)

    _evaluate()

    assert captured["url"] == "http://risk.internal:9090/internal/v1/risk/evaluate"


def test_missing_token_raises_without_touching_client(monkeypatch):
    monkeypatch.delenv("TRADEPULSE_INTERNAL_TOKEN", raising=False)
    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", "   ")  # whitespace = unset

    def boom(request):  # must never be reached
        raise AssertionError("HTTP client must not be used without a token")

    _use_transport(monkeypatch, boom)

    with pytest.raises(RiskApiUnavailable) as excinfo:
        _evaluate()

    assert "not configured" in str(excinfo.value)
    assert excinfo.value.not_configured is True


def test_base_url_and_timeout_defaults_and_overrides(monkeypatch):
    assert risk_api.base_url() == "http://127.0.0.1:8080"
    assert risk_api.timeout_sec() == 3.0
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", "http://risk:9090")
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "1.5")
    assert risk_api.base_url() == "http://risk:9090"
    assert risk_api.timeout_sec() == 1.5
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "not-a-number")
    assert risk_api.timeout_sec() == 3.0
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "0")
    assert risk_api.timeout_sec() == 3.0


@pytest.mark.parametrize(
    ("transport_error", "expected_name"),
    [
        (httpx.ConnectError("boom"), "ConnectError"),
        (httpx.ReadTimeout("slow"), "ReadTimeout"),
    ],
    ids=["connect-error", "read-timeout"],
)
def test_transport_errors_map_to_unavailable(
    monkeypatch, transport_error, expected_name
):
    def handler(request: httpx.Request) -> httpx.Response:
        raise transport_error

    _use_transport(monkeypatch, handler)

    with pytest.raises(RiskApiUnavailable) as excinfo:
        _evaluate()

    assert expected_name in str(excinfo.value)
    assert TOKEN not in str(excinfo.value)


@pytest.mark.parametrize("status", [400, 401, 404, 500, 503])
def test_non_200_statuses_map_to_unavailable(monkeypatch, status):
    captured, handler = _capture_handler(
        httpx.Response(status, json={"detail": "nope"})
    )
    _use_transport(monkeypatch, handler)

    with pytest.raises(RiskApiUnavailable) as excinfo:
        _evaluate()

    assert f"HTTP {status}" in str(excinfo.value)
    assert TOKEN not in str(excinfo.value)
    assert "nope" not in str(excinfo.value)  # response bodies stay out of messages


def test_422_refusal_returns_allowed_false_with_message_detail(monkeypatch):
    # 422 is a definitive RISK_LIMIT_BREACH refusal (e.g. non-positive equity),
    # not a service fault: it must come back as a normal allowed=false verdict
    # whose failing check carries the refusal message.
    _use_transport(
        monkeypatch,
        lambda request: httpx.Response(
            422,
            json={"code": "RISK_LIMIT_BREACH", "message": "account equity not positive"},
        ),
    )

    result = _evaluate()

    assert result["allowed"] is False
    assert result["suggestions"] == []
    assert result["checks"] == [
        {
            "code": "RISK_LIMIT_BREACH",
            "pass": False,
            "blocking": True,
            "detail": "account equity not positive",
        }
    ]


@pytest.mark.parametrize(
    ("body", "label"),
    [
        (b"<html>oops</html>", "non-json-body"),
        ({"code": "RISK_LIMIT_BREACH"}, "json-without-message"),
        ({"code": "RISK_LIMIT_BREACH", "message": "   "}, "blank-message"),
    ],
    ids=["non-json", "no-message", "blank-message"],
)
def test_422_without_usable_message_falls_back_to_http_422(
    monkeypatch, body, label
):
    if isinstance(body, dict):
        response = httpx.Response(422, json=body)
    else:
        response = httpx.Response(422, content=body)
    _use_transport(monkeypatch, lambda request, resp=response: resp)

    result = _evaluate()

    assert result["allowed"] is False
    assert result["checks"] == [
        {
            "code": "RISK_LIMIT_BREACH",
            "pass": False,
            "blocking": True,
            "detail": "HTTP 422",
        }
    ]


def test_invalid_json_body_maps_to_unavailable(monkeypatch):
    _use_transport(
        monkeypatch, lambda request: httpx.Response(200, content=b"<html>oops</html>")
    )

    with pytest.raises(RiskApiUnavailable) as excinfo:
        _evaluate()

    assert "invalid JSON" in str(excinfo.value)


def test_missing_allowed_field_maps_to_unavailable(monkeypatch):
    _use_transport(monkeypatch, lambda request: httpx.Response(200, json={"nope": 1}))

    with pytest.raises(RiskApiUnavailable) as excinfo:
        _evaluate()

    assert "allowed" in str(excinfo.value)


def test_non_boolean_allowed_maps_to_unavailable(monkeypatch):
    _use_transport(
        monkeypatch, lambda request: httpx.Response(200, json={"allowed": "yes"})
    )

    with pytest.raises(RiskApiUnavailable):
        _evaluate()


def test_invalid_qty_value_maps_to_unavailable(monkeypatch):
    _use_transport(monkeypatch, lambda request: httpx.Response(200, json=ALLOWED_TRUE))

    with pytest.raises(RiskApiUnavailable) as excinfo:
        _evaluate(qty=object())

    assert "invalid request value" in str(excinfo.value)


def test_client_reused_across_calls(monkeypatch):
    captured, handler = _capture_handler(httpx.Response(200, json=ALLOWED_TRUE))
    _use_transport(monkeypatch, handler)

    with patch.object(risk_api, "_create_client", wraps=risk_api._create_client) as spy:
        _evaluate()
        _evaluate()

    assert spy.call_count == 1  # second call reused the lazily created client
    assert captured["body"]["accountId"] == 12
