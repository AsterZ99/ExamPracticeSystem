# DEVELOPMENT.md  
开发文档 – 局域网考试练习系统

---

## 1. 项目概述
- **系统类型**：局域网网页考试练习平台  
- **前端技术栈**：Vue 3 + TypeScript + Pinia + Vue Router + Axios + Element Plus  
- **包管理**：前端 `pnpm`，后端 `uv`
- **后端技术栈**：Python FastAPI + SQLAlchemy + Pydantic + Alembic + PostgreSQL  
- **数据库**：PostgreSQL 16，支持多用户并发读写  
- **部署方式**：
  - Docker Compose 编排三个服务：PostgreSQL + FastAPI 后端 + Nginx 前端
  - 前端 Nginx 提供静态文件服务，反向代理 `/api/` 到后端
  - 局域网用户通过浏览器访问前端页面

### 1.1 文档职责
- `README.md`：项目简介、快速启动、默认账号和文档入口。
- `docs/DEVELOPMENT.md`：工程事实，包括架构、运行方式、接口约定、部署方式和质量门禁。
- `docs/requirements/ExamPracticeSystem.md`：业务事实，包括功能范围、验收标准、当前状态和任务变更记录。
- `AGENTS.md`：AI 协作流程与质量要求；如与本文件冲突，以本文件的工程约束为准。

---

## 1.2 快速开始

### 方式一：Docker 部署（推荐，无需本地安装）

```bash
# 前置条件：安装 Docker Desktop for Windows

# 首次启动：复制 .env.example 为 .env，并替换其中所有 replace-* 值
Copy-Item .env.example .env

# 一键启动全部服务（构建并启动）
docker compose up -d --build

# 访问 http://localhost:4074 即可使用
# 管理员账号：admin；初始密码由 .env 的 ADMIN_PASSWORD 提供，首次登录必须修改
```

Docker Compose 会自动创建 PostgreSQL 容器 + 后端 API + 前端 Nginx。数据库密码、JWT 密钥和管理员初始密码均必须通过 `.env`/环境变量提供，不能使用仓库默认值。所有后端实例必须使用同一个 `SECRET_KEY`；本地手动启动和 Docker 启动不得使用不同密钥，否则已有 JWT 会全部失效。
数据库健康检查会读取 `POSTGRES_USER` 和 `POSTGRES_DB` 环境变量；修改 PostgreSQL 用户或数据库名时无需再改 Compose 健康检查命令。

### 方式二：本地手动启动

```bash
# 前置条件：安装 PostgreSQL 并创建数据库 exam_system；在环境变量或 backend/.env 中提供 DATABASE_URL、SECRET_KEY、ADMIN_PASSWORD

# 1. 启动后端
cd backend
uv sync                              # 安装依赖
uv run uvicorn app.main:app --reload --port 8000   # 启动 API（热重载）
# API 文档 → http://127.0.0.1:8000/docs

# 2. 新开终端，启动前端
cd frontend
pnpm install                         # 安装依赖
pnpm run dev                         # 启动开发服务器 → http://127.0.0.1:5173
```

> **数据库迁移**：Docker 启动或本地 `uvicorn` 启动时，后端 lifespan 自动执行 `alembic upgrade head`，无需手动操作。
>
> **PostgreSQL 本地安装提示**：可用 `docker compose up -d db` 仅启动数据库容器，无需本地安装 PostgreSQL。

> **时间规范**：系统统一使用北京时间（`Asia/Shanghai`）。PostgreSQL 的 `timestamptz` 仍保存时间点，应用和迁移连接、Docker 数据库会话及后端日志均显式使用北京时间；前端展示也显式指定北京时间，不依赖访问者电脑时区。公告失效时间按北京时间录入。历史时间无需迁移，读取时会按北京时间呈现。

---

## 2. 项目目录结构

