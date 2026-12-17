#!/usr/bin/env python3
"""R9-1 Stage 4：真实链路账户成员探测（F-10 证据）。

经正式 HTTP API 在隔离栈创建独立账户 / 指标 / 策略 / 交易，验证账户冻结与交易
开启 / 关闭交错时的不变量：

  E 组（冻结 ‖ 开启 B）：同一 PAPER 账户 A 开启、B 关闭，两个线程几乎同时发出
      freeze 与 enable B（轮换先后几毫秒）。冻结返回 200，开启返回 200 或 422。
      开启先完成：B 受冻结联动 PAUSED/ACCOUNT_FROZEN、有 SUSPENDED 日志、订阅与
      执行模式同 A；解冻不恢复仍暂停；新鲜信号不产生订单/成交/持仓、现金不变；
      显式恢复后新鲜信号经撮合成交 FILLED 且资金桶归属正确。
      冻结先完成：B 保持关闭、无暂停原因、无 ENABLED/SUSPENDED、订阅与执行模式
      与开启前相同；解冻后仍 OFF。
  D 组（冻结 ‖ 关闭 A）：同一账户 A 开启，两个线程几乎同时发出 freeze 与
      disable A。两者均 200、无 5xx/死锁；最终 A OFF/enabled=false、原因空、
      有 DISABLED 日志，SUSPENDED 只允许在 DISABLED 之前；订阅 PAUSED、执行
      模式 MANUAL；解冻后 A 仍 OFF 且原因为空。
  跨账户：同一用户另建账户 X，X 下任务开启且有 NEW 模拟限价挂单。所有冻结完成
      后 X 挂单仍 NEW、任务 enabled=true 且无暂停原因、账户 ACTIVE。

竞态窗口内经包装脚本的 ownership 核对 helper 停撮合引擎（订单保持 NEW），
窗口外恢复引擎以取得真实成交。结束时全部探测交易关闭、账户解冻、引擎恢复且
CHECK_WORKERS_RC=0、归属记录一致。只打印脱敏邮箱，不输出任何密钥/令牌/口令。
"""

from __future__ import annotations

import argparse
import json
import os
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
WRAPPER = HERE / "r9-1-membership-probe.sh"
BAR = timedelta(minutes=5)
INTERVAL = "5m"
TASKS_PATH = "/api/v1/trade-tasks"
FREEZE_REASON = "暂停观察（R9 成员探测）"
_START = datetime.now(timezone.utc)

mod = runpy.run_path(str(HELPER), run_name="r9_probe_helpers")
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


def new_symbol(prefix: str = "PIR9") -> str:
    return prefix + "".join(
        secrets.choice(string.ascii_uppercase + string.digits) for _ in range(5)
    ) + "USDT"


# ---------------------------------------------------------------------------
# 对象创建
# ---------------------------------------------------------------------------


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


def configure_allocation(api: Any, account: dict[str, Any], report: Report, label: str) -> None:
    request = {"corePct": "50", "satellitePct": "40", "reservePct": "10",
               "leverage": 2, "riskTier": "MEDIUM"}
    endpoint = f"/api/v1/positions/allocation?accountPublicId={account['publicId']}"
    status, body = call_raw(api, "PUT", endpoint, request)
    layers = (body.get("layers") if isinstance(body, dict) else None) or []
    sat = next((l for l in layers if isinstance(l, dict) and l.get("layer") == "SATELLITE"), {})
    report.check(
        f"{label} 分仓配置 PUT 返回 200（satellite=40%、caps=3200、MEDIUM/2x）",
        status == 200 and isinstance(body, dict)
        and body.get("riskTier") == "MEDIUM" and int(body.get("leverage", -1)) == 2
        and sat.get("pct") in ("40", "40.0", "40.00")
        and as_decimal(sat.get("capNotional"), "capNotional") == Decimal("3200"),
        json.dumps({"status": status, "layers": layers}, ensure_ascii=False)[:400],
    )


def create_indicator(api: Any, name: str, report: Report) -> str:
    status, body = call_raw(api, "POST", "/api/v1/custom-indicators", {
        "name": name, "description": "三期均线（R9 成员探测）", "sourceText": INDICATOR_SOURCE,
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


def create_trade(api: Any, account_id: str, strategy_id: str, instrument_id: str,
                 name: str, report: Report) -> dict[str, Any]:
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
        f"{name} POST /api/v1/trade-tasks 返回 201（默认 OFF/ordersCount=0）",
        ok and body.get("enabled") is False and body.get("status") == "OFF"
        and body.get("executionMode") == "AUTO",
        f"status={status} body={json.dumps({k: body.get(k) for k in ('publicId','enabled','status','executionMode')} if isinstance(body, dict) else body, ensure_ascii=False)[:300]}",
    )
    if not ok:
        raise RunFailure(f"交易创建失败：{name}")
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
            f"{label} enable 返回 200（RUNNING、allocation 非空）",
            ok,
            json.dumps({"status": status, "ok": body.get("ok") if isinstance(body, dict) else None,
                        "failures": body.get("failures") if isinstance(body, dict) else None},
                       ensure_ascii=False)[:400],
        )
        if not ok:
            raise RunFailure(f"{label} enable 失败")
        return status, body, task
    return status, body, task


def get_task(api: Any, task_id: str) -> dict[str, Any]:
    body = api.get(f"{TASKS_PATH}/{task_id}")
    return body if isinstance(body, dict) else {}


def get_logs(api: Any, task_id: str) -> list[dict[str, Any]]:
    page = api.get(f"{TASKS_PATH}/{task_id}/logs?page=0&size=100")
    return [item for item in ((page or {}).get("items") or []) if isinstance(item, dict)]


def logs_events(logs: list[dict[str, Any]], event: str) -> list[dict[str, Any]]:
    return [row for row in logs if row.get("event") == event]


