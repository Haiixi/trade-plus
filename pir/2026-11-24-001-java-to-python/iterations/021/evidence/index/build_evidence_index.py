"""Build the per-mapping evidence index for the 100 Java HTTP mappings (round 21).

Usage (from the repository root):
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/021/evidence/index/build_evidence_index.py \
        [--as-of 19|20] [--check]

Snapshot semantics (round 21): the start snapshot is as-of 20 (every
iterations/021-and-later evidence is ignored), the end state is as-of 21;
``--as-of 19`` and ``--as-of 20`` stay available so the round 19/20 states
remain reproducible with the same tool.

Round 21 fixes relative to the round 20 version (review P1 x2):

  * fix 1 (missing backend kinds still judged dual): a pointer-mode entry's
    per-mapping gate now REQUIRES every backend kind declared in
    ``result_read.require_backend_kinds`` to have an instance in the results.
    When a required kind has no instance, when ``replayed_on`` names an
    instance that does not exist (phantom), when ``backends`` is missing so
    only the java fallback exists, or when an instance has no step/passed
    assertion for the mapping, the gate for that mapping is FALSE with the
    reason recorded.  The real, present side keeps its own observations: a
    java-only entry (require ["java"]) keeps supporting ``measured`` while a
    dual entry (require ["java","python"]) no longer supports
    ``dual_verified`` from java-only results.  Builder and checker agree.
  * fix 2 (another route's scenario inside the same script): a
    ``mapping_support`` scenario may only support a mapping when its OWN
    markers anchor back to the script that produced them and that anchor
    scope actually issues the declared METHOD /full/path.  The chain is
    mechanical: marker text -> string-literal chunks of the script scope
    (>=5 chars, letter-bearing, containing a non-word character) whose
    enclosing def is a REQUEST-BEARING scope -> the (method, path) pairs each
    candidate scope issues (path occurrence + verb evidence + a bounded
    def-closure over the script's own scope files, module-load aliases
    included, arbitrary attributes never resolved) -> the scenario may only
    support mappings in the INTERSECTION of the candidates' request sets.
    The checkpoint input-matrix scenario therefore keeps supporting
    /checkpoints (its anchors reach only checkpoint requests) while the same
    scenario claimed for /candles is rejected.  The support cell records the
    anchors, the attributable request set and every marker's record lines
    (with a java/python/joint side tag) so each end's actual record is
    traceable.

Everything else (per-mapping (a)(b)(c), script-request location, generalized
stable pointers, response extraction, register grading) is carried over from
round 20 unchanged.  The checker (check_evidence_index.py) re-derives all of
it with its own code and must never share this judgment code path.

The collector module from the batch root is loaded via importlib and only its
``parse_controller`` function is reused; ``main()`` is never called. The
inventory file's SHA-256 is asserted before loading so a silently changed
contract fails fast.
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
INDEX_DIR = BATCH / "iterations/021/evidence/index"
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
EXPECTED_REGISTERED = 32
EXPECTED_BACKLOG = 68
END_AS_OF = 21  # end state; register entries of iterations <= 21 are visible
AS_OF = 20  # start snapshot ignores iterations/021 and later

# Stable pointers (phase 2): each pointer-mode register entry carries its own
# record path; the gate reads the pointer next to that record. The demoted
# 018/019 baselines keep their pointers for traceability, and the as-of-19
# snapshot still evaluates ev-019 under its superseded replay form.
ENGINE_POINTER_019 = "iterations/019/evidence/java-baseline/latest.json"
ENGINE_POINTER_020 = "iterations/020/evidence/java-baseline/latest.json"
MARKETDATA_POINTER_020 = "iterations/020/evidence/marketdata-read/latest.json"
ENGINE_BASELINE_ID_020 = "ev-020-java-baseline"
MARKETDATA_JAVA_ID = "ev-020-marketdata-read-java"
MARKETDATA_DUAL_ID = "ev-020-marketdata-read-dual"
CANDLES_POINTER_021 = "iterations/021/evidence/marketdata-candles/latest.json"
CANDLES_JAVA_ID_021 = "ev-021-marketdata-candles-java"
CANDLES_DUAL_ID_021 = "ev-021-marketdata-candles-dual"
DEAD_BASELINE_EVIDENCE_ID = "ev-018-java-baseline"
DEAD_BASELINE_IDS = {"ev-018-java-baseline", "ev-019-java-baseline"}
DEAD_BASELINE_POINTERS = {
    "ev-018-java-baseline": "iterations/018/evidence/java-baseline/latest.json",
    "ev-019-java-baseline": ENGINE_POINTER_019,
}
SAMPLES_FILENAME = "samples.redacted.json"
BACKEND_KINDS = ("java", "python")
SUPERSEDED_SPLIT = 20  # snapshots with as_of < 20 evaluate ev-019 pre-demotion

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
# tradepulse_runtime localization (round 19, kept): never silently import the
# sender workspace through a copied venv's editable-install finder.
# ---------------------------------------------------------------------------

def localize_runtime_package() -> "tuple[str, Any, Any]":
    """Put this checkout's runtime/python first on sys.path and assert that
    ``tradepulse_runtime`` resolves inside REPO."""
    sys.path.insert(0, str(REPO / "runtime/python"))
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


def rescan_java(parse_controller) -> "tuple[list[dict[str, Any]], str]":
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
# response DTO extraction (round 19, kept)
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
    """Mechanically derive {dto, fields, shape} from the controller return type."""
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


# ---------------------------------------------------------------------------
# nested record claims (round 20, review P1: apiSymbol -> symbol)
# ---------------------------------------------------------------------------

def _balanced(text: str, start: int, open_ch: str, close_ch: str) -> int | None:
    """End index (exclusive) of the balanced block starting at ``start``
    (which points AT ``open_ch``), or None."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    return None


def claim_violations(text: str, records: dict[str, dict[str, Any]]) -> "list[str]":
    """Every ``Name{…}`` / ``Name(…)`` whose Name is a known Java record may
    only list top-level identifiers that are real components of that record.
    Nested declarations (``X{items:[Y(f1,…)]}``) are covered because every
    position is scanned independently. Returns a list of problem strings."""
    problems: list[str] = []
    for m in re.finditer(r"\b([A-Z][A-Za-z0-9_]*)\s*\{", text):
        comps, _entry = record_components(m.group(1), records)
        if comps is None:
            continue
        end = _balanced(text, m.end() - 1, "{", "}")
        if end is None:
            continue
        inner = text[m.end():end - 1]
        comp_set = set(comps)
        for tok in split_top_level(inner):
            ident = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", tok)
            if ident and ident.group(1) not in comp_set:
                problems.append(
                    f"claims {ident.group(1)!r} in {m.group(1)}{{…}} but "
                    f"{m.group(1)} components are {comps}")
    for m in re.finditer(r"\b([A-Z][A-Za-z0-9_]*)\s*\(", text):
        comps, _entry = record_components(m.group(1), records)
        if comps is None:
            continue
        end = _balanced(text, m.end() - 1, "(", ")")
        if end is None:
            continue
        inner = text[m.end():end - 1]
        comp_set = set(comps)
        for tok in split_top_level(inner):
            ident = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", tok)
            if ident and ident.group(1) not in comp_set:
                problems.append(
                    f"claims {ident.group(1)!r} in {m.group(1)}(…) but "
                    f"{m.group(1)} components are {comps}")
    return problems


def check_field_claims(key: str, text: str, records: dict[str, dict[str, Any]]) -> None:
    problems = claim_violations(text, records)
    if problems:
        die(f"{key}: " + "; ".join(problems[:3]))


# ---------------------------------------------------------------------------
# real-response sample cross-check (round 20, review P1)
# ---------------------------------------------------------------------------

