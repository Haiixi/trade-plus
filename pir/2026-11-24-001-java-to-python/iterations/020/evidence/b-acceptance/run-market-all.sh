#!/usr/bin/env bash
# B 行情探针：逐场景独立进程（驱动自持服务锁）。输出追加到 market-after/b-market-probe-results.txt。
set -u
cd "$(dirname "$0")/../../../../../.." || exit 2
B=pir/2026-11-24-001-java-to-python/iterations/020/evidence/b-acceptance
PY=runtime/python/.venv/bin/python
mkdir -p "$B/market-after"
out="$B/market-after/b-market-probe-results.txt"
cases="${*:-normal http-reverse-java-list http-reverse-java-candles http-mutate-python-field http-extra-field-python http-timestamp-regress real-inject-write-python real-inject-notify-java fault-drop-step fault-drop-assertions}"
echo "# B 行情探针（020 行情驱动，临时输出目录，每场景独立进程；$(date -u +%Y-%m-%dT%H:%M:%SZ)）" > "$out"
overall=0
for c in $cases; do
  "$PY" -B "$B/b-market-probe.py" "$c" 2>&1 | grep -E "^B-MARKET|Traceback|Error" >> "$out"
  rc=${PIPESTATUS[0]}
  echo "# case=$c probe_exit=$rc (0 = 实测退出码符合预期)" >> "$out"
  overall=$((overall | rc))
done
echo "# overall=$overall" >> "$out"
exit $overall
