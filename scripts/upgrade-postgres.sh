#!/usr/bin/env bash
# Move Caner's database from the old PostgreSQL 16 data directory
# (./data/postgres) to the PostgreSQL 18 service (./data/postgresql).
#
# Usage, from the repository root, with the updated compose files checked out:
#   scripts/upgrade-postgres.sh
#   COMPOSE_FILE=docker-compose.remote.yml scripts/upgrade-postgres.sh
#
# What it does:
#   1. stops the caner and postgres services,
#   2. starts the old cluster in a temporary postgres:16 container and dumps it
#      to ./data/backups/,
#   3. starts the new postgres:18 service (which creates a fresh cluster in
#      ./data/postgresql), restores the dump and compares row counts per table,
#   4. starts all services again.
#
# ./data/postgres is never modified. To roll back, check out the previous
# compose files and run `docker compose up -d`; the old data is still there.
set -euo pipefail

cd "$(dirname "$0")/.."

OLD_DIR="${OLD_PGDATA_DIR:-./data/postgres}"
NEW_DIR="${NEW_PGDATA_DIR:-./data/postgresql}"
BACKUP_DIR="${BACKUP_DIR:-./data/backups}"
NEW_IMAGE="${NEW_POSTGRES_IMAGE:-postgres:18-alpine}"
TEMP_CONTAINER="caner-postgres-upgrade-source"

env_value() {
  # Read KEY=value from .env without sourcing it.
  local key="$1" default="$2" value=""
  if [ -f .env ]; then
    value="$(grep -E "^${key}=" .env | tail -n 1 | cut -d= -f2- | tr -d '\r' || true)"
    value="${value%\"}"; value="${value#\"}"
  fi
  printf '%s' "${value:-$default}"
}

PG_USER="$(env_value POSTGRES_USER caner)"
PG_DB="$(env_value POSTGRES_DB caner)"

log() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

abs_path() { mkdir -p "$1" && (cd "$1" && pwd); }

cleanup() { docker rm -f "$TEMP_CONTAINER" >/dev/null 2>&1 || true; }
trap cleanup EXIT

# Counts rows in every table of the public schema: "table|rows" per line.
ROW_COUNT_SQL="SELECT table_name, (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM %I.%I', table_schema, table_name), false, true, '')))[1]::text FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name;"

command -v docker >/dev/null || die "docker is not installed"
docker compose version >/dev/null || die "docker compose is not available"
grep -q "image: postgres:18" "${COMPOSE_FILE:-docker-compose.yml}" \
  || die "${COMPOSE_FILE:-docker-compose.yml} does not use postgres:18 yet; pull the updated compose files first"

OLD_ABS="$(abs_path "$OLD_DIR")"
NEW_ABS="$(abs_path "$NEW_DIR")"
BACKUP_ABS="$(abs_path "$BACKUP_DIR")"

log "Checking the old data directory ($OLD_DIR)"
# The data directory belongs to the container's postgres user, so read it from a container.
OLD_VERSION="$(docker run --rm --entrypoint cat -v "$OLD_ABS:/old:ro" "$NEW_IMAGE" /old/PG_VERSION 2>/dev/null || true)"
[ -n "$OLD_VERSION" ] || die "no PostgreSQL cluster found in $OLD_DIR (nothing to migrate)"
OLD_IMAGE="${OLD_POSTGRES_IMAGE:-postgres:${OLD_VERSION}-alpine}"
echo "Found a PostgreSQL $OLD_VERSION cluster; it will be read with $OLD_IMAGE."

log "Checking that the new data directory ($NEW_DIR) is empty"
if [ -n "$(docker run --rm --entrypoint ls -v "$NEW_ABS:/new:ro" "$NEW_IMAGE" -A /new)" ]; then
  die "$NEW_DIR is not empty. If it only holds an empty cluster created by an earlier
'docker compose up', stop the stack, move it aside (e.g. sudo mv $NEW_DIR $NEW_DIR.unused)
and run this script again."
fi

log "Stopping the caner and postgres services"
docker compose stop caner postgres

log "Starting the old cluster in a temporary container"
cleanup
docker run -d --name "$TEMP_CONTAINER" --network none \
  -e POSTGRES_PASSWORD=unused-existing-cluster \
  -v "$OLD_ABS:/var/lib/postgresql/data" \
  "$OLD_IMAGE" >/dev/null
for _ in $(seq 1 60); do
  docker exec "$TEMP_CONTAINER" pg_isready -U "$PG_USER" -d "$PG_DB" >/dev/null 2>&1 && break
  sleep 1
done
docker exec "$TEMP_CONTAINER" pg_isready -U "$PG_USER" -d "$PG_DB" >/dev/null \
  || { docker logs "$TEMP_CONTAINER" | tail -n 20; die "the old cluster did not start"; }

OLD_COUNTS="$(docker exec "$TEMP_CONTAINER" psql -U "$PG_USER" -d "$PG_DB" -At -c "$ROW_COUNT_SQL")"
DUMP_FILE="$BACKUP_ABS/caner-pg${OLD_VERSION}-$(date +%Y%m%d-%H%M%S).dump"

log "Dumping database '$PG_DB' to $DUMP_FILE"
docker exec "$TEMP_CONTAINER" pg_dump -U "$PG_USER" -d "$PG_DB" --format=custom --no-owner > "$DUMP_FILE"
[ -s "$DUMP_FILE" ] || die "the dump is empty"
docker stop "$TEMP_CONTAINER" >/dev/null
cleanup

log "Starting the PostgreSQL 18 service (creates a fresh cluster in $NEW_DIR)"
docker compose up -d postgres
# Wait for TCP: during first-run initialisation the server only listens on the socket.
for _ in $(seq 1 90); do
  docker compose exec -T postgres pg_isready -h 127.0.0.1 -U "$PG_USER" -d "$PG_DB" >/dev/null 2>&1 && break
  sleep 1
done
docker compose exec -T postgres pg_isready -h 127.0.0.1 -U "$PG_USER" -d "$PG_DB" >/dev/null \
  || { docker compose logs --tail 20 postgres; die "the new postgres service did not become ready"; }

log "Restoring the dump"
docker compose exec -T postgres pg_restore -U "$PG_USER" -d "$PG_DB" \
  --no-owner --role="$PG_USER" --exit-on-error < "$DUMP_FILE"
docker compose exec -T postgres psql -U "$PG_USER" -d "$PG_DB" -q -c "ANALYZE;"

log "Comparing row counts"
NEW_COUNTS="$(docker compose exec -T postgres psql -U "$PG_USER" -d "$PG_DB" -At -c "$ROW_COUNT_SQL")"
echo "${NEW_COUNTS//|/: }"
if [ "$OLD_COUNTS" != "$NEW_COUNTS" ]; then
  diff <(echo "$OLD_COUNTS") <(echo "$NEW_COUNTS") || true
  die "row counts differ; the caner service was left stopped. Old data is untouched in $OLD_DIR."
fi
echo "All tables match."

log "Starting all services"
docker compose up -d

cat <<EOF

Done: PostgreSQL $OLD_VERSION -> $(docker compose exec -T postgres postgres --version | awk '{print $3}')
  new data:  $NEW_DIR
  backup:    $DUMP_FILE
  old data:  $OLD_DIR (unchanged)

Once the app works, remove the old cluster:  sudo rm -rf $OLD_DIR
EOF
