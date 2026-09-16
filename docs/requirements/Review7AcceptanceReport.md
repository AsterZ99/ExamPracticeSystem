# 第七轮代码审计、014 迁移验收与上线门禁报告

最后更新：2026-09-16

> **当前状态（2026-09-16，唯一入口）**：本报告的结论与 §10 施工关闭记录已被第八轮审查部分撤回，最新判定以 [`Review8AuditReport.md`](./Review8AuditReport.md) 为准——系统仍**不可发布**；R7-S0～S2 的"代码侧关闭"因 AUD8-01～03（镜像不含发布脚本、release-check 假绿风险、统计无界读）被撤回并由第八轮 R8-S0/S1/S2 重新施工。本报告其余内容仅作审计与施工历史记录，与 Review8 冲突时以 Review8 为准。

## 1. 审计目标与结论

本轮复核提交 `db4c70a` 对第六轮 AUD6 问题的施工结果，并把线上数据库实际版本 **Alembic 014** 作为发布起点，检查 `014 → 030 (head)` 的迁移、回填、失败恢复和上线流程。

**当前仍不可直接上线，也不得开启 `STATISTICS_FACT_READS=true`。** 建议继续保持：

- `STATISTICS_FACT_WRITES=true`
- `STATISTICS_FACT_READS=false`
- 目标 Alembic 版本 `030 (head)`

本轮确认 `014 → 030` 的迁移代码在代表性小型 PostgreSQL 隔离数据上可以成功，重复 `session_id` 会让整个升级事务安全回滚到 `014`，无损解除错误关联后可重试成功。但现有 CI 只自动覆盖 `023 → head`，未覆盖线上真实起点；升级 runbook 也没有编排迁移前检查、回填、对账与失败即停。因此现阶段只能判定“迁移链基本可行”，不能判定“线上 014 数据已具备可发布保证”。

## 2. 范围与安全边界

- 复核提交：`db4c70a fix(review6): harden fixture guard, wire multi-select normalisation, unify exam names`。
- 代码范围：fixture guard、多选草稿、考试排名/CSV 展示名、统计查询、CI、Alembic `015～030`、部署与回填脚本。
- 本轮创建两个具名一次性数据库：`exam_system_audit014_20260916`、`exam_system_audit014dup_20260916`；全部验证结束后已删除并确认不存在。
- 审计命令没有连接或写入业务数据库；没有执行生产造数、生产迁移或生产压测。
- 前端 Node/Corepack 在当前宿主环境不可用，本轮不把提交说明中的前端结果冒充为独立复跑结果。

## 3. 第七轮发现

### AUD7-01（P0）：线上真实起点 014 尚未进入持续迁移门禁

**证据**：`backend/tests/test_postgres_migration_lanes.py` 明确以 `BASE_REVISION = "023"` 建立正常与重复车道；CI 注释和 `docs/DEVELOPMENT.md` 也只声明 `023 → head`。线上实际数据库为 `014`，因此迁移 `015～023` 的数据回填、外键改造、题目分值迁移和会话状态迁移不在自动回归范围内。

**本轮隔离实证**：

- 正常车道：在真实 PostgreSQL 建立 `014`，写入 2 用户、2 题库、3 题目、2 试卷、2 ExamSession、2 Attempt、1 PracticeAttempt、1 KnowledgeSupplement 后升级到 `030`；行数全部保持，Attempt 分数和保持 5，固定试卷 `question_score_map={301:2,302:3}`，身份/题库/题目快照均补齐。
- 重复车道：`014` 中两条 Attempt 共用一个 `session_id`，分数分别为 88/77。升级在 024 明确失败，数据库仍为 `014`、2 行和 165 分保持、015 的表和 018 的删列均未提交；仅把冗余 Attempt 的 `session_id` 置空后重试，成功到 `030`，两行、88/77 与 165 分均保持，部分唯一索引生效。

**判定**：迁移事务安全性和小样本正常路径通过，但发布门禁未闭环。必须把 `014 → head` 正常/重复车道固化为本地/容器可一键重复执行的发布检查，并在**线上备份恢复出的隔离副本**上取得同版本、同规模数据证据；完整 CI 接入按本报告第 4 节的业务决策后移。

### AUD7-02（P1）：升级 runbook 没有形成失败即停的迁移/回填闭环

**证据**：

