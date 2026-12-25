#!/usr/bin/env bash
# =============================================================================
# R18-1 交易作用域 / V66 未确认窗口真实链路探测包装（隔离栈 127.0.0.1:18080 / 18091 / 55432）
#
# 用法（在仓库根目录执行）：
#   bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/018/evidence/r18-1-trade-scope-probe.sh plan --scenario S6
#       只打印该场景的步骤与时间表，不发请求、不读库、不落盘（S7 的计划输出同时打印引擎停机要求）
#   bash .../r18-1-trade-scope-probe.sh run --scenario S6 [--smoke] [--out 输出文件]
#   bash .../r18-1-trade-scope-probe.sh run --scenario S7 [--out 输出文件]
#       执行场景；控制台写 r18-1-trade-scope-probe-<scenario>[-smoke].txt（旧输出轮转 -attempt-N.txt）
#
# 场景：
#   S6  同账户、同标的、同策略（同桶）、同方向（多）的 5m + 15m 两笔 AUTO 交易（止损/止盈/riskPct 不同），
#       跨过一个完整小时的行情触发止损告警：告警、标签、详情各自独立；停用并平仓只释放 A，
#       B 仍 RUNNING、份额与桶占用不变。--smoke 在两笔都开仓后停止（不等整点）。
#   S7  真实订单 + 真实 PostgreSQL + 真实执行引擎代码 + 人为设置 V66 探测缓存/打桩（隔离库已是 V66，
#       无法复现真实迁移先后；本场景明确是「真实订单、真实 PG、真实引擎代码 + 人为探测状态」）。
#       需要 r18-engine 单元停着：包装器在运行 S7 前检查 r18-engine.service 不是 active，否则拒绝并提示
#       先停引擎；运行结束打印提醒「请重启 r18-engine」（包装器自身不启停任何单元）。
#
# 行情约束：只投递 5m K 线（签名摄入只接受 5m）；S6 的 A 订阅 5m、B 订阅 15m（15m 由服务端按 3 根连续 5m
#       自动聚合）。两笔交易共用同一个「只买」策略（上涨买、其余不动；5m 与 15m 分支止损/止盈不同），
#       因此下跌 K 线只触发止损告警 / 标签，不会产生反向平仓信号。
# 凭据：从 /tmp/tradepulse-paper-e2e/env.sh 载入环境变量（不打印、不落盘）；输出末尾附
#       RESIDUAL_SECRET_SCAN、JSON_SCAN 与 WRAPPER_EXIT。本包装器不启停任何进程。
#
# 运行计划（第 18 轮证据，输出统一放 iterations/018/evidence/，文件名保留 r17 前缀以表明来源）：
#   1) 复跑第 17 轮六个场景（用 r17 的脚本；若 r18 栈已切换，先确认隔离栈健康）：
#        bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/017/evidence/r17-1-ownership-probe.sh run --scenario S1  --out pir/2026-12-13-001-crypto-trade-lifecycle/iterations/018/evidence/r17-1-ownership-probe-s1-r18.txt
#        bash .../iterations/017/evidence/r17-1-ownership-probe.sh run --scenario S1b --out pir/.../iterations/018/evidence/r17-1-ownership-probe-s1b-r18.txt
#        bash .../iterations/017/evidence/r17-1-ownership-probe.sh run --scenario S2  --out pir/.../iterations/018/evidence/r17-1-ownership-probe-s2-r18.txt
#        bash .../iterations/017/evidence/r17-1-ownership-probe.sh run --scenario S4  --out pir/.../iterations/018/evidence/r17-1-ownership-probe-s4-r18.txt
#        bash .../iterations/017/evidence/r17-1-ownership-probe.sh run --scenario S3  --out pir/.../iterations/018/evidence/r17-1-ownership-probe-s3-r18.txt
#        bash .../iterations/017/evidence/r17-1-ownership-probe.sh run --scenario S5  --out pir/.../iterations/018/evidence/r17-1-ownership-probe-s5-r18.txt
#      （r17 探测的 JSON 仍写回 017/evidence/，如需归档可复制到 018/evidence/ 并在报告注明来源。）
#   2) S6（要求 18080/18091 健康、r18-engine 运行中）：
#        bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/018/evidence/r18-1-trade-scope-probe.sh run --scenario S6
#   3) S7（要求引擎停着，由主会话停启）：
#        systemctl stop r18-engine.service
#        bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/018/evidence/r18-1-trade-scope-probe.sh run --scenario S7
#        systemctl start r18-engine.service    # 或在 r18-engine 不存在时由主会话按 r18-1-stack-deploy.sh 的方式启动
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
cd "$REPO_ROOT"

EVIDENCE_DIR="$REPO_ROOT/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/018/evidence"
RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
PY_BIN="$REPO_ROOT/runtime/python/.venv/bin/python"
SCRIPT="$EVIDENCE_DIR/r18-1-trade-scope-probe.py"

