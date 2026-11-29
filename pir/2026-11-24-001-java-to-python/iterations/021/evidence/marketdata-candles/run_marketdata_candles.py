"""Round 21 driver: search -> detail -> public daily candles GET, both ends.

Run from the repository root (every path derives from this file's location):

  runtime/python/.venv/bin/python -B \\
    pir/2026-11-24-001-java-to-python/iterations/021/evidence/marketdata-candles/run_marketdata_candles.py \\
    [--artifact PATH] [--label NAME] [--establish-reference] [--force] \\
    [--fault KIND=TARGET]... [--client-fault MODE@backend]

The driver SELF-HOLDS the round 20 services lock /tmp/pir20-services.lock
(fcntl.flock, blocking; skipped when this process already holds it) - do NOT
wrap it in a flock(1) shell.

What the driver does (round 21, based on the reviewed round 20 flow):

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
   SQL connection (see scenario_marketdata_candles.SEED_*), row counts are
   checked, then two same-seed clones are created (clone-java /
   clone-python) and verified to have identical table counts.
4. Backends run SERIALLY: the Java jar against clone-java, then the Python
   public API (uvicorn, cwd runtime/python - the REAL current repo code,
   conflicting DB env vars stripped) against clone-python. Each backend gets
   a real candle_updated LISTEN connection. BOTH ends run ALL 31 declared
   server steps (li01-li17, de01-de05, ca01-ca09) with identical inputs -
   the daily candles GET runs on BOTH backends for the first time in this
   round. Every step asserts: expected status, media type, the COMPLETE
   expected response body, unchanged four-table SQL snapshot (independent
   connection), zero notification delta.
5. Per backend, the bundled REAL web client (apps/web/src/features/markets/
   api.ts, esbuild-bundled from the READ-ONLY original modules with this
   run's loopback base injected via --define) runs the consumption chain
   fetchInstruments({assetClass:CRYPTO, q:Bit}) -> fetchInstrument(id) ->
   fetchCandles({instrumentId:id, interval:1d}) through shared/http apiFetch
   with bindHttpAuth; the token is passed at RUNTIME via an environment
   variable and never persisted (the fetch wrapper records its PRESENCE
   only). The chain is recorded as declared steps cl01/cl02/cl03 with
   assertions (selected id == detail id == candles id after decoding; detail
   200; candles 200 with 5 ascending bars; last close == detail lastPrice
   and asOf == detail asOf) and saved to client-chain.json. Java vs Python
   chain results must be zero-diff identical after normalization.
6. Exploratory (NOT gated, source untouched by design): eleven
   parameter-binding probes per backend (unzoned/offset/fractional/empty/
   repeated `to`, `from` without `to`, limit 0/-5/2001, interval=1D, empty
   instrumentId) recorded to exploratory-binding.json with the two-end
   differences listed. Differences are recorded, never fixed from them.
7. Frozen Java gate: this run's 31 Java steps must be identical to the
   round 20 frozen samples - the run referenced by
   iterations/020/evidence/marketdata-read/latest.json: its recorded steps,
   expectations.json, candles-java-expected-vs-actual.json,
   samples.redacted.json and reference.json. Any difference fails the run
   (java-frozen-compare.json).
8. Code identity: the Python public API source files under
   tradepulse_runtime/public_api are SHA-256 recorded into results, next to
   the verified jar identity.
9. Zero-write: per backend, row counts AND content digests of instruments /
   categories / instrument_categories / candles plus the whole-DB table
   counts are captured before the first and after the last query (the
   client chain and the exploratory probes run INSIDE this window and are
   read-only) and must be identical. Zero-notification: the COMPLETE
   finalize_listener result must be an empty list for both backends.
10. Judgement derives mapping status from the recorded data: per backend the
    declared steps must all appear exactly once with at least one assertion
    each, no undeclared steps, all assertions PASS; the two-end steps must
    be zero-diff identical between Java and Python (array order is
    contractual and never normalized); the run must match the controlled
    success reference (reference.json) including artifact identity; the
    frozen Java gate must be clean; cleanup must be confirmed. latest.json
    advances ONLY on a fully passing run. --establish-reference writes the
    reference only after every internal gate passed; an existing
    non-matching reference is never silently replaced (requires --force).
11. --fault injects verification-only faults. reverse-items / mutate-value /
    drop-step act on the REAL run (response monkeypatch hook / real skip /
    real write / real notification); drop-assertions and python-deviation
    edit the recorded observations before judgement; judgement code stays
    fault-blind. --client-fault drives the bundled client chain in a
    deviating mode; the chain assertions must catch it.

Fault kinds (KIND=TARGET[@backend]):
  reverse-items=<step>@<backend>       reverse the real response items array
  mutate-value=<step>@<backend>        change one monetary string in the real body
  drop-step=<step|mapping>@<backend>   really skip one step / a whole mapping
  drop-assertions=<mapping>@<backend>  remove recorded assertions of a mapping
  inject-write=<backend>               real INSERT after the last query
  add-notification=<backend>           real pg_notify before finalize_listener
  python-deviation=<step>              mutate one field in the recorded
                                       clone-python step (backend diff case)

Client chain fault modes (--client-fault MODE@backend, default normal):
  wrong-id    the candles query uses a pre-coded different instrument id
  no-auth     bindHttpAuth gets a null token so the requests go unauthorized
"""

from __future__ import annotations

import argparse
import copy
import fcntl
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import httpx

MY_DIR = Path(__file__).resolve().parent
BATCH_ITER_021 = MY_DIR.parents[1]             # .../iterations/021
ROOT = MY_DIR.parents[5]                       # repository root
COMMON_DIR = ROOT / (
    "pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline")
FROZEN_DIR = ROOT / (
    "pir/2026-11-24-001-java-to-python/iterations/020/evidence/marketdata-read")

MY_RUNS = MY_DIR / "runs"
MY_LATEST_JSON = MY_DIR / "latest.json"
MY_REFERENCE_JSON = MY_DIR / "reference.json"

# Fixed baseline artifact identity (same jar as rounds 18/19/20). The record
# is a READ-ONLY input from the round 20 engine task; --artifact can point at
# an equivalent copy, the jar itself must always be the fixed one.
FIXED_JAR_PATH = "/tmp/pir19-java-baseline-root/7c09c149f6e8/tradepulse-bootstrap-baseline.jar"
FIXED_JAR_SHA256 = "be57b060336843e895c6f69f099247bbb8c9260cfb96a4f61b1c6eb0ddf6b017"
DEFAULT_ARTIFACT_RECORD = ROOT / (
    "pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline/"
    "java-artifact.json")

