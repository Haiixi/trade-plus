#!/usr/bin/env bash
# =============================================================================
# R5-1 真实 PG 隔离复验包装脚本
#
# 只操作隔离栈的 strategy runner（通过 paper_lifecycle_env.sh 的 stop_pid /
# start_runner / check_workers 做归属核对）；不执行 down/up，不碰容器与其它进程。
#
# 流程：
#   0) 停 runner 之前，先把当前 runner.log（凭据脱敏后）保存为
#      r5-1-runner-log-before-restart.txt（无论后续成败都保留）；
#   1) source 隔离栈 env.sh；用 runtime_sandbox DSN 与超级用户 DSN 做真实连接探针
#      （失败即停，不动 runner）；
#   2) 归属核对后停止 strategy runner，确认旧 pid 退出、pid 文件移除；
#   3) 运行 r5-1-real-pg.py（进程内真实 RunnerApp + 真实 PG）；
#   4) 无论第 3 步结果如何都重启 runner、check_workers，并打印新 pid、runner 归属、
#      LISTEN 行与新进程加载的 app.py 哈希。
#
# 用法（仓库根）：
#   bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/005/evidence/r5-1-real-pg.sh
#   # 或把全部输出重定向到 r5-1-real-pg.txt
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

EVIDENCE_DIR="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/005/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
EXPECTED_APP_SHA_PREFIX="269b691e"

echo "== R5-1 真实 PG 复验（包装） =="
echo "repo=$REPO_ROOT"
echo "run_dir=$RUN_DIR"
echo "evidence=$EVIDENCE_DIR"

# 载入隔离栈环境（API_BASE / 摄入密钥 / Java 日志路径 / 超级用户 PG_DSN / 运行目录）
# shellcheck disable=SC1091
source "$RUN_DIR/env.sh"
if [ "$?" -ne 0 ] || [ -z "${PG_DSN:-}" ] || [ -z "${API_BASE:-}" ]; then
    echo "[FATAL] 无法载入 $RUN_DIR/env.sh"
    exit 1
fi

# 隔离栈的 stop_pid / start_runner / check_workers / ownership_get 等函数
# shellcheck disable=SC1091
source "$REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh"
if [ "$?" -ne 0 ] || ! declare -F stop_pid >/dev/null; then
    echo "[FATAL] 无法载入 $REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh"
    exit 1
fi
# env 脚本顶部是 set -euo pipefail；本脚本要求手动处理每一步的退出码。
set +e

RUNNER_STOPPED=0
RESTARTED=0

restart_runner() {
    [ "$RESTARTED" = 1 ] && return 0
    RESTARTED=1
    echo
    echo "== 重启 strategy runner（归属核对后） =="
    start_runner
    local rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "[FATAL] start_runner 退出码 $rc"
        return "$rc"
    fi
    check_workers
    rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "[FATAL] check_workers 退出码 $rc，见 $RUNNER_LOG"
        return "$rc"
    fi
    local new_pid
    new_pid="$(cat "$RUNNER_PID_FILE" 2>/dev/null || echo missing)"
    echo "新 runner pid: $new_pid"
    echo "ownership.env runner 三项:"
    echo "  runner_pid=$(ownership_get runner_pid || echo missing)"
    echo "  runner_starttime=$(ownership_get runner_starttime || echo missing)"
    echo "  runner_cmd=$(ownership_get runner_cmd || echo missing)"
    echo "runner.log LISTEN 行:"
    grep -m 1 "LISTEN candle_updated" "$RUNNER_LOG" 2>/dev/null \
        || echo "  (未找到 LISTEN candle_updated，见 $RUNNER_LOG)"
    echo "新进程加载的 app.py:"
    local sha
    sha="$(cd "$REPO_ROOT" && sha256sum runtime/python/tradepulse_runtime/strategy_runner/app.py)"
    echo "$sha"
    if [[ "$sha" == "$EXPECTED_APP_SHA_PREFIX"* ]]; then
        echo "[PASS] app.py 哈希以 $EXPECTED_APP_SHA_PREFIX 开头（本轮验收版本）"
    else
        echo "[FAIL] app.py 哈希不是本轮验收版本（期望前缀 $EXPECTED_APP_SHA_PREFIX）"
    fi
    return 0
}

cleanup() {
    local rc=$?
    if [ "$RUNNER_STOPPED" = 1 ] && [ "$RESTARTED" = 0 ]; then
        echo
        echo "[trap] 检测到 runner 处于停止状态，执行恢复"
        restart_runner || true
    fi
    exit "$rc"
}
trap cleanup EXIT

# ---------- 0. 保存重启前 runner.log（脱敏，先于停 runner） ----------
echo
echo "== 0. 保存重启前 runner.log（凭据脱敏） =="
BEFORE_LOG="$EVIDENCE_DIR/r5-1-runner-log-before-restart.txt"
if [ -f "$RUNNER_LOG" ]; then
    R5_MASK_SANDBOX="$E2E_SANDBOX_PASSWORD" \
    R5_MASK_EXECUTOR="$E2E_EXECUTOR_PASSWORD" \
    R5_MASK_PG="$E2E_PG_PASSWORD" \
    "$PY_BIN" -B - "$RUNNER_LOG" "$BEFORE_LOG" <<'PY'
import os
import re
import sys

src, dst = sys.argv[1], sys.argv[2]
text = open(src, "r", encoding="utf-8", errors="replace").read()


