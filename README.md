# 局域网考试练习系统

[![CI](https://github.com/AsterZ99/ExamPracticeSystem/actions/workflows/quality-gates.yml/badge.svg)](https://github.com/AsterZ99/ExamPracticeSystem/actions/workflows/quality-gates.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](#许可证)
[![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB.svg)](backend/pyproject.toml)
[![Vue 3](https://img.shields.io/badge/vue-3-42b883.svg)](frontend/package.json)

> 面向学校、培训机构和单位的局域网考试练习平台 —— 题库管理、自动组卷、考试、练习、背题、错题本、学情分析与 AI 审核，一套系统在内网完成闭环。

## 目录

- [项目简介](#项目简介)
- [功能特性](#功能特性)
- [界面预览](#界面预览)
- [技术栈](#技术栈)
- [系统架构](#系统架构)
- [快速开始](#快速开始)
- [质量门禁](#质量门禁)
- [部署与升级](#部署与升级)
- [项目结构](#项目结构)
- [文档导航](#文档导航)
- [参与贡献](#参与贡献)
- [许可证](#许可证)

## 项目简介

局域网考试练习系统（Exam Practice System）是一套面向学校、培训机构和单位的全栈在线考试练习平台。
系统面向**局域网部署**：前端、后端与数据库全部运行在内网服务器上，不依赖任何公网服务，数据完全由部署方掌握。

系统覆盖「建题库 → 组卷 → 考试 → 练习 → 错题复习 → 学情分析」的完整教学闭环，
并提供可选的 AI 辅助能力（资料库、原文检索、AI 审核与 MCP 接入）。

- **开箱即用**：一条 `docker compose up -d --build` 启动；也支持离线迁移包在内网机器上部署与升级。
- **数据自持**：所有题目、作答、成绩与统计都在自己的 PostgreSQL 中，支持备份、恢复与升级回滚。
- **质量可循**：GitHub Actions CI 与 L1/L2/L3 质量门禁；所有变更在 `docs/` 留有验收记录。

**当前状态**：线上实例运行 `263041f`（迁移 head `047`）；`046` 包（`5a5e7d2`）于 2026-12-16 完成真实环境测试并放行主线，047 包随后上线（负责人 2026-12-18 确认）。详见 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) 顶部「当前状态」。

## 功能特性

### 考试与练习

- **考试模式** — 题库与试卷分离，按题型规则随机抽题，限时答题、自动判分与结果回顾（含草稿与断线恢复）
- **练习模式** — 按题库 / 题型 / 顺序配置，逐题即时反馈并记录错题
- **背题模式** — 选择题库 / 题型 / 题数，直接浏览题目、答案与解析，无需作答
- **错题本** — 自动收集错题、计数、筛选、查看详情、重练与删除
- **排行榜** — 全局排名 + 组卷独立排名
- **个人看板** — 练习次数、正确率、平均分、最高分、题型正确率与得分历史
- **学情分析** — 整体统计、难题 / 高频错题分析，一键生成易错题题库

### 题库与内容

- **题库管理** — 多题库、题目 CRUD、CSV / Excel / TXT 导入、列映射预览、自定义题库顺序与默认题库
- **答案解析** — 建题可填解析，考试 / 练习 / 背题中展示
- **知识补充** — 用户提交知识点补充，管理员审批后更新解析
- **通知与公告** — 知识补充审批反馈、管理员站内通知与全局系统公告
- **需求反馈** — 用户提交 BUG / 功能需求，管理员处理并公开回复
- **用户系统** — 注册 / 登录 / 登出、JWT 鉴权、管理员用户管理

### AI 能力（可选，默认关闭）

- **AI 资料库** — 上传 PDF / DOCX 原文资料，自动抽取分块，建立原文依据
- **原文检索** — 关键词 + 向量混合检索，返回可引用的原文片段
- **AI 审核** — 外部 Agent 通过 MCP 提交题干 / 选项 / 答案 / 解析的修改候选，管理员逐条审阅（接受、编辑后接受、驳回）；候选必须携带原文引用（citation），拒绝时零部分写入
- **MCP 接入** — `/mcp` 端点与令牌管理（三级 scope：`sources:read` → `questions:read` → `proposals:write`），详见 [docs/McpClientGuide.md](docs/McpClientGuide.md)
- **AI 解析来源标记** — AI 写入的解析显示 `[AI生成]`，人工解析不显示

### 运维能力

- **离线迁移升级包** — Schema v2 `manifest.json`（三镜像身份 + 全量 SHA-256），失败即停的 `release-check` 两阶段
- **备份与恢复** — `scripts/backup.sh` / `restore.sh`，管理端也可查看与恢复数据库
- **健康检查** — `scripts/health_watch.sh` 与探针脚本
- **质量门禁** — GitHub Actions CI（`.github/workflows/quality-gates.yml`）

## 界面预览

> 以下截图取自本地运行的最新版本（`main` @ `25b6fd7`，数据库迁移 head `047`），演示数据仅用于展示功能。

### AI 能力

**答题练习中的 AI 解析** — 作答后即时判分并展示解析；由 AI 写入并经人工审批的解析会带 `[AI生成]` 来源标记。

![练习模式 AI 解析](docs/images/02-practice-ai-explanation.png)

**AI 审核候选（题目错误纠错）** — 外部 Agent 通过 MCP 提交的修改候选在管理端逐条审阅，列表展示类型、摘要与风险标记。

![AI 审核候选列表](docs/images/03-ai-review-list.png)

**AI 审核详情：字段 diff 与原文引用** — 候选需携带原文 citation；审核页并排展示「当前 → 拟改为」、自动规则校验与高亮的原文证据，接受才写入正式题库。

![AI 审核详情](docs/images/04-ai-review-detail.png)

**AI 资料库与 MCP 接入** — 上传 PDF / DOCX 建立原文依据；外部 Agent 通过 `/mcp` 端点接入（三级 scope）。

![AI 资料库](docs/images/11-source-library.png)
![MCP 访问](docs/images/12-mcp-access.png)

### 核心功能

| 首页 | 考试模式 |
|---|---|
| ![首页](docs/images/01-home.png) | ![考试模式](docs/images/06-exam-list.png) |

| 背题模式 | 错题本 |
|---|---|
| ![背题模式](docs/images/05-browse-mode.png) | ![错题本](docs/images/07-wrongs.png) |

| 个人看板 | 学情分析 |
|---|---|
| ![个人看板](docs/images/08-dashboard.png) | ![学情分析](docs/images/09-analysis.png) |

**排行榜** — 总分 / 平均分 / 正确率 / 练习题数 / 活跃度等多维排名（可按题库筛选）。

![排行榜](docs/images/10-rankings.png)

## 技术栈

| 层 | 技术 |
|---|------|
| 前端 | Vue 3 + TypeScript + Pinia + Vue Router + Axios + Element Plus + Vite |
| 后端 | Python 3.13 + FastAPI + SQLAlchemy + Pydantic + Alembic |
| 数据库 | PostgreSQL 16 + pgvector 0.8.6（Alpine / musl 同底座） |
| 部署 | Docker Compose（Nginx + Uvicorn + PostgreSQL） |
| 包管理 | 前端 `pnpm` / 后端 `uv` |
| 质量 | GitHub Actions CI、pytest、Vitest、Ruff、vue-tsc |

## 系统架构

```text
   用户浏览器
       │ HTTP :4074
       ▼
   frontend (Nginx + Vue SPA)
       │ /api → 反向代理
       ▼
   backend (FastAPI :8000) ──────────▶ PostgreSQL 16 + pgvector
       ▲
       │ MCP /mcp (Bearer Token，可选)
   外部 Agent（Claude Code / Codex / OpenCode 等）
```

- AI 能力由三个开关控制，**默认全关**：`AI_SOURCE_ENABLED`、`AI_EMBEDDING_ENABLED`、`MCP_ENABLED`（见 `.env.example`）。
- 离线部署与升级的完整步骤见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

## 快速开始

### 环境要求

- **部署**：Docker Engine 24+ 与 Docker Compose v2
- **本地开发**：Python 3.13（`uv`）、Node.js 20+、`pnpm`

### Docker Compose 一键启动（推荐）

```bash
cp .env.example .env
# 编辑 .env：设置 POSTGRES_PASSWORD、SECRET_KEY（≥32 位）、ADMIN_PASSWORD 等
docker compose up -d --build
# 访问 http://localhost:4074；同局域网设备访问 http://<本机IP>:4074
```

管理员账号固定为 `admin`，初始密码取自 `.env` 的 `ADMIN_PASSWORD`；首次登录会强制修改密码。
JWT access/refresh token 带服务端撤销版本；修改或重置密码后旧 token 立即失效。

### 本地开发

```bash
# 后端（需要可用的 PostgreSQL）
cd backend
uv sync
uv run uvicorn app.main:app --reload --port 8000

# 前端（新终端）
cd frontend
pnpm install
pnpm run dev
# 访问 http://127.0.0.1:5173
```

### 主要环境变量

完整清单见 [.env.example](.env.example)。

| 变量 | 说明 |
|---|---|
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | 数据库名 / 账号 / 密码 |
| `DATABASE_URL` | 后端数据库连接串 |
| `SECRET_KEY` | 会话签名密钥，至少 32 位 |
| `ADMIN_PASSWORD` | 初始管理员密码（仅数据库中无管理员时使用） |
| `STATISTICS_FACT_WRITES` / `STATISTICS_FACT_READS` | 统计事实表读写开关（默认关闭） |
| `AI_SOURCE_ENABLED` / `AI_EMBEDDING_ENABLED` / `MCP_ENABLED` | AI 能力开关（默认关闭） |

## 质量门禁

- **CI**：GitHub Actions 运行 → [`.github/workflows/quality-gates.yml`](.github/workflows/quality-gates.yml)
- **本地门禁**（按 [AGENTS.md](AGENTS.md) 的 L1 / L2 / L3 分级）：
  - L1：`cd frontend && pnpm run type-check`
  - L2：`cd backend && python -m compileall app`
  - L3：L2 全部通过 + 验收映射
- **测试**：`cd backend && pytest`；`cd frontend && pnpm test -- --run`
- **文档约定**：每次改动同步更新 `docs/` 相关文档与变更记录（同一提交）。

## 部署与升级

- **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)** — 离线部署与内网升级完整指南（出包、包级演练、已有内网实例升级、全新离线部署）
- **[docs/runbooks/IntranetUpgradeCard_014to047.md](docs/runbooks/IntranetUpgradeCard_014to047.md)** — 014 → 047 升级操作卡
- **[docs/runbooks/IntranetUpgradeRunbook20261023.md](docs/runbooks/IntranetUpgradeRunbook20261023.md)** — 内网升级实操线路图（含数据库安全铁律与回滚预案）

在有网的开发机上出包（Linux / WSL 或 Windows PowerShell）：

```bash
./scripts/export-images.sh          # 构建镜像 → 导出 tar → 打包源码 → manifest → 升级卡同步
./scripts/verify_release_package.sh # 包级演练（消费真实 migration_package）
```

产物在 `migration_package/`：`manifest.json`（Schema v2）、三份镜像 tar、`exam-system-source.tar`、`.env.example`。也可打为单个整合包 `exam-upgrade-<build_commit 前 7 位>.tar.gz`（详见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)）。
生产 runner 只接受 manifest 指定的不可变镜像，**不现场构建 / 不拉取**。

## 项目结构

```text
├── backend/                   FastAPI 后端
│   ├── app/                   api / core / models / schemas / services
│   ├── alembic/versions/      数据库迁移（当前 head 047）
│   ├── tests/                 pytest（含 tests/ai 真库车道）
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/                  Vue 3 前端
│   ├── src/                   pages / components / router / store / services / utils / data
│   ├── Dockerfile
│   └── package.json
├── docs/
│   ├── DEVELOPMENT.md         工程规范、架构、接口约定、质量门禁
│   ├── DEPLOYMENT.md          离线部署与内网升级
│   ├── McpClientGuide.md      MCP 客户端接入指南
│   ├── requirements/          需求、验收标准、审计与进度记录
│   └── runbooks/              内网升级操作卡与线路图
├── scripts/                   出包 / 发布 / 备份恢复 / 验收脚本
├── docker/                    pgvector 数据库镜像构建
├── docker-compose.yml         容器编排
├── AGENTS.md                  AI 协作规范
└── README.md
```

## 文档导航

| 文档 | 内容 |
|---|---|
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | 工程规范、架构、API 约定、质量门禁、变更记录 |
| [docs/requirements/ExamPracticeSystem.md](docs/requirements/ExamPracticeSystem.md) | 业务需求、验收标准、当前进度与任务记录 |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | 离线部署与内网升级完整指南 |
| [docs/McpClientGuide.md](docs/McpClientGuide.md) | MCP 客户端接入指南（令牌、scope、工具清单） |
| [docs/requirements/AiMcpIntegration.md](docs/requirements/AiMcpIntegration.md) | AI 接入规格与验收标准 |
| [docs/requirements/AiFoundationProgress.md](docs/requirements/AiFoundationProgress.md) | AI 基础建设施工台账 |
| [docs/requirements/FutureImprovements.md](docs/requirements/FutureImprovements.md) | 待开发需求、已知问题与验收风险池 |
| [docs/runbooks/IntranetUpgradeCard_014to047.md](docs/runbooks/IntranetUpgradeCard_014to047.md) | 014 → 047 内网升级操作卡 |
| [AGENTS.md](AGENTS.md) | AI 协作开发规范 |

> 历史审计与验收报告位于 `docs/requirements/`（`*AuditReport.md` / `*AcceptanceReport.md`）。

## 参与贡献

1. 开始前阅读 [AGENTS.md](AGENTS.md) 与 [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)。
2. 按任务等级执行质量门禁（L1 → L2 → L3），并同步更新相关文档。
3. 新需求、缺陷记录到 [docs/requirements/FutureImprovements.md](docs/requirements/FutureImprovements.md)。
4. 提交信息使用约定式提交（`feat:` / `fix:` / `docs:` / `ci:` 等）。

## 许可证

[MIT](LICENSE)
