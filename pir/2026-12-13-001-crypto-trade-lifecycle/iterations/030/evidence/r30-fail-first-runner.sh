#!/usr/bin/env bash
# r30 fail-first evidence runner (B self-verification). Lives outside the repository.
# Usage: r30-fail-first-runner.sh
# Runs the new/changed round-30 tests against the PRODUCTION CODE of the baseline commit (the parent of S,
# i.e. the source A reviewed) inside a detached worktree, with the test files taken unchanged from S.
# Purpose: show, per test, which assertion fails before the fix. Every log carries the worktree HEAD, the
# overlaid test files with their SHA-256 at S, the proof that production code is the baseline, porcelain
# before AND after (NOT empty here, by design: exactly the overlaid test files), the full command and times.
# Zero external network: every endpoint the tests can reach is loopback; the one test method that could
# reach the Feishu app API when the switch does not exist (feishuClients_areDefensivelyDisabled_withoutAnyRequest)
# is deliberately NOT selected on the baseline; the summary scans the logs for outbound signs.
set -u
BASE=67e234561f5650233daecae0e2ac429cfce75943
S=12fee0db24b1a310d308921e87c76edaffe6280a
WT=/tmp/r30-base
OUT=/tmp/r30/evidence
MAIN=/root/workspace/projects/trade-pulse
PY="$MAIN/runtime/python/.venv/bin/python"
PG_CONTAINER=tradepulse-r30-py-pg-base
PG_PORT=55451
PG_DB=tradepulse_r30_base
PG_PASSWORD="$(openssl rand -hex 12)"   # throwaway password of a local container; never written to any log
PROD='tradepulse-bootstrap/src/main runtime/python/tradepulse_runtime scripts docs'
PY_TESTS='runtime/python/tests/test_admission_api.py runtime/python/tests/test_protection_executor_unit.py runtime/python/tests/test_protection_integration.py runtime/python/tests/test_r30_seam_http.py runtime/python/tests/test_r29_scripts_unit.py'
JAVA_TESTS='tradepulse-bootstrap/src/test/java/com/tradepulse/protection/PositionProtectionApiIntegrationTest.java tradepulse-bootstrap/src/test/java/com/tradepulse/protection/PositionProtectionCancelLatchConcurrencyIntegrationTest.java tradepulse-bootstrap/src/test/java/com/tradepulse/exchange/deepcoin/DeepcoinMigrationSmokeTest.java tradepulse-bootstrap/src/test/java/com/tradepulse/execution/support/RealExecutionFixtureService.java tradepulse-bootstrap/src/test/java/com/tradepulse/alert/AlertOutboundDisabledInTestsTest.java'
JAVA_CMD_PROTECTION='mvn -o -B -pl tradepulse-bootstrap -Dtest=PositionProtectionApiIntegrationTest,PositionProtectionCancelLatchConcurrencyIntegrationTest,DeepcoinMigrationSmokeTest test'
JAVA_CMD_ALERT='mvn -o -B -pl tradepulse-bootstrap -Dtest=AlertOutboundDisabledInTestsTest#testContextOutboundSwitchIsDisabled+publishAndTestChannel_doNotSendAnyRequest_andStayInboxOnly+mainApplicationYmlKeepsProductionDefaultEnabled test'
mkdir -p "$OUT"

stamp() { date +%FT%T%:z; }
porcelain() { git status --porcelain | tr '\n' ';'; }

# 0. baseline worktree + overlaid test files from S
git -C "$MAIN" worktree remove --force "$WT" >/dev/null 2>&1
rm -rf "$WT"
git -C "$MAIN" worktree add --detach "$WT" "$BASE" >/dev/null 2>&1 || { echo "cannot create baseline worktree"; exit 2; }
for p in $PY_TESTS $JAVA_TESTS; do
  git -C "$MAIN" show "$S:$p" > "$WT/$p"