- `backend/app/main.py#lifespan` 只执行 `alembic upgrade head` 和管理员种子，不执行 Attempt 题库快照回填、answer facts 回填或 parity verifier。
- `README.md` 的已有实例升级流程在 `docker compose up -d --no-build` 和查看日志后结束，没有要求确认原版本、运行 024 重复预检、执行回填、检查 unresolved、执行全局及逐题库对账和归档结果。
- 在实际 backend 容器直接执行 `scripts/backfill_attempt_bank_snapshots.py --dry-run` 得到 `ModuleNotFoundError: No module named 'app'`；加 `PYTHONPATH=/app` 后才成功。`backfill_answer_facts.py` 已有 `/app` fallback，但两个脚本的容器可执行性不一致。
- 一组普通 shell 命令没有 `set -e` 时，快照脚本失败后 facts 回填和 verifier 仍继续执行并返回成功，可能制造“升级完成”的假象。
- `030` 刚迁移完成时 `answer_facts` 仍为 0；只有显式运行 backfill 后本轮样本才生成 3 条 facts，并获得 `match=true`、`total_differences=0`。

**判定**：新增 Q33。上线前需要一个单一、可重试、失败即停且产出 JSON 报告的 `014 → head` 发布编排入口；任何一步非零都不得启动应用流量。

### AUD7-03（P1）：AUD6-02 的“消除 2 处线性物化”被高估

**证据**：`analysis._compute_admin_dashboard_from_facts()` 虽把 Python 构造 `exam_source_ids` + 大 `IN` 改成数据库半连接，但随后仍通过 `.all()` 把所有带 fact 的 `(Attempt.id, score)` 拉回并构造全量 `exam_scores` 字典；同函数的 `activity_rows` 也仍按 `source_type/source_id` 对全部历史分组后 `.all()`，再在 Python 构造用户聚合与 Top 20。

只有“无法归属的练习来源残差”真正收敛为单标量 SQL。半连接消除了巨大参数列表，但没有让应用返回行数或内存对历史规模有界。

**判定**：Q31、AC-REV4-14～15 继续未通过；本批应表述为“1 处有界化完成、1 处仅改善 SQL 传参形式”，不是“6 处消除 2 处”。

### AUD7-04（P1）：Q32 只能部分关闭，草稿状态和 payload 仍未规范化

**证据**：`ExamDetail.vue#getArrAnswer()` 通过 `selectionForQuestion()` 返回用于复选框显示的临时数组，但没有把结果写回 `answers.value`：

- `isAnswered()` 仍直接检查原始 `answers.value[String(qid)]`；旧值为 `"X"` 或只包含已删除选项时，导航仍显示已答，而复选框显示为空。
- `persistLocalDraft()`、`syncServerDraft()` 和 `doSubmit()` 都对原始 `answers.value` 执行 `cloneAnswers()`，因此旧字符串、重复值和过期选项仍会进入本地草稿、服务端草稿和交卷 payload。
- 新增 25 项 Vitest 只覆盖纯函数，没有覆盖页面恢复后状态、导航、PUT payload、POST payload 和服务端判分的一致性。
- 含逗号选项仍按逗号猜测拆分，已知存量 warning 尚未完成管理员处置。

**判定**：Q32 重新打开为“部分修复”。合法旧值 `"A,C"` 的复选框恢复和全选集合判断已修复；状态规范化、失效选项、组件/API/E2E 仍未闭环。

### AUD7-05：AUD6-01、AUD6-05、AUD6-07 可保持关闭

- fixture：取消 Schema-only 放行、精确 `--expect-database`、固定 `search_path`、逐表 namespace 校验与真实双 Schema 测试形成完整防线。本轮未发现新的绕过。
- Q30：考试排名和 CSV 共享 `UserNames` 解析，live 用户查询限定到 Attempt 实际引用 ID；展示名缺口可关闭。排名/导出仍全量加载 Attempt 的性能问题归入 Q31，不回退名称结论。
- Ruff：CI 已覆盖 `app tests ../scripts`，本轮独立复跑通过。

### AUD7-06（P1）：Chromium 真实浏览器业务链路仍为空白

当前 Playwright 仍未启动 FastAPI、隔离 PostgreSQL和业务 fixture，也没有形成可归档的真实业务结果。多选交卷、标记/revision、双标签页冲突、1000+ 题、375px 和页面北京时间仍没有当前发布候选的 Chromium 真实页面证据。Q27 继续打开，但原 AC-REV4-23～25 的“三浏览器矩阵”范围由下述业务决策覆盖，不再整体作为当前上线阻断。

