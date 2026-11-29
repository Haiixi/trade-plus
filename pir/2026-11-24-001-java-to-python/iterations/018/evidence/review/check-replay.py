"""Run the submitted entry point. Isolate outputs and optionally change one prior observation."""
import argparse
import json
import sys
import tempfile
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("mode", choices=["control", "changed-history"])
args = parser.parse_args()
review = Path(__file__).resolve().parent
base = review.parent / "java-baseline"
sys.path.insert(0, str(base))
import run_java_baseline as replay

previous = base / json.loads((base / "latest.json").read_text())["results"]
with tempfile.TemporaryDirectory(prefix="pir18-review-") as work:
    runs = Path(work)
    prior = runs / previous.parent.name
    prior.mkdir()
    result = json.loads(previous.read_text())
    changed = []
    if args.mode == "changed-history":
        for mapping in result["mappings"]:
            for step in mapping["steps"]:
                if step["id"] == "m01":
                    for item in step["response"]["body"]["items"]:
                        item["missingBarsIn72h"] = 863
                    changed.append(step["id"])
        assert len(changed) == 2
    (prior / "results.json").write_text(json.dumps(result))
    replay.common.RUNS = runs
    replay.LATEST_JSON = runs / "latest.json"
    sys.argv = [str(base / "run_java_baseline.py"), "--label", "A-review-" + args.mode]
    rc = replay.main()
    [path] = [path for path in runs.glob("run-*/results.json") if path.parent != prior]
    outcome = json.loads(path.read_text())
    checks = json.loads((path.parent / "assertions.json").read_text())
    print(json.dumps({
        "mode": args.mode, "submitted_entry_exit": rc, "changed_prior_steps": changed,
        "jar_sha256": outcome["artifact"]["jar_sha256"], "mappings": [
            {"method": m["method"], "path": m["path"], "status": m["status"],
             "steps": len(m["steps"]), "assertions": m["assertions"]}
            for m in outcome["mappings"]],
        "total": checks["total"], "failed": checks["failed"],
        "comparison": outcome["comparison"],
        "success_pointer_written": replay.LATEST_JSON.is_file(),
        "cleanup": {k: v for k,v in outcome["cleanup"].items() if k != "sanitized_aliases"}
    }, ensure_ascii=False, indent=2))
    raise SystemExit(rc)
