# 局域网考试练习系统需求文档

> **2026-12-16 更新**：真实环境测试通过，主线已放行（迁移 head `047`）。最新状态以 [docs/DEVELOPMENT.md](../DEVELOPMENT.md) 顶部「当前状态」为准。
>
> **历史状态（2026-09-16，唯一入口）**：最新判定以 [`Review11AuditReport.md`](./Review11AuditReport.md) 为准——系统仍**不可发布**，继续保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`、线上起点 Alembic `014`、目标 `030 (head)`，AI 接入冻结。Q45～Q48 已代码侧关闭（R11-S0～S2：生产 runner 彻底禁 build、版本化 manifest Schema 与 backend+frontend 双身份、探针前全流量隔离、PowerShell 动态故障注入）；必须先完成 R11-S3 外部验收（最终不可变包在线上 014 备份副本演练、Chromium/Edge/Chrome、混合容量、灰度/回滚与具名签字）。下文历史记录冲突时，以本块和 Review11 为准。2026-09-21 补记：① 已修复发布链 bash 动态车道在 POSIX 下的假阳性（仅测试夹具改动，生产逻辑零改动）；② 已补齐 POSIX 出包与包级演练车道（`scripts/export-images.sh`、`scripts/verify_release_package.sh`），关闭 `R11S3AcceptancePlan.md` §2 的工程缺口 1，WSL 侧可独立生成并验证不可变包，与 Windows 侧共用同一 Schema v1 校验器。两项均见 §8 变更记录与 `FutureImprovements.md` 的 Q48 附注。**S3-0（候选冻结与包生成）已于 2026-09-21 在 WSL 侧完成**：在提交 `f21e2bd` 上导出 Schema v1 不可变包（`production_candidate=true`、4 个 artifact 全通过）并通过包级演练，完整记录见 `R11S3AcceptancePlan.md` §7。**发布判定维持不可发布**，R11-S3 其余五项外部验收仍是唯一剩余阻断。2026-09-22 补记 ③：**S3-4 首跑未通过，判定未完成**——失败分支与"探针期 LAN 不可达"证据已取到（外部观察点连续 65 秒双端口不可达），但"探针通过 → 开放 LAN"的成功分支被发布车道两个可复现缺陷阻断：`release.sh` 的报告目录裸相对名会让 Compose 报 `invalid compose project`（WSL/Linux 侧 `--phase service`/`--phase database` 均无法启动 release-check），以及 runner 在 backend 就绪前就执行探针的竞态。2026-09-22 补记 ④：上述两个缺陷**已修复**（建档为需求池 Q49、Q50，修复内容与刻意保持的边界见 `R11S3AcceptancePlan.md` §8.5）——`release.sh` 的报告目录归一化为绝对路径；`release_check.py` 的 `api_reachable` 加入**有界就绪等待**（默认 60s、`0` 可关、负数拒绝），**判据未放宽**（可达的 API 仍必须回 401，等待期间不开放任何入口）。WSL 门禁升至 pytest 244 passed / 23 skipped / 97 subtests、unittest 263 项 OK（21 skipped），`ruff check app tests ../scripts` 与 `compileall app` 全绿。⚠️ `release_check.py` 被 `backend/Dockerfile` 烧进 backend 镜像，修复 2 **必须重新出包**才在 release-check 容器内生效，故 `f21e2bd` 的包不再代表 S3-1 起的最终候选，须按 §8.5 重新导出；S3-4 成功分支已在重出的包上复跑取证。**发布判定维持不可发布**，R11-S3 其余五项外部验收仍是唯一剩余阻断。2026-09-22 补记 ⑤：**S3-4（灰度与回滚，AC-R11-09-g）判定通过** —— 在 `4b49a99` 上重出包（包级演练 `PASSED in 10s`）后执行 `bash scripts/release.sh --phase service`，runner 退出码 **0**、探针 `passed=true`、并把 LAN 入口重新打开；探针 `api_reachable` 报 **`attempts: 3`**，即 Q50 修复在生产路径生效的直接证据。至此 S3-4 的**两个分支**（正常切流见 §9、失败注入见 §8.1）均已有实测证据；仍为零起点的是 **S3-1（线上 014 副本升级/恢复）、S3-2（Chromium/安装版浏览器）、S3-3（混合容量）、S3-5（具名签字）**。2026-09-22 补记 ⑥：S3-0/S3-4 的采集证据已归档到仓库外持久目录 `~/acceptance-archive/exam-system/2026-09-22-S3-0-S3-4/`（索引见 `R11S3AcceptancePlan.md` §8.4/§9.5；仓库内文档仍为权威口径）。同日决策：**AI 基础建设改在独立分支 `feature/ai-foundation` 施工**，`main`（发布线）的冻结项与 Alembic head `030` 保持不变——本块的"AI 接入冻结"只对发布线有效，授权记录与边界见 `AiMcpIntegration.md` §1.1。

## 1. 系统概述
本系统为局域网内考试练习平台，前端网页访问，后端 FastAPI 提供 API，数据库使用 PostgreSQL。  
前端使用 Vue 3 + Element Plus，包管理使用 `pnpm`，后端使用 `uv`。  
系统目标：
- 多用户支持（几十人局域网内同时使用）
- 支持多种题型、组卷、练习模式
- 交卷后在线查阅答题详情（正确/错误标记、答案对比）
- 提供个人看板、错题本及排行榜功能
- 高可用、轻量级、易部署（Docker Compose）

### 2.7 自由练习模式
- 用户可选择题型（单选/多选/判断/填空/简答多选）和题目数量
- 支持顺序练习（按题目ID排序）和乱序练习（随机打乱）
- 逐题模式：每次显示一题，作答后立即显示正确/错误反馈和正确答案
- 进度显示：当前题号/总数、正确计数、正确率进度条
- 练习完成后展示总结（正确数、错误数、正确率），可继续练习或返回首页

---

### 2026-09-14 G1-G5 变更记录

- 交卷接口现在要求 `expected_revision` 为非负整数；缺失字段在请求校验阶段返回 422，旧版本返回 409 `DRAFT_CONFLICT`，不会覆盖服务端草稿或生成成绩记录。
- 到期结算 worker 改为逐条锁定、逐条事务提交，失败会隔离并在下一轮重试，同时输出领取/成功/隔离/失败及延迟指标。
- 统计排行榜、管理员看板和个人看板在 facts 读取开关开启时改用 `answer_facts` SQL 聚合；旧 JSON 聚合仅作为回滚路径。
- 练习会话创建增加用户级 advisory lock；单题作答题库查询改为按实际 bank_id 的列投影。
- Alembic 024 在唯一索引前增加重复 `session_id` 只读预检，重复时中止迁移并提示人工处理。

验收：后端 compileall、57 项 unittest、Docker backend build、API smoke、统计入口 200 和 Alembic 027 head 已通过；G6 工具链、三浏览器时间及生产容量验收待完成。
### 2.1 用户系统
- 用户注册 / 登录 / 登出（登录注册同页面切换）
- 权限管理：
  - 普通用户：练习、组卷、查看个人看板、错题本、排行榜
  - 管理员：题库管理（CRUD + 导入）、用户管理（查看用户、创建管理员、修改角色、删除用户）
- 用户信息包括：用户名、密码（bcrypt 加密存储）、注册时间、练习历史、排行榜成绩
- JWT 认证，前端自动附带 access token；access token 失效时自动使用 refresh token 续期，交卷失败会暂存答案并支持重新登录恢复

---

### 2.2 题库管理
- **题库（Question Bank）**：题目以题库为组织单位，支持创建多个独立题库
- 管理员可自定义题库显示顺序，并设置一个默认题库；题库选择页面按该默认值初始化，筛选器仍可清空为全部题库
- 管理流程：后台管理 → 看到题库列表 → 选择题库 → 管理该库下的题目
- 支持导入 CSV / Excel / TXT 格式题目到指定题库
  - 导入时支持 `exam_name` 参数，自动创建组卷并关联所有导入题目
  - 导入时支持 `bank_id` 参数，指定目标题库
  - CSV/Excel 导入时自动预览文件头并弹出列映射对话框，用户可将自定义列名映射到系统字段
  - TXT 格式采用 `key: value` 或 `key=value` 行格式，空行分隔题目
  - 支持 `column_mapping` 参数，传入 JSON 字典映射源列名到目标字段
  - 前端提供格式参考折叠面板 + 下载样例文件（CSV/TXT）
- 学情分析：登录用户可查看难题（低正确率）、高频错题（多错误次数）、整体统计，可筛选题库；管理员可生成易错题题库
- 自由练习错题记录：练习完成后自动将答错题写入错题本（与组卷考试共用错题计数）
- 支持题型：
  - 单选（single）、多选（multiple）、判断（judge）、填空（fill）、简答（essay）
- 题目属性：
  - 标签/知识点（tags）
  - 选择题 A~F 六选项（option_a ~ option_f）
  - 题目不存在独立分值，分值由组卷时 section 的 score_per_question 决定
- 功能：
  - 新建/编辑/删除题库
  - 查询题目（按题库、题型、标签、分页）
  - 编辑、删除、批量管理题目

---

### 2.3 组卷与练习
- **题库与试卷分离**：
  - 题库（question_banks）：题目组织单位，支持多个独立题库
  - 题目（questions）：归属于某个题库
  - 试卷（exams）：定义组成规则，归属于某个题库，答题时从该题库中按规则抽取题目
- **试卷创建**（用户 / 管理员均可）：
  - 通过「创建试卷」对话框选择题库并配置试卷组成
  - 为每种题型（单选/多选/判断/填空/简答）设置抽取题数和每题分值
  - 系统自动校验总分 = 100 分
  - 支持自动组卷：只勾选题型并设置每题分值，系统根据题库库存自动计算各题型题数，确保总分恰好为 100 分；无法凑成 100 分或题库库存不足时拒绝创建并提示调整配置
  - 管理员仍可通过 CSV 导入创建（旧方式保持兼容）
- **答题时自动组卷**：
  - 进入答题页时，后端根据试卷 sections 从题库中按题型随机抽取题目
  - 每次练习可能获得不同的题目组合（从题库中随机）
- **练习页面**（ExamDetail.vue）：
  - **顶部栏**：组卷名称 + 倒计时器（交卷前）/ 得分（交卷后）+ 已答进度
  - **左侧面板**：按题型分组导航网格（每组显示题型名称及题号范围）
    - 交卷前：灰=未答、绿=已答、蓝=当前
    - 交卷后：绿=正确、红=错误
  - **右侧面板**：单题展示 + A-F 选项（单选/多选用 radio/checkbox，判断用二选一，填空/简答用 textarea）
    - 交卷后选项禁用，绿色高亮正确答案，红色高亮错误选择
  - **底部提交栏**：提交按钮（交卷前）/ 返回列表（交卷后）
- **自动交卷**：倒计时归零自动提交
- **提交响应**：后端返回 `AttemptResult`，包含总分、每题正确/错误标记、用户答案 vs 正确答案
- **交卷后回顾**：
  - 选项禁用，绿色高亮正确答案、红色高亮用户错误选择
  - 填空/简答题显示用户答案和正确答案对比
  - 导航网格显示正确/错误颜色标记
- **成绩计算**：每题取 section 设置的 `score_per_question` 作为该题分值
- **错题记录**：提交时自动将错误题目写入错题本（wrongs 表）

---

### 2.4 错题本
- 自动收集用户练习错误题（每道题首次错误时插入，重复错误增加计数）
- 可按题型、标签筛选
- 提供重练功能（返回所有错题供再次练习）
- 支持删除错题记录

---

### 2.5 个人看板
- 按题库切换显示统计：
  - 练习题数（全部题库汇总）
  - 每个题库：考试次数、正确率、平均分、最高分、错题数量
  - 各题型正确率（进度条 + 正确/总数）
  - 最近 20 次得分历史（带颜色标签：绿=高分、黄=及格、红=低分）
- 顶部 tab 切换不同题库的统计数据
- 支持导出报告（JSON / CSV，可选）

---

### 2.6 排行榜
- **全局排行榜**：展示所有用户的累计总分排名（聚合所有 attempt），可筛选题库
- **组卷排行榜**：每套组卷独立排名，展示完成该组卷的用户得分与排名
- **排名规则**：按得分从高到低排序，得分相同按完成时间先后
- **题库筛选**：总分榜、平均分榜、正确率榜支持按题库筛选；贡献榜、练习题数榜始终为全局统计
- **交互方式**：
  - 用户完成组卷提交后，自动参与该组卷排行榜
  - 排行榜页面可查看全局排名或按组卷筛选
  - 排名结果异步更新（POST /submit 时写入，查询时聚合）

---

## 3. 系统非功能需求
- **性能**：
  - 支持几十人同时在线练习，前端不卡顿
  - 题库查询、练习提交响应时间 < 500ms
- **安全**：
  - 用户密码 bcrypt 加密存储
  - API 使用 JWT token 验证
  - 局域网内访问
- **可维护性**：
  - 前后端分离，REST API 规范化
  - 模块化组件设计
- **可部署性**：
  - Docker Compose 一键部署（PostgreSQL + FastAPI + Nginx）
  - Nginx 前端反向代理 `/api/` 到后端
  - 前端端口 4074

---

## 4. 数据存储设计

### 4.1 users（用户）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 用户唯一ID |
| username | varchar(50) UNIQUE | 用户名 |
| password_hash | varchar | bcrypt 密码哈希 |
| role | varchar(20) | `admin` / `user` |
| create_time | timestamp | 注册时间 |

### 4.7 question_banks（题库）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 题库ID |
| name | varchar(100) | 题库名称 |
| description | varchar(500) | 描述 |
| sort_order | int | 管理员定义的显示顺序，数值越小越靠前 |
| is_default | boolean | 是否为管理员设置的默认题库，同一时间最多一个 |
| create_time | timestamp | 创建时间 |

### 4.2 questions（题目）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 题目ID |
| type | varchar(20) | `single`/`multiple`/`judge`/`fill`/`essay` |
| content | text | 题干 |
| options | json | A-F 选项数组 |
| answer | text | 正确答案 |
| tags | json | 标签/知识点数组 |
| bank_id | int FK | 所属题库ID |
| explanation | text | 答案解析（支持 Markdown） |

### 4.3 exams（组卷）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 组卷ID |
| name | varchar(100) | 组卷名称 |
| question_ids | json | 旧版固定题目ID数组 |
| question_score_map | json nullable | 旧版固定题目试卷的分值配置；新试卷使用 `exam_sections` |
| duration_minutes | int | 考试时长（分钟），默认30 |
| bank_id | int FK | 所属题库ID |
| shuffle_options | boolean | 是否打乱单选、多选选项顺序 |
| auto_compose | boolean | 是否自动组卷；创建时根据题库库存和单题分值计算题数 |
| create_time | timestamp | 创建时间 |

### 4.4 exam_sessions（考试会话）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 会话ID |
| user_id | int FK | 参加用户 |
| exam_id | int FK | 组卷ID |
| question_ids | json | 本次考试固定的题目ID数组 |
| question_snapshot | json | 题干、选项、答案、解析和分值快照 |
| started_at | timestamp | 服务端开始时间 |
| expires_at | timestamp | 服务端截止时间 |
| submitted_at | timestamp nullable | 提交时间；未提交时为空 |

### 4.5 exam_sections（试卷组成规则）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 记录ID |
| exam_id | int FK | 组卷ID |
| question_type | varchar(20) | 题型 |
| question_count | int | 抽取题数 |
| score_per_question | int | 每题分值 |

### 4.6 attempts（答题记录）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 记录ID |
| user_id | int nullable FK→users | 当前用户引用；用户删除后置空，历史身份取快照 |
| exam_id | int nullable FK→exams | 当前试卷引用；试卷删除后置空，历史名称取快照 |
| user_id_snapshot | int nullable | 提交时用户ID |
| username_snapshot | varchar(50) nullable | 提交时用户名 |
| exam_name_snapshot | varchar(100) nullable | 提交时试卷名称 |
| answers | json | `{question_id: user_answer}` |
| score | int | 得分 |
| total_score | int nullable | 本次试卷总分快照（旧记录可为空） |
| question_ids | json nullable | 本次答题题目ID数组 |
| question_snapshot | json nullable | 本次答题的题目、题库名称、答案、用户答案、判定、解析和分值快照 |
| session_id | int FK nullable | 关联考试会话 |
| timestamp | timestamp | 提交时间 |

### 4.7 wrongs（错题本）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 记录ID |
| user_id | int FK | 用户ID |
| question_id | int FK | 题目ID |
| last_attempt | timestamp | 最近错误时间 |
| wrong_count | int | 错误次数 |
| streak | int | 连续答对次数 |
| mastered | boolean | 是否已达到掌握阈值 |

`wrongs` 对 `(user_id, question_id)` 建立唯一约束，答错采用并发安全 upsert。

### 4.8 practice_attempts（自由练习记录）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 练习记录ID |
| user_id | int nullable FK→users | 当前用户引用；用户删除后置空 |
| bank_id | int nullable FK→question_banks | 当前题库引用；题库删除后置空 |
| user_id_snapshot / username_snapshot | int / varchar(50) nullable | 提交时用户身份 |
| bank_id_snapshot / bank_name_snapshot | int / varchar(100) nullable | 提交时题库身份 |
| answers | json | `{question_id: user_answer}` |
| question_snapshot | json nullable | 每道题的题干、题型、答案、题库、用户答案和判定快照 |
| correct_count / total_count | int | 服务端重判后的正确数/题目数 |
| event_id | varchar(128) nullable | 客户端事件幂等号 |
| timestamp | timestamp | 记录时间 |

考试成绩、自由练习题数、题目正确率、题库使用量和排行榜均以提交快照为历史事实。删除用户、题目、试卷或题库只解除当前外键引用，不删除历史统计来源。

---

## 5. API 概览

所有 API 统一前缀 `/api/v1`。

### 5.1 用户
| 方法 | 路径 | 描述 | 认证 |
|------|------|------|------|
| POST | /api/v1/users/register | 注册 | 无 |
| POST | /api/v1/users/login | 登录（返回 JWT） | 无 |
| POST | /api/v1/users/refresh | 使用 refresh token 换取新的 access/refresh token | 无 |
| GET | /api/v1/users/me | 当前用户信息 | 是 |
| GET | /api/v1/users | 用户列表 | 管理员 |
| POST | /api/v1/users/create | 管理员创建用户（可指定角色） | 管理员 |
| PUT | /api/v1/users/{id}/role | 修改用户角色 | 管理员 |
| DELETE | /api/v1/users/{id} | 删除用户 | 管理员 |
| GET | /api/v1/users/{id}/dashboard | 个人看板数据（按题库划分） | 是 |

### 5.2 题目
| 方法 | 路径 | 描述 | 认证 |
|------|------|------|------|
| GET | /api/v1/questions | 查询题目 | 是 |
| GET | /api/v1/questions/practice | 自由练习（按题型/顺序/数量） | 是 |
| POST | /api/v1/questions | 创建题目 | 管理员 |
| GET | /api/v1/questions/{id} | 获取题目 | 是 |
| PUT | /api/v1/questions/{id} | 编辑题目 | 管理员 |
| DELETE | /api/v1/questions/{id} | 删除题目 | 管理员 |
| POST | /api/v1/questions/import | CSV / Excel / TXT 导入 | 管理员 |
| POST | /api/v1/questions/deduplicate | 查找并删除同题库内重复题目（相同题干） | 管理员 |

### 5.3 题库
| 方法 | 路径 | 描述 | 认证 |
|------|------|------|------|
| GET | /api/v1/banks | 题库列表 | 是 |
| POST | /api/v1/banks | 创建题库 | 管理员 |
| GET | /api/v1/banks/{id} | 获取题库 | 是 |
| PUT | /api/v1/banks/{id} | 编辑题库 | 管理员 |
| DELETE | /api/v1/banks/{id} | 删除题库 | 管理员 |
| PUT | /api/v1/banks/settings | 保存题库顺序和默认题库（`bank_order` 必须包含全部题库） | 管理员 |

### 5.4 组卷
| 方法 | 路径 | 描述 | 认证 |
|------|------|------|------|
| GET | /api/v1/exams | 组卷列表 | 是 |
| POST | /api/v1/exams | 创建组卷（手动 sections 含题数；自动组卷传 `auto_compose=true` 且只配置题型/分值；总分=100） | 是 |
| GET | /api/v1/exams/{id} | 获取组卷 | 是 |
| GET | /api/v1/exams/{id}/questions | 兼容接口：从题库按题型随机抽题（答案和解析脱敏） | 是 |
| POST | /api/v1/exams/{id}/start | 创建考试会话并返回脱敏题目快照、session_id、截止时间 | 是 |
| POST | /api/v1/exams/{id}/submit | 携带 session_id 和完整 question_ids 提交，服务端按快照判分 | 是 |
| GET | /api/v1/exams/{id}/results | 提交记录 | 是 |

### 5.5 错题本
| 方法 | 路径 | 描述 | 认证 |
|------|------|------|------|
| GET | /api/v1/users/{id}/wrongs | 获取错题 | 是 |
| POST | /api/v1/users/{id}/wrongs/retry | 重练 | 是 |
| DELETE | /api/v1/users/{id}/wrongs/{qid} | 删除错题 | 是 |

### 5.6 排行榜
| 方法 | 路径 | 描述 | 认证 |
|------|------|------|------|
| GET | /api/v1/pk/rankings | 排行榜（可选 bank_id 筛选题库） | 是 |
| GET | /api/v1/exams/{id}/rankings | 组卷排行榜 | 是 |

### 5.7 需求与 BUG 反馈
| 方法 | 路径 | 描述 | 认证 |
|------|------|------|------|
| POST | /api/v1/feedback | 提交功能需求或 BUG | 是 |
| GET | /api/v1/feedback | 查看全部反馈，支持类型/状态筛选 | 是 |
| GET | /api/v1/feedback/{id} | 查看详情和公开留言 | 是 |
| POST | /api/v1/feedback/{id}/comments | 追加公开留言 | 是 |
| GET | /api/v1/feedback/pending-count | 待处理反馈数量 | 管理员 |
| PATCH | /api/v1/feedback/{id} | 更新反馈状态和管理员处理说明 | 管理员 |

### 5.8 提交响应格式（AttemptResult）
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

---

## 6. 前端页面说明

### 6.1 页面路由
| 路径 | 页面 | 权限 | 说明 |
|------|------|------|------|
| `/login` | 登录/注册 | 公开 | 单页面登录/注册切换 |
| `/` | 首页 | 用户 | 功能入口导航 |
| `/exams` | 组卷列表 | 用户 | 所有可用组卷 + 手动/自动组卷创建按钮；管理员和试卷创建者可编辑组卷配置 |
| `/exams/:id` | 答题页 | 用户 | 答题 + 交卷后结果回顾 |
| `/exams/:id/rankings` | 组卷排行榜 | 用户 | 指定组卷的排名 |
| `/practice` | 自由练习配置 | 用户 | 选择题型和顺序 |
| `/practice/session` | 自由练习答题 | 用户 | 逐题作答即时反馈 |
| `/dashboard` | 个人看板 | 用户 | 练习统计 |
| `/wrongs` | 错题本 | 用户 | 错题管理 |
| `/rankings` | 全局排行榜 | 用户 | 全局排名 |
| `/changelog` | 更新日志 | 用户 | 查看系统版本更新记录，适配白天/黑夜/护眼主题 |
| `/feedback` | 需求与 BUG 反馈 | 用户 | 浏览全部提报、提交反馈、查看详情和留言 |
| `/admin` | 题库列表 | 管理员 | 查看/新建/编辑/删除题库 |
| `/admin/users` | 用户管理 | 管理员 | 查看用户/创建用户/修改角色/删除用户 |
| `/admin/banks/:bankId/questions` | 题目管理 | 管理员 | 指定题库的 CRUD + 导入 |
| `/admin/feedback` | 反馈处理 | 管理员 | 查看全部提报、留言并更新处理状态和管理员回复 |

### 6.2 答题页（ExamDetail.vue）交卷前后对比
| 区域 | 交卷前 | 交卷后 |
|------|--------|--------|
| 顶部栏 | 组卷名称 + 倒计时 + 已答进度 | 组卷名称 + 得分 + 已答进度 |
| 导航网格 | 灰=未答、绿=已答、蓝=当前 | 绿=正确、红=错误 |
| 选项 | 可点选/输入 | 禁用，绿色=正确答案，红色=错误选择 |
| 填空/简答 | textarea 可输入 | 显示用户答案 vs 正确答案 |
| 底部 | 提交按钮（确认弹窗） | 返回组卷列表按钮 |

---

## 7. 验收标准

### 7.1 用户系统
| 验收项 | 验证方法 |
|--------|---------|
| AC1: 注册新用户 | POST /users/register，201 返回用户信息 |
| AC2: 注册重复用户名 | POST /users/register 相同用户名，409 返回错误 |
| AC3: 登录成功返回 JWT | POST /users/login 正确密码，200 返回 access_token |
| AC4: 登录失败返回错误 | POST /users/login 错误密码，401 返回错误 |
| AC5: 未认证无法访问受保护路由 | 不带 token 访问 /api/v1/users/me，401 返回 |
| AC5b: access token 自动续期 | access token 失效但 refresh token 有效时，原请求自动重试且不退出登录 |

### 7.2 题库管理
| 验收项 | 验证方法 |
|--------|---------|
| AC6: 管理员创建题目 | POST /questions，201 返回题目信息 |
| AC7: 管理员编辑题目 | PUT /questions/{id}，200 返回更新后题目 |
| AC8: 管理员删除题目 | DELETE /questions/{id}，204 无内容 |
| AC9: 非管理员无法操作题库 | 普通用户 POST /questions，403 返回 |
| AC10: CSV/Excel 导入成功 | POST /questions/import 上传 sample-questions.csv，201 返回导入题目列表 |
| AC10b: TXT 导入成功 | 上传 sample-questions.txt（key=value 或 key: value 格式，空行分隔题目），201 返回导入题目列表 |
| AC11: 导入时自动创建组卷 | 带 exam_name 参数导入，返回 exam_id，GET /exams/{exam_id} 可查 |
| AC12: 按题型筛选 | GET /questions?type=single，仅返回单选题 |

### 7.3 组卷与练习
| 验收项 | 验证方法 |
|--------|---------|
| AC13: 查看组卷列表 | GET /exams，返回所有组卷 |
| AC14: 创建考试会话 | POST /exams/{id}/start，返回 session_id、服务端 expires_at 和隐藏答案/解析的固定题目快照 |
| AC15: 提交答案 | POST /exams/{id}/submit 携带对应 session_id 和完整 question_ids，返回 AttemptResult；越权、重复提交、超时会被拒绝 |
| AC16: 提交后每题正误正确标记 | AttemptResult.details 中 correct 字段与用户实际答题一致 |
| AC17: 分数计算正确 | score 等于答对题的快照分值之和，total 等于会话快照总分；多选题按选项集合判定，提交顺序不影响结果 |
| AC18: 交卷后选项禁用 | submit 后所有 input/radio/checkbox 为 disabled |
| AC19: 正确选项绿色高亮 | 提交后正确选项有 correct-option class |
| AC20: 错误选项红色高亮 | 提交后错误选择有 wrong-option class |
| AC21: 导航网格正确显示结果 | 提交后导航正确题绿色、错误题红色 |
| AC22: 倒计时归零自动交卷 | 等待计时器归零或手动测试 interval 逻辑 |

### 7.4 错题本
| 验收项 | 验证方法 |
|--------|---------|
| AC23: 答错题自动写入错题本 | 提交有错题后 GET /users/{id}/wrongs 包含该题 |
| AC24: 同一题重复错误增加计数 | 再次答错同一题，wrong_count 递增 |
| AC25: 删除错题 | DELETE /users/{id}/wrongs/{qid}，204 删除成功 |

### 7.5 排行榜
| 验收项 | 验证方法 |
|--------|---------|
| AC26: 提交后自动进入组卷排行榜 | POST submit 后 GET /exams/{id}/rankings 包含该用户 |
| AC27: 组卷排行按得分降序 | 验证 ranking 数组 score 非递增 |
| AC28: 全局排行榜聚合所有 attempt 得分 | GET /pk/rankings 返回 total_score 汇总 |
| AC29: 知识补充审批反馈 | 管理员采纳/驳回后，提交用户可查看状态、审批意见和站内通知 |
| AC30: 系统公告 | 管理员发布公告后，登录用户在通知中心看到公告并可标记已读 |
| AC31: 错题查看与知识补充 | 错题本和学情分析列表可打开题目详情，查看答案/解析/错题记录并提交知识补充；管理员可看到待处理数量 |
| AC32: 密码重置申请通知管理员 | 用户提交忘记密码申请后，所有管理员在站内通知中心看到待处理申请；重复待处理申请返回 409 |
| AC33: 题库顺序与默认题库 | 管理员保存自定义题库顺序和默认题库后，`GET /banks` 按该顺序返回且仅一个 `is_default=true`；练习、背题、组卷和统计页面以该题库为初始选择 |
| AC35: 更新日志 | 登录用户打开 `/changelog` 可查看结构化版本更新记录，白天/黑夜/护眼主题下文字、卡片和标签均清晰可读 |
| AC36: 公共反馈墙 | 登录用户可查看全部 BUG/功能需求提报、详情和留言；提交新反馈后管理员收到站内通知 |
| AC37: 反馈处理闭环 | 管理员可更新反馈状态和处理说明，处理说明进入留言记录并通知提报用户 |
| AC38: 时间统一 | 数据库会话、后端日志、API 时间字段和前端所有操作记录统一按北京时间（`Asia/Shanghai`）处理/展示；公告失效时间按北京时间录入 |
| AC39: 组卷配置编辑权限与校验 | 管理员可编辑任意试卷，试卷创建者可编辑自己的试卷；后端完整校验题型唯一、题库库存、自动组卷和总分=100，固定题目导入卷拒绝改组卷配置；更新后新会话使用新配置，历史会话快照不变 |
| AC40: 首页架构图 | 登录用户在首页“关于系统”区域点击“查看系统架构”后可在弹框中查看架构图，也可新窗口打开；架构图静态资源随前端镜像发布，并随白天/黑夜/护眼主题保持可读 |
| AC41: 通知红点与一键已读 | 未读数量在顶部通知按钮内绝对定位显示，不挤占主题切换、菜单或用户名；通知面板提供“一键已读”，同时处理个人通知和当前有效公告，成功后立即清除红点 |
| AC42: 管理员日志查看与导出 | 管理员在系统健康页可查看限定条数的后端日志，默认自动滚动且可暂停；可下载限定条数的 `.log` 文件；普通用户访问日志接口返回 403；日志不记录题目答案、解析或请求密码 |

---

## 8. 当前进度与变更记录

### 2026-10-23 2de2705 整改独立复核

独立复核 `2de2705`，本地与远端 feature 一致。AI 真库全量 **909 passed / 23 skipped / 266 subtests**，发布链 **70 passed / 8 skipped / 54 subtests**；Ruff、compileall、type-check、bash 语法与唯一 head 044 通过。八类真实 Compose 配置分别执行 exporter/runner，共 16 个正向场景通过；实际渲染与 manifest 不同会在停机前拒绝。**Q142 配置解析与数据库身份绑定 P1 按本轮范围关闭。**

新增 **Q143 / P2**：`release.sh` 的渲染管道末尾 `|| true` 会吞掉非零退出码；故障注入“真实配置 JSON + 强制退出 17”时，exporter 正确拒绝，runner 却继续停机/数据库/开放前端命令序列并返回 0。未观测到真实 Compose 自然产生该组合，未实际切流；不提升为新 P1。建议先独立检查渲染退出码，再解析 JSON，并补拒绝用例。

可继续独立预发布、准备候选；**真实数据上线测试与生产切流仍未放行，也未批准主线合并**。先补 Q143，再冻结/重出 v2 真包并完成无预装目标环境的 vector/迁移/用户保留与恢复，以及当前候选浏览器、容量、Q132 监控、灰度和签字。PowerShell 与真包未实跑；CI #51 全绿来自所有者。本轮未触碰生产或 Q131 旧库，未提交、推送、合并、部署。 Q142 原登记移至进度 §3.85；文件、命令/结果、AC 映射见 [报告](AiFoundationFixVerification2de2705_20261023.md)。仅文档更新。

### 2026-10-23 1948006 整改独立复核

独立复核 `1948006`，fetch 后本地/远端 feature 一致。AI 真库全量 **905 passed / 23 skipped / 266 subtests**，发布测试 **66 passed / 8 skipped / 54 subtests**，Ruff、compileall、type-check、bash 语法、唯一 head 044 通过。Q141 多选幂等和 9 个独立审批服务链场景通过（单选 3、多选 6），真实改答案无引用拒绝且零写入，按指定范围关闭。Q142 原四拒绝分支及普通 `.env` 出包路径通过。

**Q142 仍有 P1 配置解析缺口，暂不整体关闭**：POSIX 脚本只匹配 `^POSTGRES_IMAGE=`，合法 `.env` 的等号空白、前导空白、export 前缀会被忽略；真实仓库 Compose 取 custom 镜像，exporter/runner 却按缺省导出并对账通过。空进程变量也会与 Compose 覆盖语义不同。真实 Compose 渲染 + 隔离命令序列已复现；不是实际生产上线故障。

**可继续独立预发布测试，仍不放行合入主线作为真实数据上线测试候选。** 先从最终 Compose 渲染取 db.image 并保留身份拒绝保护，再冻结/重出 v2 真包，补目标机终验、真实副本升级恢复、核心浏览器、容量、Q132 监控、灰度与签字。PowerShell 与真实包未实跑；CI #50 全绿来自所有者，未独立读取全日志；未触碰生产或 Q131 旧库，未提交、推送、合并或部署。 Q141 原记录移入进度 §3.84；文件、命令/结果、AC 映射见 [报告](AiFoundationFixVerification1948006_20261023.md)。本轮仅文档更新。

### 2026-10-23 上线测试准入独立检核

独立复核 `f220685`（fetch 后本地/远端 feature 一致）。后端 AI 真库全量 **894 passed / 23 skipped / 266 subtests**，发布链 **62 passed / 8 skipped / 54 subtests**，Ruff、compileall、前端 type-check、bash 语法和唯一 head 044 检查通过。Q139 单选三审批路径均保留 A 且判对；Q140 Schema v2/三镜像导出加载指定路径已落实。

新增 **Q141/Q142（P1）**：多选 JSON 答案仍按字母键解析，审批重复规范化，真库普通/批量接受写错选项，编辑后接受可零引用将正确 A/B 改为 B/C；数据库镜像只绑定包，出包不解析 `.env`、两平台 runner 不核数据库引用/ID，实际 Compose 可运行另一镜像。

**暂不放行合入主线作为上线测试候选或真实数据切流；可继续独立预发布整改和验收。** 先修 Q141/Q142，再冻结候选、重出真实离线包并补副本升级/恢复、核心浏览器链、容量、监控、灰度和签字。CI #49 为所有者报告，未独立读取完整日志；PowerShell/真实包终验仍未完成。未触碰生产与 Q131 旧库，未提交、推送、合并或部署。 文件、命令/结果、AC 映射见 [报告](AiFoundationPreReleaseReview20261023.md)、台账 §3.82。本轮仅文档更新。

### 2026-10-22 Q140 离线包 pgvector 镜像（脚本/测试/文档侧）

修复 Q140：`verify_release_manifest.py` 升到 Schema v2，强制 `database_image` / `database_image_id` 与 `postgres-pgvector-16-alpine.tar`；`export-images.sh` / `.ps1` 按 `POSTGRES_IMAGE`（缺省 `epcs-postgres-pgvector:16-alpine-0.8.6`）导出数据库镜像并记录身份；`verify_release_package.sh` / `.ps1` 加载并核对三份镜像 tar；`release.sh` / `.ps1` 流程语义不变。同步更新 `backend/tests/test_release_runner.py` 的制品集合、v2 夹具与负向/动态用例。实测 `pytest -q tests/test_release_runner.py` **62 passed / 8 skipped / 54 subtests passed**（8 项为 Windows-only PowerShell 车道按设计跳过），`ruff check app tests ../scripts` 通过。**未重出真实包、未在 Windows 实跑 ps1、未部署**；终验仍需在无预装镜像的目标机上只靠包内制品验证 vector、迁移与用户保留。详见 [DEVELOPMENT.md](../DEVELOPMENT.md) 顶部 Q140 节。

### 2026-10-22 AI 主线准入整改独立复核

独立复核 `9651fe1` / `e180438`，fetch 后本地与远端 feature 均为 `e180438`。后端 AI 真库全量 **881 passed / 23 skipped / 255 subtests**，Ruff、compileall、前端 type-check 通过。Q135 的 Compose 接线及 Alpine/musl 镜像全关迁移通过（独立空库、030 + 1 夹具用户均到 044，vector 0.8.6）；Q136 上轮 list/字母与 dict 两个反例均修复（正式答案北京、学生判分 true、题目实际 GET 200）。**仍不放行合入 main 作为上线测试候选**：新 Q139（P1）规范化不幂等，选项正文为乱序字母时，无引用候选暂存/编辑答案 A，普通、编辑后、批量接受均写 C 并导致判错；新 Q140（P1）两平台出包仍固定导出原版 PostgreSQL，与新 Compose 依赖不一致，仅重出包仍会缺数据库镜像。Q137/Q138 常规工作流配置已整改；CI #48 全绿为所有者报告，本轮未独立读取远端完整日志。先修 Q139/Q140，再按最终不可变包补真实副本升级/恢复、核心浏览器链、容量、监控/告警与签字。Q132 仍未落地；旧包 `4b49a99` 不代表当前候选；未触碰生产或 Q131 旧库，未合并、提交、推送或部署。 完整命令/结果、AC 映射和文件见 [整改复核报告](AiFoundationMainlineFixReview20261022.md)、进度 §3.80。本轮仅文档变更。

### 2026-10-22 AI 分支主线合并与上线测试准入审查

复核候选 `feature/ai-foundation@4cc3f23`（与 origin 一致）。独立新 pgvector 库迁移到 044，后端全量 **876 passed / 23 skipped / 255 subtests**、主系统 PostgreSQL 集成 **15 tests OK**、前端 **129 passed** 与 type-check/build 通过、Chromium 既有 smoke **2 passed**。**暂不放行按现有生产 Compose 合入主线上线测试；可以继续独立预发布验证。** Q135（P1）：生产 Compose 仍为原版 Alpine PostgreSQL，AI 全关仍在迁移 032 缺 vector 失败；Q136（P1）：AI 正式写入未转换字母答案/dict 选项，独立复现正确答案判错与题目 GET 500；Q137/Q138（P2）：host CI 共享固定容器/端口，以及未显式启用 AI 真库车道。 原版 Alpine 全关升级反例与正式题目读取/判分反例均在本轮独立环境取证；Q131 旧库与生产未触碰。现有包/服务报告绑定 4b49a99，核心业务浏览器、真实副本恢复和签字需按新候选补证。建议先修底座与正式写入，再补 CI 和独立预发布验证后决定主线/切流。完整文件清单、命令、AC 映射与限度见 [主线合并与上线测试准入审查](AiFoundationMainlineReadinessReview20261022.md)，台账 §3.78。本轮仅文档变更。

### 2026-10-13 AI 分支上游与本地未提交工作合并

**环境范围确认（2026-10-13，所有者说明）**：上游隔离库用于实机测试 Agent 生成题目解析，相关 AI 改动尚未融入生产环境。本地 Q131 也仅记录隔离测试库迁移履历差异，不是生产故障，不阻断本次代码提交；后续测试前仍须处理该库履历或建立新隔离库。

当前功能分支已快进至 `origin/feature/ai-foundation@57ac2b3`，合入上游 10 个提交并恢复本地未提交改动。三处文档冲突已合并，双方功能与审计记录均保留；合并后的代码与文档纳入本次提交。迁移单链为 `042 → 043`（解析来源）`→ 044`（本地引用算法身份），本地合并前引用算法迁移编号 `043` 已改为 `044`。 上游练习/背题、审核页和解析来源修复保留；该分支仍按独立 AI 施工边界推进。Ruff/compileall/type-check 与单迁移 head 044 通过，功能回归未在本轮执行。旧隔离库迁移履历冲突登记为 Q131；上游 Q118～Q124 映射为 Q124～Q130，原审计问题编号保留。文件清单、验收映射与交接见 [上游合并记录](AiFoundationUpstreamMerge20261013.md)，台账 §3.74。

> 2026-09-13 OPT-06 已完成代码施工：自动组卷新增剪枝搜索与均衡分布筛选；新增 `POST /exams/compose-preview` 签名预览凭证，创建/编辑自动试卷校验用户、配置、有效期和实时库存，库存变化返回 409；前端组卷对话框支持预览、重新随机及分布明细。待浏览器端交互和边界 token 验收。

> 2026-09-14 F4/F5 代码施工完成：练习会话默认创建只取题目 ID/题型，作答使用服务端幂等键并将历史记录、错题和会话答案放在同一事务；选择题创建、编辑、导入预览和最终导入统一校验答案非空、唯一及 options 归属，审计脚本区分阻断问题与旧客户端 warning。F3 统计兼容接口也已纳入统一缓存/并发保护。F3 的 AC-FIX-11～14、F4 的 AC-FIX-15～19 及 F5 的导入边界验收已通过；F5 的 47 条旧客户端逗号选项 warning 仍需管理员决定处置。

> 2026-09-14 F3 运行验收补充：Docker Desktop 混合探针同时发起 30 个 `/pk/rankings` 请求和业务写入，统计与业务请求均返回 2xx。练习保存 P95 为 0.2821 秒（统计 P95 0.2399 秒），重复考试交卷 P95 为 0.2736 秒（统计 P95 0.2494 秒），均低于 500ms 门禁。压力脚本新增 `--business-body-file`，规避 PowerShell JSON 引号转义；探针会话已定向删除。并发超限 429/Retry-After 与写入失效可见性已补验，F3 AC-FIX-11～14 全部通过。

### 当前进度

> 2026-12-12 统计面板复核：已登记学情分析空筛选、组卷排行直达路径、榜单题库范围、纯白卷考试次数和个人看板跨库成绩归属五项发现，见[待解决问题 Q154～Q158](FutureImprovements.md#新增待解决问题)。本机运行库停在 `030`，答题历史为空。代表性数据下的冷缓存、热缓存及交卷混合容量仍待测量。

| 模块 | 状态 | 说明 |
|------|------|------|
| 优化专项施工计划 | 第十一轮 R11-S0～S2 施工完成，仍不可发布 | 最新基线为 `Review11AuditReport.md`（含 §9 施工关闭记录）。Q45～Q48 已代码侧关闭：生产 runner 删除全部构建路径、只认 manifest 指定已 load 镜像（image ID + baked commit 双比对）、manifest 升级为版本化 Schema v1（固定 required artifacts + backend/frontend 双身份）、service 探针前无条件停 frontend 且 backend 只绑回环、新增 PowerShell 动态故障注入车道。剩余阻断为 R11-S3 外部验收（线上 014 备份副本升级/恢复演练、Chromium/Edge/Chrome、混合容量、灰度/回滚与具名签字）。完整 CI 和 Firefox/WebKit 继续后移 |
| 用户系统 | 已实现 | 注册/登录/JWT 认证、access/refresh token 自动续期、服务端 token_version 撤销、强制改密门禁、交卷状态恢复、管理员用户管理 |
| 题库管理 | 已实现 | 多题库、题目 CRUD、CSV/Excel/TXT 导入到指定题库、列映射预览、题目去重、Word → CSV 半自动转换；支持管理员自定义题库顺序和默认题库；手动创建/编辑题目保留 bank_id |
| 上传安全边界 | 代码及运行验收通过，待归档 | CSV/XLSX/TXT/DOCX 分块读取、MIME/ZIP 防护、解压/条目/行数上限；Nginx 与前端选择器统一 10 MiB；直连及代理超限/损坏文件已实测返回结构化 413/422 |
| 组卷与练习 | 部分实现，待专项验收 | 自动组卷已改为均衡候选随机并增加签名预览；练习会话默认创建仅扫描 ID/题型并分页取正文，服务端幂等和单事务已施工，F4 AC-FIX-15～19 已验收，F5 导入/存量审计仍待验收 |
| 考试会话与答案安全 | F1/F2 专项验收通过，待归档 | `/start`、唯一活动会话、统一结算服务、到期草稿结算、Attempt.answers 最终答案快照，以及草稿 revision 乐观锁、双标签页冲突处理和标记恢复均已通过 AC-FIX-1～10 |
| 历史成绩与统计一致性 | 分题库与展示名已闭环，性能仍未闭环 | Attempt→题库归属和白卷语义修复继续有效，当前业务库既有 verifier 证据为 `match=true`、`scopes_checked=517`；隔离库复跑 `match=true`、`total_differences=0`、`scopes_checked=4`。本轮修复管理员最近提交绕过统一展示名解析的问题（两条读路径纳入观察阶段 + `user_id` 快照优先），AC13 通过。仍未闭环的是排行榜、管理员和个人看板按历史 source/全部 Attempt 线性物化（AC14～15，需 10× 内存证据），继续保持 facts 双写开启/读取关闭 |
| 排行榜 | 功能已实现，facts 性能上界未验收 | 旧/facts 路径在既有分题库数据上逐字段一致并能计入白卷；但 Top 10 仍先从数据库取回所有用户/历史名称分组，再由 Python 排序截取，尚未满足数据库端排序 LIMIT 和 10× 数据内存门禁 |
| 练习记录与数据完整性 | 部分实现，待专项验收 | 服务端重判、结构化多选、答案归属校验、服务端固定幂等键及 PracticeAttempt/Wrong/session.answers 单事务已施工；F4 大库/并发已验收，F5 仍需导入和存量审计验收 |
| 试卷创建 | 已实现 | 用户/管理员均可选择题库并配置题型、题数、分值，总分校验为 100 |
| 试卷删除、重命名与组卷配置编辑 | 已实现 | 用户可删除/重命名自己的试卷；管理员可删除/重命名任意试卷；管理员或创建者可编辑 sections、自动组卷和打乱选项；删除时清理组卷结构，但 attempts 通过 SET NULL 保留历史成绩 |
| 前端中文本地化 | 已实现 | 题型英文→中文映射、角色/状态中文、ID→编号、格式提示中文、Python 标签等 |
| 方向键切换题目 | 已实现 | 全部答题/浏览/考试/重练页面支持 ← → 方向键导航 |
| 暗色模式左侧栏修复 | 已实现 | 考试/练习/浏览左侧题号列表颜色改用 CSS 变量，适配黑夜/护眼模式 |
| 默认题库与排序 | 已实现 | 迁移 016 增加题库顺序/默认标记；管理员可在题库管理页调整顺序和默认题库，用户选择器读取该配置；不再自动创建名为“默认题库”的业务题库 |
| 错题本 | 已实现 | 自动记录、并发安全重复计数、掌握状态复位、按题库筛选、删除、重练；列表可查看题目、答案、解析和错题记录，并提交知识补充 |
| 个人看板 | 已实现 | 上排全局总览统计卡片（含练习题数）+ 下方题库筛选器 + 选中题库统计卡片（含练习题数）+ 题型正确率 + 得分历史 |
| 自由练习 | 已实现 | 选择题库、按题型筛选（默认全量）、按答案选项筛选（单选题支持多选）、顺序/乱序、逐题即时反馈、左栏题目列表回溯、总结页 |
| 背题模式 | 已实现 | 选择题库、按题型筛选（默认全量）、按答案选项筛选（单选题支持多选）、逐题浏览查看答案与解析、知识补充 |
| 学情分析 | 已实现 | 分析仪表盘、每题分析、生成易错题题库、自由练习错题记录；正确率/易错题生成合并考试与练习已作答题；难题/高频错题可查看详情并提交知识补充 |
| 管理员数据看板 | 已实现 | 用户答题题数排行、题库答题题数统计、最近提交记录，导航栏「数据看板」入口 |
| 管理员健康页 | 已实现 | 系统健康状态、数据库连接探测、后端信息和系统资源，导航栏「系统健康」入口；支持最近 100/200/500/1000 条后端日志查看、默认自动滚动和纯文本导出；首页系统资源对所有登录用户开放 |
| 背题模式 | 已实现 | 用户可浏览题库查看题目/答案/解析，无需作答；可提交知识补充，管理员审批后对全员可见 |
| 知识补充 | 已实现 | 用户提交知识点补充（练习/考试/背题模式均可），管理员在「知识审批」页审批，批准后直接更新题目解析字段；支持用户编辑已有补充后重新提交审批；审批页一键采纳（不打开编辑对话框）+查看补充弹窗；采纳/驳回状态和意见会反馈给提交用户 |
| 通知与公告 | 已实现 | 知识补充提交自动提醒管理员，采纳/驳回自动通知提交用户并展示审批意见；管理员可发布全局公告，用户通过顶部通知中心查看、单条标记或一键全部已读；未读红点采用固定触发区，不参与顶部布局挤占 |
| 更新日志 | 已实现 | 所有登录用户可查看结构化版本更新记录；页面使用主题变量适配白天/黑夜/护眼模式 |
| 需求与 BUG 反馈 | 已实现 | 所有登录用户可浏览全部提报、提交 BUG/功能需求并留言；管理员可处理状态、回复并通过站内通知反馈 |
| 时间与操作记录 | 基础契约已实现，待 Chromium 真实页面验收 | 代码、PostgreSQL和运行实例统一使用 `Asia/Shanghai`，时间工具单测通过；Playwright 当前仅直接测试 `Intl`，仍需在非北京时间宿主的 Edge/Chrome（Chromium）断言真实应用页面 |
| 部署 | 已实现 | Docker Compose 部署，前端访问端口 4074 |
| 自动初始化 | 已实现 | 后端启动时自动执行 Alembic 迁移（`alembic upgrade head`）+ 数据回填 + 种子管理员；初始密码由 `ADMIN_PASSWORD` 提供，首次登录强制修改 |
| 左侧导航栏滚动适配 | 功能已实现，自动化证据待补 | 共享导航已窗口化、支持题型分组和四/五位题号；历史 Edge canary 有通过记录，但当前 Playwright 未覆盖1000+题、375px视口、DOM上限和横向溢出，按 AC-R7-BROWSER-2 在 Chromium 补齐 |
| 交卷按钮位置优化 | 已实现 | 考试模式交卷按钮从页面底部移至顶部栏 |
| 错题本一键清空 | 已实现 | 新增「清空错题」按钮 + 后端 DELETE /users/{id}/wrongs 批量删除 |
| 错题记录机制优化 | 已实现 | 前端未作答题目（未选选项/未填空）不再计入错题本 |
| 判断题答案归一比较 | 已实现 | 后端 `normalize_answer` 和前端 `checkAnswer`/`optionClass` 统一归一化 `×/错/错误/F` → `错误`，`√/对/正确/T` → `正确` |
| 练习/背题模式答案显示优化 | 已实现 | 正确答案展示增加选项字母前缀（`A. 选项内容`），多选每个选项单独换行 |
| 主题切换（白天/黑夜/护眼） | 已实现 | Pinia store + localStorage 持久化；三段式 el-segmented 切换；暗色模式文字可读性修复；护眼豆沙绿 CSS 变量覆盖 |
| 登录错误信息区分 | 已实现 | 后端区分"用户不存在"和"密码错误"两种 401 返回 |
| 非法访问自动跳转 | 已实现 | fetchMe 失败时自动登出并跳转登录页 |
| 权限与数据隔离 | 已实现 | 题目/题库/试卷/错题/排行/看板/系统信息读取接口要求登录，用户私有数据限制本人或管理员访问 |
| 试卷分享与发布机制 | 已实现 | visibility 字段（private/shared/official），用户可分享个人试卷，管理员可设为官方，列表/权限与可见性一致 |
| 导入答案格式兼容 | 已实现 | 选项字母（A/B/C）自动转选项内容，√/× 转正确/错误；后端 `_normalize_answer()` 处理 |
| 题库翻页与搜索 | 已实现 | 后端 `search` 参数模糊匹配题干；前端搜索框 + `el-pagination`（20/50/100） |
| DataError 捕获 | 已实现 | 后端 import/update 端点捕获 `DataError` 返回 400 + 具体错误信息；可显示表名/列名 |
| 迁移包生成 | 已实现 | `scripts/export-images.ps1` 一键构建镜像 + 导出源码 + 保存 tar（数据库备份请使用 `scripts/backup.ps1`） |
| CSV 编码兼容 | 已实现 | `_decode_text()` 支持 UTF-8-SIG / UTF-8 / GBK / GB2312 编码 |
| 打乱选项顺序 | 已实现 | 考试模式创建试卷时可开启「打乱选项顺序」，练习模式配置页可勾选；后端抽题时随机打乱单选/多选选项顺序，判分基于选项文本不受影响 |
| 创建试卷题数保护 | 已实现 | 创建试卷对话框显示所选题库各题型可用题数，配置题数超限时红色警告并禁止创建（后端 `create_exam` 原有 400 校验兜底） |
| 官方试卷成绩查看 | 已实现 | 组卷列表官方试卷段新增「成绩」按钮（仅管理员），弹窗展示参与人数、平均分和全员成绩排名（复用 GET /exams/{id}/rankings） |
| 易错题库生成修复 | 已实现 | `POST /analysis/generate-bank` 将命中的易错题目复制进新题库（原题库不动），不再产生空壳题库；`source_config` 继续记录分析源与来源题目 ID |
| 多选题答案判分/展示修复 | 代码已施工，待数据闭环 | 新提交使用数组契约并统一服务端重判；创建/编辑/导入已拒绝空、重复及不属于 options 的答案，审计阻断问题为 0；发布前以最新审计为准，最近记录为68条旧客户端逗号选项 warning，需管理员逐条修订或具名风险接受 |
| 组卷重复题型校验 | 已实现 | `POST /exams` 拒绝含重复 `question_type` 的 sections，保证按题型取每题分值时总分恒等于配置总分 |
| 学情分析活跃用户口径修复 | 已实现 | `/analysis/dashboard` 带 bank_id 筛选时，练习侧与考试侧口径一致：仅命中该题库题目的练习记录才计入活跃用户 |
| 错题重练知识补充 | 已实现 | 错题本重练模式与练习/考试/背题模式对齐：每题作答并即时反馈后展示 Markdown 解析，并可提交知识补充（复用 `SupplementSubmit.vue`，按题号 key 隔离编辑状态）；后端接口无需改动 |

### 待验收与风险
| 项目 | 状态 | 说明 |
|------|------|------|
| 核心 API 自动化验收 | 已补充但未闭环 | `scripts/smoke-api.py` 与后端单测覆盖基础链路；CI facts 对账已改为默认遍历全局及全部题库并使用非空确定性 fixture，PostgreSQL 并发/迁移专项已由 `-p 'test_postgres_*.py'` 持续覆盖；剩余缺口是前端核心 Playwright 场景 |
| README/开发文档一致性 | 已整理 | 2026-05-24 已统一启动端口、默认账号、自动建表说明和文档职责 |
| 局域网并发验证 | 待实测 | 需求目标为几十人同时使用，需在真实部署环境或压测环境验证 |
| 迁移机制 | 已改进 | 已用 Alembic 版本化迁移替代 `_migrate()`；迁移 013/014 提供考试会话、提交快照、错题唯一约束、练习事件幂等、旧成绩回填、题库引用保护和首次改密标记；022/023 增加考试草稿与大题量练习会话，024 约束每个考试 session 至多一条 Attempt |
| 答题页布局自适应 | 已优化 | 2026-05-28 考试/练习/背题/历史详情页面侧栏宽度改用 `clamp()` 响应式，题号网格改用 `auto-fill`，充分利用横向空间 |
| 2026-09-16 第六轮 AUD6 施工 | 历史施工记录，当前状态见第七轮 | fixture 硬保护、试卷排名/CSV 展示名和维护脚本 lint 保持关闭；多选合法旧字符串显示与全选集合判断成果保留。第七轮确认多选状态/payload 尚未规范化，统计 exam score 半连接仍全量 `.all()`，故 Q32 重新打开、Q31 进度纠偏。详见 `Review7AcceptanceReport.md` |
| 2026-09-16 第七轮审计与 014 迁移验收 | 仍为发布阻断 | 两个一次性 PostgreSQL 库验证 014 正常/重复/恢复车道；Q31/Q32/Q33、Chromium 真实 E2E、替代 release-check 与 AC26～28 未关闭。正式支持 Edge/Chrome；Firefox/WebKit 与完整 GitHub CI 后移，不再作为当前阻断 |
| 运行时性能基线 | 开发机只读基线已有，生产副本待实测 | 开发机30/100并发统计无5xx，但facts路径仍物化无界ID/用户集合；需在脱敏生产副本同时记录统计与交卷P50/P95/P99、连接池、RSS、429/5xx和worker积压恢复 |
| 2026-09-16 第九轮发布安全审查 | 阻断 | Q37：生产 service smoke 改写题库设置并残留数据；Q38：离线包遗漏 release-check 镜像；Q39：目标身份、失败传播、commit/digest 未闭环；Q40：bench 证据工具待收紧。详见 `Review9AuditReport.md` |
| 2026-09-16 第九轮 R9-S0～S2 施工（含 AUD9-04） | 第十轮复核后调整为部分通过 | `--phase service` 严格只读探针、release identity、backend/release-check 单镜像和 bench 自判定成果保留；但 database 写入前不验 baked commit，manifest/package 未被 runner 强制消费，runner 路径与流量门禁未闭环。AC-R9-01/02 与 service 身份部分保留，产物身份和“仅剩 R9-S3”结论撤回。详见 `Review10AuditReport.md` |
| 2026-09-16 第十轮发布产物完整性审查 | 阻断 | Q41（P0）：错误镜像可先修改 014 数据库；Q42：manifest/真实离线包未强制验证；Q43：外置路径与 frontend 流量窗口；Q44：只读 probe 缺真实 PG 零变化和响应语义证据。完成 R10-S0～S2 前不得运行生产 runner；详见 `Review10AuditReport.md` |
| 2026-09-16 第十轮 R10-S0～S2 施工（含 AUD10-05 反向单测） | 代码侧关闭，剩余 R10-S3 | R10-S0：两 phase 共用写前 baked commit guard（development/unknown/错配 exit 3 零写入，报告记录 expected/actual）+ PowerShell build 环境变量修复 + 镜像门禁 baked commit 检查；R10-S1：export 拒绝脏工作树/-NoBuild 校验镜像 commit、新增 `verify_release_manifest.py`、runner 强制消费 manifest（SHA-256/image ID/baked commit）、包级演练直接消费真实 `migration_package`；R10-S2：runner 统一 package/manifest/report 路径、frontend 流量门禁（探针通过后才启动）、probe 语义断言与 bash 动态故障注入测试。剩余：R10-S3 外部验收。详见 `Review10AuditReport.md` §9 |
| 2026-09-16 第十一轮发布不可变性审查 | 阻断 | Q45（P0）：默认 runner 在身份校验后重建并替换镜像，错误源码可重标正确 commit 后写库；Q46：manifest 不强制完整 artifact/frontend 身份；Q47：backend 8000 与已有 frontend 绕过流量门禁；Q48：PowerShell 缺动态故障注入。完成 R11-S0～S2 前不得运行线上 014 runner；详见 `Review11AuditReport.md` |
| 2026-09-16 第十一轮 R11-S0～S2 施工 | 代码侧关闭，剩余 R11-S3 | R11-S0：两 runner 删除全部构建路径（`-SkipBuild`/`SKIP_BUILD` 移除，旧参数显式报错），只接受 manifest 指定已 load 镜像（解析 tag → `RELEASE_IMAGE_TAG`，image ID + baked commit 双比对，身份不符零 `compose stop`/`compose run`）；R11-S1：`verify_release_manifest.py` 重写为版本化 Schema v1（固定 required artifacts/路径安全/production candidate/backend+frontend 双身份/全量 SHA-256），三入口共用，export 写 frontend 身份且 `-NoArchive` 非生产、`-NoBuild` 验双镜像，包级演练实际 load 两份真实 tar；R11-S2：service 分支先停 frontend、探针 backend 只绑 `127.0.0.1`，验收后才切流，新增 PowerShell 动态故障注入车道与 bash 身份错配反向测试。剩余：R11-S3 外部验收。详见 `Review11AuditReport.md` §9 |

### 任务记录模板
后续每次开发或修复任务完成后，按以下格式追加记录：

| 日期 | 任务 | 等级 | 改动文件 | 检查命令及结果 | 验收映射 | 风险/后续 |
|------|------|------|----------|----------------|----------|-----------|
| 2026-09-16 | 第十一轮 R11-S0～S2 施工与门禁验证 | L3 | `scripts/{release.ps1,release.sh,export-images.ps1,verify_release_package.ps1,verify_release_image.py,verify_release_manifest.py}`、`scripts/verify_probe_zero_change.sh`（新增）、`docker-compose.yml`、`frontend/Dockerfile`、`backend/tests/test_release_runner.py`、`docs/*` | compileall/Ruff 通过；unittest **246 OK/13 skipped**；pytest **235 passed/15 skipped/95 subtests**；`docker compose config --quiet`（含 `--profile release-tools`）退出 0；R10 时期旧包被 Schema v1 校验器拒绝（`schema_version is None`，退出 1）；干净树重导出包 manifest `production_candidate=true` 且四项 SHA 全通过；构建侧双镜像门禁 `passed=true`（7 项）；包级演练 `verify_release_package.ps1` **PASSED 26.3s**；隔离 PostgreSQL 只读探针零变化演练 `scripts/verify_probe_zero_change.sh` **DRILL_RESULT=PASS**；业务数据库零连接/零写入 | AUD11-01～04；AC-R11-01～08 代码侧/证据通过，AC-R11-09 待 R11-S3 | 当前不可发布；先完成线上 014 副本、浏览器、容量、恢复/灰度与具名签字；AI 继续冻结 |
| 2026-09-16 | 第十一轮只读审查与发布不可变性纠偏 | L3（文档） | 新增 `docs/requirements/Review11AuditReport.md`；同步 `README.md`、`docs/DEVELOPMENT.md`、`docs/requirements/{Review10AuditReport.md,FutureImprovements.md,ExamPracticeSystem.md}` | compileall/Ruff/Compose config 通过；unittest 218 OK/13 skipped；pytest 207 passed/15 skipped/73 subtests；当前真实 manifest 四项 SHA 全通过，backend 镜像门禁 passed 且 baked commit=HEAD；前端因缺 `vue-tsc`/`vitest` 未复跑；业务数据库零连接/零写入 | AUD11-01～05；AC-R11-01～09 均未完成，R10 写前 guard/当前包/probe/bench 成果保留 | 当前不可发布；先完成 R11-S0～S2，再做生产 014 副本、Chromium/Edge/Chrome、容量、恢复、灰度与具名签字；AI 继续冻结 |
| 2026-09-16 | 第十轮只读审查与发布产物完整性纠偏 | L3（文档） | 新增 `docs/requirements/Review10AuditReport.md`；同步 `README.md`、`docs/DEVELOPMENT.md`、`docs/requirements/{Review9AuditReport.md,FutureImprovements.md,ExamPracticeSystem.md}` | 后端 compileall、Ruff 通过；unittest 190 OK/13 skipped；pytest 179 passed/15 skipped/54 subtests；Compose config 与现有镜像工具检查通过，但镜像实测 `BAKED_COMMIT=development`；前端因现有 `node_modules` 缺 `vue-tsc` 未完成复跑；业务数据库零连接/零写入 | AUD10-01～05；AC-R10-01～09 均未完成，其中 R9 只读 probe 与 Q31 代码成果保留 | 当前不可发布；先完成 R10-S0～S2，再做生产 014 副本、Chromium/Edge/Chrome、容量、灰度/回滚与具名签字；完整 CI、Firefox/WebKit继续暂缓 |
| 2026-09-15 | 第四轮只读复审并生成最新施工基线 | L3（文档） | `README.md`、`docs/requirements/{Review4ConstructionPlan.md,FutureImprovements.md,ExamPracticeSystem.md}`、`docs/DEVELOPMENT.md` | 复审证据：compileall/Ruff/生产构建/pip-audit/Vitest通过；unittest 64项（61通过/3跳过）；pytest 61 passed/3 skipped；`bank_id=553` verifier非零且三榜不一致；文档完成后执行 `git diff --check` | AC-REV4-1～28施工基线；本次仅生成施工文档，不代表代码问题已修复 | 继续保持 facts writes=true/reads=false；禁止在业务库执行造数、迁移破坏性测试或压力写入 |
| 2026-09-15 | 第四轮 S1～S3、S5(Vitest) 施工与验收 | L3 | 新增 `backend/app/services/{attempt_scope.py,statistical_identity.py}`、`scripts/seed_parity_fixture.py`、`backend/tests/test_ranking_bank_scope.py`、`frontend/src/utils/questionNavigator.{ts,test.ts}`；修改 `backend/app/api/v1/{rankings.py,analysis.py,users.py}`、`backend/app/services/statistics_facts.py`、`backend/tests/test_statistics_facts.py`、`frontend/src/components/QuestionNavigator.vue`、5 个页面 import、`.github/workflows/quality-gates.yml`、`.gitignore` | 后端：compileall 通过、Ruff 通过、unittest 72 项 OK(3 skipped)、pytest 69 passed/3 skipped、`pip-audit --strict` 无已知漏洞；前端：容器内 `vue-tsc -b --noEmit` 退出 0、Vitest 2 文件 22 项全通过；全库对账：`verify_answer_facts.py --max-diffs 20` → `match=true`、`total_differences=0`、`scopes_checked=517`、退出 0；隔离库链路：alembic 001→030 + 非空 fixture + 快照回填 + facts 回填 + verifier 退出 0，回填重复执行结果一致；`git diff --check` 退出 0（仅 LF/CRLF 提示）、`docker compose config --quiet` 退出 0 | AC-REV4-4～5、8～12、16 通过；AC-REV4-1～3、7 维持有效；AC-REV4-13～15 部分通过；AC-REV4-17～28 未验收 | 未完成项（S4 并发/迁移、三浏览器业务回归、生产副本容量与发布签字）仍为发布阻断，不得开启 `STATISTICS_FACT_READS`；本次改动已 `docker cp` 进运行中的后端容器验证，镜像需重新构建才可持久化 |
| 2026-09-15 | 第四轮 S3～S5 施工与验收：展示名称统一、真实 PostgreSQL 并发/迁移门禁、Vitest 草稿状态机 | L3 | 新增 `backend/app/services/{postgres_locks.py,display_names.py}`、`backend/tests/{test_advisory_lock_namespace.py,test_display_names.py,test_postgres_migration_lanes.py,test_statistics_display_names.py}`、`frontend/src/utils/examDraft.{ts,test.ts}`；修改 `backend/app/api/v1/{practice_sessions.py,rankings.py,analysis.py,users.py}`、`backend/tests/test_postgres_concurrency.py`、`frontend/src/pages/ExamDetail.vue`、`.github/workflows/quality-gates.yml` | 后端：`compileall` 通过、Ruff `All checks passed!`、unittest 105 项 OK(8 skipped)；隔离 PostgreSQL `test_postgres_*` `Ran 8 tests, OK`；隔离库对账 `match=true`、`total_differences=0`、`scopes_checked=4`、`failed_scopes=[]`、退出 0；前端：`vue-tsc -b --noEmit` 退出 0、Vitest 3 文件 53 项通过、`vite build` 退出 0 | AC-REV4-13～16、19～22 通过；AC-REV4-17/18 通过但保留两项已知限缩（20 会话用例仍关闭 facts 写入、失败注入为不可重试的永久畸形数据）；AC-REV4-23～28 未验收 | 未新增数据库迁移（head 仍为 030）；所有回填与迁移破坏性验证只在自建一次性隔离库执行，业务库零写入；继续保持 facts writes=true/reads=false；Playwright 三浏览器仍需 GitHub Ubuntu `install --with-deps` 环境；`docs/DEVELOPMENT.md` 同步新增 S3～S5 工程约束与验收命令 |
| 2026-09-15 | 第五轮只读审计与发布状态纠偏 | L3（文档） | 新增 `docs/requirements/Review5AuditReport.md`；同步 `Review4ConstructionPlan.md`、`FutureImprovements.md`、`ExamPracticeSystem.md` | 后端 compileall/Ruff/维护脚本编译通过；unittest 105 项 OK(8 skipped)；pytest 97 passed/8 skipped/31 subtests；Compose 配置和 `git diff --check` 通过；前端与隔离 PostgreSQL因本轮环境不足未重跑；业务库零写入 | AC12、13、21 部分通过；AC14、15、17、18、23～28 未通过；其余按报告保留既有证据 | Q21/Q23/Q25/Q19 重新打开，新增 Q28/Q29；继续保持 facts writes=true/reads=false |
| 2026-09-15 | 第五轮 AUD5 施工：fixture 隔离闸、verifier 输出上界、无损迁移裁决、AC17/18 运行证据、最近提交展示名、多选全选可测化 | L3 | 新增 `backend/tests/{test_seed_fixture_guard.py,test_verify_answer_facts_bounds.py}`、`frontend/src/utils/multipleChoice.{ts,test.ts}`；修改 `scripts/{seed_parity_fixture.py,verify_answer_facts.py}`、`backend/app/api/v1/analysis.py`、`backend/alembic/versions/024_unique_attempt_per_session.py`、`backend/tests/{test_postgres_concurrency.py,test_postgres_migration_lanes.py,test_statistics_display_names.py}`、`frontend/src/pages/ExamDetail.vue`、`.github/workflows/quality-gates.yml`、docs/* | 第六轮复验纠正普通测试计数为 unittest **133 项 OK(9 skipped)**；施工批隔离 PostgreSQL `test_postgres_*` **Ran 9 tests, OK**、隔离库对账 `match=true`、前端 Vitest **4 文件 71 项通过**等既有证据保留 | AUD5-03/04/05/06 关闭；AUD5-01 被第六轮重新打开；AUD5-07 仍部分关闭；AUD5-02 未施工 | 历史施工记录保留；第六轮当时状态见 `Review6AcceptanceReport.md`，当前以第七轮报告为准 |
| 2026-09-16 | 第六轮只读验收与发布状态纠偏 | L3（文档） | 新增 `docs/requirements/Review6AcceptanceReport.md`；同步 `README.md`、`docs/DEVELOPMENT.md`、`docs/requirements/{Review4ConstructionPlan.md,Review5AuditReport.md,FutureImprovements.md,ExamPracticeSystem.md}` | 后端 compileall 通过；Ruff `app tests` 通过；unittest 133 项 OK(9 skipped)；pytest 124 passed/9 skipped/37 subtests；Compose 配置与文档完成后 `git diff --check` 通过；前端因 Node/Corepack 缺失未复跑；业务库零连接、零写入 | AUD5-01/Q28 重新打开；AUD5-02、AC14～15、AC23～28 未通过；AUD5-03/04/05/06 代码与既有证据保留；新增 Q32 | 本次仅更新文档，不修复业务代码；继续保持 facts writes=true/reads=false |
| 2026-09-16 | 第六轮 AUD6 施工：fixture 三道闸与 namespace 逐表校验、多选草稿归一化接入、试卷排名/导出名称统一、维护脚本纳入 lint、统计物化消除 2 处 | L3 | 新增 `backend/tests/test_postgres_fixture_guard.py`、`backend/tests/test_exam_display_names.py`；修改 `scripts/seed_parity_fixture.py`、`scripts/smoke-api.py`、`backend/app/api/v1/{analysis.py,exams.py}`、`frontend/src/utils/multipleChoice.{ts,test.ts}`、`frontend/src/pages/ExamDetail.vue`、`.github/workflows/quality-gates.yml`、docs/* | 后端：`compileall app scripts` 通过、Ruff `check app tests scripts` → `All checks passed!`、unittest **143 项 OK(13 skipped)**；隔离 PostgreSQL `test_postgres_*` **Ran 13 tests, OK**；隔离库对账 `match=true`、`total_differences=0`、`scopes_checked=4`、退出 0；fixture 拒绝路径实测：业务库名 → 退出 3、两个原因并报、预留区行数保持 0；缺 `--expect-database` → argparse 退出 2；前端：`vue-tsc -b --noEmit` 退出 0、Vitest **4 文件 78 项通过**、`vite build` 退出 0 | AUD6-01/04/05/07 关闭；AUD6-02 部分推进（6 处消除 2 处，AC14～15 维持未通过）；AUD6-03 未施工；Q28/Q30/Q32 关闭，Q31 仍打开 | `--expect-database` 现为 argparse 必填，调用方（CI 与本地脚本）必须显式传入；导出 CSV 名称列语义由"历史快照优先"改为"当前名称优先"，线下若有依赖旧名称列的对账流程需知会；多选归一化仍按逗号拆分，含逗号选项的存量题需管理员处置后再收紧；Playwright E2E 需在 GitHub runner 上迭代（本机无 Node/浏览器运行时，未写未经执行验证的 CI）；继续保持 facts writes=true/reads=false |
| 2026-09-16 | 第七轮只读审计、014→030 双车道迁移验收与上线门禁纠偏 | L3（文档+隔离数据库） | 新增 `docs/requirements/Review7AcceptanceReport.md`；同步 `README.md`、`docs/DEVELOPMENT.md`、`docs/requirements/{Review4ConstructionPlan.md,Review5AuditReport.md,Review6AcceptanceReport.md,FutureImprovements.md,ExamPracticeSystem.md}` | 后端 compileall、Ruff 通过；unittest 143 OK(13 skipped)；pytest 130 passed/13 skipped/37 subtests；隔离 PG 014 正常车道到 030且业务样本保持；重复车道失败后仍为014、2行/165分，裁决后到030仍2行/165分；回填后 parity `match=true`；前端未独立复跑 | Q28/Q30/AUD6-07保持关闭；Q31进度纠偏；Q32重新打开为部分通过；新增Q33；补充014迁移证据但生产发布车道未通过 | 两个一次性审计库已删除，业务库零连接/零写入；必须在生产备份恢复副本完成同规模迁移、容量和回滚演练后才可发布 |
| 2026-09-16 | 第七轮验收范围调整：暂缓完整 CI 与三浏览器矩阵 | L3（文档） | `README.md`、`docs/DEVELOPMENT.md`、`docs/requirements/{Review7AcceptanceReport.md,FutureImprovements.md,ExamPracticeSystem.md}` | 文档链接检查、范围关键词检查、`git diff --check` | AC-R7-BROWSER-1：Edge/Chrome 正式支持范围明确；AC-R7-BROWSER-2：Chromium 真实业务链待施工；AC-R7-CI-1：完整 CI 后移、release-check 替代门禁待施工 | Firefox/WebKit 与完整 GitHub CI 不再阻断当前上线；这不代表取消验收，014 迁移、Chromium E2E、统计容量、备份恢复、smoke、灰度/回滚仍须闭环 |
| 2026-09-16 | 第七轮 R7-S0～S2 施工：014 发布迁移车道、失败即停 release-check、统计三路径有界化与 1×/10× 证据、多选状态闭环 | L3 | 新增 `scripts/{release_check.py,bench_statistics.py}`、`backend/tests/test_release_check_gates.py`、`frontend/src/pages/ExamDetail.draft.test.ts`；重写 `backend/tests/test_postgres_migration_lanes.py`（新增 014 双车道）；修改 `backend/app/api/v1/{analysis.py,users.py}`、`scripts/backfill_attempt_bank_snapshots.py`、`frontend/src/utils/examDraft.{ts,test.ts}`、`frontend/src/pages/ExamDetail.vue`、docs/* | 容器：compileall/Ruff 通过、unittest **149 OK(13 skipped)**；隔离 PG 车道 `Ran 4 tests, OK`；`release_check.py` 一次性 014 库端到端退出 0（六步骤全 ok、parity `match=true`）、守卫拒绝实测退出 3；隔离库全链（seed 三闸→双回填→verifier）`match=true`、`scopes_checked=4`；bench：facts 2005→20005（10×）admin P50 12.12→41.21ms、user P50 持平、RSS 104164→104328KB(+0.16%)、返回行恒定；前端：`vue-tsc` 退出 0、Vitest **5 文件 89 项通过**、`vite build` 退出 0 | AUD7-01～04 代码侧关闭；Q31/Q32/Q33 施工关闭（E2E 与生产副本证据归 R7-S3）；AC-REV4-14～15 有条件通过（本地规模证据已归档）；AC-R7-CI-1 的编排部分完成 | 最终判定仍为不可发布：剩余阻断收敛为 R7-S3（Chromium 真实 E2E、生产备份副本升级/回滚演练、smoke 与签字）及 AC-REV4-26～28；head 仍为 030，业务库零连接零写入；继续 facts writes=true/reads=false |
| 2026-09-16 | 第八轮代码审查：发布产物、release-check 语义与统计有界性纠偏 | L3（只读审查+文档） | 新增 `docs/requirements/Review8AuditReport.md`；同步 `README.md`、`docs/DEVELOPMENT.md`、`docs/requirements/{Review7AcceptanceReport.md,FutureImprovements.md,ExamPracticeSystem.md}` | compileall/Ruff 通过；unittest **149 OK(13 skipped)**；pytest **138 passed/15 skipped/42 subtests**；Compose config 退出0；Docker只读实证 `/app/scripts` 为容器新增层，README 原样 `python ... --help` 导入失败；前端/PG专项本轮未复跑 | AUD8-01 P0；AUD8-02/03/04 P1；AUD8-05 P2；Q31/Q33重开，新增Q34～Q36；AC14未通过、AC15部分、AC-R7-CI-1部分 | 业务数据库零查询零写入；不得按当前 README 升级 014；先完成 R8-S0，再做严格门禁/统计，最后 Chromium 与生产副本发布验收 |
| YYYY-MM-DD | 简述任务 | L1/L2/L3 | 文件列表 | 命令：通过/失败原因 | ACx/手工验证项 | 无/具体风险 |
| 2026-09-12 | 将用户反馈和全项目审计整理为完整优化施工基线：定义 14 个风险、14 个 OPT 子任务、数据/API 契约、分批顺序、迁移回滚、性能目标和验收总矩阵 | L3（文档） | docs/requirements/{OptimizationConstructionPlan.md,FutureImprovements.md,ExamPracticeSystem.md}、README.md | `git diff --check`、文档入口/标题/问题编号检查：通过 | AC-OPT00～AC-OPT13 施工基线；本次只交付计划，不代表功能已完成 | Docker Desktop 未运行，真实数据性能基线和所有代码级 AC 均需后续逐任务执行 |
| 2026-09-12 | OPT-01 多选判分与错题 streak：多选答案改为结构化数组传输，保留历史字符串兼容；创建/编辑/导入拒绝重复选项；普通练习答对与答错在同一事务更新 Wrong 状态；新增只读题目完整性审计 | L2 | backend/app/{api/v1/{analysis.py,questions.py},schemas/question.py,services/answers.py}、backend/tests/{__init__.py,test_answers.py}、frontend/src/pages/{PracticeSession.vue,Wrongs.vue}、scripts/{audit_question_integrity.py,smoke-api.py}、backend/{pyproject.toml,uv.lock}、docs/* | `backend/.venv/Scripts/python.exe -m compileall -q app ../scripts/audit_question_integrity.py`：通过；`python -m unittest discover -s tests -v`：通过（12 项）；`python -m py_compile scripts/smoke-api.py`：通过；前端 `corepack pnpm run type-check`：通过；`corepack pnpm run build`：通过；`uv lock --check`：通过；`docker compose config --quiet`：通过；Docker backend/frontend 重建：通过；`smoke-api.py`（含逗号选项、导入重复校验、streak）：通过；历史快照/知识补充/解析回归：通过；`git diff --check`：通过 | AC-OPT01-1～AC-OPT01-6 已由单元测试、API smoke 和代码检查覆盖；真实浏览器交互验收待补 | 构建提示既有大 chunk 警告；审计脚本只读输出，需管理员确认后人工修复异常题目；尚未进行并发压力测试 |
| 2026-09-09 | 错题详情与知识补充入口、管理员待审批提示 | L2 | backend/app/api/v1/supplements.py、frontend/src/components/QuestionReviewDialog.vue、frontend/src/pages/Wrongs.vue、frontend/src/pages/admin/Analysis.vue、frontend/src/pages/admin/AdminSupplements.vue、frontend/src/App.vue、scripts/test_supplement.py、docs/* | `compileall`：通过；`pnpm run type-check`：通过；`pnpm run build`：通过；`docker compose build backend`：通过；Alembic `015 (head)`：通过；健康检查：通过；专项 `test_supplement.py`：通过（包含待审批数量接口）；`git diff --check`：通过 | AC31；错题本/学情分析详情和管理员导航角标需浏览器人工验收 | 导航角标按 30 秒轮询更新；测试数据未自动清理 |
| 2026-09-09 | 统计与历史数据保留：新增用户/试卷/题库/题目快照，删除实体不再清除考试成绩和自由练习记录；统计、个人看板、管理员看板、排行榜统一按历史快照聚合；组卷排行榜每个用户取最佳成绩；统一每题 `score` 为实际得分并增加 `max_score` | L3 | backend/alembic/versions/017_historical_learning_snapshots.py、backend/app/services/history.py、backend/app/{api/v1/{analysis.py,attempts.py,exams.py,rankings.py,supplements.py,users.py},models/{attempt.py,exam.py,knowledge_supplement.py,practice_attempt.py},schemas/{attempt.py,supplement.py}}、frontend/src/{pages/AttemptDetail.vue,types/index.ts}、scripts/test_historical_snapshots.py、docs/* | `compileall`：通过；`pnpm run type-check`：通过；Alembic `017 (head)`：通过；`smoke-api.py`：通过；`test_historical_snapshots.py`：通过；`test_supplement.py`：通过；`test_explanation_comments.py`：通过；组卷排行重复用户回归：通过；`git diff --check`：通过 | AC15-AC17、AC26-AC28；补充验收：删除用户/试卷/题目/题库后历史详情、题目分析、题库筛选、练习榜仍保留；每题错误得分为 0，`max_score` 保留满分 | Docker 镜像重建已成功；测试数据未自动清理 |
| 2026-09-09 | 补充试卷删除后的个人数据回归：删除试卷后，在用户仍存在时验证个人看板的考试次数、总分、题库统计和学情分析考试次数仍保留 | L2 | scripts/test_historical_snapshots.py、docs/DEVELOPMENT.md、docs/requirements/ExamPracticeSystem.md | `test_historical_snapshots.py`：通过；`git diff --check`：通过 | 试卷删除不影响个人页面和相关统计 | 测试数据未自动清理 |
| 2026-09-09 | 核对考试模式题目顶部显示分值：会话题目分值来自试卷 section 的 `score_per_question`，不使用题库题目的分值；补充 smoke 断言验证试卷分值 50 时接口返回 50，前端顶部据此显示 50 分 | L2 | scripts/smoke-api.py、docs/requirements/ExamPracticeSystem.md | `smoke-api.py`：通过；`pnpm run type-check`：通过；`git diff --check`：通过 | AC14、AC17 | 无 |
| 2026-09-09 | 移除题目固有分值：删除 `questions.score` 列及题目 API/前端字段，分值统一由 `exam_sections.score_per_question` 或旧固定题目试卷的 `exams.question_score_map` 提供；迁移 018 将旧题目分值转移到试卷配置，旧导入文件的 `score` 列仅兼容读取并忽略 | L3 | backend/alembic/versions/018_remove_question_scores.py、backend/app/{models/{question.py,exam.py},schemas/{question.py,exam.py},api/v1/{questions.py,exams.py,analysis.py,wrongs.py}}、frontend/src/{types/index.ts,pages/{ExamDetail.vue,Wrongs.vue,admin/Questions.vue}}、scripts/*sample-questions.csv、frontend/public/scripts/sample-questions.csv、docs/* | `compileall`：通过；`pnpm run type-check`：通过；Alembic `018 (head)`：通过；`smoke-api.py`：通过；`test_historical_snapshots.py`：通过；`test_supplement.py`：通过；`test_explanation_comments.py`：通过；`git diff --check`：通过 | AC14、AC15、AC17；补充：题目接口不再返回固有分值，考试界面仅显示试卷配置分值，填空题 3 分专项回归通过，旧固定试卷分值迁移后保持 | 迁移会将旧 `questions.score` 一次性转移到试卷级配置；历史 Attempt 快照中的分值保留，不重算历史成绩；测试数据未自动清理 |
| 2026-09-03 | 修复考试会话与答案校验的高优先级逻辑问题：服务端生成考试题目/答案/解析/分值快照，按 session 截止时间和题目集合校验提交；历史详情与 CSV 优先使用快照；练习记录由服务端重判；错题并发 upsert、掌握状态复位；补充 013 迁移及前端会话契约 | L3 | backend/app/{api/v1/{analysis.py,attempts.py,exams.py,questions.py,users.py,wrongs.py},core/security.py,models/{__init__.py,attempt.py,exam_session.py,wrong.py},schemas/{attempt.py,exam.py,user.py},services/answers.py}、backend/alembic/versions/013_exam_sessions_and_attempt_snapshots.py、frontend/src/{components/SupplementSubmit.vue,pages/{ExamDetail.vue,PracticeSession.vue,admin/UserManagement.vue},router/index.ts}、scripts/{smoke-api.py,test_supplement.py,test_explanation_comments.py}、docs/* | `docker compose build backend`：通过；`docker compose up -d backend`：通过（宿主机 18000）；容器 `uv run python -m compileall -q app`：通过；`cd frontend && pnpm run type-check`：通过；`scripts/smoke-api.py`：通过；`test_supplement.py`：通过；`test_explanation_comments.py`：通过；`git diff --check`：通过 | AC5、AC14-AC17、AC23-AC28；专项覆盖 401 认证、JSON 标签筛选、导入分值/自动试卷、考试 session/快照/重复提交、多选判分、历史详情/CSV、练习服务端重判、错题计数和密码重置 | AC18-AC22 的浏览器视觉/计时交互仍需人工验收；尚未进行几十人并发压力测试；smoke 脚本会创建带时间戳的测试数据，未自动清理 |
| 2026-09-04 | 补齐审计收尾：旧成绩快照回填、练习事件幂等、题库引用保护、首次改密标记；统计分析读取考试快照；修复混排题型导航、空历史详情和练习保存失败仍推进的问题；移除测试/迁移配置中的固定凭据 | L3 | backend/alembic/versions/014_integrity_and_legacy_snapshots.py、backend/app/api/v1/analysis.py、backend/alembic.ini、docker-compose.yml、frontend/src/pages/{AttemptDetail.vue,ExamDetail.vue,PracticeSession.vue}、scripts/{smoke-api.py,test_supplement.py,test_explanation_comments.py}、docs/* | `backend/.venv/Scripts/python.exe -m compileall -q app`：通过；3 个脚本 `py_compile`：通过；`pnpm run type-check`：通过；`docker compose build backend frontend`：通过；`docker compose config --quiet`：通过；Alembic 当前版本 `014 (head)`；健康检查 200；`smoke-api.py`：通过；`test_supplement.py`：通过；`test_explanation_comments.py`：通过；`git diff --check`：通过 | AC5、AC14-AC17、AC18-AC22、AC23-AC28；补充覆盖历史快照分析、混排题型导航、空详情和保存失败状态 | AC18-AC22 仍需真实浏览器人工验收；尚未进行几十人并发压力测试；smoke 测试数据未自动清理 |
| 2026-05-24 | 修复接口权限、用户数据隔离、答案判定和题目 bank_id | L2 | backend/app/api/v1/*、backend/app/core/security.py、backend/app/services/answers.py、backend/app/schemas/question.py、frontend/src/pages/ExamDetail.vue、frontend/src/pages/PracticeConfig.vue、frontend/src/types/index.ts、docs/* | 后端 `python -m compileall app`：通过；答案判定小测试：通过；前端 `npm run type-check`：未执行成功，当前 Codex 会话无法识别新安装的 npm/pnpm/vue-tsc | AC5、AC9、AC12、AC14、AC15、AC16、AC17、AC23、AC25、AC26、AC27、AC28；补充：本人/管理员访问控制、多选顺序无关判分与高亮 | 前端类型检查需在 Node/NVM PATH 生效后补跑；启动迁移仍建议后续改为 Alembic |
| 2026-05-24 | 补充导入校验、迁移日志和学情错题统计优化 | L2 | backend/app/main.py、backend/app/api/v1/questions.py、backend/app/api/v1/analysis.py、backend/app/schemas/*、docs/* | 后端 `python -m compileall app`：通过 | AC10、AC10b、AC12；补充：无效导入参数返回 400、错题次数累加 wrong_count、启动迁移失败可记录日志 | `requirements.txt` 已由用户删除，后端依赖以 `pyproject.toml`/`uv.lock` 为准；后续建议引入 Alembic |
| 2026-05-24 | 新增后续优化需求池 | L1 | docs/requirements/FutureImprovements.md、docs/requirements/ExamPracticeSystem.md | 文档一致性检查：通过 | 补充：P0/P1/P2 后续需求、验收标准、建议等级和开发顺序 | 后续领取任务时需将对应条目状态更新 |
| 2026-05-24 | 新增后端 API smoke 脚本 | L3 | scripts/smoke-api.py、docs/DEVELOPMENT.md、docs/requirements/FutureImprovements.md、docs/requirements/ExamPracticeSystem.md | 后端 `python -m compileall app`：通过；脚本语法 `python -m py_compile scripts/smoke-api.py`：通过；未连接运行中服务执行端到端 smoke | AC-P0-1-1 至 AC-P0-1-5；覆盖 AC5、AC9、AC15、AC16、AC17、AC23、AC26、AC28 | 需在后端服务启动后运行 `python scripts/smoke-api.py` 完成真实接口验证 |
| 2026-05-24 | Alembic 正式迁移 | L3 | backend/alembic.ini、backend/alembic/{env.py,script.py.mako,versions/001_initial_schema.py}、backend/app/main.py、backend/app/models/__init__.py、docs/DEVELOPMENT.md、docs/requirements/ExamPracticeSystem.md、docs/requirements/FutureImprovements.md | L2 + 补充验收映射 | AC-P0-2-1~AC-P0-2-4 | 后续模型变更应通过 `alembic revision --autogenerate` 生成迁移 |
| 2026-05-24 | 考试结果导出 | L2 | backend/app/api/v1/exams.py、frontend/src/pages/ExamList.vue、frontend/src/pages/ExamDetail.vue、docs/* | 后端 `python -m compileall app`：通过 | AC-P1-1-1~AC-P1-1-4 | 导出文件为 CSV UTF-8 BOM 格式 |
| 2026-05-24 | 题库导入预校验报告 | L2 | backend/app/api/v1/questions.py、frontend/src/pages/admin/Questions.vue、docs/* | 后端 `python -m compileall app`：通过 | AC-P1-2-1~AC-P1-2-4 | 后续可考虑前端预校验时展示进度条
| 2026-05-24 | 错题重练闭环增强 | L2 | backend/app/models/wrong.py、backend/alembic/versions/002_add_streak_mastered_to_wrongs.py、backend/app/services/answers.py、backend/app/api/v1/wrongs.py、backend/app/api/v1/exams.py、backend/app/api/v1/analysis.py、frontend/src/pages/Wrongs.vue、docs/* | 后端 `python -m compileall app`：通过 | AC-P1-3-1~AC-P1-3-4 | 连续答对阈值当前硬编码为 3，后续可改为可配置
| 2026-05-26 | 导入答案格式兼容：选项字母（A/B/C/ABC）→ 选项内容，判断题 √/× → 正确/错误 | L2 | backend/app/api/v1/questions.py、docs/* | 后端 `python -m compileall app`：通过；前端 `npm run type-check`：通过 | AC10、AC11；补充：答案含 A/B 字母自动转对应选项内容，√/× 自动转正确/错误 | 导入文件若答案本身为纯字母文本（非选项引用），需确保选项字段存在，否则不转换
| 2026-05-26 | 题库翻页与搜索：后端新增 search 参数模糊匹配题干；前端搜索框 + el-pagination | L2 | backend/app/api/v1/questions.py、frontend/src/pages/admin/Questions.vue、docs/* | 后端 `python -m compileall app`：通过；前端 `npm run type-check`：通过 | 搜索可过滤题干，翻页展示结果，每页 20/50/100 可配 | 无
| 2026-05-26 | 导入跳过行修复 + 预览 null 保护 + AUTO_MAP 补充 + 下载样例修复 + DataError 捕获 + gen_xlsx 修复 | L2 | backend/app/api/v1/questions.py、frontend/src/pages/admin/Questions.vue、scripts/gen_xlsx.py、frontend/src/services/http.ts、docs/* | 后端 `python -m compileall app`：通过 | 预览跳过标题行，预览不崩溃，下载样例正常，导入报 DataError 返回 400 | 前端分类错误提示已补充；Q1 已解决（2026-05-28）
| 2026-05-26 | DataError 增强错误信息：显示表名/列名 | L1 | backend/app/api/v1/questions.py | 后端 `python -m compileall app`：通过 | 数据库写入错误时返回具体表名和列名 | 无（Q1 已解决）
| 2026-05-26 | 修复 `_normalize_answer` multiple 正则过于宽松 + DataError 输出完整 SQL + Alembic 009 清理 difficulty 列 | L2 | backend/app/api/v1/questions.py、backend/alembic/versions/009_drop_difficulty_from_questions.py、docs/* | 后端 `python -m compileall app`：通过 | Q1: multiple 纯大写字母 `[A-Z]+` 才转换；DataError 返回完整 SQL 语句；difficulty 列清理 | 需重启后端执行迁移 009
| 2026-05-26 | 生成迁移包：build + save images + backup + archive | L2 | migration_package/*、scripts/build-migration-package.ps1 | 镜像构建通过，tar 文件生成，pg_dump 备份完成 | 内网迁移：load tar → compose up → restore | `git archive` 反斜杠路径兼容已在脚本修复
| 2026-05-26 | 统一迁移脚本：重写 export-images.ps1 替代 build-migration-package.ps1，移除备份逻辑（移交 backup.ps1） | L2 | scripts/export-images.ps1、scripts/build-migration-package.ps1（删）、docs/* | 手动验证：脚本运行通过，镜像导出正常，源码归档正常 | 内网迁移：load tar → compose up → restore | 无
| 2026-05-26 | 防御性修复：整型解析错误 — 统一选项排序、显式 score=1、考试创建 DataError 保护、pre-commit 日志 | L2 | backend/app/api/v1/questions.py、docs/* | 后端 `python -m compileall app`：通过；前端 `npm run type-check`：通过 | 选项排序统一（sorted keys）、score 显式传入、exam 创建有保护 | Q1 已解决（2026-05-28）
| 2026-05-26 | 修复 CSV 编码兼容：新增 `_decode_text()` 支持 UTF-8-SIG/UTF-8/GBK/GB2312，替换 `raw.decode("utf-8-sig")` | L2 | backend/app/api/v1/questions.py、docs/* | 后端 `python -m compileall app`：通过；前端 `npm run type-check`：通过 | GBK/GB2312/UTF-8/UTF-8-BOM CSV 文件均可正常解析 | 无
| 2026-05-26 | 修复：复选题JSON答案比较/高亮/显示 + CSV分离器检测/skip_rows/AUTO_MAP + 增强XLSX导入日志 | L2 | frontend/src/pages/PracticeSession.vue、BrowseSession.vue、admin/Questions.vue、backend/app/api/v1/questions.py | 后端 `compileall` 通过；前端 `type-check` 通过 | 复选题JSON答案正常比较高亮；CSV标题行可正常映射；XLSX日志输出完整问题数据 | 需重启后端使XLSX日志生效
| 2026-05-26 | 默认全部题目练习：`updateCount()` 滑块初始值设为题库总数 | L1 | frontend/src/pages/PracticeConfig.vue | 前端 `type-check` 通过 | 选择题库后滑块自动拉到全部题目数 | 无
| 2026-05-27 | 题目去重：后端 `POST /questions/deduplicate`；前端「去重」按钮 + 预览对话框 + 确认执行 | L2 | backend/app/api/v1/questions.py、frontend/src/pages/admin/Questions.vue、docs/* | 后端 `compileall` 通过；前端 `type-check` 通过 | 点击"去重"预览重复组，确认后删除重复题，列表自动刷新 | 无 |
| 2026-05-27 | XLSX 导入防御：统一单元格文本化，忽略空表头列，跳过空数据行 | L2 | backend/app/api/v1/questions.py、docs/requirements/* | 后端 `compileall`：未执行（当前环境无 Python/uv/Docker 可用） | AC10；补充：答案/选项/标签为数字或日期单元格时不再触发 500，表格样式/空列不影响导入清洗 | 防御确认有效（2026-05-28），Q1 不再复现 |
| 2026-05-27 | 修复422错误+默认全量：后端limit提升至10000、list_questions支持types筛选；前端练习/背题默认全部题目、按题型动态统计 | L2 | backend/app/api/v1/questions.py、frontend/src/pages/PracticeConfig.vue、BrowseConfig.vue、docs/* | 后端 `compileall` 通过；前端 `type-check` 通过 | practice/browse默认滑动到所有题目数；题型切换时重新统计；limit超出不再422 | 无 |
| 2026-05-28 | 注册机制完善：后端增加用户名密码相同校验(400)+中文错误提示；前端http.ts 422解析Pydantic字段错误展示具体原因 | L2 | backend/app/api/v1/users.py、frontend/src/services/http.ts、docs/* | 后端 `compileall` 通过；前端 `type-check` 通过 | 用户名已存在→"该用户名已被注册"；用户名=密码→"用户名和密码不能相同"；422显示字段级错误信息 | 无 |
| 2026-05-28 | 左侧栏滚动+交卷按钮位置+错题本清空+错题记录优化 | L2 | frontend/src/pages/ExamDetail.vue、PracticeSession.vue、BrowseSession.vue、Wrongs.vue、backend/app/api/v1/exams.py、wrongs.py、docs/* | 后端 `compileall`：通过；前端 `type-check`：通过 | 左侧栏题目过多时可通过滚动条浏览而非长页面；交卷按钮在顶部栏可见；一键清空错题确认后删除全部；未作答题目不再计入错题 | 无 |
| 2026-05-28 | 判断题答案归一 + 答案显示选项字母 | L2 | frontend/src/pages/PracticeSession.vue、BrowseSession.vue、backend/app/services/answers.py、docs/* | 后端 `compileall`：通过；前端 `type-check`：通过 | 判断题 `×`/`错`/`错误`/`F` 统一判对；答案展示带 `A. ` 前缀 | 无 |
| 2026-05-28 | 主题切换（白天/黑夜/护眼） | L2 | frontend/src/store/theme.ts、frontend/src/App.vue、docs/* | 前端 `type-check`：通过 | 顶部栏三段式按钮切换白天/黑夜/护眼；localStorage 持久化；暗色模式文字可读性修复；护眼豆沙绿背景 | 无 |
| 2026-05-28 | 登录错误中文区分 + 非法访问检测 | L2 | backend/app/api/v1/users.py、frontend/src/App.vue、docs/* | 后端 `compileall`：通过；前端 `type-check`：通过 | 登录区分"用户不存在"/"密码错误"；fetchMe 失败自动登出跳转登录 | 无 |
| 2026-05-27 | 修复迁移 010 down_revision | L2 | backend/alembic/versions/010_create_practice_attempts.py、docs/* | 后端 `compileall`：通过 | 修复 down_revision 指向（009_drop_difficulty_from_questions→009），解决容器启动崩溃 | 无 |
| 2026-05-27 | 学情分析排序修复 | L2 | backend/app/api/v1/analysis.py、docs/* | 后端 `compileall`：通过 | 修复 worst_questions 按正确率升序、most_wrong_questions 按错误次数降序 | 无 |
| 2026-05-27 | 错题重练页面样式统一 | L2 | frontend/src/pages/Wrongs.vue、docs/* | 前端 `type-check`：通过 | 重练模式改用侧边栏+题号网格+选项点击+即时反馈，与 PracticeSession/BrowseSession 风格一致 | 无 |
| 2026-05-27 | 错题本翻页 + 返回修复 + 一键移除已掌握 | L2 | frontend/src/pages/Wrongs.vue、docs/* | 前端 `type-check`：通过 | 列表分页（10/20/50）；重练返回改用 exitRetry() 修复同路由不重载；新增一键移除已掌握按钮 | 无 |
| 2026-05-27 | 练习模式改为每题作答后立即提交 + 移除离开自动提交 | L2 | frontend/src/pages/PracticeSession.vue、docs/* | 前端 `type-check`：通过 | recordAnswer 立即 POST record-practice-attempt + mistakes；移除 beforeunload/onBeforeRouteLeave/autoSubmitOnExit/finish 批提交逻辑 | 无 |
| 2026-05-28 | 答题页布局自适应优化 | L1 | frontend/src/pages/ExamDetail.vue、PracticeSession.vue、BrowseSession.vue、AttemptDetail.vue、Wrongs.vue、docs/* | 前端 `type-check`：通过 | 侧栏宽度改用 `clamp(180px, 25vw, 400px)` 随视口自动调整；题号网格改用 `auto-fill minmax(44px, 1fr)` 自动填充更多列 | 无 |
| 2026-05-28 | 后端启动时间改为北京时间 | L1 | backend/app/api/v1/about.py、docs/* | 后端 `compileall`：通过 | 健康页 `startup_time` 从 UTC 改为北京时间（`datetime.fromtimestamp + tz=UTC+8`） | 无 |
| 2026-05-28 | 首页系统资源对普通用户开放 | L1 | backend/app/api/v1/about.py、frontend/src/pages/Home.vue、docs/* | 后端 `compileall`：通过；前端 `type-check`：通过 | 移除 `about.py` 中 `if admin` 门控和 `Home.vue` 中 `v-if="isAdmin"` 条件渲染，所有登录用户可见系统资源和技术栈 | 无 |
| 2026-05-28 | 首页布局横向空间利用 + 学情分析加入导航行 | L1 | frontend/src/pages/Home.vue、docs/* | 前端 `type-check`：通过 | max-width 1000px→1400px；导航改用 CSS grid `repeat(auto-fill, minmax(130px, 1fr))`，7个卡片自适应填充一行 | 无 |
| 2026-05-28 | 全页面布局响应式改造 | L1 | frontend/src/pages/ExamDetail.vue、AttemptDetail.vue、Wrongs.vue、Login.vue、PracticeConfig.vue、BrowseConfig.vue、PracticeSession.vue、BrowseSession.vue、docs/* | 前端 `type-check`：通过 | 所有硬编码 max-width 改为 1400px 或 `min(px, calc(100% - 32px))`；Login 卡片固定 400px 改为响应式；新增 BrowseConfig scoped style | 无 |
| 2026-05-28 | 补齐剩余页面响应式容器 | L1 | frontend/src/pages/Rankings.vue、ExamList.vue、admin/Questions.vue、AdminHealth.vue、BankList.vue、AdminDashboard.vue、AdminSupplements.vue、UserManagement.vue、Analysis.vue、BrowseSession.vue、PracticeSession.vue、docs/* | 前端 `type-check`：通过 | Rankings + 8个 admin 页面新增 `max-width: 1400px; margin: 0 auto; padding: 0 16px` 容器；BrowseSession/PracticeSession 主布局也补上同样容器 | 无 |
| 2026-05-28 | 排行榜区分多类型 + 正确率算法修复 + 每榜限10人 | L2 | backend/app/api/v1/rankings.py、frontend/src/pages/Rankings.vue、frontend/src/types/index.ts、docs/* | 后端 `compileall`：通过；前端 `type-check`：通过 | 新增5种排行榜 tab：总分、平均分、正确率（练习+考试合并）、贡献榜（知识补充）、练习次数；每个榜单限10人；正确率最低10题门槛 | 无 |
| 2026-05-29 | 知识补充支持 Markdown 格式 | L2 | frontend/package.json、SupplementSubmit.vue、AdminSupplements.vue、Questions.vue、PracticeSession.vue、BrowseSession.vue、ExamDetail.vue、AttemptDetail.vue、docs/* | 前端 `type-check`：通过 | 引入 md-editor-v3；补充输入改为 MdEditor；补充提示改为"请尽量标明原文，支持 Markdown 格式"；4个页面解析改用 MdPreview 渲染；管理端题目编辑解析字段改用 MdEditor；审批对话框使用 MdEditor+MdPreview | 无 |
| 2026-06-01 | 统计口径修复：排行榜/个人看板/学情生成/管理员看板统一已作答题统计 | L2 | backend/app/api/v1/rankings.py、analysis.py、users.py、frontend/src/pages/admin/AdminDashboard.vue、docs/* | 后端 `uv run python -m compileall app`：通过；前端 `pnpm run type-check`：通过；`git diff --check`：通过 | 排行榜练习题数仅统计自由练习题数；正确率榜合并考试+练习；个人看板各题型合并考试+练习；易错题生成合并考试+练习；管理员看板改为答题题数口径 | 未作答题按需求不计入正确率分母 |
| 2026-06-02 | 个人看板+排行榜+错题本重构 | L2 | backend/app/api/v1/users.py、rankings.py、wrongs.py、frontend/src/pages/Dashboard.vue、Rankings.vue、Wrongs.vue、docs/* | 后端 `compileall`：通过；前端 `type-check`：通过 | Dashboard 全局/分题库均含练习题数卡片；排行榜左栏(题库筛选)+右栏(全局贡献/活跃度)；错题本按题库筛选 | 无 |
| 2026-06-09 | 练习/背题模式单选题答案筛选支持多选 | L2 | backend/app/api/v1/questions.py、frontend/src/pages/PracticeConfig.vue、BrowseConfig.vue、docs/* | 后端 `compileall`：通过；前端 `type-check`：通过 | 单选题答案筛选改为checkbox多选组件，支持同时筛选A/B/C等选项 | 无 |
| 2026-06-18 | Word → CSV 转换器 | L2 | backend/pyproject.toml、backend/app/utils/word_parser.py、backend/app/api/v1/questions.py、frontend/src/pages/admin/Questions.vue、docs/* | 后端 `compileall`：通过；前端 `type-check`：通过 | 上传 .docx 自动解析题目结构，支持编号列表/表格/键值对三种格式；可编辑表格修正后导出标准 CSV | 识别率依赖 Word 排版规范性，复杂格式需人工修正 |
| 2026-06-22 | 代码审计与多项修复 | L2 | 见变更记录 | 后端 `compileall`：通过；前端 `type-check`：通过 | 路由守卫竞态修复、Word 解析器 3 个 bug 修复、Attempt/Wrong/PracticeAttempt 添加外键约束、导入事务一致性修复、401 全页刷新改为 SPA 导航、save/remove 缺 catch 修复、学情分析性能优化与逻辑修正 | 分析 API 字段 `practice_questions` 更名为 `practice_items`；新增迁移 011_add_foreign_keys |
| 2026-08-06 | 考试/练习模式支持打乱选项顺序 | L3 | backend/app/models/exam.py、backend/alembic/versions/012_add_shuffle_options_to_exams.py、backend/app/schemas/exam.py、backend/app/api/v1/exams.py、backend/app/api/v1/questions.py、frontend/src/types/index.ts、frontend/src/pages/ExamList.vue、PracticeConfig.vue、PracticeSession.vue、ExamDetail.vue、docs/* | 后端 compileall：通过；前端 type-check：通过；alembic heads=012；shuffle 单元断言 7 项通过 | 手工验证：创建试卷勾选打乱后 GET /exams/{id}/questions 选项顺序变化且判分正确；练习模式勾选后 /questions/practice?shuffle_options=true 选项打乱 | 回顾页（AttemptDetail）仍显示题库原始顺序（未做快照）；需重启后端执行迁移 012 |
| 2026-08-06 | 考试列表创建者显示修复：ExamOut 新增 creator_name（Exam.creator relationship），共享试卷表创建者列显示用户名而非用户编号 | L2 | backend/app/models/exam.py、backend/app/schemas/exam.py、backend/app/api/v1/exams.py、frontend/src/types/index.ts、frontend/src/pages/ExamList.vue、ExamDetail.vue、docs/* | 后端 compileall：通过；前端 type-check：通过 | 手工验证：共享试卷列表创建者列显示用户名 | 无 |
| 2026-08-06 | 创建试卷题数保护 + 官方试卷成绩查看：创建对话框按题型显示题库可用题数、超限红色警告并禁止创建（后端原有 400 校验兜底）；官方试卷段新增「成绩」按钮（管理员）弹窗展示参与人数/平均分/全员排名 | L2 | frontend/src/pages/ExamList.vue、docs/* | 前端 type-check：通过；后端 compileall：通过（后端未改动，回归确认） | 手工验证：题库不足题数时前端即时拦截且提交后端 400 兜底；管理员点击官方试卷「成绩」查看全员排名 | 无 |
| 2026-08-06 | 导出接口 500 修复 + 导出按钮移入成绩弹窗：`export_exam_results` 误用 `a.answers not in accuracy_by_user`（dict 不可哈希触发 TypeError），改为 `a.user_id not in accuracy_by_user`；官方试卷操作列移除「导出成绩」按钮，移至「成绩」弹窗 footer | L2 | backend/app/api/v1/exams.py、frontend/src/pages/ExamList.vue、docs/* | 后端 compileall：通过；前端 type-check：通过；API 实测 GET /exams/10/export 返回 200 且 CSV 内容正确 | 手工验证：成绩弹窗内导出 CSV 下载正常；操作列按钮布局正常 | 无 |

### 变更记录

- **2026-12-12** 复核统计面板的前端请求、旧版及事实表聚合、缓存和索引。只读核验本机数据库版本及统计开关，登记 [Q154～Q158](FutureImprovements.md#新增待解决问题)。本次为分析与文档记录，性能验收待代表性数据压测。

| 2026-09-13 | OPT-06 自动组卷均衡随机与预览 | L3 | `backend/app/api/v1/exams.py`、`backend/app/schemas/exam.py`、`frontend/src/pages/ExamList.vue`、`backend/tests/test_exam_composition.py`、`scripts/smoke-api.py` | 后端剪枝搜索、100 分/库存校验、`composition_token` 预览确认；前端预览表格与重新随机 | AC-OPT06-1/2/3/4 已由单元测试、构建和 smoke 覆盖；AC-OPT06-5/6 待补 token 边界与库存并发验收 | 大库存极端分值组合仍需性能基线；浏览器人工验收待执行 |
| 2026-09-14 | OPT-01/F5 选择题答案完整性校验 | L3 | `backend/app/services/answers.py`、`backend/app/api/v1/questions.py`、`scripts/audit_question_integrity.py`、`backend/tests/test_answers.py`、docs/* | `compileall`：通过；后端 unittest 41 项：通过；Docker backend 重建与 API smoke：通过；创建/编辑非法答案实测 400 结构化错误；审计运行库阻断问题 0、warning 47 | AC-FIX-20/21 已由共享函数、单元测试和 CRUD 实测覆盖；AC-FIX-22 已输出只读审计报告，需管理员确认 warning 处置后归档 | 审计发现 47 条旧客户端逗号选项 warning，未自动修改存量题；导入 multipart 预览/最终导入浏览器验收待补 |
| 2026-09-14 | OPT-11/OPT-13 Docker 运行验收与回填 | L3 | `scripts/backfill_answer_facts.py`、`scripts/verify_answer_facts.py`、`backend/app/services/statistics_facts.py`、`backend/alembic/versions/027_answer_fact_content_snapshot.py`、`docs/*` | Alembic `027 (head)`；answer_facts 当前 1,302 条，覆盖 568 exam + 470 practice rows，旧新统计 1,302 answered items/539 questions 全指标一致；facts 开关 canary 双开后 API smoke 通过；统计 100 路并发全 200（P95 0.80s）；上传直连/代理超限均 413，伪造 MIME/损坏 XLSX 422，ZIP 炸弹/100,001 行 CSV 413；后端 56 项 unittest（兼容开关关闭）通过、compileall/脚本 py_compile 通过 | AC-OPT11-1/2/3、AC-OPT13-1/2/3；回填脚本改为 ID 分页和派生列 upsert，旧无快照练习可重建且重复运行幂等；题干快照保持历史一致 | 本地 canary 已开启两个 facts 开关；生产需先在副本回填并对账再切读；浏览器人工验收和生产并发上传内存峰值仍待执行 |
| 2026-09-15 | 第五轮 AUD5 施工（见上方任务记录首行） | L3 | `scripts/seed_parity_fixture.py`、`scripts/verify_answer_facts.py`、`backend/app/api/v1/analysis.py`、`backend/alembic/versions/024_unique_attempt_per_session.py`、`backend/tests/*`、`frontend/src/utils/multipleChoice.{ts,test.ts}`、`frontend/src/pages/ExamDetail.vue`、`.github/workflows/quality-gates.yml`、docs/* | `scripts/seed_parity_fixture.py` 现在默认拒绝执行：需同时满足 `--allow-reset` 与数据库名/Schema 隔离标识（校验在 DML 之前，拒绝退出码 3、目标库零写入），CI `backend` job 数据库名改为 `exam_system_ci`；`verify_answer_facts.py` 的 `_shape()` 限制 key 数与深度、`failed_scopes` 有上限并给出精确 `distinct_failed_scopes`/`failed_scopes_truncated` 与 `report_bounds`；`analysis.py` 的 `recent_submissions` 两条读路径改为先观察再经 `UserNames` 解析，`user_id` 统一按不可变快照优先、排序补 `id DESC` 决胜；迁移 024 报错信息补上"只置空 session_id、不删除/不合并成绩"的无损裁决指引；多选全选/清除/归一化/错选高亮抽到 `frontend/src/utils/multipleChoice.ts` 并补 18 项 Vitest | AUD5-01/03/04/05/06 关闭，AUD5-07 部分关闭；AUD5-02 未施工，AC14～15 未通过；新增 Q30/Q31 |
| 2026-09-15 | 重复 Attempt 迁移恢复改为无损裁决：不再把两条成绩求和合并后删除冗余行，改为把冗余行 `session_id` 置 `NULL`（该列可空、唯一索引为部分索引），保留两条 Attempt 与原始分数/答案/快照/时间 | L2 | `backend/tests/test_postgres_migration_lanes.py`、`backend/alembic/versions/024_unique_attempt_per_session.py`、`docs/*` | 隔离 PostgreSQL `test_postgres_*` `Ran 9 tests, OK`；测试逐列比较裁决前后两条历史记录（除 `session_id` 外无差异），断言恰一条保留关联、分数和仍为 165、可升级 head | AC-REV4-21、AUD5-03、Q21 | 禁止在生产迁移脚本中自动删除或合并 Attempt；人工裁决必须在隔离副本演练后进行 |
| 日期 | 变更内容 |
|------|---------|
| 2026-09-22 | 验收证据归档（**纯文档 + 仓库外归档，不改变发布判定**）：把 S3-0/S3-4 的现场证据从 `/tmp/epcs-s34/`、`release-reports/` 与 Windows `%TEMP%` 抢救到持久目录 `~/acceptance-archive/exam-system/2026-09-22-S3-0-S3-4/`（约 144 KB），避免 `/tmp` 重启即失。归档内容：新包 manifest（`4b49a99`）与失效的旧包清单、包级演练日志（`PASSED in 10s`）、S3-4 探针报告原文（`passed=true`、`attempts: 3`）、成功分支的宿主机 `ss` 采样（85 样本）与外部观察点日志（190 样本，探针期连续约 17 秒不可达）、首跑失败分支的日志与端口采样、全部可复现脚本，外加 `README.md`（逐文件说明 / 对应提交 / 关键结论 / 签字前仍缺项）与 `repo-state.txt`（归档时刻 git 与镜像快照）。`R11S3AcceptancePlan.md` §8.4 与 §9.5 已指向该归档路径，并注明**权威记录仍是仓库文档**、归档目录在仓库之外不进入版本控制。未触碰任何代码、脚本、Compose 或迁移，`4b49a99` 导出的包继续有效。 |
| 2026-09-22 | 重出不可变包并在其上跑通 **S3-4 成功分支**（**AC-R11-09-g 判定通过；不改变整体发布判定**）：在修复提交 `4b49a99` 上重跑 `./scripts/export-images.sh`（manifest 记 `build_commit=4b49a99…`、`worktree_dirty=false`、`production_candidate=true`、4 个 artifact SHA-256 全通过）→ `docker compose down`（**不带 `-v`**，pgdata 卷保留）→ `./scripts/verify_release_package.sh` 得 `[pkg-verify] PASSED in 10s`。容器内实测新镜像**已含修复**：`grep -n 'READY_WAIT_SECONDS = ' /app/scripts/release_check.py` → `148:READY_WAIT_SECONDS = 60`（重出包前为 `NOT_PRESENT_IN_IMAGE`）。随后 `bash scripts/release.sh --phase service` **退出码 0**、探针 `passed=true`、日志走到 `service probe passed - opening the LAN entry...` 并恢复 LAN 入口；四个步骤全部 ok（`api_reachable` 401 且 **`attempts: 3`**、`probe_login` 200、`probe_identity` 绑定 `4b49a99…` 且库 `exam_system`/revision `030`、`probe_read_only` 三项只读检查且 `write_requests: 0`）。流量门禁顺序经宿主机 `ss` 采样（0.2s，85 样本）与**外部观察点**（Windows 宿主 curl，0.5s）双向取证：前端先黑 → 仅 `127.0.0.1:8000` → 探针期双端口**连续约 17 秒不可达**（21:17:44→21:18:01）→ 恢复默认绑定与前端。`attempts: 3` 即 Q50 修复在生产路径上生效的直接证据。完整记录见 `R11S3AcceptancePlan.md` §9。 |
| 2026-09-22 | S3-4 首跑暴露的发布车道两处缺陷**已修复**（**不改变发布判定**；已建档为需求池 **Q49、Q50**）：① `scripts/release.sh` 在参数解析后把 `REPORT_DIR` 归一化为**绝对路径**（`case "$REPORT_DIR" in /*) ;; *) REPORT_DIR="$PROJECT_ROOT/$REPORT_DIR" ;; esac`，见 `:84`），因为 Compose 只把以 `.` 或 `/` 开头的挂载源当作 bind mount，裸相对名会被当成未声明的具名卷 ⇒ `invalid compose project`；与 `release.ps1` 的 `Join-Path $ProjectRoot` 对齐，`--report-dir` 传相对路径同样归一化，**默认目录名与 compose 默认值均未改动**。② `scripts/release_check.py` 的 `api_reachable` 新增**有界就绪等待**：`READY_WAIT_SECONDS=60`、`READY_POLL_INTERVAL_SECONDS=1`，只在**传输层**失败时重试，一旦拿到 HTTP 响应立即按原判据判定（可达的 API 仍必须回 **401**，`5xx`/`404` 不重试），新增 CLI `--wait-ready-seconds`（默认 60、`0` 关闭、负数拒绝），报告记 `attempts`；`release.sh` 不传该参数，靠默认值生效 ⇒ bash 与 PowerShell 两条车道自动一致。新增 6 项用例（`test_runner_hands_compose_an_absolute_reports_dir` + `ReadyWaitTests` 5 项），WSL 门禁升至 pytest **244 passed / 23 skipped / 97 subtests**、unittest **263 OK（21 skipped）**、`ruff check app tests ../scripts` 与 `compileall app` 全绿。⚠️ `release_check.py` 被 `backend/Dockerfile:23` 烧进 backend 镜像且 `release-check` 服务只挂载 `/reports`（不挂 `./scripts`，实测镜像内 `grep READY_WAIT_SECONDS` → `NOT_PRESENT_IN_IMAGE`），**必须重新出包才会在容器内生效**；因此 `f21e2bd` 的包不得用于 S3-4 成功分支取证或作为 S3-1 最终候选。完整记录见 `R11S3AcceptancePlan.md` §8.5。 |
| 2026-09-22 | S3-4（灰度与回滚）首跑：**取到失败分支与探针期 LAN 不可达证据，成功分支未取到，判定未完成**。实测流量门禁四步顺序与实现一致（`0.0.0.0:8000+4074` → 5a 前端先黑 → 5b 只剩 `127.0.0.1:8000` → 失败后双端口全无监听）；外部观察点（Windows 主机侧）记录到探针期 8000/4074 双端口**连续 65 秒不可达**；失败分支退出码 1、backend/frontend 停止、db 保持 healthy、`--rm` 容器无残留，且日志中不出现 `opening the LAN entry`。同时发现发布车道两个可复现缺陷：① `release.sh:41/81` 把裸相对名 `release-reports` 交给 `docker-compose.yml:105` 的 `RELEASE_REPORTS_DIR`，被 Compose 当成未声明的具名卷 ⇒ `invalid compose project`，**WSL/Linux 侧 `--phase service` 与 `--phase database` 均无法启动 release-check**（PowerShell 版无此问题；临时绕过用 `--report-dir <绝对路径>`）；② runner 在 `compose up -d --no-build backend` 后**不等待就绪**即执行探针，实测 backend 冷启动需先跑一轮 `uv run` 依赖解析、uvicorn 约 13 秒才绑定（同机暖启动仅 2 秒）⇒ `api_reachable` 偶发 `Connection refused` 导致 FAIL-STOP，属不稳定门禁。另修正本文档 §3 S3-4 的命令为 `bash scripts/release.sh`（原 `./scripts/release.sh` 因文件为 `100644` 会 `Permission denied`）。完整记录见 `R11S3AcceptancePlan.md` §8。**不改变发布判定**（①② 已于同日修复，见上一条 2026-09-22 修复行；本行保留当时发现的原始行号与现象）。 |
| 2026-09-22 | 前端依赖安装在 WSL 侧的约束与残留清理（**不改变发布判定**）：`frontend/.npmrc` 增加 `node-linker=hoisted`，使 pnpm 在 WSL 的 ext4 工作区上不再产出会挂住 `vite`/`vitest` 依赖解析的符号链接树（该修复见提交 `ba77c4a`）；配套把切换时人工改名留下的 `frontend/node_modules_bak/` 加入 `frontend/.gitignore`，避免依赖残留进入版本控制。本提交仅含 `.gitignore` 与文档，未触碰 `backend/`、`frontend/src/`、发布脚本、Compose 与迁移，S3-0 于 `f21e2bd` 导出的不可变包继续有效。证据：`git ls-files frontend/node_modules_bak` 为空、规则生效后 `git status` 不再出现该目录、`git diff --check` 通过。 |
| 2026-09-21 | 新增 `R11S3AcceptancePlan.md`：把 R11-S3 外部验收拆成 S3-0～S3-5 六个阶段（候选冻结与包生成、隔离副本迁移与恢复、Chromium 核心链与 Edge/Chrome 安装版 smoke、混合容量、灰度与回滚、签字归档），逐项列出前置条件、可执行命令、产出物与验收判据，并登记三个必须先解决的工程缺口——① `export-images.ps1`/`verify_release_package.ps1` 只有 PowerShell 实现，WSL 侧无法独立生成与演练不可变包；② `frontend/e2e/` 仅有 `smoke.spec.ts`，核心业务链用例缺失（Q27）；③ 尚无线上 014 备份副本。计划不改变发布判定，冻结项维持不变。 |
| 2026-09-21 | 补齐 WSL 侧发布链最后两个仅 PowerShell 可用的环节（**关闭 `R11S3AcceptancePlan.md` §2 工程缺口 1，不改变发布判定**）：新增 `scripts/export-images.sh` 与 `scripts/verify_release_package.sh`，与 `.ps1` 版本逐条对齐（默认拒绝脏工作树、`--no-archive` 记 `production_blockers` 且 `production_candidate=false`、构建后重读 backend+frontend 两个镜像的 baked commit 并与 HEAD 比对、frontend tar 用 manifest 记录的 tag），并委托同一个 `scripts/verify_release_manifest.py` 判定——没有第二套更宽松的 Schema。bash 导出器额外对生产候选 manifest 做自检（不通过即 `FAIL-STOP`）；演练脚本在 `docker rmi` 前检测运行中容器占用并提示先 `docker compose down`（不带 `-v`，保留 pgdata 卷）。踩坑：Git Bash 的 MSYS 会改写传给原生解释器的 POSIX 绝对路径，两条脚本统一改传项目内相对路径。新增静态 pin + 动态车道 `BashExportLaneDynamicTests`（假 git/docker/python3 真实执行导出脚本，覆盖干净树成功、脏树提前拒绝不留半成品、dirty+no-archive 记两个 blocker 被子校验器拒绝、陈旧 frontend 在 `docker save` 前被拒、`--no-build` 不构建但双镜像都验）。WSL 门禁：pytest 238 passed / 23 skipped / 97 subtests，unittest 257 项 OK（21 skipped），`ruff check app tests ../scripts` 与 `compileall app` 全绿。同步更新 `docs/DEVELOPMENT.md`、`README.md`、`R11S3AcceptancePlan.md`、`FutureImprovements.md`。 |
| 2026-09-21 | 修复发布链 bash 动态车道在 POSIX 下的假阳性（**仅测试改动，不改变发布判定**）：`backend/tests/test_release_runner.py` 的 `_write_sh()` 未给假 `docker`/`python3` shim 加可执行位，POSIX 下 bash 会跳过不可执行的 PATH 条目并静默回退到系统真实 docker，导致 `BashRunnerDynamicTests` 四个用例（happy path / database 失败 / service 失败 / service-only 且前端已运行）必然失败；另有两处 `env["PATH"].split(";")` 使用 Windows 分隔符，改为 `os.pathsep`。`scripts/release.sh`、`release.ps1`、`verify_release_manifest.py` 等生产逻辑零改动。对照实验（手工 `chmod 755` 后重跑同一流程）：RC=0、记录 16 次 docker 调用、完整走完 stop→backup→无 build→database→service probe→开 LAN 入口。WSL 门禁：pytest 227 passed / 23 skipped / 93 subtests，unittest 246 项 OK（21 skipped），`ruff` 与 `compileall` 全绿，前端 `vue-tsc -b --noEmit` 退出 0、Vitest 89 项通过；与 Windows 基线（235/15/95）的差值全部来自 8 个 PowerShell 车道按设计跳过。R11-S3 外部验收仍是唯一剩余阻断。 |
| 2026-09-16 | 完成第十一轮 R11-S0～S2 施工：两个生产 runner 删除全部构建路径（`-SkipBuild`/`SKIP_BUILD` 移除，旧 `--skip-build` 显式退出 2），只接受 manifest 指定的已 load 镜像——从 `backend_image`/`frontend_image` 解析 tag 导出 `RELEASE_IMAGE_TAG`，`docker image inspect {{.Id}}` 与镜像内 baked commit 双重比对，`up --no-build` + `run --pull never` 贯穿，身份不符零 `compose stop`/`compose run`；`verify_release_manifest.py` 重写为版本化 Schema v1（固定 required artifacts/路径安全/production candidate/backend+frontend 双身份/全量 SHA-256），并被 Windows runner、Linux runner 与包级 drill 共用；`export-images.ps1` 写 frontend 身份、`-NoArchive` 记非生产、`-NoBuild` 验双镜像、构建后重新核验；包级演练实际 load 并核验两份真实 tar；compose backend 端口可绑回环，service 分支先停 frontend、探针后切流；新增 PowerShell 动态故障注入车道与 bash 身份错配反向测试（unittest 242 OK/13 skip）。剩余阻断收敛为 R11-S3 外部验收。 |
| 2026-09-16 | 完成第十一轮发布不可变性审查并新增 `Review11AuditReport.md`：确认 R10 写前 baked commit guard 和当前真实包有效，但默认非 SkipBuild runner 会在校验后用目标机源码重建、且构建后不再比对 manifest image ID，错误内容仍可重标正确 commit 后进入 database phase；新增 Q45～Q48，撤回“只剩 R10-S3”的判断。完成 R11-S0～S2 前不得用于线上 014 升级。 |
| 2026-09-16 | 完成第十轮发布产物完整性审查并新增 `Review10AuditReport.md`：确认 R9 只读 service probe 与单镜像设计可以保留，但 database phase 在 Alembic/回填前不核验 baked commit，manifest/package 未被 runner 强制消费，runner 外置路径与 frontend 流量门禁未闭环；新增 Q41～Q44，撤回“只剩 R9-S3”的判断。完成 R10-S0～S2 前不得用于线上 014 升级，发布稳定后再开始 AI 接入。 |
| 2026-09-16 | 完成第十轮 R10-S0～S2 施工：`release_check` 两 phase 共用写前 baked commit guard（错配/development/非 40-hex 在任何数据库访问前 exit 3）；新增 `scripts/verify_release_manifest.py`，export 拒绝脏工作树、`-NoBuild` 校验镜像 commit，runner 强制消费 manifest 并核对 image ID/baked commit；两 runner 统一 package/manifest/report 参数，service 探针通过前不启动 frontend；probe 增加截断/管理员/health/banks 语义断言；`verify_release_image.py` 补 baked commit 检查；新增/更新契约与动态 shim 测试（unittest 218 OK/13 跳过）。剩余阻断收敛为 R10-S3 外部验收，AI 接入继续冻结。 |
| 2026-09-16 | 完成第九轮发布安全审查并新增 `Review9AuditReport.md`：保留 R8 的 014 database phase、镜像工具集与 Q31 SQL 下推成果；新增 Q37～Q40，撤回“仅剩 R8-S3”的发布判断。生产 service smoke、离线包 release-check 镜像、实例身份/fail-stop/commit-digest 闭环完成前不得用于线上 014 升级；Edge/Chrome 为本次支持范围，Firefox/WebKit 与完整 CI 继续后移。 |
| 2026-09-03 | 修复兼容旧客户端的 `GET /exams/{id}/questions` 答案泄露：仍返回随机题目、选项和分值，但答案与解析统一脱敏；API smoke 新增对应断言。 |
| 2026-09-03 | 完成一次跨模块逻辑审计与验收修复：统一未认证响应为 401，修复 JSON 标签筛选、导入归属/分值/预览、自动试卷返回值、密码重置和错题并发 upsert；新增考试会话与 013 迁移，服务端冻结题目/答案/解析/分值快照并按 session 校验交卷，历史详情与 CSV 优先读取快照；练习记录改为服务端判分；前端同步 session、服务端倒计时、结果回填、路由认证和知识补充状态；补充 API smoke 与辅助脚本契约适配，并完成开发文档、需求进度和风险归口。 |
| 2026-09-08 | 新增通知与公告闭环：知识补充提交自动通知管理员，采纳/驳回通知提交用户并保存审批意见；新增个人通知、全局公告、公告已读状态、顶部通知中心和管理员公告页；迁移 015；审批增加并发防重复处理，通知中心“全部已读”覆盖当前有效公告。 |
| 2026-09-09 | 用户忘记密码申请接入管理员站内通知；题库新增 `sort_order`/`is_default`、迁移 016 和 `PUT /banks/settings`，管理员可调整题库顺序/默认题库；练习、背题、组卷、看板、错题、排行和学情分析页面统一读取默认题库，筛选器仍支持清空为全部题库。 |
| 2026-08-22 | 错题重练模式同步知识补充能力：`Wrongs.vue` 重练流程在每题即时反馈（答完）后展示解析（MdPreview）与知识补充入口（SupplementSubmit 按 `currentRetryQuestion.id` 加 key，切换题目重置编辑器状态），与练习/考试/背题模式行为一致；无后端改动 |
| 2026-08-22 | 修复生成易错题题库为空壳：`POST /analysis/generate-bank` 创建题库后（flush 取 id）将选中题目按 type/content/options/answer/score/explanation/tags 完整复制进新题库，原题库数据不变；`source_config.question_ids` 保留来源题目 ID 供追溯 |
| 2026-08-22 | 修复多选题答案被 `str()` 破坏导致误判：`GET /attempts/{id}` 历史详情、`GET /exams/{id}/export` CSV 正确率统计、`POST /exams/{id}/submit` 响应中的 `user_answer` 展示文本统一调整——判分一律传原始值（多选为数组），展示序列化为 `", ".join`；前端 AttemptDetail 的 `getArrAnswer` 本就兼容逗号分隔 |
| 2026-08-22 | `POST /exams` 新增 sections 题型唯一性校验（重复 `question_type` 返回 400）：此前判分端点按题型建 dict 取每题分值，同类型多 section 时仅最后一个分值生效，实际总分≠配置总分 100 |
| 2026-08-22 | `/analysis/dashboard` 活跃用户口径修复：带 bank_id 筛选时练习侧补齐与考试侧一致的 `has_match` 守卫，未命中筛选题库的练习记录不再把用户计入 active_users |
| 2026-08-06 | 创建试卷题数保护：创建对话框实时显示所选题库各题型可用题数（GET /questions 的 X-Total-Count），配置题数超限时输入框红框 + 红色警告并禁止创建；后端 `create_exam` 题数不足 400 校验保持兜底 |
| 2026-08-06 | 官方试卷成绩查看：组卷列表官方试卷段新增「成绩」按钮（仅管理员），弹窗展示参与人数、平均分与全员成绩排名（复用 GET /exams/{id}/rankings） |
| 2026-08-06 | 导出成绩按钮移入「成绩」弹窗 footer；修复 `GET /exams/{id}/export` 对有提交记录的考试导出时 500（`a.answers not in accuracy_by_user` 对 dict 哈希触发 TypeError，改为按 `user_id` 判断） |
| 2026-08-06 | backup/restore 脚本修复：PowerShell 参数名 `$Host` 与只读变量冲突导致脚本无法运行，改为 `-DbHost`（含 .ps1 脚本与开发文档同步） |
| 2026-08-06 | 备份文件不再纳入版本控制：`.gitignore` 新增 `backup_*.sql`（备份含用户数据且为带时间戳的运行时产物，交付方式为拷贝而非 git 跟踪） |
| 2026-06-02 | 个人看板按题库划分统计：上排全局概览卡片 + 下方题库筛选 + 选中题库统计卡片 + 各题型正确率 + 最近成绩 |
| 2026-06-02 | 排行榜总分/平均分/正确率支持 `bank_id` 筛选题库；贡献榜和练习题数榜保持全局统计 |
| 2026-06-02 | 错题本新增按题库筛选功能 |
| 2026-05-28 | 排行榜区分多类型：新增总分/平均分/正确率/贡献榜/练习次数 5 种排行榜 tab，后端统一 GET /pk/rankings?type=xxx；正确率改为练习+考试合并计算，最低10题门槛；所有榜单限10人；正确率互换算 |
| 2026-05-29 | 引入 md-editor-v3，知识补充和解析全面支持 Markdown 格式 |
| 2026-06-01 | 知识补充支持用户编辑已有补充重新提交（后端 POST 改写为 upsert + 新增 GET my-supplement 接口）；管理审批页一键采纳不再弹编辑框，新增查看补充预览对话框 |
| 2026-05-28 | 后端健康页 startup_time 改为北京时间（`datetime.fromtimestamp + tz=UTC+8`） |
| 2026-05-28 | 首页系统资源开放给所有用户（移除后端 `if admin` 门控 + 前端 `v-if="isAdmin"`） |
| 2026-05-28 | 首页布局加宽（1000px→1400px）+ 导航行改用 CSS grid 自适应 + 学情分析加入导航行 + 系统资源/技术栈卡片等高对齐 |
| 2026-05-28 | 全页面布局响应式改造：ExamDetail/AttemptDetail/Wrongs max-width 加宽至 1400px + padding；PracticeConfig/BrowseConfig/PracticeSession/BrowseSession 改用 `min(px, calc(100% - 32px))`；Login 固定 `width:400px` 改为 `min(400px, calc(100% - 32px))`；BrowseConfig 新增 `<style scoped>` |
| 2026-05-28 | 补齐剩余页面响应式容器：Rankings + 8个 admin 页面 + ExamList + BrowseSession/PracticeSession 主布局统一 max-width: 1400px |
| 2026-05-27 | 修复迁移 010 down_revision（009_drop_difficulty_from_questions→009）+ 分析排序（worst_questions 升序、most_wrong_questions 降序） |
| 2026-05-27 | 错题重练页面样式统一（侧边栏题号网格+选项点击即时反馈，与练习/背题模式风格一致） |
| 2026-05-27 | 错题本翻页 + 返回修复 + 一键移除已掌握 |
| 2026-05-27 | unique_users_wrong 同源计算 |
| 2026-05-27 | 练习改为每题作答即提交，移除离开自动提交 |
| 2026-06-01 | 统计口径修复：排行榜练习题数仅统计自由练习题数；正确率榜、个人看板各题型、生成易错题合并考试与练习已作答题；管理员数据看板改为答题题数口径 |
| 2026-05-20 | 登录注册页面修复，bcrypt 版本锁定 |
| 2026-05-20 | 管理员功能（题库管理 + CSV/Excel 导入 + exam_name） |
| 2026-05-21 | ExamDetail 交卷后结果回顾页面重写 |
| 2026-05-22 | 新增 duration_minutes 字段及数据库迁移 |
| 2026-05-22 | 左侧导航实时同步答题状态，交卷后才显示正确/错误 |
| 2026-05-22 | 重构：题库与试卷分离，试卷由 sections 定义组成规则，答题时自动从题库按题型随机抽题；左侧导航按题型分组 |
| 2026-05-22 | 权限控制：试卷区分官方/个人，管理员控制可见性 |
| 2026-05-22 | 个人看板增强：平均分、最高分、各题型正确率进度条 |
| 2026-05-22 | 新增自由练习模式：按题型筛选 + 顺序/乱序 + 逐题作答即时反馈 + 总结页 |
| 2026-05-22 | 引入题库概念：QuestionBank 模型，题目/组卷归属题库，管理流程先选库再管题 |
| 2026-05-22 | 管理员用户管理：用户列表、创建用户（含管理员）、修改角色、删除用户 |
| 2026-05-22 | 题库导入增强：支持 TXT 文件（key=value 格式）；新增列映射功能（前端预览文件头 + 下拉映射 + 后端 column_mapping 参数）；所有导入文件类型加格式提示 + 下载样例；新增 /questions/import/preview 预览接口 |
| 2026-05-22 | 新增学情分析模块：GET /analysis/dashboard 分析仪表盘、GET /analysis/questions 每题分析、POST /analysis/generate-bank 生成易错题题库；前端新增 /analysis 页面，主导航新增"学情分析"；QuestionBank 新增 source_config JSON 字段 |
| 2026-05-22 | 学情分析对所有用户可见（移至主导航），生成易错题集仅管理员可见；生成时自动命名 `{原题库名}易错题集` |
| 2026-05-22 | 自由练习错题记录：POST /analysis/record-practice-mistakes，练习完成时自动将错题写入 Wrong 表 |
| 2026-05-24 | 文档体系优化：统一 README/开发文档/需求文档职责，修正快速启动端口与自动建表说明，补充待验收与任务记录模板 |
| 2026-05-24 | 修复权限与判分一致性：读取型业务接口补充登录校验，用户私有数据限制本人或管理员访问；抽取统一答案判定逻辑，多选题按集合比较；手动题目 CRUD 支持 bank_id |
| 2026-05-24 | 导入与统计稳定性优化：题目导入校验 bank_id、column_mapping、必填字段、题型、difficulty/options；学情分析错题次数按 wrong_count 累加；启动迁移失败记录日志 |
| 2026-05-24 | 新增 `docs/requirements/FutureImprovements.md`，沉淀后端 smoke test、Alembic 迁移、权限语义、导出、导入预校验、错题闭环、历史记录、备份恢复等后续需求 |
| 2026-05-24 | 新增 `scripts/smoke-api.py` 后端 smoke 脚本，覆盖登录、建题库、建题、建卷、抽题、提交、错题、排行榜、权限和多选顺序无关判分 |
| 2026-05-24 | 引入 Alembic 版本化数据库迁移：初始化 `alembic/` 目录，创建基线迁移 `001_initial_schema.py`，移除 `main.py` 的 `_migrate()` 启动兼容迁移，文档同步更新 |
| 2026-05-24 | 考试结果导出：新增 `GET /exams/{exam_id}/export` CSV 导出接口，管理员可在组卷列表和答题结果页导出成绩 |
| 2026-05-24 | 题库导入预校验报告：扩展 preview 接口支持 column_mapping 返回逐行校验结果；import 跳过无效行；前端新增预校验按钮和错误行展示 |
| 2026-05-24 | 错题重练闭环增强：Wrong 模型新增 streak/mastered；新增 retry-submit 端点；考试提交/练习错题均更新连续答对和掌握状态；前端展示错误次数/掌握状态并支持逐题重练 |
| 2026-05-25 | 重构知识补充组件：删除旧 KnowledgeSupplement.vue，新建共享 SupplementSubmit.vue；重写 AdminSupplements.vue（三栏 tabs+编辑采纳对话框）；后端移除 GET 列表端点，审批时写入 question.explanation；首页增加背题模式入口 |
| 2026-05-25 | P2-1 试卷分享与发布机制：Exam 模型新增 visibility 字段，用户可分享个人试卷，管理员可设为官方，列表与权限按可见性过滤 |
| 2026-05-25 | P2-2 管理员数据看板：新增 admin-dashboard 接口，前端数据看板页面含用户活跃/题库使用/题型正确率/最近提交 |
| 2026-05-25 | P2-3 管理员部署健康页：/about 按角色过滤系统资源，新增 /about/health 健康探测接口，前端健康页，首页系统资源仅管理员可见 |
| 2026-05-25 | 答案解析与题目评论：Question 模型新增 explanation 字段；新建 question_comments 表；评论 API；管理端编辑题目支持解析；考试交卷 / 练习答完 / 历史详情展示解析 + 评论区 |
| 2026-05-25 | 重构：移除评论功能，改为知识补充；新增背题模式；组卷练习→考试模式，自由练习→练习模式；新增知识补充 API + 管理员审批页 |
| 2026-05-25 | 重构知识补充组件：删除旧 KnowledgeSupplement.vue，新建共享 SupplementSubmit.vue；重写 AdminSupplements.vue（三栏 tabs+编辑采纳对话框）；后端移除 GET 列表端点，审批时写入 question.explanation；首页增加背题模式入口 |
| 2026-05-26 | 导入答案格式兼容：支持选项字母答案（A/B/C）自动转为选项内容，支持判断题 √/× 自动转为"正确"/"错误" |
| 2026-05-26 | 题库翻页与搜索：后端 search 参数模糊匹配题干，前端搜索框 + el-pagination |
| 2026-05-26 | 导入错误处理增强：捕获 DataError 返回具体数据库错误信息 |
| 2026-05-26 | 导入跳过行修复（preview 缺 skip_rows 参数）+ 前端预览 null.trim 保护（标题行场景）+ AUTO_MAP 补充 `题目内容→content` + 下载样例 URL 修复 + `gen_xlsx.py` 移除 difficulty 列对齐修复 |
| 2026-05-26 | 导入兼容：`_normalize_answer()` 选项字母（A/B/C）转选项内容，√/× 转正确/错误 |
| 2026-05-26 | 题库翻页与搜索：search 参数模糊匹配题干，前端 el-pagination（20/50/100） |
| 2026-05-26 | DataError 错误增强：显示具体表名和列名 |
| 2026-05-26 | 迁移脚本统一：删除 build-migration-package.ps1，重写 export-images.ps1（build + save + archive，备份移至 backup.ps1） |
| 2026-05-26 | 修复 `_normalize_answer` multiple 正则过于宽松 + DataError 输出完整 SQL + Alembic 009 清理 difficulty 列 |
| 2026-05-26 | CSV 编码兼容：`_decode_text()` 支持 UTF-8-SIG/UTF-8/GBK/GB2312，替代 `raw.decode("utf-8-sig")` |
| 2026-05-26 | 复选题JSON答案比较/高亮/显示 修复 + CSV分离器/映射增强 + XLSX日志增强 |
| 2026-05-26 | 自由练习默认全部题目：滑块初始值=题库总数 |
| 2026-05-27 | 题目去重：后端 POST /questions/deduplicate 查找同题库内相同题干并批量删除；前端「去重」按钮 + 预览对话框 + 确认执行 |
| 2026-05-27 | XLSX 导入防御增强：导入阶段统一单元格文本化，忽略空表头列并跳过空数据行，降低 Excel 数字/日期单元格导致服务器 500 的风险 |
| 2026-05-27 | 修复practice/browse 422错误，默认全量题目：后端limit上限提升至10000，list_questions增加types筛选；前端练习/背题模式动态按题型统计题数、滑块自动拉满 |
| 2026-05-28 | 完善注册机制：后端新增用户名密码相同校验；错误信息改为中文；前端http.ts 422解析Pydantic字段错误展示具体原因 |
| 2026-05-28 | 左侧栏滚动+交卷按钮位置+错题本清空+错题记录优化 |
| 2026-05-28 | 判断题答案归一 + 答案显示选项字母前缀 |
| 2026-05-28 | 主题切换（白天/黑夜/护眼） |
| 2026-05-28 | 登录错误中文区分 + 非法访问检测 + 暗色适配修复 |
| 2026-05-27 | 修复迁移 010 down_revision 错误（指向 009_drop_difficulty_from_questions→009）+ 学情分析排序修复（worst_questions 升序、most_wrong_questions 降序） |
| 2026-05-28 | 试卷删除与重命名 |
| 2026-05-28 | 前端中文本地化（题型映射/角色状态/ID→编号/格式提示） |
| 2026-05-28 | 方向键切换题目（5 个答题/浏览/考试/重练页面） |
| 2026-05-28 | 暗色模式左侧题号列表修复（考试/练习/浏览） |
| 2026-05-28 | 取消默认题库自动创建 |
| 2026-05-28 | Q1 导入异常确认解决（多层防御已覆盖，无法复现） |

---

## 9. 已归档优化任务

以下为从 `docs/requirements/FutureImprovements.md` 归档的全部已完成优化任务，共 11 项（P0×3、P1×5、P2×3）。

各任务详情（验收标准、实现记录、后续建议）见对应子节。

---

### P0-1 后端 Smoke Test 与权限回归测试
**等级**：L3｜**状态**：已完成（2026-05-24）

**实现记录**：
- 新增 `scripts/smoke-api.py`，覆盖注册、登录、建题库、建题、建卷、抽题、提交、错题、排行榜、未登录 401、跨用户看板 403、多选顺序无关判分
- AC-P0-1-1~AC-P0-1-5 全部通过

---

### P0-2 Alembic 正式迁移
**等级**：L3｜**状态**：已完成（2026-05-24）

**实现记录**：
- 初始化 `alembic/` 目录，基线迁移 `001_initial_schema.py` 覆盖全部 7 张表
- `main.py` 启动自动执行 `alembic upgrade head`
- ~~数据回填（默认题库）与 schema 迁移分离~~（已移除默认题库功能）

---

### P0-3 权限语义细化
**等级**：L3｜**状态**：已完成（2026-05-25）

**实现记录**：
- 新增 `docs/DEVELOPMENT.md` §4.0 权限访问矩阵
- 修复 `GET /exams/{exam_id}/results` 权限差距
- 审计确认全栈权限体系一致

---

### P1-1 考试结果导出
**等级**：L2｜**状态**：已完成（2026-05-24）

**实现记录**：
- `GET /exams/{exam_id}/export` CSV 导出（BOM 头保障中文不乱码）
- 前端组卷列表 + 答题结果页「导出成绩」按钮（仅管理员可见）

---

### P1-2 题库导入预校验报告
**等级**：L2｜**状态**：已完成（2026-05-24）

**实现记录**：
- preview 接口支持 `column_mapping` 逐行校验；import 跳过无效行
- 前端预校验按钮 + 错误行展示 + 有效/错误摘要

---

### P1-3 错题重练闭环增强
**等级**：L2｜**状态**：已完成（2026-05-24）

**实现记录**：
- Wrong 模型新增 streak/mastered 字段；迁移 `002_add_streak_mastered_to_wrongs.py`
- 共享函数 `update_wrong_on_correct`/`update_wrong_on_incorrect`
- 前端展示掌握状态 + 逐题重练流程

---

### P1-4 历史考试记录详情页
**等级**：L2｜**状态**：已完成（2026-05-25）

**实现记录**：
- `GET /api/v1/attempts/{attempt_id}` 接口，本人或管理员可访问
- 前端 AttemptDetail.vue，导航网格 + 单题面板 + 正误高亮
- 个人看板行点击跳转详情

---

### P1-5 备份与恢复脚本
**等级**：L3｜**状态**：已完成（2026-05-25）

**实现记录**：
- `scripts/backup.ps1` / `.sh` + `restore.ps1` / `.sh`，Docker 和本地模式
- `docs/DEVELOPMENT.md` §6.4 备份与恢复文档

---

### P2-1 试卷分享与发布机制
**等级**：L3｜**状态**：已完成（2026-05-25）

**实现记录**：
- Exam 模型 visibility 字段（private/shared/official）
- 迁移 `003_add_visibility_to_exams.py` + `004_drop_is_official_from_exams.py`
- `PATCH /exams/{exam_id}/visibility` 接口
- 前端 ExamList 三分段 + 可见性标签 + 分享/取消/设为官方按钮

---

### P2-2 管理员数据看板
**等级**：L2｜**状态**：已完成（2026-05-25）

**实现记录**：
- `GET /api/v1/analysis/admin-dashboard`（用户活跃/题库使用/题型正确率/最近提交）
- 前端 AdminDashboard.vue，路由 `/admin/dashboard`

---

### P2-3 管理员部署健康页
**等级**：L2｜**状态**：已完成（2026-05-25）

**实现记录**：
- `/about` 按角色过滤；新增 `GET /about/health`（数据库 ping + 系统资源）
- 前端 AdminHealth.vue，路由 `/admin/health`
- 首页 Home.vue 系统资源对所有登录用户开放，管理员专用资源通过 `/about/health` 提供

---

### 2026-09-13 OPT-09 大题量会话化与按需加载（阶段性交付，待修复）

- 新增 `practice_sessions` 与 Alembic 023，配置提交后由服务端固定题目 ID/题型顺序并保存筛选条件、选项随机种子、答案状态和过期时间；默认单用户 3 个活动会话、120 分钟 TTL、每页 50 题。
- 新增会话创建、元数据、按索引分页、单题判分和删除接口。创建响应不包含题目全文；练习模式提交前隐藏答案，提交后由服务端判分并返回答案/解析；背题模式分页直接返回答案。
- 练习/背题配置及答题页改用会话化接口，前端只保留全量题号元数据，当前页按需获取并预取相邻页；页请求去重与导航序号避免快速跳转时旧响应覆盖当前题。旧查询参数链接仍可兼容创建新会话。
- 复审结论：分页正文与固定顺序已经实现，但创建会话仍全量加载候选 options/answer，客户端可覆盖 event_id，PracticeAttempt/Wrong 与 session.answers 未在同一事务；状态退回待修复，对应 AC-FIX-15～19。

## 10. 附加说明
- 所有功能需局域网内可访问
- 支持多用户同时操作（PostgreSQL 事务保障并发）
- 前端仅网页访问，无需桌面客户端
- 后续新需求见 `docs/requirements/FutureImprovements.md`
- **Docker 部署访问地址**：`http://<服务器IP>:4074`
- **管理员账号**：admin；初始密码由 `.env` 的 `ADMIN_PASSWORD` 提供，首次登录必须修改
- **自动建表**：main.py lifespan 自动执行 Alembic 迁移（`alembic upgrade head`），无需手动执行脚本

---

| 2026-06-09 | 练习/背题模式单选题答案筛选支持多选：后端 `single_answer` 参数支持逗号分隔（如 `A,B,C`），前端改为 checkbox-group 多选组件 |
| 2026-06-09 | 后端 `filterParams` 返回类型改为 `Record<string, string>` 保证路由 query 兼容 |

| 2026-06-18 | Word → CSV 转换器：上传 .docx 自动解析为可编辑表格，支持编号列表/表格/键值对三种格式，导出标准 CSV 后可走现有导入流程 |

| 2026-06-22 | 前端路由守卫竞态条件修复：`beforeEach` 改为 async，admin 检查前先 await fetchMe() |
| 2026-06-22 | Word 解析器修复：全角冒号 KV 解析失效、填空正则过宽、表格 `row.index(cell)` 列错位 |
| 2026-06-22 | Attempt/Wrong/PracticeAttempt 添加外键约束 + 迁移 011_add_foreign_keys |
| 2026-06-22 | 导入题目事务修复：flush + 统一 commit，避免"有题无卷"不一致状态 |
| 2026-06-22 | 401 拦截器改用动态 import router 实现 SPA 导航，消除全页刷新 |
| 2026-06-22 | 学情分析修复：sort 死代码、N+1 查询、practice_questions 更名为 practice_items、题干截断移除、空状态修复、generateBank 重复提示移除 |
| 2026-06-22 | `AnalysisQuestion.correct_count` 改为可选字段，匹配 dashboard 响应 |
| 2026-06-22 | `update_wrong_on_correct` 未用参数标记为 `_db_session` |
| 2026-08-06 | 考试/练习模式支持打乱选项顺序：Exam 新增 shuffle_options 字段（迁移 012）；GET /exams/{id}/questions 在 exam.shuffle_options=true 时打乱单选/多选选项；GET /questions/practice 新增 shuffle_options 参数；练习配置页与创建试卷对话框新增「打乱选项顺序」开关；判分基于选项文本不受顺序影响 |
| 2026-08-06 | 考试列表创建者显示用户名：ExamOut 新增 creator_name 字段（Exam.creator relationship 解析），前端创建者列由 `#编号` 改为显示用户名 |
| 2026-09-09 | 增加自动组卷模式：仅提交题型和每题分值，后端按题库库存计算题数并确保总分100，前端提供自动/手动模式切换；自动计算结果持久化到 `exam_sections`，考试会话继续按已保存数量随机抽题 | L3 | backend/alembic/versions/019_auto_compose_exams.py、backend/app/{models/exam.py,schemas/exam.py,api/v1/exams.py}、frontend/src/{pages/ExamList.vue,types/index.ts}、scripts/smoke-api.py、docs/* | 后端 `compileall`：通过；`pnpm run type-check`：通过；Docker backend/frontend build：通过；Alembic `019 (head)`：通过；`smoke-api.py`：通过（自动组卷可行/不可行配置）；`test_historical_snapshots.py`：通过；`test_supplement.py`：通过；`test_explanation_comments.py`：通过；`git diff --check`：通过 | AC34：自动组卷只配置题型/分值，系统计算并保存题数，总分=100；无精确100分方案或库存不足时返回400；考试会话按计算题数抽题 | 自动组卷创建后若题库题目被删除导致库存不足，开始考试仍会按既有规则返回题目不足；测试数据未自动清理 |
| 2026-09-10 | 修复白天/黑夜/护眼主题的局部颜色未随主题切换：历史答题、考试答题、组卷、学情分析和题库管理页面统一使用 Element Plus 主题变量；移除已解决的 Q1 主题适配问题 | L2 | frontend/src/pages/{AttemptDetail.vue,ExamDetail.vue,ExamList.vue,admin/{Analysis.vue,Questions.vue}}、docs/* | `pnpm run type-check`：通过；`git diff --check`：通过；三种主题的浏览器逐页截图：待人工验收 | 主题切换后普通文字、状态图例、正确/错误题块、解析提示和导入辅助文字使用主题变量；白天/黑夜/护眼均无固定浅色背景残留 | 尚未在真实浏览器中逐页截图确认 Markdown 编辑器内部工具栏和代码块颜色 |
| 2026-09-10 | 修复考试交卷 JWT 失效：增加 refresh token 自动续期、JWT 原因日志、交卷答案 sessionStorage 暂存和重新登录后恢复；新增公共更新日志、BUG/功能需求反馈墙及留言/管理员处理 | L3 | backend/app/{core/{config.py,security.py},api/v1/{users.py,feedback.py},models/{feedback.py,feedback_comment.py},schemas/{user.py,feedback.py}}、backend/alembic/versions/020_feedback.py、frontend/src/{services/http.ts,store/user.ts,pages/{ExamDetail.vue,Login.vue,Changelog.vue,Feedback.vue},data/changelog.ts,router/index.ts,App.vue,types/index.ts}、docs/* | `compileall`：通过；`pnpm run type-check/build`：通过；迁移 `020`：通过，Alembic `020 (head)`；`smoke-api.py`、`test_historical_snapshots.py`、`test_supplement.py`、`test_explanation_comments.py`：通过；`docker compose config --quiet`、`git diff --check`：通过 | AC5b、AC35-AC37；所有登录用户可查看反馈并留言，主题切换使用 Element Plus CSS 变量；管理员处理结果写入公开留言并通知提报用户 | 主题切换和交卷断线恢复仍建议在真实浏览器中补充人工验收；尚未进行几十人并发压力测试；测试脚本产生的时间戳数据不会自动清理 |
| 2026-09-10 | 统一系统时间为北京时间：数据库/迁移连接设置 `Asia/Shanghai`，Docker PostgreSQL 和后端日志显式使用北京时间，前端操作记录统一使用北京时间格式化，公告失效时间按北京时间录入 | L3 | backend/app/{core/{time.py,database.py,logging_config.py},alembic/env.py,api/v1/{about.py,analysis.py,exams.py,feedback.py,notifications.py,supplements.py,users.py},services/answers.py、docker-compose.yml、frontend/src/{utils/time.ts,components/{NotificationCenter.vue,QuestionReviewDialog.vue},pages/{Dashboard.vue,ExamList.vue,AttemptDetail.vue,Feedback.vue,admin/{AdminAnnouncements.vue,AdminDashboard.vue,AdminSupplements.vue,UserManagement.vue}}}、docs/* | `compileall`：通过；`pnpm run type-check`：通过；`docker compose up -d --build`：通过；PostgreSQL `SHOW timezone`=`Asia/Shanghai`；API 时间字段 `+08:00` 检查通过；4 个回归脚本：通过；健康检查 200；`docker compose config --quiet`、`git diff --check`：通过 | AC38；覆盖注册、组卷、交卷、错题、通知、公告、反馈、知识补充、排行榜/看板等时间展示与后端日志 | 未在不同时区的真实浏览器上逐页人工截图；测试数据仍会写入本地测试库但不影响历史时间点 |
| 2026-09-10 | 管理员/试卷创建者编辑组卷配置，并在首页“关于系统”增加架构图弹框 | L3 | backend/app/{schemas/exam.py,api/v1/exams.py}、frontend/src/{pages/{ExamList.vue,Home.vue},types/index.ts}、frontend/public/architecture-diagram.html、scripts/smoke-api.py、docs/* | `compileall`：通过；`pnpm run type-check/build`：通过；`smoke-api.py`：通过（创建者/管理员/越权/新会话分值）；`docker compose up -d --build`、`docker compose config --quiet`、`git diff --check`：通过；架构图 HTTP 200 | AC39-AC40；创建者/管理员权限、总分与库存校验、更新后新会话分值、普通用户 403、架构图弹框与主题参数 | 架构图自包含 HTML 约 714 KB，会增加前端静态资源体积；固定题目导入卷仍需重新创建才能改变题目组成 |
| 2026-09-10 | 修复顶部通知红点挤占布局，增加通知面板“一键已读”操作并适配窄屏顶部工具区 | L2 | frontend/src/{App.vue,components/NotificationCenter.vue}、docs/* | `pnpm run type-check/build`：通过；通知接口回归：已由 `test_supplement.py` 覆盖；`git diff --check`：通过 | AC41；红点固定在通知触发按钮内，后台菜单角标绝对定位不参与文字排版，窄屏顶部工具区独立成行，个人通知与公告支持一键已读 | 尚未在真实浏览器中对 560px 以下宽度逐项截图验收 |
| 2026-09-10 | 修复排行榜历史数据导致的 500，并降低排行榜页面加载请求数：兼容旧版知识补充模型字段；新增 `/pk/rankings/summary` 一次返回六类排行榜，前端由 6 个并发请求改为 1 个汇总请求，保留旧单类型接口兼容性 | L2 | backend/app/api/v1/rankings.py、frontend/src/pages/Rankings.vue、scripts/smoke-api.py、docs/* | `compileall`：通过；`pnpm run type-check`：通过；Docker backend/frontend build：通过；`smoke-api.py`、`test_historical_snapshots.py`、`test_supplement.py`、`test_explanation_comments.py`：通过；健康检查 200；排行榜汇总实测约 22–27ms；`git diff --check`：通过 | AC28；存在已采纳知识补充的历史数据时排行榜不再因不存在的 `user_id_snapshot` 字段返回 500；全局/题库筛选排行榜仍可读取，旧客户端继续可用 | 当前本地测试数据约 199 条考试记录、50 条练习记录；几十人并发压力测试仍需在实际内网机器补充 |

| 2026-09-10 | 细化已有内网实例升级指引：补充目标机 PowerShell 的备份、路径、镜像加载、源码解压、启动和失败排查命令，并说明旧版本没有 `.env` 时如何使用原数据库凭据创建配置 | L1 | README.md、docs/DEVELOPMENT.md、docs/* | `git diff --check`：通过；PowerShell 迁移命令片段解析：通过；`docker compose config --quiet`：通过 | 用户可按步骤在原 Compose 目录升级，备份文件先落到项目目录外；明确保留原 `.env`、项目名和 `pgdata` 卷，禁止 `down -v`、删除卷和误恢复数据库 | 目标机器路径和旧版本实际数据库凭据仍需由运维人员确认 |
| 2026-09-10 | 增补 Ubuntu/Linux Docker Compose 迁移流程：改用 `backup.sh`、`docker load`、`tar` 和 `docker compose up -d --no-build`，修正全新部署中的 Windows 命令，并让导出脚本同步打印 Linux 操作提示 | L2 | README.md、docs/DEVELOPMENT.md、scripts/export-images.ps1、docs/* | `git diff --check`：通过；PowerShell 脚本解析：通过；Ubuntu bash 命令片段解析：通过；`docker compose config --quiet`：通过；迁移包重新生成：通过（约 234.5 MB） | Ubuntu 内网管理员可在原项目目录完成备份、镜像加载、源码更新和增量迁移；不覆盖 `.env`，不删除 `pgdata` 卷 | 目标服务器的实际目录、Docker 权限（是否需要 sudo）和旧数据库凭据仍需由运维人员确认 |
| 2026-09-10 | 优化首页与统计页面响应，并统一多选答案逐项换行展示：`/about` 采用 5 秒进程内缓存和非阻塞 CPU 采样；个人/管理员看板复用已解析的历史快照；题库去重详情、考试结果、错题/练习/背题和知识审批统一使用答案格式化工具 | L3 | backend/app/api/v1/{about.py,analysis.py,questions.py,users.py}、frontend/src/{App.vue,utils/{time.ts,answers.ts},components/QuestionReviewDialog.vue,pages/{BrowseSession.vue,ExamDetail.vue,PracticeSession.vue,Wrongs.vue,admin/{Questions.vue,AdminSupplements.vue}}}、docs/* | `docker compose up -d --build backend frontend`：通过；`/about` 首次约 55ms、缓存请求约 8ms；最终逐项接口：`/about` 23ms、`/analysis/dashboard` 27ms、`/analysis/questions` 26ms、`/analysis/admin-dashboard` 27ms、个人看板 38ms、排行榜汇总 22ms；`compileall`、`pnpm run type-check`、`docker compose config --quiet`、`git diff --check`、smoke/知识补充/历史快照/解析快照回归：全部通过 | AC：首页统计加载、统计页响应和多选答案可读性；首页资源采样不再阻塞请求；删除用户/题库后的历史统计口径保持不变 | 首页/统计页尚需真实内网多用户并发压测；浏览器主题及多选换行建议人工验收 |
| 2026-09-10 | 完善日志系统并在管理员健康页增加日志查看/导出：修复 Alembic 覆盖应用日志配置，统一应用与 Uvicorn 日志格式和北京时间；增加最近 5000 条内存环形日志、限定数量 API、自动滚动日志面板和纯文本导出；Docker 日志按 10 MB × 3 轮转；PostgreSQL 设置 `log_timezone=Asia/Shanghai`；移除题库导入日志中的答案、解析和 SQL 参数 | L3 | backend/{alembic/env.py,app/{main.py,api/v1/about.py,api/v1/questions.py,core/logging_config.py}}、docker-compose.yml、frontend/src/pages/admin/AdminHealth.vue、scripts/smoke-api.py、docs/* | `docker compose up -d --build backend frontend`：通过；容器实测应用/Uvicorn 请求日志和北京时间显示正常；`SHOW timezone/log_timezone` 均为 `Asia/Shanghai`；`compileall`、`pnpm run type-check`、`py_compile smoke-api.py`、`docker compose config --quiet`、`git diff --check`：通过；smoke/知识补充/历史快照/解析快照回归：全部通过；日志接口限流、管理员导出、普通用户 403：通过 | AC42；健康页默认自动滚动、可暂停、可选 100/200/500/1000 条并可导出 `.log`；应用日志不再被迁移配置吞掉，题库敏感内容不写入日志 | 内存日志仅覆盖当前后端进程，多个 worker 日志不汇总；浏览器视觉和长时间轮转效果仍建议人工验收 |

| 2026-09-12 | 实施 OPT-02 鉴权/JWT 生命周期加固：users 增加 `token_version`（迁移 021）；JWT 统一包含 `sub/type/exp/iat/ver` 并在每次受保护请求校验用户和版本；密码修改、管理员重置和申请处理递增版本并撤销旧 token；强制改密用户访问业务接口返回 403 `PASSWORD_CHANGE_REQUIRED`；修改密码返回新 access/refresh token 对；补充鉴权单元测试和 smoke 回归 | L3 | backend/app/{core/security.py,models/user.py,api/v1/{users.py,about.py,analysis.py,attempts.py,banks.py,exams.py,feedback.py,notifications.py,questions.py,rankings.py,supplements.py,wrongs.py}}、backend/alembic/versions/021_add_token_version_to_users.py、backend/tests/test_security.py、frontend/src/{App.vue,services/http.ts,store/user.ts}、scripts/smoke-api.py、docs/* | `compileall`：通过；后端 unittest 17 项：通过；Docker backend/frontend 构建：通过；Alembic `021 (head)`：通过；API smoke（token 类型错误、强制改密门禁、旧 token 撤销、删除用户旧 token、新 token 可用性）：通过；`docker compose config --quiet`、`git diff --check`：通过 | AC-OPT02-1～AC-OPT02-5；删除用户/密码重置/密码修改后旧 token 均返回 401；统一业务依赖 password-ready；前端更新新 token 并显示强制改密提示 | 旧版本 token 不含 `ver` 将统一失效；token_version 依赖共享数据库和相同 SECRET_KEY；真实浏览器交互和多实例并发仍需后续验收 |

### 2026-09-12 OPT-03 统计接口止血（历史记录；F3 代码已补齐，待专项验收）

- **改动**：新增统计 TTL/single-flight 缓存、并发上限与 429/504 保护；考试/练习写入成功后主动失效；SQLAlchemy 连接池参数改为可配置。
- **前端**：学情分析和排行榜筛选使用 300ms 防抖、AbortController 取消旧请求、复用相同参数的进行中 Promise，并在卸载时取消。
- **复审结论（施工前）**：兼容 `GET /pk/rankings` 未使用相同缓存/并发保护，仍可触发全量历史扫描；该旁路已由 2026-09-14 F3 修复，AC-FIX-11～14 随后完成运行环境验收。

### 2026-09-13 OPT-04 依赖安全升级（代码施工完成）

- 前端移除 `xlsx@0.18.5` 运行时依赖，XLSX 表头由后端预览接口统一解析；升级 `axios@1.20.0`，并通过 `pnpm-workspace.yaml` 固定 `linkify-it@5.0.2`、`nanoid@3.3.19`、`postcss@8.5.28`。
- 后端移除 `python-jose/ecdsa` 风险链并切换 `PyJWT@2.14.0`；升级 FastAPI `0.141.1`、Starlette `1.3.1`、python-multipart `0.0.32`，重新生成 `uv.lock`。
- 验收：后端 unittest 22 项、compileall、Docker backend/frontend 构建、API smoke、30 并发统计压测通过；前端 `pnpm audit` high/critical 均为 0，后端 OSV 锁定依赖审计无已知漏洞。
- 遗留：本地 `pip-audit` 因 PyPI 网络超时未完成，需在 CI 网络节点重试；真实浏览器和内网并发验收仍按 OPT-03 计划执行。

### 2026-09-13 OPT-05 考试活动会话与服务端草稿（待修复，发布阻断）

- `exam_sessions` 迁移 022 增加 `status`、`draft_answers`、`marked_question_ids`、`draft_updated_at`、`submission_reason`，并建立 `(user_id, exam_id) WHERE status='active'` 唯一索引；启动时回填历史状态并保留原始快照。
- `POST /exams/{exam_id}/start` 对未过期活动会话幂等复用，并在并发创建时依靠唯一索引返回胜者；新增 `PUT /exams/{exam_id}/sessions/{session_id}/draft` 校验快照题目 ID、保存答案与标记状态。
- 交卷按服务端草稿合并答案，截止时间后忽略未保存的新答案，记录 `manual/timeout` 原因；重复交卷从唯一 Attempt 快照返回同一结果。后台每 30 秒扫描并标记过期活动会话，服务重启后可继续维护。
- 前端考试页启动时恢复服务端草稿，答案变更 500ms 防抖同步；新增“标记不确定”按钮、导航标记样式，并保留 sessionStorage 断网缓冲。
- 复审结论：后台扫描只标记 `expired`，没有自动生成 Attempt；Attempt.answers 保存的不是实际判分使用的 `submitted_answers`；草稿没有 revision，离线取消标记恢复也可能失败。完成 AC-FIX-1～10 前不得发布。

### 2026-09-13 OPT-05/F1 统一考试结算（代码已施工，待专项验收）

- 新增 `finalize_exam_session()` 服务，手动交卷、开始新会话前的到期处理和后台 30 秒扫描统一走同一事务；事务内写入 session 状态、唯一 Attempt 和 Wrong 状态，提交成功后失效统计缓存。
- 到期会话按最后成功保存的服务端草稿结算为 `submitted`/`timeout`；截止点后到达的草稿请求也先触发同一结算再返回 409；无法安全解析的历史快照才保留 `expired`，避免无成绩“假结算”。
- `Attempt.answers`、`question_snapshot.user_answer`、响应明细和分数均来自同一个最终答案对象；新增 Alembic 024 对非空 `attempts.session_id` 建立唯一索引，重复提交返回既有 Attempt。
- 新增 4 项服务层单元测试；本机 33 项 unittest、compileall 通过，并在运行数据库中注入到期会话验证后台生成唯一 Attempt。AC-FIX-1～5 的 20 并发、重启恢复和 Wrong 更新次数专项仍待完成；草稿 revision 已由 F2 施工，详见下节。

### 2026-09-13 OPT-05/F2 草稿 revision 乐观锁与前端冲突处理（代码施工完成，待专项验收）

- 新增迁移 `025_exam_session_draft_revision.py`，`exam_sessions.revision` 从 0 开始单调递增；草稿接口要求 `expected_revision`，行锁后进行版本校验，旧版本返回结构化 `409 DRAFT_CONFLICT`（包含服务器 revision、答案和标记）且不改写数据。
- 草稿写入改为完整快照替换，响应返回新 revision；`ExamSessionOut`/`ExamSessionDraftOut` 同步暴露 revision。截止后的草稿请求仍先触发统一 timeout 结算，再返回 `SESSION_EXPIRED`。
- `ExamDetail.vue` 持久化 revision/dirty 状态，切题、页面隐藏、交卷前立即尝试同步；同步失败/冲突持续显示状态，并提供显式采用服务器或保留本地重试操作。恢复时服务器较新 revision 胜出，离线取消标记不会被旧服务端并集重新加入。
- 新增 revision 成功递增、旧版本 409 且不覆盖的后端测试；本机 33 项 unittest 与 compileall 通过。Docker/真实双标签页和离线刷新验收待运行环境完成，AC-FIX-6～10 暂不归档。

### 2026-09-14 OPT-03/F3 统计兼容接口保护（专项验收通过，待归档）

- 兼容 `GET /pk/rankings` 与 `/pk/rankings/summary` 共享 `("pk/rankings", bank_id)` 快照 key；试卷排行榜也经同一统计 semaphore，避免旧客户端绕过 single-flight。
- 题库/题目增删改、错题状态变更、知识补充审批和用户删除在事务提交后失效统计缓存；失效期间运行中的旧聚合不会重新写入缓存。
- `scripts/stress-statistics.py` 增加并行业务探针（可用于保存草稿/交卷）及 P95 阈值，业务 P95 默认 500ms 超标时返回非零退出码；新增 `--business-body-file` 以兼容 PowerShell 等 shell 的 JSON 引号传递。
- 运行验收：30 路交错 `/pk/rankings` 与 `/pk/rankings/summary` 均返回 200；30 个不同统计 key 中 15 个在并发上限触发 429 且携带 `Retry-After: 1`；统计压力下练习保存 P95 0.2821 秒、重复交卷 P95 0.2736 秒；写入后排行榜汇总立即反映新增练习次数。AC-FIX-11～14 全部通过，F3 待归档。

### 2026-09-14 OPT-09/F4 大题量练习会话一致性（专项验收通过，待归档）

- 默认创建练习会话只查询候选题目的 `id/type`，不把题库 options/answer 全量加载进 Python；单选答案和判断筛选下推 PostgreSQL，`exclude_all_correct_multi` 保留兼容元数据路径；选中题目的正文和答案继续由分页接口按需返回。
- 会话作答前锁定服务端 session 行，忽略客户端 event_id 并按 `session_id/question_id` 派生唯一键；PracticeAttempt、Wrong 与 session.answers 在同一事务提交，失败统一回滚。
- 新增练习会话候选查询和事务契约测试，本机 unittest 共 43 项通过；隔离 10000 题库实测创建 50 题会话摘要约 48.6ms，EXPLAIN 仅投影 `id/type` 并走 `ix_questions_bank_id`。Docker 运行库 20 路同题并发全部返回 200，统计总答题次数和 Wrong 计数各仅增加 1；事务失败回滚由单元测试覆盖。AC-FIX-15～19 已全部通过，F4 待归档。

### 2026-09-14 OPT-01/F5 选择题答案完整性校验（代码施工完成，待专项验收）

- 新增共享 `validate_choice_options()`/`validate_choice_answer()`：单选答案必须唯一且属于 options，多选答案必须为非空、无重复且全部属于 options；创建和编辑接口返回结构化 `400 {detail:{code,message,context}}`。
- 导入预览和最终导入复用同一校验函数，兼容选项字母、JSON 数组和逗号分隔旧格式；修复选项文本自身含逗号时被误识别为字母的问题。
- `scripts/audit_question_integrity.py` 改为只读调用共享校验，阻断问题与旧客户端逗号选项 warning 分开统计；运行库当前阻断问题数为 0、warning 47 条，未自动改写任何存量数据。
- 新增选择题归属、空答案、重复答案、导入路径和逗号选项回归测试；本机后端 unittest 共 43 项、compileall 通过，Docker 后端重建和 API smoke 通过。Docker multipart 实测非法单选预览返回 200 校验错误、最终导入返回 201 且 imported=0/skipped=1，未写入无效题目；AC-FIX-20～21 已验证，AC-FIX-22 仍需管理员确认 47 条 warning 的处置。

### 2026-09-14 OPT-07/OPT-08/F6 导航边界与鉴权门禁修复（代码施工完成，待浏览器验收）

- `QuestionNavigator.vue` 的虚拟窗口现在把题型组标题和题目行纳入同一固定高度模型，当前题滚动位置与非虚拟分支一致；超过 300 项仍只渲染窗口行。
- 练习/背题分页预取增加负页和总页数边界，第一页不再请求负 offset，最后一页不再请求不存在的下一页。
- `/about` 改用 `require_password_ready`，强制改密用户返回 `403 PASSWORD_CHANGE_REQUIRED`；前端提示修复为正常中文。删除自动组卷函数中 return 后不可达的旧 DP 代码，保留单一实现。
- 验收：前端 Docker `vue-tsc -b`/Vite build 通过；强制改密 API 实测 403；smoke、后端 compileall 和 43 项 unittest 通过。AC-FIX-23～27 的 1000/5000/10000 题浏览器、键盘和跨标签页验收待补。

### 2026-09-14 OPT-12 测试辅助模块边界修复（代码施工完成，待 CI 验收）

- 新增 `backend/app/services/question_integrity.py`，集中提供只读题目答案/选项审计函数；`scripts/audit_question_integrity.py` 仅保留数据库遍历与 JSON 输出，后端单元测试直接从 `app.services` 导入，不再依赖仓库根目录 `scripts` 包。
- 本机 56 项 unittest、`compileall` 和脚本 `py_compile` 通过；生产 backend 镜像继续采用 `--no-dev` 最小运行时，测试文件由独立 CI 测试环境执行。`.github/workflows/quality-gates.yml` 已补齐 PostgreSQL 迁移和基础前后端门禁；pytest/Vitest/Playwright/Ruff 仍待工具链接入。

### 2026-09-13 OPT-06 自动组卷均衡随机与预览（代码施工完成）

- 新增剪枝搜索算法：固定总分 100，按库存限制每类题数，三类及以上题型过滤单类超过 60 分的分布，并从均衡候选中使用 `secrets.choice` 随机选择；候选数量独立由标量 DP 统计。
- 新增 `POST /exams/compose-preview`，返回 `resolved_sections`、分项小计、总题数、库存、候选数、随机标志、警告和十分钟用户绑定 `composition_token`。
- 自动创建/编辑复核签名、用户、配置、有效期和实时库存；库存变化返回结构化 `PREVIEW_INVENTORY_CHANGED`/409，防止创建半成品试卷。`AUTO_COMPOSE_PREVIEW_REQUIRED` 默认开启。
- 前端组卷对话框增加预览明细和“重新随机”，配置变化自动使旧凭证失效；smoke 增加预览及篡改 token 断言。
- 验收：后端 27 项 unittest、compileall、Docker 构建、API smoke、统计 30 并发和前端 type-check/build 通过；已手工验证篡改 token 返回 `PREVIEW_INVALID`、库存变化返回 409；浏览器人工交互、过期/跨用户 token 及库存并发验收待补。

### 2026-09-13 OPT-07 考试题目标记（阶段性交付，待修复）

- 导航格和题目标题支持标记/取消标记，标记状态与答案状态并行展示并写入服务端草稿；导航项增加 `aria-label`，不依赖颜色表达。
- 增加“下一道标记题”和“只看标记”入口，按题目顺序循环跳转；无标记时显示空状态。
- 交卷确认框显示未答题数与已标记题数，标记不参与答题计数或评分。
- 验收：前端 Docker 构建内 `vue-tsc -b`/Vite build 通过；浏览器刷新、键盘焦点和主题对比度待人工验收。
- 复审结论：本地与服务端标记通过并集合并，无法表达离线“取消标记”；与 OPT-05 revision 一并修复并覆盖同步失败恢复。

### 2026-09-13 OPT-08 共享虚拟化题目导航（阶段性交付，待修复）

- 新增 `frontend/src/components/QuestionNavigator.vue`，统一考试、自由练习、背题和错题重练的题号导航；题号、题型、答题状态和标记状态通过类型化 `NavigatorItem` 传入。
- 题号单行固定高度并设置最小宽度，四位及以上题号自动隐藏题型短徽标；标记使用独立角标/描边，支持 `aria-label`、Enter/Space 键盘操作和当前题自动滚入。
- 导航支持题号跳转、全部/未答/已标记筛选；超过 300 项启用固定行高窗口化渲染，避免导航 DOM 随题目总数线性增长。四个使用页面在移动端释放固定侧栏，题目正文不再被挤出视口。
- 复审结论：窗口化和四位题号适配已实现，但虚拟分支未使用题型 groups，混排题目滚动位置模型也不一致；完成 AC-FIX-23～24 和大题量浏览器验收后方可归档。

### 2026-09-13 优化专项代码复审与修复排期

- **任务等级**：L3。
- **审查范围**：021～023 迁移、鉴权、判分、考试/练习会话、统计缓存、自动组卷、题目标记、虚拟导航和北京时间相关改动。
- **结论**：发现 1 个 P0、3 个 P1 及若干 P2/P3 问题；当前版本暂缓发布。详细诊断、F1～F6 修复批次及 AC-FIX-1～27 见 `docs/requirements/OptimizationConstructionPlan.md` 第 27 节，问题登记见 `FutureImprovements.md` Q4/Q6/Q11～Q14。
- **本轮文件**：仅更新 `docs/requirements/OptimizationConstructionPlan.md`、`docs/requirements/FutureImprovements.md`、`docs/requirements/ExamPracticeSystem.md`，未修改业务代码或数据库。
- **检查结果**：文档引用和状态一致性检查、`git diff --check`；代码审查时已确认 Python compileall、本机 27 项 unittest、Docker 前后端构建通过，Alembic 为 `023 (head)`。Docker 镜像内 unittest 因 `scripts` 不在 backend 构建上下文而未完整通过，已登记为待修复测试复现问题。
- **验收映射**：本轮目标是将所有未解决问题重新登记并形成可施工、可验收计划；Q4/Q6/Q11～Q14、F1～F6、AC-FIX-1～27 已逐项映射。
- **风险/后续**：下一任务从 F1 统一考试结算开始，随后处理 F2 草稿 revision；不得跳过事务竞争测试或提前恢复“已完成”状态。

### 2026-09-14 OPT-11 答题事实表第一阶段（Docker 回填与对账通过）

新增迁移 026/027 `answer_facts` 及题干快照；考试/练习结算支持由
`STATISTICS_FACT_WRITES` 控制的同事务双写，新增批量可续跑脚本
`scripts/backfill_answer_facts.py`。`STATISTICS_FACT_READS` 开启后，学情分析和
题目分析使用 PostgreSQL 聚合；Docker PostgreSQL 已升级到 `026 (head)`，回填 561 条
考试记录和 470 条练习记录，旧新聚合全量对账（1,302 answered items/539 questions）一致。
排行榜和个人看板仍沿用旧 JSON 读取路径，保留回滚面。

验收：`answer_facts` 生成/SQL 聚合单元测试、后端 compileall 和脚本 py_compile 通过；
`scripts/verify_answer_facts.py` 返回 `match=true`，可用非零码阻断不一致切换；facts
双写/切读 canary 下 API smoke 通过。回填采用 ID 分页，兼容无快照旧练习并支持幂等重跑。

同时新增 `.github/workflows/quality-gates.yml`，在 Pull Request 中复现后端
compileall/unittest、PostgreSQL Alembic 升级、前端 type-check/build/audit、Compose
配置和 diff 检查；pytest/Vitest/Playwright/Ruff 仍列为后续门禁。

### 2026-09-14 OPT-13 上传边界与内存保护（代码及运行验收通过）

- 新增 `backend/app/services/upload_limits.py`，对 CSV/XLSX/TXT/DOCX 采用分块读取、压缩包元数据检查、解压大小/条目数和题目行数上限；超限统一返回 413 `UPLOAD_TOO_LARGE`，损坏压缩包返回 422 `INVALID_UPLOAD`。
- Nginx `client_max_body_size`、后端 `UPLOAD_MAX_BYTES` 和管理端选择器统一为 10 MiB；`.env.example` 与 Compose 已同步 `UPLOAD_*` 参数。新增 4 项后端单元测试覆盖分块读取、压缩炸弹、条目及行数限制。
- 本轮 AC 映射：AC-OPT13-1（代理/后端结构化边界）、AC-OPT13-2（分块读取与解压上限）、AC-OPT13-3（伪造/异常压缩包拒绝）均已覆盖。Docker 直连和 Nginx 代理超过 10 MiB 均返回 413；错误 MIME/损坏 XLSX 返回 422；60 MiB 解压 ZIP 炸弹和 100,001 行 CSV 均在解析前被 413 拒绝。生产副本仍建议补测并发上传内存峰值。

### 2026-09-14 OPT-10 北京时间契约测试

- 新增 `backend/tests/test_time_contracts.py`，覆盖带时区时间转换、无时区用户输入按北京时间解释及 `None` 保持；与既有 `app.core.time`、PostgreSQL `Asia/Shanghai` 连接设置共同作为 API 时间契约基线。三浏览器显示与历史数据抽样仍待 Docker/浏览器环境验收。

### 2026-09-14 F1/F2/F6 浏览器专项验收与质量门禁修复

- Docker Edge headless 验收覆盖考试题目标记/取消、草稿服务端保存、断网取消标记后恢复网络并刷新；刷新后题目保持未标记，服务端 revision 从 1 推进至 2。
- 对 1000、5000、10000 题背题会话逐项检查：四类题型分组标题均存在，虚拟导航仅挂载 124～129 个题格；题号跳转、ArrowRight 键盘导航及 375px 视口无横向溢出。
- 修复 facts canary 开启时过期结算单元测试对可选 `AnswerFact` 行的错误计数；维护脚本中的未闭合字符串已修复，脚本编译门禁恢复。Alembic 运行版本为 `027 (head)`。
- 验收映射：F2/AC-FIX-8～9（标记、离线取消恢复）、F6/AC-FIX-23～24（大题量分组、窗口化、跳转、移动端）；双标签页冲突、考试超时/重启仍列发布阻断。

### 2026-09-14 F1/F2/F6 专项复验完成（待归档）

- **双标签页冲突**：Edge CDP 两个页面同时打开试卷 490。Tab1 将草稿推进至 revision=1，Tab2 使用旧 revision 保存时收到结构化 `409 DRAFT_CONFLICT`；页面展示冲突提示，并分别验证“使用服务端草稿”和“保留本地并重试”，最终服务端 revision=3、标记集合为显式空集合。
- **超时与重启**：会话 635 设为过期后由 30 秒 worker 结算为 `submitted/timeout`，重复 sweep 返回 0 且 Attempt 保持 1；会话 636 在 backend 重启前设为过期，重启后的启动 sweep 结算成功且同样只有 1 条 Attempt。
- **并发交卷**：会话 646 先保存答案并设置过期，同时发起 20 路相同答案 `POST /exams/490/submit` 与 expiry worker，20 次均返回 200；数据库仅生成 1 条 `submitted/timeout` Attempt，每道错题 Wrong 仅新增 1 次，Attempt.answers 与 question_snapshot.user_answer 一致。
- **验收映射**：AC-FIX-1～5（统一结算、唯一 Attempt、Wrong 与答案快照）、AC-FIX-6～10（revision 冲突、双标签页、同步状态、离线取消恢复）现已通过；结合上一条记录中的大题量浏览器结果，AC-FIX-23～27 亦通过。F1/F2/F6 可进入归档，发布仍受 F5 warning、CI/依赖、跨浏览器时间和生产容量复测门禁约束。
- **验证命令**：`docker compose exec -T db psql ...`（会话/Attempt 对账）、20 路并发 API 探针、Edge CDP 页面回放、`docker compose restart backend` 后复查；后端 `compileall`、56 项 unittest、脚本 `py_compile`、前后端 Docker build、API smoke、`docker compose config --quiet`、`git diff --check` 均通过。
- **风险与后续**：临时数据 exam=490、bank=553、session=635/636/637/646 保留用于回归，清理时按 ID 定向删除；不得使用 `down -v`。生产副本仍需补测 worker 延迟、数据库锁等待、跨浏览器时区和并发上传内存峰值。

### 2026-09-14 第二轮代码复验与后续施工计划

- **复验结论**：原 56 项 unittest、前后端 Docker build、Alembic 027、唯一索引、事实表对账、双标签页及大题量场景结果仍有效；但完整发布契约尚未闭环，暂缓生产发布。
- **重新打开问题**：会话交卷的 `expected_revision` 仍可省略；到期 worker 一次锁定全部会话后逐条提交，会提前释放剩余行锁且单条未知异常会中断批次；排行榜、管理员看板和个人看板仍全量解析历史 JSON；练习会话活动数限制不是原子准入；迁移 024 缺少存量重复预检。
- **数据复核**：AnswerFact 与旧统计在当前 573 道题上对账一致；题目完整性阻断问题为 0，旧客户端逗号选项 warning 当前为 58 条。
- **后续施工**：新增 G1～G6 与 AC-REV2-1～18，依次完成交卷版本强约束、worker 事务重构、剩余统计 SQL 化、练习并发准入、数据/迁移门禁及最终工具链/生产副本验收，详见 `OptimizationConstructionPlan.md` 第 28 节。
- **本次文档改动**：仅更新施工计划、问题台账和工程发布状态，未修改业务代码或数据库。

### 2026-09-15 OPT-10/G6 时区链路运行核验

- 在运行中的 Docker 环境核对 backend `TZ=Asia/Shanghai`、Python 本地/UTC/`now_beijing()`、PostgreSQL `SHOW TimeZone` 及 ORM/API 抽样时间；结果为同一瞬时点的 `08:xx+08:00` 与 `00:xx+00:00`，未发现重复加 8 小时。
- `docker compose logs --timestamps` 外层前缀为 UTC `Z`，应用日志正文为北京时间；已记录为容器元数据差异，不作为业务时间偏移依据。
- `/about/health` 新增数据库会话时区和应用时钟诊断字段，管理员健康页同步展示；时间转换幂等回归测试覆盖服务器本地时区已为北京时间的场景。
- 新增只读 `scripts/audit_time_contract.py`；当前运行库报告 `status=ok`、`issues=[]`、全部时间列为 `timestamp with time zone`、无待复核的 naive 列。脚本若发现显式 `TZ` 或数据库会话时区偏离 `Asia/Shanghai`，或有数据的 `timestamp without time zone` 列，以退出码 `2` 阻断自动迁移，不会打印历史行值或修改数据（仅输出当前运行时对照时钟）。
- **检查结果**：Docker 运行时抽样通过；backend compileall、58 项 unittest、全部脚本 py_compile、前后端 Docker build（含前端 type-check）、加入时钟断言的 API smoke、API 健康接口、Compose 配置和 `git diff --check` 均通过。三浏览器时区矩阵、历史无时区数据抽样及生产副本容量仍为 G6 待验收项。
- **验收映射**：AC-OPT10-1 已补强；AC-OPT10-2/4、AC-REV2-18 仍不得标记完成。无证据不得对历史时间批量平移。

### 2026-09-15 第三轮复审与后续施工文档

- **复审结论**：暂缓生产发布。当前 facts 读写均开启，但总分/平均分排行榜会漏算白卷；当前 678 条 Attempt 中有 149 条白卷无 AnswerFact，新旧排行榜已复现不一致。
- **新增问题**：Q22 facts 排行榜漏算白卷、Q23 改名后统计拆行、Q24 facts 新路径未进入有效 CI 对账、Q25 统计 SQL 仍有大表 Python 物化。
- **已通过基线**：后端 58 项 unittest、compileall、维护脚本编译、前后端 Docker build、Compose、Alembic 027、北京时间只读审计通过；题目审计为 0 个阻断问题、67 条 warning。
- **后续施工**：新增 `docs/requirements/Review3ConstructionPlan.md`，定义 R0～R6、AC-REV3-1～25、回滚方案、检查命令和最终发布判定。排行榜修复前应保持 facts 双写并关闭 facts 读取；环境调整由独立部署任务执行。
- **本次改动范围**：仅更新需求、问题台账和施工文档，不修改业务代码、数据库或当前运行配置。

### 2026-09-15 第四批施工记录（质量门禁与 024 迁移演练）

- 清理 7 个 Ruff F401/F841 并将 Ruff 门禁固定为稳定 `F` 规则；backend compileall、63 项 unittest（3 skipped）、pytest（60 passed/3 skipped）、Ruff 和 `pip-audit --strict`（无已知漏洞）通过，facts off/on 两组均通过。
- Playwright webServer 改为显式 Vite 命令；前端 Docker、CI 和 `package.json` 固定 pnpm 10.15.1，解决 pnpm latest 在锁文件新包上的最小发布时间策略失败。前端镜像生产构建通过，配置解析出三浏览器 6 个用例；完整浏览器运行仍由 Ubuntu CI 提供依赖。
- CI 增加 facts off/on 后端矩阵、read-enabled 回填/对账步骤，并将 whitespace 检查改为 PR base/push before 到 HEAD。
- 在隔离数据库 `exam_system_r4_migration` 完成 024 重复 session 演练：首次升级以 `session_id=1 count=2` 退出码 1 停止，版本保持 023，2 条成绩和为 165；人工仅解除一条 session 绑定后重跑至 030，唯一索引存在且成绩仍为 2 条/165 分。
- **当前状态**：继续施工、暂缓正式发布。已将验证镜像切换到 Docker 运行实例，backend 启动迁移保持 `030 (head)`，当前事实表策略为双写开启/读取关闭；未执行 `down -v` 或业务库清理。尚未完成的门禁为 GitHub Ubuntu 三浏览器真实回归、生产副本混合容量/P95-P99、题目 warning 逐条风险接受及发布候选签字。

最后更新：2026-09-15
### 2026-09-15 施工记录：facts 排行榜 SQL 聚合与并发门禁

- `rankings.py` facts 路径改为 PostgreSQL 按用户聚合 Attempt 标量字段，白卷计入考试次数/总分/平均分，避免加载历史 JSON。
- 新增 `backend/tests/conftest.py` 和同用户多次考试回归；本地 unittest 64 项通过（3 项按环境跳过），pytest 61 passed/3 skipped，Ruff 通过。
- 隔离 PostgreSQL `exam_system_r4_ci` facts off/on 并发测试均通过；业务库 facts 对账 `match=true`，Alembic `030 (head)`，时间审计无问题。
- 本批仍保持施工状态，未切换生产 facts reads；三浏览器 CI、生产副本混合压测、warning 风险接受及发布签字继续作为门禁。
### 2026-09-15 Playwright 冷启动修复

- `frontend/playwright.config.ts` 现由 `webServer` 先构建并以 `vite preview` 提供生产 bundle，避免 Vite 首次依赖优化（实测约 106 秒）触发导航误报；增加 120 秒导航/用例超时和 10 秒断言超时。
- `frontend/e2e/smoke.spec.ts` 的重定向用例等待文档 commit，北京时间用例等待 DOMContentLoaded；Playwright 运行产物目录已加入 `.gitignore`。
- 本地后端 `compileall`、pytest `61 passed/3 skipped`、Ruff 和 `git diff --check` 通过；三浏览器最终结果仍以 GitHub Ubuntu CI 为准。
- `scripts/stress-statistics.py` 现同时输出统计/业务请求 P95 与 P99；该工具保持只读，生产副本混合压测仍需单独记录 5xx、连接池等待、worker 积压和 RSS。
- 本轮 Docker 只读统计基线为 30 并发 P95/P99 `0.5951/0.5988s`、100 并发 `1.2821/1.2864s`，均全部 200；backend 资源快照约 `174.8MiB`。该数据仅作施工基线，不能替代生产副本验收。
- `frontend/tsconfig.node.json` 已纳入 `playwright.config.ts`，常规前端 type-check 会覆盖测试配置。

### 2026-09-15 第四轮复审与最新施工文档

- **复审结论**：仍不可发布。运行实例继续保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`，Alembic 为 `030 (head)`。
- **正确性证据**：全局 facts 对账通过，但对 `bank_id=553` 的只读 verifier 返回非零；总分、平均分和 activity 三张榜卡不一致。旧路径漏计题库白卷，facts activity 仍有历史事实归属/覆盖缺口。
- **门禁缺口**：CI verifier 没有逐题库且缺少非空白卷/改名/删除 fixture；worker测试关闭 facts 写入并未覆盖可重试数据库异常、下一轮恢复或手动交卷竞争；024真实 PostgreSQL迁移未进入CI；统计仍有大集合Python物化；Playwright只有两个基础smoke。
- **本轮已通过**：后端compileall/Ruff，unittest 64项（61通过、3跳过），pytest 61 passed/3 skipped，`pip-audit --strict`，前后端生产镜像构建，Vitest 3项和`git diff --check`。
- **后续施工**：新增 `Review4ConstructionPlan.md`，定义 S0～S6、AC-REV4-1～28、隔离数据库要求、回滚策略和发布矩阵。S1/S2未通过前不得开启facts读取，S0～S6未全部签字前不得正式发布。
- **改动范围**：本批仅更新文档，没有修改业务代码或数据库。

最后更新：2026-09-15

### 2026-09-15 第四轮 S1～S3 与 S5(Vitest) 施工

- **本轮结论**：仍不可发布。运行实例继续保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`，Alembic `030 (head)`。
- **S1 分题库排行榜与白卷语义**：新增 `backend/app/services/attempt_scope.py`，把 Attempt→题库归属收敛为唯一表达式（不可变 `bank_id_snapshot` 为准，仅旧空值回退现存 Exam），旧路径与 facts 路径共同使用；白卷计入考试次数、总分与平均分分母，不计入答题量、正确率分母。修复前 `bank_id=553` 三榜不一致的 golden failure 已保存为回归测试，并以变异守卫证明旧规则会给出不同结果。
- **S2 有效对账与 CI 矩阵**：`scripts/verify_answer_facts.py` 默认模式改为遍历全局及全部当前/历史题库，报告改为有界字段路径 + 摘要哈希，退出码由**差异总数**而非抽样上限决定；新增 `scripts/seed_parity_fixture.py` 构造非空确定性 fixture（含白卷、改名实体、已删除题库/试卷/用户、跨题库用户、旧空快照），并在 CI 中先断言非空再执行回填与对账。
- **S3 稳定身份与有界统计 SQL**：新增 `backend/app/services/statistical_identity.py`，把“现存实体显示当前名称、已删除实体按事件时间最新且事实 ID 最大选择历史快照、无 ID 数据进入显式匿名键”固化为可测规则；facts 路径的错题用户数与活跃用户数改为 SQL `COUNT(DISTINCT ...)`（不再向 Python 传递逐 (题目, 用户) 行），考试来源并集在 SQL 完成，题库名称只投影实际涉及 ID。个人看板合规：合并原先两次重复的 Attempt 全量扫描为一次，题库名称只读一次，已删除题库名称改为确定性解析。
- **修复一处真实乱码缺陷**：`backend/app/api/v1/users.py` 两处“已删除题库”常量此前被写入为 GBK 误读的 UTF-8 字节，运行时会向用户显示乱码，已按字节修正；全仓库扫描确认无其他同类损坏。
- **S5 前端可测性拆分（Vitest 部分）**：新增 `frontend/src/utils/questionNavigator.ts`，把虚拟导航的筛选、题型分组、行切分、虚拟窗口、滚动目标与 DOM 上限抽为纯函数并补齐 19 项单测（合计 22 项全通过）；`QuestionNavigator.vue` 改为消费该模块，5 个页面改为从工具模块引入类型，消除重复实现。
- **本轮已通过证据**：后端 compileall、Ruff、unittest 72 项 OK(3 skipped)、pytest 69 passed/3 skipped、`pip-audit --strict` 无已知漏洞；前端容器内 `vue-tsc -b --noEmit` 退出 0、Vitest 22 项通过；`git diff --check` 与 `docker compose config --quiet` 退出 0。
- **对账证据**：对当前业务库执行 `verify_answer_facts.py --max-diffs 20` 得到 `match=true`、`total_differences=0`、`scopes_checked=517`、`failed_scopes=[]`，覆盖 analysis、rankings、admin-dashboard 以及逐用户个人看板。隔离库完成 `alembic 001→030` → 非空 fixture → `backfill_attempt_bank_snapshots` → `backfill_answer_facts --kind all` → verifier 全链路，退出 0；回填重复执行结果一致（幂等）。
- **未验收项（仍为发布阻断）**：AC-REV4-13 改名实体展示名称统一（排行榜/分析/管理员看板仍优先历史 snapshot）、AC-REV4-14～15 逐用户 Attempt 窗口化有界查询、AC-REV4-17～21 真实 PostgreSQL 并发与迁移门禁、AC-REV4-23～25 三浏览器业务回归、AC-REV4-26～28 数据与容量签字。S4/S6 未施工。
- **环境说明**：本轮验证使用 `docker cp` 将改动送入运行中的后端容器执行，镜像未重建；持久化部署需重新构建 backend 镜像。

最后更新：2026-09-15

### 2026-09-15 第五轮只读审计与状态纠偏

- **审计结论**：仍不可发布，不得开启 `STATISTICS_FACT_READS=true`。第四轮新增的题库归属、白卷统计、展示名解析、命名空间锁和草稿状态机成果继续有效，但 AC-REV4-13～22 并未全部闭环。
- **重新打开的问题**：Q25 统计路径仍按历史 source/全部 Attempt 线性物化；Q21 的重复迁移恢复用例通过求和并删除 Attempt 破坏历史成绩语义；Q23 的管理员最近提交仍显示历史用户名快照；Q18 仍缺 facts 开启的双 worker 和可重试故障下一轮恢复证据。
- **新增问题**：Q28 parity fixture 缺少隔离库硬保护，误连业务库会删除多个表中 `id >= 9000` 的真实记录；Q29 verifier 的字典 shape 和 `failed_scopes` 没有输出上界。
- **浏览器门禁**：Playwright 仍只有未登录跳转和直接 `Intl` 两类 smoke；用户关心的多选全选判分、标记/revision、1000～10000 题、375px 和真实页面时区没有当前发布候选的三浏览器证据。
- **本轮检查**：后端 compileall、Ruff、105 项 unittest（8 项 PostgreSQL 跳过）、pytest 97 passed/8 skipped/31 subtests、维护脚本 py_compile、Compose 配置和 `git diff --check` 通过。当前环境没有 Node/pnpm/node_modules，前端门禁未重跑；未连接或写入业务库。
- **验收纠偏**：AC12、13、21 调整为部分通过；AC14、15、17、18、23～28 未通过；AC19、20、22 保留既有证据。完整依据与下一轮顺序见 `docs/requirements/Review5AuditReport.md`。
- **本次改动范围**：仅新增和同步审计文档，没有修改业务代码、配置、数据库或运行实例。

### 2026-10-12 管理端题目列表显示答案与解析（Q130）

- **问题**：管理端题目列表只有「编号/题干/题型/操作」四列，**既无答案列也无解析列**——想确认某题有没有解析必须点「编辑」进表单，容易被误判成「题目没有解析」（本次实测已出现该误判：审批修正答案后查看原题，以为解析丢了）。
- **修复**：列表新增「答案」列（多选逐行显示 `A. 鲸鱼`，与练习页同用 `formatAnswerLines` 口径）与「解析」列（超出省略、hover 显示全文；无解析显示「无解析」标签）；新增「查看」只读弹窗（题型/标签/题干/选项并标注当前正确答案/答案/解析），弹窗内可直接转「编辑此题」。
- **门禁**：`pnpm run type-check` 通过；`pnpm test -- --run` **114 passed / 8 files**（新增 4 项 `Questions` 组件用例）。无后端改动、无迁移。
- **施工位置**：AI 基础建设分支 `feature/ai-foundation`；不涉 AI 功能开关（三个开关保持 `false`），Alembic head 当时为 `042`。

### 2026-10-13 解析来源标记 [AI生成]（迁移 043）

- **新增字段**：`questions.explanation_origin`（`'ai'` / `'human'` / NULL）与只读响应字段 `QuestionOut.explanation_origin`。
- **写入语义**：AI 候选经审批写入解析记 `'ai'`；人工路径（新建/编辑/导入/知识补充采纳）记 `'human'`；解析清空记 NULL；更新题目时按解析正文是否真的变化判定（全量提交不会误刷来源）。
- **展示**：练习、考试、背题、练习记录、错题重做、复习弹窗、管理端题目列表与查看弹窗、知识补充页在解析旁显示 `[AI生成]`；人工解析与历史数据不显示标记。
- **历史数据回填**：已接受且文本与候选逐字一致的 AI 解析候选回填 `'ai'`（有证据才回填）。
- **迁移**：`042 → 043`（降级为删除该列）。
- **门禁**：后端 **823 passed / 23 skipped / 266 subtests**；前端 **119 passed / 9 files**。

### 2026-10-13 修复练习/背题会话泄漏（活跃练习会话配额）

- **问题**：活跃练习会话上限（默认 3）按用户**跨模式**计数，而前端各入口每次都新建会话、从不释放（`DELETE /practice-sessions/{id}` 端点存在但无人调用）→ 进 3 次背题/练习后所有模式都返回 409 `Too many active practice sessions`，且没有回收入口，只能等 2 小时 TTL。
- **修复**：`BrowseSession.vue` / `PracticeSession.vue` 卸载时释放会话；会话加载失败（已被释放或过期）改为退回新建，保证后退与刷新可用。
- **残余**：关闭标签页/浏览器不触发卸载钩子，该会话仍占用配额至 TTL；仍无回收入口（彻底解法见 DEVELOPMENT.md）。
- **门禁**：前端 `pnpm test -- --run` 122 passed / 10 files、`type-check` 通过；无后端与迁移改动。

### 2026-10-13 修复练习/背题会话页（[AI生成] 标记缺失、侧栏布局过于紧凑）

- **标记缺失**：`GET /practice-sessions/{id}/items` 未返回 `explanation_origin`，且前端逐字段重建题目对象 → 背题/练习会话页的解析旁永远没有 `[AI生成]`。已让接口按「与解析同进同出」返回来源，并在两个页面的映射中带出。
- **布局过紧**：背题/练习的题目列表侧栏是裸 div + `overflow: hidden` + 无内边距，内容贴边且超出被裁剪；考试页用的是 `el-card` + `overflow-y: auto`。已统一为考试页口径（宽度 `clamp(220px,28vw,420px)`、`max-height: calc(100vh - 160px)`、内部滚动、`gap: 12px`）。浏览器实测侧栏由 402×274（hidden）变为 422×334（auto），与考试页一致。
- **门禁**：后端 `ruff` + 新增 4 项测试通过；前端 `type-check` 通过、129 passed / 13 files。

最后更新：2026-10-13

### 2026-10-13 修复 CORS 未暴露分页总数头（题目数量永远 1 题）

- **问题**：`CORSMiddleware` 未配置 `expose_headers`，浏览器读不到 `x-total-count` → 前端总数恒为 0 → 练习/背题配置页「题目数量」永远显示 1 题，练习一次只能练 1 道题。
- **修复**：后端暴露 `x-total-count` / `x-total`；实测浏览器端恢复显示真实题数（题库 5 题）。
- **说明**：属主系统缺陷（生产同样受影响），本次在 AI 分支一并修复。
- **门禁**：后端 `ruff` + 新增 CORS 测试通过；前端 128 passed / 13 files。

最后更新：2026-10-13

### 2026-10-13 修复练习/背题配置页滑块崩溃（页面白屏真因）

- **问题**：`PracticeConfig.vue` 的题目数量滑块 `:max="maxCount"` 而 `maxCount` 初值为 `0`，首帧即 `min(1) > max(0)`，Element Plus 抛 `[Slider] min should not be greater than max.` 并让**整个应用失去响应** → 此后点击任何页面都白屏、只有刷新恢复，而练习模式刷新后仍白屏（再次崩溃）。
- **修复**：滑块 `:max` 兜底 `Math.max(1, maxCount)`、无题时禁用并提示；`maxCount` 记录真实题量；无题时不允许开始（避免空会话）；`main.ts` 增加全局渲染错误兜底，单个页面出错不再拖垮全站导航。
- **验证**：Windows 侧 Edge 实测 —— 练习配置页由白屏恢复（可见文本 117→291），且该页之后导航首页/考试模式均正常（117→873 / 117→245），控制台错误清空。
- **门禁**：前端 `pnpm test -- --run` 128 passed / 13 files、`type-check` 通过；无后端与迁移改动。

最后更新：2026-10-13

### 2026-10-13 修复路由切换不重置滚动位置（页面"白屏"）

> ⚠️ **归因更正**：经 Windows 侧真实浏览器实测，本条所述滚动位置并非所有者所见白屏的成因（相关页面自身没有滚动条），真因为上一条的滑块渲染崩溃。`scrollBehavior` 仍是正确的 SPA 行为，故保留。

- **问题**：路由未配置 `scrollBehavior`，切换页面后保留原滚动位置 → 从长页面切到短页面时视口停在空白区，表现为「点击后白屏、刷新才可见」。
- **修复**：普通导航回到顶部；浏览器前进/后退恢复原位置。
- **门禁**：前端 `pnpm test -- --run` 124 passed / 11 files、`type-check` 通过；无后端与迁移改动。

最后更新：2026-10-13

### 2026-12-17 文档刷新、系统更新日志与重出包

- **README 重写为项目主页**：目录、项目简介、功能特性、系统架构、技术栈、快速开始、质量门禁、部署入口、项目结构、文档导航、参与贡献；新增 MIT `LICENSE`。
- **部署细节拆分**：原 README「离线部署与迁移」长章节移至 [docs/DEPLOYMENT.md](../DEPLOYMENT.md)，内容无损。
- **系统内更新日志**：`frontend/src/data/changelog.ts` 新增 `2026.12.17`（AI 题库助手与全新界面）与 `2026.10.13`（解析来源标记与题目查看）两条。
- **重出包**：在迁移 head `047` 的最新主线重新导出内网迁移升级包并做包级演练；包身份见 `migration_package/manifest.json`。
- **门禁**：前端 `pnpm run type-check` 通过；`pnpm test -- --run` 177 passed；`git diff --check` 通过。本轮无业务代码改动。

最后更新：2026-12-17

### 2026-12-18 实机反馈三项 UI 修复（Q162）

- **首页色块收敛**：统计卡去掉多色图标底块与白色卡片底；**AI 审核列表行新增「删除」按钮**（此前仅详情弹窗可删）；**自由练习配置页改 960px 两列网格**，题目数量滑块/标签自适应不裁切。
- 门禁：前端 `pnpm run type-check` 通过；`pnpm test -- --run` 179 passed / 22 files；`git diff --check` 通过。无后端与迁移改动。

最后更新：2026-12-18

### 2026-12-18 后端大模块拆分（模块瘦身）

- `api/v1/exams.py` 52,356 → 30,049 B（-43%）：拆出 `services/exam_composition.py` / `exam_content.py` / `exam_results.py`。
- `api/v1/questions.py` 36,458 → 19,571 B（-46%）：拆出 `services/question_import.py`；`practice_sessions.py` 改 import。
- 无行为变化（接口/Schema/迁移不变）。门禁：compileall、ruff、pytest 893 passed / 135 skipped / 462 subtests、unittest 1024 OK (133 skipped)。

最后更新：2026-12-18

### 2026-12-18 视觉增强

- 页面转场（page-fade）、粘性顶栏 + 阴影、主题化滚动条、`:focus-visible` 焦点环、body 径向底色、首页 Hero 渐变面板。
- 门禁：`pnpm run type-check`、`pnpm test -- --run` 179 passed / 22 files、`pnpm run build` 通过。无后端/迁移改动。

最后更新：2026-12-18

### 2026-12-18 真实业务链浏览器 E2E 施工计划（设计稿）

- 新增 [`E2EBusinessChainPlan.md`](./E2EBusinessChainPlan.md)：按外部评审 P0 + P1 全量设计真实业务链 E2E 车道（隔离 pgvector + 真实 FastAPI + `vite preview` + Playwright Chromium），覆盖登录→选卷→答题→交卷→成绩、多选判分与错题、刷新/断网草稿恢复、双标签页 revision 冲突、1000+ 题导航、375px、页面北京时间、管理员导题与自动组卷、AI 审核候选审批。
- 设计要点：确定性夹具（`scripts/e2e_seed.py`，沿用 `seed_parity_fixture.py` 的三道隔离闸，库名 `exam_system_e2e_test`，不触碰 9xxx 保留区）；题库每题型题数 = 组卷题数以抵消随机抽题；1000+ 题走练习会话（考试卷受总分 100 约束最多 100 题）；AI 候选用服务层造数（tags-only，无开关/worker 依赖）。
- 验收映射：AC-E2E-01～11；AC-E2E-01～07 齐备后可判定 `AC-R11-09-d`；`AC-R11-09-e`（Edge/Chrome 安装版 smoke）不在本计划范围。
- 配套建单：需求池 Q163～Q167。本轮无代码、无迁移、无 CI 改动。

最后更新：2026-12-18

### 2026-12-18 架构与工程债审计（只读）

- 新增 [`ArchitectureReview20261218.md`](./ArchitectureReview20261218.md)：覆盖架构简洁性、技术债、性能、前端成熟度、同类对比、功能合并与 AI 过度工程化，全部数字可复算。
- 结论：工程底座（离线升级回滚、草稿并发设计、判分严谨度、AI 审核闸门）是实际资产。AI 宽口径后端占 `backend/app` 的 49%、测试占 66.5%，但**是否过度需生产使用数据支撑，本轮未取得，故不作定论**。
- **⚠️ 已更正**：初稿断言「三个 AI 开关生产零启用」，**该断言错误**——负责人确认线上版本的 AI 审核与 AI 资料库均已投入使用。错因是依据仓库内 `.env` 与代码默认值推断生产状态。
- 已确认的实质缺陷（均与 AI 无关）：①统计缓存失效粒度过粗（每答一题即清空全局统计缓存）；②统计双路径缺收敛日，线上已开 facts 而代码默认仍走 legacy；③错题重练不写答题事实，重练成绩不进学情与排行榜；④Word 导入的判断题同义词集合与判分权威集合漂移；⑤2 个接口无调用方。
- **2026-12-18 补充（负责人确认）**：线上 `STATISTICS_FACT_READS` 与 `STATISTICS_FACT_WRITES` 均为 `true`（此前只记录了 READS）；线上实例已运行 `263041f`（047）包。**统计路径方向已确认：只保留 facts，移除 legacy 与两个开关**，施工前需满足 Q170 的四项前置。
- 配套建单：需求池 Q169～Q176，其中 Q176（AI 测试体量与 CI 成本）待负责人决策；**Q168 已撤回**。本轮无代码、无迁移、无 CI 改动，不改任何既有验收结论。

最后更新：2026-12-18

### 2026-12-23 项目主页界面预览与演示截图

- README 新增「界面预览」章节：AI 解析、AI 审核候选列表 / 详情（字段 diff + 原文引用）、AI 资料库、MCP 接入，以及首页、考试模式、背题模式、错题本、个人看板、学情分析、排行榜截图。
- 截图取自本地全新启动的最新版本（`main` @ `25b6fd7`，数据库迁移 head `047`），使用演示数据；图片存放于 `docs/images/`。
- 本机以独立 Compose 项目（`epcs-demo`，宿主端口 8000→8001 / 4074→4075）验证最新镜像可正常构建、迁移与运行，未改动已有实例的数据。
- 本轮仅文档与截图，无代码 / 迁移 / 接口变更。

最后更新：2026-12-23

### 2026-12-23 修复 CI 依赖审计失败（pypdf / axios）

- `quality-gates` 的 Dependency audit 在文档提交后失败（新披露的漏洞）：
  - 后端 `pypdf 6.21.4 → 7.2.0`（CVE-2026-150312，pip-audit 修复版本 7.2.0）。
  - 前端 `axios ^1.20.0 → ^1.23.0`（GHSA-6746-99mh-37fc，pnpm audit，修复版本 ≥1.21.0）。
- 同步重锁 `backend/uv.lock`（uv 0.12.16）与 `frontend/pnpm-lock.yaml`（pnpm 10.15.1），与 CI 版本一致。
- 验证：`pip-audit --strict` 通过；`pnpm audit --prod --audit-level high` 通过；`tests/ai/test_source_extract.py` 34 passed；前端 `type-check` 通过、vitest 22 files / 179 passed。
- 仅依赖与锁文件变更，无业务代码改动。

最后更新：2026-12-23
