#!/usr/bin/env python3
"""A-side independent verification on an isolated stack, formal HTTP APIs only.

Scenario: MACD(12,26,9) golden-cross BUY / dead-cross SELL strategy on
BINANCE:SWAP:ETH-USDT 5m with two PAPER account kinds in AUTO mode.

  T1  OWN/PAPER/CRYPTO account (the kind the user already has), enabled before
      the first golden cross -> exercises  golden open-long, dead close-long,
      and the per-subscription daily plan cap on later crosses.
  T2  CRYPTO/PAPER/BINANCE account, enabled while flat after the first golden
      cross -> exercises  dead cross while flat, then buy while short.

The script records observations (it never aborts on an unexpected value) and
writes evidence.json next to run.log. Reuses the HTTP/ingest helpers of
scripts/e2e/paper_lifecycle_check.py; no DB access, no hand-written signals.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import string
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/root/workspace/projects/trade-pulse/scripts/e2e")
import paper_lifecycle_check as plc  # noqa: E402

OUT = os.environ.get("OUT_DIR", "/tmp/tradepulse-macd-review-out")
API_BASE = os.environ["API_BASE"]
SECRET = os.environ["TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET"]
JAVA_LOG = os.environ.get("JAVA_LOG_PATH", "")
INSTRUMENT, SYMBOL, INTERVAL = "BINANCE:SWAP:ETH-USDT", "ETHUSDT", "5m"
BAR = timedelta(minutes=5)
ZIGZAG = [3060.0, 2940.0, 3060.0, 2940.0, 3060.0, 2940.0]
EXPECT = ["GOLDEN->BUY", "DEAD->SELL", "GOLDEN->BUY", "DEAD->SELL", "GOLDEN->BUY", "DEAD->SELL"]
TOP, BASE, WARMUP_BARS, WICK = 3060.0, 3000.0, 319, 25.0
SETTLE_SEC = 45.0
TABS = ("signals", "plans", "orders", "fills", "positions", "shadow-orders", "logs")
KEEP = (
    "publicId", "id", "side", "direction", "positionEffect", "effect", "status", "state", "quantity",
    "price", "avgPrice", "entryPrice", "stop", "target", "barTime", "reason", "closeReason", "detail",
    "executionNote", "autoAttemptedAt", "autoExecuted", "source", "instrumentId", "strength", "fee",
    "realizedPnl", "message", "action", "createdAt", "ownedByTask", "ownership", "allocatedAmount",
    "notional", "leverage", "origin", "signalId", "planId", "orderId", "symbol",
)

_log = open(os.path.join(OUT, "run.log"), "a", encoding="utf-8")
EVENTS: list[dict] = {}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def log(message: str) -> None:
    line = f"[{utc_now().strftime('%H:%M:%S')}Z] {message}"
    print(line, flush=True)
    _log.write(line + "\n")
    _log.flush()


api = plc.ApiClient(API_BASE)
ingest = plc.IngestClient(API_BASE, SECRET)


def safe(method: str, path: str, payload=None) -> tuple[int, object]:
    try:
        return api.call(method, path, payload)
    except Exception as exc:  # noqa: BLE001 - record and continue
        status = getattr(exc, "status", None)
        body = getattr(exc, "body", None) or str(exc)
        return (status if isinstance(status, int) else -1), {"error": str(body)[:600]}


def fmt(value: float) -> str:
    return f"{value:.8f}"


def candle(open_time: datetime, open_px: float, close_px: float) -> dict:
    high = max(open_px, close_px) + WICK
    low = min(open_px, close_px) - WICK
    return {
        "symbol": SYMBOL, "interval": INTERVAL, "openTime": plc.iso_z(open_time),
        "open": fmt(open_px), "high": fmt(high), "low": fmt(low), "close": fmt(close_px),
        "volume": "100", "transport": "REST",
    }


def ingest_swaps(candles: list[dict]) -> list[dict]:
    results = []
    for start in range(0, len(candles), 200):
        chunk = candles[start:start + 200]
        try:
            status, payload = ingest._post(
                plc.CANDLES_PATH, {"venue": "BINANCE", "productType": "SWAP", "candles": chunk})
        except Exception as exc:  # noqa: BLE001
            status, payload = -1, {"error": str(exc)[:600]}
        results.append({"status": status, "payload": payload, "sent": len(chunk)})
    return results


def trim(item: object) -> dict:
    if not isinstance(item, dict):
        return {"raw": str(item)[:200]}
    out = {key: item.get(key) for key in KEEP if item.get(key) not in (None, "", [])}
    payload = item.get("payload")
    if isinstance(payload, dict):
        out["payload"] = {k: payload.get(k) for k in ("reason", "dif", "dea", "stop", "target") if k in payload}
    return out


def task_state(task_id: str) -> dict:
    state = {"task": safe("GET", f"{plc.TASKS_PATH}/{task_id}")[1]}
    for tab in TABS:
        state[tab] = safe("GET", f"{plc.TASKS_PATH}/{task_id}/{tab}?page=0&size=50")[1]
    return state


def brief(state: dict) -> dict:
    task = state.get("task") if isinstance(state.get("task"), dict) else {}
    out = {"task": {k: task.get(k) for k in ("status", "enabled", "ordersCount", "suspendedReason")}}
    for tab in TABS:
        page = state.get(tab)
        if not isinstance(page, dict):
            out[tab] = {"error": str(page)[:200]}
            continue
        items = page.get("items") if isinstance(page.get("items"), list) else page.get("content")
        out[tab] = {"total": page.get("total"), "items": [trim(i) for i in (items or [])[-8:]]}
    return out


def show(label: str, state: dict) -> dict:
    summary = brief(state)
    log(f"  {label}: task={json.dumps(summary['task'], ensure_ascii=False)}")
    for tab in TABS:
        info = summary[tab]
        items = info.get("items") if isinstance(info, dict) else None
        if items is None:
            log(f"    {tab}: {info}")
            continue
        for item in items:
            log(f"    {tab}: {json.dumps(item, ensure_ascii=False)}")
    return summary


def main() -> int:
    started = utc_now()
    run_id = started.strftime("%Y%m%dT%H%M%SZ")
    log(f"=== MACD golden/dead cross x ETH-USDT-SWAP x PAPER run {run_id} ===")
    log(f"api={API_BASE} jar_pid_log={JAVA_LOG}")

    status, payload = ingest._post(
        plc.CHECKPOINTS_PATH, {"venue": "BINANCE", "productType": "SWAP", "symbols": [SYMBOL]})
    log(f"signature self-check (SWAP checkpoints): status={status} body={json.dumps(payload, ensure_ascii=False)[:300]}")
    EVENTS["signatureCheck"] = {"status": status, "payload": payload}

    boundary = plc.floor_boundary(started) + BAR
    while (boundary - utc_now()).total_seconds() < 150:
        boundary += BAR
    EVENTS["B"] = plc.iso_z(boundary)
    log(f"B (open time of live bar#1) = {plc.iso_z(boundary)}")

    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))
    email = f"pir-macd-review-{run_id}-{suffix}@tradepulse.local"
    status, _ = api.register(email, "Pir-Macd-" + secrets.token_hex(6))
    log(f"[ok] registered user {email}")
    EVENTS["email"] = email

    accounts = {}
    for key, body in (
        ("t1_own_paper_crypto", {"category": "OWN", "assetClass": "CRYPTO", "name": "MACD review OWN", "cash": "10000"}),
        ("t2_crypto_paper_binance", {"category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE",
                                     "name": "MACD review CRYPTO", "cash": "10000"}),
    ):
        status, account = safe("POST", "/api/v1/accounts", body)
        accounts[key] = account.get("publicId") if isinstance(account, dict) else None
        log(f"[{'ok' if status == 201 else 'FAIL'}] account {key}: status={status} "
            f"{json.dumps({k: account.get(k) for k in ('category', 'mode', 'assetClass', 'venue', 'cash', 'error')} if isinstance(account, dict) else account, ensure_ascii=False)}")
    EVENTS["accounts"] = accounts

    status, template = safe("GET", "/api/v1/custom-indicators/builtins/MACD/template")
    source_text = template.get("sourceText") if isinstance(template, dict) else None
    indicator_name = (template.get("suggestedName") if isinstance(template, dict) else None) or "MACD 副本"
    defaults = re.findall(r'"key": "(\w+)", "type": "int", "default": (\d+)', source_text or "")
    log(f"[{'ok' if status == 200 else 'FAIL'}] built-in MACD template: status={status} suggestedName={indicator_name} "
        f"defaults_in_source={defaults}")
    status, indicator = safe("POST", "/api/v1/custom-indicators",
                             {"name": indicator_name, "description": "内置 MACD 副本（评审自检）", "sourceText": source_text})
    log(f"[{'ok' if status == 201 else 'FAIL'}] custom indicator '{indicator_name}': status={status} "
        f"{json.dumps({k: indicator.get(k) for k in ('status', 'warmup', 'overlay', 'lastError', 'error')} if isinstance(indicator, dict) else indicator, ensure_ascii=False)}")
    EVENTS["indicator"] = {"name": indicator_name, "publicId": indicator.get("publicId") if isinstance(indicator, dict) else None,
                           "status": indicator.get("status") if isinstance(indicator, dict) else None,
                           "sourceSha256": hashlib.sha256((source_text or "").encode()).hexdigest()}

    strategy_source = STRATEGY_SOURCE.replace("__IND__", indicator_name)
    strategies = {}
    for key, name in (("s1", "MACD 金叉买 死叉卖 A"), ("s2", "MACD 金叉买 死叉卖 B")):
        status, strategy = safe("POST", "/api/v1/strategies",
                                {"name": name, "assetClass": "CRYPTO", "dialect": "PYTHON", "sourceText": strategy_source})
        latest = strategy.get("latestVersion") or {} if isinstance(strategy, dict) else {}
        strategies[key] = strategy.get("publicId") if isinstance(strategy, dict) else None
        log(f"[{'ok' if status == 201 else 'FAIL'}] strategy {key} '{name}': status={status} "
            f"state={strategy.get('status') if isinstance(strategy, dict) else strategy} "
            f"transpile={latest.get('transpileStatus')} transpileError={latest.get('transpileError')}")
    EVENTS["strategies"] = strategies
    EVENTS["strategySource"] = strategy_source

    # Warmup: 319 historical closed bars (linear decline), then live bars from B-5m on.
    warm_closes = [TOP - (TOP - BASE) * i / 319 for i in range(WARMUP_BARS)]
    warm_candles = []
    for index, close in enumerate(warm_closes):
        open_px = warm_closes[index - 1] if index else close + 0.2
        warm_candles.append(candle(boundary - BAR * (WARMUP_BARS + 1 - index), open_px, close))
    results = ingest_swaps(warm_candles)
    for result in results:
        log(f"[ok] warmup ingest: sent={result['sent']} status={result['status']} "
            f"{json.dumps(result['payload'], ensure_ascii=False)[:200]}")
    EVENTS["warmupIngest"] = results

    status, found = safe("GET", "/api/v1/marketdata/instruments?assetClass=CRYPTO&q=ETH&page=0&size=20")
    hits = [item.get("instrumentId") for item in ((found.get("items") if isinstance(found, dict) else None) or [])]
    log(f"[{'ok' if INSTRUMENT in hits else 'FAIL'}] wizard instrument search (assetClass=CRYPTO, q=ETH): "
        f"status={status} hits={hits}")
    EVENTS["instrumentSearch"] = {"status": status, "hits": hits}

    tasks = {}
    for key, account_key, strat_key, name in (
        ("t1", "t1_own_paper_crypto", "s1", "MACD review T1 OWN"),
        ("t2", "t2_crypto_paper_binance", "s2", "MACD review T2 CRYPTO"),
    ):
        status, task = safe("POST", plc.TASKS_PATH, {
            "accountPublicId": accounts[account_key], "strategyPublicId": strategies[strat_key],
            "instrumentId": INSTRUMENT, "interval": INTERVAL, "amount": "1000",
            "executionMode": "AUTO", "name": name})
        tasks[key] = task.get("publicId") if isinstance(task, dict) else None
        log(f"[{'ok' if status == 201 else 'FAIL'}] task {key}: status={status} "
            f"{json.dumps({k: task.get(k) for k in ('status', 'enabled', 'ordersCount', 'error')} if isinstance(task, dict) else task, ensure_ascii=False)}")
    EVENTS["tasks"] = tasks

    def enable(key: str) -> None:
        status, body = safe("POST", f"{plc.TASKS_PATH}/{tasks[key]}/enable", {})
        task = body.get("task") if isinstance(body, dict) and isinstance(body.get("task"), dict) else body
        log(f"[{'ok' if status == 200 else 'FAIL'}] enable {key}: status={status} ok={body.get('ok') if isinstance(body, dict) else None} "
            f"{json.dumps({k: task.get(k) for k in ('status', 'enabled', 'ordersCount', 'allocationPublicId', 'failures', 'error')} if isinstance(task, dict) else task, ensure_ascii=False)[:400]}")
        EVENTS.setdefault("enables", {})[key] = {"at": plc.iso_z(utc_now()), "status": status, "body": body}

    EVENTS["bars"] = []
    prev_close = warm_closes[-1]
    live = [BASE] + ZIGZAG  # bar#0 closes the warmup at B; bar#1..#6 are the zigzag
    for number, close in enumerate(live):
        open_time = boundary + BAR * (number - 1)
        close_time = open_time + BAR
        wait = (close_time + timedelta(seconds=3) - utc_now()).total_seconds()
        if wait > 0:
            log(f"waiting {wait:.0f}s for bar#{number} close at {plc.iso_z(close_time)} (open={prev_close:.3f} close={close:.3f})")
            time.sleep(wait)
        result = ingest_swaps([candle(open_time, prev_close, close)])[0]
        log(f"[ok] ingested bar#{number} open={plc.iso_z(open_time)} close={close:.3f} -> "
            f"status={result['status']} {json.dumps(result['payload'], ensure_ascii=False)[:160]}")
        time.sleep(SETTLE_SEC)
        record = {"bar": number, "openTime": plc.iso_z(open_time), "close": close,
                  "expect": EXPECT[number - 1] if number >= 1 else "no cross", "ingest": result}
        for key in ("t1", "t2"):
            record[key] = show(f"bar#{number} {key}", task_state(tasks[key]))
        status, signals = safe("GET", f"{plc.SIGNALS_PATH}?instrumentId={INSTRUMENT}&interval={INTERVAL}&limit=50")
        items = (signals.get("items") if isinstance(signals, dict) else None) or []
        mine = [trim(s) for s in items if str(s.get("barTime", "")) >= plc.iso_z(open_time - timedelta(seconds=1))]
        log(f"    signals@bar#{number}: {json.dumps(mine, ensure_ascii=False)[:700]}")
        record["signals"] = mine
        EVENTS["bars"].append(record)
        if number == 0:
            enable("t1")
        if number == 1:
            enable("t2")
        prev_close = close

    time.sleep(30)
    EVENTS["final"] = {key: show(f"final {key}", task_state(tasks[key])) for key in ("t1", "t2")}
    EVENTS["cash"] = {}
    for key, account_id in accounts.items():
        status, account = safe("GET", f"/api/v1/accounts/{account_id}")
        EVENTS["cash"][key] = {"status": status, "cash": account.get("cash") if isinstance(account, dict) else account}
        log(f"cash {key}: {EVENTS['cash'][key]}")
    if JAVA_LOG and os.path.exists(JAVA_LOG):
        pattern = re.compile(r"DAILY_SIGNAL_LIMIT|COOLDOWN|权限拦截|SIGNAL_STALE|SIGNAL_BEFORE_TASK_ENABLED|反向|STOP_TOO_WIDE|无法确定止损|PLAN_REJECTED|结构化拒单|每日上限")
        lines = [line.rstrip()[:400] for line in open(JAVA_LOG, encoding="utf-8", errors="replace") if pattern.search(line)]
        with open(os.path.join(OUT, "java-relevant.log"), "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        log(f"java log lines matching plan gates: {len(lines)} -> java-relevant.log")
        for line in lines[-24:]:
            log("    " + line.split(" --- ", 1)[-1][:260])
    with open(os.path.join(OUT, "evidence.json"), "w", encoding="utf-8") as handle:
        json.dump({"runId": run_id, "apiBase": API_BASE, "instrument": INSTRUMENT, "interval": INTERVAL,
                   "zigzag": ZIGZAG, "expect": EXPECT, "events": EVENTS}, handle, ensure_ascii=False, indent=1, default=str)
    log(f"=== done in {(utc_now() - started).total_seconds():.0f}s; evidence -> {OUT}/evidence.json ===")
    return 0


STRATEGY_SOURCE = '''def on_bar(ctx):
    pts = ctx["indicator"]("__IND__")
    if not pts or len(pts) < 2:
        return None
    dif_prev = float(pts[-2]["values"]["dif"])
    dea_prev = float(pts[-2]["values"]["dea"])
    dif = float(pts[-1]["values"]["dif"])
    dea = float(pts[-1]["values"]["dea"])
    if dif_prev <= dea_prev and dif > dea:
        return {"side": "BUY", "strength": "0.6", "reason": "macd_golden_cross", "dif": dif, "dea": dea}
    if dif_prev >= dea_prev and dif < dea:
        return {"side": "SELL", "strength": "0.6", "reason": "macd_dead_cross", "dif": dif, "dea": dea}
    return None
'''


if __name__ == "__main__":
    sys.exit(main())
