"""Round 21 acceptance harness for the evidence index (read-only).

Run from the repository root:
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/021/evidence/checks/check_index.py

Sections (the round 19/20 harness is ported in full; round 21 adds the two
review-fix negative classes and fix-1 gate unit cases):

  negatives  - every mutation must be REJECTED (checker exit 1):
               neg1..neg6  the round 18/19 counter-examples (failing record as
                           measured, fake dual, sibling-route test, wrong
                           response field, manual measured upgrade, missing
                           result file);
               neg7..neg10 the round 20 phase-1 additions (nested apiSymbol,
                           covers-only claim, absent scenario marker, silently
                           dropped mapping_support while stored status keeps
                           claiming it);
               neg11..neg15 the round 20 phase-2 additions (script-request
                           rule: self-consistent forgeries for /auth/me and
                           the old Binance GET, sibling-route forgery, verb
                           forgery, swapped script);
               neg16..neg18 the round 20 phase-2 pointer forgeries (dual
                           candles without python replay, forged FAIL status,
                           forged instruments gate);
               neg19..neg22 the ROUND 21 additions:
                           neg19 stored pointer_gate detail hides the missing
                                python kind (recomputed missing_backend_kinds
                                disagrees) -> rejected;
                           neg20 ev-008 claims /crypto/checkpoints with its
                                candles scenarios (stored support cell written
                                consistently) -> rejected, the emit scope only
                                ever POSTs candles;
                           neg21 an ev-009 day-aggregate-write scenario
                                claimed for /crypto/checkpoints -> rejected;
                           neg22 the review counterexample: ev-016's
                                input-matrix scenario claimed for candles AND
                                the stored support cell forged consistently
                                -> rejected by the recomputed attribution
                                (the matrix summary derives from run_matrix,
                                which only requests /checkpoints).
  positives  - the pristine files validate, the builder rebuilds without
               drift, start/end counts are self-consistent (round 21: the
               start snapshot is as-of 20 and carries 14/77/9 with dual 4,
               the end state as-of 21 carries the same 14/77/9 dual 4,
               registered 31/100 on the frozen inputs).
  pointer    - pos4: deterministic output never names a concrete run
               directory and survives an equivalent pointer advance;
               pos5: the generalized stable-pointer contract unit-tested on a
               CONSTRUCTED results.json in a temp dir - builder and checker
               (independent implementations) must agree - now INCLUDING the
               round 21 fix-1 cases: a required kind without an instance, a
               phantom replayed_on instance, and a zero-observation instance
               each void the affected gates in BOTH implementations.
  full-row   - automatic audit of ALL 100 rows: java_tests attributions
               re-verified against source, response fields equal record
               components, every measured/dual_verified row rests on entries
               whose independently recomputed support includes this exact
               mapping.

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
INDEX = BATCH / "iterations/021/evidence/index"
CHECKER = INDEX / "check_evidence_index.py"
BUILDER = INDEX / "build_evidence_index.py"
PY = sys.executable

CANDLES = "POST /internal/v1/marketdata/crypto/candles"
CHECKPOINTS = "POST /internal/v1/marketdata/crypto/checkpoints"


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_module(CHECKER, "pir21_check_evidence_index")
builder = load_module(BUILDER, "pir21_build_evidence_index")

START = json.loads((INDEX / "evidence-index.start.json").read_text(encoding="utf-8"))
END = json.loads((INDEX / "evidence-index.json").read_text(encoding="utf-8"))

failures: "list[str]" = []


def run_checker(data: dict, name: str) -> int:
    """Validate a mutated copy; the temp file must keep the canonical name so
    the checker's mode expectation matches."""
    with tempfile.TemporaryDirectory(prefix="pir21-check-index-") as temp:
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
row = get_row(d, CHECKPOINTS)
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

d = copy.deepcopy(END)
row = get_row(d, "GET /internal/v1/marketdata/binance-futures/checkpoints")
row["expected"] = row["expected"].replace(
    "BinanceFuturesCheckpoint(symbol,", "BinanceFuturesCheckpoint(apiSymbol,", 1)
expect(run_checker(d, "evidence-index.json") != 0,
       "neg7 嵌套字段名写错（BinanceFuturesCheckpoint(apiSymbol,…））-> 拒绝")

