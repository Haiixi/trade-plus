"""F-54 真实跨语言闭环测试：Python 持仓保护执行器 → 真实 Spring/Java → 真实 PostgreSQL。

由 Java 侧 ``ProtectionCrossLanguageContractTest`` 启动真实 Spring Boot（随机端口）、
Testcontainers PostgreSQL 与回环替身交易所（``scripts/e2e/deepcoin_fake_server.py``）
后，以本文件作为子进程驱动真实 Python 执行引擎模块：

- 入场订单、提交意图与保护行均由真实 Java 服务产生；
- 入场提交/对账/保护挂腿/重试/自动兜底由真实 Python 模块（``real_execution`` /
  ``engine`` / ``protection``）产生，凭据由 Java ``SecretCrypto`` 封存、Python 解封；
- 自动兜底动作经真实 HTTP 调真实 Spring 的
  ``POST /internal/v1/execution/protections/actions``；本文件通过 monkeypatch
  拦截 ``admission_api._post_admission`` / ``_post_protection_action`` 的**返回值**
  打印真实 URL、真实状态码与真实响应体原文（不打印令牌、请求头或任何密钥）；
- 本文件不直接写业务表（orders / order_submit_intents / position_protections /
  protection_legs / protection_events / protection_actions / fills / positions 的
  写入全部来自真实 Java/Python 模块）；仅调用替身控制 API 注入行为/推进成交/同步
  交易所持仓视图，并读写断言数据库状态。唯一例外是 R31/F-86 场景 11：Java 与
  Python 读取同一 positions 表，为在单库下确定性制造视图分歧，测试在转发真实保护
  动作 HTTP 前经受控测试钩子把该交易持仓临时置 0（让真实 Spring 端点判定无持仓并
  返回真实 NO_POSITION），收到真实响应后、``_dispatch_fallback_action`` 读取本地
  持仓前恢复原正持仓；不伪造或篡改 HTTP 响应。

环境变量由 JUnit 注入：``R29_*`` 标识夹具，``TRADEPULSE_*`` 为 Python 运行时配置。
场景 5 分 ``R29_PHASE=prepare|dispatch`` 两阶段（JUnit 在中间清除 K 线）。
场景 9 覆盖“本地持仓为零 + 真实 Java 返回 NO_POSITION → 正常收敛 CLOSED”；
场景 11（R31 F-86）在真实 Java 返回 NO_POSITION 后恢复本地正持仓，覆盖
``localPosition > 0`` 的 ``MANUAL_REVIEW / POSITION_VIEW_MISMATCH`` 分支。
"""

from __future__ import annotations

import json
import os
import re
import socket
import threading
import time
import types
from datetime import datetime, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from tradepulse_runtime.execution_engine import (
    admission_api,
    db,
    deepcoin,
    engine,
    protection,
    real_execution,
)

pytestmark = pytest.mark.integration

D = Decimal
BTC_INSTRUMENT = "BINANCE:SWAP:BTC-USDT"
DEEPCOIN_INST = "BTC-USDT-SWAP"
CONTRACT_VALUE = D("0.001")


# ---------------------------------------------------------------------------
# 环境与跨语言证据采集
# ---------------------------------------------------------------------------


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


_LOG_SECRET_PATTERNS = (
    # Authorization: Bearer <token> / "Authorization":"Bearer <token>"
    (
        re.compile(r"(?i)(Authorization\s*[:=]\s*\"?Bearer\s+)[^\s\"',}]+"),
        r"\1***",
    ),
    (
        re.compile(r"(?i)\b(Bearer\s+)[^\s\"',}]+"),
        r"\1***",
    ),
    # 请求头 / 环境变量中的令牌与密钥
    (
        re.compile(r"(?i)(X-Internal-Token\s*[:=]\s*\"?)[^\s\"',}]+"),
        r"\1***",
    ),
    (
        re.compile(r"(?i)\b(TRADEPULSE_INTERNAL_TOKEN\s*=\s*)\S+"),
        r"\1<redacted>",
    ),
    (
        re.compile(r"(?i)\b(TRADEPULSE_SECRETS_AES_KEY\s*=\s*)\S+"),
        r"\1<redacted>",
    ),
    (re.compile(r"\b(PG_DSN\s*[:=]\s*)\S+"), r"\1<redacted>"),
    # JSON 响应/请求体中的 authorization.token / token / password 字段
    (
        re.compile(r"(?i)(\"token\"\s*:\s*\")[^\"]*(\")"),
        r"\1***\2",
    ),
    (
        re.compile(r"(?i)(\"password\"\s*:\s*\")[^\"]*(\")"),
        r"\1<redacted>\2",
    ),
)


def _redact_log(text: object) -> str:
    """日志脱敏：不打印请求头令牌、authorization.token、口令与环境凭据。"""
    value = str(text or "")
    for pattern, replacement in _LOG_SECRET_PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def _one_line_log(text: object) -> str:
    return _one_line(_redact_log(text))


def _env(name: str) -> str:
    raw = os.environ.get(name, "").strip()
    assert raw, f"missing required environment variable: {name}"
    return raw


_PRE_PROTECTION_ACTION_HOOK = None
_POST_PROTECTION_ACTION_HOOK = None


def _set_pre_protection_action_hook(hook) -> None:
    """F-86 测试侧时序钩子：在转发内部保护动作请求前执行一次真实操作。"""
    global _PRE_PROTECTION_ACTION_HOOK
    _PRE_PROTECTION_ACTION_HOOK = hook


def _set_post_protection_action_hook(hook) -> None:
    """R31/F-86 测试侧时序钩子：在收到真实内部动作响应后、返回调用方前执行一次操作。"""
    global _POST_PROTECTION_ACTION_HOOK
    _POST_PROTECTION_ACTION_HOOK = hook


def _instrument_cross_language(monkeypatch) -> None:
    """给真实 HTTP 客户端加只读日志包装（不改请求/响应，不打印令牌）。

    可选测试钩子 ``_PRE_PROTECTION_ACTION_HOOK`` 仅在场景显式设置时、在转发内部
    保护动作请求之前执行一次真实业务操作（B3/F-86 时序构造），不伪造响应；
    ``_POST_PROTECTION_ACTION_HOOK`` 在真实响应返回后、返回调用方前执行一次
    （R31/F-86 视图分歧构造）。
    """
    orig_admission = admission_api._post_admission
    orig_protection = admission_api._post_protection_action

    def logged_admission(url, payload, headers, timeout):
        try:
            response = orig_admission(url, payload, headers, timeout)
        except Exception as ex:  # noqa: BLE001 - re-raise after evidence log
            print(
                f"[cross-language] POST {url} -> ERROR {type(ex).__name__}: "
                f"{_one_line_log(ex)}",
                flush=True,
            )
            raise
        print(
            f"[cross-language] POST {url} -> {response.status_code} "
            f"{_one_line_log(response.text)}",
            flush=True,
        )
        return response

    def logged_protection(url, payload, headers, timeout, transport=None):
        global _PRE_PROTECTION_ACTION_HOOK, _POST_PROTECTION_ACTION_HOOK
        pre_hook = _PRE_PROTECTION_ACTION_HOOK
        if pre_hook is not None:
            _PRE_PROTECTION_ACTION_HOOK = None
            pre_hook()
        try:
            response = orig_protection(url, payload, headers, timeout, transport)
        except Exception as ex:  # noqa: BLE001 - re-raise after evidence log
            print(
                f"[cross-language] POST {url} -> ERROR {type(ex).__name__}: "
                f"{_one_line_log(ex)}",
                flush=True,
            )
            raise
        print(
            f"[cross-language] POST {url} -> {response.status_code} "
            f"{_one_line_log(response.text)}",
            flush=True,
        )
        post_hook = _POST_PROTECTION_ACTION_HOOK
        if post_hook is not None:
            _POST_PROTECTION_ACTION_HOOK = None
            post_hook()
        return response

    monkeypatch.setattr(admission_api, "_post_admission", logged_admission)
    monkeypatch.setattr(
        admission_api, "_post_protection_action", logged_protection
    )


class CrossContext:
    def __init__(self, conn, **ids):
        self.conn = conn
        self.__dict__.update(ids)
        self.closed_sockets: list[socket.socket] = []


