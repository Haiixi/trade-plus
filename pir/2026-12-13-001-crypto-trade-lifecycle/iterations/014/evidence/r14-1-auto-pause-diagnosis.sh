#!/usr/bin/env bash
# =============================================================================
# R14-1 策略连续报错自动暂停后运行诊断探测包装（隔离栈 127.0.0.1:18080 / 18091 / 55432）
#
# 用法：
#   bash r14-1-auto-pause-diagnosis.sh run [输出文件]
#       执行完整场景；控制台写 r14-1-auto-pause-diagnosis.txt
#   bash r14-1-auto-pause-diagnosis.sh --plan
#       只打印步骤与时间表，不发请求
#   bash r14-1-auto-pause-diagnosis.sh --smoke [输出文件]
#       只跑到 K1 基线并暂停后读一次诊断（原样打印，不校验修复文案）；
#       控制台写 r14-1-auto-pause-diagnosis-smoke.txt，首行标 SMOKE
#
# 凭据：从 /tmp/tradepulse-paper-e2e/env.sh 载入到环境变量（不打印、不落盘）；
# 输出末尾附 RESIDUAL_SECRET_SCAN、JSON_SCAN 与 WRAPPER_EXIT 行。本脚本不启停任何进程。
# 旧输出轮转为 <base>-attempt-N.txt，不覆盖。
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

EVIDENCE_DIR="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/014/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
SCRIPT="$EVIDENCE_DIR/r14-1-auto-pause-diagnosis.py"
BASE_NAME="r14-1-auto-pause-diagnosis"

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
    if [ ! -x "$PY_BIN" ]; then
        echo "[FATAL] 缺少 Python 虚拟环境：$PY_BIN"
        return 1
    fi
    # env.sh 与 helper 源码可能带 set -e；本包装脚本显式收集退出码，关闭 -e。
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
    R14_SCAN_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R14_SCAN_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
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
    ("R14_SCAN_INGEST", "ingest-secret-value"),
    ("R14_SCAN_TOKEN", "internal-token-value"),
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
    (r"""pir-r1[34]-[a-z-]+-\d{8}-\d{6}-[A-Za-z0-9]{6,}@""", "unmasked-probe-email"),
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

rotate_target_if_exists() {
    local target="$1" prefix="$2" rotated
    if [ -e "$target" ]; then
        rotated="$(next_attempt_path "$prefix")" || { echo "[FATAL] 无法分配旧输出备份名"; return 1; }
        mv "$target" "$rotated"
        echo "已保留旧输出：$rotated"
    fi
    return 0
}

finish_wrapper() {
    local target="$1" script_rc="$2" json_file="$3"
    local scan_text scan_rc
    scan_text="$(scan_output "$target" 2>&1)"
    scan_rc=$?
    printf '%s\n' "$scan_text" | tee -a "$target"
    if [ -n "$json_file" ]; then
        local json_scan_text json_scan_rc
        json_scan_text="$(scan_output "$json_file" 2>&1)"
        json_scan_rc=$?
        printf '%s\n' "JSON_SCAN=${json_scan_text}" | tee -a "$target"
        if [ "$json_scan_rc" -ne 0 ] && [ "$scan_rc" -eq 0 ]; then scan_rc=$json_scan_rc; fi
    fi
    local rc="$script_rc"
    if [ "$scan_rc" -ne 0 ] && [ "$rc" -eq 0 ]; then rc=3; fi
    if [ "$rc" -ne 0 ]; then
        echo "FAILED_OUTPUT_KEPT=$target" | tee -a "$target"
    fi
    echo "WRAPPER_EXIT=$rc" | tee -a "$target"
    exit "$rc"
}

cmd_run() {
    local target="" arg
    for arg in "$@"; do
        target="$arg"
    done
    [ -n "$target" ] || target="$EVIDENCE_DIR/${BASE_NAME}.txt"
    case "$target" in
        /*) ;;
        *) target="$REPO_ROOT/$target" ;;
    esac
    mkdir -p "$EVIDENCE_DIR"
    load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
    rotate_target_if_exists "$target" "$BASE_NAME" || { echo "WRAPPER_EXIT=1"; exit 1; }
    {
        echo "== R14-1 策略自动暂停后诊断探测 =="
        echo "repo=$REPO_ROOT"
        echo "run_dir=$RUN_DIR"
        echo "output=$target"
        echo "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    } | tee "$target"
    "$PY_BIN" -B "$SCRIPT" --out-dir "$EVIDENCE_DIR" 2>&1 | tee -a "$target"
    local script_rc=${PIPESTATUS[0]}
    local json_file
    json_file="$(ls -1t "$EVIDENCE_DIR"/${BASE_NAME}-*.json 2>/dev/null | grep -v -- '-attempt-' | grep -v -- '-smoke-' | head -n 1 || true)"
    finish_wrapper "$target" "$script_rc" "$json_file"
}

cmd_smoke() {
    local target="" arg
    for arg in "$@"; do
        target="$arg"
    done
    [ -n "$target" ] || target="$EVIDENCE_DIR/${BASE_NAME}-smoke.txt"
    case "$target" in
        /*) ;;
        *) target="$REPO_ROOT/$target" ;;
    esac
    mkdir -p "$EVIDENCE_DIR"
    load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
    rotate_target_if_exists "$target" "${BASE_NAME}-smoke" || { echo "WRAPPER_EXIT=1"; exit 1; }
    {
        echo "SMOKE"
        echo "== R14-1 策略自动暂停后诊断探测 / smoke =="
        echo "repo=$REPO_ROOT"
        echo "run_dir=$RUN_DIR"
        echo "output=$target"
        echo "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    } | tee "$target"
    "$PY_BIN" -B "$SCRIPT" --smoke --out-dir "$EVIDENCE_DIR" 2>&1 | tee -a "$target"
    local script_rc=${PIPESTATUS[0]}
    local json_file
    json_file="$(ls -1t "$EVIDENCE_DIR"/${BASE_NAME}-smoke-*.json 2>/dev/null | head -n 1 || true)"
    finish_wrapper "$target" "$script_rc" "$json_file"
}

cmd="${1:-}"
case "$cmd" in
    --plan)
        shift || true
        load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
        "$PY_BIN" -B "$SCRIPT" --plan "$@"
        exit $?
        ;;
    --smoke)
        shift || true
        cmd_smoke "$@"
        ;;
    run)
        shift || true
        cmd_run "$@"
        ;;
    *)
        echo "用法: bash $0 {run [output-file]|--plan|--smoke [output-file]}"
        exit 2
        ;;
esac