d = copy.deepcopy(END)
eid = "ev-017-probe-duplicates"
get_entry(d, eid)["covers"].append("GET /api/v1/auth/me")
me = get_row(d, "GET /api/v1/auth/me")
me["evidence"].append(eid)
me["status"] = "measured"
me["basis"] = f"{eid}（replay-dual PASS）"
me["dual_verified"] = True
me["missing"] = ""
d["summary"]["status"]["measured"] += 1
d["summary"]["status"]["partial"] -= 1
d["summary"]["dual_verified"] += 1
expect(run_checker(d, "evidence-index.json") != 0,
       "neg8 只往 covers 加映射（无场景声明）并把行升级为 measured+dual -> 拒绝")

d = copy.deepcopy(END)
entry = get_entry(d, "ev-008-compare-java")
entry["mapping_support"][0]["scenarios"][0]["require_all"] = [
    "java status: 200", "python status: 200", "comparison: MATCH-TYPO"]
expect(run_checker(d, "evidence-index.json") != 0,
       "neg9 声明的场景在记录文件里定位不到（标记拼错）-> 拒绝")

d = copy.deepcopy(END)
entry = get_entry(d, "ev-017-probe-duplicates")
entry["mapping_support"] = [item for item in entry["mapping_support"]
                            if item["mapping"] != CANDLES]
expect(run_checker(d, "evidence-index.json") != 0,
       "neg10 悄悄删掉某映射的场景声明而存储的支持状态未变 -> 拒绝")

# round 20 phase 2 (B 验收返修): the replay script must mechanically issue the
# declared METHOD /full/path — self-consistent forgeries that also rewrite the
# stored mapping_support_status must now be rejected.
BF_GET = "GET /internal/v1/marketdata/binance-futures/checkpoints"

d = copy.deepcopy(END)
e8 = get_entry(d, "ev-008-compare-java")
e8["covers"].append("GET /api/v1/auth/me")
e8["mapping_support"].append({"mapping": "GET /api/v1/auth/me", "dual": True,
                              "scenarios": copy.deepcopy(e8["mapping_support"][0]["scenarios"])})
e8["mapping_support_status"]["GET /api/v1/auth/me"] = {"supported": True, "dual": True}
me = get_row(d, "GET /api/v1/auth/me")
me["evidence"].append("ev-008-compare-java")
me["dual_verified"] = True
d["summary"]["dual_verified"] += 1
expect(run_checker(d, "evidence-index.json") != 0,
       "neg11 自洽伪造：candles 场景冒充给 /auth/me 且存储状态一并写对 -> 拒绝（脚本从未请求）")

d = copy.deepcopy(END)
e8 = get_entry(d, "ev-008-compare-java")
e8["covers"].append(BF_GET)
e8["mapping_support"].append({"mapping": BF_GET, "dual": True,
                              "scenarios": copy.deepcopy(e8["mapping_support"][0]["scenarios"])})
e8["mapping_support_status"][BF_GET] = {"supported": True, "dual": True}
bf_row = get_row(d, BF_GET)
bf_row["evidence"].append("ev-008-compare-java")
bf_row["dual_verified"] = True
d["summary"]["dual_verified"] += 1
expect(run_checker(d, "evidence-index.json") != 0,
       "neg12 自洽伪造：candles 场景冒充给旧 Binance GET 且存储状态一并写对 -> 拒绝（脚本从未请求）")

d = copy.deepcopy(END)
e8 = get_entry(d, "ev-008-compare-java")
e8["covers"].append(CHECKPOINTS)
e8["mapping_support"].append({"mapping": CHECKPOINTS, "dual": False,
                              "scenarios": copy.deepcopy(e8["mapping_support"][0]["scenarios"])})
e8["mapping_support_status"][CHECKPOINTS] = {"supported": True, "dual": False}
expect(run_checker(d, "evidence-index.json") != 0,
       "neg13 兄弟路由伪造：只请求 /crypto/candles 的脚本声明 /crypto/checkpoints -> 拒绝")

d = copy.deepcopy(END)
e8 = get_entry(d, "ev-008-compare-java")
verb_fake = "GET /internal/v1/marketdata/crypto/candles"
e8["covers"] = [verb_fake]
e8["mapping_support"][0]["mapping"] = verb_fake
e8["mapping_support_status"] = {verb_fake: {"supported": True, "dual": True}}
expect(run_checker(d, "evidence-index.json") != 0,
       "neg14 动词伪造：只 POST 的脚本声明 GET /crypto/candles -> 拒绝")

