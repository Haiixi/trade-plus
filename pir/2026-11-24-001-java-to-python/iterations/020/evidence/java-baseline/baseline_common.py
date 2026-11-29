"""Shared helpers for the round 20 Java baseline replay suite.

Loads the reviewed round 9 harness (importlib), provides secret redaction,
value normalization, assertion recording and run-directory sanitation used by
``run_java_baseline.py`` and the scenario modules.

Round 20 changes versus the round 19 version (review findings: response
order, final notifications, required identity facts):

- Every round 19 public name keeps its signature (this module is imported by
  the parallel marketdata-read task); this round only ADDS
  ``finalize_listener``: wait until the LISTEN thread has been quiet for
  ``quiet_seconds`` (or ``max_wait`` elapsed), then stop the thread (join,
  raising when it survives) and return the COMPLETE real payload list.
- Module docstrings and artifact schema names are bumped to ``pir20``; all
  behavior constants (role/db/e-mail names) are unchanged.
- The round 19 semantics listed below are kept verbatim.

Round 19 changes versus the round 18 version:

- Every path is derived from this file's own location; no checkout path is
  hardcoded anywhere, so a relocated copy resolves into itself.
- ``Redactor`` no longer resolves aliases through equivalence chains. Token
  identity is keyed by (clone, step) in ``ScenarioContext.issued``; the
  redactor keeps every value ever registered (active pairs plus historical
  pairs) so both clones' issuances are redacted from persisted evidence.
- ``ensure_runtime_on_path`` puts THIS checkout's ``runtime/python`` first on
  ``sys.path`` before any ``tradepulse_runtime`` import and refuses to
  continue when the imported package resolves outside this workspace (the
  editable install's meta-path finder records the sender workspace path).
- ``adapt_suite`` re-points the reused round 9 harness at the current
  checkout (``ROOT``, ``PY``, ``PG_BIN`` with the ``PIR_PG_BIN`` override).
- Module level keeps ``RUNS``, ``LATEST_JSON`` and adds ``REFERENCE_JSON``;
  the entry points read them at call time so equivalent drivers can redirect
  them.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

JAVA_BASELINE = Path(__file__).resolve().parent
ROOT = JAVA_BASELINE.parents[5]
ITERATIONS = ROOT / "pir/2026-11-24-001-java-to-python/iterations"
RUNS = JAVA_BASELINE / "runs"
LATEST_JSON = JAVA_BASELINE / "latest.json"
REFERENCE_JSON = JAVA_BASELINE / "reference.json"
HARNESS = ITERATIONS / "009/evidence/run_ingest_suite.py"
VENV_PY = ROOT / "runtime/python/.venv/bin/python"
DEFAULT_PG_BIN = Path("/usr/lib/postgresql/16/bin")

# The ONE shared definition of the fixed baseline identity, used by both
# build_java_artifact.py and run_java_baseline.py: an artifact record is only
# accepted when it names this source revision, this git archive stream digest,
# and a jar whose classes digest and 28 migrations match the repository.
BASELINE_REVISION = "8e84954aba4c6ad494aefc87c6c8448e21fc0dfb"
EXPECTED_TREE_DIGEST = "7c09c149f6e869194de2a8f3b03a91b943e9f4ef81bdc1f8261d2bb297d91ab0"
EXPECTED_MIGRATIONS = 28
MIGRATION_DIR = ROOT / "tradepulse-bootstrap/src/main/resources/db/migration"

ROLE = "pir19_test"
BASE_DB = "pir19_base"
CLONE_DBS = {"clone-a": "pir19_clone_a", "clone-b": "pir19_clone_b"}
EMAIL_A = "pir19-a@baseline.test"
EMAIL_B = "pir19-b@baseline.test"
EMAIL_C = "pir19-c@baseline.test"
EMAIL_UNKNOWN = "pir19-nobody@baseline.test"
FLYWAY_VERSIONS = 28

ISO_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$"
)


def pg_bin() -> Path:
    """PostgreSQL 16 binary directory; override with PIR_PG_BIN."""
    return Path(os.environ.get("PIR_PG_BIN", str(DEFAULT_PG_BIN)))


def load_suite(evidence_root: Path):
    """Import the round 9 harness with PIR_EVIDENCE_ROOT pointed at evidence_root."""
    if not HARNESS.resolve().is_relative_to(ROOT):
        raise RuntimeError(
            f"round-9 harness resolved outside the current workspace: {HARNESS}")
    spec = importlib.util.spec_from_file_location("pir19_ingest_suite", HARNESS)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {"PIR_EVIDENCE_ROOT": str(evidence_root)}):
        spec.loader.exec_module(module)
    return module


def adapt_suite(suite) -> list[str]:
    """Re-point the reused harness at THIS checkout after loading.

    The harness module keeps a few checkout-derived globals (ROOT, PY and the
    PG binary directory). 019 never calls a harness function that reaches into
    those except through these attributes (cleanup/pg_ctl use PG_BIN; the
    Python-service and compose helpers are not used by the replay), so
    overriding the attributes makes the harness fully local. Returns the
    names actually overridden, for the run log.
    """
    targets = {"ROOT": ROOT, "PY": VENV_PY, "PG_BIN": pg_bin()}
    if not pg_bin().is_dir():
        raise RuntimeError(
            f"PG binary directory missing: {pg_bin()} (override with PIR_PG_BIN)")
    overridden = []
    for name, value in targets.items():
        if getattr(suite, name, None) != value:
            setattr(suite, name, value)
            overridden.append(name)
    return overridden


def ensure_runtime_on_path() -> Path:
    """Put THIS checkout's runtime/python first on sys.path, then import.

    The project venv installs ``tradepulse_runtime`` editable; the installed
    meta-path finder records the SENDER workspace's absolute path, so a copied
    venv would silently import the original tree. The standard PathFinder runs
    before that appended finder, so having the current checkout's
    ``runtime/python`` at ``sys.path[0]`` wins. The resolved package must live
    inside this workspace or the run is refused.
    """
    package_root = (ROOT / "runtime/python").resolve()
    if str(package_root) in sys.path:
        sys.path.remove(str(package_root))
    sys.path.insert(0, str(package_root))
    import tradepulse_runtime

    package_path = Path(tradepulse_runtime.__file__).resolve()
    if not package_path.is_relative_to(ROOT):
        raise RuntimeError(
            "tradepulse_runtime resolved outside the current workspace: "
            f"{package_path} (workspace root {ROOT})")
    return package_path


def iso(epoch_seconds: int) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


class Redactor:
    """Replaces exact secret occurrences with fixed aliases in every persisted
    artifact and log line.

    Round 19 semantics: the redactor is ONLY a replacement table, never a
    token-identity registry. Registering the same alias again keeps the old
    value as a historical pair (still redacted); registering the same value
    under another alias keeps both replacements. Retrieval of issued tokens
    goes through ``ScenarioContext.issued`` keyed by (clone, step), not
    through this table, so two issuances of the same bytes (deterministic
    HS256 within one second) or one alias re-issued with different values
    across clones can never redirect a lookup.
    """

    def __init__(self) -> None:
        self.pairs: list[tuple[str, str]] = []
        self.historical: list[tuple[str, str]] = []

    def register(self, alias: str, value: str | None) -> None:
        if not value or len(value) < 6:
            return
        for index, (existing, known_alias) in enumerate(self.pairs):
            if known_alias == alias:
                if existing == value:
                    return
                # The alias is re-issued with a new value (e.g. the second
                # clone replays the scenario): the old value stays covered as
                # a historical replacement pair.
                self.historical.append((existing, alias))
                self.pairs[index] = (value, alias)
                return
        self.pairs.append((value, alias))

    def active_value(self, alias: str) -> str | None:
        for value, known_alias in self.pairs:
            if known_alias == alias:
                return value
        return None

    def covers(self, value: str) -> bool:
        return any(existing == value for existing, _ in self.pairs + self.historical)

    def values(self) -> list[str]:
        return [value for value, _alias in self.pairs]

    def redact(self, obj: Any) -> Any:
        if isinstance(obj, str):
            out = obj
            for value, alias in self.pairs + self.historical:
                if value in out:
                    out = out.replace(value, alias)
            return out
        if isinstance(obj, dict):
            return {key: self.redact(item) for key, item in obj.items()}
        if isinstance(obj, list):
            return [self.redact(item) for item in obj]
        return obj


class Normalizer:
    """Maps known dynamic values to stable aliases, then bounds-checked
    timestamps and lag seconds, so two runs or clones become comparable."""

    def __init__(self, redactor: Redactor) -> None:
        self.redactor = redactor
        self.values: dict[str, str] = {}

    def register_value(self, value: str, alias: str) -> None:
        # First alias wins: aligned-derived times can coincide across runs
        # (e.g. the 15m seed bucket equals the OKX seed time when
        # aligned % 900 == 300); a stable mapping keeps runs comparable.
        if value not in self.values:
            self.values[value] = alias

    def normalize(self, obj: Any, ts_bounds: tuple[float, float] | None = None,
                  lag_bounds: tuple[int, int] | None = None) -> Any:
        if isinstance(obj, str):
            if obj in self.values:
                return self.values[obj]
            out = obj
            for value, alias in self.redactor.pairs + self.redactor.historical:
                if value in out:
                    out = out.replace(value, alias)
            for value, alias in self.values.items():
                if value in out:
                    out = out.replace(value, alias)
            if ISO_TS_RE.match(out) and ts_bounds is not None:
                try:
                    parsed = datetime.fromisoformat(out.replace("Z", "+00:00")).timestamp()
                except ValueError:
                    return out
                if ts_bounds[0] <= parsed <= ts_bounds[1]:
                    return "<ts>"
            return out
        if isinstance(obj, bool):
            return obj
        if isinstance(obj, int) and lag_bounds is not None and lag_bounds[0] <= obj <= lag_bounds[1]:
            return "<lag>"
        if isinstance(obj, dict):
            return {key: self.normalize(item, ts_bounds, lag_bounds)
                    for key, item in obj.items()}
        if isinstance(obj, list):
            return [self.normalize(item, ts_bounds, lag_bounds) for item in obj]
        return obj


@dataclass
class Asserter:
    clone: str
    items: list[dict] = field(default_factory=list)

    def check(self, step_id: str, mapping: str, kind: str, expect: Any,
              actual: Any, passed: bool) -> bool:
        self.items.append({
            "id": f"{self.clone}:{step_id}.{kind}",
            "clone": self.clone,
            "mapping": mapping,
            "kind": kind,
            "expect": expect,
            "actual": actual,
            "result": "PASS" if passed else "FAIL",
        })
        return passed

    @property
    def failed(self) -> int:
        return sum(1 for item in self.items if item["result"] == "FAIL")


@dataclass
class ScenarioContext:
    clone: str
    port: int
    dsn: str
    listener: Any
    suite: Any
    redactor: Redactor
    normalizer: Normalizer
    asserter: Asserter
    aligned: int
    passwords: dict[str, str]
    ingest_secret: str = ""
    steps: list[dict] = field(default_factory=list)
    user_aliases: dict[str, str] = field(default_factory=dict)
    # Token identity for THIS clone: alias -> the value actually issued here
    # (or the run-level seed value pre-seeded before the scenario). Retrieval
    # is strictly per clone and per step alias; the redactor is never queried
    # for lookups.
    issued: dict[str, str] = field(default_factory=dict)
    issued_lookups: int = 0

    def issued_value(self, alias: str) -> str:
        self.issued_lookups += 1
        try:
            return self.issued[alias]
        except KeyError:
            raise KeyError(
                f"no value issued under {alias} in {self.clone}; issued aliases: "
                f"{sorted(self.issued)}") from None

    def notifications_before(self) -> int:
        return len(self.listener.payloads)

    def auth_snapshot(self) -> dict:
        total = self.suite.query(self.dsn, "SELECT count(*) FROM users")[0][0]
        rows = self.suite.query(
            self.dsn,
            "SELECT u.email,"
            " count(r.id) FILTER (WHERE r.revoked_at IS NULL),"
            " u.token_version"
            " FROM users u LEFT JOIN refresh_sessions r ON r.user_id = u.id"
            " GROUP BY u.id, u.email, u.token_version ORDER BY u.email",
        )
        per_user = {}
        for email, active, version in rows:
            per_user[email] = {
                "active_refresh_sessions": int(active),
                "token_version": int(version),
            }
        return {"users": int(total), "per_user": per_user}

    def counts(self) -> dict[str, int]:
        rows = self.suite.query(
            self.dsn,
            "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename",
        )
        return {
            name: int(self.suite.query(self.dsn, f'SELECT count(*) FROM "{name}"')[0][0])
            for (name,) in rows
        }

    def candle_counts_by_interval(self) -> dict[str, int]:
        rows = self.suite.query(
            self.dsn,
            "SELECT interval, count(*) FROM candles GROUP BY interval ORDER BY interval",
        )
        return {interval: int(count) for interval, count in rows}


def check_content_type(ctx: ScenarioContext, step_id: str, mapping: str, response,
                       expect_json: bool = True) -> None:
    """Assert the applicable media type: application/json for JSON bodies,
    no body and no content-type for 204 responses."""
    content_type = response.headers.get("content-type") or ""
    if expect_json:
        ctx.asserter.check(step_id, mapping, "http", "application/json",
                           content_type.split(";")[0],
                           content_type.startswith("application/json"))
    else:
        ctx.asserter.check(step_id, mapping, "http",
                           {"no-body": True, "no-content-type": True},
                           {"no-body": response.content == b"",
                            "no-content-type": content_type == ""},
                           response.content == b"" and content_type == "")


def register_user_aliases(ctx: ScenarioContext) -> None:
    alias_by_email = {EMAIL_A: "<userA>", EMAIL_B: "<userB>", EMAIL_C: "<userC>"}
    rows = ctx.suite.query(ctx.dsn, "SELECT email, public_id FROM users ORDER BY email")
    for email, public_id in rows:
        alias = alias_by_email.get(email, "<user?>")
        ctx.user_aliases[email] = alias
        ctx.normalizer.register_value(str(public_id), alias)
        ctx.redactor.register(alias, str(public_id))


def finish_step(
    ctx: ScenarioContext,
    *,
    step_id: str,
    mapping: str,
    request: dict,
    response: Any,
    http_response: Any = None,
    ts_bounds: tuple[float, float] | None = None,
    lag_bounds: tuple[int, int] | None = None,
    sql_snapshot: dict | None = None,
    notifications_delta: int = 0,
    notes: dict | None = None,
) -> dict:
    if http_response is not None:
        check_content_type(ctx, step_id, mapping, http_response,
                           expect_json=http_response.status_code != 204)
    body = ctx.normalizer.normalize(response, ts_bounds=ts_bounds, lag_bounds=lag_bounds)
    normalized_request = ctx.normalizer.normalize(ctx.redactor.redact(request))
    step = {
        "id": step_id,
        "mapping": mapping,
        "request": normalized_request,
        "response": body,
        "sql": sql_snapshot if sql_snapshot is not None else {},
        "notifications_delta": notifications_delta,
    }
    if notes:
        step["notes"] = ctx.redactor.redact(notes)
    ctx.steps.append(step)
    return step


def sanitize_run_dir(run_dir: Path, redactor: Redactor) -> dict[str, int]:
    """Replace every registered secret (active AND historical values, so both
    clones' issuances are covered) in all files under run_dir; returns a
    per-alias replacement count. Values are never written to the report."""
    report: dict[str, int] = {}
    for path in sorted(run_dir.rglob("*")):
        if not path.is_file():
            continue
        data = path.read_bytes()
        changed = False
        for value, alias in redactor.pairs + redactor.historical:
            needle = value.encode("utf-8")
            count = data.count(needle)
            if count:
                data = data.replace(needle, alias.encode("utf-8"))
                report[alias] = report.get(alias, 0) + count
                changed = True
        if changed:
            path.write_bytes(data)
    return report


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def jar_classes_digest(jar: Path) -> str:
    """SHA-256 over sorted BOOT-INF/classes/ entries as name + NUL + bytes."""
    digest = hashlib.sha256()
    with zipfile.ZipFile(jar) as archive:
        entries = sorted(
            (info for info in archive.infolist()
             if not info.is_dir() and info.filename.startswith("BOOT-INF/classes/")),
            key=lambda info: info.filename,
        )
        for info in entries:
            digest.update(info.filename.encode("utf-8"))
            digest.update(b"\x00")
            digest.update(archive.read(info))
    return digest.hexdigest()


def jar_migrations(jar: Path) -> dict[str, bytes]:
    prefix = "BOOT-INF/classes/db/migration/"
    with zipfile.ZipFile(jar) as archive:
        return {
            name[len(prefix):]: archive.read(name)
            for name in archive.namelist()
            if name.startswith(prefix) and name.endswith(".sql")
        }


def repo_migrations() -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(MIGRATION_DIR.glob("*.sql"))}


def migrations_match_repo(jar_migration_bytes: dict[str, bytes],
                          repo_migration_bytes: dict[str, bytes]) -> bool:
    return (len(jar_migration_bytes) == EXPECTED_MIGRATIONS
            and len(repo_migration_bytes) == EXPECTED_MIGRATIONS
            and set(jar_migration_bytes) == set(repo_migration_bytes)
            and all(jar_migration_bytes[key] == repo_migration_bytes[key]
                    for key in jar_migration_bytes))


def verify_artifact_identity(artifact: dict, jar: Path) -> list[str]:
    """Check an artifact record against the FIXED baseline identity shared by
    the build and replay entries; returns a list of problems (empty = ok).

    source_revision and source_tree_digest must equal the fixed values; the
    classes digest is RECOMPUTED from the jar bytes and must equal the record;
    the jar's migrations must be exactly the repository's 28 files byte for
    byte. A self-consistent record that names a different baseline is
    rejected. A jar that cannot be read as a zip at all (or an unreadable
    record) is reported as a problem string, never raised, so callers turn it
    into a clean rejection."""
    problems: list[str] = []
    if artifact.get("source_revision") != BASELINE_REVISION:
        problems.append(
            f"source_revision {artifact.get('source_revision')!r} != {BASELINE_REVISION!r}")
    if artifact.get("source_tree_digest") != EXPECTED_TREE_DIGEST:
        problems.append(
            f"source_tree_digest {artifact.get('source_tree_digest')!r} != "
            f"{EXPECTED_TREE_DIGEST!r}")
    recorded = artifact.get("classes_digest")
    try:
        actual = jar_classes_digest(jar)
    except (OSError, zipfile.BadZipFile, EOFError, KeyError, ValueError) as exc:
        problems.append(f"jar unreadable as a baseline jar: {type(exc).__name__}: {exc}")
        return problems
    if recorded != actual:
        problems.append(f"classes_digest mismatch: jar recomputes to {actual!r}, "
                        f"record says {recorded!r}")
    repo_bytes = repo_migrations()
    try:
        jar_migration_bytes = jar_migrations(jar)
    except (OSError, zipfile.BadZipFile, EOFError, KeyError, ValueError) as exc:
        problems.append(f"jar migrations unreadable: {type(exc).__name__}: {exc}")
        return problems
    if not migrations_match_repo(jar_migration_bytes, repo_bytes):
        problems.append(
            f"jar migrations do not match the repository byte for byte "
            f"(jar has {len(jar_migration_bytes)}, repo has {len(repo_bytes)})")
    return problems


def java_processes_running_with(jar_path) -> list[str]:
    """PIDs of real Java processes whose command line references THIS jar's
    absolute path.

    Reads /proc directly instead of ``pgrep -f``: a filename substring match
    also hits shells, editors or parallel scripts that merely MENTION the jar
    path in their command line, which would fail otherwise-clean runs. Only a
    process whose executable name (comm) is exactly ``java`` counts, and only
    when its command line contains the jar's absolute path."""
    target = str(Path(jar_path).resolve())
    hits: list[str] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text().strip()
            raw_cmdline = (entry / "cmdline").read_bytes()
        except OSError:
            continue  # vanished mid-scan or not readable
        if comm != "java" or not raw_cmdline:
            continue
        args = raw_cmdline.decode("utf-8", "replace").split("\0")
        if target in " ".join(args):
            hits.append(entry.name)
    return sorted(hits, key=int)


def finalize_listener(listener, quiet_seconds: float = 2.0, max_wait: float = 15.0) -> list[str]:
    """Drain one LISTEN thread to its COMPLETE real result, then stop it.

    Round 20 (final notifications): the caller has finished the whole clone
    scenario (Java instance already stopped and its exit confirmed) and now
    wants every payload the real LISTEN connection collected - including any
    late event another connection may still deliver. Waits until NO new
    payload arrived for ``quiet_seconds`` or ``max_wait`` elapsed overall,
    then calls ``listener.stop_listener()`` (join; raises when the thread
    survives the stop timeout) and returns the full ``listener.payloads``
    list. Calling ``stop_listener()`` again later (as the round 9 harness
    cleanup does) is safe on a stopped thread and the persisted
    ``notifications-<clone>.jsonl`` keeps exactly this result.
    """
    deadline = time.monotonic() + max_wait
    last_count = len(listener.payloads)
    last_change = time.monotonic()
    while time.monotonic() < deadline:
        time.sleep(0.1)
        count = len(listener.payloads)
        if count != last_count:
            last_count = count
            last_change = time.monotonic()
        elif time.monotonic() - last_change >= quiet_seconds:
            break
    listener.stop_listener()
    return list(listener.payloads)


def dump_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def table_counts(dsn: str, suite: Any) -> dict[str, int]:
    rows = suite.query(
        dsn, "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
    )
    return {
        name: int(suite.query(dsn, f'SELECT count(*) FROM "{name}"')[0][0])
        for (name,) in rows
    }
