# 局域网考试练习系统

多用户局域网考试练习平台，支持题库管理、组卷练习、自由练习、错题本、排行榜、个人看板和学情分析。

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
docker compose up -d --build
# 访问 http://localhost:4074
```

默认管理员账号：`admin / admin123`。

### 手动启动

```bash
# 后端
cd backend
uv sync
uv run uvicorn app.main:app --reload --port 8000

# 前端（新终端）
cd frontend
pnpm install
pnpm run dev
# 访问 http://127.0.0.1:5173
```

> 手动启动需要 PostgreSQL。也可 `docker compose up -d db` 仅启动数据库容器。后端启动时会自动建表、补充迁移字段并种子默认管理员。

## 功能

- **用户系统** — 注册/登录/登出，JWT 鉴权，管理员用户管理
- **题库管理** — 多题库、题目 CRUD、CSV/Excel/TXT 导入、列映射预览
- **组卷练习** — 题库与试卷分离，按题型规则随机抽题，自动判分和结果回顾
- **自由练习** — 按题库/题型/顺序配置，逐题即时反馈并记录错题
- **错题本** — 自动收集错题、计数、筛选、重练和删除
- **排行榜** — 全局排名 + 组卷独立排名
- **个人看板** — 练习次数、正确率、平均分、最高分、题型正确率和得分历史
- **学情分析** — 整体统计、难题/高频错题分析、生成易错题题库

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
- `docs/requirements/ExamPracticeSystem.md` — 业务需求、验收标准、进度和变更记录
- `AGENTS.md` — AI 协作规范

文档职责约定：

- README 只保留项目简介、快速启动和文档入口。
- `docs/DEVELOPMENT.md` 维护工程事实：架构、运行方式、接口约定、质量门禁。
- `docs/requirements/ExamPracticeSystem.md` 维护业务事实：功能范围、验收标准、当前状态和任务记录。

## 许可

MIT
