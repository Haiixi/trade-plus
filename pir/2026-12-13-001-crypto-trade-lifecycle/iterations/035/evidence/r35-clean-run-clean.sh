#!/usr/bin/env bash
set -u
WT=/tmp/r35-clean
MAIN=/root/workspace/projects/trade-pulse
OUT=/tmp/r35-evidence/clean
S=3db5512be40c6a989ddea9557d630c897d310729
PY="$MAIN/runtime/python/.venv/bin/python"
PG_CONTAINER=tradepulse-r35-clean-pg
PG_DB=tradepulse
PG_PASSWORD="$(openssl rand -hex 12)"
stamp() { date -Iseconds; }
porcelain() { git -C "$WT" status --porcelain 2>/dev/null | tr '\n' ';'; }
hdr() { local f="$1" label="$2" shown="$3"; : > "$f"; { echo "# $label"; echo "# started $(stamp)"; echo "# git rev-parse HEAD: $(git -C "$WT" rev-parse HEAD)"; echo "# expected source commit S: $S"; echo "# worktree: $WT"; echo "# git status --porcelain (before): [$(porcelain)]"; echo "# cmd: $shown"; } >> "$f"; }
ftr() { local f="$1" rc="$2"; { echo "# EXIT=$rc"; echo "# git status --porcelain (after): [$(porcelain)]"; echo "# finished $(stamp)"; } >> "$f"; }
run_shown() { local f="$1" label="$2" shown="$3"; shift 3; hdr "$f" "$label" "$shown"; "$@" >> "$f" 2>&1; local rc=$?; ftr "$f" "$rc"; return $rc; }

# 00 worktree proof
f="$OUT/r35-clean-00-worktree.txt"
hdr "$f" "r35 clean-tree evidence: worktree proof" "git rev-parse HEAD; git status --porcelain; git log -1; ls migration tail; python import check"
rc=0
{
  echo "# commit: $(git -C "$WT" log -1 --format='%H %cI %s')"
  echo "# parent: $(git -C "$WT" log -1 --format='%P')"
  echo "# merge-base is-ancestor S HEAD: $(git -C "$MAIN" merge-base --is-ancestor "$S" HEAD && echo yes || echo no)"
  echo "# migration tail: $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V | tail -1)"
  echo "# migration count: $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | grep -c '^V')"
  echo "# V73 present: $(test -f "$WT/tradepulse-bootstrap/src/main/resources/db/migration/V73__position_plan_reversal_pending.sql" && echo yes || echo no)"
  (cd "$WT/runtime/python" && "$PY" -c "import tradepulse_runtime,sys; print('tradepulse_runtime from', tradepulse_runtime.__file__); print('python', sys.version.split()[0])")
  echo "# apps/web node_modules -> $(readlink "$WT/apps/web/node_modules" 2>/dev/null)"
  echo "# ignored .venv: $(git -C "$WT" check-ignore -q runtime/python/.venv && echo yes || echo no)"
  echo "# ignored node_modules: $(git -C "$WT" check-ignore -q apps/web/node_modules && echo yes || echo no)"
  echo "# porcelain after toolchain links: [$(porcelain)]"
  [ -z "$(porcelain)" ] || rc=1
} >> "$f" 2>&1
ftr "$f" "$rc"

# 1 Java targeted (serial)
JAVA_TARGETED='SignalPlanPollerTest,SignalPlanPollerTradeBoundaryTest,SignalPlanPollerDeriveStopTargetTest,SignalPlanPollerQuotaConvergenceTest,SignalPlanPollerDailyCapReversalTest,PositionPlanServiceTest,PositionOrderRiskEvaluatorTest,AllocationCalculatorTest,PositionPlanLifecycleApiTest,TradeTaskApiTest,TradeTaskLegacyPlanOpeningApiTest,PositionProtectionRegistrationIntegrationTest,PositionProtectionApiIntegrationTest,ProtectionCrossLanguageContractTest,F41PlanGateConcurrencyIntegrationTest,F42AccountAllocationConcurrencyIntegrationTest,F43CancelSubmitConcurrencyIntegrationTest,DeepcoinRealExecutionIntegrationTest,DeepcoinRealExecutionContractTest,DeepcoinMigrationSmokeTest,PaperApiTest,PaperOrderSemanticsApiTest,PaperAccountDeletionApiTest,AccountManagementApiTest,PaperPositionCleanupApiTest,PaperPositionDirectionApiTest,StrategyDeletionApiTest,StrategyApiTest,AlertOutboundDisabledInTestsTest'
(cd "$WT" && run_shown "$OUT/r35-clean-java-targeted.txt" "r35 clean tree: Java targeted regression (R35 new + poller/plan/risk/task/paper/real/migration/alert)" "mvn -o -B -pl tradepulse-bootstrap -Dtest=$JAVA_TARGETED test" \
  mvn -o -B -pl tradepulse-bootstrap -Dtest="$JAVA_TARGETED" test)
