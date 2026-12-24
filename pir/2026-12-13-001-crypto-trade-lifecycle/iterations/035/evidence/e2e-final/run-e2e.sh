#!/usr/bin/env bash
# R35-4 isolated-stack E2E runner (serial; starts its own PG/Java/runtime/runner/exec and tears down)
set -u
WT=/tmp/r35-clean
OUT=/tmp/r35-evidence/e2e
mkdir -p "$OUT"
export E2E_PG_PORT=55435
export E2E_PG_DB=tradepulse_r35_e2e
export E2E_PG_CONTAINER=tradepulse-r35-e2e-pg
export E2E_API_PORT=18108
export E2E_RUNTIME_PORT=18109
export E2E_RUN_DIR=/tmp/tradepulse-r35-e2e
export E2E_JAR="$WT/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
export TRADEPULSE_MARKETDATA_TRADING_FILTER_REFRESH_ENABLED=false
export TRADEPULSE_MARKETDATA_TRADING_FILTER_REFRESH_CRON=-
export TRADEPULSE_CN_POST_MARKET_CRON=-
rm -rf "$E2E_RUN_DIR" "$OUT/script-out"
rm -f "$OUT/connections-observed.txt" "$OUT/sampler.log" "$OUT/e2e-run.txt" "$OUT/sampler.stop" "$OUT/stack.pids" "$OUT/env-up.txt" "$OUT/env-down.txt"

cd "$WT" || exit 2
echo "=== up $(date -Iseconds) ==="
bash scripts/e2e/paper_lifecycle_env.sh up > "$OUT/env-up.txt" 2>&1
UP_RC=$?
echo "UP_RC=$UP_RC"
if [ "$UP_RC" -ne 0 ]; then tail -n 40 "$OUT/env-up.txt"; exit 1; fi
cat "$E2E_RUN_DIR/env.sh" > "$OUT/env.sh"
source "$OUT/env.sh"

PIDS="$(cat "$E2E_RUN_DIR/java.pid" 2>/dev/null) $(cat "$E2E_RUN_DIR/runtime.pid" 2>/dev/null) $(cat "$E2E_RUN_DIR/runner.pid" 2>/dev/null) $(cat "$E2E_RUN_DIR/execution.pid" 2>/dev/null)"
echo "$PIDS" | tr ' ' '\n' | grep -E '^[0-9]+$' > "$OUT/stack.pids"
echo "PIDS=$PIDS" | tee "$OUT/stack-pids.txt"
python3 /tmp/r35-evidence/clean/r35-conn-sampler.py "$OUT/stack.pids" "$OUT/connections-observed.txt" "$OUT/sampler.stop" 2 > "$OUT/sampler.log" 2>&1 &
echo $! > "$OUT/sampler.pid"
echo "SAMPLER_PID=$(cat "$OUT/sampler.pid")"

API_BASE="http://127.0.0.1:$E2E_API_PORT" \
TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET="$TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET" \
E2E_OUT_DIR="$OUT/script-out" \
python3 scripts/e2e/macd_eth_paper_cross_check.py --out "$OUT/script-out" > "$OUT/e2e-run.txt" 2>&1
E2E_RC=$?
echo "E2E_RC=$E2E_RC"
touch "$OUT/sampler.stop"
for i in $(seq 1 15); do kill -0 "$(cat "$OUT/sampler.pid")" 2>/dev/null || break; sleep 1; done
wait "$(cat "$OUT/sampler.pid")" 2>/dev/null
cat "$OUT/sampler.log"
echo "=== down $(date -Iseconds) ==="
bash scripts/e2e/paper_lifecycle_env.sh down > "$OUT/env-down.txt" 2>&1
DOWN_RC=$?
echo "DOWN_RC=$DOWN_RC"
cat "$OUT/env-down.txt"
exit $E2E_RC
