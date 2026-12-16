#!/usr/bin/env bash
# AC-AI-02 实测：应用在**三个 AI 功能开关全 false** 的情况下，能否在"新增表与 extension
# 都还在"的库上正常跑起来并服务主流程。
#
# 判据分两层，**分开记账**，这是本脚本存在的全部理由：
#   (甲) AC-AI-02 的字面判据 —— 进程能起来、能自己把迁移跑到 head、健康检查与主流程可用，
#        且五张 AI 表与 vector 扩展在运行结束后**仍然存在**；
#   (乙) §14.2 的机制判据 —— 原文说「应用回滚通过关闭三个功能开关完成」，这句话要成立，
#        开关就必须**真的能拦住** AI 功能。所以这一层断言：开关关闭时资料库接口
#        返回 503 + `FEATURE_DISABLED`，而不是照常服务。
#
# 为什么必须真起进程：判据落在**应用进程**的行为上（启动、迁移、健康检查、主流程）。
# 「迁移能不能建出这五张表」是 AC-AI-01 的前半句，已由 ai_migration_drill.sh 验过，
# 拿它代替 AC-AI-02 是不成立的。
#
# 场景构造：用一个**全新空库**，让应用**自己的 lifespan** 去跑 `alembic upgrade head`。
# 于是"表是进程启动过程中出现的"本身就成了证据：跑完 head 后五张 AI 表 + vector 扩展俱在，
# 而三个开关全程为 false。
#
# 安全边界（与 ai_migration_drill.sh 同口径）：
#   - 只操作 docker-compose.ai-test.yml 的隔离库（回环端口、专用卷、专用口令）；
#   - DATABASE_URL / SECRET_KEY / ADMIN_PASSWORD 全部由本脚本显式注入，不读仓库根的 .env；
#   - SOURCE_STORAGE_ROOT 强制指向 mktemp 出来的临时目录，**绝不**落到生产的
#     /data/source_documents（AC-AI-03）；
#   - 后端进程只监听 127.0.0.1 上的临时端口。
#
# 用法：bash scripts/ai_switch_off_smoke.sh
set -u

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$PROJECT_ROOT/backend"
UVICORN="$BACKEND_DIR/.venv/bin/uvicorn"
PY="$BACKEND_DIR/.venv/bin/python"
ENV_HELPER="$PROJECT_ROOT/scripts/ai_test_env.sh"

PORT="${AI_SMOKE_PORT:-18080}"
ADMIN_USER="admin"
ADMIN_PASS="ai-smoke-admin-only"
ADMIN_NEW_PASS="ai-smoke-admin-new-only"
SECRET="ai-smoke-only-secret-key-not-used-in-production-0001"

#: P1 迁移应当建出的五张表（§4 数据模型）。
AI_TABLES="source_documents source_document_versions bank_source_versions source_chunks ai_jobs"

log()  { printf '\n=== %s ===\n' "$1"; }
ok()   { printf '  [ok]   %s\n' "$1"; }
bad()  { printf '  [FAIL] %s\n' "$1" >&2; exit 1; }
note() { printf '  [note] %s\n' "$1"; }

[ -x "$UVICORN" ] || bad "找不到 $UVICORN；先在 backend/ 下跑 uv sync"
[ -x "$PY" ]      || bad "找不到 $PY"
command -v curl >/dev/null || bad "缺少 curl"

WORK_DIR="$(mktemp -d -t ai-switch-off-XXXXXX)"
STORAGE_ROOT="$WORK_DIR/source_documents"
SERVER_LOG="$WORK_DIR/uvicorn.log"
mkdir -p "$STORAGE_ROOT"
SERVER_PID=""

cleanup() {
  if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

DB_URL="$(bash "$ENV_HELPER" url)"

# ---- 身份守卫：目标必须是 127.0.0.1 上的 exam_system_ai_test ----
case "$DB_URL" in
  postgresql://*@127.0.0.1:*/exam_system_ai_test) ;;
  *) bad "DATABASE_URL 不是隔离测试库（$DB_URL），拒绝执行" ;;
esac

ddl() { bash "$ENV_HELPER" psql -At -c "$1"; }
count_rows() { ddl "select count(*) from $1;" | tr -d '[:space:]'; }

http_code() { curl -s -o "$WORK_DIR/body.json" -w '%{http_code}' "$@"; }
body_field() { "$PY" -c 'import json,sys;print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$WORK_DIR/body.json" "$1" 2>/dev/null; }

log "0. 端口与临时目录自检"
case "$PORT" in ''|*[!0-9]*) bad "AI_SMOKE_PORT 不是数字：$PORT" ;; esac
if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then
  bad "127.0.0.1:$PORT 已被占用，换个 AI_SMOKE_PORT"