## 4. 支持范围与 CI 调整决策（下次施工生效）

本轮验收确认以下业务取舍：

- **正式支持 Edge/Chrome**：当前浏览器兼容范围限定为 Microsoft Edge 与 Google Chrome，二者均基于 Chromium。Firefox、Safari/WebKit 暂不承诺兼容，不纳入当前上线阻断，后续按需求恢复矩阵。
- **暂缓完整 CI**：暂不建设包含后端、隔离 PostgreSQL、fixture、三浏览器和 artifact 的完整 GitHub CI。CI 是自动执行检查、防止回归并留存结果的工程机制，不参与线上请求处理；暂缓它不会影响系统运行，但会增加人工漏检风险。
- **不等于取消上线验收**：下一轮仍须完成本地/容器一键 `release-check`，任何步骤失败即停并归档结果；仍须以 Chromium 对真实 FastAPI + PostgreSQL + fixture 执行核心业务 E2E。Edge/Chrome 至少各完成一次安装版 smoke，完整业务链可由 Playwright Chromium 自动化承载。
- **当前 Chromium 上线门禁**：登录、考试恢复、多选“恢复旧值→全选→保存→交卷→判分”、题目标记与 revision/双标签页冲突、1000+ 题导航、375px 无横向溢出、北京时间页面显示。

因此，Firefox/WebKit 矩阵和完整 GitHub CI 转为后续优化项；Chromium 真实业务 E2E、本地/容器发布检查、014 迁移、统计容量、备份恢复、smoke 与灰度仍是当前发布阻断。

## 5. 014 → 030 上线风险说明

1. 迁移 017 会把 questions/users/banks/exams 全量装入 Python，并逐条更新 Attempt、PracticeAttempt 和 KnowledgeSupplement；迁移 018 也逐试卷读取/写入。线上耗时、内存、锁等待和停机窗口随真实数据规模变化，小样本成功不能证明生产容量。
2. 018 会删除 `questions.score`，017/018 均禁止安全 downgrade；数据库回滚必须依赖升级前备份恢复，不能依赖 `alembic downgrade 014`。
3. 024 发现重复 session 会安全回滚整个 `014 → head` 事务，但若没有升级前预检，问题只会在新 backend 启动时暴露并造成延长停机。
4. 026～030 只建立 facts 与快照结构；历史 facts 仍需独立回填。`STATISTICS_FACT_READS` 在生产副本和上线当日全量对账完成前必须保持 false。
5. 021 会让没有当前 `ver` 契约的旧 JWT 失效，升级通知应明确要求用户重新登录。

## 6. 最短可上线施工顺序

### R7-S0：014 迁移发布车道（最高优先级）

1. 把 PostgreSQL 迁移测试基线扩展到 `014`，覆盖正常车道、024 重复阻断/回滚/恢复、行数/分数/关键快照逐字段保持。
2. 修复所有回填脚本在 `/app/scripts` 布局下的导入；新增单一发布编排，依次执行：版本/重复/磁盘/备份检查 → Alembic → 快照 dry-run → 快照写入 → facts 回填 → verifier → current/head；默认失败即停并输出有界 JSON 报告。
3. 从线上 014 备份恢复出**隔离副本**，记录迁移前后表行数、成绩和、关键 FK/索引、unresolved、耗时、峰值 RSS、锁等待与备份恢复耗时。
4. 生产升级使用维护窗口，先停止业务写流量；通过后才启动 backend/frontend。任何不一致立即保留现场并按备份恢复，不做临场数据删除。

### R7-S1：关闭 Q32

在草稿恢复边界按 question type/options 一次性规范化整个 `answers` 状态，而不是只规范化 getter；导航、保存、交卷统一消费同一结构化数组。补组件测试和至少一个真实“恢复旧字符串 → 全选 → 保存 → 交卷 → 判分”链路；先处理或具名接受含逗号选项数据。

### R7-S2：关闭统计阻塞风险

把 activity、exam score、排行榜 Top N、个人最近 20 和 per-source 聚合下推 SQL，禁止大历史结果 `.all()` 后在 Python 排序/截断；在生产备份的脱敏副本记录 1×/10× 的 `EXPLAIN (ANALYZE, BUFFERS)`、返回行数、RSS、P50/P95/P99、连接池等待、429/5xx和 worker 恢复。

### R7-S3：真实 E2E 与发布演练

