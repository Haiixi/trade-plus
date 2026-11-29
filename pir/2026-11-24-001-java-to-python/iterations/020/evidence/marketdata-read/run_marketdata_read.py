"""Round 20 R4 driver: marketdata search / detail / candles read replay.

Run from the repository root (every path derives from this file's location):

  runtime/python/.venv/bin/python -B \\
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/marketdata-read/run_marketdata_read.py \\
    [--artifact PATH] [--label NAME] [--establish-reference] [--force] \\
    [--fault KIND=TARGET]...

Wrap every invocation that starts the disposable PG16 cluster, Java or Python
services in the round-20 services lock:

  flock -w 3600 /tmp/pir20-services.lock <the command above>

What the driver does (mirroring the reviewed round 19 java-baseline flow):

1. Artifact identity gate BEFORE any cluster is started: the fixed Java 25
   baseline jar is verified against its record (absolute path, SHA-256) and
   against the fixed baseline identity (source revision, git archive stream
   digest, recomputed classes digest, 28 migrations byte-equal to the repo).
2. One disposable PG16 cluster; the empty base DB is migrated by the real jar
   (V1..V28), users are created through the real register/login endpoints and
   the seed is verified via SQL (users=3, active refresh sessions=3, flyway
   28/28). The login access token issued here is the Bearer identity used by
   BOTH backends (same TRADEPULSE_JWT_SECRET for both).
3. The fixed market data seed is written into the base DB over an independent
   SQL connection (see scenario_marketdata.SEED_*), row counts are checked,
   then two same-seed clones are created (clone-java / clone-python) and
   verified to have identical table counts.
4. Backends run SERIALLY: the Java jar against clone-java, then the Python
   public API (uvicorn, cwd runtime/python) against clone-python. Each
   backend gets a real candle_updated LISTEN connection. Both ends run the
   two instruments GET mappings with identical inputs; candles GET runs on
   Java only. Every step asserts: expected status, media type, the COMPLETE
   expected response body, unchanged four-table SQL snapshot (independent
   connection), zero notification delta.
5. Zero-write: per backend, row counts AND content digests of instruments /
   categories / instrument_categories / candles plus the whole-DB table
   counts are captured before the first and after the last query and must be
   identical. Zero-notification: the COMPLETE finalize_listener result must
   be an empty list for both backends.
6. Judgement derives mapping status from the recorded data: per backend the
   declared steps must all appear exactly once with at least one assertion
   each, no undeclared steps, all assertions PASS; the two-end steps must be
   zero-diff identical between Java and Python; the run must match the
   controlled success reference (reference.json) including artifact
   identity; cleanup must be confirmed. latest.json advances ONLY on a fully
   passing run. --establish-reference writes the reference only after every
   internal gate passed; an existing non-matching reference is never
   silently replaced (requires --force).
7. --fault injects verification-only faults. reverse-items / mutate-value /
   drop-step act on the REAL run (response monkeypatch hook / real skip /
   real write / real notification); drop-assertions and python-deviation
   edit the recorded observations before judgement; judgement code stays
   fault-blind.

Fault kinds (KIND=TARGET[@backend]):
  reverse-items=<step>@<backend>       reverse the real response items array
  mutate-value=<step>@<backend>        change one monetary string in the real body
  drop-step=<step|mapping>@<backend>   really skip one step / a whole mapping
  drop-assertions=<mapping>@<backend>  remove recorded assertions of a mapping
  inject-write=<backend>               real INSERT after the last query
  add-notification=<backend>           real pg_notify before finalize_listener
  python-deviation=<step>              mutate one field in the recorded
                                       clone-python step (backend diff case)
"""

from __future__ import annotations

import argparse
import copy
import fcntl
import json
import os
import secrets
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import httpx

MY_DIR = Path(__file__).resolve().parent
BATCH_ITER_020 = MY_DIR.parents[1]             # .../iterations/020
COMMON_DIR = BATCH_ITER_020 / "evidence/java-baseline"
ROOT = MY_DIR.parents[5]                       # repository root

MY_RUNS = MY_DIR / "runs"
MY_LATEST_JSON = MY_DIR / "latest.json"
MY_REFERENCE_JSON = MY_DIR / "reference.json"

# Fixed baseline artifact identity (same jar as rounds 18/19). The record is
# read-only; the DEFAULT record is the round 20 engine task's own copy
# (byte-identical to the round 19 original, SHA-256 928809e3…42c659 verified
# 2026-11-27); --artifact can point at the round 19 record or an equivalent
# copy, the jar itself must always be the fixed one.
FIXED_JAR_PATH = "/tmp/pir19-java-baseline-root/7c09c149f6e8/tradepulse-bootstrap-baseline.jar"
FIXED_JAR_SHA256 = "be57b060336843e895c6f69f099247bbb8c9260cfb96a4f61b1c6eb0ddf6b017"
DEFAULT_ARTIFACT_RECORD = ROOT / (
    "pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline/"
    "java-artifact.json")

BACKENDS = ("clone-java", "clone-python")
BACKEND_KINDS = {"clone-java": "java", "clone-python": "python"}
CLONE_DBS = {"clone-java": "pir20_md_clone_java", "clone-python": "pir20_md_clone_py"}

MAPPING_LIST = "GET /api/v1/marketdata/instruments"
MAPPING_DETAIL = "GET /api/v1/marketdata/instruments/{instrumentId}"
MAPPING_CANDLES = "GET /api/v1/marketdata/candles"

MAPPING_META = {
    MAPPING_LIST: ("InstrumentController", "list"),
    MAPPING_DETAIL: ("InstrumentController", "get"),
    MAPPING_CANDLES: ("CandleController", "list"),
}

FAULT_KINDS = ("reverse-items", "mutate-value", "drop-step", "drop-assertions",
               "inject-write", "add-notification", "python-deviation",
               "regress-ts-format")

SERVICE_LOCK_PATH = Path("/tmp/pir20-services.lock")

SCHEMA_RESULTS = "pir20-marketdata-read-results/1"
SCHEMA_LATEST = "pir20-marketdata-read-latest/1"
SCHEMA_REFERENCE = "pir20-marketdata-read-reference/1"

_CONFLICTING_DB_ENV = (
    "SPRING_DATASOURCE_URL", "SPRING_DATASOURCE_USERNAME",
    "SPRING_DATASOURCE_PASSWORD", "TRADEPULSE_WORKER_DSN", "DATABASE_URL",
    "PG_DSN", "TRADEPULSE_PUBLIC_API_DSN",
)


# --------------------------------------------------------------------------
# Round 20 shared module: imported from the parallel engine task's directory
# (this task only imports it, never modifies it). If the file is not there
# yet, poll every 30 s for at most 20 minutes, then stop and report.
# --------------------------------------------------------------------------

def _import_common():
    if not (COMMON_DIR / "baseline_common.py").is_file():
        deadline = time.monotonic() + 20 * 60
        print(f"waiting for {COMMON_DIR / 'baseline_common.py'} ...", flush=True)
        while time.monotonic() < deadline:
            time.sleep(30)
            if (COMMON_DIR / "baseline_common.py").is_file():
                break
        if not (COMMON_DIR / "baseline_common.py").is_file():
            raise RuntimeError(
                f"baseline_common.py still missing after 20 minutes: "
                f"{COMMON_DIR / 'baseline_common.py'} - the parallel replay "
                f"engine task has not published it; stopping instead of "
                f"creating or modifying anything under java-baseline/")
    if str(COMMON_DIR) not in sys.path:
        sys.path.insert(0, str(COMMON_DIR))
    import baseline_common as common  # noqa: PLC0415

    if not hasattr(common, "finalize_listener"):
        raise RuntimeError(
            "the round 20 baseline_common does not expose finalize_listener; "
            "the final delivery must use it - stopping instead of falling back")
    return common


common = _import_common()
sys.path.insert(0, str(MY_DIR))
import scenario_marketdata as scenario  # noqa: E402


