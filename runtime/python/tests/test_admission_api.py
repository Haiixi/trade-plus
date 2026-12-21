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
    assert verdict.authorization is not None
    assert verdict.authorization.token == "A" * 32
    assert isinstance(verdict.authorization.gate, dict)
    seen = admission_server.requests_seen[-1]
    assert seen == {
        "path": "/internal/v1/execution/admission",
        "orderId": 123,
        "hasToken": True,
    }


def test_evaluate_order_parses_authorization_token_expiry_and_gate(
    monkeypatch, admission_server
):
    _env(monkeypatch, admission_server)
    admission_server.set_response(
        321,
        {
            "allowed": True,
            "checks": [{"code": "REAL_SUBMIT_ARMED", "passed": True}],
            "snapshot": {"instId": "ETH-USDT-SWAP"},
            "authorization": {
                "token": "B" * 32,
                "expiresAt": "2026-12-21T12:00:30Z",
                "gate": {
                    "version": 1,
                    "task": {"enabled": True, "updatedAtMicros": 123456},
                    "riskState": {
                        "killTriggeredAtMicros": None,
                        "cooldownUntilMicros": None,
                        "updatedAtMicros": 123456,
                    },
                },
            },
        },
    )
    verdict = admission_api.evaluate_order(321)
    assert verdict.allowed is True
    assert verdict.authorization is not None
    assert verdict.authorization.token == "B" * 32
    assert verdict.authorization.expires_at == "2026-12-21T12:00:30Z"
    assert verdict.authorization.gate["version"] == 1
    assert verdict.authorization.gate["task"]["enabled"] is True


@pytest.mark.parametrize(
    "authorization",
    [
        None,
        {},
        {"token": ""},
        {"token": "   "},
        {"token": 123},
        {"token": "BAD TOKEN"},
        {"token": "B" * 32, "expiresAt": 123},
        {"token": "B" * 32, "gate": "not-a-dict"},
        "not-an-object",
    ],
)
def test_evaluate_order_allowed_without_valid_authorization_is_permit_missing(
    monkeypatch, admission_server, authorization
):
    _env(monkeypatch, admission_server)
    response = {
        "allowed": True,
        "checks": [{"code": "REAL_SUBMIT_ARMED", "passed": True}],
        "snapshot": {"instId": "BTC-USDT-SWAP"},
    }
    if authorization is not None:
        response["authorization"] = authorization
    admission_server.set_response(432, response)
    verdict = admission_api.evaluate_order(432)
    assert verdict.allowed is False
    assert verdict.authorization is None
    assert verdict.blocking_code() == "ADMISSION_PERMIT_MISSING"
    assert verdict.checks[0] == {
        "code": "ADMISSION_PERMIT_MISSING",
        "passed": False,
        "detail": "allowed=true but authorization missing or invalid",
    }


def test_evaluate_order_denied_keeps_original_code_without_authorization(
    monkeypatch, admission_server
):
    _env(monkeypatch, admission_server)
    admission_server.set_response(
        433,
        {
            "allowed": False,
            "checks": [{"code": "TASK_DISABLED", "passed": False}],
            "snapshot": None,
        },
    )
    verdict = admission_api.evaluate_order(433)
    assert verdict.allowed is False
    assert verdict.blocking_code() == "TASK_DISABLED"


def test_evaluate_order_denied_returns_blocking_code(monkeypatch, admission_server):
    _env(monkeypatch, admission_server)
    admission_server.deny(77, code="D3_TRADE_OCCUPIED", message_zh="同合约已有其它交易占用")
    verdict = admission_api.evaluate_order(77)
    assert verdict.allowed is False
    assert verdict.blocking_code() == "D3_TRADE_OCCUPIED"
    assert verdict.checks[0]["messageZh"] == "同合约已有其它交易占用"