```
/project-root
│
├── backend/             # FastAPI 后端
│   ├── app/
│   │   ├── main.py         # FastAPI 启动入口（lifespan: 建表 + Alembic 迁移 + 数据回填 + 种子管理员）
│   │   ├── api/v1/         # API 路由（users, questions, banks, exams, wrongs, rankings, analysis, supplements, notifications, feedback）
│   │   ├── core/           # 配置、数据库引擎、JWT 安全
│   │   ├── models/         # SQLAlchemy ORM 模型（含考试、错题、知识补充、通知、公告和反馈）
│   │   ├── schemas/        # Pydantic 请求/响应（含考试结果、知识补充、通知、反馈和导入预览）
│   │   ├── services/       # 核心业务逻辑
│   │   └── utils/          # 工具类
│   ├── alembic/            # Alembic 数据库迁移
│   │   ├── env.py          # 迁移环境配置（复用项目 engine 和 Base.metadata）
│   │   ├── script.py.mako  # 迁移模板
│   │   └── versions/       # 版本化迁移脚本
│   ├── alembic.ini         # Alembic 配置
│   ├── Dockerfile          # 后端容器镜像（基于 python:3.13-slim + uv）
│   ├── .dockerignore
│   ├── pyproject.toml      # 依赖管理（uv）
│   └── uv.lock             # 锁定版本
│
├── frontend/            # Vue 前端
│   ├── src/
│   │   ├── components/     # 可复用组件
│   │   │   ├── SupplementSubmit.vue  # 知识补充提交组件
│   │   │   ├── QuestionReviewDialog.vue # 题目/错题详情与知识补充
│   │   │   └── NotificationCenter.vue # 用户通知中心（未读红点与一键已读）
│   │   │   ├── Changelog.vue # 更新日志
│   │   │   └── Feedback.vue # 公共需求/BUG 反馈墙与留言
│   │   ├── pages/          # 页面组件
│   │   │   ├── Login.vue           # 单页面登录/注册切换
│   │   │   ├── Home.vue            # 首页
│   │   │   ├── ExamList.vue        # 组卷列表
│   │   │   ├── ExamDetail.vue      # 答题页（含交卷后结果回顾）
│   │   │   ├── PracticeConfig.vue  # 练习模式配置页
│   │   │   ├── PracticeSession.vue # 练习模式答题页（逐题即时反馈）
│   │   │   ├── BrowseConfig.vue    # 背题模式配置页
│   │   │   ├── BrowseSession.vue   # 背题模式浏览页
│   │   │   ├── Dashboard.vue       # 个人看板
│   │   │   ├── Wrongs.vue          # 错题本
│   │   │   ├── Rankings.vue        # 排行榜
│   │   │   ├── Analysis.vue        # 学情分析
│   │   │   ├── AttemptDetail.vue   # 历史答题详情
│   │   │   └── admin/
│   │   │       ├── Banks.vue           # 题库管理
│   │   │       ├── Questions.vue       # 题目管理（CRUD+导入）
│   │   │       ├── Users.vue           # 用户管理
│   │   │       ├── AdminDashboard.vue  # 管理员数据看板
│   │   │       ├── AdminHealth.vue     # 系统健康页
│   │   │       ├── AdminSupplements.vue # 知识补充审批
│   │   │       └── AdminAnnouncements.vue # 系统公告管理
│   │   ├── router/         # Vue Router 配置（含 auth/admin 路由守卫）
│   │   ├── store/          # Pinia 用户状态管理
│   │   ├── services/       # HTTP 请求封装（http.ts）
│   │   └── types/          # TypeScript 接口定义
│   ├── Dockerfile          # 前端多阶段构建镜像（node:22-alpine → nginx:alpine）
│   ├── public/architecture-diagram.html # 首页弹框使用的自包含架构图
│   ├── nginx.conf          # Nginx 反向代理 /api/ 到后端
│   ├── .dockerignore
│   └── package.json
│
├── docs/
│   ├── requirements/       # 需求文档
│   └── DEVELOPMENT.md
│
├── scripts/                # 工具脚本
│   ├── init-db.py          # 历史初始化脚本；当前默认由 main.py lifespan 自动建表/迁移
│   ├── seed.py             # 种子管理员
│   ├── sample-questions.csv  # 15题示例题库
│   ├── backup.ps1          # Windows 数据库备份
│   ├── backup.sh           # Linux 数据库备份
│   ├── restore.ps1         # Windows 数据库恢复
│   ├── restore.sh          # Linux 数据库恢复
│   ├── smoke-api.py        # API Smoke Test
│   └── export-images.ps1           # 生成内网迁移包（build + save images + archive）
│
├── migration_package/      # 迁移包输出目录（gitignored）
│   ├── postgres-16-alpine.tar
│   ├── exam-backend.tar
│   ├── exam-frontend.tar
│   └── exam-system-source.tar
│
├── docker-compose.yml      # PostgreSQL 16 + 后端 + 前端（端口4074）
└── .gitignore
```

---

## 3. 数据库设计

### 3.1 users
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 用户唯一ID |
| username | varchar(50) UNIQUE | 用户名 |
| password_hash | varchar | bcrypt 密码哈希 |
| role | varchar(20) | `admin` / `user` |
| must_change_password | boolean | 是否必须先修改管理员初始密码或管理员重置的密码 |
| create_time | timestamp | 注册时间 |

### 3.2 questions
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 题目ID |
| type | varchar(20) | `single`/`multiple`/`judge`/`fill`/`essay` |
| content | text | 题干 |
| options | json | A-F 选项数组（选择题）；判断题 `["正确","错误"]` |
| answer | text | 正确答案（多选用 JSON 字符串） |
| tags | json | 标签/知识点数组 |
| bank_id | int FK→question_banks | 所属题库ID |
| explanation | text | 答案解析（管理员填写，知识补充审批后也会更新） |

### 3.3 exams
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 组卷ID |
| name | varchar(100) | 组卷名称 |
| question_ids | json | 题目ID数组（旧，仅兼容旧导入） |
| question_score_map | json nullable | 旧版固定题目试卷的分值配置；新试卷使用 `exam_sections` |
| duration_minutes | int | 考试时长（分钟），默认30 |
| creator_id | int FK→users | 创建者ID |
| visibility | varchar(20) | `private`/`shared`/`official`，默认 `private` |
| bank_id | int FK→question_banks | 所属题库ID；题库被题目或试卷引用时不可删除 |
| shuffle_options | boolean | 考试/练习抽题时是否打乱单选、多选选项顺序 |
| auto_compose | boolean | 是否为自动组卷；创建时按题库库存和单题分值计算题数 |
| create_time | timestamp | 创建时间 |

### 3.4 exam_sessions（考试会话）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 会话ID |
| user_id | int FK→users | 参加用户 |
| exam_id | int FK→exams | 组卷ID |
| question_ids | json | 本次考试固定的题目ID数组 |
| question_snapshot | json | 题干、选项、答案、解析和分值快照 |
| started_at | timestamp | 服务端开始时间 |
| expires_at | timestamp | 服务端截止时间 |
| submitted_at | timestamp nullable | 提交时间；未提交时为空 |

考试开始时生成会话并冻结题目集合；提交时必须使用该会话，服务端按快照和 `expires_at` 校验，避免考试期间题库修改或客户端篡改影响成绩。

### 3.5 exam_sections（试卷组成规则）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 记录ID |
| exam_id | int FK→exams | 组卷ID |
| question_type | varchar(20) | 题型（single/multiple/judge/fill/essay） |
| question_count | int | 该题型抽取题数 |
| score_per_question | int | 每题分值 |

