# 第六轮代码验收与发布门禁报告

最后更新：2026-09-16

> **第七轮验收覆盖（2026-09-16）**：本报告保留第六轮发现与施工方追加记录；当前发布判断见 `Review7AcceptanceReport.md`。第七轮将 Q32 调整为部分通过，纠正 AUD6-02 的有界化进度，并新增线上 `014 → 030` 发布迁移门禁。

## 1. 文档目的

本文记录提交 `cc9d2e8`（`fix(review5): AUD5-01/03/04/05/06 hardening plus multi-select testability`）后的第六轮只读验收，独立复核 `Review5AuditReport.md` 第 9 节施工方追加的关闭结论。

本报告是当前最新验收基线。`Review4ConstructionPlan.md` 继续定义 AC-REV4-1～28，`Review5AuditReport.md` 保留第五轮发现和第五轮施工记录；三者状态冲突时，以本报告为准。

## 2. 验收结论

当前结论：**不可发布，不得开启 `STATISTICS_FACT_READS=true`**。

建议运行配置继续保持：

- `STATISTICS_FACT_WRITES=true`
- `STATISTICS_FACT_READS=false`
- Alembic `030 (head)`

第五轮施工中的无损 Attempt 裁决、AC17/18 测试补强、verifier 输出限制和管理员最近提交展示名修复均有对应代码；但本轮确认存在一个新的破坏性 fixture 绕过路径，统计查询有界化仍未施工，核心 Playwright 业务链路仍不存在，多选草稿归一化也没有真正接入考试页。因此不能把第五轮施工批判定为发布候选。

## 3. 验收范围与边界

### 3.1 验收范围

- 提交 `cc9d2e8` 修改的业务代码、维护脚本、测试和文档。
- AUD5-01～07 的最新实现状态。
- AC-REV4-12～28 的当前证据。
- 用户原始关注项：多选全选判分、统计性能、自动组卷、题目标记、大题量导航和北京时间。
- CI 的 PostgreSQL、Playwright 和文档门禁可执行性。

### 3.2 安全边界

- 本轮不修改业务代码或数据库。
- 未在业务库执行造数、回填、迁移、删除、API smoke 或压力测试。
- 所有后端普通测试显式指向不可连接的 `exam_system_audit_nonexistent`，避免应用配置误连业务库。
- 未配置 `INTEGRATION_DATABASE_URL`，真实 PostgreSQL 专项按设计跳过；历史隔离库结果只作为既有证据，不冒充本轮执行结果。

## 4. 验收发现

### AUD6-01（P1）：fixture 的 Schema 隔离判断可被 `search_path` 回退绕过

**证据**：`scripts/seed_parity_fixture.py` 只读取 `current_database()` 和 `current_schema()`，然后把数据库名与 Schema 拼接为字符串，只要包含 `parity`、`review`、`fixture` 等任一子串且传入 `--allow-reset` 就允许执行。`--expect-database` 仍为可选参数。`backend/tests/test_seed_fixture_guard.py` 还明确把“Schema 标识单独命中”作为允许场景。

本轮纯函数探针结果：

```text
exam_system.parity_fixture -> []
production_review.public -> []
exam_system.public -> refused
```

PostgreSQL 未限定表名会沿 `search_path` 查找。如果当前 Schema 为 `parity_fixture`，但该 Schema 没有 fixture 所需表，而后续 `public` 存在业务表，ORM 的 `DELETE FROM <table>` 仍可能落到 `public`。因此“当前 Schema 名包含隔离标识”不能证明 DML 实际作用于隔离 Schema。

**判定**：AUD5-01、Q28 重新打开；当前保护能拒绝默认业务库 `exam_system.public`，但未达到破坏性脚本硬保护要求。

**修复要求**：

1. 禁止 Schema 标识单独放行，优先要求数据库名具有严格后缀并强制 `--expect-database` 精确匹配。
2. 如必须支持独立 Schema，连接后把 `search_path` 固定为该 Schema，不允许回退 `public`。
3. 在 DML 前逐表检查 `to_regclass`/`pg_class.relnamespace`，证明所有目标表都属于隔离 Schema。
4. 增加“`parity_fixture, public` 且前者无表、后者有表”的真实 PostgreSQL 拒绝测试。

### AUD6-02（P1）：统计页面的历史线性物化仍是发布阻断

**证据**：AUD5-02 点名的查询未修改：

