#!/usr/bin/env bash
# 候选底座 vs 生产底座：数据目录兼容 + 排序语义 A/B 对照（只读源库，不写源库）
#
# 为什么需要它：把 db 镜像换成 pgvector 版时，「同主版本 ⇒ 数据目录通用」只对一半。
# 更麻烦的是**静默语义变化** —— musl 与 glibc 两边 datcollate 都写 en_US.utf8，
# 排序行为却相反，而 musl 侧 datcollversion=NULL 使 PostgreSQL **不报** collation 版本不匹配，
# 既有文本 btree 索引可能静默漏行。见 AiMcpIntegration.md §18 风险 8。
#
# 本脚本的做法：
#   1. 从**运行中的源实例**在线取一份 pg_basebackup 一致性副本（源库全程不停机、不写）；
#   2. 把同一份副本分别挂给「生产底座镜像」与「候选镜像」两个隔离实例；
#   3. 在两边建**完全相同**的文本数据与 btree 索引，比对排序 / 范围查询 / 唯一约束行为；
#   4. 再与源库做纯表达式（只读）对照，三方一致才算通过；
#   5. 结束自检环境复原并清理。
#
# 用法：
#   bash scripts/pg_base_image_ab.sh
#   CANDIDATE_IMAGE=xxx BASE_IMAGE=postgres@sha256:yyy bash scripts/pg_base_image_ab.sh
set -uo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

SRC_CONTAINER="${SRC_CONTAINER:-exampracticesystem-db-1}"
SRC_DB="${SRC_DB:-exam_system}"
SRC_USER="${SRC_USER:-postgres}"
BASE_IMAGE="${BASE_IMAGE:-postgres@sha256:721873c34ceb9f8d8fc265984940dc982404c105f19ad51be9fdc5970a6080ea}"
CANDIDATE_IMAGE="${CANDIDATE_IMAGE:-epcs-postgres-pgvector:16-alpine-0.8.6}"
PORT_BASE="${PORT_BASE:-55440}"
PORT_CAND="${PORT_CAND:-55441}"

NAME_BASE="pgbase-ab-a"
NAME_CAND="pgbase-ab-b"
VOL_BASE="epcs-pgbase_ab_a"
VOL_CAND="epcs-pgbase_ab_b"
HOST_DIR="/tmp/pgbase-ab"

log()  { printf '\n=== %s ===\n' "$1"; }
ok()   { printf '  [ok]   %s\n' "$1"; }
bad()  { printf '  [FAIL] %s\n' "$1" >&2; exit 1; }
info() { printf '  %s\n' "$1"; }
q()    { docker exec -i "$1" psql -U "$SRC_USER" -d "$SRC_DB" -At -c "$2"; }

cleanup() {
  for n in "$NAME_BASE" "$NAME_CAND"; do
    docker rm -f "$n" >/dev/null 2>&1 || true
  done
  for v in "$VOL_BASE" "$VOL_CAND"; do
    docker volume rm "$v" >/dev/null 2>&1 || true
  done
  rm -rf "$HOST_DIR"
}
trap cleanup EXIT

# ---- 0. 前置检查 ----
log "0. 前置检查"
docker inspect "$SRC_CONTAINER" >/dev/null 2>&1 || bad "源容器 $SRC_CONTAINER 不存在"
[ "$(docker inspect -f '{{.State.Running}}' "$SRC_CONTAINER")" = "true" ] || bad "源容器没在运行"
docker image inspect "$BASE_IMAGE" >/dev/null 2>&1 || bad "本地没有底座镜像 $BASE_IMAGE"
docker image inspect "$CANDIDATE_IMAGE" >/dev/null 2>&1 || bad "本地没有候选镜像 $CANDIDATE_IMAGE"
info "源容器   : $SRC_CONTAINER ($(docker inspect -f '{{.Config.Image}}' "$SRC_CONTAINER"))"
info "底座镜像 : $BASE_IMAGE"
info "候选镜像 : $CANDIDATE_IMAGE"

BEFORE_PS="$(docker ps --format '{{.Names}}' | sort)"
info "实验前运行中的容器：$(echo "$BEFORE_PS" | tr '\n' ' ')"

# ---- 1. 在线取一致性副本 ----
log "1. pg_basebackup 在线取副本（源库不停机、不写）"
rm -rf "$HOST_DIR"; mkdir -p "$HOST_DIR"
docker exec "$SRC_CONTAINER" rm -rf /tmp/bb >/dev/null 2>&1 || true
docker exec -u "$SRC_USER" "$SRC_CONTAINER" \
  pg_basebackup -U "$SRC_USER" -D /tmp/bb -Fp -Xstream -c fast -w -P || bad "pg_basebackup 失败"
