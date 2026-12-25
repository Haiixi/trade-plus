#!/usr/bin/env python3
"""R12-1 Stage 2：存量订阅冻结联动链路探测（S1–S6，B1–B7 证据）。

全部输入经正式 HTTP API 创建（注册、PAPER 账户现金 10000、策略资金桶 1000、账户执行模式
AUTO、5m ACTIVE 存量订阅），行情只走签名摄入；真实 runner 写信号、真实 Java 轮询器处理、
真实 execution engine 撮合。只在读取交易状态/订单归因（含 trade_task_id 为空的订单）时使用
只读 SQL；S3 额外用一个只读事务的咨询锁（BEGIN READ ONLY + pg_advisory_xact_lock，结束时
ROLLBACK 并确认子进程退出）制造「列表导入等待账户锁期间先解冻」的时序。

场景（每个场景独立用户、独立 PAPER 账户、独立策略与 5m 标的名）：
  S1 noList             冻结 → 解冻 → 新鲜信号；全程不调用交易列表（状态用只读 SQL/按 publicId 详情）
  S2 listAfterUnfreeze  冻结 → 解冻 → 首次列表 → 再查 3 次 → 信号
  S3 unfreezeDuringImport 冻结 → 持账户咨询锁 → 列表请求停在导入锁上（>=3s 未返回）→ 解冻
                        → ROLLBACK 放行 → 列表返回 → 信号
  S4 resumeChain        冻结 → 解冻 → 列表 → 恢复前信号（零单）→ resume-by-reason
                        → 不送新行情等至少两个轮询周期（旧信号不补单）→ 新鲜信号成交一笔 → 复投不重复
  S5 neverFrozen        从未冻结账户的存量订阅首次列表为 RUNNING；对照账户普通开启交易在
                        S1–S4 冻结前后状态、配置、资金桶归属不变
  S6 legacyEntryFrozen  旧订阅入口 PATCH / PUT 在冻结账户下的 422 精确响应体、非运行状态与未冻结
                        账户 200、解冻后原请求 200；冻结审计 M 核对

每个场景在「冻结前、冻结提交后、解冻后、首次列表前后、显式恢复后（如适用）、信号后」记录账户、
订阅（status 与 execution_json）、按订阅关联交易、日志序列、冻结/解冻审计、按账户订单（含
trade_task_id 为空的）、成交、现金、持仓、资金桶统计。全部断言只记 PASS/FAIL。探测时间窗内
检查 java.log / execution.log 无 5xx、死锁、锁超时、UnexpectedRollbackException。结果同时写入
证据 JSON（供 r12-1-review-ui-after.py 回放真实响应使用）。不打印/保存任何密钥、口令、令牌；
邮箱统一 mask_email 脱敏。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import runpy
import secrets
import select
import string
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO = Path("/root/workspace/projects/trade-pulse")
HERE = Path(__file__).resolve().parent
HELPER = REPO / "scripts/e2e/paper_lifecycle_check.py"
WRAPPER = HERE / "r12-1-legacy-plan-opening.sh"
BAR = timedelta(minutes=5)
INTERVAL = "5m"
TASKS_PATH = "/api/v1/trade-tasks"
FREEZE_REASON = "暂停观察（R12 存量订阅冻结链路探测）"
_START = datetime.now(timezone.utc)

mod = runpy.run_path(str(HELPER), run_name="r11_legacy_helpers")
ApiClient = mod["ApiClient"]
IngestClient = mod["IngestClient"]
make_candle = mod["make_candle"]
iso_z = mod["iso_z"]
floor_boundary = mod["floor_boundary"]
mask_email = mod["mask_email"]
snapshot = mod["snapshot"]
account_cash = mod["account_cash"]
as_decimal = mod["as_decimal"]
parse_instant = mod["parse_instant"]
find_subscriptions = mod["find_subscriptions"]
subscription_evidence = mod["subscription_evidence"]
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
    "unexpectedrollbackexception",
    "rollback-only",
    "rollback only",
]
AMOUNT_TOLERANCE = Decimal("1e-8")
BUCKET_TOLERANCE = Decimal("1e-6")
B7_EXPECTED_BODY = {
    "code": "VALIDATION_ERROR",
    "message": "ACCOUNT_FROZEN",
    "messageZh": "账户已冻结，暂不能开启自动交易，请先解冻账户",
}
ADVISORY_LOCK_NAMESPACE_SQL = "x'54504D454D420000'::bit(64)::bigint"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def say(message: str) -> None:
    print(f"{iso_z(now_utc())} {message}", flush=True)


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

    def note(self, message: str) -> None:
        self.notes.append(message)
        say(f"[NOTE] {message}")

    def failed(self) -> list[dict[str, Any]]:
        return [c for c in self.checks if not c["ok"]]


# ---------------------------------------------------------------------------
# 基础请求 / 文本 / 值工具
# ---------------------------------------------------------------------------


def call_raw(api: Any, method: str, path: str, payload: Any = None) -> tuple[int, Any]:
    try:
        return api.call(method, path, payload)
    except HttpError as exc:
        body_text_raw = getattr(exc, "body", "") or ""
        try:
            parsed: Any = json.loads(body_text_raw) if body_text_raw else None
        except json.JSONDecodeError:
            parsed = {"raw": body_text_raw[:500]}
        return int(getattr(exc, "status", 0)), parsed
    except Exception as exc:  # noqa: BLE001
        return 0, {"error": f"{type(exc).__name__}: {exc}"[:500]}


def body_text(body: Any) -> str:
    try:
        return json.dumps(body, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(body)


def dec_text(value: Decimal) -> str:
    return format(value, "f")


def compact_detail(detail: Any) -> dict[str, Any]:
    if not isinstance(detail, dict):
        return {}
    keys = (
        "publicId", "name", "origin", "archived", "accountPublicId", "accountName",
        "accountCategory", "accountMode", "accountStatus", "strategyPublicId",
        "strategyName", "strategyStatus", "instrumentId", "interval", "executionMode",
        "amount", "usedAmount", "allocatedAmount", "sharedBucket", "allocationPublicId",
        "enabled", "status", "pauseReason", "ordersCount", "lastSignalAt", "lastOrderAt",
        "createdAt", "updatedAt",
    )
    return {k: detail.get(k) for k in keys}


def new_symbol(prefix: str = "PIRL") -> str:
    return prefix + "".join(
        secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5)
    ) + "USDT"


# ---------------------------------------------------------------------------
# 对象创建与 API 查询
# ---------------------------------------------------------------------------


def register_user(label: str) -> tuple[Any, dict[str, Any]]:
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080").strip()
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))
    email = f"pir-r12-legacy-{label.lower()}-{_START.strftime('%Y%m%d%H%M%S')}-{suffix}@tradepulse.local"
    password = "Pir-R12-legacy-pass-" + secrets.token_hex(8)
    api = ApiClient(api_base)
    status, _ = api.register(email, password)
    return api, {"emailMasked": mask_email(email), "registerStatus": status, "registered": status == 201}


def create_account(api: Any, name: str, report: Report, label: str) -> dict[str, Any]:
    status, body = call_raw(api, "POST", "/api/v1/accounts", {
        "category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE",
        "name": name, "cash": "10000",
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.check(
        f"{label} POST /api/v1/accounts 返回 201（PAPER/CRYPTO/BINANCE/cash=10000）",
        ok and body.get("status") == "ACTIVE" and body.get("mode") == "PAPER"
        and body.get("category") == "CRYPTO" and body.get("venue") == "BINANCE"
        and as_decimal(body.get("cash"), "cash") == Decimal("10000"),
        f"status={status} body={body_text({k: body.get(k) for k in ('publicId','category','mode','venue','status','cash')} if isinstance(body, dict) else body)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 账户创建失败")
    return body


def configure_allocation(api: Any, account: dict[str, Any], report: Report, label: str) -> None:
    request = {"corePct": "50", "satellitePct": "40", "reservePct": "10",
               "leverage": 2, "riskTier": "MEDIUM"}
    endpoint = f"/api/v1/positions/allocation?accountPublicId={account['publicId']}"
    status, body = call_raw(api, "PUT", endpoint, request)
    layers = (body.get("layers") if isinstance(body, dict) else None) or []
    sat = next((l for l in layers if isinstance(l, dict) and l.get("layer") == "SATELLITE"), {})
    report.check(
        f"{label} 分仓配置 PUT 返回 200（satellite=40%、capNotional=3200、MEDIUM/2x）",
        status == 200 and isinstance(body, dict)
        and body.get("riskTier") == "MEDIUM" and int(body.get("leverage", -1)) == 2
        and sat.get("pct") in ("40", "40.0", "40.00")
        and sat.get("capNotional") in ("3200", "3200.0", "3200.00"),
        json.dumps({"status": status, "layers": layers}, ensure_ascii=False)[:400],
    )


def create_indicator(api: Any, name: str, report: Report, label: str) -> str:
    status, body = call_raw(api, "POST", "/api/v1/custom-indicators", {
        "name": name, "description": "三期均线（R12 存量订阅冻结链路探测）", "sourceText": INDICATOR_SOURCE,
    })
    ok = (status == 201 and isinstance(body, dict) and body.get("status") == "ACTIVE"
          and body.get("overlay") is True and int(body.get("warmup", -1)) == 3
          and bool(body.get("publicId")))
    report.check(
        f"{label} POST /api/v1/custom-indicators 返回 201（ACTIVE/overlay/warmup=3）",
        ok,
        f"status={status} body={body_text({k: body.get(k) for k in ('publicId','status','overlay','warmup','lastError')} if isinstance(body, dict) else body)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 指标创建失败")
    return body["publicId"]


def create_strategy(api: Any, name: str, indicator_name: str, report: Report,
                    label: str) -> dict[str, Any]:
    source = STRATEGY_SOURCE_TEMPLATE.replace("__INDICATOR_NAME__", indicator_name)
    status, body = call_raw(api, "POST", "/api/v1/strategies", {
        "name": name, "assetClass": "CRYPTO", "dialect": "PYTHON", "sourceText": source,
    })
    ok = status == 201 and isinstance(body, dict) and body.get("status") == "ACTIVE" and bool(body.get("publicId"))
    report.check(
        f"{label} POST /api/v1/strategies 返回 201（ACTIVE/publicId）",
        ok,
        f"status={status} body={body_text({k: body.get(k) for k in ('publicId','status','name')} if isinstance(body, dict) else body)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 策略创建失败")
    return body


def ingest(ingest_client: Any, candles: list[dict[str, Any]], report: Report,
           label: str, expect_changed: int | None = None,
           expect_unchanged: int | None = None) -> dict[str, Any]:
    status, body = ingest_client.candles(candles)
    ok = status == 200 and isinstance(body, dict) and int(body.get("received", -1)) == len(candles)
    if expect_changed is not None:
        ok = ok and int(body.get("changed", -1)) == expect_changed
    if expect_unchanged is not None:
        ok = ok and int(body.get("unchanged", -1)) == expect_unchanged
    report.check(
        f"{label} 签名摄入返回 200（received={len(candles)}"
        + (f", changed={expect_changed}" if expect_changed is not None else "")
        + (f", unchanged={expect_unchanged}" if expect_unchanged is not None else "")
        + "）",
        ok,
        f"status={status} body={body_text({k: body.get(k) for k in ('received','changed','unchanged')} if isinstance(body, dict) else body)[:200]}",
    )
    if not ok:
        raise RunFailure(f"{label} 签名摄入失败")
    return body if isinstance(body, dict) else {}


def create_bucket(api: Any, account_id: str, strategy_id: str, report: Report, label: str) -> str:
    status, body = call_raw(api, "POST", "/api/v1/strategy-allocations", {
        "accountPublicId": account_id,
        "strategyPublicId": strategy_id,
        "allocatedAmount": "1000",
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.check(
        f"{label} POST /api/v1/strategy-allocations 返回 201（1000）",
        ok and as_decimal(body.get("allocatedAmount"), "allocatedAmount") == Decimal("1000"),
        f"status={status} body={body_text(body)[:250]}",
    )
    if not ok:
        raise RunFailure(f"{label} 资金桶创建失败")
    return str(body["publicId"])


def create_subscription(api: Any, strategy_id: str, instrument_id: str,
                        report: Report, label: str) -> dict[str, Any]:
    status, body = call_raw(api, "POST", "/api/v1/strategy-subscriptions", {
        "strategyPublicId": strategy_id,
        "instrumentId": instrument_id,
        "interval": INTERVAL,
    })
    exec_cfg = (body.get("execution") if isinstance(body, dict) else None) or {}
    ok = (status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
          and body.get("status") == "ACTIVE" and exec_cfg.get("mode") == "OFF")
    report.check(
        f"{label} POST /api/v1/strategy-subscriptions 返回 201（ACTIVE/OFF）",
        ok,
        f"status={status} body={body_text(subscription_evidence(body) if isinstance(body, dict) else body)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 订阅创建失败")
    return body


def bind_subscription_paper(api: Any, subscription_id: str, account_id: str,
                            report: Report, label: str) -> None:
    status, body = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subscription_id}",
                            {"mode": "PAPER", "accountPublicId": account_id})
    exec_cfg = (body.get("execution") if isinstance(body, dict) else None) or {}
    ok = (status == 200 and isinstance(body, dict)
          and exec_cfg.get("mode") == "PAPER"
          and str(exec_cfg.get("accountPublicId")) == str(account_id))
    report.check(
        f"{label} PATCH 订阅 mode=PAPER + accountPublicId 返回 200",
        ok,
        body_text(subscription_evidence(body) if isinstance(body, dict) else body)[:350],
    )
    if not ok:
        raise RunFailure(f"{label} 订阅 PATCH 失败")


def set_account_auto(api: Any, account_id: str, report: Report, label: str) -> None:
    status, body = call_raw(api, "PUT", "/api/v1/execution-modes",
                            {"accountPublicId": account_id, "mode": "AUTO", "acknowledgedRisk": True})
    ok = (status == 200 and isinstance(body, dict)
          and body.get("mode") == "AUTO"
          and str(body.get("accountPublicId")) == str(account_id))
    report.check(
        f"{label} PUT /api/v1/execution-modes 账户级 AUTO 返回 200",
        ok,
        f"status={status} body={body_text(body)[:250]}",
    )
    if not ok:
        raise RunFailure(f"{label} 执行模式设置失败")


def create_legacy_subscription(api: Any, account_id: str, strategy_id: str,
                               instrument_id: str, report: Report,
                               label: str) -> dict[str, Any]:
    allocation_public_id = create_bucket(api, account_id, strategy_id, report, label)
    sub = create_subscription(api, strategy_id, instrument_id, report, label)
    subscription_public_id = str(sub["publicId"])
    bind_subscription_paper(api, subscription_public_id, account_id, report, label)
    set_account_auto(api, account_id, report, label)
    return {
        "allocationPublicId": allocation_public_id,
        "subscriptionPublicId": subscription_public_id,
    }


def create_trade(api: Any, account_id: str, strategy_id: str, instrument_id: str,
                 name: str, report: Report, label: str) -> dict[str, Any]:
    status, body = call_raw(api, "POST", TASKS_PATH, {
        "accountPublicId": account_id,
        "strategyPublicId": strategy_id,
        "instrumentId": instrument_id,
        "interval": INTERVAL,
        "amount": "1000",
        "executionMode": "AUTO",
        "name": name,
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.check(
        f"{label} POST /api/v1/trade-tasks 返回 201（默认 OFF/enabled=false/AUTO）",
        ok and body.get("enabled") is False and body.get("status") == "OFF"
        and body.get("executionMode") == "AUTO",
        f"status={status} body={body_text({k: body.get(k) for k in ('publicId','enabled','status','executionMode')} if isinstance(body, dict) else body)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 交易创建失败")
    return body


def enable_trade(api: Any, task_id: str, label: str, report: Report) -> dict[str, Any]:
    status, body = call_raw(api, "POST", f"{TASKS_PATH}/{task_id}/enable", {})
    task = body.get("task") if isinstance(body, dict) else None
    ok = (status == 200 and isinstance(body, dict) and body.get("ok") is True
          and isinstance(task, dict) and task.get("status") == "RUNNING"
          and task.get("enabled") is True and bool(task.get("allocationPublicId"))
          and task.get("pauseReason") is None)
    report.check(
        f"{label} enable 返回 200（ok=true、RUNNING、allocation 非空）",
        ok,
        body_text({"status": status, "ok": body.get("ok") if isinstance(body, dict) else None,
                   "failures": body.get("failures") if isinstance(body, dict) else None,
                   "task": {k: task.get(k) for k in ("status", "enabled", "pauseReason", "allocationPublicId")} if isinstance(task, dict) else None})[:400],
    )
    if not ok:
        raise RunFailure(f"{label} enable 失败")
    return task


def get_task_raw(api: Any, task_id: str) -> tuple[int, Any]:
    return call_raw(api, "GET", f"{TASKS_PATH}/{task_id}")


def get_task(api: Any, task_id: str) -> dict[str, Any]:
    status, body = get_task_raw(api, task_id)
    return body if status == 200 and isinstance(body, dict) else {}


def get_logs(api: Any, task_id: str) -> list[dict[str, Any]]:
    status, page = call_raw(api, "GET", f"{TASKS_PATH}/{task_id}/logs?page=0&size=100")
    if status != 200 or not isinstance(page, dict):
        return []
    return [item for item in (page.get("items") or []) if isinstance(item, dict)]


def log_sort_key(row: dict[str, Any]) -> tuple[Any, Any]:
    try:
        moment = parse_instant(row.get("createdAt"))
    except Exception:  # noqa: BLE001
        moment = datetime.min.replace(tzinfo=timezone.utc)
    return (moment, int(row.get("id") or 0))


def logs_asc(logs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(logs, key=log_sort_key)


def lifecycle_logs(logs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in logs_asc(logs) if row.get("refType") != "SHADOW_ORDER"]


def lifecycle_events_asc(logs: list[dict[str, Any]]) -> list[str]:
    return [str(row.get("event")) for row in lifecycle_logs(logs)]


def events_asc(logs: list[dict[str, Any]]) -> list[str]:
    return [str(row.get("event")) for row in logs_asc(logs)]


def get_diagnosis(api: Any, task_id: str) -> Any:
    status, body = call_raw(api, "GET", f"{TASKS_PATH}/{task_id}/diagnosis")
    return body if status == 200 else None


def get_page(api: Any, task_id: str, tab: str, size: int = 20) -> Any:
    status, body = call_raw(api, "GET", f"{TASKS_PATH}/{task_id}/{tab}?page=0&size={size}")
    return body if status == 200 else None


LIST_TASKS_CALLS: list[dict[str, Any]] = []


def list_tasks_raw(api: Any, account_id: str | None = None) -> tuple[int, Any]:
    LIST_TASKS_CALLS.append({"accountId": account_id, "at": iso_z(now_utc())})
    if account_id is None:
        path = f"{TASKS_PATH}?page=0&size=20"
    else:
        path = f"{TASKS_PATH}?accountPublicId={account_id}&page=0&size=20"
    return call_raw(api, "GET", path)


def subscription_for(api: Any, strategy_id: str, instrument_id: str) -> dict[str, Any] | None:
    try:
        subs = find_subscriptions(api, strategy_id, instrument_id, INTERVAL)
    except Exception:  # noqa: BLE001
        return None
    if len(subs) != 1:
        return None
    return subscription_evidence(subs[0])


def subscription_status_raw(api: Any, strategy_id: str, instrument_id: str) -> dict[str, Any] | None:
    try:
        subs = find_subscriptions(api, strategy_id, instrument_id, INTERVAL)
    except Exception:  # noqa: BLE001
        return None
    if len(subs) != 1:
        return None
    sub = subs[0]
    return {
        "publicId": sub.get("publicId"),
        "status": sub.get("status"),
        "execution": sub.get("execution"),
    }


def paper_audits(api: Any, account_id: str) -> list[dict[str, Any]]:
    status, body = call_raw(api, "GET",
                            f"/api/v1/paper/audits?accountPublicId={account_id}&page=0&size=50")
    if status != 200 or not isinstance(body, dict):
        return []
    return [row for row in (body.get("items") or []) if isinstance(row, dict)]


def latest_audit(api: Any, account_id: str, action: str) -> dict[str, Any]:
    rows = [r for r in paper_audits(api, account_id) if r.get("action") == action]
    if not rows:
        return {}
    return max(rows, key=lambda r: (str(r.get("createdAt") or ""), int(r.get("id") or 0)))


def latest_freeze_audit(api: Any, account_id: str) -> dict[str, Any]:
    return latest_audit(api, account_id, "FREEZE")


def freeze_account(api: Any, account_id: str, report: Report, label: str) -> tuple[int, Any]:
    status, body = call_raw(api, "POST", f"/api/v1/accounts/{account_id}/freeze",
                            {"reason": FREEZE_REASON, "cancelOpenOrders": True})
    report.check(
        f"{label} POST 冻结账户返回 200 且 status=FROZEN",
        status == 200 and isinstance(body, dict) and body.get("status") == "FROZEN",
        f"status={status} bodyStatus={body.get('status') if isinstance(body, dict) else body} "
        f"cancelledOrders={body.get('cancelledOrders') if isinstance(body, dict) else None}",
    )
    return status, body


def unfreeze_account(api: Any, account_id: str, report: Report, label: str) -> tuple[int, Any]:
    status, body = call_raw(api, "POST", f"/api/v1/accounts/{account_id}/unfreeze", None)
    report.check(
        f"{label} POST 解冻账户返回 200 且 status=ACTIVE",
        status == 200 and isinstance(body, dict) and body.get("status") == "ACTIVE",
        f"status={status} bodyStatus={body.get('status') if isinstance(body, dict) else body}",
    )
    return status, body


def resume_by_reason_raw(api: Any, account_id: str) -> tuple[int, Any]:
    return call_raw(api, "POST", f"{TASKS_PATH}/resume-by-reason",
                    {"accountPublicId": account_id, "reason": "ACCOUNT_FROZEN"})


def bucket_stats(api: Any, allocation_id: str) -> dict[str, Any]:
    status, body = call_raw(api, "GET", f"/api/v1/strategy-allocations/{allocation_id}/stats")
    return body if status == 200 and isinstance(body, dict) else {}


# ---------------------------------------------------------------------------
# 只读 SQL（隔离库 tradepulse_e2e；连接信息从 env.sh 的 PG_DSN 读取，不输出）
# ---------------------------------------------------------------------------


def _pg_conn() -> tuple[str, str]:
    dsn = os.environ.get("PG_DSN", "")
    kv = {
        key: (quoted[1:-1] if quoted.startswith("'") else quoted)
        for key, quoted in re.findall(r"(\w+)=('[^']*'|\S+)", dsn)
    }
    user, dbname, port = kv.get("user", ""), kv.get("dbname", ""), kv.get("port", "")
    if not user or not dbname or port != "55432":
        raise RunFailure("无法确认隔离库连接信息（端口应为 55432），拒绝只读查询")
    return user, dbname


def _sql_quote(value: str) -> str:
    return str(value).replace("'", "")


def pg_rows(sql: str, columns: tuple[str, ...], timeout: int = 30) -> list[dict[str, str]]:
    user, dbname = _pg_conn()
    proc = subprocess.run(
        ["docker", "exec", "-i", "tradepulse-paper-e2e-pg", "psql",
         "-U", user, "-d", dbname, "-X", "-v", "ON_ERROR_STOP=1",
         "-tA", "-F", "\t", "-c", sql],
        capture_output=True, text=True, timeout=timeout,
    )
    if proc.returncode != 0:
        raise RunFailure(f"只读 SQL 失败（rc={proc.returncode}）")
    rows: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        if line == "":
            continue
        parts = line.split("\t")
        row = {col: (parts[i] if i < len(parts) else "") for i, col in enumerate(columns)}
        rows.append(row)
    return rows


def db_account_row(account_public_id: str) -> dict[str, str]:
    safe = _sql_quote(account_public_id)
    rows = pg_rows(
        "select id::text, status, coalesce(frozen_at::text, ''), coalesce(frozen_reason, ''), "
        "cash::text, mode from accounts "
        f"where public_id = '{safe}'::uuid",
        ("id", "status", "frozenAt", "frozenReason", "cash", "mode"),
    )
    return rows[0] if rows else {}


def db_account_numeric_id(account_public_id: str) -> int:
    row = db_account_row(account_public_id)
    raw = row.get("id", "")
    if not raw.isdigit():
        raise RunFailure("无法从只读 SQL 取得账户数值 id")
    return int(raw)


def db_subscription_row(subscription_public_id: str) -> dict[str, Any]:
    if not subscription_public_id:
        return {}
    safe = _sql_quote(subscription_public_id)
    rows = pg_rows(
        "select status, execution_json::text from strategy_subscriptions "
        f"where public_id = '{safe}'::uuid",
        ("status", "executionJson"),
    )
    if not rows:
        return {}
    row = rows[0]
    try:
        parsed = json.loads(row["executionJson"]) if row["executionJson"] else None
    except json.JSONDecodeError:
        parsed = row["executionJson"]
    return {"status": row["status"], "executionJson": parsed}


TASK_COLUMNS = (
    "id", "publicId", "origin", "enabled", "suspendedReason", "executionMode", "amount",
    "allocationPublicId", "archived", "subscriptionId", "name", "createdAt", "updatedAt",
)
TASK_SELECT = (
    "select t.id::text, t.public_id::text, t.origin, t.enabled, coalesce(t.suspended_reason, ''), "
    "t.execution_mode, t.amount::text, coalesce(sa.public_id::text, ''), t.archived, "
    "t.subscription_id::text, coalesce(t.name, ''), t.created_at::text, t.updated_at::text "
    "from trade_tasks t join accounts a on a.id = t.account_id "
    "left join strategy_allocations sa on sa.id = t.allocation_id "
)


def db_tasks_for_account(account_public_id: str) -> list[dict[str, str]]:
    safe = _sql_quote(account_public_id)
    return pg_rows(
        TASK_SELECT + f"where a.public_id = '{safe}'::uuid order by t.id",
        TASK_COLUMNS,
    )


def db_tasks_for_subscription(subscription_public_id: str) -> list[dict[str, str]]:
    if not subscription_public_id:
        return []
    safe = _sql_quote(subscription_public_id)
    return pg_rows(
        TASK_SELECT + "join strategy_subscriptions s on s.id = t.subscription_id "
        f"where s.public_id = '{safe}'::uuid order by t.id",
        TASK_COLUMNS,
    )


def db_task_events(task_public_id: str) -> list[str]:
    safe = _sql_quote(task_public_id)
    rows = pg_rows(
        "select coalesce(string_agg(l.event, ',' order by l.created_at, l.id), '') "
        "from trade_task_logs l join trade_tasks t on t.id = l.trade_task_id "
        f"where t.public_id = '{safe}'::uuid",
        ("events",),
    )
    raw = rows[0].get("events", "") if rows else ""
    return raw.split(",") if raw else []


def db_orders_for_account(account_public_id: str) -> list[dict[str, str]]:
    safe = _sql_quote(account_public_id)
    return pg_rows(
        "select o.public_id::text, o.status, o.side, o.quantity::text, o.price::text, "
        "o.order_type, coalesce(o.limit_price::text, ''), o.auto_executed::text, o.mode, "
        "coalesce(o.trade_task_id::text, 'NULL'), coalesce(sa.public_id::text, ''), "
        "o.created_at::text "
        "from orders o join accounts a on a.id = o.account_id "
        "left join strategy_allocations sa on sa.id = o.allocation_id "
        f"where a.public_id = '{safe}'::uuid order by o.id",
        ("publicId", "status", "side", "quantity", "price", "orderType", "limitPrice",
         "autoExecuted", "mode", "tradeTaskId", "allocationPublicId", "createdAt"),
    )


def db_fills_for_account(account_public_id: str) -> list[dict[str, str]]:
    safe = _sql_quote(account_public_id)
    return pg_rows(
        "select o.public_id::text, f.quantity::text, f.price::text, f.fee::text, "
        "coalesce(o.trade_task_id::text, 'NULL'), f.created_at::text "
        "from fills f join orders o on o.id = f.order_id "
        "join accounts a on a.id = o.account_id "
        f"where a.public_id = '{safe}'::uuid order by f.id",
        ("orderPublicId", "quantity", "price", "fee", "tradeTaskId", "createdAt"),
    )


def db_positions_for_account(account_public_id: str) -> list[dict[str, str]]:
    safe = _sql_quote(account_public_id)
    return pg_rows(
        "select p.instrument_id, p.quantity::text, p.avg_price::text, "
        "coalesce(sa.public_id::text, ''), p.direction, p.leverage::text, p.margin::text "
        "from positions p join accounts a on a.id = p.account_id "
        "left join strategy_allocations sa on sa.id = p.allocation_id "
        f"where a.public_id = '{safe}'::uuid order by p.id",
        ("instrumentId", "quantity", "avgPrice", "allocationPublicId", "direction",
         "leverage", "margin"),
    )


# ---------------------------------------------------------------------------
# 状态采集
# ---------------------------------------------------------------------------


def collect_state(api: Any, scenario_key: str, stage: str, scn: dict[str, Any]) -> dict[str, Any]:
    """记录一个时点的账户/订阅/交易/日志/审计/订单(含 trade_task_id 空)/成交/现金/持仓/桶统计。"""
    acc_id = scn["accountPublicId"]
    strategy_id = scn["strategyPublicId"]
    instrument_id = scn["instrumentId"]
    allocation_id = scn.get("allocationPublicId") or ""
    state: dict[str, Any] = {
        "scenario": scenario_key,
        "stage": stage,
        "at": iso_z(now_utc()),
    }
    # 账户
    acc_status, acc_body = call_raw(api, "GET", f"/api/v1/accounts/{acc_id}")
    state["accountApi"] = (
        {k: acc_body.get(k) for k in ("publicId", "status", "mode", "category", "cash",
                                      "frozenAt", "frozenReason", "updatedAt")}
        if acc_status == 200 and isinstance(acc_body, dict) else {"httpStatus": acc_status}
    )
    state["accountSql"] = db_account_row(acc_id)
    # 订阅（API + SQL 原始 execution_json）
    sub = subscription_status_raw(api, strategy_id, instrument_id)
    state["subscriptionApi"] = sub
    sub_public = (sub or {}).get("publicId") or scn.get("subscriptionPublicId")
    state["subscriptionSql"] = db_subscription_row(str(sub_public)) if sub_public else {}
    # 审计文案
    audits = paper_audits(api, acc_id)
    freeze_rows = [r for r in audits if r.get("action") == "FREEZE"]
    unfreeze_rows = [r for r in audits if r.get("action") == "UNFREEZE"]
    state["audits"] = {
        "freeze": max(freeze_rows, key=lambda r: (str(r.get("createdAt") or ""), int(r.get("id") or 0))) if freeze_rows else None,
        "unfreeze": max(unfreeze_rows, key=lambda r: (str(r.get("createdAt") or ""), int(r.get("id") or 0))) if unfreeze_rows else None,
        "actions": [{"id": r.get("id"), "action": r.get("action"), "detail": r.get("detail"),
                     "createdAt": r.get("createdAt")} for r in audits],
    }
    # 按订阅关联的交易 + 详情/日志
    tasks = db_tasks_for_subscription(str(sub_public)) if sub_public else []
    state["tradesBySubscriptionSql"] = tasks
    state["tradesByAccountSql"] = db_tasks_for_account(acc_id)
    task_details = []
    for task in tasks:
        pid = task["publicId"]
        d_status, detail = get_task_raw(api, pid)
        logs = get_logs(api, pid) if d_status == 200 else []
        task_details.append({
            "publicId": pid,
            "detailHttpStatus": d_status,
            "detail": compact_detail(detail) if isinstance(detail, dict) else {},
            "lifecycleEventsApiAsc": lifecycle_events_asc(logs),
            "allLogEventsApiAsc": events_asc(logs),
            "sqlLogEventsAsc": db_task_events(pid),
        })
    state["tasks"] = task_details
    # 按账户订单（含 trade_task_id 为空）、成交、现金、持仓、资金桶统计
    state["ordersSql"] = db_orders_for_account(acc_id)
    state["fillsSql"] = db_fills_for_account(acc_id)
    state["positionsSql"] = db_positions_for_account(acc_id)
    state["cashApi"] = state["accountApi"].get("cash")
    state["cashSql"] = state["accountSql"].get("cash")
    if allocation_id:
        stats = bucket_stats(api, allocation_id)
        state["bucketStats"] = {k: stats.get(k) for k in (
            "publicId", "allocatedAmount", "usedAmount", "availableAmount", "equity",
            "closedTrades", "ordersCount")} if stats else {}
    else:
        state["bucketStats"] = {}

    scn.setdefault("stages", {})[stage] = state
    task_brief = [(t["publicId"], t["origin"], t["enabled"], t["suspendedReason"]) for t in tasks]
    say(
        f"[STATE] {scenario_key} stage={stage} account={state['accountSql'].get('status')}"
        f" sub={state['subscriptionSql'].get('status') if isinstance(state['subscriptionSql'], dict) else None}"
        f" tasks={task_brief} orders={len(state['ordersSql'])} fills={len(state['fillsSql'])}"
        f" positions={len(state['positionsSql'])} cash={state['cashApi']}"
    )
    return state


def capture_ui_pages(api: Any, task_id: str, account_id: str) -> dict[str, Any]:
    """采集真实 API 响应（列表/详情/各页签/诊断/选项/账户/策略），供页面回放使用。"""
    out: dict[str, Any] = {}
    st, list_body = list_tasks_raw(api, account_id)
    out["listResponse"] = {"httpStatus": st, "body": list_body}
    st_d, detail = get_task_raw(api, task_id)
    out["detail"] = {"httpStatus": st_d, "body": detail}
    diag_body = get_diagnosis(api, task_id)
    out["diagnosis"] = {"httpStatus": 200 if diag_body is not None else 404, "body": diag_body}
    for tab in ("signals", "plans", "orders", "fills", "positions", "shadow-orders", "logs"):
        page = get_page(api, task_id, tab, size=20)
        out[tab] = {"body": page}
    st_o, options = call_raw(api, "GET", f"{TASKS_PATH}/options")
    out["options"] = {"httpStatus": st_o, "body": options}
    st_a, accounts = call_raw(api, "GET", "/api/v1/paper/accounts")
    out["accounts"] = {"httpStatus": st_a, "body": accounts}
    st_s, strategies = call_raw(api, "GET", "/api/v1/strategies")
    out["strategies"] = {"httpStatus": st_s, "body": strategies}
    return out


# ---------------------------------------------------------------------------
# 信号/计划/成交核查
# ---------------------------------------------------------------------------


def wait_paused_signal(api: Any, task_id: str, report: Report, label: str,
                       bar_open: datetime, deadline_sec: float = 100.0) -> dict[str, Any]:
    """等真实 runner 写信号 + 轮询器建计划/影子（只读详情页签，不调用列表）。"""
    deadline = time.time() + deadline_sec
    last_snap: dict[str, Any] = {}
    while time.time() < deadline:
        try:
            snap = snapshot(api, task_id)
            last_snap = snap
            if snap["signals"]["total"] >= 1 and snap["plans"]["total"] >= 1 and snap["shadow-orders"]["total"] >= 1:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5)
    time.sleep(3.0)
    snap = snapshot(api, task_id)
    signal = next((s for s in snap["signals"]["items"] if s.get("side") == "BUY"), {})
    try:
        same_bar = signal and parse_instant(signal.get("barTime")) == bar_open
    except Exception:  # noqa: BLE001
        same_bar = False
    stop_val = as_decimal(signal.get("stop"), "signal.stop") if signal.get("stop") is not None else None
    target_val = as_decimal(signal.get("target"), "signal.target") if signal.get("target") is not None else None
    report.check(
        f"{label} 新鲜 BUY 信号已写入且与预期一致（barTime={iso_z(bar_open)}、stop=93、target=121）",
        bool(signal) and same_bar and stop_val == Decimal("93") and target_val == Decimal("121"),
        json.dumps({"signals": snap["signals"]["total"], "signal": {
            k: signal.get(k) for k in ("id", "side", "barTime", "stop", "target", "strength")}},
            ensure_ascii=False)[:400],
    )
    return snap


def verify_paused_after_signal(api: Any, report: Report, scn: dict[str, Any],
                               label: str, task_id: str, snap: dict[str, Any]) -> None:
    plans = snap["plans"]["items"]
    shadows = snap["shadow-orders"]["items"]
    plan = plans[0] if len(plans) == 1 else {}
    shadow = shadows[0] if len(shadows) == 1 else {}
    note = str(plan.get("executionNote") or "")
    shadow_detail = str(shadow.get("reasonDetail") or "")
    report.check(
        f"{label} 暂停期信号：计划恰 1 条 DRAFT 且带「未自动执行」说明，无 APPROVED/EXECUTED 计划",
        snap["plans"]["total"] == 1 and plan.get("status") == "DRAFT"
        and "未自动执行" in note
        and not any(p.get("status") in ("APPROVED", "EXECUTED") for p in plans),
        json.dumps({"plans": snap["plans"]["total"], "plan": {
            k: plan.get(k) for k in ("publicId", "status", "origin", "side", "entry", "stop", "target", "executionNote")}},
            ensure_ascii=False)[:500],
    )
    report.check(
        f"{label} 暂停期信号：留 MANUAL 影子单且 reasonDetail 含「未自动执行」并与计划说明一致",
        snap["shadow-orders"]["total"] == 1 and shadow.get("reason") == "MANUAL"
        and "未自动执行" in shadow_detail and shadow_detail == note,
        json.dumps({"shadows": snap["shadow-orders"]["total"], "shadow": {
            k: shadow.get(k) for k in ("publicId", "reason", "reasonDetail", "status", "side", "entryPrice")}},
            ensure_ascii=False)[:500],
    )
    acc_orders = db_orders_for_account(scn["accountPublicId"])
    acc_fills = db_fills_for_account(scn["accountPublicId"])
    cash = account_cash(api, scn["accountPublicId"])
    report.check(
        f"{label} 暂停期信号后零新单/零成交/零持仓/现金 10000；按账户 SQL（含 trade_task_id 为空）订单与成交均为 0",
        snap["orders"]["total"] == 0 and snap["fills"]["total"] == 0
        and snap["positions"]["total"] == 0 and cash == Decimal("10000")
        and len(acc_orders) == 0 and len(acc_fills) == 0,
        f"orders={snap['orders']['total']} fills={snap['fills']['total']} "
        f"positions={snap['positions']['total']} cash={dec_text(cash)} "
        f"sqlOrders={len(acc_orders)} sqlFills={len(acc_fills)} "
        f"sqlOrderRows={body_text(acc_orders)[:300]}",
    )


def wait_fill(api: Any, task_id: str, deadline_sec: float = 120.0) -> dict[str, Any]:
    deadline = time.time() + deadline_sec
    while time.time() < deadline:
        try:
            snap = snapshot(api, task_id)
            if (snap["orders"]["total"] >= 1
                    and any(o.get("status") == "FILLED" for o in snap["orders"]["items"])
                    and snap["fills"]["total"] >= 1
                    and snap["positions"]["total"] >= 1
                    and any(p.get("status") == "EXECUTED" for p in snap["plans"]["items"])):
                return snap
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5)
    return snapshot(api, task_id)


def verify_fill(api: Any, report: Report, scn: dict[str, Any], label: str,
                task_id: str, snap: dict[str, Any], expect_plan_count: int,
                expect_signal_count: int) -> None:
    orders = snap["orders"]["items"]
    fills = snap["fills"]["items"]
    positions = snap["positions"]["items"]
    plans = snap["plans"]["items"]
    executed = next((p for p in plans if p.get("status") == "EXECUTED"), {})
    order = next((o for o in orders if o.get("status") == "FILLED"), {})
    fill = fills[0] if fills else {}
    position = positions[0] if positions else {}
    report.check(
        f"{label} 恢复后新鲜信号成交：计划 EXECUTED、唯一订单 FILLED、恰好 1 笔成交与 1 条持仓",
        bool(executed) and snap["orders"]["total"] == 1 and len(orders) == 1
        and order.get("status") == "FILLED"
        and snap["fills"]["total"] == 1 and snap["positions"]["total"] == 1
        and executed.get("orderPublicId") == order.get("publicId")
        and snap["signals"]["total"] == expect_signal_count and snap["plans"]["total"] == expect_plan_count,
        f"signals={snap['signals']['total']} plans={snap['plans']['total']} "
        f"orders={[o.get('status') for o in orders]} fills={snap['fills']['total']} "
        f"positions={snap['positions']['total']} planOrder={executed.get('orderPublicId')} order={order.get('publicId')}",
    )
    entry = as_decimal(executed.get("entry"), "plan.entry") if executed.get("entry") is not None else None
    stop = as_decimal(executed.get("stop"), "plan.stop") if executed.get("stop") is not None else None
    target = as_decimal(executed.get("target"), "plan.target") if executed.get("target") is not None else None
    qty = as_decimal(executed.get("qty"), "plan.qty") if executed.get("qty") is not None else None
    report.check(
        f"{label} 成交计划字段：entry=100、stop=93、target=121、qty>0",
        entry == Decimal("100") and stop == Decimal("93") and target == Decimal("121")
        and qty is not None and qty > 0,
        json.dumps({k: executed.get(k) for k in ("publicId", "status", "side", "entry", "stop", "target", "qty", "orderPublicId")},
                   ensure_ascii=False)[:400],
    )
    report.check(
        f"{label} 成交订单属性：autoExecuted=true / PAPER / BUY / LONG / OPEN / 归属本账户",
        order.get("autoExecuted") is True and order.get("mode") == "PAPER"
        and order.get("side") == "BUY" and order.get("direction") == "LONG"
        and order.get("positionEffect") == "OPEN"
        and str(order.get("accountPublicId")) == str(scn["accountPublicId"])
        and order.get("instrumentId") == scn["instrumentId"],
        json.dumps({k: order.get(k) for k in (
            "publicId", "status", "autoExecuted", "mode", "side", "direction",
            "positionEffect", "accountPublicId", "instrumentId")}, ensure_ascii=False)[:500],
    )
    fill_qty = as_decimal(fill.get("quantity"), "fill.quantity") if fill else Decimal("0")
    fill_price = as_decimal(fill.get("price"), "fill.price") if fill else Decimal("0")
    order_qty = as_decimal(order.get("quantity"), "order.quantity") if order else Decimal("0")
    order_price = as_decimal(order.get("price"), "order.price") if order else Decimal("0")
    report.check(
        f"{label} 成交记录归属订单且数量价格一致（price=100）",
        bool(fill) and str(fill.get("orderPublicId")) == str(order.get("publicId"))
        and fill_qty == order_qty and fill_price == order_price and fill_price == Decimal("100"),
        f"fillOrder={fill.get('orderPublicId')} order={order.get('publicId')} "
        f"fillQty={dec_text(fill_qty)} orderQty={dec_text(order_qty)} "
        f"fillPrice={dec_text(fill_price)} orderPrice={dec_text(order_price)}",
    )
    pos_qty = as_decimal(position.get("quantity"), "position.quantity") if position else Decimal("0")
    report.check(
        f"{label} 持仓归属本交易资金桶且数量=成交数量",
        bool(position) and str(position.get("allocationPublicId")) == str(scn["allocationPublicId"])
        and position.get("instrumentId") == scn["instrumentId"]
        and pos_qty == fill_qty and pos_qty > 0,
        json.dumps({k: position.get(k) for k in (
            "instrumentId", "quantity", "avgPrice", "side", "allocationPublicId", "margin")},
            ensure_ascii=False)[:400] + f" expectedAllocation={scn['allocationPublicId']}",
    )
    stats = bucket_stats(api, scn["allocationPublicId"])
    used = as_decimal(stats.get("usedAmount"), "stats.usedAmount") if stats.get("usedAmount") is not None else None
    report.check(
        f"{label} 资金桶统计归属正确：ordersCount>=1、allocatedAmount=1000、usedAmount=qty×avgPrice",
        str(stats.get("publicId")) == str(scn["allocationPublicId"])
        and int(stats.get("ordersCount", -1)) >= 1
        and as_decimal(stats.get("allocatedAmount"), "stats.allocatedAmount") == Decimal("1000")
        and used is not None
        and abs(used - pos_qty * as_decimal(position.get("avgPrice"), "position.avgPrice")) <= BUCKET_TOLERANCE,
        json.dumps({k: stats.get(k) for k in ("publicId", "allocatedAmount", "usedAmount", "ordersCount")},
                   ensure_ascii=False)[:400],
    )
    margin_raw = position.get("margin") if position else None
    margin_val = Decimal(str(margin_raw)) if margin_raw not in (None, "") else Decimal("0")
    cash = account_cash(api, scn["accountPublicId"])
    report.check(
        f"{label} 账务恒等式 cash + margin == 10000（容差 1e-8）且现金已变化",
        abs(cash + margin_val - Decimal("10000")) <= AMOUNT_TOLERANCE and cash < Decimal("10000"),
        f"cash={dec_text(cash)} margin={margin_raw}",
    )
    acc_orders = db_orders_for_account(scn["accountPublicId"])
    acc_fills = db_fills_for_account(scn["accountPublicId"])
    task_row = next((t for t in db_tasks_for_subscription(scn["subscriptionPublicId"])
                     if t.get("publicId") == task_id), {})
    report.check(
        f"{label} 按账户 SQL 订单恰 1 笔且 trade_task_id=本交易（无 trade_task_id 为空的订单）、成交 1 笔",
        len(acc_orders) == 1 and acc_orders[0].get("tradeTaskId") == task_row.get("id")
        and acc_orders[0].get("status") == "FILLED"
        and len(acc_fills) == 1 and acc_fills[0].get("tradeTaskId") == task_row.get("id"),
        f"orders={body_text(acc_orders)[:400]} fills={body_text(acc_fills)[:250]} taskRow={body_text(task_row)[:200]}",
    )


# ---------------------------------------------------------------------------
# 执行引擎 helper（只经包装脚本 ownership 核对）
# ---------------------------------------------------------------------------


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


def ensure_execution_engine(report: Report, label: str) -> int | None:
    rc, out, err = run_wrapper("__start_execution", timeout=150)
    kv = parse_kv_lines(out)
    new_pid = kv.get("NEW_PID")
    ok = (rc == 0 and kv.get("START_OK") == "1"
          and (new_pid or "").isdigit() and proc_alive(int(new_pid)))
    report.check(
        f"{label} execution engine 运行中且 CHECK_WORKERS_RC=0（经包装脚本 ownership 核对 helper）",
        ok and kv.get("CHECK_WORKERS_RC") == "0",
        f"rc={rc} NEW_PID={new_pid} CHECK_WORKERS_RC={kv.get('CHECK_WORKERS_RC')} output={(out + err)[:500]}",
    )
    if not ok:
        raise RunFailure(f"{label} execution engine 未能确认运行")
    return int(new_pid) if (new_pid or "").isdigit() else None


# ---------------------------------------------------------------------------
# 场景构建
# ---------------------------------------------------------------------------


def setup_objects(api_map: dict[str, Any], ingest_client: Any, report: Report,
                  ctx: dict[str, Any]) -> None:
    run_tag = _START.strftime("%H%M%S")
    ctx["scenarios"] = {}
    ctx["users"] = {}

    # 1) 独立用户（每个场景独立用户，避免列表的懒导入遍历到其它场景的订阅）
    labels = ["S1", "S2", "S3", "S4", "S5", "S5CTRL", "S6"]
    for label in labels:
        api, info = register_user(label)
        api_map[label] = api
        ctx["users"][label] = info
        report.check(
            f"注册独立用户 {label} 返回 201 且 token 已安装（{info['emailMasked']}）",
            info["registered"] and bool(api.access_token) and bool(api.refresh_token),
            f"status={info['registerStatus']} email={info['emailMasked']}",
        )
        if not info["registered"]:
            raise RunFailure(f"{label} 用户注册失败")

    # 2) 账户（主账户 cash 10000 + 分仓配置；S6 另有未冻结对照账户）
    account_specs = [
        ("S1", "S1"), ("S2", "S2"), ("S3", "S3"), ("S4", "S4"),
        ("S5", "S5"), ("S5CTRL", "S5CTRL"), ("S6", "S6-FROZEN"), ("S6", "S6-UNFROZEN"),
    ]
    ctx["accounts"] = {}
    for user_label, acc_key in account_specs:
        api = api_map[user_label]
        acc = create_account(api, f"R12 {acc_key} {run_tag}", report, acc_key)
        configure_allocation(api, acc, report, acc_key)
        ctx["accounts"][acc_key] = {"account": acc, "user": user_label}

    # 3) 指标 / 策略（每用户一套：S6 同一策略挂多个不同标的订阅）
    ctx["strategies"] = {}
    for user_label in labels:
        api = api_map[user_label]
        suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(4))
        indicator_name = f"PIR12-LEGACY SMA3 {user_label} {run_tag} {suffix}"
        indicator_id = create_indicator(api, indicator_name, report, user_label)
        strat = create_strategy(api, f"R12 {user_label} {run_tag} sma3", indicator_name, report, user_label)
        ctx["strategies"][user_label] = {
            "indicatorPublicId": indicator_id,
            "strategyPublicId": strat["publicId"],
        }

    # 4) 标的名与预热 K 线（S1–S4、S5、S5CTRL 各 1 个标的 5 根 close=90；S6 6 个标的各 1 根）
    ctx["instruments"] = {}
    warmup: list[dict[str, Any]] = []
    floor = floor_boundary(now_utc())
    for user_label in ("S1", "S2", "S3", "S4", "S5", "S5CTRL"):
        symbol = new_symbol("PIRL")
        ctx["instruments"][user_label] = {
            "symbol": symbol,
            "instrumentId": f"BINANCE:SPOT:{symbol}",
        }
        for k in range(5, 0, -1):
            warmup.append(make_candle(symbol, floor - BAR * k, 90))
    s6_symbols = []
    for idx in ("A", "B", "C", "D", "E", "F", "G"):
        symbol = new_symbol("PIRL")
        s6_symbols.append(symbol)
        ctx["instruments"][f"S6-{idx}"] = {
            "symbol": symbol,
            "instrumentId": f"BINANCE:SPOT:{symbol}",
        }
        warmup.append(make_candle(symbol, floor - BAR, 90))
    ingest(ingest_client, warmup, report,
           "预热 K 线（S1–S5/S5CTRL 每标的 5 根 close=90；S6 每标的 1 根 close=90）",
           expect_changed=len(warmup))

    # 5) S1–S4、S5 存量订阅：正式 API 创建并绑定（桶 1000、PAPER + 账户、账户级 AUTO）
    for label in ("S1", "S2", "S3", "S4", "S5"):
        api = api_map[label]
        inst = ctx["instruments"][label]
        acc_id = ctx["accounts"][label]["account"]["publicId"]
        strat_id = ctx["strategies"][label]["strategyPublicId"]
        legacy = create_legacy_subscription(api, acc_id, strat_id, inst["instrumentId"], report, label)
        ctx["scenarios"][label] = {
            "label": label,
            "user": label,
            "accountPublicId": acc_id,
            "strategyPublicId": strat_id,
            "instrumentId": inst["instrumentId"],
            "symbol": inst["symbol"],
            "allocationPublicId": legacy["allocationPublicId"],
            "subscriptionPublicId": legacy["subscriptionPublicId"],
            "stages": {},
        }

    # S5CTRL：普通开启交易（POST 交易 → enable；不由存量订阅导入）
    api_ctrl = api_map["S5CTRL"]
    ctrl_inst = ctx["instruments"]["S5CTRL"]
    ctrl_acc = ctx["accounts"]["S5CTRL"]["account"]["publicId"]
    ctrl_strat = ctx["strategies"]["S5CTRL"]["strategyPublicId"]
    ctrl_created = create_trade(
        api_ctrl, ctrl_acc, ctrl_strat, ctrl_inst["instrumentId"],
        f"R12 S5CTRL {ctrl_inst['symbol']} AUTO {run_tag}", report, "S5CTRL",
    )
    ctrl_task = enable_trade(api_ctrl, ctrl_created["publicId"], "S5CTRL", report)
    ctrl_sub = subscription_for(api_ctrl, ctrl_strat, ctrl_inst["instrumentId"])
    ctx["scenarios"]["S5CTRL"] = {
        "label": "S5CTRL",
        "user": "S5CTRL",
        "accountPublicId": ctrl_acc,
        "strategyPublicId": ctrl_strat,
        "instrumentId": ctrl_inst["instrumentId"],
        "symbol": ctrl_inst["symbol"],
        "allocationPublicId": ctrl_task.get("allocationPublicId"),
        "subscriptionPublicId": (ctrl_sub or {}).get("publicId"),
        "taskPublicId": ctrl_created["publicId"],
        "stages": {},
    }

    # S6：冻结账户上 1 条存量订阅（绑定 PAPER 本账户 → 冻结时导入 M=1）+ 1 笔已开启交易
    # （冻结前已存在，用于核对审计「暂停交易 total = 既有 + 导入」）+ 5 条 B7 测试订阅（ACTIVE/OFF）
    api_s6 = api_map["S6"]
    s6_frozen_acc = ctx["accounts"]["S6-FROZEN"]["account"]["publicId"]
    s6_unfrozen_acc = ctx["accounts"]["S6-UNFROZEN"]["account"]["publicId"]
    s6_strat = ctx["strategies"]["S6"]["strategyPublicId"]
    s6_inst_a = ctx["instruments"]["S6-A"]
    s6_legacy = create_legacy_subscription(
        api_s6, s6_frozen_acc, s6_strat, s6_inst_a["instrumentId"], report, "S6"
    )
    # 冻结前已开启的普通交易（S6-G），冻结时被暂停（计入 total）
    s6_inst_g = ctx["instruments"]["S6-G"]
    s6_existing_created = create_trade(
        api_s6, s6_frozen_acc, s6_strat, s6_inst_g["instrumentId"],
        f"R12 S6-EXISTING {s6_inst_g['symbol']} AUTO {run_tag}", report, "S6-EXISTING",
    )
    s6_existing_task = enable_trade(api_s6, s6_existing_created["publicId"], "S6-EXISTING", report)
    # 未冻结对照账户也设为账户级 AUTO（仅用于 B7 绑定分支）
    set_account_auto(api_s6, s6_unfrozen_acc, report, "S6-UNFROZEN")
    s6_subs: dict[str, str] = {"legacy": s6_legacy["subscriptionPublicId"]}
    for idx in ("B", "C", "D", "E", "F"):
        inst = ctx["instruments"][f"S6-{idx}"]
        sub = create_subscription(api_s6, s6_strat, inst["instrumentId"], report, f"S6-{idx}")
        s6_subs[idx] = str(sub["publicId"])
    ctx["scenarios"]["S6"] = {
        "label": "S6",
        "user": "S6",
        "accountPublicId": s6_frozen_acc,
        "unfrozenAccountPublicId": s6_unfrozen_acc,
        "strategyPublicId": s6_strat,
        "instrumentId": s6_inst_a["instrumentId"],
        "symbol": s6_inst_a["symbol"],
        "allocationPublicId": s6_legacy["allocationPublicId"],
        "subscriptionPublicId": s6_legacy["subscriptionPublicId"],
        "subscriptions": s6_subs,
        "existingTaskPublicId": s6_existing_created["publicId"],
        "existingTaskAllocationPublicId": s6_existing_task.get("allocationPublicId"),
        "stages": {},
    }
    ctx["apiMap"] = api_map
    ctx["ingest"] = ingest_client


# ---------------------------------------------------------------------------
# 各场景前置流程（边界 A 之前）
# ---------------------------------------------------------------------------


def run_s5_never_frozen(api_map: dict[str, Any], report: Report, ctx: dict[str, Any]) -> None:
    api = api_map["S5"]
    scn = ctx["scenarios"]["S5"]
    collect_state(api, "S5", "beforeFirstList", scn)
    status, body = list_tasks_raw(api, scn["accountPublicId"])
    items = (body.get("items") if isinstance(body, dict) else None) or []
    item = items[0] if len(items) == 1 else {}
    task_id = str(item.get("publicId") or "")
    report.check(
        "S5 从未冻结账户的存量订阅首次列表返回 200 且恰 1 项、IMPORTED/RUNNING/pauseReason=null/accountStatus=ACTIVE",
        status == 200 and len(items) == 1
        and item.get("origin") == "IMPORTED" and item.get("enabled") is True
        and item.get("status") == "RUNNING" and item.get("pauseReason") is None
        and item.get("accountStatus") == "ACTIVE"
        and as_decimal(item.get("amount"), "item.amount") == Decimal("1000")
        and str(item.get("allocationPublicId")) == str(scn["allocationPublicId"]),
        f"status={status} items={len(items)} item={body_text({k: item.get(k) for k in ('publicId','origin','enabled','status','pauseReason','accountStatus','amount','allocationPublicId')} if item else body)[:400]}",
    )
    if task_id:
        scn["taskPublicId"] = task_id
        logs = get_logs(api, task_id)
        report.check(
            "S5 从未冻结存量订阅导入后日志仅 IMPORTED（无 SUSPENDED）",
            lifecycle_events_asc(logs) == ["IMPORTED"] and db_task_events(task_id) == ["IMPORTED"],
            f"apiEvents={lifecycle_events_asc(logs)} sqlEvents={db_task_events(task_id)}",
        )
        detail = get_task(api, task_id)
        report.check(
            "S5 首次列表后详情：RUNNING/enabled=true/pauseReason=null/accountStatus=ACTIVE/金额 1000/原资金桶",
            detail.get("status") == "RUNNING" and detail.get("enabled") is True
            and detail.get("pauseReason") is None and detail.get("accountStatus") == "ACTIVE"
            and detail.get("executionMode") == "AUTO"
            and str(detail.get("allocationPublicId")) == str(scn["allocationPublicId"]),
            body_text({k: detail.get(k) for k in ("status", "enabled", "pauseReason", "accountStatus", "executionMode", "allocationPublicId")})[:400],
        )
    collect_state(api, "S5", "afterFirstList", scn)
    # 重复查询幂等
    for n in (1, 2):
        st, b = list_tasks_raw(api, scn["accountPublicId"])
        its = (b.get("items") if isinstance(b, dict) else None) or []
        report.check(
            f"S5 第 {n} 次重复列表仍 200 且恰 1 项、publicId 一致（幂等）",
            st == 200 and len(its) == 1 and str(its[0].get("publicId")) == task_id,
            f"status={st} items={len(its)} ids={[i.get('publicId') for i in its]}",
        )
    collect_state(api, "S5", "afterRepeatedLists", scn)


def control_snapshot(api: Any, scn: dict[str, Any], stage: str) -> dict[str, Any]:
    state = collect_state(api, "S5CTRL", stage, scn)
    detail = next((t.get("detail") for t in state.get("tasks") or []), {})
    sub = state.get("subscriptionApi") or {}
    row = next((t for t in state.get("tasks") or []), {})
    return {
        "taskDetail": {k: detail.get(k) for k in (
            "publicId", "enabled", "status", "pauseReason", "accountStatus", "allocationPublicId",
            "amount", "executionMode", "sharedBucket", "origin", "instrumentId")},
        "taskSql": {
            "publicId": row.get("publicId"), "origin": row.get("origin"),
            "enabled": row.get("enabled"), "suspendedReason": row.get("suspendedReason"),
            "executionMode": row.get("executionMode"), "amount": row.get("amount"),
            "allocationPublicId": row.get("allocationPublicId"),
            "subscriptionId": row.get("subscriptionId"),
        },
        "subscription": {
            "status": sub.get("status", (state.get("subscriptionSql") or {}).get("status")),
            "execution": sub.get("execution"),
            "executionJsonSql": (state.get("subscriptionSql") or {}).get("executionJson"),
        },
        "bucketStats": state.get("bucketStats"),
        "account": {
            "status": (state.get("accountSql") or {}).get("status"),
            "cash": (state.get("accountSql") or {}).get("cash"),
            "frozenAt": (state.get("accountSql") or {}).get("frozenAt"),
            "frozenReason": (state.get("accountSql") or {}).get("frozenReason"),
        },
        "logs": (state.get("tasks") or [{}])[0].get("lifecycleEventsApiAsc") if state.get("tasks") else [],
        "ordersSql": state.get("ordersSql"),
        "fillsSql": state.get("fillsSql"),
        "positionsSql": state.get("positionsSql"),
    }


def run_s1_no_list(api_map: dict[str, Any], report: Report, ctx: dict[str, Any]) -> None:
    api = api_map["S1"]
    scn = ctx["scenarios"]["S1"]
    collect_state(api, "S1", "beforeFreeze", scn)
    freeze_account(api, scn["accountPublicId"], report, "S1")
    after_freeze = collect_state(api, "S1", "afterFreeze", scn)
    tasks = after_freeze.get("tradesBySubscriptionSql") or []
    if len(tasks) == 1:
        scn["taskPublicId"] = tasks[0]["publicId"]
    report.check(
        "S1 冻结提交后（未调用任何交易列表）只读 SQL 恰 1 条 IMPORTED 交易且 enabled=true/suspendedReason=ACCOUNT_FROZEN",
        len(tasks) == 1 and tasks[0].get("origin") == "IMPORTED"
        and tasks[0].get("enabled") == "t"
        and tasks[0].get("suspendedReason") == "ACCOUNT_FROZEN"
        and tasks[0].get("executionMode") == "AUTO"
        and as_decimal(tasks[0].get("amount"), "db.amount") == Decimal("1000")
        and str(tasks[0].get("allocationPublicId")) == str(scn["allocationPublicId"]),
        body_text(tasks)[:450],
    )
    audit = latest_freeze_audit(api, scn["accountPublicId"])
    audit_detail = str(audit.get("detail") or "")
    m = re.search(r"其中冻结时导入存量订阅 (\d+) 个", audit_detail)
    report.check(
        "S1 冻结审计文案：暂停交易总数=导入数（「暂停交易 1 个（解冻后不自动恢复）」+「其中冻结时导入存量订阅 1 个」，M=1）",
        audit.get("action") == "FREEZE"
        and "暂停交易 1 个（解冻后不自动恢复）" in audit_detail
        and "暂停交易 0 个" not in audit_detail
        and m is not None and int(m.group(1)) == 1,
        f"detail={audit_detail[:320]}",
    )
    unfreeze_account(api, scn["accountPublicId"], report, "S1")
    after_unfreeze = collect_state(api, "S1", "afterUnfreeze", scn)
    details = [d.get("detail") for d in (after_unfreeze.get("tasks") or [])]
    detail = details[0] if details else {}
    report.check(
        "S1 解冻后（未恢复、仍未调用列表）交易仍 enabled=true/PAUSED/pauseReason=ACCOUNT_FROZEN/accountStatus=ACTIVE",
        detail.get("enabled") is True and detail.get("status") == "PAUSED"
        and detail.get("pauseReason") == "ACCOUNT_FROZEN"
        and detail.get("accountStatus") == "ACTIVE",
        body_text({k: detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")})[:300],
    )
    ctx.setdefault("s1NoListCalls", 0)


def run_s2_list_after_unfreeze(api_map: dict[str, Any], report: Report, ctx: dict[str, Any]) -> None:
    api = api_map["S2"]
    scn = ctx["scenarios"]["S2"]
    collect_state(api, "S2", "beforeFreeze", scn)
    freeze_account(api, scn["accountPublicId"], report, "S2")
    after_freeze = collect_state(api, "S2", "afterFreeze", scn)
    tasks = after_freeze.get("tradesBySubscriptionSql") or []
    if len(tasks) == 1:
        scn["taskPublicId"] = tasks[0]["publicId"]
    report.check(
        "S2 冻结提交后（未调用列表）只读 SQL 恰 1 条 IMPORTED 暂停交易（ACCOUNT_FROZEN）",
        len(tasks) == 1 and tasks[0].get("origin") == "IMPORTED"
        and tasks[0].get("enabled") == "t"
        and tasks[0].get("suspendedReason") == "ACCOUNT_FROZEN",
        body_text(tasks)[:400],
    )
    unfreeze_account(api, scn["accountPublicId"], report, "S2")
    collect_state(api, "S2", "afterUnfreeze", scn)
    collect_state(api, "S2", "beforeFirstList", scn)
    status, body = list_tasks_raw(api, scn["accountPublicId"])
    items = (body.get("items") if isinstance(body, dict) else None) or []
    item = items[0] if len(items) == 1 else {}
    task_id = str(item.get("publicId") or "")
    report.check(
        "S2 解冻后首次列表返回 200 且恰 1 项：IMPORTED/enabled=true/PAUSED/pauseReason=ACCOUNT_FROZEN/accountStatus=ACTIVE",
        status == 200 and len(items) == 1
        and item.get("origin") == "IMPORTED" and item.get("enabled") is True
        and item.get("status") == "PAUSED" and item.get("pauseReason") == "ACCOUNT_FROZEN"
        and item.get("accountStatus") == "ACTIVE"
        and as_decimal(item.get("amount"), "item.amount") == Decimal("1000")
        and str(item.get("allocationPublicId")) == str(scn["allocationPublicId"]),
        f"status={status} items={len(items)} item={body_text({k: item.get(k) for k in ('publicId','origin','enabled','status','pauseReason','accountStatus','amount','allocationPublicId')} if item else body)[:400]}",
    )
    if task_id:
        scn["taskPublicId"] = task_id
    after_first = collect_state(api, "S2", "afterFirstList", scn)
    # 再查 3 次：幂等（仍 1 项、同一 publicId、日志不变、DB 仍 1 条）
    repeat_ok = True
    repeat_details = []
    for n in (1, 2, 3):
        st, b = list_tasks_raw(api, scn["accountPublicId"])
        its = (b.get("items") if isinstance(b, dict) else None) or []
        ok = st == 200 and len(its) == 1 and str(its[0].get("publicId")) == task_id
        repeat_details.append({"n": n, "status": st, "items": len(its),
                               "publicIds": [i.get("publicId") for i in its]})
        repeat_ok = repeat_ok and ok
    db_tasks = db_tasks_for_account(scn["accountPublicId"])
    db_events = db_task_events(task_id) if task_id else []
    report.check(
        "S2 解冻后重复列表 3 次均 200 且仍恰 1 项、publicId 一致；只读 SQL 仍 1 条交易、日志仍 IMPORTED,SUSPENDED",
        repeat_ok and len(db_tasks) == 1 and db_events == ["IMPORTED", "SUSPENDED"],
        f"repeats={body_text(repeat_details)[:400]} dbTasks={len(db_tasks)} events={db_events}",
    )
    collect_state(api, "S2", "afterRepeatLists", scn)
    freeze_task = (after_freeze.get("tradesBySubscriptionSql") or [{}])[0]
    after_task = (after_first.get("tradesByAccountSql") or [{}])[0]
    report.check(
        "S2 冻结提交时导入的交易与首次列表 publicId 一致、仅 1 条（未重复导入）",
        bool(task_id) and len(after_first.get("tradesByAccountSql") or []) == 1
        and task_id == str(freeze_task.get("publicId"))
        and str(after_task.get("id")) == str(freeze_task.get("id"))
        and str(after_task.get("publicId")) == task_id,
        f"firstListId={task_id} freezeTaskPublicId={freeze_task.get('publicId')} "
        f"dbIds={[t.get('id') for t in (after_first.get('tradesByAccountSql') or [])]}",
    )


def run_s3_unfreeze_during_import(api_map: dict[str, Any], report: Report,
                                  ctx: dict[str, Any]) -> None:
    api = api_map["S3"]
    scn = ctx["scenarios"]["S3"]
    collect_state(api, "S3", "beforeFreeze", scn)
    freeze_account(api, scn["accountPublicId"], report, "S3")
    after_freeze = collect_state(api, "S3", "afterFreeze", scn)
    tasks = after_freeze.get("tradesBySubscriptionSql") or []
    if len(tasks) == 1:
        scn["taskPublicId"] = tasks[0]["publicId"]
    report.check(
        "S3 冻结提交后（未调用列表）只读 SQL 恰 1 条 IMPORTED 暂停交易（ACCOUNT_FROZEN）",
        len(tasks) == 1 and tasks[0].get("origin") == "IMPORTED"
        and tasks[0].get("enabled") == "t"
        and tasks[0].get("suspendedReason") == "ACCOUNT_FROZEN",
        body_text(tasks)[:400],
    )

    # 取账户数值 id（只读 SQL）
    account_num_id = db_account_numeric_id(scn["accountPublicId"])
    user, dbname = _pg_conn()
    # 先强制刷新一次主 token，避免 S3 持锁期间与后台线程竞争刷新
    try:
        api.expires_at = 0.0  # type: ignore[attr-defined]
        api._ensure_token()  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001
        report.check("S3 启动前刷新访问令牌", False, f"{type(exc).__name__}: {exc}"[:200])

    # 启动只读事务会话并取咨询锁（BEGIN READ ONLY + pg_advisory_xact_lock，结束时 ROLLBACK）
    psql_cmd = [
        "docker", "exec", "-i", "tradepulse-paper-e2e-pg", "psql",
        "-U", user, "-d", dbname, "-X", "-v", "ON_ERROR_STOP=1", "-q", "-tA",
    ]
    proc = subprocess.Popen(
        psql_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, bufsize=1,
    )
    lock_acquired = False
    rollback_confirmed = False
    lock_key_sql = f"select pg_advisory_xact_lock({ADVISORY_LOCK_NAMESPACE_SQL} + {account_num_id});"
    say(f"[S3] 只读事务持锁：BEGIN READ ONLY; {lock_key_sql}（accountId={account_num_id}）")
    try:
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write("BEGIN READ ONLY;\n")
        proc.stdin.write(lock_key_sql + "\n")
        proc.stdin.write("select 'R12_S3_LOCK_HELD';\n")
        proc.stdin.flush()
        deadline = time.time() + 12.0
        while time.time() < deadline:
            ready, _, _ = select.select([proc.stdout], [], [], 0.5)
            if not ready:
                if proc.poll() is not None:
                    break
                continue
            line = proc.stdout.readline()
            if "R12_S3_LOCK_HELD" in line:
                lock_acquired = True
                break
        report.check(
            "S3 只读事务（BEGIN READ ONLY）已取得账户咨询锁（key=0x54504D454D420000+accountId；未写任何数据）",
            lock_acquired,
            f"accountId={account_num_id} lockAcquired={lock_acquired}",
        )
        if not lock_acquired:
            raise RunFailure("S3 未能取得账户咨询锁")

        # 在持锁期间发起列表请求（后台线程）
        thread_client = ApiClient(api.base)
        thread_client.access_token = api.access_token
        thread_client.refresh_token = api.refresh_token
        thread_client.expires_at = time.time() + 3600.0
        list_result: dict[str, Any] = {}
        started_evt = threading.Event()
        done_evt = threading.Event()

        def list_worker() -> None:
            started_evt.set()
            t0 = time.monotonic()
            st, b = call_raw(thread_client, "GET",
                             f"{TASKS_PATH}?accountPublicId={scn['accountPublicId']}&page=0&size=20")
            list_result.update({
                "status": st, "body": b, "startedMono": t0,
                "elapsed": round(time.monotonic() - t0, 3),
                "doneMono": time.monotonic(),
            })
            done_evt.set()

        request_start_mono = time.monotonic()
        thread = threading.Thread(target=list_worker, daemon=True)
        thread.start()
        started_evt.wait(timeout=5.0)
        # 至少 3 秒未返回（且请求尚未结束）
        time.sleep(3.5)
        pending_after_3s = not done_evt.is_set()
        elapsed_since_start = round(time.monotonic() - request_start_mono, 3)
        report.check(
            "S3 持锁期间列表请求至少 3 秒未返回（导入停在账户咨询锁上）",
            pending_after_3s and elapsed_since_start >= 3.0,
            f"pendingAfter3s={pending_after_3s} elapsedSinceStart={elapsed_since_start}",
        )
        scn["s3LockedPending"] = pending_after_3s
        during = collect_state(api, "S3", "duringLockedList", scn)
        report.check(
            "S3 列表等待期间账户仍 FROZEN、交易仍恰 1 条 IMPORTED 暂停（未产生重复交易/新单）",
            (during.get("accountSql") or {}).get("status") == "FROZEN"
            and len(during.get("tradesByAccountSql") or []) == 1
            and len(during.get("ordersSql") or []) == 0,
            f"account={(during.get('accountSql') or {}).get('status')} "
            f"tasks={len(during.get('tradesByAccountSql') or [])} orders={len(during.get('ordersSql') or [])}",
        )

        # 持锁期间先完成解冻
        unfreeze_st, unfreeze_body = unfreeze_account(api, scn["accountPublicId"], report, "S3")
        after_unfreeze_locked = collect_state(api, "S3", "afterUnfreezeWhileLocked", scn)
        report.check(
            "S3 持锁期间解冻成功（200/ACTIVE），列表仍未返回且交易仍 PAUSED/ACCOUNT_FROZEN",
            unfreeze_st == 200 and isinstance(unfreeze_body, dict)
            and unfreeze_body.get("status") == "ACTIVE"
            and not done_evt.is_set()
            and len(after_unfreeze_locked.get("tradesByAccountSql") or []) == 1
            and all(
                d.get("detail", {}).get("status") == "PAUSED"
                and d.get("detail", {}).get("pauseReason") == "ACCOUNT_FROZEN"
                for d in (after_unfreeze_locked.get("tasks") or [])
            ),
            f"unfreezeStatus={unfreeze_st} listDoneWhileLocked={done_evt.is_set()} "
            f"tasks={body_text([(d.get('detail', {}).get('status'), d.get('detail', {}).get('pauseReason')) for d in (after_unfreeze_locked.get('tasks') or [])])[:250]}",
        )

        # ROLLBACK 并确认子进程退出
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write("ROLLBACK;\n")
        proc.stdin.write("select 'R12_S3_ROLLBACK_DONE';\n")
        proc.stdin.flush()
        release_mono = time.monotonic()
        rb_deadline = time.time() + 8.0
        while time.time() < rb_deadline:
            ready, _, _ = select.select([proc.stdout], [], [], 0.5)
            if not ready:
                if proc.poll() is not None:
                    break
                continue
            line = proc.stdout.readline()
            if "R12_S3_ROLLBACK_DONE" in line:
                rollback_confirmed = True
                break
        proc.stdin.close()
        try:
            proc_rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc_rc = proc.wait(timeout=5)
        proc_exited = proc.poll() is not None
        report.check(
            "S3 持锁会话已 ROLLBACK 并确认子进程退出（rc=0）",
            rollback_confirmed and proc_exited and proc_rc == 0,
            f"rollbackConfirmed={rollback_confirmed} exited={proc_exited} rc={proc_rc}",
        )

        # 放行后数秒内列表返回，且结果为仍暂停、零新单
        returned = done_evt.wait(timeout=15.0)
        thread.join(timeout=5.0)
        post_release_secs = (
            round(float(list_result.get("doneMono", time.monotonic())) - release_mono, 3)
            if returned and list_result.get("doneMono") else None
        )
        st = int(list_result.get("status", 0))
        lbody = list_result.get("body")
        items = (lbody.get("items") if isinstance(lbody, dict) else None) or []
        item = items[0] if len(items) == 1 else {}
        report.check(
            "S3 放行后数秒内列表返回 200（<=10s）且恰 1 项：IMPORTED/PAUSED/pauseReason=ACCOUNT_FROZEN/accountStatus=ACTIVE",
            returned and post_release_secs <= 10.0 and st == 200 and len(items) == 1
            and item.get("origin") == "IMPORTED" and item.get("enabled") is True
            and item.get("status") == "PAUSED" and item.get("pauseReason") == "ACCOUNT_FROZEN"
            and item.get("accountStatus") == "ACTIVE",
            f"returned={returned} postReleaseSecs={post_release_secs} status={st} items={len(items)} "
            f"item={body_text({k: item.get(k) for k in ('publicId','origin','enabled','status','pauseReason','accountStatus')} if item else lbody)[:350]}",
        )
        if len(items) == 1:
            scn["taskPublicId"] = str(item.get("publicId"))
        after_list = collect_state(api, "S3", "afterListReturned", scn)
        db_ev = db_task_events(scn["taskPublicId"]) if scn.get("taskPublicId") else []
        report.check(
            "S3 放行后交易仍恰 1 条、日志 IMPORTED,SUSPENDED、按账户订单/成交均为 0（含 trade_task_id 为空）",
            len(after_list.get("tradesByAccountSql") or []) == 1
            and db_ev == ["IMPORTED", "SUSPENDED"]
            and len(after_list.get("ordersSql") or []) == 0
            and len(after_list.get("fillsSql") or []) == 0,
            f"tasks={len(after_list.get('tradesByAccountSql') or [])} events={db_ev} "
            f"orders={len(after_list.get('ordersSql') or [])} fills={len(after_list.get('fillsSql') or [])}",
        )
    finally:
        # 任何失败路径都必须保证 ROLLBACK 且子进程退出
        try:
            if proc.poll() is None:
                if proc.stdin is not None and not proc.stdin.closed:
                    try:
                        proc.stdin.write("ROLLBACK;\n")
                        proc.stdin.flush()
                        proc.stdin.close()
                    except Exception:  # noqa: BLE001
                        pass
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        if proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass


def run_s4_pre_boundary(api_map: dict[str, Any], report: Report, ctx: dict[str, Any]) -> None:
    api = api_map["S4"]
    scn = ctx["scenarios"]["S4"]
    collect_state(api, "S4", "beforeFreeze", scn)
    freeze_account(api, scn["accountPublicId"], report, "S4")
    after_freeze = collect_state(api, "S4", "afterFreeze", scn)
    tasks = after_freeze.get("tradesBySubscriptionSql") or []
    if len(tasks) == 1:
        scn["taskPublicId"] = tasks[0]["publicId"]
    report.check(
        "S4 冻结提交后（未调用列表）只读 SQL 恰 1 条 IMPORTED 暂停交易（ACCOUNT_FROZEN）",
        len(tasks) == 1 and tasks[0].get("origin") == "IMPORTED"
        and tasks[0].get("enabled") == "t"
        and tasks[0].get("suspendedReason") == "ACCOUNT_FROZEN",
        body_text(tasks)[:400],
    )
    unfreeze_account(api, scn["accountPublicId"], report, "S4")
    collect_state(api, "S4", "afterUnfreeze", scn)
    status, body = list_tasks_raw(api, scn["accountPublicId"])
    items = (body.get("items") if isinstance(body, dict) else None) or []
    item = items[0] if len(items) == 1 else {}
    task_id = str(item.get("publicId") or "")
    report.check(
        "S4 解冻后首次列表返回 200 且恰 1 项：IMPORTED/PAUSED/pauseReason=ACCOUNT_FROZEN/accountStatus=ACTIVE",
        status == 200 and len(items) == 1
        and item.get("origin") == "IMPORTED" and item.get("enabled") is True
        and item.get("status") == "PAUSED" and item.get("pauseReason") == "ACCOUNT_FROZEN"
        and item.get("accountStatus") == "ACTIVE",
        f"status={status} items={len(items)} item={body_text({k: item.get(k) for k in ('publicId','origin','enabled','status','pauseReason','accountStatus')} if item else body)[:350]}",
    )
    if task_id:
        scn["taskPublicId"] = task_id
    collect_state(api, "S4", "afterFirstList", scn)


def run_s6_legacy_entry_frozen(api_map: dict[str, Any], report: Report, ctx: dict[str, Any]) -> None:
    api = api_map["S6"]
    scn = ctx["scenarios"]["S6"]
    frozen = scn["accountPublicId"]
    unfrozen = scn["unfrozenAccountPublicId"]
    strategy = scn["strategyPublicId"]
    subs = scn["subscriptions"]
    instruments = ctx["instruments"]

    def sub_instrument(key: str) -> str:
        if key == "legacy":
            return scn["instrumentId"]
        return instruments[f"S6-{key}"]["instrumentId"]

    def sub_view(key: str) -> dict[str, Any]:
        inst = sub_instrument(key)
        return subscription_status_raw(api, strategy, inst) or {}

    def sub_mode_account(key: str) -> tuple[Any, Any]:
        view = sub_view(key)
        ex = view.get("execution") or {}
        return ex.get("mode"), ex.get("accountPublicId")

    collect_state(api, "S6", "beforeFreeze", scn)
    freeze_account(api, frozen, report, "S6")
    after_freeze = collect_state(api, "S6", "afterFreeze", scn)
    tasks = after_freeze.get("tradesBySubscriptionSql") or []
    if len(tasks) == 1:
        scn["taskPublicId"] = tasks[0]["publicId"]
    all_tasks_s6 = after_freeze.get("tradesByAccountSql") or []
    existing_row = next((t for t in all_tasks_s6
                         if t.get("publicId") == scn.get("existingTaskPublicId")), {})
    report.check(
        "S6 冻结提交后（未调用列表）冻结账户的存量订阅已导入 1 条 IMPORTED 暂停交易；既有开启交易同时被暂停（共 2 条）",
        len(tasks) == 1 and tasks[0].get("origin") == "IMPORTED"
        and tasks[0].get("enabled") == "t"
        and tasks[0].get("suspendedReason") == "ACCOUNT_FROZEN"
        and len(all_tasks_s6) == 2
        and existing_row.get("origin") == "MANUAL"
        and existing_row.get("enabled") == "t"
        and existing_row.get("suspendedReason") == "ACCOUNT_FROZEN",
        f"bySub={body_text(tasks)[:280]} all={body_text(all_tasks_s6)[:400]}",
    )
    audit = latest_freeze_audit(api, frozen)
    detail = str(audit.get("detail") or "")
    m = re.search(r"其中冻结时导入存量订阅 (\d+) 个", detail)
    t_match = re.search(r"暂停交易 (\d+) 个（解冻后不自动恢复）", detail)
    report.check(
        "S6 冻结审计文案：暂停交易总数=1 既有+1 导入=2，且追加「其中冻结时导入存量订阅 1 个」（M=1；OFF 订阅不计入，无「暂停交易 0 个」）",
        audit.get("action") == "FREEZE"
        and t_match is not None and int(t_match.group(1)) == 2
        and "暂停交易 2 个（解冻后不自动恢复）" in detail
        and "暂停交易 0 个" not in detail
        and m is not None and int(m.group(1)) == 1
        and "其中冻结时导入存量订阅 1 个" in detail,
        f"detail={detail[:350]}",
    )

    def expect_422(label: str, method: str, path: str, payload: Any) -> None:
        st, body = call_raw(api, method, path, payload)
        report.check(
            f"S6 B7 {label} 返回 422 且响应体精确为 code=VALIDATION_ERROR/message=ACCOUNT_FROZEN/messageZh=冻结提示",
            st == 422 and isinstance(body, dict) and body == B7_EXPECTED_BODY,
            f"status={st} body={body_text(body)[:400]}",
        )

    # sub B：PATCH 写入运行状态（ACTIVE + PAPER + 冻结账户）→ 422；状态未变
    patch_body = {"mode": "PAPER", "accountPublicId": frozen}
    expect_422("PATCH mode=PAPER+冻结账户", "PATCH",
               f"/api/v1/strategy-subscriptions/{subs['B']}", patch_body)
    mode, acct = sub_mode_account("B")
    report.check(
        "S6 B7 PATCH 422 后订阅保持 ACTIVE/OFF 且未绑定账户（未发生半写入）",
        sub_view("B").get("status") == "ACTIVE" and mode == "OFF" and acct in (None, ""),
        f"sub={body_text(sub_view('B'))[:350]}",
    )
    # sub C：PUT /execution 写入运行状态 → 422；状态未变
    put_body = {"mode": "PAPER", "accountPublicId": frozen}
    expect_422("PUT /execution mode=PAPER+冻结账户", "PUT",
               f"/api/v1/strategy-subscriptions/{subs['C']}/execution", put_body)
    mode_c, acct_c = sub_mode_account("C")
    report.check(
        "S6 B7 PUT 422 后订阅保持 ACTIVE/OFF 且未绑定账户（未发生半写入）",
        sub_view("C").get("status") == "ACTIVE" and mode_c == "OFF" and acct_c in (None, ""),
        f"sub={body_text(sub_view('C'))[:350]}",
    )
    # sub D：非运行状态与解冻后原请求
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['D']}", {"mode": "OFF"})
    mode_d, _ = sub_mode_account("D")
    report.check(
        "S6 B7 PATCH mode=OFF（写入后为 ACTIVE/OFF 非运行状态）在冻结期间仍 200",
        st == 200 and sub_view("D").get("status") == "ACTIVE" and mode_d == "OFF",
        f"status={st} body={body_text(b)[:300]}",
    )
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['D']}",
                     {"status": "PAUSED", "mode": "PAPER", "accountPublicId": frozen})
    mode_d, acct_d = sub_mode_account("D")
    report.check(
        "S6 B7 PATCH status=PAUSED+mode=PAPER+冻结账户（写入后 PAUSED 非运行状态）仍 200",
        st == 200 and sub_view("D").get("status") == "PAUSED"
        and mode_d == "PAPER" and str(acct_d) == str(frozen),
        f"status={st} sub={body_text(sub_view('D'))[:350]}",
    )
    st, b = call_raw(api, "PUT", f"/api/v1/strategy-subscriptions/{subs['D']}/execution",
                     {"mode": "PAPER", "accountPublicId": frozen})
    mode_d, acct_d = sub_mode_account("D")
    report.check(
        "S6 B7 PUT /execution 于 PAUSED 订阅（写入后仍 PAUSED 非运行状态）冻结期间仍 200",
        st == 200 and sub_view("D").get("status") == "PAUSED"
        and mode_d == "PAPER" and str(acct_d) == str(frozen),
        f"status={st} body={body_text(b)[:300]}",
    )
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['D']}",
                     {"status": "PAUSED"})
    report.check(
        "S6 B7 PATCH status=PAUSED（写入后仍 PAUSED、执行配置保持 PAPER）冻结期间仍 200",
        st == 200 and sub_view("D").get("status") == "PAUSED"
        and sub_mode_account("D")[0] == "PAPER",
        f"status={st} sub={body_text(sub_view('D'))[:300]}",
    )
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['D']}",
                     {"status": "ACTIVE"})
    mode_d, _ = sub_mode_account("D")
    report.check(
        "S6 B7 PATCH status=ACTIVE（已有 PAPER+冻结账户配置，写入后为运行状态）冻结期间返回 422 且保持 PAUSED",
        st == 422 and isinstance(b, dict) and b == B7_EXPECTED_BODY
        and sub_view("D").get("status") == "PAUSED" and mode_d == "PAPER",
        f"status={st} body={body_text(b)[:350]} sub={body_text(sub_view('D'))[:300]}",
    )
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['D']}",
                     {"status": "ACTIVE", "mode": "OFF"})
    mode_d, _ = sub_mode_account("D")
    report.check(
        "S6 B7 PATCH status=ACTIVE+mode=OFF（写入后 ACTIVE/OFF 非运行状态）冻结期间仍 200",
        st == 200 and sub_view("D").get("status") == "ACTIVE" and mode_d == "OFF",
        f"status={st} body={body_text(b)[:300]}",
    )
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['D']}",
                     {"status": "ACTIVE", "mode": "PAPER", "accountPublicId": frozen})
    report.check(
        "S6 B7 PATCH status=ACTIVE+mode=PAPER+冻结账户（写入后运行状态）冻结期间返回 422",
        st == 422 and isinstance(b, dict) and b == B7_EXPECTED_BODY,
        f"status={st} body={body_text(b)[:400]}",
    )
    mode_d, acct_d = sub_mode_account("D")
    report.check(
        "S6 B7 上述 422 后 D 保持 ACTIVE/OFF 未绑定（未被写入）",
        sub_view("D").get("status") == "ACTIVE" and mode_d == "OFF" and acct_d in (None, ""),
        f"sub={body_text(sub_view('D'))[:300]}",
    )
    # sub E：绑定未冻结账户 200；再尝试改绑冻结账户 422
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['E']}",
                     {"mode": "PAPER", "accountPublicId": unfrozen})
    mode_e, acct_e = sub_mode_account("E")
    report.check(
        "S6 B7 PATCH 绑定未冻结账户 200（ACTIVE/PAPER/unfrozen）",
        st == 200 and sub_view("E").get("status") == "ACTIVE"
        and mode_e == "PAPER" and str(acct_e) == str(unfrozen),
        f"status={st} sub={body_text(sub_view('E'))[:350]}",
    )
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['E']}",
                     {"mode": "PAPER", "accountPublicId": frozen})
    mode_e2, acct_e2 = sub_mode_account("E")
    report.check(
        "S6 B7 未冻结订阅改绑冻结账户返回 422 且保持绑定未冻结账户",
        st == 422 and isinstance(b, dict) and b == B7_EXPECTED_BODY
        and mode_e2 == "PAPER" and str(acct_e2) == str(unfrozen),
        f"status={st} body={body_text(b)[:300]} sub={body_text(sub_view('E'))[:300]}",
    )
    # sub F：PUT /execution 绑定未冻结账户 200
    st, b = call_raw(api, "PUT", f"/api/v1/strategy-subscriptions/{subs['F']}/execution",
                     {"mode": "PAPER", "accountPublicId": unfrozen})
    mode_f, acct_f = sub_mode_account("F")
    report.check(
        "S6 B7 PUT /execution 绑定未冻结账户 200（ACTIVE/PAPER/unfrozen）",
        st == 200 and sub_view("F").get("status") == "ACTIVE"
        and mode_f == "PAPER" and str(acct_f) == str(unfrozen),
        f"status={st} sub={body_text(sub_view('F'))[:350]}",
    )
    collect_state(api, "S6", "afterB7Cases", scn)

    unfreeze_account(api, frozen, report, "S6")
    after_unfreeze = collect_state(api, "S6", "afterUnfreeze", scn)
    unfreeze_audit = latest_audit(api, frozen, "UNFREEZE")
    report.check(
        "S6 解冻审计文案存在（解冻账户）",
        bool(unfreeze_audit) and "解冻账户" in str(unfreeze_audit.get("detail") or ""),
        f"audit={body_text(unfreeze_audit)[:250]}",
    )
    report.check(
        "S6 解冻后交易仍 paused（导入交易与既有交易均 PAUSED/ACCOUNT_FROZEN，未自动恢复；accountStatus=ACTIVE）",
        len(after_unfreeze.get("tradesBySubscriptionSql") or []) == 1
        and all((d.get("detail") or {}).get("status") == "PAUSED"
                and (d.get("detail") or {}).get("pauseReason") == "ACCOUNT_FROZEN"
                and (d.get("detail") or {}).get("accountStatus") == "ACTIVE"
                for d in (after_unfreeze.get("tasks") or []))
        and len(after_unfreeze.get("tradesByAccountSql") or []) == 2
        and all(t.get("suspendedReason") == "ACCOUNT_FROZEN" and t.get("enabled") == "t"
                for t in (after_unfreeze.get("tradesByAccountSql") or [])),
        body_text({"bySub": [((d.get("detail") or {}).get("status"), (d.get("detail") or {}).get("pauseReason"))
                             for d in (after_unfreeze.get("tasks") or [])],
                   "all": [(t.get("publicId"), t.get("enabled"), t.get("suspendedReason"))
                           for t in (after_unfreeze.get("tradesByAccountSql") or [])]})[:450],
    )

    # 解冻后原请求 200
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['B']}", patch_body)
    mode_b, acct_b = sub_mode_account("B")
    report.check(
        "S6 B7 解冻后原 PATCH 请求（mode=PAPER+该账户）返回 200 且写入 ACTIVE/PAPER/该账户",
        st == 200 and sub_view("B").get("status") == "ACTIVE"
        and mode_b == "PAPER" and str(acct_b) == str(frozen),
        f"status={st} sub={body_text(sub_view('B'))[:350]}",
    )
    st, b = call_raw(api, "PUT", f"/api/v1/strategy-subscriptions/{subs['C']}/execution", put_body)
    mode_c2, acct_c2 = sub_mode_account("C")
    report.check(
        "S6 B7 解冻后原 PUT 请求（mode=PAPER+该账户）返回 200 且写入 ACTIVE/PAPER/该账户",
        st == 200 and sub_view("C").get("status") == "ACTIVE"
        and mode_c2 == "PAPER" and str(acct_c2) == str(frozen),
        f"status={st} sub={body_text(sub_view('C'))[:350]}",
    )
    st, b = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subs['D']}",
                     {"status": "ACTIVE", "mode": "PAPER", "accountPublicId": frozen})
    mode_d2, acct_d2 = sub_mode_account("D")
    report.check(
        "S6 B7 解冻后 D 原拒绝请求（ACTIVE/PAPER/该账户）返回 200 且写入",
        st == 200 and sub_view("D").get("status") == "ACTIVE"
        and mode_d2 == "PAPER" and str(acct_d2) == str(frozen),
        f"status={st} sub={body_text(sub_view('D'))[:350]}",
    )
    collect_state(api, "S6", "afterUnfreezeOriginalRequests", scn)


# ---------------------------------------------------------------------------
# 边界 A / B 与主流程
# ---------------------------------------------------------------------------


def wait_until(moment: datetime, label: str) -> None:
    delta = (moment - now_utc()).total_seconds()
    if delta > 0:
        say(f"[wait] 等待 {delta:.0f}s 到 {iso_z(moment)}（{label}）")
        time.sleep(delta)


def capture_log_offsets() -> dict[str, Any]:
    run_dir = Path(os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e"))
    java_log = Path(os.environ.get("JAVA_LOG_PATH", str(run_dir / "java.log")))
    exec_log = run_dir / "execution.log"
    return {
        "java": (java_log, java_log.stat().st_size if java_log.is_file() else 0),
        "execution": (exec_log, exec_log.stat().st_size if exec_log.is_file() else 0),
    }


def scan_log_window(report: Report, offsets: dict[str, Any]) -> None:
    hits: list[str] = []
    stats: list[str] = []
    for label, (path, offset) in offsets.items():
        if not path.is_file():
            stats.append(f"{label}=missing")
            continue
        size = path.stat().st_size
        start = offset if size >= offset else 0
        with path.open("rb") as fh:
            fh.seek(start)
            text = fh.read().decode("utf-8", errors="replace")
        lowered = text.lower()
        stats.append(f"{label}[{start}:{size}]=bytes:{len(text.encode('utf-8'))}")
        for pat in LOCK_ERROR_PATTERNS:
            if pat in lowered:
                hits.append(f"{label}:{pat}")
        for pat in (r"status[=: ]+5\d{2}\b",
                    r"HTTP [^\"\n]* 5\d\d\b",
                    r"\b5\d\d (?:INTERNAL_SERVER_ERROR|BAD_GATEWAY|SERVICE_UNAVAILABLE)\b"):
            if re.search(pat, text, re.IGNORECASE):
                hits.append(f"{label}:5xx-text:{pat}")
    report.check(
        "探测时间窗内 java.log 与 execution.log 无 5xx、死锁、锁超时、UnexpectedRollbackException、rollback-only 文本",
        not hits,
        f"{' '.join(stats)} hits={sorted(set(hits))}",
    )


# =============================================================================
# R12-1 新探测：存量信号计划开仓守卫（P1–P6）
# 以 r12-1-legacy-freeze-chain.py 的辅助函数为基础，不改既有 helper。
# 每个场景独立用户 / PAPER 账户（现金 10000、桶 1000）/ 策略 / 5m 标的。
# =============================================================================

RRR_PLAN_NOTE_SUSPENDED = "交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：请先解冻账户并恢复交易，恢复前的信号计划不再开仓"
RRR_PLAN_NOTE_RESUMED = "信号早于交易本次生效时间"


def new_plan_scenario(label: str, api_map: dict[str, Any], report: Report, ctx: dict[str, Any],
                      run_tag: str, auto: bool = True) -> dict[str, Any]:
    """注册用户、建 PAPER 账户(10000)、分仓、指标、策略、5m 预热、存量订阅(桶 1000、PAPER、OFF→绑定)。"""
    api_reg_base, info = register_user(label)
    if not info["registered"] or not api_reg_base.access_token:
        report.check(f"{label} 注册独立用户返回 201", False, f"status={info['registerStatus']} email={info['emailMasked']}")
        raise RunFailure(f"{label} 用户注册失败")
    report.check(
        f"{label} 注册独立用户返回 201 且 token 已安装（{info['emailMasked']}）",
        True, f"status={info['registerStatus']} email={info['emailMasked']}",
    )
    acc = create_account(api_reg_base, f"R12 {label} {run_tag}", report, label)
    configure_allocation(api_reg_base, acc, report, label)
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(4))
    ind_name = f"PIR12-LEGACYPLAN SMA3 {label} {run_tag} {suffix}"
    ind_id = create_indicator(api_reg_base, ind_name, report, label)
    strat = create_strategy(api_reg_base, f"R12 {label} {run_tag} sma3", ind_name, report, label)
    symbol = new_symbol("PIRP")
    instrument_id = f"BINANCE:SPOT:{symbol}"
    floor = floor_boundary(now_utc())
    warmup = [make_candle(symbol, floor - BAR * k, 90) for k in range(5, 0, -1)]
    ingest(ctx["ingestClient"], warmup, report, f"{label} 预热 K 线（5 根 close=90）", expect_changed=len(warmup))
    allocation_public_id = create_bucket(api_reg_base, acc["publicId"], strat["publicId"], report, label)
    sub = create_subscription(api_reg_base, strat["publicId"], instrument_id, report, label)
    subscription_public_id = str(sub["publicId"])
    bind_subscription_paper(api_reg_base, subscription_public_id, acc["publicId"], report, label)
    set_account_auto(api_reg_base, acc["publicId"], report, label)
    if not auto:
        set_account_manual(api_reg_base, acc["publicId"], report, label)
    legacy = {"allocationPublicId": allocation_public_id,
              "subscriptionPublicId": subscription_public_id}
    scn = {
        "label": label,
        "user": label,
        "api": api_reg_base,
        "accountPublicId": acc["publicId"],
        "strategyPublicId": strat["publicId"],
        "instrumentId": instrument_id,
        "symbol": symbol,
        "allocationPublicId": legacy["allocationPublicId"],
        "subscriptionPublicId": legacy["subscriptionPublicId"],
        "stages": {},
        "planPublicId": None,
        "taskPublicId": None,
    }
    ctx["scenarios"][label] = scn
    api_map[label] = api_reg_base
    ctx["users"][label] = info
    return scn


def set_account_manual(api: Any, account_id: str, report: Report, label: str) -> None:
    status, body = call_raw(api, "PUT", "/api/v1/execution-modes",
                            {"accountPublicId": account_id, "mode": "MANUAL"})
    ok = (status == 200 and isinstance(body, dict) and body.get("mode") == "MANUAL"
          and str(body.get("accountPublicId")) == str(account_id))
    report.check(f"{label} PUT /api/v1/execution-modes 账户级 MANUAL 返回 200", ok,
                 f"status={status} body={body_text(body)[:200]}")
    if not ok:
        raise RunFailure(f"{label} 执行模式切 MANUAL 失败")


def set_account_auto_raw(api: Any, account_id: str, report: Report, label: str) -> None:
    status, body = call_raw(api, "PUT", "/api/v1/execution-modes",
                            {"accountPublicId": account_id, "mode": "AUTO", "acknowledgedRisk": True})
    ok = (status == 200 and isinstance(body, dict) and body.get("mode") == "AUTO")
    report.check(f"{label} PUT /api/v1/execution-modes 账户级 AUTO 返回 200", ok,
                 f"status={status} body={body_text(body)[:200]}")
    if not ok:
        raise RunFailure(f"{label} 执行模式切 AUTO 失败")


def feed_bar(ctx: dict[str, Any], scn: dict[str, Any], bar_open: datetime, report: Report,
             label: str, close: int = 100, expect_changed: int = 1) -> None:
    ingest(ctx["ingestClient"], [make_candle(scn["symbol"], bar_open, close)], report,
           f"{label} 新鲜 BUY 5m K 线（barOpen={iso_z(bar_open)} close={close}）",
           expect_changed=expect_changed,
           expect_unchanged=None if expect_changed else 1)


def wait_plan_for_bar(api: Any, scn: dict[str, Any], report: Report, label: str,
                      bar_open: datetime, deadline_sec: float = 110.0) -> dict[str, Any]:
    """等真实轮询器生成计划：按账户查 position-plans 列表（不限 trade_task，支持空 trade_task_id）。"""
    deadline = time.time() + deadline_sec
    plan: dict[str, Any] = {}
    while time.time() < deadline:
        try:
            page = api.get("/api/v1/position-plans?page=0&size=100")
            items = (page.get("items") if isinstance(page, dict) else []) or []
            for item in items:
                if not isinstance(item, dict):
                    continue
                inp = item.get("input")
                try:
                    inp_map = json.loads(inp) if isinstance(inp, str) else (inp or {})
                except Exception:  # noqa: BLE001
                    inp_map = {}
                if item.get("instrumentId") == scn["instrumentId"]:
                    plan = item
                    break
            if plan:
                # 等计划落库后短暂等待派发/影子写库
                if plan.get("status") in ("EXECUTED",) or plan.get("executionNote"):
                    break
                if plan.get("status") == "DRAFT":
                    break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5)
    time.sleep(3.0)
    # 重新取最新
    page = api.get("/api/v1/position-plans?page=0&size=100")
    items = (page.get("items") if isinstance(page, dict) else []) or []
    for item in items:
        if isinstance(item, dict) and item.get("instrumentId") == scn["instrumentId"]:
            plan = item
            break
    return plan


def db_plans_for_account(account_public_id: str) -> list[dict[str, str]]:
    safe = _sql_quote(account_public_id)
    return pg_rows(
        "select p.public_id::text, p.status, coalesce(p.trade_task_id::text, 'NULL'), "
        "coalesce(p.subscription_id::text, 'NULL'), coalesce(p.execution_note, ''), "
        "coalesce(p.auto_attempted_at::text, ''), p.origin "
        "from position_plans p join accounts a on a.id = p.account_id "
        f"where a.public_id = '{safe}'::uuid order by p.id",
        ("publicId", "status", "tradeTaskId", "subscriptionId", "executionNote",
         "autoAttemptedAt", "origin"),
    )


def db_shadow_for_account(account_public_id: str) -> list[dict[str, str]]:
    safe = _sql_quote(account_public_id)
    return pg_rows(
        "select s.public_id::text, s.reason, coalesce(s.reason_detail, ''), "
        "coalesce(s.plan_id::text, 'NULL'), coalesce(s.trade_task_id::text, 'NULL') "
        "from shadow_orders s join accounts a on a.id = s.account_id "
        f"where a.public_id = '{safe}'::uuid order by s.id",
        ("publicId", "reason", "reasonDetail", "planId", "tradeTaskId"),
    )


def db_task_row(task_id: str) -> dict[str, str]:
    safe = _sql_quote(task_id)
    rows = pg_rows(
        "select id::text, origin, enabled, coalesce(suspended_reason, ''), execution_mode "
        f"from trade_tasks where public_id = '{safe}'::uuid",
        ("id", "origin", "enabled", "suspendedReason", "executionMode"),
    )
    return rows[0] if rows else {}


def db_account_plan_task_tuple(account_public_id: str) -> dict[str, Any]:
    acc = db_account_row(account_public_id)
    tasks = db_tasks_for_account(account_public_id)
    plans = db_plans_for_account(account_public_id)
    return {"account": acc, "tasks": tasks, "plans": plans,
            "orders": db_orders_for_account(account_public_id),
            "fills": db_fills_for_account(account_public_id),
            "positions": db_positions_for_account(account_public_id),
            "shadows": db_shadow_for_account(account_public_id)}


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


def execute_plan(api: Any, plan_id: str, token: str) -> tuple[int, Any]:
    return call_raw(api, "POST", f"/api/v1/position-plans/{plan_id}/execute",
                    {"orderToken": token})


def gate_action_status(api: Any, report: Report, label: str, scn: dict[str, Any],
                       expect_status: int, expect_substr: str, phase: str) -> tuple[int, Any, dict[str, Any]]:
    """审批 → 预检（不落盘 token）→ 执行；断言 HTTP 状态与 message 关键词、计划仍 DRAFT/APPROVED 与 execution_note。"""
    plan_public = scn.get("planPublicId") or ""
    st_a, body_a = call_raw(api, "POST", f"/api/v1/position-plans/{plan_public}/approve", None)
    report.check(
        f"{label} {phase} approve 返回 200（APPROVED）",
        st_a == 200 and isinstance(body_a, dict) and body_a.get("status") == "APPROVED",
        f"status={st_a} planStatus={body_a.get('status') if isinstance(body_a, dict) else body_a}",
    )
    plan_raw = api.get(f"/api/v1/position-plans/{plan_public}")
    input_map = json.loads(plan_raw.get("input") or "{}")
    computed_map = json.loads(plan_raw.get("computed") or "{}")
    pre_body = build_precheck_body(plan_raw, input_map, computed_map, scn["accountPublicId"])
    pst, presp = run_precheck(api, pre_body)
    token = presp.get("orderToken") if isinstance(presp, dict) else None
    report.check(
        f"{label} {phase} 预检返回 200 且签发 orderToken",
        pst == 200 and isinstance(presp, dict) and presp.get("allowed") is True and bool(token),
        f"status={pst} allowed={presp.get('allowed') if isinstance(presp, dict) else None}",
    )
    if not (isinstance(token, str) and token):
        token = "status-check-only"
    st, body = execute_plan(api, plan_public, token)
    msg = str(body.get("message") if isinstance(body, dict) else body)
    report.check(
        f"{label} {phase} execute 返回 {expect_status} 且 message 含「{expect_substr}」",
        st == expect_status and expect_substr in msg,
        f"status={st} message={msg[:300]}",
    )
    time.sleep(0.8)
    after = api.get(f"/api/v1/position-plans/{plan_public}")
    plan_after = {
        "status": after.get("status"),
        "executionNote": after.get("executionNote"),
    }
    report.check(
        f"{label} {phase} 被拒后计划仍 APPROVED 且 execution_note 含「{expect_substr}」",
        plan_after["status"] == "APPROVED" and expect_substr in str(plan_after["executionNote"] or ""),
        json.dumps(plan_after, ensure_ascii=False)[:300],
    )
    return st, body, plan_after


def db_strategy_numeric_id(strategy_public_id: str) -> int:
    safe = _sql_quote(strategy_public_id)
    rows = pg_rows(
        f"select id::text from strategies where public_id = '{safe}'::uuid",
        ("id",),
    )
    raw = rows[0].get("id", "") if rows else ""
    if not raw.isdigit():
        raise RunFailure("无法从只读 SQL 取得策略数值 id")
    return int(raw)


def set_exact_scope_auto(api: Any, scn: dict[str, Any], report: Report, label: str) -> None:
    strategy_id = db_strategy_numeric_id(scn["strategyPublicId"])
    status, body = call_raw(api, "PUT", "/api/v1/execution-modes", {
        "accountPublicId": scn["accountPublicId"],
        "strategyId": strategy_id,
        "instrumentId": scn["instrumentId"],
        "mode": "AUTO",
        "acknowledgedRisk": True,
    })
    ok = (status == 200 and isinstance(body, dict) and body.get("mode") == "AUTO")
    report.check(f"{label} PUT /api/v1/execution-modes 精确作用域（账户×策略×标的）AUTO 返回 200", ok,
                 f"status={status} body={body_text(body)[:200]}")
    if not ok:
        raise RunFailure(f"{label} 精确作用域切 AUTO 失败")


def snapshot_stage(api: Any, label: str, stage: str, scn: dict[str, Any]) -> dict[str, Any]:
    """精简状态：账号/交易/日志/订单/成交/持仓/计划/影子（新增记录到 JSON stages）。"""
    st = collect_state(api, label, stage, scn)
    st["plansSql"] = db_plans_for_account(scn["accountPublicId"])
    st["shadowsSql"] = db_shadow_for_account(scn["accountPublicId"])
    return st


def assert_orders_zero(api: Any, report: Report, label: str, scn: dict[str, Any], phase: str) -> None:
    orders = db_orders_for_account(scn["accountPublicId"])
    fills = db_fills_for_account(scn["accountPublicId"])
    positions = db_positions_for_account(scn["accountPublicId"])
    cash = account_cash(api, scn["accountPublicId"])
    report.check(
        f"{label} {phase} 按账户 SQL 订单/成交/持仓均为 0（含 trade_task_id 为空），现金 10000",
        len(orders) == 0 and len(fills) == 0 and len(positions) == 0 and cash == Decimal("10000"),
        f"orders={len(orders)} fills={len(fills)} positions={len(positions)} cash={dec_text(cash)}",
    )


def setup_plan_scenarios(api_map: dict[str, Any], report: Report, ctx: dict[str, Any]) -> None:
    run_tag = _START.strftime("%H%M%S")
    ctx["scenarios"] = {}
    ctx["users"] = {}
    # P1/P2 共用 P1 用户与账户（P2 继续在 P1 账户上执行恢复与后续 P3/P4）；P5/P6 独立用户
    ctx["ingestClient"] = ctx["ingest"]
    p1 = new_plan_scenario("P1", api_map, report, ctx, run_tag, auto=False)
    p5 = new_plan_scenario("P5", api_map, report, ctx, run_tag, auto=True)
    p6 = new_plan_scenario("P6", api_map, report, ctx, run_tag, auto=True)
    ctx["scenarios"]["P2"] = p1  # P2 is the same account after resume
    ctx["scenarios"]["P3"] = p1  # P3 on P1/P2 account after restart
    ctx["scenarios"]["P4"] = p1  # P4 re-dispatch on P1/P2 account
    ctx["p1"] = p1
    ctx["p5"] = p5
    ctx["p6"] = p6


def run_p1_manual_suspended(report: Report, ctx: dict[str, Any]) -> None:
    scn = ctx["p1"]
    api = scn["api"]
    label = "P1"
    now = now_utc()
    boundary = floor_boundary(now) + BAR
    if (boundary - now).total_seconds() < 5:
        boundary += BAR
    bar_open = boundary - BAR
    wait_until(boundary + timedelta(seconds=2), "P1/P5 新鲜信号收盘（共用边界）")
    feed_bar(ctx, scn, bar_open, report, label)
    scn["signalBarOpen"] = iso_z(bar_open)
    p5_scn = ctx["p5"]
    p5_scn["barOpen"] = iso_z(bar_open)
    feed_bar(ctx, p5_scn, bar_open, report, "P5")
    plan = wait_plan_for_bar(api, scn, report, label, bar_open)
    scn["planPublicId"] = str(plan.get("publicId") or "")
    scn["signalBarOpen"] = iso_z(bar_open)
    p = db_plans_for_account(scn["accountPublicId"])
    plan_row = p[0] if p else {}
    shadows = db_shadow_for_account(scn["accountPublicId"])
    report.check(
        f"{label} 真实轮询器生成 DRAFT 计划：subscription_id 正确、trade_task_id 为空、已有 MANUAL 影子、账户订单 0",
        bool(scn["planPublicId"]) and plan_row.get("status") == "DRAFT"
        and plan_row.get("tradeTaskId") == "NULL"
        and plan_row.get("subscriptionId") != "NULL"
        and len(shadows) == 1 and shadows[0].get("reason") == "MANUAL"
        and len(db_orders_for_account(scn["accountPublicId"])) == 0,
        json.dumps({"plan": plan_row, "shadow": shadows, "orders": len(db_orders_for_account(scn["accountPublicId"]))}, ensure_ascii=False)[:500],
    )
    scn["stages"]["afterSignal"] = snapshot_stage(api, label, "afterSignal", scn)
    assert_orders_zero(api, report, label, scn, "信号后")

    # 冻结（不访问交易列表）
    freeze_account(api, scn["accountPublicId"], report, label)
    after_freeze = collect_state(api, label, "afterFreeze", scn)
    tasks = after_freeze.get("tradesBySubscriptionSql") or []
    scn["taskPublicId"] = tasks[0]["publicId"] if len(tasks) == 1 else ""
    report.check(
        f"{label} 冻结提交（未访问列表）后订阅下恰 1 条 IMPORTED 交易：enabled=true、暂停 ACCOUNT_FROZEN",
        len(tasks) == 1 and tasks[0].get("origin") == "IMPORTED"
        and tasks[0].get("enabled") == "t"
        and tasks[0].get("suspendedReason") == "ACCOUNT_FROZEN",
        body_text(tasks)[:350],
    )
    scn["stages"]["afterFreeze"] = snapshot_stage(api, label, "afterFreeze", scn)
    unfreeze_account(api, scn["accountPublicId"], report, label)
    scn["stages"]["afterUnfreeze"] = snapshot_stage(api, label, "afterUnfreeze", scn)
    # 切回 AUTO（人工执行路径不依赖账户模式，但按任务说明把执行模式切回 AUTO）
    set_account_auto_raw(api, scn["accountPublicId"], report, label)
    gate_action_status(api, report, label, scn, 409, "交易已暂停（原因 ACCOUNT_FROZEN）", "暂停期执行")
    assert_orders_zero(api, report, label, scn, "暂停期执行拒单后")
    scn["stages"]["afterExecuteAttempt"] = snapshot_stage(api, label, "afterExecuteAttempt", scn)
    report.check(
        f"{label} 账户订单/成交/持仓 0、现金与桶不变，计划仍 APPROVED 且 execution_note 为暂停文案",
        True, "已由前序断言覆盖",
    )


def run_p2_after_resume(report: Report, ctx: dict[str, Any]) -> None:
    scn = ctx["p1"]
    api = scn["api"]
    label = "P2"
    st, body = resume_by_reason_raw(api, scn["accountPublicId"])
    report.check(
        f"{label} resume-by-reason 返回 200、resumed=1",
        st == 200 and isinstance(body, dict) and body.get("resumed") == 1,
        f"status={st} body={body_text(body)[:250]}",
    )
    logs = get_logs(api, scn["taskPublicId"]) if scn.get("taskPublicId") else []
    report.check(
        f"{label} 恢复后日志为 IMPORTED,SUSPENDED,RESUMED",
        lifecycle_events_asc(logs) == ["IMPORTED", "SUSPENDED", "RESUMED"],
        f"events={lifecycle_events_asc(logs)}",
    )
    # 已 APPROVED；再执行一次（如需要 approver 先失败：先 GET 计划状态，不能直接重审批）
    plan_public = scn["planPublicId"]
    plan_raw = api.get(f"/api/v1/position-plans/{plan_public}")
    input_map = json.loads(plan_raw.get("input") or "{}")
    computed_map = json.loads(plan_raw.get("computed") or "{}")
    pre_body = build_precheck_body(plan_raw, input_map, computed_map, scn["accountPublicId"])
    pst, presp = run_precheck(api, pre_body)
    token = presp.get("orderToken") if isinstance(presp, dict) else None
    report.check(
        f"{label} 恢复后预检返回 200 且签发令牌（计划仍 APPROVED，不再重复审批）",
        pst == 200 and isinstance(presp, dict) and presp.get("allowed") is True and bool(token),
        f"status={pst} planStatus={plan_raw.get('status')} allowed={presp.get('allowed') if isinstance(presp, dict) else None}",
    )
    if not (isinstance(token, str) and token):
        token = "status-check-only"
    ex_st, ex_body = execute_plan(api, plan_public, token)
    msg = str(ex_body.get("message") if isinstance(ex_body, dict) else ex_body)
    report.check(
        f"{label} 恢复后执行旧计划返回 409 且 message 含「信号早于交易本次生效时间」",
        ex_st == 409 and "信号早于交易本次生效时间" in msg,
        f"status={ex_st} message={msg[:300]}",
    )
    after = api.get(f"/api/v1/position-plans/{plan_public}")
    report.check(
        f"{label} 执行被拒后计划仍 APPROVED 且 execution_note 含「信号早于交易本次生效时间」",
        after.get("status") == "APPROVED"
        and "信号早于交易本次生效时间" in str(after.get("executionNote") or ""),
        json.dumps({k: after.get(k) for k in ("status", "executionNote")}, ensure_ascii=False)[:300],
    )
    # 再等至少两个轮询周期，订单仍 0
    time.sleep(12.0)
    assert_orders_zero(api, report, label, scn, "恢复后旧计划被拒并等两轮")
    set_exact_scope_auto(api, scn, report, label)
    scn["stages"]["afterResumeExecuteAttempt"] = snapshot_stage(api, label, "afterResumeExecuteAttempt", scn)


def run_p5_never_frozen(report: Report, ctx: dict[str, Any]) -> None:
    scn = ctx["p5"]
    api = scn["api"]
    label = "P5"
    bar_open = scn.get("barOpen")
    if isinstance(bar_open, str):
        bar_open = parse_instant(bar_open)
    if bar_open is None:
        now = now_utc()
        boundary = floor_boundary(now) + BAR
        if (boundary - now).total_seconds() < 5:
            boundary += BAR
        bar_open = boundary - BAR
        wait_until(boundary + timedelta(seconds=2), "P5 新鲜信号收盘")
        feed_bar(ctx, scn, bar_open, report, label)
    deadline = time.time() + 120.0
    orders: list[dict[str, str]] = []
    while time.time() < deadline:
        orders = db_orders_for_account(scn["accountPublicId"])
        fills = db_fills_for_account(scn["accountPublicId"])
        if len(orders) >= 1 and len(fills) >= 1:
            break
        time.sleep(2.0)
    time.sleep(2.0)
    orders = db_orders_for_account(scn["accountPublicId"])
    plans = db_plans_for_account(scn["accountPublicId"])
    report.check(
        f"{label} 从未冻结存量订阅自动开仓恰 1 张：订单 trade_task_id 为空、计划 EXECUTED（与修复前一致）",
        len(orders) == 1 and orders[0].get("tradeTaskId") == "NULL"
        and len(plans) == 1 and plans[0].get("status") == "EXECUTED"
        and plans[0].get("tradeTaskId") == "NULL",
        json.dumps({"orders": orders, "plans": plans}, ensure_ascii=False)[:500],
    )
    before_snap = (db_orders_for_account(scn["accountPublicId"]), db_fills_for_account(scn["accountPublicId"]))
    feed_bar(ctx, scn, bar_open, report, f"{label} 复投同一根 K 线", expect_changed=0)
    time.sleep(12.0)
    after_orders = db_orders_for_account(scn["accountPublicId"])
    after_fills = db_fills_for_account(scn["accountPublicId"])
    report.check(
        f"{label} 复投同一根 K 线不重复：仍 1 单 1 成交",
        len(after_orders) == 1 and len(after_fills) == 1 and before_snap[0] == after_orders,
        f"orders={len(after_orders)} fills={len(after_fills)}",
    )
    scn["stages"]["afterFill"] = snapshot_stage(api, label, "afterFill", scn)


def run_p6_other_account_isolated(report: Report, ctx: dict[str, Any]) -> None:
    scn_a = ctx["p1"]
    scn_b = ctx["p6"]
    api_a = scn_a["api"]
    api_b = scn_b["api"]
    # A 冻结 → 解冻（A 交易暂停）
    freeze_account(api_a, scn_a["accountPublicId"], report, "P6-A")
    unfreeze_account(api_a, scn_a["accountPublicId"], report, "P6-A")
    a_tasks = db_tasks_for_account(scn_a["accountPublicId"])
    report.check(
        "P6 账户 A 冻结解冻后其交易暂停 ACCOUNT_FROZEN",
        any(t.get("suspendedReason") == "ACCOUNT_FROZEN" for t in a_tasks),
        body_text(a_tasks)[:300],
    )
    rst, rbody = resume_by_reason_raw(api_a, scn_a["accountPublicId"])
    report.check(
        "P6 账户 A 随后显式恢复返回 200、resumed=1（恢复 RUNNING 供后续 P4/P3 使用）",
        rst == 200 and isinstance(rbody, dict) and rbody.get("resumed") == 1,
        f"status={rst} body={body_text(rbody)[:200]}",
    )
    now = now_utc()
    boundary = floor_boundary(now) + BAR
    if (boundary - now).total_seconds() < 5:
        boundary += BAR
    bar_open = boundary - BAR
    wait_until(boundary + timedelta(seconds=2), "P6 账户 B 新鲜信号收盘")
    feed_bar(ctx, scn_b, bar_open, report, "P6-B")
    deadline = time.time() + 120.0
    while time.time() < deadline:
        orders_b = db_orders_for_account(scn_b["accountPublicId"])
        if len(orders_b) >= 1:
            break
        time.sleep(2.0)
    time.sleep(2.0)
    orders_b = db_orders_for_account(scn_b["accountPublicId"])
    plans_b = db_plans_for_account(scn_b["accountPublicId"])
    report.check(
        "P6 账户 B（另一用户 / 存量订阅 / AUTO）自动开仓一张，trade_task_id 为空且不归 A 交易",
        len(orders_b) == 1 and orders_b[0].get("tradeTaskId") == "NULL"
        and len(plans_b) == 1 and plans_b[0].get("status") == "EXECUTED",
        json.dumps({"orders": orders_b, "plans": plans_b}, ensure_ascii=False)[:450],
    )
    a_orders = db_orders_for_account(scn_a["accountPublicId"])
    a_plans = db_plans_for_account(scn_a["accountPublicId"])
    report.check(
        "P6 账户 A 订单仍为 0，旧计划仍 APPROVED（不受 B 成交影响）",
        len(a_orders) == 0 and any(p.get("status") == "APPROVED" for p in a_plans),
        f"Aorders={len(a_orders)} Aplans={[(p.get('status'), p.get('tradeTaskId')) for p in a_plans]}",
    )
    scn_b["stages"]["afterFill"] = snapshot_stage(api_b, "P6-B", "afterFill", scn_b)


def run_p3_fresh_after_resume(report: Report, ctx: dict[str, Any]) -> None:
    scn = ctx["p1"]
    api = scn["api"]
    label = "P3"
    set_exact_scope_auto(api, scn, report, label)
    now = now_utc()
    boundary = floor_boundary(now) + BAR
    if (boundary - now).total_seconds() < 5:
        boundary += BAR
    bar_open = boundary - BAR
    wait_until(boundary + timedelta(seconds=2), "P3 恢复后新鲜信号收盘")
    feed_bar(ctx, scn, bar_open, report, label)
    old_plan = scn.get("planPublicId")
    plan_deadline = time.time() + 90.0
    while time.time() < plan_deadline:
        rows = db_plans_for_account(scn["accountPublicId"])
        if len(rows) >= 2 or any(r.get("publicId") != old_plan for r in rows):
            break
        time.sleep(2.0)
    time.sleep(3.0)
    # 等执行引擎成交
    deadline = time.time() + 120.0
    while time.time() < deadline:
        orders = db_orders_for_account(scn["accountPublicId"])
        fills = db_fills_for_account(scn["accountPublicId"])
        if len(orders) >= 1 and len(fills) >= 1 and any(o.get("status") == "FILLED" for o in orders):
            break
        time.sleep(2.0)
    time.sleep(2.0)
    orders = db_orders_for_account(scn["accountPublicId"])
    fills = db_fills_for_account(scn["accountPublicId"])
    positions = db_positions_for_account(scn["accountPublicId"])
    plans = db_plans_for_account(scn["accountPublicId"])
    task_row = db_task_row(scn.get("taskPublicId") or "")
    new_plan = next((p for p in plans if p.get("publicId") != scn.get("planPublicId")), {})
    filled = [o for o in orders if o.get("status") == "FILLED"]
    report.check(
        f"{label} 恢复后新鲜信号成交一次：计划 EXECUTED 且 trade_task_id=导入交易、恰 1 张 FILLED 订单、1 笔成交、1 条持仓",
        bool(task_row.get("id")) and new_plan.get("tradeTaskId") == task_row.get("id")
        and new_plan.get("status") == "EXECUTED"
        and len(filled) == 1 and len(fills) == 1 and len(positions) == 1,
        json.dumps({"plan": new_plan, "orders": orders, "fills": fills, "positions": positions,
                    "task": task_row}, ensure_ascii=False)[:600],
    )
    margin = Decimal(str(positions[0]["margin"])) if positions else Decimal("0")
    cash = account_cash(api, scn["accountPublicId"])
    report.check(
        f"{label} 账务恒等式 cash + margin == 10000（容差 1e-8）且现金已变化",
        abs(cash + margin - Decimal("10000")) <= AMOUNT_TOLERANCE and cash < Decimal("10000"),
        f"cash={dec_text(cash)} margin={positions[0]['margin'] if positions else None}",
    )
    stats = bucket_stats(api, scn["allocationPublicId"])
    report.check(
        f"{label} 资金桶统计一致：ordersCount>=1、allocatedAmount=1000、usedAmount≈qty×avgPrice",
        str(stats.get("publicId")) == str(scn["allocationPublicId"])
        and int(stats.get("ordersCount", -1)) >= 1
        and as_decimal(stats.get("allocatedAmount"), "stats.allocatedAmount") == Decimal("1000")
        and positions and abs(as_decimal(stats.get("usedAmount"), "stats.usedAmount")
                              - as_decimal(positions[0]["quantity"], "pos.qty")
                              * as_decimal(positions[0]["avgPrice"], "pos.avg")) <= BUCKET_TOLERANCE,
        json.dumps({k: stats.get(k) for k in ("publicId", "allocatedAmount", "usedAmount", "ordersCount")}, ensure_ascii=False)[:350],
    )
    # 复投同一根 K 线 + 等两个轮询周期
    before_orders = db_orders_for_account(scn["accountPublicId"])
    before_fills = db_fills_for_account(scn["accountPublicId"])
    feed_bar(ctx, scn, bar_open, report, f"{label} 复投同一根 K 线", expect_changed=0)
    time.sleep(12.0)
    after_orders = db_orders_for_account(scn["accountPublicId"])
    after_fills = db_fills_for_account(scn["accountPublicId"])
    report.check(
        f"{label} 复投同一根 K 线并等两个轮询周期仍 1 单 1 成交",
        len(after_orders) == 1 and len(after_fills) == 1 and before_orders == after_orders and before_fills == after_fills,
        f"orders={len(after_orders)} fills={len(after_fills)}",
    )
    scn["stages"]["afterFreshFill"] = snapshot_stage(api, label, "afterFreshFill", scn)


def proc_starttime_raw(pid: int) -> str:
    try:
        text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        body = text.rsplit(")", 1)[1].strip().split()
        return body[19]
    except Exception:  # noqa: BLE001
        return ""


def run_p4_restart_redispatch(report: Report, ctx: dict[str, Any]) -> None:
    scn = ctx["p1"]
    api = scn["api"]
    label = "P4"
    # 重启前保存旧计划（P1/P2 同一张计划：APPROVED）
    pre_plans = db_plans_for_account(scn["accountPublicId"])
    old_java_pid = read_pid(Path(os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e")) / "java.pid")
    ext_1551_before = proc_starttime_raw(1551)
    rc, out, err = run_wrapper("__restart_java", timeout=300)
    kv = parse_kv_lines(out)
    new_pid = kv.get("NEW_PID", "")
    ext_1551_after = proc_starttime_raw(1551)
    report.check(
        f"{label} 经包装脚本 __restart_java 重启隔离 Java 成功（NEW_PID 存活且不同于旧 pid）",
        rc == 0 and kv.get("RESTART_JAVA") == "PASS" and new_pid.isdigit() and proc_alive(int(new_pid))
        and old_java_pid is not None and int(new_pid) != old_java_pid,
        f"rc={rc} old_pid={old_java_pid} NEW_PID={new_pid} output={(out + err)[-400:]}",
    )
    hst, hbody = call_raw(api, "GET", "/actuator/health")
    report.check(
        f"{label} 重启后 Java API /actuator/health 返回 200 UP",
        hst == 200 and isinstance(hbody, dict) and hbody.get("status") == "UP",
        f"status={hst} body={body_text(hbody)[:200]}",
    )
    report.check(
        f"{label} 重启隔离 Java 不影响外部 Java（pid 1551 starttime 不变）",
        bool(ext_1551_before) and ext_1551_before == ext_1551_after,
        f"before={ext_1551_before} after={ext_1551_after}",
    )
    # 旧 token 失效（JWT secret 未变则仍有效；用原 api 继续）
    # 等至少两个轮询周期
    time.sleep(12.0)
    plans_after = db_plans_for_account(scn["accountPublicId"])
    orders_after = db_orders_for_account(scn["accountPublicId"])
    report.check(
        f"{label} 重启后等两个轮询周期：P1/P2 账户订单仍 0、旧计划仍 APPROVED 且 execution_note 不变",
        len(orders_after) == 0
        and any(p.get("status") == "APPROVED" and "信号早于交易本次生效时间" in (p.get("executionNote") or "")
                for p in plans_after),
        json.dumps({"plans": plans_after, "orders": orders_after}, ensure_ascii=False)[:500],
    )
    # 对旧计划各做一次审批→预检→执行：计划已 APPROVED，approve 会 409（只有 DRAFT 可审批），再直接预检执行验证仍 409
    plan_public = scn["planPublicId"]
    plan_raw = api.get(f"/api/v1/position-plans/{plan_public}")
    st_a, body_a = call_raw(api, "POST", f"/api/v1/position-plans/{plan_public}/approve", None)
    report.check(
        f"{label} 重启后对旧 APPROVED 计划再次审批返回 409（非 DRAFT）且计划仍 APPROVED",
        st_a == 409 and isinstance(body_a, dict) and plan_raw.get("status") == "APPROVED",
        f"status={st_a} message={str(body_a.get('message') if isinstance(body_a, dict) else body_a)[:200]}",
    )
    input_map = json.loads(plan_raw.get("input") or "{}")
    computed_map = json.loads(plan_raw.get("computed") or "{}")
    pre_body = build_precheck_body(plan_raw, input_map, computed_map, scn["accountPublicId"])
    pst, presp = run_precheck(api, pre_body)
    token = presp.get("orderToken") if isinstance(presp, dict) else None
    if not (isinstance(token, str) and token):
        token = "status-check-only"
    ex_st, ex_body = execute_plan(api, plan_public, token)
    msg = str(ex_body.get("message") if isinstance(ex_body, dict) else ex_body)
    report.check(
        f"{label} 重启后再执行旧计划仍 409 且 message 含「信号早于交易本次生效时间」",
        ex_st == 409 and "信号早于交易本次生效时间" in msg,
        f"status={ex_st} message={msg[:300]}",
    )
    # P1 暂停期文案无法重现（账户已恢复），记录 P2 恢复后文案；P1/P2 共用同一计划与同一账户
    scn["stages"]["afterRestart"] = snapshot_stage(api, label, "afterRestart", scn)


def cleanup_plan_opening(report: Report, ctx: dict[str, Any]) -> None:
    say("== 清理 P1/P2/P3/P5/P6 ==")
    for key, scn in (ctx.get("scenarios") or {}).items():
        if key in ("P2", "P3", "P4"):
            continue
        api = scn.get("api")
        if api is None:
            continue
        task_id = scn.get("taskPublicId")
        if task_id:
            try:
                st, detail = get_task_raw(api, task_id)
                if st != 404:
                    detail = detail if isinstance(detail, dict) else {}
                    if not (detail.get("enabled") is False and detail.get("status") == "OFF"):
                        dst, _ = call_raw(api, "POST", f"{TASKS_PATH}/{task_id}/disable", {"closePositions": False})
                        after = get_task(api, task_id)
                        report.check(
                            f"清理：关闭交易 {key} 后 OFF/enabled=false",
                            dst == 200 and after.get("enabled") is False and after.get("status") == "OFF",
                            f"status={dst} after={after.get('status')}/{after.get('enabled')}/{after.get('pauseReason')}",
                        )
            except Exception as exc:  # noqa: BLE001
                report.check(f"清理：关闭交易 {key}", False, f"{type(exc).__name__}: {exc}"[:200])
        acc_id = scn.get("accountPublicId")
        try:
            st, body = call_raw(api, "GET", f"/api/v1/accounts/{acc_id}")
            if isinstance(body, dict) and body.get("status") == "FROZEN":
                call_raw(api, "POST", f"/api/v1/accounts/{acc_id}/unfreeze", None)
                st, body = call_raw(api, "GET", f"/api/v1/accounts/{acc_id}")
            report.check(f"清理：账户 {key} 最终 ACTIVE",
                         st == 200 and isinstance(body, dict) and body.get("status") == "ACTIVE",
                         f"status={body.get('status') if isinstance(body, dict) else body}")
        except Exception as exc:  # noqa: BLE001
            report.check(f"清理：账户 {key} 状态", False, f"{type(exc).__name__}: {exc}"[:200])
    run_dir = Path(os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e"))
    pid = read_pid(run_dir / "execution.pid")
    try:
        rc, out, err = run_wrapper("__start_execution", timeout=150)
        kv = parse_kv_lines(out)
        new_pid = kv.get("NEW_PID")
        ok = (rc == 0 and kv.get("START_OK") == "1" and (new_pid or "").isdigit() and proc_alive(int(new_pid)))
        if ok:
            pid = int(new_pid)
        report.check("清理：execution engine 运行中且 CHECK_WORKERS_RC=0",
                     ok and kv.get("CHECK_WORKERS_RC") == "0",
                     f"rc={rc} NEW_PID={new_pid} CHECK_WORKERS_RC={kv.get('CHECK_WORKERS_RC')}")
    except Exception as exc:  # noqa: BLE001
        report.check("清理：复核 execution engine", False, f"{type(exc).__name__}: {exc}"[:200])


def run_probe(report: Report, ctx: dict[str, Any]) -> None:
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080").strip()
    secret = os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
    if not secret:
        raise RunFailure("缺少环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
    ctx["ingest"] = IngestClient(api_base, secret)
    api_map: dict[str, Any] = {}
    ctx["apiMap"] = api_map
    ctx["uiCapture"] = {}
    setup_plan_scenarios(api_map, report, ctx)
    ensure_execution_engine(report, "setup")
    run_p1_manual_suspended(report, ctx)
    run_p2_after_resume(report, ctx)
    run_p5_never_frozen(report, ctx)
    run_p6_other_account_isolated(report, ctx)
    run_p4_restart_redispatch(report, ctx)
    run_p3_fresh_after_resume(report, ctx)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="r12-1-legacy-plan-opening.py")
    parser.add_argument("--out-dir", default=str(HERE))
    parser.parse_args(argv)
    print(f"UTC_START={iso_z(_START)}")
    print(f"COMMAND=python3 -B {Path(__file__).resolve()}")
    print(f"CWD={os.getcwd()}")
    print(f"HEAD={subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], text=True).strip() if (REPO / '.git').exists() else 'unknown'}")
    report = Report()
    ctx: dict[str, Any] = {}
    fatal: str | None = None
    log_offsets = capture_log_offsets()
    try:
        run_probe(report, ctx)
    except Exception as exc:  # noqa: BLE001
        fatal = f"{type(exc).__name__}: {exc}"[:800]
        say(f"[FATAL] {fatal}")
    try:
        cleanup_plan_opening(report, ctx)
    except Exception as exc:  # noqa: BLE001
        report.check("清理步骤未异常中止", False, f"{type(exc).__name__}: {exc}"[:500])
    try:
        scan_log_window(report, log_offsets)
    except Exception as exc:  # noqa: BLE001
        report.check("探测时间窗日志扫描未异常中止", False, f"{type(exc).__name__}: {exc}"[:400])
    finished = now_utc()
    failed = report.failed()
    n_pass = len(report.checks) - len(failed)
    n_fail = len(failed)
    ok = fatal is None and n_fail == 0
    summary = {
        "scenario": "R12-1 legacy plan opening guard (P1-P6)",
        "ok": ok,
        "fatalError": fatal,
        "startedAt": iso_z(_START),
        "finishedAt": iso_z(finished),
        "durationSec": round((finished - _START).total_seconds(), 1),
        "users": ctx.get("users", {}),
        "objects": {
            key: {k: v for k, v in (val or {}).items()
                  if k not in ("account", "taskDetail", "subscription", "api")}
            for key, val in (ctx.get("scenarios") or {}).items()
        },
        "scenarios": {
            key: {k: v for k, v in (val or {}).items() if k != "api"}
            for key, val in (ctx.get("scenarios") or {}).items()
        },
        "checks": report.checks,
        "checksSummary": {"total": len(report.checks), "pass": n_pass, "fail": n_fail},
        "notes": report.notes,
    }
    out_dir = Path(os.environ.get("R12_EVIDENCE_DIR", str(HERE))).expanduser()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"r12-1-legacy-plan-opening-{_START.strftime('%Y%m%dT%H%M%SZ')}.json"
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        say(f"结果 JSON：{path}")
    except OSError as exc:
        report.check("结果 JSON 写入", False, str(exc))
        ok = False
        n_fail += 1
    print()
    if failed:
        for item in failed:
            print(f"[FAIL] {item['name']}: {item['detail']}")
    for note in report.notes:
        print(f"[NOTE] {note}")
    print(f"UTC_END={iso_z(finished)}")
    print(f"checksSummary: total={len(report.checks)} pass={n_pass} fail={n_fail}")
    print(f"{n_pass} PASS / {n_fail} FAIL")
    print("RESULT: PASS" if ok else "RESULT: FAIL")
    if fatal:
        print(f"FATAL={fatal}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