def _display_path(path: Path) -> str:
    """Path as recorded in latest.json: relative to this evidence directory
    when it lives inside it, absolute otherwise (redirected drivers)."""
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(MY_DIR))
    except ValueError:
        return str(resolved)


# --------------------------------------------------------------------------
# Service lock (round 20 rule 2): a script that starts the one-shot cluster
# or Java/Python services must hold /tmp/pir20-services.lock itself, blocking
# - it must not depend on the caller remembering `flock`. When this process
# ALREADY holds the lock (inherited from a `flock(1)` wrapper that exec'd us,
# or held by an in-process checks driver), we skip re-acquiring: flock(2) on
# a second fd of the same file would deadlock against our own lock.
# --------------------------------------------------------------------------


def _pid_already_holds_service_lock() -> bool:
    try:
        inode = str(SERVICE_LOCK_PATH.stat().st_ino)
    except OSError:
        return False
    try:
        lines = Path("/proc/locks").read_text().splitlines()
    except OSError:
        return False
    pid = str(os.getpid())
    for line in lines:
        fields = line.split()
        if len(fields) >= 6 and fields[1] == "FLOCK" \
                and fields[4] == pid \
                and fields[5].rsplit(":", 1)[-1] == inode:
            return True
    return False


def acquire_service_lock():
    """Blocking-acquire the services lock; returns the fd to release or None
    when this process already holds it."""
    SERVICE_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not SERVICE_LOCK_PATH.exists():
        SERVICE_LOCK_PATH.touch(mode=0o666)
    if _pid_already_holds_service_lock():
        return None
    fd = os.open(str(SERVICE_LOCK_PATH), os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)  # blocking wait
    return fd


def release_service_lock(fd) -> None:
    if fd is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def redirect(runs_dir=None, latest_json=None, reference_json=None) -> dict:
    """THE single documented entry point for equivalent drivers (reviewers,
    negative-control checks) to point this module at private output locations.

    main() reads the module globals at call time; this helper sets exactly
    those three attributes and returns the previous values:

        import run_marketdata_read as driver
        previous = driver.redirect(runs_dir=..., latest_json=..., reference_json=...)
        rc = driver.main()       # argv-driven, real entry point
    """
    global MY_RUNS, MY_LATEST_JSON, MY_REFERENCE_JSON
    previous = {"runs_dir": MY_RUNS, "latest_json": MY_LATEST_JSON,
                "reference_json": MY_REFERENCE_JSON}
    if runs_dir is not None:
        MY_RUNS = Path(runs_dir)
    if latest_json is not None:
        MY_LATEST_JSON = Path(latest_json)
    if reference_json is not None:
        MY_REFERENCE_JSON = Path(reference_json)
    return previous


# --------------------------------------------------------------------------
# Artifact gate
# --------------------------------------------------------------------------


def load_artifact(path: Path) -> dict:
    """Load the artifact record and hold it to the FIXED baseline jar.

    The jar path must be the frozen baseline path, its SHA-256 must equal the
    record AND the frozen constant, and the fixed baseline identity checks
    (source revision, tree digest, recomputed classes digest, 28 migrations
    byte-equal to the repository) must pass BEFORE any cluster starts."""
    if not path.is_file():
        raise RuntimeError(f"missing {path}; the artifact record is read-only "
                           f"input from the round 19 evidence dir")
    try:
        artifact = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"artifact record is not valid JSON: {path}: {exc}") from None
    jar = Path(artifact["jar_path"])
    if str(jar) != FIXED_JAR_PATH:
        raise RuntimeError(
            f"artifact jar path {jar} is not the fixed baseline jar {FIXED_JAR_PATH}")
    if not jar.is_file():
        raise RuntimeError(f"artifact jar missing: {jar}")
    digest = common.sha256_file(jar)
    if digest != artifact["jar_sha256"]:
        raise RuntimeError(f"artifact jar digest mismatch: {jar} {digest} "
                           f"!= {artifact['jar_sha256']}")
    if digest != FIXED_JAR_SHA256:
        raise RuntimeError(f"jar digest is not the frozen baseline digest: {digest}")
    problems = common.verify_artifact_identity(artifact, jar)
    if problems:
        raise RuntimeError("artifact fails the fixed baseline identity checks ("
                           f"{path}): " + "; ".join(problems))
    return artifact


# --------------------------------------------------------------------------
# Faults
# --------------------------------------------------------------------------


def resolve_mapping_key(key: str) -> str:
    if key in scenario.REQUIRED_STEPS:
        return key
    matches = [mapping for mapping in scenario.REQUIRED_STEPS
               if mapping.split(" ", 1)[1].endswith(key)]
    if len(matches) == 1:
        return matches[0]
    raise ValueError(f"fault target {key!r} does not match exactly one mapping")


def _backend_steps(backend: str) -> list[str]:
    steps: list[str] = []
    for mapping in scenario.BACKEND_PLAN[backend]:
        steps.extend(scenario.REQUIRED_STEPS[mapping])
    return steps


def parse_fault(spec: str) -> dict:
    kind, sep, target = spec.partition("=")
    if not sep or kind not in FAULT_KINDS:
        raise ValueError(f"invalid --fault {spec!r}; expected KIND=TARGET with "
                         f"KIND in {', '.join(FAULT_KINDS)}")
    if kind == "python-deviation":
        step_id = target
        if step_id not in scenario.STEP_REQUESTS or step_id not in scenario.TWO_END_STEPS:
            raise ValueError(f"invalid --fault {spec!r}; python-deviation target "
                             f"must be a two-end step id")
        return {"kind": kind, "target": step_id, "backend": "clone-python",
                "spec": spec}
    if kind in ("inject-write", "add-notification"):
        # Signature KIND=<backend>: the whole TARGET is the backend.
        if target not in BACKENDS:
            raise ValueError(f"invalid --fault {spec!r}; {kind} target must be "
                             f"clone-java or clone-python")
        return {"kind": kind, "target": None, "backend": target, "spec": spec}
    target_key, sep_backend, backend = target.rpartition("@")
    if not sep_backend or backend not in BACKENDS:
        raise ValueError(f"invalid --fault {spec!r}; TARGET must be "
                         f"<target>@clone-java|clone-python")
    if kind in ("reverse-items", "mutate-value", "regress-ts-format"):
        if target_key not in _backend_steps(backend):
            raise ValueError(f"invalid --fault {spec!r}; {target_key!r} is not a "
                             f"step of {backend}")
        return {"kind": kind, "target": target_key, "backend": backend, "spec": spec}
    if kind == "drop-step":
        if target_key in scenario.STEP_REQUESTS:
            if target_key not in _backend_steps(backend):
                raise ValueError(f"invalid --fault {spec!r}; step {target_key!r} "
                                 f"is not declared on {backend}")
            return {"kind": kind, "target": target_key, "backend": backend,
                    "mapping": None, "spec": spec}
        mapping = resolve_mapping_key(target_key)
        if mapping not in scenario.BACKEND_PLAN[backend]:
            raise ValueError(f"invalid --fault {spec!r}; mapping {mapping!r} is "
                             f"not declared on {backend}")
        return {"kind": kind, "target": None, "backend": backend,
                "mapping": mapping, "spec": spec}
    if kind == "drop-assertions":
        mapping = resolve_mapping_key(target_key)
        if mapping not in scenario.BACKEND_PLAN[backend]:
            raise ValueError(f"invalid --fault {spec!r}; mapping {mapping!r} is "
                             f"not declared on {backend}")
        return {"kind": kind, "target": None, "backend": backend,
                "mapping": mapping, "spec": spec}
    raise ValueError(f"unhandled fault kind {kind}")  # pragma: no cover


