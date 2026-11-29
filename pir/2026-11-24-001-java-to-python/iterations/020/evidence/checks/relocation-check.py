"""Relocation verification for the round 20 java-baseline delivery.

Round 20 port of the round 19 driver (019/evidence/checks/relocation-check.py,
which covered the real Maven build path; this port re-verifies the delivery
using the already cached, digest-checked artifact).

Run from the repository root:
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/relocation-check.py

Builds a checkout-shaped copy of this workspace under ANOTHER absolute path
(.git, root pom.xml, pyproject.toml, tradepulse-bootstrap with src,
runtime/python including tradepulse_runtime and the .venv, and
pir/2026-11-24-001-java-to-python), then executes, FROM THE COPY'S ROOT and
with the COPY'S OWN venv:

  1. the artifact build/verification (build_java_artifact.py);
  2. the index drift/validation checks (round 19 index checker; when the
     parallel F1 subtask has not delivered it yet the step is recorded as
     INDEX-PENDING and must be redone once it exists);
  3. the two-clone replay (run_java_baseline.py against the copied
     reference.json);

and verifies/prints:
  - every module resolves its root to the COPY root;
  - tradepulse_runtime is imported from INSIDE the copy (the editable
    install's finder records the sender path, so this must be asserted, not
    assumed); the signing module resolves inside the copy as well;
  - the real absolute path and SHA-256 of the JAR actually used.

Then a variant WITHOUT tradepulse-bootstrap/target/ (the sender's legacy
artifact absent) re-runs the build to prove the supported path: the artifact
records legacy_target_jar.status = "absent" and the limitation is printed as
a standalone line, without failing.

The delivered workspace is never written by the copy (its replay redirects
everything into the copy's own tree); this is verified by hashing the
delivered latest.json before and after. The copy is removed afterwards.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE_020 = HERE.parent
# checks -> evidence -> 020 -> iterations -> pir/<batch> -> repository root
REPO_ROOT = EVIDENCE_020.parents[4]

COPY_PARTS = [
    ".git",
    "pom.xml",
    # pyproject.toml lives under runtime/python and comes with that tree
    "tradepulse-bootstrap",
    "runtime/python",
    "pir/2026-11-24-001-java-to-python",
]

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> bool:
    status = "OK " if condition else "BAD"
    if not condition:
        failures.append(label)
    print(f"  [{status}] {label}" + (f" -- {detail}" if detail else ""))
    return condition


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess:
    print(f"  $ (cd {cwd} && {cmd[0]} {cmd[1]} ...)" if len(cmd) > 2
          else f"  $ (cd {cwd} && {' '.join(cmd)})")
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def probe_modules(copy_root: Path, copy_venv: Path, probe_script: Path) -> dict:
    """Import the copy's own modules with the copy's venv and report what
    they resolve to (checked INSIDE the copy's interpreter)."""
    body = f'''
import json, sys
from pathlib import Path
base = Path("{copy_root}") / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline"
sys.path.insert(0, str(base))
import baseline_common as common
import scenario_ingest
import run_java_baseline as replay
import build_java_artifact as build
runtime_file = common.ensure_runtime_on_path()
signing = scenario_ingest.signed_headers
signing_file = Path(sys.modules["tradepulse_runtime.marketdata_collector.signing"].__file__).resolve()
print(json.dumps({{
    "common_root": str(common.ROOT),
    "build_root": str(build.ROOT),
    "java_baseline": str(common.JAVA_BASELINE),
    "runs": str(common.RUNS),
    "harness": str(common.HARNESS),
    "harness_inside_root": common.HARNESS.resolve().is_relative_to(common.ROOT),
    "tradepulse_runtime_file": str(runtime_file),
    "signing_file": str(signing_file),
}}))
'''
    probe_script.write_text(body, encoding="utf-8")
    proc = subprocess.run([str(copy_venv / "bin/python"), "-B", str(probe_script)],
                          cwd=copy_root, capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stdout[-800:])
        print(proc.stderr[-800:], file=sys.stderr)
        return {}
    return json.loads(proc.stdout.strip().splitlines()[-1])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="keep the copy for inspection")
    args = parser.parse_args()

    delivered_latest = EVIDENCE_020 / "java-baseline" / "latest.json"
    delivered_latest_before = sha256_file(delivered_latest)
    delivered_runs_before = sorted(
        p.name for p in (EVIDENCE_020 / "java-baseline" / "runs").glob("run-*"))

    copy_parent = Path(tempfile.mkdtemp(prefix="pir20-relocation-"))
    copy_root = copy_parent / "trade-pulse"
    copy_root.mkdir()
    copy_venv = copy_root / "runtime" / "python" / ".venv"
    print(f"copy root: {copy_root}")
    started = time.time()
    for part in COPY_PARTS:
        source = REPO_ROOT / part
        target = copy_root / part
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, symlinks=True)
        else:
            shutil.copy2(source, target)
        print(f"  copied {part}")

    # 1) module resolution probe, from the copy root with the copy's venv
    print("== 1. module resolution from the copy ==")
    probe_script = copy_parent / "probe_modules.py"
    info = probe_modules(copy_root, copy_venv, probe_script)
    if info:
        check("baseline_common ROOT == copy root", info.get("common_root") == str(copy_root),
              info.get("common_root", ""))
        check("build_java_artifact ROOT == copy root", info.get("build_root") == str(copy_root),
              info.get("build_root", ""))
        check("harness resolves inside the copy", info.get("harness_inside_root") is True,
              info.get("harness", ""))
        check("runs dir inside the copy", str(info.get("runs", "")).startswith(str(copy_root)),
              info.get("runs", ""))
        check("tradepulse_runtime imported from INSIDE the copy",
              str(info.get("tradepulse_runtime_file", "")).startswith(str(copy_root)),
              info.get("tradepulse_runtime_file", ""))
        check("signing module imported from INSIDE the copy",
              str(info.get("signing_file", "")).startswith(str(copy_root)),
              info.get("signing_file", ""))
    else:
        check("module probe ran", False)

    # 2) artifact build/verification with the copy's venv
    print("== 2. artifact build/verification from the copy ==")
    build_script = copy_root / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline/build_java_artifact.py"
    proc = run([str(copy_venv / "bin/python"), "-B", str(build_script)], copy_root)
    check("build exit 0 (legacy target present)", proc.returncode == 0,
          proc.stdout[-300:] + proc.stderr[-300:])
    artifact = json.loads(
        (build_script.parent / "java-artifact.json").read_text(encoding="utf-8")) \
        if proc.returncode == 0 else {}
    check("artifact workspace_root == copy root",
          artifact.get("workspace_root") == str(copy_root),
          str(artifact.get("workspace_root")))
    jar_path = Path(artifact["jar_path"]) if artifact else None
    jar_ok = jar_path and jar_path.is_file()
    check("recorded jar exists at its real absolute path", bool(jar_ok), str(jar_path))
    if jar_ok:
        actual_sha = sha256_file(jar_path)
        check("recorded jar sha256 matches the file",
              actual_sha == artifact["jar_sha256"],
              f"{actual_sha[:16]}... vs {artifact['jar_sha256'][:16]}...")
        print(f"  jar actually used: {jar_path} sha256={artifact['jar_sha256']}")

    # 3) index checks (round 20 index checker; may be INDEX-PENDING while the
    #    parallel index task has not delivered it - the round 19 relocation
    #    already validated the round 19 index from a relocated copy)
    print("== 3. index drift/validation from the copy ==")
    index_checker = copy_root / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/check_evidence_index.py"
    index_readme = copy_root / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/README.md"
    if index_checker.is_file():
        usage_hint = index_readme.read_text(encoding="utf-8") if index_readme.is_file() else ""
        print(f"  index checker present; README first lines: "
              f"{usage_hint[:160]!r}")
        proc = run([str(copy_venv / "bin/python"), "-B", str(index_checker)],
                   copy_root)
        print(f"  checker exit: {proc.returncode}")
        check("index validation exit 0", proc.returncode == 0,
              (proc.stdout[-400:] + proc.stderr[-200:]))
    else:
        print("  INDEX-PENDING: the round 20 index checker does not exist yet "
              "(parallel index task); redo this step with the delivered "
              "relocation-check.py once it exists")

    # 4) two-clone replay from the copy root with the copy's venv
    print("== 4. two-clone replay from the copy ==")
    replay_script = copy_root / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline/run_java_baseline.py"
    proc = run([str(copy_venv / "bin/python"), "-B", str(replay_script),
                "--label", "relocation-copy"], copy_root)
    check("replay exit 0", proc.returncode == 0,
          (proc.stdout[-400:] + proc.stderr[-300:]))
    run_dirs = sorted(
        (copy_root / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline/runs").glob("run-*"))
    if run_dirs:
        results = json.loads((run_dirs[-1] / "results.json").read_text(encoding="utf-8"))
        reference = results.get("comparison", {}).get("reference", {})
        check("replay workspace_root == copy root",
              results.get("workspace_root") == str(copy_root),
              str(results.get("workspace_root")))
        check("copy replay matches the delivered reference",
              reference.get("matches") is True, json.dumps(reference.get("differences"))[:200])
        check("mappings 11/11 PASS",
              sum(1 for m in results.get("mappings", []) if m["status"] == "PASS") == 11)
        used = results.get("artifact_used", {})
        print(f"  jar actually used by the copy replay: {used.get('jar_path')} "
              f"sha256={used.get('jar_sha256')}")
        check("copy replay jar path is real and digest matches",
              used.get("jar_path") and Path(used["jar_path"]).is_file()
              and sha256_file(Path(used["jar_path"])) == used.get("jar_sha256"))
        cleanup = results.get("cleanup", {})
        check("copy replay cleanup confirmed",
              cleanup.get("diagnostic") is None and not cleanup.get("listening_ports"))
        # Round 19 leftover check: only real java processes (comm == "java")
        # whose command line references the run's jar absolute path count;
        # a clean run must report none.
        check("copy replay java_processes_left == []",
              cleanup.get("java_processes_left") == [],
              str(cleanup.get("java_processes_left")))
    check("delivered latest.json untouched by the copy",
          sha256_file(delivered_latest) == delivered_latest_before)
    delivered_runs_after = sorted(
        p.name for p in (EVIDENCE_020 / "java-baseline" / "runs").glob("run-*"))
    check("delivered runs/ untouched by the copy",
          delivered_runs_before == delivered_runs_after)

    # 5) variant without the sender's legacy target jar
    print("== 5. variant without tradepulse-bootstrap/target/ ==")
    legacy_target = copy_root / "tradepulse-bootstrap" / "target"
    hidden = copy_root / "tradepulse-bootstrap" / "target.hidden"
    if legacy_target.is_dir():
        legacy_target.rename(hidden)
    proc = run([str(copy_venv / "bin/python"), "-B", str(build_script)], copy_root)
    check("build exit 0 WITHOUT the legacy target (supported path)",
          proc.returncode == 0, proc.stdout[-300:] + proc.stderr[-300:])
    check("limitation printed as a standalone line",
          "LIMITATION:" in proc.stdout, proc.stdout[:200])
    artifact = json.loads(
        (build_script.parent / "java-artifact.json").read_text(encoding="utf-8")) \
        if proc.returncode == 0 else {}
    check("artifact records legacy_target_jar.status == absent",
          artifact.get("legacy_target_jar", {}).get("status") == "absent",
          json.dumps(artifact.get("legacy_target_jar")))

    elapsed = time.time() - started
    print(f"== relocation summary: failures={len(failures)} elapsed={elapsed:.0f}s ==")
    for failure in failures:
        print(f"RELOCATION FAILURE: {failure}")

    if args.keep:
        print(f"copy kept at {copy_root}")
    else:
        shutil.rmtree(copy_parent, ignore_errors=True)
        check("copy removed", not copy_root.exists())
        if failures:
            print(f"NOTE: failures above were observed; copy was removed anyway")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
