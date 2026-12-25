#!/usr/bin/env bash
# r31 clean-tree evidence runner (B self-verification). Lives with the r31 evidence scripts.
# Usage: r31-clean-evidence-runner.sh <source-commit-S>
#
# Runs every regression serially inside a detached worktree at S, so that `git rev-parse HEAD` == S
# and `git status --porcelain` is empty for every log (before and after; gitignored toolchain links are
# not dirty). F-91: EVERY log (00-worktree, test/script logs, executor-role, connections-observed,
# 98-final, 99-zero-external-network) carries the same fields: started, actual HEAD, expected S,
# worktree, porcelain before, full cmd (redactions stated), EXIT, porcelain after, finished.
# The role script is applied inside the main sequence to the database named `tradepulse`, so no
# post-hoc role rerun exists. 98-final is written before the zero-external-network scan; the scan is
# generated LAST and covers every r31-clean-*.txt except itself (including 98-final, connections and
# the role log), and says so explicitly. F-72: no outbound attempt is allowed or observed.
#
# Environment:
#   R31_OUT     output directory (default: the directory containing this script, i.e. the evidence dir)
#   R31_MAIN    main checkout (default: /root/workspace/projects/trade-pulse)
#   R31_CLEAN_WT detached worktree path for S (default: /tmp/r31-clean)
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN="${R31_MAIN:-/root/workspace/projects/trade-pulse}"
WT="${R31_CLEAN_WT:-/tmp/r31-clean}"
OUT="${R31_OUT:-$SCRIPT_DIR}"
PY="$MAIN/runtime/python/.venv/bin/python"
SAMPLER_PY="$SCRIPT_DIR/r31-conn-sampler.py"
PG_CONTAINER=tradepulse-r31-clean-pg
PG_DB=tradepulse
PG_PORT=""
PG_PASSWORD="$(openssl rand -hex 12)"   # throwaway password of a local container; never written to any log

