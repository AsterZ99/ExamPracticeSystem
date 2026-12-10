#!/usr/bin/env bash
# 线上原地副本升级演练（R11-S3-1 的「数据不出机」版本）。
#
# 目的：在**生产宿主机本地**用一份临时副本，把「起点版本 → head」的升级与
# 「备份可恢复到起点」各跑一遍，证明候选包/迁移链在真实数据形态上可行。
#
# 数据边界（重要）：
#   * 只从**运行中的 db 容器**做一次只读 pg_dump，落盘在本地 WORK_DIR（权限 600）；
#   * 副本只灌进**临时容器**（独立网络、独立卷、不挂生产卷、不发布端口）；
#   * 演练结束删除临时容器/网络/卷与副本文件（除非 --keep-dump）；
#   * 报告 JSON 只含版本号、行数、镜像 ID、步骤状态——**不含任何题目/答案/用户内容**，
#     因此可以安全地外发评审。
#
# 不做的事：不停生产容器、不写生产库、不删生产卷、不 build、不 pull。
#
# 用法：
#   bash scripts/onsite_014_copy_drill.sh
#   bash scripts/onsite_014_copy_drill.sh --expected-revision 030      # 本机预发布实例
#   bash scripts/onsite_014_copy_drill.sh --report /tmp/drill.json --keep-dump
#
# 退出码：0 全通过；1 演练失败（报告里指出失败步骤）；3 前置条件不满足（未开始）。

set -euo pipefail

PROJECT_DIR="$(pwd)"
EXPECTED_REVISION="014"
MAX_UNRESOLVED="0"
KEEP_DUMP=0
WORK_DIR=""
REPORT_FILE=""
BACKEND_IMAGE="${BACKEND_IMAGE:-exampracticesystem-backend:latest}"
POSTGRES_IMAGE="${POSTGRES_IMAGE:-epcs-postgres-pgvector:16-alpine-0.8.6}"
DB_SERVICE="db"
STAMP="$(date +%Y%m%d-%H%M%S)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --expected-revision) EXPECTED_REVISION="$2"; shift 2 ;;
    --max-unresolved) MAX_UNRESOLVED="$2"; shift 2 ;;
    --backend-image) BACKEND_IMAGE="$2"; shift 2 ;;
    --postgres-image) POSTGRES_IMAGE="$2"; shift 2 ;;
    --work-dir) WORK_DIR="$2"; shift 2 ;;
    --report) REPORT_FILE="$2"; shift 2 ;;
    --keep-dump) KEEP_DUMP=1; shift ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

[[ -n "$WORK_DIR" ]] || WORK_DIR="${TMPDIR:-/tmp}/epcs-onsite-drill-$STAMP"
[[ -n "$REPORT_FILE" ]] || REPORT_FILE="$WORK_DIR/drill-report.json"
mkdir -p "$WORK_DIR"
chmod 700 "$WORK_DIR"

PG_NAME="epcs-drill-pg-$STAMP"
NET_NAME="epcs-drill-net-$STAMP"
ROLLBACK_DB="exam_system_rollback_drill"
STEP="bootstrap"
FAIL_REASON=""
DUMP_FILE=""
HEAD_REVISION=""
BAKED_COMMIT=""
SOURCE_REVISION=""
BASELINE_COUNTS=""
TARGET_COUNTS=""
VECTOR_VERSION=""
MIGRATION_OUTPUT=""

log() { printf '[drill] %s\n' "$*"; }
die_guard() { echo "[drill] FAIL-STOP (未开始): $*" >&2; exit 3; }

write_report() {
  local status="$1"
  python3 - "$REPORT_FILE" <<PY || true
import json, os, sys

report = {
    "status": "$status",
    "step": os.environ.get("DRILL_STEP", ""),
    "fail_reason": os.environ.get("DRILL_FAIL_REASON", ""),
    "started_at": os.environ.get("DRILL_STARTED_AT", ""),
    "finished_at": os.environ.get("DRILL_FINISHED_AT", ""),
    "expected_start_revision": os.environ.get("DRILL_EXPECTED", ""),
    "source_revision": os.environ.get("DRILL_SOURCE_REVISION", ""),
    "head_revision": os.environ.get("DRILL_HEAD_REVISION", ""),
    "baked_commit": os.environ.get("DRILL_BAKED_COMMIT", ""),
    "backend_image": os.environ.get("DRILL_BACKEND_IMAGE", ""),
    "postgres_image": os.environ.get("DRILL_POSTGRES_IMAGE", ""),
    "vector_version": os.environ.get("DRILL_VECTOR_VERSION", ""),
    "baseline_counts": json.loads(os.environ.get("DRILL_BASELINE_COUNTS") or "{}"),
    "post_upgrade_counts": json.loads(os.environ.get("DRILL_TARGET_COUNTS") or "{}"),
    "migration_output_tail": os.environ.get("DRILL_MIGRATION_OUTPUT", ""),
    "dump_kept": os.environ.get("DRILL_KEEP_DUMP", "0") == "1",
    "dump_path": os.environ.get("DRILL_DUMP_PATH", ""),
}
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    json.dump(report, handle, ensure_ascii=False, indent=2, sort_keys=True)
    handle.write("\n")
PY
}

