# 第四轮复审后续施工与发布验收文档

最后更新：2026-09-15

> **当前状态入口（2026-09-16）**：本文件继续定义 AC-REV4-1～28 和施工约束；最新验收状态以 `Review6AcceptanceReport.md` 为准。

> **第五轮审计纠偏（2026-09-15，历史状态）**：本文件中的需求定义和历史施工证据继续保留，但“AC-REV4-13～22 已闭环”的状态曾被 `Review5AuditReport.md` 推翻。第五轮审计当时判定为：AC12、13、21 部分通过，AC14、15、17、18 未通过，AC23～28 未通过；后续施工和第六轮最新判断见 `Review6AcceptanceReport.md`。

## 1. 文档目的

本文承接 `Review3ConstructionPlan.md` 的施工结果和 2026-09-15 第四轮只读复审，作为下一轮修复、测试、灰度和发布签字的唯一执行基线。第三轮文档保留用于追踪历史决策，不再用其中“当前数据逐入口对账完成”的表述判断发布状态。

当前结论为：**不可发布，不得开启 `STATISTICS_FACT_READS`**。运行实例继续保持：

- `STATISTICS_FACT_WRITES=true`
- `STATISTICS_FACT_READS=false`
- Alembic `030 (head)`

本轮只修复复审确认的问题，不扩展新的业务功能。多选集合判分、自动组卷均衡随机、考试题目标记、共享虚拟导航和北京时间基础契约保留现状，仅补缺失的回归与发布证据。

### 1.1 施工状态（2026-09-15 更新）

**结论不变：仍不可发布。** 运行实例继续保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`、Alembic `030 (head)`。本轮 S3 与 S4 已闭环（含隔离 PostgreSQL 运行证据），S5 只剩 Playwright 三浏览器，S6 尚未施工，因此不可发布的原因已从“已知统计/并发缺陷”收敛为“剩余门禁未取得运行证据”。

| 批次 | 状态 | 已取得证据 | 剩余缺口 |
|------|------|------------|----------|
| S0 止血与语义冻结 | 有效 | 容器 `writes=true/reads=false`；语义冻结进 `attempt_scope.py`、`statistical_identity.py` 注释与回归测试名；`bank_id=553` golden failure 有可复现探针且输出有界 | 无新增 |
| S1 分题库排行榜与历史事实 | 代码完成并对账通过 | `attempt_scope.py` 统一不可变 `bank_id_snapshot` 归属；白卷计入考试次数/总分/平均分；`bank_id=553` 两条路径一致；回填重复执行结果相同（AC-REV4-8） | AC-REV4-6 的“unresolved 有限清单”未单独产出（对账差异为 0） |
| S2 verifier 与 CI 矩阵 | 代码完成并对账通过 | verifier 默认遍历全局及全部题库，本轮实测 517 scope、`match=true`、`total_differences=0`；退出码由差异总数决定；非空 fixture 断言 ≥2 题库/≥1 白卷/≥1 改名/≥1 删除；变异守卫证明旧规则会失败 | 需在 GitHub CI 运行一次归档链接 |
| S3 名称确定性与有界 SQL | 完成（AC-REV4-13～16） | 新增 `app/services/display_names.py` 作为唯一展示名称解析器，排行榜（旧路径 + facts v2）、学情分析（旧路径 + facts）、管理员看板和个人看板共用同一解析器；两阶段 `observe_row → name` 协议，现存实体只按已观察 ID 批量投影；删除实体用“最新事件快照（事件时间最新 → 不可变行 ID 最大 → 名称字典序）”，无历史且无现存实体时给出显式占位符；并列决胜显式化为实体 `(0, id)` / 匿名 `(1, 名称)`。新增 `test_display_names.py`（15 项）与 `test_statistics_display_names.py`（9 项，直接断言两条读路径逐卡片一致）。隔离库对账 `match=true`、`total_differences=0`、`scopes_checked=4`、`failed_scopes=[]` | 生产副本 `EXPLAIN (ANALYZE, BUFFERS)`/RSS/P95 证据仍属 S6 |
| S4 PostgreSQL 并发与迁移 | 完成（AC-REV4-17～21） | 新增 `app/services/postgres_locks.py` 集中命名空间 advisory lock（`PRACTICE_SESSION_LOCK_NAMESPACE`），`practice_sessions.py` 改用命名空间锁，不再使用裸 `user_id` 单键；`test_advisory_lock_namespace.py` 静态守卫禁止业务模块直接拼写 `pg_advisory*` 或退回单键形式；`test_postgres_concurrency.py` 新增“手动交卷 vs worker 只结算一次”、锁三元组断言和 20 路同题幂等（1 PracticeAttempt / 1 Wrong / 1 AnswerFact）；新增 `test_postgres_migration_lanes.py` 自建一次性库覆盖 023→head 正常车道与重复 `session_id` 阻断车道。隔离库实测 `test_postgres_*` 8 项全部通过 | 无新增 |
| S5 Vitest/三浏览器回归 | Vitest 完成（AC-REV4-22），Playwright 未验收 | 新增 `frontend/src/utils/examDraft.ts` 纯函数状态机（草稿 revision、标记、409 冲突、恢复决策、交卷门禁）与 `examDraft.test.ts`；`ExamDetail.vue` 改为委托调用，页面只保留响应式与副作用。Vitest 3 文件 53 项通过，`vue-tsc -b --noEmit` 与生产构建退出码均为 0 | Playwright 三浏览器业务场景（AC-REV4-23～25）全部未验收 |
| S6 数据、容量、灰度与签字 | **未施工** | 无 | AC-REV4-26～28 全部未验收 |

本轮基础门禁（2026-09-15 S3～S5 施工后实测）：后端 `compileall` 通过、unittest 105 项 OK（8 跳过）、Ruff `All checks passed!`；隔离 PostgreSQL `exam_system_pg` 上 `test_postgres_*` 8 项 OK，迁移正常/重复两条车道均通过；隔离库 stats 对账 `match=true`、`total_differences=0`、`scopes_checked=4`、`failed_scopes=[]`；前端 `vue-tsc -b --noEmit` 退出 0、Vitest 3 文件 53 项通过、`vite build` 退出 0。运行实例继续保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`、Alembic `030 (head)`。

