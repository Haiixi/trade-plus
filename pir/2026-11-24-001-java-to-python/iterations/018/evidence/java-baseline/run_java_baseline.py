"""Round 18 Java behavior baseline: replay 11 mappings on two seeded clones.

Run from the repository root:
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/018/evidence/java-baseline/run_java_baseline.py \
    [--artifact PATH] [--build] [--label NAME]

Uses the reviewed round 9 harness for the temporary PG16 cluster, workspace
acquisition and cleanup. Seeds one base database through the real
``POST /api/v1/auth/register`` and ``POST /api/v1/auth/login`` endpoints of the
baseline jar, clones it into two identical databases, replays the 7 auth
mappings and the 4 marketdata ingest mappings against each clone, and fails
when any assertion, any clone-to-clone difference or the cleanup confirmation
disagrees. Evidence is normalized and secret-free.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

import baseline_common as common  # noqa: E402
import scenario_auth  # noqa: E402
import scenario_ingest  # noqa: E402

JAVA_BASELINE = common.JAVA_BASELINE
ARTIFACT_JSON = JAVA_BASELINE / "java-artifact.json"
BUILD_SCRIPT = JAVA_BASELINE / "build_java_artifact.py"
LATEST_JSON = JAVA_BASELINE / "latest.json"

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
MAPPING_ORDER = list(MAPPING_META)


def load_artifact() -> dict:
    if not ARTIFACT_JSON.is_file():
        raise RuntimeError(f"missing {ARTIFACT_JSON}; run build_java_artifact.py first")
    artifact = json.loads(ARTIFACT_JSON.read_text(encoding="utf-8"))
    jar = Path(artifact["jar_path"])
    if not jar.is_file():
        raise RuntimeError(f"artifact jar missing: {jar}")
    digest = common.sha256_file(jar)
    if digest != artifact["jar_sha256"]:
        raise RuntimeError(
            f"artifact jar digest mismatch: {jar} {digest} != {artifact['jar_sha256']}")
    return artifact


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


def replay_clone(suite, clone: str, port: int, dsn: str, listener, redactor, normalizer,
                 aligned: int, ingest_secret: str, passwords: dict[str, str]) -> dict:
    asserter = common.Asserter(clone)
    ctx = common.ScenarioContext(
        clone=clone, port=port, dsn=dsn, listener=listener, suite=suite,
        redactor=redactor, normalizer=normalizer, asserter=asserter, aligned=aligned,
        passwords=passwords, ingest_secret=ingest_secret)
    common.register_user_aliases(ctx)
    scenario_auth.run(ctx)
    scenario_ingest.run(ctx)
    suite.log(f"{clone}: steps={len(ctx.steps)} assertions={len(asserter.items)} "
              f"failed={asserter.failed}")
    return {"steps": ctx.steps, "assertions": asserter.items}


def build_mappings(results_by_clone: dict[str, dict]) -> tuple[list[dict], int]:
    mappings = []
    total_failed = 0
    for mapping in MAPPING_ORDER:
        controller, handler = MAPPING_META[mapping]
        steps: list[dict] = []
        assertion_stats = {"total": 0, "passed": 0, "failed": 0}
        for clone in ("clone-a", "clone-b"):
            clone_result = results_by_clone.get(clone, {"steps": [], "assertions": []})
            steps.extend(step for step in clone_result["steps"] if step["mapping"] == mapping)
            for item in clone_result["assertions"]:
                if item["mapping"] == mapping:
                    assertion_stats["total"] += 1
                    if item["result"] == "PASS":
                        assertion_stats["passed"] += 1
                    else:
                        assertion_stats["failed"] += 1
        total_failed += assertion_stats["failed"]
        mappings.append({
            "method": mapping.split(" ", 1)[0],
            "path": mapping.split(" ", 1)[1],
            "controller": controller,
            "handler": handler,
            "replayed_on": ["clone-a", "clone-b"],
            "steps": steps,
            "assertions": assertion_stats,
            "status": "PASS" if assertion_stats["failed"] == 0 and steps else "FAIL",
        })
    return mappings, total_failed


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


def comparable_step(step: dict) -> dict:
    """Copy of a step for cross-clone/cross-run comparison: contract arrays
    backed by ``Map.copyOf`` (the legacy GET items and the checkpoints embedded
    in ingest responses) are recorded in their raw order but compared by
    symbol; token aliases are abstracted; the first bean-validation error
    reported for a multi-field-invalid body is not a defined cross-JVM order
    (a34 observes email vs password flipping between clones) and is compared
    as an opaque marker. Everything else must match."""
    clone = json.loads(json.dumps(step))
    body = clone.get("response", {}).get("body")
    if isinstance(body, dict):
        body.pop("order", None)
        checkpoints = body.get("checkpoints")
        if isinstance(checkpoints, list):
            body["checkpoints"] = sorted(checkpoints, key=lambda item: item.get("symbol", ""))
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
    steps_a = results_by_clone["clone-a"]["steps"]
    steps_b = results_by_clone["clone-b"]["steps"]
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
    parser.add_argument("--artifact", default=str(ARTIFACT_JSON))
    parser.add_argument("--build", action="store_true", help="run build_java_artifact.py first")
    parser.add_argument("--label", default="java-baseline")
    args = parser.parse_args()

    started = time.time()
    if args.build:
        proc = subprocess.run(
            [sys.executable, "-B", str(BUILD_SCRIPT)], capture_output=True, text=True)
        suite_log = f"build rc={proc.returncode}"
        if proc.returncode != 0:
            print(proc.stdout[-2000:] + proc.stderr[-2000:], file=sys.stderr)
            print(suite_log)
            return 1
        print(suite_log)

    artifact = load_artifact()
    dump_path = os.environ.get("PIR18_SECRETS_DUMP")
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
            print(f"refusing PIR18_SECRETS_DUMP inside the repository: "
                  f"{Path(dump_path).resolve()}", file=sys.stderr)
            return 1
    suite = common.load_suite(common.RUNS)
    if suite.ROOT != common.ROOT:
        raise RuntimeError(f"harness ROOT mismatch: {suite.ROOT}")
    if not suite.PG_BIN.is_dir():
        raise RuntimeError(f"PG_BIN missing: {suite.PG_BIN}")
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
    suite.log(f"round18 java baseline run={suite.RUN_ID} dir={run_dir}")
    suite.log(f"artifact jar={suite.JAR} sha256={artifact['jar_sha256']} "
              f"mode={artifact['build_mode']} classes_digest={artifact['classes_digest']}")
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

        # Seed tokens must be usable on both clones: register aliases under
        # fixed names before replay.
        redactor.register("<access:seedA>", seed["registerA"]["accessToken"])
        redactor.register("<refresh:seedA>", seed["registerA"]["refreshToken"])
        redactor.register("<access:seedB>", seed["registerB"]["accessToken"])
        redactor.register("<refresh:seedB>", seed["registerB"]["refreshToken"])
        redactor.register("<access:seedAlogin>", seed["loginA"]["accessToken"])
        redactor.register("<refresh:seedAlogin>", seed["loginA"]["refreshToken"])
        seed_uuids = suite.query(
            dsn_by_clone["clone-a"], "SELECT email, public_id FROM users ORDER BY email")
        for email, public_id in seed_uuids:
            alias = {"pir18-a@baseline.test": "<userA>",
                     "pir18-b@baseline.test": "<userB>"}.get(email, "<user?>")
            normalizer.register_value(str(public_id), alias)
            redactor.register(alias, str(public_id))

        for clone in ("clone-a", "clone-b"):
            port, _service, listener = start_clone(
                suite, resources, suite.JAR, pg_port, common.ROLE, pg_password,
                common.CLONE_DBS[clone], env_secrets, clone)
            results_by_clone[clone] = replay_clone(
                suite, clone, port, dsn_by_clone[clone], listener, redactor, normalizer,
                aligned, ingest_secret, passwords)
            if not _service.stop():
                raise RuntimeError(f"{clone} instance exit not confirmed")
            resources.services.remove(_service)
            suite.log(f"{clone} instance stopped and exit confirmed")
            # The listener stays registered: suite.cleanup stops it and
            # persists notifications-<clone>.jsonl in the run directory.

        clone_diffs = compare_clones(results_by_clone)
        suite.log(f"clone comparison: {len(clone_diffs)} differences")
    except BaseException as exc:  # noqa: BLE001
        body_failure = exc
        suite.log(f"FAILED {type(exc).__name__}: {exc}")
    finally:
        cleanup_diagnostic = suite.cleanup(resources)

    listening = [port for port in resources.ports if suite.port_open(port)]
    pgrep = subprocess.run(["pgrep", "-f", "tradepulse-bootstrap-baseline.jar"],
                           capture_output=True, text=True)
    leaked_workdirs = [str(path) for path in Path("/tmp").glob("pir11_work_*")]

    sanitize_report = common.sanitize_run_dir(run_dir, redactor)

    exit_ok = (
        body_failure is None
        and cleanup_diagnostic is None
        and not listening
        and pgrep.returncode != 0
        and not leaked_workdirs
        and len(results_by_clone) == 2
    )
    clone_diffs_out: list = []
    cross_run = {"cross_run_identical": None, "previous_run": None, "differences": []}
    if len(results_by_clone) == 2:
        clone_diffs_out = compare_clones(results_by_clone)
        if clone_diffs_out:
            exit_ok = False
        previous = common.previous_run_dir(run_dir)
        if previous is not None:
            previous_results = json.loads(
                (previous / "results.json").read_text(encoding="utf-8"))
            previous_steps = sorted(
                [step for mapping in previous_results["mappings"] for step in mapping["steps"]],
                key=lambda step: (step["mapping"], step["id"]))
            current_steps = steps_payload(results_by_clone)
            identical = (
                json.dumps([comparable_step(step) for step in previous_steps], sort_keys=True)
                == json.dumps([comparable_step(step) for step in current_steps], sort_keys=True))
            differences: list[str] = []
            if not identical:
                for prev_step, curr_step in zip(previous_steps, current_steps):
                    if steps_differ(prev_step, curr_step):
                        differences.append(
                            f"step {prev_step.get('id')} differs between runs")
                if len(previous_steps) != len(current_steps):
                    differences.append(
                        f"step count differs across runs: {len(previous_steps)} vs "
                        f"{len(current_steps)}")
            cross_run = {
                "cross_run_identical": identical,
                "previous_run": previous.name,
                "differences": differences,
            }
            suite.log(f"cross-run comparison vs {previous.name}: identical={identical}")

    assertions = []
    for clone in ("clone-a", "clone-b"):
        assertions.extend(results_by_clone.get(clone, {}).get("assertions", []))
    mappings, failed_assertions = build_mappings(results_by_clone)
    exit_ok = exit_ok and failed_assertions == 0 and len(mappings) == len(MAPPING_ORDER)

    results = {
        "schema": "pir18-java-baseline-results/1",
        "run_id": suite.RUN_ID,
        "label": args.label,
        "artifact": artifact,
        "clones": ["clone-a", "clone-b"],
        "seed": seed_summary,
        "business_time": {"aligned_epoch": aligned, "open_time": common.iso(aligned - 600)},
        "mappings": mappings,
        "assertions": assertions,
        "comparison": {
            "clone_diff_count": len(clone_diffs_out),
            "clone_diffs": clone_diffs_out[:20],
            **cross_run,
        },
        "cleanup": {
            "diagnostic": cleanup_diagnostic,
            "listening_ports": listening,
            "java_processes_left": pgrep.stdout.split(),
            "leaked_workdirs": leaked_workdirs,
            "sanitized_aliases": sanitize_report,
        },
        "exit_code": 0 if exit_ok else 1,
    }
    common.dump_json(run_dir / "results.json", results)
    common.dump_json(run_dir / "assertions.json", {
        "schema": "pir18-java-baseline-assertions/1",
        "run_id": suite.RUN_ID,
        "total": len(assertions),
        "failed": failed_assertions,
        "assertions": assertions,
    })
    common.dump_json(run_dir / "compare.json", {
        "schema": "pir18-java-baseline-compare/1",
        "run_id": suite.RUN_ID,
        "clones_identical": len(clone_diffs_out) == 0,
        "clone_diff_count": len(clone_diffs_out),
        "clone_diffs": clone_diffs_out[:20],
        **cross_run,
    })
    common.dump_json(run_dir / "samples.redacted.json", {
        "schema": "pir18-java-baseline-samples/1",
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
        "schema": "pir18-java-sanitize-report/1",
        "run_id": suite.RUN_ID,
        "first_pass_aliases": sanitize_report,
        "second_pass_aliases": second_pass,
        "merged_aliases": merged_report,
    })
    suite.log(f"sanitization replaced secrets under aliases: {merged_report}")
    suite.log(f"exit_code={results['exit_code']} elapsed={time.time() - started:.1f}s")

    if dump_path:
        # The startup guard verified the path is outside the repository.
        Path(dump_path).write_text(json.dumps({
            "run_id": suite.RUN_ID,
            "pairs": redactor.pairs,
            "historical": redactor.historical,
        }), encoding="utf-8")

    if exit_ok:
        common.dump_json(LATEST_JSON, {
            "schema": "pir18-java-baseline-latest/1",
            "run_dir": f"runs/{suite.RUN_ID}",
            "results": f"runs/{suite.RUN_ID}/results.json",
            "exit_code": 0,
            "finished": datetime.now(timezone.utc).isoformat(),
        })

    if body_failure is not None:
        print(f"BODY FAILED: {type(body_failure).__name__}: {body_failure}", file=sys.stderr)
        return 1
    if not exit_ok:
        print(f"baseline run did not pass cleanly; see {run_dir}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