试卷通过 sections 定义组成，答题时自动从题库中按题型随机抽取对应数量题目。总分 = sum(count × score_per_question) = 100。自动组卷时，创建请求只需提交题型和每题分值，后端按题库库存计算并持久化 `question_count`，保证之后每次考试的总分和题量稳定。

### 3.6 attempts
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 尝试记录ID |
| user_id | int nullable FK→users | 当前用户引用；用户删除后 `SET NULL` |
| exam_id | int nullable FK→exams | 当前试卷引用；试卷删除后 `SET NULL` |
| user_id_snapshot | int nullable | 提交时用户ID |
| username_snapshot | varchar(50) nullable | 提交时用户名 |
| exam_name_snapshot | varchar(100) nullable | 提交时试卷名称 |
| answers | json | `{question_id: user_answer}` |
| score | int | 得分 |
| total_score | int | 本次试卷总分快照 |
| question_ids | json | 本次答题题目ID数组 |
| question_snapshot | json | 本次提交时的题目、题库名称、用户答案、正确答案、判定、解析和分值快照 |
| session_id | int FK→exam_sessions nullable | 关联考试会话 |
| timestamp | timestamp | 提交时间 |

### 3.7 knowledge_supplements（知识补充）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 记录ID |
| question_id | int FK→questions | 关联题目 |
| user_id | int FK→users | 提交用户 |
| content | text | 补充内容 |
| status | varchar(20) | `pending`/`approved`/`rejected` |
| review_comment | text nullable | 管理员审批意见 |
| created_at | timestamp | 提交时间 |
| reviewed_at | timestamp | 审批时间 |
| reviewer_id | int FK→users | 审批管理员 |

用户提交知识补充 → 管理员审批 → 批准时 content（或编辑后）写入 question.explanation。

### 3.8 notifications / announcements（通知与公告）
`notifications` 保存面向单个用户的站内通知，支持已读状态和关联业务对象；`announcements` 保存管理员发布的全局公告，`announcement_reads` 单独记录每个用户的已读状态，避免为全体用户复制公告记录。

通知和公告均只在登录用户可见，管理员发布公告需要管理员权限。知识补充提交会提醒管理员，采纳或驳回会通知提交用户；驳回意见保存在 `knowledge_supplements.review_comment`。

### 3.9 feedback / feedback_comments（需求与 BUG 反馈）
`feedback` 保存用户提交的功能需求和 BUG，包含描述、复现信息、严重程度、处理状态和用户身份快照；`feedback_comments` 保存所有登录用户和管理员的公开留言。反馈及留言采用历史身份快照，用户删除后仍保留内容。

所有登录用户可查看全部反馈、打开详情和发表评论；管理员可更新 `pending/in_progress/resolved/rejected` 状态并填写处理说明。新反馈通知管理员，管理员处理结果通知提报用户。

### 3.9 wrongs
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 错题记录ID |
| user_id | int FK→users | 用户ID |
| question_id | int FK→questions | 题目ID |
| last_attempt | timestamp | 最近一次练习时间 |
| wrong_count | int | 错误次数 |
| streak | int | 连续答对次数 |
| mastered | boolean | 是否已达到掌握阈值 |

`wrongs` 对 `(user_id, question_id)` 建立唯一约束；答错采用并发安全 upsert，答对会更新连续答对状态和最近练习时间。

### 3.10 practice_attempts
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 练习记录ID |
| user_id | int FK→users | 用户ID |
| bank_id | int FK→question_banks nullable | 练习题库 |
| answers | json | `{question_id: user_answer}` |
| correct_count | int | 服务端重判后的正确数 |
| total_count | int | 本次记录的题目数 |
| event_id | varchar(128) nullable | 客户端事件幂等号；同一用户重复提交相同事件只保留一条 |
| user_id_snapshot / username_snapshot | int / varchar(50) nullable | 提交时用户身份 |
| bank_id_snapshot / bank_name_snapshot | int / varchar(100) nullable | 提交时题库身份 |
| question_snapshot | json nullable | 每道题的题干、题型、答案、题库、用户答案和判定快照 |
| timestamp | timestamp | 记录时间 |

`attempts`、`practice_attempts` 和知识补充记录使用不可变身份/题目快照。删除用户、题目、试卷或题库只解除 live FK，不级联删除历史事件；统计、看板、导出和排行榜按快照优先，当前表仅作为旧数据兼容回退。

---

## 4. 后端 API 设计

所有 API 统一前缀 `/api/v1`。

### 4.0 权限访问矩阵
| 健康检查（/about/health） | 读取 | ✅ | ❌ 403 |
| 系统资源（/about 中的 system 字段） | 读取 | ✅ | ❌ 仅返回 stats/tech_stack |

| 资源 | 操作 | 管理员 (admin) | 普通用户 (user) |
|------|------|---------------|-----------------|
| 题目 (questions) | 读取 | ✅ 全部 | ✅ 全部 |
| 题目 (questions) | 增/改/删/导入 | ✅ | ❌ 403 |
| 试卷 (visibility=official) | 读取/答题/排行榜 | ✅ 全部 | ✅ 全部 |
| 试卷 (visibility=shared) | 读取/答题/排行榜 | ✅ 全部 | ✅ 全部 |
| 试卷 (visibility=private) | 读取/答题/排行榜 | ✅ 全部 | ✅ 仅本人创建 |
| 试卷创建 | 创建 | ✅（可选 official/shared/private） | ✅（仅 shared/private） |
| 试卷可见性变更 | 更新 | ✅ 任意试卷 | ✅ 仅本人的试卷，不可设 official |
| 答题结果 (attempts) | 查看 | ✅ 全部用户的明细 | ✅ 仅本人的明细 |
| 答题结果 | 导出 CSV | ✅ | ❌ 403 |
| 错题本 | 查看/重练/删除 | ✅ 任意用户 | ✅ 仅本人 |
| 个人看板 | 查看 | ✅ 任意用户 | ✅ 仅本人 |
| 学情分析（汇总数据） | 查看 | ✅ | ✅（仅汇总，无用户级明细） |
| 学情分析（生成易错题库） | 操作 | ✅ | ❌ 403 |
| 用户管理 | CRUD | ✅ | ❌ 403 |

