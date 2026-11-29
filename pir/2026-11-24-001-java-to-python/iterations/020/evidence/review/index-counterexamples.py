"""Reproduce round 20's two attribution errors on disposable copies. Run at repo root."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


BATCH = Path("pir/2026-11-24-001-java-to-python")
EVIDENCE = BATCH / "iterations/020/evidence"
INDEX = EVIDENCE / "index"
CANDLES = "POST /internal/v1/marketdata/crypto/candles"
CHECKPOINTS = "POST /internal/v1/marketdata/crypto/checkpoints"


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def run_index(workspace):
    index_path = INDEX / "evidence-index.json"
    commands = [
        [INDEX / "build_evidence_index.py"],
        [INDEX / "check_evidence_index.py", index_path],
    ]
    codes = []
    for command in commands:
        result = subprocess.run([sys.executable, "-B", *command], cwd=workspace,
                                capture_output=True, text=True, check=False)
        codes.append(result.returncode)
    return codes, read_json(workspace / index_path)


def entry(entries, name):
    return next(row for row in entries if row["id"] == name)


def examine(workspace):
    market = workspace / EVIDENCE / "marketdata-read"
    result_file = market / read_json(market / "latest.json")["results"]
    original = result_file.read_bytes()
    capture = json.loads(original)
    del capture["backends"]["clone-python"]
    capture["assertions"] = [a for a in capture["assertions"] if a["clone"] != "clone-python"]
    for mapping in capture["mappings"]:
        mapping["steps"] = [s for s in mapping["steps"] if s["backend"] != "clone-python"]
        mapping["replayed_on"] = [b for b in mapping["replayed_on"] if b != "clone-python"]
        mapping.get("coverage", {}).pop("clone-python", None)
    write_json(result_file, capture)
    codes, index = run_index(workspace)
    result = {"java_only": {
        "build_and_check_exits": codes,
        "clones_ok": entry(index["evidence_register"], "ev-020-marketdata-read-dual")["pointer_gate"]["clones_ok"],
        "instruments_dual": {m["key"]: m["dual_verified"] for m in index["mappings"]
                             if m["key"].startswith("GET /api/v1/marketdata/instruments")},
        "dual_count": index["summary"]["dual_verified"],
    }}

    result_file.write_bytes(original)
    register_file = workspace / INDEX / "annotations/evidence-register.json"
    register = read_json(register_file)
    record = entry(register["entries"], "ev-016-probe-checkpoints")
    support = next(row for row in record["mapping_support"] if row["mapping"] == CHECKPOINTS)
    matrix = entry(support["scenarios"], "input-matrix-parity")
    record["excluded_mappings"] = []
    record["mapping_support"].append({"mapping": CANDLES, "dual": True, "scenarios": [matrix]})
    write_json(register_file, register)
    codes, index = run_index(workspace)
    claim = entry(index["evidence_register"], record["id"])["mapping_support_status"][CANDLES]
    result["checkpoints_matrix_linked_to_candles"] = {"build_and_check_exits": codes, "claim": claim}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pir20-index-review-") as tmp:
        workspace = Path(tmp)
        for directory in [BATCH, Path("tradepulse-bootstrap/src"), Path("runtime/python/tradepulse_runtime"),
                          Path("runtime/python/tests")]:
            shutil.copytree(directory, workspace / directory, ignore=shutil.ignore_patterns("__pycache__"))
        examine(workspace)
