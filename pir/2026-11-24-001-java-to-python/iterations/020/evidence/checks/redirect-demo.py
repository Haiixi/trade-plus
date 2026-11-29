"""Minimal demonstration of the documented redirection entry point (round 20
port of the round 19 driver, now against the round 20 java-baseline and its
pir20 reference format).

Run from the repository root:
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/redirect-demo.py

Equivalent drivers (reviewers reproducing the round 18 findings against the
fixed version) must redirect outputs through
``run_java_baseline.redirect(runs_dir=..., latest_json=..., reference_json=...)``
and then call ``main()``. This script demonstrates exactly that against a
REAL temporary PG16 cluster:

  1. copy the delivered reference.json and tamper it (m01 missingBarsIn72h
     864 -> 863, the reviewer's changed-history input);
  2. redirect() everything into a private temp directory (the tampered copy
     becomes the reference the run is compared against);
  3. call the real main() with no faults.

Expected: exit 1 (the fresh observation differs from the tampered reference),
no success pointer written, the tampered reference file byte-identical after
the run, cleanup confirmed. The script exits non-zero otherwise.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASELINE = HERE.parent / "java-baseline"
sys.path.insert(0, str(BASELINE))

import run_java_baseline as replay  # noqa: E402


def digest_of(path: Path) -> str:
    if not path.exists():
        return "absent"
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def main() -> int:
    delivered_reference = BASELINE / "reference.json"
    work = Path(tempfile.mkdtemp(prefix="pir20-redirect-demo-"))
    try:
        runs = work / "runs"
        runs.mkdir()
        reference = work / "reference.json"
        shutil.copyfile(delivered_reference, reference)
        # The reviewer's history change, applied to the reference copy.
        data = json.loads(reference.read_text(encoding="utf-8"))
        changed = 0
        for entry in data.get("steps", []):
            body = entry.get("step", {}).get("response", {}).get("body", {})
            if entry.get("step", {}).get("id") == "m01" and isinstance(body.get("items"), list):
                for item in body["items"]:
                    if item.get("missingBarsIn72h") == 864:
                        item["missingBarsIn72h"] = 863
                        changed += 1
        assert changed == 4, changed
        reference.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

        latest = work / "latest.json"
        # THE documented entry point - no module attribute assignments.
        replay.redirect(runs_dir=runs, latest_json=latest, reference_json=reference)
        reference_before = digest_of(reference)
        sys.argv = [str(BASELINE / "run_java_baseline.py"),
                    "--label", "redirect-demo-tampered-reference"]
        rc = replay.main()
        reference_after = digest_of(reference)

        results = json.loads((sorted(runs.glob("run-*"))[-1] / "results.json")
                             .read_text(encoding="utf-8"))
        summary = {
            "exit": rc,
            "pointer": digest_of(latest),
            "reference_before": reference_before,
            "reference_after": reference_after,
            "failure_reasons": results.get("failure_reasons", [])[:4],
            "reference": results.get("comparison", {}).get("reference", {}),
            "cleanup_ok": (results.get("cleanup", {}).get("diagnostic") is None
                           and not results.get("cleanup", {}).get("listening_ports")),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        failures = []
        if rc != 1:
            failures.append(f"exit {rc} != 1 against the tampered reference")
        if summary["pointer"] != "absent":
            failures.append("a success pointer was written on a failing run")
        if reference_after != reference_before:
            failures.append("the run rewrote the (tampered) reference file")
        if not summary["cleanup_ok"]:
            failures.append("cleanup not confirmed")
        if not any("reference" in reason for reason in summary["failure_reasons"]):
            failures.append("failure reasons do not mention the reference")
        for failure in failures:
            print(f"DEMO FAILURE: {failure}")
        return 1 if failures else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
