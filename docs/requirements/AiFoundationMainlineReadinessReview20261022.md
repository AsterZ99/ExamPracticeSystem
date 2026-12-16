# AI 分支主线合并与上线测试准入审查

- 日期：2026-10-22（Asia/Shanghai）
- 候选：`feature/ai-foundation@4cc3f23`；已 fetch，等于 `origin/feature/ai-foundation`。
- 主线：`origin/main@f6b47cd`；本轮重点复核 `985c979..4cc3f23` 的 8 个提交，同时检查整个分支进入主线的部署条件。
- 判定：**暂不放行“合入主线后按现有生产 Compose 上线测试”。可以继续在独立预发布环境验证；正式候选至少先关闭 Q135/Q136，并补齐 CI 与发布证据。**
- 本轮发现：Q135、Q136 两项 P1；Q137、Q138 两项 P2。Q135 是已有部署前置尚未接线，本轮实测确认；这些问题不代表 AI 改动已经进入生产。

> **后续独立复核（2026-10-22，e180438）**：Q135 接线/独立迁移与 Q136 原反例通过；Q137/Q138 常规工作流配置已整改。新增 Q139/Q140（P1）仍阻断主线上线测试准入。最新测量、证据范围与推进顺序以 [整改复核报告](AiFoundationMainlineFixReview20261022.md) 为准；下文为 4cc3f23 历史审查。

## 1. 进展评价

这轮完成了 list/dict 选项规则视图、引用最低相关性判据、MCP 候选 schema 共用、检索返回信封、幂等键说明和 summary 回显，也补了真实 Agent 的解析生成/审批记录。CI 开始实际执行，修正了 host runner、环境代理、浏览器运行库与 pnpm 参数转发问题。

本轮另建隔离 PostgreSQL，独立完成空库到 `044` 的迁移、包含 AI 真库车道的后端全量测试、主系统 PostgreSQL 集成与前端构建。Q123 的算法身份与旧快照拒绝等指定回归不再仅靠默认跳过真库的结果背书，Q124/Q125/Q126/Q133 的既有用例也通过。

但测试全绿没有覆盖以下正式数据契约和生产镜像前置。不能用“CI 已开始跑通”推导“现有生产配置可以直接运行该分支”。

## 2. Findings

### Q135 / P1：生产 Compose 缺少 pgvector 底座，AI 全关仍会在迁移 032 失败

