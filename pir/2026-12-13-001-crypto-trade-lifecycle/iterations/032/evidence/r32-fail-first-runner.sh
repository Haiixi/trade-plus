#!/usr/bin/env bash
# r32 fail-first evidence runner (B self-verification). Lives with the r32 evidence scripts.
#
# Usage:
#   r32-fail-first-runner.sh <S> <BASE> <pytest-node-or-selection> [...]
#   r32-fail-first-runner.sh <S> -    <pytest-node-or-selection> [...]   # BASE derived as $(git -C MAIN rev-parse "$S^")
#   r32-fail-first-runner.sh <S> <pytest-node-or-selection> [...]        # if arg 2 is not a valid commit, BASE is derived
#
# Runs the user-selected pytest selection of S test files against the PRODUCTION CODE of the baseline
# commit BASE inside a detached worktree, with only S's Python test files copied over unchanged (each
# SHA-256 recorded in every log). Production code proof: `git diff --stat HEAD -- <PROD>` is empty.
# Worktree porcelain is NOT empty by design: it lists exactly the overlaid test files whose content
# differs from BASE (unchanged overlay files are identical and not listed); this is stated in every log.
# Zero external network: all endpoints are loopback; the one throwaway PG container is local and its
# random password is never printed. Expected pytest failures are recorded as-is (non-zero EXIT does not
# abort the script). Every log carries uniform header/footer fields; the zero-external-network scan is
# generated LAST and covers all r32-fail-first-*.txt except itself.
#
# Selection handling: a leading `runtime/python/` is stripped from each selection arg (pytest runs with
# cwd <worktree>/runtime/python). Example:
#   r32-fail-first-runner.sh 12fee0db... - runtime/python/tests/test_protection_integration.py::test_xxx
#
# Environment:
#   R32_OUT      output directory (default: directory containing this script, i.e. the evidence dir)
#   R32_MAIN     main checkout (default: /root/workspace/projects/trade-pulse)
#   R32_BASE_WT  detached worktree path for BASE (default: /tmp/r32-base)
set -u
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MAIN="${R32_MAIN:-/root/workspace/projects/trade-pulse}"
WT="${R32_BASE_WT:-/tmp/r32-base}"
OUT="${R32_OUT:-$SCRIPT_DIR}"
PY="$MAIN/runtime/python/.venv/bin/python"
SAMPLER_PY="$SCRIPT_DIR/r32-conn-sampler.py"
PG_CONTAINER=tradepulse-r32-base-pg
PG_DB=tradepulse
PG_PORT=""
PG_PASSWORD="$(openssl rand -hex 12)"   # throwaway password of a local container; never written to any log
PROD='tradepulse-bootstrap/src/main runtime/python/tradepulse_runtime scripts docs'
OVERLAY_SUMMARY=""

usage() {
  echo "usage: $0 <S> [<BASE>|-|auto] <pytest-node-or-selection> [...]" >&2
  exit 2
}
[ $# -ge 1 ] || usage
S_RAW="$1"; shift
[ $# -ge 1 ] || usage
S="$(git -C "$MAIN" rev-parse --verify "${S_RAW}^{commit}" 2>/dev/null)" || { echo "cannot resolve source commit S: $S_RAW" >&2; exit 2; }

BASE_INPUT=""
case "$1" in
  -|auto) shift ;;
  *)
    if git -C "$MAIN" rev-parse --verify -q "${1}^{commit}" >/dev/null 2>&1; then
      BASE_INPUT="$1"; shift
    elif printf '%s' "$1" | grep -Eq '^[0-9a-fA-F]{7,40}$'; then
      echo "cannot resolve baseline commit: $1" >&2; exit 2
    fi
    ;;
