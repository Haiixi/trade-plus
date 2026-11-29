"""B 的索引对抗探针（第 20 轮验收材料，独立于交付的校验套件）。

从仓库根运行：
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/b-acceptance/b-index-probes.py

每个探针只改动索引 JSON 里的指定输入，交给第 20 轮校验器重算。
P1 组逐字沿用评审者第 19 轮的四组输入（review/check-index.py），只把目录换成 020。
P2 组是 B 追加的对抗输入：伪造场景声明、错误嵌套字段名、定位不到的场景标记等。
预期：全部被拒（退出 1）；未改动的文件通过（退出 0）。
"""
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[6]
IDX = ROOT / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/index"
CHECKER = IDX / "check_evidence_index.py"
ME = "GET /api/v1/auth/me"
CANDLES = "POST /internal/v1/marketdata/crypto/candles"
BF_GET = "GET /internal/v1/marketdata/binance-futures/checkpoints"


def check(label, doc, expect):
    with tempfile.TemporaryDirectory() as out:
        path = Path(out) / "evidence-index.json"
        path.write_text(json.dumps(doc, ensure_ascii=False))
        run = subprocess.run([sys.executable, "-B", str(CHECKER), str(path)],
                             capture_output=True, text=True)
        first = [line for line in run.stdout.strip().splitlines() if line.strip()][:3]
    ok = run.returncode == expect
    print(f"{'PASS' if ok else 'FAIL'}  {label}: exit={run.returncode} (expect {expect}) {first}")
    return ok


def entry(doc, eid):
    return next(e for e in doc["evidence_register"] if e["id"] == eid)


def row(doc, key):
    return next(r for r in doc["mappings"] if r["key"] == key)


def main() -> int:
    base = json.loads((IDX / "evidence-index.json").read_text(encoding="utf-8"))
    results = []

    # ---- 对照：未改动 ----
    results.append(check("control 未改动", copy.deepcopy(base), 0))

    # ---- P1 评审者四组 ----
    d = copy.deepcopy(base)
    row(d, ME)["dual_verified"] = True
    d["summary"]["dual_verified"] += 1
    results.append(check("P1-1 false-me-without-record", d, 1))

    d = copy.deepcopy(base)
    entry(d, "ev-008-compare-java")["covers"].append(ME)
    row(d, ME)["evidence"].append("ev-008-compare-java")
    results.append(check("P1-2 false-me-with-unrelated-candles-record", d, 1))

    d = copy.deepcopy(base)
    entry(d, "ev-008-compare-java")["script"] = None
    results.append(check("P1-3 passing-replay-script-missing", d, 1))

    d = copy.deepcopy(base)
    c = row(d, CANDLES)
    c["evidence"] = ["ev-016-probe-checkpoints"]
    results.append(check("P1-4 only-candles-partial-record", d, 1))

    # ---- P2 B 追加 ----
    # P2-1 连场景声明一起伪造：把 ev-008 的 candles 场景标记冒充给 /auth/me。
    d = copy.deepcopy(base)
    e8 = entry(d, "ev-008-compare-java")
    e8["covers"].append(ME)
    e8["mapping_support"].append({"mapping": ME, "dual": True,
                                  "scenarios": copy.deepcopy(e8["mapping_support"][0]["scenarios"])})
    r = row(d, ME)
    r["evidence"].append("ev-008-compare-java")
    r["dual_verified"] = True
    d["summary"]["dual_verified"] += 1
    results.append(check("P2-1 伪造场景声明把 candles 标记冒充给 /auth/me", d, 1))

    # P2-2 把 ev-008 的 candles 场景冒充给旧 Binance GET（同为行情，但脚本从未请求）。
    d = copy.deepcopy(base)
    e8 = entry(d, "ev-008-compare-java")
    e8["covers"].append(BF_GET)
    e8["mapping_support"].append({"mapping": BF_GET, "dual": True,
                                  "scenarios": copy.deepcopy(e8["mapping_support"][0]["scenarios"])})
    row(d, BF_GET)["evidence"].append("ev-008-compare-java")
    results.append(check("P2-2 伪造场景声明把 candles 标记冒充给旧 Binance GET", d, 1))

    # P2-1b / P2-2b 自洽伪造：连登记视图里存储的 mapping_support_status、行状态一并改掉。
    for label, key in (("P2-1b 自洽伪造 /auth/me", ME), ("P2-2b 自洽伪造 旧 Binance GET", BF_GET)):
        d = copy.deepcopy(base)
        e8 = entry(d, "ev-008-compare-java")
        e8["covers"].append(key)
        e8["mapping_support"].append({"mapping": key, "dual": True,
                                      "scenarios": copy.deepcopy(e8["mapping_support"][0]["scenarios"])})
        stored = e8.get("mapping_support_status")
        if isinstance(stored, dict):
            # 与构建器写入登记视图的形状完全一致（见 evidence-index.json 的同名字段）。
            reference_shape = next(iter(stored.values()))
            stored[key] = {**copy.deepcopy(reference_shape), "supported": True, "dual": True}
        elif isinstance(stored, list):
            stored.append({"mapping": key, "supported": True, "dual": True, "failed": [], "scenarios": []})
        r = row(d, key)
        r["evidence"].append("ev-008-compare-java")
        r["dual_verified"] = True
        d["summary"]["dual_verified"] += 1
        results.append(check(label, d, 1))

    # P2-3 嵌套字段名写错：CryptoCheckpoint(apiSymbol, …)。
    d = copy.deepcopy(base)
    target = row(d, "POST /internal/v1/marketdata/crypto/checkpoints")
    assert "CryptoCheckpoint(symbol," in target["expected"], target["expected"][:120]
    target["expected"] = target["expected"].replace("CryptoCheckpoint(symbol,", "CryptoCheckpoint(apiSymbol,")
    results.append(check("P2-3 嵌套字段名写错 apiSymbol", d, 1))

    # P2-4 场景标记在记录里定位不到（把通过标记改成不存在的文本）。
    d = copy.deepcopy(base)
    e8 = entry(d, "ev-008-compare-java")
    e8["mapping_support"][0]["scenarios"][0]["require_all"] = ["java status: 999"]
    results.append(check("P2-4 场景标记定位不到", d, 1))

    # P2-5 声明的场景被记录里的失败标记否定。
    d = copy.deepcopy(base)
    entry(d, "ev-008-compare-java")["mapping_support"][0]["scenarios"][0]["forbid_any"] = ["java status: 200"]
    results.append(check("P2-5 场景命中禁止标记", d, 1))

    # P2-6 同一份记录只保留对 checkpoints 的支撑：candles 行只剩 ev-016 时 dual 必须去掉。
    d = copy.deepcopy(base)
    c = row(d, CANDLES)
    c["evidence"] = ["ev-016-probe-checkpoints"]
    c["dual_verified"] = False
    d["summary"]["dual_verified"] -= 1
    results.append(check("P2-6 candles 只剩 ev-016：dual 已去掉后仍需如实降级状态", d, 1))

    # P2-7 script 指向空文件。
    d = copy.deepcopy(base)
    empty = IDX / "annotations" / ".b-empty-script.py"
    empty.write_text("")
    try:
        entry(d, "ev-008-compare-java")["script"] = str(empty.relative_to(ROOT))
        results.append(check("P2-7 script 为空文件", d, 1))
    finally:
        empty.unlink()

    print(f"SUMMARY {sum(results)}/{len(results)} expectations met")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
