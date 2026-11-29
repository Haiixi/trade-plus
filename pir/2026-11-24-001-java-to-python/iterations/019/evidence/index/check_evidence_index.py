"""Validate the round 19 per-mapping evidence index files (read-only).

Usage (from the repository root):
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/check_evidence_index.py \
        [FILE ...]

Without FILE arguments both index files (end state and start snapshot) are
validated. All errors are collected and reported in one pass; any error exits 1.

Round 19 checks (review F1 + history errata P2):
  * schema/mode/digests; the embedded ``runtime_package`` must equal the
    ``tradepulse_runtime`` resolved from THIS checkout (never the sender's);
  * evidence register: every replay entry declares ``result_read``; the stored
    ``record_status`` is recomputed from the declared result files and markers;
    results patterns must match the record list; ev-018-java-baseline must stay
    demoted to ``test-run``; ev-019-java-baseline must carry the stable pointer;
  * rows: response {dto, fields} recomputed from the Java source and compared;
    expected/inputs text may only claim record components that exist;
  * java_tests: entries are {test, kind, request, basis}; ``direct`` requires
    the same-verb same-route request inside the test method body; ``indirect``
    requires a named same-class helper that issues it and no direct match in
    the test body; sibling routes can never match each other (segment-exact,
    variable segments reject sibling literals);
  * statuses, dual_verified and all summary counters are re-derived from the
    register + files and must equal the stored values - a row claiming measured
    on a FAIL/UNKNOWN record, or a dual_verified without a PASS replay-dual
    record, is rejected;
  * independent Java rescan key-set equality, protocols section, python
    registration split against backlog.json and the live OpenAPI.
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
EXPECTED_REGISTERED = 31
EXPECTED_BACKLOG = 69

JAVA_BASELINE_ID = "ev-019-java-baseline"
JAVA_BASELINE_POINTER = "iterations/019/evidence/java-baseline/latest.json"
DEAD_BASELINE_ID = "ev-018-java-baseline"
DEAD_BASELINE_POINTER = "iterations/018/evidence/java-baseline/latest.json"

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
    spec = importlib.util.spec_from_file_location("pir19_build_evidence_index", HERE / "build_evidence_index.py")
    if spec is None or spec.loader is None:
        err("checker", "cannot import build_evidence_index.py from the same directory")
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Java test request matching (single source of truth for review F1 rule 3)
# ---------------------------------------------------------------------------

REQUEST_CALL = re.compile(r"\b(get|post|put|patch|delete|options|head|multipart)\s*\(")
STRING_VAR = re.compile(r'(?:static\s+)?(?:final\s+)?String\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"((?:[^"\\]|\\.)*)"')
VERB_OF = {"multipart": "post"}


def first_arg(call_text: str) -> str:
    """call_text starts at the '(' of the builder call; return the first argument."""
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


def split_top_plus(expr: str) -> list[str]:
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
    """[(kind, text)] with kind 'lit' (one path part) or 'var' (one segment)."""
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
    """Position -> literal segments that sibling routes fix at that position;
    a {var} segment must not swallow a sibling route's literal segment."""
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
    """name -> method body (brace-matched), for test/helper inspection."""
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
# collector + register helpers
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


def resolve_path(rel: str) -> Path:
    if rel.startswith(("evidence/", "iterations/")):
        return BATCH / rel
    return REPO / rel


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
# register validation
# ---------------------------------------------------------------------------

def validate_register(index: dict[str, Any], context: str, builder, as_of: int,
                      baseline_detail: dict[str, Any]) -> "dict[str, dict[str, Any]] | None":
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
        # stable pointer contracts
        if eid == JAVA_BASELINE_ID:
            if list(entry.get("record", [])) != [JAVA_BASELINE_POINTER]:
                err(context, f"{eid}: record must be the stable pointer [{JAVA_BASELINE_POINTER}], got {entry.get('record')}")
            rr = entry.get("result_read")
            if not isinstance(rr, dict) or rr.get("mode") != "java-baseline":
                err(context, f"{eid}: result_read must be {{mode: java-baseline}}")
            script = str(entry.get("script") or "")
            if script and not resolve_path(script).exists():
                err(context, f"{eid}: script missing: {script}")
        elif eid == DEAD_BASELINE_ID:
            if kind in REPLAY_KINDS:
                err(context, f"{eid}: must stay demoted to a non-replay kind (review F2/F3); got {kind!r}")
            if list(entry.get("record", [])) != [DEAD_BASELINE_POINTER]:
                err(context, f"{eid}: record must be the stable pointer [{DEAD_BASELINE_POINTER}], got {entry.get('record')}")
            if entry.get("result_read"):
                err(context, f"{eid}: demoted entry must not declare result_read")
        else:
            script = entry.get("script")
            if script and not resolve_path(str(script)).exists():
                err(context, f"{eid}: script missing: {script}")
            for rel in entry.get("record", []):
                if not resolve_path(str(rel)).exists():
                    err(context, f"{eid}: record missing: {rel}")
        # result_read structural validation for replay entries
        if kind in REPLAY_KINDS and eid != JAVA_BASELINE_ID:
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
        # recompute the stored record_status
        status, detail = builder.compute_record_status(entry, as_of)
        stored = entry.get("record_status")
        if stored != status:
            err(context, f"{eid}: stored record_status {stored!r} != recomputed {status!r} ({detail})")
        if eid == JAVA_BASELINE_ID:
            gate_detail = baseline_detail
            if as_of >= 19 and gate_detail.get("present") is False:
                # pointer absent is acceptable only while stored status says so
                if stored not in ("UNKNOWN", "EXCLUDED", "FAIL"):
                    err(context, f"{eid}: pointer absent but stored record_status is {stored!r}")
    return by_id