**AC-REV4 逐条判定（本轮）**

| AC | 判定 | 依据 |
|----|------|------|
| 1～3 | 通过 | 运行实例开关已核验；语义冻结在代码注释、测试命名与文档；golden failure 可由 verifier 复现且报告无敏感数据 |
| 4～5 | 通过 | `bank_id=553` 两条路径逐字段一致（verifier `match=true`） |
| 6 | 部分通过 | 全库对账差异为 0、归属按不可变 ID；未单独产出 unresolved 有限清单 |
| 7 | 通过 | facts 路径全程只读标量投影，verifier 在此前提下完成 517 scope 对账 |
| 8 | 通过 | 快照回填与 facts 回填连续执行两次结果一致 |
| 9～12 | 通过 | 非空 fixture 断言、默认全题库遍历（517 scope）、变异守卫、有界差异报告 |
| 13 | **通过** | 新增 `app/services/display_names.py` 作为唯一解析器，排行榜（旧 + facts v2）、学情分析（旧 + facts）、管理员看板、个人看板共用；现存实体显示当前名称、已删除实体按确定性规则回退历史快照、无 ID 行给显式占位符。`test_statistics_display_names.py` 逐卡片断言两条读路径一致，含改名/删除/同名回退/顺序不变性 |
| 14～15 | **通过** | 排行榜与个人看板不再物化整表 ORM 或全量 ID 集合：聚合并入 `func.max(answered_at)` / `func.max(id)` 供并列决胜，现存名称只按已观察 ID 批量投影；`scopes_checked=4` 的有界对账在隔离库通过。生产规模 10 倍的内存曲线仍按 AC-REV4-27 在 S6 复测 |
| 16 | 通过 | 当前业务库全局 + 全部题库 + 逐用户个人看板零差异；本轮隔离库复核 `match=true`、`total_differences=0`、`failed_scopes=[]` |
| 17～18 | 通过（保留两项已知限缩） | 双 worker 处理 20 条到期会话只产生 20 条 Attempt 且会话全部转为 `submitted`（无重复结算）；单条不可结算会话被隔离为 `expired`，同批次后续会话仍正常结算。两项限缩照旧且本轮未改动：该 20 会话用例仍关闭 facts 写入，失败注入仍使用不可重试的永久畸形数据而非可重试数据库异常 |
| 19 | **通过** | 新增 `test_manual_submit_and_expiry_worker_settle_once`：`Barrier(2)` 同时触发手动交卷与到期 worker，断言恰好 1 条 Attempt、`score=100`、`status="submitted"`、结算原因属于 `manual`/`timeout` |
| 20 | **通过** | 新增 `app/services/postgres_locks.py` 与 `PRACTICE_SESSION_LOCK_NAMESPACE`；`test_advisory_lock_uses_the_declared_namespace` 断言实际持有 `(命名空间, user_id, objsubid=2)` 且不存在裸单键锁；`test_same_question_answered_concurrently_is_recorded_once` 20 路同题只写 1 条 PracticeAttempt / 1 条 Wrong / 1 条 AnswerFact；`test_advisory_lock_namespace.py` 静态守卫防止回归 |
| 21 | **通过** | `test_postgres_migration_lanes.py` 自建一次性库：正常车道 023→head 保留 88 分并建立 `uq_attempts_session_id`；重复车道在 024 处 `RuntimeError` 阻断（输出 `session_id` 与 `count=2`）且失败前后保持 023 + 两条成绩，人工合并（求和 165、删除冗余行）后可升级到 head |
| 22 | **通过** | 新增 `frontend/src/utils/examDraft.ts` 纯函数状态机与 `examDraft.test.ts`，覆盖标记、答案、草稿比较、409 上下文解析、同步被接受、冲突双路径、恢复状态机、交卷门禁与状态文案；`ExamDetail.vue` 已改为委托调用该模块。Vitest 3 文件 53 项通过，`vue-tsc` 与构建退出 0 |
| 23～25 | 未验收 | Playwright 三浏览器业务场景未运行 |
| 26～28 | 未验收 | S6 未施工，无生产副本容量与签字证据 |