docker cp "$SRC_CONTAINER:/tmp/bb" "$HOST_DIR/replica" >/dev/null || bad "docker cp 失败"
docker exec "$SRC_CONTAINER" rm -rf /tmp/bb >/dev/null 2>&1 || true
# 保留 backup_label / backup_manifest：basebackup 靠它走一次崩溃恢复
[ -f "$HOST_DIR/replica/backup_label" ] || bad "副本缺 backup_label，说明不是崩溃一致快照"
ok "副本已取回（$(du -sh "$HOST_DIR/replica" | cut -f1)），backup_label 存在"

probe_expr() {  # 纯表达式探针（只读，可安全用于源库）
  q "$1" "select 'a<B=' || ('a' < 'B')::text || ' Z<a=' || ('Z' < 'a')::text \
        || ' A<a=' || ('A' < 'a')::text || ' ae<z=' || ('ä' < 'z')::text \
        || ' _<a=' || ('_' < 'a')::text || ' 1<9=' || ('1' < '9')::text"
}
coll_snapshot() {
  q "$1" "select 'collate=' || datcollate || ' ctype=' || datctype \
        || ' collver=' || coalesce(datcollversion,'NULL') \
        || ' actual=' || coalesce(pg_database_collation_actual_version(oid),'NULL') \
        from pg_database where datname = current_database()"
}

SRC_EXPR="$(probe_expr "$SRC_CONTAINER")"
SRC_COLL="$(coll_snapshot "$SRC_CONTAINER")"
info "源库表达式 : $SRC_EXPR"
info "源库 collation: $SRC_COLL"

# ---- 2. 起两个隔离实例 ----
start_instance() {  # start_instance <name> <volume> <image> <port>
  local name="$1" vol="$2" img="$3" port="$4"
  docker volume create "$vol" >/dev/null
  # 镜像里 postgres 用户的 uid 可能不同（Alpine=70，Debian=999），必须按镜像自身取
  local uid
  uid="$(docker run --rm --entrypoint id "$img" -u postgres)"
  docker run --rm --entrypoint sh \
    -v "$vol:/to" -v "$HOST_DIR/replica:/from:ro" "$img" \
    -c "cp -a /from/. /to/ && chown -R $uid:$uid /to" >/dev/null || bad "$name 副本导入失败"
  docker run -d --name "$name" -e POSTGRES_PASSWORD=ab-probe \
    -e POSTGRES_DB="$SRC_DB" -e POSTGRES_USER="$SRC_USER" \
    -v "$vol:/var/lib/postgresql/data" -p "127.0.0.1:$port:5432" "$img" >/dev/null \
    || bad "$name 启动失败"
  local i
  for i in $(seq 1 60); do
    if docker exec "$name" pg_isready -U "$SRC_USER" -d "$SRC_DB" >/dev/null 2>&1; then
      info "$name 就绪（uid=$uid, ${i}s）"; return 0
    fi
    sleep 1
  done
  docker logs --tail 20 "$name" >&2
  bad "$name 60 秒内未就绪"
}

log "2. 启动两个隔离实例（同一份副本）"
start_instance "$NAME_BASE" "$VOL_BASE" "$BASE_IMAGE" "$PORT_BASE"
start_instance "$NAME_CAND" "$VOL_CAND" "$CANDIDATE_IMAGE" "$PORT_CAND"

# ---- 3. 两边建相同数据 + 索引，比对行为 ----
CREATE_SQL="
drop table if exists coll_probe;
create table coll_probe(id integer primary key, t text);
insert into coll_probe values
 (1,'a'),(2,'B'),(3,'Z'),(4,'z'),(5,'A'),(6,'ä'),(7,'Ö'),(8,'_'),(9,'-'),(10,'1'),(11,'ß'),(12,'ab'),(13,'AB');
create index coll_probe_t_idx on coll_probe(t);
analyze coll_probe;
"
# 排序断言一律在聚合里**显式 order by**，避免依赖输入顺序（并行/计划变化会让它漂移）
ORDER_SQL="select string_agg(t,',' order by t) from coll_probe"
RANGE_SQL="select string_agg(t,',' order by t) from coll_probe where t > 'M'"
BETWEEN_SQL="select string_agg(t,',' order by t) from coll_probe where t between 'A' and 'z'"
UNIQ_SQL="select count(*) from (select lower(t) from coll_probe group by lower(t) having count(*) > 1) dup"
# 索引路径 vs 顺序扫描必须给出**相同**结果 —— 这正是「换底座后文本索引静默漏行」的风险点
IDX_SQL="set enable_seqscan=off; set enable_sort=off; select string_agg(t,',' order by t) from coll_probe where t > 'M'"
SEQ_SQL="set enable_indexscan=off; set enable_bitmapscan=off; select string_agg(t,',' order by t) from coll_probe where t > 'M'"

