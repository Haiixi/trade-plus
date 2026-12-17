#!/usr/bin/env bash
# =============================================================================
# R11-1 Stage 1：用新构建的 jar 重启隔离 Java API（ownership 核对）
#
# - 只通过 scripts/e2e/paper_lifecycle_env.sh 的 stop_pid / start_java 操作隔离栈 Java。
# - 不重启 runner / runtime / execution engine；不打印任何密钥/口令/令牌。
# - 停止前把当前隔离 java.log 脱敏保存为 r11-1-java-log-before-restart.txt。
# - 若 Java 已停止但尚未成功启动，EXIT trap 会通过同一 helper 重新启动。
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

EVIDENCE_DIR="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/011/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
NEW_JAR="/tmp/pir-r11-build/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
EXPECTED_SHA256="${R11_EXPECTED_SHA256:-}"

if [ -z "${EXPECTED_SHA256:-}" ] || [ "$EXPECTED_SHA256" = "TBD" ]; then
    echo "[FATAL] 未设置 R11_EXPECTED_SHA256（或仍为 TBD），拒绝执行重启"
    exit 1
fi
if ! [[ "$EXPECTED_SHA256" =~ ^[0-9a-f]{64}$ ]]; then
    echo "[FATAL] R11_EXPECTED_SHA256 不是 64 位小写十六进制摘要"
    exit 1
fi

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
echo "HEAD=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
echo "E2E_JAR=$E2E_JAR"
JAR_SHA="$(sha256sum "$E2E_JAR" | awk '{print $1}')"
echo "E2E_JAR_SHA256=$JAR_SHA"
if [ "$JAR_SHA" != "$EXPECTED_SHA256" ]; then
    echo "[FATAL] 新 jar SHA-256 不符：$JAR_SHA"
    exit 1
fi
echo "JAVA_PID_FILE=$JAVA_PID_FILE"

save_java_log_masked() {
    local src="${JAVA_LOG_PATH:-}"
    local dst="$EVIDENCE_DIR/r11-1-java-log-before-restart.txt"
    if [ -z "$src" ] || [ ! -f "$src" ]; then
        printf 'java.log 不存在（%s）\n' "${src:-<unset>}" > "$dst"
        echo "已写入空证据（java.log 不存在）：$dst"
        return 0
    fi
    R11_SCRUB_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R11_SCRUB_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
    "$PY_BIN" -B - "$src" "$dst" <<'PY'
import os
import re
import sys

src, dst = sys.argv[1], sys.argv[2]
text = open(src, "r", encoding="utf-8", errors="replace").read()


def _mask_email(m):
    local, domain = m.group(1), m.group(2)
    if "-" in local:
        masked = local.rsplit("-", 1)[0] + "-****"
    else:
        masked = "****"
    return masked + "@" + domain


def scrub(text: str) -> str:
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
    for pattern, repl in patterns:
        text = re.sub(pattern, repl, text)
    text = re.sub(
        r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", _mask_email, text
    )
    for name in ("R11_SCRUB_INGEST", "R11_SCRUB_TOKEN"):
        secret = os.environ.get(name, "")
        if secret and len(secret) >= 6:
            text = text.replace(secret, "***")
    return text


cleaned = scrub(text)
lines = cleaned.splitlines()
open(dst, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print(f"已保存脱敏 java.log：{dst}（{len(lines)} 行）")
residual = []
for name in ("R11_SCRUB_INGEST", "R11_SCRUB_TOKEN"):
    secret = os.environ.get(name, "")
    if secret and len(secret) >= 6 and any(secret in line for line in lines):
        residual.append(name)
for marker in ("password=", "PASSWORD=", "PGPASSWORD="):
    if any(marker in line and "***" not in line.split(marker, 1)[1][:6] for line in lines):
        residual.append(marker)
if re.search(r"pir-r\d-\d{8}-\d{6}-[A-Za-z0-9]{6,}@", "\n".join(lines)):
    residual.append("unmasked-email")
if residual:
    raise SystemExit("脱敏后仍疑似含敏感值：" + ",".join(sorted(set(residual))))
PY
    local rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "[FATAL] 保存脱敏 java.log 失败（rc=$rc）"
        return 1
    fi
    return 0
}

save_java_log_masked || exit 1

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

status_before_out="$(bash scripts/e2e/paper_lifecycle_env.sh status 2>&1)"
status_before_rc=$?
printf '%s\n' "UTC=$(date -u +%Y-%m-%dT%H:%M:%SZ)" "COMMAND=bash scripts/e2e/paper_lifecycle_env.sh status" "" "$status_before_out" "status_rc=$status_before_rc" \
    > "$EVIDENCE_DIR/r11-1-stack-status-before.txt"
if [ "$status_before_rc" -ne 0 ] || [[ "$status_before_out" != *"结论：healthy"* ]]; then
    echo "[FATAL] 重启前隔离栈状态非 healthy"
    exit 1
fi

old_pid="$(cat "$JAVA_PID_FILE" 2>/dev/null || true)"
old_rec_pid="$(ownership_get java_pid || echo missing)"
old_rec_start="$(ownership_get java_starttime || echo missing)"
old_rec_cmd="$(ownership_get java_cmd || echo missing)"
old_cur_start="$(proc_starttime "$old_pid" 2>/dev/null || true)"
old_cmdline="$(tr '\0' ' ' <"/proc/$old_pid/cmdline" 2>/dev/null || true)"
echo "旧 Java 归属三项:"
echo "  java_pid=$old_rec_pid"
echo "  java_starttime=$old_rec_start"
echo "  java_cmd=$old_rec_cmd"
echo "旧 java pid 文件=$old_pid"
echo "旧 /proc starttime=$old_cur_start"
echo "旧 cmdline=$old_cmdline"
if [ -z "$old_pid" ] || [ "$old_rec_pid" != "$old_pid" ]; then
    echo "[FATAL] 旧 java 归属 pid 与 pid 文件不一致（rec=${old_rec_pid:-missing} file=${old_pid:-missing}）"
    exit 1
fi
if [ -z "$old_cur_start" ] || [ "$old_rec_start" != "$old_cur_start" ]; then
    echo "[FATAL] 旧 java starttime 与归属记录不一致（rec=${old_rec_start:-missing} cur=${old_cur_start:-missing}）"
    exit 1
fi
if [[ "$old_cmdline" != *"$old_rec_cmd"* ]]; then
    echo "[FATAL] 旧 java 命令行不含归属记录片段：$old_rec_cmd"
    exit 1
fi
if [[ "$old_rec_cmd" == *"$NEW_JAR"* ]]; then
    echo "[FATAL] 旧 java 已在使用最终 jar，无需重启：$old_rec_cmd"
    exit 1
fi
echo "旧 cmd 与归属记录一致：$old_rec_cmd"

runtime_pid_before="$(cat "$RUNTIME_PID_FILE" 2>/dev/null || true)"
runner_pid_before="$(cat "$RUNNER_PID_FILE" 2>/dev/null || true)"
engine_pid_before="$(cat "$EXECUTION_PID_FILE" 2>/dev/null || true)"
ext_java_start_before="$(proc_starttime 1745453 2>/dev/null || echo dead)"
echo "重启前其他进程: runtime=$runtime_pid_before runner=$runner_pid_before engine=$engine_pid_before external_java_starttime=$ext_java_start_before"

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
    *"/tmp/pir-r11-build/"*) echo "新 cmd 含 /tmp/pir-r11-build/：OK" ;;
    *) echo "[FATAL] 新 cmd 不含 /tmp/pir-r11-build/：$new_rec_cmd"; exit 1 ;;
