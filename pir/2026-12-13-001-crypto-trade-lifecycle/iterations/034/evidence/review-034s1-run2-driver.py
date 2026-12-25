#!/usr/bin/env python3
"""Second A-side verification run (isolated stack, formal HTTP APIs only).

Same MACD(12,26,9) cross strategy as run 1, but the signal carries an explicit
stop (5%) and target (15%) so the sized notional fits the SATELLITE layer cap.

  T3  OWN/PAPER/CRYPTO, enabled before the first golden cross.
  T4  CRYPTO/PAPER/BINANCE, enabled while flat after the first golden cross.
"""
from __future__ import annotations

import json
import os
import secrets
import string
import sys
import time
from datetime import timedelta

sys.path.insert(0, "/tmp/tradepulse-macd-review-out")
import macd_eth_paper_check as base  # noqa: E402

plc, log, safe = base.plc, base.log, base.safe
candle, ingest_swaps, task_state, show = base.candle, base.ingest_swaps, base.task_state, base.show
OUT = base.OUT
LIVE_CLOSES = [3060.0, 2940.0, 3060.0, 2940.0, 3060.0]
EXPECT = ["GOLDEN->BUY", "DEAD->SELL", "GOLDEN->BUY", "DEAD->SELL", "GOLDEN->BUY"]

STRATEGY_SOURCE = '''def on_bar(ctx):
    pts = ctx["indicator"]("__IND__")
    if not pts or len(pts) < 2:
        return None
    dif_prev = float(pts[-2]["values"]["dif"])
    dea_prev = float(pts[-2]["values"]["dea"])
    dif = float(pts[-1]["values"]["dif"])
    dea = float(pts[-1]["values"]["dea"])
    close = float(ctx["bar"]["close"])
    if dif_prev <= dea_prev and dif > dea:
        return {"side": "BUY", "strength": "0.6", "reason": "macd_golden_cross",
                "stop": round(close * 0.95, 8), "target": round(close * 1.15, 8), "dif": dif, "dea": dea}
    if dif_prev >= dea_prev and dif < dea:
        return {"side": "SELL", "strength": "0.6", "reason": "macd_dead_cross",
                "stop": round(close * 1.05, 8), "target": round(close * 0.85, 8), "dif": dif, "dea": dea}
    return None
'''