[ $# -ge 1 ] || { echo "usage: $0 <source-commit-S>" >&2; exit 2; }
S_RAW="$1"
S="$(git -C "$MAIN" rev-parse --verify "${S_RAW}^{commit}" 2>/dev/null)" || { echo "cannot resolve source commit S: $S_RAW" >&2; exit 2; }
mkdir -p "$OUT"
[ -x "$PY" ] || { echo "python interpreter not found: $PY" >&2; exit 2; }
[ -f "$SAMPLER_PY" ] || { echo "connection sampler not found: $SAMPLER_PY" >&2; exit 2; }
export PAPER_ENGINE_PYTHON="$PY"

# Test lists (same as round 30; any later change is made before the run and reported).
JAVA_TARGETED='PositionProtectionRegistrationIntegrationTest,PositionProtectionApiIntegrationTest,ProtectionCrossLanguageContractTest,F41PlanGateConcurrencyIntegrationTest,F42AccountAllocationConcurrencyIntegrationTest,F43CancelSubmitConcurrencyIntegrationTest,DeepcoinRealExecutionIntegrationTest,DeepcoinRealExecutionContractTest,DeepcoinMigrationSmokeTest,TradeTaskApiTest,PaperApiTest,PaperOrderSemanticsApiTest,PaperAccountDeletionApiTest,AccountManagementApiTest,PositionPlanLifecycleApiTest,PaperPositionCleanupApiTest,PaperPositionDirectionApiTest,PositionProtectionCancelLatchConcurrencyIntegrationTest,StrategyDeletionApiTest,StrategyApiTest,AlertOutboundDisabledInTestsTest,AlertChannelConfigEncryptionApiTest,AlertChannelCryptoTest,AlertChannelKindApiTest,AlertChannelKindsTest,AlertConfigServiceKindTest,AlertDispatcherUnsupportedKindTest,AlertEventFilterApiTest,AlertTextsTest,ChartSnapshotServiceTest,FeishuAppClientTest,OrderAlertPollerTest,RateAndFeishuTest'
PY_UNIT='tests/test_deepcoin_trigger_adapter.py tests/test_deepcoin_fake_server.py tests/test_protection_executor_unit.py tests/test_admission_api.py tests/test_deepcoin_adapter.py tests/test_r29_scripts_unit.py'

stamp() { date +%FT%T%:z; }
porcelain() { git -C "$WT" status --porcelain 2>/dev/null | tr '\n' ';'; }
head_actual() { git -C "$WT" rev-parse HEAD 2>/dev/null || echo '?'; }

hdr() {  # file label displayed-command
  local f="$1" label="$2" shown="$3"
  : > "$f"
  {
    echo "# $label"
    echo "# started $(stamp)"
    echo "# git rev-parse HEAD: $(head_actual)"
    echo "# expected source commit S: $S"
    echo "# worktree: $WT (detached; created with: git worktree add --detach $WT $S)"
    echo "# git status --porcelain (before): [$(porcelain)]"
    echo "# cmd: $shown"
  } >> "$f"
}
ftr() {  # file exit-code
  local f="$1" rc="$2"
  {
    echo "# EXIT=$rc"
    echo "# git status --porcelain (after): [$(porcelain)]"
    echo "# finished $(stamp)"
  } >> "$f"
}
run() {  # file label cmd...
  local f="$1" label="$2"; shift 2
  hdr "$f" "$label" "$*"
  "$@" >> "$f" 2>&1
  local rc=$?
  ftr "$f" "$rc"
}
run_shown() {  # file label displayed-command cmd...
  local f="$1" label="$2" shown="$3"; shift 3
  hdr "$f" "$label" "$shown"
  "$@" >> "$f" 2>&1
  local rc=$?
  ftr "$f" "$rc"
}
run_shown_note() {  # file label displayed-command note cmd...
  local f="$1" label="$2" shown="$3" note="$4"; shift 4
  hdr "$f" "$label" "$shown"
  echo "# note: $note" >> "$f"
  "$@" >> "$f" 2>&1
  local rc=$?
  ftr "$f" "$rc"
}

# 0. fresh worktree at S and local toolchain (gitignored paths) that tests locate relative to the repo root.
#    A fresh checkout has no .venv / node_modules; provide them from the main checkout.
#    `.venv` must be a real directory for the `.venv/` ignore rule to match, so its entries are
#    symlinked individually. Everything here is ignored by git: porcelain stays empty.
git -C "$MAIN" worktree remove --force "$WT" >/dev/null 2>&1
rm -rf "$WT"
rm -f "$OUT"/r31-clean-*.txt "$OUT"/.r31-clean-sampler.stop "$OUT"/.r31-migrate-err.tmp "$OUT"/.r31-role-assert.tmp "$OUT"/.r31-scan-files.tmp
git -C "$MAIN" worktree add --detach "$WT" "$S" >/dev/null 2>&1 || { echo "cannot create worktree at S"; exit 2; }
MV="$MAIN/runtime/python/.venv"
mkdir -p "$WT/runtime/python/.venv"
for e in bin lib lib64 pyvenv.cfg include share; do
  [ -e "$MV/$e" ] && ln -sfn "$MV/$e" "$WT/runtime/python/.venv/$e"
done
if [ -d "$MAIN/apps/web/node_modules" ]; then ln -sfn "$MAIN/apps/web/node_modules" "$WT/apps/web/node_modules"; fi
rm -rf "$WT/tradepulse-bootstrap/target"
cd "$WT" || exit 2

# 1. proof of the clean tree (uniform fields, HEAD=S, porcelain before/after empty)
f="$OUT/r31-clean-00-worktree.txt"
SHOWN_00="git rev-parse HEAD; git status --porcelain; git log -1 --format='%H %cI %s'; git log -1 --format='%P'; git worktree list; git -C $MAIN merge-base --is-ancestor $S HEAD; ls -la $WT/runtime/python/.venv; readlink $WT/apps/web/node_modules; git check-ignore -q runtime/python/.venv; git check-ignore -q apps/web/node_modules; (cd $WT/runtime/python && $PY -c \"import tradepulse_runtime, sys; print('tradepulse_runtime from', tradepulse_runtime.__file__); print('python', sys.version.split()[0])\"); (cd $WT/runtime/python && $WT/runtime/python/.venv/bin/python -c \"import tradepulse_runtime, sys; print('via worktree venv path: tradepulse_runtime from', tradepulse_runtime.__file__); print('sys.prefix', sys.prefix)\"); ls $WT/tradepulse-bootstrap/src/main/resources/db/migration/ | sort -V | tail -1; ls $WT/tradepulse-bootstrap/src/main/resources/db/migration/ | grep -c '^V'; env | cut -d= -f1 | grep -E '^(TRADEPULSE|PAPER_|PG|MAVEN_OPTS|JAVA_TOOL_OPTIONS|_JAVA_OPTIONS|JDK_JAVA_OPTIONS|SPRING_|DEEPCOIN|FEISHU|HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|http_proxy|https_proxy|all_proxy|NO_PROXY|no_proxy)' | sort | sed 's/^/#   /'; setup: git -C $MAIN worktree remove --force $WT; rm -rf $WT; rm -f $OUT/r31-clean-*.txt; git -C $MAIN worktree add --detach $WT $S; mkdir -p $WT/runtime/python/.venv; for e in bin lib lib64 pyvenv.cfg include share; do ln -sfn $MAIN/runtime/python/.venv/\$e $WT/runtime/python/.venv/\$e; done; ln -sfn $MAIN/apps/web/node_modules $WT/apps/web/node_modules (if present); rm -rf $WT/tradepulse-bootstrap/target"
hdr "$f" "r31 clean-tree evidence: worktree proof" "$SHOWN_00"
rc=0
{
  echo "# commit: $(git log -1 --format='%H %cI %s')"
  echo "# parent: $(git log -1 --format='%P')"
  echo "# git worktree list:"; git worktree list
  echo "# HEAD/ancestor check (main repo):"
  if git -C "$MAIN" merge-base --is-ancestor "$S" HEAD; then
    echo "#   S $S is reachable from main worktree HEAD ($(git -C "$MAIN" rev-parse HEAD))"
  else
    echo "#   S $S is NOT reachable from main worktree HEAD"; rc=1
  fi
  echo "# local toolchain (gitignored, provided from the main checkout; not part of the source tree):"
  echo "#   runtime/python/.venv/ is a real directory whose entries are symlinks into $MV:"
  echo "#     $(ls -la "$WT/runtime/python/.venv" | awk 'NR>3 {printf "%s->%s; ", $9, $11}')"
  echo "#   apps/web/node_modules -> $(readlink "$WT/apps/web/node_modules" 2>/dev/null)"
  echo "#   ignored by git: $(git check-ignore -q runtime/python/.venv && echo '.venv ignored') $(git check-ignore -q apps/web/node_modules && echo 'node_modules ignored')"
  echo "# python: $PY"
  (cd "$WT/runtime/python" && "$PY" -c "import tradepulse_runtime, sys; print('tradepulse_runtime from', tradepulse_runtime.__file__); print('python', sys.version.split()[0])") || rc=1
  (cd "$WT/runtime/python" && "$WT/runtime/python/.venv/bin/python" -c "import tradepulse_runtime, sys; print('via worktree venv path: tradepulse_runtime from', tradepulse_runtime.__file__); print('sys.prefix', sys.prefix)") || rc=1
  mig_dir="$WT/tradepulse-bootstrap/src/main/resources/db/migration"
  echo "# migrations present: $(ls "$mig_dir" | sort -V | tail -1) (total $(ls "$mig_dir" | grep -c '^V'))"
  echo "# environment variables that could influence the run (names only; values are never printed):"
  env | cut -d= -f1 | grep -E '^(TRADEPULSE|PAPER_|PG|MAVEN_OPTS|JAVA_TOOL_OPTIONS|_JAVA_OPTIONS|JDK_JAVA_OPTIONS|SPRING_|DEEPCOIN|FEISHU|HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|http_proxy|https_proxy|all_proxy|NO_PROXY|no_proxy)' | sort | sed 's/^/#   /' || true
  echo "#   (names only; PAPER_ENGINE_PYTHON is set by this runner to the interpreter of the main checkout; PG_DSN is exported by this runner in the PostgreSQL step and is never written to any log)"
  echo "# cross-language test resolution (ProtectionCrossLanguageContractTest): repository root is found from user.dir (this worktree); PYTHONPATH and the subprocess working directory are <repo root>/runtime/python of this worktree; only the interpreter comes from PAPER_ENGINE_PYTHON"
  echo "# porcelain entries after toolchain links (must be empty): [$(porcelain)]"
  [ -z "$(porcelain)" ] || rc=1
} >> "$f" 2>&1
ftr "$f" "$rc"

# 2. TCP connection sampler (observation only; opens no connection of its own): one sample per second
#    from here until step 9. It attributes every established / syn-sent socket to the evidence run by the
#    cwd of the owning process chain and classifies the peer address. It writes its summary when stopped.
SAMP="$OUT/r31-clean-connections-observed.txt"
STOP_FILE="$OUT/.r31-clean-sampler.stop"
rm -f "$STOP_FILE" "$SAMP"
R31_SAMPLER_LABEL="r31 clean tree" R31_EXPECTED_S="$S" "$PY" "$SAMPLER_PY" "$WT" "$SAMP" "$STOP_FILE" 1 &
SAMPLER=$!
SAMPLER_STOPPED=0
stop_sampler() {
  [ -n "${SAMPLER:-}" ] || return 0
  [ "${SAMPLER_STOPPED:-0}" -eq 1 ] && return 0
  touch "$STOP_FILE" 2>/dev/null || true
  for i in $(seq 1 15); do kill -0 "$SAMPLER" 2>/dev/null || break; sleep 1; done
  rm -f "$STOP_FILE" 2>/dev/null || true
}
cleanup() {
  stop_sampler
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1 || true
  cd "$MAIN" 2>/dev/null || true
  git -C "$MAIN" worktree remove --force "$WT" >/dev/null 2>&1 || true
  rm -rf "$WT" 2>/dev/null || true
  git -C "$MAIN" worktree prune >/dev/null 2>&1 || true
}
trap cleanup EXIT

# 3. Java targeted (includes the cross-language class)
run "$OUT/r31-clean-java-targeted.txt" "r31 clean tree: Java targeted regression (protection + cross-language + alert outbound + execution/paper/task/strategy regression list + migration smoke)" \
  mvn -o -B -pl tradepulse-bootstrap -Dtest="$JAVA_TARGETED" test

# 4. Java full
run "$OUT/r31-clean-java-full.txt" "r31 clean tree: Java full suite" \
  mvn -o -B -pl tradepulse-bootstrap test

# 5. fresh isolated PostgreSQL migrated from the clean tree (V1..V72 via psql), database name `tradepulse`
#    so the unmodified role script (step 6) succeeds in this same sequence.
f="$OUT/r31-clean-pg-migrate.txt"
PG_CMD_SHOWN="docker rm -f $PG_CONTAINER; docker run -d --name $PG_CONTAINER -e POSTGRES_PASSWORD=<redacted throwaway test-only password> -p 127.0.0.1::5432 postgres:16-alpine; PG_PORT=\$(docker port $PG_CONTAINER 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)\$/\1/'); for i in \$(seq 1 60); do docker exec $PG_CONTAINER pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done; docker exec $PG_CONTAINER psql -U postgres -c \"CREATE DATABASE $PG_DB\"; ls tradepulse-bootstrap/src/main/resources/db/migration/ | grep -c '^V'; for m in \$(ls tradepulse-bootstrap/src/main/resources/db/migration/ | sort -V); do docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -q -f - < tradepulse-bootstrap/src/main/resources/db/migration/\$m; done; docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc \"select count(*) from information_schema.tables where table_schema='public'\"; docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc \"select count(*) from pg_constraint where conname like 'fk_p_%_restrict'\"; rm -f $OUT/.r31-migrate-err.tmp"
hdr "$f" "r31 clean tree: isolated PostgreSQL for Python suites (throwaway; database named $PG_DB; migrations applied from the clean worktree; password is a random throwaway value and is never printed)" "$PG_CMD_SHOWN"
pg_rc=0
{
  echo "# container: $PG_CONTAINER postgres:16-alpine, published on 127.0.0.1 with a host port assigned by Docker at start (printed below), db $PG_DB (test-only credentials; password redacted here)"
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
  if ! docker run -d --name "$PG_CONTAINER" -e POSTGRES_PASSWORD="$PG_PASSWORD" -p 127.0.0.1::5432 postgres:16-alpine >/dev/null; then
    echo "# docker run failed; the run stops after this log gets its EXIT/footer"
    pg_rc=1
  else
    PG_PORT="$(docker port "$PG_CONTAINER" 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)$/\1/')"
    echo "# host port assigned by Docker: ${PG_PORT:-<unset>} (bound on 127.0.0.1)"
    if [ -z "$PG_PORT" ]; then
      echo "# cannot determine the published host port"; pg_rc=1
    fi
    if [ "$pg_rc" -eq 0 ]; then
      pg_ready=0
      for i in $(seq 1 60); do
        if docker exec "$PG_CONTAINER" pg_isready -U postgres >/dev/null 2>&1; then pg_ready=1; break; fi
        sleep 1
      done
      if [ "$pg_ready" -ne 1 ]; then
        echo "# postgresql not ready after 60 s"; pg_rc=1
      fi
    fi
    if [ "$pg_rc" -eq 0 ]; then
      echo "# docker exec $PG_CONTAINER psql -U postgres -c \"CREATE DATABASE $PG_DB\""
      if ! docker exec "$PG_CONTAINER" psql -U postgres -c "CREATE DATABASE $PG_DB"; then
        echo "# CREATE DATABASE $PG_DB failed"; pg_rc=1
      fi
    fi
    if [ "$pg_rc" -eq 0 ]; then
      applied=0
      total_migs=$(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | grep -c '^V')
      for m in $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V); do
        if docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/src/main/resources/db/migration/$m" >/dev/null 2>"$OUT/.r31-migrate-err.tmp"; then
          echo "applied $m"
          applied=$((applied + 1))
        else
          echo "FAILED $m"; cat "$OUT/.r31-migrate-err.tmp"; pg_rc=1; break
        fi
      done
      if [ "$pg_rc" -eq 0 ]; then
        echo "# migrations applied: $applied of $total_migs"
        echo "# tables: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from information_schema.tables where table_schema='public'")"
        echo "# v72 restrict constraints: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from pg_constraint where conname like 'fk_p_%_restrict'")"
      fi
    fi
  fi
  rm -f "$OUT/.r31-migrate-err.tmp"
} >> "$f" 2>&1
if [ "$pg_rc" -ne 0 ]; then
  echo "# cleanup after step failure: docker rm -f $PG_CONTAINER" >> "$f" 2>&1
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
fi
ftr "$f" "$pg_rc"
if [ "$pg_rc" -ne 0 ]; then
  echo "postgres migration step failed (EXIT=$pg_rc); stopping the runner" >&2
  exit 1