BACKENDS = ("clone-java", "clone-python")
BACKEND_KINDS = {"clone-java": "java", "clone-python": "python"}
CLONE_DBS = {"clone-java": "pir21_candles_clone_java",
             "clone-python": "pir21_candles_clone_py"}

MAPPING_LIST = "GET /api/v1/marketdata/instruments"
MAPPING_DETAIL = "GET /api/v1/marketdata/instruments/{instrumentId}"
MAPPING_CANDLES = "GET /api/v1/marketdata/candles"
MAPPING_CLIENT = "CLIENT apps/web/src/features/markets/api.ts"

MAPPING_META = {
    MAPPING_LIST: ("InstrumentController", "list"),
    MAPPING_DETAIL: ("InstrumentController", "get"),
    MAPPING_CANDLES: ("CandleController", "list"),
    MAPPING_CLIENT: ("markets/api.ts (apps/web)",
                     "fetchInstruments -> fetchInstrument -> fetchCandles"),
}

FAULT_KINDS = ("reverse-items", "mutate-value", "drop-step", "drop-assertions",
               "inject-write", "add-notification", "python-deviation",
               "regress-ts-format")
CLIENT_FAULT_MODES = ("wrong-id", "no-auth")

CLIENT_ENTRY = MY_DIR / "client/entry.mjs"
CLIENT_BUILD = MY_DIR / "client/build.sh"

# Python public API files whose SHA-256 identities are recorded (tested code
# identity; the uvicorn service runs exactly this source).
CODE_IDENTITY_FILES = (
    "router_marketdata.py", "marketdata_service.py", "store.py",
    "spring_binding.py", "errors.py", "middleware.py", "security.py",
    "auth_service.py", "main.py",
)

SERVICE_LOCK_PATH = Path("/tmp/pir20-services.lock")

SCHEMA_RESULTS = "pir21-marketdata-candles-results/1"
SCHEMA_LATEST = "pir21-marketdata-candles-latest/1"
SCHEMA_REFERENCE = "pir21-marketdata-candles-reference/1"
SCHEMA_FROZEN = "pir21-marketdata-candles-java-frozen/1"
SCHEMA_CLIENT = "pir21-marketdata-candles-client-chain/1"
SCHEMA_EXPLORATORY = "pir21-marketdata-candles-exploratory/1"

_CONFLICTING_DB_ENV = (
    "SPRING_DATASOURCE_URL", "SPRING_DATASOURCE_USERNAME",
    "SPRING_DATASOURCE_PASSWORD", "TRADEPULSE_WORKER_DSN", "DATABASE_URL",
    "PG_DSN", "TRADEPULSE_PUBLIC_API_DSN",
)


# --------------------------------------------------------------------------
# Round 20 shared module: imported from the round 20 engine task's directory
# (this task only imports it, never modifies it).
# --------------------------------------------------------------------------

def _import_common():
    if not (COMMON_DIR / "baseline_common.py").is_file():
        raise RuntimeError(
            f"baseline_common.py missing: {COMMON_DIR / 'baseline_common.py'} "
            f"- this driver only imports the round 20 shared module and never "
            f"creates or modifies anything under java-baseline/")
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
import scenario_marketdata_candles as scenario  # noqa: E402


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

        import run_marketdata_candles as driver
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
        raise RuntimeError(f"missing {path}; the artifact record is a "
                           f"read-only input from the round 20 evidence dir")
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


def _server_steps(backend: str) -> list[str]:
    """Declared steps EXCLUDING the client mapping (the response hooks and
    the step-skip faults act on server steps only)."""
    steps: list[str] = []
    for mapping in scenario.BACKEND_PLAN[backend]:
        if mapping == scenario.MAPPING_CLIENT:
            continue
        steps.extend(scenario.REQUIRED_STEPS[mapping])
    return steps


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
        if target_key not in _server_steps(backend):
            raise ValueError(f"invalid --fault {spec!r}; {target_key!r} is not a "
                             f"server step of {backend}")
        return {"kind": kind, "target": target_key, "backend": backend, "spec": spec}
    if kind == "drop-step":
        if target_key in scenario.STEP_REQUESTS:
            if target_key not in _server_steps(backend):
                raise ValueError(f"invalid --fault {spec!r}; step {target_key!r} "
                                 f"is not a declared server step on {backend}")
            return {"kind": kind, "target": target_key, "backend": backend,
                    "mapping": None, "spec": spec}
        mapping = resolve_mapping_key(target_key)
        if mapping not in scenario.SERVER_MAPPINGS:
            raise ValueError(f"invalid --fault {spec!r}; drop-step supports "
                             f"server mappings only")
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


def parse_client_fault(spec: str) -> dict:
    mode, sep, backend = spec.rpartition("@")
    if not sep or mode not in CLIENT_FAULT_MODES or backend not in BACKENDS:
        raise ValueError(f"invalid --client-fault {spec!r}; expected "
                         f"MODE@backend with MODE in "
                         f"{', '.join(CLIENT_FAULT_MODES)}")
    return {"mode": mode, "backend": backend, "spec": spec}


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


def build_client_runtime(client_faults: list[dict]) -> dict:
    runtime = {backend: {"mode": "normal"} for backend in BACKENDS}
    for fault in client_faults:
        runtime[fault["backend"]]["mode"] = fault["mode"]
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
    diagnostic evidence only (round 19/20 precedent) and never compared -
    they deliberately keep the RAW pre-normalization body and wire URLs; the
    ``backend`` field is attribution metadata (already carried by the
    reference entry wrapper and every assertion id), not comparable content.
    Dynamic in-window timestamps were already normalized to '<ts>' at record
    time and the loopback ports of the two backends to the shared
    '127.0.0.1:<port>' alias (registered in the normalizer), so everything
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


def _is_client_assertion(item: dict) -> bool:
    return item.get("mapping") == scenario.MAPPING_CLIENT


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
# Round 21: bundled real web client chain (cl01/cl02/cl03)
# --------------------------------------------------------------------------


