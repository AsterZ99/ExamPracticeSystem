#!/usr/bin/env bash
# AI P0 迁移演练：在**隔离测试库**上验证「全新库能完成 upgrade」与「downgrade 策略」。
#
# 对应：
#   - AC-AI-01「隔离 PostgreSQL 16 可启用 pgvector 并完成 upgrade；现有题目和成绩数据不变化」
#     （本文验证前半句：全新隔离库从空库跑到 head；后半句要等真实数据副本，见台账 §5）
#   - §14.2「迁移采用 expand-only…应用回滚通过关闭三个功能开关完成；不在紧急回滚中
#     删除 extension、资料或向量表」—— 因此演练的判据不是"能降回 0"，而是：
#       a) 最新一步 downgrade 必须能执行；
#       b) downgrade **不得**删除 extension；
#       c) downgrade/upgrade 往返**不得**破坏无关数据；
#       d) upgrade 往返后版本必须精确回到 head。
#
# 安全边界：脚本只操作 docker-compose.ai-test.yml 的测试库（回环端口、专用卷），
# 用独立口令与独立 SECRET_KEY 起 alembic，**不读仓库根的 .env**（cwd 固定为 backend/，
# 且 DATABASE_URL 由本脚本显式注入），因此拿不到生产凭据。
set -u

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$PROJECT_ROOT/backend"
ALEMBIC="$BACKEND_DIR/.venv/bin/alembic"
ENV_HELPER="$PROJECT_ROOT/scripts/ai_test_env.sh"
SENTINEL_TABLE="ai_drill_sentinel"

log()  { printf '\n=== %s ===\n' "$1"; }
ok()   { printf '  [ok]   %s\n' "$1"; }
bad()  { printf '  [FAIL] %s\n' "$1" >&2; exit 1; }

[ -x "$ALEMBIC" ] || bad "找不到 $ALEMBIC；先在 backend/ 下跑 uv sync"

DB_URL="$(bash "$ENV_HELPER" url)"

# ---- 身份守卫：目标必须是 127.0.0.1 上的 exam_system_ai_test，否则立刻停 ----
case "$DB_URL" in
  postgresql://*@127.0.0.1:*/exam_system_ai_test) ;;
  *) bad "DATABASE_URL 不是隔离测试库（$DB_URL），拒绝执行迁移演练" ;;
esac

ddl() { bash "$ENV_HELPER" psql -At -c "$1"; }

run_alembic() {
  # 独立口令/独立 SECRET_KEY，cwd 固定 backend/，DATABASE_URL 显式注入。
  ( cd "$BACKEND_DIR" && \
    DATABASE_URL="$DB_URL" \
    SECRET_KEY="ai-drill-only-secret-key-not-used-in-production-0001" \
    ADMIN_PASSWORD="ai-drill-only" \
    "$ALEMBIC" "$@" 2>&1 )
}

current_rev() { ddl "select version_num from alembic_version;" | tr -d '[:space:]'; }

log "0. 重置隔离测试库（全新空库，卷只删 $PROJECT_ROOT 的测试卷）"
bash "$ENV_HELPER" reset || bad "测试库重置失败"

log "1. 目标自检（失败即停，避免在错误目标上继续跑迁移）"
if [ "$(ddl 'select 1;' 2>/dev/null | tr -d '[:space:]')" != "1" ]; then
  bad "测试库连不上或返回异常；检查 scripts/ai_test_env.sh status"
fi
echo "  url_host=127.0.0.1  db=$(ddl 'select current_database();')"
echo "  server=$(ddl 'select version();')"
echo "  collation_actual=$(ddl "select coalesce(pg_database_collation_actual_version(oid),'NULL') from pg_database where datname = current_database();")"

log "2. 全新库上确认尚无 vector 扩展（扩展的创建者是迁移，不是脚本预装）"
# P0 时期这里是"脚本手工预装扩展，模拟迁移将来会做的事"。P1 的 032 落地之后，
# 手工预装会**遮住**真问题：它让"迁移到底建不建扩展"永远测不到。
# 所以改成先确认没有，再让迁移自己建。
EXT_BEFORE="$(ddl "select coalesce((select extversion from pg_extension where extname = 'vector'),'NONE');" | tr -d '[:space:]')"
[ "$EXT_BEFORE" = "NONE" ] || bad "全新空库上竟已存在 vector 扩展（$EXT_BEFORE）；演练前提不成立"
ok "全新库确认无 vector 扩展，扩展将由迁移建出"