def build_runtime_faults(faults: list[dict]) -> dict:
    """Per-backend runtime configuration from the parsed faults."""
    runtime = {backend: {"skipped_steps": set(), "response_hooks": {},
                         "inject_write": False, "add_notification": False}
               for backend in BACKENDS}
    for fault in faults:
        backend = fault["backend"]
        if fault["kind"] == "reverse-items":
            runtime[backend]["response_hooks"][fault["target"]] = scenario.HOOKS["reverse-items"]
        elif fault["kind"] == "mutate-value":
            runtime[backend]["response_hooks"][fault["target"]] = scenario.HOOKS["mutate-value"]
        elif fault["kind"] == "regress-ts-format":
            runtime[backend]["response_hooks"][fault["target"]] = \
                scenario.HOOKS["regress-ts-format"]
        elif fault["kind"] == "drop-step":
            if fault["mapping"] is None:
                runtime[backend]["skipped_steps"].add(fault["target"])
            else:
                runtime[backend]["skipped_steps"].update(
                    scenario.REQUIRED_STEPS[fault["mapping"]])
        elif fault["kind"] == "inject-write":
            runtime[backend]["inject_write"] = True
        elif fault["kind"] == "add-notification":
            runtime[backend]["add_notification"] = True
    return runtime


def apply_record_faults(results_by_backend: dict, faults: list[dict]) -> list[dict]:
    """Apply the record-level faults to the recorded observations. Judgement
    stays fault-blind. Returns descriptions with effectiveness."""
    applied: list[dict] = []
    for fault in faults:
        backend, kind = fault["backend"], fault["kind"]
        if kind == "drop-assertions":
            mapping = fault["mapping"]
            before = len(results_by_backend[backend]["assertions"])
            results_by_backend[backend]["assertions"] = [
                a for a in results_by_backend[backend]["assertions"]
                if a["mapping"] != mapping]
            removed = before - len(results_by_backend[backend]["assertions"])
            applied.append({
                "fault": fault["spec"],
                "description": (f"drop-assertions removed {removed} recorded "
                                f"assertions of {mapping} on {backend} (steps kept)"),
                "effective": removed > 0})
        elif kind == "python-deviation":
            step_id = fault["target"]
            hit = False
            for step in results_by_backend[backend]["steps"]:
                if step["id"] == step_id:
                    body = step.get("response", {}).get("body")
                    before, after, path_changed = _mutate_recorded_field(body)
                    if path_changed:
                        applied.append({
                            "fault": fault["spec"],
                            "description": (f"python-deviation mutated recorded "
                                            f"{backend} step {step_id} at "
                                            f"{path_changed}: {before} -> {after}"),
                            "effective": True})
                        hit = True
                    break
            if not hit:
                applied.append({"fault": fault["spec"],
                                "description": f"python-deviation matched no "
                                               f"mutable monetary field in step "
                                               f"{step_id}",
                                "effective": False})
    return applied


def _mutate_recorded_field(body):
    """Flip one monetary string in a recorded body; returns
    (before, after, path) or (None, None, None)."""
    if not isinstance(body, dict):
        return None, None, None
    for key in ("lastPrice", "close"):
        if isinstance(body.get(key), str):
            value = body[key]
            body[key] = value[:-1] + ("9" if value[-1] != "9" else "8")
            return value, body[key], key
    items = body.get("items")
    if isinstance(items, list) and items and isinstance(items[0], dict):
        for key in ("lastPrice", "close"):
            if isinstance(items[0].get(key), str):
                value = items[0][key]
                items[0][key] = value[:-1] + ("9" if value[-1] != "9" else "8")
                return value, items[0][key], f"items[0].{key}"
    return None, None, None


# --------------------------------------------------------------------------
# Comparison helpers
# --------------------------------------------------------------------------


def comparable_step(step: dict) -> dict:
    """Copy of a step for cross-backend / cross-run / reference comparison.

    The recorded arrays keep their recorded ORDER (item order and candle
    openTime order are contractual for these GETs and must not be normalized
    away); the Bearer header is abstracted to a marker; ``notes`` are
    diagnostic evidence only (round 19 precedent) and never compared - they
    deliberately keep the RAW pre-normalization body; the ``backend`` field is
    attribution metadata (already carried by the reference entry wrapper and
    every assertion id), not comparable content. Timestamps inside the run
    window were already normalized to '<ts>' in the compared body; everything
    else must match byte for byte."""
    clone = copy.deepcopy(step)
    headers = clone.get("request", {}).get("headers")
    if isinstance(headers, dict):
        for key in list(headers):
            if key.lower() == "authorization":
                headers[key] = "<bearer>"
    clone.pop("notes", None)
    clone.pop("backend", None)
    return clone


def deep_diff(a, b, path: str = "$") -> list[str]:
    diffs: list[str] = []
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a:
                diffs.append(f"{path}.{key}: absent on the left side")
            elif key not in b:
                diffs.append(f"{path}.{key}: absent on the right side")
            else:
                diffs.extend(deep_diff(a[key], b[key], f"{path}.{key}"))
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            diffs.append(f"{path}: length {len(a)} != {len(b)}")
        for index, (left, right) in enumerate(zip(a, b)):
            diffs.extend(deep_diff(left, right, f"{path}[{index}]"))
    else:
        if (json.dumps(a, sort_keys=True, default=str)
                != json.dumps(b, sort_keys=True, default=str)):
            diffs.append(f"{path}: {json.dumps(a, sort_keys=True, default=str)[:160]}"
                         f" != {json.dumps(b, sort_keys=True, default=str)[:160]}")
    return diffs


def compare_backends(results_by_backend: dict) -> tuple[list[str], list[dict]]:
    """Zero-diff comparison of the two-end steps between clone-java and
    clone-python. Returns (step-level diff strings, per-step detail)."""
    steps_java = {s["id"]: s for s in results_by_backend.get("clone-java", {}).get("steps", [])
                  if s["id"] in scenario.TWO_END_STEPS}
    steps_py = {s["id"]: s for s in results_by_backend.get("clone-python", {}).get("steps", [])
                if s["id"] in scenario.TWO_END_STEPS}
    diffs: list[str] = []
    detail: list[dict] = []
    for step_id in sorted(set(steps_java) | set(steps_py)):
        if step_id not in steps_java:
            diffs.append(f"two-end step {step_id} missing on clone-java")
            detail.append({"step": step_id, "diffs": ["missing on clone-java"]})
            continue
        if step_id not in steps_py:
            diffs.append(f"two-end step {step_id} missing on clone-python")
            detail.append({"step": step_id, "diffs": ["missing on clone-python"]})
            continue
        left = comparable_step(steps_java[step_id])
        right = comparable_step(steps_py[step_id])
        step_diffs = deep_diff(left, right)
        detail.append({"step": step_id, "diffs": step_diffs,
                       "java": left, "python": right} if step_diffs
                      else {"step": step_id, "diffs": []})
        if step_diffs:
            diffs.append(f"step {step_id} differs between backends: "
                         + "; ".join(step_diffs[:3])
                         + (f" (+{len(step_diffs) - 1} more)" if len(step_diffs) > 3 else ""))
    return diffs, detail


# --------------------------------------------------------------------------
# Gates: coverage derived from declarations + recorded data
# --------------------------------------------------------------------------


def _assertion_step_id(item: dict) -> str:
    return item["id"].split(":", 1)[1].rsplit(".", 1)[0]


def declared_required_steps() -> dict[str, list[str]]:
    return {mapping: list(steps) for mapping, steps in scenario.REQUIRED_STEPS.items()}


def backend_declared_steps(backend: str) -> dict[str, list[str]]:
    return {mapping: list(scenario.REQUIRED_STEPS[mapping])
            for mapping in scenario.BACKEND_PLAN[backend]}


