#!/usr/bin/env bash
# r30 step 4b re-run (B self-verification). Lives outside the repository.
# The first execution (r30-clean-executor-role.txt, EXIT=3) applied the role script to the Python evidence
# database `tradepulse_r30_clean`. The script contains `GRANT CONNECT ON DATABASE tradepulse`, the name of the
# application database in a deployment, so psql stopped there with ON_ERROR_STOP and no grant was applied.
# The script is unchanged and correct for its target; the Java migration smoke test uses a Testcontainers
# database named `tradepulse` for the same reason. This re-run uses a throwaway database named `tradepulse`.
set -u
S=12fee0db24b1a310d308921e87c76edaffe6280a
WT=/tmp/r30-clean
OUT=/tmp/r30/evidence
PG_CONTAINER=tradepulse-r30-py-pg-role
PG_DB=tradepulse
PG_PASSWORD="$(openssl rand -hex 12)"   # throwaway password of a local container; never written to any log
cd "$WT" || exit 2
stamp() { date +%FT%T%:z; }
porcelain() { git status --porcelain | tr '\n' ';'; }
f="$OUT/r30-clean-executor-role-2.txt"
{
  echo "# r30 clean tree: step 4b re-run - runtime executor role script applied unmodified with psql to an isolated database named 'tradepulse', then privilege assertions (F-75)"
  echo "# started $(stamp)"
  echo "# git rev-parse HEAD: $(git rev-parse HEAD)"
  echo "# expected source commit S: $S"
  echo "# git status --porcelain (before): [$(porcelain)]"
  echo "# why a re-run: r30-clean-executor-role.txt stopped at the script line 'GRANT CONNECT ON DATABASE tradepulse' because the Python evidence database is named tradepulse_r30_clean; this step uses the database name the script targets. The script file is the one of S, unmodified."
  echo "# script sha256: $(sha256sum tradepulse-bootstrap/scripts/create_runtime_executor_role.sql | cut -d' ' -f1)"
  echo "# container: $PG_CONTAINER postgres:16-alpine, published on 127.0.0.1 with a host port assigned by Docker (printed below), db $PG_DB (test-only credentials; password is a random throwaway value, redacted here)"
  echo "# cmd (1): docker rm -f $PG_CONTAINER"
  echo "# cmd (2): docker run -d --name $PG_CONTAINER -e POSTGRES_PASSWORD=<redacted test-only password> -p 127.0.0.1::5432 postgres:16-alpine"
  echo "# cmd (3): PG_PORT=\$(docker port $PG_CONTAINER 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)\$/\1/')"
  echo "# cmd (4): for i in \$(seq 1 60); do docker exec $PG_CONTAINER pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done"
  echo "# cmd (5): docker exec $PG_CONTAINER psql -U postgres -c \"CREATE DATABASE $PG_DB\""
  echo "# cmd (6): for m in \$(ls tradepulse-bootstrap/src/main/resources/db/migration/ | sort -V); do docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -q -f - < tradepulse-bootstrap/src/main/resources/db/migration/\$m; done   (one 'applied <file>' line per migration; a failure prints 'FAILED <file>' and stops with EXIT=1)"
  echo "# cmd (7): docker exec -i $PG_CONTAINER psql -v ON_ERROR_STOP=1 -U postgres -d $PG_DB -q -f - < tradepulse-bootstrap/scripts/create_runtime_executor_role.sql   (the unmodified script of S; any error stops the run)"
  echo "# cmd (8): docker exec $PG_CONTAINER psql -U postgres -d $PG_DB -Atc \"select 'table insert=' || has_table_privilege('runtime_executor','<table>','INSERT') || ' select=' || ... || ' update=' || ... || ' delete=' || ... from unnest(array['position_protections','protection_legs','protection_actions','protection_events']) as t(table)\""
  docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
  if ! docker run -d --name "$PG_CONTAINER" -e POSTGRES_PASSWORD="$PG_PASSWORD" -p 127.0.0.1::5432 postgres:16-alpine >/dev/null; then
    echo "# EXIT=1 (docker run failed; the run is stopped here)"; docker rm -f "$PG_CONTAINER" >/dev/null 2>&1; exit 1
  fi
  PG_PORT="$(docker port "$PG_CONTAINER" 5432/tcp | head -1 | sed -E 's/.*:([0-9]+)$/\1/')"
  echo "# host port assigned by Docker: $PG_PORT (bound on 127.0.0.1)"
  pg_ready=0
  for i in $(seq 1 60); do
    if docker exec "$PG_CONTAINER" pg_isready -U postgres >/dev/null 2>&1; then pg_ready=1; break; fi
    sleep 1
  done
  if [ "$pg_ready" -ne 1 ]; then
    echo "# EXIT=1 (postgresql not ready after 60 s; the run is stopped here)"; docker rm -f "$PG_CONTAINER" >/dev/null 2>&1; exit 1
  fi
  docker exec "$PG_CONTAINER" psql -U postgres -c "CREATE DATABASE $PG_DB"
  mrc=0
  mapplied=0
  for m in $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | sort -V); do
    if docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/src/main/resources/db/migration/$m" >/dev/null 2>"$OUT/.migrate-err.tmp"; then
      mapplied=$((mapplied+1))
    else
      echo "FAILED $m"; cat "$OUT/.migrate-err.tmp"; mrc=1; break
    fi
  done
  echo "# migrations applied: $mapplied of $(ls "$WT/tradepulse-bootstrap/src/main/resources/db/migration/" | grep -c '^V') (EXIT=$mrc)"
  echo "# tables: $(docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "select count(*) from information_schema.tables where table_schema='public'")"
  echo "# step (7): applying the unmodified role script with ON_ERROR_STOP=1 (psql -q prints nothing on success):"
  rrc=0
  docker exec -i "$PG_CONTAINER" psql -v ON_ERROR_STOP=1 -U postgres -d "$PG_DB" -q -f - < "$WT/tradepulse-bootstrap/scripts/create_runtime_executor_role.sql" || rrc=$?
  echo "# role script EXIT=$rrc"
  echo "# step (8): privileges of runtime_executor after the script (1 = granted, 0 = not granted):"
  docker exec "$PG_CONTAINER" psql -U postgres -d "$PG_DB" -Atc "
