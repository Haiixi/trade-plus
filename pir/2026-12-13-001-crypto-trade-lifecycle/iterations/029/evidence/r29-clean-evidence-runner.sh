#!/usr/bin/env bash
# r29 clean-tree evidence runner (B self-verification). Lives outside the repository.
# Usage: clean_evidence.sh <source-commit-S>
# Runs every regression serially inside a detached worktree at S, so that
# `git rev-parse HEAD` == S and `git status --porcelain` is empty for every log.
set -u
S="${1:?source commit S required}"
WT=/tmp/r29-clean
OUT=/tmp/r29/evidence
MAIN=/root/workspace/projects/trade-pulse
PY="$MAIN/runtime/python/.venv/bin/python"
PG_CONTAINER=tradepulse-r29-py-pg-clean
PG_PORT=55440
PG_DB=tradepulse_r29_clean
mkdir -p "$OUT"
export PAPER_ENGINE_PYTHON="$PY"
cd "$WT" || exit 2

porcelain() { git status --porcelain | tr '\n' ';'; }
hdr() {  # file label cmd...
  local f="$1" label="$2"; shift 2
  {
    echo "# $label"
    echo "# started $(date +%FT%T%:z)"
    echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
    echo "# expected source commit S: $S"
    echo "# git status --porcelain (before): [$(porcelain)]"
    echo "# worktree: $(pwd) (detached; created with: git worktree add --detach $WT $S)"
    echo "# cmd: $*"
  } >> "$f"
}
ftr() {  # file exit-code
  local f="$1" rc="$2"
  { echo "# EXIT=$rc"
    echo "# git status --porcelain (after): [$(porcelain)]"
    echo "# finished $(date +%FT%T%:z)"; } >> "$f"
}
run() {  # file label cmd...
  local f="$1" label="$2"; shift 2
  hdr "$f" "$label" "$*"
  "$@" >> "$f" 2>&1
  ftr "$f" "$?"
}

JAVA_TARGETED='PositionProtectionRegistrationIntegrationTest,PositionProtectionApiIntegrationTest,ProtectionCrossLanguageContractTest,F41PlanGateConcurrencyIntegrationTest,F42AccountAllocationConcurrencyIntegrationTest,F43CancelSubmitConcurrencyIntegrationTest,DeepcoinRealExecutionIntegrationTest,DeepcoinRealExecutionContractTest,DeepcoinMigrationSmokeTest,TradeTaskApiTest,PaperApiTest,PaperOrderSemanticsApiTest,PaperAccountDeletionApiTest,AccountManagementApiTest,PositionPlanLifecycleApiTest,PaperPositionCleanupApiTest,PaperPositionDirectionApiTest'
PY_UNIT='tests/test_deepcoin_trigger_adapter.py tests/test_deepcoin_fake_server.py tests/test_protection_executor_unit.py tests/test_deepcoin_adapter.py tests/test_r29_scripts_unit.py'

# 0. local toolchain (gitignored paths) that tests locate relative to the repo root.
#    A fresh checkout has no .venv / node_modules; provide them from the main checkout.
#    `.venv` must be a real directory for the `.venv/` ignore rule to match, so its entries
#    are symlinked individually. Everything here is ignored by git: porcelain stays empty.
MV="$MAIN/runtime/python/.venv"
mkdir -p "$WT/runtime/python/.venv"
for e in bin lib lib64 pyvenv.cfg include share; do
  [ -e "$MV/$e" ] && ln -sfn "$MV/$e" "$WT/runtime/python/.venv/$e"
done
if [ -d "$MAIN/apps/web/node_modules" ]; then ln -sfn "$MAIN/apps/web/node_modules" "$WT/apps/web/node_modules"; fi
rm -rf "$WT/tradepulse-bootstrap/target"

# 1. proof of the clean tree
f="$OUT/r29-clean-00-worktree.txt"
{
  echo "# r29 clean-tree evidence: worktree proof"
  echo "# local toolchain (gitignored, provided from the main checkout; not part of the source tree):"
  echo "#   runtime/python/.venv/ is a real directory whose entries are symlinks into $MV:"
  echo "#     $(ls -la "$WT/runtime/python/.venv" | awk 'NR>3 {printf "%s->%s; ", $9, $11}')"
  echo "#   apps/web/node_modules -> $(readlink "$WT/apps/web/node_modules" 2>/dev/null)"
  echo "#   ignored by git: $(git check-ignore -q runtime/python/.venv && echo '.venv ignored') $(git check-ignore -q apps/web/node_modules && echo 'node_modules ignored')"
  echo "# started $(date +%FT%T%:z)"
  echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
  echo "# expected source commit S: $S"
  echo "# git status --porcelain: [$(porcelain)]"
  echo "# commit: $(git log -1 --format='%H %cI %s')"
  echo "# parent: $(git log -1 --format='%P')"
  echo "# git worktree list:"; git worktree list
  echo "# HEAD is ancestor check (main repo):"
  git -C "$MAIN" merge-base --is-ancestor "$S" HEAD && echo "S is reachable from main worktree HEAD" || echo "S NOT reachable from main worktree HEAD"
  echo "# python: $PY"
  (cd "$WT/runtime/python" && "$PY" -c "import tradepulse_runtime, sys; print('tradepulse_runtime from', tradepulse_runtime.__file__); print('python', sys.version.split()[0])")
  (cd "$WT/runtime/python" && "$WT/runtime/python/.venv/bin/python" -c "import tradepulse_runtime, sys; print('via worktree venv path: tradepulse_runtime from', tradepulse_runtime.__file__); print('sys.prefix', sys.prefix)")
  echo "# migrations present: $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V | tail -1) (total $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | grep -c '^V'))"
  echo "# finished $(date +%FT%T%:z)"
} >> "$f" 2>&1

