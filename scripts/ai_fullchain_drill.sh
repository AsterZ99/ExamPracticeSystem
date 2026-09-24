#!/bin/bash
# AC-AI-08 双 worker 全链路故障注入演练（wrapper）。
# 用法：bash scripts/ai_fullchain_drill.sh [归档目录]
# 流程：重置隔离测试库（全新空卷）→ alembic upgrade head → 跑演练驱动。
# 边界：只碰隔离测试库（127.0.0.1:55436）与本机临时目录，生产容器/生产库零接触。
set -u
cd "$(dirname "$0")/.."
ARCHIVE="${1:-$HOME/acceptance-archive/exam-system/$(date +%F)-ai-fullchain-drill}"
mkdir -p "$ARCHIVE"

echo "== 1/3 重置隔离测试库 =="
bash scripts/ai_test_env.sh reset || exit 1

echo "== 2/3 迁移到 head =="
export DATABASE_URL="$(bash scripts/ai_test_env.sh url | tail -1)"
export SECRET_KEY="drill-only-secret-key-0123456789abcdef0123"
export ADMIN_PASSWORD="drill-only-password"
export PYTHONPATH="$PWD/backend"
( cd backend && DATABASE_URL="$DATABASE_URL" .venv/bin/alembic upgrade head ) || exit 1

echo "== 3/3 全链路故障注入演练 =="
backend/.venv/bin/python scripts/ai_fullchain_drill.py --archive-dir "$ARCHIVE" 2>&1 | tee "$ARCHIVE/fullchain-drill.log"
rc=${PIPESTATUS[0]}
echo "drill rc=$rc；日志已归档 $ARCHIVE/fullchain-drill.log"
exit "$rc"
