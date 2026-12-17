#!/usr/bin/env bash
# =============================================================================
# R13-3 通知中断与进程重启探测包装（隔离栈 127.0.0.1:18080 / 18091 / 55432）
#
# 子命令：
#   run                    运行 R13-3 探测（控制台写 r13-3-notify-restart.txt；
#                          失败尝试保留为 r13-3-notify-restart-attempt-N.txt）
#   --plan                 只打印步骤与时间表，不发请求
#   __stop_execution       供 python 通过 subprocess 调用（ownership 核对后停 execution engine）
#   __start_execution      启动 execution engine + check_workers
#   __stop_runner          供 python 调用（ownership 核对后停 strategy runner）
#   __start_runner         启动 strategy runner（等待 LISTEN candle_updated 与 pid 存活）
#   __stop_java            供 python 调用（ownership 核对后停隔离 Java）
#   __start_java           启动隔离 Java（E2E_JAR）+ health_up
#   __restart_java         保存脱敏 java.log → 核对 ownership → 停旧 Java → 用 E2E_JAR 启新 Java
#                          → health_up → 核对新进程归属与外部 Java(pid 1551) starttime 不变
#
# 约束：只经 scripts/e2e/paper_lifecycle_env.sh 的 stop_pid / start_java / start_runner /
# start_execution / health_up / check_workers / ownership_get 操作隔离栈；绝不触碰 pid 1551、
# 部署目录、仓库 target jar、PostgreSQL 容器。凭据从 env.sh 载入环境变量，不打印、不落盘。
# 重启 Java 的 jar 由环境变量 E2E_JAR 指定，默认
# /root/.cache/pir-acceptance/r13/deploy/tradepulse-bootstrap-r13.jar。
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

EVIDENCE_DIR="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/013/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
SCRIPT="$EVIDENCE_DIR/r13-3-notify-restart.py"
BASE_NAME="r13-3-notify-restart"
DEFAULT_R13_JAR="/root/.cache/pir-acceptance/r13/deploy/tradepulse-bootstrap-r13.jar"

load_env() {
    if [ ! -f "$RUN_DIR/env.sh" ]; then
        echo "[FATAL] 找不到隔离环境文件：$RUN_DIR/env.sh"
        return 1
    fi
    set -a
    # shellcheck disable=SC1091
    . "$RUN_DIR/env.sh"
    set +a
    if [ -z "${API_BASE:-}" ] || [ -z "${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" ]; then
        echo "[FATAL] 无法从 $RUN_DIR/env.sh 载入 API_BASE / 摄入密钥"
        return 1
    fi
    # shellcheck disable=SC1091
    . "$REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh"
    if ! declare -F stop_pid >/dev/null || ! declare -F start_runner >/dev/null \
        || ! declare -F start_execution >/dev/null || ! declare -F start_java >/dev/null \
        || ! declare -F health_up >/dev/null || ! declare -F check_workers >/dev/null \
        || ! declare -F ownership_get >/dev/null || ! declare -F proc_starttime >/dev/null; then
        echo "[FATAL] 无法载入 $REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh 的 helper"
        return 1
    fi
    RUN_DIR="${E2E_RUN_DIR:-$RUN_DIR}"
    if [ ! -x "$PY_BIN" ]; then
        echo "[FATAL] 缺少 Python 虚拟环境：$PY_BIN"
        return 1
    fi
    # paper_lifecycle_env.sh 源码含 set -euo pipefail；本包装脚本显式收集退出码，关闭 -e。
    set +e
    return 0
}

next_attempt_path() {
    local prefix="$1" n
    for n in $(seq 1 99); do
        local cand="$EVIDENCE_DIR/${prefix}-attempt-${n}.txt"
        if [ ! -f "$cand" ]; then
            printf '%s\n' "$cand"
            return 0
        fi
    done
    return 1
}