esac
[ $# -ge 1 ] || usage
if [ -n "$BASE_INPUT" ]; then
  BASE="$(git -C "$MAIN" rev-parse --verify "${BASE_INPUT}^{commit}" 2>/dev/null)" || { echo "cannot resolve baseline commit: $BASE_INPUT" >&2; exit 2; }
else
  BASE="$(git -C "$MAIN" rev-parse --verify "${S}^" 2>/dev/null)" || { echo "cannot derive baseline as S^" >&2; exit 2; }
fi

SEL=()
for arg in "$@"; do
  case "$arg" in
    runtime/python/*) SEL+=("${arg#runtime/python/}") ;;
    *) SEL+=("$arg") ;;
  esac
done
SEL_SHOWN=""
for a in "${SEL[@]}"; do
  if [ -n "$SEL_SHOWN" ]; then SEL_SHOWN="$SEL_SHOWN "; fi
  SEL_SHOWN="${SEL_SHOWN}${a}"
done

mkdir -p "$OUT"
[ -x "$PY" ] || { echo "python interpreter not found: $PY" >&2; exit 2; }
[ -f "$SAMPLER_PY" ] || { echo "connection sampler not found: $SAMPLER_PY" >&2; exit 2; }

# 0. baseline worktree + Python test files overlaid unchanged from S
git -C "$MAIN" worktree remove --force "$WT" >/dev/null 2>&1
rm -rf "$WT"
rm -f "$OUT"/r32-fail-first-*.txt "$OUT"/.r32-base-sampler.stop "$OUT"/.r32-base-migrate-err.tmp "$OUT"/.r32-scan-files.tmp
git -C "$MAIN" worktree add --detach "$WT" "$BASE" >/dev/null 2>&1 || { echo "cannot create baseline worktree at BASE"; exit 2; }

OVERLAY=()
add_overlay() {
  local p="$1" i
  for ((i = 0; i < ${#OVERLAY[@]}; i++)); do
    if [ "${OVERLAY[$i]}" = "$p" ]; then return 0; fi
  done
  if git -C "$MAIN" cat-file -e "$S:$p" 2>/dev/null; then
    OVERLAY+=("$p")
  fi
}
add_overlay runtime/python/tests/test_protection_integration.py
add_overlay runtime/python/tests/test_protection_executor_unit.py
while IFS= read -r p; do
  [ -n "$p" ] || continue
  add_overlay "$p"
done < <(git -C "$MAIN" diff --name-only "$BASE" "$S" -- runtime/python/tests | sort)
for arg in "${SEL[@]}"; do
  a="$arg"
  case "$a" in ./tests/*) a="${a#./}" ;; esac
  case "$a" in
    tests/*.py|tests/*.py::*)
      add_overlay "runtime/python/${a%%::*}"
      ;;
  esac
done
for p in "${OVERLAY[@]}"; do
  mkdir -p "$WT/$(dirname "$p")"
  git -C "$MAIN" show "$S:$p" > "$WT/$p" || { echo "cannot overlay $p from S"; exit 2; }
  h="$(sha256sum "$WT/$p" | cut -d' ' -f1)"
  if [ -n "$OVERLAY_SUMMARY" ]; then OVERLAY_SUMMARY="$OVERLAY_SUMMARY; "; fi
  OVERLAY_SUMMARY="${OVERLAY_SUMMARY}${p}|sha256=${h}"
done
OVERLAY_PATHS_SHOWN="${OVERLAY[*]}"

MV="$MAIN/runtime/python/.venv"
mkdir -p "$WT/runtime/python/.venv"
for e in bin lib lib64 pyvenv.cfg include share; do
  [ -e "$MV/$e" ] && ln -sfn "$MV/$e" "$WT/runtime/python/.venv/$e"
done
if [ -d "$MAIN/apps/web/node_modules" ]; then ln -sfn "$MAIN/apps/web/node_modules" "$WT/apps/web/node_modules"; fi
rm -rf "$WT/tradepulse-bootstrap/target"
cd "$WT" || exit 2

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
    echo "# expected baseline BASE: $BASE"
    echo "# expected source commit S: $S (test files overlaid from S; production code is the untouched BASE)"
    echo "# overlaid test files from S (path | sha256): $OVERLAY_SUMMARY"
    echo "# worktree: $WT (detached; created with: git worktree add --detach $WT $BASE)"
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

# 1. proof of the baseline worktree (HEAD=BASE, S Python tests overlaid, production identical to BASE)
f="$OUT/r32-fail-first-00-baseline-worktree.txt"
SHOWN_00="setup: git -C $MAIN worktree remove --force $WT; rm -rf $WT; rm -f $OUT/r32-fail-first-*.txt; git -C $MAIN worktree add --detach $WT $BASE; overlay: for p in $OVERLAY_PATHS_SHOWN: git -C $MAIN show $S:\$p > $WT/\$p; toolchain: mkdir -p $WT/runtime/python/.venv; for e in bin lib lib64 pyvenv.cfg include share; do ln -sfn $MAIN/runtime/python/.venv/\$e $WT/runtime/python/.venv/\$e; done; ln -sfn $MAIN/apps/web/node_modules $WT/apps/web/node_modules (if present); rm -rf $WT/tradepulse-bootstrap/target; proof: git rev-parse HEAD; git status --porcelain; git log -1 --format='%H %cI %s'; git -C $MAIN rev-parse $S^; git diff --stat HEAD -- $PROD; git -C $MAIN diff --stat $BASE $S -- tradepulse-bootstrap/src/main/resources/db/migration; sha256sum $WT/<overlaid file>; (cd $WT/runtime/python && $PY -c \"import tradepulse_runtime; print('#   tradepulse_runtime from', tradepulse_runtime.__file__)\")"
hdr "$f" "r32 fail-first: baseline worktree proof (S Python test files on BASE production code)" "$SHOWN_00"
rc=0
{
  echo "# commit (baseline): $(git log -1 --format='%H %cI %s')"
  echo "# parent of S: $(git -C "$MAIN" rev-parse "$S^") (expected BASE: $BASE)"
  if [ "$(head_actual)" = "$BASE" ]; then
    echo "# HEAD equals expected baseline BASE: yes"
  else
    echo "# HEAD equals expected baseline BASE: NO (actual $(head_actual))"; rc=1
  fi
  echo "# overlaid test files (path | sha256 of the content taken from S):"
  for p in "${OVERLAY[@]}"; do echo "#   $p | $(sha256sum "$WT/$p" | cut -d' ' -f1)"; done
  echo "# proof that production code is the untouched baseline - git diff --stat HEAD -- $PROD:"
  prod_diff="$(git diff --stat HEAD -- $PROD | tr '\n' ';')"
  echo "#   [$prod_diff]"
  if [ -n "$prod_diff" ]; then
    echo "#   production diff is NOT empty -> fail-first baseline invalid"; rc=1
  else
    echo "#   (empty brackets = no production file differs from the baseline)"
  fi
  echo "# db/migration identical between baseline and S: [$(git -C "$MAIN" diff --stat "$BASE" "$S" -- tradepulse-bootstrap/src/main/resources/db/migration | tr '\n' ';')] (empty = identical)"
  echo "# porcelain entries (NOT empty by design: exactly the overlaid test files whose content differs from BASE; overlaid files identical to BASE are not listed; gitignored toolchain links under runtime/python/.venv are not listed):"
  git status --porcelain | sed 's/^/#   /'
  echo "# python used: $PY (interpreter of the main checkout); tradepulse_runtime is imported from this worktree:"
  (cd "$WT/runtime/python" && "$PY" -c "import tradepulse_runtime; print('#   tradepulse_runtime from', tradepulse_runtime.__file__)") || rc=1
} >> "$f" 2>&1
ftr "$f" "$rc"

# 2. TCP connection sampler (observation only; opens no connection of its own): from here until step 5.
#    It attributes established / syn-sent sockets to this run by the cwd of the owning process chain.
SAMP="$OUT/r32-fail-first-connections-observed.txt"
STOP_FILE="$OUT/.r32-base-sampler.stop"
rm -f "$STOP_FILE" "$SAMP"
R32_SAMPLER_LABEL="r32 fail-first (baseline production code + S test files)" R32_EXPECTED_S="$S" R32_SAMPLER_EXPECTED_BASE="$BASE" R32_SAMPLER_OVERLAY="$OVERLAY_SUMMARY" "$PY" "$SAMPLER_PY" "$WT" "$SAMP" "$STOP_FILE" 1 &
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

# 3. throwaway isolated PostgreSQL for the Python selection: DB name `tradepulse`, V1..V72 migrations,
#    then the unmodified role script (baseline worktree) so role assertions/tests do not fail for setup reasons.
f="$OUT/r32-fail-first-pg-migrate.txt"
PG_CMD_SHOWN="docker rm -f $PG_CONTAINER; docker run -d --name $PG_CONTAINER -e POSTGRES_PASSWORD=<redacted throwaway test-only password> -p 127.0.0.1::5432 postgres:16-alpine; PG_PORT=\$(docker port $PG_CONTAINER 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)\$/\1/'); for i in \$(seq 1 60); do docker exec $PG_CONTAINER pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done; docker exec $PG_CONTAINER psql -U postgres -c \"CREATE DATABASE $PG_DB\"; ls tradepulse-bootstrap/src/main/resources/db/migration/ | grep -c '^V'; for m in \$(ls tradepulse-bootstrap/src/main/resources/db/migration/ | sort -V); do docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -q -f - < tradepulse-bootstrap/src/main/resources/db/migration/\$m; done; docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -q -f - < tradepulse-bootstrap/scripts/create_runtime_executor_role.sql; docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc \"select count(*) from information_schema.tables where table_schema='public'\"; rm -f $OUT/.r32-base-migrate-err.tmp"
hdr "$f" "r32 fail-first: isolated PostgreSQL for the Python selection (throwaway; database named $PG_DB; migrations and role script from the baseline worktree; password is a random throwaway value and is never printed)" "$PG_CMD_SHOWN"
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
        if docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/src/main/resources/db/migration/$m" >/dev/null 2>"$OUT/.r32-base-migrate-err.tmp"; then
          echo "applied $m"
          applied=$((applied + 1))
        else
          echo "FAILED $m"; cat "$OUT/.r32-base-migrate-err.tmp"; pg_rc=1; break
        fi
      done
      if [ "$pg_rc" -eq 0 ]; then
        echo "# migrations applied: $applied of $total_migs"
        echo "# applying role script (baseline worktree, unmodified): docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -q -f - < $WT/tradepulse-bootstrap/scripts/create_runtime_executor_role.sql"
        if docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/scripts/create_runtime_executor_role.sql"; then
          echo "# role script applied: EXIT=0"
        else
          echo "# role script FAILED"; pg_rc=1
        fi
      fi
      if [ "$pg_rc" -eq 0 ]; then
        echo "# tables: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from information_schema.tables where table_schema='public'")"
      fi
    fi
  fi
  rm -f "$OUT/.r32-base-migrate-err.tmp"
} >> "$f" 2>&1
if [ "$pg_rc" -ne 0 ]; then
  echo "# cleanup after step failure: docker rm -f $PG_CONTAINER" >> "$f" 2>&1
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
fi
ftr "$f" "$pg_rc"
if [ "$pg_rc" -ne 0 ]; then
  echo "fail-first postgres step failed (EXIT=$pg_rc); stopping the runner" >&2
  exit 1
fi
export PG_DSN="postgresql://postgres:$PG_PASSWORD@127.0.0.1:$PG_PORT/$PG_DB"

# 4. the user-selected pytest selection of S test files on BASE production code (expected to fail;
#    the non-zero pytest exit code is recorded as-is and does NOT abort the script)
cd "$WT/runtime/python" || exit 2
ENV_DSN_SHOWN="env PG_DSN=postgresql://postgres:<redacted throwaway DB password>@127.0.0.1:$PG_PORT/$PG_DB"
f="$OUT/r32-fail-first-python.txt"
SHOWN_PY="$ENV_DSN_SHOWN $PY -m pytest -q -rfEp -p no:cacheprovider $SEL_SHOWN (cwd $WT/runtime/python; expected failures on BASE production code; pytest exit code recorded as-is and runner continues)"
hdr "$f" "r32 fail-first: user-selected pytest selection of S tests on BASE production code (expected failures; real isolated PostgreSQL + loopback fakes)" "$SHOWN_PY"
"$PY" -m pytest -q -rfEp -p no:cacheprovider "${SEL[@]}" >> "$f" 2>&1
PYTEST_RC=$?
ftr "$f" "$PYTEST_RC"
cd "$WT" || exit 2

# 5. stop the connection sampler (it writes r32-fail-first-connections-observed.txt with its own
#    uniform header/footer fields and the sampler RESULT line)
touch "$STOP_FILE"
wait "$SAMPLER" 2>/dev/null
SAMPLER_RC=$?
SAMPLER_STOPPED=1
rm -f "$STOP_FILE"

# remove the throwaway PostgreSQL container now; recorded in 98-final
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
DOCKER_CLEAN_RC=$?

# 6. final state / summary log, written BEFORE the zero-external-network scan so that it is scanned
f="$OUT/r32-fail-first-98-final.txt"
SHOWN_98="git rev-parse HEAD; git status --porcelain; git log -1 --format='%H %cI %s'; git log -1 --format='%P'; docker rm -f $PG_CONTAINER; for each r32-fail-first-*.txt except r32-fail-first-98-final.txt and r32-fail-first-99-zero-external-network.txt: grep -H '^# EXIT=' <file>; grep -hE '^FAILED |^PASSED |^ERROR ' $OUT/r32-fail-first-python.txt; grep -hE '^=+ .* (failed|passed|error).* =+$' $OUT/r32-fail-first-python.txt; ls $OUT/r32-fail-first-*.txt"
hdr "$f" "r32 fail-first: final state and results summary (written BEFORE the zero-external-network scan and included in it)" "$SHOWN_98"
{
  echo "# commit (baseline): $(git log -1 --format='%H %cI %s')"
  echo "# parent of S: $(git -C "$MAIN" rev-parse "$S^")"
  echo "# normalized pytest selection: $SEL_SHOWN"
  echo "# Python pytest process exit code: $PYTEST_RC (expected non-zero on BASE production code; recorded as-is; runner continued)"
  echo "# connection sampler process exit code: $SAMPLER_RC"
  echo "# cleanup: docker rm -f $PG_CONTAINER -> exit $DOCKER_CLEAN_RC (temporary PostgreSQL container removed before this file was written)"
  echo "# EXIT codes of every log written before this file (this file and r32-fail-first-99-zero-external-network.txt excluded):"
  for t in "$OUT"/r32-fail-first-*.txt; do
    b="$(basename "$t")"
    [ "$b" = "r32-fail-first-98-final.txt" ] && continue
    [ "$b" = "r32-fail-first-99-zero-external-network.txt" ] && continue
    grep -H '^# EXIT=' "$t" | sed 's/^/#   /' || true
  done
  echo "# Python summary line:"
  grep -hE '^=+ .* (failed|passed|error).* =+$|^[0-9]+ (failed|passed)' "$OUT/r32-fail-first-python.txt" | sed 's/^/#   /' || true
  echo "# Python outcome per module (FAILED / PASSED / ERROR lines of the short summary):"
  grep -hE '^(FAILED|PASSED|ERROR) ' "$OUT/r32-fail-first-python.txt" | sed -E 's/^(FAILED|PASSED|ERROR) //; s/::.*//' | sort | uniq -c | sed 's/^/#   /' || true
  echo "# Python failing/erroring tests:"
  grep -hE '^(FAILED|ERROR) ' "$OUT/r32-fail-first-python.txt" | cut -c1-200 | sed 's/^/#   /' || true
  echo "# Python passing tests (expected to pass on the baseline; explained in the report):"
  grep -hE '^PASSED ' "$OUT/r32-fail-first-python.txt" | cut -c1-200 | sed 's/^/#   /' || true
  echo "# logs present at this point: $(for t in "$OUT"/r32-fail-first-*.txt; do basename "$t"; done | sort | tr '\n' ' ')"
  echo "# temporary worktree $WT will be removed immediately after the zero-external-network scan is written; no log file is generated after that scan."
} >> "$f" 2>&1
ftr "$f" 0