def _pointer_field_names(pointer_rel: str) -> "dict[str, set[str]]":
    """mapping key -> set of every field name appearing in the REAL response
    (and request) bodies recorded in a pointer run's samples; empty when the
    pointer or the samples file is not resolvable."""
    pointer_path = resolve_record_path(pointer_rel)
    if not pointer_path.is_file():
        return {}
    try:
        latest = json.loads(pointer_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    results_rel = str(latest.get("results", ""))
    results_path = pointer_path.parent / results_rel if results_rel else None
    if results_path is None or not results_path.exists():
        return {}
    samples_path = results_path.parent / SAMPLES_FILENAME
    if not samples_path.exists():
        return {}
    try:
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


def baseline_samples(gates: "dict[str, dict[str, Any]]") -> "dict[str, set[str]] | None":
    """Merge the real-sample field names of every visible pointer entry's run
    (as-of 19: the superseded 019 pointer; as-of 20: the 020 engine and
    marketdata pointers)."""
    merged: "dict[str, set[str]]" = {}
    seen_pointers: "set[str]" = set()
    for detail in gates.values():
        pointer_rel = str(detail.get("pointer", ""))
        if not pointer_rel or pointer_rel in seen_pointers:
            continue
        seen_pointers.add(pointer_rel)
        for key, names in _pointer_field_names(pointer_rel).items():
            merged.setdefault(key, set()).update(names)
    return merged or None


def check_sample_fields(key: str, text: str, records: dict[str, dict[str, Any]],
                        samples: "dict[str, set[str]] | None") -> None:
    """Every component identifier claimed via ``Record(…)/Record{…}`` in the
    annotation text must also appear in the REAL recorded bodies of this
    mapping (when samples exist for it). A fabricated field name cannot pass
    merely by matching a different record's components."""
    if samples is None or key not in samples:
        return
    field_names = samples[key]
    for m in re.finditer(r"\b([A-Z][A-Za-z0-9_]*)\s*[(\{]", text):
        comps, _entry = record_components(m.group(1), records)
        if comps is None:
            continue
        open_ch = text[m.end() - 1]
        close_ch = ")" if open_ch == "(" else "}"
        end = _balanced(text, m.end() - 1, open_ch, close_ch)
        if end is None:
            continue
        inner = text[m.end():end - 1]
        for tok in split_top_level(inner):
            ident = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", tok)
            if ident and ident.group(1) in set(comps) and ident.group(1) not in field_names:
                die(f"{key}: text claims {m.group(1)}.{ident.group(1)} but the field name "
                    f"never appears in the recorded real bodies of this mapping "
                    f"(samples {SAMPLES_FILENAME})")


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


def classify_param(param: str) -> "tuple[str | None, str]":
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
# evidence register grading (round 20: per-mapping (a)(b)(c))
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


def effective_entry(entry: dict[str, Any], as_of: int) -> dict[str, Any]:
    """Snapshot-applicable form of a register entry.  A demoted baseline
    (``demoted_in_iteration`` + ``superseded_replay_form``) is evaluated under
    its pre-demotion replay form in snapshots with ``as_of`` below the
    demotion iteration (the as-of-19 start keeps gating ev-019 on the 019
    pointer), and under the current demoted form otherwise.  前后版本及其适用
    范围：两个形态都保留在登记库条目内。"""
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


def read_record_files(entry: dict[str, Any]) -> "tuple[list[str], list[str | None]]":
    record = [str(r) for r in entry.get("record", [])]
    return record, [resolve_record_path(r) if r else None for r in record]


def script_usable(entry: dict[str, Any]) -> "tuple[bool, str]":
    """Rule (a): a replay entry must declare a script whose file exists and is
    non-empty. Pointer entries need their replay driver on disk as well."""
    script = entry.get("script")
    if not script or not str(script).strip():
        return False, "replay entry declares no script"
    path = resolve_record_path(str(script))
    if not path.exists():
        return False, f"script missing: {script}"
    if path.stat().st_size == 0:
        return False, f"script is an empty file: {script}"
    return True, ""


# ---------------------------------------------------------------------------
# round 20 phase 2: the replay script must mechanically request the declared
# METHOD /full/path (review P1: the declaration needs a real run behind it).
# ---------------------------------------------------------------------------

_SCRIPT_STR = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'')
_SCRIPT_IMPORT = re.compile(r"^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)
_SCRIPT_CONST = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
    r"(\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*')\s*(?:#.*)?$", re.M)
_COMBINED_KEY = re.compile(r"^(GET|POST|PUT|PATCH|DELETE) (/\S+)$")
_MAX_SCOPE_FILES = 40


def _script_scope(script_path: Path) -> "list[tuple[str, str]]":
    """The script plus, deterministically, (a) modules imported from its own
    directory and (b) ``*.py`` path literals it loads dynamically (runpy /
    importlib), resolved against the script's own directory, its first three
    parents, the batch ``iterations/`` root and the batch root. Ordered,
    bounded, and never reaching into installed packages (tradepulse_runtime
    stays out of scope, so router decorators cannot fake a request)."""
    ordered: "list[tuple[str, str]]" = []
    visited: "set[str]" = set()
    queue = [script_path.resolve()]
    while queue:
        current = queue.pop(0)
        key = str(current)
        if key in visited or not current.is_file() or current.stat().st_size == 0:
            continue
        visited.add(key)
        try:
            text = current.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        ordered.append((key, text))
        if len(visited) >= _MAX_SCOPE_FILES:
            continue
        for name in _SCRIPT_IMPORT.findall(text):
            candidate = current.parent / (name.split(".")[0] + ".py")
            if candidate.is_file():
                queue.append(candidate)
        for lit in _SCRIPT_STR.finditer(text):
            value = lit.group(0)[1:-1]
            if not value.endswith(".py"):
                continue
            bases = [current.parent]
            if "/" in value and not value.startswith(("http", "/")):
                bases += list(current.parents)[1:4]
                bases += [BATCH / "iterations", BATCH]
            for base in bases:
                candidate = base / value
                if candidate.is_file():
                    queue.append(candidate)
                    break
    return ordered


def _script_constants(files: "list[tuple[str, str]]") -> "dict[str, set]":
    """NAME -> {(method|None, path)} for module-level ``NAME = "…"`` string
    constants that look like API paths (optionally ``METHOD /path``)."""
    constants: "dict[str, set]" = {}
    for _path, text in files:
        for match in _SCRIPT_CONST.finditer(text):
            name, raw = match.group(1), match.group(2)
            value = raw[1:-1]
            if not value.startswith("/") or value.startswith("//"):
                continue
            if "/api/v1/" not in value and "/internal/v1/" not in value:
                continue
            combined = _COMBINED_KEY.match(value)
            if combined:
                constants.setdefault(name, set()).add((combined.group(1), combined.group(2)))
            else:
                constants.setdefault(name, set()).add((None, value.split("?", 1)[0]))
    return constants


def _path_occurrences(text: str, path: str,
                      constants: "dict[str, set]") -> "list[tuple[int, int, str]]":
    """Occurrences of ``path`` as a string literal (segment-bounded; a query
    string or f-string/concatenation tail may follow; a URL origin like
    ``http://host:8086`` may precede) or via a constant name that resolves to
    it (qualified ``module.NAME`` allowed)."""
    found: "list[tuple[int, int, str]]" = []
    for match in re.finditer(re.escape(path) + r"(?![A-Za-z0-9_./-])", text):
        start = match.start()
        previous = text[start - 1] if start else ""
        if previous and (previous.isalnum() or previous in "_./-") \
                and "://" not in text[max(0, start - 24):start]:
            continue
        found.append((start, match.end(), "path literal"))
    for name, entries in constants.items():
        if not any(entry_path == path for _m, entry_path in entries):
            continue
        for match in re.finditer(r"(?<![A-Za-z0-9_])(?:[A-Za-z_]\w*\.)?" + name
                                 + r"(?![A-Za-z0-9_])", text):
            found.append((match.start(), match.end(), f"constant {name}"))
    return found


def _line_span(text: str, index: int) -> "tuple[int, int]":
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    return start, len(text) if end < 0 else end


def _statement_bounds(text: str, index: int) -> "tuple[int, int]":
    """The logical statement containing ``index``: walk backwards over
    continuation lines (previous line ends with an opener/comma) and forward
    until parenthesis balance closes. Verb evidence may only come from inside
    these bounds — never from unrelated neighbouring calls."""
    line_start, _line_end = _line_span(text, index)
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


def _has_method_call(chunk: str, method: str) -> bool:
    # httpx/requests-style calls are lowercase (.post) while mapping keys carry
    # the uppercase verb — match either spelling.
    return re.search(r"\.\s*" + method + r"\s*\(", chunk, re.I) is not None


def _strict_client_call(chunk: str, method: str) -> bool:
    return re.search(r"(?:client|httpx|requests|session|self)\s*\.\s*" + method + r"\s*\(",
                     chunk, re.I) is not None


def _helper_block(text: str, def_match_start: int) -> "str | None":
    """Indented body of a ``def name(…):`` block (capped at 80 lines)."""
    header_start = text.rfind("\n", 0, def_match_start) + 1
    header_end = text.find("\n", def_match_start)
    header_end = len(text) if header_end < 0 else header_end
    indent = len(text[header_start:header_end]) - len(text[header_start:header_end].lstrip())
    body_lines: "list[str]" = []
    position = header_end + 1
    while position < len(text) and len(body_lines) < 80:
        line_end = text.find("\n", position)
        line_end = len(text) if line_end < 0 else line_end
        line = text[position:line_end]
        if line.strip() and (len(line) - len(line.lstrip())) <= indent:
            break
        body_lines.append(line)
        position = line_end + 1
    return "\n".join(body_lines) if body_lines else None


def _helper_carries_verb(files: "list[tuple[str, str]]", callee: str, method: str) -> bool:
    if not callee:
        return False
    definition = re.compile(r"^def\s+" + re.escape(callee) + r"\s*\(", re.M)
    for _path, text in files:
        match = definition.search(text)
        if match is None:
            continue
        body = _helper_block(text, match.start())
        if body is not None and (_has_method_call(body, method)
                                 or re.search(r"['\"]" + method + r"['\"]", body, re.I)):
            return True
    # helpers named after the verb (raw_post, post_json, get_json, …)
    return re.search(r"(?:^|_)" + method.lower() + r"(?:_|$)", callee, re.I) is not None


