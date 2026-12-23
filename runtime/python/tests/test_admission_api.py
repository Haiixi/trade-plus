"""Java 内部真实执行准入接口客户端（fail-closed）单元测试。"""

from __future__ import annotations

import http.client
import ssl
import urllib.error

import httpx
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


# ---------------------------------------------------------------------------
# R30 F-81 / F-85：408/425/429、Retry-After、配置类与传输类异常分类
# ---------------------------------------------------------------------------


def _raising_transport(exc):
    def handler(request):
        raise exc

    return httpx.MockTransport(handler)


def _response_transport(status, body, *, headers=None):
    def handler(request):
        return httpx.Response(status, headers=headers or {}, json=body)

    return httpx.MockTransport(handler)


@pytest.mark.parametrize("status", [408, 425, 429])
def test_protection_action_retryable_http_status_without_retry_after_is_unavailable(
    status,
):
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=_response_transport(status, {"code": "TEMP"}),
        base_url="http://fake-java",
        token="tok",
    )
    assert outcome.unavailable is True
    assert outcome.permanent_failure is False
    assert outcome.http_status == status
    assert outcome.code == "TEMP"
    assert outcome.retry_after_sec is None
    assert f"HTTP {status}" in (outcome.unavailable_reason or "")


def test_protection_action_429_parses_retry_after_seconds():
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=_response_transport(
            429,
            {"code": "RATE_LIMITED"},
            headers={"Retry-After": "7"},
        ),
        base_url="http://fake-java",
        token="tok",
    )
    assert outcome.unavailable is True
    assert outcome.permanent_failure is False
    assert outcome.http_status == 429
    assert outcome.code == "RATE_LIMITED"
    assert outcome.retry_after_sec == 7.0
    assert "Retry-After=7.000s" in (outcome.unavailable_reason or "")


def test_protection_action_408_parses_retry_after_http_date():
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime

    target = datetime.now(timezone.utc) + timedelta(seconds=30)
    header = format_datetime(target, usegmt=True)
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=_response_transport(
            408, {"code": "TIMEOUT"}, headers={"Retry-After": header}
        ),
        base_url="http://fake-java",
        token="tok",
    )
    assert outcome.unavailable is True
    assert outcome.permanent_failure is False
    assert outcome.retry_after_sec is not None
    assert 20.0 <= outcome.retry_after_sec <= 35.0


@pytest.mark.parametrize("status", [408, 425, 429])
def test_protection_action_retry_after_over_fallback_timeout_is_permanent(
    monkeypatch, status
):
    monkeypatch.setenv("TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC", "10")
    token = "secret-internal-token"
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=_response_transport(
            status,
            {"code": "RATE_LIMITED"},
            headers={"Retry-After": "60"},
        ),
        base_url="http://fake-java",
        token=token,
    )
    assert outcome.permanent_failure is True
    assert outcome.unavailable is False
    assert outcome.http_status == status
    assert outcome.retry_after_sec == 60.0
    reason = outcome.permanent_failure_reason or ""
    assert "Retry-After" in reason
    assert "exceeds" in reason
    assert token not in reason


def test_protection_action_5xx_retry_after_over_fallback_timeout_is_permanent(
    monkeypatch,
):
    monkeypatch.setenv("TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC", "5")
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=_response_transport(
            503, {"code": "BUSY"}, headers={"Retry-After": "30"}
        ),
        base_url="http://fake-java",
        token="tok",
    )
    assert outcome.permanent_failure is True
    assert outcome.unavailable is False
    assert "exceeds" in (outcome.permanent_failure_reason or "")