权限实现方式：
- `require_admin()` — 管理员专用接口
- `require_self_or_admin()` — 用户私有资源校验
- `_ensure_exam_visible()` — 试卷可见性校验（admin 可见全部，user 仅可见官方或本人创建）
- `get_results` 对非管理员自动过滤 `user_id == current_user.id`

### 4.1 用户管理
- **POST /api/v1/users/register** – 注册新用户（201）
- **POST /api/v1/users/login** – 登录，返回 JWT token 和 `must_change_password` 标记
- **POST /api/v1/users/refresh** – 使用 refresh token 换取新的 access/refresh token
- **GET /api/v1/users/me** – 获取当前用户信息
- **GET /api/v1/users/{id}/dashboard** – 个人看板数据（按题库划分的统计数据：考试次数/正确率/错题数/平均分/最高分/题型正确率/得分历史；全局练习题数；仅本人或管理员）

### 4.2 题库管理（管理员）
- **GET /api/v1/banks** – 获取按 `sort_order` 排序的题库列表，返回 `is_default` 标记
- **POST /api/v1/banks** – 创建题库；无默认题库时新建题库自动成为默认题库
- **PUT /api/v1/banks/{id}** – 编辑题库名称、描述或来源配置
- **DELETE /api/v1/banks/{id}** – 删除未被题目/试卷引用的题库；删除默认题库后自动将当前顺序第一的题库设为默认
- **PUT /api/v1/banks/settings** – 管理员批量保存题库顺序和默认题库；`bank_order` 必须完整且不重复，数据库保证最多一个默认题库
- **GET /api/v1/questions** – 查询题目（可选 type/tag/search/bank_id 筛选，skip/limit 分页）
- **POST /api/v1/questions** – 创建单题（201）
- **GET /api/v1/questions/{id}** – 获取单题
- **PUT /api/v1/questions/{id}** – 编辑题目
- **DELETE /api/v1/questions/{id}** – 删除题目（204）
- **POST /api/v1/questions/import** – 批量导入 CSV / XLSX / TXT（传统 `.xls` 需先另存为 `.xlsx`；支持 `exam_name` 表单参数自动创建固定题目组卷，题目文件中的旧 `score` 列会被忽略；支持 `column_mapping` JSON 参数映射列名）
- **POST /api/v1/questions/import/preview** – 预览文件内容，返回 headers + 前 5 条样本 + 总条数
- **POST /api/v1/questions/convert-word** – 解析 .docx 文件，返回结构化题目行 + 未解析文本（管理员）

### 4.3 组卷与练习
- **GET /api/v1/exams** – 获取所有组卷列表（含 sections 配置；用户可见 official + shared + 本人创建）
- **POST /api/v1/exams** – 创建组卷（手动模式的 sections 定义题型/题数/每题分值，总分必须=100；自动模式传 `auto_compose=true`，sections 只需定义题型/每题分值，后端按题库库存自动计算题数并确保总分=100；`question_type` 不允许重复，重复返回 400；支持 `visibility` 字段）；支持 `shuffle_options` 字段（打乱选项顺序）
- **GET /api/v1/exams/{id}** – 获取组卷信息（含 sections）
- **PUT /api/v1/exams/{id}** – 更新试卷名称、时长、打乱选项或完整组卷配置；管理员可更新任意试卷，创建者可更新自己的试卷；sections 更新会重新校验题型唯一、题库库存、自动组卷和总分=100，固定题目导入卷不支持改组卷配置
- **GET /api/v1/exams/{id}/questions** – 兼容旧客户端：根据 sections 从题库随机抽取题目并返回题目/选项/分值，但不返回答案和解析；当试卷 `shuffle_options=true` 时，单选题/多选题选项顺序随机打乱。正式考试应使用 `/start`，因为该接口每次请求可能重新抽题
- **POST /api/v1/exams/{id}/start** – 创建考试会话（201），返回固定题目快照、`session_id`、`started_at` 和 `expires_at`；开始考试的题目响应会隐藏答案和解析，提交后由服务端结果返回
- **PATCH /api/v1/exams/{id}/visibility** – 更新试卷可见性（创建者可切换 private↔shared，管理员可设 official）
- **POST /api/v1/exams/{id}/submit** – 提交答案，必须携带对应 `session_id` 和完整且顺序一致的 `question_ids`；服务端按会话快照重判并拒绝越权、重复提交和超时请求，返回 `AttemptResult`
- **GET /api/v1/exams/{id}/results** – 获取组卷所有提交记录
- **GET /api/v1/exams/{id}/rankings** – 指定组卷排行榜（得分降序）
- **GET /api/v1/exams/{id}/export** – 导出组卷所有提交记录为 CSV（管理员，返回文件下载）
- **GET /api/v1/questions/practice**：自由练习抽题（types/order/limit/bank_id 过滤；order=random 打乱题目顺序；shuffle_options=true 打乱单选/多选选项顺序）

答题判分统一走后端答案判定逻辑：单选/判断去除空白并忽略大小写；多选题按选项集合比较，用户提交顺序不影响正确性；填空/简答去除首尾空白后比较。考试提交和练习记录均由服务端重新判分，不信任客户端传入的 `correct` 字段。

### 4.4 提交响应（AttemptResult）
```json
{
  "attempt_id": 1,
  "score": 8,
  "total": 15,
  "details": [
    { "question_id": 1, "correct": true, "user_answer": "A", "correct_answer": "A", "score": 1, "max_score": 1 },
    { "question_id": 2, "correct": false, "user_answer": "B", "correct_answer": "C", "score": 0, "max_score": 1 }
  ]
}
```

