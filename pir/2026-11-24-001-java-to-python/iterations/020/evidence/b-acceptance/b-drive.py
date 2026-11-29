"""B 的等价驱动（第 20 轮验收材料，独立于交付的检查脚本）。

经 ``run_java_baseline.redirect()`` 把输出重定向到临时目录后调用真实入口 ``main()``。
每个 case 只改变指定的一个输入；输出目录里的 latest.json / reference.json 是第 20 轮
正式指针与参照的字节副本，用来观察「失败运行是否推进指针、是否改动参照」。

每个进程只跑一个场景：猴子补丁装在模块属性上，同进程连续跑多个场景会让前一个场景的
补丁泄漏到后面的场景（B 首次运行即踩此坑，第 7 个场景起结果失真）。多个场景由调用方
逐个起进程（见 run-all.sh）。

从仓库根运行（会启动一次性 PG16 集群与 Java 实例，必须持有服务锁）：
  flock -w 3600 /tmp/pir20-services.lock runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/b-acceptance/b-drive.py <case>
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import httpx
import psycopg

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "java-baseline"
sys.path.insert(0, str(BASE))
import run_java_baseline as replay  # noqa: E402

CASES = [
    # 评审者第 19 轮的四个反例（方法逐字沿用，只换驱动目录）
    "generic-order", "late-event", "frozen-value", "missing-assertions",
    # B 追加
    "normal", "empty-order", "legacy-permutation", "legacy-duplicate", "legacy-value",
    "late-event-b", "auth-missing",
    "fault-drop-notification", "fault-add-notification",
    "fault-mutate-notification-payload", "fault-drop-identity-a", "fault-drop-identity-b",
]
FAULT_ARGV = {
    "fault-drop-notification": ["--fault", "drop-notification=clone-a"],
    "fault-add-notification": ["--fault", "add-notification=both"],
    "fault-mutate-notification-payload": ["--fault", "mutate-notification-payload=clone-b"],
    "fault-drop-identity-a": ["--fault", "drop-identity-fact=clone-a:same_value_pair_within_clone"],
    "fault-drop-identity-b": ["--fault",
                              "drop-identity-fact=clone-b:different_values_within_clone"],
}
# 期望退出码：normal 与「旧 GET 合法换序」必须通过，其余必须失败。
EXPECT_EXIT = {"normal": 0, "legacy-permutation": 0}

parser = argparse.ArgumentParser()
parser.add_argument("case", choices=CASES)
args = parser.parse_args()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_case(case: str) -> int:
    observed = []
    original_send = replay.scenario_ingest.signed_request
    original_clone = replay.replay_clone
    original_probe_login = replay._probe_login
    original_wait = replay._wait_second_boundary

    def send_once(context, method, path, *rest, **kwargs):
        response, bounds = original_send(context, method, path, *rest, **kwargs)
        if not response.is_success:
            return response, bounds
        data = response.json()
        items = data.get("items")
        if not isinstance(items, list) or len(items) != 2:
            return response, bounds
        legacy = method == "GET" and path.endswith("binance-futures/checkpoints")
        empty_crypto = (path.endswith("crypto/checkpoints")
                        and not any(item.get("latestOpenTime") for item in items))
        after_write_crypto = (path.endswith("crypto/checkpoints")
                              and any(item.get("latestOpenTime") for item in items))
        mutated = None
        if case == "generic-order" and context.clone == "clone-a" and after_write_crypto:
            mutated = [item["symbol"] for item in items]
            items.reverse()
        elif case == "empty-order" and context.clone == "clone-b" and empty_crypto:
            mutated = [item["symbol"] for item in items]
            items.reverse()
        elif case == "legacy-permutation" and context.clone == "clone-b" and legacy:
            mutated = [item["symbol"] for item in items]
            items.reverse()
        elif case == "legacy-duplicate" and context.clone == "clone-a" and legacy:
            mutated = [item["symbol"] for item in items]
            items.insert(0, dict(items[0]))
        elif case == "legacy-value" and context.clone == "clone-a" and legacy \
                and any(item.get("latestOpenTime") for item in items) and not observed:
            mutated = [item["symbol"] for item in items]
            for item in items:
                if item.get("latestOpenTime"):
                    item["latestOpenTime"] = "2019-01-01T00:00:00Z"
        if mutated is None:
            return response, bounds
        # 每一次命中都返回改动后的响应（进程内多次调用的顺序契约由引擎自己判定），
        # 观察记录只留第一条。
        if not any(entry.get("kind") == case for entry in observed):
            observed.append({"kind": case, "clone": context.clone,
                             "before": mutated,
                             "after": [item["symbol"] for item in items]})
        return httpx.Response(response.status_code, headers=response.headers, json=data), bounds

    def add_event(suite, clone, port, dsn, listener, *rest, **kwargs):
        recorded = original_clone(suite, clone, port, dsn, listener, *rest, **kwargs)
        target = {"late-event": "clone-a", "late-event-b": "clone-b"}.get(case)
        if clone == target:
            # 迟到事件：clone-b 用第一事件的载荷（数量不变而载荷次序被打破的近邻情形），
            # clone-a 沿用评审者的「重发最后一条」。
            payload = listener.payloads[-1] if clone == "clone-a" else listener.payloads[0]
            initial = len(listener.payloads)
            with psycopg.connect(dsn, autocommit=True) as conn:
                conn.execute("SELECT pg_notify('candle_updated', %s)", (payload,))
            until = time.monotonic() + 5
            while len(listener.payloads) == initial and time.monotonic() < until:
                time.sleep(0.05)
            observed.append({"kind": case, "clone": clone, "listener_before": initial,
                             "listener_after": len(listener.payloads)})
        return recorded

    counter = iter(range(10_000))

    def issue_one(_context):
        # 评审者 check-auth.py 的替身：clone-a 每次得到不同值（同值对不出现），
        # clone-b 恒等于 clone-a 的首个值（跨克隆异值、克隆内异值都不出现）。
        return f"synthetic-value-{next(counter)}" if _context.clone == "clone-a" else prior[0]

    prior = [None]

    if case in ("generic-order", "empty-order", "legacy-permutation", "legacy-duplicate",
                "legacy-value"):
        replay.scenario_ingest.signed_request = send_once
    if case in ("late-event", "late-event-b"):
        replay.replay_clone = add_event
    if case == "auth-missing":
        original_probe = replay.run_token_identity_probe

        def probe(ctx, prior_first_value):
            first = original_probe(ctx, prior_first_value)
            prior[0] = first[1]
            return first
        replay.run_token_identity_probe = probe
        replay._probe_login = issue_one
        replay._wait_second_boundary = lambda *a, **k: None

    os.environ.pop("PIR19_SECRETS_DUMP", None)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        runs = work / "runs"
        latest, ref = work / "latest.json", work / "reference.json"
        latest.write_bytes((BASE / "latest.json").read_bytes())
        ref.write_bytes((BASE / "reference.json").read_bytes())
        if case == "frozen-value":
            data = json.loads(ref.read_bytes())
            matches = [s for s in data["steps"] if s.get("kind", "step") == "step"
                       and s["step"]["id"] == "m01"]
            for s in matches:
                items = s["step"]["response"]["body"]["items"]
                assert items[0]["missingBarsIn72h"] == 864, items[0]
                items[0]["missingBarsIn72h"] = 863
            assert len(matches) == 2, len(matches)
            ref.write_text(json.dumps(data))
        old_latest, old_ref = sha(latest), sha(ref)
        replay.redirect(runs_dir=runs, latest_json=latest, reference_json=ref)
        sys.argv = [str(BASE / "run_java_baseline.py"), "--label", "B-" + case,
                    *FAULT_ARGV.get(case, [])]
        if case == "missing-assertions":
            sys.argv += ["--fault", "drop-assertions=/api/v1/auth/logout-all@clone-b"]
        code = replay.main()
        [run] = runs.glob("run-*/results.json")
        data = json.loads(run.read_bytes())
        finals = {clone: view.get("recorded_count")
                  for clone, view in (data.get("final_notifications") or {}).items()}
        print("B-DRIVE", json.dumps(dict(
            case=case, rc=code, observation=observed,
            passed=sum(m["status"] == "PASS" for m in data["mappings"]),
            mappings=len(data["mappings"]),
            assertions=len(data["assertions"]),
            failed=sum(a["result"] != "PASS" for a in data["assertions"]),
            ref_matches=data["comparison"]["reference"]["matches"],
            latest_changed=old_latest != sha(latest), reference_changed=old_ref != sha(ref),
            final_notification_counts=finals,
            identity_missing=(data.get("identity_gate") or {}).get("missing"),
            failing_assertions=[
                {"id": a["id"], "expect": json.dumps(a.get("expect"), ensure_ascii=False, default=str)[:200],
                 "actual": json.dumps(a.get("actual"), ensure_ascii=False, default=str)[:200]}
                for a in data["assertions"] if a["result"] != "PASS"][:4],
            reasons=[r[:300] for r in data["failure_reasons"][:6]],
            ports_left=data["cleanup"]["listening_ports"],
            cleanup=data["cleanup"]["diagnostic"],
            leaked=data["cleanup"]["leaked_workdirs"],
        ), ensure_ascii=False))
    expected = EXPECT_EXIT.get(case, 1)
    return 0 if code == expected else 1


sys.exit(run_case(args.case))
