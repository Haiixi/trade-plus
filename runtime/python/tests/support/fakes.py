"""测试用的本地假 Java 准入 HTTP 服务（仅回环）。"""

from __future__ import annotations

import json
import socket
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

DEFAULT_TOKEN = "r20-internal-token"
DEFAULT_PERMIT_TOKEN = "A" * 32


class FakeAdmissionServer:
    """响应 evaluate 与 consume 两个内部准入接口的本地假服务。"""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        *,
        token: str = DEFAULT_TOKEN,
        consume_handler: Callable[[int, str], dict[str, Any]] | None = None,
        protection_actions_handler: Callable[
            [dict[str, Any]], dict[str, Any] | None
        ] | None = None,
    ):
        self.token = token
        self.requests_seen: list[dict[str, Any]] = []
        self.consume_requests_seen: list[dict[str, Any]] = []
        # 第 28 轮：保护动作内部接口（/internal/v1/execution/protections/actions）
        self.protection_actions_seen: list[dict[str, Any]] = []
        self.protection_actions_enabled = True
        self.protection_actions_handler = protection_actions_handler
        self.protection_actions_response: dict[str, Any] | None = None
        self.protection_actions_fail_status: int | None = None
        self.protection_actions_fail_body: bytes = b"protection actions unavailable"
        self.protection_actions_disconnect = False
        self.consume_handler = consume_handler
        self.consume_response: dict[str, Any] = {"allowed": True}
        self.consume_responses_by_order_id: dict[int, dict[str, Any]] = {}
        self.consume_raw_errors_by_order_id: dict[int, tuple[int, bytes]] = {}
        self.consume_disconnect_by_order_id: set[int] = set()
        self.consume_disconnect_all = False
        self.default_response: dict[str, Any] = {
            "allowed": True,
            "checks": [
                {"code": "REAL_SUBMIT_ARMED", "passed": True},
                {"code": "TASK_REAL", "passed": True},
            ],
            "snapshot": {
                "instId": "BTC-USDT-SWAP",
                "ctVal": "0.001",
                "contracts": 3,
                "leverage": 5,
            },
            "authorization": {
                "token": DEFAULT_PERMIT_TOKEN,
                "expiresAt": (
                    datetime.now(timezone.utc) + timedelta(minutes=5)
                ).isoformat().replace("+00:00", "Z"),
                "gate": {"version": 1},
            },
        }
        # key: orderId -> response dict; value None 表示该项不命中
        self.responses_by_order_id: dict[int, dict[str, Any]] = {}
        # 非 None 时强制所有请求返回该 HTTP 状态与原始文本（用于故障注入）
        self.fail_status: int | None = None
        self.fail_body: bytes = b"admission unavailable"
        self.raw_response_by_order_id: dict[int, tuple[int, bytes]] = {}
        self._lock = threading.Lock()
        self._httpd = ThreadingHTTPServer((host, port), _AdmissionHandler)
        self._httpd.daemon_threads = True
        self._httpd.fake = self  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def set_response(self, order_id: int, response: dict[str, Any]) -> None:
        with self._lock:
            self.responses_by_order_id[int(order_id)] = response

    def deny(
        self,
        order_id: int,
        code: str = "RISK_LIMIT_BREACH",
        message_zh: str = "测试拒绝",
        *,
        snapshot: dict[str, Any] | None = None,
    ) -> None:
        self.set_response(
            order_id,
            {
                "allowed": False,
                "checks": [
                    {"code": code, "passed": False, "messageZh": message_zh},
                ],
                "snapshot": snapshot,
            },
        )

    def set_raw_error(self, order_id: int, status: int, body: bytes) -> None:
        with self._lock:
            self.raw_response_by_order_id[int(order_id)] = (int(status), body)

    def set_consume_response(self, order_id: int, response: dict[str, Any]) -> None:
        with self._lock:
            self.consume_responses_by_order_id[int(order_id)] = response

    def deny_consume(
        self,
        order_id: int,
        code: str = "TASK_CHANGED",
        message_zh: str = "测试拒绝",
    ) -> None:
        self.set_consume_response(
            order_id,
            {"allowed": False, "code": code, "messageZh": message_zh},
        )

    def set_consume_raw_error(self, order_id: int, status: int, body: bytes) -> None:
        with self._lock:
            self.consume_raw_errors_by_order_id[int(order_id)] = (int(status), body)

    def set_consume_disconnect(self, order_id: int | None = None) -> None:
        with self._lock:
            if order_id is None:
                self.consume_disconnect_all = True
            else:
                self.consume_disconnect_by_order_id.add(int(order_id))

    def start(self) -> "FakeAdmissionServer":
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._httpd.serve_forever,
                name="fake-admission",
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

    def __enter__(self) -> "FakeAdmissionServer":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