esac
if [[ "$new_cmdline" != *"$NEW_JAR"* ]]; then
    echo "[FATAL] /proc cmdline 不含新 jar"
    exit 1
fi

runtime_pid_after="$(cat "$RUNTIME_PID_FILE" 2>/dev/null || true)"
runner_pid_after="$(cat "$RUNNER_PID_FILE" 2>/dev/null || true)"
engine_pid_after="$(cat "$EXECUTION_PID_FILE" 2>/dev/null || true)"
ext_java_start_after="$(proc_starttime 1745453 2>/dev/null || echo dead)"
echo "重启后其他进程: runtime=$runtime_pid_after runner=$runner_pid_after engine=$engine_pid_after external_java_starttime=$ext_java_start_after"
if [ "$runtime_pid_before" != "$runtime_pid_after" ] || [ "$runner_pid_before" != "$runner_pid_after" ] \
    || [ "$engine_pid_before" != "$engine_pid_after" ]; then
    echo "[FATAL] runner/runtime/engine pid 发生变化"
    exit 1
fi
if [ "$ext_java_start_before" = "dead" ] || [ "$ext_java_start_before" != "$ext_java_start_after" ]; then
    echo "[FATAL] 外部 Java 1745453 状态或 starttime 变化"
    exit 1
fi
echo "其他进程未变化：runtime/runner/engine/external_java 均与重启前一致"

status_out="$(bash scripts/e2e/paper_lifecycle_env.sh status 2>&1)"
status_rc=$?
echo "$status_out"
echo "status rc=$status_rc"
printf '%s\n' "UTC=$(date -u +%Y-%m-%dT%H:%M:%SZ)" "COMMAND=bash scripts/e2e/paper_lifecycle_env.sh status" "" "$status_out" "status_rc=$status_rc" \
    > "$EVIDENCE_DIR/r11-1-stack-status-after.txt"
if [ "$status_rc" -ne 0 ] || [[ "$status_out" != *"结论：healthy"* ]]; then
    echo "[FATAL] 环境状态非 healthy"
    exit 1
fi
echo "RESTART_JAVA=PASS"
echo "OLD_PID=${old_pid:-missing}"
echo "NEW_PID=$new_pid"
echo "UTC_END=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
exit 0
