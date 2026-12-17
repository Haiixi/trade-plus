#!/usr/bin/env python3
"""R8-1 Stage 4：真实隔离栈并发探针（F-07 补充证据）。

对每个交易任务在「计划已 APPROVED + 预检令牌已签发」后，用两个线程经 Barrier 同时发出：
  G1  4 个 A1 上的 MANUAL 交易：execute  ‖ disable（默认不 closePositions）
  G2  4 个 A2 上的 MANUAL 交易（计划为 DRAFT 后经官方接口切 AUTO）：auto-execute ‖ disable
  G3  3 个 A3 上的 MANUAL 交易：execute  ‖ freeze（默认 cancelOpenOrders=true）
  CONTROL：1 个额外的 A1 开启中 MANUAL 交易：disable ‖ PATCH {"amount":"900"}
撮合引擎在触发前通过包装脚本的 ownership 核对 helper 停止，使胜出的执行所建订单停在 NEW，
由等待中的 disable / freeze 撤销；结束时恢复引擎并清理全部交易与账户。

只经正式 HTTP API 建数据；不打印或保存任何密钥 / 口令 / 令牌；邮箱用 mask_email 脱敏。
断言的是不变量（两边状态 ∈ {200,409}、无 5xx、无死锁/锁超时文本、无 NEW 订单、零成交、
现金不变、状态变更胜出时计划保留原状态并写拒绝说明、执行胜出时恰好一笔 CANCELLED 订单），
不依赖哪一侧先拿到锁。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import runpy
import secrets
import string
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

REPO = Path("/root/workspace/projects/trade-pulse")
HERE = Path(__file__).resolve().parent
HELPER = REPO / "scripts/e2e/paper_lifecycle_check.py"
WRAPPER = HERE / "r8-1-concurrent-probe.sh"
BAR = timedelta(minutes=5)
INTERVAL = "5m"
TASKS_PATH = "/api/v1/trade-tasks"
_START = datetime.now(timezone.utc)

mod = runpy.run_path(str(HELPER), run_name="r8_probe_helpers")
ApiClient = mod["ApiClient"]
IngestClient = mod["IngestClient"]
make_candle = mod["make_candle"]
iso_z = mod["iso_z"]
floor_boundary = mod["floor_boundary"]
mask_email = mod["mask_email"]
snapshot = mod["snapshot"]
account_cash = mod["account_cash"]
as_decimal = mod["as_decimal"]
HttpError = mod["HttpError"]
RunFailure = mod["RunFailure"]
INDICATOR_SOURCE = mod["INDICATOR_SOURCE"]
STRATEGY_SOURCE_TEMPLATE = mod["STRATEGY_SOURCE_TEMPLATE"]

LOCK_ERROR_PATTERNS = [
    "deadlock",
    "死锁",
    "lock timeout",
    "锁超时",
    "lock wait",
    "could not obtain lock",
    "canceling statement",
    "statement timeout",
    "concurrent update",
]


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def say(message: str) -> None:
    print(f"{iso_z(now_utc())} {message}", flush=True)


class Report:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        entry = {"name": name, "ok": bool(ok), "detail": detail}
        self.checks.append(entry)
        suffix = f": {detail}" if detail else ""
        say(f"[{'PASS' if ok else 'FAIL'}] {name}{suffix}")
        return bool(ok)

    def failed(self) -> list[dict[str, Any]]:
        return [c for c in self.checks if not c["ok"]]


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
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": f"{type(exc).__name__}: {exc}"[:500]}


def error_msg(body: Any) -> str:
    if not isinstance(body, dict):
        return str(body)[:300]
    parts = [str(body.get(k)) for k in ("code", "message", "messageZh") if body.get(k)]
    return " | ".join(parts)[:500]


def dec_text(value: Decimal) -> str:
    return format(value, "f")


def body_text(body: Any) -> str:
    try:
        return json.dumps(body, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(body)


def has_lock_or_5xx(status: int, body: Any, error: str | None) -> str | None:
    if status >= 500 or status == 0:
        return f"status={status}"
    text = body_text(body) + (" " + error if error else "")
    lowered = text.lower()
    for pat in LOCK_ERROR_PATTERNS:
        if pat in lowered:
            return pat
    return None


# ---------------------------------------------------------------------------
# 对象创建（复用时间线脚本的 helper 风格）
# ---------------------------------------------------------------------------


def new_symbol(prefix: str = "PIR8P") -> str:
    return prefix + "".join(
        secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5)
    ) + "USDT"


def create_account(api: Any, name: str, report: Report, label: str) -> dict[str, Any]:
    status, body = call_raw(api, "POST", "/api/v1/accounts", {
        "category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE",
        "name": name, "cash": "10000",
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.check(
        f"{label} POST /api/v1/accounts 返回 201（PAPER/cash=10000）",
        ok and body.get("status") == "ACTIVE" and body.get("mode") == "PAPER",
        f"status={status} body={json.dumps(body, ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 账户创建失败")
    return body


def configure_allocation(api: Any, accounts: dict[str, Any], report: Report) -> None:
    """与时间线一致：正式 API 调整 satellite 到 40%、风险档 MEDIUM、杠杆 2。"""
    request = {"corePct": "50", "satellitePct": "40", "reservePct": "10",
               "leverage": 2, "riskTier": "MEDIUM"}
    for key, acc in accounts.items():
        endpoint = f"/api/v1/positions/allocation?accountPublicId={acc['publicId']}"
        status, body = call_raw(api, "PUT", endpoint, request)
        layers = (body.get("layers") if isinstance(body, dict) else None) or []
        sat = next((l for l in layers if isinstance(l, dict) and l.get("layer") == "SATELLITE"), {})
        report.check(
            f"{key} 分仓配置 PUT {endpoint} 返回 200（satellite=40%、caps=3200、MEDIUM/2x）",
            status == 200 and isinstance(body, dict)
            and body.get("riskTier") == "MEDIUM" and int(body.get("leverage", -1)) == 2
            and sat.get("pct") in ("40", "40.0", "40.00")
            and as_decimal(sat.get("capNotional"), "capNotional") == Decimal("3200"),
            json.dumps({"status": status, "layers": layers}, ensure_ascii=False)[:400],
        )


def create_indicator(api: Any, name: str, report: Report) -> str:
    status, body = call_raw(api, "POST", "/api/v1/custom-indicators", {
        "name": name, "description": "三期均线（R8 并发探针）", "sourceText": INDICATOR_SOURCE,
    })
    ok = (status == 201 and isinstance(body, dict) and body.get("status") == "ACTIVE"
          and body.get("overlay") is True and int(body.get("warmup", -1)) == 3
          and bool(body.get("publicId")))
    report.check(
        f"POST /api/v1/custom-indicators 返回 201（{name}）",
        ok,
        f"status={status} body={json.dumps({k: body.get(k) for k in ('publicId','status','overlay','warmup','lastError')} if isinstance(body, dict) else body, ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure("指标创建失败")
    return body["publicId"]


def create_strategy(api: Any, name: str, indicator_name: str, report: Report) -> dict[str, Any]:
    source = STRATEGY_SOURCE_TEMPLATE.replace("__INDICATOR_NAME__", indicator_name)
    status, body = call_raw(api, "POST", "/api/v1/strategies", {
        "name": name, "assetClass": "CRYPTO", "dialect": "PYTHON", "sourceText": source,
    })
    ok = status == 201 and isinstance(body, dict) and body.get("status") == "ACTIVE" and bool(body.get("publicId"))
    report.check(
        f"POST /api/v1/strategies 返回 201（{name}）",
        ok,
        f"status={status} body={json.dumps({k: body.get(k) for k in ('publicId','status','name')} if isinstance(body, dict) else body, ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure(f"策略创建失败：{name}")
    return body


def create_trade(api: Any, account_id: str, strategy_id: str, instrument_id: str,
                 name: str, report: Report) -> dict[str, Any]:
    status, body = call_raw(api, "POST", TASKS_PATH, {
        "accountPublicId": account_id,
        "strategyPublicId": strategy_id,
        "instrumentId": instrument_id,
        "interval": INTERVAL,
        "amount": "1000",
        "executionMode": "MANUAL",
        "name": name,
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.check(
        f"{name} POST /api/v1/trade-tasks 返回 201（默认 OFF/ordersCount=0）",
        ok and body.get("enabled") is False and body.get("status") == "OFF"
        and body.get("executionMode") == "MANUAL",
        f"status={status} body={json.dumps({k: body.get(k) for k in ('publicId','enabled','status','executionMode')} if isinstance(body, dict) else body, ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure(f"交易创建失败：{name}")
    return body


def enable_trade(api: Any, task_id: str, label: str, report: Report) -> dict[str, Any]:
    status, body = call_raw(api, "POST", f"{TASKS_PATH}/{task_id}/enable", {})
    task = body.get("task") if isinstance(body, dict) else None
    ok = (status == 200 and isinstance(body, dict) and body.get("ok") is True
          and isinstance(task, dict) and task.get("status") == "RUNNING"
          and task.get("enabled") is True and bool(task.get("allocationPublicId"))
          and task.get("pauseReason") is None)
    report.check(
        f"{label} enable 返回 200（RUNNING、allocation 非空）",
        ok,
        json.dumps({"status": status, "ok": body.get("ok") if isinstance(body, dict) else None,
                    "failures": body.get("failures") if isinstance(body, dict) else None},
                   ensure_ascii=False)[:400],
    )
    if not ok:
        raise RunFailure(f"{label} enable 失败")
    return task


def ingest(ingest_client: Any, candles: list[dict[str, Any]], report: Report,
           label: str, expect_changed: int | None = None) -> None:
    status, body = ingest_client.candles(candles)
    ok = status == 200 and isinstance(body, dict) and int(body.get("received", -1)) == len(candles)
    if expect_changed is not None:
        ok = ok and int(body.get("changed", -1)) == expect_changed
    report.check(
        f"{label} 签名摄入返回 200（received={len(candles)}）",
        ok,
        f"status={status} body={json.dumps({k: body.get(k) for k in ('received','changed','unchanged')} if isinstance(body, dict) else body, ensure_ascii=False)[:200]}",
    )
    if not ok:
        raise RunFailure(f"{label} 签名摄入失败")


def get_task(api: Any, task_id: str) -> dict[str, Any]:
    body = api.get(f"{TASKS_PATH}/{task_id}")
    return body if isinstance(body, dict) else {}


def get_plan(api: Any, plan_id: str) -> dict[str, Any]:
    body = api.get(f"/api/v1/position-plans/{plan_id}")
    return body if isinstance(body, dict) else {}


def fetch_page(api: Any, task_id: str, tab: str) -> dict[str, Any]:
    page = api.get(f"{TASKS_PATH}/{task_id}/{tab}?page=0&size=50")
    return page if isinstance(page, dict) else {}


def run_wrapper(subcommand: str, timeout: float = 150.0) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["bash", str(WRAPPER), subcommand],
        capture_output=True, text=True, timeout=timeout, cwd=str(REPO),
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_kv_lines(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip()
    return out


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


def read_pid(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        return int(text) if text.isdigit() else None
    except OSError:
        return None


# ---------------------------------------------------------------------------
# 计划、预检、执行模式
# ---------------------------------------------------------------------------


def wait_plan_and_shadow(api: Any, task_id: str, deadline: float) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    while time.time() < deadline:
        plans = fetch_page(api, task_id, "plans").get("items") or []
        plan = next((p for p in plans if isinstance(p, dict) and p.get("origin") == "SIGNAL"), None)
        shadows = fetch_page(api, task_id, "shadow-orders").get("items") or []
        shadow = next((s for s in shadows if isinstance(s, dict) and s.get("reason") == "MANUAL"), None)
        if plan is not None and shadow is not None:
            return plan, shadow
        time.sleep(0.5)
    return None, None


def approve_plan(api: Any, plan_id: str, label: str, report: Report) -> None:
    status, body = call_raw(api, "POST", f"/api/v1/position-plans/{plan_id}/approve", None)
    ok = status == 200 and isinstance(body, dict) and body.get("status") == "APPROVED"
    report.check(
        f"{label} approve 返回 200（APPROVED）",
        ok,
        f"status={status} body={json.dumps({k: body.get(k) for k in ('status','executionNote')} if isinstance(body, dict) else body, ensure_ascii=False)[:250]}",
    )
    if not ok:
        raise RunFailure(f"{label} approve 失败")


def precheck_token(api: Any, plan_id: str, account_id: str, label: str, report: Report) -> str:
    plan = get_plan(api, plan_id)
    input_map = json.loads(plan.get("input") or "{}")
    computed_map = json.loads(plan.get("computed") or "{}")
    body: dict[str, Any] = {
        "accountPublicId": plan.get("accountPublicId") or account_id,
        "instrumentId": plan.get("instrumentId"),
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
    status, resp = call_raw(api, "POST", "/api/v1/risk/precheck", body)
    resp_dict = resp if isinstance(resp, dict) else {}
    token = resp_dict.get("orderToken")
    ok = (status == 200 and resp_dict.get("allowed") is True
          and isinstance(token, str) and len(token) > 0)
    report.check(
        f"{label} 预检返回 200（allowed=true 且签发 orderToken，不落盘）",
        ok,
        f"status={status} allowed={resp_dict.get('allowed')} tokenPresent={bool(token)} "
        f"blockingFailures={json.dumps([c for c in (resp_dict.get('checks') or []) if isinstance(c, dict) and c.get('pass') is False and c.get('blocking') is True], ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 预检未签发令牌")
    return str(token)


def switch_execution_mode_auto(api: Any, plan: dict[str, Any], account_id: str,
                               instrument_id: str, label: str, report: Report) -> None:
    """计划为 DRAFT 后，通过官方 API PUT /api/v1/execution-modes 切到 AUTO。"""
    strategy_numeric = plan.get("strategyId")
    if strategy_numeric is None:
        raise RunFailure(f"{label} 计划缺少 strategyId，无法切执行模式")
    body = {
        "accountPublicId": account_id,
        "strategyId": strategy_numeric,
        "instrumentId": instrument_id,
        "mode": "AUTO",
        "acknowledgedRisk": True,
    }
    status, resp = call_raw(api, "PUT", "/api/v1/execution-modes", body)
    ok = status == 200 and isinstance(resp, dict) and resp.get("mode") == "AUTO"
    report.check(
        f"{label} PUT /api/v1/execution-modes 切 AUTO 返回 200",
        ok,
        f"status={status} body={json.dumps({k: resp.get(k) for k in ('mode','strategyId','instrumentId')} if isinstance(resp, dict) else resp, ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 切 AUTO 失败")
    q_status, resolved = call_raw(
        api, "GET",
        f"/api/v1/execution-modes?accountPublicId={account_id}&instrumentId={instrument_id}&strategyId={strategy_numeric}",
    )
    report.check(
        f"{label} GET /api/v1/execution-modes 解析为 AUTO",
        q_status == 200 and isinstance(resolved, dict) and resolved.get("mode") == "AUTO",
        f"status={q_status} mode={resolved.get('mode') if isinstance(resolved, dict) else resolved}",
    )


# ---------------------------------------------------------------------------
# 并发请求
# ---------------------------------------------------------------------------


def fire_parallel(api: Any, calls: list[tuple[str, str, Any]], timeout: float = 30.0) -> list[dict[str, Any]]:
    """两个线程经 Barrier 同时发出调用；返回每项的 status/body/error/elapsed。"""
    barrier = threading.Barrier(len(calls))
    results: list[dict[str, Any] | None] = [None] * len(calls)

    def worker(idx: int, method: str, path: str, payload: Any) -> None:
        client = ApiClient(api.base)
        client.access_token = api.access_token
        client.refresh_token = api.refresh_token
        client.expires_at = time.time() + 3600.0  # 令牌本身 15m 有效；探针内不触发刷新
        try:
            barrier.wait(timeout=10)
            started = time.monotonic()
            status, body = call_raw(client, method, path, payload)
            results[idx] = {
                "status": status, "body": body, "error": None,
                "elapsed": round(time.monotonic() - started, 3),
            }
        except Exception as exc:  # noqa: BLE001
            results[idx] = {
                "status": 0, "body": None,
                "error": f"{type(exc).__name__}: {exc}"[:300], "elapsed": None,
            }

    threads = [
        threading.Thread(target=worker, args=(i, m, p, pl), daemon=True)
        for i, (m, p, pl) in enumerate(calls)
    ]
    for t in threads:
        t.start()
    deadline = time.monotonic() + timeout
    hung = False
    for t in threads:
        remaining = max(0.0, deadline - time.monotonic())
        t.join(remaining)
        if t.is_alive():
            hung = True
    out: list[dict[str, Any]] = []
    for i, item in enumerate(results):
        if item is None:
            out.append({"status": 0, "body": None, "error": "request hung (join timeout)", "elapsed": None})
        else:
            if hung:
                item["error"] = (item.get("error") or "") + " thread still alive at join deadline"
            out.append(item)
    return out


def order_statuses(api: Any, task_id: str) -> list[str]:
    items = snapshot(api, task_id)["orders"]["items"]
    return [str(o.get("status")) for o in items]


def task_orders(api: Any, task_id: str) -> list[dict[str, Any]]:
    return snapshot(api, task_id)["orders"]["items"]


def task_fills(api: Any, task_id: str) -> int:
    return snapshot(api, task_id)["fills"]["total"]


def race_message_ok(group: str, exec_status: int, exec_body: Any) -> tuple[bool, str]:
    msg = error_msg(exec_body)
    if group == "G1":
        return ("交易已关闭，未执行计划" in msg), msg
    if group == "G3":
        return ("交易已暂停（原因 ACCOUNT_FROZEN）" in msg), msg
    return ("交易已关闭，未执行计划" in msg or "交易已暂停（原因 ACCOUNT_FROZEN）" in msg), msg


def assert_task_race(
    report: Report, api: Any, group: str, label: str, task_id: str, account_id: str, plan_id: str,
    approved_before: bool, calls: list[dict[str, Any]], primary_name: str, other_name: str,
    cash_before: Decimal,
) -> str:
    primary, other = calls[0], calls[1]
    p_status, o_status = int(primary["status"]), int(other["status"])
    p_body, o_body = primary.get("body"), other.get("body")
    p_err, o_err = primary.get("error"), other.get("error")
    lock_p = has_lock_or_5xx(p_status, p_body, p_err)
    lock_o = has_lock_or_5xx(o_status, o_body, o_err)
    report.check(
        f"{label} 两个请求状态均在 {{200,409}}",
        p_status in (200, 409) and o_status in (200, 409),
        f"{primary_name}={p_status} {other_name}={o_status} "
        f"{primary_name}_error={p_err!r} {other_name}_error={o_err!r}",
    )
    report.check(
        f"{label} 无 5xx / 无死锁或锁超时文本",
        lock_p is None and lock_o is None,
        f"primary={lock_p!r} other={lock_o!r} "
        f"primaryBody={body_text(p_body)[:250]} otherBody={body_text(o_body)[:250]}",
    )

    time.sleep(3.0)
    orders = task_orders(api, task_id)
    statuses = [str(o.get("status")) for o in orders]
    fills = task_fills(api, task_id)
    cash_after = account_cash(api, account_id)
    detail = get_task(api, task_id)
    plan = get_plan(api, plan_id)
    plan_status = plan.get("status")
    plan_note = str(plan.get("executionNote") or "")

    report.check(
        f"{label} 3s 后无 NEW 订单",
        all(s != "NEW" for s in statuses),
        f"orders={statuses} orderIds={[o.get('publicId') for o in orders]}",
    )
    report.check(
        f"{label} 零成交且账户现金不变",
        fills == 0 and cash_after == cash_before,
        f"fills={fills} cash_before={dec_text(cash_before)} cash_after={dec_text(cash_after)}",
    )

    if p_status == 200:
        winner = "exec_won"
        report.check(
            f"{label} 执行胜出：另一侧也返回 200",
            o_status == 200,
            f"{primary_name}=200 {other_name}={o_status}",
        )
        report.check(
            f"{label} 执行胜出：恰好一笔订单且为 CANCELLED",
            len(orders) == 1 and statuses == ["CANCELLED"],
            f"orders={statuses}",
        )
        plan_ok = plan_status == "EXECUTED" or (
            plan_status == "REJECTED" and plan_note.startswith("订单已撤销")
        )
        report.check(
            f"{label} 执行胜出：计划 EXECUTED（或已由对账转为撤单 REJECTED）",
            plan_ok,
            f"planStatus={plan_status} executionNote={plan_note[:160]!r}",
        )
    else:
        winner = "state_won"
        msg_ok, msg = race_message_ok(group, p_status, p_body)
        report.check(
            f"{label} 状态变更胜出：{primary_name} 409 文案正确",
            p_status == 409 and msg_ok,
            f"{primary_name}={p_status} message={msg!r}",
        )
        report.check(
            f"{label} 状态变更胜出：无订单",
            len(orders) == 0,
            f"orders={statuses}",
        )
        expected_plan_status = "APPROVED" if approved_before else "DRAFT"
        note_ok = (
            ("交易已关闭，未执行计划" in plan_note or "交易已暂停（原因 ACCOUNT_FROZEN）" in plan_note)
            if group in ("G2", "G3", "G1") else False
        )
        report.check(
            f"{label} 状态变更胜出：计划保持 {expected_plan_status} 且 executionNote 含拒绝说明",
            plan_status == expected_plan_status and note_ok,
            f"planStatus={plan_status} executionNote={plan_note[:160]!r}",
        )
        if group in ("G1", "G2"):
            report.check(
                f"{label} 关闭胜出：{other_name}=200",
                o_status == 200,
                f"{other_name}={o_status} message={error_msg(o_body)!r}",
            )

    if group in ("G1", "G2"):
        report.check(
            f"{label} 交易最终关闭（OFF/enabled=false）",
            detail.get("enabled") is False and detail.get("status") == "OFF",
            f"status={detail.get('status')} enabled={detail.get('enabled')} pauseReason={detail.get('pauseReason')}",
        )
    else:
        acct = api.get(f"/api/v1/accounts/{account_id}")
        report.check(
            f"{label} 账户最终 FROZEN 且交易 PAUSED/ACCOUNT_FROZEN",
            acct.get("status") == "FROZEN"
            and detail.get("status") == "PAUSED"
            and detail.get("pauseReason") == "ACCOUNT_FROZEN"
            and detail.get("enabled") is True,
            f"accountStatus={acct.get('status')} taskStatus={detail.get('status')} "
            f"pauseReason={detail.get('pauseReason')} enabled={detail.get('enabled')}",
        )
        if p_status == 200:
            report.check(
                f"{label} 冻结响应 cancelledOrders=1（撤销胜出执行所建 NEW 单）",
                isinstance(o_body, dict) and int(o_body.get("cancelledOrders", -1)) == 1,
                f"freezeBody={json.dumps({k: o_body.get(k) for k in ('status','cancelledOrders')} if isinstance(o_body, dict) else o_body, ensure_ascii=False)}",
            )
        elif o_status == 200:
            report.check(
                f"{label} 冻结响应 cancelledOrders=0（冻结先完成，无单可撤）",
                isinstance(o_body, dict) and int(o_body.get("cancelledOrders", -1)) == 0,
                f"freezeBody={json.dumps({k: o_body.get(k) for k in ('status','cancelledOrders')} if isinstance(o_body, dict) else o_body, ensure_ascii=False)}",
            )

    p_msg = error_msg(p_body) if p_status == 409 else None
    o_msg = error_msg(o_body) if o_status == 409 else None
    say(
        f"R8-PROBE {label} winner={winner} {primary_name}={p_status} {other_name}={o_status} "
        f"{primary_name}Message={json.dumps(p_msg, ensure_ascii=False)} "
        f"{other_name}Message={json.dumps(o_msg, ensure_ascii=False)} "
        f"orders={statuses} plan={plan_status} fills={fills} "
        f"cash_unchanged={'yes' if cash_after == cash_before else 'no'}"
    )
    return winner


def assert_control_race(
    report: Report, label: str, task_id: str, calls: list[dict[str, Any]],
) -> None:
    disable, patch = calls[0], calls[1]
    d_status, p_status = int(disable["status"]), int(patch["status"])
    d_body, p_body = disable.get("body"), patch.get("body")
    d_err, p_err = disable.get("error"), patch.get("error")
    lock_d = has_lock_or_5xx(d_status, d_body, d_err)
    lock_p = has_lock_or_5xx(p_status, p_body, p_err)
    report.check(
        f"{label} disable 与 PATCH 均返回 200/409、无 5xx",
        d_status in (200, 409) and p_status in (200, 409)
        and lock_d is None and lock_p is None,
        f"disable={d_status} patch={p_status} disableError={lock_d!r} patchError={lock_p!r} "
        f"disableBody={body_text(d_body)[:200]} patchBody={body_text(p_body)[:200]}",
    )
    report.check(
        f"{label} 无死锁或锁超时文本",
        not any(pat in (body_text(d_body) + " " + body_text(p_body) + " " + str(d_err) + " " + str(p_err)).lower()
                for pat in LOCK_ERROR_PATTERNS),
        f"disableMsg={error_msg(d_body)!r} patchMsg={error_msg(p_body)!r}",
    )
    time.sleep(1.0)
    detail = get_task(api_get_ctx(), task_id)
    say(
        f"R8-PROBE {label} winner=control disable={d_status} patch={p_status} "
        f"finalEnabled={detail.get('enabled')} finalStatus={detail.get('status')} amount={detail.get('amount')}"
    )
    if d_status == 200:
        report.check(
            f"{label} disable 成功后交易最终 OFF",
            detail.get("enabled") is False and detail.get("status") == "OFF",
            f"status={detail.get('status')} enabled={detail.get('enabled')} amount={detail.get('amount')}",
        )


_API_CTX: dict[str, Any] = {}


def api_get_ctx() -> Any:
    return _API_CTX["api"]


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def run_probe(report: Report, ctx: dict[str, Any]) -> dict[str, Any]:
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080").strip()
    secret = os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
    if not secret:
        raise RunFailure("缺少环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
    api = ApiClient(api_base)
    ingest_client = IngestClient(api_base, secret)
    _API_CTX["api"] = api
    ctx.setdefault("objects", {})
    ctx["api"] = api
    ctx["ingest"] = ingest_client

    run_tag = _START.strftime("%H%M%S")
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))
    email = f"pir-r8-probe-{_START.strftime('%Y%m%d%H%M%S')}-{suffix}@tradepulse.local"
    password = "Pir-R8-probe-" + secrets.token_hex(8)
    status, _ = api.register(email, password)
    report.check(
        "注册新用户返回 201 且 token 已安装",
        status == 201 and bool(api.access_token) and bool(api.refresh_token),
        f"status={status} email={mask_email(email)}",
    )
    ctx["objects"]["user"] = {"email": mask_email(email)}

    accounts: dict[str, Any] = {}
    for key in ("A1", "A2", "A3"):
        accounts[key] = create_account(api, f"R8P {key} {run_tag}", report, key)
    ctx["objects"]["accounts"] = {k: {"publicId": v.get("publicId")} for k, v in accounts.items()}
    configure_allocation(api, accounts, report)

    indicator_name = f"PIR8P SMA3 {run_tag} {suffix[:4]}"
    create_indicator(api, indicator_name, report)

    # 12 个任务：G1 4（A1）、G2 4（A2）、G3 3（A3）、CONTROL 1（A1），每个任务独立标的+策略。
    specs: list[tuple[str, str, str]] = []
    for i in range(1, 5):
        specs.append((f"G1-{i}", "G1", "A1"))
    for i in range(1, 5):
        specs.append((f"G2-{i}", "G2", "A2"))
    for i in range(1, 4):
        specs.append((f"G3-{i}", "G3", "A3"))
    specs.append(("CONTROL", "CONTROL", "A1"))

    tasks: dict[str, dict[str, Any]] = {}
    instruments: dict[str, dict[str, str]] = {}
    strategies: dict[str, dict[str, Any]] = {}
    for label, group, akey in specs:
        symbol = new_symbol()
        instrument_id = f"BINANCE:SPOT:{symbol}"
        instruments[label] = {"symbol": symbol, "instrumentId": instrument_id}
        strategies[label] = create_strategy(api, f"R8P {label} {symbol} {run_tag}", indicator_name, report)
    ctx["objects"]["instruments"] = instruments

    # 5 根预热 K 线（close=100）：以当前 5 分钟块起点为基准向前取已收盘的 5 根（同时创建标的）
    floor = floor_boundary(now_utc())
    warmup_candles: list[dict[str, Any]] = []
    for label, inst in instruments.items():
        for k in range(1, 6):
            open_time = floor - BAR * k
            warmup_candles.append(make_candle(inst["symbol"], open_time, 100))
    ingest(ingest_client, warmup_candles, report, "预热 K 线（每标的 5 根 close=100）", expect_changed=len(warmup_candles))

    for label, group, akey in specs:
        symbol = instruments[label]["symbol"]
        instrument_id = instruments[label]["instrumentId"]
        task = create_trade(
            api, accounts[akey]["publicId"], strategies[label]["publicId"], instrument_id,
            f"R8P {label} {symbol} MANUAL {run_tag}", report,
        )
        task_detail = enable_trade(api, task["publicId"], label, report)
        tasks[label] = {
            "label": label, "group": group, "accountKey": akey,
            "accountPublicId": accounts[akey]["publicId"],
            "taskPublicId": task["publicId"],
            "strategyPublicId": strategies[label]["publicId"],
            "instrumentId": instrument_id,
            "symbol": symbol,
            "allocationPublicId": task_detail.get("allocationPublicId"),
        }
    ctx["objects"]["tasks"] = tasks
    ctx["objects"]["strategies"] = {k: {"publicId": v["publicId"]} for k, v in strategies.items()}

    # 停止撮合引擎（ownership 核对 helper）：胜出的执行所建订单保持 NEW，直到等待的禁用/冻结撤销
    rc, out, err = run_wrapper("__stop_execution", timeout=90)
    kv = parse_kv_lines(out)
    old_pid = kv.get("OLD_PID")
    stopped = rc == 0 and kv.get("STOP_OK") == "1" and (old_pid == "missing" or not proc_alive(int(old_pid) if (old_pid or "").isdigit() else -1))
    report.check(
        "停止 execution engine（ownership 核对）返回 STOP_OK=1 且旧 pid 已退出",
        stopped,
        f"rc={rc} OLD_PID={old_pid} output={(out + err)[:400]}",
    )
    if not stopped:
        raise RunFailure("停止 execution engine 失败")
    ctx["engineStopped"] = True
    ctx["oldEnginePid"] = old_pid

    # 触发 bar：等待下一个 5 分钟边界闭合后投递（open = 边界 - 5m，close = 112）
    now = now_utc()
    boundary = floor_boundary(now) + BAR
    if boundary <= now:
        boundary += BAR
    trigger_open = boundary - BAR
    wait_seconds = (boundary + timedelta(seconds=1) - now_utc()).total_seconds()
    say(f"[wait] 等待 {max(0.0, wait_seconds):.0f}s 到 {iso_z(boundary)}（触发 bar 收盘，open={iso_z(trigger_open)}）")
    if wait_seconds > 0:
        time.sleep(wait_seconds)
    trigger_candles = [make_candle(inst["symbol"], trigger_open, 112) for inst in instruments.values()]
    ingest(ingest_client, trigger_candles, report, "触发 bar（close=112）", expect_changed=len(trigger_candles))

    # 等待每个任务都有 DRAFT 信号计划与 MANUAL 影子（≤60s）
    deadline = time.time() + 60.0
    plans: dict[str, dict[str, Any]] = {}
    for label, task in tasks.items():
        plan, shadow = wait_plan_and_shadow(api, task["taskPublicId"], deadline)
        ok = plan is not None and shadow is not None
        report.check(
            f"{label} 触发后 ≤60s 出现 DRAFT/SIGNAL 计划与 MANUAL 影子",
            ok,
            f"plan={plan.get('publicId') if isinstance(plan, dict) else None} "
            f"planStatus={plan.get('status') if isinstance(plan, dict) else None} "
            f"shadow={shadow.get('publicId') if isinstance(shadow, dict) else None}",
        )
        if not ok:
            raise RunFailure(f"{label} 等待计划/影子超时")
        plans[label] = plan
    ctx["objects"]["plans"] = {k: {"publicId": v.get("publicId")} for k, v in plans.items()}

    # G2：计划为 DRAFT 后经官方 API 切 AUTO（影子已存在，补派发不会重复派发）
    for label, task in tasks.items():
        if task["group"] == "G2":
            full_plan = get_plan(api, plans[label]["publicId"])
            switch_execution_mode_auto(
                api, full_plan, task["accountPublicId"], task["instrumentId"], label, report
            )
    # 确认 G2 切换后计划仍为 DRAFT 且无订单
    time.sleep(1.0)
    for label, task in tasks.items():
        if task["group"] != "G2":
            continue
        p_now = get_plan(api, plans[label]["publicId"])
        o_now = order_statuses(api, task["taskPublicId"])
        report.check(
            f"{label} 切 AUTO 后计划仍 DRAFT 且无订单（影子阻止补派发）",
            p_now.get("status") == "DRAFT" and len(o_now) == 0,
            f"planStatus={p_now.get('status')} orders={o_now}",
        )

    # G1/G3：approve → 预检签发令牌
    tokens: dict[str, str] = {}
    for label, task in tasks.items():
        group = task["group"]
        if group not in ("G1", "G3"):
            continue
        plan_id = plans[label]["publicId"]
        approve_plan(api, plan_id, label, report)
        tokens[label] = precheck_token(api, plan_id, task["accountPublicId"], label, report)

    # 逐任务并发竞态
    for label, task in tasks.items():
        group = task["group"]
        if group == "CONTROL":
            continue
        plan_id = plans[label]["publicId"]
        account_id = task["accountPublicId"]
        task_id = task["taskPublicId"]
        cash_before = account_cash(api, account_id)
        if group == "G1":
            calls_spec = [
                ("POST", f"/api/v1/position-plans/{plan_id}/execute", {"orderToken": tokens[label]}),
                ("POST", f"{TASKS_PATH}/{task_id}/disable", {}),
            ]
            primary_name, other_name = "execute", "disable"
            approved_before = True
        elif group == "G2":
            calls_spec = [
                ("POST", f"/api/v1/position-plans/{plan_id}/auto-execute", None),
                ("POST", f"{TASKS_PATH}/{task_id}/disable", {}),
            ]
            primary_name, other_name = "auto-execute", "disable"
            approved_before = False
        else:  # G3
            calls_spec = [
                ("POST", f"/api/v1/position-plans/{plan_id}/execute", {"orderToken": tokens[label]}),
                ("POST", f"/api/v1/accounts/{account_id}/freeze", {}),
            ]
            primary_name, other_name = "execute", "freeze"
            approved_before = True
        calls = fire_parallel(api, calls_spec, timeout=30.0)
        assert_task_race(
            report, api, group, label, task_id, account_id, plan_id, approved_before,
            calls, primary_name, other_name, cash_before,
        )

    # CONTROL：开启中的 MANUAL 交易 disable ‖ PATCH {"amount":"900"}
    ctrl = tasks["CONTROL"]
    calls = fire_parallel(api, [
        ("POST", f"{TASKS_PATH}/{ctrl['taskPublicId']}/disable", {}),
        ("PATCH", f"{TASKS_PATH}/{ctrl['taskPublicId']}", {"amount": "900"}),
    ], timeout=30.0)
    assert_control_race(report, "CONTROL", ctrl["taskPublicId"], calls)
    return ctx


def cleanup(report: Report, ctx: dict[str, Any]) -> None:
    api = ctx.get("api") or _API_CTX.get("api")
    objects = ctx.get("objects") or {}
    tasks = objects.get("tasks") or {}
    accounts = objects.get("accounts") or {}
    say("== 清理 ==")
    if api is not None:
        # 解冻所有冻结账户（A3 等）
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
            except Exception as exc:  # noqa: BLE001
                report.check(f"清理：{akey} 解冻", False, f"{type(exc).__name__}: {exc}"[:250])
        # 关闭全部任务
        for label, task in tasks.items():
            tid = task.get("taskPublicId")
            if not tid:
                continue
            try:
                detail = get_task(api, tid)
                if detail.get("enabled") is False and detail.get("status") == "OFF":
                    report.check(
                        f"清理：{label} 已处于 OFF",
                        True,
                        f"status={detail.get('status')} enabled={detail.get('enabled')}",
                    )
                    continue
                st, body = call_raw(api, "POST", f"{TASKS_PATH}/{tid}/disable", {})
                detail_after = get_task(api, tid)
                report.check(
                    f"清理：关闭 {label} 后 OFF/enabled=false",
                    st == 200 and isinstance(body, dict) and body.get("enabled") is False
                    and detail_after.get("enabled") is False and detail_after.get("status") == "OFF",
                    f"status={st} detail={detail_after.get('status')}/{detail_after.get('enabled')}",
                )
            except Exception as exc:  # noqa: BLE001
                report.check(f"清理：关闭 {label}", False, f"{type(exc).__name__}: {exc}"[:250])
        # 账户最终 ACTIVE
        for akey, acc in accounts.items():
            aid = acc.get("publicId") if isinstance(acc, dict) else acc
            if not aid:
                continue
            try:
                st, body = call_raw(api, "GET", f"/api/v1/accounts/{aid}")
                report.check(
                    f"清理：{akey} 账户最终 ACTIVE",
                    st == 200 and isinstance(body, dict) and body.get("status") == "ACTIVE",
                    f"status={body.get('status') if isinstance(body, dict) else body}",
                )
            except Exception as exc:  # noqa: BLE001
                report.check(f"清理：{akey} 账户状态", False, f"{type(exc).__name__}: {exc}"[:250])

    # 恢复撮合引擎
    run_dir = Path(os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e"))
    pid_file = run_dir / "execution.pid"
    pid = read_pid(pid_file)
    if pid is None or not proc_alive(pid):
        say("清理：execution engine 未运行，通过包装脚本 __start_execution 恢复")
        try:
            rc, out, err = run_wrapper("__start_execution", timeout=150)
            kv = parse_kv_lines(out)
            new_pid = kv.get("NEW_PID")
            ok = (rc == 0 and kv.get("START_OK") == "1"
                  and (new_pid or "").isdigit() and proc_alive(int(new_pid)))
            report.check(
                "清理：execution engine 重启成功（START_OK=1、check_workers RC=0）",
                ok and kv.get("CHECK_WORKERS_RC") == "0",
                f"rc={rc} NEW_PID={new_pid} CHECK_WORKERS_RC={kv.get('CHECK_WORKERS_RC')} output={(out + err)[:500]}",
            )
            if ok:
                pid = int(new_pid)
        except Exception as exc:  # noqa: BLE001
            report.check("清理：重启 execution engine", False, f"{type(exc).__name__}: {exc}"[:250])
    alive = pid is not None and proc_alive(pid)
    ownership = read_ownership(run_dir)
    report.check(
        "清理：execution engine 最终运行中且 ownership 三项一致",
        alive and ownership.get("execution_pid") == str(pid)
        and bool(ownership.get("execution_starttime")) and bool(ownership.get("execution_cmd")),
        f"pid={pid} ownership_pid={ownership.get('execution_pid')} "
        f"starttime={ownership.get('execution_starttime')} cmd={ownership.get('execution_cmd')}",
    )
    say(f"清理：execution engine pid={pid}")
    ctx["finalEnginePid"] = pid


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="r8-1-concurrent-probe.py")
    parser.add_argument("--out-dir", default=str(HERE))
    parser.add_argument("--output", default="")
    args = parser.parse_args(argv)

    print(f"UTC_START={iso_z(_START)}")
    print(f"COMMAND=python3 -B {Path(__file__).resolve()}")
    print(f"CWD={os.getcwd()}")
    print(f"HEAD={subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], text=True).strip() if (REPO / '.git').exists() else 'unknown'}")
    report = Report()
    ctx: dict[str, Any] = {"objects": {}}
    fatal: str | None = None
    started = now_utc()
    try:
        ctx = run_probe(report, ctx)
    except Exception as exc:  # noqa: BLE001
        fatal = f"{type(exc).__name__}: {exc}"[:800]
        say(f"[FATAL] {fatal}")
    try:
        cleanup(report, ctx)
    except Exception as exc:  # noqa: BLE001
        report.check("清理步骤未异常中止", False, f"{type(exc).__name__}: {exc}"[:500])
    finished = now_utc()
    failed = report.failed()
    n_pass = len(report.checks) - len(failed)
    n_fail = len(failed)
    ok = fatal is None and n_fail == 0
    print()
    if failed:
        for item in failed:
            print(f"[FAIL] {item['name']}: {item['detail']}")
    print(f"UTC_END={iso_z(finished)}")
    print(f"checksSummary: total={len(report.checks)} pass={n_pass} fail={n_fail}")
    print(f"{n_pass} PASS / {n_fail} FAIL")
    print("RESULT: PASS" if ok else "RESULT: FAIL")
    if fatal:
        print(f"FATAL={fatal}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
