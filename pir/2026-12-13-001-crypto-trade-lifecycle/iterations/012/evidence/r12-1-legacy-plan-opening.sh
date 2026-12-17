#!/usr/bin/env bash
# =============================================================================
# R12-1 Stage 2：存量订阅冻结联动链路探测包装（S1–S6，B1–B7 证据）
#
# 子命令：
#   run                     运行 S1–S6 探测（先脱敏保存 execution.log；运行后做残留密钥扫描）
#   __stop_execution        供 python 通过 subprocess 调用（ownership 核对后停 execution engine）
#   __start_execution       供 python 通过 subprocess 调用（启动 execution engine + check_workers）
#
# 只允许经 scripts/e2e/paper_lifecycle_env.sh 的 stop_pid / start_execution / check_workers
# 操作隔离栈 execution engine；不碰其它进程/容器/库；不打印或保存任何密钥/令牌。
# 结果 JSON 写入 evidence 目录（r12-1-legacy-plan-opening-<UTC>.json），供页面回放脚本读取。
# 输出文件末尾追加 RESIDUAL_SECRET_SCAN 行。
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

EVIDENCE_DIR="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/012/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
SCRIPT="$EVIDENCE_DIR/r12-1-legacy-plan-opening.py"

load_env() {
    if [ ! -f "$RUN_DIR/env.sh" ]; then
        echo "[FATAL] 找不到隔离环境文件：$RUN_DIR/env.sh"
        return 1
    fi
    # shellcheck disable=SC1091
    source "$RUN_DIR/env.sh"
    if [ -z "${API_BASE:-}" ] || [ -z "${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" ]; then
        echo "[FATAL] 无法从 $RUN_DIR/env.sh 载入 API_BASE / 摄入密钥"
        return 1
    fi
    # shellcheck disable=SC1091
    source "$REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh"
    if ! declare -F stop_pid >/dev/null || ! declare -F start_execution >/dev/null \
        || ! declare -F check_workers >/dev/null || ! declare -F ownership_get >/dev/null; then
        echo "[FATAL] 无法载入 $REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh 的 helper"
        return 1
    fi
    set +e
    RUN_DIR="${E2E_RUN_DIR:-$RUN_DIR}"
    if [ ! -x "$PY_BIN" ]; then
        echo "[FATAL] 缺少 Python 虚拟环境：$PY_BIN"
        return 1
    fi
    return 0
}

