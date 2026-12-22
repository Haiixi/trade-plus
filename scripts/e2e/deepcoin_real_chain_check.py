#!/usr/bin/env python3
"""R20 离线全链路取证：Deepcoin USDT 永续真实执行（隔离栈 + 本地假交易所）。

从正常业务入口（注册 / 账户 / 连接校验 / 资格 / 策略 / 交易开启 / 签名 K 线摄入 /
SignalPlanPoller / 人工平仓 / 停用 / 撤单）驱动 13 个场景，断言数据库事实、假
Deepcoin 请求计数与独立 Decimal 账务，并输出脱敏证据。

用法：
  runtime/python/.venv/bin/python scripts/e2e/deepcoin_real_chain_check.py --plan
  runtime/python/.venv/bin/python scripts/e2e/deepcoin_real_chain_check.py --out /tmp/r20-evidence
  runtime/python/.venv/bin/python scripts/e2e/deepcoin_real_chain_check.py --scenarios 1,3 --out /tmp/r20-s13
  runtime/python/.venv/bin/python scripts/e2e/deepcoin_real_chain_check.py --keep --out /tmp/r20-keep

约束：
- 只创建/删除一次性容器 tradepulse-r20-chain（127.0.0.1:55434）与自启进程（Java 18096、
  随机端口的 Python Runtime / 假服务）；不触碰常驻服务、PG 容器与 18080/18091。
- 所有业务写路径均走正式 HTTP/API 或执行引擎；数据库只做 SELECT 断言。
- 假服务校验每个私有请求的 HMAC 签名；日志/报告/异常中不出现密钥、Passphrase、
  DC-ACCESS-* 头或签名原文；数据库口令脱敏输出。
- 退出码 0 表示全部检查通过，否则 1；失败时清理全部自启资源（--keep 时保留用于排查）。
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import signal
import socket
import string
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN, localcontext
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
PY_DIR = REPO_ROOT / "runtime/python"
PY_BIN = PY_DIR / ".venv/bin/python"
DEFAULT_JAR = Path("/root/.cache/pir-acceptance/r20/deploy/tradepulse-bootstrap-r20.jar")
DEFAULT_OUT_JAR = "/root/.cache/pir-acceptance/r20/deploy/tradepulse-bootstrap-r20.jar"

PG_CONTAINER = "tradepulse-r20-chain"
PG_IMAGE = "postgres:16-alpine"
PG_PORT = 55434
PG_DB = "tradepulse_r20_chain"
PG_USER = "tradepulse"
API_PORT = 18096
INSTRUMENT = "BINANCE:SWAP:BTC-USDT"
SYMBOL = "BTCUSDT"
ETH_INSTRUMENT = "BINANCE:SWAP:ETH-USDT"
ETH_SYMBOL = "ETHUSDT"
ETH_INST_ID = "ETH-USDT-SWAP"
ETH_TARGET = 3000
INTERVAL = "5m"
BAR = timedelta(minutes=5)
TARGET_OPEN = 100000
TARGET_SECOND = 100500
INITIAL_CASH = Decimal("100000")
TASK_AMOUNT = "10000"
TASK_RISK_PCT = "1"
TOL = Decimal("1e-12")
LIMIT_NOTE = (
    "真实链路里的挂单态由假服务保持订单未成交来模拟；REAL 限价单没有正式入口，"
    "限价映射与 tick 取整由引擎集成测试 test_limit_order_submits_rounded_px_and_rests_open 覆盖"
)
DEPS: dict[int, set[int]] = {
    1: set(),
    2: {1},
    3: {1},
    4: {1},
    5: {1},
    6: {1},
    7: set(),
    8: {1},
    9: {1},
    10: set(),
    11: set(),
    12: {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13},
    13: set(),
}
SCENARIO_TITLES: dict[int, str] = {
    1: "开仓受理未成 → 查询 → 部分成交 → 最终成交（独立账务）",
    2: "明确拒绝（sCode≠0）→ REJECTED、零成交、持仓不变",
    3: "超时/断连保持 UNKNOWN、零重发、重启恢复；断连变体保持 UNKNOWN",
    4: "重复成交推送（同 tradeId）不重复入账",
    5: "市价平仓挂单/部分成交撤单 + 停用并平仓剩余持仓（正式平仓入口、假服务模拟挂单态）",
    6: "D3 冲突零写请求（同账户同合约第二笔 REAL 交易）",
    7: "来源不明交易所持仓/挂单拒绝，清理后恢复启用",
    8: "交易所杠杆不符 / 可用余额不足 / F-23 权益不足风控 → 零写请求",
    9: "关闭真实提交武装开关：未发意图本地拒绝，既有订单继续只读对账；重新打开后恢复",
    10: "停用交易阻止新单发送（引擎停止期间生成 PENDING → 本地取消，零外写）",
    11: "旧 SHADOW 路径不回归（SHADOW -> shadow_orders LIVE_NOT_SUPPORTED，零真实单）",
    12: "零外部写聚合审计（全部写请求与预期订单映射、回环基址、日志无 api.deepcoin.com、脱敏）",
    13: "并发 worker 不重复下单（双引擎竞争 + 重复驱动 autoExecute 不增单）",
}
PLAN_TEXT = """R20 Deepcoin real-chain offline evidence plan (scripts/e2e/deepcoin_real_chain_check.py)

Isolated stack (created and fully cleaned on exit, unless --keep on failure):
  - one-off PostgreSQL 16 container tradepulse-r20-chain @ 127.0.0.1:55434 (empty DB; Flyway V1..V68)
  - local fake Deepcoin HTTP server (script/e2e/deepcoin_fake_server.py) on 127.0.0.1:<random>
  - Java Spring Boot jar on 127.0.0.1:18096 (default --jar %s)
  - Python Runtime (uvicorn) on 127.0.0.1:<random>; strategy runner and execution engine from workspace venv
  - runtime_sandbox / runtime_executor DB roles; stack base URLs stay loopback
  - test credentials only: fixed r20 test constants (values are not printed)

Scenarios (formal entrypoints only; DB assertions are SELECT-only):
  1. Open accepted-live → query → partial fill → final fill
     - register → LIVE CRYPTO account (DEEPCOIN) → connection(Mainnet/test creds) → verify (signed read) → ACTIVE
     - GET /api/v1/execution/eligibility (REAL, armed, allowed) → strategy/task (REAL) → enable
     - signed 5m K-line ingest → SignalPlanPoller creates plan → autoExecute creates LIVE DEEPCOIN order + PENDING intent
     - assert order mode/venue/connection, intent clientOrderId ^TP[A-Z0-9]{18}$, contracts; engine claims/submits once
     - fake receives HMAC-verified POST /deepcoin/trade/order (market, cross/merge, side/posSide, sz=contracts)
     - wait intent OPEN; query submit-intents; engine read-reconcile get_order/fills
     - fake.fill_order partial → PARTIAL; independent Decimal check margin/avg/fee/cash/position/fills
     - fake.fill_order final → FILLED; filled_contracts == contracts; full reconciliation written to accounting.txt
  2. Explicit reject: next order fake returns sCode=51008 → order/intent REJECTED, reject_reason starts VENUE_REJECTED:
     - zero fills, position/cash unchanged, exactly one order POST for that clOrdId
  3. Timeout/unknown no resend + restart recovery; disconnect variant
     - fake timeout (creates order, holds, disconnects); intent SENDING→UNKNOWN; kill engine immediately;
       assert fake order POST count == 1, no venue_order_id, unknown_search_attempted empty
     - restore fake order; restart engine; assert POST count still 1; recovery binds venue_order_id and resumes
       OPEN → fill → FILLED with independent close accounting
     - fake disconnect variant (no order created); wait UNKNOWN + all unknown search stages; assert zero resend,
       POST count == 1, stays UNKNOWN
  4. Duplicate fill push: inject duplicate same tradeId into fake fills list; engine reconciles; fills row count
     and intent cumulative totals/position/cash unchanged (unique venue+tradeId dedup)
  5. Market-close partial / resting / cancel / disable-with-close (formal entrypoints)
     - 前置：独立 REAL 交易 T5（账户 A5 + 连接 C5，BINANCE:SWAP:ETH-USDT）由边界信号计划开仓并全成，
       形成本交易 T5 既有 REAL 持仓（ETH 标的隔离，避免与 T1 BTC 的持仓/挂单归属检查互相污染）
     - 经正式手工平仓份额行接口 POST /api/v1/paper/positions/.../close（positionId + 部分数量）
       创建市价平仓单（2 张）；引擎发送后假服务受理但不成交（fake order live）→ 意图 OPEN；该单仅 1 次 POST
     - 假服务部分成交 1 张 → 意图 PARTIAL；fills/持仓/现金按独立 Decimal 账务核对，已成交部分保留
     - 停引擎；停用 T5（closePositions=false）→ 该单意图 CANCEL_PENDING、订单仍 SUBMITTED、零写请求
     - 启动引擎 → 只发 1 次 POST /deepcoin/trade/cancel-order → 意图 CANCELED、订单 CANCELLED；
       部分成交保留在持仓与 fills
     - 对剩余持仓调用停用并平仓 POST /disable {closePositions:true} → 生成市价平仓单 + 意图 → 引擎发送
       → 假服务全成 → 持仓清零；现金/保证金/已实现盈亏/费用逐项写入 accounting.txt
     - 说明：真实链路里的挂单态由假服务保持订单未成交来模拟；REAL 限价单没有正式入口，限价映射与 tick 取整由引擎集成测试 test_limit_order_submits_rounded_px_and_rests_open 覆盖
  6. D3 conflict zero writes: second REAL task on same account+contract; eligibility and enable return
     D3_TRADE_OCCUPIED; fake write count unchanged; no order/intent for second task
  7. Unattributed venue position/order: inject foreign position → enable fails VENUE_POSITION_UNATTRIBUTED;
     clear position, inject foreign live order → enable fails VENUE_ORDER_UNATTRIBUTED; clear all → enable succeeds
  8. Leverage mismatch / insufficient balance / F-23 equity-basis risk: fake leverage 7 vs order leverage 2 →
     close-order admission 422 REAL_ADMISSION_FAILED: LEVERAGE_MISMATCH (zero order/intent/write);
     lower fake USDT availBal to 1 with equity 100000 → enable returns MARGIN_INSUFFICIENT (zero writes);
     set availBal 100000 but equity 500 → enable returns 422 with RISK_LIMIT_BREACH, without
     MARGIN_INSUFFICIENT (zero writes, F-23 equity-basis risk check); restore baseline balances
  9. Disarm switch off: keep one bound OPEN order for read reconciliation; stop engine; create PENDING intent;
     restart Java+engine without TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED; eligibility shows REAL_SUBMIT_DISARMED;
     engine locally rejects pending intent (REJECTED, send_attempts=0, zero fake writes) while reconciliation reads
     still increase fake GET count; re-arm Java+engine; next order is accepted normally
 10. Disable stops new sending: engine stopped; boundary signal creates PENDING order/intent; disable task →
     order CANCELLED / intent CANCELED (last_reason TASK_DISABLED); start engine; zero new order POSTs
 11. Old shadow path: SHADOW task on same LIVE account; boundary signal creates only shadow_orders
     (reason=LIVE_NOT_SUPPORTED, trade_task_id bound); no orders/intents; eligibility reports SHADOW
 12. Zero-external-write aggregate:
     - every fake write POST matches expected registry (order/cancel clOrdIds/ordIds, exactly once); no other writes
     - every intent send_attempts matches expectation and is never >1; no order without LIVE/DEEPCOIN/connection
     - all recorded base URLs are loopback; Java/engine logs contain no api.deepcoin.com
     - logs/artifacts contain no test credentials, signature headers or signing prehash; DB password masked
 13. Concurrent workers no duplicate orders + duplicate drive:
     - engine stopped; boundary signal creates exactly one PENDING intent for T4 (orders.status=NEW)
     - start two engines simultaneously (RUNNER_ID r20-chain-a / r20-chain-b, same DSN/fake/admission)
     - wait OPEN: fake POST /deepcoin/trade/order count == 1; intent send_attempts == 1
     - exactly one engine log has claim+submission for the order; the other log has no claim/submission (SKIP LOCKED);
       both processes alive without exceptions; then stop one engine
     - re-call POST /api/v1/position-plans/{planPublicId}/auto-execute: orders rows for clientOrderId and intent rows
       do not increase; fake order POST count unchanged

Dependencies (auto-expanded when --scenarios is used):
  2,3,4,5,6,8,9 -> 1; 12 -> {1..11,13}
  Scenario 12 is the final aggregate and is only run when selected (default full run includes it).
  T3/T4 boundary-2 scenarios (10,13) use the next 5m UTC boundary after setup/preparation; expect up to ~10 min wait.

