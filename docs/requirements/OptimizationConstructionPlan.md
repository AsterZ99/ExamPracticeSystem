# 系统稳定性与体验优化施工文档

> 文档版本：1.0  
> 编制日期：2026-09-12  
> 任务等级：L3（跨模块、数据库迁移、鉴权与考试核心链路）  
> 当前状态：分批施工中（2026-09-15 第三轮复审已复现 facts 排行榜漏算白卷；发布状态为暂缓，后续施工与最终发布改以 `Review3ConstructionPlan.md` 的 R0～R6、AC-REV3-1～25 为准）  
> 适用范围：`backend/`、`frontend/`、`scripts/`、`docs/`、Docker Compose 部署  
> 关联文档：`AGENTS.md`、`docs/DEVELOPMENT.md`、`docs/requirements/ExamPracticeSystem.md`、`docs/requirements/FutureImprovements.md`

---

> 2026-09-12 implementation update: OPT-02 is code-complete and verified through migration, unit tests, Docker build, and API smoke. Browser acceptance remains pending.

> 2026-09-14 verification update (F1/F2/F6 browser canary): Docker Edge
> acceptance exercised the exam mark/unmark flow, server draft persistence,
> offline cancellation followed by refresh, and a 10,000-question browse
> session. 1000/5000/10000-question sessions all retained four type-group
> headers while the virtual navigator rendered only 124-129 cells; direct
> number jump, ArrowRight navigation, and a 375px viewport had no horizontal
> overflow. The offline cancellation restored an unmarked state and advanced
> the server draft revision. At that stage API-level stale revision handling
> remained the authoritative two-tab contract; the explicit two-tab conflict
> replay and timeout/restart evidence was completed in the F1/F2 verification
> update below.

> 2026-09-14 quality-gate fix: the expiry-worker unit test now disables the
> optional facts dual-write for its fake database, so the canary environment
> does not count AnswerFact rows as Attempts. Three repository maintenance
> scripts with malformed encoded string literals were repaired and compile
> successfully. Runtime Alembic remains `027 (head)`.

> 2026-09-14 verification update (F1/F2 browser, concurrency and restart):
> two Edge tabs loaded exam 490/session 635. Tab 1 advanced the server draft
> to revision 1; Tab 2 saved with the stale revision and received `409
> DRAFT_CONFLICT`, displayed the conflict alert, and successfully exercised
> both "Use server draft" and "Keep local and retry" paths (final revision 3,
> server marks were an explicit empty set). Session 635 was then expired and
> finalized by the 30-second worker as `submitted/timeout`; a second sweep
> returned 0 and the Attempt count stayed 1. A fresh session 636 was expired
> before a backend restart; startup sweep finalized it as `submitted/timeout`
> with exactly one Attempt, and a post-restart sweep again returned 0. A
> separate mixed race on session 646 (20 manual submits started together with
> the expiry worker) returned 20×200, produced one timeout Attempt and one
> Wrong update per answered question, and preserved the finalized answer
> snapshot. AC-FIX-1～10 are accepted; F1/F2 browser and
> restart evidence is now recorded below.

> 2026-09-12 implementation update (OPT-03): statistics endpoints now use a
> bounded 15-second process cache with per-key single-flight, a maximum of two
> concurrent aggregations, 200 ms enqueue protection (429 + Retry-After), and
> a five-second follower timeout (504). Exam/practice writes invalidate the
> snapshots. SQLAlchemy pool controls and read-only concurrency diagnostics are
> configurable through environment variables. Analysis and ranking pages use
> 300 ms debounce, AbortController cancellation, and in-flight promise reuse.
> Backend unit tests, Docker build, API smoke, and a 30-request concurrency
> check pass; browser acceptance remains pending.

> 2026-09-13 implementation update (OPT-04): frontend removed the unmaintained
> `xlsx@0.18.5` runtime package and now receives XLSX headers from the backend
> preview endpoint. `axios@1.20.0` is installed with audited `linkify-it@5.0.2`,
> `nanoid@3.3.19`, and `postcss@8.5.28` overrides. Backend replaced the
> vulnerable `python-jose/ecdsa` chain with `PyJWT@2.14.0`, and upgraded
> FastAPI/Starlette and python-multipart. Frontend `pnpm audit` reports
> high=0/critical=0; OSV lockfile audit reports no backend vulnerabilities.
> Full build, unittest (22), compileall, API smoke, and 30-request statistics
> stress checks pass. A pip-audit retry from a network-enabled CI runner is
> still required because the local PyPI endpoint timed out.

> 2026-09-13 implementation update (OPT-05): exam sessions now have an
> active/submitted/expired lifecycle, a partial unique (user, exam) active
> constraint, server-owned draft answers, marked question IDs, and draft
> timestamps. `POST /exams/{id}/start` reuses an unexpired session and handles
> concurrent starts; `PUT /exams/{id}/sessions/{session_id}/draft` validates
> snapshot IDs and persists drafts. Submit merges the latest server draft,
> rejects late unsaved answers, records manual/timeout reason, and is
> idempotent by returning the existing attempt. A 30-second maintenance sweep
> finalizes due sessions after restart. Smoke coverage now verifies reuse,
> draft/mark persistence, and repeated-submit idempotency.

> 2026-09-13 implementation update (OPT-05/F1): extracted
> `finalize_exam_session()` as the single grading transaction used by manual
> submit, start-after-deadline, and the 30-second expiry worker. Timeout
> sessions now grade the last server-owned draft and become `submitted` with
> `submission_reason=timeout`; malformed legacy snapshots alone remain
> `expired`. `Attempt.answers` and the immutable question snapshot now store
> the exact finalized answer object used for grading. Migration 024 adds a
> partial unique index on `attempts.session_id`, and the backend unit-test suite plus
> a live timeout sweep and 20-way submit race check pass. AC-FIX-1～5 still require dedicated
> concurrent and restart acceptance before the task can be archived. A late
> draft request is also finalized from the stored draft before returning 409.

> 2026-09-13 implementation update (OPT-05/F2): added `exam_sessions.revision`
> (migration 025) and made draft writes optimistic-locked. Every draft request
> carries `expected_revision`; stale writes return structured `409 DRAFT_CONFLICT`
> with the coherent server revision, answers and marked IDs, without changing
> the stored draft. The frontend persists revision/dirty state, sends complete
> snapshots, retries synchronisation before navigation, page hiding and submit,
> and exposes conflict/error/synchronised status. Server state now wins over
> stale marked-question storage; offline cancellation is not merged back in.
> Backend tests increased to 33 and smoke covers revision advancement, stale
> conflict and no-overwrite behaviour. AC-FIX-6～10 still require browser and
> two-tab acceptance before archival.

当前施工状态：F1/F2/F3/F4/F6 已完成原 AC-FIX 专项验证，但第二轮复验发现其边界契约尚未全部闭环：无 revision 的会话交卷仍可绕过乐观锁、到期 worker 的批量锁会被逐条提交提前释放、部分统计入口仍全量解析历史 JSON、练习会话活动数限制可被并发创建绕过。原验收记录作为已验证基线保留，最终发布改以下文第 28 节 G1～G6 为准。F5 当前审计为 0 个阻断问题、67 条旧客户端逗号选项 warning（数量随 smoke 测试数据变化）。

> 2026-09-13 审查更正（施工前基线）：后台扫描只把到期会话标记为 `expired`，不会创建 Attempt 或更新 Wrong；超时判分使用 `submitted_answers`，但 `Attempt.answers` 仍保存 `body.answers`；草稿没有服务端 revision；旧 `/pk/rankings` 接口绕过统计缓存和并发保护。F1 已修复前两项并新增唯一约束，但此前“OPT-05 代码施工完成”“Q4/Q6 已解决”等表述仍不作为完成依据，统一以后文第 27 节修复验收为准。

> 2026-09-14 implementation update (OPT-03/F3): the legacy `/pk/rankings`
> endpoint now shares the same bounded cache/single-flight key as
> `/pk/rankings/summary`; exam rankings use the same semaphore as other
> statistics. Question/bank changes, approved knowledge supplements, wrong
> state changes and user deletion invalidate snapshots after commit. The
> statistics stress script can run an authenticated business probe during
> aggregation and fails on a configured P95 threshold. AC-FIX-11～14 are now
> accepted by the live mixed-endpoint, 429/Retry-After, write-after-
> invalidation and practice/submit latency probes documented below.

> 2026-09-14 verification update (OPT-03/F3): live Docker mixed probes
> completed with 30 concurrent `/pk/rankings` requests and authenticated
> business writes in the same executor. Five practice-answer saves returned
> all 2xx (statistics P95 0.2399s, business P95 0.2821s); five repeated exam
> submits also returned all 2xx (statistics P95 0.2494s, submit P95 0.2736s),
> both below the 0.5s gate. The stress script now accepts
> `--business-body-file` for shell-safe UTF-8 JSON input. Probe sessions were
> deleted after verification. AC-FIX-11～14 acceptance evidence is now
> complete: a 30-request
> alternating legacy/summary probe returned 30×200; a 30-key probe returned
> 15×429 with `Retry-After: 1`; practice-save and repeated-submit P95 stayed
> below 500ms; and a post-write ranking summary reflected the new practice
> attempt immediately after cache invalidation. F3 is ready for archival,
> while the overall release remains blocked by F1/F2/F5/F6 browser and
> data-review gates.

> 2026-09-14 implementation update (OPT-09/F4): default practice-session
> creation now selects only question IDs/types; single-answer and judge
> filters are pushed into PostgreSQL, while the legacy
> `exclude_all_correct_multi` filter retains its metadata compatibility path.
> Session answers lock the session
> row, derive an immutable server event key and commit PracticeAttempt, Wrong
> and session.answers together. Runtime
> verification against an isolated 10,000-question bank returned a 50-question
> session summary in 48.6 ms; the ID/type EXPLAIN plan uses `ix_questions_bank_id`
> with row width 11 and no options/answer projection. A live 20-way same-question
> probe returned 20×200 responses; statistics total attempts and the Wrong
> count each increased by exactly one, matching the server-derived idempotency
> key. The commit-failure rollback contract is covered by the transaction
> unit test. AC-FIX-15～19 are accepted and F4 is ready for archival.

> 2026-09-14 implementation update (OPT-01/F5): manual question create/edit,
> import preview and final import now share choice-option/answer validation.
> Single answers must resolve to exactly one option; multiple answers must be
> non-empty, unique and wholly contained in options. Legacy letter and
> comma-delimited import forms are normalised without corrupting option text
> that itself contains commas. The read-only integrity audit now uses the same
> validator, reports blocking issues separately from legacy-client warnings,
> and never rewrites stored data. AC-FIX-20～22 still require administrator
> review of the current audit report and import-preview acceptance.

> 2026-09-14 verification update (OPT-01/F5): live multipart checks against
> Docker returned preview `200` with one validation error and final import
> `201` with `imported=0`/one skipped row when a single-answer value was
> outside its options. No invalid question was written. Combined with the
> read-only audit result (zero blocking issues, 47 legacy-client warnings),
> AC-FIX-20～21 are verified; AC-FIX-22 remains pending administrator review
> of the warning list and import acceptance.

> 2026-09-14 implementation update (OPT-08/OPT-07/F6): virtual navigator rows
> now include type-group headers in the same fixed-height model used for
> windowing and current-item scrolling. Practice/browse page prefetch rejects
> negative and out-of-range pages; `/about` now uses the password-ready
> dependency and the frontend forced-password message is readable Chinese.
> The unreachable legacy automatic-composition implementation was removed.
> AC-FIX-23～27 still require large-bank browser, keyboard and cross-tab
> acceptance.

> 2026-09-13 implementation update (OPT-06): automatic composition now uses a
> pruned bounded search with exact 100-point validation, balanced-share
> filtering, and cryptographic randomness. `POST /exams/compose-preview`
> returns the selected distribution, inventory snapshot, candidate count and
> a ten-minute user-bound `composition_token`; automatic create/edit requests
> validate the token and reject inventory changes with 409. ExamList now
> requires preview confirmation and supports re-randomising the distribution.

> 2026-09-14 implementation update (OPT-12): moved the read-only question
> integrity audit helper into `backend/app/services/question_integrity.py`;
> the repository script now only loads rows and prints JSON, and backend tests
> no longer import the root-level `scripts` package. Local unittest,
> compileall and script py_compile pass; a dedicated CI test image remains
> for full containerized test execution.