@pytest.fixture()
def env(monkeypatch):
    if not os.environ.get("R29_JAVA_BASE_URL", "").strip():
        pytest.skip(
            "R29_* driver env unset — this file is driven only by "
            "ProtectionCrossLanguageContractTest (real Spring + Testcontainers)"
        )
    if not os.environ.get("PG_DSN", "").strip():
        pytest.skip("PG_DSN unset — cross-language protection test skipped")

    ids = {
        "protection_id": int(_env("R29_PROTECTION_ID")),
        "protection_public_id": _env("R29_PROTECTION_PUBLIC_ID"),
        "task_id": int(_env("R29_TASK_ID")),
        "account_id": int(_env("R29_ACCOUNT_ID")),
        "entry_order_id": int(_env("R29_ENTRY_ORDER_ID")),
        "java_base_url": _env("R29_JAVA_BASE_URL").rstrip("/"),
        "task_public_id": _env("R29_TASK_PUBLIC_ID"),
        "account_public_id": _env("R29_ACCOUNT_PUBLIC_ID"),
        "user_token": _env("R29_USER_TOKEN"),
    }

    # 测试安全旋钮：所有值均由 JUnit 注入；这里只兜底并缩短退避。
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED", "true")
    monkeypatch.setenv(
        "TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC",
        os.environ.get("TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC", "0,0,0"),
    )
    monkeypatch.setenv(
        "TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC",
        os.environ.get("TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC", "120"),
    )
    monkeypatch.setenv("TRADEPULSE_PROTECTION_NAKED_ALERT_SEC", "300")
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "5")
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 0.0)
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 5.0)
    monkeypatch.setattr(protection, "HTTP_TIMEOUT_SEC", 5.0)
    deepcoin.reset_throttle()
    _instrument_cross_language(monkeypatch)

    conn = db.connect()
    protection._reset_protection_scan_cursor()
    real_execution._reset_reconcile_rotation()
    ctx = CrossContext(conn, **ids)
    try:
        yield ctx
    finally:
        for sock in ctx.closed_sockets:
            try:
                sock.close()
            except OSError:
                pass
        conn.close()
        deepcoin.reset_throttle()


# ---------------------------------------------------------------------------
# 数据库只读断言辅助
# ---------------------------------------------------------------------------


def _rows(ctx, sql: str, params=()) -> list[dict]:
    with ctx.conn.cursor() as cur:
        cur.execute(sql, params)
        rows = [dict(row) for row in cur.fetchall()]
    ctx.conn.commit()
    return rows


def _one(ctx, sql: str, params=()) -> dict:
    rows = _rows(ctx, sql, params)
    assert len(rows) == 1, f"expected 1 row, got {len(rows)}: {rows}"
    return rows[0]


def _protection(ctx) -> dict:
    return _one(
        ctx, "SELECT * FROM position_protections WHERE id = %s", (ctx.protection_id,)
    )


def _action_rows(ctx) -> list[dict]:
    return _rows(
        ctx,
        "SELECT * FROM protection_actions WHERE protection_id = %s ORDER BY id",
        (ctx.protection_id,),
    )


def _legs(ctx) -> list[dict]:
    return _rows(
        ctx,
        "SELECT * FROM protection_legs WHERE protection_id = %s ORDER BY id",
        (ctx.protection_id,),
    )


def _events(ctx, event_type: str | None = None) -> list[dict]:
    if event_type is None:
        return _rows(
            ctx,
            "SELECT * FROM protection_events WHERE protection_id = %s ORDER BY id",
            (ctx.protection_id,),
        )
    return _rows(
        ctx,
        """
        SELECT * FROM protection_events
        WHERE protection_id = %s AND event_type = %s
        ORDER BY id
        """,
        (ctx.protection_id, event_type),
    )


def _task_orders(ctx) -> list[dict]:
    return _rows(
        ctx, "SELECT * FROM orders WHERE trade_task_id = %s ORDER BY id", (ctx.task_id,)
    )


def _task_intents(ctx) -> list[dict]:
    return _rows(
        ctx,
        "SELECT * FROM order_submit_intents WHERE trade_task_id = %s ORDER BY id",
        (ctx.task_id,),
    )


def _order(ctx, order_id: int) -> dict:
    return _one(ctx, "SELECT * FROM orders WHERE id = %s", (int(order_id),))


def _intent_for_order(ctx, order_id: int) -> dict:
    return _one(
        ctx,
        "SELECT * FROM order_submit_intents WHERE order_id = %s",
        (int(order_id),),
    )


def _task_position_rows(ctx) -> list[dict]:
    return _rows(
        ctx,
        """
        SELECT * FROM positions
        WHERE trade_task_id = %s AND instrument_id = %s AND quantity > 0
        ORDER BY id
        """,
        (ctx.task_id, BTC_INSTRUMENT),
    )


def _fills_count(ctx) -> int:
    row = _one(
        ctx,
        """
        SELECT COUNT(*) AS n FROM fills
        WHERE order_id IN (SELECT id FROM orders WHERE trade_task_id = %s)
        """,
        (ctx.task_id,),
    )
    return int(row["n"])


def _non_protection_close_orders(ctx) -> list[dict]:
    return [
        order
        for order in _task_orders(ctx)
        if str(order.get("position_effect") or "").upper() == "CLOSE"
        and str(order.get("order_source") or "").upper() != "PROTECTION"
    ]


# ---------------------------------------------------------------------------
# 替身控制 API 与真实 Python 执行辅助
# ---------------------------------------------------------------------------


def _fake_base() -> str:
    return _env("TRADEPULSE_DEEPCOIN_BASE_URL").rstrip("/")


def _fake_control(ctx, path: str, payload: dict | None = None) -> dict:
    response = httpx.post(
        _fake_base() + path, json=payload if payload is not None else {}, timeout=10
    )
    assert response.status_code == 200, (path, response.status_code, response.text)
    body = response.json()
    assert body.get("ok") is True, body
    return body


def _reset_fake(ctx) -> None:
    _fake_control(ctx, "/__control/reset")


def _fake_state(ctx) -> dict:
    response = httpx.get(_fake_base() + "/__control/state", timeout=10)
    assert response.status_code == 200, response.text
    return response.json()


def _set_fake_positions(ctx, contracts: int) -> None:
    positions = (
        []
        if int(contracts) <= 0
        else [
            {
                "instId": DEEPCOIN_INST,
                "pos": str(int(contracts)),
                "posSide": "long",
            }
        ]
    )
    _fake_control(ctx, "/__control/positions", {"positions": positions})


def _set_trigger_behavior(ctx, behavior: str) -> None:
    _fake_control(
        ctx,
        "/__control/order-behavior",
        {"scope": "trigger", "behavior": behavior},
    )


def _fill_fake_order(ctx, client_order_id: str, contracts: int, px: str) -> None:
    _fake_control(
        ctx,
        "/__control/fill-order",
        {"clOrdId": client_order_id, "contracts": int(contracts), "px": str(px)},
    )


