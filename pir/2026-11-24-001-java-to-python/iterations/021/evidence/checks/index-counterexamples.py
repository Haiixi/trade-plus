"""Re-run the round 20 reviewer's two attribution counterexamples against the
FIXED round 21 tools, plus the round 21 additionals, on disposable copies.

Run from the repository root:
    runtime/python/.venv/bin/python -B \\
        pir/2026-11-24-001-java-to-python/iterations/021/evidence/checks/index-counterexamples.py

Samples (every mutation happens in a temp copy; nothing in the repository is
modified):

  java_only            review sample 1: every Python backend deleted from the
                       marketdata pointer results.  Expected under fix 1:
                       the stale delivered index is REJECTED (stored
                       dual_verified no longer derivable, checker exit 1);
                       the rebuilt index downgrades (build/check exit 0,
                       clones_ok=false, instruments dual_verified=false,
                       dual_count 2) while the java-only entry keeps the rows
                       measured.
  matrix_link          review sample 2: the checkpoint input-matrix scenario
                       additionally registered for POST .../crypto/candles.
                       Expected under fix 2: the rebuilt support claim is
                       voided with a locatable "attribution check" reason
                       (build/check exit 0 on the honestly rebuilt index)
                       while /checkpoints keeps the same scenario.
  matrix_forged_index  the same misattribution ALSO written into the stored
                       index (self-consistent forgery: mapping_support item +
                       stored mapping_support_status).  Expected: checker
                       exit 1 - the recomputed attribution cannot support the
                       forged cell.
  missing_java         the java instance removed from the marketdata results:
                       the java-only entry loses its gates as well, so the
                       stale index (rows still measured) is rejected.
  phantom_instance     clone-python removed from ``backends`` while
                       ``replayed_on`` still lists it: phantom instance, dual
                       gates voided, stale index rejected.
  backends_missing     the whole ``backends`` declaration removed: the
                       fallback counts every clone as java only, the dual
                       entry's python requirement is unmeetable, stale index
                       rejected.
  zero_observation     clone-python keeps its instance but its instruments
                       assertion is flipped to FAIL: the dual gate voids on
                       the zero-observation instance, stale index rejected.
  matrix_reversed      review rework probe V1: the same misattributed matrix
                       scenario with require_all REVERSED (rc=0 first).  The
                       attribution verdict is order-invariant -> voided.
  matrix_duplicated    review rework probe V4: duplicated markers.  Verdict
                       is duplicate-invariant -> voided.
  dual_java_side_only  review rework probe P2a: the checkpoints scenario
                       group reduced to one Java-side marker while dual stays
                       true -> single-end (measured) support kept, dual
                       downgraded with a dual-coverage reason.
  dual_python_side_only  the python-side mirror of P2a.
  dual_joint_only      review rework probe P2b: the joint matrix markers
                       alone keep supporting dual (a joint marker attests
                       both ends by its own text).

Exit 0 when every sample behaved as expected.
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CHECKS = Path(__file__).resolve().parent
EVIDENCE = CHECKS.parent
BATCH = EVIDENCE.parents[2]
REPO = BATCH.parents[1]
BATCH_REL = BATCH.relative_to(REPO)
INDEX_REL = BATCH_REL / "iterations/021/evidence/index"
MARKETDATA_REL = BATCH_REL / "iterations/020/evidence/marketdata-read"
CANDLES = "POST /internal/v1/marketdata/crypto/candles"
CHECKPOINTS = "POST /internal/v1/marketdata/crypto/checkpoints"
INSTRUMENTS = (
    "GET /api/v1/marketdata/instruments",
    "GET /api/v1/marketdata/instruments/{instrumentId}",
)

failures: "list[str]" = []


def read_json(path: Path):
    return json.loads(path.read_bytes())


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def run_tool(workspace: Path, tool_rel: Path, *argv: str) -> "tuple[int, str]":
    tool = workspace / tool_rel
    result = subprocess.run([sys.executable, "-B", str(tool), *argv], cwd=workspace,
                            capture_output=True, text=True, check=False)
    first = (result.stdout.strip().splitlines() or ["<no output>"])[0]
    if result.returncode != 0 and not result.stdout.strip() and result.stderr.strip():
        first = "STDERR: " + result.stderr.strip().splitlines()[-1][:200]
    return result.returncode, first


def workspace_copy() -> Path:
    workspace = Path(tempfile.mkdtemp(prefix="pir21-counterexample-"))
    for directory in (BATCH_REL, Path("tradepulse-bootstrap/src"),
                      Path("runtime/python/tradepulse_runtime"),
                      Path("runtime/python/tests")):
        shutil.copytree(REPO / directory, workspace / directory,
                        ignore=shutil.ignore_patterns("__pycache__"))
    return workspace


def marketdata_results_path(workspace: Path) -> Path:
    market = workspace / MARKETDATA_REL
    latest = read_json(market / "latest.json")
    return market / latest["results"]


def check(label: str, condition: bool, detail: str = "") -> None:
    status = "PASS" if condition else "FAIL"
    print(f"    [{status}] {label}" + (f" -- {detail}" if detail else ""))
    if not condition:
        failures.append(label)


def report_entry(index: dict, name: str) -> dict:
    return next(row for row in index["evidence_register"] if row["id"] == name)


def rebuild_and_validate(workspace: Path) -> "tuple[int, int, dict]":
    build_code, build_first = run_tool(workspace, INDEX_REL / "build_evidence_index.py")
    check_code, check_first = run_tool(workspace, INDEX_REL / "check_evidence_index.py",
                                       str(INDEX_REL / "evidence-index.json"))
    print(f"    rebuild: exit={build_code} {build_first[:120]}")
    print(f"    rebuilt checker: exit={check_code} {check_first[:120]}")
    index = read_json(workspace / INDEX_REL / "evidence-index.json")
    return build_code, check_code, index


def stale_checker(workspace: Path) -> "tuple[int, str]":
    return run_tool(workspace, INDEX_REL / "check_evidence_index.py",
                    str(INDEX_REL / "evidence-index.json"))


def examine() -> None:
    # ---- review sample 1: java-only marketdata results --------------------
    print("== java_only (review sample 1, fix 1) ==")
    workspace = workspace_copy()
    try:
        results_path = marketdata_results_path(workspace)
        capture = read_json(results_path)
        del capture["backends"]["clone-python"]
        capture["assertions"] = [a for a in capture["assertions"] if a["clone"] != "clone-python"]
        for mapping in capture["mappings"]:
            mapping["steps"] = [s for s in mapping["steps"] if s["backend"] != "clone-python"]
            mapping["replayed_on"] = [b for b in mapping["replayed_on"] if b != "clone-python"]
            mapping.get("coverage", {}).pop("clone-python", None)
        write_json(results_path, capture)

        stale_code, stale_first = stale_checker(workspace)
        print(f"    stale index checker: exit={stale_code} {stale_first[:120]}")
        check("stale delivered index rejected (stored dual_verified no longer derivable)",
              stale_code == 1)
        build_code, check_code, index = rebuild_and_validate(workspace)

        dual_entry = report_entry(index, "ev-020-marketdata-read-dual")
        java_entry = report_entry(index, "ev-020-marketdata-read-java")
        instruments = {m["key"]: m["dual_verified"] for m in index["mappings"] if m["key"] in INSTRUMENTS}
        measured = {m["key"]: m["status"] for m in index["mappings"] if m["key"] in INSTRUMENTS}
        check("build/check exit 0 on the honestly rebuilt (downgraded) index",
              build_code == 0 and check_code == 0)
        check("dual entry clones_ok=false", dual_entry["pointer_gate"]["clones_ok"] is False)
        check("dual entry missing_backend_kinds=['python']",
              dual_entry["pointer_gate"].get("missing_backend_kinds") == ["python"])
        check("ev-020-dual gates voided (clones_ok=false)", dual_entry["pointer_gate"]["clones_ok"] is False)
        check("instruments GETs keep dual via the 021 entries (their rows list "
              "ev-021-marketdata-candles-dual)", set(instruments.values()) == {True})
        check("instruments GETs stay measured (java-only entry keeps its gates)",
              set(measured.values()) == {"measured"} and java_entry["pointer_gate"]["clones_ok"] is True)
        check("summary dual unchanged at 5 (020 instruments duals are backed by the "
              "021 pointer in the real repo)", index["summary"]["dual_verified"] == 5)
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    # ---- fix 1 on the ROUND 021 pointer: python instances removed --------
    print("== missing_python_021 (fix 1 on ev-021-marketdata-candles-dual) ==")
    workspace = workspace_copy()
    try:
        results_path = workspace / BATCH_REL / "iterations/021/evidence/marketdata-candles" \
            / read_json(workspace / BATCH_REL / "iterations/021/evidence/marketdata-candles/latest.json")["results"]
        capture = read_json(results_path)
        del capture["backends"]["clone-python"]
        capture["assertions"] = [a for a in capture["assertions"] if a["clone"] != "clone-python"]
        for mapping in capture["mappings"]:
            mapping["steps"] = [s for s in mapping["steps"] if s["backend"] != "clone-python"]
            mapping["replayed_on"] = [b for b in mapping["replayed_on"] if b != "clone-python"]
            mapping.get("coverage", {}).pop("clone-python", None)
        write_json(results_path, capture)
        stale_code, stale_first = stale_checker(workspace)
        print(f"    stale index checker: exit={stale_code} {stale_first[:120]}")
        check("stale delivered index rejected", stale_code == 1)
        build_code, check_code, index = rebuild_and_validate(workspace)
        dual_entry = report_entry(index, "ev-021-marketdata-candles-dual")
        candles_get_row = next(m for m in index["mappings"]
                               if m["key"] == "GET /api/v1/marketdata/candles")
        crypto_row = next(m for m in index["mappings"] if m["key"] == CANDLES)
        check("rebuilt index consistent (build/check exit 0)",
              build_code == 0 and check_code == 0)
        check("021 dual entry gates voided (candles GET loses dual, stays measured via java entry)",
              dual_entry["pointer_gate"]["clones_ok"] is False
              and candles_get_row["dual_verified"] is False
              and candles_get_row["status"] == "measured"
              and crypto_row["dual_verified"] is True)
        check("instruments GETs keep their 020 dual (other pointer untouched)",
              next(m for m in index["mappings"]
                   if m["key"] == "GET /api/v1/marketdata/instruments")["dual_verified"] is True)
        check("summary dual downgraded 5 -> 4", index["summary"]["dual_verified"] == 4)
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    # ---- review sample 2: matrix scenario registered for candles ----------
    print("== matrix_link (review sample 2, fix 2) ==")
    workspace = workspace_copy()
    try:
        register_path = workspace / INDEX_REL / "annotations/evidence-register.json"
        register = read_json(register_path)
        record = next(e for e in register["entries"] if e["id"] == "ev-016-probe-checkpoints")
        support = next(row for row in record["mapping_support"] if row["mapping"] == CHECKPOINTS)
        matrix = next(s for s in support["scenarios"] if s["id"] == "input-matrix-parity")
        record["excluded_mappings"] = []
        record["mapping_support"].append({"mapping": CANDLES, "dual": True, "scenarios": [matrix]})
        write_json(register_path, register)

        build_code, check_code, index = rebuild_and_validate(workspace)
        claim = report_entry(index, "ev-016-probe-checkpoints")["mapping_support_status"][CANDLES]
        checkpoints_claim = report_entry(index, "ev-016-probe-checkpoints"
                                         )["mapping_support_status"][CHECKPOINTS]
        candles_row = next(m for m in index["mappings"] if m["key"] == CANDLES)
        check("build/check exit 0 on the honestly rebuilt index",
              build_code == 0 and check_code == 0)
        check("matrix scenario claim for candles is voided", claim["supported"] is False)
        check("the void reason locates the attribution chain",
              any("attribution check" in reason for reason in claim.get("failed", [])),
              "; ".join(claim.get("failed", []))[:200])
        check("the same scenario keeps supporting /checkpoints",
              checkpoints_claim["supported"] is True)
        check("candles row keeps measured+dual from the ingest-suite entries",
              candles_row["status"] == "measured" and candles_row["dual_verified"] is True)
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

    # ---- order/duplicate invariance + dual side coverage ------------------
    import copy as _copy
    for sample_name, scenario_builder in (
            ("matrix_reversed (review V1)", lambda m: {**m, "require_all": list(reversed(m["require_all"]))}),
            ("matrix_duplicated (review V4)", lambda m: {**m, "require_all": ["rc=0", "matrix parity=True mismatches=[]", "matrix parity=True mismatches=[]"]})):
        print(f"== {sample_name} ==")
        workspace = workspace_copy()
        try:
            register_path = workspace / INDEX_REL / "annotations/evidence-register.json"
            register = read_json(register_path)
            record = next(e for e in register["entries"] if e["id"] == "ev-016-probe-checkpoints")
            support = next(row for row in record["mapping_support"] if row["mapping"] == CHECKPOINTS)
            matrix = next(s for s in support["scenarios"] if s["id"] == "input-matrix-parity")
            record["excluded_mappings"] = []
            record["mapping_support"].append({"mapping": CANDLES, "dual": True,
                                              "scenarios": [scenario_builder(copy.deepcopy(matrix))]})
            write_json(register_path, register)
            build_code, check_code, index = rebuild_and_validate(workspace)
            claim = report_entry(index, "ev-016-probe-checkpoints")["mapping_support_status"][CANDLES]
            checkpoints_claim = report_entry(index, "ev-016-probe-checkpoints"
                                             )["mapping_support_status"][CHECKPOINTS]
            check("build/check exit 0 on the honestly rebuilt index",
                  build_code == 0 and check_code == 0)
            check("the reordered/duplicated marker claim is voided", claim["supported"] is False)
            check("attribution is order/duplicate invariant (same reason family)",
                  any("attribution check" in reason for reason in claim.get("failed", [])),
                  "; ".join(claim.get("failed", []))[:160])
            check("/checkpoints keeps the same scenario group",
                  checkpoints_claim["supported"] is True and checkpoints_claim["dual"] is True)
        finally:
            shutil.rmtree(workspace, ignore_errors=True)

    for sample_name, scenarios, expect_dual in (
            ("dual_java_side_only (review P2a)",
             [{"id": "java-only-obs", "require_all": ["[PASS] java identifier BINANCE/SPOT status | 200"]}],
             False),
            ("dual_python_side_only",
             [{"id": "python-only-obs", "require_all": ["[PASS] python identifier BINANCE/SPOT status | 200"]}],
             False),
            ("dual_joint_only (review P2b, stays accepted)",
             [{"id": "matrix-only", "require_all": ["matrix parity=True", "rc=0"]}],
             True)):
        print(f"== {sample_name} ==")
        workspace = workspace_copy()
        try:
            register_path = workspace / INDEX_REL / "annotations/evidence-register.json"
            register = read_json(register_path)
            record = next(e for e in register["entries"] if e["id"] == "ev-016-probe-checkpoints")
            item = next(r for r in record["mapping_support"] if r["mapping"] == CHECKPOINTS)
            item["scenarios"] = copy.deepcopy(scenarios)
            write_json(register_path, register)
            build_code, check_code, index = rebuild_and_validate(workspace)
            claim = report_entry(index, "ev-016-probe-checkpoints")["mapping_support_status"][CHECKPOINTS]
            checkpoints_row = next(m for m in index["mappings"] if m["key"] == CHECKPOINTS)
            check("build/check exit 0 on the honestly rebuilt index",
                  build_code == 0 and check_code == 0)
            check(f"supported stays True with dual={expect_dual}",
                  claim["supported"] is True and claim["dual"] is expect_dual,
                  f"supported={claim['supported']} dual={claim['dual']}")
            if not expect_dual:
                check("the single-side reason locates the coverage gap",
                      any("dual coverage" in reason for reason in claim.get("failed", [])),
                      "; ".join(claim.get("failed", []))[:160])
                check("the single-end measured support is retained",
                      checkpoints_row["status"] == "measured")
            else:
                check("the joint-marker dual claim keeps the row dual",
                      checkpoints_row["status"] == "measured"
                      and checkpoints_row["dual_verified"] is True)
        finally:
            shutil.rmtree(workspace, ignore_errors=True)

    # ---- matrix misattribution ALSO forged into the stored index ----------
    print("== matrix_forged_index (self-consistent forgery) ==")
    doc = copy.deepcopy(read_json(REPO / INDEX_REL / "evidence-index.json"))
    record = next(e for e in doc["evidence_register"] if e["id"] == "ev-016-probe-checkpoints")
    support = next(row for row in record["mapping_support"] if row["mapping"] == CHECKPOINTS)
    matrix = next(s for s in support["scenarios"] if s["id"] == "input-matrix-parity")
    record["covers"].append(CANDLES)
    record["mapping_support"].append({"mapping": CANDLES, "dual": True, "scenarios": [matrix]})
    record["mapping_support_status"][CANDLES] = {"supported": True, "dual": True,
                                                 "scenarios": ["input-matrix-parity"]}
    with tempfile.TemporaryDirectory(prefix="pir21-forged-") as tmp:
        forged = Path(tmp) / "evidence-index.json"
        forged.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        result = subprocess.run([sys.executable, "-B",
                                 str(REPO / INDEX_REL / "check_evidence_index.py"), str(forged)],
                                cwd=REPO, capture_output=True, text=True, check=False)
        first = (result.stdout.strip().splitlines() or ["<no output>"])[0]
        print(f"    checker on forged index: exit={result.returncode} {first[:160]}")
        check("self-consistent forged support cell rejected (recomputed attribution says no)",
              result.returncode == 1)

    # ---- fix 1 variants on the pointer results ---------------------------
    variants = {
        "missing_java": _drop_java,
        "phantom_instance": _phantom,
        "backends_missing": _drop_backends,
        "zero_observation": _zero_observation,
    }
    expected_cause = {
        "missing_java": "required backend kinds ['java', 'python'] lack any instance",
        "phantom_instance": "phantom",
        "backends_missing": "lack any instance",
        "zero_observation": "step/passed assertion",
    }
    for name, mutate in variants.items():
        print(f"== {name} (fix 1 variant) ==")
        workspace = workspace_copy()
        try:
            results_path = marketdata_results_path(workspace)
            capture = read_json(results_path)
            mutate(capture)
            write_json(results_path, capture)
            stale_code, stale_first = stale_checker(workspace)
            print(f"    stale index checker: exit={stale_code} {stale_first[:120]}")
            build_code, check_code, index = rebuild_and_validate(workspace)
            dual_entry = report_entry(index, "ev-020-marketdata-read-dual")
            instruments = {m["key"]: m["dual_verified"] for m in index["mappings"]
                           if m["key"] in INSTRUMENTS}
            gate_text = json.dumps(dual_entry["pointer_gate"], ensure_ascii=False)
            notes_text = str(dual_entry.get("notes", ""))
            check("stale delivered index rejected", stale_code == 1)
            check("rebuilt index consistent (build/check exit 0)",
                  build_code == 0 and check_code == 0)
            if name == "zero_observation":
                # instances stay complete here; the void is PER MAPPING (the
                # python instance has no step/passed assertion), so
                # clones_ok legitimately stays true.
                check("ev-020-dual per-mapping gates voided (instruments gates false)",
                      all(dual_entry["pointer_gate"]["gate"][k] is False for k in INSTRUMENTS))
            else:
                check("ev-020-dual entry gates voided (clones_ok=false)",
                      dual_entry["pointer_gate"]["clones_ok"] is False)
            check("instruments rows keep dual via the 021 entries",
                  set(instruments.values()) == {True})
            check(f"reason mentions the {name} cause",
                  expected_cause[name] in gate_text or expected_cause[name] in notes_text)
        finally:
            shutil.rmtree(workspace, ignore_errors=True)


def _drop_java(capture: dict) -> None:
    del capture["backends"]["clone-java"]
    capture["assertions"] = [a for a in capture["assertions"] if a["clone"] != "clone-java"]
    for mapping in capture["mappings"]:
        mapping["steps"] = [s for s in mapping["steps"] if s["backend"] != "clone-java"]
        mapping["replayed_on"] = [b for b in mapping["replayed_on"] if b != "clone-java"]
        mapping.get("coverage", {}).pop("clone-java", None)


def _phantom(capture: dict) -> None:
    del capture["backends"]["clone-python"]
    capture["assertions"] = [a for a in capture["assertions"] if a["clone"] != "clone-python"]
    for mapping in capture["mappings"]:
        mapping["steps"] = [s for s in mapping["steps"] if s["backend"] != "clone-python"]
        mapping.get("coverage", {}).pop("clone-python", None)
        # replayed_on KEEPS listing clone-python -> phantom instance


def _drop_backends(capture: dict) -> None:
    capture.pop("backends", None)
    capture["clones"] = ["clone-java"]


def _zero_observation(capture: dict) -> None:
    for assertion in capture["assertions"]:
        if assertion["clone"] == "clone-python":
            assertion["result"] = "FAIL"


if __name__ == "__main__":
    examine()
    print()
    if failures:
        print(f"AFTER-FIX COUNTEREXAMPLES: {len(failures)} unexpected result(s)")
        for f in failures:
            print(f"  - {f}")
        raise SystemExit(1)
    print("AFTER-FIX COUNTEREXAMPLES: every sample rejected or downgraded as expected")
    raise SystemExit(0)
