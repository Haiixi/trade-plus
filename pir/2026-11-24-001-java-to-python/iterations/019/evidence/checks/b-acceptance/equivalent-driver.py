"""B's equivalent driver for the final round-19 replay entry, using redirect()."""
import argparse, hashlib, json, sys, tempfile
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("mode", choices=["control", "changed-reference", "changed-status", "silent-notification", "flip-verdict", "changed-sql",
                                     "identity-mismatch", "establish-refuse", "establish-force", "artifact-identity", "artifact-tampered", "artifact-foreign-jar", "artifact-rebuilt"])
args = parser.parse_args()
base = Path("pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline").resolve()
sys.path.insert(0, str(base))
import run_java_baseline as replay

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]

work = Path(tempfile.mkdtemp(prefix="bdrive2-", dir="/tmp/pir19-verify"))
runs = work / "runs"; runs.mkdir()
reference = work / "reference.json"
reference.write_bytes((base / "reference.json").read_bytes())
ref = json.loads(reference.read_text())
def alter_steps(kind):
    n = 0
    for entry in ref["steps"]:
        s = entry["step"]
        if kind == "m01" and s["id"] == "m01":
            for item in s["response"]["body"]["items"]:
                item["missingBarsIn72h"] = 863; n += 1
        if kind == "a08" and s["id"] == "a08" and entry["clone"] == "clone-a":
            s["response"]["status"] = 200; n += 1
    return n
if args.mode == "changed-reference": assert alter_steps("m01") == 4
if args.mode == "changed-status": assert alter_steps("a08") == 1
if args.mode in ("identity-mismatch", "establish-refuse", "establish-force"):
    if args.mode != "identity-mismatch": assert alter_steps("m01") == 4
    ref["artifact"]["classes_digest"] = "f" * 64
if args.mode != "control": reference.write_text(json.dumps(ref))
old = replay.redirect(runs_dir=runs, latest_json=work / "latest.json", reference_json=reference)
ref_before = sha(reference)

orig_apply = replay.apply_fault
def my_apply(results, kind, target_key, clone):
    names = replay.CLONES if clone == "both" else (clone,)
    if kind == "silent-notification":
        hit = 0
        for name in names:
            for step in results[name]["steps"]:
                if step["id"] == target_key: step["notifications_delta"] = step.get("notifications_delta", 0) + 1; hit += 1
        return "B: notifications_delta only", hit > 0
    if kind == "flip-verdict":
        hit = 0
        for name in names:
            for item in results[name]["assertions"]:
                if item["mapping"].endswith(target_key) and item["result"] == "PASS" and hit == 0: item["result"] = "FAIL"; hit += 1
        return "B: flipped one PASS assertion", hit == 1
    if kind == "changed-sql":
        hit = 0
        for name in names:
            for step in results[name]["steps"]:
                if step["id"] == target_key: step["sql"] = dict(step.get("sql") or {}); step["sql"]["instruments"] = 99; hit += 1
        return "B: altered SQL snapshot", hit > 0
    return orig_apply(results, kind, target_key, clone)
replay.apply_fault = my_apply
replay.FAULT_KINDS = tuple(replay.FAULT_KINDS) + ("silent-notification", "flip-verdict", "changed-sql")

argv = [str(base / "run_java_baseline.py"), "--label", "B2-" + args.mode]
if args.mode in ("establish-refuse", "establish-force"): argv += ["--establish-reference"]
if args.mode == "establish-force": argv += ["--force"]
if args.mode == "silent-notification": argv += ["--fault", "silent-notification=m02@clone-a"]
if args.mode == "flip-verdict": argv += ["--fault", "flip-verdict=/api/v1/auth/login@clone-b"]
if args.mode == "changed-sql": argv += ["--fault", "changed-sql=m02@clone-b"]
if args.mode == "artifact-identity":
    argv += ["--artifact", "/tmp/pir19-b-reloc/root/pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/java-artifact.json"]
if args.mode == "artifact-rebuilt":
    argv += ["--artifact", "/tmp/pir19-verify/rebuilt-artifact.json"]
if args.mode == "artifact-tampered":
    art = json.loads((base / "java-artifact.json").read_text()); art["source_tree_digest"] = "a" * 64
    (work / "tampered-artifact.json").write_text(json.dumps(art)); argv += ["--artifact", str(work / "tampered-artifact.json")]
if args.mode == "artifact-foreign-jar":
    art = json.loads((base / "java-artifact.json").read_text())
    foreign = work / "foreign.jar"; foreign.write_bytes(b"not the baseline jar")
    art["jar_path"] = str(foreign); art["jar_sha256"] = hashlib.sha256(foreign.read_bytes()).hexdigest()
    (work / "foreign-artifact.json").write_text(json.dumps(art)); argv += ["--artifact", str(work / "foreign-artifact.json")]
sys.argv = argv
rc = replay.main()
out = {"mode": args.mode, "exit": rc, "pointer_written": (work / "latest.json").is_file(),
       "reference_unchanged": sha(reference) == ref_before, "run_dirs": len(list(runs.glob("run-*")))}
for path in runs.glob("run-*/results.json"):
    r = json.loads(path.read_text())
    out["reasons"] = [x[:120] for x in r["failure_reasons"][:3]]
    out["pass"] = sum(1 for m in r["mappings"] if m["status"] == "PASS")
    rs = r["comparison"]["reference"]; out["ref"] = {k: rs.get(k) for k in ("matches", "artifact_identity_matches_reference", "jar_bytes_match_reference")}
    out["cleanup_ok"] = r["cleanup"]["diagnostic"] is None and not r["cleanup"]["listening_ports"] and not r["cleanup"]["java_processes_left"] and not r["cleanup"]["leaked_workdirs"]
    out["jar"] = r["artifact_used"]["jar_sha256"][:12]
if (work / "latest.json").is_file():
    l = json.loads((work / "latest.json").read_text()); out["pointer"] = {k: l.get(k) for k in ("reference_artifact_identity_matches", "jar_bytes_match_reference", "reference_results_sha256")}
if (work / "reference.json").is_file() and args.mode == "establish-force": out["reference_replaced"] = sha(reference) != ref_before
print("BRESULT " + json.dumps(out, ensure_ascii=False))
raise SystemExit(rc)