log "3. 全新库从空跑到 head（AC-AI-01 的「完成 upgrade」）"
HEAD_REV="$(run_alembic heads | grep -E '^[0-9a-f]+ ' | head -1 | cut -d' ' -f1)"
[ -n "$HEAD_REV" ] || bad "无法解析 alembic head"
echo "  代码里的 head = $HEAD_REV"
UPGRADE_OUT="$(run_alembic upgrade head)"
printf '%s\n' "$UPGRADE_OUT" | tail -5 | sed 's/^/    /'
AFTER_UPGRADE="$(current_rev)"
[ "$AFTER_UPGRADE" = "$HEAD_REV" ] || bad "upgrade 后版本是 $AFTER_UPGRADE，期望 $HEAD_REV"
ok "空库 upgrade head 成功，版本 = $AFTER_UPGRADE"
EXT_AFTER_UP="$(ddl "select coalesce((select extversion from pg_extension where extname = 'vector'),'NONE');" | tr -d '[:space:]')"
[ "$EXT_AFTER_UP" != "NONE" ] || bad "upgrade head 之后 vector 扩展仍不存在，说明迁移没有建扩展（§14.2）"
ok "迁移已建出 vector 扩展，版本 $EXT_AFTER_UP"
TABLES="$(ddl "select count(*) from information_schema.tables where table_schema = 'public';" | tr -d '[:space:]')"
ok "public schema 建出 $TABLES 张表"

log "4. 放哨兵数据（用于验证 downgrade/upgrade 往返不破坏无关数据）"
ddl "create table if not exists $SENTINEL_TABLE (id integer primary key, note text);" >/dev/null
ddl "insert into $SENTINEL_TABLE (id, note) values (1, 'drill-sentinel') on conflict (id) do nothing;" >/dev/null
SENT_BEFORE="$(ddl "select count(*) from $SENTINEL_TABLE;" | tr -d '[:space:]')"
[ "$SENT_BEFORE" = "1" ] || bad "哨兵行没写进去"
ok "哨兵行 1 条"

log "5. downgrade -1（策略判据 a）"
DOWNGRADE_OUT="$(run_alembic downgrade -1)"
printf '%s\n' "$DOWNGRADE_OUT" | tail -3 | sed 's/^/    /'
AFTER_DOWNGRADE="$(current_rev)"
[ "$AFTER_DOWNGRADE" != "$HEAD_REV" ] || bad "downgrade -1 之后版本仍是 head（$HEAD_REV），降级没生效"
ok "downgrade -1 成功：$HEAD_REV -> $AFTER_DOWNGRADE"

EXT_AFTER_DOWN="$(ddl "select coalesce((select extversion from pg_extension where extname = 'vector'),'NONE');" | tr -d '[:space:]')"
[ "$EXT_AFTER_DOWN" = "$EXT_AFTER_UP" ] || bad "downgrade 之后 vector 扩展变了（$EXT_AFTER_UP -> $EXT_AFTER_DOWN），违反 §14.2 判据 b"
# 最新一步正是 032 的 downgrade，而 032 的 downgrade 是**有意留空**的（§14.2：回滚不删扩展），
# 所以这一条实测的就是"空操作 downgrade 不会顺手把扩展带走"。
ok "判据 b：downgrade 未删除 extension（仍为 $EXT_AFTER_DOWN；032 的 downgrade 是空操作）"

SENT_AFTER_DOWN="$(ddl "select count(*) from $SENTINEL_TABLE;" | tr -d '[:space:]')"
[ "$SENT_AFTER_DOWN" = "$SENT_BEFORE" ] || bad "downgrade 破坏了无关数据（哨兵 $SENT_BEFORE -> $SENT_AFTER_DOWN），违反判据 c"
ok "判据 c：downgrade 未动无关数据（哨兵仍 $SENT_AFTER_DOWN 条）"

log "6. 再 upgrade head（策略判据 d）"
run_alembic upgrade head | tail -3 | sed 's/^/    /'
AFTER_REUP="$(current_rev)"
[ "$AFTER_REUP" = "$HEAD_REV" ] || bad "往返后版本是 $AFTER_REUP，期望 $HEAD_REV"
ok "判据 d：往返后精确回到 $AFTER_REUP"

SENT_AFTER_UP="$(ddl "select count(*) from $SENTINEL_TABLE;" | tr -d '[:space:]')"
[ "$SENT_AFTER_UP" = "$SENT_BEFORE" ] || bad "往返后无关数据被破坏（哨兵 $SENT_BEFORE -> $SENT_AFTER_UP）"
ok "往返后哨兵仍 $SENT_AFTER_UP 条"

log "7. 清理哨兵表"
ddl "drop table if exists $SENTINEL_TABLE;" >/dev/null
ok "已删除 $SENTINEL_TABLE"

log "演练结论"
echo "  隔离库       : exam_system_ai_test @127.0.0.1"
echo "  vector 扩展  : $EXT_AFTER_UP"
echo "  head         : $HEAD_REV（空库 upgrade ✓ / downgrade -1 ✓ / 再 upgrade ✓）"
echo "  public 表数  : $TABLES"
echo "  判据 a/b/c/d : 全部通过"
echo
echo "=== DRILL PASSED ==="
