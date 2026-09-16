# 第五轮代码与发布门禁审计报告

最后更新：2026-09-15

> **第六轮验收覆盖（2026-09-16）**：本报告保留第五轮发现和施工方追加记录；当前最新发布判定见 `Review6AcceptanceReport.md`。第六轮重新打开 AUD5-01/Q28，并继续判定 AUD5-02、Playwright 与 AC-REV4-26～28 未通过。

## 1. 文档目的

本文记录 2026-09-15 在提交 `a3fcfa5`、`c03c8e4`、`a9ed2a6` 基础上完成的第五轮只读审计，纠正 `Review4ConstructionPlan.md` 中部分缺少充分证据或与验收原文冲突的“已通过”结论。

截至第五轮审计时，本报告是发布判断和下一轮修复排期的审计基线。`Review4ConstructionPlan.md` 继续保留其需求、施工顺序和历史证据；当前发布状态统一以顶部所指的第六轮验收报告为准。

## 2. 审计结论

当前结论：**不可发布，不得开启 `STATISTICS_FACT_READS=true`**。

在既有部署策略未被新的运行证据推翻前，应继续保持：

- `STATISTICS_FACT_WRITES=true`
- `STATISTICS_FACT_READS=false`
- Alembic `030 (head)`

本轮确认已有改进包括：题库归属统一、白卷统计语义修复、非空逐题库对账、展示名称解析器、advisory lock 命名空间、草稿状态机与 Vitest 基础覆盖。这些成果继续有效，但不能覆盖下列重新打开的安全、性能、迁移和验收缺口。

## 3. 审计范围与方法

### 3.1 审计对象

- 最近三次提交及当前 `main` 工作树。
- `rankings.py`、`analysis.py`、`users.py`、`statistics_facts.py` 的统计读路径。
- AnswerFact 对账与 CI fixture 脚本。
- PostgreSQL 并发和 023→head 迁移测试。
- `examDraft.ts`、`ExamDetail.vue`、虚拟题号导航及 Playwright 配置。
- `Review4ConstructionPlan.md` 的 AC-REV4-1～28 状态与代码/测试证据映射。

### 3.2 审计边界

- 本轮未修改业务代码、配置或数据库。
- 未在业务库执行造数、回填、删除、迁移或高并发探针。
- 未执行可能造成统计服务压力的全库 verifier。
- 本机未配置隔离 PostgreSQL，因此 PostgreSQL 专项测试在普通测试中跳过。
- 当前环境没有 Node、pnpm 和 `frontend/node_modules`，前端 type-check、Vitest、build 与 Playwright 未在本轮重跑；文档所列既有前端结果仅作为历史证据引用。

## 4. 审计发现

### AUD5-01（P1）：CI fixture 缺少隔离库硬保护

**证据**：`scripts/seed_parity_fixture.py:72-85,254-261`。

`_reset()` 会删除 AnswerFact、PracticeAttempt、Attempt、Exam、Question、QuestionBank、User 中所有 `id >= 9000` 的行，然后写入固定 ID fixture。脚本直接使用 `SessionLocal`，没有验证数据库名/Schema 是否包含隔离标识，也没有显式 `--allow-reset` 或一次性确认参数。

**影响**：误连业务库时会删除真实历史事实、考试记录、题目、题库和用户；外键级联或 `SET NULL` 可能扩大损失范围。CI 当前连接隔离库只能降低既有 workflow 风险，不能保证脚本被人工调用时安全。

**验收要求**：

1. 默认拒绝执行删除和写入。
2. 同时满足“数据库名/Schema 隔离标识校验”和显式破坏性参数后才允许 reset。
3. 拒绝路径必须在提交事务前退出，并增加错误数据库名、缺少参数和正确隔离库三类测试。

### AUD5-02（P1）：facts 统计路径仍按历史明细线性物化

**证据**：

- `backend/app/api/v1/rankings.py:98-140`：排行榜将全部用户/历史名称分组取回 Python，再排序截取 Top 10。
- `backend/app/api/v1/analysis.py:593-606`：管理员看板按 `source_type/source_id` 拉取全部历史来源。
- `backend/app/api/v1/analysis.py:645-654`：在 Python 构造全量 `exam_source_ids`，再发出大 `IN (...)` 查询。
- `backend/app/api/v1/analysis.py:692-709`：一次性加载全部无法归属的练习来源。
- `backend/app/api/v1/users.py:614-622`：个人看板按每个 source 分组加载事实行。
- `backend/app/api/v1/users.py:645-655`：加载用户全部历史 Attempt 后才在 Python 截取最近 20 条。

