#!/usr/bin/env python
"""交易管理全链路自检（只读，可重复执行）：

    开启中的交易 → 订阅执行配置 → 资金桶 → 执行模式 → 信号 → 计划 → 订单归因

用法（PG_DSN 环境变量指定目标库；不要指向本机在线库，只对测试/预发库执行）：

    PG_DSN='host=<host> port=5432 dbname=<db> user=<user> password=<password>' \
    python scripts/e2e/trade_chain_check.py

只读检查（不写库）；全部 PASS 时退出码为 0；库里没有开启中的交易时提示并以 0 退出。
"""
from __future__ import annotations

import json
import os
import sys

import psycopg
from psycopg.rows import dict_row

DSN = os.environ.get(
    "PG_DSN",
    "host=127.0.0.1 port=5432 dbname=tradepulse user=tradepulse password=tradepulse",
)

results: list[dict] = []


def check(name: str, ok: bool, detail: str) -> None:
    results.append({"name": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def main() -> int:
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        cur = conn.cursor()

        # 0) 任取一个开启中的交易
        cur.execute("""
            select t.id, t.public_id, t.name, t.instrument_id, t.bar_interval,
                   t.amount, t.execution_mode, t.account_id, t.strategy_id,
                   t.subscription_id, t.allocation_id, t.suspended_reason, t.created_at
            from trade_tasks t
            where t.enabled = true and t.archived = false
            order by t.id desc
            limit 1
        """)
        task = cur.fetchone()
        if not task:
            print("[INFO] 库中没有开启中的交易（trade_tasks.enabled = true），跳过链路检查")
            return finish()
        check(
            "存在开启中的交易",
            True,
            f"trade={task['name']} {task['instrument_id']} @{task['bar_interval']} "
            f"amount={task['amount']} mode={task['execution_mode']}",
        )

        # 1) 订阅 ACTIVE 且 execution_json 绑定该账户
        cur.execute("""
            select s.id, s.instrument_id, s.interval, s.status,
                   s.execution_json->>'mode'            as exec_mode,
                   s.execution_json->>'accountPublicId' as exec_account,
                   s.execution_json->>'allocationPublicId' as exec_allocation
            from strategy_subscriptions s
            where s.id = %s
        """, (task["subscription_id"],))
        sub = cur.fetchone()
        cur.execute("select public_id from accounts where id = %s", (task["account_id"],))
        account_row = cur.fetchone()
        account_public_id = account_row["public_id"] if account_row else None
        check(
            "订阅 ACTIVE 且 execution_json 绑定该账户",
            bool(
                sub
                and sub["status"] == "ACTIVE"
                and sub["exec_account"] == str(account_public_id)
                and sub["exec_mode"] in ("PAPER", "LIVE")
            ),
            f"subscription={sub['id']} status={sub['status']} mode={sub['exec_mode']} "
            f"account={sub['exec_account']}" if sub else "订阅不存在",
        )
        if not sub:
            return finish()

        # 2) 对应资金桶存在
        cur.execute("""
            select id, public_id, account_id, strategy_id, allocated_amount, status
            from strategy_allocations
            where id = %s
        """, (task["allocation_id"],))
        allocation = cur.fetchone()
        check(
            "资金桶存在且归属同账户",
            bool(
                allocation
                and allocation["account_id"] == task["account_id"]
                and allocation["strategy_id"] == task["strategy_id"]
            ),
            f"allocation={allocation['id']} amount={allocation['allocated_amount']} "
            f"status={allocation['status']}" if allocation else "交易未绑定资金桶",
        )

        # 3) 执行模式：AUTO 交易 → AUTO / AUTO_LIMITED；MANUAL 交易 → MANUAL
        cur.execute("""
            select mode, max_notional_per_order, max_auto_orders_per_day, acknowledged_risk
            from execution_modes
            where account_id = %s and strategy_id = %s and instrument_id = %s
        """, (task["account_id"], task["strategy_id"], task["instrument_id"]))
        mode = cur.fetchone()
        expected_auto = task["execution_mode"] == "AUTO"
        # 人工确认的交易在精确作用域没有行时沿用系统默认（人工），同样算一致；
        # 存量导入的交易就是这种情况：导入只读取执行模式，不写行
        mode_ok = (
            expected_auto and bool(mode)
            and mode["mode"] in ("AUTO", "AUTO_LIMITED") and mode["acknowledged_risk"]
        ) or (
            not expected_auto and (mode is None or mode["mode"] == "MANUAL")
        )
        check(
            "执行模式与交易执行方式一致",
            mode_ok,
            f"mode={mode['mode'] if mode else '无行（沿用默认）'} "
            f"expected={'AUTO/AUTO_LIMITED' if expected_auto else 'MANUAL'}",
        )

        # 4) 信号窗口只看「交易创建之后」产生的信号：存量导入的交易，部署前产生的信号
        #    对应计划没有 trade_task_id（甚至没有计划）；窗口内没有信号 → 跳过并提示
        cur.execute("""
            select count(*) as n
            from signals
            where subscription_id = %s
              and created_at >= %s
        """, (task["subscription_id"], task["created_at"]))
        signal_count = cur.fetchone()["n"]
        if signal_count == 0:
            check("交易创建后暂无新信号（跳过计划 / 订单归因检查）", True, "signals_since_creation=0")
            return finish()

        # 窗口内有信号：实盘账户走影子运行（不建计划）→ 检查影子订单；
        # 模拟账户 → 计划或 PLAN_REJECTED 影子二者有其一即 PASS
        cur.execute("select mode from accounts where id = %s", (task["account_id"],))
        account_mode = cur.fetchone()["mode"]
        cur.execute("""
            select count(*) as n
            from position_plans
            where trade_task_id = %s
        """, (task["id"],))
        plan_count = cur.fetchone()["n"]
        cur.execute("""
            select count(*) as n
            from shadow_orders
            where trade_task_id = %s and reason = 'PLAN_REJECTED'
        """, (task["id"],))
        plan_rejected_shadow_count = cur.fetchone()["n"]
        if account_mode == "LIVE":
            cur.execute("""
                select count(*) as n
                from shadow_orders
                where trade_task_id = %s
            """, (task["id"],))
            shadow_count = cur.fetchone()["n"]
            check(
                "实盘交易影子运行已记影子订单",
                shadow_count > 0,
                f"mode=LIVE signals={signal_count} shadows_with_trade_task_id={shadow_count}",
            )
        else:
            check(
                "模拟交易信号已生成计划或 PLAN_REJECTED 影子",
                plan_count > 0 or plan_rejected_shadow_count > 0,
                f"mode={account_mode} signals={signal_count} plans_with_trade_task_id={plan_count} "
                f"plan_rejected_shadows={plan_rejected_shadow_count}",
            )

        # 5) 若有计划执行（EXECUTED），则存在带 trade_task_id 的订单
        cur.execute("""
            select count(*) as n
            from position_plans
            where trade_task_id = %s and status = 'EXECUTED'
        """, (task["id"],))
        executed_plans = cur.fetchone()["n"]
        if executed_plans == 0:
            check("暂无 EXECUTED 计划（跳过订单归因检查）", True, f"executed_plans=0")
            return finish()

        cur.execute("""
            select count(*) as n
            from orders
            where trade_task_id = %s
        """, (task["id"],))
        orders_with_ref = cur.fetchone()["n"]
        check(
            "已执行计划产生带 trade_task_id 的订单",
            orders_with_ref > 0,
            f"executed_plans={executed_plans} orders_with_trade_task_id={orders_with_ref}",
        )

    return finish()


def finish() -> int:
    ok = all(r["ok"] for r in results)
    print("\nsummary:", json.dumps({"ok": ok, "checks": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
