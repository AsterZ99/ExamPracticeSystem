#!/usr/bin/env bash
# AC-R11-08: prove the production read-only service probe leaves an isolated
# PostgreSQL instance byte-for-byte unchanged.
#
# ``release_check --phase service`` is the production acceptance probe
# (AUD9-01/AUD10-04): one unauthenticated read, one pure-read admin login,
# the release-identity binding and bounded read-only lists - never a business
# write.  Static tests can pin the request contract; only a real database can
# show that the probe changes nothing.  This drill does that end to end:
#
#   1. create a throwaway network, PostgreSQL container and database;
#   2. start the release backend image against it, so the application
#      lifespan applies Alembic to head and seeds the admin exactly the way a
#      production instance looks;
#   3. clear the forced first-login password change, so the probe exercises
#      the realistic (already-changed) admin;
#   4. snapshot the database with ``pg_dump`` plus per-table row counts;
#   5. run ``release_check --phase service`` against that instance;
#   6. re-snapshot and compare.
#
# The drill is self-contained: it never touches the project's compose
# project, its ``pgdata`` volume or the business database, and it removes
# every container/network it created.  The database name MUST carry an
# isolation marker, exactly like the other destructive-job guards in this
# repository (see ``scripts/seed_parity_fixture.py``).
#
# Usage:
#   RELEASE_COMMIT=$(git rev-parse HEAD) ./scripts/verify_probe_zero_change.sh
#   RELEASE_IMAGE=exampracticesystem-backend:latest \
#     RELEASE_COMMIT=<40-hex> ./scripts/verify_probe_zero_change.sh
#
# Exit codes: 0 the probe was accepted AND the database is unchanged,
# 1 the drill ran but the probe failed or the database changed,
# 3 a guard refused before anything was created.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."

COMMIT="${RELEASE_COMMIT:-}"
IMG="${RELEASE_IMAGE:-exampracticesystem-backend:latest}"
PG_IMAGE="${PROBE_PG_IMAGE:-postgres:16-alpine}"
REPORT_DIR="${PROBE_REPORT_DIR:-release-reports/probe-zero-change}"

NET="${PROBE_NET:-exam-probe-zero-change-net}"
DB_CT="${PROBE_DB_CONTAINER:-exam-probe-zero-change-db}"
API_CT="${PROBE_API_CONTAINER:-exam-probe-zero-change-api}"
DB="${PROBE_DB:-exam_system_probe_zero_change}"
PGUSER="${PROBE_DB_USER:-probe}"
PGPASS="${PROBE_DB_PASSWORD:-probe-only-password}"
SECRET="${PROBE_SECRET_KEY:-probe-only-secret-key-with-at-least-32-characters}"
ADMINPW="${PROBE_ADMIN_PASSWORD:-probe-only-admin-password}"

if [[ ! "$COMMIT" =~ ^[0-9a-f]{40}$ ]]; then
  echo "FAIL-STOP: RELEASE_COMMIT must be a full 40-hex commit (got '${COMMIT}')" >&2
  exit 3
fi
case "$DB" in
  *probe*|*_ci*|*sandbox*|*isolated*|*fixture*|*_test*) ;;
  *)
    echo "FAIL-STOP: refusing to run against database '$DB'; the name must carry an isolation marker (probe/_ci/sandbox/isolated/fixture/_test)" >&2
    exit 3 ;;
esac

DSN="postgresql://$PGUSER:$PGPASS@$DB_CT:5432/$DB"
mkdir -p "$REPORT_DIR"

cleanup() {
  docker rm -f "$API_CT" "$DB_CT" >/dev/null 2>&1
  docker network rm "$NET" >/dev/null 2>&1
}

echo "=== [0/8] reset the drill (own network/containers/database only)"
cleanup
docker network create "$NET" >/dev/null || { echo "FAIL-STOP: cannot create the drill network"; exit 1; }

echo "=== [1/8] start the isolated postgres ($DB on $DB_CT)"
docker run -d --name "$DB_CT" --network "$NET" \
  -e POSTGRES_DB="$DB" -e POSTGRES_USER="$PGUSER" -e POSTGRES_PASSWORD="$PGPASS" \
  "$PG_IMAGE" >/dev/null || { cleanup; exit 1; }

ready=0
for _ in $(seq 1 90); do
  if docker exec "$DB_CT" pg_isready -U "$PGUSER" -d "$DB" >/dev/null 2>&1; then ready=1; break; fi
  sleep 1
done
if [ "$ready" != 1 ]; then
  echo "FAIL-STOP: postgres never became ready"; docker logs "$DB_CT" 2>&1 | tail -30; cleanup; exit 1
fi
echo "      postgres ready"

echo "=== [2/8] start the backend (lifespan applies Alembic head + seeds the admin)"
docker run -d --name "$API_CT" --network "$NET" \
  -e DATABASE_URL="$DSN" -e SECRET_KEY="$SECRET" -e ADMIN_PASSWORD="$ADMINPW" \
  -e STATISTICS_FACT_WRITES=false -e STATISTICS_FACT_READS=false \
  "$IMG" >/dev/null || { cleanup; exit 1; }