fi
export PG_DSN="postgresql://postgres:$PG_PASSWORD@127.0.0.1:$PG_PORT/$PG_DB"

# 6. executor role script applied in the main sequence to database `tradepulse`, then privilege assertions
#    (R31-4/F-91: no separate post-hoc executor-role-2 step; this log is scanned by step 11)
f="$OUT/r31-clean-executor-role.txt"
ROLE_SCRIPT_REL="tradepulse-bootstrap/scripts/create_runtime_executor_role.sql"
ROLE_EXPECTED=$(cat <<'EOF'
position_protections insert=false select=true update=true delete=false
protection_legs insert=true select=true update=true delete=false
protection_actions insert=true select=true update=true delete=false
protection_events insert=true select=true update=false delete=false
role login=true superuser=false
db connect=true
schema usage=true
normal_path positions select=true insert=true update=true delete=true
normal_path orders select=true insert=true update=true delete=false
strategy_allocations select=true update=false
EOF
)
ROLE_ASSERT_SQL=$(cat <<'SQL'
select 'position_protections insert=' || has_table_privilege('runtime_executor','position_protections','INSERT')
    || ' select=' || has_table_privilege('runtime_executor','position_protections','SELECT')
    || ' update=' || has_table_privilege('runtime_executor','position_protections','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','position_protections','DELETE');
select 'protection_legs insert=' || has_table_privilege('runtime_executor','protection_legs','INSERT')
    || ' select=' || has_table_privilege('runtime_executor','protection_legs','SELECT')
    || ' update=' || has_table_privilege('runtime_executor','protection_legs','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','protection_legs','DELETE');
select 'protection_actions insert=' || has_table_privilege('runtime_executor','protection_actions','INSERT')
    || ' select=' || has_table_privilege('runtime_executor','protection_actions','SELECT')
    || ' update=' || has_table_privilege('runtime_executor','protection_actions','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','protection_actions','DELETE');
select 'protection_events insert=' || has_table_privilege('runtime_executor','protection_events','INSERT')
    || ' select=' || has_table_privilege('runtime_executor','protection_events','SELECT')
    || ' update=' || has_table_privilege('runtime_executor','protection_events','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','protection_events','DELETE');
select 'role login=' || rolcanlogin || ' superuser=' || rolsuper from pg_roles where rolname='runtime_executor';
select 'db connect=' || has_database_privilege('runtime_executor','tradepulse','CONNECT');
select 'schema usage=' || has_schema_privilege('runtime_executor','public','USAGE');
select 'normal_path positions select=' || has_table_privilege('runtime_executor','positions','SELECT')
    || ' insert=' || has_table_privilege('runtime_executor','positions','INSERT')
    || ' update=' || has_table_privilege('runtime_executor','positions','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','positions','DELETE');
select 'normal_path orders select=' || has_table_privilege('runtime_executor','orders','SELECT')
    || ' insert=' || has_table_privilege('runtime_executor','orders','INSERT')
    || ' update=' || has_table_privilege('runtime_executor','orders','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','orders','DELETE');
select 'strategy_allocations select=' || has_table_privilege('runtime_executor','strategy_allocations','SELECT')
    || ' update=' || has_table_privilege('runtime_executor','strategy_allocations','UPDATE');
SQL
)
ROLE_CMD="sha256sum $WT/$ROLE_SCRIPT_REL; docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -f - < $WT/$ROLE_SCRIPT_REL ; docker exec $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -Atc \"<privilege assertion SQL; exact SQL printed in this log>\" > $OUT/.r31-role-assert.tmp; cat $OUT/.r31-role-assert.tmp; grep -qxF <each expected assertion line printed in this log> $OUT/.r31-role-assert.tmp; rm -f $OUT/.r31-role-assert.tmp"
hdr "$f" "r31 clean tree: runtime executor role script applied with psql to database $PG_DB, then privilege assertions (R31-4/F-91: in the main sequence; no post-hoc rerun)" "$ROLE_CMD"
role_rc=0
{
  echo "# script sha256: $(sha256sum "$WT/$ROLE_SCRIPT_REL" | cut -d' ' -f1)"
  echo "# applying unmodified role script of S: docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -f - < $WT/$ROLE_SCRIPT_REL"
  docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -f - < "$WT/$ROLE_SCRIPT_REL" || role_rc=$?
  echo "# privilege assertion SQL (executed with: docker exec $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -Atc \"<exact SQL lines below>\"):"
  printf '%s\n' "$ROLE_ASSERT_SQL" | sed 's/^/#   /'
  if [ "$role_rc" -eq 0 ]; then
    docker exec "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -Atc "$ROLE_ASSERT_SQL" > "$OUT/.r31-role-assert.tmp" 2>&1 || role_rc=$?
    cat "$OUT/.r31-role-assert.tmp"
  fi
  echo "# expected assertion lines (each must appear verbatim; checked with grep -qxF against the assertion output):"
  printf '%s\n' "$ROLE_EXPECTED" | sed 's/^/#   /'
  if [ "$role_rc" -eq 0 ]; then
    while IFS= read -r expected; do
      [ -z "$expected" ] && continue
      if ! grep -qxF -- "$expected" "$OUT/.r31-role-assert.tmp"; then
        echo "# ASSERTION MISSING: $expected"
        role_rc=2
      fi
    done <<< "$ROLE_EXPECTED"
    if [ "$role_rc" -eq 0 ]; then
      echo "# privilege assertions: ALL EXPECTED LINES PRESENT"
    else
      echo "# privilege assertions: FAILED"
    fi
  fi
} >> "$f" 2>&1
rm -f "$OUT/.r31-role-assert.tmp"
ftr "$f" "$role_rc"

