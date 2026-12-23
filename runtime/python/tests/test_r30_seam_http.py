"""R30 F-85 独立用例：真实套接字 HTTP 故障（读超时/断开/5xx/429）下的自动兜底派发。

本文件只使用 127.0.0.1 真实 TCP 套接字服务（标准库 ``ThreadingHTTPServer``），
**不 monkeypatch 传输层**；经真实 PostgreSQL + ``run_protection_scan`` 公共路径
驱动一次自动兜底派发，验证与 Java 内部保护动作接口的接缝契约：

- 读超时（服务端延迟超过 ``TRADEPULSE_RISK_API_TIMEOUT_SEC``）
- 接受连接并读完请求后不回任何响应直接断开
- HTTP 5xx
- HTTP 429（带 ``Retry-After``）

四者均为**可重试**：动作保持 PENDING、``attempts`` 递增、不记 APPLIED、不产生
新订单/新腿（替身交易所请求计数不变）、不发 ``fallback_filled``；服务恢复为
200 + 合约响应后，同一幂等键 ``auto-fallback-1`` 成功收敛为 APPLIED。

本文件不依赖 JUnit 驱动环境；缺少 ``PG_DSN`` 时所有用例跳过。
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from support import load_fake_deepcoin
from support.fakes import FakeAdmissionServer
import test_protection_integration as pit
import test_real_execution_integration as base
from tradepulse_runtime.execution_engine import (
    db,
    deepcoin,
    engine,
    protection,
    real_execution,
)

pytestmark = pytest.mark.integration

PG_DSN = os.environ.get("PG_DSN")
D = Decimal
PROTECTION_ACTIONS_PATH = "/internal/v1/execution/protections/actions"


def _skip_no_dsn() -> None:
    if not PG_DSN:
        pytest.skip("PG_DSN unset — R30 seam HTTP test skipped")


@pytest.fixture()
def stack(monkeypatch):
    _skip_no_dsn()
    fake_mod = load_fake_deepcoin()
    fake = fake_mod.FakeDeepcoinServer().start()
    admission = FakeAdmissionServer(
        token=base.ADMISSION_TOKEN, consume_handler=base._consume_via_pg
    ).start()
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", fake.base_url)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED", "true")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", admission.base_url)
    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", base.ADMISSION_TOKEN)
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "5")
    monkeypatch.setenv("TRADEPULSE_SECRETS_AES_KEY", base.AES_KEY)
    monkeypatch.setenv("TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC", "0,0,0")
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 0.0)
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 2.0)
    deepcoin.reset_throttle()
    try:
        yield base._Stack(fake, admission)
    finally:
        deepcoin.reset_throttle()
        admission.shutdown()
        fake.shutdown()


@pytest.fixture()
def fx(stack):
    _skip_no_dsn()
    suffix = uuid.uuid4().hex[:10].upper()
    fixture = base._Fixture(suffix)
    fixture.stack = stack
    seed_conn = db.connect()
    engine._reset_margin_schema_cache()
    db._reset_position_trade_task_schema_cache()
    protection._reset_protection_scan_cursor()
    try:
        fixture.seed(seed_conn)
        fixture.conn = db.connect()
        yield fixture
    finally:
        try:
            if fixture.conn is not None:
                fixture.conn.close()
        finally:
            seed_conn.close()
            cleanup_conn = db.connect()
            try:
                if fixture.account_id is not None:
                    with cleanup_conn.cursor() as cur:
                        # 保护表引用 orders/trade_tasks（V72 RESTRICT），先子后父清理
                        cur.execute(
                            """
                            DELETE FROM protection_actions
                            WHERE protection_id IN (
                                SELECT id FROM position_protections
                                WHERE account_id = %s
                            )
                            """,
                            (fixture.account_id,),
                        )
                        cur.execute(
                            """
                            DELETE FROM protection_events
                            WHERE protection_id IN (
                                SELECT id FROM position_protections
                                WHERE account_id = %s
                            )
                            """,
                            (fixture.account_id,),
                        )
                        cur.execute(
                            """
                            DELETE FROM protection_legs
                            WHERE protection_id IN (
                                SELECT id FROM position_protections
                                WHERE account_id = %s
                            )
                            """,
                            (fixture.account_id,),
                        )
                        cur.execute(
                            "DELETE FROM position_protections WHERE account_id = %s",
                            (fixture.account_id,),
                        )
                    cleanup_conn.commit()
                fixture.cleanup(cleanup_conn)
            finally:
                cleanup_conn.close()
            protection._reset_protection_scan_cursor()
            engine._reset_margin_schema_cache()
            db._reset_position_trade_task_schema_cache()


# ---------------------------------------------------------------------------
# 真实套接字 HTTP 服务（回环，仅保护动作接口；不记录请求头/令牌）
# ---------------------------------------------------------------------------


class SeamHttpServer:
    """可控故障行为的本地 TCP HTTP 服务（``http.server.ThreadingHTTPServer``）。"""

    def __init__(self) -> None:
        self.mode = "ok"
        self.delay_sec = 1.2
        self.requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _SeamHandler)
        self._httpd.daemon_threads = True
        self._httpd.seam = self  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def set_mode(self, mode: str, *, delay_sec: float | None = None) -> None:
        with self._lock:
            self.mode = mode
            if delay_sec is not None:
                self.delay_sec = delay_sec

    def record(self, path: str, payload: dict[str, Any], *, has_token: bool) -> None:
        with self._lock:
            self.requests.append(
                {
                    "path": path,
                    "payload": dict(payload),
                    "hasToken": bool(has_token),
                }
            )

    def snapshot(self) -> tuple[str, float]:
        with self._lock:
            return self.mode, self.delay_sec

    def action_requests(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                item
                for item in self.requests
                if item["path"] == PROTECTION_ACTIONS_PATH
            ]

    def start(self) -> "SeamHttpServer":
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._httpd.serve_forever,
                name="r30-seam-http",
                daemon=True,
            )
            self._thread.start()
        return self

    def shutdown(self) -> None:
        try:
            self._httpd.shutdown()
        finally:
            try:
                self._httpd.server_close()
            finally:
                if self._thread is not None:
                    self._thread.join(timeout=5)
                    self._thread = None

    def __enter__(self) -> "SeamHttpServer":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


class _SeamHandler(BaseHTTPRequestHandler):
    server_version = "R30Seam/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        # 不打印任何请求行/请求头，避免回显令牌。
        return

    def _send(
        self,
        status: int,
        body: bytes,
        *,
        content_type: str = "application/json",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for name, value in (extra_headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            # 客户端超时/断开后写不出去，属于故障注入预期路径。
            self.close_connection = True

    def _disconnect(self) -> None:
        self.close_connection = True
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def do_POST(self) -> None:  # noqa: N802
        seam: SeamHttpServer = self.server.seam  # type: ignore[attr-defined]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            payload = {}
        seam.record(
            self.path,
            payload if isinstance(payload, dict) else {},
            has_token=bool(self.headers.get("X-Internal-Token")),
        )
        if self.path != PROTECTION_ACTIONS_PATH:
            self._send(404, b'{"code":"NOT_FOUND"}')
            return
        mode, delay_sec = seam.snapshot()
        if mode == "read_timeout":
            # 读超时：收到请求后延迟超过客户端 timeout 再回应（此时客户端已超时）。
            self.close_connection = True
            time.sleep(delay_sec)
            self._send(
                200,
                json.dumps(_ok_body(), ensure_ascii=False).encode("utf-8"),
            )
            return
        if mode == "disconnect":
            # 读完请求后不回任何响应，直接关闭连接。
            self._disconnect()
            return
        if mode == "http_500":
            self._send(500, b"internal server error", content_type="text/plain")
            return
        if mode == "http_429_retry_after":
            self._send(
                429,
                b'{"code":"RATE_LIMITED"}',
                extra_headers={"Retry-After": "0"},
            )
            return
        self._send(
            200,
            json.dumps(_ok_body(), ensure_ascii=False).encode("utf-8"),
        )


def _ok_body() -> dict[str, Any]:
    return {
        "applied": True,
        "code": "CLOSE_SUBMITTED",
        "retryable": False,
        "statusBefore": "FALLBACK_CLOSE",
        "statusAfter": "FALLBACK_CLOSE",
        "orderPublicId": None,
    }


# ---------------------------------------------------------------------------
# 断言辅助
# ---------------------------------------------------------------------------


def _action_row(ctx, protection_id: int) -> dict[str, Any]:
    return pit._query_one(
        ctx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s
          AND action = 'FALLBACK_CLOSE'
          AND actor = 'SYSTEM'
        ORDER BY id DESC
        LIMIT 1
        """,
        (protection_id,),
    )


