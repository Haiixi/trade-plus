#!/usr/bin/env bash
# =============================================================================
# R7-1 Stage 1：用新构建的 jar 重启隔离 Java API（ownership 核对）
#
# - 只通过 scripts/e2e/paper_lifecycle_env.sh 的 stop_pid / start_java 操作隔离栈 Java。
# - 不重启 runner / runtime / execution engine；不打印任何密钥/口令/令牌。
# - 若 Java 已停止但尚未成功启动，EXIT trap 会通过同一 helper 重新启动。
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
NEW_JAR="/tmp/pir-r7-build/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
OLD_JAR_FRAGMENT="/tmp/pir-r3-build"

if [ ! -f "$RUN_DIR/env.sh" ]; then
    echo "[FATAL] 找不到环境文件：$RUN_DIR/env.sh"
    exit 1
fi
# shellcheck disable=SC1091
source "$RUN_DIR/env.sh"
# shellcheck disable=SC1091
source "$REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh"
set +e
RUN_DIR="${E2E_RUN_DIR:-$RUN_DIR}"

export E2E_JAR="$NEW_JAR"

if ! declare -F stop_pid >/dev/null || ! declare -F start_java >/dev/null \
    || ! declare -F check_workers >/dev/null || ! declare -F ownership_get >/dev/null \
    || ! declare -F health_up >/dev/null; then
    echo "[FATAL] 无法载入 lifecycle helper"
    exit 1
fi
if [ ! -f "$E2E_JAR" ]; then
    echo "[FATAL] 新 jar 不存在：$E2E_JAR"
    exit 1
fi

echo "UTC_START=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "COMMAND=bash $0"
echo "CWD=$REPO_ROOT"
echo "E2E_JAR=$E2E_JAR"
echo "E2E_JAR_SHA256=$(sha256sum "$E2E_JAR" | awk '{print $1}')"
echo "JAVA_PID_FILE=$JAVA_PID_FILE"

stopped=0
started=0
cleanup_restart() {
    local rc=$?
    if [ "$stopped" = 1 ] && [ "$started" = 0 ]; then
        echo "[trap] Java 已停止且未成功启动，尝试通过 start_java 恢复"
        export E2E_JAR
        start_java
        echo "[trap] start_java 退出码 $?"
    fi
    echo "EXIT=$rc"
    exit "$rc"
}
trap cleanup_restart EXIT

old_pid="$(cat "$JAVA_PID_FILE" 2>/dev/null || true)"
old_rec_pid="$(ownership_get java_pid || echo missing)"
old_rec_start="$(ownership_get java_starttime || echo missing)"
old_rec_cmd="$(ownership_get java_cmd || echo missing)"
echo "旧 Java 归属三项:"
echo "  java_pid=$old_rec_pid"
echo "  java_starttime=$old_rec_start"
echo "  java_cmd=$old_rec_cmd"
echo "旧 java pid 文件=$old_pid"
case "$old_rec_cmd" in
    *"$OLD_JAR_FRAGMENT"*) echo "旧 cmd 确认含 $OLD_JAR_FRAGMENT" ;;
    *) echo "[FATAL] 旧归属记录命令行不含 $OLD_JAR_FRAGMENT：$old_rec_cmd"; exit 1 ;;
esac

stop_pid "java-api" "$JAVA_PID_FILE" java
stop_rc=$?
echo "stop_pid rc=$stop_rc"
if [ "$stop_rc" -ne 0 ]; then
    echo "[FATAL] stop_pid 失败"
    exit 1
fi
if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
    echo "[FATAL] 旧 Java pid $old_pid 仍存活"
    exit 1
fi
if [ -f "$JAVA_PID_FILE" ]; then
    echo "[FATAL] java pid 文件仍存在：$JAVA_PID_FILE"
    exit 1
fi
stopped=1
echo "旧 Java 已退出且 pid 文件已移除（旧 pid ${old_pid:-missing}）"

start_java
start_rc=$?
echo "start_java rc=$start_rc"
if [ "$start_rc" -ne 0 ]; then
    echo "[FATAL] start_java 失败"
    exit 1
fi
started=1

health_code="$(curl -sS --max-time 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:18080/actuator/health" 2>/dev/null || echo 000)"
health_body="$(curl -fsS --max-time 3 "http://127.0.0.1:18080/actuator/health" 2>/dev/null || true)"
echo "health HTTP=$health_code body=$health_body"
if [ "$health_code" != "200" ] || ! health_up 18080; then
    echo "[FATAL] /actuator/health 非 200 UP"
    exit 1
fi

( check_workers )
cw_rc=$?
echo "check_workers rc=$cw_rc"
if [ "$cw_rc" -ne 0 ]; then
    echo "[FATAL] check_workers 失败"
    exit 1
fi

new_pid="$(cat "$JAVA_PID_FILE" 2>/dev/null || true)"
new_rec_pid="$(ownership_get java_pid || echo missing)"
new_rec_start="$(ownership_get java_starttime || echo missing)"
new_rec_cmd="$(ownership_get java_cmd || echo missing)"
new_cur_start="$(proc_starttime "$new_pid" 2>/dev/null || true)"
new_cmdline="$(tr '\0' ' ' <"/proc/$new_pid/cmdline" 2>/dev/null || true)"
echo "新 Java 归属三项:"
echo "  java_pid=$new_rec_pid"
echo "  java_starttime=$new_rec_start"
echo "  java_cmd=$new_rec_cmd"
echo "新 java pid 文件=$new_pid"
echo "新 /proc starttime=$new_cur_start"
echo "新 cmdline 含新 jar 路径=$([[ "$new_cmdline" == *"$NEW_JAR"* ]] && echo yes || echo no)"
if [ -z "$new_pid" ] || [ "$new_pid" = "${old_pid:-}" ]; then
    echo "[FATAL] 新 pid 未变化（old=${old_pid:-missing} new=${new_pid:-missing}）"
    exit 1
fi
if [ "$new_rec_pid" != "$new_pid" ] || [ "$new_rec_start" != "$new_cur_start" ] || [ "$new_rec_cmd" != "$NEW_JAR" ]; then
    echo "[FATAL] 新 Java 归属记录不一致"
    exit 1
fi
case "$new_rec_cmd" in
    *"/tmp/pir-r7-build/"*) echo "新 cmd 含 /tmp/pir-r7-build/：OK" ;;
    *) echo "[FATAL] 新 cmd 不含 /tmp/pir-r7-build/：$new_rec_cmd"; exit 1 ;;
esac
if [[ "$new_cmdline" != *"$NEW_JAR"* ]]; then
    echo "[FATAL] /proc cmdline 不含新 jar"
    exit 1
fi

status_out="$(bash scripts/e2e/paper_lifecycle_env.sh status 2>&1)"
status_rc=$?
echo "$status_out"
echo "status rc=$status_rc"
if [ "$status_rc" -ne 0 ] || [[ "$status_out" != *"结论：healthy"* ]]; then
    echo "[FATAL] 环境状态非 healthy"
    exit 1
fi
echo "RESTART_JAVA=PASS"
echo "OLD_PID=${old_pid:-missing}"
echo "NEW_PID=$new_pid"
exit 0
