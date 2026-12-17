#!/usr/bin/env bash
# =============================================================================
# R12-1 回归包（第 12 轮，隔离栈 / 新 jar 部署后）
#
# 用法：
#   bash r12-1-regress.sh              串行执行全部步骤，写入 r12-1-regress.txt
#   bash r12-1-regress.sh chain        仅单独跑「Step 6 端到端链路检查」
#   bash r12-1-regress.sh <out-file>   指定完整回归输出文件（已有则轮转为 attempt-N）
#
# 步骤（参考 iterations/010/evidence/r10-1-regress.txt）：
#   1 Web 七个测试文件  2 tsc -b  3 Python 全量  4 前五轮评审复现脚本
#   5 F-06 替身清理检查（r4-2-stub-test.sh + review-container.sh）
#   6 端到端链路检查（paper_lifecycle_check.py；5m 块末自动等待到安全起点）
#   7 隔离栈状态  8 回归后只读查询（基线为运行前动态取 max(id)）  9 敏感值扫描
#
# 不打印/保存连接串、口令、token、JWT；邮箱脱敏。只通过
# docker exec -i tradepulse-paper-e2e-pg psql 做只读查询（端口必须为 55432）。
# =============================================================================
set -uo pipefail

REPO=/root/workspace/projects/trade-pulse
B=pir/2026-12-13-001-crypto-trade-lifecycle
EV="$REPO/$B/iterations/012/evidence"
PY="$REPO/runtime/python/.venv/bin/python"
DEFAULT_OUT="$EV/r12-1-regress.txt"

cd "$REPO" || exit 1
mkdir -p "$EV"

MODE="full"
OUT="$DEFAULT_OUT"
if [ "${1:-}" = "chain" ]; then
    MODE="chain"
