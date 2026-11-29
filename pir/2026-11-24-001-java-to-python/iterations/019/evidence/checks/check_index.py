"""Round 19 acceptance harness for the evidence index (read-only).

Run from the repository root:
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/019/evidence/checks/check_index.py

Sections:
  negatives  - the round 18 review counter-examples (and the two extra ones from
               the repair dispatch) applied to temp copies of the submitted
               index; every one of them must be REJECTED (checker exit 1)
  positives  - the pristine files must validate, the builder must rebuild
               without drift, and start/end counts must be self-consistent
  full-row   - automatic audit of ALL 100 rows: every ``direct`` java_tests
               entry really issues the same-verb same-route request inside its
               test method body; every response.fields equals the DTO record
               components; every measured/dual_verified row rests on a PASS
               replay record

The real index files are never modified: every mutation happens on a copy in a
temp directory.  Exit code 0 means every section behaved as expected.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BATCH = Path(__file__).resolve().parents[4]
REPO = BATCH.parents[1]
INDEX = BATCH / "iterations/019/evidence/index"
CHECKER = INDEX / "check_evidence_index.py"
BUILDER = INDEX / "build_evidence_index.py"
PY = sys.executable


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_module(CHECKER, "pir19_check_evidence_index")
builder = load_module(BUILDER, "pir19_build_evidence_index")

START = json.loads((INDEX / "evidence-index.start.json").read_text(encoding="utf-8"))
END = json.loads((INDEX / "evidence-index.json").read_text(encoding="utf-8"))

failures: list[str] = []


def run_checker(data: dict, name: str) -> int:
    """Validate a mutated copy; the temp file must keep the canonical name so
    the checker's mode expectation matches."""
    with tempfile.TemporaryDirectory(prefix="pir19-check-index-") as temp:
        path = Path(temp) / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run([PY, "-B", str(CHECKER), str(path)], capture_output=True, text=True)
        first = (proc.stdout.strip().splitlines() or ["<no output>"])[0]
        print(f"    exit={proc.returncode}  {first[:160]}")
        return proc.returncode


def expect(condition: bool, label: str) -> None:
    if condition:
        print(f"    PASS  {label}")
    else:
        print(f"    FAIL  {label}")
        failures.append(label)


def get_row(data: dict, key: str) -> dict:
    return next(r for r in data["mappings"] if r["key"] == key)


def get_entry(data: dict, eid: str) -> dict:
    return next(e for e in data["evidence_register"] if e["id"] == eid)


print("== negatives (each must be rejected with exit 1) ==")

d = copy.deepcopy(START)
row = get_row(d, "POST /internal/v1/marketdata/crypto/checkpoints")
row["evidence"] = ["ev-015-checkpoints-suite"]
get_entry(d, "ev-015-checkpoints-suite")["record"] = [
    "iterations/015/evidence/run-20261126T142047Z-dd9383/checkpoints-parity.txt"]
expect(run_checker(d, "evidence-index.start.json") != 0,
       "neg1 只留失败记录（run-142047Z-dd9383）充当实测依据 -> 拒绝")

d = copy.deepcopy(END)
me = get_row(d, "GET /api/v1/auth/me")
me["dual_verified"] = True
d["summary"]["dual_verified"] += 1
expect(run_checker(d, "evidence-index.json") != 0,
       "neg2 为 /me 虚加双端验证并同步改汇总 -> 拒绝")

d = copy.deepcopy(END)
row = get_row(d, "GET /api/v1/backtests/{publicId}")
row["java_tests"] = [{"test": "BacktestApiTest#result_beforeWorker_returns404", "kind": "direct",
                      "request": "GET /api/v1/backtests/{publicId}",
                      "basis": "方法体内直接发出该请求"}]
row["status"] = "partial"
row["missing"] = "缺可复跑的 replay-java/replay-dual 运行记录"
expect(run_checker(d, "evidence-index.json") != 0,
       "neg3 回测详情引用只请求 /result 兄弟路由的测试 -> 拒绝")

d = copy.deepcopy(END)
row = get_row(d, "GET /api/v1/auth/me")
row["response"] = dict(row["response"])
row["response"]["fields"] = ["email"]
expect(run_checker(d, "evidence-index.json") != 0,
       "neg4 响应顶层字段与 record 组件不符（UserResponse fields=[email]）-> 拒绝")

