#!/usr/bin/env bash
# r30 clean-tree evidence runner (B self-verification). Lives outside the repository.
# Usage: r30-clean-evidence-runner.sh <source-commit-S>
# Runs every regression serially inside a detached worktree at S, so that
# `git rev-parse HEAD` == S and `git status --porcelain` is empty for every log.
# F-91: every log carries HEAD, expected S, porcelain before AND after, the full
# command, start/finish time; redactions are built into the runner and stated in the log.
# F-72: a dedicated step verifies that no log of this run contains an outbound attempt.
set -u
S="${1:?source commit S required}"
WT=/tmp/r30-clean
OUT=/tmp/r30/evidence
MAIN=/root/workspace/projects/trade-pulse
PY="$MAIN/runtime/python/.venv/bin/python"
PG_CONTAINER=tradepulse-r30-py-pg-clean
PG_PORT=55450
PG_DB=tradepulse_r30_clean
PG_PASSWORD="$(openssl rand -hex 12)"   # throwaway password of a local container; never written to any log
mkdir -p "$OUT"
export PAPER_ENGINE_PYTHON="$PY"
cd "$WT" || exit 2

# Test lists (final; any later change is made before the run and reported).
JAVA_TARGETED='PositionProtectionRegistrationIntegrationTest,PositionProtectionApiIntegrationTest,ProtectionCrossLanguageContractTest,F41PlanGateConcurrencyIntegrationTest,F42AccountAllocationConcurrencyIntegrationTest,F43CancelSubmitConcurrencyIntegrationTest,DeepcoinRealExecutionIntegrationTest,DeepcoinRealExecutionContractTest,DeepcoinMigrationSmokeTest,TradeTaskApiTest,PaperApiTest,PaperOrderSemanticsApiTest,PaperAccountDeletionApiTest,AccountManagementApiTest,PositionPlanLifecycleApiTest,PaperPositionCleanupApiTest,PaperPositionDirectionApiTest,PositionProtectionCancelLatchConcurrencyIntegrationTest,StrategyDeletionApiTest,StrategyApiTest,AlertOutboundDisabledInTestsTest,AlertChannelConfigEncryptionApiTest,AlertChannelCryptoTest,AlertChannelKindApiTest,AlertChannelKindsTest,AlertConfigServiceKindTest,AlertDispatcherUnsupportedKindTest,AlertEventFilterApiTest,AlertTextsTest,ChartSnapshotServiceTest,FeishuAppClientTest,OrderAlertPollerTest,RateAndFeishuTest'
PY_UNIT='tests/test_deepcoin_trigger_adapter.py tests/test_deepcoin_fake_server.py tests/test_protection_executor_unit.py tests/test_admission_api.py tests/test_deepcoin_adapter.py tests/test_r29_scripts_unit.py'