d = copy.deepcopy(END)
e8 = get_entry(d, "ev-008-compare-java")
e8["script"] = "iterations/004/evidence/review-java-interop-708.py"
expect(run_checker(d, "evidence-index.json") != 0,
       "neg15 脚本换成不含该路径的其他现存文件 -> 拒绝")

# round 20 phase 2 (并入 020 指针后的新反例)
CANDLES_GET = "GET /api/v1/marketdata/candles"

d = copy.deepcopy(END)
dual_entry = get_entry(d, "ev-020-marketdata-read-dual")
dual_entry["covers"].append(CANDLES_GET)
dual_entry["pointer_gate"]["gate"][CANDLES_GET] = True
dual_entry["pointer_gate"]["passing"].append(CANDLES_GET)
candles_row = get_row(d, CANDLES_GET)
candles_row["evidence"].append("ev-020-marketdata-read-dual")
candles_row["dual_verified"] = True
d["summary"]["dual_verified"] += 1
expect(run_checker(d, "evidence-index.json") != 0,
       "neg16 dual 条目伪造 candles 双端（本次仅 clone-java 回放）-> 拒绝")

d = copy.deepcopy(END)
md_java = get_entry(d, "ev-020-marketdata-read-java")
md_java["record_status"] = "FAIL"
md_java["record_status_detail"] = "pointer exit_code=1 (伪造)"
expect(run_checker(d, "evidence-index.json") != 0,
       "neg17 行情指针条目状态被伪造成 FAIL 而行仍计 measured -> 拒绝（重算为 PASS≠存储 FAIL）")

d = copy.deepcopy(END)
dual_entry = get_entry(d, "ev-020-marketdata-read-dual")
dual_entry["pointer_gate"]["gate"]["GET /api/v1/marketdata/instruments"] = False
expect(run_checker(d, "evidence-index.json") != 0,
       "neg18 存储门槛被伪造成 instruments FAIL 而行仍计 dual -> 拒绝（重算门槛为 True≠存储）")

# round 21 additions: fix-1 stored-detail forgery + fix-2 forged scenario claims
d = copy.deepcopy(END)
dual_entry = get_entry(d, "ev-020-marketdata-read-dual")
dual_entry["pointer_gate"]["missing_backend_kinds"] = ["java"]
expect(run_checker(d, "evidence-index.json") != 0,
       "neg19 存储门槛细节伪报缺失种类 ['java'] -> 拒绝（重算 []≠存储 ['java']）")

d = copy.deepcopy(END)
e8 = get_entry(d, "ev-008-compare-java")
e8["covers"].append(CHECKPOINTS)
e8["mapping_support"].append({"mapping": CHECKPOINTS, "dual": True,
                              "scenarios": copy.deepcopy(e8["mapping_support"][0]["scenarios"])})
e8["mapping_support_status"][CHECKPOINTS] = {"supported": True, "dual": True,
                                             "scenarios": ["same-signature-dual-write-compare"]}
expect(run_checker(d, "evidence-index.json") != 0,
       "neg20 ev-008 用 candles 场景冒充 /crypto/checkpoints 且存储单元写一致 -> 拒绝"
       "（发出作用域只请求 candles，归属交集不含 checkpoints）")

d = copy.deepcopy(END)
e9 = get_entry(d, "ev-009-ingest-suite")
e9["covers"].append(CHECKPOINTS)
e9["mapping_support"].append({"mapping": CHECKPOINTS, "dual": True,
                              "scenarios": copy.deepcopy(
                                  next(i for i in e9["mapping_support"]
                                       if i["mapping"] == CANDLES)["scenarios"][:1])})
e9["mapping_support_status"][CHECKPOINTS] = {"supported": True, "dual": True,
                                             "scenarios": ["day-aggregate-write"]}
expect(run_checker(d, "evidence-index.json") != 0,
       "neg21 ev-009 的 day-aggregate-write 场景错配给 /crypto/checkpoints -> 拒绝（归属交集只含 candles）")

d = copy.deepcopy(END)
e16 = get_entry(d, "ev-016-probe-checkpoints")
support = next(i for i in e16["mapping_support"] if i["mapping"] == CHECKPOINTS)
matrix = next(s for s in support["scenarios"] if s["id"] == "input-matrix-parity")
e16["covers"].append(CANDLES)
e16["mapping_support"].append({"mapping": CANDLES, "dual": True, "scenarios": [matrix]})
e16["mapping_support_status"][CANDLES] = {"supported": True, "dual": True,
                                          "scenarios": ["input-matrix-parity"]}