在本地/容器启动隔离 PostgreSQL + FastAPI + fixture，以 Playwright Chromium 跑通核心业务链并归档报告、trace/截图；Edge/Chrome 安装版各执行一次 smoke。随后执行生产备份副本恢复、升级、API smoke、灰度、回滚和具名签字。Firefox/WebKit 与完整 GitHub CI 不在本轮施工范围。

### R7-S4：上线后再启动 AI 接入

AI 接入先保持需求/接口设计阶段，不与迁移、统计重构和发布候选混在同一批代码中。只有 R7-S0～S3 通过、生产稳定观察完成后，再按 `AiMcpIntegration.md` 开始独立施工。

## 7. 本轮检查结果

| 检查 | 结果 |
|------|------|
| `python -m compileall -q app ../scripts` | 通过 |
| `ruff check app tests ../scripts` | `All checks passed!` |
| unittest | **143 OK，13 skipped**（13 项真实 PostgreSQL测试因本机普通门禁未配置集成库而跳过） |
| pytest | **130 passed，13 skipped，37 subtests passed**；Pydantic 弃用与 pytest cache 权限 warning |
| PostgreSQL 014 正常车道 | `014 → 030` 通过；业务样本行数、成绩、分值与快照保持 |
| PostgreSQL 014 重复车道 | 024 失败后仍为 014、2 行/165 分；无损裁决后到 030、2 行/165 分、索引生效 |
| 回填/对账 | facts 3 条；`match=true`、`total_differences=0`、`scopes_checked=3` |
| 前端 | 本轮未独立复跑：宿主环境无 Node/Corepack；提交记录中的 78 项结果仅作为施工方既有证据 |
| 业务数据库 | 零连接、零写入；两个一次性审计库已删除 |

## 8. 验收映射与发布判定

- AUD6-01/Q28、AUD6-05/Q30、AUD6-07：保持关闭。
- AUD6-02/Q31、AC-REV4-14～15：未通过，且进度改判为 1 处完成、1 处仅改善、其余保持。
- AUD6-03/Q27：Chromium 真实业务链未通过；原 AC-REV4-23～25 的 Firefox/WebKit/三浏览器范围由本轮支持范围决策覆盖，不再整体阻断当前上线。
- AC-R7-BROWSER-1：通过，正式支持范围明确为 Edge/Chrome（Chromium），Firefox/WebKit 暂缓。
- AC-R7-BROWSER-2：未通过，Chromium 真实业务链尚未形成当前发布候选证据。
- AC-R7-CI-1：决策通过，完整 GitHub CI 后移；替代门禁“本地/容器一键 `release-check` 失败即停并归档”尚未施工。
- AUD6-04/Q32：由“代码与单测关闭”调整为部分通过。
- AC-REV4-21：既有 023 证据保留；本轮补充 014 小样本正常/重复/恢复证据，但生产副本发布车道仍未通过。
- AC-REV4-26～28：未通过。

**最终判定：不可发布。** Firefox/WebKit 与完整 GitHub CI 已从当前阻断中移除；最快上线关键路径是 R7-S0（014 发布迁移车道）→ R7-S1（多选状态闭环）与 R7-S2（统计阻塞修复）并行 → R7-S3（Chromium 真实 E2E、生产副本和发布演练）。

## 9. 本轮文档交付

- 新增 `docs/requirements/Review7AcceptanceReport.md`。
- 更新 `docs/requirements/FutureImprovements.md`：纠正 Q31，重新打开 Q32，新增 Q33。
- 更新 `docs/requirements/ExamPracticeSystem.md`：当前状态、验收映射和任务记录。
- 更新 `docs/DEVELOPMENT.md`：014 发布迁移、回填和失败即停约束。
- 更新 `README.md`、`Review4ConstructionPlan.md`、`Review5AuditReport.md`、`Review6AcceptanceReport.md`：最新验收入口和历史状态说明。
- 追加本次业务决策：正式支持 Edge/Chrome，Firefox/WebKit 与完整 GitHub CI 后移；下次施工以 Chromium 真实 E2E 和本地/容器 `release-check` 替代当前发布门禁。

## 10. 施工关闭记录（2026-09-16，R7-S0/S1/S2）

本节由施工方追加，记录按 §6 顺序完成的三批施工与可复现证据。业务数据库零连接、零写入；所有破坏性验证只在具名一次性隔离库执行（`exam_system_r7release`、`exam_system_r7bench`、`exam_system_r7parity`，均已删除或仅存 fixture 数据）。

