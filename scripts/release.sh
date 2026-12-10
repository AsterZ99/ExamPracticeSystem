#!/usr/bin/env bash
# 内网目标机一键发布编排（AUD9-02/03、AUD10-01/02/03、AUD11-01/02/03）：
# manifest 校验 → 镜像身份核验 → 备份 → database phase → 启动只绑回环的 backend
# → service phase → 打开 backend/frontend。机器级失败即停（set -euo pipefail +
# 每步显式检查）；database phase 失败绝不启动应用。
#
# AUD11-01（P0）：生产车道永不构建镜像。本入口只接受 manifest 指定的、已经
# docker load 的不可变镜像：image ID 与镜像内 baked commit 必须同时等于 manifest
# 记录，之后全程 --no-build / --pull never。旧版本会先验证旧镜像、再用目标机
# 当前源码调用构建子命令覆盖同一 tag——那等于把 manifest commit 主动烧进任意
# 工作树，release_check 的写前身份 guard 因此形同虚设。开发构建不属于本入口。
#
# AUD11-02（P1）：包身份判定收敛到 scripts/verify_release_manifest.py 这一个版本化
# 校验器，Windows/Linux runner 不再各维护一份宽松的内联实现；manifest 的镜像引用
# 还会被解析成 RELEASE_IMAGE_TAG 交给 compose，保证被验证的镜像就是实际运行的镜像。
#
# Q140（P1）：manifest Schema v2 增加数据库镜像引用/ID 与
# postgres-pgvector-16-alpine.tar 制品，旧的 Schema v1 包会被共享校验器拒绝。
# 本入口流程语义不变（manifest 校验 → 停机 → 备份 → database phase → 只读探针 →
# 切流）；数据库镜像由目标机发布前 docker load 包内 tar 提供，Compose 的
# POSTGRES_IMAGE 必须指向 manifest 记录的 database_image。
#
# AUD11-03（P1）：流量门禁。service 分支无条件先停 frontend；探针用的 backend 以
# BACKEND_BIND_HOST=127.0.0.1 启动，宿主/LAN 的 API 端口在验收通过前不可达；
# 验收通过后才用默认绑定重建 backend 并启动 frontend。
#
# 用法（在原 Compose 项目目录、迁移包已解包且镜像已 load 后）:
#   ./scripts/release.sh                              # 全流程（只 load，不构建）
#   ./scripts/release.sh --phase service              # 只重跑 service 阶段
#   ./scripts/release.sh --package-dir /opt/pkg       # 外置迁移包目录（含 manifest.json）
#   ./scripts/release.sh --build-commit <sha>         # 覆盖身份来源（仍须与 manifest 一致）
#   ./scripts/release.sh --expect-revision 030         # 声明库的真实起点（默认 014；仍须精确匹配）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."
PROJECT_ROOT="$(pwd)"

BACKEND_COMMIT_FILE="/app/release_build_commit.txt"
FRONTEND_COMMIT_FILE="/usr/share/nginx/html/release_build_commit.txt"
BACKEND_REPO_PREFIX="exampracticesystem-backend:"
FRONTEND_REPO_PREFIX="exampracticesystem-frontend:"

PHASE="all"
BUILD_COMMIT="${RELEASE_BUILD_COMMIT:-}"
MANIFEST="migration_package/manifest.json"
REPORT_DIR="release-reports"
# Q145：升级起点。默认 014（文档化的线上起点）；只有操作者显式给出
# --expect-revision 才改变，且 release_check 会把它与库内实际版本精确比对，
# 不一致照样拒绝。这个参数不能用来放宽校验，只用来声明真实的起点。
EXPECT_REVISION="014"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --phase) PHASE="$2"; shift 2 ;;
    --build-commit) BUILD_COMMIT="$2"; shift 2 ;;
    --manifest) MANIFEST="$2"; shift 2 ;;
    --package-dir) MANIFEST="$2/manifest.json"; shift 2 ;;
    --report-dir) REPORT_DIR="$2"; shift 2 ;;
    --expect-revision)
      if [[ $# -lt 2 ]]; then
        echo "FAIL-STOP: --expect-revision requires a value" >&2
        exit 2
      fi
      EXPECT_REVISION="$2"; shift 2 ;;
    --skip-build)
      echo "FAIL-STOP: --skip-build was removed; the production lane never builds images, so every invocation behaves this way (AUD11-01)" >&2
      exit 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
case "$PHASE" in all|database|service) ;; *) echo "invalid --phase: $PHASE" >&2; exit 2 ;; esac
# Q145：起点只接受形如数字/点/下划线的 Alembic 版本号；空值或可疑字符直接拒绝，
# 避免拼进 docker 命令。真正的比对在 release_check 的 precheck 里完成。
if [[ ! "$EXPECT_REVISION" =~ ^[0-9A-Za-z_.]+$ ]]; then
  echo "FAIL-STOP: invalid --expect-revision '$EXPECT_REVISION' (expected an Alembic revision id)" >&2
  exit 2