done
MV="$MAIN/runtime/python/.venv"
mkdir -p "$WT/runtime/python/.venv"
for e in bin lib lib64 pyvenv.cfg include share; do
  [ -e "$MV/$e" ] && ln -sfn "$MV/$e" "$WT/runtime/python/.venv/$e"
done
rm -rf "$WT/tradepulse-bootstrap/target"
cd "$WT" || exit 2

f="$OUT/r30-fail-first-00-baseline-worktree.txt"
{
  echo "# r30 fail-first: baseline worktree proof (tests of S on the production code of the baseline)"
  echo "# started $(stamp)"
  echo "# git rev-parse HEAD (baseline, the parent commit of S): $(git rev-parse HEAD)"
  echo "# expected baseline: $BASE"
  echo "# test files overlaid from S: $S"
  echo "# worktree: $(pwd) (detached; created with: git worktree add --detach $WT $BASE)"
  echo "# parent of S is the baseline: $(git -C "$MAIN" rev-parse "$S^")"
  echo "# cmd (overlay): for each file below: git -C $MAIN show $S:<path> > $WT/<path>"
  echo "# overlaid test files (path | sha256 of the content taken from S):"
  for p in $PY_TESTS $JAVA_TESTS; do echo "#   $p | $(sha256sum "$WT/$p" | cut -d' ' -f1)"; done
  echo "# proof that production code is the untouched baseline - git diff --stat HEAD -- $PROD:"
  echo "#   [$(git diff --stat HEAD -- $PROD | tr '\n' ';')]"
  echo "#   (empty brackets = no production file differs from the baseline)"
  echo "# db/migration identical between baseline and S: [$(git -C "$MAIN" diff --stat "$BASE" "$S" -- tradepulse-bootstrap/src/main/resources/db/migration | tr '\n' ';')] (empty = identical)"
  echo "# git status --porcelain (before): [$(porcelain)]"
  echo "#   (not empty by design: exactly the overlaid test files; gitignored toolchain links under runtime/python/.venv are not listed)"
  echo "# python used: $PY (interpreter of the main checkout); tradepulse_runtime is imported from this worktree:"
  (cd "$WT/runtime/python" && "$PY" -c "import tradepulse_runtime; print('#   tradepulse_runtime from', tradepulse_runtime.__file__)")
  echo "# finished $(stamp)"
} >> "$f" 2>&1

# 0b. TCP connection sampler (observation only; it opens no connection of its own): from here until step 4.
#     It attributes established / syn-sent sockets to this run by the cwd of the owning process chain.
SAMP="$OUT/r30-fail-first-connections-observed.txt"
rm -f "$OUT/.sampler.stop" "$SAMP"
R30_SAMPLER_LABEL='r30 fail-first (baseline production code)' "$PY" /tmp/r30/r30-conn-sampler.py "$WT" "$SAMP" "$OUT/.sampler.stop" 1 &
SAMPLER=$!
stop_sampler() {
  touch "$OUT/.sampler.stop"
  for i in $(seq 1 10); do kill -0 "$SAMPLER" 2>/dev/null || break; sleep 1; done
  rm -f "$OUT/.sampler.stop"
}
trap stop_sampler EXIT

hdr() {  # file label displayed-command
  local f="$1" label="$2" shown="$3"
  {
    echo "# $label"
    echo "# started $(stamp)"
    echo "# git rev-parse HEAD (baseline): $(git rev-parse HEAD)"
    echo "# expected baseline: $BASE"
    echo "# test files overlaid from S: $S (see r30-fail-first-00-baseline-worktree.txt)"
    echo "# git status --porcelain (before): [$(porcelain)]"
    echo "# cmd: $shown"
  } >> "$f"
}
run() {  # file label cmd...
  local f="$1" label="$2"; shift 2
  hdr "$f" "$label" "$*"
  "$@" >> "$f" 2>&1
  local rc=$?
  { echo "# EXIT=$rc"
    echo "# git status --porcelain (after): [$(porcelain)]"
    echo "# finished $(stamp)"; } >> "$f"
}