### 10.1 R7-S0：014 发布迁移车道（关闭 AUD7-01、AUD7-02 的代码侧）

- **014 双车道自动化**：重写 `backend/tests/test_postgres_migration_lanes.py`，新增 `PostgresMigrationLane014Tests`。正常车道在 **013 播种**（还原 `user_id/exam_id` NOT NULL、`questions.score` 存在、`exam_sessions` 无 status 列的 013/014 时代 schema），让真实的 `014._backfill_attempt_snapshots` 在升级途中执行，再升到 head 并逐列断言快照、`question_score_map`、章节、题库快照与 024 索引；重复车道验证 024 拒绝使整个升级事务回滚到 014（无 `notifications` 表、`questions.score` 仍在、165 分保持），无损 `session_id=NULL` 裁决后到 030 双行保留。原 023 车道原样保留为回归基线。容器证据：`Ran 4 tests, OK`。
- **单一发布编排**：新增 `scripts/release_check.py`——失败即停编排入口，固定顺序 prechecks（当前/head 版本、重复 `session_id` 有界采样、磁盘余量 `--min-free-bytes`）→ Alembic 升级 → 快照回填（dry-run + 正式）→ facts 回填 → 进程内 parity verifier → final_revision；守卫要求 PostgreSQL、`--expect-database` 精确匹配、`--confirm-backup-taken`，退出码契约 0/1/3，输出有界 JSON 报告（可 `--report-file` 落盘）。
- **容器导入 fallback 统一**：`backfill_attempt_bank_snapshots.py`、`backfill_answer_facts.py`、`verify_answer_facts.py`、`release_check.py`、`bench_statistics.py` 全部带 `Path("/app")` fallback；`backend/tests/test_release_check_gates.py` 以静态源码不变量钉住五个脚本，并测试 release_check 的全部拒绝路径与退出码契约。
- **容器端到端证据**：一次性库升到 014 后执行 `release_check.py --expect-database exam_system_r7release --confirm-backup-taken`：退出码 **0**，六步骤全部 `ok`（prechecks 014→030、无重复 session、`alembic_upgrade` 0.46s、两步回填、`verify_parity match=true / total_differences=0`、final_revision ok）；守卫拒绝路径实测退出码 **3**（`--expect-database` 不匹配）。README/DEVELOPMENT 的历史升级说明保持不变，仅标注以 release_check 为准。

### 10.2 R7-S1：多选状态闭环（关闭 AUD7-04 的代码侧，Q32）

- 新增纯函数 `examDraft.normalizeAnswerForQuestion()` / `normalizeAnswersState()`：按题目类型与当前 options 一次性规范化整个 answers 状态。多选值（`"A,C"`、`"A，C"`、JSON 字符串、数组、重复值、已删除选项）归一为选项序结构化数组；单选/判断采用**精确匹配优先**规则（原始值精确等于某选项时优先保留——选项文本本身含逗号的场景不再被拆分，回应了审计对逗号选项的处置要求），否则解析为旧多选式草稿取第一个合法选项，无合法值则丢弃该键；填空/简答原值透传；不属于当前试卷的陈旧键直接丢弃。
- `ExamDetail.vue` 的两个恢复边界（`restoreDraft()` 含本地题目列表覆盖场景、`acceptServerDraft()` 冲突接受路径）全部接线：状态本身规范化，而不是仅在显示层临时换算——导航、复选框、`persistLocalDraft()`、PUT 与交卷 payload 从第一次渲染起一致。
- 组件测试 `frontend/src/pages/ExamDetail.draft.test.ts`（真实 element-plus 挂载 + mock 路由/store/http/md-editor）：脏本地草稿恢复后首个 PUT 载荷已规范化且陈旧键消失、导航状态与已答计数一致、sessionStorage 持久化值已规范化；纯服务器恢复保持 synced 且不触发 PUT；冲突对话框"Use server draft"接受的服务器草稿同样规范化。纯函数测试在 `examDraft.test.ts` 扩充 9 例（含精确匹配优先、选项含逗号、空多选丢弃、陈旧键丢弃）。
- 前端闸门：`vue-tsc --noEmit` 退出 0；Vitest **5 文件 89 项全部通过**（新增 3 项组件测试 + 9 项纯函数测试）；`vite build` 退出 0。