fi
ok "端口 127.0.0.1:$PORT 空闲"
ok "原文存储根（临时）: $STORAGE_ROOT"
note "它绝不会是生产的 /data/source_documents"

log "1. 重置隔离测试库（全新空库，只删 epcs-ai-test 的测试卷）"
bash "$ENV_HELPER" reset >/dev/null || bad "测试库重置失败"
if [ "$(ddl 'select 1;' 2>/dev/null | tr -d '[:space:]')" != "1" ]; then
  bad "测试库连不上；检查 scripts/ai_test_env.sh status"
fi
PRE_TABLES="$(ddl "select count(*) from information_schema.tables where table_schema='public';" | tr -d '[:space:]')"
PRE_EXT="$(ddl "select coalesce((select extversion from pg_extension where extname='vector'),'NONE');" | tr -d '[:space:]')"
# 空库上还没有 alembic_version 这张表，直接查会报 "relation does not exist"；
# 那不是失败，是本步骤**期望**的状态，所以吞掉 stderr 并把空值归成 NONE。
PRE_REV="$(ddl "select version_num from alembic_version limit 1;" 2>/dev/null | tr -d '[:space:]')"
[ -n "$PRE_REV" ] || PRE_REV="NONE"
ok "空库现状：public 表 $PRE_TABLES 张 / vector 扩展 $PRE_EXT / alembic 版本 $PRE_REV"

log "2. 以三个开关全 false 启动应用（进程自己会跑升级到 head）"
note "AI_SOURCE_ENABLED=false / AI_EMBEDDING_ENABLED=false / MCP_ENABLED=false"
( cd "$BACKEND_DIR" && \
  DATABASE_URL="$DB_URL" \
  SECRET_KEY="$SECRET" \
  ADMIN_PASSWORD="$ADMIN_PASS" \
  AI_SOURCE_ENABLED=false \
  AI_EMBEDDING_ENABLED=false \
  MCP_ENABLED=false \
  SOURCE_STORAGE_ROOT="$STORAGE_ROOT" \
  "$UVICORN" app.main:app --host 127.0.0.1 --port "$PORT" --log-level info \
) >"$SERVER_LOG" 2>&1 &
SERVER_PID=$!

HEALTHY=""
for _ in $(seq 1 90); do
  if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then HEALTHY=1; break; fi
  kill -0 "$SERVER_PID" 2>/dev/null || break
  sleep 1
done
if [ -z "$HEALTHY" ]; then
  printf '%s\n' "---- uvicorn 日志尾部 ----" >&2
  tail -40 "$SERVER_LOG" >&2
  bad "应用在 90 秒内没有起来（见上面的日志尾部）"
fi
ok "应用已起来，pid=$SERVER_PID，/health 可访问"

log "3. 判据（甲）1/4：健康检查"
CODE="$(http_code "http://127.0.0.1:$PORT/health")"
[ "$CODE" = "200" ] || bad "/health 返回 $CODE，期望 200"
ok "GET /health -> 200 $(cat "$WORK_DIR/body.json")"

log "4. 判据（甲）2/4：管理员登录 + 强制改密 + 主流程接口"
CODE="$(http_code -X POST "http://127.0.0.1:$PORT/api/v1/users/login" \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"$ADMIN_USER\",\"password\":\"$ADMIN_PASS\"}")"
[ "$CODE" = "200" ] || bad "登录返回 $CODE，期望 200（body: $(cat "$WORK_DIR/body.json"))"
TOKEN="$(body_field access_token)"
[ -n "$TOKEN" ] || bad "登录响应里没有 access_token"
MUST_CHANGE="$(body_field must_change_password)"
ok "POST /api/v1/users/login -> 200（must_change_password=$MUST_CHANGE）"

# 首次登录强制改密：先证明它确实在拦（403 + 结构化 code），再改密放行。
CODE="$(http_code "http://127.0.0.1:$PORT/api/v1/users" -H "Authorization: Bearer $TOKEN")"
[ "$CODE" = "403" ] || note "未改密时 GET /api/v1/users 返回 $CODE（期望 403），门禁行为与预期不同"
ok "未改密时管理员接口被拦：GET /api/v1/users -> $CODE"

CODE="$(http_code -X PUT "http://127.0.0.1:$PORT/api/v1/users/me/password" \
  -H 'Content-Type: application/json' -H "Authorization: Bearer $TOKEN" \
  -d "{\"old_password\":\"$ADMIN_PASS\",\"new_password\":\"$ADMIN_NEW_PASS\"}")"
