#!/usr/bin/env bash
# 内网目标机一键发布编排（AUD9-02/03 + AUD10-01/02/03）：包校验 → 备份 → database phase
# → 启动 backend → service phase → 开放 frontend。机器级失败即停（set -euo pipefail +
# 每步显式检查）；database phase 失败绝不启动应用；service phase 失败立即下线 backend，
# frontend 从未启动（AUD10-03 流量门禁）。
#
# 用法（在原 Compose 项目目录、迁移包已解包后）:
#   ./scripts/release.sh                              # 全流程（含 build；联机机）
#   ./scripts/release.sh --skip-build                 # 离线目标机：镜像已 docker load
#   ./scripts/release.sh --phase service              # 只重跑 service 阶段
#   ./scripts/release.sh --package-dir /opt/pkg       # 外置迁移包目录（含 manifest.json）
#   ./scripts/release.sh --build-commit <sha>         # 覆盖身份来源（仍须与 manifest 一致）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."

PHASE="all"
SKIP_BUILD=0
BUILD_COMMIT="${RELEASE_BUILD_COMMIT:-}"
MANIFEST="migration_package/manifest.json"
REPORT_DIR="release-reports"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --phase) PHASE="$2"; shift 2 ;;
    --skip-build) SKIP_BUILD=1; shift ;;
    --build-commit) BUILD_COMMIT="$2"; shift 2 ;;
    --manifest) MANIFEST="$2"; shift 2 ;;
    --package-dir) MANIFEST="$2/manifest.json"; shift 2 ;;
    --report-dir) REPORT_DIR="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
case "$PHASE" in all|database|service) ;; *) echo "invalid --phase: $PHASE" >&2; exit 2 ;; esac

# 任何预先给出的身份（环境变量或 --build-commit）都只是"候选值"，
# 必须与 manifest 精确一致（AUD10-02）；真正的身份来源是 manifest。
BUILD_COMMIT_OVERRIDE="$BUILD_COMMIT"
BUILD_COMMIT=""

STAMP="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$REPORT_DIR"
# AUD10-03：compose 的 /reports 卷由该变量驱动，报告目录与 volume 严格一致。
export RELEASE_REPORTS_DIR="$REPORT_DIR"

# --- 0. 包身份门禁（AUD10-02）：manifest 强制；结构/worktree_dirty/SHA-256 全部
#        由 python 校验器执行，失败即退出，绝不回退本机 git 提交查询 ---
if [[ ! -f "$MANIFEST" ]]; then
  echo "FAIL-STOP: manifest not found: $MANIFEST - the release lane refuses to guess the build identity (AUD10-02)" >&2
  exit 3
fi
MANIFEST_JSON="$(python3 scripts/verify_release_manifest.py "$MANIFEST")"
BUILD_COMMIT="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["build_commit"])' "$MANIFEST_JSON")"
if [[ -n "${BUILD_COMMIT_OVERRIDE:-}" && "$BUILD_COMMIT_OVERRIDE" != "$BUILD_COMMIT" ]]; then
  echo "FAIL-STOP: --build-commit $BUILD_COMMIT_OVERRIDE does not match manifest build_commit $BUILD_COMMIT (AUD10-02)" >&2
  exit 3
fi
echo "[release] 0/5 package verified against manifest"
echo "[release] build commit: $BUILD_COMMIT"

# --- 目标实例：从本机 .env 读（不用开发机 .env） ---
if [[ ! -f .env ]]; then echo ".env not found; refusing to guess the target database" >&2; exit 3; fi
DB_NAME="$(grep -E '^POSTGRES_DB=' .env | head -n1 | cut -d= -f2- | tr -d '\r')"
if [[ -z "$DB_NAME" ]]; then echo "POSTGRES_DB missing in .env" >&2; exit 3; fi
echo "[release] target database: $DB_NAME"