cleanup() {
  local rc=$?
  if [[ -n "$PG_NAME" ]]; then docker rm -f "$PG_NAME" >/dev/null 2>&1 || true; fi
  if [[ -n "$NET_NAME" ]]; then docker network rm "$NET_NAME" >/dev/null 2>&1 || true; fi
  if [[ "$KEEP_DUMP" -ne 1 && -n "$DUMP_FILE" && -f "$DUMP_FILE" ]]; then
    rm -f "$DUMP_FILE"
  fi
  DRILL_FINISHED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)" DRILL_STEP="$STEP" \
    DRILL_FAIL_REASON="$FAIL_REASON" DRILL_KEEP_DUMP="$KEEP_DUMP" \
    DRILL_DUMP_PATH="${DUMP_FILE:-}" \
    DRILL_SOURCE_REVISION="$SOURCE_REVISION" DRILL_HEAD_REVISION="$HEAD_REVISION" \
    DRILL_BAKED_COMMIT="$BAKED_COMMIT" DRILL_BACKEND_IMAGE="$BACKEND_IMAGE" \
    DRILL_POSTGRES_IMAGE="$POSTGRES_IMAGE" DRILL_VECTOR_VERSION="$VECTOR_VERSION" \
    DRILL_BASELINE_COUNTS="$BASELINE_COUNTS" DRILL_TARGET_COUNTS="$TARGET_COUNTS" \
    DRILL_MIGRATION_OUTPUT="$MIGRATION_OUTPUT" \
    write_report "$([[ $rc -eq 0 ]] && echo pass || echo fail)"
  if [[ "$KEEP_DUMP" -ne 1 ]]; then
    log "报告: $REPORT_FILE（不含业务数据，可外发）"
  else
    log "报告: $REPORT_FILE；副本保留在 $DUMP_FILE（含业务数据，请自行销毁）"
  fi
  exit $rc
}
trap cleanup EXIT

fail() {
  STEP="$1"; FAIL_REASON="$2"
  echo "[drill] FAILED at step '$STEP': $FAIL_REASON" >&2
  exit 1
}

DRILL_STARTED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
export DRILL_STARTED_AT DRILL_EXPECTED="$EXPECTED_REVISION"

# --- 0. 前置检查（全部只读） ---
STEP="preflight"
command -v docker >/dev/null 2>&1 || die_guard "找不到 docker"
docker compose version >/dev/null 2>&1 || die_guard "找不到 docker compose"
[[ -f docker-compose.yml ]] || die_guard "当前目录不是 Compose 项目目录（缺 docker-compose.yml）"
[[ -f .env ]] || die_guard "缺 .env（沿用线上实例的配置）"
docker compose ps -q "$DB_SERVICE" >/dev/null 2>&1 || die_guard "db 服务未运行"
DB_CID="$(docker compose ps -q "$DB_SERVICE")"
[[ -n "$DB_CID" ]] || die_guard "db 容器未运行"

docker image inspect "$BACKEND_IMAGE" >/dev/null 2>&1 \
  || die_guard "backend 镜像 $BACKEND_IMAGE 不在本机；先按线路图阶段 A 从包内 load"
docker image inspect "$POSTGRES_IMAGE" >/dev/null 2>&1 \
  || die_guard "数据库镜像 $POSTGRES_IMAGE 不在本机；先 load postgres-pgvector-16-alpine.tar"

DB_NAME="$(grep -E '^POSTGRES_DB=' .env | head -n1 | cut -d= -f2- | tr -d '\r')"
DB_USER="$(grep -E '^POSTGRES_USER=' .env | head -n1 | cut -d= -f2- | tr -d '\r')"
DB_PASSWORD="$(grep -E '^POSTGRES_PASSWORD=' .env | head -n1 | cut -d= -f2- | tr -d '\r')"
[[ -n "$DB_NAME" && -n "$DB_USER" && -n "$DB_PASSWORD" ]] \
  || die_guard "无法从 .env 读取 POSTGRES_DB/USER/PASSWORD"

