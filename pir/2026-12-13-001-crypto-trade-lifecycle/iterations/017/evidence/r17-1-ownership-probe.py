#!/usr/bin/env python3
"""R17-1 持仓按交易归属真实链路探测（隔离栈：正式业务 API + 签名行情 + 只读 SQL）。

由同目录 r17-1-ownership-probe.sh 调用：
    r17-1-ownership-probe.py --scenario S1 --out-dir <dir> [--plan] [--smoke]

行情约束：签名摄入接口只接受 5m K 线（CryptoIngestService.INTERVAL）。15m K 线由服务端在一个 15m 桶
（连续 3 根、对齐 15 分钟边界）完整时自动聚合（BinanceFuturesCandleRollupService，source =
AGGREGATED_5M）并发布收盘通知。本脚本因此只投递 5m K 线：第 k 根开盘 = B0+(k-1)*5m，收盘后 2 秒
投递；B0 对齐 15 分钟边界且距当前至少 150 秒。第 3、6、… 根 5m 收盘时对应的 15m K 线自动生成，
B 才被评估；其余 5m 根只有 A 被评估。

信号：A（5m）只看本根 open/close；B（15m）看 15m 桶「第 1 根 open → 第 3 根 close」。相邻 5m K 线
之间允许跳空，所以「三根各自十字星、首尾不同价」= B 有信号而 A 没有。

场景（各自独立的注册用户 / 账户 / 策略 / 标的；业务对象全部经正式入口产生，SQL 只做只读断言）：
  S1  同桶双多头：A（5m）、B（15m）同策略同桶先后开多，另用通用下单形成一行无归属多单；A 收到 SELL 后只平自己的份额
  S1b 本交易无份额：B 持多，A 没有多头仓位却收到 SELL；不产生任何平仓单，B 的多头份额不变（A 按原有规则开出的空头归 A）
  S2  不同桶：两个策略各占一桶，A、B（同为 5m）都开多；A 收到 SELL 后只平 A
  S4  详情 / 人工消歧 / 停用并平仓：同桶 A、B 都持多；之后 B 正常反向
  S3  别的交易有待成交平仓单：B 的 LIMIT 平仓单保持 NEW；A 反向只平 A
  S5  本交易自己的待成交平仓单：A 已有 NEW 的 LIMIT 平仓单，再收到 SELL 不重复下单
"""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
import time
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
COMMON_PATH = HERE.parent.parent / "013" / "evidence" / "r13-probe-common.py"
SCRIPT_NAME = "r17-1-ownership-probe"
SCENARIOS = ("S1", "S1b", "S2", "S4", "S3", "S5")
TASKS = "/api/v1/trade-tasks"
PAPER = "/api/v1/paper"

A_INT, B_INT = "5m", "15m"
A_DELTA = timedelta(minutes=5)
K_B = 3
LEAD_SEC = 150.0
SETTLE_SEC = 45
TOL = Decimal("1e-6")

TWO_SIDED_SOURCE = '''
def on_bar(ctx):
    bar = ctx["bar"]
    o = float(bar["open"])
    c = float(bar["close"])
    if c > o:
        return {"side": "BUY", "strength": "0.6",
                "stop": round(c * 0.93, 8), "target": round(c * 1.21, 8)}
    if c < o:
        return {"side": "SELL", "strength": "0.6",
                "stop": round(c * 1.07, 8), "target": round(c * 0.79, 8)}
    return None
'''

BUY_ONLY_SOURCE = '''
def on_bar(ctx):
    bar = ctx["bar"]
    o = float(bar["open"])
    c = float(bar["close"])
    if c > o:
        return {"side": "BUY", "strength": "0.6",
                "stop": round(c * 0.93, 8), "target": round(c * 1.21, 8)}
    return None
'''