### 4.5 学情分析

- **GET /api/v1/analysis/dashboard** – 分析仪表盘：整体正确率、活跃用户数、难题Top10、高频错题Top10（可选 `bank_id`）；返回 `practice_items`（练习答题次数）、`exam_attempts`（考试提交次数）
- **GET /api/v1/analysis/questions** – 每题分析：按历史答题快照计算总次数、正确数、正确率和错误数（可选 `bank_id`/`min_attempts`/`sort`/`limit`；已删除题目仍可显示）
- **GET /api/v1/analysis/admin-dashboard** – 管理员数据看板：用户活跃排行、题库使用统计、题型正确率、最近提交记录（仅管理员）
- **POST /api/v1/analysis/generate-bank** – 生成易错题题库（`name`/`threshold`/`max_questions`/`source_bank_id`），命中题目会完整复制进新题库（原题库不变），`source_config` 记录分析源与来源题目 ID
- **POST /api/v1/analysis/record-practice-attempt** – 记录自由练习答案（`bank_id`、可选 `event_id`、`answers`）；服务端校验题目归属、重新判分，并在同一事务中更新错题；同一用户重复使用 `event_id` 幂等返回 204
- **POST /api/v1/analysis/record-practice-mistakes** – 兼容旧客户端记录自由练习中的错题（`list[{question_id, user_answer}]`），服务端校验为错误后 upsert 到 Wrong 表；新客户端应使用 `record-practice-attempt`

### 4.6 答题记录详情
- **GET /api/v1/attempts/{attempt_id}** – 获取单次提交的完整答题详情（含题干、选项、用户答案、正确答案、每题得分和正误；仅本人或管理员）

### 4.7 错题本
- **GET /api/v1/users/{id}/wrongs** – 获取错题列表（可选 type/tag/bank_id 筛选）
- **POST /api/v1/users/{id}/wrongs/retry** – 返回所有错题用于重练
- **DELETE /api/v1/users/{id}/wrongs/{question_id}** – 删除错题记录（204）

用户私有资源（个人看板、错题本）必须校验本人或管理员权限；试卷详情、抽题、提交、结果、组卷排行榜需校验当前用户可见性（管理员可见全部，普通用户可见官方试卷和本人创建的试卷）。

### 4.8 排行榜
- **GET /api/v1/pk/rankings/summary** – 一次返回排行榜页面所需的全部类型（total_score/avg_score/accuracy/supplements/attempts/activity）；可选 `bank_id` 参数筛选题库，对 total_score/avg_score/accuracy/attempts 生效，supplements/activity 始终全局统计。排行榜页面使用该接口，避免首次加载并发扫描历史数据。
- **GET /api/v1/pk/rankings** – 兼容旧客户端的单类型排行榜（`type`: total_score/avg_score/accuracy/supplements/attempts/activity；可选 `bank_id` 参数筛选题库，对 total_score/avg_score/accuracy/attempts 生效；supplements/activity 始终全局统计）
- **GET /api/v1/exams/{id}/rankings** – 指定组卷排行榜

### 4.8.1 首页系统信息与统计接口性能

- **GET /api/v1/about** – 首页系统信息、资源使用率和全局统计；接口结果在后端进程内缓存 5 秒，CPU 采样使用非阻塞方式，避免首页请求被系统资源采样阻塞。
- **GET /api/v1/about/health** – 管理员健康探测：数据库连接、后端运行信息和系统资源。
- **GET /api/v1/about/health/logs** – 管理员读取后端进程最近日志，`limit` 范围为 1–5000，默认 200；日志仅保留内存环形缓冲中的最近 5000 条。
- **GET /api/v1/about/health/logs/export** – 管理员下载限定条数的纯文本日志，`limit` 范围为 1–5000，默认 1000。
- `/analysis/dashboard`、`/analysis/questions`、`/analysis/admin-dashboard`、`/users/{id}/dashboard` 和 `/pk/rankings/summary` 均应优先复用一次解析后的历史快照，避免按题库或用户重复扫描历史记录。
- 首页每 5 秒刷新一次 `/about` 以更新资源指标；短缓存只影响资源/数量展示的实时性，不影响考试、提交和历史统计数据。

后端日志输出到 stdout，并由 Docker `json-file` 驱动按 10 MB × 3 个文件轮转；应用、Uvicorn 和 PostgreSQL 日志使用 `Asia/Shanghai`。题库导入日志只记录数量和题库 ID，不记录答案、选项、解析或 SQL 参数。健康页日志来自当前后端进程，不读取宿主机日志文件，多 worker 部署时各 worker 的内存日志相互独立。

### 4.9 知识补充
- **POST /api/v1/questions/{question_id}/supplements** – 用户提交知识补充（201；练习/考试/背题模式均可）
- **GET /api/v1/admin/supplements** – 管理员查看补充列表（可选 `status` 参数：pending/approved/rejected）
- **GET /api/v1/admin/supplements/pending-count** – 管理员获取待处理知识补充数量，用于后台导航提示
- **PATCH /api/v1/supplements/{supplement_id}** – 管理员审批（`status: approved|rejected`，可选 `content` 编辑补充内容）；批准后自动更新对应题目的 `explanation` 字段

提交接口对登录用户开放（无需门控），审批和列表仅管理员可用。审批时 `content` 为空则使用原补充内容写回解析；审批必须针对 `pending` 记录，`review_comment` 用于反馈审批意见。