# 7. Python unit / integration / full (cwd = clean worktree runtime/python; PG_DSN is exported above and
#    read by the tests, it is never part of any command line and is redacted in every header)
cd "$WT/runtime/python" || exit 2
ENV_DSN_SHOWN="env PG_DSN=postgresql://postgres:<redacted throwaway DB password>@127.0.0.1:$PG_PORT/$PG_DB"
run_shown "$OUT/r31-clean-python-unit.txt" "r31 clean tree: Python unit (adapter, fake server, protection executor unit, admission api, scripts unit); cwd=$WT/runtime/python" \
  "$ENV_DSN_SHOWN $PY -m pytest -q -p no:cacheprovider $PY_UNIT (cwd $WT/runtime/python)" \
  "$PY" -m pytest -q -p no:cacheprovider $PY_UNIT
run_shown "$OUT/r31-clean-python-integration.txt" "r31 clean tree: Python protection integration (real isolated PostgreSQL + loopback fake exchange); cwd=$WT/runtime/python" \
  "$ENV_DSN_SHOWN $PY -m pytest -q -p no:cacheprovider tests/test_protection_integration.py (cwd $WT/runtime/python)" \
  "$PY" -m pytest -q -p no:cacheprovider tests/test_protection_integration.py
run_shown "$OUT/r31-clean-python-full.txt" "r31 clean tree: Python full suite with isolated PostgreSQL (-rs prints skip reasons); cwd=$WT/runtime/python" \
  "$ENV_DSN_SHOWN $PY -m pytest -q -rs -p no:cacheprovider (cwd $WT/runtime/python)" \
  "$PY" -m pytest -q -rs -p no:cacheprovider
