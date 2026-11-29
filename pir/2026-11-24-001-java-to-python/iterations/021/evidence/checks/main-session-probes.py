"""Main-session (agent B) acceptance probes for round 21 fix 2.

Each variant copies a workspace, edits ONLY the evidence register of the copy,
then runs the round 21 index builder and checker inside the copy.  The verdict
of a scenario claimed for a mapping must not depend on the ORDER or the
DUPLICATION of its markers, and a ``dual`` claim must rest on records of both
ends.  Nothing in the repository is modified.

Usage (repository root):

    runtime/python/.venv/bin/python -B <this file> \
        --source-root <workspace to copy: the frozen as-of-20 copy or the repo> \
        [--tools <dir holding build_evidence_index.py + check_evidence_index.py>] \
        --out <result json> [--label before-fix|after-fix]

``--tools`` overlays an alternative pair of tools onto the copied index
directory (used to re-run the probes against the first, unfixed version).
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BATCH = Path("pir/2026-11-24-001-java-to-python")
INDEX = BATCH / "iterations/021/evidence/index"
CANDLES = "POST /internal/v1/marketdata/crypto/candles"
CHECKPOINTS = "POST /internal/v1/marketdata/crypto/checkpoints"
ENTRY = "ev-016-probe-checkpoints"
COPY_DIRS = (
    BATCH,
    Path("tradepulse-bootstrap/src"),
    Path("runtime/python/tradepulse_runtime"),
    Path("runtime/python/tests"),
)
JAVA_LINE = "[PASS] java identifier BINANCE/SPOT status | 200"


def run_tool(workspace: Path, name: str) -> dict:
    result = subprocess.run(
        [sys.executable, "-B", str(workspace / INDEX / name)],
        cwd=workspace, capture_output=True, text=True, check=False,
    )
    lines = (result.stdout.strip().splitlines() or ["<no output>"])
    return {"exit": result.returncode, "last_line": lines[-1][:200]}


def claims(workspace: Path) -> dict:
    index = json.loads((workspace / INDEX / "evidence-index.json").read_text())
    entry = next(e for e in index["evidence_register"] if e["id"] == ENTRY)
    status = entry["mapping_support_status"]
    out = {}
    for key in (CANDLES, CHECKPOINTS):
        cell = status.get(key) or {}
        out[key] = {"supported": cell.get("supported"), "dual": cell.get("dual"),
                    "scenarios": cell.get("scenarios"), "failed": cell.get("failed")}
    return out


def matrix_scenario(register: dict) -> dict:
    entry = next(e for e in register["entries"] if e["id"] == ENTRY)
    item = next(r for r in entry["mapping_support"] if r["mapping"] == CHECKPOINTS)
    return copy.deepcopy(next(s for s in item["scenarios"] if s["id"] == "input-matrix-parity"))


MISLINKS = {
    # name -> (description, require_all of the scenario claimed for candles)
    "V0-reviewer-sample": ("matrix scenario claimed for candles, original marker order",
                           None),
    "V1-markers-reordered": ("same markers, order swapped",
                             ["rc=0", "matrix parity=True"]),
    "V2-single-matrix-marker": ("only the matrix marker", ["matrix parity=True"]),
    "V3-single-rc-marker": ("only the rc marker", ["rc=0"]),
    "V4-duplicated-marker": ("rc first, matrix marker duplicated",
                             ["rc=0", "matrix parity=True", "matrix parity=True"]),
}

DUAL_GROUPS = {
    "P2a-java-side-only": ([{"id": "java-only-obs", "require_all": [JAVA_LINE]}],
                           "dual claim resting on a Java-side marker only"),
    "P2b-joint-marker-only": ([{"id": "matrix-only", "require_all": ["matrix parity=True", "rc=0"]}],
                              "dual claim resting on the joint matrix marker only"),
}


def workspace_copy(source_root: Path, tools: Path | None) -> Path:
    workspace = Path(tempfile.mkdtemp(prefix="pir21-main-probe-"))
    for directory in COPY_DIRS:
        shutil.copytree(source_root / directory, workspace / directory,
                        ignore=shutil.ignore_patterns("__pycache__"))
    if tools is not None:
        for name in ("build_evidence_index.py", "check_evidence_index.py"):
            shutil.copy2(tools / name, workspace / INDEX / name)
    return workspace


def edit_register(workspace: Path, mutate) -> None:
    path = workspace / INDEX / "annotations/evidence-register.json"
    register = json.loads(path.read_text())
    mutate(register)
    path.write_text(json.dumps(register, ensure_ascii=False, indent=2) + "\n")


def mislink_mutator(require_all):
    def mutate(register: dict) -> None:
        scenario = matrix_scenario(register)
        if require_all is not None:
            scenario["require_all"] = list(require_all)
        entry = next(e for e in register["entries"] if e["id"] == ENTRY)
        entry["excluded_mappings"] = []
        entry["mapping_support"].append(
            {"mapping": CANDLES, "dual": True, "scenarios": [scenario]})
    return mutate


def dual_group_mutator(scenarios):
    def mutate(register: dict) -> None:
        entry = next(e for e in register["entries"] if e["id"] == ENTRY)
        item = next(r for r in entry["mapping_support"] if r["mapping"] == CHECKPOINTS)
        item["scenarios"] = copy.deepcopy(scenarios)
    return mutate


def one(label: str, description: str, source_root: Path, tools: Path | None, mutate) -> dict:
    workspace = workspace_copy(source_root, tools)
    started = time.monotonic()
    try:
        edit_register(workspace, mutate)
        build = run_tool(workspace, "build_evidence_index.py")
        check = run_tool(workspace, "check_evidence_index.py")
        try:
            result = claims(workspace)
        except Exception as exc:  # noqa: BLE001 - reported, never hidden
            result = {"error": f"{type(exc).__name__}: {exc}"}
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
    return {"probe": label, "description": description, "build": build, "check": check,
            "ev-016 claims": result, "seconds": round(time.monotonic() - started, 1)}


def verdicts(results: list[dict]) -> dict:
    """after-fix expectations (the before-fix run records which ones failed)."""
    by_name = {row["probe"]: row for row in results}
    out = {}
    for name in MISLINKS:
        claim = by_name[name]["ev-016 claims"].get(CANDLES) or {}
        out[name] = claim.get("supported") is False and claim.get("dual") is False
    dual = (by_name["P2a-java-side-only"]["ev-016 claims"].get(CHECKPOINTS) or {}).get("dual")
    out["P2a-java-side-only"] = dual is False
    joint = (by_name["P2b-joint-marker-only"]["ev-016 claims"].get(CHECKPOINTS) or {})
    out["P2b-joint-marker-only"] = joint.get("dual") is True and joint.get("supported") is True
    kept = True
    for name in MISLINKS:
        cell = by_name[name]["ev-016 claims"].get(CHECKPOINTS) or {}
        kept = kept and cell.get("supported") is True and cell.get("dual") is True \
            and cell.get("scenarios") == ["input-matrix-parity", "identifier-probes",
                                          "auth-probes-parity", "raw-timestamp-parity"]
    out["checkpoints-claims-kept-for-every-mislink-variant"] = kept
    out["builder_and_checker_exit_0_everywhere"] = all(
        row[tool]["exit"] == 0 for row in results for tool in ("build", "check"))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--tools", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    source_root = args.source_root.resolve()

    results = [one(name, description, source_root, args.tools, mislink_mutator(require_all))
               for name, (description, require_all) in MISLINKS.items()]
    results += [one(name, description, source_root, args.tools, dual_group_mutator(scenarios))
                for name, (scenarios, description) in DUAL_GROUPS.items()]
    checks = verdicts(results)
    payload = {"schema": "pir21-main-session-probes/1", "label": args.label,
               "source_root": str(source_root),
               "tools_overlay": str(args.tools.resolve()) if args.tools else None,
               "python": sys.version.split()[0], "results": results,
               "after_fix_expectations": checks,
               "all_expectations_met": all(checks.values())}
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    for row in results:
        candles = row["ev-016 claims"].get(CANDLES) or {}
        checkpoints = row["ev-016 claims"].get(CHECKPOINTS) or {}
        print(f"{row['probe']:<34} build={row['build']['exit']} check={row['check']['exit']} "
              f"candles[supported={candles.get('supported')} dual={candles.get('dual')}] "
              f"checkpoints[supported={checkpoints.get('supported')} dual={checkpoints.get('dual')}] "
              f"{row['seconds']}s")
    for name, ok in checks.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    print(f"ALL_EXPECTATIONS_MET={all(checks.values())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