### 4.10 通知与公告
- **GET /api/v1/notifications/feed** – 获取当前用户的个人通知和有效全局公告，返回未读总数
- **GET /api/v1/notifications** – 获取当前用户个人通知，可用 `unread_only` 和 `limit` 筛选
- **GET /api/v1/notifications/unread-count** – 获取个人通知与全局公告合计未读数
- **POST /api/v1/notifications/{id}/read** – 标记个人通知已读
- **POST /api/v1/notifications/read-all** – 标记个人通知和当前有效系统公告全部已读
- **POST /api/v1/announcements/{id}/read** – 标记全局公告已读
- **POST /api/v1/admin/announcements** – 管理员发布全局公告（支持 `info/success/warning/danger` 和可选失效时间）
- **GET /api/v1/admin/announcements** – 管理员查看已发布公告

通知中心位于登录后顶部导航。第一阶段采用登录/页面打开时拉取，不引入 WebSocket、邮件或浏览器推送。

### 4.11 需求与 BUG 反馈
- **POST /api/v1/feedback** – 登录用户提交功能需求或 BUG（201）
- **GET /api/v1/feedback** – 登录用户查看全部提报，支持 `type` 和管理员专用 `status` 筛选
- **GET /api/v1/feedback/{id}** – 查看反馈详情及全部公开留言
- **POST /api/v1/feedback/{id}/comments** – 登录用户追加公开留言
- **GET /api/v1/feedback/pending-count** – 管理员获取待处理数量
- **PATCH /api/v1/feedback/{id}** – 管理员更新状态和处理说明；处理说明同时写入留言并通知提报用户

---

## 5. 前端架构说明

### 5.1 页面路由
| 路径 | 页面 | 权限 | 说明 |
|------|------|------|------|
| `/login` | 登录/注册 | 公开 | 单页面登录/注册切换 |
| `/` | 首页 | 登录用户 | 功能入口导航（考试/练习/背题/看板/错题/排行） |
| `/exams` | 考试模式 | 登录用户 | 组卷列表 + 创建试卷对话框（手动配置题型/题数/分值或自动配置题型/分值） |
| `/exams/:id` | 考试答题 | 登录用户 | 答题 + 交卷后结果回顾，导航网格按题型分组 |
| `/exams/:id/rankings` | 组卷排行榜 | 登录用户 |
| `/practice` | 练习模式配置 | 登录用户 | 选择题库/题型/顺序/题数 |
| `/practice/session` | 练习模式答题 | 登录用户 | 逐题作答即时反馈 |
| `/browse` | 背题模式配置 | 登录用户 | 选择题库/题型/题数 |
| `/browse/session` | 背题模式浏览 | 登录用户 | 直接看题+答案+解析，可提交知识补充 |
| `/dashboard` | 个人看板 | 登录用户 |
| `/wrongs` | 错题本 | 登录用户 | 列表/筛选/移除/清空；可查看题目、答案、解析和错题记录，并提交知识补充；重练模式逐题作答即时反馈 |
| `/rankings` | 排行榜 | 登录用户 | 全局排行榜 |
| `/analysis` | 学情分析 | 登录用户 | 整体正确率/难题Top10/高频错题；可查看题目详情并提交知识补充 |
| `/admin` | 题库管理 | 管理员 |
| `/admin/dashboard` | 数据看板 | 管理员 | 用户活跃/题库使用/题型正确率 |
| `/admin/health` | 系统健康 | 管理员 | 健康探测+系统资源 |
| `/admin/supplements` | 知识审批 | 管理员 | 待审批/已采纳/已驳回三栏 |
| `/admin/announcements` | 系统公告 | 管理员 | 发布和查看全局公告 |
| `/changelog` | 更新日志 | 登录用户 | 查看结构化版本更新记录，适配三种主题 |
| `/feedback` | 需求与 BUG 反馈 | 登录用户 | 浏览全部反馈、提交提报、查看详情和留言 |
| `/admin/feedback` | 反馈处理 | 管理员 | 查看全部反馈、留言和更新处理状态 |
| `/admin/users` | 用户管理 | 管理员 |
| `/admin/banks/:bankId/questions` | 题目管理 | 管理员 | 指定题库的 CRUD + 导入 |

### 5.2 答题页面（ExamDetail.vue）
- **顶部栏**：组卷名称、得分（交卷后）/ 倒计时（交卷前）、进度统计
- **左侧面板**：按题型分组导航网格，每组标题显示题型名称及题号范围
  - 交卷前：灰=未答、绿=已答、蓝=当前
  - 交卷后：绿=正确、红=错误
- **右侧面板**：单题展示，A-F 选项
  - 交卷后选项禁用，绿色高亮正确答案，红色高亮错误选择
  - 填空/简答题仅交卷后显示答案对比
- **底部栏**：提交按钮（交卷前）/ 返回按钮（交卷后）
- 倒计时归零自动交卷
- 进入考试先调用 `POST /exams/{id}/start` 获取 `session_id`、服务端截止时间和题目快照；提交时发送该会话的完整 `question_ids`，后端按快照评分
- **底部栏**：提交按钮（交卷前）/ 返回按钮（交卷后）
- 倒计时归零自动交卷

### 5.3 状态管理
- Pinia `useUserStore`：token、用户信息、登录/登出/注册
- `NotificationCenter.vue`：加载个人通知和全局公告、固定触发区未读红点、单条标记已读和一键全部已读；App 顶部工具区在窄屏独立成行，避免通知数量挤占导航

### 5.4 HTTP 服务封装
- `frontend/src/services/http.ts`：Axios 实例，自动附加 JWT 请求头；access token 失效时自动刷新并重试，交卷认证失败不清除考试状态；错误日志不输出请求体

---

## 6. 部署方案

### 6.1 Docker 部署（推荐）

```bash
# 构建并启动全部服务
docker compose up -d --build

# 查看日志
docker compose logs -f

# 停止并移除容器（保留数据卷）
docker compose down
```

