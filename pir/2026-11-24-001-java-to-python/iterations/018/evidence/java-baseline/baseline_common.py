"""Shared helpers for the round 18 Java baseline replay suite.

Loads the reviewed round 9 harness (importlib), provides secret redaction,
value normalization, assertion recording and run-directory sanitation used by
``run_java_baseline.py`` and the scenario modules.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path("/root/workspace/projects/trade-pulse")
ITERATIONS = ROOT / "pir/2026-11-24-001-java-to-python/iterations"
JAVA_BASELINE = ITERATIONS / "018/evidence/java-baseline"
RUNS = JAVA_BASELINE / "runs"
HARNESS = ITERATIONS / "009/evidence/run_ingest_suite.py"
VENV_PY = ROOT / "runtime/python/.venv/bin/python"

ROLE = "pir18_test"
BASE_DB = "pir18_base"
CLONE_DBS = {"clone-a": "pir18_clone_a", "clone-b": "pir18_clone_b"}
EMAIL_A = "pir18-a@baseline.test"
EMAIL_B = "pir18-b@baseline.test"
EMAIL_C = "pir18-c@baseline.test"
EMAIL_UNKNOWN = "pir18-nobody@baseline.test"
FLYWAY_VERSIONS = 28

ISO_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$"
)


def load_suite(evidence_root: Path):
    """Import the round 9 harness with PIR_EVIDENCE_ROOT pointed at evidence_root."""
    spec = importlib.util.spec_from_file_location("pir18_ingest_suite", HARNESS)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {"PIR_EVIDENCE_ROOT": str(evidence_root)}):
        spec.loader.exec_module(module)
    return module


def iso(epoch_seconds: int) -> str:
    return datetime.fromtimestamp(epoch_seconds, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


class Redactor:
    """Replaces exact secret occurrences with fixed aliases; used for every
    persisted artifact and log line. Deterministic HS256 access tokens can be
    byte-identical across steps issued within the same second; a repeated
    value keeps its first alias and later aliases are recorded as
    equivalences instead of failing."""

    def __init__(self) -> None:
        self.pairs: list[tuple[str, str]] = []
        self.historical: list[tuple[str, str]] = []
        self.alias_equivalences: dict[str, str] = {}

    def register(self, alias: str, value: str | None) -> None:
        if not value or len(value) < 6:
            return
        # A repeated value (e.g. deterministic access tokens issued within
        # the same second) keeps its first alias as an equivalence. The same
        # alias re-registered with a new value (the second clone replays the
        # scenario with fresh tokens) replaces the active pair; the old value
        # stays in the historical replacement list so sanitation still
        # redacts it.
        for index, (existing, known_alias) in enumerate(self.pairs):
            if known_alias == alias:
                if existing == value:
                    return
                self.historical.append((existing, alias))
                self.pairs[index] = (value, alias)
                return
        for existing, known_alias in self.pairs:
            if existing == value:
                self.alias_equivalences[alias] = known_alias
                return
        self.pairs.append((value, alias))

    def canonical(self, alias: str) -> str:
        seen: set[str] = set()
        current = alias
        while current in self.alias_equivalences and current not in seen:
            seen.add(current)
            current = self.alias_equivalences[current]
        return current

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
            for value, alias in self.redactor.pairs:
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
    """Replace every registered secret in all files under run_dir; returns a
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


def dump_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def previous_run_dir(current: Path) -> Path | None:
    candidates = []
    for path in RUNS.glob("run-*"):
        if path == current or not path.is_dir():
            continue
        if (path / "results.json").is_file():
            candidates.append(path)
    return max(candidates) if candidates else None


def table_counts(dsn: str, suite: Any) -> dict[str, int]:
    rows = suite.query(
        dsn, "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
    )
    return {
        name: int(suite.query(dsn, f'SELECT count(*) FROM "{name}"')[0][0])
        for (name,) in rows
    }
