"""Negative controls and pointer discipline for the R4 marketdata-read driver.

Run from the repository root, wrapped in the round 20 services lock (every
case replays the REAL three GET mappings against real services):

  flock -w 3600 /tmp/pir20-services.lock runtime/python/.venv/bin/python -B \\
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/marketdata-read/checks_marketdata_read.py \\
    [case ...]

Cases (default: all):
  positive        redirected full run (temp outputs + copied reference)
                  -> exit 0, temp latest.json written
  reverse-items   reverse-items=li01@clone-java   (REAL response monkeypatch)
  mutate-value    mutate-value=ca01@clone-java    (REAL body change)
  drop-step       drop-step=li03@clone-python     (REAL step skip)
  drop-assertions drop-assertions=GET /api/v1/marketdata/instruments@clone-java
  inject-write    inject-write=clone-python       (REAL INSERT)
  add-notification add-notification=clone-java    (REAL pg_notify)
  python-deviation python-deviation=li01          (recorded python field change)
  ts-format       regress-ts-format=li15@clone-python (REAL timestamp shape
                  regression to the old +00:00 form; the F1a timestamp-shape
                  assertion must fail and the comparison must not treat the
                  shapes as equal)

Every negative case redirects ONLY runs_dir to a disposable temp directory;
latest.json / reference.json stay at their real paths and are asserted
byte-identical before/after (latest_changed=false, reference_changed=false).
Each case must exit 1 with a LOCALIZED failure reason.

The script itself holds /tmp/pir20-services.lock for the whole run (rule 2);
do NOT double-wrap it in flock(1) - the driver detects the inherited lock.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

MY_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(MY_DIR))

import run_marketdata_read as driver  # noqa: E402

REAL_RUNS = MY_DIR / "runs"
REAL_LATEST = MY_DIR / "latest.json"
REAL_REFERENCE = MY_DIR / "reference.json"

REFERENCE_NEEDED_NOTE = (
    "checks need an existing reference.json (run --establish-reference first)")


def _sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _read_reasons(run_dir: Path) -> list[str]:
    results = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    return results.get("failure_reasons", [])


def _read_failed_assertion_ids(run_dir: Path) -> list[str]:
    data = json.loads((run_dir / "assertions.json").read_text(encoding="utf-8"))
    return [a["id"] for a in data.get("assertions", []) if a["result"] == "FAIL"]


CASES: dict[str, dict] = {
    "positive": {"faults": [], "rc": 0, "reasons": [],
                 "failed_assertions": []},
    "reverse-items": {
        "faults": ["reverse-items=li01@clone-java"], "rc": 1,
        "reasons": ["step li01 differs between backends",
                    "failing assertions",
                    "differs vs reference"],
        "failed_assertions": ["clone-java:li01.body"]},
    "mutate-value": {
        "faults": ["mutate-value=ca01@clone-java"], "rc": 1,
        "reasons": ["failing assertions",
                    "step ca01 on clone-java differs vs reference"],
        "failed_assertions": ["clone-java:ca01.body"]},
    "drop-step": {
        "faults": ["drop-step=li03@clone-python"], "rc": 1,
        "reasons": ["clone-python missing steps: li03",
                    "step count differs vs reference"],
        "failed_assertions": []},
    "drop-assertions": {
        "faults": ["drop-assertions=GET /api/v1/marketdata/instruments@clone-java"],
        "rc": 1, "reasons": ["clone-java steps without any assertion"],
        "failed_assertions": []},
    "inject-write": {
        "faults": ["inject-write=clone-python"], "rc": 1,
        "reasons": ["zero-write violated on clone-python"],
        "failed_assertions": []},
    "add-notification": {
        "faults": ["add-notification=clone-java"], "rc": 1,
        "reasons": ["final notifications not empty for clone-java"],
        "failed_assertions": []},
    "python-deviation": {
        "faults": ["python-deviation=li01"], "rc": 1,
        "reasons": ["step li01 differs between backends"],
        "failed_assertions": []},
    "ts-format": {
        "faults": ["regress-ts-format=li15@clone-python"], "rc": 1,
        "reasons": ["failing assertions"],
        "failed_assertions": ["clone-python:li15.timestamp-shape"]},
}


def run_case(name: str) -> bool:
    spec = CASES[name]
    latest_before = _sha(REAL_LATEST)
    reference_before = _sha(REAL_REFERENCE)
    temp_dir = Path(tempfile.mkdtemp(prefix="pir20-md-check-"))
    previous = driver.redirect(
        runs_dir=temp_dir / "runs",
        latest_json=(temp_dir / "latest.json") if name == "positive" else REAL_LATEST,
        reference_json=(temp_dir / "reference.json") if name == "positive"
        else REAL_REFERENCE,
    )
    try:
        if name == "positive":
            if not REAL_REFERENCE.is_file():
                print(f"[{name}] SKIP: {REFERENCE_NEEDED_NOTE}")
                return False
            shutil.copyfile(REAL_REFERENCE, temp_dir / "reference.json")
        old_argv = sys.argv
        fault_argv = [x for fault in spec["faults"] for x in ("--fault", fault)]
        sys.argv = ["run_marketdata_read.py", "--label", f"check-{name}",
                    *fault_argv]
        try:
            rc = driver.main()
        finally:
            sys.argv = old_argv
        latest_after = _sha(REAL_LATEST)
        reference_after = _sha(REAL_REFERENCE)
        latest_changed = latest_after != latest_before
        reference_changed = reference_after != reference_before
        ok = rc == spec["rc"] and not latest_changed and not reference_changed
        reasons: list[str] = []
        run_dirs = sorted((temp_dir / "runs").iterdir()) \
            if (temp_dir / "runs").is_dir() else []
        if rc != 0:
            reasons = _read_reasons(run_dirs[-1]) if run_dirs else []
            for needle in spec["reasons"]:
                if not any(needle in reason for reason in reasons):
                    ok = False
                    print(f"[{name}] MISSING localized reason: {needle!r}")
            if run_dirs:
                failed_ids = _read_failed_assertion_ids(run_dirs[-1])
                for needle in spec.get("failed_assertions", []):
                    if needle not in failed_ids:
                        ok = False
                        print(f"[{name}] MISSING failing assertion id: {needle!r} "
                              f"(got {failed_ids[:6]})")
        print(f"[{name}] rc={rc} (expected {spec['rc']}) "
              f"latest_changed={latest_changed} reference_changed={reference_changed}")
        for reason in reasons[:4]:
            print(f"[{name}]   reason: {reason[:220]}")
        if name == "positive":
            temp_latest = json.loads((temp_dir / "latest.json").read_text())
            print(f"[{name}] redirected latest exit_code="
                  f"{temp_latest.get('exit_code')} backend_diff_count="
                  f"{temp_latest.get('backend_diff_count')} zero_write_ok="
                  f"{temp_latest.get('zero_write_ok')}")
            ok = ok and temp_latest.get("exit_code") == 0
        print(f"[{name}] run dir: {temp_dir}")
        if not ok:
            print(f"[{name}] VERDICT: FAIL")
        else:
            print(f"[{name}] VERDICT: PASS")
        return ok
    finally:
        driver.redirect(**previous)


def main() -> int:
    names = sys.argv[1:] or list(CASES)
    unknown = [name for name in names if name not in CASES]
    if unknown:
        print(f"unknown cases: {unknown}; known: {list(CASES)}", file=sys.stderr)
        return 2
    if not REAL_REFERENCE.is_file() and any(name != "positive" for name in names):
        print(f"NOTE: {REAL_REFERENCE} does not exist yet; negative cases run "
              f"their gates without reference comparison (missing-reference "
              f"reasons will appear)", file=sys.stderr)
    # Rule 2: this script starts real clusters/services for every case, so it
    # holds the services lock itself for the whole run (the driver detects
    # the in-process hold and never double-locks).
    lock_fd = driver.acquire_service_lock()
    try:
        all_ok = True
        for name in names:
            if not run_case(name):
                all_ok = False
        print(f"OVERALL: {'PASS' if all_ok else 'FAIL'}")
        return 0 if all_ok else 1
    finally:
        driver.release_service_lock(lock_fd)


if __name__ == "__main__":
    raise SystemExit(main())
