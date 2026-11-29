#!/bin/bash
# Round-13 optional full regression on a throw-away PG16 cluster.
# pg_virtualenv is invoked with -i '--auth=trust' (like the acceptance suite's
# own initdb -A trust), so no password handling is needed.
# Base DB migrated V1-V28 by the real jar/Flyway, then cloned as the test DB.
#
# Archive note: this is the script executed for the round-13 evidence
# (evidence/pytest-full-pg16.txt, 2026-11-26), with one difference only —
# that run wrote the Flyway/Spring log to /tmp/pir13-flyway.log; this
# archived copy writes it next to the script as flyway-migrate.log so it
# does not depend on a fixed temp path.
#
# Run from the repository root with the project venv present:
#   pg_virtualenv -t -v 16 -i '--auth=trust' \
#     bash pir/2026-11-24-001-java-to-python/iterations/013/evidence/full-regression.sh
# The throw-away cluster is created and destroyed by pg_virtualenv itself.
set -eu
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FLYWAY_LOG="$SCRIPT_DIR/flyway-migrate.log"
cd /root/workspace/projects/trade-pulse
echo "pg_virtualenv: PGHOST=$PGHOST PGPORT=$PGPORT PGUSER=$PGUSER"
createdb pir13_base
SPRING_DATASOURCE_URL="jdbc:postgresql://127.0.0.1:${PGPORT}/pir13_base" \
SPRING_DATASOURCE_USERNAME="${PGUSER}" \
SERVER_PORT=0 \
java -jar tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar > "$FLYWAY_LOG" 2>&1 &
JAVA_PID=$!
migrated=0
for i in $(seq 1 180); do
  if grep -E "Successfully applied .* migrations|Migrating schema \"public\" to version 28" "$FLYWAY_LOG" >/dev/null 2>&1; then
    migrated=1
    break
  fi
  if ! kill -0 "$JAVA_PID" 2>/dev/null; then
    break
  fi
  sleep 1
done
echo "flyway-migrated-flag=$migrated"
grep -E "Successfully applied|Migrating schema \"public\" to version (1|28)\b" "$FLYWAY_LOG" | head -5
kill "$JAVA_PID" 2>/dev/null || true
wait "$JAVA_PID" 2>/dev/null || true
if [ "$migrated" != "1" ]; then
  echo "flyway migration did not complete; aborting pytest run"
  exit 3
fi
sleep 2
createdb -T pir13_base pir13_test
cd runtime/python
TRADEPULSE_TEST_PG_DSN="postgresql://${PGUSER}@127.0.0.1:${PGPORT}/pir13_test" \
  env -u PG_DSN .venv/bin/python -B -m pytest -q -ra --tb=line -p no:cacheprovider tests/
rc=$?
echo "pytest-rc=$rc"
exit "$rc"