Outputs:
  console: [PASS]/[FAIL] per check + final summary total/pass/fail; exit 0 iff all pass else 1
  --out DIR: report.txt, report.json, fake-requests.json, db-snapshot.json, accounting.txt, logs/*.log
""" % DEFAULT_OUT_JAR


# ---------------------------------------------------------------------------
# 脱敏与输出
# ---------------------------------------------------------------------------

_SECRET_VALUES: set[str] = set()


def add_secret(value: Any) -> None:
    if value is None:
        return
    text = str(value)
    if len(text) >= 6:
        _SECRET_VALUES.add(text)


def sanitize(text: Any) -> str:
    out = "" if text is None else str(text)
    for secret in sorted(_SECRET_VALUES, key=len, reverse=True):
        if secret and secret in out:
            out = out.replace(secret, "***")
    out = re.sub(r"Bearer\s+[A-Za-z0-9._~+/=-]{6,}", "Bearer ***", out)
    out = re.sub(r"DC-ACCESS-[A-Za-z-]+(?:\s*[:=]\s*\S+)?", "[redacted-header]", out)
    out = re.sub(r"(?i)(password\s*[:=]\s*)[^\s,'\";]+", r"\1***", out)
    out = re.sub(r"(?i)(PG_DSN\s*=\s*)[^\n]+", r"\1***", out)
    out = re.sub(r"(?i)(jdbc:postgresql://)[^/\s]*@", r"\1***@", out)
    return out


def redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize(value)
    if isinstance(value, dict):
        return {str(k): redact_obj(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [redact_obj(v) for v in value]
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return iso_z(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return iso_z(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value


class Console:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def line(self, text: str = "") -> None:
        safe = sanitize(text)
        self.lines.append(safe)
        print(safe, flush=True)

    def section(self, text: str) -> None:
        self.line("")
        self.line("=" * 24 + " " + text + " " + "=" * 24)


class RunFailure(RuntimeError):
    pass


class Report:
    def __init__(self, console: Console) -> None:
        self.console = console
        self.checks: list[dict[str, Any]] = []
        self.fatal: str | None = None
        self.stack_info: dict[str, Any] = {}

    def check(self, scenario: Any, name: str, ok: bool, detail: str = "") -> bool:
        clean_name = sanitize(name)
        clean_detail = sanitize(detail)
        entry = {
            "scenario": scenario,
            "name": clean_name,
            "ok": bool(ok),
            "detail": clean_detail,
            "at": iso_z(utc_now()),
        }
        self.checks.append(entry)
        tag = f"S{scenario}" if scenario not in (None, 0) else "SETUP"
        suffix = f": {clean_detail}" if clean_detail else ""
        self.console.line(f"[{'PASS' if ok else 'FAIL'}] [{tag}] {clean_name}{suffix}")
        return bool(ok)

    def require(self, scenario: Any, name: str, ok: bool, detail: str = "") -> None:
        if not self.check(scenario, name, ok, detail):
            tag = f"S{scenario}" if scenario not in (None, 0) else "SETUP"
            raise RunFailure(f"[{tag}] {sanitize(name)}{(': ' + sanitize(detail)) if detail else ''}")

    def note(self, text: str) -> None:
        self.console.line(f"[note] {sanitize(text)}")

    def counts(self) -> tuple[int, int, int]:
        total = len(self.checks)
        passed = sum(1 for c in self.checks if c["ok"])
        return total, passed, total - passed


# ---------------------------------------------------------------------------
# 时间/数值工具
# ---------------------------------------------------------------------------


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def floor_5m(moment: datetime) -> datetime:
    epoch = int(moment.timestamp())
    return datetime.fromtimestamp(epoch - epoch % 300, tz=timezone.utc)


def next_boundary(min_lead_sec: float = 30.0) -> datetime:
    now = utc_now()
    boundary = floor_5m(now) + BAR
    if (boundary - now).total_seconds() < min_lead_sec:
        boundary += BAR
    return boundary


def dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def divide_down(numerator: Decimal, denominator: Decimal) -> Decimal:
    if denominator == 0:
        raise ZeroDivisionError("divide_down denominator is zero")
    with localcontext() as ctx:
        ctx.prec = 60
        value = numerator / denominator
    if value.as_tuple().exponent < -18:
        return value.quantize(Decimal("1e-18"), rounding=ROUND_DOWN)
    return value


def dec_eq(left: Any, right: Any) -> bool:
    lval, rval = dec(left), dec(right)
    return lval is not None and rval is not None and abs(lval - rval) <= TOL


def dec_str(value: Any) -> str:
    number = dec(value)
    return "None" if number is None else format(number, "f")


def text_body(value: Any, limit: int = 500) -> str:
    try:
        raw = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        raw = str(value)
    return sanitize(raw)[:limit]


def wait_for(description: str, probe: Callable[[], Any], timeout: float = 30.0, interval: float = 0.2) -> Any:
    deadline = time.monotonic() + timeout
    last = "condition not met"
    while True:
        try:
            value = probe()
            if value:
                return value
            last = "condition not met"
        except RunFailure:
            raise
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {sanitize(exc)}"
        if time.monotonic() >= deadline:
            raise RunFailure(f"等待超时（{timeout:g}s）：{description}；最后状态：{last}")
        time.sleep(interval)


def wait_until_moment(moment: datetime, label: str) -> None:
    delta = (moment - utc_now()).total_seconds()
    if delta > 0:
        time.sleep(delta + 0.1)
    _ = label


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
            return False
        except OSError:
            return True


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


# ---------------------------------------------------------------------------
# HTTP 客户端
# ---------------------------------------------------------------------------


class HttpApi:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.access_token: str | None = None
        self.refresh_token: str | None = None
        self.expires_at = 0.0
        self.email = ""
        self.password = ""

    def register(self, email: str, password: str) -> tuple[int, Any]:
        self.email, self.password = email, password
        add_secret(password)
        status, body = self._exchange("POST", "/api/v1/auth/register",
                                      json.dumps({"email": email, "password": password}).encode(),
                                      auth=False)
        if status == 201 and isinstance(body, dict):
            self._install_tokens(body)
        return status, body

    def _install_tokens(self, payload: dict[str, Any]) -> None:
        access = payload.get("accessToken")
        refresh = payload.get("refreshToken")
        if not access or not refresh:
            raise RunFailure("认证响应缺少 accessToken / refreshToken")
        add_secret(access)
        add_secret(refresh)
        self.access_token = str(access)
        self.refresh_token = str(refresh)
        ttl = float(payload.get("expiresIn") or 900.0)
        self.expires_at = time.time() + ttl

    def _ensure_token(self) -> None:
        if not self.refresh_token:
            return
        if self.access_token and time.time() < self.expires_at - 60.0:
            return
        status, body = self._exchange("POST", "/api/v1/auth/refresh",
                                      json.dumps({"refreshToken": self.refresh_token}).encode(),
                                      auth=False)
        if status != 200 or not isinstance(body, dict):
            raise RunFailure(f"刷新 access token 失败 status={status} body={text_body(body, 300)}")
        self._install_tokens(body)

    def call(self, method: str, path: str, payload: Any = None) -> tuple[int, Any]:
        self._ensure_token()
        body = None if payload is None else json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        status, parsed = self._exchange(method, path, body, auth=True)
        if status == 401 and self.refresh_token:
            status2, body2 = self._exchange("POST", "/api/v1/auth/refresh",
                                            json.dumps({"refreshToken": self.refresh_token}).encode(),
                                            auth=False)
            if status2 == 200 and isinstance(body2, dict):
                self._install_tokens(body2)
                return self._exchange(method, path, body, auth=True)
        return status, parsed

    def _exchange(self, method: str, path: str, body: bytes | None, *, auth: bool) -> tuple[int, Any]:
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if auth and self.access_token:
            headers["Authorization"] = "Bearer " + self.access_token
        request = urllib.request.Request(self.base + path, data=body, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=45.0) as response:
                status = int(response.status)
                raw = response.read()
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            raw = exc.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RunFailure(f"无法连接后端 {method} {path}: {sanitize(exc)}") from exc
        text = raw.decode("utf-8", "replace")
        if not text:
            return status, None
        try:
            return status, json.loads(text)
        except json.JSONDecodeError:
            return status, text[:2000]


class IngestClient:
    def __init__(self, base: str, secret: str) -> None:
        self.base = base.rstrip("/")
        self.secret = secret
        add_secret(secret)

    def candles(self, candles: list[dict[str, Any]]) -> tuple[int, Any]:
        path = "/internal/v1/marketdata/crypto/candles"
        payload = {"venue": "BINANCE", "productType": "SWAP", "candles": candles}
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        timestamp = str(int(time.time()))
        nonce = uuid.uuid4().hex
        body_hash = hashlib.sha256(body).hexdigest()
        canonical = "\n".join([timestamp, nonce, "POST", path, body_hash])
        signature = hmac.new(self.secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-TradePulse-Timestamp": timestamp,
            "X-TradePulse-Nonce": nonce,
            "X-TradePulse-Signature": signature,
        }
        request = urllib.request.Request(self.base + path, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30.0) as response:
                status = int(response.status)
                raw = response.read()
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            raw = exc.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RunFailure(f"无法连接行情摄入接口: {sanitize(exc)}") from exc
        text = raw.decode("utf-8", "replace")
        try:
            return status, (json.loads(text) if text else None)
        except json.JSONDecodeError:
            return status, text[:1000]


# ---------------------------------------------------------------------------
# 隔离栈
# ---------------------------------------------------------------------------


class Stack:
    def __init__(self, args: argparse.Namespace, console: Console, report: Report) -> None:
        self.args = args
        self.console = console
        self.report = report
        self.jar = Path(args.jar or DEFAULT_JAR)
        self.run_dir = Path(tempfile.mkdtemp(prefix="tradepulse-r20-chain-"))
        try:
            os.chmod(self.run_dir, 0o700)
        except OSError:
            pass
        self.container_name = PG_CONTAINER
        self.container_id: str | None = None
        self.fake: Any = None
        self.fake_mod: Any = None
        self.fake_base_url = ""
        self.pg_password = secrets.token_urlsafe(18)
        self.sandbox_password = secrets.token_urlsafe(12)
        self.executor_password = secrets.token_urlsafe(12)
        self.ingest_secret = secrets.token_hex(16)
        self.internal_token = secrets.token_hex(16)
        self.jwt_secret = secrets.token_hex(24)
        self.aes_key_b64 = base64.b64encode(os.urandom(32)).decode("ascii")
        for value in (self.pg_password, self.sandbox_password, self.executor_password,
                      self.ingest_secret, self.internal_token, self.jwt_secret, self.aes_key_b64):
            add_secret(value)
        self.runtime_port = 0
        self.java_proc: subprocess.Popen | None = None
        self.runtime_proc: subprocess.Popen | None = None
        self.runner_proc: subprocess.Popen | None = None
        self.active_engines: dict[str, dict[str, Any]] = {}
        self.engine_logs: list[Path] = []
        self.proc_env_records: list[dict[str, Any]] = []
        self.log_files: list[Path] = []
        self.db: "Db | None" = None
        self.api: HttpApi | None = None
        self.ingest: IngestClient | None = None
        self.java_log = self.run_dir / "java.log"
        self.runtime_log = self.run_dir / "runtime.log"
        self.runner_log = self.run_dir / "runner.log"
        self.fake_log_note = "in-process loopback fake server"
        self.log_files.extend([self.java_log, self.runtime_log, self.runner_log])

    # —— 基础命令 ——

    def _run(self, cmd: list[str], *, timeout: float = 60.0, input_text: str | None = None,
             env: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess:
        try:
            proc = subprocess.run(cmd, input=input_text, text=True, capture_output=True,
                                  timeout=timeout, env=env)
        except FileNotFoundError as exc:
            raise RunFailure(f"prerequisite: 缺少命令 {cmd[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise RunFailure(f"prerequisite: 命令超时 {cmd[0]} {' '.join(cmd[1:3])}") from exc
        if check and proc.returncode != 0:
            raise RunFailure(
                f"prerequisite: 命令失败 rc={proc.returncode} cmd={' '.join(cmd[:4])} "
                f"stderr={sanitize(proc.stderr.strip())[:400]}"
            )
        return proc

    def _docker_exec(self, args: list[str], *, timeout: float = 60.0, input_text: str | None = None,
                     check: bool = True) -> subprocess.CompletedProcess:
        assert self.container_id, "container not created"
        return self._run(["docker", "exec", "-i", self.container_id, *args],
                         timeout=timeout, input_text=input_text, check=check)

    def psql(self, sql: str, *, check: bool = True, timeout: float = 60.0) -> subprocess.CompletedProcess:
        return self._docker_exec(
            ["psql", "-U", PG_USER, "-d", PG_DB, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-f", "-"],
            timeout=timeout, input_text=sql, check=check,
        )

    def psql_loose(self, sql: str, *, timeout: float = 60.0) -> subprocess.CompletedProcess:
        return self._docker_exec(
            ["psql", "-U", PG_USER, "-d", PG_DB, "-X", "-q", "-f", "-"],
            timeout=timeout, input_text=sql, check=False,
        )

    # —— 预检 ——

    def preflight(self) -> None:
        self.report.check(0, "prerequisite: docker / java / Python venv 均可用",
                          shutil_which("docker") is not None and shutil_which("java") is not None and PY_BIN.exists(),
                          f"docker={shutil_which('docker') is not None} java={shutil_which('java') is not None} venv={PY_BIN.exists()}")
        if shutil_which("docker") is None or shutil_which("java") is None or not PY_BIN.exists():
            raise RunFailure("prerequisite: 缺少 docker / java / runtime/python/.venv")
        self.report.require(0, "prerequisite: 隔离 jar 存在", self.jar.is_file(), f"jar={self.jar}")
        inspect = self._run(["docker", "inspect", self.container_name], check=False, timeout=15)
        self.report.require(0, f"prerequisite: 容器 {self.container_name} 尚不存在（拒绝接管/删除未知容器）",
                            inspect.returncode != 0,
                            "docker inspect rc=" + str(inspect.returncode))
        for port in (PG_PORT, API_PORT):
            self.report.require(0, f"prerequisite: 端口 127.0.0.1:{port} 未被占用",
                                not port_in_use(port), "port_in_use=" + str(port_in_use(port)))

    # —— 启动 ——

    def start(self) -> None:
        self.preflight()
        self._start_fake()
        self._start_postgres()
        self._start_runtime()
        self._start_java(armed=True)
        self._verify_migrations()
        self._install_roles()
        self._init_clients()
        self._start_runner()
        self._record_stack_info()

    def _start_fake(self) -> None:
        sys.path.insert(0, str(HERE))
        import deepcoin_fake_server as fake_mod  # type: ignore

        self.fake_mod = fake_mod
        for secret in (getattr(fake_mod, "TEST_API_KEY", ""), getattr(fake_mod, "TEST_API_SECRET", ""),
                       getattr(fake_mod, "TEST_PASSPHRASE", "")):
            add_secret(secret)

        class TimedFakeDeepcoinServer(fake_mod.FakeDeepcoinServer):  # type: ignore[misc, valid-type]
            def _record(self, method: str, path: str, payload: Any) -> None:
                with self._lock:
                    self.requests_seen.append({
                        "time": iso_z(utc_now()),
                        "method": method,
                        "path": path,
                        "body": fake_mod._sanitize(payload) if payload is not None else None,
                    })

        server = TimedFakeDeepcoinServer(host="127.0.0.1", port=0)
        server.timeout_hold_sec = 0.4
        server.set_leverage("BTC-USDT-SWAP", 2, "cross", "merge")
        server.set_leverage("ETH-USDT-SWAP", 2, "cross", "merge")
        server.start()
        self.fake = server
        self.fake_base_url = server.base_url
        self.report.require(0, "prerequisite: 本地假 Deepcoin 仅绑定回环",
                            self.fake_base_url.startswith("http://127.0.0.1:"), f"base_url={self.fake_base_url}")
        self.report.check(0, "假服务 HMAC 校验/测试凭据已就绪（test key/secret/passphrase 仅内存使用）",
                          server.api_key == "r20-test-key" and server.api_secret == "r20-test-secret-key"
                          and server.passphrase == "r20-test-passphrase",
                          "fake credentials=test constants")

    def _start_postgres(self) -> None:
        cmd = [
            "docker", "run", "-d", "--name", self.container_name,
            "-e", f"POSTGRES_DB={PG_DB}",
            "-e", f"POSTGRES_USER={PG_USER}",
            "-e", f"POSTGRES_PASSWORD={self.pg_password}",
            "-p", f"127.0.0.1:{PG_PORT}:5432",
            PG_IMAGE,
        ]
        proc = self._run(cmd, timeout=60)
        lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        cid = lines[-1] if lines else ""
        if not re.fullmatch(r"[0-9a-f]{64}", cid):
            raise RunFailure(f"prerequisite: docker run 未返回完整容器 ID: {sanitize(cid)[:80]}")
        self.container_id = cid

        def pg_ready() -> bool:
            res = self._docker_exec(
                ["pg_isready", "-U", PG_USER, "-d", PG_DB], timeout=10, check=False
            )
            return res.returncode == 0

        try:
            wait_for("PostgreSQL 容器就绪", pg_ready, timeout=90, interval=1.0)
        except RunFailure:
            logs = self._run(["docker", "logs", "--tail", "30", self.container_name], check=False, timeout=20)
            raise RunFailure(f"prerequisite: PostgreSQL 未就绪: {sanitize((logs.stderr or logs.stdout)[:500])}")
        self.report.check(0, "隔离 PostgreSQL 已启动（一次性容器，空库）",
                          True, f"container={self.container_name} port=127.0.0.1:{PG_PORT} db={PG_DB}")

    def _java_env(self, armed: bool) -> dict[str, str]:
        env = os.environ.copy()
        env.update({
            "SPRING_DATASOURCE_URL": f"jdbc:postgresql://127.0.0.1:{PG_PORT}/{PG_DB}?ssl=false",
            "SPRING_DATASOURCE_USERNAME": PG_USER,
            "SPRING_DATASOURCE_PASSWORD": self.pg_password,
            "SERVER_PORT": str(API_PORT),
            "SERVER_ADDRESS": "127.0.0.1",
            "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": self.ingest_secret,
            "TRADEPULSE_INTERNAL_TOKEN": self.internal_token,
            "TRADEPULSE_JWT_SECRET": self.jwt_secret,
            "TRADEPULSE_SECRETS_AES_KEY": self.aes_key_b64,
            "TRADEPULSE_CANDLE_NOTIFY_LISTENER_ENABLED": "true",
            "TRADEPULSE_RISK_API_BASE_URL": f"http://127.0.0.1:{API_PORT}",
            "TRADEPULSE_DEEPCOIN_BASE_URL": self.fake_base_url,
        })
        if armed:
            env["TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED"] = "true"
        else:
            env.pop("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", None)
        return env

    def _start_java(self, armed: bool) -> None:
        if port_in_use(API_PORT):
            raise RunFailure(f"prerequisite: 端口 {API_PORT} 已被占用，无法启动隔离 Java")
        env = self._java_env(armed)
        log_file = open(self.java_log, "a", encoding="utf-8")
        cmd = [
            "java", "-jar", str(self.jar),
            f"--tradepulse.python-runtime.base-url=http://127.0.0.1:{self.runtime_port}",
            "--tradepulse.execution.signal-plan-poll-millis=1000",
        ]
        proc = subprocess.Popen(cmd, cwd=str(REPO_ROOT), env=env, stdout=log_file,
                                stderr=subprocess.STDOUT, start_new_session=True)
        log_file.close()
        self.java_proc = proc
        self.proc_env_records.append({
            "name": "java", "pid": proc.pid,
            "TRADEPULSE_DEEPCOIN_BASE_URL": self.fake_base_url,
            "TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED": "true" if armed else "(unset)",
        })

        def health_up() -> bool:
            if proc.poll() is not None:
                raise RunFailure(f"Java 提前退出 rc={proc.returncode}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{API_PORT}/actuator/health", timeout=3) as resp:
                    data = resp.read().decode("utf-8", "replace")
                    return resp.status == 200 and '"status":"UP"' in data.replace(" ", "")
            except Exception:  # noqa: BLE001
                return False

        try:
            wait_for("Java /actuator/health UP", health_up, timeout=180, interval=1.0)
        except RunFailure as exc:
            raise RunFailure(f"prerequisite: Java 未就绪（armed={armed}）: {exc}; log={self._log_tail(self.java_log)}")
        self.report.check(0, f"Java 隔离实例就绪（127.0.0.1:{API_PORT}，armed={'true' if armed else 'false'}）",
                          True, f"pid={proc.pid} jar={self.jar}")

    def _verify_migrations(self) -> None:
        assert self.db is None
        out = self._docker_exec([
            "psql", "-U", PG_USER, "-d", PG_DB, "-X", "-tA", "-c",
            "SELECT version || ':' || success FROM flyway_schema_history WHERE version IN ('67','68') ORDER BY installed_rank;",
        ])
        rows = [line.strip() for line in out.stdout.splitlines() if line.strip()]
        ok = rows == ["67:true", "68:true"]
        self.report.require(0, "Flyway 迁移 V1..V68 已应用（V67/V68 success）", ok, f"rows={rows}")
        check = self._docker_exec([
            "psql", "-U", PG_USER, "-d", PG_DB, "-X", "-tA", "-c",
            "SELECT to_regclass('public.order_submit_intents') IS NOT NULL, "
            "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='trade_tasks' AND column_name='execution_channel'), "
            "EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='fills' AND column_name='venue_trade_id');",
        ])
        self.report.require(0, "V67/V68 结构列存在（intents / execution_channel / fills.venue_trade_id）",
                            check.stdout.strip() == "t|t|t", f"actual={check.stdout.strip()}")

    def _install_roles(self) -> None:
        sandbox_sql_path = REPO_ROOT / "tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql"
        executor_sql_path = REPO_ROOT / "tradepulse-bootstrap/scripts/create_runtime_executor_role.sql"
        for path in (sandbox_sql_path, executor_sql_path):
            self.report.require(0, f"prerequisite: 角色脚本存在 {path.name}", path.is_file(), str(path))
        sandbox_sql = sandbox_sql_path.read_text(encoding="utf-8")
        executor_sql = executor_sql_path.read_text(encoding="utf-8")
        prefix = (
            f"\\set sandbox_password '{self.sandbox_password}'\n"
            f"\\set executor_password '{self.executor_password}'\n"
            f"\\set db_name '{PG_DB}'\n"
        )
        sandbox = self.psql(prefix + sandbox_sql, check=False)
        self.report.require(0, "runtime_sandbox 角色脚本执行成功（严格模式）",
                            sandbox.returncode == 0,
                            f"rc={sandbox.returncode} err={sanitize((sandbox.stderr or '')[-300:])}")
        # executor 脚本写死 GRANT CONNECT ON DATABASE tradepulse；隔离库下容错执行后统一补授权。
        executor = self.psql_loose(prefix + executor_sql)
        supplementary = f"""
ALTER ROLE runtime_sandbox WITH LOGIN PASSWORD '{self.sandbox_password}';
ALTER ROLE runtime_executor WITH LOGIN PASSWORD '{self.executor_password}';
GRANT CONNECT ON DATABASE "{PG_DB}" TO runtime_sandbox, runtime_executor;
GRANT USAGE ON SCHEMA public TO runtime_executor;
-- 现有 create_runtime_executor_role.sql 缺少 V67/V68 新表的权限；隔离栈临时补授（不改仓库脚本）。
GRANT SELECT ON TABLE trade_tasks TO runtime_executor;
GRANT SELECT, UPDATE ON TABLE order_submit_intents TO runtime_executor;
GRANT USAGE, SELECT ON SEQUENCE order_submit_intents_id_seq TO runtime_executor;
GRANT SELECT ON TABLE risk_states TO runtime_executor;
-- 第 25 轮 F-34：桶串行化改为事务级 advisory gate；Python 只需 SELECT 读取桶行身份解析规范门键，
-- 不再对桶行 FOR UPDATE，并撤销旧部署遗留的 UPDATE 授权。
REVOKE UPDATE ON TABLE strategy_allocations FROM runtime_executor;
GRANT SELECT ON TABLE strategy_allocations TO runtime_executor;
"""
        supp = self.psql(supplementary, check=False)
        self.report.require(0, "执行引擎运行角色与 V67/V68/第 24 轮补授权限就绪",
                            supp.returncode == 0,
                            f"executor_script_rc={executor.returncode} supp_rc={supp.returncode} "
                            f"err={sanitize((supp.stderr or '')[-200:])}")
        priv = self._docker_exec([
            "psql", "-U", PG_USER, "-d", PG_DB, "-X", "-tA", "-c",
            "SELECT has_table_privilege('runtime_executor','trade_tasks','SELECT'), "
            "has_table_privilege('runtime_executor','order_submit_intents','SELECT'), "
            "has_table_privilege('runtime_executor','order_submit_intents','UPDATE'), "
            "has_table_privilege('runtime_executor','orders','SELECT,UPDATE'), "
            "has_table_privilege('runtime_sandbox','signals','INSERT'), "
            "has_table_privilege('runtime_executor','risk_states','SELECT'), "
            "has_table_privilege('runtime_executor','strategy_allocations','SELECT'), "
            "has_table_privilege('runtime_executor','strategy_allocations','UPDATE');",
        ])
        self.report.require(0, "运行角色权限探针通过（trade_tasks/order_submit_intents/orders/signals/risk_states/strategy_allocations SELECT 且无 UPDATE）",
                            priv.stdout.strip() == "t|t|t|t|t|t|t|f", f"actual={priv.stdout.strip()}")

    def _init_clients(self) -> None:
        self.db = Db(
            f"host=127.0.0.1 port={PG_PORT} dbname={PG_DB} user={PG_USER} "
            f"password={self.pg_password} connect_timeout=5"
        )
        self.api = HttpApi(f"http://127.0.0.1:{API_PORT}")
        self.ingest = IngestClient(f"http://127.0.0.1:{API_PORT}", self.ingest_secret)

    def _start_runtime(self) -> None:
        self.runtime_port = free_port()
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        log_file = open(self.runtime_log, "a", encoding="utf-8")
        proc = subprocess.Popen(
            [str(PY_BIN), "-m", "uvicorn", "tradepulse_runtime.main:app",
             "--host", "127.0.0.1", "--port", str(self.runtime_port)],
            cwd=str(PY_DIR), env=env, stdout=log_file, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        log_file.close()
        self.runtime_proc = proc

        def healthy() -> bool:
            if proc.poll() is not None:
                raise RunFailure(f"Python Runtime 提前退出 rc={proc.returncode}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.runtime_port}/health", timeout=3) as resp:
                    return resp.status == 200 and '"status":"UP"' in resp.read().decode("utf-8", "replace").replace(" ", "")
            except Exception:  # noqa: BLE001
                return False

        try:
            wait_for("Python Runtime /health UP", healthy, timeout=90, interval=1.0)
        except RunFailure as exc:
            raise RunFailure(f"prerequisite: Python Runtime 未就绪: {exc}; log={self._log_tail(self.runtime_log)}")
        self.report.check(0, f"Python Runtime 就绪（127.0.0.1:{self.runtime_port}）",
                          True, f"pid={proc.pid}")

    def _sandbox_dsn(self) -> str:
        return (f"host=127.0.0.1 port={PG_PORT} dbname={PG_DB} user=runtime_sandbox "
                f"password={self.sandbox_password}")

    def _executor_dsn(self) -> str:
        return (f"host=127.0.0.1 port={PG_PORT} dbname={PG_DB} user=runtime_executor "
                f"password={self.executor_password}")

    def _runner_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.update({
            "PG_DSN": self._sandbox_dsn(),
            "RUNNER_ID": "r20-chain-runner",
            "SWEEP_INTERVAL_SEC": "3",
            "BARS_WINDOW": "300",
            "PYTHONUNBUFFERED": "1",
        })
        return env

    def _start_runner(self) -> None:
        log_file = open(self.runner_log, "a", encoding="utf-8")
        proc = subprocess.Popen(
            [str(PY_BIN), "-m", "tradepulse_runtime.strategy_runner.main"],
            cwd=str(PY_DIR), env=self._runner_env(), stdout=log_file,
            stderr=subprocess.STDOUT, start_new_session=True,
        )
        log_file.close()
        self.runner_proc = proc

        def armed() -> bool:
            if proc.poll() is not None:
                raise RunFailure(f"strategy runner 提前退出 rc={proc.returncode}")
            return "LISTEN candle_updated" in self._read_log(self.runner_log)

        try:
            wait_for("strategy runner LISTEN candle_updated", armed, timeout=45, interval=0.5)
        except RunFailure as exc:
            raise RunFailure(f"prerequisite: strategy runner 未就绪: {exc}; log={self._log_tail(self.runner_log)}")
        self.report.check(0, "strategy runner 已就绪（runtime_sandbox，LISTEN candle_updated）",
                          True, f"pid={proc.pid}")

    def _engine_env(self, runner_id: str, armed: bool) -> dict[str, str]:
        env = os.environ.copy()
        env.update({
            "PG_DSN": self._executor_dsn(),
            "RUNNER_ID": runner_id,
            "CLAIM_POLL_SEC": "0.5",
            "REAL_RECONCILE_SEC": "1",
            "TRADEPULSE_DEEPCOIN_BASE_URL": self.fake_base_url,
            "TRADEPULSE_SECRETS_AES_KEY": self.aes_key_b64,
            "TRADEPULSE_RISK_API_BASE_URL": f"http://127.0.0.1:{API_PORT}",
            "TRADEPULSE_INTERNAL_TOKEN": self.internal_token,
            "PYTHONUNBUFFERED": "1",
            "LOG_LEVEL": "INFO",
        })
        if armed:
            env["TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED"] = "true"
        else:
            env.pop("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", None)
        return env

    def wait_engine_ready(self, handle: dict[str, Any]) -> dict[str, Any]:
        name = handle["name"]
        proc = handle["proc"]
        log_path = handle["log"]

        def ready() -> bool:
            if proc.poll() is not None:
                raise RunFailure(f"engine {name} 提前退出 rc={proc.returncode} log={self._log_tail(log_path)}")
            return "LISTEN signal_created armed" in self._read_log(log_path)

        try:
            wait_for(f"execution engine {name} LISTEN armed", ready, timeout=30, interval=0.2)
        except RunFailure:
            self.stop_engine(name)
            raise
        return handle

    def start_engine(self, name: str, runner_id: str, armed: bool = True, *,
                     wait_ready: bool = True) -> dict[str, Any]:
        log_path = self.run_dir / f"engine-{name}.log"
        log_file = open(log_path, "a", encoding="utf-8")
        env = self._engine_env(runner_id, armed)
        proc = subprocess.Popen(
            [str(PY_BIN), "-m", "tradepulse_runtime.execution_engine.main"],
            cwd=str(PY_DIR), env=env, stdout=log_file, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        log_file.close()
        if log_path not in self.engine_logs:
            self.engine_logs.append(log_path)
        if log_path not in self.log_files:
            self.log_files.append(log_path)
        handle = {"name": name, "runner_id": runner_id, "pid": proc.pid, "proc": proc,
                  "log": log_path, "armed": armed}
        self.active_engines[name] = handle
        self.proc_env_records.append({
            "name": f"engine:{name}", "pid": proc.pid,
            "TRADEPULSE_DEEPCOIN_BASE_URL": self.fake_base_url,
            "TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED": "true" if armed else "(unset)",
        })
        if wait_ready:
            return self.wait_engine_ready(handle)
        return handle

    def stop_engine(self, name: str, *, kill: bool = False) -> None:
        handle = self.active_engines.pop(name, None)
        if handle is None:
            return
        self._stop_proc(handle["proc"], kill=kill)

    def stop_all_engines(self, *, kill: bool = False) -> None:
        for name in list(self.active_engines.keys()):
            self.stop_engine(name, kill=kill)

    def _stop_proc(self, proc: subprocess.Popen | None, *, kill: bool = False) -> None:
        if proc is None:
            return
        if proc.poll() is not None:
            return
        try:
            pgid = os.getpgid(proc.pid)
        except OSError:
            pgid = None
        sig = signal.SIGKILL if kill else signal.SIGTERM
        try:
            if pgid is not None:
                os.killpg(pgid, sig)
            else:
                proc.send_signal(sig)
        except OSError:
            pass
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            try:
                if pgid is not None:
                    os.killpg(pgid, signal.SIGKILL)
                else:
                    proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass

    def stop_java(self) -> None:
        self._stop_proc(self.java_proc)
        self.java_proc = None

    def restart_java(self, armed: bool) -> None:
        self.stop_java()
        # 等端口释放
        wait_for("端口 18096 释放", lambda: not port_in_use(API_PORT), timeout=15, interval=0.2)
        self._start_java(armed=armed)

    def stop_runner(self) -> None:
        self._stop_proc(self.runner_proc)
        self.runner_proc = None

    def stop_runtime(self) -> None:
        self._stop_proc(self.runtime_proc)
        self.runtime_proc = None

    def _read_log(self, path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def _log_tail(self, path: Path, lines: int = 12) -> str:
        text = self._read_log(path)
        tail = "\n".join(text.splitlines()[-lines:])
        return sanitize(tail)[-1200:]

    def _record_stack_info(self) -> None:
        self.report.stack_info = {
            "jar": str(self.jar),
            "container": self.container_name,
            "pgPort": PG_PORT,
            "pgDb": PG_DB,
            "apiPort": API_PORT,
            "runtimePort": self.runtime_port,
            "fakeBaseUrl": self.fake_base_url,
            "runDir": str(self.run_dir),
            "envNames": [
                "SPRING_DATASOURCE_URL", "SPRING_DATASOURCE_USERNAME", "SPRING_DATASOURCE_PASSWORD",
                "SERVER_PORT", "SERVER_ADDRESS", "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET",
                "TRADEPULSE_INTERNAL_TOKEN", "TRADEPULSE_JWT_SECRET", "TRADEPULSE_SECRETS_AES_KEY",
                "TRADEPULSE_CANDLE_NOTIFY_LISTENER_ENABLED", "TRADEPULSE_RISK_API_BASE_URL",
                "TRADEPULSE_DEEPCOIN_BASE_URL", "TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED",
                "PG_DSN", "RUNNER_ID", "CLAIM_POLL_SEC", "REAL_RECONCILE_SEC",
                "SWEEP_INTERVAL_SEC", "BARS_WINDOW",
            ],
            "dbPassword": "(masked)",
            "credentials": "r20 test constants only",
        }

    def cleanup(self) -> None:
        self.stop_all_engines(kill=True)
        self.stop_java()
        self.stop_runner()
        self.stop_runtime()
        if self.fake is not None:
            try:
                self.fake.shutdown()
            except Exception:  # noqa: BLE001
                pass
            self.fake = None
        if self.container_id:
            inspect = self._run(["docker", "inspect", "-f", "{{.Id}}", self.container_name],
                                check=False, timeout=15)
            current = inspect.stdout.strip()
            if inspect.returncode == 0 and current == self.container_id:
                self._run(["docker", "rm", "-f", self.container_name], check=False, timeout=30)
        try:
            import shutil
            shutil.rmtree(self.run_dir, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass

    def keep_stack(self) -> None:
        # 日志句柄由子进程持有；本进程退出时只关闭 fake server 线程，进程/容器保留供排查。
        pids = {name: h["pid"] for name, h in self.active_engines.items()}
        if self.java_proc is not None:
            pids["java"] = self.java_proc.pid
        if self.runner_proc is not None:
            pids["runner"] = self.runner_proc.pid
        if self.runtime_proc is not None:
            pids["runtime"] = self.runtime_proc.pid
        self.console.line(f"[KEEP] 失败栈已保留：container={self.container_name} run_dir={self.run_dir} pids={pids}")
        self.console.line("[KEEP] 注意：假 Deepcoin 服务运行在本脚本进程内，退出后不再监听；日志与数据库仍保留。")


def shutil_which(cmd: str) -> str | None:
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / cmd
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


class Db:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self._conn: Any = None

    def _connect(self) -> Any:
        import psycopg
        from psycopg.rows import dict_row
        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(self.dsn, row_factory=dict_row, autocommit=True)
        return self._conn

    def query(self, sql: str, params: tuple[Any, ...] | list[Any] | None = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params or ())
                return [dict(row) for row in cur.fetchall()]
        except Exception:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            raise

    def one(self, sql: str, params: tuple[Any, ...] | list[Any] | None = None) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: tuple[Any, ...] | list[Any] | None = None) -> Any:
        row = self.one(sql, params)
        if row is None:
            return None
        return next(iter(row.values()))

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:  # noqa: BLE001
                pass
            self._conn = None


# ---------------------------------------------------------------------------
# 场景执行与断言
# ---------------------------------------------------------------------------


def strategy_source(target: float) -> str:
    return f'''
TARGET = {target}

def on_bar(ctx):
    bar = ctx["bar"]
    c = float(bar["close"])
    if abs(c - TARGET) <= 0.0001:
        return {{"side": "BUY", "strength": "0.6",
                "stop": round(c * 0.93, 8), "target": round(c * 1.21, 8)}}
    return None
'''


class LedgerModel:
    """独立 Decimal 账务模型（与实现不含共享代码，按规格 §5.4 重新计算）。"""

    def __init__(self, cash: Decimal, ct_val: Decimal, leverage: int) -> None:
        self.cash = cash
        self.ct_val = ct_val
        self.leverage = int(leverage)
        self.contracts = Decimal("0")
        self.filled_contracts = Decimal("0")
        self.avg_fill_px: Decimal | None = None
        self.fee_total = Decimal("0")
        self.realized_pnl = Decimal("0")
        self.pos_qty = Decimal("0")
        self.pos_avg = Decimal("0")
        self.pos_margin = Decimal("0")
        self.order_margin = Decimal("0")

    def open_fill(self, contracts: Decimal, px: Decimal, fee: Decimal) -> dict[str, Decimal]:
        base = contracts * self.ct_val
        notional = base * px
        margin_add = divide_down(notional, Decimal(self.leverage)) if self.leverage != 1 else notional
        self.cash = self.cash - (margin_add + fee)
        if self.pos_qty > 0:
            self.pos_avg = divide_down(self.pos_qty * self.pos_avg + base * px, self.pos_qty + base)
            self.pos_margin = self.pos_margin + margin_add
            self.pos_qty = self.pos_qty + base
        else:
            self.pos_qty = base
            self.pos_avg = px
            self.pos_margin = margin_add
        self.order_margin = self.order_margin + margin_add
        self._merge_intent(contracts, px, fee, Decimal("0"))
        return {"base": base, "notional": notional, "margin_add": margin_add,
                "cash": self.cash, "pos_qty": self.pos_qty, "pos_avg": self.pos_avg,
                "pos_margin": self.pos_margin, "order_margin": self.order_margin}

    def close_fill(self, contracts: Decimal, px: Decimal, fee: Decimal) -> dict[str, Decimal]:
        base = contracts * self.ct_val
        if self.pos_qty <= 0 or base > self.pos_qty + Decimal("1e-12"):
            raise RunFailure(f"independent ledger: close {base} exceeds position {self.pos_qty}")
        closed_qty = min(base, self.pos_qty)
        margin_release = divide_down(self.pos_margin * closed_qty, self.pos_qty)
        pnl = (px - self.pos_avg) * closed_qty if self.leverage >= 0 else Decimal("0")
        # 方向固定 LONG（本脚本只开多/平多）
        self.cash = self.cash + margin_release + pnl - fee
        self.pos_qty = self.pos_qty - closed_qty
        if self.pos_qty <= 0:
            self.pos_qty = Decimal("0")
            self.pos_margin = Decimal("0")
            self.pos_avg = Decimal("0")
        else:
            self.pos_margin = self.pos_margin - margin_release
            if self.pos_margin < 0:
                self.pos_margin = Decimal("0")
        self.realized_pnl = self.realized_pnl + pnl
        self._merge_intent(contracts, px, fee, pnl)
        return {"base": base, "margin_release": margin_release, "pnl": pnl,
                "cash": self.cash, "pos_qty": self.pos_qty, "pos_avg": self.pos_avg,
                "pos_margin": self.pos_margin, "realized_pnl": self.realized_pnl}

    def _merge_intent(self, contracts: Decimal, px: Decimal, fee: Decimal, pnl: Decimal) -> None:
        old_filled = self.filled_contracts
        old_avg = self.avg_fill_px
        new_filled = old_filled + contracts
        if new_filled > 0:
            if old_filled > 0 and old_avg is not None:
                self.avg_fill_px = divide_down(old_filled * old_avg + contracts * px, new_filled)
            else:
                self.avg_fill_px = px
        self.filled_contracts = new_filled
        self.fee_total = self.fee_total + fee


class ChainCheck:
    def __init__(self, stack: Stack, console: Console, report: Report) -> None:
        self.stack = stack
        self.console = console
        self.report = report
        self.db = stack.db
        self.api = stack.api
        self.ingest = stack.ingest
        self.fake = stack.fake
        self.tasks: dict[str, dict[str, Any]] = {}
        self.accounts: dict[str, dict[str, Any]] = {}
        self.connections: dict[str, dict[str, Any]] = {}
        self.strategies: dict[str, dict[str, Any]] = {}
        self.snapshots: list[dict[str, Any]] = []
        self.accounting_rows: list[dict[str, str]] = []
        self.expected_order_sends: dict[str, dict[str, Any]] = {}
        self.expected_zero_sends: dict[str, dict[str, Any]] = {}
        self.expected_cancels: dict[str, dict[str, Any]] = {}
        self.fake_position_contracts: int = 0
        self.t1_reject_order: dict[str, Any] | None = None
        self.t1_timeout_order: dict[str, Any] | None = None
        self.t1_disconnect_order: dict[str, Any] | None = None
        self.t5_market_orders: dict[str, dict[str, Any]] = {}
        self.t1_open_position_id: int | None = None
        self.boundary1: datetime | None = None
        self.boundary2: datetime | None = None
        self.fake_mod = stack.fake_mod

    # —— 基础辅助 ——

    def api_call(self, method: str, path: str, payload: Any = None) -> tuple[int, Any]:
        assert self.api is not None
        return self.api.call(method, path, payload)

    def get_task_row(self, task_key: str) -> dict[str, Any]:
        task = self.tasks[task_key]
        row = self.db.one(
            "SELECT id, public_id, account_id, strategy_id, subscription_id, instrument_id, "
            "bar_interval, enabled, suspended_reason, archived, allocation_id, execution_channel, "
            "execution_connection_id FROM trade_tasks WHERE public_id = %s::uuid",
            (task["publicId"],),
        )
        if row is None:
            raise RunFailure(f"任务 {task_key} 不存在")
        return row

    def account_db_id(self, key: str) -> int:
        return int(self.accounts[key]["id"])

    def task_db_id(self, key: str) -> int:
        return int(self.tasks[key]["id"])

    def load_task_intents(self, task_db_id: int) -> list[dict[str, Any]]:
        return self.db.query(
            """
            SELECT i.id AS intent_id, i.order_id, i.client_order_id, i.account_id, i.trade_task_id,
                   i.allocation_id, i.connection_id AS intent_connection_id, i.venue AS intent_venue,
                   i.inst_id, i.market_instrument_id, i.direction, i.position_effect,
                   i.order_type AS intent_order_type, i.leverage AS intent_leverage,
                   i.contracts, i.contract_value, i.planned_base_qty, i.limit_price AS intent_limit_price,
                   i.ref_price, i.est_margin, i.state, i.venue_order_id, i.filled_contracts,
                   i.avg_fill_px, i.fee_total, i.fee_ccy, i.realized_pnl, i.send_attempts,
                   i.last_reason, i.last_detail, i.raw_last_response, i.cancel_requested_at,
                   i.cancel_sent_at, i.updated_at AS intent_updated_at,
                   o.public_id AS order_public_id, o.status AS order_status, o.mode AS order_mode,
                   o.venue AS order_venue, o.connection_id AS order_connection_id,
                   o.order_type AS order_type, o.limit_price, o.side, o.direction AS order_direction,
                   o.position_effect AS order_position_effect, o.leverage AS order_leverage,
                   o.margin AS order_margin, o.quantity AS order_quantity, o.price AS order_price,
                   o.client_order_id AS order_client_order_id, o.order_source, o.auto_executed,
                   o.reject_reason, o.venue_order_id AS order_venue_order_id,
                   o.trade_task_id AS order_trade_task_id, o.allocation_id AS order_allocation_id,
                   o.created_at AS order_created_at, o.updated_at AS order_updated_at
            FROM orders o
            JOIN order_submit_intents i ON i.order_id = o.id
            WHERE o.trade_task_id = %s
            ORDER BY i.id
            """,
            (task_db_id,),
        )

    def load_order_by_public(self, order_public_id: str) -> dict[str, Any] | None:
        return self.db.one(
            "SELECT * FROM orders WHERE public_id = %s::uuid", (order_public_id,)
        )

    def load_intent_by_order(self, order_id: int) -> dict[str, Any] | None:
        return self.db.one(
            "SELECT * FROM order_submit_intents WHERE order_id = %s", (order_id,)
        )

    def load_order_intent(self, order_public_id: str) -> dict[str, Any]:
        # 单事务 REPEATABLE READ 读取订单与意图，避免引擎提交事务的瞬间出现
        # “意图已 OPEN/已绑定 venue_order_id、订单行仍是旧快照”的混合读导致偶发误判。
        conn = self.db._connect()
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                cur.execute("SELECT * FROM orders WHERE public_id = %s::uuid", (order_public_id,))
                order = cur.fetchone()
                if order is None:
                    raise RunFailure(f"订单不存在 publicId={order_public_id}")
                cur.execute(
                    "SELECT * FROM order_submit_intents WHERE order_id = %s",
                    (int(order["id"]),),
                )
                intent = cur.fetchone()
                if intent is None:
                    raise RunFailure(f"订单 {order_public_id} 缺少 order_submit_intents 行")
        return self._flatten_order_intent(dict(order), dict(intent))

    @staticmethod
    def _flatten_order_intent(order: dict[str, Any], intent: dict[str, Any]) -> dict[str, Any]:
        row = dict(intent)
        row.update({
            "intent_id": intent["id"],
            "intent_connection_id": intent["connection_id"],
            "intent_venue": intent["venue"],
            "intent_order_type": intent["order_type"],
            "intent_leverage": intent["leverage"],
            "intent_limit_price": intent["limit_price"],
            "order_id": order["id"],
            "order_public_id": order["public_id"],
            "order_status": order["status"],
            "order_mode": order["mode"],
            "order_venue": order["venue"],
            "order_connection_id": order["connection_id"],
            "order_type": order["order_type"],
            "limit_price": order["limit_price"],
            "side": order["side"],
            "order_direction": order["direction"],
            "order_position_effect": order["position_effect"],
            "order_leverage": order["leverage"],
            "order_margin": order["margin"],
            "order_quantity": order["quantity"],
            "order_price": order["price"],
            "order_client_order_id": order["client_order_id"],
            "order_source": order["order_source"],
            "auto_executed": order["auto_executed"],
            "reject_reason": order["reject_reason"],
            "order_venue_order_id": order["venue_order_id"],
            "order_trade_task_id": order["trade_task_id"],
            "order_allocation_id": order["allocation_id"],
            "order_created_at": order["created_at"],
            "order_updated_at": order["updated_at"],
        })
        return row

    def load_position(self, task_db_id: int, direction: str = "LONG") -> dict[str, Any] | None:
        return self.db.one(
            "SELECT * FROM positions WHERE trade_task_id = %s AND direction = %s ORDER BY id LIMIT 1",
            (task_db_id, direction),
        )

    def load_fills_for_order(self, order_id: int) -> list[dict[str, Any]]:
        return self.db.query(
            "SELECT id, order_id, quantity, price, fee, direction, position_effect, leverage, "
            "venue, venue_trade_id, fee_ccy, contracts, realized_pnl, created_at "
            "FROM fills WHERE order_id = %s ORDER BY id",
            (order_id,),
        )

    def cash_of(self, account_key: str) -> Decimal:
        row = self.db.one("SELECT cash FROM accounts WHERE id = %s", (self.account_db_id(account_key),))
        if row is None:
            raise RunFailure(f"账户 {account_key} 不存在")
        return Decimal(str(row["cash"]))

    def fake_requests(self) -> list[dict[str, Any]]:
        with self.fake._lock:
            return [dict(item, body=redact_obj(item.get("body"))) for item in self.fake.requests_seen]

    def fake_write_counts(self) -> dict[str, int]:
        reqs = self.fake_requests()
        order_posts = [r for r in reqs if r["method"] == "POST" and r["path"] == "/deepcoin/trade/order"]
        cancel_posts = [r for r in reqs if r["method"] == "POST" and r["path"] == "/deepcoin/trade/cancel-order"]
        other_writes = [r for r in reqs if r["method"] != "GET"
                        and not (r["method"] == "POST" and r["path"] in (
                            "/deepcoin/trade/order", "/deepcoin/trade/cancel-order"))]
        reads = [r for r in reqs if r["method"] == "GET"]
        return {
            "total": len(reqs),
            "reads": len(reads),
            "writes": len(order_posts) + len(cancel_posts) + len(other_writes),
            "order_posts": len(order_posts),
            "cancel_posts": len(cancel_posts),
            "other_writes": len(other_writes),
        }

    def count_order_posts(self, cl_ord_id: str) -> int:
        reqs = self.fake_requests()
        return sum(1 for r in reqs if r["method"] == "POST"
                   and r["path"] == "/deepcoin/trade/order"
                   and isinstance(r.get("body"), dict) and r["body"].get("clOrdId") == cl_ord_id)

    def count_cancel_posts(self, ord_id: str) -> int:
        reqs = self.fake_requests()
        return sum(1 for r in reqs if r["method"] == "POST"
                   and r["path"] == "/deepcoin/trade/cancel-order"
                   and isinstance(r.get("body"), dict) and str(r["body"].get("ordId") or "") == ord_id)

    def count_requests(self, method: str, path: str) -> int:
        return sum(1 for r in self.fake_requests() if r["method"] == method and r["path"] == path)

    def record_expected_send(self, cl_ord_id: str, scenario: int, label: str) -> None:
        if cl_ord_id in self.expected_order_sends or cl_ord_id in self.expected_zero_sends:
            raise RunFailure(f"clOrdId 重复登记预期：{cl_ord_id}")
        self.expected_order_sends[cl_ord_id] = {"scenario": scenario, "label": label, "count": 1}

    def record_expected_zero(self, cl_ord_id: str, scenario: int, label: str) -> None:
        if cl_ord_id in self.expected_order_sends or cl_ord_id in self.expected_zero_sends:
            raise RunFailure(f"clOrdId 重复登记预期：{cl_ord_id}")
        self.expected_zero_sends[cl_ord_id] = {"scenario": scenario, "label": label}

    def record_expected_cancel(self, ord_id: str, scenario: int, label: str) -> None:
        if ord_id in self.expected_cancels:
            raise RunFailure(f"ordId 重复登记预期撤单：{ord_id}")
        self.expected_cancels[ord_id] = {"scenario": scenario, "label": label, "count": 1}

    def assert_no_new_writes(self, scenario: int, before: dict[str, int], label: str) -> None:
        after = self.fake_write_counts()
        ok = (after["writes"] == before["writes"] and after["order_posts"] == before["order_posts"]
              and after["cancel_posts"] == before["cancel_posts"] and after["other_writes"] == before["other_writes"])
        self.report.require(
            scenario, f"{label}：假服务写请求数不变", ok,
            f"before writes={before['writes']} order={before['order_posts']} cancel={before['cancel_posts']} "
            f"other={before['other_writes']} | after writes={after['writes']} order={after['order_posts']} "
            f"cancel={after['cancel_posts']} other={after['other_writes']}",
        )

    def sync_fake_position(self, contracts: int, direction: str = "LONG") -> None:
        self.fake_position_contracts = int(contracts)
        with self.fake._lock:
            self.fake.positions = (
                [] if int(contracts) <= 0 else [{
                    "instId": "BTC-USDT-SWAP",
                    "pos": str(int(contracts)),
                    "posSide": direction.lower(),
                    "mgnMode": "cross",
                    "mrgPosition": "merge",
                }]
            )

    def set_fake_instrument_position(self, inst_id: str, contracts: int, direction: str = "LONG") -> None:
        """替换单一标的的假服务持仓，保留其它标的（ETH T5 与 BTC T1 互不覆盖）。"""
        with self.fake._lock:
            others = [dict(p) for p in self.fake.positions if str(p.get("instId")) != str(inst_id)]
            if int(contracts) > 0:
                others.append({
                    "instId": str(inst_id),
                    "pos": str(int(contracts)),
                    "posSide": direction.lower(),
                    "mgnMode": "cross",
                    "mrgPosition": "merge",
                })
            self.fake.positions = others

    def reset_fake_account_state(self) -> None:
        with self.fake._lock:
            self.fake.positions = []
            self.fake.balances = [{
                "ccy": "USDT", "bal": "100000", "frozenBal": "0",
                "availBal": "100000", "unrealizedProfit": "0", "equity": "100000",
            }]
            self.fake.leverage = {
                "BTC-USDT-SWAP": {"instId": "BTC-USDT-SWAP", "lever": "2",
                                  "mgnMode": "cross", "mrgPosition": "merge"},
                "ETH-USDT-SWAP": {"instId": "ETH-USDT-SWAP", "lever": "2",
                                  "mgnMode": "cross", "mrgPosition": "merge"},
            }
            self.fake.orders.clear()
            self.fake.orders_by_cl.clear()
            self.fake.fills.clear()
            self.fake.order_behavior = "accept"
            self.fake.order_behaviors.clear()
            self.fake.behavior_queue.clear()
            self.fake.cancel_behavior = "accept"
            self.fake.cancel_behaviors.clear()
            self.fake.cancel_behavior_queue.clear()
            self.fake.timeout_hold_sec = 0.4
        self.fake_position_contracts = 0

    def snapshot(self, scenario: Any, label: str) -> None:
        if self.db is None:
            return
        try:
            data = {
                "scenario": scenario,
                "label": label,
                "capturedAt": iso_z(utc_now()),
                "accounts": self.db.query(
                    "SELECT id, public_id, category, mode, asset_class, venue, status, cash "
                    "FROM accounts ORDER BY id"
                ),
                "orders": self.db.query(
                    "SELECT id, public_id, account_id, trade_task_id, allocation_id, instrument_id, "
                    "side, direction, position_effect, order_type, limit_price, quantity, price, "
                    "leverage, margin, status, mode, venue, connection_id, venue_order_id, "
                    "client_order_id, order_source, reject_reason, created_at, updated_at "
                    "FROM orders ORDER BY id"
                ),
                "order_submit_intents": self.db.query(
                    "SELECT id, order_id, client_order_id, account_id, trade_task_id, allocation_id, "
                    "connection_id, venue, inst_id, market_instrument_id, direction, position_effect, "
                    "order_type, leverage, contracts, contract_value, planned_base_qty, limit_price, "
                    "ref_price, est_margin, state, venue_order_id, filled_contracts, avg_fill_px, "
                    "fee_total, fee_ccy, realized_pnl, send_attempts, last_reason, last_detail, "
                    "cancel_requested_at, cancel_sent_at, created_at, updated_at "
                    "FROM order_submit_intents ORDER BY id"
                ),
                "fills": self.db.query(
                    "SELECT id, order_id, quantity, price, fee, direction, position_effect, leverage, "
                    "venue, venue_trade_id, fee_ccy, contracts, realized_pnl, created_at "
                    "FROM fills ORDER BY id"
                ),
                "positions": self.db.query(
                    "SELECT id, account_id, instrument_id, trade_task_id, allocation_id, direction, "
                    "leverage, quantity, avg_price, margin, liquidation_price, strategy_id "
                    "FROM positions ORDER BY id"
                ),
                "trade_tasks": self.db.query(
                    "SELECT id, public_id, account_id, strategy_id, subscription_id, instrument_id, "
                    "bar_interval, amount, risk_pct, execution_mode, execution_channel, "
                    "execution_connection_id, allocation_id, enabled, suspended_reason, archived "
                    "FROM trade_tasks ORDER BY id"
                ),
                "position_plans": self.db.query(
                    "SELECT id, public_id, account_id, trade_task_id, strategy_id, signal_id, status, "
                    "origin, execution_mode, order_public_id, input, computed, execution_note, "
                    "auto_attempted_at, created_at FROM position_plans ORDER BY id"
                ),
                "shadow_orders": self.db.query(
                    "SELECT id, public_id, account_id, trade_task_id, strategy_id, signal_id, "
                    "instrument_id, side, reason, reason_detail, status, entry_price, opened_at "
                    "FROM shadow_orders ORDER BY id"
                ),
                "signals": self.db.query(
                    "SELECT id, strategy_id, subscription_id, instrument_id, interval, side, "
                    "bar_time, created_at FROM signals ORDER BY id"
                ),
            }
            self.snapshots.append(redact_obj(jsonable(data)))
        except Exception as exc:  # noqa: BLE001
            self.console.line(f"[warn] snapshot {scenario}/{label} failed: {sanitize(exc)}")

    def accounting_add(self, step: str, metric: str, formula: str, expected: Any, actual: Any) -> None:
        expected_s = dec_str(expected) if isinstance(expected, Decimal) else str(expected)
        actual_s = dec_str(actual) if isinstance(actual, Decimal) else str(actual)
        if isinstance(expected, Decimal) or isinstance(actual, Decimal):
            match = dec_eq(expected, actual)
        else:
            match = str(expected) == str(actual)
        self.accounting_rows.append({
            "step": step, "metric": metric, "formula": formula,
            "expected": expected_s, "actual": actual_s, "match": "PASS" if match else "FAIL",
        })
        self.report.require(
            1 if step.startswith("S1") else int(step[1]) if step.startswith("S") and step[1].isdigit() else 0,
            f"{step} 独立账务 {metric}", match,
            f"formula={formula} expected={expected_s} actual={actual_s}",
        )

    # —— API/DB 高层动作 ——

    def register_and_setup_user(self) -> None:
        suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))
        email = f"r20-chain-{int(time.time())}-{suffix}@tradepulse.local"
        password = "R20-chain-Pass-" + secrets.token_hex(8)
        status, body = self.api.register(email, password)
        self.report.require(0, "POST /api/v1/auth/register 返回 201 并取得令牌",
                            status == 201 and isinstance(body, dict) and bool(body.get("accessToken")),
                            f"status={status} email={email} body={text_body(body, 200)}")

    def create_connection(self, label_key: str) -> dict[str, Any]:
        status, body = self.api_call("POST", "/api/v1/exchange/connections", {
            "venue": "DEEPCOIN",
            "network": "MAINNET",
            "label": f"r20-chain-{label_key}",
            "permissions": "SPOT_READ,SPOT_TRADE",
            "apiKey": self.fake_mod.TEST_API_KEY,
            "apiSecret": self.fake_mod.TEST_API_SECRET,
            "passphrase": self.fake_mod.TEST_PASSPHRASE,
        })
        ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId")) \
            and body.get("venue") == "DEEPCOIN" and body.get("network") == "MAINNET" \
            and body.get("status") == "PENDING"
        self.report.require(0, f"POST /api/v1/exchange/connections 返回 201（DEEPCOIN/MAINNET/PENDING，{label_key}）",
                            ok, f"status={status} body={text_body(body, 300)}")
        return body

    def create_live_account(self, key: str, connection: dict[str, Any]) -> dict[str, Any]:
        status, body = self.api_call("POST", "/api/v1/accounts", {
            "category": "CRYPTO",
            "mode": "LIVE",
            "assetClass": "CRYPTO",
            "name": f"r20-chain-{key}",
            "cash": str(INITIAL_CASH),
            "venue": "DEEPCOIN",
            "network": "MAINNET",
            "connectionPublicId": connection["publicId"],
        })
        ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId")) \
            and body.get("category") == "CRYPTO" and body.get("mode") == "LIVE" \
            and body.get("assetClass") == "CRYPTO" and body.get("venue") == "DEEPCOIN" \
            and body.get("status") == "ACTIVE" and dec_eq(body.get("cash"), INITIAL_CASH)
        self.report.require(0, f"POST /api/v1/accounts 创建 LIVE CRYPTO 账户（{key}）",
                            ok, f"status={status} body={text_body({k: body.get(k) for k in ('publicId','category','mode','assetClass','venue','network','cash','status')} if isinstance(body, dict) else body, 300)}")
        row = self.db.one(
            "SELECT a.id, a.public_id, c.id AS connection_id FROM accounts a "
            "LEFT JOIN exchange_connections c ON c.account_id = a.id "
            "WHERE a.public_id = %s::uuid",
            (body["publicId"],),
        )
        if row is None:
            raise RunFailure(f"账户 {key} 未落库")
        account = {"key": key, "id": int(row["id"]), "publicId": str(body["publicId"]),
                   "connectionPublicId": connection["publicId"]}
        self.accounts[key] = account
        return account

    def verify_connection(self, key: str, connection: dict[str, Any]) -> None:
        before_uid = self.count_requests("GET", "/deepcoin/account/uid")
        before_bal = self.count_requests("GET", "/deepcoin/account/balances")
        status, body = self.api_call("POST", f"/api/v1/exchange/connections/{connection['publicId']}/verify", None)
        ok = status == 200 and isinstance(body, dict) and body.get("status") == "ACTIVE" \
            and body.get("verified") is True and not body.get("statusReason")
        self.report.require(0, f"连接 {key} 签名只读校验返回 ACTIVE（认为 uid+balances 成功）",
                            ok, f"status={status} body={text_body(body, 300)}")
        after_uid = self.count_requests("GET", "/deepcoin/account/uid")
        after_bal = self.count_requests("GET", "/deepcoin/account/balances")
        self.report.require(0, f"连接 {key} 校验实际调用假服务签名只读接口（uid/balances 计数增加）",
                            after_uid > before_uid and after_bal > before_bal,
                            f"uid {before_uid}->{after_uid} balances {before_bal}->{after_bal}")
        self.connections[key] = {"publicId": connection["publicId"],
                                 "dbId": int(self.db.scalar(
                                     "SELECT id FROM exchange_connections WHERE public_id=%s::uuid",
                                     (connection["publicId"],)))}
        acc = self.accounts.get(key)
        if acc is not None:
            get_status, acc_body = self.api_call("GET", f"/api/v1/accounts/{acc['publicId']}")
            self.report.require(
                0, f"账户 {key} 绑定连接校验后 verified/ACTIVE",
                get_status == 200 and isinstance(acc_body, dict) and acc_body.get("verified") is True
                and acc_body.get("authStatus") == "ACTIVE",
                f"status={get_status} body={text_body({k: acc_body.get(k) for k in ('authStatus','verified','statusReason')} if isinstance(acc_body, dict) else acc_body, 200)}",
            )

    def create_strategy(self, key: str, target_close: int) -> str:
        status, body = self.api_call("POST", "/api/v1/strategies", {
            "name": f"r20-chain-{key}",
            "assetClass": "CRYPTO",
            "dialect": "PYTHON",
            "sourceText": strategy_source(target_close),
        })
        ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId")) \
            and body.get("status") == "ACTIVE"
        self.report.require(0, f"POST /api/v1/strategies 创建策略 {key}（ACTIVE）",
                            ok, f"status={status} body={text_body({k: body.get(k) for k in ('publicId','status','name')} if isinstance(body, dict) else body, 300)}")
        return str(body["publicId"])

    def create_task(self, key: str, account_key: str, strategy_public_id: str,
                    execution_channel: str, connection_key: str | None,
                    instrument_id: str = INSTRUMENT) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "accountPublicId": self.accounts[account_key]["publicId"],
            "strategyPublicId": strategy_public_id,
            "instrumentId": instrument_id,
            "interval": INTERVAL,
            "amount": TASK_AMOUNT,
            "riskPct": TASK_RISK_PCT,
            "executionMode": "AUTO",
            "name": f"r20-chain-{key}",
            "executionChannel": execution_channel,
        }
        if connection_key:
            payload["executionConnectionPublicId"] = self.connections[connection_key]["publicId"]
        status, body = self.api_call("POST", "/api/v1/trade-tasks", payload)
        ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId")) \
            and body.get("enabled") is False and body.get("status") == "OFF" \
            and body.get("executionChannel") == execution_channel \
            and body.get("accountPublicId") == self.accounts[account_key]["publicId"]
        if execution_channel == "REAL":
            conn = body.get("executionConnection") if isinstance(body, dict) else None
            ok = ok and isinstance(conn, dict) and conn.get("publicId") == self.connections[connection_key]["publicId"] \
                and conn.get("status") == "ACTIVE"
        self.report.require(0, f"POST /api/v1/trade-tasks 创建交易 {key}（{execution_channel}）",
                            ok, f"status={status} body={text_body({k: body.get(k) for k in ('publicId','enabled','status','executionChannel','executionConnection','allocationPublicId')} if isinstance(body, dict) else body, 350)}")
        row = self.get_task_row_by_public(key, body["publicId"])
        task = {"key": key, "publicId": body["publicId"], "id": int(row["id"]),
                "account": account_key, "strategyPublicId": strategy_public_id,
                "channel": execution_channel, "connection": connection_key,
                "instrumentId": instrument_id}
        self.tasks[key] = task
        return task

    def get_task_row_by_public(self, key: str, public_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT id, public_id, account_id, strategy_id, subscription_id, instrument_id, "
            "bar_interval, enabled, suspended_reason, archived, allocation_id, execution_channel, "
            "execution_connection_id FROM trade_tasks WHERE public_id = %s::uuid",
            (public_id,),
        )
        if row is None:
            raise RunFailure(f"任务 {key} 落库后查询不到")
        return row

    def enable_task(self, task_key: str, *, expect_ok: bool = True, ack: bool = True) -> tuple[int, Any]:
        task = self.tasks[task_key]
        status, body = self.api_call("POST", f"/api/v1/trade-tasks/{task['publicId']}/enable",
                                     {"acknowledgedRisk": ack})
        if expect_ok:
            task_view = body.get("task") if isinstance(body, dict) else None
            expected_status = "RUNNING" if task["channel"] == "REAL" else "SHADOW"
            ok = status == 200 and isinstance(body, dict) and body.get("ok") is True \
                and isinstance(task_view, dict) and task_view.get("status") == expected_status \
                and task_view.get("enabled") is True and bool(task_view.get("allocationPublicId"))
            if task["channel"] == "REAL":
                ok = ok and bool(body.get("realNoticeZh")) and body.get("noticeZh") is None
            self.report.require(
                0, f"POST /enable 成功开启 {task_key}（enabled=true、status={expected_status}、分配资金桶）",
                ok, f"status={status} body={text_body({'ok': body.get('ok') if isinstance(body, dict) else body, 'realNoticeZh': body.get('realNoticeZh') if isinstance(body, dict) else None, 'failures': body.get('failures') if isinstance(body, dict) else None, 'task': {k: task_view.get(k) for k in ('status','enabled','allocationPublicId','executionChannel')} if isinstance(task_view, dict) else None}, 400)}",
            )
        return status, body

    def disable_task(self, task_key: str, *, close_positions: bool = False) -> tuple[int, Any]:
        task = self.tasks[task_key]
        status, body = self.api_call(
            "POST", f"/api/v1/trade-tasks/{task['publicId']}/disable",
            {"closePositions": close_positions},
        )
        ok = status == 200 and isinstance(body, dict) and body.get("enabled") is False \
            and body.get("status") == "OFF"
        self.report.require(0, f"POST /disable 关闭 {task_key}（enabled=false / OFF）",
                            ok, f"status={status} body={text_body({k: body.get(k) for k in ('status','enabled','pauseReason')} if isinstance(body, dict) else body, 250)}")
        return status, body

    def eligibility_account(self, account_key: str, connection_key: str | None = None) -> tuple[int, Any]:
        acc = self.accounts[account_key]
        query = f"accountPublicId={quote(acc['publicId'])}&instrumentId={quote(INSTRUMENT)}"
        if connection_key:
            query += f"&connectionPublicId={quote(self.connections[connection_key]['publicId'])}"
        return self.api_call("GET", f"/api/v1/execution/eligibility?{query}")

    def eligibility_task(self, task_key: str) -> tuple[int, Any]:
        task = self.tasks[task_key]
        return self.api_call("GET", f"/api/v1/execution/eligibility?tradeTaskPublicId={quote(task['publicId'])}")

    def get_task_view(self, task_key: str) -> dict[str, Any]:
        status, body = self.api_call("GET", f"/api/v1/trade-tasks/{self.tasks[task_key]['publicId']}")
        return body if status == 200 and isinstance(body, dict) else {}

    def create_close_order(self, task_key: str, quantity: str, *, direction: str = "LONG",
                           price: str | None = None, position_id: int | None = None,
                           timeout: float = 30.0) -> dict[str, Any]:
        task = self.tasks[task_key]
        acc = self.accounts[task["account"]]
        payload: dict[str, Any] = {
            "quantity": quantity,
            "direction": direction,
        }
        if price is not None:
            payload["price"] = price
        if position_id is not None:
            payload["positionId"] = position_id
        if task["channel"] == "REAL":
            payload["positionId"] = int(self.load_position(self.task_db_id(task_key))["id"]) if position_id is None else int(position_id)
        instrument_id = str(task.get("instrumentId") or INSTRUMENT)
        path = (f"/api/v1/paper/accounts/{acc['publicId']}/positions/"
                f"{quote(instrument_id, safe=':')}/close")
        status, body = self.api_call("POST", path, payload)
        ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
        self.report.require(0, f"平仓接口创建 {task_key} 平仓单成功（qty={quantity} base）",
                            ok, f"status={status} body={text_body(body, 350)}")
        return body

    def wait_order_intent(self, order_public_id: str, description: str,
                          predicate: Callable[[dict[str, Any]], bool] | None = None,
                          timeout: float = 30.0) -> dict[str, Any]:
        def probe() -> dict[str, Any] | None:
            row = self.load_order_intent(order_public_id)
            if predicate is None or predicate(row):
                return row
            return None
        return wait_for(description, probe, timeout=timeout, interval=0.1)

    def wait_pending_plan_order(self, task_key: str, timeout: float = 45.0) -> dict[str, Any]:
        task_id = self.task_db_id(task_key)

        def probe() -> dict[str, Any] | None:
            rows = [r for r in self.load_task_intents(task_id) if r["order_source"] == "PLAN"]
            if len(rows) == 1 and rows[0]["order_status"] == "NEW" and rows[0]["state"] == "PENDING":
                return rows[0]
            return None

        try:
            return wait_for(f"{task_key} 计划自动执行生成订单+意图（PENDING）", probe, timeout=timeout, interval=0.3)
        except RunFailure as exc:
            shadows = self.db.query(
                "SELECT reason, reason_detail, status, signal_id FROM shadow_orders WHERE trade_task_id=%s ORDER BY id",
                (task_id,),
            )
            plans = self.db.query(
                "SELECT public_id, status, origin, execution_mode, execution_note, auto_attempted_at "
                "FROM position_plans WHERE trade_task_id=%s ORDER BY id", (task_id,)
            )
            logs = self.db.query(
                "SELECT event, message, created_at FROM trade_task_logs WHERE trade_task_id=%s ORDER BY id DESC LIMIT 5",
                (task_id,),
            )
            raise RunFailure(
                f"{exc}；shadows={text_body(shadows, 300)} plans={text_body(plans, 300)} logs={text_body(logs, 300)}"
            )

    def wait_t5_plan_open(self, timeout: float = 45.0) -> dict[str, Any]:
        task_id = self.task_db_id("T5")

        def probe() -> dict[str, Any] | None:
            rows = [r for r in self.load_task_intents(task_id) if r["order_source"] == "PLAN"]
            if len(rows) == 1 and rows[0]["state"] == "OPEN" and rows[0]["venue_order_id"]:
                return rows[0]
            return None

        try:
            return wait_for("T5 计划开仓单由引擎发送并受理 OPEN", probe, timeout=timeout, interval=0.2)
        except RunFailure as exc:
            plans = self.db.query(
                "SELECT public_id, status, origin, execution_mode, execution_note, auto_attempted_at "
                "FROM position_plans WHERE trade_task_id=%s ORDER BY id", (task_id,)
            )
            logs = self.db.query(
                "SELECT event, message, created_at FROM trade_task_logs WHERE trade_task_id=%s ORDER BY id DESC LIMIT 5",
                (task_id,),
            )
            raise RunFailure(f"{exc}；plans={text_body(plans, 300)} logs={text_body(logs, 300)}")

    def wait_fake_post_order(self, cl_ord_id: str, timeout: float = 20.0) -> dict[str, Any]:
        def probe() -> dict[str, Any] | None:
            for req in self.fake_requests():
                if req["method"] == "POST" and req["path"] == "/deepcoin/trade/order" \
                        and isinstance(req.get("body"), dict) and req["body"].get("clOrdId") == cl_ord_id:
                    return req
            return None
        return wait_for(f"假服务收到 POST order clOrdId={cl_ord_id}", probe, timeout=timeout, interval=0.05)

    def ingest_candles(self, open_time: datetime, close_value: int, scenario: Any, label: str,
                       symbol: str = SYMBOL) -> None:
        candle = {
            "symbol": symbol,
            "interval": "5m",
            "openTime": iso_z(open_time),
            "open": str(close_value),
            "high": str(close_value + 1),
            "low": str(close_value - 1),
            "close": str(close_value),
            "volume": "10",
            "transport": "REST",
        }
        status, body = self.ingest.candles([candle])
        ok = status == 200 and isinstance(body, dict) and int(body.get("received", -1)) == 1
        self.report.require(
            scenario, f"{label}：签名 5m K 线摄入成功（openTime={iso_z(open_time)} close={close_value}）",
            ok, f"status={status} body={text_body(body, 200)}",
        )

    # —— 阶段前准备 ——

    def prepare_tasks(self, selected: set[int]) -> None:
        need_t1 = any(n in selected for n in (1, 2, 3, 4, 5, 6, 8, 9))
        need_t11 = 11 in selected
        need_t2 = any(n in selected for n in (6, 8))
        need_t3 = any(n in selected for n in (7, 10))
        need_t4 = 13 in selected
        need_t5 = 5 in selected
        need_a1 = need_t1 or need_t11 or need_t2
        need_a2 = need_t3
        need_a3 = need_t4
        need_a5 = need_t5

        suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))
        self.register_and_setup_user()

        conn1 = conn2 = conn3 = conn5 = None
        if need_a1:
            conn1 = self.create_connection("c1")
            self.create_live_account("A1", conn1)
        if need_a2:
            conn2 = self.create_connection("c2")
            self.create_live_account("A2", conn2)
        if need_a3:
            conn3 = self.create_connection("c3")
            self.create_live_account("A3", conn3)
        if need_a5:
            conn5 = self.create_connection("c5")
            self.create_live_account("A5", conn5)

        # 先确认连接校验，再创建策略/交易（业务路径：账户/连接/校验 → 资格 → 策略/交易）。
        if conn1 is not None:
            self.verify_connection("A1", conn1)
        if conn2 is not None:
            self.verify_connection("A2", conn2)
        if conn3 is not None:
            self.verify_connection("A3", conn3)
        if conn5 is not None:
            self.verify_connection("A5", conn5)

        # 预热 5m K 线（close=99000）：创建 BINANCE:SWAP:BTC-USDT 标的并提供有效参考价。
        warm_open = floor_5m(utc_now()) - BAR
        self.ingest_candles(warm_open, 99000, 0, "预热 K 线")
        inst = self.db.one("SELECT instrument_id, asset_class, venue, product_type, status FROM instruments WHERE instrument_id=%s", (INSTRUMENT,))
        self.report.require(0, "签名 SWAP K 线摄入自动建立行情标的 BINANCE:SWAP:BTC-USDT",
                            inst is not None and inst["asset_class"] == "CRYPTO" and inst["venue"] == "BINANCE"
                            and inst["product_type"] == "SWAP", f"row={text_body(inst, 200)}")
        if need_t5:
            self.ingest_candles(warm_open, ETH_TARGET - 100, 0, "预热 ETH K 线", symbol=ETH_SYMBOL)
            eth_inst = self.db.one(
                "SELECT instrument_id, asset_class, venue, product_type, status FROM instruments WHERE instrument_id=%s",
                (ETH_INSTRUMENT,),
            )
            self.report.require(0, "签名 SWAP K 线摄入自动建立行情标的 BINANCE:SWAP:ETH-USDT",
                                eth_inst is not None and eth_inst["asset_class"] == "CRYPTO"
                                and eth_inst["venue"] == "BINANCE" and eth_inst["product_type"] == "SWAP",
                                f"row={text_body(eth_inst, 200)}")

        if need_t1:
            s1 = self.create_strategy("T1", TARGET_OPEN)
            self.create_task("T1", "A1", s1, "REAL", "A1")
        if need_t11:
            s11 = self.create_strategy("T11", TARGET_OPEN)
            self.create_task("T11", "A1", s11, "SHADOW", None)
        if need_t2:
            s2 = self.create_strategy("T2", TARGET_SECOND)
            self.create_task("T2", "A1", s2, "REAL", "A1")
        if need_t3:
            s3 = self.create_strategy("T3", TARGET_SECOND)
            self.create_task("T3", "A2", s3, "REAL", "A2")
        if need_t4:
            s4 = self.create_strategy("T4", TARGET_SECOND)
            self.create_task("T4", "A3", s4, "REAL", "A3")
        if need_t5:
            s5 = self.create_strategy("T5", ETH_TARGET)
            self.create_task("T5", "A5", s5, "REAL", "A5", instrument_id=ETH_INSTRUMENT)

        # 资格预估（账户级：REAL/armed/allowed；在假交易所干净状态、杠杆=2 时运行）。
        if need_a1:
            st, body = self.eligibility_account("A1", "A1")
            ok = st == 200 and isinstance(body, dict) and body.get("executionChannel") == "REAL" \
                and body.get("realSubmitArmed") is True and body.get("allowed") is True \
                and isinstance(body.get("connection"), dict) \
                and body["connection"].get("publicId") == self.connections["A1"]["publicId"] \
                and body["connection"].get("status") == "ACTIVE"
            self.report.require(0, "GET /api/v1/execution/eligibility（账户+标的+连接）返回 REAL/armed/allowed",
                                ok, f"status={st} body={text_body({k: body.get(k) for k in ('executionChannel','realSubmitArmed','allowed','blockedCodes','connection')} if isinstance(body, dict) else body, 400)}")

        # 先开启不依赖边界的情景（fake 状态干净、杠杆 2、余额 100000）。
        if need_t4:
            self.enable_task("T4")
        if need_t3 and 7 not in selected:
            self.enable_task("T3")

        if need_t1:
            self.enable_task("T1")
            st, body = self.eligibility_task("T1")
            ok = st == 200 and isinstance(body, dict) and body.get("executionChannel") == "REAL" \
                and body.get("realSubmitArmed") is True and body.get("allowed") is True
            self.report.require(0, "开启后 GET /api/v1/execution/eligibility?tradeTaskPublicId=T1 返回 allowed=true",
                                ok, f"status={st} body={text_body({k: body.get(k) for k in ('executionChannel','realSubmitArmed','allowed','blockedCodes')} if isinstance(body, dict) else body, 350)}")
            task_row = self.get_task_row("T1")
            self.report.require(0, "T1 落库为 execution_channel=REAL 且绑定连接",
                                task_row.get("execution_channel") == "REAL"
                                and int(task_row.get("execution_connection_id") or 0) == self.connections["A1"]["dbId"],
                                f"channel={task_row.get('execution_channel')} connection_id={task_row.get('execution_connection_id')}")
        if need_t5:
            self.enable_task("T5")
            t5_row = self.get_task_row("T5")
            self.report.require(
                0, "T5 落库为 execution_channel=REAL、绑定 A5 连接且标的为 ETH 永续",
                t5_row.get("execution_channel") == "REAL"
                and int(t5_row.get("execution_connection_id") or 0) == self.connections["A5"]["dbId"]
                and t5_row.get("instrument_id") == ETH_INSTRUMENT,
                f"channel={t5_row.get('execution_channel')} connection_id={t5_row.get('execution_connection_id')} "
                f"instrument={t5_row.get('instrument_id')}",
            )
        if need_t11:
            self.enable_task("T11")
            st, body = self.eligibility_task("T11")
            self.report.require(
                0, "SHADOW 交易资格返回 SHADOW（非 REAL、不返回连接）",
                st == 200 and isinstance(body, dict) and body.get("executionChannel") == "SHADOW"
                and body.get("allowed") is False and body.get("connection") is None,
                f"status={st} body={text_body({k: body.get(k) for k in ('executionChannel','allowed','connection','blockedCodes')} if isinstance(body, dict) else body, 250)}",
            )

    def pre_boundary1_has_engine(self) -> None:
        # 边界 1 前故意保持执行引擎停止：先断言计划链路产物（PENDING）再由场景 1 启动引擎。
        self.stack.stop_all_engines(kill=True)

    def run_boundary1(self, selected: set[int]) -> None:
        need_t1 = any(n in selected for n in (1, 2, 3, 4, 5, 6, 8, 9))
        need_t11 = 11 in selected
        if not (need_t1 or need_t11):
            return
        self.pre_boundary1_has_engine()
        self.boundary1 = next_boundary(30.0)
        self.report.note(f"边界 1（UTC 5m）计划：{iso_z(self.boundary1)}（等待最多约 5 分钟）")
        wait_until_moment(self.boundary1 + timedelta(seconds=2), "boundary1")
        # 触发 K 线的开盘时间 = 边界前 5 分钟；边界时刻它刚收盘（否则 CryptoIngestService 拒绝未收盘 K 线）。
        trigger_open = self.boundary1 - BAR
        self.ingest_candles(trigger_open, TARGET_OPEN, 0, "边界 1 触发行情")
        if 5 in selected:
            self.ingest_candles(trigger_open, ETH_TARGET, 0, "边界 1 ETH 触发行情", symbol=ETH_SYMBOL)
        if 1 in selected:
            self.run_one(1, self.scenario_1)
        if 5 in selected:
            # 先确认 T5 计划开仓单已被引擎发送并 OPEN，避免其下单 POST 落入后续场景的零写计数窗口。
            self.wait_t5_plan_open()
        if 11 in selected:
            self.run_one(11, self.scenario_11)
        # 顺序说明：S6/S8 在 A1 的订单数仍为 1 时执行，避免默认 LOW 档「每日 5 笔」风控先于
        # D3/MARGIN_INSUFFICIENT 拦截（S2/S3/S5 的平仓单不跑开仓风控，但会计入当日笔数）。
        # S5 使用独立账户 A5 + ETH 永续（T5），其平仓单不占用 A1 的订单风控额度。
        for num, fn in [
            (4, self.scenario_4),
            (6, self.scenario_6),
            (8, self.scenario_8),
            (2, self.scenario_2),
            (3, self.scenario_3),
            (5, self.scenario_5),
            (7, self.scenario_7),
            (9, self.scenario_9),
        ]:
            if num in selected:
                self.run_one(num, fn)
    def run_boundary2(self, selected: set[int]) -> None:
        need_t3 = 10 in selected
        need_t4 = 13 in selected
        if not (need_t3 or need_t4):
            return
        self.stack.stop_all_engines(kill=True)
        # 场景 7 可能在安装阶段已启用 T3；如未选 S10 但选了 S13，上面已关闭。确认目标任务已开启。
        for key in (("T3",) if need_t3 else ()) + (("T4",) if need_t4 else ()):
            row = self.get_task_row(key)
            self.report.require(0, f"边界 2 前 {key} 处于开启状态（enabled=true）",
                                bool(row["enabled"]) and not row["archived"],
                                f"enabled={row['enabled']} channel={row['execution_channel']} conn={row['execution_connection_id']}")
        # 假交易所账号状态归零：避免上一阶段（A1）持仓/挂单污染 A2/A3 的归属校验。
        self.reset_fake_account_state()
        self.boundary2 = next_boundary(30.0)
        self.report.note(f"边界 2（UTC 5m）计划：{iso_z(self.boundary2)}（等待最多约 5 分钟）")
        wait_until_moment(self.boundary2 + timedelta(seconds=2), "boundary2")
        trigger_open2 = self.boundary2 - BAR
        self.ingest_candles(trigger_open2, TARGET_SECOND, 0, "边界 2 触发行情")
        # 先停用 T3 本地取消其 PENDING 单，再让双引擎只竞争 T4：否则 S13 的引擎会认领 T3 的 NEW 单。
        if need_t3:
            row = self.wait_pending_plan_order("T3")
            self.report.check(10, "边界 2 信号生成 T3 计划订单+意图（NEW/PENDING，引擎停止）",
                              row["order_status"] == "NEW" and row["state"] == "PENDING"
                              and row["order_mode"] == "LIVE" and row["order_venue"] == "DEEPCOIN",
                              f"order={row['order_public_id']} clOrdId={row['client_order_id']} contracts={dec_str(row['contracts'])}")
            self.snapshot(10, "T3 pending before disable")
            self.run_one(10, self.scenario_10_disable)
        if need_t4:
            row = self.wait_pending_plan_order("T4")
            self.report.check(13, "边界 2 信号生成 T4 计划订单+意图（NEW/PENDING，引擎停止）",
                              row["order_status"] == "NEW" and row["state"] == "PENDING"
                              and row["order_mode"] == "LIVE" and row["order_venue"] == "DEEPCOIN",
                              f"order={row['order_public_id']} clOrdId={row['client_order_id']} contracts={dec_str(row['contracts'])}")
            self.snapshot(13, "T4 pending before two-engine race")
            self.run_one(13, self.scenario_13)
        if need_t3:
            self.console.section("Scenario 10 (cont.): 启动/保持引擎不补发停用意图")
            try:
                self.scenario_10_engine_finish()
            except RunFailure:
                self.snapshot("10-failed", "failure state")
                raise
            self.snapshot(10, "after engine no-resend check")

    def run_one(self, num: int, fn: Callable[[], None]) -> None:
        self.console.section(f"Scenario {num}: {SCENARIO_TITLES[num]}")
        try:
            fn()
        except RunFailure:
            self.snapshot(f"{num}-failed", "failure state")
            raise
        self.snapshot(num, "after scenario")

    def execute(self, selected: set[int]) -> None:
        self.prepare_tasks(selected)
        if any(n in selected for n in (1, 2, 3, 4, 5, 6, 8, 9, 11)):
            self.run_boundary1(selected)
        if 7 in selected and not any(n in selected for n in (1, 2, 3, 4, 5, 6, 8, 9, 11)):
            # 仅 S7：不需要等待边界 1，但仍以干净 fake 状态完成负向/恢复验证。
            self.run_one(7, self.scenario_7)
        if any(n in selected for n in (10, 13)):
            if 10 not in selected and "T3" in self.tasks and bool(self.get_task_row("T3")["enabled"]):
                self.report.note("场景 7 已启用 T3；当前未选择场景 10 但需边界 2（场景 13），先关闭 T3 避免额外信号。")
                self.disable_task("T3")
                self.snapshot(7, "after cleanup disable T3")
            self.run_boundary2(selected)
        if 12 in selected:
            self.run_one(12, self.scenario_12)

    # —— 场景函数 ——

    def scenario_1(self) -> None:
        task = self.tasks["T1"]
        task_id = self.task_db_id("T1")
        row = self.wait_pending_plan_order("T1")
        cl = str(row["client_order_id"])
        order_pub = str(row["order_public_id"])
        contracts = Decimal(str(row["contracts"]))
        ct_val = Decimal(str(row["contract_value"]))
        leverage = int(row["intent_leverage"])
        self.report.require(1, "自动建单：orders.mode=LIVE / venue=DEEPCOIN / connection_id 绑定 / order_source=PLAN",
                            row["order_mode"] == "LIVE" and row["order_venue"] == "DEEPCOIN"
                            and int(row["order_connection_id"] or 0) == self.connections["A1"]["dbId"]
                            and int(row["order_trade_task_id"] or 0) == task_id
                            and row["order_source"] == "PLAN" and row["order_type"] == "MARKET"
                            and row["side"] == "BUY" and row["order_direction"] == "LONG"
                            and row["order_position_effect"] == "OPEN" and int(row["order_leverage"]) == 2,
                            f"order={order_pub} mode={row['order_mode']} venue={row['order_venue']} "
                            f"conn={row['order_connection_id']} task={row['order_trade_task_id']} source={row['order_source']} "
                            f"side={row['side']} dir={row['order_direction']} effect={row['order_position_effect']} lev={row['order_leverage']}")
        self.report.require(1, "意图：state=PENDING、clientOrderId ^TP[A-Z0-9]{18}$、contracts/ctVal/leverage 合法",
                            row["state"] == "PENDING" and re.fullmatch(r"TP[A-Z0-9]{18}", cl) is not None
                            and contracts >= 2 and contracts == contracts.to_integral_value()
                            and ct_val == Decimal("0.001") and 1 <= leverage <= 10
                            and row["intent_venue"] == "DEEPCOIN" and row["inst_id"] == "BTC-USDT-SWAP"
                            and row["market_instrument_id"] == INSTRUMENT
                            and dec_eq(row["planned_base_qty"], row["order_quantity"])
                            and int(row["send_attempts"]) == 0 and dec_eq(row["filled_contracts"], 0),
                            f"intent={row['intent_id']} state={row['state']} clOrdId={cl} contracts={dec_str(contracts)} "
                            f"ctVal={dec_str(ct_val)} lev={leverage} plannedBase={dec_str(row['planned_base_qty'])} send_attempts={row['send_attempts']}")
        self.record_expected_send(cl, 1, "T1 open")
        self.snapshot(1, "T1 plan order PENDING before submit")

        self.stack.start_engine("main", "r20-chain-exec", armed=True)
        opened = self.wait_order_intent(
            order_pub, "T1 意图 OPEN（已受理）",
            lambda r: r["state"] == "OPEN" and bool(r["venue_order_id"]),
            timeout=45.0,
        )
        venue_ord = str(opened["venue_order_id"])
        self.report.require(1, "引擎提交后意图 OPEN、订单 SUBMITTED、venue_order_id 绑定",
                            opened["state"] == "OPEN" and opened["order_status"] == "SUBMITTED"
                            and opened["venue_order_id"] == venue_ord
                            and opened["order_venue_order_id"] == venue_ord
                            and opened["order_venue"] == "DEEPCOIN" and int(opened["send_attempts"]) == 1,
                            f"order={order_pub} status={opened['order_status']} venue_order_id={venue_ord} send_attempts={opened['send_attempts']}")
        post_count = self.count_order_posts(cl)
        self.report.require(1, "假服务收到且仅收到 1 次 POST /deepcoin/trade/order",
                            post_count == 1, f"clOrdId={cl} count={post_count}")
        req = self.wait_fake_post_order(cl)
        body = req["body"] if isinstance(req.get("body"), dict) else {}
        expected_body = {
            "instId": "BTC-USDT-SWAP", "tdMode": "cross", "side": "buy", "posSide": "long",
            "mrgPosition": "merge", "ordType": "market", "sz": str(int(contracts)), "clOrdId": cl,
        }
        body_ok = all(str(body.get(k)) == v for k, v in expected_body.items()) \
            and body.get("px") in (None, "") and "reduceOnly" not in body
        self.report.require(1, "下单请求体符合固定映射（market/cross/merge/buy/long/sz=contracts/clOrdId，无 px/reduceOnly）",
                            body_ok, f"body={text_body(body, 300)}")
        fake_order = self.fake_order(cl)
        self.report.require(1, "假交易所订单已受理 live（accFillSz=0）",
                            fake_order is not None and fake_order.get("state") == "live"
                            and str(fake_order.get("ordId")) == venue_ord,
                            f"fake_order={text_body({k: fake_order.get(k) for k in ('ordId','clOrdId','state','sz','px')} if fake_order else None, 200)}")

        # 查询接口（submit-intents 不返回 raw_last_response）与引擎只读查询。
        st, intents = self.api_call("GET", f"/api/v1/trade-tasks/{task['publicId']}/submit-intents")
        view = next((i for i in intents if isinstance(i, dict) and i.get("clientOrderId") == cl), None) \
            if isinstance(intents, list) else None
        self.report.require(1, "GET /trade-tasks/{id}/submit-intents 可查询意图（OPEN、绑定 venueOrderId、无 raw 字段）",
                            st == 200 and view is not None and view.get("state") == "OPEN"
                            and view.get("venueOrderId") == venue_ord
                            and "raw_last_response" not in view and "rawLastResponse" not in view,
                            f"status={st} view={text_body(view, 350)}")
        get_before = self.count_requests("GET", "/deepcoin/trade/orderByID")
        try:
            wait_for("引擎只读对账调用 GET /deepcoin/trade/orderByID",
                     lambda: self.count_requests("GET", "/deepcoin/trade/orderByID") > get_before,
                     timeout=12.0, interval=0.2)
            query_ok = True
        except RunFailure:
            query_ok = False
        self.report.require(1, "OPEN 期间对账发起只读查询（GET /deepcoin/trade/orderByID 计数增加）",
                            query_ok, f"before={get_before} after={self.count_requests('GET', '/deepcoin/trade/orderByID')}")

        # —— 独立账务：部分成交 → 最终成交 ——
        model = LedgerModel(INITIAL_CASH, ct_val, leverage)
        c1 = max(Decimal(1), (contracts // 3))
        c2 = contracts - c1
        px1, fee1 = Decimal("101000"), Decimal("0.10")
        px2, fee2 = Decimal("102000"), Decimal("0.25")

        fill1 = self.fake.fill_order(cl, c1, px=px1, fee=fee1)
        self.sync_fake_position(int(c1))
        partial = self.wait_order_intent(
            order_pub, "部分成交后意图 PARTIAL",
            lambda r: r["state"] == "PARTIAL" and dec_eq(r["filled_contracts"], c1),
            timeout=25.0,
        )
        exp1 = model.open_fill(c1, px1, fee1)
        self.report.require(1, "部分成交：意图 PARTIAL、filled_contracts/avg/fee/fills 行一致",
                            partial["state"] == "PARTIAL" and dec_eq(partial["filled_contracts"], c1)
                            and dec_eq(partial["avg_fill_px"], px1) and dec_eq(partial["fee_total"], fee1)
                            and partial["order_status"] == "SUBMITTED" and len(self.load_fills_for_order(int(partial["order_id"]))) == 1
                            and dec_eq(partial["order_margin"], exp1["order_margin"]),
                            f"state={partial['state']} filled={dec_str(partial['filled_contracts'])} avg={dec_str(partial['avg_fill_px'])} "
                            f"fee_total={dec_str(partial['fee_total'])} order_status={partial['order_status']} "
                            f"order_margin={dec_str(partial['order_margin'])} fills={len(self.load_fills_for_order(int(partial['order_id'])))}")
        pos1 = self.load_position(task_id)
        self.report.require(1, "部分成交后持仓/现金/保证金符合规格 §5.4",
                            pos1 is not None and dec_eq(pos1["quantity"], exp1["pos_qty"])
                            and dec_eq(pos1["avg_price"], exp1["pos_avg"])
                            and dec_eq(pos1["margin"], exp1["pos_margin"])
                            and int(pos1["trade_task_id"]) == task_id
                            and dec_eq(self.cash_of("A1"), exp1["cash"]),
                            f"pos={text_body({k: pos1.get(k) for k in ('quantity','avg_price','margin','leverage','direction')} if pos1 else None, 200)} cash={dec_str(self.cash_of('A1'))}")
        self.accounting_add("S1-partial", "base_qty", "contracts×ctVal", exp1["base"], pos1["quantity"] if pos1 else None)
        self.accounting_add("S1-partial", "margin_add", "base×101000/L", exp1["margin_add"], pos1["margin"] if pos1 else None)
        self.accounting_add("S1-partial", "cash", "100000-(margin_add+fee)", exp1["cash"], self.cash_of("A1"))
        self.accounting_add("S1-partial", "intent_avg_px", "fill avg=101000", px1, partial["avg_fill_px"])
        self.accounting_add("S1-partial", "intent_fee", "fee_total=0.10", fee1, partial["fee_total"])

        fill2 = self.fake.fill_order(cl, c2, px=px2, fee=fee2)
        self.sync_fake_position(int(contracts))
        final = self.wait_order_intent(
            order_pub, "最终成交后意图 FILLED",
            lambda r: r["state"] == "FILLED" and dec_eq(r["filled_contracts"], contracts),
            timeout=25.0,
        )
        exp2 = model.open_fill(c2, px2, fee2)
        fills = self.load_fills_for_order(int(final["order_id"]))
        pos2 = self.load_position(task_id)
        expected_avg = divide_down(c1 * px1 + c2 * px2, contracts)
        self.report.require(1, "最终成交：intent/order FILLED、filled_contracts==contracts、2 笔 fills",
                            final["state"] == "FILLED" and final["order_status"] == "FILLED"
                            and dec_eq(final["filled_contracts"], final["contracts"])
                            and dec_eq(final["filled_contracts"], contracts)
                            and dec_eq(final["avg_fill_px"], expected_avg)
                            and dec_eq(final["fee_total"], fee1 + fee2)
                            and dec_eq(final["realized_pnl"], 0)
                            and len(fills) == 2,
                            f"state={final['state']} order_status={final['order_status']} "
                            f"filled_contracts={dec_str(final['filled_contracts'])} contracts={dec_str(final['contracts'])} "
                            f"avg={dec_str(final['avg_fill_px'])} fee_total={dec_str(final['fee_total'])} fills={len(fills)}")
        self.report.require(1, "最终成交后持仓/现金/order.margin/fills 字段符合规格 §5.4",
                            pos2 is not None and dec_eq(pos2["quantity"], exp2["pos_qty"])
                            and dec_eq(pos2["avg_price"], exp2["pos_avg"])
                            and dec_eq(pos2["margin"], exp2["pos_margin"])
                            and dec_eq(self.cash_of("A1"), exp2["cash"])
                            and dec_eq(final["order_margin"], exp2["order_margin"])
                            and all(f["venue"] == "DEEPCOIN" and f["fee_ccy"] == "USDT" for f in fills)
                            and dec_eq(fills[0]["contracts"], c1) and dec_eq(fills[1]["contracts"], c2)
                            and dec_eq(fills[0]["fee"], fee1) and dec_eq(fills[1]["fee"], fee2)
                            and int(pos2["leverage"]) == leverage and pos2["direction"] == "LONG",
                            f"pos={text_body({k: pos2.get(k) for k in ('quantity','avg_price','margin','leverage','direction','trade_task_id')} if pos2 else None, 250)} "
                            f"cash={dec_str(self.cash_of('A1'))} order_margin={dec_str(final['order_margin'])}")
        self.t1_open_position_id = int(pos2["id"]) if pos2 else None
        self.accounting_add("S1-final", "contracts_total", "C1+C2=K", contracts, final["filled_contracts"])
        self.accounting_add("S1-final", "avg_fill_px", "(C1×101000+C2×102000)/K", expected_avg, final["avg_fill_px"])
        self.accounting_add("S1-final", "position_qty", "K×0.001", exp2["pos_qty"], pos2["quantity"] if pos2 else None)
        self.accounting_add("S1-final", "position_avg", "weighted avg", exp2["pos_avg"], pos2["avg_price"] if pos2 else None)
        self.accounting_add("S1-final", "position_margin", "margin1+margin2", exp2["pos_margin"], pos2["margin"] if pos2 else None)
        self.accounting_add("S1-final", "order_margin", "sum marginAdd", exp2["order_margin"], final["order_margin"])
        self.accounting_add("S1-final", "cash", "100000-(margin1+f1)-(margin2+f2)", exp2["cash"], self.cash_of("A1"))
        self.accounting_add("S1-final", "fee_total", "f1+f2=0.35", fee1 + fee2, final["fee_total"])

    def scenario_4(self) -> None:
        rows = self.load_task_intents(self.task_db_id("T1"))
        plan_rows = [r for r in rows if r["order_source"] == "PLAN"]
        if not plan_rows:
            raise RunFailure("[S4] 缺少 T1 计划订单")
        target = plan_rows[0]
        cl = str(target["client_order_id"])
        order_id = int(target["order_id"])
        fills_before = self.load_fills_for_order(order_id)
        pos_before = self.load_position(self.task_db_id("T1"))
        cash_before = self.cash_of("A1")
        intents_before = self.db.one(
            "SELECT filled_contracts, avg_fill_px, fee_total, realized_pnl FROM order_submit_intents WHERE order_id=%s",
            (order_id,),
        )
        with self.fake._lock:
            source_fill = None
            for fill in reversed(self.fake.fills):
                if fill.get("clOrdId") == cl:
                    source_fill = dict(fill)
                    break
            if source_fill is None:
                raise RunFailure("[S4] 假服务中未找到 T1 成交可复制")
            self.fake.fills.append(dict(source_fill))
            fake_count_after_inject = len(self.fake.fills)
        fills_get_before = self.count_requests("GET", "/deepcoin/trade/fills")
        try:
            wait_for("重复成交后引擎再次拉取 GET /deepcoin/trade/fills",
                     lambda: self.count_requests("GET", "/deepcoin/trade/fills") > fills_get_before,
                     timeout=12.0, interval=0.2)
        except RunFailure:
            pass
        time.sleep(1.6)
        with self.fake._lock:
            # 移除刚追加的重复项（保留原成交）
            self.fake.fills = [dict(f) for f in self.fake.fills[:-1]]
        fills_after = self.load_fills_for_order(order_id)
        intents_after = self.db.one(
            "SELECT filled_contracts, avg_fill_px, fee_total, realized_pnl FROM order_submit_intents WHERE order_id=%s",
            (order_id,),
        )
        pos_after = self.load_position(self.task_db_id("T1"))
        self.report.require(
            4, "重复 tradeId 推送后 fills 仍为 2 行（唯一索引/去重生效）",
            len(fills_after) == len(fills_before) == 2 and fake_count_after_inject == len(fills_before) + 1,
            f"db_before={len(fills_before)} db_after={len(fills_after)} fake_fills_after_inject={fake_count_after_inject} "
            f"tradeIds={[f['venue_trade_id'] for f in fills_after]}",
        )
        self.report.require(
            4, "重复推送后意图累计成交/均价/手续费/已实现盈亏不翻倍",
            intents_before == intents_after,
            f"before={text_body(intents_before, 200)} after={text_body(intents_after, 200)}",
        )
        self.report.require(
            4, "重复推送后持仓与现金不变",
            pos_before == pos_after and dec_eq(cash_before, self.cash_of("A1")),
            f"pos_before={text_body({k: pos_before.get(k) for k in ('quantity','avg_price','margin')} if pos_before else None, 150)} "
            f"pos_after={text_body({k: pos_after.get(k) for k in ('quantity','avg_price','margin')} if pos_after else None, 150)} "
            f"cash={dec_str(self.cash_of('A1'))}",
        )

    def scenario_2(self) -> None:
        self.sync_fake_position(self.fake_position_contracts)
        pos_before = self.load_position(self.task_db_id("T1"))
        cash_before = self.cash_of("A1")
        writes_before = self.fake_write_counts()
        self.fake.set_order_behavior("reject")
        order = self.create_close_order("T1", "0.001")
        order_pub = str(order["publicId"])
        row = self.load_order_intent(order_pub)
        cl = str(row["client_order_id"])
        self.record_expected_send(cl, 2, "explicit reject close")
        fills_before = len(self.load_fills_for_order(int(row["order_id"])))
        self.report.require(2, "显式拒绝单已创建（LIVE/DEEPCOIN/CLOSE/1 张）",
                            row["order_status"] in ("NEW", "SUBMITTED", "REJECTED")
                            and row["order_mode"] == "LIVE" and row["order_venue"] == "DEEPCOIN"
                            and dec_eq(row["contracts"], 1) and row["order_position_effect"] == "CLOSE",
                            f"order={order_pub} clOrdId={cl} order_status={row['order_status']} state={row['state']} "
                            f"contracts={dec_str(row['contracts'])}")
        rejected = self.wait_order_intent(
            order_pub, "假服务 sCode≠0 后订单/意图 REJECTED",
            lambda r: r["order_status"] == "REJECTED" and r["state"] == "REJECTED",
            timeout=25.0,
        )
        self.fake.set_order_behavior("accept")
        after_writes = self.fake_write_counts()
        self.report.require(2, "订单与意图均 REJECTED，reject_reason 以 VENUE_REJECTED: 开头",
                            rejected["order_status"] == "REJECTED" and rejected["state"] == "REJECTED"
                            and str(rejected["reject_reason"] or "").startswith("VENUE_REJECTED:")
                            and str(rejected["last_reason"] or "").startswith("VENUE_REJECTED:"),
                            f"order_status={rejected['order_status']} intent_state={rejected['state']} "
                            f"reject_reason={rejected['reject_reason']} last_reason={rejected['last_reason']}")
        self.report.require(2, "明确拒绝：零 fills、持仓/现金不变、该单仅 1 次下单 POST",
                            len(self.load_fills_for_order(int(rejected["order_id"]))) == fills_before == 0
                            and self.load_position(self.task_db_id("T1")) == pos_before
                            and dec_eq(self.cash_of("A1"), cash_before)
                            and int(rejected["send_attempts"]) == 1
                            and self.count_order_posts(cl) == 1
                            and after_writes["order_posts"] == writes_before["order_posts"] + 1,
                            f"fills={len(self.load_fills_for_order(int(rejected['order_id'])))} "
                            f"send_attempts={rejected['send_attempts']} posts={self.count_order_posts(cl)} "
                            f"fake_order_posts {writes_before['order_posts']}->{after_writes['order_posts']}")
        self.t1_reject_order = rejected

    def scenario_3(self) -> None:
        self.sync_fake_position(self.fake_position_contracts)
        task_id = self.task_db_id("T1")
        # —— 超时：fake 建单后挂起断连；意图先 UNKNOWN，立即杀引擎，恢复假订单后重启恢复 ——
        pos_before = self.load_position(task_id)
        cash_before = self.cash_of("A1")
        self.fake.set_order_behavior("timeout")
        self.fake.timeout_hold_sec = 0.35
        order = self.create_close_order("T1", "0.001")
        order_pub = str(order["publicId"])
        pending = self.load_order_intent(order_pub)
        cl = str(pending["client_order_id"])
        self.record_expected_send(cl, 3, "timeout close")
        self.report.require(3, "超时单以 PENDING 意图建立（引擎运行中，即将发送唯一一次）",
                            pending["state"] in ("PENDING", "SENDING", "UNKNOWN"),
                            f"order={order_pub} clOrdId={cl} state={pending['state']}")
        req = self.wait_fake_post_order(cl, timeout=15.0)

        def hide_fake_order() -> dict[str, Any] | None:
            with self.fake._lock:
                ord_id = self.fake.orders_by_cl.get(cl)
                if ord_id is None:
                    return None
                self.fake.orders_by_cl.pop(cl, None)
                return dict(self.fake.orders.pop(ord_id))

        # 假 handler 先记录请求、再建单、再挂起 timeout；等内部订单出现后立刻隐藏，避免旧引擎对账提前绑定。
        hidden: dict[str, Any] | None = None
        try:
            hidden = wait_for("timeout 内部订单已创建并隐藏", hide_fake_order, timeout=5.0, interval=0.01)
        except RunFailure:
            hidden = None
        self.report.require(3, "假服务 timeout 行为已创建内部订单但响应挂起（隐藏供恢复断言）",
                            hidden is not None and bool(hidden.get("ordId")),
                            f"fake_body={text_body(req.get('body'), 250)} hidden_ordId={hidden.get('ordId') if hidden else None}")
        unknown = wait_for(
            "超时意图进入 UNKNOWN",
            lambda: (lambda r: r if r["state"] == "UNKNOWN" else None)(self.load_order_intent(order_pub)),
            timeout=15.0, interval=0.03,
        )
        # 立刻杀引擎，避免它在重启前完成对账恢复记录。
        self.stack.stop_all_engines(kill=True)
        self.report.require(3, "超时后意图 UNKNOWN、未绑定 venue_order_id、POST 计数=1、send_attempts=1",
                            unknown["state"] == "UNKNOWN" and not unknown["venue_order_id"]
                            and unknown["order_status"] == "SUBMITTED"
                            and int(unknown["send_attempts"]) == 1 and self.count_order_posts(cl) == 1,
                            f"state={unknown['state']} venue_order_id={unknown['venue_order_id']} "
                            f"order_status={unknown['order_status']} send_attempts={unknown['send_attempts']} posts={self.count_order_posts(cl)}")
        raw_before = unknown.get("raw_last_response") or {}
        self.report.require(3, "超时 UNKNOWN 在重启前未记录恢复搜索失败（保留 pending 恢复路径）",
                            isinstance(raw_before, dict) and not raw_before.get("unknown_search_attempted"),
                            f"raw={text_body(raw_before, 200)}")
        # 恢复假服务订单并重启引擎（armed）。
        assert hidden is not None
        with self.fake._lock:
            self.fake.orders[str(hidden["ordId"])] = hidden
            self.fake.orders_by_cl[cl] = str(hidden["ordId"])
        self.fake.set_order_behavior("accept")
        self.fake.timeout_hold_sec = 0.4
        self.stack.start_engine("after-timeout", "r20-chain-exec", armed=True)
        recovered = self.wait_order_intent(
            order_pub, "重启后对账绑定 venue_order_id 并恢复 OPEN",
            lambda r: r["state"] == "OPEN" and bool(r["venue_order_id"]),
            timeout=30.0,
        )
        self.report.require(3, "重启恢复：绑定 fake ordId、保持 send_attempts=1、POST 计数仍=1（不重发）",
                            recovered["state"] == "OPEN"
                            and str(recovered["venue_order_id"]) == str(hidden["ordId"])
                            and str(recovered["order_venue_order_id"]) == str(hidden["ordId"])
                            and int(recovered["send_attempts"]) == 1
                            and self.count_order_posts(cl) == 1,
                            f"state={recovered['state']} venue_order_id={recovered['venue_order_id']} "
                            f"send_attempts={recovered['send_attempts']} posts={self.count_order_posts(cl)}")
        # 恢复后正常生命周期：成交 → FILLED，并做独立平仓账务。
        leverage = int(recovered["intent_leverage"])
        ct_val = Decimal(str(recovered["contract_value"]))
        pos_before = self.load_position(task_id)
        model = LedgerModel(cash_before, ct_val, leverage)
        model.pos_qty = Decimal(str(pos_before["quantity"]))
        model.pos_avg = Decimal(str(pos_before["avg_price"]))
        model.pos_margin = Decimal(str(pos_before["margin"]))
        fill_px, fill_fee = Decimal("102500"), Decimal("0.05")
        self.fake.fill_order(cl, Decimal(1), px=fill_px, fee=fill_fee)
        self.sync_fake_position(max(0, self.fake_position_contracts - 1))
        done = self.wait_order_intent(
            order_pub, "恢复后成交进入 FILLED",
            lambda r: r["state"] == "FILLED" and r["order_status"] == "FILLED",
            timeout=25.0,
        )
        exp_close = model.close_fill(Decimal(1), fill_px, fill_fee)
        pos_after = self.load_position(task_id)
        self.report.require(3, "恢复后成交：FILLED、fills 1 行、持仓/现金/已实现盈亏按平仓公式",
                            done["state"] == "FILLED" and done["order_status"] == "FILLED"
                            and dec_eq(done["filled_contracts"], 1)
                            and dec_eq(done["avg_fill_px"], fill_px) and dec_eq(done["fee_total"], fill_fee)
                            and dec_eq(done["realized_pnl"], exp_close["pnl"])
                            and len(self.load_fills_for_order(int(done["order_id"]))) == 1
                            and pos_after is not None and dec_eq(pos_after["quantity"], exp_close["pos_qty"])
                            and dec_eq(pos_after["margin"], exp_close["pos_margin"])
                            and dec_eq(self.cash_of("A1"), exp_close["cash"]),
                            f"state={done['state']} realized_pnl={dec_str(done['realized_pnl'])} pos_qty={dec_str(pos_after['quantity']) if pos_after else None} "
                            f"pos_margin={dec_str(pos_after['margin']) if pos_after else None} cash={dec_str(self.cash_of('A1'))}")
        self.accounting_add("S3-close", "position_qty", "old_qty-0.001", exp_close["pos_qty"], pos_after["quantity"] if pos_after else None)
        self.accounting_add("S3-close", "margin_release", "pos_margin×0.001/old_qty", exp_close["margin_release"], Decimal(str(pos_before["margin"])) - Decimal(str(pos_after["margin"])) if pos_after else None)
        self.accounting_add("S3-close", "realized_pnl", "(102500-avg)×0.001", exp_close["pnl"], done["realized_pnl"])
        self.accounting_add("S3-close", "cash", "old_cash+release+pnl-fee", exp_close["cash"], self.cash_of("A1"))

        # —— 断连变体：无订单创建，保持 UNKNOWN，零重发 ——
        writes_before = self.fake_write_counts()
        reads_before = self.count_requests("GET", "/deepcoin/trade/v2/orders-pending") \
            + self.count_requests("GET", "/deepcoin/trade/fills") \
            + self.count_requests("GET", "/deepcoin/trade/orders-history")
        self.fake.set_order_behavior("disconnect")
        order2 = self.create_close_order("T1", "0.001")
        order2_pub = str(order2["publicId"])
        row2 = self.load_order_intent(order2_pub)
        cl2 = str(row2["client_order_id"])
        self.record_expected_send(cl2, 3, "disconnect close")
        unk2 = wait_for(
            "断连变体意图进入 UNKNOWN",
            lambda: (lambda r: r if r["state"] == "UNKNOWN"
                     and isinstance(r.get("raw_last_response"), dict)
                     and bool(r["raw_last_response"].get("unknown_reason"))
                     and self.count_order_posts(cl2) == 1 else None)(self.load_order_intent(order2_pub)),
            timeout=20.0, interval=0.05,
        )
        self.fake.set_order_behavior("accept")
        # 等待 3 个恢复搜索阶段都尝试过并保持 UNKNOWN；再等若干对账周期确认不重发。
        try:
            wait_for(
                "断连 UNKNOWN 完成 pending/fills/history 搜索尝试",
                lambda: set((self.load_order_intent(order2_pub).get("raw_last_response") or {}).get("unknown_search_attempted") or [])
                >= {"list_pending", "list_fills", "list_history"},
                timeout=15.0, interval=0.3,
            )
        except RunFailure:
            pass
        time.sleep(2.2)
        still = self.load_order_intent(order2_pub)
        attempts = (still.get("raw_last_response") or {}).get("unknown_search_attempted") or []
        reads_after = self.count_requests("GET", "/deepcoin/trade/v2/orders-pending") \
            + self.count_requests("GET", "/deepcoin/trade/fills") \
            + self.count_requests("GET", "/deepcoin/trade/orders-history")
        writes_after = self.fake_write_counts()
        self.report.require(3, "断连变体保持 UNKNOWN、未绑定 ordId、零重发（POST=1、send_attempts=1）",
                            still["state"] == "UNKNOWN" and not still["venue_order_id"]
                            and int(still["send_attempts"]) == 1
                            and self.count_order_posts(cl2) == 1
                            and self.fake_order(cl2) is None,
                            f"state={still['state']} venue_order_id={still['venue_order_id']} send_attempts={still['send_attempts']} "
                            f"posts={self.count_order_posts(cl2)} raw={text_body(still.get('raw_last_response'), 250)}")
        self.report.require(3, "断连 UNKNOWN 已尝试 pending/fills/history 只读查询且仍保持 UNKNOWN",
                            set(attempts) >= {"list_pending", "list_fills", "list_history"}
                            and unk2["state"] == "UNKNOWN" and reads_after > reads_before,
                            f"attempted={attempts} reads {reads_before}->{reads_after}")
        self.report.require(3, "断连变体未产生额外写请求",
                            writes_after["order_posts"] == writes_before["order_posts"] + 1
                            and writes_after["cancel_posts"] == writes_before["cancel_posts"],
                            f"order_posts {writes_before['order_posts']}->{writes_after['order_posts']} "
                            f"cancel_posts {writes_before['cancel_posts']}->{writes_after['cancel_posts']}")
        self.t1_timeout_order = done
        self.t1_disconnect_order = still

    def scenario_5(self) -> None:
        task = self.tasks["T5"]
        task_id = int(task["id"])
        # 0) T5 计划开仓单在边界 1 由执行引擎受理为 OPEN；假服务全成以建立本交易既有 REAL 持仓。
        #    T5 使用独立账户 A5 + ETH 永续，与 T1/BTC 的持仓/挂单/UNKNOWN 状态互不污染。
        open_row = self.wait_t5_plan_open()
        cl_open = str(open_row["client_order_id"])
        open_pub = str(open_row["order_public_id"])
        self.record_expected_send(cl_open, 5, "T5 plan open")
        contracts = Decimal(str(open_row["contracts"]))
        contracts_int = int(contracts)
        ct_val = Decimal(str(open_row["contract_value"]))
        leverage = int(open_row["intent_leverage"])
        self.report.require(
            5, "T5 计划开仓单：LIVE/DEEPCOIN/A5 连接/ETH 映射/contracts>=3、意图 OPEN、恰好 1 次下单 POST",
            open_row["state"] == "OPEN" and open_row["order_status"] == "SUBMITTED"
            and open_row["order_mode"] == "LIVE" and open_row["order_venue"] == "DEEPCOIN"
            and int(open_row["order_connection_id"] or 0) == self.connections["A5"]["dbId"]
            and int(open_row["order_trade_task_id"] or 0) == task_id
            and open_row["order_source"] == "PLAN" and open_row["order_type"] == "MARKET"
            and open_row["order_direction"] == "LONG" and open_row["order_position_effect"] == "OPEN"
            and open_row["intent_venue"] == "DEEPCOIN"
            and int(open_row["intent_connection_id"] or 0) == self.connections["A5"]["dbId"]
            and open_row["inst_id"] == ETH_INST_ID and open_row["market_instrument_id"] == ETH_INSTRUMENT
            and contracts == contracts.to_integral_value() and contracts_int >= 3
            and ct_val == Decimal("0.1") and leverage == 2
            and re.fullmatch(r"TP[A-Z0-9]{18}", cl_open) is not None
            and int(open_row["send_attempts"]) == 1
            and self.count_order_posts(cl_open) == 1,
            f"order={open_pub} clOrdId={cl_open} contracts={dec_str(contracts)} ctVal={dec_str(ct_val)} "
            f"leverage={leverage} instId={open_row['inst_id']} market={open_row['market_instrument_id']} "
            f"conn={open_row['order_connection_id']} posts={self.count_order_posts(cl_open)}",
        )
        fake_open = self.fake_order(cl_open)
        self.report.require(
            5, "T5 计划开仓单 fake 状态 live、ordId 绑定一致、market/cross/merge/buy/long/ETH sz=contracts",
            fake_open is not None and fake_open.get("state") == "live"
            and str(fake_open.get("ordId")) == str(open_row["venue_order_id"])
            and fake_open.get("instId") == ETH_INST_ID and fake_open.get("ordType") == "market"
            and fake_open.get("side") == "buy" and fake_open.get("posSide") == "long"
            and fake_open.get("tdMode") == "cross" and fake_open.get("mrgPosition") == "merge"
            and int(Decimal(str(fake_open.get("sz")))) == contracts_int
            and str(fake_open.get("accFillSz")) in ("0", "0.0"),
            f"fake={text_body({k: fake_open.get(k) for k in ('ordId','clOrdId','instId','ordType','side','posSide','sz','state','accFillSz')} if fake_open else None, 300)}",
        )
        req_open = self.wait_fake_post_order(cl_open, timeout=5.0)
        req_body = req_open.get("body") if isinstance(req_open.get("body"), dict) else {}
        expected_open_body = {
            "instId": ETH_INST_ID, "tdMode": "cross", "side": "buy", "posSide": "long",
            "mrgPosition": "merge", "ordType": "market", "sz": str(contracts_int), "clOrdId": cl_open,
        }
        self.report.require(
            5, "T5 开仓请求体符合固定映射（market/cross/merge/buy/long/sz=contracts/clOrdId，无 px/reduceOnly）",
            all(str(req_body.get(k)) == v for k, v in expected_open_body.items())
            and req_body.get("px") in (None, "") and "reduceOnly" not in req_body,
            f"body={text_body(req_body, 300)}",
        )

        # 假服务全成 → 建立本交易 T5 的既有 REAL 持仓；独立账务从 A5 初始现金 + T5 开仓成交开始。
        cash_start = self.cash_of("A5")
        model = LedgerModel(cash_start, ct_val, leverage)
        open_px, open_fee = Decimal("3000"), Decimal("0.10")
        self.fake.set_order_behavior("accept")
        self.fake.fill_order(cl_open, contracts, px=open_px, fee=open_fee)
        self.set_fake_instrument_position(ETH_INST_ID, contracts_int)
        open_done = self.wait_order_intent(
            open_pub, "T5 计划开仓单全成 FILLED",
            lambda r: r["state"] == "FILLED" and r["order_status"] == "FILLED"
            and dec_eq(r["filled_contracts"], contracts),
            timeout=25.0,
        )
        exp_open = model.open_fill(contracts, open_px, open_fee)
        pos_open = self.load_position(task_id)
        open_fills = self.load_fills_for_order(int(open_done["order_id"]))
        self.report.require(
            5, "T5 开仓全成：FILLED、1 笔 fill、持仓/现金/order.margin 符合开仓账务公式",
            dec_eq(open_done["avg_fill_px"], open_px) and dec_eq(open_done["fee_total"], open_fee)
            and dec_eq(open_done["realized_pnl"], 0) and dec_eq(open_done["order_margin"], exp_open["order_margin"])
            and len(open_fills) == 1 and dec_eq(open_fills[0]["contracts"], contracts)
            and dec_eq(open_fills[0]["price"], open_px) and dec_eq(open_fills[0]["fee"], open_fee)
            and open_fills[0]["venue"] == "DEEPCOIN" and open_fills[0]["fee_ccy"] == "USDT"
            and pos_open is not None and dec_eq(pos_open["quantity"], exp_open["pos_qty"])
            and dec_eq(pos_open["avg_price"], open_px) and dec_eq(pos_open["margin"], exp_open["pos_margin"])
            and int(pos_open["trade_task_id"]) == task_id and int(pos_open["leverage"]) == leverage
            and pos_open["direction"] == "LONG" and dec_eq(self.cash_of("A5"), exp_open["cash"]),
            f"state={open_done['state']} fills={len(open_fills)} pos_qty={dec_str(pos_open['quantity']) if pos_open else None} "
            f"pos_margin={dec_str(pos_open['margin']) if pos_open else None} cash={dec_str(self.cash_of('A5'))} "
            f"order_margin={dec_str(open_done['order_margin'])}",
        )
        self.accounting_add("S5-open", "base_qty", "contracts×ctVal", exp_open["base"], pos_open["quantity"] if pos_open else None)
        self.accounting_add("S5-open", "margin_add", "base×3000/L", exp_open["margin_add"], pos_open["margin"] if pos_open else None)
        self.accounting_add("S5-open", "cash", "old_cash-(margin_add+fee)", exp_open["cash"], self.cash_of("A5"))
        self.accounting_add("S5-open", "intent_avg_px", "fill avg=3000", open_px, open_done["avg_fill_px"])
        self.accounting_add("S5-open", "intent_fee", "fee_total=0.10", open_fee, open_done["fee_total"])
        self.accounting_add("S5-open", "order_margin", "sum marginAdd", exp_open["order_margin"], open_done["order_margin"])

        # 1) 前置：已有本交易 REAL 持仓；经正式手工平仓份额行接口创建部分数量 MARKET 平仓单。
        pos_before = self.load_position(task_id)
        self.report.require(
            5, "S5 前置：T5 已有本交易 REAL 持仓（quantity/margin 与开仓账务一致），可走正式平仓份额行入口",
            pos_before is not None and dec_eq(pos_before["quantity"], exp_open["pos_qty"])
            and dec_eq(pos_before["margin"], exp_open["pos_margin"])
            and int(pos_before["trade_task_id"]) == task_id and pos_before["instrument_id"] == ETH_INSTRUMENT,
            f"pos={text_body({k: pos_before.get(k) for k in ('id','instrument_id','quantity','margin','trade_task_id')} if pos_before else None, 250)}",
        )
        close_contracts = max(2, contracts_int // 2)
        if close_contracts > contracts_int - 1:
            raise RunFailure(f"[S5] T5 开仓 contracts={contracts_int} 不足以同时构造部分平仓单与剩余持仓")
        close_qty_base = format((Decimal(close_contracts) * ct_val).normalize(), "f")
        partial_order = self.create_close_order("T5", close_qty_base)
        partial_pub = str(partial_order["publicId"])
        partial_initial = self.load_order_intent(partial_pub)
        cl_partial = str(partial_initial["client_order_id"])
        self.record_expected_send(cl_partial, 5, "T5 partial market close")
        self.wait_fake_post_order(cl_partial, timeout=20.0)
        partial_open = self.wait_order_intent(
            partial_pub, "T5 部分平仓市价单 OPEN（假服务受理未成交）",
            lambda r: r["state"] == "OPEN" and bool(r["venue_order_id"]),
            timeout=25.0,
        )
        self.report.require(
            5, "正式平仓入口市价单：order_type=MARKET/CLOSE/SELL、trade_task_id=T5、contracts=部分数量、意图 OPEN、POST=1",
            partial_open["order_mode"] == "LIVE" and partial_open["order_venue"] == "DEEPCOIN"
            and int(partial_open["order_connection_id"] or 0) == self.connections["A5"]["dbId"]
            and partial_open["order_type"] == "MARKET" and partial_open["order_position_effect"] == "CLOSE"
            and partial_open["side"] == "SELL" and partial_open["order_direction"] == "LONG"
            and int(partial_open["order_trade_task_id"] or 0) == task_id
            and partial_open["intent_venue"] == "DEEPCOIN"
            and int(partial_open["intent_connection_id"] or 0) == self.connections["A5"]["dbId"]
            and partial_open["inst_id"] == ETH_INST_ID and partial_open["market_instrument_id"] == ETH_INSTRUMENT
            and partial_open["intent_order_type"] == "MARKET"
            and dec_eq(partial_open["contracts"], close_contracts)
            and dec_eq(partial_open["order_quantity"], Decimal(close_contracts) * ct_val)
            and dec_eq(partial_open["planned_base_qty"], Decimal(close_contracts) * ct_val)
            and re.fullmatch(r"TP[A-Z0-9]{18}", cl_partial) is not None
            and int(partial_open["send_attempts"]) == 1
            and self.count_order_posts(cl_partial) == 1,
            f"order={partial_pub} clOrdId={cl_partial} status={partial_open['order_status']} state={partial_open['state']} "
            f"contracts={dec_str(partial_open['contracts'])} qty={dec_str(partial_open['order_quantity'])} "
            f"posts={self.count_order_posts(cl_partial)}",
        )
        fake_partial_open = self.fake_order(cl_partial)
        self.report.require(
            5, "部分平仓单在假服务保持 live（accFillSz=0）→ 意图 OPEN，符合挂单态模拟",
            fake_partial_open is not None and fake_partial_open.get("state") == "live"
            and str(fake_partial_open.get("ordId")) == str(partial_open["venue_order_id"])
            and str(fake_partial_open.get("accFillSz")) in ("0", "0.0")
            and fake_partial_open.get("instId") == ETH_INST_ID
            and fake_partial_open.get("ordType") == "market"
            and fake_partial_open.get("side") == "sell" and fake_partial_open.get("posSide") == "long"
            and int(Decimal(str(fake_partial_open.get("sz")))) == close_contracts
            and partial_open["order_status"] == "SUBMITTED",
            f"state={partial_open['state']} order_status={partial_open['order_status']} "
            f"fake={text_body({k: fake_partial_open.get(k) for k in ('ordId','state','accFillSz','sz','side','posSide','instId')} if fake_partial_open else None, 250)}",
        )

        # 2) 假服务部分成交 1 张 → PARTIAL，已成交部分保留在持仓与 fills。
        partial_fill_contracts = Decimal("1")
        partial_px, partial_fee = Decimal("3030"), Decimal("0.05")
        self.fake.fill_order(cl_partial, partial_fill_contracts, px=partial_px, fee=partial_fee)
        remaining_contracts = contracts_int - 1
        self.set_fake_instrument_position(ETH_INST_ID, remaining_contracts)
        partial_row = self.wait_order_intent(
            partial_pub, "T5 部分平仓市价单 PARTIAL",
            lambda r: r["state"] == "PARTIAL" and dec_eq(r["filled_contracts"], partial_fill_contracts),
            timeout=25.0,
        )
        exp_partial = model.close_fill(partial_fill_contracts, partial_px, partial_fee)
        pos_mid = self.load_position(task_id)
        partial_fills = self.load_fills_for_order(int(partial_row["order_id"]))
        self.report.require(
            5, "部分成交 1 张：PARTIAL、订单仍 SUBMITTED、fills 1 行、持仓/现金按平仓公式更新",
            partial_row["state"] == "PARTIAL" and partial_row["order_status"] == "SUBMITTED"
            and dec_eq(partial_row["filled_contracts"], partial_fill_contracts)
            and dec_eq(partial_row["avg_fill_px"], partial_px) and dec_eq(partial_row["fee_total"], partial_fee)
            and dec_eq(partial_row["realized_pnl"], exp_partial["pnl"])
            and len(partial_fills) == 1 and dec_eq(partial_fills[0]["contracts"], partial_fill_contracts)
            and dec_eq(partial_fills[0]["price"], partial_px) and dec_eq(partial_fills[0]["fee"], partial_fee)
            and dec_eq(partial_fills[0]["realized_pnl"], exp_partial["pnl"])
            and partial_fills[0]["venue"] == "DEEPCOIN" and partial_fills[0]["fee_ccy"] == "USDT"
            and pos_mid is not None and dec_eq(pos_mid["quantity"], exp_partial["pos_qty"])
            and dec_eq(pos_mid["avg_price"], exp_open["pos_avg"])
            and dec_eq(pos_mid["margin"], exp_partial["pos_margin"])
            and dec_eq(self.cash_of("A5"), exp_partial["cash"]),
            f"state={partial_row['state']} filled={dec_str(partial_row['filled_contracts'])} "
            f"pos_qty={dec_str(pos_mid['quantity']) if pos_mid else None} margin={dec_str(pos_mid['margin']) if pos_mid else None} "
            f"cash={dec_str(self.cash_of('A5'))} fills={len(partial_fills)}",
        )
        self.accounting_add("S5-partial", "position_qty", "old_qty-0.1", exp_partial["pos_qty"], pos_mid["quantity"] if pos_mid else None)
        self.accounting_add(
            "S5-partial", "margin_release", "pos_margin×0.1/old_qty",
            exp_partial["margin_release"],
            Decimal(str(pos_before["margin"])) - Decimal(str(pos_mid["margin"])) if pos_mid else None,
        )
        self.accounting_add("S5-partial", "realized_pnl", "(3030-3000)×0.1", exp_partial["pnl"], partial_row["realized_pnl"])
        self.accounting_add("S5-partial", "cash", "old_cash+release+pnl-fee", exp_partial["cash"], self.cash_of("A5"))
        self.accounting_add("S5-partial", "intent_avg_px", "fill avg=3030", partial_px, partial_row["avg_fill_px"])
        self.accounting_add("S5-partial", "intent_fee", "fee_total=0.05", partial_fee, partial_row["fee_total"])

        # 2.5) 挂单未终态（PARTIAL）时走停用并平仓入口：必须 409 RESTING_ORDER_PENDING，任务仍开启。
        writes_before_resting = self.fake_write_counts()
        rest_status, rest_body = self.api_call(
            "POST", f"/api/v1/trade-tasks/{task['publicId']}/disable", {"closePositions": True}
        )
        task_after_rest = self.get_task_row("T5")
        view_after_rest = self.get_task_view("T5")
        partial_after_rest = self.load_order_intent(partial_pub)
        self.report.require(
            5, "挂单未终态时 disable(closePositions=true) 返回 409 RESTING_ORDER_PENDING；任务仍开启、意图保持 PARTIAL",
            rest_status == 409 and isinstance(rest_body, dict)
            and rest_body.get("code") == "CONFLICT"
            and rest_body.get("message") == "RESTING_ORDER_PENDING"
            and "RESTING_ORDER_PENDING" in str(rest_body.get("messageZh") or "")
            and bool(task_after_rest["enabled"]) and view_after_rest.get("enabled") is True
            and view_after_rest.get("status") == "RUNNING"
            and partial_after_rest["state"] == "PARTIAL"
            and partial_after_rest["order_status"] == "SUBMITTED",
            f"status={rest_status} body={text_body(rest_body, 400)} task_enabled={task_after_rest['enabled']} "
            f"view_status={view_after_rest.get('status')} intent_state={partial_after_rest['state']}",
        )
        self.assert_no_new_writes(5, writes_before_resting, "挂单未终态时 disable(closePositions=true) 被 409 拒绝")

        # 3) 停引擎 → 停用 T5（不勾平仓）→ CANCEL_PENDING → 启动引擎 → 唯一撤单 → CANCELED。
        self.stack.stop_all_engines(kill=False)
        writes_before_disable = self.fake_write_counts()
        self.disable_task("T5", close_positions=False)
        self.assert_no_new_writes(5, writes_before_disable, "停用 T5（closePositions=false）")
        cancel_pending = self.load_order_intent(partial_pub)
        self.report.require(
            5, "停用 T5（不勾平仓）后部分成交平仓单意图 CANCEL_PENDING、订单仍 SUBMITTED、cancel_requested_at 已记录",
            cancel_pending["state"] == "CANCEL_PENDING" and cancel_pending["order_status"] == "SUBMITTED"
            and cancel_pending["cancel_requested_at"] is not None and not cancel_pending["cancel_sent_at"],
            f"state={cancel_pending['state']} order_status={cancel_pending['order_status']} "
            f"cancel_requested_at={cancel_pending['cancel_requested_at']} cancel_sent_at={cancel_pending['cancel_sent_at']}",
        )
        ord_partial = str(partial_open["venue_order_id"])
        self.record_expected_cancel(ord_partial, 5, "T5 partial close cancel")
        self.stack.start_engine("after-cancel", "r20-chain-exec", armed=True)
        canceled = self.wait_order_intent(
            partial_pub, "T5 部分成交平仓单撤单完成 CANCELED",
            lambda r: r["state"] == "CANCELED" and r["order_status"] == "CANCELLED",
            timeout=35.0,
        )
        pos_after_cancel = self.load_position(task_id)
        cancel_fills = self.load_fills_for_order(int(canceled["order_id"]))
        self.report.require(
            5, "撤单完成：意图 CANCELED、orders.status=CANCELLED、fake 仅 1 次 cancel POST、已成交 1 张保留",
            canceled["state"] == "CANCELED" and canceled["order_status"] == "CANCELLED"
            and canceled["cancel_sent_at"] is not None and self.count_cancel_posts(ord_partial) == 1
            and self.count_order_posts(cl_partial) == 1
            and dec_eq(canceled["filled_contracts"], partial_fill_contracts)
            and len(cancel_fills) == 1
            and dec_eq(cancel_fills[0]["contracts"], partial_fill_contracts)
            and pos_after_cancel is not None
            and dec_eq(pos_after_cancel["quantity"], exp_partial["pos_qty"])
            and dec_eq(pos_after_cancel["margin"], exp_partial["pos_margin"])
            and dec_eq(self.cash_of("A5"), exp_partial["cash"]),
            f"state={canceled['state']} order={canceled['order_status']} cancels={self.count_cancel_posts(ord_partial)} "
            f"fills={len(cancel_fills)} pos_qty={dec_str(pos_after_cancel['quantity']) if pos_after_cancel else None} "
            f"cash={dec_str(self.cash_of('A5'))}",
        )
        fake_partial_canceled = self.fake_order(cl_partial)
        self.report.require(
            5, "撤单后假服务订单 canceled 且 accFillSz=1（部分成交保留证据）",
            fake_partial_canceled is not None and fake_partial_canceled.get("state") == "canceled"
            and str(fake_partial_canceled.get("accFillSz")) in ("1", "1.0"),
            f"fake={text_body({k: fake_partial_canceled.get(k) for k in ('ordId','state','accFillSz','avgPx')} if fake_partial_canceled else None, 250)}",
        )
        self.accounting_add("S5-cancel", "position_qty_retained", "after_open-0.1", exp_partial["pos_qty"], pos_after_cancel["quantity"] if pos_after_cancel else None)
        self.accounting_add("S5-cancel", "cash_retained", "old_cash+release+pnl-fee", exp_partial["cash"], self.cash_of("A5"))

        # 4) 剩余持仓走「停用并平仓」入口（disable + closePositions=true）→ 新市价平仓单+意图 → 全成清零。
        intents_before_final = {r["intent_id"] for r in self.load_task_intents(task_id)}
        resting_now = [
            (str(r["client_order_id"]), r["state"]) for r in self.load_task_intents(task_id)
            if r["state"] in ("OPEN", "PARTIAL", "CANCEL_PENDING", "CANCEL_SENDING")
        ]
        self.report.require(
            5, "停用并平仓前 T5 挂单/撤单处理中意图均已终态（无 OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING）",
            not resting_now, f"resting_states={resting_now}",
        )
        self.disable_task("T5", close_positions=True)

        def find_final_intent() -> dict[str, Any] | None:
            rows = [r for r in self.load_task_intents(task_id) if r["intent_id"] not in intents_before_final]
            if len(rows) == 1:
                return rows[0]
            return None

        final_row = wait_for("停用并平仓生成 T5 剩余持仓平仓单+意图", find_final_intent, timeout=15.0, interval=0.1)
        final_pub = str(final_row["order_public_id"])
        cl_final = str(final_row["client_order_id"])
        self.record_expected_send(cl_final, 5, "T5 disable close remaining")
        final_open = self.wait_order_intent(
            final_pub, "T5 停用并平仓市价单 OPEN",
            lambda r: r["state"] == "OPEN" and bool(r["venue_order_id"]),
            timeout=30.0,
        )
        fake_final_open = self.fake_order(cl_final)
        self.report.require(
            5, "停用并平仓生成剩余持仓市价单：order_type=MARKET/CLOSE、contracts=剩余数量、意图 OPEN、fake 受理 live、POST=1",
            final_row["order_mode"] == "LIVE" and final_row["order_venue"] == "DEEPCOIN"
            and int(final_row["order_connection_id"] or 0) == self.connections["A5"]["dbId"]
            and int(final_row["order_trade_task_id"] or 0) == task_id
            and final_row["order_type"] == "MARKET" and final_row["order_position_effect"] == "CLOSE"
            and final_row["side"] == "SELL" and final_row["order_direction"] == "LONG"
            and final_row["intent_venue"] == "DEEPCOIN"
            and int(final_row["intent_connection_id"] or 0) == self.connections["A5"]["dbId"]
            and final_row["inst_id"] == ETH_INST_ID and final_row["market_instrument_id"] == ETH_INSTRUMENT
            and final_row["intent_order_type"] == "MARKET"
            and dec_eq(final_row["contracts"], Decimal(remaining_contracts))
            and dec_eq(final_row["order_quantity"], Decimal(remaining_contracts) * ct_val)
            and dec_eq(final_row["planned_base_qty"], Decimal(remaining_contracts) * ct_val)
            and re.fullmatch(r"TP[A-Z0-9]{18}", cl_final) is not None
            and final_open["state"] == "OPEN" and final_open["order_status"] == "SUBMITTED"
            and int(final_open["send_attempts"]) == 1 and self.count_order_posts(cl_final) == 1
            and fake_final_open is not None and fake_final_open.get("state") == "live"
            and str(fake_final_open.get("ordId")) == str(final_open["venue_order_id"])
            and fake_final_open.get("instId") == ETH_INST_ID and fake_final_open.get("ordType") == "market"
            and fake_final_open.get("side") == "sell" and fake_final_open.get("posSide") == "long"
            and int(Decimal(str(fake_final_open.get("sz")))) == remaining_contracts
            and str(fake_final_open.get("accFillSz")) in ("0", "0.0"),
            f"order={final_pub} clOrdId={cl_final} contracts={dec_str(final_row['contracts'])} "
            f"remaining={remaining_contracts} state={final_open['state']} posts={self.count_order_posts(cl_final)} "
            f"fake={text_body({k: fake_final_open.get(k) for k in ('ordId','state','sz','accFillSz','side','posSide')} if fake_final_open else None, 200)}",
        )
        final_px, final_fee = Decimal("3060"), Decimal("0.20")
        self.fake.fill_order(cl_final, Decimal(remaining_contracts), px=final_px, fee=final_fee)
        self.set_fake_instrument_position(ETH_INST_ID, 0)
        final_done = self.wait_order_intent(
            final_pub, "T5 剩余持仓平仓全成 FILLED",
            lambda r: r["state"] == "FILLED" and r["order_status"] == "FILLED"
            and dec_eq(r["filled_contracts"], Decimal(remaining_contracts)),
            timeout=25.0,
        )
        exp_final = model.close_fill(Decimal(remaining_contracts), final_px, final_fee)
        final_fills = self.load_fills_for_order(int(final_done["order_id"]))
        pos_final = self.load_position(task_id)
        fake_final_done = self.fake_order(cl_final)
        self.report.require(
            5, "剩余持仓全成：FILLED、fills 1 行、持仓清零、现金/已实现盈亏/费用按平仓公式对账",
            dec_eq(final_done["filled_contracts"], Decimal(remaining_contracts))
            and dec_eq(final_done["contracts"], Decimal(remaining_contracts))
            and dec_eq(final_done["avg_fill_px"], final_px) and dec_eq(final_done["fee_total"], final_fee)
            and dec_eq(final_done["realized_pnl"], exp_final["pnl"])
            and len(final_fills) == 1 and dec_eq(final_fills[0]["contracts"], Decimal(remaining_contracts))
            and dec_eq(final_fills[0]["price"], final_px) and dec_eq(final_fills[0]["fee"], final_fee)
            and dec_eq(final_fills[0]["realized_pnl"], exp_final["pnl"])
            and final_fills[0]["venue"] == "DEEPCOIN" and final_fills[0]["fee_ccy"] == "USDT"
            and pos_final is None and exp_final["pos_qty"] == 0 and exp_final["pos_margin"] == 0
            and dec_eq(self.cash_of("A5"), exp_final["cash"])
            and fake_final_done is not None and fake_final_done.get("state") == "filled"
            and str(fake_final_done.get("accFillSz")) in (str(remaining_contracts), f"{remaining_contracts}.0")
            and int(self.db.scalar("SELECT count(*) FROM positions WHERE trade_task_id=%s", (task_id,))) == 0,
            f"state={final_done['state']} fills={len(final_fills)} pos={text_body(pos_final, 120) if pos_final else None} "
            f"cash={dec_str(self.cash_of('A5'))} realized_pnl={dec_str(final_done['realized_pnl'])} "
            f"fake={text_body({k: fake_final_done.get(k) for k in ('state','accFillSz','sz')} if fake_final_done else None, 150)}",
        )
        self.accounting_add("S5-final", "position_qty", "old_qty-remaining=0", exp_final["pos_qty"], Decimal("0"))
        self.accounting_add(
            "S5-final", "margin_release", "pos_margin×remaining/old_qty",
            exp_final["margin_release"],
            Decimal(str(pos_after_cancel["margin"])) if pos_after_cancel else None,
        )
        self.accounting_add("S5-final", "realized_pnl", "(3060-3000)×remaining", exp_final["pnl"], final_done["realized_pnl"])
        self.accounting_add("S5-final", "cash", "old_cash+release+pnl-fee", exp_final["cash"], self.cash_of("A5"))
        self.accounting_add("S5-final", "intent_avg_px", "fill avg=3060", final_px, final_done["avg_fill_px"])
        self.accounting_add("S5-final", "intent_fee", "fee_total=0.20", final_fee, final_done["fee_total"])
        self.t5_market_orders = {"open": open_done, "partial": canceled, "final": final_done}

    def scenario_6(self) -> None:
        self.sync_fake_position(self.fake_position_contracts)
        writes_before = self.fake_write_counts()
        st, body = self.eligibility_account("A1", "A1")
        blocked = body.get("blockedCodes") if isinstance(body, dict) else None
        self.report.require(
            6, "账户级资格检查在 T1 占用时返回 D3_TRADE_OCCUPIED（REAL/armed）",
            st == 200 and isinstance(body, dict) and body.get("executionChannel") == "REAL"
            and body.get("realSubmitArmed") is True and body.get("allowed") is False
            and isinstance(blocked, list) and "D3_TRADE_OCCUPIED" in blocked,
            f"status={st} allowed={body.get('allowed') if isinstance(body, dict) else None} blocked={blocked}",
        )
        en_status, en_body = self.enable_task("T2", expect_ok=False)
        failures = en_body.get("failures") if isinstance(en_body, dict) else None
        codes = [f.get("code") for f in failures if isinstance(f, dict)] if isinstance(failures, list) else []
        self.report.require(
            6, "T2 enable（同账户同合约第二笔 REAL）返回 422 且 failures 含 D3_TRADE_OCCUPIED",
            en_status == 422 and isinstance(en_body, dict) and en_body.get("ok") is False
            and "D3_TRADE_OCCUPIED" in codes,
            f"status={en_status} codes={codes} body={text_body(en_body, 400)}",
        )
        row = self.get_task_row("T2")
        self.report.require(6, "T2 保持未开启且无任何订单/意图", row["enabled"] is False
                            and len(self.load_task_intents(self.task_db_id("T2"))) == 0
                            and self.db.scalar("SELECT count(*) FROM orders WHERE trade_task_id=%s", (self.task_db_id("T2"),)) == 0,
                            f"enabled={row['enabled']} orders={self.db.scalar('SELECT count(*) FROM orders WHERE trade_task_id=%s', (self.task_db_id('T2'),))}")
        self.assert_no_new_writes(6, writes_before, "D3 冲突")

    def scenario_8(self) -> None:
        self.sync_fake_position(self.fake_position_contracts)
        task_id = self.task_db_id("T1")
        pos_before = self.load_position(task_id)
        cash_before = self.cash_of("A1")
        orders_before = int(self.db.scalar("SELECT count(*) FROM orders WHERE account_id=%s", (self.account_db_id("A1"),)))
        intents_before = int(self.db.scalar("SELECT count(*) FROM order_submit_intents WHERE account_id=%s", (self.account_db_id("A1"),)))
        writes_before = self.fake_write_counts()
        # 8a) 杠杆不符：订单杠杆=持仓杠杆(2)，交易所反馈 7
        self.fake.set_leverage("BTC-USDT-SWAP", 7, "cross", "merge")
        acc = self.accounts["A1"]
        st, body = self.api_call(
            "POST",
            f"/api/v1/paper/accounts/{acc['publicId']}/positions/{quote(INSTRUMENT, safe=':')}/close",
            {"quantity": "0.001", "direction": "LONG", "positionId": int(pos_before["id"])},
        )
        self.fake.set_leverage("BTC-USDT-SWAP", 2, "cross", "merge")
        body_text = text_body(body, 400)
        self.report.require(
            8, "交易所杠杆 7 ≠ 订单杠杆 2：建单准入 422 REAL_ADMISSION_FAILED: LEVERAGE_MISMATCH",
            st == 422 and "REAL_ADMISSION_FAILED: LEVERAGE_MISMATCH" in body_text,
            f"status={st} body={body_text}",
        )
        self.report.require(
            8, "杠杆不符零写请求、无新订单/意图、持仓与现金不变",
            self.fake_write_counts()["writes"] == writes_before["writes"]
            and int(self.db.scalar("SELECT count(*) FROM orders WHERE account_id=%s", (self.account_db_id("A1"),))) == orders_before
            and int(self.db.scalar("SELECT count(*) FROM order_submit_intents WHERE account_id=%s", (self.account_db_id("A1"),))) == intents_before
            and self.load_position(task_id) == pos_before and dec_eq(self.cash_of("A1"), cash_before),
            f"writes={self.fake_write_counts()['writes']} orders={self.db.scalar('SELECT count(*) FROM orders WHERE account_id=%s', (self.account_db_id('A1'),))} "
            f"intents={self.db.scalar('SELECT count(*) FROM order_submit_intents WHERE account_id=%s', (self.account_db_id('A1'),))}",
        )
        # 8b) 余额不足：只降可用余额（equity 保持 100000），enable T2 应被保证金检查拒绝。
        with self.fake._lock:
            self.fake.balances = [{
                "ccy": "USDT", "bal": "100000", "frozenBal": "0",
                "availBal": "1", "unrealizedProfit": "0", "equity": "100000",
            }]
        writes_before_bal = self.fake_write_counts()
        en_status, en_body = self.enable_task("T2", expect_ok=False)
        with self.fake._lock:
            self.fake.balances = [{
                "ccy": "USDT", "bal": "100000", "frozenBal": "0",
                "availBal": "100000", "unrealizedProfit": "0", "equity": "100000",
            }]
        failures = en_body.get("failures") if isinstance(en_body, dict) else None
        codes = [f.get("code") for f in failures if isinstance(f, dict)] if isinstance(failures, list) else []
        self.report.require(
            8, "交易所可用余额 1 USDT：enable 返回 422 且 failures 含 MARGIN_INSUFFICIENT",
            en_status == 422 and isinstance(en_body, dict) and en_body.get("ok") is False
            and "MARGIN_INSUFFICIENT" in codes,
            f"status={en_status} codes={codes} body={text_body(en_body, 400)}",
        )
        self.report.require(
            8, "余额不足零写请求、T2 仍未开启且无订单/意图",
            self.fake_write_counts()["writes"] == writes_before_bal["writes"]
            and self.get_task_row("T2")["enabled"] is False
            and int(self.db.scalar("SELECT count(*) FROM orders WHERE trade_task_id=%s", (self.task_db_id("T2"),))) == 0
            and len(self.load_task_intents(self.task_db_id("T2"))) == 0,
            f"writes={self.fake_write_counts()['writes']} enabled={self.get_task_row('T2')['enabled']}",
        )
        # 8c) F-23 端口径证据：权益很低（500）但可用余额充足（100000），风控以权益为分母
        # 先触发 RISK_LIMIT_BREACH，而不是 MARGIN_INSUFFICIENT；零写请求后恢复余额。
        with self.fake._lock:
            self.fake.balances = [{
                "ccy": "USDT", "bal": "500", "frozenBal": "0",
                "availBal": "100000", "unrealizedProfit": "0", "equity": "500",
            }]
        writes_before_equity = self.fake_write_counts()
        en_status_eq, en_body_eq = self.enable_task("T2", expect_ok=False)
        with self.fake._lock:
            self.fake.balances = [{
                "ccy": "USDT", "bal": "100000", "frozenBal": "0",
                "availBal": "100000", "unrealizedProfit": "0", "equity": "100000",
            }]
        failures_eq = en_body_eq.get("failures") if isinstance(en_body_eq, dict) else None
        codes_eq = (
            [f.get("code") for f in failures_eq if isinstance(f, dict)]
            if isinstance(failures_eq, list) else []
        )
        self.report.require(
            8,
            "F-23 口径：权益 500 USDT 且可用余额 100000 USDT，enable 返回 422 且 failures 含 "
            "RISK_LIMIT_BREACH、不含 MARGIN_INSUFFICIENT",
            en_status_eq == 422 and isinstance(en_body_eq, dict)
            and en_body_eq.get("ok") is False
            and "RISK_LIMIT_BREACH" in codes_eq
            and "MARGIN_INSUFFICIENT" not in codes_eq,
            f"status={en_status_eq} codes={codes_eq} body={text_body(en_body_eq, 400)}",
        )
        self.report.require(
            8,
            "F-23 口径：权益不足风控拒绝零写请求、T2 仍未开启且无订单/意图",
            self.fake_write_counts()["writes"] == writes_before_equity["writes"]
            and self.get_task_row("T2")["enabled"] is False
            and int(self.db.scalar(
                "SELECT count(*) FROM orders WHERE trade_task_id=%s",
                (self.task_db_id("T2"),),
            )) == 0
            and len(self.load_task_intents(self.task_db_id("T2"))) == 0,
            f"writes={self.fake_write_counts()['writes']} enabled={self.get_task_row('T2')['enabled']}",
        )

    def scenario_7(self) -> None:
        # T3 尚未开启（场景 7 在 S10 之前执行）；fake 状态切成外部持仓/挂单。
        t3_row = self.get_task_row("T3")
        self.report.require(7, "场景 7 开始时 T3 未开启（避免真实持仓干扰）",
                            t3_row["enabled"] is False, f"enabled={t3_row['enabled']}")
        writes_before = self.fake_write_counts()
        with self.fake._lock:
            saved_positions = [dict(p) for p in self.fake.positions]
        saved_contracts = self.fake_position_contracts
        self.sync_fake_position(9)
        en_status, en_body = self.enable_task("T3", expect_ok=False)
        failures = en_body.get("failures") if isinstance(en_body, dict) else None
        codes = [f.get("code") for f in failures if isinstance(f, dict)] if isinstance(failures, list) else []
        self.report.require(
            7, "交易所存在来源不明 LONG 持仓 9 张：enable T3 返回 422 VENUE_POSITION_UNATTRIBUTED",
            en_status == 422 and "VENUE_POSITION_UNATTRIBUTED" in codes,
            f"status={en_status} codes={codes} body={text_body(en_body, 400)}",
        )
        self.assert_no_new_writes(7, writes_before, "外部持仓拒绝")
        # 清持仓，注入外部挂单（直接使用假服务控制面构造 live 限价单，不经过 HTTP，不记录请求）。
        self.fake.set_positions([])
        foreign_cl = "FOREIGNORD0000000001"
        assert len(foreign_cl) == 20
        with self.fake._lock:
            result = self.fake._handle_place({
                "instId": "BTC-USDT-SWAP", "clOrdId": foreign_cl, "side": "buy",
                "posSide": "long", "ordType": "limit", "tdMode": "cross",
                "mrgPosition": "merge", "sz": "1", "px": "90000",
            })
            foreign_ord = self.fake.orders_by_cl.get(foreign_cl)
        self.report.require(7, "假服务已注入外部 live 挂单（未记录为业务写请求）",
                            foreign_ord is not None and self.fake_write_counts()["writes"] == writes_before["writes"],
                            f"foreign_cl={foreign_cl} ord={foreign_ord} writes={self.fake_write_counts()['writes']}")
        en_status2, en_body2 = self.enable_task("T3", expect_ok=False)
        failures2 = en_body2.get("failures") if isinstance(en_body2, dict) else None
        codes2 = [f.get("code") for f in failures2 if isinstance(f, dict)] if isinstance(failures2, list) else []
        self.report.require(
            7, "交易所存在来源不明挂单：enable T3 返回 422 VENUE_ORDER_UNATTRIBUTED",
            en_status2 == 422 and "VENUE_ORDER_UNATTRIBUTED" in codes2,
            f"status={en_status2} codes={codes2} body={text_body(en_body2, 400)}",
        )
        self.assert_no_new_writes(7, writes_before, "外部挂单拒绝")
        with self.fake._lock:
            if foreign_ord is not None:
                self.fake.orders.pop(str(foreign_ord), None)
            self.fake.orders_by_cl.pop(foreign_cl, None)
        self.fake.set_positions([])
        self.fake_position_contracts = 0
        # 清理后恢复启用。
        self.enable_task("T3")
        row = self.get_task_row("T3")
        self.report.require(
            7, "清理外部持仓/挂单后 enable T3 成功且零写请求",
            row["enabled"] is True and row["execution_channel"] == "REAL"
            and int(row["execution_connection_id"] or 0) == self.connections["A2"]["dbId"]
            and self.fake_write_counts()["writes"] == writes_before["writes"],
            f"enabled={row['enabled']} channel={row['execution_channel']} connection={row['execution_connection_id']} writes={self.fake_write_counts()['writes']}",
        )
        # 恢复场景 7 之前的交易所持仓（A1/T1 的本交易持仓），供后续平仓/平仓单场景使用。
        with self.fake._lock:
            self.fake.positions = saved_positions
        self.fake_position_contracts = saved_contracts

    def scenario_9(self) -> None:
        task_id = self.task_db_id("T1")
        self.sync_fake_position(self.fake_position_contracts)
        # 9.1 已有订单供关闭开关期间继续只读对账：先创建一笔 MARKET 平仓单并等其 OPEN。
        order_a = self.create_close_order("T1", "0.001")
        row_a = self.load_order_intent(str(order_a["publicId"]))
        cl_a = str(row_a["client_order_id"])
        self.record_expected_send(cl_a, 9, "disarm baseline OPEN order")
        opened_a = self.wait_order_intent(
            str(order_a["publicId"]), "9.1 基准平仓单 OPEN（已受理未成交）",
            lambda r: r["state"] == "OPEN" and bool(r["venue_order_id"]), timeout=25.0,
        )
        self.report.require(9, "9.1 基准 OPEN 意图建立且 fake 下单一次",
                            opened_a["state"] == "OPEN" and self.count_order_posts(cl_a) == 1,
                            f"order={opened_a['order_public_id']} clOrdId={cl_a} venue={opened_a['venue_order_id']} posts={self.count_order_posts(cl_a)}")
        # 9.2 停引擎，创建一笔 PENDING 意图（Java 仍 armed；不发送）。
        self.stack.stop_all_engines(kill=True)
        order_b = self.create_close_order("T1", "0.001")
        row_b = self.load_order_intent(str(order_b["publicId"]))
        cl_b = str(row_b["client_order_id"])
        self.report.require(9, "9.2 引擎停止期间创建 PENDING 意图（NEW/PENDING）",
                            row_b["order_status"] == "NEW" and row_b["state"] == "PENDING"
                            and re.fullmatch(r"TP[A-Z0-9]{18}", cl_b) is not None,
                            f"order={row_b['order_public_id']} clOrdId={cl_b} state={row_b['state']} status={row_b['order_status']}")
        self.record_expected_zero(cl_b, 9, "disarmed pending intent")
        # 9.3 重启 Java + engine（不带 TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED）
        self.stack.restart_java(armed=False)
        st, body = self.eligibility_task("T1")
        blocked = body.get("blockedCodes") if isinstance(body, dict) else None
        self.report.require(
            9, "9.3 关闭武装后 eligibility 返回 realSubmitArmed=false、blockedCodes 含 REAL_SUBMIT_DISARMED",
            st == 200 and isinstance(body, dict) and body.get("executionChannel") == "REAL"
            and body.get("realSubmitArmed") is False and body.get("allowed") is False
            and isinstance(blocked, list) and "REAL_SUBMIT_DISARMED" in blocked,
            f"status={st} armed={body.get('realSubmitArmed') if isinstance(body, dict) else None} blocked={blocked}",
        )
        reads_before = self.fake_write_counts()["reads"]
        writes_before = self.fake_write_counts()
        self.stack.start_engine("disarmed", "r20-chain-exec", armed=False)
        rejected_b = self.wait_order_intent(
            str(order_b["publicId"]), "9.4 关闭武装：引擎本地拒绝 PENDING 意图（REJECTED）",
            lambda r: r["state"] == "REJECTED" and r["order_status"] == "REJECTED", timeout=40.0,
        )
        self.report.require(
            9, "9.4 未发意图本地 REJECTED：reason 含 disarm/REAL_SUBMIT_DISARMED、send_attempts=0、零下单 POST",
            rejected_b["state"] == "REJECTED" and rejected_b["order_status"] == "REJECTED"
            and "DISARM" in str(rejected_b["last_reason"] or "").upper()
            and "REAL_SUBMIT_DISARMED" in str(rejected_b["reject_reason"] or "")
            and int(rejected_b["send_attempts"]) == 0
            and self.count_order_posts(cl_b) == 0
            and len(self.load_fills_for_order(int(rejected_b["order_id"]))) == 0,
            f"state={rejected_b['state']} order_status={rejected_b['order_status']} last_reason={rejected_b['last_reason']} "
            f"reject_reason={rejected_b['reject_reason']} send_attempts={rejected_b['send_attempts']} posts={self.count_order_posts(cl_b)}",
        )
        # 等至少一个对账周期读取基准 OPEN 订单；写计数不变。
        try:
            wait_for("9.4 关闭武装期间既有 OPEN 订单仍被只读对账读取",
                     lambda: self.fake_write_counts()["reads"] > reads_before, timeout=12.0, interval=0.2)
        except RunFailure:
            pass
        writes_after = self.fake_write_counts()
        self.report.require(
            9, "9.4 关闭武装期间：only read 计数增加、写请求计数不变（既有仓位/订单可查不对账丢状态）",
            writes_after["writes"] == writes_before["writes"]
            and writes_after["order_posts"] == writes_before["order_posts"]
            and writes_after["cancel_posts"] == writes_before["cancel_posts"]
            and writes_after["reads"] > reads_before,
            f"reads {reads_before}->{writes_after['reads']} writes {writes_before['writes']}->{writes_after['writes']} "
            f"order_posts {writes_before['order_posts']}->{writes_after['order_posts']}",
        )
        still_a = self.load_order_intent(str(order_a["publicId"]))
        self.report.require(9, "9.4 基准 OPEN 意图保持 OPEN（未被取消/改写）",
                            still_a["state"] == "OPEN" and not still_a["cancel_sent_at"],
                            f"state={still_a['state']} venue_order_id={still_a['venue_order_id']}")
        # 9.5 重新武装 Java+engine；下一笔订单正常发送并被受理。
        self.stack.stop_all_engines(kill=False)
        self.stack.restart_java(armed=True)
        self.stack.start_engine("rearmed", "r20-chain-exec", armed=True)
        order_c = self.create_close_order("T1", "0.001")
        row_c = self.load_order_intent(str(order_c["publicId"]))
        cl_c = str(row_c["client_order_id"])
        self.record_expected_send(cl_c, 9, "re-armed normal order")
        opened_c = self.wait_order_intent(
            str(order_c["publicId"]), "9.5 重新武装后下一笔订单 OPEN（正常发送）",
            lambda r: r["state"] == "OPEN" and bool(r["venue_order_id"]), timeout=30.0,
        )
        self.report.require(
            9, "9.5 重新武装后订单被 fake 受理：OPEN、POST=1、send_attempts=1",
            opened_c["state"] == "OPEN" and opened_c["order_status"] == "SUBMITTED"
            and int(opened_c["send_attempts"]) == 1 and self.count_order_posts(cl_c) == 1
            and self.fake_order(cl_c) is not None,
            f"order={opened_c['order_public_id']} state={opened_c['state']} venue={opened_c['venue_order_id']} "
            f"posts={self.count_order_posts(cl_c)} send_attempts={opened_c['send_attempts']}",
        )

    def scenario_10_disable(self) -> None:
        task_id = self.task_db_id("T3")
        rows = [r for r in self.load_task_intents(task_id) if r["order_source"] == "PLAN"]
        if len(rows) != 1:
            raise RunFailure(f"[S10] T3 应有 1 笔计划订单，实际 {len(rows)}")
        row = rows[0]
        cl = str(row["client_order_id"])
        self.record_expected_zero(cl, 10, "disabled task pending order")
        writes_before = self.fake_write_counts()
        self.disable_task("T3", close_positions=False)
        done = wait_for(
            "停用 T3 后 PENDING 意图本地取消",
            lambda: (lambda r: r if r["order_status"] == "CANCELLED" and r["state"] == "CANCELED" else None)(
                self.load_order_intent(str(row["order_public_id"]))
            ),
            timeout=15.0, interval=0.1,
        )
        self.report.require(
            10, "停用交易阻止新单：order=CANCELLED、intent=CANCELED、last_reason=TASK_DISABLED、send_attempts=0",
            done["order_status"] == "CANCELLED" and done["state"] == "CANCELED"
            and "TASK_DISABLED" in str(done["last_reason"] or "")
            and int(done["send_attempts"]) == 0 and dec_eq(done["filled_contracts"], 0),
            f"order={done['order_public_id']} status={done['order_status']} state={done['state']} "
            f"last_reason={done['last_reason']} send_attempts={done['send_attempts']}",
        )
        self.assert_no_new_writes(10, writes_before, "停用 T3 本地取消")
        self.report.require(
            10, "T3 计划单从未发送到假交易所（POST 计数=0）",
            self.count_order_posts(cl) == 0 and self.fake_order(cl) is None,
            f"clOrdId={cl} posts={self.count_order_posts(cl)}",
        )
        self.t1_scenario10 = {"row": row, "cl": cl, "writes": writes_before}

    def scenario_10_engine_finish(self) -> None:
        info = getattr(self, "t1_scenario10", None)
        if info is None:
            raise RunFailure("[S10] 缺少停用阶段状态")
        row, cl = info["row"], info["cl"]
        writes_before = self.fake_write_counts()
        if not self.stack.active_engines:
            self.stack.start_engine("after-disable", "r20-chain-exec", armed=True)
        time.sleep(2.2)
        still = self.load_order_intent(str(row["order_public_id"]))
        writes_after = self.fake_write_counts()
        self.report.require(
            10, "启动/保持引擎运行后陈旧意图不补发：仍 CANCELED、T3 POST=0、无新增写请求",
            still["state"] == "CANCELED" and self.count_order_posts(cl) == 0
            and writes_after["writes"] == writes_before["writes"],
            f"state={still['state']} posts={self.count_order_posts(cl)} writes {writes_before['writes']}->{writes_after['writes']}",
        )

    def scenario_11(self) -> None:
        task_id = self.task_db_id("T11")
        view = self.get_task_view("T11")
        self.report.require(
            11, "场景 11 影子交易视图 status=SHADOW、enabled=true（LIVE 账户上只有 SHADOW 交易显示 SHADOW）",
            view.get("status") == "SHADOW" and view.get("enabled") is True,
            f"status={view.get('status')} enabled={view.get('enabled')} channel={view.get('executionChannel')}",
        )
        shadow = wait_for(
            "T11 旧影子路径生成 shadow_orders（LIVE_NOT_SUPPORTED）",
            lambda: self.db.one(
                "SELECT id, public_id, trade_task_id, strategy_id, signal_id, reason, status, "
                "instrument_id, side, entry_price, opened_at FROM shadow_orders "
                "WHERE trade_task_id=%s ORDER BY id DESC LIMIT 1", (task_id,)
            ),
            timeout=15.0, interval=0.3,
        )
        self.report.require(
            11, "SHADOW 交易仅写 shadow_orders：reason=LIVE_NOT_SUPPORTED 且绑定 trade_task_id",
            shadow.get("reason") == "LIVE_NOT_SUPPORTED"
            and int(shadow.get("trade_task_id") or 0) == task_id
            and shadow.get("signal_id") is not None and shadow.get("status") == "OPEN",
            f"shadow={text_body(shadow, 300)}",
        )
        orders_count = int(self.db.scalar("SELECT count(*) FROM orders WHERE trade_task_id=%s", (task_id,)))
        intents_count = int(self.db.scalar("SELECT count(*) FROM order_submit_intents WHERE trade_task_id=%s", (task_id,)))
        self.report.require(
            11, "SHADOW 交易不产生 orders / order_submit_intents（零真实单）",
            orders_count == 0 and intents_count == 0,
            f"orders={orders_count} intents={intents_count}",
        )
        st, body = self.eligibility_task("T11")
        self.report.require(
            11, "SHADOW 交易资格返回 executionChannel=SHADOW、allowed=false（即使部署开关 armed）",
            st == 200 and isinstance(body, dict) and body.get("executionChannel") == "SHADOW"
            and body.get("allowed") is False and body.get("realSubmitArmed") is True,
            f"status={st} body={text_body({k: body.get(k) for k in ('executionChannel','realSubmitArmed','allowed')} if isinstance(body, dict) else body, 200)}",
        )

    def scenario_12(self) -> None:
        reqs = self.fake_requests()
        order_posts = [r for r in reqs if r["method"] == "POST" and r["path"] == "/deepcoin/trade/order"]
        cancel_posts = [r for r in reqs if r["method"] == "POST" and r["path"] == "/deepcoin/trade/cancel-order"]
        other_writes = [r for r in reqs if r["method"] != "GET"
                        and not (r["method"] == "POST" and r["path"] in (
                            "/deepcoin/trade/order", "/deepcoin/trade/cancel-order"))]

        # 1) 下单 POST 逐 clOrdId 与预期映射一致，且同一 clOrdId 仅出现一次。
        actual_order_counts: dict[str, int] = {}
        for req in order_posts:
            body = req.get("body") if isinstance(req.get("body"), dict) else {}
            cl = str(body.get("clOrdId") or "")
            actual_order_counts[cl] = actual_order_counts.get(cl, 0) + 1
        expected_posts = {cl: info for cl, info in self.expected_order_sends.items()}
        zero_posts = set(self.expected_zero_sends.keys())
        unexpected = sorted(set(actual_order_counts) - set(expected_posts))
        missing = sorted(set(expected_posts) - set(actual_order_counts))
        duplicates = sorted(cl for cl, count in actual_order_counts.items() if count != 1)
        self.report.require(
            12, "假服务全部 POST /deepcoin/trade/order 对应预期订单，每个 clOrdId 恰好 1 次（无泄漏/重发/重复驱动下单）",
            not unexpected and not missing and not duplicates,
            f"expected={len(expected_posts)} actual_clords={len(actual_order_counts)} unexpected={unexpected} missing={missing} duplicates={duplicates}",
        )
        zero_sent = sorted(cl for cl in zero_posts if actual_order_counts.get(cl))
        self.report.require(
            12, "零外部写场景的 clOrdId 从未出现在下单 POST（D3/来源不明/杠杆/余额/撤武装/停用）",
            not zero_sent, f"zero_expected={sorted(zero_posts)} unexpectedly_sent={zero_sent}",
        )
        # 2) 撤单 POST 与预期一致，每个 ordId 恰好一次。
        actual_cancel_counts: dict[str, int] = {}
        for req in cancel_posts:
            body = req.get("body") if isinstance(req.get("body"), dict) else {}
            ord_id = str(body.get("ordId") or body.get("clOrdId") or "")
            actual_cancel_counts[ord_id] = actual_cancel_counts.get(ord_id, 0) + 1
        expected_cancels = set(self.expected_cancels.keys())
        bad_cancels = {k: v for k, v in actual_cancel_counts.items() if k not in expected_cancels or v != 1}
        missing_cancels = sorted(expected_cancels - set(actual_cancel_counts))
        self.report.require(
            12, "假服务全部 cancel-order POST 只作用于场景 5 的挂单，且每笔仅 1 次",
            not bad_cancels and not missing_cancels,
            f"expected={sorted(expected_cancels)} actual={actual_cancel_counts} missing={missing_cancels}",
        )
        self.report.require(
            12, "假服务无预期外的非 GET 写请求（无改杠杆/保证金/划转/条件单等）",
            not other_writes,
            f"other_writes={text_body(other_writes[:5], 300)}",
        )
        # 3) 意图 send_attempts 与预期一致，永不超过 1。
        intents = self.db.query(
            "SELECT i.id, i.client_order_id, i.state, i.send_attempts, o.status AS order_status, "
            "o.mode, o.venue, o.connection_id FROM order_submit_intents i JOIN orders o ON o.id=i.order_id ORDER BY i.id"
        )
        bad_attempts = []
        for row in intents:
            cl = str(row["client_order_id"])
            attempts = int(row["send_attempts"])
            if attempts > 1:
                bad_attempts.append((cl, attempts, ">1"))
            elif cl in expected_posts and attempts != 1:
                bad_attempts.append((cl, attempts, "expected 1"))
            elif cl in zero_posts and attempts != 0:
                bad_attempts.append((cl, attempts, "expected 0"))
        self.report.require(
            12, "所有 order_submit_intents.send_attempts 符合预期（已发=1、零写场景=0、绝无 >1）",
            not bad_attempts, f"violations={bad_attempts} total_intents={len(intents)}",
        )
        bad_orders = [r for r in intents if r["mode"] != "LIVE" or r["venue"] != "DEEPCOIN" or not r["connection_id"]]
        self.report.require(
            12, "所有意图关联订单均为 LIVE / DEEPCOIN 且绑定 connection_id",
            not bad_orders, f"violations={text_body(bad_orders, 250)}",
        )
        # 4) 基址回环（进程环境记录）与日志无 api.deepcoin.com。
        non_loopback = [r for r in self.stack.proc_env_records
                        if not str(r.get("TRADEPULSE_DEEPCOIN_BASE_URL", "")).startswith("http://127.0.0.1:")]
        self.report.require(
            12, "Java/执行引擎启动环境中的 Deepcoin 基址全部为回环地址",
            not non_loopback and bool(self.stack.proc_env_records),
            f"records={text_body(self.stack.proc_env_records, 500)}",
        )
        java_env_ok = False
        if self.stack.java_proc is not None:
            try:
                raw = Path(f"/proc/{self.stack.java_proc.pid}/environ").read_bytes().decode("utf-8", "replace")
                java_env_ok = f"TRADEPULSE_DEEPCOIN_BASE_URL={self.stack.fake_base_url}" in raw
            except OSError:
                java_env_ok = False
        self.report.require(12, "当前 Java 进程环境基址指向本地假服务（回环）",
                            java_env_ok, f"expected={self.stack.fake_base_url}")
        hits = []
        for path in self.stack.log_files:
            content = self.stack._read_log(path)
            if "api.deepcoin.com" in content:
                hits.append(path.name)
        self.report.require(
            12, "Java / Python Runtime / runner / 各执行引擎日志均无 api.deepcoin.com 连接尝试",
            not hits, f"log_files={[p.name for p in self.stack.log_files]} hits={hits}",
        )
        # 5) 日志与产物无密钥/Passphrase/DC-ACCESS 头/签名原文。
        raw_secret_hits = []
        for path in self.stack.log_files:
            content = self.stack._read_log(path)
            for marker in list(_SECRET_VALUES) + ["DC-ACCESS-", "X-TradePulse-Signature"]:
                if marker and marker in content:
                    raw_secret_hits.append((path.name, "secret-or-header-marker"))
                    break
        self.report.require(
            12, "全部进程日志不含测试凭据、角色口令、AES/JWT/token 或签名请求头原文",
            not raw_secret_hits, f"hits={raw_secret_hits}",
        )
        # Fake 请求记录不含请求头（fake 本身只记 method/path/body）。
        fake_headers = [r for r in reqs if "headers" in r or "header" in r]
        self.report.require(12, "fake-requests 记录仅含 time/method/path/body（无请求头）",
                            all(set(r.keys()) <= {"time", "method", "path", "body"} for r in reqs) and not fake_headers,
                            f"sample_keys={sorted(reqs[0].keys()) if reqs else []}")

    def scenario_13(self) -> None:
        task_id = self.task_db_id("T4")
        rows = [r for r in self.load_task_intents(task_id) if r["order_source"] == "PLAN"]
        if len(rows) != 1:
            raise RunFailure(f"[S13] T4 应有 1 笔计划订单，实际 {len(rows)}")
        row = rows[0]
        cl = str(row["client_order_id"])
        order_pub = str(row["order_public_id"])
        order_id = int(row["order_id"])
        expected_posts_before = len(self.expected_order_sends)
        self.record_expected_send(cl, 13, "two-engine concurrent order")
        writes_before = self.fake_write_counts()
        self.report.require(
            13, "并发前：T4 订单 NEW、意图 PENDING、fake 下单 POST=0（此前仅预期订单）",
            row["order_status"] == "NEW" and row["state"] == "PENDING"
            and self.count_order_posts(cl) == 0 and writes_before["order_posts"] == expected_posts_before,
            f"order={order_pub} clOrdId={cl} state={row['state']} posts={self.count_order_posts(cl)} "
            f"fake_order_posts={writes_before['order_posts']} expected_so_far={expected_posts_before}",
        )
        # 同时启动两个执行引擎（不同 RUNNER_ID）：先各自拉起进程，再等待 LISTEN 就绪，尽量让 claim 竞争同时发生。
        h_a = self.stack.start_engine("race-a", "r20-chain-a", armed=True, wait_ready=False)
        h_b = self.stack.start_engine("race-b", "r20-chain-b", armed=True, wait_ready=False)
        self.stack.wait_engine_ready(h_a)
        self.stack.wait_engine_ready(h_b)
        # 两个进程同时存活；等待订单被单一引擎推进到 OPEN
        opened = self.wait_order_intent(
            order_pub, "双引擎竞争后意图进入 OPEN（或之后）",
            lambda r: r["state"] in ("OPEN", "PARTIAL", "FILLED") and bool(r["venue_order_id"]),
            timeout=45.0,
        )
        time.sleep(0.8)  # 让引擎日志落盘
        post_count = self.count_order_posts(cl)
        send_attempts = int(opened["send_attempts"])
        self.report.require(
            13, "双引擎竞争：假服务 POST /deepcoin/trade/order 恰好 1 次、send_attempts==1",
            post_count == 1 and send_attempts == 1,
            f"clOrdId={cl} order_posts={post_count} send_attempts={send_attempts} state={opened['state']} venue={opened['venue_order_id']}",
        )
        log_a = self.stack._read_log(h_a["log"])
        log_b = self.stack._read_log(h_b["log"])
        claim_marker = f"claimed order id={order_id}"
        submit_marker = f"clOrdId={cl}"
        in_a_claim, in_a_submit = claim_marker in log_a, submit_marker in log_a
        in_b_claim, in_b_submit = claim_marker in log_b, submit_marker in log_b
        a_claims = log_a.count(claim_marker)
        b_claims = log_b.count(claim_marker)
        self.report.require(
            13, "只有一个引擎日志出现该订单的 claim/提交记录（合计 claim=1）",
            (a_claims + b_claims) == 1 and ((in_a_claim and in_a_submit) ^ (in_b_claim and in_b_submit)),
            f"a(claim={in_a_claim},submit={in_a_submit},claims={a_claims}) b(claim={in_b_claim},submit={in_b_submit},claims={b_claims})",
        )
        loser_log = log_b if (in_a_claim or in_a_submit) else log_a
        loser_name = "r20-chain-b" if (in_a_claim or in_a_submit) else "r20-chain-a"
        loser_claims = loser_log.count(claim_marker)
        loser_submits = loser_log.count(submit_marker)
        loser_skip_line = any(("skip" in line.lower() or "未认领" in line) and ("order" in line.lower() or str(order_id) in line)
                              for line in loser_log.splitlines())
        self.report.require(
            13, f"另一个引擎（{loser_name}）未认领/未提交该订单（SKIP LOCKED 或 CAS skip），无重复下单",
            loser_claims == 0 and loser_submits == 0,
            f"loser={loser_name} claims={loser_claims} submits={loser_submits} explicit_skip_log={loser_skip_line}",
        )
        crash_markers = ("Traceback", "order %s crashed" % order_id, "worker loop error", "ORDER_CRASH")
        a_alive, b_alive = h_a["proc"].poll() is None, h_b["proc"].poll() is None
        a_crash = any(m in log_a for m in crash_markers)
        b_crash = any(m in log_b for m in crash_markers)
        self.report.require(
            13, "双引擎均未异常退出（进程存活，无 crashed/Traceback）",
            a_alive and b_alive and not a_crash and not b_crash,
            f"a_alive={a_alive} b_alive={b_alive} a_crash={a_crash} b_crash={b_crash}",
        )
        # 停掉其中一个引擎
        self.stack.stop_engine("race-b", kill=False)
        self.report.require(13, "已停掉其中一个引擎（r20-chain-b），另一引擎继续运行",
                            h_b["proc"].poll() is not None and h_a["proc"].poll() is None,
                            f"a_rc={h_a['proc'].poll()} b_rc={h_b['proc'].poll()}")
        # 重复驱动小检查：同一计划再次 autoExecute 不增加订单/意图，也不增 fake 下单数。
        plan_rows = self.db.query(
            "SELECT id, public_id, status, origin, execution_mode, order_public_id "
            "FROM position_plans WHERE trade_task_id=%s ORDER BY id", (task_id,)
        )
        if len(plan_rows) != 1:
            raise RunFailure(f"[S13] T4 计划行数异常：{len(plan_rows)}")
        plan = plan_rows[0]
        orders_before = int(self.db.scalar("SELECT count(*) FROM orders WHERE trade_task_id=%s", (task_id,)))
        intents_before = int(self.db.scalar("SELECT count(*) FROM order_submit_intents WHERE trade_task_id=%s", (task_id,)))
        plan_orders_before = int(self.db.scalar(
            "SELECT count(*) FROM orders where client_order_id=%s", (f"plan-{plan['public_id']}",)))
        attempt_status, attempt_body = self.api_call(
            "POST", f"/api/v1/position-plans/{plan['public_id']}/auto-execute", None
        )
        time.sleep(1.2)
        orders_after = int(self.db.scalar("SELECT count(*) FROM orders WHERE trade_task_id=%s", (task_id,)))
        intents_after = int(self.db.scalar("SELECT count(*) FROM order_submit_intents WHERE trade_task_id=%s", (task_id,)))
        cl_rows = int(self.db.scalar("SELECT count(*) FROM order_submit_intents WHERE client_order_id=%s", (cl,)))
        plan_orders_after = int(self.db.scalar(
            "SELECT count(*) FROM orders where client_order_id=%s", (f"plan-{plan['public_id']}",)))
        posts_after = self.count_order_posts(cl)
        self.report.require(
            13, "重复驱动同一计划：不新建订单/意图（plan clientOrderId、intent clOrdId 各仍 1 行）、fake 下单计数不变",
            orders_after == orders_before == 1 and intents_after == intents_before == 1
            and cl_rows == 1 and plan_orders_before == 1 and plan_orders_after == 1
            and posts_after == 1,
            f"autoExecute_status={attempt_status} body={text_body(attempt_body, 250)} "
            f"orders {orders_before}->{orders_after} intents {intents_before}->{intents_after} "
            f"planOrderRows {plan_orders_before}->{plan_orders_after} posts={posts_after}",
        )

    def fake_order(self, cl_ord_id: str) -> dict[str, Any] | None:
        with self.fake._lock:
            ord_id = self.fake.orders_by_cl.get(str(cl_ord_id))
            if ord_id is None:
                return None
            order = self.fake.orders.get(str(ord_id))
            return dict(order) if order is not None else None


# ---------------------------------------------------------------------------
# 产物与主流程
# ---------------------------------------------------------------------------


def parse_scenarios(raw: str | None) -> set[int]:
    if raw is None or not raw.strip():
        return set(range(1, 14))
    selected: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        if not token.isdigit():
            raise ValueError(f"非法场景编号：{token}")
        number = int(token)
        if number < 1 or number > 13:
            raise ValueError(f"场景编号超出范围 1..13：{number}")
        selected.add(number)
    if not selected:
        raise ValueError("--scenarios 为空")
    return selected


def expand_dependencies(selected: set[int]) -> tuple[set[int], set[int]]:
    expanded = set(selected)
    changed = True
    while changed:
        changed = False
        for num in list(expanded):
            for dep in DEPS.get(num, set()):
                if dep not in expanded:
                    expanded.add(dep)
                    changed = True
    return expanded, expanded - selected


def format_accounting(rows: list[dict[str, str]]) -> str:
    lines = [
        "R20 Deepcoin real-chain independent numerical reconciliation (Decimal, 18-dp ROUND_DOWN on division)",
        "",
    ]
    if not rows:
        lines.append("(no accounting rows captured)")
    else:
        widths = {
            "step": max(len("step"), *(len(r["step"]) for r in rows)),
            "metric": max(len("metric"), *(len(r["metric"]) for r in rows)),
            "formula": max(len("formula"), *(len(r["formula"]) for r in rows)),
            "expected": max(len("expected"), *(len(r["expected"]) for r in rows)),
            "actual": max(len("actual"), *(len(r["actual"]) for r in rows)),
        }
        header = (f"{'step':<{widths['step']}}  {'metric':<{widths['metric']}}  "
                  f"{'formula':<{widths['formula']}}  {'expected':<{widths['expected']}}  "
                  f"{'actual':<{widths['actual']}}  match")
        lines.append(header)
        lines.append("-" * len(header))
        for row in rows:
            lines.append(
                f"{row['step']:<{widths['step']}}  {row['metric']:<{widths['metric']}}  "
                f"{row['formula']:<{widths['formula']}}  {row['expected']:<{widths['expected']}}  "
                f"{row['actual']:<{widths['actual']}}  {row['match']}"
            )
    return "\n".join(lines) + "\n"


def write_artifacts(out_dir: str, console: Console, report: Report, check: ChainCheck | None,
                    stack: Stack | None, selected: set[int], added: set[int], fatal: str | None,
                    fake_requests: list[dict[str, Any]],
                    log_snapshots: dict[str, str] | None = None) -> bool:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    total, passed, failed = report.counts()
    summary = {"total": total, "pass": passed, "fail": failed, "exitCode": 0 if failed == 0 and not fatal else 1}
    report_obj = {
        "generatedAt": iso_z(utc_now()),
        "selectedScenarios": sorted(selected),
        "autoAddedDependencies": sorted(added),
        "simulationNote": LIMIT_NOTE,
        "summary": summary,
        "fatal": fatal,
        "stack": report.stack_info,
        "checks": report.checks,
    }
    if check is not None:
        report_obj["expectedOrderSends"] = check.expected_order_sends
        report_obj["expectedZeroSends"] = check.expected_zero_sends
        report_obj["expectedCancels"] = check.expected_cancels
    snapshots = check.snapshots if check is not None else []
    rows = check.accounting_rows if check is not None else []
    contents = {
        "report.txt": sanitize("\n".join(console.lines) + "\n"),
        "report.json": sanitize(json.dumps(redact_obj(jsonable(report_obj)), ensure_ascii=False, indent=2) + "\n"),
        "fake-requests.json": sanitize(json.dumps(redact_obj(jsonable(fake_requests)), ensure_ascii=False, indent=2) + "\n"),
        "db-snapshot.json": sanitize(json.dumps(
            redact_obj(jsonable({"capturedAt": iso_z(utc_now()), "note": LIMIT_NOTE, "snapshots": snapshots})),
            ensure_ascii=False, indent=2) + "\n"),
        "accounting.txt": sanitize(LIMIT_NOTE + "\n\n" + format_accounting(rows)),
    }
    leaked: list[tuple[str, str]] = []
    markers = list(_SECRET_VALUES) + ["DC-ACCESS-", "X-TradePulse-Signature"]
    log_contents: dict[str, str] = {}
    raw_logs = log_snapshots or {}
    for raw_name, raw in raw_logs.items():
        safe_name = Path(str(raw_name)).name
        if not safe_name or safe_name in log_contents:
            continue
        if any(marker and marker in raw for marker in markers):
            leaked.append((f"logs/{safe_name}", "secret/header marker"))
        log_contents[safe_name] = sanitize(raw)
    for name, text in contents.items():
        for marker in markers:
            if marker and marker in text:
                leaked.append((name, "secret/header marker"))
                # 二次强制脱敏
                contents[name] = text.replace(marker, "***")
    for name, text in log_contents.items():
        for marker in markers:
            if marker and marker in text:
                leaked.append((f"logs/{name}", "secret/header marker"))
                log_contents[name] = text.replace(marker, "***")
    for name, text in contents.items():
        (out / name).write_text(contents[name], encoding="utf-8")
    if log_contents:
        logs_dir = out / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        for name, text in log_contents.items():
            (logs_dir / name).write_text(text, encoding="utf-8")
    if leaked:
        console.line(f"[FAIL] [S12] 证据产物/日志脱敏自检发现残留标记并已强制脱敏：{leaked}")
        (out / "report.txt").write_text(sanitize("\n".join(console.lines) + "\n"), encoding="utf-8")
        return False
    return True


def run_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="deepcoin_real_chain_check.py",
        description="R20 Deepcoin real-chain offline evidence script (isolated stack, formal entrypoints).",
    )
    parser.add_argument("--plan", action="store_true", help="print scenario list/steps and exit (no side effects)")
    parser.add_argument("--scenarios", help="comma-separated scenario ids subset (dependencies auto-added); default all 1..13")
    parser.add_argument("--keep", action="store_true", help="retain stack on failure for debugging (success always cleans up)")
    parser.add_argument("--out", help="write report.txt/report.json/fake-requests.json/db-snapshot.json/accounting.txt")
    parser.add_argument("--jar", default=str(DEFAULT_JAR), help=f"Java jar path (default {DEFAULT_JAR})")
    args = parser.parse_args(argv)

    if args.plan:
        print(PLAN_TEXT, end="")
        return 0
    try:
        selected_raw = parse_scenarios(args.scenarios)
    except ValueError as exc:
        print(f"[FATAL] {sanitize(exc)}", file=sys.stderr)
        return 1
    selected, added = expand_dependencies(selected_raw)

    console = Console()
    report = Report(console)
    stack: Stack | None = None
    check: ChainCheck | None = None
    fatal: str | None = None
    fake_requests: list[dict[str, Any]] = []

    console.section("R20 Deepcoin real-chain offline evidence")
    console.line(f"selected scenarios={sorted(selected)}" + (f" (auto-added dependencies={sorted(added)})" if added else ""))
    console.line(f"jar={args.jar} out={args.out or '(console only)'} keep_on_failure={args.keep}")
    report.note(LIMIT_NOTE)

    try:
        stack = Stack(args, console, report)
        stack.start()
        check = ChainCheck(stack, console, report)
        if added:
            report.note(f"--scenarios 自动补齐依赖场景：{sorted(added)}")
        check.execute(selected)
    except RunFailure as exc:
        fatal = sanitize(str(exc))
        console.line(f"[FATAL] {fatal}")
        report.fatal = fatal
    except KeyboardInterrupt:
        fatal = "KeyboardInterrupt"
        console.line("[FATAL] KeyboardInterrupt")
        report.fatal = fatal
    except Exception as exc:  # noqa: BLE001
        fatal = f"{type(exc).__name__}: {sanitize(exc)}"
        console.line(f"[FATAL] {fatal}")
        report.fatal = fatal

    # 捕获最终 fake 请求（无论成功失败）与失败现场快照
    if check is not None:
        try:
            fake_requests = check.fake_requests()
            if fatal is not None:
                check.snapshot("fatal", fatal[:200])
        except Exception:  # noqa: BLE001
            fake_requests = []
    elif stack is not None and stack.fake is not None:
        try:
            with stack.fake._lock:
                fake_requests = [dict(item, body=redact_obj(item.get("body"))) for item in stack.fake.requests_seen]
        except Exception:  # noqa: BLE001
            fake_requests = []

    # 在清理（成功路径会删除 run_dir）前保存各进程日志快照，随后写入 out/logs 并做脱敏自检。
    log_snapshots: dict[str, str] = {}
    if stack is not None:
        try:
            for path in stack.log_files:
                try:
                    log_snapshots[path.name] = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        except Exception:  # noqa: BLE001
            log_snapshots = {}

    # 清理或保留（先清理，保证 summary/产物之后不再变更）
    if stack is not None:
        try:
            if fatal is not None and args.keep:
                stack.keep_stack()
            else:
                if stack.db is not None:
                    stack.db.close()
                stack.cleanup()
        except Exception as exc:  # noqa: BLE001
            console.line(f"[warn] cleanup error: {sanitize(exc)}")

    total, passed, failed = report.counts()
    final_exit = 0 if (failed == 0 and fatal is None) else 1
    console.line("")
    console.line(f"SUMMARY total={total} pass={passed} fail={failed} exit={final_exit}")

    if args.out:
        try:
            clean = write_artifacts(args.out, console, report, check, stack, selected, added, fatal,
                                    fake_requests, log_snapshots)
            if not clean:
                final_exit = 1
        except Exception as exc:  # noqa: BLE001
            console.line(f"[FATAL] 写入产物失败：{sanitize(exc)}")
            final_exit = 1
    return final_exit


if __name__ == "__main__":
    sys.exit(run_main(sys.argv[1:]))