### 10.3 R7-S2：统计阻塞修复（关闭 AUD7-03 的代码侧，Q31/AC-REV4-14～15）

- **管理员看板**（`analysis.py`）：per-source 两级聚合（内层 GROUP BY `(user, source)`，`MAX(case … Attempt.score)` 保证 Attempt 分数恰好计一次；外层折叠为每身份一行）替代 `activity_rows` 全量物化与 `exam_scores` 全量字典；只读身份级行。
- **个人看板**（`users.py`）：facts 读路径全部 SQL 化——fact 题库名分组（喂两阶段 observe→resolve 协议）、`MIN(bank_id_snapshot)` 决定性解析 exam 事实归属（替代首见字典）、`COALESCE(attempt 快照, 现存 Exam.bank_id, fact 推导)` 三级题库归属、`ROW_NUMBER() OVER (PARTITION BY … ORDER BY ts IS NULL ASC, ts DESC, id DESC)` 窗口取每题库最新 20 条加全局 LIMIT 20（NULLS-last 语义与原字符串排序一致）、未知练习残差保持单标量聚合、Python 端保留 `round(…,1)` 语义。分数语义、白卷语义、并列决胜规则未变；`rankings.py` facts v2 路径经核验本就有界，无需改动。
- **规模证据**：新增 `scripts/bench_statistics.py`（守卫与 seed_parity_fixture 同纪律：PostgreSQL-only、隔离库名标记、`--expect-database`、`--allow-reset`），线性放大合成数据集并输出 P50/P95/P99、返回行数与 `ru_maxrss`。隔离库实测（`--runs 5`）：facts **2005 → 20005（10×）**、attempts 200 → 2000，管理员看板 P50 **12.12ms → 41.21ms（3.4×，亚线性）**，个人看板 P50 **17.48ms → 18.76ms（基本持平）**；返回行恒定（管理员 20/5/20，个人 5 卡片 + 10 条历史）；**进程峰值 RSS 104164 KB → 104328 KB（+0.16%，不随历史明细线性增长）**。生产数据副本规模的演练证据仍归入 R7-S3。
- 隔离 fixture 全链复跑（seed 三闸 → 快照回填 → facts 回填 → verifier）：`match=true`、`total_differences=0`、`scopes_checked=4`。

### 10.4 施工后检查结果

| 检查 | 结果 |
|------|------|
| `compileall -q app scripts`（容器） | 通过 |
| `ruff check app tests scripts`（容器） | `All checks passed!` |
| unittest 全量发现（容器，SQLite） | **149 OK，13 skipped**（两车道类正确跳过；较审计基线 +6 通过） |
| PostgreSQL 迁移车道（隔离库） | `Ran 4 tests, OK`（014 正常/重复 + 023 正常/重复） |
| `release_check.py` 端到端（一次性 014 库） | 退出码 0，六步骤全 `ok`；守卫拒绝实测退出码 3 |
| parity 全链（隔离库，白卷/改名/删除实体 fixture） | `match=true`、`total_differences=0`、`scopes_checked=4` |
| 前端 `vue-tsc` / Vitest / `vite build`（Linux 容器） | 退出 0 / **89 通过** / 退出 0 |
| `bench_statistics.py` 1×→10× | admin P50 3.4×、user P50 持平、RSS +0.16%、返回行恒定 |

### 10.5 判定更新

- **AUD7-01、AUD7-02、AUD7-03、AUD7-04 的代码侧全部关闭**；Q31、Q32 在 `FutureImprovements.md` 的对应条目已更新施工结果。
- AC-R7-CI-1：本地/容器一键 `release-check`（失败即停编排）已施工；其 Chromium 真实业务 E2E 组成部分仍归 R7-S3。
- AC-REV4-14～15：由"未通过"更新为**有条件通过**——代码侧有界化完成并附本地 1×/10× 时延/内存/返回行证据；生产副本规模演练证据仍归 R7-S3 归档。
- **最终判定维持：不可发布。** 剩余关键路径收敛为 **R7-S3**（Chromium 真实 E2E、生产备份副本升级/回滚演练、smoke 与具名签字）及 AC-REV4-26～28（数据/容量/灰度/签字）。

> 第八轮审查发现 release-check 未进入标准镜像、runbook/解释器不可用，以及统计仍有无界结果集；Q31/Q33 已重新打开。当前结论与下一轮顺序以 [`Review8AuditReport.md`](./Review8AuditReport.md) 为准。
