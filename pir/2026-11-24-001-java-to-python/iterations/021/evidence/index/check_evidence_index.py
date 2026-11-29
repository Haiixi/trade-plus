"""Validate the round 21 per-mapping evidence index files (read-only).

Usage (from the repository root):
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/021/evidence/index/check_evidence_index.py \
        [FILE ...]

Without FILE arguments both index files (end state as-of 21 and the start
snapshot as-of 20) are validated.  All errors are collected and reported in
one pass; any error exits 1.

The JUDGMENT code here is deliberately an independent re-implementation of the
builder's rules - it does NOT call the builder's support/status/gate/attribution
functions (only its mechanical Java-source extraction helpers are shared):

  * round 20 rules carried over: schema/digests, register structure,
    record_status, per-mapping (a)(b)(c) scenario locating, the mechanical
    script-request rule (b), the generalized pointer gate, nested record
    claims, real-sample cross-checks, statuses/counters re-derivation,
    independent Java rescan, python registration split;
  * round 21 fix 1: the recomputed pointer gate requires every backend kind
    declared in ``require_backend_kinds`` to have an instance; a missing kind,
    a phantom ``replayed_on`` instance, the java-only fallback of a dual
    entry, or an instance without a step/passed assertion voids the mapping
    gate (reason recorded, builder and checker must agree on the detail);
  * round 21 fix 2: every declared scenario must additionally anchor to the
    script scope that emitted its markers, and that scope must actually issue
    the declared METHOD /full/path.  Own implementation: marker -> literal
    chunk -> enclosing request-bearing def -> (method, path) pairs of the
    scope's statement-level evidence plus a bounded def-closure (module-load
    aliases resolved, arbitrary attributes never resolved) -> intersection
    over candidate scopes must contain the claimed mapping.  The support cell
    must carry the same anchors/requests/per-end marker lines as the builder
    wrote, and a scenario the tool cannot attribute flips the stored
    ``supported`` flag and is rejected.
"""

from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[5]
BATCH = REPO / "pir/2026-11-24-001-java-to-python"
SRC_ROOT = REPO / "tradepulse-bootstrap/src/main/java/com/tradepulse"
SRC_ALL = REPO / "tradepulse-bootstrap/src/main"
TEST_ROOT = REPO / "tradepulse-bootstrap/src/test/java"
PY_TESTS_ROOT = REPO / "runtime/python/tests"

INVENTORY_SHA256 = "09c6c5db3f633b06f1363ef9813e0b3877c867dda8fe5fd2a9dfca8d952f89e4"
EXPECTED_TOTAL = 100
EXPECTED_CONTROLLERS = 19
EXPECTED_API_V1 = 96
EXPECTED_INTERNAL_V1 = 4
# Interim expectations on the frozen as-of-20 inputs (see the index README:
# rebuild with 32/68 once the round 021 candles endpoint is registered).
EXPECTED_REGISTERED = 32
EXPECTED_BACKLOG = 68
END_AS_OF = 21
START_AS_OF = 20

ENGINE_POINTER_019 = "iterations/019/evidence/java-baseline/latest.json"
ENGINE_POINTER_020 = "iterations/020/evidence/java-baseline/latest.json"
MARKETDATA_POINTER_020 = "iterations/020/evidence/marketdata-read/latest.json"
ENGINE_BASELINE_ID_020 = "ev-020-java-baseline"
MARKETDATA_JAVA_ID = "ev-020-marketdata-read-java"
MARKETDATA_DUAL_ID = "ev-020-marketdata-read-dual"
CANDLES_POINTER_021 = "iterations/021/evidence/marketdata-candles/latest.json"
CANDLES_JAVA_ID_021 = "ev-021-marketdata-candles-java"
CANDLES_DUAL_ID_021 = "ev-021-marketdata-candles-dual"
POINTER_ENTRY_IDS = {ENGINE_BASELINE_ID_020, MARKETDATA_JAVA_ID, MARKETDATA_DUAL_ID,
                     CANDLES_JAVA_ID_021, CANDLES_DUAL_ID_021}
POINTER_ENTRY_POINTERS = {
    ENGINE_BASELINE_ID_020: ENGINE_POINTER_020,
    MARKETDATA_JAVA_ID: MARKETDATA_POINTER_020,
    MARKETDATA_DUAL_ID: MARKETDATA_POINTER_020,
    CANDLES_JAVA_ID_021: CANDLES_POINTER_021,
    CANDLES_DUAL_ID_021: CANDLES_POINTER_021,
}
DEAD_BASELINE_ID = "ev-018-java-baseline"
DEAD_BASELINE_IDS = {"ev-018-java-baseline", "ev-019-java-baseline"}
DEAD_BASELINE_POINTERS = {
    "ev-018-java-baseline": "iterations/018/evidence/java-baseline/latest.json",
    "ev-019-java-baseline": ENGINE_POINTER_019,
}
SUPERSEDED_ID = "ev-019-java-baseline"
SAMPLES_FILENAME = "samples.redacted.json"
BACKEND_KINDS = ("java", "python")
SUPERSEDED_SPLIT = 20

REPLAY_KINDS = {"replay-java", "replay-dual"}
PARTIAL_EVIDENCE_KINDS = {"probe-java", "test-run", "sql-sample", "python-unit"}
REGISTER_KINDS = REPLAY_KINDS | PARTIAL_EVIDENCE_KINDS | {"review-note", "static-inventory"}

