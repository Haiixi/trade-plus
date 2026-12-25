#!/usr/bin/env bash
set -u
WT=/tmp/r35-clean
MAIN=/root/workspace/projects/trade-pulse
OUT=/tmp/r35-evidence/clean-final
S=31616888c656fac0b4fedf55336762441eb3c442
PY="$MAIN/runtime/python/.venv/bin/python"
PG_CONTAINER=tradepulse-r35-final-pg
PG_DB=tradepulse
PG_PASSWORD="$(openssl rand -hex 12)"
stamp() { date -Iseconds; }
porcelain() { git -C "$WT" status --porcelain 2>/dev/null | tr '\n' ';'; }
hdr() { local f="$1" label="$2" shown="$3"; : > "$f"; { echo "# $label"; echo "# started $(stamp)"; echo "# git rev-parse HEAD: $(git -C "$WT" rev-parse HEAD)"; echo "# expected source commit S: $S"; echo "# worktree: $WT"; echo "# git status --porcelain (before): [$(porcelain)]"; echo "# cmd: $shown"; } >> "$f"; }
ftr() { local f="$1" rc="$2"; { echo "# EXIT=$rc"; echo "# git status --porcelain (after): [$(porcelain)]"; echo "# finished $(stamp)"; } >> "$f"; }
run_shown() { local f="$1" label="$2" shown="$3"; shift 3; hdr "$f" "$label" "$shown"; "$@" >> "$f" 2>&1; local rc=$?; ftr "$f" "$rc"; return $rc; }

f="$OUT/r35-final-00-worktree.txt"
hdr "$f" "r35 final clean-tree evidence: worktree proof at S=a6c384b" "git rev-parse HEAD; git status --porcelain; git log -1; migration tail"
rc=0
{
  echo "# commit: $(git -C "$WT" log -1 --format='%H %cI %s')"
  echo "# parent: $(git -C "$WT" log -1 --format='%P')"
  echo "# merge-base is-ancestor S HEAD: $(git -C "$MAIN" merge-base --is-ancestor "$S" HEAD && echo yes || echo no)"
  echo "# migration tail: $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V | tail -1)"
  echo "# migration count: $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | grep -c '^V')"
  echo "# V73 present: $(test -f "$WT/tradepulse-bootstrap/src/main/resources/db/migration/V73__position_plan_reversal_pending.sql" && echo yes || echo no)"
  echo "# porcelain after toolchain links: [$(porcelain)]"
  [ -z "$(porcelain)" ] || rc=1
} >> "$f" 2>&1
ftr "$f" "$rc"
cd "$WT" || exit 2
git checkout --detach "$S" >/dev/null 2>&1

JAVA_TARGETED='SignalPlanPollerTest,SignalPlanPollerTradeBoundaryTest,SignalPlanPollerDeriveStopTargetTest,SignalPlanPollerQuotaConvergenceTest,SignalPlanPollerDailyCapReversalTest,PositionPlanServiceTest,PositionOrderRiskEvaluatorTest,AllocationCalculatorTest,PositionPlanLifecycleApiTest,TradeTaskApiTest,TradeTaskLegacyPlanOpeningApiTest,PositionProtectionRegistrationIntegrationTest,PositionProtectionApiIntegrationTest,ProtectionCrossLanguageContractTest,F41PlanGateConcurrencyIntegrationTest,F42AccountAllocationConcurrencyIntegrationTest,F43CancelSubmitConcurrencyIntegrationTest,DeepcoinRealExecutionIntegrationTest,DeepcoinRealExecutionContractTest,DeepcoinMigrationSmokeTest,PaperApiTest,PaperOrderSemanticsApiTest,PaperAccountDeletionApiTest,AccountManagementApiTest,PaperPositionCleanupApiTest,PaperPositionDirectionApiTest,StrategyDeletionApiTest,StrategyApiTest,AlertOutboundDisabledInTestsTest'
run_shown "$OUT/r35-final-java-targeted.txt" "r35 final clean tree: Java targeted regression" "mvn -o -B -pl tradepulse-bootstrap -Dtest=$JAVA_TARGETED test" \
  mvn -o -B -pl tradepulse-bootstrap -Dtest="$JAVA_TARGETED" test
TARGETED_RC=$?
run_shown "$OUT/r35-final-java-full.txt" "r35 final clean tree: Java full suite" "mvn -o -B -pl tradepulse-bootstrap test" \
  mvn -o -B -pl tradepulse-bootstrap test
JAVA_FULL_RC=$?

# fresh isolated PG V1..V73
f="$OUT/r35-final-pg-migrate.txt"
hdr "$f" "r35 final clean tree: isolated PostgreSQL migrated V1..V73" "docker run postgres:16-alpine; apply migrations; counts"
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
      if docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/src/main/resources/db/migration/$m" >/dev/null 2>/tmp/r35f-mig-err.tmp; then
        echo "applied $m"; applied=$((applied + 1))
      else
        echo "FAILED $m"; cat /tmp/r35f-mig-err.tmp; pg_rc=1; break
      fi
    done
    echo "# migrations applied: $applied of $total_migs"
    echo "# tables: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from information_schema.tables where table_schema='public'")"
    echo "# v73 column: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select column_name||':'||data_type||':'||is_nullable||':'||column_default from information_schema.columns where table_name='position_plans' and column_name='reversal_pending_confirmation'")"
  else
    pg_rc=1
  fi
} >> "$f" 2>&1
ftr "$f" "$pg_rc"
PG_PORT="$(grep '^# host port: ' "$f" | sed 's/^# host port: //')"
export PG_DSN="postgresql://postgres:$PG_PASSWORD@127.0.0.1:$PG_PORT/$PG_DB"

cd "$WT/runtime/python" || exit 2
run_shown "$OUT/r35-final-r34-tests-pg.txt" "r35 final clean tree: R34 evidence exporter tests with isolated PG V1..V73" \
  "env PG_DSN=postgresql://postgres:<redacted>@127.0.0.1:$PG_PORT/$PG_DB $PY -m pytest -q -rs -p no:cacheprovider tests/test_r33_ac7_evidence_export.py" \
  "$PY" -m pytest -q -rs -p no:cacheprovider tests/test_r33_ac7_evidence_export.py
R34_RC=$?
run_shown "$OUT/r35-final-python-full.txt" "r35 final clean tree: Python full suite with isolated PG (-rs)" \
  "env PG_DSN=postgresql://postgres:<redacted>@127.0.0.1:$PG_PORT/$PG_DB $PY -m pytest -q -rs -p no:cacheprovider" \
  "$PY" -m pytest -q -rs -p no:cacheprovider
PY_FULL_RC=$?
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1

cd "$WT/apps/web" || exit 2
run_shown "$OUT/r35-final-web-tests.txt" "r35 final clean tree: web node tests" "node --experimental-strip-types --test tests/*.test.ts" \
  node --experimental-strip-types --test tests/*.test.ts
WEB_TEST_RC=$?
run_shown "$OUT/r35-final-web-tsc.txt" "r35 final clean tree: tsc -b" "./node_modules/.bin/tsc -b" \
  ./node_modules/.bin/tsc -b
WEB_TSC_RC=$?

echo "SUMMARY targeted=$TARGETED_RC java_full=$JAVA_FULL_RC r34=$R34_RC py_full=$PY_FULL_RC web_test=$WEB_TEST_RC tsc=$WEB_TSC_RC"