d = copy.deepcopy(END)
row = get_row(d, "GET /api/v1/strategies/{publicId}")
row["status"] = "measured"
row["basis"] = "手工升级，无证据"
row["missing"] = ""
expect(run_checker(d, "evidence-index.json") != 0,
       "neg5 手工把无 replay 证据的行升级为 measured -> 拒绝")

d = copy.deepcopy(START)
get_entry(d, "ev-015-checkpoints-suite")["record"] = [
    "iterations/015/evidence/run-20261126T142047Z-dd9383/does-not-exist.txt"]
expect(run_checker(d, "evidence-index.start.json") != 0,
       "neg6 结果文件缺失（record_status UNKNOWN）仍声称 measured -> 拒绝")

print("== positives (each must pass with exit 0) ==")
for name in ("evidence-index.start.json", "evidence-index.json"):
    path = INDEX / name
    proc = subprocess.run([PY, "-B", str(CHECKER), str(path)], capture_output=True, text=True)
    print(f"    exit={proc.returncode}  checker {name}: {(proc.stdout.strip().splitlines() or [''])[0]}")
    expect(proc.returncode == 0, f"pos1 正常文件校验通过：{name}")

proc = subprocess.run([PY, "-B", str(BUILDER), "--check"], capture_output=True, text=True)
print(f"    exit={proc.returncode}  builder --check: {(proc.stdout + proc.stderr).strip().splitlines()[0]}")
expect(proc.returncode == 0, "pos2 重建无漂移（builder --check 退出 0）")

s_start, s_end = START["summary"], END["summary"]
expect(s_start["total"] == s_end["total"] == 100, "pos3a 起止均为 100 行")
expect(s_start["status"]["measured"] <= s_end["status"]["measured"], "pos3b 末态 measured 不少于起点")
expect(s_start["dual_verified"] == s_end["dual_verified"], "pos3c 双端口径起止一致（仅 replay-dual 可给）")
expect(s_start["python_registered"] == s_end["python_registered"] == 31, "pos3d 注册数起止均为 31")
for name, s in (("start", s_start), ("end", s_end)):
    expect(sum(s["status"].values()) == s["total"], f"pos3e {name} 状态计数合计=100")
    expect(sum(g["total"] for g in s["by_group"].values()) == s["total"], f"pos3f {name} 分组合计=100")
    rows_measured = sum(1 for r in (START if name == "start" else END)["mappings"] if r["status"] == "measured")
    expect(rows_measured == s["status"]["measured"], f"pos3g {name} summary.measured 与逐行一致")

print("== pointer stability (deterministic output under baseline re-runs) ==")
# pos4a: the serialized index must never name a concrete java-baseline run
# directory ("runs/run-…"); historical evidence record paths are fixed files
# under iterations/… and are not affected by this pattern.
for name in ("evidence-index.json", "evidence-index.start.json"):
    text = (INDEX / name).read_text(encoding="utf-8")
    hits = re.findall(r"runs/run-[A-Za-z0-9]*", text)
    print(f"    hits in {name}: {hits or 'none'}")
    expect(not hits, f"pos4a {name} 序列化输出中不含 runs/run- 具体运行目录")

# pos4b: advance latest.json to an equivalent successful run inside a copied
# batch tree; the builder's --check must still report NO-DRIFT.
ws = Path(tempfile.mkdtemp(prefix="pir19-pointer-swap-"))
try:
    (ws / "pir").mkdir()
    shutil.copytree(BATCH, ws / "pir" / BATCH.name)
    (ws / "tradepulse-bootstrap").mkdir()
    shutil.copytree(REPO / "tradepulse-bootstrap/src", ws / "tradepulse-bootstrap/src")
    (ws / "runtime" / "python").mkdir(parents=True)
    shutil.copytree(REPO / "runtime/python/tradepulse_runtime", ws / "runtime/python/tradepulse_runtime")
    shutil.copytree(REPO / "runtime/python/tests", ws / "runtime/python/tests")

    cbase = ws / "pir" / BATCH.name / "iterations/019/evidence/java-baseline"
    latest = json.loads((cbase / "latest.json").read_text(encoding="utf-8"))
    old_results = str(latest.get("results", ""))
    new_run = "runs/run-20261127T999999-checkswap"
    new_results = f"{new_run}/results.json"
    (cbase / new_run).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cbase / old_results, cbase / new_results)
    latest["run_dir"] = new_run
    latest["results"] = new_results
    (cbase / "latest.json").write_text(json.dumps(latest, indent=2) + "\n", encoding="utf-8")

    proc = subprocess.run(
        [PY, "-B", str(ws / "pir" / BATCH.name / "iterations/019/evidence/index/build_evidence_index.py"), "--check"],
        cwd=ws, capture_output=True, text=True)
    first = (proc.stdout.strip().splitlines() or ["<no output>"])[0]
    print(f"    exit={proc.returncode}  {first}")
    expect(proc.returncode == 0 and "NO-DRIFT" in proc.stdout,
           "pos4b 指针推进到等价成功运行后 --check 仍 NO-DRIFT")
    swapped_text = (ws / "pir" / BATCH.name / "iterations/019/evidence/index/evidence-index.json").read_text(encoding="utf-8")
    expect(re.search(r"runs/run-", swapped_text) is None,
           "pos4c 副本重建后的索引同样不含被替换前运行的具体目录名")