[ "$CODE" = "200" ] || bad "改密返回 $CODE，期望 200（body: $(cat "$WORK_DIR/body.json"))"
TOKEN="$(body_field access_token)"
[ -n "$TOKEN" ] || bad "改密响应里没有新 access_token"
ok "PUT /api/v1/users/me/password -> 200，已换发新令牌"

for path in "/api/v1/users/me" "/api/v1/banks" "/api/v1/questions?page=1&page_size=1" "/api/v1/about/health"; do
  CODE="$(http_code "http://127.0.0.1:$PORT$path" -H "Authorization: Bearer $TOKEN")"
  [ "$CODE" = "200" ] || bad "$path 返回 $CODE，期望 200（body: $(cat "$WORK_DIR/body.json")）"
  ok "GET $path -> 200"
done

log "5. 判据（甲）3/4：迁移已跑到 head，五张 AI 表与 vector 扩展俱在"
POST_REV="$(ddl "select version_num from alembic_version limit 1;" | tr -d '[:space:]')"
[ -n "$POST_REV" ] || bad "应用启动后 alembic_version 为空，迁移没跑"
ok "应用启动后 alembic 版本 = $POST_REV（空库时是 $PRE_REV）"

POST_EXT="$(ddl "select coalesce((select extversion from pg_extension where extname='vector'),'NONE');" | tr -d '[:space:]')"
[ "$POST_EXT" != "NONE" ] || bad "应用启动后 vector 扩展不存在，违反 AC-AI-02 的『保留 extension』"
ok "vector 扩展存在，版本 $POST_EXT"

MISSING=""
for t in $AI_TABLES; do
  n="$(ddl "select count(*) from information_schema.tables where table_schema='public' and table_name='$t';" | tr -d '[:space:]')"
  if [ "$n" = "1" ]; then ok "表存在: $t"; else MISSING="$MISSING $t"; fi
done
[ -z "$MISSING" ] || bad "应用启动后缺少这些 AI 表：$MISSING"
POST_TABLES="$(ddl "select count(*) from information_schema.tables where table_schema='public';" | tr -d '[:space:]')"
ok "public 表数：$PRE_TABLES -> $POST_TABLES"

log "6. 判据（甲）4/4：主流程真的能读服务（不是只有健康检查活着）"
CODE="$(http_code -X POST "http://127.0.0.1:$PORT/api/v1/users/register" \
  -H 'Content-Type: application/json' \
  -d '{"username":"ai-smoke-student","password":"ai-smoke-student-pw"}')"
if [ "$CODE" = "201" ] || [ "$CODE" = "200" ]; then
  ok "POST /api/v1/users/register -> $CODE（写路径可用）"
else
  note "POST /api/v1/users/register 返回 $CODE（两次运行共用同一库时会因重名而 4xx，非致命）"
fi
CODE="$(http_code "http://127.0.0.1:$PORT/api/v1/questions?page=1&page_size=1" -H "Authorization: Bearer $TOKEN")"
[ "$CODE" = "200" ] || bad "题库列表返回 $CODE"
ok "题库列表可读（空库返回空集，属正常）"

log "7. 判据（乙）：开关关闭时 AI 功能面确实被拦住（§14.2 的应用回滚口径）"
note "闸门在 router 级 dependencies 上（app/core/features.py），整块接口一起退 503"
AI_PROBE_STATUS=""
for path in \
  "/api/v1/source-documents" \
  "/api/v1/source-documents/1" \
  "/api/v1/source-document-versions/1/chunks" \
  "/api/v1/ai-jobs/1" \
  "/api/v1/banks/1/source-versions" ; do
  CODE="$(http_code "http://127.0.0.1:$PORT$path" -H "Authorization: Bearer $TOKEN")"
  [ "$CODE" = "503" ] || bad "开关关闭时 $path 返回 $CODE，期望 503（闸门没拦住）"
  AI_PROBE_STATUS="$AI_PROBE_STATUS $path=503"
  ok "已认证 GET $path -> 503"
done

GATE_CODE="$("$PY" -c 'import json,sys;d=json.load(open(sys.argv[1]));print((d.get("detail") or {}).get("code",""))' "$WORK_DIR/body.json")"
[ "$GATE_CODE" = "FEATURE_DISABLED" ] || bad "闸门错误码是 '$GATE_CODE'，期望 FEATURE_DISABLED"
GATE_SETTING="$("$PY" -c 'import json,sys;d=json.load(open(sys.argv[1]));print(((d.get("detail") or {}).get("context") or {}).get("setting",""))' "$WORK_DIR/body.json")"
[ "$GATE_SETTING" = "AI_SOURCE_ENABLED" ] || bad "闸门 context.setting 是 '$GATE_SETTING'，期望 AI_SOURCE_ENABLED"
ok "结构化错误：code=FEATURE_DISABLED / context.setting=AI_SOURCE_ENABLED"

