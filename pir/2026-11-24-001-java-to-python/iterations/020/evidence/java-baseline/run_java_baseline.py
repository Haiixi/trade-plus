"""Round 20 Java behavior baseline: replay 11 mappings on two seeded clones.

Run from any checkout root (every path derives from this file's location):
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline/run_java_baseline.py \
    [--artifact PATH] [--build] [--label NAME] [--establish-reference] \
    [--fault KIND=TARGET]...

Uses the reviewed round 9 harness for the temporary PG16 cluster, workspace
acquisition and cleanup. Seeds one base database through the real
``POST /api/v1/auth/register`` and ``POST /api/v1/auth/login`` endpoints of the
baseline jar, clones it into two identical databases, replays the 7 auth
mappings and the 4 marketdata ingest mappings against each clone.

Round 20 changes versus the round 19 version (review findings: response
order, final notifications, required identity facts; see README.md):

- Per-interface ARRAY ORDER CONTRACTS (declared in scenario_ingest and
  consulted by ``comparable_step``): the crypto checkpoints arrays are a
  REQUEST-ORDER contract (CryptoIngestService LinkedHashMap) - recorded and
  compared in raw order, a BTC/ETH swap fails; the legacy Binance Futures
  GET (Map.copyOf) has NO cross-JVM order contract - legal permutations
  compare equal, duplicates/missing/extra/value changes still fail. Two new
  declared steps (m33 empty-state reversed request, m34 after-write reversed
  request) prove the response follows the input.
- The three token-identity observations are a REQUIRED gate:
  clone-a ``same_value_pair_within_clone``; clone-b ``cross_clone_value_differs``
  and ``different_values_within_clone``. Any fact NOT observed (including
  after exhausting the retry bound) is recorded as missing, the failure
  reasons name the clone and the fact (with attempts), the run exits 1 and
  the success pointer and reference are NOT touched.
- FINAL NOTIFICATIONS: after a clone's Java instance is stopped and its exit
  confirmed, ``common.finalize_listener`` drains the real LISTEN thread to
  its complete result. Each clone must record EXACTLY the two expected
  ``candle_updated`` payloads (m02 SPOT write then m12 SWAP write, same
  aligned open time) as JSON objects; extra, missing or same-count-but-
  changed payloads are reported with a locatable difference, and the sum of
  the steps' ``notifications_delta`` must equal the final event count. The
  recorded per-clone result goes into ``results.json`` (final_notifications)
  and the reference entries.
- ``a38_check`` (scenario_auth) now carries every verdict condition in both
  expect and actual: header, claim keys, lifetime, sub/email/role
  attribution and the issuing clock.
- Fault kinds extended (verification only, judgment stays fault-blind):
  ``drop-notification=<clone|both>``, ``add-notification=<clone|both>``,
  ``mutate-notification-payload=<clone|both>`` (same count, changed payload)
  and ``drop-identity-fact=<clone>:<fact>``; ``mutate-notification`` kept.

Round 19 changes versus the round 18 version (see README.md):

- Mapping status is derived from the recorded observations: every scenario
  module declares the step IDs each mapping must produce on each clone; the
  gates verify per clone that declared steps all appeared exactly once, that
  no undeclared step appeared, that every declared step carries at least one
  assertion, and that all assertions PASS. The exit code is 1 when any of
  that fails, when clones differ, when the run differs from the controlled
  success reference, when cleanup is unconfirmed, or when the run raised.
- A controlled success reference (``reference.json``) records the normalized
  comparable steps, the results.json SHA-256 and the artifact identity of a
  run that passed every internal gate. Default runs are compared against it;
  ``--establish-reference`` (re)writes it only after a fully passing run.
  The previous "compare against the last run directory" logic is removed: a
  failed run can never become the yardstick.
- ``latest.json`` only advances on a fully passing run; a failed run leaves
  the pointer and the reference untouched.
- ``--fault KIND=TARGET`` injects a change into the recorded observations
  BEFORE judgment (verification only; the judgment functions know nothing
  about faults), so the negative controls are exercised through this real
  entry point.
- ``--artifact PATH`` is actually honored: the file is passed to the loader,
  its JAR digest is verified, and the JAR really used is recorded (absolute
  path + SHA-256) in results.json.
- Tokens are looked up per (clone, step) from the value actually issued in
  that step; a token-identity probe constructs the same-value / different-
  value / cross-clone situations with real logins and records the outcome.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

import baseline_common as common  # noqa: E402
import scenario_auth  # noqa: E402
import scenario_ingest  # noqa: E402

CLONES = ("clone-a", "clone-b")

MAPPING_META = {
    "POST /api/v1/auth/register": ("AuthController", "register"),
    "POST /api/v1/auth/login": ("AuthController", "login"),
    "GET /api/v1/auth/me": ("AuthController", "me"),
    "POST /api/v1/auth/refresh": ("AuthController", "refresh"),
    "POST /api/v1/auth/logout": ("AuthController", "logout"),
    "POST /api/v1/auth/logout-all": ("AuthController", "logoutAll"),
    "POST /api/v1/auth/change-password": ("AuthController", "changePassword"),
    "POST /internal/v1/marketdata/crypto/checkpoints": ("CryptoIngestController", "checkpoints"),
    "POST /internal/v1/marketdata/crypto/candles": ("CryptoIngestController", "ingest"),
    "GET /internal/v1/marketdata/binance-futures/checkpoints": (
        "BinanceFuturesIngestController", "checkpoints"),
    "POST /internal/v1/marketdata/binance-futures/candles": (
        "BinanceFuturesIngestController", "ingest"),
}

FAULT_KINDS = ("drop-steps", "drop-assertions", "mutate-notification", "add-step",
               "drop-notification", "add-notification", "mutate-notification-payload",
               "drop-identity-fact")
# Fault kinds whose TARGET is the clone selector itself (<clone|both>, no
# "@<clone>" suffix) and that act on the recorded FINAL notification result.
FINAL_NOTIFICATION_FAULTS = ("drop-notification", "add-notification",
                             "mutate-notification-payload")
PROBE_MAX_ATTEMPTS = 40

# Round 20 required identity observations (clone -> facts that MUST be
# observed; any missing fact fails the run with the clone and fact named).
REQUIRED_IDENTITY_FACTS = {
    "clone-a": ("same_value_pair_within_clone",),
    "clone-b": ("cross_clone_value_differs", "different_values_within_clone"),
}
ALL_IDENTITY_FACTS = tuple(sorted(
    {fact for facts in REQUIRED_IDENTITY_FACTS.values() for fact in facts}))


def backends_declaration() -> dict:
    """Round 20 results.json contract: the backend kind per clone, so the
    evidence index can resolve the backend of every run WITHOUT a
    "defaults to java" fallback. This delivery replays the fixed Java 25
    artifact on both clones."""
    return {clone: {"kind": "java"} for clone in CLONES}


def load_artifact(path: Path) -> dict:
    """Load an artifact record and hold it to the FIXED baseline identity.

    Beyond byte-level self-consistency (the recorded jar must exist with the
    recorded SHA-256) the record must name the frozen source revision and the
    git archive stream digest, the classes digest is RECOMPUTED from the jar
    bytes, and the jar's 28 migrations must match the current repository byte
    for byte. A self-consistent record for a different baseline is rejected,
    BEFORE any cluster is started (shared definition in baseline_common)."""
    if not path.is_file():
        raise RuntimeError(f"missing {path}; run build_java_artifact.py first")
    try:
        artifact = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"artifact record is not valid JSON: {path}: {exc}") from None
    jar = Path(artifact["jar_path"])
    if not jar.is_file():
        raise RuntimeError(f"artifact jar missing: {jar}")
    digest = common.sha256_file(jar)
    if digest != artifact["jar_sha256"]:
        raise RuntimeError(
            f"artifact jar digest mismatch: {jar} {digest} != {artifact['jar_sha256']}")
    problems = common.verify_artifact_identity(artifact, jar)
    if problems:
        raise RuntimeError(
            "artifact fails the fixed baseline identity checks ("
            f"{path}): " + "; ".join(problems))
    return artifact


def redirect(runs_dir=None, latest_json=None, reference_json=None) -> dict:
    """THE single documented entry point for equivalent drivers (reviewers,
    negative-control checks) to point this module at private output locations.

    main() reads common.RUNS / common.LATEST_JSON / common.REFERENCE_JSON at
    call time; this helper sets exactly those three attributes and returns the
    previous values. Setting same-named attributes on the run_java_baseline
    module itself has NO effect (there are none) - always go through here:

        import run_java_baseline as replay
        previous = replay.redirect(runs_dir=..., latest_json=..., reference_json=...)
        rc = replay.main()          # argv-driven, real entry point
    """
    previous = {"runs_dir": common.RUNS, "latest_json": common.LATEST_JSON,
                "reference_json": common.REFERENCE_JSON}
    if runs_dir is not None:
        common.RUNS = Path(runs_dir)
    if latest_json is not None:
        common.LATEST_JSON = Path(latest_json)
    if reference_json is not None:
        common.REFERENCE_JSON = Path(reference_json)
    return previous


def register_secrets(redactor, passwords: dict[str, str], jwt_secret: str,
                     ingest_secret: str, aes_key: str, pg_password: str) -> None:
    redactor.register("<jwt-secret>", jwt_secret)
    redactor.register("<ingest-secret>", ingest_secret)
    redactor.register("<aes-key>", aes_key)
    redactor.register("<pg-password>", pg_password)
    redactor.register("<passwordA>", passwords["A"])
    redactor.register("<passwordA2>", passwords["A2"])
    redactor.register("<passwordB>", passwords["B"])
    redactor.register("<passwordC>", passwords["C"])
    redactor.register("<passwordBad>", passwords["bad"])


def http_post(port: int, path: str, payload: dict) -> httpx.Response:
    with httpx.Client(timeout=30) as client:
        return client.post(f"http://127.0.0.1:{port}{path}", json=payload)


def seed_base_db(suite, resources, jar: Path, pg_port: int, role: str, pg_password: str,
                 db: str, env_secrets: dict[str, str], passwords: dict[str, str]) -> dict:
    """Start the jar against the empty base DB, register users A and B and log
    A in once, verify the seed via SQL, then stop the instance."""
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
        raise RuntimeError(f"seed register A failed: {register_a.status_code} {register_a.text}")
    seed["registerA"] = register_a.json()
    register_b = http_post(port, "/api/v1/auth/register",
                           {"email": common.EMAIL_B, "password": passwords["B"]})
    if register_b.status_code != 201:
        raise RuntimeError(f"seed register B failed: {register_b.status_code} {register_b.text}")
    seed["registerB"] = register_b.json()
    login_a = http_post(port, "/api/v1/auth/login",
                        {"email": common.EMAIL_A, "password": passwords["A"]})
    if login_a.status_code != 200:
        raise RuntimeError(f"seed login A failed: {login_a.status_code} {login_a.text}")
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
        "users": int(users),  # V2 migration adds the default user guojiawei@tradepulse.local
        "active_refresh_sessions": int(active),
        "flyway_success_count": int(flyway_ok),
        "flyway_top_version": str(flyway_top),
    }
    suite.log(f"seed SQL snapshot: {seed_sql}")
    if seed_sql != {"users": 3, "active_refresh_sessions": 3,
                    "flyway_success_count": 28, "flyway_top_version": "28"}:
        raise RuntimeError(f"seed verification failed: {seed_sql}")

    if not service.stop():
        raise RuntimeError("seed instance exit not confirmed; clone aborted")
    resources.services.remove(service)
    suite.log("seed instance stopped and exit confirmed")
    return seed, seed_sql


def start_clone(suite, resources, jar: Path, pg_port: int, role: str, pg_password: str,
                db: str, env_secrets: dict[str, str], clone: str):
    port = suite.free_port()
    resources.ports.append(port)
    service = suite.Service(
        f"java-{clone}",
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
        f"postgresql://{role}:{pg_password}@127.0.0.1:{pg_port}/{db}", clone)
    listener.start()
    resources.listeners.append(listener)
    if not listener.ready.wait(10):
        raise RuntimeError(f"listener {clone} did not become ready")
    suite.log(f"{clone} instance healthy on port {port}")
    return port, service, listener


# --------------------------------------------------------------------------
# Token identity (round 19, F2-b): per (clone, step) issuance plus a real
# probe that constructs the three situations the reviewer demonstrated.
# --------------------------------------------------------------------------

def _probe_login(ctx) -> str:
    response = http_post(ctx.port, "/api/v1/auth/login",
                         {"email": common.EMAIL_A, "password": ctx.passwords["A2"]})
    if response.status_code != 200:
        raise RuntimeError(
            f"{ctx.clone} probe login failed: {response.status_code} {response.text[:160]}")
    data = response.json()
    if "accessToken" not in data:
        raise RuntimeError(f"{ctx.clone} probe login missing accessToken")
    return data["accessToken"]


def _wait_second_boundary(max_wait: float = 3.0) -> None:
    start_second = int(time.time())
    deadline = time.time() + max_wait
    while time.time() < deadline:
        if int(time.time()) != start_second:
            return
        time.sleep(0.05)


def _register_probe_value(ctx, alias: str, value: str) -> None:
    ctx.redactor.register(alias, value)
    ctx.issued[alias] = value


def run_token_identity_probe(ctx, prior_first_value: str | None) -> tuple[dict, str, str]:
    """Construct the token-identity situations with real logins (bounded).

    Deterministic HS256 access tokens carry no jti: two logins for the same
    user inside one second produce byte-identical tokens, and a login after a
    second boundary differs. Returns (recorded facts, this clone's first and
    second probe values). The raw values travel only in memory between the
    clones of one run (the second clone must be forced to differ from the
    first) and are redaction-registered; they are never written into results.
    """
    facts: dict = {}
    if prior_first_value is None:
        # First clone: bounded retries until two logins share token bytes.
        attempts = 0
        first = second = None
        for attempt in range(1, PROBE_MAX_ATTEMPTS + 1):
            first = _probe_login(ctx)
            second = _probe_login(ctx)
            attempts = attempt
            if first == second:
                break
        facts["same_value_pair_within_clone"] = {
            "observed": first is not None and first == second,
            "attempts": attempts,
            "note": "two logins issued within one second share token bytes; "
                    "when the bound is exhausted the last pair is still "
                    "registered and the facts say so honestly",
        }
    else:
        # Second clone: force the first issuance to differ from the first
        # clone's value, then produce a second, different value in this clone.
        attempts = 0
        first = _probe_login(ctx)
        while first == prior_first_value and attempts < PROBE_MAX_ATTEMPTS:
            attempts += 1
            _wait_second_boundary()
            first = _probe_login(ctx)
        facts["cross_clone_value_differs"] = {
            "observed": first != prior_first_value,
            "attempts": attempts,
            "note": "the aliases shared with the first clone now hold values "
                    "issued in this clone",
        }
        boundary_attempts = 0
        _wait_second_boundary()
        second = _probe_login(ctx)
        boundary_attempts = 1
        while second == first and boundary_attempts < 3:
            _wait_second_boundary()
            second = _probe_login(ctx)
            boundary_attempts += 1
        facts["different_values_within_clone"] = {
            "observed": second != first,
            "attempts": boundary_attempts,
            "note": "two issuances in this clone with different token bytes",
        }

    _register_probe_value(ctx, "<probe:first>", first)
    _register_probe_value(ctx, "<probe:second>", second)

    # Gating assertions over the deterministic identity/redaction semantics.
    lookup_ok = (ctx.issued_value("<probe:first>") == first
                 and ctx.issued_value("<probe:second>") == second)
    ctx.asserter.check("probe-issued-store", "token-identity", "http",
                       {"first_returns_this_clones_issued_value": True,
                        "second_returns_this_clones_issued_value": True},
                       {"first_returns_this_clones_issued_value":
                        ctx.issued["<probe:first>"] == first,
                        "second_returns_this_clones_issued_value":
                        ctx.issued["<probe:second>"] == second},
                       lookup_ok)
    covered = {"<probe:first>": ctx.redactor.covers(first),
               "<probe:second>": ctx.redactor.covers(second)}
    ctx.asserter.check("probe-redaction-covers", "token-identity", "http",
                       {"<probe:first>": True, "<probe:second>": True}, covered,
                       all(covered.values()))
    if prior_first_value is not None:
        prior_covered = ctx.redactor.covers(prior_first_value)
        active_is_local = ctx.redactor.active_value("<probe:first>") == first
        ctx.asserter.check("probe-cross-clone-identity", "token-identity", "http",
                           {"prior_clone_value_still_redacted": True,
                            "shared_alias_active_value_is_this_clones": True},
                           {"prior_clone_value_still_redacted": prior_covered,
                            "shared_alias_active_value_is_this_clones": active_is_local},
                           prior_covered and active_is_local)
    return ({"facts": facts, "issued_lookups_total": ctx.issued_lookups,
             "scenario_steps_used_issued_store": ctx.issued_lookups > 0},
            first, second)


def replay_clone(suite, clone: str, port: int, dsn: str, listener, redactor, normalizer,
                 aligned: int, ingest_secret: str, passwords: dict[str, str],
                 seed_issued: dict[str, str], prior_probe_first: str | None):
    """Replay one clone; returns (payload for results, this clone's first
    probe value for the in-memory cross-clone identity chain)."""
    asserter = common.Asserter(clone)
    ctx = common.ScenarioContext(
        clone=clone, port=port, dsn=dsn, listener=listener, suite=suite,
        redactor=redactor, normalizer=normalizer, asserter=asserter, aligned=aligned,
        passwords=passwords, ingest_secret=ingest_secret, issued=dict(seed_issued))
    common.register_user_aliases(ctx)
    scenario_auth.run(ctx)
    scenario_ingest.run(ctx)
    identity, probe_first, _probe_second = run_token_identity_probe(ctx, prior_probe_first)
    suite.log(f"{clone}: steps={len(ctx.steps)} assertions={len(asserter.items)} "
              f"failed={asserter.failed} probe={json.dumps(identity['facts'])}")
    payload = {"steps": ctx.steps, "assertions": asserter.items, "token_identity": identity}
    return payload, probe_first


# --------------------------------------------------------------------------
# Gates (round 19, F3): coverage derived from declarations + recorded data.
# --------------------------------------------------------------------------

def declared_required_steps() -> dict[str, list[str]]:
    """mapping -> the step IDs each clone MUST produce, declared by the
    scenario modules themselves."""
    required: dict[str, list[str]] = {}
    for module in (scenario_auth, scenario_ingest):
        for mapping, step_ids in module.REQUIRED_STEPS.items():
            required[mapping] = list(step_ids)
    return required


def _assertion_step_id(item: dict) -> str:
    return item["id"].split(":", 1)[1].rsplit(".", 1)[0]


def build_mappings(results_by_clone: dict[str, dict],
                   required: dict[str, list[str]]) -> tuple[list[dict], int, list[str]]:
    """Derive per-mapping rows from the recorded data; returns rows, the
    number of failed assertions across ALL assertions, and any unexpected
    mapping keys observed."""
    mappings = []
    total_failed = 0
    unexpected_mappings: list[str] = []
    for clone in CLONES:
        for step in results_by_clone.get(clone, {}).get("steps", []):
            if step["mapping"] not in required and step["mapping"] not in unexpected_mappings:
                unexpected_mappings.append(f"{clone}:{step['mapping']}")
    all_assertions = [
        item for clone in CLONES
        for item in results_by_clone.get(clone, {}).get("assertions", [])]
    total_failed = sum(1 for item in all_assertions if item["result"] == "FAIL")
    for mapping, declared in required.items():
        controller, handler = MAPPING_META.get(mapping, ("", ""))
        steps: list[dict] = []
        assertion_stats = {"total": 0, "passed": 0, "failed": 0}
        coverage: dict[str, dict] = {}
        reasons: list[str] = []
        for clone in CLONES:
            data = results_by_clone.get(clone, {"steps": [], "assertions": []})
            steps.extend(step for step in data["steps"] if step["mapping"] == mapping)
            for item in data["assertions"]:
                if item["mapping"] == mapping:
                    assertion_stats["total"] += 1
                    assertion_stats["passed" if item["result"] == "PASS" else "failed"] += 1
            observed = [step["id"] for step in data["steps"] if step["mapping"] == mapping]
            duplicates = sorted({sid for sid in observed if observed.count(sid) > 1})
            missing = [sid for sid in declared if sid not in observed]
            unexpected = [sid for sid in observed if sid not in declared]
            asserted_steps = {item_step for item_step in
                              (_assertion_step_id(item) for item in data["assertions"]
                               if item["mapping"] == mapping)}
            naked = [sid for sid in declared if sid in observed and sid not in asserted_steps]
            clone_ok = not missing and not unexpected and not duplicates and not naked
            coverage[clone] = {
                "declared_steps": list(declared),
                "observed_steps": observed,
                "missing_steps": missing,
                "unexpected_steps": unexpected,
                "duplicated_steps": duplicates,
                "steps_without_assertions": naked,
                "ok": clone_ok,
            }
            if missing:
                reasons.append(f"{clone} missing steps: {', '.join(missing)}")
            if unexpected:
                reasons.append(f"{clone} unexpected steps: {', '.join(unexpected)}")
            if duplicates:
                reasons.append(f"{clone} duplicated steps: {', '.join(duplicates)}")
            if naked:
                reasons.append(f"{clone} steps without any assertion: {', '.join(naked)}")
        if assertion_stats["failed"]:
            reasons.append(f"{assertion_stats['failed']} failing assertions")
        ok = (assertion_stats["failed"] == 0
              and all(detail["ok"] for detail in coverage.values())
              and bool(steps))
        method, _, path = mapping.partition(" ")
        mappings.append({
            "method": method,
            "path": path,
            "controller": controller,
            "handler": handler,
            "replayed_on": list(CLONES),
            "steps": steps,
            "assertions": assertion_stats,
            "coverage": coverage,
            "status": "PASS" if ok else "FAIL",
            "reasons": reasons,
        })
    return mappings, total_failed, unexpected_mappings


# --------------------------------------------------------------------------
# Comparison helpers
# --------------------------------------------------------------------------

TOKEN_ALIAS_RE = re.compile(r"<(access|refresh):\S*?>")


def _abstract_token_aliases(obj):
    """Deterministic HS256 access tokens can be byte-identical across steps
    issued within the same second, which shifts the first-registered alias
    between clones/runs. Comparisons treat every issued token/refresh value
    as an opaque <access>/<refresh> marker; step-level assertions already
    pin the concrete behavior."""
    if isinstance(obj, str):
        return TOKEN_ALIAS_RE.sub(lambda match: f"<{match.group(1)}>", obj)
    if isinstance(obj, dict):
        return {key: _abstract_token_aliases(item) for key, item in obj.items()}
    if isinstance(obj, list):
        return [_abstract_token_aliases(item) for item in obj]
    return obj


def _item_sort_key(item) -> str:
    return json.dumps(item, sort_keys=True, default=str)


def comparable_step(step: dict) -> dict:
    """Copy of a step for cross-clone/cross-run/reference comparison.

    Round 20: the comparison honors each interface's declared order contract
    (scenario_ingest.ORDER_CONTRACTS, read from the Java sources):

    - REQUEST-ORDER arrays (the crypto checkpoints items, the checkpoints
      embedded in the crypto candles response - both backed by a
      LinkedHashMap keyed by the request) are compared in their RAW order:
      a BTC/ETH swap IS a difference.
    - ``Map.copyOf`` arrays (the legacy Binance Futures GET items and the
      checkpoints embedded in the legacy candles response) have NO cross-JVM
      order contract: they are compared as the symbol-sorted LIST so legal
      permutations are equal while duplicates, missing or extra entries and
      value changes are differences.

    The raw order keys are dropped; token aliases are abstracted; the first
    bean-validation error reported for a multi-field-invalid body is not a
    defined cross-JVM order (a34 observes email vs password flipping between
    clones) and is compared as an opaque marker. Everything else must match."""
    clone = json.loads(json.dumps(step))
    body = clone.get("response", {}).get("body")
    if isinstance(body, dict):
        body.pop("order", None)
        body.pop("symbols", None)
        body.pop("items_by_symbol", None)
        order_free = (scenario_ingest.order_contract(clone.get("mapping", ""))
                      == scenario_ingest.ORDER_CONTRACT_NONE)
        for key in ("items", "checkpoints"):
            array = body.get(key)
            if isinstance(array, list) and order_free:
                body[key] = sorted(array, key=_item_sort_key)
        if (clone.get("id") == "a34"
                and body.get("code") == "VALIDATION_ERROR"
                and body.get("message") in ("email must not be blank",
                                            "password size must be between 6 and 2147483647")):
            body["message"] = "<bean-validation-first-error>"
    notes = clone.get("notes")
    if isinstance(notes, dict):
        notes.pop("raw_symbol_order", None)
    return _abstract_token_aliases(clone)


def steps_differ(step_a: dict, step_b: dict) -> bool:
    return (json.dumps(comparable_step(step_a), sort_keys=True)
            != json.dumps(comparable_step(step_b), sort_keys=True))


def compare_clones(results_by_clone: dict[str, dict]) -> list[str]:
    steps_a = results_by_clone.get("clone-a", {}).get("steps", [])
    steps_b = results_by_clone.get("clone-b", {}).get("steps", [])
    diffs: list[str] = []
    if len(steps_a) != len(steps_b):
        diffs.append(f"step count differs: {len(steps_a)} vs {len(steps_b)}")
    for step_a, step_b in zip(steps_a, steps_b):
        if steps_differ(step_a, step_b):
            diffs.append(
                f"step {step_a['id']} differs: "
                f"{json.dumps(step_a, sort_keys=True)[:400]} vs "
                f"{json.dumps(step_b, sort_keys=True)[:400]}")
    return diffs


def steps_payload(results_by_clone: dict[str, dict]) -> list[dict]:
    steps = list(results_by_clone.get("clone-a", {}).get("steps", [])) + list(
        results_by_clone.get("clone-b", {}).get("steps", []))
    return sorted(steps, key=lambda step: (step["mapping"], step["id"]))


def comparable_notifications(payloads: list) -> list:
    """Comparable form of the recorded final notifications: the payloads are
    already normalized JSON objects (or verbatim non-JSON markers); this
    deep-copies them so reference building cannot alias the run record."""
    return json.loads(json.dumps(payloads))


def reference_entries(results_by_clone: dict[str, dict]) -> list[dict]:
    """Comparable payload used for the controlled success reference: one
    entry per clone per step plus one final-notifications entry per clone,
    clone-tagged, normalized for comparison."""
    entries = []
    for clone in CLONES:
        for step in results_by_clone.get(clone, {}).get("steps", []):
            entries.append({"clone": clone, "kind": "step",
                            "step": comparable_step(step)})
        entries.append({"clone": clone, "kind": "final-notifications",
                        "payloads": comparable_notifications(
                            results_by_clone.get(clone, {}).get("final_notifications", []))})
    return entries


def compare_with_reference(entries: list[dict], reference: dict) -> tuple[bool, list[str]]:
    ref_entries = reference.get("steps", [])
    diffs: list[str] = []
    if len(ref_entries) != len(entries):
        diffs.append(
            f"entry count differs vs reference: {len(ref_entries)} vs {len(entries)}")
    for ref_entry, entry in zip(ref_entries, entries):
        kind = entry.get("kind", "step")
        if (ref_entry.get("kind", "step") != kind
                or ref_entry.get("clone") != entry.get("clone")):
            diffs.append(
                f"entry kind/clone differs vs reference: "
                f"{ref_entry.get('clone')}/{ref_entry.get('kind', 'step')} vs "
                f"{entry.get('clone')}/{kind}")
            continue
        if kind == "final-notifications":
            if (json.dumps(ref_entry.get("payloads"), sort_keys=True)
                    != json.dumps(entry.get("payloads"), sort_keys=True)):
                diffs.append(
                    f"final notifications on {entry['clone']} differ vs reference")
        elif (json.dumps(ref_entry.get("step"), sort_keys=True)
                != json.dumps(entry.get("step"), sort_keys=True)):
            diffs.append(
                f"step {entry['step'].get('id')} on {entry['clone']} differs vs reference")
    return not diffs, diffs


# --------------------------------------------------------------------------
# Round 20: final notifications and required identity facts. Pure judgment
# over the recorded observations - the fault injection never touches these
# functions, they read only what is on record.
# --------------------------------------------------------------------------

def expected_final_notifications() -> list[dict]:
    """The complete real LISTEN result each clone must end with: EXACTLY the
    m02 SPOT write notification followed by the m12 SWAP write notification,
    both for the run's shared aligned open time (normalized ``<open:main>``
    by the registered business-time aliases)."""
    return [
        {"instrumentId": "BINANCE:SPOT:BTCUSDT", "interval": "5m",
         "openTime": "<open:main>"},
        {"instrumentId": "BINANCE:SWAP:BTC-USDT", "interval": "5m",
         "openTime": "<open:main>"},
    ]


def normalize_final_payload(payload, normalizer):
    """Normalized view of one recorded LISTEN payload: JSON objects are
    normalized through the registered aliases (the ONLY allowed
    transformation - business payload comparison is plain JSON-object
    equality); non-JSON payloads (e.g. LISTENER_ERROR markers) are kept
    verbatim."""
    if isinstance(payload, str) and payload.startswith("{"):
        try:
            return normalizer.normalize(json.loads(payload))
        except json.JSONDecodeError:
            return payload
    return payload


def _payload_view(payload):
    """Printable JSON-object view for diagnostics; non-dict payloads are
    wrapped so they stay locatable in the recorded reasons."""
    if isinstance(payload, dict):
        return payload
    return {"payload": payload}


def final_notification_problems(clone: str, recorded: list, deltas_sum: int,
                                expected: list[dict]) -> list[str]:
    """Round 20 judgment over one clone's recorded FINAL notification result:
    LISTENER_ERROR markers, the event count, per-event JSON-object payload
    equality and the notifications_delta sum. Every problem names the clone,
    the expected/actual counts, the event index and both payloads."""
    problems: list[str] = []
    for index, payload in enumerate(recorded):
        if isinstance(payload, str) and payload.startswith("LISTENER_ERROR"):
            problems.append(f"{clone}: final notification #{index + 1} is a "
                            f"LISTENER_ERROR marker: {str(payload)[:160]}")
    if len(recorded) != len(expected):
        message = (f"{clone}: expected {len(expected)} final notifications, "
                   f"recorded {len(recorded)}")
        if len(recorded) < len(expected):
            message += ("; missing event(s): " + "; ".join(
                json.dumps(event, sort_keys=True) for event in expected[len(recorded):]))
        else:
            message += ("; extra event(s): " + "; ".join(
                json.dumps(_payload_view(item), sort_keys=True, default=str)
                for item in recorded[len(expected):]))
        problems.append(message)
    for index, (expected_event, actual) in enumerate(zip(expected, recorded)):
        if isinstance(actual, str):
            if not actual.startswith("LISTENER_ERROR"):
                problems.append(
                    f"{clone}: final notification #{index + 1} is not a JSON payload: "
                    f"{str(actual)[:160]} (expected "
                    f"{json.dumps(expected_event, sort_keys=True)})")
            continue
        if _payload_view(actual) != expected_event:
            problems.append(
                f"{clone}: final notification #{index + 1} payload differs: expected "
                f"{json.dumps(expected_event, sort_keys=True)} vs actual "
                f"{json.dumps(_payload_view(actual), sort_keys=True, default=str)}")
    if deltas_sum != len(recorded):
        problems.append(
            f"{clone}: notifications_delta sum ({deltas_sum}) != final event count "
            f"({len(recorded)})")
    return problems


def missing_identity_facts(results_by_clone: dict[str, dict]) -> list[str]:
    """Round 20 REQUIRED identity gate: every clone must record every fact in
    ``REQUIRED_IDENTITY_FACTS`` as observed. Returns one reason per missing
    observation naming the clone and the fact (with the recorded attempts
    when known)."""
    problems: list[str] = []
    for clone, facts in REQUIRED_IDENTITY_FACTS.items():
        clone_data = results_by_clone.get(clone)
        recorded = {}
        if isinstance(clone_data, dict):
            identity = clone_data.get("token_identity")
            if isinstance(identity, dict) and isinstance(identity.get("facts"), dict):
                recorded = identity["facts"]
        for fact in facts:
            record = recorded.get(fact)
            if isinstance(record, dict) and record.get("observed") is True:
                continue
            if isinstance(record, dict):
                attempts = record.get("attempts")
                suffix = (f"(attempts={attempts})" if attempts is not None
                          else "(no attempt count recorded)")
            else:
                suffix = "(no attempt recorded)"
            problems.append(
                f"{clone}: required identity observation missing: {fact} {suffix}")
    return problems


# --------------------------------------------------------------------------
# Fault injection (round 19, F3/R7): verification only. Faults operate on the
# RECORDED observations before judgment; the judgment functions above know
# nothing about them.
# --------------------------------------------------------------------------

def resolve_mapping(key: str) -> str:
    if key in MAPPING_META:
        return key
    matches = [mapping for mapping in MAPPING_META
               if mapping.split(" ", 1)[1].endswith(key)]
    if len(matches) == 1:
        return matches[0]
    raise ValueError(
        f"fault target {key!r} does not match exactly one declared mapping")


def parse_fault(spec: str) -> tuple[str, str, str]:
    kind, sep, target = spec.partition("=")
    if not sep or kind not in FAULT_KINDS:
        raise ValueError(
            f"invalid --fault {spec!r}; expected KIND=TARGET with KIND in "
            f"{', '.join(FAULT_KINDS)}")
    if kind in FINAL_NOTIFICATION_FAULTS:
        # Round 20: the target IS the clone selector (<clone|both>).
        if target not in (*CLONES, "both"):
            raise ValueError(
                f"invalid --fault {spec!r}; target must be one of "
                f"{', '.join(CLONES)}, both")
        return kind, target, target
    if kind == "drop-identity-fact":
        clone_name, fact_sep, fact = target.partition(":")
        if (not fact_sep or clone_name not in CLONES
                or fact not in ALL_IDENTITY_FACTS):
            raise ValueError(
                f"invalid --fault {spec!r}; target must be <clone>:<fact> with "
                f"clone in {', '.join(CLONES)} and fact in "
                f"{', '.join(ALL_IDENTITY_FACTS)}")
        return kind, fact, clone_name
    if "@" not in target:
        raise ValueError(f"invalid --fault {spec!r}; TARGET must be <mapping-or-step>@<clone>")
    target_key, clone = target.rsplit("@", 1)
    if clone not in (*CLONES, "both"):
        raise ValueError(
            f"invalid --fault {spec!r}; clone must be one of {', '.join(CLONES)}, both")
    if kind in ("drop-steps", "drop-assertions", "add-step"):
        target_key = resolve_mapping(target_key)
    return kind, target_key, clone


def apply_fault(results_by_clone: dict[str, dict], kind: str, target_key: str,
                clone: str) -> tuple[str, bool]:
    """Apply one fault to the recorded observations. Returns (description,
    effective)."""
    clones = list(CLONES) if clone == "both" else [clone]
    touched: list[str] = []
    if kind == "drop-steps":
        for name in clones:
            data = results_by_clone[name]
            data["steps"] = [s for s in data["steps"] if s["mapping"] != target_key]
            touched.append(name)
        return (f"drop-steps removed all recorded steps of {target_key} on "
                f"{', '.join(touched)} (assertions kept)", True)
    if kind == "drop-assertions":
        for name in clones:
            data = results_by_clone[name]
            data["assertions"] = [
                a for a in data["assertions"] if a["mapping"] != target_key]
            touched.append(name)
        return (f"drop-assertions removed all recorded assertions of {target_key} on "
                f"{', '.join(touched)} (steps kept)", True)
    if kind == "mutate-notification":
        for name in clones:
            data = results_by_clone[name]
            for step in data["steps"]:
                if step["id"] == target_key:
                    step["notifications_delta"] = step.get("notifications_delta", 0) + 1
                    touched.append(f"{name}:step")
            for item in data["assertions"]:
                if (_assertion_step_id(item) == target_key and item["kind"] == "notification"
                        and isinstance(item["actual"], int)):
                    # A coherent mutation of the recorded observation: the
                    # recorded count no longer meets the recorded expectation,
                    # so the recorded verdict flips too. The judgment code
                    # stays fault-blind; it reads what is on record.
                    item["actual"] = item["actual"] + 1
                    item["result"] = "FAIL"
                    touched.append(f"{name}:assertion")
        description = (f"mutate-notification bumped the recorded notification count of "
                       f"step {target_key} on {clone}")
        return description, bool(touched)
    if kind == "add-step":
        for name in clones:
            results_by_clone[name]["steps"].append({
                "id": "extra-undeclared-step",
                "mapping": target_key,
                "request": {"method": "POST", "path": "/fault/injected",
                            "headers": {}, "body": None},
                "response": {"status": 200, "contentType": "application/json",
                             "body": {"fault": "synthetic undeclared observation"}},
                "sql": {},
                "notifications_delta": 0,
            })
            touched.append(name)
        return (f"add-step appended an undeclared step to {target_key} on "
                f"{', '.join(touched)}", True)
    if kind in FINAL_NOTIFICATION_FAULTS:
        # Round 20: faults on the recorded FINAL notification result. The
        # steps' notifications_delta records stay untouched, so a dropped or
        # added event also breaks the delta-sum consistency and the judgment
        # (which is fault-blind) reports it.
        names = list(CLONES) if target_key == "both" else [target_key]
        for name in names:
            payloads = results_by_clone[name].setdefault("final_notifications", [])
            if kind == "drop-notification":
                if payloads:
                    payloads.pop()
                    touched.append(name)
            elif kind == "add-notification":
                payloads.append({"instrumentId": "BINANCE:SPOT:SOLUSDT",
                                 "interval": "5m", "openTime": "<open:main>"})
                touched.append(name)
            else:  # mutate-notification-payload: same count, changed payload
                if payloads:
                    payloads[0] = dict(payloads[0], interval="1m")
                    touched.append(name)
        descriptions = {
            "drop-notification": "removed the last recorded final notification",
            "add-notification": "appended an unexpected candle_updated payload",
            "mutate-notification-payload": ("changed the payload of final notification "
                                            "#1 (count unchanged)"),
        }
        if not touched:
            return (f"{kind} matched no recorded final notification on {target_key}",
                    False)
        return (f"{kind} {descriptions[kind]} on {', '.join(touched)}", True)
    if kind == "drop-identity-fact":
        # Round 20: mark one required identity observation as unobserved,
        # as if the retry bound had been exhausted without constructing it.
        data = results_by_clone[clone]
        identity = data.setdefault("token_identity", {})
        facts = identity.setdefault("facts", {})
        record = facts.get(target_key)
        attempts = (record.get("attempts") if isinstance(record, dict) else None)
        facts[target_key] = {
            "observed": False,
            "attempts": PROBE_MAX_ATTEMPTS,
            "note": "verification fault: the recorded observation is marked "
                    "unobserved (as after exhausting the retry bound); the "
                    "judgment code is fault-blind",
        }
        _ = attempts
        return (f"drop-identity-fact marked {target_key} on {clone} as unobserved "
                f"(attempts={PROBE_MAX_ATTEMPTS})", True)
    return f"unknown fault kind {kind}", False


def build_samples(steps: list[dict]) -> dict:
    samples: dict[str, list[dict]] = {}
    seen: dict[str, set[str]] = {}
    for step in steps:
        mapping = step["mapping"]
        signature = json.dumps(step["response"], sort_keys=True)[:160]
        known = seen.setdefault(mapping, set())
        if signature in known:
            continue
        known.add(signature)
        samples.setdefault(mapping, []).append({
            "id": step["id"],
            "request": step["request"],
            "response": step["response"],
        })
    return samples


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", default=None,
                        help="path to java-artifact.json (default: next to this script)")
    parser.add_argument("--build", action="store_true", help="run build_java_artifact.py first")
    parser.add_argument("--label", default="java-baseline")
    parser.add_argument("--establish-reference", action="store_true",
                        help="(re)write reference.json after this run passes every "
                             "internal gate")
    parser.add_argument("--force", action="store_true",
                        help="with --establish-reference: allow replacing an EXISTING "
                             "reference that this run does not match (otherwise the "
                             "replacement is refused and the run fails)")
    parser.add_argument("--fault", action="append", default=[], metavar="KIND=TARGET",
                        help="verification-only fault injected into the recorded "
                             "observations before judgment")
    args = parser.parse_args()

    started = time.time()

    # Parse faults before touching any cluster: an invalid spec is a usage
    # error, not a failed run.
    try:
        faults = [parse_fault(spec) for spec in args.fault]
    except ValueError as exc:
        print(f"invalid --fault: {exc}", file=sys.stderr)
        return 2

    if args.build:
        build_script = common.JAVA_BASELINE / "build_java_artifact.py"
        proc = subprocess.run(
            [sys.executable, "-B", str(build_script)], capture_output=True, text=True)
        suite_log = f"build rc={proc.returncode}"
        if proc.returncode != 0:
            print(proc.stdout[-2000:] + proc.stderr[-2000:], file=sys.stderr)
            print(suite_log)
            return 1
        print(suite_log)

    artifact_path = Path(args.artifact) if args.artifact else (
        common.JAVA_BASELINE / "java-artifact.json")
    try:
        # Identity gate BEFORE any cluster is started: a self-consistent
        # record for a different baseline never reaches the replay.
        artifact = load_artifact(artifact_path)
    except (RuntimeError, OSError, zipfile.BadZipFile, KeyError,
            json.JSONDecodeError, ValueError) as exc:
        print(f"artifact rejected: {exc}", file=sys.stderr)
        return 1
    artifact_used = {
        "artifact_json": str(artifact_path),
        "jar_path": str(Path(artifact["jar_path"]).resolve()),
        "jar_sha256": artifact["jar_sha256"],
        "sha256_verified": True,
    }

    dump_path = os.environ.get("PIR19_SECRETS_DUMP")
    if dump_path:
        # Verification channel for the independent sanitation re-scan: the
        # exact secret values of this run, written OUTSIDE the repository.
        # A path inside the repository (which contains the whole evidence
        # tree) is refused before anything runs: secret material must never
        # land there.
        try:
            Path(dump_path).resolve().relative_to(common.ROOT)
        except ValueError:
            pass
        else:
            print(f"refusing PIR19_SECRETS_DUMP inside the repository: "
                  f"{Path(dump_path).resolve()}", file=sys.stderr)
            return 1

    # Call-time reads: equivalent drivers redirect these module attributes.
    runs_dir = common.RUNS
    latest_path = common.LATEST_JSON
    reference_path = common.REFERENCE_JSON

    suite = common.load_suite(runs_dir)
    overridden = common.adapt_suite(suite)
    suite.JAR = Path(artifact["jar_path"])
    run_dir = suite.EVIDENCE

    jwt_secret = secrets.token_hex(24)
    ingest_secret = secrets.token_hex(24)
    aes_key = secrets.token_hex(16)
    pg_password = secrets.token_hex(16)
    passwords = {
        "A": secrets.token_hex(12),
        "A2": secrets.token_hex(12),
        "B": secrets.token_hex(12),
        "C": secrets.token_hex(12),
        "bad": secrets.token_hex(12),
    }
    redactor = common.Redactor()
    normalizer = common.Normalizer(redactor)
    register_secrets(redactor, passwords, jwt_secret, ingest_secret, aes_key, pg_password)

    now_ts = int(time.time())
    aligned = now_ts - now_ts % 300
    suite.log(f"round19 java baseline run={suite.RUN_ID} dir={run_dir}")
    suite.log(f"harness values overridden to this workspace: {overridden or 'none needed'}")
    suite.log(f"artifact={artifact_used['jar_path']} sha256={artifact['jar_sha256']} "
              f"classes_digest={artifact['classes_digest']}")
    suite.log(f"now={now_ts} aligned={aligned} open_time={common.iso(aligned - 600)} "
              f"(business time shared by both clones)")

    env_secrets = {
        "TRADEPULSE_JWT_SECRET": jwt_secret,
        "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": ingest_secret,
        "TRADEPULSE_SECRETS_AES_KEY": aes_key,
    }

    resources = suite.Resources()
    body_failure: BaseException | None = None
    cleanup_diagnostic: str | None = None
    results_by_clone: dict[str, dict] = {}
    seed_summary: dict = {}
    prior_probe_first: str | None = None
    try:
        pg_port = suite.free_port()
        resources.pg_port = pg_port
        resources.ports.append(pg_port)
        suite.acquire_workspace(resources)
        data_dir, sock_dir, pg_log = resources.data_dir, resources.sock_dir, resources.pg_log
        suite.su(f"{suite.PG_BIN}/initdb -D {data_dir} -A trust --no-locale -E UTF8 >/dev/null")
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

        suite.su(
            f"{suite.PG_BIN}/psql -h {sock_dir} -p {pg_port} -d postgres -c "
            f"\"CREATE ROLE {common.ROLE} LOGIN PASSWORD '{pg_password}'\"")
        suite.su(
            f"{suite.PG_BIN}/createdb -h {sock_dir} -p {pg_port} "
            f"-O {common.ROLE} {common.BASE_DB}")

        seed, seed_sql = seed_base_db(suite, resources, suite.JAR, pg_port, common.ROLE,
                                      pg_password, common.BASE_DB, env_secrets, passwords)
        seed_summary = {
            "seeded_users": 2,
            "migration_default_users": 1,  # V2 inserts guojiawei@tradepulse.local
            "users_total": 3,
            "active_refresh_sessions": 3,
            "flyway": "V1..V28 success",
            "seed_sql_snapshot": seed_sql,
            "open_time": common.iso(aligned - 600),
            "password_aliases": ["<passwordA>", "<passwordA2>", "<passwordB>",
                                 "<passwordC>", "<passwordBad>"],
        }

        dsn_by_clone = {}
        for clone, db in common.CLONE_DBS.items():
            suite.su(
                f"{suite.PG_BIN}/createdb -h {sock_dir} -p {pg_port} "
                f"-T {common.BASE_DB} -O {common.ROLE} {db}")
            dsn_by_clone[clone] = (
                f"postgresql://{common.ROLE}:{pg_password}@127.0.0.1:{pg_port}/{db}")
        counts_a = common.table_counts(dsn_by_clone["clone-a"], suite)
        counts_b = common.table_counts(dsn_by_clone["clone-b"], suite)
        if counts_a != counts_b:
            raise RuntimeError(f"clone table counts differ: {counts_a} vs {counts_b}")
        suite.log(f"clones created; tables identical ({len(counts_a)} tables)")

        # Seed tokens must be usable on both clones. They are run-level
        # values (issued once against the base DB) and are pre-seeded into
        # each clone's issued store; scenario steps then add per-clone,
        # per-step issuances.
        seed_issued = {
            "<access:seedA>": seed["registerA"]["accessToken"],
            "<refresh:seedA>": seed["registerA"]["refreshToken"],
            "<access:seedB>": seed["registerB"]["accessToken"],
            "<refresh:seedB>": seed["registerB"]["refreshToken"],
            "<access:seedAlogin>": seed["loginA"]["accessToken"],
            "<refresh:seedAlogin>": seed["loginA"]["refreshToken"],
        }
        for alias, value in seed_issued.items():
            redactor.register(alias, value)
        seed_uuids = suite.query(
            dsn_by_clone["clone-a"], "SELECT email, public_id FROM users ORDER BY email")
        for email, public_id in seed_uuids:
            alias = {"pir19-a@baseline.test": "<userA>",
                     "pir19-b@baseline.test": "<userB>"}.get(email, "<user?>")
            normalizer.register_value(str(public_id), alias)
            redactor.register(alias, str(public_id))

        for clone in CLONES:
            port, _service, listener = start_clone(
                suite, resources, suite.JAR, pg_port, common.ROLE, pg_password,
                common.CLONE_DBS[clone], env_secrets, clone)
            payload, probe_first = replay_clone(
                suite, clone, port, dsn_by_clone[clone], listener, redactor, normalizer,
                aligned, ingest_secret, passwords, seed_issued, prior_probe_first)
            results_by_clone[clone] = payload
            if probe_first:
                prior_probe_first = probe_first
            if not _service.stop():
                raise RuntimeError(f"{clone} instance exit not confirmed")
            resources.services.remove(_service)
            suite.log(f"{clone} instance stopped and exit confirmed")
            # Round 20 (final notifications): the clone's scenario and identity
            # probe are done and the Java instance is gone - drain the real
            # LISTEN thread to its COMPLETE result and record the normalized
            # payloads. The listener stays registered: suite.cleanup stops the
            # (already stopped) thread again and persists
            # notifications-<clone>.jsonl with exactly these payloads.
            finals = common.finalize_listener(listener)
            results_by_clone[clone]["final_notifications"] = [
                normalize_final_payload(item, normalizer) for item in finals]
            suite.log(f"{clone} final notifications recorded: {len(finals)}")

        clone_diffs = compare_clones(results_by_clone)
        suite.log(f"clone comparison: {len(clone_diffs)} differences")
    except BaseException as exc:  # noqa: BLE001
        body_failure = exc
        suite.log(f"FAILED {type(exc).__name__}: {exc}")
        suite.log("traceback (last 1500 chars):\n"
                  + traceback.format_exc()[-1500:])
    finally:
        cleanup_diagnostic = suite.cleanup(resources)

    # ---- fault injection: recorded observations only, before any gate ----
    fault_report: dict = {"specs": list(args.fault), "applied": []}
    if results_by_clone and not body_failure:
        for kind, target_key, clone in faults:
            description, effective = apply_fault(results_by_clone, kind, target_key, clone)
            fault_report["applied"].append({"fault": f"{kind}={target_key}@{clone}",
                                            "description": description,
                                            "effective": effective})
            suite.log(f"fault applied: {description} effective={effective}")

    listening = [port for port in resources.ports if suite.port_open(port)]
    # Only real Java processes whose command line references THIS run's jar
    # absolute path count as leftovers; a plain filename substring match
    # would also hit shells/editors/scripts that merely mention the path.
    java_leftover = common.java_processes_running_with(artifact_used["jar_path"])
    leaked_workdirs = [str(path) for path in Path(tempfile.gettempdir()).glob("pir11_work_*")]

    sanitize_report = common.sanitize_run_dir(run_dir, redactor)

    failure_reasons: list[str] = []
    if body_failure is not None:
        failure_reasons.append(f"runtime exception: {type(body_failure).__name__}: "
                               f"{body_failure}")
    for entry in fault_report["applied"]:
        if not entry["effective"]:
            failure_reasons.append(f"fault matched no recorded observation: {entry['fault']}")

    if results_by_clone:
        clone_diffs_out = compare_clones(results_by_clone)
    else:
        clone_diffs_out = []
    if clone_diffs_out:
        failure_reasons.append(
            f"clone differences: {clone_diffs_out[0]}"
            + (f" (+{len(clone_diffs_out) - 1} more)" if len(clone_diffs_out) > 1 else ""))

    required = declared_required_steps()
    mappings = []
    failed_assertions = 0
    unexpected_map: list[str] = []
    if results_by_clone:
        mappings, failed_assertions, unexpected_map = build_mappings(results_by_clone, required)
        for row in mappings:
            if row["status"] == "FAIL":
                failure_reasons.append(
                    f"mapping FAIL {row['method']} {row['path']}: " + "; ".join(row["reasons"]))
        if failed_assertions:
            failure_reasons.append(f"{failed_assertions} assertions failed")
        for entry in unexpected_map:
            failure_reasons.append(f"undeclared mapping observed: {entry}")
    else:
        failure_reasons.append("replay produced no clone results")

    token_identity = {clone: results_by_clone[clone]["token_identity"]
                      for clone in CLONES if clone in results_by_clone}

    # ---- round 20 gates: required identity facts + final notifications ----
    # Both are pure judgments over the recorded observations; the fault
    # injection has already mutated the record where a fault asked for it.
    identity_gate: dict = {
        "required": {clone: list(facts)
                     for clone, facts in REQUIRED_IDENTITY_FACTS.items()},
        "missing": [],
    }
    final_notification_report: dict = {}
    if results_by_clone:
        identity_gate["missing"] = missing_identity_facts(results_by_clone)
        failure_reasons.extend(identity_gate["missing"])
        expected_events = expected_final_notifications()
        for clone in CLONES:
            clone_data = results_by_clone.get(clone, {})
            recorded = clone_data.get("final_notifications", [])
            deltas_sum = sum(step.get("notifications_delta", 0)
                             for step in clone_data.get("steps", []))
            problems = final_notification_problems(clone, recorded, deltas_sum,
                                                   expected_events)
            final_notification_report[clone] = {
                "expected_count": len(expected_events),
                "recorded_count": len(recorded),
                "deltas_sum": deltas_sum,
                "payloads": recorded,
                "problems": problems,
                "ok": not problems,
            }
            failure_reasons.extend(problems)

    # ---- controlled success reference ----
    entries = reference_entries(results_by_clone) if results_by_clone else []
    reference_status: dict = {
        "mode": "establish" if args.establish_reference else "compare",
        "path": str(reference_path),
        "present": reference_path.is_file(),
        "matches": None,
        "differences": [],
        # Identity gate: the reference's source_tree_digest and classes_digest
        # must match this run's artifact (a rebuild on another machine may
        # produce different jar BYTES; that is recorded as an information
        # item below and is NOT a gate).
        "artifact_identity_matches_reference": None,
        "jar_bytes_match_reference": None,
        "results_sha256": None,
    }
    reference_artifact: dict = {}
    if reference_status["present"]:
        try:
            reference = json.loads(reference_path.read_text(encoding="utf-8"))
            reference_artifact = reference.get("artifact", {})
            matches, diffs = compare_with_reference(entries, reference)
            reference_status["matches"] = matches
            reference_status["differences"] = diffs[:20]
            reference_status["results_sha256"] = reference.get("results_sha256")
            identity_matches = (
                reference_artifact.get("source_tree_digest") == artifact["source_tree_digest"]
                and reference_artifact.get("classes_digest") == artifact["classes_digest"])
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
                "--establish-reference once after a passing run")
        else:
            if reference_status["matches"] is False:
                head = reference_status["differences"][:3]
                failure_reasons.append(
                    "run does not match the controlled success reference: " + "; ".join(head))
            if reference_status["artifact_identity_matches_reference"] is False:
                failure_reasons.append(
                    "artifact identity differs from the reference "
                    "(source_tree_digest/classes_digest); refusing to compare "
                    "business behavior across different baselines")
    elif not reference_status["present"]:
        suite.log("no existing reference: this run will establish it if it passes")
    elif (reference_status["matches"] is False
          or reference_status["artifact_identity_matches_reference"] is False):
        # Misuse guard: a run that does NOT match the existing reference must
        # not silently replace it. Print the differences and refuse unless
        # --force was given explicitly.
        if not args.force:
            failure_reasons.append(
                "refusing to overwrite the existing reference: this run does not "
                "match it (differences: "
                + "; ".join(reference_status["differences"][:3])
                + ("" if reference_status["artifact_identity_matches_reference"] else
                   "; artifact identity differs")
                + "); pass --force together with --establish-reference to replace "
                  "it deliberately")
        else:
            suite.log("--force given: the non-matching reference will be replaced "
                      "after the internal gates pass")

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
        "schema": "pir20-java-baseline-results/1",
        "run_id": suite.RUN_ID,
        "label": args.label,
        "workspace_root": str(common.ROOT),
        "artifact": artifact,
        "artifact_used": artifact_used,
        "clones": list(CLONES),
        "backends": backends_declaration(),
        "seed": seed_summary,
        "business_time": {"aligned_epoch": aligned, "open_time": common.iso(aligned - 600)},
        "declared_required_steps": required,
        "mappings": mappings,
        "assertions": [
            item for clone in CLONES
            for item in results_by_clone.get(clone, {}).get("assertions", [])],
        "token_identity": token_identity,
        "identity_gate": identity_gate,
        "final_notifications": final_notification_report,
        "comparison": {
            "clone_diff_count": len(clone_diffs_out),
            "clone_diffs": clone_diffs_out[:20],
            "reference": reference_status,
        },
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
        "schema": "pir20-java-baseline-assertions/1",
        "run_id": suite.RUN_ID,
        "total": len(results["assertions"]),
        "failed": failed_assertions,
        "assertions": results["assertions"],
    })
    common.dump_json(run_dir / "compare.json", {
        "schema": "pir20-java-baseline-compare/1",
        "run_id": suite.RUN_ID,
        "clones_identical": len(clone_diffs_out) == 0,
        "clone_diff_count": len(clone_diffs_out),
        "clone_diffs": clone_diffs_out[:20],
        "reference": reference_status,
        "note": "the round 18 'compare with the previous run' logic was removed; "
                "runs are compared against reference.json only",
    })
    common.dump_json(run_dir / "samples.redacted.json", {
        "schema": "pir20-java-baseline-samples/1",
        "run_id": suite.RUN_ID,
        "mappings": build_samples(steps_payload(results_by_clone)) if results_by_clone else {},
    })
    # Second sanitation pass over everything now on disk (including the JSON
    # artifacts written above): any raw value that slipped past normalization
    # is replaced in place and the merged report is persisted separately.
    second_pass = common.sanitize_run_dir(run_dir, redactor)
    merged_report = dict(sanitize_report)
    for alias, count in second_pass.items():
        merged_report[alias] = merged_report.get(alias, 0) + count
    if second_pass:
        results["cleanup"]["sanitized_aliases"] = merged_report
        results["exit_code"] = 0 if exit_ok else 1
        common.dump_json(run_dir / "results.json", results)
    common.dump_json(run_dir / "sanitize-report.json", {
        "schema": "pir20-java-sanitize-report/1",
        "run_id": suite.RUN_ID,
        "first_pass_aliases": sanitize_report,
        "second_pass_aliases": second_pass,
        "merged_aliases": merged_report,
    })
    suite.log(f"sanitization replaced secrets under aliases: {merged_report}")

    if exit_ok and args.establish_reference:
        # Only a run that passed every internal gate may (re)write the
        # reference. results.json is on disk, so its digest can be recorded.
        common.dump_json(reference_path, {
            "schema": "pir20-java-baseline-reference/1",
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
        # After a deliberate (re)establishment the fresh reference IS this
        # run's identity and payload.
        reference_status["artifact_identity_matches_reference"] = True
        reference_status["jar_bytes_match_reference"] = True
        reference_status["results_sha256"] = common.sha256_file(run_dir / "results.json")

    suite.log(f"exit_code={results['exit_code']} elapsed={time.time() - started:.1f}s")

    if dump_path:
        # The startup guard verified the path is outside the repository.
        Path(dump_path).write_text(json.dumps({
            "run_id": suite.RUN_ID,
            "pairs": redactor.pairs,
            "historical": redactor.historical,
        }), encoding="utf-8")

    if not exit_ok:
        for reason in failure_reasons:
            print(f"FAIL reason: {reason}", file=sys.stderr)
        print(f"baseline run did not pass cleanly; see {run_dir}", file=sys.stderr)
        return 1

    # Success pointer: only a fully passing run advances it. A failed run
    # leaves the existing pointer and reference untouched.
    common.dump_json(latest_path, {
        "schema": "pir20-java-baseline-latest/1",
        "run_dir": f"runs/{suite.RUN_ID}",
        "results": f"runs/{suite.RUN_ID}/results.json",
        "reference": "reference.json",
        "reference_matches": reference_status["matches"],
        "reference_artifact_identity_matches":
            reference_status["artifact_identity_matches_reference"],
        "jar_bytes_match_reference": reference_status["jar_bytes_match_reference"],
        "reference_results_sha256": reference_status["results_sha256"],
        "exit_code": 0,
        "finished": datetime.now(timezone.utc).isoformat(),
    })
    if body_failure is not None:  # pragma: no cover - exit_ok excludes this
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