def _verb_evidence(files: "list[tuple[str, str]]", file_index: int, start: int,
                   method: str, occurrence_kind: str,
                   constants: "dict[str, set]") -> "str | None":
    """The method must be mechanically tied to this occurrence's OWN statement:
    a ``.<method>(`` call inside the statement, the method as a quoted string
    argument in the statement, a strict client call in the statement, a callee
    of the statement that itself issues the method (raw_post / post_json /
    get_json style), or a combined ``METHOD /path`` constant occurrence."""
    if occurrence_kind.startswith("constant "):
        name = occurrence_kind.split(" ", 1)[1]
        if any(entry_method == method for entry_method, _p in constants.get(name, set())):
            return f"combined '{method} {name}' mapping constant"
    _path, text = files[file_index]
    statement_start, statement_end = _statement_bounds(text, start)
    statement = text[statement_start:statement_end]
    line_start, line_end = _line_span(text, start)
    line = text[line_start:line_end]
    if _has_method_call(statement, method):
        return f".{method.lower()}( within the occurrence statement"
    if re.search(r"['\"]" + method + r"['\"]", statement, re.I):
        return f"'{method}' literal in the occurrence statement"
    if _strict_client_call(statement, method):
        return f"client .{method.lower()}( within the occurrence statement"
    candidates: "list[str]" = []
    for match in re.finditer(r"([A-Za-z_][A-Za-z0-9_.]*)\s*\(", statement):
        name = match.group(1)
        if name.split(".")[-1] in ("if", "for", "while", "with", "print", "sorted",
                                   "set", "range", "open", "enumerate"):
            continue
        if name not in candidates:
            candidates.append(name)
        if len(candidates) >= 6:
            break
    for callee in candidates:
        stripped = callee.split(".")[-1]
        if stripped == method:
            continue
        if _helper_carries_verb(files, stripped, method):
            return f"helper {callee}() issues .{method.lower()}("
    return None


def locate_script_request(entry: dict[str, Any], mapping_key: str,
                          detailed: bool = False) -> "tuple[bool, str, str]":
    """Mechanically verify the entry's replay script issues an HTTP request
    with this exact verb to this exact full path (rule (b) strengthened).
    Returns (found, reason, location)."""
    usable, why = script_usable(entry)
    if not usable:
        return False, f"script unusable ({why})", ""
    combined = _COMBINED_KEY.match(mapping_key)
    if combined is None:
        return False, f"mapping key {mapping_key!r} is not METHOD /path", ""
    method, path = combined.group(1), combined.group(2)
    files = _script_scope(resolve_record_path(str(entry["script"])))
    if not files:
        return False, "script scope empty", ""
    constants = _script_constants(files)
    for file_index in range(len(files)):
        text = files[file_index][1]
        for start, _end, kind in _path_occurrences(text, path, constants):
            evidence = _verb_evidence(files, file_index, start, method, kind, constants)
            if evidence is not None:
                rel = files[file_index][0]
                try:
                    rel = Path(rel).relative_to(REPO).as_posix()
                except ValueError:
                    pass
                line = text.count("\n", 0, start) + 1
                location = f"{rel}:{line} ({kind}; {evidence})"
                return True, f"{method} {path} requested ({kind}; {evidence})", location
    return False, f"script never requests {mapping_key}", ""


def script_requests_mapping(entry: dict[str, Any], mapping_key: str) -> "tuple[bool, str]":
    found, reason, _location = locate_script_request(entry, mapping_key)
    return found, reason


# ---------------------------------------------------------------------------
# round 21 fix 2: scenario attribution.  A mapping_support scenario may only
# support a mapping when the script scope that EMITS the scenario's markers
# also issues that exact METHOD /full/path.  Chain: marker text -> literal
# chunks of the scope files -> enclosing request-bearing def -> the (method,
# path) pairs that scope issues (own statement-level verb/path evidence plus a
# bounded def-closure) -> the scenario may only support mappings in the
# intersection over all candidate scopes.  Deterministic output only.
# ---------------------------------------------------------------------------

_ATTR_LITERAL = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'')
_ATTR_PLACEHOLDER = re.compile(r"\{[^{}]*\}")
_ATTR_DEF = re.compile(r"^([ \t]*)(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", re.M)
_ATTR_MIN_CHUNK = 5
_ATTR_CHUNK_LETTER = re.compile(r"[A-Za-z]")
_ATTR_CHUNK_PUNCT = re.compile(r"[^A-Za-z0-9_]")
_ATTR_ALIAS_IMPORT = re.compile(r"^\s*import\s+[.\w]+\s+as\s+([A-Za-z_]\w*)", re.M)
_ATTR_ALIAS_LOAD = re.compile(
    r"^\s*([A-Za-z_]\w*)\s*=\s*(?:[\w.]*\.)?"
    r"(?:module_from_spec|import_module|run_path|__import__)\s*\(", re.M)
_ATTR_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
_ATTR_MAX_SCOPES = 60
_ATTR_SCOPE_CACHE: "dict[str, dict[str, Any]]" = {}
_ATTR_ALIASES: "dict[str, int]" = {}  # of the script currently being judged


def _attr_literal_chunks(text: str) -> "list[tuple[str, int]]":
    """(chunk, file position) for every emit-able fragment of every single-line
    string literal: >= _ATTR_MIN_CHUNK chars, letter-bearing, and carrying at
    least one non-word character (message text, not a bare payload token)."""
    out: "list[tuple[str, int]]" = []
    for match in _ATTR_LITERAL.finditer(text):
        raw = match.group(0)[1:-1]
        base = match.start() + 1
        cursor = 0
        spans: "list[tuple[int, int]]" = []
        for pm in _ATTR_PLACEHOLDER.finditer(raw):
            spans.append((cursor, pm.start()))
            cursor = pm.end()
        spans.append((cursor, len(raw)))
        for start, end in spans:
            piece = raw[start:end]
            if len(piece) >= _ATTR_MIN_CHUNK and _ATTR_CHUNK_LETTER.search(piece) \
                    and _ATTR_CHUNK_PUNCT.search(piece):
                out.append((piece, base + start))
    return out


