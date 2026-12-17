#!/usr/bin/env bash
# =============================================================================
# R11-1 交易运行控制（AC-4）证据脚本包装
#
# 子命令：
#   run <output-file>          全量时间线（先脱敏保存 execution.log；运行后做残留密钥扫描）
#   smoke                      仅 setup 冒烟（注册/账户/指标/策略/预热/交易/开启/冻结/解冻/关闭）
#   preflight                  只读状态与归属核对（不启停任何进程）
#   preflight-engine-cycle     仅通过 ownership 核对 helper 停/启 execution engine 并 check_workers
#   __stop_execution           供 python 通过 subprocess 调用（ownership 核对后停 execution engine）
#   __start_execution          供 python 通过 subprocess 调用（启动 execution engine + check_workers）
#
# 只允许经 scripts/e2e/paper_lifecycle_env.sh 的 stop_pid / start_execution / check_workers
# 操作隔离栈 execution engine；不碰其它进程/容器/库；不打印或保存任何密钥/令牌。
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

EVIDENCE_DIR="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/011/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
SCRIPT="$EVIDENCE_DIR/r11-1-trade-control.py"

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
    local dst="$EVIDENCE_DIR/r11-1-execution-log-before-stop.txt"
    if [ ! -f "${EXECUTION_LOG:-}" ]; then
        printf 'execution.log 不存在（%s）\n' "${EXECUTION_LOG:-<unset>}" > "$dst"
        echo "已写入空证据（execution.log 不存在）：$dst"
        return 0
    fi
    R11_SCRUB_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R11_SCRUB_INTERNAL_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
    "$PY_BIN" -B - "$EXECUTION_LOG" "$dst" <<'PY'
import os
import re
import sys

src, dst = sys.argv[1], sys.argv[2]
text = open(src, "r", encoding="utf-8", errors="replace").read()


def scrub(text: str) -> str:
    patterns = [
        r"(?i)(password\s*=\s*)[^\s,'\"]+",
        r"(?i)(PGPASSWORD\s*=\s*)[^\s,'\"]+",
        r"(?i)(POSTGRES_PASSWORD\s*=\s*)[^\s,'\"]+",
        r"(?i)(sandbox_password\s*=\s*)[^\s,'\"]+",
        r"(?i)(executor_password\s*=\s*)[^\s,'\"]+",
        r"(?i)(password\s*:\s*)[^\s,'\"]+",
        r"""(?i)("?(?:access|refresh)Token"?\s*[:=]\s*")[^"]+""",
        r"(?i)(Bearer\s+)[A-Za-z0-9._-]{8,}",
        r"ot_[0-9a-fA-F]{16,}",
    ]
    for pattern in patterns:
        if pattern.startswith("ot_"):
            text = re.sub(pattern, "ot_***", text)
        else:
            text = re.sub(pattern, r"\1***", text)
    for name in ("R11_SCRUB_INGEST", "R11_SCRUB_INTERNAL_TOKEN"):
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
for name in ("R11_SCRUB_INGEST", "R11_SCRUB_INTERNAL_TOKEN"):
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
    R11_SCAN_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R11_SCAN_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
    "$PY_BIN" -B - "$file" <<'PY'
import os
import re
import sys

path = sys.argv[1]
text = open(path, "r", encoding="utf-8", errors="replace").read()
findings = []


def add(cat):
    findings.append(cat)


for env_name, cat in (
    ("R11_SCAN_INGEST", "ingest-secret-value"),
    ("R11_SCAN_TOKEN", "internal-token-value"),
):
    secret = os.environ.get(env_name, "")
    if secret and len(secret) >= 6 and secret in text:
        add(cat)