porcelain() { git status --porcelain | tr '\n' ';'; }
stamp() { date +%FT%T%:z; }
hdr() {  # file label displayed-command
  local f="$1" label="$2" shown="$3"
  {
    echo "# $label"
    echo "# started $(stamp)"
    echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
    echo "# expected source commit S: $S"
    echo "# worktree: $(pwd) (detached; created with: git worktree add --detach $WT $S)"
    echo "# git status --porcelain (before): [$(porcelain)]"
    echo "# cmd: $shown"
  } >> "$f"
}
ftr() {  # file exit-code
  local f="$1" rc="$2"
  { echo "# EXIT=$rc"
    echo "# git status --porcelain (after): [$(porcelain)]"
    echo "# finished $(stamp)"; } >> "$f"
}
run() {  # file label cmd...   (displayed command == real command)
  local f="$1" label="$2"; shift 2
  hdr "$f" "$label" "$*"
  "$@" >> "$f" 2>&1
  ftr "$f" "$?"
}
run_shown() {  # file label displayed-command cmd...
  local f="$1" label="$2" shown="$3"; shift 3
  hdr "$f" "$label" "$shown"
  "$@" >> "$f" 2>&1
  ftr "$f" "$?"
}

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
f="$OUT/r30-clean-00-worktree.txt"
{
  echo "# r30 clean-tree evidence: worktree proof"
  echo "# started $(stamp)"
  echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
  echo "# expected source commit S: $S"
  echo "# git status --porcelain: [$(porcelain)]"
  echo "# commit: $(git log -1 --format='%H %cI %s')"
  echo "# parent: $(git log -1 --format='%P')"
  echo "# git worktree list:"; git worktree list
  echo "# HEAD is ancestor check (main repo):"
  git -C "$MAIN" merge-base --is-ancestor "$S" HEAD && echo "S is reachable from main worktree HEAD" || echo "S NOT reachable from main worktree HEAD"
  echo "# local toolchain (gitignored, provided from the main checkout; not part of the source tree):"
  echo "#   runtime/python/.venv/ is a real directory whose entries are symlinks into $MV:"
  echo "#     $(ls -la "$WT/runtime/python/.venv" | awk 'NR>3 {printf "%s->%s; ", $9, $11}')"
  echo "#   apps/web/node_modules -> $(readlink "$WT/apps/web/node_modules" 2>/dev/null)"
  echo "#   ignored by git: $(git check-ignore -q runtime/python/.venv && echo '.venv ignored') $(git check-ignore -q apps/web/node_modules && echo 'node_modules ignored')"
  echo "# cmd: (this step only records state; the commands are the git/ls/check-ignore invocations whose output appears above)"
  echo "# python: $PY"
  (cd "$WT/runtime/python" && "$PY" -c "import tradepulse_runtime, sys; print('tradepulse_runtime from', tradepulse_runtime.__file__); print('python', sys.version.split()[0])")
  (cd "$WT/runtime/python" && "$WT/runtime/python/.venv/bin/python" -c "import tradepulse_runtime, sys; print('via worktree venv path: tradepulse_runtime from', tradepulse_runtime.__file__); print('sys.prefix', sys.prefix)")
  echo "# migrations present: $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V | tail -1) (total $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | grep -c '^V'))"
  echo "# environment variables that could influence the run (names only; values are never printed):"
  env | cut -d= -f1 | grep -E '^(TRADEPULSE|PAPER_|PG|MAVEN_OPTS|JAVA_TOOL_OPTIONS|_JAVA_OPTIONS|JDK_JAVA_OPTIONS|SPRING_|DEEPCOIN|FEISHU|HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|http_proxy|https_proxy|all_proxy|NO_PROXY|no_proxy)' | sort | sed 's/^/#   /' || true
  echo "#   (the list above is what the runner inherited; PAPER_ENGINE_PYTHON is set by the runner to the interpreter of the main checkout, PG_DSN is exported by the runner in step 4 after the Java suites)"
  echo "# cross-language test resolution (ProtectionCrossLanguageContractTest): repository root is found from user.dir (this worktree); PYTHONPATH and the subprocess working directory are <repo root>/runtime/python of this worktree; only the interpreter comes from PAPER_ENGINE_PYTHON"
  echo "# porcelain still empty after toolchain links: [$(porcelain)]"
  echo "# finished $(stamp)"
} >> "$f" 2>&1

# 1b. TCP connection sampler (observation only; it opens no connection of its own): one sample per second
#     from here until step 6b. It attributes every established / syn-sent socket to the evidence run by the
#     cwd of the owning process chain and classifies the peer address. It writes its summary when stopped.
SAMP="$OUT/r30-clean-connections-observed.txt"
rm -f "$OUT/.sampler.stop" "$SAMP"
"$PY" /tmp/r30/r30-conn-sampler.py "$WT" "$SAMP" "$OUT/.sampler.stop" 1 &
SAMPLER=$!
# Whatever way the runner ends (normal, failure exit or a terminating signal), ask the sampler to stop and
# give it time to write its summary.
stop_sampler() {
  touch "$OUT/.sampler.stop"
  for i in $(seq 1 10); do kill -0 "$SAMPLER" 2>/dev/null || break; sleep 1; done
  rm -f "$OUT/.sampler.stop"
}
trap stop_sampler EXIT