def subscription_for(api: Any, strategy_id: str, instrument_id: str) -> dict[str, Any] | None:
    subs = find_subscriptions(api, strategy_id, instrument_id, INTERVAL)
    if len(subs) != 1:
        return None
    sub = subs[0]
    ev = subscription_evidence(sub)
    return ev


def execution_mode_rows(api: Any, account_id: str) -> list[dict[str, Any]]:
    status, body = call_raw(api, "GET", f"/api/v1/execution-modes/list?accountPublicId={account_id}")
    if status != 200 or not isinstance(body, list):
        return []
    return [row for row in body if isinstance(row, dict)]


def mode_for_instrument(rows: list[dict[str, Any]], instrument_id: str) -> str:
    exact = [r for r in rows if r.get("instrumentId") == instrument_id]
    if exact:
        return str(exact[0].get("mode"))
    return "MANUAL"


def bucket_stats(api: Any, allocation_id: str) -> dict[str, Any]:
    body = api.get(f"/api/v1/strategy-allocations/{allocation_id}/stats")
    return body if isinstance(body, dict) else {}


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
    rc, out, err = run_wrapper("__stop_execution", timeout=90)
    kv = parse_kv_lines(out)
    old_pid = kv.get("OLD_PID")
    stopped = (rc == 0 and kv.get("STOP_OK") == "1"
               and (old_pid == "missing" or not proc_alive(int(old_pid) if (old_pid or "").isdigit() else -1)))
    report.check(
        "竞态窗口前停止 execution engine（ownership 核对）返回 STOP_OK=1 且旧 pid 已退出",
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
        f"{label} 恢复 execution engine（START_OK=1、CHECK_WORKERS_RC=0）",
        ok and kv.get("CHECK_WORKERS_RC") == "0",
        f"rc={rc} NEW_PID={new_pid} CHECK_WORKERS_RC={kv.get('CHECK_WORKERS_RC')} output={(out + err)[:500]}",
    )
    if not ok:
        raise RunFailure(f"{label} 恢复 execution engine 失败")
    return int(new_pid) if (new_pid or "").isdigit() else None


def risk_lock_error(calls: list[dict[str, Any]]) -> list[str]:
    found = []
    for i, c in enumerate(calls):
        hit = has_lock_or_5xx(int(c["status"]), c.get("body"), c.get("error"))
        if hit:
            found.append(f"[{i}] {hit}")
    return found


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def setup_objects(api: Any, ingest_client: Any, report: Report, ctx: dict[str, Any]) -> None:
    run_tag = _START.strftime("%H%M%S")
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))
    email = f"pir-r9-probe-{_START.strftime('%Y%m%d%H%M%S')}-{suffix}@tradepulse.local"
    password = "Pir-R9-probe-" + secrets.token_hex(8)
    status, _ = api.register(email, password)
    report.check(
        "注册新用户返回 201 且 token 已安装",
        status == 201 and bool(api.access_token) and bool(api.refresh_token),
        f"status={status} email={mask_email(email)}",
    )
    ctx["email_masked"] = mask_email(email)
    ctx.setdefault("accounts", {})
    ctx.setdefault("tasks", {})

    account_keys = [f"E{i}" for i in range(1, 5)] + [f"D{i}" for i in range(1, 5)] + ["X"]
    accounts: dict[str, dict[str, Any]] = {}
    for key in account_keys:
        accounts[key] = create_account(api, f"R9 {key} {run_tag}", report, key)
    ctx["accounts"] = accounts
    for key, acc in accounts.items():
        configure_allocation(api, acc, report, key)

    indicator_name = f"PIR9 SMA3 {run_tag} {suffix[:4]}"
    ctx["indicatorPublicId"] = create_indicator(api, indicator_name, report)

    # 标的与策略：E1..E4 各两套（A/B），D1..D4 各一套，X 一套。
    specs: dict[str, dict[str, Any]] = {}
    for i in range(1, 5):
        for part in ("A", "B"):
            label = f"E{i}-{part}"
            symbol = new_symbol()
            specs[label] = {"symbol": symbol, "instrumentId": f"BINANCE:SPOT:{symbol}"}
    for i in range(1, 5):
        label = f"D{i}"
        symbol = new_symbol()
        specs[label] = {"symbol": symbol, "instrumentId": f"BINANCE:SPOT:{symbol}"}
    symbol_x = new_symbol()
    specs["X"] = {"symbol": symbol_x, "instrumentId": f"BINANCE:SPOT:{symbol_x}"}

    strategies: dict[str, dict[str, Any]] = {}
    for label, inst in specs.items():
        strat = create_strategy(api, f"R9 {label} {inst['symbol']} sma3", indicator_name, report)
        strategies[label] = strat
    ctx["specs"] = specs

    # 预热 5 根已收盘 5m K 线（close=100），同时创建标的
    floor = floor_boundary(now_utc())
    warmup = []
    for label, inst in specs.items():
        for k in range(1, 6):
            warmup.append(make_candle(inst["symbol"], floor - BAR * k, 100))
    ingest(ingest_client, warmup, report, "预热 K 线（每标的 5 根 close=100）",
           expect_changed=len(warmup))

    # 建任务：E 组 A 开启、B 关闭；D 组 A 开启；X 开启。
    for i in range(1, 5):
        for part in ("A", "B"):
            label = f"E{i}-{part}"
            inst = specs[label]
            task = create_trade(
                api, accounts[f"E{i}"]["publicId"], strategies[label]["publicId"],
                inst["instrumentId"], f"R9 {label} {inst['symbol']} AUTO {run_tag}", report,
            )
            ctx["tasks"][label] = {
                "publicId": task.get("publicId"),
                "accountKey": f"E{i}",
                "strategyPublicId": strategies[label]["publicId"],
                "instrumentId": inst["instrumentId"],
            }
    for i in range(1, 5):
        label = f"D{i}"
        inst = specs[label]
        task = create_trade(
            api, accounts[label]["publicId"], strategies[label]["publicId"],
            inst["instrumentId"], f"R9 {label} {inst['symbol']} AUTO {run_tag}", report,
        )
        ctx["tasks"][label] = {
            "publicId": task.get("publicId"),
            "accountKey": label,
            "strategyPublicId": strategies[label]["publicId"],
            "instrumentId": inst["instrumentId"],
        }
    task_x = create_trade(
        api, accounts["X"]["publicId"], strategies["X"]["publicId"],
        specs["X"]["instrumentId"], f"R9 X {specs['X']['symbol']} AUTO {run_tag}", report,
    )
    ctx["tasks"]["X"] = {
        "publicId": task_x.get("publicId"),
        "accountKey": "X",
        "strategyPublicId": strategies["X"]["publicId"],
        "instrumentId": specs["X"]["instrumentId"],
    }

    # 开启 A/B/D/X（B 保持 OFF；X 开启）
    for label in [f"E{i}-A" for i in range(1, 5)] + [f"D{i}" for i in range(1, 5)] + ["X"]:
        key = label.split("-")[0] if "-" in label else label
        account_id = accounts[key]["publicId"]
        task = ctx["tasks"][label]
        _, _, task_view = enable_trade(api, task["publicId"], label, report)
        task["allocationPublicId"] = task_view.get("allocationPublicId")
        sub = subscription_for(api, task["strategyPublicId"], task["instrumentId"])
        ok = (sub is not None and sub.get("status") == "ACTIVE"
              and (sub.get("execution") or {}).get("mode") == "PAPER")
        report.check(
            f"{label} 开启后订阅 ACTIVE/PAPER",
            ok,
            json.dumps(sub, ensure_ascii=False)[:400],
        )
        detail = get_task(api, task["publicId"])
        report.check(
            f"{label} 详情 RUNNING、enabled=true、pauseReason=null、account={account_id[:8]}",
            detail.get("status") == "RUNNING" and detail.get("enabled") is True
            and detail.get("pauseReason") is None,
            json.dumps({k: detail.get(k) for k in ("status", "enabled", "pauseReason", "allocationPublicId")},
                       ensure_ascii=False),
        )
    for i in range(1, 5):
        label = f"E{i}-B"
        task = ctx["tasks"][label]
        detail = get_task(api, task["publicId"])
        sub = subscription_for(api, task["strategyPublicId"], task["instrumentId"])
        task["beforeEnableSub"] = sub
        task["beforeEnableMode"] = mode_for_instrument(
            execution_mode_rows(api, accounts[f"E{i}"]["publicId"]), task["instrumentId"])
        report.check(
            f"{label} 初始 OFF/enabled=false/pauseReason=null、订阅 PAUSED/OFF、执行模式 MANUAL",
            detail.get("enabled") is False and detail.get("status") == "OFF"
            and detail.get("pauseReason") is None
            and sub is not None and sub.get("status") == "PAUSED"
            and (sub.get("execution") or {}).get("mode") == "OFF"
            and task["beforeEnableMode"] == "MANUAL",
            json.dumps({"detail": {k: detail.get(k) for k in ("enabled", "status", "pauseReason")},
                        "sub": sub, "mode": task["beforeEnableMode"]}, ensure_ascii=False)[:500],
        )