# 1. isolated PostgreSQL for the Python suites (throwaway; migrated from the worktree's migration files)
f="$OUT/r30-fail-first-pg-migrate.txt"
{
  echo "# r30 fail-first: isolated PostgreSQL for the Python suites (throwaway; migrations applied from the baseline worktree; identical to S)"
  echo "# started $(stamp)"
  echo "# git rev-parse HEAD (baseline): $(git rev-parse HEAD)"
  echo "# expected baseline: $BASE"
  echo "# git status --porcelain (before): [$(porcelain)]"
  echo "# container: $PG_CONTAINER postgres:16-alpine, published on 127.0.0.1 with a host port assigned by Docker at start (printed below), db $PG_DB (test-only credentials; password is a random throwaway value, redacted here)"
  echo "# cmd (1): docker rm -f $PG_CONTAINER"
  echo "# cmd (2): docker run -d --name $PG_CONTAINER -e POSTGRES_PASSWORD=<redacted test-only password> -p 127.0.0.1::5432 postgres:16-alpine   (empty host port = allocated by Docker at start, so it cannot collide with a port another container still holds; a docker run failure is printed and stops the run)"
  echo "# cmd (3): PG_PORT=\$(docker port $PG_CONTAINER 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)\$/\1/')"
  echo "# cmd (3b): for i in \$(seq 1 60); do docker exec $PG_CONTAINER pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done   (not ready after 60 s stops the run)"
  echo "# cmd (4): docker exec $PG_CONTAINER psql -U postgres -c \"CREATE DATABASE $PG_DB\""
  echo "# cmd (5): for m in \$(ls tradepulse-bootstrap/src/main/resources/db/migration/ | sort -V); do docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -q -f - < tradepulse-bootstrap/src/main/resources/db/migration/\$m; done   (one 'applied <file>' line per migration; a failure prints 'FAILED <file>' and stops with EXIT=1)"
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
  mrc=0
  for m in $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V); do
    if docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/src/main/resources/db/migration/$m" >/dev/null 2>"$OUT/.migrate-err.tmp"; then
      echo "applied $m"
    else
      echo "FAILED $m"; cat "$OUT/.migrate-err.tmp"; mrc=1; break
    fi
  done
  echo "# tables: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from information_schema.tables where table_schema='public'")"
  echo "# EXIT=$mrc"
  echo "# git status --porcelain (after): [$(porcelain)]"
  echo "# finished $(stamp)"
} >> "$f" 2>&1
[ "$mrc" -eq 0 ] || { echo "migration failed"; exit 1; }
export PG_DSN="postgresql://postgres:$PG_PASSWORD@127.0.0.1:$PG_PORT/$PG_DB"

