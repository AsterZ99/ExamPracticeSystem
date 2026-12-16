#!/usr/bin/env bash
# AI P0 预检：现有数据目录能否被 pgvector 镜像直接接管 + 扩展/维度前置条件。
#
# 对应 `docs/requirements/AiMcpIntegration.md`：
#   - §14.2「PostgreSQL 保持主版本 16，替换为固定版本/摘要的 pgvector 镜像或构建等效内部镜像。
#            发布前在数据库副本验证现有 pgdata 升级启动、CREATE EXTENSION vector、迁移…」
#   - AC-AI-01「隔离 PostgreSQL 16 可启用 pgvector 并完成 upgrade；现有题目和成绩数据不变化」
#   - AC-AI-03「测试环境无法连接生产数据库或生产原文目录」
#
# 数据来源是**在线一致性物理副本**（pg_basebackup），不是对运行中数据目录的 cp，
# 因此不需要停掉生产/开发实例，副本自身是崩溃一致的。
#
# 硬约束（改脚本时不要放松）：
#   1. 源侧只读：只对源容器做 SELECT / pg_basebackup / 在容器 /tmp 下写副本，
#      绝不 docker compose down、绝不挂写 exampracticesystem_pgdata、绝不改源库；
#   2. 探针实例只绑 127.0.0.1（不对局域网暴露），只挂副本卷；
#   3. 脚本结束必须清理探针容器与副本卷，源容器列表要恢复到运行前一致。
#
# 用法：
#   bash scripts/ai_p0_pgvector_precheck.sh                 # 默认参数
#   PGV_IMAGE=pgvector/pgvector@sha256:... bash scripts/ai_p0_pgvector_precheck.sh
set -u

SRC_CONTAINER="${SRC_CONTAINER:-exampracticesystem-db-1}"
PGV_IMAGE="${PGV_IMAGE:-pgvector/pgvector:pg16}"
COPY_IMAGE="${COPY_IMAGE:-postgres:16-alpine}"
PROBE="${PROBE:-epcs-pgv-probe}"
PROBE_VOL="${PROBE_VOL:-epcs_pgv_probe}"
HOST_BB="${HOST_BB:-/tmp/ai-p0-basebackup}"
CONTAINER_BB="${CONTAINER_BB:-/tmp/ai-p0-basebackup}"
PROBE_PORT="${PROBE_PORT:-55436}"

log() { printf '\n=== %s ===\n' "$1"; }

log "0. 源容器与源底座"
if ! docker inspect "$SRC_CONTAINER" >/dev/null 2>&1; then
  echo "源容器 $SRC_CONTAINER 不存在；先 docker compose up -d" >&2
  exit 2
fi
docker inspect --format 'source_image={{.Config.Image}} started={{.State.StartedAt}}' "$SRC_CONTAINER"
PGUSER="$(docker exec "$SRC_CONTAINER" sh -lc 'printf %s "$POSTGRES_USER"')"
PGDB="$(docker exec "$SRC_CONTAINER" sh -lc 'printf %s "$POSTGRES_DB"')"
echo "POSTGRES_USER=$PGUSER POSTGRES_DB=$PGDB"
BEFORE_PS="$(docker ps --format '{{.Names}}' | sort | tr '\n' ' ')"

log "1. 源库基线（迁移版本 / 关键表行数 / locale）"
docker exec -i "$SRC_CONTAINER" psql -U "$PGUSER" -d "$PGDB" -At <<'SQL' 2>&1 | sed 's/^/  /'
select 'server=' || version();
select 'alembic=' || version_num from alembic_version;
select 'db=' || datname || ' collate=' || datcollate || ' ctype=' || datctype || ' collversion=' || coalesce(datcollversion, 'NULL') from pg_database order by 1;
select 'questions=' || count(*) from questions;
select 'attempts=' || count(*) from attempts;
select 'banks=' || count(*) from question_banks;
SQL

log "2. pg_basebackup 生成一致性物理副本（在线，不停止源实例）"
docker exec "$SRC_CONTAINER" rm -rf "$CONTAINER_BB"
docker exec -u postgres "$SRC_CONTAINER" pg_basebackup -U "$PGUSER" -D "$CONTAINER_BB" -Fp -Xstream -c fast -w -P 2>&1 | tail -4
docker exec "$SRC_CONTAINER" du -sh "$CONTAINER_BB" 2>&1