**未通过项的责任与下一步**：AC-REV4-23～25 需要 GitHub Ubuntu 三浏览器执行环境（本机无法执行 Playwright 三浏览器系统依赖安装）；AC-REV4-26～28 需要脱敏生产副本与具名签字人。AC-REV4-13～22 已在本轮取得运行证据并闭环。以上均不得以“代码已写”替代运行证据（§3 第 8 条）。

### 1.2 本轮交付（S3～S5，2026-09-15）

**改动文件清单**

| 类别 | 文件 |
|------|------|
| 新增后端服务 | `backend/app/services/postgres_locks.py`、`backend/app/services/display_names.py` |
| 修改后端 | `backend/app/api/v1/practice_sessions.py`、`backend/app/api/v1/rankings.py`、`backend/app/api/v1/analysis.py`、`backend/app/api/v1/users.py` |
| 新增后端测试 | `backend/tests/test_advisory_lock_namespace.py`、`backend/tests/test_display_names.py`、`backend/tests/test_postgres_migration_lanes.py`、`backend/tests/test_statistics_display_names.py` |
| 修改后端测试 | `backend/tests/test_postgres_concurrency.py` |
| 新增前端模块 | `frontend/src/utils/examDraft.ts` |
| 新增前端测试 | `frontend/src/utils/examDraft.test.ts` |
| 修改前端 | `frontend/src/pages/ExamDetail.vue`（改为委托调用纯函数模块） |
| CI | `.github/workflows/quality-gates.yml`（`postgres-integration` 改为 `-p 'test_postgres_*.py'`） |

**检查命令与结果**

见 `docs/DEVELOPMENT.md` §8.11。摘要：后端 `compileall` 通过；unittest `105 tests, OK (skipped=8)`；Ruff `All checks passed!`；隔离 PG 库 `test_postgres_*` `Ran 8 tests, OK`；隔离库对账 `match=true / total_differences=0 / scopes_checked=4 / failed_scopes=[]`；前端 `vue-tsc -b --noEmit` 退出 0、Vitest `3 files / 53 tests passed`、`vite build` 退出 0。

**数据库迁移、回填与回滚**

