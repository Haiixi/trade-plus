#!/usr/bin/env bash
# =============================================================================
# R8-1 Stage 4：真实链路并发探针包装（F-07 补充证据）
#
# 子命令：
#   run                     并发探针（先脱敏保存 execution.log；运行后做残留密钥扫描）
#   __stop_execution        供 python 通过 subprocess 调用（ownership 核对后停 execution engine）
#   __start_execution       供 python 通过 subprocess 调用（启动 execution engine + check_workers）
#
# 只允许经 scripts/e2e/paper_lifecycle_env.sh 的 stop_pid / start_execution / check_workers
# 操作隔离栈 execution engine；不碰其它进程/容器/库；不打印或保存任何密钥/令牌。
# 输出文件末尾追加 RESIDUAL_SECRET_SCAN 行。
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

EVIDENCE_DIR="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/008/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
SCRIPT="$EVIDENCE_DIR/r8-1-concurrent-probe.py"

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
    local dst="$EVIDENCE_DIR/r8-1-concurrent-probe-execution-log-before-stop.txt"
    if [ ! -f "${EXECUTION_LOG:-}" ]; then
        printf 'execution.log 不存在（%s）\n' "${EXECUTION_LOG:-<unset>}" > "$dst"
        echo "已写入空证据（execution.log 不存在）：$dst"
        return 0
    fi
    R8P_SCRUB_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R8P_SCRUB_INTERNAL_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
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
        r"(?i)(password\s*=\s*)[^\s,'\"]+",
        r"(?i)(PGPASSWORD\s*=\s*)[^\s,'\"]+",
        r"(?i)(POSTGRES_PASSWORD\s*=\s*)[^\s,'\"]+",
        r"(?i)(sandbox_password\s*=\s*)[^\s,'\"]+",
        r"(?i)(executor_password\s*=\s*)[^\s,'\"]+",
        r"(?i)(password\s*:\s*)[^\s,'\"]+",
        r"""(?i)("?(?:access|refresh)Token"?\s*[:=]\s*")[^"]+""",
        r"(?i)(Bearer\s+)[A-Za-z0-9._-]{8,}",
        r"ot_[0-9a-fA-F]{16,}",
        r"(?i)(PG_DSN\s*=\s*)[^\n]+",
    ]
    for pattern in patterns:
        if pattern == r"ot_[0-9a-fA-F]{16,}":
            text = re.sub(pattern, "ot_***", text)
        else:
            text = re.sub(pattern, r"\1***", text)
    text = re.sub(
        r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", _mask_email, text
    )
    for name in ("R8P_SCRUB_INGEST", "R8P_SCRUB_INTERNAL_TOKEN"):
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
for name in ("R8P_SCRUB_INGEST", "R8P_SCRUB_INTERNAL_TOKEN"):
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
    R8P_SCAN_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R8P_SCAN_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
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
    ("R8P_SCAN_INGEST", "ingest-secret-value"),
    ("R8P_SCAN_TOKEN", "internal-token-value"),
):
    secret = os.environ.get(env_name, "")
    if secret and len(secret) >= 6 and secret in text:
        add(cat)

pats = [
    (r"""(?i)password\s*[=:]\s*(?!\*\*\*)[^\s,"']+""", "password-assignment"),
    (r"""Bearer\s+[A-Za-z0-9._-]{8,}""", "bearer-token"),
    (r"""ot_[0-9a-fA-F]{20,}""", "order-token"),
    (r"""(?i)"(?:access|refresh)Token"\s*:\s*"(?!\*\*\*)[^"]+""", "auth-token-json"),
    (r"""pir-r8-probe-\d{8}-\d{6}-[A-Za-z0-9]{6,}@""", "unmasked-probe-email"),
    (r"""pir-r8-\d{8}-\d{6}-[A-Za-z0-9]{6,}@""", "unmasked-email"),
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
    local target="${1:-$EVIDENCE_DIR/r8-1-concurrent-probe.txt}"
    case "$target" in
        /*) ;;
        *) target="$REPO_ROOT/$target" ;;
    esac
    mkdir -p "$EVIDENCE_DIR"
    local base
    base="$(basename "$target")"
    if [ -e "$target" ]; then
        local rotated
        rotated="$(next_attempt_path r8-1-concurrent-probe)" || { echo "[FATAL] 无法分配旧输出备份名"; exit 1; }
        mv "$target" "$rotated"
        echo "已保留旧输出：$rotated"
    fi
    load_env || { echo "WRAPPER_EXIT=1"; exit 1; }

    trap '__rc=$?; ensure_engine_running; exit "$__rc"' EXIT
    save_execution_log_before_stop || { echo "WRAPPER_EXIT=1"; exit 1; }

    echo "== R8-1 真实链路并发探针（F-07 补充证据） =="
    echo "repo=$REPO_ROOT"
    echo "run_dir=$RUN_DIR"
    echo "output=$target"
    echo "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    ( "$PY_BIN" -B "$SCRIPT" --out-dir "$EVIDENCE_DIR" --output "$target" ) 2>&1 | tee "$target"
    local script_rc=${PIPESTATUS[0]}
    local scan_text
    scan_text="$(scan_output "$target" 2>&1)"
    local scan_rc=$?
    echo "$scan_text"
    printf '%s\n' "$scan_text" >> "$target"
    local rc=$script_rc
    if [ "$scan_rc" -ne 0 ] && [ "$rc" -eq 0 ]; then rc=3; fi
    if [ "$rc" -ne 0 ] && [ "$base" = "r8-1-concurrent-probe.txt" ]; then
        local saved
        saved="$(next_attempt_path r8-1-concurrent-probe)" || saved="${target%.txt}-failed.txt"
        mv "$target" "$saved"
        echo "FAILED_OUTPUT_SAVED=$saved"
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
    __stop_execution)
        cmd_stop_execution
        ;;
    __start_execution)
        cmd_start_execution
        ;;
    *)
        echo "用法: bash $0 {run [output-file]|__stop_execution|__start_execution}"
        exit 2
        ;;
esac
