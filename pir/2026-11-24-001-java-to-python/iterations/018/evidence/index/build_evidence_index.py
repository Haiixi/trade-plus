"""Build the per-mapping evidence index for the 100 Java HTTP mappings.

Usage (from the repository root):
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/018/evidence/index/build_evidence_index.py \
        [--as-of 17] [--check]

Modes:
    default       writes evidence-index.json + evidence-index.md (end state)
    --as-of 17    ignores everything under iterations/018/ and writes the
                  start snapshot evidence-index.start.json + .start.md
    --check       rebuilds the end state in memory and compares it byte for
                  byte with the file on disk; exits 1 on drift

The collector module from the batch root is loaded via importlib and only its
``parse_controller`` function is reused; ``main()`` is never called because it
would overwrite the batch inventory. The inventory file's SHA-256 is asserted
before loading so a silently changed contract fails fast.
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
from typing import Any, NoReturn

REPO = Path(__file__).resolve().parents[6]
BATCH = REPO / "pir/2026-11-24-001-java-to-python"
INDEX_DIR = BATCH / "iterations/018/evidence/index"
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

JAVA_BASELINE_DIR = BATCH / "iterations/018/evidence/java-baseline"
JAVA_BASELINE_LATEST = JAVA_BASELINE_DIR / "latest.json"
JAVA_BASELINE_EVIDENCE_ID = "ev-018-java-baseline"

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

IDENTITY_RULES: list[tuple[str, tuple[str, ...], str]] = [
    ("anonymous", ("POST /api/v1/auth/register", "POST /api/v1/auth/login", "POST /api/v1/auth/refresh"), "SecurityConfig permitAll"),
    ("hmac-ingest", (), "SecurityConfig permitAll /internal/v1/** + 控制器内 HMAC verify"),
]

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


def die(message: str) -> NoReturn:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
    spec.loader.exec_module(module)  # module-level code only defines regexes/paths
    if not hasattr(module, "parse_controller"):
        die("collector module has no parse_controller")
    return module.parse_controller


def rescan_java(parse_controller) -> tuple[list[dict[str, Any]], str]:
    """Re-scan the Java source tree in memory via the collector's parser."""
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


def java_source_digest() -> str:
    digest = hashlib.sha256()
    files = sorted(p for p in SRC_ALL.rglob("*") if p.is_file())
    for path in files:
        rel = path.relative_to(REPO).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def extract_handler(text: str, annotation: re.Match[str]) -> dict[str, Any]:
    """Mechanically extract the handler signature following a mapping annotation."""
    tail = text[annotation.start(): annotation.start() + 2500]
    match = METHOD_SIGNATURE.search(tail)
    if match is None:
        die(f"no handler signature found after annotation at offset {annotation.start()}")
    return_type = " ".join(match.group(1).split())
    handler = match.group(2)
    params_raw = match.group(3)
    inputs: list[str] = []
    for param in split_params(params_raw):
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