scan_output() {
    local file="$1"
    if [ ! -f "$file" ]; then
        echo "RESIDUAL_SECRET_SCAN: FAIL (missing output file)"
        return 1
    fi
    R13_SCAN_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R13_SCAN_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
    "$PY_BIN" -B - "$file" <<'PY'
import json
import os
import re
import sys

path = sys.argv[1]
text = open(path, "r", encoding="utf-8", errors="replace").read()
findings = []


def add(cat):
    findings.append(cat)


for env_name, cat in (
    ("R13_SCAN_INGEST", "ingest-secret-value"),
    ("R13_SCAN_TOKEN", "internal-token-value"),
):
    secret = os.environ.get(env_name, "")
    if secret and len(secret) >= 4 and secret in text:
        add(cat)

if path.endswith(".json"):
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        add("json-unparseable")
        doc = None

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                key = str(k).lower()
                if key in ("email", "emailmasked") and isinstance(v, str) and "@" in v:
                    local, _, _domain = v.partition("@")
                    if local and not re.search(r"-\*{2,}$", local):
                        add("unmasked-email")
                if key in ("password", "passwd", "secret", "token", "accesstoken", "refreshtoken", "ingestsecret", "internaltoken"):
                    if isinstance(v, str) and v and v not in ("***", "set", "missing"):
                        add("sensitive-json-key")
                if key in ("pg_dsn", "dsn") and isinstance(v, str) and "password=" in v and "password=***" not in v:
                    add("dsn-password")
                walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(doc)
    if findings:
        print("RESIDUAL_SECRET_SCAN: FAIL categories=" + ",".join(sorted(set(findings))))
        sys.exit(1)
    print("RESIDUAL_SECRET_SCAN: clean")
    sys.exit(0)

pats = [
    (r"""(?i)password\s*[=:]\s*(?!\*\*\*)[^\s,"']+""", "password-assignment"),
    (r"""Bearer\s+[A-Za-z0-9._-]{8,}""", "bearer-token"),
    (r"""ot_[0-9a-fA-F]{20,}""", "order-token"),
    (r"""(?i)"(?:access|refresh)Token"\s*:\s*"(?!\*\*\*)[^"]+""", "auth-token-json"),
    (r"""pir-r13-[a-z-]+-\d{8}-\d{6}-[A-Za-z0-9]{6,}@""", "unmasked-probe-email"),
    (r"""(?i)PG_DSN\s*=\s*[^\n]*password=(?!\*\*\*)""", "dsn-password"),
]
for pat, cat in pats:
    if re.search(pat, text):
        add(cat)
if findings:
    print("RESIDUAL_SECRET_SCAN: FAIL categories=" + ",".join(sorted(set(findings))))
    sys.exit(1)
print("RESIDUAL_SECRET_SCAN: clean")
PY
    return $?
}

# ---------------------------------------------------------------------------
# 进程 helper（均先核对 ownership；仅经 paper_lifecycle_env.sh 的 helper 操作）
# ---------------------------------------------------------------------------

print_triple() {
    local key="$1"
    echo "${key}_pid=$(ownership_get "${key}_pid" || echo missing)"
    echo "${key}_starttime=$(ownership_get "${key}_starttime" || echo missing)"
    echo "${key}_cmd=$(ownership_get "${key}_cmd" || echo missing)"
}

check_proc_ownership() {
    # check_proc_ownership <pid 文件> <key> <标签>
    # 核对 pid 文件与 ownership 记录的 pid/starttime/cmdline 完全一致；失败返回 1。
    local file="$1" key="$2" label="$3" pid rec_pid rec_start rec_cmd cur_start cmdline
    pid="$(cat "$file" 2>/dev/null || true)"
    echo "OLD_PID=${pid:-missing}"
    print_triple "$key"
    rec_pid="$(ownership_get "${key}_pid" || true)"
    rec_start="$(ownership_get "${key}_starttime" || true)"
    rec_cmd="$(ownership_get "${key}_cmd" || true)"
    if [ -z "${pid:-}" ] || [ "$rec_pid" != "$pid" ]; then
        echo "[ERROR] $label pid 不一致（pid文件=${pid:-missing} 记录=${rec_pid:-missing}）"
        return 1
    fi
    cur_start="$(proc_starttime "$pid" 2>/dev/null || true)"
    cmdline="$(tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null || true)"
    if [ -z "$rec_start" ] || [ -z "$rec_cmd" ] || [ "$rec_start" != "$cur_start" ] || [[ "$cmdline" != *"$rec_cmd"* ]]; then
        echo "[ERROR] $label ownership 三项不吻合（start=${cur_start:-空} 记录=${rec_start:-空} cmd含=${cmdline:+yes} 期望片段=${rec_cmd:-空}）"
        return 1
    fi
    return 0
}