def build_client_bundle(suite, backend: str, api_base: str) -> Path:
    """Bundle the READ-ONLY web client modules with THIS run's loopback base
    injected at build time (esbuild --define of
    import.meta.env.VITE_API_BASE_URL, which shared/http/client.ts reads)."""
    bundle = MY_DIR / "client" / f"bundle-{backend}.cjs"
    command = ["bash", str(CLIENT_BUILD), api_base, str(bundle)]
    proc = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or not bundle.is_file():
        raise RuntimeError(
            f"client bundle build failed for {backend}: rc={proc.returncode} "
            f"stderr={proc.stderr[-400:]!r}")
    suite.log(f"client bundle built for {backend}: {bundle} (base={api_base})")
    return bundle


def run_client_chain(suite, backend: str, bundle: Path, access_token: str,
                     mode: str) -> dict:
    """Run the bundled chain in Node; the token travels via the environment
    at RUNTIME only and is never recorded (presence is recorded instead)."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("PIR21_")}
    env["PIR21_TOKEN"] = access_token
    env["PIR21_CHAIN_MODE"] = mode
    proc = subprocess.run(["node", str(bundle)], capture_output=True,
                          text=True, timeout=120, env=env,
                          cwd=str(MY_DIR / "client"))
    if proc.returncode != 0:
        raise RuntimeError(
            f"client chain bundle failed on {backend}: rc={proc.returncode} "
            f"stderr={proc.stderr[-400:]!r}")
    try:
        record = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"client chain output is not JSON on {backend}: {exc}; "
            f"stdout head={proc.stdout[:200]!r}") from None
    record["mode"] = mode
    record["bundle"] = f"client/bundle-{backend}.cjs"
    record["bundle_sha256"] = common.sha256_file(bundle)
    return record


def _client_request_rows(record: dict) -> tuple[dict | None, dict | None, dict | None]:
    list_req = detail_req = candles_req = None
    for row in record.get("requests") or []:
        parts = urlsplit(row.get("url") or "")
        if parts.path == "/api/v1/marketdata/instruments" and list_req is None:
            list_req = row
        elif parts.path.startswith("/api/v1/marketdata/instruments/") \
                and detail_req is None:
            detail_req = row
        elif parts.path == "/api/v1/marketdata/candles" and candles_req is None:
            candles_req = row
    return list_req, detail_req, candles_req


def _path_query(req: dict | None) -> dict:
    parts = urlsplit((req or {}).get("url") or "")
    return {"path": parts.path, "query": parts.query}


def _same_json(a, b) -> bool:
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def record_client_steps(ctx, suite, record: dict, mode: str, chain_sql: dict,
                        chain_delta: int) -> dict:
    """Record the bundled client chain as declared steps cl01/cl02/cl03 with
    assertions; returns the comparison summary for client-chain.json."""
    mapping = scenario.MAPPING_CLIENT
    asserter = ctx.asserter
    list_req, detail_req, candles_req = _client_request_rows(record)
    selected = record.get("selected") or {}
    chosen = selected.get("instrumentId")
    list_body = (list_req or {}).get("body") or {}
    list_items = list_body.get("items") or []
    detail_status = (detail_req or {}).get("status")
    detail_body = (detail_req or {}).get("body") or {}
    candles_status = (candles_req or {}).get("status")
    candles_body = (candles_req or {}).get("body") or {}
    candles_items = candles_body.get("items") or []
    candles_query_decoded = parse_qs(
        urlsplit((candles_req or {}).get("url") or "").query).get(
        "instrumentId", [None])[0]

    def request_doc(req: dict | None) -> dict:
        request = {"method": "GET", "url": (req or {}).get("url") or "",
                   "headers": {}}
        if (req or {}).get("hasAuth"):
            request["headers"] = {
                "Authorization":
                    f"Bearer {getattr(ctx, 'bearer_alias', '<bearer>')}"}
        return request

    def response_doc(req: dict | None) -> dict:
        return {"status": (req or {}).get("status"),
                "contentType": (req or {}).get("contentType"),
                "body": (req or {}).get("body")}

    # ---- cl01: the search (fetchInstruments) ----
    expected_url_cl01 = {"path": "/api/v1/marketdata/instruments",
                         "query": "assetClass=CRYPTO&q=Bit&page=0&size=50"}
    asserter.check("cl01", mapping, "http", 200, (list_req or {}).get("status"),
                   (list_req or {}).get("status") == 200)
    asserter.check("cl01", mapping, "has-auth", True,
                   bool((list_req or {}).get("hasAuth")),
                   bool((list_req or {}).get("hasAuth")))
    asserter.check("cl01", mapping, "url", expected_url_cl01,
                   _path_query(list_req), _path_query(list_req) == expected_url_cl01)
    asserter.check("cl01", mapping, "body",
                   {"status": 200, "body": scenario.EXPECTED["li03"]["body"]},
                   {"status": (list_req or {}).get("status"), "body": list_body},
                   (list_req or {}).get("status") == 200
                   and _same_json(list_body, scenario.EXPECTED["li03"]["body"]))
    asserter.check(
        "cl01", mapping, "selection",
        {"from": "items[0].instrumentId", "item_count": 1,
         "symbol": "BTCUSDT", "instrumentId": scenario.BTC_ID},
        {"from": selected.get("from"), "item_count": selected.get("item_count"),
         "symbol": selected.get("symbol"), "instrumentId": chosen},
        selected.get("from") == "items[0].instrumentId"
        and selected.get("item_count") == 1
        and chosen is not None and bool(list_items)
        and chosen == list_items[0].get("instrumentId")
        and list_items[0].get("symbol") == "BTCUSDT")
    asserter.check("cl01", mapping, "chain-sql", {"unchanged": True},
                   {"unchanged": chain_sql["ok"]}, chain_sql["ok"])
    asserter.check("cl01", mapping, "chain-notification", 0, chain_delta,
                   chain_delta == 0)

    # ---- cl02: the detail (fetchInstrument with the SAME selected id) ----
    encoded_chosen = quote(chosen or "", safe="")
    expected_url_cl02 = {"path": f"/api/v1/marketdata/instruments/{encoded_chosen}",
                         "query": ""}
    asserter.check("cl02", mapping, "http", 200, detail_status,
                   detail_status == 200)
    asserter.check("cl02", mapping, "url", expected_url_cl02,
                   _path_query(detail_req), _path_query(detail_req) == expected_url_cl02)
    asserter.check("cl02", mapping, "body",
                   {"status": 200, "body": scenario.EXPECTED["de01"]["body"]},
                   {"status": detail_status, "body": detail_body},
                   detail_status == 200
                   and _same_json(detail_body, scenario.EXPECTED["de01"]["body"]))
    asserter.check("cl02", mapping, "id", {"selected": chosen},
                   {"detail_body": detail_body.get("instrumentId")},
                   chosen is not None
                   and detail_body.get("instrumentId") == chosen)

    # ---- cl03: the candles query (fetchCandles with the SAME selected id) --
    expected_url_cl03 = {"path": "/api/v1/marketdata/candles",
                         "query": (f"instrumentId={encoded_chosen}"
                                   "&interval=1d&limit=300")}
    exp_items = scenario.EXPECTED["ca01"]["body"]["items"]
    open_times = [item.get("openTime") for item in candles_items]
    ascending = bool(open_times) and all(
        left < right for left, right in zip(open_times, open_times[1:]))
    asserter.check("cl03", mapping, "http", 200, candles_status,
                   candles_status == 200)
    asserter.check("cl03", mapping, "url", expected_url_cl03,
                   _path_query(candles_req),
                   _path_query(candles_req) == expected_url_cl03)
    asserter.check(
        "cl03", mapping, "id-chain",
        {"selected": chosen, "detail": detail_body.get("instrumentId")},
        {"candles_query_decoded": candles_query_decoded},
        chosen is not None and candles_query_decoded == chosen
        and detail_body.get("instrumentId") == chosen)
    asserter.check(
        "cl03", mapping, "order",
        {"ascending": True, "count": len(exp_items),
         "first_openTime": exp_items[0]["openTime"],
         "last_openTime": exp_items[-1]["openTime"]},
        {"ascending": ascending, "count": len(open_times),
         "first_openTime": open_times[0] if open_times else None,
         "last_openTime": open_times[-1] if open_times else None},
        ascending and len(open_times) == len(exp_items)
        and open_times == [item["openTime"] for item in exp_items])
    asserter.check(
        "cl03", mapping, "price-match",
        {"close": detail_body.get("lastPrice"), "asOf": detail_body.get("asOf")},
        {"close": candles_items[-1].get("close") if candles_items else None,
         "asOf": candles_body.get("asOf")},
        bool(candles_items)
        and candles_items[-1].get("close") == detail_body.get("lastPrice")
        and candles_body.get("asOf") == detail_body.get("asOf"))
    asserter.check("cl03", mapping, "body",
                   {"status": 200, "body": scenario.EXPECTED["ca01"]["body"]},
                   {"status": candles_status, "body": candles_body},
                   candles_status == 200
                   and _same_json(candles_body, scenario.EXPECTED["ca01"]["body"]))

    # ---- persist the three declared steps (normalized like server steps) ---
    for step_id, req in (("cl01", list_req), ("cl02", detail_req),
                         ("cl03", candles_req)):
        normalized_request = ctx.normalizer.normalize(
            ctx.redactor.redact(request_doc(req)))
        normalized_response = ctx.normalizer.normalize(
            response_doc(req), ts_bounds=getattr(ctx, "ts_bounds", None))
        notes = {"wire_url": (req or {}).get("url"), "bundle_mode": mode,
                 "note": "raw wire URL (unnormalized loopback port); the "
                         "normalized request.url uses the shared "
                         "127.0.0.1:<port> alias"}
        step = {
            "id": step_id,
            "mapping": mapping,
            "request": normalized_request,
            "response": normalized_response,
            "sql": {"tables": chain_sql["after"], "related": {}},
            "notifications_delta": chain_delta,
            "notes": ctx.redactor.redact(notes),
        }
        step["backend"] = ctx.clone
        ctx.steps.append(step)

    return {
        "selected_id": chosen,
        "detail_id": detail_body.get("instrumentId"),
        "candles_query_id_decoded": candles_query_decoded,
        "ids_equal": chosen is not None
        and detail_body.get("instrumentId") == chosen
        and candles_query_decoded == chosen,
        "candles_count": len(candles_items),
        "first_open_time": open_times[0] if open_times else None,
        "last_open_time": open_times[-1] if open_times else None,
        "detail_last_price": detail_body.get("lastPrice"),
        "detail_as_of": detail_body.get("asOf"),
        "candles_last_close": (candles_items[-1].get("close")
                               if candles_items else None),
        "candles_as_of": candles_body.get("asOf"),
        "close_matches_detail": bool(candles_items)
        and candles_items[-1].get("close") == detail_body.get("lastPrice"),
        "as_of_matches_detail": candles_body.get("asOf") == detail_body.get("asOf"),
    }


# --------------------------------------------------------------------------
# Round 21: exploratory parameter-binding probes (NOT gated)
# --------------------------------------------------------------------------


def run_exploratory(ctx, port: int, access_token: str) -> list[dict]:
    rows = []
    headers = {"Authorization": f"Bearer {access_token}"}
    for ex_id, name, path in scenario.EXPLORATORY_REQUESTS:
        response = httpx.get(f"http://127.0.0.1:{port}{path}",
                             headers=headers, timeout=30)
        try:
            body = response.json()
        except ValueError:
            body = response.text[:2000]
        rows.append({"id": ex_id, "name": name,
                     "query": path.split("?", 1)[-1],
                     "status": response.status_code,
                     "contentType": response.headers.get("content-type"),
                     "body": ctx.redactor.redact(body)})
    return rows


# --------------------------------------------------------------------------
# Round 21: frozen round 20 Java gate
# --------------------------------------------------------------------------


def _shape_normalize_raw(value):
    """Normalize ONLY the dynamic default-error timestamp to '<ts>' when it
    has the contractual Java shape (3ms digits + Z); anything else - in
    particular a deviating shape - is kept verbatim so it can never compare
    equal across runs."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key == "timestamp" and isinstance(item, str) \
                    and scenario.JAVA_TS_SHAPE_RE.match(item):
                out[key] = "<ts>"
            else:
                out[key] = _shape_normalize_raw(item)
        return out
    if isinstance(value, list):
        return [_shape_normalize_raw(item) for item in value]
    return value


