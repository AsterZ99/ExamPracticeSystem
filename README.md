# 局域网考试练习系统

多用户局域网考试练习平台，支持题库管理、考试模式、练习模式、背题模式、错题本、排行榜、个人看板、学情分析、知识补充和站内通知。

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
copy .env.example .env
# 编辑 .env，填入随机的数据库密码、SECRET_KEY 和管理员初始密码
docker compose up -d --build
# 访问 http://localhost:4074
# 同局域网设备访问 http://<本机IP>:4074
```

管理员账号固定为 `admin`，初始密码使用 `.env` 中的 `ADMIN_PASSWORD`；首次登录会强制修改密码。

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

> 手动启动需要 PostgreSQL，并需在 `.env` 或进程环境中提供 `SECRET_KEY`、`ADMIN_PASSWORD` 和 `DATABASE_URL`。也可 `docker compose up -d db` 仅启动数据库容器。后端启动时会自动执行迁移并种子管理员。

## 离线部署与迁移

### 生成迁移包（在可联网的开发机上执行）

```bash
# 1. 构建镜像 + 导出 tar + 打包源码
.\scripts\export-images.ps1

# 2. 备份数据库
.\scripts\backup.ps1
```

产物在 `migration_package/` + 一个 `.sql` 备份文件，拷贝到目标离线机器。迁移包只包含 `.env.example`，不包含任何真实 `.env` 或数据库数据。

### 已有内网系统升级（保留原数据库）

以下命令全部在“内网目标机器”的 PowerShell 中执行。示例假设原项目目录为 `C:/ExamPracticeSystem`、迁移包目录为 `C:/migration_package`；如果实际目录不同，只修改前两行路径。

#### 1. 设置路径并确认当前实例

~~~powershell
$ProjectDir = "C:/ExamPracticeSystem"
$PackageDir = "C:/migration_package"
$BackupDir = "C:/ExamPracticeSystem-backups"

Set-Location $ProjectDir
docker compose ps
docker volume ls | Select-String "pgdata"
~~~

确认 docker compose ps 显示的是原来的项目，且能看到原来的 pgdata 卷。不要在开发机目录执行下面的升级命令，也不要为了迁移修改 Compose 项目名。

#### 2. 先备份原数据库

~~~powershell
New-Item -ItemType Directory -Force $BackupDir | Out-Null
$BackupPath = Join-Path $BackupDir ("before-upgrade_{0}.sql" -f (Get-Date -Format "yyyyMMdd_HHmmss"))
& (Join-Path $ProjectDir "scripts/backup.ps1") -OutputPath $BackupPath
$BackupFile = Get-Item $BackupPath -ErrorAction Stop
if ($BackupFile.Length -le 0) { throw "Database backup is empty: $BackupPath" }
$BackupFile | Select-Object FullName, Length
~~~

必须确认最后一条命令能看到备份文件且文件大小不是 0。备份文件应放在项目目录之外，避免更新源码时误操作。

#### 3. 保留或创建目标机 .env

如果原系统已有 .env，不要修改它，更不要用开发机的 .env 覆盖它：

~~~powershell
Test-Path (Join-Path $ProjectDir ".env")
~~~

如果旧版本从未使用过 .env，先复制模板再编辑；数据库连接信息必须填写“原内网数据库”的实际值：

~~~powershell
Copy-Item (Join-Path $PackageDir ".env.example") (Join-Path $ProjectDir ".env")
notepad (Join-Path $ProjectDir ".env")
~~~

重点检查 POSTGRES_DB、POSTGRES_USER、POSTGRES_PASSWORD 和 DATABASE_URL 与原数据库一致；SECRET_KEY 必须至少 32 位，只有原密钥本身满足长度要求时才能沿用，否则请生成新值（这会使旧登录会话失效，但不会删除数据库数据）。ADMIN_PASSWORD 仅用于数据库中尚无管理员时创建初始管理员。不要把 .env.example 中的 replace-* 占位符直接用于生产环境。编辑完成后，在项目目录执行：

~~~powershell
docker compose config --quiet
~~~

该命令没有输出并返回成功，才继续下一步。

#### 4. 加载迁移包镜像

~~~powershell
docker load -i (Join-Path $PackageDir "postgres-16-alpine.tar")
docker load -i (Join-Path $PackageDir "exam-backend.tar")
docker load -i (Join-Path $PackageDir "exam-frontend.tar")
~~~

docker load 只导入镜像，不会删除或初始化 pgdata 数据卷。

#### 5. 在原项目目录更新源码

源码归档不包含真实 .env，直接解压到原项目目录不会覆盖 .env：

~~~powershell
tar -xf (Join-Path $PackageDir "exam-system-source.tar") -C $ProjectDir
Set-Location $ProjectDir
docker compose config --quiet
~~~

源码解压后必须再次执行最终配置检查；旧版本的 Compose 文件可能不会读取新配置中的环境变量。

#### 6. 启动升级后的服务

~~~powershell
docker compose up -d --no-build
docker compose ps
docker compose logs --tail=100 backend
~~~

后端启动时会自动执行增量 Alembic 迁移。该命令可能重新创建 backend/frontend 容器，但会复用原数据库容器和 pgdata 卷。升级已有实例不需要执行 SQL 恢复。

#### 7. 升级失败时

先查看 docker compose logs backend 和 docker compose ps，保留备份文件，不要删除数据库卷。只有在确认需要回滚数据且已停止业务后，才由管理员单独执行 restore.ps1；恢复操作会覆盖数据库。

严禁执行 docker compose down -v、docker volume rm、docker system prune --volumes，也不要使用开发机 .env 或开发机的数据库备份覆盖内网数据库。

### 全新部署到离线机器

```bash
# 1. 加载镜像
docker load -i migration_package/postgres-16-alpine.tar
docker load -i migration_package/exam-backend.tar
docker load -i migration_package/exam-frontend.tar