# 2. Java targeted (includes the cross-language class)
run "$OUT/r30-clean-java-targeted.txt" "r30 clean tree: Java targeted regression (protection + cross-language + alert outbound + execution/paper/task/strategy regression list + migration smoke)" \
  mvn -o -B -pl tradepulse-bootstrap -Dtest="$JAVA_TARGETED" test

# 3. Java full
run "$OUT/r30-clean-java-full.txt" "r30 clean tree: Java full suite" \
  mvn -o -B -pl tradepulse-bootstrap test

# 4. fresh isolated PostgreSQL migrated from the clean tree (V1..Vnn via psql)
f="$OUT/r30-clean-pg-migrate.txt"
{
  echo "# r30 clean tree: isolated PostgreSQL for Python suites (throwaway; migrations applied from the clean worktree)"
  echo "# started $(stamp)"
  echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
  echo "# expected source commit S: $S"
  echo "# git status --porcelain (before): [$(porcelain)]"
  echo "# container: $PG_CONTAINER postgres:16-alpine, published on 127.0.0.1 with a host port assigned by Docker at start (printed below), db $PG_DB (test-only credentials; password is a random throwaway value, redacted here)"
  echo "# cmd (1): docker rm -f $PG_CONTAINER"
  echo "# cmd (2): docker run -d --name $PG_CONTAINER -e POSTGRES_PASSWORD=<redacted test-only password> -p 127.0.0.1::5432 postgres:16-alpine   (empty host port = allocated by Docker at start, so it cannot collide with a port another container still holds; a docker run failure is printed and stops the run)"
  echo "# cmd (3): PG_PORT=\$(docker port $PG_CONTAINER 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)\$/\1/')"
  echo "# cmd (3b): for i in \$(seq 1 60); do docker exec $PG_CONTAINER pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done   (not ready after 60 s stops the run)"
  echo "# cmd (4): docker exec $PG_CONTAINER psql -U postgres -c \"CREATE DATABASE $PG_DB\""
  echo "# cmd (5): for m in \$(ls tradepulse-bootstrap/src/main/resources/db/migration/ | sort -V); do docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -q -f - < tradepulse-bootstrap/src/main/resources/db/migration/\$m; done   (one 'applied <file>' line per migration; any failure prints 'FAILED <file>' and stops with EXIT=1)"
  echo "# cmd (6): docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc \"select count(*) from information_schema.tables where table_schema='public'\""
  echo "# cmd (7): docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc \"select count(*) from pg_constraint where conname like 'fk_p_%_restrict'\""
  echo "# cmd (8): docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc \"select relname, privtype from pg_class c join pg_namespace n on n.oid=c.relnamespace left join aclexplode(coalesce(relacl, acldefault('r', relowner))) a on true where n.nspname='public' and relname in ('position_protections','protection_legs','protection_actions','protection_events') and a.grantee=(select oid from pg_roles where rolname='runtime_executor') and a.privilege_type in ('INSERT','UPDATE','DELETE') order by 1,2\"   (after the role script of step 4b; empty = the executor role has no INSERT/UPDATE/DELETE on these rows beyond what the script grants)"
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
  if ! docker run -d --name "$PG_CONTAINER" -e POSTGRES_PASSWORD="$PG_PASSWORD" -p 127.0.0.1::5432 postgres:16-alpine >/dev/null; then
    echo "# EXIT=1 (docker run failed; the run is stopped here)"
    docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
    exit 1
  fi
  PG_PORT="$(docker port "$PG_CONTAINER" 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)$/\1/')"
  echo "# host port assigned by Docker: $PG_PORT (bound on 127.0.0.1)"
  pg_ready=0
  for i in $(seq 1 60); do
    if docker exec "$PG_CONTAINER" pg_isready -U postgres >/dev/null 2>&1; then pg_ready=1; break; fi
    sleep 1
  done
  if [ "$pg_ready" -ne 1 ]; then
    echo "# EXIT=1 (postgresql not ready after 60 s; the run is stopped here)"
    docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
    exit 1
  fi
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
  echo "# git status --porcelain (after): [$(porcelain)]"
  echo "# finished $(stamp)"
} >> "$f" 2>&1
export PG_DSN="postgresql://postgres:$PG_PASSWORD@127.0.0.1:$PG_PORT/$PG_DB"