cd "$WT" || exit 2

# 8. AC-7 script self-checks (read-only, no network). Values in the test-environment command are dummy test
#    values; the runner shows them as <test-value> in the header on purpose (the script itself never prints
#    variable values). The PG_DSN password is redacted in the header.
UNSET_ENV="env -u PG_DSN -u TRADEPULSE_DEEPCOIN_BASE_URL -u TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED -u TRADEPULSE_INTERNAL_TOKEN -u TRADEPULSE_RISK_API_BASE_URL -u TRADEPULSE_SECRETS_AES_KEY -u TRADEPULSE_ALLOW_MAINNET -u TRADEPULSE_PROTECTION_SCAN_ARMED -u TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED -u TRADEPULSE_LIVE_TRADING"
run "$OUT/r31-clean-ac7-plan.txt" "r31 clean tree: ac7 acceptance check --plan" \
  "$PY" scripts/e2e/ac7_acceptance_check.py --plan
run_shown "$OUT/r31-clean-ac7-preflight-unconfigured.txt" "r31 clean tree: ac7 acceptance check --preflight on an unconfigured machine (expected non-zero: required env missing; proves the check is not self-attested)" \
  "$UNSET_ENV $PY scripts/e2e/ac7_acceptance_check.py --preflight" \
  env -u PG_DSN -u TRADEPULSE_DEEPCOIN_BASE_URL -u TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED -u TRADEPULSE_INTERNAL_TOKEN -u TRADEPULSE_RISK_API_BASE_URL -u TRADEPULSE_SECRETS_AES_KEY -u TRADEPULSE_ALLOW_MAINNET -u TRADEPULSE_PROTECTION_SCAN_ARMED -u TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED -u TRADEPULSE_LIVE_TRADING \
  "$PY" scripts/e2e/ac7_acceptance_check.py --preflight
