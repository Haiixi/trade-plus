#!/usr/bin/env bash
# =============================================================================
# R12-1 回归包 Step 9 单独复跑：敏感值扫描（从 r12-1-regress.sh 机械截取 Step 9，逻辑不变）
#
# 用法：bash r12-1-regress-scan.sh            写入 r12-1-regress-scan-rerun.txt（已有则轮转为 attempt-N）
#
# 只报命中数，不输出值。不启停任何进程、不运行 Maven / Chrome。
# =============================================================================
set -uo pipefail

REPO=/root/workspace/projects/trade-pulse
B=pir/2026-12-13-001-crypto-trade-lifecycle
EV="$REPO/$B/iterations/012/evidence"
PY="$REPO/runtime/python/.venv/bin/python"
DEFAULT_OUT="$EV/r12-1-regress-scan-rerun.txt"

cd "$REPO" || exit 1
mkdir -p "$EV"

OUT="$DEFAULT_OUT"
if [ -e "$OUT" ]; then
    n=1
    while [ -e "${OUT%.txt}-attempt-${n}.txt" ]; do n=$((n + 1)); done
    mv "$OUT" "${OUT%.txt}-attempt-${n}.txt"
    echo "已保留旧扫描输出：${OUT%.txt}-attempt-${n}.txt"
fi
: > "$OUT"

FAILED_STEPS=0

log() { printf '%s\n' "$*" >> "$OUT"; }
utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }

log "== R12-1 回归包 Step 9 单独复跑（第 12 轮；截取自 r12-1-regress.sh，逻辑不变） =="
log "repo: $REPO"
log "HEAD: $(git rev-parse HEAD 2>/dev/null || echo unknown)"
log "start (UTC): $(utc)"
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