# --- 镜像身份（AUD10-01/02）：镜像存在、baked commit == manifest commit；
#     离线目标机（--skip-build）还必须比对镜像 ID ---
IMAGE_TAG="${RELEASE_IMAGE_TAG:-latest}"
BACKEND_IMAGE="exampracticesystem-backend:$IMAGE_TAG"
docker image inspect "$BACKEND_IMAGE" > /dev/null || {
  echo "FAIL-STOP: image $BACKEND_IMAGE not present; build or docker load it first" >&2
  exit 1
}
if [[ "$SKIP_BUILD" -eq 1 ]]; then
  EXPECTED_IMAGE_ID="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1]).get("backend_image_id") or "")' "$MANIFEST_JSON")"
  if [[ -n "$EXPECTED_IMAGE_ID" ]]; then
    ACTUAL_IMAGE_ID="$(docker image inspect --format '{{.Id}}' "$BACKEND_IMAGE")"
    if [[ "$ACTUAL_IMAGE_ID" != "$EXPECTED_IMAGE_ID" ]]; then
      echo "FAIL-STOP: loaded image id $ACTUAL_IMAGE_ID does not match manifest backend_image_id $EXPECTED_IMAGE_ID (AUD10-02)" >&2
      exit 1
    fi
  fi
fi
BAKED_COMMIT="$(docker run --rm --entrypoint /bin/sh "$BACKEND_IMAGE" -c 'cat /app/release_build_commit.txt')"
if [[ "$BAKED_COMMIT" != "$BUILD_COMMIT" ]]; then
  echo "FAIL-STOP: image $BACKEND_IMAGE was baked for commit '$BAKED_COMMIT' but the manifest names '$BUILD_COMMIT'; refusing to release a stale/wrong image (AUD10-01)" >&2
  exit 3
fi
echo "[release] image identity verified: $BACKEND_IMAGE @ $BAKED_COMMIT"

if [[ "$PHASE" == "all" || "$PHASE" == "database" ]]; then
  # --- 1. 停业务写入 ---
  echo "[release] 1/5 stopping backend/frontend..."
  docker compose stop backend frontend

  # --- 2. 备份并核验 ---
  echo "[release] 2/5 database backup..."
  BACKUP_PATH="$REPORT_DIR/before-upgrade-$STAMP.sql"
  bash scripts/backup.sh --output "$BACKUP_PATH"
  [[ -s "$BACKUP_PATH" ]] || { echo "FAIL-STOP: backup missing or empty" >&2; exit 1; }

  # --- 3. 构建（离线目标机 --skip-build：镜像已 load 并已校验） ---
  if [[ "$SKIP_BUILD" -eq 0 ]]; then
    echo "[release] 3/5 building images (baking commit $BUILD_COMMIT)..."
    RELEASE_BUILD_COMMIT="$BUILD_COMMIT" docker compose build
  else
    echo "[release] 3/5 skipped build (--skip-build; image identity already verified)"
  fi

  # --- 4. database phase（失败绝不启动应用） ---
  echo "[release] 4/5 release-check --phase database..."
  docker compose run --rm --no-deps --pull never release-check uv run python scripts/release_check.py \
    --phase database --expect-database "$DB_NAME" --confirm-backup-taken \
    --build-commit "$BUILD_COMMIT" \
    --report-file "/reports/release-database-$STAMP.json"
fi

if [[ "$PHASE" == "all" || "$PHASE" == "service" ]]; then
  # --- 5a. 只启动 backend（AUD10-03 流量门禁：探针走 Compose 内网，
  #         frontend 在 service 验收通过前不对局域网开放） ---
  echo "[release] 5/5 starting backend only (frontend stays offline until the service probe passes)..."
  docker compose up -d --no-build backend

  # --- 5b. service phase（只读探针；失败立即下线 backend，frontend 从未启动） ---
  echo "[release] release-check --phase service..."
  set +e
  docker compose run --rm --no-deps --pull never release-check uv run python scripts/release_check.py \
    --phase service --expect-database "$DB_NAME" --build-commit "$BUILD_COMMIT" \
    --base-url http://backend:8000/api/v1 \
    --report-file "/reports/release-service-$STAMP.json"
  SERVICE_EXIT=$?
  set -euo pipefail
  if [[ "$SERVICE_EXIT" -ne 0 ]]; then
    echo "[release] service phase FAILED - taking backend back offline (frontend was never started)"
    docker compose stop backend frontend
    echo "FAIL-STOP at step 'release-check --phase service' (exit code $SERVICE_EXIT); application stopped" >&2
    exit 1
  fi

  # --- 5c. 验收通过后才开放 frontend（局域网流量入口） ---
  echo "[release] service probe passed - starting frontend..."
  docker compose up -d --no-build frontend
fi

echo ""
echo "[release] DONE"
echo "[release] reports: $REPORT_DIR"
