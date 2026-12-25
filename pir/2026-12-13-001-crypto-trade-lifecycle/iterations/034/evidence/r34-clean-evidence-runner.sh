#!/usr/bin/env bash
# r34 clean-tree evidence runner (B self-verification for iteration 34).
# Usage: r34-clean-evidence-runner.sh <source-commit-S>
#
# Runs every required regression serially inside a detached clean worktree at S, with a fresh
# isolated PostgreSQL (V1..V72) and local-only loopback fakes. Every log carries the same fields:
# started, actual HEAD, expected S, worktree, porcelain before, full command, EXIT, porcelain after,
# finished. Java/Maven is not re-run (no Java/migration changes in this round; listed as not applicable).
# 98-final is written before the zero-external-network scan; the scan is generated LAST and covers
# every r34-clean-*.txt except itself, verifies counters/hosts/credentials/required exit codes, and
# states that it is the only unscanned file. Temporary PostgreSQL container and worktree are removed
# at the end (cleanup writes no log after the scan).
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN="${R34_MAIN:-/root/workspace/projects/trade-pulse}"
WT="${R34_CLEAN_WT:-/tmp/r34-clean}"
OUT="${R34_OUT:-$SCRIPT_DIR}"
PY="$MAIN/runtime/python/.venv/bin/python"
SAMPLER_PY="$SCRIPT_DIR/r34-conn-sampler.py"
PG_CONTAINER=tradepulse-r34-clean-pg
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

# 0. fresh detached worktree at S and local toolchain (gitignored paths) used by tests.
git -C "$MAIN" worktree remove --force "$WT" >/dev/null 2>&1
rm -rf "$WT"
rm -f "$OUT"/r34-clean-*.txt "$OUT"/.r34-clean-sampler.stop "$OUT"/.r34-migrate-err.tmp "$OUT"/.r34-scan-files.tmp
git -C "$MAIN" worktree add --detach "$WT" "$S" >/dev/null 2>&1 || { echo "cannot create worktree at S"; exit 2; }
MV="$MAIN/runtime/python/.venv"
mkdir -p "$WT/runtime/python/.venv"
for e in bin lib lib64 pyvenv.cfg include share; do
  [ -e "$MV/$e" ] && ln -sfn "$MV/$e" "$WT/runtime/python/.venv/$e"
done
if [ -d "$MAIN/apps/web/node_modules" ]; then ln -sfn "$MAIN/apps/web/node_modules" "$WT/apps/web/node_modules"; fi
rm -rf "$WT/tradepulse-bootstrap/target"
cd "$WT" || exit 2

# 1. proof of clean tree
f="$OUT/r34-clean-00-worktree.txt"
SHOWN_00="git rev-parse HEAD; git status --porcelain; git log -1 --format='%H %cI %s'; git log -1 --format='%P'; git worktree list; git -C $MAIN merge-base --is-ancestor $S HEAD; ls -la $WT/runtime/python/.venv; readlink $WT/apps/web/node_modules; git check-ignore -q runtime/python/.venv; (cd $WT/runtime/python && $PY -c \"import tradepulse_runtime, sys; print('tradepulse_runtime from', tradepulse_runtime.__file__); print('python', sys.version.split()[0])\"); ls $WT/tradepulse-bootstrap/src/main/resources/db/migration/ | sort -V | tail -1; ls $WT/tradepulse-bootstrap/src/main/resources/db/migration/ | grep -c '^V'; env | cut -d= -f1 | grep -E '^(TRADEPULSE|PAPER_|PG|MAVEN_OPTS|JAVA_TOOL_OPTIONS|_JAVA_OPTIONS|JDK_JAVA_OPTIONS|SPRING_|DEEPCOIN|FEISHU|HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|http_proxy|https_proxy|all_proxy|NO_PROXY|no_proxy)' | sort"
hdr "$f" "r34 clean-tree evidence: worktree proof" "$SHOWN_00"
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
  echo "# local toolchain (gitignored, provided from main checkout; not part of source tree):"
  echo "#   runtime/python/.venv/ entries: $(ls -la "$WT/runtime/python/.venv" | awk 'NR>3 {printf "%s->%s; ", $9, $11}')"
  echo "#   apps/web/node_modules -> $(readlink "$WT/apps/web/node_modules" 2>/dev/null)"
  echo "#   ignored by git: $(git check-ignore -q runtime/python/.venv && echo '.venv ignored') $(git check-ignore -q apps/web/node_modules && echo 'node_modules ignored')"
  echo "# python: $PY"
  (cd "$WT/runtime/python" && "$PY" -c "import tradepulse_runtime, sys; print('tradepulse_runtime from', tradepulse_runtime.__file__); print('python', sys.version.split()[0])") || rc=1
  mig_dir="$WT/tradepulse-bootstrap/src/main/resources/db/migration"
  echo "# migrations present: $(ls "$mig_dir" | sort -V | tail -1) (total $(ls "$mig_dir" | grep -c '^V'))"
  echo "# environment variables that could influence the run (names only; values never printed):"
  env | cut -d= -f1 | grep -E '^(TRADEPULSE|PAPER_|PG|MAVEN_OPTS|JAVA_TOOL_OPTIONS|_JAVA_OPTIONS|JDK_JAVA_OPTIONS|SPRING_|DEEPCOIN|FEISHU|HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|http_proxy|https_proxy|all_proxy|NO_PROXY|no_proxy)' | sort | sed 's/^/#   /' || true
  echo "#   (names only; PG_DSN is exported by this runner only for the Python steps and is redacted in command headers)"
  echo "# Java/Maven is NOT re-run in round 34: no Java source or migration changed in source commit $S (see report: not applicable)."
  echo "# porcelain entries after toolchain links (must be empty): [$(porcelain)]"
  [ -z "$(porcelain)" ] || rc=1
} >> "$f" 2>&1
ftr "$f" "$rc"