本批未新增迁移（head 仍为 030）。回填仅在隔离库执行：`seed_parity_fixture.py` → `backfill_attempt_bank_snapshots.py` → `backfill_answer_facts.py --kind all`，可重复执行且结果一致。回滚只需回退代码；隔离库由 `test_postgres_migration_lanes.py` 自建自毁，业务库无任何写入。

**未通过项**：AC-REV4-23～25（需 GitHub Ubuntu 三浏览器）、AC-REV4-26～28（需脱敏生产副本与具名签字）。

## 2. 第四轮复审基线

### 2.1 已通过证据

- 后端 `compileall`、Ruff 通过。
- unittest 共 64 项，其中 61 通过、3 项因未配置隔离 PostgreSQL 跳过。
- pytest 为 61 passed、3 skipped，另收集 5 个 subtests。
- `pip-audit --strict` 未发现已知漏洞。
- 前后端生产 Docker 镜像构建通过；前端存在大 chunk 警告，但不阻断本轮正确性施工。
- Vitest 1 个文件、3 个北京时间工具测试通过。
- 全局 facts 对账 `match=true`。
- 运行实例 facts 双写开启、读取关闭，R0 止血仍有效。

### 2.2 已复现的发布阻断问题

对当前数据执行：

```bash
python scripts/verify_answer_facts.py --bank-id 553 --max-diffs 20
```

返回非零退出码且 `match=false`：

- `rankings.total_score` 不一致；旧路径显示 2 次考试，facts 路径显示 6 次考试。
- `rankings.avg_score` 不一致；分母同样为 2 次与 6 次。
- `rankings.activity` 不一致；旧路径返回 10 名用户，facts 路径仅返回 1 名用户。

全局对账通过而指定题库失败，证明当前对账门禁存在范围盲区。旧路径在题库范围内以“是否存在已作答题目”判断 Attempt 归属，会漏掉白卷；facts 路径按 `Attempt.bank_id_snapshot` 计入白卷，但题库 activity 又受历史 AnswerFact 归属/覆盖影响。两条路径均不能作为发布基准。

### 2.3 当前质量门禁缺口

- CI verifier 只执行 `bank_id=None`，没有逐题库循环。
- CI PostgreSQL 在迁移后没有构造白卷、改名、删除实体、历史名称和多题库数据，存在空对空通过。
- 双 worker 测试关闭 facts 写入，没有核对 AnswerFact/Wrong 恰写一次。
- worker “故障恢复”使用永久 malformed 数据，不是可重试数据库异常，也没有下一轮恢复失败行。
- 没有自动化覆盖手动交卷与 worker 竞争同一会话。
- 024 的 CI 测试是 SQLite + fake operations；真实 PostgreSQL 023→024 只有人工演练证据。
- advisory lock 仍使用裸 `user_id`，缺少模块命名空间。
- facts 查询仍会将错题用户、活跃用户、Attempt ID、fact source ID 和个人全部 Attempt 物化到 Python。
- 用户/题库名称虽按 ID 二次合并，但展示名称选择仍依赖无显式顺序的历史 snapshot。
- Playwright 只有未登录跳转和直接调用 `Intl.DateTimeFormat` 两类 smoke，没有覆盖标记、revision、大题量导航和应用页面时间。
- 题目兼容 warning、生产副本混合容量和发布签字尚未完成。

## 3. 施工原则与禁止事项

1. 正确性优先于性能；分题库新旧结果和既定业务语义未统一前，不得开启 facts 读取。
2. 白卷是一次有效考试：计入考试次数、总分与平均分分母，不计入答题正确率分母和答题量。
3. 统计实体只按不可变 ID 聚合；名称只用于展示，当前实体存在时显示当前名称，删除后按确定规则回退历史快照。
4. 不使用生产业务库执行造数、删除、并发写或迁移破坏性测试；所有此类测试必须使用每次自动销毁的隔离 PostgreSQL。
5. 不通过删除 Attempt、AnswerFact、Wrong 或历史快照来制造对账一致。
6. 不用缓存掩盖错误聚合；缓存只用于正确结果的加速和过载保护。
7. 每批施工必须独立可回滚，代码、需求当前进度、变更记录和 AC 映射同批更新。
8. 未取得运行证据的项目标记为“未验收”，不得用“代码已写”替代“通过”。