# 2. Python: the whole admission and script test modules and the seam module, exactly the test functions added
#    to the executor unit and protection integration modules in round 30 (derived from the diff baseline..S),
#    and the pre-existing integration tests whose assertions were extended or corrected in round 30.
cd "$WT/runtime/python" || exit 2
NEW_UNIT=$(git -C "$MAIN" diff -U0 "$BASE" "$S" -- runtime/python/tests/test_protection_executor_unit.py | grep -oE '^\+def test_[A-Za-z0-9_]+' | sed 's/^+def //' | sort -u | sed 's#^#tests/test_protection_executor_unit.py::#' | tr '\n' ' ')
NEW_INT=$(git -C "$MAIN" diff -U0 "$BASE" "$S" -- runtime/python/tests/test_protection_integration.py | grep -oE '^\+def test_[A-Za-z0-9_]+' | sed 's/^+def //' | sort -u | sed 's#^#tests/test_protection_integration.py::#' | tr '\n' ' ')
MOD_INT='tests/test_protection_integration.py::test_protection_unknown_without_clordid_echo_stays_unknown_until_manual_review tests/test_protection_integration.py::test_protection_stop_trigger_single_scan_books_and_closes tests/test_protection_integration.py::test_protection_runtime_executor_role_minimal_privileges tests/test_protection_integration.py::test_protection_fallback_no_position_local_zero_closes_without_fallback_filled'
{
  echo "# r30 fail-first: selection of the Python tests"
  echo "# started $(stamp)"
  echo "# test functions added to tests/test_protection_executor_unit.py (baseline..S): $NEW_UNIT"
  echo "# test functions added to tests/test_protection_integration.py (baseline..S): $NEW_INT"
  echo "# pre-existing tests of tests/test_protection_integration.py whose assertions were extended or corrected in round 30 (F-79, F-46/F-92, F-75, F-69 event assertions): $MOD_INT"
  echo "# whole modules: tests/test_admission_api.py (F-81/F-85/F-87) and tests/test_r29_scripts_unit.py (F-88/F-89/F-90/F-83 preflight)"
  echo "# removed from tests/test_protection_integration.py in round 30 (not run): $(git -C "$MAIN" diff -U0 "$BASE" "$S" -- runtime/python/tests/test_protection_integration.py | grep -oE '^-def test_[A-Za-z0-9_]+' | sed 's/^-def //' | tr '\n' ' ')"
  echo "# finished $(stamp)"
} >> "$OUT/r30-fail-first-00-baseline-worktree.txt"
run "$OUT/r30-fail-first-python.txt" "r30 fail-first: Python tests of S on the baseline production code (real isolated PostgreSQL + loopback fakes; env PG_DSN=<exported above, password redacted>); whole tests/test_admission_api.py, tests/test_r29_scripts_unit.py and tests/test_r30_seam_http.py plus the function lists in r30-fail-first-00-baseline-worktree.txt" \
  "$PY" -m pytest -q -p no:cacheprovider -rfEp tests/test_admission_api.py tests/test_r29_scripts_unit.py $NEW_UNIT $NEW_INT $MOD_INT tests/test_r30_seam_http.py
cd "$WT" || exit 2

# 3. Java: the three protection/migration classes, then three methods of the alert outbound test
run "$OUT/r30-fail-first-java-protection.txt" "r30 fail-first: Java protection and migration tests of S on the baseline production code (real Spring + Testcontainers PostgreSQL + loopback exchange stand-in)" \
  mvn -o -B -pl tradepulse-bootstrap -Dtest=PositionProtectionApiIntegrationTest,PositionProtectionCancelLatchConcurrencyIntegrationTest,DeepcoinMigrationSmokeTest test
run "$OUT/r30-fail-first-java-alert.txt" "r30 fail-first: three methods of AlertOutboundDisabledInTestsTest of S on the baseline production code (the method that could reach the Feishu app API without the switch is not selected; the channel endpoints of the selected methods are the test's own loopback counting server)" \
  mvn -o -B -pl tradepulse-bootstrap '-Dtest=AlertOutboundDisabledInTestsTest#testContextOutboundSwitchIsDisabled+publishAndTestChannel_doNotSendAnyRequest_andStayInboxOnly+mainApplicationYmlKeepsProductionDefaultEnabled' test