# 2. TCP connection sampler (observation only; no connection of its own): one sample per second
SAMP="$OUT/r34-clean-connections-observed.txt"
STOP_FILE="$OUT/.r34-clean-sampler.stop"
rm -f "$STOP_FILE" "$SAMP"
R34_SAMPLER_LABEL="r34 clean tree" R34_EXPECTED_S="$S" "$PY" "$SAMPLER_PY" "$WT" "$SAMP" "$STOP_FILE" 1 &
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

# 3. fresh isolated PostgreSQL migrated from the clean worktree (V1..V72 via psql), db named tradepulse
f="$OUT/r34-clean-pg-migrate.txt"
PG_CMD_SHOWN="docker rm -f $PG_CONTAINER; docker run -d --name $PG_CONTAINER -e POSTGRES_PASSWORD=<redacted throwaway test-only password> -p 127.0.0.1::5432 postgres:16-alpine; PG_PORT=\$(docker port $PG_CONTAINER 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)\$/\1/'); for i in \$(seq 1 60); do docker exec $PG_CONTAINER pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done; docker exec $PG_CONTAINER psql -U postgres -c \"CREATE DATABASE $PG_DB\"; for m in \$(ls tradepulse-bootstrap/src/main/resources/db/migration/ | sort -V); do docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -q -f - < tradepulse-bootstrap/src/main/resources/db/migration/\$m; done; docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc \"select count(*) from information_schema.tables where table_schema='public'\"; docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc \"select count(*) from pg_constraint where conname like 'fk_p_%_restrict'\""
hdr "$f" "r34 clean tree: isolated PostgreSQL for Python suites (throwaway; database named $PG_DB; migrations applied from the clean worktree; password is a random throwaway value and is never printed)" "$PG_CMD_SHOWN"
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
    if [ -z "$PG_PORT" ]; then echo "# cannot determine the published host port"; pg_rc=1; fi
    if [ "$pg_rc" -eq 0 ]; then
      pg_ready=0
      for i in $(seq 1 60); do
        if docker exec "$PG_CONTAINER" pg_isready -U postgres >/dev/null 2>&1; then pg_ready=1; break; fi
        sleep 1
      done
      [ "$pg_ready" -eq 1 ] || { echo "# postgresql not ready after 60 s"; pg_rc=1; }
    fi
    if [ "$pg_rc" -eq 0 ]; then
      echo "# docker exec $PG_CONTAINER psql -U postgres -c \"CREATE DATABASE $PG_DB\""
      docker exec "$PG_CONTAINER" psql -U postgres -c "CREATE DATABASE $PG_DB" || pg_rc=1
    fi
    if [ "$pg_rc" -eq 0 ]; then
      applied=0
      total_migs=$(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | grep -c '^V')
      for m in $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V); do
        if docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/src/main/resources/db/migration/$m" >/dev/null 2>"$OUT/.r34-migrate-err.tmp"; then
          echo "applied $m"
          applied=$((applied + 1))
        else
          echo "FAILED $m"; cat "$OUT/.r34-migrate-err.tmp"; pg_rc=1; break
        fi
      done
      if [ "$pg_rc" -eq 0 ]; then
        echo "# migrations applied: $applied of $total_migs"
        echo "# tables: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from information_schema.tables where table_schema='public'")"
        echo "# v72 restrict constraints: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from pg_constraint where conname like 'fk_p_%_restrict'")"
      fi
    fi
  fi
  rm -f "$OUT/.r34-migrate-err.tmp"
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