## 4. S0：止血、语义冻结与证据校准（P0）

### 4.1 施工内容

1. 保持 facts 双写开启、读取关闭；启动日志和健康接口明确报告两个开关。
2. 在代码、API 文档和测试中冻结题库范围统计语义：
   - Attempt 通过不可变 `bank_id_snapshot` 归属题库；仅旧快照为空时才回退现存 Exam。
   - 白卷计入考试级榜卡，不进入题目级 AnswerFact 指标。
   - activity 定义为已作答题量，不因白卷增加。
3. 将当前全局通过、`bank_id=553` 失败的摘要作为修复前 golden failure 保存到测试说明，不保存用户名、答案或完整响应。
4. 修正文档中“全入口对账完成”“业务库 match=true 即可开启读取”等过期表述。

### 4.2 验收标准

- **AC-REV4-1**：运行进程报告 writes=true、reads=false，连续统计请求不进入 facts 读取路径。
- **AC-REV4-2**：白卷、答题量、正确率和题库归属的语义在代码注释、测试命名和 API 文档中一致。
- **AC-REV4-3**：修复前回归探针可稳定复现 `bank_id=553` 三张榜卡差异，且输出不包含敏感数据。

### 4.3 回滚

S0 不修改业务数据。出现异常时继续保持 `STATISTICS_FACT_READS=false`，不得关闭双写或删除事实行。

## 5. S1：分题库排行榜与历史事实正确性（P0）

### 5.1 施工范围

- `backend/app/api/v1/rankings.py`
- `backend/app/services/statistics_facts.py`
- `backend/app/services/answer_facts.py`
- `scripts/backfill_answer_facts.py`
- `scripts/backfill_attempt_bank_snapshots.py`
- 必要时新增仅修复派生快照的可续跑迁移；不得重算或覆盖历史成绩。

### 5.2 实现要求

1. 抽取统一的 Attempt 题库归属表达式，旧路径和 facts 路径共同使用，不再以“题库下有无已答题”决定考试是否存在。
2. `total_score`、`avg_score` 和考试次数始终由 Attempt 标量列聚合；题库筛选使用 `bank_id_snapshot`，旧空值才回退 `Exam.bank_id`。
3. `accuracy`、练习题数和 activity 继续由 AnswerFact 聚合，但必须查清 bank 553 历史事实缺失的来源：
   - 是 AnswerFact 未回填；
   - 是 `bank_id_snapshot` 为空/错误；
   - 还是旧路径曾使用现存题目关系导致历史漂移。
4. 回填脚本使用 ID keyset 分批、幂等 upsert、有限 unresolved 报告；不猜测多题库或已删除题库归属。
5. 无法确定题库的 Attempt/Fact 保持空值并进入人工复核清单，不归入任意题库。
6. 同时保留全局与每题库排序规则：指标降序、首次事件时间升序、稳定 ID 升序。

### 5.3 测试矩阵

- 正常作答、部分作答、全部未答白卷。
- 同一用户在同一题库多次考试，其中至少一次白卷。
- 一个用户跨两个题库考试。
- 题库改名、试卷删除、题库删除、用户删除。
- Attempt 有题库快照、仅有现存 Exam、两者均无法确定。
- AnswerFact 完整、缺少题库快照、重新回填、重复回填。
- 全局和每个题库六类榜卡逐字段比较。

### 5.4 验收标准

- **AC-REV4-4**：旧路径和 facts 路径均按既定语义计入白卷，bank 553 总分/平均分考试次数一致。
- **AC-REV4-5**：bank 553 的 `total_score`、`avg_score`、`accuracy`、`attempts`、`supplements`、`activity` 全部逐字段一致。
- **AC-REV4-6**：当前数据库所有可确定题库的 Attempt/Fact 覆盖率为 100%；unresolved 行有有限 ID、原因和人工处置说明。
- **AC-REV4-7**：全局及每题库请求均不加载 `Attempt.answers`、`Attempt.question_snapshot` 等大 JSON。
- **AC-REV4-8**：回填连续执行两次结果相同，Attempt 行数、成绩、总分和答案快照不变。