def main() -> int:
    started = base.utc_now()
    run_id = started.strftime("%Y%m%dT%H%M%SZ")
    log(f"=== run2 {run_id}: same MACD cross strategy + explicit stop 5% / target 15% ===")
    events: dict = {"runId": run_id, "strategySource": None}
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))
    base.api.register(f"pir-macd-review2-{run_id}-{suffix}@tradepulse.local", "Pir-Macd2-" + secrets.token_hex(6))
    log("[ok] registered user")

    accounts = {}
    for key, body in (
        ("own", {"category": "OWN", "assetClass": "CRYPTO", "name": "MACD review2 OWN", "cash": "10000"}),
        ("crypto", {"category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE", "name": "MACD review2 CRYPTO", "cash": "10000"}),
    ):
        status, account = safe("POST", "/api/v1/accounts", body)
        accounts[key] = account.get("publicId") if isinstance(account, dict) else None
        log(f"[{'ok' if status == 201 else 'FAIL'}] account {key}: status={status}")
    events["accounts"] = accounts

    _, template = safe("GET", "/api/v1/custom-indicators/builtins/MACD/template")
    indicator_name = template.get("suggestedName")
    status, indicator = safe("POST", "/api/v1/custom-indicators", {
        "name": indicator_name, "description": "内置 MACD 副本（评审自检 2）", "sourceText": template.get("sourceText")})
    log(f"[{'ok' if status == 201 else 'FAIL'}] custom indicator '{indicator_name}': status={status} state={indicator.get('status')}")

    source = STRATEGY_SOURCE.replace("__IND__", indicator_name)
    events["strategySource"] = source
    strategies = {}
    for key, name in (("s3", "MACD 金叉死叉 C"), ("s4", "MACD 金叉死叉 D")):
        status, strategy = safe("POST", "/api/v1/strategies", {
            "name": name, "assetClass": "CRYPTO", "dialect": "PYTHON", "sourceText": source})
        latest = (strategy.get("latestVersion") or {}) if isinstance(strategy, dict) else {}
        strategies[key] = strategy.get("publicId") if isinstance(strategy, dict) else None
        log(f"[{'ok' if status == 201 else 'FAIL'}] strategy {key}: status={status} state={strategy.get('status') if isinstance(strategy, dict) else strategy} transpile={latest.get('transpileStatus')}")

    tasks = {}
    for key, account_key, strat_key, name in (
        ("t3", "own", "s3", "MACD review2 T3 OWN"),
        ("t4", "crypto", "s4", "MACD review2 T4 CRYPTO"),
    ):
        status, task = safe("POST", plc.TASKS_PATH, {
            "accountPublicId": accounts[account_key], "strategyPublicId": strategies[strat_key],
            "instrumentId": base.INSTRUMENT, "interval": base.INTERVAL, "amount": "1000",
            "executionMode": "AUTO", "name": name})
        tasks[key] = task.get("publicId") if isinstance(task, dict) else None
        log(f"[{'ok' if status == 201 else 'FAIL'}] task {key}: status={status}")
    events["tasks"] = tasks

    def enable(key: str) -> None:
        status, body = safe("POST", f"{plc.TASKS_PATH}/{tasks[key]}/enable", {})
        log(f"[{'ok' if status == 200 else 'FAIL'}] enable {key}: status={status} body={json.dumps(body, ensure_ascii=False)[:300]}")
        events.setdefault("enables", {})[key] = {"at": plc.iso_z(base.utc_now()), "status": status}

    enable("t3")

    boundary = plc.floor_boundary(base.utc_now()) + base.BAR
    while (boundary - base.utc_now()).total_seconds() < 100:
        boundary += base.BAR
    events["B"] = plc.iso_z(boundary)
    log(f"B (open time of live bar#1) = {plc.iso_z(boundary)}")
    events["bars"] = []
    prev_close = 2940.0  # close of the last bar of run 1
    for number, close in enumerate(LIVE_CLOSES, start=1):
        open_time = boundary + base.BAR * (number - 1)
        close_time = open_time + base.BAR
        wait = (close_time + timedelta(seconds=3) - base.utc_now()).total_seconds()
        if wait > 0:
            log(f"waiting {wait:.0f}s for bar#{number} close at {plc.iso_z(close_time)} (open={prev_close:.3f} close={close:.3f})")
            time.sleep(wait)
        result = ingest_swaps([candle(open_time, prev_close, close)])[0]
        log(f"[ok] ingested bar#{number} open={plc.iso_z(open_time)} close={close:.3f} -> status={result['status']}")
        time.sleep(base.SETTLE_SEC)
        record = {"bar": number, "openTime": plc.iso_z(open_time), "close": close, "expect": EXPECT[number - 1]}
        for key in ("t3", "t4"):
            record[key] = show(f"bar#{number} {key}", task_state(tasks[key]))
        status, signals = safe("GET", f"{plc.SIGNALS_PATH}?instrumentId={base.INSTRUMENT}&interval={base.INTERVAL}&limit=50")
        items = (signals.get("items") if isinstance(signals, dict) else None) or []
        mine = [base.trim(s) for s in items if str(s.get("barTime", "")) >= plc.iso_z(open_time - timedelta(seconds=1))]
        log(f"    signals@bar#{number}: {json.dumps(mine, ensure_ascii=False)[:900]}")
        record["signals"] = mine
        events["bars"].append(record)
        if number == 1:
            enable("t4")
        prev_close = close

    time.sleep(30)
    events["final"] = {key: show(f"final {key}", task_state(tasks[key])) for key in ("t3", "t4")}
    for key, account_id in accounts.items():
        status, account = safe("GET", f"/api/v1/accounts/{account_id}")
        log(f"cash {key}: status={status} cash={account.get('cash') if isinstance(account, dict) else account}")
    with open(os.path.join(OUT, "evidence-run2.json"), "w", encoding="utf-8") as handle:
        json.dump(events, handle, ensure_ascii=False, indent=1, default=str)
    log(f"=== run2 done in {(base.utc_now() - started).total_seconds():.0f}s ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