STATUS_NAME = {
    400: "BAD_REQUEST", 401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND",
    409: "CONFLICT", 415: "UNSUPPORTED_MEDIA_TYPE", 502: "BAD_GATEWAY",
    503: "SERVICE_UNAVAILABLE", 200: "OK",
}
HELPER_CALLS = {
    "validation(": ("VALIDATION_ERROR", 400),
    "invalidJson(": ("VALIDATION_ERROR", 400),
    "unauthorized(": ("UNAUTHORIZED", 401),
    "upstream(": ("UPSTREAM_ERROR", None),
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

DEFAULT_FILES = [
    HERE / "evidence-index.json",
    HERE / "evidence-index.start.json",
]

errors: list[str] = []


def err(context: str, message: str) -> None:
    errors.append(f"[{context}] {message}")


def load_builder_module():
    """Import the builder ONLY for mechanical Java-source extraction helpers
    (resolve_response / scan_records / java_source_digest /
    localize_runtime_package).  All judgment paths below are local."""
    spec = importlib.util.spec_from_file_location("pir20_build_evidence_index", HERE / "build_evidence_index.py")
    if spec is None or spec.loader is None:
        err("checker", "cannot import build_evidence_index.py from the same directory")
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# independent recomputation: record_status (rule (a) + result files / pointer)
# ---------------------------------------------------------------------------

def resolve_path(rel: str) -> Path:
    if rel.startswith(("evidence/", "iterations/")):
        return BATCH / rel
    return REPO / rel


def script_usable(entry: dict[str, Any]) -> "tuple[bool, str]":
    script = entry.get("script")
    if not script or not str(script).strip():
        return False, "replay entry declares no script"
    path = resolve_path(str(script))
    if not path.exists():
        return False, f"script missing: {script}"
    if path.stat().st_size == 0:
        return False, f"script is an empty file: {script}"
    return True, ""


def effective_entry(entry: dict[str, Any], as_of: int) -> dict[str, Any]:
    """Snapshot-applicable form (own implementation): a demoted baseline with
    ``superseded_replay_form`` is evaluated pre-demotion in snapshots with
    ``as_of`` below ``demoted_in_iteration``."""
    form = entry.get("superseded_replay_form")
    if not isinstance(form, dict):
        return entry
    try:
        split = int(str(entry.get("demoted_in_iteration", SUPERSEDED_SPLIT)))
    except (KeyError, ValueError, TypeError):
        split = SUPERSEDED_SPLIT
    if as_of >= split:
        return entry
    merged = dict(entry)
    for field in ("kind", "replayable", "script", "record", "result_read"):
        if field in form:
            merged[field] = form[field]
    return merged


def recompute_record_status(entry: dict[str, Any], as_of: int) -> "tuple[str, str]":
    try:
        iteration = int(str(entry["iteration"]))
    except (KeyError, ValueError):
        iteration = None
    if iteration is not None and iteration > as_of:
        return "EXCLUDED", f"iteration {entry.get('iteration')} > as-of {as_of}"
    kind = str(entry.get("kind", ""))
    if kind not in REPLAY_KINDS:
        return "UNKNOWN", f"kind {kind!r} is not a replay class"
    rr = entry.get("result_read")
    if not isinstance(rr, dict):
        return "UNKNOWN", "replay entry without result_read"
    usable, why = script_usable(entry)
    if not usable:
        return "UNKNOWN", f"script unusable ({why})"
    if rr.get("mode") == "java-baseline":
        pointer_rel = str((entry.get("record") or [""])[0])
        pointer = resolve_path(pointer_rel)
        if not pointer.is_file():
            return "UNKNOWN", "pointer absent"
        try:
            latest = json.loads(pointer.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return "FAIL", "pointer unreadable"
        if int(latest.get("exit_code", 1)) != 0:
            return "FAIL", f"pointer exit_code={latest.get('exit_code')}"
        results_rel = str(latest.get("results", ""))
        reference_rel = str(latest.get("reference", "")) or "reference.json"
        if not results_rel or not (pointer.parent / results_rel).exists() \
                or not (pointer.parent / reference_rel).exists():
            return "FAIL", "pointer targets missing"
        return "PASS", "pointer exit_code==0, results and reference present"
    record = [str(r) for r in entry.get("record", [])]
    if not record:
        return "UNKNOWN", "empty record"
    missing = [r for r in record if not resolve_path(r).exists()]
    if missing:
        return "UNKNOWN", f"record files missing: {missing}"
    patterns = [str(p) for p in rr.get("results", [])]
    result_files: list[str] = []
    for p in patterns:
        matched = [r for r in record if fnmatch.fnmatch(r, p)]
        if not matched:
            return "UNKNOWN", f"result pattern {p!r} matches none of the record files"
        result_files.extend(matched)
    require_all = [str(m) for m in rr.get("require_all", [])]
    forbid_any = [str(m) for m in rr.get("forbid_any", [])]
    for rel in result_files:
        text = resolve_path(rel).read_text(encoding="utf-8", errors="replace")
        absent = [m for m in require_all if m not in text]
        if absent:
            return "FAIL", f"{rel}: missing required marker(s) {absent}"
        present = [m for m in forbid_any if m in text]
        if present:
            return "FAIL", f"{rel}: contains forbidden marker(s) {present}"
    return "PASS", "result files match the declaration"


# ---------------------------------------------------------------------------
# independent recomputation: the replay script must mechanically issue the
# declared METHOD /full/path (phase 2; own scanner, no builder judgment calls)
# ---------------------------------------------------------------------------

_LIT = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'')
_IMP = re.compile(r"^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)
_CONST_LINE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
    r"(\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*')\s*(?:#.*)?$", re.M)
_KEY = re.compile(r"^(GET|POST|PUT|PATCH|DELETE) (/\S+)$")
_SCOPE_LIMIT = 40


def load_script_scope(script_path: Path) -> "list[tuple[str, str]]":
    """Own scope walker: the script, then modules imported from the same
    directory, then ``*.py`` literals it loads dynamically — resolved against
    the file's own directory, its first three parents, the batch
    ``iterations/`` root and the batch root. Installed packages (tradepulse_runtime)
    are deliberately out of scope so router decorators cannot fake a request."""
    ordered: "list[tuple[str, str]]" = []
    seen: "set[str]" = set()
    pending = [str(script_path.resolve())]
    while pending:
        current = pending.pop(0)
        if current in seen:
            continue
        path_obj = Path(current)
        if not path_obj.is_file() or path_obj.stat().st_size == 0:
            continue
        seen.add(current)
        try:
            text = path_obj.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        ordered.append((current, text))
        if len(seen) >= _SCOPE_LIMIT:
            continue
        for module in _IMP.findall(text):
            neighbour = path_obj.parent / (module.split(".")[0] + ".py")
            if neighbour.is_file():
                pending.append(str(neighbour))
        for literal in _LIT.finditer(text):
            value = literal.group(0)[1:-1]
            if not value.endswith(".py"):
                continue
            bases = [path_obj.parent]
            if "/" in value and not value.startswith(("http", "/")):
                bases += list(path_obj.parents)[1:4]
                bases += [BATCH / "iterations", BATCH]
            for base in bases:
                candidate = base / value
                if candidate.is_file():
                    pending.append(str(candidate))
                    break
    return ordered


def api_constants(files: "list[tuple[str, str]]") -> "dict[str, set]":
    collected: "dict[str, set]" = {}
    for _name, text in files:
        for match in _CONST_LINE.finditer(text):
            label, raw = match.group(1), match.group(2)
            value = raw[1:-1]
            if not value.startswith("/") or value.startswith("//"):
                continue
            if "/api/v1/" not in value and "/internal/v1/" not in value:
                continue
            split = _KEY.match(value)
            if split:
                collected.setdefault(label, set()).add((split.group(1), split.group(2)))
            else:
                collected.setdefault(label, set()).add((None, value.split("?", 1)[0]))
    return collected


def find_path_hits(text: str, path: str, constants: "dict[str, set]") -> "list[tuple[int, str]]":
    hits: "list[tuple[int, str]]" = []
    for match in re.finditer(re.escape(path) + r"(?![A-Za-z0-9_./-])", text):
        start = match.start()
        before = text[start - 1] if start else ""
        if before and (before.isalnum() or before in "_./-") \
                and "://" not in text[max(0, start - 24):start]:
            continue
        hits.append((start, "path literal"))
    for label, entries in constants.items():
        if not any(entry_path == path for _m, entry_path in entries):
            continue
        for match in re.finditer(r"(?<![A-Za-z0-9_])(?:[A-Za-z_]\w*\.)?" + label
                                 + r"(?![A-Za-z0-9_])", text):
            hits.append((match.start(), f"constant {label}"))
    return hits


def _current_line(text: str, index: int) -> str:
    low = text.rfind("\n", 0, index) + 1
    high = text.find("\n", index)
    return text[low:len(text) if high < 0 else high]


def statement_bounds(text: str, index: int) -> "tuple[int, int]":
    """Own statement extraction: walk back over continuation lines (previous
    line ends with an opener/comma), forward until balance closes. Verb
    evidence may only come from inside these bounds."""
    line_start = text.rfind("\n", 0, index) + 1
    start = line_start
    for _ in range(8):
        segment = text[start:index]
        balanced = (segment.count("(") + segment.count("[") + segment.count("{")
                    - segment.count(")") - segment.count("]") - segment.count("}"))
        tail = text[:start].rstrip()
        continues = tail.endswith(("(", ",", "&", "+", "|", "=", "[", "{"))
        if start > 0 and balanced <= 0 and continues:
            previous = text.rfind("\n", 0, start - 1) + 1 if start > 1 else 0
            if previous >= start:
                break
            start = previous
        else:
            break
    end = line_start
    position = start
    while position < len(text):
        line_end = text.find("\n", position)
        line_end = len(text) if line_end < 0 else line_end
        segment = text[start:line_end]
        balanced = (segment.count("(") + segment.count("[") + segment.count("{")
                    - segment.count(")") - segment.count("]") - segment.count("}"))
        end = line_end
        if balanced <= 0 and line_end >= index:
            break
        position = line_end + 1
    return start, end


def _function_body(files: "list[tuple[str, str]]", function_name: str) -> "str | None":
    pattern = re.compile(r"^def\s+" + re.escape(function_name) + r"\s*\(", re.M)
    for _name, text in files:
        match = pattern.search(text)
        if match is None:
            continue
        head_start = text.rfind("\n", 0, match.start()) + 1
        head_end = text.find("\n", match.start())
        head_end = len(text) if head_end < 0 else head_end
        indent = len(text[head_start:head_end]) - len(text[head_start:head_end].lstrip())
        lines: "list[str]" = []
        cursor = head_end + 1
        while cursor < len(text) and len(lines) < 80:
            stop = text.find("\n", cursor)
            stop = len(text) if stop < 0 else stop
            line = text[cursor:stop]
            if line.strip() and (len(line) - len(line.lstrip())) <= indent:
                break
            lines.append(line)
            cursor = stop + 1
        return "\n".join(lines) if lines else None
    return None


def verb_link(files: "list[tuple[str, str]]", file_index: int, start: int,
              method: str, kind: str, constants: "dict[str, set]") -> "str | None":
    if kind.startswith("constant "):
        label = kind.split(" ", 1)[1]
        if any(entry_method == method for entry_method, _p in constants.get(label, set())):
            return f"combined '{method} {label}' mapping constant"
    text = files[file_index][1]
    statement_start, statement_end = statement_bounds(text, start)
    statement = text[statement_start:statement_end]
    if re.search(r"\.\s*" + method + r"\s*\(", statement, re.I):
        return f".{method.lower()}( within the occurrence statement"
    if re.search(r"['\"]" + method + r"['\"]", statement, re.I):
        return f"'{method}' literal in the occurrence statement"
    if re.search(r"(?:client|httpx|requests|session|self)\s*\.\s*" + method + r"\s*\(",
                 statement, re.I):
        return f"client .{method.lower()}( within the occurrence statement"
    callees: "list[str]" = []
    for match in re.finditer(r"([A-Za-z_][A-Za-z0-9_.]*)\s*\(", statement):
        name = match.group(1)
        if name.split(".")[-1] in ("if", "for", "while", "with", "print", "sorted",
                                   "set", "range", "open", "enumerate"):
            continue
        if name not in callees:
            callees.append(name)
        if len(callees) >= 6:
            break
    for callee in callees:
        bare = callee.split(".")[-1]
        if bare == method:
            continue
        body = _function_body(files, bare)
        if body is not None and (re.search(r"\.\s*" + method + r"\s*\(", body, re.I)
                                 or re.search(r"['\"]" + method + r"['\"]", body, re.I)):
            return f"helper {callee}() issues .{method.lower()}("
        if re.search(r"(?:^|_)" + method.lower() + r"(?:_|$)", bare, re.I):
            return f"helper {callee}() named after the {method} verb"
    return None


def recompute_script_request(entry: dict[str, Any], mapping_key: str) -> "tuple[bool, str]":
    usable, why = script_usable(entry)
    if not usable:
        return False, f"script unusable ({why})"
    split = _KEY.match(mapping_key)
    if split is None:
        return False, f"mapping key {mapping_key!r} is not METHOD /path"
    method, path = split.group(1), split.group(2)
    files = load_script_scope(resolve_path(str(entry["script"])))
    if not files:
        return False, "script scope empty"
    constants = api_constants(files)
    for index in range(len(files)):
        text = files[index][1]
        for start, kind in find_path_hits(text, path, constants):
            link = verb_link(files, index, start, method, kind, constants)
            if link is not None:
                return True, f"{method} {path} issued ({kind}; {link})"
    return False, f"script never requests {mapping_key}"


# ---------------------------------------------------------------------------
# independent recomputation: per-mapping (b)(c) scenario support
# ---------------------------------------------------------------------------

def scenario_files(entry: dict[str, Any], scenario: dict[str, Any]) -> "tuple[list[str], str | None]":
    record = [str(r) for r in entry.get("record", [])]
    patterns = [str(p) for p in scenario.get("in", [])]
    if not patterns:
        rr = entry.get("result_read") or {}
        patterns = [str(p) for p in rr.get("results", [])]
    matched: list[str] = []
    for p in patterns:
        hits = [r for r in record if fnmatch.fnmatch(r, p)]
        if not hits:
            return [], f"scope pattern {p!r} matches no record file"
        matched.extend(hits)
    return matched, None


def recompute_scenario(entry: dict[str, Any], scenario: dict[str, Any]) -> "tuple[bool, str, dict[str, list[str]]]":
    record_hits: "dict[str, list[str]]" = {}
    if not str(scenario.get("id", "")).strip():
        return False, "scenario without id", record_hits
    require_all = [str(m) for m in scenario.get("require_all", []) if str(m).strip()]
    if not require_all:
        return False, "no locatable markers", record_hits
    forbid_any = [str(m) for m in scenario.get("forbid_any", []) if str(m).strip()]
    files, problem = scenario_files(entry, scenario)
    if problem:
        return False, problem, record_hits
    for rel in files:
        path = resolve_path(rel)
        if not path.exists():
            return False, f"record file missing: {rel}", record_hits
        text = path.read_text(encoding="utf-8", errors="replace")
        absent = [m for m in require_all if m not in text]
        if absent:
            return False, f"{rel}: markers not located: {absent}", record_hits
        present = [m for m in forbid_any if m in text]
        if present:
            return False, f"{rel}: forbidden marker(s) {present}", record_hits
        for marker in require_all:
            scan_from = 0
            while True:
                at = text.find(marker, scan_from)
                if at < 0:
                    break
                record_hits.setdefault(marker, []).append(f"{rel}:{text.count(chr(10), 0, at) + 1}")
                scan_from = at + 1
    for marker in require_all:
        record_hits[marker] = sorted(set(record_hits.get(marker, [])),
                                     key=lambda hit: (hit.rsplit(":", 1)[0], int(hit.rsplit(":", 1)[1])))
    return True, "located", record_hits


# ---------------------------------------------------------------------------
# independent recomputation, round 21 fix 2: scenario attribution.  Own
# scanner (different decomposition from the builder's): marker text ->
# emit-able literal fragments -> enclosing requesting def -> the (METHOD,
# path) pairs that def's statement evidence plus a bounded def-walk issues ->
# intersection over candidates must contain the claimed mapping.
# ---------------------------------------------------------------------------

_FRAG = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'')
_INTERP = re.compile(r"\{[^{}]*\}")
_BLOCK_HEAD = re.compile(r"^([ \t]*)(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", re.M)
_AS = "import_alias"
_LOAD = re.compile(
    r"^\s*([A-Za-z_]\w*)\s*=\s*(?:[\w.]*\.)?"
    r"(?:module_from_spec|import_module|run_path|__import__)\s*\(", re.M)
_IMPORT_AS = re.compile(r"^\s*import\s+[.\w]+\s+as\s+([A-Za-z_]\w*)", re.M)
_VERBS = ("GET", "POST", "PUT", "PATCH", "DELETE")
_WALK_LIMIT = 60
_FRAG_MIN = 5
_HAS_LETTER = re.compile(r"[A-Za-z]")
_HAS_PUNCT = re.compile(r"[^A-Za-z0-9_]")
_WALK_CACHE: "dict[str, dict[str, Any]]" = {}
_WALK_ALIASES: "dict[str, int]" = {}  # of the script currently being judged


