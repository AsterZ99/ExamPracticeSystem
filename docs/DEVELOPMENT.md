# DEVELOPMENT.md  
开发文档 – 局域网考试练习系统

---

## 1. 项目概述
- **系统类型**：局域网网页考试练习平台  
- **前端技术栈**：Vue 3 + TypeScript + Pinia + Vue Router + Axios + Element Plus  
- **包管理**：前端使用 `pnpm`  
- **后端技术栈**：Python FastAPI + Pydantic + PostgreSQL  
- **数据库**：PostgreSQL，支持多用户并发读写  
- **部署方式**：
  - 前端静态文件部署至 Nginx 或 FastAPI 静态目录
  - 后端 API 服务部署在局域网服务器
  - 局域网用户通过浏览器访问前端页面

---

## 1.1 快速开始

### 方式一：Docker 部署（推荐，无需本地安装）

```bash
# 前置条件：安装 Docker Desktop for Windows

# 一键启动全部服务
docker compose up -d

# 访问 http://localhost 即可使用
```

Docker Compose 会自动创建 PostgreSQL 容器 + 后端 API + 前端 Nginx。

### 方式二：本地手动启动

```bash
# 前置条件：安装 PostgreSQL 并创建数据库 exam_system

# 1. 启动后端
cd backend
uv sync                              # 安装依赖
uv run python scripts/init-db.py     # 初始化数据库表
uv run uvicorn app.main:app --reload --port 8000   # 启动 API（热重载）

# 2. 新开终端，启动前端
cd frontend
pnpm install                         # 安装依赖
pnpm run dev                         # 启动开发服务器 → http://127.0.0.1:5173
```

> **PostgreSQL 安装提示**：可用 `docker compose up -d db` 仅启动数据库容器，无需本地安装。

---

## 2. 项目目录结构

```
/project-root
│
├── backend/             # FastAPI 后端
│   ├── app/
│   │   ├── main.py         # FastAPI 启动入口
│   │   ├── api/            # API 路由
│   │   ├── core/           # 配置、数据库、安全
│   │   ├── models/         # SQLAlchemy ORM 模型
│   │   ├── schemas/        # Pydantic 请求/响应
│   │   ├── services/       # 核心业务逻辑
│   │   └── utils/          # 工具类
│   ├── Dockerfile          # 后端容器镜像（基于 uv）
│   ├── .dockerignore
│   ├── pyproject.toml      # 依赖管理（uv）
│   └── uv.lock             # 锁定版本
│
├── frontend/            # Vue 前端
│   ├── src/
│   │   ├── components/     # UI 组件
│   │   ├── pages/          # 页面组件
│   │   ├── router/         # Vue Router 配置
│   │   ├── store/          # Pinia 状态管理
│   │   └── services/       # HTTP 请求服务
│   ├── Dockerfile          # 前端多阶段构建镜像
│   ├── nginx.conf          # Nginx 反向代理配置
│   ├── .dockerignore
│   └── package.json
│
├── docs/
│   ├── requirements/       # 需求文档
│   └── DEVELOPMENT.md
│
├── scripts/                # 部署脚本、初始化脚本
├── docker-compose.yml      # 一键启动 PostgreSQL + 后端 + 前端
└── .gitignore
```


---

## 3. 数据库设计

### 3.1 users
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 用户唯一ID |
| username | varchar | 用户名 |
| password_hash | varchar | 密码哈希 |
| create_time | timestamp | 注册时间 |
| role | enum | 普通用户 / 管理员 |

### 3.2 questions
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 题目ID |
| type | enum | 单选/多选/判断/填空/简答 |
| content | text | 题干 |
| options | json | 可选项（针对选择题） |
| answer | text/json | 正确答案 |
| score | int | 分值 |
| tags | text[] | 标签/知识点 |
| difficulty | int | 难度等级 |

### 3.3 exams
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 组卷ID |
| name | varchar | 组卷名称 |
| question_ids | int[] | 题目ID列表 |
| duration_minutes | int | 考试时长（分钟），默认30 |
| create_time | timestamp | 创建时间 |

### 3.4 attempts
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 尝试记录ID |
| user_id | int | 用户ID |
| exam_id | int | 组卷ID |
| answers | json | 用户答案 |
| score | int | 得分 |
| timestamp | timestamp | 提交时间 |

### 3.5 wrongs
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial | 错题记录ID |
| user_id | int | 用户ID |
| question_id | int | 题目ID |
| last_attempt | timestamp | 最近一次练习时间 |
| wrong_count | int | 错误次数 |

---

## 4. 后端 API 设计（FastAPI）

### 4.1 用户管理
- **POST /users/register** – 用户注册
- **POST /users/login** – 用户登录
- **GET /users/{id}** – 获取用户信息
- **GET /users/{id}/dashboard** – 获取个人看板数据

### 4.2 题库管理
- **POST /questions/import** – 导入题库（CSV/Excel）
- **GET /questions** – 查询题目（可筛选题型/标签/难度）
- **GET /questions/{id}** – 获取单题信息
- **PUT /questions/{id}** – 编辑题目
- **DELETE /questions/{id}** – 删除题目