def _load_common() -> Any:
    spec = importlib.util.spec_from_file_location("r13_probe_common", COMMON_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit(f"[FATAL] 无法加载 {COMMON_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["r13_probe_common"] = module
    spec.loader.exec_module(module)
    return module


common = _load_common()
iso_z = common.iso_z
RunFailure = common.RunFailure
EnvError = common.EnvError


def _use_current_pg_container() -> None:
    """r13 公共模块写死了容器 ID；以当前容器为准（只影响只读查询）。"""
    try:
        real = subprocess.run(
            ["docker", "inspect", "-f", "{{.Id}}", "tradepulse-paper-e2e-pg"],
            capture_output=True, text=True, timeout=15,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return
    if len(real) == 64 and real != common.PG_CONTAINER_ID:
        common.PG_PSQL_BASE[3] = real


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def say(message: str) -> None:
    common.say(message)


def fmt(value: Any, limit: int = 700) -> str:
    return common.body_text(value, limit)


def lit(value: Any) -> str:
    return common.sql_literal(str(value))


def near(left: Decimal | None, right: Decimal | None) -> bool:
    return left is not None and right is not None and abs(left - right) < TOL


def cost(share: dict[str, str]) -> Decimal:
    return Decimal(share["qty"]) * Decimal(share["avg"])


def released(share: dict[str, str], quantity: Decimal, price: Decimal) -> Decimal:
    """平掉 share 中 quantity 数量时回到现金的量：按比例释放的保证金 + 已实现盈亏（PAPER 成交无手续费）。"""
    return Decimal(share["margin"]) * quantity / Decimal(share["qty"]) + (price - Decimal(share["avg"])) * quantity


def same_share(left: dict[str, str], right: dict[str, str]) -> bool:
    keys = ("id", "task", "alloc", "dir", "qty", "avg", "margin")
    return all(left[key] == right[key] for key in keys)


def same_order(left: dict[str, str], right: dict[str, str]) -> bool:
    keys = ("public_id", "side", "dir", "effect", "status", "qty", "price", "otype", "limit", "alloc", "task")
    return all(left[key] == right[key] for key in keys)


def is_closing(row: dict[str, str]) -> bool:
    return row["effect"] == "CLOSE" or (row["effect"] == "" and row["side"] == "SELL")


def compute_b0(now: datetime) -> datetime:
    """B0 对齐 15 分钟边界且距当前至少 LEAD_SEC 秒：第 1..3 根 5m 正好组成一个完整的 15m 桶。"""
    epoch = int(now.timestamp())
    boundary = datetime.fromtimestamp(epoch - epoch % 900, tz=now.tzinfo)
    b0 = boundary + timedelta(minutes=15)
    if (b0 - now).total_seconds() < LEAD_SEC:
        b0 += timedelta(minutes=15)
    return b0


def warmup_starts(now: datetime) -> list[datetime]:
    """6 根已收盘的 5m 十字星，恰好覆盖最近两个完整的 15m 桶（服务端据此聚合出 2 根 15m K 线）。"""
    epoch = int(now.timestamp())
    floor15 = datetime.fromtimestamp(epoch - epoch % 900, tz=now.tzinfo)
    return [floor15 - timedelta(minutes=30) + A_DELTA * index for index in range(6)]


def candle(symbol: str, interval: str, open_time: datetime, o: int, c: int) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "interval": interval,
        "openTime": iso_z(open_time),
        "open": str(o),
        "high": str(max(o, c) + 1),
        "low": str(min(o, c) - 1),
        "close": str(c),
        "volume": "10",
        "transport": "REST",
    }


def ingest(report: Any, ing: Any, label: str, candles: list[dict[str, Any]]) -> dict[str, Any]:
    status, body = ing.candles(candles)
    ok = status == 200 and isinstance(body, dict) and int(body.get("received", -1)) == len(candles)
    report.require(
        f"{label}：签名摄入返回 200（received={len(candles)}）",
        ok,
        f"status={status} raw={common.body_text(body, 300)}",
    )
    return body if isinstance(body, dict) else {}


def bar(report: Any, ing: Any, ctx: dict[str, Any], index: int, o: int, c: int, note: str) -> None:
    """等到第 index 根 5m K 线收盘后 2 秒再投递。"""
    open_time = ctx["b0"] + A_DELTA * (index - 1)
    common.wait_until(open_time + A_DELTA + timedelta(seconds=2), f"5m#{index}")
    ingest(
        report, ing,
        f"5m#{index} {note}（{iso_z(open_time)} → {iso_z(open_time + A_DELTA)}，o={o} c={c}）",
        [candle(ctx["symbol"], "5m", open_time, o, c)],
    )


def wait_filled(report: Any, acc: str, label: str, match: Callable[[dict[str, str]], bool], timeout_sec: float = 60.0) -> dict[str, str]:
    """等到匹配的订单成交；被拒 / 撤销或超时则失败。"""
    deadline = time.monotonic() + timeout_sec
    while True:
        for row in rows_orders(acc):
            if match(row):
                if row["status"] == "FILLED":
                    report.check(
                        label,
                        True,
                        f"订单 {row['public_id'][:8]} side={row['side']} dir={row['dir']} effect={row['effect']} "
                        f"qty={row['qty']} price={row['price']} alloc={row['alloc'] or 'NULL'} task={row['task'] or 'NULL'}",
                    )
                    return row
                if row["status"] in ("REJECTED", "CANCELLED"):
                    report.check(label, False, f"订单 {row['public_id'][:8]} 状态 {row['status']} reason={row['reason']}")
                    raise RunFailure(label)
        if time.monotonic() >= deadline:
            report.check(label, False, f"{timeout_sec:.0f}s 内未成交")
            raise RunFailure(label)
        time.sleep(2)


# ---------------------------------------------------------------------------
# 只读 SQL
# ---------------------------------------------------------------------------


def account_db_id(public_id: str) -> str:
    return common.pg_readonly_scalar(f"select id::text from accounts where public_id = {lit(public_id)}::uuid;")


def task_db_id(public_id: str) -> str:
    return common.pg_readonly_scalar(f"select id::text from trade_tasks where public_id = {lit(public_id)}::uuid;")


def allocation_db_id(public_id: str) -> str:
    return common.pg_readonly_scalar(f"select id::text from strategy_allocations where public_id = {lit(public_id)}::uuid;")


def rows_positions(acc: str) -> list[dict[str, str]]:
    return common.pg_readonly_rows(
        "select id::text, coalesce(trade_task_id::text, ''), coalesce(allocation_id::text, ''), "
        "direction, quantity::text, avg_price::text, margin::text "
        f"from positions where account_id = {acc} order by id;",
        ("id", "task", "alloc", "dir", "qty", "avg", "margin"),
    )


ORDER_COLS = ("id", "public_id", "side", "dir", "effect", "status", "qty", "price", "otype", "limit", "alloc", "task", "reason")


def rows_orders(acc: str) -> list[dict[str, str]]:
    return common.pg_readonly_rows(
        "select o.id::text, o.public_id::text, o.side, coalesce(o.direction, ''), coalesce(o.position_effect, ''), "
        "o.status, o.quantity::text, o.price::text, coalesce(o.order_type, ''), coalesce(o.limit_price::text, ''), "
        "coalesce(o.allocation_id::text, ''), coalesce(o.trade_task_id::text, ''), coalesce(o.reject_reason, '') "
        f"from orders o where o.account_id = {acc} order by o.id;",
        ORDER_COLS,
    )


def rows_fills(acc: str) -> list[dict[str, str]]:
    return common.pg_readonly_rows(
        "select f.order_id::text, f.quantity::text, f.price::text from fills f "
        f"join orders o on o.id = f.order_id where o.account_id = {acc} order by f.id;",
        ("order_id", "qty", "price"),
    )


def cash_of(acc: str) -> Decimal:
    return Decimal(common.pg_readonly_scalar(f"select cash::text from accounts where id = {acc};"))


def shares(acc: str, task_id: str) -> list[dict[str, str]]:
    return [row for row in rows_positions(acc) if row["task"] == task_id]


# ---------------------------------------------------------------------------
# 正式入口
# ---------------------------------------------------------------------------


def create_strategy(api: Any, report: Any, label: str, name: str, source: str) -> str:
    status, body = common.call_raw(api, "POST", "/api/v1/strategies", {
        "name": name, "assetClass": "CRYPTO", "dialect": "PYTHON", "sourceText": source,
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.require(f"{label} POST /api/v1/strategies 返回 201（{name}）", ok, f"status={status} body={fmt(body, 300)}")
    report.note(f"{label} 策略 {name} status={body.get('status')}")
    return str(body["publicId"])


def add_trade(report: Any, ctx: dict[str, Any], tag: str, strategy_public_id: str, interval: str, amount: str, title: str) -> dict[str, str]:
    api = ctx["api"]
    status, body = common.call_raw(api, "POST", TASKS, {
        "accountPublicId": ctx["accountPublicId"],
        "strategyPublicId": strategy_public_id,
        "instrumentId": ctx["instrumentId"],
        "interval": interval,
        "amount": amount,
        "riskPct": "0.5",
        "executionMode": "AUTO",
        "name": f"r17 {ctx['scenario']} {title}",
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.require(
        f"{tag} POST /api/v1/trade-tasks 返回 201（interval={interval} amount={amount}）",
        ok, f"status={status} body={fmt(body, 300)}",
    )
    public_id = str(body["publicId"])
    ctx["trades"].append(public_id)
    enabled = common.enable_trade(api, report, f"{tag} POST /enable", public_id)
    return {"publicId": public_id, "alloc": str(enabled.get("allocationPublicId"))}


def disable_trade(api: Any, report: Any, label: str, task_public_id: str, close_positions: bool) -> dict[str, Any]:
    status, body = common.call_raw(api, "POST", f"{TASKS}/{task_public_id}/disable", {"closePositions": close_positions})
    ok = status == 200 and isinstance(body, dict) and body.get("enabled") is False
    brief = {key: body.get(key) for key in ("status", "enabled", "pauseReason")} if isinstance(body, dict) else body
    report.check(f"{label} POST /disable（closePositions={str(close_positions).lower()}）返回 200 且 enabled=false", ok, f"status={status} body={fmt(brief, 300)}")
    return body if isinstance(body, dict) else {}


def task_view(api: Any, task_public_id: str) -> dict[str, Any]:
    status, body = common.call_raw(api, "GET", f"{TASKS}/{task_public_id}", None)
    return body if isinstance(body, dict) else {}


def tab(api: Any, task_public_id: str, name: str) -> list[dict[str, Any]]:
    status, body = common.get_page_raw(api, task_public_id, name, 50)
    items = body.get("items") if isinstance(body, dict) else None
    return items if isinstance(items, list) else []


def used_amount(api: Any, allocation_public_id: str) -> Decimal | None:
    status, body = common.call_raw(api, "GET", f"/api/v1/strategy-allocations/{allocation_public_id}/stats", None)
    if status != 200 or not isinstance(body, dict) or body.get("usedAmount") is None:
        return None
    return Decimal(str(body.get("usedAmount")))


def close_path(ctx: dict[str, Any]) -> str:
    return f"{PAPER}/accounts/{ctx['accountPublicId']}/positions/{ctx['instrumentId']}/close"


def limit_close_order(api: Any, report: Any, ctx: dict[str, Any], label: str, quantity: str) -> str:
    """通用下单：不会成交的 LIMIT 平仓单（限价远高于市价）。"""
    status, body = common.call_raw(api, "POST", f"{PAPER}/orders", {
        "accountPublicId": ctx["accountPublicId"],
        "instrumentId": ctx["instrumentId"],
        "side": "SELL",
        "quantity": quantity,
        "price": "160",
        "orderType": "LIMIT",
        "limitPrice": "160",
        "mode": "PAPER",
        "direction": "LONG",
        "positionEffect": "CLOSE",
        "leverage": 1,
    })
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.require(f"{label} LIMIT 平仓单返回 201", ok, f"status={status} body={fmt(body, 300)}")
    public_id = str(body["publicId"])
    ctx["cancelOrders"].append(public_id)
    return public_id


def limit_snapshot(acc: str, public_id: str) -> dict[str, str] | None:
    for row in rows_orders(acc):
        if row["public_id"] == public_id:
            return dict(row)
    return None


# ---------------------------------------------------------------------------
# 共用断言
# ---------------------------------------------------------------------------


def check_after_reverse(
    report: Any, title: str, acc: str, closed_id: str, closed_share: dict[str, str], kept: dict[str, dict[str, str]],
    orders_before: dict[str, dict[str, str]], fills_before: int, cash_before: Decimal, close_row: dict[str, str],
) -> None:
    """平仓成交并等链路走完后：被平份额消失、保留份额不变、只多一张平仓单、既有订单不变、现金守恒。"""
    rows = rows_positions(acc)
    report.check(f"{title}：被平交易的份额行已消失", not shares(acc, closed_id), fmt(rows))
    for name, snap in kept.items():
        report.check(f"{title}：{name} 的份额行逐字段不变", any(same_share(row, snap) for row in rows), fmt(rows))
    after = rows_orders(acc)
    new_orders = [row for row in after if row["id"] not in orders_before]
    report.check(f"{title}：只新增一张订单（本交易的平仓单）", len(new_orders) == 1 and new_orders[0]["id"] == close_row["id"], fmt(new_orders))
    report.check(f"{title}：既有订单未被改写", all(same_order(row, orders_before[row["id"]]) for row in after if row["id"] in orders_before), fmt(after))
    fills = rows_fills(acc)
    own = [fill for fill in fills if fill["order_id"] == close_row["id"]]
    report.check(f"{title}：成交只新增本交易平仓的一笔", len(fills) == fills_before + 1 and len(own) == 1, f"fills={len(fills)} before={fills_before}")
    expected = cash_before + released(closed_share, Decimal(close_row["qty"]), Decimal(own[0]["price"])) if own else None
    report.check(f"{title}：现金 = 反向前现金 + 释放的保证金与已实现盈亏", near(cash_of(acc), expected), f"cash={cash_of(acc)} expected={expected}")


def require_same_bucket(report: Any, trade_a: dict[str, str], trade_b: dict[str, str]) -> None:
    report.require("A 与 B 落在同一个资金桶", bool(trade_a["alloc"]) and trade_a["alloc"] == trade_b["alloc"], f"A={trade_a['alloc']} B={trade_b['alloc']}")


def require_running(report: Any, api: Any, label: str, task_public_id: str) -> None:
    view = task_view(api, task_public_id)
    report.check(f"{label} 的交易状态不受影响（RUNNING / enabled）", view.get("enabled") is True and view.get("status") == "RUNNING", fmt({key: view.get(key) for key in ("status", "enabled", "pauseReason")}))


def prepare(report: Any, ctx: dict[str, Any], scenario: str, sources: dict[str, str]) -> None:
    """注册登录、建账户、预热 5m K 线（服务端据此聚合出 15m）、按 sources 建策略。"""
    api_base, secret = common.require_env()
    started = common.utc_now()
    api, _ = common.register_user(f"r17{scenario.lower()}", started)
    ing = common.IngestClient(api_base, secret)
    symbol = common.new_symbol()
    ctx.update({"api": api, "ing": ing, "symbol": symbol, "b0": compute_b0(started), "scenario": scenario})
    ctx["b0Text"] = iso_z(ctx["b0"])
    say(f"场景 {scenario}：B0={ctx['b0Text']}，A 周期 {A_INT}，B 周期 {B_INT}（由 {K_B} 根 5m 聚合），标的 {symbol}")
    account = common.create_account(api, report, f"{scenario} 准备", f"r17 {scenario} {symbol}")
    ctx["accountPublicId"] = str(account["publicId"])
    body = ingest(
        report, ing, f"{scenario} 预热 5m K 线 6 根（十字星 100，覆盖最近两个完整的 15m 桶）",
        [candle(symbol, "5m", open_time, 100, 100) for open_time in warmup_starts(started)],
    )
    items = body.get("checkpoints")
    ctx["instrumentId"] = str(items[0].get("instrumentId")) if isinstance(items, list) and items and isinstance(items[0], dict) else ""
    report.require("预热响应带回 instrumentId", bool(ctx["instrumentId"]), common.body_text(body, 300))
    deadline = time.monotonic() + 30
    derived = -1
    while True:
        raw = common.pg_readonly_scalar(
            f"select count(*)::text from candles where instrument_id = {lit(ctx['instrumentId'])} and interval = '15m';")
        derived = int(raw) if raw.isdigit() else -1
        if derived >= 2 or time.monotonic() >= deadline:
            break
        time.sleep(2)
    report.check("预热后服务端已聚合出 2 根 15m K 线（未直接摄入 15m）", derived == 2, f"15m rows={derived}")
    for name, source in sources.items():
        ctx["strategies"][name] = create_strategy(api, report, f"{scenario} 准备", f"r17-{scenario.lower()}-{name}-{symbol}", source)
    ctx["accId"] = account_db_id(ctx["accountPublicId"])
    report.require("账户已入库", bool(ctx["accId"]), ctx["accountPublicId"])


def open_b_at_k3(report: Any, ing: Any, ctx: dict[str, Any], b_id: str, bucket_id: str) -> dict[str, str]:
    """第 1..3 根 5m：三根各自十字星、首尾 100 → 104。第 1 根 15m（开 100 收 104）上涨 → B 买入；A 无信号。"""
    bar(report, ing, ctx, 1, 100, 100, "十字星")
    bar(report, ing, ctx, 2, 104, 104, "十字星（跳空）")
    bar(report, ing, ctx, 3, 104, 104, "十字星；15m 桶 [B0, B0+15m) 完整 → 第 1 根 15m 开 100 收 104 → B 买入")
    row_b = wait_filled(
        report, ctx["accId"], "B 的开仓单成交（15m 信号，归因 B）",
        lambda row: row["task"] == b_id and row["effect"] == "OPEN", timeout_sec=90.0)
    pos_b = shares(ctx["accId"], b_id)
    report.require("B 持仓恰好一行且落在共享桶", len(pos_b) == 1 and pos_b[0]["alloc"] == bucket_id, fmt(pos_b))
    report.check("B 的开仓单落在共享桶", row_b["alloc"] == bucket_id, fmt(row_b))
    return dict(pos_b[0])


# ---------------------------------------------------------------------------
# 场景
# ---------------------------------------------------------------------------


def scenario_s1(report: Any, ctx: dict[str, Any], smoke: bool) -> None:
    api, ing, acc = ctx["api"], ctx["ing"], ctx["accId"]
    two = ctx["strategies"]["two"]
    trade_a = add_trade(report, ctx, "A", two, A_INT, "1000", "A 短周期 5m")
    trade_b = add_trade(report, ctx, "B", two, B_INT, "800", "B 长周期 15m")
    ctx["allocationPublicId"] = trade_a["alloc"]
    require_same_bucket(report, trade_a, trade_b)
    a_id, b_id = task_db_id(trade_a["publicId"]), task_db_id(trade_b["publicId"])
    bucket_id = allocation_db_id(trade_a["alloc"])
    snap_b = open_b_at_k3(report, ing, ctx, b_id, bucket_id)
    report.check("前三根 5m 各自是十字星：A 没有仓位", not shares(acc, a_id), fmt(rows_positions(acc)))
    if smoke:
        ctx["disableClose"].extend([trade_a["publicId"], trade_b["publicId"]])
        return

    bar(report, ing, ctx, K_B + 1, 104, 108, "上涨 → A 买入；不是 15m 桶边界，B 不评估")
    wait_filled(report, acc, "A 的开仓单成交", lambda row: row["task"] == a_id and row["effect"] == "OPEN")
    pos_a = shares(acc, a_id)
    report.check("A 持仓恰好一行，与 B 的份额可区分", len(pos_a) == 1 and pos_a[0]["alloc"] == bucket_id and (pos_a[0]["qty"] != snap_b["qty"] or pos_a[0]["avg"] != snap_b["avg"]), fmt(pos_a))
    snap_a = dict(pos_a[0])

    status, body = common.call_raw(api, "POST", f"{PAPER}/orders", {
        "accountPublicId": ctx["accountPublicId"], "instrumentId": ctx["instrumentId"], "side": "BUY",
        "quantity": "0.5", "price": "108", "orderType": "MARKET", "mode": "PAPER",
    })
    report.require("通用下单（无交易归属、无桶）的买入单返回 201", status == 201 and isinstance(body, dict) and bool(body.get("publicId")), f"status={status} body={fmt(body, 300)}")
    wait_filled(report, acc, "无归属买入单成交", lambda row: row["task"] == "" and row["alloc"] == "" and row["effect"] == "OPEN")
    unowned = [row for row in rows_positions(acc) if row["task"] == ""]
    report.require("无归属持仓恰好一行且无桶", len(unowned) == 1 and unowned[0]["alloc"] == "", fmt(unowned))
    snap_u = dict(unowned[0])
    ctx["closeUnowned"].append(int(snap_u["id"]))

    orders_before = {row["id"]: dict(row) for row in rows_orders(acc)}
    fills_before = len(rows_fills(acc))
    cash_before = cash_of(acc)
    used_before = used_amount(api, trade_a["alloc"])
    report.check("反向前桶占用 = A 与 B 份额成本之和（无归属行不计入任何桶）", near(used_before, cost(snap_a) + cost(snap_b)), f"usedAmount={used_before} A={cost(snap_a)} B={cost(snap_b)}")
    ctx["before"] = {"cash": str(cash_before), "usedAmount": str(used_before), "A": snap_a, "B": snap_b, "unowned": snap_u}

    bar(report, ing, ctx, K_B + 2, 108, 104, "下跌 → A 收到 SELL；不是 15m 桶边界，B 不评估")
    close_row = wait_filled(report, acc, "A 的预平平仓单成交", lambda row: row["id"] not in orders_before and row["task"] == a_id and row["effect"] == "CLOSE")
    report.check("平仓单为 SELL / LONG / CLOSE，归因 A，落在共享桶", close_row["side"] == "SELL" and close_row["dir"] == "LONG" and close_row["alloc"] == bucket_id, fmt(close_row))
    report.check("平仓数量 = A 的整份份额", Decimal(close_row["qty"]) == Decimal(snap_a["qty"]), f"close={close_row['qty']} share={snap_a['qty']}")
    time.sleep(SETTLE_SEC)
    check_after_reverse(report, "A 反向", acc, a_id, snap_a, {"B": snap_b, "无归属": snap_u}, orders_before, fills_before, cash_before, close_row)
    used_after = used_amount(api, trade_a["alloc"])
    report.check("桶占用只剩 B 的份额", near(used_after, cost(snap_b)), f"usedAmount={used_after} B={cost(snap_b)}")
    require_running(report, api, "B", trade_b["publicId"])
    plans_a = tab(api, trade_a["publicId"], "plans")
    report.note(f"A 的计划（反向后）：{fmt([{key: plan.get(key) for key in ('status', 'executionNote')} for plan in plans_a], 400)}")
    ctx["after"] = {"cash": str(cash_of(acc)), "usedAmount": str(used_after), "closeOrder": close_row}

    bar(report, ing, ctx, 2 * K_B, 104, 104, "十字星；第 2 根 15m 开 104 收 104 → B 无信号")
    time.sleep(SETTLE_SEC)
    final = rows_positions(acc)
    report.check("场景结束：B 的份额行仍逐字段不变", any(same_share(row, snap_b) for row in final), fmt(final))
    report.check("场景结束：无归属行仍逐字段不变", any(same_share(row, snap_u) for row in final), fmt(final))
    report.check("场景结束：订单数不再变化", len(rows_orders(acc)) == len(orders_before) + 1, f"orders={len(rows_orders(acc))} before={len(orders_before)}")
    ctx["disableClose"].extend([trade_a["publicId"], trade_b["publicId"]])


def scenario_s1b(report: Any, ctx: dict[str, Any]) -> None:
    api, ing, acc = ctx["api"], ctx["ing"], ctx["accId"]
    two = ctx["strategies"]["two"]
    trade_a = add_trade(report, ctx, "A", two, A_INT, "1000", "A 短周期 5m（始终无仓位）")
    trade_b = add_trade(report, ctx, "B", two, B_INT, "800", "B 长周期 15m")
    require_same_bucket(report, trade_a, trade_b)
    a_id, b_id = task_db_id(trade_a["publicId"]), task_db_id(trade_b["publicId"])
    bucket_id = allocation_db_id(trade_a["alloc"])
    snap_b = open_b_at_k3(report, ing, ctx, b_id, bucket_id)
    report.check("A 没有任何仓位", not shares(acc, a_id), fmt(rows_positions(acc)))

    orders_before = {row["id"]: dict(row) for row in rows_orders(acc)}
    cash_before = cash_of(acc)
    bar(report, ing, ctx, K_B + 1, 104, 100, "下跌 → 没有多头仓位的 A 收到 SELL；不是 15m 桶边界，B 不评估")
    time.sleep(SETTLE_SEC + 15)
    new_orders = [row for row in rows_orders(acc) if row["id"] not in orders_before]
    pos_a = shares(acc, a_id)
    report.check("A 没有多头仓位却收到 SELL：不产生任何平仓单", not any(is_closing(row) for row in new_orders), fmt(new_orders))
    report.check("B 的多头份额行逐字段不变（没有被 A 的反向信号关掉）", any(same_share(row, snap_b) for row in rows_positions(acc)), fmt(rows_positions(acc)))
    report.check("B 名下没有新订单", all(row["task"] != b_id for row in new_orders), fmt(new_orders))
    report.check("新订单（如有）全部归因 A 且落在共享桶", all(row["task"] == a_id and row["alloc"] == bucket_id for row in new_orders), fmt(new_orders))
    report.check("A 按原有规则形成的份额（开出的空头）归因 A，没有借用 B 的多头", all(row["dir"] == "SHORT" for row in pos_a), fmt(rows_positions(acc)))
    a_margin = sum(Decimal(row["margin"]) for row in pos_a)
    report.check("现金变化 = A 自己新份额占用的保证金（B 的份额与现金不涉及）", near(cash_of(acc), cash_before - a_margin), f"cash={cash_of(acc)} before={cash_before} A_margin={a_margin}")
    require_running(report, api, "B", trade_b["publicId"])
    plans = tab(api, trade_a["publicId"], "plans")
    shadows = tab(api, trade_a["publicId"], "shadow-orders")
    report.note(f"A 的计划 {len(plans)} 条：{fmt([{key: plan.get(key) for key in ('status', 'executionNote')} for plan in plans], 400)}")
    report.note(f"A 的影子订单：{fmt([{key: item.get(key) for key in ('reason', 'reasonDetail')} for item in shadows], 500)}")
    ctx["outcome"] = {"newOrders": new_orders, "plans": len(plans), "shadows": [{key: item.get(key) for key in ('reason', 'reasonDetail')} for item in shadows]}

    bar(report, ing, ctx, K_B + 2, 100, 100, "十字星")
    bar(report, ing, ctx, 2 * K_B, 104, 104, "十字星；第 2 根 15m 开 104 收 104 → B 无信号")
    time.sleep(SETTLE_SEC)
    report.check("场景结束：B 的份额行仍逐字段不变", any(same_share(row, snap_b) for row in rows_positions(acc)), fmt(rows_positions(acc)))
    report.check("场景结束：始终没有平仓单", not any(is_closing(row) for row in rows_orders(acc)), fmt(rows_orders(acc)))
    ctx["disableClose"].extend([trade_a["publicId"], trade_b["publicId"]])


def scenario_s2(report: Any, ctx: dict[str, Any]) -> None:
    api, ing, acc = ctx["api"], ctx["ing"], ctx["accId"]
    trade_a = add_trade(report, ctx, "A", ctx["strategies"]["two"], A_INT, "1000", "A 双面策略 5m")
    trade_b = add_trade(report, ctx, "B", ctx["strategies"]["buy"], A_INT, "1000", "B 只买策略 5m")
    report.require("A 与 B 在不同资金桶", bool(trade_a["alloc"]) and bool(trade_b["alloc"]) and trade_a["alloc"] != trade_b["alloc"], f"A={trade_a['alloc']} B={trade_b['alloc']}")
    a_id, b_id = task_db_id(trade_a["publicId"]), task_db_id(trade_b["publicId"])
    bucket_a, bucket_b = allocation_db_id(trade_a["alloc"]), allocation_db_id(trade_b["alloc"])

    bar(report, ing, ctx, 1, 100, 104, "上涨 → A、B 各自买入")
    wait_filled(report, acc, "A 的开仓单成交", lambda row: row["task"] == a_id and row["effect"] == "OPEN")
    wait_filled(report, acc, "B 的开仓单成交", lambda row: row["task"] == b_id and row["effect"] == "OPEN")
    pos_a, pos_b = shares(acc, a_id), shares(acc, b_id)
    report.check("A、B 各持一行且分属两个桶", len(pos_a) == 1 and len(pos_b) == 1 and pos_a[0]["alloc"] == bucket_a and pos_b[0]["alloc"] == bucket_b, fmt(rows_positions(acc)))
    snap_a, snap_b = dict(pos_a[0]), dict(pos_b[0])

    orders_before = {row["id"]: dict(row) for row in rows_orders(acc)}
    fills_before = len(rows_fills(acc))
    cash_before = cash_of(acc)
    bar(report, ing, ctx, 2, 104, 100, "下跌 → A 收到 SELL；B 只买不卖")
    close_row = wait_filled(report, acc, "A 的预平平仓单成交", lambda row: row["id"] not in orders_before and row["task"] == a_id and row["effect"] == "CLOSE")
    time.sleep(SETTLE_SEC)
    check_after_reverse(report, "A 反向", acc, a_id, snap_a, {"B": snap_b}, orders_before, fills_before, cash_before, close_row)
    report.check("B 的桶占用不变", near(used_amount(api, trade_b["alloc"]), cost(snap_b)), f"usedAmount={used_amount(api, trade_b['alloc'])} B={cost(snap_b)}")
    report.check("A 的桶占用为 0", near(used_amount(api, trade_a["alloc"]), Decimal("0")), f"usedAmount={used_amount(api, trade_a['alloc'])}")
    require_running(report, api, "B", trade_b["publicId"])

    bar(report, ing, ctx, 3, 100, 100, "十字星")
    time.sleep(SETTLE_SEC)
    report.check("场景结束：B 的份额行仍逐字段不变", any(same_share(row, snap_b) for row in rows_positions(acc)), fmt(rows_positions(acc)))
    ctx["before"] = {"cash": str(cash_before), "A": snap_a, "B": snap_b}
    ctx["disableClose"].extend([trade_a["publicId"], trade_b["publicId"]])


def scenario_s4(report: Any, ctx: dict[str, Any]) -> None:
    api, ing, acc = ctx["api"], ctx["ing"], ctx["accId"]
    two = ctx["strategies"]["two"]
    trade_a = add_trade(report, ctx, "A", two, A_INT, "1000", "A 短周期 5m")
    trade_b = add_trade(report, ctx, "B", two, B_INT, "800", "B 长周期 15m")
    require_same_bucket(report, trade_a, trade_b)
    a_id, b_id = task_db_id(trade_a["publicId"]), task_db_id(trade_b["publicId"])
    bucket_id = allocation_db_id(trade_a["alloc"])
    snap_b = open_b_at_k3(report, ing, ctx, b_id, bucket_id)

    bar(report, ing, ctx, K_B + 1, 104, 108, "上涨 → A 买入")
    wait_filled(report, acc, "A 的开仓单成交", lambda row: row["task"] == a_id and row["effect"] == "OPEN")
    pos_a = shares(acc, a_id)
    report.check("A 持仓恰好一行", len(pos_a) == 1, fmt(pos_a))
    snap_a = dict(pos_a[0])

    items_a = tab(api, trade_a["publicId"], "positions")
    items_b = tab(api, trade_b["publicId"], "positions")
    report.check("A 的持仓页签只返回 A 的份额并带归属字段", len(items_a) == 1 and str(items_a[0].get("positionId")) == snap_a["id"] and items_a[0].get("tradeTaskPublicId") == trade_a["publicId"] and bool(items_a[0].get("tradeTaskName")), fmt(items_a, 400))
    report.check("B 的持仓页签只返回 B 的份额并带归属字段", len(items_b) == 1 and str(items_b[0].get("positionId")) == snap_b["id"] and items_b[0].get("tradeTaskPublicId") == trade_b["publicId"], fmt(items_b, 400))

    orders_before = {row["id"]: dict(row) for row in rows_orders(acc)}
    fills_before = len(rows_fills(acc))
    cash_before = cash_of(acc)
    half = Decimal(snap_a["qty"]) / 2
    status, body = common.call_raw(api, "POST", close_path(ctx), {"quantity": format(half, "f"), "direction": "LONG"})
    report.check("同桶两个候选、不带 positionId 的人工平仓返回 409 并提示指定持仓", status == 409 and "positionId" in fmt(body, 500), f"status={status} body={fmt(body, 400)}")
    report.check("409 之后没有新订单", len(rows_orders(acc)) == len(orders_before), f"orders={len(rows_orders(acc))} before={len(orders_before)}")
    status, body = common.call_raw(api, "POST", close_path(ctx), {"quantity": format(half, "f"), "direction": "LONG", "positionId": int(snap_a["id"])})
    report.require("带 positionId 的人工平仓返回 201", status == 201 and isinstance(body, dict) and bool(body.get("publicId")), f"status={status} body={fmt(body, 400)}")
    first = wait_filled(report, acc, "A 份额的部分平仓成交", lambda row: row["id"] not in orders_before and row["task"] == a_id and row["effect"] == "CLOSE")
    report.check("部分平仓单归因 A 且落在共享桶", first["task"] == a_id and first["alloc"] == bucket_id, fmt(first))
    time.sleep(5)
    pos_a2 = shares(acc, a_id)
    report.check("只有 A 的份额减少一半", len(pos_a2) == 1 and near(Decimal(pos_a2[0]["qty"]), Decimal(snap_a["qty"]) - half) and any(same_share(row, snap_b) for row in rows_positions(acc)), fmt(rows_positions(acc)))

    disable_trade(api, report, "A（停用并平仓）", trade_a["publicId"], True)
    second = wait_filled(report, acc, "停用并平仓的平仓单成交", lambda row: row["id"] not in orders_before and row["id"] != first["id"] and row["task"] == a_id and row["effect"] == "CLOSE")
    report.check("停用平仓单归因 A、桶正确，数量 = A 剩余份额", second["task"] == a_id and second["alloc"] == bucket_id and Decimal(second["qty"]) == Decimal(snap_a["qty"]) - half, fmt(second))
    time.sleep(SETTLE_SEC)
    report.check("A 的份额已全部平掉", not shares(acc, a_id), fmt(rows_positions(acc)))
    report.check("B 的份额行逐字段不变", any(same_share(row, snap_b) for row in rows_positions(acc)), fmt(rows_positions(acc)))
    new_orders = [row for row in rows_orders(acc) if row["id"] not in orders_before]
    report.check("只新增两张订单（部分平仓、停用平仓），都归因 A", len(new_orders) == 2 and all(row["task"] == a_id for row in new_orders), fmt(new_orders))
    fills = rows_fills(acc)
    got = [released(snap_a, Decimal(fill["qty"]), Decimal(fill["price"])) for fill in fills if fill["order_id"] in (first["id"], second["id"])]
    report.check("现金守恒：操作前现金 + 两笔平仓释放的保证金与已实现盈亏", len(got) == 2 and near(cash_of(acc), cash_before + sum(got)), f"cash={cash_of(acc)} before={cash_before} got={got}")
    report.check("桶占用只剩 B 的份额", near(used_amount(api, trade_a["alloc"]), cost(snap_b)), f"usedAmount={used_amount(api, trade_a['alloc'])} B={cost(snap_b)}")
    require_running(report, api, "B", trade_b["publicId"])
    view_b = task_view(api, trade_b["publicId"])
    report.check("停用 A 后 B 的执行模式保持 AUTO（兄弟交易仍开启）", view_b.get("executionMode") == "AUTO", fmt({key: view_b.get(key) for key in ("status", "enabled", "executionMode", "pauseReason")}))
    report.check("A 的持仓页签为空", len(tab(api, trade_a["publicId"], "positions")) == 0, "")
    ctx["before"] = {"cash": str(cash_before), "A": snap_a, "B": snap_b}
    ctx["after"] = {"cash": str(cash_of(acc)), "partial": first, "disableClose": second}

    bar(report, ing, ctx, K_B + 2, 108, 100, "下跌；A 已停用，无动作")
    bar(report, ing, ctx, 2 * K_B, 100, 100, "十字星；第 2 根 15m 开 104 收 100 → B 正常反向")
    b_close = wait_filled(report, acc, "B 反向的平仓单成交", lambda row: row["task"] == b_id and row["effect"] == "CLOSE")
    report.check("B 反向的平仓单归因 B、落在共享桶，数量 = B 的整份份额", b_close["alloc"] == bucket_id and Decimal(b_close["qty"]) == Decimal(snap_b["qty"]), fmt(b_close))
    time.sleep(SETTLE_SEC)
    report.check("B 反向后自己的份额消失", not shares(acc, b_id), fmt(rows_positions(acc)))
    ctx["disableClose"].append(trade_b["publicId"])


def scenario_s3(report: Any, ctx: dict[str, Any]) -> None:
    api, ing, acc = ctx["api"], ctx["ing"], ctx["accId"]
    two = ctx["strategies"]["two"]
    trade_b = add_trade(report, ctx, "B", two, B_INT, "1000", "B 长周期 15m（先开启建桶）")
    trade_a = add_trade(report, ctx, "A", two, A_INT, "800", "A 短周期 5m")
    require_same_bucket(report, trade_a, trade_b)
    a_id, b_id = task_db_id(trade_a["publicId"]), task_db_id(trade_b["publicId"])
    bucket_id = allocation_db_id(trade_a["alloc"])
    snap_b = open_b_at_k3(report, ing, ctx, b_id, bucket_id)

    limit_public = limit_close_order(api, report, ctx, "B 的份额", snap_b["qty"])
    time.sleep(12)
    limit_row = limit_snapshot(acc, limit_public)
    report.check("B 的 LIMIT 平仓单保持 NEW、归因 B、落在共享桶", limit_row is not None and limit_row["status"] == "NEW" and limit_row["task"] == b_id and limit_row["alloc"] == bucket_id, fmt(limit_row))

    bar(report, ing, ctx, K_B + 1, 104, 108, "上涨 → A 买入")
    wait_filled(report, acc, "A 的开仓单成交", lambda row: row["task"] == a_id and row["effect"] == "OPEN")
    pos_a = shares(acc, a_id)
    report.check("A 持仓恰好一行", len(pos_a) == 1, fmt(pos_a))
    snap_a = dict(pos_a[0])

    orders_before = {row["id"]: dict(row) for row in rows_orders(acc)}
    fills_before = len(rows_fills(acc))
    cash_before = cash_of(acc)
    bar(report, ing, ctx, K_B + 2, 108, 104, "下跌 → A 收到 SELL；不是 15m 桶边界，B 不评估")
    close_row = wait_filled(report, acc, "A 的预平平仓单成交", lambda row: row["id"] not in orders_before and row["task"] == a_id and row["effect"] == "CLOSE")
    time.sleep(SETTLE_SEC)
    check_after_reverse(report, "A 反向", acc, a_id, snap_a, {"B": snap_b}, orders_before, fills_before, cash_before, close_row)
    report.check("B 的 LIMIT 平仓单逐字段不变（状态、数量、价格、限价、归属、桶）", limit_snapshot(acc, limit_public) == limit_row, fmt(limit_snapshot(acc, limit_public)))
    require_running(report, api, "B", trade_b["publicId"])

    bar(report, ing, ctx, 2 * K_B, 104, 104, "十字星；第 2 根 15m 开 104 收 104 → B 无信号")
    time.sleep(SETTLE_SEC)
    report.check("场景结束：B 的份额行仍逐字段不变", any(same_share(row, snap_b) for row in rows_positions(acc)), fmt(rows_positions(acc)))
    ctx["before"] = {"cash": str(cash_before), "A": snap_a, "B": snap_b, "limitOrder": limit_row}
    ctx["disableClose"].extend([trade_a["publicId"], trade_b["publicId"]])


def scenario_s5(report: Any, ctx: dict[str, Any]) -> None:
    api, ing, acc = ctx["api"], ctx["ing"], ctx["accId"]
    trade_a = add_trade(report, ctx, "A", ctx["strategies"]["two"], A_INT, "1000", "A")
    a_id = task_db_id(trade_a["publicId"])
    bar(report, ing, ctx, 1, 100, 104, "上涨 → A 买入")
    wait_filled(report, acc, "A 的开仓单成交", lambda row: row["task"] == a_id and row["effect"] == "OPEN")
    pos_a = shares(acc, a_id)
    report.check("A 持仓恰好一行", len(pos_a) == 1, fmt(pos_a))
    snap_a = dict(pos_a[0])

    limit_public = limit_close_order(api, report, ctx, "A 的份额", snap_a["qty"])
    time.sleep(12)
    limit_row = limit_snapshot(acc, limit_public)
    report.check("A 的 LIMIT 平仓单保持 NEW 且归因 A", limit_row is not None and limit_row["status"] == "NEW" and limit_row["task"] == a_id, fmt(limit_row))

    orders_before = {row["id"]: dict(row) for row in rows_orders(acc)}
    plans_before = len(tab(api, trade_a["publicId"], "plans"))
    bar(report, ing, ctx, 2, 104, 100, "下跌 → A 收到 SELL")
    time.sleep(SETTLE_SEC + 15)
    new_orders = [row for row in rows_orders(acc) if row["id"] not in orders_before]
    report.check("本交易已有待成交平仓单：不重复下单", not new_orders, fmt(new_orders))
    shadows = tab(api, trade_a["publicId"], "shadow-orders")
    report.check("信号按原有规则以 REVERSAL_CLOSE_FAILED 结束", any("REVERSAL_CLOSE_FAILED" in fmt(item, 800) for item in shadows), fmt([{key: item.get(key) for key in ('reason', 'reasonDetail')} for item in shadows], 500))
    report.check("没有为这条信号生成计划", len(tab(api, trade_a["publicId"], "plans")) == plans_before, "")
    report.check("A 的份额行不变", any(same_share(row, snap_a) for row in rows_positions(acc)), fmt(rows_positions(acc)))
    report.check("A 的 LIMIT 平仓单不变", limit_snapshot(acc, limit_public) == limit_row, fmt(limit_snapshot(acc, limit_public)))
    ctx["outcome"] = {"newOrders": new_orders, "shadows": [{key: item.get(key) for key in ('reason', 'reasonDetail')} for item in shadows]}

    bar(report, ing, ctx, 3, 100, 100, "十字星")
    time.sleep(20)
    ctx["disableClose"].append(trade_a["publicId"])


RUNNERS = {"S1": scenario_s1, "S1b": scenario_s1b, "S2": scenario_s2, "S4": scenario_s4, "S3": scenario_s3, "S5": scenario_s5}


def cleanup(report: Any, ctx: dict[str, Any]) -> None:
    """场景收尾：撤掉不会成交的 LIMIT 单、人工平掉无归属持仓、停用交易（必要时平仓）。"""
    api = ctx.get("api")
    if api is None or not ctx.get("accountPublicId"):
        return
    for public_id in ctx["cancelOrders"]:
        status, body = common.call_raw(api, "POST", f"{PAPER}/orders/{public_id}/cancel", {})
        report.check(f"finally 撤销订单 {public_id[:8]} 返回 200", status == 200, f"status={status} body={fmt(body, 200)}")
    for position_id in ctx["closeUnowned"]:
        status, body = common.call_raw(api, "POST", close_path(ctx), {"positionId": position_id})
        report.check(f"finally 人工平掉无归属持仓 #{position_id} 返回 201", status == 201, f"status={status} body={fmt(body, 200)}")
    for public_id in ctx["disableClose"]:
        status, body = common.call_raw(api, "POST", f"{TASKS}/{public_id}/disable", {"closePositions": True})
        report.check(f"finally 停用交易 {public_id[:8]} 并平仓返回 200", status == 200, f"status={status} body={fmt(body, 200)}")
    for public_id in ctx["disableOnly"]:
        status, body = common.call_raw(api, "POST", f"{TASKS}/{public_id}/disable", {"closePositions": False})
        report.check(f"finally 停用交易 {public_id[:8]} 返回 200", status == 200, f"status={status} body={fmt(body, 200)}")
    time.sleep(SETTLE_SEC)


def print_plan(scenario: str) -> None:
    now = common.utc_now()
    b0 = compute_b0(now)
    print(f"== {SCRIPT_NAME}.py --plan: {scenario} ==")
    print("模式：仅打印步骤与时间表；不发 HTTP 请求、不读数据库、不启停进程、不落盘。")
    print(f"当前 UTC 时刻: {iso_z(now)}")
    print(f"B0（对齐 15 分钟边界，距当前至少 {int(LEAD_SEC)}s）= {iso_z(b0)}；A 周期 {A_INT}，B 周期 {B_INT}（由 {K_B} 根 5m 聚合）")
    print("只投递 5m K 线：第 k 根开盘 B0+(k-1)*5m，收盘后 2 秒投递；第 3、6、… 根收盘时 15m K 线由服务端聚合并通知。")
    rows = {
        "S1": [
            ("准备", "注册 / 账户 / 预热 6 根 5m（聚合成 2 根 15m）/ 策略 / A(5m) 与 B(15m) 开启", "同策略同桶；A 1000、B 800"),
            ("5m#1..#3", "三根各自十字星，首尾 100 → 104", "第 1 根 15m 上涨 → B 买入；A 无信号"),
            ("5m#4", "上涨 104→108 → A 买入；通用下单买 0.5（无归属）", "A 一行、无归属一行，三者可区分"),
            ("5m#5", "下跌 108→104 → A 收到 SELL", "只新增 A 的 SELL/LONG/CLOSE 单并成交；A 行消失；B、无归属行不变；现金与桶占用守恒；B 仍 RUNNING"),
            ("5m#6", "十字星", "第 2 根 15m 开收同为 104，B 无动作；不再有新订单"),
        ],
        "S1b": [
            ("准备", "同 S1（A 始终无仓位）", "同策略同桶"),
            ("5m#1..#3", "同 S1", "B 持仓一行"),
            ("5m#4", "下跌 104→100 → 没有多头仓位的 A 收到 SELL", "不产生任何平仓单；B 的多头行不变；A 按原有规则开出的空头归 A（同桶）；现金只减 A 自己的保证金"),
            ("5m#5、#6", "十字星", "始终没有平仓单，B 不变"),
        ],
        "S2": [
            ("准备", "两个策略（双面、只买）各一桶；A、B 同为 5m", "不同资金桶"),
            ("5m#1", "上涨 100→104 → A、B 各自买入", "两行分属两个桶"),
            ("5m#2", "下跌 104→100 → A 收到 SELL", "只平 A；B 行、桶占用不变；B 仍 RUNNING"),
            ("5m#3", "十字星", "稳定"),
        ],
        "S4": [
            ("准备", "同 S1", "同策略同桶"),
            ("5m#1..#3、#4", "B、A 先后买入", "两行可区分"),
            ("5m#4 成交后", "持仓页签 / 人工消歧", "页签各自只返回自己并带归属字段；不带 positionId → 409 无新订单；带 positionId 平一半 → 只减 A"),
            ("随后", "POST /disable {closePositions:true}（A）", "A 剩余份额被平且归因 A；B 行、状态、执行模式、桶占用不变；现金守恒"),
            ("5m#5、#6", "下跌 108→100、十字星", "第 2 根 15m 开 104 收 100 → B 正常平掉自己的份额"),
        ],
        "S3": [
            ("准备", "同 S1，B 先开启", "同策略同桶"),
            ("5m#1..#3", "同 S1", "B 持仓一行"),
            ("随后", "通用下单给 B 挂 LIMIT 平仓单（限价 160）", "NEW、归因 B、桶正确"),
            ("5m#4", "上涨 → A 买入", "A 持仓一行"),
            ("5m#5", "下跌 → A 收到 SELL", "A 的市价平仓成交；B 的 LIMIT 单与份额行不变"),
            ("5m#6、收尾", "十字星 + 撤单", "稳定"),
        ],
        "S5": [
            ("准备", "A 单独一桶", ""),
            ("5m#1", "上涨 100→104 → A 买入", "A 持仓一行"),
            ("随后", "通用下单给 A 挂 LIMIT 平仓单（限价 160）", "NEW、归因 A"),
            ("5m#2", "下跌 104→100 → A 收到 SELL", "不新增订单；影子为 REVERSAL_CLOSE_FAILED；无新计划；A 行与 LIMIT 单不变"),
        ],
    }
    print()
    print(f"{'时间':<22} {'动作':<34} 说明")
    print("-" * 110)
    for when, action, detail in rows.get(scenario, []):
        print(f"{when:<22} {action:<34} {detail}")
    print()
    print("断言同时覆盖 API 响应与只读数据库事实（positions.trade_task_id、orders 的状态 / 开平 / 桶 / trade_task_id、fills、账户现金、桶统计）。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=SCRIPT_NAME + ".py", description="R17-1 持仓按交易归属真实链路探测")
    parser.add_argument("--scenario", required=True, choices=SCENARIOS)
    parser.add_argument("--out-dir", default=str(HERE), help="证据 JSON 输出目录")
    parser.add_argument("--plan", action="store_true", help="只打印步骤与时间表")
    parser.add_argument("--smoke", action="store_true", help="S1 冒烟：跑到 B 开仓即止")
    args = parser.parse_args(argv)
    if args.plan:
        print_plan(args.scenario)
        return 0
    if args.smoke and args.scenario != "S1":
        raise SystemExit("--smoke 只用于 S1")

    _use_current_pg_container()
    report = common.ProbeReport()
    ctx: dict[str, Any] = {
        "strategies": {}, "trades": [], "cancelOrders": [], "closeUnowned": [],
        "disableClose": [], "disableOnly": [],
    }
    fatal: str | None = None
    try:
        sources = {"two": TWO_SIDED_SOURCE, "buy": BUY_ONLY_SOURCE} if args.scenario == "S2" else {"two": TWO_SIDED_SOURCE}
        prepare(report, ctx, args.scenario, sources)
        if args.scenario == "S1":
            scenario_s1(report, ctx, args.smoke)
        else:
            RUNNERS[args.scenario](report, ctx)
    except EnvError as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        say(f"[FATAL] {common.sanitize_text(fatal)}")
    except RunFailure as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        say(f"[FATAL] {common.sanitize_text(fatal)}")
    except Exception as exc:  # noqa: BLE001
        fatal = f"{type(exc).__name__}: {exc}"
        say(f"[FATAL] {common.sanitize_text(fatal)}")
    finally:
        try:
            cleanup(report, ctx)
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