def _reserve_closed_port(ctx) -> int:
    """占用但不 listen 的回环端口：连接必被拒绝（真实网络不可达）。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    ctx.closed_sockets.append(sock)
    return int(sock.getsockname()[1])


def _scan_target(ctx) -> dict[str, int]:
    """只处理本场景的目标保护（设置轮转游标避免处理其它场景的历史保护）。"""
    current = _protection(ctx)
    assert str(current["status"]).upper() not in ("CLOSED", "VOIDED"), current
    protection._protection_scan_cursor_id = int(ctx.protection_id) - 1
    counts = protection.run_protection_scan(ctx.conn, limit=1)
    assert counts.get("errors", 0) == 0, counts
    return counts


def _scan_any(ctx) -> dict[str, int]:
    """零持仓/终态收敛后的扫描（允许保护已 CLOSED/VOIDED）。"""
    protection._protection_scan_cursor_id = int(ctx.protection_id) - 1
    counts = protection.run_protection_scan(ctx.conn, limit=1)
    assert counts.get("errors", 0) == 0, counts
    return counts


def _cancel_fake_trigger(ctx, ord_id) -> None:
    """经替身控制 API 模拟交易所侧外部撤单（不写本地业务表）。"""
    body = _fake_control(ctx, "/__control/cancel-trigger-order", {"ordId": str(ord_id)})
    assert body.get("cancelled") is True, body


def _fake_post_count(ctx, path: str) -> int:
    state = _fake_state(ctx)
    return sum(
        1
        for item in (state.get("requestsSeen") or [])
        if item.get("method") == "POST" and item.get("path") == path
    )


def _context_ids(ctx) -> dict:
    return {
        name: getattr(ctx, name)
        for name in (
            "protection_id",
            "protection_public_id",
            "task_id",
            "account_id",
            "entry_order_id",
            "java_base_url",
            "task_public_id",
            "account_public_id",
            "user_token",
        )
    }


def _java_action(ctx, body: dict) -> dict:
    path = (
        f"/api/v1/trade-tasks/{ctx.task_public_id}"
        f"/protections/{ctx.protection_public_id}/actions"
    )
    url = ctx.java_base_url + path
    response = httpx.post(
        url,
        json=body,
        headers={"Authorization": f"Bearer {ctx.user_token}"},
        timeout=30,
    )
    print(
        f"[cross-language] POST {url} -> {response.status_code} "
        f"{_one_line_log(response.text)}",
        flush=True,
    )
    assert response.status_code == 200, (response.status_code, response.text)
    return response.json()


class _SeamFaultServer:
    """真实套接字故障服务（仅内部保护动作接口；不 monkeypatch 传输层）。"""

    def __init__(self) -> None:
        self.mode = "ok"
        self.delay_sec = 1.2
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _SeamFaultHandler)
        self._httpd.daemon_threads = True
        self._httpd.seam = self  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def set_mode(self, mode: str) -> None:
        with self._lock:
            self.mode = mode

    def record(self, payload: dict) -> None:
        with self._lock:
            self.requests.append(
                {
                    "action": payload.get("action"),
                    "protectionPublicId": payload.get("protectionPublicId"),
                    "idempotencyKey": payload.get("idempotencyKey"),
                }
            )

    def snapshot(self) -> tuple[str, float]:
        with self._lock:
            return self.mode, self.delay_sec

    def action_requests(self) -> list[dict]:
        with self._lock:
            return list(self.requests)

    def start(self) -> "_SeamFaultServer":
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._httpd.serve_forever,
                name="r30-cross-seam",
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


class _SeamFaultHandler(BaseHTTPRequestHandler):
    server_version = "R30CrossSeam/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def _disconnect(self) -> None:
        self.close_connection = True
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def do_POST(self) -> None:  # noqa: N802
        seam: _SeamFaultServer = self.server.seam  # type: ignore[attr-defined]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        seam.record(payload)
        if self.path != "/internal/v1/execution/protections/actions":
            self._send(404, b'{"code":"NOT_FOUND"}')
            return
        mode, delay_sec = seam.snapshot()
        if mode == "read_timeout":
            self.close_connection = True
            time.sleep(delay_sec)
            self._send(
                200,
                b'{"applied":true,"code":"CLOSE_SUBMITTED","retryable":false,'
                b'"statusBefore":"FALLBACK_CLOSE","statusAfter":"FALLBACK_CLOSE",'
                b'"orderPublicId":null}',
            )
            return
        if mode == "disconnect":
            self._disconnect()
            return
        if mode == "http_500":
            self._send(500, b"internal server error", "text/plain")
            return
        self._send(
            200,
            b'{"applied":true,"code":"CLOSE_SUBMITTED","retryable":false,'
            b'"statusBefore":"FALLBACK_CLOSE","statusAfter":"FALLBACK_CLOSE",'
            b'"orderPublicId":null}',
        )


def _claim_and_process(ctx, order_id: int) -> None:
    claimed = db.claim_one(ctx.conn, "r29-cross-language")
    assert claimed is not None, f"order {order_id} was not claimable as NEW"
    assert int(claimed["id"]) == int(order_id), (
        f"claimed order {claimed['id']} expected {order_id}"
    )
    try:
        engine.process_order(ctx.conn, claimed)
    finally:
        db.release_order_claim(ctx.conn, int(claimed["id"]))


def _submit_and_fill(ctx, order_id: int, *, contracts: int, px: str = "100000") -> None:
    intent_before = _intent_for_order(ctx, order_id)
    assert intent_before["state"] == "PENDING", intent_before
    cl_ord_id = str(intent_before["client_order_id"])

    _claim_and_process(ctx, order_id)

    intent_open = _intent_for_order(ctx, order_id)
    assert intent_open["state"] == "OPEN", intent_open
    order_submitted = _order(ctx, order_id)
    assert order_submitted["status"] == "SUBMITTED", order_submitted

    _fill_fake_order(ctx, cl_ord_id, contracts, px)
    real_execution.reconcile_real_intents(ctx.conn, limit=200)

    intent_final = _intent_for_order(ctx, order_id)
    assert intent_final["state"] == "FILLED", intent_final
    assert D(str(intent_final["filled_contracts"])) == D(str(int(contracts)))
    order_final = _order(ctx, order_id)
    assert order_final["status"] == "FILLED", order_final


def _java_rest(ctx, method: str, path: str, body: dict | None = None) -> dict:
    url = ctx.java_base_url + path
    response = httpx.request(
        method,
        url,
        json=body,
        headers={"Authorization": f"Bearer {ctx.user_token}"},
        timeout=30,
    )
    print(
        f"[cross-language] {method} {url} -> {response.status_code} "
        f"{_one_line_log(response.text)}",
        flush=True,
    )
    assert response.status_code == 201, (response.status_code, response.text)
    return response.json()


def _create_rest_close(ctx, quantity: str | None = None) -> tuple[int, dict, dict]:
    positions = _task_position_rows(ctx)
    assert len(positions) == 1, positions
    body: dict = {
        "positionId": int(positions[0]["id"]),
        "direction": str(positions[0]["direction"]),
    }
    if quantity is not None:
        body["quantity"] = str(quantity)
    path = (
        f"/api/v1/paper/accounts/{ctx.account_public_id}"
        f"/positions/{BTC_INSTRUMENT}/close"
    )
    data = _java_rest(ctx, "POST", path, body)
    order_rows = _rows(
        ctx,
        "SELECT * FROM orders WHERE public_id = %s::uuid",
        (str(data["publicId"]),),
    )
    assert len(order_rows) == 1, data
    order = order_rows[0]
    assert order["position_effect"] == "CLOSE", order
    assert order["status"] == "NEW", order
    assert str(order["order_source"]).upper() != "PROTECTION", order
    intent = _intent_for_order(ctx, int(order["id"]))
    assert intent["state"] == "PENDING", intent
    return int(order["id"]), order, intent


def _prepare_entry_position(ctx, *, contracts: int = 10) -> dict:
    # 不 reset 替身（避免 ordId 复用与 order_submit_intents.venue_order_id 唯一索引冲突）；
    # 仅清空交易所持仓视图，保证本场景入场准入的交易所快照干净。
    _set_fake_positions(ctx, 0)
    entry_intent = _intent_for_order(ctx, ctx.entry_order_id)
    assert entry_intent["position_effect"] == "OPEN", entry_intent
    assert entry_intent["state"] == "PENDING", entry_intent

    _submit_and_fill(ctx, ctx.entry_order_id, contracts=contracts, px="100000")
    positions = _task_position_rows(ctx)
    assert len(positions) == 1, positions
    expected_qty = D(int(contracts)) * CONTRACT_VALUE
    assert D(str(positions[0]["quantity"])) == expected_qty, positions[0]
    assert str(positions[0]["direction"]).upper() == "LONG", positions[0]
    # 交易所持仓视图与本地持仓保持一致（真实 Java 平仓/兜底预检会核对）。
    _set_fake_positions(ctx, contracts)
    return positions[0]


def _fail_stop_loss_and_retry_cycles(ctx) -> None:
    """注入止损可重试拒绝，推进前 3 次重试至 RETRY_WAIT（retry_count=3）。"""
    _set_trigger_behavior(ctx, "reject:31")
    for expected_retry in (1, 2, 3):
        counts = _scan_target(ctx)
        assert counts.get("retry_scheduled", 0) >= 1, counts
        current = _protection(ctx)
        assert current["status"] == "RETRY_WAIT", current
        assert int(current["retry_count"]) == expected_retry, current
    legs = _legs(ctx)
    assert len(legs) == 3, legs
    assert all(
        leg["leg_type"] == "STOP_LOSS" and leg["status"] == "REJECTED"
        for leg in legs
    ), legs
    assert [int(leg["attempt_no"]) for leg in legs] == [1, 2, 3], legs


def _assert_no_trigger_orders_pending(ctx) -> None:
    state = _fake_state(ctx)
    assert state["triggerOrders"] == [], state["triggerOrders"]


# ---------------------------------------------------------------------------
# 场景 1：全仓成功 CLOSE_SUBMITTED
# ---------------------------------------------------------------------------


def test_r29_cross_language_fallback_close_submitted(env):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)
    _assert_no_trigger_orders_pending(ctx)

    counts = _scan_target(ctx)
    assert counts["fallback_requested"] == 1, counts
    assert counts["fallbacks_submitted"] == 1, counts

    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is not None, p
    close_order_id = int(p["fallback_order_id"])
    assert p["fallback_requested_at"] is not None
    assert p["cancel_requested_at"] is not None

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["actor"] == "SYSTEM", action
    assert action["action"] == "FALLBACK_CLOSE", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["status"] == "APPLIED", action
    assert action["result"]["applied"] is True, action["result"]
    assert action["result"]["code"] == "CLOSE_SUBMITTED", action["result"]

    outcome_events = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome_events) == 1, outcome_events
    assert outcome_events[0]["detail"]["applied"] is True
    assert outcome_events[0]["detail"]["code"] == "CLOSE_SUBMITTED"
    assert outcome_events[0]["detail"]["orderPublicId"] == str(
        action["result"]["orderPublicId"]
    )
    assert len(_events(ctx, "fallback_submitted")) == 1  # Java 侧
    assert len(_events(ctx, "retry_exhausted")) == 1

    closes = _non_protection_close_orders(ctx)
    assert len(closes) == 1, closes
    assert int(closes[0]["id"]) == close_order_id
    assert closes[0]["status"] == "NEW", closes[0]
    assert D(str(closes[0]["quantity"])) == D("0.01")
    close_intent = _intent_for_order(ctx, close_order_id)
    assert close_intent["state"] == "PENDING", close_intent
    assert D(str(close_intent["contracts"])) == D("10")

    _submit_and_fill(ctx, close_order_id, contracts=10, px="100000")
    assert _task_position_rows(ctx) == []
    _set_fake_positions(ctx, 0)

    counts2 = _scan_target(ctx)
    assert counts2["closed"] == 1, counts2
    p_final = _protection(ctx)
    assert p_final["status"] == "CLOSED", p_final
    assert p_final["closed_at"] is not None
    assert len(_events(ctx, "fallback_filled")) == 1
    assert len(_events(ctx, "closed")) == 1
    assert len(_events(ctx, "fallback_failed")) == 0
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0

    orders = _task_orders(ctx)
    assert len(orders) == 2, orders  # 入场 + 唯一全平单
    intents = _task_intents(ctx)
    assert len(intents) == 2 and all(i["state"] == "FILLED" for i in intents)
    assert _fills_count(ctx) == 2
    assert len(_action_rows(ctx)) == 1


# ---------------------------------------------------------------------------
# 场景 2：全仓在途 EXISTING_CLOSE
# ---------------------------------------------------------------------------


def test_r29_cross_language_existing_close_full_in_flight(env, monkeypatch):
    """真实 REST 全平单在途 → 真实 Java 返回 EXISTING_CLOSE（不新建第二张全平单）。

    时序说明：重试耗尽与首次自动派发在真实扫描中同轮发生。为让“全平单在途”出现在
    首次成功派发前，这里先指向不可达回环端口让该次派发按真实网络失败保留动作 PENDING
    （fallback_retry_scheduled），再用真实 REST 下全平单（置保护撤腿闩锁且订单在途），
    恢复真实 Java 地址后再次派发得到 EXISTING_CLOSE。Java 侧动作行回放同一幂等键。
    """
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    closed_port = _reserve_closed_port(ctx)
    monkeypatch.setenv(
        "TRADEPULSE_RISK_API_BASE_URL", f"http://127.0.0.1:{closed_port}"
    )
    counts4 = _scan_target(ctx)
    assert counts4.get("fallback_unavailable") == 1, counts4
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is None
    actions = _action_rows(ctx)
    assert len(actions) == 1 and actions[0]["status"] == "PENDING", actions
    assert len(_events(ctx, "fallback_retry_scheduled")) == 1

    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", ctx.java_base_url)

    rest_order_id, rest_order, _rest_intent = _create_rest_close(ctx, quantity=None)
    assert D(str(rest_order["quantity"])) == D("0.01")
    p = _protection(ctx)
    assert p["cancel_requested_at"] is not None, p  # 真实 REST 全平置闩锁

    counts5 = _scan_target(ctx)
    assert counts5.get("fallbacks_submitted", 0) == 1, counts5
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert int(p["fallback_order_id"]) == rest_order_id, p

    action = _action_rows(ctx)[0]
    assert action["status"] == "APPLIED", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["result"]["applied"] is True, action["result"]
    assert action["result"]["code"] == "EXISTING_CLOSE", action["result"]
    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is True
    assert outcome[0]["detail"]["code"] == "EXISTING_CLOSE"
    assert outcome[0]["detail"]["ordersId"] == rest_order_id
    assert len(_events(ctx, "fallback_existing_close")) == 1  # Java 侧
    assert len(_events(ctx, "fallback_submitted")) == 0
    assert len(_events(ctx, "fallback_failed")) == 0

    closes = _non_protection_close_orders(ctx)
    assert len(closes) == 1, closes  # 未新建第二张全平单
    assert int(closes[0]["id"]) == rest_order_id

    _submit_and_fill(ctx, rest_order_id, contracts=10, px="100000")
    assert _task_position_rows(ctx) == []
    _set_fake_positions(ctx, 0)

    counts6 = _scan_target(ctx)
    assert counts6["closed"] == 1, counts6
    p_final = _protection(ctx)
    assert p_final["status"] == "CLOSED", p_final
    assert len(_events(ctx, "fallback_filled")) == 1
    assert len(_events(ctx, "closed")) == 1
    orders = _task_orders(ctx)
    assert len(orders) == 2, orders
    intents = _task_intents(ctx)
    assert len(intents) == 2 and all(i["state"] == "FILLED" for i in intents)
    assert _fills_count(ctx) == 2


# ---------------------------------------------------------------------------
# 场景 3：部分平仓在途 PARTIAL_CLOSE_IN_FLIGHT → 补发 CLOSE_SUBMITTED
# ---------------------------------------------------------------------------


def test_r29_cross_language_partial_close_in_flight_then_submitted(env):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    partial_order_id, partial_order, partial_intent = _create_rest_close(
        ctx, quantity="0.002"
    )
    assert D(str(partial_order["quantity"])) == D("0.002")
    assert D(str(partial_intent["contracts"])) == D("2")
    p = _protection(ctx)
    assert p["cancel_requested_at"] is None, p  # 部分平仓不置撤腿闩锁

    counts4 = _scan_target(ctx)
    assert counts4.get("fallback_retry_scheduled", 0) == 1, counts4
    assert counts4.get("fallbacks_submitted", 0) == 0, counts4
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is None

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "PENDING", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert int(action["result"]["attempts"]) == 1
    assert action["result"]["lastCode"] == "PARTIAL_CLOSE_IN_FLIGHT", action["result"]
    assert action["result"]["lastRetryable"] is True, action["result"]

    retry_events = _events(ctx, "fallback_retry_scheduled")
    assert len(retry_events) == 1, retry_events
    assert retry_events[0]["detail"]["code"] == "PARTIAL_CLOSE_IN_FLIGHT"
    assert retry_events[0]["detail"]["retryable"] is True
    assert len(_events(ctx, "fallback_submitted")) == 0  # Java 可重试冲突零持久化
    assert len(_events(ctx, "fallback_failed")) == 0
    closes = _non_protection_close_orders(ctx)
    assert [int(o["id"]) for o in closes] == [partial_order_id]

    # 推进部分平仓成交：持仓 0.01 → 0.008
    _submit_and_fill(ctx, partial_order_id, contracts=2, px="100000")
    positions = _task_position_rows(ctx)
    assert len(positions) == 1, positions
    assert D(str(positions[0]["quantity"])) == D("0.008"), positions[0]
    _set_fake_positions(ctx, 8)

    # 再次派发：为剩余 0.008（8 张）新建唯一全平单
    counts5 = _scan_target(ctx)
    assert counts5.get("fallbacks_submitted", 0) == 1, counts5
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is not None, p
    full_order_id = int(p["fallback_order_id"])
    assert full_order_id != partial_order_id
    full_order = _order(ctx, full_order_id)
    assert D(str(full_order["quantity"])) == D("0.008"), full_order
    assert full_order["status"] == "NEW", full_order
    full_intent = _intent_for_order(ctx, full_order_id)
    assert full_intent["state"] == "PENDING", full_intent
    assert D(str(full_intent["contracts"])) == D("8"), full_intent

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "APPLIED", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["result"]["applied"] is True, action["result"]
    assert action["result"]["code"] == "CLOSE_SUBMITTED", action["result"]
    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is True
    assert outcome[0]["detail"]["code"] == "CLOSE_SUBMITTED"
    assert outcome[0]["detail"]["ordersId"] == full_order_id
    assert len(_events(ctx, "fallback_submitted")) == 1

    closes = _non_protection_close_orders(ctx)
    assert len(closes) == 2, closes  # 部分 0.002 + 全平剩余 0.008
    full_closes = [o for o in closes if D(str(o["quantity"])) == D("0.008")]
    assert len(full_closes) == 1, closes
    assert int(full_closes[0]["id"]) == full_order_id
    assert int(_action_rows(ctx)[0]["id"]) == int(action["id"])

    _submit_and_fill(ctx, full_order_id, contracts=8, px="100000")
    assert _task_position_rows(ctx) == []
    _set_fake_positions(ctx, 0)

    counts6 = _scan_target(ctx)
    assert counts6["closed"] == 1, counts6
    p_final = _protection(ctx)
    assert p_final["status"] == "CLOSED", p_final
    assert len(_events(ctx, "fallback_filled")) == 1
    assert len(_events(ctx, "closed")) == 1
    assert len(_events(ctx, "fallback_failed")) == 0
    orders = _task_orders(ctx)
    assert len(orders) == 3, orders  # 入场 + 部分平仓 + 唯一全平单
    intents = _task_intents(ctx)
    assert len(intents) == 3 and all(i["state"] == "FILLED" for i in intents)
    assert _fills_count(ctx) == 3
    assert len(_action_rows(ctx)) == 1


# ---------------------------------------------------------------------------
# 场景 4：PENDING 期间持仓经另一条真实路径归零 → NO_POSITION
# ---------------------------------------------------------------------------


def test_r29_cross_language_no_position(env, monkeypatch):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    closed_port = _reserve_closed_port(ctx)
    monkeypatch.setenv(
        "TRADEPULSE_RISK_API_BASE_URL", f"http://127.0.0.1:{closed_port}"
    )
    counts4 = _scan_target(ctx)
    assert counts4.get("fallback_unavailable") == 1, counts4
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is None
    actions = _action_rows(ctx)
    assert len(actions) == 1 and actions[0]["status"] == "PENDING", actions
    assert len(_events(ctx, "fallback_retry_scheduled")) == 1

    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", ctx.java_base_url)

    # 另一条真实路径（真实 REST 全平 + 提交器成交 + 对账）把本地持仓归零。
    rest_order_id, _rest_order, _rest_intent = _create_rest_close(ctx, quantity=None)
    _submit_and_fill(ctx, rest_order_id, contracts=10, px="100000")
    assert _task_position_rows(ctx) == []
    _set_fake_positions(ctx, 0)

    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert _action_rows(ctx)[0]["status"] == "PENDING"

    # 扫描入口在本地零持仓时会直接收尾，因此直接调用生产派发函数向真实 Java 发起
    # 本次 HTTP（真实 Java 返回 200 + NO_POSITION）；随后再由真实扫描收敛 CLOSED。
    counts = protection._empty_counts()
    protection._dispatch_fallback_action(
        ctx.conn,
        int(ctx.protection_id),
        now=datetime.now(timezone.utc),
        counts=counts,
    )

    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p  # NO_POSITION 不改保护状态
    assert p["fallback_order_id"] is None, p

    action = _action_rows(ctx)[0]
    assert action["status"] == "REJECTED", action
    assert action["error_code"] == "NO_POSITION", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["result"]["applied"] is False, action["result"]
    assert action["result"]["code"] == "NO_POSITION", action["result"]
    assert action["applied_at"] is None, action

    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is False
    assert outcome[0]["detail"]["code"] == "NO_POSITION"
    assert outcome[0]["detail"]["localPosition"] == "0"
    assert len(_events(ctx, "fallback_no_position")) == 1  # Java 侧
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0

    counts2 = _scan_target(ctx)
    assert counts2["closed"] == 1, counts2
    p_final = _protection(ctx)
    assert p_final["status"] == "CLOSED", p_final
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "closed")) == 1
    orders = _task_orders(ctx)
    assert len(orders) == 2, orders  # 入场 + 真实 REST 全平，无兜底新单
    assert len(_action_rows(ctx)) == 1


# ---------------------------------------------------------------------------
# 场景 5：明确失败（无现价 MARK_PRICE_UNAVAILABLE）
# ---------------------------------------------------------------------------


def test_r29_cross_language_definitive_failure(env):
    ctx = env
    phase = os.environ.get("R29_PHASE", "full").strip().lower()
    assert phase in ("prepare", "dispatch"), phase

    if phase == "prepare":
        _prepare_entry_position(ctx, contracts=10)
        _fail_stop_loss_and_retry_cycles(ctx)
        p = _protection(ctx)
        assert p["status"] == "RETRY_WAIT" and int(p["retry_count"]) == 3, p
        assert _task_position_rows(ctx), "position must remain open for dispatch phase"
        state = _fake_state(ctx)
        assert state["positions"] == [
            {"instId": DEEPCOIN_INST, "pos": "10", "posSide": "long"}
        ], state["positions"]
        return

    # dispatch 阶段：JUnit 已清除 BTC K 线；保护仍为 RETRY_WAIT(retry_count=3)。
    p = _protection(ctx)
    assert p["status"] == "RETRY_WAIT" and int(p["retry_count"]) == 3, p
    positions = _task_position_rows(ctx)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.01")
    state = _fake_state(ctx)
    assert state["positions"] == [
        {"instId": DEEPCOIN_INST, "pos": "10", "posSide": "long"}
    ], state["positions"]

    counts = _scan_target(ctx)
    assert counts.get("fallback_failed", 0) == 1, counts

    p = _protection(ctx)
    assert p["status"] == "MANUAL_REVIEW", p
    assert p["last_error"] == "FALLBACK_REJECTED", p
    assert "MARK_PRICE_UNAVAILABLE" in str(p["last_detail"]), p
    assert p["fallback_order_id"] is None, p

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "FAILED", action
    assert action["error_code"] == "MARK_PRICE_UNAVAILABLE", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["result"]["applied"] is False, action["result"]
    assert action["result"]["code"] == "MARK_PRICE_UNAVAILABLE", action["result"]

    assert len(_events(ctx, "fallback_failed")) == 1  # Java 侧
    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is False
    assert outcome[0]["detail"]["code"] == "MARK_PRICE_UNAVAILABLE"
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0

    orders = _task_orders(ctx)
    assert len(orders) == 1, orders  # 仅入场单，无平仓单
    intents = _task_intents(ctx)
    assert len(intents) == 1 and intents[0]["state"] == "FILLED"

    # 再次扫描：明确失败不重试
    _scan_target(ctx)
    assert len(_action_rows(ctx)) == 1
    assert _action_rows(ctx)[0]["status"] == "FAILED"
    assert len(_events(ctx, "fallback_dispatch_outcome")) == 1
    assert len(_events(ctx, "fallback_failed")) == 1
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0


# ---------------------------------------------------------------------------
# 场景 6：内部接口不可达
# ---------------------------------------------------------------------------


def test_r29_cross_language_unreachable(env, monkeypatch):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    closed_port = _reserve_closed_port(ctx)
    monkeypatch.setenv(
        "TRADEPULSE_RISK_API_BASE_URL", f"http://127.0.0.1:{closed_port}"
    )
    counts = _scan_target(ctx)
    assert counts.get("fallback_unavailable") == 1, counts
    assert counts.get("fallbacks_submitted", 0) == 0, counts

    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is None, p

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "PENDING", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert int(action["result"]["attempts"]) == 1, action["result"]
    assert "ConnectError" in str(action["result"]["lastError"]), action["result"]
    assert action["result"]["nextRetryAt"], action["result"]

    retry_events = _events(ctx, "fallback_retry_scheduled")
    assert len(retry_events) == 1, retry_events
    assert retry_events[0]["detail"]["unavailable"] is True
    assert retry_events[0]["detail"]["retryable"] is False
    assert "ConnectError" in str(retry_events[0]["detail"]["reason"])
    assert len(_events(ctx, "fallback_dispatch_outcome")) == 0
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0
    assert len(_events(ctx, "fallback_failed")) == 0

    orders = _task_orders(ctx)
    assert len(orders) == 1, orders  # 未建全平单
    intents = _task_intents(ctx)
    assert len(intents) == 1 and intents[0]["state"] == "FILLED"
    positions = _task_position_rows(ctx)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.01")
    assert len(_legs(ctx)) == 4


# ---------------------------------------------------------------------------
# 场景 7：内部令牌错误（401/403 永久失败）
# ---------------------------------------------------------------------------


def test_r29_cross_language_wrong_token(env, monkeypatch):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", "r29-wrong-internal-token")
    counts = _scan_target(ctx)
    assert counts.get("fallback_dispatch_failed", 0) == 1, counts
    assert counts.get("fallbacks_submitted", 0) == 0, counts

    p = _protection(ctx)
    assert p["status"] == "MANUAL_REVIEW", p
    assert p["last_error"] == "FALLBACK_REJECTED", p
    assert p["fallback_order_id"] is None, p

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "FAILED", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["error_code"] in ("UNAUTHORIZED", "HTTP_401"), action
    assert action["result"]["applied"] is False, action["result"]
    assert action["result"]["code"] in ("UNAUTHORIZED", "HTTP_401"), action["result"]

    failed_events = _events(ctx, "fallback_dispatch_failed")
    assert len(failed_events) == 1, failed_events
    assert failed_events[0]["detail"]["httpStatus"] == 401
    assert failed_events[0]["detail"]["code"] in ("UNAUTHORIZED", "HTTP_401")
    assert len(_events(ctx, "naked_alert")) == 1
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0
    assert len(_events(ctx, "fallback_failed")) == 0  # Java 未进入业务处理

    orders = _task_orders(ctx)
    assert len(orders) == 1, orders  # 未建全平单
    intents = _task_intents(ctx)
    assert len(intents) == 1 and intents[0]["state"] == "FILLED"
    positions = _task_position_rows(ctx)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.01")

    # 再次扫描不得重试永久失败
    _scan_target(ctx)
    assert len(_action_rows(ctx)) == 1
    assert _action_rows(ctx)[0]["status"] == "FAILED"
    assert len(_events(ctx, "fallback_dispatch_failed")) == 1
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0


# ---------------------------------------------------------------------------
# 场景 8（R30 F-85）：真实套接字内部接口读超时 / 断开 / 5xx 均为可重试
# ---------------------------------------------------------------------------


def test_r30_cross_language_transport_faults(env, monkeypatch):
    """真实套接字故障（读超时/连接后断开/5xx）下动作保持 PENDING、不重复下单。

    服务为真实回环 TCP HTTP 服务（非 monkeypatch 传输层）；每次扫描经公共
    ``run_protection_scan`` 路径派发同一幂等键 ``auto-fallback-1``。
    """
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)
    baseline_trigger_posts = _fake_post_count(ctx, "/deepcoin/trade/trigger-order")
    assert baseline_trigger_posts >= 3, baseline_trigger_posts
    trigger_posts_after_failure = baseline_trigger_posts
    baseline_order_posts = _fake_post_count(ctx, "/deepcoin/trade/order")

    server = _SeamFaultServer().start()
    try:
        monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", server.base_url)
        stages = (
            ("read_timeout", "0.4"),
            ("disconnect", "5"),
            ("http_500", "5"),
        )
        for index, (mode, timeout) in enumerate(stages, start=1):
            server.set_mode(mode)
            monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", timeout)
            counts = _scan_target(ctx)
            assert counts["errors"] == 0, (mode, counts)
            assert counts.get("fallback_requested", 0) == (1 if index == 1 else 0), (
                mode,
                counts,
            )
            assert counts.get("fallback_unavailable", 0) == 1, (mode, counts)
            assert counts.get("fallbacks_submitted", 0) == 0, (mode, counts)
            p = _protection(ctx)
            assert p["status"] == "FALLBACK_CLOSE", (mode, p)
            assert p["fallback_order_id"] is None, (mode, p)
            assert p["closed_at"] is None, (mode, p)
            actions = _action_rows(ctx)
            assert len(actions) == 1, (mode, actions)
            action = actions[0]
            assert action["status"] == "PENDING", (mode, action)
            assert action["status"] != "APPLIED", (mode, action)
            assert action["applied_at"] is None, (mode, action)
            assert action["idempotency_key"] == "auto-fallback-1", action
            result = action["result"] or {}
            assert int(result.get("attempts") or 0) == index, (mode, result)
            assert len(_events(ctx, "fallback_filled")) == 0, mode
            assert len(_events(ctx, "fallback_dispatch_outcome")) == 0, mode
            assert len(_events(ctx, "fallback_submitted")) == 0, mode
            assert len(_events(ctx, "fallback_failed")) == 0, mode
            orders = _task_orders(ctx)
            assert len(orders) == 1, (mode, orders)
            intents = _task_intents(ctx)
            assert len(intents) == 1, (mode, intents)
            legs = _legs(ctx)
            assert len(legs) == 4, (mode, legs)
            assert all(
                leg["leg_type"] == "STOP_LOSS"
                and leg["status"] == "REJECTED"
                and int(leg["attempt_no"]) == pos
                for pos, leg in enumerate(legs, start=1)
            ), (mode, legs)
            # 仅首轮重试耗尽新增第 4 条被拒止损腿；后续故障扫描不新增任何单
            if index == 1:
                trigger_posts_after_failure = baseline_trigger_posts + 1
            assert (
                _fake_post_count(ctx, "/deepcoin/trade/trigger-order")
                == trigger_posts_after_failure
            ), mode
            assert _fake_post_count(ctx, "/deepcoin/trade/order") == baseline_order_posts, mode
            server_reqs = server.action_requests()
            assert len(server_reqs) == index, (mode, server_reqs)
            assert all(
                req["idempotencyKey"] == "auto-fallback-1"
                and req["action"] == "FALLBACK_CLOSE"
                for req in server_reqs
            ), (mode, server_reqs)
        retry_events = _events(ctx, "fallback_retry_scheduled")
        assert len(retry_events) == 3, retry_events
        assert [event["detail"]["attempts"] for event in retry_events] == [1, 2, 3]
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# 场景 9（R30 F-86）：真实 Java 返回 NO_POSITION 且扫描开始时 Python 本地仓非零
# ---------------------------------------------------------------------------


def test_r30_cross_language_no_position_local_positive(env):
    """时序构造：扫描开始时本地持仓为正；转发内部动作请求前经真实 REST 全平并成交归零，
    真实 Java 随后返回 NO_POSITION；Python 动作 REJECTED/NO_POSITION、不记 APPLIED、
    无 fallback_filled，后续零持仓扫描收敛 CLOSED。"""
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)
    hooks: list[int] = []

    def close_before_dispatch() -> None:
        hooks.append(1)
        assert len(hooks) == 1
        child = CrossContext(db.connect(), **_context_ids(ctx))
        try:
            rest_order_id, rest_order, _rest_intent = _create_rest_close(
                child, quantity=None
            )
            assert D(str(rest_order["quantity"])) == D("0.01")
            _submit_and_fill(child, rest_order_id, contracts=10, px="100000")
            assert _task_position_rows(child) == []
            _set_fake_positions(child, 0)
        finally:
            child.conn.close()

    _set_pre_protection_action_hook(close_before_dispatch)
    try:
        counts = _scan_target(ctx)
    finally:
        _set_pre_protection_action_hook(None)
    assert hooks == [1], hooks
    assert counts["errors"] == 0, counts

    p = _protection(ctx)
    assert p["status"] == "CLOSED", p
    assert p["closed_at"] is not None, p
    assert p["fallback_order_id"] is None, p
    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "REJECTED", action
    assert action["error_code"] == "NO_POSITION", action
    assert action["applied_at"] is None, action
    assert action["idempotency_key"] == "auto-fallback-1", action
    result = action["result"] or {}
    assert result.get("applied") is False, result
    assert result.get("code") == "NO_POSITION", result
    assert result.get("orderPublicId") is None, result

    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is False
    assert outcome[0]["detail"]["code"] == "NO_POSITION"
    assert outcome[0]["detail"]["localPosition"] == "0"
    assert len(_events(ctx, "fallback_no_position")) == 1  # Java 侧
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0
    assert len(_events(ctx, "fallback_failed")) == 0

    closes = _non_protection_close_orders(ctx)
    assert len(closes) == 1, closes
    assert closes[0]["status"] == "FILLED", closes[0]
    assert D(str(closes[0]["quantity"])) == D("0.01"), closes[0]
    assert _task_position_rows(ctx) == []
    orders = _task_orders(ctx)
    assert len(orders) == 2, orders  # 入场 + 真实 REST 全平，无兜底新单
    intents = _task_intents(ctx)
    assert len(intents) == 2 and all(i["state"] == "FILLED" for i in intents)
    assert _fills_count(ctx) == 2

    assert len(_events(ctx, "closed")) == 1
    assert len(_legs(ctx)) == 4
    assert all(
        leg["leg_type"] == "STOP_LOSS"
        and leg["status"] == "REJECTED"
        and int(leg["attempt_no"]) == pos
        for pos, leg in enumerate(_legs(ctx), start=1)
    ), _legs(ctx)

    # 后续零持仓扫描：状态与事件保持一致（CLOSED、无 fallback_filled、无新单/新动作）
    _scan_any(ctx)
    p_final = _protection(ctx)
    assert p_final["status"] == "CLOSED", p_final
    assert p_final["closed_at"] is not None, p_final
    assert p_final["fallback_order_id"] is None, p_final
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "closed")) == 1
    assert len(_action_rows(ctx)) == 1
    assert _action_rows(ctx)[0]["status"] == "REJECTED"
    assert len(_task_orders(ctx)) == 2


# ---------------------------------------------------------------------------
# 场景 10（R30-7）：真实 REST REARM → 新代次 clOrdId 实际挂单
# ---------------------------------------------------------------------------


def test_r30_cross_language_rearm_new_generation(env):
    """真实 REST REARM 后新代次双腿 attempt_no 递增、clOrdId 不同并实际挂到替身。"""
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    # 前一场景可能注入过全局触发单拒绝行为；本场景需要正常挂上双腿。
    _set_trigger_behavior(ctx, "accept")
    baseline_trigger_posts = _fake_post_count(ctx, "/deepcoin/trade/trigger-order")

    counts1 = _scan_target(ctx)
    assert counts1["errors"] == 0, counts1
    assert counts1.get("attached", 0) == 1, counts1
    p = _protection(ctx)
    assert p["status"] == "ATTACHED", p
    legs1 = _legs(ctx)
    assert len(legs1) == 2, legs1
    assert {leg["leg_type"] for leg in legs1} == {"STOP_LOSS", "TAKE_PROFIT"}
    assert all(leg["status"] == "OPEN" for leg in legs1), legs1
    assert _fake_post_count(ctx, "/deepcoin/trade/trigger-order") == baseline_trigger_posts + 2

    # 真实 REST：切换仅告警模式（保持 ATTACHED），避免重试耗尽触发 FULL_CLOSE 自动兜底
    accepted = _java_action(
        ctx,
        {"action": "ACCEPT_ALERT_ONLY", "reason": "R30 REARM 场景：切换仅告警"},
    )
    assert accepted["outcome"] == "ALERT_ONLY_ACCEPTED", accepted
    assert accepted["statusAfter"] == "ATTACHED", accepted
    p = _protection(ctx)
    assert p["status"] == "ATTACHED", p
    assert str(p["fallback_mode"]).upper() == "ALERT_ONLY", p

    # 外部撤销第一代双腿 → 下一轮外部撤腿重试并挂第二代
    for leg in legs1:
        _cancel_fake_trigger(ctx, leg["venue_order_id"])
    counts2 = _scan_target(ctx)
    assert counts2["errors"] == 0, counts2
    legs2 = _legs(ctx)
    assert len(legs2) == 4, legs2
    gen1_ids = {int(leg["id"]) for leg in legs1}
    for leg in legs1:
        current = next(l for l in legs2 if int(l["id"]) == int(leg["id"]))
        assert current["status"] == "CANCELLED", current
    gen2 = [leg for leg in legs2 if int(leg["id"]) not in gen1_ids]
    assert len(gen2) == 2, gen2
    assert all(
        leg["status"] == "OPEN" and int(leg["attempt_no"]) == 2 for leg in gen2
    ), gen2
    assert _fake_post_count(ctx, "/deepcoin/trade/trigger-order") == baseline_trigger_posts + 4

    # 外部撤销第二代双腿 → 重试耗尽进入 ALERT_ONLY（REARMABLE），旧腿全部保持终态
    for leg in gen2:
        _cancel_fake_trigger(ctx, leg["venue_order_id"])
    counts3 = _scan_target(ctx)
    assert counts3["errors"] == 0, counts3
    p = _protection(ctx)
    assert p["status"] == "ALERT_ONLY", p
    assert p["fallback_order_id"] is None, p
    assert p["cancel_requested_at"] is None, p
    legs3 = _legs(ctx)
    assert len(legs3) == 4, legs3
    assert all(leg["status"] == "CANCELLED" for leg in legs3), [
        (leg["leg_type"], leg["attempt_no"], leg["status"]) for leg in legs3
    ]
    assert len(_task_position_rows(ctx)) == 1
    assert _fake_post_count(ctx, "/deepcoin/trade/trigger-order") == baseline_trigger_posts + 4
    old_client_ids = {leg["client_order_id"] for leg in legs3}
    old_leg_ids = {int(leg["id"]) for leg in legs3}

    # 真实 REST REARM → REARMED、状态 ATTACHING
    rearm = _java_action(
        ctx,
        {"action": "REARM", "reason": "R30 新代次挂单验证"},
    )
    assert rearm["action"] == "REARM", rearm
    assert rearm["outcome"] == "REARMED", rearm
    assert rearm["statusAfter"] == "ATTACHING", rearm
    p = _protection(ctx)
    assert p["status"] == "ATTACHING", p
    assert int(p["retry_count"]) == 0, p
    assert p["cancel_requested_at"] is None, p
    assert p["fallback_order_id"] is None, p
    assert p["last_error"] is None, p

    # 下一轮扫描：新代次双腿 attempt_no 递增、clOrdId 不同、替身收到恰 2 张新触发单
    trigger_posts_before = _fake_post_count(ctx, "/deepcoin/trade/trigger-order")
    counts4 = _scan_target(ctx)
    assert counts4["errors"] == 0, counts4
    p = _protection(ctx)
    assert p["status"] == "ATTACHED", p
    legs4 = _legs(ctx)
    assert len(legs4) == 6, legs4
    old_legs_after = [leg for leg in legs4 if int(leg["attempt_no"]) <= 2]
    new_legs = [leg for leg in legs4 if int(leg["attempt_no"]) == 3]
    assert len(old_legs_after) == 4, old_legs_after
    assert all(leg["status"] == "CANCELLED" for leg in old_legs_after), old_legs_after
    assert {int(leg["id"]) for leg in old_legs_after} == old_leg_ids
    assert {leg["client_order_id"] for leg in old_legs_after} == old_client_ids
    assert len(new_legs) == 2, new_legs
    assert all(leg["status"] == "OPEN" for leg in new_legs), new_legs
    assert {leg["leg_type"] for leg in new_legs} == {"STOP_LOSS", "TAKE_PROFIT"}
    for leg in new_legs:
        assert leg["client_order_id"] not in old_client_ids, leg
        assert leg["client_order_id"] == protection.format_trigger_client_order_id(
            ctx.protection_id, leg["leg_type"], 3
        ), leg
    assert _fake_post_count(ctx, "/deepcoin/trade/trigger-order") == trigger_posts_before + 2
    assert _fake_post_count(ctx, "/deepcoin/trade/trigger-order") == baseline_trigger_posts + 6
    state = _fake_state(ctx)
    pending = state.get("triggerOrders") or []
    assert len(pending) == 2, pending
    assert {row["clOrdId"] for row in pending} == {
        leg["client_order_id"] for leg in new_legs
    }, pending
    assert len(_task_position_rows(ctx)) == 1
    assert _fills_count(ctx) == 1  # 仅入场成交，无触发出场


# ---------------------------------------------------------------------------
# 场景 11（R31 F-86）：真实 Java 返回 NO_POSITION 且 Python 响应处理时本地仓 > 0
# ---------------------------------------------------------------------------


def test_r31_cross_language_no_position_local_positive_marks_view_mismatch(
    env, monkeypatch
):
    """真实 Java 返回 NO_POSITION 后本地仓为正 → MANUAL_REVIEW/POSITION_VIEW_MISMATCH。

    单库下 Java 与 Python 读取同一 positions 表，无法同时看到 0 与 >0。这里复用场景 4
    的真实夹具：先用不可达端口准备出 FALLBACK_CLOSE + PENDING 兜底动作（本地仓仍为正），
    再在测试包装的 ``admission_api._post_protection_action`` 两侧受控操作该交易持仓：
    - 转发真实 HTTP 前把持仓数量临时置 0（真实 Spring 端点据此判定无持仓并返回真实
      ``NO_POSITION`` 响应）；
    - 收到真实响应后、返回给 ``_dispatch_fallback_action`` 前恢复原正持仓（Python 随后
      ``_task_position_qty`` 读到 >0，触发 POSITION_VIEW_MISMATCH 分支）。
    不伪造或篡改 Java 响应体。
    """
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    closed_port = _reserve_closed_port(ctx)
    monkeypatch.setenv(
        "TRADEPULSE_RISK_API_BASE_URL", f"http://127.0.0.1:{closed_port}"
    )
    counts4 = _scan_target(ctx)
    assert counts4.get("fallback_unavailable") == 1, counts4
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is None, p
    actions = _action_rows(ctx)
    assert len(actions) == 1 and actions[0]["status"] == "PENDING", actions
    assert len(_events(ctx, "fallback_retry_scheduled")) == 1

    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", ctx.java_base_url)

    positions = _task_position_rows(ctx)
    assert len(positions) == 1, positions
    assert D(str(positions[0]["quantity"])) == D("0.01"), positions[0]
    position_id = int(positions[0]["id"])
    original_quantity = positions[0]["quantity"]

    phases: list[str] = []

    def hide_position_before_real_java_call() -> None:
        assert phases == [], phases
        child = CrossContext(db.connect(), **_context_ids(ctx))
        try:
            with child.conn.cursor() as cur:
                cur.execute(
                    "UPDATE positions SET quantity = 0 WHERE id = %s",
                    (position_id,),
                )
                assert cur.rowcount == 1
            child.conn.commit()
            assert _task_position_rows(child) == []
        finally:
            child.conn.close()
        phases.append("hidden")

    def restore_positive_position_after_response() -> None:
        assert phases == ["hidden"], phases
        child = CrossContext(db.connect(), **_context_ids(ctx))
        try:
            with child.conn.cursor() as cur:
                cur.execute(
                    "UPDATE positions SET quantity = %s WHERE id = %s",
                    (original_quantity, position_id),
                )
                assert cur.rowcount == 1
            child.conn.commit()
            restored = _task_position_rows(child)
            assert len(restored) == 1, restored
            assert D(str(restored[0]["quantity"])) == D("0.01"), restored[0]
        finally:
            child.conn.close()
        phases.append("restored")

    _set_pre_protection_action_hook(hide_position_before_real_java_call)
    _set_post_protection_action_hook(restore_positive_position_after_response)
    try:
        counts = _scan_target(ctx)
    finally:
        _set_pre_protection_action_hook(None)
        _set_post_protection_action_hook(None)
    assert phases == ["hidden", "restored"], phases
    assert counts["errors"] == 0, counts
    assert counts.get("manual_review", 0) == 1, counts
    assert counts.get("fallbacks_submitted", 0) == 0, counts
    assert counts.get("fallback_failed", 0) == 0, counts

    p = _protection(ctx)
    assert p["status"] == "MANUAL_REVIEW", p
    assert p["last_error"] == "POSITION_VIEW_MISMATCH", p
    assert "code=NO_POSITION" in str(p["last_detail"]), p
    assert p["closed_at"] is None, p
    assert p["fallback_order_id"] is None, p
    assert p["fallback_requested_at"] is not None, p

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "REJECTED", action
    assert action["status"] != "APPLIED", action
    assert action["error_code"] == "NO_POSITION", action
    assert action["applied_at"] is None, action
    assert action["idempotency_key"] == "auto-fallback-1", action
    result = action["result"] or {}
    assert result.get("applied") is False, result
    assert result.get("code") == "NO_POSITION", result
    assert result.get("orderPublicId") is None, result

    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is False
    assert outcome[0]["detail"]["code"] == "NO_POSITION"
    local_position = D(str(outcome[0]["detail"]["localPosition"]))
    assert local_position > 0, outcome[0]["detail"]
    assert local_position == D("0.01"), outcome[0]["detail"]
    assert len(_events(ctx, "fallback_no_position")) == 1  # Java 侧
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0
    assert len(_events(ctx, "fallback_failed")) == 0
    assert len(_events(ctx, "closed")) == 0
    assert len(_events(ctx, "fallback_retry_scheduled")) == 1

    # 无兜底新单/平仓单：仅入场单与已成交入场意图
    orders = _task_orders(ctx)
    assert len(orders) == 1, orders
    assert str(orders[0]["position_effect"]).upper() == "OPEN", orders[0]
    assert orders[0]["status"] == "FILLED", orders[0]
    intents = _task_intents(ctx)
    assert len(intents) == 1, intents
    assert intents[0]["state"] == "FILLED", intents[0]
    assert _fills_count(ctx) == 1
    assert _non_protection_close_orders(ctx) == []
    restored_positions = _task_position_rows(ctx)
    assert len(restored_positions) == 1, restored_positions
    assert D(str(restored_positions[0]["quantity"])) == D("0.01"), restored_positions[0]
    assert len(_legs(ctx)) == 4
    assert all(
        leg["leg_type"] == "STOP_LOSS"
        and leg["status"] == "REJECTED"
        and int(leg["attempt_no"]) == pos
        for pos, leg in enumerate(_legs(ctx), start=1)
    ), _legs(ctx)

    # 再次扫描：保护保持 MANUAL_REVIEW/POSITION_VIEW_MISMATCH，无新动作/事件/订单
    counts2 = _scan_any(ctx)
    assert counts2["errors"] == 0, counts2
    p_final = _protection(ctx)
    assert p_final["status"] == "MANUAL_REVIEW", p_final
    assert p_final["last_error"] == "POSITION_VIEW_MISMATCH", p_final
    assert p_final["fallback_order_id"] is None, p_final
    assert len(_action_rows(ctx)) == 1
    assert _action_rows(ctx)[0]["status"] == "REJECTED"
    assert len(_events(ctx, "fallback_dispatch_outcome")) == 1
    assert len(_events(ctx, "fallback_no_position")) == 1
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0
    assert len(_events(ctx, "fallback_failed")) == 0
    assert len(_task_orders(ctx)) == 1
    assert len(_task_intents(ctx)) == 1
    assert len(_legs(ctx)) == 4
