#!/usr/bin/env bash
# 内网目标机一键发布编排（AUD9-02/AUD9-03）：备份 → database phase → 启动 → service phase。
# 机器级失败即停（AC-R9-04）：set -euo pipefail + 每步显式检查；database phase 失败绝不
# 启动应用；service phase 失败立即下线应用，不开放流量。
#
# 用法（在原 Compose 项目目录、迁移包已解包后）:
#   ./scripts/release.sh                        # 全流程（含 build；联机机）
#   ./scripts/release.sh --skip-build           # 离线目标机：镜像已 docker load
#   ./scripts/release.sh --phase service        # 只重跑 service 阶段
#   ./scripts/release.sh --build-commit <sha>   # 覆盖身份来源

set -euo pipefail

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
    --report-dir) REPORT_DIR="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
case "$PHASE" in all|database|service) ;; *) echo "invalid --phase: $PHASE" >&2; exit 2 ;; esac

STAMP="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$REPORT_DIR"

# --- 身份：commit 必须显式可得（AUD9-03，空值拒绝） ---
if [[ -z "$BUILD_COMMIT" && -f "$MANIFEST" ]]; then
  BUILD_COMMIT="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["build_commit"])' "$MANIFEST" 2>/dev/null || true)"
fi
if [[ -z "$BUILD_COMMIT" ]]; then
  BUILD_COMMIT="$(git rev-parse HEAD 2>/dev/null || true)"
fi
if [[ -z "$BUILD_COMMIT" ]]; then
  echo "no build identity: pass --build-commit or provide manifest.json (AUD9-03)" >&2
  exit 3
fi
echo "[release] build commit: $BUILD_COMMIT"

# --- 目标实例：从本机 .env 读（不用开发机 .env） ---
if [[ ! -f .env ]]; then echo ".env not found; refusing to guess the target database" >&2; exit 3; fi
DB_NAME="$(grep -E '^POSTGRES_DB=' .env | head -n1 | cut -d= -f2- | tr -d '\r')"
if [[ -z "$DB_NAME" ]]; then echo "POSTGRES_DB missing in .env" >&2; exit 3; fi
echo "[release] target database: $DB_NAME"

if [[ "$PHASE" == "all" || "$PHASE" == "database" ]]; then
  # --- 1. 停业务写入 ---
  echo "[release] 1/5 stopping backend/frontend..."
  docker compose stop backend frontend

  # --- 2. 备份并核验 ---
  echo "[release] 2/5 database backup..."
  BACKUP_PATH="$REPORT_DIR/before-upgrade-$STAMP.sql"
  bash scripts/backup.sh --output "$BACKUP_PATH"
  [[ -s "$BACKUP_PATH" ]] || { echo "FAIL-STOP: backup missing or empty" >&2; exit 1; }

  # --- 3. 构建（离线目标机 --skip-build：镜像已 load） ---
  if [[ "$SKIP_BUILD" -eq 0 ]]; then
    echo "[release] 3/5 building images..."
    RELEASE_BUILD_COMMIT="$BUILD_COMMIT" docker compose build
  else
    echo "[release] 3/5 skipped build (--skip-build; image must be loaded already)"
  fi

  # --- 4. database phase（失败绝不启动应用） ---
  echo "[release] 4/5 release-check --phase database..."
  docker compose run --rm --no-deps --pull never release-check uv run python scripts/release_check.py \
    --phase database --expect-database "$DB_NAME" --confirm-backup-taken \
    --build-commit "$BUILD_COMMIT" \
    --report-file "/reports/release-database-$STAMP.json"
fi

if [[ "$PHASE" == "all" || "$PHASE" == "service" ]]; then
  # --- 5a. 启动应用 ---
  echo "[release] 5/5 starting backend/frontend..."
  docker compose up -d --no-build backend frontend

  # --- 5b. service phase（只读探针；失败立即下线应用，不开放流量） ---
  echo "[release] release-check --phase service..."
  set +e
  docker compose run --rm --no-deps --pull never release-check uv run python scripts/release_check.py \
    --phase service --expect-database "$DB_NAME" --build-commit "$BUILD_COMMIT" \
    --base-url http://backend:8000/api/v1 \
    --report-file "/reports/release-service-$STAMP.json"
  SERVICE_EXIT=$?
  set -euo pipefail
  if [[ "$SERVICE_EXIT" -ne 0 ]]; then
    echo "[release] service phase FAILED - taking backend/frontend back offline (no traffic)"
    docker compose stop backend frontend
    echo "FAIL-STOP at step 'release-check --phase service' (exit code $SERVICE_EXIT); application stopped" >&2
    exit 1
  fi
fi

echo ""
echo "[release] DONE"
echo "[release] reports: $REPORT_DIR"