> 2026-09-14 implementation update (OPT-11 phase 1): migration 026 adds the
> immutable `answer_facts` table and required indexes. Exam and practice
> finalization can now dual-write one fact per answered question in the same
> transaction when `STATISTICS_FACT_WRITES=true`; a bounded restartable
> `scripts/backfill_answer_facts.py` uses PostgreSQL upsert on derived columns
> only, so reruns can repair newly-added snapshot fields without touching
> source attempts.
> `STATISTICS_FACT_READS=true` switches analysis question/dashboard aggregation
> to compact SQL `GROUP BY` queries. Both flags default to `false`; the Docker
> canary enables them after the isolated backfill parity gate passed. Rankings
> and user-dashboard reads remain on the legacy path as a rollback boundary.
> The read-only `scripts/verify_answer_facts.py` command compares legacy and
> fact totals and returns a non-zero status on any difference.

> 2026-09-14 runtime update (OPT-11): Docker PostgreSQL upgraded to Alembic
> `027 (head)`, including the immutable question-text snapshot. The backfill
> processed 568 exam rows and 470 practice rows;
> keyset pagination replaced the unsafe streaming-cursor/commit loop, and
> legacy practice rows without snapshots are reconstructed from current
> question metadata. Full legacy/fact parity now matches (1,302 answered
> items, 539 questions, all aggregate metrics equal at the acceptance
> baseline). The local canary has
> `STATISTICS_FACT_WRITES=true` and `STATISTICS_FACT_READS=true`; rerunning the
> backfill after smoke traffic remains idempotent.

> 2026-09-14 implementation update (OPT-12 CI baseline): added
> `.github/workflows/quality-gates.yml`. Pull requests now run the existing
> backend compile/unittest checks against PostgreSQL, Alembic upgrade/current,
> frontend type-check/build/audit, Compose syntax and whitespace checks.
> Ruff/pytest/Vitest/Playwright remain follow-up gates because they are not yet
> declared in the repository toolchain.

> 2026-09-14 runtime update (OPT-13): direct backend and Nginx-proxied uploads
> over 10 MiB both returned structured 413; wrong MIME and malformed XLSX
> returned 422; a 60 MiB-uncompressed ZIP bomb and 100,001-row CSV were
> rejected with 413. No parser expansion occurred before archive checks.

F1/F2/F3/F4/F6 当前状态：代码施工和对应 AC-FIX 专项验收均通过，待归档；F5 仍因 47 条旧客户端逗号选项 warning 等待管理员复核。整体发布还需完成依赖/CI、北京时间跨浏览器、生产副本性能与上传并发容量复测。

## 1. 文档目的

本文档将 2026-09-12 代码审计和用户反馈转化为可分批实施、可验证、可回滚的施工基线，覆盖以下问题：

1. 多选题偶发“全选仍判错”。
2. 统计页面响应慢，频繁请求会阻塞后端。
3. 自动组卷出现 `97 单选 + 1 多选 + 1 判断 + 1 填空` 等失衡分布，分值校验和预览不足。
4. 考试模式缺少题目标记和稍后检查能力。
5. 一次加载 1000 题以上时题号、题型徽标冲突，页面 DOM 和传输负担过重。
6. 部署环境中仍有时间显示不一致反馈。
7. 前一轮审计发现的鉴权、考试会话、依赖漏洞、测试缺口、类型缺口和大型模块维护问题。

本文档是后续单任务需求的总施工图；除“施工进度”明确标记的条目外，不代表上述功能已经实现。每个任务仍需遵循 `AGENTS.md`：读取任务范围、完成最小闭环、执行质量门禁、逐条验收并同步文档。

### 施工进度（2026-09-14）

| 任务 | 状态 | 本次交付 | 门禁/遗留 |
|------|------|----------|----------|
| OPT-01 多选判分与错题 streak | 代码施工完成，AC-FIX-20～21 已验证，AC-FIX-22 待管理员复核 | 多选答案端到端支持 `string[]`；保留旧字符串兼容；创建/编辑/导入拒绝重复选项；普通练习答对/答错在同一事务更新 Wrong 状态；新增只读题目完整性审计脚本；补充后端单元测试 | `compileall`、`unittest`、前端 `type-check`/`build`、Docker 构建、API smoke 与 multipart 预览/最终导入回归通过；审计阻断问题为 0、遗留逗号选项 warning 47 条，待管理员决定处置 |
| OPT-00 基线与测试骨架 | 待开发 | — | 需建立隔离数据库、Vitest/Playwright 和性能基线 |
| OPT-02 鉴权/JWT 加固 | 代码施工完成，待浏览器验收 | `token_version` 迁移；JWT `iat/ver/type` 校验；强制改密门禁；密码变更/重置撤销旧 token；补充鉴权单元测试和 smoke 回归 | 后端 `compileall`、17 项 unittest、Docker 构建、API smoke 已通过；待真实浏览器验证 |
| OPT-03 统计接口止血 | 代码施工及专项验收通过，待归档 | summary、兼容 `/pk/rankings` 与试卷排行榜统一进入 TTL/single-flight/semaphore；题库、题目、错题状态、知识补充审批等写路径提交后失效缓存；压测脚本支持业务 P95 门禁 | AC-FIX-11～14 已逐条验证：混合排行榜 30×200、不同 key 并发 429/Retry-After、统计压力下交卷/练习保存 P95 < 500ms、写入失效后可见 |
| OPT-04 依赖安全升级 | 代码施工完成，待 CI pip-audit 复核 | 移除 xlsx 与 python-jose/ecdsa 风险链，升级前后端依赖并锁定安全覆盖 | 前端 pnpm audit high/critical=0；后端 OSV 锁定依赖无已知漏洞；pip-audit 需在可访问 PyPI 的 CI 重试 |
| OPT-05 考试活动会话与服务端草稿 | **F1/F2 专项验收通过，待归档** | 统一结算、到期草稿结算、最终答案快照、Attempt 唯一索引，以及 revision 乐观锁、冲突响应、前端同步状态和标记恢复已实现 | AC-FIX-1～10 已完成；上线前保留生产容量复测 |
| OPT-06 自动组卷均衡随机与预览 | 代码施工完成，待边界验收 | 2026-09-13 | 剪枝搜索、100 分校验、签名预览 token、库存变化 409 |
| OPT-07 考试题目标记 | F2 专项验收通过，待归档 | 交互入口、服务端 revision 冲突处理和离线取消恢复已实现 | AC-FIX-8～10 的取消标记、同步失败和刷新恢复已验收 |
| OPT-08 共享虚拟化题目导航 | 专项验收通过，待归档 | 虚拟窗口已将题型组标题与题目行纳入统一固定行高模型；四位题号、键盘操作和分页边界已修复 | AC-FIX-23～24 的 1000/5000/10000 题、滚动和移动端结果已记录 |
| OPT-09 大题量会话化/按需加载 | F4 代码施工及专项验收通过，待归档 | 默认创建仅取候选 ID/题型；会话题目行锁、服务端幂等键及 PracticeAttempt/Wrong/session.answers 单事务已实现 | AC-FIX-15～19 已验证：大库查询计划、固定顺序、服务端幂等、同题并发单写入和失败全回滚 |
| OPT-10 北京时间全链路核验 | 代码已统一，待 API/浏览器验收 | `Asia/Shanghai` 后端连接、日志和前端格式化已统一 | 需三浏览器/历史时间抽样验收 |
| OPT-11 | 第一阶段及 Docker 回填/对账已通过，已在本地 canary 切读 | 2026-09-14 | 迁移 026/027（含题干快照）、同事务双写、SQL 聚合分析路径；全量旧新指标一致；生产需先回填再开启两个开关，保留旧路径回滚 |
| OPT-12 | 部分代码已交付，待 CI 完整门禁 | 2026-09-14 | 审计 helper 已移入 service；typed service、模块拆分和独立测试镜像仍待完成 |
| OPT-13 上传边界治理 | 代码及运行验收通过，待归档 | 分块读取、ZIP 解压/条目上限、行数上限、Nginx/前端 10 MiB 边界；直连/代理 413/422 已实测 | 并发上传内存峰值仍建议在生产数据副本复测 |

---

> 进度更新（2026-09-14）：OPT-07/08 已按第 27 节完成 AC-FIX-1～10、23～27 验收；OPT-05/F1/F2、OPT-03/F3、OPT-09/F4 进入待归档状态。OPT-01/F5 仍等待 47 条旧客户端 warning 管理员复核；OPT-02/04/06/10/12 的浏览器、CI、token 边界或时间契约门禁按各自条目保留。OPT-11 已完成 Docker 回填与全量对账并在本地 canary 切读，OPT-13 代码及运行边界验收通过。

## 2. 现状结论与代码证据

| 编号 | 问题 | 结论 | 主要证据 | 等级 |
|------|------|------|----------|------|
| R-01 | 多选全选误判 | 已确认 | `PracticeSession.vue` 将选项文本 `join(',')`，前后端又按中英文逗号拆分；选项自身含逗号时被错误拆开 | P0 |
| R-02 | 错题连续答对不增长 | 已确认 | 普通练习保存时答对直接 `continue`，未调用 `update_wrong_on_correct` | P0 |
| R-03 | 统计接口阻塞 | 已确认 | dashboard、排行榜、个人看板每次加载全部历史记录并在 Python 中解析 JSON 快照 | P0 |
| R-04 | 鉴权状态可绕过 | 已确认 | 部分接口只解码 `user_id`；强制改密主要靠前端；JWT 无服务端撤销版本 | P0 |
| R-05 | 依赖安全风险 | 待重新基线 | 前轮审计记录前端 8 个 high、10 个 moderate；后端 6 个包涉及 24 个漏洞 ID | P0 |
| R-06 | 自动组卷失衡 | 已确认 | 动态规划显式优先最大题目总数，同分时偏向靠前题型 | P1 |
| R-07 | 活动考试会话重复创建 | 已确认 | 每次调用 `/start` 都创建新会话、重新计时和抽题，无活动会话唯一约束 | P1 |
| R-08 | 到期自动交卷不可靠 | 已确认 | 服务端到期后拒绝提交；浏览器休眠、断网或请求延迟时前端自动交卷可能失败 | P1 |
| R-09 | 题目标记 | 功能缺失 | `ExamDraft` 只有题目和答案，无标记状态和对应 UI | P1 |
| R-10 | 1000+ 题导航 | 已确认 | 多页面固定 44/52px 网格且一次渲染全部导航项；练习接口允许返回 10000 题 | P1 |
| R-11 | 时间不一致 | 代码基本完成，环境待核验 | 应用、数据库会话和前端工具已使用 `Asia/Shanghai`；需检查部署版本、历史 naive 时间和 Docker 外层时间戳 | P1 |
| R-12 | 自动化测试不足 | 已确认 | 主要依赖会写真实数据库的 smoke 脚本，无 pytest/Vitest/Playwright/CI 完整门禁 | P1 |
| R-13 | 可维护性债务 | 已确认 | 大型 FastAPI 路由和 Vue 页面、复杂度超标函数、HTTP 响应类型覆盖不足、输入模型校验不足 | P2 |
| R-14 | 上传边界不一致 | 已确认 | Nginx 上传限制与后端整体读入内存策略缺少统一大小和流式处理约束 | P2 |

当前 Docker Desktop 未运行，本轮未对真实数据量、接口 P95、数据库执行计划和内存峰值做运行时复现。OPT-00 必须先建立可比较基线。

---

## 3. 总体目标与非目标

### 3.1 总体目标

- 核心判分结果只由服务端使用结构化答案判定，前后端结果一致。
- 统计请求不能拖慢登录、答题保存和交卷。
- 自动组卷在数学可行时随机产生合理、均衡的题型数量，并完整校验为 100 分。
- 同一用户同一试卷只有一个活动会话，到期时使用服务端已保存草稿可靠结算。
- 题目标记可保存、恢复、筛选和快速跳转。
- 1000～10000 题场景不出现题号重叠，导航不一次创建全部 DOM，题目正文不必一次全部传输。
- 所有面向用户的时间稳定显示为北京时间；JWT 等协议时间继续使用 UTC 时间点。
- 建立可重复、隔离、可在 CI 中运行的质量门禁。

### 3.2 非目标

- 本轮不改变考试满分 100 分的业务规则。
- 本轮不将系统改造成公网 SaaS、微服务或引入分布式中间件。
- 本轮不删除现有 Attempt、PracticeAttempt 或历史题目快照。
- 本轮不重算已经完成的历史考试成绩。
- 本轮不把题目标记计入成绩或公开成绩记录。
- 本轮不将 Docker 引擎生成的日志元数据时间强行改写；只统一应用日志正文和运维说明。

---

## 4. 施工原则