- `rankings.py` 对全量用户/历史名称分组 `.all()`，再在 Python 排序并截 Top 10。
- `analysis.py` 按每个 `source_id` 拉回全历史分组，构造全量 `exam_source_ids` 后发大 `IN` 查询，并全量加载无法归属题库的练习来源。
- `users.py` 按 fact source 加载全历史行，并加载用户全部 Attempt 后才截取最近 20。
- 当前建议配置仍为 `STATISTICS_FACT_READS=false`，旧路径还会直接加载全部 Attempt/PracticeAttempt JSON，实际冷缓存压力更高。

**判定**：AUD5-02、Q25/Q31、AC-REV4-14～15 未通过。缓存、single-flight、并发限制和 429 只能止血，不能证明历史规模增长时 RSS、连接占用和延迟有界。

**修复要求**：Top N、最近 20、Attempt/fact 并集和 per-source 统计下推 PostgreSQL；使用 1×/10× 代表数据归档 `EXPLAIN (ANALYZE, BUFFERS)`、返回行数、RSS、P50/P95/P99、连接池等待、429/5xx 和 worker 积压恢复。

### AUD6-03（P1）：Playwright 仍无真实业务场景，现有 frontend job 也未启动后端

**证据**：`frontend/e2e/smoke.spec.ts` 仍只有未登录跳转和直接调用浏览器 `Intl.DateTimeFormat` 两个 smoke。CI frontend job 仅构建并启动 Vite preview，没有 FastAPI、PostgreSQL、测试用户或考试 fixture；当前结构无法直接执行“登录→开始考试→保存/恢复草稿→交卷→服务端判分”的真实链路。

Playwright 配置使用 `trace: retain-on-failure`，但 workflow 没有上传 `test-results`、trace 或截图的 artifact 步骤，失败证据不会被持续归档。

**判定**：AUD5-07 仍仅部分关闭；AC-REV4-23～25 未通过。

**修复要求**：为 E2E job 启动隔离 PostgreSQL 和后端，创建可重复 fixture，并在 Chromium/Firefox/WebKit 覆盖多选全选判分、标记与 revision、双标签页冲突、1000/5000/10000 题、375px 溢出和非北京时间真实页面；无论成功或失败都归档报告，失败时归档 trace/截图。

### AUD6-04（P2）：多选归一化纯函数没有接入考试草稿恢复

**证据**：`multipleChoice.ts` 新增了 `normalizeMultipleAnswer()`，但 `ExamDetail.vue` 没有导入该函数。页面的 `getArrAnswer()` 仍只接受数组，服务端或旧本地草稿中的 `"A,C"`、`"A，C"` 或 JSON 字符串会显示为空数组；与此同时 `isAnswered()` 会把非空字符串视为已答，形成“导航已答、复选框未选”的状态。

`isEveryOptionSelected()` 也只比较 `options.length === selected.length`，不比较实际集合；等长但含重复值、过期选项或错误内容时可能错误禁用“全选”。现有 18 项 Vitest 只验证纯函数，没有验证草稿恢复→页面选中状态→HTTP payload→服务端判分。

**判定**：多选数组新链路和服务端集合判分继续有效，但“偶发全选仍判错”不能凭当前测试宣布关闭；新增 Q32。

**修复要求**：按当前题目 options 对草稿值做明确、无歧义的数组归一化；“全选”状态使用集合包含关系；补组件测试和三浏览器真实交卷测试。含逗号选项只能依赖结构化 JSON 数组，存量兼容 warning 仍需处置或具名接受。

### AUD6-05（P2）：试卷排名与 CSV 导出仍绕过统一展示名规则

**证据**：`exams.py` 的试卷排名加载该试卷全部 Attempt 和全部 User，并优先输出 `username_snapshot`；CSV 导出同样优先历史快照。用户改名后，管理员看板最近提交显示当前名称，但试卷成绩弹窗和导出仍可能显示旧名。

**判定**：Q30 保持打开。AUD5-06 在管理员看板范围内可关闭，但不能扩张为全系统展示名已统一。

### AUD6-06（P2）：第五轮文档的测试数量和当前风险描述不一致

**证据**：第五轮施工表原写 `127 项 OK（8 skipped）`，本轮同一提交实测为 `133 项 OK（9 skipped）`；提交说明本身也记录了 133 项，该表现已由本轮同步纠正。`FutureImprovements.md` 的“当前验收风险”曾称 AC17/18 缺少本次已经补入的两项测试，与同文件 Q18“已关闭”冲突，现亦已同步纠正。

