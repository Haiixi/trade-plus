"""One-shot helper: insert 020 mapping_support / excluded_mappings blocks into
annotations/evidence-register.json (run once during round 20 phase 1; kept for
traceability of how the annotations were produced).

Usage (from the repository root):
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/annotations/apply-register-v2.py
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTER = HERE / "evidence-register.json"

CANDLES = "POST /internal/v1/marketdata/crypto/candles"
CHECKPOINTS = "POST /internal/v1/marketdata/crypto/checkpoints"

INGEST_SCENARIOS = [
    {"id": "day-aggregate-write",
     "require_all": ["day java: status=200", "day python-utc: status=200",
                     "day row java:", "day row python-utc:"]},
    {"id": "precision-write",
     "require_all": ["precision java: 200", "precision python-utc: 200",
                     "precision row java:", "precision row python-utc:"]},
    {"id": "stale-write",
     "require_all": ["stale java: 200", "stale python-utc: 200"]},
    {"id": "timestamp-formats",
     "require_all": ["time java/int: 200", "time python/int: 200",
                     "time java/nanos: 200", "time python/nanos: 200",
                     "time java/naive: 400", "time python/naive: 400"]},
    {"id": "error-body-parity",
     "require_all": ["error java: 400", "error python-utc: 400"]},
    {"id": "e2e-chain-and-rollback",
     "require_all": ["e2e ingest: 200", "e2e signal: [(1,)]",
                     "e2e replay/bad-signature: 401", "e2e forced rollback: 400",
                     "e2e rollback: no candle/event/signal residue"]},
]

CHECKPOINT_SUIT_SCENARIOS = [
    {"id": "identifier-variants",
     "require_all": ["[PASS] java identifier BINANCE/SPOT status | 200",
                     "[PASS] java identifier BINANCE:SWAP:BTC-USDT |",
                     "[PASS] java identifier OKX:SWAP:BTC-USDT-SWAP |",
                     "[PASS] python identifier BINANCE/SPOT status | 200",
                     "[PASS] python identifier OKX:SWAP:BTC-USDT-SWAP |"]},
    {"id": "empty-and-after-parity",
     "require_all": ["[PASS] parity empty-checkpoints-json",
                     "[PASS] parity after-checkpoints-normalized"]},
    {"id": "validation-probes-parity",
     "require_all": ["[PASS] parity validation-probes"]},
    {"id": "auth-probes-parity",
     "require_all": ["[PASS] parity auth-probes"]},
]

CHECKPOINT_FLOW_WRITE = {
    "mapping": CANDLES,
    "dual": True,
    "scenarios": [
        {"id": "flow-write-accepted-both-sides",
         "require_all": ["[PASS] java client ingest result |",
                         "[PASS] python client ingest result |"]},
        {"id": "post-write-state-parity",
         "require_all": ["[PASS] parity after-checkpoints-normalized"]},
    ],
}

PROBE_CHECKPOINT_SCENARIOS = [
    {"id": "input-matrix-parity",
     "require_all": ["matrix parity=True mismatches=[]", "rc=0"],
     "forbid_any": ["parity=False"]},
    {"id": "identifier-probes",
     "require_all": ["[PASS] java identifier BINANCE/SPOT status | 200",
                     "[PASS] python identifier BINANCE/SPOT status | 200"]},
    {"id": "auth-probes-parity",
     "require_all": ["[PASS] parity auth-probes"]},
    {"id": "raw-timestamp-parity",
     "require_all": ["[PASS] parity raw-timestamp-probes"]},
]

CANDLES_PROBE_SCENARIOS = [
    {"id": "flow-write-accepted-both-sides",
     "require_all": ["[PASS] java client ingest result |",
                     "[PASS] python client ingest result |"]},
    {"id": "raw-timestamp-parity",
     "require_all": ["[PASS] parity raw-timestamp-probes"]},
]

EV016_PROBE_CANDLES_EXCLUSION = {
    "mapping": CANDLES,
    "reason": (
        "020 规则 (c)：同份 probe-acceptance-*.txt 的 /candles 观察里 Java/Python "
        "错误体有 5 例不同（structured venue、symbol object elements、symbol exponent "
        "token、candles string、candles array of string，例如 'Invalid crypto marketdata "
        "JSON' vs 'venue must be BINANCE or OKX'）；整份 matrix parity=True 只覆盖 "
        "/checkpoints 输入矩阵，不能为写入映射背书，故本条目对 /candles 的实测与双端支撑作废。"
        "同份记录对 /checkpoints 已成立的支撑保留。"
    ),
}

SUPPORTS: dict[str, list] = {
    "ev-008-compare-java": [
        {
            "mapping": CANDLES,
            "dual": True,
            "scenarios": [
                {"id": "same-signature-dual-write-compare",
                 "require_all": ["java status: 200", "python status: 200", "comparison: MATCH"],
                 "forbid_any": ["MISMATCH"]},
            ],
        }
    ],
    "ev-009-ingest-suite": [{"mapping": CANDLES, "dual": True, "scenarios": INGEST_SCENARIOS}],
    "ev-010-rerun-009-suite": [{"mapping": CANDLES, "dual": True, "scenarios": INGEST_SCENARIOS}],
    "ev-011-rerun-009-suite": [{"mapping": CANDLES, "dual": True, "scenarios": INGEST_SCENARIOS}],
    "ev-012-rerun-009-suite": [{"mapping": CANDLES, "dual": True, "scenarios": INGEST_SCENARIOS}],
    "ev-013-rerun-009-suite": [{"mapping": CANDLES, "dual": True, "scenarios": INGEST_SCENARIOS}],
    "ev-014-rerun-009-suite": [{"mapping": CANDLES, "dual": True, "scenarios": INGEST_SCENARIOS}],
    "ev-015-checkpoints-suite": [
        {"mapping": CHECKPOINTS, "dual": True, "scenarios": CHECKPOINT_SUIT_SCENARIOS},
        dict(CHECKPOINT_FLOW_WRITE),
    ],
    "ev-016-probe-checkpoints": [
        {"mapping": CHECKPOINTS, "dual": True, "scenarios": PROBE_CHECKPOINT_SCENARIOS},
    ],
    "ev-016-reviewer-checkpoints": [
        {"mapping": CHECKPOINTS, "dual": True,
         "scenarios": [
             {"id": "identifier-probes",
              "require_all": ["[PASS] java identifier BINANCE/SPOT status | 200",
                              "[PASS] python identifier BINANCE/SPOT status | 200"]},
             {"id": "suite-parity-record",
              "in": ["iterations/016/evidence/review-endpoints-before.txt",
                     "iterations/016/evidence/review-endpoints-after.txt"],
              "require_all": ["[PASS] parity empty-checkpoints-json",
                              "[PASS] parity after-checkpoints-normalized",
                              "[PASS] parity validation-probes",
                              "[PASS] parity auth-probes"]},
         ]},
        {"mapping": CANDLES, "dual": True,
         "scenarios": [
             {"id": "flow-write-accepted-both-sides",
              "in": ["iterations/016/evidence/review-endpoints-before.txt",
                     "iterations/016/evidence/review-endpoints-after.txt"],
              "require_all": ["[PASS] java client ingest result |",
                              "[PASS] python client ingest result |"]},
         ]},
    ],
    "ev-017-probe-duplicates": [
        {"mapping": CHECKPOINTS, "dual": True, "scenarios": PROBE_CHECKPOINT_SCENARIOS},
        {"mapping": CANDLES, "dual": True, "scenarios": CANDLES_PROBE_SCENARIOS},
    ],
    "ev-017-rerun-checkpoints-suite": [
        {"mapping": CHECKPOINTS, "dual": True, "scenarios": CHECKPOINT_SUIT_SCENARIOS},
        dict(CHECKPOINT_FLOW_WRITE),
    ],
    "ev-017-rerun-ingest-suite": [{"mapping": CANDLES, "dual": True, "scenarios": INGEST_SCENARIOS}],
}

EXCLUSIONS: dict[str, list] = {
    "ev-016-probe-checkpoints": [EV016_PROBE_CANDLES_EXCLUSION],
}

NOTES_APPEND: dict[str, str] = {
    "ev-016-probe-checkpoints": (
        "020 逐映射归属：/checkpoints 支撑改由上述四个场景逐份定位（矩阵、标识符、鉴权、"
        "原始时间戳 parity）；/candles 从支撑中作废并记入 excluded_mappings（同一份记录的"
        "/checkpoints 支撑保留）。"
    ),
    "ev-016-reviewer-checkpoints": (
        "020 逐映射归属：reviewer-checkpoints.json 是修复前六案例记录（different_responses 含 "
        "'invalid then valid venue' 与 'invalid then valid symbols' 两例分歧，为修复输入而非通过"
        "记录），因此不为该文件声明「六案例全匹配」场景；本条目的场景声明只落在两份套件记录 "
        "review-endpoints-before/after.txt 上（全部 parity 场景 + 双端 flow 写入 [PASS]）。"
    ),
    "ev-017-probe-duplicates": (
        "020 逐映射归属：探针主体只发 /checkpoints，但其包裹的第 15 轮套件 flow 在双端各写入一条"
        "candle（双 [PASS] 且写入后 checkpoint 状态一致），raw-timestamp parity 的 /candles 用例"
        "两端错误体逐字相同；据此为 /checkpoints 与 /candles 分别声明场景。"
    ),
}


def main() -> int:
    data = json.loads(REGISTER.read_text(encoding="utf-8"))
    by_id = {str(e["id"]): e for e in data["entries"]}
    touched = []
    for eid, support in SUPPORTS.items():
        entry = by_id[eid]
        if "mapping_support" in entry:
            # ev-008/ev-009 were annotated by hand with identical blocks; skip.
            print(f"skip (already annotated): {eid}")
            continue
        # place mapping_support/excluded_mappings right after covers for readability
        rebuilt: dict = {}
        for key, value in entry.items():
            rebuilt[key] = value
            if key == "covers":
                rebuilt["mapping_support"] = support
                rebuilt["excluded_mappings"] = EXCLUSIONS.get(eid, [])
        entry.clear()
        entry.update(rebuilt)
        extra = NOTES_APPEND.get(eid)
        if extra and extra not in str(entry.get("notes", "")):
            entry["notes"] = str(entry.get("notes", "")) + "；" + extra
        touched.append(eid)
    pointer = by_id["ev-019-java-baseline"]
    if "require_backend_kinds" not in pointer:
        rr = pointer["result_read"]
        rr["require_backend_kinds"] = ["java"]
        touched.append("ev-019-java-baseline")
    REGISTER.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("annotated:", ", ".join(touched))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