def _fake_order_and_trigger_posts(fake) -> tuple[int, int]:
    order_posts = sum(
        1
        for item in fake.requests_seen
        if item["method"] == "POST" and item["path"] == "/deepcoin/trade/order"
    )
    trigger_posts = sum(
        1
        for item in fake.requests_seen
        if item["method"] == "POST"
        and item["path"] == "/deepcoin/trade/trigger-order"
    )
    return order_posts, trigger_posts


def _db_order_intent_counts(ctx, task_id: int) -> tuple[int, int]:
    with ctx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (task_id,),
        )
        orders = int(cur.fetchone()["n"])
        cur.execute(
            "SELECT COUNT(*) AS n FROM order_submit_intents WHERE trade_task_id = %s",
            (task_id,),
        )
        intents = int(cur.fetchone()["n"])
    ctx.conn.commit()
    return orders, intents


def _scan_target(fx, protection_id: int, *, now: datetime | None = None) -> dict[str, int]:
    """只处理本场景的目标保护（游标定位 + limit=1）。"""
    protection._protection_scan_cursor_id = int(protection_id) - 1
    return protection.run_protection_scan(fx.conn, now=now, limit=1)


# ---------------------------------------------------------------------------
# 故障注入：真实网络失败均须可重试，恢复后同幂等键成功
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mode",
    ["read_timeout", "disconnect", "http_500", "http_429_retry_after"],
)
def test_r30_seam_http_fallback_dispatch_failure_retryable_then_recovers(
    fx, stack, monkeypatch, mode
):
    server = SeamHttpServer().start()
    try:
        seed = pit._entry_and_position(fx, stack, max_retries=3)
        pid = seed["protection_id"]

        # 第一次可重试拒绝 -> RETRY_WAIT（不触发兜底，仍走 FakeAdmissionServer）
        stack.fake.set_trigger_behavior(
            "reject:31", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
        )
        counts1 = _scan_target(fx, pid)
        assert counts1["errors"] == 0, counts1
        assert counts1["retry_scheduled"] >= 1, counts1
        assert pit._protection(fx.conn, pid)["status"] == "RETRY_WAIT"
        legs1 = pit._legs(fx.conn, pid)
        assert legs1 and all(
            leg["leg_type"] == "STOP_LOSS" and leg["status"] == "REJECTED"
            for leg in legs1
        ), legs1

        # 第二次不可重试拒绝 -> RETRY_EXHAUSTED -> 撤 TP -> FALLBACK_CLOSE；
        # 保护动作接口改指向真实套接字故障服务。
        stack.fake.set_trigger_behavior(
            "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 2)
        )
        monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", server.base_url)
        monkeypatch.setenv(
            "TRADEPULSE_RISK_API_TIMEOUT_SEC", "0.4" if mode == "read_timeout" else "5"
        )
        server.set_mode(mode)

        counts2 = _scan_target(fx, pid)
        assert counts2["errors"] == 0, (mode, counts2)
        p = pit._protection(fx.conn, pid)
        assert p["status"] == "FALLBACK_CLOSE", (mode, p)
        assert p["fallback_order_id"] is None, (mode, p)
        action1 = _action_row(fx, pid)
        assert action1["status"] == "PENDING", (mode, action1)
        assert action1["idempotency_key"] == "auto-fallback-1", action1
        assert action1["applied_at"] is None, action1
        result1 = action1["result"] or {}
        assert int(result1.get("attempts") or 0) == 1, (mode, result1)
        assert pit._events(fx.conn, pid, "fallback_filled") == [], mode
        assert pit._events(fx.conn, pid, "fallback_dispatch_failed") == [], mode
        retry1 = pit._events(fx.conn, pid, "fallback_retry_scheduled")
        assert len(retry1) == 1, (mode, retry1)
        assert retry1[0]["detail"]["attempts"] == 1, retry1

        order_posts_after_fail, trigger_posts_after_fail = (
            _fake_order_and_trigger_posts(stack.fake)
        )
        legs_count = len(pit._legs(fx.conn, pid))
        orders_db, intents_db = _db_order_intent_counts(fx, fx.trade_task_id)
        assert order_posts_after_fail == 1, (mode, order_posts_after_fail)
        assert trigger_posts_after_fail >= 2, (mode, trigger_posts_after_fail)
        assert orders_db == 1 and intents_db == 1, (mode, orders_db, intents_db)
        reqs1 = server.action_requests()
        assert len(reqs1) == 1, (mode, reqs1)
        assert reqs1[0]["payload"]["idempotencyKey"] == "auto-fallback-1"
        assert reqs1[0]["hasToken"] is True

        # 同故障再试一次：attempts 增加、仍 PENDING、不重复下单/不建新腿
        counts3 = _scan_target(fx, pid, now=datetime.now(timezone.utc) + timedelta(seconds=2))
        assert counts3["errors"] == 0, (mode, counts3)
        p2 = pit._protection(fx.conn, pid)
        assert p2["status"] == "FALLBACK_CLOSE", (mode, p2)
        action2 = _action_row(fx, pid)
        assert int(action2["id"]) == int(action1["id"]), (mode, action2)
        assert action2["status"] == "PENDING", (mode, action2)
        assert action2["applied_at"] is None, (mode, action2)
        result2 = action2["result"] or {}
        assert int(result2.get("attempts") or 0) == 2, (mode, result2)
        assert pit._events(fx.conn, pid, "fallback_filled") == [], mode
        assert (
            _fake_order_and_trigger_posts(stack.fake)
            == (order_posts_after_fail, trigger_posts_after_fail)
        ), mode
        assert len(pit._legs(fx.conn, pid)) == legs_count, mode
        assert _db_order_intent_counts(fx, fx.trade_task_id) == (orders_db, intents_db), mode
        reqs2 = server.action_requests()
        assert len(reqs2) == 2, (mode, reqs2)
        assert [r["payload"]["idempotencyKey"] for r in reqs2] == [
            "auto-fallback-1",
            "auto-fallback-1",
        ], mode

        # 服务恢复 200 + 合约响应：同一幂等键成功 APPLIED
        server.set_mode("ok")
        counts4 = _scan_target(fx, pid, now=datetime.now(timezone.utc) + timedelta(seconds=5))
        assert counts4["errors"] == 0, (mode, counts4)
        assert counts4.get("fallbacks_submitted", 0) == 1, (mode, counts4)
        p3 = pit._protection(fx.conn, pid)
        assert p3["status"] == "FALLBACK_CLOSE", (mode, p3)
        action3 = _action_row(fx, pid)
        assert int(action3["id"]) == int(action1["id"]), (mode, action3)
        assert action3["idempotency_key"] == "auto-fallback-1", action3
        assert action3["status"] == "APPLIED", (mode, action3)
        assert action3["applied_at"] is not None, (mode, action3)
        result3 = action3["result"] or {}
        assert result3.get("applied") is True, (mode, result3)
        assert result3.get("code") == "CLOSE_SUBMITTED", (mode, result3)
        assert int(result3.get("attempts") or 0) == 3, (mode, result3)
        outcome = pit._events(fx.conn, pid, "fallback_dispatch_outcome")
        assert len(outcome) == 1, (mode, outcome)
        assert outcome[0]["detail"]["applied"] is True, (mode, outcome)
        assert outcome[0]["detail"]["code"] == "CLOSE_SUBMITTED", (mode, outcome)
        assert pit._events(fx.conn, pid, "fallback_filled") == [], mode
        reqs3 = server.action_requests()
        assert len(reqs3) == 3, (mode, reqs3)
        assert [r["payload"]["idempotencyKey"] for r in reqs3] == [
            "auto-fallback-1",
            "auto-fallback-1",
            "auto-fallback-1",
        ], mode
        assert (
            _fake_order_and_trigger_posts(stack.fake)
            == (order_posts_after_fail, trigger_posts_after_fail)
        ), mode
        assert len(pit._legs(fx.conn, pid)) == legs_count, mode
        assert _db_order_intent_counts(fx, fx.trade_task_id) == (orders_db, intents_db), mode
    finally:
        server.shutdown()