**判定**：这是文档同步问题，不改变业务代码结论。本次文档任务同步纠正当前状态和数量，历史记录保留其时间语境。

### AUD6-07（P3）：维护脚本不在 Ruff 门禁范围内

**证据**：仓库声明和 CI 只执行 `ruff check app tests`。本轮额外执行 `ruff check app tests ../scripts` 时，`scripts/smoke-api.py` 报 2 项：未使用的 `timezone` 导入和未使用的 `fill` 局部变量。

**判定**：不阻断本次文档交付，但“全仓 Ruff 通过”不成立。后续可把维护脚本纳入 Ruff，或为脚本定义明确的独立 lint 范围。

## 5. AUD5 复验矩阵

| 项目 | 第六轮判定 | 说明 |
|------|------------|------|
| AUD5-01 fixture 硬保护 | **重新打开** | Schema-only 放行不能证明 DML 不会沿 `search_path` 落到 `public` |
| AUD5-02 统计 SQL 有界化 | **未通过** | 6 处线性物化未施工，无 1×/10× 容量证据 |
| AUD5-03 无损 Attempt 裁决 | 代码复核通过，本轮未复跑 PG | 两条 Attempt 保留，除冗余 `session_id` 外逐列不变；既有隔离 PG 证据保留 |
| AUD5-04 AC17/18 | 代码复核通过，本轮未复跑 PG | facts 开启双 worker 和一次 `OperationalError` 下一轮恢复测试已存在；本轮 9 项因无隔离库跳过 |
| AUD5-05 verifier 输出 | **通过** | 上界单测随普通测试通过；内部处理仍会随比较对象增长，但归档报告已有显式上界 |
| AUD5-06 最近提交名称 | **通过（限管理员看板）** | 两条读路径与白卷改名用例存在；考试域同类缺口转 Q30 |
| AUD5-07 浏览器业务链路 | **部分通过** | Vitest 纯函数成果保留；真实 Playwright 业务矩阵未施工 |

## 6. AC-REV4 当前判定

| AC | 第六轮判定 | 依据 |
|----|------------|------|
| 1～5、7～11 | 保留既有结果 | 本轮未发现推翻证据；仍不得提前开启 reads |
| 6 | 部分通过 | 仍缺独立 unresolved 有限清单 |
| 12 | 通过 | verifier 样本、shape、scope 列表已有输出限制 |
| 13 | 通过（统计入口） | 管理员最近提交修复有效；考试域 Q30 不扩张计入本 AC 的统计入口结论 |
| 14～15 | **未通过** | 统计历史线性物化及 10× 内存证据缺失 |
| 16 | 保留通过 | 既有隔离库逐字段对账证据保留，本轮未复跑 |
| 17～18 | 代码与既有隔离 PG 证据通过，本轮未复跑 | 本轮普通测试收集到但按环境跳过 |
| 19～21 | 保留通过，本轮未复跑 PG | 并发、命名空间锁和无损迁移测试代码存在 |
| 22 | 保留通过，本轮前端未复跑 | 草稿、标记、导航和时间纯函数历史证据保留 |
| 23～25 | **未通过** | 真实三浏览器业务场景、页面时区和大题量证据缺失 |
| 26～28 | **未通过** | 发布候选当日数据审计、生产副本容量、灰度/回滚和具名签字缺失 |

## 7. 本轮质量门禁

| 检查 | 结果 |
|------|------|
| 后端 `compileall app ../scripts` | 通过 |
| 后端 `ruff check app tests` | `All checks passed!` |
| 后端 unittest | **133 项 OK，9 项 PostgreSQL 测试跳过** |
| 后端 pytest | **124 passed、9 skipped、37 subtests passed**；Pydantic 弃用和 pytest cache 权限 warning |
| 额外 `ruff check app tests ../scripts` | 失败：`scripts/smoke-api.py` 2 项 F401/F841 |
| `git diff --check`（文档完成后） | 通过；仅有既有 LF→CRLF 提示 |
| `docker compose config --quiet` | 退出码 0；读取用户 Docker config 时有权限 warning |
| 前端 type-check/Vitest/build | 本轮未运行：`node_modules` 存在，但 `node/npm/pnpm/corepack` 均不可用 |
| Playwright | 本轮未运行：Node 与浏览器运行时不可用 |
| 隔离 PostgreSQL专项 | 本轮未运行：未配置 `INTEGRATION_DATABASE_URL`，9 项按设计跳过 |
| 业务库审计/回填/压测 | 未运行，业务库零连接、零写入 |