# 4. Python suites (cwd = clean worktree runtime/python; PG_DSN exported, never on command line)
cd "$WT/runtime/python" || exit 2
ENV_DSN_SHOWN="env PG_DSN=postgresql://postgres:<redacted throwaway DB password>@127.0.0.1:$PG_PORT/$PG_DB"
run_shown "$OUT/r34-clean-r34-tests.txt" "r34 clean tree: R34 evidence exporter tests (pure unit + real PG/loopback full-chain rehearsal + negatives); cwd=$WT/runtime/python" \
  "$ENV_DSN_SHOWN $PY -m pytest -q -p no:cacheprovider tests/test_r33_ac7_evidence_export.py (cwd $WT/runtime/python)" \
  "$PY" -m pytest -q -p no:cacheprovider tests/test_r33_ac7_evidence_export.py
run_shown "$OUT/r34-clean-python-unit.txt" "r34 clean tree: Python unit (existing unit list + R34 pure unit tests; integration deselected); cwd=$WT/runtime/python" \
  "$ENV_DSN_SHOWN $PY -m pytest -q -p no:cacheprovider $PY_UNIT tests/test_r33_ac7_evidence_export.py -m \"not integration\" (cwd $WT/runtime/python)" \
  "$PY" -m pytest -q -p no:cacheprovider $PY_UNIT tests/test_r33_ac7_evidence_export.py -m "not integration"
run_shown "$OUT/r34-clean-python-integration.txt" "r34 clean tree: Python protection + R34 integration (real isolated PostgreSQL V1..V72 + loopback fake exchange); cwd=$WT/runtime/python" \
  "$ENV_DSN_SHOWN $PY -m pytest -q -p no:cacheprovider -m integration tests/test_protection_integration.py tests/test_r33_ac7_evidence_export.py (cwd $WT/runtime/python)" \
  "$PY" -m pytest -q -p no:cacheprovider -m integration tests/test_protection_integration.py tests/test_r33_ac7_evidence_export.py
run_shown "$OUT/r34-clean-python-full.txt" "r34 clean tree: Python full suite with isolated PostgreSQL (-rs prints skip reasons); cwd=$WT/runtime/python" \
  "$ENV_DSN_SHOWN $PY -m pytest -q -rs -p no:cacheprovider (cwd $WT/runtime/python)" \
  "$PY" -m pytest -q -rs -p no:cacheprovider
cd "$WT" || exit 2

# 5. AC-7 script self-checks (offline; unconfigured env; no value printed)
UNSET_ENV="env -u PG_DSN -u TRADEPULSE_DEEPCOIN_BASE_URL -u TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED -u TRADEPULSE_INTERNAL_TOKEN -u TRADEPULSE_RISK_API_BASE_URL -u TRADEPULSE_SECRETS_AES_KEY -u TRADEPULSE_ALLOW_MAINNET -u TRADEPULSE_PROTECTION_SCAN_ARMED -u TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED -u TRADEPULSE_LIVE_TRADING"
run_shown "$OUT/r34-clean-ac7-rehearsal.txt" "r34 clean tree: ac7 acceptance check --rehearsal" \
  "$UNSET_ENV $PY scripts/e2e/ac7_acceptance_check.py --rehearsal" \
  env -u PG_DSN -u TRADEPULSE_DEEPCOIN_BASE_URL -u TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED -u TRADEPULSE_INTERNAL_TOKEN -u TRADEPULSE_RISK_API_BASE_URL -u TRADEPULSE_SECRETS_AES_KEY -u TRADEPULSE_ALLOW_MAINNET -u TRADEPULSE_PROTECTION_SCAN_ARMED -u TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED -u TRADEPULSE_LIVE_TRADING \
  "$PY" scripts/e2e/ac7_acceptance_check.py --rehearsal
