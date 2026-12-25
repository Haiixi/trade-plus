#!/usr/bin/env bash
# =============================================================================
# R18 主会话：在第 18 轮构建的隔离栈上，原样复跑第 17 轮的六个真实链路场景（R17-1 回归）
#
# 用法（在仓库根目录执行）：
#   bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/018/evidence/r18-1-rerun-r17-scenarios.sh run --scenario S1
#   bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/018/evidence/r18-1-rerun-r17-scenarios.sh run-all
#
# 说明：
#   - 探测程序是第 17 轮的 iterations/017/evidence/r17-1-ownership-probe.py，逐字节原样调用，不做任何修改；
#     这里只负责加载隔离环境、把控制台与 JSON 输出改写到 iterations/018/evidence/，并做脱敏扫描。
#   - JSON 文件名由探测程序决定（r17-1-ownership-probe-<场景>-<时间戳>.json），保留原名以表明来源。
#   - run-all 并发启动六个场景（与第 17 轮做法一致：各场景使用独立的注册用户、账户与标的）。
#   - 本脚本不启停任何进程，不写数据库；业务对象全部由探测程序经正式入口创建。
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

E18="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/018/evidence"
E17="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/017/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
SCRIPT="$E17/r17-1-ownership-probe.py"
ALL_SCENARIOS="S1 S1b S4 S3 S5 S2"

load_env() {
    [ -f "$RUN_DIR/env.sh" ] || { echo "[FATAL] 找不到隔离环境文件：$RUN_DIR/env.sh"; return 1; }
    set -a
    # shellcheck disable=SC1091
    . "$RUN_DIR/env.sh"
    set +a
    [ -n "${API_BASE:-}" ] && [ -n "${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" ] || { echo "[FATAL] 无法载入 API_BASE / 摄入密钥"; return 1; }
    [ -x "$PY_BIN" ] || { echo "[FATAL] 缺少 Python 虚拟环境：$PY_BIN"; return 1; }
    return 0
}

stack_banner() {
    # 记录被测栈的身份：jar、单元、进程启动时间，确保场景跑在第 18 轮构建上
    echo "-- 被测栈（第 18 轮构建）--"
    echo "HEAD=$(git rev-parse HEAD)（工作区 = HEAD + 第 18 轮未提交改动）"
    echo "jar_sha256=$(sha256sum /root/.cache/pir-acceptance/r18/deploy/tradepulse-bootstrap-r18.jar | cut -c1-64)"
    for u in r18-java r18-runner r18-engine; do
        pid="$(systemctl show -p MainPID --value "$u.service" 2>/dev/null)"
        echo "$u: ActiveState=$(systemctl show -p ActiveState --value "$u.service" 2>/dev/null) MainPID=$pid ExecMainStartTimestamp=$(systemctl show -p ExecMainStartTimestamp --value "$u.service" 2>/dev/null)"
    done
    echo "db.py_sha256=$(sha256sum runtime/python/tradepulse_runtime/execution_engine/db.py | cut -c1-64)"
    echo "engine.py_sha256=$(sha256sum runtime/python/tradepulse_runtime/execution_engine/engine.py | cut -c1-64)"
}