# 2. Java targeted (includes the cross-language class)
run "$OUT/r29-clean-java-targeted.txt" "r29 clean tree: Java targeted regression (protection + cross-language + execution/paper/task regression list + migration smoke)" \
  mvn -o -B -pl tradepulse-bootstrap -Dtest="$JAVA_TARGETED" test

# 3. Java full
run "$OUT/r29-clean-java-full.txt" "r29 clean tree: Java full suite" \
  mvn -o -B -pl tradepulse-bootstrap test

# 4. fresh isolated PostgreSQL migrated from the clean tree (V1..V72 via psql)
f="$OUT/r29-clean-pg-migrate.txt"
{
  echo "# r29 clean tree: isolated PostgreSQL for Python suites (throwaway; migrations applied from the clean worktree)"
  echo "# started $(date +%FT%T%:z)"
  echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
  echo "# git status --porcelain (before): [$(porcelain)]"
  echo "# container: $PG_CONTAINER postgres:16-alpine 127.0.0.1:$PG_PORT db $PG_DB (test-only credentials)"
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
  docker run -d --name "$PG_CONTAINER" -e POSTGRES_PASSWORD=postgres -p 127.0.0.1:$PG_PORT:5432 postgres:16-alpine
  until docker exec "$PG_CONTAINER" pg_isready -U postgres >/dev/null 2>&1; do sleep 1; done
  docker exec "$PG_CONTAINER" psql -U postgres -c "CREATE DATABASE $PG_DB"
  for m in $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V); do
    if docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/src/main/resources/db/migration/$m" >/dev/null 2>"$OUT/.migrate-err.tmp"; then
      echo "applied $m"
    else
      echo "FAILED $m"; cat "$OUT/.migrate-err.tmp"; echo "# EXIT=1"; exit 1
    fi
  done
  echo "# tables: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from information_schema.tables where table_schema='public'")"
  echo "# v72 restrict constraints: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from pg_constraint where conname like 'fk_p_%_restrict'")"
  echo "# EXIT=0"
  echo "# finished $(date +%FT%T%:z)"
} >> "$f" 2>&1
export PG_DSN="postgresql://postgres:***@127.0.0.1:$PG_PORT/$PG_DB"

# 5. Python unit / integration / full (cwd = clean worktree runtime/python)
cd "$WT/runtime/python" || exit 2
run "$OUT/r29-clean-python-unit.txt" "r29 clean tree: Python unit (adapter, fake server, protection executor unit, r29 scripts)" \
  "$PY" -m pytest -q -p no:cacheprovider $PY_UNIT
run "$OUT/r29-clean-python-integration.txt" "r29 clean tree: Python protection integration (real isolated PostgreSQL + loopback fake exchange)" \
  "$PY" -m pytest -q -p no:cacheprovider tests/test_protection_integration.py
run "$OUT/r29-clean-python-full.txt" "r29 clean tree: Python full suite with isolated PostgreSQL (-rs prints skip reasons)" \
  "$PY" -m pytest -q -rs -p no:cacheprovider
cd "$WT" || exit 2

# 6. AC-7 script self-checks (read-only, no network)
run "$OUT/r29-clean-ac7-plan.txt" "r29 clean tree: ac7 acceptance check --plan" \
  "$PY" scripts/e2e/ac7_acceptance_check.py --plan
run "$OUT/r29-clean-ac7-preflight-unconfigured.txt" "r29 clean tree: ac7 acceptance check --preflight on an unconfigured machine (expected non-zero: required env missing; proves the check is not self-attested)" \
  env -u PG_DSN -u TRADEPULSE_DEEPCOIN_BASE_URL -u TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED -u TRADEPULSE_INTERNAL_TOKEN -u TRADEPULSE_RISK_API_BASE_URL -u TRADEPULSE_SECRETS_AES_KEY -u TRADEPULSE_ALLOW_MAINNET -u TRADEPULSE_PROTECTION_SCAN_ARMED -u TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED \
  "$PY" scripts/e2e/ac7_acceptance_check.py --preflight
run "$OUT/r29-clean-ac7-preflight-testenv.txt" "r29 clean tree: ac7 acceptance check --preflight with test-only loopback configuration (all write switches off; values are dummy test values, never printed by the script)" \
  env PG_DSN="$PG_DSN" TRADEPULSE_DEEPCOIN_BASE_URL=http://127.0.0.1:1 TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED=false TRADEPULSE_INTERNAL_TOKEN=<test-value> TRADEPULSE_RISK_API_BASE_URL=http://127.0.0.1:1 TRADEPULSE_SECRETS_AES_KEY=<test-value> \
  "$PY" scripts/e2e/ac7_acceptance_check.py --preflight
run "$OUT/r29-clean-ac7-rehearsal.txt" "r29 clean tree: ac7 acceptance check --rehearsal" \
  "$PY" scripts/e2e/ac7_acceptance_check.py --rehearsal
run "$OUT/r29-clean-ac7-verify-sample.txt" "r29 clean tree: ac7 acceptance check --verify on the bundled evidence sample" \
  "$PY" scripts/e2e/ac7_acceptance_check.py --verify scripts/e2e/ac7_acceptance_evidence_sample.json

# 7. final proof
f="$OUT/r29-clean-99-final.txt"
{
  echo "# r29 clean-tree evidence: final state"
  echo "# finished $(date +%FT%T%:z)"
  echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
  echo "# git status --porcelain: [$(porcelain)]"
  echo "# EXIT codes:"; grep -H '^# EXIT=' "$OUT"/r29-clean-*.txt
} >> "$f" 2>&1
rm -f "$OUT/.migrate-err.tmp"
echo "evidence done: $OUT"