expect(run_checker(d, "evidence-index.json") != 0,
       "neg22 评审反例：input-matrix 场景冒充给 candles 且存储单元一并伪造 -> 拒绝"
       "（派生喂给收窄：矩阵摘要只能为 run_matrix 实际请求的 /checkpoints 背书）")

# round 21 rework additions: order/duplicate invariance, wide anchors, and the
# dual side-coverage rule (marker-mode analog of review defect 1).
d = copy.deepcopy(END)
e16 = get_entry(d, "ev-016-probe-checkpoints")
support = next(i for i in e16["mapping_support"] if i["mapping"] == CHECKPOINTS)
matrix = copy.deepcopy(next(s for s in support["scenarios"] if s["id"] == "input-matrix-parity"))
matrix["require_all"] = list(reversed(matrix["require_all"]))
e16["covers"].append(CANDLES)
e16["mapping_support"].append({"mapping": CANDLES, "dual": True, "scenarios": [matrix]})
e16["mapping_support_status"][CANDLES] = {"supported": True, "dual": True,
                                          "scenarios": ["input-matrix-parity"]}
expect(run_checker(d, "evidence-index.json") != 0,
       "neg23 评审反例 V1：同一组标记只调换顺序（rc=0 在前）且存储单元伪造一致 -> 拒绝"
       "（归属对标记顺序不变，派生喂给对全部候选生效，无任何位置条件）")

d = copy.deepcopy(END)
e16 = get_entry(d, "ev-016-probe-checkpoints")
matrix_dup = {"id": "input-matrix-parity",
              "require_all": ["rc=0", "matrix parity=True mismatches=[]",
                              "matrix parity=True mismatches=[]"],
              "forbid_any": ["parity=False"]}
e16["covers"].append(CANDLES)
e16["mapping_support"].append({"mapping": CANDLES, "dual": True, "scenarios": [matrix_dup]})
e16["mapping_support_status"][CANDLES] = {"supported": True, "dual": True,
                                          "scenarios": ["input-matrix-parity"]}
expect(run_checker(d, "evidence-index.json") != 0,
       "neg24 评审反例 V4：重复标记（rc=0 与矩阵摘要各出现两次）且存储单元伪造一致 -> 拒绝"
       "（归属对重复标记不变）")

# neg25: constructed WIDE-ANCHOR case (unit level, both implementations).
# The synthetic script's run() emits the record marker while its helper posts
# to TWO different mappings; the run() scope has no narrowing derivation
# literals, so the attributable set is {checkpoints, candles} — ambiguous,
# voided for BOTH claimed mappings in BOTH implementations.
with tempfile.TemporaryDirectory(prefix="pir21-wide-anchor-") as wide_tmp:
    wide_script = Path(wide_tmp) / "wide_probe.py"
    wide_script.write_text(
        'A_PATH = "/internal/v1/marketdata/crypto/checkpoints"\n'
        'B_PATH = "/internal/v1/marketdata/crypto/candles"\n'
        "def post_both(port):\n"
        "    r1 = client.post(f\"http://127.0.0.1:{port}{A_PATH}\")\n"
        "    r2 = client.post(f\"http://127.0.0.1:{port}{B_PATH}\")\n"
        "    return r1, r2\n"
        "def run(port):\n"
        "    post_both(port)\n"
        "    print(\"probe ok: status fine\")\n",
        encoding="utf-8")
    wide_entry = {"id": "wide-anchor-unit", "script": str(wide_script),
                  "record": [str(wide_script)], "kind": "replay-dual"}
    wide_hits = {"probe ok: status fine": ["record.txt:3"]}
    scenario_wide = {"id": "wide-probe", "require_all": ["probe ok: status fine"]}
    for impl_name, impl in (("builder", builder.scenario_attribution),
                            ("checker", checker.attribute_scenario)):
        for claimed in (CHECKPOINTS, CANDLES):
            ok_wide, why_wide, _ev = impl(wide_entry, scenario_wide, claimed, wide_hits)
            print(f"    wide-anchor[{impl_name} -> {claimed}]: supported={ok_wide} "
                  f"reason={why_wide[:120]}")
            expect(not ok_wide and "ambiguous wide anchor" in why_wide,
                   f"neg25 宽锚点（交集含两个映射）{impl_name} 对 {claimed} 声明双向不可归属 -> 拒绝")