def _attr_def_spans(text: str) -> "list[tuple[int, int, str]]":
    """(start, end, name) of every def block, nested and async included.  The
    block starts after the signature's closing colon (multi-line parameter
    lists are skipped via paren depth) and ends at the first non-blank line
    dedented to the def line's indent or below."""
    spans: "list[tuple[int, int, str]]" = []
    for m in _ATTR_DEF.finditer(text):
        header_start = text.rfind("\n", 0, m.start()) + 1
        header_end = text.find("\n", m.start())
        header_end = len(text) if header_end < 0 else header_end
        line = text[header_start:header_end]
        indent = len(line) - len(line.lstrip())
        depth = 0
        sig_end = None
        i = m.end() - 1
        while i < len(text):
            ch = text[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == ":" and depth <= 0:
                sig_end = i
                break
            elif ch == "\n" and depth <= 0:
                break
            i += 1
        if sig_end is None:
            continue
        pos = text.find("\n", sig_end) + 1
        end = len(text)
        while pos < len(text):
            nl = text.find("\n", pos)
            nl = len(text) if nl < 0 else nl
            body_line = text[pos:nl]
            if body_line.strip() and (len(body_line) - len(body_line.lstrip())) <= indent:
                end = pos
                break
            pos = nl + 1
        spans.append((m.start(), end, m.group(2)))
    return spans


def _attr_enclosing_scope(files: "list[tuple[str, str]]", file_index: int,
                          position: int) -> "tuple[str, int, int, int, str]":
    """Innermost def span covering ``position``; module scope otherwise."""
    text = files[file_index][1]
    best: "tuple[int, int, str] | None" = None
    for start, end, name in _attr_def_spans(text):
        if start <= position < end and (best is None or start > best[0]):
            best = (start, end, name)
    if best is None:
        return ("module", file_index, 0, len(text), "")
    return ("def", file_index, best[0], best[1], best[2])


def _attr_scope_key(scope: "tuple[str, int, int, int, str]") -> "tuple[str, int, int, int]":
    return (scope[0], scope[1], scope[2], scope[3])


def _attr_scope_label(files: "list[tuple[str, str]]", scope: "tuple[str, int, int, int, str]") -> str:
    _kind, file_index, start, _end, name = scope
    text = files[file_index][1]
    line = text.count("\n", 0, start) + 1
    rel = files[file_index][0]
    try:
        rel = Path(rel).resolve().relative_to(REPO).as_posix()
    except (ValueError, OSError):
        pass
    if scope[0] == "def":
        return f"{rel}:{line} def {name}"
    return f"{rel}:{line} module"


def _attr_module_aliases(files: "list[tuple[str, str]]") -> "dict[str, int]":
    """alias -> index of the file binding it (``import x as y`` or
    ``y = importlib.../runpy.run_path(...)``)."""
    out: "dict[str, int]" = {}
    for file_index, (_p, text) in enumerate(files):
        for m in _ATTR_ALIAS_IMPORT.finditer(text):
            out.setdefault(m.group(1), file_index)
        for m in _ATTR_ALIAS_LOAD.finditer(text):
            out.setdefault(m.group(1), file_index)
    return out


def _attr_span_callees(files: "list[tuple[str, str]]",
                       scope: "tuple[str, int, int, int, str]") -> "list[tuple[str, str]]":
    """(alias, name) callees of the span.  A bare name may resolve to any
    module-level def; a qualified alias.name resolves only when the alias is a
    known module-load alias — an attribute of an arbitrary object is never
    resolved (``client.post`` cannot become a module function ``post``)."""
    _kind, file_index, start, end, _name = scope
    text = files[file_index][1][start:end]
    seen: "list[tuple[str, str]]" = []
    for m in re.finditer(r"(?:([A-Za-z_]\w*)\.)?([A-Za-z_]\w*)\s*\(", text):
        alias, name = m.group(1) or "", m.group(2)
        if name in ("if", "for", "while", "with", "print", "sorted", "set",
                    "range", "open", "enumerate", "def", "lambda", "list",
                    "dict", "str", "int", "float", "bool", "tuple"):
            continue
        if alias and alias not in _ATTR_ALIASES:
            continue
        entry = (alias, name)
        if entry not in seen:
            seen.append(entry)
    return seen


def _attr_resolve_def(files: "list[tuple[str, str]]", name: str,
                      self_key: "tuple[str, int, int, int]", alias: str = ""
                      ) -> "tuple[str, int, int, int, str] | None":
    if alias:
        binder = _ATTR_ALIASES.get(alias)
        order = [fi for fi in range(len(files)) if fi != binder]
    else:
        order = list(range(len(files)))
    pattern = re.compile(r"^[ \t]*(?:async\s+)?def\s+" + re.escape(name) + r"\s*\(", re.M)
    for file_index in order:
        m = pattern.search(files[file_index][1])
        if m is None:
            continue
        scope = _attr_enclosing_scope(files, file_index, m.start())
        if _attr_scope_key(scope) == self_key:
            return None
        return scope
    return None


def _attr_path_universe(files: "list[tuple[str, str]]") -> "set[str]":
    """Every API path literal (or combined METHOD /path value) in the scope."""
    values: "set[str]" = set()
    for _p, text in files:
        for match in _ATTR_LITERAL.finditer(text):
            value = match.group(0)[1:-1]
            if value.startswith(("/api/v1/", "/internal/v1/")):
                values.add(value.split("?", 1)[0])
            split = _COMBINED_KEY.match(value)
            if split:
                values.add(split.group(2))
    return values


def _attr_direct_pairs(files: "list[tuple[str, str]]",
                       scope: "tuple[str, int, int, int, str]",
                       constants: "dict[str, set]", universe: "set[str]") -> "set[tuple[str, str]]":
    _kind, file_index, start, end, _name = scope
    text = files[file_index][1]
    pairs: "set[tuple[str, str]]" = set()
    for path in sorted(universe):
        for occ_start, _occ_end, kind in _path_occurrences(text, path, constants):
            if not (start <= occ_start < end):
                continue
            for method in _ATTR_METHODS:
                if _verb_evidence(files, file_index, occ_start, method, kind, constants) is not None:
                    pairs.add((method, path))
                    break
    return pairs


def _attr_closure_requests(files: "list[tuple[str, str]]",
                           scope: "tuple[str, int, int, int, str]",
                           constants: "dict[str, set]", universe: "set[str]") -> "set[tuple[str, str]]":
    key = _attr_scope_key(scope)
    visited = {key}
    stack = [scope]
    pairs: "set[tuple[str, str]]" = set()
    while stack and len(visited) <= _ATTR_MAX_SCOPES:
        current = stack.pop()
        pairs |= _attr_direct_pairs(files, current, constants, universe)
        for alias, name in _attr_span_callees(files, current):
            target = _attr_resolve_def(files, name, _attr_scope_key(current), alias)
            if target is None:
                continue
            target_key = _attr_scope_key(target)
            if target_key not in visited:
                visited.add(target_key)
                stack.append(target)
    return pairs


def _attr_scope_state(entry: dict[str, Any]) -> "dict[str, Any]":
    """Per-script cache: scope files, constants, aliases, universe and the
    chunk/def-span tables plus a requests cache per scope key."""
    script = str(entry.get("script") or "")
    state = _ATTR_SCOPE_CACHE.get(script)
    if state is not None:
        _ATTR_ALIASES.clear()
        _ATTR_ALIASES.update(state["aliases"])
        return state
    files = _script_scope(resolve_record_path(script))
    constants = _script_constants(files)
    aliases = _attr_module_aliases(files)
    _ATTR_ALIASES.clear()
    _ATTR_ALIASES.update(aliases)
    universe = _attr_path_universe(files)
    chunks = [_attr_literal_chunks(text) for _p, text in files]
    spans = [_attr_def_spans(text) for _p, text in files]
    requests: "dict[tuple[str, int, int, int], set[tuple[str, str]]]" = {}
    feeds: "dict[tuple[str, int, int, int], list]" = {}
    state = {"files": files, "constants": constants, "aliases": aliases,
             "universe": universe, "chunks": chunks, "spans": spans,
             "requests": requests, "feeds": feeds}
    _ATTR_SCOPE_CACHE[script] = state
    return state


def _attr_candidate_markers(state: "dict[str, Any]", marker: str
                            ) -> "dict[tuple[str, int, int, int], tuple[tuple[str, int, int, int, str], set, str]]":
    """Request-bearing scopes whose emit fragment is contained in ``marker``;
    keeps the first matching chunk per scope for the evidence output."""
    files = state["files"]
    cand: "dict[tuple[str, int, int, int], tuple[tuple[str, int, int, int, str], set, str]]" = {}
    for file_index in range(len(files)):
        for chunk, position in state["chunks"][file_index]:
            if chunk not in marker:
                continue
            scope = _attr_enclosing_scope(files, file_index, position)
            key = _attr_scope_key(scope)
            if key in cand:
                continue
            requests = state["requests"].get(key)
            if requests is None:
                requests = _attr_closure_requests(files, scope, state["constants"], state["universe"])
                state["requests"][key] = requests
            if requests:
                cand[key] = (scope, requests, chunk)
    return cand


_ATTR_SPECIFIC_MAX = 8  # occurrences across the scope files for a usable
                        # derivation literal (common words never feed)


def _attr_scope_feed_table(state: "dict[str, Any]",
                           scope: "tuple[str, int, int, int, str]"
                           ) -> "list[tuple[str, list[tuple[str, int, int, int, str]]]]":
    """(literal, feeding scopes) pairs for one scope, cached per scope in the
    script's state.  A pair exists for every specific literal of the scope's
    own span (>= _ATTR_MIN_CHUNK chars, letter-bearing, non-word character,
    <= _ATTR_SPECIFIC_MAX occurrences across the scope files) whose
    containing statements call an in-scope def with a non-empty request set.
    Fragment filtering happens per query in _attr_derivation_feeds."""
    key = _attr_scope_key(scope)
    table = state["feeds"].get(key)
    if table is not None:
        return table
    files = state["files"]
    _kind, file_index, start, end, _name = scope
    span = files[file_index][1][start:end]
    table = []
    seen_values: "set[str]" = set()
    no_key = ("stmt", -1, -1, -1, "")
    for m in _ATTR_LITERAL.finditer(span):
        value = m.group(0)[1:-1]
        if value in seen_values:
            continue
        seen_values.add(value)
        # a derivation key may be snake_case (empty_raw) or message text, but
        # never a bare alphanumeric payload word (BINANCE): require one
        # character outside [A-Za-z0-9] (underscore counts).
        if len(value) < _ATTR_MIN_CHUNK or not _ATTR_CHUNK_LETTER.search(value) \
                or not re.search(r"[^A-Za-z0-9]", value):
            continue
        # derivation is intra-file locality: only occurrences in the scope's
        # OWN file feed (the occurrence count cap still spans all files, so a
        # common cross-file word never becomes a derivation literal).
        positions: "list[tuple[int, int]]" = []
        total = 0
        for fi in range(len(files)):
            text = files[fi][1]
            at = text.find(value)
            while at >= 0:
                total += 1
                if fi == file_index:
                    positions.append((fi, at))
                at = text.find(value, at + len(value))
        if not positions or total > _ATTR_SPECIFIC_MAX:
            continue
        feed_scopes: "list[tuple[str, int, int, int, str]]" = []
        seen_scopes: "set[tuple[str, int, int, int]]" = set()

        def _record_feed(target: "tuple[str, int, int, int, str]") -> None:
            tkey = _attr_scope_key(target)
            if tkey in seen_scopes:
                return
            seen_scopes.add(tkey)
            requests = state["requests"].get(tkey)
            if requests is None:
                requests = _attr_closure_requests(files, target, state["constants"], state["universe"])
                state["requests"][tkey] = requests
            if requests:
                feed_scopes.append(target)

        for fi, at in positions:
            text = files[fi][1]
            # the data behind the literal flows through the statement's OWN
            # scope as well: the observation helpers whose statements carry
            # the literal bound what the summary can attest (e.g. round 15's
            # parity tags in main() derive from client_flow observations).
            _record_feed(_attr_enclosing_scope(files, fi, at))
            stmt_start, stmt_end = _statement_bounds(text, at)
            stmt_scope = ("stmt", fi, stmt_start, stmt_end, "")
            for alias, name in _attr_span_callees(files, stmt_scope):
                target = _attr_resolve_def(files, name, no_key, alias)
                if target is not None:
                    _record_feed(target)
        if feed_scopes:
            table.append((value, feed_scopes))
    state["feeds"][key] = table
    return table


def _attr_derivation_feeds(state: "dict[str, Any]", scope: "tuple[str, int, int, int, str]",
                           fragment: str) -> "list[tuple[str, int, int, int, str]]":
    """Scopes that FEED the candidate scope's summary emit: the scope's cached
    feed table minus every literal containing the queried fragment.  E.g. the
    round 16 matrix parity summary derives from ``answers...["input matrix"]``,
    and the statement assigning that key calls ``run_matrix`` — so the
    summary marker may only attest what run_matrix actually requested."""
    feeds: "list[tuple[str, int, int, int, str]]" = []
    seen_scopes: "set[tuple[str, int, int, int]]" = set()
    for value, feed_scopes in _attr_scope_feed_table(state, scope):
        if fragment in value:
            continue
        for target in feed_scopes:
            tkey = _attr_scope_key(target)
            if tkey not in seen_scopes:
                seen_scopes.add(tkey)
                feeds.append(target)
    return feeds


def scenario_attribution(entry: dict[str, Any], scenario: dict[str, Any],
                         mapping_key: str, record_hits: "dict[str, list[str]]"
                         ) -> "tuple[bool, str, dict[str, Any]]":
    """Fix 2 rule: (ok, reason, evidence) for one scenario claimed for
    ``mapping_key``.  ``record_hits`` maps marker -> located ``rel:line`` hits
    (rule (c) output); the attribution only runs on locatable scenarios.  The
    scenario supports the mapping only when the candidate scopes (every
    marker's anchors plus their derivation feeds — no positional condition)
    attribute EXACTLY this one mapping; a wide anchor (several mappings) or a
    wrong single one voids the claim for every mapping.  The verdict is
    invariant under marker order and duplicates."""
    state = _attr_scope_state(entry)
    markers = [str(m) for m in scenario.get("require_all", []) if str(m).strip()]
    side_of = {"java": [], "python": [], "joint": []}
    for marker in markers:
        if re.search(r"\bjava\b", marker):
            side_of["java"].append(marker)
        elif re.search(r"\bpython\b", marker):
            side_of["python"].append(marker)
        else:
            side_of["joint"].append(marker)
    evidence: dict[str, Any] = {"mapping": mapping_key, "scenario": str(scenario.get("id", "")),
                                "requests": [], "anchors": [], "markers": []}
    for marker in markers:
        evidence["markers"].append({
            "marker": marker,
            "side": "java" if marker in side_of["java"] else
                    ("python" if marker in side_of["python"] else "joint"),
            "hits": list(record_hits.get(marker, [])),
        })
    candidates: "dict[tuple[str, int, int, int], dict[str, Any]]" = {}
    for marker in dict.fromkeys(markers):
        # every marker contributes its candidate scopes and fragments; the
        # union (and hence the verdict) is invariant under marker order and
        # duplicates — no positional condition anywhere in this chain.
        for key, (scope, requests, fragment) in _attr_candidate_markers(state, marker).items():
            slot = candidates.get(key)
            if slot is None:
                candidates[key] = {"scope": scope, "requests": requests, "fragments": [fragment]}
            elif fragment not in slot["fragments"]:
                slot["fragments"].append(fragment)
    for slot in list(candidates.values()):
        # derivation feeds narrow what each anchored scope can attest, for
        # EVERY candidate and fragment (round 21 rework: the matrix parity
        # summary derives from the matrix observation scope, not from the
        # whole main()); feeds without requests are ignored upstream.
        for fragment in sorted(slot["fragments"]):
            for feed in _attr_derivation_feeds(state, slot["scope"], fragment):
                fkey = _attr_scope_key(feed)
                if fkey not in candidates:
                    candidates[fkey] = {"scope": feed,
                                        "requests": state["requests"][fkey],
                                        "fragments": []}
    if not candidates:
        return False, (f"attribution check: scenario {scenario.get('id')!r} has no marker "
                       f"anchor in any request-bearing scope of the script"), evidence
    request_sets = [slot["requests"] for slot in candidates.values()]
    attributable = set.intersection(*request_sets)
    keys = sorted(f"{method} {path}" for method, path in attributable)
    evidence["requests"] = keys
    evidence["anchors"] = sorted(
        f"{_attr_scope_label(state['files'], slot['scope'])} via {fragment!r}"
        for slot in candidates.values() for fragment in slot["fragments"])
    claimed = tuple(mapping_key.split(" ", 1))
    if attributable == {claimed}:
        # only a scope chain that pins the scenario to EXACTLY this one
        # locatable observation supports the mapping; a wide anchor (several
        # mappings) or a wrong single one is voided for every mapping.
        return True, "", evidence
    labels = "; ".join(sorted(
        f"{_attr_scope_label(state['files'], slot['scope'])}[{fragment or 'derivation feed'}]"
        for slot in candidates.values() for fragment in slot["fragments"] or ["derivation feed"]))
    if len(attributable) > 1:
        reason = (f"attribution check: scenario {scenario.get('id')!r} anchors {labels} "
                  f"attribute {keys} — ambiguous wide anchor, no single mapping attributable")
    else:
        reason = (f"attribution check: scenario {scenario.get('id')!r} anchors {labels} "
                  f"attribute only {keys} — {mapping_key} not attributable")
    return False, reason, evidence


def compute_record_status(entry: dict[str, Any], as_of: int) -> "tuple[str, str]":
    """(record_status, detail) for one register entry.

    PASS  every declared result file exists, carries all required markers and
          none of the forbidden markers, and the entry's script is usable;
    FAIL  at least one result file exists and contradicts the declaration
          (or the pointer contract is violated);
    UNKNOWN files missing/unreadable, declaration missing, script missing or
          entry excluded by the snapshot cutoff. UNKNOWN never supports
          measured/dual.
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
    usable, why = script_usable(entry)
    if not usable:
        return "UNKNOWN", f"script unusable ({why})"
    if rr.get("mode") == "java-baseline":
        # the stable-pointer contract: pointer present, exit_code==0, results and
        # reference resolvable; the per-mapping gate is pointer_gate_for().
        # Deterministic output only - no concrete run directory in the detail.
        pointer_rel = str((entry.get("record") or [""])[0])
        pointer_path = resolve_record_path(pointer_rel)
        if not pointer_path.is_file():
            return "UNKNOWN", "pointer absent (parallel replay has not published a pointer yet)"
        try:
            latest = json.loads(pointer_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return "FAIL", "pointer unreadable"
        if int(latest.get("exit_code", 1)) != 0:
            return "FAIL", f"pointer exit_code={latest.get('exit_code')}"
        results_rel = str(latest.get("results", ""))
        reference_rel = str(latest.get("reference", "")) or "reference.json"
        results_present = bool(results_rel) and (pointer_path.parent / results_rel).exists()
        reference_present = bool(reference_rel) and (pointer_path.parent / reference_rel).exists()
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


# ---------------------------------------------------------------------------
# round 20 (a)(b)(c): per-mapping support recomputation
# ---------------------------------------------------------------------------

def scenario_scope(entry: dict[str, Any], scenario: dict[str, Any]) -> "tuple[list[str], str | None]":
    """Record files a scenario must be located in (fnmatch patterns over the
    entry's record list; default: the entry's result_read.results patterns)."""
    record = [str(r) for r in entry.get("record", [])]
    patterns = [str(p) for p in scenario.get("in", [])]
    if not patterns:
        rr = entry.get("result_read") or {}
        patterns = [str(p) for p in rr.get("results", [])]
    matched: list[str] = []
    for p in patterns:
        hits = [r for r in record if fnmatch.fnmatch(r, p)]
        if not hits:
            return [], f"scenario scope pattern {p!r} matches none of the record files"
        matched.extend(hits)
    return matched, None


def scenario_verdict(entry: dict[str, Any], scenario: dict[str, Any]) -> "tuple[bool, str, dict[str, list[str]]]":
    """Rule (c) for ONE scenario: its own markers must be located in every
    matched record file, with no forbidden marker. Returns (passed, reason,
    record_hits) where record_hits maps each marker to every ``rel:line``
    occurrence in the matched files (the per-end locatable record)."""
    record_hits: "dict[str, list[str]]" = {}
    if not str(scenario.get("id", "")).strip():
        return False, "scenario without id", record_hits
    require_all = [str(m) for m in scenario.get("require_all", []) if str(m).strip()]
    if not require_all:
        return False, f"scenario {scenario.get('id')!r} declares no locatable markers", record_hits
    forbid_any = [str(m) for m in scenario.get("forbid_any", []) if str(m).strip()]
    files, problem = scenario_scope(entry, scenario)
    if problem:
        return False, problem, record_hits
    for rel in files:
        path = resolve_record_path(rel)
        if not path.exists():
            return False, f"record file missing: {rel}", record_hits
        text = path.read_text(encoding="utf-8", errors="replace")
        absent = [m for m in require_all if m not in text]
        if absent:
            return False, f"{rel}: scenario {scenario.get('id')!r} markers not located: {absent}", record_hits
        present = [m for m in forbid_any if m in text]
        if present:
            return False, f"{rel}: scenario {scenario.get('id')!r} hits forbidden marker(s) {present}", record_hits
        for marker in require_all:
            at = text.find(marker)
            while at >= 0:
                record_hits.setdefault(marker, []).append(f"{rel}:{text.count(chr(10), 0, at) + 1}")
                at = text.find(marker, at + 1)
    for marker in require_all:
        record_hits[marker] = sorted(set(record_hits.get(marker, [])),
                                     key=lambda hit: (hit.rsplit(":", 1)[0], int(hit.rsplit(":", 1)[1])))
    return True, f"{len(files)} file(s) locate all scenario markers", record_hits


def entry_support_state(entry: dict[str, Any], record_status: str) -> "dict[str, dict[str, Any]]":
    """mapping key -> support state for one replay entry: rule (a) + the
    entry-level gate arrive via ``record_status``; rule (b) locates the
    script request; rule (c) locates each scenario's markers; the round 21
    attribution rule ties the scenario to a request-bearing scope of the
    script that actually issues METHOD /path.  The state carries per-scenario
    attributions (anchors, attributable request set, per-end marker lines)
    for the register view."""
    out: dict[str, dict[str, Any]] = {}
    for item in entry.get("mapping_support", []) or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("mapping", ""))
        dual_wanted = bool(item.get("dual"))
        scenarios = [s for s in item.get("scenarios", []) if isinstance(s, dict)]
        supported = record_status == "PASS" and bool(scenarios)
        failed: list[str] = []
        attributions: "dict[str, dict[str, Any]]" = {}
        requested, why = script_requests_mapping(entry, key)
        if not requested:
            supported = False
            failed.append(f"script check: {why}")
        for scenario in scenarios:
            ok, why, record_hits = scenario_verdict(entry, scenario)
            if not ok:
                supported = False
                failed.append(f"{scenario.get('id')}: {why}")
                continue
            att_ok, att_why, att = scenario_attribution(entry, scenario, key, record_hits)
            if str(scenario.get("id", "")).strip():
                attributions[str(scenario.get("id"))] = att
            if not att_ok:
                supported = False
                failed.append(f"{scenario.get('id')}: {att_why}")
        dual = supported and dual_wanted and str(entry.get("kind")) == "replay-dual"
        if dual and supported:
            # round 21 fix B: a dual claim needs located markers on BOTH ends.
            # Side classification is textual (marker mentions java / python /
            # neither = joint); a joint marker attests both ends by its own
            # text.  A single-side scenario group keeps its single-end
            # (measured) support but cannot back dual_verified.
            sides: "set[str]" = set()
            for scenario in scenarios:
                for marker in [str(m) for m in scenario.get("require_all", []) if str(m).strip()]:
                    if re.search(r"\bjava\b", marker):
                        sides.add("java")
                    elif re.search(r"\bpython\b", marker):
                        sides.add("python")
                    else:
                        sides.add("joint")
            has_java = bool(sides & {"java", "joint"})
            has_python = bool(sides & {"python", "joint"})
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


# ---------------------------------------------------------------------------
# generalized stable-pointer gate (round 20): backends + require_backend_kinds
# ---------------------------------------------------------------------------

PASS_WORDS = {"PASS", "PASSED", "OK", "TRUE", "SUCCESS"}


def _clone_has_step_and_pass(item: dict[str, Any], instance: str,
                             top_assertions: "list[dict[str, Any]]", mapping_key: str,
                             instance_prefixes: "set[str]") -> bool:
    """Per instance: at least one step and one passed assertion for the mapping.

    Primary shape: the results' top-level ``assertions`` list carries
    ``{id: "<instance>:<step>.<kind>", clone, mapping, result}`` records; an
    instance covers a mapping when it has a PASS record whose id strips to a
    non-empty step id. Fallback shapes (per-instance dicts/lists inside the
    mapping's own ``steps``/``assertions`` fields) are kept for forward
    compatibility."""
    own = [a for a in top_assertions
           if str(a.get("clone")) == instance and str(a.get("mapping")) == mapping_key]
    if own:
        passed = [a for a in own if str(a.get("result", a.get("status", ""))).upper() in PASS_WORDS]
        if not passed:
            return False
        step_ids = set()
        for a in passed:
            aid = str(a.get("id", ""))
            for prefix in instance_prefixes:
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
            passed_flag = a.get("passed", a.get("ok"))
            if status in PASS_WORDS or passed_flag is True or str(passed_flag).upper() in PASS_WORDS:
                return True
        elif isinstance(a, str) and a.strip():
            return True
    return False


def resolve_backend_instances(results: dict[str, Any]) -> "dict[str, str]":
    """instance name -> backend kind. ``backends: {name: {kind}}`` when the
    results declare it; otherwise every clone counts as a java instance
    (round 19 shape)."""
    backends = results.get("backends")
    if isinstance(backends, dict) and backends:
        out = {}
        for name, spec in backends.items():
            kind = str(spec.get("kind", "java")) if isinstance(spec, dict) else str(spec)
            out[str(name)] = kind if kind in BACKEND_KINDS else "java"
        return out
    return {str(c): "java" for c in results.get("clones", [])}


def required_instances(instances: "dict[str, str]", require_kinds: "list[str]") -> "tuple[list[str], list[str]]":
    """(required instance names sorted, kinds without any instance).

    Round 21 fix 1: no fallback to foreign instance names.  A required kind
    without an instance stays missing, and ``required`` only ever contains
    instances whose declared kind is actually required — a python-only
    results file can never satisfy a java requirement (and vice versa)."""
    kinds = [k for k in require_kinds if k in BACKEND_KINDS] or ["java"]
    missing_kinds = [k for k in kinds if not any(v == k for v in instances.values())]
    if missing_kinds:
        return [], missing_kinds
    required = sorted(name for name, kind in instances.items() if kind in kinds)
    return required, missing_kinds


def pointer_gate_for(form: dict[str, Any], as_of: int) -> "tuple[set[tuple[str, str]], list[str], dict[str, Any]]":
    """Per-mapping PASS set from a pointer-mode entry form's own stable pointer.

    ``require_kinds`` comes from the form's ``result_read.require_backend_kinds``
    (default java-only).  Round 21 fix 1: a mapping counts only when EVERY
    required backend kind has an instance: latest.json exists with
    exit_code == 0, the results file and reference.json exist, the mapping
    entry says PASS with replayed_on covering exactly the existing required
    backend instances (no phantom instances) and each required instance has at
    least one step and one passed assertion for the mapping (read from the
    results' top-level per-instance ``assertions`` records).  A required kind
    without an instance voids every mapping gate of the entry while the
    genuinely present side keeps its own java-only entry's support.
    """
    rr = form.get("result_read") if isinstance(form.get("result_read"), dict) else {}
    kinds = [k for k in rr.get("require_backend_kinds", []) if k in BACKEND_KINDS] or ["java"]
    pointer_rel = str((form.get("record") or [""])[0])
    passing: set[tuple[str, str]] = set()
    problems: list[str] = []
    detail: dict[str, Any] = {"pointer": pointer_rel,
                              "present": False, "require_backend_kinds": kinds}
    pointer_path = resolve_record_path(pointer_rel)
    if as_of < 19:
        problems.append(f"as-of {as_of} ignores iterations/019")
        detail["reason"] = "excluded by snapshot cutoff"
        return passing, problems, detail
    if not pointer_path.is_file():
        problems.append("latest.json missing (parallel replay has not published a pointer yet)")
        detail["reason"] = "pointer absent"
        return passing, problems, detail
    detail["present"] = True
    try:
        latest = json.loads(pointer_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        problems.append(f"latest.json unreadable: {exc}")
        return passing, problems, detail
    detail["pointer_exit_code"] = latest.get("exit_code")
    if int(latest.get("exit_code", 1)) != 0:
        problems.append(f"pointer exit_code={latest.get('exit_code')}")
        return passing, problems, detail
    results_rel = str(latest.get("results", ""))
    results_path = pointer_path.parent / results_rel if results_rel else None
    if results_path is None or not results_path.exists():
        problems.append("results file missing")
        return passing, problems, detail
    ref_rel = str(latest.get("reference", ""))
    ref_path = pointer_path.parent / ref_rel if ref_rel else pointer_path.parent / "reference.json"
    if not ref_path.exists():
        problems.append("reference file missing")
        return passing, problems, detail
    try:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        problems.append(f"results unreadable: {exc}")
        return passing, problems, detail
    # Deterministic output only: gate verdicts, never the concrete run
    # directory or other per-run metadata.
    detail["results_present"] = True
    detail["reference_present"] = True
    instances = resolve_backend_instances(results)
    detail["backends"] = dict(sorted(instances.items()))
    required, missing_kinds = required_instances(instances, kinds)
    detail["missing_backend_kinds"] = list(missing_kinds)
    detail["clones_ok"] = bool(required) and not missing_kinds and len(required) >= len(set(kinds))
    if missing_kinds:
        problems.append(
            f"required backend kinds {kinds} lack any instance in the results "
            f"(missing kinds: {missing_kinds}; instances present: {sorted(instances)}) — "
            f"round 21 fix 1: the entry cannot attest its declared backend coverage")
    elif not required:
        problems.append("no instance of a required backend kind exists for the gate")
    instance_prefixes = {name + ":" for name in required}
    top_assertions = [a for a in results.get("assertions", []) if isinstance(a, dict)]
    mapping_gates: dict[str, bool] = {}
    for item in results.get("mappings", []):
        method, path = str(item.get("method")), str(item.get("path"))
        key = (method, path)
        mapping_key = f"{method} {path}"
        replayed = {str(c) for c in item.get("replayed_on", [])}
        unknown_replayed = sorted(replayed - set(instances))
        ok = bool(str(item.get("status")) == "PASS" and required and not missing_kinds
                  and set(required) <= replayed and not unknown_replayed)
        reasons: list[str] = []
        if str(item.get("status")) != "PASS":
            reasons.append("results status is not PASS")
        if missing_kinds:
            reasons.append(f"required kinds {missing_kinds} have no instance")
        if unknown_replayed:
            reasons.append(f"replayed_on lists unknown (phantom) instances {unknown_replayed}")
        uncovered = sorted(set(required) - replayed)
        if uncovered:
            reasons.append(f"replayed_on does not cover required instances {uncovered}")
        per_instance_problems = []
        for instance in required:
            if not _clone_has_step_and_pass(item, instance, top_assertions, mapping_key, instance_prefixes):
                per_instance_problems.append(instance)
        if per_instance_problems:
            ok = False
            reasons.append(f"instances without step/passed assertion: {per_instance_problems}")
        # round 21 registration: named scenarios declared on the entry must be
        # locatable per required instance as PASS assertion steps of THIS
        # mapping, and the results must declare them as required steps.
        named = (form.get("named_scenarios") or {}).get(mapping_key) \
            if isinstance(form.get("named_scenarios"), dict) else None
        if named:
            declared = (results.get("declared_required_steps") or {}).get(mapping_key)
            if not isinstance(declared, list) or not declared:
                ok = False
                reasons.append("results declare no required steps for the mapping")
            else:
                declared_set = {str(s) for s in declared}
                not_declared = sorted({str(s) for s in named} - declared_set)
                if not_declared:
                    ok = False
                    reasons.append(f"named scenarios not in declared_required_steps: {not_declared}")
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
                    reasons.append(f"named scenarios without PASS step on {instance}: {missing}")
        mapping_gates[mapping_key] = ok
        if ok:
            passing.add(key)
        else:
            problems.append(f"{method} {path}: gate failed"
                            + (f" ({'; '.join(reasons)})" if reasons else ""))
    detail["gate"] = dict(sorted(mapping_gates.items()))
    detail["passing"] = sorted(f"{m} {p}" for m, p in passing)
    return passing, problems, detail


def client_chain_state(form: dict[str, Any], as_of: int) -> "dict[str, Any] | None":
    """Round 21 registration: verify the declared client consumption chain
    (the CLIENT pseudo-mapping's named steps, e.g. cl01-cl03) per required
    backend instance, straight from the entry's own stable-pointer results,
    together with the results' own conclusion that the list-selected id equals
    the detail request id equals the candles query id.  Deterministic output
    only - never a run directory name, never a token."""
    declaration = form.get("client_chain") if isinstance(form.get("client_chain"), dict) else None
    if declaration is None:
        return None
    rr = form.get("result_read") if isinstance(form.get("result_read"), dict) else {}
    kinds = [k for k in rr.get("require_backend_kinds", []) if k in BACKEND_KINDS] or ["java"]
    mapping = str(declaration.get("mapping", ""))
    steps = [str(s) for s in declaration.get("steps", [])]
    out: dict[str, Any] = {"mapping": mapping, "steps": steps,
                           "backends": {}, "sql_unchanged": {}, "ok": False, "reasons": []}
    if not mapping or not steps:
        out["reasons"].append("entry declares no client-chain mapping or steps")
        return out
    pointer_rel = str((form.get("record") or [""])[0])
    pointer_path = resolve_record_path(pointer_rel)
    if as_of < 19:
        out["reasons"].append(f"as-of {as_of} ignores iterations/019")
        return out
    if not pointer_path.is_file():
        out["reasons"].append("pointer absent")
        return out
    try:
        latest = json.loads(pointer_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        out["reasons"].append(f"pointer unreadable: {exc}")
        return out
    results_rel = str(latest.get("results", ""))
    results_path = pointer_path.parent / results_rel if results_rel else None
    if results_path is None or not results_path.exists():
        out["reasons"].append("results file missing")
        return out
    try:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        out["reasons"].append(f"results unreadable: {exc}")
        return out
    instances = resolve_backend_instances(results)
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


def load_backlog() -> set[tuple[str, str]]:
    path = REPO / "runtime/python/tests/compat/backlog.json"
    return {tuple(item) for item in json.loads(path.read_text(encoding="utf-8"))}


# ---------------------------------------------------------------------------
# index assembly
# ---------------------------------------------------------------------------

def structural_register_check(register: dict[str, Any], row_keys: set[str]) -> None:
    """Every replay entry's mapping-form covers must be accounted for by
    mapping_support or excluded_mappings (covers stay an involvement list).
    Demoted baselines (018/019) must stay non-replay with their frozen
    pointers; ev-019 additionally carries its superseded replay form for the
    as-of-19 snapshots."""
    for entry in register["entries"]:
        eid = str(entry["id"])
        kind = str(entry["kind"])
        if eid in DEAD_BASELINE_IDS:
            if kind in REPLAY_KINDS:
                die(f"{eid} must stay demoted to a non-replay kind")
            if entry.get("result_read"):
                die(f"{eid}: demoted entry must not declare result_read")
            expected_pointer = DEAD_BASELINE_POINTERS.get(eid)
            if expected_pointer and list(entry.get("record", [])) != [expected_pointer]:
                die(f"{eid}: record must stay the frozen pointer [{expected_pointer}], got {entry.get('record')}")
            if eid == "ev-019-java-baseline":
                form = entry.get("superseded_replay_form")
                if not isinstance(form, dict):
                    die("ev-019-java-baseline must carry superseded_replay_form "
                        "for the as-of-19 snapshots")
                if str(form.get("kind")) != "replay-java" or not form.get("replayable"):
                    die("ev-019-java-baseline superseded form must be replayable replay-java")
                rr = form.get("result_read")
                if not isinstance(rr, dict) or rr.get("mode") != "java-baseline":
                    die("ev-019-java-baseline superseded form must declare the "
                        "java-baseline pointer mode")
                kinds = [str(k) for k in rr.get("require_backend_kinds", [])]
                if not kinds or any(k not in BACKEND_KINDS for k in kinds):
                    die(f"ev-019-java-baseline superseded form require_backend_kinds invalid: {kinds}")
                if list(form.get("record", [])) != [expected_pointer]:
                    die("ev-019-java-baseline superseded form record must be the 019 pointer")
            continue
        if kind not in REPLAY_KINDS:
            continue
        rr = entry.get("result_read")
        if isinstance(rr, dict) and rr.get("mode") == "java-baseline":
            kinds = [str(k) for k in rr.get("require_backend_kinds", [])]
            if not kinds or any(k not in BACKEND_KINDS for k in kinds):
                die(f"{eid}: java-baseline entries must declare require_backend_kinds "
                    f"within {BACKEND_KINDS}, got {kinds}")
            named = entry.get("named_scenarios")
            if named is not None:
                if not isinstance(named, dict) or not named:
                    die(f"{eid}: named_scenarios must be a non-empty mapping when declared")
                for key, steps in named.items():
                    if re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE) /\S+", str(key)) is None:
                        die(f"{eid}: named_scenarios key {key!r} is not a METHOD /path literal")
                    if str(key) not in {str(c) for c in entry.get("covers", [])}:
                        die(f"{eid}: named_scenarios key {key!r} is not in covers")
                    if not isinstance(steps, list) or not steps \
                            or not all(isinstance(s, str) and s.strip() for s in steps):
                        die(f"{eid}: named_scenarios[{key!r}] must be a non-empty list of step ids")
            chain = entry.get("client_chain")
            if chain is not None:
                if not isinstance(chain, dict):
                    die(f"{eid}: client_chain declaration must be an object")
                if not str(chain.get("mapping", "")).strip():
                    die(f"{eid}: client_chain declaration lacks the CLIENT mapping")
                steps = chain.get("steps")
                if not isinstance(steps, list) or not steps \
                        or not all(isinstance(s, str) and s.strip() for s in steps):
                    die(f"{eid}: client_chain steps must be a non-empty list of step ids")
            continue
        supported = {str(item.get("mapping")) for item in entry.get("mapping_support", []) if isinstance(item, dict)}
        excluded = {str(item.get("mapping")) for item in entry.get("excluded_mappings", []) if isinstance(item, dict)}
        for cover in entry.get("covers", []):
            cover = str(cover)
            if cover in row_keys:
                if cover not in supported and cover not in excluded:
                    die(f"{eid}: covers {cover!r} has neither mapping_support nor an "
                        "excluded_mappings entry with a reason (covers alone cannot "
                        "support a mapping)")
                if cover in supported and cover in excluded:
                    die(f"{eid}: covers {cover!r} is both supported and excluded")
        for item in entry.get("excluded_mappings", []):
            if not str(item.get("reason", "")).strip():
                die(f"{eid}: excluded_mappings {item.get('mapping')!r} lacks a reason")


def build(as_of: int = END_AS_OF, live_mode: bool = True) -> dict[str, Any]:
    """as_of is the iteration cutoff for register entries (end state = 21; the
    start snapshot for round 21 is as-of 20)."""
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

    row_keys = {f"{str(e['method'])} {str(e['path'])}" for e in endpoints}
    structural_register_check(register, row_keys)

    register_by_id = {str(e["id"]): e for e in register["entries"]}
    if len(register_by_id) != len(register["entries"]):
        die("duplicate evidence ids in the register")
    for entry in register["entries"]:
        if str(entry["kind"]) not in REGISTER_KINDS:
            die(f"register id {entry['id']}: unknown kind {entry['kind']!r}")

    record_status: dict[str, tuple[str, str]] = {}
    support_state: dict[str, dict[str, dict[str, Any]]] = {}
    pointer_gates: dict[str, tuple[set, list[str], dict[str, Any]]] = {}
    client_chains: dict[str, dict[str, Any]] = {}
    for entry in register["entries"]:
        eid = str(entry["id"])
        effective = effective_entry(entry, as_of)
        status, detail = compute_record_status(effective, as_of)
        record_status[eid] = (status, detail)
        kind = str(effective.get("kind"))
        if kind in REPLAY_KINDS:
            rr = effective.get("result_read")
            if isinstance(rr, dict) and rr.get("mode") == "java-baseline":
                if status == "EXCLUDED":
                    # snapshot cutoff: no 020 gate content may leak into the
                    # start snapshot (same rule as an absent 019 pointer)
                    kinds = [str(k) for k in rr.get("require_backend_kinds", [])]
                    pointer_gates[eid] = (
                        set(),
                        [f"iteration {entry.get('iteration')} > as-of {as_of}"],
                        {"pointer": str((effective.get("record") or [""])[0]),
                         "present": False, "require_backend_kinds": kinds,
                         "reason": "excluded by snapshot cutoff"},
                    )
                else:
                    pointer_gates[eid] = pointer_gate_for(effective, as_of)
                    chain = client_chain_state(effective, as_of)
                    if chain is not None:
                        client_chains[eid] = chain
            else:
                support_state[eid] = entry_support_state(effective, status)
    samples = baseline_samples({eid: detail for eid, (_p, _q, detail) in pointer_gates.items()})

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
        check_sample_fields(key, str(ann.get("expected", "")), records, samples)
        check_sample_fields(key, str(ann.get("inputs", "")), records, samples)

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
        downgrade_notes: list[str] = []
        for eid in evidence_ids:
            entry = register_by_id[eid]
            effective = effective_entry(entry, as_of)
            status, _detail = record_status[eid]
            kind = str(effective.get("kind"))
            covers = [str(c) for c in effective.get("covers", [])]
            if eid in pointer_gates:
                gate_pass, gate_problems, _gate_detail = pointer_gates[eid]
                if status == "PASS" and (method, path) in gate_pass and key in covers:
                    kinds_shown = "、".join(pointer_gates[eid][2]["require_backend_kinds"])
                    named = (effective.get("named_scenarios") or {}).get(key) \
                        if isinstance(effective.get("named_scenarios"), dict) else None
                    named_text = f"；具名场景 {'、'.join(named)}" if named else ""
                    measured_support.append(
                        f"{eid}（指针 exit_code==0，results 该映射 PASS 且所需后端实例[{kinds_shown}]步骤/断言齐备{named_text}）")
                    if kind == "replay-dual":
                        dual_support.append(eid)
                continue
            if kind in REPLAY_KINDS:
                state = support_state.get(eid, {}).get(key)
                if state is None:
                    if key in covers:
                        for item in entry.get("excluded_mappings", []):
                            if str(item.get("mapping")) == key:
                                downgrade_notes.append(
                                    f"{eid} 对本映射的支撑按 020 规则作废（021 归属规则下维持作废）：{item.get('reason')}")
                    continue
                if state["supported"]:
                    scen = "、".join(state["scenarios"]) or "—"
                    measured_support.append(
                        f"{eid}（{kind} {status}；场景 {scen} 于结果文件逐份定位通过）")
                    if state["dual"]:
                        dual_support.append(eid)
                else:
                    failed = "；".join(state["failed"][:2]) if state["failed"] else "场景未定位"
                    downgrade_notes.append(f"{eid} 对本映射的支撑按 020/021 归属规则作废：{failed}")
                continue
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
        if downgrade_notes:
            extra = "；".join(downgrade_notes)
            missing = "；".join(x for x in [missing, extra] if x) if status != "measured" else missing
            if not missing:
                missing = extra

        dual_verified = bool(dual_support)
        notes = str(ann.get("notes", ""))
        if downgrade_notes:
            notes = "；".join(x for x in [notes] + downgrade_notes if x)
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
            "notes": notes,
        }
        if status != "measured":
            for eid in evidence_ids:
                if eid in pointer_gates and pointer_gates[eid][1]:
                    row["notes"] = "；".join(
                        x for x in [row["notes"],
                                    f"{eid} 指针当前不可用：{pointer_gates[eid][1][0]}"] if x)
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
        if eid in support_state:
            view["mapping_support_status"] = {}
            for key, st in sorted(support_state[eid].items()):
                cell = {"supported": st["supported"], "dual": st["dual"]}
                if st["failed"]:
                    cell["failed"] = list(st["failed"])
                if st["supported"]:
                    cell["scenarios"] = list(st["scenarios"])
                if st["attributions"]:
                    cell["attributions"] = st["attributions"]
                view["mapping_support_status"][key] = cell
        if eid in pointer_gates:
            _pass, problems, gate_detail = pointer_gates[eid]
            view["pointer_gate"] = gate_detail
            if problems and live_mode:
                view["notes"] = str(entry.get("notes", "")) + "（当前判定：" + "；".join(problems[:2]) + "）"
        if eid in client_chains:
            view["client_chain_state"] = client_chains[eid]
        register_view.append(view)

    return {
        "schema": "pir21-evidence-index/1",
        "mode": "end-state" if as_of >= END_AS_OF else f"start-as-of-{as_of}",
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
        "状态判定（021 逐映射归属，由登记库派生，校验器独立重算）：measured=存在 record_status=PASS 且"
        "对该映射逐场景定位通过的 replay 证据（或 java-baseline 指针逐映射门槛 PASS）；"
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
                        help="build a start snapshot ignoring iterations/>N "
                             f"(19 and 20 supported; delivered start = {AS_OF})")
    parser.add_argument("--check", action="store_true",
                        help="compare end state on disk with an in-memory rebuild")
    args = parser.parse_args()

    if args.check:
        return check_drift()
    if args.as_of is not None:
        if args.as_of not in (19, AS_OF):
            die(f"--as-of only supports 19 and {AS_OF} in this round")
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
