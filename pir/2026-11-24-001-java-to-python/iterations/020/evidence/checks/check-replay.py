"""One isolated public-entry run per case. Only the specified input is changed.

Round 20 port of the round 19 reviewer's driver
(``iterations/019/evidence/review/check-replay.py``): placed under
``020/evidence/checks/``, ``parents[1] / "java-baseline"`` resolves to the
round 20 driver. Run from the repository root (real services need the
mutual-exclusion lock):

  flock -w 3600 /tmp/pir20-services.lock runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/check-replay.py \
    <generic-order|late-event|frozen-value|missing-assertions>

Cases (reviewer methods kept verbatim where the round 20 steps allow):
  generic-order      patch scenario_ingest.signed_request so ONLY clone-a's
                     after-write crypto checkpoints query (the m09 request:
                     symbols in BTCUSDT,ETHUSDT order, successful response,
                     exactly two items, at least one latestOpenTime) has its
                     REAL response items swapped BTC/ETH. The round 20
                     request-order contract must fail the run: exit 1, the
                     reasons locate m09/clone-a's order, pointer and
                     reference untouched. (The m33/m34 reversed-request steps
                     are deliberately NOT touched: their request bodies list
                     ETHUSDT first, so the condition matches exactly once.)
  late-event         wrap replay_clone so that after clone-a's scenario an
                     independent PG connection re-submits one already
                     observed candle_updated event and the run waits until
                     the real listener received it. The complete final LISTEN
                     result is then 3 events where 2 are expected: exit 1,
                     reason names clone-a's expected/actual counts and the
                     extra event, pointer and reference untouched.
  frozen-value       tamper the reference copy (m01 missingBarsIn72h
                     864 -> 863 on both clones): exit 1, pointer untouched.
  missing-assertions --fault drop-assertions=/api/v1/auth/logout-all@clone-b:
                     exit 1 (steps without assertions), pointer untouched.
"""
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
parser.add_argument("case", choices=["generic-order", "late-event", "frozen-value",
                                     "missing-assertions"])
args = parser.parse_args()
base = Path(__file__).resolve().parents[1] / "java-baseline"
sys.path.insert(0, str(base))
import run_java_baseline as replay  # noqa: E402


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def request_symbols(args_tuple):
    """The symbols order of the signed request body (m09 uses BTCUSDT first)."""
    try:
        return json.loads(args_tuple[0]).get("symbols")
    except Exception:  # noqa: BLE001
        return None


def send_once(context, method, path, *rest, **kwargs):
    response, bounds = original_send(context, method, path, *rest, **kwargs)
    if (context.clone == "clone-a"
            and path.endswith("crypto/checkpoints")
            and response.is_success
            and request_symbols(rest) == ["BTCUSDT", "ETHUSDT"]):
        data = response.json()
        items = data.get("items", [])
        if len(items) == 2 and any(i.get("latestOpenTime") for i in items):
            before = [i["symbol"] for i in items]
            items.reverse()
            observed.append({"before": before, "after": [i["symbol"] for i in items]})
            response = httpx.Response(response.status_code, headers=response.headers,
                                      json=data)
    return response, bounds


def add_event(suite, clone, port, dsn, listener, *rest, **kwargs):
    recorded = original_clone(suite, clone, port, dsn, listener, *rest, **kwargs)
    if clone == "clone-a":
        initial = len(listener.payloads)
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute("SELECT pg_notify('candle_updated', %s)",
                         (listener.payloads[-1],))
        until = time.monotonic() + 5
        while len(listener.payloads) == initial and time.monotonic() < until:
            time.sleep(.05)
        assert len(listener.payloads) == initial + 1
        observed.append({"listener_before": initial,
                         "listener_after": len(listener.payloads)})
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
        matches = [s for s in data["steps"]
                   if s.get("kind", "step") == "step" and s["step"]["id"] == "m01"]
        for s in matches:
            items = s["step"]["response"]["body"]["items"]
            assert items[0]["missingBarsIn72h"] == 864
            items[0]["missingBarsIn72h"] = 863
        assert len(matches) == 2
        ref.write_text(json.dumps(data))
    old_latest, old_ref = sha(latest), sha(ref)
    replay.redirect(runs_dir=runs, latest_json=latest, reference_json=ref)
    sys.argv = [str(base / "run_java_baseline.py"), "--label", "check-" + args.case]
    if args.case == "missing-assertions":
        sys.argv += ["--fault", "drop-assertions=/api/v1/auth/logout-all@clone-b"]
    code = replay.main()
    [run] = runs.glob("run-*/results.json")
    data = json.loads(run.read_bytes())
    log_counts = [len(p.read_text().splitlines()) for p in
                  sorted(run.parent.glob("notifications-clone-*.jsonl"))]
    summary = dict(case=args.case, observation=observed, rc=code,
                   passed=sum(m["status"] == "PASS" for m in data["mappings"]),
                   assertions=len(data["assertions"]),
                   failed=sum(a["result"] != "PASS" for a in data["assertions"]),
                   ref_matches=data["comparison"]["reference"]["matches"],
                   latest_changed=old_latest != sha(latest),
                   reference_changed=old_ref != sha(ref), event_counts=log_counts,
                   reasons=data["failure_reasons"],
                   ports_left=data["cleanup"]["listening_ports"],
                   final_notifications={clone: record["recorded_count"]
                                        for clone, record
                                        in data["final_notifications"].items()})
    print("CHECK", json.dumps(summary, ensure_ascii=False))
    failures = []
    if args.case in ("generic-order", "late-event"):
        assert len(observed) == 1
    if args.case in ("generic-order", "late-event", "frozen-value",
                     "missing-assertions"):
        if code != 1:
            failures.append(f"exit {code} != 1")
        if summary["latest_changed"]:
            failures.append("the success pointer advanced on a failing run")
        if summary["reference_changed"]:
            failures.append("the reference file was rewritten")
        if summary["ports_left"]:
            failures.append(f"ports left: {summary['ports_left']}")
        if not summary["reasons"]:
            failures.append("no failure reasons recorded")
    if args.case == "generic-order":
        joined = " | ".join(summary["reasons"])
        if "m09" not in joined:
            failures.append(f"reasons do not locate m09: {joined[:300]}")
        if summary["event_counts"] != [2, 2]:
            failures.append(f"notification log counts {summary['event_counts']} != [2, 2]")
    if args.case == "late-event":
        joined = " | ".join(summary["reasons"])
        if not any("clone-a: expected 2 final notifications, recorded 3" in reason
                   for reason in summary["reasons"]):
            failures.append(f"reasons do not name clone-a 2-vs-3 counts: {joined[:300]}")
        if summary["event_counts"] != [3, 2]:
            failures.append(f"notification log counts {summary['event_counts']} != [3, 2]")
        if summary["final_notifications"].get("clone-a") != 3:
            failures.append("clone-a final notification record is not 3")
    if args.case == "frozen-value" and summary["ref_matches"] is not False:
        failures.append("tampered reference did not report a mismatch")
    if args.case == "missing-assertions":
        if not any("without any assertion" in reason for reason in summary["reasons"]):
            failures.append("reasons do not name the assertion-less steps")
    for failure in failures:
        print(f"CHECK FAILURE({args.case}): {failure}")
    sys.exit(1 if failures else code)