def _flat_steps(doc: dict, backend: str | None = None) -> list[dict]:
    steps: list[dict] = list(doc.get("steps", []))
    for mapping in doc.get("mappings", []):
        steps.extend(mapping.get("steps", []))
    if backend is not None:
        steps = [step for step in steps if step.get("backend") == backend]
    return steps


def build_frozen_compare(suite, results_by_backend: dict, candles_detail: list,
                         samples: dict) -> dict:
    """Compare this run's 31 Java steps against the round 20 frozen samples.

    Frozen inputs (all read-only): the run referenced by the round 20
    marketdata-read latest.json (recorded steps incl. raw bodies,
    expectations.json, candles-java-expected-vs-actual.json,
    samples.redacted.json) plus the round 20 reference.json. Returns the
    report; frozen_diff_count == 0 means identical."""
    report: dict = {
        "schema": SCHEMA_FROZEN,
        "run_id": suite.RUN_ID,
        "source": None,
        "inputs": {},
        "step_compare": [],
        "raw_compare": [],
        "expectations": {},
        "candles_expected_vs_actual": {},
        "samples": {},
        "reference_steps": {},
        "first_differences": [],
        "frozen_diff_count": None,
    }
    latest_path = FROZEN_DIR / "latest.json"
    if not latest_path.is_file():
        report["error"] = f"frozen latest.json missing: {latest_path}"
        report["frozen_diff_count"] = -1
        return report
    latest = json.loads(latest_path.read_text(encoding="utf-8"))
    run_dir_value = latest.get("run_dir", "")
    frozen_run_dir = Path(run_dir_value) if Path(run_dir_value).is_absolute() \
        else FROZEN_DIR / run_dir_value
    inputs = {
        "latest.json": latest_path,
        "results.json": frozen_run_dir / "results.json",
        "expectations.json": frozen_run_dir / "expectations.json",
        "candles-java-expected-vs-actual.json":
            frozen_run_dir / "candles-java-expected-vs-actual.json",
        "samples.redacted.json": frozen_run_dir / "samples.redacted.json",
        "reference.json": FROZEN_DIR / "reference.json",
    }
    for name, path in inputs.items():
        if not path.is_file():
            report["error"] = f"frozen input missing: {name}: {path}"
            report["frozen_diff_count"] = -1
            return report
        report["inputs"][name] = common.sha256_file(path)
    report["source"] = {"latest": str(latest_path),
                        "run_id": latest.get("run_id", run_dir_value),
                        "run_dir": str(frozen_run_dir)}

    frozen_results = json.loads(inputs["results.json"].read_text(encoding="utf-8"))
    frozen_java = {step["id"]: step for step in
                   _flat_steps(frozen_results, "clone-java")}
    ours_java = {step["id"]: step for step in
                 _flat_steps(results_by_backend.get("clone-java", {}),
                             "clone-java")
                 if step["mapping"] != scenario.MAPPING_CLIENT}

    diff_count = 0

    # 1) the 31 recorded steps (normalized comparable docs)
    step_rows = []
    for step_id in sorted(set(frozen_java) | set(ours_java)):
        row: dict = {"step": step_id}
        if step_id not in frozen_java:
            row["diffs"] = ["step missing in the frozen round 20 samples"]
            diff_count += 1
        elif step_id not in ours_java:
            row["diffs"] = ["step missing in this run"]
            diff_count += 1
        else:
            diffs = deep_diff(comparable_step(frozen_java[step_id]),
                              comparable_step(ours_java[step_id]))
            row["diffs"] = diffs
            diff_count += bool(diffs)
        if row.get("diffs"):
            report["first_differences"].append(
                f"step {step_id}: {row['diffs'][0][:160]}")
        step_rows.append(row)
    report["step_compare"] = step_rows

    # 2) the RAW pre-normalization bodies (dynamic default-error timestamps
    #    shape-normalized, see _shape_normalize_raw)
    raw_rows = []
    for step_id in sorted(set(frozen_java) & set(ours_java)):
        frozen_raw = (frozen_java[step_id].get("notes") or {}).get("raw_response_body")
        ours_raw = (ours_java[step_id].get("notes") or {}).get("raw_response_body")
        if frozen_raw is None and ours_raw is None:
            continue
        if frozen_raw is None or ours_raw is None:
            raw_rows.append({"step": step_id,
                             "diffs": ["raw body present on only one side"]})
            diff_count += 1
            report["first_differences"].append(
                f"raw {step_id}: present on only one side")
            continue
        diffs = deep_diff(_shape_normalize_raw(frozen_raw),
                          _shape_normalize_raw(ours_raw))
        raw_rows.append({"step": step_id, "diffs": diffs})
        diff_count += bool(diffs)
        if diffs:
            report["first_differences"].append(
                f"raw {step_id}: {diffs[0][:160]}")
    report["raw_compare"] = raw_rows

    # 3) expectations (expected bodies + step request catalog)
    ours_expectations = {
        "expected": scenario.EXPECTED,
        "step_requests": {key: value[0] for key, value in
                          scenario.STEP_REQUESTS.items()},
    }
    frozen_expectations_doc = json.loads(
        inputs["expectations.json"].read_text(encoding="utf-8"))
    exp_diffs = []
    for section in ("expected", "step_requests"):
        if not _same_json(ours_expectations.get(section),
                          frozen_expectations_doc.get(section)):
            exp_diffs.append(f"expectations section {section} differs vs frozen")
    report["expectations"] = {
        "sections_compared": ["expected", "step_requests"],
        "sections_skipped": ["backend_plan (declared plan legitimately "
                             "extended in round 21)", "required_steps",
                             "seed_expected_counts"],
        "diffs": exp_diffs, "identical": not exp_diffs,
    }
    diff_count += len(exp_diffs)
    report["first_differences"].extend(exp_diffs)

    # 4) candles Java expected-vs-actual (this run's list vs frozen list)
    frozen_candles = json.loads(
        inputs["candles-java-expected-vs-actual.json"].read_text(encoding="utf-8"))
    candle_diffs = []
    frozen_candle_steps = frozen_candles.get("steps", [])
    if len(frozen_candle_steps) != len(candles_detail):
        candle_diffs.append(
            f"candles step count {len(frozen_candle_steps)} != "
            f"{len(candles_detail)}")
    for frozen_row, ours_row in zip(frozen_candle_steps, candles_detail):
        for key in ("step", "expected_status", "expected_body",
                    "actual_status", "actual_body", "match"):
            if not _same_json(frozen_row.get(key), ours_row.get(key)):
                candle_diffs.append(
                    f"candles step {ours_row.get('step')} field {key} differs "
                    f"vs frozen")
    report["candles_expected_vs_actual"] = {
        "diffs": candle_diffs, "identical": not candle_diffs}
    diff_count += len(candle_diffs)
    report["first_differences"].extend(candle_diffs[:3])

    # 5) java samples per server mapping
    frozen_samples = json.loads(
        inputs["samples.redacted.json"].read_text(encoding="utf-8"))
    sample_diffs = []
    for mapping in scenario.SERVER_MAPPINGS:
        frozen_entries = [entry for entry in
                          frozen_samples.get("mappings", {}).get(mapping, [])
                          if entry.get("backend") == "clone-java"]
        ours_entries = [entry for entry in
                        samples.get(mapping, [])
                        if entry.get("backend") == "clone-java"]
        if not _same_json(frozen_entries, ours_entries):
            sample_diffs.append(f"java samples for {mapping} differ vs frozen")
    report["samples"] = {"diffs": sample_diffs, "identical": not sample_diffs}
    diff_count += len(sample_diffs)
    report["first_differences"].extend(sample_diffs[:3])

    # 6) the java entries of the round 20 reference.json
    frozen_reference = json.loads(
        inputs["reference.json"].read_text(encoding="utf-8"))
    ref_java = sorted(
        (entry["step"] for entry in frozen_reference.get("steps", [])
         if entry.get("backend") == "clone-java"),
        key=lambda step: step["id"])
    ours_java_sorted = sorted(
        (comparable_step(step) for step in ours_java.values()),
        key=lambda step: step["id"])
    ref_diffs = []
    if len(ref_java) != len(ours_java_sorted):
        ref_diffs.append(f"java step count vs reference {len(ref_java)} != "
                         f"{len(ours_java_sorted)}")
    for ref_entry, ours_entry in zip(ref_java, ours_java_sorted):
        if not _same_json(ref_entry, ours_entry):
            ref_diffs.append(f"step {ours_entry.get('id')} differs vs the "
                             f"frozen round 20 reference")
    report["reference_steps"] = {"diffs": ref_diffs, "identical": not ref_diffs}
    diff_count += len(ref_diffs)
    report["first_differences"].extend(ref_diffs[:3])

    report["frozen_diff_count"] = diff_count
    return report