**影响**：虽然不再读取部分大 JSON，查询返回行、Python 字典/集合和 SQL 参数仍会随历史 Attempt、PracticeAttempt、AnswerFact 和名称变化数量线性增长，冷缓存或频繁请求时仍可能放大内存、连接占用和后端阻塞风险。

**纠偏结论**：AC-REV4-14、AC-REV4-15 未通过，Q25 重新打开。

**验收要求**：Top N 必须在 PostgreSQL 排序并 LIMIT；管理员活动统计直接按稳定用户 ID 聚合；个人最近成绩使用窗口函数或每题库有界查询；不得把全量 source ID 拉回 Python；使用 1×/10× 代表数据记录 EXPLAIN、实际返回行、RSS、P95/P99。

### AUD5-03（P1）：重复 Attempt 的迁移恢复用例破坏单次考试语义

**证据**：`backend/tests/test_postgres_migration_lanes.py:273-305`。

重复车道将 88 分与 77 分求和为一条 165 分 Attempt，覆盖保留行的 `score/total_score`，再删除另一条历史 Attempt。该操作与 `Review4ConstructionPlan.md`“只解除错误关联、不删除成绩、不覆盖历史成绩”的要求冲突。

**影响**：即使数值总和不变，仍会丢失一次考试实体及其答案、快照、时间和单次成绩语义；165 分记录也不再是合法的原始考试结果。

**纠偏结论**：迁移 024 的只读阻断行为有效，但 AC-REV4-21 的“重复场景零成绩损失并恢复通过”未完成，Q21 重新打开。

**验收要求**：保留两条 Attempt 和原始分数/快照，只修正或解除错误 `session_id` 关联；测试需逐字段比较前后两条历史记录，并验证随后可升级至 head。

### AUD5-04（P1）：AC-REV4-17/18 的 PostgreSQL 证据不足

**证据**：`backend/tests/test_postgres_concurrency.py:160-208`。

- 双 worker 20 会话用例在 `171-183` 行主动关闭 `STATISTICS_FACT_WRITES`，只验证 20 条 Attempt 和会话状态，没有验证 AnswerFact/Wrong 恰写一次。
- 故障用例构造永久畸形会话并将其隔离为 `expired`，没有注入可重试数据库异常，也没有验证下一轮恢复该失败会话。

**纠偏结论**：AC-REV4-17、AC-REV4-18 未通过；Q18 保持打开。代码中的逐条 `SKIP LOCKED`、独立事务和异常重试设计可以保留，但不能用实现意图替代运行证据。

### AUD5-05（P2）：verifier 报告并非严格有界

**证据**：`scripts/verify_answer_facts.py:78-84,159-173,280-291`。

`_shape()` 会递归返回字典的全部 key，`failed_scopes` 会为所有失败题库/用户持续追加。`--max-diffs` 只限制 `samples`，不限制 shape 与失败范围列表。

**影响**：大规模差异时归档输出仍会随数据量膨胀，可能暴露过多实体 ID，并消耗额外内存和日志空间。

**纠偏结论**：AC-REV4-12 仅部分通过。CI 非空 fixture、默认全题库遍历和非零退出码成果继续有效。

### AUD5-06（P2）：管理员最近提交绕过统一展示名解析

**证据**：`backend/app/api/v1/analysis.py:719-739`。

`recent_submissions` 直接返回 `Attempt.username_snapshot`，没有调用 `UserNames`。用户改名后，管理员活跃榜可能显示当前名称，而最近提交仍显示历史名称；没有 AnswerFact 的白卷更容易不进入既有名称观察集合。

**纠偏结论**：AC-REV4-13 仅部分通过，Q23 部分重新打开。现有测试覆盖排行榜、管理员 user_activity 和题库名称，但未覆盖 `recent_submissions`。

### AUD5-07（P2）：核心浏览器业务链路仍未自动验收

**证据**：`frontend/e2e/smoke.spec.ts:3-24`、`frontend/src/pages/ExamDetail.vue:284-289`。