# 2. 解压源码
tar xf migration_package/exam-system-source.tar

# 3. 创建新部署配置（不要用于已有内网实例）
copy migration_package/.env.example .env
# 编辑 .env，设置数据库密码、DATABASE_URL、SECRET_KEY 和 ADMIN_PASSWORD

# 4. 启动服务（会自动建表+种子管理员）
docker compose up -d --no-build

# 5. 仅在明确要恢复一份备份时执行（会覆盖目标数据库）
.\scripts\restore.ps1 -InputPath backup_20260528_120000.sql
```

访问 `http://<服务器IP>:4074`，管理员账号为 `admin`，初始密码取自 `.env` 的 `ADMIN_PASSWORD`，首次登录后必须修改。

### 数据备份与恢复

```bash
# 备份
.\scripts\backup.ps1                         # Docker 模式（默认）
.\scripts\backup.ps1 -Local                  # 本地 PostgreSQL

# 恢复（⚠ 覆盖全部数据）
.\scripts\restore.ps1 -InputPath backup.sql    # Docker 模式
.\scripts\restore.ps1 -InputPath backup.sql -Local  # 本地模式
```

详见 `scripts/backup.ps1` 和 `scripts/restore.ps1` 的 `-Help` 信息。

> `.env` 是安全配置改造后加入的必需配置文件，用于避免仓库内固定数据库密码和 JWT 密钥。迁移已有内网系统时，始终沿用目标机原 `.env`；`migration_package/.env.example` 只供全新部署参考，不能覆盖原配置。

## 功能

- **用户系统** — 注册/登录/登出，JWT 鉴权，管理员用户管理
- **题库管理** — 多题库、题目 CRUD、CSV/Excel/TXT 导入、列映射预览、管理员自定义题库顺序和默认题库
- **考试模式** — 题库与试卷分离，按题型规则随机抽题，限时答题、自动判分和结果回顾
- **练习模式** — 按题库/题型/顺序配置，逐题即时反馈并记录错题
- **背题模式** — 选择题库/题型/题数直接浏览题目、答案和解析，无需作答
- **答案解析** — 管理员建题时可填写解析，考试/练习/背题模式中展示
- **知识补充** — 用户提交知识点补充，管理员审批后更新解析
- **通知与公告** — 知识补充审批反馈、管理员站内通知和全局系统公告
- **错题本** — 自动收集错题、计数、筛选、查看题目详情、提交知识补充、重练和删除
- **排行榜** — 全局排名 + 组卷独立排名
- **个人看板** — 练习次数、正确率、平均分、最高分、题型正确率和得分历史
- **学情分析** — 整体统计、难题/高频错题分析、查看题目详情、提交知识补充、生成易错题题库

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
│   │   ├── components/ # 可复用组件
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
