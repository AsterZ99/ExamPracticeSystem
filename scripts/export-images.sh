#!/usr/bin/env bash
# Export Docker images + the source archive for an intranet migration (AUD9-03 / AUD11-02).
#
# POSIX twin of scripts/export-images.ps1.  The release lane must be executable on the
# Linux/WSL side too: without this script the migration package could only ever be
# produced on a Windows host with PowerShell, which is precisely the gap recorded in
# docs/requirements/R11S3AcceptancePlan.md.  Both exporters write the same versioned
# production manifest (Schema v2) and are judged by the same
# scripts/verify_release_manifest.py - there is no second, looser schema on Linux.
#
# The package contains application images, the database image and source only.  It never
# contains a real .env and never contains database data: an existing intranet instance
# upgrades with its OWN .env, Compose project name and pgdata volume.  This script never
# runs `docker compose down -v` and never deletes a database volume.
#
# AUD9-02: backend and release-check share one image tag, so exporting the single backend
#          tar covers both phases (`compose run --pull never release-check ...`).
# AUD9-03: the build commit is baked into the images (/app/release_build_commit.txt) and
#          recorded in manifest.json together with the image IDs and each artifact's SHA-256.
# AUD11-02: Schema v1 records the backend *and* frontend image/id/build-commit (the frontend
#          bakes /usr/share/nginx/html/release_build_commit.txt); only a package with a
#          clean worktree and the full artifact set is a production candidate, and both
#          images' baked commits are re-read after the build rather than trusted.
#          Schema v2 (Q140 below) keeps these fields and adds the database identity.
# Q140:    Schema v2 also records the database image the Compose stack runs
#          (`POSTGRES_IMAGE`, default `epcs-postgres-pgvector:16-alpine-0.8.6`) and ships
#          it as `postgres-pgvector-16-alpine.tar`.  The stock `postgres:16-alpine` image
#          has no `vector` extension, so a package without the pgvector image cannot run
#          migration 032 on an offline target.
#
# Usage:
#   ./scripts/export-images.sh                 # build -> verify identity -> save -> archive -> manifest
#   ./scripts/export-images.sh --no-build      # reuse existing images (both must already be HEAD)
#   ./scripts/export-images.sh --no-archive    # skip the source archive: marks the package NON-production
#   ./scripts/export-images.sh --allow-dirty   # explicitly allow a dirty worktree: NON-production
#
# Environment:
#   RELEASE_IMAGE_TAG   image tag to export (default: latest)
#   POSTGRES_IMAGE      database image to export; must be the image Compose runs
#                       (default: epcs-postgres-pgvector:16-alpine-0.8.6, built by
#                       docker/pgvector-pg16-alpine/build.sh)
#   PYTHON_BIN          interpreter for the optional manifest self-check (default: python3, python)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."
PROJECT_ROOT="$(pwd)"

OUTPUT_DIR="$PROJECT_ROOT/migration_package"
BACKEND_COMMIT_FILE="/app/release_build_commit.txt"
FRONTEND_COMMIT_FILE="/usr/share/nginx/html/release_build_commit.txt"
# Q140: the offline package must carry the pgvector database image, not the stock
# postgres:16-alpine tar (which has no `vector` extension and fails migration 032).
# Q142: resolve it from the **final Compose render** (`services.db.image`) instead of
# hand-parsing `.env`.  Compose owns the interpolation rules (whitespace around `=`,
# `export` prefixes, quotes/comments, variable substitution, empty process overrides,
# override files); any second parser is a drift source.

NO_BUILD=0
NO_ARCHIVE=0
ALLOW_DIRTY=0

usage() {
  cat <<'EOF'
Usage: ./scripts/export-images.sh [--no-build] [--no-archive] [--allow-dirty]

  --no-build     skip `docker compose build`; both existing images must already be HEAD
  --no-archive   skip `git archive`; the package is then NOT a production candidate
  --allow-dirty  allow a dirty worktree; the package is then NOT a production candidate
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-build) NO_BUILD=1; shift ;;
    --no-archive) NO_ARCHIVE=1; shift ;;
    --allow-dirty) ALLOW_DIRTY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

fail() {
  echo "FAIL-STOP: $*" >&2
  exit 1
}