# --------------------------------------------------------------------------
# Round 21: Python code identity
# --------------------------------------------------------------------------


def collect_code_identity() -> dict:
    base = common.ROOT / "runtime/python/tradepulse_runtime/public_api"
    files: dict[str, str | None] = {}
    for name in CODE_IDENTITY_FILES:
        path = base / name
        files[f"public_api/{name}"] = (
            common.sha256_file(path) if path.is_file() else None)
    return {"python_public_api": files, "base_dir": str(base)}


# --------------------------------------------------------------------------
# Service starters (modeled on the round 20 marketdata-read driver)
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

    Modeled on the round 20 marketdata-read start_python_backend; STRIPS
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
            " VALUES ('BINANCE:SPOT:FAULT-PIR21','CRYPTO','BINANCE','FAULTUSDT',"
            " 'Fault Pir21','F','USDT','SPOT','ACTIVE', now(), now())")
    return "inserted BINANCE:SPOT:FAULT-PIR21 into instruments"


def add_notification(suite, dsn: str) -> str:
    """Fault: one real candle_updated notification via pg_notify."""
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_notify('candle_updated', "
            "'{\"pir21\":\"fault-add-notification\"}')")
    return "sent candle_updated via pg_notify"


def replay_backend(suite, backend: str, port: int, dsn: str, listener, redactor,
                   normalizer, ts_bounds, runtime_faults: dict, access_token: str,
                   bearer_alias: str) -> tuple[dict, common.ScenarioContext]:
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
    suite.log(f"{backend}: server steps={len(ctx.steps)} "
              f"assertions={len(asserter.items)} failed={asserter.failed}")
    return {"steps": ctx.steps, "assertions": asserter.items}, ctx