def _frag_table(text: str) -> "list[tuple[str, int]]":
    """Message-text fragments of single-line string literals: at least
    _FRAG_MIN chars, letter-bearing and carrying a non-word character (a bare
    payload token never anchors an emit site)."""
    frags: "list[tuple[str, int]]" = []
    for found in _FRAG.finditer(text):
        raw = found.group(0)[1:-1]
        origin = found.start() + 1
        pieces: "list[tuple[int, int]]" = []
        walk = 0
        for hole in _INTERP.finditer(raw):
            pieces.append((walk, hole.start()))
            walk = hole.end()
        pieces.append((walk, len(raw)))
        for left, right in pieces:
            piece = raw[left:right]
            if len(piece) >= _FRAG_MIN and _HAS_LETTER.search(piece) and _HAS_PUNCT.search(piece):
                frags.append((piece, origin + left))
    return frags


def _block_table(text: str) -> "list[tuple[int, int, str]]":
    """(start, end, name) per def block; the header's parameter list (possibly
    multi-line) is skipped by paren depth, the body ends at the dedent."""
    blocks: "list[tuple[int, int, str]]" = []
    for head in _BLOCK_HEAD.finditer(text):
        line_start = text.rfind("\n", 0, head.start()) + 1
        line_end = text.find("\n", head.start())
        line_end = len(text) if line_end < 0 else line_end
        head_line = text[line_start:line_end]
        indent = len(head_line) - len(head_line.lstrip())
        depth = 0
        colon = None
        cursor = head.end() - 1
        while cursor < len(text):
            ch = text[cursor]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == ":" and depth <= 0:
                colon = cursor
                break
            elif ch == "\n" and depth <= 0:
                break
            cursor += 1
        if colon is None:
            continue
        pos = text.find("\n", colon) + 1
        block_end = len(text)
        while pos < len(text):
            nl = text.find("\n", pos)
            nl = len(text) if nl < 0 else nl
            candidate = text[pos:nl]
            if candidate.strip() and (len(candidate) - len(candidate.lstrip())) <= indent:
                block_end = pos
                break
            pos = nl + 1
        blocks.append((head.start(), block_end, head.group(2)))
    return blocks


def _wrap(files: "list[tuple[str, str]]", file_index: int, at: int) -> "tuple[str, int, int, int, str]":
    text = files[file_index][1]
    inner: "tuple[int, int, str] | None" = None
    for start, end, name in _block_table(text):
        if start <= at < end and (inner is None or start > inner[0]):
            inner = (start, end, name)
    if inner is None:
        return ("module", file_index, 0, len(text), "")
    return ("def", file_index, inner[0], inner[1], inner[2])


def _key_of(scope: "tuple[str, int, int, int, str]") -> "tuple[str, int, int, int]":
    return (scope[0], scope[1], scope[2], scope[3])


def _label_of(files: "list[tuple[str, str]]", scope: "tuple[str, int, int, int, str]") -> str:
    _kind, file_index, start, _end, name = scope
    text = files[file_index][1]
    line = text.count("\n", 0, start) + 1
    shown = files[file_index][0]
    try:
        shown = Path(shown).resolve().relative_to(REPO).as_posix()
    except (ValueError, OSError):
        pass
    if scope[0] == "def":
        return f"{shown}:{line} def {name}"
    return f"{shown}:{line} module"


def _load_aliases(files: "list[tuple[str, str]]") -> "dict[str, int]":
    bound: "dict[str, int]" = {}
    for index, (_p, text) in enumerate(files):
        for found in _IMPORT_AS.finditer(text):
            bound.setdefault(found.group(1), index)
        for found in _LOAD.finditer(text):
            bound.setdefault(found.group(1), index)
    return bound


def _scope_callees(files: "list[tuple[str, str]]", scope: "tuple[str, int, int, int, str]") -> "list[tuple[str, str]]":
    _kind, file_index, start, end, _name = scope
    body = files[file_index][1][start:end]
    found: "list[tuple[str, str]]" = []
    for m in re.finditer(r"(?:([A-Za-z_]\w*)\.)?([A-Za-z_]\w*)\s*\(", body):
        alias, name = m.group(1) or "", m.group(2)
        if name in ("if", "for", "while", "with", "print", "sorted", "set",
                    "range", "open", "enumerate", "def", "lambda", "list",
                    "dict", "str", "int", "float", "bool", "tuple"):
            continue
        if alias and alias not in _WALK_ALIASES:
            continue
        entry = (alias, name)
        if entry not in found:
            found.append(entry)
    return found


def _find_def(files: "list[tuple[str, str]]", name: str,
              own: "tuple[str, int, int, int]", alias: str = ""
              ) -> "tuple[str, int, int, int, str] | None":
    if alias:
        binder = _WALK_ALIASES.get(alias)
        order = [i for i in range(len(files)) if i != binder]
    else:
        order = list(range(len(files)))
    pattern = re.compile(r"^[ \t]*(?:async\s+)?def\s+" + re.escape(name) + r"\s*\(", re.M)
    for file_index in order:
        hit = pattern.search(files[file_index][1])
        if hit is None:
            continue
        scope = _wrap(files, file_index, hit.start())
        if _key_of(scope) == own:
            return None
        return scope
    return None


def _path_pool(files: "list[tuple[str, str]]") -> "set[str]":
    pool: "set[str]" = set()
    for _p, text in files:
        for found in _FRAG.finditer(text):
            value = found.group(0)[1:-1]
            if value.startswith(("/api/v1/", "/internal/v1/")):
                pool.add(value.split("?", 1)[0])
            pair = _KEY.match(value)
            if pair:
                pool.add(pair.group(2))
    return pool


def _span_pairs(files: "list[tuple[str, str]]", scope: "tuple[str, int, int, int, str]",
                constants: "dict[str, set]", pool: "set[str]") -> "set[tuple[str, str]]":
    _kind, file_index, start, end, _name = scope
    text = files[file_index][1]
    pairs: "set[tuple[str, str]]" = set()
    for path in sorted(pool):
        for at, kind in find_path_hits(text, path, constants):
            if not (start <= at < end):
                continue
            for verb in _VERBS:
                if verb_link(files, file_index, at, verb, kind, constants) is not None:
                    pairs.add((verb, path))
                    break
    return pairs


def _closure_pairs(files: "list[tuple[str, str]]", scope: "tuple[str, int, int, int, str]",
                   constants: "dict[str, set]", pool: "set[str]") -> "set[tuple[str, str]]":
    own = _key_of(scope)
    seen = {own}
    pending = [scope]
    pairs: "set[tuple[str, str]]" = set()
    while pending and len(seen) <= _WALK_LIMIT:
        current = pending.pop()
        pairs |= _span_pairs(files, current, constants, pool)
        for alias, name in _scope_callees(files, current):
            target = _find_def(files, name, _key_of(current), alias)
            if target is None:
                continue
            target_key = _key_of(target)
            if target_key not in seen:
                seen.add(target_key)
                pending.append(target)
    return pairs


def _walk_state(entry: dict[str, Any]) -> "dict[str, Any]":
    script = str(entry.get("script") or "")
    state = _WALK_CACHE.get(script)
    if state is not None:
        _WALK_ALIASES.clear()
        _WALK_ALIASES.update(state["aliases"])
        return state
    files = load_script_scope(resolve_path(script))
    aliases = _load_aliases(files)
    _WALK_ALIASES.clear()
    _WALK_ALIASES.update(aliases)
    feeds: "dict[tuple[str, int, int, int], list]" = {}
    state = {"files": files,
             "constants": api_constants(files),
             "aliases": aliases,
             "pool": _path_pool(files),
             "frags": [_frag_table(text) for _p, text in files],
             "blocks": [_block_table(text) for _p, text in files],
             "pairs": {},
             "feeds": feeds}
    _WALK_CACHE[script] = state
    return state


def _candidates_for_marker(state: "dict[str, Any]", marker: str
                           ) -> "dict[tuple[str, int, int, int], tuple[tuple[str, int, int, int, str], set, str]]":
    files = state["files"]
    hits: "dict[tuple[str, int, int, int], tuple[tuple[str, int, int, int, str], set, str]]" = {}
    for file_index in range(len(files)):
        for fragment, at in state["frags"][file_index]:
            if fragment not in marker:
                continue
            scope = _wrap(files, file_index, at)
            key = _key_of(scope)
            if key in hits:
                continue
            pairs = state["pairs"].get(key)
            if pairs is None:
                pairs = _closure_pairs(files, scope, state["constants"], state["pool"])
                state["pairs"][key] = pairs
            if pairs:
                hits[key] = (scope, pairs, fragment)
    return hits


_SPECIFIC_CAP = 8  # occurrences across the scope files for a usable
                   # derivation literal (common words never feed)


def _scope_feed_table(state: "dict[str, Any]", scope: "tuple[str, int, int, int, str]"
                      ) -> "list[tuple[str, list[tuple[str, int, int, int, str]]]]":
    """Own cached (literal, feeding scopes) table per scope: specific
    literals of the scope's span (rare across the scope files) whose
    containing statements call an in-scope def with a non-empty request set.
    Fragment filtering happens per query in _feeds_of."""
    key = _key_of(scope)
    table = state["feeds"].get(key)
    if table is not None:
        return table
    files = state["files"]
    _kind, file_index, start, end, _name = scope
    span = files[file_index][1][start:end]
    table = []
    known: "set[str]" = set()
    nowhere = ("stmt", -1, -1, -1, "")
    for found in _FRAG.finditer(span):
        value = found.group(0)[1:-1]
        if value in known:
            continue
        known.add(value)
        # mirror of the builder: snake_case derivation keys allowed, bare
        # alphanumeric payload words never (require one char outside
        # [A-Za-z0-9]; underscore counts).
        if len(value) < _FRAG_MIN or not _HAS_LETTER.search(value) \
                or not re.search(r"[^A-Za-z0-9]", value):
            continue
        spots: "list[tuple[int, int]]" = []
        total = 0
        for file_i in range(len(files)):
            text = files[file_i][1]
            at = text.find(value)
            while at >= 0:
                total += 1
                if file_i == file_index:
                    spots.append((file_i, at))
                at = text.find(value, at + len(value))
        if not spots or total > _SPECIFIC_CAP:
            continue
        feed_scopes: "list[tuple[str, int, int, int, str]]" = []
        taken: "set[tuple[str, int, int, int]]" = set()

        def _record_feed(target: "tuple[str, int, int, int, str]") -> None:
            tkey = _key_of(target)
            if tkey in taken:
                return
            taken.add(tkey)
            pairs = state["pairs"].get(tkey)
            if pairs is None:
                pairs = _closure_pairs(files, target, state["constants"], state["pool"])
                state["pairs"][tkey] = pairs
            if pairs:
                feed_scopes.append(target)

        for file_i, at in spots:
            text = files[file_i][1]
            # mirror of the builder: the statement's own scope bounds what a
            # literal-derived summary can attest (round 15 parity tags in
            # main() derive from client_flow observations).
            _record_feed(_wrap(files, file_i, at))
            lo, hi = statement_bounds(text, at)
            stmt_scope = ("stmt", file_i, lo, hi, "")
            for alias, name in _scope_callees(files, stmt_scope):
                target = _find_def(files, name, nowhere, alias)
                if target is not None:
                    _record_feed(target)
        if feed_scopes:
            table.append((value, feed_scopes))
    state["feeds"][key] = table
    return table


def _feeds_of(state: "dict[str, Any]", scope: "tuple[str, int, int, int, str]",
              fragment: str) -> "list[tuple[str, int, int, int, str]]":
    """Own implementation of the derivation-feed narrowing: the scope's cached
    feed table minus every literal containing the queried fragment - the scope
    a summary line DERIVES from also bounds what the summary can attest."""
    feeds: "list[tuple[str, int, int, int, str]]" = []
    seen_scopes: "set[tuple[str, int, int, int]]" = set()
    for value, feed_scopes in _scope_feed_table(state, scope):
        if fragment in value:
            continue
        for target in feed_scopes:
            tkey = _key_of(target)
            if tkey not in seen_scopes:
                seen_scopes.add(tkey)
                feeds.append(target)
    return feeds