# 7. zero external network scan over EVERY fail-first log (same rules as the clean runner), generated LAST.
f="$OUT/r32-fail-first-99-zero-external-network.txt"
SHOWN_99="for every r32-fail-first-*.txt in $OUT except this scan file itself (so including r32-fail-first-98-final.txt, r32-fail-first-connections-observed.txt, r32-fail-first-pg-migrate.txt and r32-fail-first-python.txt): grep -c '飞书发送失败' <file>; grep -c 'open\.feishu\.cn' <file>; grep -c -F -- '<redacted throwaway DB password>' <file> (count only; value never printed); grep -ohE 'https?://[A-Za-z0-9._-]+' <file> | sed -E 's#^https?://##' | sort -u (unexpected hosts = grep -v -E '^(127\.0\.0\.1|localhost|javadoc\.io|docs\.pytest\.org)$'); grep -n -E 'https?://(javadoc\.io|docs\.pytest\.org)' <file> (print allowed non-loopback tool self-help hit lines); check uniform header/footer fields including expected baseline BASE, expected S and overlaid test files from S; check actual HEAD=$BASE; check before/after porcelain equal, non-empty and equal to the current overlay-only porcelain; check the 00 log production-diff bracket is empty; grep -E '^# (samples|sockets owned|RESULT)' $OUT/r32-fail-first-connections-observed.txt; grep -q '^# RESULT: PASS' $OUT/r32-fail-first-connections-observed.txt; check sampler exit code == 0; check pytest exit code != 0 and at least one FAILED/ERROR line in the pytest log; check required setup/pg/98 logs EXIT=0"
hdr "$f" "r32 fail-first: zero external network verification over ALL fail-first logs (written LAST; the only file not scanned is this file itself)" "$SHOWN_99"
bad=0
{
  echo "# scanning all r32-fail-first-*.txt except this scan file itself"
  cur_porcelain="$(porcelain)"
  echo "# current worktree porcelain (overlay-only, NOT empty by design): [$cur_porcelain]"
  if [ -z "$cur_porcelain" ]; then
    echo "# current worktree porcelain is empty (expected non-empty overlaid test diff): FAIL"; bad=1
  fi
  unexpected_porcelain=""
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    p="${line:3}"
    found=no
    for op in "${OVERLAY[@]}"; do [ "$p" = "$op" ] && found=yes; done
    [ "$found" = yes ] || unexpected_porcelain="$unexpected_porcelain $p"
  done < <(git -C "$WT" status --porcelain)
  echo "# current porcelain entries not among the overlaid test files: [${unexpected_porcelain# }]"
  [ -z "${unexpected_porcelain# }" ] || bad=1
  scanned=0
  : > "$OUT/.r32-scan-files.tmp"
  FIELD_RES=(
    '^# started '
    '^# git rev-parse HEAD: '
    '^# expected baseline BASE: '
    '^# expected source commit S: '
    '^# worktree: '
    '^# git status --porcelain \(before\): \['
    '^# cmd: '
    '^# EXIT='
    '^# git status --porcelain \(after\): \['
    '^# finished '
  )
  for t in "$OUT"/r32-fail-first-*.txt; do
    [ "$t" = "$f" ] && continue
    bit="$(basename "$t")"
    echo "$bit" >> "$OUT/.r32-scan-files.tmp"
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
    grep -qF '# overlaid test files from S (path | sha256):' "$t" || missing="$missing[overlaid test files line]"
    grep -qF -- "# overlaid test files from S (path | sha256): $OVERLAY_SUMMARY" "$t" || missing="$missing[overlay summary mismatch]"
    head_line=$(grep -m1 '^# git rev-parse HEAD: ' "$t" | sed 's/^# git rev-parse HEAD: //')
    head_ok=no; [ "$head_line" = "$BASE" ] && head_ok=yes
    base_ok=no; grep -qF -- "# expected baseline BASE: $BASE" "$t" && base_ok=yes
    expected_s_ok=no; grep -qF -- "# expected source commit S: $S" "$t" && expected_s_ok=yes
    before_line=$(grep -m1 '^# git status --porcelain (before): ' "$t")
    after_line=$(grep -m1 '^# git status --porcelain (after): ' "$t")
    before_inner=$(printf '%s\n' "$before_line" | sed -n 's/^# git status --porcelain (before): \[\(.*\)\]$/\1/p')
    after_inner=$(printf '%s\n' "$after_line" | sed -n 's/^# git status --porcelain (after): \[\(.*\)\]$/\1/p')
    porcelain_ok=no
    if [ -n "$before_inner" ] && [ "$before_inner" = "$after_inner" ] && [ "$before_inner" = "$cur_porcelain" ]; then porcelain_ok=yes; fi
    fields_ok=OK; [ -n "$missing" ] && fields_ok="MISSING$missing"
    echo "# $bit: feishu_send_failed=$fs feishu_public_host=$fh throwaway_password_lines=$pw hosts=[$hosts] unexpected_hosts=[$other] uniform_fields=$fields_ok head_matches_BASE=$head_ok expected_BASE_line=$base_ok expected_S_line=$expected_s_ok porcelain_before_after_equals_current_overlay=$porcelain_ok"
    [ "$fs" -gt 0 ] && bad=1
    [ "$fh" -gt 0 ] && bad=1
    [ "$pw" -gt 0 ] && bad=1
    [ -n "$(printf '%s' "$other" | tr -d ' ')" ] && bad=1
    [ -z "$missing" ] || bad=1
    [ "$head_ok" = yes ] || bad=1
    [ "$base_ok" = yes ] || bad=1
    [ "$expected_s_ok" = yes ] || bad=1
    [ "$porcelain_ok" = yes ] || bad=1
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
  scan_list=$(tr '\n' ' ' < "$OUT/.r32-scan-files.tmp")
  rm -f "$OUT/.r32-scan-files.tmp"
  echo "# files scanned ($scanned): $scan_list"
  echo "# allowed non-loopback host names: javadoc.io and docs.pytest.org only (tool self-help text); 127.0.0.1 and localhost are loopback. Any other host name fails the scan."
  if grep -q '^#   \[\]$' "$OUT/r32-fail-first-00-baseline-worktree.txt"; then
    echo "# production-code diff proof in 00-baseline-worktree log is empty ([]): OK"
  else
    echo "# production-code diff proof in 00-baseline-worktree log is missing or non-empty: FAIL"; bad=1
  fi
  samp="$OUT/r32-fail-first-connections-observed.txt"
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
  if [ "${PYTEST_RC:-0}" -ne 0 ]; then
    echo "# fail-first pytest exit code: $PYTEST_RC (non-zero as expected on BASE production code)"
  else
    echo "# fail-first pytest exit code: 0 (expected non-zero for fail-first): FAIL"; bad=1
  fi
  if grep -qE '^(FAILED|ERROR) ' "$OUT/r32-fail-first-python.txt"; then
    echo "# fail-first pytest log contains FAILED/ERROR entries: OK"
  else
    echo "# fail-first pytest log contains no FAILED/ERROR entry (expected failures not demonstrated): FAIL"; bad=1
  fi
  for req in r32-fail-first-00-baseline-worktree.txt r32-fail-first-pg-migrate.txt r32-fail-first-98-final.txt; do
    if grep -q '^# EXIT=0$' "$OUT/$req"; then
      echo "# required log $req: EXIT=0 OK"
    else
      echo "# required log $req: EXIT=0 missing/nonzero: FAIL"; bad=1
    fi
  done
  echo "# the ONLY file of this run not scanned is this scan file itself: $(basename "$f"). It is generated LAST, after all test and script processes have ended, and contains only the scan output plus its own uniform header/footer. There is no other post-hoc added log; temporary worktree cleanup happens after this file is written and writes no log."
  echo "# RESULT: $([ $bad -eq 0 ] && echo PASS || echo FAIL) (no Feishu outbound sign or unexpected host in any fail-first log; no external TCP connection attributed to the fail-first run; production code remains BASE with overlay porcelain only)"
} >> "$f" 2>&1
ftr "$f" "$bad"

# cleanup after the scan log (no log files are written here): remove the temporary worktree
cd "$MAIN" || true
git -C "$MAIN" worktree remove --force "$WT" >/dev/null 2>&1 || rm -rf "$WT"
git -C "$MAIN" worktree prune >/dev/null 2>&1 || true
echo "r32 fail-first evidence done: $OUT (zero-external-network RESULT: $([ "$bad" -eq 0 ] && echo PASS || echo FAIL), exit $bad)"
exit "$bad"