# Q142: Compose is the single source of truth for the database image.  Render the
# final config (process env + .env + compose files) and read `services.db.image`;
# never hand-parse `.env`.  This runs before the first `docker save`, so a broken
# render aborts the export instead of shipping a package the target cannot load.
resolve_compose_database_image() {
  local python_bin="${1:?python interpreter required}"
  local rendered
  rendered="$(docker compose config --format json 2>/dev/null)" \
    || fail "docker compose config failed; cannot determine the database image the target will run (Q142)"
  printf '%s' "$rendered" | "$python_bin" -c '
import json
import sys

try:
    image = json.load(sys.stdin)["services"]["db"]["image"]
except (KeyError, TypeError, ValueError) as exc:
    raise SystemExit(f"cannot read services.db.image from the Compose render: {exc!r}")
print(image)
' || fail "the Compose render has no usable services.db.image (Q142)"
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d' ' -f1
  else
    shasum -a 256 "$1" | cut -d' ' -f1
  fi
}

echo "========================================"
echo " Exam Practice System - Export Images   "
echo "========================================"

# --- Step 0: build identity (AUD9-03) ---
BUILD_COMMIT="$(git rev-parse HEAD | tr -d '\r\n')"
if [[ -z "$BUILD_COMMIT" ]]; then
  fail "git rev-parse HEAD failed; cannot bake a build identity"
fi

# AUD10-02: a dirty worktree is refused by default - the build context would contain
# uncommitted changes while git archive and build_commit only describe committed content,
# so the images and the source archive are inconsistent by construction.
WORKTREE_DIRTY=false
if [[ -n "$(git status --porcelain)" ]]; then
  if [[ "$ALLOW_DIRTY" -ne 1 ]]; then
    fail "worktree is dirty; refusing to export a release package (AUD10-02). Commit or stash first, or pass --allow-dirty to produce an explicitly non-production package."
  fi
  WORKTREE_DIRTY=true
  echo "[0/5] WARNING: dirty worktree allowed via --allow-dirty; manifest marks this package as a NON-production candidate"
fi

export RELEASE_BUILD_COMMIT="$BUILD_COMMIT"
IMAGE_TAG="${RELEASE_IMAGE_TAG:-latest}"
BACKEND_IMAGE_REF="exampracticesystem-backend:$IMAGE_TAG"
FRONTEND_IMAGE_REF="exampracticesystem-frontend:$IMAGE_TAG"

# Read the build commit baked into an image (AUD10-02/AUD11-02: a stale image must not
# be able to impersonate the current HEAD).  An unreadable file yields an empty value,
# which never equals a 40-hex commit, so the caller fails closed.
baked_commit() {
  local image="$1" commit_file="$2"
  docker run --rm --entrypoint /bin/sh "$image" -c "cat $commit_file" 2>/dev/null \
    | tr -d '\r\n' || true
}

# AUD11-02: both application images must be bound to HEAD, otherwise a package assembled
# from "current backend + stale frontend" would carry the right commit through every gate.
assert_image_matches_head() {
  local role="$1" image="$2" commit_file="$3" baked
  baked="$(baked_commit "$image" "$commit_file")"
  if [[ "$baked" != "$BUILD_COMMIT" ]]; then
    fail "$role image $image was baked for commit '$baked', not HEAD $BUILD_COMMIT; refusing to export a stale/wrong image (AUD10-02/AUD11-02)"
  fi
  printf '%s' "$baked"
}

echo "[0/5] Build commit: $BUILD_COMMIT"

# --- Step 1: create the output directory ---
# OUTPUT_DIR is derived from this script's location, never from user input; the guard
# below keeps a future refactor from ever pointing the delete at a broader path.
case "$OUTPUT_DIR" in
  */migration_package) ;;
  *) fail "refusing to clean unexpected output directory $OUTPUT_DIR" ;;
esac
rm -rf "$OUTPUT_DIR"
mkdir -p "$OUTPUT_DIR"
echo "[1/5] Output directory: $OUTPUT_DIR"

# --- Step 2: build the images (unless --no-build) ---
if [[ "$NO_BUILD" -ne 1 ]]; then
  echo "[2/5] Building Docker images (commit baked into the image)..."
  docker compose build || fail "docker compose build failed"
  # AUD11-01/02: re-read both baked commits after the build instead of trusting the
  # argument that was passed into it.
  assert_image_matches_head "backend" "$BACKEND_IMAGE_REF" "$BACKEND_COMMIT_FILE" >/dev/null
  assert_image_matches_head "frontend" "$FRONTEND_IMAGE_REF" "$FRONTEND_COMMIT_FILE" >/dev/null
  echo "      Build complete; backend and frontend identity re-verified against $BUILD_COMMIT."
