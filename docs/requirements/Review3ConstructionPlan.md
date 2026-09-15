# 第三轮复审后续施工与发布验收文档

> 文档版本：1.0
> 编制日期：2026-09-15
> 任务等级：L3（统计正确性、并发事务、迁移、测试工具链和生产容量）
> 当前状态：持续施工，生产发布阻断
> 关联文档：`AGENTS.md`、`docs/DEVELOPMENT.md`、`ExamPracticeSystem.md`、`FutureImprovements.md`、`OptimizationConstructionPlan.md`

---

## 1. 目标与发布结论

本轮目标不是继续扩展功能，而是把第三轮复审发现的正确性缺口和未完成门禁收敛为可施工、可验证、可回滚的发布闭环。

当前不得发布，核心原因如下（前三项已在本轮修复，仍保留为回归门禁）：

1. facts 读取路径的白卷总分/平均分、管理员和个人看板已改用考试级 `Attempt` 标量，并完成当前数据逐入口对账；必须由 CI facts off/on 矩阵持续守护。
2. 事实表对账已覆盖分析、六类排行榜、管理员看板和全部用户看板；生产切换前仍需在 CI/副本数据上重复执行。
3. 用户/题库改名按不可变 ID 合并，名称仅作展示；删除实体回退历史快照的结果已对账。
4. 到期 worker、练习会话并发准入及 024 重复迁移已在隔离 PostgreSQL 取得演练证据，仍需 CI 每次运行留档。
5. Ruff/pytest/Vitest/Playwright 已接入；三浏览器真实运行、生产副本容量、题目 warning 风险接受和发布签字尚未完成。

只有本文 R0～R6 的发布阻断 AC 全部通过，才允许把状态改为“可发布”。

## 2. 第三轮复审基线

### 2.1 已通过

- 后端 `compileall` 通过。
- 后端 unittest 62 项通过（3 项按环境跳过）。
- 维护脚本 `py_compile` 通过。
- Docker backend/frontend build 通过，前端生产构建内包含 `vue-tsc`。
- `docker compose config --quiet` 通过。
- Alembic 当前为 `030 (head)`（含 028～030 题库快照回填迁移）。
- 时间只读审计通过：进程和 PostgreSQL 均为 `Asia/Shanghai`，所有业务时间列均为 `timestamp with time zone`，无 naive 列。
- 题目完整性审计为 0 个阻断问题、68 条旧客户端逗号选项兼容 warning（数量随审计数据变化）。
- 当前数据中管理员看板以及 262 个用户个人看板的新旧响应一致。

### 2.2 已复现失败

