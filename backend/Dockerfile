FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# 依赖层（利用缓存）
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# 源码层
COPY . .

# 记录构建时间
RUN date -Iseconds > /app/build_info.txt

EXPOSE 8000

CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