cmd_stop_component() {
    # cmd_stop_component <pid文件> <key> <标签>：成功返回 0，失败返回 1（不 exit）
    local file="$1" key="$2" label="$3"
    local old_pid="missing"
    [ -f "$file" ] && old_pid="$(cat "$file" 2>/dev/null || echo missing)"
    echo "OLD_PID=$old_pid"
    print_triple "$key"
    if [ "$old_pid" = "missing" ] || ! kill -0 "$old_pid" 2>/dev/null; then
        echo "[ERROR] $label 未在运行（pid 文件=$file）"
        return 1
    fi
    check_proc_ownership "$file" "$key" "$label" || return 1
    stop_pid "$label" "$file" "$key"
    local rc=$?
    if [ "$rc" -ne 0 ]; then return 1; fi
    if [ -f "$file" ]; then return 1; fi
    if kill -0 "$old_pid" 2>/dev/null; then return 1; fi
    return 0
}

cmd_stop_execution() {
    load_env || { echo "STOP_OK=0"; exit 1; }
    if cmd_stop_component "$EXECUTION_PID_FILE" execution "execution engine"; then
        echo "STOP_OK=1"
        exit 0
    fi
    echo "STOP_OK=0"
    exit 1
}

cmd_stop_runner() {
    load_env || { echo "STOP_OK=0"; exit 1; }
    if cmd_stop_component "$RUNNER_PID_FILE" runner "strategy runner"; then
        echo "STOP_OK=1"
        exit 0
    fi
    echo "STOP_OK=0"
    exit 1
}

cmd_stop_java() {
    load_env || { echo "STOP_OK=0"; exit 1; }
    local ext_before ext_after
    ext_before="$(proc_starttime 1551 2>/dev/null || echo dead)"
    if cmd_stop_component "$JAVA_PID_FILE" java "Java"; then
        ext_after="$(proc_starttime 1551 2>/dev/null || echo dead)"
        if [ "$ext_before" != "$ext_after" ]; then
            echo "[ERROR] 外部 Java 1551 starttime 发生变化（before=$ext_before after=$ext_after）"
            echo "STOP_OK=0"
            exit 1
        fi
        echo "STOP_OK=1"
        exit 0
    fi
    echo "STOP_OK=0"
    exit 1
}

cmd_start_execution() {
    load_env || { echo "START_OK=0"; exit 1; }
    start_execution
    local start_rc=$?
    if [ "$start_rc" -ne 0 ]; then echo "START_OK=0"; exit 1; fi
    local cw_rc=0
    if [ ! -f "$RUNNER_PID_FILE" ] && ! ownership_get runner_pid >/dev/null 2>&1; then
        # runner 已被 __stop_runner 有意停止（pid 文件与归属记录均已清除）：只等 execution 自身就绪。
        echo "[INFO] strategy runner 已停止（pid 文件与归属记录均已清除），跳过 check_workers，仅等待 execution engine 就绪"
        local deadline=$((SECONDS + 30))
        while [ "$SECONDS" -lt "$deadline" ]; do
            if grep -q "LISTEN signal_created armed" "$EXECUTION_LOG" 2>/dev/null; then
                break
            fi
            if ! pid_alive "$EXECUTION_PID_FILE"; then
                echo "[ERROR] execution engine 已退出，见 $EXECUTION_LOG"
                cw_rc=1
                break
            fi
            sleep 1
        done
        if [ "$cw_rc" -eq 0 ] && ! grep -q "LISTEN signal_created armed" "$EXECUTION_LOG" 2>/dev/null; then
            echo "[ERROR] execution engine 30s 内未注册 LISTEN signal_created armed，见 $EXECUTION_LOG"
            cw_rc=1
        fi
        if [ "$cw_rc" -eq 0 ] && ! pid_alive "$EXECUTION_PID_FILE"; then
            echo "[ERROR] execution engine 已退出，见 $EXECUTION_LOG"
            cw_rc=1
        fi
    else
        ( check_workers )
        cw_rc=$?
    fi
    local new_pid="missing"
    [ -f "$EXECUTION_PID_FILE" ] && new_pid="$(cat "$EXECUTION_PID_FILE" 2>/dev/null || echo missing)"
    echo "NEW_PID=$new_pid"
    print_triple execution
    echo "CHECK_WORKERS_RC=$cw_rc"
    if [ "$cw_rc" -ne 0 ] || [ "$new_pid" = "missing" ]; then
        echo "START_OK=0"
        exit 1
    fi
    echo "START_OK=1"
    exit 0
}