next_attempt_path() {
    # next_attempt_path <prefix-without-.txt> : 返回第一个不存在的 attempt 文件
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

save_execution_log_before_stop() {
    local dst="$EVIDENCE_DIR/r12-1-legacy-plan-opening-execution-log-before-run.txt"
    if [ ! -f "${EXECUTION_LOG:-}" ]; then
        printf 'execution.log 不存在（%s）\n' "${EXECUTION_LOG:-<unset>}" > "$dst"
        echo "已写入空证据（execution.log 不存在）：$dst"
        return 0
    fi
    R12P_SCRUB_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R12P_SCRUB_INTERNAL_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
    "$PY_BIN" -B - "$EXECUTION_LOG" "$dst" <<'PY'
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
        (r"(?i)(PG_DSN\s*=\s*)[^\n]+", r"\1***"),
    ]
    for pattern, repl in patterns:
        text = re.sub(pattern, repl, text)
    text = re.sub(
        r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", _mask_email, text
    )
    for name in ("R12P_SCRUB_INGEST", "R12P_SCRUB_INTERNAL_TOKEN"):
        secret = os.environ.get(name, "")
        if secret and len(secret) >= 6:
            text = text.replace(secret, "***")
    return text


cleaned = scrub(text)
lines = cleaned.splitlines()
open(dst, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print(f"已保存脱敏日志：{dst}（{len(lines)} 行）")
residual = []
for marker in ("password=", "PASSWORD=", "PGPASSWORD="):
    if any(marker in line and "***" not in line.split(marker, 1)[1][:6] for line in lines):
        residual.append(marker)
for name in ("R12P_SCRUB_INGEST", "R12P_SCRUB_INTERNAL_TOKEN"):
    secret = os.environ.get(name, "")
    if secret and len(secret) >= 6 and any(secret in line for line in lines):
        residual.append(name)
if residual:
    raise SystemExit("脱敏后仍疑似含敏感值：" + ",".join(sorted(set(residual))))
PY
    local rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "[FATAL] 保存脱敏 execution.log 失败（rc=$rc）"
        return 1
    fi
    return 0
}

scan_output() {
    local file="$1"
    if [ ! -f "$file" ]; then
        echo "RESIDUAL_SECRET_SCAN: FAIL (missing output file)"
        return 1
    fi
    R12P_SCAN_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R12P_SCAN_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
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
    ("R12P_SCAN_INGEST", "ingest-secret-value"),
    ("R12P_SCAN_TOKEN", "internal-token-value"),
):
    secret = os.environ.get(env_name, "")
    if secret and len(secret) >= 6 and secret in text:
        add(cat)

# JSON 结果（r12-1-legacy-plan-opening-*.json）：脚本交易密码字面量在 JSON 中不出现；
# 仅做值比较与结构化敏感键检查（password 值不得为明文），避免把脚本源码中的正则/构造字样误判。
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
                if key in ("email", "emailmasked") and isinstance(v, str):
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
    (r"""pir-r12-legacy-[a-z]+-\d{8}-\d{6}-[A-Za-z0-9]{6,}@""", "unmasked-probe-email"),
    (r"""pir-r12-\d{8}-\d{6}-[A-Za-z0-9]{6,}@""", "unmasked-email"),
    (r"""PG_DSN\s*=\s*[^\n]*password=(?!\*\*\*)""", "dsn-password"),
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

print_triple() {
    echo "ownership.env execution 三项:"
    echo "  execution_pid=$(ownership_get execution_pid || echo missing)"
    echo "  execution_starttime=$(ownership_get execution_starttime || echo missing)"
    echo "  execution_cmd=$(ownership_get execution_cmd || echo missing)"
}

ensure_engine_running() {
    local pid=""
    if [ -f "$EXECUTION_PID_FILE" ]; then
        pid="$(cat "$EXECUTION_PID_FILE" 2>/dev/null || true)"
    fi
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        return 0
    fi
    echo "[trap] execution engine 未处于运行状态，尝试通过 ownership helper 启动"
    start_execution
    local src=$?
    if [ "$src" -ne 0 ]; then
        echo "[trap] start_execution 退出码 $src"
        return 1
    fi
    ( check_workers )
    local cw=$?
    if [ "$cw" -ne 0 ]; then
        echo "[trap] check_workers 退出码 $cw"
        return "$cw"
    fi
    echo "[trap] execution engine 已恢复 pid $(cat "$EXECUTION_PID_FILE" 2>/dev/null || echo missing)"
    return 0
}

cmd_stop_execution() {
    load_env || { echo "STOP_OK=0"; exit 1; }
    local old_pid="missing"
    [ -f "$EXECUTION_PID_FILE" ] && old_pid="$(cat "$EXECUTION_PID_FILE" 2>/dev/null || echo missing)"
    echo "OLD_PID=$old_pid"
    echo "execution_pid=$(ownership_get execution_pid || echo missing)"
    echo "execution_starttime=$(ownership_get execution_starttime || echo missing)"
    echo "execution_cmd=$(ownership_get execution_cmd || echo missing)"
    stop_pid "execution engine" "$EXECUTION_PID_FILE" execution
    local rc=$?
    if [ "$rc" -ne 0 ]; then echo "STOP_OK=0"; exit 1; fi
    if [ -f "$EXECUTION_PID_FILE" ]; then
        echo "STOP_OK=0"
        exit 1
    fi
    if [ "$old_pid" != "missing" ] && kill -0 "$old_pid" 2>/dev/null; then
        echo "STOP_OK=0"
        exit 1
    fi
    echo "STOP_OK=1"
    exit 0
}

cmd_start_execution() {
    load_env || { echo "START_OK=0"; exit 1; }
    start_execution
    local start_rc=$?
    if [ "$start_rc" -ne 0 ]; then
        echo "START_OK=0"
        exit 1
    fi
    ( check_workers )
    local cw_rc=$?
    local new_pid="missing"
    [ -f "$EXECUTION_PID_FILE" ] && new_pid="$(cat "$EXECUTION_PID_FILE" 2>/dev/null || echo missing)"
    echo "NEW_PID=$new_pid"
    echo "execution_pid=$(ownership_get execution_pid || echo missing)"
    echo "execution_starttime=$(ownership_get execution_starttime || echo missing)"
    echo "execution_cmd=$(ownership_get execution_cmd || echo missing)"
    echo "CHECK_WORKERS_RC=$cw_rc"
    if [ "$cw_rc" -ne 0 ] || [ "$new_pid" = "missing" ]; then
        echo "START_OK=0"
        exit 1
    fi
    echo "START_OK=1"
    exit 0
}

cmd_run() {
    local target="${1:-$EVIDENCE_DIR/r12-1-legacy-plan-opening.txt}"
    case "$target" in
        /*) ;;
        *) target="$REPO_ROOT/$target" ;;
    esac
    mkdir -p "$EVIDENCE_DIR"
    local base
    base="$(basename "$target")"
    if [ -e "$target" ]; then
        local rotated
        rotated="$(next_attempt_path r12-1-legacy-plan-opening)" || { echo "[FATAL] 无法分配旧输出备份名"; exit 1; }
        mv "$target" "$rotated"
        echo "已保留旧输出：$rotated"
    fi
    load_env || { echo "WRAPPER_EXIT=1"; exit 1; }

    trap '__rc=$?; ensure_engine_running; exit "$__rc"' EXIT
    save_execution_log_before_stop || { echo "WRAPPER_EXIT=1"; exit 1; }

    echo "== R12-1 存量订阅冻结联动链路探测（S1–S6 / B1–B7） =="
    echo "repo=$REPO_ROOT"
    echo "run_dir=$RUN_DIR"
    echo "output=$target"
    echo "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    ( R12_EVIDENCE_DIR="$EVIDENCE_DIR" "$PY_BIN" -B "$SCRIPT" --out-dir "$EVIDENCE_DIR" ) 2>&1 | tee "$target"
    local script_rc=${PIPESTATUS[0]}
    local scan_text
    scan_text="$(scan_output "$target" 2>&1)"
    local scan_rc=$?
    printf '%s\n' "$scan_text"
    local json_file
    json_file="$(ls -1t "$EVIDENCE_DIR"/r12-1-legacy-plan-opening-*.json 2>/dev/null | head -n 1 || true)"
    if [ -n "$json_file" ]; then
        local json_scan_text
        json_scan_text="$(scan_output "$json_file" 2>&1)"
        local json_scan_rc=$?
        printf '%s\n' "JSON_SCAN=${json_scan_text}"
        if [ "$json_scan_rc" -ne 0 ] && [ "$scan_rc" -eq 0 ]; then scan_rc=$json_scan_rc; fi
    fi
    local rc=$script_rc
    if [ "$scan_rc" -ne 0 ] && [ "$rc" -eq 0 ]; then rc=3; fi
    if [ "$rc" -ne 0 ] && [ "$base" = "r12-1-legacy-plan-opening.txt" ]; then
        echo "FAILED_OUTPUT_KEPT=$target"
    fi
    echo "WRAPPER_EXIT=$rc"
    exit "$rc"
}


save_java_log_masked() {
    local dst="$EVIDENCE_DIR/r12-1-java-log-before-restart.txt"
    local src="${JAVA_LOG_PATH:-}"
    if [ -z "$src" ] || [ ! -f "$src" ]; then
        printf 'java.log 不存在（%s）\n' "${src:-<unset>}" > "$dst"
        echo "已写入空证据（java.log 不存在）：$dst"
        return 0
    fi
    R12P_SCRUB_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R12P_SCRUB_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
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
for name in ("R12P_SCRUB_INGEST", "R12P_SCRUB_TOKEN"):
    secret = os.environ.get(name, "")
    if secret and len(secret) >= 6:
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
    local old_pid rec_pid rec_start rec_cmd cur_start cmdline
    old_pid="$(cat "$JAVA_PID_FILE" 2>/dev/null || true)"
    rec_pid="$(ownership_get java_pid || echo missing)"
    rec_start="$(ownership_get java_starttime || echo missing)"
    rec_cmd="$(ownership_get java_cmd || echo missing)"
    echo "OLD_PID=${old_pid:-missing}"
    echo "java_pid=$rec_pid"
    echo "java_starttime=$rec_start"
    echo "java_cmd=$rec_cmd"
    if [ -z "${old_pid:-}" ] || [ "$rec_pid" != "$old_pid" ]; then
        echo "RESTART_JAVA=FAIL pid 不一致"
        echo "WRAPPER_EXIT=1"; exit 1
    fi
    cur_start="$(proc_starttime "$old_pid" 2>/dev/null || true)"
    cmdline="$(tr '\0' ' ' <"/proc/$old_pid/cmdline" 2>/dev/null || true)"
    if [ -z "$cur_start" ] || [ "$rec_start" != "$cur_start" ] || [[ "$cmdline" != *"$rec_cmd"* ]]; then
        echo "RESTART_JAVA=FAIL ownership 三项不吻合"
        echo "WRAPPER_EXIT=1"; exit 1
    fi
    export E2E_JAR="$rec_cmd"
    local scope_before ext_before
    ext_before="$(proc_starttime 1551 2>/dev/null || echo dead)"
    stop_pid "java-api" "$JAVA_PID_FILE" java || { echo "RESTART_JAVA=FAIL stop_pid"; echo "WRAPPER_EXIT=1"; exit 1; }
    if kill -0 "$old_pid" 2>/dev/null; then
        echo "RESTART_JAVA=FAIL 旧 java 仍存活"
        echo "WRAPPER_EXIT=1"; exit 1
    fi
    start_java || { echo "RESTART_JAVA=FAIL start_java"; echo "WRAPPER_EXIT=1"; exit 1; }
    health_up 18080 || { echo "RESTART_JAVA=FAIL health"; echo "WRAPPER_EXIT=1"; exit 1; }
    ( check_workers ) || { echo "RESTART_JAVA=FAIL check_workers"; echo "WRAPPER_EXIT=1"; exit 1; }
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
        || [[ "$new_cmdline" != *"$new_cmd"* ]] || [ "$new_cmd" != "$rec_cmd" ]; then
        echo "RESTART_JAVA=FAIL 新进程核对失败"
        echo "WRAPPER_EXIT=1"; exit 1
    fi
    if [ "$ext_before" = "dead" ] || [ "$ext_before" != "$ext_after" ]; then
        echo "RESTART_JAVA=FAIL 外部 Java 1551 状态变化"
        echo "WRAPPER_EXIT=1"; exit 1
    fi
    echo "RESTART_JAVA=PASS"
    echo "WRAPPER_EXIT=0"
    exit 0
}

cmd="${1:-}"
case "$cmd" in
    run)
        shift || true
        cmd_run "${1:-}"
        ;;
    __stop_execution)
        cmd_stop_execution
        ;;
    __start_execution)
        cmd_start_execution
        ;;
    __restart_java)
        cmd_restart_java
        ;;
    *)
        echo "用法: bash $0 {run [output-file]|__stop_execution|__start_execution}"
        exit 2
        ;;
esac