def attribute_scenario(entry: dict[str, Any], scenario: dict[str, Any],
                       mapping_key: str, record_hits: "dict[str, list[str]]"
                       ) -> "tuple[bool, str, dict[str, Any]]":
    """Own implementation of the round 21 attribution rule (no builder calls):
    every marker's candidate scopes plus their derivation feeds (for EVERY
    candidate and fragment — no positional condition) must attribute EXACTLY
    the claimed mapping; wide anchors or wrong single ones void the claim for
    every mapping.  Invariant under marker order and duplicates."""
    state = _walk_state(entry)
    markers = [str(m) for m in scenario.get("require_all", []) if str(m).strip()]
    sides = {"java": [], "python": [], "joint": []}
    for marker in markers:
        if re.search(r"\bjava\b", marker):
            sides["java"].append(marker)
        elif re.search(r"\bpython\b", marker):
            sides["python"].append(marker)
        else:
            sides["joint"].append(marker)
    evidence: dict[str, Any] = {"mapping": mapping_key, "scenario": str(scenario.get("id", "")),
                                "requests": [], "anchors": [], "markers": []}
    for marker in markers:
        evidence["markers"].append({
            "marker": marker,
            "side": "java" if marker in sides["java"] else
                    ("python" if marker in sides["python"] else "joint"),
            "hits": list(record_hits.get(marker, [])),
        })
    candidates: "dict[tuple[str, int, int, int], dict[str, Any]]" = {}
    for marker in dict.fromkeys(markers):
        for key, (scope, pairs, fragment) in _candidates_for_marker(state, marker).items():
            slot = candidates.get(key)
            if slot is None:
                candidates[key] = {"scope": scope, "requests": pairs, "fragments": [fragment]}
            elif fragment not in slot["fragments"]:
                slot["fragments"].append(fragment)
    for slot in list(candidates.values()):
        for fragment in sorted(slot["fragments"]):
            for feed in _feeds_of(state, slot["scope"], fragment):
                fkey = _key_of(feed)
                if fkey not in candidates:
                    candidates[fkey] = {"scope": feed,
                                        "requests": state["pairs"][fkey],
                                        "fragments": []}
    if not candidates:
        return False, (f"attribution check: scenario {scenario.get('id')!r} has no marker "
                       f"anchor in any request-bearing scope of the script"), evidence
    sets = [slot["requests"] for slot in candidates.values()]
    shared = set.intersection(*sets)
    evidence["requests"] = sorted(f"{verb} {path}" for verb, path in shared)
    evidence["anchors"] = sorted(
        f"{_label_of(state['files'], slot['scope'])} via {fragment!r}"
        for slot in candidates.values() for fragment in slot["fragments"])
    claimed = tuple(mapping_key.split(" ", 1))
    if shared == {claimed}:
        return True, "", evidence
    labels = "; ".join(sorted(
        f"{_label_of(state['files'], slot['scope'])}[{fragment or 'derivation feed'}]"
        for slot in candidates.values() for fragment in slot["fragments"] or ["derivation feed"]))
    if len(shared) > 1:
        reason = (f"attribution check: scenario {scenario.get('id')!r} anchors {labels} "
                  f"attribute {evidence['requests']} — ambiguous wide anchor, "
                  f"no single mapping attributable")
    else:
        reason = (f"attribution check: scenario {scenario.get('id')!r} anchors {labels} "
                  f"attribute only {evidence['requests']} — {mapping_key} not attributable")
    return False, reason, evidence


def recompute_support_state(entry: dict[str, Any], record_status: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for item in entry.get("mapping_support", []) or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("mapping", ""))
        scenarios = [s for s in item.get("scenarios", []) if isinstance(s, dict)]
        supported = record_status == "PASS" and bool(scenarios)
        failed: list[str] = []
        attributions: "dict[str, dict[str, Any]]" = {}
        requested, why = recompute_script_request(entry, key)
        if not requested:
            supported = False
            failed.append(f"script check: {why}")
        for scenario in scenarios:
            ok, why, record_hits = recompute_scenario(entry, scenario)
            if not ok:
                supported = False
                failed.append(f"{scenario.get('id')}: {why}")
                continue
            att_ok, att_why, att = attribute_scenario(entry, scenario, key, record_hits)
            if str(scenario.get("id", "")).strip():
                attributions[str(scenario.get("id"))] = att
            if not att_ok:
                supported = False
                failed.append(f"{scenario.get('id')}: {att_why}")
        dual = supported and bool(item.get("dual")) and str(entry.get("kind")) == "replay-dual"
        if dual and supported:
            # round 21 fix B (own wording, same verdicts as the builder): a
            # dual claim needs located markers on BOTH ends — textual side
            # classification (java / python / neither = joint); a joint
            # marker attests both ends by its own text.
            seen_sides: "set[str]" = set()
            for scenario in scenarios:
                for marker in [str(m) for m in scenario.get("require_all", []) if str(m).strip()]:
                    if re.search(r"\bjava\b", marker):
                        seen_sides.add("java")
                    elif re.search(r"\bpython\b", marker):
                        seen_sides.add("python")
                    else:
                        seen_sides.add("joint")
            has_java = bool(seen_sides & {"java", "joint"})
            has_python = bool(seen_sides & {"python", "joint"})
            if not (has_java and has_python):
                dual = False
                covered = ("java and python" if has_java and has_python
                           else ("java" if has_java else ("python" if has_python else "neither end")))
                failed.append(
                    f"dual coverage: the located markers cover only the {covered} side — dual true "
                    f"requires at least one java-side or joint marker and at least one "
                    f"python-side or joint marker")
        out[key] = {"supported": supported, "dual": dual, "failed": failed,
                    "scenarios": [str(s.get("id")) for s in scenarios] if supported and not failed else [],
                    "attributions": dict(sorted(attributions.items()))}
    return out


def client_chain_recompute(entry: dict[str, Any], as_of: int) -> "dict[str, Any] | None":
    """Own recomputation of the declared client consumption chain (round 21
    registration): the CLIENT pseudo-mapping's named steps must have PASS
    assertions per required backend instance in the entry's own stable-pointer
    results, and the results' own id-equality / detail-match / sql-unchanged
    conclusions must hold.  Deterministic output only - never a run directory
    name, never a token."""
    declaration = entry.get("client_chain") if isinstance(entry.get("client_chain"), dict) else None
    if declaration is None:
        return None
    rr = entry.get("result_read") if isinstance(entry.get("result_read"), dict) else {}
    kinds = [k for k in rr.get("require_backend_kinds", []) if k in BACKEND_KINDS] or ["java"]
    mapping = str(declaration.get("mapping", ""))
    steps = [str(s) for s in declaration.get("steps", [])]
    out: dict[str, Any] = {"mapping": mapping, "steps": steps,
                           "backends": {}, "sql_unchanged": {}, "ok": False, "reasons": []}
    if not mapping or not steps:
        out["reasons"].append("entry declares no client-chain mapping or steps")
        return out
    pointer_rel = str((entry.get("record") or [""])[0])
    pointer = resolve_path(pointer_rel)
    if as_of < 19:
        out["reasons"].append(f"as-of {as_of} ignores iterations/019")
        return out
    if not pointer.is_file():
        out["reasons"].append("pointer absent")
        return out
    try:
        latest = json.loads(pointer.read_text(encoding="utf-8"))
        results_rel = str(latest.get("results", ""))
        results_path = pointer.parent / results_rel if results_rel else None
    except (json.JSONDecodeError, OSError) as exc:
        out["reasons"].append(f"pointer unreadable: {exc}")
        return out
    if not results_rel or results_path is None or not results_path.exists():
        out["reasons"].append("results file missing")
        return out
    try:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        out["reasons"].append(f"results unreadable: {exc}")
        return out
    declared = results.get("backends")
    if isinstance(declared, dict) and declared:
        instances = {}
        for name, spec in declared.items():
            kind = str(spec.get("kind", "java")) if isinstance(spec, dict) else str(spec)
            instances[str(name)] = kind if kind in BACKEND_KINDS else "java"
    else:
        instances = {str(cl): "java" for cl in results.get("clones", [])}
    required = sorted(name for name, kind in instances.items() if kind in kinds)
    chain = results.get("client_chain") if isinstance(results.get("client_chain"), dict) else {}
    comparisons = chain.get("comparisons") if isinstance(chain.get("comparisons"), dict) else {}
    sql = chain.get("sql_unchanged") if isinstance(chain.get("sql_unchanged"), dict) else {}
    top_assertions = [a for a in results.get("assertions", []) if isinstance(a, dict)]
    if chain.get("ok") is not True:
        out["reasons"].append("results client_chain.ok is not true")
    prefix_map = {name + ":": name for name in required}
    for instance in required:
        steps_pass: dict[str, int] = {}
        for a in top_assertions:
            if str(a.get("clone")) != instance or str(a.get("mapping")) != mapping:
                continue
            if str(a.get("result", a.get("status", ""))).upper() not in PASS_WORDS:
                continue
            aid = str(a.get("id", ""))
            for prefix in prefix_map:
                if aid.startswith(prefix):
                    aid = aid[len(prefix):]
                    break
            step = aid.rsplit(".", 1)[0]
            steps_pass[step] = steps_pass.get(step, 0) + 1
        comparison = comparisons.get(instance) if isinstance(comparisons.get(instance), dict) else {}
        missing = [s for s in steps if steps_pass.get(s, 0) == 0]
        ids_equal = comparison.get("ids_equal") is True
        close_ok = comparison.get("close_matches_detail") is True
        as_of_ok = comparison.get("as_of_matches_detail") is True
        sql_ok = sql.get(instance) is True
        out["backends"][instance] = {"steps_pass": {s: steps_pass.get(s, 0) for s in steps},
                                     "ids_equal": ids_equal,
                                     "close_matches_detail": close_ok,
                                     "as_of_matches_detail": as_of_ok}
        out["sql_unchanged"][instance] = sql_ok
        if missing:
            out["reasons"].append(f"{instance}: named client-chain steps without PASS assertion: {missing}")
        if not ids_equal:
            out["reasons"].append(f"{instance}: results client_chain ids_equal is not true")
        if not close_ok:
            out["reasons"].append(f"{instance}: client candles close does not match detail")
        if not as_of_ok:
            out["reasons"].append(f"{instance}: client candles as_of does not match detail")
        if not sql_ok:
            out["reasons"].append(f"{instance}: results client_chain sql_unchanged is not true")
    out["ok"] = not out["reasons"]
    return out


# ---------------------------------------------------------------------------
# independent recomputation: generalized pointer gate
# ---------------------------------------------------------------------------

PASS_WORDS = {"PASS", "PASSED", "OK", "TRUE", "SUCCESS"}