TARGETED_RC=$?

# 2 Java full (serial)
(cd "$WT" && run_shown "$OUT/r35-clean-java-full.txt" "r35 clean tree: Java full suite" "mvn -o -B -pl tradepulse-bootstrap test" \
  mvn -o -B -pl tradepulse-bootstrap test)
JAVA_FULL_RC=$?

# 3 R34 targeted python tests (no DB needed? r34 tests use testcontainers PG themselves via PG_DSN or Testcontainers)
cd "$WT/runtime/python" || exit 2
run_shown "$OUT/r35-clean-r34-tests.txt" "r35 clean tree: R34 evidence exporter tests (21 passed baseline)" \
  "$PY -m pytest -q -p no:cacheprovider tests/test_r33_ac7_evidence_export.py" \
  "$PY" -m pytest -q -p no:cacheprovider tests/test_r33_ac7_evidence_export.py
R34_RC=$?

# 4 Python full suite against fresh isolated PG V1..V73
f="$OUT/r35-clean-pg-migrate.txt"
hdr "$f" "r35 clean tree: isolated PostgreSQL migrated V1..V73 (throwaway password)" "docker run postgres:16-alpine; apply all migrations; counts"
pg_rc=0
{
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
  if docker run -d --name "$PG_CONTAINER" -e POSTGRES_PASSWORD="$PG_PASSWORD" -p 127.0.0.1::5432 postgres:16-alpine >/dev/null; then
    PG_PORT="$(docker port "$PG_CONTAINER" 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)$/\1/')"
    echo "# host port: $PG_PORT"
    for i in $(seq 1 60); do docker exec "$PG_CONTAINER" pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done
    docker exec "$PG_CONTAINER" psql -U postgres -c "CREATE DATABASE $PG_DB"
    applied=0
    total_migs=$(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | grep -c '^V')
    for m in $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V); do
      if docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/src/main/resources/db/migration/$m" >/dev/null 2>/tmp/r35-mig-err.tmp; then
        echo "applied $m"; applied=$((applied + 1))
      else
        echo "FAILED $m"; cat /tmp/r35-mig-err.tmp; pg_rc=1; break
      fi
    done
    echo "# migrations applied: $applied of $total_migs"
    echo "# tables: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from information_schema.tables where table_schema='public'")"
    echo "# v73 column: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select column_name||':'||data_type||':'||is_nullable||':'||column_default from information_schema.columns where table_name='position_plans' and column_name='reversal_pending_confirmation'")"
  else
    pg_rc=1
  fi
  echo "PG_PORT=$PG_PORT"
} >> "$f" 2>&1
ftr "$f" "$pg_rc"
PG_PORT="$(grep '^# host port: ' "$f" | sed 's/^# host port: //')"
export PG_DSN="postgresql://postgres:$PG_PASSWORD@127.0.0.1:$PG_PORT/$PG_DB"
run_shown "$OUT/r35-clean-python-full.txt" "r35 clean tree: Python full suite with isolated PG (-rs)" \
  "env PG_DSN=postgresql://postgres:<redacted>@127.0.0.1:$PG_PORT/$PG_DB $PY -m pytest -q -rs -p no:cacheprovider" \
  "$PY" -m pytest -q -rs -p no:cacheprovider
PY_FULL_RC=$?
# cleanup PG
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1

# 5 web tests + tsc
cd "$WT/apps/web" || exit 2
run_shown "$OUT/r35-clean-web-tests.txt" "r35 clean tree: web node --experimental-strip-types --test tests/*.test.ts" \
  "node --experimental-strip-types --test tests/*.test.ts" \
  node --experimental-strip-types --test tests/*.test.ts
WEB_TEST_RC=$?
run_shown "$OUT/r35-clean-web-tsc.txt" "r35 clean tree: tsc -b" \
  "./node_modules/.bin/tsc -b" \
  ./node_modules/.bin/tsc -b
WEB_TSC_RC=$?

echo "SUMMARY targeted=$TARGETED_RC java_full=$JAVA_FULL_RC r34=$R34_RC py_full=$PY_FULL_RC web_test=$WEB_TEST_RC tsc=$WEB_TSC_RC"
