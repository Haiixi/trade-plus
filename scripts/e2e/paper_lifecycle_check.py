#!/usr/bin/env python3
"""PAPER 交易生命周期可复跑自检：阈值复位后一次有效上穿只产生一单。

用途
----
从正式 HTTP 业务入口驱动一个**全新**账户 / 指标 / 策略 / 交易任务：先投递预热行情，
再在任务开启后按固定时间线投递 5m K 线，断言：

  1. 开启前已收盘的触发行情 P（close=110 > SMA3≈103.667）只补算出信号，不建计划、不下单；
  2. 开启后已收盘但超过 300 秒新鲜度窗口的行情 S（close=111 > SMA3=107）只写信号，不建计划；
  3. 阈值复位行情 R（close=90 < SMA3≈103.667）不产生信号，把「close > SMA3」状态复位；
  4. 复位后新鲜收盘的首次有效上穿 F（SMA3=(111+90+112)/3≈104.333 < close=112）只产生
     唯一一单，且计划 / 订单 / 成交 / 持仓 / 资金桶 / 保证金 / 费用 / 现金全部一致；
     F 信号 payload 的 sma 由此同时证明其窗口包含 R，R 自身无信号即「从下」证据；
  5. 原样复投 F 返回 changed=0、unchanged=1；复投前后成对记录并比较同一资金桶、非空持仓、
     成交总量（数量和）、成交条数、订单 publicId、计划 qty、持仓桶归属、桶 ordersCount /
     usedAmount 与账户现金，任一侧字段缺失或归属不符即失败。

订阅证据也走正式 API：创建后列出 `GET /api/v1/strategy-subscriptions?strategyPublicId=...`，
定位本标的 / 周期订阅，开启前为 PAUSED/OFF，开启后断言 ACTIVE 且执行模式 PAPER，并把
订阅 publicId 与执行配置写入证据 objects。

全部断言只走 HTTP API（不读写数据库、不代填信号）。任何等待超时、字段缺失或断言不符都会
打印失败项并以非零码退出。

前置条件
--------
- Java 后端、Python Runtime、strategy runner、execution engine 均已由
  `scripts/e2e/paper_lifecycle_env.sh up` 启动（或等价环境），API 地址可访问；
- 后端已合入「任务生效时间 + 按 K 线收盘时点判定新鲜度」的修复（原因码
  SIGNAL_BEFORE_TASK_ENABLED / SIGNAL_STALE）；
- `TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET` 与 Java 进程一致。

环境变量
--------
- API_BASE（默认 http://127.0.0.1:18080）
- TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET（必填；与 Java 进程一致）
- WAIT_TIMEOUT_SEC（每次条件等待的上限，默认 120；不含按 5 分钟边界/收盘时点安排的定时等待）
- JAVA_LOG_PATH（可选；给出时在零单阶段后断言日志出现 SIGNAL_BEFORE_TASK_ENABLED、
  在陈旧阶段后断言 SIGNAL_STALE）

命令行
------
- --out DIR（可选；把证据 JSON 写入该目录，文件名带 UTC 时间戳）
- --skip-boundary-wait（可选；不等到下一个 5 分钟边界，B 取当前 5 分钟块起点。
  这样 P 的收盘可能比启用早数分钟，输出中会明确标注「开启前新鲜度未保证」）

预计耗时
--------
约 16～21 分钟，主要来自等待真实收盘与 300 秒新鲜度窗口：默认模式先等到下一个 UTC 5 分钟
边界 B + 2s（最多约 5 分钟）投递 P，再等到 R 收盘 B+10m+20s 一次性投递 S+R（S 已陈旧 320s，
R 仅 20s），随后等到 F 收盘 B+15m+20s 投递 F（age≈20s）并等待成交，最后复投复核。
--skip-boundary-wait 省去开头最多约 5 分钟的边界等待。

预期结果
--------
阶段计数（signals / plans / orders / fills / positions / shadow-orders）：

  setup          0 / 0 / 0 / 0 / 0 / 0
  zero-order     1 / 0 / 0 / 0 / 0 / 0   （P：开启前已收盘，BUY 被交易生效时间拦截）
  stale          2 / 0 / 0 / 0 / 0 / 0   （S：开启后陈旧，BUY 被 300s 窗口拦截）
  reset          2 / 0 / 0 / 0 / 0 / 0   （R：阈值复位，close 低于 SMA3，零信号）
  one-order      3 / 1 / 1 / 1 / 1 / 0   （F：复位后新鲜首次上穿，FILLED）
  repost         3 / 1 / 1 / 1 / 1 / 0   （原样复投不变）

退出码：0 全部通过；1 断言/等待失败；2 用法或环境变量错误。
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import string
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

DEFAULT_API_BASE = "http://127.0.0.1:18080"
DEFAULT_WAIT_TIMEOUT_SEC = 120
CANDLES_PATH = "/internal/v1/marketdata/crypto/candles"
CHECKPOINTS_PATH = "/internal/v1/marketdata/crypto/checkpoints"
TASKS_PATH = "/api/v1/trade-tasks"
SUBSCRIPTIONS_PATH = "/api/v1/strategy-subscriptions"
SIGNALS_PATH = "/api/v1/signals"
AMOUNT_TOLERANCE = Decimal("1e-8")
SMA_TOLERANCE = Decimal("1e-6")   # 信号 payload 的 sma 由 JSON 浮点回读
POLL_INTERVAL_SEC = 1.0
SETTLE_SEC = 12.0          # ≥ 两个 5s 计划轮询周期
F_MAX_AGE_SEC = 240        # 新鲜行情安全上限（后端窗口 300s）
BAR = timedelta(minutes=5)

INDICATOR_SOURCE = '''
META = {
    "overlay": True,
    "warmup": 3,
    "params": [{"key": "n", "type": "int", "default": 3, "min": 2, "max": 50}],
    "series": [{"key": "sma", "type": "line"}],
}

def compute(ctx):
    bars = ctx["bars"]
    n = int(ctx["params"]["n"])
    out = []
    for i in range(len(bars)):
        if i + 1 < n:
            continue
        window = [float(b["close"]) for b in bars[i + 1 - n : i + 1]]
        out.append({"openTime": bars[i]["openTime"], "values": {"sma": sum(window) / n}})
    return out
'''

STRATEGY_SOURCE_TEMPLATE = '''
def on_bar(ctx):
    pts = ctx["indicator"]("__INDICATOR_NAME__", {"n": 3})
    if not pts:
        return None
    sma = float(pts[-1]["values"]["sma"])
    close = float(ctx["bar"]["close"])
    if close > sma:
        return {"side": "BUY", "strength": "0.6", "sma": sma,
                "stop": round(close * 0.93, 8), "target": round(close * 1.21, 8)}
    return None
'''


# ---------------------------------------------------------------------------
# 时间与十进制工具
# ---------------------------------------------------------------------------


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def mask_email(email: Any) -> Any:
    """证据 JSON 用：保留 pir-r2-<时间戳>- 前缀与域名，随机后缀替换为 ****。"""
    if not isinstance(email, str) or not email:
        return email
    local, _, domain = email.partition("@")
    prefix, sep, _suffix = local.rpartition("-")
    masked_local = f"{prefix}-****" if sep else "****"
    return f"{masked_local}@{domain}" if domain else masked_local


def parse_instant(text: Any) -> datetime:
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"not an ISO instant: {text!r}")
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def floor_boundary(moment: datetime) -> datetime:
    """所在 UTC 5 分钟块起点（整 5 分钟边界）。"""
    epoch = int(moment.timestamp())
    return datetime.fromtimestamp(epoch - epoch % 300, tz=timezone.utc)


def as_decimal(value: Any, field: str) -> Decimal:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise RunFailure(f"字段缺失：{field}")
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise RunFailure(f"字段不是十进制：{field}={value!r}") from exc


def same_instant(text: Any, moment: datetime) -> bool:
    try:
        return parse_instant(text) == moment
    except (TypeError, ValueError):
        return False


def decimal_text(value: Decimal) -> str:
    return format(value, "f")


def fmt_amount(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    return text if text else "0"


# ---------------------------------------------------------------------------
# 断言与证据
# ---------------------------------------------------------------------------


class RunFailure(Exception):
    """断言失败或等待超时。"""


class EnvError(RunFailure):
    """用法或环境变量错误（退出码 2）。"""


class HttpError(RunFailure):
    def __init__(self, status: int, method: str, path: str, body: str) -> None:
        self.status = status
        self.body = body
        super().__init__(f"HTTP {status} {method} {path}：{body[:800]}")


class Report:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.stages: list[dict[str, Any]] = []
        self.notes: list[str] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        entry = {"name": name, "ok": bool(ok), "detail": detail}
        self.checks.append(entry)
        suffix = f": {detail}" if detail else ""
        print(f"[{'PASS' if ok else 'FAIL'}] {name}{suffix}")
        return bool(ok)

    def require(self, name: str, ok: bool, detail: str = "") -> None:
        if not self.check(name, ok, detail):
            raise RunFailure(f"{name}{': ' + detail if detail else ''}")

    def note(self, text: str) -> None:
        self.notes.append(text)
        print(f"[note] {text}")

    def add_stage(self, label: str, snap: dict[str, Any], cash: Decimal | None) -> None:
        self.stages.append(
            {
                "stage": label,
                "signals": snap["signals"]["total"],
                "plans": snap["plans"]["total"],
                "orders": snap["orders"]["total"],
                "fills": snap["fills"]["total"],
                "positions": snap["positions"]["total"],
                "shadows": snap["shadow-orders"]["total"],
                "cash": "n/a" if cash is None else fmt_amount(cash),
            }
        )


def poll_until(description: str, probe: Callable[[], Any], timeout_sec: float) -> Any:
    deadline = time.monotonic() + timeout_sec
    last = "(no attempt)"
    while True:
        try:
            value = probe()
            if value:
                return value
            last = "condition not met"
        except RunFailure as exc:
            last = str(exc)
        if time.monotonic() >= deadline:
            raise RunFailure(f"等待超时（{timeout_sec:g}s）：{description}；最后状态：{last}")
        time.sleep(POLL_INTERVAL_SEC)


def wait_until(moment: datetime, label: str) -> None:
    delta = (moment - utc_now()).total_seconds()
    if delta > 0:
        print(f"  … 等待 {delta:.0f}s 到 {iso_z(moment)}（{label}）")
        time.sleep(delta)


# ---------------------------------------------------------------------------
# Java 日志原因码断言
# ---------------------------------------------------------------------------


class LogWatcher:
    """只扫描脚本启动之后追加的日志，避免命中历史运行留下的原因码。"""

    def __init__(self, raw_path: str) -> None:
        self.path = Path(raw_path).expanduser()
        self.offset = self.path.stat().st_size if self.path.exists() else 0
        self.carry = ""

    def wait_for(self, code: str, timeout_sec: float) -> tuple[bool, str]:
        deadline = time.monotonic() + timeout_sec
        last = "日志文件不存在"
        while True:
            if self.path.exists():
                try:
                    with self.path.open("rb") as handle:
                        handle.seek(self.offset)
                        chunk = handle.read()
                    self.offset += len(chunk)
                    text = self.carry + chunk.decode("utf-8", "replace")
                    index = text.find(code)
                    if index >= 0:
                        start = max(0, text.rfind("\n", 0, index) + 1)
                        end = text.find("\n", index)
                        snippet = text[start : end if end >= 0 else None].strip()
                        return True, snippet[:300]
                    self.carry = text[-256:]
                    last = f"未出现（本轮已扫描 {len(text)} 字符）"
                except OSError as exc:
                    last = f"读取失败：{exc}"
            if time.monotonic() >= deadline:
                return False, last
            time.sleep(1.0)


# ---------------------------------------------------------------------------
# HTTP 客户端
# ---------------------------------------------------------------------------


class ApiClient:
    def __init__(self, base: str, timeout_sec: float = 30.0) -> None:
        self.base = base.rstrip("/")
        self.timeout = timeout_sec
        self.access_token: str | None = None
        self.refresh_token: str | None = None
        self.expires_at = 0.0

    # —— token 管理 ——

    def register(self, email: str, password: str) -> tuple[int, dict[str, Any]]:
        body = json.dumps({"email": email, "password": password}, separators=(",", ":")).encode()
        status, payload = self._exchange("POST", "/api/v1/auth/register", body, {}, auth=False)
        if status != 201:
            raise HttpError(status, "POST", "/api/v1/auth/register", json.dumps(payload, ensure_ascii=False))
        self._install_tokens(payload)
        return status, payload

    def _install_tokens(self, payload: dict[str, Any]) -> None:
        access = payload.get("accessToken")
        refresh = payload.get("refreshToken")
        if not access or not refresh:
            raise RunFailure("认证响应缺少 accessToken / refreshToken")
        self.access_token = access
        self.refresh_token = refresh
        expires_in = payload.get("expiresIn")
        ttl = float(expires_in) if expires_in else 600.0
        self.expires_at = time.time() + ttl

    def _ensure_token(self) -> None:
        if not self.access_token:
            return
        if time.time() < self.expires_at - 90.0:
            return
        body = json.dumps({"refreshToken": self.refresh_token}, separators=(",", ":")).encode()
        status, payload = self._exchange("POST", "/api/v1/auth/refresh", body, {}, auth=False)
        if status != 200:
            raise HttpError(status, "POST", "/api/v1/auth/refresh", json.dumps(payload, ensure_ascii=False))
        self._install_tokens(payload)
        print("  … access token 已刷新")

    # —— 请求 ——

    def call(self, method: str, path: str, payload: Any = None) -> tuple[int, Any]:
        body = None
        if payload is not None:
            body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return self._exchange(method, path, body, {}, auth=True)

    def get(self, path: str) -> Any:
        return self.call("GET", path)[1]

    def post(self, path: str, payload: Any = None) -> Any:
        return self.call("POST", path, payload)[1]

    def _exchange(
        self,
        method: str,
        path: str,
        body: bytes | None,
        headers: dict[str, str],
        *,
        auth: bool,
    ) -> tuple[int, Any]:
        if auth:
            self._ensure_token()
        request_headers: dict[str, str] = {"Accept": "application/json"}
        request_headers.update(headers)
        if body is not None:
            request_headers.setdefault("Content-Type", "application/json")
        if auth and self.access_token:
            request_headers["Authorization"] = "Bearer " + self.access_token
        request = urllib.request.Request(
            self.base + path, data=body, method=method, headers=request_headers
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status = int(response.status)
                raw = response.read()
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            raw = exc.read()
        except urllib.error.URLError as exc:
            raise RunFailure(f"无法连接 {self.base}{path}：{exc.reason}") from exc
        text = raw.decode("utf-8", "replace")
        if status >= 400:
            raise HttpError(status, method, path, text)
        if not text:
            return status, None
        try:
            return status, json.loads(text)
        except json.JSONDecodeError as exc:
            raise RunFailure(f"{method} {path} 返回非 JSON：{text[:300]}") from exc


class IngestClient:
    """签名行情入口：HMAC-SHA256(timestamp\\nnonce\\nMETHOD\\nrequestTarget\\nsha256hex(body))。"""

    def __init__(self, base: str, secret: str, timeout_sec: float = 30.0) -> None:
        self.base = base.rstrip("/")
        self.secret = secret
        self.timeout = timeout_sec

    def checkpoints(self, symbols: list[str]) -> tuple[int, Any]:
        return self._post(
            CHECKPOINTS_PATH, {"venue": "BINANCE", "productType": "SPOT", "symbols": symbols}
        )

    def candles(self, candles: list[dict[str, Any]]) -> tuple[int, Any]:
        return self._post(
            CANDLES_PATH, {"venue": "BINANCE", "productType": "SPOT", "candles": candles}
        )

    def _post(self, path: str, payload: dict[str, Any]) -> tuple[int, Any]:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        timestamp = str(int(time.time()))
        nonce = uuid.uuid4().hex
        body_hash = hashlib.sha256(body).hexdigest()
        canonical = "\n".join([timestamp, nonce, "POST", path, body_hash])
        signature = hmac.new(
            self.secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-TradePulse-Timestamp": timestamp,
            "X-TradePulse-Nonce": nonce,
            "X-TradePulse-Signature": signature,
        }
        request = urllib.request.Request(
            self.base + path, data=body, method="POST", headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status = int(response.status)
                raw = response.read()
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            raw = exc.read()
        except urllib.error.URLError as exc:
            raise RunFailure(f"无法连接 {self.base}{path}：{exc.reason}") from exc
        text = raw.decode("utf-8", "replace")
        try:
            parsed: Any = json.loads(text) if text else {}
        except json.JSONDecodeError:
            parsed = text
        return status, parsed


# ---------------------------------------------------------------------------
# 业务对象与快照
# ---------------------------------------------------------------------------


def make_candle(symbol: str, open_time: datetime, close: int) -> dict[str, Any]:
    """doji K 线：open=close，high/low 各留 1 个价位。"""
    open_value = Decimal(close)
    high_value = open_value + 1
    low_value = open_value - 1
    return {
        "symbol": symbol,
        "interval": "5m",
        "openTime": iso_z(open_time),
        "open": decimal_text(open_value),
        "high": decimal_text(high_value),
        "low": decimal_text(low_value),
        "close": decimal_text(open_value),
        "volume": "10",
        "transport": "REST",
    }


def fetch_page(api: ApiClient, task_id: str, tab: str) -> dict[str, Any]:
    page = api.get(f"{TASKS_PATH}/{task_id}/{tab}?page=0&size=50")
    if not isinstance(page, dict):
        raise RunFailure(f"/{tab} 返回类型异常：{type(page).__name__}")
    return page


def snapshot(api: ApiClient, task_id: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for tab in ("signals", "plans", "orders", "fills", "positions", "shadow-orders"):
        page = fetch_page(api, task_id, tab)
        result[tab] = {
            "total": int(page.get("total") or 0),
            "items": page.get("items") or [],
        }
    return result


def account_cash(api: ApiClient, account_id: str) -> Decimal:
    account = api.get(f"/api/v1/accounts/{account_id}")
    return as_decimal(account.get("cash"), "account.cash")


def find_subscriptions(
    api: ApiClient, strategy_id: str, instrument_id: str, interval: str
) -> list[dict[str, Any]]:
    """GET /api/v1/strategy-subscriptions?strategyPublicId=... 定位本标的/周期订阅。"""
    payload = api.get(f"{SUBSCRIPTIONS_PATH}?strategyPublicId={quote(str(strategy_id))}")
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise RunFailure(f"{SUBSCRIPTIONS_PATH} 返回缺少 items：{payload!r}"[:300])
    return [
        item
        for item in items
        if isinstance(item, dict)
        and item.get("instrumentId") == instrument_id
        and item.get("interval") == interval
    ]


def subscription_evidence(subscription: dict[str, Any]) -> dict[str, Any]:
    """证据 JSON 用：订阅 + ExecutionConfigResponse 实际字段（mode/accountPublicId/...）。"""
    execution = subscription.get("execution") or {}
    return {
        "publicId": subscription.get("publicId"),
        "strategyPublicId": subscription.get("strategyPublicId"),
        "instrumentId": subscription.get("instrumentId"),
        "interval": subscription.get("interval"),
        "status": subscription.get("status"),
        "execution": {
            key: execution.get(key)
            for key in (
                "mode",
                "accountPublicId",
                "qty",
                "connectionPublicId",
                "allocationPublicId",
                "maxNotional",
            )
        },
        "updatedAt": subscription.get("updatedAt"),
    }


def fetch_user_signals(api: ApiClient, instrument_id: str, interval: str, limit: int = 50) -> list[dict[str, Any]]:
    """GET /api/v1/signals：唯一能读到信号 payload（含策略写入的 sma）的正式入口。"""
    query = f"instrumentId={quote(instrument_id, safe='')}&interval={quote(interval)}&limit={limit}"
    payload = api.get(f"{SIGNALS_PATH}?{query}")
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise RunFailure(f"{SIGNALS_PATH} 返回缺少 items：{payload!r}"[:300])
    return items


def collect_bar_signals(
    api: ApiClient, instrument_id: str, interval: str, opens: dict[str, datetime]
) -> dict[str, list[dict[str, Any]]]:
    """按 barTime 归集 P/S/R/F 四根 bar 的信号（R 应为空列表）。"""
    items = fetch_user_signals(api, instrument_id, interval)
    return {
        label: [item for item in items if same_instant(item.get("barTime"), moment)]
        for label, moment in opens.items()
    }


def collect_repost_snapshot(
    report: Report,
    api: ApiClient,
    task_id: str,
    account_id: str,
    allocation_id: str,
    side: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """复投前后成对快照：页签计数、成交总量/条数、订单 ID、计划 qty、持仓与桶归属、桶统计、现金。

    ``side`` 为「复投前」/「复投后」。每个必填字段的存在性与归属都用 ``report.require``
    判定——任一侧缺失或归属不符即记 FAIL 并中止，不依赖另一侧补数。
    返回 (完整页签快照, 证据快照)。
    """
    snap = snapshot(api, task_id)

    fills = snap["fills"]["items"]
    report.require(f"{side}快照：成交非空（fills 至少 1 条）", bool(fills), f"fills={len(fills)}")
    fills_quantity = Decimal("0")
    fills_notional = Decimal("0")
    fill_order_public_ids: list[str] = []
    for index, fill in enumerate(fills):
        report.require(
            f"{side}快照：fills[{index}] 含 quantity/price/orderPublicId",
            fill.get("quantity") not in (None, "")
            and fill.get("price") not in (None, "")
            and bool(fill.get("orderPublicId")),
            json.dumps(fill, ensure_ascii=False)[:300],
        )
        fill_quantity = as_decimal(fill.get("quantity"), f"fills[{index}].quantity")
        fill_price = as_decimal(fill.get("price"), f"fills[{index}].price")
        fills_quantity += fill_quantity
        fills_notional += fill_quantity * fill_price
        fill_order_public_ids.append(str(fill.get("orderPublicId")))

    orders = snap["orders"]["items"]
    report.require(f"{side}快照：订单非空（orders 至少 1 条）", bool(orders), f"orders={len(orders)}")
    order_public_ids: list[str] = []
    for index, order in enumerate(orders):
        report.require(
            f"{side}快照：orders[{index}].publicId 非空",
            bool(order.get("publicId")),
            json.dumps(order, ensure_ascii=False)[:300],
        )
        order_public_ids.append(str(order.get("publicId")))

    plans = snap["plans"]["items"]
    report.require(f"{side}快照：计划非空（plans 至少 1 条）", bool(plans), f"plans={len(plans)}")
    plan = plans[0] if plans else {}
    report.require(
        f"{side}快照：plans[0] 含 qty/orderPublicId",
        plan.get("qty") not in (None, "") and bool(plan.get("orderPublicId")),
        json.dumps(plan, ensure_ascii=False)[:300],
    )
    plan_qty = as_decimal(plan.get("qty"), "plans[0].qty")
    report.require(
        f"{side}快照：计划 qty > 0",
        plan_qty > 0,
        f"qty={plan_qty}",
    )
    plan_order_public_id = str(plan.get("orderPublicId"))

    positions = snap["positions"]["items"]
    report.require(f"{side}快照：持仓非空（positions 至少 1 条）", bool(positions), f"positions={len(positions)}")
    position = positions[0] if positions else {}
    position_quantity = as_decimal(position.get("quantity"), "positions[0].quantity")
    report.require(
        f"{side}快照：持仓数量 > 0",
        position_quantity > 0,
        f"quantity={position_quantity}",
    )
    position_allocation = position.get("allocationPublicId")
    report.require(
        f"{side}快照：持仓 allocationPublicId == 交易资金桶",
        bool(position_allocation) and str(position_allocation) == str(allocation_id),
        f"position={position_allocation} task={allocation_id}",
    )

    task_detail = api.get(f"{TASKS_PATH}/{task_id}")
    task_allocation = task_detail.get("allocationPublicId")
    report.require(
        f"{side}快照：交易 allocationPublicId == 资金桶",
        bool(task_allocation) and str(task_allocation) == str(allocation_id),
        f"task={task_allocation} expected={allocation_id}",
    )

    stats = api.get(f"/api/v1/strategy-allocations/{allocation_id}/stats")
    report.require(
        f"{side}快照：资金桶统计为对象且 publicId 匹配",
        isinstance(stats, dict) and str(stats.get("publicId")) == str(allocation_id),
        json.dumps(stats, ensure_ascii=False)[:300] if isinstance(stats, dict) else repr(stats),
    )
    bucket_orders_raw = stats.get("ordersCount")
    report.require(
        f"{side}快照：资金桶 ordersCount 字段存在",
        bucket_orders_raw is not None,
        f"ordersCount={bucket_orders_raw!r}",
    )
    report.require(
        f"{side}快照：资金桶 usedAmount 字段存在",
        stats.get("usedAmount") not in (None, ""),
        f"usedAmount={stats.get('usedAmount')!r}",
    )
    bucket_used_amount = as_decimal(stats.get("usedAmount"), "allocation.usedAmount")
    account_detail = api.get(f"/api/v1/accounts/{account_id}")
    report.require(
        f"{side}快照：账户 cash 字段存在",
        account_detail.get("cash") not in (None, ""),
        f"cash={account_detail.get('cash')!r}",
    )
    cash = as_decimal(account_detail.get("cash"), "account.cash")

    evidence = {
        "signalsTotal": snap["signals"]["total"],
        "plansTotal": snap["plans"]["total"],
        "ordersTotal": snap["orders"]["total"],
        "fillsTotal": snap["fills"]["total"],
        "positionsTotal": snap["positions"]["total"],
        "shadowOrdersTotal": snap["shadow-orders"]["total"],
        "fillsQuantitySum": decimal_text(fills_quantity),
        "fillsNotional": decimal_text(fills_notional),
        "fillOrderPublicIds": fill_order_public_ids,
        "orderPublicIds": order_public_ids,
        "planQty": decimal_text(plan_qty),
        "planOrderPublicId": plan_order_public_id,
        "positionQuantity": decimal_text(position_quantity),
        "positionAllocationPublicId": str(position_allocation),
        "taskAllocationPublicId": str(task_allocation),
        "bucketPublicId": str(stats.get("publicId")),
        "bucketOrdersCount": int(bucket_orders_raw),
        "bucketUsedAmount": decimal_text(bucket_used_amount),
        "cash": decimal_text(cash),
    }
    return snap, evidence


def compare_repost_snapshots(report: Report, before: dict[str, Any], after: dict[str, Any]) -> None:
    """复投前后逐项相等；成交总量优先比，列表字段要求两侧非空才比较。"""
    fields = (
        ("成交总量（fills.quantity 求和）", "fillsQuantitySum"),
        ("成交名义额（fills.quantity×price 求和）", "fillsNotional"),
        ("成交归属订单 publicId", "fillOrderPublicIds"),
        ("signals 计数", "signalsTotal"),
        ("plans 计数", "plansTotal"),
        ("orders 计数", "ordersTotal"),
        ("fills 计数", "fillsTotal"),
        ("positions 计数", "positionsTotal"),
        ("shadow-orders 计数", "shadowOrdersTotal"),
        ("订单 publicId", "orderPublicIds"),
        ("计划 qty", "planQty"),
        ("计划 orderPublicId", "planOrderPublicId"),
        ("持仓数量", "positionQuantity"),
        ("持仓资金桶归属", "positionAllocationPublicId"),
        ("交易资金桶归属", "taskAllocationPublicId"),
        ("资金桶 publicId", "bucketPublicId"),
        ("资金桶 ordersCount", "bucketOrdersCount"),
        ("资金桶 usedAmount", "bucketUsedAmount"),
        ("账户现金", "cash"),
    )
    for label, key in fields:
        before_value = before.get(key)
        after_value = after.get(key)
        report.require(
            f"复投前后{label}一致",
            before_value is not None
            and after_value is not None
            and before_value == after_value,
            f"before={before_value!r} after={after_value!r}",
        )


def print_stage_table(rows: list[dict[str, Any]]) -> None:
    headers = ("stage", "signals", "plans", "orders", "fills", "positions", "shadows", "cash")
    widths = (18, 8, 7, 7, 7, 10, 8, 20)
    print()
    print("  ".join(header.ljust(width) for header, width in zip(headers, widths)))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        values = (
            row["signals"],
            row["plans"],
            row["orders"],
            row["fills"],
            row["positions"],
            row["shadows"],
            row["cash"],
        )
        print("  ".join(str(value).ljust(width) for value, width in zip((row["stage"],) + values, widths)))


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    epilog = """\
环境变量：
  API_BASE                                    默认 http://127.0.0.1:18080
  TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET  必填，与 Java 进程一致
  WAIT_TIMEOUT_SEC                            每次条件等待上限，默认 120
  JAVA_LOG_PATH                               可选，给出时断言日志原因码