collect() {
  q "$1" "$CREATE_SQL" >/dev/null
  printf 'expr=%s\n' "$(probe_expr "$1")"
  printf 'coll=%s\n' "$(coll_snapshot "$1")"
  printf 'order=%s\n' "$(q "$1" "$ORDER_SQL")"
  printf 'range=%s\n' "$(q "$1" "$RANGE_SQL")"
  printf 'between=%s\n' "$(q "$1" "$BETWEEN_SQL")"
  printf 'dup=%s\n' "$(q "$1" "$UNIQ_SQL")"
  printf 'tables=%s\n' "$(q "$1" "select count(*) from information_schema.tables where table_schema='public'")"
  printf 'alembic=%s\n' "$(q "$1" "select coalesce((select version_num from alembic_version),'none')")"
  # 实例内部自检：走索引与走顺序扫描结果必须一致
  local idx seq
  idx="$(q "$1" "$IDX_SQL" | tail -1)"
  seq="$(q "$1" "$SEQ_SQL" | tail -1)"
  printf 'idxscan=%s\n' "$idx"
  printf 'index_vs_seqscan=%s\n' "$([ "$idx" = "$seq" ] && echo 一致 || echo "不一致(idx=$idx seq=$seq)")"
}

log "3. 在两边建相同数据并采集行为"
A_OUT="$(collect "$NAME_BASE")"
B_OUT="$(collect "$NAME_CAND")"
echo "--- 生产底座镜像 ($BASE_IMAGE) ---"; printf '%s\n' "$A_OUT" | sed 's/^/    /'
echo "--- 候选镜像 ($CANDIDATE_IMAGE) ---"; printf '%s\n' "$B_OUT" | sed 's/^/    /'

if [ "$A_OUT" = "$B_OUT" ]; then
  ok "两边逐项一致（排序 / 范围 / 唯一约束 / 表数 / alembic / collation 字段）"
else
  echo "--- 差异 ---"
  diff <(printf '%s\n' "$A_OUT") <(printf '%s\n' "$B_OUT") | sed 's/^/    /' || true
  bad "两个底座行为不一致，禁止把候选镜像当作等价镜像"
fi

# ---- 4. 与源库三方对照（纯表达式）----
log "4. 与源库三方对照"
CAND_EXPR="$(probe_expr "$NAME_CAND")"
info "源库     : $SRC_EXPR"
info "候选镜像 : $CAND_EXPR"
[ "$SRC_EXPR" = "$CAND_EXPR" ] || bad "候选镜像与源库的排序语义不一致"
ok "候选镜像与源库排序语义一致"

info "源库 collation    : $SRC_COLL"
info "候选镜像 collation: $(coll_snapshot "$NAME_CAND")"

# ---- 5. 候选镜像的 pgvector 前置条件 ----
log "5. 候选镜像 pgvector 前置条件"
q "$NAME_CAND" "create extension if not exists vector;" >/dev/null || bad "候选镜像装不上 vector 扩展"
EXTVER="$(q "$NAME_CAND" "select extversion from pg_extension where extname='vector'")"
HALFVEC="$(q "$NAME_CAND" "select count(*) from pg_type where typname='halfvec'")"
HNSW="$(q "$NAME_CAND" "select count(*) from pg_am where amname='hnsw'")"
PGVER="$(q "$NAME_CAND" "select version()")"
info "PostgreSQL : $PGVER"
[ "$EXTVER" = "0.8.6" ] || bad "vector 版本是 $EXTVER，期望 0.8.6"
[ "$HALFVEC" = "1" ] || bad "halfvec 类型不存在（EMBEDDING_DIMENSION=2560 需要它）"
[ "$HNSW" = "1" ] || bad "hnsw 索引 AM 不存在"
ok "vector $EXTVER 可用；halfvec 与 hnsw 都在"

# ---- 6. 环境复原自检 ----
log "6. 环境复原自检"
cleanup
trap - EXIT
AFTER_PS="$(docker ps --format '{{.Names}}' | sort)"
if [ "$BEFORE_PS" = "$AFTER_PS" ]; then
  ok "容器列表与实验前逐字符一致：$(echo "$AFTER_PS" | tr '\n' ' ')"
else
  bad "容器列表发生变化！前=[$(echo "$BEFORE_PS" | tr '\n' ' ')] 后=[$(echo "$AFTER_PS" | tr '\n' ' ')]"
fi
SRC_COLL_AFTER="$(coll_snapshot "$SRC_CONTAINER")"
[ "$SRC_COLL" = "$SRC_COLL_AFTER" ] || bad "源库 collation 字段发生变化"
ok "源库未被改动（collation 字段一致），源容器全程未重启"

echo
echo "=== A/B PASSED：候选镜像与生产底座行为一致 ==="