else
  # AUD10-02/AUD11-02: --no-build must prove that both existing images are HEAD's product.
  backend_baked="$(assert_image_matches_head "backend" "$BACKEND_IMAGE_REF" "$BACKEND_COMMIT_FILE")"
  assert_image_matches_head "frontend" "$FRONTEND_IMAGE_REF" "$FRONTEND_COMMIT_FILE" >/dev/null
  echo "[2/5] Skipped build (--no-build; both image identities verified: $backend_baked)"
fi

# --- Step 3: verify and save the Docker images ---
echo "[3/5] Verifying and saving Docker images..."
# Q142: resolve the database image from the final Compose render before saving
# anything.  A missing Python or a failed render aborts here with a clear reason.
if [[ -z "${PYTHON_BIN:-}" ]]; then
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'print(1)' >/dev/null 2>&1; then
      PYTHON_BIN="$candidate"
      break
    fi
  done
fi
if [[ -z "${PYTHON_BIN:-}" ]]; then
  fail "no Python 3 interpreter found; cannot read services.db.image from the Compose render (Q142)"
fi
DATABASE_IMAGE="$(resolve_compose_database_image "$PYTHON_BIN")"
if [[ -z "$DATABASE_IMAGE" ]]; then
  fail "the Compose render has an empty services.db.image; set POSTGRES_IMAGE or fix docker-compose.yml (Q142)"
fi
echo "        Compose database image: $DATABASE_IMAGE"
# Q140: the database image is part of the delivery contract.  Resolve its ID (and prove it
# exists) before saving anything, so a missing pgvector build fails with an actionable
# message instead of producing a package the target cannot load.
DATABASE_IMAGE_ID="$(docker image inspect --format '{{.Id}}' "$DATABASE_IMAGE" 2>/dev/null | tr -d '\r\n')" || true
if [[ -z "$DATABASE_IMAGE_ID" ]]; then
  fail "database image '$DATABASE_IMAGE' is not available locally (POSTGRES_IMAGE); build it first: bash docker/pgvector-pg16-alpine/build.sh, or set POSTGRES_IMAGE to the image Compose runs"
fi
# AUD9-02: backend and release-check share one tag, so this single export covers both
# phases.  AUD11-02: the frontend tar uses the manifest's tag, never a hardcoded :latest.
save_image() {
  local tar_name="$1" image_ref="$2"
  echo "      Saving $image_ref -> $OUTPUT_DIR/$tar_name ..."
  docker save "$image_ref" -o "$OUTPUT_DIR/$tar_name" || fail "docker save $image_ref failed"
  echo "        Done ($(( $(wc -c < "$OUTPUT_DIR/$tar_name") / 1048576 )) MB)"
}

# Q140: the database tar is named after the pgvector image, not the stock postgres one.
save_image "postgres-pgvector-16-alpine.tar" "$DATABASE_IMAGE"
save_image "exam-backend.tar" "$BACKEND_IMAGE_REF"
save_image "exam-frontend.tar" "$FRONTEND_IMAGE_REF"

# --- Step 4: export the source archive ---
ARCHIVE_FILE="$OUTPUT_DIR/exam-system-source.tar"
if [[ "$NO_ARCHIVE" -ne 1 ]]; then
  echo "[4/5] Exporting source code archive..."
  git archive --format=tar --output="$ARCHIVE_FILE" HEAD || fail "git archive failed"
  echo "      Saved: $ARCHIVE_FILE ($(( $(wc -c < "$ARCHIVE_FILE") / 1024 )) KB)"
else
  echo "[4/5] Skipped source archive (--no-archive): this package is NOT a production candidate"
fi

# --- Step 5: export the safe environment template ---
if [[ ! -f "$PROJECT_ROOT/.env.example" ]]; then
  fail ".env.example not found: $PROJECT_ROOT/.env.example"
fi
cp -f "$PROJECT_ROOT/.env.example" "$OUTPUT_DIR/.env.example"
echo "[5/5] Copied .env.example template (real .env is intentionally excluded)."

# --- Manifest: versioned production schema (AUD11-02) ---
BACKEND_IMAGE_ID="$(docker image inspect --format '{{.Id}}' "$BACKEND_IMAGE_REF" | tr -d '\r\n')" \
  || fail "docker image inspect $BACKEND_IMAGE_REF failed"
if [[ -z "$BACKEND_IMAGE_ID" ]]; then
  fail "docker image inspect $BACKEND_IMAGE_REF returned no image id"
fi
FRONTEND_IMAGE_ID="$(docker image inspect --format '{{.Id}}' "$FRONTEND_IMAGE_REF" | tr -d '\r\n')" \
  || fail "docker image inspect $FRONTEND_IMAGE_REF failed"
