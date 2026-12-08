#!/usr/bin/env python
"""PAPER 全链路自检（可重复执行）：

    策略/订阅/账户 → 信号 → 计划 → AUTO 预检 → 订单 → 成交 → 持仓 → 提醒

用法：
    PG_DSN='host=127.0.0.1 port=5432 dbname=tradepulse user=tradepulse password=tradepulse' \
    python scripts/e2e/paper_chain_check.py

只读检查（不写库）；全部 PASS 时退出码为 0。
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

        # 1) 账户（PAPER）
        cur.execute("select id, public_id, name, cash from accounts where mode='PAPER' order by id limit 1")
        account = cur.fetchone()
        check("账户存在且为 PAPER", account is not None,
              f"account={account['name']} cash={account['cash']}" if account else "无 PAPER 账户")
        if not account:
            return finish()

        # 2) 订阅已绑定账户 + PAPER
        cur.execute("""
            select id, instrument_id, interval, execution_json
            from strategy_subscriptions
            where status='ACTIVE'
              and execution_json->>'accountPublicId' = %s
              and upper(coalesce(execution_json->>'mode','')) = 'PAPER'
            order by id limit 1
        """, (str(account["public_id"]),))
        sub = cur.fetchone()
        check("订阅已绑定该账户（PAPER）", sub is not None,
              f"{sub['instrument_id']} {sub['interval']}" if sub else "无绑定订阅")
        if not sub:
            return finish()

        # 3) 信号 → 计划（同一信号只建一个计划）
        cur.execute("""
            select p.id, p.status, p.execution_mode, p.signal_id, s.id as sig_id
            from position_plans p join signals s on s.id = p.signal_id
            where p.subscription_id = %s
            order by p.id desc limit 1
        """, (sub["id"],))
        plan = cur.fetchone()
        check("信号已生成计划", plan is not None and plan["status"] == "EXECUTED",
              f"plan={plan['id']} status={plan['status']} mode={plan['execution_mode']}" if plan else "无计划")

        # 4) 订单（自动执行 + 成交）
        cur.execute("""
            select id, side, quantity, price, status, mode, auto_executed
            from orders
            where account_id = %s and instrument_id = %s
            order by id desc limit 1
        """, (account["id"], sub["instrument_id"]))
        order = cur.fetchone()
        check("生成 PAPER 订单", order is not None and order["mode"] == "PAPER",
              f"order={order['id']} {order['side']} {order['quantity']} @{order['price']} status={order['status']}" if order else "无订单")
        check("订单已成交", bool(order and order["status"] == "FILLED"),
              f"status={order['status']}" if order else "-")
        check("订单由 AUTO 自动下单", bool(order and order["auto_executed"]),
              f"auto_executed={order['auto_executed'] if order else '-'}")

        # 5) 持仓
        cur.execute("select instrument_id, quantity, avg_price from positions where account_id=%s", (account["id"],))
        pos = cur.fetchone()
        check("持仓已建立", pos is not None,
              f"{pos['instrument_id']} qty={pos['quantity']} avg={pos['avg_price']}" if pos else "无持仓")

        # 6) 提醒事件
        cur.execute("select count(*) as n from alert_events")
        alerts = cur.fetchone()["n"]
        check("提醒事件已落库", alerts > 0, f"alert_events={alerts}")

    return finish()


def finish() -> int:
    ok = all(r["ok"] for r in results)
    print("\nsummary:", json.dumps({"ok": ok, "checks": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