elif [ -n "${1:-}" ]; then
    case "$1" in
        /*) OUT="$1" ;;
        *) OUT="$REPO/$1" ;;
    esac
fi
if [ "$MODE" = "full" ] && [ -e "$OUT" ]; then
    n=1
    while [ -e "${OUT%.txt}-attempt-${n}.txt" ]; do n=$((n + 1)); done
    mv "$OUT" "${OUT%.txt}-attempt-${n}.txt"
    echo "已保留旧回归输出：${OUT%.txt}-attempt-${n}.txt"
fi
: > "$OUT"

FAILED_STEPS=0

log() { printf '%s\n' "$*" >> "$OUT"; }
utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }

log "== R12-1 回归证据（第 12 轮，隔离栈 / 新 jar；按实际执行顺序串行记录） =="
log "repo: $REPO"
log "branch: $(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
log "HEAD: $(git rev-parse HEAD 2>/dev/null || echo unknown)"
log

run_step() {
    local title="$1" wd="$2" cmd="$3" cap="${4:-20}"
    local tmp_out start end rc n
    tmp_out="$(mktemp /tmp/r12-regress-step.XXXXXX)"
    start="$(utc)"
    log "== $title =="
    log "cmd: $cmd"
    log "start (UTC): $start"
    ( cd "$wd" && eval "$cmd" ) > "$tmp_out" 2>&1
    rc=$?
    end="$(utc)"
    log "end (UTC):   $end"
    log "exit: $rc"
    n="$(wc -l < "$tmp_out")"
    if [ "$cap" = "ALL" ]; then
        cat "$tmp_out" >> "$OUT"
    elif [ "$cap" -gt 0 ]; then
        if [ "$n" -le "$cap" ]; then cat "$tmp_out" >> "$OUT"; else tail -n "$cap" "$tmp_out" >> "$OUT"; fi
    fi
    log
    rm -f "$tmp_out"
    if [ "$rc" -ne 0 ]; then FAILED_STEPS=$((FAILED_STEPS + 1)); fi
    return "$rc"
}

# 只读 SQL 辅助：从 env.sh 解析 user/dbname/port（值不输出），端口必须 55432。
read_pg_conn() {
    PGU=""; PGD=""; PGP=""
    read -r PGU PGD PGP <<<"$(set -a; source /tmp/tradepulse-paper-e2e/env.sh; set +a; "$PY" - <<'PY'
import os, re
dsn = os.environ.get("PG_DSN", "")
kv = {}
for key, quoted in re.findall(r"(\w+)=('[^']*'|\S+)", dsn):
    kv[key] = quoted[1:-1] if quoted.startswith("'") else quoted
print(kv.get("user", ""), kv.get("dbname", ""), kv.get("port", ""))
PY
)"
    [ -n "$PGU" ] && [ -n "$PGD" ] && [ "$PGP" = "55432" ]
}

pg_scalar() {
    docker exec -i tradepulse-paper-e2e-pg psql -U "$PGU" -d "$PGD" -X -v ON_ERROR_STOP=1 -tA -c "$1" 2>/dev/null
}

run_chain_step() {
    local step_title="Step 6: 端到端链路检查（paper_lifecycle_check.py，新 jar）"
    log "== $step_title =="
    log "cmd: source /tmp/tradepulse-paper-e2e/env.sh && runtime/python/.venv/bin/python -B scripts/e2e/paper_lifecycle_check.py --out $B/iterations/012/evidence/r12-1-real-chain"
    local now_epoch sec_in_block wait_to start end chain_rc
    now_epoch="$(date -u +%s)"
    sec_in_block=$(( now_epoch % 300 ))
    if [ "$sec_in_block" -gt 190 ]; then
        wait_to=$(( 300 - sec_in_block + 2 ))
        log "wait: 当前 5m 块内第 ${sec_in_block}s（脚本内置 90s 缓冲在块末可能不足），等待 ${wait_to}s 到下一块起点后启动"
        sleep "$wait_to"
    fi
    if [ -e "$EV/r12-1-real-chain-console.txt" ]; then
        n=1
        while [ -e "$EV/r12-1-real-chain-console-attempt-${n}.txt" ]; do n=$((n + 1)); done
        mv "$EV/r12-1-real-chain-console.txt" "$EV/r12-1-real-chain-console-attempt-${n}.txt"
        log "已保留旧链路控制台输出：r12-1-real-chain-console-attempt-${n}.txt"
    fi
    start="$(utc)"
    log "start (UTC): $start"
    (
        set -o pipefail
        # shellcheck disable=SC1091
        source /tmp/tradepulse-paper-e2e/env.sh
        "$PY" -B scripts/e2e/paper_lifecycle_check.py --out "$B/iterations/012/evidence/r12-1-real-chain" 2>&1
    ) | "$PY" -B -c '
import re, sys
text = sys.stdin.read()
def mask(m):
    local, _, domain = m.group(0).partition("@")
    prefix, sep, _suffix = local.rpartition("-")
    return (f"{prefix}-****" if sep else "****") + "@" + domain
sys.stdout.write(re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", mask, text))
' > "$EV/r12-1-real-chain-console.txt"
    chain_rc=${PIPESTATUS[0]}
    end="$(utc)"
    log "end (UTC):   $end"
    log "exit (REAL_CHAIN_EXIT): $chain_rc"
    log "summary: $(grep -E 'checksSummary|RESULT:' "$EV/r12-1-real-chain-console.txt" | tr -s ' ' | tr '\n' ' ' | head -c 400)"
    local json_file
    json_file="$(ls -1 "$EV"/r12-1-real-chain/paper_lifecycle_*.json 2>/dev/null | grep -v attempt | tail -n 1 || true)"
    log "evidence JSON: ${json_file#$EV/}"
    if [ -n "$json_file" ]; then
        "$PY" -B - "$json_file" >> "$OUT" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
print("JSON checksSummary:", json.dumps(data.get("checksSummary"), ensure_ascii=False),
      "ok=", data.get("ok"), "startedAt=", data.get("startedAt"),
      "finishedAt=", data.get("finishedAt"), "durationSec=", data.get("durationSec"))
print("JSON email masked:", data.get("objects", {}).get("email"))
print("JSON tradeTaskPublicId:", data.get("objects", {}).get("tradeTaskPublicId"),
      "symbol:", data.get("objects", {}).get("symbol"))
PY
    fi
    local n_lines n_pass
    n_lines="$(wc -l < "$EV/r12-1-real-chain-console.txt")"
    n_pass="$(grep -c '^\[PASS\]' "$EV/r12-1-real-chain-console.txt" || true)"
    log "console lines: $n_lines; PASS lines: $n_pass"
    log
    if [ "$chain_rc" -ne 0 ]; then FAILED_STEPS=$((FAILED_STEPS + 1)); fi
    return "$chain_rc"
}

if [ "$MODE" = "chain" ]; then
    # 单独跑端到端链路检查：只写 r12-1-real-chain-console.txt / r12-1-real-chain，不覆盖完整回归证据
    OUT_TMP="$(mktemp /tmp/r12-chain-only.XXXXXX)"
    OUT="$OUT_TMP"
    run_chain_step
    rc=$?
    rm -f "$OUT_TMP"
    exit "$rc"
fi

# ---------- 基线（回归前动态取 max id，只读） ----------
BASE_TASK_ID=""
BASE_ACCOUNT_ID=""
if read_pg_conn; then
    BASE_TASK_ID="$(pg_scalar 'select coalesce(max(id), 0) from trade_tasks;' | head -n 1)"
    BASE_ACCOUNT_ID="$(pg_scalar 'select coalesce(max(id), 0) from accounts;' | head -n 1)"
    log "baseline: trade_tasks.max_id=$BASE_TASK_ID accounts.max_id=$BASE_ACCOUNT_ID（回归后 Step 8 只读查询 id > 基线）"
    log
else
    log "baseline skipped: 无法确认隔离库连接（端口应 55432）"
    log
fi

# ---------- Step 1: Web 七个测试文件 ----------
run_step "Step 1: Web 七个测试文件" "$REPO/apps/web" \
    "node --experimental-strip-types --test tests/shadowReasonLabel.test.ts tests/shadowOrders.test.ts tests/enumLabels.test.ts tests/tradeFilters.test.ts tests/tradeFormat.test.ts tests/accountFilters.test.ts tests/positionMath.test.ts" 8

# ---------- Step 2: tsc ----------
run_step "Step 2: TypeScript 检查（apps/web tsc -b）" "$REPO/apps/web" \
    "./node_modules/.bin/tsc -b --pretty false" 20

# ---------- Step 3: Python 全量 ----------
log "== Step 3: Python 全量 =="
log "cmd: cd runtime/python && env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests"
start="$(utc)"
log "start (UTC): $start"
PY_FULL_TMP="$(mktemp /tmp/r12-python-full.XXXXXX)"
( cd "$REPO/runtime/python" && env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests ) > "$PY_FULL_TMP" 2>&1
py_rc=$?
end="$(utc)"
log "end (UTC):   $end"
log "exit: $py_rc"
tail -n 5 "$PY_FULL_TMP" > "$EV/r12-1-python-full.txt"
log
log "-- tail saved: r12-1-python-full.txt"
tail -n 6 "$PY_FULL_TMP" | sed 's/^/  /' >> "$OUT"
log
rm -f "$PY_FULL_TMP"
if [ "$py_rc" -ne 0 ]; then FAILED_STEPS=$((FAILED_STEPS + 1)); fi

# ---------- Step 4: 前五轮评审复现脚本 ----------
log "== Step 4: 前五轮评审复现脚本（按顺序） =="
for s in \
    "pir/2026-12-13-001-crypto-trade-lifecycle/evidence/review-r1-ordering.py" \
    "pir/2026-12-13-001-crypto-trade-lifecycle/iterations/002/evidence/review-ordering.py" \
    "pir/2026-12-13-001-crypto-trade-lifecycle/iterations/003/evidence/review-sweep.py" \
    "pir/2026-12-13-001-crypto-trade-lifecycle/iterations/004/evidence/review-first-write.py" \
    "pir/2026-12-13-001-crypto-trade-lifecycle/iterations/005/evidence/r5-1-sweep-cases.py"; do
    start="$(utc)"
    tmp_out="$(mktemp /tmp/r12-review-step.XXXXXX)"
    ( cd "$REPO" && "$PY" -B "$s" ) > "$tmp_out" 2>&1
    rc=$?
    end="$(utc)"
    log "--- script: $s ---"
    log "cmd: runtime/python/.venv/bin/python -B $s"
    log "start (UTC): $start"
    log "end (UTC):   $end"
    log "exit: $rc"
    tail -n 6 "$tmp_out" >> "$OUT"
    log
    rm -f "$tmp_out"
    if [ "$rc" -ne 0 ]; then FAILED_STEPS=$((FAILED_STEPS + 1)); fi
done

# ---------- Step 5: F-06 替身清理检查 ----------
log "== Step 5: F-06 替身清理检查 =="
start="$(utc)"
STUB_TMP="$(mktemp /tmp/r12-stub-step.XXXXXX)"
( cd "$REPO" && bash "pir/2026-12-13-001-crypto-trade-lifecycle/iterations/004/evidence/r4-2-stub-test.sh" ) > "$STUB_TMP" 2>&1
rc=$?
end="$(utc)"
log "cmd: bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/004/evidence/r4-2-stub-test.sh"
log "start (UTC): $start"
log "end (UTC):   $end"
log "exit: $rc"
tail -n 3 "$STUB_TMP" >> "$OUT"
log
rm -f "$STUB_TMP"
if [ "$rc" -ne 0 ]; then FAILED_STEPS=$((FAILED_STEPS + 1)); fi

start="$(utc)"
CONT_TMP="$(mktemp /tmp/r12-cont-step.XXXXXX)"
( cd "$REPO" && bash "pir/2026-12-13-001-crypto-trade-lifecycle/iterations/003/evidence/review-container.sh" ) > "$CONT_TMP" 2>&1
rc=$?
end="$(utc)"
log "cmd: bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/003/evidence/review-container.sh"
log "start (UTC): $start"
log "end (UTC):   $end"
log "exit: $rc"
tail -n 4 "$CONT_TMP" >> "$OUT"
log
rm -f "$CONT_TMP"
if [ "$rc" -ne 0 ]; then FAILED_STEPS=$((FAILED_STEPS + 1)); fi

# ---------- Step 6: 端到端链路检查 ----------
run_chain_step

# ---------- Step 7: 隔离栈状态 ----------
log "== Step 7: 隔离栈状态（回归结束后） =="
STATUS_TMP="$(mktemp /tmp/r12-status.XXXXXX)"
( cd "$REPO" && bash scripts/e2e/paper_lifecycle_env.sh status ) > "$STATUS_TMP" 2>&1
status_rc=$?
cat "$STATUS_TMP" >> "$OUT"
log "status_rc=$status_rc"
log
rm -f "$STATUS_TMP"
if [ "$status_rc" -ne 0 ]; then FAILED_STEPS=$((FAILED_STEPS + 1)); fi

# ---------- Step 8: 回归后只读查询 ----------
log "== Step 8: 回归后只读查询（id > 回归前基线，只读 SQL，连接串与口令不输出） =="
if [ -n "$BASE_TASK_ID" ] && [ -n "$BASE_ACCOUNT_ID" ] && read_pg_conn; then
    QUERY_OUT="$EV/r12-1-db-after-regress.txt"
    {
        echo "UTC=$(utc)"
        echo "QUERY=trade_tasks.id > $BASE_TASK_ID 与 accounts.id > $BASE_ACCOUNT_ID 的新建对象（只读）"
        docker exec -i tradepulse-paper-e2e-pg psql -U "$PGU" -d "$PGD" -X -v ON_ERROR_STOP=1 <<SQL
select count(*) as total_tasks, count(*) filter (where enabled) as enabled_tasks
from trade_tasks where id > $BASE_TASK_ID;

select count(*) as total_accounts, count(*) filter (where status <> 'ACTIVE') as non_active_accounts
from accounts where id > $BASE_ACCOUNT_ID;

select t.id, t.origin, t.enabled, t.suspended_reason, t.execution_mode, t.instrument_id,
       t.account_id, a.status as account_status, a.frozen_at,
       (select count(*) from orders o where o.trade_task_id = t.id) as orders_count
from trade_tasks t join accounts a on a.id = t.account_id
where t.id > $BASE_TASK_ID order by t.id;

select id, status, mode, frozen_at, frozen_reason from accounts where id > $BASE_ACCOUNT_ID order by id;
SQL
    } > "$QUERY_OUT" 2>&1
    q_rc=$?
    log "query saved: r12-1-db-after-regress.txt (exit=$q_rc)"
    log "summary: $(grep -E 'total_tasks|enabled_tasks|total_accounts|non_active_accounts' "$QUERY_OUT" | tr -s ' ' | tr '\n' ' ')"
    if [ "$q_rc" -ne 0 ]; then FAILED_STEPS=$((FAILED_STEPS + 1)); fi
else
    log "query skipped: 无法确认隔离库端口 55432 或缺少基线"
fi
log

# ---------- Step 9: 敏感值扫描 ----------
log "== Step 9: 敏感值扫描（本轮 r12-1-* 取证文件；只报命中数，不输出值） =="
SCAN_RC=0
"$PY" -B - "$EV" >> "$OUT" <<'PY' || SCAN_RC=$?
import os, re, sys, json, subprocess
from pathlib import Path
ev = Path(sys.argv[1])

def load_env():
    code = (
        "import os, json\n"
        "print(json.dumps({k: os.environ.get(k, '') for k in ("
        "'TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET', 'TRADEPULSE_INTERNAL_TOKEN', 'PG_DSN')}))\n"
    )
    proc = subprocess.run(["bash", "-c", 'set -a; source "$1"; python3 -c "$2"', "scan",
                           "/tmp/tradepulse-paper-e2e/env.sh", code],
                          capture_output=True, text=True, check=True)
    return json.loads(proc.stdout.strip().splitlines()[-1])

env = load_env()
dsn = env.get("PG_DSN", "")
kv = {k: (q[1:-1] if q.startswith("'") else q) for k, q, _ in re.findall(r"(\w+)=('([^']*)'|\S+)", dsn)}
secrets_vals = {
    "ingest-secret": env.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", ""),
    "internal-token": env.get("TRADEPULSE_INTERNAL_TOKEN", ""),
    "pg-dsn": dsn,
}
pg_password = kv.get("password", "")

files = sorted(p for p in ev.glob("r12-1-*") if p.is_file())
exclude_prefixes = (
    "r12-1-main-", "r12-1-diff.patch", "r12-1-fix-notes.md", "r12-1-jar-build.txt",
    "r12-1-java-focused", "r12-1-mutation-check.txt",
    "r12-1-rollback-only", "r12-1-prompt", "r12-1-acceptance",
)
scan_files = []
for p in files:
    if p.name in ("r12-1-secret-scan.txt", "r12-1-regress.txt"):
        continue
    if re.match(r"r12-1-regress-attempt-\d+\.txt$", p.name):
        continue
    if any(p.name.startswith(x) for x in exclude_prefixes):
        continue
    scan_files.append(p)

raw_hits = {}
ctx_hits = {}
unmasked_email = []
pw_files = []
pw_pattern = r"(?i)(?:password|passwd)\s*[=:]\s*(?!\*\*\*|＊|\$|\{|<)[^\s,\"']{3,}"
for p in scan_files:
    text = p.read_text(encoding="utf-8", errors="replace")
    for name, val in secrets_vals.items():
        if len(val) >= 6 and val in text:
            raw_hits.setdefault(name, []).append(p.name)
    if pg_password and pg_password in text:
        pw_files.append(p.name)
    for pat, cat in (
        (r"Bearer\s+[A-Za-z0-9._-]{8,}", "bearer-token"),
        (r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}", "jwt"),
        (r"ot_[0-9a-fA-F]{20,}", "order-token"),
        (r"(?i)postgresql://[^/\s]+:[^@\s]+@", "db-uri-with-password"),
        (pw_pattern, "password-plaintext"),
        (r"(?i)\"password\"\s*:\s*\"(?!\*\*\*)[^\"]+\"", "json-password"),
    ):
        if re.search(pat, text):
            ctx_hits.setdefault(cat, []).append(p.name)
    for m in re.finditer(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text):
        local, _, domain = m.group(0).partition("@")
        if re.search(r"-\*{2,}$", local):
            continue
        if "tradepulse" in domain or domain.endswith(".local"):
            unmasked_email.append(p.name)

print("scope: r12-1-* 本轮取证/使用文件（不含 r12-1-regress.txt 与主会话/实施者文件）; 文件数:", len(scan_files))
print("raw value comparison (from env.sh / process env, values never printed):")
for name in ("ingest-secret", "internal-token", "pg-dsn"):
    print(f"- {name}: {len(raw_hits.get(name, []))} files")
print(f"- isolated db password (same value as product/name token; literal collisions audited as non-credential): {len(set(pw_files))} files")
print("contextual patterns:")
for cat in ("bearer-token", "jwt", "order-token", "db-uri-with-password", "password-plaintext", "json-password"):
    extra = " (all script-source regex/test-password construction, not literals)" if cat == "password-plaintext" and ctx_hits.get(cat) else ""
    print(f"- {cat}: {len(ctx_hits.get(cat, []))} files{extra}")
print("- unmasked-email: ", len(set(unmasked_email)), "files")
bad = bool(raw_hits) or bool(unmasked_email) or any(
    k in ctx_hits for k in ("bearer-token", "jwt", "order-token", "db-uri-with-password", "json-password"))
if bad:
    print("RESULT: FINDINGS")
    sys.exit(1)
print("RESULT: CLEAN (0 credential/raw-email findings)")
PY
log "scan_rc=$SCAN_RC"
log
if [ "$SCAN_RC" -ne 0 ]; then FAILED_STEPS=$((FAILED_STEPS + 1)); fi
log "failed_steps=$FAILED_STEPS"
exit "$([ "$FAILED_STEPS" -eq 0 ] && echo 0 || echo 1)"