def _instance_has_step_and_pass(item: dict[str, Any], instance: str,
                                top_assertions: "list[dict[str, Any]]", mapping_key: str,
                                prefixes: "set[str]") -> bool:
    own = [a for a in top_assertions
           if str(a.get("clone")) == instance and str(a.get("mapping")) == mapping_key]
    if own:
        passed = [a for a in own if str(a.get("result", a.get("status", ""))).upper() in PASS_WORDS]
        if not passed:
            return False
        step_ids = set()
        for a in passed:
            aid = str(a.get("id", ""))
            for prefix in prefixes:
                if aid.startswith(prefix):
                    aid = aid[len(prefix):]
                    break
            aid = aid.rsplit(".", 1)[0]
            if aid:
                step_ids.add(aid)
        return bool(step_ids)

    def _entries(container: Any) -> "list[Any] | None":
        if isinstance(container, dict):
            if instance in container:
                value = container[instance]
                if isinstance(value, int):
                    return [f"step{i}" for i in range(value)]
                return value if isinstance(value, list) else [value]
            return None
        if isinstance(container, list):
            picked = [e for e in container if isinstance(e, dict) and str(e.get("clone", "")) == instance]
            if picked or any(isinstance(e, dict) and "clone" in e for e in container):
                return picked
            return None
        return None

    steps = _entries(item.get("steps"))
    if not steps:
        return False
    assertions = _entries(item.get("assertions"))
    if not assertions:
        return False
    for a in assertions:
        if isinstance(a, dict):
            status = str(a.get("status", a.get("result", ""))).upper()
            flag = a.get("passed", a.get("ok"))
            if status in PASS_WORDS or flag is True or str(flag).upper() in PASS_WORDS:
                return True
        elif isinstance(a, str) and a.strip():
            return True
    return False