**数据库迁移**：Docker 启动时后端 lifespan 自动执行 `alembic upgrade head`，无需手动操作。迁移 014 会回填旧考试记录的题目快照、增加练习事件幂等约束、保护题库引用和标记初始管理员必须改密；迁移 015 增加通知、公告、公告已读状态和知识补充审批意见；迁移 016 增加题库自定义顺序、默认题库及唯一默认约束；迁移 017 增加考试/练习/知识补充的历史身份与题目快照，并将历史关联 FK 改为 `SET NULL`；迁移 018 移除题目固有分值并转移旧试卷配置；迁移 019 增加自动组卷标记；迁移 020 增加反馈和公开留言表。

#### 手动执行迁移
```bash
# 进入后端容器执行迁移
docker compose exec backend sh -c "cd /app && uv run alembic upgrade head"

# 查看当前版本
docker compose exec backend sh -c "cd /app && uv run alembic current"

# 生成新的自动迁移（本地开发环境，需先启动数据库）
cd backend
uv run alembic revision --autogenerate -m "描述变更"
```

启动后访问 `http://<局域网IP>:4074`。

### 6.2 已有内网实例升级（数据库安全要求）

内网已有数据时，升级只替换应用镜像和源码，不重建数据库。以下命令在目标机器原 Compose 项目目录执行；完整说明和变量解释见 README 的“已有内网系统升级”。

~~~powershell
$ProjectDir = "C:/ExamPracticeSystem"
$PackageDir = "C:/migration_package"
$BackupDir = "C:/ExamPracticeSystem-backups"

Set-Location $ProjectDir
docker compose ps
docker volume ls | Select-String "pgdata"

New-Item -ItemType Directory -Force $BackupDir | Out-Null
$BackupPath = Join-Path $BackupDir ("before-upgrade_{0}.sql" -f (Get-Date -Format "yyyyMMdd_HHmmss"))
& (Join-Path $ProjectDir "scripts/backup.ps1") -OutputPath $BackupPath
$BackupFile = Get-Item $BackupPath -ErrorAction Stop
if ($BackupFile.Length -le 0) { throw "Database backup is empty: $BackupPath" }
$BackupFile | Select-Object FullName, Length

# 旧版本没有 .env 时，才执行下面两行；已有 .env 不要覆盖
Copy-Item (Join-Path $PackageDir ".env.example") (Join-Path $ProjectDir ".env")
notepad (Join-Path $ProjectDir ".env")

docker compose config --quiet
docker load -i (Join-Path $PackageDir "postgres-16-alpine.tar")
docker load -i (Join-Path $PackageDir "exam-backend.tar")
docker load -i (Join-Path $PackageDir "exam-frontend.tar")
tar -xf (Join-Path $PackageDir "exam-system-source.tar") -C $ProjectDir
docker compose config --quiet
docker compose up -d --no-build
docker compose ps
docker compose logs --tail=100 backend
~~~

Ubuntu / Linux 服务器使用下面的等价流程（在原 Compose 项目目录执行）：

~~~bash
PROJECT_DIR=/opt/exam-practice-system
PACKAGE_DIR=/opt/migration_package
BACKUP_DIR=/opt/exam-practice-backups

cd "$PROJECT_DIR"
docker compose ps
docker volume ls --filter name=pgdata
mkdir -p "$BACKUP_DIR"
BACKUP_PATH="$BACKUP_DIR/before-upgrade_$(date +%Y%m%d_%H%M%S).sql"
bash "$PROJECT_DIR/scripts/backup.sh" --output "$BACKUP_PATH"
test -s "$BACKUP_PATH"

# 旧版本没有 .env 时才执行；已有 .env 不要覆盖
if [ ! -f "$PROJECT_DIR/.env" ]; then
  cp "$PACKAGE_DIR/.env.example" "$PROJECT_DIR/.env"
  nano "$PROJECT_DIR/.env"
fi

docker load -i "$PACKAGE_DIR/postgres-16-alpine.tar"
docker load -i "$PACKAGE_DIR/exam-backend.tar"
docker load -i "$PACKAGE_DIR/exam-frontend.tar"
tar -xf "$PACKAGE_DIR/exam-system-source.tar" -C "$PROJECT_DIR"
cd "$PROJECT_DIR"
docker compose config --quiet
docker compose up -d --no-build
docker compose ps
docker compose logs --tail=100 backend
~~~

如果当前用户不在 docker 用户组，备份命令也要使用 sudo bash ...，并给每条 docker compose/docker load 命令加 sudo。

Ubuntu 旧版本没有 .env 时，必须填写原数据库的 POSTGRES_DB、POSTGRES_USER、POSTGRES_PASSWORD 和 DATABASE_URL；不要使用开发机配置或模板占位符。升级已有实例不要执行 restore.sh，也不要执行 down -v、删除 pgdata 卷或带 --volumes 的清理命令。

如果旧版本没有 .env，编辑模板时必须填写原数据库的 POSTGRES_DB、POSTGRES_USER、POSTGRES_PASSWORD 和 DATABASE_URL；不要直接使用模板中的占位符。SECRET_KEY 必须至少 32 位，旧密钥不足 32 位时必须生成新值；这会使旧登录会话失效，但不会删除数据库数据。ADMIN_PASSWORD 只在数据库没有管理员时用于创建初始管理员。

后端启动时会自动执行增量 alembic upgrade head。docker load 只导入镜像，docker compose up -d --no-build 会复用原数据库容器和 pgdata 卷。不要执行 docker compose down -v、docker volume rm、docker system prune --volumes，也不要使用开发机的 .env 或执行 restore.ps1 覆盖已有数据库。升级失败时先查看日志并保留备份，由管理员决定是否恢复。

全新部署才可以从 .env.example 创建 .env。scripts/export-images.ps1 只会将 .env.example 放入迁移包，不会复制真实 .env 或数据库内容。

