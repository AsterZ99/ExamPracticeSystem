# 后续优化需求池

本文档记录局域网考试练习系统的后续优化方向，供后续 AI 或人工开发按单任务拆分实现。

---

## 2026-09-15 第四轮复审状态

- G1 已施工：交卷 schema 强制 `expected_revision`，缺失/负值 422，过期 revision 结构化 409；API smoke 已覆盖无写入探针。
- G2 已施工但验收不完整：到期 worker 逐条 `SKIP LOCKED`、独立事务和失败隔离已落地；现有 PostgreSQL 测试没有注入可重试数据库异常、下一轮恢复或手动交卷竞争，且双 worker 场景关闭了 facts 写入。
- G3 已施工但第四轮验收失败：全局 facts 对账通过，但 `bank_id=553` 的总分、平均分和 activity 不一致；旧路径漏计题库白卷，facts activity 又存在历史覆盖/归属缺口，转 Q22～Q25 和 `Review4ConstructionPlan.md` S0～S3 处理。
- G4 已施工但仍有边界：20 路同用户/不同用户 PostgreSQL 测试已存在，advisory lock 仍使用裸 `user_id`，同题 AnswerFact/Wrong 幂等未纳入该测试。
- G5 已取得人工隔离库演练证据，但 CI 没有真实执行 PostgreSQL 023→024 重复迁移；SQLite fake operations 不能作为持续发布门禁。

当前运行实例保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`。分题库正确性、非空全题库 CI、真实并发/迁移、三浏览器业务回归和生产容量均未关闭，故整体发布状态保持阻断。

### 代码已施工（不得等同于发布验收完成）

- Q17 / G1：交卷 revision 强制校验与无写入 422 契约已落地。
- Q18 / G2：到期 worker 逐条锁定、独立事务和失败隔离已落地。
- Q19 / G3：三类统计看板已接入 answer_facts SQL 聚合并保留回滚开关，但第三轮复审发现排行榜语义回归，重新打开。
- Q20 / G4：练习会话用户级并发准入锁和题库查询收敛已落地。
- Q21 / G5：迁移 024 重复 session_id 只读预检已落地。

## 状态

> Update 2026-09-12: OPT-02 authentication/JWT hardening is complete (migration 021, token version revocation, password-ready gate, regression coverage). Q7 is archived in `ExamPracticeSystem.md`; remaining entries below are not yet implemented.

> Update 2026-09-14 (OPT-03/F3): the bounded cache/single-flight/semaphore now
> covers the legacy and summary ranking endpoints, and write-path invalidation
> plus the business-latency stress probe are deployed. A live Docker mixed
> probe (30 ranking requests + 5 practice saves) returned all 2xx with
> statistics P95 0.2399s and business P95 0.2821s; a repeated-submit probe
> likewise returned all 2xx with submit P95 0.2736s. AC-FIX-11～14 are
> accepted and Q4 is archived; OPT-11 remains the follow-up SQL aggregation
> project.

> Update 2026-09-14 (OPT-11/OPT-13): Docker PostgreSQL is at Alembic `027`;
> `answer_facts` backfill and legacy parity both pass, and the local canary has
> facts dual-write/read enabled. Direct backend and Nginx upload boundary
> probes pass (413/422 contract, ZIP/row guards). Q15 and Q16 are archived;
> production rollout still requires a copy-database rehearsal and browser
> acceptance for the remaining F1/F2/F6 items.

> Update 2026-09-14 (OPT-09/F4): the isolated 10,000-question query plan and
> a live 20-way same-question probe passed; one PracticeAttempt/Wrong update
> and one session answer were observed. AC-FIX-15～19 are accepted and F4 is
> ready for archival.

> Update 2026-09-14 (OPT-01/F5): choice-question writes and the read-only
> integrity audit now share strict option/answer validation. The latest audit
> reports zero blocking answer-integrity issues and 58 legacy-client comma
> option warnings; no stored rows were rewritten automatically.

> Update 2026-09-14 (F1/F2/F6 browser canary): Edge headless checks covered
> mark/unmark, server draft persistence, offline cancellation plus refresh, and
> 1000/5000/10000-question virtual navigation. Four type groups remained
> visible while only 124-129 navigator cells were mounted; direct jump,
> keyboard navigation, and 375px mobile width passed without horizontal
> overflow. At that point the release gate still required a separately recorded
> two-tab stale-revision conflict replay and timeout/restart evidence; those
> checks are now recorded in the F1/F2专项复验 update below.

> Update 2026-09-14 (F1/F2专项复验): two Edge tabs reproduced a stale draft
> revision and received the structured `409 DRAFT_CONFLICT`; both server-win
> and local-retry actions were exercised. Sessions 635/636 were finalized as
> `submitted/timeout` by the expiry worker (session 636 after backend restart),
> with one Attempt each and idempotent repeat sweeps. A mixed race on session
> 646 (20 manual submits plus the expiry worker) returned 20×200 and created
> one timeout Attempt plus one Wrong update per answered question. AC-FIX-1～10
> are now accepted; Q6 and the F1/F2 release
> gate can move to archival after the remaining data/CI gates are closed.

> Update 2026-09-14 (quality gate): expiry-worker tests are independent of the
> facts canary, and `scripts/gen_xlsx.py`, `scripts/smoke-api.py`,
> `scripts/test_explanation_comments.py`, and `scripts/test_supplement.py`
> now pass Python compilation. Runtime migration is `027 (head)`.

截至 2026-09-14，原 F1/F2/F3/F4/F6 专项场景已通过，但第二轮代码复验发现主交卷接口仍可省略 revision、到期 worker 批量锁在逐条提交后失效、排行榜/管理员及个人看板仍全量解析历史 JSON、练习会话活动数限制可被并发创建绕过。上述问题以 Q17～Q21 和施工计划 G1～G6 重新打开，生产发布暂缓。F5 当前为 0 个阻断问题、58 条旧客户端逗号选项 warning。

第四轮后的当前施工范围、顺序、数据/API 设计、迁移回滚和验收矩阵见 [`Review4ConstructionPlan.md`](./Review4ConstructionPlan.md)；`Review3ConstructionPlan.md` 与 `OptimizationConstructionPlan.md` 保留为历史施工记录。以下问题编号用于跟踪，完成后按 AGENTS.md 归档到主需求文档变更记录。

有新需求时按以下格式追加：

```markdown
### 任务标题
**目标**：一句话说明。