MODE="${1:-}"
shift || true
SCENARIO="S6"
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
BASE_NAME="r18-1-trade-scope-probe-${SCENARIO,,}${SUFFIX}"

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

require_engine_stopped() {
    # S7：隔离栈执行引擎必须停着（由主会话停启；本包装器不启停单元）
    local unit state
    for unit in r18-engine.service r17-engine.service; do
        state="$(systemctl show -p ActiveState --value "$unit" 2>/dev/null || true)"
        if [ "$state" = "active" ] || [ "$state" = "activating" ]; then
            echo "[FATAL] 场景 S7 需要执行引擎停着，但 $unit 当前 ActiveState=$state"
            echo "请先由主会话停止引擎：systemctl stop r18-engine.service（若在跑的是 r17-engine，则先完成栈切换）"
            return 1
        fi
    done
    # 也核对 execution.pid 指向的进程是否仍存活（防止单元名不同遗漏）
    if [ -f "$RUN_DIR/execution.pid" ]; then
        local pid
        pid="$(cat "$RUN_DIR/execution.pid" 2>/dev/null || true)"
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            local cmdline
            cmdline="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
            if [[ "$cmdline" == *"tradepulse_runtime.execution_engine.main"* ]]; then
                echo "[FATAL] 场景 S7 需要执行引擎停着，但 execution.pid=$pid 仍在运行（$cmdline）"
                echo "请先停止该执行引擎（主会话负责）"
                return 1
            fi
        fi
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

scan_output() {
    local file="$1"
    if [ ! -f "$file" ]; then
        echo "RESIDUAL_SECRET_SCAN: FAIL (missing output file)"
        return 1
    fi
    R18_SCAN_INGEST="${TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET:-}" \
    R18_SCAN_TOKEN="${TRADEPULSE_INTERNAL_TOKEN:-}" \
    R18_SCAN_PG_PASSWORD="${R18_PG_PASSWORD_SCAN:-}" \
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
    ("R18_SCAN_INGEST", "ingest-secret-value"),
    ("R18_SCAN_TOKEN", "internal-token-value"),
):
    secret = os.environ.get(env_name, "")
    if secret and len(secret) >= 4 and secret in text:
        add(cat)

# PG 密码值可能与产品名相同，只在以 password=<值> 形式出现时判为泄漏；其它口令赋值由下方正则覆盖
pg_password = os.environ.get("R18_SCAN_PG_PASSWORD", "")
if pg_password and len(pg_password) >= 4 and re.search(
    r"password=" + re.escape(pg_password), text, re.IGNORECASE
):
    add("pg-password-value")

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
                if key in ("password", "passwd", "secret", "token", "accesstoken", "refreshtoken",
                           "ingestsecret", "internaltoken"):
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
        # 只用于残留扫描的 PG_DSN 密码值（不打印）
        R18_PG_PASSWORD_SCAN=""
        if [ -n "${PG_DSN:-}" ]; then
            R18_PG_PASSWORD_SCAN="$(printf '%s' "$PG_DSN" | awk '{for(i=1;i<=NF;i++) if ($i ~ /^password=/) { sub(/^password=/, "", $i); print $i }}')"
        fi
        export R18_PG_PASSWORD_SCAN
        if [ "$SCENARIO" = "S7" ]; then
            require_engine_stopped || { echo "WRAPPER_EXIT=1"; exit 1; }
        fi
        rotate_target_if_exists "$target" "$BASE_NAME" || { echo "WRAPPER_EXIT=1"; exit 1; }
        {
            echo "== R18-1 交易作用域 / V66 未确认窗口真实链路探测 scenario=${SCENARIO}${SUFFIX:+ (smoke)} =="
            echo "repo=$REPO_ROOT"
            echo "run_dir=$RUN_DIR"
            echo "output=$target"
            echo "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        } | tee "$target"
        "$PY_BIN" -B "$SCRIPT" --scenario "$SCENARIO" --out-dir "$EVIDENCE_DIR" $SMOKE 2>&1 | tee -a "$target"
        script_rc=${PIPESTATUS[0]}
        json_file="$(ls -1t "$EVIDENCE_DIR"/${BASE_NAME}-2*.json 2>/dev/null | head -n 1 || true)"
        if [ "$SCENARIO" = "S7" ]; then
            echo "REMINDER: 请重启 r18-engine（S7 期间由主会话停止，包装器不启停任何单元）" | tee -a "$target"
        fi
        finish_wrapper "$target" "$script_rc" "$json_file"
        ;;
    *)
        echo "用法: bash $0 {plan|run} --scenario {S6|S7} [--smoke] [--out file]"
        echo "WRAPPER_EXIT=2"
        exit 2
        ;;
esac