# neg26/neg27: dual claims backed by a single-side scenario group only.
for label, side_marker in (
        ("neg26 仅 Java 侧标记的场景组声明 dual", "[PASS] java identifier BINANCE/SPOT status | 200"),
        ("neg27 仅 Python 侧标记的场景组声明 dual", "[PASS] python identifier BINANCE/SPOT status | 200")):
    d = copy.deepcopy(END)
    e16 = get_entry(d, "ev-016-probe-checkpoints")
    support = next(i for i in e16["mapping_support"] if i["mapping"] == CHECKPOINTS)
    support["scenarios"] = [{"id": "single-side-obs", "require_all": [side_marker]}]
    support_side = "python" if "python" in side_marker else "java"
    e16["mapping_support_status"][CHECKPOINTS] = {
        "supported": True, "dual": True, "scenarios": ["single-side-obs"]}
    expect(run_checker(d, "evidence-index.json") != 0,
           f"{label} -> 拒绝（重算 supported=True 保留单端支撑但 dual=False，"
           f"覆盖检查只见到 {support_side} 侧标记；存储 dual=True≠重算 False）")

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
expect(s_start["status"]["measured"] == 14 and s_end["status"]["measured"] == 14,
       "pos3b 起点（as-of 20）measured 14 = 末态（as-of 21）14（021 仅新增 candles GET 的双端口径，java 单端原有）")
expect(s_start["status"]["partial"] == 77 and s_end["status"]["partial"] == 77,
       "pos3b2 partial 起止均为 77")
expect(s_start["status"]["pending"] == 9 and s_end["status"]["pending"] == 9,
       "pos3b3 pending 起止均为 9")
expect(s_start["dual_verified"] == 4 and s_end["dual_verified"] == 5,
       "pos3c 起点 dual 4（2 crypto 场景 + 2 instruments 指针）→ 末态 5（+ candles GET 经 ev-021-marketdata-candles-dual）")
expect(s_start["python_registered"] == s_end["python_registered"] == 32, "pos3d 注册数起止均为 32（backlog 68 + 实际 OpenAPI 独立比对）")
expect(s_start["python_backlog"] == s_end["python_backlog"] == 68, "pos3d2 待办数起止均为 68")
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

# pos4b: advance ALL THREE stable pointers (019 engine for the start snapshot,
# 020 engine and 020 marketdata for the end state) to equivalent successful
# runs inside a copied batch tree; the builder's --check must still report
# NO-DRIFT for both modes.
ws = Path(tempfile.mkdtemp(prefix="pir21-pointer-swap-"))
try:
    (ws / "pir").mkdir()
    shutil.copytree(BATCH, ws / "pir" / BATCH.name)
    (ws / "tradepulse-bootstrap").mkdir()
    shutil.copytree(REPO / "tradepulse-bootstrap/src", ws / "tradepulse-bootstrap/src")
    (ws / "runtime" / "python").mkdir(parents=True)
    shutil.copytree(REPO / "runtime/python/tradepulse_runtime", ws / "runtime/python/tradepulse_runtime")
    shutil.copytree(REPO / "runtime/python/tests", ws / "runtime/python/tests")

    for rel_dir in ("iterations/019/evidence/java-baseline",
                    "iterations/020/evidence/java-baseline",
                    "iterations/020/evidence/marketdata-read",
                    "iterations/021/evidence/marketdata-candles"):
        cbase = ws / "pir" / BATCH.name / rel_dir
        latest = json.loads((cbase / "latest.json").read_text(encoding="utf-8"))
        old_results = str(latest.get("results", ""))
        new_run = "runs/run-20261127T999999-checkswap"
        new_results = f"{new_run}/results.json"
        (cbase / new_run).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cbase / old_results, cbase / new_results)
        latest["run_dir"] = new_run
        latest["results"] = new_results
        (cbase / "latest.json").write_text(json.dumps(latest, indent=2) + "\n", encoding="utf-8")

    copy_builder = ws / "pir" / BATCH.name / "iterations/021/evidence/index/build_evidence_index.py"
    proc = subprocess.run([PY, "-B", str(copy_builder), "--as-of", "19"],
                          cwd=ws, capture_output=True, text=True)
    print(f"    exit={proc.returncode}  {(proc.stdout.strip().splitlines() or ['<no output>'])[0]}")
    expect(proc.returncode == 0, "pos4b-0 四个指针（019 引擎、020 引擎/行情、021 candles）同时推进后起点快照重建成功")
    proc = subprocess.run([PY, "-B", str(copy_builder), "--check"],
                          cwd=ws, capture_output=True, text=True)
    first = (proc.stdout.strip().splitlines() or ["<no output>"])[0]
    print(f"    exit={proc.returncode}  {first}")
    expect(proc.returncode == 0 and "NO-DRIFT" in proc.stdout,
           "pos4b 指针推进到等价成功运行后 --check 仍 NO-DRIFT")
    swapped_text = (ws / "pir" / BATCH.name / "iterations/021/evidence/index/evidence-index.json").read_text(encoding="utf-8")
    expect(re.search(r"runs/run-", swapped_text) is None,
           "pos4c 副本重建后的索引同样不含被替换前运行的具体目录名")