finally:
    shutil.rmtree(ws, ignore_errors=True)

print("== full-row audit (all 100 rows) ==")
records = builder.scan_records()
manual_notes = {
    k: str(v.get("response_note", "") or "")
    for k, v in json.loads((INDEX / "annotations" / "mappings.json").read_text(encoding="utf-8"))["mappings"].items()
}
all_paths = {str(r["path"]) for r in END["mappings"]}
audit_fail = 0
tests_checked = 0
for row in END["mappings"]:
    key = f"{row['method']} {row['path']}"
    problems: list[str] = []
    for item in row.get("java_tests", []):
        cls, _, meth = str(item["test"]).partition("#")
        files = sorted((REPO / "tradepulse-bootstrap/src/test/java").rglob(f"{cls}.java"))
        if not files:
            problems.append(f"{item['test']}: file missing")
            continue
        text = files[0].read_text(encoding="utf-8")
        bodies = checker.java_methods(text)
        if meth not in bodies:
            problems.append(f"{item['test']}: method missing")
            continue
        body_start = checker.method_body_offsets(text).get(meth)
        if body_start is None or not checker.is_test_method(text, body_start):
            problems.append(f"{item['test']}: not an @Test method")
            continue
        if str(item["kind"]) == "direct":
            tests_checked += 1
            blocked = checker.blocked_literals(row["path"], all_paths)
            hits = [e for v, e in checker.request_calls(bodies[meth], text)
                    if checker.match_request(v, e, row["method"], row["path"], blocked)]
            if not hits:
                problems.append(f"{item['test']}: no same-verb same-route request in method body")
        else:
            tests_checked += 1
            import re as _re
            m = _re.search(r"helper\s+([A-Za-z_][A-Za-z0-9_]*)", str(item["basis"]))
            if m is None:
                problems.append(f"{item['test']}: indirect basis lacks 'helper <name>'")
            elif m.group(1) not in bodies:
                problems.append(f"{item['test']}: helper {m.group(1)} missing in {cls}")
            else:
                blocked = checker.blocked_literals(row["path"], all_paths)
                hits = [e for v, e in checker.request_calls(bodies[m.group(1)], text)
                        if checker.match_request(v, e, row["method"], row["path"], blocked)]
                if not hits:
                    problems.append(f"{item['test']}: helper {m.group(1)} issues no matching request")
    expected_response = builder.resolve_response(str(row.get("return_type", "")), records, key, manual_notes)
    if row.get("response") != expected_response:
        problems.append(f"response mismatch: {row.get('response')} != {expected_response}")
    if row["status"] == "measured" or row.get("dual_verified"):
        support = []
        for eid in row.get("evidence", []):
            entry = get_entry(END, eid)
            covers = [str(c) for c in entry.get("covers", [])]
            if key in covers and str(entry.get("kind")) in ("replay-java", "replay-dual") \
                    and entry.get("record_status") == "PASS":
                support.append(eid)
        if row["status"] == "measured" and not support:
            problems.append("measured without a PASS replay record")
        if row.get("dual_verified") and not any(
                get_entry(END, eid).get("kind") == "replay-dual" for eid in support):
            problems.append("dual_verified without a PASS replay-dual record")
    if problems:
        audit_fail += 1
        print(f"    ANOMALY {key}: {'; '.join(problems)}")
print(f"    audited 100 rows, {tests_checked} java_tests attributions re-verified against source")
expect(audit_fail == 0, "full-row audit 零异常")

print()
if failures:
    print(f"CHECK INDEX: {len(failures)} unexpected result(s)")
    for f in failures:
        print(f"  - {f}")
    raise SystemExit(1)
print("CHECK INDEX: all negatives rejected, all positives passed, full-row audit clean")
raise SystemExit(0)