run_shown_note "$OUT/r31-clean-ac7-preflight-testenv.txt" "r31 clean tree: ac7 acceptance check --preflight with test-only loopback configuration (all write switches off; token and key are dummy test values shown as <test-value>, PG_DSN password redacted)" \
  "env PG_DSN=postgresql://postgres:<redacted>@127.0.0.1:$PG_PORT/$PG_DB TRADEPULSE_DEEPCOIN_BASE_URL=http://127.0.0.1:1 TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED=false TRADEPULSE_ALLOW_MAINNET=false TRADEPULSE_LIVE_TRADING=false TRADEPULSE_INTERNAL_TOKEN=<test-value> TRADEPULSE_RISK_API_BASE_URL=http://127.0.0.1:1 TRADEPULSE_SECRETS_AES_KEY=<test-value> $PY scripts/e2e/ac7_acceptance_check.py --preflight" \
  "the command header is the real command with redactions made by the runner: the PG_DSN password (random throwaway container password) and the two dummy test values of TRADEPULSE_INTERNAL_TOKEN / TRADEPULSE_SECRETS_AES_KEY. The dummy values are fixed placeholder strings defined in this runner script (not credentials of any system). The script output itself never prints variable values." \
  env PG_DSN="$PG_DSN" TRADEPULSE_DEEPCOIN_BASE_URL=http://127.0.0.1:1 TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED=false TRADEPULSE_ALLOW_MAINNET=false TRADEPULSE_LIVE_TRADING=false TRADEPULSE_INTERNAL_TOKEN=r31-dummy-internal-token TRADEPULSE_RISK_API_BASE_URL=http://127.0.0.1:1 TRADEPULSE_SECRETS_AES_KEY=r31-dummy-aes-key \
  "$PY" scripts/e2e/ac7_acceptance_check.py --preflight
run "$OUT/r31-clean-ac7-rehearsal.txt" "r31 clean tree: ac7 acceptance check --rehearsal" \
  "$PY" scripts/e2e/ac7_acceptance_check.py --rehearsal
run "$OUT/r31-clean-ac7-verify-sample.txt" "r31 clean tree: ac7 acceptance check --verify on the bundled evidence sample" \
  "$PY" scripts/e2e/ac7_acceptance_check.py --verify scripts/e2e/ac7_acceptance_evidence_sample.json

# 9. stop the connection sampler of step 2 (it writes r31-clean-connections-observed.txt with its own
#    uniform header/footer fields and the sampler RESULT line)
touch "$STOP_FILE"
wait "$SAMPLER" 2>/dev/null
SAMPLER_RC=$?
SAMPLER_STOPPED=1
rm -f "$STOP_FILE"

# remove the throwaway PostgreSQL container now; recorded in 98-final
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
DOCKER_CLEAN_RC=$?