fi

# 任何预先给出的身份（环境变量或 --build-commit）都只是"候选值"，
# 必须与 manifest 精确一致（AUD11-02）；真正的身份来源是 manifest。
BUILD_COMMIT_OVERRIDE="$BUILD_COMMIT"
BUILD_COMMIT=""

# --- Python：manifest 校验器需要真实解释器（AUD11-04） ---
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
  echo "FAIL-STOP: no working Python 3 interpreter found (tried python3, python); the manifest validator cannot run (AUD11-04)" >&2
  exit 3
fi

STAMP="$(date +%Y%m%d-%H%M%S)"

# Q49：报告目录必须是**绝对路径**。compose 只把以 "." 或 "/" 开头的挂载源当作
# bind mount，其余一律按具名卷解析；裸相对名（默认值 release-reports）会让 release-check
# 服务直接报 "refers to undefined volume ...: invalid compose project"，连容器都不创建。
# PowerShell 孪生版本（release.ps1）用 Join-Path 生成绝对路径，两边在此对齐。
case "$REPORT_DIR" in
  /*) ;;
  *) REPORT_DIR="$PROJECT_ROOT/$REPORT_DIR" ;;
esac
mkdir -p "$REPORT_DIR"
# AUD10-03：compose 的 /reports 卷由该变量驱动，报告目录与 volume 严格一致。
export RELEASE_REPORTS_DIR="$REPORT_DIR"

# --- 0. 包身份门禁（AUD11-02）：单一校验器强制 schema/required artifacts/
#        production candidate/路径安全/SHA-256/backend+frontend+database 三身份；
#        先于任何停机、备份或写库。 ---
if [[ ! -f "$MANIFEST" ]]; then
  echo "FAIL-STOP: manifest not found: $MANIFEST - the release lane refuses to guess the build identity (AUD11-02)" >&2
  exit 3
fi
MANIFEST_JSON="$("$PYTHON_BIN" scripts/verify_release_manifest.py "$MANIFEST")"

read_manifest() {
  "$PYTHON_BIN" -c 'import json,sys; value=json.loads(sys.argv[1]).get(sys.argv[2]); print("" if value is None else value)' \
    "$MANIFEST_JSON" "$1"
}

BUILD_COMMIT="$(read_manifest build_commit)"
if [[ -z "$BUILD_COMMIT" ]]; then
  echo "FAIL-STOP: manifest validation returned no build_commit (AUD11-02)" >&2
  exit 3
fi
if [[ -n "${BUILD_COMMIT_OVERRIDE:-}" && "$BUILD_COMMIT_OVERRIDE" != "$BUILD_COMMIT" ]]; then
  echo "FAIL-STOP: --build-commit $BUILD_COMMIT_OVERRIDE does not match manifest build_commit $BUILD_COMMIT (AUD11-02)" >&2
  exit 3
fi
SCHEMA_VERSION="$(read_manifest schema_version)"
ARTIFACTS_VERIFIED="$(read_manifest artifacts_verified)"
echo "[release] 0/5 package verified: schema v$SCHEMA_VERSION, $ARTIFACTS_VERIFIED artifacts, backend+frontend identity"
echo "[release] build commit: $BUILD_COMMIT"

# --- 目标实例：从本机 .env 读（不用开发机 .env） ---
if [[ ! -f .env ]]; then echo ".env not found; refusing to guess the target database" >&2; exit 3; fi
DB_NAME="$(grep -E '^POSTGRES_DB=' .env | head -n1 | cut -d= -f2- | tr -d '\r')"
if [[ -z "$DB_NAME" ]]; then echo "POSTGRES_DB missing in .env" >&2; exit 3; fi
echo "[release] target database: $DB_NAME"

# --- 镜像身份（AUD11-01/02）：manifest 决定 compose 实际运行的 tag；两个应用
#     镜像都必须已 load，且 image ID 与 baked commit 与 manifest 一致 ---
BACKEND_IMAGE_REF="$(read_manifest backend_image)"
FRONTEND_IMAGE_REF="$(read_manifest frontend_image)"
BACKEND_IMAGE_ID="$(read_manifest backend_image_id)"
FRONTEND_IMAGE_ID="$(read_manifest frontend_image_id)"

parse_tag() {
  local ref="$1" prefix="$2"
  if [[ -z "$ref" ]]; then
    echo "FAIL-STOP: manifest has no image reference for '$prefix' (AUD11-02)" >&2
    return 3
  fi
  if [[ "$ref" != "$prefix"* ]]; then
    echo "FAIL-STOP: manifest image '$ref' is not a $prefix image (AUD11-02)" >&2
    return 3
  fi
  local tag="${ref#"$prefix"}"
  if [[ -z "$tag" || "$tag" == */* ]]; then
    echo "FAIL-STOP: manifest image '$ref' carries an unusable tag (AUD11-02)" >&2
    return 3
  fi
  printf '%s' "$tag"
}

