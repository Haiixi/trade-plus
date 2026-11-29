"""B 的行情回放探针（第 20 轮验收材料，独立于交付的 checks_marketdata_read.py）。

经 ``run_marketdata_read.redirect()`` 把输出重定向到临时目录后调用真实入口 ``main()``
（驱动自己持服务锁）。不走交付的故障入口，而是：
  - 在 HTTP 层改真实响应（ monkeys patch ``httpx.get``，仅对指定后端与步骤）；
  - 在场景层做真实注入（独立 PG 连接写入一行 / 发一条 ``candle_updated``）；
  - 仅漏步骤、漏断言两例使用驱动的 ``--fault``（它们本就只作用于记录）。
每个进程只跑一个场景（猴子补丁装在模块属性上，不能同进程连跑）。

从仓库根运行：
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/b-acceptance/b-market-probe.py <case>
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import httpx
import psycopg

HERE = Path(__file__).resolve().parent
MD = HERE.parent / "marketdata-read"
sys.path.insert(0, str(MD))
import run_marketdata_read as driver  # noqa: E402
import scenario_marketdata as scenario  # noqa: E402

CASES = [
    "normal",
    "http-reverse-java-list", "http-reverse-java-candles", "http-mutate-python-field",
    "http-extra-field-python", "http-timestamp-regress",
    "real-inject-write-python", "real-inject-notify-java",
    "fault-drop-step", "fault-drop-assertions",
]
EXPECT_EXIT = {"normal": 0}
FAULT_ARGV = {
    "fault-drop-step": ["--fault", "drop-step=li03@clone-python"],
    "fault-drop-assertions": ["--fault", "drop-assertions=/api/v1/marketdata/candles@clone-java"],
}

parser = argparse.ArgumentParser()
parser.add_argument("case", choices=CASES)
args = parser.parse_args()
case = args.case
observed = []


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rewrap(response, body):
    return httpx.Response(response.status_code, headers=response.headers, json=body)


# ---- HTTP 层改动：只对指定后端与步骤，包裹真实响应 ----
HTTP_CASES = {
    "http-reverse-java-list": ("clone-java", "li01", lambda b: b["items"].reverse()),
    "http-reverse-java-candles": ("clone-java", "ca01", lambda b: b["items"].reverse()),
    "http-mutate-python-field": (
        "clone-python", "li01",
        lambda b: b["items"][0].__setitem__("changePct", "9.9999")),
    "http-extra-field-python": (
        "clone-python", "de01",
        lambda b: b.__setitem__("extraField", "b-probe")),
}
original_execute = scenario.execute_step


def execute_step(ctx, step_id):
    spec = HTTP_CASES.get(case)
    if spec is None or ctx.clone != spec[0] or step_id != spec[1]:
        return original_execute(ctx, step_id)
    mutate = spec[2]
    original_get = httpx.get

    def patched_get(url, *rest, **kwargs):
        response = original_get(url, *rest, **kwargs)
        if not response.is_success:
            return response
        body = response.json()
        mutate(body)
        observed.append({"kind": case, "backend": ctx.clone, "step": step_id,
                         "status": response.status_code})
        return rewrap(response, body)
    httpx.get = patched_get
    try:
        return original_execute(ctx, step_id)
    finally:
        httpx.get = original_get


# 时间戳形状回退：把 Python 的 li15/li16 默认错误体时间戳改回修复前的 +00:00 形式。
def execute_step_timestamp(ctx, step_id):
    if ctx.clone != "clone-python" or step_id not in ("li15", "li16"):
        return original_execute(ctx, step_id)
    original_get = httpx.get

    def patched_get(url, *rest, **kwargs):
        response = original_get(url, *rest, **kwargs)
        body = response.json()
        stamp = re.sub(r"\.\d{3}Z$", ".000000+00:00", body["timestamp"])
        body["timestamp"] = stamp
        observed.append({"kind": case, "backend": ctx.clone, "step": step_id,
                         "timestamp": stamp})
        return rewrap(response, body)
    httpx.get = patched_get
    try:
        return original_execute(ctx, step_id)
    finally:
        httpx.get = original_get


if case == "http-timestamp-regress":
    scenario.execute_step = execute_step_timestamp
elif case in HTTP_CASES:
    scenario.execute_step = execute_step

# ---- 场景层真实注入：场景跑完、后端仍在、监听器仍活动时 ----
original_run = scenario.run


def run(ctx):
    result = original_run(ctx)
    if case == "real-inject-write-python" and ctx.clone == "clone-python":
        with psycopg.connect(ctx.dsn, autocommit=True) as conn:
            n = conn.execute(
                "UPDATE instruments SET updated_at = now()"
                " WHERE instrument_id = %s", (scenario.ZEC_ID,)).rowcount
        observed.append({"kind": case, "backend": ctx.clone, "rows_updated": n})
    if case == "real-inject-notify-java" and ctx.clone == "clone-java":
        payload = json.dumps({"instrumentId": scenario.BTC_ID, "interval": "1d",
                              "openTime": "2026-06-05T00:00:00Z"})
        with psycopg.connect(ctx.dsn, autocommit=True) as conn:
            conn.execute("SELECT pg_notify('candle_updated', %s)", (payload,))
        observed.append({"kind": case, "backend": ctx.clone, "payload": payload})
    return result


if case in ("real-inject-write-python", "real-inject-notify-java"):
    scenario.run = run

os.environ.pop("PIR20_MD_SECRETS_DUMP", None)
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    runs = work / "runs"
    latest, ref = work / "latest.json", work / "reference.json"
    latest.write_bytes((MD / "latest.json").read_bytes())
    ref.write_bytes((MD / "reference.json").read_bytes())
    old_latest, old_ref = sha(latest), sha(ref)
    driver.redirect(runs_dir=runs, latest_json=latest, reference_json=ref)
    sys.argv = [str(MD / "run_marketdata_read.py"), "--label", "B-" + case,
                *FAULT_ARGV.get(case, [])]
    code = driver.main()
    [run_file] = runs.glob("run-*/results.json")
    data = json.loads(run_file.read_bytes())
    expected = EXPECT_EXIT.get(case, 1)
    print("B-MARKET", json.dumps(dict(
        case=case, rc=code, expect=expected, observation=observed,
        mappings=[[m["method"], m["path"], m["status"], m["replayed_on"]] for m in data["mappings"]],
        assertions=len(data["assertions"]),
        failed=sum(a["result"] != "PASS" for a in data["assertions"]),
        failing=[[a["id"], a["kind"]] for a in data["assertions"] if a["result"] != "PASS"][:6],
        backend_diffs=data["comparison"]["backend_diff_count"],
        ref_matches=data["comparison"]["reference"]["matches"],
        latest_changed=old_latest != sha(latest), reference_changed=old_ref != sha(ref),
        zero_write={b: v.get("ok") for b, v in data["zero_write"].items()},
        final_notifications=data["final_notifications"],
        reasons=[r[:260] for r in data["failure_reasons"][:4]],
        ports_left=data["cleanup"]["listening_ports"],
        cleanup=data["cleanup"]["diagnostic"],
        leaked=data["cleanup"]["leaked_workdirs"],
    ), ensure_ascii=False))
sys.exit(0 if code == EXPECT_EXIT.get(case, 1) else 1)
