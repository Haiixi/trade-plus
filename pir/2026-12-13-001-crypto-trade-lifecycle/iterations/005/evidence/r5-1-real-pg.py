"""R5-1 真实 PG 隔离复验：已接收且写失败的正式事件由补扫「待重试遍」恢复。

由 ``r5-1-real-pg.sh`` 在停掉隔离栈 strategy runner 后运行；runner 停着时所有
行情经签名摄入接口写入，因此「已入库但缺通知」是真实 NOTIFY 无人接收，而不是
模拟。本脚本在**进程内**构造真实 ``RunnerApp``（runtime_sandbox 角色连真实
tradepulse_e2e），只替换以下三处观测点，其余全部走真实 db/engine/executor：

* ``db.fetch_open_times_after``：透传真实查询并记录 (instrument, after, 返回列表)；
* ``db.insert_signals``：透传真实批量写入并记录结果；对指定用例的前 N 次调用注入
  ``ConnectionError``（模拟提交前失败）；
* ``RunnerApp._handle_candle_sync``：透传真实执行并记录返回值/异常。

每步打印接收顺序、真实查询下界与返回值、handle_candle 结果或异常、写入尝试与
结果、游标、``app._attempts`` 中的待重试记录、以及经超级用户连接查到的实际
持久化行。

用例（每个用例独立 PAPER 账户、独立标的）：
* ordered：依次通知 1..6（参考）；
* first-then-later：冷启动首条通知第 4 根写失败（游标为空），第 5 根通知后由
  补扫的待重试遍真实重试第 4 根；
* late-failure：先通知第 5 根，迟到的第 4 根写失败，补扫待重试遍恢复；
* two-late：两个策略同一标的走 late-failure 路径，每个策略第 4、6 根各一条；
* repeated-failure：迟到第 4 根连续两次写失败，补扫第三次成功；随后 1..6 各重送
  两遍并补扫，行不变。

前置：source /tmp/tradepulse-paper-e2e/env.sh；环境变量 R5_SANDBOX_DSN、
R5_SUPER_DSN 由包装脚本注入（口令不打印）。用法：python -B r5-1-real-pg.py。
退出码 0 = 全部 PASS，1 = 有 FAIL。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import runpy
import secrets
import string
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO = Path("/root/workspace/projects/trade-pulse")
RUNTIME = REPO / "runtime/python"
sys.path.insert(0, str(RUNTIME))

import psycopg  # noqa: E402

from tradepulse_runtime.strategy_runner import db  # noqa: E402
from tradepulse_runtime.strategy_runner.app import RunnerApp, _parse_open_time  # noqa: E402

mod = runpy.run_path(str(REPO / "scripts/e2e/paper_lifecycle_check.py"))
ApiClient = mod["ApiClient"]
IngestClient = mod["IngestClient"]
make_candle = mod["make_candle"]
fetch_page = mod["fetch_page"]
iso_z = mod["iso_z"]
INDICATOR_SOURCE = mod["INDICATOR_SOURCE"]
find_subscriptions = mod["find_subscriptions"]
subscription_evidence = mod["subscription_evidence"]
mask_email = mod["mask_email"]

BAR = timedelta(minutes=5)
INTERVAL = "5m"
# 0-based bar index: bar 4 (close 9) and bar 6 (close 9) are the SELL bars.
CLOSES = [13, 13, 13, 13, 9, 15, 9]

STRATEGY_SOURCE = '''
previous_sma = None
def on_bar(ctx):
    global previous_sma
    pts = ctx["indicator"]("__INDICATOR_NAME__", {"n": 3})
    if not pts:
        return None
    current = float(pts[-1]["values"]["sma"])
    previous = previous_sma
    previous_sma = current
    if previous is not None and previous > 12 and current < 12:
        return {"side": "SELL", "strength": "1", "previous": previous, "current": current}
    return None
'''

CASES = [
    ("ordered", "ORDERED", ["A"]),
    ("first-then-later", "FIRSTLATER", ["A"]),
    ("late-failure", "LATEFAIL", ["A"]),
    ("two-late", "TWOLATE", ["A", "B"]),
    ("repeated-failure", "REPEAT", ["A"]),
]

FAILURES: list[str] = []
QUERY_LOG: list[dict[str, Any]] = []
INSERT_LOG: list[dict[str, Any]] = []
FAIL_BUDGET: dict[str, int] = {}


def short(instrument_id: str) -> str:
    return instrument_id.rsplit(":", 1)[-1]


def check(name: str, ok: bool, detail: str = "") -> bool:
    suffix = f": {detail}" if detail else ""
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{suffix}")
    if not ok:
        FAILURES.append(name)
    return ok


def expect(name: str, actual: Any, expected: Any) -> bool:
    return check(name, actual == expected, f"expected={expected} actual={actual}")


def enable_task(api, task_id: str) -> tuple[int, dict[str, Any]]:
    """POST /enable，422 时返回解析后的失败明细而不是抛断整个脚本。"""
    try:
        return api.call("POST", f"/api/v1/trade-tasks/{task_id}/enable", {})
    except mod["HttpError"] as exc:
        try:
            parsed = json.loads(getattr(exc, "body", "") or "{}")
        except json.JSONDecodeError:
            parsed = {"raw": getattr(exc, "body", "")[:500]}
        return int(getattr(exc, "status", 0)), parsed


class Local:
    """本次脚本的时间轴与对象索引。"""

    def __init__(self) -> None:
        now = datetime.now(timezone.utc)
        end = now.replace(second=0, microsecond=0) - timedelta(
            minutes=now.minute % 5
        )
        self.opens = {k: end - BAR * (8 - k) for k in range(7)}
        self.index = {moment: k for k, moment in self.opens.items()}

    def idx(self, stamp: datetime | None) -> int | None:
        if stamp is None:
            return None
        stamp = stamp.astimezone(timezone.utc)
        if stamp in self.index:
            return self.index[stamp]
        return int((stamp - self.opens[0]) / BAR)

    def list_idx(self, values: list[datetime]) -> list[int]:
        return [self.idx(v) for v in values]  # type: ignore[misc]


LOCAL: Local


def super_conn() -> psycopg.Connection:
    return psycopg.connect(os.environ["R5_SUPER_DSN"], autocommit=True)


def candle_count(conn: psycopg.Connection) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM candles")
        return int(cur.fetchone()[0])


def rows_of(conn: psycopg.Connection, instrument_id: str) -> list[tuple[int, str]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT strategy_id, bar_time, side FROM signals "
            "WHERE instrument_id=%s ORDER BY bar_time, strategy_id",
            (instrument_id,),
        )
        return [(LOCAL.idx(r[1]), r[2]) for r in cur.fetchall()]  # type: ignore[list-item]


def rows_detail(
    conn: psycopg.Connection, instrument_id: str
) -> list[tuple[int, str, int]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT strategy_id, bar_time, side FROM signals "
            "WHERE instrument_id=%s ORDER BY bar_time, strategy_id",
            (instrument_id,),
        )
        return [(LOCAL.idx(r[1]), r[2], r[0]) for r in cur.fetchall()]  # type: ignore[list-item]


def insert_attempts(instrument_id: str, bar_index: int) -> list[dict[str, Any]]:
    return [
        entry
        for entry in INSERT_LOG
        if entry["instrument"] == instrument_id
        and any(bar == bar_index for _, bar in entry["rows"])
    ]


class AppCase:
    def __init__(
        self, app: RunnerApp, conn: psycopg.Connection, name: str, instrument: str
    ) -> None:
        self.app = app
        self.conn = conn
        self.name = name
        self.instrument = instrument
        self.key = (instrument, INTERVAL)
        self.receive: list[str] = []

    @property
    def cursor(self) -> int | None:
        return LOCAL.idx(self.app._cursors.get(self.key))

    def attempts(self) -> dict[int, int]:
        return {
            idx: count
            for stamp, count in self.app._attempts.get(self.key, {}).items()
            for idx in [LOCAL.idx(stamp)]
            if idx is not None
        }

    def rows(self) -> list[tuple[int, str]]:
        return rows_of(self.conn, self.instrument)

    def dump(self, tag: str) -> None:
        print(
            f"  [state] {self.name} {tag} receive={self.receive} cursor={self.cursor} "
            f"attempts={self.attempts()} rows={self.rows()}"
        )

    async def notify(self, index: int) -> None:
        self.receive.append(f"notify-{index}")
        print(f"  notify {self.name} bar={index}")
        payload = {
            "instrumentId": self.instrument,
            "interval": INTERVAL,
            "openTime": LOCAL.opens[index].isoformat(),
        }
        await self.app._on_notify("candle_updated", json.dumps(payload))
        self.dump(f"after-notify-{index}")

    async def sweep(self, label: str) -> None:
        self.receive.append(f"sweep-{label}")
        print(f"  sweep {self.name} {label}")
        await self.app._sweep_once()
        self.dump(f"after-sweep-{label}")


def install_wrappers(app: RunnerApp) -> None:
    real_fetch = db.fetch_open_times_after

    def fetch_open(conn, instrument_id, interval, after, limit):
        result = real_fetch(conn, instrument_id, interval, after, limit)
        QUERY_LOG.append(
            {
                "instrument": instrument_id,
                "after": after,
                "limit": limit,
                "returned": list(result),
            }
        )
        print(
            f"  query open_times {short(instrument_id)} after={LOCAL.idx(after)} "
            f"limit={limit} -> {LOCAL.list_idx(list(result))}"
        )
        return result

    db.fetch_open_times_after = fetch_open  # type: ignore[assignment]

    real_insert = db.insert_signals

    def insert(conn, rows):
        instrument = rows[0]["instrument_id"]
        desc = [(row["strategy_id"], LOCAL.idx(row["bar_time"])) for row in rows]
        budget = FAIL_BUDGET.get(instrument, 0)
        if budget > 0:
            FAIL_BUDGET[instrument] = budget - 1
            INSERT_LOG.append(
                {"instrument": instrument, "rows": desc, "outcome": "injected-failure"}
            )
            print(f"  insert {short(instrument)} rows={desc} -> INJECTED ConnectionError")
            raise ConnectionError("injected first-commit failure")
        try:
            attempted = real_insert(conn, rows)
        except Exception as exc:  # noqa: BLE001
            INSERT_LOG.append(
                {
                    "instrument": instrument,
                    "rows": desc,
                    "outcome": f"{type(exc).__name__}: {exc}",
                }
            )
            print(
                f"  insert {short(instrument)} rows={desc} -> EXC "
                f"{type(exc).__name__}: {exc}"
            )
            raise
        INSERT_LOG.append(
            {
                "instrument": instrument,
                "rows": desc,
                "outcome": f"ok attempted={attempted}",
            }
        )
        print(f"  insert {short(instrument)} rows={desc} -> ok attempted={attempted}")
        return attempted

    db.insert_signals = insert  # type: ignore[assignment]

    real_sync = app._handle_candle_sync

    def sync(instrument_id, interval, open_time):
        ot = _parse_open_time(open_time)
        try:
            result = real_sync(instrument_id, interval, open_time)
        except Exception as exc:  # noqa: BLE001
            print(
                f"  handle_candle {short(instrument_id)} bar={LOCAL.idx(ot)} "
                f"-> RAISED {type(exc).__name__}"
            )
            raise
        print(
            f"  handle_candle {short(instrument_id)} bar={LOCAL.idx(ot)} "
            f"-> signals={result}"
        )
        return result

    app._handle_candle_sync = sync  # type: ignore[assignment]


def plan_nodes(lines: list[str]) -> list[str]:
    """从 EXPLAIN 文本提取实际计划节点（节点类型 + 目标对象，去掉 cost 段）。"""
    nodes: list[str] = []
    for line in lines:
        text = line.strip()
        for marker in (
            "Seq Scan",
            "Index Only Scan",
            "Index Scan",
            "Bitmap Heap Scan",
            "Bitmap Index Scan",
        ):
            if marker in text:
                snippet = text[text.find(marker):].split(" (cost=")[0]
                nodes.append(snippet)
                break
    return nodes


async def main() -> int:
    global LOCAL
    logging.disable(logging.INFO)
    LOCAL = Local()
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080")
    secret = os.environ["TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET"]
    sandbox_dsn = os.environ["R5_SANDBOX_DSN"]
    super_dsn = os.environ["R5_SUPER_DSN"]
    java_log = os.environ.get("JAVA_LOG_PATH", "")
    java_offset = 0
    if java_log and os.path.exists(java_log):
        java_offset = os.path.getsize(java_log)

    api = ApiClient(api_base)
    ingest = IngestClient(api_base, secret)

    print("== R5-1 真实 PG 隔离复验 ==")
    print(
        "API=%s  sandbox DSN: host=127.0.0.1 port=55432 dbname=tradepulse_e2e "
        "user=runtime_sandbox password=***" % api_base
    )
    print(
        f"时间轴：第 0 根 open={iso_z(LOCAL.opens[0])} 第 6 根 open={iso_z(LOCAL.opens[6])}"
    )
    print(
        f"收盘序列 {CLOSES}；第 6 根收盘 {iso_z(LOCAL.opens[6] + BAR)}"
        "（早于运行时刻，全部陈旧）"
    )

    conn = super_conn()
    state: dict[str, dict[str, Any]] = {}
    created: list[dict[str, Any]] = []

    async def body() -> None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        tag = "".join(
            secrets.choice(string.ascii_uppercase + string.digits) for _ in range(3)
        )
        email = f"pir-r5-{stamp}-{secrets.token_hex(3)}@tradepulse.local"
        account_password = "Pir-R5-" + secrets.token_hex(8)
        api.register(email, account_password)
        check("注册随机用户 201", bool(api.access_token), f"email={mask_email(email)}")

        # 资金桶按（账户 × 策略）计额：每个用例单独建一个 PAPER 账户。
        accounts: dict[str, dict[str, Any]] = {}
        for case, _, _ in CASES:
            status, account = api.call(
                "POST",
                "/api/v1/accounts",
                {
                    "category": "CRYPTO",
                    "mode": "PAPER",
                    "venue": "BINANCE",
                    "name": f"r5 {case} {stamp}",
                    "cash": "10000",
                },
            )
            check(
                f"[{case}] 账户创建 201 且 CRYPTO/PAPER/BINANCE",
                status == 201,
                f"status={status}",
            )
            check(
                f"[{case}] 账户类别/模式/场地",
                account.get("category") == "CRYPTO"
                and account.get("mode") == "PAPER"
                and account.get("venue") == "BINANCE",
                json.dumps({k: account.get(k) for k in ("category", "mode", "venue")}),
            )
            accounts[case] = account

        indicator_name = f"r5 sma3 {stamp} {tag}"
        status, indicator = api.call(
            "POST",
            "/api/v1/custom-indicators",
            {
                "name": indicator_name,
                "description": "三期均线（R5-1 真实待重试复验）",
                "sourceText": INDICATOR_SOURCE,
            },
        )
        check(
            "指标创建 201 且 ACTIVE",
            status == 201 and indicator.get("status") == "ACTIVE",
            f"status={status}",
        )
        strategies: dict[str, dict[str, Any]] = {}
        for key in ("A", "B"):
            status, strategy = api.call(
                "POST",
                "/api/v1/strategies",
                {
                    "name": f"r5 prev-sma {key} {stamp} {tag}",
                    "assetClass": "CRYPTO",
                    "dialect": "PYTHON",
                    "sourceText": STRATEGY_SOURCE.replace(
                        "__INDICATOR_NAME__", indicator_name
                    ),
                },
            )
            check(
                f"策略 {key} 创建 201 且 ACTIVE",
                status == 201 and strategy.get("status") == "ACTIVE",
                f"status={status}",
            )
            strategies[key] = strategy
        print(
            f"对象：accounts={[str(a['publicId']) for a in accounts.values()]} "
            f"indicator={indicator.get('publicId')} "
            f"strategyA={strategies['A'].get('publicId')} "
            f"strategyB={strategies['B'].get('publicId')}"
        )

        # ---- 建标的、建任务并开启（AC-1 正常创建与启用） ----
        for case, suffix, strategy_keys in CASES:
            symbol = f"PIR5{tag}{suffix}USDT"
            instrument = f"BINANCE:SPOT:{symbol}"
            status, payload = ingest.candles(
                [make_candle(symbol, LOCAL.opens[0], CLOSES[0])]
            )
            check(
                f"[{case}] 第 0 根写入建标的",
                status == 200 and int(payload.get("changed", -1)) == 1,
                f"status={status} changed={payload.get('changed')} "
                f"instrument={instrument}",
            )
            case_account_id = str(accounts[case]["publicId"])
            tasks: list[dict[str, Any]] = []
            for strategy_key in strategy_keys:
                status, task = api.call(
                    "POST",
                    "/api/v1/trade-tasks",
                    {
                        "accountPublicId": case_account_id,
                        "strategyPublicId": strategies[strategy_key]["publicId"],
                        "instrumentId": instrument,
                        "interval": INTERVAL,
                        "amount": "1000",
                        "executionMode": "AUTO",
                        "name": f"r5 {case} {strategy_key} {stamp}",
                    },
                )
                check(
                    f"[{case}/{strategy_key}] 交易创建 201 且 OFF",
                    status == 201
                    and task.get("status") == "OFF"
                    and task.get("enabled") is False,
                    f"status={status} taskStatus={task.get('status')}",
                )
                created.append(
                    {"case": case, "strategy": strategy_key, "task": task["publicId"]}
                )
                status, body = enable_task(api, task["publicId"])
                enabled = (body or {}).get("task") or {}
                check(
                    f"[{case}/{strategy_key}] 开启 200 且 RUNNING",
                    status == 200
                    and (body or {}).get("ok") is True
                    and enabled.get("status") == "RUNNING",
                    f"status={status} failures={(body or {}).get('failures')}",
                )
                if status != 200:
                    print(
                        f"  [{case}/{strategy_key}] enable 失败明细："
                        + json.dumps((body or {}).get("failures"), ensure_ascii=False)
                    )
                allocation_id = str(enabled.get("allocationPublicId") or "")
                check(
                    f"[{case}/{strategy_key}] 资金桶非空",
                    bool(allocation_id),
                    f"allocation={allocation_id}",
                )
                detail = api.get(f"/api/v1/trade-tasks/{task['publicId']}")
                check(
                    f"[{case}/{strategy_key}] 详情 RUNNING、资金桶一致、未产生订单",
                    detail.get("status") == "RUNNING"
                    and str(detail.get("allocationPublicId")) == allocation_id
                    and int(detail.get("ordersCount", -1)) == 0,
                    json.dumps(
                        {
                            k: detail.get(k)
                            for k in ("status", "allocationPublicId", "ordersCount")
                        },
                        ensure_ascii=False,
                    ),
                )
                subs = find_subscriptions(
                    api, strategies[strategy_key]["publicId"], instrument, INTERVAL
                )
                check(
                    f"[{case}/{strategy_key}] 订阅唯一且 ACTIVE/PAPER，"
                    "账户与资金桶归属本次对象",
                    len(subs) == 1
                    and subs[0].get("status") == "ACTIVE"
                    and (subs[0].get("execution") or {}).get("mode") == "PAPER"
                    and str(
                        (subs[0].get("execution") or {}).get("accountPublicId")
                    )
                    == case_account_id
                    and str(
                        (subs[0].get("execution") or {}).get("allocationPublicId")
                    )
                    == allocation_id,
                    json.dumps(
                        subscription_evidence(subs[0]) if subs else {},
                        ensure_ascii=False,
                    )[:400],
                )
                tasks.append(
                    {
                        "strategy": strategy_key,
                        "task": task["publicId"],
                        "allocation": allocation_id,
                    }
                )
            state[case] = {
                "instrument": instrument,
                "symbol": symbol,
                "tasks": tasks,
            }

        # ---- 第 1..5 根经签名入口写入（runner 停着） ----
        for case, _, _ in CASES:
            symbol = state[case]["symbol"]
            for index in range(1, 6):
                status, payload = ingest.candles(
                    [make_candle(symbol, LOCAL.opens[index], CLOSES[index])]
                )
                check(
                    f"[{case}] 第 {index} 根写入 changed=1",
                    status == 200 and int(payload.get("changed", -1)) == 1,
                    f"status={status} changed={payload.get('changed')}",
                )

        # ---- 进程内真实 RunnerApp（runtime_sandbox 角色） ----
        os.environ["PG_DSN"] = sandbox_dsn
        os.environ["RUNNER_ID"] = "paper-r5-inproc"
        app = RunnerApp()
        await app.refresh_registry()
        active = app.registry.active_keys()
        for case, _, _ in CASES:
            key = (state[case]["instrument"], INTERVAL)
            check(
                f"[{case}] refresh_registry 含本标的 key",
                key in active,
                f"key={key}",
            )
        # 每个用例只让 sweep 处理当前 key：其余用例的行情已在库中但尚未驱动，
        # 若一次 sweep 覆盖全部 key，会把它们的缺口提前补走，破坏用例独立性。
        current_keys: list[tuple[str, str]] = []

        def active_keys() -> list[tuple[str, str]]:
            return list(current_keys)

        app.registry.active_keys = active_keys  # type: ignore[assignment]
        install_wrappers(app)

        def select(case: str) -> None:
            current_keys.clear()
            current_keys.append((state[case]["instrument"], INTERVAL))
            print(f"  active key -> {case} {state[case]['instrument']}")

        cases = {
            case: AppCase(app, conn, case, state[case]["instrument"])
            for case, _, _ in CASES
        }

        def last_query(case: str) -> dict[str, Any]:
            instrument = state[case]["instrument"]
            return [q for q in QUERY_LOG if q["instrument"] == instrument][-1]

        def query_count(case: str) -> int:
            instrument = state[case]["instrument"]
            return sum(1 for q in QUERY_LOG if q["instrument"] == instrument)

        def ingest_bar6(case: str) -> None:
            status, payload = ingest.candles(
                [make_candle(state[case]["symbol"], LOCAL.opens[6], CLOSES[6])]
            )
            check(
                f"[{case}] 第 6 根写入 changed=1",
                status == 200 and int(payload.get("changed", -1)) == 1,
                f"status={status} changed={payload.get('changed')}",
            )

        async def finish_case(case: str, strategy_count: int) -> None:
            target = cases[case]
            expected = [(4, "SELL")] * strategy_count + [
                (6, "SELL")
            ] * strategy_count
            expect(
                f"[{case}] 最终持久化行恰为第 4/6 根 SELL", target.rows(), expected
            )
            expect(f"[{case}] 游标停在第 6 根", target.cursor, 6)
            expect(f"[{case}] 待重试记录已清空", target.attempts(), {})
            target.dump("final")

        # ---- 用例 ordered ----
        print("\n== 用例 ordered：依次通知 1..6 ==")
        cs = cases["ordered"]
        select("ordered")
        for index in range(1, 6):
            await cs.notify(index)
            expect(f"[ordered] 通知 {index} 后游标={index}", cs.cursor, index)
        ingest_bar6("ordered")
        await cs.notify(6)
        expect("[ordered] 通知 6 后游标=6", cs.cursor, 6)
        await cs.sweep("#1")
        await finish_case("ordered", 1)

        # ---- 用例 first-then-later ----
        print(
            "\n== 用例 first-then-later：冷启动第 4 根首写失败，"
            "第 5 根通知后补扫待重试遍恢复 =="
        )
        cs = cases["first-then-later"]
        select("first-then-later")
        FAIL_BUDGET[cs.instrument] = 1
        await cs.notify(4)  # 冷启动：重建 0..4，事件第 4 根写失败
        expect("[first-then-later] 第 4 根写失败后无持久化行", cs.rows(), [])
        expect("[first-then-later] 第 4 根写失败后游标为空", cs.cursor, None)
        expect("[first-then-later] 第 4 根写失败后待重试记录={4:1}", cs.attempts(), {4: 1})
        await cs.notify(5)
        expect("[first-then-later] 通知 5 后游标=5", cs.cursor, 5)
        expect(
            "[first-then-later] 通知 5 后待重试记录保留 {4:1}", cs.attempts(), {4: 1}
        )
        for round_no in (1, 2):
            before = query_count("first-then-later")
            await cs.sweep(f"#{round_no}")
            q = last_query("first-then-later")
            expect(
                f"[first-then-later] 补扫 #{round_no} 下界=第 5 根且返回空",
                (LOCAL.idx(q["after"]), LOCAL.list_idx(q["returned"])),
                (5, []),
            )
            expect(
                f"[first-then-later] 补扫 #{round_no} 只触发 1 次真实查询",
                query_count("first-then-later") - before,
                1,
            )
        attempts = insert_attempts(cs.instrument, 4)
        expect(
            "[first-then-later] 第 4 根共 2 次真实写入尝试（注入失败+重试成功）",
            len(attempts),
            2,
        )
        check(
            "[first-then-later] 第 4 根最后一次写入成功",
            bool(attempts) and attempts[-1]["outcome"].startswith("ok"),
            attempts[-1]["outcome"] if attempts else "no attempts",
        )
        expect(
            "[first-then-later] 补扫后恰一条第 4 根 SELL", cs.rows(), [(4, "SELL")]
        )
        expect("[first-then-later] 补扫后待重试记录清空", cs.attempts(), {})
        expect("[first-then-later] 补扫后游标仍=5", cs.cursor, 5)
        ingest_bar6("first-then-later")
        await cs.notify(6)
        await cs.sweep("#3")
        await finish_case("first-then-later", 1)

        # ---- 用例 late-failure ----
        print("\n== 用例 late-failure：先通知第 5 根，迟到第 4 根写失败后补扫恢复 ==")
        cs = cases["late-failure"]
        select("late-failure")
        await cs.notify(5)  # 冷启动重建 0..5；第 5 根无信号
        expect("[late-failure] 冷启动第 5 根后无持久化行", cs.rows(), [])
        expect("[late-failure] 冷启动第 5 根后游标=5", cs.cursor, 5)
        FAIL_BUDGET[cs.instrument] = 1
        await cs.notify(4)  # 迟到事件，注入写失败
        expect("[late-failure] 迟到第 4 根写失败后无持久化行", cs.rows(), [])
        expect("[late-failure] 迟到第 4 根写失败后游标仍=5", cs.cursor, 5)
        expect("[late-failure] 迟到第 4 根写失败后待重试记录={4:1}", cs.attempts(), {4: 1})
        await cs.notify(5)  # 重复通知第 5 根
        expect("[late-failure] 重复通知 5 后游标仍=5", cs.cursor, 5)
        expect(
            "[late-failure] 重复通知 5 后待重试记录保留 {4:1}", cs.attempts(), {4: 1}
        )
        for round_no in (1, 2):
            before = query_count("late-failure")
            await cs.sweep(f"#{round_no}")
            q = last_query("late-failure")
            expect(
                f"[late-failure] 补扫 #{round_no} 下界=第 5 根且返回空",
                (LOCAL.idx(q["after"]), LOCAL.list_idx(q["returned"])),
                (5, []),
            )
            expect(
                f"[late-failure] 补扫 #{round_no} 只触发 1 次真实查询",
                query_count("late-failure") - before,
                1,
            )
        expect("[late-failure] 补扫后恰一条第 4 根 SELL", cs.rows(), [(4, "SELL")])
        expect("[late-failure] 补扫后待重试记录清空", cs.attempts(), {})
        expect("[late-failure] 补扫后游标仍=5", cs.cursor, 5)
        ingest_bar6("late-failure")
        await cs.notify(6)
        await cs.sweep("#3")
        await finish_case("late-failure", 1)

        # ---- 用例 two-late ----
        print("\n== 用例 two-late：两个策略同一标的，走迟到失败路径 ==")
        cs = cases["two-late"]
        select("two-late")
        await cs.notify(5)
        expect("[two-late] 冷启动第 5 根后无持久化行", cs.rows(), [])
        expect("[two-late] 冷启动第 5 根后游标=5", cs.cursor, 5)
        FAIL_BUDGET[cs.instrument] = 1
        await cs.notify(4)  # 两行批量写失败一次
        expect("[two-late] 迟到第 4 根批量写失败后无持久化行", cs.rows(), [])
        expect("[two-late] 迟到第 4 根批量写失败后待重试记录={4:1}", cs.attempts(), {4: 1})
        await cs.notify(5)
        expect("[two-late] 重复通知 5 后待重试记录保留 {4:1}", cs.attempts(), {4: 1})
        for round_no in (1, 2):
            await cs.sweep(f"#{round_no}")
            q = last_query("two-late")
            expect(
                f"[two-late] 补扫 #{round_no} 下界=第 5 根且返回空",
                (LOCAL.idx(q["after"]), LOCAL.list_idx(q["returned"])),
                (5, []),
            )
        shape = cs.rows()
        expect("[two-late] 每个策略恰一条第 4 根 SELL", shape, [(4, "SELL")] * 2)
        expect(
            "[two-late] 两个策略 ID 不同",
            len({sid for _, _, sid in rows_detail(conn, cs.instrument)}),
            2,
        )
        expect("[two-late] 补扫后待重试记录清空", cs.attempts(), {})
        ingest_bar6("two-late")
        await cs.notify(6)
        await cs.sweep("#3")
        await finish_case("two-late", 2)

        # ---- 用例 repeated-failure ----
        print("\n== 用例 repeated-failure：迟到第 4 根连续两次写失败，第三次重试成功 ==")
        cs = cases["repeated-failure"]
        select("repeated-failure")
        await cs.notify(5)
        expect("[repeated-failure] 冷启动第 5 根后游标=5", cs.cursor, 5)
        FAIL_BUDGET[cs.instrument] = 2
        await cs.notify(4)  # 第 1 次失败
        expect("[repeated-failure] 第 1 次失败后待重试记录={4:1}", cs.attempts(), {4: 1})
        await cs.notify(4)  # 第 2 次失败
        expect("[repeated-failure] 第 2 次失败后待重试记录={4:2}", cs.attempts(), {4: 2})
        await cs.sweep("#1")  # 第 3 次：成功
        expect("[repeated-failure] 补扫重试后恰一条第 4 根 SELL", cs.rows(), [(4, "SELL")])
        expect("[repeated-failure] 补扫重试后待重试记录清空", cs.attempts(), {})
        ingest_bar6("repeated-failure")
        await cs.notify(6)
        await cs.sweep("#2")
        baseline = cs.rows()
        expect(
            "[repeated-failure] 第 6 根后行=(4,6) 各一条",
            baseline,
            [(4, "SELL"), (6, "SELL")],
        )
        for _ in range(2):
            for index in range(1, 7):
                await cs.notify(index)
            await cs.sweep("#resend")
        expect("[repeated-failure] 重送两遍并补扫后行完全不变", cs.rows(), baseline)
        expect("[repeated-failure] 重送后游标仍=6", cs.cursor, 6)
        expect("[repeated-failure] 重送后待重试记录仍为空", cs.attempts(), {})
        await finish_case("repeated-failure", 1)

        # ---- 唯一约束与幂等重放 ----
        print("\n== 唯一约束与幂等重放 ==")
        with conn.cursor() as cur:
            cur.execute(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE indexname='uq_signals_strategy'"
            )
            indexes = cur.fetchall()
        print(f"pg_indexes uq_signals_strategy: {indexes}")
        check(
            "uq_signals_strategy 为四列唯一索引",
            len(indexes) == 1
            and "UNIQUE" in indexes[0][1]
            and all(
                column in indexes[0][1]
                for column in (
                    "strategy_id",
                    "instrument_id",
                    "interval",
                    "bar_time",
                )
            ),
            indexes[0][1] if indexes else "missing",
        )
        with conn.cursor() as cur:
            cur.execute(
                "SELECT s.strategy_id, s.instrument_id, s.interval, s.side, "
                "s.strength, s.bar_time, s.payload, s.runner_id, "
                "s.subscription_id, z.public_id "
                "FROM signals s LEFT JOIN zones z ON z.id = s.zone_id "
                "WHERE s.instrument_id = %s ORDER BY s.bar_time LIMIT 1",
                (state["ordered"]["instrument"],),
            )
            existing = cur.fetchone()
            cur.execute(
                "SELECT count(*) FROM signals WHERE instrument_id=%s",
                (state["ordered"]["instrument"],),
            )
            replay_before = cur.fetchone()[0]
        replay_row = {
            "strategy_id": existing[0],
            "instrument_id": existing[1],
            "interval": existing[2],
            "side": existing[3],
            "strength": existing[4],
            "bar_time": existing[5],
            "payload": existing[6] or {},
            "runner_id": existing[7],
            "subscription_id": existing[8],
            "zone_public_id": existing[9],
        }
        print(
            "replay row: strategy_id=%s bar=%s side=%s"
            % (
                replay_row["strategy_id"],
                LOCAL.idx(replay_row["bar_time"]),
                replay_row["side"],
            )
        )
        sandbox_conn = db.connect(sandbox_dsn)
        try:
            attempted = db.insert_signals(sandbox_conn, [replay_row])
        finally:
            sandbox_conn.close()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM signals WHERE instrument_id=%s",
                (state["ordered"]["instrument"],),
            )
            replay_after = cur.fetchone()[0]
        print(
            f"runtime_sandbox 重放已存在行：attempted={attempted} "
            f"rows {replay_before}->{replay_after}"
        )
        check(
            "重放已存在行不新增行",
            replay_after == replay_before,
            f"{replay_before}->{replay_after}",
        )

        # ---- 真实查询计划（标题按实际节点类型打印） ----
        print("\n== 真实查询计划 ==")
        explain_sql = (
            "EXPLAIN SELECT DISTINCT open_time FROM candles "
            "WHERE instrument_id=%s AND interval=%s AND open_time > %s "
            "ORDER BY open_time ASC LIMIT %s"
        )
        explain_args = (
            state["ordered"]["instrument"],
            INTERVAL,
            LOCAL.opens[3],
            50,
        )
        with conn.cursor() as cur:
            cur.execute(explain_sql, explain_args)
            plan_default = [row[0] for row in cur.fetchall()]
            cur.execute("SET enable_seqscan = off")
            cur.execute(explain_sql, explain_args)
            plan_forced = [row[0] for row in cur.fetchall()]
            cur.execute("RESET enable_seqscan")
            conn.rollback()
        default_nodes = plan_nodes(plan_default)
        forced_nodes = plan_nodes(plan_forced)
        print(f"EXPLAIN（默认计划节点：{'、'.join(default_nodes) or '未识别'}）:")
        for line in plan_default:
            print(f"  {line}")
        print(f"EXPLAIN（SET enable_seqscan=off 计划节点：{'、'.join(forced_nodes) or '未识别'}）:")
        for line in plan_forced:
            print(f"  {line}")
        forced_uses_index = any(
            "idx_candles_instrument_interval_time" in line for line in plan_forced
        )
        check(
            "缺口查询在关闭 seqscan 后使用 idx_candles_instrument_interval_time",
            forced_uses_index,
            f"forced_uses_index={forced_uses_index}",
        )
        print(
            f"  note: 默认计划节点={default_nodes}；candles 当前仅 "
            f"{candle_count(conn)} 行，小表下规划器按成本选择，"
            "索引可用性以 forced plan 为准。"
        )

        # ---- F-04 列权限回归 ----
        print("\n== F-04 列权限回归 ==")
        with conn.cursor() as cur:
            cur.execute(
                "SELECT has_table_privilege('runtime_sandbox','signals','SELECT'), "
                "has_table_privilege('runtime_sandbox','signals','INSERT')"
            )
            table_select, table_insert = cur.fetchone()
            column_privs = {}
            for column in (
                "strategy_id",
                "instrument_id",
                "interval",
                "bar_time",
                "payload",
            ):
                cur.execute(
                    "SELECT has_column_privilege('runtime_sandbox','signals',%s,'SELECT')",
                    (column,),
                )
                column_privs[column] = cur.fetchone()[0]
        print(
            f"signals 整表: SELECT={table_select} INSERT={table_insert}; "
            f"列 SELECT: {column_privs}"
        )
        check("signals 整表 SELECT=false", table_select is False, str(table_select))
        check("signals 整表 INSERT=true", table_insert is True, str(table_insert))
        check(
            "冲突键四列 SELECT=true",
            all(
                column_privs[c] is True
                for c in ("strategy_id", "instrument_id", "interval", "bar_time")
            ),
            str(column_privs),
        )
        check("payload SELECT=false", column_privs["payload"] is False, str(column_privs))

        # ---- 陈旧行情只写信号：计划、订单、成交、持仓、影子均为 0 ----
        print("\n== 陈旧行情只写信号（等待 12s 让计划轮询跑完） ==")
        await asyncio.sleep(12.0)
        for case, _, _ in CASES:
            for task in state[case]["tasks"]:
                counts = {
                    tab: int(fetch_page(api, task["task"], tab).get("total") or 0)
                    for tab in (
                        "signals",
                        "plans",
                        "orders",
                        "fills",
                        "positions",
                        "shadow-orders",
                    )
                }
                expect(
                    f"[{case}/{task['strategy']}] 陈旧信号："
                    "plans/orders/fills/positions/shadow=0",
                    [counts[t] for t in ("plans", "orders", "fills", "positions", "shadow-orders")],
                    [0, 0, 0, 0, 0],
                )
                print(f"  [{case}/{task['strategy']}] tab counts={counts}")
        stale = 0
        if java_log and os.path.exists(java_log):
            with open(java_log, "rb") as handle:
                handle.seek(java_offset)
                text = handle.read().decode("utf-8", "replace")
            stale = text.count("SIGNAL_STALE")
        print(f"java.log 本次启动以来 SIGNAL_STALE 出现 {stale} 次（预期 > 0）")
        check("陈旧信号触发 SIGNAL_STALE 日志", stale > 0, f"count={stale}")

    try:
        await body()
    except Exception as exc:  # noqa: BLE001 — 失败也要走收尾
        traceback.print_exc()
        FAILURES.append(f"未捕获异常 {type(exc).__name__}: {exc}")
    finally:
        print("\n== 收尾：逐条停用本次新建的测试交易（无论前面成败） ==")
        for item in created:
            try:
                status, body_ = api.call(
                    "POST",
                    f"/api/v1/trade-tasks/{item['task']}/disable",
                    {"closePositions": False},
                )
            except Exception as exc:  # noqa: BLE001
                print(
                    f"  disable {item['case']}/{item['strategy']} "
                    f"task={item['task']} -> EXC {type(exc).__name__}: {exc}"
                )
                FAILURES.append(f"[{item['case']}/{item['strategy']}] 停用异常")
                continue
            print(
                f"  disable {item['case']}/{item['strategy']} task={item['task']} "
                f"status={status} taskStatus={(body_ or {}).get('status')}"
            )
            check(
                f"[{item['case']}/{item['strategy']}] 停用 200",
                status == 200,
                f"status={status}",
            )
        print("\n== 本轮新建任务最终启停状态（正式 API 只读） ==")
        for item in created:
            try:
                detail = api.get(f"/api/v1/trade-tasks/{item['task']}")
            except Exception as exc:  # noqa: BLE001
                print(
                    f"  final {item['case']}/{item['strategy']} "
                    f"task={item['task']} -> EXC {type(exc).__name__}: {exc}"
                )
                FAILURES.append(f"[{item['case']}/{item['strategy']}] 最终状态读取异常")
                continue
            print(
                f"  final {item['case']}/{item['strategy']} task={item['task']} "
                f"status={detail.get('status')} enabled={detail.get('enabled')}"
            )
            check(
                f"[{item['case']}/{item['strategy']}] 最终为 OFF/未启用",
                detail.get("status") == "OFF" and detail.get("enabled") is False,
                f"status={detail.get('status')} enabled={detail.get('enabled')}",
            )

        print("\n信号落库明细（按标的）：")
        try:
            with super_conn() as final_conn:
                for case, _, _ in CASES:
                    if case not in state:
                        print(f"  {case}: (未创建)")
                        continue
                    print(
                        f"  {case}: "
                        f"{rows_detail(final_conn, state[case]['instrument'])}"
                    )
        finally:
            conn.close()

    print("\nRESULT: " + ("FAIL" if FAILURES else "PASS"))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
