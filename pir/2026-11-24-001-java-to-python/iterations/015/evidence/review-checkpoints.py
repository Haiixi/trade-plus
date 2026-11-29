"""Run the shipped client flow and supplement it with local contract observations."""
import importlib.util
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import psycopg


folder = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("round15", folder / "run_checkpoints_suite.py")
suite = importlib.util.module_from_spec(spec)
spec.loader.exec_module(suite)


def notifications_until_marker(listener, dsn):
    with psycopg.connect(dsn, autocommit=True) as sender:
        sender.execute("NOTIFY review_complete")
    events = []
    for notification in listener.notifies(timeout=5):
        if notification.channel == "review_complete":
            return len(events)
        events.append(notification.channel)
    raise RuntimeError("notification observation timed out")


def sign_and_read(port, payload):
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return suite.raw_post(port, suite.CHECKPOINTS_PATH, raw)


def summarize(response):
    body = response.json()
    if "items" in body:
        return [response.status_code, [v["symbol"] for v in body["items"]]]
    return [response.status_code, body.get("code", body.get("error")), body.get("message")]


run_side = suite.run_side
answers = {}


def observe(label, port, dsn, open_time):
    base = {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]}
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute("LISTEN candle_updated")
        listener.execute("LISTEN review_complete")
        standard = run_side(label, port, dsn, open_time)
        flow_events = notifications_until_marker(listener, dsn)
        probes = {
            "structured venue": {**base, "venue": {}},
            "structured product": {**base, "productType": ["SPOT"]},
            "symbol with NBSP": {**base, "symbols": ["\u00a0BTCUSDT\u00a0"]},
            "numeric JSON exponent": b'{"venue":"BINANCE","productType":"SPOT","symbols":[1e2]}',
        }
        obs = {name: summarize(sign_and_read(port, body)) for name, body in probes.items()}
        symbols = [f"A{i}USDT" for i in reversed(range(100))]
        code, result = summarize(sign_and_read(port, {**base, "symbols": symbols}))
        obs["100 symbols"] = [code, len(result), result == symbols]
        before = suite.db_counts(dsn)
        checkpoint = sign_and_read(port, base).json()["items"][0]
        obs["rows before and after standalone queries"] = [before, suite.db_counts(dsn)]
        obs["notifications during original client flow incl. ingest"] = flow_events
        obs["notifications during standalone queries"] = notifications_until_marker(listener, dsn)
        assert checkpoint["missingBarsIn72h"] == 863 and obs["notifications during standalone queries"] == 0

    # Use the existing row on this side's disposable DB. Restore it for the shipped suite.
    bar = datetime.fromisoformat("2026-11-01T06:25:00+00:00")
    with psycopg.connect(dsn, autocommit=True) as seed:
        changed = seed.execute("UPDATE candles SET open_time=%s WHERE interval='5m' AND instrument_id=%s",
                               (bar, "BINANCE:SPOT:BTCUSDT"))
        assert changed.rowcount == 1
        try:
            low = int(time.time()) - int(bar.timestamp()) - 300
            row = sign_and_read(port, base).json()["items"][0]
            high = int(time.time()) - int(bar.timestamp()) - 300
            obs["DST historical checkpoint"] = {"latest": row["latestOpenTime"], "missing": row["missingBarsIn72h"],
                                                "lag": row["lagSeconds"], "expected_range": [low, high],
                                                "excess_range": [row["lagSeconds"]-high,row["lagSeconds"]-low]}
        finally:
            seed.execute("UPDATE candles SET open_time=%s WHERE interval='5m' AND instrument_id=%s",
                         (open_time, "BINANCE:SPOT:BTCUSDT"))
    answers[label] = obs
    return standard


if __name__ == "__main__":
    # The import creates a unique empty directory. Keep raw server logs temporary.
    suite.suite.EVIDENCE.rmdir()
    with tempfile.TemporaryDirectory() as raw:
        suite.suite.EVIDENCE = Path(raw)
        start_python = suite.suite.start_python_api

        def start_with_timezone(name, dsn, port, settings):
            assert "timezone%3DUTC" in dsn
            return start_python(name, dsn.replace("timezone%3DUTC", "timezone%3DAmerica%2FNew_York"), port, settings)

        suite.suite.start_python_api = start_with_timezone
        suite.run_side = observe
        try:
            rc = suite.main()
        finally:
            record = {"python_api_database_session_timezone": "America/New_York", "observations": answers,
                      "baseline_pass_checks": sum(x.startswith("[PASS]") for x in suite.RESULTS),
                      "baseline_failures": suite.FAILURES}
            output = json.dumps(record, indent=2, ensure_ascii=True)
            if len(sys.argv) > 1:
                with Path(sys.argv[1]).open("x") as handle:
                    handle.write(output + "\n")
            else:
                print(output)
        raise SystemExit(rc)
