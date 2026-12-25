#!/usr/bin/env bash
# =============================================================================
# R17-1 持仓按交易归属真实链路探测包装（隔离栈 127.0.0.1:18080 / 18091 / 55432）
#
# 用法（在仓库根目录执行）：
#   bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/017/evidence/r17-1-ownership-probe.sh plan --scenario S1
#       只打印该场景的步骤与时间表，不发请求、不读库、不落盘
#   bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/017/evidence/r17-1-ownership-probe.sh run --scenario S1 [--smoke] [--out 输出文件]
#       执行场景；控制台写 r17-1-ownership-probe-<scenario>[-smoke].txt（旧输出轮转 -attempt-N.txt）
#
# 场景：S1 同桶双多头反向 / S1b 本交易无份额 / S2 不同桶 / S4 详情、人工消歧、停用并平仓 /
#       S3 别的交易有待成交平仓单 / S5 本交易自己的待成交平仓单
# 周期：只投递 5m K 线（签名摄入接口只接受 5m）。A 类交易用 5m；B 类交易用 15m，由服务端把连续
#       3 根 5m 聚合而成（BinanceFuturesCandleRollupService），不直接摄入 15m。
# 凭据：从 /tmp/tradepulse-paper-e2e/env.sh 载入环境变量（不打印、不落盘）；输出末尾附
# RESIDUAL_SECRET_SCAN、JSON_SCAN 与 WRAPPER_EXIT。本脚本不启停任何进程。
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

EVIDENCE_DIR="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/017/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
SCRIPT="$EVIDENCE_DIR/r17-1-ownership-probe.py"

MODE="${1:-}"
shift || true
SCENARIO="S1"
SMOKE=""
OUT_ARG=""
while [ $# -gt 0 ]; do
    case "$1" in
        --scenario) SCENARIO="${2:-}"; shift 2 ;;
        --smoke) SMOKE="--smoke"; shift ;;
        --out) OUT_ARG="${2:-}"; shift 2 ;;
        *) echo "未知参数：$1"; echo "WRAPPER_EXIT=2"; exit 2 ;;
    esac
done
SUFFIX=""
[ -n "$SMOKE" ] && SUFFIX="-smoke"
BASE_NAME="r17-1-ownership-probe-${SCENARIO,,}${SUFFIX}"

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
    R17_SCAN_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R17_SCAN_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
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
    ("R17_SCAN_INGEST", "ingest-secret-value"),
    ("R17_SCAN_TOKEN", "internal-token-value"),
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
                    if isinstance(v, str) and v not in ("***", "set", "missing"):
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
    (r"""pir-r1[0-9]+-[a-z0-9-]+-\d{8}-\d{6}-[A-Za-z0-9]{6,}@""", "unmasked-probe-email"),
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

case "$MODE" in
    plan)
        "$PY_BIN" -B "$SCRIPT" --scenario "$SCENARIO" --plan
        exit $?
        ;;
    run)
        target="$OUT_ARG"
        [ -n "$target" ] || target="$EVIDENCE_DIR/${BASE_NAME}.txt"
        case "$target" in
            /*) ;;
            *) target="$REPO_ROOT/$target" ;;
        esac
        mkdir -p "$EVIDENCE_DIR"
        load_env || { echo "WRAPPER_EXIT=1"; exit 1; }
        rotate_target_if_exists "$target" "$BASE_NAME" || { echo "WRAPPER_EXIT=1"; exit 1; }
        {
            echo "== R17-1 持仓按交易归属真实链路探测 scenario=${SCENARIO}${SUFFIX:+ (smoke)} =="
            echo "repo=$REPO_ROOT"
            echo "run_dir=$RUN_DIR"
            echo "output=$target"
            echo "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        } | tee "$target"
        "$PY_BIN" -B "$SCRIPT" --scenario "$SCENARIO" --out-dir "$EVIDENCE_DIR" $SMOKE 2>&1 | tee -a "$target"
        script_rc=${PIPESTATUS[0]}
        json_file="$(ls -1t "$EVIDENCE_DIR"/${BASE_NAME}-2*.json 2>/dev/null | head -n 1 || true)"
        finish_wrapper "$target" "$script_rc" "$json_file"
        ;;
    *)
        echo "用法: bash $0 {plan|run} --scenario {S1|S1b|S2|S4|S3|S5} [--smoke] [--out file]"
        echo "WRAPPER_EXIT=2"
        exit 2
        ;;
esac
