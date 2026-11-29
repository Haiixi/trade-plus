"""Validate the per-mapping evidence index files (read-only).

Usage (from the repository root):
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/check_evidence_index.py \
        [FILE ...]

Without FILE arguments both index files (end state and start snapshot) are
validated. All errors are collected and reported in one pass; any error exits 1.

Checks:
  - total set: exactly 100 rows; summary counters agree with the rows;
    per-group counters agree
  - duplicates: no duplicate (method, path); no duplicate evidence ids inside
    a row
  - dangling references: source file exists and the recorded line really is
    the mapping annotation for that method/path (via the collector's
    parse_controller); the handler name exists in the file; every evidence
    record/script path exists (prefix decides batch-relative vs repo-relative);
    every java_tests entry resolves to an existing test file that contains the
    method and references the mapping path (literal fragment) or the handler
    name - the match basis is recorded; every evidence register id resolves
  - claimed-but-missing evidence: every measured row has at least one
    verifiable replay-class justification; anything relying on the round 18
    java-baseline requires latest.json exit_code==0, a PASS mapping entry and
    both clones in replayed_on; partial/pending rows need a non-empty missing
  - independent Java rescan with the same parse function; key set equality
  - protocols and event_channels sections exist with the required keys
  - python registration split (31 registered / 69 backlog) agrees with
    backlog.json and the actual OpenAPI of the public API app
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[6]
BATCH = REPO / "pir/2026-11-24-001-java-to-python"
INDEX_DIR = BATCH / "iterations/018/evidence/index"
SRC_ROOT = REPO / "tradepulse-bootstrap/src/main/java/com/tradepulse"
SRC_ALL = REPO / "tradepulse-bootstrap/src/main"
TEST_ROOT = REPO / "tradepulse-bootstrap/src/test/java"

INVENTORY_SHA256 = "09c6c5db3f633b06f1363ef9813e0b3877c867dda8fe5fd2a9dfca8d952f89e4"
EXPECTED_TOTAL = 100
EXPECTED_CONTROLLERS = 19
EXPECTED_API_V1 = 96
EXPECTED_INTERNAL_V1 = 4
EXPECTED_REGISTERED = 31
EXPECTED_BACKLOG = 69

JAVA_BASELINE_DIR = BATCH / "iterations/018/evidence/java-baseline"
JAVA_BASELINE_LATEST = JAVA_BASELINE_DIR / "latest.json"
JAVA_BASELINE_EVIDENCE_ID = "ev-018-java-baseline"

DEFAULT_FILES = [
    INDEX_DIR / "evidence-index.json",
    INDEX_DIR / "evidence-index.start.json",
]

REPLAY_KINDS = {"replay-java", "replay-dual"}
PARTIAL_EVIDENCE_KINDS = {"probe-java", "test-run", "sql-sample", "python-unit"}
REGISTER_KINDS = REPLAY_KINDS | PARTIAL_EVIDENCE_KINDS | {"review-note", "static-inventory"}

STATUS_NAME = {
    400: "BAD_REQUEST", 401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND",
    409: "CONFLICT", 415: "UNSUPPORTED_MEDIA_TYPE", 502: "BAD_GATEWAY",
    503: "SERVICE_UNAVAILABLE", 200: "OK",
}
# Helper-call forms: the statement carries the trigger token and (for upstream())
# the HttpStatus literal, while the ErrorCode is fixed by the helper itself.
HELPER_CALLS = {
    "validation(": ("VALIDATION_ERROR", 400),
    "invalidJson(": ("VALIDATION_ERROR", 400),
    "unauthorized(": ("UNAUTHORIZED", 401),
    "upstream(": ("UPSTREAM_ERROR", None),  # status literal must appear in the statement
}
STATEMENT_STARTS = (
    "new ApiException(",
    "new ResponseStatusException(",
) + tuple(HELPER_CALLS)
SPRING_DEFAULT_CODE = "SPRING_DEFAULT"
EFFECT_MARKERS = (
    "save(", "saveAll(", "saveAndFlush(", "delete(", "deleteBy", "publishAfterCommit",
    "publish(", "publishCreated", "publishOrderCreated", "pg_notify", "batchUpdate",
    ".setName(", ".setStatus(", ".setUpdatedAt(", ".setPasswordHash(",
    ".setTokenVersion(", ".setRevokedAt(", ".setFinishedAt(",
    ".setMaxOrderValue(", ".setMaxOrdersPerMinute(", "INSERT INTO", "insert into",
    "reapStaleRunning", "jdbcTemplate", "setFusionPolicy(", ".setLastVerifiedAt(",
    "processAsync(",
)

MAPPING_ANNOTATION = re.compile(r"@(Get|Post|Put|Patch|Delete)Mapping\b\s*(\(([^)]*)\))?")
METHOD_SIGNATURE = re.compile(
    r"\n\s+public\s+(?:static\s+)?([\w.<>\[\], ?]+?)\s+(\w+)\s*\(([^)]*)\)"
)
PY_TESTS_ROOT = REPO / "runtime/python/tests"

errors: list[str] = []


def err(context: str, message: str) -> None:
    errors.append(f"[{context}] {message}")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_collector():
    inventory = BATCH / "evidence/api-contract-inventory.json"
    actual = sha256_file(inventory)
    if actual != INVENTORY_SHA256:
        err("collector", f"inventory sha256 mismatch: {actual}")
    script = BATCH / "evidence/collect_api_contract.py"
    spec = importlib.util.spec_from_file_location("pir_collect_api_contract_check", script)
    if spec is None or spec.loader is None:
        err("collector", f"cannot load {script}")
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resolve_path(rel: str) -> Path:
    if rel.startswith(("evidence/", "iterations/")):
        return BATCH / rel
    return REPO / rel


def segment_match(a: str, b: str) -> bool:
    """True when literal segment list `a` matches path segment list `b`."""
    sa = [s for s in a.split("/") if s]
    sb = [s for s in b.split("/") if s]
    if len(sa) > len(sb):
        return False
    for i, part in enumerate(sa):
        if part == sb[i] or sb[i].startswith("{"):
            continue
        return False
    return True


def java_source_digest() -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in SRC_ALL.rglob("*") if p.is_file()):
        digest.update(path.relative_to(REPO).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def rescan_keys(collector_module: Any) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    controllers = sorted(SRC_ROOT.rglob("*Controller.java"))
    if len(controllers) != EXPECTED_CONTROLLERS:
        err("rescan", f"controller count {len(controllers)} != {EXPECTED_CONTROLLERS}")
    for path in controllers:
        for endpoint in collector_module.parse_controller(path):
            keys.add((str(endpoint["method"]), str(endpoint["path"])))
    if len(keys) != EXPECTED_TOTAL:
        err("rescan", f"rescanned unique mappings {len(keys)} != {EXPECTED_TOTAL}")
    api = sum(1 for _, p in keys if p.startswith("/api/v1/"))
    internal = sum(1 for _, p in keys if p.startswith("/internal/v1/"))
    if api != EXPECTED_API_V1 or internal != EXPECTED_INTERNAL_V1:
        err("rescan", f"prefix counts api_v1={api} internal={internal}")
    return keys


def validate_register(index: dict[str, Any], context: str) -> dict[str, dict[str, Any]]:
    register = index.get("evidence_register")
    if not isinstance(register, list) or not register:
        err(context, "evidence_register missing or empty")
        return {}
    by_id: dict[str, dict[str, Any]] = {}
    baseline_dynamic: list[str] = []
    if JAVA_BASELINE_LATEST.exists():
        try:
            latest = json.loads(JAVA_BASELINE_LATEST.read_text(encoding="utf-8"))
            if int(latest.get("exit_code", 1)) == 0:
                results_rel = str(latest.get("results", ""))
                if results_rel:
                    baseline_dynamic = [
                        "iterations/018/evidence/java-baseline/latest.json",
                        f"iterations/018/evidence/java-baseline/{results_rel}",
                    ]
        except (json.JSONDecodeError, OSError) as exc:
            err(context, f"java-baseline latest.json unreadable: {exc}")
    for entry in register:
        eid = str(entry.get("id", ""))
        if not eid:
            err(context, "register entry without id")
            continue
        if eid in by_id:
            err(context, f"duplicate evidence id {eid}")
            continue
        by_id[eid] = entry
        kind = str(entry.get("kind", ""))
        if kind not in REGISTER_KINDS:
            err(context, f"{eid}: unknown kind {kind!r}")
        replayable = bool(entry.get("replayable"))
        if replayable and kind not in REPLAY_KINDS:
            err(context, f"{eid}: replayable=true requires kind replay-*")
        if kind in REPLAY_KINDS and not replayable:
            err(context, f"{eid}: kind replay-* must be replayable")
        if kind in REPLAY_KINDS and not entry.get("record") and eid != JAVA_BASELINE_EVIDENCE_ID:
            err(context, f"{eid}: kind replay-* requires non-empty record")
        iteration = str(entry.get("iteration", ""))
        if not iteration.isdigit():
            err(context, f"{eid}: iteration must be numeric")
        for cover in entry.get("covers", []):
            cover = str(cover)
            if cover.startswith(("protocol:", "event:")):
                continue
            parts = cover.split(" ", 1)
            if len(parts) != 2 or not cover.isupper() == False:  # placeholder, real check below
                pass
            if re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE) /\S+", cover) is None:
                err(context, f"{eid}: cover {cover!r} is neither protocol:/event: nor a METHOD /path literal")
        # Path existence. ev-018-java-baseline resolves dynamically through the
        # stable latest.json pointer; its record must be exactly that pointer.
        if eid == JAVA_BASELINE_EVIDENCE_ID:
            expected_record = ["iterations/018/evidence/java-baseline/latest.json"]
            if list(entry.get("record", [])) != expected_record:
                err(
                    context,
                    f"{eid}: record must be the stable pointer {expected_record}, got {entry.get('record')}",
                )
            if baseline_dynamic:
                # latest.json exists with exit_code==0: the results file must exist.
                for rel in baseline_dynamic:
                    if not resolve_path(rel).exists():
                        err(context, f"{eid}: pointer target missing: {rel}")
                script = str(entry.get("script") or "")
                if script and not resolve_path(script).exists():
                    err(context, f"{eid}: script missing: {script}")
            continue
        script = entry.get("script")
        if script and not resolve_path(str(script)).exists():
            err(context, f"{eid}: script missing: {script}")
        for rel in entry.get("record", []):
            if not resolve_path(str(rel)).exists():
                err(context, f"{eid}: record missing: {rel}")
    return by_id


def extract_handler(text: str, annotation: re.Match[str]) -> "re.Match[str] | None":
    tail = text[annotation.start(): annotation.start() + 2500]
    return METHOD_SIGNATURE.search(tail)


def validate_java_tests(
    key: str, entries: list[Any], handler: str, context: str
) -> None:
    seen: set[str] = set()
    for item in entries:
        if str(item) in seen:
            err(context, f"{key}: duplicate java_tests entry {item}")
            continue
        seen.add(str(item))
        parts = str(item).split("#")
        if len(parts) != 2:
            err(context, f"{key}: java_tests entry {item!r} must be Class#method")
            continue
        cls, meth = parts
        candidates = sorted(TEST_ROOT.rglob(f"{cls}.java"))
        if not candidates:
            err(context, f"{key}: java_tests file not found for {cls}")
            continue
        text = candidates[0].read_text(encoding="utf-8")
        if re.search(r"\b" + re.escape(meth) + r"\s*\(", text) is None:
            err(context, f"{key}: method {meth} not found in {cls}")
            continue
        literals = re.findall(r'"(/(?:api|internal)/v1/[^"]*)"', text)
        _, mpath = key.split(" ", 1)
        if any(segment_match(lit, mpath) or segment_match(mpath, lit) for lit in literals):
            continue
        if re.search(r"\b" + re.escape(handler) + r"\b", text) is not None:
            continue
        err(
            context,
            f"{key}: java_tests {item} references neither the mapping path "
            f"(literal fragments: {literals[:4]}) nor handler name {handler}",
        )


def validate_python_tests(key: str, entries: list[Any], context: str) -> None:
    for item in entries:
        path = PY_TESTS_ROOT / str(item)
        if not path.exists():
            err(context, f"{key}: python_tests file missing: {item}")


def extract_statement(
    lines: list[str], ref_line: int
) -> "tuple[int, int, str] | None":
    """Return (start, end, text) of the throw/helper statement for ref_line.

    Scan upward at most 8 lines for a statement start, then extend down until
    parentheses and braces balance. The span must contain ref_line itself;
    otherwise a ref on a declaration/blank line would silently attach to a
    neighbouring statement.
    """
    start = None
    for i in range(ref_line, max(ref_line - 9, 0), -1):
        text = lines[i - 1]
        if any(tok in text for tok in STATEMENT_STARTS):
            start = i
            break
    if start is None:
        return None
    depth = 0
    seen_any = False
    end = start
    for i in range(start, min(len(lines), start + 30) + 1):
        text = lines[i - 1]
        depth += text.count("(") + text.count("{") - text.count(")") - text.count("}")
        seen_any = seen_any or bool(text.strip())
        end = i
        if seen_any and depth <= 0:
            break
    if not (start <= ref_line <= end):
        return None
    return start, end, "\n".join(lines[start - 1:end])


def validate_refs(key: str, row: dict[str, Any], context: str) -> None:
    """Every errors/effects ref must resolve to a real, matching statement."""
    file_cache: dict[str, list[str]] = {}

    def load(rel_path: str) -> "list[str] | None":
        if rel_path not in file_cache:
            source = REPO / rel_path
            file_cache[rel_path] = source.read_text(encoding="utf-8").splitlines() if source.exists() else None
        return file_cache[rel_path]

    checks: list[tuple[str, str, str, int]] = []  # (kind, ref, code, status)
    for item in row.get("errors", []):
        if not isinstance(item, dict) or not {"status", "code", "when", "ref"} <= set(item):
            err(context, f"{key}: errors entry must have status/code/when/ref")
            continue
        checks.append(("errors", str(item["ref"]), str(item["code"]), int(item["status"])))
    for item in row.get("effects", []):
        if not isinstance(item, dict) or not {"text", "ref"} <= set(item):
            err(context, f"{key}: effects entry must have text/ref")
            continue
        checks.append(("effects", str(item["ref"]), "", 0))
    for kind, ref, code, status in checks:
        if ":" not in ref:
            err(context, f"{key}: {kind} ref {ref!r} lacks a line number")
            continue
        path, _, line_text = ref.rpartition(":")
        if not line_text.isdigit():
            err(context, f"{key}: {kind} ref {ref!r} has a bad line number")
            continue
        lines = load(path)
        if lines is None:
            err(context, f"{key}: {kind} ref file missing: {path}")
            continue
        line = int(line_text)
        if not 1 <= line <= len(lines):
            err(context, f"{key}: {kind} ref {ref} out of range")
            continue
        if kind == "effects":
            lo, hi = max(1, line - 4), min(len(lines), line + 4)
            window = "\n".join(lines[lo - 1:hi])
            if any(marker in window for marker in EFFECT_MARKERS):
                continue
            err(context, f"{key}: effects ref {ref} window lacks a write/publish marker")
            continue
        # errors: statement-level match
        status_name = STATUS_NAME.get(status, "")
        if path.endswith("GlobalExceptionHandler.java") and 20 <= line <= 30 \
                and code == "VALIDATION_ERROR" and status == 400:
            continue  # MethodArgumentNotValidException -> 400 VALIDATION_ERROR body
        statement = extract_statement(lines, line)
        if statement is None:
            err(
                context,
                f"{key}: errors ref {ref} does not lie inside a throw/helper statement "
                "(no statement start within 8 lines above, or the located statement "
                "does not contain the reference line)",
            )
            continue
        statement_text = statement[2]
        if code == SPRING_DEFAULT_CODE:
            if "ResponseStatusException(" in statement_text and status_name in statement_text:
                continue
            err(
                context,
                f"{key}: errors ref {ref} statement lacks ResponseStatusException+{status_name}",
            )
            continue
        helper = next((form for form in HELPER_CALLS if form in statement_text), None)
        if helper is not None:
            helper_code, helper_status = HELPER_CALLS[helper]
            if helper_code == code and (
                helper_status is None and status_name in statement_text
                or helper_status is not None and helper_status == status
            ):
                continue
        if f"ErrorCode.{code}" in statement_text and (
            f"HttpStatus.{status_name}" in statement_text or code == status_name
        ):
            continue
        err(
            context,
            f"{key}: errors ref {ref} statement does not carry {code}+{status_name}",
        )


def load_baseline_justification() -> "tuple[set[tuple[str, str]], list[str]]":
    """(passing keys with two clones, problems) from the round 18 baseline."""
    passing: set[tuple[str, str]] = set()
    problems: list[str] = []
    if not JAVA_BASELINE_LATEST.exists():
        return passing, problems
    latest = json.loads(JAVA_BASELINE_LATEST.read_text(encoding="utf-8"))
    if int(latest.get("exit_code", 1)) != 0:
        problems.append(f"latest.json exit_code={latest.get('exit_code')}")
        return passing, problems
    results_rel = str(latest.get("results", ""))
    results_path = JAVA_BASELINE_DIR / results_rel if results_rel else None
    if results_path is None or not results_path.exists():
        problems.append("results.json missing")
        return passing, problems
    results = json.loads(results_path.read_text(encoding="utf-8"))
    clones = [str(c) for c in results.get("clones", [])]
    if len(clones) < 2:
        problems.append(f"clones={clones} need two")
    for item in results.get("mappings", []):
        key = (str(item.get("method")), str(item.get("path")))
        replayed = [str(c) for c in item.get("replayed_on", [])]
        if str(item.get("status")) == "PASS" and len(clones) >= 2 and all(c in replayed for c in clones):
            passing.add(key)
    return passing, problems


def validate_index(path: Path, collector_module: Any, rescan: set[tuple[str, str]]) -> None:
    context = path.name
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        err(context, f"invalid JSON: {exc}")
        return
    if str(index.get("schema")) != "pir18-evidence-index/1":
        err(context, f"schema {index.get('schema')!r} != pir18-evidence-index/1")
    mode = str(index.get("mode"))
    expected_mode = "start-as-of-17" if path.name.endswith(".start.json") else "end-state"
    if mode != expected_mode:
        err(context, f"mode {mode!r} != {expected_mode!r}")
    if str(index.get("inventory_sha256")) != INVENTORY_SHA256:
        err(context, "inventory_sha256 mismatch")
    if str(index.get("java_source_digest")) != java_source_digest():
        err(context, "java_source_digest mismatch")

    register_by_id = validate_register(index, context)
    baseline_keys, baseline_problems = load_baseline_justification()

    rows = index.get("mappings")
    if not isinstance(rows, list) or len(rows) != EXPECTED_TOTAL:
        err(context, f"mappings must list exactly {EXPECTED_TOTAL} rows, got {len(rows) if isinstance(rows, list) else type(rows)}")
        return

    seen_keys: set[tuple[str, str]] = set()
    status_count: dict[str, int] = {"measured": 0, "partial": 0, "pending": 0}
    group_count: dict[str, dict[str, int]] = {}
    registered_rows: set[tuple[str, str]] = set()
    required_fields = [
        "method", "path", "key", "controller", "handler", "source", "group",
        "identity", "identity_note", "inputs", "expected", "readonly", "effects",
        "errors", "java_tests", "python_tests", "evidence", "status", "basis",
        "missing", "python_registered", "dual_verified",
    ]
    for row in rows:
        method = str(row.get("method"))
        mpath = str(row.get("path"))
        key = f"{method} {mpath}"
        if str(row.get("key")) != key:
            err(context, f"row key {row.get('key')!r} != '{key}'")
        if (method, mpath) in seen_keys:
            err(context, f"duplicate mapping row {key}")
            continue
        seen_keys.add((method, mpath))
        for field in required_fields:
            if field not in row:
                err(context, f"{key}: missing field {field}")
        status = str(row.get("status"))
        if status not in status_count:
            err(context, f"{key}: invalid status {status!r}")
            continue
        status_count[status] += 1
        group = str(row.get("group"))
        g = group_count.setdefault(group, {"measured": 0, "partial": 0, "pending": 0})
        g[status] += 1
        identity = str(row.get("identity"))
        if identity not in ("anonymous", "jwt", "hmac-ingest"):
            err(context, f"{key}: invalid identity {identity!r}")
        if row.get("python_registered") is True:
            registered_rows.add((method, mpath))

        evidence_ids = [str(e) for e in row.get("evidence", [])]
        if len(evidence_ids) != len(set(evidence_ids)):
            err(context, f"{key}: duplicate evidence ids in row")
        for eid in evidence_ids:
            if eid not in register_by_id:
                err(context, f"{key}: evidence id {eid} not resolvable in register")

        # source: file exists, line is the mapping annotation, handler exists
        source = str(row.get("source"))
        if ":" not in source:
            err(context, f"{key}: source {source!r} lacks a line number")
        else:
            rel, _, line_text = source.rpartition(":")
            source_path = REPO / rel
            line = int(line_text) if line_text.isdigit() else -1
            if not source_path.exists():
                err(context, f"{key}: source file missing: {rel}")
            else:
                text = source_path.read_text(encoding="utf-8")
                annotation = None
                for match in MAPPING_ANNOTATION.finditer(text):
                    if text.count("\n", 0, match.start()) + 1 == line:
                        annotation = match
                        break
                if annotation is None:
                    err(context, f"{key}: no mapping annotation at {source}")
                else:
                    verb = annotation.group(1).upper()
                    if verb != method:
                        err(context, f"{key}: annotation verb {verb} != row method {method}")
                handler_match = extract_handler(text, annotation) if annotation else None
                handler = str(row.get("handler"))
                if handler_match is None:
                    err(context, f"{key}: handler signature not found after annotation")
                elif handler_match.group(2) != handler:
                    err(
                        context,
                        f"{key}: handler in source is {handler_match.group(2)!r}, index says {handler!r}",
                    )
                if re.search(r"\b" + re.escape(handler) + r"\s*\(", text) is None and handler_match is None:
                    err(context, f"{key}: handler {handler} not present in source file")

        validate_java_tests(key, list(row.get("java_tests", [])), str(row.get("handler")), context)
        validate_python_tests(key, list(row.get("python_tests", [])), context)
        validate_refs(key, row, context)
        readonly = row.get("readonly") is True
        if readonly and row.get("effects"):
            err(context, f"{key}: readonly row must have empty effects")
        expected_text = str(row.get("expected", ""))
        readonly_words = ("只读", "无写副作用", "不落库")
        if not readonly and not row.get("effects") and not any(w in expected_text for w in readonly_words):
            err(
                context,
                f"{key}: row without effects must be readonly=true or state 只读/无写副作用/不落库 in expected",
            )
        if readonly and not any(w in expected_text for w in readonly_words):
            err(context, f"{key}: readonly row should state 只读/无写副作用/不落库 in expected")
        if "只读" in expected_text and not readonly:
            err(context, f"{key}: expected says 只读 but readonly flag is false")

        # status justifications
        if status == "measured":
            justifications: list[str] = []
            for eid in evidence_ids:
                entry = register_by_id.get(eid)
                if entry is None:
                    continue
                covers = [str(c) for c in entry.get("covers", [])]
                if eid == JAVA_BASELINE_EVIDENCE_ID:
                    if key in covers and (method, mpath) in baseline_keys:
                        justifications.append("java-baseline PASS with two clones")
                    continue
                if str(entry["kind"]) in REPLAY_KINDS and key in covers:
                    script_ok = bool(entry.get("script")) and resolve_path(str(entry["script"])).exists()
                    records_ok = bool(entry.get("record")) and all(
                        resolve_path(str(r)).exists() for r in entry.get("record", [])
                    )
                    if script_ok and records_ok:
                        justifications.append(f"replay evidence {eid}")
                    else:
                        err(context, f"{key}: replay evidence {eid} lacks script/record files on disk")
            if not justifications:
                err(
                    context,
                    f"{key}: measured without any verifiable replay justification "
                    f"(baseline state: {baseline_problems or 'latest.json absent'})",
                )
        else:
            if not str(row.get("missing") or "").strip():
                err(context, f"{key}: {status} row has empty missing")
            if not evidence_ids and not row.get("java_tests") and status == "partial":
                err(context, f"{key}: partial row has neither java_tests nor partial-class evidence ids")

    summary = index.get("summary", {})
    if int(summary.get("total", -1)) != len(rows):
        err(context, "summary.total disagrees with row count")
    if int(summary.get("controllers", -1)) != EXPECTED_CONTROLLERS:
        err(context, "summary.controllers drift")
    api_rows = sum(1 for m, p in seen_keys if p.startswith("/api/v1/"))
    internal_rows = len(seen_keys) - api_rows
    if int(summary.get("api_v1", -1)) != api_rows or int(summary.get("internal_v1", -1)) != internal_rows:
        err(context, "summary api_v1/internal_v1 disagree with rows")
    for status, count in status_count.items():
        if int(summary.get("status", {}).get(status, -1)) != count:
            err(context, f"summary.status.{status}={summary.get('status', {}).get(status)} != {count}")
    by_group = summary.get("by_group", {})
    if set(by_group) != set(group_count):
        err(context, "summary.by_group groups disagree with rows")
    for group, counts in group_count.items():
        reported = by_group.get(group, {})
        for status in ("measured", "partial", "pending"):
            if int(reported.get(status, -1)) != counts[status]:
                err(context, f"summary.by_group[{group}][{status}] disagrees with rows")
    reg = int(summary.get("python_registered", -1))
    backlog_n = int(summary.get("python_backlog", -1))
    if reg != EXPECTED_REGISTERED or backlog_n != EXPECTED_BACKLOG:
        err(context, f"summary registration split {reg}/{backlog_n} != {EXPECTED_REGISTERED}/{EXPECTED_BACKLOG}")
    if len(registered_rows) != reg:
        err(context, f"rows with python_registered=true count {len(registered_rows)} != summary {reg}")
    dual_rows = sum(1 for row in rows if row.get("dual_verified") is True)
    if int(summary.get("dual_verified", -1)) != dual_rows:
        err(context, "summary.dual_verified disagrees with rows")

    # key set equality with the independent rescan
    if seen_keys != rescan:
        err(context, "index key set differs from the independent Java rescan")

    # protocols section
    protocols = index.get("protocols")
    if not isinstance(protocols, dict):
        err(context, "protocols section missing")
    else:
        required = set(str(k) for k in protocols.get("required_keys", []))
        for section_name in ("items", "event_channels"):
            section = protocols.get(section_name)
            if not isinstance(section, list) or not section:
                err(context, f"protocols.{section_name} missing or empty")
                continue
            for item in section:
                for field in required:
                    if field not in item:
                        err(context, f"protocols.{section_name} entry {item.get('name')!r} lacks {field}")
                for eid in item.get("evidence", []):
                    if str(eid) not in register_by_id:
                        err(context, f"protocols.{section_name} {item.get('name')!r}: unknown evidence id {eid}")
                for jt in item.get("java_tests", []):
                    cls, _, meth = str(jt).partition("#")
                    candidates = sorted(TEST_ROOT.rglob(f"{cls}.java"))
                    if not candidates:
                        err(context, f"protocols.{section_name}: test file not found for {cls}")
                    elif meth and re.search(r"\b" + re.escape(meth) + r"\s*\(", candidates[0].read_text(encoding="utf-8")) is None:
                        err(context, f"protocols.{section_name}: method {meth} not in {cls}")


def validate_python_split(rescan: set[tuple[str, str]]) -> None:
    backlog_path = REPO / "runtime/python/tests/compat/backlog.json"
    backlog = {tuple(item) for item in json.loads(backlog_path.read_text(encoding="utf-8"))}
    if len(backlog) != EXPECTED_BACKLOG:
        err("python-split", f"backlog has {len(backlog)} entries != {EXPECTED_BACKLOG}")
    if not backlog <= rescan:
        err("python-split", "backlog contains keys outside the Java set")
    os.environ.setdefault("TRADEPULSE_ALLOW_DEV_DEFAULTS", "1")
    sys.path.insert(0, str(REPO / "runtime/python"))
    from tradepulse_runtime.public_api.config import Settings
    from tradepulse_runtime.public_api.main import create_app

    app = create_app(Settings(database_url=None, jwt_secret="index-check-secret-at-least-32-bytes!!"))
    operations = {
        (m.upper(), p)
        for p, methods in app.openapi()["paths"].items()
        for m in methods
    }
    implemented = {op for op in operations if op[1].startswith(("/api/v1/", "/internal/v1/"))}
    registered = rescan - backlog
    if registered != implemented:
        err("python-split", f"registered set differs from OpenAPI: only-index={sorted(registered - implemented)} only-openapi={sorted(implemented - registered)}")
    if len(registered) != EXPECTED_REGISTERED:
        err("python-split", f"registered {len(registered)} != {EXPECTED_REGISTERED}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", help="index JSON files to validate")
    args = parser.parse_args()
    targets = [Path(f) for f in args.files] if args.files else list(DEFAULT_FILES)

    collector_module = load_collector()
    if collector_module is None:
        print(f"{len(errors)} error(s)")
        return 1
    rescan = rescan_keys(collector_module)
    for path in targets:
        if not path.exists():
            err(path.name, f"file missing: {path}")
            continue
        validate_index(path, collector_module, rescan)
    validate_python_split(rescan)

    if errors:
        print(f"FAIL: {len(errors)} error(s)")
        for message in errors:
            print(f"  - {message}")
        return 1
    print(f"OK: {len(targets)} index file(s) validated (rescan={len(rescan)} mappings)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