1. **先测试后改核心链路**：判分、鉴权、考试会话和统计迁移必须先补失败用例。
2. **提交记录是事实源**：客户端传入的 `correct` 仅作兼容，不参与最终判定。
3. **数据库采用扩展—迁移—切换**：先新增表/列并保持旧代码可运行，再双写、回填、校验和切读；本轮不删除旧字段。
4. **写入和派生事实同事务**：考试/练习记录、错题状态、答题事实必须成功或失败一致。
5. **考试公平性优先**：自动组卷数量在创建/编辑时确定并持久化；考生只随机具体题目，不随机分值结构。
6. **默认保护服务**：统计请求可返回短时缓存或 429，但不得无限占用资源拖垮交卷。
7. **兼容期可读旧数据**：历史逗号字符串和 JSON 快照继续可解析；新客户端只写新格式。
8. **禁止日志泄露**：不得记录密码、JWT、完整题目答案、考生答案或数据库连接凭据。

---

## 5. 目标架构

```text
浏览器
  ├─ typed services
  ├─ 请求取消/去重/防抖
  ├─ 考试草稿同步 + 题目标记
  └─ 虚拟化 QuestionNavigator
          │
          ▼
FastAPI
  ├─ authenticated user / password-ready 权限依赖
  ├─ answer grading service
  ├─ exam composition service
  ├─ exam session + finalization service
  ├─ statistics query service
  └─ cache/single-flight/并发保护
          │
          ▼
PostgreSQL
  ├─ 原始历史：attempts / practice_attempts / question_snapshot（保留）
  ├─ 会话草稿：exam_sessions.draft_answers / marked_question_ids / status
  ├─ 统计事实：answer_facts（一题一次作答）
  └─ 组合索引、唯一约束和事务锁
```

## 2026-09-14 G1-G5 施工记录（本轮）

- G1 交卷 revision：`AttemptSubmit.expected_revision` 已改为必填且 `ge=0`；缺失或负值在 Pydantic 层返回 422，旧 revision 返回结构化 `409 DRAFT_CONFLICT`。前端、smoke 和专项脚本均已补齐 revision 字段，并增加缺失 revision 无写入探针。
- G2 到期 worker：每次仅领取一条 `FOR UPDATE SKIP LOCKED` 会话，每条独立事务并重新查询/加锁；单条快照错误隔离为 `expired`，数据库异常记录 session_id 并跳过本轮，后续轮次重试；新增 claimed/finalized/quarantined/failed/skipped/max-latency 日志指标。
- G3 统计 SQL 聚合：排行榜、管理员看板、个人看板在 `STATISTICS_FACT_READS=true` 时使用 `answer_facts` 标量 `GROUP BY`；最近 20 条提交使用有界列投影，旧 JSON 聚合保留为可控回滚路径。Docker canary 四个统计入口均返回 200。
- G4 练习会话并发准入：创建会话在过期清理和活动数检查前获取用户级事务 advisory lock，避免并发绕过 `PRACTICE_SESSION_MAX_ACTIVE`；单题作答题库名称查询收敛为涉及 bank_id 的列投影。
- G5 迁移门禁：迁移 024 创建唯一索引前新增只读重复 `session_id` 预检，发现重复时输出最多 20 个 session_id/count 并中止，不删除或改写历史 Attempt。

本轮检查：backend `compileall`、57 项 unittest、API smoke、Docker backend build、Alembic `027 (head)` 及四个 facts 统计入口通过。G6（pytest/Ruff/Vitest/Playwright、三浏览器时间契约和生产容量基线）仍为发布门禁，整体不得标记为正式发布。

---

## 6. 分批施工顺序

| 批次 | 任务 | 前置依赖 | 是否数据库迁移 | 发布目标 |
|------|------|----------|----------------|----------|
| A | OPT-00 基线与测试骨架 | 无 | 否 | 获得可重复测试和性能基线 |
| A | OPT-01 多选判分与错题 streak | OPT-00 | 否 | 消除已知错误判分 |
| A | OPT-02 鉴权/JWT 加固 | OPT-00 | 是 | 关闭旧 token 和强制改密绕过 |
| A | OPT-03 统计接口止血 | OPT-00 | 否 | 频繁访问不再拖垮服务 |
| A | OPT-04 依赖漏洞升级 | OPT-00 | 视升级而定 | 清除可修复高危漏洞 |
| B | OPT-05 考试活动会话与服务端草稿 | OPT-00、OPT-02 | 是 | 重复开始幂等、到期可靠结算 |
| B | OPT-06 自动组卷均衡随机与预览 | OPT-00 | 否 | 消除极端分布并强化分值校验 |
| B | OPT-07 考试题目标记 | OPT-05 | 使用 OPT-05 列 | 标记、恢复、筛选、跳转闭环 |
| C | OPT-08 共享虚拟化题目导航 | OPT-00 | 否 | 修复 1000+ 布局和 DOM 压力 |
| C | OPT-09 大题量会话化/按需加载 | OPT-08 | 可选 | 降低首次传输和内存占用 |
| C | OPT-10 北京时间全链路核验 | OPT-00 | 仅确认需要时 | 部署、API、历史数据和浏览器一致 |
| D | OPT-11 答题事实表与统计 SQL 化 | OPT-00、OPT-03 | 是 | 根治全量 JSON 聚合 |
| D | OPT-12 模块拆分、类型与 CI | 前述行为稳定 | 否 | 降低后续维护和回归成本 |
| D | OPT-13 上传边界治理 | OPT-00 | 否 | 限制内存和请求体风险 |

约束：一个实现提交只处理一个 OPT 任务或一个明确子任务。OPT-02、OPT-05、OPT-11 不得合并为一次大迁移提交。

---

## 7. OPT-00：基线与测试骨架

### 7.1 范围

- 后端建立 `pytest` 测试目录和 PostgreSQL 隔离测试数据库。
- 每个测试使用事务回滚或独立 schema；禁止写开发/生产数据库。
- 前端引入 Vitest；关键交互引入 Playwright。
- 增加性能脚本，至少覆盖：统计看板、排行榜、个人看板、练习保存、开始考试、保存草稿、交卷。
- 记录测试硬件、数据库记录数、并发数、P50/P95/P99、错误率、CPU、内存和数据库连接数。
- 保存 `EXPLAIN (ANALYZE, BUFFERS)`，但不得在生产高峰直接执行重型分析。

### 7.2 基线数据集

- 用户：50、200 两档。
- 题目：1,000、10,000 两档。
- 考试记录：10,000 条。
- 练习记录：50,000 条。
- 答题事实：不少于 500,000 条。
- 特殊题目：选项含中文逗号、英文逗号、大小写、前后空格、重复文本、全选正确答案。

### 7.3 产物

- `backend/tests/`：单元、API、事务和迁移测试。
- `frontend/src/**/*.spec.ts`：工具与组件测试。
- `frontend/e2e/`：考试、标记、大题量和跨时区场景。
- `tests/performance/` 或 `scripts/performance/`：可配置压测入口。
- 基线报告写入对应任务需求文档，不提交真实用户数据或生产备份。

### 7.4 验收

- AC-OPT00-1：测试运行时无法连接配置中的生产数据库地址。
- AC-OPT00-2：失败测试退出码非 0，CI 能阻止合并。
- AC-OPT00-3：同一基线脚本连续运行两次，测试数据可清理或隔离。
- AC-OPT00-4：性能报告包含数据规模、并发数和 P95，不只记录单次最快结果。

---

## 8. OPT-01：多选判分与错题状态修复

### 8.1 数据契约

- 新版多选用户答案统一为 JSON 数组：`["选项一", "选项二"]`。
- 单选、判断、填空、简答继续使用字符串。
- 新版前端禁止使用逗号拼接多选答案。
- 后端判分函数继续读取历史 JSON 字符串和逗号字符串，但兼容解析仅用于旧数据/旧客户端。
- 多选按无序集合判定；提交数组中的空值会丢弃、重复值按大小写不敏感规则显式归一为集合，前后端使用同一确定性规则。

### 8.2 后端改造

- 为练习提交 schema 使用按题型验证的答案联合类型，至少保证多选可原样接收 `list[str]`。
- `normalize_answer` 对数组逐项处理，不再对数组元素按标点拆分。
- 服务端忽略客户端 `correct`，始终根据题库正确答案重判。
- 普通练习答对时锁定现有 Wrong 并调用 `update_wrong_on_correct`；答错调用 `update_wrong_on_incorrect`。
- 在题目创建、编辑、导入预览和正式导入中拒绝重复选项文本。
- 提供一次性只读审计脚本，列出：重复选项、含逗号选项、非法多选答案、正确答案不属于 options 的题目。数据修复必须由管理员确认，脚本不得自动猜测正确答案。

审计脚本落点：`scripts/audit_question_integrity.py`。在 `backend` 目录、加载正常应用环境后运行
`python ../scripts/audit_question_integrity.py`；脚本只读数据库并输出 JSON，不会自动修复数据。

### 8.3 前端改造

- `PracticeSession.vue` 的 `AnswerState.userAnswer` 支持 `string | string[]`。
- 多选本地校验、保存、恢复、高亮和提交全部使用数组。
- 共享 `answers.ts` 只负责展示格式化，不作为传输格式转换器。

### 8.4 验收

- AC-OPT01-1：含中英文逗号的选项可全选并正确判分。
- AC-OPT01-2：多选提交顺序不同，判分相同。
- AC-OPT01-3：重复选项在创建、编辑和导入预览阶段被拒绝并给出题号/行号。
- AC-OPT01-4：旧逗号字符串和旧 JSON 字符串历史详情仍可读取。
- AC-OPT01-5：普通练习中的错题连续答对 3 次后进入已掌握；再次答错会按现有规则复位。
- AC-OPT01-6：考试、练习、错题重练三条链路使用同一服务端判分函数。

---

## 9. OPT-02：鉴权与 JWT 生命周期加固

### 9.1 数据模型

在 `users` 增加：

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `token_version` | integer not null | 0 | 密码修改、密码重置或管理员撤销会话时递增 |

迁移只新增列，不删除任何现有字段。旧用户回填为 0。

### 9.2 Token 契约

- access/refresh token 均包含 `sub`、`type`、`exp`、`iat`、`ver`。
- `ver` 必须等于数据库 `users.token_version`。
- 用户不存在、版本不匹配、token 类型错误、过期统一返回 401；响应不得泄露具体账号状态。
- 密码修改和管理员密码重置后递增 `token_version`。
- 修改密码成功后选择以下固定行为：返回一对新 token，并立即使旧 token 失效。

### 9.3 权限依赖

- `get_authenticated_user`：解码 token、加载用户、校验 token_version。
- `require_password_ready`：在上述基础上拒绝 `must_change_password=true`，返回 403 和稳定错误码 `PASSWORD_CHANGE_REQUIRED`。
- `require_admin`：依赖 `require_password_ready`。
- 登录、刷新、查询本人基本信息和修改密码允许强制改密用户访问；考试、练习、统计、题库等业务接口必须依赖 `require_password_ready`。
- 移除业务接口仅依赖裸 `get_current_user_id` 的做法。

### 9.4 验收

- AC-OPT02-1：强制改密用户直接调用业务 API 返回 `PASSWORD_CHANGE_REQUIRED`。
- AC-OPT02-2：密码重置前签发的 access 和 refresh token 均立即失效。
- AC-OPT02-3：用户被删除后旧 token 访问所有业务接口均返回 401。
- AC-OPT02-4：普通用户不能通过直接调用 API 绕过管理员权限。
- AC-OPT02-5：多实例使用相同 SECRET_KEY 时 token_version 行为一致。

### 9.4 本次施工记录（2026-09-12）

- `users.token_version` 通过 Alembic 迁移 021 增加，历史用户回填为 0。
- access/refresh token 统一包含 `sub/type/exp/iat/ver`；类型、过期、签名、版本和用户存在性失败均返回 401。
- 密码修改、管理员重置密码和密码申请处理均递增版本；修改密码返回新 token 对并立即使旧 token 失效。
- 业务接口统一依赖 `require_password_ready`（或其 id 适配依赖）；强制改密用户仅可登录、刷新、查看 `/users/me` 和修改密码。
- `scripts/smoke-api.py` 增加 token 类型错误、强制改密门禁、旧 token 撤销和新 token 可用性验证。

---

## 10. OPT-03：统计接口立即止血

### 10.1 后端保护

- 为 dashboard、admin-dashboard、rankings summary、兼容 `/pk/rankings`、试卷排行榜和个人 dashboard 按“接口 + 用户/角色 + bank_id + 其他筛选”建立短 TTL 缓存；同一排行榜快照由兼容单卡与汇总接口共享。
- 建议 TTL：15 秒；页面可展示“统计截至时间”。
- 同一缓存 key 同时只允许一个计算任务；其他请求等待同一结果，不重复扫描。
- 每进程最多允许 2 个不同 key 的重统计计算。无法在 200ms 内进入队列时返回 429，并设置 `Retry-After`。
- 等待 single-flight 最长 5 秒；超时返回明确 JSON 错误，不无限占用工作线程。
- 考试/练习提交、错题状态更新、知识补充审批及题库/题目/用户管理写入成功后失效受影响的全局、题库和用户缓存。
- 数据库连接增加可配置的 `pool_pre_ping`、`pool_size`、`max_overflow`、`pool_timeout`；建议初始值 10/10/5 秒，必须通过压测确认，不得只靠放大连接池解决。
- 记录接口耗时、缓存命中、并发拒绝和聚合记录数，不记录答题内容。