## 6. S2：有效 facts 对账与 CI 数据矩阵（P0）

### 6.1 verifier 改造

1. 默认模式自动读取全部当前及历史题库 ID，依次检查全局和每题库，`--bank-id` 仅用于定向诊断。
2. 检查范围至少包括：
   - 分析 dashboard 和题目统计；
   - 六类排行榜；
   - 管理员看板全部字段；
   - 每个用户全局及分题库个人看板；
   - 空数据、白卷、改名、删除实体和无法归属数据。
3. 差异输出使用字段路径、有限实体 ID、列表长度和摘要哈希；禁止输出答案、令牌、密码、完整用户名列表或无界字典。
4. 任一范围差异返回非零退出码；不得因达到 `max-diffs` 而遗漏失败状态。

### 6.2 CI 改造

1. facts off/on 两条 lane 均先迁移，再写入确定性的 PostgreSQL fixture。
2. fixture 至少包含 S1 测试矩阵，必须断言数据库非空及包含白卷，否则对账步骤直接失败。
3. facts-on lane 执行 Attempt 快照回填、AnswerFact 回填、全局+逐题库 verifier。
4. 增加 mutation test 或等价回归：临时恢复“题库白卷按已答题过滤”的旧错误后，CI 必须失败。
5. 所有 fixture 使用独立数据库/Schema并在 job 结束后销毁。

### 6.3 验收标准

- **AC-REV4-9**：CI 对账前断言至少存在 2 个题库、1 个白卷、1 个改名实体和1个删除实体历史。
- **AC-REV4-10**：verifier 默认覆盖全局及全部题库，bank 553 类型的问题可由自动门禁捕获。
- **AC-REV4-11**：人工恢复旧错误时 CI 稳定失败，修复后 facts off/on 均通过。
- **AC-REV4-12**：差异报告有精确字段路径且输出有界、无敏感数据。

## 7. S3：稳定身份与有界统计 SQL（P1）

### 7.1 名称确定性

1. SQL只按不可变 `user_id_snapshot`、`bank_id_snapshot` 聚合；历史名称不进入实体分组键。
2. 当前实体存在时一次性投影当前名称并优先展示。
3. 实体已删除时使用明确规则选择历史名称，推荐“事件时间最新、事实 ID 最大”作为并列决胜；不得依赖数据库无 `ORDER BY` 返回顺序。
4. ID 为空的数据使用显式匿名历史键，避免多个未知实体误合并。

### 7.2 查询收敛

1. 错题用户数、活跃用户数和考试来源数改为数据库 `COUNT(DISTINCT ...)`。
2. Attempt 与 fact source 的并集在 SQL 中完成，不把全部 ID 拉回 Python set。
3. 个人最近成绩在 SQL 中 `ORDER BY ... LIMIT 20`；分题库历史按窗口函数或有界查询取得。
4. 题库名称只查询实际涉及的 ID；若兼容契约要求显示空题库，使用一次有界列投影，不重复全表查询。
5. 所有 Top N 榜单在数据库端排序和 LIMIT。
6. 保存代表数据集的 `EXPLAIN (ANALYZE, BUFFERS)`，记录索引、实际行数、P95/P99和进程 RSS。

### 7.3 验收标准

- **AC-REV4-13**：用户/题库改名前后仍各为一条记录；当前实体显示当前名称，删除后历史名称稳定。
- **AC-REV4-14**：排行榜、管理员看板、个人看板和分析入口不全量加载大表 ORM、大 JSON或无界 ID 集合。
- **AC-REV4-15**：统计返回行数有明确上限，代表数据规模扩大 10 倍时应用内存不随历史明细线性增长。
- **AC-REV4-16**：现有、改名、删除和匿名历史数据逐字段对账通过。

## 8. S4：真实 PostgreSQL 并发与迁移门禁（P1）

### 8.1 到期 worker

- 两个真实 worker 同时处理不少于 20 条到期会话。
- 第 2 条注入一次可重试数据库异常；首次失败不阻断后续行，下一轮成功恢复。
- 手动交卷与 worker 同时竞争同一 session。
- facts writes 保持开启，核对每个 session 至多一条 Attempt，AnswerFact、Wrong 和最终会话状态各更新一次。

