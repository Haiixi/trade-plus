"""Java 内部真实执行准入接口客户端（fail-closed）单元测试。"""

from __future__ import annotations

import pytest

from support.fakes import FakeAdmissionServer, DEFAULT_TOKEN
from tradepulse_runtime.execution_engine import admission_api


@pytest.fixture()
def admission_server():
    srv = FakeAdmissionServer(token=DEFAULT_TOKEN).start()
    try:
        yield srv
    finally:
        srv.shutdown()


def _env(monkeypatch, server, token=DEFAULT_TOKEN):
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", server.base_url)
    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", token)
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "1")


def test_evaluate_order_allowed_sends_order_id_and_token(monkeypatch, admission_server):
    _env(monkeypatch, admission_server)
    verdict = admission_api.evaluate_order(123)
    assert verdict.allowed is True
    assert verdict.blocking_code() == "REAL_SUBMIT_ARMED"
    assert verdict.snapshot is not None and verdict.snapshot["instId"] == "BTC-USDT-SWAP"
    seen = admission_server.requests_seen[-1]
    assert seen == {
        "path": "/internal/v1/execution/admission",
        "orderId": 123,
        "hasToken": True,
    }


def test_evaluate_order_denied_returns_blocking_code(monkeypatch, admission_server):
    _env(monkeypatch, admission_server)
    admission_server.deny(77, code="D3_TRADE_OCCUPIED", message_zh="同合约已有其它交易占用")
    verdict = admission_api.evaluate_order(77)
    assert verdict.allowed is False
    assert verdict.blocking_code() == "D3_TRADE_OCCUPIED"
    assert verdict.checks[0]["messageZh"] == "同合约已有其它交易占用"


def test_evaluate_order_missing_token_is_fail_closed(monkeypatch, admission_server):
    _env(monkeypatch, admission_server, token="")
    verdict = admission_api.evaluate_order(1)
    assert verdict.allowed is False
    assert verdict.checks[0]["code"] == "ADMISSION_UNAVAILABLE"
    assert verdict.checks[0]["passed"] is False
    assert verdict.blocking_code() == "ADMISSION_UNAVAILABLE"
    assert admission_server.requests_seen == []


@pytest.mark.parametrize(
    "status,body,allowed_field",
    [
        (500, b"internal error", None),
        (404, b'{"code":"NOT_FOUND"}', None),
        (200, b"not json", None),
        (200, b'{"checks":[]}', None),
        (200, b'{"allowed":"yes","checks":[]}', None),
    ],
)
def test_evaluate_order_http_or_payload_failure_is_unavailable(
    monkeypatch, admission_server, status, body, allowed_field
):
    _env(monkeypatch, admission_server)
    admission_server.set_raw_error(42, status, body)
    verdict = admission_api.evaluate_order(42)
    assert verdict.allowed is False
    assert verdict.blocking_code() == "ADMISSION_UNAVAILABLE"


def test_evaluate_order_transport_failure_is_unavailable(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", DEFAULT_TOKEN)
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "0.2")
    verdict = admission_api.evaluate_order(1)
    assert verdict.allowed is False
    assert verdict.blocking_code() == "ADMISSION_UNAVAILABLE"


def test_blocking_code_fallbacks():
    assert admission_api.AdmissionVerdict(False, []).blocking_code() == "ADMISSION_UNAVAILABLE"
    assert admission_api.AdmissionVerdict(False, [{"code": "X", "passed": True}]).blocking_code() == "X"
    assert (
        admission_api.AdmissionVerdict(
            False,
            [
                {"code": "PASSED", "passed": True},
                {"code": "FAILED", "passed": False},
            ],
        ).blocking_code()
        == "FAILED"
    )