finally:
    shutil.rmtree(ws, ignore_errors=True)

print("== pointer generalization (constructed results, builder vs checker) ==")
# pos5: build synthetic results.json shapes in a temp dir and run BOTH
# independent gate implementations (builder.pointer_gate / checker's local
# recompute) over a monkeypatched pointer location. Nothing in the repository
# is modified.


def _run_gate_case(name: str, results_doc: dict, latest_doc: dict,
                   kinds: "list[str] | None" = None,
                   impl: str = "builder") -> "tuple[set, list[str], dict] | None":
    """Construct a pointer run in a temp dir and evaluate the gate through a
    synthetic pointer-mode FORM whose record[0] points at it."""
    temp = tempfile.mkdtemp(prefix="pir21-pointer-gen-")
    (Path(temp) / "results.json").write_text(json.dumps(results_doc), encoding="utf-8")
    (Path(temp) / "latest.json").write_text(json.dumps(latest_doc), encoding="utf-8")
    (Path(temp) / "reference.json").write_text("{}", encoding="utf-8")
    form = {"record": [str(Path(temp) / "latest.json")],
            "result_read": {"mode": "java-baseline",
                            "require_backend_kinds": kinds or ["java"]}}
    try:
        if impl == "builder":
            return builder.pointer_gate_for(form, 20)
        return checker.recompute_pointer_gate(20, form)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _assertions_for(mapping_key: str, instances: "list[str]", result: str = "PASS") -> "list[dict]":
    out = []
    for inst in instances:
        out.append({"id": f"{inst}:s01.http", "clone": inst, "mapping": mapping_key,
                    "kind": "http", "expect": 200, "actual": 200, "result": result})
    return out


def _mapping(method: str, path: str, replayed: "list[str]", status: str = "PASS") -> dict:
    return {"method": method, "path": path, "status": status, "replayed_on": replayed}


JAVA_ONLY = {
    "GET /api/v1/auth/me": ["clone-a", "clone-b"],
}
DUAL_MAPPING = "POST /internal/v1/marketdata/crypto/candles"

case_a = {
    "clones": ["clone-a", "clone-b"],
    "mappings": [_mapping("GET", "/api/v1/auth/me", JAVA_ONLY["GET /api/v1/auth/me"])],
    "assertions": _assertions_for("GET /api/v1/auth/me", JAVA_ONLY["GET /api/v1/auth/me"]),
}
latest_a = {"schema": "pir19-java-baseline-latest/1", "exit_code": 0,
            "results": "results.json", "reference": "reference.json"}
res = _run_gate_case("legacy-shape", case_a, latest_a)
if res is None:
    expect(False, "pos5a legacy-shape gate ran")
else:
    passing, problems, detail = res
    expect(("GET", "/api/v1/auth/me") in passing and detail.get("clones_ok") is True,
           "pos5a 无 backends 时 clones 全部按 java 实例判定（ev-019 行为不变）")
    res_a_checker = _run_gate_case("legacy-shape-checker", case_a, latest_a, impl="checker")
    if res_a_checker is None:
        expect(False, "pos5b checker gate ran")
    else:
        normalized = dict(res_a_checker[2])
        normalized["pointer"] = detail.get("pointer")  # temp dir names differ per run
        expect(res_a_checker[0] == passing and normalized == detail,
               "pos5b 构建器与校验器（两套独立实现）对同一构造结果判定一致")

