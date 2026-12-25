#!/usr/bin/env python3
"""R2-2 真实链路检查：乱序 / 迟到行情经签名摄入入口 → 真实 strategy runner。

复用 scripts/e2e/paper_lifecycle_check.py 的 HTTP / 签名客户端（runpy 载入，不改动脚本）。
同一「前一根 SMA 下穿」策略（与评审复现脚本同源）绑定两个标的（两个 AUTO 任务）：

  标的 A（评审场景）：收盘 [9, 10, 11, 12, 13, 14]，投递顺序 0,1,2,4,5 再补 3
      按时重算无信号；旧实现在补 3 时沿用第 5 根留下的 previous_sma（12.67）误发 SELL。
      预期：0 条信号。
  标的 B（迟到正例）：收盘 [9, 13, 13, 13, 9, 14]，投递顺序 0,1,2,3,5 再补 4
      第 4 根 13 → 11.67 应当发出 SELL。预期：恰好 1 条 SELL，bar_time 为第 4 根。

所有行情均已收盘（最后一条在启动前一个完整 5 分钟块收盘，超过 300 秒属陈旧），
因此只写信号、不建计划、不下单。

前置：source "$E2E_RUN_DIR/env.sh"（API_BASE、TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET）。
用法：python r2_2_real_chain_late.py        退出码 0 全部通过，1 有失败。
"""

from __future__ import annotations

import os
import runpy
import secrets
import string
import sys
import time
from datetime import datetime, timedelta, timezone

REPO = os.environ.get("REPO_ROOT", "/root/workspace/projects/trade-pulse")
mod = runpy.run_path(os.path.join(REPO, "scripts/e2e/paper_lifecycle_check.py"))
ApiClient = mod["ApiClient"]
IngestClient = mod["IngestClient"]
make_candle = mod["make_candle"]
fetch_page = mod["fetch_page"]
iso_z = mod["iso_z"]
INDICATOR_SOURCE = mod["INDICATOR_SOURCE"]

BAR = timedelta(minutes=5)
SETTLE_SEC = 12.0          # ≥ 两个 5s 计划轮询周期：信号存在也不得建计划
GAP_SEC = 2.5              # 两次投递间隔：让上一根先被处理，保证后补的那根真的是「迟到」

# 与 pir/…/evidence/review-r1-ordering.py 的被测策略同源（previous_sma 为模块级状态）。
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


class Fail(Exception):
    pass