Playwright 目前只有未登录跳转和直接调用浏览器 `Intl.DateTimeFormat` 两类 smoke。多选“全选”仍是页面内联逻辑，没有 Vitest 或真实浏览器用例；标记/revision/大题量/375px/真实页面时间也未进入 E2E。

**影响**：后端集合判分单测通过不能证明“用户点击全选→草稿同步→交卷→判分”端到端链路已关闭。历史 Edge canary 可以作为参考，但不能替代当前发布候选三浏览器自动证据。

**纠偏结论**：AC-REV4-23～25 未通过；AC-REV4-22 的纯函数单测成果保留，但不扩张为端到端通过。

## 5. AC-REV4 纠偏矩阵

| AC | 第五轮判定 | 说明 |
|----|------------|------|
| 1～3 | 保留通过 | 止血开关与语义冻结已有证据；当前仍不得开启 reads |
| 4～5 | 保留通过 | 白卷与 bank 553 逐字段差异已修复 |
| 6 | 部分通过 | 缺独立 unresolved 有限清单 |
| 7～11 | 保留通过 | facts 标量投影、幂等回填、非空 CI 与 mutation guard 有证据 |
| 12 | **部分通过** | `max-diffs` 不限制 shape 和 failed_scopes |
| 13 | **部分通过** | 管理员最近提交仍显示历史 snapshot 名 |
| 14～15 | **未通过** | 多条 facts 路径仍按 source/历史 Attempt 线性物化；无 10× 内存证据 |
| 16 | 保留通过 | 既有数据两条读路径对账一致；不代表容量合格 |
| 17～18 | **未通过** | facts 写入关闭；未注入可重试数据库异常或证明下一轮恢复 |
| 19～20 | 保留通过 | 手动交卷竞争和练习命名空间锁/同题幂等已有隔离 PG 证据 |
| 21 | **部分通过** | 迁移阻断安全，当前恢复用例删除并覆盖历史 Attempt |
| 22 | 保留通过 | 草稿、标记、导航和时间纯函数测试已有历史证据；本轮未重跑前端 |
| 23～25 | **未通过** | 仅有两个 smoke，没有真实业务矩阵 |
| 26～28 | **未通过** | S6 数据、容量、灰度和具名签字未施工 |

`Review4ConstructionPlan.md` 中“AC-REV4-13～22 已全部闭环”的结论失效。下一轮不得仅通过修改文字恢复“通过”，必须提供与 AC 原文一致的可复现证据。

## 6. 本轮质量门禁

| 检查 | 结果 |
|------|------|
| `backend/.venv/Scripts/python.exe -m compileall app` | 通过 |
| `backend/.venv/Scripts/ruff.exe check app tests` | 通过，`All checks passed!` |
| `python -m unittest discover -s tests -q` | 105 项通过，8 项 PostgreSQL 测试跳过 |
| `python -m pytest -q` | 97 passed、8 skipped、31 subtests passed；另有 Pydantic 弃用与 pytest cache 权限 warning |
| 维护脚本 `py_compile` | 通过 |
| `git diff --check` | 通过 |
| `docker compose config --quiet` | 退出码 0；读取用户 Docker config 时有权限 warning |
| 前端 type-check/Vitest/build/Playwright | 本轮未运行：Node、pnpm、node_modules 不可用 |
| 隔离 PostgreSQL 专项 | 本轮未运行：普通测试中 8 项按环境跳过 |
| 业务库审计/回填/压测 | 未运行，业务库零写入 |

后端基础门禁通过只说明静态语法和现有单元测试没有回归，不能覆盖本报告列出的测试矩阵空白和性能上界问题。

## 7. 发布判定与下一轮顺序

### 7.1 发布阻断项

1. AUD5-01 fixture 破坏性保护。
2. AUD5-02 统计 SQL 有界化及 10× 数据证据。
3. AUD5-03 重复 Attempt 无损裁决。
4. AUD5-04 facts 开启的双 worker 与可重试故障恢复。
5. AUD5-05 verifier 严格有界输出。
6. AUD5-07 三浏览器真实业务回归。
7. AC-REV4-26～28 的题目审计、生产副本容量、灰度和具名签字。

### 7.2 建议施工顺序