"""
    parser = argparse.ArgumentParser(
        prog="paper_lifecycle_check.py",
        description=(
            "PAPER 生命周期自检：开启前/陈旧零单 → 阈值复位 → 复位后首次有效上穿唯一成交 → "
            "复投仍一单（仅走 HTTP API）。"
        ),
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--out",
        metavar="DIR",
        default=None,
        help="证据 JSON 写入目录（文件名带 UTC 时间戳）",
    )
    parser.add_argument(
        "--skip-boundary-wait",
        action="store_true",
        help="跳过对齐下一个 5 分钟边界；B 取当前 5 分钟块起点，开启前新鲜度未保证",
    )
    return parser.parse_args(argv)


def run(args: argparse.Namespace, report: Report, context: dict[str, Any]) -> None:
    started = utc_now()
    api_base = os.environ.get("API_BASE", DEFAULT_API_BASE).strip() or DEFAULT_API_BASE
    secret = os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
    if not secret:
        raise EnvError("缺少环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
    try:
        wait_timeout = float(os.environ.get("WAIT_TIMEOUT_SEC", str(DEFAULT_WAIT_TIMEOUT_SEC)))
    except ValueError as exc:
        raise EnvError("WAIT_TIMEOUT_SEC 必须是数字") from exc
    if wait_timeout <= 0:
        raise EnvError("WAIT_TIMEOUT_SEC 必须大于 0")

    java_log = os.environ.get("JAVA_LOG_PATH", "").strip() or None
    log_watcher = LogWatcher(java_log) if java_log else None
    # 原因码断言只在默认模式有意义：跳边界时 P/S 可能先命中陈旧分支，原因码会混叠。
    log_checks = log_watcher is not None and not args.skip_boundary_wait
    if log_watcher is not None and args.skip_boundary_wait:
        print("[note] --skip-boundary-wait 下跳过日志原因码断言（P 可能先被判为陈旧）")

    api = ApiClient(api_base)
    ingest = IngestClient(api_base, secret)

    context["startedAt"] = iso_z(started)
    context["config"] = {
        "apiBase": api_base,
        "waitTimeoutSec": wait_timeout,
        "javaLogPath": java_log,
        "skipBoundaryWait": bool(args.skip_boundary_wait),
    }

    # ------------------------------------------------------------------
    # 0) 签名自检（只读）：checkpoints 必须 200
    # ------------------------------------------------------------------
    status, payload = ingest.checkpoints(["BTCUSDT"])
    report.require("签名接口 checkpoints 返回 200", status == 200, f"status={status} body={payload}")
    items = payload.get("items") if isinstance(payload, dict) else None
    report.require(
        "checkpoints 回显 BTCUSDT",
        bool(items)
        and isinstance(items, list)
        and items[0].get("symbol") == "BTCUSDT"
        and items[0].get("instrumentId") == "BINANCE:SPOT:BTCUSDT",
        json.dumps(items[:1], ensure_ascii=False) if items else "items 为空",
    )
    context["signatureCheck"] = {"status": status, "items": items}
    print(f"[ok] 签名校验通过（checkpoints 200）：{json.dumps(items[:1], ensure_ascii=False)}")

    # ------------------------------------------------------------------
    # 1) 时间线与预热行情
    # ------------------------------------------------------------------
    now = utc_now()
    boundary = floor_boundary(now)
    if args.skip_boundary_wait:
        # 不等到下一个边界：B 取当前 5 分钟块起点。此时 P 已收盘（可能不足 300s，
        # 由「交易生效时间」边界拦截），S 会在 B+5m 收盘、R 在 B+10m、F 在 B+15m；后续仍要按
        # 真实收盘等待，只是省掉开头对齐下一个边界的等待（最多 5 分钟）。
        b_time = boundary
        report.note(
            f"--skip-boundary-wait 已启用：B 取当前 5 分钟块起点 {iso_z(b_time)}；"
            "开启前新鲜度未保证（P 可能未超过 300s 陈旧线，届时由交易生效时间边界拦截），"
            "因此不校验 SIGNAL_BEFORE_TASK_ENABLED / SIGNAL_STALE 日志原因码"
        )
        context["freshnessGuaranteed"] = False
    else:
        b_time = boundary + BAR
        # 建账户/指标/策略/交易要花时间（指标校验会调 Python Runtime）。离下一个边界不足
        # 90s 时顺延一个块，保证 P 在 B 收盘后 300s 新鲜度窗口内被投递——否则拦截原因会是
        # SIGNAL_STALE 而不是 SIGNAL_BEFORE_TASK_ENABLED，日志断言失去意义。
        if (b_time - now).total_seconds() < 90:
            b_time += BAR
        context["freshnessGuaranteed"] = True
    context["B"] = iso_z(b_time)
    print(f"B（对齐边界）= {iso_z(b_time)}")

    # 时间线（open→close）：
    #   P 收盘于 B（开启前已收盘，close=110 > SMA3≈103.667，BUY）；
    #   S 收盘于 B+5m（开启后陈旧，close=111 > SMA3=107，BUY）；
    #   R 收盘于 B+10m（开启后新鲜但阈值复位，close=90 < SMA3≈103.667，零信号）；
    #   F 收盘于 B+15m（复位后新鲜首次上穿，close=112 > SMA3≈104.333，唯一成交）。
    p_open = b_time - BAR
    s_open = b_time
    s_close = s_open + BAR
    r_open = s_close
    r_close = r_open + BAR
    f_open = r_close
    f_close = f_open + BAR
    context["pOpen"] = iso_z(p_open)
    context["sOpen"] = iso_z(s_open)
    context["rOpen"] = iso_z(r_open)
    context["rClose"] = iso_z(r_close)
    context["fOpen"] = iso_z(f_open)

    symbol = "PIR" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5)) + "USDT"
    instrument_id = f"BINANCE:SPOT:{symbol}"
    context["symbol"] = symbol
    context["instrumentId"] = instrument_id
    print(f"本次标的：{instrument_id}")

    warmup_starts = [b_time - BAR * (7 - index) for index in range(6)]
    warmup_closes = [105, 104, 103, 102, 101, 100]
    warmup_candles = [
        make_candle(symbol, start, close)
        for start, close in zip(warmup_starts, warmup_closes)
    ]
    status, payload = ingest.candles(warmup_candles)
    report.require(
        "预热 K 线投递返回 200",
        status == 200,
        f"status={status} body={json.dumps(payload, ensure_ascii=False)[:300]}",
    )
    report.require(
        "预热 6 根 K 线全部写入（创建新标的）",
        int(payload.get("received", -1)) == 6
        and int(payload.get("changed", -1)) == 6
        and int(payload.get("unchanged", -1)) == 0,
        json.dumps(payload, ensure_ascii=False),
    )
    print(f"[ok] 预热 K 线：{iso_z(warmup_starts[0])} … {iso_z(warmup_starts[-1])}")

    # ------------------------------------------------------------------
    # 1b) 注册 / 账户 / 指标 / 策略 / 交易
    # ------------------------------------------------------------------
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))
    email = f"pir-r2-{started.strftime('%Y%m%d%H%M%S')}-{suffix}@tradepulse.local"
    password = "Pir-R2-pass-" + secrets.token_hex(6)
    api.register(email, password)
    context["email"] = email
    print(f"[ok] 注册用户：{email}")

    status, account = api.call(
        "POST",
        "/api/v1/accounts",
        {
            "category": "CRYPTO",
            "mode": "PAPER",
            "venue": "BINANCE",
            "name": f"{symbol} PAPER {started.strftime('%H%M%S')}",
            "cash": "10000",
        },
    )
    report.require("POST /api/v1/accounts 返回 201", status == 201, f"status={status}")
    account_id = account.get("publicId")
    report.require("账户 publicId 非空", bool(account_id), json.dumps(account, ensure_ascii=False)[:300])
    report.require(
        "账户为 CRYPTO/PAPER/BINANCE、现金 10000",
        account.get("category") == "CRYPTO"
        and account.get("mode") == "PAPER"
        and account.get("venue") == "BINANCE"
        and as_decimal(account.get("cash"), "account.cash") == Decimal("10000"),
        json.dumps(
            {key: account.get(key) for key in ("category", "mode", "venue", "cash")},
            ensure_ascii=False,
        ),
    )
    cash_initial = as_decimal(api.get(f"/api/v1/accounts/{account_id}").get("cash"), "account.cash")
    report.require("GET 账户详情现金为 10000", cash_initial == Decimal("10000"), f"cash={cash_initial}")
    context["accountPublicId"] = account_id

    indicator_name = f"{symbol} SMA3"
    status, indicator = api.call(
        "POST",
        "/api/v1/custom-indicators",
        {
            "name": indicator_name,
            "description": "三期均线（E2E 自检）",
            "sourceText": INDICATOR_SOURCE,
        },
    )
    report.require("POST /api/v1/custom-indicators 返回 201", status == 201, f"status={status}")
    report.require(
        "指标为 ACTIVE、overlay=True、warmup=3",
        indicator.get("status") == "ACTIVE"
        and indicator.get("overlay") is True
        and int(indicator.get("warmup", -1)) == 3,
        json.dumps(
            {
                key: indicator.get(key)
                for key in ("status", "overlay", "warmup", "lastError")
            },
            ensure_ascii=False,
        ),
    )
    indicator_id = indicator.get("publicId")
    report.require("指标 publicId 非空", bool(indicator_id))
    context["indicatorPublicId"] = indicator_id

    strategy_source = STRATEGY_SOURCE_TEMPLATE.replace("__INDICATOR_NAME__", indicator_name)
    status, strategy = api.call(
        "POST",
        "/api/v1/strategies",
        {
            "name": f"{symbol} sma-cross",
            "assetClass": "CRYPTO",
            "dialect": "PYTHON",
            "sourceText": strategy_source,
        },
    )
    report.require("POST /api/v1/strategies 返回 201", status == 201, f"status={status}")
    latest = strategy.get("latestVersion") or {}
    version_no = latest.get("versionNo")
    report.require("策略为 ACTIVE", strategy.get("status") == "ACTIVE", f"status={strategy.get('status')}")
    report.require(
        "策略最新版本源码 sha256 与提交一致",
        isinstance(version_no, int)
        and version_no >= 1
        and hashlib.sha256((latest.get("sourceText") or "").encode("utf-8")).hexdigest()
        == hashlib.sha256(strategy_source.encode("utf-8")).hexdigest(),
        f"versionNo={version_no}",
    )
    strategy_id = strategy.get("publicId")
    report.require("策略 publicId 非空", bool(strategy_id))
    context["strategyPublicId"] = strategy_id
    context["strategyVersionNo"] = version_no
    context["strategySourceSha256"] = hashlib.sha256(strategy_source.encode("utf-8")).hexdigest()

    status, task = api.call(
        "POST",
        TASKS_PATH,
        {
            "accountPublicId": account_id,
            "strategyPublicId": strategy_id,
            "instrumentId": instrument_id,
            "interval": "5m",
            "amount": "1000",
            "executionMode": "AUTO",
            "name": f"{symbol} e2e task",
        },
    )
    report.require("POST /api/v1/trade-tasks 返回 201", status == 201, f"status={status}")
    task_id = task.get("publicId")
    report.require("交易 publicId 非空", bool(task_id))
    report.require(
        "新交易默认关闭：enabled=false / status=OFF / ordersCount=0",
        task.get("enabled") is False and task.get("status") == "OFF" and int(task.get("ordersCount", -1)) == 0,
        json.dumps(
            {key: task.get(key) for key in ("enabled", "status", "ordersCount", "allocationPublicId")},
            ensure_ascii=False,
        ),
    )
    context["tradeTaskPublicId"] = task_id
    context["createdAt"] = task.get("createdAt")
    report.add_stage("setup (OFF)", snapshot(api, task_id), cash_initial)

    # 订阅证据（正式 API）：创建交易会复用/新建 策略×标的×周期 订阅，开启前应为 PAUSED/OFF。
    subscriptions = find_subscriptions(api, strategy_id, instrument_id, "5m")
    report.require(
        "GET /api/v1/strategy-subscriptions 找到本标的/周期订阅",
        len(subscriptions) == 1,
        f"matches={len(subscriptions)} strategy={strategy_id} instrument={instrument_id}",
    )
    subscription = subscriptions[0]
    subscription_id = subscription.get("publicId")
    report.require("订阅 publicId 非空", bool(subscription_id), json.dumps(subscription, ensure_ascii=False)[:300])
    paused_execution = subscription.get("execution") or {}
    report.require(
        "开启前订阅为 PAUSED、执行模式 OFF",
        subscription.get("status") == "PAUSED" and paused_execution.get("mode") == "OFF",
        json.dumps(subscription_evidence(subscription), ensure_ascii=False),
    )
    context["subscriptionPublicId"] = subscription_id
    context["subscriptionBeforeEnable"] = subscription_evidence(subscription)
    print(
        f"[ok] 对象已创建：account={account_id} indicator={indicator_id} "
        f"strategy={strategy_id} v{version_no} task={task_id} subscription={subscription_id}"
    )

    # ------------------------------------------------------------------
    # 2) 开启任务（晚于 P 收盘 B），投递 P（开启前已收盘）
    # ------------------------------------------------------------------
    if not args.skip_boundary_wait:
        wait_until(b_time + timedelta(seconds=2), "对齐边界 B+2s，P 已收盘")
    report.require(
        "启用时刻不早于 P 的收盘时间 B",
        utc_now() >= b_time,
        f"now={iso_z(utc_now())} B={iso_z(b_time)}",
    )
    status, enable_body = api.call("POST", f"{TASKS_PATH}/{task_id}/enable", {})
    report.require("POST /enable 返回 200", status == 200, f"status={status} body={enable_body}")
    report.require("开启响应 ok=true", enable_body.get("ok") is True, json.dumps(enable_body, ensure_ascii=False)[:400])
    enabled_task = enable_body.get("task") or {}
    allocation_id = enabled_task.get("allocationPublicId")
    report.require(
        "开启后 status=RUNNING、enabled=true、资金桶非空",
        enabled_task.get("status") == "RUNNING"
        and enabled_task.get("enabled") is True
        and bool(allocation_id),
        json.dumps(
            {key: enabled_task.get(key) for key in ("enabled", "status", "allocationPublicId")},
            ensure_ascii=False,
        ),
    )
    try:
        enabled_at = parse_instant(enabled_task.get("updatedAt"))
    except ValueError as exc:
        raise RunFailure(f"开启响应缺少可用 updatedAt：{enabled_task.get('updatedAt')!r}") from exc
    context["enabledAt"] = iso_z(enabled_at)
    context["allocationPublicId"] = allocation_id
    report.require(
        "服务端启用时间晚于 P 的收盘时间 B",
        enabled_at > b_time,
        f"enabledAt={iso_z(enabled_at)} B={iso_z(b_time)}",
    )
    detail = api.get(f"{TASKS_PATH}/{task_id}")
    report.require(
        "GET 交易详情：RUNNING、资金桶一致、未产生订单",
        detail.get("status") == "RUNNING"
        and str(detail.get("allocationPublicId")) == str(allocation_id)
        and int(detail.get("ordersCount", -1)) == 0,
        json.dumps(
            {
                key: detail.get(key)
                for key in ("status", "allocationPublicId", "ordersCount")
            },
            ensure_ascii=False,
        ),
    )

    # 开启后订阅应转为 ACTIVE，且执行配置的 mode 实际为 PAPER（ExecutionConfigResponse 字段）。
    subscriptions_after = find_subscriptions(api, strategy_id, instrument_id, "5m")
    report.require(
        "开启后仍能找到唯一本标的/周期订阅",
        len(subscriptions_after) == 1
        and str(subscriptions_after[0].get("publicId")) == str(subscription_id),
        f"matches={len(subscriptions_after)} before={subscription_id}",
    )
    subscription_after = subscriptions_after[0]
    active_execution = subscription_after.get("execution") or {}
    report.require(
        "开启后订阅为 ACTIVE、执行模式 PAPER、账户与资金桶指向本次对象",
        subscription_after.get("status") == "ACTIVE"
        and active_execution.get("mode") == "PAPER"
        and str(active_execution.get("accountPublicId")) == str(account_id)
        and str(active_execution.get("allocationPublicId")) == str(allocation_id),
        json.dumps(subscription_evidence(subscription_after), ensure_ascii=False),
    )
    context["subscriptionAfterEnable"] = subscription_evidence(subscription_after)
    print(f"[ok] 任务已开启：enabledAt={iso_z(enabled_at)} 资金桶={allocation_id}")

    p_candle = make_candle(symbol, p_open, 110)
    status, payload = ingest.candles([p_candle])
    report.require("投递 P（开启前已收盘）返回 200", status == 200, f"status={status}")
    report.require(
        "P 为新增 K 线（received=1 changed=1 unchanged=0）",
        int(payload.get("received", -1)) == 1
        and int(payload.get("changed", -1)) == 1
        and int(payload.get("unchanged", -1)) == 0,
        json.dumps(payload, ensure_ascii=False),
    )

    def p_signal_ready() -> dict[str, Any] | None:
        page = fetch_page(api, task_id, "signals")
        items = page.get("items") or []
        if int(page.get("total") or 0) < 1:
            return None
        for item in items:
            if same_instant(item.get("barTime"), p_open) and item.get("side") == "BUY":
                return page
        return None

    poll_until(
        f"/signals 出现 P 信号（barTime={iso_z(p_open)}, side=BUY）",
        p_signal_ready,
        wait_timeout,
    )
    print(f"  … 已见 P 信号，等待 {SETTLE_SEC:g}s 观察是否建计划/下单")
    time.sleep(SETTLE_SEC)
    snap = snapshot(api, task_id)
    report.require(
        "P 信号已补算且仅 1 条（开启后补算写出信号）",
        snap["signals"]["total"] == 1
        and any(
            same_instant(item.get("barTime"), p_open) and item.get("side") == "BUY"
            for item in snap["signals"]["items"]
        ),
        f"signals={snap['signals']['total']}",
    )
    report.require(
        "零单：plans / orders / shadow-orders 均为 0",
        snap["plans"]["total"] == 0
        and snap["orders"]["total"] == 0
        and snap["shadow-orders"]["total"] == 0,
        f"plans={snap['plans']['total']} orders={snap['orders']['total']} shadows={snap['shadow-orders']['total']}",
    )
    cash_after_p = account_cash(api, account_id)
    report.require("零单后账户现金不变", cash_after_p == cash_initial, f"cash={cash_after_p}")
    report.add_stage("zero-order (P)", snap, cash_after_p)

    if log_checks:
        found, detail = log_watcher.wait_for(
            "SIGNAL_BEFORE_TASK_ENABLED", min(60.0, wait_timeout)
        )
        report.require("Java 日志出现 SIGNAL_BEFORE_TASK_ENABLED", found, detail)

    # ------------------------------------------------------------------
    # 3) 投递 S + R（S 陈旧 >300s；R 是阈值复位 bar，close < SMA3，零信号）
    # ------------------------------------------------------------------
    # 关键时点：R 于 B+10m 收盘。等到 B+10m+20s 可同时满足：
    #   S 距其收盘（B+5m）已 320s > 300s（陈旧）；R 距其收盘仅 20s（新鲜）。
    # 同一批投递后，通知按提交顺序 S→R 发出，runner 串行处理；
    # R 的 SMA3 收盘窗口为 (110+111+90)/3≈103.667，close=90 低于它 → 零信号。
    # skip 模式下 B 取当前块起点（最多早 5 分钟），这一等待仍按真实收盘进行。
    wait_until(r_close + timedelta(seconds=20), "S 已陈旧 >300s 且 R 刚收盘 20s")
    s_age = (utc_now() - s_close).total_seconds()
    r_age = (utc_now() - r_close).total_seconds()
    report.require("S 距收盘已超过 300 秒", s_age > 300, f"age={s_age:.0f}s")
    report.require(
        "R 已收盘且仍在新鲜窗口内（0 < age < 240s）",
        0 < r_age < F_MAX_AGE_SEC,
        f"age={r_age:.0f}s",
    )
    s_candle = make_candle(symbol, s_open, 111)
    r_candle = make_candle(symbol, r_open, 90)
    status, payload = ingest.candles([s_candle, r_candle])
    report.require("投递 S+R（S 陈旧、R 阈值复位）返回 200", status == 200, f"status={status}")
    report.require(
        "S+R 均为新增 K 线（received=2 changed=2 unchanged=0）",
        int(payload.get("received", -1)) == 2
        and int(payload.get("changed", -1)) == 2
        and int(payload.get("unchanged", -1)) == 0,
        json.dumps(payload, ensure_ascii=False),
    )

    def s_signal_ready() -> dict[str, Any] | None:
        page = fetch_page(api, task_id, "signals")
        items = page.get("items") or []
        if int(page.get("total") or 0) < 2:
            return None
        for item in items:
            if same_instant(item.get("barTime"), s_open) and item.get("side") == "BUY":
                return page
        return None

    poll_until(
        f"/signals 出现 S 信号（barTime={iso_z(s_open)}, side=BUY）",
        s_signal_ready,
        wait_timeout,
    )
    print(f"  … 已见 S 信号，等待 {SETTLE_SEC:g}s 观察 S/R 是否建计划/下单")
    time.sleep(SETTLE_SEC)
    snap = snapshot(api, task_id)
    report.require(
        "S 信号已写入（signals=2）",
        snap["signals"]["total"] == 2
        and any(same_instant(item.get("barTime"), s_open) for item in snap["signals"]["items"]),
        f"signals={snap['signals']['total']}",
    )
    report.require(
        "陈旧行情仍零单：plans / orders / shadow-orders 均为 0",
        snap["plans"]["total"] == 0
        and snap["orders"]["total"] == 0
        and snap["shadow-orders"]["total"] == 0,
        f"plans={snap['plans']['total']} orders={snap['orders']['total']} shadows={snap['shadow-orders']['total']}",
    )
    cash_after_s = account_cash(api, account_id)
    report.require("陈旧行情后账户现金不变", cash_after_s == cash_initial, f"cash={cash_after_s}")
    report.add_stage("stale (S)", snap, cash_after_s)

    if log_checks:
        found, detail = log_watcher.wait_for("SIGNAL_STALE", min(60.0, wait_timeout))
        report.require("Java 日志出现 SIGNAL_STALE", found, detail)

    # R 已被 runner 处理完成的判据：S 信号出现说明 runner 已按序处理到 S（同一监听队列），
    # 再等一个 SETTLE_SEC 让紧随其后的 R 处理完；随后信号页签仍为 2 且没有 barTime==R 的信号。
    # F 阶段再用 F 信号 payload 的 sma 证明 R 的收盘已进入其 SMA 窗口。
    time.sleep(SETTLE_SEC)
    snap = snapshot(api, task_id)
    status, checkpoints = ingest.checkpoints([symbol])
    checkpoint_items = checkpoints.get("items") if isinstance(checkpoints, dict) else None
    latest_checkpoint = checkpoint_items[0] if checkpoint_items else {}
    bar_signals = collect_bar_signals(
        api,
        instrument_id,
        "5m",
        {"P": p_open, "S": s_open, "R": r_open, "F": f_open},
    )
    report.require(
        "R 阈值复位段：无信号、零单（signals 仍为 2，plans/orders/shadows 为 0）",
        snap["signals"]["total"] == 2
        and not bar_signals["R"]
        and snap["plans"]["total"] == 0
        and snap["orders"]["total"] == 0
        and snap["shadow-orders"]["total"] == 0,
        (
            f"signals={snap['signals']['total']} barSignals="
            f"{ {key: len(value) for key, value in bar_signals.items()} } "
            f"plans={snap['plans']['total']} orders={snap['orders']['total']} "
            f"shadows={snap['shadow-orders']['total']}"
        ),
    )
    report.require(
        "R 已入库（行情检查点 latestOpenTime == R open）",
        status == 200 and same_instant(latest_checkpoint.get("latestOpenTime"), r_open),
        f"status={status} latestOpenTime={latest_checkpoint.get('latestOpenTime')} expected={iso_z(r_open)}",
    )
    report.require(
        "阈值复位段前 P/S 旧反例仍在证据中（P、S 各 1 条 BUY 信号）",
        len(bar_signals["P"]) == 1
        and len(bar_signals["S"]) == 1
        and bar_signals["P"][0].get("side") == "BUY"
        and bar_signals["S"][0].get("side") == "BUY",
        json.dumps(
            {
                "P": [
                    {"id": item.get("id"), "side": item.get("side"), "barTime": item.get("barTime")}
                    for item in bar_signals["P"]
                ],
                "S": [
                    {"id": item.get("id"), "side": item.get("side"), "barTime": item.get("barTime")}
                    for item in bar_signals["S"]
                ],
            },
            ensure_ascii=False,
        ),
    )
    cash_after_r = account_cash(api, account_id)
    report.require("阈值复位后账户现金不变", cash_after_r == cash_initial, f"cash={cash_after_r}")
    report.add_stage("reset (R)", snap, cash_after_r)
    context["barSignalsAtReset"] = {
        key: [
            {
                "id": item.get("id"),
                "side": item.get("side"),
                "barTime": item.get("barTime"),
                "payload": item.get("payload"),
            }
            for item in value
        ]
        for key, value in bar_signals.items()
    }
    print(f"  … R 处理完成：signals=2、R 无信号、零单（P/S 反例保留）")

    # ------------------------------------------------------------------
    # 4) 投递 F（复位后新鲜首次上穿），等待唯一订单 FILLED
    # ------------------------------------------------------------------
    wait_until(f_close + timedelta(seconds=20), "F 刚收盘 20s（复位后首次上穿）")
    f_age = (utc_now() - f_close).total_seconds()
    # 计划轮询 5s + 撮合/成交落库有不可控延迟：按 B+15m+20s 的预期取下限即可，
    # 实际偏大（例如前面某步等了更久）时给出风险提示，仍按新鲜窗口判定。
    report.require(
        "F 已收盘且仍在新鲜窗口内（0 < age < 240s）",
        0 < f_age < F_MAX_AGE_SEC,
        f"age={f_age:.0f}s",
    )
    if f_age > 60:
        report.note(f"F 距收盘 {f_age:.0f}s（预期约 20～40s），仍在新鲜窗口内")
    f_candle = make_candle(symbol, f_open, 112)
    status, payload = ingest.candles([f_candle])
    report.require("投递 F（复位后新鲜上穿）返回 200", status == 200, f"status={status}")
    report.require(
        "F 为新增 K 线（received=1 changed=1 unchanged=0）",
        int(payload.get("received", -1)) == 1
        and int(payload.get("changed", -1)) == 1
        and int(payload.get("unchanged", -1)) == 0,
        json.dumps(payload, ensure_ascii=False),
    )

    def one_order_ready() -> dict[str, Any] | None:
        snap_now = snapshot(api, task_id)
        orders = snap_now["orders"]["items"]
        if (
            snap_now["orders"]["total"] >= 1
            and any(order.get("status") == "FILLED" for order in orders)
            and snap_now["plans"]["total"] >= 1
            and snap_now["fills"]["total"] >= 1
            and snap_now["positions"]["total"] >= 1
        ):
            return snap_now
        return None

    try:
        snap = poll_until(
            "F 订单成交并落库（orders FILLED / plans / fills / positions 均出现）",
            one_order_ready,
            wait_timeout,
        )
    except RunFailure:
        # 超时时把现场计数与计划备注打印出来，方便区分「计划没建」「计划被拒」「引擎没撮合」。
        stuck = snapshot(api, task_id)
        print(
            "  [diag] signals={} plans={} orders={} fills={} positions={} shadow-orders={}".format(
                stuck["signals"]["total"],
                stuck["plans"]["total"],
                stuck["orders"]["total"],
                stuck["fills"]["total"],
                stuck["positions"]["total"],
                stuck["shadow-orders"]["total"],
            )
        )
        for plan in (stuck["plans"]["items"] or [])[:3]:
            print(
                "  [diag] plan={} status={} mode={} entry={} note={}".format(
                    plan.get("publicId"),
                    plan.get("status"),
                    plan.get("executionMode"),
                    plan.get("entry"),
                    plan.get("executionNote"),
                )
            )
        for shadow in (stuck["shadow-orders"]["items"] or [])[:3]:
            print(
                "  [diag] shadow={} reason={} detail={}".format(
                    shadow.get("publicId"), shadow.get("reason"), shadow.get("reasonDetail")
                )
            )
        raise
    report.require(
        "一单：signals=3 plans=1 orders=1 fills=1 positions=1 shadow-orders=0",
        snap["signals"]["total"] == 3
        and snap["plans"]["total"] == 1
        and snap["orders"]["total"] == 1
        and snap["fills"]["total"] == 1
        and snap["positions"]["total"] == 1
        and snap["shadow-orders"]["total"] == 0,
        (
            f"signals={snap['signals']['total']} plans={snap['plans']['total']} "
            f"orders={snap['orders']['total']} fills={snap['fills']['total']} "
            f"positions={snap['positions']['total']} shadows={snap['shadow-orders']['total']}"
        ),
    )
    order = snap["orders"]["items"][0]
    report.require("唯一订单状态 FILLED", order.get("status") == "FILLED", f"status={order.get('status')}")
    signal_link = order.get("signal") or {}
    report.require(
        "唯一计划关联的信号指向 F（order.signal.barTime == F open）",
        same_instant(signal_link.get("barTime"), f_open)
        and not same_instant(signal_link.get("barTime"), p_open)
        and not same_instant(signal_link.get("barTime"), s_open)
        and not same_instant(signal_link.get("barTime"), r_open),
        f"order.signal={json.dumps(signal_link, ensure_ascii=False)}",
    )
    f_signal = next(
        (item for item in snap["signals"]["items"] if same_instant(item.get("barTime"), f_open)),
        None,
    )
    report.require("F 信号存在于信号页签", f_signal is not None, f"signals={snap['signals']['total']}")
    report.require(
        "订单关联信号 id 等于 F 信号 id",
        signal_link.get("id") == f_signal.get("id"),
        f"order.signal.id={signal_link.get('id')} f_signal.id={f_signal.get('id')}",
    )

    # F 的 sma 必须包含 R：(111 + 90 + 112) / 3 ≈ 104.3333。这也证明 F 是「阈值复位后
    # 从下向上」的首次上穿（R 自身无信号即 close < sma 的证据）；信号页签不带 payload，
    # 只能走 GET /api/v1/signals（UserSignalResponse.payload）读取。
    # R 无信号再次确认：runner 按 openTime 升序处理（通知 S→R→F 与 sweep 排序一致），
    # F 信号已落库即说明 R 已处理过，此时仍无 R 信号与零单是终态证据。
    expected_f_sma = (Decimal("111") + Decimal("90") + Decimal("112")) / Decimal("3")
    bar_signals = collect_bar_signals(
        api,
        instrument_id,
        "5m",
        {"P": p_open, "S": s_open, "R": r_open, "F": f_open},
    )
    report.require(
        "信号入口按 barTime 恰有 P/S/F 三条 BUY、R 为零（复位证据）",
        len(bar_signals["P"]) == 1
        and len(bar_signals["S"]) == 1
        and len(bar_signals["F"]) == 1
        and not bar_signals["R"]
        and all(bar_signals[key][0].get("side") == "BUY" for key in ("P", "S", "F")),
        json.dumps(
            {
                key: [
                    {"id": item.get("id"), "side": item.get("side"), "payload": item.get("payload")}
                    for item in value
                ]
                for key, value in bar_signals.items()
            },
            ensure_ascii=False,
        )[:1200],
    )
    f_payload = (bar_signals["F"][0].get("payload") or {}) if bar_signals["F"] else {}
    f_payload_sma_raw = f_payload.get("sma")
    report.require(
        "F 信号 payload 含 sma 字段（策略写入，证明窗口包含 R）",
        f_payload_sma_raw is not None,
        f"payload={json.dumps(f_payload, ensure_ascii=False)[:400]}",
    )
    f_payload_sma = as_decimal(f_payload_sma_raw, "signal.payload.sma")
    report.require(
        "F 信号 sma ≈ (111+90+112)/3 = 104.3333（包含 R、阈值复位后上穿）",
        abs(f_payload_sma - expected_f_sma) <= SMA_TOLERANCE,
        f"sma={f_payload_sma} expected≈{expected_f_sma}",
    )
    context["signalPayloads"] = {
        key: (value[0].get("payload") if value else None) for key, value in bar_signals.items()
    }

    cash_after_f = account_cash(api, account_id)
    cash_before_f = cash_after_r
    report.require("F 成交后账户现金减少", cash_after_f < cash_before_f, f"{cash_before_f} -> {cash_after_f}")
    detail_after_fill = api.get(f"{TASKS_PATH}/{task_id}")
    report.require(
        "任务详情统计与成交一致（ordersCount=1、allocatedAmount=1000）",
        int(detail_after_fill.get("ordersCount", -1)) == 1
        and as_decimal(detail_after_fill.get("allocatedAmount"), "task.allocatedAmount") == Decimal("1000"),
        json.dumps(
            {
                key: detail_after_fill.get(key)
                for key in ("ordersCount", "allocatedAmount", "fees")
            },
            ensure_ascii=False,
        ),
    )
    report.add_stage("one-order (F)", snap, cash_after_f)
    context["fSignalId"] = f_signal.get("id")
    context["orderPublicId"] = order.get("publicId")
    context["pOpen"] = iso_z(p_open)
    context["sOpen"] = iso_z(s_open)
    context["rOpen"] = iso_z(r_open)
    context["fOpen"] = iso_z(f_open)

    # ------------------------------------------------------------------
    # 5) 复投 F：changed=0 / unchanged=1；复投前后成对快照逐项相等
    # ------------------------------------------------------------------
    # 只比持仓数量/现金/条数不够：成交总量、订单 ID、桶归属与桶统计任一侧缺失也必须失败。
    _, before_repost_evidence = collect_repost_snapshot(
        report, api, task_id, account_id, allocation_id, "复投前"
    )
    report.require(
        "复投前快照：成交总量 > 0 且桶归属一致",
        as_decimal(before_repost_evidence["fillsQuantitySum"], "fills.quantity") > 0
        and before_repost_evidence["positionAllocationPublicId"] == str(allocation_id)
        and before_repost_evidence["taskAllocationPublicId"] == str(allocation_id)
        and before_repost_evidence["bucketPublicId"] == str(allocation_id),
        json.dumps(before_repost_evidence, ensure_ascii=False),
    )
    report.require(
        "复投前快照的唯一订单即 F 成交订单",
        before_repost_evidence["orderPublicIds"] == [str(order.get("publicId"))]
        and before_repost_evidence["fillOrderPublicIds"] == [str(order.get("publicId"))]
        and before_repost_evidence["planOrderPublicId"] == str(order.get("publicId")),
        (
            f"orders={before_repost_evidence['orderPublicIds']} "
            f"fillOrders={before_repost_evidence['fillOrderPublicIds']} "
            f"planOrder={before_repost_evidence['planOrderPublicId']} order={order.get('publicId')}"
        ),
    )
    status, payload = ingest.candles([f_candle])
    report.require("复投 F 返回 200", status == 200, f"status={status}")
    report.require(
        "复投 F 响应 changed=0 且 unchanged=1",
        int(payload.get("received", -1)) == 1
        and int(payload.get("changed", -1)) == 0
        and int(payload.get("unchanged", -1)) == 1,
        json.dumps(payload, ensure_ascii=False),
    )
    context["repostResponse"] = payload
    print(f"  … 复投完成，等待 {SETTLE_SEC:g}s 复核计数与账务")
    time.sleep(SETTLE_SEC)
    after_repost, after_repost_evidence = collect_repost_snapshot(
        report, api, task_id, account_id, allocation_id, "复投后"
    )
    report.require(
        "复投后快照：成交总量 > 0 且桶归属一致",
        as_decimal(after_repost_evidence["fillsQuantitySum"], "fills.quantity") > 0
        and after_repost_evidence["positionAllocationPublicId"] == str(allocation_id)
        and after_repost_evidence["taskAllocationPublicId"] == str(allocation_id)
        and after_repost_evidence["bucketPublicId"] == str(allocation_id),
        json.dumps(after_repost_evidence, ensure_ascii=False),
    )
    compare_repost_snapshots(report, before_repost_evidence, after_repost_evidence)
    context["beforeRepost"] = before_repost_evidence
    context["afterRepost"] = after_repost_evidence
    cash_after_repost = as_decimal(after_repost_evidence["cash"], "account.cash")
    report.add_stage("repost (F again)", after_repost, cash_after_repost)

    # ------------------------------------------------------------------
    # 6) 金额核对（全部十进制，容差 1e-8；字段缺失即失败）
    # ------------------------------------------------------------------
    plans = after_repost["plans"]["items"]
    orders = after_repost["orders"]["items"]
    fills = after_repost["fills"]["items"]
    positions = after_repost["positions"]["items"]
    report.require("金额核对：计划 1 条", len(plans) == 1, f"plans={len(plans)}")
    report.require("金额核对：订单 1 条", len(orders) == 1, f"orders={len(orders)}")
    report.require("金额核对：成交 1 条", len(fills) == 1, f"fills={len(fills)}")
    report.require("金额核对：持仓 1 条", len(positions) == 1, f"positions={len(positions)}")

    plan = plans[0]
    order = orders[0]
    fill = fills[0]
    position = positions[0]
    report.require(
        "唯一计划的 orderPublicId 等于唯一订单 publicId",
        str(plan.get("orderPublicId")) == str(order.get("publicId")),
        f"plan={plan.get('orderPublicId')} order={order.get('publicId')}",
    )

    entry = as_decimal(plan.get("entry"), "plan.entry")
    qty = as_decimal(plan.get("qty"), "plan.qty")
    stop = as_decimal(plan.get("stop"), "plan.stop")
    target = as_decimal(plan.get("target"), "plan.target")
    report.require("计划 entry == 112", entry == Decimal("112"), f"entry={entry}")
    report.require("计划 qty > 0", qty > 0, f"qty={qty}")
    report.require("计划 stop 与策略公式一致（112×0.93=104.16）", stop == Decimal("104.16"), f"stop={stop}")
    report.require(
        "计划 target 与策略公式一致（112×1.21=135.52）", target == Decimal("135.52"), f"target={target}"
    )

    report.require("订单 side == BUY", order.get("side") == "BUY", f"side={order.get('side')}")
    report.require("订单 status == FILLED", order.get("status") == "FILLED", f"status={order.get('status')}")
    report.require("订单 autoExecuted == true", order.get("autoExecuted") is True, f"autoExecuted={order.get('autoExecuted')}")
    order_qty = as_decimal(order.get("quantity"), "order.quantity")
    order_price = as_decimal(order.get("price"), "order.price")
    report.require("订单 quantity 等于计划 qty", order_qty == qty, f"order={order_qty} plan={qty}")
    report.require("订单 price == 112", order_price == Decimal("112"), f"price={order_price}")
    report.require(
        "订单关联信号 id 等于 F 信号 id（金额核对复核）",
        (order.get("signal") or {}).get("id") == f_signal.get("id"),
        f"order.signal.id={(order.get('signal') or {}).get('id')} f_signal.id={f_signal.get('id')}",
    )

    # 订单响应没有 allocationPublicId 字段：有则直比，无则等持仓解析后用资金桶统计间接证明。
    order_allocation = order.get("allocationPublicId")
    if order_allocation is not None:
        report.require(
            "订单资金桶等于交易 allocationPublicId",
            str(order_allocation) == str(allocation_id),
            f"order={order_allocation} task={allocation_id}",
        )
        context["orderBucketProof"] = "direct"
    else:
        context["orderBucketProof"] = "indirect-allocation-stats"

    fill_qty = as_decimal(fill.get("quantity"), "fill.quantity")
    fill_price = as_decimal(fill.get("price"), "fill.price")
    fill_fee = as_decimal(fill.get("fee"), "fill.fee")
    report.require("成交 quantity 等于订单 quantity", fill_qty == order_qty, f"fill={fill_qty} order={order_qty}")
    report.require("成交 price 等于订单 price", fill_price == order_price, f"fill={fill_price} order={order_price}")
    report.require("成交 fee 非空且为 0（PAPER 撮合按设计记 0）", fill_fee == Decimal("0"), f"fee={fill_fee}")

    report.require(
        "持仓标的一致",
        position.get("instrumentId") == instrument_id,
        f"position={position.get('instrumentId')} expected={instrument_id}",
    )
    report.require("持仓方向为多", position.get("side") == "LONG", f"side={position.get('side')}")
    position_qty = as_decimal(position.get("quantity"), "position.quantity")
    fills_total = sum((as_decimal(item.get("quantity"), "fill.quantity") for item in fills), Decimal("0"))
    report.require(
        "持仓 quantity 等于成交数量之和",
        position_qty == fills_total and position_qty > 0,
        f"position={position_qty} fills={fills_total}",
    )
    position_avg = as_decimal(position.get("avgPrice"), "position.avgPrice")
    report.require("持仓 avgPrice 等于成交价", position_avg == fill_price, f"avg={position_avg} fill={fill_price}")
    leverage_raw = position.get("leverage")
    if leverage_raw is None:
        leverage = 2
        report.note("持仓未暴露 leverage 字段，按默认 2 倍核对保证金")
    else:
        leverage = int(leverage_raw)
    report.require("持仓杠杆在 1..10", 1 <= leverage <= 10, f"leverage={leverage}")
    margin = as_decimal(position.get("margin"), "position.margin")
    expected_margin = (position_qty * position_avg) / Decimal(leverage)
    report.require(
        "持仓 margin 等于名义额 / 杠杆",
        abs(margin - expected_margin) <= AMOUNT_TOLERANCE,
        f"margin={margin} expected={expected_margin} leverage={leverage}",
    )
    position_allocation = position.get("allocationPublicId")
    report.require(
        "持仓资金桶等于交易 allocationPublicId",
        str(position_allocation) == str(allocation_id),
        f"position={position_allocation} task={allocation_id}",
    )
    if order_allocation is None:
        # 订单响应无 allocationPublicId：用资金桶统计把订单/成交与桶绑定起来。
        stats = api.get(f"/api/v1/strategy-allocations/{allocation_id}/stats")
        report.require(
            "订单资金桶归属（间接：交易资金桶订单数 = 1）",
            int(stats.get("ordersCount", -1)) == 1,
            (
                "订单响应无 allocationPublicId 字段；"
                f"allocation {allocation_id} ordersCount={stats.get('ordersCount')}"
            ),
        )
        bucket_used = as_decimal(stats.get("usedAmount"), "allocation.usedAmount")
        bucket_allocated = as_decimal(stats.get("allocatedAmount"), "allocation.allocatedAmount")
        position_notional = position_qty * position_avg
        report.require(
            "资金桶 usedAmount 等于持仓名义额（绑定成交与桶）",
            abs(bucket_used - position_notional) <= AMOUNT_TOLERANCE,
            f"used={bucket_used} positionNotional={position_notional}",
        )
        report.require(
            "资金桶额度为交易金额 1000",
            bucket_allocated == Decimal("1000"),
            f"allocated={bucket_allocated}",
        )
    order_margin_raw = order.get("margin")
    if order_margin_raw is not None:
        order_margin = as_decimal(order_margin_raw, "order.margin")
        report.require(
            "订单 margin 等于持仓 margin",
            abs(order_margin - margin) <= AMOUNT_TOLERANCE,
            f"order={order_margin} position={margin}",
        )
    else:
        report.note("订单 margin 字段缺失；保证金已按持仓字段核对")

    cash_final = cash_after_repost
    report.require(
        "账户 cash_after == cash_before − margin",
        abs(cash_final - (cash_before_f - margin)) <= AMOUNT_TOLERANCE,
        f"cash_after={cash_final} cash_before={cash_before_f} margin={margin}",
    )
    context["amounts"] = {
        "planEntry": str(entry),
        "planQty": str(qty),
        "planStop": str(stop),
        "planTarget": str(target),
        "orderQuantity": str(order_qty),
        "orderPrice": str(order_price),
        "fillFee": str(fill_fee),
        "positionQuantity": str(position_qty),
        "positionAvgPrice": str(position_avg),
        "leverage": leverage,
        "margin": str(margin),
        "cashBefore": str(cash_before_f),
        "cashAfter": str(cash_final),
    }
    context["finishedAt"] = iso_z(utc_now())


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip():
        print(
            "[ERROR] 缺少必填环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET（与 Java 进程一致）",
            file=sys.stderr,
        )
        return 2
    report = Report()
    context: dict[str, Any] = {}
    error: str | None = None
    exit_code = 1
    started = utc_now()
    try:
        run(args, report, context)
    except EnvError as exc:
        error = str(exc)
        exit_code = 2
        print(f"[ABORT] {error}", file=sys.stderr)
    except RunFailure as exc:
        error = str(exc)
        print(f"[ABORT] {error}")
    except KeyboardInterrupt:
        error = "用户中断"
        print("[ABORT] 用户中断")
    finished = utc_now()
    summary = {
        "ok": error is None,
        "error": error,
        "startedAt": context.get("startedAt", iso_z(started)),
        "finishedAt": context.get("finishedAt", iso_z(finished)),
        "durationSec": round((finished - started).total_seconds(), 1),
        "config": context.get("config", {}),
        "freshnessGuaranteed": context.get("freshnessGuaranteed"),
        "B": context.get("B"),
        "objects": {
            key: (
                mask_email(context.get(key))
                if key == "email"
                else context.get(key)
            )
            for key in (
                "symbol",
                "instrumentId",
                "email",
                "accountPublicId",
                "indicatorPublicId",
                "strategyPublicId",
                "strategyVersionNo",
                "strategySourceSha256",
                "tradeTaskPublicId",
                "subscriptionPublicId",
                "allocationPublicId",
                "enabledAt",
                "pOpen",
                "sOpen",
                "rOpen",
                "rClose",
                "fOpen",
                "fSignalId",
                "orderPublicId",
                "orderBucketProof",
            )
        },
        "subscription": {
            "beforeEnable": context.get("subscriptionBeforeEnable"),
            "afterEnable": context.get("subscriptionAfterEnable"),
        },
        "repost": {
            "response": context.get("repostResponse"),
            "beforeRepost": context.get("beforeRepost"),
            "afterRepost": context.get("afterRepost"),
        },
        "signalPayloads": context.get("signalPayloads"),
        "barSignalsAtReset": context.get("barSignalsAtReset"),
        "signatureCheck": context.get("signatureCheck"),
        "repostResponse": context.get("repostResponse"),
        "amounts": context.get("amounts"),
        "stages": report.stages,
        "checks": report.checks,
        "notes": report.notes,
    }
    print_stage_table(report.stages)
    if args.out:
        out_dir = Path(args.out).expanduser()
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            evidence_path = out_dir / f"paper_lifecycle_{started.strftime('%Y%m%dT%H%M%SZ')}.json"
            evidence_path.write_text(
                json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"\n证据 JSON：{evidence_path}")
        except OSError as exc:
            print(f"\n[FAIL] 证据写入失败：{exc}")
            error = error or f"证据写入失败：{exc}"
            summary["ok"] = False
    failed = [check for check in report.checks if not check["ok"]]
    printable = {
        key: value
        for key, value in summary.items()
        if key not in ("checks",)
    }
    printable["checksSummary"] = {
        "total": len(report.checks),
        "failed": len(failed),
    }
    print("\nJSON 汇总：")
    print(json.dumps(printable, ensure_ascii=False, indent=2))
    print()
    if error is not None or failed:
        for check in failed:
            print(f"[FAIL] {check['name']}: {check['detail']}")
        print("RESULT: FAIL")
        return exit_code
    print("RESULT: PASS（复位后首次有效上穿唯一成交，复投仍一单，金额核对全部通过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