cmd_start_runner() {
    load_env || { echo "START_OK=0"; exit 1; }
    local old_pid="missing" already_running=0
    [ -f "$RUNNER_PID_FILE" ] && old_pid="$(cat "$RUNNER_PID_FILE" 2>/dev/null || echo missing)"
    if [ "$old_pid" != "missing" ] && kill -0 "$old_pid" 2>/dev/null; then
        already_running=1
    fi
    start_runner
    local start_rc=$?
    if [ "$start_rc" -ne 0 ]; then echo "START_OK=0"; exit 1; fi
    local new_pid="missing" deadline=$((SECONDS + 30))
    while [ "$SECONDS" -lt "$deadline" ]; do
        new_pid="$(cat "$RUNNER_PID_FILE" 2>/dev/null || echo missing)"
        if [ "$new_pid" != "missing" ] && grep -q "LISTEN candle_updated" "$RUNNER_LOG" 2>/dev/null; then
            break
        fi
        if [ "$new_pid" = "missing" ] || ! kill -0 "$new_pid" 2>/dev/null; then
            echo "START_OK=0"
            echo "[ERROR] strategy runner 启动后退出，见 $RUNNER_LOG"
            exit 1
        fi
        sleep 1
    done
    if ! grep -q "LISTEN candle_updated" "$RUNNER_LOG" 2>/dev/null; then
        echo "[ERROR] strategy runner 30s 内未注册 LISTEN candle_updated"
        echo "START_OK=0"
        exit 1
    fi
    if [ "$new_pid" = "missing" ] || ! kill -0 "$new_pid" 2>/dev/null; then
        echo "START_OK=0"
        exit 1
    fi
    if [ "$already_running" -eq 0 ] && [ "$new_pid" = "$old_pid" ]; then
        echo "START_OK=0"
        exit 1
    fi
    echo "OLD_PID=$old_pid"
    echo "NEW_PID=$new_pid"
    echo "ALREADY_RUNNING=$already_running"
    print_triple runner
    echo "LISTEN_CANDLE_UPDATED=1"
    echo "START_OK=1"
    exit 0
}

resolve_restart_jar() {
    E2E_JAR="${E2E_JAR:-$DEFAULT_R13_JAR}"
    if [ ! -f "$E2E_JAR" ]; then
        echo "[FATAL] 重启用 jar 不存在：$E2E_JAR（可用 E2E_JAR 指定）"
        return 1
    fi
    export E2E_JAR
    echo "RESTART_JAR=$E2E_JAR"
    echo "RESTART_JAR_SHA256=$(sha256sum "$E2E_JAR" 2>/dev/null | awk '{print $1}')"
    return 0
}

cmd_start_java() {
    load_env || { echo "START_OK=0"; exit 1; }
    if [ -f "$JAVA_PID_FILE" ] && kill -0 "$(cat "$JAVA_PID_FILE" 2>/dev/null || echo 0)" 2>/dev/null; then
        echo "[INFO] Java 已在运行（pid $(cat "$JAVA_PID_FILE")），跳过启动"
    else
        resolve_restart_jar || { echo "START_OK=0"; exit 1; }
        start_java || { echo "START_OK=0"; exit 1; }
    fi
    local port="${E2E_API_PORT:-18080}"
    health_up "$port" || { echo "START_OK=0"; echo "[ERROR] actuator 未 UP"; exit 1; }
    local new_pid="missing"
    [ -f "$JAVA_PID_FILE" ] && new_pid="$(cat "$JAVA_PID_FILE" 2>/dev/null || echo missing)"
    echo "NEW_PID=$new_pid"
    print_triple java
    if [ "$new_pid" = "missing" ] || ! kill -0 "$new_pid" 2>/dev/null; then
        echo "START_OK=0"
        exit 1
    fi
    echo "HEALTH_UP=1"
    echo "START_OK=1"
    exit 0
}

