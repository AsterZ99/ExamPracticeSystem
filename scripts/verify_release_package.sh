#!/usr/bin/env bash
# Offline package drill (AUD10-02 / AUD11-02, AC-R10-04, AC-R11-04).
#
# POSIX twin of scripts/verify_release_package.ps1: it consumes the migration package
# produced by scripts/export-images.sh directly, without going through the local
# `latest` cache.  Sequence, fail-stop at every step:
#
#   1. the shared validator judges manifest.json (schema, required artifacts,
#      path safety, SHA-256, backend/frontend/database identity);
#   2. remove the local target tags (simulating a machine that never had them);
#   3. `docker load` the real backend, frontend and database tars from the package;
#   4. assert all three loaded image IDs and both baked commits against the manifest;
#   5. assert the frontend image really carries a built index.html;
#   6. a throwaway Compose project runs `--pull never --no-deps release-check --help`
#      from the loaded image, proving the package needs no build and no pull.
#
# The drill never builds and never pulls.  Step 2 untags the local images, so the
# Compose stack must be down first: run `docker compose down` (WITHOUT -v - the pgdata
# volume is kept) before the drill and `docker compose up -d` afterwards.
#
# Usage:
#   ./scripts/verify_release_package.sh [package-dir]   # default: ./migration_package

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."
PROJECT_ROOT="$(pwd)"

PACKAGE_DIR="${1:-$PROJECT_ROOT/migration_package}"
WORK_DIR="$PROJECT_ROOT/release-reports/pkg-verify"
COMPOSE_PROJECT="release_pkg_verify"
BACKEND_COMMIT_FILE="/app/release_build_commit.txt"
FRONTEND_COMMIT_FILE="/usr/share/nginx/html/release_build_commit.txt"

START="$(date +%s)"

fail() {
  echo "[pkg-verify] FAIL-STOP: $*" >&2
  exit 1
}

echo "========================================="
echo " Release package verification (AUD11-02) "
echo "========================================="

MANIFEST_PATH="$PACKAGE_DIR/manifest.json"
if [[ ! -f "$MANIFEST_PATH" ]]; then
  fail "no migration package found at $MANIFEST_PATH; run scripts/export-images.sh first"
fi

# --- Python: the manifest validator needs a real interpreter (AUD11-04) ---
PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'print(1)' >/dev/null 2>&1; then
      PYTHON_BIN="$candidate"
      break
    fi
  done
fi
if [[ -z "$PYTHON_BIN" ]]; then
  fail "no working Python 3 interpreter found for manifest validation (AUD11-04)"
fi

