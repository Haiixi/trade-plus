#!/usr/bin/env bash
# B：在最终代码上亲自复跑引擎的检查套件（实施者留在 checks/ 的输出是 17:18–17:46 的旧代码产物）。
# 会起服务的套 flock；输出写入 b-acceptance/engine-checks-rerun/。
set -u
cd "$(dirname "$0")/../../../../../.." || exit 2
B=pir/2026-11-24-001-java-to-python/iterations/020/evidence/b-acceptance
C=pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks
PY=runtime/python/.venv/bin/python
O="$B/engine-checks-rerun"
run() { # name, needs_lock(0/1), args...
  local name="$1" lock="$2"; shift 2
  { echo "# $name · $(date -u +%Y-%m-%dT%H:%M:%SZ) · cmd: $*"; 
    if [ "$lock" = "1" ]; then flock -w 3600 /tmp/pir20-services.lock "$@"; else "$@"; fi; echo "# exit=$?"; } > "$O/$name.txt" 2>&1
}
run check-samples-fixed 0 "$PY" -B "$C/check-samples-fixed.py"
run redirect-demo 1 "$PY" -B "$C/redirect-demo.py"
run check-auth 1 "$PY" -B "$C/check-auth.py"
run check-replay-gates 1 "$PY" -B "$C/check-replay-gates.py"
echo done > "$O/.complete"