1. 先修 fixture 安全保护，防止后续测试误伤数据。
2. 修正 verifier 上界和迁移重复数据裁决，恢复可信门禁。
3. 将排行榜、管理员看板和个人看板收敛为 PostgreSQL 有界聚合。
4. 补 AC17/18 的真实 PostgreSQL 故障注入与逐表唯一性断言。
5. 修复管理员最近提交名称并增加两条读路径契约测试。
6. 增加三浏览器全选判分、标记/revision、大题量和页面时区 E2E。
7. 在脱敏生产副本执行数据/容量验收，再进入单实例 reads 灰度。

## 8. 本轮文档交付

### 8.1 改动文件

- `docs/requirements/Review5AuditReport.md`：新增本轮完整审计报告。
- `docs/requirements/FutureImprovements.md`：纠正 Q18/Q21/Q23/Q25 状态并新增审计问题。
- `docs/requirements/ExamPracticeSystem.md`：追加第五轮审计变更记录。
- `docs/requirements/Review4ConstructionPlan.md`：增加已被本报告纠偏的醒目标记。

### 8.2 功能验收映射

- AC-REV4-12～15：对应 AUD5-02、AUD5-05、AUD5-06。
- AC-REV4-17～21：对应 AUD5-03、AUD5-04。
- AC-REV4-22～25：对应 AUD5-07。
- AC-REV4-26～28：保持未验收。

### 8.3 风险说明

本轮仅形成审计文档，没有修复上述问题。任何部署、回填、迁移或 reads 灰度都不得把本报告的“建议施工”误认为已完成。

---

## 9. 后续施工与验收结果（2026-09-15，AUD5 施工批）

本节由施工方追加，不修改第 4～7 节的审计发现与判定，只记录**之后是否已提供与 AC 原文一致的可复现证据**。第 5 节纠偏矩阵中与本节冲突的行以本节为准。

### 9.1 逐项状态

| 审计项 | 状态 | 证据 |
|--------|------|------|
| AUD5-01 fixture 隔离库硬保护 | **已关闭** | `scripts/seed_parity_fixture.py` 新增 `target_guard_problems()` 纯函数与双条件闸（`--allow-reset` + 数据库名/Schema 隔离标识），可选 `--expect-database`；校验在任何 DML 之前，拒绝时退出码 3。隔离库实测：无 `--allow-reset` → 退出 3 且预留区行数保持 0（`reserved_rows_total=0`，六张表逐表为 0）；`--expect-database` 不匹配 → 退出 3；两条件满足 → fixture ready。新增 `backend/tests/test_seed_fixture_guard.py` 8 项，含"没有任何标识匹配业务库名 `exam_system`"的守护。CI `backend` job 数据库名改为 `exam_system_ci`，seed 步骤改为 `--allow-reset --expect-database exam_system_ci` |
| AUD5-05 verifier 严格有界输出 | **已关闭** | `_shape()` 限制 key 数（20）与深度（3）并输出 `__truncated_keys__`；`_Reporter` 的 `failed_scopes` 有上限（50），同时给出精确的 `distinct_failed_scopes` 与 `failed_scopes_truncated`，修复了"scope 被挤出列表后被重复计数"的缺陷；报告新增 `report_bounds`。新增 `backend/tests/test_verify_answer_facts_bounds.py` 14 项，含 100× 输入下负载不增长（差值 ≤10 字符且 <2000）与"`--max-diffs` 不能掩盖失败"。隔离库实跑报告显示 `report_bounds` 与 `distinct_failed_scopes` 字段，`match=true` |
| AUD5-03 重复 Attempt 无损裁决 | **已关闭** | `test_postgres_migration_lanes.py` 重复车道改为把冗余行的 `session_id` 置 `NULL`（部分唯一索引 `WHERE session_id IS NOT NULL`），**保留两条 Attempt 与 88/77 原始分数**；逐列比较裁决前后两条历史记录（除 `session_id` 外不得有任何差异）、断言恰一条保留关联、分数和保持 165，随后可升级 head。迁移 024 报错信息改为给出该无损指引。隔离库 `Ran 9 tests, OK` |
| AUD5-04 AC-REV4-17/18 证据 | **已关闭** | 20 会话双 worker 用例改为 `STATISTICS_FACT_WRITES=True`，10 对 10 错，断言每会话恰 1 Attempt、恰 1 AnswerFact（`(source_id, question_id_snapshot)` 不重复）、Wrong 只覆盖答错用户且 `wrong_count=1`、重复 sweep 零写入；新增 `test_retryable_failure_recovers_on_the_next_sweep` 注入一次 `OperationalError`，断言该会话保持 `active`（未被隔离为 `expired`）、同批其它会话仍结算、**下一轮** sweep 结算成功且仅一条 Attempt |
| AUD5-06 管理员最近提交名称 | **已关闭** | `analysis.py` 两条读路径都把最近提交纳入观察阶段后再经 `UserNames` 解析；`user_id` 统一由 `_recent_user_id` 按不可变快照优先（facts 路径原先偏好 live id，与旧路径不一致）；排序补 `Attempt.id DESC` 决胜。新增 5 项测试，含"只有白卷的已改名 live 用户"这一可证伪场景（修复前会回退到旧快照名）与 id 快照优先、确定性排序 |
| AUD5-02 facts 统计路径有界化 | **未施工**（保留未通过） | 见 9.2。AC-REV4-14/15 维持未通过 |
| AUD5-07 三浏览器业务链路 | **部分关闭** | 多选"全选/清除/选项归一化/错选高亮"已抽到 `frontend/src/utils/multipleChoice.ts` 并补 18 项 Vitest，`ExamDetail.vue` 改为委托（含零选项题的禁用行为**按原样保留**，避免纯抽取改变行为）。Playwright 三浏览器矩阵（AC-REV4-23～25）仍未施工，需 GitHub Ubuntu `install --with-deps` |