psql_prod() {
  docker compose exec -T "$DB_SERVICE" \
    sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$1"' -- "$1"
}
psql_drill() {
  docker exec -i "$PG_NAME" psql -U "$DB_USER" -d "$1" -tAc "$2"
}

# --- 1. 起点确认（只读） ---
STEP="read-start-revision"
SOURCE_REVISION="$(psql_prod "select version_num from alembic_version" | tr -d '\r\n ')"
[[ "$SOURCE_REVISION" == "$EXPECTED_REVISION" ]] \
  || fail "$STEP" "线上库起点是 '$SOURCE_REVISION'，与 --expected-revision '$EXPECTED_REVISION' 不符；请先确认口径"
log "起点确认: alembic=$SOURCE_REVISION"

# --- 2. 基线计数（只读） ---
STEP="baseline-counts"
BASELINE_COUNTS="$(psql_prod "select json_build_object(
  'users',(select count(*) from users),
  'banks',(select count(*) from question_banks),
  'questions',(select count(*) from questions),
  'exams',(select count(*) from exams),
  'attempts',(select count(*) from attempts),
  'practice',(select count(*) from practice_attempts),
  'wrongs',(select count(*) from wrongs))" | tr -d '\r\n')"
[[ -n "$BASELINE_COUNTS" ]] || fail "$STEP" "无法读取基线计数"
log "基线计数: $BASELINE_COUNTS"

# --- 3. 只读导出（数据留在本机） ---
STEP="pg-dump"
DUMP_FILE="$WORK_DIR/prod-copy-$STAMP.sql"
# --if-exists 让副本既能恢复到已有对象的库，也能恢复到全新空库（演练用）
docker compose exec -T "$DB_SERVICE" sh -c 'pg_dump --clean --if-exists -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$DUMP_FILE" \
  || fail "$STEP" "pg_dump 失败"
chmod 600 "$DUMP_FILE"
[[ -s "$DUMP_FILE" ]] || fail "$STEP" "副本为空"
log "副本: $DUMP_FILE ($(wc -c < "$DUMP_FILE") bytes, 权限 600)"

# --- 4. 起临时数据库（独立网络/卷，不挂生产卷） ---
STEP="start-temp-db"
docker network create "$NET_NAME" >/dev/null
docker run -d --name "$PG_NAME" --network "$NET_NAME" \
  -e POSTGRES_DB="$DB_NAME" -e POSTGRES_USER="$DB_USER" -e POSTGRES_PASSWORD="$DB_PASSWORD" \
  "$POSTGRES_IMAGE" >/dev/null
for _ in $(seq 1 60); do
  docker exec "$PG_NAME" pg_isready -U "$DB_USER" -d "$DB_NAME" >/dev/null 2>&1 && break
  sleep 2
done
docker exec "$PG_NAME" pg_isready -U "$DB_USER" -d "$DB_NAME" >/dev/null 2>&1 \
  || fail "$STEP" "临时数据库未就绪"
log "临时数据库已就绪: $PG_NAME"

# --- 5. 恢复副本并核对起点 ---
STEP="restore-copy"
docker exec -i "$PG_NAME" psql -U "$DB_USER" -d "$DB_NAME" -v ON_ERROR_STOP=1 < "$DUMP_FILE" >/dev/null \
  || fail "$STEP" "恢复副本失败"
RESTORED_REVISION="$(psql_drill "$DB_NAME" "select version_num from alembic_version" | tr -d '\r\n ')"
[[ "$RESTORED_REVISION" == "$EXPECTED_REVISION" ]] \
  || fail "$STEP" "恢复后版本是 '$RESTORED_REVISION'，期望 '$EXPECTED_REVISION'"
log "副本恢复完成: alembic=$RESTORED_REVISION"

# --- 6. 用 release_check 跑 database 阶段（与真升级同一套逻辑） ---
STEP="release-check-database"
BAKED_COMMIT="$(docker run --rm --entrypoint /bin/sh "$BACKEND_IMAGE" -c 'cat /app/release_build_commit.txt' | tr -d '\r\n')"
[[ -n "$BAKED_COMMIT" ]] || fail "$STEP" "读取镜像 baked commit 失败"
HEAD_REVISION="$(docker run --rm --entrypoint /bin/sh "$BACKEND_IMAGE" \
  -c 'uv run --no-sync alembic heads' 2>/dev/null | tr -d '\r' | head -n1 | awk '{print $1}')"