serving=0
for _ in $(seq 1 150); do
  if docker exec "$API_CT" python -c $'import urllib.request, urllib.error\n\ntry:\n    urllib.request.urlopen("http://127.0.0.1:8000/api/v1/questions", timeout=3)\n    raise SystemExit(1)\nexcept urllib.error.HTTPError as exc:\n    raise SystemExit(0 if exc.code == 401 else 1)\nexcept Exception:\n    raise SystemExit(1)\n' >/dev/null 2>&1; then serving=1; break; fi
  sleep 1
done
if [ "$serving" != 1 ]; then
  echo "FAIL-STOP: the API never answered 401 on /questions"
  docker logs "$API_CT" 2>&1 | tail -40
  cleanup
  exit 1
fi
echo "      API answering (401 on the unauthenticated read)"

echo "=== [3/8] clear the forced password change (simulate a production admin)"
docker exec "$DB_CT" psql -U "$PGUSER" -d "$DB" -At \
  -c "update users set must_change_password = false where username = 'admin'" >/dev/null || { cleanup; exit 1; }
echo "      revision: $(docker exec "$DB_CT" psql -U "$PGUSER" -d "$DB" -At -c 'select version_num from alembic_version')"
echo "      admin rows: $(docker exec "$DB_CT" psql -U "$PGUSER" -d "$DB" -At -c "select count(*) from users where username='admin'")"

snapshot() {
  local tag="$1"
  docker exec "$DB_CT" pg_dump -U "$PGUSER" -d "$DB" --no-owner --no-privileges \
    > "$REPORT_DIR/$tag.sql" 2>"$REPORT_DIR/$tag.err"
  # PostgreSQL 16.10+ writes a random per-run \restrict / \unrestrict session
  # token into plain dumps; it is a dump artifact, not database content.
  grep -v -E '^\\(un)?restrict ' "$REPORT_DIR/$tag.sql" > "$REPORT_DIR/$tag.norm"
  docker exec "$DB_CT" psql -U "$PGUSER" -d "$DB" -At -c \
    "select table_name || '=' || (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text from information_schema.tables where table_schema='public' and table_type='BASE TABLE' order by table_name" \
    > "$REPORT_DIR/$tag.counts" 2>/dev/null
}

echo "=== [4/8] snapshot BEFORE (pg_dump + per-table row counts)"
snapshot before
echo "      pg_dump: $(wc -c < "$REPORT_DIR/before.sql") bytes"
echo "      tables : $(tr '\n' ' ' < "$REPORT_DIR/before.counts")"

echo "=== [5/8] run the production read-only service probe"
docker run --rm --network "$NET" \
  -e DATABASE_URL="$DSN" -e SECRET_KEY="$SECRET" -e ADMIN_PASSWORD="$ADMINPW" \
  -e RELEASE_BUILD_COMMIT="$COMMIT" \
  "$IMG" uv run --no-sync python scripts/release_check.py \
    --phase service --expect-database "$DB" --build-commit "$COMMIT" \
    --base-url "http://$API_CT:8000/api/v1" \
    > "$REPORT_DIR/probe.json" 2>"$REPORT_DIR/probe.err"
PROBE_EXIT=$?
echo "      probe exit code: $PROBE_EXIT (0 = accepted)"
head -c 400 "$REPORT_DIR/probe.json"; echo
[ "$PROBE_EXIT" = 0 ] || { echo "--- probe stderr ---"; tail -30 "$REPORT_DIR/probe.err"; }

echo "=== [6/8] snapshot AFTER"
snapshot after
echo "      pg_dump: $(wc -c < "$REPORT_DIR/after.sql") bytes"
echo "      tables : $(tr '\n' ' ' < "$REPORT_DIR/after.counts")"

echo "=== [7/8] compare"
DIFF_EXIT=0
if cmp -s "$REPORT_DIR/before.norm" "$REPORT_DIR/after.norm"; then
  echo "      pg_dump identical: YES (after dropping the random \\restrict session token)"
else
  DIFF_EXIT=1
  echo "      pg_dump identical: NO"
  diff "$REPORT_DIR/before.norm" "$REPORT_DIR/after.norm" | head -40
fi
if cmp -s "$REPORT_DIR/before.counts" "$REPORT_DIR/after.counts"; then
  echo "      row counts identical: YES"
else
  DIFF_EXIT=1
  echo "      row counts identical: NO"
  diff "$REPORT_DIR/before.counts" "$REPORT_DIR/after.counts" | head -20
fi

echo "=== [8/8] teardown"
docker logs "$API_CT" > "$REPORT_DIR/api.log" 2>&1
cleanup

if [ "$PROBE_EXIT" = 0 ] && [ "$DIFF_EXIT" = 0 ]; then
  echo "DRILL_RESULT=PASS probe accepted AND the database is byte-identical before/after"
  exit 0
fi
echo "DRILL_RESULT=FAIL probe_exit=$PROBE_EXIT diff_exit=$DIFF_EXIT"
exit 1