- 当前数据库共有 678 条 `Attempt`，其中 149 条白卷不产生 `AnswerFact`。
- 排行榜事实路径的 `total_score`、`avg_score` 与旧路径不一致。
- 当前运行容器 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=true`，问题不是休眠代码。
- 现有 `verify_answer_facts.py` 仅校验题目统计，不覆盖排行榜、管理员看板和个人看板。

## 3. 施工原则

1. 正确性优先于性能；未经逐字段对账不得开启事实表读取。
2. 修复期间保持 `STATISTICS_FACT_WRITES=true`，避免新数据停止双写。
3. 缓存只是加速层，不得用热缓存结果替代冷查询验收。
4. 并发、迁移、压力测试必须使用隔离 PostgreSQL，不在当前业务库制造或删除测试记录。
5. 每个批次独立提交、独立回滚；不得把 R1～R6 合并成不可拆分的大提交。
6. 每次代码改动必须同步更新需求当前进度、变更记录、检查结果和 AC 映射。

## 4. R0：生产止血与基线固化（P0）

### 4.1 实施内容

1. 在排行榜正确性修复上线前设置：
   - `STATISTICS_FACT_WRITES=true`
   - `STATISTICS_FACT_READS=false`
2. 重启 backend 后核对实际进程配置，不得只检查 `.env` 文件。
3. 清空或等待统计进程内缓存过期，确认排行榜已经返回旧路径结果。
4. 保存匿名化基线：各排行榜前十的排名、分值、考试次数，以及管理员/个人看板响应摘要。
5. 保留当前 AnswerFact 数据，不执行删除、重建或自动修正。

### 4.2 验收标准

- **AC-REV3-1**：运行进程报告 writes=true、reads=false。
- **AC-REV3-2**：连续请求排行榜不再出现事实路径白卷漏计结果，接口无 5xx。
- **AC-REV3-3**：交卷和练习作答仍持续生成 AnswerFact，关闭读取不影响双写。

### 4.3 回滚

R0 本身就是读取回滚方案。不得通过关闭 `STATISTICS_FACT_WRITES` 或删除事实行“解决”不一致。

## 5. R1：排行榜考试级事实修复（P0）

### 5.1 根因

`AnswerFact` 是“一道已作答题一行”，无法表达“整场考试存在但没有任何作答”。排行榜却需要考试级的总分、次数、平均分和首次考试时间，因此不能仅从答题事实恢复考试级指标。

### 5.2 推荐实现

1. 全局总分、平均分、考试次数直接从 `Attempt` 的标量列聚合，仅投影：
   - `id`
   - `user_id/user_id_snapshot/username_snapshot`
   - `score/total_score/timestamp`
2. 为题库维度补充不可变的考试级题库快照。优先在 `attempts` 增加：
   - `bank_id_snapshot`
   - `bank_name_snapshot`
3. 新 Attempt 在统一结算事务内写入题库快照；迁移只新增可空列和索引，不重写成绩。
4. 存量回填使用可续跑、只读来源推导：优先历史题目快照，其次现存试卷；无法唯一确定时保持空值并输出待人工复核 ID，不猜测。
5. 正确率、练习题数和活跃答题量继续使用 AnswerFact SQL 聚合。
6. 排名并列规则固定为：指标降序、首次考试时间升序、稳定用户键升序；不得依赖无 `ORDER BY` 的数据库返回顺序。

### 5.3 测试数据矩阵

- 正常有答案考试。
- 全部未答的 0 分考试。
- 部分作答考试。
- 同一用户多次考试，其中包含白卷。
- 删除试卷、删除用户后的历史记录。
- 题库已删除或题库快照无法确定的历史记录。
- 全局排行榜和指定 `bank_id` 排行榜。

### 5.4 验收标准

- **AC-REV3-4**：白卷计入考试次数、总分和平均分分母，不计入答题正确率分母。
- **AC-REV3-5**：全局及每题库六类排行榜的新旧响应逐字段一致。
- **AC-REV3-6**：验收时全部 Attempt 的考试级统计覆盖率为 100%，白卷不再丢失；2026-09-15 基线为 678 条 Attempt、149 条白卷。
- **AC-REV3-7**：请求路径不加载 `Attempt.answers`、`Attempt.question_snapshot` 等历史大 JSON。
- **AC-REV3-8**：迁移和回填可重复执行；无法确定题库的记录可诊断且不被错误归类。

## 6. R2：统计语义统一与查询收敛（P1）

### 6.1 稳定分组键

1. 用户统计只按不可变用户 ID 分组；仅当历史 ID 为空时使用显式的匿名历史键。
2. 题库统计只按 `bank_id_snapshot` 分组；名称仅作为展示字段。
3. 当前实体存在时显示当前名称；已删除时回退到确定的历史快照。
4. 同一 ID 存在多个历史名称时制定确定性选择规则，例如最新事件名称，不得拆成多行。

### 6.2 查询收敛

1. `statistics_facts.py` 将 `Question`、`QuestionBank` 全 ORM 加载改为需要字段的列投影，并按实际题号/题库 ID 查询。
2. 错题用户数使用数据库 `COUNT(DISTINCT ...)`，不把全部“题目×用户”组合加载到 Python set。
3. 考试来源数使用 SQL `COUNT(DISTINCT source_id)`。
4. 知识补充排行榜改为数据库端 `GROUP BY`、排序和 `LIMIT 10`。
5. 为统计 SQL 保存 `EXPLAIN (ANALYZE, BUFFERS)` 基线，确认索引命中和返回行数有界。

### 6.3 验收标准

- **AC-REV3-9**：用户改名前后仍为一条统计记录，累计值正确。
- **AC-REV3-10**：题库改名前后仍为一张题库卡片，删除后历史名称稳定。
- **AC-REV3-11**：排行榜、管理员看板、个人看板和题目分析均不全量物化大表 ORM/历史 JSON。
- **AC-REV3-12**：现有数据、改名数据、删除数据的新旧响应逐字段一致。

## 7. R3：事实表对账与 CI 门禁（P1）

### 7.1 对账工具

扩展或新增统一影子对账脚本，至少覆盖：

- 全局及每题库六类排行榜。
- 管理员看板全部字段。
- 每个用户的全局及题库维度个人看板。
- 题目统计和学情分析。
- 白卷、改名、删除实体和空数据场景。

对账输出只包含字段路径、计数、摘要和有限 ID，不输出答案、密码、令牌或完整个人数据。

### 7.2 CI 调整

1. 增加 facts 关闭和 facts 开启两个后端测试矩阵。
2. facts 开启流程必须执行迁移、造数、回填、逐入口对账。
3. 将 `git diff --check` 改为检查 PR base 到 HEAD 或当前提交，不能只检查干净工作树。
4. CI 中的 PostgreSQL 测试数据必须隔离，每次运行后自动销毁。

### 7.3 验收标准

- **AC-REV3-13**：CI 在人工恢复旧排行榜错误时能够稳定失败。
- **AC-REV3-14**：facts on/off 矩阵均通过，所有入口逐字段一致。
- **AC-REV3-15**：对账脚本返回非零退出码阻断任何差异，并提供可定位字段路径。

## 8. R4：PostgreSQL 并发与迁移专项（P1）

### 8.1 到期 worker

- 建立不少于 20 条同时到期会话，两个 worker 并发领取。
- 对第 2 条注入一次可重试数据库异常，验证后续会话继续结算。
- 手动交卷与 worker 同时竞争同一会话。
- 核对每个 session 仅一条 Attempt，Wrong 和 AnswerFact 各更新一次。

### 8.2 练习会话准入

- 20 路同用户并发创建，成功数不得超过配置上限，其余返回稳定 409。
- 多个不同用户并发创建，确认 advisory lock 不互相阻塞。
- 同题并发作答核对 PracticeAttempt、Wrong、AnswerFact 和 session.answers 的幂等性。
- advisory lock 使用明确命名空间，避免与其他模块的裸用户 ID 键冲突。

### 8.3 迁移演练

- 隔离数据库从 023 升级至 head。
- 人工制造重复 `session_id`，确认 024 在唯一索引前停止并报告有限明细。
- 核对失败前后 Attempt 行数、分数和快照完全不变。
- 完成人工裁决说明和重新执行迁移步骤，但测试脚本不得自动删除成绩。

### 8.4 验收标准

- **AC-REV3-16**：双 worker 处理 20 条到期会话，无重复 Attempt、无未预期积压。
- **AC-REV3-17**：故障注入不阻断后续会话，下一轮可恢复失败行。
- **AC-REV3-18**：20 路同用户创建严格遵守活动会话上限，不同用户互不阻塞。
- **AC-REV3-19**：023 正常升级成功；重复数据可诊断停止且零数据损失。

## 9. R5：前后端自动化与体验回归（P2）

### 9.1 后端

- 引入 Ruff 和 pytest；现有 unittest 可由 pytest 统一收集。
- PostgreSQL 集成测试使用独立数据库/Schema，不连接业务库。
- 增加 API 级 revision 422/409、重复交卷、worker 和统计对账测试。
- 增加 `pip-audit` 或等价后端依赖审计。

### 9.2 前端

- 引入 Vitest，覆盖草稿状态机、冲突合并、标记筛选和时间格式化。
- 引入 Playwright，覆盖 Chromium、Firefox、WebKit。
- 大题量矩阵至少包含 1000、5000、10000 题及 375px 移动视口。
- 检查题型分组、四位/五位题号、当前题滚动、键盘跳转、标记恢复和无横向溢出。
- 三浏览器固定非北京时间环境，确认页面仍统一展示北京时间。

### 9.3 验收标准

- **AC-REV3-20**：Ruff、pytest、Vitest、Playwright、前后端依赖审计全部进入 CI。
- **AC-REV3-21**：题目标记、双标签页 revision、大题量导航和北京时间三浏览器测试通过。
- **AC-REV3-22**：前端 10000 题场景 DOM 数量保持有界，无题号与边框冲突或横向溢出。

## 10. R6：数据复核、容量与正式发布（P2）

### 10.1 数据门禁

1. 以发布前最新只读审计结果为准，不再硬编码“58条”。当前基线为 68 条 warning（数量随审计数据变化）。
2. 每条 warning 由管理员确认：旧客户端已停用并风险接受，或人工修订题目。
3. 风险接受记录包含题号范围、适用客户端版本、接受人、日期和复核命令。
4. 任何修订必须走现有题目校验，不允许脚本猜测或自动替换正确答案。

### 10.2 生产副本容量

- 统计冷缓存、热缓存以及不同 key 混合请求各 30 路以上。
- 几十人同时开始考试、保存草稿和交卷。
- worker 存在积压时继续进行业务读写。
- 并发上传测试记录进程 RSS、连接池等待、P95/P99 和 5xx。
- 业务写路径 P95 目标小于 500ms；统计目标以生产副本基线明确记录。

### 10.3 验收标准

- **AC-REV3-23**：题目审计阻断问题为 0，warning 为 0 或具名风险接受完整。
- **AC-REV3-24**：持续混合压测无 5xx、无连接池耗尽、无未恢复 worker 积压。
- **AC-REV3-25**：R0～R6 的证据、回滚演练和文档全部进入同一发布候选提交。

## 11. 推荐施工顺序

1. R0：立即关闭事实读取、保留事实双写。
2. R1：修复考试级排行榜语义和白卷覆盖。
3. R2：修复改名分组并收敛剩余大表查询。
4. R3：建立逐入口对账和 CI facts on/off 门禁。
5. R4：完成真实 PostgreSQL 并发和迁移演练。
6. R5：补齐后端/前端自动化工具链和浏览器矩阵。
7. R6：完成数据风险接受、生产副本容量和发布签字。

R1～R3 未通过前不得重新开启 `STATISTICS_FACT_READS`。R4～R6 未通过前不得正式发布。

## 12. 推荐检查命令

```powershell
cd backend
.venv\Scripts\python.exe -m compileall app
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check app tests
.venv\Scripts\python.exe -m pip_audit