pats = [
    (r"""(?i)password\s*[=:]\s*(?!\*\*\*)[^\s,"']+""", "password-assignment"),
    (r"""Bearer\s+[A-Za-z0-9._-]{8,}""", "bearer-token"),
    (r"""ot_[0-9a-fA-F]{20,}""", "order-token"),
    (r"""(?i)"(?:access|refresh)Token"\s*:\s*"(?!\*\*\*)[^"]+""", "auth-token-json"),
    (r"""pir-r11-\d{8}-\d{6}-[A-Za-z0-9]{6,}@""", "unmasked-email"),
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

cmd_preflight() {
    load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
    local out="$EVIDENCE_DIR/r11-1-preflight.txt"
    ( "$PY_BIN" -B "$SCRIPT" --preflight ) 2>&1 | tee "$out"
    local rc=${PIPESTATUS[0]}
    scan_output "$out"
    local scan_rc=$?
    if [ "$scan_rc" -ne 0 ] && [ "$rc" -eq 0 ]; then rc=3; fi
    echo "WRAPPER_EXIT=$rc"
    exit "$rc"
}

cmd_smoke() {
    load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
    local out="$EVIDENCE_DIR/r11-1-smoke.txt"
    if [ -f "$out" ]; then
        out="$(next_attempt_path r11-1-smoke)" || { echo "[FATAL] 无法分配 smoke 输出文件名"; exit 1; }
    fi
    echo "smoke 输出：$out"
    ( "$PY_BIN" -B "$SCRIPT" --smoke ) 2>&1 | tee "$out"
    local rc=${PIPESTATUS[0]}
    scan_output "$out"
    local scan_rc=$?
    if [ "$scan_rc" -ne 0 ] && [ "$rc" -eq 0 ]; then rc=3; fi
    echo "WRAPPER_EXIT=$rc"
    exit "$rc"
}

cmd_run() {
    local target="${1:-$EVIDENCE_DIR/r11-1-trade-control.txt}"
    case "$target" in
        /*) ;;
        *) target="$REPO_ROOT/$target" ;;
    esac
    mkdir -p "$EVIDENCE_DIR"
    local base
    base="$(basename "$target")"
    if [ -e "$target" ]; then
        local rotated
        rotated="$(next_attempt_path r11-1-trade-control)" || { echo "[FATAL] 无法分配旧输出备份名"; exit 1; }
        mv "$target" "$rotated"
        echo "已保留旧输出：$rotated"
    fi
    load_env || { echo "WRAPPER_EXIT=1"; exit 1; }

    trap '__rc=$?; ensure_engine_running; exit "$__rc"' EXIT
    save_execution_log_before_stop || { echo "WRAPPER_EXIT=1"; exit 1; }

    echo "== R11-1 交易运行控制（AC-4）全量时间线 =="
    echo "repo=$REPO_ROOT"
    echo "run_dir=$RUN_DIR"
    echo "output=$target"
    echo "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    ( "$PY_BIN" -B "$SCRIPT" --out-dir "$EVIDENCE_DIR" ) 2>&1 | tee "$target"
    local script_rc=${PIPESTATUS[0]}
    scan_output "$target"
    local scan_rc=$?
    local rc=$script_rc
    if [ "$scan_rc" -ne 0 ] && [ "$rc" -eq 0 ]; then rc=3; fi
    if [ "$rc" -ne 0 ] && [ "$base" = "r11-1-trade-control.txt" ]; then
        local saved
        saved="$(next_attempt_path r11-1-trade-control)" || saved="${target%.txt}-failed.txt"
        mv "$target" "$saved"
        echo "FAILED_OUTPUT_SAVED=$saved"
    fi
    echo "WRAPPER_EXIT=$rc"
    exit "$rc"
}

cmd_preflight_engine_cycle() {
    load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
    local stopped=0
    cleanup_cycle() {
        local rc=$?
        if [ "$stopped" = 1 ]; then
            echo "[trap] execution engine 处于停止状态，尝试恢复"
            start_execution
            ( check_workers ) || echo "[trap] check_workers 失败"
        fi
        exit "$rc"
    }
    trap cleanup_cycle EXIT

    echo "== preflight-engine-cycle：ownership 核对停/启 execution engine =="
    save_execution_log_before_stop || { echo "WRAPPER_EXIT=1"; exit 1; }
    local old_pid="missing"
    [ -f "$EXECUTION_PID_FILE" ] && old_pid="$(cat "$EXECUTION_PID_FILE" 2>/dev/null || echo missing)"
    echo "停止前 execution pid: $old_pid"
    print_triple
    stop_pid "execution engine" "$EXECUTION_PID_FILE" execution
    local stop_rc=$?
    if [ "$stop_rc" -ne 0 ]; then
        echo "PREFLIGHT_ENGINE_CYCLE=FAIL stop_pid rc=$stop_rc"
        echo "WRAPPER_EXIT=1"
        exit 1
    fi
    if [ -f "$EXECUTION_PID_FILE" ]; then
        echo "PREFLIGHT_ENGINE_CYCLE=FAIL pid 文件仍存在：$EXECUTION_PID_FILE"
        echo "WRAPPER_EXIT=1"
        exit 1
    fi
    if [ "$old_pid" != "missing" ] && kill -0 "$old_pid" 2>/dev/null; then
        echo "PREFLIGHT_ENGINE_CYCLE=FAIL 旧 pid $old_pid 仍存活"
        echo "WRAPPER_EXIT=1"
        exit 1
    fi
    echo "旧 execution engine 已退出且 pid 文件已移除（旧 pid $old_pid）"
    stopped=1
    start_execution
    local start_rc=$?
    if [ "$start_rc" -ne 0 ]; then
        echo "PREFLIGHT_ENGINE_CYCLE=FAIL start_execution rc=$start_rc"
        echo "WRAPPER_EXIT=1"
        exit 1
    fi
    ( check_workers )
    local cw_rc=$?
    if [ "$cw_rc" -ne 0 ]; then
        echo "PREFLIGHT_ENGINE_CYCLE=FAIL check_workers rc=$cw_rc"
        echo "WRAPPER_EXIT=1"
        exit 1
    fi
    stopped=0
    local new_pid="missing"
    [ -f "$EXECUTION_PID_FILE" ] && new_pid="$(cat "$EXECUTION_PID_FILE" 2>/dev/null || echo missing)"
    echo "新 execution pid: $new_pid"
    print_triple
    if [ "$new_pid" = "missing" ] || [ "$new_pid" = "$old_pid" ]; then
        echo "PREFLIGHT_ENGINE_CYCLE=FAIL 新 pid 未变化（old=$old_pid new=$new_pid）"
        echo "WRAPPER_EXIT=1"
        exit 1
    fi
    echo "PREFLIGHT_ENGINE_CYCLE=PASS"
    echo "WRAPPER_EXIT=0"
    exit 0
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

cmd="${1:-}"
case "$cmd" in
    run)
        shift || true
        cmd_run "${1:-}"
        ;;
    smoke)
        cmd_smoke
        ;;
    preflight)
        cmd_preflight
        ;;
    preflight-engine-cycle)
        cmd_preflight_engine_cycle
        ;;
    __stop_execution)
        cmd_stop_execution
        ;;
    __start_execution)
        cmd_start_execution
        ;;
    *)
        echo "用法: bash $0 {run <output-file>|smoke|preflight|preflight-engine-cycle|__stop_execution|__start_execution}"
        exit 2
        ;;
esac