if [[ -z "$FRONTEND_IMAGE_ID" ]]; then
  fail "docker image inspect $FRONTEND_IMAGE_REF returned no image id"
fi

# AUD11-02: only "clean worktree + complete artifact set" is a production candidate.
# A missing source archive can never enter the production lane, and the reason is
# recorded here instead of being left for a downstream guess.
BLOCKERS_JSON=""
blocker_count=0
if [[ "$WORKTREE_DIRTY" == "true" ]]; then
  BLOCKERS_JSON="\"worktree_dirty\""
  blocker_count=$((blocker_count + 1))
fi
if [[ "$NO_ARCHIVE" -eq 1 ]]; then
  if [[ "$blocker_count" -gt 0 ]]; then BLOCKERS_JSON="$BLOCKERS_JSON, "; fi
  BLOCKERS_JSON="$BLOCKERS_JSON\"no_source_archive\""
  blocker_count=$((blocker_count + 1))
fi
BLOCKERS_JSON="[$BLOCKERS_JSON]"

if [[ "$blocker_count" -eq 0 ]]; then
  PRODUCTION_CANDIDATE=true
else
  PRODUCTION_CANDIDATE=false
fi

ARTIFACTS=("postgres-pgvector-16-alpine.tar" "exam-backend.tar" "exam-frontend.tar")
if [[ -f "$ARCHIVE_FILE" ]]; then
  ARTIFACTS=("exam-system-source.tar" "${ARTIFACTS[@]}")
fi

GENERATED_AT="$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ)"
MANIFEST_FILE="$OUTPUT_DIR/manifest.json"

# Plain UTF-8, no BOM: the validator also reads a BOM, but a clean file has fewer surprises.
{
  printf '{\n'
  printf '  "schema_version": 2,\n'
  printf '  "generated_at": "%s",\n' "$GENERATED_AT"
  printf '  "build_commit": "%s",\n' "$BUILD_COMMIT"
  printf '  "worktree_dirty": %s,\n' "$WORKTREE_DIRTY"
  printf '  "production_candidate": %s,\n' "$PRODUCTION_CANDIDATE"
  printf '  "production_blockers": %s,\n' "$BLOCKERS_JSON"
  printf '  "backend_image": "%s",\n' "$BACKEND_IMAGE_REF"
  printf '  "backend_image_id": "%s",\n' "$BACKEND_IMAGE_ID"
  printf '  "frontend_image": "%s",\n' "$FRONTEND_IMAGE_REF"
  printf '  "frontend_image_id": "%s",\n' "$FRONTEND_IMAGE_ID"
  printf '  "database_image": "%s",\n' "$DATABASE_IMAGE"
  printf '  "database_image_id": "%s",\n' "$DATABASE_IMAGE_ID"
  printf '  "frontend_build_commit": "%s",\n' "$BUILD_COMMIT"
  printf '  "artifacts": {\n'
  index=0
  for name in "${ARTIFACTS[@]}"; do
    index=$((index + 1))
    if [[ "$index" -gt 1 ]]; then printf ',\n'; fi
    printf '    "%s": "%s"' "$name" "$(sha256_of "$OUTPUT_DIR/$name")"
  done
  printf '\n  }\n'
  printf '}\n'
} > "$MANIFEST_FILE"

echo "      Manifest: $MANIFEST_FILE (production_candidate=$PRODUCTION_CANDIDATE)"
if [[ "$PRODUCTION_CANDIDATE" != "true" ]]; then
  echo "      WARNING: this package is NOT a production candidate (blockers: ${BLOCKERS_JSON}); the release runner will refuse it."
else
  # The exporter proves its own output against the gate the target machine will apply;
  # a manifest that the shared validator rejects is a packaging bug, not a target problem.
  PYTHON_BIN="${PYTHON_BIN:-}"
  if [[ -z "$PYTHON_BIN" ]]; then
    for candidate in python3 python; do
      if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'print(1)' >/dev/null 2>&1; then
        PYTHON_BIN="$candidate"
        break
      fi
    done
  fi
  if [[ -n "$PYTHON_BIN" ]]; then
    # Relative paths on purpose: this script also runs from Git Bash on Windows, where
    # MSYS rewrites a POSIX absolute argument ("/c/..." -> "\c\...") before a native
    # interpreter ever sees it.  Both files live under the project root, so the
    # relative form is always available and is host-neutral.
    "$PYTHON_BIN" scripts/verify_release_manifest.py "${MANIFEST_FILE#"$PROJECT_ROOT"/}" >/dev/null \
      || fail "the generated manifest does not pass scripts/verify_release_manifest.py; fix the exporter before shipping the package"
    echo "      Self-check passed: the shared validator accepts this manifest (schema v2)."
  else
    echo "      NOTE: no Python 3 interpreter found; the manifest was NOT self-checked (run scripts/verify_release_manifest.py manually)."
  fi