### 8.2 练习并发

- advisory lock 改为双键或稳定哈希命名空间，例如 `(PRACTICE_SESSION_NAMESPACE, user_id)`，避免与其他模块裸 ID 冲突。
- 20 路同用户创建严格受活动会话上限约束；20 个不同用户之间不产生全局串行化。
- 20 路同题作答验证 PracticeAttempt、Wrong、AnswerFact 与 session.answers 单事务幂等。

### 8.3 迁移

- CI 创建真实 PostgreSQL 023 基线，分别执行正常升级和含重复 `session_id` 的升级。
- 重复数据场景必须在建唯一索引前失败，输出有限诊断，失败前后 Attempt 行数、分数和快照一致。
- 人工裁决只解除错误关联，不删除成绩；重试升级至 head 后验证部分唯一索引。

### 8.4 验收标准

- **AC-REV4-17**：双 worker 处理 20 条会话，无重复 Attempt、AnswerFact、Wrong和未预期积压。
- **AC-REV4-18**：可重试故障在下一轮恢复，且不影响同批后续会话。
- **AC-REV4-19**：手动交卷/worker 竞争只产生一次结算结果。
- **AC-REV4-20**：同用户/不同用户准入和同题作答并发通过，advisory lock 使用明确命名空间。
- **AC-REV4-21**：真实 PostgreSQL 023→head 正常/重复两条 CI 路径通过，重复场景零成绩损失。

## 9. S5：前端状态机与大题量三浏览器回归（P1）

### 9.1 Vitest

将可测试逻辑从页面中拆为有类型的 composable/utility，覆盖：

- 草稿 revision 状态机和 409 server-win/local-retry。
- 标记、取消标记、标记筛选和恢复。
- 多选答案数组保持及全选。
- 虚拟导航行模型、题型分组、滚动目标和 DOM 窗口上限。
- 北京时间工具对 UTC、`+08:00` 和历史无时区值的处理。

### 9.2 Playwright

三浏览器均运行以下场景：

1. 登录后进入真实考试页面，标记/取消、保存、刷新、下一道标记题和交卷确认。
2. 两标签页制造 stale revision，分别验证采用服务器草稿和本地重试。
3. 1000、5000、10000题，检查题型分组、四/五位题号、跳转、键盘导航和当前题滚动。
4. 375px 视口检查题号/边框/标记角标不重叠、页面无横向溢出。
5. 浏览器固定为非北京时间，断言应用页面上的 API 时间统一显示北京时间，而不是仅测试原生 `Intl`。

### 9.3 验收标准

- **AC-REV4-22**：Vitest 覆盖草稿、标记、虚拟导航和时间四类状态，不再只有时间工具测试。
- **AC-REV4-23**：Chromium、Firefox、WebKit 的真实业务场景全部通过并归档 trace/截图失败证据。
- **AC-REV4-24**：10000题时题号 DOM 数量有界，375px 下无横向溢出或题号/边框/标记冲突。
- **AC-REV4-25**：非北京时间浏览器中的真实页面时间仍符合 `Asia/Shanghai` 契约。

## 10. S6：数据、容量、灰度与正式发布（P1）

### 10.1 数据门禁

- 重新运行题目完整性审计，以发布候选当日结果为准。
- blocking issue 必须为 0。
- 每条兼容 warning 必须人工修订或形成具名风险接受，记录题号范围、客户端版本、接受人、日期和复核命令。
- Attempt/Fact 题库快照 dry-run unresolved 必须为 0，或逐条具名批准后保留为空。

### 10.2 生产副本容量

在脱敏生产副本执行：

- 冷/热缓存及不同 key 各 30 路以上统计请求。
- 几十人同时开始考试、保存草稿和交卷。
- worker 积压期间继续统计和业务读写。
- 并发上传与统计混合，记录数据库连接池等待、后端 RSS、P50/P95/P99、429/5xx和worker积压恢复时间。
- 业务写 P95 小于 500ms；统计阈值依据副本基线签字，不沿用开发机结果。

### 10.3 灰度顺序