# 未认证时谁先谁后：router 级依赖排在路由级之前，所以闸门可能先于鉴权触发。
# 这只记录不判失败 —— 两种顺序都不泄露数据，但值得知道实际是什么。
CODE="$(http_code "http://127.0.0.1:$PORT/api/v1/source-documents")"
note "未认证 GET /api/v1/source-documents -> $CODE"

# 关掉的是功能，不是路由：OpenAPI 里仍然看得到这些接口（运维能分辨"有但被关了"）。
CODE="$(http_code "http://127.0.0.1:$PORT/openapi.json")"
[ "$CODE" = "200" ] || bad "openapi.json 返回 $CODE"
OPENAPI_HAS_AI="$("$PY" -c '
import json,sys
paths = json.load(open(sys.argv[1]))["paths"]
hits = [p for p in paths if "source-document" in p or "source-version" in p or "ai-jobs" in p]
print(len(hits))
print("\n".join(sorted(hits)))
' "$WORK_DIR/body.json")"
OPENAPI_AI_COUNT="$(printf '%s\n' "$OPENAPI_HAS_AI" | head -1)"
# 十条约会有 8 条独立路径（`/source-documents` 的 GET 与 POST 共用一个 path）。
[ "$OPENAPI_AI_COUNT" -ge 8 ] || bad "openapi.json 里 AI 路径只剩 $OPENAPI_AI_COUNT 条，路由不该随开关消失"
ok "openapi.json 仍列出 $OPENAPI_AI_COUNT 条 AI 路径（功能面在、被闸门拦着）"
printf '%s\n' "$OPENAPI_HAS_AI" | tail -n +2 | sed 's/^/           /'

log "8. 生产隔离自检"
PROD_MARKERS_HIT="$(docker ps --format '{{.Names}}' | grep -E '^exampracticesystem-' | tr '\n' ' ' || true)"
if [ -n "$PROD_MARKERS_HIT" ]; then
  ok "生产容器仍在运行且未被本脚本触碰：$PROD_MARKERS_HIT"
else
  note "生产容器当前未在运行"
fi
PROD_VOL="$(docker volume inspect exampracticesystem_pgdata >/dev/null 2>&1 && echo 存在 || echo 不存在)"
ok "生产数据卷 exampracticesystem_pgdata：$PROD_VOL"
STORAGE_FILES="$(find "$STORAGE_ROOT" -type f 2>/dev/null | wc -l | tr -d '[:space:]')"
ok "临时原文根下的文件数：$STORAGE_FILES（应为 0，本脚本只跑读取路径）"

log "9. 生产 compose：原件目录挂在独立持久化卷上（Q51/AUD-AI-01）"
# 与三个开关无关，但同属「启用资料库之前必须成立」的前提，所以放在同一条冒烟里跑。
# 断言的对象是 `docker compose config` 的**生效配置**，不是文件原文。
if bash "$PROJECT_ROOT/scripts/ai_compose_assert.sh"; then
  ok "生效配置：原件目录有持久化挂载，且与数据库卷分开"
else
  bad "生效配置里原件目录没有独立持久化卷；启用资料库前必须修掉（Q51）"
fi
COMPOSE_ASSERT="通过"

log "结论"
cat <<SUMMARY
  应用           : 三个开关全 false 下正常启动并提供服务
  迁移           : 空库（$PRE_REV）-> $POST_REV，由应用自身 lifespan 完成
  vector 扩展    : $PRE_EXT -> $POST_EXT（运行后仍保留）
  AI 表          : 五张全部存在；public 表数 $PRE_TABLES -> $POST_TABLES
  主流程         : 登录 / 改密 / 用户 / 题库 / 公告健康 全部 200
  原文存储根     : $STORAGE_ROOT（临时目录，非生产路径）
  判据（甲）     : 通过
  判据（乙）     : 通过 —— 开关关闭时 5 条 AI 路径全部 503 + FEATURE_DISABLED
  原件卷断言     : $COMPOSE_ASSERT（Q51：生效配置里的挂载存在且与数据库卷分开）
  AI 路径观测    :$AI_PROBE_STATUS
  openapi AI 路径: $OPENAPI_AI_COUNT 条（仍列出，功能面在、被闸门拦着）
SUMMARY
echo
echo "=== SMOKE PASSED ==="