run_shown "$OUT/r34-clean-ac7-preflight-unconfigured.txt" "r34 clean tree: ac7 acceptance check --preflight --expect-armed disarmed on an unconfigured machine (expected non-zero: required env missing; proves not self-attested; values not printed)" \
  "$UNSET_ENV $PY scripts/e2e/ac7_acceptance_check.py --preflight --expect-armed disarmed" \
  env -u PG_DSN -u TRADEPULSE_DEEPCOIN_BASE_URL -u TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED -u TRADEPULSE_INTERNAL_TOKEN -u TRADEPULSE_RISK_API_BASE_URL -u TRADEPULSE_SECRETS_AES_KEY -u TRADEPULSE_ALLOW_MAINNET -u TRADEPULSE_PROTECTION_SCAN_ARMED -u TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED -u TRADEPULSE_LIVE_TRADING \
  "$PY" scripts/e2e/ac7_acceptance_check.py --preflight --expect-armed disarmed

# 6. stop connection sampler; remove throwaway PostgreSQL container
touch "$STOP_FILE"
wait "$SAMPLER" 2>/dev/null
SAMPLER_RC=$?
SAMPLER_STOPPED=1
rm -f "$STOP_FILE"
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
DOCKER_CLEAN_RC=$?

# 7. final state log written BEFORE the zero-external-network scan (so it is covered by the scan)
f="$OUT/r34-clean-98-final.txt"
SHOWN_98="git rev-parse HEAD; git status --porcelain; git log -1 --format='%H %cI %s'; git log -1 --format='%P'; docker rm -f $PG_CONTAINER; for each r34-clean-*.txt except r34-clean-98-final.txt and r34-clean-99-zero-external-network.txt: grep -H '^# EXIT=' <file>; ls $OUT/r34-clean-*.txt"
hdr "$f" "r34 clean-tree evidence: final state (written BEFORE zero-external-network scan and included in it)" "$SHOWN_98"
{
  echo "# commit: $(git log -1 --format='%H %cI %s')"
  echo "# parent: $(git log -1 --format='%P')"
  echo "# connection sampler process exit code: $SAMPLER_RC"
  echo "# cleanup: docker rm -f $PG_CONTAINER -> exit $DOCKER_CLEAN_RC (temporary PostgreSQL container removed before this file was written)"
  echo "# EXIT codes of every log written before this file (this file and r34-clean-99-zero-external-network.txt excluded):"
  for t in "$OUT"/r34-clean-*.txt; do
    b="$(basename "$t")"
    [ "$b" = "r34-clean-98-final.txt" ] && continue
    [ "$b" = "r34-clean-99-zero-external-network.txt" ] && continue
    grep -H '^# EXIT=' "$t" | sed 's/^/#   /' || true
  done
  echo "# logs present at this point: $(for t in "$OUT"/r34-clean-*.txt; do basename "$t"; done | sort | tr '\n' ' ')"
  echo "# Java/Maven was not re-run (no Java source/migration change in S; not applicable)."
  echo "# temporary worktree $WT will be removed immediately after the zero-external-network scan is written; no log file is generated after that scan."
} >> "$f" 2>&1
ftr "$f" 0