def recompute_pointer_gate(as_of: int, form: "dict[str, Any] | None" = None) -> "tuple[set[tuple[str, str]], list[str], dict[str, Any]]":
    form = form if isinstance(form, dict) else {}
    rr = form.get("result_read") if isinstance(form.get("result_read"), dict) else {}
    kinds = [k for k in rr.get("require_backend_kinds", []) if k in BACKEND_KINDS] or ["java"]
    pointer_rel = str((form.get("record") or [""])[0])
    passing: set[tuple[str, str]] = set()
    problems: list[str] = []
    detail: dict[str, Any] = {"pointer": pointer_rel, "present": False,
                              "require_backend_kinds": kinds}
    if as_of < 19:
        problems.append(f"as-of {as_of} ignores iterations/019")
        detail["reason"] = "excluded by snapshot cutoff"
        return passing, problems, detail
    pointer = resolve_path(pointer_rel)
    if not pointer.is_file():
        problems.append("latest.json missing")
        detail["reason"] = "pointer absent"
        return passing, problems, detail
    detail["present"] = True
    try:
        latest = json.loads(pointer.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        problems.append(f"latest.json unreadable: {exc}")
        return passing, problems, detail
    detail["pointer_exit_code"] = latest.get("exit_code")
    if int(latest.get("exit_code", 1)) != 0:
        problems.append(f"pointer exit_code={latest.get('exit_code')}")
        return passing, problems, detail
    results_rel = str(latest.get("results", ""))
    results_path = pointer.parent / results_rel if results_rel else None
    if results_path is None or not results_path.exists():
        problems.append("results file missing")
        return passing, problems, detail
    ref_rel = str(latest.get("reference", ""))
    ref_path = pointer.parent / ref_rel if ref_rel else pointer.parent / "reference.json"
    if not ref_path.exists():
        problems.append("reference file missing")
        return passing, problems, detail
    try:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        problems.append(f"results unreadable: {exc}")
        return passing, problems, detail
    detail["results_present"] = True
    detail["reference_present"] = True
    declared = results.get("backends")
    if isinstance(declared, dict) and declared:
        instances = {}
        for name, spec in declared.items():
            kind = str(spec.get("kind", "java")) if isinstance(spec, dict) else str(spec)
            instances[str(name)] = kind if kind in BACKEND_KINDS else "java"
    else:
        instances = {str(c): "java" for c in results.get("clones", [])}
    detail["backends"] = dict(sorted(instances.items()))
    # round 21 fix 1 (own wording, same verdicts as the builder): every
    # required kind must have an instance; no fallback to foreign names.
    absent_kinds = [k for k in kinds if not any(v == k for v in instances.values())]
    required = sorted(name for name, kind in instances.items()
                      if kind in kinds and not absent_kinds)
    detail["missing_backend_kinds"] = list(absent_kinds)
    detail["clones_ok"] = bool(required) and not absent_kinds and len(required) >= len(set(kinds))
    if absent_kinds:
        problems.append(
            f"required backend kinds {kinds} lack any instance in the results "
            f"(missing kinds: {absent_kinds}; instances present: {sorted(instances)}) — "
            f"round 21 fix 1: the entry cannot attest its declared backend coverage")
    elif not required:
        problems.append("no instance of a required backend kind exists for the gate")
    prefixes = {name + ":" for name in required}
    top_assertions = [a for a in results.get("assertions", []) if isinstance(a, dict)]
    mapping_gates: dict[str, bool] = {}
    for item in results.get("mappings", []):
        method, mpath = str(item.get("method")), str(item.get("path"))
        mapping_key = f"{method} {mpath}"
        replayed = {str(c) for c in item.get("replayed_on", [])}
        phantoms = sorted(replayed - set(instances))
        ok = bool(str(item.get("status")) == "PASS" and required and not absent_kinds
                  and set(required) <= replayed and not phantoms)
        causes: list[str] = []
        if str(item.get("status")) != "PASS":
            causes.append("results status is not PASS")
        if absent_kinds:
            causes.append(f"required kinds {absent_kinds} have no instance")
        if phantoms:
            causes.append(f"replayed_on lists unknown (phantom) instances {phantoms}")
        uncovered = sorted(set(required) - replayed)
        if uncovered:
            causes.append(f"replayed_on does not cover required instances {uncovered}")
        per_instance = []
        for instance in required:
            if not _instance_has_step_and_pass(item, instance, top_assertions, mapping_key, prefixes):
                per_instance.append(instance)
        if per_instance:
            ok = False
            causes.append(f"instances without step/passed assertion: {per_instance}")
        # round 21 registration (own implementation): named scenarios declared
        # on the entry must be locatable per required instance as PASS
        # assertion steps of THIS mapping, and the results must declare them.
        named = (form.get("named_scenarios") or {}).get(mapping_key) \
            if isinstance(form.get("named_scenarios"), dict) else None
        if named:
            declared = (results.get("declared_required_steps") or {}).get(mapping_key)
            if not isinstance(declared, list) or not declared:
                ok = False
                causes.append("results declare no required steps for the mapping")
            else:
                declared_set = {str(s) for s in declared}
                not_declared = sorted({str(s) for s in named} - declared_set)
                if not_declared:
                    ok = False
                    causes.append(f"named scenarios not in declared_required_steps: {not_declared}")
            for instance in required:
                pass_steps = set()
                prefix = instance + ":"
                for a in top_assertions:
                    if str(a.get("clone")) == instance and str(a.get("mapping")) == mapping_key \
                            and str(a.get("result", a.get("status", ""))).upper() in PASS_WORDS:
                        aid = str(a.get("id", ""))
                        if aid.startswith(prefix):
                            aid = aid[len(prefix):]
                        pass_steps.add(aid.rsplit(".", 1)[0])
                missing = sorted({str(s) for s in named} - pass_steps)
                if missing:
                    ok = False
                    causes.append(f"named scenarios without PASS step on {instance}: {missing}")
        mapping_gates[mapping_key] = ok
        if ok:
            passing.add((method, mpath))
        else:
            problems.append(f"{mapping_key}: gate failed"
                            + (f" ({'; '.join(causes)})" if causes else ""))
    detail["gate"] = dict(sorted(mapping_gates.items()))
    detail["passing"] = sorted(f"{m} {p}" for m, p in passing)
    return passing, problems, detail


# ---------------------------------------------------------------------------
# independent nested record claims + real-sample cross-check
# ---------------------------------------------------------------------------

def _balanced(text: str, start: int, open_ch: str, close_ch: str) -> "int | None":
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    return None


def _split_top(text: str) -> "list[str]":
    parts: list[str] = []
    depth = 0
    cur: list[str] = []
    for ch in text:
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _components_of(name: str, records: dict[str, dict[str, Any]]) -> "list[str] | None":
    simple = name.split("<")[0].split(".")[-1]
    entry = records.get(simple)
    return list(entry["components"]) if entry else None


def recompute_claim_problems(text: str, records: dict[str, dict[str, Any]]) -> "list[str]":
    problems: list[str] = []
    for open_ch, close_ch in (("{", "}"), ("(", ")")):
        for m in re.finditer(r"\b([A-Z][A-Za-z0-9_]*)\s*" + re.escape(open_ch), text):
            comps = _components_of(m.group(1), records)
            if comps is None:
                continue
            end = _balanced(text, m.end() - 1, open_ch, close_ch)
            if end is None:
                continue
            inner = text[m.end():end - 1]
            comp_set = set(comps)
            for tok in _split_top(inner):
                ident = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", tok)
                if ident and ident.group(1) not in comp_set:
                    which = "{…}" if open_ch == "{" else "(…)"
                    problems.append(f"claims {ident.group(1)!r} in {m.group(1)}{which} "
                                    f"but components are {comps}")
    return problems


def baseline_samples(gate_details: "dict[str, dict[str, Any]]") -> "dict[str, set[str]] | None":
    """Merge real-sample field names from every visible pointer entry's run
    (own implementation)."""

    def pointer_field_names(pointer_rel: str) -> "dict[str, set[str]]":
        pointer = resolve_path(pointer_rel)
        if not pointer.is_file():
            return {}
        try:
            latest = json.loads(pointer.read_text(encoding="utf-8"))
            results_rel = str(latest.get("results", ""))
            results_path = pointer.parent / results_rel
            if not results_rel or not results_path.exists():
                return {}
            samples_path = results_path.parent / SAMPLES_FILENAME
            if not samples_path.exists():
                return {}
            samples = json.loads(samples_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

        def walk(node: Any, acc: set[str]) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    acc.add(str(k))
                    walk(v, acc)
            elif isinstance(node, list):
                for item in node:
                    walk(item, acc)

        out: dict[str, set[str]] = {}
        for key, steps in (samples.get("mappings") or {}).items():
            acc: set[str] = set()
            walk(steps, acc)
            out[str(key)] = acc
        return out

    merged: "dict[str, set[str]]" = {}
    seen: "set[str]" = set()
    for detail in gate_details.values():
        pointer_rel = str(detail.get("pointer", ""))
        if not pointer_rel or pointer_rel in seen:
            continue
        seen.add(pointer_rel)
        for key, names in pointer_field_names(pointer_rel).items():
            merged.setdefault(key, set()).update(names)
    return merged or None


def recompute_sample_problems(key: str, text: str, records: dict[str, dict[str, Any]],
                              samples: "dict[str, set[str]] | None") -> "list[str]":
    if samples is None or key not in samples:
        return []
    field_names = samples[key]
    problems: list[str] = []
    for open_ch, close_ch in (("{", "}"), ("(", ")")):
        for m in re.finditer(r"\b([A-Z][A-Za-z0-9_]*)\s*" + re.escape(open_ch), text):
            comps = _components_of(m.group(1), records)
            if comps is None:
                continue
            end = _balanced(text, m.end() - 1, open_ch, close_ch)
            if end is None:
                continue
            inner = text[m.end():end - 1]
            for tok in _split_top(inner):
                ident = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", tok)
                if ident and ident.group(1) in set(comps) and ident.group(1) not in field_names:
                    problems.append(f"{m.group(1)}.{ident.group(1)} never appears in the "
                                    f"recorded real bodies of this mapping")
    return problems


# ---------------------------------------------------------------------------
# Java test request matching (local, unchanged from round 19)
# ---------------------------------------------------------------------------

REQUEST_CALL = re.compile(r"\b(get|post|put|patch|delete|options|head|multipart)\s*\(")
STRING_VAR = re.compile(r'(?:static\s+)?(?:final\s+)?String\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"((?:[^"\\]|\\.)*)"')
VERB_OF = {"multipart": "post"}


def first_arg(call_text: str) -> str:
    depth = 0
    end = None
    for i, ch in enumerate(call_text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    if end is None:
        return ""
    inner = call_text[1:end]
    depth = 0
    for i, ch in enumerate(inner):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            return inner[:i].strip()
    return inner.strip()


def split_top_plus(expr: str) -> "list[str]":
    parts, depth, cur = [], 0, []
    for ch in expr:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "+" and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def expr_segments(expr: str) -> "list[tuple[str, str]]":
    segs: list[tuple[str, str]] = []
    for seg in split_top_plus(expr):
        m = re.fullmatch(r'"((?:[^"\\]|\\.)*)"', seg)
        if m:
            literal = m.group(1).split("?", 1)[0]
            for part in [p for p in literal.split("/") if p]:
                segs.append(("lit", part))
        else:
            segs.append(("var", seg))
    return segs


def resolve_var_arg(arg: str, body: str, class_text: str) -> "str | None":
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", arg):
        return None
    for text in (body, class_text):
        for vm in STRING_VAR.finditer(text):
            if vm.group(1) == arg:
                return '"' + vm.group(2) + '"'
    return None


def request_calls(body: str, class_text: str = "") -> "list[tuple[str, str]]":
    calls = []
    for m in REQUEST_CALL.finditer(body):
        arg = first_arg(body[m.end() - 1:m.end() + 4000])
        verb = VERB_OF.get(m.group(1), m.group(1))
        if arg.startswith('"'):
            calls.append((verb, arg))
        else:
            resolved = resolve_var_arg(arg, body, class_text)
            if resolved is not None:
                calls.append((verb, resolved))
    return calls


def blocked_literals(mpath: str, all_paths: "list[str] | set[str]") -> dict[int, set[str]]:
    ms = [s for s in mpath.split("/") if s]
    blocked: dict[int, set[str]] = {}
    for q in all_paths:
        if q == mpath:
            continue
        qs = [s for s in q.split("/") if s]
        if len(qs) < len(ms):
            continue
        same_prefix = True
        for i in range(len(ms)):
            if ms[i].startswith("{"):
                break
            if qs[i] != ms[i]:
                same_prefix = False
                break
        if not same_prefix:
            continue
        for i in range(len(ms)):
            if ms[i].startswith("{") and not qs[i].startswith("{"):
                blocked.setdefault(i, set()).add(qs[i])
    return blocked


def match_request(verb: str, expr: str, http_method: str, mpath: str,
                  blocked: dict[int, set[str]]) -> bool:
    if verb != http_method.lower():
        return False
    ms = [s for s in mpath.split("/") if s]
    segs = expr_segments(expr)
    if len(segs) != len(ms):
        return False
    for i, ((kind, text), mseg) in enumerate(zip(segs, ms)):
        if mseg.startswith("{"):
            if kind == "lit" and text in blocked.get(i, set()):
                return False
            continue
        if kind != "lit" or text != mseg:
            return False
    return True


def java_methods(text: str) -> "dict[str, str]":
    out: dict[str, str] = {}
    for m in re.finditer(r"\b(?:void|String|MvcResult|[A-Z][\w.<>\[\], ?]*?)\s+(\w+)\s*\([^;{)]*\)\s*(?:throws\s+[\w.,\s]+)?\{", text):
        name = m.group(1)
        if name in ("if", "for", "while", "switch", "catch", "synchronized"):
            continue
        start = m.end() - 1
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    out.setdefault(name, text[start:i + 1])
                    break
    return out


def is_test_method(text: str, body_start: int) -> bool:
    head = text[:body_start].rstrip().splitlines()[-5:]
    return any("@Test" in line or "@ParameterizedTest" in line for line in head)


def method_body_offsets(text: str) -> "dict[str, int]":
    out: dict[str, int] = {}
    for m in re.finditer(r"\b(?:void|String|MvcResult|[A-Z][\w.<>\[\], ?]*?)\s+(\w+)\s*\([^;{)]*\)\s*(?:throws\s+[\w.,\s]+)?\{", text):
        name = m.group(1)
        if name in ("if", "for", "while", "switch", "catch", "synchronized"):
            continue
        out.setdefault(name, m.end() - 1)
    return out


# ---------------------------------------------------------------------------
# collector + register validation
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_collector(errors_list: "list[str]"):
    import hashlib
    inventory = BATCH / "evidence/api-contract-inventory.json"
    actual = hashlib.sha256(inventory.read_bytes()).hexdigest()
    if actual != INVENTORY_SHA256:
        errors_list.append(f"[collector] inventory sha256 mismatch: {actual}")
    script = BATCH / "evidence/collect_api_contract.py"
    spec = importlib.util.spec_from_file_location("pir_collect_api_contract_check", script)
    if spec is None or spec.loader is None:
        errors_list.append(f"[collector] cannot load {script}")
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def segment_match(a: str, b: str) -> bool:
    sa = [s for s in a.split("/") if s]
    sb = [s for s in b.split("/") if s]
    if len(sa) > len(sb):
        return False
    for i, part in enumerate(sa):
        if part == sb[i] or sb[i].startswith("{"):
            continue
        return False
    return True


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
    internal = len(keys) - api
    if api != EXPECTED_API_V1 or internal != EXPECTED_INTERNAL_V1:
        err("rescan", f"prefix counts api_v1={api} internal={internal}")
    return keys


# ---------------------------------------------------------------------------
# register validation (own structural checks + stored-value comparisons)
# ---------------------------------------------------------------------------

def validate_register(index: dict[str, Any], context: str, as_of: int,
                      gate_by_id: "dict[str, tuple[set, list[str], dict[str, Any]]]",
                      row_keys: set[str],
                      chain_states: "dict[str, dict[str, Any]] | None" = None
                      ) -> "dict[str, dict[str, Any]] | None":
    register = index.get("evidence_register")
    if not isinstance(register, list) or not register:
        err(context, "evidence_register missing or empty")
        return None
    by_id: dict[str, dict[str, Any]] = {}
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
        iteration = str(entry.get("iteration", ""))
        if not iteration.isdigit():
            err(context, f"{eid}: iteration must be numeric")
        for cover in entry.get("covers", []):
            cover = str(cover)
            if cover.startswith(("protocol:", "event:")):
                continue
            if re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE) /\S+", cover) is None:
                err(context, f"{eid}: cover {cover!r} is neither protocol:/event: nor a METHOD /path literal")
        if eid in POINTER_ENTRY_IDS:
            expected_pointer = POINTER_ENTRY_POINTERS.get(eid)
            if list(entry.get("record", [])) != [expected_pointer]:
                err(context, f"{eid}: record must be the stable pointer [{expected_pointer}], got {entry.get('record')}")
            rr = entry.get("result_read")
            if not isinstance(rr, dict) or rr.get("mode") != "java-baseline":
                err(context, f"{eid}: result_read must be {{mode: java-baseline}}")
            else:
                kinds = [str(k) for k in rr.get("require_backend_kinds", [])]
                if not kinds or any(k not in BACKEND_KINDS for k in kinds):
                    err(context, f"{eid}: require_backend_kinds must be a non-empty subset of {BACKEND_KINDS}, got {kinds}")
            if eid == MARKETDATA_DUAL_ID and kind != "replay-dual":
                err(context, f"{eid}: the dual marketdata entry must stay replay-dual, got {kind!r}")
            if eid == CANDLES_DUAL_ID_021 and kind != "replay-dual":
                err(context, f"{eid}: the dual candles entry must stay replay-dual, got {kind!r}")
            named = entry.get("named_scenarios")
            if named is not None:
                if not isinstance(named, dict) or not named:
                    err(context, f"{eid}: named_scenarios must be a non-empty mapping when declared")
                else:
                    for key, steps in named.items():
                        if re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE) /\S+", str(key)) is None:
                            err(context, f"{eid}: named_scenarios key {key!r} is not a METHOD /path literal")
                        if str(key) not in [str(c) for c in entry.get("covers", [])]:
                            err(context, f"{eid}: named_scenarios key {key!r} is not in covers")
                        if not isinstance(steps, list) or not steps \
                                or not all(isinstance(s, str) and s.strip() for s in steps):
                            err(context, f"{eid}: named_scenarios[{key!r}] must be a non-empty list of step ids")
            chain_decl = entry.get("client_chain")
            if chain_decl is not None:
                if not isinstance(chain_decl, dict):
                    err(context, f"{eid}: client_chain declaration must be an object")
                else:
                    if not str(chain_decl.get("mapping", "")).strip():
                        err(context, f"{eid}: client_chain declaration lacks the CLIENT mapping")
                    steps = chain_decl.get("steps")
                    if not isinstance(steps, list) or not steps \
                            or not all(isinstance(s, str) and s.strip() for s in steps):
                        err(context, f"{eid}: client_chain steps must be a non-empty list of step ids")
            script = str(entry.get("script") or "")
            usable, why = script_usable(entry)
            if script and not usable:
                err(context, f"{eid}: {why}")
        elif eid in DEAD_BASELINE_IDS:
            if kind in REPLAY_KINDS:
                err(context, f"{eid}: must stay demoted to a non-replay kind; got {kind!r}")
            expected_pointer = DEAD_BASELINE_POINTERS.get(eid)
            if list(entry.get("record", [])) != [expected_pointer]:
                err(context, f"{eid}: record must stay the frozen pointer [{expected_pointer}], got {entry.get('record')}")
            if entry.get("result_read"):
                err(context, f"{eid}: demoted entry must not declare result_read")
            if eid == SUPERSEDED_ID:
                form = entry.get("superseded_replay_form")
                if not isinstance(form, dict):
                    err(context, f"{eid}: must carry superseded_replay_form for the as-of-19 snapshots")
                else:
                    if str(form.get("kind")) != "replay-java" or not form.get("replayable"):
                        err(context, f"{eid}: superseded form must be replayable replay-java")
                    frr = form.get("result_read")
                    if not isinstance(frr, dict) or frr.get("mode") != "java-baseline":
                        err(context, f"{eid}: superseded form must declare the java-baseline pointer mode")
                    else:
                        fkinds = [str(k) for k in frr.get("require_backend_kinds", [])]
                        if not fkinds or any(k not in BACKEND_KINDS for k in fkinds):
                            err(context, f"{eid}: superseded form require_backend_kinds invalid: {fkinds}")
                    if list(form.get("record", [])) != [expected_pointer]:
                        err(context, f"{eid}: superseded form record must be the 019 pointer")
                    if not str(form.get("script") or "").strip():
                        err(context, f"{eid}: superseded form must carry the 019 script")
        else:
            usable, why = script_usable(entry)
            if kind in REPLAY_KINDS and not usable:
                err(context, f"{eid}: {why}")
            for rel in entry.get("record", []):
                if not resolve_path(str(rel)).exists():
                    err(context, f"{eid}: record missing: {rel}")
        # result_read structural validation for non-pointer replay entries
        if kind in REPLAY_KINDS and eid not in POINTER_ENTRY_IDS:
            rr = entry.get("result_read")
            if not isinstance(rr, dict):
                err(context, f"{eid}: replay entry without result_read declaration")
            else:
                record = [str(r) for r in entry.get("record", [])]
                patterns = [str(p) for p in rr.get("results", [])]
                if not patterns:
                    err(context, f"{eid}: result_read.results empty")
                for p in patterns:
                    if not any(fnmatch.fnmatch(r, p) for r in record):
                        err(context, f"{eid}: result pattern {p!r} matches none of the record files")
            # covers must be accounted for by mapping_support or excluded_mappings
            supported = {str(i.get("mapping")) for i in entry.get("mapping_support", []) if isinstance(i, dict)}
            excluded = {str(i.get("mapping")) for i in entry.get("excluded_mappings", []) if isinstance(i, dict)}
            for item in entry.get("mapping_support", []):
                if not isinstance(item, dict):
                    err(context, f"{eid}: mapping_support entries must be objects")
                    continue
                if str(item.get("mapping")) not in [str(c) for c in entry.get("covers", [])]:
                    err(context, f"{eid}: mapping_support {item.get('mapping')!r} not listed in covers")
                scenarios = [s for s in item.get("scenarios", []) if isinstance(s, dict)]
                if not scenarios:
                    err(context, f"{eid}: mapping_support {item.get('mapping')!r} declares no scenarios")
                for s in scenarios:
                    if not str(s.get("id", "")).strip():
                        err(context, f"{eid}: scenario without id for {item.get('mapping')!r}")
                    if not [str(m) for m in s.get("require_all", []) if str(m).strip()]:
                        err(context, f"{eid}: scenario {s.get('id')!r} declares no require_all markers")
                    for p in s.get("in", []):
                        if not any(fnmatch.fnmatch(r, str(p)) for r in record):
                            err(context, f"{eid}: scenario {s.get('id')!r} scope {p!r} matches no record file")
            for item in entry.get("excluded_mappings", []):
                if not isinstance(item, dict) or not str(item.get("reason", "")).strip():
                    err(context, f"{eid}: excluded_mappings entry needs a reason")
            for cover in entry.get("covers", []):
                cover = str(cover)
                if cover in row_keys and cover not in supported and cover not in excluded:
                    err(context, f"{eid}: covers {cover!r} has neither mapping_support nor excluded_mappings "
                                 "(covers alone cannot support a mapping)")
                if cover in supported and cover in excluded:
                    err(context, f"{eid}: covers {cover!r} is both supported and excluded")
        # recompute the stored record_status (own code, on the snapshot-
        # applicable form)
        effective = effective_entry(entry, as_of)
        status, detail = recompute_record_status(effective, as_of)
        stored = entry.get("record_status")
        if stored != status:
            err(context, f"{eid}: stored record_status {stored!r} != recomputed {status!r} ({detail})")
        # recompute the stored per-mapping support state (own code)
        if str(effective.get("kind")) in REPLAY_KINDS:
            state = recompute_support_state(effective, status)
            stored_state = entry.get("mapping_support_status")
            skip_support = not state and stored_state is None
            # pointer entries carry per-mapping gates, not scenario support
            expect_state = {}
            for key, value in sorted(state.items()):
                cell = {"supported": value["supported"], "dual": value["dual"]}
                if value.get("failed"):
                    cell["failed"] = list(value["failed"])
                if value["supported"]:
                    cell["scenarios"] = list(value["scenarios"])
                if value["attributions"]:
                    cell["attributions"] = value["attributions"]
                expect_state[key] = cell
            if not skip_support and stored_state != expect_state:
                diff = []
                for k in sorted(set(expect_state) | set(stored_state or {})):
                    if (stored_state or {}).get(k) != expect_state.get(k):
                        failed = state.get(k, {}).get("failed", [])
                        diff.append(f"{k}: stored {(stored_state or {}).get(k)} vs recomputed {expect_state.get(k)}"
                                    + (f" ({'; '.join(failed[:2])})" if failed else ""))
                err(context, f"{eid}: stored mapping_support_status mismatch — " + "; ".join(diff))
        if eid in POINTER_ENTRY_IDS:
            gate = gate_by_id.get(eid)
            if gate is None:
                err(context, f"{eid}: pointer entry without a recomputed gate")
            else:
                _gate_pass, _gate_problems, gate_detail = gate
                stored_gate = entry.get("pointer_gate")
                if gate_detail.get("present") and stored_gate != gate_detail:
                    err(context, f"{eid}: stored pointer_gate != recomputed gate detail")
                if as_of >= 19 and gate_detail.get("present") is False:
                    if stored not in ("UNKNOWN", "EXCLUDED", "FAIL"):
                        err(context, f"{eid}: pointer absent but stored record_status is {stored!r}")
                if entry.get("client_chain_state") is not None or (chain_states or {}).get(eid) is not None:
                    stored_chain = entry.get("client_chain_state")
                    recomputed_chain = (chain_states or {}).get(eid)
                    if stored_chain != recomputed_chain:
                        err(context, f"{eid}: stored client_chain_state != recomputed {recomputed_chain}")
    return by_id


# ---------------------------------------------------------------------------
# per-row validation
# ---------------------------------------------------------------------------

def extract_statement(lines: "list[str]", ref_line: int) -> "tuple[int, int, str] | None":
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
    file_cache: "dict[str, list[str] | None]" = {}

    def load(rel_path: str) -> "list[str] | None":
        if rel_path not in file_cache:
            source = REPO / rel_path
            file_cache[rel_path] = source.read_text(encoding="utf-8").splitlines() if source.exists() else None
        return file_cache[rel_path]

    checks: "list[tuple[str, str, str, int]]" = []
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
        status_name = STATUS_NAME.get(status, "")
        if path.endswith("GlobalExceptionHandler.java") and 20 <= line <= 30 \
                and code == "VALIDATION_ERROR" and status == 400:
            continue
        statement = extract_statement(lines, line)
        if statement is None:
            err(context, f"{key}: errors ref {ref} does not lie inside a throw/helper statement")
            continue
        statement_text = statement[2]
        if code == SPRING_DEFAULT_CODE:
            if "ResponseStatusException(" in statement_text and status_name in statement_text:
                continue
            err(context, f"{key}: errors ref {ref} statement lacks ResponseStatusException+{status_name}")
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
        err(context, f"{key}: errors ref {ref} statement does not carry {code}+{status_name}")


def validate_java_tests(key: str, entries: "list[Any]", method: str, mpath: str,
                        context: str, all_paths: set[str]) -> None:
    blocked = blocked_literals(mpath, all_paths)
    seen: set[str] = set()
    for item in entries:
        if not isinstance(item, dict):
            err(context, f"{key}: java_tests entry must be an object, got {type(item).__name__}")
            continue
        missing_keys = {"test", "kind", "request", "basis"} - set(item)
        if missing_keys:
            err(context, f"{key}: java_tests entry lacks {sorted(missing_keys)}")
            continue
        test = str(item["test"])
        kind = str(item["kind"])
        request = str(item["request"])
        basis = str(item["basis"])
        if test in seen:
            err(context, f"{key}: duplicate java_tests entry {test}")
            continue
        seen.add(test)
        if kind not in ("direct", "indirect"):
            err(context, f"{key}: java_tests {test}: kind must be direct|indirect, got {kind!r}")
        if request != f"{method} {mpath}":
            err(context, f"{key}: java_tests {test}: request {request!r} != mapping '{method} {mpath}'")
        if not basis.strip():
            err(context, f"{key}: java_tests {test}: empty basis")
        parts = test.split("#")
        if len(parts) != 2:
            err(context, f"{key}: java_tests entry {test!r} must be Class#method")
            continue
        cls, meth = parts
        candidates = sorted(TEST_ROOT.rglob(f"{cls}.java"))
        if not candidates:
            err(context, f"{key}: java_tests file not found for {cls}")
            continue
        text = candidates[0].read_text(encoding="utf-8")
        bodies = java_methods(text)
        if meth not in bodies:
            err(context, f"{key}: method {meth} not found in {cls}")
            continue
        body_start = method_body_offsets(text).get(meth)
        if body_start is None or not is_test_method(text, body_start):
            err(context, f"{key}: java_tests {test} is not an @Test method")
            continue
        body = bodies[meth]
        direct_hit = any(match_request(v, e, method, mpath, blocked) for v, e in request_calls(body, text))
        if kind == "direct":
            if not direct_hit:
                calls = request_calls(body, text)
                err(context, f"{key}: java_tests {test} marked direct but its method body issues no "
                             f"{method} {mpath} request (calls in body: {[c[0] + ' ' + c[1][:60] for c in calls][:4]})")
            continue
        m = re.search(r"helper\s+([A-Za-z_][A-Za-z0-9_]*)", basis)
        if m is None:
            err(context, f"{key}: java_tests {test} indirect basis must name the helper as 'helper <name>'")
            continue
        helper_name = m.group(1)
        if direct_hit:
            err(context, f"{key}: java_tests {test} marked indirect but its method body already issues the request directly")
        helpers = bodies
        if helper_name not in helpers:
            err(context, f"{key}: java_tests {test} cites helper {helper_name} but no such method exists in {cls}")
            continue
        helper_body = helpers[helper_name]
        if not any(match_request(v, e, method, mpath, blocked) for v, e in request_calls(helper_body, text)):
            err(context, f"{key}: java_tests {test} cites helper {helper_name} but that helper issues no {method} {mpath} request")
            continue
        reachable = False
        frontier = {meth}
        visited = {meth}
        for _ in range(3):
            nxt: set[str] = set()
            for current in frontier:
                for callee in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", helpers[current]):
                    if callee in helpers and callee not in visited:
                        nxt.add(callee)
                        visited.add(callee)
                        if callee == helper_name:
                            reachable = True
            if reachable:
                break
            frontier = nxt
            if not frontier:
                break
        if not reachable:
            err(context, f"{key}: java_tests {test} does not invoke helper {helper_name} (directly or within 3 hops)")


def derive_row_status(row: dict[str, Any], register_by_id: "dict[str, dict[str, Any]]",
                      gate_by_id: "dict[str, set[tuple[str, str]]]", as_of: int) -> "tuple[str, bool, list[str]]":
    """Independent status derivation under the 020 (a)(b)(c) rules."""
    method, mpath = str(row["method"]), str(row["path"])
    key = f"{method} {mpath}"
    measured_support: "list[str]" = []
    dual = False
    partial_support: "list[str]" = []
    for eid in [str(e) for e in row.get("evidence", [])]:
        entry = register_by_id.get(eid)
        if entry is None:
            continue
        effective = effective_entry(entry, as_of)
        status = str(entry.get("record_status"))
        kind = str(effective.get("kind", ""))
        covers = [str(c) for c in effective.get("covers", [])]
        if eid in gate_by_id:
            if status == "PASS" and (method, mpath) in gate_by_id[eid] and key in covers:
                measured_support.append(eid)
                if kind == "replay-dual":
                    dual = True
            continue
        if kind in REPLAY_KINDS:
            # re-derive strictly from the entry's declared scenarios and the
            # record files - never from the stored mapping_support_status
            recomputed = recompute_support_state(effective, status).get(key)
            if recomputed is not None:
                if recomputed["supported"]:
                    measured_support.append(eid)
                    if recomputed["dual"]:
                        dual = True
            continue
        if kind in PARTIAL_EVIDENCE_KINDS and key in covers:
            paths = [resolve_path(str(r)) for r in entry.get("record", [])]
            script = resolve_path(str(entry["script"])) if entry.get("script") else None
            if all(p.exists() for p in paths) and (script is None or script.exists()):
                partial_support.append(eid)
    has_tests = bool(row.get("java_tests"))
    if measured_support:
        status = "measured"
    elif has_tests or partial_support:
        status = "partial"
    else:
        status = "pending"
    return status, dual, measured_support


def validate_index(path: Path, collector_module: Any, rescan: "set[tuple[str, str]]",
                   builder, records: "dict[str, dict[str, Any]]", manual_notes: "dict[str, str]",
                   row_keys: set[str]) -> None:
    context = path.name
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        err(context, f"invalid JSON: {exc}")
        return
    if str(index.get("schema")) != "pir21-evidence-index/1":
        err(context, f"schema {index.get('schema')!r} != pir21-evidence-index/1")
    name = path.name
    expected_mode = "end-state" if name == "evidence-index.json" else "start-as-of-20"
    if str(index.get("mode")) != expected_mode:
        err(context, f"mode {index.get('mode')!r} != {expected_mode!r}")
    expected_as_of = END_AS_OF if expected_mode == "end-state" else START_AS_OF
    if int(index.get("as_of", -1)) != expected_as_of:
        err(context, f"as_of {index.get('as_of')!r} != {expected_as_of}")
    if str(index.get("inventory_sha256")) != INVENTORY_SHA256:
        err(context, "inventory_sha256 mismatch")
    if str(index.get("java_source_digest")) != builder.java_source_digest():
        err(context, "java_source_digest mismatch")
    runtime_expected, _app, _settings = builder.localize_runtime_package()
    stored_runtime = (index.get("runtime_package") or {}).get("tradepulse_runtime")
    if stored_runtime != runtime_expected:
        err(context, f"runtime_package.tradepulse_runtime {stored_runtime!r} != resolved {runtime_expected!r}")

    # per-entry pointer gates on the snapshot-applicable forms (own code)
    gate_by_id: "dict[str, set[tuple[str, str]]]" = {}
    gate_details: "dict[str, dict[str, Any]]" = {}
    gate_tuples: "dict[str, tuple[set, list[str], dict[str, Any]]]" = {}
    for entry in (index.get("evidence_register") or []):
        eid = str(entry.get("id", ""))
        effective = effective_entry(entry, expected_as_of)
        rr = effective.get("result_read")
        if str(effective.get("kind")) in REPLAY_KINDS and isinstance(rr, dict) \
                and rr.get("mode") == "java-baseline":
            if str(entry.get("record_status")) == "EXCLUDED":
                # snapshot cutoff: no 020 gate content in the start snapshot
                excluded_detail = {"pointer": str((effective.get("record") or [""])[0]),
                                   "present": False,
                                   "require_backend_kinds": [str(k) for k in rr.get("require_backend_kinds", [])],
                                   "reason": "excluded by snapshot cutoff"}
                gate_by_id[eid] = set()
                gate_details[eid] = excluded_detail
                gate_tuples[eid] = (set(), [f"iteration {entry.get('iteration')} > as-of {expected_as_of}"],
                                    excluded_detail)
                continue
            gate_pass_e, gate_problems_e, gate_detail_e = recompute_pointer_gate(expected_as_of, effective)
            gate_by_id[eid] = gate_pass_e
            gate_details[eid] = gate_detail_e
            gate_tuples[eid] = (gate_pass_e, gate_problems_e, gate_detail_e)
    chain_states = {}
    for entry in (index.get("evidence_register") or []):
        eid = str(entry.get("id", ""))
        effective = effective_entry(entry, expected_as_of)
        # snapshot cutoff mirrors the gate loop: an EXCLUDED entry carries no
        # chain content in the start snapshot
        if str(entry.get("record_status")) == "EXCLUDED":
            continue
        if str(effective.get("kind")) in REPLAY_KINDS \
                and isinstance(effective.get("result_read"), dict) \
                and effective["result_read"].get("mode") == "java-baseline" \
                and isinstance(effective.get("client_chain"), dict):
            chain_states[eid] = client_chain_recompute(effective, expected_as_of)
    register_by_id = validate_register(index, context, expected_as_of, gate_tuples, row_keys,
                                       chain_states)
    if register_by_id is None:
        return
    samples = baseline_samples(gate_details)

    rows = index.get("mappings")
    if not isinstance(rows, list) or len(rows) != EXPECTED_TOTAL:
        err(context, f"mappings must list exactly {EXPECTED_TOTAL} rows, got {len(rows) if isinstance(rows, list) else type(rows)}")
        return

    all_paths = {str(r.get("path")) for r in rows}
    seen_keys: "set[tuple[str, str]]" = set()
    status_count: dict[str, int] = {"measured": 0, "partial": 0, "pending": 0}
    group_count: "dict[str, dict[str, int]]" = {}
    registered_rows: "set[tuple[str, str]]" = set()
    dual_rows = 0
    required_fields = [
        "method", "path", "key", "controller", "handler", "source", "group",
        "identity", "identity_note", "inputs", "return_type", "response", "expected",
        "readonly", "effects", "errors", "java_tests", "python_tests", "evidence",
        "status", "basis", "missing", "python_registered", "dual_verified", "notes",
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

        # source: file exists, line is the mapping annotation, handler matches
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
                handler_match = None
                if annotation is not None:
                    tail = text[annotation.start(): annotation.start() + 2500]
                    handler_match = METHOD_SIGNATURE.search(tail)
                handler = str(row.get("handler"))
                if handler_match is None:
                    err(context, f"{key}: handler signature not found after annotation")
                elif handler_match.group(2) != handler:
                    err(context, f"{key}: handler in source is {handler_match.group(2)!r}, index says {handler!r}")
                if handler_match is not None and " ".join(handler_match.group(1).split()) != str(row.get("return_type")):
                    err(context, f"{key}: return_type {row.get('return_type')!r} != source {handler_match.group(1)!r}")

        validate_java_tests(key, list(row.get("java_tests", [])), method, mpath, context, all_paths)
        for item in row.get("python_tests", []):
            if not (PY_TESTS_ROOT / str(item)).exists():
                err(context, f"{key}: python_tests file missing: {item}")
        validate_refs(key, row, context)
        # response recomputation via the builder's mechanical extractor
        expected_response = builder.resolve_response(str(row.get("return_type", "")), records, key, manual_notes)
        stored_response = row.get("response")
        if stored_response != expected_response:
            err(context, f"{key}: response {stored_response!r} != recomputed from Java source {expected_response!r}")
        if stored_response is not None:
            shape = stored_response.get("shape")
            if shape in ("map", "object", "sse") and not str(stored_response.get("note", "")).strip():
                err(context, f"{key}: manual response shape {shape} requires a note")
        # nested record claims (own implementation) + real-sample cross-check
        for field in ("expected", "body_and_params"):
            text_source = str(row.get("expected", "")) if field == "expected" \
                else str((row.get("inputs") or {}).get("body_and_params", ""))
            for problem in recompute_claim_problems(text_source, records):
                err(context, f"{key}: {field} " + problem)
            for problem in recompute_sample_problems(key, text_source, records, samples):
                err(context, f"{key}: {field} " + problem)
        readonly = row.get("readonly") is True
        if readonly and row.get("effects"):
            err(context, f"{key}: readonly row must have empty effects")
        expected_text = str(row.get("expected", ""))
        readonly_words = ("只读", "无写副作用", "不落库")
        if not readonly and not row.get("effects") and not any(w in expected_text for w in readonly_words):
            err(context, f"{key}: row without effects must be readonly=true or state 只读/无写副作用/不落库 in expected")
        if readonly and not any(w in expected_text for w in readonly_words):
            err(context, f"{key}: readonly row should state 只读/无写副作用/不落库 in expected")
        if "只读" in expected_text and not readonly:
            err(context, f"{key}: expected says 只读 but readonly flag is false")

        # independent status derivation and comparison
        derived_status, derived_dual, measured_support = derive_row_status(
            row, register_by_id, gate_by_id, expected_as_of)
        if derived_status != status:
            err(context, f"{key}: stored status {status!r} != derived {derived_status!r} "
                         f"(measured support: {measured_support or 'none'})")
        if status == "measured" and not measured_support:
            err(context, f"{key}: measured without any PASS replay justification")
        stored_dual = row.get("dual_verified") is True
        if stored_dual != derived_dual:
            err(context, f"{key}: stored dual_verified={stored_dual} != derived {derived_dual} "
                         "(a dual claim needs a PASS replay-dual record with a dual scenario "
                         "declaration located for this mapping)")
        if stored_dual:
            dual_rows += 1
        if status == "measured" and not str(row.get("basis") or "").strip():
            err(context, f"{key}: measured row has empty basis")
        if status != "measured" and not str(row.get("missing") or "").strip():
            err(context, f"{key}: {status} row has empty missing")
        if status == "partial" and not row.get("java_tests") and not any(
                str(register_by_id[e].get("kind")) in PARTIAL_EVIDENCE_KINDS
                for e in evidence_ids if e in register_by_id):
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
    for st, count in status_count.items():
        if int(summary.get("status", {}).get(st, -1)) != count:
            err(context, f"summary.status.{st}={summary.get('status', {}).get(st)} != {count}")
    by_group = summary.get("by_group", {})
    if set(by_group) != set(group_count):
        err(context, "summary.by_group groups disagree with rows")
    for group, counts in group_count.items():
        reported = by_group.get(group, {})
        for st in ("measured", "partial", "pending"):
            if int(reported.get(st, -1)) != counts[st]:
                err(context, f"summary.by_group[{group}][{st}] disagrees with rows")
    reg = int(summary.get("python_registered", -1))
    backlog_n = int(summary.get("python_backlog", -1))
    if reg != EXPECTED_REGISTERED or backlog_n != EXPECTED_BACKLOG:
        err(context, f"summary registration split {reg}/{backlog_n} != {EXPECTED_REGISTERED}/{EXPECTED_BACKLOG}")
    if len(registered_rows) != reg:
        err(context, f"rows with python_registered=true count {len(registered_rows)} != summary {reg}")
    if int(summary.get("dual_verified", -1)) != dual_rows:
        err(context, "summary.dual_verified disagrees with rows")

    if seen_keys != rescan:
        err(context, "index key set differs from the independent Java rescan")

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


def validate_python_split(rescan: "set[tuple[str, str]]", builder) -> None:
    backlog_path = REPO / "runtime/python/tests/compat/backlog.json"
    backlog = {tuple(item) for item in json.loads(backlog_path.read_text(encoding="utf-8"))}
    if len(backlog) != EXPECTED_BACKLOG:
        err("python-split", f"backlog has {len(backlog)} entries != {EXPECTED_BACKLOG}")
    if not backlog <= rescan:
        err("python-split", "backlog contains keys outside the Java set")
    _rel, create_app, Settings = builder.localize_runtime_package()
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

    builder = load_builder_module()
    if builder is None:
        print(f"{len(errors)} error(s)")
        return 1
    collector_module = load_collector(errors)
    if collector_module is None:
        print(f"{len(errors)} error(s)")
        return 1
    rescan = rescan_keys(collector_module)
    records = builder.scan_records()
    annotations = json.loads((HERE / "annotations" / "mappings.json").read_text(encoding="utf-8"))
    manual_notes = {k: str(v.get("response_note", "") or "") for k, v in annotations["mappings"].items()}
    row_keys = set(annotations["mappings"].keys())
    for path in targets:
        if not path.exists():
            err(path.name, f"file missing: {path}")
            continue
        validate_index(path, collector_module, rescan, builder, records, manual_notes, row_keys)
    validate_python_split(rescan, builder)

    if errors:
        print(f"FAIL: {len(errors)} error(s)")
        for message in errors:
            print(f"  - {message}")
        return 1
    print(f"OK: {len(targets)} index file(s) validated (rescan={len(rescan)} mappings)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