关闭杀毒软件不会自动恢复已删除的 Node/Corepack 二进制；恢复工具链后必须重新执行前端三项基础门禁。基础后端门禁通过只说明现有单元测试没有回归，不能覆盖本报告列出的安全绕过、性能上界和 E2E 空白。

## 8. 后续施工顺序

1. **R6-S0 fixture 安全修复**：取消 Schema-only 放行，强制精确数据库确认；如支持 Schema，锁定 search path 并核验实际表 namespace。
2. **R6-S1 统计有界 SQL**：逐入口下推 Top N、最近历史、source 并集，建立 1×/10× 数据和性能采集脚本。
3. **R6-S2 真实 E2E 环境**：CI 启动后端、隔离 PostgreSQL和 fixture，补三浏览器业务矩阵与 artifact。
4. **R6-S3 多选草稿契约**：页面恢复统一归一化为数组，全选使用集合判断，补组件/API/E2E。
5. **R6-S4 名称与文档收口**：修复 Q30，维护脚本纳入 lint，清理冲突状态和过时计数。
6. **R6-S5 发布验收**：发布候选当日数据审计、脱敏生产副本混合容量、reads 单实例灰度、回滚演练和具名签字。

## 9. 文档交付与验收映射

### 9.1 改动文件

- `docs/requirements/Review6AcceptanceReport.md`：新增本轮完整验收报告。
- `docs/requirements/FutureImprovements.md`：Q28 重新打开，补充 Q27/Q30/Q31 状态并新增 Q32。
- `docs/requirements/ExamPracticeSystem.md`：更新当前进度和任务变更记录。
- `docs/DEVELOPMENT.md`、`README.md`：更新当前发布基线和文档入口。
- `docs/requirements/Review5AuditReport.md`、`Review4ConstructionPlan.md`：标记已由本报告覆盖。

### 9.2 功能验收映射

- AC-REV4-12～16：对应 AUD6-02、AUD6-05。
- AC-REV4-17～21：复核 AUD5-03/04 的代码与既有证据边界。
- AC-REV4-22～25：对应 AUD6-03、AUD6-04。
- AC-REV4-26～28：继续作为最终数据、容量、灰度和签字门禁。

### 9.3 风险声明

本轮交付仅包含审计与文档同步，没有修复业务代码。不得把“已有测试代码”写成“本轮真实 PostgreSQL或三浏览器已通过”，不得在 AUD6-01、AUD6-02、AUD6-03 和 AC-REV4-26～28 完成前进入正式发布或 facts reads 灰度。

---

## 10. 后续施工结果（2026-09-16，AUD6 施工批）

本节由施工方追加，不修改第 4～7 节的判定，只记录**之后**的状态。与本节冲突处，以本节为准。

### 10.1 逐项状态