cd ..\frontend
pnpm run type-check
pnpm run test
pnpm run test:e2e
pnpm run build
pnpm audit --prod --audit-level high

cd ..
docker compose config --quiet
docker compose build backend frontend
docker compose exec -T backend uv run alembic current
git diff --check
```

### 2026-09-15 第五批施工：SQL 聚合收敛与隔离并发验收

- `backend/app/api/v1/rankings.py` 的 facts 排行榜现通过 PostgreSQL 按用户聚合考试 Attempt 的总分、次数和首考时间，仅投影标量列，白卷仍计入且不加载 answers/question_snapshot JSON。
- 新增 `backend/tests/conftest.py`，为 pytest 提供稳定的 ADMIN_PASSWORD 默认值，单文件测试不再依赖模块收集顺序；统计 facts 测试新增同用户多次考试的总分/平均分回归。
- 在专用数据库 `exam_system_r4_ci` 上以 facts off/on 各执行 PostgreSQL 并发测试：双 worker 处理 20 个到期会话、故障会话隔离、同用户练习会话上限均通过（3/3）。
- backend 镜像重建并重启后 Alembic 为 `030 (head)`；业务库只读 facts 对账 `match=true`（analysis/rankings/admin-dashboard/user-dashboard），时间审计 `status=ok`，无 naive 时间列。
- 100 并发只读统计探针返回 100 个 200；P95 约 1.02s（冷/热缓存基线记录，尚未作为发布签字）。

本批仍不改变生产开关：运行实例保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`；三浏览器真实 CI、生产副本混合写压测、68 条兼容 warning 风险接受和发布签字仍为阻断项。

