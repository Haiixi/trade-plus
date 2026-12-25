"""保护执行器纯逻辑单元测试（无 PG、无外网）。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from tradepulse_runtime.execution_engine import admission_api, protection
from tradepulse_runtime.execution_engine.protection import (
    compute_naked_reasons,
    format_trigger_client_order_id,
    plan_leg_attachment,
    plan_retry,
    retry_backoff_seconds,
    unknown_review_due,
)

NOW = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)


def _protection(**overrides):
    row = {
        "id": 7,
        "stop_price": Decimal("90000"),
        "take_profit_price": Decimal("110000"),
        "retry_count": 0,
        "max_retries": 3,
        "fallback_mode": "FULL_CLOSE",
    }
    row.update(overrides)
    return row


def _leg(**overrides):
    row = {
        "id": 1,
        "leg_type": "STOP_LOSS",
        "attempt_no": 1,
        "status": "OPEN",
        "contracts": Decimal("3"),
        "client_order_id": "TPP0000007S001",
        "venue_order_id": None,
    }
    row.update(overrides)
    return row


# ---------------------------------------------------------------------------
# client_order_id / 退避 / 重试判定 / 裸仓 / UNKNOWN 超期
# ---------------------------------------------------------------------------


def test_format_trigger_client_order_id_base36_length_and_padding():
    cid = format_trigger_client_order_id(12, "STOP_LOSS", 1)
    # base36(12) = "C" -> 7 位左补零；attempt=1 -> "001"
    assert cid == "TPP000000CS001"
    assert len(cid) == 14
    assert format_trigger_client_order_id(7, "TAKE_PROFIT", 36) == "TPP0000007T010"
    assert format_trigger_client_order_id(1, "STOP_LOSS", 1) == "TPP0000001S001"
    with pytest.raises(ValueError):
        format_trigger_client_order_id(1, "OTHER", 1)
    with pytest.raises(ValueError):
        format_trigger_client_order_id(1, "STOP_LOSS", 36**3)


def test_retry_backoff_sequence_and_env(monkeypatch):
    monkeypatch.delenv(protection.RETRY_BACKOFF_ENV_VAR, raising=False)
    assert retry_backoff_seconds() == (5.0, 15.0, 60.0)
    monkeypatch.setenv(protection.RETRY_BACKOFF_ENV_VAR, "0,2,4")
    assert retry_backoff_seconds() == (0.0, 2.0, 4.0)
    monkeypatch.setenv(protection.RETRY_BACKOFF_ENV_VAR, "bad")
    assert retry_backoff_seconds() == (5.0, 15.0, 60.0)
    monkeypatch.setenv(protection.RETRY_BACKOFF_ENV_VAR, "1,-2")
    assert retry_backoff_seconds() == (5.0, 15.0, 60.0)


def test_plan_retry_sequence_and_exhaustion(monkeypatch):
    monkeypatch.setenv(protection.RETRY_BACKOFF_ENV_VAR, "5,15,60")
    p = _protection(retry_count=0, max_retries=3)
    state, count, next_at = plan_retry(p, retryable=True, now=NOW)
    assert (state, count) == ("RETRY_WAIT", 1)
    assert next_at == NOW + timedelta(seconds=5)
    state2, count2, next_at2 = plan_retry(p, retryable=True, now=NOW)
    p2 = _protection(retry_count=1)
    state2, count2, next_at2 = plan_retry(p2, retryable=True, now=NOW)
    assert (state2, count2) == ("RETRY_WAIT", 2)
    assert next_at2 == NOW + timedelta(seconds=15)
    p3 = _protection(retry_count=2)
    state3, count3, next_at3 = plan_retry(p3, retryable=True, now=NOW)
    assert (state3, count3) == ("RETRY_WAIT", 3)
    assert next_at3 == NOW + timedelta(seconds=60)
    # 第 3 次重试（retry_count=3）再失败 → 耗尽
    p4 = _protection(retry_count=3)
    state4, count4, next_at4 = plan_retry(p4, retryable=True, now=NOW)
    assert state4 == "RETRY_EXHAUSTED" and next_at4 is None and count4 == 3
    # 不可重试码直接耗尽，不增加 retry_count
    state5, count5, _ = plan_retry(p, retryable=False, now=NOW)
    assert state5 == "RETRY_EXHAUSTED" and count5 == 0
    # 末值重复
    monkeypatch.setenv(protection.RETRY_BACKOFF_ENV_VAR, "1,2")
    p6 = _protection(retry_count=5, max_retries=10)
    _s, _c, next6 = plan_retry(p6, retryable=True, now=NOW)
    assert next6 == NOW + timedelta(seconds=2)
    # 行 max_retries 优先于 env 缺省
    monkeypatch.setenv(protection.MAX_RETRIES_ENV_VAR, "9")
    p7 = _protection(retry_count=3, max_retries=3)
    state7, _c7, _n7 = plan_retry(p7, retryable=True, now=NOW)
    assert state7 == "RETRY_EXHAUSTED"
    p8 = _protection(retry_count=3, max_retries=None)
    state8, _c8, _n8 = plan_retry(p8, retryable=True, now=NOW)
    assert state8 == "RETRY_WAIT"


def test_plan_leg_attachment_never_recreates_unknown(monkeypatch):
    assert plan_leg_attachment(None, 3) == "CREATE_NEW"
    assert plan_leg_attachment(_leg(status="PENDING"), 3) == "SUBMIT_PENDING"
    assert plan_leg_attachment(_leg(status="OPEN"), 3) == "SKIP_OPEN"
    assert plan_leg_attachment(_leg(status="OPEN", contracts=2), 3) == "STOP"
    for status in ("UNKNOWN", "CANCEL_UNKNOWN", "SUBMITTING", "TRIGGERED", "FILLED"):
        assert plan_leg_attachment(_leg(status=status), 3) == "STOP"
    assert plan_leg_attachment(_leg(status="CANCELLED"), 3) == "CREATE_NEW"
    assert plan_leg_attachment(_leg(status="REJECTED"), 3) == "CREATE_NEW"


def test_compute_naked_reasons():
    p = _protection()
    both_open = [
        _leg(id=1, leg_type="STOP_LOSS", status="OPEN"),
        _leg(id=2, leg_type="TAKE_PROFIT", status="OPEN"),
    ]
    assert compute_naked_reasons(p, both_open, 3) == []
    # 缺失止盈腿
    assert compute_naked_reasons(p, both_open[:1], 3) == ["TAKE_PROFIT_MISSING"]
    # 被外部撤销/未知
    rejected = [
        _leg(id=1, leg_type="STOP_LOSS", status="REJECTED"),
        _leg(id=2, leg_type="TAKE_PROFIT", status="OPEN"),
    ]
    assert compute_naked_reasons(p, rejected, 3) == ["STOP_LOSS_REJECTED"]
    unknown = [
        _leg(id=1, leg_type="STOP_LOSS", status="OPEN"),
        _leg(id=2, leg_type="TAKE_PROFIT", status="UNKNOWN"),
    ]
    assert compute_naked_reasons(p, unknown, 3) == ["TAKE_PROFIT_UNKNOWN"]
    # 数量不足 / 不一致
    assert compute_naked_reasons(p, both_open, 4) == [
        "STOP_LOSS_CONTRACTS_MISMATCH",
        "TAKE_PROFIT_CONTRACTS_MISMATCH",
    ]
    # 仅止损的保护
    only_stop = _protection(take_profit_price=None)
    assert compute_naked_reasons(only_stop, both_open[:1], 3) == []
    # 新一代次优先
    generational = [
        _leg(id=1, leg_type="STOP_LOSS", attempt_no=1, status="CANCELLED"),
        _leg(id=2, leg_type="STOP_LOSS", attempt_no=2, status="OPEN"),
        _leg(id=3, leg_type="TAKE_PROFIT", attempt_no=1, status="OPEN"),
    ]
    assert compute_naked_reasons(p, generational, 3) == []


def test_unknown_review_due(monkeypatch):
    leg = _leg(status="UNKNOWN", updated_at=NOW - timedelta(seconds=100))
    due, elapsed = unknown_review_due(leg, NOW, after_sec=300)
    assert due is False and elapsed == 100
    leg2 = _leg(status="UNKNOWN", updated_at=NOW - timedelta(seconds=300))
    due2, elapsed2 = unknown_review_due(leg2, NOW, after_sec=300)
    assert due2 is True and elapsed2 == 300
    # env 覆盖
    monkeypatch.setenv(protection.UNKNOWN_MANUAL_REVIEW_AFTER_SEC_ENV_VAR, "50")
    due3, _ = unknown_review_due(leg, NOW)
    assert due3 is True
    # 缺时间戳不误判超期
    due4, _ = unknown_review_due(_leg(status="UNKNOWN"), NOW, after_sec=0)
    assert due4 is False


def test_match_trigger_row_requires_identity():
    leg = _leg(status="UNKNOWN", venue_order_id=None, client_order_id="TPP0000007S001")
    # 响应回显 clOrdId 时可匹配
    assert protection._match_trigger_row(
        [{"ordId": "1", "clOrdId": "TPP0000007S001"}], leg
    ) == {"ordId": "1", "clOrdId": "TPP0000007S001"}
    # 无 clOrdId 且无 venue_order_id：不得推断
    assert (
        protection._match_trigger_row(
            [{"ordId": "1", "side": "sell", "posSide": "long", "sz": "3"}], leg
        )
        is None
    )
    leg_venue = _leg(status="OPEN", venue_order_id="42")
    assert protection._match_trigger_row(
        [{"ordId": "42"}], leg_venue
    ) == {"ordId": "42"}
    assert (
        protection._match_trigger_row(
            [{"ordId": "42", "clOrdId": "TPP0000007S999"}], leg_venue
        )
        is None
    )


# ---------------------------------------------------------------------------
# 内部保护动作接口解析（httpx.MockTransport）
# ---------------------------------------------------------------------------


def _mock_transport(status, body, capture=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if capture is not None:
            capture.append(request)
        if isinstance(body, bytes):
            return httpx.Response(status, content=body)
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handler)


def test_protection_action_response_parsing_applied_and_rejected():
    seen: list[httpx.Request] = []
    transport = _mock_transport(
        200,
        {
            "applied": True,
            "code": "CLOSE_SUBMITTED",
            "retryable": False,
            "statusBefore": "FALLBACK_CLOSE",
            "statusAfter": "FALLBACK_CLOSE",
            "orderPublicId": "11111111-1111-1111-1111-111111111111",
        },
        capture=seen,
    )
    outcome = admission_api.request_protection_action(
        "11111111-1111-1111-1111-111111111111",
        "FALLBACK_CLOSE",
        reason="RETRY_EXHAUSTED",
        idempotency_key="auto-fallback",
        transport=transport,
        base_url="http://fake-java",
        token="r20-internal-token",
        timeout=2.0,
    )
    assert outcome.unavailable is False
    assert outcome.applied is True
    assert outcome.code == "CLOSE_SUBMITTED"
    assert outcome.retryable is False
    assert outcome.is_contract_response is True
    assert outcome.permanent_failure is False
    assert outcome.order_public_id == "11111111-1111-1111-1111-111111111111"
    assert outcome.status_after == "FALLBACK_CLOSE"
    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == (
        "http://fake-java/internal/v1/execution/protections/actions"
    )
    assert request.headers["X-Internal-Token"] == "r20-internal-token"
    assert json.loads(request.content.decode("utf-8")) == {
        "protectionPublicId": "11111111-1111-1111-1111-111111111111",
        "action": "FALLBACK_CLOSE",
        "reason": "RETRY_EXHAUSTED",
        "idempotencyKey": "auto-fallback",
    }
    transport2 = _mock_transport(
        200,
        {
            "applied": False,
            "code": "NO_POSITION",
            "retryable": False,
            "statusBefore": "FALLBACK_CLOSE",
            "statusAfter": "FALLBACK_CLOSE",
            "orderPublicId": None,
        },
    )
    outcome2 = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=transport2,
        base_url="http://fake-java",
        token="tok",
    )
    assert outcome2.unavailable is False
    assert outcome2.applied is False
    assert outcome2.retryable is False
    assert outcome2.code == "NO_POSITION"


@pytest.mark.parametrize(
    "status,body,needle",
    [
        (404, {"code": "NOT_FOUND"}, "HTTP 404"),
        (401, {"code": "UNAUTHORIZED"}, "HTTP 401"),
        (403, {"code": "FORBIDDEN"}, "HTTP 403"),
        (409, {"code": "CONFLICT"}, "HTTP 409"),
        (422, {"code": "INVALID"}, "HTTP 422"),
        (204, {"code": "NO_CONTENT"}, "HTTP 204"),
        (302, {"code": "FOUND"}, "HTTP 302"),
        (200, b"not-json", "invalid JSON"),
        (200, {"code": None}, "missing boolean 'applied'"),
        (200, {"applied": "yes", "retryable": False}, "missing boolean 'applied'"),
        (200, {"applied": True}, "missing boolean 'retryable'"),
        (200, {"applied": True, "retryable": "no"}, "missing boolean 'retryable'"),
    ],
)
def test_protection_action_permanent_failures(status, body, needle):
    """R29 C2/F-56：4xx 与 200 响应体不合约是永久失败，不得当作 unavailable 重试。"""
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=_mock_transport(status, body),
        base_url="http://fake-java",
        token="tok",
    )
    assert outcome.unavailable is False
    assert outcome.permanent_failure is True
    assert outcome.is_contract_response is False
    assert needle in (outcome.permanent_failure_reason or "")
    assert outcome.http_status == status


@pytest.mark.parametrize("status", [500, 502, 503])
def test_protection_action_5xx_is_unavailable_retryable(status):
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=_mock_transport(status, b"boom"),
        base_url="http://fake-java",
        token="tok",
    )
    assert outcome.unavailable is True
    assert outcome.permanent_failure is False
    assert status == outcome.http_status
    assert f"HTTP {status}" in (outcome.unavailable_reason or "")


def test_protection_action_parses_retryable_true():
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        idempotency_key="auto-fallback-2",
        transport=_mock_transport(
            200,
            {
                "applied": False,
                "code": "PARTIAL_CLOSE_IN_FLIGHT",
                "retryable": True,
                "statusBefore": "FALLBACK_CLOSE",
                "statusAfter": "FALLBACK_CLOSE",
                "orderPublicId": None,
            },
        ),
        base_url="http://fake-java",
        token="tok",
    )
    assert outcome.unavailable is False
    assert outcome.permanent_failure is False
    assert outcome.is_contract_response is True
    assert outcome.applied is False
    assert outcome.retryable is True
    assert outcome.code == "PARTIAL_CLOSE_IN_FLIGHT"


def test_protection_action_network_error_and_missing_token(monkeypatch):
    def raise_error(request):
        raise httpx.ConnectError("down", request=request)

    transport = httpx.MockTransport(raise_error)
    outcome = admission_api.request_protection_action(
        "p",
        "FALLBACK_CLOSE",
        transport=transport,
        base_url="http://fake-java",
        token="tok",
    )
    assert outcome.unavailable is True
    assert outcome.permanent_failure is False
    assert (outcome.unavailable_reason or "").startswith(
        "TRANSPORT_CONNECTERROR: ConnectError"
    )
    monkeypatch.delenv(admission_api.TOKEN_ENV_VAR, raising=False)
    outcome2 = admission_api.request_protection_action(
        "p", "FALLBACK_CLOSE", transport=transport, base_url="http://fake-java"
    )
    # 配置缺失属于永久失败（R29 F-56），不再无休止退避。
    assert outcome2.unavailable is False
    assert outcome2.permanent_failure is True
    assert outcome2.code == "NOT_CONFIGURED"
    assert "not configured" in (outcome2.permanent_failure_reason or "")


def test_attach_unknown_leg_never_resends_with_fake_client(monkeypatch):
    """执行器单测：UNKNOWN 腿不重发、不换号新建（假客户端断言调用次数 0）。"""
    protection_row = _protection(status="ATTACHING", id=7)
    legs = [
        _leg(
            id=11,
            leg_type="STOP_LOSS",
            status="UNKNOWN",
            client_order_id="TPP0000007S001",
            venue_order_id=None,
        )
    ]
    calls: list[dict] = []

    class FakeClient:
        def place_trigger_order(self, payload):
            calls.append(payload)
            raise AssertionError("UNKNOWN leg must not be resubmitted")

        def cancel_trigger_order(self, inst_id, ord_id):
            raise AssertionError("no cancel expected")

    monkeypatch.setattr(protection, "_load_protection", lambda conn, pid: dict(protection_row))
    monkeypatch.setattr(protection, "_load_legs", lambda conn, pid: [dict(l) for l in legs])
    monkeypatch.setattr(protection, "_all_required_open", lambda *a, **k: False)
    monkeypatch.setattr(protection.real_execution, "send_allowed", lambda: True)
    class FakeConn:
        def commit(self):
            pass

        def rollback(self):
            pass

    counts = protection._empty_counts()
    protection._attach_missing_legs(
        FakeConn(),
        7,
        desired_contracts=3,
        contract_value=Decimal("0.001"),
        spec={"tick_sz": Decimal("0.1"), "contract_value": Decimal("0.001")},
        now=NOW,
        client=FakeClient(),
        counts=counts,
    )
    assert calls == []
    assert counts["legs_created"] == 0
    assert counts["legs_submitted"] == 0


def test_main_protection_scan_interval_and_no_write_when_not_due(monkeypatch):
    from tradepulse_runtime.execution_engine import main as main_mod

    monkeypatch.setenv("PROTECTION_SCAN_SEC", "12.5")
    assert main_mod.protection_scan_interval() == 12.5
    monkeypatch.setenv("PROTECTION_SCAN_SEC", "bad")
    assert main_mod.protection_scan_interval() == protection.SCAN_SEC_DEFAULT
    monkeypatch.delenv("PROTECTION_SCAN_SEC", raising=False)
    assert main_mod.protection_scan_interval() == 5.0

    calls: list[object] = []

    class Conn:
        def __init__(self):
            self.rollbacks = 0

        def rollback(self):
            self.rollbacks += 1

    conn = Conn()
    monkeypatch.setattr(
        main_mod,
        "run_protection_scan",
        lambda c: (calls.append(c), {"processed": 1})[1],
    )
    last = main_mod._maybe_run_protection_scan(conn, 100.0, 96.0, 5.0)
    assert last == 96.0 and calls == []
    last2 = main_mod._maybe_run_protection_scan(conn, 102.0, 96.0, 5.0)
    assert last2 == 102.0 and calls == [conn]


def test_executor_gates_exchange_writes_when_not_armed(monkeypatch):
    monkeypatch.setattr(protection.real_execution, "send_allowed", lambda: False)
    counts = protection._empty_counts()
    # _cancel_leg 在未武装时不做任何外部写
    assert (
        protection._cancel_leg(
            object(),
            1,
            1,
            now=NOW,
            client=object(),
            counts=counts,
            reason="TEST",
        )
        is None
    )
    assert counts["writes_blocked"] == 1


def test_run_protection_scan_rotates_cursor_and_wraps(monkeypatch):
    ids = [11, 22, 33]
    monkeypatch.setenv(protection.SCAN_ARMED_ENV_VAR, "true")
    monkeypatch.setattr(protection.real_execution, "send_allowed", lambda: True)
    monkeypatch.setattr(protection, "protection_scan_limit", lambda limit: int(limit or 50))
    monkeypatch.setattr(protection, "protection_time_budget", lambda sec: float(sec or 10))

    def fake_list(conn, limit, after_id=None):
        cursor = int(after_id or 0)
        head_limit = int(limit)
        rows = [i for i in ids if i > cursor][:head_limit]
        if len(rows) < head_limit and cursor > 0:
            remaining = head_limit - len(rows)
            rows += [i for i in ids if i <= cursor][:remaining]
        return rows

    monkeypatch.setattr(protection, "_list_scan_protections", fake_list)
    seen = []
    monkeypatch.setattr(
        protection,
        "_process_protection",
        lambda conn, protection_id, **kwargs: seen.append(int(protection_id)),
    )

    class Conn:
        def commit(self):
            pass

        def rollback(self):
            pass

    protection._reset_protection_scan_cursor()
    try:
        for _ in range(4):
            counts = protection.run_protection_scan(Conn(), limit=1)
            assert counts["processed"] == 1
            assert counts["errors"] == 0
    finally:
        protection._reset_protection_scan_cursor()
    assert seen == [11, 22, 33, 11]


def test_run_protection_scan_unarmed_zero_calls_and_no_state_change(monkeypatch):
    class Exploding:
        def __getattr__(self, name):
            raise AssertionError(f"unexpected access: {name}")

    monkeypatch.setenv(protection.SCAN_ARMED_ENV_VAR, "true")
    monkeypatch.setattr(protection.real_execution, "send_allowed", lambda: False)
    protection._reset_protection_scan_cursor()
    try:
        counts = protection.run_protection_scan(
            Exploding(), client=Exploding(), now=NOW
        )
    finally:
        protection._reset_protection_scan_cursor()
    assert counts["skipped_not_armed"] == 1
    assert counts["processed"] == 0
    assert counts["writes_blocked"] == 0
    assert counts["errors"] == 0
    assert protection._protection_scan_cursor_id == 0


# ---------------------------------------------------------------------------
# R29 纯函数：开关 / 闩锁自愈 / 可入账量 / 证据口径 / 周期幂等键
# ---------------------------------------------------------------------------


def test_protection_switches_default_false_and_parse_env(monkeypatch):
    monkeypatch.delenv(protection.SCAN_ARMED_ENV_VAR, raising=False)
    monkeypatch.delenv(protection.AUTO_FALLBACK_ARMED_ENV_VAR, raising=False)
    assert protection.protection_scan_armed() is False
    assert protection.protection_auto_fallback_armed() is False
    for value in ("1", "true", "TRUE", "yes", "on"):
        monkeypatch.setenv(protection.SCAN_ARMED_ENV_VAR, value)
        assert protection.protection_scan_armed() is True
        monkeypatch.setenv(protection.AUTO_FALLBACK_ARMED_ENV_VAR, value)
        assert protection.protection_auto_fallback_armed() is True
    for value in ("0", "false", "no", "off", ""):
        monkeypatch.setenv(protection.SCAN_ARMED_ENV_VAR, value)
        assert protection.protection_scan_armed() is False
        monkeypatch.setenv(protection.AUTO_FALLBACK_ARMED_ENV_VAR, value)
        assert protection.protection_auto_fallback_armed() is False


def test_run_protection_scan_scan_switch_off_skips_whole_round(monkeypatch):
    class Exploding:
        def __getattr__(self, name):
            raise AssertionError(f"unexpected access: {name}")

    monkeypatch.delenv(protection.SCAN_ARMED_ENV_VAR, raising=False)
    monkeypatch.setattr(
        protection.real_execution, "send_allowed", lambda: (_ for _ in ()).throw(AssertionError("send_allowed must not be called"))
    )
    protection._reset_protection_scan_cursor()
    try:
        counts = protection.run_protection_scan(
            Exploding(), client=Exploding(), now=NOW
        )
    finally:
        protection._reset_protection_scan_cursor()
    assert counts["skipped_scan_disabled"] == 1
    assert counts["skipped_not_armed"] == 0
    assert counts["processed"] == 0
    assert counts["errors"] == 0


def test_should_clear_cancel_latch_decision():
    latched = {"cancel_requested_at": NOW}
    unlatched = {"cancel_requested_at": None}
    assert protection.should_clear_cancel_latch(
        latched, has_in_flight_close_order=False
    ) is True
    assert protection.should_clear_cancel_latch(
        latched, has_in_flight_close_order=True
    ) is False
    assert protection.should_clear_cancel_latch(
        unlatched, has_in_flight_close_order=False
    ) is False
    assert protection.should_clear_cancel_latch(
        {}, has_in_flight_close_order=False
    ) is False


def test_bookable_fill_qty_min_and_excess():
    assert protection.bookable_fill_qty(Decimal("1"), Decimal("3")) == (Decimal("1"), Decimal("0"))
    assert protection.bookable_fill_qty(Decimal("3"), Decimal("3")) == (Decimal("3"), Decimal("0"))
    assert protection.bookable_fill_qty(Decimal("2"), Decimal("1")) == (Decimal("1"), Decimal("1"))
    assert protection.bookable_fill_qty(Decimal("1"), Decimal("0")) == (Decimal("0"), Decimal("1"))
    assert protection.bookable_fill_qty(Decimal("1"), Decimal("-1")) == (Decimal("0"), Decimal("1"))


def test_auto_fallback_idempotency_key_cycle():
    assert protection.auto_fallback_idempotency_key(1) == "auto-fallback-1"
    assert protection.auto_fallback_idempotency_key(3) == "auto-fallback-3"
    with pytest.raises(ValueError):
        protection.auto_fallback_idempotency_key(0)


def _unknown_leg(**overrides):
    row = {
        "id": 11,
        "status": "UNKNOWN",
        "client_order_id": "TPP0000007S001",
        "venue_order_id": None,
        "submitted_at": NOW - timedelta(seconds=10),
    }
    row.update(overrides)
    return row


def test_unknown_evidence_six_scenarios_and_positive_convergence():
    leg = _unknown_leg()
    old_c_time = str(int((NOW - timedelta(seconds=60)).timestamp() * 1000))
    echoed_row = {
        "ordId": "9001",
        "clOrdId": "TPP0000007S999",
        "cTime": old_c_time,
    }
    # 1) 空列表（完整分页）不得推断未创建
    assert protection.unknown_evidence(
        leg, pending=[], history=[]
    ) == "INCONCLUSIVE"
    # 2) clOrdId 不回显
    assert protection.unknown_evidence(
        leg,
        pending=[{"ordId": "9001", "cTime": old_c_time}],
        history=[{"ordId": "9002", "cTime": old_c_time, "triggerTime": "0"}],
    ) == "INCONCLUSIVE"
    # 3) 分页/窗口未尽（即便每行回显且 cTime 足够旧）
    assert protection.unknown_evidence(
        leg,
        pending=[echoed_row],
        history=[echoed_row],
        pending_complete=False,
        history_complete=True,
    ) == "INCONCLUSIVE"
    assert protection.unknown_evidence(
        leg,
        pending=[echoed_row],
        history=[echoed_row],
        pending_complete=True,
        history_complete=False,
    ) == "INCONCLUSIVE"
    # 窗口未覆盖提交时刻（最小 cTime > submitted_at）
    new_c_time = str(int((NOW - timedelta(seconds=1)).timestamp() * 1000))
    assert protection.unknown_evidence(
        leg,
        pending=[{**echoed_row, "cTime": new_c_time}],
        history=[{**echoed_row, "cTime": new_c_time}],
    ) == "INCONCLUSIVE"
    # 4) 查询失败/超时（pending/history 为 None）
    assert protection.unknown_evidence(
        leg, pending=None, history=[echoed_row]
    ) == "INCONCLUSIVE"
    assert protection.unknown_evidence(
        leg, pending=[echoed_row], history=None
    ) == "INCONCLUSIVE"
    # 5) 创建时明确拒绝（实际路径不进入 UNKNOWN）
    assert protection.unknown_evidence(
        leg,
        pending=[],
        history=[],
        creation_outcome="REJECTED",
    ) == "PROVEN_NOT_CREATED"
    # 6) 明确撤销（历史 triggerTime=0 或已知 ordId 状态 canceled）
    assert protection.unknown_evidence(
        leg,
        pending=[],
        history=[
            {
                "ordId": "9003",
                "clOrdId": "TPP0000007S001",
                "cTime": old_c_time,
                "triggerTime": "0",
            }
        ],
    ) == "FOUND_CANCELLED"
    assert protection.unknown_evidence(
        leg,
        pending=[],
        history=[],
        order_state="canceled",
    ) == "FOUND_CANCELLED"
    # 正向证据：挂单 OPEN / 历史触发 FILLED / 已知成交
    assert protection.unknown_evidence(
        leg,
        pending=[{"ordId": "9004", "clOrdId": "TPP0000007S001"}],
        history=[],
    ) == "FOUND_OPEN"
    assert protection.unknown_evidence(
        leg,
        pending=[],
        history=[
            {
                "ordId": "9005",
                "clOrdId": "TPP0000007S001",
                "triggerTime": "1700000000000",
            }
        ],
    ) == "FOUND_FILLED"
    assert protection.unknown_evidence(
        _unknown_leg(venue_order_id="9005"),
        pending=[],
        history=[],
        fills=[{"ordId": "9005", "fillSz": "1"}],
    ) == "FOUND_FILLED"
    # 唯一否定例外：完整分页 + 每行回显 clOrdId + 覆盖提交时刻
    assert protection.unknown_evidence(
        leg,
        pending=[echoed_row],
        history=[{"ordId": "9002", "clOrdId": "TPP0000007T777", "cTime": old_c_time}],
    ) == "PROVEN_NOT_CREATED"


# ---------------------------------------------------------------------------
# R30 F-77 / F-83 / F-80 纯逻辑与门控
# ---------------------------------------------------------------------------


def test_fallback_conflict_limit_env_and_retry_code_classification(monkeypatch):
    monkeypatch.delenv(protection.FALLBACK_CONFLICT_LIMIT_ENV_VAR, raising=False)
    assert protection.FALLBACK_CONFLICT_LIMIT_DEFAULT == 10
    assert protection.fallback_conflict_limit() == 10
    monkeypatch.setenv(protection.FALLBACK_CONFLICT_LIMIT_ENV_VAR, "3")
    assert protection.fallback_conflict_limit() == 3
    for bad in ("bad", "0", "-2", "1.5"):
        monkeypatch.setenv(protection.FALLBACK_CONFLICT_LIMIT_ENV_VAR, bad)
        assert protection.fallback_conflict_limit() == 10
    for code in (
        "VENUE_POSITION_MISMATCH",
        "POSITION_CHANGED",
        "BUCKET_CHANGED",
        "UNKNOWN_ORDER_PENDING",
    ):
        assert protection.classify_fallback_retry_code(code) == "conflict"
    for code in (
        "PARTIAL_CLOSE_IN_FLIGHT",
        "CLOSE_CANCEL_IN_FLIGHT",
        "RESTING_ORDER_PENDING",
    ):
        assert protection.classify_fallback_retry_code(code) == "wait"
    assert protection.classify_fallback_retry_code("OTHER") == "other"
    assert protection.classify_fallback_retry_code(None) == "other"


def test_run_protection_scan_gate_requires_scan_switch_and_real_send_allowed(
    monkeypatch,
):
    """F-83：只开保护扫描开关、主开关关闭 -> skipped_not_armed=1 且零 DB/交易所访问。"""

    class Exploding:
        def __getattr__(self, name):
            raise AssertionError(f"unexpected access: {name}")

    monkeypatch.setenv(protection.SCAN_ARMED_ENV_VAR, "true")
    monkeypatch.setattr(protection.real_execution, "send_allowed", lambda: False)
    protection._reset_protection_scan_cursor()
    try:
        counts = protection.run_protection_scan(
            Exploding(), client=Exploding(), now=NOW
        )
    finally:
        protection._reset_protection_scan_cursor()
    assert counts["skipped_not_armed"] == 1
    assert counts["skipped_scan_disabled"] == 0
    assert counts["processed"] == 0
    assert counts["errors"] == 0
    assert protection._protection_scan_cursor_id == 0
    assert "skipped_not_armed" in (protection.run_protection_scan.__doc__ or "")
    assert "send_allowed" in (protection.run_protection_scan.__doc__ or "")


def test_manual_review_incident_key_distinguishes_incidents():
    base = protection._manual_review_incident_key(
        "OVERSELL_DETECTED", 1, {"legId": 1, "tradeId": "trade-a"}
    )
    same = protection._manual_review_incident_key(
        "OVERSELL_DETECTED", 1, {"legId": 1, "tradeId": "trade-a"}
    )
    other_trade = protection._manual_review_incident_key(
        "OVERSELL_DETECTED", 1, {"legId": 1, "tradeId": "trade-b"}
    )
    other_leg = protection._manual_review_incident_key(
        "OVERSELL_DETECTED", 2, {"legId": 2, "tradeId": "trade-a"}
    )
    other_error = protection._manual_review_incident_key(
        "FILL_CONFLICT", 1, {"legId": 1, "tradeId": "trade-a"}
    )
    assert base == same
    assert base != other_trade
    assert base != other_leg
    assert base != other_error