### 4.3 组卷与练习
- **POST /exams** – 创建组卷（含 `duration_minutes`，默认30分钟）
- **GET /exams/{id}** – 获取组卷信息
- **GET /exams/{id}/questions** – 获取组卷的全部题目
- **POST /exams/{id}/submit** – 提交答案
- **GET /exams/{id}/results** – 获取成绩

### 4.4 错题本
- **GET /users/{id}/wrongs** – 获取错题
- **POST /users/{id}/wrongs/retry** – 再练习
- **DELETE /users/{id}/wrongs/{question_id}** – 删除错题

### 4.5 排行榜
- **GET /pk/rankings** – 全局排行榜
- **GET /exams/{id}/rankings** – 获取指定组卷排行榜

---

## 5. 前端架构说明
- **UI 组件库**：Element Plus
- **页面**：
  - 登录/注册
  - 题库管理（管理员）
  - 练习页面（左右分栏布局）
    - **顶部栏**：组卷名称、倒计时器、进度统计
    - **左侧面板**：题目导航网格（题号 + 题型 + 已答/未答/当前状态颜色区分，点击跳转）
    - **右侧面板**：单题展示 + A-F 选项 + 上一题/下一题按钮
    - **底部栏**：提交按钮
  - 个人看板页面（统计图、错题本）
  - 排行榜页面（组卷排名、全局排名）
- **状态管理**：
  - Pinia 管理用户信息、练习进度、排行榜数据
- **服务封装**：
  - `frontend/src/services/http.ts`：统一管理 API 调用、错误处理、请求拦截

---

## 6. 部署方案

### 6.1 Docker 部署（推荐）

```bash
# 一键启动全部服务
docker compose up -d

# 查看日志
docker compose logs -f

# 停止服务
docker compose down
```

启动后访问 `http://<局域网IP>` 即可使用。  
Docker Compose 包含三个服务：
- **db** — PostgreSQL 16，数据持久化到 named volume
- **backend** — FastAPI + Uvicorn，监听 8000
- **frontend** — Nginx 托管静态文件 + 反向代理 `/api/` 到后端

### 6.2 手动部署
- **前端**：
  - `cd frontend && pnpm install && pnpm run build`
  - 将 `dist/` 目录部署到 Nginx 或 FastAPI 静态目录
- **后端**：
  - `cd backend && uv sync`（安装依赖，自动创建 `.venv`）
  - 先执行 `uv run python scripts/init-db.py` 初始化数据库表
  - `uv run uvicorn app.main:app --host 0.0.0.0 --port 8000`
- **数据库**：
  - PostgreSQL 单机部署，支持并发读写，局域网内访问
- **多用户场景**：
  - 前端请求通过 HTTP 调用后端 API
  - 后端保证事务一致性，错题本、练习提交、排行榜更新正确

---

## 7. 验收与测试说明
- 用户登录/注册功能通过表单验证及后端认证测试
- 题库导入成功，题型、分值、标签解析正确
- 练习提交计算成绩、更新错题本准确
- 排行榜在用户提交组卷后正确更新排名
- 前端页面显示正确，无卡顿
- API 响应时间 < 500ms，支持几十人同时使用

---

## 8. 开发约束
- 前端组件按模块拆分，禁止超大文件
- 后端 API 遵循 REST 风格
- 异常处理需清晰可追踪
- 所有代码需可复现、可测试、可交接

---

## 9. 本地调试

### 9.1 后端调试

```bash
cd backend

# 1. 安装依赖（自动创建 .venv）
uv sync

# 2. 确保 PostgreSQL 已运行，修改 .env 中的数据库连接
# 3. 初始化数据库表
uv run python scripts/init-db.py

# 4. 启动开发服务器（热重载）
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- API 文档地址：`http://127.0.0.1:8000/docs`（Swagger UI）
- 代码修改后自动重载，无需手动重启
- 使用 Pydantic + FastAPI 校验异常，错误以 JSON 格式返回

### 9.2 前端调试

```bash
cd frontend

# 1. 安装依赖（首次）
pnpm install

# 2. 启动开发服务器（HMR 热更新）
pnpm run dev
```

- Vite 开发服务器默认 `http://127.0.0.1:5173`
- 通过 `vite.config.ts` 中的 proxy 将 `/api/` 请求转发到后端 8000 端口
- 修改代码后浏览器自动热更新，无需刷新

### 9.3 Docker 调试

```bash
# 实时查看所有容器日志
docker compose logs -f

# 进入后端容器调试
docker compose exec backend sh

# 进入前端容器调试
docker compose exec frontend sh

# 查看数据库
docker compose exec db psql -U postgres -d exam_system
```

### 9.4 前后端联调提示

| 场景 | 后端命令 | 前端命令 | 访问地址 |
|------|---------|---------|---------|
| 前后端分离调试 | `uv run uvicorn --reload --port 8000` | `pnpm run dev` | `http://127.0.0.1:5173` |
| 后端独立测试 | `uv run uvicorn --port 8000` | — | `http://127.0.0.1:8000/docs` |
| Docker 全栈 | `docker compose up -d` | — | `http://127.0.0.1` |

---