case_b = {
    "backends": {"clone-a": {"kind": "java"}, "py-1": {"kind": "python"}},
    "mappings": [_mapping("POST", "/internal/v1/marketdata/crypto/candles", ["clone-a", "py-1"]),
                 _mapping("GET", "/api/v1/auth/me", ["clone-a"])],
    "assertions": _assertions_for(DUAL_MAPPING, ["clone-a", "py-1"])
                  + _assertions_for("GET /api/v1/auth/me", ["clone-a"]),
}
latest_b = {"schema": "pir20-java-baseline-latest/1", "exit_code": 0,
            "results": "results.json", "reference": "reference.json"}
res = _run_gate_case("dual-backend", case_b, latest_b, kinds=["java", "python"])
if res is None:
    expect(False, "pos5c dual-backend gate ran")
else:
    passing, problems, detail = res
    expect(("POST", "/internal/v1/marketdata/crypto/candles") in passing,
           "pos5c java+python 双实例都有步骤与 PASS 断言的映射通过")
    expect(("GET", "/api/v1/auth/me") not in passing,
           "pos5d 只有 java 实例回放的映射不满足 require ['java','python']")
res_c = _run_gate_case("dual-backend-checker", case_b, latest_b, kinds=["java", "python"], impl="checker")
if res_c is None:
    expect(False, "pos5c2 checker gate ran")
else:
    normalized_c = dict(res_c[2])
    normalized_c["pointer"] = detail.get("pointer")
    expect(res_c[0] == passing and normalized_c == detail,
           "pos5c2 校验器独立实现对同一构造结果判定一致")

case_c = {
    "backends": {"clone-a": {"kind": "java"}, "py-1": {"kind": "python"}},
    "mappings": [_mapping("POST", "/internal/v1/marketdata/crypto/candles", ["clone-a", "py-1"])],
    "assertions": _assertions_for(DUAL_MAPPING, ["clone-a"])
                  + _assertions_for(DUAL_MAPPING, ["py-1"], result="FAIL"),
}
res = _run_gate_case("python-fail", case_c, latest_b, kinds=["java", "python"])
if res is None:
    expect(False, "pos5e python-fail gate ran")
else:
    passing, problems, detail = res
    expect(("POST", "/internal/v1/marketdata/crypto/candles") not in passing
           and any(p.startswith("POST /internal/v1/marketdata/crypto/candles: gate failed")
                   and "py-1" in p for p in problems),
           "pos5e python 实例断言 FAIL 时映射不通过且 problems 指明实例")

print("== fix-1 gate negatives (constructed results, builder vs checker) ==")
# pos6: the round 21 fix-1 cases on constructed results — a required kind
# without an instance, a phantom replayed_on instance and a missing
# step/passed assertion each void the affected gates in BOTH implementations,
# with the java-only entry shape untouched.

def _gate_pair(name: str, results_doc: dict, kinds: "list[str]"):
    """Run the constructed results through BOTH gate implementations."""
    latest = {"schema": "pir20-java-baseline-latest/1", "exit_code": 0,
              "results": "results.json", "reference": "reference.json"}
    res_b = _run_gate_case(name, results_doc, latest, kinds=kinds, impl="builder")
    res_c = _run_gate_case(name + "-checker", results_doc, latest, kinds=kinds, impl="checker")
    assert res_b is not None and res_c is not None, name
    return res_b, res_c

DUAL_MAPPING_KEY = "POST /internal/v1/marketdata/crypto/candles"

case_missing_kind = {
    "backends": {"clone-java": {"kind": "java"}, "clone-b": {"kind": "java"}},
    "mappings": [_mapping("POST", "/internal/v1/marketdata/crypto/candles",
                          ["clone-java", "clone-b"])],
    "assertions": _assertions_for(DUAL_MAPPING_KEY, ["clone-java", "clone-b"]),
}
res_b, res_c = _gate_pair("missing-python-kind", case_missing_kind, ["java", "python"])
expect(DUAL_MAPPING_KEY not in {f"{m} {p}" for m, p in res_b[0]}
       and res_b[2]["clones_ok"] is False
       and res_b[2]["missing_backend_kinds"] == ["python"]
       and res_c[2]["missing_backend_kinds"] == ["python"],
       "pos6a 缺 python 实例：两种实现的门槛全部为假且 missing_backend_kinds=['python'] 一致")