位置：[`docker-compose.yml:10`](../../docker-compose.yml#L10)、[`app/main.py:31`](../../backend/app/main.py#L31)、[`032_ai_enable_pgvector_extension.py`](../../backend/alembic/versions/032_ai_enable_pgvector_extension.py)。

`db.image` 仍是 `postgres:16-alpine`。后端 lifespan 无条件执行 `alembic upgrade head`，不会因为三个 AI 开关为 false 而停在 `030`；`032` 要求 `CREATE EXTENSION IF NOT EXISTS vector`，`033` 进一步依赖向量类型。

独立新建与生产 Compose 同款原版 Alpine PostgreSQL，使用独立 network/volume、回环端口 `55439`，三个 AI 开关全部 false，先预置主线 `030` schema，再执行当前候选的 `alembic upgrade head`：**在 032 因 `extension "vector" is not available` 失败，事务回滚后仍为 030**。这不是当前生产库执行失败，也未对生产运行迁移。

迁移注释和台账早已声明“Alpine 等效 pgvector 镜像尚未接线到 compose”；因此这是**已知上线前置未完成**，不归因为最新提交新引入的回归。CI/本轮成功测试使用的 Debian pgvector 镜像不能证明生产默认 Alpine 底座可升级。

**建议：**按已有选型接入固定身份的 `epcs-postgres-pgvector:16-alpine-0.8.6`，同步离线交付与 Compose/升级步骤，先在副本验证底座和迁移链。不要直接把已有 musl 数据卷换到 Debian 镜像；已有排序语义差异记录仍适用。启用顺序须为底座满足扩展前置后再运行迁移。

### Q136 / P1：AI 接受选择题时未遵守正式存储契约，可判错正确答案或令题目读取 500

位置：[`ai_audit.py:197`](../../backend/app/services/ai_audit.py#L197)、[`ai_audit.py:1084`](../../backend/app/services/ai_audit.py#L1084)、[`ai_review.py:370`](../../backend/app/services/ai_review.py#L370)；对照 [`schemas/question.py:7`](../../backend/app/schemas/question.py#L7)、[`answers.py:169`](../../backend/app/services/answers.py#L169)。

MCP/规则层允许选择题字母答案，并允许 `after.options` 为 dict 或 list；审批却把 after 原值逐字段 `setattr` 到正式题目。主系统选择题契约是 **options 为文本数组、单选 answer 为选项原文、多选 answer 为选项原文的 JSON 数组**。规则层的字母映射只用于校验，没有落实为正式数据规范化。

独立 PostgreSQL 两组取证：题干“中华人民共和国的首都是哪里？”，现有 options=`["北京","上海"]`、answer=`"上海"`，真实相关原文为“地理知识：中华人民共和国的首都是北京。”，候选携带逐字匹配 citation。每组均通过当前 validate、submit、accept 完整链路，结束后清理固定测试夹具。

| 候选 after | validate / submit / accept | 正式结果 | 消费端表现 |
|---|---|---|---|
| `{"answer":"A"}` | true / staged 1 / accepted | options 仍是 list，但 answer 原样为 `"A"` | 学生提交 `"北京"`，主系统 `is_correct_answer` 返回 **false**；题目 GET 为 200 |
| `{"options":{"A":"北京","B":"上海"},"answer":"A"}` | true / staged 1 / accepted | dict 原样写入正式 options | `QuestionOut` 报 `options/list_type`；真实题目路由 GET **500** |

GET 验证直接调用实际 FastAPI router 的 ASGI 接口，认证与数据库依赖替换为本轮隔离夹具，不启动生产应用或生产迁移。判分调用的是练习/考试业务使用的同一 `is_correct_answer` 函数。

这说明有引用、逐字摘录和相关性检查通过，仍不能保证审批结果能被主系统正确消费。部分直接写入逻辑此前已存在；本轮在新的双形态契约与主线准入复核中独立确认，不把所有影响归给最近一个提交。

**建议：**AI 正式写入复用正常题目 CRUD 的选择题规范化与校验。字母仅作输入形式，接受前转换为选项原文；dict 若继续支持，应按明确键序转换为正式 list，或在契约中拒绝。提交和审批（含 accept_edited）共用最终规范化载荷，并同步 before/after 展示语义。补单选/多选、字母/原文、dict/list 的“暂存→接受→题目读取→学生判分”端到端回归。不要通过放宽 `QuestionOut` 类型掩盖前端与判分契约。

### Q137 / P2：host runner 的 CI 数据库容器和端口跨任务共用，可互删运行中的数据库

位置：[`quality-gates.yml:13`](../../.github/workflows/quality-gates.yml#L13)、[33](../../.github/workflows/quality-gates.yml#L33)、[92](../../.github/workflows/quality-gates.yml#L92)。

backend 有 facts on/off 两个矩阵项，但都使用 `ci-pg-backend` 和宿主 `5432`；开始和结束均无归属判断地 `docker rm -f ci-pg-backend`。多个 run 的 integration job 也共用 `ci-pg-integration:5433`。workflow 没有 concurrency 约束。

在共享 Docker daemon 的 host runner 上，只要两个相关 job/run 重叠，后启动任务会删除前者的数据库；前者的 always cleanup 又能删除后者。GitHub 独立 VM 不触发，不代表已适配的共享 host 场景成立。当前 runner 若容量为 1，可能暂时掩盖问题；本轮未读取 runner 容量配置，也未在真实 CI 上执行故障注入，此项为静态确认的条件性风险。

**建议：**容器名包含 run/attempt/matrix 身份，宿主端口动态分配且只绑回环，并让每个 job 只清理自身资源；或明确实施覆盖矩阵与跨 run 的整套串行约束。仅 `max-parallel: 1` 不能防两个 workflow run 交叉清理。

### Q138 / P2：CI 未配置 AI_TEST_DATABASE_URL，AI 真库车道仍被默认跳过

位置：[`quality-gates.yml:21`](../../.github/workflows/quality-gates.yml#L21)、[59](../../.github/workflows/quality-gates.yml#L59)；[`tests/ai/guard.py`](../../backend/tests/ai/guard.py)。

workflow 只配置主系统 `DATABASE_URL`，没有任何 `AI_TEST_DATABASE_URL` 声明。记录中的 764 passed / 135 skipped 对 AI 审批行锁、引用快照、资料刷新等 PostgreSQL 车道没有持续保护。本轮启用独立 AI 真库后为 **876 passed / 23 skipped**，多执行 112 项。

另外 workflow 的迁移步骤位于 pytest 之后，不能简单增加变量就认为新车道可用；AI 守卫还要求回环地址与精确库名 `exam_system_ai_test`。

**建议：**增加明确的 AI PostgreSQL job/步骤：独立、符合 guard 的目标，先迁移到 head，再注入 AI_TEST_DATABASE_URL 跑 AI 真库和相应全量回归；记录并约束这些车道的 skip 数量。它们可以复用同款固定镜像，但不能指向生产或 Q131 旧库。

## 3. 独立检查与证据边界

全部数据库检查在本轮新建资源内完成，未复用 Q131 旧库，未连接生产数据库：

- pgvector 项目 `epcs-ai-review-20261022`：回环 `55438`；AI 库 `exam_system_ai_test`、集成库 `exam_system_review_ci`；独立卷。
- Alpine 对照项目 `epcs-ai-review-alpine-20261022`：回环 `55439`，独立卷，用于验证 Q135。
- 前端 production build 的独立回环预览 `4175`，浏览器未访问生产 `4074`。
- 取证脚本和核心输出：`/tmp/eps-review-20261022-eknrrebj/`；报告保留关键结果，原业务代码与既有测试未修改。
- 复核结束后，4175 预览已停止；本轮两个测试项目的容器与网络已移除，独立测试卷与日志保留，既有测试和生产项目未操作。

| 检查 | 结果 |
|---|---|
| fetch / 基线 | 候选与 origin 均为 `4cc3f23`；main 为 `f6b47cd` |
| 新 pgvector 空库 `alembic upgrade head` | **通过，044** |
| 后端全量 pytest，启用独立 AI 真库 | **876 passed / 23 skipped / 255 subtests passed**，62.22 秒 |
| 主系统 PostgreSQL `unittest ... test_postgres_*.py` | **15 tests OK**，包含并发与既有迁移车道；不冒充真实生产副本恢复 |
| Ruff / compileall | **通过** |
| 前端 type-check / Vitest / build | **通过，13 files / 129 passed**；有既有组件弃用与构建分块提示 |
| Chromium 现有 smoke | **2 passed**，独立预览；仅未登录跳转与浏览器时区格式 |
| Q135 原版 Alpine、AI 全关升级 | **失败符合反例：032 缺 vector 扩展** |
| Q136 独立题目审批/读取/判分 | **错误答案存储与 GET 500 均复现** |
| 迁移 head / `git diff --check` | 唯一 `044 (head)` / 通过 |
| 在线依赖漏洞库、Gitea 最新 run 全量日志 | 本轮未重新审计或读取；施工记录的结果不充当本轮线上服务验收 |

后端使用 `.venv/bin/python -m pytest -q`，默认 `DATABASE_URL` 指向不可用 dummy 端口，单独 `AI_TEST_DATABASE_URL` 指向 55438，清除代理变量。集成车道另注入本轮 CI 库的 DATABASE_URL/INTEGRATION_DATABASE_URL。Ruff 命令为 `.venv/bin/ruff check app tests ../scripts`，编译为 `.venv/bin/python -m compileall -q app tests`。已安装后端 registry 包逐一与 uv.lock 比较，无版本不一致。

本机 pnpm 身份验证因 registry 连接失败未能启动，因此改用 npm 执行同一份 package.json 的 type-check、test、build 脚本，未改依赖清单/锁文件。Chromium 首次缺 `libnspr4.so`，仅将 `libnss3/libnspr4` 下载解包到本轮 `/tmp`，设置局部 LD_LIBRARY_PATH 后通过；未安装系统包。这两次环境失败不归为业务代码缺陷。

## 4. 为什么还不能沿用旧发布结果

工作区 `migration_package/manifest.json` 的 `build_commit` 是 **`4b49a99`**，唯一现有 `release-service-20260922-211740.json` 也绑定该提交，非候选 `4cc3f23`。旧服务阶段通过不能作为新候选包的上线证据。

`R11S3AcceptancePlan.md` 的真实副本升级/恢复、核心业务浏览器链、容量和具名签字仍需按候选补证。本轮两条 Chromium smoke 没有登录、题库管理、组卷、作答交卷或统计对账。生产当前数据库修订本轮未查询，不根据历史计划擅自断言仍为 014；准备演练时应先记录真实起点，避免把旧计划参数机械套到当前线上。

Q132 的宿主重启网络故障已经恢复，但可用性监控/重启恢复验收仍有待办；应在局域网灰度前落地最小探测告警。Q134 无 embedding 的跨语言检索盲区已披露，可按限定语种的测试范围接受，不能宣传为完整跨语言检索。Q131 只是旧隔离库履历，不是生产缺陷，也未阻断本轮另建新库复核。

## 5. 分阶段建议与验收映射

| 阶段/验收 | 本轮结论 | 下一步证据 |
|---|---|---|
| 当前分支继续开发和隔离预发布验证 | **可以** | 独立 pgvector 底座、端口、卷和测试账号；Q136 修复前不将其改题结果用于真实评分 |
| 合入 main 作为按现有 Compose 可启动的上线候选 | **暂不放行** | Q135 生产兼容底座接线；Q136 正式写入契约；Q137/Q138 CI 保护 |
| AC-AI-02：AI 关闭时可启动 | pgvector 前置下通过；生产默认底座不满足 | 同款生产兼容镜像的全关启动与迁移 |
| AC-AI-24/30/31/32：候选到正式题 | Q123 引用时效指定回归通过；Q136 阻断正式数据一致性 | 字母/原文、dict/list、单/多选，提交→编辑后/普通/批量接受→读取→真实判分 |
| Q124/Q125/Q126/Q133 | 既有回归通过；契约“能提交”不等于主系统“能消费” | 保持相关性/逐字/算法身份防线，再补 Q136 消费链 |
| AC-R11-09：候选发布证据 | 现有包身份陈旧，完整候选证据未齐 | 针对修复后的干净 commit 重出不可变包；真实副本升级/恢复、核心浏览器链、容量、灰度与签字 |
| 局域网正式环境 AI 启用 | **不放行** | 上述证据与真实模型/Agent 边界逐项签收，监控恢复安排到位 |

建议顺序：**生产兼容底座与正式选择题写入契约 → CI 资源隔离及 AI 真库门禁 → 新候选包在独立预发布环境验收 → 主线合并/正式切流决策**。本轮只形成审查文档，不执行主线合并或部署。

## 6. 本轮文件

新增本报告；同步 `docs/DEVELOPMENT.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md`、`FutureImprovements.md`、`ExamPracticeSystem.md` 的当前状态、问题与变更记录。未修改业务代码、现有测试或生产配置。新增问题 Q135～Q138 的现象、诊断和建议在需求问题区有对应记录。