# ---------------------------------------------------------------------------
# per-row validation
# ---------------------------------------------------------------------------

def extract_statement(lines: list[str], ref_line: int) -> "tuple[int, int, str] | None":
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
    file_cache: dict[str, "list[str] | None"] = {}

    def load(rel_path: str) -> "list[str] | None":
        if rel_path not in file_cache:
            source = REPO / rel_path
            file_cache[rel_path] = source.read_text(encoding="utf-8").splitlines() if source.exists() else None
        return file_cache[rel_path]

    checks: list[tuple[str, str, str, int]] = []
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


def validate_java_tests(key: str, entries: list[Any], method: str, mpath: str,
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
        # indirect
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
        # the test must (transitively, <=3 hops) invoke the helper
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


def validate_response(key: str, row: dict[str, Any], context: str, builder,
                      records: dict[str, dict[str, Any]], manual_notes: dict[str, str]) -> None:
    expected = builder.resolve_response(str(row.get("return_type", "")), records, key, manual_notes)
    stored = row.get("response")
    if stored != expected:
        err(context, f"{key}: response {stored!r} != recomputed from Java source {expected!r}")
    if stored is None:
        return
    shape = stored.get("shape")
    if shape in ("map", "object", "sse") and not str(stored.get("note", "")).strip():
        err(context, f"{key}: manual response shape {shape} requires a note")
    if stored.get("fields") and stored.get("fields") != expected.get("fields"):
        err(context, f"{key}: response.fields {stored.get('fields')} != record components {expected.get('fields')}")


def derive_row_status(row: dict[str, Any], register_by_id: dict[str, dict[str, Any]],
                      baseline_pass: set[tuple[str, str]], as_of: int) -> tuple[str, bool, list[str]]:
    """Independent status derivation (does not reuse the builder's build())."""
    method, mpath = str(row["method"]), str(row["path"])
    key = f"{method} {mpath}"
    measured_support: list[str] = []
    dual = False
    partial_support: list[str] = []
    for eid in [str(e) for e in row.get("evidence", [])]:
        entry = register_by_id.get(eid)
        if entry is None:
            continue
        status = str(entry.get("record_status"))
        kind = str(entry.get("kind", ""))
        covers = [str(c) for c in entry.get("covers", [])]
        if eid == JAVA_BASELINE_ID:
            if status == "PASS" and (method, mpath) in baseline_pass and key in covers:
                measured_support.append(eid)
            continue
        if kind in REPLAY_KINDS and status == "PASS" and key in covers:
            measured_support.append(eid)
            if kind == "replay-dual":
                dual = True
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


def validate_index(path: Path, collector_module: Any, rescan: set[tuple[str, str]],
                   builder, records: dict[str, dict[str, Any]], manual_notes: dict[str, str]) -> None:
    context = path.name
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        err(context, f"invalid JSON: {exc}")
        return
    if str(index.get("schema")) != "pir19-evidence-index/1":
        err(context, f"schema {index.get('schema')!r} != pir19-evidence-index/1")
    name = path.name
    expected_mode = "end-state" if name == "evidence-index.json" else "start-as-of-18"
    if str(index.get("mode")) != expected_mode:
        err(context, f"mode {index.get('mode')!r} != {expected_mode!r}")
    expected_as_of = 19 if expected_mode == "end-state" else 18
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

    baseline_pass, baseline_problems, baseline_detail = builder.java_baseline_gate(expected_as_of)
    register_by_id = validate_register(index, context, builder, expected_as_of, baseline_detail)
    if register_by_id is None:
        return

    rows = index.get("mappings")
    if not isinstance(rows, list) or len(rows) != EXPECTED_TOTAL:
        err(context, f"mappings must list exactly {EXPECTED_TOTAL} rows, got {len(rows) if isinstance(rows, list) else type(rows)}")
        return

    all_paths = {str(r.get("path")) for r in rows}
    seen_keys: set[tuple[str, str]] = set()
    status_count: dict[str, int] = {"measured": 0, "partial": 0, "pending": 0}
    group_count: dict[str, dict[str, int]] = {}
    registered_rows: set[tuple[str, str]] = set()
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
        validate_response(key, row, context, builder, records, manual_notes)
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
            row, register_by_id, baseline_pass, expected_as_of)
        if derived_status != status:
            err(context, f"{key}: stored status {status!r} != derived {derived_status!r} "
                         f"(measured support: {measured_support or 'none'})")
        if status == "measured" and not measured_support:
            err(context, f"{key}: measured without any PASS replay justification")
        stored_dual = row.get("dual_verified") is True
        if stored_dual != derived_dual:
            err(context, f"{key}: stored dual_verified={stored_dual} != derived {derived_dual} "
                         "(a dual claim needs a PASS replay-dual record covering this mapping)")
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


def validate_python_split(rescan: set[tuple[str, str]], builder) -> None:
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
    manual_notes = {}
    annotations = json.loads((HERE / "annotations" / "mappings.json").read_text(encoding="utf-8"))
    manual_notes = {k: str(v.get("response_note", "") or "") for k, v in annotations["mappings"].items()}
    for path in targets:
        if not path.exists():
            err(path.name, f"file missing: {path}")
            continue
        validate_index(path, collector_module, rescan, builder, records, manual_notes)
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