[[ -n "$HEAD_REVISION" ]] || fail "$STEP" "读取 head revision 失败"
log "镜像 commit=$BAKED_COMMIT head=$HEAD_REVISION"

set +e
MIGRATION_OUTPUT="$(docker run --rm --network "$NET_NAME" \
  -e DATABASE_URL="postgresql://$DB_USER:$DB_PASSWORD@$PG_NAME:5432/$DB_NAME" \
  -e SECRET_KEY="drill-only-secret-key-with-at-least-32-chars" \
  -e ADMIN_PASSWORD="drill-only-password" \
  -e STATISTICS_FACT_WRITES=false -e STATISTICS_FACT_READS=false \
  -v "$WORK_DIR:/reports" \
  "$BACKEND_IMAGE" uv run --no-sync python scripts/release_check.py \
    --phase database --expect-database "$DB_NAME" \
    --expect-revision "$EXPECTED_REVISION" \
    --max-unresolved "$MAX_UNRESOLVED" \
    --confirm-backup-taken --build-commit "$BAKED_COMMIT" \
    --report-file /reports/release-database-drill.json 2>&1)"
RC=$?
set -e
MIGRATION_OUTPUT="$(printf '%s' "$MIGRATION_OUTPUT" | tail -c 4000)"
if [[ "$RC" -ne 0 ]]; then
  fail "$STEP" "release_check --phase database 退出码 $RC（详见 $WORK_DIR/release-database-drill.json 与报告尾部）"
fi
log "迁移完成: $SOURCE_REVISION -> head"

# --- 7. 升级后核对 ---
STEP="verify-after-upgrade"
FINAL_REVISION="$(psql_drill "$DB_NAME" "select version_num from alembic_version" | tr -d '\r\n ')"
[[ "$FINAL_REVISION" == "$HEAD_REVISION" ]] \
  || fail "$STEP" "升级后版本 '$FINAL_REVISION' != head '$HEAD_REVISION'"
VECTOR_VERSION="$(psql_drill "$DB_NAME" "select coalesce(extversion,'') from pg_extension where extname='vector'" | tr -d '\r\n ')"
[[ -n "$VECTOR_VERSION" ]] || fail "$STEP" "升级后 vector 扩展不存在"
TARGET_COUNTS="$(psql_drill "$DB_NAME" "select json_build_object(
  'users',(select count(*) from users),
  'banks',(select count(*) from question_banks),
  'questions',(select count(*) from questions),
  'exams',(select count(*) from exams),
  'attempts',(select count(*) from attempts),
  'practice',(select count(*) from practice_attempts),
  'wrongs',(select count(*) from wrongs))" | tr -d '\r\n')"
[[ "$TARGET_COUNTS" == "$BASELINE_COUNTS" ]] \
  || fail "$STEP" "升级后行数与基线不一致：baseline=$BASELINE_COUNTS target=$TARGET_COUNTS"
log "升级后核对通过: alembic=$FINAL_REVISION vector=$VECTOR_VERSION 行数与基线一致"

# --- 8. 回滚演练：同一副本恢复到起点版本 ---
STEP="rollback-drill"
docker exec -i "$PG_NAME" psql -U "$DB_USER" -d postgres -v ON_ERROR_STOP=1 \
  -c "CREATE DATABASE $ROLLBACK_DB" >/dev/null || fail "$STEP" "创建回滚演练库失败"
docker exec -i "$PG_NAME" psql -U "$DB_USER" -d "$ROLLBACK_DB" -v ON_ERROR_STOP=1 < "$DUMP_FILE" >/dev/null \
  || fail "$STEP" "恢复到回滚演练库失败"
ROLLBACK_REVISION="$(psql_drill "$ROLLBACK_DB" "select version_num from alembic_version" | tr -d '\r\n ')"
[[ "$ROLLBACK_REVISION" == "$EXPECTED_REVISION" ]] \
  || fail "$STEP" "回滚库版本 '$ROLLBACK_REVISION' != '$EXPECTED_REVISION'"
ROLLBACK_COUNTS="$(psql_drill "$ROLLBACK_DB" "select json_build_object(
  'users',(select count(*) from users),
  'questions',(select count(*) from questions),
  'attempts',(select count(*) from attempts))" | tr -d '\r\n')"
log "回滚演练通过: 备份可恢复到 $EXPECTED_REVISION（计数 $ROLLBACK_COUNTS）"

STEP="done"
log "全部通过：副本可在真实数据形态下 $EXPECTED_REVISION -> $HEAD_REVISION，且备份可恢复到起点"