### 9.2 AUD5-02 未施工的说明

AUD5-02 点名的 6 处线性物化仍未改动：`rankings.py` 全量分组后 Python 排序截 Top10、`analysis.py` 的全量 source 分组 / Python 构造全量 `exam_source_ids` 再大 `IN` 查询 / 一次性加载全部无法归属练习来源、`users.py` 按 source 分组加载全部事实行与加载用户全部历史 Attempt 后 Python 截取 20。

未在本批施工的理由，不是"不可施工"，而是无法同时满足 AC-REV4-14/15 的**另一半**要求：AC 原文要求"代表数据规模扩大 10 倍时应用内存不随历史明细线性增长"，这需要 1×/10× 代表性数据集的 `EXPLAIN (ANALYZE, BUFFERS)`、实际返回行、RSS 与 P95/P99 归档。仅改查询而不提供该规模证据，仍然只能判"部分通过"，却会在提交中引入一个跨三个统计模块、且必须维持 `match=true` 的聚合重构风险——属于本报告 §7.1 的发布阻断项，不应以"代码已写"结项。

下一步建议按本报告 §7.2 第 3 步单独成批：先构造 1×/10× 数据集与测量脚本，再逐入口把 Top N、排名与个人历史改为 PostgreSQL 有界聚合，每一步都用 `verify_answer_facts.py` 的 `match=true` 与 10× 内存曲线双重验证。

### 9.3 本批质量门禁（实测）

| 检查 | 结果 |
|------|------|
| 后端 `compileall` | 通过 |
| 后端 Ruff（`check app tests`） | `All checks passed!` |
| 后端 unittest | **133 项 OK（9 项 PostgreSQL 跳过）**（原施工表误写为 127/8；由第六轮同提交复验纠正） |
| 隔离 PostgreSQL `test_postgres_*` | **Ran 9 tests, OK** |
| 隔离库 facts 对账 | `match=true`、`total_differences=0`、`scopes_checked=4`、`failed_scopes=[]`、退出 0 |
| 隔离库 fixture 拒绝路径 | 无 `--allow-reset` → 退出 3、预留区零写入；`--expect-database` 不匹配 → 退出 3 |
| 前端 `vue-tsc -b --noEmit` | 退出 0 |
| 前端 Vitest | **4 文件 71 项通过**（较上批 53 项 +18） |
| 前端 `vue-tsc -b && vite build` | 退出 0 |

第 6 节记录的"前端与隔离 PostgreSQL 本轮未运行"仅适用于**审计当时**；上表是本批施工后的实测结果。

### 9.4 发布判定

**结论不变：不可发布，不得开启 `STATISTICS_FACT_READS=true`。** 仍保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`、Alembic `030 (head)`。本批关闭了 AUD5-01/03/04/05/06，部分关闭 AUD5-07；剩余的发布阻断项为 AUD5-02（含 AC-REV4-14/15）、AUD5-07 的 Playwright 部分（AC-REV4-23～25）与 AC-REV4-26～28（数据/容量/灰度/签字）。