隔离 PostgreSQL 并发、迁移、smoke 和压力测试必须使用专用测试数据库，并在验收记录中写明数据库标识；禁止直接对当前业务库运行会造数或删除数据的脚本。

## 13. 每批交付模板

每个批次必须同时提交：

1. 改动文件清单。
2. 检查命令及通过/失败结果。
3. AC-REV3 验收映射和可复现证据。
4. 数据库迁移、回填和回滚说明。
5. 性能前后对比及测试数据规模。
6. 未解决风险及 `FutureImprovements.md` 状态更新。
7. `ExamPracticeSystem.md` 当前进度和变更记录。

## 14. 最终发布判定

满足以下条件才可发布：

- AC-REV3-1～25 全部通过，无“代码完成、待验收”项。
- facts on/off 全入口逐字段对账一致。
- 真实 PostgreSQL 并发和迁移演练通过。
- 三浏览器、大题量、北京时间测试通过。
- 68 条或发布前最新 warning 已归零或形成完整风险接受。
- 生产副本混合压力无 5xx、连接池耗尽和未结算积压。
- 发布前重新运行全部质量门禁，结果随提交归档。

### 2026-09-15 第四批施工：质量门禁、前端服务与 024 迁移演练

- **代码变更**：清理后端 Ruff 暴露的 7 个真实 F401/F841（无用导入/局部变量）；`backend/pyproject.toml` 将 Ruff 稳定门禁固定为 `F` 规则集；Playwright `webServer` 改为显式 `pnpm exec vite --host 127.0.0.1 --port 4074`，避免 `pnpm run dev --` 参数被 Vite 忽略；前端 Docker、CI 与 `package.json` 固定 `pnpm@10.15.1`，避免 `pnpm@latest` 触发未审查的 supply-chain 最小发布时间策略。
- **CI 变更**：后端增加 facts off/on（`false/false`、`true/true`）矩阵；read-enabled lane 在迁移后执行可续跑回填和逐入口对账；repository job 改为 PR base/ push before 到 HEAD 的 `git diff --check`，并拉取完整历史。
- **R4 迁移证据（隔离库 `exam_system_r4_migration`）**：023→024 首次升级检测到 `session_id=1 count=2` 后以退出码 1 停止，版本仍为 023；失败前后重复成绩行数均为 2、分数和为 165。人工将其中一条历史 Attempt 的 `session_id` 置空（不删除成绩）后重跑升级，成功到 `030`，唯一部分索引 `uq_attempts_session_id` 存在，最终仍为 2 行、分数和 165（1 条绑定、1 条保留的未绑定历史）。
- **检查结果**：backend `compileall` 通过；unittest `63 项通过（3 项按环境跳过）`，facts off/on 两组均通过；pytest `60 passed, 3 skipped`，facts off/on 两组均通过；Ruff 全部通过；`pip-audit --strict` 报告 `No known vulnerabilities found`；前端 Docker 镜像在固定 pnpm 后安装、`vue-tsc` 和生产构建通过；运行中容器健康接口返回 200，数据库时区为 `Asia/Shanghai`，`clock.now` 与 `utc_now` 为同一瞬时点；Playwright 配置列出 Chromium/Firefox/WebKit 共 6 项用例。Alpine 临时容器实际启动浏览器因缺少 glibc/图形依赖失败，不能替代 GitHub Ubuntu `install --with-deps` 的最终三浏览器验收。
- **验收映射**：AC-REV3-19（024 重复数据可诊断停止、人工裁决后零数据损失）已取得隔离 PostgreSQL 证据；AC-REV3-20 的 Ruff/pytest/依赖审计及 CI 配置已补齐；AC-REV3-21 的配置解析已验证，但真实三浏览器仍待 CI；AC-REV3-25 仍受生产副本容量、warning 风险接受和正式发布签字阻断。
- **回滚/运行说明**：镜像构建后已执行 `docker compose up -d --no-build backend frontend`（前端使用 `--force-recreate`），数据库容器和 `pgdata` 未重启/未修改；运行实例健康，backend 启动迁移保持 `030 (head)`，当前环境为 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`。未执行 `down -v` 或任何业务卷操作；若任一 facts lane 对账失败，关闭 facts reads 即可回退旧读路径。

最后更新：2026-09-15

### 2026-09-15 第六批施工：Playwright 冷启动稳定性修复

- **问题定位**：在 Debian Node 临时容器中测得 Vite 开发服务器首次依赖优化请求约 106 秒；Chromium、Firefox、WebKit 六个用例均在默认 30 秒 `page.goto` 导航超时，未进入断言阶段。该失败属于测试服务冷启动，不代表业务页面断言失败。
- **代码变更**：`frontend/playwright.config.ts` 的 `webServer` 改为先构建再执行 `vite preview`，直接提供生产 bundle；增加 120 秒导航/用例超时及 10 秒断言超时。`frontend/e2e/smoke.spec.ts` 的首个用例等待文档 commit，时间契约用例等待 DOMContentLoaded，避免把构建/依赖优化耗时计入页面功能断言。
- **产物治理**：根目录 `.gitignore` 新增 `frontend/test-results/`，Playwright trace/error 报告不再污染工作树。
- **运行方式**：设置 `PLAYWRIGHT_BASE_URL` 时跳过本地 `webServer`，可在 Docker Desktop 中直接复用已启动的 Nginx 前端；未设置时默认构建并预览本地 bundle。
- **类型门禁**：`frontend/tsconfig.node.json` 纳入 `playwright.config.ts`，使常规 `pnpm run type-check` 也能检查测试配置而不是只检查 Vite 配置。
- **压测工具**：`scripts/stress-statistics.py` 现同时输出统计与业务请求的 P95/P99，继续只报告状态码和延迟摘要，不写入业务库；生产副本压测仍需使用隔离副本并补充连接池/RSS/worker 指标。
- **只读基线**：当前 Docker backend（facts writes=true、reads=false）统计 dashboard 30 并发为 `200×30`、P95 `0.5951s`、P99 `0.5988s`；100 并发为 `200×100`、P95 `1.2821s`、P99 `1.2864s`。后端容器无错误响应，资源快照约 `174.8MiB`；该结果不是生产副本发布签字。
- **本地服务复核**：在前端构建镜像中启动 `vite preview` 并请求 `/login` 返回 HTTP 200（455 bytes），证明新 `webServer` 命令可提供构建后的静态入口。
- **脚本门禁**：`stress-statistics.py` 的 Ruff 与 `py_compile` 均通过。
- **验证结果**：backend `compileall`、pytest `61 passed/3 skipped`、Ruff 与 `git diff --check` 通过；Playwright 配置变更后需在 GitHub Ubuntu（`install --with-deps`）重新运行三浏览器矩阵，当前仍不能据此标记 AC-REV3-21 已完成。
- **状态**：施工中，生产 `STATISTICS_FACT_READS=false` 保持不变；待 CI 三浏览器证据、生产副本混合容量压测、68 条兼容 warning 风险接受及发布签字完成后再进入发布候选。
