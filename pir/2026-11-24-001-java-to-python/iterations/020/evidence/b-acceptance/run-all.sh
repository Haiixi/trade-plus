#!/usr/bin/env bash
# B 等价驱动：逐场景独立进程、每次持服务锁。输出追加到 replay-after/b-drive-results.txt。
set -u
cd "$(dirname "$0")/../../../../../.." || exit 2
B=pir/2026-11-24-001-java-to-python/iterations/020/evidence/b-acceptance
PY=runtime/python/.venv/bin/python
out="$B/replay-after/b-drive-results.txt"
cases="${*:-normal generic-order empty-order legacy-permutation legacy-duplicate legacy-value late-event late-event-b frozen-value missing-assertions auth-missing fault-drop-notification fault-add-notification fault-mutate-notification-payload fault-drop-identity-a fault-drop-identity-b}"
echo "# B 等价驱动 · 修复后实测（020 引擎，临时输出目录，每场景独立进程；$(date -u +%Y-%m-%dT%H:%M:%SZ)）" > "$out"
overall=0
for c in $cases; do
  flock -w 3600 /tmp/pir20-services.lock "$PY" -B "$B/b-drive.py" "$c" 2>&1 | grep -E "^B-DRIVE|Traceback|Error" >> "$out"
  rc=${PIPESTATUS[0]}
  echo "# case=$c driver_exit=$rc (0 = 实测退出码符合预期)" >> "$out"
  overall=$((overall | rc))
done
echo "# overall=$overall" >> "$out"
exit $overall