def scrub(text: str) -> str:
    # 口令值可能同时是模块名/标的名里的常见子串（本栈 PG 口令即如此），
    # 因此只按上下文替换，不做裸值全局替换。
    patterns = [
        r"(?i)(password\s*=\s*)[^\s,'\"]+",
        r"(?i)(PGPASSWORD\s*=\s*)[^\s,'\"]+",
        r"(?i)(POSTGRES_PASSWORD\s*=\s*)[^\s,'\"]+",
        r"(?i)(sandbox_password\s*=\s*)[^\s,'\"]+",
        r"(?i)(executor_password\s*=\s*)[^\s,'\"]+",
        r"(?i)(password\s*:\s*)[^\s,'\"]+",
    ]
    for pattern in patterns:
        text = re.sub(pattern, r"\1***", text)
    # 随机 token / HMAC 密钥不是常见子串，可安全做值替换。
    for name in (
        "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET",
        "TRADEPULSE_INTERNAL_TOKEN",
    ):
        secret = os.environ.get(name, "")
        if secret:
            text = text.replace(secret, "***")
    return text


text = scrub(text)
lines = text.splitlines()
open(dst, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print(f"已保存脱敏日志：{dst}（{len(lines)} 行）")
residual = [
    marker
    for marker in ("password=", "PASSWORD=", "PGPASSWORD=")
    if any(marker in line and "***" not in line.split(marker, 1)[1][:6] for line in lines)
]
if residual:
    raise SystemExit(f"脱敏后仍疑似含口令字段：{residual}")
PY
    SAVE_RC=$?
    if [ "$SAVE_RC" -ne 0 ]; then
        echo "[FATAL] 保存 runner.log 失败（退出码 $SAVE_RC）；未停止 runner。"
        exit 1
    fi
else
    echo "runner.log 不存在，写入空证据"
    : >"$BEFORE_LOG"
fi

# ---------- 1. 连接探针（sandbox + 超级用户） ----------
echo
echo "== 1. runtime_sandbox / 超级用户 DSN 连接探针 =="
R5_SANDBOX_DSN="host=127.0.0.1 port=$E2E_PG_PORT dbname=$E2E_PG_DB user=runtime_sandbox password=$E2E_SANDBOX_PASSWORD" \
R5_SUPER_DSN="$PG_DSN" \
"$PY_BIN" -B - <<'PY'
import os
import psycopg

with psycopg.connect(os.environ["R5_SANDBOX_DSN"]) as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT current_user, current_database(), count(*) FROM candles")
        user, database, candles = cur.fetchone()
print(f"runtime_sandbox 探针 OK: user={user} db={database} candles={candles}")
with psycopg.connect(os.environ["R5_SUPER_DSN"]) as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT current_user, current_database()")
        print(f"超级用户探针 OK: user={cur.fetchone()[0]}")
PY
PROBE_RC=$?
if [ "$PROBE_RC" -ne 0 ]; then
    echo "[FATAL] 隔离 PG 连接探针失败（退出码 $PROBE_RC）；未停止 runner。"
    exit 1
fi

# ---------- 2. 归属核对后停止 strategy runner ----------
echo
echo "== 2. 停止隔离栈 strategy runner（归属核对） =="
OLD_PID="$(cat "$RUNNER_PID_FILE" 2>/dev/null || echo missing)"
echo "停止前 runner pid: $OLD_PID"
stop_pid "strategy runner" "$RUNNER_PID_FILE" runner
STOP_RC=$?
if [ "$STOP_RC" -ne 0 ]; then
    echo "[FATAL] stop_pid 退出码 $STOP_RC；不继续。"
    exit 1
fi
if [ -f "$RUNNER_PID_FILE" ]; then
    echo "[FATAL] pid 文件仍存在：$RUNNER_PID_FILE（未确认停止，放弃后续步骤）"
    exit 1
fi
if [ "$OLD_PID" != "missing" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "[FATAL] 旧 runner pid $OLD_PID 仍存活；放弃后续步骤"
    exit 1
fi
echo "旧 runner 已退出且 pid 文件已移除（旧 pid $OLD_PID）"
RUNNER_STOPPED=1

# ---------- 3. 运行真实 PG 复验 ----------
echo
echo "== 3. 运行 r5-1-real-pg.py =="
R5_SANDBOX_DSN="host=127.0.0.1 port=$E2E_PG_PORT dbname=$E2E_PG_DB user=runtime_sandbox password=$E2E_SANDBOX_PASSWORD" \
R5_SUPER_DSN="$PG_DSN" \
"$PY_BIN" -B "$EVIDENCE_DIR/r5-1-real-pg.py"
SCRIPT_RC=$?
echo "r5-1-real-pg.py 退出码: $SCRIPT_RC"

# ---------- 4. 恢复 runner ----------
echo
echo "== 4. 恢复 strategy runner =="
RUNNER_STOPPED=0
restart_runner
RESTART_RC=$?

if [ "$SCRIPT_RC" -ne 0 ]; then
    echo "[RESULT] 复验脚本失败（退出码 $SCRIPT_RC）"
    exit 1
fi
if [ "$RESTART_RC" -ne 0 ]; then
    echo "[RESULT] runner 恢复失败（退出码 $RESTART_RC）"
    exit 1
fi
echo "[RESULT] 包装流程完成：复验脚本 PASS，runner 已恢复"
exit 0