### 10.2 前端保护

- 统计筛选变化防抖 300ms。
- 新请求开始时使用 AbortController 取消旧请求。
- 相同参数已有请求时复用 Promise。
- 组件卸载后取消请求，禁止旧响应覆盖新筛选结果。
- 收到 429 时保留上一份数据并提示稍后重试，不自动高频重放。
- 首页非关键 `/about` 轮询调低频率或只在页面可见时执行；健康页离开页面立即停止轮询。

### 10.3 验收

- AC-OPT03-1：30 个相同参数并发请求只触发一次实际聚合。
- AC-OPT03-2：持续切换题库不会出现旧响应覆盖新结果。
- AC-OPT03-3：统计压力下练习保存和交卷 P95 仍小于 500ms。
- AC-OPT03-4：30 并发统计请求无 5xx、进程不退出、数据库连接不耗尽。
- AC-OPT03-5：缓存失效后新提交在不超过 15 秒内反映到统计页面。

性能阈值以代表性内网机器为准；首次建议目标为冷统计 P95 < 3 秒、缓存命中 P95 < 1 秒。

---

## 11. OPT-04：依赖安全升级

### 11.1 流程

1. 在锁文件不变的情况下重新运行 `pnpm audit` 和 `pip-audit`，保存日期、包、CVE、可修复版本和是否为运行时依赖。
2. 先升级直接依赖，再更新传递依赖锁文件；前后端分开提交。
3. 每组升级执行完整单元、API、构建和浏览器核心链路。
4. 无修复版本的漏洞需记录：可利用条件、当前暴露面、临时缓解和重新检查日期。
5. 禁止使用忽略所有 audit 错误的方式让 CI 变绿。

### 11.2 验收

- AC-OPT04-1：可修复的 high/critical 运行时漏洞为 0。
- AC-OPT04-2：剩余漏洞均有逐项风险接受记录，不得只给总数。
- AC-OPT04-3：锁文件、Docker 构建和离线迁移包使用同一依赖版本。

---

## 12. OPT-05：活动考试会话、草稿与到期结算

### 12.1 数据模型

为 `exam_sessions` 扩展：

| 字段 | 类型 | 说明 |
|------|------|------|
| `status` | varchar(20) not null | `active/submitted/expired` |
| `draft_answers` | jsonb not null default `{}` | 服务端最后接收的答案草稿 |
| `marked_question_ids` | jsonb not null default `[]` | 已标记题目 ID |
| `draft_updated_at` | timestamptz nullable | 最近草稿保存时间 |
| `submission_reason` | varchar(20) nullable | `manual/timeout`；历史失效会话为空 |
| `revision` | int not null default `0` | 草稿乐观锁版本，每次成功完整写入后递增 |

- 建立 `(user_id, exam_id) WHERE status='active'` 部分唯一索引。
- 迁移时：`submitted_at IS NOT NULL` → submitted；未提交且已到期 → expired；其余 → active。
- 旧版本应用回滚时必须能忽略新增列，因此本阶段不删除或收紧旧字段。

### 12.2 API

#### `POST /api/v1/exams/{exam_id}/start`

- 同一用户/试卷已有未过期 active 会话时返回原会话和原截止时间，不重新抽题。
- 已过期 active 会话先结算/标记 expired，再允许新建。
- 并发 start 依靠唯一索引和事务重试保证最终只有一条 active。
- 响应增加 `reused: boolean`。

#### `PUT /api/v1/exams/{exam_id}/sessions/{session_id}/draft`

请求：

```json
{
  "answers": {"101": "选项", "102": ["选项一", "选项二"]},
  "marked_question_ids": [103, 108],
  "expected_revision": 3,
  "client_updated_at": "2026-09-12T10:00:00+08:00"
}
```

- 只允许会话本人、匹配 exam、status=active 且服务端当前时间未到期时写入。
- 题目 ID 必须属于会话快照；额外 ID 返回 400。
- `expected_revision` 必须等于服务端当前版本；旧版本返回结构化 `409 DRAFT_CONFLICT`，`context` 携带 `server_revision`、`server_answers` 和 `server_marked_question_ids`，且不覆盖新草稿。
- 成功写入返回递增后的 `revision`；请求使用完整答案/标记快照而非增量合并，支持离线取消标记。
- 不信任客户端时间决定截止；接口不创建 Attempt。

#### `POST /api/v1/exams/{exam_id}/submit`

- 先锁定会话并校验可选 `expected_revision`，再合并本次请求答案与服务端草稿并调用统一结算服务；新客户端必须携带 revision 以防旧标签页提交覆盖新草稿。
- 重复提交返回既有 Attempt 结果，或保持现有 409 但前端随后可获取结果；实施前统一一种契约并写测试。建议改为幂等返回既有结果。

### 12.3 到期结算

- 抽取 `finalize_exam_session()`，手动交卷和到期任务共用。
- 后端 lifespan 启动轻量扫描任务，建议每 30 秒处理到期 active 会话，使用 `FOR UPDATE SKIP LOCKED` 分批执行。
- 后端重启后继续处理已到期 active 会话。
- 到期成绩使用截止前最后成功保存的服务端草稿；未保存答案按未答处理。成功自动结算后状态为 `submitted`、reason 为 `timeout`；`expired` 只用于不能安全补生成历史成绩的旧会话或明确作废会话。
- 结算、Attempt、Wrong、answer_facts（启用后）和 session 状态在同一事务提交。
- 前端仍显示倒计时和主动提交，但不再是到期可靠性的唯一责任方。

### 12.4 前端草稿策略

- 答案变更后 500ms 防抖同步；切题、页面隐藏、手动交卷前立即同步。
- sessionStorage 保留为断网缓冲，服务端草稿为恢复主来源。
- 同步失败展示非阻塞但持续可见的“草稿未同步”状态。
- 网络恢复后只重试最新版本，不顺序重放所有旧草稿。
- 服务端 revision 冲突不静默覆盖：页面持续显示冲突状态，用户可显式采用服务器草稿或保留本地草稿并以新 revision 重试；同步成功后状态提示消失。

### 12.5 验收

- AC-OPT05-1：并发 10 次 start 最终只有一个 active 会话，题目和截止时间不变。
- AC-OPT05-2：刷新、重新登录后从服务端恢复同一会话和答案。
- AC-OPT05-3：浏览器休眠超过截止时间，后端仍按最后草稿生成唯一成绩。
- AC-OPT05-4：手动交卷与到期任务竞争时只产生一条 Attempt。
- AC-OPT05-5：截止时间后提交新答案不会进入成绩。
- AC-OPT05-6：后端重启后可继续结算遗留到期会话。

---

## 13. OPT-06：自动组卷均衡随机与分值校验

### 13.1 固定业务规则

- 总分固定为 100，题数和单题分值均为正整数。
- 选中的每种题型至少 1 题，且不超过题库库存。
- 自动模式不得由客户端直接指定 `question_count`；手动模式每个 section 必须指定。
- 自动模式选择不少于 3 种题型时，任一题型分项得分默认不得超过 60 分。
- 60% 规则只约束自动模式；手动模式由创建者明确配置，但仍校验总分和库存。
- 数量随机发生在创建/编辑预览时，确认后持久化。考生开始考试时不重新随机题型数量。
- 数学约束可能只有一个可行解；此时系统必须如实提示“当前配置只有一种可行分布”，不能伪造随机性。

### 13.2 算法

对每个选中题型 `i`：

- `s_i`：每题分值。
- `a_i`：题库可用数量。
- `c_i`：待求题数，满足 `1 <= c_i <= a_i`。
- 约束：`sum(c_i * s_i) = 100`。
- 得分占比：`p_i = c_i * s_i / 100`。
- 均衡损失：`loss = sum((p_i - 1/n)^2)`。

施工算法：

1. 使用有界动态规划或深度优先剪枝枚举所有 100 分可行向量；目标分固定为 100，搜索空间可控。
2. 当 `n >= 3` 时过滤 `p_i > 0.60` 的向量。
3. 按 `loss` 从小到大排序，不再以总题数最大为目标。
4. 从前 `min(20, 可行解数量)` 个候选中使用 `secrets.choice` 等概率选择。
5. 返回候选数量、所选分布、分项得分、总题数、库存和是否具备随机空间。
6. 无 100 分解返回 `NO_EXACT_TOTAL`；只有超 60% 解返回 `COMPOSITION_IMBALANCED`；库存不足返回 `INSUFFICIENT_QUESTIONS`。

### 13.3 预览与确认 API

新增 `POST /api/v1/exams/compose-preview`：

```json
{
  "bank_id": 1,
  "sections": [
    {"question_type": "single", "score_per_question": 2},
    {"question_type": "multiple", "score_per_question": 4},
    {"question_type": "judge", "score_per_question": 2},
    {"question_type": "fill", "score_per_question": 5}
  ]
}
```

响应包含：

- `resolved_sections`
- `subtotal_score`
- `total_questions`
- `available_counts`
- `candidate_count`
- `randomized`
- `warnings`
- 有效期 10 分钟、绑定用户和题库的签名 `composition_token`

创建/编辑自动试卷必须提交 `composition_token`。后端验证签名、用户、输入配置、有效期和当前库存，再持久化 token 中的预览数量，保证“预览即创建结果”。库存变化时返回 409，要求重新预览。

### 13.4 前端

- 配置变化后将旧预览标记为失效。
- 创建按钮前展示题型、题数、单题分值、分项小计、总分、库存余量。
- 显示“重新随机”按钮，重新请求预览。
- 失衡、无解、库存不足分别显示可操作的中文提示。

### 13.5 验收

- AC-OPT06-1：所有成功结果总分严格为 100，且题数不超过库存。
- AC-OPT06-2：有多个均衡解的固定测试数据连续预览 100 次至少出现 3 种分布。
- AC-OPT06-3：存在合规解时不得生成 97/1/1/1 或任一题型超过 60 分的分布。
- AC-OPT06-4：只有一种可行分布时明确提示，不将其描述为随机。
- AC-OPT06-5：过期、篡改、跨用户使用 preview token 均被拒绝。
- AC-OPT06-6：预览后库存减少导致不足时创建返回 409，不创建半成品试卷。
- AC-OPT06-7：手动和自动模式非法字段组合均返回结构化 400/422。

---

## 14. OPT-07：考试题目标记

### 14.1 交互规则

- 当前题标题区域增加“标记此题/取消标记”。
- 导航格使用橙色角标或描边表示标记，且可与当前、已答、未答状态同时表达。
- 增加“下一道标记题”和“只看标记题”入口。
- 标记不改变答案、不影响已答数量、不参与判分。
- 交卷确认框显示未答题数和已标记题数。
- 交卷成功后草稿中的标记随 session 完成保留在会话审计数据中，但普通成绩页默认不展示；前端本地草稿清除。

### 14.2 状态存储

- 前端使用 `Set<number>` 操作，序列化为 `number[]`。
- 与 OPT-05 草稿一起保存至 sessionStorage 和服务端。
- 恢复时过滤不属于当前 session 的题目 ID。

### 14.3 无障碍与主题

- 不能只依赖颜色，导航格需带图标或 `aria-label="已标记"`。
- 白天、黑夜、护眼主题均需有足够对比度。
- 键盘焦点可到达标记按钮和导航项。

### 14.4 验收

- AC-OPT07-1：标记和取消标记立即反映在题目标题、导航和计数中。
- AC-OPT07-2：刷新、重新登录后标记状态仍存在。
- AC-OPT07-3：标记状态与已答/未答互不覆盖。
- AC-OPT07-4：“下一道标记题”按题目顺序循环跳转。
- AC-OPT07-5：交卷结果和得分不受标记影响。

---

## 15. OPT-08：共享虚拟化题目导航

### 15.1 组件接口

新增共享 `QuestionNavigator.vue`，供考试、自由练习、背题、错题重练使用。

建议 props：

- `items: { id, index, type, state, marked }[]`
- `currentIndex`
- `groupByType`
- `virtualThreshold`，默认 300
- `showTypeBadge`

事件：`select(index)`、`jump(index)`、`filter-change`。

### 15.2 布局规则

- 题号单行显示，禁止与徽标重叠。
- 1～3 位题号可显示题型短徽标；4 位以上默认隐藏短徽标，使用颜色/tooltip。
- 单元格设置固定高度和明确最小宽度；窄屏切换为抽屉或顶部导航。
- 当前题改变时调用虚拟列表滚动到可视区域。
- 导航支持直接输入题号、未答筛选、标记筛选。

### 15.3 性能规则