fi

# --- Summary ---
echo ""
echo "========================================"
# Q153：出包后把升级卡 §0 同步为本次 manifest 身份，并逐项校验（fail-stop，防卡面漂移）。
CARD="$PROJECT_ROOT/docs/runbooks/IntranetUpgradeCard_014to047.md"
if [[ -f "$CARD" && -n "${PYTHON_BIN:-}" ]]; then
  "$PYTHON_BIN" "$PROJECT_ROOT/scripts/update_upgrade_card_manifest.py" "$OUTPUT_DIR/manifest.json" "$CARD" || fail "更新升级卡 §0 失败"
  "$PYTHON_BIN" "$PROJECT_ROOT/scripts/verify_upgrade_card_manifest.py" "$OUTPUT_DIR/manifest.json" "$CARD" || fail "升级卡 §0 与 manifest 不一致"
  echo "[card] 升级卡 §0 已同步并校验一致（$(basename "$CARD")）"
fi

echo " Migration Package Generated"
echo "   Location: $OUTPUT_DIR"
echo "   Contents:"
total_bytes=0
for entry in "$OUTPUT_DIR"/*; do
  size="$(wc -c < "$entry")"
  total_bytes=$((total_bytes + size))
  printf '     %s (%s MB)\n' "$(basename "$entry")" "$(( size / 1048576 ))"
done
printf '   Total: %s MB\n' "$(( total_bytes / 1048576 ))"
echo "========================================"

# --- Intranet migration steps (Linux / WSL side of the same package) ---
cat <<EOF

--- 内网迁移步骤（Ubuntu / Linux）---
以下命令请在 Ubuntu 原 Compose 项目目录执行；将示例路径替换为实际路径。
   PROJECT_DIR=/opt/exam-practice-system
   PACKAGE_DIR=$OUTPUT_DIR
   BACKUP_DIR=/opt/exam-practice-backups
   cd "\$PROJECT_DIR"
   docker compose ps
   docker volume ls --filter name=pgdata
   mkdir -p "\$BACKUP_DIR"
   BACKUP_PATH="\$BACKUP_DIR/before-upgrade_\$(date +%Y%m%d_%H%M%S).sql"
   bash "\$PROJECT_DIR/scripts/backup.sh" --output "\$BACKUP_PATH"
   test -s "\$BACKUP_PATH"
   # 目标机先核验包完整性（判定与导出机共用同一校验器）：
   python3 "\$PROJECT_DIR/scripts/verify_release_manifest.py" "\$PACKAGE_DIR/manifest.json"
   # 旧版本无 .env 时：cp "\$PACKAGE_DIR/.env.example" "\$PROJECT_DIR/.env" && nano "\$PROJECT_DIR/.env"
   # Q140：数据库镜像随包交付（pgvector）。若 .env 覆盖了 POSTGRES_IMAGE，必须与
   # manifest 的 database_image 一致，否则 Compose 会去找另一个镜像。
   docker load -i "\$PACKAGE_DIR/postgres-pgvector-16-alpine.tar"
   docker load -i "\$PACKAGE_DIR/exam-backend.tar"
   docker load -i "\$PACKAGE_DIR/exam-frontend.tar"
   tar -xf "\$PACKAGE_DIR/exam-system-source.tar" -C "\$PROJECT_DIR"
   cd "\$PROJECT_DIR" && docker compose config --quiet
   # 用 scripts/release.sh 执行 fail-stop 发布编排（含 release-check 两阶段）
   #   目标机禁止构建镜像：runner 只接受 manifest 指定的、已 load 且 image ID 匹配的镜像。
   bash "\$PROJECT_DIR/scripts/verify_release_package.sh" "\$PACKAGE_DIR"
   bash "\$PROJECT_DIR/scripts/release.sh" --package-dir "\$PACKAGE_DIR"
   docker compose ps && docker compose logs --tail=100 backend
   禁止对已有内网实例执行 restore.sh、down -v、删除 pgdata 卷或 --volumes 清理。
   仅在新部署或明确恢复场景使用数据库备份：bash scripts/restore.sh --input backup_*.sql
EOF