# 4b. executor role script applied to the isolated database (F-75: position_protections has no INSERT for the executor)
f="$OUT/r30-clean-executor-role.txt"
hdr "$f" "r30 clean tree: runtime executor role script applied with psql to the isolated database, then privilege assertions (F-75)" \
  "docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -f - < tradepulse-bootstrap/scripts/create_runtime_executor_role.sql ; docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc <has_table_privilege assertions>"
rc=0
docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/scripts/create_runtime_executor_role.sql" >> "$f" 2>&1 || rc=$?
docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "
select 'position_protections insert=' || has_table_privilege('runtime_executor','position_protections','INSERT')
    || ' select=' || has_table_privilege('runtime_executor','position_protections','SELECT')
    || ' update=' || has_table_privilege('runtime_executor','position_protections','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','position_protections','DELETE');
select 'protection_legs insert=' || has_table_privilege('runtime_executor','protection_legs','INSERT')
    || ' update=' || has_table_privilege('runtime_executor','protection_legs','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','protection_legs','DELETE');
select 'protection_actions insert=' || has_table_privilege('runtime_executor','protection_actions','INSERT')
    || ' update=' || has_table_privilege('runtime_executor','protection_actions','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','protection_actions','DELETE');
select 'protection_events insert=' || has_table_privilege('runtime_executor','protection_events','INSERT')
    || ' update=' || has_table_privilege('runtime_executor','protection_events','UPDATE')
    || ' delete=' || has_table_privilege('runtime_executor','protection_events','DELETE');" >> "$f" 2>&1 || rc=$?
ftr "$f" "$rc"

# 5. Python unit / integration / full (cwd = clean worktree runtime/python; PG_DSN is exported above and read by the tests, it is not part of any command line)
cd "$WT/runtime/python" || exit 2
run "$OUT/r30-clean-python-unit.txt" "r30 clean tree: Python unit (adapter, fake server, protection executor unit, admission api, scripts unit)" \
  "$PY" -m pytest -q -p no:cacheprovider $PY_UNIT
run "$OUT/r30-clean-python-integration.txt" "r30 clean tree: Python protection integration (real isolated PostgreSQL + loopback fake exchange; env PG_DSN=<exported above, password redacted>)" \
  "$PY" -m pytest -q -p no:cacheprovider tests/test_protection_integration.py
run "$OUT/r30-clean-python-full.txt" "r30 clean tree: Python full suite with isolated PostgreSQL (-rs prints skip reasons; env PG_DSN=<exported above, password redacted>)" \
  "$PY" -m pytest -q -rs -p no:cacheprovider
cd "$WT" || exit 2

# 6. AC-7 script self-checks (read-only, no network). Values in the test-environment command are dummy test values;
#    the runner shows them as <test-value> in the header on purpose (the script itself never prints variable values).
UNSET_ENV="env -u PG_DSN -u TRADEPULSE_DEEPCOIN_BASE_URL -u TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED -u TRADEPULSE_INTERNAL_TOKEN -u TRADEPULSE_RISK_API_BASE_URL -u TRADEPULSE_SECRETS_AES_KEY -u TRADEPULSE_ALLOW_MAINNET -u TRADEPULSE_PROTECTION_SCAN_ARMED -u TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED -u TRADEPULSE_LIVE_TRADING"
run "$OUT/r30-clean-ac7-plan.txt" "r30 clean tree: ac7 acceptance check --plan" \
  "$PY" scripts/e2e/ac7_acceptance_check.py --plan