@pytest.mark.parametrize(
    "exc, expected_category, expected_class",
    [
        (
            TimeoutError("read timed out token=secret-internal-token"),
            "TRANSPORT_TIMEOUTERROR",
            "TimeoutError",
        ),
        (
            ConnectionResetError(
                "connection reset https://user:secret-internal-token@host"
            ),
            "TRANSPORT_CONNECTIONRESETERROR",
            "ConnectionResetError",
        ),
        (
            ConnectionRefusedError("connection refused"),
            "TRANSPORT_CONNECTIONREFUSEDERROR",
            "ConnectionRefusedError",
        ),
        (
            urllib.error.URLError(ConnectionRefusedError("connection refused")),
            "TRANSPORT_URLERROR",
            "URLError",
        ),
        (
            urllib.error.URLError(TimeoutError("timed out")),
            "TRANSPORT_URLERROR",
            "URLError",
        ),
        (
            http.client.RemoteDisconnected("remote closed"),
            "TRANSPORT_REMOTEPROTOCOLERROR",
            "RemoteDisconnected",
        ),
        (
            http.client.IncompleteRead(b"partial"),
            "TRANSPORT_REMOTEPROTOCOLERROR",
            "IncompleteRead",
        ),
        (
            http.client.BadStatusLine("bad status"),
            "TRANSPORT_REMOTEPROTOCOLERROR",
            "BadStatusLine",
        ),
        (
            httpx.ReadTimeout("read timeout"),
            "TRANSPORT_READTIMEOUT",
            "ReadTimeout",
        ),
        (
            httpx.ConnectTimeout("connect timeout"),
            "TRANSPORT_CONNECTTIMEOUT",
            "ConnectTimeout",
        ),
        (
            httpx.ConnectError("connection refused"),
            "TRANSPORT_CONNECTERROR",
            "ConnectError",
        ),
    ],
    ids=[
        "timeout",
        "reset",
        "refused",
        "urlerror_refused",
        "urlerror_timeout",
        "remote_disconnected",
        "incomplete_read",
        "bad_status_line",
        "httpx_read_timeout",
        "httpx_connect_timeout",
        "httpx_connect_error",
    ],
)
def test_protection_action_transport_errors_are_retryable_unavailable(
    exc, expected_category, expected_class
):
    token = "secret-internal-token"
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=_raising_transport(exc),
        base_url="http://fake-java",
        token=token,
    )
    assert outcome.unavailable is True
    assert outcome.permanent_failure is False
    reason = outcome.unavailable_reason or ""
    assert reason.startswith(f"{expected_category}: {expected_class}")
    assert expected_class in reason
    assert token not in reason


def test_protection_action_transport_diagnostic_sanitizes_explicit_token(
    monkeypatch,
):
    monkeypatch.delenv(admission_api.TOKEN_ENV_VAR, raising=False)
    token = "secret-explicit-token"
    transport = _raising_transport(
        httpx.ConnectError(
            f"failed {token} dsn=postgresql://user:{token}@127.0.0.1/db"
        )
    )
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=transport,
        base_url="http://fake-java",
        token=token,
    )
    assert outcome.unavailable is True
    assert outcome.permanent_failure is False
    reason = outcome.unavailable_reason or ""
    assert reason.startswith("TRANSPORT_CONNECTERROR: ConnectError")
    assert "ConnectError" in reason
    assert token not in reason
    assert "***" in reason


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.URLError(ValueError("unknown url type: ftp://host")),
        urllib.error.URLError(ValueError("unknown scheme: gopher")),
        urllib.error.URLError(
            ssl.SSLCertVerificationError("certificate verify failed")
        ),
        ssl.SSLCertVerificationError("certificate verify failed"),
        httpx.UnsupportedProtocol("unsupported protocol 'ftp://'"),
        httpx.InvalidURL("Invalid URL: bad url"),
    ],
    ids=[
        "urlerror_unknown_scheme",
        "urlerror_unknown_scheme_2",
        "urlerror_cert",
        "ssl_cert",
        "httpx_unsupported_protocol",
        "httpx_invalid_url",
    ],
)
def test_protection_action_config_errors_are_permanent_without_token(exc):
    token = "secret-internal-token"
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=_raising_transport(exc),
        base_url="http://fake-java",
        token=token,
    )
    assert outcome.permanent_failure is True
    assert outcome.unavailable is False
    assert outcome.code == "CONFIG_ERROR"
    reason = outcome.permanent_failure_reason or ""
    assert "CONFIG" in reason
    assert type(exc).__name__ in reason
    assert token not in reason


def test_protection_action_outcome_from_exception_classifies():
    retryable = admission_api.protection_action_outcome_from_exception(
        TimeoutError("read timed out")
    )
    assert retryable.unavailable is True
    assert retryable.unavailable_reason == "TRANSPORT_TIMEOUTERROR: TimeoutError: read timed out"
    permanent = admission_api.protection_action_outcome_from_exception(
        urllib.error.URLError(ValueError("unknown url type: ftp://x"))
    )
    assert permanent.permanent_failure is True
    assert permanent.code == "CONFIG_ERROR"
    assert "CONFIG" in (permanent.permanent_failure_reason or "")
    assert "URLError" in (permanent.permanent_failure_reason or "")