if ! BACKEND_TAG="$(parse_tag "$BACKEND_IMAGE_REF" "$BACKEND_REPO_PREFIX")"; then exit 3; fi
if ! FRONTEND_TAG="$(parse_tag "$FRONTEND_IMAGE_REF" "$FRONTEND_REPO_PREFIX")"; then exit 3; fi
if [[ "$BACKEND_TAG" != "$FRONTEND_TAG" ]]; then
  echo "FAIL-STOP: manifest images use different tags ('$BACKEND_TAG' vs '$FRONTEND_TAG'); the compose project runs one tag for both (AUD11-02)" >&2
  exit 3
fi
export RELEASE_IMAGE_TAG="$BACKEND_TAG"
BACKEND_IMAGE="exampracticesystem-backend:$BACKEND_TAG"
FRONTEND_IMAGE="exampracticesystem-frontend:$FRONTEND_TAG"

assert_image_identity() {
  local role="$1" image="$2" expected_id="$3" commit_file="$4"
  if ! docker image inspect "$image" > /dev/null; then
    echo "FAIL-STOP: $role image $image is not loaded; the production lane never builds - docker load the package tar first (AUD11-01)" >&2
    exit 1
  fi
  local actual_id
  actual_id="$(docker image inspect --format '{{.Id}}' "$image")"
  if [[ "$actual_id" != "$expected_id" ]]; then
    echo "FAIL-STOP: $role image $image has id $actual_id but the manifest names $expected_id; refusing to release different content under a verified identity (AUD11-01)" >&2
    exit 1
  fi
  local baked
  baked="$(docker run --rm --entrypoint /bin/sh "$image" -c "cat $commit_file")"
  if [[ "$baked" != "$BUILD_COMMIT" ]]; then
    echo "FAIL-STOP: $role image $image was baked for commit '$baked' but the manifest names '$BUILD_COMMIT'; refusing to release a stale/wrong image (AUD11-01)" >&2
    exit 3
  fi
  echo "[release] image identity verified: $role $image @ $baked"
}

assert_image_identity "backend" "$BACKEND_IMAGE" "$BACKEND_IMAGE_ID" "$BACKEND_COMMIT_FILE"
assert_image_identity "frontend" "$FRONTEND_IMAGE" "$FRONTEND_IMAGE_ID" "$FRONTEND_COMMIT_FILE"

# --- Q142：数据库镜像身份必须贯穿实际发布，而不只是包内 ---
DATABASE_IMAGE_REF="$(read_manifest database_image)"
DATABASE_IMAGE_ID="$(read_manifest database_image_id)"
if [[ -z "$DATABASE_IMAGE_REF" || -z "$DATABASE_IMAGE_ID" ]]; then
  echo "FAIL-STOP: manifest has no database_image/database_image_id (schema v2, Q142)" >&2
  exit 3
fi
# Q142：直接读目标机**最终 Compose 渲染**的 services.db.image，不再手写解析
# `.env`（空白、export 前缀、引号、空进程变量覆盖等语义都以 Compose 为准）。
# Q143：先独立捕获渲染输出并**显式检查退出码**，再解析；不能把命令与解析放进
# 同一条管道后用 `|| true` 吞掉失败码（Compose 可能先输出完整 JSON 再以非零退出）。
COMPOSE_RENDER="$(docker compose config --format json 2>/dev/null)" || {
  echo "FAIL-STOP: docker compose config failed; refusing to release without a verifiable database image (Q142/Q143)" >&2
  exit 3
}
TARGET_DATABASE_IMAGE="$(printf '%s' "$COMPOSE_RENDER" | "$PYTHON_BIN" -c 'import json,sys; print(json.load(sys.stdin)["services"]["db"]["image"])' 2>/dev/null)" || TARGET_DATABASE_IMAGE=""
if [[ -z "$TARGET_DATABASE_IMAGE" ]]; then
  echo "FAIL-STOP: cannot render services.db.image from the target Compose config; refusing to release without a verifiable database image (Q142)" >&2
  exit 3
fi
if [[ "$TARGET_DATABASE_IMAGE" != "$DATABASE_IMAGE_REF" ]]; then
  echo "FAIL-STOP: target Compose would run database image '$TARGET_DATABASE_IMAGE' but the manifest names '$DATABASE_IMAGE_REF'; align POSTGRES_IMAGE/.env before releasing (Q142)" >&2
  exit 3
fi
if ! docker image inspect "$DATABASE_IMAGE_REF" > /dev/null; then
  echo "FAIL-STOP: database image $DATABASE_IMAGE_REF is not loaded; docker load the package database tar first (Q142)" >&2
  exit 1