def build_mappings(results_by_backend: dict, required: dict[str, list[str]]) -> \
        tuple[list[dict], int, list[str]]:
    mappings: list[dict] = []
    total_failed = 0
    unexpected_mappings: list[str] = []
    for backend in BACKENDS:
        for step in results_by_backend.get(backend, {}).get("steps", []):
            declared_anywhere = step["mapping"] in required
            declared_here = (step["mapping"]
                             in backend_declared_steps(backend))
            if not declared_anywhere and step["mapping"] not in unexpected_mappings:
                unexpected_mappings.append(f"{backend}:{step['mapping']}")
            elif declared_anywhere and not declared_here:
                unexpected_mappings.append(
                    f"{backend}:{step['mapping']} (mapping only declared on "
                    f"other backends)")
    all_assertions = [
        item for backend in BACKENDS
        for item in results_by_backend.get(backend, {}).get("assertions", [])]
    total_failed = sum(1 for item in all_assertions if item["result"] == "FAIL")
    for mapping, declared in required.items():
        controller, handler = MAPPING_META.get(mapping, ("", ""))
        steps: list[dict] = []
        assertion_stats = {"total": 0, "passed": 0, "failed": 0}
        coverage: dict[str, dict] = {}
        reasons: list[str] = []
        replayed_on: list[str] = []
        for backend in BACKENDS:
            data = results_by_backend.get(backend, {"steps": [], "assertions": []})
            backend_declared = backend_declared_steps(backend).get(mapping)
            steps.extend(step for step in data["steps"] if step["mapping"] == mapping)
            for item in data["assertions"]:
                if item["mapping"] == mapping and item["clone"] == backend:
                    assertion_stats["total"] += 1
                    assertion_stats["passed" if item["result"] == "PASS" else "failed"] += 1
            observed = [step["id"] for step in data["steps"]
                        if step["mapping"] == mapping]
            if observed:
                replayed_on.append(backend)
            if backend_declared is None:
                coverage[backend] = {"declared_steps": None,
                                     "observed_steps": observed,
                                     "missing_steps": [], "unexpected_steps": observed,
                                     "duplicated_steps": [], "steps_without_assertions": [],
                                     "ok": not observed}
                if observed:
                    reasons.append(f"{backend} recorded steps of a mapping it does "
                                   f"not declare: {', '.join(observed)}")
                continue
            duplicates = sorted({sid for sid in observed if observed.count(sid) > 1})
            missing = [sid for sid in backend_declared if sid not in observed]
            unexpected = [sid for sid in observed if sid not in backend_declared]
            asserted_steps = {item_step for item_step in
                              (_assertion_step_id(item) for item in data["assertions"]
                               if item["mapping"] == mapping and item["clone"] == backend)}
            naked = [sid for sid in backend_declared
                     if sid in observed and sid not in asserted_steps]
            clone_ok = not missing and not unexpected and not duplicates and not naked
            coverage[backend] = {
                "declared_steps": list(backend_declared),
                "observed_steps": observed,
                "missing_steps": missing,
                "unexpected_steps": unexpected,
                "duplicated_steps": duplicates,
                "steps_without_assertions": naked,
                "ok": clone_ok,
            }
            if missing:
                reasons.append(f"{backend} missing steps: {', '.join(missing)}")
            if unexpected:
                reasons.append(f"{backend} unexpected steps: {', '.join(unexpected)}")
            if duplicates:
                reasons.append(f"{backend} duplicated steps: {', '.join(duplicates)}")
            if naked:
                reasons.append(f"{backend} steps without any assertion: {', '.join(naked)}")
        if assertion_stats["failed"]:
            reasons.append(f"{assertion_stats['failed']} failing assertions")
        ok = (assertion_stats["failed"] == 0
              and all(detail_ok["ok"] for detail_ok in coverage.values())
              and bool(steps))
        method, _, path = mapping.partition(" ")
        mappings.append({
            "method": method,
            "path": path,
            "controller": controller,
            "handler": handler,
            "replayed_on": replayed_on,
            "status": "PASS" if ok else "FAIL",
            "reasons": reasons,
            "coverage": coverage,
            "assertions": assertion_stats,
            "steps": steps,
        })
    return mappings, total_failed, unexpected_mappings


def build_samples(results_by_backend: dict) -> dict:
    """Representative samples: per mapping and backend, the first recorded
    step of each distinct response status (full bodies; the complete ordered
    per-step records stay in results.json / backend-compare.json)."""
    samples: dict[str, list[dict]] = {}
    for backend in BACKENDS:
        for step in results_by_backend.get(backend, {}).get("steps", []):
            mapping = step["mapping"]
            bucket = samples.setdefault(mapping, [])
            status = step["response"]["status"]
            if any(entry["backend"] == backend
                   and entry["response"]["status"] == status for entry in bucket):
                continue
            bucket.append({"backend": backend, "id": step["id"],
                           "request": step["request"],
                           "response": step["response"]})
    return samples


# --------------------------------------------------------------------------
# Service starters (modeled on the round 19 java-baseline driver)
# --------------------------------------------------------------------------


def http_post(port: int, path: str, payload: dict) -> httpx.Response:
    with httpx.Client(timeout=30) as client:
        return client.post(f"http://127.0.0.1:{port}{path}", json=payload)


def seed_base_db(suite, resources, jar: Path, pg_port: int, role: str,
                 pg_password: str, db: str, env_secrets: dict[str, str],
                 passwords: dict[str, str]) -> dict:
    """Migrate the empty base DB with the real jar, register users A and B and
    log A in once (the Bearer used by BOTH backends), verify via SQL, stop."""
    port = suite.free_port()
    resources.ports.append(port)
    service = suite.Service(
        "seed-java",
        {
            **os.environ,
            "SPRING_DATASOURCE_URL": f"jdbc:postgresql://127.0.0.1:{pg_port}/{db}",
            "SPRING_DATASOURCE_USERNAME": role,
            "SPRING_DATASOURCE_PASSWORD": pg_password,
            "SERVER_PORT": str(port),
            "SERVER_ADDRESS": "127.0.0.1",
            **env_secrets,
        },
        ["java", "-jar", str(jar)],
    )
    resources.services.append(service)
    suite.wait_health(port)
    suite.log("seed instance healthy")

    seed: dict[str, dict] = {}
    register_a = http_post(port, "/api/v1/auth/register",
                           {"email": common.EMAIL_A, "password": passwords["A"]})
    if register_a.status_code != 201:
        raise RuntimeError(f"seed register A failed: {register_a.status_code}")
    seed["registerA"] = register_a.json()
    register_b = http_post(port, "/api/v1/auth/register",
                           {"email": common.EMAIL_B, "password": passwords["B"]})
    if register_b.status_code != 201:
        raise RuntimeError(f"seed register B failed: {register_b.status_code}")
    seed["registerB"] = register_b.json()
    login_a = http_post(port, "/api/v1/auth/login",
                        {"email": common.EMAIL_A, "password": passwords["A"]})
    if login_a.status_code != 200:
        raise RuntimeError(f"seed login A failed: {login_a.status_code}")
    seed["loginA"] = login_a.json()

    dsn = f"postgresql://{role}:{pg_password}@127.0.0.1:{pg_port}/{db}"
    users = suite.query(dsn, "SELECT count(*) FROM users")[0][0]
    active = suite.query(
        dsn, "SELECT count(*) FROM refresh_sessions WHERE revoked_at IS NULL")[0][0]
    flyway_ok = suite.query(
        dsn, "SELECT count(*) FROM flyway_schema_history WHERE success = true")[0][0]
    flyway_top = suite.query(
        dsn,
        "SELECT version FROM flyway_schema_history WHERE success = true"
        " ORDER BY installed_rank DESC LIMIT 1")[0][0]
    seed_sql = {
        "users": int(users),
        "active_refresh_sessions": int(active),
        "flyway_success_count": int(flyway_ok),
        "flyway_top_version": str(flyway_top),
    }
    suite.log(f"seed SQL snapshot (before market data): {seed_sql}")
    if seed_sql != {"users": 3, "active_refresh_sessions": 3,
                    "flyway_success_count": 28, "flyway_top_version": "28"}:
        raise RuntimeError(f"seed verification failed: {seed_sql}")

    if not service.stop():
        raise RuntimeError("seed instance exit not confirmed; clone aborted")
    resources.services.remove(service)
    suite.log("seed instance stopped and exit confirmed")
    return seed