run_shown "$OUT/r30-clean-ac7-preflight-unconfigured.txt" "r30 clean tree: ac7 acceptance check --preflight on an unconfigured machine (expected non-zero: required env missing; proves the check is not self-attested)" \
  "$UNSET_ENV $PY scripts/e2e/ac7_acceptance_check.py --preflight" \
  env -u PG_DSN -u TRADEPULSE_DEEPCOIN_BASE_URL -u TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED -u TRADEPULSE_INTERNAL_TOKEN -u TRADEPULSE_RISK_API_BASE_URL -u TRADEPULSE_SECRETS_AES_KEY -u TRADEPULSE_ALLOW_MAINNET -u TRADEPULSE_PROTECTION_SCAN_ARMED -u TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED -u TRADEPULSE_LIVE_TRADING \
  "$PY" scripts/e2e/ac7_acceptance_check.py --preflight
run_shown "$OUT/r30-clean-ac7-preflight-testenv.txt" "r30 clean tree: ac7 acceptance check --preflight with test-only loopback configuration (all write switches off; token and key are dummy test values shown as <test-value>, PG_DSN password redacted)" \
  "env PG_DSN=postgresql://postgres:<redacted>@127.0.0.1:$PG_PORT/$PG_DB TRADEPULSE_DEEPCOIN_BASE_URL=http://127.0.0.1:1 TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED=false TRADEPULSE_ALLOW_MAINNET=false TRADEPULSE_LIVE_TRADING=false TRADEPULSE_INTERNAL_TOKEN=<test-value> TRADEPULSE_RISK_API_BASE_URL=http://127.0.0.1:1 TRADEPULSE_SECRETS_AES_KEY=<test-value> $PY scripts/e2e/ac7_acceptance_check.py --preflight" \
  env PG_DSN="$PG_DSN" TRADEPULSE_DEEPCOIN_BASE_URL=http://127.0.0.1:1 TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED=false TRADEPULSE_ALLOW_MAINNET=false TRADEPULSE_LIVE_TRADING=false TRADEPULSE_INTERNAL_TOKEN=r30-dummy-internal-token TRADEPULSE_RISK_API_BASE_URL=http://127.0.0.1:1 TRADEPULSE_SECRETS_AES_KEY=r30-dummy-aes-key \
  "$PY" scripts/e2e/ac7_acceptance_check.py --preflight
{
  echo "# note: the command header above is the real command with two redactions made by the runner: the PG_DSN password (random throwaway container password) and the two dummy test values of TRADEPULSE_INTERNAL_TOKEN / TRADEPULSE_SECRETS_AES_KEY. The two dummy values are fixed placeholder strings defined in the runner script (kept next to the evidence as r30-clean-evidence-runner.sh); they are not credentials of any system. The script output itself never prints variable values."
} >> "$OUT/r30-clean-ac7-preflight-testenv.txt"
run "$OUT/r30-clean-ac7-rehearsal.txt" "r30 clean tree: ac7 acceptance check --rehearsal" \
  "$PY" scripts/e2e/ac7_acceptance_check.py --rehearsal
run "$OUT/r30-clean-ac7-verify-sample.txt" "r30 clean tree: ac7 acceptance check --verify on the bundled evidence sample" \
  "$PY" scripts/e2e/ac7_acceptance_check.py --verify scripts/e2e/ac7_acceptance_evidence_sample.json