def run_client_and_exploratory(suite, backend: str, ctx, port: int,
                               dsn: str, listener, access_token: str,
                               mode: str) -> tuple[dict, list[dict]]:
    """Round 21 per-backend extras, INSIDE the zero-write window: the bundled
    real web client chain (recorded as cl01..cl03) and the exploratory
    parameter-binding probes (not gated). Both are read-only."""
    bundle = build_client_bundle(suite, backend, f"http://127.0.0.1:{port}")
    chain_before = scenario.table_snapshot_dsn(suite, dsn)
    chain_notifs_before = len(listener.payloads)
    record = run_client_chain(suite, backend, bundle, access_token, mode)
    chain_delta = len(listener.payloads) - chain_notifs_before
    chain_after = scenario.table_snapshot_dsn(suite, dsn)
    chain_sql = {"before": chain_before, "after": chain_after,
                 "ok": chain_before == chain_after}
    comparisons = record_client_steps(ctx, suite, record, mode, chain_sql,
                                      chain_delta)
    record["comparisons"] = comparisons
    record["sql_unchanged"] = chain_sql["ok"]
    suite.log(f"{backend} client chain mode={mode} "
              f"sql_unchanged={chain_sql['ok']} notification_delta={chain_delta}")
    exploratory_rows = run_exploratory(ctx, port, access_token)
    suite.log(f"{backend} exploratory probes: {len(exploratory_rows)} "
              f"(not gated)")
    return record, exploratory_rows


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
                             "round 20 record; the jar must still be the FIXED "
                             "baseline jar)")
    parser.add_argument("--label", default="marketdata-candles")
    parser.add_argument("--establish-reference", action="store_true",
                        help="(re)write reference.json after this run passes "
                             "every internal gate")
    parser.add_argument("--force", action="store_true",
                        help="with --establish-reference: allow replacing an "
                             "EXISTING reference that this run does not match")
    parser.add_argument("--fault", action="append", default=[],
                        metavar="KIND=TARGET@backend",
                        help="verification-only fault (see module docstring)")
    parser.add_argument("--client-fault", action="append", default=[],
                        metavar="MODE@backend",
                        help="drive the bundled client chain in a deviating "
                             "mode: wrong-id or no-auth")
    args = parser.parse_args()

    started = time.time()

    try:
        faults = [parse_fault(spec) for spec in args.fault]
    except ValueError as exc:
        print(f"invalid --fault: {exc}", file=sys.stderr)
        return 2
    try:
        client_faults = [parse_client_fault(spec) for spec in args.client_fault]
    except ValueError as exc:
        print(f"invalid --client-fault: {exc}", file=sys.stderr)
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
    code_identity = collect_code_identity()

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
        "schema": "pir21-marketdata-candles-expectations/1",
        "run_id": suite.RUN_ID,
        "note": "built by scenario_marketdata_candles.build_expected() at "
                "module import, before any service was started; Java-derived "
                "expectation language (money strings, changePct, ISO instants, "
                "order, filters, paging, candle boundaries)",
        "seed_expected_counts": scenario.SEED_EXPECTED_COUNTS,
        "expected": scenario.EXPECTED,
        "step_requests": {k: v[0] for k, v in scenario.STEP_REQUESTS.items()},
        "required_steps": scenario.REQUIRED_STEPS,
        "backend_plan": {k: list(v) for k, v in scenario.BACKEND_PLAN.items()},
        "exploratory_requests": [
            {"id": ex_id, "name": name, "path": path}
            for ex_id, name, path in scenario.EXPLORATORY_REQUESTS],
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
    client_runtime = build_client_runtime(client_faults)
    suite.log(f"round21 marketdata-candles run={suite.RUN_ID} dir={run_dir}")
    suite.log(f"harness values overridden to this workspace: {overridden or 'none needed'}")
    suite.log(f"artifact={artifact_used['jar_path']} sha256={artifact['jar_sha256']} "
              f"classes_digest={artifact['classes_digest']}")
    suite.log(f"faults: {[f['spec'] for f in faults] or 'none'}")
    suite.log(f"client faults: {[f['spec'] for f in client_faults] or 'none'}")

    env_secrets = {
        "TRADEPULSE_JWT_SECRET": jwt_secret,
        "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": ingest_secret,
        "TRADEPULSE_SECRETS_AES_KEY": aes_key,
    }

    resources = suite.Resources()
    body_failure: BaseException | None = None
    cleanup_diagnostic: str | None = None
    results_by_backend: dict[str, dict] = {}
    backend_ctx: dict[str, common.ScenarioContext] = {}
    zero_write: dict[str, dict] = {}
    final_notifications: dict[str, list[str]] = {}
    fault_actions: list[dict] = []
    seed_summary: dict = {}
    access_token: str | None = None
    client_modes: dict[str, str] = {}
    client_records: dict[str, dict] = {}
    exploratory_rows: dict[str, list] = {}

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
        normalizer.register_value(f"127.0.0.1:{port}", "127.0.0.1:<port>")
        data, ctx = replay_backend(
            suite, backend, port, dsn_by_backend[backend], listener, redactor,
            normalizer, ts_bounds, runtime_faults, access_token, "<access:seedA>")
        results_by_backend[backend] = data
        backend_ctx[backend] = ctx
        client_modes[backend] = client_runtime[backend]["mode"]
        record, exploratory_rows[backend] = run_client_and_exploratory(
            suite, backend, ctx, port, dsn_by_backend[backend], listener,
            access_token, client_modes[backend])
        client_records[backend] = record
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
        normalizer.register_value(f"127.0.0.1:{port}", "127.0.0.1:<port>")
        data, ctx = replay_backend(
            suite, backend, port, dsn_by_backend[backend], listener, redactor,
            normalizer, ts_bounds, runtime_faults, access_token, "<access:seedA>")
        results_by_backend[backend] = data
        backend_ctx[backend] = ctx
        client_modes[backend] = client_runtime[backend]["mode"]
        record, exploratory_rows[backend] = run_client_and_exploratory(
            suite, backend, ctx, port, dsn_by_backend[backend], listener,
            access_token, client_modes[backend])
        client_records[backend] = record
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

    # ---- round 21: client chain gate reasons ----
    client_chain_failed: dict[str, bool] = {}
    for backend in BACKENDS:
        if not results_by_backend:
            break
        failed_cl = [
            item for item in results_by_backend.get(backend, {}).get("assertions", [])
            if _is_client_assertion(item) and item["result"] == "FAIL"]
        client_chain_failed[backend] = bool(failed_cl)
        if failed_cl:
            failure_reasons.append(
                f"client chain failed on {backend} "
                f"(mode={client_modes.get(backend, 'normal')}): "
                f"first failing assertion {failed_cl[0]['id']}")

    # ---- round 21: exploratory records (not gated) ----
    # The two-end comparison normalizes the F1a dynamic default-error
    # timestamp (3ms digits + Z -> <ts>) so the differ flag signals real
    # behavioral differences, not the clock; the raw bodies recorded above
    # keep their verbatim timestamps.
    exploratory_diffs: list[dict] = []
    exploratory_diff_count = 0
    if exploratory_rows:
        for ex_id, name, _path in scenario.EXPLORATORY_REQUESTS:
            java_row = next((row for row in exploratory_rows.get("clone-java", [])
                             if row["id"] == ex_id), None)
            python_row = next((row for row in exploratory_rows.get("clone-python", [])
                               if row["id"] == ex_id), None)
            diffs = deep_diff(
                {"status": java_row and java_row.get("status"),
                 "body": _shape_normalize_raw(java_row and java_row.get("body"))},
                {"status": python_row and python_row.get("status"),
                 "body": _shape_normalize_raw(python_row and python_row.get("body"))})
            exploratory_diffs.append({"id": ex_id, "name": name,
                                      "diffs": diffs,
                                      "differ": bool(diffs)})
        exploratory_diff_count = sum(1 for row in exploratory_diffs
                                     if row["differ"])
        suite.log(f"exploratory probes: {exploratory_diff_count} of "
                  f"{len(exploratory_diffs)} differ between the backends "
                  f"(recorded only, not gated; F1a timestamp shape "
                  f"normalized in the diff)")

    # ---- round 21: frozen round 20 java gate ----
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
                      and _same_json(step["response"]["body"], expected["body"])),
        })
    samples = build_samples(results_by_backend)
    frozen_report: dict = {
        "schema": SCHEMA_FROZEN, "run_id": suite.RUN_ID, "status": "skipped",
        "frozen_diff_count": None,
    }
    if body_failure is None:
        frozen_report = build_frozen_compare(suite, results_by_backend,
                                             candles_detail, samples)
        if frozen_report.get("frozen_diff_count") != 0:
            head = (frozen_report.get("error")
                    or "; ".join(frozen_report.get("first_differences", [])[:3]))
            failure_reasons.append(
                f"this run's Java responses differ from the frozen round 20 "
                f"samples (frozen_diff_count="
                f"{frozen_report.get('frozen_diff_count')}): {head[:300]}")
        else:
            suite.log("frozen java gate: 0 differences vs the round 20 samples")
    else:
        failure_reasons.append(
            "frozen java compare skipped: the replay did not complete cleanly")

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

    client_chain_ok = bool(results_by_backend) and bool(client_records) and all(
        not client_chain_failed.get(backend, True) for backend in BACKENDS)

    results = {
        "schema": SCHEMA_RESULTS,
        "run_id": suite.RUN_ID,
        "label": args.label,
        "workspace_root": str(common.ROOT),
        "artifact": artifact,
        "artifact_used": artifact_used,
        "code_identity": code_identity,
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
        "frozen_java_compare": {
            "source": frozen_report.get("source"),
            "frozen_diff_count": frozen_report.get("frozen_diff_count"),
            "report_file": "java-frozen-compare.json",
        },
        "client_chain": {
            "entry": "client/entry.mjs",
            "build_script": "client/build.sh",
            "modes": client_modes,
            "ok": client_chain_ok,
            "sql_unchanged": {backend: client_records.get(backend, {}).get("sql_unchanged")
                              for backend in BACKENDS},
            "comparisons": {backend: client_records.get(backend, {}).get("comparisons")
                            for backend in BACKENDS},
            "record_file": "client-chain.json",
        },
        "exploratory": {
            "file": "exploratory-binding.json",
            "request_count": len(scenario.EXPLORATORY_REQUESTS),
            "difference_count": exploratory_diff_count,
            "gated": False,
            "note": "exploratory parameter-binding probes; differences are "
                    "recorded, never fixed from them",
        },
        "fault_injection": fault_report if args.fault else None,
        "client_fault_injection": [f["spec"] for f in client_faults] or None,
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
        "schema": "pir21-marketdata-candles-assertions/1",
        "run_id": suite.RUN_ID,
        "total": len(results["assertions"]),
        "failed": failed_assertions,
        "assertions": results["assertions"],
    })
    common.dump_json(run_dir / "compare.json", {
        "schema": "pir21-marketdata-candles-compare/1",
        "run_id": suite.RUN_ID,
        "backend_diff_count": len(backend_diffs),
        "backend_diffs": backend_diffs[:20],
        "reference": reference_status,
        "note": "runs are compared against reference.json and across the two "
                "backends; recorded array order is contractual and compared "
                "as recorded",
    })
    common.dump_json(run_dir / "backend-compare.json", {
        "schema": "pir21-marketdata-candles-backend-compare/1",
        "run_id": suite.RUN_ID,
        "steps": backend_compare_detail,
    })
    common.dump_json(run_dir / "candles-java-expected-vs-actual.json", {
        "schema": "pir21-marketdata-candles-candles-java/1",
        "run_id": suite.RUN_ID,
        "note": "Java candles GET: precomputed expectations vs measured "
                "responses, including boundary (to strict / from+to inclusive), "
                "limit, ascending order, last-bar source/asOf, empty result "
                "and the two rejections; this list is compared 1:1 with the "
                "round 20 frozen file by the frozen java gate",
        "steps": candles_detail,
    })
    common.dump_json(run_dir / "samples.redacted.json", {
        "schema": "pir21-marketdata-candles-samples/1",
        "run_id": suite.RUN_ID,
        "mappings": samples,
    })
    common.dump_json(run_dir / "final-notifications.json", {
        "schema": "pir21-marketdata-candles-final-notifications/1",
        "run_id": suite.RUN_ID,
        "backends": final_notifications,
        "empty": all(not payloads for payloads in final_notifications.values()),
    })
    client_two_end = [entry for entry in backend_compare_detail
                      if str(entry.get("step", "")).startswith("cl")]
    common.dump_json(run_dir / "client-chain.json", {
        "schema": SCHEMA_CLIENT,
        "run_id": suite.RUN_ID,
        "entry": "client/entry.mjs",
        "build_script": "client/build.sh",
        "modes": client_modes,
        "backends": redactor.redact(client_records),
        "two_end_step_diffs": client_two_end,
        "note": "the REAL apps/web module chain (fetchInstruments -> "
                "fetchInstrument -> fetchCandles) per backend: selected id, "
                "wire URLs, Authorization PRESENCE (never the token), full "
                "response bodies and the cross-checks",
    })
    common.dump_json(run_dir / "exploratory-binding.json", {
        "schema": SCHEMA_EXPLORATORY,
        "run_id": suite.RUN_ID,
        "note": "exploratory parameter-binding probes on GET "
                "/api/v1/marketdata/candles; NOT part of the 31 declared "
                "steps, NOT gated; differences are recorded, never fixed "
                "from them; the two-end diff normalizes the F1a dynamic "
                "default-error timestamp (3ms digits + Z -> <ts>), the "
                "recorded bodies keep their raw values",
        "requests": exploratory_rows,
        "differences": exploratory_diffs,
        "difference_count": exploratory_diff_count,
    })
    common.dump_json(run_dir / "java-frozen-compare.json", frozen_report)
    second_pass = common.sanitize_run_dir(run_dir, redactor)
    merged_report = dict(sanitize_report)
    for alias, count in second_pass.items():
        merged_report[alias] = merged_report.get(alias, 0) + count
    if second_pass:
        results["cleanup"]["sanitized_aliases"] = merged_report
        results["exit_code"] = 0 if exit_ok else 1
        common.dump_json(run_dir / "results.json", results)
    common.dump_json(run_dir / "sanitize-report.json", {
        "schema": "pir21-marketdata-candles-sanitize-report/1",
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
        print(f"marketdata-candles run did not pass cleanly; see {run_dir}",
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
        "frozen_java_ok": frozen_report.get("frozen_diff_count") == 0,
        "client_chain_ok": client_chain_ok,
        "exit_code": 0,
        "finished": datetime.now(timezone.utc).isoformat(),
    })
    if body_failure is not None:  # pragma: no cover - exit_ok excludes this
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
