#!/usr/bin/env python3
"""R18-1 S7：真实订单 + 真实 PostgreSQL + 真实引擎代码，人为设置「V66 未确认」探测窗口。

由同目录入口脚本按模块接口调用：
    SCENARIO = "S7"
    print_plan() -> None
    run(report, ctx) -> None

局限：隔离库已完成 V66（迁移 1–66 齐全），无法复现真实的迁移先后（worker 先于 Flyway 启动）；
窗口 A / B / B2 中只有「探测缓存 / 目录探测」是人为设置的（设置缓存或对原始目录探测函数打桩），
订单、Java 计划链路、PostgreSQL、执行引擎代码都是真实的。

窗口：
  A  缓存 known=True/ready=False + 目录探测返回 (True, False)（模拟 orders 列在、positions 列缺失）
     → claim_one 返回 None，带归属 PAPER 订单保持 NEW
  B  缓存 known=False/ready=False + 目录探测抛 psycopg.OperationalError
     → claim_one 抛 db.TradeScopeSchemaNotReady
  B2 缓存未知 + 目录探测仍抛错；db._fetch_order 取订单并 engine.process_order
     → 正常返回不抛异常（_process_paper_order 捕获 TradeScopeSchemaNotReady 后 rollback）
  C  退出打桩；confirm_position_trade_task_schema 为 True；claim_one 取回同一订单并成交
     → 订单 FILLED、fills 恰一行、positions 恰一行 LONG 且 trade_task_id=T，现金按保证金口径减少
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
import sys
import time
from datetime import timedelta
from decimal import Decimal, ROUND_DOWN, localcontext
from pathlib import Path
from typing import Any
from unittest import mock

R17_PATH = (
    Path(__file__).resolve().parent.parent.parent
    / "017"
    / "evidence"
    / "r17-1-ownership-probe.py"
)
SCENARIO = "S7"
BAR = timedelta(minutes=5)
TASKS = "/api/v1/trade-tasks"
ENGINE_MARKER = "tradepulse_runtime.execution_engine.main"
REPO_PY = Path("/root/workspace/projects/trade-pulse/runtime/python").resolve()

LIMITATION_TEXT = (
    "局限：隔离库已完成 V66（迁移 1–66 齐全），无法复现真实的迁移先后（worker 先于 Flyway 启动）；"
    "窗口 A / B / B2 里只有「探测缓存 / 目录探测」是人为设置的（对原始目录探测函数做桩或设置缓存），"
    "订单、Java 计划链路、PostgreSQL、执行引擎代码都是真实的。"
)


def _existing_pg_container_id() -> str:
    """入口若已自行加载 common 并调过 _use_current_pg_container，沿用其容器 ID。

    r17 每次加载都会重新执行 r13-probe-common 并替换 sys.modules 里的实例；
    这里把已加载实例的 PG_PSQL_BASE[3] 同步到本模块新加载的 common，避免丢失入口设置。
    """
    for mod in list(sys.modules.values()):
        base = getattr(mod, "PG_PSQL_BASE", None)
        if (
            isinstance(base, list)
            and len(base) > 3
            and str(getattr(mod, "__file__", "")).endswith("r13-probe-common.py")
        ):
            return str(base[3])
    return ""


def _load_r17() -> Any:
    previous_container = _existing_pg_container_id()
    spec = importlib.util.spec_from_file_location("r17_ownership_probe", R17_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 r17 探测模块：{R17_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["r17_ownership_probe"] = module
    spec.loader.exec_module(module)
    if previous_container:
        base = getattr(module.common, "PG_PSQL_BASE", None)
        if isinstance(base, list) and len(base) > 3:
            base[3] = previous_container
    return module


p = _load_r17()
common = p.common
RunFailure = p.RunFailure


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def _iso_now() -> str:
    return p.iso_z(p.common.utc_now())


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _required_margin(notional: Decimal, leverage: int) -> Decimal:
    """与 matching._required_margin / _divide_down 一致：杠杆 1 直接取名义，其余 18 位向下截断。"""
    if leverage == 1:
        return notional
    with localcontext() as ctx_dec:
        ctx_dec.prec = 50
        value = notional / Decimal(leverage)
    if value.as_tuple().exponent < -18:
        value = value.quantize(Decimal("1e-18"), rounding=ROUND_DOWN)
    return value


# ---------------------------------------------------------------------------
# 前置守卫
# ---------------------------------------------------------------------------


def _guard_engine_stopped(report: Any) -> None:
    for unit in ("r18-engine.service", "r17-engine.service"):
        state = ""
        rc: int | None = None
        err = ""
        try:
            proc = subprocess.run(
                ["systemctl", "show", "-p", "ActiveState", "--value", unit],
                capture_output=True,
                text=True,
                timeout=15,
            )
            state = (proc.stdout or "").strip()
            rc = proc.returncode
            err = (proc.stderr or "").strip()
        except Exception as exc:  # noqa: BLE001
            state = ""
            rc = -1
            err = type(exc).__name__
        detail = f"ActiveState={state or '<empty>'} rc={rc}"
        if err:
            detail += f" err={common.sanitize_text(err)[:120]}"
        report.require(
            f"前置守卫：{unit} ActiveState 不是 active/activating",
            rc == 0 and state not in ("active", "activating"),
            detail,
        )

    run_dir = Path(os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e"))
    pid_path = run_dir / "execution.pid"
    pid_text = ""
    alive = False
    cmdline = ""
    if pid_path.exists():
        try:
            pid_text = pid_path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            pid_text = ""
        pid: int | None = None
        try:
            pid = int(pid_text)
        except ValueError:
            pid = None
        if pid is not None and pid > 1:
            try:
                os.kill(pid, 0)
                alive = True
            except ProcessLookupError:
                alive = False
            except PermissionError:
                alive = True
            except OSError:
                alive = False
            if alive:
                try:
                    cmdline = (
                        Path(f"/proc/{pid}/cmdline")
                        .read_bytes()
                        .replace(b"\x00", b" ")
                        .decode("utf-8", "replace")
                        .strip()
                    )
                except OSError:
                    cmdline = ""
    bad = alive and ENGINE_MARKER in cmdline
    report.require(
        "前置守卫：execution.pid 指向的执行引擎进程未在运行（只读检查，不启停单元）",
        not bad,
        f"pidFile={pid_path} pid={pid_text or '-'} alive={alive} hasEngineMarker={ENGINE_MARKER in cmdline}",
    )


def _load_engine_modules(report: Any) -> tuple[Any, Any]:
    try:
        from tradepulse_runtime.execution_engine import db as db_mod
        from tradepulse_runtime.execution_engine import engine as engine_mod
    except ImportError:
        repo_py_text = str(REPO_PY)
        if repo_py_text in sys.path:
            sys.path.remove(repo_py_text)
        sys.path.insert(0, repo_py_text)
        from tradepulse_runtime.execution_engine import db as db_mod
        from tradepulse_runtime.execution_engine import engine as engine_mod

    db_file = Path(str(getattr(db_mod, "__file__", ""))).resolve()
    engine_file = Path(str(getattr(engine_mod, "__file__", ""))).resolve()
    ok = _is_under(db_file, REPO_PY) and _is_under(engine_file, REPO_PY)
    report.require(
        "前置守卫：导入的 db.py / engine.py 均位于仓库 runtime/python/ 下",
        ok,
        f"db={db_file} engine={engine_file}",
    )
    return db_mod, engine_mod


def _guard_dsn(report: Any, psycopg_mod: Any) -> None:
    dsn = os.environ.get("PG_DSN", "").strip()
    report.require("前置守卫：环境变量 PG_DSN 已设置", bool(dsn), "PG_DSN=missing")
    try:
        info = psycopg_mod.conninfo.conninfo_to_dict(dsn)
    except Exception as exc:  # noqa: BLE001
        report.require(
            "前置守卫：PG_DSN 可解析为连接参数",
            False,
            f"errorType={type(exc).__name__}",
        )
        info = {}
    host = str(info.get("host") or "")
    port = str(info.get("port")) if info.get("port") is not None else ""
    dbname = str(info.get("dbname") or "")
    report.require(
        "前置守卫：PG_DSN 指向隔离库（host=127.0.0.1、port=55432、dbname=tradepulse_e2e）",
        host == "127.0.0.1" and port == "55432" and dbname == "tradepulse_e2e",
        f"host={host} port={port} dbname={dbname}",
    )


def _guard_health(report: Any) -> None:
    api_base = os.environ.get("API_BASE", common.DEFAULT_API_BASE).strip() or common.DEFAULT_API_BASE
    probe_api = common.ApiClient(api_base)
    status, body = common.call_raw(probe_api, "GET", "/actuator/health", None)
    health = body.get("status") if isinstance(body, dict) else None
    report.require(
        "前置守卫：GET /actuator/health 返回 200 且 status=UP",
        status == 200 and health == "UP",
        f"httpStatus={status} health={health!r}",
    )


# ---------------------------------------------------------------------------
# 准备（复制 r17 p.prepare，对象名前缀换成 r18）
# ---------------------------------------------------------------------------


def prepare(report: Any, ctx: dict[str, Any], scenario: str = SCENARIO) -> None:
    """注册（标签 r18s7）、建账户、预热 6 根 5m 十字星（聚合成 2 根 15m）、建只买策略。"""
    api_base, secret = common.require_env()
    started = common.utc_now()
    api, _ = common.register_user(f"r18{scenario.lower()}", started)
    ing = common.IngestClient(api_base, secret)
    symbol = common.new_symbol()
    ctx.update({
        "api": api,
        "ing": ing,
        "symbol": symbol,
        "b0": p.compute_b0(started),
        "scenario": scenario,
    })
    ctx["b0Text"] = p.iso_z(ctx["b0"])
    p.say(f"场景 {scenario}：B0={ctx['b0Text']}，标的 {symbol}")
    account = common.create_account(api, report, f"{scenario} 准备", f"r18 {scenario} {symbol}")
    ctx["accountPublicId"] = str(account["publicId"])
    body = p.ingest(
        report,
        ing,
        f"{scenario} 预热 5m K 线 6 根（十字星 100，覆盖最近两个完整的 15m 桶）",
        [p.candle(symbol, "5m", open_time, 100, 100) for open_time in p.warmup_starts(started)],
    )
    items = body.get("checkpoints")
    ctx["instrumentId"] = (
        str(items[0].get("instrumentId"))
        if isinstance(items, list) and items and isinstance(items[0], dict)
        else ""
    )
    report.require("预热响应带回 instrumentId", bool(ctx["instrumentId"]), common.body_text(body, 300))
    deadline = time.monotonic() + 30
    derived = -1
    while True:
        raw = common.pg_readonly_scalar(
            "select count(*)::text from candles where instrument_id = "
            f"{p.lit(ctx['instrumentId'])} and interval = '15m';"
        )
        derived = int(raw) if raw.isdigit() else -1
        if derived >= 2 or time.monotonic() >= deadline:
            break
        time.sleep(2)
    report.check(
        "预热后服务端已聚合出 2 根 15m K 线（未直接摄入 15m）",
        derived == 2,
        f"15m rows={derived}",
    )
    ctx["strategies"]["buy"] = p.create_strategy(
        api,
        report,
        f"{scenario} 准备",
        f"r18-{scenario.lower()}-buy-{symbol}",
        p.BUY_ONLY_SOURCE,
    )
    ctx["accId"] = p.account_db_id(ctx["accountPublicId"])
    report.require("账户已入库", bool(ctx["accId"]), ctx["accountPublicId"])


def _add_trade(
    report: Any,
    ctx: dict[str, Any],
    tag: str,
    strategy_public_id: str,
    interval: str,
    amount: str,
    title: str,
) -> dict[str, str]:
    """复制 p.add_trade，仅把交易名改为 r18 前缀。"""
    api = ctx["api"]
    status, body = common.call_raw(
        api,
        "POST",
        TASKS,
        {
            "accountPublicId": ctx["accountPublicId"],
            "strategyPublicId": strategy_public_id,
            "instrumentId": ctx["instrumentId"],
            "interval": interval,
            "amount": amount,
            "riskPct": "0.5",
            "executionMode": "AUTO",
            "name": f"r18 {ctx['scenario']} {title}",
        },
    )
    ok = status == 201 and isinstance(body, dict) and bool(body.get("publicId"))
    report.require(
        f"{tag} POST /api/v1/trade-tasks 返回 201（interval={interval} amount={amount}）",
        ok,
        f"status={status} body={p.fmt(body, 300)}",
    )
    public_id = str(body["publicId"])
    ctx["trades"].append(public_id)
    enabled = common.enable_trade(api, report, f"{tag} POST /enable", public_id)
    return {"publicId": public_id, "alloc": str(enabled.get("allocationPublicId"))}


# ---------------------------------------------------------------------------
# 只读 SQL 与快照
# ---------------------------------------------------------------------------


ORDER_DET_COLS = (
    "id", "public_id", "status", "dir", "effect", "leverage", "margin",
    "task", "alloc", "source", "side", "qty", "price",
)


def _order_detail(order_id: int) -> dict[str, str]:
    rows = common.pg_readonly_rows(
        "select o.id::text, o.public_id::text, o.status, coalesce(o.direction, ''), "
        "coalesce(o.position_effect, ''), o.leverage::text, coalesce(o.margin::text, ''), "
        "coalesce(o.trade_task_id::text, ''), coalesce(o.allocation_id::text, ''), "
        "coalesce(o.order_source, ''), o.side, o.quantity::text, o.price::text "
        f"from orders o where o.id = {int(order_id)};",
        ORDER_DET_COLS,
    )
    return rows[0] if rows else {}


FILL_COLS = ("order_id", "qty", "price", "fee", "dir", "effect", "leverage")


def _fills_for_order(order_id: int) -> list[dict[str, str]]:
    return common.pg_readonly_rows(
        "select f.order_id::text, f.quantity::text, f.price::text, f.fee::text, "
        "coalesce(f.direction, ''), coalesce(f.position_effect, ''), coalesce(f.leverage::text, '') "
        f"from fills f where f.order_id = {int(order_id)} order by f.id;",
        FILL_COLS,
    )


POS_DET_COLS = ("id", "task", "alloc", "dir", "qty", "avg", "leverage", "margin", "liq")


def _position_detail(position_id: str | int) -> dict[str, str]:
    rows = common.pg_readonly_rows(
        "select p.id::text, coalesce(p.trade_task_id::text, ''), coalesce(p.allocation_id::text, ''), "
        "p.direction, p.quantity::text, p.avg_price::text, p.leverage::text, p.margin::text, "
        "coalesce(p.liquidation_price::text, '') "
        f"from positions p where p.id = {int(position_id)};",
        POS_DET_COLS,
    )
    return rows[0] if rows else {}


def _db_snapshot(acc: str, t_id: str, order_id: int) -> dict[str, Any]:
    order_row = next((row for row in p.rows_orders(acc) if row["id"] == str(order_id)), None)
    fills = p.rows_fills(acc)
    own_fills = [fill for fill in fills if fill["order_id"] == str(order_id)]
    positions = p.rows_positions(acc)
    task_positions = [row for row in positions if row["task"] == str(t_id)]
    return {
        "orderStatus": order_row["status"] if order_row else "MISSING",
        "orderTask": order_row["task"] if order_row else "",
        "orderEffect": order_row["effect"] if order_row else "",
        "orderFills": len(own_fills),
        "fillsTotal": len(fills),
        "taskPositionRows": len(task_positions),
        "positionsTotal": len(positions),
        "cash": format(p.cash_of(acc), "f"),
    }


def _check_db_unchanged(
    report: Any, prefix: str, snap: dict[str, Any], t_id: str, expected_cash: Decimal
) -> None:
    report.check(
        f"{prefix}：订单仍为 NEW 且归因 T",
        snap["orderStatus"] == "NEW" and snap["orderTask"] == str(t_id),
        p.fmt(snap),
    )
    report.check(f"{prefix}：本订单无成交", snap["orderFills"] == 0, p.fmt(snap))
    report.check(f"{prefix}：T 无持仓行", snap["taskPositionRows"] == 0, p.fmt(snap))
    report.check(
        f"{prefix}：现金不变",
        Decimal(snap["cash"]) == expected_cash,
        f"cash={snap['cash']} expected={format(expected_cash, 'f')}",
    )


# ---------------------------------------------------------------------------
# 场景步骤
# ---------------------------------------------------------------------------


def _wait_new_order(
    report: Any, ctx: dict[str, Any], acc: str, t_id: str, timeout_sec: float = 90.0
) -> tuple[list[dict[str, str]], dict[str, str]]:
    deadline = time.monotonic() + timeout_sec
    while True:
        rows = p.rows_orders(acc)
        matches = [
            row
            for row in rows
            if row["task"] == str(t_id)
            and row["effect"] == "OPEN"
            and row["status"] == "NEW"
        ]
        if len(matches) == 1:
            return rows, matches[0]
        if time.monotonic() >= deadline:
            brief = [
                {
                    key: row.get(key)
                    for key in (
                        "id", "public_id", "side", "dir", "effect", "status",
                        "qty", "price", "alloc", "task", "reason",
                    )
                }
                for row in rows
            ]
            report.note(f"超时：账户 {acc} 订单行数={len(rows)}，订单={p.fmt(brief, 800)}")
            plans_exc = ""
            plan_brief: Any = []
            try:
                plans = p.tab(ctx["api"], ctx["t_public"], "plans")
                plan_brief = [
                    {key: plan.get(key) for key in ("status", "origin", "executionNote", "orderPublicId")}
                    for plan in plans
                ]
            except Exception as exc:  # noqa: BLE001
                plans_exc = f" tabError={type(exc).__name__}"
            report.note(
                f"计划页签 plans 条数={len(plan_brief)}{plans_exc}：{p.fmt(plan_brief, 900)}"
            )
            report.require(
                f"5m#1 后 {timeout_sec:.0f}s 内出现唯一 NEW 开仓单（task={t_id} effect=OPEN）",
                False,
                f"matches={len(matches)} orders={len(rows)}",
            )
        time.sleep(2)


def print_plan() -> None:
    now = p.common.utc_now()
    b0 = p.compute_b0(now)
    bar1_open = b0
    bar1_close = b0 + BAR
    deliver_at = bar1_close + timedelta(seconds=2)
    wait_sec = max(0.0, (deliver_at - now).total_seconds())
    print(f"== r18-1-v66-window-probe.py --plan: {SCENARIO} ==")
    print("模式：仅打印步骤与时间表；不发 HTTP 请求、不读数据库、不启停进程、不落盘、不导入引擎包。")
    print(LIMITATION_TEXT)
    print()
    print(f"当前 UTC: {p.iso_z(now)}")
    print(f"B0（对齐 15 分钟边界，距当前至少 150s，同 r17）= {p.iso_z(b0)}")
    print(
        f"第 1 根 5m：开盘={p.iso_z(bar1_open)} 收盘={p.iso_z(bar1_close)} "
        f"投递（收盘+2s）={p.iso_z(deliver_at)}；按当前时刻距投递约 {wait_sec:.0f}s"
    )
    print("预计时长：准备 ≈ 2–7 分钟 + 一根 5m K 线（含等 B0 对齐）+ 各窗口数十秒。")
    print()
    print(
        "前置条件：隔离栈 Java/PostgreSQL（127.0.0.1:55432/tradepulse_e2e）健康，"
        "执行引擎由主会话停止（r18-engine.service / r17-engine.service 非 active/activating，"
        "且 execution.pid 指向进程的命令行不含 tradepulse_runtime.execution_engine.main）。"
    )
    print(
        "涉及引擎函数：db.connect / db.claim_one / db._fresh_trade_task_schema_columns / "
        "db._trade_task_columns_present / db.confirm_position_trade_task_schema / "
        "db._require_trade_scope_schema / db.load_margin_position / db.apply_margin_fill / "
        "db._fetch_order / engine.process_order / engine._process_paper_order / "
        "engine._execute_margin_paper_fill。"
    )
    print()
    print("步骤与时间表：")
    print("0. 前置守卫（任一不满足 → RunFailure，且此前不做任何业务操作）：")
    print("   - systemctl show 只读检查 r18-engine.service / r17-engine.service 非 active/activating；")
    print("     execution.pid 指向进程若存活且命令行含 tradepulse_runtime.execution_engine.main 则中止。")
    print("   - 导入真实引擎代码 db、engine（必要时把 <仓库>/runtime/python 插入 sys.path 首位），")
    print("     断言两个模块 __file__ 位于仓库 runtime/python/ 下，记录 db.py / engine.py sha256。")
    print("   - PG_DSN 用 psycopg.conninfo.conninfo_to_dict 解析：host=127.0.0.1、port=55432、")
    print("     dbname=tradepulse_e2e 才继续；输出只打印 host / port / dbname。")
    print("   - GET {API_BASE}/actuator/health 返回 200 且 status=UP。")
    print("1. 准备（prepare）：注册标签 r18s7、PAPER 账户名 r18 开头、预热 6 根 5m 十字星 → 2 根 15m、")
    print("   只买策略（名 r18 开头）、AUTO 交易 T（5m / amount=1000 / riskPct=0.5，名 r18 开头）并开启；")
    print("   记录 accId、t_id、t_public 与现金快照。")
    print("2. 产生真实订单：投递上涨 5m#1（100→104，p.bar），Java 计划链路建带交易归属订单；")
    print("   用 p.rows_orders(accId) 轮询 ≤90s（每 2s）直到恰有一行 task=T / effect=OPEN / status=NEW；")
    print("   记录 order_id、public_id；断言此刻无本订单成交、T 无持仓行、现金=快照（引擎停着，订单停在 NEW）。")
    print("3. 窗口 A「V66 未确认，目录确认列缺失」：在自有连接内 conn.rollback()；")
    print("   人为设置 db._trade_task_schema_cache(known=True, ready=False, checked_at=now)，并将")
    print("   db._trade_task_columns_present 打桩返回 (True, False)（模拟 orders 列在、positions 列缺失；")
    print("   隔离库实际已是 V66，故此处的目录结果属于人为探测状态）；")
    print("   期望 db.claim_one(conn, 'r18-s7-probe') 返回 None（带归属 PAPER 订单被跳过、保持 NEW），")
    print("   conn.rollback()；四项数据库快照不变（订单 NEW、无成交、无 T 持仓行、现金不变）。")
    print("4. 窗口 B「目录探测失败」：缓存人为设为 known=False / ready=False / checked_at=0.0；")
    print("   db._trade_task_columns_present 打桩抛 psycopg.OperationalError（_position_trade_task_column_exists")
    print("   委托该函数，一并覆盖）；期望 db.claim_one 抛 db.TradeScopeSchemaNotReady，conn.rollback()；")
    print("   缓存记 known=True/ready=False；四项数据库快照不变。")
    print("5. 窗口 B2「未确认时 process_order 不写」：缓存仍未知（known=False/ready=False）、探测仍打桩；")
    print("   用 db._fetch_order(cur, order_id) 取订单字典（与 claim 同形），调用 engine.process_order(conn, order)；")
    print("   期望正常返回、不抛异常（_process_paper_order 捕获 TradeScopeSchemaNotReady 后 conn.rollback() 并返回）；")
    print("   订单仍 NEW；四项数据库快照不变。")
    print("6. 窗口 C「确认就绪后只写本交易份额」：退出打桩；db.confirm_position_trade_task_schema(conn) 期望 is True；")
    print("   db.claim_one 取到的正是第 2 步同一订单（order['id'] == order_id）；engine.process_order 成交；")
    print("   期望订单 FILLED、fills 本订单恰 1 行、positions 中 trade_task_id=T 恰 1 行且 LONG；")
    print("   PAPER 走保证金路径且无手续费（fee=0）：现金减少 = 成交名义额 ÷ 杠杆（18 位向下截断）= 持仓 margin；")
    print("   confirm 仍为 True；全账户仅本交易 1 行持仓、1 张成交；第二次 claim_one 返回 None 或别的账户订单")
    print("   （若为别的订单立刻 conn.rollback()、不处理）。")
    print("7. 收尾：db._reset_position_trade_task_schema_cache()；t_public 追加到 ctx['disableClose']；")
    print("   入口 finally 调 p.cleanup 停用并平仓——引擎停着，平仓单会停在 NEW，待主会话重启引擎后成交；")
    print("   关键事实（accId、t_public、t_id、order_id、order_public_id、持仓行 id、成交价与数量、")
    print("   现金前后、各窗口 UTC 时间戳与四项数据库快照、db.py/engine.py sha256）写入 ctx['s7']。")
    print()
    print("断言：全部用 report.check / report.require 写明期望与实际；窗口 A / B / B2 均核对四项数据库无变化；")
    print("第 6 步第二次 claim_one 是唯一允许「None 或别的账户订单」两种结果的断言。")


def run(report: Any, ctx: dict[str, Any]) -> None:
    import psycopg
    import psycopg.conninfo

    report.note(LIMITATION_TEXT)
    facts: dict[str, Any] = {
        "scenario": SCENARIO,
        "accId": "",
        "accountPublicId": "",
        "t_public": "",
        "t_id": "",
        "order_id": "",
        "order_public_id": "",
        "position_id": "",
        "fill": {},
        "cashBefore": "",
        "cashAfter": "",
        "hashes": {},
        "sources": {},
        "windows": {"A": {}, "B": {}, "B2": {}, "C": {}},
    }
    ctx["s7"] = facts

    db_mod: Any = None
    engine_mod: Any = None
    t_public = ""
    try:
        # ---- 0. 前置守卫（此前不做任何业务操作）----
        _guard_engine_stopped(report)
        db_mod, engine_mod = _load_engine_modules(report)
        db_file = Path(str(db_mod.__file__)).resolve()
        engine_file = Path(str(engine_mod.__file__)).resolve()
        db_hash = _sha256_file(db_file)
        engine_hash = _sha256_file(engine_file)
        facts["sources"] = {"dbPath": str(db_file), "enginePath": str(engine_file)}
        facts["hashes"] = {"db.py": db_hash, "engine.py": engine_hash}
        report.note(f"引擎源码 sha256：db.py={db_hash} engine.py={engine_hash}")
        _guard_dsn(report, psycopg)
        _guard_health(report)

        # ---- 1. 准备 + 建交易 T ----
        prepare(report, ctx, SCENARIO)
        acc = ctx["accId"]
        trade = _add_trade(
            report,
            ctx,
            "T",
            ctx["strategies"]["buy"],
            "5m",
            "1000",
            "交易 T（5m 只买 AUTO，amount=1000，riskPct=0.5）",
        )
        t_public = trade["publicId"]
        ctx["t_public"] = t_public
        t_id = p.task_db_id(t_public)
        report.require("交易 T 已入库 trade_tasks", bool(t_id), f"t_public={t_public}")
        if t_public not in ctx["disableClose"]:
            ctx["disableClose"].append(t_public)
        facts.update({
            "accId": acc,
            "accountPublicId": ctx["accountPublicId"],
            "t_public": t_public,
            "t_id": t_id,
            "t_alloc": trade.get("alloc", ""),
        })
        cash_before_trade = p.cash_of(acc)
        facts["cashBefore"] = format(cash_before_trade, "f")
        report.note(
            f"准备完成：accId={acc} t_public={t_public} t_id={t_id} "
            f"cash={format(cash_before_trade, 'f')} B0={ctx['b0Text']}"
        )

        # ---- 2. 产生真实订单（引擎停着，订单停在 NEW）----
        p.bar(
            report,
            ctx["ing"],
            ctx,
            1,
            100,
            104,
            "上涨 100→104 → 只买策略 BUY → Java 计划链路建带交易归属订单",
        )
        started_order = p.common.utc_now()
        rows, order_row = _wait_new_order(report, ctx, acc, t_id, 90.0)
        order_id = int(order_row["id"])
        order_public_id = order_row["public_id"]
        facts["order_id"] = str(order_id)
        facts["order_public_id"] = order_public_id
        report.check(
            "5m#1 后恰有一张 task=T、effect=OPEN、status=NEW 的订单",
            order_row["task"] == str(t_id)
            and order_row["effect"] == "OPEN"
            and order_row["status"] == "NEW",
            p.fmt(order_row),
        )
        report.check(
            "订单方向为 BUY / LONG / OPEN（Java 计划单带交易归属）",
            order_row["side"] == "BUY"
            and order_row["dir"] == "LONG"
            and order_row["effect"] == "OPEN",
            p.fmt({
                key: order_row.get(key)
                for key in ("public_id", "side", "dir", "effect", "status", "alloc", "task")
            }),
        )
        fills_after_order = p.rows_fills(acc)
        own_fills_after_order = [
            fill for fill in fills_after_order if fill["order_id"] == str(order_id)
        ]
        report.check(
            "订单建立后：p.rows_fills(accId) 里没有本订单的成交",
            not own_fills_after_order,
            p.fmt(fills_after_order),
        )
        positions_after_order = p.rows_positions(acc)
        task_pos_after_order = [
            row for row in positions_after_order if row["task"] == str(t_id)
        ]
        report.check(
            "订单建立后：p.rows_positions(accId) 没有 T 的持仓行",
            not task_pos_after_order,
            p.fmt(positions_after_order),
        )
        cash_after_order = p.cash_of(acc)
        report.check(
            "订单建立后：现金等于快照",
            cash_after_order == cash_before_trade,
            f"cash={format(cash_after_order, 'f')} snapshot={format(cash_before_trade, 'f')}",
        )
        facts["windows"]["orderReady"] = {
            "startedUtc": p.iso_z(started_order),
            "checkedUtc": _iso_now(),
            "snapshot": _db_snapshot(acc, t_id, order_id),
        }

        # ---- 3–6. V66 未确认窗口与确认后成交 ----
        try:
            with db_mod.connect() as conn:
                conn.rollback()

                # 3. 窗口 A：V66 未确认、目录确认列缺失
                started_a = p.common.utc_now()
                db_mod._trade_task_schema_cache.update(
                    known=True, ready=False, checked_at=time.monotonic()
                )
                with mock.patch.object(
                    db_mod, "_trade_task_columns_present", return_value=(True, False)
                ) as probe_a:
                    claimed_a = db_mod.claim_one(conn, "r18-s7-probe")
                conn.rollback()
                snap_a = _db_snapshot(acc, t_id, order_id)
                cache_a = dict(db_mod._trade_task_schema_cache)
                facts["windows"]["A"] = {
                    "startedUtc": p.iso_z(started_a),
                    "checkedUtc": _iso_now(),
                    "snapshot": snap_a,
                    "probeCalls": probe_a.call_count,
                    "cache": {
                        "known": bool(cache_a.get("known")),
                        "ready": bool(cache_a.get("ready")),
                    },
                    "claimed": None if claimed_a is None else {
                        key: str(claimed_a.get(key)) if claimed_a.get(key) is not None else ""
                        for key in ("id", "public_id", "account_id", "mode", "status")
                    },
                }
                report.require(
                    "窗口 A（V66 未确认、目录确认 positions 列缺失）：claim_one 返回 None，"
                    "带归属 PAPER 订单被跳过并保持 NEW",
                    claimed_a is None,
                    f"claimed={p.fmt(facts['windows']['A']['claimed'])} probeCalls={probe_a.call_count}",
                )
                report.check(
                    "窗口 A：fresh 目录探测被调用，且缓存更新为 known=True / ready=False",
                    probe_a.call_count >= 1
                    and cache_a.get("known") is True
                    and cache_a.get("ready") is False,
                    f"probeCalls={probe_a.call_count} known={cache_a.get('known')} ready={cache_a.get('ready')}",
                )
                _check_db_unchanged(report, "窗口 A", snap_a, t_id, cash_before_trade)

                # 4. 窗口 B：目录探测失败
                started_b = p.common.utc_now()
                db_mod._trade_task_schema_cache.update(
                    known=False, ready=False, checked_at=0.0
                )
                conn.rollback()
                outcome_b = "returned"
                claimed_b: Any = None
                exc_b: Exception | None = None
                with mock.patch.object(
                    db_mod,
                    "_trade_task_columns_present",
                    side_effect=psycopg.OperationalError("r18 s7 injected probe failure"),
                ) as probe_b:
                    try:
                        claimed_b = db_mod.claim_one(conn, "r18-s7-probe")
                        outcome_b = "returned"
                    except db_mod.TradeScopeSchemaNotReady as exc:
                        outcome_b = "TradeScopeSchemaNotReady"
                        exc_b = exc
                    except Exception as exc:  # noqa: BLE001
                        outcome_b = f"other:{type(exc).__name__}"
                        exc_b = exc
                conn.rollback()
                snap_b = _db_snapshot(acc, t_id, order_id)
                cache_b = dict(db_mod._trade_task_schema_cache)
                facts["windows"]["B"] = {
                    "startedUtc": p.iso_z(started_b),
                    "checkedUtc": _iso_now(),
                    "snapshot": snap_b,
                    "probeCalls": probe_b.call_count,
                    "outcome": outcome_b,
                    "exceptionType": type(exc_b).__name__ if exc_b else None,
                    "cache": {
                        "known": bool(cache_b.get("known")),
                        "ready": bool(cache_b.get("ready")),
                    },
                    "claimed": None if claimed_b is None else {
                        key: str(claimed_b.get(key)) if claimed_b.get(key) is not None else ""
                        for key in ("id", "public_id", "account_id", "mode", "status")
                    },
                }
                report.require(
                    "窗口 B（目录探测失败）：claim_one 抛 db.TradeScopeSchemaNotReady"
                    "（不回退旧口径、不认领订单）",
                    outcome_b == "TradeScopeSchemaNotReady" and probe_b.call_count >= 1,
                    f"outcome={outcome_b} probeCalls={probe_b.call_count} "
                    f"exc={type(exc_b).__name__ if exc_b else None}",
                )
                report.check(
                    "窗口 B：探测异常后缓存记为 known=True / ready=False（未就绪）",
                    cache_b.get("known") is True and cache_b.get("ready") is False,
                    f"known={cache_b.get('known')} ready={cache_b.get('ready')}",
                )
                _check_db_unchanged(report, "窗口 B", snap_b, t_id, cash_before_trade)

                # 5. 窗口 B2：未确认时 process_order 不写
                started_b2 = p.common.utc_now()
                db_mod._trade_task_schema_cache.update(
                    known=False, ready=False, checked_at=0.0
                )
                conn.rollback()
                order_b2: Any = None
                raised_b2: Exception | None = None
                with mock.patch.object(
                    db_mod,
                    "_trade_task_columns_present",
                    side_effect=psycopg.OperationalError("r18 s7 injected probe failure"),
                ) as probe_b2:
                    with conn.cursor() as cur:
                        order_b2 = db_mod._fetch_order(cur, order_id)
                    try:
                        engine_mod.process_order(conn, order_b2)
                    except Exception as exc:  # noqa: BLE001
                        raised_b2 = exc
                    finally:
                        conn.rollback()
                snap_b2 = _db_snapshot(acc, t_id, order_id)
                facts["windows"]["B2"] = {
                    "startedUtc": p.iso_z(started_b2),
                    "checkedUtc": _iso_now(),
                    "snapshot": snap_b2,
                    "probeCalls": probe_b2.call_count,
                    "raisedType": (
                        type(raised_b2).__name__ if raised_b2 is not None else None
                    ),
                    "orderDict": (
                        {
                            key: str(order_b2.get(key)) if order_b2.get(key) is not None else ""
                            for key in (
                                "id", "public_id", "account_id", "status", "mode",
                                "order_type", "side", "quantity", "price",
                            )
                        }
                        if isinstance(order_b2, dict)
                        else None
                    ),
                }
                report.require(
                    "窗口 B2（未确认时 process_order 不写）：engine.process_order 正常返回、"
                    "不抛异常（_process_paper_order 捕获 TradeScopeSchemaNotReady 后 conn.rollback()）",
                    raised_b2 is None,
                    f"raised={type(raised_b2).__name__ if raised_b2 else None} "
                    f"probeCalls={probe_b2.call_count}",
                )
                report.require(
                    "窗口 B2：成交路径确实到达被打桩的目录探测 db._trade_task_columns_present，未绕过 V66 确认",
                    probe_b2.call_count >= 1,
                    f"probeCalls={probe_b2.call_count}",
                )
                _check_db_unchanged(report, "窗口 B2", snap_b2, t_id, cash_before_trade)

                # 6. 窗口 C：确认就绪后只写本交易份额
                started_c = p.common.utc_now()
                ok_c = db_mod.confirm_position_trade_task_schema(conn)
                report.require(
                    "窗口 C：退出打桩后 confirm_position_trade_task_schema(conn) 返回 True",
                    ok_c is True,
                    f"result={ok_c!r}",
                )
                margin_ready = db_mod.margin_schema_ready(conn)
                report.check(
                    "窗口 C：V58/V59 保证金列齐全（引擎走保证金成交路径，PAPER fee=0）",
                    margin_ready is True,
                    f"marginSchemaReady={margin_ready!r}",
                )
                order_c = db_mod.claim_one(conn, "r18-s7-probe")
                ok_claim_c = isinstance(order_c, dict) and int(order_c["id"]) == int(order_id)
                if not ok_claim_c:
                    conn.rollback()
                report.require(
                    "窗口 C：claim_one 取到的正是第 2 步同一张订单（order['id'] == order_id）",
                    ok_claim_c,
                    f"expectedId={order_id} claimed="
                    f"{p.fmt({key: order_c.get(key) for key in ('id', 'public_id', 'account_id', 'status', 'mode', 'order_type')} if isinstance(order_c, dict) else order_c)}",
                )
                raised_c: Exception | None = None
                try:
                    engine_mod.process_order(conn, order_c)
                except Exception as exc:  # noqa: BLE001
                    raised_c = exc
                    conn.rollback()
                report.require(
                    "窗口 C：engine.process_order 成交本订单并提交（不抛异常）",
                    raised_c is None,
                    f"raised={type(raised_c).__name__}: "
                    f"{common.sanitize_text(str(raised_c))[:200] if raised_c else None}",
                )
                second = db_mod.claim_one(conn, "r18-s7-probe")
                conn.rollback()
                second_summary = (
                    {
                        key: str(second.get(key)) if second.get(key) is not None else ""
                        for key in ("id", "public_id", "account_id", "mode", "status", "order_type")
                    }
                    if isinstance(second, dict)
                    else second
                )
                second_ok = second is None or (
                    isinstance(second, dict)
                    and int(second.get("account_id", -1)) != int(acc)
                )
                report.check(
                    "窗口 C：第二次 claim_one 返回 None 或别的账户的订单（已 rollback，不处理）",
                    second_ok,
                    f"second={p.fmt(second_summary)}",
                )

                filled_row = next(
                    (row for row in p.rows_orders(acc) if row["id"] == str(order_id)),
                    None,
                )
                report.require(
                    "窗口 C：该订单状态为 FILLED",
                    filled_row is not None and filled_row["status"] == "FILLED",
                    p.fmt(filled_row),
                )
                order_det = _order_detail(order_id)
                report.require(
                    "窗口 C：订单行 FILLED / LONG / OPEN，带 task=T 与资金桶",
                    bool(order_det)
                    and order_det["status"] == "FILLED"
                    and order_det["dir"] == "LONG"
                    and order_det["effect"] == "OPEN"
                    and order_det["task"] == str(t_id)
                    and bool(order_det["alloc"]),
                    p.fmt(order_det),
                )
                fill_rows = _fills_for_order(order_id)
                report.require(
                    "窗口 C：fills 中本订单恰有 1 行（order_id/quantity/price/fee/direction/"
                    "position_effect/leverage）",
                    len(fill_rows) == 1,
                    p.fmt(fill_rows),
                )
                fill = fill_rows[0]

                task_positions = p.shares(acc, t_id)
                report.require(
                    "窗口 C：positions 中 trade_task_id=T 恰有 1 行且方向 LONG",
                    len(task_positions) == 1
                    and task_positions[0]["dir"] == "LONG"
                    and task_positions[0]["task"] == str(t_id),
                    p.fmt(task_positions),
                )
                pos = task_positions[0]
                pos_id = pos["id"]
                pos_det = _position_detail(pos_id)
                report.require(
                    "窗口 C：持仓行方向 LONG、归因 T，资金桶与订单一致",
                    bool(pos_det)
                    and pos_det["dir"] == "LONG"
                    and pos_det["task"] == str(t_id)
                    and bool(pos_det["alloc"])
                    and pos_det["alloc"] == order_det["alloc"],
                    p.fmt(pos_det),
                )
                all_positions = p.rows_positions(acc)
                all_fills = p.rows_fills(acc)
                report.check(
                    "窗口 C：全账户范围内本交易只有这 1 行持仓、1 张成交",
                    len(all_positions) == 1
                    and all_positions[0]["task"] == str(t_id)
                    and len(all_fills) == 1
                    and all_fills[0]["order_id"] == str(order_id),
                    f"positions={p.fmt(all_positions)} fills={p.fmt(all_fills)}",
                )

                fill_qty = Decimal(fill["qty"])
                fill_price = Decimal(fill["price"])
                fill_fee = Decimal(fill["fee"])
                order_qty = Decimal(order_det["qty"])
                order_price = Decimal(order_det["price"])
                leverage = int(order_det["leverage"])
                pos_leverage = int(pos_det["leverage"])
                report.check(
                    "窗口 C：成交数量/价格/方向/开平/杠杆与订单一致",
                    fill_qty == order_qty
                    and fill_price == order_price
                    and fill["dir"] == "LONG"
                    and fill["effect"] == "OPEN"
                    and int(fill["leverage"]) == leverage
                    and pos_leverage == leverage,
                    f"fill={p.fmt(fill)} orderPrice={order_det['price']} "
                    f"orderQty={order_det['qty']} orderLev={leverage} posLev={pos_leverage}",
                )
                expected_margin = _required_margin(fill_qty * fill_price, leverage)
                pos_margin = Decimal(pos_det["margin"])
                report.check(
                    "窗口 C：持仓保证金 = 成交名义额 ÷ 杠杆（18 位向下截断）；PAPER 无手续费（fee=0）",
                    pos_margin == expected_margin and fill_fee == Decimal("0"),
                    f"margin={pos_margin} expected={expected_margin} fee={fill_fee} "
                    f"leverage={leverage} notional={fill_qty * fill_price}",
                )
                order_margin = Decimal(order_det["margin"]) if order_det["margin"] else None
                report.check(
                    "窗口 C：订单 margin 列等于本笔开仓占用保证金",
                    order_margin is not None and order_margin == expected_margin,
                    f"orderMargin={order_margin} expected={expected_margin}",
                )
                cash_after = p.cash_of(acc)
                report.check(
                    "窗口 C：现金变化 = 成交前快照 − 成交名义额 ÷ 杠杆"
                    "（PAPER 无手续费，fee=0 不另扣）",
                    cash_after == cash_before_trade - expected_margin,
                    f"cashBefore={format(cash_before_trade, 'f')} "
                    f"cashAfter={format(cash_after, 'f')} expectedMargin={expected_margin} fee={fill_fee}",
                )
                report.check(
                    "窗口 C：现金减少量等于持仓行 margin（开仓保证金口径）",
                    cash_before_trade - cash_after == pos_margin,
                    f"delta={cash_before_trade - cash_after} margin={pos_margin}",
                )
                confirm_after = db_mod.confirm_position_trade_task_schema(conn)
                report.require(
                    "窗口 C：成交后 confirm_position_trade_task_schema(conn) 仍为 True",
                    confirm_after is True,
                    f"result={confirm_after!r}",
                )
                conn.rollback()

                snap_c = _db_snapshot(acc, t_id, order_id)
                facts.update({
                    "position_id": pos_id,
                    "fill": {
                        "order_id": str(order_id),
                        "qty": str(fill_qty),
                        "price": str(fill_price),
                        "fee": str(fill_fee),
                        "leverage": leverage,
                        "direction": fill["dir"],
                        "effect": fill["effect"],
                    },
                    "cashAfter": format(cash_after, "f"),
                    "expectedMargin": format(expected_margin, "f"),
                    "finalDbSnapshot": snap_c,
                })
                facts["windows"]["C"].update({
                    "startedUtc": p.iso_z(started_c),
                    "checkedUtc": _iso_now(),
                    "snapshot": snap_c,
                    "confirmResult": ok_c,
                    "marginSchemaReady": margin_ready,
                    "confirmAfterFill": confirm_after,
                    "secondClaim": second_summary,
                    "order": order_det,
                    "fill": fill,
                    "position": pos_det,
                })
        except RunFailure:
            raise
        except Exception as exc:  # noqa: BLE001
            report.require(
                "S7 窗口执行（意外异常转为 RunFailure）",
                False,
                f"{type(exc).__name__}: {common.sanitize_text(str(exc))[:300]}",
            )
    except RunFailure:
        raise
    except Exception as exc:  # noqa: BLE001
        report.require(
            "S7 执行（意外异常转为 RunFailure）",
            False,
            f"{type(exc).__name__}: {common.sanitize_text(str(exc))[:300]}",
        )
    finally:
        if db_mod is not None:
            try:
                db_mod._reset_position_trade_task_schema_cache()
                cache_reset = db_mod._trade_task_schema_cache
                report.check(
                    "收尾：db._reset_position_trade_task_schema_cache() 已复位（known=False / ready=False）",
                    cache_reset.get("known") is False and cache_reset.get("ready") is False,
                    f"known={cache_reset.get('known')} ready={cache_reset.get('ready')}",
                )
            except Exception as exc:  # noqa: BLE001
                report.check(
                    "收尾：重置 V66 探测缓存",
                    False,
                    common.sanitize_text(f"{type(exc).__name__}: {exc}")[:200],
                )
        disable_list = ctx.setdefault("disableClose", [])
        if t_public and t_public not in disable_list:
            disable_list.append(t_public)
        if t_public:
            report.note("引擎停着，停用产生的平仓单会停在 NEW，待主会话重启引擎后成交")
        facts["finishedUtc"] = _iso_now()