- 超过 300 项启用虚拟化，导航 DOM 数量不得随总题数线性增长。
- 不在模板中对每个格子重复执行 `result.details.find()`；预先构建 Map。
- computed 中避免每次切题重新扫描和复制全部题目。
- 组件不得使用 `any`。

### 15.4 验收

- AC-OPT08-1：1000、5000、10000 题号无文字/徽标重叠和横向页面溢出。
- AC-OPT08-2：5000 题时导航 DOM 节点保持在虚拟窗口量级。
- AC-OPT08-3：题号跳转、当前题自动滚入、未答和标记筛选正确。
- AC-OPT08-4：四个使用页面的颜色语义、键盘操作和主题表现一致。
- AC-OPT08-5：移动端宽度下题目正文不被固定侧栏挤出视口。

---

## 16. OPT-09：大题量会话化与按需加载

OPT-08 解决 DOM 和显示问题，OPT-09 解决一次传输 10000 道题全文的问题。

### 16.1 自由练习/背题会话

- 配置提交后由服务端生成固定题目 ID 顺序并返回 `practice_session_id`、总数和分页导航元数据。
- 题目内容按索引范围分页获取，建议每页 50；当前题前后页面预取。
- 服务端限制单用户活动会话数和有效期，过期后可重新创建。
- 自由练习仍可即时判分，但正确答案仅在该题提交后返回；背题模式可直接返回答案。

### 16.2 API 草案

- `POST /api/v1/practice-sessions`
- `GET /api/v1/practice-sessions/{id}/items?offset=0&limit=50`
- `POST /api/v1/practice-sessions/{id}/answers`
- `DELETE /api/v1/practice-sessions/{id}`

### 16.3 验收

- AC-OPT09-1：选择 10000 题时首个响应不包含全部题目全文。
- AC-OPT09-2：顺序/随机顺序在同一会话内稳定，刷新后不改变。
- AC-OPT09-3：快速前后跳页不会显示错题或由旧响应覆盖当前题。
- AC-OPT09-4：完成统计、错题记录和原有筛选语义保持一致。

### 16.4 本次代码施工记录（2026-09-13）

- 新增 `practice_sessions` 表（Alembic 023），保存用户、模式、固定题目 ID/题型顺序、筛选配置、选项随机种子、答案状态和过期时间；默认单用户最多 3 个活动会话，TTL 120 分钟，分页大小 50，均可通过环境变量调整。
- 新增 `POST/GET/DELETE /api/v1/practice-sessions`、`GET /{id}/items` 和 `POST /{id}/answers`。创建响应仅包含会话元数据和题目 ID/题型，不包含题目正文；元数据会带回答题/答对题 ID 便于刷新恢复导航状态。练习模式在提交当前题后才返回正确答案，背题模式分页响应直接返回答案。
- 练习答题复用服务端 `is_correct_answer`、PracticeAttempt 和 Wrong 同事务记录链路，并使用服务端按 session/question 派生的幂等 event_id；题目删除或会话过期返回结构化 409/410。
- `PracticeSession.vue`、`BrowseSession.vue` 改为按页加载并预取前后页，使用页请求去重和导航序号避免快速跳转时旧响应覆盖当前题；配置页先创建会话再路由跳转，旧查询链接仍可兼容创建会话。
- 验收映射：AC-OPT09-1 由创建响应与分页接口分离保证；AC-OPT09-2 由 `question_ids` 持久化保证；AC-OPT09-3 由前端 `pageRequests`/`navigationToken` 保证；AC-OPT09-4 由复用既有判分、PracticeAttempt 与 Wrong 事务保证。真实 10000 题浏览器 DOM、网络瀑布和并发上限仍需发布前补测。

### 16.5 F4 修复施工记录（2026-09-14）

- 默认会话创建查询只读取 `Question.id/type`；只有启用答案筛选时才读取筛选所需的 options/answer，分页接口再按选中 ID 读取题目正文。
- 作答先对 `PracticeSession` 行加锁，忽略客户端 `event_id`，由服务端生成 `practice-session-{session_id}-{question_id}`；PracticeAttempt、Wrong 和 session.answers 通过 `commit=False` 在同一事务提交，异常统一回滚。
- 新增练习会话候选查询、服务端幂等和事务回滚契约测试；本机 unittest 共 43 项通过。隔离 10000 题库创建 50 题摘要约 48.6ms，EXPLAIN 仅投影 `id/type` 并使用 `ix_questions_bank_id`；Docker 运行库 20 路同题并发返回 20×200，统计总答题次数和 Wrong 计数各仅增加 1，事务失败回滚由单元测试覆盖。AC-FIX-15～19 全部通过，F4 待归档。

---

## 17. OPT-10：北京时间全链路核验

### 17.1 统一规则

- 数据库存储 `timestamptz` 时间点。
- 数据库会话、应用日志正文和用户界面使用 `Asia/Shanghai`。
- API 输出必须是带 `Z` 或显式偏移的 ISO 8601；面向用户的业务时间优先输出 `+08:00`。
- 前端展示统一调用 `frontend/src/utils/time.ts`，页面不得自行 `toLocaleString()`。
- JWT `exp/iat` 使用 UTC 时间点，属于协议行为，不改为北京时间字符串。
- 无偏移历史值在确认来源后按北京时间解释；禁止未抽样就批量平移八小时。

### 17.2 核验矩阵

覆盖注册、组卷创建、考试开始/截止/提交、练习记录、错题、通知、公告、反馈、知识补充、排行榜、看板、应用日志和 PostgreSQL 日志。

浏览器至少测试：

- 系统时区 Asia/Shanghai。
- 系统时区 UTC。
- 系统时区 America/Los_Angeles。

三种浏览器环境对同一时间点必须显示相同北京时间。

### 17.3 历史数据检查

- 按表统计时间列类型、naive/aware API 输出和异常时间范围。
- 抽样与业务事件、旧日志或备份时间核对。
- 只有确认数据实际含义错误时才编写迁移；迁移前后输出受影响行数和抽样对照。
- 运维文档明确：`docker logs --timestamps` 外层前缀可能是 UTC，应用日志正文是北京时间。
- 可执行 `python ../scripts/audit_time_contract.py` 做只读列级预检；发现显式 `TZ`、PostgreSQL
  会话时区任一不是 `Asia/Shanghai`，或存在有数据的 `timestamp without time zone` 列时以退出码 `2`
  阻断自动迁移，脚本不输出历史行值且不改写数据。

### 17.4 验收

- AC-OPT10-1：所有 API 时间契约测试均带时区偏移。
- AC-OPT10-2：三种浏览器时区显示相同北京时间。
- AC-OPT10-3：公告失效、考试截止等比较不受浏览器本地时区影响。
- AC-OPT10-4：历史数据迁移若无证据证明需要，则明确记录“不迁移”及抽样依据。

> 2026-09-14 implementation update (OPT-10): `backend/tests/test_time_contracts.py`
> now locks the aware/naive conversion contract to `Asia/Shanghai` and keeps
> protocol JWT timestamps in UTC. API, database connection, application logs
> and Vue formatters already use the same policy; browser/timezone and
> historical-data sampling remain environment验收项.

> 2026-09-15 runtime verification (OPT-10/G6): Docker backend reports
> `TZ=Asia/Shanghai`; `datetime.now()` and `now_beijing()` show the same
> Beijing wall clock while `datetime.now(timezone.utc)` is exactly eight hours
> behind. PostgreSQL reports `TimeZone=Asia/Shanghai`, ORM `timestamptz`
> values and sampled dashboard responses carry `+08:00`. This rules out a
> second +08 conversion in the current deployment. The residual risk is
> semantic: a historical or external naïve value that is actually UTC would be
> interpreted as Beijing by design, so it must be audited before any migration.
> The administrator health endpoint now exposes `database.timezone` and a
> `clock` pair (`now`/`utc_now`) for ongoing diagnosis; the values represent
> one instant and must never be added together. The idempotence regression is
> covered by `test_beijing_conversion_is_idempotent_for_a_beijing_server_clock`.

---

## 18. OPT-11：答题事实表与统计 SQL 化

### 18.1 目标数据模型

新增 `answer_facts`，一行表示一道题的一次已提交作答：

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | bigint PK | 事实 ID |
| `source_type` | varchar(16) | `exam` / `practice` |
| `source_id` | integer | Attempt 或 PracticeAttempt ID，不设级联删除 |
| `user_id_snapshot` | integer nullable | 作答时用户 ID |
| `username_snapshot` | varchar(50) nullable | 作答时用户名 |
| `exam_id_snapshot` | integer nullable | 作答时试卷 ID |
| `exam_name_snapshot` | varchar(100) nullable | 作答时试卷名 |
| `bank_id_snapshot` | integer nullable | 作答时题库 ID |
| `bank_name_snapshot` | varchar(100) nullable | 作答时题库名 |
| `question_id_snapshot` | integer | 作答时题目 ID |
| `question_type` | varchar(20) | 作答时题型 |
| `is_correct` | boolean | 服务端判定结果 |
| `awarded_score` | integer nullable | 实际得分；练习可为空或 0/1 另行固定 |
| `max_score` | integer nullable | 满分；练习可为空 |
| `answered_at` | timestamptz | 作答提交时间 |

约束与索引：

- 唯一约束：`(source_type, source_id, question_id_snapshot)`。
- 索引：`(bank_id_snapshot, answered_at)`。
- 索引：`(user_id_snapshot, answered_at)`。
- 索引：`(question_id_snapshot, is_correct)`。
- 索引：`(bank_id_snapshot, question_type, is_correct)`。
- 索引：`(source_type, source_id)`。

不在事实表重复保存题干、解析和完整用户答案；详情继续读取不可变历史快照，降低数据复制和泄露面。

### 18.2 迁移阶段

#### 阶段 1：Expand

- 新增表、约束和索引。
- 应用仍从旧 JSON 聚合读取。

#### 阶段 2：Dual write

- 新考试/练习提交在原记录、Wrong 和 answer_facts 同一事务写入。
- 唯一约束保证重试不重复。
- 写事实失败必须整体回滚，不允许统计与成绩分叉。

#### 阶段 3：Backfill

- 独立管理脚本按 Attempt/PracticeAttempt ID 每批 500～1000 条回填。
- 使用 upsert/冲突忽略保证可断点续跑。
- 输出扫描、成功、跳过、异常和耗时；异常记录只含 ID 和原因，不输出答案内容。
- Alembic 只建结构，不在应用启动迁移中执行无限时长历史回填。

#### 阶段 4：Verify and switch

- 按全局、用户、题库、题型、题目抽样对比旧聚合和新 SQL 结果。
- 差异为 0 后启用 `STATISTICS_FACT_READS=true`。
- 至少观察一个发布周期，保留快速切回旧读路径能力。

#### 阶段 5：Contract

- 本轮不删除旧快照或旧统计兼容代码。
- 后续只有在备份、对账和观察期完成后才能单独立项清理。

### 18.3 查询改造

- 整体正确率、题型正确率、活跃人数、题库使用、易错题和练习数量改为 SQL `COUNT/SUM/GROUP BY`。
- 排行榜总分等试卷级指标直接聚合 attempts；逐题正确率使用 answer_facts。
- 最近 20 条只查询限定行，不加载全历史。
- 返回结果排序和历史删除实体口径必须与现有 API 保持兼容。

### 18.4 验收

- AC-OPT11-1：新增提交的原始记录和事实行在同一事务中一致。
- AC-OPT11-2：回填脚本中断后可续跑，不产生重复事实。
- AC-OPT11-3：全量及分题库统计与旧算法逐项一致。
- AC-OPT11-4：删除用户、题目、试卷、题库后历史统计仍保留。
- AC-OPT11-5：代表性数据下统计接口不再加载全部 question_snapshot。
- AC-OPT11-6：冷统计 P95 < 3 秒、热统计 P95 < 1 秒，30 并发无 5xx。

---

## 19. OPT-12：模块、类型和 CI 治理

### 19.1 后端拆分目标

- `api/v1/analysis.py`：路由、统计查询、历史兼容、题库生成拆分。
- `api/v1/exams.py`：试卷 CRUD、组卷算法、会话、结算、排行榜、导出拆分。
- 路由只负责鉴权、参数、事务边界和响应；业务进入 service；复杂 SQL 进入 repository/query 模块。
- 为复杂度超标函数建立 Ruff 阈值，新代码不得继续提高复杂度。

### 19.2 前端拆分目标

- 建立 `services/exams.ts`、`services/statistics.ts`、`services/practice.ts` 等 typed service。
- 所有 HTTP 响应声明类型；异常使用 `unknown` 并显式缩小。
- `ExamDetail.vue` 拆为顶部状态、QuestionNavigator、QuestionRenderer、提交确认、结果回顾。
- 练习/背题/错题重练共享答案渲染和导航，不复制判定逻辑。

