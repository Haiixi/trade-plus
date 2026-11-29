"""One-shot helper for phase 2 register annotations (kept for traceability).

Usage (from the repository root):
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/annotations/apply-register-phase2.py
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTER = HERE / "evidence-register.json"

COVERS_11 = [
    "protocol:java-baseline",
    "POST /api/v1/auth/register",
    "POST /api/v1/auth/login",
    "GET /api/v1/auth/me",
    "POST /api/v1/auth/refresh",
    "POST /api/v1/auth/logout",
    "POST /api/v1/auth/logout-all",
    "POST /api/v1/auth/change-password",
    "GET /internal/v1/marketdata/binance-futures/checkpoints",
    "POST /internal/v1/marketdata/binance-futures/candles",
    "POST /internal/v1/marketdata/crypto/candles",
    "POST /internal/v1/marketdata/crypto/checkpoints",
]
COVERS_MARKETDATA = [
    "GET /api/v1/marketdata/instruments",
    "GET /api/v1/marketdata/instruments/{instrumentId}",
    "GET /api/v1/marketdata/candles",
]
COVERS_MARKETDATA_DUAL = [
    "GET /api/v1/marketdata/instruments",
    "GET /api/v1/marketdata/instruments/{instrumentId}",
]

ENGINE_SCRIPT = "iterations/020/evidence/java-baseline/run_java_baseline.py"
MARKETDATA_SCRIPT = "iterations/020/evidence/marketdata-read/run_marketdata_read.py"
ENGINE_POINTER = "iterations/020/evidence/java-baseline/latest.json"
MARKETDATA_POINTER = "iterations/020/evidence/marketdata-read/latest.json"


def pointer_result_read(kinds: list[str]) -> dict:
    return {"mode": "java-baseline", "require_backend_kinds": kinds}


def main() -> int:
    data = json.loads(REGISTER.read_text(encoding="utf-8"))
    by_id = {str(e["id"]): e for e in data["entries"]}

    # --- demote ev-019-java-baseline (round 20 review-following demotion) ---
    old = by_id["ev-019-java-baseline"]
    if old.get("demoted_in_iteration") == "020":
        raise SystemExit("ev-019-java-baseline already demoted; refusing to double-apply")
    form = {
        "kind": "replay-java",
        "replayable": True,
        "script": old["script"],
        "record": list(old["record"]),
        "result_read": dict(old["result_read"]),
        "covers": list(old["covers"]),
    }
    rebuilt: dict = {}
    for key, value in old.items():
        if key == "result_read":
            continue  # demoted entries declare no result_read
        rebuilt[key] = value
        if key == "covers":
            rebuilt["demoted_in_iteration"] = "020"
            rebuilt["superseded_replay_form"] = form
    old.clear()
    old.update(rebuilt)
    old["kind"] = "test-run"
    old["replayable"] = False
    old["notes"] = (
        "第 20 轮降级（沿用第 19 轮处理 ev-018-java-baseline 的方式）：第 19 轮正式评审证明其判定"
        "工具在通用检查点顺序（LinkedHashMap 倒序反例）、身份必达情形（令牌三条件可全部缺席仍退出 0）"
        "与收尾通知（独立 PG 连接晚到事件不计入收尾对照）三处会放行错误输入，其 PASS 不可作为实测依据；"
        "11 个映射的实测依据自第 20 轮起改由 ev-020-java-baseline（020 指针 + 逐映射门槛）提供。"
        "本条目降为 test-run，record 保留 019 指针仅供追溯；as-of 19 起点快照按 superseded_replay_form"
        "（019 期间的 replay-java 形态 + 019 指针逐映射门槛）重判，as-of 20 末态按降级形态只作部分证据。"
    ) + "；" + str(old.get("notes", ""))
    print("demoted: ev-019-java-baseline -> test-run (superseded_replay_form kept)")

    # --- new entries ---
    new_entries = [
        {
            "id": "ev-020-java-baseline",
            "iteration": "020",
            "kind": "replay-java",
            "script": ENGINE_SCRIPT,
            "record": [ENGINE_POINTER],
            "result_read": pointer_result_read(["java"]),
            "replayable": True,
            "replay_command": "runtime/python/.venv/bin/python -B "
                              "pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline/run_java_baseline.py",
            "covers": list(COVERS_11),
            "notes": (
                "第 20 轮并行引擎子任务的 Java 基线回放（认证 7 + 采集 4，同种子 PG16 双克隆，每克隆 74 步）。"
                "record 只写稳定指针 latest.json（schema pir20-java-baseline-latest/1）。results 顶层声明"
                " backends {clone-a: java, clone-b: java}（缺省亦把 clones 视为 java 实例），identity_gate"
                " 三组令牌条件逐克隆齐备、final_notifications 每克隆 2/2、clone_diff_count=0。逐映射门槛："
                "该映射 status==PASS、replayed_on 覆盖全部所需后端实例，且每实例在 results 顶层 assertions"
                "（id/clone/mapping/kind/result）至少一条 PASS、其 id 去实例前缀后对应至少一个步骤 id。"
                "指针推进到等价成功运行后索引输出不变（确定性只含门槛布尔与映射键清单）。"
            ),
        },
        {
            "id": "ev-020-marketdata-read-java",
            "iteration": "020",
            "kind": "replay-java",
            "script": MARKETDATA_SCRIPT,
            "record": [MARKETDATA_POINTER],
            "result_read": pointer_result_read(["java"]),
            "replayable": True,
            "replay_command": "runtime/python/.venv/bin/python -B "
                              "pir/2026-11-24-001-java-to-python/iterations/020/evidence/marketdata-read/run_marketdata_read.py",
            "covers": list(COVERS_MARKETDATA),
            "notes": (
                "第 20 轮并行行情子任务的真实只读回放（Java 后端，固定种子、零写入、零通知）。results 顶层"
                " backends {clone-java: java, clone-python: python}；三条 GET 在 clone-java 上 PASS"
                "（instruments 17 步、详情 5 步、candles 9 步，coverage 逐克隆核对）。require_backend_kinds"
                "=[\"java\"]：只要求 java 实例满足逐映射门槛，candles 由此获得 Java 单端实测。"
            ),
        },
        {
            "id": "ev-020-marketdata-read-dual",
            "iteration": "020",
            "kind": "replay-dual",
            "script": MARKETDATA_SCRIPT,
            "record": [MARKETDATA_POINTER],
            "result_read": pointer_result_read(["java", "python"]),
            "replayable": True,
            "replay_command": "runtime/python/.venv/bin/python -B "
                              "pir/2026-11-24-001-java-to-python/iterations/020/evidence/marketdata-read/run_marketdata_read.py",
            "covers": list(COVERS_MARKETDATA_DUAL),
            "notes": (
                "同一行情指针的双端口径：require_backend_kinds=[\"java\",\"python\"]，只有某映射在 java 与"
                " python 两种后端的每个实例上都 PASS 才支撑该映射的 measured/dual。covers 只含两条 instruments"
                " GET（本次两条在双端都 PASS，backend_diff_count=0）；GET /api/v1/marketdata/candles 本次仅"
                " clone-java 回放（Python 公共实现留待后续迁移），不得由本条目获得双端声明——反例见"
                " ../checks/check_index.py neg16。"
            ),
        },
    ]
    for entry in new_entries:
        if entry["id"] in by_id:
            raise SystemExit(f"{entry['id']} already present; refusing to double-apply")
    # insert after ev-019-java-baseline
    idx = data["entries"].index(old)
    data["entries"][idx + 1:idx + 1] = new_entries
    print("inserted:", ", ".join(e["id"] for e in new_entries))

    REGISTER.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