def test_evaluate_order_issue_busy_is_retryable_flag(monkeypatch, admission_server):
    _env(monkeypatch, admission_server)
    admission_server.deny(
        78, code="ADMISSION_ISSUE_BUSY", message_zh="签发阶段行锁冲突，请重试"
    )
    verdict = admission_api.evaluate_order(78)
    assert verdict.allowed is False
    assert verdict.blocking_code() == admission_api.ISSUE_BUSY == "ADMISSION_ISSUE_BUSY"
    assert verdict.has_failed_check(admission_api.ISSUE_BUSY) is True
    assert verdict.issue_busy is True


def test_issue_busy_flag_requires_failed_check_and_disallowed():
    busy_failed = admission_api.AdmissionVerdict(
        False, [{"code": "ADMISSION_ISSUE_BUSY", "passed": False}]
    )
    assert busy_failed.issue_busy is True
    # allowed=True 或 passed=True 时都不算签发繁忙失败
    assert (
        admission_api.AdmissionVerdict(
            True, [{"code": "ADMISSION_ISSUE_BUSY", "passed": False}]
        ).issue_busy
        is False
    )
    assert (
        admission_api.AdmissionVerdict(
            False, [{"code": "ADMISSION_ISSUE_BUSY", "passed": True}]
        ).issue_busy
        is False
    )
    assert (
        admission_api.AdmissionVerdict(
            False, [{"code": "TASK_DISABLED", "passed": False}]
        ).issue_busy
        is False
    )
    assert busy_failed.has_failed_check("OTHER") is False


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


def test_consume_order_allowed_posts_order_id_and_permit_token(
    monkeypatch, admission_server
):
    _env(monkeypatch, admission_server)
    verdict = admission_api.consume_order(123, "A" * 32)
    assert verdict == admission_api.ConsumeVerdict(True, None, None)
    assert admission_server.consume_requests_seen[-1] == {
        "path": "/internal/v1/execution/admission/consume",
        "orderId": 123,
        "hasToken": True,
        "permitToken": "A" * 32,
    }


def test_consume_order_denial_parses_code_and_message(
    monkeypatch, admission_server
):
    _env(monkeypatch, admission_server)
    admission_server.deny_consume(
        55, code="TASK_CHANGED", message_zh="交易门禁已变更"
    )
    verdict = admission_api.consume_order(55, "B" * 32)
    assert verdict.allowed is False
    assert verdict.code == "TASK_CHANGED"
    assert verdict.message_zh == "交易门禁已变更"


def test_consume_order_missing_internal_token_is_fail_closed(
    monkeypatch, admission_server
):
    _env(monkeypatch, admission_server, token="")
    verdict = admission_api.consume_order(1, "A" * 32)
    assert verdict.allowed is False
    assert verdict.code == "ADMISSION_CONSUME_UNAVAILABLE"
    assert admission_server.requests_seen == []
    assert admission_server.consume_requests_seen == []


@pytest.mark.parametrize(
    "status,body",
    [
        (500, b"internal error"),
        (404, b'{"code":"NOT_FOUND"}'),
        (200, b"not json"),
        (200, b'{"code":"TASK_CHANGED"}'),
        (200, b'{"allowed":"yes"}'),
        (200, b"[]"),
    ],
)
def test_consume_order_http_or_payload_failure_is_unavailable(
    monkeypatch, admission_server, status, body
):
    _env(monkeypatch, admission_server)
    admission_server.set_consume_raw_error(42, status, body)
    verdict = admission_api.consume_order(42, "A" * 32)
    assert verdict.allowed is False
    assert verdict.code == "ADMISSION_CONSUME_UNAVAILABLE"


def test_consume_order_disconnect_is_unavailable(monkeypatch, admission_server):
    _env(monkeypatch, admission_server)
    admission_server.set_consume_disconnect(43)
    verdict = admission_api.consume_order(43, "A" * 32)
    assert verdict.allowed is False
    assert verdict.code == "ADMISSION_CONSUME_UNAVAILABLE"


def test_consume_order_transport_failure_is_unavailable(monkeypatch):
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", DEFAULT_TOKEN)
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "0.2")
    verdict = admission_api.consume_order(1, "A" * 32)
    assert verdict.allowed is False
    assert verdict.code == "ADMISSION_CONSUME_UNAVAILABLE"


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
