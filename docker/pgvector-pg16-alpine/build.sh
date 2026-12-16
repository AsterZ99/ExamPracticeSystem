#!/usr/bin/env bash
# 构建「postgres:16-alpine + pgvector」等效镜像，并输出可追溯的构建清单。
#
# 为什么把底座固定成**摘要**：
#   本镜像的全部价值在于「底座与生产逐项一致」。`postgres:16-alpine` 是可变 tag，
#   一旦上游重新发布，构建出来的就不再是等效镜像。固定摘要后底座漂移会立刻失败 —— 这是有意的。
#   要换底座（例如生产升到 16.16），显式传 BASE_IMAGE（新摘要）并重新走一遍验证脚本。
#
# 为什么源码包在宿主侧取：
#   GitHub 在本机不稳定，构建期下载会失败得莫名其妙；先在宿主侧取好、校验 sha256，
#   再让 Dockerfile 只做 COPY。取过一次之后可离线重复构建。
#
# 用法：
#   bash docker/pgvector-pg16-alpine/build.sh
#   BASE_IMAGE=postgres@sha256:<新摘要> IMAGE_TAG=xxx bash .../build.sh
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HERE/../.." && pwd)"

PGVECTOR_VERSION="0.8.6"
# 自测所得（上游 GitHub release tarball 不带官方校验值），用于防止源码包被换掉
PGVECTOR_SHA256="10bf9938906e5d643bbc4a7eea104b6f57ba4898e5b76b20e60484ea1d5a7f8f"
PGVECTOR_URL="https://github.com/pgvector/pgvector/archive/refs/tags/v${PGVECTOR_VERSION}.tar.gz"

# 与当前生产 docker-compose.yml 里的 `postgres:16-alpine` 同一摘要（2026-09-23 取）
BASE_IMAGE="${BASE_IMAGE:-postgres@sha256:721873c34ceb9f8d8fc265984940dc982404c105f19ad51be9fdc5970a6080ea}"
IMAGE_TAG="${IMAGE_TAG:-epcs-postgres-pgvector:16-alpine-${PGVECTOR_VERSION}}"
OUT_DIR="${OUT_DIR:-$REPO_ROOT/.docker-build}"
MANIFEST="$OUT_DIR/pgvector-image-manifest.json"

TARBALL="$HERE/pgvector-${PGVECTOR_VERSION}.tar.gz"

log()  { printf '[build] %s\n' "$1"; }
die()  { printf '[build] error: %s\n' "$1" >&2; exit 1; }

# ---- 1. 取源码包（已有则复用）并**始终**校验 sha256 ----
if [ ! -f "$TARBALL" ]; then
  log "下载 pgvector v${PGVECTOR_VERSION} ..."
  tmp="$TARBALL.part"
  curl -fsSL --retry 3 --retry-delay 2 --connect-timeout 20 --max-time 300 \
       -o "$tmp" "$PGVECTOR_URL" || die "下载失败：$PGVECTOR_URL（本机 GitHub 不稳，可挂 LAN 代理重试）"
  mv "$tmp" "$TARBALL"
fi

actual="$(sha256sum "$TARBALL" | cut -d' ' -f1)"
[ "$actual" = "$PGVECTOR_SHA256" ] || die "源码包 sha256 不符：期望 $PGVECTOR_SHA256，实际 $actual；拒绝构建"
log "源码包校验通过（sha256 ${actual:0:16}…）"

# ---- 2. 解析底座摘要（BASE_IMAGE 必须是摘要形式，防止可变 tag 悄悄漂移）----
case "$BASE_IMAGE" in
  *@sha256:*) ;;
  *) die "BASE_IMAGE 必须带 @sha256: 摘要，当前为 '$BASE_IMAGE'；等效镜像不允许底座漂移" ;;
esac
log "底座：$BASE_IMAGE"
docker image inspect "$BASE_IMAGE" >/dev/null 2>&1 || die "本地没有底座镜像 $BASE_IMAGE，先 docker pull 它"

base_pg_version="$(docker run --rm --entrypoint pg_config "$BASE_IMAGE" --version 2>/dev/null || echo unknown)"
log "底座 PostgreSQL：$base_pg_version"

# ---- 3. 构建 ----
# --provenance=false：BuildKit 默认会额外导出一个 attestation manifest，里面含**构建时间戳**，
# 于是 `docker image inspect .Id`（它报的是 manifest list 摘要）**每次构建都不一样**，
# 即使所有层都命中缓存、文件系统逐字节相同。本项目的发布链要按镜像 ID + baked commit 双比对，
# 一个会漂的 ID 会直接毁掉可复现性，所以关掉 attestation：
# 这样 `.Id` == 平台 manifest 摘要，只要内容不变就恒定。
log "开始构建 -> $IMAGE_TAG"
BUILD_LOG="$(mktemp)"
docker build \
  --provenance=false \
  --build-arg "POSTGRES_IMAGE=$BASE_IMAGE" \
  --build-arg "PGVECTOR_VERSION=$PGVECTOR_VERSION" \
  -t "$IMAGE_TAG" \
  "$HERE" 2>&1 | tee "$BUILD_LOG"

image_id="$(docker image inspect "$IMAGE_TAG" --format '{{.Id}}')"
cfg_digest="$(grep -oE 'exporting config sha256:[0-9a-f]+' "$BUILD_LOG" | tail -1 | awk '{print $3}')"
manifest_digest="$(grep -oE 'exporting manifest sha256:[0-9a-f]+' "$BUILD_LOG" | tail -1 | awk '{print $3}')"
[ -n "$manifest_digest" ] || die "无法从构建输出解析平台 manifest 摘要"
[ "$image_id" = "$manifest_digest" ] \
  || die "镜像 ID ($image_id) 与平台 manifest 摘要 ($manifest_digest) 不一致，说明 attestation 没关干净"
rm -f "$BUILD_LOG"
log "构建完成（内容摘要恒定）：$image_id"

# ---- 4. 构建期自检（镜像内直接断言，不依赖运行时）----
log "镜像内自检 ..."
docker run --rm --entrypoint sh "$IMAGE_TAG" -c '
  set -e
  pg_config --version
  test -f /usr/local/lib/postgresql/vector.so
  test -f /usr/local/share/postgresql/extension/vector.control
  echo "vector.control: $(grep default_version /usr/local/share/postgresql/extension/vector.control)"
  echo "sql 文件数: $(ls /usr/local/share/postgresql/extension/vector--*.sql | wc -l)"
  echo "bitcode: $(ls /usr/local/lib/postgresql/bitcode/vector 2>/dev/null | wc -l) 个文件"
  echo "构建工具残留检查: $(command -v gcc || echo 无 gcc) / $(command -v make || echo 无 make)"
'

# ---- 5. 写构建清单 ----
mkdir -p "$OUT_DIR"
cat > "$MANIFEST" <<JSON
{
  "image_tag": "$IMAGE_TAG",
  "image_id": "$image_id",
  "platform_manifest_digest": "$manifest_digest",
  "config_digest": "$cfg_digest",
  "base_image": "$BASE_IMAGE",
  "base_postgres_version": "$base_pg_version",
  "pgvector_version": "$PGVECTOR_VERSION",
  "pgvector_source_url": "$PGVECTOR_URL",
  "pgvector_source_sha256": "$PGVECTOR_SHA256",
  "built_at": "$(date -Iseconds)",
  "repo_commit": "$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
}
JSON
log "构建清单：$MANIFEST"
cat "$MANIFEST"
echo
echo "=== BUILD OK ==="
