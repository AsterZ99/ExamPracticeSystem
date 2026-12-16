#!/usr/bin/env bash
# Q132: minimal availability probe (local-log only, no webhook).
#
# 背景：2026-10-20 宿主重启后前后端容器崩溃重启约 23 小时无人发现，因为没有任何可用性监控。
# 本脚本由 cron 定时运行，探测**未鉴权**的后端 /health 与前端首页，连续失败达到阈值时写
# “ALERT”日志并以退出码 2 结束，供运维巡检或外部监控系统读取。
#
# 重要：
# - 默认探针是 GET /health（进程级存活，未鉴权、返回 200）。**不要**用
#   /api/v1/about/health——它挂 require_admin，未带管理员令牌恒为 401。
# - /health 只证明进程活着，不证明数据库/业务可用；需要更深检查请另配带令牌的层。
# - 维护模式（数据库恢复）期间前端/业务接口按设计返回 503，探针会判失败，属预期；
#   恢复完成后会自动记录 RECOVERED。
#
# 用法（cron 每 2 分钟）：
#   */2 * * * * HEALTH_STATE_DIR=/var/log/exam-health /opt/exam-practice-system/scripts/health_watch.sh
#
# 环境变量：
#   HEALTH_BACKEND_URL   默认 http://127.0.0.1:8000/health（未鉴权存活探针）
#   HEALTH_FRONTEND_URL  默认 http://127.0.0.1:4074/
#   HEALTH_FAIL_THRESHOLD 连续失败告警阈值，正整数，默认 3
#   HEALTH_TIMEOUT       单次请求超时秒，默认 5
#   HEALTH_STATE_DIR     状态目录，默认 /var/tmp/exam-health
#   HEALTH_LOG_FILE      日志文件，默认 $HEALTH_STATE_DIR/health.log
#   HEALTH_LOG_MAX_BYTES 日志轮转阈值字节，默认 5 MiB（超过则滚动为 .1）
#
# 探针必须从容器或**外部节点**发起；宿主 curl 局域网 IP 在 WSL mirrored 网络下会收到伪 RST（Q132）。

set -u

BACKEND_URL="${HEALTH_BACKEND_URL:-http://127.0.0.1:8000/health}"
FRONTEND_URL="${HEALTH_FRONTEND_URL:-http://127.0.0.1:4074/}"
FAIL_THRESHOLD_RAW="${HEALTH_FAIL_THRESHOLD-3}"
TIMEOUT="${HEALTH_TIMEOUT:-5}"
STATE_DIR="${HEALTH_STATE_DIR:-/var/tmp/exam-health}"
LOG="${HEALTH_LOG_FILE:-$STATE_DIR/health.log}"
MAX_LOG_BYTES="${HEALTH_LOG_MAX_BYTES:-5242880}"

# 阈值必须是 1..1000 的整数。上限是必需的：纯数字的巨值能通过“正整数”正则，
# 但 bash 算术/比较放不下，会在 `-ge` 处报 “integer expected” 并让告警被绕过。
# 空字符串（变量已设置但为空）同样视为非法，而不是悄悄回落到默认值。
if [[ ! "$FAIL_THRESHOLD_RAW" =~ ^([1-9][0-9]{0,2}|1000)$ ]]; then
  echo "health_watch: invalid HEALTH_FAIL_THRESHOLD='$FAIL_THRESHOLD_RAW' (需 1..1000 的整数)" >&2
  exit 64
fi
FAIL_THRESHOLD="$FAIL_THRESHOLD_RAW"

# 状态目录不可写时不能静默降级（否则永远到不了阈值）：直接报错退出。
if ! mkdir -p "$STATE_DIR" 2>/dev/null || [ ! -w "$STATE_DIR" ]; then
  echo "health_watch: 状态目录不可写: $STATE_DIR" >&2
  exit 65
fi

count_file="$STATE_DIR/fail_count"
alerted_file="$STATE_DIR/alerted"

read_count() {
  local value
  value="$(cat "$count_file" 2>/dev/null || echo 0)"
  [[ "$value" =~ ^[0-9]+$ ]] || value=0
  echo "$value"
}

rotate_log() {
  if [ -f "$LOG" ]; then
    local size
    size="$(wc -c <"$LOG" 2>/dev/null || echo 0)"
    if [[ "$size" =~ ^[0-9]+$ ]] && [ "$size" -ge "$MAX_LOG_BYTES" ]; then
      mv -f "$LOG" "$LOG.1" 2>/dev/null || true
    fi
  fi
}

check() { curl -fsS -m "$TIMEOUT" -o /dev/null "$1" 2>/dev/null; }

# 注：轮转在每次运行开头检查，因此日志可能先超过阈值一轮再滚动（.1 完整保留，不丢数据）。
rotate_log
timestamp="$(date '+%F %T')"

if check "$BACKEND_URL" && check "$FRONTEND_URL"; then
  previous="$(read_count)"
  echo 0 >"$count_file"
  if [ "$previous" -gt 0 ] || [ -f "$alerted_file" ]; then
    echo "$timestamp RECOVERED（此前连续失败 $previous 次）" >>"$LOG"
    rm -f "$alerted_file"
  else
    echo "$timestamp OK" >>"$LOG"
  fi
  exit 0
fi

fail=$(( $(read_count) + 1 ))
echo "$fail" >"$count_file"
echo "$timestamp FAIL(连续 $fail 次) backend=$BACKEND_URL frontend=$FRONTEND_URL" >>"$LOG"

if [ "$fail" -ge "$FAIL_THRESHOLD" ]; then
  # 到达阈值后只写一次 ALERT，避免长时间故障刷屏；恢复时清除标记。
  if [ ! -f "$alerted_file" ]; then
    echo "$timestamp ALERT: 连续 $fail 次探测失败。检查 docker compose ps；先确认镜像 tag 与库版本一致（latest 可能已指向更新镜像，重建会换到新代码），再 docker compose up -d --force-recreate backend frontend（启用 ai-worker 时再补 worker；db 与数据卷不要动）" >>"$LOG"
    : >"$alerted_file"
  fi
  exit 2
fi
exit 1