def split_params(params_raw: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for ch in params_raw:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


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


def load_annotations() -> dict[str, Any]:
    path = ANNOT / "mappings.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    mappings = data["mappings"]
    if len(mappings) != EXPECTED_TOTAL:
        die(f"annotations have {len(mappings)} mappings != {EXPECTED_TOTAL}")
    return data


def load_register() -> dict[str, Any]:
    return json.loads((ANNOT / "evidence-register.json").read_text(encoding="utf-8"))


def resolve_record_path(batch_root: Path, rel: str) -> Path:
    if rel.startswith(("evidence/", "iterations/")):
        return batch_root / rel
    return REPO / rel


def register_entry_ready(entry: dict[str, Any], include_018: bool) -> bool:
    """A register entry counts as usable evidence when its files exist."""
    if entry["id"] == JAVA_BASELINE_EVIDENCE_ID:
        # Handled through the java-baseline contract, never via static files.
        return False
    if not include_018 and str(entry["iteration"]) == "018":
        return False
    if entry.get("script"):
        if not resolve_record_path(BATCH, str(entry["script"])).exists():
            return False
    records = entry.get("record") or []
    if not records:
        return False
    return all(resolve_record_path(BATCH, str(r)).exists() for r in records)


def load_backlog() -> set[tuple[str, str]]:
    path = REPO / "runtime/python/tests/compat/backlog.json"
    return {tuple(item) for item in json.loads(path.read_text(encoding="utf-8"))}


def openapi_registered() -> set[tuple[str, str]]:
    os.environ.setdefault("TRADEPULSE_ALLOW_DEV_DEFAULTS", "1")
    sys.path.insert(0, str(REPO / "runtime/python"))
    from tradepulse_runtime.public_api.config import Settings
    from tradepulse_runtime.public_api.main import create_app

    app = create_app(Settings(database_url=None, jwt_secret="index-check-secret-at-least-32-bytes!!"))
    operations = {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }
    return {op for op in operations if op[1].startswith(("/api/v1/", "/internal/v1/"))}


def load_java_baseline_results() -> "dict[str, Any] | None":
    if not JAVA_BASELINE_LATEST.exists():
        return None
    latest = json.loads(JAVA_BASELINE_LATEST.read_text(encoding="utf-8"))
    if int(latest.get("exit_code", 1)) != 0:
        return None
    results_path = JAVA_BASELINE_DIR / str(latest.get("results", ""))
    if not results_path.exists():
        return None
    results = json.loads(results_path.read_text(encoding="utf-8"))
    return results


def build(as_of_17: bool) -> dict[str, Any]:
    parse_controller = load_collector()
    endpoints, source_digest = rescan_java(parse_controller)
    annotations = load_annotations()
    register = load_register()
    backlog = load_backlog()
    openapi = openapi_registered()

    registered = {(m, p) for m, p in ({(str(e["method"]), str(e["path"])) for e in endpoints}) - backlog}
    if len(registered) != EXPECTED_REGISTERED or len(backlog) != EXPECTED_BACKLOG:
        die(f"python registration split drifted: registered={len(registered)} backlog={len(backlog)}")
    if registered != openapi:
        die("registered set differs from the actual OpenAPI operations")

    register_by_id = {str(e["id"]): e for e in register["entries"]}
    if len(register_by_id) != len(register["entries"]):
        die("duplicate evidence ids in the register")
    for entry in register["entries"]:
        if str(entry["kind"]) not in REGISTER_KINDS:
            die(f"register id {entry['id']}: unknown kind {entry['kind']!r}")

    include_018 = not as_of_17
    baseline_results = None if as_of_17 else load_java_baseline_results()
    baseline_pass: set[tuple[str, str]] = set()
    if baseline_results is not None:
        clones = baseline_results.get("clones") or []
        for item in baseline_results.get("mappings", []):
            if str(item.get("status")) != "PASS":
                continue
            replayed = item.get("replayed_on") or []
            if len(clones) >= 2 and all(c in replayed for c in clones[:2]):
                baseline_pass.add((str(item["method"]), str(item["path"])))
        baseline_entry = register_by_id.get(JAVA_BASELINE_EVIDENCE_ID)
        if baseline_entry is not None:
            # Stable pointer only: the concrete run directory changes on every
            # baseline re-run and must not leak into the compared output.
            baseline_entry["record"] = ["iterations/018/evidence/java-baseline/latest.json"]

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

        evidence_ids = [str(e) for e in ann.get("evidence", [])]
        unknown = [e for e in evidence_ids if e not in register_by_id]
        if unknown:
            die(f"{key}: unknown evidence ids {unknown}")
        identity = str(ann.get("identity", ""))
        if identity not in ("anonymous", "jwt", "hmac-ingest"):
            die(f"{key}: invalid identity {identity!r}")
        replay_ok = False
        partial_probe = False
        for eid in evidence_ids:
            entry = register_by_id[eid]
            if not register_entry_ready(entry, include_018):
                continue
            covers = [str(c) for c in entry.get("covers", [])]
            if str(entry["kind"]) in REPLAY_KINDS and key in covers:
                replay_ok = True
            if str(entry["kind"]) in PARTIAL_EVIDENCE_KINDS:
                partial_probe = True

        baseline_measured = (
            baseline_results is not None
            and (method, path) in baseline_pass
            and JAVA_BASELINE_EVIDENCE_ID in evidence_ids
        )
        has_java_tests = bool(ann.get("java_tests"))
        if baseline_measured or replay_ok:
            status = "measured"
        elif has_java_tests or partial_probe:
            status = "partial"
        else:
            status = "pending"

        missing = str(ann.get("missing", "") or "")
        if status == "measured":
            basis_parts = []
            if baseline_measured:
                basis_parts.append(f"{JAVA_BASELINE_EVIDENCE_ID}（results.json PASS 且两个克隆均回放）")
            if replay_ok:
                basis_parts.append("登记库中可复跑的 replay-java/replay-dual 证据（脚本与结果记录均在）")
            basis = "；".join(basis_parts)
        else:
            if status == "pending":
                basis = "无 replay 证据、无 Java 测试、无部分证据"
            else:
                basis = "有 Java 测试源码或部分证据，但无可复跑 replay 记录"
            if not missing:
                if JAVA_BASELINE_EVIDENCE_ID in evidence_ids:
                    missing = (
                        "缺可复放的 Java 行为样本：待第 18 轮 Java 基线回放（ev-018-java-baseline）落地"
                        + ("" if has_java_tests else "，且当前无 Java HTTP 级测试")
                    )
                elif status == "pending":
                    missing = "缺可定位的 Java 行为样本：无 Java HTTP 级测试，也无 probe/test-run/sql-sample/python-unit 类证据"
                else:
                    missing = "缺可复跑的 replay-java/replay-dual 运行记录（现有 Java 测试尚未固化为可重放运行记录）"
        if status in ("partial", "pending") and not missing:
            die(f"{key}: {status} row without missing")

        dual_verified = False
        for eid in evidence_ids:
            entry = register_by_id[eid]
            if not register_entry_ready(entry, include_018):
                continue
            if str(entry["kind"]) == "replay-dual" and key in [str(c) for c in entry.get("covers", [])]:
                dual_verified = True

        rows.append(
            {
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
        )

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
        view = dict(entry)
        if entry["id"] == JAVA_BASELINE_EVIDENCE_ID:
            view["record"] = ["iterations/018/evidence/java-baseline/latest.json"]
            if not include_018 or baseline_results is None:
                view["notes"] = entry["notes"] + "（当前输出模式下未启用：--as-of 17 或 latest.json 不满足条件）"
        register_view.append(view)

    return {
        "schema": "pir18-evidence-index/1",
        "mode": "start-as-of-17" if as_of_17 else "end-state",
        "inventory_sha256": INVENTORY_SHA256,
        "java_source_digest": source_digest,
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
    lines = [
        "# Java HTTP 映射证据索引（%s）" % ("起点快照 as-of 17" if index["mode"].startswith("start") else "末态"),
        "",
        f"- 总计 **{s['total']}** 个映射（19 个控制器；/api/v1 {s['api_v1']}、/internal/v1 {s['internal_v1']}）",
        f"- 状态：measured {s['status']['measured']}、partial {s['status']['partial']}、pending {s['status']['pending']}",
        f"- Python 已注册 {s['python_registered']}/100（backlog {s['python_backlog']}）；dual_verified {s['dual_verified']}",
        f"- 清单 SHA-256 `{index['inventory_sha256']}`",
        f"- Java 源树摘要 `{index['java_source_digest'][:16]}…`",
        "",
        "状态判定：measured=存在可复跑 replay 证据（脚本与结果记录均真实存在，java-baseline 需 PASS+双克隆）；"
        "partial=有 Java 测试或 probe/test-run 类证据但无可复跑记录；pending=两者皆无。字段含义见同目录 README.md。",
        "",
        "| 方法 | 路径 | 控制器 | 处理方法 | 身份 | 状态 | Python 已注册 | 双端已对照 | 证据 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in index["mappings"]:
        lines.append(
            "| {method} | `{path}` | {controller} | {handler} | {identity} | **{status}** | {py} | {dual} | {ev} |".format(
                method=row["method"],
                path=row["path"],
                controller=row["controller"],
                handler=row["handler"],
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


def write_outputs(index: dict[str, Any], as_of_17: bool) -> list[Path]:
    stem = "evidence-index.start" if as_of_17 else "evidence-index"
    json_path = INDEX_DIR / f"{stem}.json"
    md_path = INDEX_DIR / f"{stem}.md"
    json_path.write_text(json.dumps(index, indent=2, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(index), encoding="utf-8")
    return [json_path, md_path]


def check_drift() -> int:
    end_state = build(as_of_17=False)
    rendered = json.dumps(end_state, indent=2, ensure_ascii=False, sort_keys=False) + "\n"
    path = INDEX_DIR / "evidence-index.json"
    if not path.exists():
        print(f"DRIFT: {path.name} missing")
        return 1
    disk = path.read_text(encoding="utf-8")
    if disk != rendered:
        print(f"DRIFT: {path.name} does not match an in-memory rebuild")
        return 1
    print(f"NO-DRIFT: {path.name} matches in-memory rebuild")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=int, default=None, metavar="N", help="build the start snapshot ignoring iterations/N and later")
    parser.add_argument("--check", action="store_true", help="compare end state on disk with an in-memory rebuild")
    args = parser.parse_args()

    if args.check:
        return check_drift()
    if args.as_of is not None:
        if args.as_of != 17:
            die("--as-of only supports 17 in this round")
        index = build(as_of_17=True)
        paths = write_outputs(index, as_of_17=True)
    else:
        index = build(as_of_17=False)
        paths = write_outputs(index, as_of_17=False)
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