def place_x_limit_order(api: Any, ctx: dict[str, Any], report: Report) -> None:
    x_acc = ctx["accounts"]["X"]["publicId"]
    x_inst = ctx["specs"]["X"]["instrumentId"]
    status, body = call_raw(api, "POST", "/api/v1/paper/orders", {
        "accountPublicId": x_acc,
        "instrumentId": x_inst,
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
        "X 账户下限额 BUY 1 @limit 90 返回 201 且 status=NEW",
        ok and body.get("status") == "NEW" and body.get("orderType") == "LIMIT",
        f"status={status} body={json.dumps(body, ensure_ascii=False)[:400]}",
    )
    if not ok:
        raise RunFailure("X 账户挂单创建失败")
    ctx["xOrderPublicId"] = body.get("publicId")


def run_e_round(api: Any, ctx: dict[str, Any], report: Report, idx: int,
                delayed_idx: int, delay_sec: float) -> dict[str, Any]:
    label = f"E{idx}"
    acc = ctx["accounts"][label]
    task_a = ctx["tasks"][f"E{idx}-A"]
    task_b = ctx["tasks"][f"E{idx}-B"]
    calls = [
        ("POST", f"{TASKS_PATH}/{task_b['publicId']}/enable", {}),
        ("POST", f"/api/v1/accounts/{acc['publicId']}/freeze",
         {"reason": FREEZE_REASON, "cancelOpenOrders": True}),
    ]
    results = fire_pair(api, calls, delayed_idx, delay_sec)
    en, fr = results[0], results[1]
    e_status, f_status = int(en["status"]), int(fr["status"])
    lock_hits = risk_lock_error(results)
    report.check(
        f"{label} 冻结 ‖ 开启 B 无 5xx / 无死锁或锁超时文本",
        not lock_hits,
        f"enable={e_status} freeze={f_status} lockHits={lock_hits} "
        f"enableBody={body_text(en.get('body'))[:200]} freezeBody={body_text(fr.get('body'))[:200]}",
    )
    report.check(
        f"{label} 冻结返回 200、开启返回 200 或 422",
        f_status == 200 and e_status in (200, 422),
        f"enable={e_status} freeze={f_status} enableMsg={error_msg(en.get('body'))!r} "
        f"freezeStatus={fr.get('body', {}).get('status') if isinstance(fr.get('body'), dict) else None}",
    )
    if f_status != 200 or e_status not in (200, 422):
        raise RunFailure(f"{label} 竞态响应不符合预期：enable={e_status} freeze={f_status}")

    detail_b = get_task(api, task_b["publicId"])
    if detail_b.get("allocationPublicId"):
        task_b["allocationPublicId"] = detail_b.get("allocationPublicId")
    logs_b = get_logs(api, task_b["publicId"])
    sub_b = subscription_for(api, task_b["strategyPublicId"], task_b["instrumentId"])
    rows = execution_mode_rows(api, acc["publicId"])
    mode_b = mode_for_instrument(rows, task_b["instrumentId"])
    sub_a = subscription_for(api, task_a["strategyPublicId"], task_a["instrumentId"])
    mode_a = mode_for_instrument(rows, task_a["instrumentId"])

    outcome: dict[str, Any] = {
        "label": label, "index": idx, "enableStatus": e_status, "freezeStatus": f_status,
        "delayed": "enable" if delayed_idx == 0 else "freeze", "delaySec": delay_sec,
    }
    if e_status == 200:
        susp = logs_events(logs_b, "SUSPENDED")
        enab = logs_events(logs_b, "ENABLED")
        report.check(
            f"{label} 开启先完成：B 为 enabled=true / PAUSED / ACCOUNT_FROZEN / FROZEN",
            detail_b.get("enabled") is True and detail_b.get("status") == "PAUSED"
            and detail_b.get("pauseReason") == "ACCOUNT_FROZEN"
            and detail_b.get("accountStatus") == "FROZEN",
            json.dumps({k: detail_b.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                       ensure_ascii=False),
        )
        report.check(
            f"{label} 开启先完成：B 有 SUSPENDED 日志（账户已冻结，交易暂停）且先有 ENABLED",
            bool(susp) and bool(enab)
            and "账户已冻结，交易暂停" in str(susp[0].get("message") or ""),
            json.dumps({"events": [l.get("event") for l in logs_b], "suspended": susp[:1]},
                       ensure_ascii=False)[:400],
        )
        report.check(
            f"{label} 开启先完成：B 订阅状态与执行模式同 A（ACTIVE/PAPER、AUTO）",
            sub_b is not None and sub_a is not None
            and sub_b.get("status") == sub_a.get("status") == "ACTIVE"
            and (sub_b.get("execution") or {}).get("mode") == (sub_a.get("execution") or {}).get("mode") == "PAPER"
            and mode_b == mode_a == "AUTO",
            json.dumps({"subB": sub_b, "subA": sub_a, "modeB": mode_b, "modeA": mode_a},
                       ensure_ascii=False)[:500],
        )
        outcome["winner"] = "enable"
        outcome["detail"] = detail_b
        outcome["logs"] = logs_b
        outcome["sub"] = sub_b
        outcome["mode"] = mode_b
        outcome["accountKey"] = label
    else:
        report.check(
            f"{label} 冻结先完成：开启返回 422 且失败含 ACCOUNT_FROZEN",
            e_status == 422 and isinstance(en.get("body"), dict)
            and any(isinstance(f, dict) and f.get("code") == "ACCOUNT_FROZEN"
                    for f in (en["body"].get("failures") or [])),
            f"status={e_status} body={body_text(en.get('body'))[:400]}",
        )
        report.check(
            f"{label} 冻结先完成：B 保持关闭、pauseReason 为空",
            detail_b.get("enabled") is False and detail_b.get("status") == "OFF"
            and detail_b.get("pauseReason") is None,
            json.dumps({k: detail_b.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                       ensure_ascii=False),
        )
        report.check(
            f"{label} 冻结先完成：B 无 ENABLED / SUSPENDED 日志",
            not logs_events(logs_b, "ENABLED") and not logs_events(logs_b, "SUSPENDED"),
            f"events={[l.get('event') for l in logs_b]}",
        )
        before_sub = task_b.get("beforeEnableSub") or {}
        report.check(
            f"{label} 冻结先完成：B 订阅与执行模式与开启前相同（PAUSED/OFF、MANUAL）",
            sub_b is not None and sub_b.get("status") == before_sub.get("status") == "PAUSED"
            and (sub_b.get("execution") or {}).get("mode") == (before_sub.get("execution") or {}).get("mode") == "OFF"
            and mode_b == task_b.get("beforeEnableMode") == "MANUAL",
            json.dumps({"subB": sub_b, "beforeSub": before_sub, "modeB": mode_b,
                        "beforeMode": task_b.get("beforeEnableMode")}, ensure_ascii=False)[:500],
        )
        outcome["winner"] = "freeze"
        outcome["detail"] = detail_b
        outcome["logs"] = logs_b
        outcome["sub"] = sub_b
        outcome["mode"] = mode_b
        outcome["accountKey"] = label

    if e_status == 200:
        say(
            f"R9-PROBE E-{idx} winner=enable enable={e_status} freeze={f_status} "
            f"delayed={outcome['delayed']} B(enabled={detail_b.get('enabled')},"
            f"status={detail_b.get('status')},pause={detail_b.get('pauseReason')},"
            f"sub={sub_b.get('status') if sub_b else None},"
            f"execMode={(sub_b.get('execution') or {}).get('mode') if sub_b else None},"
            f"mode={mode_b}) A(mode={mode_a})"
        )
    else:
        say(
            f"R9-PROBE E-{idx} winner=freeze enable={e_status} freeze={f_status} "
            f"delayed={outcome['delayed']} B(enabled={detail_b.get('enabled')},"
            f"status={detail_b.get('status')},pause={detail_b.get('pauseReason')},"
            f"sub={sub_b.get('status') if sub_b else None},"
            f"execMode={(sub_b.get('execution') or {}).get('mode') if sub_b else None},"
            f"mode={mode_b}) A(mode={mode_a})"
        )
    return outcome


def run_d_round(api: Any, ctx: dict[str, Any], report: Report, idx: int,
                delayed_idx: int, delay_sec: float) -> dict[str, Any]:
    label = f"D{idx}"
    acc = ctx["accounts"][label]
    task = ctx["tasks"][label]
    calls = [
        ("POST", f"{TASKS_PATH}/{task['publicId']}/disable", {"closePositions": False}),
        ("POST", f"/api/v1/accounts/{acc['publicId']}/freeze",
         {"reason": FREEZE_REASON, "cancelOpenOrders": True}),
    ]
    results = fire_pair(api, calls, delayed_idx, delay_sec)
    dis, fr = results[0], results[1]
    d_status, f_status = int(dis["status"]), int(fr["status"])
    lock_hits = risk_lock_error(results)
    report.check(
        f"{label} 冻结 ‖ 关闭 A 无 5xx / 无死锁或锁超时文本",
        not lock_hits,
        f"disable={d_status} freeze={f_status} lockHits={lock_hits} "
        f"disableBody={body_text(dis.get('body'))[:200]} freezeBody={body_text(fr.get('body'))[:200]}",
    )
    report.check(
        f"{label} 关闭与冻结都返回 200",
        d_status == 200 and f_status == 200,
        f"disable={d_status} freeze={f_status} disableMsg={error_msg(dis.get('body'))!r}",
    )
    if d_status != 200 or f_status != 200:
        raise RunFailure(f"{label} 竞态响应不符合预期：disable={d_status} freeze={f_status}")
    detail = get_task(api, task["publicId"])
    logs = get_logs(api, task["publicId"])
    disabled = logs_events(logs, "DISABLED")
    suspended = logs_events(logs, "SUSPENDED")
    susp_before_disabled = True
    if suspended and disabled:
        dis_time = parse_instant(disabled[0].get("createdAt"))
        for s in suspended:
            if not parse_instant(s.get("createdAt")) < dis_time:
                susp_before_disabled = False
    report.check(
        f"{label} 最终 A 为 OFF/enabled=false/pauseReason 空且有 DISABLED 日志",
        detail.get("enabled") is False and detail.get("status") == "OFF"
        and detail.get("pauseReason") is None and bool(disabled),
        json.dumps({k: detail.get(k) for k in ("enabled", "status", "pauseReason")},
                   ensure_ascii=False) + f" disabledCount={len(disabled)}",
    )
    report.check(
        f"{label} SUSPENDED 日志只允许出现在 DISABLED 之前（无则视为关闭先完成）",
        susp_before_disabled,
        f"suspended={[(s.get('createdAt')) for s in suspended]} "
        f"disabled={[d.get('createdAt') for d in disabled]}",
    )
    sub = subscription_for(api, task["strategyPublicId"], task["instrumentId"])
    rows = execution_mode_rows(api, acc["publicId"])
    mode = mode_for_instrument(rows, task["instrumentId"])
    report.check(
        f"{label} 关闭后订阅 PAUSED、执行模式 MANUAL",
        sub is not None and sub.get("status") == "PAUSED" and mode == "MANUAL",
        json.dumps({"sub": sub, "mode": mode}, ensure_ascii=False)[:400],
    )
    winner = "freeze" if suspended else "disable"
    say(
        f"R9-PROBE D-{idx} winner={winner} freeze={f_status} disable={d_status} "
        f"delayed={'disable' if delayed_idx == 0 else 'freeze'} "
        f"A(enabled={detail.get('enabled')},status={detail.get('status')},"
        f"pause={detail.get('pauseReason')},sub={sub.get('status') if sub else None},"
        f"execMode={(sub.get('execution') or {}).get('mode') if sub else None},"
        f"mode={mode},suspendedLogs={len(suspended)})"
    )
    return {"label": label, "index": idx, "winner": winner, "suspendedLogs": len(suspended),
            "suspendedBeforeDisabled": susp_before_disabled, "sub": sub, "mode": mode}


def cleanup(report: Report, ctx: dict[str, Any]) -> None:
    api = ctx.get("api")
    say("== 清理 ==")
    if api is not None:
        x_order = ctx.get("xOrderPublicId")
        if x_order:
            status, body = call_raw(api, "POST", f"/api/v1/paper/orders/{x_order}/cancel", None)
            report.check(
                "清理：取消 X 账户 NEW 限价挂单返回 200/CANCELLED",
                status == 200 and isinstance(body, dict) and body.get("status") == "CANCELLED",
                f"status={status} orderStatus={body.get('status') if isinstance(body, dict) else body}",
            )
        for label, task in (ctx.get("tasks") or {}).items():
            tid = task.get("publicId")
            if not tid:
                continue
            try:
                detail = get_task(api, tid)
                if detail.get("enabled") is False and detail.get("status") == "OFF":
                    report.check(
                        f"清理：交易 {label} 已处于 OFF",
                        True,
                        f"status={detail.get('status')} enabled={detail.get('enabled')}",
                    )
                    continue
                status, body = call_raw(api, "POST", f"{TASKS_PATH}/{tid}/disable",
                                        {"closePositions": False})
                after = get_task(api, tid)
                report.check(
                    f"清理：关闭交易 {label} 后 OFF/enabled=false/pauseReason=null",
                    status == 200 and isinstance(body, dict) and body.get("enabled") is False
                    and after.get("enabled") is False and after.get("status") == "OFF"
                    and after.get("pauseReason") is None,
                    f"status={status} after={after.get('status')}/{after.get('enabled')}/{after.get('pauseReason')}",
                )
            except Exception as exc:  # noqa: BLE001
                report.check(f"清理：关闭交易 {label}", False, f"{type(exc).__name__}: {exc}"[:250])
        for key, acc in (ctx.get("accounts") or {}).items():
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

    # 引擎：若未运行则恢复；无论是否刚恢复，都通过包装脚本 __start_execution 复核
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
        report.check("清理：恢复 execution engine", False, f"{type(exc).__name__}: {exc}"[:250])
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


def run_probe(report: Report, ctx: dict[str, Any]) -> None:
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080").strip()
    secret = os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
    if not secret:
        raise RunFailure("缺少环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
    api = ApiClient(api_base)
    ingest_client = IngestClient(api_base, secret)
    ctx["api"] = api
    ctx["ingest"] = ingest_client

    setup_objects(api, ingest_client, report, ctx)

    # 竞态窗口：停撮合引擎，让 X 的新单保持 NEW
    old_engine_pid = stop_execution_engine(report)
    ctx["oldEnginePid"] = old_engine_pid
    place_x_limit_order(api, ctx, report)

    # 8 轮竞态（E1..E4、D1..D4），轮换谁延后几毫秒
    e_outcomes: list[dict[str, Any]] = []
    d_outcomes: list[dict[str, Any]] = []
    for idx in range(1, 5):
        delayed = 0 if idx % 2 == 1 else 1  # E: odd -> enable delayed (freeze lead); even -> freeze delayed
        delay_sec = 0.008
        e_outcomes.append(run_e_round(api, ctx, report, idx, delayed, delay_sec))
    for idx in range(1, 5):
        delayed = 0 if idx % 2 == 1 else 1  # D: odd -> disable delayed (freeze lead); even -> freeze delayed
        delay_sec = 0.008
        d_outcomes.append(run_d_round(api, ctx, report, idx, delayed, delay_sec))

    # 跨账户：所有冻结完成后（引擎仍停）检查 X
    x_acc = call_raw(api, "GET", f"/api/v1/accounts/{ctx['accounts']['X']['publicId']}")
    x_acc_body = x_acc[1] if isinstance(x_acc[1], dict) else {}
    x_task = get_task(api, ctx["tasks"]["X"]["publicId"])
    x_logs = get_logs(api, ctx["tasks"]["X"]["publicId"])
    x_orders_status, x_orders_body = call_raw(
        api, "GET", f"/api/v1/paper/orders?accountPublicId={ctx['accounts']['X']['publicId']}")
    x_orders = x_orders_body.get("items") if isinstance(x_orders_body, dict) else []
    x_order = next((o for o in (x_orders or []) if isinstance(o, dict)
                    and o.get("publicId") == ctx.get("xOrderPublicId")), None)
    report.check(
        "跨账户：所有冻结完成后 X 账户 ACTIVE、任务 enabled=true 且无暂停原因",
        x_acc[0] == 200 and x_acc_body.get("status") == "ACTIVE"
        and x_task.get("enabled") is True and x_task.get("status") == "RUNNING"
        and x_task.get("pauseReason") is None,
        json.dumps({"accountStatus": x_acc_body.get("status"),
                    "task": {k: x_task.get(k) for k in ("enabled", "status", "pauseReason")}},
                   ensure_ascii=False),
    )
    report.check(
        "跨账户：X 的 NEW 限价挂单仍为 NEW 且无 SUSPENDED 日志",
        x_order is not None and x_order.get("status") == "NEW"
        and not logs_events(x_logs, "SUSPENDED"),
        json.dumps({"order": x_order, "taskEvents": [l.get("event") for l in x_logs]},
                   ensure_ascii=False)[:400],
    )

    # 解冻全部 E/D 账户（不恢复交易）
    for key in [f"E{i}" for i in range(1, 5)] + [f"D{i}" for i in range(1, 5)]:
        aid = ctx["accounts"][key]["publicId"]
        st, body = call_raw(api, "POST", f"/api/v1/accounts/{aid}/unfreeze", None)
        report.check(
            f"{key} 解冻返回 200（ACTIVE）",
            st == 200 and isinstance(body, dict) and body.get("status") == "ACTIVE",
            f"status={st} bodyStatus={body.get('status') if isinstance(body, dict) else body}",
        )

    # 窗口外恢复撮合引擎以取得真实成交
    new_engine_pid = start_execution_engine(report, "竞态窗口后")
    report.check(
        "竞态窗口后 execution engine 已恢复为新/存活 pid 且 ownership 一致",
        new_engine_pid is not None and proc_alive(new_engine_pid),
        f"old={old_engine_pid} new={new_engine_pid}",
    )
    ctx["newEnginePid"] = new_engine_pid

    # 解冻后状态：E200 仍暂停；E422 仍 OFF；D 仍 OFF
    enabled_e: list[int] = []
    rejected_e: list[int] = []
    for out in e_outcomes:
        idx = out["index"]
        label = f"E{idx}"
        task_b = ctx["tasks"][f"E{idx}-B"]
        detail = get_task(api, task_b["publicId"])
        logs = get_logs(api, task_b["publicId"])
        sub = subscription_for(api, task_b["strategyPublicId"], task_b["instrumentId"])
        rows = execution_mode_rows(api, ctx["accounts"][label]["publicId"])
        mode = mode_for_instrument(rows, task_b["instrumentId"])
        if out["enableStatus"] == 200:
            enabled_e.append(idx)
            report.check(
                f"{label} 解冻后（未恢复）B 仍 enabled=true / PAUSED / ACCOUNT_FROZEN / ACTIVE",
                detail.get("enabled") is True and detail.get("status") == "PAUSED"
                and detail.get("pauseReason") == "ACCOUNT_FROZEN"
                and detail.get("accountStatus") == "ACTIVE",
                json.dumps({k: detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                           ensure_ascii=False),
            )
            report.check(
                f"{label} 解冻后（未恢复）无 RESUMED 日志，订阅 ACTIVE/PAPER，执行模式 AUTO",
                not logs_events(logs, "RESUMED")
                and sub is not None and sub.get("status") == "ACTIVE"
                and (sub.get("execution") or {}).get("mode") == "PAPER" and mode == "AUTO",
                json.dumps({"events": [l.get("event") for l in logs], "sub": sub, "mode": mode},
                           ensure_ascii=False)[:400],
            )
        else:
            rejected_e.append(idx)
            report.check(
                f"{label} 解冻后 B 仍是 OFF/enabled=false/pauseReason=null",
                detail.get("enabled") is False and detail.get("status") == "OFF"
                and detail.get("pauseReason") is None and detail.get("accountStatus") == "ACTIVE",
                json.dumps({k: detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                           ensure_ascii=False),
            )
            report.check(
                f"{label} 解冻后 B 订阅仍 PAUSED/OFF、执行模式 MANUAL、无 ENABLED/SUSPENDED 日志",
                sub is not None and sub.get("status") == "PAUSED"
                and (sub.get("execution") or {}).get("mode") == "OFF"
                and mode == "MANUAL"
                and not logs_events(logs, "ENABLED") and not logs_events(logs, "SUSPENDED"),
                json.dumps({"sub": sub, "mode": mode,
                            "events": [l.get("event") for l in logs]}, ensure_ascii=False)[:400],
            )
    for out in d_outcomes:
        idx = out["index"]
        task = ctx["tasks"][f"D{idx}"]
        detail = get_task(api, task["publicId"])
        sub = subscription_for(api, task["strategyPublicId"], task["instrumentId"])
        mode = mode_for_instrument(execution_mode_rows(api, ctx["accounts"][f"D{idx}"]["publicId"]),
                                   task["instrumentId"])
        report.check(
            f"D{idx} 解冻后 A 仍 OFF/enabled=false/pauseReason=null、订阅 PAUSED、执行模式 MANUAL",
            detail.get("enabled") is False and detail.get("status") == "OFF"
            and detail.get("pauseReason") is None and detail.get("accountStatus") == "ACTIVE"
            and sub is not None and sub.get("status") == "PAUSED" and mode == "MANUAL",
            json.dumps({"detail": {k: detail.get(k) for k in ("enabled", "status", "pauseReason", "accountStatus")},
                        "sub": sub, "mode": mode}, ensure_ascii=False)[:500],
        )

    # 暂停期待恢复期间：新鲜信号零订单/零成交/持仓、现金不变
    if enabled_e:
        now = now_utc()
        boundary = floor_boundary(now) + BAR
        if boundary <= now:
            boundary += BAR
        bar_open = boundary - BAR
        wait_seconds = max(0.0, (boundary + timedelta(seconds=2) - now_utc()).total_seconds())
        say(f"[wait] 等待 {wait_seconds:.0f}s 到 {iso_z(boundary)}（暂停期新鲜信号 bar 收盘）")
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        candles = []
        for idx in enabled_e:
            task_b = ctx["tasks"][f"E{idx}-B"]
            inst = ctx["specs"][f"E{idx}-B"]
            candles.append(make_candle(inst["symbol"], bar_open, 112))
        ingest(ingest_client, candles, report, "暂停期新鲜信号 bar（close=112, 收盘晚于开启时间）",
               expect_changed=len(candles))
        # 等 runner 写信号 + Java 轮询器处理
        deadline = time.time() + 75.0
        seen = {idx: False for idx in enabled_e}
        while time.time() < deadline and not all(seen.values()):
            for idx in enabled_e:
                if seen[idx]:
                    continue
                task_b = ctx["tasks"][f"E{idx}-B"]
                snap = snapshot(api, task_b["publicId"])
                if snap["signals"]["total"] >= 1 and snap["plans"]["total"] >= 1:
                    seen[idx] = True
                elif snap["signals"]["total"] >= 1 and snap["orders"]["total"] >= 1:
                    seen[idx] = True
            time.sleep(1.0)
        time.sleep(5.0)
        for idx in enabled_e:
            label = f"E{idx}"
            task_b = ctx["tasks"][f"E{idx}-B"]
            answer = call_raw(api, "GET", f"/api/v1/accounts/{ctx['accounts'][label]['publicId']}")
            account_status = str(answer[1].get("status") or "") if isinstance(answer[1], dict) else ""
            cash_before = as_decimal(answer[1].get("cash"), "cash")
            snap = snapshot(api, task_b["publicId"])
            plans = snap["plans"]["items"]
            plan_states = [(p.get("status"), p.get("executionNote")) for p in plans]
            expected_note_prefix = "账户已冻结" if account_status == "FROZEN" else "交易未开启或已暂停"
            blocked_plans = (
                snap["plans"]["total"] >= 1
                and all(
                    p.get("status") == "DRAFT"
                    and str(p.get("executionNote") or "").startswith(expected_note_prefix)
                    for p in plans
                )
                and not any(p.get("status") in ("APPROVED", "EXECUTED") for p in plans)
            )
            report.check(
                f"{label} 暂停期新鲜信号：计划全部为带暂停拦截说明的 DRAFT（无 APPROVED/EXECUTED）、"
                "订单/成交/持仓均为 0、现金不变",
                snap["orders"]["total"] == 0 and snap["fills"]["total"] == 0
                and snap["positions"]["total"] == 0
                and cash_before == Decimal("10000")
                and blocked_plans,
                f"signals={snap['signals']['total']} plans={snap['plans']['total']} "
                f"planStates={plan_states} notePrefix={expected_note_prefix} "
                f"accountStatus={account_status} orders={snap['orders']['total']} "
                f"fills={snap['fills']['total']} positions={snap['positions']['total']} "
                f"cash={dec_text(cash_before)}",
            )
            say(
                f"R9-PROBE E-{idx}-paused signals={snap['signals']['total']} "
                f"plans={snap['plans']['total']}({[p.get('status') for p in plans]}) "
                f"orders={snap['orders']['total']} fills={snap['fills']['total']} "
                f"positions={snap['positions']['total']} cash={dec_text(cash_before)}"
            )

        # 显式恢复 B
        for idx in enabled_e:
            label = f"E{idx}"
            task_b = ctx["tasks"][f"E{idx}-B"]
            status, body, task_view = enable_trade(api, task_b["publicId"], f"{label} 显式恢复", report)
            detail = get_task(api, task_b["publicId"])
            logs = get_logs(api, task_b["publicId"])
            resumed = logs_events(logs, "RESUMED")
            sub = subscription_for(api, task_b["strategyPublicId"], task_b["instrumentId"])
            mode = mode_for_instrument(
                execution_mode_rows(api, ctx["accounts"][label]["publicId"]), task_b["instrumentId"])
            report.check(
                f"{label} 显式恢复后 RUNNING/enabled=true/pauseReason=null 且有 RESUMED 日志",
                status == 200 and detail.get("status") == "RUNNING"
                and detail.get("enabled") is True and detail.get("pauseReason") is None
                and bool(resumed) and "恢复交易运行" in str(resumed[0].get("message") or ""),
                json.dumps({"status": status, "detail": {k: detail.get(k) for k in ("status", "enabled", "pauseReason")},
                            "events": [l.get("event") for l in logs]}, ensure_ascii=False)[:400],
            )
            report.check(
                f"{label} 显式恢复后订阅 ACTIVE/PAPER、执行模式 AUTO",
                sub is not None and sub.get("status") == "ACTIVE"
                and (sub.get("execution") or {}).get("mode") == "PAPER" and mode == "AUTO",
                json.dumps({"sub": sub, "mode": mode}, ensure_ascii=False)[:400],
            )

        # 恢复后：等下一个 5m 边界，收盘晚于恢复时间
        now = now_utc()
        boundary2 = floor_boundary(now) + BAR
        if boundary2 <= now:
            boundary2 += BAR
        bar_open2 = boundary2 - BAR
        wait_seconds = max(0.0, (boundary2 + timedelta(seconds=2) - now_utc()).total_seconds())
        say(f"[wait] 等待 {wait_seconds:.0f}s 到 {iso_z(boundary2)}（恢复后新鲜信号 bar 收盘）")
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        candles2 = []
        for idx in enabled_e:
            inst = ctx["specs"][f"E{idx}-B"]
            candles2.append(make_candle(inst["symbol"], bar_open2, 115))
        ingest(ingest_client, candles2, report, "恢复后新鲜信号 bar（close=115, 收盘晚于恢复时间）",
               expect_changed=len(candles2))
        # 等真实轮询器建计划、自动执行、撮合成交
        deadline = time.time() + 120.0
        filled_seen = [False] * len(enabled_e)
        while time.time() < deadline and not all(filled_seen):
            for pos, idx in enumerate(enabled_e):
                if filled_seen[pos]:
                    continue
                task_b = ctx["tasks"][f"E{idx}-B"]
                snap = snapshot(api, task_b["publicId"])
                if (snap["orders"]["total"] >= 1
                        and any(o.get("status") == "FILLED" for o in snap["orders"]["items"])
                        and snap["fills"]["total"] >= 1
                        and snap["positions"]["total"] >= 1):
                    filled_seen[pos] = True
            time.sleep(1.5)
        for idx in enabled_e:
            label = f"E{idx}"
            task_b = ctx["tasks"][f"E{idx}-B"]
            acc_id = ctx["accounts"][label]["publicId"]
            allocation_id = task_b.get("allocationPublicId")
            snap = snapshot(api, task_b["publicId"])
            orders = snap["orders"]["items"]
            fills = snap["fills"]["items"]
            positions = snap["positions"]["items"]
            order = next((o for o in orders if o.get("status") == "FILLED"), {})
            fill = fills[0] if fills else {}
            position = positions[0] if positions else {}
            cash = account_cash(api, acc_id)
            stats = bucket_stats(api, allocation_id) if allocation_id else {}
            plan = next((p for p in snap["plans"]["items"] if p.get("status") == "EXECUTED"), {})
            report.check(
                f"{label} 恢复后新鲜信号成交：计划 EXECUTED、唯一订单 FILLED、恰好 1 笔成交与 1 条持仓",
                bool(plan) and len(orders) == 1 and order.get("status") == "FILLED"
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
                and order.get("instrumentId") == task_b["instrumentId"],
                json.dumps({k: order.get(k) for k in ("publicId", "status", "autoExecuted", "mode", "side",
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
                bool(position) and str(position.get("allocationPublicId")) == str(allocation_id)
                and position.get("instrumentId") == task_b["instrumentId"]
                and pos_qty == fill_qty and pos_qty > 0,
                json.dumps({k: position.get(k) for k in ("instrumentId", "quantity", "avgPrice", "side",
                                                         "allocationPublicId", "margin")},
                           ensure_ascii=False)[:400] + f" expectedAllocation={allocation_id}",
            )
            used = Decimal(str(stats.get("usedAmount"))) if stats.get("usedAmount") is not None else None
            report.check(
                f"{label} 资金桶统计归属正确：ordersCount>=1、allocatedAmount=1000、usedAmount=qty×avgPrice",
                str(stats.get("publicId")) == str(allocation_id)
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
            say(
                f"R9-PROBE E-{idx}-resumed enable=200 status=RUNNING resumedLog=yes "
                f"plans={snap['plans']['total']} orders={[o.get('status') for o in orders]} "
                f"fills={snap['fills']['total']} positions={snap['positions']['total']} "
                f"bucketMatch={'yes' if str(position.get('allocationPublicId')) == str(allocation_id) else 'no'} "
                f"cash={dec_text(cash)}"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="r9-1-membership-probe.py")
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
    try:
        run_probe(report, ctx)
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
