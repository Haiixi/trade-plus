"""One isolated public-entry run per case. Only the specified input is changed."""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import httpx
import psycopg

parser = argparse.ArgumentParser()
parser.add_argument("case", choices=["generic-order", "late-event", "frozen-value", "missing-assertions"])
args = parser.parse_args()
base = Path(__file__).resolve().parents[1] / "java-baseline"
sys.path.insert(0, str(base))
import run_java_baseline as replay

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def send_once(context, method, path, *rest, **kwargs):
    response, bounds = original_send(context, method, path, *rest, **kwargs)
    if context.clone == "clone-a" and path.endswith("crypto/checkpoints") and response.is_success:
        data = response.json()
        items = data.get("items", [])
        if len(items) == 2 and any(i.get("latestOpenTime") for i in items):
            before = [i["symbol"] for i in items]
            items.reverse()
            observed.append({"before": before, "after": [i["symbol"] for i in items]})
            response = httpx.Response(response.status_code, headers=response.headers, json=data)
    return response, bounds

def add_event(suite, clone, port, dsn, listener, *rest, **kwargs):
    recorded = original_clone(suite, clone, port, dsn, listener, *rest, **kwargs)
    if clone == "clone-a":
        initial = len(listener.payloads)
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute("SELECT pg_notify('candle_updated', %s)", (listener.payloads[-1],))
        until = time.monotonic() + 5
        while len(listener.payloads) == initial and time.monotonic() < until:
            time.sleep(.05)
        assert len(listener.payloads) == initial + 1
        observed.append({"listener_before": initial, "listener_after": len(listener.payloads)})
    return recorded

observed = []
original_send = replay.scenario_ingest.signed_request
original_clone = replay.replay_clone
if args.case == "generic-order":
    replay.scenario_ingest.signed_request = send_once
if args.case == "late-event":
    replay.replay_clone = add_event

os.environ.pop("PIR19_SECRETS_DUMP", None)
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    runs = work / "runs"
    latest, ref = work / "latest.json", work / "reference.json"
    latest.write_bytes((base / latest.name).read_bytes())
    ref.write_bytes((base / ref.name).read_bytes())
    if args.case == "frozen-value":
        data = json.loads(ref.read_bytes())
        matches = [s for s in data["steps"] if s["step"]["id"] == "m01"]
        for s in matches:
            items = s["step"]["response"]["body"]["items"]
            assert items[0]["missingBarsIn72h"] == 864
            items[0]["missingBarsIn72h"] = 863
        assert len(matches) == 2
        ref.write_text(json.dumps(data))
    old_latest, old_ref = sha(latest), sha(ref)
    replay.redirect(runs_dir=runs, latest_json=latest, reference_json=ref)
    sys.argv = [str(base / "run_java_baseline.py"), "--label", "A-review-" + args.case]
    if args.case == "missing-assertions":
        sys.argv += ["--fault", "drop-assertions=/api/v1/auth/logout-all@clone-b"]
    code = replay.main()
    [run] = runs.glob("run-*/results.json")
    data = json.loads(run.read_bytes())
    log_counts = [len(p.read_text().splitlines()) for p in sorted(run.parent.glob("notifications-clone-*.jsonl"))]
    print("REVIEW", json.dumps(dict(case=args.case, observation=observed, rc=code,
          passed=sum(m["status"] == "PASS" for m in data["mappings"]),
          assertions=len(data["assertions"]), failed=sum(a["result"] != "PASS" for a in data["assertions"]),
          ref_matches=data["comparison"]["reference"]["matches"], latest_changed=old_latest != sha(latest),
          reference_changed=old_ref != sha(ref), event_counts=log_counts,
          reasons=data["failure_reasons"], ports_left=data["cleanup"]["listening_ports"])))
    if args.case in ("generic-order", "late-event"):
        assert len(observed) == 1
    sys.exit(code)