log "3. 副本落到宿主隔离卷（属主改为 Debian 镜像的 postgres=999）"
rm -rf "$HOST_BB"
docker cp "$SRC_CONTAINER:$CONTAINER_BB" "$HOST_BB" >/dev/null
du -sh "$HOST_BB"
# 保留 backup_label / backup_manifest：basebackup 是崩溃一致性快照，需要靠 backup_label
# 走一次恢复；删掉它反而会跳过恢复、冒数据不一致的风险。
docker rm -f "$PROBE" >/dev/null 2>&1 || true
docker volume rm "$PROBE_VOL" >/dev/null 2>&1 || true
docker volume create "$PROBE_VOL" >/dev/null
docker run --rm --entrypoint sh \
  -v "$PROBE_VOL:/to" -v "$HOST_BB:/from:ro" "$COPY_IMAGE" \
  -c 'cp -a /from/. /to/ && chown -R 999:999 /to && echo "  copied_entries=$(ls /to | wc -l)"'

log "4. pgvector 镜像启动隔离实例（只绑 127.0.0.1:$PROBE_PORT）"
docker run -d --name "$PROBE" \
  -e POSTGRES_PASSWORD=probe-only-not-a-secret \
  -v "$PROBE_VOL:/var/lib/postgresql/data" \
  -p "127.0.0.1:$PROBE_PORT:5432" \
  "$PGV_IMAGE" >/dev/null
echo "probe_image=$(docker inspect --format '{{.Config.Image}}' "$PROBE")"
docker inspect --format 'probe_digest={{index .Image}}' "$PROBE" 2>/dev/null || true

log "5. 等待就绪（最多 60s）"
ready=0
for i in $(seq 1 60); do
  if docker exec "$PROBE" pg_isready -U "$PGUSER" -d "$PGDB" >/dev/null 2>&1; then ready=1; echo "ready_after=${i}s"; break; fi
  sleep 1
done
echo "ready=$ready"

log "6. 启动日志里的告警/错误（重点看 collation / locale）"
docker logs "$PROBE" 2>&1 | grep -i -E "warn|error|fatal|collation|locale|incompatib" | head -20 || echo "  (无匹配)"

log "7. 隔离实例内检查（版本 / 迁移版本 / 行数必须与源一致）"
if [ "$ready" = "1" ]; then
docker exec -i "$PROBE" psql -U "$PGUSER" -d "$PGDB" -At <<'SQL' 2>&1 | sed 's/^/  /'
select 'server=' || version();
select 'alembic=' || version_num from alembic_version;
select 'db=' || datname || ' collate=' || datcollate || ' ctype=' || datctype || ' collversion=' || coalesce(datcollversion, 'NULL') || ' actual=' || coalesce(pg_database_collation_actual_version(oid), 'NULL') from pg_database order by 1;
select 'questions=' || count(*) from questions;
select 'attempts=' || count(*) from attempts;
select 'banks=' || count(*) from question_banks;
SQL
else
  echo "  (实例未就绪，跳过)"
  docker logs "$PROBE" 2>&1 | tail -20 | sed 's/^/  /'
fi

log "8. CREATE EXTENSION vector 与维度前置条件（AC-AI-01 核心）"
if [ "$ready" = "1" ]; then
docker exec -i "$PROBE" psql -U "$PGUSER" -d "$PGDB" -At <<'SQL' 2>&1 | sed 's/^/  /'
create extension if not exists vector;
select 'ext=' || extname || ' ' || extversion from pg_extension where extname = 'vector';
select 'halfvec_type_count=' || count(*) from pg_type where typname = 'halfvec';
select 'hnsw_index_am=' || count(*) from pg_am where amname = 'hnsw';
SQL
else
  echo "  (实例未就绪，跳过)"
fi

log "9. 源库复核（副本实验必须零副作用）"
docker exec -i "$SRC_CONTAINER" psql -U "$PGUSER" -d "$PGDB" -At <<'SQL' 2>&1 | sed 's/^/  /'
select 'alembic=' || version_num from alembic_version;
select 'questions=' || count(*) from questions;
select 'attempts=' || count(*) from attempts;
SQL

log "10. 清理并核对环境复原"
docker rm -f "$PROBE" >/dev/null 2>&1 && echo "  probe container removed"
docker volume rm "$PROBE_VOL" >/dev/null 2>&1 && echo "  probe volume removed"
docker exec "$SRC_CONTAINER" rm -rf "$CONTAINER_BB" >/dev/null 2>&1 && echo "  in-container backup removed"
rm -rf "$HOST_BB" && echo "  host copy removed"
AFTER_PS="$(docker ps --format '{{.Names}}' | sort | tr '\n' ' ')"
echo "  before: $BEFORE_PS"
echo "  after : $AFTER_PS"
if [ "$BEFORE_PS" = "$AFTER_PS" ]; then echo "  containers_unchanged=yes"; else echo "  containers_unchanged=NO"; fi

echo
echo "=== DONE ==="