class _AdmissionHandler(BaseHTTPRequestHandler):
    server_version = "FakeAdmission/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            # 客户端超时/断开后延迟响应写不出去，属于故障注入预期路径。
            self.close_connection = True

    def do_POST(self) -> None:  # noqa: N802
        fake: FakeAdmissionServer = self.server.fake  # type: ignore[attr-defined]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            payload = {}
        try:
            order_id = int(payload.get("orderId") or 0)
        except (TypeError, ValueError):
            order_id = 0
        permit_token = payload.get("token")
        is_consume = self.path == "/internal/v1/execution/admission/consume"
        is_protection = (
            self.path == "/internal/v1/execution/protections/actions"
        )
        if is_protection:
            with fake._lock:
                fake.protection_actions_seen.append(
                    {
                        "path": self.path,
                        "hasToken": self.headers.get("X-Internal-Token")
                        == fake.token,
                        "payload": payload if isinstance(payload, dict) else {},
                    }
                )
        with fake._lock:
            seen = {
                "path": self.path,
                "orderId": order_id,
                "hasToken": self.headers.get("X-Internal-Token") == fake.token,
            }
            fake.requests_seen.append(seen)
            if is_consume:
                fake.consume_requests_seen.append(
                    {
                        **seen,
                        "permitToken": permit_token if isinstance(permit_token, str) else None,
                    }
                )
            raw_override = fake.raw_response_by_order_id.get(order_id)
            consume_raw = fake.consume_raw_errors_by_order_id.get(order_id)
            fail_status = fake.fail_status
            response = fake.responses_by_order_id.get(order_id, fake.default_response)
            consume_response = fake.consume_responses_by_order_id.get(
                order_id, fake.consume_response
            )
            fail_body = fake.fail_body
            disconnect = fake.consume_disconnect_all or (
                order_id in fake.consume_disconnect_by_order_id
            )
            consume_handler = fake.consume_handler
        if self.path not in (
            "/internal/v1/execution/admission",
            "/internal/v1/execution/admission/consume",
            "/internal/v1/execution/protections/actions",
        ) or self.command != "POST":
            self._send(404, b'{"code":"NOT_FOUND"}')
            return
        if self.headers.get("X-Internal-Token") != fake.token:
            self._send(401, b'{"code":"UNAUTHORIZED"}')
            return
        if is_protection:
            with fake._lock:
                enabled = fake.protection_actions_enabled
                disconnect_protection = fake.protection_actions_disconnect
                protection_fail = fake.protection_actions_fail_status
                protection_fail_body = fake.protection_actions_fail_body
                handler = fake.protection_actions_handler
                fixed_response = fake.protection_actions_response
            if not enabled:
                self._send(404, b'{"code":"NOT_FOUND"}')
                return
            if disconnect_protection:
                self._disconnect()
                return
            if protection_fail is not None:
                self._send(
                    int(protection_fail), protection_fail_body, "text/plain"
                )
                return
            if handler is not None:
                try:
                    handler_response = handler(
                        payload if isinstance(payload, dict) else {}
                    )
                except Exception:  # noqa: BLE001 - 模拟服务端故障
                    self._send(500, b"Internal Server Error", "text/plain")
                    return
                if handler_response is not None:
                    fixed_response = handler_response
            if fixed_response is None:
                fixed_response = {
                    "applied": True,
                    "code": None,
                    "retryable": False,
                    "statusBefore": "FALLBACK_CLOSE",
                    "statusAfter": "FALLBACK_CLOSE",
                    "orderPublicId": None,
                }
            self._send(
                200,
                json.dumps(fixed_response, ensure_ascii=False).encode("utf-8"),
            )
            return
        if is_consume:
            if disconnect:
                self._disconnect()
                return
            if consume_raw is not None:
                status, body = consume_raw
                self._send(status, body)
                return
            if fail_status is not None:
                self._send(fail_status, fail_body, "text/plain")
                return
            if consume_handler is not None:
                try:
                    handler_response = consume_handler(
                        order_id,
                        permit_token if isinstance(permit_token, str) else "",
                    )
                except Exception:  # noqa: BLE001 - 模拟连接错误
                    self._disconnect()
                    return
                if handler_response is not None:
                    consume_response = handler_response
            self._send(
                200,
                json.dumps(consume_response, ensure_ascii=False).encode("utf-8"),
            )
            return
        if raw_override is not None:
            status, body = raw_override
            self._send(status, body)
            return
        if fail_status is not None:
            self._send(fail_status, fail_body, "text/plain")
            return
        self._send(200, json.dumps(response, ensure_ascii=False).encode("utf-8"))

    def _disconnect(self) -> None:
        self.close_connection = True
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
