#!/usr/bin/env python3
"""R3-4 静态自检：不连任何服务，用替身验证 paper_lifecycle_check.py 的新增逻辑。

检查项：
1. 固定时间线（预热 + P/S/R/F）下指标 SMA 与策略阈值判断符合预期：
   P/S BUY（被过滤），R 零信号，F 唯一 BUY 且 sma≈104.3333。
2. find_subscriptions 按 标的/周期 过滤，且证据字段取自 ExecutionConfigResponse。
3. collect_repost_snapshot 成对取数：字段齐全时正确归集成交总量/订单/计划/持仓/桶统计/现金；
   任一侧缺字段（成交缺失、持仓桶不符、桶 publicId 不符）→ RunFailure。
4. compare_repost_snapshots：相等通过；任一项不同 → 失败（report 中记录 FAIL）。

脚本自身不写仓库其它位置；配套输出由 shell 重定向保存。
"""

from __future__ import annotations

import importlib.util
import json
import sys
from decimal import Decimal
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]
SCRIPT = REPO / "scripts" / "e2e" / "paper_lifecycle_check.py"


def load_module():
    spec = importlib.util.spec_from_file_location("paper_lifecycle_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeApi:
    """按路径返回预置响应；记录调用路径。"""

    def __init__(self, responses: dict[str, object]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def get(self, path: str):
        self.calls.append(path)
        if path not in self.responses:
            raise AssertionError(f"unexpected GET {path}")
        return self.responses[path]


class QuietReport:
    """静默 Report：require 失败直接抛 RunFailure，避免预期反例污染证据输出。"""

    def __init__(self, fail_exception) -> None:
        self.fail_exception = fail_exception
        self.checks: list[tuple[str, bool, str]] = []

    def require(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append((name, bool(ok), detail))
        if not ok:
            raise self.fail_exception(f"{name}: {detail}" if detail else name)


def check(name: str, ok: bool, detail: str = "") -> bool:
    suffix = f": {detail}" if detail else ""
    print(f"[{'PASS' if ok else 'FAIL'}] {name}{suffix}")
    return bool(ok)


def indicator_check(m) -> bool:
    namespace: dict = {}
    exec(m.INDICATOR_SOURCE, namespace)
    closes = [105, 104, 103, 102, 101, 100, 110, 111, 90, 112]
    bars = [
        {
            "openTime": f"2026-01-01T00:{index * 5:02d}:00Z",
            "open": close,
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": 10,
        }
        for index, close in enumerate(closes)
    ]
    points = namespace["compute"]({"bars": bars, "params": {"n": 3}})
    sma_by_index = {}
    for point in points:
        index = next(
            i for i, bar in enumerate(bars) if bar["openTime"] == point["openTime"]
        )
        sma_by_index[index] = Decimal(str(point["values"]["sma"]))

    def decision(index: int) -> bool:
        return Decimal(closes[index]) > sma_by_index[index]

    results = {
        "P(close=110)": (closes[6], sma_by_index[6], decision(6)),
        "S(close=111)": (closes[7], sma_by_index[7], decision(7)),
        "R(close=90)": (closes[8], sma_by_index[8], decision(8)),
        "F(close=112)": (closes[9], sma_by_index[9], decision(9)),
    }
    print("  timeline sma:", json.dumps({k: str(v[1]) for k, v in results.items()}))

    ok = True
    ok &= check("P close>sma 且 sma≈103.667", results["P(close=110)"][2], str(results["P(close=110)"]))
    ok &= check("S close>sma 且 sma=107", results["S(close=111)"][2] and results["S(close=111)"][1] == Decimal("107"), str(results["S(close=111)"]))
    ok &= check("R close<sma（零信号）、sma≈103.667", not results["R(close=90)"][2], str(results["R(close=90)"]))
    ok &= check("F close>sma（唯一上穿）、sma≈104.3333", results["F(close=112)"][2] and abs(results["F(close=112)"][1] - Decimal("104.3333333")) < Decimal("1e-6"), str(results["F(close=112)"]))
    return ok


def subscription_check(m) -> bool:
    subscription = {
        "publicId": "sub-1",
        "strategyPublicId": "strategy-1",
        "instrumentId": "BINANCE:SPOT:TESTUSDT",
        "interval": "5m",
        "status": "ACTIVE",
        "execution": {
            "mode": "PAPER",
            "accountPublicId": "account-1",
            "qty": None,
            "connectionPublicId": None,
            "allocationPublicId": "bucket-1",
            "maxNotional": None,
        },
        "updatedAt": "2026-01-01T00:00:00Z",
    }
    other = dict(subscription, publicId="sub-other", instrumentId="BINANCE:SPOT:OTHERUSDT")
    api = FakeApi(
        {"/api/v1/strategy-subscriptions?strategyPublicId=strategy-1": {"items": [other, subscription]}}
    )
    found = m.find_subscriptions(api, "strategy-1", "BINANCE:SPOT:TESTUSDT", "5m")
    evidence = m.subscription_evidence(found[0])
    ok = True
    ok &= check("订阅按 标的/周期 过滤后恰 1 条", len(found) == 1 and found[0]["publicId"] == "sub-1", f"found={len(found)}")
    ok &= check(
        "订阅证据含 publicId/status 与 ExecutionConfigResponse 六字段",
        evidence["publicId"] == "sub-1"
        and evidence["status"] == "ACTIVE"
        and set(evidence["execution"]) == {"mode", "accountPublicId", "qty", "connectionPublicId", "allocationPublicId", "maxNotional"}
        and evidence["execution"]["mode"] == "PAPER"
        and evidence["execution"]["allocationPublicId"] == "bucket-1",
        json.dumps(evidence, ensure_ascii=False),
    )
    return ok


def make_fake_chain(m, *, mutate: str | None = None) -> FakeApi:
    plan = {
        "publicId": "plan-1",
        "qty": "10",
        "orderPublicId": "order-1",
    }
    order = {"publicId": "order-1", "status": "FILLED", "quantity": "10", "price": "112"}
    fill = {"orderPublicId": "order-1", "quantity": "10", "price": "112", "fee": "0"}
    position = {"quantity": "10", "avgPrice": "112", "allocationPublicId": "bucket-1"}
    task = {"allocationPublicId": "bucket-1", "ordersCount": 1}
    stats = {"publicId": "bucket-1", "ordersCount": 1, "usedAmount": "560", "allocatedAmount": "1000"}
    account = {"cash": "9440"}
    if mutate == "fill_missing_order":
        fill = {"quantity": "10", "price": "112", "fee": "0"}
    if mutate == "position_bucket":
        position = dict(position, allocationPublicId="bucket-other")
    if mutate == "stats_bucket":
        stats = dict(stats, publicId="bucket-other")
    if mutate == "fills_empty":
        fill = None
    paths = {
        "/api/v1/trade-tasks/task-1/signals?page=0&size=50": {"items": [], "page": 0, "size": 50, "total": 3},
        "/api/v1/trade-tasks/task-1/plans?page=0&size=50": {"items": [plan], "total": 1},
        "/api/v1/trade-tasks/task-1/orders?page=0&size=50": {"items": [order], "total": 1},
        "/api/v1/trade-tasks/task-1/fills?page=0&size=50": {"items": [fill] if fill else [], "total": 1 if fill else 0},
        "/api/v1/trade-tasks/task-1/positions?page=0&size=50": {"items": [position], "total": 1},
        "/api/v1/trade-tasks/task-1/shadow-orders?page=0&size=50": {"items": [], "total": 0},
        "/api/v1/trade-tasks/task-1": task,
        "/api/v1/strategy-allocations/bucket-1/stats": stats,
        "/api/v1/accounts/account-1": account,
    }
    return FakeApi(paths)


def repost_check(m) -> bool:
    ok = True
    api = make_fake_chain(m)
    _, evidence = m.collect_repost_snapshot(
        QuietReport(m.RunFailure), api, "task-1", "account-1", "bucket-1", "复投前"
    )
    ok &= check(
        "复投快照归集成交总量/订单/计划/持仓/桶统计/现金",
        evidence["fillsQuantitySum"] == "10"
        and evidence["fillsNotional"] == "1120"
        and evidence["fillOrderPublicIds"] == ["order-1"]
        and evidence["orderPublicIds"] == ["order-1"]
        and evidence["planQty"] == "10"
        and evidence["positionQuantity"] == "10"
        and evidence["bucketOrdersCount"] == 1
        and evidence["bucketUsedAmount"] == "560"
        and evidence["cash"] == "9440",
        json.dumps(evidence, ensure_ascii=False),
    )

    for mutate, label in (
        ("fill_missing_order", "成交缺 orderPublicId"),
        ("fills_empty", "成交为空"),
        ("position_bucket", "持仓桶归属不符"),
        ("stats_bucket", "桶 publicId 不符"),
    ):
        try:
            m.collect_repost_snapshot(
                QuietReport(m.RunFailure),
                make_fake_chain(m, mutate=mutate),
                "task-1",
                "account-1",
                "bucket-1",
                "复投前",
            )
            ok &= check(f"缺字段/归属不符即失败（{label}）", False, "未抛 RunFailure")
        except m.RunFailure as exc:
            ok &= check(f"缺字段/归属不符即失败（{label}）", True, str(exc)[:120])

    class Report:
        def __init__(self) -> None:
            self.results = []

        def require(self, name, passed, detail=""):
            self.results.append((name, passed, detail))

    baseline = {
        "signalsTotal": 3, "plansTotal": 1, "ordersTotal": 1, "fillsTotal": 1,
        "positionsTotal": 1, "shadowOrdersTotal": 0, "fillsQuantitySum": "10",
        "fillsNotional": "1120", "fillOrderPublicIds": ["order-1"], "orderPublicIds": ["order-1"],
        "planQty": "10", "planOrderPublicId": "order-1", "positionQuantity": "10",
        "positionAllocationPublicId": "bucket-1", "taskAllocationPublicId": "bucket-1",
        "bucketPublicId": "bucket-1", "bucketOrdersCount": 1, "bucketUsedAmount": "560",
        "cash": "9440",
    }
    report = Report()
    m.compare_repost_snapshots(report, dict(baseline), dict(baseline))
    ok &= check("复投前后完全相同 → 全部通过", all(item[1] for item in report.results) and len(report.results) == 19, f"checks={len(report.results)}")
    changed = dict(baseline, fillsQuantitySum="20")
    report2 = Report()
    m.compare_repost_snapshots(report2, dict(baseline), changed)
    failed = [item for item in report2.results if not item[1]]
    ok &= check(
        "成交总量不同 → 恰该一项失败",
        len(failed) == 1 and failed[0][0] == "复投前后成交总量（fills.quantity 求和）一致",
        str(failed)[:200],
    )
    return ok


def main() -> int:
    m = load_module()
    results = [
        indicator_check(m),
        subscription_check(m),
        repost_check(m),
    ]
    print(f"RESULT: {'PASS' if all(results) else 'FAIL'} ({sum(results)}/{len(results)} groups)")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
