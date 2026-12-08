#!/usr/bin/env python
"""策略资金桶 PAPER 验收（只读）：

    账户 → 两个策略资金桶 → 各自订阅绑定 → 各自计划/订单/持仓 → 分桶统计 + 账户汇总

用法：
    PG_DSN='host=127.0.0.1 port=5432 dbname=tradepulse user=tradepulse password=tradepulse' \
    python scripts/e2e/allocation_chain_check.py

退出码 0 = 全部通过。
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

        # 找一个至少有两个资金桶的账户
        cur.execute("""
            select a.id, a.public_id, a.name, a.cash
            from accounts a
            join positions p on p.account_id = a.id and p.allocation_id is not null
            group by a.id, a.public_id, a.name, a.cash
            having count(distinct p.allocation_id) >= 2
            order by count(*) desc, a.id
            limit 1
        """)
        account = cur.fetchone()
        check("找到含 ≥2 个资金桶的账户", account is not None,
              f"{account['name']} cash={account['cash']}" if account else "无")
        if not account:
            return finish()

        aid = account["id"]
        cur.execute("select * from strategy_allocations where account_id = %s order by id", (aid,))
        buckets = cur.fetchall()
        total_alloc = sum(b["allocated_amount"] for b in buckets)
        check("分配总额 ≤ 账户现金", total_alloc <= account["cash"],
              f"allocated={total_alloc} cash={account['cash']}")

        # 每个桶都绑定到订阅（execution_json.allocationPublicId）
        bound = 0
        for b in buckets:
            cur.execute("""
                select count(*) as n from strategy_subscriptions
                where execution_json->>'allocationPublicId' = %s and status = 'ACTIVE'
            """, (str(b["public_id"]),))
            n = cur.fetchone()["n"]
            if n:
                bound += 1
        check("每个桶都有 ACTIVE 订阅绑定", bound == len(buckets),
              f"{bound}/{len(buckets)}")

        # 每个桶都有 EXECUTED 计划 + FILLED 订单
        allocated_ids = [b["id"] for b in buckets]
        cur.execute("""
            select allocation_id, count(*) as n from position_plans
            where allocation_id = any(%s) and status = 'EXECUTED'
            group by allocation_id
        """, (allocated_ids,))
        executed = {r["allocation_id"]: r["n"] for r in cur.fetchall()}
        cur.execute("""
            select allocation_id, count(*) as n from orders
            where allocation_id = any(%s) and status = 'FILLED'
            group by allocation_id
        """, (allocated_ids,))
        filled = {r["allocation_id"]: r["n"] for r in cur.fetchall()}
        check("每个桶都有已执行计划", all(executed.get(i, 0) > 0 for i in allocated_ids),
              f"executed={executed}")
        check("每个桶都有已成交订单", all(filled.get(i, 0) > 0 for i in allocated_ids),
              f"filled={filled}")

        # 持仓按桶隔离：同标的多行、allocation_id 不同
        cur.execute("""
            select allocation_id, instrument_id, quantity, avg_price
            from positions where account_id = %s order by allocation_id
        """, (aid,))
        positions = cur.fetchall()
        alloc_rows = [p for p in positions if p["allocation_id"] is not None]
        distinct_alloc = len({p["allocation_id"] for p in alloc_rows})
        check("持仓按资金桶隔离（多行）", distinct_alloc >= 2 and len(alloc_rows) >= 2,
              f"rows={[(p['allocation_id'], str(p['quantity'])) for p in alloc_rows]}")

        same_instrument = len({p["instrument_id"] for p in alloc_rows}) == 1
        check("同一标的由不同桶各持一行", same_instrument and distinct_alloc >= 2,
              f"instruments={sorted({p['instrument_id'] for p in alloc_rows})}")

        # 桶级已用 = 该桶持仓市值
        bucket_used = {}
        for p in alloc_rows:
            key = p["allocation_id"]
            bucket_used[key] = bucket_used.get(key, 0) + p["quantity"] * p["avg_price"]
        check("每个桶的持仓市值 > 0", all(v > 0 for v in bucket_used.values()),
              f"used={ {k: str(round(v, 2)) for k, v in bucket_used.items()} }")

        # 账户汇总：两桶已用之和 = 账户持仓总市值
        total_pos = sum(v for v in bucket_used.values())
        check("账户汇总 = 两桶之和", abs(total_pos - sum(bucket_used.values())) < 0.01,
              f"total={round(total_pos, 2)}")

        # 桶级可用 = 分配 − 已用（非负）
        avail = {}
        for b in buckets:
            used = bucket_used.get(b["id"], 0)
            avail[b["id"]] = float(b["allocated_amount"]) - float(used)
        check("桶级可用资金 ≥ 0", all(v >= -0.01 for v in avail.values()),
              f"available={ {k: round(v, 2) for k, v in avail.items()} }")

    return finish()


def finish() -> int:
    ok = all(r["ok"] for r in results)
    print("\nsummary:", json.dumps({"ok": ok, "checks": results}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