### 19.3 CI 门禁

- 后端：compileall、Ruff、pytest、迁移 upgrade 测试。
- 前端：type-check、lint、Vitest、build。
- 核心 E2E：登录、强制改密、开始考试、保存草稿、标记、交卷、统计查看。
- 依赖审计：high/critical 新增漏洞阻止合并；已有豁免必须有到期时间。
- 文档：`git diff --check`、内部 Markdown 链接检查。

### 19.4 验收

- AC-OPT12-1：业务页面不再直接散落无类型 `http.get/post`。
- AC-OPT12-2：核心业务函数有单元测试且路由层可独立测试权限和错误码。
- AC-OPT12-3：CI 从干净仓库可一次完成，失败能阻止合并。
- AC-OPT12-4：smoke/专项脚本默认使用隔离测试环境并自动清理。

---

## 20. OPT-13：上传限制与内存保护

### 20.1 范围

- Nginx `client_max_body_size`、FastAPI 接口校验和前端提示使用同一配置值。
- CSV/XLSX/DOCX/图片分别定义允许扩展名、MIME、单文件大小和解压后大小。
- 大文件使用流式落盘或分块处理，禁止无限制 `await file.read()` 整体读入内存。
- XLSX/DOCX 防止压缩炸弹和异常工作表/段落数量。
- 临时文件放入受控目录，成功或失败均清理。
- 上传错误返回结构化 413/422，不导致进程内存持续增长。

### 20.2 验收

- AC-OPT13-1：超过限制的请求在代理和后端均得到一致、可读的错误。
- AC-OPT13-2：并发上传接近限制的文件不会导致后端 OOM。
- AC-OPT13-3：伪造扩展名、异常 MIME、压缩炸弹和非法文件均被拒绝。

---

## 21. API 错误格式

新增/改造接口统一返回：

```json
{
  "detail": "面向用户的中文说明",
  "code": "STABLE_MACHINE_CODE",
  "context": {
    "field": "sections",
    "available": 10,
    "required": 12
  }
}
```

- `detail` 可展示给用户。
- `code` 供前端分支处理和测试断言。
- `context` 只能包含非敏感诊断数据。
- 兼容旧接口期间保留 `detail` 字段。

建议错误码：`PASSWORD_CHANGE_REQUIRED`、`TOKEN_REVOKED`、`NO_EXACT_TOTAL`、`COMPOSITION_IMBALANCED`、`INSUFFICIENT_QUESTIONS`、`PREVIEW_EXPIRED`、`SESSION_EXPIRED`、`DRAFT_CONFLICT`、`STATISTICS_BUSY`、`UPLOAD_TOO_LARGE`。

---

## 22. 发布、迁移与回滚

### 22.1 发布前

1. 完成数据库备份并验证备份非空。
2. 在生产数据副本执行迁移和回填计时。
3. 记录当前镜像 tag、Alembic revision、`.env` 配置和关键接口基线。
4. 在非高峰发布；考试进行中不得发布 OPT-05 会话迁移。

### 22.2 功能开关

高风险切换建议加入配置：

- `STATISTICS_FACT_READS=false`
- `EXAM_SERVER_DRAFTS=false`
- `EXAM_AUTO_FINALIZE=false`
- `AUTO_COMPOSE_PREVIEW_REQUIRED=false`

当前代码默认 `AUTO_COMPOSE_PREVIEW_REQUIRED=true`；仅在分阶段回滚时显式设置为 `false`，新部署应保持开启。

开关默认关闭，专项验收通过后逐项开启；配置变化须同步 `.env.example` 和 `docs/DEVELOPMENT.md`。

### 22.3 回滚

- 应用回滚必须兼容新增 nullable/default 列和 answer_facts 表。
- 统计切读异常时关闭 `STATISTICS_FACT_READS`，恢复旧聚合读取。
- 自动结算异常时先关闭扫描任务，保留 session 和草稿供人工核对。
- 不通过删除表、清空 pgdata 或覆盖生产数据库完成回滚。
- 数据恢复是最后手段，必须停止写入并由管理员确认。

### 22.4 上线观察

至少观察：接口 P95/P99、429/5xx、连接池等待、活动会话数、到期未结算数、草稿保存失败率、事实双写失败、缓存命中率和后端内存。

---

## 23. 验收总矩阵

| 目标 | 自动化 | 人工/环境验收 | 通过条件 |
|------|--------|---------------|----------|
| 多选正确性 | pytest + Vitest + API | 异常题目抽样 | 含逗号全选、乱序均正确 |
| 错题 streak | pytest + API | 错题页状态 | 连对 3 次掌握，答错复位 |
| 鉴权 | pytest + API | 重新登录流程 | 旧 token、删用户、强制改密不可绕过 |
| 统计稳定性 | pytest + 并发压测 | 内网机器观察 | 30 并发无 5xx，不阻塞交卷 |
| 自动组卷 | 属性测试 + API | 预览交互 | 100 分、库存合法、均衡、可重新随机 |
| 考试会话 | 并发/事务测试 | 休眠、断网、重启 | 唯一会话、唯一成绩、到期可结算 |
| 题目标记 | Vitest + Playwright | 三主题、键盘 | 可恢复、可筛选、不影响分数 |
| 大题量 | 组件/E2E/性能 | 1000/5000/10000 题 | 无重叠、虚拟化、可跳转 |
| 时间 | API 契约 + Playwright | 三浏览器时区、日志 | 同一时间点统一显示北京时间 |
| 事实迁移 | 迁移/回填/对账测试 | 生产副本演练 | 新旧统计一致、可断点续跑 |
| 依赖安全 | pnpm audit + pip-audit | 风险审核 | 可修复 high/critical 为 0 |

---

## 24. 每个子任务的交付清单

每个 OPT 子任务完成时必须同时提交：

- 改动文件清单。
- 对应需求文档“当前进度”和“变更记录”。
- 数据库迁移说明、升级耗时和回滚方式（涉及迁移时）。
- API 请求/响应和错误码变化（涉及 API 时）。
- 自动化测试、质量门禁命令及结果。
- AC 逐条映射，不得只写“测试通过”。
- 性能前后对比（性能任务）。
- 已知风险和未完成项。
- `.env.example`、`docs/DEVELOPMENT.md`、README 是否需要同步的判断结果。

L3 最低检查命令：

```powershell
cd backend
.venv\Scripts\python.exe -m compileall app
# 实现测试基础后追加 pytest / ruff / pip-audit

cd ..\frontend
pnpm run type-check
pnpm run build
# 实现测试基础后追加 Vitest / Playwright / pnpm audit

cd ..
docker compose config --quiet
git diff --check
```

### 2026-09-15 SQL 聚合施工补充

- facts 排行榜的考试分数卡改为 PostgreSQL `GROUP BY` 投影 `Attempt.user_id/user_id_snapshot/username_snapshot/score/timestamp`，白卷仍按 Attempt 计数；不再把历史 `answers` 或 `question_snapshot` JSON 载入 Python。
- 新增 pytest `conftest.py` 统一测试环境默认值，并增加同用户多次考试总分/平均分回归，单文件 pytest 可独立运行。
- 隔离库 `exam_system_r4_ci` 的 facts off/on PostgreSQL 并发验收均通过；业务库只读 facts 对账四个 scope `match=true`，时间审计 `status=ok`。
- 本批未切换生产开关；三浏览器 CI、生产副本混合写压测、兼容 warning 风险接受及发布签字仍按 Review3 门禁执行。

若 Docker 服务可用，还必须执行 Alembic、API 回归和对应专项压测。任何必需检查未执行时，任务状态只能写“待验收”，不得标记完成。

---

## 25. 建议文件落点

| 领域 | 建议新增/调整位置 |
|------|------------------|
| 判分 | `backend/app/services/answers.py`、练习/考试 schemas、`backend/tests/test_answers.py` |
| 鉴权 | `backend/app/core/security.py`、users model/schema/router、Alembic revision |
| 组卷 | `backend/app/services/exam_composition.py`、`backend/app/api/v1/exams.py`、前端 exams service |
| 会话 | `backend/app/services/exam_sessions.py`、exam_session model、Alembic revision |
| 统计 | `backend/app/services/statistics/`、`backend/app/queries/statistics.py`、answer_fact model |
| 前端导航 | `frontend/src/components/QuestionNavigator.vue` |
| 前端考试 | `frontend/src/pages/ExamDetail.vue` 及拆分出的 exam components/composables |
| 时间测试 | `backend/tests/test_time_contracts.py`、`frontend/e2e/timezone.spec.ts` |
| 压测 | `tests/performance/` |

具体文件名允许在施工时按仓库实际结构调整，但职责边界和验收要求不得省略。

---

## 26. 完成定义

本专项只有同时满足以下条件才能整体标记完成：

1. R-01～R-14 均已修复、验证或形成有期限的风险接受记录。
2. 所有 AC-OPT 自动化项通过，浏览器和真实内网压测项有结果记录。
3. 新旧统计完成全量对账，生产读取已切换到 SQL 聚合。
4. 强制改密、token 撤销、唯一活动会话和服务端到期结算已上线。
5. 1000/5000/10000 题验收通过。
6. API、日志和三种浏览器时区核验通过。
7. 相关文档与代码同提交更新，FutureImprovements 中对应问题已归档。
8. 工作树无意外生成的生产数据、密钥、备份或测试产物。

---

> 2026-09-13 implementation update (OPT-08): added shared `QuestionNavigator.vue` for exam, practice, browse and wrong-question retry pages. The component keeps fixed-height cells, hides type badges for four-digit numbers, supports direct question-number jump, unanswered/marked filters, keyboard activation and automatic scrolling. Lists over 300 items render only an overscanned virtual window; item state is passed as typed data instead of scanning result details in the template. Mobile layouts release the fixed sidebar so the question body remains within the viewport. AC-OPT08-3/4 are covered by typed component/page integration and build; AC-OPT08-1/2/5 require 1000/5000/10000 browser checks. Frontend Docker `vue-tsc -b`/Vite build passed.

> 2026-09-14 implementation update (OPT-13): administrator uploads now use
> bounded chunk reads and shared limits (`UPLOAD_MAX_BYTES`, archive
> uncompressed/member limits and `UPLOAD_MAX_ROWS`). XLSX/DOCX ZIP metadata is
> checked before parser expansion; CSV/XLSX/TXT row counts are bounded; all
> violations return structured 413/422 responses. Nginx and the Vue picker
> enforce the same 10 MiB request boundary, and the backend middleware rejects
> known oversized Content-Length requests before multipart parsing. Unit coverage was added for chunk
> reads, ZIP-bomb/member guards and row limits. Runtime upload/browser stress
> remains pending until Docker Desktop is responsive.

---

## 27. 2026-09-13 代码审查后的修复施工单

本节覆盖 021～023 迁移及 OPT-01～OPT-09 实现后的复审结果。以下状态优先于本文前部历史施工记录；只有对应验收全部通过后，才能再次标记“代码施工完成”。

### 27.1 发布判定

- 当前结论：**暂不发布；本节记录的核心场景验收有效，但完整发布判定由第 28 节覆盖**。
- 已验证基线：F1/F2/F6 的 AC-FIX-1～10、23～27 已完成既定并发、重启、双标签页和大题量浏览器场景；F3/F4 的 AC-FIX-11～19 也已完成原范围验证。
- 第二轮复验重新打开：会话交卷 revision 强制性、到期 worker 多会话/多实例事务、全部统计入口 SQL 化、练习会话活动数并发准入，以及迁移预检。
- 仍需门禁：F5 的 AC-FIX-22（当前 58 条旧客户端逗号选项 warning 管理员复核）、OPT-04 的 pip-audit/CI、OPT-10 三浏览器时间与历史数据抽样、OPT-12 完整测试工具链，以及生产副本的统计/上传并发容量基线。
- 已验证基础：Docker PostgreSQL Alembic 当前为 `027 (head)`，`answer_facts` 全量回填后新旧聚合一致；Python `compileall` 与 56 项 unittest、脚本 `py_compile`、前后端 Docker build、API smoke、`git diff --check` 均通过；运行库会话 635/636 到期均各生成唯一 Attempt 且 reason=`timeout`，重复 sweep 返回 0；会话 646 的 20 路手动提交与 expiry worker 混合竞争全部返回 200，且仅一条 Attempt/每题一次 Wrong 更新。
- 测试限制：生产镜像仍不包含测试文件，pytest/Vitest/Playwright/Ruff 尚未接入；统计压力和上传边界已在本地 Docker 验收，生产副本的连接池等待、跨浏览器时区和并发上传内存峰值仍需独立环境复测。

### 27.2 修复批次与范围

