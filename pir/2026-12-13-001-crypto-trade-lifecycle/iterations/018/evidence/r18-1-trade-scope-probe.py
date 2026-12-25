#!/usr/bin/env python3
"""R18-1 交易作用域真实链路探测（隔离栈：正式业务 API + 签名行情 + 只读 SQL）。

由同目录 r18-1-trade-scope-probe.sh 调用：
    r18-1-trade-scope-probe.py --scenario S6 [--smoke] --out-dir <dir>
    r18-1-trade-scope-probe.py --scenario S7 --out-dir <dir>
    r18-1-trade-scope-probe.py --scenario S6|S7 --plan

本入口实现 S6；S7 按需加载同目录的 r18-1-v66-window-probe.py（--scenario S6 时不会导入它）。

S6：同账户、同标的、同策略（同桶）、同方向（多）的 5m + 15m 两笔 AUTO 交易，止损 / 止盈 / riskPct 不同。
准备阶段一次性摄入上一完整小时与当前小时已收盘的 5m 十字星，再把 [floor5, b0) 的补缺十字星在其收盘后
2 秒补投，使 b0 所在小时凑满 12 根 5m（b0 为整点时，当前小时也会聚出第二根 1h、收盘仍为 100）。
第 1..3 根 5m 组成第 1 根 15m（开 100 收 104）→ B 买入；第 4 根 5m（104→108）→ A 买入；
第 5 根下跌、其后至第 n−1 根十字星、第 n 根（100→96）把整点 1h 收盘压到 96（风控监控标记价取最近 1h 收盘）。
于是 A、B 各自触发一条 STOP_LOSS 告警（event_key 含各自计划 publicId），标签、详情、停用并平仓各自独立。
--smoke 到 #4 成交（A、B 两笔开仓）即止，不等待整点。

断言同时覆盖 API 与只读数据库事实。安全约束：仅从环境变量读取凭据，不打印 / 不写入 ctx 凭据。
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
import time
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
R17_PATH = HERE.parent.parent / "017" / "evidence" / "r17-1-ownership-probe.py"
S7_PATH = HERE / "r18-1-v66-window-probe.py"
SCRIPT_NAME = "r18-1-trade-scope-probe"
SCENARIOS = ("S6", "S7")
TASKS = "/api/v1/trade-tasks"
A_INT, B_INT = "5m", "15m"
BAR = timedelta(minutes=5)
TOL = Decimal("1e-6")
LOOKBACK_HOURS = 1

S6_SOURCE = '''
def on_bar(ctx):
    bar = ctx["bar"]
    o = float(bar["open"])
    c = float(bar["close"])
    if c > o:
        if ctx.get("interval") == "5m":
            return {"side": "BUY", "strength": "0.6",
                    "stop": round(c * 0.92, 8), "target": round(c * 1.25, 8)}
        return {"side": "BUY", "strength": "0.6",
                "stop": round(c * 0.94, 8), "target": round(c * 1.25, 8)}
    return None
'''


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"[FATAL] 无法加载模块：{path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# r17 探测模块按绝对路径加载；p.common 即 r13-probe-common。
if not R17_PATH.is_file():
    raise SystemExit(f"[FATAL] 找不到 r17 探测模块：{R17_PATH}")
p = _load_module("r17_1_ownership_probe", R17_PATH)
common = p.common


def _load_s7() -> Any:
    """按需加载 S7 模块（仅 --scenario S7 调用；S6 路径不得导入它）。"""
    if not S7_PATH.is_file():
        raise SystemExit(
            f"[FATAL] 找不到 S7 模块：{S7_PATH}（--scenario S7 需要 r18-1-v66-window-probe.py；"
            "--scenario S6 不需要该文件）"
        )
    try:
        module = _load_module("r18_1_v66_window_probe", S7_PATH)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"[FATAL] 加载 S7 模块失败：{S7_PATH}：{type(exc).__name__}: {exc}") from None
    if getattr(module, "SCENARIO", None) != "S7":
        raise SystemExit(
            f"[FATAL] S7 模块的 SCENARIO 必须为 'S7'，实际为 {getattr(module, 'SCENARIO', None)!r}"
        )
    for fn_name in ("print_plan", "run"):
        if not callable(getattr(module, fn_name, None)):
            raise SystemExit(f"[FATAL] S7 模块缺少可调用的 {fn_name}()：{S7_PATH}")
    return module


# ---------------------------------------------------------------------------
# 时间与数值工具
# ---------------------------------------------------------------------------


def say(message: str) -> None:
    p.say(message)


def fmt(value: Any, limit: int = 700) -> str:
    return p.fmt(value, limit)


def dec(text: Any) -> Decimal | None:
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return None


def _utc_iso(col: str) -> str:
    return f"to_char({col} at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"')"


def floor_hour(moment: datetime) -> datetime:
    epoch = int(moment.timestamp())
    return datetime.fromtimestamp(epoch - epoch % 3600, tz=moment.tzinfo)


def ceil_hour(moment: datetime) -> datetime:
    """严格的下一个整点：整点时刻返回 +1h，非整点返回所在小时结束。"""
    return floor_hour(moment) + timedelta(hours=1)


def s6_schedule(now: datetime) -> dict[str, Any]:
    """S6 时间规则：H0 / floor5 / b0（必要时顺延到下一个整点）/ live_hour_end / n。"""
    h0 = floor_hour(now)
    floor5 = common.floor_boundary(now)
    b0 = p.compute_b0(now)
    live_hour_end = ceil_hour(b0)
    shifted = False
    if live_hour_end - b0 < timedelta(minutes=30):
        b0 = live_hour_end
        live_hour_end = ceil_hour(b0)
        shifted = True
    n = int((live_hour_end - b0).total_seconds() // 300)
    return {
        "now": now,
        "H0": h0,
        "floor5": floor5,
        "b0": b0,
        "live_hour_end": live_hour_end,
        "shifted": shifted,
        "n": n,
    }


def wait_for(
    report: Any,
    name: str,
    probe: Callable[[], Any],
    timeout_sec: float,
    interval: float = 2.0,
    detail_fn: Callable[[], str] | None = None,
) -> Any:
    deadline = time.monotonic() + timeout_sec
    while True:
        value = probe()
        if value:
            return value
        if time.monotonic() >= deadline:
            detail = detail_fn() if detail_fn is not None else f"{timeout_sec:g}s 内未满足"
            report.check(name, False, detail)
            raise p.RunFailure(name)
        time.sleep(interval)


# ---------------------------------------------------------------------------
# 只读 SQL 与 API 查询
# ---------------------------------------------------------------------------


PLAN_COLS = (
    "public_id", "task", "status", "stop", "target", "risk_budget", "qty",
    "period", "side", "entry", "leverage", "allowed", "execution_note", "created_at",
)


def plan_rows(acc: str, task_id: str) -> list[dict[str, str]]:
    return common.pg_readonly_rows(
        "select p.public_id::text, coalesce(p.trade_task_id::text, ''), p.status, "
        "coalesce(p.input ->> 'stop', ''), coalesce(p.input ->> 'target', ''), "
        "coalesce(p.computed ->> 'riskBudget', ''), coalesce(p.computed ->> 'qty', ''), "
        "coalesce(p.input ->> 'period', ''), coalesce(p.input ->> 'side', ''), "
        "coalesce(p.input ->> 'entry', ''), coalesce(p.input ->> 'leverage', ''), "
        "coalesce(p.verdict ->> 'allowed', ''), coalesce(p.execution_note, ''), "
        f"{_utc_iso('p.created_at')} "
        "from position_plans p "
        f"where p.account_id = {p.lit(acc)}::bigint and p.trade_task_id = {p.lit(task_id)}::bigint "
        "order by p.id;",
        PLAN_COLS,
    )


def executed_plans(acc: str, task_id: str) -> list[dict[str, str]]:
    return [row for row in plan_rows(acc, task_id) if row["status"] == "EXECUTED"]


ALERT_COLS = (
    "id", "public_id", "event_key", "event_type", "title", "body",
    "payload_account", "payload_instrument", "payload_interval", "payload_plan",
    "payload_task", "payload_position", "payload_kind",
    "instrument_id", "aggregated_count", "created_at",
)


def alert_rows(user_id: str, instrument_id: str) -> list[dict[str, str]]:
    return common.pg_readonly_rows(
        "select e.id::text, e.public_id::text, e.event_key, e.event_type, "
        "replace(replace(e.title, E'\\t', ' '), E'\\n', ' '), "
        "replace(replace(e.body, E'\\t', ' '), E'\\n', ' '), "
        "coalesce(e.payload::jsonb ->> 'accountId', ''), "
        "coalesce(e.payload::jsonb ->> 'instrumentId', ''), "
        "coalesce(e.payload::jsonb ->> 'interval', ''), "
        "coalesce(e.payload::jsonb ->> 'planPublicId', ''), "
        "coalesce(e.payload::jsonb ->> 'tradeTaskId', ''), "
        "coalesce(e.payload::jsonb ->> 'positionId', ''), "
        "coalesce(e.payload::jsonb ->> 'kind', ''), "
        "coalesce(e.instrument_id, ''), e.aggregated_count::text, "
        f"{_utc_iso('e.created_at')} "
        "from alert_events e "
        f"where e.user_id = {p.lit(user_id)}::bigint and e.event_type = 'SL_TP_TRIGGERED' "
        f"and e.instrument_id = {p.lit(instrument_id)} order by e.id;",
        ALERT_COLS,
    )


def candle_1h_row(instrument_id: str, open_time: datetime) -> dict[str, str] | None:
    rows = common.pg_readonly_rows(
        f"select {_utc_iso('c.open_time')}, c.open::text, c.close::text, coalesce(c.source, '') "
        "from candles c "
        f"where c.instrument_id = {p.lit(instrument_id)} and c.interval = '1h' "
        f"and c.open_time = {p.lit(common.iso_z(open_time))}::timestamptz;",
        ("open_time", "open", "close", "source"),
    )
    return rows[0] if rows else None


def candle_counts(instrument_id: str) -> dict[str, str]:
    rows = common.pg_readonly_rows(
        "select c.interval, count(*)::text, min(c.close)::text, max(c.close)::text "
        "from candles c "
        f"where c.instrument_id = {p.lit(instrument_id)} "
        "group by c.interval order by c.interval;",
        ("interval", "cnt", "min_close", "max_close"),
    )
    return {row["interval"]: row["cnt"] for row in rows}


def tag_rows(acc: str, a_id: str, b_id: str) -> list[dict[str, str]]:
    return common.pg_readonly_rows(
        "select p.trade_task_id::text, pt.position_id::text, pt.layer, coalesce(pt.period, ''), "
        "coalesce(pt.risk_amount::text, ''), "
        f"{_utc_iso('pt.created_at')} "
        "from positions p join position_tags pt on pt.position_id = p.id "
        f"where p.account_id = {p.lit(acc)}::bigint "
        f"and p.trade_task_id in ({p.lit(a_id)}::bigint, {p.lit(b_id)}::bigint) "
        "order by p.trade_task_id, pt.id;",
        ("task", "position_id", "layer", "period", "risk_amount", "created_at"),
    )


def trade_task_row(task_id: str) -> dict[str, str]:
    rows = common.pg_readonly_rows(
        "select t.id::text, case when t.enabled then 'true' else 'false' end, "
        "coalesce(t.allocation_id::text, ''), coalesce(t.risk_pct::text, '') "
        f"from trade_tasks t where t.id = {p.lit(task_id)}::bigint;",
        ("id", "enabled", "alloc", "risk_pct"),
    )
    return rows[0] if rows else {}


def positions_tab(api: Any, task_public_id: str) -> tuple[int, list[dict[str, Any]], Any]:
    status, body = common.get_page_raw(api, task_public_id, "positions", 50)
    items = body.get("items") if isinstance(body, dict) else None
    total = body.get("total") if isinstance(body, dict) else None
    return status, (items if isinstance(items, list) else []), total


def fetch_alerts(api: Any, instrument_id: str) -> tuple[int, Any]:
    path = (
        "/api/v1/alert-events?eventType=SL_TP_TRIGGERED&instrumentId="
        + quote(str(instrument_id), safe="")
        + "&size=50"
    )
    return common.call_raw(api, "GET", path, None)


def fetch_ledger(api: Any, account_public_id: str) -> tuple[int, Any]:
    path = "/api/v1/positions/ledger?accountPublicId=" + quote(str(account_public_id), safe="")
    return common.call_raw(api, "GET", path, None)


# ---------------------------------------------------------------------------
# 准备：r17 prepare 的 r18 版本 + S6 预热 / 补缺 K 线
# ---------------------------------------------------------------------------


def add_trade_s6(
    report: Any, ctx: dict[str, Any], tag: str, strategy_public_id: str,
    interval: str, amount: str, risk_pct: str, title: str,
) -> dict[str, str]:
    api = ctx["api"]
    status, body = common.call_raw(api, "POST", TASKS, {
        "accountPublicId": ctx["accountPublicId"],
        "strategyPublicId": strategy_public_id,
        "instrumentId": ctx["instrumentId"],
        "interval": interval,
        "amount": amount,
        "riskPct": risk_pct,
        "executionMode": "AUTO",
        "name": f"r18 s6 {title}",
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.require(
        f"{tag} POST /api/v1/trade-tasks 返回 201（interval={interval} amount={amount} riskPct={risk_pct} AUTO）",
        ok, f"status={status} body={fmt(body, 300)}",
    )
    public_id = str(body["publicId"])
    ctx["trades"].append(public_id)
    # 先登记到 cleanup 的停用并平仓列表：中途失败或 --smoke 提前返回时也能收尾
    if public_id not in ctx["disableClose"]:
        ctx["disableClose"].append(public_id)
    report.check(
        f"{tag} 创建响应 riskPct={risk_pct}（与 S6 设定一致）",
        str(body.get("riskPct")) == risk_pct,
        f"riskPct={body.get('riskPct')!r}",
    )
    enabled = common.enable_trade(api, report, f"{tag} POST /enable", public_id)
    return {"publicId": public_id, "alloc": str(enabled.get("allocationPublicId") or "")}


def prepare_s6(report: Any, ctx: dict[str, Any]) -> None:
    """注册登录、建账户、S6 预热 + 补缺 5m K 线、SQL 断言、建策略与 A/B 交易。"""
    api_base, secret = common.require_env()
    started = common.utc_now()
    sched = s6_schedule(started)
    h0, floor5, b0 = sched["H0"], sched["floor5"], sched["b0"]
    live_hour_end = sched["live_hour_end"]
    n = int(sched["n"])
    if n not in (6, 9, 12):
        raise p.RunFailure(f"S6 时间规则异常：live_hour_end - b0 应为 6 / 9 / 12 根 5m，实际 n={n}")

    api, _ = common.register_user("r18s6", started)
    ing = common.IngestClient(api_base, secret)
    symbol = common.new_symbol()
    ctx.update({"api": api, "ing": ing, "symbol": symbol, "b0": b0, "scenario": "S6"})
    ctx["b0Text"] = common.iso_z(b0)
    s6 = ctx.setdefault("s6", {})
    s6.update({
        "startedAt": common.iso_z(started),
        "H0": common.iso_z(h0),
        "floor5": common.iso_z(floor5),
        "b0": common.iso_z(b0),
        "liveHourEnd": common.iso_z(live_hour_end),
        "b0ShiftedToHour": sched["shifted"],
        "liveBarCount": n,
        "symbol": symbol,
    })
    say(
        f"场景 S6：now={common.iso_z(started)} H0={common.iso_z(h0)} floor5={common.iso_z(floor5)} "
        f"B0={common.iso_z(b0)} live_hour_end={common.iso_z(live_hour_end)} n={n} "
        f"(A 周期 {A_INT}，B 周期 {B_INT} 由 3 根 5m 聚合)，标的 {symbol}"
    )
    account = common.create_account(api, report, "S6 准备", f"r18 s6 {symbol}")
    ctx["accountPublicId"] = str(account["publicId"])

    # 预热：从 H0 − LOOKBACK_HOURS 的整点起，到 floor5 为止已收盘的 5m 十字星（含上一完整小时 12 根）
    start_open = h0 - timedelta(hours=LOOKBACK_HOURS)
    warmup_opens: list[datetime] = []
    cursor = start_open
    while cursor < floor5 and cursor < started:
        warmup_opens.append(cursor)
        cursor += BAR
    report.require(
        "预热窗口包含上一完整小时（≥12 根已收盘 5m 十字星）",
        len(warmup_opens) >= 12,
        f"warmup={len(warmup_opens)} [{common.iso_z(start_open)}, {common.iso_z(floor5)})",
    )
    body = p.ingest(
        report, ing,
        f"S6 预热 5m 十字星 {len(warmup_opens)} 根（[{common.iso_z(start_open)}, {common.iso_z(floor5)})，o=c=100）",
        [p.candle(symbol, "5m", open_time, 100, 100) for open_time in warmup_opens],
    )
    items = body.get("checkpoints")
    ctx["instrumentId"] = (
        str(items[0].get("instrumentId"))
        if isinstance(items, list) and items and isinstance(items[0], dict)
        else ""
    )
    report.require("预热响应带回 instrumentId", bool(ctx["instrumentId"]), common.body_text(body, 300))
    instr = ctx["instrumentId"]

    # 只读 SQL 断言：上一完整小时恰 1 根 1h（open=H0−1h、close=100，即初始标记价）；15m ≥ 2；无 4h / 1d
    hour_row = candle_1h_row(instr, h0 - timedelta(hours=1))
    counts = candle_counts(instr)
    report.check(
        "预热后只有 1 根 1h K 线，open_time = H0 − 1h、close = 100（即初始标记价 100）",
        hour_row is not None and p.near(dec(hour_row["close"]), Decimal("100"))
        and hour_row["open_time"] == common.iso_z(h0 - timedelta(hours=1))
        and counts.get("1h") == "1",
        fmt({"hour1h": hour_row, "counts": counts}),
    )
    report.check(
        "预热后服务端已聚合出 15m K 线且根数 ≥ 2（未直接摄入 15m）",
        counts.get("15m", "0").isdigit() and int(counts.get("15m", "0")) >= 2,
        fmt(counts),
    )
    report.check(
        "预热后没有 4h / 1d K 线（小时不足 4 根，日线不足 6 根 4h）",
        counts.get("4h", "0") == "0" and counts.get("1d", "0") == "0",
        fmt(counts),
    )
    s6["warmup"] = {
        "count": len(warmup_opens),
        "from": common.iso_z(start_open),
        "to": common.iso_z(floor5),
        "hour1h": hour_row,
        "countsByInterval": counts,
    }

    # 补缺 K 线：[floor5, b0) 尚未收盘的 5m，在各自收盘后 2 秒投十字星 100
    missing: list[str] = []
    cursor = floor5
    while cursor < b0:
        common.wait_until(cursor + BAR + timedelta(seconds=2), f"补缺 5m {common.iso_z(cursor)}")
        p.ingest(
            report, ing,
            f"补缺 5m（{common.iso_z(cursor)} → {common.iso_z(cursor + BAR)}，o=100 c=100）",
            [p.candle(symbol, "5m", cursor, 100, 100)],
        )
        missing.append(common.iso_z(cursor))
        cursor += BAR
    after_counts = candle_counts(instr)
    say(
        f"补缺 K 线 {len(missing)} 根已投递；此刻 1h 根数={after_counts.get('1h', '0')}"
        "（若 b0 为整点，当前小时也已聚合出 1h、收盘 100 属预期）"
    )
    s6["missingBars"] = missing
    s6["countsAfterMissing"] = after_counts

    # 策略：只买；5m 与 15m 分支 stop / target 不同
    ctx["strategies"]["buy"] = p.create_strategy(
        api, report, "S6 准备",
        f"r18-s6-buy-{symbol}", S6_SOURCE,
    )
    ctx["accId"] = p.account_db_id(ctx["accountPublicId"])
    report.require("账户已入库", bool(ctx["accId"]), ctx["accountPublicId"])

    # 同策略同桶两笔交易：A(5m, 1000, riskPct 0.5)、B(15m, 800, riskPct 0.25)
    trade_a = add_trade_s6(report, ctx, "A", ctx["strategies"]["buy"], A_INT, "1000", "0.5", "A 短周期 5m")
    trade_b = add_trade_s6(report, ctx, "B", ctx["strategies"]["buy"], B_INT, "800", "0.25", "B 长周期 15m")
    p.require_same_bucket(report, trade_a, trade_b)
    a_id, b_id = p.task_db_id(trade_a["publicId"]), p.task_db_id(trade_b["publicId"])
    bucket_id = p.allocation_db_id(trade_a["alloc"])
    report.require(
        "A、B 两笔交易已入库且落在同一资金桶",
        bool(a_id) and bool(b_id) and bool(bucket_id) and trade_a["alloc"] == trade_b["alloc"],
        f"A={a_id} B={b_id} bucket={bucket_id}",
    )
    ctx["allocationPublicId"] = trade_a["alloc"]
    user_id = common.pg_readonly_scalar(
        f"select user_id::text from accounts where id = {p.lit(ctx['accId'])}::bigint;"
    )
    report.require("账户归属用户已入库（只读 SQL）", user_id.isdigit(), f"user_id={user_id}")

    ta_row, tb_row = trade_task_row(a_id), trade_task_row(b_id)
    report.check(
        "S6 交易配置（只读 SQL）：A/B 均 enabled=true、同桶、riskPct 分别为 0.5 / 0.25",
        ta_row.get("enabled") == "true" and tb_row.get("enabled") == "true"
        and ta_row.get("alloc") == bucket_id and tb_row.get("alloc") == bucket_id
        and p.near(dec(ta_row.get("risk_pct")), Decimal("0.5"))
        and p.near(dec(tb_row.get("risk_pct")), Decimal("0.25")),
        fmt({"A": ta_row, "B": tb_row}),
    )

    s6.update({
        "accId": ctx["accId"],
        "userId": user_id,
        "a_id": a_id,
        "b_id": b_id,
        "tradeA": trade_a["publicId"],
        "tradeB": trade_b["publicId"],
        "bucket_id": bucket_id,
        "allocationPublicId": trade_a["alloc"],
        "instrumentId": instr,
        "accountPublicId": ctx["accountPublicId"],
        "preparedAt": common.iso_z(common.utc_now()),
    })
    say(
        f"A(id={a_id}, {trade_a['publicId']}) 与 B(id={b_id}, {trade_b['publicId']}) 已开启，"
        f"同桶 bucket={bucket_id}（allocation={trade_a['alloc']}）"
    )


# ---------------------------------------------------------------------------
# S6 场景
# ---------------------------------------------------------------------------


def scenario_s6(report: Any, ctx: dict[str, Any], smoke: bool) -> None:
    api, ing, acc = ctx["api"], ctx["ing"], ctx["accId"]
    s6 = ctx["s6"]
    a_pub, b_pub = s6["tradeA"], s6["tradeB"]
    a_id, b_id, bucket_id, instr = s6["a_id"], s6["b_id"], s6["bucket_id"], ctx["instrumentId"]
    user_id = s6["userId"]
    alloc_pub = s6["allocationPublicId"]
    live_hour_end = common.parse_instant(s6["liveHourEnd"])
    n = int(s6["liveBarCount"])

    # —— #1..#3：第 1 根 15m 开 100 收 104 → B 买入；A 无信号 ——
    p.bar(report, ing, ctx, 1, 100, 100, "十字星")
    p.bar(report, ing, ctx, 2, 104, 104, "十字星（跳空）")
    p.bar(report, ing, ctx, 3, 104, 104, "十字星；第 1 根 15m 开 100 收 104 → B 买入")
    row_b = p.wait_filled(
        report, acc, "B 的开仓单成交（15m 信号，归因 B）",
        lambda row: row["task"] == b_id and row["effect"] == "OPEN",
        timeout_sec=90.0,
    )
    pos_b = p.shares(acc, b_id)
    report.require(
        "B 持仓恰好一行且落在共享桶",
        len(pos_b) == 1 and pos_b[0]["alloc"] == bucket_id and pos_b[0]["task"] == b_id,
        fmt(pos_b),
    )
    report.check(
        "B 的开仓单归因 B、落在共享桶",
        row_b["alloc"] == bucket_id and row_b["task"] == b_id,
        fmt(row_b),
    )
    report.check(
        "第 3 根 5m 收盘后：A 没有仓位、没有订单（前三根十字星无信号）",
        not p.shares(acc, a_id) and all(row["task"] != a_id for row in p.rows_orders(acc)),
        fmt(p.rows_positions(acc)),
    )
    b_plans = executed_plans(acc, b_id)
    report.require(
        "B 的 EXECUTED 计划恰有 1 条，stop=97.76、target=130（15m 分支）",
        len(b_plans) == 1
        and p.near(dec(b_plans[0]["stop"]), Decimal("97.76"))
        and p.near(dec(b_plans[0]["target"]), Decimal("130")),
        fmt(b_plans, 600),
    )
    plan_b = b_plans[0]
    s6["bFilledAt"] = common.iso_z(common.utc_now())
    s6["orderB"] = {k: row_b.get(k) for k in ("id", "public_id", "side", "dir", "effect", "status", "qty", "price", "alloc", "task")}
    s6["planB"] = {k: plan_b.get(k) for k in ("public_id", "task", "status", "stop", "target", "risk_budget", "qty", "period", "side")}

    # —— #4：上涨 104→108 → A 买入；不是 15m 桶边界，B 不评估 ——
    p.bar(report, ing, ctx, 4, 104, 108, "上涨 → A 买入（5m 信号）；不是 15m 桶边界，B 不评估")
    try:
        row_a = p.wait_filled(
            report, acc, "A 的开仓单成交（5m 信号，归因 A）",
            lambda row: row["task"] == a_id and row["effect"] == "OPEN",
            timeout_sec=90.0,
        )
    except p.RunFailure:
        diag = plan_rows(acc, a_id)
        report.check(
            "失败诊断：A 的计划状态 / 执行说明（被风控拦截时不会成交）",
            False,
            fmt(diag, 600),
        )
        raise
    pos_a = p.shares(acc, a_id)
    report.require(
        "A 持仓恰好一行且落在共享桶",
        len(pos_a) == 1 and pos_a[0]["alloc"] == bucket_id and pos_a[0]["task"] == a_id,
        fmt(pos_a),
    )
    report.check(
        "A 的开仓单归因 A、落在共享桶",
        row_a["alloc"] == bucket_id and row_a["task"] == a_id,
        fmt(row_a),
    )
    snap_a, snap_b = dict(pos_a[0]), dict(pos_b[0])
    report.check(
        "A、B 的持仓行可区分（不同持仓行、trade_task_id 分别归 A / B，成本不同）",
        snap_a["id"] != snap_b["id"]
        and snap_a["task"] == a_id and snap_b["task"] == b_id
        and snap_a["alloc"] == snap_b["alloc"] == bucket_id
        and (snap_a["qty"] != snap_b["qty"] or snap_a["avg"] != snap_b["avg"]),
        fmt(p.rows_positions(acc)),
    )
    a_plans = executed_plans(acc, a_id)
    report.require(
        "A 的 EXECUTED 计划恰有 1 条，stop=99.36、target=135（5m 分支）",
        len(a_plans) == 1
        and p.near(dec(a_plans[0]["stop"]), Decimal("99.36"))
        and p.near(dec(a_plans[0]["target"]), Decimal("135")),
        fmt(a_plans, 600),
    )
    plan_a = a_plans[0]
    s6["aFilledAt"] = common.iso_z(common.utc_now())
    s6["orderA"] = {k: row_a.get(k) for k in ("id", "public_id", "side", "dir", "effect", "status", "qty", "price", "alloc", "task")}
    s6["planA"] = {k: plan_a.get(k) for k in ("public_id", "task", "status", "stop", "target", "risk_budget", "qty", "period", "side")}
    s6["positions"] = {"A": snap_a, "B": snap_b}
    s6["positionIds"] = {"A": snap_a["id"], "B": snap_b["id"]}

    if smoke:
        for tag, pub in (("A", a_pub), ("B", b_pub)):
            p.require_running(report, api, tag, pub)
        ta_s, tb_s = trade_task_row(a_id), trade_task_row(b_id)
        report.check(
            "smoke：A、B 各一行持仓、同桶、trade_task_id 归属正确，两笔交易均 RUNNING/enabled（API + SQL）",
            len(p.rows_positions(acc)) == 2
            and snap_a["alloc"] == snap_b["alloc"] == bucket_id
            and ta_s.get("enabled") == "true" and tb_s.get("enabled") == "true",
            fmt({"positions": p.rows_positions(acc), "A": ta_s, "B": tb_s}),
        )
        s6["smoke"] = True
        s6["smokeFinishedAt"] = common.iso_z(common.utc_now())
        say("smoke：A、B 两笔开仓已完成，不等待整点；由 cleanup 停用并平仓 A、B")
        return

    # —— 断言 1：#4 成交后等 ≥70s（两轮监控）：无 SL_TP_TRIGGERED 事件；持仓与状态正确 ——
    say("等 70s（≥ 两轮 30s 风控监控）后断言尚无 SL_TP_TRIGGERED 告警")
    time.sleep(70)
    s6["afterB4WaitAt"] = common.iso_z(common.utc_now())
    st_none, body_none = fetch_alerts(api, instr)
    items_none = body_none.get("items") if isinstance(body_none, dict) else None
    total_none = body_none.get("total") if isinstance(body_none, dict) else None
    report.check(
        "断言 1：4 根 5m 后（≥70s）告警 API 对 SL_TP_TRIGGERED / 本标的 total=0、items 为空",
        st_none == 200 and isinstance(body_none, dict) and total_none == 0
        and isinstance(items_none, list) and len(items_none) == 0,
        f"status={st_none} total={total_none} items={fmt(items_none, 300)}",
    )
    rows_none = alert_rows(user_id, instr)
    report.check(
        "断言 1：4 根 5m 后（≥70s）只读 SQL alert_events 中本用户本标的无 SL_TP_TRIGGERED 行",
        len(rows_none) == 0,
        fmt(rows_none, 400),
    )
    rows_pos = p.rows_positions(acc)
    shares_a, shares_b = p.shares(acc, a_id), p.shares(acc, b_id)
    report.check(
        "断言 1：A、B 各恰好一行持仓，同桶，trade_task_id 分别归 A / B（只读 SQL）",
        len(rows_pos) == 2 and len(shares_a) == 1 and len(shares_b) == 1
        and shares_a[0]["alloc"] == bucket_id and shares_b[0]["alloc"] == bucket_id
        and shares_a[0]["task"] == a_id and shares_b[0]["task"] == b_id
        and p.same_share(shares_a[0], snap_a) and p.same_share(shares_b[0], snap_b),
        fmt(rows_pos),
    )
    p.require_running(report, api, "断言 1：A", a_pub)
    p.require_running(report, api, "断言 1：B", b_pub)
    view_a, view_b = p.task_view(api, a_pub), p.task_view(api, b_pub)
    report.check(
        "断言 1：A、B 交易视图均为 RUNNING/enabled 且 allocationPublicId = 共享桶（API）",
        view_a.get("status") == "RUNNING" and view_a.get("enabled") is True
        and view_b.get("status") == "RUNNING" and view_b.get("enabled") is True
        and view_a.get("allocationPublicId") == alloc_pub
        and view_b.get("allocationPublicId") == alloc_pub,
        fmt({
            "A": {k: view_a.get(k) for k in ("status", "enabled", "allocationPublicId")},
            "B": {k: view_b.get(k) for k in ("status", "enabled", "allocationPublicId")},
        }),
    )
    ta_1, tb_1 = trade_task_row(a_id), trade_task_row(b_id)
    report.check(
        "断言 1：只读 SQL trade_tasks 中 A、B 均 enabled=true 且 allocation_id = 共享桶",
        ta_1.get("enabled") == "true" and ta_1.get("alloc") == bucket_id
        and tb_1.get("enabled") == "true" and tb_1.get("alloc") == bucket_id,
        fmt({"A": ta_1, "B": tb_1}),
    )

    # 触发前取 EXECUTED 计划 publicId（断言 2 的事件键需要）
    exec_a_pre, exec_b_pre = executed_plans(acc, a_id), executed_plans(acc, b_id)
    report.require(
        "触发前：A、B 各自恰有一条 EXECUTED 计划（只读 SQL）",
        len(exec_a_pre) == 1 and len(exec_b_pre) == 1,
        fmt({"A": plan_rows(acc, a_id), "B": plan_rows(acc, b_id)}, 600),
    )
    plan_a, plan_b = exec_a_pre[0], exec_b_pre[0]
    key_a = f"sl-tp:{acc}:{instr}:{plan_a['public_id']}:STOP_LOSS"
    key_b = f"sl-tp:{acc}:{instr}:{plan_b['public_id']}:STOP_LOSS"
    expected_keys = {key_a, key_b}

    # —— 第 5 根下跌、第 6..n−1 根十字星、第 n 根 100→96 压 1h 收盘到 96 ——
    p.bar(report, ing, ctx, 5, 108, 100, "下跌 → 只买策略不产生信号")
    for k in range(6, n):
        p.bar(report, ing, ctx, k, 100, 100, "十字星（15m 非阳线，B 不再买入）")
    p.bar(
        report, ing, ctx, n, 100, 96,
        f"整点前最后一根（100→96）；开盘 {common.iso_z(live_hour_end - BAR)} → 本小时 12 根 5m 齐全，1h 收盘 96",
    )
    s6["lastBarIngestedAt"] = common.iso_z(common.utc_now())

    # 只读 SQL 轮询 ≤60s 直到 1h K 线 open_time=live_hour_end−1h、close=96
    target_hour_open = live_hour_end - timedelta(hours=1)
    row_1h = wait_for(
        report,
        "断言 2（前提）：最后 5m 投完后 ≤60s 出现 1h K 线 open_time=live_hour_end−1h、close=96",
        lambda: (
            row if (row := candle_1h_row(instr, target_hour_open)) is not None
            and p.near(dec(row["close"]), Decimal("96")) else None
        ),
        60.0, 2.0,
        detail_fn=lambda: fmt(candle_1h_row(instr, target_hour_open)),
    )
    report.check(
        "断言 2：1h K 线 open_time = live_hour_end − 1h、close = 96（只读 SQL）",
        row_1h["open_time"] == common.iso_z(target_hour_open)
        and p.near(dec(row_1h["close"]), Decimal("96")),
        fmt(row_1h),
    )
    s6["markCandle1h"] = row_1h
    s6["markChangedAt"] = common.iso_z(common.utc_now())

    # —— 断言 2：轮询 ≤120s 直到恰好 2 行 SL_TP_TRIGGERED，event_key 分别指向 A、B 计划 ——
    def probe_trigger() -> list[dict[str, str]] | None:
        rows = alert_rows(user_id, instr)
        if len(rows) == 2 and {row["event_key"] for row in rows} == expected_keys:
            return rows
        return None

    alert_now = wait_for(
        report,
        "断言 2：1h 收盘 96 后 ≤120s alert_events 恰有 2 行 SL_TP_TRIGGERED（event_key 分别指向 A、B 计划）",
        probe_trigger,
        120.0, 2.0,
        detail_fn=lambda: fmt(alert_rows(user_id, instr), 600),
    )
    report.check(
        "断言 2：恰好 2 行 SL_TP_TRIGGERED，event_key 分别为 sl-tp:<accId>:<instrumentId>:<A 计划>:STOP_LOSS 与 B 的",
        len(alert_now) == 2 and {row["event_key"] for row in alert_now} == expected_keys,
        fmt([{k: row[k] for k in ("event_key", "event_type", "aggregated_count", "created_at")} for row in alert_now], 500),
    )
    st_alerts, body_alerts = fetch_alerts(api, instr)
    api_items = body_alerts.get("items") if isinstance(body_alerts, dict) else None
    api_total = body_alerts.get("total") if isinstance(body_alerts, dict) else None
    report.check(
        "断言 2：告警 API（eventType=SL_TP_TRIGGERED + instrumentId）total=2 且返回 2 条本标的 SL_TP_TRIGGERED 事件",
        st_alerts == 200 and isinstance(body_alerts, dict) and api_total == 2
        and isinstance(api_items, list) and len(api_items) == 2
        and all(item.get("eventType") == "SL_TP_TRIGGERED" and item.get("instrumentId") == instr for item in api_items),
        f"status={st_alerts} total={api_total} items={fmt([{k: i.get(k) for k in ('publicId', 'eventType', 'instrumentId', 'aggregatedCount')} for i in api_items] if isinstance(api_items, list) else api_items, 500)}",
    )
    pub_ids_before = sorted(row["public_id"] for row in alert_now)
    s6["triggerDetectedAt"] = common.iso_z(common.utc_now())
    s6["eventKeys"] = {"A": key_a, "B": key_b}
    s6["alerts"] = [
        {
            "publicId": row["public_id"],
            "eventKey": row["event_key"],
            "aggregatedCount": int(row["aggregated_count"]),
            "createdAt": row["created_at"],
            "title": row["title"],
            "instrumentId": row["instrument_id"],
        }
        for row in alert_now
    ]

    # —— 断言 3：每条事件自洽（payload 三字段同属一笔交易、kind、instrumentId、正文引用的计划一致） ——
    by_key = {row["event_key"]: row for row in alert_now}
    api_by_pub = {
        str(item.get("publicId")): item
        for item in (api_items if isinstance(api_items, list) else [])
        if isinstance(item, dict)
    }
    for tag, key, exp_plan, exp_task, exp_task_pub, exp_pos, other_plan in (
        ("A", key_a, plan_a["public_id"], a_id, a_pub, snap_a["id"], plan_b["public_id"]),
        ("B", key_b, plan_b["public_id"], b_id, b_pub, snap_b["id"], plan_a["public_id"]),
    ):
        row = by_key.get(key, {})
        text_sql = f"{row.get('title', '')} {row.get('body', '')}"
        api_item = api_by_pub.get(row.get("public_id", ""))
        api_dict = api_item if isinstance(api_item, dict) else {}
        text_api = f"{api_dict.get('title') or ''} {api_dict.get('body') or ''}"
        detail = api_dict.get("detail") if isinstance(api_dict.get("detail"), dict) else {}
        facts = detail.get("facts") if isinstance(detail.get("facts"), list) else []
        fact_pairs = {
            str(fact.get("label")): str(fact.get("value") or "")
            for fact in facts if isinstance(fact, dict)
        }
        links = detail.get("links") if isinstance(detail.get("links"), list) else []
        trade_links = [
            link for link in links
            if isinstance(link, dict) and link.get("kind") == "trade"
        ]
        conds = {
            "payload.planPublicId=本交易计划": row.get("payload_plan") == exp_plan,
            "payload.tradeTaskId=本交易数字 id": row.get("payload_task") == exp_task,
            "payload.positionId=本交易持仓行 id": row.get("payload_position") == exp_pos,
            "payload.kind=STOP_LOSS": row.get("payload_kind") == "STOP_LOSS",
            "payload.instrumentId=本标的": row.get("payload_instrument") == instr,
            "payload.accountId=本账户": row.get("payload_account") == acc,
            "alert_events.instrument_id=本标的": row.get("instrument_id") == instr,
            "SQL 标题/正文引用本计划 publicId": exp_plan in text_sql,
            "SQL 标题/正文未引用另一交易计划": other_plan not in text_sql,
            "API 标题/正文引用本计划 publicId": exp_plan in text_api,
            "API 标题/正文未引用另一交易计划": other_plan not in text_api,
            "API 详情触发条件含「触发止损」与本标的": "触发止损" in str(detail.get("trigger") or "")
            and instr in str(detail.get("trigger") or ""),
            "API 详情事实 类型=止损": fact_pairs.get("类型") == "止损",
            "API 详情事实 标的含本标的": instr in fact_pairs.get("标的", ""),
            "API 详情交易深链指向本交易": len(trade_links) == 1
            and trade_links[0].get("tradeTaskPublicId") == exp_task_pub,
        }
        bad = [name for name, ok in conds.items() if not ok]
        report.check(
            f"断言 3：事件 {tag} 自洽（payload 的 planPublicId / tradeTaskId / positionId 与本交易一致；"
            "kind=STOP_LOSS；标题或正文引用的计划 publicId 与 payload 一致；API 详情交易深链指向本交易；无跨交易混搭）",
            not bad,
            f"bad={bad} payload={{'plan': {row.get('payload_plan')!r}, 'task': {row.get('payload_task')!r}, "
            f"'pos': {row.get('payload_position')!r}, 'kind': {row.get('payload_kind')!r}, "
            f"'instrument': {row.get('payload_instrument')!r}, 'account': {row.get('payload_account')!r}}} "
            f"apiDetail={{'trigger': {detail.get('trigger')!r}, 'facts': {fmt(facts, 300)}, 'links': {fmt(links, 200)}}} "
            f"body={fmt(row.get('body', ''), 300)}",
        )

    # —— 断言 4：计划的归属与止损来自数据库（只读 SQL） ——
    exec_a_now, exec_b_now = executed_plans(acc, a_id), executed_plans(acc, b_id)
    if len(exec_a_now) == 1 and len(exec_b_now) == 1:
        plan_a, plan_b = exec_a_now[0], exec_b_now[0]
    report.check(
        "断言 4：position_plans 中 A、B 各自那条 EXECUTED 计划的 trade_task_id 分别归 A / B；"
        "input.stop 分别 = 99.36 / 97.76、target 分别 = 135 / 130（Decimal），A.stop ≠ B.stop",
        len(exec_a_now) == 1 and len(exec_b_now) == 1
        and plan_a["task"] == a_id and plan_b["task"] == b_id
        and p.near(dec(plan_a["stop"]), Decimal("99.36"))
        and p.near(dec(plan_b["stop"]), Decimal("97.76"))
        and p.near(dec(plan_a["target"]), Decimal("135"))
        and p.near(dec(plan_b["target"]), Decimal("130"))
        and not p.near(dec(plan_a["stop"]), dec(plan_b["stop"]))
        and not p.near(dec(plan_a["target"]), dec(plan_b["target"])),
        fmt({
            "A": {k: plan_a.get(k) for k in ("public_id", "task", "status", "stop", "target", "risk_budget", "qty", "period", "side")},
            "B": {k: plan_b.get(k) for k in ("public_id", "task", "status", "stop", "target", "risk_budget", "qty", "period", "side")},
        }, 600),
    )
    report.check(
        "断言 4：两份计划的 computed.riskBudget 非空且不同（riskPct 0.5 / 0.25 的后果）",
        dec(plan_a["risk_budget"]) is not None and dec(plan_b["risk_budget"]) is not None
        and not p.near(dec(plan_a["risk_budget"]), dec(plan_b["risk_budget"])),
        f"A.riskBudget={plan_a['risk_budget']!r} B.riskBudget={plan_b['risk_budget']!r}",
    )
    s6["planA"] = {k: plan_a.get(k) for k in ("public_id", "task", "status", "stop", "target", "risk_budget", "qty", "period", "side")}
    s6["planB"] = {k: plan_b.get(k) for k in ("public_id", "task", "status", "stop", "target", "risk_budget", "qty", "period", "side")}

    # —— 断言 5：再等 ≥70s 仍恰好 2 行，aggregated_count 都是 1 ——
    say("再等 70s（≥ 两轮监控）复查告警无重复 / 未聚合")
    time.sleep(70)
    s6["alertsRecheckedAt"] = common.iso_z(common.utc_now())
    rows_again = alert_rows(user_id, instr)
    report.check(
        "断言 5：触发后再等 ≥70s，只读 SQL 告警仍是原 2 行、aggregated_count 均为 1（无重复告警）",
        len(rows_again) == 2
        and sorted(row["public_id"] for row in rows_again) == pub_ids_before
        and all(row["aggregated_count"] == "1" for row in rows_again),
        fmt([{k: row[k] for k in ("public_id", "event_key", "aggregated_count")} for row in rows_again], 500),
    )
    st_again, body_again = fetch_alerts(api, instr)
    items_again = body_again.get("items") if isinstance(body_again, dict) else None
    total_again = body_again.get("total") if isinstance(body_again, dict) else None
    report.check(
        "断言 5：触发后再等 ≥70s，告警 API 仍是原 2 行、aggregatedCount 均为 1",
        st_again == 200 and total_again == 2 and isinstance(items_again, list) and len(items_again) == 2
        and sorted(str(item.get("publicId")) for item in items_again) == pub_ids_before
        and all(item.get("aggregatedCount") == 1 for item in items_again),
        f"status={st_again} total={total_again} items={fmt([{k: i.get(k) for k in ('publicId', 'aggregatedCount')} for i in items_again] if isinstance(items_again, list) else items_again, 400)}",
    )

    # —— 断言 6：标签（轮询 ≤150s） ——
    def probe_tags() -> list[dict[str, str]] | None:
        rows = tag_rows(acc, a_id, b_id)
        tasks = {row["task"] for row in rows}
        if len(rows) == 2 and tasks == {a_id, b_id}:
            return rows
        return None

    tag_list = wait_for(
        report,
        "断言 6：≤150s 内 position_tags 中 A、B 的持仓行各恰有一条（标签对账 60s 周期）",
        probe_tags,
        150.0, 3.0,
        detail_fn=lambda: fmt(tag_rows(acc, a_id, b_id), 500),
    )
    tags_by_task = {row["task"]: row for row in tag_list}
    tag_a, tag_b = tags_by_task.get(a_id, {}), tags_by_task.get(b_id, {})
    risk_a, risk_b = dec(plan_a["risk_budget"]), dec(plan_b["risk_budget"])
    report.check(
        "断言 6：position_tags 中 A、B 的持仓行各恰有一条；risk_amount 分别等于各自计划 computed.riskBudget；"
        "两者不相等，B 标签 ≠ A 的 riskBudget、A 标签 ≠ B 的 riskBudget（只读 SQL）",
        len(tag_list) == 2
        and tag_a.get("position_id") == snap_a["id"] and tag_b.get("position_id") == snap_b["id"]
        and p.near(dec(tag_a.get("risk_amount")), risk_a)
        and p.near(dec(tag_b.get("risk_amount")), risk_b)
        and not p.near(risk_a, risk_b)
        and not p.near(dec(tag_a.get("risk_amount")), risk_b)
        and not p.near(dec(tag_b.get("risk_amount")), risk_a),
        fmt({
            "A": tag_a, "B": tag_b,
            "planA.riskBudget": plan_a["risk_budget"], "planB.riskBudget": plan_b["risk_budget"],
        }, 600),
    )
    st_ledger, ledger = fetch_ledger(api, ctx["accountPublicId"])
    ledger_rows = ledger.get("rows") if isinstance(ledger, dict) else None
    ledger_a = [row for row in ledger_rows if str(row.get("positionPublicId")) == snap_a["id"]] if isinstance(ledger_rows, list) else []
    ledger_b = [row for row in ledger_rows if str(row.get("positionPublicId")) == snap_b["id"]] if isinstance(ledger_rows, list) else []
    report.check(
        "断言 6（API 侧）：分仓账本 API 中 A、B 行 riskAmount 分别等于各自计划 riskBudget（与 position_tags 一致）",
        st_ledger == 200 and len(ledger_a) == 1 and len(ledger_b) == 1
        and p.near(dec(ledger_a[0].get("riskAmount")), risk_a)
        and p.near(dec(ledger_b[0].get("riskAmount")), risk_b),
        f"status={st_ledger} A={fmt(ledger_a, 300)} B={fmt(ledger_b, 300)}",
    )
    s6["tags"] = {"A": tag_a, "B": tag_b}
    s6["tagsCheckedAt"] = common.iso_z(common.utc_now())

    # —— 断言 7：交易详情持仓页签各自只返回自己的份额，止损 / 止盈等于各自计划 ——
    st_pa, items_a, total_a = positions_tab(api, a_pub)
    st_pb, items_b, total_b = positions_tab(api, b_pub)
    item_a = items_a[0] if len(items_a) == 1 else {}
    item_b = items_b[0] if len(items_b) == 1 else {}
    report.check(
        "断言 7：GET /trade-tasks/{A}/positions 只返回 A 那一行（positionId / tradeTaskPublicId / tradeTaskName / "
        "allocationPublicId），stopPrice=99.36、targetPrice=135（API）",
        st_pa == 200 and total_a == 1 and len(items_a) == 1
        and str(item_a.get("positionId")) == snap_a["id"]
        and item_a.get("tradeTaskPublicId") == a_pub
        and bool(item_a.get("tradeTaskName"))
        and item_a.get("instrumentId") == instr
        and item_a.get("allocationPublicId") == alloc_pub
        and p.near(dec(item_a.get("stopPrice")), dec(plan_a["stop"]))
        and p.near(dec(item_a.get("targetPrice")), dec(plan_a["target"])),
        f"status={st_pa} total={total_a} items={fmt(items_a, 400)}",
    )
    report.check(
        "断言 7：GET /trade-tasks/{B}/positions 只返回 B 那一行（带归属字段），stopPrice=97.76、targetPrice=130（API）",
        st_pb == 200 and total_b == 1 and len(items_b) == 1
        and str(item_b.get("positionId")) == snap_b["id"]
        and item_b.get("tradeTaskPublicId") == b_pub
        and bool(item_b.get("tradeTaskName"))
        and item_b.get("instrumentId") == instr
        and item_b.get("allocationPublicId") == alloc_pub
        and p.near(dec(item_b.get("stopPrice")), dec(plan_b["stop"]))
        and p.near(dec(item_b.get("targetPrice")), dec(plan_b["target"])),
        f"status={st_pb} total={total_b} items={fmt(items_b, 400)}",
    )
    s6["details"] = {
        "A": {k: item_a.get(k) for k in ("positionId", "tradeTaskPublicId", "stopPrice", "targetPrice", "allocationPublicId")},
        "B": {k: item_b.get(k) for k in ("positionId", "tradeTaskPublicId", "stopPrice", "targetPrice", "allocationPublicId")},
    }

    # —— 断言 8：停用并平仓只动 A ——
    orders_before = {row["id"]: dict(row) for row in p.rows_orders(acc)}
    fills_before = len(p.rows_fills(acc))
    cash_before = p.cash_of(acc)
    used_before = p.used_amount(api, alloc_pub)
    snap_a_latest = dict(p.shares(acc, a_id)[0])
    snap_b_latest = dict(p.shares(acc, b_id)[0])
    sql_used_before = dec(common.pg_readonly_scalar(
        f"select coalesce(sum(quantity * avg_price), 0)::text from positions "
        f"where allocation_id = {p.lit(bucket_id)}::bigint;"
    ))
    report.check(
        "断言 8（停用前）：API usedAmount = A、B 份额成本之和；只读 SQL 桶内持仓成本合计一致",
        used_before is not None
        and p.near(used_before, p.cost(snap_a_latest) + p.cost(snap_b_latest))
        and p.near(sql_used_before, p.cost(snap_a_latest) + p.cost(snap_b_latest)),
        f"API usedAmount={used_before} SQL sum={sql_used_before} A={p.cost(snap_a_latest)} B={p.cost(snap_b_latest)}",
    )
    s6["beforeDisable"] = {
        "cash": str(cash_before),
        "usedAmount": str(used_before) if used_before is not None else None,
        "sqlBucketCost": str(sql_used_before),
        "orders": [dict(row) for row in orders_before.values()],
        "fills": fills_before,
        "A": snap_a_latest,
        "B": snap_b_latest,
    }
    disable_a = p.disable_trade(api, report, "断言 8：A（停用并平仓 closePositions=true）", a_pub, True)
    # A 已停用：从 cleanup 列表移除，避免 finally 重复停用；若停用未成功则保留，由 cleanup 再试
    if (
        isinstance(disable_a, dict) and disable_a.get("enabled") is False
        and a_pub in ctx["disableClose"]
    ):
        ctx["disableClose"].remove(a_pub)
    s6["disabledAAt"] = common.iso_z(common.utc_now())
    close_row = p.wait_filled(
        report, acc, "断言 8：A 停用并平仓的平仓单成交（task=A，effect=CLOSE）",
        lambda row: row["id"] not in orders_before and row["task"] == a_id and row["effect"] == "CLOSE",
        timeout_sec=90.0,
    )
    report.check(
        "断言 8：停用平仓单为 SELL / LONG / CLOSE、归因 A、落在共享桶、数量 = A 整份份额、价格 = 最新收盘 96",
        close_row["side"] == "SELL" and close_row["dir"] == "LONG" and close_row["effect"] == "CLOSE"
        and close_row["task"] == a_id and close_row["alloc"] == bucket_id
        and p.near(Decimal(close_row["qty"]), Decimal(snap_a_latest["qty"]))
        and p.near(Decimal(close_row["price"]), Decimal("96")),
        fmt(close_row),
    )
    time.sleep(3)
    p.check_after_reverse(
        report, "断言 8：A 停用并平仓", acc, a_id, snap_a_latest, {"B": snap_b_latest},
        orders_before, fills_before, cash_before, close_row,
    )
    used_after = p.used_amount(api, alloc_pub)
    sql_used_after = dec(common.pg_readonly_scalar(
        f"select coalesce(sum(quantity * avg_price), 0)::text from positions "
        f"where allocation_id = {p.lit(bucket_id)}::bigint;"
    ))
    remaining_rows = p.rows_positions(acc)
    report.check(
        "断言 8：停用并平仓 A 后桶占用只剩 B 的份额成本（API usedAmount 与只读 SQL 一致），"
        "SQL 仅剩 B 一行且 A 的持仓行消失",
        used_after is not None and p.near(used_after, p.cost(snap_b_latest))
        and p.near(sql_used_after, p.cost(snap_b_latest))
        and len(remaining_rows) == 1
        and not p.shares(acc, a_id) and p.same_share(p.shares(acc, b_id)[0], snap_b_latest),
        f"API usedAmount={used_after} SQL sum={sql_used_after} B={p.cost(snap_b_latest)} positions={fmt(remaining_rows, 400)}",
    )
    p.require_running(report, api, "断言 8：B", b_pub)
    st_b_after, items_b_after, total_b_after = positions_tab(api, b_pub)
    st_a_after, items_a_after, total_a_after = positions_tab(api, a_pub)
    report.check(
        "断言 8：停用 A 后 B 的持仓页签仍返回 B 那一行（止损/止盈仍为 B 计划 97.76 / 130），A 的页签为空",
        st_b_after == 200 and total_b_after == 1 and len(items_b_after) == 1
        and str(items_b_after[0].get("positionId")) == snap_b_latest["id"]
        and p.near(dec(items_b_after[0].get("stopPrice")), Decimal("97.76"))
        and p.near(dec(items_b_after[0].get("targetPrice")), Decimal("130"))
        and st_a_after == 200 and total_a_after == 0 and len(items_a_after) == 0,
        f"B={fmt(items_b_after, 400)} A total={total_a_after} items={fmt(items_a_after, 200)}",
    )
    say("停用并平仓 A 后再等 70s（≥ 两轮监控）复查告警未变化")
    time.sleep(70)
    s6["finalAlertsCheckedAt"] = common.iso_z(common.utc_now())
    rows_final = alert_rows(user_id, instr)
    report.check(
        "断言 8：停用并平仓 A 后再等 ≥70s，只读 SQL 告警仍是原 2 行、aggregated_count 均为 1",
        len(rows_final) == 2
        and sorted(row["public_id"] for row in rows_final) == pub_ids_before
        and all(row["aggregated_count"] == "1" for row in rows_final),
        fmt([{k: row[k] for k in ("public_id", "event_key", "aggregated_count")} for row in rows_final], 500),
    )
    st_final, body_final = fetch_alerts(api, instr)
    items_final = body_final.get("items") if isinstance(body_final, dict) else None
    total_final = body_final.get("total") if isinstance(body_final, dict) else None
    report.check(
        "断言 8：停用并平仓 A 后再等 ≥70s，告警 API 仍是原 2 行、aggregatedCount 均为 1",
        st_final == 200 and total_final == 2 and isinstance(items_final, list) and len(items_final) == 2
        and sorted(str(item.get("publicId")) for item in items_final) == pub_ids_before
        and all(item.get("aggregatedCount") == 1 for item in items_final),
        f"status={st_final} total={total_final} items={fmt([{k: i.get(k) for k in ('publicId', 'aggregatedCount')} for i in items_final] if isinstance(items_final, list) else items_final, 400)}",
    )

    # —— 断言 9：收尾：A 已停用；B 放进 disableClose（cleanup 停用并平仓 B） ——
    view_a_final = p.task_view(api, a_pub)
    report.check(
        "断言 9：A 已停用（API：enabled=false、status=OFF）",
        view_a_final.get("enabled") is False and view_a_final.get("status") == "OFF",
        fmt({k: view_a_final.get(k) for k in ("status", "enabled", "pauseReason")}),
    )
    ta_final, tb_final = trade_task_row(a_id), trade_task_row(b_id)
    report.check(
        "断言 9：只读 SQL trade_tasks 中 A enabled=false、B enabled=true",
        ta_final.get("enabled") == "false" and tb_final.get("enabled") == "true",
        fmt({"A": ta_final, "B": tb_final}),
    )
    if b_pub not in ctx["disableClose"]:
        ctx["disableClose"].append(b_pub)
    if a_pub in ctx["disableClose"]:
        ctx["disableClose"].remove(a_pub)
    s6["disableClose"] = list(ctx["disableClose"])
    s6["afterDisable"] = {
        "cash": str(p.cash_of(acc)),
        "usedAmount": str(used_after) if used_after is not None else None,
        "closeOrder": {k: close_row.get(k) for k in ("id", "public_id", "side", "dir", "effect", "status", "qty", "price", "alloc", "task")},
        "orders": [dict(row) for row in p.rows_orders(acc)],
        "fills": len(p.rows_fills(acc)),
    }
    s6["finishedAt"] = common.iso_z(common.utc_now())


# ---------------------------------------------------------------------------
# 计划模式（不发请求、不读库、不落盘、不依赖环境变量）
# ---------------------------------------------------------------------------


def print_plan_s6(smoke: bool = False) -> None:
    now = common.utc_now()
    sched = s6_schedule(now)
    h0, floor5, b0 = sched["H0"], sched["floor5"], sched["b0"]
    live_hour_end = sched["live_hour_end"]
    n = int(sched["n"])
    warmup_count = int((floor5 - (h0 - timedelta(hours=LOOKBACK_HOURS))).total_seconds() // 300)
    missing_count = int((b0 - floor5).total_seconds() // 300)
    print(f"== {SCRIPT_NAME}.py --plan: S6{' (smoke)' if smoke else ''} ==")
    print("模式：仅打印步骤与时间表；不发 HTTP 请求、不读数据库、不启停进程、不落盘、不依赖环境变量。")
    print(f"当前 UTC 时刻: {common.iso_z(now)}")
    print()
    print("时间规则：")
    print(f"  H0（now 所在小时整点）= {common.iso_z(h0)}")
    print(f"  floor5（now 截断到 5 分钟）= {common.iso_z(floor5)}")
    print("  b0 = p.compute_b0(now)（对齐 15 分钟边界且距当前 ≥150s）；若 ceil_hour(b0) − b0 < 30 分钟")
    print("       （6 根 5m）则把 b0 顺延到下一个整点；b0 恰在整点上时小时结束取 b0 + 1h")
    print(f"  本次 b0 = {common.iso_z(b0)}（{'已顺延到整点' if sched['shifted'] else '未顺延'}），"
          f"live_hour_end = {common.iso_z(live_hour_end)}，n = {n} 根 5m（6 / 9 / 12）")
    print(f"  预热一次性摄入 [H0−{LOOKBACK_HOURS}h, floor5) 全部 5m 十字星（o=c=100），本次 {warmup_count} 根")
    print(f"  补缺 [floor5, b0) 的 5m（本次 {missing_count} 根）在各自收盘后 2 秒投十字星 100，把 b0 所在小时凑满 12 根")
    print("  第 k 根 5m 开盘 = b0 + (k−1)×5m，收盘后 2 秒投递；第 n 根开盘 = live_hour_end − 5m，为 (100→96)")
    print("  预热后只读 SQL 断言：上一完整小时只有 1 根 1h（open_time=H0−1h、close=100，即初始标记价）、15m ≥ 2、无 4h / 1d")
    print()
    print("准备：")
    print("  1) 注册独立用户（r18s6）、建 PAPER/CRYPTO/BINANCE 账户（cash=10000、名称以 r18 开头）")
    print("  2) 预热 + 补缺 5m K 线（见上）；策略「只买」：5m 收阳 stop=0.92c / target=1.25c，15m 收阳 stop=0.94c / target=1.25c")
    print("  3) 建同策略同桶两笔 AUTO 交易并 enable：A(5m, amount=1000, riskPct=0.5)、B(15m, amount=800, riskPct=0.25)，")
    print("     断言同一资金桶并记录 a_id / b_id / bucket_id")
    print()
    print("K 线序列（k = 1..n）：")
    print("  #1 (100→100)、#2 (104→104)、#3 (104→104)：第 1 根 15m 开 100 收 104 → B 买入（归档 B 计划 stop=97.76 / target=130）；A 无信号")
    print("  #4 (104→108)：A 买入（归档 A 计划 stop=99.36 / target=135）；B 不在 15m 桶边界不评估")
    print("  #5 (108→100) 下跌；#6..#n−1 (100→100) 十字星；#n (100→96) 使整点 1h 收盘由 100 变 96")
    print("  投完 #n 后只读 SQL 轮询 ≤60s 直到出现 1h K 线 open_time=live_hour_end−1h、close=96")
    print()
    print("断言（按顺序；同时覆盖 API 与只读 SQL）：")
    print("  1) #4 成交后等 ≥70s（两轮监控）：API + SQL 均无 SL_TP_TRIGGERED 事件；A、B 各恰好一行持仓、同桶、")
    print("     trade_task_id 分别为 a_id / b_id；两笔交易均 RUNNING/enabled（API 视图 + SQL trade_tasks）")
    print("  2) 1h 收盘 96 出现后轮询 ≤120s：恰好 2 行 SL_TP_TRIGGERED，event_key 分别为")
    print("     sl-tp:<accId>:<instrumentId>:<A 计划 publicId>:STOP_LOSS 与 ...<B 计划 publicId>:STOP_LOSS")
    print("     （告警 API 的 AlertViews.Event 视图不含 eventKey / payload：API 核对 total/items/title/body/aggregatedCount，")
    print("      event_key 与 payload 由只读 SQL alert_events 核对）")
    print("  3) 每条事件自洽：payload 的 planPublicId / tradeTaskId / positionId 同属一笔交易（A→A 计划/a_id/A 持仓行 id，")
    print("     B→B 计划/b_id/B 持仓行 id）；kind=STOP_LOSS；instrumentId=本标的；标题或正文引用的计划 publicId 与 payload 一致，")
    print("     且不引用另一交易的任何计划")
    print("  4) position_plans：A、B 各自 EXECUTED 计划的 trade_task_id 与 input.stop / target：")
    print("     A stop=99.36 target=135、B stop=97.76 target=130（Decimal），A.stop ≠ B.stop；computed.riskBudget 非空且不同")
    print("  5) 触发后再等 ≥70s（两轮监控）：SQL + API 仍是原 2 行，aggregated_count / aggregatedCount 均为 1")
    print("  6) 轮询 ≤150s（标签对账 60s 周期）：position_tags 中 A、B 的持仓行各恰有一条，risk_amount 分别等于各自计划")
    print("     computed.riskBudget（SQL computed ->> 'riskBudget'，Decimal），两者不相等且互不交叉；另核分仓账本 API riskAmount")
    print("  7) GET /api/v1/trade-tasks/{A}/positions 只返回 A 那一行（positionId / tradeTaskPublicId / tradeTaskName /")
    print("     allocationPublicId），stopPrice / targetPrice = A 计划 99.36 / 135；B 同理 = 97.76 / 130")
    print("  8) 停用并平仓只动 A：记录现金、usedAmount、B 持仓快照、订单与成交数 → POST /disable {closePositions:true}（A）→")
    print("     等 A 的 CLOSE 单成交；断言 A 持仓行消失、B 持仓行逐字段不变、B 仍 RUNNING/enabled、桶占用只剩 B 份额成本、")
    print("     现金变化 = 释放的保证金 + 已实现盈亏（复用 r17 check_after_reverse）；再等 ≥70s 告警仍 2 行、aggregated_count 不变")
    print("  9) 收尾：A 已停用（API enabled=false/status=OFF，SQL enabled=false）；B 放入 ctx['disableClose']（closePositions=true）")
    print()
    print("周期与超时：风控监控 fixedDelay 30s；标签对账 fixedDelay 60s；信号计划轮询 5s；执行引擎约 1s 认领 NEW 单。")
    print("  #4 成交后等 70s；触发轮询 ≤120s；重复告警复查 70s；标签轮询 ≤150s；停用后复查 70s；cleanup settle 45s。")
    wait_sec = max(0.0, (b0 - now).total_seconds())
    hour_sec = (live_hour_end - b0).total_seconds()
    worst_sec = wait_sec + hour_sec + 2 + 70 + 120 + 70 + 150 + 30 + 70 + 45
    print(f"预计总时长：约 {worst_sec / 60:.0f} 分钟（最坏等待上限：到 b0+2s 约 {wait_sec / 60:.0f} 分钟，"
          f"live 小时 {hour_sec / 60:.0f} 分钟，后段断言/监控/收尾约 9.3 分钟；实际通常更短）")
    if smoke:
        smoke_sec = wait_sec + 20 * 60 + 2 + 60 + 45
        print(f"--smoke：到 #4 成交（b0+20m 后）即止，不等待整点；预计约 {smoke_sec / 60:.0f} 分钟，随后 cleanup 停用并平仓 A、B")
    print()
    print("注意（源码核对）：PositionChecks 对 SCALP 周期（5m / 15m）要求盈亏比 ≥ 2.5（按 4 位小数比较，低于即拦截）；")
    print("  A 计划 stop=99.36 / target=135（entry 108）RR=3.125，B 计划 stop=97.76 / target=130（entry 104）RR≈4.1667，均通过；")
    print("  主会话 2026-12-20 把原设计的 A 止盈 1.05c（RR 0.625，会被 RR_MIN 拦截）与 B 止盈 1.15c（恰好 2.5，贴边界）改为 1.25c。")


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=SCRIPT_NAME + ".py",
        description="R18-1 交易作用域 / V66 未确认窗口真实链路探测",
    )
    parser.add_argument("--scenario", required=True, choices=SCENARIOS)
    parser.add_argument("--out-dir", default=str(HERE), help="证据 JSON 输出目录")
    parser.add_argument("--plan", action="store_true", help="只打印步骤与时间表")
    parser.add_argument("--smoke", action="store_true", help="S6 冒烟：到 A、B 两笔开仓即止")
    args = parser.parse_args(argv)
    if args.smoke and args.scenario != "S6":
        raise SystemExit("--smoke 只用于 S6")
    if args.plan:
        if args.scenario == "S6":
            print_plan_s6(args.smoke)
        else:
            s7 = _load_s7()
            s7.print_plan()
        return 0

    p._use_current_pg_container()
    report = common.ProbeReport()
    ctx: dict[str, Any] = {
        "strategies": {}, "trades": [], "cancelOrders": [], "closeUnowned": [],
        "disableClose": [], "disableOnly": [],
    }
    fatal: str | None = None
    try:
        if args.scenario == "S6":
            prepare_s6(report, ctx)
            scenario_s6(report, ctx, args.smoke)
        else:
            s7 = _load_s7()
            s7.run(report, ctx)
    except p.EnvError as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        say(f"[FATAL] {common.sanitize_text(fatal)}")
    except p.RunFailure as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        say(f"[FATAL] {common.sanitize_text(fatal)}")
    except Exception as exc:  # noqa: BLE001
        fatal = f"{type(exc).__name__}: {exc}"
        say(f"[FATAL] {common.sanitize_text(fatal)}")
    finally:
        try:
            p.cleanup(report, ctx)
        except Exception as exc:  # noqa: BLE001
            report.check("finally 清理", False, common.sanitize_text(f"{type(exc).__name__}: {exc}"[:300]))

    ctx.pop("api", None)
    ctx.pop("ing", None)
    ctx.pop("b0", None)
    ctx["intervals"] = {"A": A_INT, "B": B_INT}
    name = SCRIPT_NAME + "-" + args.scenario.lower() + ("-smoke" if args.smoke else "")
    return common.finish(name, report, ctx, Path(args.out_dir), fatal)


if __name__ == "__main__":
    raise SystemExit(main())
