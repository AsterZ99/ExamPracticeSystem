# 构建上下文是仓库根目录（见 docker-compose.yml 的 build.context），
# 这样根目录 scripts/ 下的发布编排工具才能随镜像交付（AUD8-01）。
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# 依赖层（利用缓存）
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

# 源码层：后端运行时 + 测试 + 发布编排脚本。
# 发布脚本固定进入镜像，禁止依赖 docker cp（AUD8-01）：
# release_check.py 及其调用的两个 backfill、对账 verifier，以及 phase 2 的 API smoke。
# 注意 COPY 的目录语义：目录源复制的是“内容”，必须显式给出带斜杠的目录目标，
# 否则 alembic/ 的内容会平铺到 /app 根下，release_check 的 alembic upgrade 找不到
# script_location（R8-S0c 演练发现）。
COPY backend/alembic.ini ./alembic.ini
COPY backend/alembic/ ./alembic/
COPY backend/app ./app
COPY backend/tests ./tests
COPY scripts/release_check.py scripts/backfill_attempt_bank_snapshots.py scripts/backfill_answer_facts.py scripts/verify_answer_facts.py scripts/smoke-api.py ./scripts/
# 证据工具也随镜像交付：R8-S2 有界化证据（bench）与 parity fixture 播种器
# 都在 release-check 容器内运行，缺了会断发布证据车道（R8-S0c 演练发现）。
COPY scripts/bench_statistics.py scripts/seed_parity_fixture.py ./scripts/

# 记录构建时间
RUN date -Iseconds > /app/build_info.txt

# 不可变构建身份（AUD9-03）：release_check --phase service 通过
# /about/release-identity 读取并精确比对 --build-commit，空值/不匹配拒绝。
# ARG 必须放在最后一个 COPY 之后：commit 变化只失效这一层，不破坏依赖缓存。
ARG RELEASE_BUILD_COMMIT=development
RUN printf '%s\n' "${RELEASE_BUILD_COMMIT:-development}" > /app/release_build_commit.txt

EXPOSE 8000

CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