fi
loaded_database_id="$(docker image inspect --format '{{.Id}}' "$DATABASE_IMAGE_REF" | tr -d '\r\n')"
if [[ "$loaded_database_id" != "$DATABASE_IMAGE_ID" ]]; then
  echo "FAIL-STOP: loaded database image id $loaded_database_id != manifest database_image_id $DATABASE_IMAGE_ID; refusing to migrate a database image that is not the delivered one (Q142)" >&2
  exit 1
fi
# 已运行的 db 容器若仍是旧镜像，迁移前必须显式重建（数据卷保留）——
# 不能因为本地 tag 正确就默认容器也换成了新镜像。
DB_CONTAINER_ID="$(docker compose ps -q db 2>/dev/null | head -n1 || true)"
if [[ -n "$DB_CONTAINER_ID" ]]; then
  RUNNING_DATABASE_ID="$(docker inspect --format '{{.Image}}' "$DB_CONTAINER_ID" | tr -d '\r\n')"
  if [[ "$RUNNING_DATABASE_ID" != "$DATABASE_IMAGE_ID" ]]; then
    echo "FAIL-STOP: running db container uses image $RUNNING_DATABASE_ID but the manifest names $DATABASE_IMAGE_ID; recreate it with the delivered image first: docker compose up -d --force-recreate db (the pgdata volume is kept), then re-run the release (Q142)" >&2
    exit 3
  fi
fi
echo "[release] database image identity verified: $DATABASE_IMAGE_REF @ $DATABASE_IMAGE_ID"

if [[ "$PHASE" == "all" || "$PHASE" == "database" ]]; then
  # --- 1. 停业务写入 ---
  echo "[release] 1/5 stopping backend/frontend..."
  docker compose stop backend frontend

  # --- 2. 备份并核验 ---
  echo "[release] 2/5 database backup..."
  BACKUP_PATH="$REPORT_DIR/before-upgrade-$STAMP.sql"
  bash scripts/backup.sh --output "$BACKUP_PATH"
  [[ -s "$BACKUP_PATH" ]] || { echo "FAIL-STOP: backup missing or empty" >&2; exit 1; }

  # --- 3. 生产车道不构建（AUD11-01）：镜像只能来自已验证的包 ---
  echo "[release] 3/5 no image build in the production lane (images come from the verified package)"

  # --- 4. database phase（失败绝不启动应用） ---
  echo "[release] 4/5 release-check --phase database..."
  docker compose --profile release-tools run --rm --no-deps --pull never release-check uv run --no-sync python scripts/release_check.py \
    --phase database --expect-database "$DB_NAME" --confirm-backup-taken \
    --expect-revision "$EXPECT_REVISION" \
    --build-commit "$BUILD_COMMIT" \
    --report-file "/reports/release-database-$STAMP.json"
fi

if [[ "$PHASE" == "all" || "$PHASE" == "service" ]]; then
  # --- 5a. 流量门禁第一步（AUD11-03）：无条件先收回 frontend。
  #         单独重跑 --phase service 时，前端可能本来就在对局域网服务。 ---
  echo "[release] 5/5 taking the LAN entry offline (frontend)..."
  docker compose stop frontend

  # --- 5b. 探针用的 backend 只绑回环：宿主/LAN 的 API 端口在验收前不可达 ---
  echo "[release] starting backend bound to 127.0.0.1 only (no LAN API during the probe)..."
  BACKEND_BIND_HOST=127.0.0.1 docker compose up -d --no-build backend

  # --- 5c. service phase（只读探针；失败立即下线 backend，LAN 入口从未打开） ---
  echo "[release] release-check --phase service..."
  set +e
  docker compose --profile release-tools run --rm --no-deps --pull never release-check uv run --no-sync python scripts/release_check.py \
    --phase service --expect-database "$DB_NAME" --build-commit "$BUILD_COMMIT" \
    --base-url http://backend:8000/api/v1 \
    --report-file "/reports/release-service-$STAMP.json"
  SERVICE_EXIT=$?
  set -euo pipefail
  if [[ "$SERVICE_EXIT" -ne 0 ]]; then
    echo "[release] service phase FAILED - taking the application offline (the LAN entry was never opened)"
    docker compose stop backend frontend
    echo "FAIL-STOP at step 'release-check --phase service' (exit code $SERVICE_EXIT); application stopped" >&2
    exit 1
  fi

  # --- 5d. 验收通过才切流（AUD11-03）：backend 回到默认绑定，frontend 开放 ---
  echo "[release] service probe passed - opening the LAN entry..."
  docker compose up -d --no-build backend
  docker compose up -d --no-build frontend
fi

echo ""
echo "[release] DONE"
echo "[release] reports: $REPORT_DIR"