def start_java_backend(suite, resources, jar: Path, pg_port: int, role: str,
                       pg_password: str, db: str, env_secrets: dict[str, str],
                       backend: str):
    port = suite.free_port()
    resources.ports.append(port)
    service = suite.Service(
        f"java-{backend}",
        {
            **os.environ,
            "SPRING_DATASOURCE_URL": f"jdbc:postgresql://127.0.0.1:{pg_port}/{db}",
            "SPRING_DATASOURCE_USERNAME": role,
            "SPRING_DATASOURCE_PASSWORD": pg_password,
            "SERVER_PORT": str(port),
            "SERVER_ADDRESS": "127.0.0.1",
            **env_secrets,
        },
        ["java", "-jar", str(jar)],
    )
    resources.services.append(service)
    suite.wait_health(port)
    listener = suite.Listener(
        f"postgresql://{role}:{pg_password}@127.0.0.1:{pg_port}/{db}", backend)
    listener.start()
    resources.listeners.append(listener)
    if not listener.ready.wait(10):
        raise RuntimeError(f"listener {backend} did not become ready")
    suite.log(f"{backend} (java) instance healthy on port {port}")
    return port, service, listener


def start_python_backend(suite, resources, dsn: str, jwt_secret: str,
                         backend: str):
    """Python public API (uvicorn, cwd runtime/python) on its own clone.

    Modeled on the round 9 harness start_python_api; deviates by STRIPPING
    conflicting database env vars from the child environment so the service
    can only see this run's clone via TRADEPULSE_PUBLIC_API_DSN."""
    port = suite.free_port()
    resources.ports.append(port)
    env = {key: value for key, value in os.environ.items()
           if key not in _CONFLICTING_DB_ENV}
    env.update({
        "TRADEPULSE_PUBLIC_API_DSN": dsn,
        "TRADEPULSE_JWT_SECRET": jwt_secret,
        "TRADEPULSE_STARTUP_SCHEMA_CHECK": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    service = suite.Service(
        f"python-{backend}",
        env,
        [sys.executable, "-m", "uvicorn", "tradepulse_runtime.public_api.main:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=common.ROOT / "runtime/python",
    )
    resources.services.append(service)
    suite.wait_health(port)
    listener = suite.Listener(dsn, backend)
    listener.start()
    resources.listeners.append(listener)
    if not listener.ready.wait(10):
        raise RuntimeError(f"listener {backend} did not become ready")
    suite.log(f"{backend} (python) instance healthy on port {port}")
    return port, service, listener


def inject_write(suite, dsn: str) -> str:
    """Fault: one real INSERT into instruments after the last query."""
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO instruments (instrument_id, asset_class, venue, symbol, name,"
            " base_currency, quote_currency, product_type, status, created_at,"
            " updated_at)"
            " VALUES ('BINANCE:SPOT:FAULT-PIR20','CRYPTO','BINANCE','FAULTUSDT',"
            " 'Fault Pir20','F','USDT','SPOT','ACTIVE', now(), now())")
    return "inserted BINANCE:SPOT:FAULT-PIR20 into instruments"


def add_notification(suite, dsn: str) -> str:
    """Fault: one real candle_updated notification via pg_notify."""
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_notify('candle_updated', "
            "'{\"pir20\":\"fault-add-notification\"}')")
    return "sent candle_updated via pg_notify"


def replay_backend(suite, backend: str, port: int, dsn: str, listener, redactor,
                   normalizer, ts_bounds, runtime_faults: dict, access_token: str,
                   bearer_alias: str) -> dict:
    asserter = common.Asserter(backend)
    ctx = common.ScenarioContext(
        clone=backend, port=port, dsn=dsn, listener=listener, suite=suite,
        redactor=redactor, normalizer=normalizer, asserter=asserter, aligned=0,
        passwords={}, ingest_secret="", issued={})
    ctx.access_token = access_token
    ctx.bearer_alias = bearer_alias
    ctx.ts_bounds = ts_bounds
    backend_runtime = runtime_faults[backend]
    ctx.skipped_steps = backend_runtime["skipped_steps"]
    ctx.response_hooks = backend_runtime["response_hooks"]
    scenario.run(ctx)
    suite.log(f"{backend}: steps={len(ctx.steps)} "
              f"assertions={len(asserter.items)} failed={asserter.failed}")
    return {"steps": ctx.steps, "assertions": asserter.items}


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------


def main() -> int:
    """Entry point: self-acquire the round 20 services lock (blocking) for
    the whole run, then execute. When this process already holds the lock
    (flock(1) wrapper exec'd us, or an in-process checks driver holds it),
    the lock acquisition is skipped - never double-locked."""
    lock_fd = acquire_service_lock()
    try:
        return _main_unlocked()
    finally:
        release_service_lock(lock_fd)


def _main_unlocked() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", default=None,
                        help="path to a java-artifact.json record (default: the "
                             "round 19 record; the jar must still be the FIXED "
                             "baseline jar)")
    parser.add_argument("--label", default="marketdata-read")
    parser.add_argument("--establish-reference", action="store_true",
                        help="(re)write reference.json after this run passes "
                             "every internal gate")
    parser.add_argument("--force", action="store_true",
                        help="with --establish-reference: allow replacing an "
                             "EXISTING reference that this run does not match")
    parser.add_argument("--fault", action="append", default=[],
                        metavar="KIND=TARGET@backend",
                        help="verification-only fault (see module docstring)")
    args = parser.parse_args()

    started = time.time()

    try:
        faults = [parse_fault(spec) for spec in args.fault]
    except ValueError as exc:
        print(f"invalid --fault: {exc}", file=sys.stderr)
        return 2

    artifact_path = Path(args.artifact) if args.artifact else DEFAULT_ARTIFACT_RECORD
    try:
        artifact = load_artifact(artifact_path)
    except (RuntimeError, OSError, KeyError, json.JSONDecodeError, ValueError) as exc:
        print(f"artifact rejected: {exc}", file=sys.stderr)
        return 1
    artifact_used = {
        "artifact_json": str(artifact_path),
        "jar_path": str(Path(artifact["jar_path"]).resolve()),
        "jar_sha256": artifact["jar_sha256"],
        "sha256_verified": True,
    }

    dump_path = os.environ.get("PIR20_MD_SECRETS_DUMP")
    if dump_path:
        try:
            Path(dump_path).resolve().relative_to(common.ROOT)
        except ValueError:
            pass
        else:
            print(f"refusing PIR20_MD_SECRETS_DUMP inside the repository: "
                  f"{Path(dump_path).resolve()}", file=sys.stderr)
            return 1

    runs_dir = MY_RUNS
    latest_path = MY_LATEST_JSON
    reference_path = MY_REFERENCE_JSON

    suite = common.load_suite(runs_dir)
    overridden = common.adapt_suite(suite)
    suite.JAR = Path(artifact["jar_path"])
    run_dir = suite.EVIDENCE

    # Expectations exist BEFORE any measurement; persist them first.
    common.dump_json(run_dir / "expectations.json", {
        "schema": "pir20-marketdata-read-expectations/1",
        "run_id": suite.RUN_ID,
        "note": "built by scenario_marketdata.build_expected() at module import, "
                "before any service was started; Java-derived expectation "
                "language (money strings, changePct, ISO instants, order, "
                "filters, paging, candle boundaries)",
        "seed_expected_counts": scenario.SEED_EXPECTED_COUNTS,
        "expected": scenario.EXPECTED,
        "step_requests": {k: v[0] for k, v in scenario.STEP_REQUESTS.items()},
        "required_steps": scenario.REQUIRED_STEPS,
        "backend_plan": {k: list(v) for k, v in scenario.BACKEND_PLAN.items()},
    })

    jwt_secret = secrets.token_hex(24)
    ingest_secret = secrets.token_hex(24)
    aes_key = secrets.token_hex(16)
    pg_password = secrets.token_hex(16)
    passwords = {
        "A": secrets.token_hex(12),
        "B": secrets.token_hex(12),
    }
    redactor = common.Redactor()
    normalizer = common.Normalizer(redactor)
    for alias, value in (("<jwt-secret>", jwt_secret),
                         ("<ingest-secret>", ingest_secret),
                         ("<aes-key>", aes_key),
                         ("<pg-password>", pg_password),
                         ("<passwordA>", passwords["A"]),
                         ("<passwordB>", passwords["B"])):
        redactor.register(alias, value)

    ts_bounds = (started - 600, started + 7200)
    runtime_faults = build_runtime_faults(faults)
    suite.log(f"round20 marketdata-read run={suite.RUN_ID} dir={run_dir}")
    suite.log(f"harness values overridden to this workspace: {overridden or 'none needed'}")
    suite.log(f"artifact={artifact_used['jar_path']} sha256={artifact['jar_sha256']} "
              f"classes_digest={artifact['classes_digest']}")
    suite.log(f"faults: {[f['spec'] for f in faults] or 'none'}")

    env_secrets = {
        "TRADEPULSE_JWT_SECRET": jwt_secret,
        "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": ingest_secret,
        "TRADEPULSE_SECRETS_AES_KEY": aes_key,
    }

    resources = suite.Resources()
    body_failure: BaseException | None = None
    cleanup_diagnostic: str | None = None
    results_by_backend: dict[str, dict] = {}
    zero_write: dict[str, dict] = {}
    final_notifications: dict[str, list[str]] = {}
    fault_actions: list[dict] = []
    seed_summary: dict = {}
    access_token: str | None = None

    try:
        pg_port = suite.free_port()
        resources.pg_port = pg_port
        resources.ports.append(pg_port)
        suite.acquire_workspace(resources)
        data_dir, sock_dir, pg_log = resources.data_dir, resources.sock_dir, resources.pg_log
        suite.su(f"{suite.PG_BIN}/initdb -D {data_dir} -A trust --no-locale "
                 f"-E UTF8 >/dev/null")
        resources.start_attempted = True
        start = suite._su_run(
            f"{suite.PG_BIN}/pg_ctl -D {data_dir} -l {pg_log} "
            f"-o '-p {pg_port} -k {sock_dir} -c listen_addresses=127.0.0.1' start")
        resources.start_attempt_rc = start.returncode
        if start.returncode != 0:
            status = suite._cluster_status(data_dir)
            resources.start_attempt_status = status
            if status == suite.PG_STATUS_RUNNING:
                resources.cluster_started = True
            raise RuntimeError(
                f"pg_ctl start failed rc={start.returncode}: {start.stderr[:200]}")
        resources.cluster_started = True
        suite.log(f"cluster port={pg_port} data={data_dir}")

        suite.su(f"{suite.PG_BIN}/psql -h {sock_dir} -p {pg_port} -d postgres -c "
                 f"\"CREATE ROLE {common.ROLE} LOGIN PASSWORD '{pg_password}'\"")
        suite.su(f"{suite.PG_BIN}/createdb -h {sock_dir} -p {pg_port} "
                 f"-O {common.ROLE} {common.BASE_DB}")

        base_dsn = (f"postgresql://{common.ROLE}:{pg_password}"
                    f"@127.0.0.1:{pg_port}/{common.BASE_DB}")
        seed = seed_base_db(suite, resources, suite.JAR, pg_port, common.ROLE,
                            pg_password, common.BASE_DB, env_secrets, passwords)
        access_token = seed["loginA"]["accessToken"]

        market_snapshot = scenario.seed_marketdata(suite, base_dsn)
        suite.log(f"market data seed snapshot: {json.dumps(market_snapshot['counts'])}")
        seed_row_counts = common.table_counts(base_dsn, suite)
        seed_summary = {
            "users_total": 3,
            "active_refresh_sessions": 3,
            "flyway": "V1..V28 success",
            "seed_sql_snapshot": {"users": 3, "active_refresh_sessions": 3,
                                  "flyway_success_count": 28,
                                  "flyway_top_version": "28"},
            "market_seed_counts": market_snapshot["counts"],
            "market_seed_digests_sha": {k: scenario.content_digest(v)
                                        for k, v in market_snapshot.items()},
            "market_seed_snapshot": market_snapshot,
            "row_counts_all_tables": seed_row_counts,
            "instruments": [row["instrument_id"] for row in scenario.SEED_INSTRUMENTS],
            "category": scenario.SEED_CATEGORY["category_id"],
            "candle_bars": {"BTCUSDT": len(scenario.BTC_BARS),
                            "DEADUSDT": len(scenario.DEAD_BARS),
                            "CN600000.SH": len(scenario.CN_BARS),
                            "AAAUSDT": scenario.AAA_BAR_COUNT},
            "bearer_alias": "<access:seedA>",
            "password_aliases": ["<passwordA>", "<passwordB>"],
        }

        for alias, value in (
                ("<access:seedA>", seed["loginA"]["accessToken"]),
                ("<refresh:seedA>", seed["loginA"]["refreshToken"]),
                ("<access:seedA-register>", seed["registerA"]["accessToken"]),
                ("<refresh:seedA-register>", seed["registerA"]["refreshToken"]),
                ("<access:seedB-register>", seed["registerB"]["accessToken"]),
                ("<refresh:seedB-register>", seed["registerB"]["refreshToken"])):
            redactor.register(alias, value)
        for email, public_id in suite.query(
                base_dsn, "SELECT email, public_id FROM users ORDER BY email"):
            alias = {"pir19-a@baseline.test": "<userA>",
                     "pir19-b@baseline.test": "<userB>"}.get(email, "<user?>")
            normalizer.register_value(str(public_id), alias)
            redactor.register(alias, str(public_id))

        dsn_by_backend = {}
        for backend, db in CLONE_DBS.items():
            suite.su(f"{suite.PG_BIN}/createdb -h {sock_dir} -p {pg_port} "
                     f"-T {common.BASE_DB} -O {common.ROLE} {db}")
            dsn_by_backend[backend] = (
                f"postgresql://{common.ROLE}:{pg_password}@127.0.0.1:{pg_port}/{db}")
        counts_java = common.table_counts(dsn_by_backend["clone-java"], suite)
        counts_py = common.table_counts(dsn_by_backend["clone-python"], suite)
        if counts_java != counts_py:
            raise RuntimeError(f"clone table counts differ: {counts_java} vs "
                               f"{counts_py}")
        suite.log(f"clones created; tables identical ({len(counts_java)} tables)")

        # ---- backend 1: Java ----
        backend = "clone-java"
        pre_all = common.table_counts(dsn_by_backend[backend], suite)
        pre_snapshot = scenario.table_snapshot_dsn(suite, dsn_by_backend[backend])
        port, service, listener = start_java_backend(
            suite, resources, suite.JAR, pg_port, common.ROLE, pg_password,
            CLONE_DBS[backend], env_secrets, backend)
        results_by_backend[backend] = replay_backend(
            suite, backend, port, dsn_by_backend[backend], listener, redactor,
            normalizer, ts_bounds, runtime_faults, access_token, "<access:seedA>")
        if runtime_faults[backend]["inject_write"]:
            fault_actions.append({"fault": "inject-write=clone-java",
                                  "action": inject_write(suite, dsn_by_backend[backend])})
        if runtime_faults[backend]["add_notification"]:
            fault_actions.append({
                "fault": "add-notification=clone-java",
                "action": add_notification(suite, dsn_by_backend[backend])})
        post_all = common.table_counts(dsn_by_backend[backend], suite)
        post_snapshot = scenario.table_snapshot_dsn(suite, dsn_by_backend[backend])
        zero_write[backend] = {
            "before": pre_snapshot, "after": post_snapshot,
            "all_tables_before": pre_all, "all_tables_after": post_all,
            "ok": pre_snapshot == post_snapshot and pre_all == post_all}
        suite.log(f"{backend} zero_write ok={zero_write[backend]['ok']}")
        if not service.stop():
            raise RuntimeError(f"{backend} instance exit not confirmed")
        resources.services.remove(service)
        suite.log(f"{backend} instance stopped and exit confirmed")
        final_notifications[backend] = [
            redactor.redact(payload)
            for payload in common.finalize_listener(listener)]

        # ---- backend 2: Python ----
        backend = "clone-python"
        pre_all = common.table_counts(dsn_by_backend[backend], suite)
        pre_snapshot = scenario.table_snapshot_dsn(suite, dsn_by_backend[backend])
        port, service, listener = start_python_backend(
            suite, resources, dsn_by_backend[backend], jwt_secret, backend)
        results_by_backend[backend] = replay_backend(
            suite, backend, port, dsn_by_backend[backend], listener, redactor,
            normalizer, ts_bounds, runtime_faults, access_token, "<access:seedA>")
        if runtime_faults[backend]["inject_write"]:
            fault_actions.append({"fault": "inject-write=clone-python",
                                  "action": inject_write(suite, dsn_by_backend[backend])})
        if runtime_faults[backend]["add_notification"]:
            fault_actions.append({
                "fault": "add-notification=clone-python",
                "action": add_notification(suite, dsn_by_backend[backend])})
        post_all = common.table_counts(dsn_by_backend[backend], suite)
        post_snapshot = scenario.table_snapshot_dsn(suite, dsn_by_backend[backend])
        zero_write[backend] = {
            "before": pre_snapshot, "after": post_snapshot,
            "all_tables_before": pre_all, "all_tables_after": post_all,
            "ok": pre_snapshot == post_snapshot and pre_all == post_all}
        suite.log(f"{backend} zero_write ok={zero_write[backend]['ok']}")
        if not service.stop():
            raise RuntimeError(f"{backend} instance exit not confirmed")
        resources.services.remove(service)
        suite.log(f"{backend} instance stopped and exit confirmed")
        final_notifications[backend] = [
            redactor.redact(payload)
            for payload in common.finalize_listener(listener)]

    except BaseException as exc:  # noqa: BLE001
        body_failure = exc
        suite.log(f"FAILED {type(exc).__name__}: {exc}")
        suite.log("traceback (last 1500 chars):\n" + traceback.format_exc()[-1500:])
    finally:
        cleanup_diagnostic = suite.cleanup(resources)

    # ---- record-level faults (before judgement; judgement stays fault-blind)
    fault_report: dict = {"specs": list(args.fault), "applied": [],
                          "runtime_actions": fault_actions}
    if results_by_backend and not body_failure:
        record_faults = [f for f in faults if f["kind"] in ("drop-assertions",
                                                            "python-deviation")]
        applied = apply_record_faults(results_by_backend, record_faults)
        fault_report["applied"].extend(applied)
        for entry in fault_report["applied"] + fault_report["runtime_actions"]:
            suite.log(f"fault applied: {entry.get('description', entry.get('action'))} "
                      f"effective={entry.get('effective', 'n/a')}")

    listening = [port for port in resources.ports if suite.port_open(port)]
    java_leftover = common.java_processes_running_with(artifact_used["jar_path"])
    leaked_workdirs = [str(path) for path in
                       Path(tempfile.gettempdir()).glob("pir11_work_*")]

    sanitize_report = common.sanitize_run_dir(run_dir, redactor)

    failure_reasons: list[str] = []
    if body_failure is not None:
        failure_reasons.append(f"runtime exception: {type(body_failure).__name__}: "
                               f"{body_failure}")
    for entry in fault_report["applied"]:
        if entry.get("effective") is False:
            failure_reasons.append(f"fault matched no recorded observation: "
                                   f"{entry['fault']}")
    for entry in fault_report["runtime_actions"]:
        if not entry.get("action"):
            failure_reasons.append(f"runtime fault action failed: {entry['fault']}")

    backend_diffs: list[str] = []
    backend_compare_detail: list[dict] = []
    if results_by_backend:
        backend_diffs, backend_compare_detail = compare_backends(results_by_backend)
        suite.log(f"backend comparison: {len(backend_diffs)} differences")
        if backend_diffs:
            failure_reasons.append(
                f"backend differences: {backend_diffs[0]}"
                + (f" (+{len(backend_diffs) - 1} more)"
                   if len(backend_diffs) > 1 else ""))
    else:
        failure_reasons.append("replay produced no backend results")

    required = declared_required_steps()
    mappings = []
    failed_assertions = 0
    unexpected_map: list[str] = []
    if results_by_backend:
        mappings, failed_assertions, unexpected_map = build_mappings(
            results_by_backend, required)
        for row in mappings:
            if row["status"] == "FAIL":
                failure_reasons.append(
                    f"mapping FAIL {row['method']} {row['path']}: "
                    + "; ".join(row["reasons"]))
        if failed_assertions:
            failure_reasons.append(f"{failed_assertions} assertions failed")
        for entry in unexpected_map:
            failure_reasons.append(f"undeclared mapping observed: {entry}")
    else:
        failure_reasons.append("replay produced no clone results")

    for backend in BACKENDS:
        if not results_by_backend:
            break
        payloads = final_notifications.get(backend)
        if payloads is None:
            failure_reasons.append(f"final notifications missing for {backend}")
        elif payloads:
            failure_reasons.append(
                f"final notifications not empty for {backend}: {payloads[:2]}")
        ok = zero_write.get(backend, {}).get("ok")
        if ok is not True:
            failure_reasons.append(f"zero-write violated on {backend}")

    # ---- controlled success reference ----
    entries = []
    if results_by_backend:
        for backend in BACKENDS:
            for step in results_by_backend.get(backend, {}).get("steps", []):
                entries.append({"backend": backend, "step": comparable_step(step)})
    reference_status: dict = {
        "mode": "establish" if args.establish_reference else "compare",
        "path": str(reference_path),
        "present": reference_path.is_file(),
        "matches": None,
        "differences": [],
        "artifact_identity_matches_reference": None,
        "jar_bytes_match_reference": None,
        "results_sha256": None,
    }
    reference_artifact: dict = {}
    if reference_status["present"]:
        try:
            reference = json.loads(reference_path.read_text(encoding="utf-8"))
            reference_artifact = reference.get("artifact", {})
            ref_entries = reference.get("steps", [])
            diffs: list[str] = []
            if len(ref_entries) != len(entries):
                diffs.append(f"step count differs vs reference: "
                             f"{len(ref_entries)} vs {len(entries)}")
            for ref_entry, entry in zip(ref_entries, entries):
                if (json.dumps(ref_entry["step"], sort_keys=True)
                        != json.dumps(entry["step"], sort_keys=True)):
                    diffs.append(f"step {entry['step'].get('id')} on "
                                 f"{entry['backend']} differs vs reference")
            reference_status["matches"] = not diffs
            reference_status["differences"] = diffs[:20]
            reference_status["results_sha256"] = reference.get("results_sha256")
            identity_matches = (
                reference_artifact.get("source_tree_digest")
                == artifact["source_tree_digest"]
                and reference_artifact.get("classes_digest")
                == artifact["classes_digest"])
            reference_status["artifact_identity_matches_reference"] = identity_matches
            reference_status["jar_bytes_match_reference"] = (
                reference_artifact.get("jar_sha256") == artifact["jar_sha256"])
            if diffs:
                suite.log(f"reference comparison: {len(diffs)} differences")
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            reference_status["matches"] = False
            reference_status["differences"] = [f"unreadable reference: {exc}"]
            reference_status["artifact_identity_matches_reference"] = False
    if not args.establish_reference:
        if not reference_status["present"]:
            failure_reasons.append(
                f"success reference missing at {reference_path}; run "
                f"--establish-reference once after a passing run")
        else:
            if reference_status["matches"] is False:
                head = reference_status["differences"][:3]
                failure_reasons.append(
                    "run does not match the controlled success reference: "
                    + "; ".join(head))
            if reference_status["artifact_identity_matches_reference"] is False:
                failure_reasons.append(
                    "artifact identity differs from the reference "
                    "(source_tree_digest/classes_digest); refusing to compare "
                    "business behavior across different baselines")
    elif not reference_status["present"]:
        suite.log("no existing reference: this run will establish it if it passes")
    elif (reference_status["matches"] is False
          or reference_status["artifact_identity_matches_reference"] is False):
        if not args.force:
            failure_reasons.append(
                "refusing to overwrite the existing reference: this run does not "
                "match it (differences: "
                + "; ".join(reference_status["differences"][:3])
                + ("" if reference_status["artifact_identity_matches_reference"] else
                   "; artifact identity differs")
                + "); pass --force together with --establish-reference to "
                  "replace it deliberately")
        else:
            suite.log("--force given: the non-matching reference will be "
                      "replaced after the internal gates pass")

    if cleanup_diagnostic is not None:
        failure_reasons.append(f"cleanup not confirmed: {cleanup_diagnostic}")
    if listening:
        failure_reasons.append(f"ports still listening after cleanup: {listening}")
    if java_leftover:
        failure_reasons.append(
            f"java processes left behind referencing the run jar: {java_leftover[:3]}")
    if leaked_workdirs:
        failure_reasons.append(f"leaked harness workdirs: {leaked_workdirs[:3]}")

    exit_ok = not failure_reasons

    results = {
        "schema": SCHEMA_RESULTS,
        "run_id": suite.RUN_ID,
        "label": args.label,
        "workspace_root": str(common.ROOT),
        "artifact": artifact,
        "artifact_used": artifact_used,
        "backends": {
            backend: {
                "kind": BACKEND_KINDS[backend],
                "database": CLONE_DBS[backend],
                "steps_recorded": len(results_by_backend.get(backend, {}).get("steps", [])),
                "assertions_recorded": len(
                    results_by_backend.get(backend, {}).get("assertions", [])),
            }
            for backend in BACKENDS
        },
        "seed": seed_summary,
        "declared_required_steps": required,
        "mappings": mappings,
        "assertions": [
            item for backend in BACKENDS
            for item in results_by_backend.get(backend, {}).get("assertions", [])],
        "comparison": {
            "backend_diff_count": len(backend_diffs),
            "backend_diffs": backend_diffs[:20],
            "reference": reference_status,
        },
        "zero_write": zero_write,
        "final_notifications": final_notifications,
        "fault_injection": fault_report if args.fault else None,
        "cleanup": {
            "diagnostic": cleanup_diagnostic,
            "listening_ports": listening,
            "java_processes_left": java_leftover,
            "leaked_workdirs": leaked_workdirs,
            "sanitized_aliases": sanitize_report,
            "harness_values_overridden": overridden,
        },
        "failure_reasons": failure_reasons,
        "exit_code": 0 if exit_ok else 1,
    }
    common.dump_json(run_dir / "results.json", results)
    common.dump_json(run_dir / "assertions.json", {
        "schema": "pir20-marketdata-read-assertions/1",
        "run_id": suite.RUN_ID,
        "total": len(results["assertions"]),
        "failed": failed_assertions,
        "assertions": results["assertions"],
    })
    common.dump_json(run_dir / "compare.json", {
        "schema": "pir20-marketdata-read-compare/1",
        "run_id": suite.RUN_ID,
        "backend_diff_count": len(backend_diffs),
        "backend_diffs": backend_diffs[:20],
        "reference": reference_status,
        "note": "runs are compared against reference.json and across the two "
                "backends; recorded array order is contractual and compared "
                "as recorded",
    })
    common.dump_json(run_dir / "backend-compare.json", {
        "schema": "pir20-marketdata-read-backend-compare/1",
        "run_id": suite.RUN_ID,
        "steps": backend_compare_detail,
    })
    candles_detail = []
    for step in results_by_backend.get("clone-java", {}).get("steps", []):
        if step["mapping"] != MAPPING_CANDLES:
            continue
        expected = scenario.EXPECTED[step["id"]]
        candles_detail.append({
            "step": step["id"],
            "request": step["request"],
            "expected_status": expected["status"],
            "expected_body": expected["body"],
            "actual_status": step["response"]["status"],
            "actual_body": step["response"]["body"],
            "match": (step["response"]["status"] == expected["status"]
                      and json.dumps(step["response"]["body"], sort_keys=True)
                      == json.dumps(expected["body"], sort_keys=True)),
        })
    common.dump_json(run_dir / "candles-java-expected-vs-actual.json", {
        "schema": "pir20-marketdata-read-candles-java/1",
        "run_id": suite.RUN_ID,
        "note": "Java-only candles GET: precomputed expectations vs measured "
                "responses, including boundary (to strict / from+to inclusive), "
                "limit, ascending order, last-bar source/asOf, empty result "
                "and the two rejections",
        "steps": candles_detail,
    })
    common.dump_json(run_dir / "samples.redacted.json", {
        "schema": "pir20-marketdata-read-samples/1",
        "run_id": suite.RUN_ID,
        "mappings": build_samples(results_by_backend),
    })
    common.dump_json(run_dir / "final-notifications.json", {
        "schema": "pir20-marketdata-read-final-notifications/1",
        "run_id": suite.RUN_ID,
        "backends": final_notifications,
        "empty": all(not payloads for payloads in final_notifications.values()),
    })
    second_pass = common.sanitize_run_dir(run_dir, redactor)
    merged_report = dict(sanitize_report)
    for alias, count in second_pass.items():
        merged_report[alias] = merged_report.get(alias, 0) + count
    if second_pass:
        results["cleanup"]["sanitized_aliases"] = merged_report
        results["exit_code"] = 0 if exit_ok else 1
        common.dump_json(run_dir / "results.json", results)
    common.dump_json(run_dir / "sanitize-report.json", {
        "schema": "pir20-marketdata-read-sanitize-report/1",
        "run_id": suite.RUN_ID,
        "first_pass_aliases": sanitize_report,
        "second_pass_aliases": second_pass,
        "merged_aliases": merged_report,
    })
    suite.log(f"sanitization replaced secrets under aliases: {merged_report}")

    if exit_ok and args.establish_reference:
        common.dump_json(reference_path, {
            "schema": SCHEMA_REFERENCE,
            "established_from": suite.RUN_ID,
            "results_sha256": common.sha256_file(run_dir / "results.json"),
            "artifact": {
                "jar_sha256": artifact["jar_sha256"],
                "classes_digest": artifact["classes_digest"],
                "source_revision": artifact["source_revision"],
                "source_tree_digest": artifact["source_tree_digest"],
            },
            "declared_required_steps": required,
            "steps": entries,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        suite.log(f"reference written to {reference_path}")
        reference_status["written"] = True
        reference_status["artifact_identity_matches_reference"] = True
        reference_status["jar_bytes_match_reference"] = True
        reference_status["results_sha256"] = common.sha256_file(
            run_dir / "results.json")
        reference_status["matches"] = True

    suite.log(f"exit_code={results['exit_code']} "
              f"elapsed={time.time() - started:.1f}s")

    if dump_path:
        Path(dump_path).write_text(json.dumps({
            "run_id": suite.RUN_ID,
            "pairs": redactor.pairs,
            "historical": redactor.historical,
        }), encoding="utf-8")

    if not exit_ok:
        for reason in failure_reasons:
            print(f"FAIL reason: {reason}", file=sys.stderr)
        print(f"marketdata-read run did not pass cleanly; see {run_dir}",
              file=sys.stderr)
        return 1

    common.dump_json(latest_path, {
        "schema": SCHEMA_LATEST,
        "run_dir": _display_path(run_dir),
        "results": _display_path(run_dir / "results.json"),
        "reference": _display_path(reference_path),
        "reference_matches": reference_status["matches"],
        "reference_artifact_identity_matches":
            reference_status["artifact_identity_matches_reference"],
        "jar_bytes_match_reference": reference_status["jar_bytes_match_reference"],
        "reference_results_sha256": reference_status["results_sha256"],
        "backend_diff_count": len(backend_diffs),
        "zero_write_ok": all(zero_write.get(b, {}).get("ok") is True for b in BACKENDS),
        "exit_code": 0,
        "finished": datetime.now(timezone.utc).isoformat(),
    })
    if body_failure is not None:  # pragma: no cover - exit_ok excludes this
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
