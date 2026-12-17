#!/usr/bin/env python3
"""R3-4 DTO 字段静态核对：解析 Java record 组件名，逐项核对脚本用到的响应字段。

只读仓库源码，不连任何服务。任一处字段在对应 DTO 中不存在即退出 1。

核对目标（脚本读取的 JSON 字段 ← Java record）：
- /api/v1/trade-tasks/{id}/fills        ← TradeTaskFillItem / TradeTaskDetailPageResponse
- /api/v1/trade-tasks/{id}/positions    ← PositionResponse
- /api/v1/trade-tasks/{id}/plans        ← TradeTaskPlanItem
- /api/v1/trade-tasks/{id}/orders       ← OrderResponse (+ SignalLink)
- /api/v1/trade-tasks/{id}              ← TradeTaskView
- /api/v1/strategy-allocations/{id}/stats ← AllocationStats
- /api/v1/strategy-subscriptions        ← SubscriptionListResponse / SubscriptionResponse / ExecutionConfigResponse
- /api/v1/signals                       ← UserSignalListResponse / UserSignalResponse
- /api/v1/accounts/{id}                 ← AccountDetailResponse
- /internal/.../candles、checkpoints     ← CryptoIngestResponse / CryptoCheckpointResponse / CryptoCheckpoint
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]
JAVA = REPO / "tradepulse-bootstrap/src/main/java"

DTO_FILES = {
    "TradeTaskFillItem": "com/tradepulse/trade/dto/response/TradeTaskFillItem.java",
    "TradeTaskPlanItem": "com/tradepulse/trade/dto/response/TradeTaskPlanItem.java",
    "TradeTaskSignalItem": "com/tradepulse/trade/dto/response/TradeTaskSignalItem.java",
    "TradeTaskDetailPageResponse": "com/tradepulse/trade/dto/response/TradeTaskDetailPageResponse.java",
    "TradeTaskView": "com/tradepulse/trade/dto/response/TradeTaskView.java",
    "OrderResponse": "com/tradepulse/paper/dto/response/OrderResponse.java",
    "PositionResponse": "com/tradepulse/paper/dto/response/PositionResponse.java",
    "AccountDetailResponse": "com/tradepulse/paper/dto/response/AccountDetailResponse.java",
    "AllocationStats": "com/tradepulse/position/dto/response/AllocationStats.java",
    "SubscriptionListResponse": "com/tradepulse/subscription/dto/response/SubscriptionListResponse.java",
    "SubscriptionResponse": "com/tradepulse/subscription/dto/response/SubscriptionResponse.java",
    "ExecutionConfigResponse": "com/tradepulse/strategy/dto/response/ExecutionConfigResponse.java",
    "UserSignalListResponse": "com/tradepulse/strategy/dto/response/UserSignalListResponse.java",
    "UserSignalResponse": "com/tradepulse/strategy/dto/response/UserSignalResponse.java",
    "CryptoIngestResponse": "com/tradepulse/marketdata/ingest/CryptoIngestResponse.java",
    "CryptoCheckpointResponse": "com/tradepulse/marketdata/ingest/CryptoCheckpointResponse.java",
    "CryptoCheckpoint": "com/tradepulse/marketdata/ingest/CryptoCheckpoint.java",
}

# 脚本（paper_lifecycle_check.py）实际读取或写入断言的字段。
EXPECTED = {
    "TradeTaskFillItem": {"orderPublicId", "quantity", "price", "fee"},
    "TradeTaskPlanItem": {"publicId", "qty", "orderPublicId", "entry", "stop", "target", "status", "executionMode", "executionNote"},
    "TradeTaskSignalItem": {"id", "side", "barTime", "instrumentId", "interval"},
    "TradeTaskDetailPageResponse": {"items", "total"},
    "TradeTaskView": {"publicId", "enabled", "status", "ordersCount", "allocationPublicId", "allocatedAmount", "fees", "createdAt"},
    "OrderResponse": {"publicId", "status", "quantity", "price", "autoExecuted", "signal", "margin", "side"},
    "PositionResponse": {"instrumentId", "quantity", "avgPrice", "side", "leverage", "margin", "allocationPublicId"},
    "AccountDetailResponse": {"publicId", "category", "mode", "venue", "cash"},
    "AllocationStats": {"publicId", "allocatedAmount", "usedAmount", "ordersCount"},
    "SubscriptionListResponse": {"items"},
    "SubscriptionResponse": {"publicId", "strategyPublicId", "instrumentId", "interval", "status", "execution", "updatedAt"},
    "ExecutionConfigResponse": {"mode", "accountPublicId", "qty", "connectionPublicId", "allocationPublicId", "maxNotional"},
    "UserSignalListResponse": {"items"},
    "UserSignalResponse": {"id", "side", "barTime", "payload"},
    "CryptoIngestResponse": {"received", "changed", "unchanged", "checkpoints"},
    "CryptoCheckpointResponse": {"items"},
    "CryptoCheckpoint": {"symbol", "instrumentId", "latestOpenTime"},
}


def record_components(source: str) -> set[str]:
    """提取最外层 record 组件名（含嵌套 record），忽略注释与泛型内部。"""
    text = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    components: set[str] = set()
    for match in re.finditer(r"record\s+\w+\s*\((.*?)\)\s*(?:implements|\{)", text, flags=re.S):
        body = match.group(1)
        depth = 0
        current = ""
        parts: list[str] = []
        for char in body:
            if char == "<":
                depth += 1
            elif char == ">":
                depth -= 1
            if char == "," and depth == 0:
                parts.append(current)
                current = ""
                continue
            current += char
        parts.append(current)
        for part in parts:
            cleaned = re.sub(r"@\w+(?:\([^)]*\))?", "", part).strip()
            if not cleaned:
                continue
            name = cleaned.split()[-1]
            if name.isidentifier():
                components.add(name)
    return components


def main() -> int:
    print("R3-4 DTO 字段静态核对")
    print(f"仓库: {REPO}")
    failures = 0
    for dto, rel in DTO_FILES.items():
        path = JAVA / rel
        if not path.exists():
            print(f"[FAIL] {dto}: 源文件不存在 {rel}")
            failures += 1
            continue
        components = record_components(path.read_text(encoding="utf-8"))
        missing = sorted(EXPECTED[dto] - components)
        status = "PASS" if not missing else "FAIL"
        if missing:
            failures += 1
        print(f"[{status}] {dto} ({len(components)} 组件) 缺失={missing or '无'}")
    # OrderResponse.SignalLink 单独核对
    order_src = (JAVA / DTO_FILES["OrderResponse"]).read_text(encoding="utf-8")
    signal_link = record_components(order_src)
    needed = {"id", "side", "barTime"}
    missing = sorted(needed - signal_link)
    print(f"[{'PASS' if not missing else 'FAIL'}] OrderResponse.SignalLink 缺失={missing or '无'}")
    failures += bool(missing)
    print(f"RESULT: {'PASS' if failures == 0 else 'FAIL'}（{len(DTO_FILES) + 1} 个 DTO 核对）")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
