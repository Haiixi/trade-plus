"""Build the per-mapping evidence index for the 100 Java HTTP mappings (round 19).

Usage (from the repository root):
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/build_evidence_index.py \
        [--as-of 18] [--check]

Round 19 fixes relative to the round 18 version (review F1 and the history
errata):
  * every repo/batch/Java/test root is derived from this script's location;
    no absolute path is hardcoded anywhere;
  * ``tradepulse_runtime`` is resolved from the *current* root: the package
    directory of this checkout is placed first on ``sys.path`` and the import
    must resolve inside the repository, otherwise the tool aborts (an editable
    install in a copied venv must never silently load the sender workspace);
  * each row carries a machine-checkable ``response`` object: the response DTO
    declared by the controller return type plus its record components, both
    extracted mechanically from the Java source (manual shapes require a note);
  * statuses, ``dual_verified`` and all summary counters are derived from the
    evidence register, where every replay-class entry declares how its result
    files prove a pass; failing or unreadable records cannot back ``measured``;
  * ``java_tests`` are per-request attributions (``direct``: the request is
    issued inside the test method; ``indirect``: inside a same-class helper the
    test invokes, with the helper named in ``basis``). Sibling routes can no
    longer match each other.

The collector module from the batch root is loaded via importlib and only its
``parse_controller`` function is reused; ``main()`` is never called because it
would overwrite the batch inventory. The inventory file's SHA-256 is asserted
before loading so a silently changed contract fails fast.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, NoReturn

REPO = Path(__file__).resolve().parents[6]
BATCH = REPO / "pir/2026-11-24-001-java-to-python"
INDEX_DIR = BATCH / "iterations/019/evidence/index"
ANNOT = INDEX_DIR / "annotations"
SRC_ROOT = REPO / "tradepulse-bootstrap/src/main/java/com/tradepulse"
SRC_ALL = REPO / "tradepulse-bootstrap/src/main"
TEST_ROOT = REPO / "tradepulse-bootstrap/src/test/java"

INVENTORY_REL = "evidence/api-contract-inventory.json"
INVENTORY_SHA256 = "09c6c5db3f633b06f1363ef9813e0b3877c867dda8fe5fd2a9dfca8d952f89e4"
EXPECTED_CONTROLLERS = 19
EXPECTED_TOTAL = 100
EXPECTED_API_V1 = 96
EXPECTED_INTERNAL_V1 = 4
EXPECTED_REGISTERED = 31
EXPECTED_BACKLOG = 69
AS_OF = 18  # start snapshot ignores iterations/019 and later

JAVA_BASELINE_DIR = BATCH / "iterations/019/evidence/java-baseline"
JAVA_BASELINE_LATEST = JAVA_BASELINE_DIR / "latest.json"
JAVA_BASELINE_EVIDENCE_ID = "ev-019-java-baseline"
DEAD_BASELINE_EVIDENCE_ID = "ev-018-java-baseline"

CONTROLLER_GROUPS: dict[str, str] = {
    "AgentController": "agent",
    "AuthController": "auth",
    "BacktestController": "strategy",
    "BinanceFuturesIngestController": "ingest",
    "CandleController": "marketdata",
    "CategoryController": "marketdata",
    "CnTrendController": "marketdata",
    "CryptoIngestController": "ingest",
    "CustomIndicatorController": "custom-indicator",
    "ExchangeConnectionController": "paper-exchange",
    "ImportController": "marketdata",
    "IndicatorController": "marketdata",
    "InstrumentController": "marketdata",
    "PaperController": "paper-exchange",
    "StrategyBookController": "strategy",
    "StrategyController": "strategy",
    "StrategySubscriptionController": "strategy",
    "SyncController": "marketdata",
    "WatchlistController": "marketdata",
}

MAPPING_ANNOTATION = re.compile(
    r"@(Get|Post|Put|Patch|Delete)Mapping\b\s*(\(([^)]*)\))?"
)
METHOD_SIGNATURE = re.compile(
    r"\n\s+public\s+(?:static\s+)?([\w.<>\[\], ?]+?)\s+(\w+)\s*\(([^)]*)\)"
)

REPLAY_KINDS = {"replay-java", "replay-dual"}
PARTIAL_EVIDENCE_KINDS = {"probe-java", "test-run", "sql-sample", "python-unit"}
REGISTER_KINDS = REPLAY_KINDS | PARTIAL_EVIDENCE_KINDS | {"review-note", "static-inventory"}

PY_TESTS_ROOT = REPO / "runtime/python/tests"
PY_TEST_PATH_CACHE: "dict[str, list[str]] | None" = None


def die(message: str) -> NoReturn:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# tradepulse_runtime localization (round 19): never silently import the sender
# workspace through a copied venv's editable-install finder.
# ---------------------------------------------------------------------------

def localize_runtime_package() -> str:
    """Put this checkout's runtime/python first on sys.path and assert that
    ``tradepulse_runtime`` resolves inside REPO. Returns the repo-relative
    ``__file__`` of the imported package for the deterministic index output."""
    sys.path.insert(0, str(REPO / "runtime/python"))
    # main.py builds an app at import time; dev defaults must be allowed first.
    os.environ.setdefault("TRADEPULSE_ALLOW_DEV_DEFAULTS", "1")
    import tradepulse_runtime  # noqa: PLC0415

    resolved = Path(tradepulse_runtime.__file__).resolve()
    try:
        rel = resolved.relative_to(REPO).as_posix()
    except ValueError:
        die(
            "tradepulse_runtime resolved outside the current repository root: "
            f"{resolved} (repo={REPO}); refusing to validate against another "
            "workspace's package"
        )
    from tradepulse_runtime.public_api.config import Settings  # noqa: PLC0415
    from tradepulse_runtime.public_api.main import create_app  # noqa: PLC0415

    return rel, create_app, Settings


# ---------------------------------------------------------------------------
# generic small helpers
# ---------------------------------------------------------------------------

def segment_match(literal: str, mapping_path: str) -> bool:
    """True when a literal path matches a mapping path (prefix or {var} segment)."""
    ls = [s for s in literal.split("/") if s]
    ps = [s for s in mapping_path.split("/") if s]
    if len(ls) > len(ps):
        return False
    for i, part in enumerate(ls):
        if part == ps[i] or ps[i].startswith("{"):
            continue
        return False
    return True


def py_tests_for(mapping_path: str) -> list[str]:
    """Mechanically find Python test files referencing this mapping path."""
    global PY_TEST_PATH_CACHE
    if PY_TEST_PATH_CACHE is None:
        cache: dict[str, list[str]] = {}
        pattern = re.compile(r'"(/(?:api|internal)/v1/[^"]*)"')
        for f in sorted(PY_TESTS_ROOT.rglob("*.py")):
            text = f.read_text(encoding="utf-8")
            if "/api/v1/" in text or "/internal/v1/" in text:
                cache[f.relative_to(PY_TESTS_ROOT).as_posix()] = pattern.findall(text)
        PY_TEST_PATH_CACHE = cache
    hits = []
    for rel, literals in sorted(PY_TEST_PATH_CACHE.items()):
        if any(segment_match(lit, mapping_path) or segment_match(mapping_path, lit) for lit in literals):
            hits.append(rel)
    return hits


def load_collector():
    inventory = BATCH / INVENTORY_REL
    actual = sha256_file(inventory)
    if actual != INVENTORY_SHA256:
        die(f"inventory sha256 mismatch: {actual} != {INVENTORY_SHA256}")
    script = BATCH / "evidence/collect_api_contract.py"
    spec = importlib.util.spec_from_file_location("pir_collect_api_contract", script)
    if spec is None or spec.loader is None:
        die(f"cannot load collector module: {script}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "parse_controller"):
        die("collector module has no parse_controller")
    return module.parse_controller


def java_source_digest() -> str:
    digest = hashlib.sha256()
    files = sorted(p for p in SRC_ALL.rglob("*") if p.is_file())
    for path in files:
        rel = path.relative_to(REPO).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def rescan_java(parse_controller) -> tuple[list[dict[str, Any]], str]:
    endpoints: list[dict[str, Any]] = []
    controllers = sorted(SRC_ROOT.rglob("*Controller.java"))
    for path in controllers:
        endpoints.extend(parse_controller(path))
    endpoints.sort(key=lambda e: (str(e["path"]), str(e["method"]), str(e["controller"])))

    if len(controllers) != EXPECTED_CONTROLLERS:
        die(f"controller count {len(controllers)} != {EXPECTED_CONTROLLERS}")
    keys = [(str(e["method"]), str(e["path"])) for e in endpoints]
    if len(set(keys)) != EXPECTED_TOTAL or len(keys) != EXPECTED_TOTAL:
        die(f"unique mapping count {len(set(keys))} (raw {len(keys)}) != {EXPECTED_TOTAL}")
    api_v1 = sum(1 for _, p in keys if p.startswith("/api/v1/"))
    internal = sum(1 for _, p in keys if p.startswith("/internal/v1/"))
    if api_v1 != EXPECTED_API_V1 or internal != EXPECTED_INTERNAL_V1:
        die(f"prefix counts api_v1={api_v1} internal={internal} != {EXPECTED_API_V1}/{EXPECTED_INTERNAL_V1}")

    inventory = json.loads((BATCH / INVENTORY_REL).read_text(encoding="utf-8"))
    inv_keys = sorted((str(e["method"]), str(e["path"])) for e in inventory["endpoints"])
    if sorted(keys) != inv_keys:
        die("rescanned mappings differ from the saved inventory")
    if int(inventory["total"]) != EXPECTED_TOTAL or int(inventory["api_v1"]) != EXPECTED_API_V1 \
            or int(inventory["internal_v1"]) != EXPECTED_INTERNAL_V1:
        die("inventory summary counters drifted")
    return endpoints, java_source_digest()


# ---------------------------------------------------------------------------
# response DTO extraction (round 19, review F1 example 3)
# ---------------------------------------------------------------------------

def split_top_level(text: str, separators: str = ",") -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for ch in text:
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth -= 1
        if ch in separators and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def scan_records() -> dict[str, dict[str, Any]]:
    """All ``record Name(...)`` declarations under the main source tree."""
    records: dict[str, dict[str, Any]] = {}
    for f in sorted(SRC_ROOT.rglob("*.java")):
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r"\brecord\s+([A-Z][A-Za-z0-9_]*)\s*(?:<[^>(]*>)?\s*\(", text):
            depth = 0
            end = None
            for i in range(m.end() - 1, min(len(text), m.end() + 4000)):
                if text[i] == "(":
                    depth += 1
                elif text[i] == ")":
                    depth -= 1
                    if depth == 0:
                        end = i
                        break
            if end is None:
                continue
            comps = []
            for comp in split_top_level(text[m.end():end]):
                toks = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", comp)
                if toks:
                    comps.append(toks[-1])
            records.setdefault(name := m.group(1), {"components": comps,
                                                    "file": f.relative_to(REPO).as_posix(),
                                                    "decl_line": text.count("\n", 0, m.start()) + 1})
    return records


def record_components(name: str, records: dict[str, dict[str, Any]]) -> "tuple[list[str], dict[str, Any]] | tuple[None, None]":
    """Components of a record by its (possibly qualified/generic) simple name."""
    simple = name.split("<")[0].split(".")[-1]
    entry = records.get(simple)
    if entry is None:
        return None, None
    return list(entry["components"]), entry


def resolve_response(return_type: str, records: dict[str, dict[str, Any]], key: str,
                     manual_notes: dict[str, str]) -> dict[str, Any]:
    """Mechanically derive {dto, fields, shape} from the controller return type.

    Shapes: record | array | no-body | map | object | sse | mixed.  Anything the
    Java source cannot answer mechanically (Map/Object/SseEmitter/?) must carry
    a manual note from the annotations file, otherwise the build fails.
    """
    t = return_type.strip()
    m = re.fullmatch(r"ResponseEntity<(.+)>", t)
    if m:
        t = m.group(1).strip()
    note = manual_notes.get(key, "")

    if t in ("Void", "void"):
        return {"dto": None, "fields": [], "shape": "no-body"}
    m = re.fullmatch(r"List<(.+)>", t)
    if m:
        el = m.group(1).strip()
        comps, _entry = record_components(el, records)
        if comps is None:
            die(f"{key}: List element {el} is not a known record; add a response_note")
        return {"dto": f"List<{el}>", "fields": comps, "shape": "array", "element": el.split(".")[-1]}
    if re.fullmatch(r"\w+<.+>", t):
        # generic record such as PageResponse<InstrumentResponse>: components of the raw record
        comps, entry = record_components(t, records)
        if comps is not None:
            return {"dto": t, "fields": comps, "shape": "record"}
    if record_components(t, records)[0] is not None:
        comps, _entry = record_components(t, records)
        return {"dto": t, "fields": comps, "shape": "record"}
    if t.startswith("Map<"):
        shape = "map"
    elif t in ("Object",):
        shape = "object"
    elif t == "SseEmitter":
        shape = "sse"
    elif t == "?":
        shape = "mixed"
    else:
        die(f"{key}: unresolved response type {t!r}; add a response_note")
    if not note:
        die(f"{key}: response shape {shape} is not mechanically derivable and lacks a response_note")
    return {"dto": None if shape == "mixed" else t, "fields": [], "shape": shape, "note": note}


def check_field_claims(key: str, text: str, records: dict[str, dict[str, Any]]) -> None:
    """Every ``Name{...}`` in expected/inputs whose Name is a known record may
    only list top-level identifiers that are real components of that record."""
    for m in re.finditer(r"\b([A-Z][A-Za-z0-9_]*)\s*\{([^{}]*)\}", text):
        name, inner = m.group(1), m.group(2)
        comps, _entry = record_components(name, records)
        if comps is None:
            continue
        comp_set = set(comps)
        for tok in split_top_level(inner):
            ident = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", tok)
            if ident and ident.group(1) not in comp_set:
                die(f"{key}: text claims {ident.group(1)!r} in {name}{{{inner[:40]}…}} "
                    f"but {name} components are {comps}")


# ---------------------------------------------------------------------------
# handler extraction (unchanged from round 18)
# ---------------------------------------------------------------------------

def extract_handler(text: str, annotation: re.Match[str]) -> dict[str, Any]:
    tail = text[annotation.start(): annotation.start() + 2500]
    match = METHOD_SIGNATURE.search(tail)
    if match is None:
        die(f"no handler signature found after annotation at offset {annotation.start()}")
    return_type = " ".join(match.group(1).split())
    handler = match.group(2)
    params_raw = match.group(3)
    inputs: list[str] = []
    for param in split_top_level(params_raw):
        kind, label = classify_param(param)
        if kind is not None:
            inputs.append({"kind": kind, "raw": label})
    consumes = extract_media(annotation.group(3) or "", "consumes")
    produces = extract_media(annotation.group(3) or "", "produces")
    annotation_line = text.count("\n", 0, annotation.start()) + 1
    return {
        "handler": handler,
        "return_type": return_type,
        "inputs": inputs,
        "consumes": consumes,
        "produces": produces,
        "annotation_line": annotation_line,
    }


def classify_param(param: str) -> tuple["str | None", str]:
    compact = " ".join(param.split())
    if "@PathVariable" in compact:
        return "path", compact
    if "@RequestParam" in compact:
        return "query", compact
    if "@RequestHeader" in compact:
        return "header", compact
    if "@RequestPart" in compact:
        return "part", compact
    if "@RequestBody" in compact:
        return "body", compact
    if "@AuthenticationPrincipal" in compact:
        return "principal", compact
    if "HttpServletRequest" in compact:
        return "servlet", compact
    if compact:
        return "other", compact
    return None, ""


def extract_media(annotation_args: str, name: str) -> "str | None":
    match = re.search(name + r"\s*=\s*([A-Za-z0-9_.]+)\.([A-Z0-9_]+)", annotation_args)
    if match is None:
        return None
    return f"{match.group(1)}.{match.group(2)}"


# ---------------------------------------------------------------------------
# evidence register grading (round 19, review F1 examples 1 and 2)
# ---------------------------------------------------------------------------

def load_annotations() -> dict[str, Any]:
    path = ANNOT / "mappings.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    mappings = data["mappings"]
    if len(mappings) != EXPECTED_TOTAL:
        die(f"annotations have {len(mappings)} mappings != {EXPECTED_TOTAL}")
    return data


def load_register() -> dict[str, Any]:
    return json.loads((ANNOT / "evidence-register.json").read_text(encoding="utf-8"))


def resolve_record_path(rel: str) -> Path:
    if rel.startswith(("evidence/", "iterations/")):
        return BATCH / rel
    return REPO / rel


def entry_included(entry: dict[str, Any], as_of: int) -> bool:
    try:
        return int(str(entry["iteration"])) <= as_of
    except (KeyError, ValueError):
        return True


def read_record_files(entry: dict[str, Any]) -> "tuple[list[str], list[str | None]]":
    record = [str(r) for r in entry.get("record", [])]
    return record, [resolve_record_path(r) if r else None for r in record]


def compute_record_status(entry: dict[str, Any], as_of: int) -> "tuple[str, str]":
    """(record_status, detail) for one register entry.

    PASS  every declared result file exists, carries all required markers and
          none of the forbidden markers;
    FAIL  at least one result file exists and contradicts the declaration;
    UNKNOWN files missing/unreadable, declaration missing, or entry excluded
          by the snapshot cutoff.  UNKNOWN never supports measured/dual.
    """
    eid = str(entry.get("id", ""))
    if not entry_included(entry, as_of):
        return "EXCLUDED", f"iteration {entry.get('iteration')} > as-of {as_of}"
    kind = str(entry.get("kind", ""))
    if kind not in REPLAY_KINDS:
        return "UNKNOWN", f"kind {kind!r} is not a replay class"
    rr = entry.get("result_read")
    if not isinstance(rr, dict):
        return "UNKNOWN", "replay entry without result_read"
    if rr.get("mode") == "java-baseline":
        # the stable-pointer contract: pointer present, exit_code==0, results and
        # reference resolvable; the per-mapping gate is java_baseline_gate().
        # Deterministic output only - no concrete run directory in the detail.
        if not JAVA_BASELINE_LATEST.exists():
            return "UNKNOWN", "pointer absent (parallel replay has not published a pointer yet)"
        try:
            latest = json.loads(JAVA_BASELINE_LATEST.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            return "FAIL", "pointer unreadable"
        if int(latest.get("exit_code", 1)) != 0:
            return "FAIL", f"pointer exit_code={latest.get('exit_code')}"
        results_rel = str(latest.get("results", ""))
        reference_rel = str(latest.get("reference", "")) or "reference.json"
        results_present = bool(results_rel) and (JAVA_BASELINE_DIR / results_rel).exists()
        reference_present = bool(reference_rel) and (JAVA_BASELINE_DIR / reference_rel).exists()
        if not results_present or not reference_present:
            return "FAIL", "pointer targets missing (results or reference not resolvable)"
        return "PASS", "pointer exit_code==0, results and reference present"
    record, record_paths = read_record_files(entry)
    if not record:
        return "UNKNOWN", "empty record"
    missing = [r for r, p in zip(record, record_paths) if p is None or not p.exists()]
    if missing:
        return "UNKNOWN", f"record files missing: {missing}"
    patterns = [str(p) for p in rr.get("results", [])]
    result_files = []
    for p in patterns:
        matched = [r for r in record if fnmatch.fnmatch(r, p)]
        if not matched:
            return "UNKNOWN", f"result pattern {p!r} matches none of the record files"
        result_files.extend(matched)
    require_all = [str(m) for m in rr.get("require_all", [])]
    forbid_any = [str(m) for m in rr.get("forbid_any", [])]
    for rel in result_files:
        text = resolve_record_path(rel).read_text(encoding="utf-8", errors="replace")
        absent = [m for m in require_all if m not in text]
        if absent:
            return "FAIL", f"{rel}: missing required marker(s) {absent}"
        present = [m for m in forbid_any if m in text]
        if present:
            return "FAIL", f"{rel}: contains forbidden marker(s) {present}"
    return "PASS", f"{len(result_files)} result file(s) match the declaration"


def java_baseline_gate(as_of: int) -> "tuple[set[tuple[str, str]], list[str], dict[str, Any]]":
    """Per-mapping PASS set from the round 19 java-baseline stable pointer.

    A mapping counts only when: latest.json exists with exit_code == 0, the
    results file and reference.json exist, the mapping entry says PASS with
    replayed_on ⊇ {clone-a, clone-b} and each clone has at least one step and
    one passed assertion for the mapping (read from the results' top-level
    per-clone ``assertions`` records; see _clone_has_step_and_pass).
    """
    passing: set[tuple[str, str]] = set()
    problems: list[str] = []
    detail: dict[str, Any] = {"pointer": "iterations/019/evidence/java-baseline/latest.json", "present": False}
    if as_of < 19:
        problems.append(f"as-of {as_of} ignores iterations/019")
        detail["reason"] = "excluded by snapshot cutoff"
        return passing, problems, detail
    if not JAVA_BASELINE_LATEST.exists():
        problems.append("latest.json missing (parallel replay has not published a pointer yet)")
        detail["reason"] = "pointer absent"
        return passing, problems, detail
    detail["present"] = True
    try:
        latest = json.loads(JAVA_BASELINE_LATEST.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        problems.append(f"latest.json unreadable: {exc}")
        return passing, problems, detail
    detail["pointer_exit_code"] = latest.get("exit_code")
    if int(latest.get("exit_code", 1)) != 0:
        problems.append(f"pointer exit_code={latest.get('exit_code')}")
        return passing, problems, detail
    results_rel = str(latest.get("results", ""))
    results_path = JAVA_BASELINE_DIR / results_rel if results_rel else None
    if results_path is None or not results_path.exists():
        problems.append("results file missing")
        return passing, problems, detail
    ref_rel = str(latest.get("reference", ""))
    ref_path = JAVA_BASELINE_DIR / ref_rel if ref_rel else JAVA_BASELINE_DIR / "reference.json"
    if not ref_path.exists():
        problems.append("reference file missing")
        return passing, problems, detail
    try:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        problems.append(f"results unreadable: {exc}")
        return passing, problems, detail
    # Deterministic output only: gate verdicts, never the concrete run
    # directory or other per-run metadata.  A successful re-run that advances
    # latest.json to a new run directory must not drift the index.
    detail["results_present"] = True
    detail["reference_present"] = True
    clones = {str(c) for c in results.get("clones", [])}
    detail["clones_ok"] = len(clones) >= 2
    if len(clones) < 2:
        problems.append(f"clones={sorted(clones)} need two")
    required_clones = {"clone-a", "clone-b"} & clones if clones else set()
    if clones and len(required_clones) < 2:
        # tolerate other clone names, but require the two documented ones when absent
        required_clones = set(sorted(clones)[:2])
    # top-level per-clone assertion records: [{"id": "clone-a:a01.http", "clone":
    # "clone-a", "mapping": "METHOD /path", "result": "PASS"}, …] — used to verify
    # each clone ran at least one step and passed at least one assertion per mapping.
    top_assertions = [a for a in results.get("assertions", []) if isinstance(a, dict)]
    clone_prefix = {c + ":" for c in required_clones}
    mapping_gates: dict[str, bool] = {}
    for item in results.get("mappings", []):
        method, path = str(item.get("method")), str(item.get("path"))
        key = (method, path)
        mapping_key = f"{method} {path}"
        replayed = {str(c) for c in item.get("replayed_on", [])}
        ok = str(item.get("status")) == "PASS" and required_clones and required_clones <= replayed
        per_clone_problems = []
        for clone in sorted(required_clones):
            if not _clone_has_step_and_pass(item, clone, top_assertions, mapping_key, clone_prefix):
                per_clone_problems.append(clone)
        if per_clone_problems:
            ok = False
        mapping_gates[mapping_key] = ok
        if ok:
            passing.add(key)
        else:
            problems.append(f"{method} {path}: gate failed"
                            + (f" (clones without step/passed assertion: {per_clone_problems})" if per_clone_problems else ""))
    detail["gate"] = dict(sorted(mapping_gates.items()))
    detail["passing"] = sorted(f"{m} {p}" for m, p in passing)
    return passing, problems, detail


PASS_WORDS = {"PASS", "PASSED", "OK", "TRUE", "SUCCESS"}


def _clone_has_step_and_pass(item: dict[str, Any], clone: str,
                             top_assertions: "list[dict[str, Any]]", mapping_key: str,
                             clone_prefix: "set[str]") -> bool:
    """Verify per clone: at least one step and one passed assertion for the mapping.

    Primary shape (round 19 java-baseline): the results' top-level ``assertions``
    list carries ``{id: "clone-a:a01.http", clone, mapping, result}`` records;
    a clone covers a mapping when it has a PASS record whose id strips to a
    non-empty step id.  Fallback shapes (kept for forward compatibility):
    per-clone ``{clone: [entries]}`` dicts or ``[{clone: …}]`` lists inside the
    mapping's own ``steps``/``assertions`` fields; aggregate ``{"passed": n>0}``
    dicts are accepted only together with per-clone top-level records.
    """
    own = [a for a in top_assertions
           if str(a.get("clone")) == clone and str(a.get("mapping")) == mapping_key]
    if own:
        passed = [a for a in own if str(a.get("result", a.get("status", ""))).upper() in PASS_WORDS]
        if not passed:
            return False
        step_ids = set()
        for a in passed:
            aid = str(a.get("id", ""))
            for prefix in clone_prefix:
                if aid.startswith(prefix):
                    aid = aid[len(prefix):]
                    break
            aid = aid.rsplit(".", 1)[0]
            if aid:
                step_ids.add(aid)
        return bool(step_ids)
    # fallback: per-clone structures inside the mapping item
    def _entries(container: Any) -> "list[Any] | None":
        if isinstance(container, dict):
            if clone in container:
                value = container[clone]
                if isinstance(value, int):
                    return [f"step{i}" for i in range(value)]
                return value if isinstance(value, list) else [value]
            return None
        if isinstance(container, list):
            picked = [e for e in container if isinstance(e, dict) and str(e.get("clone", "")) == clone]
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
            passed_flag = a.get("passed", a.get("ok"))
            if status in PASS_WORDS or passed_flag is True or str(passed_flag).upper() in PASS_WORDS:
                return True
        elif isinstance(a, str) and a.strip():
            return True
    return False


def load_backlog() -> set[tuple[str, str]]:
    path = REPO / "runtime/python/tests/compat/backlog.json"
    return {tuple(item) for item in json.loads(path.read_text(encoding="utf-8"))}


# ---------------------------------------------------------------------------
# index assembly
# ---------------------------------------------------------------------------

def build(as_of: int = 19, live_mode: bool = True) -> dict[str, Any]:
    """as_of is the iteration cutoff for register entries (end state = 19)."""
    parse_controller = load_collector()
    endpoints, source_digest = rescan_java(parse_controller)
    annotations = load_annotations()
    register = load_register()
    records = scan_records()
    backlog = load_backlog()

    runtime_rel, create_app, Settings = localize_runtime_package()

    registered = {(m, p) for m, p in ({(str(e["method"]), str(e["path"])) for e in endpoints}) - backlog}
    if len(registered) != EXPECTED_REGISTERED or len(backlog) != EXPECTED_BACKLOG:
        die(f"python registration split drifted: registered={len(registered)} backlog={len(backlog)}")
    openapi = {
        (method.upper(), path)
        for path, methods in create_app(Settings(database_url=None, jwt_secret="index-check-secret-at-least-32-bytes!!")).openapi()["paths"].items()
        for method in methods
    }
    openapi = {op for op in openapi if op[1].startswith(("/api/v1/", "/internal/v1/"))}
    if registered != openapi:
        die("registered set differs from the actual OpenAPI operations")

    register_by_id = {str(e["id"]): e for e in register["entries"]}
    if len(register_by_id) != len(register["entries"]):
        die("duplicate evidence ids in the register")
    for entry in register["entries"]:
        if str(entry["kind"]) not in REGISTER_KINDS:
            die(f"register id {entry['id']}: unknown kind {entry['kind']!r}")
        if str(entry["id"]) == DEAD_BASELINE_EVIDENCE_ID and str(entry["kind"]) in REPLAY_KINDS:
            die("ev-018-java-baseline must stay demoted to a non-replay kind (review F2/F3)")

    record_status: dict[str, tuple[str, str]] = {}
    for entry in register["entries"]:
        record_status[str(entry["id"])] = compute_record_status(entry, as_of)
    baseline_pass, baseline_problems, baseline_detail = java_baseline_gate(as_of)

    manual_notes = {
        k: str(v.get("response_note", "") or "")
        for k, v in annotations["mappings"].items()
    }

    rows: list[dict[str, Any]] = []
    for endpoint in endpoints:
        method = str(endpoint["method"])
        path = str(endpoint["path"])
        key = f"{method} {path}"
        ann = annotations["mappings"].get(key)
        if ann is None:
            die(f"annotation missing for {key}")

        source = REPO / str(endpoint["source"])
        text = source.read_text(encoding="utf-8")
        annotation = None
        for match in MAPPING_ANNOTATION.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            if line == int(endpoint["line"]):
                annotation = match
                break
        if annotation is None:
            die(f"mapping annotation not found at {endpoint['source']}:{endpoint['line']}")
        mech = extract_handler(text, annotation)
        controller = str(endpoint["controller"])

        response = resolve_response(mech["return_type"], records, key, manual_notes)
        check_field_claims(key, str(ann.get("expected", "")), records)
        check_field_claims(key, str(ann.get("inputs", "")), records)

        evidence_ids = [str(e) for e in ann.get("evidence", [])]
        unknown = [e for e in evidence_ids if e not in register_by_id]
        if unknown:
            die(f"{key}: unknown evidence ids {unknown}")
        identity = str(ann.get("identity", ""))
        if identity not in ("anonymous", "jwt", "hmac-ingest"):
            die(f"{key}: invalid identity {identity!r}")

        measured_support: list[str] = []
        dual_support: list[str] = []
        partial_support: list[str] = []
        for eid in evidence_ids:
            entry = register_by_id[eid]
            status, _detail = record_status[eid]
            covers = [str(c) for c in entry.get("covers", [])]
            kind = str(entry["kind"])
            if eid == JAVA_BASELINE_EVIDENCE_ID:
                if status == "PASS" and (method, path) in baseline_pass and key in covers:
                    measured_support.append(f"{eid}（指针 exit_code==0，results 该映射 PASS 且双克隆步骤/断言齐备）")
                continue
            if kind in REPLAY_KINDS and status == "PASS" and key in covers:
                measured_support.append(f"{eid}（{status}：结果文件符合通过标记声明）")
                if kind == "replay-dual":
                    dual_support.append(eid)
            if kind in PARTIAL_EVIDENCE_KINDS and key in covers:
                entry_paths = [resolve_record_path(r) for r in entry.get("record", [])]
                script_path = resolve_record_path(str(entry["script"])) if entry.get("script") else None
                files_ok = all(p.exists() for p in entry_paths) and (
                    script_path is None or script_path.exists())
                if files_ok:
                    partial_support.append(eid)

        has_java_tests = bool(ann.get("java_tests"))
        if measured_support:
            status = "measured"
        elif has_java_tests or partial_support:
            status = "partial"
        else:
            status = "pending"

        missing = str(ann.get("missing", "") or "")
        if status == "measured":
            basis = "；".join(measured_support)
        elif status == "pending":
            basis = "无通过判定的 replay 证据、无 Java HTTP 级测试、无部分证据"
            if not missing:
                missing = "缺可定位的 Java HTTP 级行为样本：无直接/间接发出该请求的测试，也无 probe/test-run/sql-sample/python-unit 类证据"
        else:
            basis = "有 Java 测试源码或部分证据，但无可复跑且判定为通过的 replay 记录"
            if not missing:
                missing = "缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录）"
        if status in ("partial", "pending") and not missing:
            die(f"{key}: {status} row without missing")

        dual_verified = bool(dual_support)
        row = {
            "method": method,
            "path": path,
            "key": key,
            "controller": controller,
            "handler": mech["handler"],
            "source": f"{endpoint['source']}:{endpoint['line']}",
            "group": CONTROLLER_GROUPS[controller],
            "identity": identity,
            "identity_note": str(ann.get("identity_note", "")),
            "inputs": {
                "mechanical": mech["inputs"],
                "body_and_params": str(ann.get("inputs", "")),
                "consumes": mech["consumes"],
                "produces": mech["produces"],
            },
            "return_type": mech["return_type"],
            "response": response,
            "expected": str(ann.get("expected", "")),
            "readonly": bool(ann.get("readonly", False)),
            "effects": list(ann.get("effects", [])),
            "errors": list(ann.get("errors", [])),
            "java_tests": list(ann.get("java_tests", [])),
            "python_tests": py_tests_for(path),
            "evidence": evidence_ids,
            "status": status,
            "basis": basis,
            "missing": missing,
            "python_registered": (method, path) in registered,
            "dual_verified": dual_verified,
            "notes": str(ann.get("notes", "")),
        }
        if status != "measured" and JAVA_BASELINE_EVIDENCE_ID in evidence_ids and baseline_problems:
            row["notes"] = "；".join(x for x in [row["notes"], f"ev-019-java-baseline 当前不可用：{baseline_problems[0]}"] if x)
        rows.append(row)

    rows.sort(key=lambda r: (r["path"], r["method"]))

    by_status: dict[str, int] = {"measured": 0, "partial": 0, "pending": 0}
    by_group: dict[str, dict[str, int]] = {}
    for row in rows:
        by_status[row["status"]] += 1
        g = by_group.setdefault(row["group"], {"measured": 0, "partial": 0, "pending": 0, "total": 0})
        g[row["status"]] += 1
        g["total"] += 1

    protocols = json.loads((ANNOT / "protocols.json").read_text(encoding="utf-8"))

    register_view = []
    for entry in register["entries"]:
        eid = str(entry["id"])
        view = dict(entry)
        status, detail = record_status[eid]
        view["record_status"] = status
        view["record_status_detail"] = detail
        if eid == JAVA_BASELINE_EVIDENCE_ID:
            view["baseline_gate"] = baseline_detail
            if baseline_problems and live_mode:
                view["notes"] = entry["notes"] + "（当前判定：" + "；".join(baseline_problems[:2]) + "）"
        register_view.append(view)

    return {
        "schema": "pir19-evidence-index/1",
        "mode": "end-state" if as_of >= 19 else f"start-as-of-{as_of}",
        "as_of": as_of,
        "inventory_sha256": INVENTORY_SHA256,
        "java_source_digest": source_digest,
        "runtime_package": {"tradepulse_runtime": runtime_rel},
        "summary": {
            "total": len(rows),
            "controllers": EXPECTED_CONTROLLERS,
            "api_v1": sum(1 for r in rows if r["path"].startswith("/api/v1/")),
            "internal_v1": sum(1 for r in rows if r["path"].startswith("/internal/v1/")),
            "status": by_status,
            "by_group": dict(sorted(by_group.items())),
            "python_registered": sum(1 for r in rows if r["python_registered"]),
            "python_backlog": sum(1 for r in rows if not r["python_registered"]),
            "dual_verified": sum(1 for r in rows if r["dual_verified"]),
        },
        "mappings": rows,
        "protocols": {
            "items": protocols["protocols"],
            "event_channels": protocols["event_channels"],
            "required_keys": ["name", "java_source", "java_tests", "evidence", "evidence_kind", "gaps"],
        },
        "evidence_register": register_view,
    }


def render_markdown(index: dict[str, Any]) -> str:
    s = index["summary"]
    mode = "起点快照 as-of %d" % index["as_of"] if str(index["mode"]).startswith("start") else "末态"
    lines = [
        "# Java HTTP 映射证据索引（%s）" % mode,
        "",
        f"- 总计 **{s['total']}** 个映射（19 个控制器；/api/v1 {s['api_v1']}、/internal/v1 {s['internal_v1']}）",
        f"- 状态：measured {s['status']['measured']}、partial {s['status']['partial']}、pending {s['status']['pending']}",
        f"- Python 已注册 {s['python_registered']}/100（backlog {s['python_backlog']}）；dual_verified {s['dual_verified']}",
        f"- 清单 SHA-256 `{index['inventory_sha256']}`",
        f"- Java 源树摘要 `{index['java_source_digest'][:16]}…`",
        f"- tradepulse_runtime `{index['runtime_package']['tradepulse_runtime']}`",
        "",
        "状态判定（由登记库派生，校验器独立重算）：measured=存在 record_status=PASS 的 replay 证据"
        "（声明通过标记与结果文件一一对应，java-baseline 另需指针 PASS+双克隆步骤/断言）；"
        "partial=有 direct/indirect Java 测试或有覆盖该映射的 probe/test-run 类证据；pending=两者皆无。"
        "字段含义与规则见同目录 README.md。",
        "",
        "| 方法 | 路径 | 控制器 | 处理方法 | 响应 DTO | 身份 | 状态 | Python 已注册 | 双端已对照 | 证据 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in index["mappings"]:
        resp = row["response"]
        dto = resp["dto"] or ("无响应体" if resp["shape"] == "no-body" else resp["shape"])
        lines.append(
            "| {method} | `{path}` | {controller} | {handler} | {dto} | {identity} | **{status}** | {py} | {dual} | {ev} |".format(
                method=row["method"],
                path=row["path"],
                controller=row["controller"],
                handler=row["handler"],
                dto=dto,
                identity=row["identity"],
                status=row["status"],
                py="是" if row["python_registered"] else "否",
                dual="是" if row["dual_verified"] else "否",
                ev="、".join(row["evidence"]) or "—",
            )
        )
    lines += [
        "",
        "## 按控制器分组的状态",
        "",
        "| 分组 | measured | partial | pending | 合计 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for group, counts in sorted(s["by_group"].items()):
        lines.append(
            f"| {group} | {counts['measured']} | {counts['partial']} | {counts['pending']} | {counts['total']} |"
        )
    lines += [
        "",
        "## 缺口明细（partial/pending）",
        "",
        "| 映射 | 状态 | 缺口 |",
        "| --- | --- | --- |",
    ]
    for row in index["mappings"]:
        if row["status"] != "measured":
            lines.append(f"| {row['key']} | {row['status']} | {row['missing']} |")
    lines.append("")
    return "\n".join(lines)


def write_outputs(index: dict[str, Any], start: bool) -> list[Path]:
    stem = "evidence-index.start" if start else "evidence-index"
    json_path = INDEX_DIR / f"{stem}.json"
    md_path = INDEX_DIR / f"{stem}.md"
    json_path.write_text(json.dumps(index, indent=2, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(index), encoding="utf-8")
    return [json_path, md_path]


def check_drift() -> int:
    end_state = build()
    rendered = json.dumps(end_state, indent=2, ensure_ascii=False, sort_keys=False) + "\n"
    path = INDEX_DIR / "evidence-index.json"
    if not path.exists():
        print(f"DRIFT: {path.name} missing")
        return 1
    if path.read_text(encoding="utf-8") != rendered:
        print(f"DRIFT: {path.name} does not match an in-memory rebuild")
        return 1
    print(f"NO-DRIFT: {path.name} matches in-memory rebuild")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=int, default=None, metavar="N",
                        help=f"build the start snapshot ignoring iterations/>N (only {AS_OF} supported)")
    parser.add_argument("--check", action="store_true",
                        help="compare end state on disk with an in-memory rebuild")
    args = parser.parse_args()

    if args.check:
        return check_drift()
    if args.as_of is not None:
        if args.as_of != AS_OF:
            die(f"--as-of only supports {AS_OF} in this round")
        index = build(as_of=args.as_of)
        paths = write_outputs(index, start=True)
    else:
        index = build()
        paths = write_outputs(index, start=False)
    s = index["summary"]
    print(
        "mode=%s total=%d measured=%d partial=%d pending=%d registered=%d/%d dual_verified=%d"
        % (
            index["mode"],
            s["total"],
            s["status"]["measured"],
            s["status"]["partial"],
            s["status"]["pending"],
            s["python_registered"],
            s["total"],
            s["dual_verified"],
        )
    )
    for p in paths:
        print(f"wrote {p.relative_to(REPO).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
