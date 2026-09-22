#!/usr/bin/env bash
# AI 隔离测试库的入口（P0）。**所有对测试库的操作都走这里**，不手敲 compose。
#
# 为什么要有这层：AC-AI-03 要求「测试环境无法连接生产数据库或生产原文目录」，
# 靠人记着别打错命令是不够的，得让错误的命令在动手前就失败。
# 本脚本的三道守卫：
#   1. assert_compose_file —— 目标 compose 文件必须自带 `name: epcs-ai-test`，
#      且不得出现生产项目名；文件被改成指向生产就立刻退出；
#   2. assert_volume_name —— 删除卷之前，卷名必须精确等于
#      `epcs-ai-test_ai_test_pgdata`，逐字符比对，不做前缀/模糊匹配；
#   3. 所有 compose 调用都显式带 `-f docker-compose.ai-test.yml`，
#      永远不读项目根的 docker-compose.yml。
#
# 用法：
#   bash scripts/ai_test_env.sh up|down|reset|status|url|psql [psql 参数...]
set -u

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$PROJECT_ROOT/docker-compose.ai-test.yml"

EXPECTED_PROJECT="epcs-ai-test"
EXPECTED_CONTAINER="epcs-ai-test-db"
EXPECTED_VOLUME="epcs-ai-test_ai_test_pgdata"
TEST_DB="exam_system_ai_test"
TEST_USER="ai_test"
TEST_PASSWORD="ai-test-only-not-a-secret"
TEST_PORT="${AI_TEST_DB_PORT:-55436}"
PROD_MARKERS="exampracticesystem_pgdata exampracticesystem-db-1"

log() { printf '[ai-test-env] %s\n' "$1"; }
die() { printf '[ai-test-env] error: %s\n' "$1" >&2; exit 1; }

dc() { docker compose -f "$COMPOSE_FILE" "$@"; }

assert_compose_file() {
  [ -f "$COMPOSE_FILE" ] || die "找不到 $COMPOSE_FILE"
  # 校验**渲染后**的 compose 配置而不是文件原文：注释里出现生产名字是正常文档，
  # 真正的风险是"生效配置"指向生产，所以只看 `docker compose config` 的结果。
  local rendered
  rendered="$(dc config 2>/dev/null)" || die "docker compose config 失败，无法校验目标"
  printf '%s\n' "$rendered" | grep -q "^name: $EXPECTED_PROJECT$" \
    || die "渲染后的项目名不是 $EXPECTED_PROJECT，拒绝继续（防止误挂到生产项目）"
  printf '%s\n' "$rendered" | grep -q "name: $EXPECTED_VOLUME$" \
    || die "渲染后的卷名不是 $EXPECTED_VOLUME，拒绝继续"
  local marker
  for marker in $PROD_MARKERS; do
    if printf '%s\n' "$rendered" | grep -q "$marker"; then
      die "生效配置里出现生产标识 '$marker'，拒绝继续"
    fi
  done
  # 渲染后的 ports 会展开成长语法（host_ip/published/target），不再有 "127.0.0.1:" 字样，
  # 所以检查 host_ip 字段本身。
  printf '%s\n' "$rendered" | grep -q "host_ip: 127.0.0.1" \
    || die "测试库端口没有绑定回环地址，拒绝继续（AC-AI-03）"
  if printf '%s\n' "$rendered" | grep -q "host_ip: 0.0.0.0"; then
    die "测试库端口绑定在 0.0.0.0，会暴露到局域网，拒绝继续（AC-AI-03）"
  fi
}

assert_volume_name() {
  local actual="$1"
  [ "$actual" = "$EXPECTED_VOLUME" ] \
    || die "卷名不匹配：期望 '$EXPECTED_VOLUME'，实际 '$actual'；不做模糊匹配，拒绝删除"
}

volume_exists() {
  docker volume inspect "$EXPECTED_VOLUME" >/dev/null 2>&1
}

cmd_up() {
  assert_compose_file
  log "启动 $EXPECTED_CONTAINER ..."
  dc up -d --wait
  log "就绪。连接串（DATABASE_URL）："
  cmd_url
}

cmd_down() {
  assert_compose_file
  log "停止测试库（不带 -v，保留卷）..."
  dc down
}

cmd_reset() {
  assert_compose_file
  log "重置测试库：先停容器，再**只删**测试卷 $EXPECTED_VOLUME ..."
  dc down >/dev/null 2>&1 || true
  if volume_exists; then
    assert_volume_name "$EXPECTED_VOLUME"
    docker volume rm "$EXPECTED_VOLUME" >/dev/null
    log "已删除 $EXPECTED_VOLUME"
  else
    log "卷不存在，跳过删除"
  fi
  dc up -d --wait
  log "重置完成"
}

cmd_status() {
  assert_compose_file
  echo "compose 文件 : $COMPOSE_FILE"
  echo "项目名       : $EXPECTED_PROJECT"
  echo "容器         : $EXPECTED_CONTAINER"
  echo "卷           : $EXPECTED_VOLUME ($(volume_exists && echo 存在 || echo 不存在))"
  echo "--- docker compose ps ---"
  dc ps
  echo "--- 隔离自检：生产项目是否在跑（两者应当互不影响） ---"
  docker ps --format '{{.Names}}' | grep -E '^exampracticesystem-' | sed 's/^/  生产容器: /' || echo "  生产容器: (未在运行)"
}

cmd_url() {
  printf 'postgresql://%s:%s@127.0.0.1:%s/%s\n' \
    "$TEST_USER" "$TEST_PASSWORD" "$TEST_PORT" "$TEST_DB"
}

cmd_psql() {
  assert_compose_file
  docker exec -i "$EXPECTED_CONTAINER" psql -U "$TEST_USER" -d "$TEST_DB" "$@"
}

usage() {
  cat <<'USAGE'
用法: bash scripts/ai_test_env.sh <子命令>

  up      启动测试库并等待健康检查通过，随后打印 DATABASE_URL
  down    停止测试库（保留卷，不带 -v）
  reset   停容器 + 只删测试卷 + 重新启动（得到全新空库）
  status  打印容器/卷/compose 项目与隔离自检结果
  url     只打印测试库连接串
  psql    进入测试库 psql（多余参数原样透传，例如 psql -At -c "select 1"）
USAGE
}

case "${1:-}" in
  up)     cmd_up ;;
  down)   cmd_down ;;
  reset)  cmd_reset ;;
  status) cmd_status ;;
  url)    cmd_url ;;
  psql)   shift; cmd_psql "$@" ;;
  ""|-h|--help|help) usage ;;
  *)      usage; exit 2 ;;
esac