# 10. final state log, written BEFORE the zero-external-network scan so that it is covered by the scan
f="$OUT/r31-clean-98-final.txt"
SHOWN_98="git rev-parse HEAD; git status --porcelain; git log -1 --format='%H %cI %s'; git log -1 --format='%P'; docker rm -f $PG_CONTAINER; for each r31-clean-*.txt except r31-clean-98-final.txt and r31-clean-99-zero-external-network.txt: grep -H '^# EXIT=' <file>; ls $OUT/r31-clean-*.txt"
hdr "$f" "r31 clean-tree evidence: final state (written BEFORE the zero-external-network scan and included in it)" "$SHOWN_98"
{
  echo "# commit: $(git log -1 --format='%H %cI %s')"
  echo "# parent: $(git log -1 --format='%P')"
  echo "# connection sampler process exit code: $SAMPLER_RC"
  echo "# cleanup: docker rm -f $PG_CONTAINER -> exit $DOCKER_CLEAN_RC (temporary PostgreSQL container removed before this file was written)"
  echo "# EXIT codes of every log written before this file (this file and r31-clean-99-zero-external-network.txt excluded):"
  for t in "$OUT"/r31-clean-*.txt; do
    b="$(basename "$t")"
    [ "$b" = "r31-clean-98-final.txt" ] && continue
    [ "$b" = "r31-clean-99-zero-external-network.txt" ] && continue
    grep -H '^# EXIT=' "$t" | sed 's/^/#   /' || true
  done
  echo "# logs present at this point: $(for t in "$OUT"/r31-clean-*.txt; do basename "$t"; done | sort | tr '\n' ' ')"
  echo "# temporary worktree $WT will be removed immediately after the zero-external-network scan is written; no log file is generated after that scan."
} >> "$f" 2>&1
ftr "$f" 0