| 审计项 | 状态 | 证据 |
|--------|------|------|
| AUD6-01 fixture 安全 | **已关闭** | Schema 标识**单独放行已取消**：只有数据库名含隔离标识才可能放行；`--expect-database` 改为 argparse 必填且须精确匹配。连接成功后先用 `set_config('search_path', …)` 钉死 search_path，再用 `pg_class`/`pg_namespace` **逐表核验**每个将被删除的表都唯一归属于该 Schema（`RESET_MODELS` 同时供守卫与 `_reset` 使用）。单测 9 项（含"Schema 标识单独命中必须拒绝"）；真实 PostgreSQL 双 Schema 测试 4 项（`test_postgres_fixture_guard.py`，`parity_fixture` 无表 + `public` 有表的场景被拒，且拒绝后预留区行数为 0）。隔离库端到端：以业务库名 `exam_system` 运行 → 退出 3、同时报出"无标识"与"库名不一致"两个原因、六张表预留区计数保持 0。注意：`--expect-database` 现为 argparse 必填，缺失时由 argparse 直接报错（退出码 2），不再进入守卫 |
| AUD6-04 多选草稿契约 | **已关闭（代码与单测层面）** | `multipleChoice.ts` 新增 `selectionForQuestion()`：按当前题目的 options 把草稿值归一化为数组（兼容 `"A,C"`/`"A，C"`/JSON 字符串/重复值/已不存在的选项），`ExamDetail.vue#getArrAnswer()` 改为调用它——修复"导航显示已答但复选框全空"。`isEveryOptionSelected()` 改为**集合包含**判断而非长度相等，等长含重复/过期选项不再错误禁用"全选"；零选项题保持禁用（与抽取前行为一致）。`multipleChoice.test.ts` 由 18 项扩至 **25 项**。**尚未覆盖**：真实浏览器 E2E（见 AUD6-03） |
| AUD6-05 / Q30 试卷排名与导出名称 | **已关闭** | `exams.py` 新增共享接缝 `_attempt_display_names` / `_attempt_display_name`，排名与 CSV 导出都经 `UserNames` 解析（现存实体显示当前名称、删除实体回退最新快照、无 ID 用 `USER_FALLBACK`），现存用户只按 Attempt 实际引用的 ID 投影（替代原先 `db.query(User).all()` 全表读取）。新增 `test_exam_display_names.py` 5 项，含改名/删除/无 ID、行序无关性与"live 查询必须带 IN 过滤"的有界性断言 |
| AUD6-07 维护脚本 lint | **已关闭** | `scripts/smoke-api.py` 的未使用 `timezone` 导入与未使用 `fill` 局部变量已修复；CI 改为 `ruff check app tests ../scripts`。实测 `ruff check app tests scripts`（容器内路径）→ `All checks passed!` |
| AUD6-02 统计有界化 | **部分推进，仍未通过** | 已消除 6 处中的 2 处 Python 物化：`analysis.py` 管理员看板的"Python 构造全量 `exam_source_ids` 再发大 `IN` 查询"改为数据库端半连接；"一次性加载全部无法归属练习来源并在 Python 求残差"改为单标量聚合（`case` 表达式保持跨方言，避免 PG 专有 `GREATEST` 破坏 SQLite 单测）。隔离库 parity 复跑 `match=true`、`total_differences=0`、`scopes_checked=4`。**其余 4 处未动**：`rankings.py` 全量分组后 Python 排序截 Top10、`analysis.py` 按 source 分组拉回全历史、`users.py` 按 source 加载全部事实行与加载用户全部 Attempt 后截取 20；且无 1×/10× 容量证据。AC-REV4-14～15 维持未通过 |
| AUD6-03 Playwright 真实业务链路 | **未施工** | 见 10.2 |
| AUD6-06 文档一致性 | 已由本轮随施工同步 | 见 10.3 |

### 10.2 AUD6-03 未施工说明

三浏览器业务链路需要 CI 为 E2E job 启动隔离 PostgreSQL + FastAPI 后端 + 可重复 fixture，并归档 trace/截图。本批没有改 `.github/workflows/quality-gates.yml` 的这部分，因为**本机既无 Node/浏览器运行时，也无法执行 GitHub Actions**——写出一个无法在本地执行的 CI 结构与 Playwright 用例，等于交付未经任何验证的门禁代码，风险高于收益。建议下一批在 GitHub runner 上迭代：先只搭"后端 + 隔离库 + fixture + artifact 归档"骨架并确认 job 能跑通现有两个 smoke，再逐条补多选全选判分、标记/revision、双标签页冲突、大题量、375px 与页面时区用例。

### 10.3 本批质量门禁（实测）

| 检查 | 结果 |
|------|------|
| 后端 `compileall app scripts`（容器内路径） | 通过 |
| 后端 Ruff（`check app tests scripts`） | `All checks passed!` |
| 后端 unittest | **143 项 OK，13 项 PostgreSQL 跳过**（13 = 原 9 项 + 新增 fixture 守卫 4 项） |
| 隔离 PostgreSQL `test_postgres_*` | **Ran 13 tests, OK** |
| 隔离库 facts 对账 | `match=true`、`total_differences=0`、`scopes_checked=4`、`failed_scopes=[]`、退出 0 |
| fixture 拒绝路径 | 业务库名 → 退出 3、两个原因并报、预留区行数保持 0；缺 `--expect-database` → argparse 退出 2 |
| 前端 `vue-tsc -b --noEmit` | 退出 0 |
| 前端 Vitest | **4 文件 78 项通过** |
| 前端 `vue-tsc -b && vite build` | 退出 0 |

### 10.4 发布判定

**结论不变：不可发布，不得开启 `STATISTICS_FACT_READS=true`。** 仍保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`、Alembic `030 (head)`。本批关闭 AUD6-01/04/05/07，部分推进 AUD6-02；剩余发布阻断为 AUD6-02 的其余 4 处与 10× 容量证据、AUD6-03 三浏览器链路，以及 AC-REV4-26～28 的数据/容量/灰度/签字。