### 6.3 服务说明
| 服务 | 镜像 | 端口映射 | 说明 |
|------|------|---------|------|
| db | postgres:16-alpine | — | PostgreSQL 数据库，凭据由 `.env` 提供，数据持久化到 `pgdata` 卷 |
| backend | 本地构建 | `${BACKEND_PORT:-8000}:8000` | FastAPI + Uvicorn，自动 Alembic 迁移 + 种子管理员；宿主机端口冲突时可设置 `BACKEND_PORT` |
| frontend | 本地构建 | 4074:80 | Nginx 托管前端静态文件 + 反向代理 `/api/` |

### 6.4 手动部署
- **前端**：`cd frontend && pnpm install && pnpm run build`，将 `dist/` 部署到 Nginx
- **后端**：`cd backend && uv sync && uv run uvicorn app.main:app --host 0.0.0.0 --port 8000`
- **数据库**：`docker compose up -d db` 或本地安装 PostgreSQL

### 6.5 备份与恢复

Ubuntu/Docker 使用 bash scripts/backup.sh 和 bash scripts/restore.sh，Shell 文件固定为 LF 换行。旧迁移包如果出现 $'\r': command not found，可临时执行 sed -i 's/\r$//' scripts/backup.sh scripts/restore.sh；最新迁移包已通过 .gitattributes 避免该问题。

提供 PowerShell (`.ps1`) 和 Shell (`.sh`) 两份脚本，支持 Docker 和本地 PostgreSQL 两种模式。

#### 备份
```bash
# Docker 模式（默认）
.\scripts\backup.ps1                         # 保存到 backup_<时间戳>.sql
.\scripts\backup.ps1 -OutputPath "backup.sql" # 自定义文件名

# 本地 PostgreSQL
.\scripts\backup.ps1 -Local                   # 连接 localhost:5432
.\scripts\backup.ps1 -Local -DbHost 192.168.1.5 -Port 5432 -User myuser

# Linux/Mac
./scripts/backup.sh
./scripts/backup.sh --local
```

备份文件包含 `--clean`（DROP TABLE IF EXISTS），恢复时可覆盖已有数据。

#### 恢复
```bash
# Docker 模式（默认）
.\scripts\restore.ps1 -InputPath "backup_20260525_120000.sql"

# 本地 PostgreSQL
.\scripts\restore.ps1 -InputPath "backup.sql" -Local

# Linux/Mac
./scripts/restore.sh -i backup_20260525_120000.sql
./scripts/restore.sh -i backup.sql --local
```

> **⚠️ 风险提示**：恢复操作会覆盖数据库中所有现有数据。执行前有 5 秒倒计时，可按 Ctrl+C 取消。不要在生产环境或多人同时使用期间执行恢复。
>
> **本地 PostgreSQL 密码**：脚本不内嵌密码，请通过 `~/.pgpass` 文件或 `PGPASSWORD` 环境变量提供认证。

---

## 7. 质量门禁

| 等级 | 触发条件 | 检查命令 |
|------|---------|---------|
| L1 | 界面小改/纯展示 | `pnpm run type-check`（前端） |
| L2 | 业务流程/练习提交/组卷 | L1 通过 + `python -m compileall app`（后端） |
| L3 | 跨模块/全局修改 | L2 通过 + 补充验收映射 |

---

## 8. 本地调试

### 8.1 后端
```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```
- Swagger UI：`http://127.0.0.1:8000/docs`
- 数据库表通过 Alembic 迁移自动创建，管理员自动种子，无需手动 init-db

### 8.2 前端
```bash
cd frontend
pnpm install
pnpm run dev
```
- Vite HMR 开发服务器 `http://127.0.0.1:5173`
- `vite.config.ts` 中 proxy `/api/` → 后端 8000 端口

### 8.3 Docker 调试
```bash
docker compose logs -f
docker compose exec backend sh
docker compose exec frontend sh
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

宿主机后端端口默认映射为 8000；若该端口被其他程序或 Windows 保留，可仅调整宿主机端口，容器内端口和前端反代地址保持不变：

```powershell
$env:BACKEND_PORT = "18000"
docker compose up -d --build
```

### 8.4 联调对照表
| 场景 | 后端命令 | 前端命令 | 访问地址 |
|------|---------|---------|---------|
| 前后端分离调试 | `uv run uvicorn --reload --port 8000` | `pnpm run dev` | `http://127.0.0.1:5173` |
| 后端独立测试 | `uv run uvicorn --port 8000` | — | `http://127.0.0.1:8000/docs` |
| Docker 全栈 | `docker compose up -d --build` | — | `http://localhost:4074` |

### 8.5 后端 Smoke Test
后端或 Docker 服务启动后，可运行标准库 smoke 脚本验证核心 API 链路：

```bash
python scripts/smoke-api.py
# 或指定地址
python scripts/smoke-api.py --base-url http://127.0.0.1:8000/api/v1
```

脚本覆盖登录、密码重置申请通知、管理员建题库、题库顺序/默认题库设置、建题、建卷、普通用户开始考试/提交、会话快照、服务端截止时间契约、重复提交、多选顺序无关判分、服务端练习重判与事件幂等、错题、排行榜、未登录 401、跨用户看板 403、重复题型拒绝、历史答题详情、CSV 正确率导出、易错题库复制及题库筛选下活跃用户口径。`scripts/test_historical_snapshots.py` 额外验证仅删除试卷时用户个人看板和学情分析仍保留考试次数/成绩，并继续验证删除用户、试卷、题目和题库后历史成绩、题目分析和排行榜仍可读取。管理员账号为 `admin`，密码通过 `ADMIN_PASSWORD` 环境变量传入；若管理员密码已轮换，可通过 `ADMIN_TOKEN` 传入现有 JWT 仅验证业务链路。脚本会创建带时间戳的测试数据。

---

最后更新：2026-09-10
