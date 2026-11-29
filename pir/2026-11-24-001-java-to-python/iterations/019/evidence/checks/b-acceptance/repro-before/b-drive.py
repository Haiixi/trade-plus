"""B's independent equivalent driver for the round-19 replay entry.

Redirects runs/pointer/reference to a temp dir, optionally alters the reference
or injects a fault B designed (not the implementer's), calls main(), and prints
a one-line JSON verdict. Mirrors the reviewer's 018 check-replay.py approach.
"""
import argparse, hashlib, json, sys, tempfile
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("mode", choices=["control", "changed-reference", "silent-notification", "flip-verdict", "changed-sql", "changed-status"])
args = parser.parse_args()
base = Path("pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline").resolve()
sys.path.insert(0, str(base))
import run_java_baseline as replay

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]

work = Path(tempfile.mkdtemp(prefix="pir19-bdrive-", dir="/tmp/pir19-verify"))
runs = work / "runs"; runs.mkdir()
reference = work / "reference.json"
reference.write_bytes((base / "reference.json").read_bytes())
ref = json.loads(reference.read_text())
if args.mode == "changed-reference":
    n = 0
    for entry in ref["steps"]:
        if entry["step"]["id"] == "m01":
            for item in entry["step"]["response"]["body"]["items"]:
                item["missingBarsIn72h"] = 863; n += 1
    assert n == 4, n
    reference.write_text(json.dumps(ref))
elif args.mode == "changed-status":
    for entry in ref["steps"]:
        if entry["step"]["id"] == "a08" and entry["clone"] == "clone-a":
            entry["step"]["response"]["status"] = 200
    reference.write_text(json.dumps(ref))
replay.common.RUNS = runs
replay.LATEST_JSON = work / "latest.json"
replay.common.LATEST_JSON = work / "latest.json"
replay.REFERENCE_JSON = reference
replay.common.REFERENCE_JSON = reference
ref_before = sha(reference)

orig_apply = replay.apply_fault
def my_apply(results, kind, target_key, clone):
    if kind == "silent-notification":
        for name in (replay.CLONES if clone == "both" else [clone]):
            for step in results[name]["steps"]:
                if step["id"] == target_key:
                    step["notifications_delta"] = step.get("notifications_delta", 0) + 1
        return f"B fault: bumped recorded notifications_delta of {target_key} on {clone} (assertions untouched)", True
    if kind == "flip-verdict":
        hit = 0
        for name in (replay.CLONES if clone == "both" else [clone]):
            for item in results[name]["assertions"]:
                if (item["mapping"] == target_key or item["mapping"].endswith(" " + target_key)) and item["result"] == "PASS" and hit == 0:
                    item["result"] = "FAIL"; hit += 1
        return f"B fault: flipped one PASS assertion of {target_key} on {clone} to FAIL", hit == 1
    if kind == "changed-sql":
        hit = 0
        for name in (replay.CLONES if clone == "both" else [clone]):
            for step in results[name]["steps"]:
                if step["id"] == target_key:
                    step["sql"] = dict(step.get("sql") or {}); step["sql"]["instruments"] = 99; hit += 1
        return f"B fault: altered recorded SQL snapshot of {target_key} on {clone}", hit > 0
    return orig_apply(results, kind, target_key, clone)
replay.apply_fault = my_apply
replay.FAULT_KINDS = replay.FAULT_KINDS + ("silent-notification", "flip-verdict", "changed-sql")
replay.parse_fault.__defaults__  # noqa
argv = [str(base / "run_java_baseline.py"), "--label", "B-" + args.mode]
if args.mode == "silent-notification": argv += ["--fault", "silent-notification=m02@clone-a"]
if args.mode == "flip-verdict": argv += ["--fault", "flip-verdict=/api/v1/auth/login@clone-b"]
if args.mode == "changed-sql": argv += ["--fault", "changed-sql=m02@clone-b"]
sys.argv = argv
rc = replay.main()
out = {"mode": args.mode, "exit": rc,
       "pointer_written": (work / "latest.json").is_file(),
       "reference_unchanged": sha(reference) == ref_before,
       "reference_changed_by_test": args.mode in ("changed-reference", "changed-status")}
for path in runs.glob("run-*/results.json"):
    r = json.loads(path.read_text())
    out["failure_reasons"] = [x[:110] for x in r["failure_reasons"][:4]]
    out["maps_pass"] = sum(1 for m in r["mappings"] if m["status"] == "PASS")
    out["assertions"] = [len(r["assertions"]), sum(1 for a in r["assertions"] if a["result"] != "PASS")]
    out["cleanup_ok"] = r["cleanup"]["diagnostic"] is None and not r["cleanup"]["listening_ports"] and not r["cleanup"]["java_processes_left"] and not r["cleanup"]["leaked_workdirs"]
    out["token_identity"] = r.get("token_identity")
print("BRESULT " + json.dumps(out, ensure_ascii=False))
raise SystemExit(rc)