# 11. zero external network verification over EVERY log of this run (F-72/F-91), generated LAST.
f="$OUT/r31-clean-99-zero-external-network.txt"
SHOWN_99="for every r31-clean-*.txt in $OUT except r31-clean-99-zero-external-network.txt (so including r31-clean-98-final.txt, r31-clean-connections-observed.txt, r31-clean-executor-role.txt and every test/script log): grep -c '飞书发送失败' <file>; grep -c 'open\.feishu\.cn' <file>; grep -c -F -- '<redacted throwaway DB password>' <file> (count only; value never printed); grep -ohE 'https?://[A-Za-z0-9._-]+' <file> | sed -E 's#^https?://##' | sort -u (unexpected hosts = grep -v -E '^(127\.0\.0\.1|localhost|javadoc\.io|docs\.pytest\.org)$'); grep -n -E 'https?://(javadoc\.io|docs\.pytest\.org)' <file> (print allowed non-loopback tool self-help hit lines); check required header/footer field prefixes and HEAD=$S + empty before/after porcelain; grep -E '^# (samples|sockets owned|RESULT)' $OUT/r31-clean-connections-observed.txt; grep -q '^# RESULT: PASS' $OUT/r31-clean-connections-observed.txt; check sampler exit code == 0; grep -q '^# EXIT=0$' on required success logs including $OUT/r31-clean-executor-role.txt, $OUT/r31-clean-ac7-preflight-testenv.txt, $OUT/r31-clean-connections-observed.txt and $OUT/r31-clean-98-final.txt"
hdr "$f" "r31 clean tree: zero external network verification (F-72/F-91) over ALL logs of this run (written LAST; the only file not scanned is this file itself)" "$SHOWN_99"
bad=0
{
  echo "# scanning all r31-clean-*.txt except this scan file itself"
  scanned=0
  : > "$OUT/.r31-scan-files.tmp"
  FIELD_RES=(
    '^# started '
    '^# git rev-parse HEAD: '
    '^# expected source commit S: '
    '^# worktree: '
    '^# git status --porcelain \(before\): \['
    '^# cmd: '
    '^# EXIT='
    '^# git status --porcelain \(after\): \['
    '^# finished '
  )
  for t in "$OUT"/r31-clean-*.txt; do
    [ "$t" = "$f" ] && continue
    bit="$(basename "$t")"
    echo "$bit" >> "$OUT/.r31-scan-files.tmp"
    scanned=$((scanned + 1))
    fs=$(grep -c '飞书发送失败' "$t" || true)
    fh=$(grep -c 'open\.feishu\.cn' "$t" || true)
    pw=$(grep -c -F -- "$PG_PASSWORD" "$t" || true)
    hosts=$(grep -ohE 'https?://[A-Za-z0-9._-]+' "$t" | sed -E 's#^https?://##' | sort -u | tr '\n' ' ')
    other=""
    if [ -n "${hosts// /}" ]; then
      other=$(printf '%s\n' $hosts | grep -v -E '^(127\.0\.0\.1|localhost|javadoc\.io|docs\.pytest\.org)$' | tr '\n' ' ' || true)
    fi
    missing=""
    for pat in "${FIELD_RES[@]}"; do
      grep -qE -- "$pat" "$t" || missing="$missing[$pat]"
    done
    head_line=$(grep -m1 '^# git rev-parse HEAD: ' "$t" | sed 's/^# git rev-parse HEAD: //')
    head_ok=no; [ "$head_line" = "$S" ] && head_ok=yes
    expected_s_ok=no; grep -qF -- "# expected source commit S: $S" "$t" && expected_s_ok=yes
    before_line=$(grep -m1 '^# git status --porcelain (before): ' "$t")
    after_line=$(grep -m1 '^# git status --porcelain (after): ' "$t")
    before_ok=no; [ "$before_line" = "# git status --porcelain (before): []" ] && before_ok=yes
    after_ok=no; [ "$after_line" = "# git status --porcelain (after): []" ] && after_ok=yes
    fields_ok=OK; [ -n "$missing" ] && fields_ok="MISSING$missing"
    echo "# $bit: feishu_send_failed=$fs feishu_public_host=$fh throwaway_password_lines=$pw hosts=[$hosts] unexpected_hosts=[$other] uniform_fields=$fields_ok head_matches_S=$head_ok expected_S_line=$expected_s_ok porcelain_before_empty=$before_ok porcelain_after_empty=$after_ok"
    [ "$fs" -gt 0 ] && bad=1
    [ "$fh" -gt 0 ] && bad=1
    [ "$pw" -gt 0 ] && bad=1
    [ -n "$(printf '%s' "$other" | tr -d ' ')" ] && bad=1
    [ -z "$missing" ] || bad=1
    [ "$head_ok" = yes ] || bad=1
    [ "$expected_s_ok" = yes ] || bad=1
    [ "$before_ok" = yes ] || bad=1
    [ "$after_ok" = yes ] || bad=1
    for h in $other; do
      ln=$(grep -n -m1 -F -- "$h" "$t" | cut -d: -f1)
      echo "#   UNEXPECTED host $h at line ${ln:-?}: $(sed -n "${ln:-1}p" "$t" | cut -c1-200)"
    done
    cnt=$(grep -c -E 'https?://(javadoc\.io|docs\.pytest\.org)' "$t" || true)
    if [ "$cnt" -gt 0 ]; then
      echo "#   $cnt line(s) mention an allowed non-loopback host name (tool self-help text); exact hit lines:"
      grep -n -E 'https?://(javadoc\.io|docs\.pytest\.org)' "$t" | cut -c1-300 | sed 's/^/#     /'
    fi
  done
  scan_list=$(tr '\n' ' ' < "$OUT/.r31-scan-files.tmp")
  rm -f "$OUT/.r31-scan-files.tmp"
  echo "# files scanned ($scanned): $scan_list"
  echo "# allowed non-loopback host names: javadoc.io and docs.pytest.org only (tool self-help text: the Mockito self-attach warning and the pytest warnings-summary footer); neither is requested. 127.0.0.1 and localhost are loopback."
  samp="$OUT/r31-clean-connections-observed.txt"
  echo "# connection sampler (see $(basename "$samp")): $(grep -E '^# (samples|sockets owned|RESULT)' "$samp" | tr '\n' ';')"
  if grep -q '^# RESULT: PASS' "$samp"; then
    echo "# sampler RESULT PASS: OK"
  else
    echo "# sampler RESULT PASS missing: FAIL"; bad=1
  fi
  if [ "${SAMPLER_RC:-1}" -eq 0 ]; then
    echo "# sampler process exit code: 0"
  else
    echo "# sampler process exit code: ${SAMPLER_RC:-unset} (expected 0): FAIL"; bad=1
  fi
  for req in r31-clean-00-worktree.txt r31-clean-java-targeted.txt r31-clean-java-full.txt r31-clean-pg-migrate.txt r31-clean-executor-role.txt r31-clean-python-unit.txt r31-clean-python-integration.txt r31-clean-python-full.txt r31-clean-ac7-plan.txt r31-clean-ac7-preflight-testenv.txt r31-clean-ac7-rehearsal.txt r31-clean-ac7-verify-sample.txt r31-clean-connections-observed.txt r31-clean-98-final.txt; do
    if grep -q '^# EXIT=0$' "$OUT/$req"; then
      echo "# required log $req: EXIT=0 OK"
    else
      echo "# required log $req: EXIT=0 missing/nonzero: FAIL"; bad=1
    fi
  done
  if grep -q '^# EXIT=1$' "$OUT/r31-clean-ac7-preflight-unconfigured.txt"; then
    echo "# required log r31-clean-ac7-preflight-unconfigured.txt: EXIT=1 as expected (unconfigured preflight must be non-zero) OK"
  else
    echo "# required log r31-clean-ac7-preflight-unconfigured.txt: expected EXIT=1 missing: FAIL"; bad=1
  fi
  echo "# the ONLY file of this run not scanned is this scan file itself: $(basename "$f"). It is generated LAST, after all test and script processes have ended, and contains only the scan output plus its own uniform header/footer. There is no other post-hoc added log; temporary worktree cleanup happens after this file is written and writes no log."
  echo "# RESULT: $([ $bad -eq 0 ] && echo PASS || echo FAIL) (no outbound attempt of the test processes in any log; no external TCP connection attributed to the evidence run; all logs carry uniform fields with HEAD=S and empty before/after porcelain)"
} >> "$f" 2>&1
ftr "$f" "$bad"

# cleanup after the scan log (no log files are written here): remove the temporary worktree
cd "$MAIN" || true
git -C "$MAIN" worktree remove --force "$WT" >/dev/null 2>&1 || rm -rf "$WT"
git -C "$MAIN" worktree prune >/dev/null 2>&1 || true
echo "r31 clean evidence done: $OUT (zero-external-network RESULT: $([ "$bad" -eq 0 ] && echo PASS || echo FAIL), exit $bad)"
exit "$bad"
