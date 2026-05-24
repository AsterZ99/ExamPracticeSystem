#!/usr/bin/env bash
# Restore the exam_system PostgreSQL database from a backup file.
# Usage:
#   ./scripts/restore.sh -i backup_20260525_120000.sql
#   ./scripts/restore.sh -i mybackup.sql --local
#   ./scripts/restore.sh -i mybackup.sql --local -U myuser -d exam_system
#
# WARNING: This replaces all data in the database. Do NOT run against
# a production database with active users.

set -euo pipefail

MODE="docker"
HOST="localhost"
PORT=5432
USER="postgres"
DB="exam_system"
INPUT=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    -i|--input) INPUT="$2"; shift 2 ;;
    --local) MODE="local"; shift ;;
    -h|--host) HOST="$2"; shift 2 ;;
    -p|--port) PORT="$2"; shift 2 ;;
    -U) USER="$2"; shift 2 ;;
    -d|--db) DB="$2"; shift 2 ;;
    *) echo "Unknown option: $1"; exit 1 ;;
  esac
done

if [ -z "$INPUT" ]; then
  echo "[restore] FAILED - use -i to specify backup file"
  exit 1
fi

if [ ! -f "$INPUT" ]; then
  echo "[restore] FAILED - backup file not found: $INPUT"
  exit 1
fi

echo "[restore] WARNING: This will replace all data in the $DB database!"
echo "[restore] Continuing in 5 seconds... (Ctrl+C to abort)"
sleep 5

if [ "$MODE" = "docker" ]; then
  echo "[restore] Using Docker mode..."
  PGPASSWORD=postgres docker compose exec -T db psql -U postgres -d exam_system < "$INPUT"
else
  echo "[restore] Using local PostgreSQL mode ($USER@$HOST:$PORT / $DB)..."
  echo "[restore] (ensure pgpass or PGPASSWORD is set for local connections)"
  psql -h "$HOST" -p "$PORT" -U "$USER" -d "$DB" -f "$INPUT"
fi

echo "[restore] Done - database restored from $INPUT"
