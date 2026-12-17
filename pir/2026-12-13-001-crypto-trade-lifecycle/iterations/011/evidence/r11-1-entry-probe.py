#!/usr/bin/env python3
"""R11-1 Stage 4：真实链路入口探测（R11-1 / R11-2 / R11-3 证据）。

经正式 HTTP API 在隔离栈创建独立账户 / 指标 / 策略 / K 线，按三组场景验证第 11 轮：
  R11-1 存量导入（账户 L1–L4）：冻结下首次 GET 列表（按 B1/B3：冻结提交前只读 SQL 已确认
       存量订阅被冻结事务导入为 IMPORTED 暂停交易，首次列表不重复导入、再次查询幂等）、
       导入先行再冻结、GET 列表与冻结并发首次导入。核对账户、交易、订阅、金额、模式、桶、日志；
       解冻未恢复时新鲜信号零新开仓单和成交（计划为带拦截说明的 DRAFT），
       首次恢复后新鲜信号经撮合成交 FILLED；L1 恢复后重复列表查询仍 1 项。
  R11-2 批量恢复候选失效（账户 R1–R4）：交易先开启→冻结→解冻处于暂停；
       R1 resume-by-reason ‖ disable 同交易；R2 同批 A/B 恢复 ‖ 关闭 B；
       R3 连续两次恢复幂等；R4 冻结未解冻恢复被拒，解冻后恢复并新鲜信号 FILLED。
  R11-3 冻结与删除并发（账户 D1–D4，另建独立账户 X 放一笔 NEW 限价挂单对照）：
       D1/D2 仅交易 A；D3/D4 另有开启中的交易 B 且有一笔 NEW 限价挂单。
       核对删除 204/409 与账户 FROZEN 读回、B 暂停与 SUSPENDED 日志、B 挂单 CANCELLED、
       审计「暂停交易 N 个」与实际被暂停交易数一致；X 挂单/账户/交易不受影响；
       探测时间窗内 java.log / execution.log 无 5xx、死锁、锁超时、UnexpectedRollbackException。

竞态用 fire_pair 的交替延迟（0 / 8 毫秒，奇偶轮换）引导；只断言每轮的不变量，
并如实记录实际出现的先后（响应耗时与落库时间戳）。所有轮次的「等 K 线」共用同两个
收盘边界。只通过正式 HTTP API 建数据；只允许通过包装脚本的 ownership 核对 helper
检查 execution engine 状态；不打印或保存任何密钥、口令、令牌；邮箱用 mask_email 脱敏。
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
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

REPO = Path("/root/workspace/projects/trade-pulse")
HERE = Path(__file__).resolve().parent
HELPER = REPO / "scripts/e2e/paper_lifecycle_check.py"
WRAPPER = HERE / "r11-1-entry-probe.sh"
BAR = timedelta(minutes=5)
INTERVAL = "5m"
TASKS_PATH = "/api/v1/trade-tasks"
FREEZE_REASON = "暂停观察（R11 入口探测）"
_START = datetime.now(timezone.utc)

mod = runpy.run_path(str(HELPER), run_name="r11_probe_helpers")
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


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def say(message: str) -> None:
    print(f"{iso_z(now_utc())} {message}", flush=True)


class Report:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []
        self.notes: list[str] = []
        self.discrepancies: list[str] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        entry = {"name": name, "ok": bool(ok), "detail": detail}
        self.checks.append(entry)
        suffix = f": {detail}" if detail else ""
        say(f"[{'PASS' if ok else 'FAIL'}] {name}{suffix}")
        return bool(ok)

    def note(self, message: str) -> None:
        self.notes.append(message)
        say(f"[NOTE] {message}")

    def discrepancy(self, message: str) -> None:
        self.discrepancies.append(message)
        say(f"[DISCREPANCY] {message}")

    def failed(self) -> list[dict[str, Any]]:
        return [c for c in self.checks if not c["ok"]]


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


def risk_lock_error(calls: list[dict[str, Any]]) -> list[str]:
    found = []
    for i, c in enumerate(calls):
        hit = has_lock_or_5xx(int(c["status"]), c.get("body"), c.get("error"))
        if hit:
            found.append(f"[{i}] {hit}")
    return found


def new_symbol(prefix: str = "PIRR") -> str:
    return prefix + "".join(
        secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5)
    ) + "USDT"


# ---------------------------------------------------------------------------
# 对象创建与查询
# ---------------------------------------------------------------------------


def create_account(api: Any, name: str, report: Report, label: str) -> dict[str, Any]:
    status, body = call_raw(api, "POST", "/api/v1/accounts", {
        "category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE",
        "name": name, "cash": "10000",
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.check(
        f"{label} POST /api/v1/accounts 返回 201（PAPER/cash=10000）",
        ok and body.get("status") == "ACTIVE" and body.get("mode") == "PAPER"
        and body.get("category") == "CRYPTO" and body.get("venue") == "BINANCE"
        and as_decimal(body.get("cash"), "cash") == Decimal("10000"),
        f"status={status} body={json.dumps({k: body.get(k) for k in ('publicId','category','mode','venue','status','cash')} if isinstance(body, dict) else body, ensure_ascii=False)[:300]}",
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


def create_indicator(api: Any, name: str, report: Report) -> str:
    status, body = call_raw(api, "POST", "/api/v1/custom-indicators", {
        "name": name, "description": "三期均线（R11 入口探测）", "sourceText": INDICATOR_SOURCE,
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
        f"status={status} body={json.dumps({k: body.get(k) for k in ('publicId','status','name')} if isinstance(body, dict) else body, ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 策略创建失败")
    return body


def ingest(ingest_client: Any, candles: list[dict[str, Any]], report: Report,
           label: str, expect_changed: int | None = None) -> dict[str, Any]:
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
    return body if isinstance(body, dict) else {}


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
        f"{label} POST /api/v1/trade-tasks 返回 201（默认 OFF/enabled=false）",
        ok and body.get("enabled") is False and body.get("status") == "OFF"
        and body.get("executionMode") == "AUTO",
        f"status={status} body={json.dumps({k: body.get(k) for k in ('publicId','enabled','status','executionMode')} if isinstance(body, dict) else body, ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 交易创建失败")
    return body


def enable_trade(api: Any, task_id: str, label: str, report: Report,
                 expect_status: int = 200) -> tuple[int, Any, dict[str, Any] | None]:
    status, body = call_raw(api, "POST", f"{TASKS_PATH}/{task_id}/enable", {})
    task = body.get("task") if isinstance(body, dict) else None
    if expect_status == 200:
        ok = (status == 200 and isinstance(body, dict) and body.get("ok") is True
              and isinstance(task, dict) and task.get("status") == "RUNNING"
              and task.get("enabled") is True and bool(task.get("allocationPublicId"))
              and task.get("pauseReason") is None)
        report.check(
            f"{label} enable 返回 200（ok=true、RUNNING、allocation 非空）",
            ok,
            json.dumps({"status": status, "ok": body.get("ok") if isinstance(body, dict) else None,
                        "failures": body.get("failures") if isinstance(body, dict) else None,
                        "task": {k: task.get(k) for k in ("status", "enabled", "pauseReason", "allocationPublicId")} if isinstance(task, dict) else None},
                       ensure_ascii=False)[:400],
        )
        if not ok:
            raise RunFailure(f"{label} enable 失败")
        return status, body, task
    return status, body, task


def get_task(api: Any, task_id: str) -> dict[str, Any]:
    body = api.get(f"{TASKS_PATH}/{task_id}")
    return body if isinstance(body, dict) else {}


def get_task_raw(api: Any, task_id: str) -> tuple[int, Any]:
    return call_raw(api, "GET", f"{TASKS_PATH}/{task_id}")


def get_logs(api: Any, task_id: str) -> list[dict[str, Any]]:
    page = api.get(f"{TASKS_PATH}/{task_id}/logs?page=0&size=100")
    return [item for item in ((page or {}).get("items") or []) if isinstance(item, dict)]


def log_sort_key(row: dict[str, Any]) -> tuple[Any, Any]:
    try:
        moment = parse_instant(row.get("createdAt"))
    except Exception:  # noqa: BLE001
        moment = datetime.min.replace(tzinfo=timezone.utc)
    return (moment, int(row.get("id") or 0))


def logs_asc(logs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(logs, key=log_sort_key)


def events_asc(logs: list[dict[str, Any]]) -> list[str]:
    return [str(row.get("event")) for row in logs_asc(logs)]


def lifecycle_logs(logs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """仅生命周期日志（排除 /logs 合并进来的 SHADOW_ORDER 行）。"""
    return [row for row in logs_asc(logs) if row.get("refType") != "SHADOW_ORDER"]


def lifecycle_events_asc(logs: list[dict[str, Any]]) -> list[str]:
    return [str(row.get("event")) for row in lifecycle_logs(logs)]


def logs_events(logs: list[dict[str, Any]], event: str) -> list[dict[str, Any]]:
    return [row for row in logs if row.get("event") == event]


def first_event_time(logs: list[dict[str, Any]], event: str) -> datetime | None:
    rows = logs_events(logs, event)
    return parse_instant(rows[0].get("createdAt")) if rows else None


def subscription_for(api: Any, strategy_id: str, instrument_id: str) -> dict[str, Any] | None:
    subs = find_subscriptions(api, strategy_id, instrument_id, INTERVAL)
    if len(subs) != 1:
        return None
    return subscription_evidence(subs[0])


def execution_mode_rows(api: Any, account_id: str) -> list[dict[str, Any]]:
    status, body = call_raw(api, "GET", f"/api/v1/execution-modes/list?accountPublicId={account_id}")
    if status != 200 or not isinstance(body, list):
        return []
    return [row for row in body if isinstance(row, dict)]


def effective_mode_for_instrument(rows: list[dict[str, Any]], instrument_id: str) -> str:
    """按账户 > 策略 > 标的回退解析：精确 instrument 行优先，否则账户级行（strategyId 与
    instrumentId 皆空），否则默认 MANUAL。"""
    exact = [r for r in rows if r.get("instrumentId") == instrument_id]
    if exact:
        return str(exact[0].get("mode"))
    account_rows = [r for r in rows if not r.get("instrumentId") and r.get("strategyId") is None]
    if account_rows:
        return str(account_rows[0].get("mode"))
    return "MANUAL"


def bucket_stats(api: Any, allocation_id: str) -> dict[str, Any]:
    body = api.get(f"/api/v1/strategy-allocations/{allocation_id}/stats")
    return body if isinstance(body, dict) else {}


def get_account_raw(api: Any, account_id: str) -> tuple[int, Any]:
    return call_raw(api, "GET", f"/api/v1/accounts/{account_id}")


def list_tasks_raw(api: Any, account_id: str | None = None) -> tuple[int, Any]:
    if account_id is None:
        path = f"{TASKS_PATH}?page=0&size=20"
    else:
        path = f"{TASKS_PATH}?accountPublicId={account_id}&page=0&size=20"
    return call_raw(api, "GET", path)


def paper_orders(api: Any, account_id: str) -> list[dict[str, Any]]:
    status, body = call_raw(api, "GET", f"/api/v1/paper/orders?accountPublicId={account_id}")
    if status != 200 or not isinstance(body, dict):
        return []
    return [row for row in (body.get("items") or []) if isinstance(row, dict)]


def paper_audits(api: Any, account_id: str) -> list[dict[str, Any]]:
    status, body = call_raw(api, "GET",
                            f"/api/v1/paper/audits?accountPublicId={account_id}&page=0&size=20")
    if status != 200 or not isinstance(body, dict):
        return []
    return [row for row in (body.get("items") or []) if isinstance(row, dict)]


def latest_freeze_audit(api: Any, account_id: str) -> dict[str, Any]:
    audits = paper_audits(api, account_id)
    for row in audits:
        if row.get("action") == "FREEZE":
            return row
    return {}


# ---------------------------------------------------------------------------
# 只读 SQL（隔离库 tradepulse_e2e；连接信息从隔离 env.sh 的 PG_DSN 读取，不输出）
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


def pg_query_rows(sql: str) -> list[dict[str, str]]:
    """只读查询隔离库（docker exec -i tradepulse-paper-e2e-pg psql），返回 list[dict]。"""
    user, dbname = _pg_conn()
    proc = subprocess.run(
        ["docker", "exec", "-i", "tradepulse-paper-e2e-pg", "psql",
         "-U", user, "-d", dbname, "-X", "-v", "ON_ERROR_STOP=1",
         "-tA", "-F", "\t", "-c", sql],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RunFailure(f"只读 SQL 失败（rc={proc.returncode}）")
    rows: list[dict[str, str]] = []
    columns = ["col1", "col2", "col3", "col4", "col5", "col6", "col7", "col8", "col9", "col10"]
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        rows.append({columns[i] if i < len(columns) else f"col{i}": parts[i] for i in range(len(parts))})
    return rows


def db_tasks_for_account(account_public_id: str) -> list[dict[str, str]]:
    safe = str(account_public_id).replace("'", "")
    rows = pg_query_rows(
        "select t.public_id::text, t.origin, t.enabled, "
        "coalesce(t.suspended_reason, ''), t.execution_mode, t.amount::text, "
        "coalesce(sa.public_id::text, '') "
        "from trade_tasks t join accounts a on a.id = t.account_id "
        "left join strategy_allocations sa on sa.id = t.allocation_id "
        f"where a.public_id = '{safe}'::uuid order by t.id"
    )
    keys = ("publicId", "origin", "enabled", "suspendedReason", "executionMode", "amount", "allocationPublicId")
    return [{k: row.get(f"col{i + 1}", "") for i, k in enumerate(keys)} for row in rows]


def db_task_events(task_public_id: str) -> list[str]:
    safe = str(task_public_id).replace("'", "")
    rows = pg_query_rows(
        "select coalesce(string_agg(l.event, ',' order by l.created_at, l.id), '') "
        "from trade_task_logs l join trade_tasks t on t.id = l.trade_task_id "
        f"where t.public_id = '{safe}'::uuid"
    )
    raw = rows[0].get("col1", "") if rows else ""
    return raw.split(",") if raw else []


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


def place_limit_buy(api: Any, account_id: str, instrument_id: str, report: Report,
                    label: str) -> str:
    status, body = call_raw(api, "POST", "/api/v1/paper/orders", {
        "accountPublicId": account_id,
        "instrumentId": instrument_id,
        "side": "BUY",
        "quantity": "1",
        "price": "100",
        "orderType": "LIMIT",
        "limitPrice": "90",
        "direction": "LONG",
        "positionEffect": "OPEN",
        "leverage": 1,
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.check(
        f"{label} 限额 BUY 1 @limit 90 返回 201 且 status=NEW",
        ok and body.get("status") == "NEW" and body.get("orderType") == "LIMIT",
        f"status={status} body={json.dumps({k: body.get(k) for k in ('publicId','side','quantity','price','orderType','limitPrice','status')} if isinstance(body, dict) else body, ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure(f"{label} 限价挂单创建失败")
    return body["publicId"]


def create_legacy_subscription(api: Any, account_id: str, strategy_id: str,
                               instrument_id: str, report: Report,
                               label: str) -> dict[str, Any]:
    status, alloc = call_raw(api, "POST", "/api/v1/strategy-allocations", {
        "accountPublicId": account_id,
        "strategyPublicId": strategy_id,
        "allocatedAmount": "1000",
    })
    alloc_ok = status == 201 and isinstance(alloc, dict) and bool(alloc.get("publicId"))
    report.check(
        f"{label} 存量导入前置：POST /api/v1/strategy-allocations 返回 201（1000）",
        alloc_ok and as_decimal(alloc.get("allocatedAmount"), "allocatedAmount") == Decimal("1000"),
        f"status={status} body={body_text(alloc)[:250]}",
    )
    if not alloc_ok:
        raise RunFailure(f"{label} 资金桶创建失败")
    allocation_public_id = alloc["publicId"]

    status, sub = call_raw(api, "POST", "/api/v1/strategy-subscriptions", {
        "strategyPublicId": strategy_id,
        "instrumentId": instrument_id,
        "interval": INTERVAL,
    })
    sub_ok = status == 201 and isinstance(sub, dict) and bool(sub.get("publicId"))
    report.check(
        f"{label} 存量导入前置：POST /api/v1/strategy-subscriptions 返回 201",
        sub_ok,
        f"status={status} body={body_text(sub)[:250]}",
    )
    if not sub_ok:
        raise RunFailure(f"{label} 订阅创建失败")
    subscription_public_id = sub["publicId"]

    status, patched = call_raw(api, "PATCH", f"/api/v1/strategy-subscriptions/{subscription_public_id}",
                               {"mode": "PAPER", "accountPublicId": account_id})
    patched_exec = (patched.get("execution") if isinstance(patched, dict) else None) or {}
    patch_ok = (status == 200 and isinstance(patched, dict)
                and patched_exec.get("mode") == "PAPER"
                and str(patched_exec.get("accountPublicId")) == str(account_id))
    report.check(
        f"{label} 存量导入前置：PATCH 订阅 mode=PAPER + accountPublicId 返回 200",
        patch_ok,
        json.dumps(subscription_evidence(patched) if isinstance(patched, dict) else patched, ensure_ascii=False)[:350],
    )
    if not patch_ok:
        raise RunFailure(f"{label} 订阅 PATCH 失败")

    status, mode_body = call_raw(api, "PUT", "/api/v1/execution-modes",
                                 {"accountPublicId": account_id, "mode": "AUTO", "acknowledgedRisk": True})
    mode_ok = (status == 200 and isinstance(mode_body, dict)
               and mode_body.get("mode") == "AUTO"
               and str(mode_body.get("accountPublicId")) == str(account_id))
    report.check(
        f"{label} 存量导入前置：PUT /api/v1/execution-modes 账户级 AUTO 返回 200",
        mode_ok,
        f"status={status} body={body_text(mode_body)[:250]}",
    )
    if not mode_ok:
        raise RunFailure(f"{label} 执行模式设置失败")

    return {"allocationPublicId": allocation_public_id, "subscriptionPublicId": subscription_public_id}


# ---------------------------------------------------------------------------
# 并发请求与引擎 helper
# ---------------------------------------------------------------------------


def fire_pair(api: Any, calls: list[tuple[str, str, Any]],
              delayed_idx: int | None, delay_sec: float) -> list[dict[str, Any]]:
    barrier = threading.Barrier(len(calls))
    results: list[dict[str, Any] | None] = [None] * len(calls)
    base = api.base
    access_token = api.access_token
    refresh_token = api.refresh_token
    expires_at = time.time() + 3600.0

    def worker(idx: int, method: str, path: str, payload: Any) -> None:
        client = ApiClient(base)
        client.access_token = access_token
        client.refresh_token = refresh_token
        client.expires_at = expires_at
        try:
            barrier.wait(timeout=10)
            if delayed_idx == idx and delay_sec > 0:
                time.sleep(delay_sec)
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

    threads = [threading.Thread(target=worker, args=(i, m, p, pl), daemon=True)
               for i, (m, p, pl) in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30.0)
    out: list[dict[str, Any]] = []
    for item in results:
        if item is None:
            out.append({"status": 0, "body": None, "error": "request hung (join timeout)", "elapsed": None})
        else:
            out.append(item)
    return out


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


def stop_execution_engine(report: Report) -> str | None:
    """保留第 9 轮辅助函数（本脚本不调用：限价单 90 低于最新收盘 100 不会触发成交，
    引擎持续运行以保持 execution.log 连续）。"""
    rc, out, err = run_wrapper("__stop_execution", timeout=90)
    kv = parse_kv_lines(out)
    old_pid = kv.get("OLD_PID")
    stopped = (rc == 0 and kv.get("STOP_OK") == "1"
               and (old_pid == "missing" or not proc_alive(int(old_pid) if (old_pid or "").isdigit() else -1)))
    report.check(
        "停止 execution engine（ownership 核对）返回 STOP_OK=1 且旧 pid 已退出",
        stopped,
        f"rc={rc} OLD_PID={old_pid} output={(out + err)[:400]}",
    )
    if not stopped:
        raise RunFailure("停止 execution engine 失败")
    return old_pid


def start_execution_engine(report: Report, label: str) -> int | None:
    rc, out, err = run_wrapper("__start_execution", timeout=150)
    kv = parse_kv_lines(out)
    new_pid = kv.get("NEW_PID")
    ok = (rc == 0 and kv.get("START_OK") == "1"
          and (new_pid or "").isdigit() and proc_alive(int(new_pid)))
    report.check(
        f"{label} 恢复/复核 execution engine（START_OK=1、CHECK_WORKERS_RC=0）",
        ok and kv.get("CHECK_WORKERS_RC") == "0",
        f"rc={rc} NEW_PID={new_pid} CHECK_WORKERS_RC={kv.get('CHECK_WORKERS_RC')} output={(out + err)[:500]}",
    )
    if not ok:
        raise RunFailure(f"{label} execution engine 复核失败")
    return int(new_pid) if (new_pid or "").isdigit() else None


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def setup_objects(api: Any, ingest_client: Any, report: Report, ctx: dict[str, Any]) -> None:
    run_tag = _START.strftime("%H%M%S")
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))
    email = f"pir-r11-entry-{_START.strftime('%Y%m%d%H%M%S')}-{suffix}@tradepulse.local"
    password = "Pir-R11-entry-pass-" + secrets.token_hex(8)
    status, _ = api.register(email, password)
    report.check(
        "注册新用户返回 201 且 token 已安装",
        status == 201 and bool(api.access_token) and bool(api.refresh_token),
        f"status={status} email={mask_email(email)}",
    )
    ctx["email_masked"] = mask_email(email)
    ctx["accounts"] = {}
    ctx["tasks"] = {}
    ctx["legacy"] = {}
    ctx["orders"] = {}
    ctx["specs"] = {}

    account_keys = [f"L{i}" for i in range(1, 5)] + [f"R{i}" for i in range(1, 5)] \
        + [f"D{i}" for i in range(1, 5)] + ["X"]
    for key in account_keys:
        acc = create_account(api, f"R11 {key} {run_tag}", report, key)
        ctx["accounts"][key] = acc
    for key in account_keys:
        configure_allocation(api, ctx["accounts"][key], report, key)

    indicator_name = f"PIR11 SMA3 {run_tag} {suffix[:4]}"
    ctx["indicatorPublicId"] = create_indicator(api, indicator_name, report)

    task_labels = (
        ["L1", "L2", "L3", "L4", "R1", "R2-A", "R2-B", "R3", "R4",
         "D1-A", "D2-A", "D3-A", "D3-B", "D4-A", "D4-B", "X"]
    )
    for label in task_labels:
        symbol = new_symbol("PIRR")
        inst = {"symbol": symbol, "instrumentId": f"BINANCE:SPOT:{symbol}"}
        strat = create_strategy(api, f"R11 {label} {symbol} sma3", indicator_name, report, label)
        ctx["specs"][label] = {
            "symbol": symbol,
            "instrumentId": inst["instrumentId"],
            "strategyPublicId": strat["publicId"],
        }

    # 预热 5 根已收盘 5m K 线（close=100），同时创建 16 个新标的
    floor = floor_boundary(now_utc())
    warmup = []
    for label in task_labels:
        inst = ctx["specs"][label]
        for k in range(1, 6):
            warmup.append(make_candle(inst["symbol"], floor - BAR * k, 100))
    ingest(ingest_client, warmup, report, "预热 K 线（每标的 5 根 close=100）",
           expect_changed=len(warmup))


def run_r11_1_pre_boundary(api: Any, report: Report, ctx: dict[str, Any]) -> None:
    """R11-1 L1–L4 的导入/冻结/解冻准备（均在 R/D/X 交易任务创建之前，保证 L1 首次
    未过滤 GET 列表恰 1 项）。解冻后交易停在 PAUSED/ACCOUNT_FROZEN，等边界 A 新鲜信号。"""
    accounts = ctx["accounts"]
    specs = ctx["specs"]
    legacy = ctx["legacy"]
    tasks = ctx["tasks"]

    # ---- L1 冻结下首次列表（按 B1/B3：冻结提交时已有 IMPORTED 暂停交易，首次列表不重复导入） ----
    l1_acc = accounts["L1"]["publicId"]
    l1_strategy = specs["L1"]["strategyPublicId"]
    l1_inst = specs["L1"]["instrumentId"]
    legacy["L1"] = create_legacy_subscription(api, l1_acc, l1_strategy, l1_inst, report, "L1")
    # 冻结前：该账户下尚无任何交易行（遗留订阅未进交易列表）
    l1_db_before_freeze = db_tasks_for_account(l1_acc)
    report.check(
        "L1 冻结前只读 SQL：该账户下尚无交易行（存量订阅未建交易）",
        len(l1_db_before_freeze) == 0,
        json.dumps(l1_db_before_freeze, ensure_ascii=False)[:300],
    )
    freeze_account(api, l1_acc, report, "L1")
    # B1：冻结提交时（尚未访问列表）已有 1 条 IMPORTED 暂停交易
    l1_db_after_freeze = db_tasks_for_account(l1_acc)
    report.check(
        "L1 冻结提交后（未调用列表）只读 SQL 恰 1 条交易：origin=IMPORTED、enabled=true、"
        "suspendedReason=ACCOUNT_FROZEN、executionMode=AUTO、amount=1000、挂原资金桶",
        len(l1_db_after_freeze) == 1
        and l1_db_after_freeze[0].get("origin") == "IMPORTED"
        and l1_db_after_freeze[0].get("enabled") == "t"
        and l1_db_after_freeze[0].get("suspendedReason") == "ACCOUNT_FROZEN"
        and l1_db_after_freeze[0].get("executionMode") == "AUTO"
        and as_decimal(l1_db_after_freeze[0].get("amount"), "db.amount") == Decimal("1000")
        and str(l1_db_after_freeze[0].get("allocationPublicId")) == str(legacy["L1"]["allocationPublicId"]),
        json.dumps(l1_db_after_freeze, ensure_ascii=False)[:400],
    )
    l1_db_task_id = str(l1_db_after_freeze[0].get("publicId")) if len(l1_db_after_freeze) == 1 else ""
    l1_db_events_before_list = db_task_events(l1_db_task_id) if l1_db_task_id else []
    report.check(
        "L1 冻结提交后（未调用列表）只读 SQL 日志序列为 IMPORTED、SUSPENDED",
        l1_db_events_before_list == ["IMPORTED", "SUSPENDED"],
        f"events={l1_db_events_before_list} task={l1_db_task_id}",
    )
    l1_audit_after_freeze = latest_freeze_audit(api, l1_acc)
    l1_audit_detail = str(l1_audit_after_freeze.get("detail") or "")
    l1_audit_m = re.search(r"其中冻结时导入存量订阅 (\d+) 个", l1_audit_detail)
    report.check(
        "L1 冻结审计文案：暂停交易总数含导入（「暂停交易 1 个（解冻后不自动恢复）」+「其中冻结时导入存量订阅 1 个」，M=1）",
        l1_audit_after_freeze.get("action") == "FREEZE"
        and "暂停交易 1 个（解冻后不自动恢复）" in l1_audit_detail
        and "暂停交易 0 个" not in l1_audit_detail
        and l1_audit_m is not None and int(l1_audit_m.group(1)) == 1,
        f"auditDetail={l1_audit_detail[:300]}",
    )
    status, list_body = list_tasks_raw(api, None)  # 首次 GET /api/v1/trade-tasks（未过滤）
    items = (list_body.get("items") if isinstance(list_body, dict) else None) or []
    report.check(
        "L1 冻结后首次 GET /api/v1/trade-tasks 返回 200 且恰 1 项（不重复导入）",
        status == 200 and isinstance(list_body, dict) and len(items) == 1,
        f"status={status} items={len(items)} body={body_text(list_body)[:250]}",
    )
    if len(items) != 1:
        raise RunFailure("L1 首次列表未得到 1 项")
    l1_item = items[0]
    l1_task_id = str(l1_item.get("publicId"))
    report.check(
        "L1 首次列表项即冻结时导入的那条交易：publicId 一致、status=PAUSED、pauseReason=ACCOUNT_FROZEN、"
        "accountStatus=FROZEN、origin=IMPORTED",
        l1_task_id == l1_db_task_id
        and l1_item.get("status") == "PAUSED"
        and l1_item.get("pauseReason") == "ACCOUNT_FROZEN"
        and l1_item.get("accountStatus") == "FROZEN"
        and l1_item.get("origin") == "IMPORTED",
        json.dumps({
            "listPublicId": l1_task_id, "dbPublicId": l1_db_task_id,
            "item": {k: l1_item.get(k) for k in ("status", "pauseReason", "accountStatus", "origin", "enabled")},
        }, ensure_ascii=False)[:400],
    )
    # B3 幂等：再查 1 次列表 + 只读 SQL 复核仍 1 条且日志不变（不新增 IMPORTED/SUSPENDED）
    status2, list_body2 = list_tasks_raw(api, None)
    items2 = (list_body2.get("items") if isinstance(list_body2, dict) else None) or []
    l1_db_after_second_list = db_tasks_for_account(l1_acc)
    l1_db_events_after_second_list = db_task_events(l1_db_task_id) if l1_db_task_id else []
    report.check(
        "L1 再次 GET 列表幂等：返回 200 仍恰 1 项且 publicId 一致；只读 SQL 仍 1 条交易、日志仍为 IMPORTED、SUSPENDED",
        status2 == 200 and isinstance(list_body2, dict) and len(items2) == 1
        and str(items2[0].get("publicId")) == l1_task_id
        and len(l1_db_after_second_list) == 1
        and str(l1_db_after_second_list[0].get("publicId")) == l1_task_id
        and l1_db_events_after_second_list == ["IMPORTED", "SUSPENDED"],
        f"status2={status2} items2={len(items2)} "
        f"dbCount={len(l1_db_after_second_list)} events={l1_db_events_after_second_list}",
    )
    tasks["L1"] = {
        "publicId": l1_task_id, "accountKey": "L1",
        "strategyPublicId": l1_strategy, "instrumentId": l1_inst,
        "allocationPublicId": legacy["L1"]["allocationPublicId"],
    }
    l1_detail = get_task(api, l1_task_id)
    l1_logs = get_logs(api, l1_task_id)
    l1_sub = subscription_for(api, l1_strategy, l1_inst)
    l1_mode = effective_mode_for_instrument(execution_mode_rows(api, l1_acc), l1_inst)
    l1_import_created_at = first_event_time(l1_logs, "IMPORTED")
    report.check(
        "L1 冻结下导入：origin=IMPORTED、enabled=true、pauseReason=ACCOUNT_FROZEN、status=PAUSED、"
        "账户 FROZEN、订阅 ACTIVE、(PAPER)、执行模式 AUTO、金额 1000、挂原资金桶",
        l1_detail.get("origin") == "IMPORTED" and l1_detail.get("enabled") is True
        and l1_detail.get("pauseReason") == "ACCOUNT_FROZEN" and l1_detail.get("status") == "PAUSED"
        and l1_detail.get("accountStatus") == "FROZEN"
        and as_decimal(l1_detail.get("amount"), "amount") == Decimal("1000")
        and str(l1_detail.get("allocationPublicId")) == str(legacy["L1"]["allocationPublicId"])
        and l1_sub is not None and l1_sub.get("status") == "ACTIVE"
        and (l1_sub.get("execution") or {}).get("mode") == "PAPER"
        and l1_mode == "AUTO"
        and l1_detail.get("executionMode") == "AUTO",
        json.dumps({
            "detail": {k: l1_detail.get(k) for k in (
                "origin", "enabled", "status", "pauseReason", "accountStatus",
                "executionMode", "amount", "allocationPublicId")},
            "sub": l1_sub, "mode": l1_mode,
            "expectedAllocation": legacy["L1"]["allocationPublicId"],
        }, ensure_ascii=False)[:600],
    )
    report.check(
        "L1 冻结下导入日志恰为 IMPORTED、SUSPENDED（按时间升序）",
        lifecycle_events_asc(l1_logs) == ["IMPORTED", "SUSPENDED"],
        f"eventsAsc={lifecycle_events_asc(l1_logs)} logs={[(l.get('event'), l.get('createdAt')) for l in lifecycle_logs(l1_logs)]}",
    )
    unfreeze_account(api, l1_acc, report, "L1")
    l1_after_unfreeze = get_task(api, l1_task_id)
    report.check(
        "L1 解冻后（未恢复）仍 enabled=true/PAUSED/ACCOUNT_FROZEN/accountStatus=ACTIVE",
        l1_after_unfreeze.get("enabled") is True and l1_after_unfreeze.get("status") == "PAUSED"
        and l1_after_unfreeze.get("pauseReason") == "ACCOUNT_FROZEN"
        and l1_after_unfreeze.get("accountStatus") == "ACTIVE",
        json.dumps({k: l1_after_unfreeze.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                   ensure_ascii=False),
    )

    # ---- L2 导入先行（RUNNING），再冻结联动 ----
    l2_acc = accounts["L2"]["publicId"]
    l2_strategy = specs["L2"]["strategyPublicId"]
    l2_inst = specs["L2"]["instrumentId"]
    legacy["L2"] = create_legacy_subscription(api, l2_acc, l2_strategy, l2_inst, report, "L2")
    status, list_body = list_tasks_raw(api, l2_acc)
    items = (list_body.get("items") if isinstance(list_body, dict) else None) or []
    report.check(
        "L2 首次 GET 列表（按账户过滤）返回 200 且恰 1 项、导入为 RUNNING",
        status == 200 and len(items) == 1
        and items[0].get("origin") == "IMPORTED" and items[0].get("enabled") is True
        and items[0].get("status") == "RUNNING" and items[0].get("pauseReason") is None
        and items[0].get("accountStatus") == "ACTIVE",
        f"status={status} items={len(items)} first={json.dumps(items[0], ensure_ascii=False)[:350] if items else None}",
    )
    if len(items) != 1:
        raise RunFailure("L2 首次列表未得到 1 项")
    l2_task_id = str(items[0].get("publicId"))
    tasks["L2"] = {
        "publicId": l2_task_id, "accountKey": "L2",
        "strategyPublicId": l2_strategy, "instrumentId": l2_inst,
        "allocationPublicId": legacy["L2"]["allocationPublicId"],
    }
    l2_detail = get_task(api, l2_task_id)
    l2_logs = get_logs(api, l2_task_id)
    l2_sub = subscription_for(api, l2_strategy, l2_inst)
    l2_mode = effective_mode_for_instrument(execution_mode_rows(api, l2_acc), l2_inst)
    report.check(
        "L2 导入先行：交易字段与导入前一致（IMPORTED/RUNNING/金额 1000/原资金桶/订阅 ACTIVE/PAPER/模式 AUTO）、"
        "日志仅 IMPORTED",
        l2_detail.get("origin") == "IMPORTED" and l2_detail.get("enabled") is True
        and l2_detail.get("status") == "RUNNING" and l2_detail.get("pauseReason") is None
        and as_decimal(l2_detail.get("amount"), "amount") == Decimal("1000")
        and str(l2_detail.get("allocationPublicId")) == str(legacy["L2"]["allocationPublicId"])
        and l2_detail.get("executionMode") == "AUTO"
        and l2_sub is not None and l2_sub.get("status") == "ACTIVE"
        and (l2_sub.get("execution") or {}).get("mode") == "PAPER"
        and l2_mode == "AUTO"
        and lifecycle_events_asc(l2_logs) == ["IMPORTED"],
        json.dumps({"detail": {k: l2_detail.get(k) for k in (
            "origin", "enabled", "status", "pauseReason", "executionMode", "amount", "allocationPublicId")},
            "sub": l2_sub, "mode": l2_mode, "eventsAsc": lifecycle_events_asc(l2_logs)}, ensure_ascii=False)[:600],
    )
    freeze_account(api, l2_acc, report, "L2")
    l2_frozen_detail = get_task(api, l2_task_id)
    l2_frozen_logs = get_logs(api, l2_task_id)
    l2_audit = latest_freeze_audit(api, l2_acc)
    report.check(
        "L2 冻结后：交易 enabled=true/PAUSED/ACCOUNT_FROZEN、accountStatus=FROZEN、"
        "日志追加 SUSPENDED、审计含「暂停交易 1 个」",
        l2_frozen_detail.get("enabled") is True and l2_frozen_detail.get("status") == "PAUSED"
        and l2_frozen_detail.get("pauseReason") == "ACCOUNT_FROZEN"
        and l2_frozen_detail.get("accountStatus") == "FROZEN"
        and lifecycle_events_asc(l2_frozen_logs) == ["IMPORTED", "SUSPENDED"]
        and "暂停交易 1 个" in str(l2_audit.get("detail") or ""),
        json.dumps({"detail": {k: l2_frozen_detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                    "eventsAsc": lifecycle_events_asc(l2_frozen_logs),
                    "auditDetail": l2_audit.get("detail")}, ensure_ascii=False)[:600],
    )
    unfreeze_account(api, l2_acc, report, "L2")
    l2_after_unfreeze = get_task(api, l2_task_id)
    report.check(
        "L2 解冻后（未恢复）仍 enabled=true/PAUSED/ACCOUNT_FROZEN/accountStatus=ACTIVE",
        l2_after_unfreeze.get("enabled") is True and l2_after_unfreeze.get("status") == "PAUSED"
        and l2_after_unfreeze.get("pauseReason") == "ACCOUNT_FROZEN"
        and l2_after_unfreeze.get("accountStatus") == "ACTIVE",
        json.dumps({k: l2_after_unfreeze.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                   ensure_ascii=False),
    )

    # ---- L3/L4 并发首次导入对冻结（GET 列表 ‖ POST 冻结） ----
    for idx, label in enumerate(("L3", "L4")):
        acc_id = accounts[label]["publicId"]
        strategy_id = specs[label]["strategyPublicId"]
        inst = specs[label]["instrumentId"]
        legacy[label] = create_legacy_subscription(api, acc_id, strategy_id, inst, report, label)
        delayed_idx = 0 if idx == 0 else 1  # L3: GET 延后 8ms（冻结先行倾向）；L4: 冻结延后 8ms（导入先行倾向）
        calls = [
            ("GET", f"{TASKS_PATH}?accountPublicId={acc_id}&page=0&size=20", None),
            ("POST", f"/api/v1/accounts/{acc_id}/freeze",
             {"reason": FREEZE_REASON, "cancelOpenOrders": True}),
        ]
        results = fire_pair(api, calls, delayed_idx, 0.008)
        lst, fr = results[0], results[1]
        l_status, f_status = int(lst["status"]), int(fr["status"])
        lock_hits = risk_lock_error(results)
        report.check(
            f"{label} 并发首次导入 ‖ 冻结：双方 200 且无 5xx/死锁或锁超时文本",
            not lock_hits and l_status == 200 and f_status == 200,
            f"list={l_status} freeze={f_status} lockHits={lock_hits} "
            f"listElapsed={lst.get('elapsed')} freezeElapsed={fr.get('elapsed')} "
            f"listBody={body_text(lst.get('body'))[:180]} freezeBody={body_text(fr.get('body'))[:180]}",
        )
        if l_status != 200 or f_status != 200:
            raise RunFailure(f"{label} 并发响应不符合预期：list={l_status} freeze={f_status}")
        # 新请求读回账户 FROZEN
        acc_status, acc_body = get_account_raw(api, acc_id)
        report.check(
            f"{label} 并发后新请求读回账户为 FROZEN",
            acc_status == 200 and isinstance(acc_body, dict) and acc_body.get("status") == "FROZEN",
            f"status={acc_status} bodyStatus={acc_body.get('status') if isinstance(acc_body, dict) else acc_body}",
        )
        frozen_at_raw = acc_body.get("frozenAt") if isinstance(acc_body, dict) else None
        # 新请求再次拉列表：该账户下恰 1 个 IMPORTED 交易
        fresh_status, fresh_body = list_tasks_raw(api, acc_id)
        fresh_items = (fresh_body.get("items") if isinstance(fresh_body, dict) else None) or []
        report.check(
            f"{label} 该订阅名下恰 1 个 IMPORTED 交易（并发后新 GET 列表 1 项）",
            fresh_status == 200 and len(fresh_items) == 1
            and fresh_items[0].get("origin") == "IMPORTED" and fresh_items[0].get("accountPublicId") == acc_id,
            f"status={fresh_status} items={len(fresh_items)} body={body_text(fresh_body)[:300]}",
        )
        if len(fresh_items) != 1:
            raise RunFailure(f"{label} 并发导入后列表不是 1 项")
        task_id = str(fresh_items[0].get("publicId"))
        tasks[label] = {
            "publicId": task_id, "accountKey": label,
            "strategyPublicId": strategy_id, "instrumentId": inst,
            "allocationPublicId": legacy[label]["allocationPublicId"],
        }
        detail = get_task(api, task_id)
        logs = get_logs(api, task_id)
        sub = subscription_for(api, strategy_id, inst)
        mode = effective_mode_for_instrument(execution_mode_rows(api, acc_id), inst)
        report.check(
            f"{label} 并发首次导入：enabled=true + ACCOUNT_FROZEN、PAUSED、订阅 ACTIVE/PAPER、AUTO、金额 1000、原资金桶",
            detail.get("origin") == "IMPORTED" and detail.get("enabled") is True
            and detail.get("pauseReason") == "ACCOUNT_FROZEN" and detail.get("status") == "PAUSED"
            and detail.get("accountStatus") == "FROZEN"
            and as_decimal(detail.get("amount"), "amount") == Decimal("1000")
            and str(detail.get("allocationPublicId")) == str(legacy[label]["allocationPublicId"])
            and detail.get("executionMode") == "AUTO"
            and sub is not None and sub.get("status") == "ACTIVE"
            and (sub.get("execution") or {}).get("mode") == "PAPER" and mode == "AUTO",
            json.dumps({"detail": {k: detail.get(k) for k in (
                "origin", "enabled", "status", "pauseReason", "accountStatus", "executionMode", "amount", "allocationPublicId")},
                "sub": sub, "mode": mode}, ensure_ascii=False)[:550],
        )
        report.check(
            f"{label} 并发首次导入日志为 IMPORTED、SUSPENDED（按时间升序）",
            lifecycle_events_asc(logs) == ["IMPORTED", "SUSPENDED"],
            f"eventsAsc={lifecycle_events_asc(logs)} logs={[(l.get('event'), l.get('createdAt')) for l in lifecycle_logs(logs)]}",
        )
        # 实际先后：账户 frozenAt 与 IMPORTED 日志 createdAt 的落库时间比较 + 响应耗时
        import_time = first_event_time(logs, "IMPORTED")
        frozen_time = parse_instant(frozen_at_raw) if frozen_at_raw else None
        order_by_db = "unknown"
        if frozen_time and import_time:
            order_by_db = "freeze-first" if frozen_time < import_time else "list-import-first"
        say(
            f"R11-PROBE {label} order={order_by_db} "
            f"frozenAt={frozen_at_raw} importLogCreatedAt={import_time and iso_z(import_time)} "
            f"listElapsed={lst.get('elapsed')} freezeElapsed={fr.get('elapsed')} "
            f"delayed={'list' if delayed_idx == 0 else 'freeze'} delayMs=8 "
            f"statuses=list:{l_status}/freeze:{f_status}"
        )
        report.note(
            f"{label} 实际先后（落库时间 frozenAt vs IMPORTED.createdAt）：{order_by_db}；"
            f"响应耗时 list={lst.get('elapsed')}s freeze={fr.get('elapsed')}s；"
            f"延迟方={'list' if delayed_idx == 0 else 'freeze'}"
        )
        unfreeze_account(api, acc_id, report, label)
        after_unfreeze = get_task(api, task_id)
        report.check(
            f"{label} 解冻后（未恢复）仍 enabled=true/PAUSED/ACCOUNT_FROZEN/accountStatus=ACTIVE",
            after_unfreeze.get("enabled") is True and after_unfreeze.get("status") == "PAUSED"
            and after_unfreeze.get("pauseReason") == "ACCOUNT_FROZEN"
            and after_unfreeze.get("accountStatus") == "ACTIVE",
            json.dumps({k: after_unfreeze.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                       ensure_ascii=False),
        )


def setup_trade_tasks(api: Any, report: Report, ctx: dict[str, Any]) -> None:
    """创建并开启 R/D/X 的交易任务，并在指定账户放置 NEW 限价挂单。"""
    accounts = ctx["accounts"]
    specs = ctx["specs"]
    tasks = ctx["tasks"]
    run_tag = _START.strftime("%H%M%S")

    task_specs = [
        ("R1", "R1", "R1"), ("R2-A", "R2", "R2-A"), ("R2-B", "R2", "R2-B"),
        ("R3", "R3", "R3"), ("R4", "R4", "R4"),
        ("D1-A", "D1", "D1-A"), ("D2-A", "D2", "D2-A"),
        ("D3-A", "D3", "D3-A"), ("D3-B", "D3", "D3-B"),
        ("D4-A", "D4", "D4-A"), ("D4-B", "D4", "D4-B"),
        ("X", "X", "X"),
    ]
    for label, account_key, spec_label in task_specs:
        inst = specs[spec_label]
        created = create_trade(
            api, accounts[account_key]["publicId"], inst["strategyPublicId"],
            inst["instrumentId"], f"R11 {label} {inst['symbol']} AUTO {run_tag}", report, label,
        )
        tasks[label] = {
            "publicId": created.get("publicId"),
            "accountKey": account_key,
            "strategyPublicId": inst["strategyPublicId"],
            "instrumentId": inst["instrumentId"],
            "allocationPublicId": None,
        }
    for label, account_key, spec_label in task_specs:
        task = tasks[label]
        _, _, view = enable_trade(api, task["publicId"], label, report)
        task["allocationPublicId"] = view.get("allocationPublicId")

    # 限价挂单：X 对照、D3-B/D4-B（冻结时应被撤销）
    ctx["orders"]["X"] = place_limit_buy(
        api, accounts["X"]["publicId"], specs["X"]["instrumentId"], report, "X")
    ctx["orders"]["D3-B"] = place_limit_buy(
        api, accounts["D3"]["publicId"], specs["D3-B"]["instrumentId"], report, "D3-B")
    ctx["orders"]["D4-B"] = place_limit_buy(
        api, accounts["D4"]["publicId"], specs["D4-B"]["instrumentId"], report, "D4-B")

    # X 初始快照（供 R11-3 结束后比对「未改动」）
    x_detail = get_task(api, tasks["X"]["publicId"])
    x_logs = get_logs(api, tasks["X"]["publicId"])
    x_orders = paper_orders(api, accounts["X"]["publicId"])
    x_order = next((o for o in x_orders if o.get("publicId") == ctx["orders"]["X"]), {})
    ctx["xInitial"] = {
        "detail": {k: x_detail.get(k) for k in (
            "enabled", "status", "pauseReason", "accountStatus", "allocationPublicId", "updatedAt")},
        "events": lifecycle_events_asc(x_logs),
        "orderStatus": x_order.get("status"),
    }
    report.check(
        "X 对照初始快照：交易 RUNNING/enabled=true/pauseReason=null、账户 ACTIVE、日志 CREATED→ENABLED、挂单 NEW",
        x_detail.get("enabled") is True and x_detail.get("status") == "RUNNING"
        and x_detail.get("pauseReason") is None and x_detail.get("accountStatus") == "ACTIVE"
        and lifecycle_events_asc(x_logs) == ["CREATED", "ENABLED"]
        and x_order.get("status") == "NEW",
        json.dumps({"detail": ctx["xInitial"]["detail"], "events": ctx["xInitial"]["events"],
                    "orderStatus": x_order.get("status")}, ensure_ascii=False)[:500],
    )


def run_r11_2(api: Any, report: Report, ctx: dict[str, Any]) -> None:
    accounts = ctx["accounts"]
    tasks = ctx["tasks"]

    # 交易先开启（已 enable）→ 冻结 → 解冻，处于暂停
    for key in ("R1", "R2", "R3", "R4"):
        freeze_account(api, accounts[key]["publicId"], report, f"{key} 冻结")
    for key in ("R1", "R2", "R3", "R4"):
        paused_labels = [l for l, t in tasks.items() if t.get("accountKey") == key and l.startswith("R")]
        for label in paused_labels:
            task = tasks[label]
            detail = get_task(api, task["publicId"])
            logs = get_logs(api, task["publicId"])
            report.check(
                f"{label} 冻结后为 enabled=true/PAUSED/ACCOUNT_FROZEN/accountStatus=FROZEN 且有 SUSPENDED 日志",
                detail.get("enabled") is True and detail.get("status") == "PAUSED"
                and detail.get("pauseReason") == "ACCOUNT_FROZEN"
                and detail.get("accountStatus") == "FROZEN"
                and bool(logs_events(logs, "SUSPENDED")),
                json.dumps({"detail": {k: detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                            "eventsAsc": events_asc(logs)}, ensure_ascii=False)[:400],
            )
            task["allocationPublicId"] = detail.get("allocationPublicId") or task.get("allocationPublicId")

    for key in ("R1", "R2", "R3"):
        unfreeze_account(api, accounts[key]["publicId"], report, f"{key} 解冻（未恢复）")
    for key in ("R1", "R2", "R3"):
        for label, task in tasks.items():
            if task.get("accountKey") != key or not label.startswith("R"):
                continue
            detail = get_task(api, task["publicId"])
            report.check(
                f"{label} 解冻后（未恢复）仍 enabled=true/PAUSED/ACCOUNT_FROZEN/accountStatus=ACTIVE",
                detail.get("enabled") is True and detail.get("status") == "PAUSED"
                and detail.get("pauseReason") == "ACCOUNT_FROZEN"
                and detail.get("accountStatus") == "ACTIVE",
                json.dumps({k: detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                           ensure_ascii=False),
            )

    # ---- R1：resume-by-reason ‖ disable(A)，同交易 ----
    r1_acc = accounts["R1"]["publicId"]
    r1_task = tasks["R1"]
    r1_id = r1_task["publicId"]
    calls = [
        ("POST", f"{TASKS_PATH}/resume-by-reason", {"accountPublicId": r1_acc, "reason": "ACCOUNT_FROZEN"}),
        ("POST", f"{TASKS_PATH}/{r1_id}/disable", {"closePositions": False}),
    ]
    results = fire_pair(api, calls, 0, 0.008)  # 奇偶轮换：R1 恢复延后 8ms（关闭先行倾向）
    res, dis = results[0], results[1]
    r_status, d_status = int(res["status"]), int(dis["status"])
    lock_hits = risk_lock_error(results)
    report.check(
        "R1 resume-by-reason ‖ disable 无 5xx / 无死锁或锁超时文本且双方 200",
        not lock_hits and r_status == 200 and d_status == 200,
        f"resume={r_status} disable={d_status} lockHits={lock_hits} "
        f"resumeElapsed={res.get('elapsed')} disableElapsed={dis.get('elapsed')} "
        f"resumeBody={body_text(res.get('body'))[:220]} disableBody={body_text(dis.get('body'))[:180]}",
    )
    if r_status != 200 or d_status != 200:
        raise RunFailure(f"R1 竞态响应不符合预期：resume={r_status} disable={d_status}")
    res_body = res.get("body") if isinstance(res.get("body"), dict) else {}
    resumed = int(res_body.get("resumed", -1))
    failed = res_body.get("failed")
    detail = get_task(api, r1_id)
    logs = get_logs(api, r1_id)
    asc = logs_asc(logs)
    asc_events = [l.get("event") for l in asc]
    resumed_logs = logs_events(logs, "RESUMED")
    disabled_logs = logs_events(logs, "DISABLED")
    sub = subscription_for(api, r1_task["strategyPublicId"], r1_task["instrumentId"])
    mode = effective_mode_for_instrument(execution_mode_rows(api, r1_acc), r1_task["instrumentId"])
    disabled_time = parse_instant(disabled_logs[0].get("createdAt")) if disabled_logs else None
    r1_failures_after_disabled: list[str] = []
    if disabled_time:
        for row in asc:
            ev = row.get("event")
            if ev in ("ENABLED", "RESUMED") and parse_instant(row.get("createdAt")) > disabled_time:
                r1_failures_after_disabled.append(ev)
    if resumed == 0:
        r1_order_desc = "disable先于恢复提交"
        order_ok = (
            not resumed_logs
            and "ENABLED" not in r1_failures_after_disabled
            and "RESUMED" not in r1_failures_after_disabled
        )
    elif resumed == 1:
        r1_order_desc = "恢复先于关闭提交"
        resumed_time = parse_instant(resumed_logs[0].get("createdAt")) if resumed_logs else None
        order_ok = (
            bool(resumed_logs) and disabled_time is not None and resumed_time is not None
            and resumed_time <= disabled_time
            and "ENABLED" not in r1_failures_after_disabled
            and "RESUMED" not in r1_failures_after_disabled
        )
    else:
        r1_order_desc = f"unexpected-resumed={resumed}"
        order_ok = False
    report.check(
        "R1 不变量：resumed∈{0,1} 且与 RESUMED 日志一致、failed=[]、DISABLED 之后无 ENABLED/RESUMED",
        resumed in (0, 1) and isinstance(failed, list) and failed == [] and order_ok
        and bool(disabled_logs),
        json.dumps({"resumed": resumed, "failed": failed, "eventsAsc": asc_events,
                    "resumedLogCount": len(resumed_logs), "disabledLogCount": len(disabled_logs),
                    "afterDisabled": r1_failures_after_disabled},
                   ensure_ascii=False)[:500],
    )
    report.check(
        "R1 终态 OFF/enabled=false/pauseReason=null、订阅 PAUSED/OFF、执行模式 MANUAL",
        detail.get("enabled") is False and detail.get("status") == "OFF"
        and detail.get("pauseReason") is None and detail.get("accountStatus") == "ACTIVE"
        and sub is not None and sub.get("status") == "PAUSED"
        and (sub.get("execution") or {}).get("mode") == "OFF" and mode == "MANUAL",
        json.dumps({"detail": {k: detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                    "sub": sub, "mode": mode}, ensure_ascii=False)[:500],
    )
    say(
        f"R11-PROBE R1 order={r1_order_desc} resumed={resumed} failed={len(failed) if isinstance(failed, list) else 'n/a'} "
        f"resumeElapsed={res.get('elapsed')} disableElapsed={dis.get('elapsed')} eventsAsc={asc_events} "
        f"delayed=resume delayMs=8"
    )
    report.note(
        f"R1 实际先后：{r1_order_desc}（resumed={resumed}，响应耗时 resume={res.get('elapsed')}s "
        f"disable={dis.get('elapsed')}s，延迟方=resume）"
    )

    # ---- R2：resume-by-reason（A/B 两笔暂停）‖ disable(B) ----
    r2_acc = accounts["R2"]["publicId"]
    a_task = tasks["R2-A"]
    b_task = tasks["R2-B"]
    calls = [
        ("POST", f"{TASKS_PATH}/resume-by-reason", {"accountPublicId": r2_acc, "reason": "ACCOUNT_FROZEN"}),
        ("POST", f"{TASKS_PATH}/{b_task['publicId']}/disable", {"closePositions": False}),
    ]
    results = fire_pair(api, calls, 1, 0.008)  # R2 关闭延后 8ms（恢复先行倾向）
    res, dis = results[0], results[1]
    r_status, d_status = int(res["status"]), int(dis["status"])
    lock_hits = risk_lock_error(results)
    report.check(
        "R2 resume-by-reason ‖ disable(B) 无 5xx / 无死锁或锁超时文本且双方 200",
        not lock_hits and r_status == 200 and d_status == 200,
        f"resume={r_status} disable={d_status} lockHits={lock_hits} "
        f"resumeElapsed={res.get('elapsed')} disableElapsed={dis.get('elapsed')} "
        f"resumeBody={body_text(res.get('body'))[:220]}",
    )
    if r_status != 200 or d_status != 200:
        raise RunFailure(f"R2 竞态响应不符合预期：resume={r_status} disable={d_status}")
    res_body = res.get("body") if isinstance(res.get("body"), dict) else {}
    resumed = int(res_body.get("resumed", -1))
    failed = res_body.get("failed")
    a_detail = get_task(api, a_task["publicId"])
    b_detail = get_task(api, b_task["publicId"])
    a_logs = get_logs(api, a_task["publicId"])
    b_logs = get_logs(api, b_task["publicId"])
    a_events = events_asc(a_logs)
    b_events = events_asc(b_logs)
    a_resumed = logs_events(a_logs, "RESUMED")
    b_resumed = logs_events(b_logs, "RESUMED")
    b_disabled = logs_events(b_logs, "DISABLED")
    a_sub = subscription_for(api, a_task["strategyPublicId"], a_task["instrumentId"])
    b_sub = subscription_for(api, b_task["strategyPublicId"], b_task["instrumentId"])
    a_mode = effective_mode_for_instrument(execution_mode_rows(api, r2_acc), a_task["instrumentId"])
    b_mode = effective_mode_for_instrument(execution_mode_rows(api, r2_acc), b_task["instrumentId"])
    b_order_ok = True
    if b_resumed:
        if not b_disabled:
            b_order_ok = False
        else:
            b_order_ok = (parse_instant(b_resumed[0].get("createdAt"))
                          <= parse_instant(b_disabled[0].get("createdAt")))
    else:
        b_order_ok = bool(b_disabled)
    consistency_ok = (resumed in (1, 2)
                      and ((resumed == 2 and bool(b_resumed)) or (resumed == 1 and not b_resumed)))
    report.check(
        "R2 A 一定 RUNNING 且有 RESUMED、订阅 ACTIVE/PAPER、执行模式 AUTO",
        a_detail.get("enabled") is True and a_detail.get("status") == "RUNNING"
        and a_detail.get("pauseReason") is None and a_detail.get("accountStatus") == "ACTIVE"
        and bool(a_resumed)
        and a_sub is not None and a_sub.get("status") == "ACTIVE"
        and (a_sub.get("execution") or {}).get("mode") == "PAPER" and a_mode == "AUTO",
        json.dumps({"detail": {k: a_detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                    "eventsAsc": a_events, "sub": a_sub, "mode": a_mode}, ensure_ascii=False)[:500],
    )
    report.check(
        "R2 B 终态 OFF/enabled=false/pauseReason=null；若有 RESUMED 则在 DISABLED 之前",
        b_detail.get("enabled") is False and b_detail.get("status") == "OFF"
        and b_detail.get("pauseReason") is None
        and bool(b_disabled) and b_order_ok
        and (b_sub is not None and b_sub.get("status") == "PAUSED"
             and (b_sub.get("execution") or {}).get("mode") == "OFF" and b_mode == "MANUAL"),
        json.dumps({"detail": {k: b_detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                    "eventsAsc": b_events, "hasResumedLog": bool(b_resumed),
                    "sub": b_sub, "mode": b_mode}, ensure_ascii=False)[:500],
    )
    report.check(
        "R2 不变量：resumed=1 或 2 且与 B 的 RESUMED 结果一致、failed=[]",
        consistency_ok and isinstance(failed, list) and failed == [] and b_order_ok,
        json.dumps({"resumed": resumed, "failed": failed, "bHasResumed": bool(b_resumed),
                    "aEventsAsc": a_events, "bEventsAsc": b_events}, ensure_ascii=False)[:500],
    )
    r2_order_desc = ("恢复先行：B 先 RESUMED 后被 DISABLED（resumed=2）" if b_resumed
                     else "关闭先于恢复锁定 B：B 被跳过无 RESUMED（resumed=1）")
    say(
        f"R11-PROBE R2 order={r2_order_desc} resumed={resumed} bResumedLog={bool(b_resumed)} "
        f"resumeElapsed={res.get('elapsed')} disableElapsed={dis.get('elapsed')} "
        f"aEventsAsc={a_events} bEventsAsc={b_events} delayed=disable delayMs=8"
    )
    report.note(
        f"R2 实际先后：{r2_order_desc}（resumed={resumed}，响应耗时 resume={res.get('elapsed')}s "
        f"disable={dis.get('elapsed')}s，延迟方=disable）"
    )

    # ---- R3：重复恢复幂等 ----
    r3_acc = accounts["R3"]["publicId"]
    r3_task = tasks["R3"]
    st1, b1 = resume_by_reason_raw(api, r3_acc)
    st2, b2 = resume_by_reason_raw(api, r3_acc)
    b1d = b1 if isinstance(b1, dict) else {}
    b2d = b2 if isinstance(b2, dict) else {}
    r3_detail = get_task(api, r3_task["publicId"])
    r3_logs = get_logs(api, r3_task["publicId"])
    r3_sub = subscription_for(api, r3_task["strategyPublicId"], r3_task["instrumentId"])
    r3_mode = effective_mode_for_instrument(execution_mode_rows(api, r3_acc), r3_task["instrumentId"])
    report.check(
        "R3 连续两次恢复：第一次 resumed=1/failed=[]、第二次 resumed=0/failed=[]、RESUMED 日志仅 1 条",
        st1 == 200 and st2 == 200
        and b1d.get("resumed") == 1 and b1d.get("failed") == []
        and b2d.get("resumed") == 0 and b2d.get("failed") == []
        and len(logs_events(r3_logs, "RESUMED")) == 1,
        json.dumps({"first": {"status": st1, "resumed": b1d.get("resumed"), "failed": b1d.get("failed")},
                    "second": {"status": st2, "resumed": b2d.get("resumed"), "failed": b2d.get("failed")},
                    "eventsAsc": events_asc(r3_logs)}, ensure_ascii=False)[:400],
    )
    report.check(
        "R3 最终 RUNNING/enabled=true/pauseReason=null、订阅 ACTIVE/PAPER、执行模式 AUTO",
        r3_detail.get("enabled") is True and r3_detail.get("status") == "RUNNING"
        and r3_detail.get("pauseReason") is None
        and r3_sub is not None and r3_sub.get("status") == "ACTIVE"
        and (r3_sub.get("execution") or {}).get("mode") == "PAPER" and r3_mode == "AUTO",
        json.dumps({"detail": {k: r3_detail.get(k) for k in ("enabled", "status", "pauseReason")},
                    "sub": r3_sub, "mode": r3_mode}, ensure_ascii=False)[:400],
    )

    # ---- R4：冻结未解冻恢复被拒；解冻后恢复正例 ----
    r4_acc = accounts["R4"]["publicId"]
    r4_task = tasks["R4"]
    before_logs = get_logs(api, r4_task["publicId"])
    before_ids = sorted(int(row.get("id") or 0) for row in before_logs)
    st_rej, body_rej = resume_by_reason_raw(api, r4_acc)
    body_rejd = body_rej if isinstance(body_rej, dict) else {}
    failed_list = body_rejd.get("failed") if isinstance(body_rejd.get("failed"), list) else []
    failed_entry = next((f for f in failed_list if isinstance(f, dict)
                         and str(f.get("publicId")) == str(r4_task["publicId"])), {})
    failure_codes = [str(f.get("code")) for f in (failed_entry.get("failures") or []) if isinstance(f, dict)]
    after_rej_logs = get_logs(api, r4_task["publicId"])
    after_rej_ids = sorted(int(row.get("id") or 0) for row in after_rej_logs)
    r4_rej_detail = get_task(api, r4_task["publicId"])
    report.check(
        "R4 冻结未解冻时恢复被拒：200、resumed=0、failed 含该交易且失败项含 ACCOUNT_FROZEN、"
        "无新增 ENABLED/RESUMED 日志、仍 PAUSED/ACCOUNT_FROZEN",
        st_rej == 200 and int(body_rejd.get("resumed", -1)) == 0
        and bool(failed_entry) and "ACCOUNT_FROZEN" in failure_codes
        and after_rej_ids == before_ids
        and lifecycle_events_asc(after_rej_logs) == ["CREATED", "ENABLED", "SUSPENDED"]
        and r4_rej_detail.get("enabled") is True and r4_rej_detail.get("status") == "PAUSED"
        and r4_rej_detail.get("pauseReason") == "ACCOUNT_FROZEN"
        and r4_rej_detail.get("accountStatus") == "FROZEN",
        json.dumps({"status": st_rej, "resumed": body_rejd.get("resumed"), "failed": failed_list,
                    "eventsAsc": events_asc(after_rej_logs),
                    "detail": {k: r4_rej_detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")}},
                   ensure_ascii=False)[:600],
    )
    unfreeze_account(api, r4_acc, report, "R4 解冻")
    st_ok, body_ok = resume_by_reason_raw(api, r4_acc)
    body_okd = body_ok if isinstance(body_ok, dict) else {}
    r4_detail = get_task(api, r4_task["publicId"])
    r4_logs = get_logs(api, r4_task["publicId"])
    r4_sub = subscription_for(api, r4_task["strategyPublicId"], r4_task["instrumentId"])
    r4_mode = effective_mode_for_instrument(execution_mode_rows(api, r4_acc), r4_task["instrumentId"])
    report.check(
        "R4 解冻后恢复：200、resumed=1、failed=[]、RUNNING/pauseReason=null、日志追加 RESUMED、订阅 ACTIVE/PAPER、模式 AUTO",
        st_ok == 200 and body_okd.get("resumed") == 1 and body_okd.get("failed") == []
        and r4_detail.get("enabled") is True and r4_detail.get("status") == "RUNNING"
        and r4_detail.get("pauseReason") is None and r4_detail.get("accountStatus") == "ACTIVE"
        and lifecycle_events_asc(r4_logs) == ["CREATED", "ENABLED", "SUSPENDED", "RESUMED"]
        and r4_sub is not None and r4_sub.get("status") == "ACTIVE"
        and (r4_sub.get("execution") or {}).get("mode") == "PAPER" and r4_mode == "AUTO",
        json.dumps({"status": st_ok, "resumed": body_okd.get("resumed"), "failed": body_okd.get("failed"),
                    "eventsAsc": events_asc(r4_logs), "detail": {k: r4_detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                    "sub": r4_sub, "mode": r4_mode}, ensure_ascii=False)[:600],
    )


def run_r11_3(api: Any, report: Report, ctx: dict[str, Any]) -> None:
    accounts = ctx["accounts"]
    tasks = ctx["tasks"]
    orders = ctx["orders"]

    # 删除用 API：DELETE /trade-tasks/{id}；冻结 POST /accounts/{id}/freeze
    for idx, key in enumerate(("D1", "D2", "D3", "D4"), start=1):
        acc_id = accounts[key]["publicId"]
        a_task = tasks[f"{key}-A"]
        has_b = key in ("D3", "D4")
        b_task = tasks[f"{key}-B"] if has_b else None
        # 前置：A 开启且无运行记录
        a_before = get_task(api, a_task["publicId"])
        report.check(
            f"{key} 并发前：交易 A 开启（RUNNING/enabled=true/pauseReason=null）且无运行记录",
            a_before.get("enabled") is True and a_before.get("status") == "RUNNING"
            and a_before.get("pauseReason") is None and a_before.get("accountStatus") == "ACTIVE",
            json.dumps({k: a_before.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                       ensure_ascii=False),
        )
        if has_b and b_task is not None:
            b_before = get_task(api, b_task["publicId"])
            b_orders_before = paper_orders(api, acc_id)
            b_order_before = next((o for o in b_orders_before
                                   if o.get("publicId") == orders[f"{key}-B"]), {})
            report.check(
                f"{key} 并发前：交易 B 开启（RUNNING）且挂单为 NEW",
                b_before.get("enabled") is True and b_before.get("status") == "RUNNING"
                and b_before.get("pauseReason") is None
                and b_order_before.get("status") == "NEW",
                json.dumps({"b": {k: b_before.get(k) for k in ("enabled", "status", "pauseReason")},
                            "orderStatus": b_order_before.get("status")}, ensure_ascii=False)[:350],
            )

        # 先 disable(A) 200
        dis_status, dis_body = call_raw(api, "POST", f"{TASKS_PATH}/{a_task['publicId']}/disable",
                                        {"closePositions": False})
        a_disabled = get_task(api, a_task["publicId"]) if dis_status == 200 else {}
        a_disabled_logs = get_logs(api, a_task["publicId"]) if dis_status == 200 else []
        report.check(
            f"{key} 先 disable(A) 返回 200，A 为 OFF/enabled=false/pauseReason=null 且有 DISABLED 日志",
            dis_status == 200 and isinstance(dis_body, dict) and dis_body.get("enabled") is False
            and dis_body.get("status") == "OFF"
            and a_disabled.get("enabled") is False and a_disabled.get("status") == "OFF"
            and a_disabled.get("pauseReason") is None
            and bool(logs_events(a_disabled_logs, "DISABLED")),
            json.dumps({"status": dis_status,
                        "detail": {k: a_disabled.get(k) for k in ("enabled", "status", "pauseReason")},
                        "eventsAsc": events_asc(a_disabled_logs)}, ensure_ascii=False)[:400],
        )
        if dis_status != 200:
            raise RunFailure(f"{key} disable(A) 失败，无法继续删除/冻结并发")

        # DELETE(A) ‖ POST freeze；奇偶轮换延迟
        delayed_idx = 0 if idx % 2 == 1 else 1  # 奇：delete 延后；偶：freeze 延后
        calls = [
            ("DELETE", f"{TASKS_PATH}/{a_task['publicId']}", None),
            ("POST", f"/api/v1/accounts/{acc_id}/freeze",
             {"reason": FREEZE_REASON, "cancelOpenOrders": True}),
        ]
        results = fire_pair(api, calls, delayed_idx, 0.008)
        dele, fr = results[0], results[1]
        del_status, fr_status = int(dele["status"]), int(fr["status"])
        lock_hits = risk_lock_error(results)
        report.check(
            f"{key} DELETE(A) ‖ 冻结：删除 {del_status}/冻结 {fr_status}，无 5xx/死锁或锁超时文本，"
            "冻结 200（绝不 5xx）",
            not lock_hits and fr_status == 200 and del_status in (204, 409),
            f"delete={del_status} freeze={fr_status} lockHits={lock_hits} "
            f"deleteElapsed={dele.get('elapsed')} freezeElapsed={fr.get('elapsed')} "
            f"deleteBody={body_text(dele.get('body'))[:180]} freezeBody={body_text(fr.get('body'))[:180]}",
        )
        if fr_status != 200 or del_status not in (204, 409):
            raise RunFailure(f"{key} 并发响应不符合预期：delete={del_status} freeze={fr_status}")

        # 新请求读回账户 FROZEN
        acc_status, acc_body = get_account_raw(api, acc_id)
        report.check(
            f"{key} 并发后新请求读回账户 FROZEN",
            acc_status == 200 and isinstance(acc_body, dict) and acc_body.get("status") == "FROZEN",
            f"readback status={acc_status} bodyStatus={acc_body.get('status') if isinstance(acc_body, dict) else acc_body} "
            f"freezeBodyStatus={fr.get('body', {}).get('status') if isinstance(fr.get('body'), dict) else None}",
        )

        a_deleted = False
        if del_status == 204:
            probe_status, probe_body = get_task_raw(api, a_task["publicId"])
            report.check(
                f"{key} 删除返回 204 且 A 已不在（新请求 GET 404）",
                probe_status == 404,
                f"getAfterDelete={probe_status} body={body_text(probe_body)[:200]}",
            )
            a_deleted = True
        else:
            a_kept = get_task(api, a_task["publicId"])
            report.check(
                f"{key} 删除返回 409 且 A 仍存在为 enabled=true/PAUSED/ACCOUNT_FROZEN",
                a_kept.get("enabled") is True and a_kept.get("status") == "PAUSED"
                and a_kept.get("pauseReason") == "ACCOUNT_FROZEN",
                json.dumps({k: a_kept.get(k) for k in ("enabled", "status", "pauseReason")},
                           ensure_ascii=False),
            )

        # 审计「暂停交易 N 个」与实际被暂停交易数一致（A 被删则 1，否则 2；D1/D2 无 B 则 0）
        audit = latest_freeze_audit(api, acc_id)
        audit_detail = str(audit.get("detail") or "")
        match = re.search(r"暂停交易 (\d+) 个", audit_detail)
        audit_n = int(match.group(1)) if match else 0
        if has_b:
            expected_n = 1 if a_deleted else 2
        else:
            expected_n = 0
        report.check(
            f"{key} 冻结审计「暂停交易 N 个」N={audit_n} 与实际被暂停交易数 {expected_n} 一致"
            f"（A 被删则 1，否则 2；{'有 B' if has_b else '仅 A 已关闭'}）",
            audit_n == expected_n and bool(audit_detail),
            f"auditAction={audit.get('action')} detail={audit_detail[:300]} aDeleted={a_deleted}",
        )

        if has_b and b_task is not None:
            b_after = get_task(api, b_task["publicId"])
            b_logs = get_logs(api, b_task["publicId"])
            b_orders_after = paper_orders(api, acc_id)
            b_order_after = next((o for o in b_orders_after
                                  if o.get("publicId") == orders[f"{key}-B"]), {})
            report.check(
                f"{key} B 为 enabled=true/PAUSED/ACCOUNT_FROZEN/accountStatus=FROZEN 且有 SUSPENDED 日志",
                b_after.get("enabled") is True and b_after.get("status") == "PAUSED"
                and b_after.get("pauseReason") == "ACCOUNT_FROZEN"
                and b_after.get("accountStatus") == "FROZEN"
                and bool(logs_events(b_logs, "SUSPENDED")),
                json.dumps({"detail": {k: b_after.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                            "eventsAsc": events_asc(b_logs)}, ensure_ascii=False)[:450],
            )
            report.check(
                f"{key} B 的 NEW 限价挂单已 CANCELLED",
                b_order_after.get("status") == "CANCELLED",
                json.dumps({k: b_order_after.get(k) for k in ("publicId", "status", "orderType", "limitPrice")},
                           ensure_ascii=False)[:300],
            )

        # 如实记录先后信息
        outcome = "delete=204（A 已不在）" if a_deleted else "freeze 先暂停 A → delete=409（A 保持 PAUSED/ACCOUNT_FROZEN）"
        order_by_elapsed = "delete-returned-first" if (dele.get("elapsed") or 0) < (fr.get("elapsed") or 0) \
            else "freeze-returned-first"
        say(
            f"R11-PROBE {key} outcome={outcome} delete={del_status} freeze={fr_status} "
            f"deleteElapsed={dele.get('elapsed')} freezeElapsed={fr.get('elapsed')} "
            f"elapsedOrder={order_by_elapsed} delayed={'delete' if delayed_idx == 0 else 'freeze'} delayMs=8 "
            f"auditN={audit_n} expectedN={expected_n} aDeleted={a_deleted}"
        )
        report.note(
            f"{key} 实际结果：{outcome}；响应耗时 delete={dele.get('elapsed')}s freeze={fr.get('elapsed')}s"
            f"（延迟方={'delete' if delayed_idx == 0 else 'freeze'}）；审计暂停数={audit_n}"
        )
        if a_deleted:
            a_task["deleted"] = True

    # X 跨账户对照：全部 D 轮结束后仍保持原样
    x_detail = get_task(api, tasks["X"]["publicId"])
    x_logs = get_logs(api, tasks["X"]["publicId"])
    x_orders = paper_orders(api, accounts["X"]["publicId"])
    x_order = next((o for o in x_orders if o.get("publicId") == orders["X"]), {})
    x_acc_status, x_acc_body = get_account_raw(api, accounts["X"]["publicId"])
    x_now = {
        "detail": {k: x_detail.get(k) for k in (
            "enabled", "status", "pauseReason", "accountStatus", "allocationPublicId", "updatedAt")},
        "events": events_asc(x_logs),
        "orderStatus": x_order.get("status"),
    }
    report.check(
        "X 跨账户对照：挂单仍 NEW、账户 ACTIVE、交易 enabled=true/RUNNING/pauseReason=null 未改动、日志无 SUSPENDED",
        x_order.get("status") == "NEW"
        and x_acc_status == 200 and isinstance(x_acc_body, dict) and x_acc_body.get("status") == "ACTIVE"
        and x_detail.get("enabled") is True and x_detail.get("status") == "RUNNING"
        and x_detail.get("pauseReason") is None
        and not logs_events(x_logs, "SUSPENDED")
        and x_now["detail"] == ctx["xInitial"]["detail"]
        and x_now["events"] == ctx["xInitial"]["events"],
        json.dumps({"accountStatus": x_acc_body.get("status") if isinstance(x_acc_body, dict) else x_acc_body,
                    "orderStatus": x_order.get("status"), "before": ctx["xInitial"], "after": x_now},
                   ensure_ascii=False)[:650],
    )


def common_fill_checks(api: Any, report: Report, ctx: dict[str, Any], label: str,
                       task: dict[str, Any], acc_id: str) -> dict[str, Any]:
    """恢复后新鲜信号成交的一组检查（用于 L1–L4 与 R4），返回快照摘要。"""
    snap = snapshot(api, task["publicId"])
    orders = snap["orders"]["items"]
    fills = snap["fills"]["items"]
    positions = snap["positions"]["items"]
    order = next((o for o in orders if o.get("status") == "FILLED"), {})
    fill = fills[0] if fills else {}
    position = positions[0] if positions else {}
    cash = account_cash(api, acc_id)
    stats = bucket_stats(api, task["allocationPublicId"]) if task.get("allocationPublicId") else {}
    plan = next((p for p in snap["plans"]["items"] if p.get("status") == "EXECUTED"), {})
    report.check(
        f"{label} 恢复后新鲜信号成交：计划 EXECUTED、唯一订单 FILLED、恰好 1 笔成交与 1 条持仓",
        bool(plan) and snap["orders"]["total"] == 1 and len(orders) == 1 and order.get("status") == "FILLED"
        and snap["fills"]["total"] == 1 and snap["positions"]["total"] == 1
        and plan.get("orderPublicId") == order.get("publicId"),
        f"plans={snap['plans']['total']} orders={[o.get('status') for o in orders]} "
        f"fills={snap['fills']['total']} positions={snap['positions']['total']} "
        f"planOrder={plan.get('orderPublicId')} order={order.get('publicId')}",
    )
    report.check(
        f"{label} 成交订单属性：autoExecuted=true / PAPER / BUY / LONG / OPEN / 归属本账户",
        order.get("autoExecuted") is True and order.get("mode") == "PAPER"
        and order.get("side") == "BUY" and order.get("direction") == "LONG"
        and order.get("positionEffect") == "OPEN"
        and str(order.get("accountPublicId")) == str(acc_id)
        and order.get("instrumentId") == task["instrumentId"],
        json.dumps({k: order.get(k) for k in (
            "publicId", "status", "autoExecuted", "mode", "side",
            "direction", "positionEffect", "accountPublicId", "instrumentId")},
            ensure_ascii=False)[:500],
    )
    fill_qty = as_decimal(fill.get("quantity"), "fill.quantity") if fill else Decimal("0")
    fill_price = as_decimal(fill.get("price"), "fill.price") if fill else Decimal("0")
    order_qty = as_decimal(order.get("quantity"), "order.quantity") if order else Decimal("0")
    order_price = as_decimal(order.get("price"), "order.price") if order else Decimal("0")
    report.check(
        f"{label} 成交记录归属订单且数量价格一致",
        bool(fill) and str(fill.get("orderPublicId")) == str(order.get("publicId"))
        and fill_qty == order_qty and fill_price == order_price,
        f"fillOrder={fill.get('orderPublicId')} order={order.get('publicId')} "
        f"fillQty={dec_text(fill_qty)} orderQty={dec_text(order_qty)} "
        f"fillPrice={dec_text(fill_price)} orderPrice={dec_text(order_price)}",
    )
    pos_qty = as_decimal(position.get("quantity"), "position.quantity") if position else Decimal("0")
    report.check(
        f"{label} 持仓归属本交易资金桶且数量=成交数量",
        bool(position) and str(position.get("allocationPublicId")) == str(task["allocationPublicId"])
        and position.get("instrumentId") == task["instrumentId"]
        and pos_qty == fill_qty and pos_qty > 0,
        json.dumps({k: position.get(k) for k in (
            "instrumentId", "quantity", "avgPrice", "side", "allocationPublicId", "margin")},
            ensure_ascii=False)[:400] + f" expectedAllocation={task['allocationPublicId']}",
    )
    used = Decimal(str(stats.get("usedAmount"))) if stats.get("usedAmount") is not None else None
    report.check(
        f"{label} 资金桶统计归属正确：ordersCount>=1、allocatedAmount=1000、usedAmount=qty×avgPrice",
        str(stats.get("publicId")) == str(task["allocationPublicId"])
        and int(stats.get("ordersCount", -1)) >= 1
        and Decimal(str(stats.get("allocatedAmount"))) == Decimal("1000")
        and used is not None
        and abs(used - pos_qty * as_decimal(position.get("avgPrice"), "position.avgPrice")) <= BUCKET_TOLERANCE,
        json.dumps({k: stats.get(k) for k in ("publicId", "allocatedAmount", "usedAmount", "ordersCount")},
                   ensure_ascii=False)[:400],
    )
    margin = position.get("margin") if position else None
    margin_val = Decimal(str(margin)) if margin not in (None, "") else Decimal("0")
    delta = cash + margin_val - Decimal("10000")
    report.check(
        f"{label} 账务恒等式 cash + margin == 10000（容差 1e-8）且现金已变化",
        abs(delta) <= AMOUNT_TOLERANCE and cash < Decimal("10000"),
        f"cash={dec_text(cash)} margin={margin} delta={delta}",
    )
    return {
        "plans": snap["plans"]["total"], "orders": [o.get("status") for o in orders],
        "fills": snap["fills"]["total"], "positions": snap["positions"]["total"],
        "cash": dec_text(cash), "margin": margin,
    }


def run_boundary_phase(api: Any, ingest_client: Any, report: Report, ctx: dict[str, Any]) -> None:
    accounts = ctx["accounts"]
    specs = ctx["specs"]
    tasks = ctx["tasks"]

    # ---- 边界 A：暂停期新鲜信号（L1–L4） ----
    now = now_utc()
    boundary_a = floor_boundary(now) + BAR
    if boundary_a <= now:
        boundary_a += BAR
    bar_open_a = boundary_a - BAR
    wait_seconds = max(0.0, (boundary_a + timedelta(seconds=2) - now_utc()).total_seconds())
    say(f"[wait] 等待 {wait_seconds:.0f}s 到 {iso_z(boundary_a)}（暂停期新鲜信号 bar 收盘，L1–L4 共用）")
    if wait_seconds > 0:
        time.sleep(wait_seconds)
    candles_a = []
    for key in ("L1", "L2", "L3", "L4"):
        inst = specs[key]
        candles_a.append(make_candle(inst["symbol"], bar_open_a, 112))
    ingest(ingest_client, candles_a, report, "暂停期新鲜信号 bar（close=112, L1–L4 共用边界）",
           expect_changed=len(candles_a))

    # 等 runner 写信号 + Java 轮询器处理
    deadline = time.time() + 90.0
    seen = {key: False for key in ("L1", "L2", "L3", "L4")}
    while time.time() < deadline and not all(seen.values()):
        for key in seen:
            if seen[key]:
                continue
            snap = snapshot(api, tasks[key]["publicId"])
            if snap["signals"]["total"] >= 1 and snap["plans"]["total"] >= 1:
                seen[key] = True
        time.sleep(1.0)
    time.sleep(5.0)
    for key in ("L1", "L2", "L3", "L4"):
        task = tasks[key]
        acc_id = accounts[key]["publicId"]
        acc_status, acc_body = get_account_raw(api, acc_id)
        account_status = str(acc_body.get("status") or "") if isinstance(acc_body, dict) else ""
        cash_before = account_cash(api, acc_id)
        snap = snapshot(api, task["publicId"])
        plans = snap["plans"]["items"]
        plan_states = [(p.get("status"), p.get("executionNote")) for p in plans]
        allowed_prefixes = ("账户已冻结", "交易未开启或已暂停", "交易已暂停")
        blocked_plans = (
            snap["plans"]["total"] >= 1
            and all(
                p.get("status") == "DRAFT"
                and any(str(p.get("executionNote") or "").startswith(pref) for pref in allowed_prefixes)
                for p in plans
            )
            and not any(p.get("status") in ("APPROVED", "EXECUTED") for p in plans)
        )
        report.check(
            f"{key} 解冻未恢复暂停期新鲜信号：计划全部为带拦截说明的 DRAFT（无 APPROVED/EXECUTED）、"
            "订单/成交/持仓均为 0、现金 10000",
            snap["orders"]["total"] == 0 and snap["fills"]["total"] == 0
            and snap["positions"]["total"] == 0 and cash_before == Decimal("10000")
            and blocked_plans,
            f"signals={snap['signals']['total']} plans={snap['plans']['total']} "
            f"planStates={plan_states} accountStatus={account_status} orders={snap['orders']['total']} "
            f"fills={snap['fills']['total']} positions={snap['positions']['total']} "
            f"cash={dec_text(cash_before)}",
        )
        say(
            f"R11-PROBE {key}-paused signals={snap['signals']['total']} "
            f"plans={snap['plans']['total']}({[p.get('status') for p in plans]}) "
            f"orders={snap['orders']['total']} fills={snap['fills']['total']} "
            f"positions={snap['positions']['total']} cash={dec_text(cash_before)}"
        )

    # 显式恢复 L1–L4（resume-by-reason）
    for key in ("L1", "L2", "L3", "L4"):
        task = tasks[key]
        acc_id = accounts[key]["publicId"]
        st, body = resume_by_reason_raw(api, acc_id)
        body_d = body if isinstance(body, dict) else {}
        detail = get_task(api, task["publicId"])
        logs = get_logs(api, task["publicId"])
        sub = subscription_for(api, task["strategyPublicId"], task["instrumentId"])
        mode = effective_mode_for_instrument(execution_mode_rows(api, acc_id), task["instrumentId"])
        resumed_logs = logs_events(logs, "RESUMED")
        task["allocationPublicId"] = detail.get("allocationPublicId") or task.get("allocationPublicId")
        report.check(
            f"{key} resume-by-reason 返回 200、resumed=1、failed=[]、RUNNING、日志追加 RESUMED（"
            "IMPORTED→SUSPENDED→RESUMED）",
            st == 200 and body_d.get("resumed") == 1 and body_d.get("failed") == []
            and detail.get("enabled") is True and detail.get("status") == "RUNNING"
            and detail.get("pauseReason") is None and detail.get("accountStatus") == "ACTIVE"
            and lifecycle_events_asc(logs) == ["IMPORTED", "SUSPENDED", "RESUMED"]
            and bool(resumed_logs) and "恢复交易运行" in str(resumed_logs[0].get("message") or ""),
            json.dumps({"status": st, "resumed": body_d.get("resumed"), "failed": body_d.get("failed"),
                        "eventsAsc": lifecycle_events_asc(logs),
                        "detail": {k: detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")}},
                       ensure_ascii=False)[:500],
        )
        report.check(
            f"{key} 恢复后订阅 ACTIVE/PAPER、执行模式 AUTO",
            sub is not None and sub.get("status") == "ACTIVE"
            and (sub.get("execution") or {}).get("mode") == "PAPER" and mode == "AUTO",
            json.dumps({"sub": sub, "mode": mode}, ensure_ascii=False)[:400],
        )

    # ---- 边界 B：恢复后新鲜信号（L1–L4、R4）与 R1 新鲜信号零订单 ----
    now = now_utc()
    boundary_b = floor_boundary(now) + BAR
    if boundary_b <= now:
        boundary_b += BAR
    bar_open_b = boundary_b - BAR
    wait_seconds = max(0.0, (boundary_b + timedelta(seconds=2) - now_utc()).total_seconds())
    say(f"[wait] 等待 {wait_seconds:.0f}s 到 {iso_z(boundary_b)}（恢复后新鲜信号 bar 收盘，共用边界）")
    if wait_seconds > 0:
        time.sleep(wait_seconds)
    fill_keys = ["L1", "L2", "L3", "L4"]
    candles_b = []
    for key in fill_keys + ["R4", "R1"]:
        inst = specs[key]
        candles_b.append(make_candle(inst["symbol"], bar_open_b, 115))
    ingest(ingest_client, candles_b, report,
           "恢复后新鲜信号 bar（close=115, L1–L4/R4 成交，R1 零订单检查共用边界）",
           expect_changed=len(candles_b))

    wait_labels = fill_keys + ["R4"]
    deadline = time.time() + 120.0
    filled_seen = {label: False for label in wait_labels}
    while time.time() < deadline and not all(filled_seen.values()):
        for label in wait_labels:
            if filled_seen[label]:
                continue
            task = tasks[label]
            snap = snapshot(api, task["publicId"])
            if (snap["orders"]["total"] >= 1
                    and any(o.get("status") == "FILLED" for o in snap["orders"]["items"])
                    and snap["fills"]["total"] >= 1
                    and snap["positions"]["total"] >= 1):
                filled_seen[label] = True
        time.sleep(1.5)
    for label in wait_labels:
        task = tasks[label]
        acc_id = accounts[task["accountKey"]]["publicId"]
        summary = common_fill_checks(api, report, ctx, label, task, acc_id)
        say(
            f"R11-PROBE {label}-resumed plans={summary['plans']} orders={summary['orders']} "
            f"fills={summary['fills']} positions={summary['positions']} "
            f"cash={summary['cash']} margin={summary['margin']}"
        )

    # L1：成交后再 GET 列表两次仍是 1 项（按账户过滤，幂等无重复导入）
    for n in (1, 2):
        st_l, body_l = list_tasks_raw(api, accounts["L1"]["publicId"])
        items_l = (body_l.get("items") if isinstance(body_l, dict) else None) or []
        report.check(
            f"L1 恢复成交后第 {n} 次 GET 列表仍是 1 项（幂等）",
            st_l == 200 and len(items_l) == 1
            and str(items_l[0].get("publicId")) == str(tasks["L1"]["publicId"]),
            f"status={st_l} items={len(items_l)} ids={[i.get('publicId') for i in items_l]}",
        )

    # R1：关闭后新鲜信号零订单/零成交/零持仓、现金 10000、交易仍 OFF
    time.sleep(8.0)
    r1_task = tasks["R1"]
    r1_acc = accounts["R1"]["publicId"]
    snap_r1 = snapshot(api, r1_task["publicId"])
    r1_detail = get_task(api, r1_task["publicId"])
    r1_cash = account_cash(api, r1_acc)
    report.check(
        "R1 关闭后新鲜信号零订单零成交零持仓、现金 10000、交易仍 OFF",
        snap_r1["orders"]["total"] == 0 and snap_r1["fills"]["total"] == 0
        and snap_r1["positions"]["total"] == 0
        and r1_cash == Decimal("10000")
        and r1_detail.get("enabled") is False and r1_detail.get("status") == "OFF"
        and r1_detail.get("pauseReason") is None,
        f"signals={snap_r1['signals']['total']} plans={snap_r1['plans']['total']} "
        f"orders={snap_r1['orders']['total']} fills={snap_r1['fills']['total']} "
        f"positions={snap_r1['positions']['total']} cash={dec_text(r1_cash)} "
        f"detail={json.dumps({k: r1_detail.get(k) for k in ('enabled', 'status', 'pauseReason')}, ensure_ascii=False)}",
    )
    say(
        f"R11-PROBE R1-zero signals={snap_r1['signals']['total']} plans={snap_r1['plans']['total']} "
        f"orders={snap_r1['orders']['total']} fills={snap_r1['fills']['total']} "
        f"positions={snap_r1['positions']['total']} cash={dec_text(r1_cash)}"
    )


def cleanup(report: Report, ctx: dict[str, Any]) -> None:
    api = ctx.get("api")
    say("== 清理 ==")
    if api is not None:
        accounts = ctx.get("accounts") or {}
        tasks = ctx.get("tasks") or {}
        orders = ctx.get("orders") or {}
        # 1) 取消本轮自己创建的仍 NEW 的限价挂单（D3-B/D4-B 已由冻结撤销，X 应仍 NEW）
        for label, order_id in orders.items():
            if not order_id:
                continue
            acc_key = "X" if label == "X" else label.split("-")[0]
            acc_id = accounts[acc_key]["publicId"]
            rows = paper_orders(api, acc_id)
            row = next((o for o in rows if o.get("publicId") == order_id), {})
            if row.get("status") == "NEW":
                st, body = call_raw(api, "POST", f"/api/v1/paper/orders/{order_id}/cancel", None)
                report.check(
                    f"清理：取消 {label} 账户 NEW 限价挂单返回 200/CANCELLED",
                    st == 200 and isinstance(body, dict) and body.get("status") == "CANCELLED",
                    f"status={st} orderStatus={body.get('status') if isinstance(body, dict) else body}",
                )
            else:
                report.check(
                    f"清理：{label} 挂单已非 NEW（无需取消）",
                    row.get("status") == "CANCELLED",
                    f"status={row.get('status')} body={body_text(row)[:200]}",
                )
        # 2) 关闭全部本脚本创建且仍开启的交易
        for label, task in tasks.items():
            tid = task.get("publicId")
            if not tid:
                continue
            try:
                if task.get("deleted"):
                    st, body = get_task_raw(api, tid)
                    report.check(
                        f"清理：交易 {label} 已删除（GET 404，无需关闭）",
                        st == 404,
                        f"getStatus={st}",
                    )
                    continue
                detail = get_task(api, tid)
                if detail.get("enabled") is False and detail.get("status") == "OFF":
                    report.check(
                        f"清理：交易 {label} 已处于 OFF",
                        True,
                        f"status={detail.get('status')} enabled={detail.get('enabled')}",
                    )
                    continue
                st, body = call_raw(api, "POST", f"{TASKS_PATH}/{tid}/disable",
                                    {"closePositions": False})
                after = get_task(api, tid)
                report.check(
                    f"清理：关闭交易 {label} 后 OFF/enabled=false/pauseReason=null",
                    st == 200 and isinstance(body, dict) and body.get("enabled") is False
                    and after.get("enabled") is False and after.get("status") == "OFF"
                    and after.get("pauseReason") is None,
                    f"status={st} after={after.get('status')}/{after.get('enabled')}/{after.get('pauseReason')}",
                )
            except Exception as exc:  # noqa: BLE001
                report.check(f"清理：关闭交易 {label}", False, f"{type(exc).__name__}: {exc}"[:250])
        # 3) 解冻全部仍冻结的账户，最终均 ACTIVE
        for key, acc in accounts.items():
            aid = acc.get("publicId") if isinstance(acc, dict) else acc
            if not aid:
                continue
            try:
                st, body = call_raw(api, "GET", f"/api/v1/accounts/{aid}")
                if isinstance(body, dict) and body.get("status") == "FROZEN":
                    ust, ubody = call_raw(api, "POST", f"/api/v1/accounts/{aid}/unfreeze", None)
                    report.check(
                        f"清理：解冻账户 {key} 返回 200/ACTIVE",
                        ust == 200 and isinstance(ubody, dict) and ubody.get("status") == "ACTIVE",
                        f"status={ust}",
                    )
                    st, body = call_raw(api, "GET", f"/api/v1/accounts/{aid}")
                report.check(
                    f"清理：账户 {key} 最终 ACTIVE",
                    st == 200 and isinstance(body, dict) and body.get("status") == "ACTIVE",
                    f"status={body.get('status') if isinstance(body, dict) else body}",
                )
            except Exception as exc:  # noqa: BLE001
                report.check(f"清理：账户 {key} 状态", False, f"{type(exc).__name__}: {exc}"[:250])

    # 4) execution engine：本脚本未停止引擎，仅通过包装脚本 __start_execution 复核运行与归属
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
            "清理：execution engine 运行中且 CHECK_WORKERS_RC=0",
            ok and kv.get("CHECK_WORKERS_RC") == "0",
            f"rc={rc} NEW_PID={new_pid} CHECK_WORKERS_RC={kv.get('CHECK_WORKERS_RC')} output={(out + err)[:500]}",
        )
        if ok:
            pid = int(new_pid)
    except Exception as exc:  # noqa: BLE001
        report.check("清理：复核 execution engine", False, f"{type(exc).__name__}: {exc}"[:250])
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


def capture_log_offsets() -> dict[str, Any]:
    run_dir = Path(os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e"))
    java_log = Path(os.environ.get("JAVA_LOG_PATH", str(run_dir / "java.log")))
    exec_log = run_dir / "execution.log"
    offsets: dict[str, Any] = {"java": (java_log, java_log.stat().st_size if java_log.is_file() else 0),
                               "execution": (exec_log, exec_log.stat().st_size if exec_log.is_file() else 0)}
    return offsets


def scan_log_window(report: Report, offsets: dict[str, Any]) -> None:
    hits: list[str] = []
    stats: list[str] = []
    for label, (path, offset) in offsets.items():
        if not path.is_file():
            stats.append(f"{label}=missing")
            continue
        size = path.stat().st_size
        start = offset if size >= offset else 0  # 若被截断则扫全文件
        with path.open("rb") as fh:
            fh.seek(start)
            text = fh.read().decode("utf-8", errors="replace")
        lowered = text.lower()
        stats.append(f"{label}[{start}:{size}]=bytes:{len(text.encode('utf-8'))}")
        for pat in LOCK_ERROR_PATTERNS:
            if pat in lowered:
                hits.append(f"{label}:{pat}")
        for pat in (r"status[=: ]+5\d{2}\b", r"HTTP [^\"\n]* 5\d\d\b", r"\b5\d\d (?:INTERNAL_SERVER_ERROR|BAD_GATEWAY|SERVICE_UNAVAILABLE)\b"):
            if re.search(pat, text, re.IGNORECASE):
                hits.append(f"{label}:5xx-text:{pat}")
    report.check(
        "探测时间窗内 java.log 与 execution.log 无 5xx、死锁、锁超时、UnexpectedRollbackException、rollback-only 文本",
        not hits,
        f"{' '.join(stats)} hits={sorted(set(hits))}",
    )


def run_probe(report: Report, ctx: dict[str, Any]) -> None:
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080").strip()
    secret = os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
    if not secret:
        raise RunFailure("缺少环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
    api = ApiClient(api_base)
    ingest_client = IngestClient(api_base, secret)

    setup_objects(api, ingest_client, report, ctx)
    ctx["api"] = api
    ctx["ingest"] = ingest_client

    run_r11_1_pre_boundary(api, report, ctx)
    setup_trade_tasks(api, report, ctx)
    run_r11_2(api, report, ctx)
    run_r11_3(api, report, ctx)
    run_boundary_phase(api, ingest_client, report, ctx)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="r11-1-entry-probe.py")
    parser.add_argument("--out-dir", default=str(HERE))
    parser.add_argument("--output", default="")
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
        cleanup(report, ctx)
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
    print()
    if failed:
        for item in failed:
            print(f"[FAIL] {item['name']}: {item['detail']}")
    for note in report.notes:
        print(f"[NOTE] {note}")
    for item in report.discrepancies:
        print(f"[DISCREPANCY] {item}")
    print(f"UTC_END={iso_z(finished)}")
    print(f"checksSummary: total={len(report.checks)} pass={n_pass} fail={n_fail}")
    print(f"{n_pass} PASS / {n_fail} FAIL")
    print("RESULT: PASS" if ok else "RESULT: FAIL")
    if fatal:
        print(f"FATAL={fatal}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
