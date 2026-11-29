#!/usr/bin/env bash
# Q132: minimal availability probe (local-log only, no webhook).
#
# 背景：2026-10-20 宿主重启后前后端容器处于崩溃重启循环约 23 小时无人发现，
# 因为没有任何可用性监控。本脚本由 cron 定时运行，探测后端健康接口与前端首页，
# 连续失败达到阈值时写“ALERT”日志并以退出码 2 结束，便于运维巡检或外部工具
# （如 Uptime Kuma / 监控系统读取日志）接管。**不做 webhook**。
#
# 用法（cron 每 2 分钟）：
#   */2 * * * * HEALTH_STATE_DIR=/var/log/exam-health /opt/exam-practice-system/scripts/health_watch.sh
#
# 环境变量（均可选）：
#   HEALTH_BACKEND_URL   默认 http://127.0.0.1:8000/api/v1/about/health
#   HEALTH_FRONTEND_URL  默认 http://127.0.0.1:4074/
#   HEALTH_FAIL_THRESHOLD 连续失败告警阈值，默认 3
#   HEALTH_TIMEOUT       单次请求超时秒，默认 5
#   HEALTH_STATE_DIR     状态目录，默认 /var/tmp/exam-health（存 fail_count 与 health.log）
#   HEALTH_LOG_FILE      日志文件，默认 $HEALTH_STATE_DIR/health.log
#
# 注意：探针必须从容器或**外部节点**发起。宿主 curl 局域网 IP 在 WSL mirrored 网络下
# 会收到伪 RST（见 Q132），不要把宿主直连局域网 IP 当作可达性判据。

set -u
BACKEND_URL="${HEALTH_BACKEND_URL:-http://127.0.0.1:8000/api/v1/about/health}"
FRONTEND_URL="${HEALTH_FRONTEND_URL:-http://127.0.0.1:4074/}"
FAIL_THRESHOLD="${HEALTH_FAIL_THRESHOLD:-3}"
TIMEOUT="${HEALTH_TIMEOUT:-5}"
STATE_DIR="${HEALTH_STATE_DIR:-/var/tmp/exam-health}"
LOG="${HEALTH_LOG_FILE:-$STATE_DIR/health.log}"

mkdir -p "$STATE_DIR" 2>/dev/null || true
count_file="$STATE_DIR/fail_count"

check() {
  curl -fsS -m "$TIMEOUT" -o /dev/null "$1" 2>/dev/null
}

if check "$BACKEND_URL" && check "$FRONTEND_URL"; then
  echo "$(date '+%F %T') OK" >>"$LOG"
  echo 0 >"$count_file"
  exit 0
fi

fail=$(( $(cat "$count_file" 2>/dev/null || echo 0) + 1 ))
echo "$fail" >"$count_file"
echo "$(date '+%F %T') FAIL(连续 $fail 次) backend=$BACKEND_URL frontend=$FRONTEND_URL" >>"$LOG"
if [ "$fail" -ge "$FAIL_THRESHOLD" ]; then
  echo "$(date '+%F %T') ALERT: 连续 $fail 次探测失败，请检查容器/网络（docker compose ps；必要时 docker compose up -d --force-recreate backend frontend）" >>"$LOG"
  exit 2
fi
exit 1
