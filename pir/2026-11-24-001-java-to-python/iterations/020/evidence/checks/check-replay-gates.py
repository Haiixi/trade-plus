"""Round 20 port of the round 19 gate verification: the SAME 14 negative and
positive controls through the REAL round 20 entry point.

Run from the repository root:
  flock -w 3600 /tmp/pir20-services.lock runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/check-replay-gates.py \
    [--only case[,case...]]

Every case invokes the real ``run_java_baseline.main()`` against a real
temporary PG16 cluster (real HTTP replay, real cleanup), redirecting runs/,
the success pointer and the reference through the documented
``run_java_baseline.redirect(...)`` entry (never by assigning module
attributes) into a private temp directory. Fault cases inject changes into
the RECORDED observations before judgment; the reference case tampers the
reference file itself before the run. Two artifact-identity cases do NOT
start a cluster: they hand ``--artifact`` a self-consistent record whose
source_tree_digest / classes_digest differs from the fixed baseline identity
and assert the run is rejected before any run directory is created.

Cases and expected outcomes:
  control-normal               -> exit 0, pointer ADVANCED, reference untouched
  reference-changed            -> exit 1, pointer untouched, reference untouched
  drop-mapping-one-clone       -> exit 1, reasons name the missing clone steps
  drop-mapping-both-clones     -> exit 1
  drop-assertions-only         -> exit 1 (steps without assertions)
  drop-steps-only              -> exit 1 (declared steps missing)
  mutate-notification          -> exit 1 (notification assertion + clone diff)
  add-undeclared-step          -> exit 1 (undeclared step)
  artifact-wrong-tree-digest   -> exit 1 BEFORE the cluster (no run dir)
  artifact-wrong-classes       -> exit 1 BEFORE the cluster (no run dir)
  establish-refuse-without-force -> exit 1, pointer untouched, reference
                                   byte-identical, reason refuses overwrite
  establish-force-replaces     -> exit 0, pointer ADVANCED, reference REPLACED

Round 20 additions to the judged surface (order contracts, required
identity facts, final notifications) are exercised implicitly by every
replaying case: a passing case must also observe the three identity facts
and record exactly the two expected final notifications per clone, and the
tampered-reference cases prove the round 20 reference entries (including
final-notifications) keep their discriminating power.

The script exits non-zero when any case deviates from its expectation.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASELINE = HERE.parent / "java-baseline"
sys.path.insert(0, str(BASELINE))

import baseline_common as common  # noqa: E402
import run_java_baseline as replay  # noqa: E402

LOGOUT_ALL = "POST /api/v1/auth/logout-all"
LOGOUT = "POST /api/v1/auth/logout"


def _expect(**kwargs) -> dict:
    defaults = {"exit": 1, "pointer": "hold", "reference_unchanged": True}
    defaults.update(kwargs)
    return defaults


CASES = [
    dict(name="control-normal",
         expect=_expect(exit=0, pointer="advance")),
    dict(name="reference-changed", tamper=True,
         expect=_expect(reason_contains="reference")),
    dict(name="drop-mapping-one-clone", faults=[f"drop-steps={LOGOUT_ALL}@clone-b"],
         expect=_expect(reason_contains="clone-b missing steps")),
    dict(name="drop-mapping-both-clones", faults=[f"drop-steps={LOGOUT_ALL}@both"],
         expect=_expect(reason_contains="clone-a missing steps")),
    dict(name="drop-assertions-only", faults=[f"drop-assertions={LOGOUT}@clone-b"],
         expect=_expect(reason_contains="without any assertion")),
    dict(name="drop-steps-only", faults=[f"drop-steps={LOGOUT}@clone-a"],
         expect=_expect(reason_contains="clone-a missing steps")),
    dict(name="mutate-notification", faults=["mutate-notification=m02@clone-a"],
         expect=_expect(reason_contains="assertions failed")),
    dict(name="add-undeclared-step", faults=[f"add-step={LOGOUT_ALL}@clone-a"],
         expect=_expect(reason_contains="unexpected steps")),
    # A decoy: a NON-java process whose command line merely mentions the jar
    # path must NOT fail the run (the old pgrep -f check misfired exactly
    # like this).
    dict(name="decoy-process", decoy=True,
         expect=_expect(exit=0, pointer="advance")),
    dict(name="establish-refuse-without-force", tamper=True,
         extra_argv=["--establish-reference"],
         expect=_expect(reason_contains="refusing to overwrite")),
    dict(name="establish-force-replaces", tamper=True,
         extra_argv=["--establish-reference", "--force"],
         expect=_expect(exit=0, pointer="advance", reference_unchanged=False)),
]


def digest_of(path: Path) -> str:
    if not path.exists():
        return "absent"
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def tamper_reference(source: Path, target: Path) -> None:
    """Reviewer-equivalent history change: m01's missingBarsIn72h 864 -> 863
    in the stored reference steps (both clones, both contracts)."""
    data = json.loads(source.read_text(encoding="utf-8"))
    changed = 0
    for entry in data.get("steps", []):
        body = entry.get("step", {}).get("response", {}).get("body", {})
        if entry.get("step", {}).get("id") == "m01" and isinstance(body.get("items"), list):
            for item in body["items"]:
                if item.get("missingBarsIn72h") == 864:
                    item["missingBarsIn72h"] = 863
                    changed += 1
    assert changed == 4, f"expected to change m01 items on both clones, changed {changed}"
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def no_leaked_resources() -> list[str]:
    problems = []
    # Same precise rule as the replay entry: only real Java processes whose
    # command line references the baseline jar's absolute path.
    artifact = json.loads((BASELINE / "java-artifact.json").read_text(encoding="utf-8"))
    java_left = common.java_processes_running_with(artifact["jar_path"])
    if java_left:
        problems.append(f"java processes left: {java_left[:3]}")
    leaked = sorted(Path(tempfile.gettempdir()).glob("pir11_work_*"))
    if leaked:
        problems.append(f"leaked workdirs: {[str(p) for p in leaked[:3]]}")
    return problems


def run_case(spec: dict, delivered_reference: Path, work: Path) -> dict:
    name = spec["name"]
    runs = work / "runs"
    runs.mkdir()
    reference = work / "reference.json"
    shutil.copyfile(delivered_reference, reference)
    if spec.get("tamper"):
        tamper_reference(delivered_reference, reference)

    # THE documented redirection entry (see redirect-demo.py): never assign
    # module attributes.
    replay.redirect(runs_dir=runs, latest_json=work / "latest.json",
                    reference_json=reference)

    pointer_before = digest_of(work / "latest.json")
    reference_before = digest_of(reference)
    sys.argv = [str(BASELINE / "run_java_baseline.py"), "--label", f"gate-{name}"]
    for extra in spec.get("extra_argv", []):
        sys.argv.append(extra)
    for fault_spec in spec.get("faults", []):
        sys.argv.extend(["--fault", fault_spec])
    decoy = None
    started = time.time()
    try:
        if spec.get("decoy"):
            # A non-java process whose argv merely MENTIONS the jar path -
            # the exact shape that made the old filename substring check
            # misfire. `sh -c 'sleep 300' <jar>` keeps the jar path in the
            # command line for the whole replay (sleep itself would reject
            # a second "interval" argument and exit immediately).
            jar_path = str(Path(json.loads(
                (BASELINE / "java-artifact.json").read_text(encoding="utf-8")
            )["jar_path"]).resolve())
            decoy = subprocess.Popen(["sh", "-c", "sleep 300", jar_path])
        rc = replay.main()
    finally:
        if decoy is not None:
            decoy.kill()
            decoy.wait()
    elapsed = time.time() - started
    pointer_after = digest_of(work / "latest.json")
    reference_after = digest_of(reference)

    outcome: dict = {"case": name, "exit": rc, "elapsed_s": round(elapsed, 1),
                     "pointer_before": pointer_before, "pointer_after": pointer_after,
                     "reference_before": reference_before, "reference_after": reference_after}
    run_dirs = sorted(runs.glob("run-*"))
    if run_dirs:
        results = json.loads((run_dirs[-1] / "results.json").read_text(encoding="utf-8"))
        outcome["failure_reasons"] = results.get("failure_reasons", [])[:6]
        outcome["mappings_pass"] = sum(
            1 for row in results.get("mappings", []) if row["status"] == "PASS")
        outcome["assertions_failed"] = sum(
            row["assertions"]["failed"] for row in results.get("mappings", []))
        cleanup = results.get("cleanup", {})
        outcome["java_processes_left"] = cleanup.get("java_processes_left", [])
        outcome["cleanup_ok"] = (cleanup.get("diagnostic") is None
                                 and not cleanup.get("listening_ports")
                                 and not cleanup.get("java_processes_left")
                                 and not cleanup.get("leaked_workdirs"))
        outcome["reference"] = results.get("comparison", {}).get("reference", {})
    outcome["leaks_after"] = no_leaked_resources()
    return outcome


def run_artifact_identity_cases(work_root: Path, delivered_artifact: Path) -> list[dict]:
    """Broken or wrong artifact records must be rejected by main() BEFORE any
    cluster or run directory is created, with a clean ``artifact rejected:``
    line and NO traceback."""
    outcomes = []

    def wrong_field(field: str):
        def mutate(data: dict, work: Path) -> None:
            data[field] = "0" * 64
        return mutate

    def corrupt_jar(data: dict, work: Path) -> None:
        # A byte-level self-consistent record whose jar is not a jar at all:
        # the identity check must turn the unreadable zip into a clean
        # rejection, not an uncaught traceback.
        not_jar = work / "not-a-jar.bin"
        not_jar.write_bytes(b"this is not a zip file\n")
        data["jar_path"] = str(not_jar.resolve())
        data["jar_sha256"] = hashlib.sha256(not_jar.read_bytes()).hexdigest()

    cases = [
        ("artifact-wrong-tree-digest", wrong_field("source_tree_digest")),
        ("artifact-wrong-classes", wrong_field("classes_digest")),
        ("artifact-corrupt-jar", corrupt_jar),
    ]
    for case, mutate in cases:
        work = work_root / case
        runs = work / "runs"
        runs.mkdir(parents=True)
        bad = work / "java-artifact.json"
        data = json.loads(delivered_artifact.read_text(encoding="utf-8"))
        mutate(data, work)
        assert data != json.loads(delivered_artifact.read_text(encoding="utf-8")), \
            f"{case}: the record mutation had no effect"
        bad.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

        replay.redirect(runs_dir=runs, latest_json=work / "latest.json")
        stderr = io.StringIO()
        sys.argv = [str(BASELINE / "run_java_baseline.py"),
                    "--artifact", str(bad), "--label", f"gate-{case}"]
        with contextlib.redirect_stderr(stderr):
            rc = replay.main()
        stderr_text = stderr.getvalue()
        run_dirs = sorted(runs.glob("run-*"))
        outcome = {
            "case": case, "exit": rc, "cluster_started": bool(run_dirs),
            "stderr_head": stderr_text.strip().splitlines()[:2],
            "traceback_printed": "Traceback" in stderr_text,
            "leaks_after": no_leaked_resources(),
        }
        outcomes.append(outcome)
        print(json.dumps(outcome, ensure_ascii=False))
    return outcomes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", default=None, help="comma-separated case names")
    args = parser.parse_args()
    selected = set(args.only.split(",")) if args.only else None

    delivered_reference = BASELINE / "reference.json"
    delivered_artifact = BASELINE / "java-artifact.json"
    if not delivered_reference.is_file():
        print(f"missing {delivered_reference}; run the replay once with "
              "--establish-reference first", file=sys.stderr)
        return 2

    work_root = Path(tempfile.mkdtemp(prefix="pir19-gates-"))
    outcomes = []
    try:
        if not selected or "artifact" in selected:
            for outcome in run_artifact_identity_cases(work_root, delivered_artifact):
                outcomes.append((outcome, _expect(
                    exit=1, reason_contains=None)))
                problems = outcome.get("leaks_after", [])
                if problems:
                    print(f"LEAK after artifact case: {problems}", file=sys.stderr)
        for spec in CASES:
            if selected and spec["name"] not in selected:
                continue
            work = work_root / spec["name"]
            work.mkdir()
            outcome = run_case(spec, delivered_reference, work)
            outcomes.append((outcome, spec["expect"]))
            print(json.dumps(outcome, ensure_ascii=False))
            problems = outcome.get("leaks_after", [])
            if problems:
                print(f"LEAK after {spec['name']}: {problems}", file=sys.stderr)
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    failures = []
    for outcome, expect in outcomes:
        if outcome.get("case", "").startswith("artifact-"):
            if outcome["exit"] == 0:
                failures.append(f"{outcome['case']}: accepted a wrong-identity artifact")
            if outcome.get("cluster_started"):
                failures.append(f"{outcome['case']}: a run directory was created; "
                                "the identity gate must fire before the cluster")
            if outcome.get("traceback_printed"):
                failures.append(f"{outcome['case']}: rejected with a traceback instead "
                                f"of a clean message: {outcome.get('stderr_head')}")
            if outcome.get("case") == "artifact-corrupt-jar":
                if not any(line.startswith("artifact rejected") for line
                           in outcome.get("stderr_head", [])):
                    failures.append(f"{outcome['case']}: no clean 'artifact rejected' "
                                    f"line: {outcome.get('stderr_head')}")
            elif not any("identity" in line for line in outcome.get("stderr_head", [])):
                failures.append(f"{outcome['case']}: rejection does not mention "
                                f"identity: {outcome.get('stderr_head')}")
            if outcome.get("leaks_after"):
                failures.append(f"{outcome['case']}: leaks {outcome['leaks_after']}")
            continue
        if "reason_contains" in (expect or {}) and "case" in outcome:
            wanted = expect["reason_contains"]
            if wanted:
                reasons = " | ".join(outcome.get("failure_reasons", []))
                if wanted not in reasons:
                    failures.append(f"{outcome['case']}: no reason contains {wanted!r}; "
                                    f"reasons: {reasons[:300]}")
        if outcome["exit"] != expect["exit"]:
            failures.append(f"{outcome['case']}: exit {outcome['exit']} != {expect['exit']}")
        pointer_moved = outcome["pointer_after"] != outcome["pointer_before"]
        if expect["pointer"] == "advance" and not pointer_moved:
            failures.append(f"{outcome['case']}: pointer did not advance")
        if expect["pointer"] == "hold" and pointer_moved:
            failures.append(f"{outcome['case']}: pointer moved on a failing run")
        reference_moved = outcome["reference_after"] != outcome["reference_before"]
        if expect["reference_unchanged"] and reference_moved:
            failures.append(f"{outcome['case']}: reference file was rewritten by the run")
        if not expect["reference_unchanged"] and not reference_moved:
            failures.append(f"{outcome['case']}: reference was expected to be replaced")
        if outcome.get("cleanup_ok") is False:
            failures.append(f"{outcome['case']}: cleanup not confirmed")
        if outcome.get("leaks_after"):
            failures.append(f"{outcome['case']}: leaks {outcome['leaks_after']}")
        if expect["exit"] == 0:
            if outcome.get("mappings_pass") != 11:
                failures.append(f"{outcome['case']}: mappings_pass "
                                f"{outcome.get('mappings_pass')} != 11")
            if outcome.get("reference", {}).get("matches") not in (None, True):
                # establish-force replaces the reference with this run, so the
                # compare section still reports against the OLD copy... it is
                # present/matches for plain control runs; for the force case
                # matches is not meaningful.
                if outcome["case"] != "establish-force-replaces":
                    failures.append(f"{outcome['case']}: reference did not match")

    print(f"cases={len(outcomes)} failures={len(failures)}")
    for failure in failures:
        print(f"GATE FAILURE: {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