# --- 1. mandatory manifest validation (shared validator) ---
echo "[1/6] validating $MANIFEST_PATH with the shared manifest validator"
# Relative paths on purpose when the package sits under the project root: this drill also
# runs from Git Bash on Windows, where MSYS rewrites a POSIX absolute argument before a
# native interpreter sees it.  An external --package-dir keeps its absolute path and is
# expected to be used on a real Linux target.
MANIFEST_ARG="$MANIFEST_PATH"
case "$MANIFEST_PATH" in
  "$PROJECT_ROOT"/*) MANIFEST_ARG="${MANIFEST_PATH#"$PROJECT_ROOT"/}" ;;
esac
MANIFEST_JSON="$("$PYTHON_BIN" scripts/verify_release_manifest.py "$MANIFEST_ARG")" \
  || fail "manifest validation failed (schema/required artifacts/SHA-256/image identity)"

read_manifest() {
  "$PYTHON_BIN" -c 'import json,sys; value=json.loads(sys.argv[1]).get(sys.argv[2]); print("" if value is None else value)' \
    "$MANIFEST_JSON" "$1"
}

BUILD_COMMIT="$(read_manifest build_commit)"
FRONTEND_BUILD_COMMIT="$(read_manifest frontend_build_commit)"
SCHEMA_VERSION="$(read_manifest schema_version)"
BACKEND_TAG="$(read_manifest backend_image)"
FRONTEND_TAG="$(read_manifest frontend_image)"
DATABASE_TAG="$(read_manifest database_image)"
BACKEND_IMAGE_ID="$(read_manifest backend_image_id)"
FRONTEND_IMAGE_ID="$(read_manifest frontend_image_id)"
DATABASE_IMAGE_ID="$(read_manifest database_image_id)"
echo "[1/6] manifest accepted: schema v$SCHEMA_VERSION, commit $BUILD_COMMIT"

BACKEND_TAR="$PACKAGE_DIR/exam-backend.tar"
FRONTEND_TAR="$PACKAGE_DIR/exam-frontend.tar"
DATABASE_TAR="$PACKAGE_DIR/postgres-pgvector-16-alpine.tar"
for tar in "$BACKEND_TAR" "$FRONTEND_TAR" "$DATABASE_TAR"; do
  [[ -f "$tar" ]] || fail "$tar missing"
done

# --- 2. remove the local target tags (untagging leaves running containers alone,
#        and a failed drill is repaired by loading the delivered tars again) ---
for tag in "$BACKEND_TAG" "$FRONTEND_TAG" "$DATABASE_TAG"; do
  if ! docker image inspect "$tag" >/dev/null 2>&1; then
    echo "[2/6] $tag not present locally (nothing to remove)"
    continue
  fi
  in_use="$(docker ps --filter "ancestor=$tag" --format '{{.Names}}' 2>/dev/null | tr '\n' ' ' || true)"
  if [[ -n "${in_use// /}" ]]; then
    fail "$tag is used by running container(s): ${in_use% }; stop the Compose stack first (docker compose down - WITHOUT -v, the pgdata volume is kept) and re-run the drill"
  fi
  echo "[2/6] removing local tag $tag (simulate a machine without the image)"
  docker rmi "$tag" >/dev/null || fail "docker rmi $tag (stop the Compose stack first: docker compose down, without -v)"
done

# --- 3. load the real delivered tars (AUD11-02 + Q140: all three images) ---
echo "[3/6] docker load backend + frontend + database package tars"
for tar in "$BACKEND_TAR" "$FRONTEND_TAR" "$DATABASE_TAR"; do
  docker load -i "$tar" || fail "docker load $(basename "$tar")"
done

# --- 4. assert all loaded images match the manifest ---
echo "[4/6] asserting image identity against the manifest"
loaded_backend_id="$(docker image inspect --format '{{.Id}}' "$BACKEND_TAG" | tr -d '\r\n')" \
  || fail "image inspect backend after load"
if [[ "$loaded_backend_id" != "$BACKEND_IMAGE_ID" ]]; then
  fail "loaded backend image id $loaded_backend_id != manifest backend_image_id $BACKEND_IMAGE_ID"
fi
loaded_frontend_id="$(docker image inspect --format '{{.Id}}' "$FRONTEND_TAG" | tr -d '\r\n')" \
  || fail "image inspect frontend after load"
if [[ "$loaded_frontend_id" != "$FRONTEND_IMAGE_ID" ]]; then
  fail "loaded frontend image id $loaded_frontend_id != manifest frontend_image_id $FRONTEND_IMAGE_ID"
fi
# Q140: the package must carry the database image Compose will run, not the stock
# postgres:16-alpine image (which has no vector extension and fails migration 032).
loaded_database_id="$(docker image inspect --format '{{.Id}}' "$DATABASE_TAG" | tr -d '\r\n')" \
  || fail "image inspect database after load"
if [[ "$loaded_database_id" != "$DATABASE_IMAGE_ID" ]]; then
  fail "loaded database image id $loaded_database_id != manifest database_image_id $DATABASE_IMAGE_ID"
fi

loaded_backend_commit="$(docker run --rm --entrypoint /bin/sh "$BACKEND_TAG" -c "cat $BACKEND_COMMIT_FILE" 2>/dev/null | tr -d '\r\n' || true)"
if [[ "$loaded_backend_commit" != "$BUILD_COMMIT" ]]; then
  fail "backend baked commit '$loaded_backend_commit' != manifest build_commit $BUILD_COMMIT"
fi
loaded_frontend_commit="$(docker run --rm --entrypoint /bin/sh "$FRONTEND_TAG" -c "cat $FRONTEND_COMMIT_FILE" 2>/dev/null | tr -d '\r\n' || true)"
if [[ "$loaded_frontend_commit" != "$FRONTEND_BUILD_COMMIT" ]]; then
  fail "frontend baked commit '$loaded_frontend_commit' != manifest frontend_build_commit $FRONTEND_BUILD_COMMIT"
fi
echo "      backend  id=$BACKEND_IMAGE_ID commit=$BUILD_COMMIT"
echo "      frontend id=$FRONTEND_IMAGE_ID commit=$FRONTEND_BUILD_COMMIT"
echo "      database id=$DATABASE_IMAGE_ID ($DATABASE_TAG)"

# --- 5. the frontend must really serve a built page (not an empty nginx shell) ---
echo "[5/6] verifying the frontend image serves a built index.html"
docker run --rm --entrypoint /bin/sh "$FRONTEND_TAG" -c "test -s /usr/share/nginx/html/index.html" \
  || fail "frontend index.html presence check"

# --- 6. throwaway Compose project: `run --pull never release-check --help` ---
# Compose v2's `run` has no --no-build flag; "no building on site" is guaranteed by
# --pull never + the image already being loaded + the temp directory having no build context.
echo "[6/6] temporary compose project + run --pull never release-check --help"
mkdir -p "$WORK_DIR"
cat > "$WORK_DIR/docker-compose.yml" <<EOF
services:
  release-check:
    image: $BACKEND_TAG
    profiles:
      - release-tools
    environment:
      DATABASE_URL: postgresql://postgres:placeholder@localhost:5432/pkg_verify
      SECRET_KEY: pkg-verify-only-secret-key-0123456789abcdef
      ADMIN_PASSWORD: pkg-verify-only-password
      RELEASE_BUILD_COMMIT: $BUILD_COMMIT
    command: ["uv", "run", "python", "scripts/release_check.py", "--help"]
EOF

if ! ( cd "$WORK_DIR" && COMPOSE_PROJECT_NAME="$COMPOSE_PROJECT" docker compose --profile release-tools run --rm --no-deps --pull never release-check ); then
  fail "compose run --pull never release-check --help"
fi

ELAPSED=$(( $(date +%s) - START ))
echo ""
echo "[pkg-verify] PASSED in ${ELAPSED}s: real backend+frontend+database tars -> load -> identity match -> run --pull never works end to end"