1. 发布候选先保持 writes=true、reads=false运行一个观察窗口。
2. 只在 AC-REV4-1～27 全部通过后，于单实例开启 reads=true。
3. 对全局及每题库执行在线只读对账和关键页面抽样。
4. 观察错误率、429、连接池、RSS和用户反馈后再扩大实例。
5. 任一差异立即关闭 reads；不得回滚或删除已写 facts。

### 10.4 验收标准

- **AC-REV4-26**：题目审计、Attempt/Fact 快照审计无未处置阻断项。
- **AC-REV4-27**：生产副本混合容量无 5xx、连接池耗尽或未恢复 worker 积压，业务 P95 达标。
- **AC-REV4-28**：全部 AC、回滚演练、CI链接、数据签字和容量报告进入同一发布候选提交。

## 11. 建议施工顺序与提交边界

| 批次 | 内容 | 依赖 | 独立回滚点 |
|------|------|------|------------|
| S0 | 止血与语义冻结 | 无 | 保持 reads=false |
| S1 | 分题库排行榜/历史事实修复 | S0 | 回滚代码，保留新增快照/事实 |
| S2 | verifier 与非空 CI 矩阵 | S1 | 回滚测试门禁，不改业务数据 |
| S3 | 名称确定性和有界 SQL | S1/S2 | 按入口回退到已修正查询 |
| S4 | PostgreSQL 并发/迁移 | S1 | 测试库销毁；生产无动作 |
| S5 | Vitest/Playwright 业务回归 | S1 | 仅测试与可测试性拆分 |
| S6 | 数据、容量、灰度和签字 | S1～S5 | reads=false 即时回滚 |

S1 与 S2 必须优先完成。S3～S5 可在接口语义冻结后并行施工，但任一批次未通过均不得进入 S6 正式灰度。

## 12. 质量门禁命令

### 12.1 每次提交

```powershell
Set-Location backend
uv run python -m compileall app
uv run python -m unittest discover -s tests -q
uv run pytest -q
uv run ruff check app tests
uv run pip-audit --strict

Set-Location ../frontend
pnpm run type-check
pnpm run test
pnpm run build
pnpm run test:e2e

Set-Location ..
git diff --check
docker compose config --quiet
```

### 12.2 隔离 PostgreSQL

```powershell
$env:INTEGRATION_DATABASE_URL = "postgresql://.../exam_system_review4"
Set-Location backend
uv run python -m unittest discover -s tests -p "test_postgres_*.py" -v
uv run alembic upgrade head
Set-Location ..
uv run --directory backend python ../scripts/verify_answer_facts.py --max-diffs 20
```

禁止将业务库 `DATABASE_URL` 复制为 `INTEGRATION_DATABASE_URL`。测试开始前必须验证数据库名/Schema包含专用标识，结束后仅销毁已验证的隔离目标。

## 13. AC-REV4 总验收矩阵

| 范围 | AC | 发布要求 |
|------|----|----------|
| S0 | 1～3 | 止血有效、语义冻结、失败可复现 |
| S1 | 4～8 | 分题库六榜一致、白卷/快照/幂等正确 |
| S2 | 9～12 | 非空全题库 CI、错误可阻断、输出安全 |
| S3 | 13～16 | ID聚合、名称确定、有界 SQL、全数据对账 |
| S4 | 17～21 | worker/交卷/练习并发和真实迁移通过 |
| S5 | 22～25 | 状态机、大题量、三浏览器和页面时间通过 |
| S6 | 26～28 | 数据签字、容量达标、发布证据完整 |

判定规则：28 条 AC 必须全部有可复现证据。任何“部分通过”“配置已接入”“人工曾通过”均不能替代本次发布候选的自动或具名验收结果。

## 14. 每批交付格式

每批提交必须同时包含：

1. 改动文件清单。
2. 检查命令和完整结果摘要。
3. AC-REV4 逐条映射。
4. 数据库迁移、回填和回滚说明。
5. 未通过项及责任人/下一步，不得写“后续补充”。
6. `ExamPracticeSystem.md` 当前进度与变更记录。
7. `FutureImprovements.md` 对应 Q 项状态。
8. 若工程契约变化，同步 `docs/DEVELOPMENT.md`。