save_java_log_masked() {
    local dst="$EVIDENCE_DIR/r13-3-java-log-before-restart.txt"
    local src="${JAVA_LOG_PATH:-}"
    if [ -z "$src" ] || [ ! -f "$src" ]; then
        printf 'java.log 不存在（%s）\n' "${src:-<unset>}" > "$dst"
        echo "已写入空证据（java.log 不存在）：$dst"
        return 0
    fi
    R13P_SCRUB_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R13P_SCRUB_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
    "$PY_BIN" -B - "$src" "$dst" <<'PYSCRUB'
import os, re, sys
src, dst = sys.argv[1], sys.argv[2]
text = open(src, "r", encoding="utf-8", errors="replace").read()
def _mask(m):
    local, domain = m.group(1), m.group(2)
    masked = (local.rsplit("-", 1)[0] + "-****") if "-" in local else "****"
    return masked + "@" + domain
patterns = [
    (r"(?i)(password\s*=\s*)[^\s,'\"]+", r"\1***"),
    (r"(?i)(PGPASSWORD\s*=\s*)[^\s,'\"]+", r"\1***"),
    (r"(?i)(POSTGRES_PASSWORD\s*=\s*)[^\s,'\"]+", r"\1***"),
    (r"(?i)(sandbox_password\s*=\s*)[^\s,'\"]+", r"\1***"),
    (r"(?i)(executor_password\s*=\s*)[^\s,'\"]+", r"\1***"),
    (r"(?i)(password\s*:\s*)[^\s,'\"]+", r"\1***"),
    (r"""(?i)("?(?:access|refresh)Token"?\s*[:=]\s*")[^"]+""", r"\1***"),
    (r"(?i)(Bearer\s+)[A-Za-z0-9._-]{8,}", r"\1***"),
    (r"ot_[0-9a-fA-F]{16,}", "ot_***"),
    (r"(?i)(jdbc:postgresql://)[^/\s]*@", r"\1***@"),
    (r"(?i)(postgresql://)[^/\s]*@", r"\1***@"),
    (r"(?i)(PG_DSN\s*=\s*)[^\n]+", r"\1***"),
]
for pat, repl in patterns:
    text = re.sub(pat, repl, text)
text = re.sub(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", _mask, text)
for name in ("R13P_SCRUB_INGEST", "R13P_SCRUB_TOKEN"):
    secret = os.environ.get(name, "")
    if secret and len(secret) >= 4:
        text = text.replace(secret, "***")
lines = text.splitlines()
open(dst, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print(f"已保存脱敏 java.log：{dst}（{len(lines)} 行）")
PYSCRUB
    return $?
}

cmd_restart_java() {
    load_env || { echo "RESTART_JAVA=FAIL"; echo "WRAPPER_EXIT=1"; exit 1; }
    save_java_log_masked || { echo "RESTART_JAVA=FAIL"; echo "WRAPPER_EXIT=1"; exit 1; }
    echo "旧 java_cmd=$(ownership_get java_cmd || echo missing)"
    local old_pid="" java_was_stopped=0
    if [ ! -f "$JAVA_PID_FILE" ] && ! ownership_get java_pid >/dev/null 2>&1; then
        # Java 已被 __stop_java 有意停止（pid 文件与归属记录均已清除）：跳过 ownership 核对与停止步骤。
        java_was_stopped=1
        echo "[INFO] Java 已停止（pid 文件与归属记录均已清除），跳过停止步骤"
    else
        check_proc_ownership "$JAVA_PID_FILE" java "Java" || {
            echo "RESTART_JAVA=FAIL"; echo "WRAPPER_EXIT=1"; exit 1;
        }
        old_pid="$(cat "$JAVA_PID_FILE" 2>/dev/null || true)"
    fi
    resolve_restart_jar || { echo "RESTART_JAVA=FAIL"; echo "WRAPPER_EXIT=1"; exit 1; }
    # start_java 走 paper_lifecycle_env.sh：其 resolve_jar 在 E2E_JAR 非空时校验文件存在并沿用该值（不覆盖）。
    # 环境里若存在指向旧 jar 的 E2E_JAR 而调用方未显式指定，此处已由 resolve_restart_jar 的缺省规则
    # （E2E_JAR 为空/未设才取默认；若调用方显式传了 E2E_JAR 则尊重调用方）决定。
    local ext_before ext_after
    ext_before="$(proc_starttime 1551 2>/dev/null || echo dead)"
    if [ "$java_was_stopped" -eq 0 ]; then
        stop_pid "java-api" "$JAVA_PID_FILE" java || { echo "RESTART_JAVA=FAIL stop_pid"; echo "WRAPPER_EXIT=1"; exit 1; }
        if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
            echo "RESTART_JAVA=FAIL 旧 java 仍存活"
            echo "WRAPPER_EXIT=1"; exit 1
        fi
    fi
    start_java || { echo "RESTART_JAVA=FAIL start_java"; echo "WRAPPER_EXIT=1"; exit 1; }
    local port="${E2E_API_PORT:-18080}"
    health_up "$port" || { echo "RESTART_JAVA=FAIL health"; echo "WRAPPER_EXIT=1"; exit 1; }
    local new_pid new_start new_cmd new_cur new_cmdline ext_after
    new_pid="$(cat "$JAVA_PID_FILE" 2>/dev/null || true)"
    new_start="$(ownership_get java_starttime || echo missing)"
    new_cmd="$(ownership_get java_cmd || echo missing)"
    new_cur="$(proc_starttime "$new_pid" 2>/dev/null || true)"
    new_cmdline="$(tr '\0' ' ' <"/proc/$new_pid/cmdline" 2>/dev/null || true)"
    ext_after="$(proc_starttime 1551 2>/dev/null || echo dead)"
    echo "NEW_PID=$new_pid"
    echo "java_pid=$(ownership_get java_pid || echo missing)"
    echo "java_starttime=$new_start"
    echo "java_cmd=$new_cmd"
    if [ -z "$new_pid" ] || [ "$new_pid" = "$old_pid" ] || [ "$new_cur" != "$new_start" ] \
        || [[ "$new_cmdline" != *"$new_cmd"* ]] || [ "$new_cmd" != "$E2E_JAR" ]; then
        echo "RESTART_JAVA=FAIL 新进程核对失败"
        echo "WRAPPER_EXIT=1"; exit 1
    fi
    if [ "$ext_before" = "dead" ] || [ "$ext_before" != "$ext_after" ]; then
        echo "RESTART_JAVA=FAIL 外部 Java 1551 状态变化"
        echo "WRAPPER_EXIT=1"; exit 1
    fi
    echo "HEALTH_UP=1"
    echo "EXT_1551_STARTTIME=$ext_after"
    echo "RESTART_JAVA=PASS"
    echo "WRAPPER_EXIT=0"
    exit 0
}

cmd_run() {
    local target="${1:-$EVIDENCE_DIR/${BASE_NAME}.txt}"
    case "$target" in
        /*) ;;
        *) target="$REPO_ROOT/$target" ;;
    esac
    mkdir -p "$EVIDENCE_DIR"
    load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
    if [ -e "$target" ]; then
        local rotated
        rotated="$(next_attempt_path "$BASE_NAME")" || { echo "[FATAL] 无法分配旧输出备份名"; exit 1; }
        mv "$target" "$rotated"
        echo "已保留旧输出：$rotated"
    fi
    echo "== R13-3 通知中断与进程重启探测 =="
    echo "repo=$REPO_ROOT"
    echo "run_dir=$RUN_DIR"
    echo "output=$target"
    echo "restart_jar=${E2E_JAR:-$DEFAULT_R13_JAR}"
    echo "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    "$PY_BIN" -B "$SCRIPT" --out-dir "$EVIDENCE_DIR" 2>&1 | tee "$target"
    local script_rc=${PIPESTATUS[0]}
    local scan_text scan_rc
    scan_text="$(scan_output "$target" 2>&1)"
    scan_rc=$?
    printf '%s\n' "$scan_text" | tee -a "$target"
    local json_file
    json_file="$(ls -1t "$EVIDENCE_DIR"/${BASE_NAME}-*.json 2>/dev/null | grep -v -- '-attempt-' | head -n 1 || true)"
    if [ -n "$json_file" ]; then
        local json_scan_text json_scan_rc
        json_scan_text="$(scan_output "$json_file" 2>&1)"
        json_scan_rc=$?
        printf '%s\n' "JSON_SCAN=${json_scan_text}" | tee -a "$target"
        if [ "$json_scan_rc" -ne 0 ] && [ "$scan_rc" -eq 0 ]; then scan_rc=$json_scan_rc; fi
    fi
    local rc=$script_rc
    if [ "$scan_rc" -ne 0 ] && [ "$rc" -eq 0 ]; then rc=3; fi
    if [ "$rc" -ne 0 ]; then
        echo "FAILED_OUTPUT_KEPT=$target"
    fi
    echo "WRAPPER_EXIT=$rc"
    exit "$rc"
}

cmd="${1:-}"
case "$cmd" in
    run)
        shift || true
        cmd_run "${1:-}"
        ;;
    --plan)
        load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
        "$PY_BIN" -B "$SCRIPT" --plan
        exit $?
        ;;
    __stop_execution)
        cmd_stop_execution
        ;;
    __start_execution)
        cmd_start_execution
        ;;
    __stop_runner)
        cmd_stop_runner
        ;;
    __start_runner)
        cmd_start_runner
        ;;
    __stop_java)
        cmd_stop_java
        ;;
    __start_java)
        cmd_start_java
        ;;
    __restart_java)
        cmd_restart_java
        ;;
    *)
        echo "用法: bash $0 {run [output-file]|--plan|__stop_execution|__start_execution|__stop_runner|__start_runner|__stop_java|__start_java|__restart_java}"
        exit 2
        ;;
esac