case_missing_java = {
    "backends": {"clone-java": {"kind": "python"}, "clone-b": {"kind": "python"}},
    "mappings": [_mapping("GET", "/api/v1/auth/me", ["clone-java", "clone-b"])],
    "assertions": _assertions_for("GET /api/v1/auth/me", ["clone-java", "clone-b"]),
}
res_b, res_c = _gate_pair("missing-java-kind", case_missing_java, ["java"])
expect(("GET", "/api/v1/auth/me") not in res_b[0]
       and res_b[2]["missing_backend_kinds"] == ["java"]
       and res_c[2]["missing_backend_kinds"] == ["java"],
       "pos6b 缺 java 实例：java-only 条目的门槛同样作废（不再回落到外名实例）")

case_phantom = {
    "backends": {"clone-java": {"kind": "java"}},
    "mappings": [_mapping("GET", "/api/v1/auth/me", ["clone-java", "clone-ghost"])],
    "assertions": _assertions_for("GET /api/v1/auth/me", ["clone-java"]),
}
res_b, res_c = _gate_pair("phantom-replayed", case_phantom, ["java"])
expect(("GET", "/api/v1/auth/me") not in res_b[0] and ("GET", "/api/v1/auth/me") not in res_c[0]
       and any("phantom" in p for p in res_b[1]) and any("phantom" in p for p in res_c[1]),
       "pos6c replayed_on 列出幻影实例：门槛为假且两套实现的 problems 都指明幻影")

case_zero_obs = {
    "backends": {"clone-java": {"kind": "java"}, "clone-python": {"kind": "python"}},
    "mappings": [_mapping("GET", "/api/v1/auth/me", ["clone-java", "clone-python"])],
    "assertions": _assertions_for("GET /api/v1/auth/me", ["clone-java"]),
}
res_b, res_c = _gate_pair("zero-observation-instance", case_zero_obs, ["java", "python"])
expect(("GET", "/api/v1/auth/me") not in res_b[0] and ("GET", "/api/v1/auth/me") not in res_c[0]
       and any("clone-python" in p for p in res_b[1]) and any("clone-python" in p for p in res_c[1]),
       "pos6d 后端种类有实例但该映射零观察：门槛为假且 problems 指明实例")

print("== full-row audit (all 100 rows) ==")
records = builder.scan_records()
manual_notes = {
    k: str(v.get("response_note", "") or "")
    for k, v in json.loads((INDEX / "annotations" / "mappings.json").read_text(encoding="utf-8"))["mappings"].items()
}
all_paths = {str(r["path"]) for r in END["mappings"]}
gate_details_for_samples = {e["id"]: e["pointer_gate"] for e in END["evidence_register"]
                            if isinstance(e.get("pointer_gate"), dict)}
samples = checker.baseline_samples(gate_details_for_samples)
audit_fail = 0
tests_checked = 0
support_problems = 0
for row in END["mappings"]:
    key = f"{row['method']} {row['path']}"
    problems: "list[str]" = []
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
    # independent (a)(b)(c) re-check of every measured/dual row
    if row["status"] == "measured" or row.get("dual_verified"):
        support = []
        dual_found = False
        for eid in row.get("evidence", []):
            entry = get_entry(END, eid)
            if str(entry.get("kind")) not in ("replay-java", "replay-dual"):
                continue
            if isinstance(entry.get("pointer_gate"), dict):
                # pointer-mode entries (ev-020-*): per-mapping gate from the
                # stored deterministic detail, dual only for replay-dual kinds
                if str(entry.get("record_status")) == "PASS" \
                        and key in [str(c) for c in entry.get("covers", [])] \
                        and entry["pointer_gate"].get("gate", {}).get(key) is True \
                        and key in set(entry["pointer_gate"].get("passing", [])):
                    support.append(eid)
                    if str(entry.get("kind")) == "replay-dual":
                        dual_found = True
                continue
            state = checker.recompute_support_state(entry, str(entry.get("record_status"))).get(key)
            if state is not None and state["supported"]:
                support.append(eid)
                if state["dual"] and str(entry.get("kind")) == "replay-dual":
                    dual_found = True
        if row["status"] == "measured" and not support:
            problems.append("measured without a scenario-located PASS replay record")
        if row.get("dual_verified") and not dual_found:
            problems.append("dual_verified without a dual scenario located on a PASS replay-dual record")
        support_problems += len(support)
    # nested claim + real-sample re-check per row
    for field in ("expected",):
        for problem in checker.recompute_claim_problems(str(row.get(field, "")), records):
            problems.append(f"{field}: {problem}")
        for problem in checker.recompute_sample_problems(key, str(row.get(field, "")), records, samples):
            problems.append(f"{field}: {problem}")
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