scan_output() {
    local file="$1"
    [ -f "$file" ] || { echo "RESIDUAL_SECRET_SCAN: FAIL (missing output file)"; return 1; }
    R18_SCAN_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R18_SCAN_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
    "$PY_BIN" -B - "$file" <<'PY'
import json
import os
import re
import sys

path = sys.argv[1]
text = open(path, "r", encoding="utf-8", errors="replace").read()
findings = []
for env_name, cat in (("R18_SCAN_INGEST", "ingest-secret-value"), ("R18_SCAN_TOKEN", "internal-token-value")):
    secret = os.environ.get(env_name, "")
    if secret and len(secret) >= 4 and secret in text:
        findings.append(cat)
if path.endswith(".json"):
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        findings.append("json-unparseable")
        doc = None

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                key = str(k).lower()
                if key in ("email", "emailmasked") and isinstance(v, str) and "@" in v:
                    local, _, _d = v.partition("@")
                    if local and not re.search(r"-\*{2,}$", local):
                        findings.append("unmasked-email")
                if key in ("password", "passwd", "secret", "token", "accesstoken", "refreshtoken", "ingestsecret", "internaltoken"):
                    if isinstance(v, str) and v not in ("***", "set", "missing"):
                        findings.append("sensitive-json-key")
                if key in ("pg_dsn", "dsn") and isinstance(v, str) and "password=" in v and "password=***" not in v:
                    findings.append("dsn-password")
                walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    if doc is not None:
        walk(doc)
pats = [
    (r"""(?i)password\s*[=:]\s*(?!\*\*\*)[^\s,"']+""", "password-assignment"),
    (r"""Bearer\s+[A-Za-z0-9._-]{8,}""", "bearer-token"),
    (r"""ot_[0-9a-fA-F]{20,}""", "order-token"),
    (r"""(?i)"(?:access|refresh)Token"\s*:\s*"(?!\*\*\*)[^"]+""", "auth-token-json"),
    (r"""(?i)PG_DSN\s*=\s*[^\n]*password=(?!\*\*\*)""", "dsn-password"),
]
for pat, cat in pats:
    if re.search(pat, text):
        findings.append(cat)
if findings:
    print("RESIDUAL_SECRET_SCAN: FAIL categories=" + ",".join(sorted(set(findings))))
    sys.exit(1)
print("RESIDUAL_SECRET_SCAN: clean")
PY
}

run_one() {
    local sc="$1" target rc json_file
    target="$E18/r18-1-rerun-r17-${sc,,}.txt"
    {
        echo "== R18：在第 18 轮构建上原样复跑第 17 轮真实链路探测 scenario=${sc} =="
        echo "probe=$SCRIPT（逐字节原样调用；sha256=$(sha256sum "$SCRIPT" | cut -c1-64)）"
        stack_banner
        echo "output=$target"
        echo "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    } >"$target"
    "$PY_BIN" -B "$SCRIPT" --scenario "$sc" --out-dir "$E18" 2>&1 | tee -a "$target"
    rc=${PIPESTATUS[0]}
    json_file="$(ls -1t "$E18"/r17-1-ownership-probe-"${sc,,}"-2*.json 2>/dev/null | head -n 1 || true)"
    scan_output "$target" 2>&1 | tee -a "$target"
    [ -n "$json_file" ] && { echo "JSON=$(basename "$json_file")" | tee -a "$target"; scan_output "$json_file" 2>&1 | sed 's/^/JSON_SCAN: /' | tee -a "$target"; }
    echo "PROBE_EXIT=$rc" | tee -a "$target"
    grep -E "^RESULT:|checks:|PASS|FAIL" "$target" | tail -3
    return "$rc"
}

MODE="${1:-}"
shift || true
case "$MODE" in
    run)
        SCENARIOS="${2:-}"
        load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
        run_one "$SCENARIOS"
        ;;
    run-all)
        load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
        pids=()
        for sc in $ALL_SCENARIOS; do
            run_one "$sc" >"$E18/.rerun-${sc,,}.console" 2>&1 &
            pids+=("$!")
            echo "launched $sc pid=$!"
            sleep 20
        done
        rc=0
        for i in "${!pids[@]}"; do
            if ! wait "${pids[$i]}"; then rc=1; echo "scenario failed: $(echo $ALL_SCENARIOS | cut -d' ' -f$((i+1)))"; fi
        done
        echo "RERUN_ALL_EXIT=$rc"
        exit "$rc"
        ;;
    *)
        echo "用法: bash $0 {run --scenario <S1|S1b|S2|S3|S4|S5>|run-all}"
        echo "WRAPPER_EXIT=2"
        exit 2
        ;;
esac