**建议等级**：L1 | L2 | L3

**范围**：
- 具体实现范围清单

**验收标准**：
- AC-xxx-1：...

**状态**：待开发 / 进行中 / 已完成（YYYY-MM-DD）
```

---

## 已解决问题归档

### 已解决归档：OPT-01（2026-09-12）
多选答案已统一使用 `string[]` 传输（后端继续兼容历史字符串），选择题创建/编辑/导入拒绝重复选项；普通练习答对和答错均在同一事务更新错题 streak/掌握状态。后端 12 项单元测试、前端类型检查/构建、Docker/API smoke 已通过。详细改动、验收映射和遗留环境门禁见 [`ExamPracticeSystem.md`](./ExamPracticeSystem.md) 与 [`OptimizationConstructionPlan.md`](./OptimizationConstructionPlan.md)。

### 已解决归档：OPT-02（2026-09-12）
鉴权/JWT 生命周期已加固：新增 `users.token_version`，token 统一携带并校验 `sub/type/exp/iat/ver`；密码修改/重置后旧 token 立即失效；强制改密用户的业务 API 返回 `PASSWORD_CHANGE_REQUIRED`。详见 [`ExamPracticeSystem.md`](./ExamPracticeSystem.md) 变更记录。

### 已解决归档：OPT-03/F3（2026-09-14）
统计接口已统一接入 TTL、single-flight 和并发限制，兼容排行榜旁路已关闭，受影响写路径提交后失效缓存。AC-FIX-11～14 运行验收全部通过：30 路混合排行榜请求均返回 200；不同统计 key 超限返回 429 且携带 `Retry-After: 1`；统计压力下练习保存 P95 0.2821 秒、重复交卷 P95 0.2736 秒；写入后排行榜汇总立即反映新增练习次数。底层 SQL 聚合仍作为 OPT-11 后续优化，不再作为当前阻塞 Bug。

### 阶段性归档已撤销：OPT-11（2026-09-15）
迁移 026/027、事实双写及题目级 SQL 聚合仍有效，但此前对账仅覆盖题目统计，没有覆盖排行榜、管理员看板和个人看板。第三轮复审在当前 PostgreSQL 上确认 149 条白卷没有 AnswerFact，导致事实排行榜 `total_score`、`avg_score` 与旧路径不一致。OPT-11 重新打开，按 Q22～Q25 和 `Review3ConstructionPlan.md` R0～R3 继续施工。

### 已解决归档：OPT-13（2026-09-14）
上传统一采用分块读取、MIME/ZIP 元数据、解压大小/条目和行数上限；直连后端及 Nginx 代理对超过 10 MiB 返回结构化 413，伪造 MIME/损坏 XLSX 返回 422，ZIP 炸弹和超行 CSV 在解析前拒绝。并发上传内存峰值建议在生产副本复测。

## 新增待解决问题

### 2026-09-15 第四轮 S1～S3 施工后的问题状态

- **Q22（facts 排行榜漏算白卷）：代码已修复并通过逐题库对账，待归档。** 新增 `backend/app/services/attempt_scope.py` 统一 Attempt→题库归属（不可变 `bank_id_snapshot` 为准，仅旧空值回退现存 Exam），旧路径与 facts 路径共同使用；白卷计入考试次数、总分与平均分分母。`bank_id=553` 现两条路径均为“共2次考试”，verifier 在当前业务库得到 `match=true`、`total_differences=0`、`scopes_checked=517`。归档前仍需在发布候选上重跑一次全题库对账。
- **Q23（历史名称参与分组导致拆行）：部分关闭。** 已完成：SQL 只按不可变 ID 合并、题库名称只读一次、已删除实体的历史名称改为确定性规则（`backend/app/services/statistical_identity.py`：事件时间最新 → 事实 ID 最大 → 名称字典序），个人看板的题库卡片已按该规则解析。未完成：排行榜、学情分析和管理员看板仍优先历史 snapshot 而非现存 `User.username`，改名用户的展示名称尚未统一为当前名称。对应 AC-REV4-13 仍为部分通过。
- **Q24（facts 新读路径未进入有效 CI 对账）：已关闭。** verifier 默认遍历全局及全部当前/历史题库（本轮实测 517 个 scope），退出码由差异总数决定，任一范围差异即非零；CI 增加非空确定性 fixture 并在对账前断言至少 2 个题库、1 个白卷、1 个改名实体和 1 个删除实体历史；变异守卫证明恢复旧错误规则时回归会失败。
- **Q25（统计 SQL 路径仍有大表 Python 物化）：部分关闭。** 已完成：facts 路径错题用户数/活跃用户数改为 SQL `COUNT(DISTINCT ...)`，考试来源 ID 并集在 SQL 完成，题库名称只投影实际涉及 ID 且个人看板只读一次，个人看板原先两次重复的 Attempt 全量扫描合并为一次。未完成：逐用户 Attempt 历史尚未窗口化（`row_number() ... <= 20`），旧 JSON 路径在 `reads=false` 期间仍会按记录遍历，排行榜/分析的部分集合仍在 Python 中构造。对应 AC-REV4-14～15 仍为部分通过，完整收敛与生产副本 `EXPLAIN (ANALYZE, BUFFERS)`/P95 证据转 S6。
- **Q26（Playwright 冷启动误报）：代码已修复，待 CI 复验。** 本轮未新增变化；仍需 GitHub Ubuntu `install --with-deps` 三浏览器矩阵给出运行证据。
- **Q27（Playwright 核心业务回归缺失）：部分关闭。** Vitest 已从 3 项时间工具测试扩展到 22 项，新覆盖虚拟导航行模型、题型分组、滚动目标与 10000 题 DOM 上限（AC-REV4-22 部分通过）；草稿 revision 状态机与标记逻辑的用例仍未补齐，Playwright 的标记/revision/1000-10000 题/375px/真实页面时间场景仍缺失。

**新增发现（本轮修复）**：`backend/app/api/v1/users.py` 两处“已删除题库”常量被写入为 GBK 误读的 UTF-8 字节，已删除题库在个人看板会显示为乱码；已按字节修正并全仓库扫描确认无其他同类损坏。该缺陷未登记为独立 Q 项，直接随 S3 修复并记录在 `ExamPracticeSystem.md` 变更记录。

### Q22: facts 排行榜漏算白卷考试

**现象**：第四轮只读对账确认 `bank_id=553` 的总分、平均分和 activity 三张榜卡新旧不一致。旧路径显示 2 次考试，facts 路径显示 6 次；旧 activity 返回 10 名用户，facts 路径仅 1 名。

**诊断**：facts 考试卡已改用 `Attempt.bank_id_snapshot`，能计入题库白卷；旧路径仍要求该 Attempt 存在命中题库的已答题目，导致当前 reads=false 的生产路径漏计白卷。facts activity 依赖 AnswerFact 题库快照，bank 553 的历史事实覆盖/归属仍不足。全局 `match=true` 不能代表每题库正确。当前运行容器 writes=true、reads=false。

**建议方案**：统一旧/facts 的题库归属表达式和白卷语义；诊断并修复 AnswerFact 历史题库快照；全局及每题库逐字段对账通过前保持 facts 双写、关闭读取。对应 `Review4ConstructionPlan.md` S0/S1、AC-REV4-1～8。

### Q23: 历史名称参与分组导致同一用户或题库拆行

**现象**：用户或题库改名后，管理员看板和个人题库看板可能出现相同 ID 的多条记录。

**诊断**：当前代码已按稳定 ID 二次合并，但 SQL 仍先按 `(id, name_snapshot)` 分组，随后在无确定顺序的 Python 循环中覆盖展示名称；排行榜还优先历史 snapshot 而不是现存 `User.username`。累计值可能合并，展示名称仍不满足确定性规则。

**建议方案**：SQL只按稳定 ID 聚合，空 ID 使用显式历史匿名键；现存实体优先当前名称，删除后用事件时间+稳定 ID 选择历史快照。增加改名、删除和多历史名称逐字段对账。对应 S3、AC-REV4-13～16。

### Q24: facts 新读路径未进入有效 CI 对账

**现象**：CI 已增加 facts off/on 矩阵且默认全局对账通过，但仍无法发现当前 `bank_id=553` 的三张榜卡差异。

**诊断**：CI verifier 只调用 `bank_id=None`，脚本没有遍历每个题库；迁移后没有向该 PostgreSQL 写入白卷、改名、删除实体等 fixture，回填与对账可以空对空通过。现有 SQLite 单测不能替代全入口 PostgreSQL 数据矩阵。

**建议方案**：verifier 默认遍历全局及全部题库；CI 在对账前构造并断言非空 fixture，加入旧错误 mutation probe，并覆盖管理员/用户/题目分析全部入口。对应 S2、AC-REV4-9～12。

### Q25: 统计 SQL 路径仍有大表 Python 物化

**现象**：历史 JSON 解析虽已减少，但冷缓存统计仍会加载全部错题用户组合、活跃用户、Attempt/fact source ID；个人看板查询用户全部 Attempt 后才在 Python 截取前 20，并重复读取全题库名称。

**诊断**：这些查询的数据传输和 Python set/list 内存随历史量增长，仍可能造成慢响应、连接占用和进程内存峰值，未达到“有界 SQL 聚合”目标。

**建议方案**：使用列投影、按实际 ID 查询、`COUNT(DISTINCT ...)`、SQL union/window、数据库端 `GROUP BY/ORDER BY/LIMIT`，并保存生产副本 `EXPLAIN ANALYZE`、RSS与冷缓存 P95/P99。对应 S3/S6、AC-REV4-14～16、AC-REV4-27。

### Q4 归档：统计页面频繁请求导致服务阻塞（止血已完成，底层性能转 Q19）
**现象**：看板、学情分析和排行榜随历史数据增长明显变慢；频繁访问时其他接口短暂不可用。

**诊断**：`GET /pk/rankings`、`/pk/rankings/summary` 及试卷排行榜现已共享 TTL/single-flight/并发限制；题库、题目、错题状态、知识补充审批和用户删除等影响展示的写路径在提交后失效缓存。AC-FIX-11～14 已完成运行验收：混合排行榜、429/Retry-After、统计压力下业务 P95 以及写入可见性均符合门禁。底层全量 JSON 聚合仍列入 OPT-11 后续优化，但不再阻断当前发布批次。

**建议方案**：保留现有缓存和并发门禁；OPT-11 已完成部分 analysis 入口的 PostgreSQL 聚合，排行榜、管理员看板和个人看板的剩余全量 JSON 路径转 Q19/G3 继续施工。

### Q5 归档：自动组卷题型分布严重失衡（已解决，2026-09-13）
自动组卷已改为剪枝搜索并按得分占比损失选择均衡候选；新增 `/exams/compose-preview` 和十分钟用户绑定签名凭证，创建/编辑前必须确认预览且实时校验库存。原 Q5 诊断记录保留用于历史追踪，后续仅需完成浏览器及 token 边界验收。

<!-- 原始 Q5 记录 -->
### Q5 原始记录（已归档）
**现象**：自动组卷可生成 97 道单选和其他题型各 1 道的结构。

**诊断**：现有动态规划优先最大化题目总数，并在同分时偏向配置靠前的题型；虽然已有总分和库存校验，但没有均衡约束和创建前预览。

**建议方案**：枚举 100 分可行解，过滤严重失衡解，按得分占比方差选择均衡候选并随机；增加签名预览和严格请求模式校验。对应 OPT-06。

### Q6 归档：考试活动会话和到期结算不可靠（核心场景已解决，边界转 Q17/Q18）
**现象**：重复开始考试会重新计时/抽题；浏览器休眠、断网或截止点网络延迟可能导致自动交卷失败。

**诊断**：统一结算服务按最后服务端草稿生成 Attempt/Wrong，Attempt 唯一索引和 finalized answer 快照已验证；F2 revision 乐观锁在双标签页中返回结构化 409，服务端草稿/本地重试两条路径均可用。会话 635 到期 worker 结算、会话 636 重启后结算、会话 646 的 20 路手动/后台并发交卷均通过，重复 sweep 不产生第二条 Attempt。AC-FIX-1～10 已完成。

**建议方案**：保留唯一索引、统一结算和原 AC-FIX 场景；交卷 revision 强制性与 worker 多会话事务边界分别转 Q17/G1、Q18/G2，完成 AC-REV2-1～8 后再确认整个链路可发布。

### Q11 归档：大题量练习会话仍存在全量扫描和并发一致性问题（已缓解，2026-09-14）
**现象**：题目正文已经分页，但创建少量题目的练习会话仍会随整个题库规模增长；并发提交同一题可能出现重复历史记录或会话状态与统计不一致。

**诊断**：原实现会将所有候选题的 id/type/options/answer 拉到 Python 后过滤和洗牌；作答接口允许客户端覆盖 event_id，且 PracticeAttempt/Wrong 与 session.answers 分两次事务提交。F4 已将默认创建查询收窄为 id/type，单选/判断筛选下推 PostgreSQL，并把会话作答改为行锁、服务端幂等键和单事务；`exclude_all_correct_multi` 仍保留兼容元数据路径。隔离 10000 题库创建 50 题会话约 48.6ms，EXPLAIN 使用 `ix_questions_bank_id`；20 路同题并发全部返回 200，统计与 Wrong 各只增加 1，事务失败回滚测试通过。AC-FIX-15～19 已验收，后续仅需评估 `exclude_all_correct_multi` 的 SQL 化。

**建议方案**：后续可将 `exclude_all_correct_multi` 改为安全的 PostgreSQL 查询或分批扫描，并补充 `EXPLAIN (ANALYZE, BUFFERS)`；当前 F4 不再阻断发布。对应 OPT-09 后续优化。

### Q12: 选择题正确答案完整性校验不闭环
**现象**：存量异常题可导致用户全选后仍判错；新建、编辑或导入仍可能继续产生“正确答案不属于 options”的题目。

**诊断**：F5 已将创建、编辑、导入预览和最终导入接入共享校验，拒绝答案不属于 options、空答案和重复答案；Docker multipart 实测非法单选预览返回校验错误、最终导入跳过且未写入无效题目。第二轮只读审计当前阻断问题为 0，但仍报告 58 条含逗号选项的旧客户端兼容 warning，需管理员决定是否迁移或接受风险。

**建议方案**：管理员复核 58 条逗号选项 warning，决定停止旧客户端、形成具名风险接受或安排人工迁移；确认后重新运行只读脚本并归档 Q12。对应 OPT-01、AC-FIX-22 和 AC-REV2-16。

### Q13 归档：虚拟题号导航与按题型分组不兼容（已解决，2026-09-14）
**现象**：题目超过 300 道后，按题型标题和分组消失；混排题目时当前题自动滚动位置可能不准确。

**诊断**：F6 已将题型组标题和题目行统一纳入虚拟窗口固定高度模型；1000/5000/10000 题 Edge canary 均保留四类分组，窗口仅渲染 124～129 个题格，题号跳转、ArrowRight 和 375px 移动端均通过。

**建议方案**：上线后继续监控大题量滚动定位和低端设备帧率；若题型高度变更，必须同步更新虚拟行模型。对应 OPT-08 和 AC-FIX-23～24。

### Q14: 鉴权门禁、前端提示和测试复现存在零散缺口
**现象**：强制改密用户仍可访问 `/about`；强制改密提示乱码；第一页练习会发出负 offset 预取；backend 镜像内无法完整运行新增单元测试。

**诊断**：F6 已让 `/about` 使用 password-ready 依赖，修复前端强制改密中文提示，并为练习/背题预取增加 page&lt;0/超总页保护。题目完整性审计已下沉到 `backend/app/services/question_integrity.py`，单元测试不再依赖镜像构建上下文外的 `scripts` 包；生产镜像仍按最小运行时策略不包含测试文件，完整测试由仓库/CI 测试环境执行。

**建议方案**：完成强制改密全业务路由浏览器回归和分页边界测试；在 CI 增加独立测试镜像或挂载 `backend/tests`，并保留最小生产镜像。对应 OPT-02、OPT-08 和 AC-FIX-25～26。

### Q9: 部署环境时间显示仍有不一致反馈
**现象**：用户观察到系统不同位置时间不统一。

**诊断**：2026-09-15 已在运行中的 Docker 环境核验：backend `TZ=Asia/Shanghai`，`datetime.now()` 与 `now_beijing()`为同一北京时间墙上时间，UTC 仅相差 8 小时；PostgreSQL 会话为 `Asia/Shanghai`；ORM 和真实看板 API 返回均带 `+08:00`。因此当前实现没有把已经是北京时间的服务器时间再次加 8 小时。健康接口现提供 `database.timezone` 和 `clock.now/utc_now` 供持续诊断。残余风险仅包括旧镜像、历史/外部无时区值实际代表 UTC、浏览器本地时区，以及 `docker logs --timestamps` 的 UTC 外层前缀。

**建议方案**：保留 API 时间契约和健康页时钟诊断；继续执行三浏览器时区矩阵和历史数据抽样，只有确认数据实际含义错误时才迁移，禁止因服务器已设北京时间而额外平移 8 小时。对应 OPT-10/G6。

### Q10: 自动化测试、依赖安全和代码结构不足
**现象**：pytest、Ruff、Vitest、Playwright和依赖审计已经接入，但核心业务仍依赖会写数据的smoke或历史人工记录；大型路由/页面和无类型HTTP调用继续增加回归风险。

**诊断**：后端基础门禁和依赖审计已通过，Vitest目前只有3个时间工具测试，Playwright只有2个基础smoke；facts CI缺少非空逐题库fixture，PostgreSQL并发/迁移覆盖也不完整。统计和考试职责仍集中在大型文件中。

**建议方案**：按S2/S4/S5补齐隔离数据、真实PostgreSQL和三浏览器业务回归；在不改变业务语义的前提下拆分service/query/composable并提升测试覆盖。对应OPT-00、OPT-04、OPT-12及AC-REV4-9～25。

### Q17: 会话交卷 revision 强约束（代码已修复，待完整 API 回归）
**现象**：原实现允许直接 API 或旧客户端省略 `expected_revision`，绕过其他标签页已保存的新草稿版本。

**诊断**：交卷 schema 现已将 revision 改为必填非负整数，业务代码无条件比较并返回结构化 409；单元测试覆盖 schema，smoke 脚本包含缺失字段无写入探针。本轮未重新运行会写业务库的完整 smoke。

**建议方案**：在隔离 PostgreSQL 完成 AC-REV2-1～4 的 API 级 422/409、双标签页和数据库无写入回归后归档。

### Q18: 到期 worker 多实例事务验收未完成
**现象**：原批量锁与循环 commit 问题已重构，但尚无真实双 worker、多到期会话和单条数据库故障的自动化证据。

**诊断**：当前代码每次通过 `FOR UPDATE SKIP LOCKED` 领取一条、使用独立 Session/事务并隔离失败；新增的双 worker PostgreSQL 测试处理 20 条会话，但主动关闭 facts 写入。所谓失败恢复使用 malformed session 并永久置为 expired，不是可重试数据库异常，也没有覆盖手动交卷竞争。

**建议方案**：在隔离 PostgreSQL 保持 facts writes 开启，执行不少于20条会话、双 worker、可重试数据库故障、下一轮恢复及手动交卷竞争，核对 Attempt/AnswerFact/Wrong 恰写一次。对应 S4、AC-REV4-17～19。

### Q19: 事实统计正确性与有界 SQL 尚未闭环
**现象**：三类入口已经切到 AnswerFact 聚合，但排行榜漏算白卷，部分路径仍有大表 Python 物化。

**诊断**：第三轮对账确认 `total_score`、`avg_score` 不一致；基础题目统计对账不能代表所有入口正确。剩余问题细分为 Q22～Q25。

**建议方案**：按 `Review3ConstructionPlan.md` R0～R3 修复考试级指标、稳定分组键、查询收敛和 CI 全入口对账；完成前保持 facts 双写、关闭 facts 读取。

### Q20: 练习会话并发准入验收未完成
**现象**：用户级准入锁和20路同/不同用户测试已实现，但 advisory lock 使用裸 `user_id`，且该套 PostgreSQL 测试没有覆盖同题作答的 PracticeAttempt/Wrong/AnswerFact 幂等。

**诊断**：PostgreSQL 路径已在“清理过期 → count → insert”前获取事务 advisory lock，单题题库查询也已收敛；SQLite/假数据库测试不会覆盖真实锁行为，裸 user_id 锁键还缺少模块命名空间。

**建议方案**：使用带命名空间的 advisory lock，并在隔离 PostgreSQL完成同用户/不同用户并发及同题幂等测试。对应 S4、AC-REV4-20。

### Q21: 唯一 Attempt 迁移演练未完成
**现象**：迁移已增加重复预检并完成一次人工隔离库演练，但 CI 的 PostgreSQL job 不运行迁移专项；`test_migration_024.py` 仍是 SQLite + fake operations。

**诊断**：024 会在建唯一索引前查询重复并输出最多20个 session_id/count，且不会自动删除历史成绩；人工证据不能持续防止迁移脚本或方言行为回归。

**建议方案**：将真实 PostgreSQL 023→head 正常/重复两条路径加入 CI，验证诊断停止、零成绩损失、人工解除错误关联后可重试。对应 S4、AC-REV4-21。

---

### 知识补充支持图片上传
**目标**：用户提交知识补充时，支持粘贴/拖拽上传图片，Markdown 中嵌入本地服务器图片，避免外部图床链接失效。

**建议等级**：L2

**范围**：
- 后端：新增 `POST /upload/image` 文件上传接口，返回 `/uploads/uuid_filename` 路径
- 后端：FastAPI 挂载 `StaticFiles` 提供 `/uploads` 静态文件访问
- 前端：`SupplementSubmit.vue` 中 `MdEditor` 配置 `onUploadImg` 回调对接上传接口
- 前端：`admin/Questions.vue` 中 `MdEditor` 同样配置 `onUploadImg`
- 数据库：无需迁移，`KnowledgeSupplement.content`（Text）和 `Question.explanation`（Text）已支持存储 Markdown 文本

**验收标准**：
- AC-1：用户在知识补充编辑器中粘贴图片，自动上传并插入 Markdown 图片语法
- AC-2：上传的图片通过 `/uploads/xxx` 可访问，不受外部链接失效影响
- AC-3：存量数据中的外部图片 URL 不受影响

**状态**：待开发

---

### Q16/Q15 归档说明
Q16（答题事实表对账与统计 SQL 切换）和 Q15（上传边界与内存保护）已按上述归档完成代码、Docker 运行验收及文档同步；后续仅保留生产副本演练和容量基线，不再作为当前待解决 Bug。

## 当前验收风险

当前已确认问题见“新增待解决问题”；除这些问题外，仍有以下验收风险。

- 浏览器验收：历史Edge canary有标记、revision和大题量通过记录，但当前Playwright没有自动化这些业务场景；需补三浏览器真实页面证据。
- 并发压力：基础双worker和练习准入测试已存在，但可重试数据库故障、下一轮恢复、手动交卷竞争、facts/Wrong恰写一次以及几十人混合容量仍未完成。
- 测试数据：API smoke 和专项脚本会创建带时间戳的测试用户、题库、题目、试卷及记录，当前不会自动清理。
- 运行时复现：当前开发机只读统计30并发P95/P99约0.5951/0.5988秒、100并发约1.2821/1.2864秒，均无5xx；该结果不含生产副本连接池等待、混合业务写、并发上传内存或worker积压，不作为发布签字。
- 依赖审计：本轮 `pip-audit --strict` 无已知漏洞；前端生产审计仍以发布候选CI归档结果为准，不能沿用历史数量。

---

### OPT-06 自动组卷均衡随机与预览（已解决，2026-09-13）

Q5 已归档：新增剪枝搜索和 100 分/库存校验，三种以上题型限制单类分值不超过 60%；`/exams/compose-preview` 返回候选分布及十分钟用户绑定签名凭证，自动创建/编辑复核配置、有效期和库存并在变化时返回 409。前端已支持预览、重新随机和失效提示。浏览器人工交互、过期/跨用户 token 以及库存并发验收列入发布前检查。

### OPT-07 考试题目标记（专项验收通过，待归档，2026-09-14）

考试页已支持标记/取消、服务端草稿恢复、“下一道标记题”、只看标记以及交卷未答/标记计数确认；F2 已改为 revision 乐观锁并移除恢复时的无条件并集，离线取消标记不会静默回滚。双标签页 409 冲突、服务器/本地两种处理、离线刷新和同步失败可见状态均已验收，AC-FIX-6～10 通过。

### OPT-08 共享虚拟化题目导航（专项验收通过，待归档，2026-09-14）

共享组件、窗口化和四位题号适配已经交付；F6 已修复超过 300 项后的题型分组/滚动模型。1000/5000/10000 题、键盘跳转和移动端验收通过，AC-FIX-23～24 可归档。

### OPT-03 统计接口止血（专项验收通过，底层性能转 Q19/G3）

主要统计接口已接入 15 秒 TTL 有界缓存、同 key single-flight、并发上限和前端防抖，兼容 `/pk/rankings` 旁路已封闭；AC-FIX-11～14 的止血范围已完成。排行榜、管理员看板和个人看板的底层 SQL 聚合尚未完成，转 Q19/G3。

### OPT-04 依赖安全升级（已解决，2026-09-13）

Q10 中的运行时依赖高危项已完成首轮处置：前端移除无修复版本的 SheetJS `xlsx@0.18.5`，改由后端导入预览返回表头；升级 Axios，并锁定 linkify-it、nanoid、postcss 安全版本。后端移除 python-jose/ecdsa 链，改用 PyJWT，升级 FastAPI、Starlette 与 python-multipart。前端生产依赖审计 high/critical 均为 0，后端锁定依赖 OSV 批量审计无已知漏洞。pip-audit 需在可访问 PyPI 的 CI 节点重试并归档报告。

### OPT-05 考试会话与服务端草稿（F1/F2 专项验收通过，待归档，2026-09-14）

统一结算服务、到期草稿结算、最终答案快照、`attempts.session_id` 唯一索引和草稿 revision 乐观锁已交付；原 AC-FIX-1～10 场景记录仍有效。第二轮复验发现无 revision 交卷旁路和 worker 多会话事务边界，Q17/Q18 已重新打开；完成 G1/G2 前不得归档整个考试会话链路。

### OPT-01/F5 选择题答案完整性（代码施工完成，待专项验收）

创建、编辑、导入预览和最终导入均使用共享答案校验；运行库第二轮审计阻断问题为 0，另有 58 条旧客户端逗号选项 warning。完成 AC-FIX-20～22/AC-REV2-16 的管理员复核后归档 Q12。

### OPT-09/F4 大题量练习会话（专项验收通过，待归档）

默认会话创建只查询题目 ID/题型；服务端锁会话并派生幂等键，PracticeAttempt、Wrong 和 session.answers 单事务提交。真实 10000 题查询计划、20 路同题并发单写入和故障回滚均已按 AC-FIX-15～19 验收通过，待归档。

### 2026-09-15 时区专项复核记录

- Docker backend 当前 `TZ=Asia/Shanghai`，Python、PostgreSQL、ORM/API 抽样均显示同一瞬时点的北京时间（API 为 `+08:00`），没有重复加 8 小时。
- `docker compose logs --timestamps` 外层前缀实测为 UTC `Z`，同一行应用日志正文为北京时间；该差异仅是 Docker 元数据格式，不能据此前端或业务时间做偏移。
- `/about/health` 已增加 `database.timezone` 和 `clock` 诊断字段；新增转换幂等测试。剩余 Q9 风险限定为历史/外部无时区值语义、浏览器时区和 Docker 外层日志前缀，未授权任何批量时间迁移。
- API smoke 已增加 `clock.now/utc_now` 同一瞬时点、`+08:00` 和 PostgreSQL 会话时区断言；当前回归通过。
- 时间审计脚本在当前运行库报告 `status=ok`、`issues=[]`、无 naive 时间列；题目完整性审计为阻断问题 0、兼容 warning 67。warning 数量会随测试数据变化，仍需管理员逐条复核并形成风险接受记录。

### 2026-09-15 第四批施工状态

- **已处理**：Ruff 真实 F401/F841、前端 Playwright webServer 参数、pnpm latest 不可复现构建、CI facts off/on 矩阵和 PR diff 检查已修复；facts off/on 两组 63 项 unittest、60 passed/3 skipped pytest 通过；`pip-audit --strict` 无已知漏洞。
- **已验证**：隔离库 `exam_system_r4_migration` 的 024 重复 session 预检会安全阻断并保留 2 条成绩/165 分；人工裁决后可升级到 030 且唯一索引生效。
- **仍待验收**：Ubuntu runner 三浏览器实际执行（本机 Alpine 临时容器缺少浏览器系统依赖，仅完成配置列举）；生产副本混合压测、连接池/RSS/P95-P99；题目兼容 warning 的管理员逐条风险接受；发布候选签字。

本批不新增业务 Bug；以上未完成项继续作为发布阻断风险，生产环境不得据此提前开启 facts reads 或标记正式发布。

最后更新：2026-09-15
### 2026-09-15 SQL 聚合与独立测试补充

- Q22/Q25 复核：业务库只读 facts 对账当前 `match=true`，排行榜白卷和同用户多次考试总分/平均分已由 SQL Attempt 聚合覆盖；新增回归测试保护该契约。
- 新增 pytest 全局测试默认值，单文件测试可独立收集；本批未引入新的业务阻断问题。
- 最新题目完整性审计：阻断问题 0，兼容 warning 68（随审计数据变化，需管理员逐条风险接受或人工修订）。
- 隔离库 `exam_system_r4_ci` facts off/on 并发验收均通过；时间审计 `status=ok`。
### Q26: Playwright 开发服务器冷启动造成导航误报（已修复，待 CI 复验）

**现象**：三浏览器回归在临时 Debian 容器中全部于默认 30 秒 `page.goto` 超时，未进入断言。

**诊断**：Vite 首次依赖优化请求实测约 106 秒；问题来自开发服务器冷启动和并行工作区 IO，不是业务页面断言或 API 错误。

**建议方案**：Playwright `webServer` 先构建生产 bundle，再用 `vite preview` 提供静态资源；导航等待使用 commit/DOMContentLoaded，并设置显式超时。代码已落地，需 GitHub Ubuntu `install --with-deps` 三浏览器矩阵复验后归档至 `ExamPracticeSystem.md`。

### Q27: Playwright 已接入但核心业务回归缺失

**现象**：当前 E2E 仅包含未登录跳转和直接调用浏览器 `Intl.DateTimeFormat`，没有覆盖考试标记、双标签页 revision、1000/5000/10000题导航、375px 溢出或应用页面时间。

**诊断**：三个浏览器 project 只会将现有两个 smoke 各运行一次；“配置列出6个用例”不能证明 AC-REV3-21/22 的真实业务场景。Vitest 当前也只有3个时间工具测试。

**建议方案**：按 `Review4ConstructionPlan.md` S5 将状态机逻辑拆为可测模块，并在 Chromium/Firefox/WebKit 中运行真实页面与大题量矩阵。对应 AC-REV4-22～25。

### 2026-09-15 第四轮复审施工基线

- 新增 `Review4ConstructionPlan.md`，以 S0～S6、AC-REV4-1～28 取代第三轮文档中的当前发布判断。
- 当前发布结论为不可发布；facts 双写开启、读取关闭继续作为止血配置。
- 本轮基础门禁通过：compileall、Ruff、unittest 64项（61通过/3跳过）、pytest 61 passed/3 skipped、pip-audit、前后端生产构建和 Vitest 3项。
- 发布阻断：bank 553 分题库三榜不一致、CI全局/空数据盲区、无界统计集合、并发/迁移证据缺口、核心Playwright场景缺失，以及数据/容量/签字未完成。

最后更新：2026-09-15