| 批次 | 优先级 | 修复范围 | 主要文件 | 完成条件 |
|------|--------|----------|----------|----------|
| F1 | P0/P1 | 抽取 `finalize_exam_session()`；手动与到期任务共用同一事务；写入唯一 Attempt、Wrong、session 状态和缓存失效；统一保存 `submitted_answers` | `backend/app/services/exam_sessions.py`、`backend/app/api/v1/exams.py`、`backend/alembic/versions/024_unique_attempt_per_session.py`、事务单元测试 | AC-FIX-1～5 已通过（20 路并发、到期 worker、重启恢复、唯一 Attempt/答案快照） |
| F2 | P1 | 为草稿增加服务端 revision/乐观锁；前端提交版本并处理冲突；切题、隐藏和交卷前立即同步；取消标记可正确恢复 | exam session schema/model/API、`frontend/src/pages/ExamDetail.vue` | AC-FIX-6～10 已通过（双标签页 409、两种冲突处理、离线取消恢复和可见同步状态） |
| F3 | P1 | 所有公开统计兼容接口进入相同 cache/single-flight/semaphore；补齐受影响写路径失效；压测同时观察交卷延迟 | `rankings.py`、`statistics_cache.py`、统计写路径、压测脚本 | AC-FIX-11～14 全通过 |
| F4 | P2 | 练习候选查询下推和分阶段取 ID；服务端固定派生 session/question 幂等键；PracticeAttempt、Wrong、session.answers 同事务 | `practice_sessions.py`、practice schema/model、并发测试 | AC-FIX-15～19 全通过 |
| F5 | P2 | 创建、编辑、导入统一校验选择题答案格式、非空、唯一性及对 options 的归属 | `questions.py`、`answers.py`、审计脚本和测试 | 代码已施工；AC-FIX-20～22 需导入预览/最终导入和管理员审计确认 |
| F6 | P2/P3 | 修复虚拟模式题型分组和滚动位置；阻止负页预取；修复强制改密门禁遗漏及乱码；删除自动组卷不可达旧代码并更新注释 | `QuestionNavigator.vue`、练习页、`about.py`、`http.ts`、`exams.py` | AC-FIX-23～27 已通过 1000/5000/10000 题、键盘、移动端及门禁回归 |

### 27.3 功能验收标准

- **AC-FIX-1**：浏览器关闭或休眠越过截止时间后，后台根据最后成功草稿创建且只创建一条 Attempt。
- **AC-FIX-2**：后台结算完成后 session 为 `submitted`、reason 为 `timeout`；`expired` 仅用于不能安全结算的历史或明确作废会话。
- **AC-FIX-3**：手动提交与后台任务并发 20 次，最终只有一条 Attempt，Wrong 只更新一次。
- **AC-FIX-4**：服务重启后能够继续结算遗留到期 active 会话。
- **AC-FIX-5**：Attempt.answers、question_snapshot.user_answer、响应明细和分数均来自同一个 finalized answers 对象。
- **AC-FIX-6**：每次草稿写入携带预期 revision；旧 revision 返回结构化 409，不覆盖新草稿。
- **AC-FIX-7**：两个标签页乱序保存时，服务端最终状态符合明确的冲突契约，不静默回退。
- **AC-FIX-8**：答案或标记改变后切题、页面隐藏、手动交卷前会立即尝试同步最新草稿。
- **AC-FIX-9**：离线取消标记后恢复网络并刷新，题目保持未标记，不被旧服务端状态重新加入。
- **AC-FIX-10**：草稿同步失败时页面持续显示可见状态，成功同步后自动消失。
- **AC-FIX-11**：`/pk/rankings` 与 `/pk/rankings/summary` 相同参数的 30 并发请求都只触发一次实际聚合。
- **AC-FIX-12**：不同统计 key 超过并发上限时返回约定的 429/Retry-After，不产生 5xx 或耗尽连接池。
- **AC-FIX-13**：统计压力期间练习保存和考试交卷 P95 小于 500ms；压测脚本超过阈值必须以非零退出码失败。
- **AC-FIX-14**：考试、练习、错题状态、知识补充审批及影响统计展示的管理写入，在约定 TTL 内反映到统计结果。
- **AC-FIX-15**：创建 50 题会话时，不把整个题库的 options/answer 加载进 Python；提交查询计划和大库性能对比。
- **AC-FIX-16**：随机与筛选模式都保持固定题目顺序，库存不足或候选为空返回明确错误。
- **AC-FIX-17**：同一 session/question 的幂等键完全由服务端生成，客户端不能替换。
- **AC-FIX-18**：同题并发提交只产生一条 PracticeAttempt、一次 Wrong 更新和一个 session answer 状态。
- **AC-FIX-19**：事务任一步骤失败时三类数据全部回滚，不留下部分成功记录。
- **AC-FIX-20**：单选正确答案必须恰好属于 options；多选答案必须是非空、无重复且全部属于 options。
- **AC-FIX-21**：手动创建、编辑、导入预览和最终导入共享同一验证函数和错误语义。
- **AC-FIX-22**：存量异常题由只读审计脚本列出，不自动改写；管理员修复后脚本结果归零。
- **AC-FIX-23**：1000/5000/10000 题虚拟导航保持题型分组、正确题号、跳转和当前题滚入，DOM 数量保持窗口级。
- **AC-FIX-24**：第一页不发送负 offset 请求；最后一页不发送超过总页数的无效预取。
- **AC-FIX-25**：强制改密用户除登录、刷新、`/users/me`、修改密码外不能访问 `/about` 等业务接口。
- **AC-FIX-26**：强制改密提示显示正常中文，前端不存在本轮引入的乱码。
- **AC-FIX-27**：自动组卷移除不可达旧实现，函数说明与当前“均衡候选随机”行为一致，既有组卷测试保持通过。

### 27.4 施工约束与门禁

1. 按 F1→F6 分任务施工；F1、F2 不得合并成无法单独回滚的大提交。
2. F1/F2 必须先补失败测试再修改实现；不得使用缩短考试时长的浏览器偶然行为代替服务端时间注入测试。
3. 涉及唯一 Attempt 或草稿 revision 的数据库变更必须新增 Alembic 迁移，并验证 `upgrade head`、重复执行保护和 downgrade。
4. API 异常统一返回 `{detail, code, context}` 约定格式；前端不得依赖英文错误文本判断业务分支。
5. 性能验收使用隔离数据集，不运行会写开发/生产数据库的 smoke 脚本。
6. 每批执行 AGENTS.md L3 门禁，并将命令、结果、AC 映射和风险同步回本节及主需求文档。
7. 未完成 AC 的任务只能标记“待验收”；不得用构建通过替代功能、并发或浏览器验收。

### 27.5 2026-09-14 专项验收记录（F1/F2/F6）

| 验收项 | 实际操作 | 结果 | AC 映射 |
|------|----------|------|---------|
| 双标签页草稿冲突 | Edge CDP 两个页面同时打开试卷 490；Tab1 保存标记使 revision=1，Tab2 用旧 revision 保存 | 返回结构化 `409 DRAFT_CONFLICT`，页面显示冲突提示；分别点击“使用服务端草稿”和“保留本地并重试”均完成，最终 revision=3 且服务端标记为显式空集合 | AC-FIX-6、7、10 |
| 到期自动结算与幂等 | 会话 635 写入过期时间，等待 30 秒 worker；随后再次执行 sweep | session=`submitted`、`submission_reason=timeout`，Attempt=1；第二次 sweep 返回 0，Attempt 仍为 1 | AC-FIX-1、2 |
| 重启恢复 | 新建会话 636 后直接写入过期时间，重启 backend；启动 worker 扫描 | 重启后 session=`submitted/timeout`，Attempt=1；重启后手动 sweep 返回 0 | AC-FIX-4 |
| 并发手动/后台交卷 | 会话 646 先保存答案并设置过期，同时发起 20 路 `POST /exams/490/submit` 与 expiry worker | 20×200；仅生成 1 条 `submitted/timeout` Attempt、每道错题 Wrong 仅新增一次，Attempt.answers 与 question_snapshot.user_answer 一致 | AC-FIX-3、5 |
| 大题量导航 | 已有 1000/5000/10000 题 Edge canary | 四类题型标题保留，虚拟窗口仅 124～129 个题格；题号跳转、ArrowRight、375px 无横向溢出 | AC-FIX-23、24 |

本次验收使用的临时数据：exam=490、session=635/636/646（另有 session=637 的纯手动并发回放）、question bank=553。数据保留用于后续回归，清理时只能按 ID 定向删除，禁止 `down -v` 或删除 PostgreSQL 卷。

---

## 28. 2026-09-14 第二轮复验后的后续施工计划

本节是当前有效的后续施工入口，优先级高于第 27 节的“待归档”表述。现有成果不回退：统一判分、事实表、缓存、虚拟导航、题目标记、北京时间工具和自动组卷均作为施工基线保留；只补齐第二轮复验暴露的边界契约。

### 28.1 发布判定与范围

- **发布结论**：暂缓生产发布；完成 G1、G2、G3 后才允许进入发布候选，G4～G6 全部验收后方可正式发布。
- **本轮确认通过**：后端 `compileall`、56 项 unittest、前后端 Docker build、Compose 配置、Alembic `027 (head)`、三个关键唯一索引、Attempt session 重复数为 0；AnswerFact 与旧统计在 573 道题上全指标一致。
- **本轮数据结果**：题目完整性阻断问题为 0，旧客户端逗号选项 warning 为 58；不得继续引用 47 条或 57 条作为当前结果。
- **本轮未执行**：会写业务数据的 API smoke、生产副本容量压测、三浏览器时间验证；pytest、Ruff、Vitest、Playwright 尚未形成可执行门禁。

### 28.2 修复批次

| 批次 | 优先级 | 目标 | 主要文件 | 发布关系 |
|------|--------|------|----------|----------|
| G1 交卷版本强约束 | P1 | 会话交卷必须携带当前 revision，任何旧标签页或旧客户端都不能绕过冲突检测 | `backend/app/schemas/attempt.py`、`backend/app/api/v1/exams.py`、`frontend/src/pages/ExamDetail.vue`、API/并发测试 | 发布阻断 |
| G2 到期 worker 事务重构 | P1 | 按单条或有界小批领取到期会话，每条在持有行锁的独立事务中结算，单条失败不阻断后续会话 | `backend/app/services/exam_sessions.py`、worker 配置、PostgreSQL 集成测试 | 发布阻断 |
| G3 全统计入口 SQL 化 | P1 | 排行榜、管理员看板、个人看板不再全量加载 Attempt/PracticeAttempt JSON；缓存仅作为加速层 | `rankings.py`、`analysis.py`、`users.py`、`statistics_facts.py`、统计查询模块 | 发布阻断 |
| G4 练习会话并发准入 | P2 | 并发创建时严格执行单用户活动会话上限，并减少单题作答时无关题库全量查询 | `practice_sessions.py`、`analysis.py`、迁移/事务测试 | 发布前完成 |
| G5 数据与迁移门禁 | P2 | 处理/接受 58 条兼容 warning；024 唯一索引升级前给出重复数据预检和可操作错误 | 审计脚本、Alembic 迁移/部署脚本、运维文档 | 发布前完成 |
| G6 工具链与环境验收 | P2 | 补齐测试工具、生产副本容量、跨浏览器时区和上传并发内存门禁 | `pyproject.toml`、前端测试配置、CI、性能/E2E 脚本 | 最终发布门禁 |

### 28.3 G1：交卷 revision 强约束

实施要求：

1. `AttemptSubmit.expected_revision` 对所有带 `session_id` 的交卷请求必填且必须非负；推荐直接改为必填字段，避免 schema 与业务层出现两套契约。
2. 交卷必须在锁定 `ExamSession` 后比较 revision；缺失 revision 返回 422，旧 revision 返回结构化 `409 DRAFT_CONFLICT`，不得合并或写入答案。
3. 如果必须保留旧客户端，只能提供显式、可配置、默认关闭且有下线日期的兼容入口；不得继续在主交卷接口静默跳过校验。
4. 前端交卷前最多重试草稿同步三次；冲突必须由用户选择服务器版本或本地重试，网络失败可携当前 revision 提交，但不能省略 revision。

验收标准：

- **AC-REV2-1**：不传 `expected_revision` 的会话交卷返回 422，数据库中 Attempt、Wrong、session 均不变。
- **AC-REV2-2**：旧 revision 交卷返回 `409 DRAFT_CONFLICT`，服务端草稿及标记不被覆盖。
- **AC-REV2-3**：当前 revision 交卷只生成一条 Attempt，最终答案、明细与分数来自同一对象。
- **AC-REV2-4**：两个标签页分别保存 revision N/N+1 后，旧标签页不能通过省略字段完成交卷。

回滚：仅在紧急情况下通过独立兼容开关恢复旧客户端，开关不得改变新客户端默认强校验，并必须记录启用时间、调用方和下线期限。

