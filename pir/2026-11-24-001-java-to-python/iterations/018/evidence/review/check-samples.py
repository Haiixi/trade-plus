"""Apply small changes to copies of the submitted, redacted evidence."""
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

here = Path(__file__).resolve().parent
index = here.parent / "index"
baseline = here.parent / "java-baseline"
sys.path.insert(0, str(baseline))
import run_java_baseline as replay
import scenario_ingest as ingest
import scenario_auth as auth

def read(path):
    return json.loads(path.read_text())

def validate(data):
    with tempfile.TemporaryDirectory(prefix="pir18-index-") as temp:
        path = Path(temp) / ("evidence-index.start.json" if data["mode"] == "start-as-of-17" else "evidence-index.json")
        path.write_text(json.dumps(data))
        proc = subprocess.run([sys.executable, "-B", str(index / "check_evidence_index.py"), str(path)],
                              capture_output=True, text=True)
        if proc.returncode:
            print(proc.stdout.strip(), proc.stderr.strip())
        return proc.returncode

index_start = read(index / "evidence-index.start.json")
route = "POST /internal/v1/marketdata/crypto/checkpoints"
row = next(row for row in index_start["mappings"] if row["key"] == route)
row["evidence"] = ["ev-015-checkpoints-suite"]
entry = next(e for e in index_start["evidence_register"] if e["id"] == row["evidence"][0])
entry["record"] = ["iterations/015/evidence/run-20261126T142047Z-dd9383/checkpoints-parity.txt"]
print("checkpoint with only a failed replay record, checker exit", validate(index_start))

index_end = read(index / "evidence-index.json")
me = next(row for row in index_end["mappings"] if row["key"] == "GET /api/v1/auth/me")
assert me["dual_verified"] is False
me["dual_verified"] = True
index_end["summary"]["dual_verified"] += 1
print("dual verification claimed without a dual replay, checker exit", validate(index_end))

results = read(baseline / read(baseline / "latest.json")["results"])
m10 = next(s for m in results["mappings"] for s in m["steps"] if s["id"] == "m10")
body = m10["response"]["body"]
original = [body["items_by_symbol"][symbol] for symbol in body["order"]]
duplicated = original + [original[-1]]
ctx = SimpleNamespace(normalizer=replay.common.Normalizer(replay.common.Redactor()))
response = SimpleNamespace(json=lambda: {"items": duplicated})
projected = ingest._bf_view(ctx, response, None)
step = copy.deepcopy(m10)
step["response"]["body"] = projected
step["notes"]["raw_symbol_order"] = projected["order"]
print("legacy checkpoints with a duplicate, received", len(duplicated),
      "count used by m10", len(projected["items_by_symbol"]),
      "business check", ingest._bf_empty_assert(projected),
      "difference from submitted two-item response", replay.steps_differ(m10, step))

without_logout = {}
for clone in results["clones"]:
    assertions = [a for a in results["assertions"] if a["clone"] == clone
                  and a["mapping"] != "POST /api/v1/auth/logout-all"]
    steps = []
    for m in results["mappings"]:
        if m["path"] == "/api/v1/auth/logout-all":
            continue
        mid = len(m["steps"]) // 2
        steps.extend(m["steps"][:mid] if clone == "clone-a" else m["steps"][mid:])
    without_logout[clone] = {"assertions": assertions, "steps": steps}
mappings, failed = replay.build_mappings(without_logout)
print("both clones omit logout-all, rows marked FAIL", [m["path"] for m in mappings if m["status"] == "FAIL"],
      "clone differences", len(replay.compare_clones(without_logout)),
      "final mapping gate", failed == 0 and len(mappings) == len(replay.MAPPING_ORDER))

redactor = replay.common.Redactor()
for name, value in [("a04","sample-A"),("a10","sample-A"),("a04","sample-B-1"),("a10","sample-B-2")]:
    redactor.register(f"<access:{name}>", value)
print("clone B retrieves its own a10 value",
      auth._alias_value(SimpleNamespace(redactor=redactor), "<access:a10>") == "sample-B-2")

for a in results["assertions"]:
    if a["id"] == "clone-a:a38.http":
        print("JWT header keys in a38, expected / actual / verdict",
              sorted(a["expect"]["header"]), sorted(a["actual"]["header"]), a["result"])