select t.tab || ' insert=' || has_table_privilege('runtime_executor', t.tab, 'INSERT')
          || ' select=' || has_table_privilege('runtime_executor', t.tab, 'SELECT')
          || ' update=' || has_table_privilege('runtime_executor', t.tab, 'UPDATE')
          || ' delete=' || has_table_privilege('runtime_executor', t.tab, 'DELETE')
from unnest(array['position_protections','protection_legs','protection_actions','protection_events']) as t(tab);
select 'role login=' || rolcanlogin || ' superuser=' || rolsuper || ' createrole=' || rolcreaterole from pg_roles where rolname='runtime_executor';
select 'normal path still granted: orders select=' || has_table_privilege('runtime_executor','orders','SELECT')
    || ' orders update=' || has_table_privilege('runtime_executor','orders','UPDATE')
    || ' positions update=' || has_table_privilege('runtime_executor','positions','UPDATE')
    || ' order_submit_intents update=' || has_table_privilege('runtime_executor','order_submit_intents','UPDATE')
    || ' trade_tasks select=' || has_table_privilege('runtime_executor','trade_tasks','SELECT')
    || ' strategy_allocations select=' || has_table_privilege('runtime_executor','strategy_allocations','SELECT')
    || ' strategy_allocations update=' || has_table_privilege('runtime_executor','strategy_allocations','UPDATE');" || rrc=$?
  echo "# expected: position_protections insert=0 select=1 update=1 delete=0; protection_legs / protection_actions insert=1 select=1 update=1 delete=0; protection_events insert=1 select=1 update=0 delete=0; role login=1 superuser=0 createrole=0; strategy_allocations update=0; all other 'normal path' values 1"
  echo "# outbound signs in this log: feishu_send_failed=$(grep -c '飞书发送失败' "$f") feishu_public_host=$(grep -c 'open\.feishu\.cn' "$f") hosts=[$(grep -ohE 'https?://[A-Za-z0-9._-]+' "$f" | sed -E 's#^https?://##' | sort -u | tr '\n' ' ')]"
  echo "# EXIT=$rrc"
  echo "# git status --porcelain (after): [$(porcelain)]"
  echo "# finished $(stamp)"
} >> "$f" 2>&1
rm -f "$OUT/.migrate-err.tmp"
docker rm -f "$PG_CONTAINER" >/dev/null 2>&1
echo "executor role re-run done"