### 28.4 G2：到期 worker 有界领取与故障隔离

实施要求：

1. 不再使用“一次 `.all()` 锁定全部、循环内逐条 commit”的模式。每次事务通过 `FOR UPDATE SKIP LOCKED` 领取一条或配置上限的小批次。
2. 若采用小批次，每条必须使用独立事务/savepoint，且提交后下一条要重新查询并重新获得行锁。
3. `ExamSessionFinalizationError` 仍将不安全历史会话标记为 `expired`；数据库瞬时错误记录 session ID 后留待下轮重试，不得阻断本轮其他可处理会话。
4. 增加每轮领取数、成功数、过期数、失败数、最长等待和积压量日志/指标，不记录答案内容。

验收标准：

- **AC-REV2-5**：准备不少于 20 条同时到期会话，两个 worker 并发扫描，每个 session 恰有一个 Attempt。
- **AC-REV2-6**：第 2 条会话注入可重试数据库异常后，第 3 条及后续会话仍能在本轮或紧接的下一轮完成。
- **AC-REV2-7**：任意时间最多锁定配置批次大小的 session，事务提交后不继续处理未重新加锁的 ORM 对象。
- **AC-REV2-8**：手动交卷与 worker 竞争仍保持 Attempt 唯一、Wrong 一次更新、AnswerFact 一次写入。

回滚：保留统一 `finalize_exam_session()`；worker 调度可暂时停用，但不得恢复“仅标记 expired 不结算”的旧逻辑。停用期间由只读积压查询和人工定向结算预案保障。

### 28.5 G3：统计查询完成事实表迁移

实施要求：

1. 为排行榜、管理员看板和个人看板建立独立 SQL 聚合查询，禁止在请求路径全量 `.all()` 后解析 `question_snapshot/answers`。
2. 排名分数、首次时间、题库维度、删除用户/题库的快照展示必须与旧实现逐字段对账；最近 20 次记录可以使用有界索引查询。
3. `statistics_cache` 继续保留 TTL、single-flight、并发上限和 429，但不得把缓存命中作为底层查询性能达标的依据。
4. 多实例环境需明确缓存策略：至少验证每实例一次冷启动聚合时连接池仍有业务余量；如引入共享缓存，必须定义失效与降级行为。

验收标准：

- **AC-REV2-9**：三类入口的请求 SQL/查询计划中不存在历史 Attempt/PracticeAttempt 全量装载。
- **AC-REV2-10**：全量、每题库、每用户的新旧响应逐字段一致；删除用户、题目、题库后的历史展示一致。
- **AC-REV2-11**：生产数据副本冷缓存 P95 达到约定基线，30 个同 key 和不同 key 混合请求无 5xx，交卷与练习保存 P95 < 500ms。
- **AC-REV2-12**：关闭 `STATISTICS_FACT_READS` 可回退旧读路径，回退不停止考试/练习写入。

### 28.6 G4：练习会话并发与查询收敛

实施要求：

1. 对同一用户的“过期清理、活动数检查、新建 session”建立串行化边界，可锁用户行或使用 PostgreSQL advisory lock。
2. 20 路并发创建后活动会话数不得超过 `PRACTICE_SESSION_MAX_ACTIVE`；超限请求返回稳定 409，不产生孤立 session。
3. 单题作答构造快照时只查询实际涉及的题库名称，不得加载全部 QuestionBank。
4. 保留 session/question 服务端幂等键及 PracticeAttempt/Wrong/session.answers 单事务语义。

验收标准：

- **AC-REV2-13**：20 路同用户并发创建，成功数不超过上限，其余均为约定 409。
- **AC-REV2-14**：不同用户并发创建互不阻塞；同题并发作答仍只产生一次事实和 Wrong 更新。
- **AC-REV2-15**：单题作答 SQL 不包含 QuestionBank 全表扫描。

### 28.7 G5：数据与迁移发布门禁

实施要求：

1. 管理员逐条复核 58 条“选项文本含逗号”记录，选择：确认全部客户端已结构化传输并形成风险接受，或人工修订题目。脚本不得自动改写答案。
2. 修复完成后重新运行审计；未归零时必须在发布记录中列出题号、适用客户端版本和接受人。
3. 024 唯一索引前增加只读重复预检。发现重复必须停止迁移并输出 session_id/数量，不允许迁移脚本擅自删除 Attempt。
4. 在空数据库和含模拟重复数据的隔离数据库分别验证升级；应用启动自动迁移失败时应有明确恢复步骤。

验收标准：

- **AC-REV2-16**：题目审计阻断问题为 0，warning 为 0 或具名风险接受记录完整。
- **AC-REV2-17**：正常数据库从 023 升级到 head；含重复 session 的数据库在创建索引前可诊断地停止且不丢数据。

### 28.8 G6：最终质量门禁

1. 后端接入 Ruff 和 pytest（或明确保留 unittest 但由 pytest 统一收集），数据库集成测试使用隔离 PostgreSQL。
2. 前端接入 Vitest 和 Playwright，覆盖草稿冲突、题目标记、1000/5000/10000 导航、倒计时归零和北京时间。
3. CI 必须执行迁移、后端检查、前端 type-check/build/test、依赖审计、Compose 和 `git diff --check`。
4. 在生产数据副本执行统计冷/热缓存、几十人同时开始/交卷、worker 积压、并发上传内存测试。

时间专项的可重复检查命令为 `python ../scripts/audit_time_contract.py`；该脚本已纳入 CI
维护脚本编译门禁，但真实三浏览器时区矩阵和生产副本执行仍需独立环境。

- **AC-REV2-18**：全部自动化和生产副本门禁通过，三浏览器时间显示同一北京时间，持续压测无 5xx、无连接池耗尽、无未结算积压。

### 28.9 施工顺序与交付

1. G1 与 G2 分别提交、分别回滚，不合并为一个大改动。
2. G3 在事实表继续双写且对账通过的前提下施工；先影子对账，再切单入口，最后切全部入口。
3. G4 可与 G3 并行开发，但必须在独立 PostgreSQL 数据库完成并发验收。
4. G5 在任何生产发布前执行；G6 是最终发布门禁。
5. 每批提交必须包含改动文件、检查结果、AC 映射、迁移/回滚说明和相关文档更新；未完成专项验收只能标记“代码施工完成，待验收”。

推荐门禁命令：

```powershell
cd backend
.venv\Scripts\python.exe -m compileall app
.venv\Scripts\python.exe -m unittest discover -s tests -v
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check app tests

cd ..\frontend
pnpm run type-check
pnpm run test
pnpm run build

cd ..
docker compose config --quiet
git diff --check
```

最终发布报告必须附：迁移版本、事实对账结果、题目审计结果、统计 P95/P99、业务 P95、worker 积压/失败数、浏览器矩阵、依赖审计和回滚演练结果。

### 28.10 2026-09-15 时区专项施工与验收记录

- **改动文件**：`backend/app/api/v1/about.py`、`backend/tests/test_time_contracts.py`、`frontend/src/pages/admin/AdminHealth.vue`、本节及相关开发/问题文档。
- **运行证据**：backend 容器 `TZ=Asia/Shanghai`；`datetime.now()`=`08:24`（无时区本地墙上时间），`datetime.now(timezone.utc)`=`00:24+00:00`，`now_beijing()`=`08:24+08:00`；PostgreSQL `SHOW TimeZone`=`Asia/Shanghai`；ORM 与真实看板 API 时间字段均带 `+08:00`。
- `docker compose logs --timestamps` 的外层前缀为 UTC（`...00:58:37Z`），应用日志正文为北京时间（`2026-09-15 08:58:37`）；这是容器日志驱动元数据与应用格式的差异，不是业务时间重复计算。
- **实现调整**：`GET /api/v1/about/health` 增加 `database.timezone` 及 `clock.timezone/now/utc_now` 诊断字段，管理员健康页显示数据库和应用时区；新增北京时间转换幂等测试，防止服务器本地时区已为北京时间时再次偏移。
- **结论**：当前链路不存在双重加 8 小时；带时区值通过 `astimezone` 仅改变表示，不改变瞬时点。无时区历史值仍需按来源抽样，未经证据不得批量平移。时间列审计只输出列元数据、非空计数和当前运行时对照时钟，不输出历史行值。
- 本次 smoke 追加测试数据后，题目完整性只读审计为阻断问题 0、兼容 warning 67；该数量随测试数据变化，不替代 G5 管理员逐条复核。
- **检查**：后端 `compileall`、58 项 unittest、全部脚本 `py_compile`、Docker backend/frontend build、加入时钟断言的 API smoke、健康接口抽样、Compose 配置和 `git diff --check` 均通过；三浏览器时区矩阵及生产副本容量仍属于 G6 未完成门禁。
- **验收映射**：AC-OPT10-1（API/单元时间契约）已补强；AC-OPT10-2（三浏览器）与 AC-OPT10-4（历史数据抽样）仍待环境验收；G6/AC-REV2-18 不得据此标记完成。

## 29. 2026-09-15 第三轮复审结论与后续入口

- **发布结论**：继续暂缓。当前运行环境 facts 读写均已开启，但排行榜事实路径会漏算白卷考试，`total_score`、`avg_score` 已在当前 PostgreSQL 上复现新旧响应不一致。
- **运行基线**：678 条 Attempt 中有 149 条白卷没有 AnswerFact；管理员看板以及当前 262 个用户个人看板对账一致；题目审计为 0 个阻断问题、67 条 warning；时间审计通过。
- **验收缺口**：CI 关闭 facts 开关，现有对账脚本未覆盖排行榜/管理员/个人看板；双 worker、练习20路准入、重复迁移、三浏览器和生产副本容量仍未完成。
- **后续文档**：完整施工任务、AC、回滚方案、检查命令和发布判定统一见 `docs/requirements/Review3ConstructionPlan.md`。后续不得再仅以 G1～G6 的“代码已施工”作为发布依据。
- **立即止血**：排行榜修复前保持 `STATISTICS_FACT_WRITES=true`、设置 `STATISTICS_FACT_READS=false`；该运行配置变更需由部署任务单独执行和验收，本次文档任务不修改环境。

### 28.11 2026-09-15 质量门禁与迁移演练补强

- Ruff 规则已在 `backend/pyproject.toml` 固定为 `F`，并清理 7 个真实未使用符号；本机 `compileall`、63 项 unittest（3 跳过）、pytest（60 passed/3 skipped）和 Ruff 均通过，facts off/on 两组均通过。
- 前端 Playwright `webServer` 使用 `pnpm exec vite` 显式端口；Docker/CI/`package.json` 固定 pnpm 10.15.1。Docker 前端镜像安装、类型检查和生产构建通过；三浏览器 CI 仍需 Ubuntu runner 的浏览器依赖才能形成最终证据。
- CI 后端现有 facts off/on 矩阵；read-enabled lane 迁移后执行回填和 `verify_answer_facts.py`。repository whitespace 检查比较 PR base/push before 到 HEAD。
- 隔离 PostgreSQL `exam_system_r4_migration` 完成 024 失败演练：重复 `session_id=1` 使 023→024 以退出码 1 停止并输出有限诊断，2 条 Attempt/165 分数保持不变；人工保留一条未绑定历史后重跑到 `030`，唯一索引创建成功且成绩零损失。

本批将 G5/AC-REV2-17 的迁移证据补齐；G6/AC-REV2-18 仍待 GitHub 三浏览器实际运行、生产副本混合压测、67 条 warning 的管理员逐条风险接受及发布签字。

最后更新：2026-09-15
### 2026-09-15 第六批施工：Playwright 冷启动稳定性

- Vite 开发服务器首次依赖优化在挂载工作区中约耗时 106 秒，导致三浏览器导航在默认 30 秒超时；Playwright 现改为 `pnpm run build && pnpm exec vite preview --host 127.0.0.1 --port 4074`，并设置显式导航/用例超时。
- 首个重定向用例等待 `commit`，北京时间格式用例等待 `DOMContentLoaded`；`frontend/test-results/` 已加入 `.gitignore`。
- 该修复需在 GitHub Ubuntu 三浏览器矩阵复跑后才能关闭 G6/AC-REV3-21；生产 facts reads、生产副本混合容量、warning 风险接受和发布签字继续保持阻断。
- `scripts/stress-statistics.py` 已补充 P99 输出，后续生产副本记录须同时归档 P95/P99、5xx、连接池等待、worker 积压和 RSS。
- 当前 Docker 只读统计基线：30 并发 `200×30`、P95/P99 `0.5951/0.5988s`；100 并发 `200×100`、P95/P99 `1.2821/1.2864s`；容器资源快照 `174.8MiB`。生产副本混合写入压测尚未执行。
- `tsconfig.node.json` 现纳入 Playwright 配置，前端类型门禁覆盖测试基础设施代码。
