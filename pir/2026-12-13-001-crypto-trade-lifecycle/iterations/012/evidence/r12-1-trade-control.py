#!/usr/bin/env python3
"""R12-1 交易运行控制（AC-4）+ F-07/F-08/F-09 端到端证据脚本。

模式：
  --preflight   只读核对隔离栈健康、pid 文件与 ownership.env 归属（不启停进程）
  --smoke       仅执行 setup 阶段（注册/账户/指标/策略/预热/交易/开启/冻结/解冻/关闭）
  默认          共享时钟三场景时间线（真实 HTTP API + 真实 runner + Java 轮询器 + 撮合 worker）

只通过正式 HTTP API 建数据；只允许通过包装脚本的 ownership 核对 helper 停/启
execution engine；不打印或保存任何密钥、口令、令牌；邮箱用 mask_email 脱敏。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import string
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable

import runpy

REPO = Path("/root/workspace/projects/trade-pulse")
HELPER = REPO / "scripts/e2e/paper_lifecycle_check.py"
HERE = Path(__file__).resolve().parent
WRAPPER = HERE / "r12-1-trade-control.sh"
BAR = timedelta(minutes=5)
INTERVAL = "5m"
AMOUNT_TOLERANCE = Decimal("1e-8")
BUCKET_TOLERANCE = Decimal("1e-6")
FREEZE_REASON = "暂停观察（R12 验证）"
FROZEN_NOTE = "账户已冻结，未自动执行"
_START = datetime.now(timezone.utc)

mod = runpy.run_path(str(HELPER), run_name="r6_helpers")
ApiClient = mod["ApiClient"]
IngestClient = mod["IngestClient"]
make_candle = mod["make_candle"]
fetch_page = mod["fetch_page"]
snapshot = mod["snapshot"]
iso_z = mod["iso_z"]
floor_boundary = mod["floor_boundary"]
mask_email = mod["mask_email"]
poll_until = mod["poll_until"]
INDICATOR_SOURCE = mod["INDICATOR_SOURCE"]
STRATEGY_SOURCE_TEMPLATE = mod["STRATEGY_SOURCE_TEMPLATE"]
find_subscriptions = mod["find_subscriptions"]
subscription_evidence = mod["subscription_evidence"]
collect_repost_snapshot = mod["collect_repost_snapshot"]
compare_repost_snapshots = mod["compare_repost_snapshots"]
account_cash = mod["account_cash"]
HttpError = mod["HttpError"]
RunFailure = mod["RunFailure"]
parse_instant = mod["parse_instant"]
as_decimal = mod["as_decimal"]

TASKS_PATH = "/api/v1/trade-tasks"
CLOSES = {-6: 100, -5: 100, -4: 100, -3: 100, -2: 100, -1: 100,
          0: 90, 1: 112, 2: 113, 3: 114, 4: 115, 5: 116, 6: 117}


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def say(message: str) -> None:
    print(f"{iso_z(now_utc())} {message}", flush=True)


def same_instant(value: Any, moment: datetime) -> bool:
    try:
        return parse_instant(value) == moment
    except (TypeError, ValueError):
        return False


def dec_text(value: Decimal) -> str:
    return format(value, "f")


def dec_or_none(value: Any) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None


class Report:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.notes: list[str] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        entry = {"name": name, "ok": bool(ok), "detail": detail}
        self.checks.append(entry)
        suffix = f": {detail}" if detail else ""
        say(f"[{'PASS' if ok else 'FAIL'}] {name}{suffix}")
        return bool(ok)

    def require(self, name: str, ok: bool, detail: str = "") -> None:
        if not self.check(name, ok, detail):
            raise RunFailure(f"{name}{': ' + detail if detail else ''}")

    def note(self, text: str) -> None:
        self.notes.append(text)
        say(f"[note] {text}")

    def failed(self) -> list[dict[str, Any]]:
        return [c for c in self.checks if not c["ok"]]


class LogTail:
    """持续读取脚本启动后追加的 Java 日志行。"""

    def __init__(self, path: str) -> None:
        self.path = Path(path).expanduser() if path else None
        self.offset = 0
        self.lines: list[str] = []
        self._partial = ""
        if self.path and self.path.exists():
            self.offset = self.path.stat().st_size

    def poll_new(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            size = self.path.stat().st_size
            if size < self.offset:
                self.offset = 0
                self._partial = ""
            with self.path.open("rb") as handle:
                handle.seek(self.offset)
                chunk = handle.read()
            self.offset += len(chunk)
        except OSError:
            return
        if not chunk:
            return
        text = self._partial + chunk.decode("utf-8", "replace")
        parts = text.split("\n")
        self._partial = parts.pop()
        self.lines.extend(parts)

    def skip_map(self) -> dict[int, str]:
        mapping: dict[int, str] = {}
        pat = re.compile(r"信号 #(\d+) 跳过自动交易 (SIGNAL_STALE|SIGNAL_BEFORE_TASK_ENABLED)")
        for line in self.lines:
            for match in pat.finditer(line):
                mapping[int(match.group(1))] = match.group(2)
        return mapping

    def wait_skip_for(self, signal_ids: list[int], timeout: float) -> dict[int, str]:
        deadline = time.monotonic() + timeout
        while True:
            self.poll_new()
            mapping = self.skip_map()
            if all(sid in mapping for sid in signal_ids):
                return mapping
            if time.monotonic() >= deadline:
                return mapping
            time.sleep(1.0)

    def skip_lines(self) -> list[str]:
        return [line for line in self.lines if "跳过自动交易" in line][-80:]


def call_raw(api: Any, method: str, path: str, payload: Any = None) -> tuple[int, Any]:
    try:
        return api.call(method, path, payload)
    except HttpError as exc:
        body_text = getattr(exc, "body", "") or ""
        try:
            parsed: Any = json.loads(body_text) if body_text else None
        except json.JSONDecodeError:
            parsed = {"raw": body_text[:500]}
        return int(getattr(exc, "status", 0)), parsed


def error_msg(body: Any) -> str:
    if not isinstance(body, dict):
        return str(body)[:300]
    parts = [str(body.get(k)) for k in ("code", "message", "messageZh") if body.get(k)]
    return " | ".join(parts)[:500]


def summarize_precheck(status: int, body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        return {"httpStatus": status, "raw": str(body)[:300]}
    checks = []
    for item in body.get("checks") or []:
        if isinstance(item, dict):
            checks.append({
                "code": item.get("code"),
                "pass": item.get("pass"),
                "blocking": item.get("blocking"),
                "detail": item.get("detail"),
            })
    return {
        "httpStatus": status,
        "allowed": body.get("allowed"),
        "tokenPresent": bool(body.get("orderToken")),
        "riskTier": body.get("riskTier"),
        "equity": body.get("equity"),
        "notional": body.get("notional"),
        "margin": body.get("margin"),
        "checks": checks,
        "blockingFailures": [
            c for c in checks if c.get("pass") is False and c.get("blocking") is True
        ],
        "suggestions": body.get("suggestions"),
    }


def wait_until(moment: datetime, label: str) -> None:
    delta = (moment - now_utc()).total_seconds()
    if delta > 0:
        say(f"[wait] 等待 {delta:.0f}s 到 {iso_z(moment)}（{label}）")
        time.sleep(delta)
    elif delta < -2:
        say(f"[late] 已超过计划时刻 {-delta:.0f}s（{label}），立即执行")


def step(ctx: dict[str, Any], name: str, detail: str = "") -> None:
    entry = {"at": iso_z(now_utc()), "step": name, "detail": detail}
    ctx.setdefault("timeline", []).append(entry)
    suffix = f"：{detail}" if detail else ""
    say(f"[step] {name}{suffix}")


def safe_step(report: Report, name: str, fn: Callable[[], None]) -> None:
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 — 每个调度步骤独立，失败后继续
        report.check(f"{name} 步骤异常终止", False, f"{type(exc).__name__}: {exc}"[:800])


def poll_value(description: str, probe: Callable[[], Any], timeout: float) -> Any:
    try:
        return poll_until(description, probe, timeout)
    except RunFailure:
        return None


# ---------------------------------------------------------------------------
# 文件 / 进程只读检查（preflight 与清理用）
# ---------------------------------------------------------------------------


def read_ownership(run_dir: Path) -> dict[str, str]:
    path = run_dir / "ownership.env"
    result: dict[str, str] = {}
    if not path.exists():
        return result
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                key, _, value = line.partition("=")
                result[key.strip()] = value.strip()
    except OSError:
        pass
    return result


def proc_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def proc_starttime(pid: int) -> str | None:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        rest = raw.rsplit(")", 1)[1].split()
        return rest[19] if len(rest) > 19 else None
    except (OSError, IndexError):
        return None


def proc_cmdline(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
    except OSError:
        return ""


def read_pid(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        return int(text) if text.isdigit() else None
    except OSError:
        return None


def http_get_json(url: str, timeout: float = 5.0) -> tuple[int, Any]:
    request = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(response.status)
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", "replace")[:300]
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc)
    try:
        return status, json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return status, raw[:300]


def run_wrapper(subcommand: str, timeout: float = 120.0) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["bash", str(WRAPPER), subcommand],
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=str(REPO),
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_kv_lines(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip()
    return out


# ---------------------------------------------------------------------------
# API 操作
# ---------------------------------------------------------------------------


def new_instrument_keys() -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for key in ("X1", "X2", "X3"):
        symbol = "PIR12" + "".join(
            secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5)
        ) + "USDT"
        result[key] = {"symbol": symbol, "instrumentId": f"BINANCE:SPOT:{symbol}"}
    return result


def create_account(api: Any, name: str, report: Report, label: str) -> dict[str, Any] | None:
    status, body = call_raw(api, "POST", "/api/v1/accounts", {
        "category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE",
        "name": name, "cash": "10000",
    })
    report.check(
        f"{label} POST /api/v1/accounts 返回 201",
        status == 201 and isinstance(body, dict) and bool(body.get("publicId")),
        f"status={status} body={json.dumps(body, ensure_ascii=False)[:300]}",
    )
    if not isinstance(body, dict):
        return None
    cash = dec_or_none(body.get("cash"))
    report.check(
        f"{label} 账户字段 CRYPTO/PAPER/BINANCE/ACTIVE/cash=10000",
        body.get("category") == "CRYPTO"
        and body.get("mode") == "PAPER"
        and body.get("venue") == "BINANCE"
        and body.get("status") == "ACTIVE"
        and cash == Decimal("10000"),
        json.dumps({k: body.get(k) for k in ("category", "mode", "venue", "status", "cash")}, ensure_ascii=False),
    )
    return body


def create_indicator(api: Any, name: str, report: Report) -> str | None:
    status, body = call_raw(api, "POST", "/api/v1/custom-indicators", {
        "name": name, "description": "三期均线（R12 AC-4 证据）", "sourceText": INDICATOR_SOURCE,
    })
    ok = (
        status == 201
        and isinstance(body, dict)
        and body.get("status") == "ACTIVE"
        and body.get("overlay") is True
        and int(body.get("warmup", -1)) == 3
        and bool(body.get("publicId"))
    )
    report.check(
        "POST /api/v1/custom-indicators 返回 201（ACTIVE/overlay/warmup=3/publicId）",
        ok,
        json.dumps(
            {k: body.get(k) for k in ("publicId", "status", "overlay", "warmup", "lastError")}
            if isinstance(body, dict) else body,
            ensure_ascii=False,
        )[:400],
    )
    return body.get("publicId") if isinstance(body, dict) else None


def create_strategy(
    api: Any, name: str, indicator_name: str, report: Report, label: str
) -> dict[str, Any] | None:
    source = STRATEGY_SOURCE_TEMPLATE.replace("__INDICATOR_NAME__", indicator_name)
    status, body = call_raw(api, "POST", "/api/v1/strategies", {
        "name": name, "assetClass": "CRYPTO", "dialect": "PYTHON", "sourceText": source,
    })
    ok = status == 201 and isinstance(body, dict) and body.get("status") == "ACTIVE" and bool(body.get("publicId"))
    report.check(
        f"{label} POST /api/v1/strategies 返回 201（ACTIVE/publicId）",
        ok,
        json.dumps(
            {k: body.get(k) for k in ("publicId", "status", "name")} if isinstance(body, dict) else body,
            ensure_ascii=False,
        )[:300],
    )
    return body if isinstance(body, dict) else None


def ingest_batch(
    ingest: Any, candles: list[dict[str, Any]], report: Report, label: str,
    expect_changed: int | None = None, expect_unchanged: int | None = None,
) -> dict[str, Any] | None:
    status, payload = ingest.candles(candles)
    ok = status == 200 and isinstance(payload, dict) and int(payload.get("received", -1)) == len(candles)
    if expect_changed is not None:
        ok = ok and int(payload.get("changed", -1)) == expect_changed
    if expect_unchanged is not None:
        ok = ok and int(payload.get("unchanged", -1)) == expect_unchanged
    detail = json.dumps(
        {k: payload.get(k) for k in ("received", "changed", "unchanged")}
        if isinstance(payload, dict) else payload,
        ensure_ascii=False,
    )[:300]
    report.check(f"{label} 签名摄入返回 200 且计数符合", ok, f"status={status} {detail}")
    return payload if isinstance(payload, dict) else None


def create_trade(
    api: Any, account_id: str, strategy_id: str, instrument_id: str,
    execution_mode: str, name: str, report: Report, label: str,
) -> dict[str, Any] | None:
    status, body = call_raw(api, "POST", TASKS_PATH, {
        "accountPublicId": account_id,
        "strategyPublicId": strategy_id,
        "instrumentId": instrument_id,
        "interval": INTERVAL,
        "amount": "1000",
        "executionMode": execution_mode,
        "name": name,
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.check(
        f"{label} POST /api/v1/trade-tasks 返回 201",
        ok,
        f"status={status} body={json.dumps(body, ensure_ascii=False)[:300]}",
    )
    if not isinstance(body, dict):
        return None
    report.check(
        f"{label} 新交易默认关闭（enabled=false/status=OFF/ordersCount=0）",
        body.get("enabled") is False
        and body.get("status") == "OFF"
        and int(body.get("ordersCount", -1)) == 0
        and body.get("executionMode") == execution_mode
        and body.get("accountPublicId") == account_id
        and body.get("strategyPublicId") == strategy_id
        and body.get("instrumentId") == instrument_id
        and body.get("interval") == INTERVAL,
        json.dumps(
            {k: body.get(k) for k in ("enabled", "status", "ordersCount", "executionMode", "allocationPublicId")},
            ensure_ascii=False,
        ),
    )
    return body


def enable_trade(api: Any, task_id: str, report: Report, label: str) -> dict[str, Any] | None:
    status, body = call_raw(api, "POST", f"{TASKS_PATH}/{task_id}/enable", {})
    task = body.get("task") if isinstance(body, dict) else None
    ok = (
        status == 200
        and isinstance(body, dict)
        and body.get("ok") is True
        and isinstance(task, dict)
        and task.get("status") == "RUNNING"
        and task.get("enabled") is True
        and bool(task.get("allocationPublicId"))
        and task.get("pauseReason") is None
    )
    report.check(
        f"{label} enable 返回 200（ok=true, RUNNING, enabled=true, allocation 非空）",
        ok,
        json.dumps(
            {
                "ok": body.get("ok") if isinstance(body, dict) else None,
                "task": {k: task.get(k) for k in ("status", "enabled", "pauseReason", "allocationPublicId")}
                if isinstance(task, dict) else None,
                "failures": body.get("failures") if isinstance(body, dict) else None,
            },
            ensure_ascii=False,
        )[:500],
    )
    return body if isinstance(body, dict) and ok else None


def verify_subscription(
    api: Any, strategy_id: str, instrument_id: str, account_id: str,
    allocation_id: str | None, report: Report, label: str,
    expect_status: str, expect_mode: str,
) -> dict[str, Any] | None:
    subs = find_subscriptions(api, strategy_id, instrument_id, INTERVAL)
    if len(subs) != 1:
        report.check(
            f"{label} 找到唯一订阅",
            False,
            f"matches={len(subs)} strategy={strategy_id} instrument={instrument_id}",
        )
        return None
    sub = subs[0]
    ev = subscription_evidence(sub)
    execution = ev.get("execution") or {}
    ok = ev.get("status") == expect_status and execution.get("mode") == expect_mode
    if expect_status == "ACTIVE":
        ok = ok and (
            str(execution.get("accountPublicId")) == str(account_id)
            and str(execution.get("allocationPublicId")) == str(allocation_id)
        )
    report.check(
        f"{label} 订阅 {expect_status}/{expect_mode}",
        ok,
        json.dumps(ev, ensure_ascii=False)[:400],
    )
    return ev


def get_diagnosis(api: Any, task_id: str) -> dict[str, Any]:
    body = api.get(f"{TASKS_PATH}/{task_id}/diagnosis")
    return body if isinstance(body, dict) else {}


def diag_entry(diag: dict[str, Any], code: str) -> dict[str, Any] | None:
    for item in diag.get("checks") or []:
        if isinstance(item, dict) and item.get("code") == code:
            return item
    return None


def diag_text(diag: dict[str, Any]) -> str:
    return "; ".join(
        f"{c.get('code')}={c.get('level')}:{c.get('message')}"
        for c in (diag.get("checks") or []) if isinstance(c, dict)
    )[:600]


def get_logs(api: Any, task_id: str) -> list[dict[str, Any]]:
    page = fetch_page(api, task_id, "logs")
    return [item for item in (page.get("items") or []) if isinstance(item, dict)]


def logs_match(logs: list[dict[str, Any]], event: str | None = None,
               message_contains: str | None = None, level: str | None = None) -> list[dict[str, Any]]:
    hits = []
    for item in logs:
        if event is not None and item.get("event") != event:
            continue
        if level is not None and item.get("level") != level:
            continue
        if message_contains is not None and message_contains not in str(item.get("message") or ""):
            continue
        hits.append(item)
    return hits


def get_task(api: Any, task_id: str) -> dict[str, Any]:
    body = api.get(f"{TASKS_PATH}/{task_id}")
    return body if isinstance(body, dict) else {}


def trade_counts(api: Any, task_id: str, account_id: str) -> dict[str, Any]:
    """受影响交易的计数快照：计划按状态、订单按状态、成交、持仓、现金。"""
    snap = snapshot(api, task_id)
    plans_by: dict[str, int] = {}
    for plan in snap["plans"]["items"]:
        key = str(plan.get("status"))
        plans_by[key] = plans_by.get(key, 0) + 1
    orders_by: dict[str, int] = {}
    for order in snap["orders"]["items"]:
        key = str(order.get("status"))
        orders_by[key] = orders_by.get(key, 0) + 1
    return {
        "plansByStatus": dict(sorted(plans_by.items())),
        "plans": snap["plans"]["total"],
        "ordersByStatus": dict(sorted(orders_by.items())),
        "orders": snap["orders"]["total"],
        "fills": snap["fills"]["total"],
        "positions": snap["positions"]["total"],
        "cash": dec_text(account_cash(api, account_id)),
    }


def counts_detail(before: dict[str, Any], after: dict[str, Any]) -> str:
    return json.dumps({"before": before, "after": after}, ensure_ascii=False, sort_keys=True)[:900]


def fetch_shadow_orders_tab(api: Any, task_id: str) -> dict[str, Any]:
    """交易明细页「影子订单」页签实际调用的接口：GET /api/v1/trade-tasks/{id}/shadow-orders?page=0&size=20。"""
    page = api.get(f"{TASKS_PATH}/{task_id}/shadow-orders?page=0&size=20")
    if not isinstance(page, dict):
        raise RunFailure(f"/shadow-orders 返回类型异常：{type(page).__name__}")
    return {
        "items": page.get("items") or [],
        "page": page.get("page"),
        "size": page.get("size"),
        "total": page.get("total"),
    }


def shadow_list_has_detail(shadow_orders: dict[str, Any], detail: str) -> bool:
    return any(
        isinstance(row, dict) and str(row.get("reasonDetail") or "") == detail
        for row in (shadow_orders.get("items") or [])
    )


def shadow_list_has_text(shadow_orders: dict[str, Any], needle: str) -> bool:
    return any(
        isinstance(row, dict)
        and any(needle in str(v or "") for v in (row.get("reason"), row.get("reasonDetail")))
        for row in (shadow_orders.get("items") or [])
    )


def diagnosis_snapshot(api: Any, task_id: str) -> dict[str, Any]:
    """诊断快照 + 页面回放所需交易视图 + 影子订单页签接口响应。"""
    diag = get_diagnosis(api, task_id)
    task = get_task(api, task_id)
    shadow_orders = fetch_shadow_orders_tab(api, task_id)
    return {
        "status": diag.get("status"),
        "checks": diag.get("checks"),
        "recentFlow": diag.get("recentFlow"),
        "tradeView": {
            "status": task.get("status"),
            "enabled": task.get("enabled"),
            "pauseReason": task.get("pauseReason"),
            "accountStatus": task.get("accountStatus"),
        },
        "shadowOrders": shadow_orders,
        "capturedAt": iso_z(now_utc()),
    }


def fresh_plan_token(api: Any, plan_id: str, account_id: str, ctx: dict[str, Any], key: str) -> str:
    """按计划参数重新预检签发 token（不落盘）；预检未签发时返回占位串（状态校验先于令牌校验）。"""
    plan_raw, input_map, computed_map = get_plan_from_page(api, account_id, plan_id)
    pre_body = build_precheck_body(plan_raw, input_map, computed_map, account_id)
    ctx.setdefault("precheckBodies", {})[key] = {
        "planInput": input_map, "planComputed": computed_map, "precheckBody": pre_body,
    }
    pre_status, pre_resp = run_precheck(api, pre_body)
    ctx.setdefault("prechecks", {})[key] = summarize_precheck(pre_status, pre_resp)
    token = pre_resp.get("orderToken") if isinstance(pre_resp, dict) else None
    return token if isinstance(token, str) and token else "status-check-only"


def get_plan_from_page(api: Any, account_id: str, plan_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """按仓位页 loadPlans 的方式取计划（用户计划列表），回退到单条 GET。"""
    plan_raw: dict[str, Any] | None = None
    try:
        page = api.get("/api/v1/position-plans?page=0&size=100")
        for item in (page.get("items") if isinstance(page, dict) else []) or []:
            if isinstance(item, dict) and item.get("publicId") == plan_id:
                plan_raw = item
                break
    except Exception:  # noqa: BLE001
        plan_raw = None
    if plan_raw is None:
        plan_raw = api.get(f"/api/v1/position-plans/{plan_id}")
    input_map = json.loads(plan_raw.get("input") or "{}")
    computed_map = json.loads(plan_raw.get("computed") or "{}")
    return plan_raw, input_map, computed_map


def build_precheck_body(plan_raw: dict[str, Any], input_map: dict[str, Any],
                        computed_map: dict[str, Any], account_id: str) -> dict[str, Any]:
    body: dict[str, Any] = {
        "accountPublicId": plan_raw.get("accountPublicId") or account_id,
        "instrumentId": plan_raw.get("instrumentId"),
        "side": "LONG" if input_map.get("side") == "LONG" else "SHORT",
        "qty": str(computed_map.get("qty") or "0"),
        "entry": str(input_map.get("entry") or ""),
    }
    if input_map.get("stop") is not None:
        body["stop"] = str(input_map.get("stop"))
    if input_map.get("leverage") is not None:
        body["leverage"] = int(input_map.get("leverage"))
    if input_map.get("period") is not None:
        body["period"] = str(input_map.get("period"))
    return body


def run_precheck(api: Any, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    status, result = call_raw(api, "POST", "/api/v1/risk/precheck", body)
    if not isinstance(result, dict):
        result = {"raw": result}
    return status, result


def approve_plan(api: Any, plan_id: str) -> tuple[int, Any]:
    return call_raw(api, "POST", f"/api/v1/position-plans/{plan_id}/approve", None)


def execute_plan(api: Any, plan_id: str, token: str) -> tuple[int, Any]:
    return call_raw(api, "POST", f"/api/v1/position-plans/{plan_id}/execute", {"orderToken": token})


def freeze_account(api: Any, account_id: str, report: Report, label: str) -> dict[str, Any] | None:
    status, body = call_raw(api, "POST", f"/api/v1/accounts/{account_id}/freeze", {
        "reason": FREEZE_REASON, "cancelOpenOrders": True,
    })
    ok = (
        status == 200
        and isinstance(body, dict)
        and body.get("status") == "FROZEN"
        and int(body.get("cancelledOrders", -1)) == 0
        and body.get("frozenReason") == FREEZE_REASON
    )
    report.check(
        f"{label} freeze 返回 200（status=FROZEN, cancelledOrders=0, frozenReason 一致）",
        ok,
        json.dumps(
            {k: body.get(k) for k in ("status", "frozenReason", "frozenAt", "cancelledOrders", "liveOpenOrders")}
            if isinstance(body, dict) else body,
            ensure_ascii=False,
        )[:400],
    )
    return body if isinstance(body, dict) else None


def unfreeze_account(api: Any, account_id: str, report: Report, label: str) -> dict[str, Any] | None:
    status, body = call_raw(api, "POST", f"/api/v1/accounts/{account_id}/unfreeze", None)
    ok = status == 200 and isinstance(body, dict) and body.get("status") == "ACTIVE"
    report.check(
        f"{label} unfreeze 返回 200（status=ACTIVE）",
        ok,
        f"status={status} body={json.dumps(body, ensure_ascii=False)[:300] if isinstance(body, dict) else str(body)[:300]}",
    )
    return body if isinstance(body, dict) else None


def disable_trade(api: Any, task_id: str) -> tuple[int, Any]:
    return call_raw(api, "POST", f"{TASKS_PATH}/{task_id}/disable", {"closePositions": False})


def get_execution_mode(api: Any, account_id: str, instrument_id: str,
                       strategy_numeric_id: Any | None) -> tuple[int, Any, str]:
    query = f"accountPublicId={account_id}&instrumentId={instrument_id}"
    if strategy_numeric_id is not None:
        query += f"&strategyId={strategy_numeric_id}"
    status, body = call_raw(api, "GET", f"/api/v1/execution-modes?{query}")
    return status, body, query


def bucket_stats(api: Any, allocation_id: str) -> dict[str, Any]:
    body = api.get(f"/api/v1/strategy-allocations/{allocation_id}/stats")
    return body if isinstance(body, dict) else {}


def stage_summary(api: Any, task_id: str, account_id: str) -> dict[str, Any]:
    snap = snapshot(api, task_id)
    cash = account_cash(api, account_id)
    positions = snap["positions"]["items"]
    pos_qty = Decimal("0")
    pos_margin = Decimal("0")
    for pos in positions:
        q = dec_or_none(pos.get("quantity"))
        m = dec_or_none(pos.get("margin"))
        if q:
            pos_qty += q
        if m:
            pos_margin += m
    return {
        "signals": snap["signals"]["total"],
        "plans": snap["plans"]["total"],
        "orders": snap["orders"]["total"],
        "fills": snap["fills"]["total"],
        "positions": snap["positions"]["total"],
        "shadows": snap["shadow-orders"]["total"],
        "cash": dec_text(cash),
        "positionQty": dec_text(pos_qty),
        "positionMargin": dec_text(pos_margin),
        "planStatuses": [p.get("status") for p in snap["plans"]["items"]],
        "orderStatuses": [o.get("status") for o in snap["orders"]["items"]],
        "shadowReasons": [s.get("reason") for s in snap["shadow-orders"]["items"]],
    }


def record_stage(ctx: dict[str, Any], label: str) -> None:
    api = ctx.get("api")
    objects = ctx.get("objects") or {}
    if api is None:
        return
    entry: dict[str, Any] = {"at": iso_z(now_utc()), "label": label, "trades": {}}
    brief: dict[str, Any] = {}
    for key in ("T1", "T2", "T3"):
        trade = (objects.get("trades") or {}).get(key)
        if not trade:
            continue
        try:
            summary = stage_summary(api, trade["publicId"], trade["accountPublicId"])
            entry["trades"][key] = summary
            brief[key] = {
                k: summary[k] for k in ("signals", "plans", "orders", "fills", "positions", "shadows", "cash")
            }
        except Exception as exc:  # noqa: BLE001
            entry["trades"][key] = {"error": str(exc)[:200]}
    ctx.setdefault("stages", []).append(entry)
    say(f"[stage] {label}: {json.dumps(brief, ensure_ascii=False)}")


def check_attribution(
    report: Report, label: str, api: Any,
    task_id: str, account_id: str, strategy_id: str, instrument_id: str,
    allocation_id: str, plan: dict[str, Any], order: dict[str, Any], fill: dict[str, Any],
    position: dict[str, Any], cash: Decimal, expected_auto: bool,
    expected_bucket_orders: int, expected_position_count: int,
    expected_signal_id: Any = None, expected_order_quantity: Decimal | None = None,
    check_plan_qty: bool = True, plan_qty: Decimal | None = None,
) -> None:
    trade_detail = get_task(api, task_id)
    report.check(
        f"{label} 交易详情归属资金桶",
        str(trade_detail.get("allocationPublicId")) == str(allocation_id),
        f"task={trade_detail.get('allocationPublicId')} expected={allocation_id}",
    )
    report.check(
        f"{label} 计划状态 EXECUTED 且关联订单",
        plan.get("status") == "EXECUTED"
        and plan.get("orderPublicId") is not None
        and str(plan.get("orderPublicId")) == str(order.get("publicId")),
        f"plan={plan.get('publicId')} status={plan.get('status')} order={plan.get('orderPublicId')}",
    )
    report.check(
        f"{label} 唯一/对应订单 FILLED 且归属一致",
        order.get("status") == "FILLED"
        and order.get("autoExecuted") is expected_auto
        and order.get("side") == "BUY"
        and order.get("mode") == "PAPER"
        and str(order.get("accountPublicId")) == str(account_id)
        and order.get("instrumentId") == instrument_id
        and str(order.get("strategyPublicId")) == str(strategy_id),
        json.dumps(
            {k: order.get(k) for k in ("publicId", "status", "autoExecuted", "side", "mode",
                                       "accountPublicId", "instrumentId", "strategyPublicId",
                                       "direction", "positionEffect", "leverage", "orderSource")},
            ensure_ascii=False,
        )[:500],
    )
    signal_link = order.get("signal") or {}
    if expected_signal_id is not None:
        report.check(
            f"{label} 订单关联信号 id 正确",
            signal_link.get("id") == expected_signal_id,
            f"order.signal.id={signal_link.get('id')} expected={expected_signal_id}",
        )
    report.check(
        f"{label} 成交归属订单且数量价格一致",
        str(fill.get("orderPublicId")) == str(order.get("publicId"))
        and as_decimal(fill.get("quantity"), "fill.quantity") == as_decimal(order.get("quantity"), "order.quantity")
        and as_decimal(fill.get("price"), "fill.price") == as_decimal(order.get("price"), "order.price")
        and dec_or_none(fill.get("fee")) == Decimal("0"),
        json.dumps(fill, ensure_ascii=False)[:400],
    )
    order_qty = as_decimal(order.get("quantity"), "order.quantity")
    if check_plan_qty:
        pq = plan_qty if plan_qty is not None else dec_or_none(plan.get("qty"))
        report.check(
            f"{label} 数量一致（计划/订单/成交/持仓）",
            pq is not None
            and pq == order_qty
            and as_decimal(fill.get("quantity"), "fill.quantity") == pq
            and as_decimal(position.get("quantity"), "position.quantity") == pq,
            f"plan={pq} order={order_qty} fill={fill.get('quantity')} position={position.get('quantity')}",
        )
    position_ok = (
        str(position.get("allocationPublicId")) == str(allocation_id)
        and position.get("instrumentId") == instrument_id
        and position.get("side") == "LONG"
    )
    if expected_position_count == 1:
        position_ok = position_ok and (
            as_decimal(position.get("quantity"), "position.quantity") == order_qty
            and as_decimal(position.get("avgPrice"), "position.avgPrice")
            == as_decimal(order.get("price"), "order.price")
        )
    report.check(
        f"{label} 持仓归属本交易资金桶且方向/数量均价正确",
        position_ok,
        json.dumps(
            {k: position.get(k) for k in ("instrumentId", "quantity", "avgPrice", "side",
                                          "leverage", "margin", "allocationPublicId")},
            ensure_ascii=False,
        )[:400],
    )
    stats = bucket_stats(api, allocation_id)
    report.check(
        f"{label} 资金桶统计 ordersCount/allocatedAmount/usedAmount 一致",
        str(stats.get("publicId")) == str(allocation_id)
        and int(stats.get("ordersCount", -1)) == expected_bucket_orders
        and dec_or_none(stats.get("allocatedAmount")) == Decimal("1000")
        and dec_or_none(stats.get("usedAmount")) is not None
        and abs(
            dec_or_none(stats.get("usedAmount"))
            - as_decimal(position.get("quantity"), "position.quantity")
            * as_decimal(position.get("avgPrice"), "position.avgPrice")
        ) <= BUCKET_TOLERANCE,
        json.dumps(
            {k: stats.get(k) for k in ("publicId", "allocatedAmount", "usedAmount", "ordersCount")},
            ensure_ascii=False,
        ),
    )
    margin = dec_or_none(position.get("margin"))
    delta = cash + (margin if margin is not None else Decimal("0")) - Decimal("10000")
    report.check(
        f"{label} 账务恒等式 cash + position margin == 10000（容差 1e-8）",
        margin is not None and abs(delta) <= AMOUNT_TOLERANCE,
        f"cash={dec_text(cash)} margin={dec_text(margin) if margin is not None else None} delta={delta}",
    )


def find_by_id(items: list[dict[str, Any]], public_id: Any) -> dict[str, Any] | None:
    for item in items:
        if isinstance(item, dict) and str(item.get("publicId")) == str(public_id):
            return item
    return None


def find_signal_by_bar(items: list[dict[str, Any]], moment: datetime) -> dict[str, Any] | None:
    for item in items:
        if isinstance(item, dict) and same_instant(item.get("barTime"), moment):
            return item
    return None


def context_plan_summary(plan_raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "publicId": plan_raw.get("publicId"),
        "accountPublicId": plan_raw.get("accountPublicId"),
        "instrumentId": plan_raw.get("instrumentId"),
        "status": plan_raw.get("status"),
        "origin": plan_raw.get("origin"),
        "executionMode": plan_raw.get("executionMode"),
        "executionNote": plan_raw.get("executionNote"),
        "orderPublicId": plan_raw.get("orderPublicId"),
        "approvedBy": plan_raw.get("approvedBy"),
        "approvedAt": plan_raw.get("approvedAt"),
        "expiresAt": plan_raw.get("expiresAt"),
        "strategyId": plan_raw.get("strategyId"),
    }


# ---------------------------------------------------------------------------
# setup（smoke 与 full 共用）
# ---------------------------------------------------------------------------


def build_objects(
    api: Any, ingest: Any, report: Report, ctx: dict[str, Any],
    symbols: dict[str, dict[str, str]], warmup_candles: dict[str, list[dict[str, Any]]],
    unfreeze_in_setup: bool = True,
) -> None:
    objects = ctx.setdefault("objects", {})
    objects["instruments"] = symbols
    run_tag = _START.strftime("%H%M%S")
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))
    email = f"pir-r12-{_START.strftime('%Y%m%d%H%M%S')}-{suffix}@tradepulse.local"
    password = "Pir-R12-pass-" + secrets.token_hex(8)
    status, payload = api.register(email, password)
    report.check(
        "注册新用户返回 201 且 token 已安装",
        status == 201 and bool(api.access_token) and bool(api.refresh_token),
        f"status={status} email={mask_email(email)}",
    )
    objects["user"] = {"email": mask_email(email)}
    say(f"[ok] 注册用户：{mask_email(email)}")

    accounts: dict[str, Any] = {}
    for key in ("A1", "A2", "A3"):
        symbol = symbols[f"X{key[1]}"]["symbol"]
        acc = create_account(api, f"R12 {key} {symbol} {run_tag}", report, key)
        if acc is None:
            raise RunFailure(f"{key} 账户创建失败")
        accounts[key] = acc
    objects["accounts"] = {
        key: {"publicId": acc.get("publicId"), "cash": acc.get("cash")}
        for key, acc in accounts.items()
    }
    say(f"[ok] 账户：A1={accounts['A1'].get('publicId')} A2={accounts['A2'].get('publicId')} A3={accounts['A3'].get('publicId')}")

    # 分仓配置：正式 API 调整 satellite 到 40%（core 50/reserve 10/leverage 2/MEDIUM 不变），
    # 使 1000 资金桶（桶权益口径 1000）的 SATELLITE 层上限为 1000×0.8×40% = 320，
    # 能容纳 T3 两笔约 142.86 名义成交；风险与资金规则保持不变。
    allocation_configs: dict[str, Any] = {}
    allocation_request = {
        "corePct": "50", "satellitePct": "40", "reservePct": "10",
        "leverage": 2, "riskTier": "MEDIUM",
    }
    for key in ("A1", "A2", "A3"):
        alloc_endpoint = f"/api/v1/positions/allocation?accountPublicId={accounts[key]['publicId']}"
        before_status, before_body = call_raw(api, "GET", alloc_endpoint)
        before_layers = (before_body.get("layers") if isinstance(before_body, dict) else None) or []
        before_config = {
            "httpStatus": before_status,
            "riskTier": before_body.get("riskTier") if isinstance(before_body, dict) else None,
            "leverage": before_body.get("leverage") if isinstance(before_body, dict) else None,
            "layers": [
                {"layer": l.get("layer"), "pct": l.get("pct"), "capNotional": l.get("capNotional")}
                for l in before_layers if isinstance(l, dict)
            ],
        }
        em_status, em_body = call_raw(api, "PUT", alloc_endpoint, allocation_request)
        layers = (em_body.get("layers") if isinstance(em_body, dict) else None) or []
        sat = next((l for l in layers if isinstance(l, dict) and l.get("layer") == "SATELLITE"), {})
        after_config = {
            "httpStatus": em_status,
            "riskTier": em_body.get("riskTier") if isinstance(em_body, dict) else None,
            "leverage": em_body.get("leverage") if isinstance(em_body, dict) else None,
            "layers": [
                {"layer": l.get("layer"), "pct": l.get("pct"), "capNotional": l.get("capNotional")}
                for l in layers if isinstance(l, dict)
            ],
        }
        report.check(
            f"{key} 分仓配置更新返回 200（satellite 30%→40%，账户权益 10000 快照层上限 3200；"
            "桶权益 1000 口径下卫星层上限 320，容纳两笔约 142.86 名义成交）",
            em_status == 200 and isinstance(em_body, dict)
            and em_body.get("riskTier") == "MEDIUM" and int(em_body.get("leverage", -1)) == 2
            and sat.get("pct") in ("40", "40.0", "40.00")
            and dec_or_none(sat.get("capNotional")) == Decimal("3200"),
            json.dumps(
                {"endpoint": "PUT " + alloc_endpoint, "requestBody": allocation_request,
                 "before": before_config, "after": after_config},
                ensure_ascii=False,
            )[:1200],
        )
        allocation_configs[key] = {
            "endpoint": "PUT " + alloc_endpoint,
            "requestBody": allocation_request,
            "before": before_config,
            "after": after_config,
        }
        say(
            f"[alloc] {key} PUT {alloc_endpoint} body={json.dumps(allocation_request, ensure_ascii=False)} "
            f"before={json.dumps(before_config, ensure_ascii=False)} "
            f"after={json.dumps(after_config, ensure_ascii=False)}"
        )
    ctx["allocationConfig"] = allocation_configs

    indicator_name = f"PIR12 SMA3 {run_tag} {suffix[:4]}"
    indicator_id = create_indicator(api, indicator_name, report)
    if not indicator_id:
        raise RunFailure("指标创建失败")
    objects["indicatorPublicId"] = indicator_id

    strategies: dict[str, Any] = {}
    for key in ("S1", "S2", "S3"):
        symbol = symbols[f"X{key[1]}"]["symbol"]
        strat = create_strategy(api, f"R12 {key} {symbol} sma3", indicator_name, report, key)
        if strat is None:
            raise RunFailure(f"{key} 策略创建失败")
        strategies[key] = strat
    objects["strategies"] = {
        key: {"publicId": st.get("publicId"), "name": st.get("name")}
        for key, st in strategies.items()
    }

    # 预热行情（close 100）创建标的；full 模式的 bar -1 在 T0 后才收盘，由调用方补齐
    for key in ("X1", "X2", "X3"):
        candles = warmup_candles[key]
        if not candles:
            continue
        payload = ingest_batch(
            ingest, candles, report, f"预热 {key}（{len(candles)} 根 close=100）",
            expect_changed=len(candles), expect_unchanged=0,
        )
        if payload is None:
            raise RunFailure(f"{key} 预热行情投递失败")
    say("[ok] 预热 K 线已投递并创建标的")

    trades: dict[str, Any] = {}
    specs = (
        ("T1", "A1", "S1", "X1", "MANUAL"),
        ("T2", "A2", "S2", "X2", "AUTO"),
        ("T3", "A3", "S3", "X3", "AUTO"),
    )
    for tkey, akey, skey, xkey, mode in specs:
        trade = create_trade(
            api, accounts[akey]["publicId"], strategies[skey]["publicId"],
            symbols[xkey]["instrumentId"], mode, f"R12 {tkey} {symbols[xkey]['symbol']} {mode}",
            report, tkey,
        )
        if trade is None:
            raise RunFailure(f"{tkey} 交易创建失败")
        trades[tkey] = {
            "publicId": trade.get("publicId"),
            "accountPublicId": accounts[akey]["publicId"],
            "strategyPublicId": strategies[skey]["publicId"],
            "instrumentId": symbols[xkey]["instrumentId"],
            "symbol": symbols[xkey]["symbol"],
            "executionMode": mode,
            "name": trade.get("name"),
        }
    objects["trades"] = trades

    for tkey, akey, skey, xkey, _mode in specs:
        trade = trades[tkey]
        body = enable_trade(api, trade["publicId"], report, tkey)
        if body is None:
            raise RunFailure(f"{tkey} enable 失败")
        task = body.get("task") or {}
        allocation_id = task.get("allocationPublicId")
        trade["allocationPublicId"] = allocation_id
        trade["initialDiagnosisStatus"] = "recorded"
        sub_ev = verify_subscription(
            api, strategies[skey]["publicId"], symbols[xkey]["instrumentId"],
            accounts[akey]["publicId"], allocation_id, report, f"{tkey} 开启后", "ACTIVE", "PAPER",
        )
        if sub_ev is None:
            raise RunFailure(f"{tkey} 订阅未就绪")
        trade["subscriptionPublicId"] = sub_ev.get("publicId")
        trade["subscriptionAfterEnable"] = sub_ev
        detail = get_task(api, trade["publicId"])
        report.check(
            f"{tkey} 详情 RUNNING、资金桶一致、订单数 0",
            detail.get("status") == "RUNNING"
            and detail.get("enabled") is True
            and str(detail.get("allocationPublicId")) == str(allocation_id)
            and int(detail.get("ordersCount", -1)) == 0,
            json.dumps(
                {k: detail.get(k) for k in ("status", "enabled", "pauseReason", "allocationPublicId", "ordersCount")},
                ensure_ascii=False,
            ),
        )
    say("[ok] 三笔交易已开启并绑定订阅/资金桶")

    # 记录每个交易初始诊断
    initial_diag = {}
    for tkey in ("T1", "T2", "T3"):
        diag = get_diagnosis(api, trades[tkey]["publicId"])
        initial_diag[tkey] = {
            "status": diag.get("status"),
            "checks": diag.get("checks"),
            "recentFlow": diag.get("recentFlow"),
        }
        say(f"[diag] {tkey} 初始诊断 status={diag.get('status')} checks={diag_text(diag)}")
    ctx["initialDiagnosis"] = initial_diag

    # 冻结 A2：联动暂停 T2
    freeze_body = freeze_account(api, accounts["A2"]["publicId"], report, "A2 冻结")
    if freeze_body is None:
        raise RunFailure("A2 冻结失败")
    ctx["freeze"] = {
        k: freeze_body.get(k)
        for k in ("publicId", "status", "frozenReason", "frozenAt", "cancelledOrders", "liveOpenOrders")
    }
    repeat_status, repeat_body = call_raw(
        api, "POST", f"/api/v1/accounts/{accounts['A2']['publicId']}/freeze",
        {"reason": FREEZE_REASON, "cancelOpenOrders": True},
    )
    report.check(
        "A2 重复冻结返回 409",
        repeat_status == 409,
        f"status={repeat_status} body={json.dumps(repeat_body, ensure_ascii=False)[:200]}",
    )
    t2 = get_task(api, trades["T2"]["publicId"])
    report.check(
        "冻结后 T2 详情：PAUSED/ACCOUNT_FROZEN/enabled=true/accountStatus=FROZEN",
        t2.get("status") == "PAUSED"
        and t2.get("pauseReason") == "ACCOUNT_FROZEN"
        and t2.get("enabled") is True
        and t2.get("accountStatus") == "FROZEN",
        json.dumps(
            {k: t2.get(k) for k in ("status", "pauseReason", "enabled", "accountStatus")},
            ensure_ascii=False,
        ),
    )
    t2_logs = get_logs(api, trades["T2"]["publicId"])
    suspended_hits = logs_match(
        t2_logs, event="SUSPENDED", message_contains="账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）", level="WARN"
    )
    report.check(
        "冻结后 T2 日志含 SUSPENDED（WARN，账户已冻结，交易暂停（原因 ACCOUNT_FROZEN））",
        bool(suspended_hits),
        json.dumps(suspended_hits[:1], ensure_ascii=False)[:400],
    )
    t2_diag = get_diagnosis(api, trades["T2"]["publicId"])
    sus = diag_entry(t2_diag, "SUSPENDED")
    acc_chk = diag_entry(t2_diag, "ACCOUNT")
    report.check(
        "冻结后 T2 诊断：SUSPENDED BLOCK 且 ACCOUNT BLOCK",
        isinstance(sus, dict) and sus.get("level") == "BLOCK"
        and "交易已暂停：账户已冻结" in str(sus.get("message"))
        and isinstance(acc_chk, dict) and acc_chk.get("level") == "BLOCK"
        and acc_chk.get("message") == "账户已冻结",
        f"status={t2_diag.get('status')} checks={diag_text(t2_diag)}",
    )
    ctx["diagnosisAfterFreeze"] = {
        "T2": {"status": t2_diag.get("status"), "checks": t2_diag.get("checks")},
    }
    en_status, en_body = call_raw(
        api, "POST", f"{TASKS_PATH}/{trades['T2']['publicId']}/enable", {}
    )
    failures = en_body.get("failures") if isinstance(en_body, dict) else None
    failure_match = any(
        isinstance(f, dict)
        and f.get("code") == "ACCOUNT_FROZEN"
        and f.get("messageZh") == "账户已冻结"
        and f.get("hintZh") == "先解冻账户"
        for f in (failures or [])
    )
    report.check(
        "冻结期开启 T2 返回 422 ACCOUNT_FROZEN（messageZh=账户已冻结, hintZh=先解冻账户）",
        en_status == 422 and isinstance(en_body, dict) and en_body.get("ok") is False and failure_match,
        f"status={en_status} body={json.dumps(en_body, ensure_ascii=False)[:400]}",
    )

    if unfreeze_in_setup:
        # smoke：解冻后交易保持 PAUSED（不自动恢复）
        unfreeze_account(api, accounts["A2"]["publicId"], report, "A2 解冻")
        t2_after_unfreeze = get_task(api, trades["T2"]["publicId"])
        report.check(
            "解冻后 T2 仍 PAUSED/ACCOUNT_FROZEN/enabled=true",
            t2_after_unfreeze.get("status") == "PAUSED"
            and t2_after_unfreeze.get("pauseReason") == "ACCOUNT_FROZEN"
            and t2_after_unfreeze.get("enabled") is True
            and t2_after_unfreeze.get("accountStatus") == "ACTIVE",
            json.dumps(
                {k: t2_after_unfreeze.get(k) for k in ("status", "pauseReason", "enabled", "accountStatus")},
                ensure_ascii=False,
            ),
        )
        t2_diag2 = get_diagnosis(api, trades["T2"]["publicId"])
        sus2 = diag_entry(t2_diag2, "SUSPENDED")
        acc2 = diag_entry(t2_diag2, "ACCOUNT")
        report.check(
            "解冻后 T2 诊断：SUSPENDED 仍 BLOCK、ACCOUNT OK",
            isinstance(sus2, dict) and sus2.get("level") == "BLOCK"
            and isinstance(acc2, dict) and acc2.get("level") == "OK",
            f"status={t2_diag2.get('status')} checks={diag_text(t2_diag2)}",
        )
        t2_logs_after = get_logs(api, trades["T2"]["publicId"])
        report.check(
            "解冻后 T2 尚无 RESUMED 日志",
            not logs_match(t2_logs_after, event="RESUMED"),
            f"events={[l.get('event') for l in t2_logs_after]}",
        )
        ctx["diagnosisAfterUnfreeze"] = {
            "T2": {"status": t2_diag2.get("status"), "checks": t2_diag2.get("checks")},
        }
    else:
        report.note("full 模式 setup 保持 A2 冻结，解冻与显式恢复按时间线在 +16m00s / +20m50s 执行")
    say("[ok] setup 阶段完成")


# ---------------------------------------------------------------------------
# smoke
# ---------------------------------------------------------------------------


def run_smoke(report: Report, ctx: dict[str, Any]) -> None:
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080").strip()
    secret = os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
    if not secret:
        raise RunFailure("缺少环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
    api = ApiClient(api_base)
    ingest = IngestClient(api_base, secret)
    ctx["api"] = api
    ctx["ingest"] = ingest
    ctx["smoke"] = True
    ctx["startedAt"] = iso_z(_START)

    base = floor_boundary(now_utc()) - BAR
    ctx["config"] = {"apiBase": api_base, "mode": "smoke", "warmupBase": iso_z(base)}

    symbols = new_instrument_keys()
    warmup_candles = {
        f"X{i}": [make_candle(symbols[f"X{i}"]["symbol"], base - BAR * (7 - idx), 100) for idx in range(6)]
        for i in (1, 2, 3)
    }
    build_objects(api, ingest, report, ctx, symbols, warmup_candles, unfreeze_in_setup=True)
    objects = ctx["objects"]
    trades = objects["trades"]

    # R12 smoke：验证状态拒绝类新响应路径（无交易归因的独立手动计划，不产生订单/资金变动）
    smoke_plan_status, smoke_plan_body = call_raw(api, "POST", "/api/v1/position-plans", {
        "plan": {
            "accountPublicId": objects["accounts"]["A2"]["publicId"],
            "instrumentId": symbols["X2"]["instrumentId"],
            "equity": "10000", "leverage": 2, "side": "LONG",
            "stopMode": "PRICE", "entry": "100", "stop": "90", "target": "130",
            "period": "INTRADAY", "riskLevel": "MEDIUM",
        },
        "note": "R12 smoke 状态路径",
    })
    smoke_plan_id = smoke_plan_body.get("publicId") if isinstance(smoke_plan_body, dict) else None
    report.check(
        "smoke 保存独立手动计划返回 200（DRAFT，无交易归因）",
        smoke_plan_status == 200 and isinstance(smoke_plan_body, dict)
        and smoke_plan_body.get("status") == "DRAFT" and bool(smoke_plan_id),
        f"status={smoke_plan_status} body={json.dumps(smoke_plan_body, ensure_ascii=False)[:300]}",
    )
    if smoke_plan_id:
        rj_status, rj_body = call_raw(
            api, "POST", f"/api/v1/position-plans/{smoke_plan_id}/reject", {"reason": "R12 smoke"}
        )
        report.check(
            "smoke reject 计划返回 200（REJECTED）",
            rj_status == 200 and isinstance(rj_body, dict) and rj_body.get("status") == "REJECTED",
            f"status={rj_status} body={json.dumps(rj_body, ensure_ascii=False)[:300]}",
        )
        ex_status, ex_body = execute_plan(api, smoke_plan_id, "smoke-status-check")
        ex_msg = error_msg(ex_body)
        report.check(
            "smoke REJECTED 计划 execute 返回 409（计划未审批，当前 REJECTED）",
            ex_status == 409 and "计划未审批" in ex_msg and "REJECTED" in ex_msg,
            f"status={ex_status} body={json.dumps(ex_body, ensure_ascii=False)[:300]}",
        )
        ae_status, ae_body = call_raw(
            api, "POST", f"/api/v1/position-plans/{smoke_plan_id}/auto-execute", None
        )
        ae_msg = error_msg(ae_body)
        report.check(
            "smoke REJECTED 计划 auto-execute 返回 409（计划状态不允许自动执行：REJECTED）",
            ae_status == 409 and "计划状态不允许自动执行" in ae_msg and "REJECTED" in ae_msg,
            f"status={ae_status} body={json.dumps(ae_body, ensure_ascii=False)[:300]}",
        )
        smoke_plan_after = api.get(f"/api/v1/position-plans/{smoke_plan_id}")
        report.check(
            "smoke REJECTED 计划两次拒绝后状态不变（REJECTED）",
            smoke_plan_after.get("status") == "REJECTED",
            json.dumps(
                {k: smoke_plan_after.get(k) for k in ("status", "executionNote", "orderPublicId")},
                ensure_ascii=False,
            ),
        )

    # 关闭三笔交易并断言 OFF/enabled=false
    for tkey in ("T1", "T2", "T3"):
        pid = trades[tkey]["publicId"]
        st, body = disable_trade(api, pid)
        ok = st == 200 and isinstance(body, dict) and body.get("enabled") is False and body.get("status") == "OFF"
        detail = get_task(api, pid)
        ok = ok and detail.get("enabled") is False and detail.get("status") == "OFF"
        report.check(
            f"smoke {tkey} disable 后 OFF/enabled=false",
            ok,
            f"status={st} task={json.dumps({k: body.get(k) for k in ('enabled','status')} if isinstance(body, dict) else body)} "
            f"detail={json.dumps({k: detail.get(k) for k in ('enabled','status')}, ensure_ascii=False)}",
        )
        trades[tkey]["disabledBySmoke"] = True
        sub_ev = verify_subscription(
            api, trades[tkey]["strategyPublicId"], trades[tkey]["instrumentId"],
            trades[tkey]["accountPublicId"], trades[tkey]["allocationPublicId"],
            report, f"smoke {tkey} 关闭后", "PAUSED", "OFF",
        )
        if sub_ev is not None:
            trades[tkey]["subscriptionAfterDisable"] = sub_ev
    ctx["disabled"] = {"T1": True, "T2": True, "T3": True}
    ctx["finishedAt"] = iso_z(now_utc())


# ---------------------------------------------------------------------------
# full timeline
# ---------------------------------------------------------------------------


def compute_t0() -> datetime:
    now = now_utc()
    base = floor_boundary(now)
    t0 = base + BAR
    if (t0 - now).total_seconds() < 150:
        t0 += BAR
    return t0


def bar_open(t0: datetime, k: int) -> datetime:
    return t0 + BAR * k


def run_full(report: Report, ctx: dict[str, Any]) -> None:
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080").strip()
    secret = os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
    if not secret:
        raise RunFailure("缺少环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
    api = ApiClient(api_base)
    ingest = IngestClient(api_base, secret)
    ctx["api"] = api
    ctx["ingest"] = ingest
    ctx["smoke"] = False
    ctx["startedAt"] = iso_z(_START)
    log_path = os.environ.get("JAVA_LOG_PATH", "").strip()
    tail = LogTail(log_path)
    ctx["logTail"] = tail
    ctx["engine"] = {}
    ctx["signals"] = {"T1": {}, "T2": {}, "T3": {}}

    t0 = compute_t0()
    ctx["T0"] = iso_z(t0)
    ctx["config"] = {
        "apiBase": api_base,
        "mode": "full",
        "T0": iso_z(t0),
        "freezeReason": FREEZE_REASON,
        "barSeconds": 300,
        "javaLogPath": log_path or None,
    }
    say(f"T0（共享时钟起点）= {iso_z(t0)}；当前 {iso_z(now_utc())}")

    symbols = new_instrument_keys()
    ctx["signalsMeta"] = symbols
    all_candles: dict[str, dict[int, dict[str, Any]]] = {}
    for idx in (1, 2, 3):
        symbol = symbols[f"X{idx}"]["symbol"]
        all_candles[f"X{idx}"] = {
            k: make_candle(symbol, bar_open(t0, k), CLOSES[k]) for k in range(-6, 7)
        }
    ctx["candleBars"] = {k: CLOSES[k] for k in sorted(CLOSES)}

    # 早到的预热 bar（收盘时间已过）在 setup 期间投递，用来创建标的；其余在 T0+2s 补齐
    now = now_utc()
    early_warmup: dict[str, list[dict[str, Any]]] = {}
    late_warmup: dict[str, list[dict[str, Any]]] = {}
    for idx in (1, 2, 3):
        key = f"X{idx}"
        early, late = [], []
        for k in range(-6, 0):
            close_at = bar_open(t0, k) + BAR
            if close_at <= now + timedelta(seconds=5):
                early.append(all_candles[key][k])
            else:
                late.append(all_candles[key][k])
        early_warmup[key] = early
        late_warmup[key] = late
        ctx.setdefault("warmupPlan", {})[key] = {
            "early": [iso_z(parse_instant(c["openTime"])) for c in early],
            "late": [iso_z(parse_instant(c["openTime"])) for c in late],
        }
    if not any(early_warmup.values()):
        for key in early_warmup:
            early_warmup[key] = [all_candles[key][-6]]
            late_warmup[key] = [all_candles[key][k] for k in range(-5, 0)]
    build_objects(api, ingest, report, ctx, symbols, early_warmup, unfreeze_in_setup=False)
    objects = ctx["objects"]
    trades = objects["trades"]
    accounts = objects["accounts"]
    strategies = objects["strategies"]
    record_stage(ctx, "setup-done")

    # T0+2s 补齐剩余预热 bar（bar -1 在 T0 收盘）
    wait_until(t0 + timedelta(seconds=2), "T0+2s 补齐预热 K 线")
    late_candles: list[dict[str, Any]] = []
    for idx in (1, 2, 3):
        late_candles.extend(late_warmup[f"X{idx}"])
    if late_candles:
        step(ctx, "补齐预热 K 线", f"{len(late_candles)} 根")
        payload = ingest_batch(
            ingest, late_candles, report, "补齐预热 K 线（close=100）",
            expect_changed=len(late_candles), expect_unchanged=0,
        )
        ctx["warmupLateResponse"] = payload
    else:
        report.note("setup 期间已投递全部预热 K 线，T0+2s 无补齐项")

    # ------------------------------------------------------------------
    # +5m20s：bar0（close=90）三标的一起投递，30s 内 signals 保持 0
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=320), "+5m20s 投递 bar0 (close=90)")
    step(ctx, "投递 bar0（close=90）", "X1/X2/X3")
    ingest_batch(
        ingest,
        [all_candles[k][0] for k in ("X1", "X2", "X3")],
        report, "bar0（close=90）", expect_changed=3, expect_unchanged=0,
    )
    time.sleep(30)
    for tkey in ("T1", "T2", "T3"):
        page = fetch_page(api, trades[tkey]["publicId"], "signals")
        total = int(page.get("total") or 0)
        report.check(
            f"{tkey} bar0 后 30s 内 signals total 仍为 0",
            total == 0,
            f"signals={total} items={json.dumps(page.get('items'), ensure_ascii=False)[:200]}",
        )
    record_stage(ctx, "bar0-zero")

    # ------------------------------------------------------------------
    # +10m20s：bar1（close=112）三标的一起投递
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=620), "+10m20s 投递 bar1 (close=112)")
    step(ctx, "投递 bar1（close=112）", "X1/X2/X3")
    ingest_batch(
        ingest,
        [all_candles[k][1] for k in ("X1", "X2", "X3")],
        report, "bar1（close=112）", expect_changed=3, expect_unchanged=0,
    )
    bar1_open = bar_open(t0, 1)
    bar1_close = bar1_open + BAR
    bar1_seconds = {k: all_candles[k][1] for k in ("X1", "X2", "X3")}

    # ---- R6-1：等待 MANUAL 计划 DRAFT + MANUAL 影子 ----
    r6_1_plan_id: str | None = None
    r6_1_plan_seen_at: datetime | None = None

    def r6_1_bar1_step() -> None:
        nonlocal r6_1_plan_id, r6_1_plan_seen_at
        def probe():
            snap = snapshot(api, trades["T1"]["publicId"])
            plans = snap["plans"]["items"]
            shadows = snap["shadow-orders"]["items"]
            if (
                snap["plans"]["total"] >= 1
                and any(p.get("status") == "DRAFT" and p.get("origin") == "SIGNAL" for p in plans)
                and any(s.get("reason") == "MANUAL" for s in shadows)
            ):
                return snap
            return None
        snap = poll_value("R6-1 bar1 计划 DRAFT 与 MANUAL 影子", probe, 90)
        r6_1_plan_seen_at = now_utc()
        report.check(
            "R6-1 bar1 计划出现（DRAFT/SIGNAL）且影子 reason=MANUAL",
            snap is not None,
            "等待 90s 超时" if snap is None else json.dumps(
                {
                    "plans": snap["plans"]["items"][:1],
                    "shadows": snap["shadow-orders"]["items"][:2],
                },
                ensure_ascii=False,
            )[:500],
        )
        if snap is None:
            return
        plan = next((p for p in snap["plans"]["items"] if p.get("status") == "DRAFT"), {})
        r6_1_plan_id = plan.get("publicId")
        report.check(
            "R6-1 计划字段：status=DRAFT、origin=SIGNAL",
            plan.get("status") == "DRAFT" and plan.get("origin") == "SIGNAL",
            json.dumps(plan, ensure_ascii=False)[:400],
        )
        shadow = next(
            (s for s in snap["shadow-orders"]["items"] if s.get("reason") == "MANUAL"), {}
        )
        report.check(
            "R6-1 影子订单 reason=MANUAL",
            shadow.get("reason") == "MANUAL",
            json.dumps(shadow, ensure_ascii=False)[:300],
        )
        ctx["signals"]["T1"]["bar1"] = {
            "planPublicId": r6_1_plan_id,
            "signal": find_signal_by_bar(
                fetch_page(api, trades["T1"]["publicId"], "signals").get("items") or [], bar1_open
            ),
        }

    safe_step(report, "R6-1 bar1 观察", r6_1_bar1_step)

    # ---- R6-2：等待冻结说明计划 DRAFT + shadow，随后冻结期 approve/precheck/execute ----
    def r6_2_bar1_step() -> None:
        def probe():
            snap = snapshot(api, trades["T2"]["publicId"])
            plans = snap["plans"]["items"]
            shadows = snap["shadow-orders"]["items"]
            if (
                snap["plans"]["total"] >= 1
                and any(
                    p.get("status") == "DRAFT" and p.get("executionNote") == FROZEN_NOTE
                    for p in plans
                )
                and any(
                    s.get("reason") == "MANUAL" and s.get("reasonDetail") == FROZEN_NOTE
                    for s in shadows
                )
            ):
                return snap
            return None
        snap = poll_value("R6-2 bar1 冻结说明计划 DRAFT 与 MANUAL 影子", probe, 90)
        report.check(
            "R6-2 bar1 计划 DRAFT 且 executionNote=账户已冻结，未自动执行；影子 MANUAL 同说明",
            snap is not None,
            "等待 90s 超时" if snap is None else json.dumps(
                {
                    "plans": snap["plans"]["items"][:1],
                    "shadows": snap["shadow-orders"]["items"][:2],
                },
                ensure_ascii=False,
            )[:500],
        )
        if snap is None:
            return
        plan = next(
            (p for p in snap["plans"]["items"] if p.get("executionNote") == FROZEN_NOTE), {}
        )
        plan_id = plan.get("publicId")
        report.check(
            "R6-2 冻结期计划字段：status=DRAFT、origin=SIGNAL、executionNote 冻结说明",
            plan.get("status") == "DRAFT"
            and plan.get("origin") == "SIGNAL"
            and plan.get("executionNote") == FROZEN_NOTE,
            json.dumps(plan, ensure_ascii=False)[:400],
        )
        report.check(
            "R6-2 冻结期 orders=0、fills=0",
            snap["orders"]["total"] == 0 and snap["fills"]["total"] == 0,
            f"orders={snap['orders']['total']} fills={snap['fills']['total']}",
        )
        ctx["signals"]["T2"]["bar1"] = {
            "planPublicId": plan_id,
            "signal": find_signal_by_bar(
                fetch_page(api, trades["T2"]["publicId"], "signals").get("items") or [], bar1_open
            ),
        }
        if not plan_id:
            return
        expected_paused = (
            "交易已暂停（原因 ACCOUNT_FROZEN），未执行计划："
            "请先解冻账户并恢复交易，恢复前的信号计划不再开仓"
        )
        # F-09 冻结期诊断（含页面回放交易视图）
        ctx["diagnosisDuringFreeze"] = diagnosis_snapshot(api, trades["T2"]["publicId"])
        df_last = diag_entry(ctx["diagnosisDuringFreeze"], "LAST_REJECTION")
        df_msg = str((df_last or {}).get("message") or "")
        df_hint = str((df_last or {}).get("hint") or "")
        report.check(
            "R12 R6-2 冻结期诊断 LAST_REJECTION WARN（账户冻结，非人工确认文案）",
            isinstance(df_last, dict) and df_last.get("level") == "WARN"
            and "账户冻结，信号计划未自动执行" in df_msg
            and "解冻" in df_hint and "恢复" in df_hint
            and "执行方式为人工确认" not in df_msg
            and "执行方式为人工确认" not in df_hint,
            json.dumps(
                {"check": df_last, "tradeView": ctx["diagnosisDuringFreeze"].get("tradeView")},
                ensure_ascii=False,
            )[:700],
        )
        report.check(
            "R12 R6-2 冻结期诊断回放视图：PAUSED/enabled=true/pauseReason=ACCOUNT_FROZEN/accountStatus=FROZEN",
            ctx["diagnosisDuringFreeze"].get("tradeView") == {
                "status": "PAUSED", "enabled": True,
                "pauseReason": "ACCOUNT_FROZEN", "accountStatus": "FROZEN",
            },
            json.dumps(ctx["diagnosisDuringFreeze"].get("tradeView"), ensure_ascii=False),
        )
        df_ls = (
            (ctx["diagnosisDuringFreeze"].get("recentFlow") or {}).get("lastShadow") or {}
        )
        df_so = ctx["diagnosisDuringFreeze"].get("shadowOrders") or {}
        report.check(
            "R12 R6-2 冻结期 recentFlow.lastShadow=MANUAL/账户已冻结，未自动执行",
            df_ls.get("reason") == "MANUAL" and df_ls.get("reasonDetail") == "账户已冻结，未自动执行",
            json.dumps(df_ls, ensure_ascii=False)[:300],
        )
        report.check(
            "R12 R6-2 冻结期影子订单列表含 MANUAL/账户已冻结，未自动执行",
            shadow_list_has_detail(df_so, "账户已冻结，未自动执行"),
            json.dumps((df_so.get("items") or [])[:3], ensure_ascii=False)[:500],
        )
        st, body = approve_plan(api, plan_id)
        report.check(
            "R6-2 冻结期 approve 返回 200（APPROVED）",
            st == 200 and isinstance(body, dict) and body.get("status") == "APPROVED",
            f"status={st} body={json.dumps(body, ensure_ascii=False)[:300]}",
        )
        plan_raw, input_map, computed_map = get_plan_from_page(api, accounts["A2"]["publicId"], plan_id)
        pre_body = build_precheck_body(plan_raw, input_map, computed_map, accounts["A2"]["publicId"])
        ctx.setdefault("precheckBodies", {})["R6-2-frozen"] = {
            "planInput": input_map,
            "planComputed": computed_map,
            "precheckBody": pre_body,
        }
        pre_status, pre_resp = run_precheck(api, pre_body)
        pre_summary = summarize_precheck(pre_status, pre_resp)
        ctx.setdefault("prechecks", {})["R6-2-frozen"] = pre_summary
        report.check(
            "R6-2 冻结期预检响应已记录（HTTP 200）",
            pre_status == 200,
            json.dumps(pre_summary, ensure_ascii=False)[:500],
        )
        if pre_summary.get("allowed") and pre_summary.get("tokenPresent"):
            token = pre_resp.get("orderToken") if isinstance(pre_resp, dict) else None
            t2_freeze_before = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
            ex_status, ex_body = execute_plan(api, plan_id, token)
            ex_message = ex_body.get("message") if isinstance(ex_body, dict) else str(ex_body)[:300]
            report.check(
                "R12 R6-2 冻结期 execute 返回 409（交易已暂停，原因 ACCOUNT_FROZEN）",
                ex_status == 409 and isinstance(ex_body, dict)
                and "交易已暂停" in str(ex_message) and "ACCOUNT_FROZEN" in str(ex_message),
                f"status={ex_status} message={ex_message} body={json.dumps(ex_body, ensure_ascii=False)[:400]}",
            )
            ctx.setdefault("prechecks", {})["R6-2-frozen"]["execute"] = {
                "httpStatus": ex_status,
                "error": ex_body if isinstance(ex_body, dict) else str(ex_body)[:300],
            }
            time.sleep(2)
            plan_after = api.get(f"/api/v1/position-plans/{plan_id}")
            t2_freeze_after = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
            report.check(
                "R12 R6-2 冻结期 execute 被拒后计划仍 APPROVED、executionNote=暂停原因、orders=0/fills=0",
                plan_after.get("status") == "APPROVED"
                and plan_after.get("executionNote") == expected_paused
                and t2_freeze_after["orders"] == 0 and t2_freeze_after["fills"] == 0,
                json.dumps(
                    {"planStatus": plan_after.get("status"), "executionNote": plan_after.get("executionNote"),
                     "before": t2_freeze_before, "after": t2_freeze_after},
                    ensure_ascii=False,
                )[:800],
            )
            report.check(
                "R12 R6-2 冻结期 execute 被拒前后计数不变（plans/orders/fills/positions/cash）",
                t2_freeze_before == t2_freeze_after,
                counts_detail(t2_freeze_before, t2_freeze_after),
            )
            ctx.setdefault("r11", {})["t2FreezeExecute"] = {
                "httpStatus": ex_status,
                "message": ex_message,
                "planStatus": plan_after.get("status"),
                "executionNote": plan_after.get("executionNote"),
                "before": t2_freeze_before,
                "after": t2_freeze_after,
            }
        else:
            report.check(
                "R12 R6-2 冻结期预检未签发令牌（无法验证暂停守卫响应）",
                False,
                json.dumps(pre_summary, ensure_ascii=False)[:400],
            )

    safe_step(report, "R6-2 bar1 冻结链路", r6_2_bar1_step)

    # ---- R6-3：bar1 AUTO 计划自动执行并成交 ----
    def r6_3_bar1_step() -> None:
        def probe():
            snap = snapshot(api, trades["T3"]["publicId"])
            if (
                snap["orders"]["total"] >= 1
                and any(o.get("status") == "FILLED" for o in snap["orders"]["items"])
                and snap["plans"]["total"] >= 1
                and any(p.get("status") == "EXECUTED" for p in snap["plans"]["items"])
                and snap["fills"]["total"] >= 1
                and snap["positions"]["total"] >= 1
            ):
                return snap
            return None
        snap = poll_value("R6-3 bar1 AUTO 订单 FILLED", probe, 120)
        report.check(
            "R6-3 bar1 自动执行成交（orders FILLED / fills / positions 出现）",
            snap is not None,
            "等待 120s 超时" if snap is None else
            f"signals={snap['signals']['total']} plans={snap['plans']['total']} "
            f"orders={snap['orders']['total']} fills={snap['fills']['total']} positions={snap['positions']['total']}",
        )
        if snap is None:
            return
        plan = snap["plans"]["items"][0]
        order = snap["orders"]["items"][0]
        fill = snap["fills"]["items"][0]
        position = snap["positions"]["items"][0]
        cash = account_cash(api, accounts["A3"]["publicId"])
        plan_full = api.get(f"/api/v1/position-plans/{plan.get('publicId')}")
        ctx["signals"]["T3"]["bar1"] = {
            "planPublicId": plan.get("publicId"),
            "orderPublicId": order.get("publicId"),
            "bar1_order_ids": [o.get("publicId") for o in snap["orders"]["items"]],
            "signal": find_signal_by_bar(
                fetch_page(api, trades["T3"]["publicId"], "signals").get("items") or [], bar1_open
            ),
            "planStrategyId": plan_full.get("strategyId"),
        }
        report.check(
            "R6-3 bar1 计数：signals=1 plans=1 orders=1 fills=1 positions=1 shadow=0",
            snap["signals"]["total"] == 1
            and snap["plans"]["total"] == 1
            and snap["orders"]["total"] == 1
            and snap["fills"]["total"] == 1
            and snap["positions"]["total"] == 1
            and snap["shadow-orders"]["total"] == 0,
            f"signals={snap['signals']['total']} plans={snap['plans']['total']} "
            f"orders={snap['orders']['total']} fills={snap['fills']['total']} "
            f"positions={snap['positions']['total']} shadows={snap['shadow-orders']['total']}",
        )
        sig = ctx["signals"]["T3"]["bar1"]["signal"] or {}
        check_attribution(
            report, "R6-3 bar1", api, trades["T3"]["publicId"], accounts["A3"]["publicId"],
            strategies["S3"]["publicId"], symbols["X3"]["instrumentId"],
            trades["T3"]["allocationPublicId"], plan, order, fill, position, cash,
            expected_auto=True, expected_bucket_orders=1, expected_position_count=1,
            expected_signal_id=sig.get("id"), plan_qty=dec_or_none(plan.get("qty")),
        )
        trades["T3"]["bar1Cash"] = dec_text(cash)
        trades["T3"]["bar1PositionQty"] = str(position.get("quantity"))
        trades["T3"]["bar1PositionMargin"] = str(position.get("margin"))

    safe_step(report, "R6-3 bar1 自动成交", r6_3_bar1_step)

    # ---- R6-1：等待 ≥15s 后复核仍等待人工；随后 approve→precheck→execute→FILLED ----
    r6_1_filled = False
    r6_1_same_token_token: str | None = None
    r6_1_execute_token: str | None = None
    r6_1_plan1_id = None

    def r6_1_bar1_confirm_step() -> None:
        nonlocal r6_1_filled, r6_1_same_token_token, r6_1_execute_token, r6_1_plan1_id
        if r6_1_plan_id is None:
            report.check("R6-1 bar1 确认前置：计划未出现", False, "无法继续 approve/precheck/execute")
            return
        # 至少再等 15s（≥2 个 5s 轮询周期）
        target = (r6_1_plan_seen_at or now_utc()) + timedelta(seconds=15)
        wait_until(target, "R6-1 计划出现后至少 15s 再确认")
        time.sleep(1.0)
        snap_wait = snapshot(api, trades["T1"]["publicId"])
        cash_wait = account_cash(api, accounts["A1"]["publicId"])
        plan_item = next(
            (p for p in snap_wait["plans"]["items"] if str(p.get("publicId")) == str(r6_1_plan_id)), {}
        )
        report.check(
            "R6-1 等待 ≥15s 后计划仍 DRAFT，orders=0 fills=0 positions=0 cash=10000",
            plan_item.get("status") == "DRAFT"
            and snap_wait["orders"]["total"] == 0
            and snap_wait["fills"]["total"] == 0
            and snap_wait["positions"]["total"] == 0
            and cash_wait == Decimal("10000"),
            f"planStatus={plan_item.get('status')} orders={snap_wait['orders']['total']} "
            f"fills={snap_wait['fills']['total']} positions={snap_wait['positions']['total']} cash={cash_wait}",
        )
        diag_snap = diagnosis_snapshot(api, trades["T1"]["publicId"])
        ctx["diagnosisManualWaiting"] = diag_snap
        last_rej = diag_entry(diag_snap, "LAST_REJECTION")
        report.check(
            "R6-1 诊断 LAST_REJECTION 为 INFO 人工确认说明",
            isinstance(last_rej, dict)
            and last_rej.get("level") == "INFO"
            and "执行方式为人工确认，信号生成计划后等待人工执行" in str(last_rej.get("message")),
            f"status={diag_snap.get('status')} LAST_REJECTION={json.dumps(last_rej, ensure_ascii=False)}",
        )
        report.check(
            "R12 R6-1 诊断回放视图：RUNNING/enabled=true/pauseReason=null/accountStatus=ACTIVE",
            diag_snap.get("tradeView") == {
                "status": "RUNNING", "enabled": True,
                "pauseReason": None, "accountStatus": "ACTIVE",
            },
            json.dumps(diag_snap.get("tradeView"), ensure_ascii=False),
        )
        mw_ls = ((diag_snap.get("recentFlow") or {}).get("lastShadow") or {})
        mw_so = diag_snap.get("shadowOrders") or {}
        report.check(
            "R12 R6-1 manualWaiting recentFlow.lastShadow=MANUAL 且 reasonDetail 为空",
            mw_ls.get("reason") == "MANUAL" and not (mw_ls.get("reasonDetail") or ""),
            json.dumps(mw_ls, ensure_ascii=False)[:300],
        )
        report.check(
            "R12 R6-1 manualWaiting 影子订单列表不含「账户已冻结」",
            not shadow_list_has_text(mw_so, "账户已冻结"),
            json.dumps((mw_so.get("items") or [])[:3], ensure_ascii=False)[:500],
        )
        record_stage(ctx, "r12-1-waiting-manual")

        # approve
        ast, abody = approve_plan(api, r6_1_plan_id)
        report.check(
            "R6-1 approve 返回 200（APPROVED）",
            ast == 200 and isinstance(abody, dict) and abody.get("status") == "APPROVED",
            f"status={ast} body={json.dumps(abody, ensure_ascii=False)[:300]}",
        )
        if ast != 200:
            return
        r6_1_plan1_id = r6_1_plan_id
        plan_raw, input_map, computed_map = get_plan_from_page(api, accounts["A1"]["publicId"], r6_1_plan_id)
        report.check(
            "R6-1 计划 input/computed 字段齐备",
            all(k in input_map for k in ("side", "entry", "stop", "leverage", "period"))
            and "qty" in computed_map,
            json.dumps({"input": input_map, "computed": computed_map}, ensure_ascii=False)[:500],
        )
        pre_body = build_precheck_body(plan_raw, input_map, computed_map, accounts["A1"]["publicId"])
        ctx.setdefault("precheckBodies", {})["R6-1"] = {
            "planInput": input_map, "planComputed": computed_map, "precheckBody": pre_body,
        }
        pre_status, pre_resp = run_precheck(api, pre_body)
        pre_summary = summarize_precheck(pre_status, pre_resp)
        ctx.setdefault("prechecks", {})["R6-1"] = pre_summary
        token = pre_resp.get("orderToken") if isinstance(pre_resp, dict) else None
        report.check(
            "R6-1 预检 allowed=true 且返回 orderToken（不落盘）",
            pre_status == 200 and pre_summary.get("allowed") is True and bool(token),
            json.dumps(pre_summary, ensure_ascii=False)[:500],
        )
        if not token:
            return
        r6_1_execute_token = token
        ex_status, ex_body = execute_plan(api, r6_1_plan_id, token)
        order_public_id = ex_body.get("orderPublicId") if isinstance(ex_body, dict) else None
        report.check(
            "R6-1 execute 返回 200（计划 EXECUTED、orderPublicId 非空）",
            ex_status == 200 and isinstance(ex_body, dict) and ex_body.get("status") == "EXECUTED"
            and bool(order_public_id),
            f"status={ex_status} planStatus={ex_body.get('status') if isinstance(ex_body, dict) else None} "
            f"orderPublicId={order_public_id}",
        )
        if ex_status != 200 or not order_public_id:
            return
        ctx["signals"]["T1"]["bar1"]["orderPublicId"] = order_public_id
        ctx["signals"]["T1"]["bar1"]["planStrategyId"] = plan_raw.get("strategyId")

        def probe_fill():
            snap = snapshot(api, trades["T1"]["publicId"])
            orders = snap["orders"]["items"]
            fills = snap["fills"]["items"]
            if (
                any(str(o.get("publicId")) == str(order_public_id) and o.get("status") == "FILLED" for o in orders)
                and snap["fills"]["total"] == 1
                and fills
                and str(fills[0].get("orderPublicId")) == str(order_public_id)
            ):
                return snap
            return None
        snap = poll_value("R6-1 订单 FILLED 且 fills=1", probe_fill, 120)
        report.check(
            "R6-1 订单 FILLED 且恰好 1 笔成交",
            snap is not None,
            "等待 120s 超时" if snap is None else
            f"orders={snap['orders']['total']} fills={snap['fills']['total']}",
        )
        if snap is None:
            return
        r6_1_filled = True
        orders = snap["orders"]["items"]
        fills = snap["fills"]["items"]
        position = snap["positions"]["items"][0] if snap["positions"]["items"] else {}
        order = find_by_id(orders, order_public_id) or {}
        plan_tab = find_by_id(snap["plans"]["items"], r6_1_plan1_id) or {}
        fill = fills[0] if fills else {}
        cash = account_cash(api, accounts["A1"]["publicId"])
        plan_detail = api.get(f"/api/v1/position-plans/{r6_1_plan1_id}")
        report.check(
            "R6-1 恰 1 单 1 成交，计划 EXECUTED，计划 orderPublicId 指向订单",
            snap["plans"]["total"] == 1
            and snap["orders"]["total"] == 1
            and snap["fills"]["total"] == 1
            and len(orders) == 1
            and len(fills) == 1
            and plan_tab.get("status") == "EXECUTED"
            and str(plan_tab.get("orderPublicId")) == str(order_public_id)
            and plan_detail.get("status") == "EXECUTED"
            and str(plan_detail.get("orderPublicId")) == str(order_public_id),
            json.dumps(
                {"plans": snap["plans"]["total"], "orders": snap["orders"]["total"],
                 "fills": snap["fills"]["total"], "planStatus": plan_tab.get("status"),
                 "planOrder": plan_tab.get("orderPublicId")},
                ensure_ascii=False,
            ),
        )
        report.check(
            "R6-1 计划审批与执行元数据：approvedBy/approvedAt/expiresAt 非空、orderPublicId 一致",
            plan_detail.get("approvedBy") is not None
            and bool(plan_detail.get("approvedAt"))
            and bool(plan_detail.get("expiresAt"))
            and plan_detail.get("origin") == "SIGNAL",
            json.dumps(
                {k: plan_detail.get(k) for k in ("approvedBy", "approvedAt", "expiresAt", "origin", "executionMode")},
                ensure_ascii=False,
            ),
        )
        sig = ctx["signals"]["T1"]["bar1"].get("signal") or {}
        check_attribution(
            report, "R6-1 bar1 人工确认", api, trades["T1"]["publicId"], accounts["A1"]["publicId"],
            strategies["S1"]["publicId"], symbols["X1"]["instrumentId"],
            trades["T1"]["allocationPublicId"], plan_tab, order, fill, position, cash,
            expected_auto=False, expected_bucket_orders=1, expected_position_count=1,
            expected_signal_id=sig.get("id"), plan_qty=dec_or_none(order.get("quantity")),
        )
        report.check(
            "R6-1 订单 autoExecuted=false 且货源 PLAN/方向 OPEN/LONG/杠杆与计划一致",
            order.get("autoExecuted") is False
            and order.get("direction") == "LONG"
            and order.get("positionEffect") == "OPEN"
            and int(order.get("leverage") or 0) == int(input_map.get("leverage") or 0)
            and order.get("orderSource") in (None, "PLAN"),
            json.dumps(
                {k: order.get(k) for k in ("autoExecuted", "direction", "positionEffect", "leverage", "orderSource")},
                ensure_ascii=False,
            ),
        )
        ctx["signals"]["T1"]["bar1"]["fill"] = {
            "orderPublicId": order_public_id,
            "quantity": fill.get("quantity"),
            "price": fill.get("price"),
            "cash": dec_text(cash),
            "positionQuantity": position.get("quantity"),
            "positionMargin": position.get("margin"),
        }
        record_stage(ctx, "r12-1-filled")

    safe_step(report, "R6-1 bar1 人工确认执行", r6_1_bar1_confirm_step)

    # ---- R6-1：重复 execute / 新预检再 execute / 原样复投 ----
    def r6_1_repeat_step() -> None:
        nonlocal r6_1_same_token_token
        if not r6_1_filled or r6_1_plan1_id is None:
            report.check("R6-1 重复执行前置：首单未完成", False, "跳过重复执行与复投断言")
            return
        token = r6_1_execute_token
        st_same, body_same = execute_plan(api, r6_1_plan1_id, token)
        msg_same = error_msg(body_same)
        code_same = body_same.get("code") if isinstance(body_same, dict) else None
        ok_reject = st_same in (400, 409)
        report.check(
            "R6-1 重复 execute（同 token）被拒绝且不新增订单",
            ok_reject and (st_same == 400 or "计划未审批" in msg_same or "EXECUTED" in msg_same),
            f"status={st_same} code={code_same} body={json.dumps(body_same, ensure_ascii=False)[:300]}",
        )
        ctx.setdefault("prechecks", {})["R6-1"]["repeatSameToken"] = {
            "httpStatus": st_same,
            "code": code_same,
            "message": (body_same or {}).get("message") if isinstance(body_same, dict) else None,
            "messageZh": (body_same or {}).get("messageZh") if isinstance(body_same, dict) else None,
            "briefExpected": "400 ORDER_TOKEN_INVALID",
        }
        if st_same != 400 or code_same != "ORDER_TOKEN_INVALID":
            report.note(
                "重复 execute（同 token）实际响应与任务说明不同：接口先校验计划状态（当前 EXECUTED）返回 409，"
                f"实际 status={st_same} code={code_same}；已按“被拒绝且不新增订单”记录。"
            )
        snap_a = snapshot(api, trades["T1"]["publicId"])
        cash_a = account_cash(api, accounts["A1"]["publicId"])

        # 重新预检 + execute
        plan_raw, input_map, computed_map = get_plan_from_page(api, accounts["A1"]["publicId"], r6_1_plan1_id)
        pre_body = build_precheck_body(plan_raw, input_map, computed_map, accounts["A1"]["publicId"])
        pre_status, pre_resp = run_precheck(api, pre_body)
        pre_summary = summarize_precheck(pre_status, pre_resp)
        ctx["prechecks"]["R6-1"]["repeatNewPrecheck"] = pre_summary
        token2 = pre_resp.get("orderToken") if isinstance(pre_resp, dict) else None
        report.check(
            "R6-1 再次预检返回 allowed=true 且签发新 orderToken",
            pre_status == 200 and pre_summary.get("allowed") is True and bool(token2),
            json.dumps(pre_summary, ensure_ascii=False)[:400],
        )
        if token2:
            st_new, body_new = execute_plan(api, r6_1_plan1_id, token2)
            msg_new = error_msg(body_new)
            report.check(
                "R6-1 新 token execute 返回 409（计划未审批，当前 EXECUTED）",
                st_new == 409 and "计划未审批" in msg_new and "EXECUTED" in msg_new,
                f"status={st_new} body={json.dumps(body_new, ensure_ascii=False)[:300]}",
            )
            ctx["prechecks"]["R6-1"]["repeatNewTokenExecute"] = {
                "httpStatus": st_new,
                "error": body_new if isinstance(body_new, dict) else str(body_new)[:300],
            }

        # 原样复投 bar1
        repost_payload = ingest_batch(
            ingest, [bar1_seconds["X1"]], report, "R6-1 复投 X1 bar1",
            expect_changed=0, expect_unchanged=1,
        )
        ctx["repostBar1Response"] = repost_payload
        time.sleep(10)
        snap_b = snapshot(api, trades["T1"]["publicId"])
        cash_b = account_cash(api, accounts["A1"]["publicId"])
        report.check(
            "R6-1 重复执行与复投后 counts/orderIds/fills/position/cash 不变",
            snap_a["orders"]["total"] == 1
            and snap_b["orders"]["total"] == 1
            and snap_a["fills"]["total"] == 1
            and snap_b["fills"]["total"] == 1
            and snap_a["positions"]["total"] == 1
            and snap_b["positions"]["total"] == 1
            and snap_b["plans"]["total"] == 1
            and str(snap_a["orders"]["items"][0].get("publicId")) == str(snap_b["orders"]["items"][0].get("publicId"))
            and snap_a["positions"]["items"][0].get("quantity") == snap_b["positions"]["items"][0].get("quantity")
            and cash_a == cash_b,
            f"before orders={snap_a['orders']['total']} fills={snap_a['fills']['total']} "
            f"positions={snap_a['positions']['total']} cash={cash_a}; after orders={snap_b['orders']['total']} "
            f"fills={snap_b['fills']['total']} positions={snap_b['positions']['total']} cash={cash_b}",
        )

    safe_step(report, "R6-1 bar1 重复执行与复投", r6_1_repeat_step)

    if r6_1_plan_seen_at is not None:
        ctx.setdefault("timeline", []).append({
            "at": iso_z(r6_1_plan_seen_at),
            "step": "R6-1 bar1 计划首次观测",
            "detail": "",
        })

    # ------------------------------------------------------------------
    # +13m00s：通过 ownership 核对 helper 停止 execution engine
    # ------------------------------------------------------------------
    engine_stopped_by_run = False
    old_exec_pid: str | None = None
    wait_until(t0 + timedelta(seconds=780), "+13m00s 停止 execution engine")
    step(ctx, "停止 execution engine（ownership 核对）", "要求 R6-1 成交已完成")
    report.check(
        "R6-1 在停引擎前已完成成交",
        r6_1_filled,
        f"r6_1_filled={r6_1_filled}",
    )

    def stop_engine_step() -> None:
        nonlocal engine_stopped_by_run, old_exec_pid
        rc, out, err = run_wrapper("__stop_execution", timeout=90)
        detail = (out + ("\n" + err if err else "")).strip()
        ctx["engine"]["stop"] = {
            "rc": rc,
            "output": detail[:1200],
        }
        kv = parse_kv_lines(out)
        old_exec_pid = kv.get("OLD_PID")
        ok_stop = rc == 0 and kv.get("STOP_OK") == "1" and (old_exec_pid or "").isdigit()
        report.check(
            "停止 execution engine 包装返回 STOP_OK=1（ownership 已核对）",
            ok_stop,
            f"rc={rc} OLD_PID={old_exec_pid} output={detail[:500]}",
        )
        if ok_stop:
            old_pid_int = int(old_exec_pid)
            pid_file = Path(os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e")) / "execution.pid"
            report.check(
                "旧 execution pid 已退出且 pid 文件已移除",
                not proc_alive(old_pid_int) and not pid_file.exists(),
                f"old_pid={old_pid_int} alive={proc_alive(old_pid_int)} pid_file_exists={pid_file.exists()}",
            )
            ctx["engine"]["oldPid"] = old_pid_int
            ctx["engine"]["stopOwnership"] = {
                "execution_pid": kv.get("execution_pid"),
                "execution_starttime": kv.get("execution_starttime"),
                "execution_cmd": kv.get("execution_cmd"),
            }
            engine_stopped_by_run = True
        else:
            engine_stopped_by_run = proc_alive(int(old_exec_pid)) if (old_exec_pid or "").isdigit() else False
            report.check("停止 execution engine 失败", False, detail[:600])

    safe_step(report, "停止 execution engine", stop_engine_step)

    # ------------------------------------------------------------------
    # +15m20s：bar2（close=113）三标的一起投递
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=920), "+15m20s 投递 bar2 (close=113)")
    step(ctx, "投递 bar2（close=113）", "X1/X2/X3")
    ingest_batch(
        ingest,
        [all_candles[k][2] for k in ("X1", "X2", "X3")],
        report, "bar2（close=113）", expect_changed=3, expect_unchanged=0,
    )
    bar2_open = bar_open(t0, 2)

    def r6_1_bar2_step() -> None:
        def probe():
            snap = snapshot(api, trades["T1"]["publicId"])
            plans = snap["plans"]["items"]
            draft = [p for p in plans if p.get("status") == "DRAFT"]
            if snap["plans"]["total"] == 2 and len(draft) == 1 and snap["orders"]["total"] == 1:
                return snap
            return None
        snap = poll_value("R6-1 bar2 第二份 DRAFT 计划", probe, 90)
        report.check(
            "R6-1 bar2 产生第二份计划 DRAFT（orders 仍 1，不自动下单）",
            snap is not None,
            "等待 90s 超时" if snap is None else json.dumps(
                {"plans": [(p.get("publicId"), p.get("status"), p.get("origin")) for p in snap["plans"]["items"]],
                 "orders": snap["orders"]["total"]}, ensure_ascii=False,
            )[:400],
        )
        if snap is None:
            return
        plan2 = next((p for p in snap["plans"]["items"] if p.get("status") == "DRAFT"), {})
        report.check(
            "R6-1 第二份计划字段 DRAFT/SIGNAL 且 orderPublicId 为空",
            plan2.get("status") == "DRAFT" and plan2.get("origin") == "SIGNAL"
            and not plan2.get("orderPublicId"),
            json.dumps(plan2, ensure_ascii=False)[:400],
        )
        ctx["signals"]["T1"]["bar2"] = {
            "planPublicId": plan2.get("publicId"),
            "signal": find_signal_by_bar(
                fetch_page(api, trades["T1"]["publicId"], "signals").get("items") or [], bar2_open
            ),
        }

    safe_step(report, "R6-1 bar2 计划观察", r6_1_bar2_step)

    def r6_2_bar2_step() -> None:
        def probe():
            snap = snapshot(api, trades["T2"]["publicId"])
            plans = snap["plans"]["items"]
            if (
                snap["plans"]["total"] == 2
                and any(p.get("status") == "DRAFT" and p.get("executionNote") == FROZEN_NOTE for p in plans)
                and snap["orders"]["total"] == 0
            ):
                return snap
            return None
        snap = poll_value("R6-2 bar2 冻结说明计划 DRAFT（第二份）", probe, 90)
        report.check(
            "R6-2 bar2 新计划 DRAFT 带冻结说明、orders 仍 0",
            snap is not None,
            "等待 90s 超时" if snap is None else json.dumps(
                {"plans": [(p.get("publicId"), p.get("status"), p.get("executionNote")) for p in snap["plans"]["items"]],
                 "orders": snap["orders"]["total"]}, ensure_ascii=False,
            )[:400],
        )
        if snap is None:
            return
        plan2 = next((p for p in snap["plans"]["items"] if p.get("status") == "DRAFT"), {})
        report.check(
            "R6-2 第二份计划 DRAFT 且 executionNote 冻结说明",
            plan2.get("status") == "DRAFT" and plan2.get("executionNote") == FROZEN_NOTE,
            json.dumps(plan2, ensure_ascii=False)[:300],
        )
        ctx["signals"]["T2"]["bar2"] = {
            "planPublicId": plan2.get("publicId"),
            "signal": find_signal_by_bar(
                fetch_page(api, trades["T2"]["publicId"], "signals").get("items") or [], bar2_open
            ),
        }

    safe_step(report, "R6-2 bar2 计划观察", r6_2_bar2_step)

    t3_new_order_public_id: str | None = None

    def r6_3_bar2_step() -> None:
        nonlocal t3_new_order_public_id
        before_order_ids = {
            str(o.get("publicId"))
            for o in ctx.get("signals", {}).get("T3", {}).get("bar1_order_ids", [])
        }
        def probe():
            snap = snapshot(api, trades["T3"]["publicId"])
            new_orders = [
                o for o in snap["orders"]["items"]
                if o.get("status") == "NEW"
                and str(o.get("publicId")) not in before_order_ids
            ]
            if snap["orders"]["total"] == 2 and len(new_orders) == 1 and snap["fills"]["total"] == 1:
                return snap
            return None
        snap = poll_value("R6-3 bar2 产生 NEW 未成交订单", probe, 60)
        report.check(
            "R6-3 bar2 产生 NEW 订单（引擎已停，fills 仍 1）",
            snap is not None,
            "等待 60s 超时" if snap is None else json.dumps(
                {"orders": [(o.get("publicId"), o.get("status")) for o in snap["orders"]["items"]],
                 "fills": snap["fills"]["total"]}, ensure_ascii=False,
            )[:400],
        )
        if snap is None:
            return
        new_order = next(o for o in snap["orders"]["items"] if o.get("status") == "NEW")
        t3_new_order_public_id = new_order.get("publicId")
        ctx["signals"]["T3"]["bar2"] = {
            "orderPublicId": t3_new_order_public_id,
            "signal": find_signal_by_bar(
                fetch_page(api, trades["T3"]["publicId"], "signals").get("items") or [], bar2_open
            ),
        }
        report.check(
            "R6-3 bar2 新订单 status=NEW、fills=1、positions=1",
            new_order.get("status") == "NEW" and snap["fills"]["total"] == 1
            and snap["positions"]["total"] == 1,
            f"order={new_order.get('publicId')} fills={snap['fills']['total']} positions={snap['positions']['total']}",
        )
        plans = snap["plans"]["items"]
        new_plan = next((p for p in plans if str(p.get("orderPublicId")) == str(t3_new_order_public_id)), {})
        ctx["signals"]["T3"]["bar2"]["planPublicId"] = new_plan.get("publicId")
        report.check(
            "R6-3 bar2 新计划 EXECUTED 且关联 NEW 订单",
            new_plan.get("status") == "EXECUTED"
            and str(new_plan.get("orderPublicId")) == str(t3_new_order_public_id),
            json.dumps(new_plan, ensure_ascii=False)[:300],
        )

    safe_step(report, "R6-3 bar2 NEW 订单观察", r6_3_bar2_step)

    record_stage(ctx, "bar2-complete")

    # ------------------------------------------------------------------
    # +16m00s：解冻 A2（T2 保持 PAUSED，不自动恢复）
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=960), "+16m00s 解冻 A2")
    step(ctx, "解冻 A2", "校验 T2 仍 PAUSED、诊断 SUSPENDED BLOCK / ACCOUNT OK、无 RESUMED")
    safe_step(report, "解冻 A2", lambda: (
        unfreeze_account(api, accounts["A2"]["publicId"], report, "A2 解冻"),
        _check_t2_after_unfreeze(api, report, ctx, trades, accounts),
    ))

    # ------------------------------------------------------------------
    # +16m10s：关闭 T3（保留持仓、撤销 NEW 挂单、订阅 OFF、执行模式 MANUAL）
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=970), "+16m10s 关闭 T3")
    step(ctx, "disable T3", "closePositions=false")
    t3_before_disable: dict[str, Any] = {}

    def disable_t3_step() -> None:
        before_snap = snapshot(api, trades["T3"]["publicId"])
        before_cash = account_cash(api, accounts["A3"]["publicId"])
        t3_disable_before = trade_counts(api, trades["T3"]["publicId"], accounts["A3"]["publicId"])
        t3_before_disable["pos_qty"] = (
            before_snap["positions"]["items"][0].get("quantity")
            if before_snap["positions"]["items"] else None
        )
        t3_before_disable["cash"] = dec_text(before_cash)
        st, body = disable_trade(api, trades["T3"]["publicId"])
        report.check(
            "R6-3 disable T3 返回 200（enabled=false, status=OFF）",
            st == 200 and isinstance(body, dict)
            and body.get("enabled") is False and body.get("status") == "OFF",
            f"status={st} body={json.dumps(body, ensure_ascii=False)[:400]}",
        )
        detail = get_task(api, trades["T3"]["publicId"])
        report.check(
            "R6-3 关闭后 T3 详情 enabled=false/status=OFF",
            detail.get("enabled") is False and detail.get("status") == "OFF"
            and detail.get("pauseReason") is None,
            json.dumps({k: detail.get(k) for k in ("enabled", "status", "pauseReason")}, ensure_ascii=False),
        )
        after_snap = snapshot(api, trades["T3"]["publicId"])
        after_cash = account_cash(api, accounts["A3"]["publicId"])
        pos_qty_after = (
            after_snap["positions"]["items"][0].get("quantity")
            if after_snap["positions"]["items"] else None
        )
        report.check(
            "R6-3 关闭保留持仓（positions total=1、数量不变）且现金不变",
            after_snap["positions"]["total"] == 1
            and pos_qty_after == t3_before_disable.get("pos_qty")
            and dec_text(after_cash) == t3_before_disable.get("cash"),
            f"positions={after_snap['positions']['total']} qty_before={t3_before_disable.get('pos_qty')} "
            f"qty_after={pos_qty_after} cash_before={t3_before_disable.get('cash')} cash_after={dec_text(after_cash)}",
        )
        sub_ev = verify_subscription(
            api, strategies["S3"]["publicId"], symbols["X3"]["instrumentId"],
            accounts["A3"]["publicId"], trades["T3"]["allocationPublicId"],
            report, "R6-3 关闭后", "PAUSED", "OFF",
        )
        if sub_ev is not None:
            ctx.setdefault("subscriptions", {})["T3-after-disable"] = sub_ev
        strategy_numeric = ctx.get("signals", {}).get("T3", {}).get("bar1", {}).get("planStrategyId")
        if strategy_numeric is None:
            try:
                plan_id = ctx["signals"]["T3"]["bar1"]["planPublicId"]
                strategy_numeric = api.get(f"/api/v1/position-plans/{plan_id}").get("strategyId")
            except Exception:  # noqa: BLE001
                strategy_numeric = None
        em_status, em_body, em_query = get_execution_mode(
            api, accounts["A3"]["publicId"], symbols["X3"]["instrumentId"], strategy_numeric
        )
        ctx.setdefault("executionModes", {})["T3-after-disable"] = {
            "query": em_query, "status": em_status, "body": em_body,
        }
        report.check(
            "R6-3 关闭后执行模式行复位为 MANUAL",
            em_status == 200 and isinstance(em_body, dict) and em_body.get("mode") == "MANUAL"
            and str(em_body.get("accountPublicId")) == str(accounts["A3"]["publicId"]),
            f"query={em_query} status={em_status} body={json.dumps(em_body, ensure_ascii=False)[:300]}",
        )
        logs = get_logs(api, trades["T3"]["publicId"])
        disabled_hits = logs_match(
            logs, event="DISABLED", message_contains="撤销未成交模拟挂单 1 笔", level="INFO"
        )
        report.check(
            "R6-3 关闭日志含 DISABLED（INFO，撤销未成交模拟挂单 1 笔）",
            bool(disabled_hits),
            json.dumps(disabled_hits[:1], ensure_ascii=False)[:400],
        )
        cancelled = find_by_id(after_snap["orders"]["items"], t3_new_order_public_id)
        report.check(
            "R6-3 原 NEW 订单已 CANCELLED，fills 仍 1",
            t3_new_order_public_id is not None and cancelled is not None
            and cancelled.get("status") == "CANCELLED"
            and after_snap["fills"]["total"] == 1,
            f"order={t3_new_order_public_id} status={cancelled.get('status') if cancelled else None} "
            f"fills={after_snap['fills']['total']}",
        )
        diag_snap = diagnosis_snapshot(api, trades["T3"]["publicId"])
        diag = diag_snap
        enabled_chk = diag_entry(diag, "ENABLED")
        ctx["diagnosisAfterDisable"] = diag_snap
        report.check(
            "R6-3 关闭后诊断 ENABLED BLOCK 交易未开启",
            isinstance(enabled_chk, dict) and enabled_chk.get("level") == "BLOCK"
            and "交易未开启" in str(enabled_chk.get("message"))
            and diag.get("status") == "BLOCKED",
            f"status={diag.get('status')} checks={diag_text(diag)}",
        )
        report.check(
            "R12 R6-3 关闭后诊断回放视图：OFF/enabled=false/pauseReason=null/accountStatus=ACTIVE",
            diag_snap.get("tradeView") == {
                "status": "OFF", "enabled": False,
                "pauseReason": None, "accountStatus": "ACTIVE",
            },
            json.dumps(diag_snap.get("tradeView"), ensure_ascii=False),
        )
        # R12 R6-3：关闭撤销 NEW 订单后，Java 对账（30s）应在 120s 内把关联计划置为终态 REJECTED
        bar2_plan_id = (ctx.get("signals", {}).get("T3", {}).get("bar2") or {}).get("planPublicId")
        if not bar2_plan_id:
            hit = next(
                (p for p in after_snap["plans"]["items"]
                 if str(p.get("orderPublicId")) == str(t3_new_order_public_id)),
                {},
            )
            bar2_plan_id = hit.get("publicId")
        ctx.setdefault("signals", {}).setdefault("T3", {}).setdefault("bar2", {})["planPublicId"] = bar2_plan_id
        if not bar2_plan_id:
            report.check("R12 R6-3 撤单计划转 REJECTED 前置：缺计划 publicId", False, "无法验证")
            return

        def probe_cancelled_plan() -> dict[str, Any] | None:
            pl = api.get(f"/api/v1/position-plans/{bar2_plan_id}")
            if pl.get("status") in ("REJECTED", "EXPIRED"):
                return pl
            return None

        cancelled_plan = poll_value("R12 R6-3 撤单计划转终态 REJECTED", probe_cancelled_plan, 120)
        cancelled_note = str((cancelled_plan or {}).get("executionNote") or "")
        report.check(
            "R12 R6-3 关闭后 ≤120s 计划变为 REJECTED 且 executionNote 以“订单已撤销”开头",
            cancelled_plan is not None
            and cancelled_plan.get("status") == "REJECTED"
            and cancelled_note.startswith("订单已撤销")
            and "计划不再执行，不会补单" in cancelled_note,
            "等待 120s 超时" if cancelled_plan is None else json.dumps(
                {"status": cancelled_plan.get("status"), "executionNote": cancelled_note},
                ensure_ascii=False,
            ),
        )
        t3_cancel_before = trade_counts(api, trades["T3"]["publicId"], accounts["A3"]["publicId"])
        token = fresh_plan_token(
            api, bar2_plan_id, accounts["A3"]["publicId"], ctx, "R12-R6-3-cancelled-execute"
        )
        ex_status, ex_body = execute_plan(api, bar2_plan_id, token)
        ex_msg = error_msg(ex_body)
        report.check(
            "R12 R6-3 终态计划 execute 返回 409（计划未审批，当前 REJECTED）",
            ex_status == 409 and "计划未审批" in ex_msg and "REJECTED" in ex_msg,
            f"status={ex_status} body={json.dumps(ex_body, ensure_ascii=False)[:400]}",
        )
        ae_status, ae_body = call_raw(
            api, "POST", f"/api/v1/position-plans/{bar2_plan_id}/auto-execute", None
        )
        ae_msg = error_msg(ae_body)
        report.check(
            "R12 R6-3 终态计划 auto-execute 返回 409（计划状态不允许自动执行：REJECTED）",
            ae_status == 409 and "计划状态不允许自动执行" in ae_msg and "REJECTED" in ae_msg,
            f"status={ae_status} body={json.dumps(ae_body, ensure_ascii=False)[:400]}",
        )
        time.sleep(2)
        plan_after = api.get(f"/api/v1/position-plans/{bar2_plan_id}")
        report.check(
            "R12 R6-3 两次拒绝后计划仍 REJECTED、说明不变",
            plan_after.get("status") == "REJECTED"
            and str(plan_after.get("executionNote") or "").startswith("订单已撤销"),
            json.dumps(
                {"status": plan_after.get("status"), "executionNote": plan_after.get("executionNote")},
                ensure_ascii=False,
            ),
        )
        t3_cancel_after = trade_counts(api, trades["T3"]["publicId"], accounts["A3"]["publicId"])
        orders_by = t3_cancel_after["ordersByStatus"]
        report.check(
            "R12 R6-3 两次拒绝后订单仍 2（1 FILLED + 1 CANCELLED）、fills 1、现金不变",
            t3_cancel_before == t3_cancel_after
            and t3_cancel_after["orders"] == 2
            and orders_by == {"CANCELLED": 1, "FILLED": 1}
            and t3_cancel_after["fills"] == 1
            and t3_cancel_after["positions"] == 1,
            counts_detail(t3_cancel_before, t3_cancel_after),
        )
        ctx.setdefault("r11", {})["t3CancelledAfterDisable"] = {
            "beforeDisable": t3_disable_before,
            "planStatus": (cancelled_plan or {}).get("status"),
            "executionNote": cancelled_note,
            "executeHttpStatus": ex_status,
            "executeMessage": ex_body.get("message") if isinstance(ex_body, dict) else str(ex_body)[:300],
            "autoExecuteHttpStatus": ae_status,
            "autoExecuteMessage": ae_body.get("message") if isinstance(ae_body, dict) else str(ae_body)[:300],
            "before": t3_cancel_before,
            "after": t3_cancel_after,
        }

    safe_step(report, "disable T3", disable_t3_step)
    record_stage(ctx, "after-disable-t3")

    # ------------------------------------------------------------------
    # +16m25s：重启 execution engine（ownership 核对）；≥20s 后订单仍 CANCELLED
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=985), "+16m25s 启动 execution engine")
    step(ctx, "启动 execution engine（ownership 核对）", "")

    def start_engine_step() -> None:
        nonlocal engine_stopped_by_run
        rc, out, err = run_wrapper("__start_execution", timeout=150)
        detail = (out + ("\n" + err if err else "")).strip()
        kv = parse_kv_lines(out)
        new_pid = kv.get("NEW_PID")
        ctx["engine"]["start"] = {
            "rc": rc,
            "output": detail[:1200],
            "newPid": new_pid,
            "oldPid": old_exec_pid,
        }
        ok = (
            rc == 0
            and kv.get("START_OK") == "1"
            and kv.get("CHECK_WORKERS_RC") == "0"
            and (new_pid or "").isdigit()
            and new_pid != old_exec_pid
        )
        report.check(
            "重启 execution engine：START_OK=1、check_workers RC=0、出现新 live pid",
            ok and proc_alive(int(new_pid)) if (new_pid or "").isdigit() else False,
            f"rc={rc} old={old_exec_pid} new={new_pid} output={detail[:500]}",
        )
        if ok:
            new_pid_int = int(new_pid)
            report.check(
                "新 execution engine pid 存活、ownership 三项与 pid 文件一致",
                proc_alive(new_pid_int)
                and str(kv.get("execution_pid")) == str(new_pid_int)
                and bool(kv.get("execution_starttime"))
                and bool(kv.get("execution_cmd")),
                f"pid={new_pid_int} execution_pid={kv.get('execution_pid')} "
                f"starttime={kv.get('execution_starttime')} cmd={kv.get('execution_cmd')}",
            )
            ctx["engine"]["newPid"] = new_pid_int
            ctx["engine"]["startOwnership"] = {
                "execution_pid": kv.get("execution_pid"),
                "execution_starttime": kv.get("execution_starttime"),
                "execution_cmd": kv.get("execution_cmd"),
            }
            engine_stopped_by_run = False
        else:
            report.check("启动 execution engine 失败", False, detail[:600])

    safe_step(report, "启动 execution engine", start_engine_step)

    def post_restart_check() -> None:
        time.sleep(20)
        snap = snapshot(api, trades["T3"]["publicId"])
        cancelled = find_by_id(snap["orders"]["items"], t3_new_order_public_id)
        report.check(
            "重启引擎 ≥20s 后原 NEW 订单仍 CANCELLED、fills 仍 1",
            cancelled is not None and cancelled.get("status") == "CANCELLED"
            and snap["fills"]["total"] == 1,
            f"order={t3_new_order_public_id} status={cancelled.get('status') if cancelled else None} "
            f"fills={snap['fills']['total']}",
        )

    safe_step(report, "重启后订单保持撤销", post_restart_check)

    # ------------------------------------------------------------------
    # +20m20s：投递 X3 bar3（关闭期间）；+20m50 恢复 T2；+21m10 投递 X2 bar3
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=1220), "+20m20s 投递 X3 bar3（关闭期间）")
    step(ctx, "投递 X3 bar3（关闭期间）", "close=114")
    ingest_batch(
        ingest, [all_candles["X3"][3]], report, "X3 bar3（关闭期间）",
        expect_changed=1, expect_unchanged=0,
    )
    t3_before_bar3 = snapshot(api, trades["T3"]["publicId"])
    t3_bar3_posted_at = now_utc()
    bar3_open = bar_open(t0, 3)

    wait_until(t0 + timedelta(seconds=1250), "+20m50s T2 显式恢复（enable）")
    step(ctx, "R6-2 显式恢复 T2", "POST /trade-tasks/T2/enable {}")

    def resume_t2_step() -> None:
        body = enable_trade(api, trades["T2"]["publicId"], report, "T2 恢复")
        if body is None:
            return
        detail = get_task(api, trades["T2"]["publicId"])
        report.check(
            "R6-2 显式恢复后 T2 RUNNING、pauseReason=null",
            detail.get("status") == "RUNNING" and detail.get("pauseReason") is None
            and detail.get("enabled") is True,
            json.dumps(
                {k: detail.get(k) for k in ("status", "pauseReason", "enabled", "allocationPublicId")},
                ensure_ascii=False,
            ),
        )
        logs = get_logs(api, trades["T2"]["publicId"])
        resumed = logs_match(logs, event="RESUMED", message_contains="恢复交易运行", level="INFO")
        report.check(
            "R6-2 恢复日志含 RESUMED（恢复交易运行）",
            bool(resumed),
            json.dumps(resumed[:1], ensure_ascii=False)[:400],
        )
        verify_subscription(
            api, strategies["S2"]["publicId"], symbols["X2"]["instrumentId"],
            accounts["A2"]["publicId"], trades["T2"]["allocationPublicId"],
            report, "R6-2 恢复后", "ACTIVE", "PAPER",
        )
        ctx["signals"]["T2"]["resumedAt"] = iso_z(now_utc())
        # F-09：显式恢复后记录 T2 诊断（含页面回放视图）
        ctx["diagnosisAfterResume"] = diagnosis_snapshot(api, trades["T2"]["publicId"])
        ar_last = diag_entry(ctx["diagnosisAfterResume"], "LAST_REJECTION")
        report.check(
            "R12 R6-2 恢复后诊断快照已记录（LAST_REJECTION WARN 账户冻结说明，非人工确认文案）",
            isinstance(ar_last, dict) and ar_last.get("level") == "WARN"
            and "账户冻结，信号计划未自动执行" in str(ar_last.get("message") or "")
            and "执行方式为人工确认" not in str(ar_last.get("message") or "")
            and "执行方式为人工确认" not in str(ar_last.get("hint") or ""),
            json.dumps(
                {"check": ar_last, "tradeView": ctx["diagnosisAfterResume"].get("tradeView")},
                ensure_ascii=False,
            )[:700],
        )
        report.check(
            "R12 R6-2 恢复后诊断回放视图：RUNNING/enabled=true/pauseReason=null/accountStatus=ACTIVE",
            ctx["diagnosisAfterResume"].get("tradeView") == {
                "status": "RUNNING", "enabled": True,
                "pauseReason": None, "accountStatus": "ACTIVE",
            },
            json.dumps(ctx["diagnosisAfterResume"].get("tradeView"), ensure_ascii=False),
        )
        # R12 R6-2（+20m50s）：批准剩余冻结期 DRAFT 计划（bar2）并用新 token 执行
        # → 信号 bar 收盘早于本次 RESUMED 生效时间 → 409 信号早于交易本次生效时间
        bar2_plan_id = (ctx.get("signals", {}).get("T2", {}).get("bar2") or {}).get("planPublicId")
        expected_stale_note = "信号早于交易本次生效时间（"
        if bar2_plan_id:
            ast, abody = approve_plan(api, bar2_plan_id)
            report.check(
                "R12 R6-2 恢复后审批剩余冻结期 DRAFT 计划返回 200（APPROVED）",
                ast == 200 and isinstance(abody, dict) and abody.get("status") == "APPROVED",
                f"status={ast} body={json.dumps(abody, ensure_ascii=False)[:300]}",
            )
            token = fresh_plan_token(
                api, bar2_plan_id, accounts["A2"]["publicId"], ctx, "R12-R6-2-resumed-execute"
            )
            t2_resume_before = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
            ex_status, ex_body = execute_plan(api, bar2_plan_id, token)
            ex_msg = error_msg(ex_body)
            report.check(
                "R12 R6-2 恢复后旧 DRAFT 计划 execute 返回 409（信号早于交易本次生效时间）",
                ex_status == 409 and "信号早于交易本次生效时间" in ex_msg
                and "请等待新的信号计划" in ex_msg,
                f"status={ex_status} body={json.dumps(ex_body, ensure_ascii=False)[:400]}",
            )
            plan_after = api.get(f"/api/v1/position-plans/{bar2_plan_id}")
            note = str(plan_after.get("executionNote") or "")
            report.check(
                "R12 R6-2 恢复后旧计划仍 APPROVED 且 executionNote 含“信号早于交易本次生效时间”",
                plan_after.get("status") == "APPROVED"
                and note.startswith(expected_stale_note)
                and "未执行计划：请等待新的信号计划" in note,
                json.dumps(
                    {"planStatus": plan_after.get("status"), "executionNote": note},
                    ensure_ascii=False,
                ),
            )
            time.sleep(2)
            t2_resume_after = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
            report.check(
                "R12 R6-2 恢复后旧计划执行被拒无新订单/成交、现金不变",
                t2_resume_after["orders"] == t2_resume_before["orders"] == 0
                and t2_resume_after["fills"] == t2_resume_before["fills"] == 0
                and t2_resume_after["cash"] == t2_resume_before["cash"] == "10000",
                counts_detail(t2_resume_before, t2_resume_after),
            )
            ctx.setdefault("r11", {})["t2AfterResumeOldPlan"] = {
                "httpStatus": ex_status,
                "message": ex_body.get("message") if isinstance(ex_body, dict) else str(ex_body)[:300],
                "planStatus": plan_after.get("status"),
                "executionNote": note,
                "before": t2_resume_before,
                "after": t2_resume_after,
            }
        else:
            report.check("R12 R6-2 恢复后旧计划执行前置：缺 bar2 计划 id", False, "无法验证生效时间守卫")

    safe_step(report, "R6-2 显式恢复", resume_t2_step)

    wait_until(t0 + timedelta(seconds=1270), "+21m10s 投递 X2 bar3（恢复前已收盘）")
    step(ctx, "投递 X2 bar3（恢复前已收盘）", "close=114")
    ingest_batch(
        ingest, [all_candles["X2"][3]], report, "X2 bar3",
        expect_changed=1, expect_unchanged=0,
    )
    t3_mid = snapshot(api, trades["T3"]["publicId"])

    def r6_2_bar3_step() -> None:
        def probe():
            snap = snapshot(api, trades["T2"]["publicId"])
            sig = find_signal_by_bar(snap["signals"]["items"], bar3_open)
            if snap["signals"]["total"] >= 3 and sig is not None:
                return snap
            return None
        snap = poll_value("R6-2 bar3 新信号行", probe, 60)
        report.check(
            "R6-2 bar3 产生新信号行（关闭/恢复边界）",
            snap is not None,
            "等待 60s 超时" if snap is None else f"signals={snap['signals']['total']}",
        )
        if snap is None:
            return
        sig = find_signal_by_bar(snap["signals"]["items"], bar3_open) or {}
        signal_id = sig.get("id")
        ctx["signals"]["T2"]["bar3"] = {"signalId": signal_id, "barTime": sig.get("barTime")}
        mapping = tail.wait_skip_for([int(signal_id)], 45) if signal_id is not None else {}
        reason = mapping.get(int(signal_id)) if signal_id is not None else None
        ctx["signals"]["T2"]["bar3"]["skipReason"] = reason
        report.check(
            "R6-2 bar3 信号被 SIGNAL_BEFORE_TASK_ENABLED 跳过（Java 日志按 signal id）",
            reason == "SIGNAL_BEFORE_TASK_ENABLED",
            f"signalId={signal_id} reason={reason}",
        )
        time.sleep(5)
        snap2 = snapshot(api, trades["T2"]["publicId"])
        report.check(
            "R6-2 bar3 无新计划/订单（plans=2, orders=0）",
            snap2["plans"]["total"] == 2 and snap2["orders"]["total"] == 0
            and snap2["fills"]["total"] == 0,
            f"plans={snap2['plans']['total']} orders={snap2['orders']['total']} fills={snap2['fills']['total']}",
        )

    safe_step(report, "R6-2 bar3 跳过观察", r6_2_bar3_step)

    # 复投 X2 bar1 与 bar2（冻结期行情）
    def r6_2_repost_step() -> None:
        before = snapshot(api, trades["T2"]["publicId"])
        before_cash = account_cash(api, accounts["A2"]["publicId"])
        ingest_batch(
            ingest, [all_candles["X2"][1], all_candles["X2"][2]], report, "R6-2 复投 X2 bar1+bar2",
            expect_changed=0, expect_unchanged=2,
        )
        time.sleep(5)
        after = snapshot(api, trades["T2"]["publicId"])
        after_cash = account_cash(api, accounts["A2"]["publicId"])
        report.check(
            "R6-2 复投冻结期 bar1/bar2 后 plans/orders/fills/positions/cash 不变（冻结期零补单）",
            before["plans"]["total"] == after["plans"]["total"] == 2
            and before["orders"]["total"] == after["orders"]["total"] == 0
            and before["fills"]["total"] == after["fills"]["total"] == 0
            and before["positions"]["total"] == after["positions"]["total"] == 0
            and before_cash == after_cash,
            f"plans={after['plans']['total']} orders={after['orders']['total']} fills={after['fills']['total']} "
            f"positions={after['positions']['total']} cash={after_cash}",
        )

    safe_step(report, "R6-2 冻结期行情复投", r6_2_repost_step)

    # 到 +21m20s（X3 bar3 投递 60s 后）断言关闭期间零新增
    wait_until(t3_bar3_posted_at + timedelta(seconds=60), "X3 bar3 投递后 60s 边界")
    safe_step(report, "R6-3 关闭期间零新增", lambda: _check_t3_disabled_silent(
        api, report, ctx, trades, t3_before_bar3, t3_mid, t3_new_order_public_id
    ))
    record_stage(ctx, "bar3-skipped")

    # ------------------------------------------------------------------
    # +25m20s：X2 bar4（close=115）恢复后新鲜行情 → 成交
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=1520), "+25m20s 投递 X2 bar4 (close=115)")
    step(ctx, "投递 X2 bar4（close=115）", "恢复后新鲜有效行情")
    ingest_batch(
        ingest, [all_candles["X2"][4]], report, "X2 bar4（close=115）",
        expect_changed=1, expect_unchanged=0,
    )
    bar4_open = bar_open(t0, 4)

    def r6_2_bar4_step() -> None:
        def probe():
            snap = snapshot(api, trades["T2"]["publicId"])
            if (
                snap["plans"]["total"] == 3
                and any(p.get("status") == "EXECUTED" for p in snap["plans"]["items"])
                and snap["orders"]["total"] == 1
                and any(o.get("status") == "FILLED" for o in snap["orders"]["items"])
                and snap["fills"]["total"] == 1
                and snap["positions"]["total"] == 1
            ):
                return snap
            return None
        snap = poll_value("R6-2 bar4 计划 EXECUTED + 订单 FILLED", probe, 120)
        report.check(
            "R6-2 bar4 恢复后新鲜行情执行成交（plans=3, orders=1, fills=1, positions=1）",
            snap is not None,
            "等待 120s 超时" if snap is None else
            f"plans={snap['plans']['total']} orders={snap['orders']['total']} "
            f"fills={snap['fills']['total']} positions={snap['positions']['total']}",
        )
        if snap is None:
            return
        plan = next((p for p in snap["plans"]["items"] if p.get("status") == "EXECUTED"), {})
        order = next((o for o in snap["orders"]["items"] if o.get("status") == "FILLED"), {})
        fill = snap["fills"]["items"][0]
        position = snap["positions"]["items"][0]
        cash = account_cash(api, accounts["A2"]["publicId"])
        plan_full = api.get(f"/api/v1/position-plans/{plan.get('publicId')}")
        sig = find_signal_by_bar(
            fetch_page(api, trades["T2"]["publicId"], "signals").get("items") or [], bar4_open
        )
        ctx["signals"]["T2"]["bar4"] = {
            "planPublicId": plan.get("publicId"),
            "orderPublicId": order.get("publicId"),
            "signal": sig,
        }
        check_attribution(
            report, "R6-2 bar4 显式恢复后", api, trades["T2"]["publicId"], accounts["A2"]["publicId"],
            strategies["S2"]["publicId"], symbols["X2"]["instrumentId"],
            trades["T2"]["allocationPublicId"], plan, order, fill, position, cash,
            expected_auto=True, expected_bucket_orders=1, expected_position_count=1,
            expected_signal_id=(sig or {}).get("id"), plan_qty=dec_or_none(plan.get("qty")),
        )
        report.check(
            "R6-2 bar4 订单 autoExecuted=true 且方向 LONG/OPEN",
            order.get("autoExecuted") is True and order.get("direction") == "LONG"
            and order.get("positionEffect") == "OPEN",
            json.dumps(
                {k: order.get(k) for k in ("autoExecuted", "direction", "positionEffect", "leverage")},
                ensure_ascii=False,
            ),
        )

    safe_step(report, "R6-2 bar4 恢复后成交", r6_2_bar4_step)
    record_stage(ctx, "after-bar4-r6-2")

    # ------------------------------------------------------------------
    # +30m50s：T3 重新开启
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=1850), "+30m50s 重新开启 T3")
    step(ctx, "R6-3 重新开启 T3", "POST /trade-tasks/T3/enable {}")

    def reenable_t3_step() -> None:
        logs_before = get_logs(api, trades["T3"]["publicId"])
        enabled_before = len(logs_match(logs_before, event="ENABLED"))
        t2_before_enable = now_utc()
        body = enable_trade(api, trades["T3"]["publicId"], report, "T3 重新开启")
        if body is None:
            return
        detail = get_task(api, trades["T3"]["publicId"])
        report.check(
            "R6-3 重新开启后 T3 RUNNING/enabled=true",
            detail.get("status") == "RUNNING" and detail.get("enabled") is True
            and detail.get("pauseReason") is None,
            json.dumps({k: detail.get(k) for k in ("status", "enabled", "pauseReason")}, ensure_ascii=False),
        )
        sub_ev = verify_subscription(
            api, strategies["S3"]["publicId"], symbols["X3"]["instrumentId"],
            accounts["A3"]["publicId"], trades["T3"]["allocationPublicId"],
            report, "R6-3 重新开启后", "ACTIVE", "PAPER",
        )
        if sub_ev is not None:
            ctx.setdefault("subscriptions", {})["T3-after-reenable"] = sub_ev
        logs_after = get_logs(api, trades["T3"]["publicId"])
        new_enabled = [
            l for l in logs_match(logs_after, event="ENABLED", level="INFO")
            if "开启交易：订阅已启用并绑定资金桶" in str(l.get("message") or "")
            and (parse_instant(l.get("createdAt")) >= t2_before_enable - timedelta(seconds=2)
                 if l.get("createdAt") else False)
        ]
        report.check(
            "R6-3 重新开启日志含新的 ENABLED（开启交易：订阅已启用并绑定资金桶）",
            len(new_enabled) >= 1 and len(logs_match(logs_after, event="ENABLED")) > enabled_before,
            json.dumps(new_enabled[:1], ensure_ascii=False)[:400],
        )
        # R12 R6-3：重新开启后对同一终态计划重复 execute / auto-execute 仍 409，订单/成交/现金不变
        bar2_plan_id = (ctx.get("signals", {}).get("T3", {}).get("bar2") or {}).get("planPublicId")
        if not bar2_plan_id:
            report.check("R12 R6-3 重开后重复拒绝前置：缺计划 publicId", False, "无法验证")
            return
        t3_reenable_before = trade_counts(api, trades["T3"]["publicId"], accounts["A3"]["publicId"])
        token = fresh_plan_token(
            api, bar2_plan_id, accounts["A3"]["publicId"], ctx, "R12-R6-3-reenabled-execute"
        )
        ex_status, ex_body = execute_plan(api, bar2_plan_id, token)
        ex_msg = error_msg(ex_body)
        report.check(
            "R12 R6-3 重新开启后终态计划 execute 仍 409（计划未审批，当前 REJECTED）",
            ex_status == 409 and "计划未审批" in ex_msg and "REJECTED" in ex_msg,
            f"status={ex_status} body={json.dumps(ex_body, ensure_ascii=False)[:400]}",
        )
        ae_status, ae_body = call_raw(
            api, "POST", f"/api/v1/position-plans/{bar2_plan_id}/auto-execute", None
        )
        ae_msg = error_msg(ae_body)
        report.check(
            "R12 R6-3 重新开启后终态计划 auto-execute 仍 409（计划状态不允许自动执行：REJECTED）",
            ae_status == 409 and "计划状态不允许自动执行" in ae_msg and "REJECTED" in ae_msg,
            f"status={ae_status} body={json.dumps(ae_body, ensure_ascii=False)[:400]}",
        )
        time.sleep(2)
        t3_reenable_after = trade_counts(api, trades["T3"]["publicId"], accounts["A3"]["publicId"])
        report.check(
            "R12 R6-3 重新开启后两次拒绝订单仍 2（1 FILLED + 1 CANCELLED）、fills 1、现金不变",
            t3_reenable_before == t3_reenable_after
            and t3_reenable_after["orders"] == 2
            and t3_reenable_after["ordersByStatus"] == {"CANCELLED": 1, "FILLED": 1}
            and t3_reenable_after["fills"] == 1
            and t3_reenable_after["positions"] == 1,
            counts_detail(t3_reenable_before, t3_reenable_after),
        )
        ctx.setdefault("r11", {})["t3AfterReenable"] = {
            "executeHttpStatus": ex_status,
            "executeMessage": ex_body.get("message") if isinstance(ex_body, dict) else str(ex_body)[:300],
            "autoExecuteHttpStatus": ae_status,
            "autoExecuteMessage": ae_body.get("message") if isinstance(ae_body, dict) else str(ae_body)[:300],
            "before": t3_reenable_before,
            "after": t3_reenable_after,
        }

    safe_step(report, "R6-3 重新开启", reenable_t3_step)

    # ------------------------------------------------------------------
    # +31m10s：投递 X3 bar4(115) 与 bar5(116) → 信号被跳过，无新计划/订单/成交
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=1870), "+31m10s 投递 X3 bar4+bar5")
    step(ctx, "投递 X3 bar4（115）+ bar5（116）", "关闭前/陈旧边界")
    ingest_batch(
        ingest, [all_candles["X3"][4], all_candles["X3"][5]], report, "X3 bar4+bar5",
        expect_changed=2, expect_unchanged=0,
    )
    bar5_open = bar_open(t0, 5)

    def r6_3_stale_bars_step() -> None:
        before_snap = snapshot(api, trades["T3"]["publicId"])
        before_ids = {s.get("id") for s in before_snap["signals"]["items"]}
        def probe():
            snap = snapshot(api, trades["T3"]["publicId"])
            s4 = find_signal_by_bar(snap["signals"]["items"], bar4_open)
            s5 = find_signal_by_bar(snap["signals"]["items"], bar5_open)
            if s4 is not None and s5 is not None:
                return snap
            return None
        snap = poll_value("R6-3 bar4/bar5 新信号行", probe, 60)
        report.check(
            "R6-3 bar4/bar5 产生新信号行",
            snap is not None,
            "等待 60s 超时" if snap is None else f"signals={snap['signals']['total']}",
        )
        if snap is None:
            return
        new_signals = [
            s for s in snap["signals"]["items"]
            if s.get("id") not in before_ids
        ]
        new_ids = [int(s["id"]) for s in new_signals if s.get("id") is not None]
        mapping = tail.wait_skip_for(new_ids, 60)
        recorded = []
        for s in new_signals:
            sid = int(s["id"])
            recorded.append({
                "id": sid,
                "barTime": s.get("barTime"),
                "side": s.get("side"),
                "skipReason": mapping.get(sid),
            })
        ctx["signals"]["T3"]["bar4_bar5"] = recorded
        reasons = [r["skipReason"] for r in recorded]
        report.check(
            "R6-3 bar4/bar5 每个新信号都有跳过原因（SIGNAL_STALE / SIGNAL_BEFORE_TASK_ENABLED）",
            bool(recorded) and all(r in ("SIGNAL_STALE", "SIGNAL_BEFORE_TASK_ENABLED") for r in reasons),
            json.dumps(recorded, ensure_ascii=False)[:600],
        )
        report.check(
            "R6-3 跳过原因至少各有一个 STALE 与 BEFORE_TASK_ENABLED",
            "SIGNAL_STALE" in reasons and "SIGNAL_BEFORE_TASK_ENABLED" in reasons,
            f"reasons={reasons}",
        )
        s4 = find_signal_by_bar(snap["signals"]["items"], bar4_open)
        s5 = find_signal_by_bar(snap["signals"]["items"], bar5_open)
        r4 = mapping.get(int(s4["id"])) if s4 and s4.get("id") is not None else None
        r5 = mapping.get(int(s5["id"])) if s5 and s5.get("id") is not None else None
        report.check(
            "R6-3 bar4 跳过原因为 SIGNAL_STALE，bar5 为 SIGNAL_BEFORE_TASK_ENABLED",
            r4 == "SIGNAL_STALE" and r5 == "SIGNAL_BEFORE_TASK_ENABLED",
            f"bar4={r4} bar5={r5}",
        )
        time.sleep(5)
        after_snap = snapshot(api, trades["T3"]["publicId"])
        pos_before = (
            before_snap["positions"]["items"][0].get("quantity")
            if before_snap["positions"]["items"] else None
        )
        pos_after = (
            after_snap["positions"]["items"][0].get("quantity")
            if after_snap["positions"]["items"] else None
        )
        report.check(
            "R6-3 bar4/bar5 跳过：无新计划/订单/成交，持仓不变（plans=2, orders=2, fills=1）",
            after_snap["plans"]["total"] == 2
            and after_snap["orders"]["total"] == 2
            and after_snap["fills"]["total"] == 1
            and pos_after == pos_before,
            f"plans={after_snap['plans']['total']} orders={after_snap['orders']['total']} "
            f"fills={after_snap['fills']['total']} pos_before={pos_before} pos_after={pos_after}",
        )

    safe_step(report, "R6-3 bar4/bar5 跳过观察", r6_3_stale_bars_step)
    record_stage(ctx, "bar4-bar5-skipped")

    # ------------------------------------------------------------------
    # +35m20s：投递 X3 bar6（close=117）→ 新鲜有效 → FILLED，fills=2
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=2120), "+35m20s 投递 X3 bar6 (close=117)")
    step(ctx, "投递 X3 bar6（close=117）", "新鲜有效行情")
    ingest_batch(
        ingest, [all_candles["X3"][6]], report, "X3 bar6（close=117）",
        expect_changed=1, expect_unchanged=0,
    )
    bar6_open = bar_open(t0, 6)

    def r6_3_bar6_step() -> None:
        before_snap = snapshot(api, trades["T3"]["publicId"])
        before_orders = {str(o.get("publicId")) for o in before_snap["orders"]["items"]}
        def probe():
            snap = snapshot(api, trades["T3"]["publicId"])
            new_orders = [
                o for o in snap["orders"]["items"]
                if str(o.get("publicId")) not in before_orders
                and o.get("status") == "FILLED"
            ]
            if (
                snap["plans"]["total"] == 3
                and snap["orders"]["total"] == 3
                and len(new_orders) == 1
                and snap["fills"]["total"] == 2
                and snap["positions"]["total"] == 1
            ):
                return snap
            return None
        snap = poll_value("R6-3 bar6 新订单 FILLED、fills=2", probe, 120)
        report.check(
            "R6-3 bar6 新计划 EXECUTED + 新订单 FILLED（fills=2）",
            snap is not None,
            "等待 120s 超时" if snap is None else
            f"plans={snap['plans']['total']} orders={snap['orders']['total']} "
            f"fills={snap['fills']['total']} positions={snap['positions']['total']}",
        )
        if snap is None:
            return
        new_order = next(
            o for o in snap["orders"]["items"]
            if str(o.get("publicId")) not in before_orders
        )
        orders = snap["orders"]["items"]
        statuses = sorted(o.get("status") for o in orders)
        report.check(
            "R6-3 bar6 订单状态分布：2 FILLED + 1 CANCELLED",
            statuses == ["CANCELLED", "FILLED", "FILLED"],
            f"orders={[(o.get('publicId'), o.get('status')) for o in orders]}",
        )
        new_plan = next(
            (p for p in snap["plans"]["items"]
             if str(p.get("orderPublicId")) == str(new_order.get("publicId"))),
            {},
        )
        fill = next(
            (f for f in snap["fills"]["items"] if str(f.get("orderPublicId")) == str(new_order.get("publicId"))),
            {},
        )
        fills = snap["fills"]["items"]
        position = snap["positions"]["items"][0]
        cash = account_cash(api, accounts["A3"]["publicId"])
        sig = find_signal_by_bar(
            fetch_page(api, trades["T3"]["publicId"], "signals").get("items") or [], bar6_open
        )
        ctx["signals"]["T3"]["bar6"] = {
            "planPublicId": new_plan.get("publicId"),
            "orderPublicId": new_order.get("publicId"),
            "signal": sig,
        }
        check_attribution(
            report, "R6-3 bar6 新鲜行情", api, trades["T3"]["publicId"], accounts["A3"]["publicId"],
            strategies["S3"]["publicId"], symbols["X3"]["instrumentId"],
            trades["T3"]["allocationPublicId"], new_plan, new_order, fill, position, cash,
            expected_auto=True, expected_bucket_orders=3, expected_position_count=2,
            expected_signal_id=(sig or {}).get("id"), plan_qty=dec_or_none(new_plan.get("qty")),
            check_plan_qty=False,
        )
        fills_qty_sum = sum((as_decimal(f.get("quantity"), "fill.quantity") for f in fills), Decimal("0"))
        pos_qty = as_decimal(position.get("quantity"), "position.quantity")
        report.check(
            "R6-3 两次成交后持仓数量 == 成交量之和",
            len(fills) == 2 and abs(pos_qty - fills_qty_sum) <= AMOUNT_TOLERANCE,
            f"position={pos_qty} fillsSum={fills_qty_sum} fills={[(f.get('quantity'), f.get('price')) for f in fills]}",
        )
        pos_avg = as_decimal(position.get("avgPrice"), "position.avgPrice")
        weighted = sum(
            (as_decimal(f.get("quantity"), "fill.quantity") * as_decimal(f.get("price"), "fill.price")
             for f in fills), Decimal("0")
        ) / fills_qty_sum
        report.check(
            "R6-3 持仓均价 == 加权成交均价",
            abs(pos_avg - weighted) <= BUCKET_TOLERANCE,
            f"avg={pos_avg} weighted={weighted}",
        )
        margin = dec_or_none(position.get("margin"))
        delta = cash + (margin if margin is not None else Decimal("0")) - Decimal("10000")
        report.check(
            "R6-3 账务恒等式 cash + position margin == 10000（容差 1e-8）",
            margin is not None and abs(delta) <= AMOUNT_TOLERANCE,
            f"cash={dec_text(cash)} margin={dec_text(margin) if margin is not None else None} delta={delta}",
        )
        trades["T3"]["finalCash"] = dec_text(cash)
        trades["T3"]["finalPositionQty"] = dec_text(pos_qty)
        trades["T3"]["finalPositionMargin"] = dec_text(margin) if margin is not None else None
        trades["T3"]["finalFills"] = [
            {"orderPublicId": f.get("orderPublicId"), "quantity": f.get("quantity"), "price": f.get("price")}
            for f in fills
        ]

    safe_step(report, "R6-3 bar6 成交", r6_3_bar6_step)
    record_stage(ctx, "bar6-filled")

    # ------------------------------------------------------------------
    # +36m00s：原样复投 X3 bar6 → changed=0, unchanged=1；前后快照逐项一致
    # ------------------------------------------------------------------
    wait_until(t0 + timedelta(seconds=2160), "+36m00s 复投 X3 bar6")
    step(ctx, "复投 X3 bar6（原样）", "changed=0, unchanged=1")
    safe_step(report, "R6-3 复投前后快照", lambda: _repost_bar6_step(
        api, ingest, report, ctx, trades, accounts, all_candles["X3"][6]
    ))
    record_stage(ctx, "repost-bar6")

    # ------------------------------------------------------------------
    # R12 R6-1（清理前）：显式关闭 T1 → 批准剩余 DRAFT 计划 → execute 409 交易已关闭
    # ------------------------------------------------------------------
    def r7_t1_disabled_final_step() -> None:
        bar2_plan_id = (ctx.get("signals", {}).get("T1", {}).get("bar2") or {}).get("planPublicId")
        if not bar2_plan_id:
            snap_t1 = snapshot(api, trades["T1"]["publicId"])
            draft = next((p for p in snap_t1["plans"]["items"] if p.get("status") == "DRAFT"), {})
            bar2_plan_id = draft.get("publicId")
        if not bar2_plan_id:
            report.check("R12 R6-1 清理前关闭 T1 检查前置：缺 DRAFT 计划 id", False, "无法验证")
            return
        before_disable = trade_counts(api, trades["T1"]["publicId"], accounts["A1"]["publicId"])
        st, body = disable_trade(api, trades["T1"]["publicId"])
        report.check(
            "R12 R6-1 显式关闭 T1 返回 200（enabled=false, status=OFF）",
            st == 200 and isinstance(body, dict)
            and body.get("enabled") is False and body.get("status") == "OFF",
            f"status={st} body={json.dumps(body, ensure_ascii=False)[:300]}",
        )
        detail = get_task(api, trades["T1"]["publicId"])
        report.check(
            "R12 R6-1 关闭后 T1 详情 OFF/enabled=false/pauseReason=null",
            detail.get("enabled") is False and detail.get("status") == "OFF"
            and detail.get("pauseReason") is None,
            json.dumps({k: detail.get(k) for k in ("enabled", "status", "pauseReason")}, ensure_ascii=False),
        )
        after_disable = trade_counts(api, trades["T1"]["publicId"], accounts["A1"]["publicId"])
        report.check(
            "R12 R6-1 关闭 T1 后 orders/fills/positions/cash 不变",
            after_disable == before_disable
            and after_disable["orders"] == 1
            and after_disable["ordersByStatus"] == {"FILLED": 1}
            and after_disable["fills"] == 1
            and after_disable["positions"] == 1,
            counts_detail(before_disable, after_disable),
        )
        ast, abody = approve_plan(api, bar2_plan_id)
        report.check(
            "R12 R6-1 关闭后审批第二份 DRAFT 计划返回 200（APPROVED）",
            ast == 200 and isinstance(abody, dict) and abody.get("status") == "APPROVED",
            f"status={ast} body={json.dumps(abody, ensure_ascii=False)[:300]}",
        )
        token = fresh_plan_token(
            api, bar2_plan_id, accounts["A1"]["publicId"], ctx, "R12-R6-1-disabled-execute"
        )
        before_execute = trade_counts(api, trades["T1"]["publicId"], accounts["A1"]["publicId"])
        ex_status, ex_body = execute_plan(api, bar2_plan_id, token)
        ex_msg = error_msg(ex_body)
        report.check(
            "R12 R6-1 关闭后 execute 返回 409（交易已关闭，未执行计划）",
            ex_status == 409 and "交易已关闭，未执行计划" in ex_msg,
            f"status={ex_status} body={json.dumps(ex_body, ensure_ascii=False)[:400]}",
        )
        plan_after = api.get(f"/api/v1/position-plans/{bar2_plan_id}")
        expected_note = "交易已关闭，未执行计划：关闭前的信号计划不再开仓"
        report.check(
            "R12 R6-1 关闭后 execute 被拒：计划仍 APPROVED、executionNote=交易已关闭说明",
            plan_after.get("status") == "APPROVED"
            and plan_after.get("executionNote") == expected_note,
            json.dumps(
                {"planStatus": plan_after.get("status"), "executionNote": plan_after.get("executionNote")},
                ensure_ascii=False,
            ),
        )
        time.sleep(2)
        after_execute = trade_counts(api, trades["T1"]["publicId"], accounts["A1"]["publicId"])
        report.check(
            "R12 R6-1 关闭后 execute 被拒 orders/fills/positions/cash 不变",
            after_execute == before_execute
            and after_execute["orders"] == 1
            and after_execute["ordersByStatus"] == {"FILLED": 1}
            and after_execute["fills"] == 1
            and after_execute["positions"] == 1,
            counts_detail(before_execute, after_execute),
        )
        ctx.setdefault("disabled", {})["T1"] = True
        ctx.setdefault("r11", {})["t1DisabledExecute"] = {
            "httpStatus": ex_status,
            "message": ex_body.get("message") if isinstance(ex_body, dict) else str(ex_body)[:300],
            "planStatus": plan_after.get("status"),
            "executionNote": plan_after.get("executionNote"),
            "beforeDisable": before_disable,
            "afterDisable": after_disable,
            "beforeExecute": before_execute,
            "after": after_execute,
        }

    safe_step(report, "R12 R6-1 清理前关闭 T1 与旧计划执行拒绝", r7_t1_disabled_final_step)
    record_stage(ctx, "r11-t1-disabled")

    # 结束：记录最终明细/诊断/日志/页签
    final_data: dict[str, Any] = {}
    for tkey in ("T1", "T2", "T3"):
        pid = trades[tkey]["publicId"]
        try:
            final_data[tkey] = {
                "detail": get_task(api, pid),
                "diagnosis": get_diagnosis(api, pid),
                "tabs": snapshot(api, pid),
                "logs": get_logs(api, pid),
            }
        except Exception as exc:  # noqa: BLE001
            final_data[tkey] = {"error": str(exc)[:300]}
    ctx["final"] = final_data
    ctx["javaLog"] = {
        "skipLines": tail.skip_lines(),
        "signalSkipReasons": {str(k): v for k, v in tail.skip_map().items()},
    }
    ctx["finishedAt"] = iso_z(now_utc())


def _check_t2_after_unfreeze(api: Any, report: Report, ctx: dict[str, Any],
                             trades: dict[str, Any], accounts: dict[str, Any]) -> None:
    t2 = get_task(api, trades["T2"]["publicId"])
    report.check(
        "R6-2 解冻后 T2 仍 PAUSED/ACCOUNT_FROZEN/enabled=true/accountStatus=ACTIVE",
        t2.get("status") == "PAUSED"
        and t2.get("pauseReason") == "ACCOUNT_FROZEN"
        and t2.get("enabled") is True
        and t2.get("accountStatus") == "ACTIVE",
        json.dumps(
            {k: t2.get(k) for k in ("status", "pauseReason", "enabled", "accountStatus")},
            ensure_ascii=False,
        ),
    )
    diag_snap = diagnosis_snapshot(api, trades["T2"]["publicId"])
    diag = diag_snap
    sus = diag_entry(diag, "SUSPENDED")
    acc = diag_entry(diag, "ACCOUNT")
    report.check(
        "R6-2 解冻后 T2 诊断：SUSPENDED 仍 BLOCK、ACCOUNT OK",
        isinstance(sus, dict) and sus.get("level") == "BLOCK"
        and isinstance(acc, dict) and acc.get("level") == "OK",
        f"status={diag.get('status')} checks={diag_text(diag)}",
    )
    logs = get_logs(api, trades["T2"]["publicId"])
    report.check(
        "R6-2 解冻后 T2 尚无 RESUMED 日志",
        not logs_match(logs, event="RESUMED"),
        f"events={[l.get('event') for l in logs]}",
    )
    ctx["diagnosisAfterUnfreeze"] = diag_snap
    last_rej = diag_entry(diag_snap, "LAST_REJECTION")
    lr_msg = str((last_rej or {}).get("message") or "")
    lr_hint = str((last_rej or {}).get("hint") or "")
    report.check(
        "R12 R6-2 解冻后（仍暂停）诊断 LAST_REJECTION WARN（账户已解冻，提示恢复）",
        isinstance(last_rej, dict) and last_rej.get("level") == "WARN"
        and "账户冻结，信号计划未自动执行" in lr_msg
        and "账户已解冻" in lr_hint and "恢复" in lr_hint
        and "执行方式为人工确认" not in lr_msg
        and "执行方式为人工确认" not in lr_hint,
        json.dumps({"check": last_rej, "tradeView": diag_snap.get("tradeView")}, ensure_ascii=False)[:700],
    )
    report.check(
        "R12 R6-2 解冻后诊断回放视图：PAUSED/enabled=true/pauseReason=ACCOUNT_FROZEN/accountStatus=ACTIVE",
        diag_snap.get("tradeView") == {
            "status": "PAUSED", "enabled": True,
            "pauseReason": "ACCOUNT_FROZEN", "accountStatus": "ACTIVE",
        },
        json.dumps(diag_snap.get("tradeView"), ensure_ascii=False),
    )
    au_ls = ((diag_snap.get("recentFlow") or {}).get("lastShadow") or {})
    au_so = diag_snap.get("shadowOrders") or {}
    report.check(
        "R12 R6-2 解冻后 recentFlow.lastShadow=MANUAL/账户已冻结，未自动执行",
        au_ls.get("reason") == "MANUAL" and au_ls.get("reasonDetail") == "账户已冻结，未自动执行",
        json.dumps(au_ls, ensure_ascii=False)[:300],
    )
    report.check(
        "R12 R6-2 解冻后影子订单列表含 MANUAL/账户已冻结，未自动执行",
        shadow_list_has_detail(au_so, "账户已冻结，未自动执行"),
        json.dumps((au_so.get("items") or [])[:3], ensure_ascii=False)[:500],
    )
    # R12 R6-2 解冻后仍暂停（+16m00s）：
    # (a) 已批准计划再次预检 + execute → 409 请先解冻账户并恢复交易
    # (b) 另一份冻结期 DRAFT 计划 auto-execute → 409 paused reason，保持 DRAFT 并写说明
    # (c) 无新订单/成交，现金不变
    expected_paused = (
        "交易已暂停（原因 ACCOUNT_FROZEN），未执行计划："
        "请先解冻账户并恢复交易，恢复前的信号计划不再开仓"
    )
    t2_before = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
    bar1_plan_id = (ctx.get("signals", {}).get("T2", {}).get("bar1") or {}).get("planPublicId")
    bar2_plan_id = (ctx.get("signals", {}).get("T2", {}).get("bar2") or {}).get("planPublicId")
    if bar1_plan_id:
        unfreeze_a_before = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
        token = fresh_plan_token(api, bar1_plan_id, accounts["A2"]["publicId"], ctx, "R12-R6-2-unfrozen-execute")
        ex_status, ex_body = execute_plan(api, bar1_plan_id, token)
        ex_msg = error_msg(ex_body)
        report.check(
            "R12 R6-2 解冻后（仍暂停）已批准计划 execute 返回 409（请先解冻账户并恢复交易）",
            ex_status == 409 and "交易已暂停（原因 ACCOUNT_FROZEN）" in ex_msg
            and "请先解冻账户并恢复交易" in ex_msg,
            f"status={ex_status} body={json.dumps(ex_body, ensure_ascii=False)[:400]}",
        )
        plan_after = api.get(f"/api/v1/position-plans/{bar1_plan_id}")
        report.check(
            "R12 R6-2 解冻后 execute 被拒后计划仍 APPROVED、executionNote=暂停原因",
            plan_after.get("status") == "APPROVED"
            and plan_after.get("executionNote") == expected_paused,
            json.dumps(
                {"planStatus": plan_after.get("status"), "executionNote": plan_after.get("executionNote")},
                ensure_ascii=False,
            ),
        )
        unfreeze_a_after = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
        ctx.setdefault("r11", {})["t2UnfrozenExecute"] = {
            "httpStatus": ex_status,
            "message": ex_body.get("message") if isinstance(ex_body, dict) else str(ex_body)[:300],
            "planStatus": plan_after.get("status"),
            "executionNote": plan_after.get("executionNote"),
            "before": unfreeze_a_before,
            "after": unfreeze_a_after,
        }
        report.check(
            "R12 R6-2 解冻后已批准计划 execute 拒绝前后 orders/fills/positions/cash 不变",
            unfreeze_a_after == unfreeze_a_before,
            counts_detail(unfreeze_a_before, unfreeze_a_after),
        )
    else:
        report.check("R12 R6-2 解冻后 execute 前置：缺 bar1 计划 id", False, "无法验证暂停守卫")
    if bar2_plan_id:
        unfreeze_b_before = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
        ae_status, ae_body = call_raw(
            api, "POST", f"/api/v1/position-plans/{bar2_plan_id}/auto-execute", None
        )
        ae_msg = error_msg(ae_body)
        report.check(
            "R12 R6-2 解冻后（仍暂停）冻结期 DRAFT 计划 auto-execute 返回 409（暂停原因）",
            ae_status == 409 and "交易已暂停（原因 ACCOUNT_FROZEN）" in ae_msg
            and "请先解冻账户并恢复交易" in ae_msg,
            f"status={ae_status} body={json.dumps(ae_body, ensure_ascii=False)[:400]}",
        )
        plan_after = api.get(f"/api/v1/position-plans/{bar2_plan_id}")
        report.check(
            "R12 R6-2 auto-execute 被拒后 DRAFT 计划仍 DRAFT 且 executionNote=暂停原因",
            plan_after.get("status") == "DRAFT"
            and plan_after.get("executionNote") == expected_paused,
            json.dumps(
                {"planStatus": plan_after.get("status"), "executionNote": plan_after.get("executionNote")},
                ensure_ascii=False,
            ),
        )
        unfreeze_b_after = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
        ctx.setdefault("r11", {})["t2UnfrozenAutoExecute"] = {
            "httpStatus": ae_status,
            "message": ae_body.get("message") if isinstance(ae_body, dict) else str(ae_body)[:300],
            "planStatus": plan_after.get("status"),
            "executionNote": plan_after.get("executionNote"),
            "before": unfreeze_b_before,
            "after": unfreeze_b_after,
        }
        report.check(
            "R12 R6-2 解冻后 DRAFT 计划 auto-execute 拒绝前后 orders/fills/positions/cash 不变",
            unfreeze_b_after == unfreeze_b_before,
            counts_detail(unfreeze_b_before, unfreeze_b_after),
        )
    else:
        report.check("R12 R6-2 解冻后 auto-execute 前置：缺 bar2 计划 id", False, "无法验证暂停守卫")
    time.sleep(2)
    t2_after = trade_counts(api, trades["T2"]["publicId"], accounts["A2"]["publicId"])
    report.check(
        "R12 R6-2 解冻后两次拒绝无新订单/成交、现金不变",
        t2_after["orders"] == t2_before["orders"] == 0
        and t2_after["fills"] == t2_before["fills"] == 0
        and t2_after["cash"] == t2_before["cash"] == "10000",
        counts_detail(t2_before, t2_after),
    )
    ctx.setdefault("r11", {})["t2UnfrozenCounts"] = {"before": t2_before, "after": t2_after}


def _check_t3_disabled_silent(api: Any, report: Report, ctx: dict[str, Any],
                              trades: dict[str, Any], before: dict[str, Any],
                              mid: dict[str, Any], new_order_id: str | None) -> None:
    after = snapshot(api, trades["T3"]["publicId"])
    pos_before = (
        before["positions"]["items"][0].get("quantity") if before["positions"]["items"] else None
    )
    pos_mid = mid["positions"]["items"][0].get("quantity") if mid["positions"]["items"] else None
    pos_after = (
        after["positions"]["items"][0].get("quantity") if after["positions"]["items"] else None
    )
    cancelled_mid = find_by_id(mid["orders"]["items"], new_order_id)
    cancelled_after = find_by_id(after["orders"]["items"], new_order_id)
    report.check(
        "R6-3 关闭期间投递 X3 bar3 后 60s：signals 不变、orders=2（1 FILLED+1 CANCELLED）、"
        "fills=1、持仓不变",
        after["signals"]["total"] == before["signals"]["total"]
        and after["orders"]["total"] == 2
        and after["fills"]["total"] == 1
        and pos_before == pos_mid == pos_after
        and cancelled_mid is not None and cancelled_mid.get("status") == "CANCELLED"
        and cancelled_after is not None and cancelled_after.get("status") == "CANCELLED",
        f"signals={before['signals']['total']}->{after['signals']['total']} "
        f"orders={after['orders']['total']} statuses={[o.get('status') for o in after['orders']['items']]} "
        f"fills={after['fills']['total']} pos={pos_before}->{pos_mid}->{pos_after}",
    )


def _repost_bar6_step(api: Any, ingest: Any, report: Report, ctx: dict[str, Any],
                      trades: dict[str, Any], accounts: dict[str, Any],
                      bar6_candle: dict[str, Any]) -> None:
    repost_ctx: dict[str, Any] = {}
    try:
        before_snap, before_ev = collect_repost_snapshot(
            report, api, trades["T3"]["publicId"], accounts["A3"]["publicId"],
            trades["T3"]["allocationPublicId"], "复投前",
        )
        repost_ctx["before"] = before_ev
        repost_ctx["beforePlansCount"] = before_snap["plans"]["total"]
    except Exception as exc:  # noqa: BLE001
        report.check("R6-3 复投前快照采集", False, f"{type(exc).__name__}: {exc}"[:500])
        ctx["repost"] = repost_ctx
        return
    payload = ingest_batch(
        ingest, [bar6_candle], report, "R6-3 复投 X3 bar6",
        expect_changed=0, expect_unchanged=1,
    )
    repost_ctx["response"] = {
        k: payload.get(k) for k in ("received", "changed", "unchanged")
    } if isinstance(payload, dict) else payload
    time.sleep(10)
    try:
        after_snap, after_ev = collect_repost_snapshot(
            report, api, trades["T3"]["publicId"], accounts["A3"]["publicId"],
            trades["T3"]["allocationPublicId"], "复投后",
        )
        repost_ctx["after"] = after_ev
    except Exception as exc:  # noqa: BLE001
        report.check("R6-3 复投后快照采集", False, f"{type(exc).__name__}: {exc}"[:500])
        ctx["repost"] = repost_ctx
        return
    try:
        compare_repost_snapshots(report, before_ev, after_ev)
    except Exception as exc:  # noqa: BLE001
        report.check("R6-3 复投前后快照逐项一致", False, f"{type(exc).__name__}: {exc}"[:500])
    ctx["repost"] = repost_ctx


# ---------------------------------------------------------------------------
# 清理（finally 始终执行）
# ---------------------------------------------------------------------------


def cleanup(report: Report, ctx: dict[str, Any]) -> None:
    smoke = bool(ctx.get("smoke"))
    api = ctx.get("api")
    objects = ctx.get("objects") or {}
    say("== 清理 ==")
    if api is not None:
        accounts = objects.get("accounts") or {}
        for akey, acc in accounts.items():
            aid = acc.get("publicId") if isinstance(acc, dict) else acc
            if not aid:
                continue
            try:
                st, body = call_raw(api, "GET", f"/api/v1/accounts/{aid}")
                if isinstance(body, dict) and body.get("status") == "FROZEN":
                    u_st, u_body = call_raw(api, "POST", f"/api/v1/accounts/{aid}/unfreeze", None)
                    report.check(
                        f"清理：解冻 {akey} 返回 200/ACTIVE",
                        u_st == 200 and isinstance(u_body, dict) and u_body.get("status") == "ACTIVE",
                        f"status={u_st}",
                    )
                st2, body2 = call_raw(api, "GET", f"/api/v1/accounts/{aid}")
                report.check(
                    f"清理：{akey} 账户最终 ACTIVE",
                    isinstance(body2, dict) and body2.get("status") == "ACTIVE",
                    f"status={body2.get('status') if isinstance(body2, dict) else body2}",
                )
            except Exception as exc:  # noqa: BLE001
                report.check(f"清理：{akey} 账户状态处理", False, f"{type(exc).__name__}: {exc}"[:300])
        trades = objects.get("trades") or {}
        disabled_map = ctx.get("disabled") or {}
        for tkey in ("T1", "T2", "T3"):
            trade = trades.get(tkey)
            if not trade or not trade.get("publicId"):
                continue
            pid = trade["publicId"]
            try:
                if smoke and (disabled_map.get(tkey) or trade.get("disabledBySmoke")):
                    detail = get_task(api, pid)
                    report.check(
                        f"清理：smoke {tkey} 最终 OFF/enabled=false",
                        detail.get("enabled") is False and detail.get("status") == "OFF",
                        json.dumps({k: detail.get(k) for k in ("enabled", "status")}, ensure_ascii=False),
                    )
                    continue
                current_detail = get_task(api, pid)
                if current_detail.get("enabled") is False and current_detail.get("status") == "OFF":
                    report.check(
                        f"清理：关闭 {tkey} 已处于 OFF/enabled=false（无需再次关闭）",
                        True,
                        json.dumps(
                            {k: current_detail.get(k) for k in ("enabled", "status")},
                            ensure_ascii=False,
                        ),
                    )
                    trade["finalAfterCleanup"] = {
                        "enabled": current_detail.get("enabled"),
                        "status": current_detail.get("status"),
                    }
                    continue
                st, body = disable_trade(api, pid)
                detail = get_task(api, pid)
                ok = (
                    st == 200
                    and isinstance(body, dict)
                    and body.get("enabled") is False
                    and body.get("status") == "OFF"
                    and detail.get("enabled") is False
                    and detail.get("status") == "OFF"
                )
                report.check(
                    f"清理：关闭 {tkey} 后最终 OFF/enabled=false",
                    ok,
                    f"disableStatus={st} detail={json.dumps({k: detail.get(k) for k in ('enabled','status')}, ensure_ascii=False)}",
                )
                trade["finalAfterCleanup"] = {"enabled": detail.get("enabled"), "status": detail.get("status")}
            except Exception as exc:  # noqa: BLE001
                report.check(f"清理：关闭 {tkey}", False, f"{type(exc).__name__}: {exc}"[:300])
        if smoke:
            # smoke 不操作任何进程
            pass
        else:
            run_dir = Path(os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e"))
            pid_file = run_dir / "execution.pid"
            pid = read_pid(pid_file)
            if pid is None or not proc_alive(pid):
                say("清理：execution engine 未运行，通过包装脚本 __start_execution 恢复")
                try:
                    rc, out, err = run_wrapper("__start_execution", timeout=150)
                    kv = parse_kv_lines(out)
                    new_pid = kv.get("NEW_PID")
                    ok = rc == 0 and kv.get("START_OK") == "1" and (new_pid or "").isdigit() and proc_alive(int(new_pid))
                    report.check(
                        "清理：重启 execution engine 成功",
                        ok,
                        f"rc={rc} NEW_PID={new_pid} output={(out + err)[:500]}",
                    )
                    if ok:
                        ctx.setdefault("engine", {})["cleanupStart"] = {
                            "newPid": new_pid,
                            "output": out[:800],
                        }
                        pid = int(new_pid)
                except Exception as exc:  # noqa: BLE001
                    report.check("清理：重启 execution engine", False, f"{type(exc).__name__}: {exc}"[:300])
            alive = pid is not None and proc_alive(pid)
            report.check(
                "清理：execution engine 最终处于运行状态",
                alive,
                f"pid={pid} alive={alive}",
            )
            ownership = read_ownership(run_dir)
            say(
                "清理：execution engine 状态 "
                f"pid={pid} ownership_pid={ownership.get('execution_pid')} "
                f"starttime={ownership.get('execution_starttime')} cmd={ownership.get('execution_cmd')}"
            )
            if objects.get("trades"):
                try:
                    for tkey in ("T1", "T2", "T3"):
                        trade = objects["trades"].get(tkey)
                        if not trade:
                            continue
                        detail = get_task(api, trade["publicId"])
                        say(
                            f"清理：{tkey} final enabled={detail.get('enabled')} status={detail.get('status')} "
                            f"pauseReason={detail.get('pauseReason')}"
                        )
                    for akey in ("A1", "A2", "A3"):
                        acc = objects.get("accounts", {}).get(akey)
                        if not acc:
                            continue
                        st, body = call_raw(api, "GET", f"/api/v1/accounts/{acc['publicId']}")
                        if isinstance(body, dict):
                            say(f"清理：{akey} final status={body.get('status')} cash={body.get('cash')}")
                except Exception as exc:  # noqa: BLE001
                    say(f"清理：最终状态打印失败：{exc}")
    say("== 清理完成 ==")


# ---------------------------------------------------------------------------
# preflight（只读）
# ---------------------------------------------------------------------------


def run_preflight(report: Report) -> int:
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080").strip() or "http://127.0.0.1:18080"
    runtime_port = os.environ.get("E2E_RUNTIME_PORT", "18091").strip() or "18091"
    run_dir = Path(os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e"))
    java_log = os.environ.get("JAVA_LOG_PATH", "").strip()
    say("== R6-1 preflight（只读） ==")
    say(f"api_base={api_base} runtime_port={runtime_port} run_dir={run_dir}")

    status, health = http_get_json(api_base + "/actuator/health")
    report.check(
        "Java API /actuator/health UP",
        status == 200 and isinstance(health, dict) and health.get("status") == "UP",
        f"status={status} body={json.dumps(health, ensure_ascii=False)[:200] if isinstance(health, dict) else str(health)[:200]}",
    )
    r_status, r_health = http_get_json(f"http://127.0.0.1:{runtime_port}/health")
    report.check(
        f"Python Runtime 127.0.0.1:{runtime_port}/health UP",
        r_status == 200 and isinstance(r_health, dict) and r_health.get("status") == "UP",
        f"status={r_status} body={json.dumps(r_health, ensure_ascii=False)[:200] if isinstance(r_health, dict) else str(r_health)[:200]}",
    )

    ownership = read_ownership(run_dir)
    report.check("ownership.env 存在且可读", bool(ownership), f"run_dir={run_dir}")
    for label, pid_name, key in (
        ("Java API", "java.pid", "java"),
        ("Python Runtime", "runtime.pid", "runtime"),
        ("strategy runner", "runner.pid", "runner"),
        ("execution engine", "execution.pid", "execution"),
    ):
        pid = read_pid(run_dir / pid_name)
        alive = pid is not None and proc_alive(pid)
        detail = f"pid={pid} alive={alive}"
        ok = pid is not None and alive
        if pid is not None and alive:
            start = proc_starttime(pid)
            cmd = proc_cmdline(pid)
            rec_pid = ownership.get(f"{key}_pid")
            rec_start = ownership.get(f"{key}_starttime")
            rec_cmd = ownership.get(f"{key}_cmd")
            detail += (
                f" starttime={start} rec_pid={rec_pid} rec_starttime={rec_start} "
                f"rec_cmd={rec_cmd} cmd_match={bool(rec_cmd and rec_cmd in cmd)}"
            )
            ok = ok and rec_pid == str(pid) and bool(rec_start) and start == rec_start and bool(rec_cmd) and rec_cmd in cmd
        say(f"preflight {label}: PID={pid} ownership_pid={ownership.get(key + '_pid')} "
            f"starttime={ownership.get(key + '_starttime')} cmd={ownership.get(key + '_cmd')}")
        report.check(
            f"{label} 进程存活且 ownership 三项吻合",
            ok,
            detail,
        )

    exec_log = run_dir / "execution.log"
    report.check(
        "JAVA_LOG_PATH 可读且非空",
        bool(java_log) and Path(java_log).is_file() and os.access(java_log, os.R_OK) and Path(java_log).stat().st_size > 0,
        f"path={java_log or '<unset>'}",
    )
    report.check(
        "execution.log 存在且可读",
        exec_log.is_file() and os.access(exec_log, os.R_OK),
        f"path={exec_log} size={exec_log.stat().st_size if exec_log.exists() else 'missing'}",
    )
    report.check(
        "strategy runner 日志存在且可读",
        (run_dir / "runner.log").is_file() and os.access(run_dir / "runner.log", os.R_OK),
        f"path={run_dir / 'runner.log'}",
    )
    report.check(
        "摄入密钥与内部 token 环境变量已注入（不打印值）",
        bool(os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET"))
        and bool(os.environ.get("TRADEPULSE_INTERNAL_TOKEN")),
        "ingest_secret=set" if os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET") else "ingest_secret=missing",
    )
    report.check(
        "证据脚本与包装脚本存在",
        HERE.joinpath("r12-1-trade-control.py").is_file() and WRAPPER.is_file(),
        f"py={HERE / 'r12-1-trade-control.py'} sh={WRAPPER}",
    )
    report.check(
        "证据目录可写",
        os.access(HERE, os.W_OK),
        f"dir={HERE}",
    )
    failed = report.failed()
    say(f"{len(report.checks) - len(failed)} PASS / {len(failed)} FAIL")
    say("RESULT: PASS" if not failed else "RESULT: FAIL")
    for item in failed:
        say(f"[FAIL] {item['name']}: {item['detail']}")
    return 0 if not failed else 1


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="r12-1-trade-control.py")
    parser.add_argument("--smoke", action="store_true", help="仅 setup 冒烟")
    parser.add_argument("--preflight", action="store_true", help="只读状态/归属核对")
    parser.add_argument("--out-dir", default=str(HERE), help="结果 JSON 目录（全量模式）")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = Report()
    started = now_utc()
    if args.preflight:
        return run_preflight(report)

    ctx: dict[str, Any] = {}
    fatal: str | None = None
    exit_code = 0
    try:
        if args.smoke:
            run_smoke(report, ctx)
        else:
            run_full(report, ctx)
    except KeyboardInterrupt:
        fatal = "用户中断"
        report.check("脚本未异常中止", False, fatal)
    except Exception as exc:  # noqa: BLE001
        fatal = f"{type(exc).__name__}: {exc}"
        report.check("脚本未异常中止", False, fatal[:800])
    finally:
        try:
            cleanup(report, ctx)
        except Exception as exc:  # noqa: BLE001
            report.check("清理步骤未异常中止", False, f"{type(exc).__name__}: {exc}"[:500])
    finished = now_utc()
    failed = report.failed()
    n_pass = len(report.checks) - len(failed)
    n_fail = len(failed)
    ok = fatal is None and n_fail == 0

    ctx.setdefault("startedAt", iso_z(started))
    ctx.setdefault("finishedAt", iso_z(finished))
    summary = {
        "scenario": "R12-1 trade run-control (AC-4) + F-07/F-08/F-09",
        "mode": "smoke" if args.smoke else "full",
        "ok": ok,
        "fatalError": fatal,
        "startedAt": ctx.get("startedAt"),
        "finishedAt": ctx.get("finishedAt"),
        "durationSec": round((finished - started).total_seconds(), 1),
        "config": ctx.get("config", {}),
        "allocationConfig": ctx.get("allocationConfig"),
        "T0": ctx.get("T0"),
        "objects": ctx.get("objects", {}),
        "warmupPlan": ctx.get("warmupPlan"),
        "precheckBodies": ctx.get("precheckBodies"),
        "prechecks": ctx.get("prechecks"),
        "diagnoses": {
            "initial": ctx.get("initialDiagnosis"),
            "manualWaiting": ctx.get("diagnosisManualWaiting"),
            "duringFreeze": ctx.get("diagnosisDuringFreeze"),
            "afterFreeze": ctx.get("diagnosisAfterFreeze"),
            "afterUnfreeze": ctx.get("diagnosisAfterUnfreeze"),
            "afterResume": ctx.get("diagnosisAfterResume"),
            "afterDisable": ctx.get("diagnosisAfterDisable"),
        },
        "r11": ctx.get("r11"),
        "signals": ctx.get("signals"),
        "signalsMeta": ctx.get("signalsMeta"),
        "executionModes": ctx.get("executionModes"),
        "subscriptions": ctx.get("subscriptions"),
        "repost": ctx.get("repost"),
        "repostBar1Response": ctx.get("repostBar1Response"),
        "warmupLateResponse": ctx.get("warmupLateResponse"),
        "engine": ctx.get("engine"),
        "stages": ctx.get("stages", []),
        "timeline": ctx.get("timeline", []),
        "javaLog": ctx.get("javaLog"),
        "final": ctx.get("final"),
        "checks": report.checks,
        "checksSummary": {"total": len(report.checks), "pass": n_pass, "fail": n_fail},
        "notes": report.notes,
    }
    if args.smoke:
        print("\nObjects:")
        print(json.dumps({
            "user": (ctx.get("objects") or {}).get("user"),
            "accounts": (ctx.get("objects") or {}).get("accounts"),
            "indicatorPublicId": (ctx.get("objects") or {}).get("indicatorPublicId"),
            "strategies": (ctx.get("objects") or {}).get("strategies"),
            "trades": {
                k: {kk: v.get(kk) for kk in ("publicId", "allocationPublicId", "subscriptionPublicId", "executionMode")}
                for k, v in ((ctx.get("objects") or {}).get("trades") or {}).items()
            },
        }, ensure_ascii=False, indent=2))
    else:
        out_dir = Path(args.out_dir).expanduser()
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / f"r12-1-trade-control-{started.strftime('%Y%m%dT%H%M%SZ')}.json"
            path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            say(f"结果 JSON：{path}")
        except OSError as exc:
            report.check("结果 JSON 写入", False, str(exc))
            ok = False
            n_fail += 1

    print()
    if not args.smoke:
        print("Stages:")
        for stage in ctx.get("stages", []):
            brief = {
                k: {kk: v.get(kk) for kk in ("signals", "plans", "orders", "fills", "positions", "cash")}
                for k, v in (stage.get("trades") or {}).items()
            }
            print(f"  {stage.get('at')} {stage.get('label')}: {json.dumps(brief, ensure_ascii=False)}")
    print()
    if failed:
        for item in failed:
            print(f"[FAIL] {item['name']}: {item['detail']}")
    print(f"{n_pass} PASS / {n_fail} FAIL")
    print("RESULT: PASS" if ok else "RESULT: FAIL")
    if args.smoke:
        print(
            "smoke publicIds: "
            + json.dumps(
                {
                    "email": (ctx.get("objects") or {}).get("user", {}).get("email"),
                    "trades": {
                        k: v.get("publicId")
                        for k, v in ((ctx.get("objects") or {}).get("trades") or {}).items()
                    },
                },
                ensure_ascii=False,
            )
        )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
