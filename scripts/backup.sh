#!/usr/bin/env bash
# Backup the exam_system PostgreSQL database.
# Usage:
#   ./scripts/backup.sh                          # Docker mode
#   ./scripts/backup.sh -o mybackup.sql           # custom output path
#   ./scripts/backup.sh --local                   # local PostgreSQL
#   ./scripts/backup.sh --local -U myuser -d exam_system

set -euo pipefail

OUTPUT="backup_$(date +%Y%m%d_%H%M%S).sql"
MODE="docker"
HOST="localhost"
PORT=5432
USER="postgres"
DB="exam_system"

while [[ $# -gt 0 ]]; do
  case "$1" in
    -o|--output) OUTPUT="$2"; shift 2 ;;
    --local) MODE="local"; shift ;;
    -h|--host) HOST="$2"; shift 2 ;;
    -p|--port) PORT="$2"; shift 2 ;;
    -U) USER="$2"; shift 2 ;;
    -d|--db) DB="$2"; shift 2 ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
done

if [ "$MODE" = "docker" ]; then
  echo "[backup] Using Docker mode..."
  PGPASSWORD=postgres docker compose exec -T db pg_dump --clean -U postgres exam_system > "$OUTPUT"
else
  echo "[backup] Using local PostgreSQL mode ($USER@$HOST:$PORT / $DB)..."
  echo "[backup] (ensure pgpass or PGPASSWORD is set for local connections)"
  pg_dump --clean -h "$HOST" -p "$PORT" -U "$USER" -d "$DB" > "$OUTPUT"
fi

echo "[backup] Done - saved to $OUTPUT ($(wc -c < "$OUTPUT") bytes)"