def main() -> int:
    api_base = os.environ.get("API_BASE", "http://127.0.0.1:18080")
    secret = os.environ["TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET"]
    api = ApiClient(api_base)
    ingest = IngestClient(api_base, secret)
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))
        if not ok:
            failures.append(name)

    now = datetime.now(timezone.utc)
    epoch = int(now.timestamp())
    # end = 启动时所在 5 分钟块起点；第 5 根 open = end - 5m，收盘时点恰为 end（已过）。
    end = datetime.fromtimestamp(epoch - epoch % 300, tz=timezone.utc)
    opens = [end - BAR * (6 - k) for k in range(6)]      # 第 0..5 根的 open；第 5 根 open = end - 5m
    print(f"第 5 根收盘时点 = {iso_z(end)}（当前 {iso_z(now)}，已过去 {(now - end).total_seconds():.0f}s）")

    tag = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(3))
    stamp = now.strftime("%H%M%S")
    cases = {
        "A": {"symbol": f"PIRL{tag}AUSDT", "closes": [9, 10, 11, 12, 13, 14],
              "order": [0, 1, 2, 4, 5, 3], "late": 3, "expect": []},
        "B": {"symbol": f"PIRL{tag}BUSDT", "closes": [9, 13, 13, 13, 9, 14],
              "order": [0, 1, 2, 3, 5, 4], "late": 4, "expect": [(4, "SELL")]},
    }

    email = f"pir-r2-late-{now.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3)}@tradepulse.local"
    api.register(email, "Pir-R2-late-" + secrets.token_hex(6))
    status, account = api.call("POST", "/api/v1/accounts", {
        "category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE",
        "name": f"late {stamp}", "cash": "10000"})
    check("账户创建 201", status == 201, f"status={status}")
    account_id = account["publicId"]

    indicator_name = f"late sma3 {stamp}"
    status, indicator = api.call("POST", "/api/v1/custom-indicators", {
        "name": indicator_name, "description": "三期均线（乱序检查）", "sourceText": INDICATOR_SOURCE})
    check("指标创建 201 且 ACTIVE", status == 201 and indicator.get("status") == "ACTIVE", f"status={status}")
    status, strategy = api.call("POST", "/api/v1/strategies", {
        "name": f"prev-sma {stamp}", "assetClass": "CRYPTO", "dialect": "PYTHON",
        "sourceText": STRATEGY_SOURCE.replace("__INDICATOR_NAME__", indicator_name)})
    check("策略创建 201 且 ACTIVE", status == 201 and strategy.get("status") == "ACTIVE", f"status={status}")
    print(f"对象：account={account_id} indicator={indicator.get('publicId')} strategy={strategy.get('publicId')}")

    tasks: dict[str, str] = {}
    for key, case in cases.items():
        instrument_id = f"BINANCE:SPOT:{case['symbol']}"
        # 先投第 0 根：新标的需由行情摄入创建，之后才能建交易
        status, payload = ingest.candles([make_candle(case["symbol"], opens[0], case["closes"][0])])
        check(f"[{key}] 第 0 根写入", status == 200 and int(payload.get("changed", -1)) == 1, str(payload)[:120])
        status, task = api.call("POST", "/api/v1/trade-tasks", {
            "accountPublicId": account_id, "strategyPublicId": strategy["publicId"],
            "instrumentId": instrument_id, "interval": "5m", "amount": "1000",
            "executionMode": "AUTO", "name": f"late {key} {stamp}"})
        check(f"[{key}] 交易创建 201 且 OFF", status == 201 and task.get("status") == "OFF", f"status={status}")
        status, body = api.call("POST", f"/api/v1/trade-tasks/{task['publicId']}/enable", {})
        check(f"[{key}] 开启 200 且 RUNNING", status == 200 and body.get("ok") is True
              and (body.get("task") or {}).get("status") == "RUNNING", f"status={status}")
        tasks[key] = task["publicId"]

    def signals(key: str) -> list[dict]:
        return fetch_page(api, tasks[key], "signals").get("items") or []

    def run_case(key: str) -> None:
        case = cases[key]
        for index in case["order"]:
            if index == 0:
                # 第 0 根在建标的前置投递时已写入，这里跳过（重复投递只会返回 changed=0）
                print(f"  [{key}] 第 0 根已在建标的前置投递写入，跳过")
                continue
            if index == case["late"]:
                time.sleep(SETTLE_SEC)      # 确认此前的 bar 都已处理完，再补迟到 bar
                print(f"  [{key}] 补第 {index} 根之前已有信号 {len(signals(key))} 条")
            status, payload = ingest.candles([make_candle(case["symbol"], opens[index], case["closes"][index])])
            if status != 200 or int(payload.get("changed", -1)) != 1:
                raise Fail(f"[{key}] 投递第 {index} 根失败：status={status} {payload}")
            print(f"  [{key}] 已投递第 {index} 根 open={iso_z(opens[index])} close={case['closes'][index]}")
            time.sleep(GAP_SEC)
        time.sleep(SETTLE_SEC)
        items = signals(key)
        got = sorted((idx, item.get("side")) for idx in range(6) for item in items
                     if mod["same_instant"](item.get("barTime"), opens[idx]))
        check(f"[{key}] 投递顺序 {case['order']} 后的信号集合等于按时重算 {case['expect']}",
              got == sorted(case["expect"]), f"got={got} 信号总数={len(items)}")
        case["items"] = items

    for key in ("A", "B"):
        print(f"== 标的 {key}：收盘 {cases[key]['closes']}，投递顺序 {cases[key]['order']} ==")
        run_case(key)

    for key in ("A", "B"):
        counts = {tab: int(fetch_page(api, tasks[key], tab).get("total") or 0)
                  for tab in ("plans", "orders", "fills", "positions", "shadow-orders")}
        check(f"[{key}] 陈旧行情只写信号：计划/订单/成交/持仓/影子均为 0",
              all(value == 0 for value in counts.values()), str(counts))

    print("\n信号明细：")
    for key in ("A", "B"):
        for item in cases[key]["items"]:
            print(f"  [{key}] barTime={item.get('barTime')} side={item.get('side')} payload={item.get('payload')}")
    print(f"\n任务：A={tasks['A']} B={tasks['B']} 策略={strategy.get('publicId')}")
    print("RESULT: " + ("FAIL" if failures else "PASS"))
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Fail, mod["RunFailure"]) as exc:
        print(f"[ABORT] {exc}")
        sys.exit(1)