# 6b. stop the connection sampler of step 1b
touch "$OUT/.sampler.stop"
wait "$SAMPLER" 2>/dev/null
SAMPLER_RC=$?
rm -f "$OUT/.sampler.stop"

# 7. zero external network verification over every log of this run (F-72)
f="$OUT/r30-clean-zero-external-network.txt"
{
  echo "# r30 clean tree: zero external network verification (F-72) over every log of this run"
  echo "# started $(stamp)"
  echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
  echo "# expected source commit S: $S"
  echo "# git status --porcelain (before): [$(porcelain)]"
  echo "# cmd: for each r30-clean-*.txt except this file and 99-final (both are written after this scan and contain status lines only): (a) count lines matching the Feishu send-failure message; (b) count lines matching the Feishu public host; (c) list the distinct hosts of every http(s):// URL found in the log text and print the lines that mention a non-loopback one; (d) count lines containing the throwaway database password (count only; the value is never printed)"
  bad=0
  for t in "$OUT"/r30-clean-*.txt; do
    [ "$t" = "$f" ] && continue
    fs=$(grep -c '飞书发送失败' "$t")
    fh=$(grep -c 'open\.feishu\.cn' "$t")
    pw=$(grep -c -F -- "$PG_PASSWORD" "$t")
    hosts=$(grep -ohE 'https?://[A-Za-z0-9._-]+' "$t" | sed -E 's#^https?://##' | sort -u | tr '\n' ' ')
    other=$(printf '%s\n' $hosts | grep -v -E '^(127\.0\.0\.1|localhost|javadoc\.io|docs\.pytest\.org)$' | tr '\n' ' ')
    echo "# $(basename "$t"): feishu_send_failed=$fs feishu_public_host=$fh throwaway_password_lines=$pw hosts=[$hosts] unexpected_hosts=[$other]"
    [ "$fs" -gt 0 ] && bad=1
    [ "$fh" -gt 0 ] && bad=1
    [ "$pw" -gt 0 ] && bad=1
    [ -n "$(printf '%s' "$other" | tr -d ' ')" ] && bad=1
    cnt=$(grep -c -E 'https?://(javadoc\.io|docs\.pytest\.org)' "$t")
    if [ "$cnt" -gt 0 ]; then
      echo "#   $cnt lines mention an allowed non-loopback host name (tool self-help text); the first ones:"
      grep -n -E 'https?://(javadoc\.io|docs\.pytest\.org)' "$t" | head -2 | cut -c1-300 | sed 's/^/#     /'
    fi
  done
  echo "# allowed non-loopback host names: javadoc.io and docs.pytest.org only appear inside tool self-help text (the Mockito self-attach warning and the pytest warnings-summary footer); neither is requested"
  echo "# connection sampler (see r30-clean-connections-observed.txt): $(grep -E '^# (samples|sockets owned|RESULT)' "$SAMP" | tr '\n' ';')"
  grep -q '^# RESULT: PASS' "$SAMP" || bad=1
  [ "$SAMPLER_RC" -eq 0 ] || bad=1
  echo "# RESULT: $([ $bad -eq 0 ] && echo PASS || echo FAIL) (no outbound attempt of the test processes in any log; no external TCP connection attributed to the evidence run)"
  echo "# EXIT=$bad"
  echo "# git status --porcelain (after): [$(porcelain)]"
  echo "# finished $(stamp)"
} >> "$f" 2>&1

# 8. final proof
f="$OUT/r30-clean-99-final.txt"
{
  echo "# r30 clean-tree evidence: final state"
  echo "# started $(stamp)"
  echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
  echo "# expected source commit S: $S"
  echo "# git status --porcelain: [$(porcelain)]"
  echo "# EXIT codes:"; grep -H '^# EXIT=' "$OUT"/r30-clean-*.txt
  echo "# finished $(stamp)"
} >> "$f" 2>&1
rm -f "$OUT/.migrate-err.tmp"
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
echo "evidence done: $OUT"