# 8. zero external network verification over EVERY log of this run, generated LAST.
f="$OUT/r34-clean-99-zero-external-network.txt"
SHOWN_99="for every r34-clean-*.txt in $OUT except r34-clean-99-zero-external-network.txt (so including r34-clean-98-final.txt, r34-clean-connections-observed.txt and every test/script log): grep counts for feishu/deepcoin/external hosts, throwaway DB password, test credential sentinels, Authorization/DC-ACCESS/private key/Bearer patterns; grep -ohE 'https?://[A-Za-z0-9._-]+' | sort -u and reject any host except 127.0.0.1/localhost/javadoc.io/docs.pytest.org; verify uniform header/footer fields, HEAD=$S, empty before/after porcelain, required EXIT values; verify connection sampler RESULT PASS and exit 0"
hdr "$f" "r34 clean tree: zero external network verification over ALL logs of this run (written LAST; the only file not scanned is this file itself)" "$SHOWN_99"
bad=0
{
  echo "# scanning all r34-clean-*.txt except this scan file itself"
  scanned=0
  : > "$OUT/.r34-scan-files.tmp"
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
  for t in "$OUT"/r34-clean-*.txt; do
    [ "$t" = "$f" ] && continue
    bit="$(basename "$t")"
    echo "$bit" >> "$OUT/.r34-scan-files.tmp"
    scanned=$((scanned + 1))
    feishu_fail=$(grep -c '飞书发送失败' "$t" || true)
    feishu_host=$(grep -c 'open\.feishu\.cn' "$t" || true)
    deepcoin_host=$(grep -c 'api\.deepcoin\.com' "$t" || true)
    other_external=$(grep -c -E '(gitee\.com|github\.com|binance\.com|okx\.com|binancefuture\.com)' "$t" || true)
    pw=$(grep -c -F -- "$PG_PASSWORD" "$t" || true)
    sentinel=$(grep -c -E '(AC7_SENTINEL|AC7SNAPSHOT|r20-test-key|r20-test-secret-key|r20-test-passphrase)' "$t" || true)
    headers=$(grep -c -E '(DC-ACCESS-|Authorization:|-----BEGIN [A-Z ]*PRIVATE KEY-----|Bearer [A-Za-z0-9._-]{8,})' "$t" || true)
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
    echo "# $bit: feishu_send_failed=$feishu_fail feishu_host=$feishu_host deepcoin_host=$deepcoin_host other_external_host=$other_external pw_lines=$pw test_sentinels=$sentinel header_like=$headers hosts=[$hosts] unexpected_hosts=[$other] uniform_fields=$fields_ok head_matches_S=$head_ok expected_S_line=$expected_s_ok porcelain_before_empty=$before_ok porcelain_after_empty=$after_ok"
    [ "$feishu_fail" -gt 0 ] && bad=1
    [ "$feishu_host" -gt 0 ] && bad=1
    [ "$deepcoin_host" -gt 0 ] && bad=1
    [ "$other_external" -gt 0 ] && bad=1
    [ "$pw" -gt 0 ] && bad=1
    [ "$sentinel" -gt 0 ] && bad=1
    [ "$headers" -gt 0 ] && bad=1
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
  scan_list=$(tr '\n' ' ' < "$OUT/.r34-scan-files.tmp")
  rm -f "$OUT/.r34-scan-files.tmp"
  echo "# files scanned ($scanned): $scan_list"
  echo "# allowed non-loopback host names: javadoc.io and docs.pytest.org only (tool self-help text: Mockito self-attach warning / pytest warnings-summary footer); neither is requested. 127.0.0.1 and localhost are loopback."
  echo "# explicit external host checks performed on every scanned log: open.feishu.cn, api.deepcoin.com, gitee.com, github.com, binance.com, okx.com, binancefuture.com (all counts must be 0 above)."
  samp="$OUT/r34-clean-connections-observed.txt"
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
  for req in r34-clean-00-worktree.txt r34-clean-pg-migrate.txt r34-clean-r34-tests.txt r34-clean-python-unit.txt r34-clean-python-integration.txt r34-clean-python-full.txt r34-clean-ac7-rehearsal.txt r34-clean-connections-observed.txt r34-clean-98-final.txt; do
    if grep -q '^# EXIT=0$' "$OUT/$req"; then
      echo "# required log $req: EXIT=0 OK"
    else
      echo "# required log $req: EXIT=0 missing/nonzero: FAIL"; bad=1
    fi
  done
  if grep -q '^# EXIT=1$' "$OUT/r34-clean-ac7-preflight-unconfigured.txt"; then
    echo "# required log r34-clean-ac7-preflight-unconfigured.txt: EXIT=1 as expected (unconfigured preflight must be non-zero) OK"
  else
    echo "# required log r34-clean-ac7-preflight-unconfigured.txt: expected EXIT=1 missing: FAIL"; bad=1
  fi
  echo "# the ONLY file of this run not scanned is this scan file itself: $(basename "$f"). It is generated LAST, after all test and script processes have ended, and contains only the scan output plus its own uniform header/footer. There is no other post-hoc added log; temporary worktree cleanup happens after this file is written and writes no log."
  echo "# RESULT: $([ $bad -eq 0 ] && echo PASS || echo FAIL) (no outbound attempt of the test processes in any log; no external TCP connection attributed to the evidence run; all logs carry uniform fields with HEAD=S and empty before/after porcelain)"
} >> "$f" 2>&1
ftr "$f" "$bad"

# cleanup after scan (no log files written here)
cd "$MAIN" || true
git -C "$MAIN" worktree remove --force "$WT" >/dev/null 2>&1 || rm -rf "$WT"
git -C "$MAIN" worktree prune >/dev/null 2>&1 || true
echo "r34 clean evidence done: $OUT (zero-external-network RESULT: $([ "$bad" -eq 0 ] && echo PASS || echo FAIL), exit $bad)"
exit "$bad"
