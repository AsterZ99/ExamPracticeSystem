# 局域网考试练习系统

多用户局域网考试练习平台，支持多种题型、组卷练习、错题本、排行榜和用户看板。

## 技术栈

| 层 | 技术 |
|---|------|
| 前端 | Vue 3 + TypeScript + Pinia + Vue Router + Axios + Element Plus |
| 后端 | Python FastAPI + SQLAlchemy + Pydantic |
| 数据库 | PostgreSQL |
| 部署 | Docker Compose (Nginx + Uvicorn + PostgreSQL) |
| 包管理 | 前端 `pnpm` / 后端 `uv` |

## 快速开始

### Docker 一键启动

```bash
docker compose up -d
# 访问 http://localhost
```

### 手动启动

```bash
# 后端
cd backend && uv sync
uv run python scripts/init-db.py
uv run uvicorn app.main:app --reload --port 8000

# 前端（新终端）
cd frontend && pnpm install && pnpm run dev
# 访问 http://127.0.0.1:5173
```

> 手动启动需要本地安装 PostgreSQL。也可 `docker compose up -d db` 仅启动数据库。

## 功能

- **用户系统** — 注册/登录/登出，JWT 鉴权
- **题库管理** — 增删改查，CSV/Excel 批量导入
- **组卷练习** — 自定义组卷、顺序/乱序练习、自动判分
- **错题本** — 自动收集错题、支持移除
- **排行榜** — 全局排名 + 组卷独立排名
- **个人看板** — 练习统计、正确率、成绩趋势

## 项目结构

```
├── backend/          FastAPI 后端
│   ├── app/
│   │   ├── api/       # API 路由
│   │   ├── core/      # 配置、数据库、安全
│   │   ├── models/    # ORM 模型
│   │   └── schemas/   # 请求/响应模型
│   └── Dockerfile
├── frontend/         Vue 3 前端
│   ├── src/
│   │   ├── pages/    # 页面组件
│   │   ├── router/   # 路由配置
│   │   ├── store/    # 状态管理
│   │   └── services/ # HTTP 请求
│   └── Dockerfile
├── docs/              开发文档
└── docker-compose.yml 容器编排
```

## 文档

- `docs/DEVELOPMENT.md` — 工程规范、部署、调试指南
- `docs/requirements/ExamPracticeSystem.md` — 需求文档
- `AGENTS.md` — AI 协作规范

## 许可

MIT