# 4. stop the sampler, then summary + outbound signs scan of the fail-first logs
touch "$OUT/.sampler.stop"
wait "$SAMPLER" 2>/dev/null
SAMPLER_RC=$?
rm -f "$OUT/.sampler.stop"
f="$OUT/r30-fail-first-99-summary.txt"
{
  echo "# r30 fail-first: results of the round-30 tests on the baseline production code, and outbound-sign scan"
  echo "# started $(stamp)"
  echo "# git rev-parse HEAD (baseline): $(git rev-parse HEAD)"
  echo "# expected baseline: $BASE"
  echo "# git status --porcelain: [$(porcelain)]"
  echo "# EXIT codes:"; grep -H '^# EXIT=' "$OUT"/r30-fail-first-*.txt | grep -v '99-summary'
  echo "# Java per class:"; grep -hE '^\[(INFO|ERROR|WARNING)\] Tests run:.*in com\.' "$OUT"/r30-fail-first-java-*.txt | sed -E 's/^\[[A-Z]+\] /#   /'
  echo "# Java failing methods (assertion line in the test file of S):"
  grep -hE '^\[ERROR\]   [A-Za-z]+Test\.[A-Za-z0-9_]+:[0-9]+' "$OUT"/r30-fail-first-java-*.txt | sed 's/^/#   /'
  echo "# Python summary line:"; grep -hE '^=+ .* (failed|passed|error).* =+$|^[0-9]+ (failed|passed)' "$OUT/r30-fail-first-python.txt" | sed 's/^/#   /'
  echo "# Python outcome per module (FAILED / PASSED lines of the short summary):"
  grep -hE '^(FAILED|PASSED) ' "$OUT/r30-fail-first-python.txt" | sed -E 's/^(FAILED|PASSED) //; s/::.*//' | sort | uniq -c | sed 's/^/#   /'
  echo "# Python failing tests:"; grep -hE '^FAILED ' "$OUT/r30-fail-first-python.txt" | sed 's/^/#   /' | cut -c1-200
  echo "# Python passing tests (expected to pass on the baseline; explained in the report):"; grep -hE '^PASSED ' "$OUT/r30-fail-first-python.txt" | sed 's/^/#   /' | cut -c1-200
  echo "# outbound signs in the fail-first logs (expected zero for the Feishu host and message). For every non-loopback host name the first matching line is printed, so that tool self-help text, YAML printed by an assertion failure and test source shown in tracebacks are distinguishable from requests:"
  bad=0
  for t in "$OUT"/r30-fail-first-*.txt; do
    [ "$t" = "$f" ] && continue
    case "$(basename "$t")" in *connections-observed*) continue;; esac
    fs=$(grep -c '飞书发送失败' "$t"); fh=$(grep -c 'open\.feishu\.cn' "$t")
    hosts=$(grep -ohE 'https?://[A-Za-z0-9._-]+' "$t" | sed -E 's#^https?://##' | sort -u | tr '\n' ' ')
    echo "#   $(basename "$t"): feishu_send_failed=$fs feishu_public_host=$fh hosts=[$hosts]"
    [ "$fs" -gt 0 ] && bad=1
    [ "$fh" -gt 0 ] && bad=1
    ea=$(grep -n 'Expecting actual' "$t" | head -1 | cut -d: -f1)
    for h in $hosts; do
      case "$h" in 127.0.0.1|localhost|javadoc.io|cwiki.apache.org) continue;; esac
      ln=$(grep -n -m1 -F "$h" "$t" | cut -d: -f1)
      printf '#       %s: first at line %s' "$h" "$ln"
      if [ -n "$ea" ] && [ "$ln" -gt "$ea" ]; then printf ' (after the AssertJ failure message at line %s that prints application.yml as the actual value)' "$ea"; fi
      printf ': %s\n' "$(sed -n "${ln}p" "$t" | sed -E 's/^[[:space:]]+//' | cut -c1-120)"
    done
  done
  echo "#   (cwiki.apache.org is the help URL Maven prints after a failed build; javadoc.io is inside the Mockito self-attach warning)"
  echo "# connection sampler (see r30-fail-first-connections-observed.txt): $(grep -E '^# (samples|sockets owned|RESULT)' "$SAMP" | tr '\n' ';')"
  grep -q '^# RESULT: PASS' "$SAMP" || bad=1
  [ "$SAMPLER_RC" -eq 0 ] || bad=1
  echo "# RESULT: $([ $bad -eq 0 ] && echo PASS || echo FAIL) (no Feishu outbound sign in any fail-first log; no external TCP connection attributed to the fail-first run)"
  echo "# finished $(stamp)"
} >> "$f" 2>&1
rm -f "$OUT/.migrate-err.tmp"
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
echo "fail-first evidence done: $OUT"
