# 后续优化需求池

本文档记录局域网考试练习系统的后续优化方向，供后续 AI 或人工开发按单任务拆分实现。

> **当前状态（2026-09-16，唯一入口）**：最新判定以 [`Review11AuditReport.md`](./Review11AuditReport.md) 为准——系统仍**不可发布**，继续保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`，AI 接入冻结。Q45～Q48 已代码侧关闭（R11-S0～S2：生产 runner 禁 build、版本化 manifest 与 backend+frontend 双身份、探针前全流量隔离、PowerShell 动态故障注入）；剩余阻断为 R11-S3 外部验收（最终不可变包在线上 014 备份副本演练、Chromium/Edge/Chrome、混合容量、灰度/回滚与具名签字）。下文历史段落冲突时，以本块和 Review11 为准。
>
> **2026-09-22 补记**：S3-0（不可变包生成 + 包级演练）已在 WSL 侧实跑通过（记录见 [`R11S3AcceptancePlan.md`](./R11S3AcceptancePlan.md) §7）；S3-4 首跑暴露发布车道两个可复现缺陷，已代码侧关闭并建档为 **Q49、Q50**（同文档 §8 有完整取证）。因**发布脚本本身被修改**，§7 的包不再代表 S3-1 起的最终候选，**必须重新导出**。**该要求已执行**：在修复提交 `4b49a99` 上重出包（manifest `worktree_dirty=false`、`production_candidate=true`、4 artifact 全通过；包级演练 `PASSED in 10s`），并在新包上跑通 **S3-4 成功分支** —— runner 退出码 0、探针 `passed=true`、`api_reachable` 报 **`attempts: 3`**（Q50 修复在生产路径生效的直接证据）⇒ **S3-4 判定通过（AC-R11-09-g）**，记录见同文档 §9。仍为零起点的是 **S3-1、S3-2、S3-3、S3-5**。
>
> **2026-09-23 补记（AI 基础建设静态审计与整改）**：对 `feature/ai-foundation`（HEAD `ab8bddb`）做了一次**静态**审计，结论是**不具备生产启用条件**，形成 8 项问题 **Q51～Q58**（报告见 [`AiFoundationAuditReport.md`](./AiFoundationAuditReport.md)；`AUD-AI-01～08` 是审计方编号，与本池的 `Q51～Q58` 一一对应）。**这 8 项已全部在代码侧关闭**（证据见 [`AiFoundationProgress.md`](./AiFoundationProgress.md) §3.16 与各条目的「状态」段）：原件独立具名卷并断言**渲染后**配置、真实 worker 消费者与心跳续期、正文抽取移出 HTTP 请求（warnings 落迁移 `035`）、跨资料去重边界、MCP 读取与检索共用同一可用范围、鉴权失败匿名化审计、profile 启用前的覆盖核验、版本号行锁与唯一冲突翻译。分支 Alembic head 由 `034` 前进到 **`035`**；默认车道 pytest **566 passed / 79 skipped / 148 subtests**、unittest **641 OK (77 skipped)**、ruff + compileall 全绿、前端 vue-tsc + Vitest 89 + `vite build` 全绿，`DRILL PASSED`（含 `035 ↔ 034` 往返）与 `SMOKE PASSED` 均在新 head 上复跑。
>
> ⚠️ **审计报告里仍未关闭的部分不在本轮范围**：经 Nginx + 内部 CA 的 HTTPS 暴露（部署侧）、真实 Embedding 服务实测（AC-AI-09 因此**不判通过**）、容量基线（AC-AI-14）、P4 审计运行工具（AC-AI-20），以及把 `epcs-postgres-pgvector:16-alpine-0.8.6` 接线到 compose（属发布变更，须与 AI 迁移同批、在 R11-S3 之后）。生产三个 AI 开关继续保持 `false`。

> **2026-09-24 第二轮 AI 审计**：对整改提交 `36bb039` 复核，发现 Q59～Q64；详见 [AiFoundationReauditReport.md](AiFoundationReauditReport.md)。Q51～Q58 的典型场景已有整改，任务并发、跨资料竞争和 MCP 协议边缘仍需处理。此前“全部代码侧关闭”仅代表原报告指定场景，不代表完整运行验收。
>
> **2026-09-24 第三轮 AI 审计**：复核 `c359979` 后发现 Q65～Q69，详见 [AiFoundationThirdAuditReport.md](AiFoundationThirdAuditReport.md)。Q59～Q64 的指定整改部分已落地；任务业务写入、跨组并发、HTTP 竞态错误及 MCP 审计仍需收口。生产三个 AI 开关保持关闭。
>
> **2026-09-24 第四轮 AI 审计**：复核 `79c3222` 的 Q65～Q69 整改，发现 Q70～Q71；详见 [AiFoundationFourthAuditReport.md](AiFoundationFourthAuditReport.md)。Q65 的“同事务核验”在并发接管下仍有竞态，Q66 的 409 契约在合法交接窗口被复用优先级绕过。生产三个 AI 开关保持关闭。
>
> **2026-09-24 第五轮 AI 审计**：复核 `74cf173`，Q70/Q71 指定路径代码侧已收口；未发现新高置信度代码问题，详见 [AiFoundationFifthAuditReport.md](AiFoundationFifthAuditReport.md)。AC-AI-08 的双 worker 全链路故障注入仍待完成，生产三个 AI 开关保持关闭。
>
> **2026-09-24 AC-AI-08 全链路演练完成**：`scripts/ai_fullchain_drill.sh`（真实 worker 进程 + 桩 embedding 服务）10 项判定全 PASS，AC-AI-08 升级为完整判定通过（台账 §3.24）。生产三个 AI 开关保持关闭（启用另有真实 Embedding/容量/HTTPS 前置）。
>
> **2026-09-24 本轮施工复评**：归档的 10 项 PASS 可保留，但演练驱动新增 Q72～Q74（直接入口无测试库守卫、持锁冻结分支不可达、FAIL 清理现场）。详见 [AiFoundationRoundAssessment.md](AiFoundationRoundAssessment.md)。AC-AI-08 改为“已测路径通过，完整覆盖待补”；生产三个 AI 开关保持关闭。
>
> **2026-09-24 Q72～Q74 整改落地**：演练入口连接前强制隔离守卫（负向用例取证）、持锁/非持锁冻结拆成两条确定性演练并分别归档 PASS（持锁分支实测拨过期被行锁阻塞 2.0s 后释放恢复）、FAIL 保留现场并归档 worker 日志；重跑 14 项判定全 PASS，AC-AI-03/08 恢复无保留判定。生产三个 AI 开关保持关闭。
>
> **2026-09-24 MCP 服务实测与 P4 开工**：MCP 只读面补齐两轮真实 HTTP 实测——预设判定 harness 15 项全 PASS（台账 §3.27）与外部 Agent 只拿端点+令牌的自由接入闭环（§3.28，审计对账一致、零越界、令牌零泄露）；随后开工 **P4（审计运行与候选提交）**：迁移 `037` 建 `ai_audit_runs` / `ai_proposal_batches` / `ai_proposal_items` / `ai_proposal_citations`，MCP 工具面扩至 10 个（`search_bank_sources`/`read_source_chunks` 按 §10.2 收紧为 run 快照），scope 层级 `proposals:write ⊃ questions:read ⊃ sources:read`，validate/submit 两层同源校验、批次/条目双幂等、风险标记不可批量接受。AC-AI-21～27 的自动化测试在 SQLite + 真库双车道全绿，**完整判定待下一轮审计复核**。生产三个 AI 开关保持关闭。
>
> **2026-09-24 第七轮 AI 审计**：复核 `0cf9c1c`，Q72～Q74 指定整改及 14 项演练证据维持；P4 新发现 Q75～Q79，另有工程文档漂移 Q80、MCP 演练数据隔离 Q81；完整验收暂缓，详见 [AiFoundationSeventhAuditReport.md](AiFoundationSeventhAuditReport.md)。施工归档的 pytest/迁移通过不等于 P4 候选写链在 PostgreSQL 已覆盖。生产三个 AI 开关保持关闭。

> **2026-09-25 第八轮 AI 审计**：复核 `ad2bf66` 的 P4 整改，新增 Q82～Q87；原 Ruff 归档报 3 个 F401，AC-AI-21～28 整体判定继续暂缓。详见 [AiFoundationEighthAuditReport.md](AiFoundationEighthAuditReport.md)。生产三个 AI 开关保持关闭。

> **2026-09-26 第九轮 AI 审计**：复核 `23a4801` 的 Q82～Q87 整改，新增 Q88～Q92；P4 整体及真实 Agent 续跑判定暂缓。详见 [AiFoundationNinthAuditReport.md](AiFoundationNinthAuditReport.md)。生产 AI 开关保持关闭。

> **2026-09-28 第十轮 AI 审计**：复核 `35124c9` 的 Q88～Q92 整改，新增 Q93～Q95；P4 整体与真实 Agent 续跑判定暂缓。详见 [AiFoundationTenthAuditReport.md](AiFoundationTenthAuditReport.md)。生产 AI 开关保持关闭。

> **2026-09-28 第十一轮 AI 审计**：复核 `5135c79` 的 Q93～Q95 整改，新增 Q96～Q97；P4 运行终态一致性仍未收口。详见 [AiFoundationEleventhAuditReport.md](AiFoundationEleventhAuditReport.md)。生产 AI 开关保持关闭。

> **2026-09-29 第十二轮 AI 审计**：复核 `c470269` 的 Q96～Q97 整改；Q96 原缺陷代码侧关闭，Q97 的启动移库交错仍未确定性取证。详见 [AiFoundationTwelfthAuditReport.md](AiFoundationTwelfthAuditReport.md)。P4 整体判定暂缓，生产 AI 开关保持关闭。

> **2026-09-29 第十二轮整改验收**：`ff1d0aa` 的 Q97 补证按上一轮判据通过；独立隔离库回归 753 passed / 23 skipped，详见 [AiFoundationTwelfthFixAcceptanceReport.md](AiFoundationTwelfthFixAcceptanceReport.md)。P4 其他 AC 仍逐条签收，生产 AI 开关保持关闭。

## 2026-09-16 第十一轮发布不可变性纠偏

- 撤回“Q41～Q44 已代码侧关闭、只剩 R10-S3”的判断：runner 默认在校验旧镜像后重新 build，构建结果不再比对 manifest image ID，任意目标机源码可被重标正确 commit 后进入 database phase。
- manifest 只校验已列出的文件，不强制四个 required artifacts、production candidate 或完整 image 字段；NoArchive 可生成生产候选，NoBuild 只绑定 backend，陈旧 frontend 无法被拒绝。
- frontend 延迟启动成果保留，但 backend 8000 在探针前已发布；service-only 分支也不会先停止已有 frontend。
- bash 动态失败注入成果保留；PowerShell 仍只有字符串静态断言且维护另一套宽松 manifest 逻辑。
- 最短顺序：R11-S0 正式车道禁 build/只认已验 image ID → R11-S1 严格 manifest 与双应用镜像身份 → R11-S2 全流量隔离与 PowerShell 动态测试 → R11-S3 生产副本/浏览器/容量/恢复签字。

---

## 2026-09-16 第十轮发布产物完整性纠偏

- 撤回“R9-S0～S2 全部关闭、只剩外部门禁”的判断：database phase 会在核验镜像真实 baked commit 前执行 Alembic 与回填；Windows runner 联机构建默认仍烧录 `development`。
- manifest 当前只生成、不强制消费；包级演练没有直接验证待交付 `migration_package`，`-NoBuild` 与脏工作树均可能造成 commit、镜像和源码归档不一致。
- Windows/Linux runner 的外置 manifest/report 路径不等价，service 探针前 frontend 已对局域网开放，静态字符串测试不能证明动态失败分支顺序。
- R9 只读 probe 代码侧保留关闭，但需补隔离 PostgreSQL 零变化与响应语义证据；bench 工具成果保留，生产混合容量仍归最终签字。
- 最短顺序：R10-S0 写前 baked commit guard → R10-S1 manifest/package 强制验证 → R10-S2 runner 路径、流量与 probe → R10-S3 生产 014 副本、Chromium、容量、灰度/回滚和签字。

---

## 2026-09-16 第九轮发布安全纠偏

- 撤回“仅剩 R8-S3”的判断：生产 service phase 会运行完整写入型 smoke，且不会恢复题库顺序/默认值；离线包未包含独立 release-check 镜像。
- service phase 的 `--expect-database` 当前未校验，base URL 也未绑定数据库 revision/构建身份；Windows/Linux runbook 不是机器级失败即停。
- Q31 代码侧修复保留；两轴 bench 的 request profile 会被 EXPLAIN 自身污染，且脚本无阈值失败条件，转 Q40 后续收紧。
- 最短顺序：R9-S0 生产只读探针与实例身份 → R9-S1 离线包闭环 → R9-S2 fail-stop/commit/digest → R9-S3 生产 014 副本、Chromium、容量、灰度和签字。

---

## 2026-09-16 第八轮审查纠偏

- 最新审查基线见 [`Review8AuditReport.md`](./Review8AuditReport.md)。当前仍不可发布，继续保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`。
- **Q33/AUD7-01～02 重新打开**：release-check 没有进入标准 backend 镜像，README 又在加载新镜像/更新源码之前用系统 `python` 调用；Linux 路径遗漏该步骤，随后 backend lifespan 会直接 Alembic 升级。
- **Q31/AUD7-03 重新打开**：管理员 Top 20 仍全量加载所有身份组后 Python 排序截断；个人看板仍加载全部历史 distinct 错题明细。AC-REV4-14 未通过，AC-REV4-15 部分通过。
- **Q32 保留代码侧成果但未整体关闭**：状态归一化与组件测试有效，最终仍需 Chromium 真实交卷判分链路。
- 新增 Q34～Q36；当前最短路径为 R8-S0 镜像/runbook → R8-S1 release-check 严格门禁与 R8-S2 统计有界化 → R8-S3 Chromium/生产副本/灰度签字。

## 2026-09-16 第七轮审计与 014 迁移纠偏

- 最新验收基线见 [`Review7AcceptanceReport.md`](./Review7AcceptanceReport.md)。当前仍不可发布，继续保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`。
- **Q31 保持打开并纠正进度**：管理员 facts 看板只有“未知练习残差”真正收敛为标量；exam score 改为半连接后仍 `.all()` 全量物化 Attempt 分数，不能计为有界化完成。
- **Q32 重新打开为部分通过**：合法旧字符串的复选框恢复和集合全选已修，但 `answers` 状态、导航、草稿 PUT 与交卷 POST 仍消费原始值，失效选项仍可出现“导航已答、复选框为空”。
- **新增 Q33**：线上实际 Alembic 起点为 014，CI 只覆盖 023→head；部署流程没有把预检、迁移、快照回填、facts 回填、对账和失败即停编排成一个可复现发布车道。
- Q28、Q30 和 AUD6-07 保持关闭；Q27 调整为 **Edge/Chrome（Chromium）真实 Playwright 业务链**保持打开。Firefox/WebKit 与完整 GitHub CI 按业务决策后移，不再阻断当前上线；本地/容器一键 `release-check` 作为当前替代门禁，须失败即停并归档结果。

**2026-09-16 施工更新**：Q31、Q32、Q33 的代码侧已按第七轮顺序施工关闭（证据见各条目施工段与 `Review7AcceptanceReport.md` §10）；剩余开放项收敛为 Q27/R7-S3（Chromium 真实 E2E、生产备份副本演练与签字）。

本轮在两个一次性 PostgreSQL 数据库完成 014 正常/重复/恢复车道：正常样本保留全部行、成绩、分值和快照；重复 session 在 024 处整事务回滚到 014，2 条 Attempt/165 分不变，无损解除冗余关联后可升级 030。该小样本证据不能替代线上备份恢复副本的同规模验收。两个审计库已删除，业务数据库零连接、零写入。

## 2026-09-16 第六轮验收纠偏

- 第六轮验收基线见 [`Review6AcceptanceReport.md`](./Review6AcceptanceReport.md)。该轮当时仍不可发布，并要求保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`；当前状态见上方第七轮纠偏。
- **Q28 重新打开**：fixture 允许仅凭当前 Schema 名含隔离关键字放行，但未限定表名仍可能沿 PostgreSQL `search_path` 回退到 `public` 业务表；现有双条件闸不能证明 DML 实际命中隔离 Schema。
- **Q31 保持打开**：排行榜、管理员看板、个人看板及旧 JSON 回滚路径仍按历史规模线性物化；AC-REV4-14～15 未通过。
- **Q27 保持打开**：Playwright 仍只有两个 smoke；frontend CI job 未启动后端/数据库，也未上传 trace artifact，AC-REV4-23～25 未通过。
- **Q30 保持打开**：试卷成绩排名与 CSV 导出仍优先历史 `username_snapshot`，未走统一展示名解析。
- **新增 Q32**：多选归一化纯函数未接入考试草稿恢复，旧字符串草稿可能出现“导航已答但复选框未选”，全选状态又只比较数组长度。
- AUD5-03/04/05/06 的代码修复证据保留；本轮未配置隔离 PostgreSQL，相关 9 项测试按设计跳过，不把历史结果写成本轮实测。

本轮后端普通门禁实测为 unittest **133 项 OK（9 skipped）**、pytest **124 passed/9 skipped/37 subtests**、Ruff `app tests` 通过；前端因 Node/Corepack 二进制不可用未复跑。完整证据、命令和施工顺序见第六轮报告。

## 2026-09-15 第五轮只读审计纠偏

- 第五轮审计基线见 [`Review5AuditReport.md`](./Review5AuditReport.md)。第四轮文档中的需求定义继续有效，但部分“已关闭/已通过”状态证据不足。
- **Q25 重新打开**：排行榜、管理员看板和个人看板仍会按历史 source、用户全部 Attempt 或历史名称分组把无界标量行拉回 Python；AC-REV4-14～15 未通过。
- **Q21 重新打开**：迁移阻断本身安全，但重复车道通过合并 88+77 为 165 分并删除一条 Attempt 恢复升级，违反不删除/不覆盖历史成绩的施工约定；AC-REV4-21 仅部分通过。
- **Q23 部分重新打开**：统一解析器已覆盖主要统计卡片，但管理员 `recent_submissions` 仍直接显示 `username_snapshot`；AC-REV4-13 仅部分通过。
- **Q18 当时保持打开**：20 会话双 worker 用例关闭 facts 写入，故障用例不是可重试数据库异常；AC-REV4-17～18 未通过。
- **Q27 保持打开**：Playwright 仍只有两个 smoke，多选全选判分、标记/revision、大题量、375px 和真实页面时间没有端到端证据。
- 新增 Q28（fixture 误删业务数据风险）和 Q29（verifier 输出不严格有界）。

> 以上是**审计当时**的状态。随后的施工结果见下方「2026-09-15 第五轮 AUD5 施工结果」：Q18、Q21、Q23、Q28、Q29 已关闭，Q27 部分关闭，Q25 仍打开，并新增 Q30、Q31。

当前仍保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`；不得依据第四轮“AC13～22 已闭环”的历史表述进入 reads 灰度。

### 2026-09-15 第五轮 AUD5 施工结果（施工方追加）

- **Q28 施工当时标记为已关闭**：fixture 默认拒绝执行，需同时满足 `--allow-reset` 与数据库名/Schema 隔离标识；校验在 DML 之前，拒绝退出码 3。隔离库实测拒绝后预留区行数为 0；新增 `test_seed_fixture_guard.py` 8 项（含 marker 不得匹配业务库名 `exam_system`）。该结论已由第六轮验收重新打开，见本文顶部纠偏说明。
- **Q29 已关闭**：`_shape()` 限制 key 数与深度，`failed_scopes` 有上限并给出精确 `distinct_failed_scopes` / `failed_scopes_truncated`，报告新增 `report_bounds`；新增 `test_verify_answer_facts_bounds.py` 14 项。`match` 与 `total_differences` 仍由全部比较决定，截断不会把失败变成成功。
- **Q21 已关闭**：重复车道改为把冗余行 `session_id` 置 `NULL`，保留两条 Attempt 与 88/77 原始分数，逐列比较裁决前后记录；迁移报错信息补上无损裁决指引。
- **Q18 已关闭**：20 会话双 worker 用例在 facts 写入开启下断言 Attempt/AnswerFact/Wrong 恰一次；新增 `test_retryable_failure_recovers_on_the_next_sweep` 注入可重试 `OperationalError`，证明失败会话保持 `active` 并在下一轮恢复。
- **Q23 已关闭（本缺口）**：`recent_submissions` 纳入观察阶段后经 `UserNames` 解析，`user_id` 统一按不可变快照优先；新增"只有白卷的已改名 live 用户"可证伪用例。**同类未覆盖点**：`exams.py` 的试卷成绩排名与 CSV 导出仍用 `username_snapshot or f"用户#{...}"`，未走统一解析器，见新增 Q30。
- **Q25 仍打开**：AUD5-02 的 6 处线性物化未改动，理由与下一步见 `Review5AuditReport.md` §9.2。AC-REV4-14～15 维持未通过。
- **Q27 部分关闭**：多选全选/清除/归一化/错选高亮已抽为 `frontend/src/utils/multipleChoice.ts` 并补 18 项 Vitest（Vitest 现 4 文件 71 项）；Playwright 三浏览器矩阵仍未施工。
- 本批施工记录中的 unittest 数量经第六轮复验纠正为 133 项 OK（9 项 PostgreSQL 测试跳过）；隔离 PG `test_postgres_*` 既有记录为 9 项 OK、隔离库对账 `match=true`/`total_differences=0`/`scopes_checked=4`，Ruff `app tests`、前端 type-check、Vitest 71 项与 `vite build` 的施工批证据保留。发布结论不变。

## 2026-09-15 第四轮复审状态

- G1 已施工：交卷 schema 强制 `expected_revision`，缺失/负值 422，过期 revision 结构化 409；API smoke 已覆盖无写入探针。
- G2 部分闭环（Q18 仍部分打开）：到期 worker 逐条 `SKIP LOCKED`、独立事务和失败隔离已落地；本轮新增“手动交卷 vs worker 只结算一次”的 `Barrier(2)` 竞争用例（AC-REV4-19 关闭）。仍未改动两项限缩：双 worker 的 20 会话用例关闭 facts 写入，失败注入使用不可重试的永久畸形数据而非可重试数据库异常。
- G3 已闭环（Q22～Q25 关闭）：全局 facts 对账与 `bank_id=553` 分题库差异已修复——Attempt→题库归属统一由 `backend/app/services/attempt_scope.py` 的不可变 `bank_id_snapshot` 判定（旧空值才回退现存 Exam），白卷计入考试次数/总分/平均分分母；`bank_id=553` 在旧路径与 facts 路径上均为“共2次考试”。非空全题库 CI 对账与有界统计 SQL 随 S2/S3 一并闭环（AC-REV4-4～5、9～16）。
- G4 已闭环（Q20 关闭）：新增 `backend/app/services/postgres_locks.py` 集中命名空间 advisory lock，练习会话不再使用裸 `user_id` 单键；20 路同题并发测试断言只写 1 条 PracticeAttempt / 1 条 Wrong / 1 条 AnswerFact。
- G5 已闭环（Q21 关闭）：CI `postgres-integration` 以 `-p 'test_postgres_*.py'` 运行，`test_postgres_migration_lanes.py` 在真实 PostgreSQL 上自建一次性库覆盖 023→head 正常车道与重复 `session_id` 阻断车道，重复场景零成绩损失。

当前运行实例保持 `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`。分题库正确性、非空全题库 CI、真实并发/迁移（S3/S4，AC-REV4-13～22）已在本轮取得隔离 PostgreSQL 运行证据并闭环；仍未关闭的是三浏览器业务回归（AC-REV4-23～25）和生产副本容量/签字（AC-REV4-26～28），故整体发布状态保持阻断。

### 代码已施工（不得等同于发布验收完成）

- Q17 / G1：交卷 revision 强制校验与无写入 422 契约已落地。
- Q18 / G2：到期 worker 逐条锁定、独立事务和失败隔离已落地。
- Q19 / G3：三类统计看板已接入 answer_facts SQL 聚合并保留回滚开关；第三轮发现的排行榜语义回归已由 `attempt_scope.py` 修复，Q22～Q25 已关闭。
- Q20 / G4：练习会话用户级并发准入锁和题库查询收敛已落地。
- Q21 / G5：迁移 024 重复 session_id 只读预检已落地。

### 2026-09-15 第四轮 S3～S5 运行证据（已验收）

- **S3（AC-REV4-13～16）**：`app/services/display_names.py` 统一展示名称解析，四条入口两条读路径共用；`test_display_names.py` 15 项、`test_statistics_display_names.py` 9 项通过；隔离库逐题库对账 `match=true`、`total_differences=0`、`scopes_checked=4`、`failed_scopes=[]`。
- **S4（AC-REV4-17～21）**：`test_postgres_*` 在隔离库 `Ran 8 tests, OK`，含手动/worker 单次结算、命名空间锁三元组断言、20 路同题幂等与 023→head 双车道；`test_advisory_lock_namespace.py` 提供静态防回归守卫。
- **S5（AC-REV4-22）**：`frontend/src/utils/examDraft.ts` + `ExamDetail.vue` 委托改造；Vitest 3 文件 53 项通过，`vue-tsc -b --noEmit` 与 `vite build` 退出 0。
- 本批未新增数据库迁移（head 仍为 030）；所有回填与迁移破坏性验证只在一次性隔离库执行，业务库零写入。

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

### 已解决归档：Q142（2026-10-23，2de2705 独立复核）

最终 Compose 配置矩阵与数据库身份绑定按本轮范围通过，原登记移至 [进度 §3.85](AiFoundationProgress.md) 归档；Q143 渲染失败状态处理另记 P2，不外推为真实包已终验。见 [复核报告](AiFoundationFixVerification2de2705_20261023.md)。

### 已解决归档：Q141（2026-10-23，1948006 独立复核）

多选乱序字母正文幂等、三审批路径及无引用真实改答案拒绝经独立真库复核通过；原现象与施工记录移至 [进度 §3.84](AiFoundationProgress.md) 归档。范围与证据见 [整改复核](AiFoundationFixVerification1948006_20261023.md)；Q142 仍未整体关闭。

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

### Q168: ~~AI 菜单在开关关闭时仍显示~~（2026-12-18，**已撤回**）

- **撤回原因**：本条依据「生产环境 AI 开关关闭」这一前提，而该前提**不成立**——负责人确认线上版本的 AI 审核与 AI 资料库均已投入使用。审计时依据的是仓库内 `.env` 与代码默认值，这些只反映开发机配置，不能推断生产状态。
- **原建议若实施会造成什么**：隐藏菜单会遮蔽线上在用的功能入口。
- **保留的观察（不构成问题）**：`App.vue:27` 无条件渲染菜单组；`AdminSourceLibrary.vue` / `AdminMcpAccess.vue` 在 503 时显示「功能未启用，把开关置回 true 即可恢复」的说明——这是**有意设计**的兜底（页面注释原文：「503 + FEATURE_DISABLED 是发布侧的正常回滚态，不是故障」），在「运行中关开关」时仍然有用。
- **结论**：无需改动。

### Q169: 统计缓存失效粒度过粗，答题即清空全局统计缓存（2026-12-18，新增，P1）

- **现象**：练习中每答一题、以及每次交卷，都会清空 `analysis/*`、`pk/rankings`、`exams/rankings` 全部全局统计缓存，导致排行榜与学情面板几乎每次请求都全表重算。
- **诊断**：[statistics_cache.py](../../backend/app/services/statistics_cache.py) 的 `invalidate_statistics_cache(user_id)` 只保留**其他用户**的个人看板，其余全部失效；[practice_sessions.py](../../backend/app/api/v1/practice_sessions.py#L371) 每答一题调用一次，[exams.py](../../backend/app/api/v1/exams.py#L536) 交卷时调用一次。缓存 TTL 为 60 秒。
- **建议方案**：答题/交卷只失效该用户的 `users/dashboard`，全局聚合改为置「脏」标记惰性失效，或给 `analysis/*` 更长 TTL。验收：连续答题期间排行榜缓存命中率显著上升（记录失效次数）；统计数值不变。代价约 1 人天，无 schema 变更。

### Q170: 只保留 facts 统计路径，移除 legacy 与开关（2026-12-18，方向已确认，待施工）

- **现象**：线上 `STATISTICS_FACT_READS` 与 `STATISTICS_FACT_WRITES` 均为 `true`（负责人 2026-12-18 确认），统计读走 facts、写侧交卷与练习均写 `answer_facts`；而代码、`docker-compose.yml:59-60` 与升级包默认仍是 `false`，新部署会落到 legacy JSON 聚合路径。两条路径都要长期维护，但线上只用其中一条。
- **诊断**：
  - legacy 侧 `users._compute_user_dashboard`(205 行)、`rankings._build_rankings`(243 行)、`analysis._compute_admin_dashboard`(162 行)、`analysis._collect_statistics`(92 行) 共 702 行；facts 侧 `users._compute_user_dashboard_from_facts`(403 行)、`rankings._build_rankings_from_facts_v2`(266 行)、`analysis._compute_admin_dashboard_from_facts`(191 行) 加 `services/statistics_facts.py` / `answer_facts.py` / `attempt_scope.py`(444 行) 共 1,304 行。两条路径靠 [display_names.py](../../backend/app/services/display_names.py) 手工保 parity。
  - 读侧 4 个读点（`analysis.py:83` 学情统计、`analysis.py:329` 管理员看板、`users.py:286` 个人看板、`rankings.py:39` 排行榜）各自带 `if READS` 分支；写侧 2 个点（`exam_sessions.py:200` 交卷、`analysis.py:1118` 练习）带 `if WRITES`。
  - 运行时回退 `answer_facts_ready`（`statistics_facts.py:59`）的判据是「表里至少一行」，升级卡 §3.1 已写明「部分回填时守卫会放行并返回少算的数据」。
  - **回退在 047 口径下已无保护价值**：备份是整库 `pg_dump`（`db_backup.py:223-232`，无表过滤），恢复 047 时期备份会一并带回 `answer_facts`；全新部署时无 `attempts` 也无 facts，facts 返回 0 本就是正确结果。
- **决定（2026-12-18 确认）**：只保留 facts，移除 legacy 读路径与 `STATISTICS_FACT_READS` / `STATISTICS_FACT_WRITES` 两个开关。
- **施工前必须满足的四项前置**：
  1. **parity 基准换成独立实现并证明有效**：`verify_answer_facts.py:228-246` 现在靠 `settings.STATISTICS_FACT_READS = False` 强制跑 legacy 当左半边，CI backend job 每次执行（`quality-gates.yml:94-104`）。删 legacy 等于同时删掉 facts 唯一的正确性验证——该门禁正是当年 `bank_id=553` 分题库三榜不一致能被发现的原因。新基准必须能复现 553 那类缺陷。
  2. **升级流程把 backfill 从「可选」改为「必做」**：升级卡 §3.1 现写「未通过就保持 false，legacy 照常可用」；facts 成为唯一路径后，从旧版本升级来的实例（`answer_facts` 表由迁移 026 新建、为空）会直接显示 0 或少算，而启动流程只跑迁移不回填（`main.py:34-91`）。
  3. **facts 不完整时显式报错**：删掉回退后没有兜底，`answer_facts_ready` 的「至少一行」弱判据必须换成完整性判据，或改为面板级错误提示，不能静默返回 0。
  4. **写侧去掉开关时确认 flush 位置**：`analysis.py:1117-1122` 现为 `db.add(pa)` → `if WRITES:` → `db.flush()` → `add_answer_facts(source_id=pa.id)`，去掉条件后 flush 必须无条件执行，否则 `pa.id` 为空。`exam_sessions.py:198-199` 的 flush 本就在条件外，不受影响。
- **必须保留（不要顺手删除）**：`services/history.py` 整个模块——`exams.py:707` 成绩导出与 `backfill_answer_facts.py:33` 仍在用 `historical_answered_items` / `item_correct`，它不是 legacy 专属；`display_names.py` 为 facts 路径依赖。
- **可一并清理**：`config.py:26,34` 两个配置项（`config.py:77` 为 `extra = "ignore"`，删后 `.env` 残留键不会导致启动失败）；`.env.example:24,30` 与 `docker-compose.yml:59-60`；`answer_facts_ready` 的 4 处调用与 3 处回退 error 日志。
- **验收**：AC-1 四个读点只调用 `*_from_facts`（grep 无 legacy 分支，ruff 通过）；AC-2 两个写点无条件写 facts；AC-3 parity 门禁在 legacy 删除后仍能失败（构造少算 fixture 须非零退出）；AC-4 从空 facts 的旧库升级后不静默 0；AC-5 四个 parity 测试（`test_statistics_display_names` / `test_statistics_regressions` / `test_statistics_bounded_queries` / `test_ranking_bank_scope`，约 1,250 行）改写后全绿；AC-6 文档与代码一致。
- **注意**：删 legacy 涉及四个测试文件的改写，它们当前断言的是「legacy 与 facts 输出必须一致」。

### Q171: 错题重练不写答题事实，重练成绩不进学情与排行榜（2026-12-18，新增，P1）

- **现象**：学生在错题本里重练错题并提交后，学情分析、排行榜与个人看板都不会记录这次作答；统计上等于这次练习没有发生。
- **诊断**：[wrongs.py](../../backend/app/api/v1/wrongs.py) 的 `retry` / `retry-submit` 未引用 `AnswerFact` / `PracticeAttempt`，只更新 `wrong` 的 `wrong_count` / `streak` 并清缓存；前端 [Wrongs.vue](../../frontend/src/pages/Wrongs.vue#L58) 为重练单独实现了一套作答 UI，未走 `practice-sessions`。
- **建议方案**：重练改用练习会话（`mode=retry`），提交时写答题事实，保留 `update_wrong_on_correct/incorrect` 的掌握态更新逻辑。验收：重练一次后该题在学情与排行榜中可见；`streak` 与「已掌握」判定不变。规模：约 -150 前端行 / -60 后端行，并修复统计盲区。

### Q172: Word 导入的判断题同义词集合与判分权威集合漂移（2026-12-18，新增，P2）

- **现象**：答案为 `T` / `TRUE` / `是` / `Y` / `YES` / `1` 的判断题在 Word 导入时不会被识别为判断题。
- **诊断**：[answers.py](../../backend/app/services/answers.py#L14) 的权威集合为真 11 个 / 假 12 个（含上述同义词）；[word_parser.py](../../backend/app/utils/word_parser.py#L22) 的 `JUDGE_ANSWER_SET` 是其子集，缺这 6 个真值同义词且多一个 `x`。前端 `utils/answers.ts` 与后端权威集合一致。
- **建议方案**：`word_parser` 改为直接复用 `answers.JUDGE_TRUE_VALUES` / `JUDGE_FALSE_VALUES`；前端两份同义词常量收口到一个模块。验收：补正反用例（`T`/`是`/`1` 判为判断题；`x` 不再被单独当作判断题标识）。规模约 60 行。

### Q173: 存在无调用方的接口与注释掉的死代码（2026-12-18，新增，P2）

- **现象**：两条接口在全仓无任何调用方，另有 19 行前端死代码长期保留。
- **诊断**：`GET /api/v1/questions/practice`（[questions.py](../../backend/app/api/v1/questions.py#L103)）与 `GET /api/v1/notifications/unread-count`（[notifications.py](../../backend/app/api/v1/notifications.py#L128)）在前端、脚本、测试中的命中数均为 0；[Questions.vue](../../frontend/src/pages/admin/Questions.vue#L627) 有被注释掉的 `readXLSXHeaders`（其上方注释已说明解析迁到服务端）。
- **建议方案**：删除两条路由与注释块，同步清理 OpenAPI 面。验收：`uvicorn` 启动与前端构建通过；OpenAPI 中不再出现这两个路径。

### Q174: 前端可访问性与移动端基础缺陷（2026-12-18，新增，P2）

- **现象**：中文应用声明为英文；读屏用户无法感知倒计时与自动交卷；手机宽度下弹窗横向溢出；错题本单条「移除」无确认即永久删除。
- **诊断**：[index.html](../../frontend/index.html#L2) 为 `lang="en"`；全仓 `aria-live` 仅 1 处（`QuestionNavigator.vue`），`<nav>` / `<main>` 各 0；22 个 `el-dialog` 中 18 个使用固定 px 宽度（仅 1 个用 `min()`），12 个 admin 页中 11 个无 `@media`；[Wrongs.vue](../../frontend/src/pages/Wrongs.vue#L394) 单条移除直接 DELETE，而「清空错题」反而有确认，危险级别判断倒挂。另有 69 个 `el-form-item` 未使用任何 `:rules`。
- **建议方案**：分两步——①`lang="zh-CN"`、弹窗统一 `width="min(Xpx, calc(100% - 24px))"`、单条移除加确认或撤销、倒计时容器加 `aria-live="polite"`；②引入 `el-form :rules` 并给首次改密补「确认新密码」与长度提示。验收：375px 下无横向溢出；键盘与读屏可完成一次考试；改密两次输入不一致时不可提交。

### Q175: 演练脚本与审计文档的维护成本超过实际价值（2026-12-18，新增，P2）

- **现象**：scripts 中 38 个脚本（11,006 行）不在 CI，其中演练/压测/冒烟类 14 个共 6,574 行，仅被历史验收文档引用；docs/requirements 下审计/评审/验收类文档去重后 40 份共 4,894 行；近 150 次提交平均每次改动 2.5 份文档。
- **诊断**：CI（`.github/workflows/quality-gates.yml`）只引用 6 个脚本（1,356 行）；`AiFoundationProgress.md`（293 KB）最后更新 2026-11-26，其余文档每日更新；需求池 154 个 Q 中 94 个（61%）已关闭但仍与开放项混排。`AGENTS.md` 要求「所有相关文档与代码同一提交更新」。
- **建议方案**：演练/压测脚本移入 `scripts/archive/`，审计/评审/验收文档移入 `docs/archive/`，`DEVELOPMENT.md` 只留当前结论；需求池拆出已关闭项；同步条款改为「只更新受影响文档 + 单一变更记录入口」。验收：归档后 CI 全绿；文档检索仍可找到历史证据。

### Q176: AI 测试体量与 CI 成本（2026-12-18，新增，待决策）

- **现象**：`backend/tests/ai/` 17,632 行 / 29 文件，占全部测试 26,499 行的 **66.5%**，默认门禁每次提交都执行。
- **诊断**：AI 审核与 AI 资料库线上在用（负责人确认），因此这不是「未启用功能的维护负担」，而是纯粹的 CI 成本与门禁时长问题：改动 AI 之外的模块（如练习、统计）也要跑完 66.5% 的 AI 测试。审计轮次密集（24 份报告集中在 2026-09-24 → 10-13）说明该子集变更频率高，保留在默认门禁有其实用理由。
- **建议方案**：由负责人按 AI 功能的实际变更频率决定——若日常迭代集中在 AI，保持默认门禁；若 AI 已进入稳定期，改为按需/夜间执行。验收：门禁策略调整后 CI 全绿；AI 相关改动仍有必跑车道。
- **已撤回**：初稿的「冻结 + 隔离」建议（连同 Q168）建立在「生产零启用」这一错误前提上，前提作废后一并撤回。

### Q163: Chromium 真实业务链 E2E 缺失（2026-12-18，新增）

- **现象**：`frontend/e2e/` 只有两条 smoke（未登录跳转、直接调 `Intl.DateTimeFormat` 的时区断言），不覆盖登录、考试恢复、多选交卷判分、题目标记与 revision、1000+ 题导航、375px、页面北京时间；`AC-R11-09-d`（Chromium 核心链全绿）因此无法判定。
- **诊断**：`docs/DEVELOPMENT.md` 已写明「直接调 `Intl` 或只列 browser project ≠ 验收」；Q27 长期打开；`R11S3AcceptancePlan.md` §工程缺口仍标「未开始（代码侧）：补核心业务链 e2e」。业务链本身可跑（`scripts/smoke-api.py` 已用 HTTP 跑通登录→改密→造数→组卷→start→draft/revision→冲突→submit→results），缺的是浏览器层用例与隔离环境。
- **建议方案**：按 [`E2EBusinessChainPlan.md`](./E2EBusinessChainPlan.md) Phase 1–2 落地 P0 四场景与门禁补齐。两个硬事实决定写法：① 抽题按题型 `func.random()` 随机（`services/exam_content.py:73-91`）→ 题库每题型题数必须等于组卷题数、断言按题干内容定位；② 组卷总分必须恰为 100 且单题分 ≥1（`services/exam_composition.py:297-302`）→ **考试卷最多 100 题**，1000+ 题只能走自由练习会话（`limit ≤ 10000`）。验收：AC-E2E-01～07。

### Q164: E2E 缺隔离后端环境与确定性夹具（2026-12-18，新增）

- **现象**：CI `frontend` job 只起 `vite preview`，没有 FastAPI / PostgreSQL / 测试用户 / 试卷夹具；现有 `scripts/seed_parity_fixture.py` 的 9xxx 用户密码哈希不可登录、无多选题、固定题卷缺分值配置，不能当 E2E 夹具。
- **诊断**：Vite 8.0.13 的 preview 继承 `server.proxy`（`frontend/node_modules/vite/dist/node/chunks/node.js:33730` `proxy: preview?.proxy ?? server.proxy`、`:33793` 挂载 `proxyMiddleware`），因此 `vite preview` + 后端 `127.0.0.1:8000` 即可同源访问 `/api/v1`，不必构建 nginx 镜像或设 `VITE_API_BASE`。后端启动会自动迁移到 head `047` 并建 `admin`（`app/main.py:59-63,94-107`）；迁移 `032` 需要 pgvector 扩展，隔离库必须用 pgvector 镜像。
- **建议方案**：新增 `scripts/e2e_seed.py`（照抄 `seed_parity_fixture.py` 的三道闸：`--allow-reset` + 库名 marker + `--expect-database` 精确匹配；库名取 `exam_system_e2e_test`；只删自身 `e2e_`/`E2E-` 数据，**不触碰 9xxx 保留区**）与 `scripts/e2e_env.sh`；CI 新增 `e2e` job 起隔离 pgvector + uvicorn + preview。验收：AC-E2E-11 与 Phase 0 冒烟。

### Q165: 管理员导题与自动组卷无浏览器回归（2026-12-18，新增）

- **现象**：导入（选文件 → 列映射 → 预校验 → 确认导入）与自动组卷（预览 → 创建）只有接口层与单测覆盖；列映射、预校验或预览凭证任一回归都会直接阻断管理员建题库与组卷。
- **诊断**：导入 UI 在 `frontend/src/pages/admin/Questions.vue`（`input.el-upload__input` → 列映射弹窗 → 「预校验」→「确认导入」），`scripts/sample-questions.csv`（15 行）表头可直接自动映射；自动组卷在 `ExamList.vue` 创建对话框（「预览组卷」→ `composition_token` → 「创建」），自动组卷在最优前 20 个分布中随机（`services/exam_composition.py:232-244`），且 ≥3 题型时单题型占比 >60% 会被拒。
- **建议方案**：按 Phase 3 落地 `p1-import-compose.spec.ts`，断言「校验结果：15 条有效」+ 题库题数增加、自动组卷总分 100 且各题型题数与预览表一致（**不写死题数**）。验收：AC-E2E-08 / AC-E2E-09。

### Q166: AI 审核候选审批链路无浏览器回归（2026-12-18，新增）

- **现象**：`/admin/ai-review` 的接受 / 编辑后接受 / 驳回 / 删除与「审核后自动打开下一条」只有组件单测和后端测试，没有真实浏览器回归；候选只能经 MCP 写入，E2E 缺造数手段。
- **诊断**：全仓唯一候选写入链是 MCP → `ai_audit.submit_proposals`（`services/ai_audit.py:1849`），没有 REST 写入口；`/api/v1/ai-review` 不挂任何 AI 开关（只 `require_admin`），三个开关全关也能审批；无原文资料时候选**只能改 `tags`**（Q121 规则），改题干/答案/解析会被 `CITATION_REQUIRED_FOR_EVIDENCE` 拒；`scripts/mcp_agent_recovery_drill.py` 与 `scripts/ai_capacity_baseline.py` 的「无引用改正文」旧口径在现行规则下会被拒，不可照抄。
- **建议方案**：按 Phase 3 用**服务层造数**（`ai_mcp_tokens.create_token(scope='proposals:write')` → `ai_audit.start_run` → `ai_audit.submit_proposals`，tags-only `format_fix`，不需要任何开关 / worker / embedding）；可选增量用 `MCP_ENABLED=true` 走真实 MCP 提交链路。验收：AC-E2E-10。

### Q167: E2E 失败证据（report / trace / 截图）未归档（2026-12-18，新增）

- **现象**：现有 `frontend` job 跑 Playwright 但不上传 `test-results/`、trace 与失败截图，失败后只能看日志，时序类失败无法复盘。
- **诊断**：Q27 第六轮诊断与 `Review6AcceptanceReport.md` AUD6-03 都要求「无论成功或失败都归档报告，失败归档 trace/截图」；`frontend/playwright.config.ts` 已设 `trace: 'retain-on-failure'`，但没有 artifact 上传步骤。
- **建议方案**：`e2e` job 增加 `upload-artifact`（`if: always()`），归档 `frontend/playwright-report/`、`frontend/test-results/` 与后端日志。验收：AC-E2E-11。

### Q154: 学情分析清空题库后仍启动全局聚合（2026-12-12）

- **现象**：清空题库后页面显示「请先选择题库」，两个统计请求仍会发出。没有默认题库可选时也会进入这条请求路径。
- **诊断**：[学情分析页面](../../frontend/src/pages/admin/Analysis.vue#L293) 将空筛选变成省略 `bank_id`，同时请求 `/analysis/dashboard` 和 `/analysis/bank-summary`。[后端](../../backend/app/api/v1/analysis.py#L81) 将省略题库参数解释为全局查询。页面用 `v-if="bankFilter"` 隐藏这两份结果。
- **建议方案**：无选中题库时取消旧请求、清理加载状态并跳过统计查询。选定题库后，让答题统计和题库结构分别加载。验收时检查清空和无题库两种情形均不发送统计请求，并验证一个接口延迟或失败时另一分区仍可展示。

### Q155: 组卷排行榜路由加载全局排行榜（2026-12-12）

- **现象**：直达 `/exams/:id/rankings` 时，页面请求全局排行榜汇总，选择不同组卷 ID 不会改变请求目标。
- **诊断**：[前端路由](../../frontend/src/router/index.ts#L29) 将组卷排行和全局排行映射到同一组件。[排行榜页面](../../frontend/src/pages/Rankings.vue#L99) 仅按题库构造 `/pk/rankings/summary` 请求。[组卷成绩弹窗](../../frontend/src/pages/ExamList.vue#L398) 使用独立的组卷排行接口。
- **建议方案**：组卷排行页面和成绩弹窗复用按组卷 ID 查询的逻辑。验收时用两个组卷验证直达路径的数据范围、切换时旧请求取消及接口权限。

### Q156: 排行榜部分榜单的题库范围与文档不一致（2026-12-12）

- **现象**：切换题库会改变练习题数榜和活跃度榜。需求将练习题数榜定义为全局，开发文档将活跃度榜定义为全局。
- **诊断**：[排行榜后端](../../backend/app/api/v1/rankings.py#L509) 的旧统计使用分题库答题项，事实表路径也从按题库过滤后的计数构造两榜。贡献榜的查询范围不受题库参数影响。
- **建议方案**：先核定榜单的题库范围，再同步需求、榜单标题、两条统计路径和筛选测试。贡献榜可先单独复用缓存，其他榜单按核定后的范围设计缓存键。

### Q157: 学情看板在全是白卷的范围显示零次考试（2026-12-12）

- **现象**：题库有交卷记录且全部未作答时，学情看板的考试次数显示为 0。
- **诊断**：[学情接口](../../backend/app/api/v1/analysis.py#L229) 在 `total_count` 为空时提前返回，将聚合器已算出的考试次数覆盖为 0。[对账工具](../../scripts/verify_answer_facts.py#L220) 比较底层聚合字段，未覆盖这条响应分支。
- **建议方案**：空答题范围仍返回已提交的考试次数，为旧路径和事实表路径补充纯白卷题库的接口断言。

### Q158: 个人看板切换事实表后跨库考试的分库统计可能变化（2026-12-12）

- **现象**：试卷归属 A 库且历史答题项归属 B 库时，旧路径会把这次考试纳入 A、B 两个题库的分库成绩，事实表路径依据试卷快照计入 A 库。
- **诊断**：[个人看板旧路径](../../backend/app/api/v1/users.py#L382) 先汇集每题所属题库，再将考试补入试卷所属题库。此后每个分组内的 `Attempt` 都参与考试次数和成绩统计。[事实表路径](../../backend/app/api/v1/users.py#L712) 为每次考试解析单一题库归属。
- **建议方案**：明确试卷级成绩与题目级正确率各自的归属，补充跨库题目、旧快照缺失和历史题库删除场景的逐卡片对账，通过后再切换事实表读取。

### Q152: 规则校验器单选答案误报 + 判断题口径不一致（2026-12-10，已修）

**P1 已修**：`ai_audit._list_answer_option_keys` 无条件按 `，/、/,` 拆分答案，单选分支直接要求
`len(...) == 1`，导致「选项文本本身就是『北京，上海』」这类单选被系统性误报 `ANSWER_NOT_IN_OPTIONS`，
且改 options 会让 message 内嵌的 keys 变化、被判为“新引入问题”而阻断提交。
修复：单选分支先做**整串原文匹配**（命中即合法），失败才拆分；`ANSWER_NOT_IN_OPTIONS` 的 message
**不再嵌 keys**。补正反用例：`，/、/,` 选项文本不报、真正不属于 options 仍报、多选不变。

**P2 已修**：工具描述 `answer` 对判断题写「对/错」，而存储口径是「正确/错误」，导致 `对≠正确`
被 `_changed_evidence_fields` 判为证据变更、诱发假引用要求。修复：工具描述改为「正确/错误（也接受 对/错）」；
`_changed_evidence_fields` 对 `judge` 题型先 `normalize_judge` 同义比较再判变更。

**P3 已修**：多选分隔符描述补 `,`/`，`/`、`。

### Q162: 实机反馈三项 UI 修复（2026-12-18，已修）

- **首页色块**：首页统计卡用了 6 种语义色图标底（`--primary-soft` 等）并排成 6+6 张白色卡片，视觉噪声大。修复：`Home.vue` 统计卡取消彩色图标底（统一 `--el-fill-color-light` / 次级文字色），并去掉白色卡片底/边框/阴影。
- **AI 审核候选列表无法删除**：删除入口只在详情弹窗（「删除候选」），列表操作列只有 接受/编辑后接受/驳回，列表上看不到删除入口。修复：`AdminAiReview.vue` 列表行新增「删除」按钮（仅 pending，确认后 `DELETE /ai-review/proposals/{id}` 并刷新）；补 2 项组件回归（确认调用 / 取消不调用）。
- **自由练习配置页**：`PracticeConfig.vue` 为 600px 单列；题目数量 `count-label` `white-space:nowrap` + 滑块 300px 固定，数字大时文字被卡片裁切，页面留白大。修复：容器放宽到 960px 两列网格（基础设置 / 专项过滤），滑块自适应、count-label 可换行（抽查 1,234,567 题：文字完整、无横向滚动）。
- 门禁：`pnpm run type-check` 通过；`pnpm test -- --run` 179 passed / 22 files；`git diff --check` 通过。无后端与迁移改动。

### Q161: 实机测试反馈集中修复（2026-12-16）

**练习模式**
- 「标记不确定」统一改为 **「待查」**：练习模式新增「标记待查/取消待查」按钮并接入左侧导航筛选（此前练习模式无标记入口但导航有「已标记」死筛选）。
- 修复练习模式横向滚动条（`.practice-layout` 未 `box-sizing:border-box`，max-width+padding 在窄屏溢出）。
- 修复选项换行显示不全（Element Plus `.el-radio/.el-checkbox` 默认 `white-space:nowrap;height:32px`，长选项被截断）。
- 暗色主题解析区对比度：`.theme-dark` 下解析背景改为低透明度、文字统一主文字色。

**AI 审核**
- 单条审核完成后**自动打开下一条待审**（此前关闭弹窗回列表，需反复点开）。
- 新增「接受全部待审」：按当前批次/类型/风险筛选跨页收集全部 pending，分批（≤200/批）调用批量决策。
- 新增「删除候选」：`DELETE /ai-review/proposals/<built-in function id>` 仅允许删除 pending（物理删除，citations 级联）。
- MCP 新增 `withdraw_audit_proposal` 工具：Agent 可撤回本运行中自己提交的 pending 候选。

**其他**
- 错题重练支持按题库：`POST /users/<built-in function id>/wrongs/retry?bank_id=`（此前忽略题库加载全部错题）。
- 题目去重支持 `type/tag/search` 筛选（后端 Form + 前端去重弹窗筛选条件）。
- 学情分析生成易错题题库支持**按题型阈值**（`thresholds` JSON，未列题型沿用全局 threshold）。
- 导入 AI 资料 `.doc` 支持本轮**不做**（用户决定；当前仍 `.pdf/.docx`）。

**验证**：后端 883 passed / 135 skipped / 462 subtests；前端 type-check、138 vitest、build 通过。

### Q160: 单选答案含 `，`/`、`/`,` 时前端显示被截断（2026-12-14，已修）

**现象**：线上单选题答案文本本身含逗号断句（如「北京，上海」），背题模式「正确答案」只显示逗号前的
部分，正确选项匹配也失效。

**根因（前端，非数据导入问题）**：`utils/answers.ts` 的 `answerValues` 对非 JSON 答案一律按
`/[,，]/` 拆分；`formatAnswerLines` 对单选取 `values[0]` → 只显示前半段。后端 `QuestionOut.answer`
原样返回，**Q152 只修了 AI 规则校验器，未覆盖前端解析**，因此 046 包仍存在。

**修复**：`answerValues(answer, options?)` 增加**整串原文优先**——整串等于某个选项文本时不拆分；
`formatAnswerLines` 与 `QuestionReviewDialog`、`Questions.vue` 调用处传入 `options`。多选分隔解析不受影响。
补 vitest（中文逗号/顿号/英文逗号单选项、多选拆分、普通单选回归）。

**影响面**：凡使用 `formatAnswerLines`/`answerValues` 的页面（背题、考试详情、错题重练、题库/审核列表）。
**交付**：前端改动需重建镜像并重新出包。

### Q159: 统计面板性能优化（046 基线，2026-12-14）

**已实施（不开 READS，legacy 路径收益）**：
- **WP-1 缓存失效收窄**：`invalidate_statistics_cache` 支持 `user_id`/`user_ids`/`prefixes`；
  考试过期清扫改为按被结算用户失效（此前每 30s 全清）；交卷/错题按 `user_id`；题目/题库变更按
  `prefixes=("analysis","pk/rankings","exams/rankings")`（保留 `users/dashboard`）。缓存 TTL 15→60s、
  wait 5→15s、enqueue 0.2→2s（消除冷计算 429）。Home 轮询 5s→30s。
- **WP-3 列表真分页**：`/questions` 无答案过滤时 `count()+offset/limit`；`/questions/practice`
  顺序/随机改用 SQL 排序+limit（不再拉全表 shuffle）。
- **WP-5 facts 运行时保护**：`STATISTICS_FACT_READS=true` 但 `answer_facts` 为空时**回退 legacy** 并
  记录 error（此前会静默显示 0）。升级卡新增「是否开启 READS」判定（默认保持 false）。

**查证后未实施（附原因）**：
- WP-2 第1步 `load_only`：收益有限——`answers`/`question_snapshot`（大 JSON）与 `Question.content`
  在统计/响应中都必须加载，省不掉；只省 `explanation/tags` 等小列。
- WP-2 第2步「考试按 attempt bank 下推」：会改变 legacy 的 **item bank 口径**（`record_bank_id` 以
  题目 bank 优先），与 facts 的 `bank_id_snapshot=item bank` 冲突，破坏 parity；未做。练习按
  `bank_id_snapshot` 下推同理有跨库风险，留待 facts/预聚合。
- 047 迁移：不需要（045 已覆盖；分页 count 用现有索引）。

**新增测试**：facts 空回退 legacy（学情/个人看板/排行榜/管理员看板四处）、用户 A 写不清用户 B 看板缓存。

**真实环境验证（2026-12-16）**：最新包 `5a5e7d2` 已上线真实环境，真实环境测试通过（负责人确认）；
**线上实例已成功开启 `STATISTICS_FACT_READS=true`，统计以 v2 facts 路径运行（backfill/parity 通过）**，
本文件 WP-1/WP-3 的 legacy 优化与 facts 四处回退保护均在线上生效。

**复核修复（2026-12-14 P1/P2）**：
- facts 运行时判据抽为 `statistics_facts.answer_facts_ready`，**四处读路径**（学情/个人看板/排行榜/管理员看板）
  统一覆盖；文档明确真正门禁仍是 `verify_answer_facts.py`（弱判据只防“表空静默 0”）。
- `list_questions` 真分页补 `order_by(Question.id)`（避免无序分页重复/漏行）。
- `.env.example` 同步 TTL=60 / wait=15 / enqueue=2（旧示例显式写 .env 的部署不会吃到新默认）。
- 删题/去重路径的失效前缀加 `users/dashboard`（删题影响“待复习错题数”，改题干不影响）。
- `invalidate_statistics_cache(user_ids=[])` 改为 no-op（不再退化为全清）。
- 升级卡明确：READS=false 下个人看板/列表改善明显，**学情/排行榜/管理员看板改善依赖开 READS**。

### Q153: MCP 审核结果分类粒度 + 人工直接编辑题目（2026-12-10，待决策）

**现象/核实**：
- 审核页详情只显示候选 `kind`（如「疑似问题」）与摘要，**未展示后端已返回的 `rule_issues` 细分
  code/message**，因此“问题原因没有更细分类”属实。
- 「编辑后接受」模式可编辑**候选拟改字段**（`diffRows`），但「接受」模式只读；无法对**任意题目字段**
  自由编辑并保存。若期望“人工审核直接编辑题目并保存”，当前不满足。

**已实现（2026-12-10）**：① 审核详情新增「自动校验发现的问题」表格，展示 `rule_issues` 的
`code/field/message`（按类型），不再只有候选 kind；②「编辑后接受」改为列出**全部可编辑字段**
（content/options/answer/explanation/tags），候选未给建议时以当前题目值为初值，人工可直接改题并保存；
证据字段（answer/explanation/options/content）改动仍按既有规则要求 citation，不可绕过。

**复核修复（2026-12-10，P1/P2）**：
- P1 `options`/`tags` 为 NULL 时无法提交：前端预填容器字段用 `[]`（不再空串），且**只提交实际改动字段**，
  避免 `JSON.parse('')` 抛错卡住请求。
- P2 `explanation=NULL` 假证据变更：只提交改动字段，未改的 NULL 不提交，不再触发无谓 citation。
- P2 `explanation_origin` 误标 AI：仅在解析**实际改变**时标 `ai`。
- P2 编辑载荷不落库：迁移 `046` 新增 `ai_proposal_items.applied_payload`，`decide_proposal` 写入最终应用载荷。
- P2 判断题落库漂移：`_apply_to_question` 对 `judge` 走 `normalize_judge` 归一化。
- P3 `rule_issues` 标题改为「当前题目已有的规则问题（与本候选无关）」。
- 测试：后端 judge 归一化 + explanation_origin 条件；前端 `options/tags/explanation=null` 可提交且只提交改动字段。
- **复核补修（P1）**：「只提交改动字段」曾把 agent 提案字段静默丢弃。已改为提交集合 = **agent 提案字段 ∪ 管理员改动字段**，
  只排除“既非提案、又未改动”的预填字段；补「提案 answer + 管理员改 explanation → 两者都提交」用例。

### Q151: 上线测试（044）发现的问题（2026-12-07，P0 已修，P2 登记）

**P0 已修**：
1. **MCP 路径不可用（真 bug）**：`frontend/nginx.conf` 只转发 `/api/` 与静态回退，`POST /mcp` 得到 405/HTML。已加 `location = /mcp` 转发到 `backend:8000/mcp`（`proxy_read_timeout 120s`、关闭缓冲）；管理页新增「连接方式」卡片；新增 `docs/McpClientGuide.md`（curl 三步、客户端示例、排错表）。**前端镜像与 nginx 配置烤在一起，必须重建。**
2. **令牌复制失败**：内网 HTTP 下 `navigator.clipboard` 不存在。新增 `utils/clipboard.ts`（安全上下文用 Clipboard API，否则 textarea + `execCommand` 回退），明文弹窗改只读输入框（聚焦全选）；补 vitest 覆盖回退。
3. **撤销后无法删除**：新增 `DELETE /mcp-tokens/{id}/purge`（204/404/409）。仍可用时 409 `TOKEN_STILL_ACTIVE`，已撤销/已过期才物删；审计表外键 `ON DELETE SET NULL` 且审计事件带 `token_prefix`，删除后仍可追溯。
4. **scope 不可用/映射不一致**：UI 放开 `questions:read`/`proposals:write`；后端把 `start_bank_audit`/`get_audit_status`/`finish_bank_audit` 由 level 1 提到 level 2，与 `get_audit_page` 同档（开跑—读页—收尾闭合）。
5. **统计面板慢**：新增迁移 `045`（6 组索引，PG 用 `CONCURRENTLY`）；`users.py` 的 `OR(user_id, user_id_snapshot)` 简化为 `user_id_snapshot`（017 已回填）；缓存 `invalidate_statistics_cache(user_id)` 支持细粒度（练习提交不再清空其他用户看板）；`max_entries` 256→1024、`max_concurrent` 2→8。
6. **文档漂移**：`.env.example` 的 `MCP_ENABLED` 注释改为“已落地”。

**进度说明（2026-12-07 复核）**：本轮只解决**个人看板（最高频）+ 按时间排序 + 错题本索引 + 缓存不互相清空**；
`_collect_statistics`（学情分析）、`_load_history`（排行榜）、管理员看板仍全量加载历史 JSON 在 Python 聚合，
"各类面板都慢"里的全局面板仍会慢。方向正确但不要理解为已全面优化。

**P2 登记（未做，避免深重构即将被 facts 取代的 legacy 路径）**：legacy 题库作用域下推 SQL、`load_only` 只取必要列、错题本下推、题目列表真分页、`/about` 降频。若先开启 `STATISTICS_FACT_READS=true`，这些可跳过。

**历史重写通告（2026-12-07）**：误提交的 245 MB 离线包已从历史移除并重建仓库；所有 clone 需
`git fetch --force --prune` + `git reset --hard origin/feature/ai-foundation`（或重新 clone），
旧 clone 不得直接 push。

**验收结论（proposals:write）**：UI 已放开最高档 scope，但 AC-AI-21~28 仍为「判定暂缓」；
本轮不改变该判定，建议按「仅限试运行、可随时回收」标注，避免默认放行。

**注意**：`045` 改变迁移 head，且 nginx 配置在前端镜像内，**必须重新出包再升级**，不能只替换源码。

### Q148: Q147 备份/恢复审计发现的缺陷（2026-11-27 审计，修复中）

**P1（已修）**：
1. 保留清理会删掉正要恢复的备份 → `prune_backups` 增加 `protect` 排除恢复目标。
2. 恢复中途进程被杀留下半恢复库并对外服务 → 恢复开始落盘 `.restore-in-progress.json` 标记，启动检测到即 **fail-stop 不自动迁移**，需人工确认清理。
3. 维护模式管不到 AI worker → worker 挂载备份卷并检查恢复标记，恢复期间暂停轮询。
4. A2 派生幂等键无时间维度 → 派生键加入 60s 时间桶（前端带 `event_id` 不受影响）。

5. **复审补修（2026-11-27）**：调整顺序后「pre-restore 备份失败」会把全站锁在维护模式并残留标记。已修：数据库尚未改动（`restore_backup` 之前）的任何失败都退出维护、清除标记，并提示「恢复未开始：未改动数据库」；新增对应测试。

**P2（已修/处理）**：恢复顺序改为「先维护模式再 pre-restore 备份」；同 from→to 已有备份时复用（避免重启循环反复全量 dump）；`pg_dump/psql` 主版本必须为 16（启动/备份/恢复前校验）；恢复前校验 sha256；备份文件名加微秒防同秒覆盖；`main.py`/`db_backup.py` 注释与 16 客户端一致；恢复期间轮询遇认证 DB 异常返回 503 且前端继续轮询。

**P3（登记未修）**：新测试以 mock 为主，真实二进制由人工演练覆盖；仅当**回退也失败**时保留标记供人工确认；备份阶段失败（库未改动）会退出维护并清标记；此外 `fsync` 后写标记，防宿主断电丢标记；前端正确项高亮等见 Q149。

**真实复验（2026-11-27，修复后）**：014 → 启动自动备份（文件名带微秒 `20261127-102322-886802`）→ 迁移 044，用户保留；页面恢复该备份 → pre-restore 备份 → 重置 schema → 回放 → 自动重迁 044，最终 `alembic=044`、用户保留、恢复标记已清理。

### Q149: 统计口径 A 类遗留（2026-11-27 审计，已修）

- **A1 回归**：`normalize_judge` 的假值集合缺 `X/x`（旧导入逻辑会转“错误”），已补 `X`。
- **A1 漏改**：`analysis.py::_compute_bank_summary` 的 judge 分支仍硬编码子集，已改用 `normalize_judge`。
- **SQL/Python 不对称**：练习筛选 SQL 侧无 `TRIM`，已改为 `upper(trim(answer))`。
- **B1 在线路径**：考试提交调用 `build_answer_facts` 未传事件级题库，已补 `bank_id/bank_name`。
- **A2 改为显式契约**：缺 `event_id` 直接返回 400（不再猜测幂等键）；带 `event_id` 的重复提交仍幂等。

**P3 已修（2026-11-27 补）**：`AttemptDetail.vue` / `ExamDetail.vue` 的判断题正确项高亮改用前端 `normalizeJudge`（与后端同义集合一致）；`ExamDetail.vue` 未作答显示中性「未作答」（不再标红）；`exams.py` 的 `total` 兜底改为 `is not None`（与 `attempts.py` 对称）；A4 legacy 版分库错题数补测试断言。

### Q150: 发布/CI/文档遗留（2026-11-27 审计）（已关闭）

**已修**：
- `scripts/release.ps1` 增加 `-ExpectRevision` 起点白名单（与 bash 侧一致），并把 `Write-Error` 改为 `Write-Host` + `exit 2`（避免 `$ErrorActionPreference=Stop` 抢先以退出码 1 终止）。
- `scripts/release.sh` 的 `--expect-revision` 缺值时改为明确报错并 `exit 2`（此前 `set -u` 退出码为 1）。
- compose frontend build args 声明 `NPM_REGISTRY`，正规出包路径可传入。
- `docs/DEVELOPMENT.md`：B1-B5 口径改为“已处理”，E2E_PORT 改为 5317，恢复预防命令补 `--force-recreate`。

**已修（2026-11-27 补）**：运维文档补充容器/镜像名前缀说明（以 `docker compose ps -q` / `config --images` 动态获取）；`DEVELOPMENT.md` 补两个依赖升级提交（53cd5fd / 7a309e8）的记录与容器名说明。

### Q147: 数据库升级与页面化恢复（启动前自动备份 + 管理界面一键恢复，2026-11-27 实施）（已关闭）

**背景**：线上库可能停在 `014`，而 014→044 升级过去依赖命令行 `release.sh`（预检/备份/对账/流量门禁）或"换镜像重启后的自动迁移"（无备份无回退）。运营希望**不需要额外命令行**，且升级失败可恢复。

**当前实现以 Q148 为准**（Q147 正文记录的是首版）：`postgresql-client-16`（不是 17）、恢复流程为「先进入维护模式再 pre-restore 备份」、`record-practice-attempt` 缺 `event_id` 返回 400、以及复审的 `touched`/`on_touch` 等修复都在 Q148。R11-S3 的 S3-1 副本升级/恢复演练可直接复用本功能的自动备份与页面恢复。

**已实施**：
- **启动前自动备份（fail-stop）**：`app/main.py` 的 lifespan 改为 `_prepare_database_on_startup()`：
  - 空库（无 `alembic_version`）→ 直接迁移到 head；
  - 已是 head → 不动；
  - 落后于 head 且有数据 → **先用 `pg_dump` 备份（plain SQL、校验非空+完成标记+磁盘空间），成功后才 `alembic upgrade head`**；
  - 备份失败 → **不迁移、启动失败**（没有回退点就不动库）；
  - 开关 `AUTO_BACKUP_BEFORE_MIGRATION`（默认 true）、保留份数 `DB_BACKUP_KEEP`（默认 5）。
- **备份卷**：`db_backups`（宿主可见，与 `pgdata` 分开），backend 挂载 `DB_BACKUP_DIR`（默认 `/data/db_backups`）。
- **镜像**：`backend/Dockerfile` 安装 `postgresql-client`（Debian trixie 自带的 17.12，`pg_dump/psql` 版本 ≥ 服务端 16 即可）。
- **管理页面**：`/admin/database`（`AdminDatabase.vue` + 菜单「数据库维护」）：
  - 状态卡片：当前库版本 / 目标版本 / 是否需升级 / 维护模式；
  - 备份列表：时间、大小、来源（pre-migration / pre-restore）、版本 from→to、完整性校验；
  - **一键恢复**：选择备份 → 输入确认词「恢复」→ 后台任务执行，页面轮询**真实阶段进度**。
- **恢复编排**（`app/services/db_restore.py`）：先在后台备份**当前**库（`pre-restore-*`）→ 进入**维护模式**（非白名单请求 503）→ `engine.dispose()` → `psql` 回放备份 → **自动 `alembic upgrade head`**（恢复的旧版本数据升回当前版本）→ 校验最终版本 → 退出维护；失败则自动回退到 `pre-restore` 备份，回退也失败则**保持维护模式**并报错。
- **API**（`app/api/v1/admin_database.py`，均需管理员）：`GET /admin/database/status`、`GET /admin/database/backups`、`POST /admin/database/restore`（202，异步）、`GET /admin/database/restore/{task_id}`、`GET /admin/database/restore`。
- **维护模式白名单**：登录/刷新、`/admin/database/*`、健康检查、release-identity；其 503。

**边界（必须知道）**：
1. **换 pgvector db 镜像仍需命令行一次**：`032` 无条件 `CREATE EXTENSION vector`，stock 官方镜像会在迁移时报错；页面与启动逻辑都无法替代换镜像。若 db 仍是 stock：启动时的迁移会失败，但**此时 pre-migration 备份已生成**，可恢复回 014。
2. **恢复 = 数据回退 + 自动重迁**，不能用于降级程序版本（代码与库版本必须匹配）。
3. 恢复期间服务不可用（维护模式），耗时随库大小；任务进度为真实阶段值，非假进度。
4. 备份为明文 SQL（含业务数据），文件 600、目录 700，需控制宿主访问权限与磁盘容量。

**实测（真实 PG16 + 镜像内 pg_dump/psql，2026-11-27）**：
- 启动：库 014 → 自动备份 `pre-migration-014-to-044-*.sql`（32KB，权限 600）→ 迁移 044，用户数据保留；
- 恢复：`pre-migration` 014 备份 → 自动 `pre-restore` 044 备份 → 重置 public schema → 回放 → 自动重迁 044，最终 `alembic=044`、数据保留；
- **过程中修复两个真实缺陷**（mock 测试覆盖不到）：
  1. **pg 客户端必须与 16 服务端一致**：`pg_dump 17` 会把 PG17 专属的 `SET transaction_timeout` 写进 dump，回放到 16 服务端直接报 `unrecognized configuration parameter`。Dockerfile 改为从 PGDG 安装 `postgresql-client-16`（Debian trixie 默认只有 17）。
  2. **恢复前必须重置 public schema**：`pg_dump --clean` 只删 dump 内(旧版本)对象，当前库(新版本)新增的表仍引用 `users_pkey`，`DROP TABLE` 因依赖失败。恢复流程改为先终止其它会话 + `DROP SCHEMA public CASCADE; CREATE SCHEMA public`，再回放。

**测试**：`tests/test_admin_database.py`（23 项，mock pg_dump/psql/alembic）：备份完整性/清理/路径穿越/保留、启动迁移的四种分支（空库/已head/落后先备份/备份失败 fail-stop）、维护模式白名单、恢复 API 确认词/404/409、恢复任务成功/失败回退/双失败保持维护。
门禁：后端 `pytest -q` **843 passed / 135 skipped / 447 subtests**；`unittest` 972 OK（默认与 facts 矩阵）；`ruff`、`compileall` 通过；前端 `type-check`/`build` 通过、`vitest 129 passed`。

### Q146: 统计/数据口径审计发现的问题（2026-11-26，A1-A8 已修）（已关闭）

**来源**：应"检查项目内有无逻辑 bug，尤其数据口径与统计口径"的独立审计。审计方式：静态代码阅读 + 用项目自带 parity 验证器（`scripts/verify_answer_facts.py`）在临时隔离库上跑完整矩阵（2 题库、5 次考试含 2 白卷、2 次练习、删除题库、跨库、改名、匿名）。**主路径结论：legacy 直查 vs answer_facts 两套实现 `analysis/rankings/admin-dashboard/user-dashboard` 四类卡片 × 全局+3 题库作用域 0 差异**，主口径自洽。以下为边界/缺陷项。

**已修复（2026-11-26）**：

- **A1 判断题判分归一化覆盖不全**：原判分只认 `正确/对/√/T`↔`错误/错/×/F`，导入只转 `√/×`，筛选又是另一套（漏 `T/F`）。题库若用 `TRUE/FALSE/是/否/1/0` 会判错。→ 在 `answers.py` 建立唯一 `normalize_judge()`（`JUDGE_TRUE_VALUES/JUDGE_FALSE_VALUES`，涵盖 正确/对/√/✓/✔/T/TRUE/是/Y/YES/1 与 错误/错/×/✗/✘/F/FALSE/否/N/NO/0，bool 兼容）；判分 `normalize_answer`、导入 `questions._normalize_answer`、题目筛选 `questions._matches_answer_filters`、练习筛选 `practice_sessions` 的 SQL 条件全部复用。
- **A2 免费练习无 `event_id` 时非幂等**：无 event_id 时重试会重复写 PracticeAttempt、重复 `Wrong.wrong_count+1`、重复计分母。→ `_record_practice_attempt` 在缺 event_id 时用「用户+题库+规范化答题集」派生确定性幂等键 `auto-<sha256>`，重复提交命中同一行。
- **A3 管理看板活跃榜把白卷作者计入**：`activity_map` 对 `len(items)==0` 也建行，违反"activity 只由已答项定义"。→ 循环跳过无已答项的 record。
- **A5 详情页"总分"兜底用得分而非满分**：`Attempt.total_score IS NULL` 时 `attempts.py` 用 `sum(item.score)`（得分），而 `exams.py` 用 `sum(max_score)`（满分）。→ 统一为满分。
- **A6 个人看板遇 NULL 时间戳 500**：`users.py` `score_history` 的 `.isoformat()` 无空值保护。→ 加 `if x else None`。
- **A7 练习提交分母含空答案**：`total_count=len(body.answers)` 含空串项，与 `answer_present` 排除未答不一致。→ 改为只计有答案项。
- **A8 交卷详情把"未作答"显示为"错误"**：前端 `AttemptDetail.vue` 用 `correct` 判色。→ 增加 `hasAnswered()`，未作答显示中性"未作答"，导航也区分。

**已实施（A4，按"甲"定义，2026-11-26）**：个人看板"错题数"改为"当前待复习错题"= `Wrong` 表 `mastered=false` 且题目仍存在的 distinct 题数，与错题本、可重练三处同源：掌握后下降；经错题重练 / 记录错题产生但无答题事件的错题也计入；题目已删除的不计。legacy 与 facts 两版统一走新增 `users._pending_wrong_counts()`，parity 复核 0 差异（临时库 seed+backfill+verify：match、4 scope）。

**B 类（切 `STATISTICS_FACT_READS=true` 前的 parity 缺陷）处理（2026-11-26）**：
- **B1 已修**：`build_answer_facts` 的 `bank_id_snapshot`/`bank_name_snapshot` 在 item 显式 `None` 时回退事件级 bank（不再被 `dict.get` 默认值覆盖）；backfill 的 `_attempt_facts` 传 `bank_id_snapshot`，`_practice_facts` 按 legacy 顺序（live `bank_id` 优先、再 snapshot）。
- **B2 已修**：`statistics_facts` 的考试数只在「Attempt 行缺失的孤儿 fact」时才按题目 bank 兜底（`NOT EXISTS Attempt`）；有 Attempt 行一律按 attempt 级归属，避免跨库组卷按题目 bank 误算。
- **B4 已修**：`build_answer_facts` 缺 `correct` 时用 `history.item_correct` 重判（与 backfill 一致），明示布尔优先——不再把缺字段的答对题记成错误。
- **B5 部分**：facts 版 `banks` 改为按 `(sort_order, bank_id)` 排序（与 legacy 一致）；「无题库白卷卡 / 缺 `type` 历史项 / `score_history` 仅 20 题库上限」属已知边界（触发于旧异常数据或 >20 题库），影响小，暂不改动以免破坏性能与既有契约。
- **B3 以门禁处理**：题库使用量残差只覆盖 `bank` 为 NULL 的事件；**开启 facts 读前必须保证回填 100% 且 `verify_answer_facts` 0 差异**，否则「有 bank 但 facts 缺失」的源会在 facts 下漏计（属运维前提，非代码默认路径）。
- 回归：`test_answer_facts` 增加 B1/B4 用例、`test_statistics_regressions` 增加 B2 用例；parity 临时库 seed+backfill+verify **match、0 差异、4 scope**。

**回归**：新增 `tests/test_answers.py::JudgeAnswerNormalizationTests`（A1）、`tests/test_statistics_regressions.py`（A2/A3/A5/A6/A7）。门禁：后端 `pytest -q` **813 passed / 135 skipped / 433 subtests**；`ruff`/`compileall` 通过；前端 `type-check` 通过、`vitest 129 passed`。

### Q145: `release.sh` 不转发 `--expect-revision`，非 014 起点实例无法使用发布车道（P3，2026-10-23）

**现象**：`release_check --phase database` 的起点预检默认只接受 Alembic `014`（`DEFAULT_EXPECTED_START_REVISION = "014"`），虽然它自身支持 `--expect-revision`，但 `release.sh` / `release.ps1` 没有该参数、也不做透传。因此非 `014` 起点的实例（例如本机预发布实例当前的 `030`）会在预检处被拒，且无法通过合法参数放行。

**诊断**：该车道是按文档化的「线上起点 014 → head」设计的（`release_check.py` docstring 与 R11 计划一致），对线上 014 实例是正确的强校验；本机 `030` 实例属于另一条口径，不能直接复用同一入口。这不是缺陷性放行，而是缺少显式的起点声明通道。

**建议方案**：`release.sh` / `release.ps1` 增加 `--expect-revision <rev>` 透传给 `release_check`；**默认仍为 `014`**，显式传入时要求与库内实际版本精确一致（不一致照旧拒绝），并补「显式 030 起点通过 / 不一致被拒」用例。禁止为了绕开预检而放宽默认值。内网升级线路图见 [内网升级实操线路图](../runbooks/IntranetUpgradeRunbook20261023.md) §9.2。

**整改（2026-10-23 提出 / 2026-11-26 实施）**：
- `release.sh` / `release.ps1` 新增 `--expect-revision` / `-ExpectRevision`，**默认仍为 `014`**，
  透传给 `release_check --phase database --expect-revision`。真正的比对仍由 `release_check` 的 precheck
  完成：与库内实际版本不一致照样拒绝（未放宽任何校验）。
- `release.sh` 对起点做字符白名单校验（`^[0-9A-Za-z_.]+$`），空值或注入型输入在启动前 `exit 2`。
- 用例新增 4 项：两平台静态 pin（`--expect-revision` 存在且默认 `014`）、动态透传 `030`、
  默认透传 `014`、可疑输入在停机前被拒（`exit 2`）。
- 门禁：`test_release_runner.py` **76 passed / 8 skipped / 56 subtests**；默认 `pytest -q`
  **803 passed / 135 skipped / 223 subtests**；`ruff` / `compileall` 通过。
- 用途：本机预发布实例（`030`）等非 `014` 起点实例可用 `--expect-revision 030` 走同一发布车道；
  线路图 §9.2「已知边界 1」随之解除。

### Q144: 离线交付整合为两镜像包（项目单镜像 + pgvector PostgreSQL 镜像）（P3/改进，下一版，2026-10-23）

**背景**：当前离线包为 4 个制品（backend / frontend / postgres-pgvector / source），导入与核对步骤偏多。目标形态是**两个镜像包**：
① 一个项目镜像（后端 + 前端 `dist` + 源码 + 发布脚本，FastAPI 同时提供 API 与 SPA 静态资源）；
② 一个 PostgreSQL 镜像（含 pgvector）。离线只 `docker load` 两个 tar，不含任何数据库数据，不需要现场 build/pull。

**约束**：
- **PostgreSQL 包不能用 stock 官方镜像**：迁移 `032` 无条件执行 `CREATE EXTENSION vector`，AI 开关全关也会执行；stock `postgres:16-alpine` 会在 032 失败（Q135 已实测）。必须使用同底座的 pgvector 等效镜像 `epcs-postgres-pgvector:16-alpine-0.8.6`（官方 Alpine 底座 + pgvector 0.8.6），保持 musl/排序语义不变。
- 前端 `baseURL` 为相对 `/api/v1`，单进程由 FastAPI 托管 SPA 可行；nginx 的 10MB 413 只是镜像后端 `UPLOAD_MAX_BYTES` 行为。
- `worker` 与 `release-check` 复用同一项目镜像，只换入口命令。

**设计**：
- 新多阶段 Dockerfile（node 构建前端 → python 运行时），FastAPI 在 `/api/v1`、`/mcp`、`/health` 之外对 GET 回退 `index.html`；源码烘进镜像，不再单独发 source 包。
- Compose 服务收敛为 `app`、`worker`（同镜像不同 command）、`db`；`release-check` 用 `compose run --rm app`。
- manifest 升 **Schema v3**：两个制品（`exam-app.tar`、`postgres-pgvector-16-alpine.tar`）、两个镜像身份（app + database）；出包/演练/发布入口同步改为两镜像核验。

**计划**：当前候选（`4bdb4db`，Schema v2 三镜像 + source）先完成冻结、真包与目标机终验后上线；**下一版**实施本项，届时重做发布链、包级演练与终验。本项不阻塞当前上线测试。

### Q143: Bash 发布入口吞掉有可解析配置输出的渲染失败码（P2，2026-10-23）（已关闭）

**现象**：隔离注入 `docker compose config` 先输出真实完整 JSON、再退出 17。exporter rc 1 且未保存；真实 `release.sh --phase all` 在假 Docker 夹具下却 rc 0，继续停机、数据库阶段与开放前端命令。未观测真实 Compose 自然产生该组合，未实际上线故障。

**诊断**：`release.sh:200` 的 Compose/Python 管道末尾 `|| true` 吞掉失败状态，随后只看解析出的镜像是否非空；已有 stdout 仍能给出非空 image，导致拒绝门控失效。Q142 的正常配置解析已通过，该问题单列 P2。

见 [本轮报告](AiFoundationFixVerification2de2705_20261023.md) §3。

**整改（2026-10-23）**：
- `release.sh` 不再把 `docker compose config` 与 Python 解析放进同一条管道后 `|| true`：
  先独立捕获原始 JSON 并**显式检查渲染命令退出码**，失败立即 `exit 3`；成功后单独解析
  `services.db.image`，解析失败/为空同样拒绝。`export-images.sh` 原本已是该结构，保持不变。
- 用例新增 2 条：runner 与 exporter 各一条「完整 JSON + 渲染 rc 17」，断言在停机/备份之前失败、
  不进入数据库阶段、不执行 `docker save`。
- 门禁：`pytest -q tests/test_release_runner.py` **72 passed / 8 skipped / 54 subtests**；
  默认 **799 passed / 135 skipped / 221 subtests**；AI 真库 **911 passed / 23 skipped / 266 subtests**。



### Q139: 正式答案规范化不幂等，三条审批路径可无引用改错答案（P1，2026-10-22）（已关闭）

**现象**：正式单选 options=["B","C","A"]、answer="A"；无引用 format_fix 的 validate/暂存均为 answer=A，普通与批量接受却写成 C；tags 候选 accept_edited 提交与原值相同的 answer=A，同样写 C。三路真库均 accepted、候选/正式 citation 为 0，学生提交选项正文 A 判错。

**诊断**：`_formal_answer` 将合法选项原文中的字母优先当位置键，`formal_choice_payload` 内部重复转换，审批再次调用后值漂移。审批先对原 after 检查证据变更，后在 `_apply_to_question` 生成另一份值写库，未对实际最终答案重判 citation。原 Q136 北京/上海反例已通过，但整体契约未收口。

**建议方案**：正式形态幂等且保持答案含义；先计算唯一最终载荷，再统一用于证据/引用/规则检查和写库。补字母正文乱序、dict 原键映射、多选及三审批路径消费链回归；无引用实际改答案必须拒绝、零写入。完整输入/输出见 [整改复核报告](AiFoundationMainlineFixReview20261022.md) §2，台账 §3.80。

**整改（2026-10-22）**：
- `_formal_answer()` 改为**原文优先且幂等**：答案已等于某个选项原文时原样返回，字母只在原文匹配失败后才按键解析；
  选项 dict → list 时用新增的 `_option_items()` 保留**原始键**（非 A 起始/不连续键也按原键映射，不再按新下标猜）。
- `formal_choice_payload()` 只做**一次**转换（不再 `formalize_after` + `_formal_answer` 连转两次）。
- `decide_proposal()` 在证据差异判定、引用主题、规则复核与实际写入**之前**先算出唯一最终载荷，
  后续全部使用它；批量模式下规范化失败折算为单项失败。预览/暂存/写入因此一致（此前检查 A、写入 C）。
- 用例新增 6 项：规范化幂等（乱序字母正文）、无引用 no-op 普通接受、accept_edited、批量接受、
  真正改答案无引用必须拒绝、dict 非连续键映射。真库 11 项复核（普通/编辑后/批量 + 判分 + 零写入）全 PASS。
- 门禁：默认 `pytest -q` **775 passed / 135 skipped / 210 subtests**；真库复核脚本 11/11。

**独立复核（2026-10-23，f220685）**：Q139 单选普通/编辑后/批量接受均保留 A、零引用且判分 true；多选分支与写入再次转换仍有缺陷，另记 Q141，整体正式契约未签收。

### Q140: 离线出包仍固定导出原版 PostgreSQL，缺少新 Compose 的 pgvector 镜像（P1，2026-10-22）

**现象**：Compose 已默认引用 `epcs-postgres-pgvector:16-alpine-0.8.6`，但 `export-images.sh:169` 与 `export-images.ps1:127` 仍导出 `postgres:16-alpine`；按当前脚本重出包，离线目标机仍无法从包中加载新数据库镜像。复用原运行库容器又不能满足 032 的 vector 前置。

**诊断**：出包、Schema v1 固定制品集合和包级演练未同步数据库依赖；包级演练只加载应用镜像并运行 release-check `--help`，不启动数据库。构建镜像的 build.sh 没有把它纳入正式交付包。本轮静态对照确认，未实际出包或在生产故障注入。

**建议方案**：两平台按最终 Compose/发布配置交付数据库镜像，绑定其身份与 tar 摘要，联动 manifest/校验/加载与发布步骤；保持缺失/未知制品拒绝。独立无预装镜像环境仅用包内制品、禁止 build/pull 验证 vector、全关迁移和用户保留。见 [整改复核报告](AiFoundationMainlineFixReview20261022.md) §2。

**整改（2026-10-22，代码/脚本/文档侧；未重出真实包）**：
- **Schema v2**：`scripts/verify_release_manifest.py` 升到 `SCHEMA_VERSION=2`，必填
  `database_image` + `database_image_id`，固定制品集合改为
  `postgres-pgvector-16-alpine.tar`（旧 `postgres-16-alpine.tar`、缺失/未知制品仍拒绝）；stdout
  身份 JSON 增加 `database_image`/`database_image_id`。
- **两平台出包**：`export-images.sh` / `.ps1` 从 `POSTGRES_IMAGE` 取数据库镜像（缺省
  `epcs-postgres-pgvector:16-alpine-0.8.6`），先 `docker image inspect` 校验存在（缺失时提示
  `bash docker/pgvector-pg16-alpine/build.sh`），save 到 `postgres-pgvector-16-alpine.tar`，并在
  manifest 写 `database_image`/`database_image_id`。
- **包级演练/发布入口**：`verify_release_package.sh` / `.ps1` 读取并加载三个 tar，逐一核对镜像 ID
  与 manifest；`release.sh`/`.ps1` 原本无数据库制品假设，流程语义不变，仅同步 Schema v2 注释。
- **测试**：`backend/tests/test_release_runner.py` 更新制品集合与 v2 夹具，新增缺
  `database_image`/非法 ID、缺数据库 tar、旧 tar 被拒、出包缺镜像与 `POSTGRES_IMAGE` 覆盖等用例；
  实测 `pytest -q tests/test_release_runner.py` **62 passed / 8 skipped / 54 subtests passed**，
  `ruff check app tests ../scripts` 通过。仍未在 Windows 实跑 `.ps1`，也未重出真实离线包或在无预装
  镜像的目标机做 vector/迁移验收——该终验仍需在发布前完成。

**独立复核（2026-10-23，f220685）**：Q140 v2 三镜像导出/load 与身份字段指定整改已落实，发布测试 62 passed / 8 skipped / 54 subtests；最终 Compose/发布入口的数据库身份仍未绑定，另记 Q142。真实包未重出，不能以测试夹具的 v2 包替代离线终验。

### Q135: 生产 Compose 未接入 pgvector 底座，AI 全关仍会在迁移 032 阻断启动（P1，主线准入前置，2026-10-22）

**现象**：生产 Compose 的 db 镜像仍为 `postgres:16-alpine`，后端启动无条件 upgrade head。独立同款 Alpine 测试库预置 030 后，三个 AI 开关全 false 升到候选 044，032 的 CREATE EXTENSION vector 报 `extension "vector" is not available`，事务回滚保留 030。并未对生产执行此操作。

**诊断**：032/033 要求底座含 pgvector，而既有选型的 Alpine 等效镜像尚未接入生产 Compose。迁移注释早已声明该前置，属于已有部署接线未完成，本轮准入实测确认；不是最近 CI 提交新引入，也不代表 AI 已融入生产。CI 的 Debian pgvector 测试成功不能背书生产默认 Alpine。

**建议方案**：按已验证选型将固定身份的 Alpine 等效 pgvector 镜像与 Compose/离线交付/迁移同批接线，先换满足扩展前置的兼容底座再迁移；在副本验证 030 或实际线上起点到 044 的全关启动及恢复。勿直接将原 musl 数据卷换到 Debian 底座，既有排序语义风险仍有效。见 [准入审查报告](AiFoundationMainlineReadinessReview20261022.md) §2。

**整改（2026-10-22）**：`docker-compose.yml` 的 `db` 换成与生产同底座的
`epcs-postgres-pgvector:16-alpine-0.8.6`（可由 `docker/pgvector-pg16-alpine/build.sh`
离线构建，`POSTGRES_IMAGE` 可覆盖）。验证：① 生产库逻辑副本（`pg_dump`/restore，
起点 `030`、1 用户、0 题）在新镜像上升级到 `044`，`vector 0.8.6`，用户数据保留；
② 空库 + 三个 AI 开关全关升级同样到 `044`。CI 在 repository job 增加静态断言：compose 必须引用 `epcs-postgres-pgvector`、
不得回退到 `postgres:16-alpine`；镜像构建 + 空库全关迁移验证放在发布期执行
（self-hosted runner 下载 Alpine 包过慢，不适合每次 CI 跑）。
**未部署**：生产运行库未迁移、容器未重建，正式升级仍走发布流程。

**独立复核（2026-10-22，e180438）**：Q135 的 Compose 接线与独立 Alpine 迁移指定路径通过：030 + 1 夹具用户、空库，两路全关均为 044 / vector 0.8.6；本轮不是重新取得生产逻辑副本。离线出包链仍缺镜像，另记 Q140，不将本机已有镜像等同完整交付。

### Q136: AI 选择题正式写入缺少规范化，字母答案判错、dict 选项读取 500（P1，2026-10-22）（已关闭）

**现象**：独立真库题目 options=[北京,上海]、answer=上海，候选携带真实相关原文修正为 answer=A，validate=true、staged=1、accept 成功；正式 answer 原样为 A，学生提交北京经主系统判分函数得到 false。另一候选提交 dict options={A:北京,B:上海}，同样接受并原样落库；QuestionOut 的 list 校验失败，实际题目 FastAPI ASGI GET 返回 500。夹具结束后清理，未触碰业务库。

**诊断**：规则/schema 允许字母答案与 dict/list 选项，映射仅在校验视图；`ai_review._apply_to_question` 对 after 直接 setattr。主系统要求 options 文本数组，单选答案选项原文、多选答案原文 JSON 数组；AI 写入未复用普通题目 CRUD 的规范化校验。相关性、摘录存真与引用时效不检查这一消费契约。部分直写逻辑此前已存在，本轮在双形态契约与主线准入复核中确认。

**建议方案**：提交和审批（含编辑后接受）共用最终选择题规范化流程；字母转换为原文，dict 按明确键序转正式 list 或在入口拒绝，复用正常题目 CRUD 校验；before/after 与正式落库语义一致。补单/多选、字母/文本、dict/list 的提交→接受→读取→学生判分回归；不要仅放宽 QuestionOut 类型掩盖前端和判分契约。见 [准入审查报告](AiFoundationMainlineReadinessReview20261022.md) §2。

**整改（2026-10-22）**：新增 `ai_audit.formalize_after()` / `formal_choice_payload()`，
复用主系统 `answers.validate_choice_options` / `validate_choice_answer` 作为唯一正式契约。
提交侧 `_validate_item` 在暂存前规范化：选项字母 → 选项原文、多选 → 选项原文的 JSON
数组、dict 选项按键序 → 文本数组；`validate` 响应回显规范化后的 `after`；无法表示成
正式数据时报 `AFTER_FORMAL_CONTRACT_VIOLATION`（同时保留规则层定位）且零写入。审批侧
`_apply_to_question` 对 `accept` 与 `accept_edited` 再规范化一次（覆盖历史暂存行）。
`_changed_evidence_fields` 按正式形态比较 options，dict/list 仅形态差异不再凭空要求
citation。新增 5 项端到端用例（单选字母、dict 选项、多选字母、accept_edited、不可表示
零写入），断言落库后的 options/answer、`is_correct_answer` 判分与 `QuestionOut` 读取。
门禁：默认 `pytest -q` **769 passed / 135 skipped / 210 subtests**；AI 真库车道
**881 passed / 23 skipped / 255 subtests**；`unittest` 900 项 OK；`ruff` / `compileall`
通过；`alembic heads` 唯一 `044 (head)`。无新迁移。

**独立复核（2026-10-22，e180438）**：上轮 list+字母和 dict 两反例已通过：正式存储为文本数组/北京，实际 GET 200，学生北京判 true。新边界发现 Q139：正文为乱序字母时重复规范化会让三审批路径无引用改错答案，因此 Q136 原样例通过不代表正式选择题整体签收。详见整改复核报告。

### Q137: host CI 使用固定数据库容器名与端口，并发任务可能互删数据库（P2，2026-10-22）

**现象**：backend facts 两个矩阵项及不同 workflow run 共用 ci-pg-backend 与宿主 5432，开始/always 清理都无归属判断地 docker rm -f；integration 的 ci-pg-integration/5433 同类。共享 Docker daemon 时一旦重叠会互删对方数据库。当前 runner 容量未读取，若容量 1 则可能暂时不触发；本轮未在实际 CI 故障注入。

**诊断**：工作流把 GitHub 独立 VM 假设带入 host runner 适配；无 run/attempt/matrix 资源身份、动态端口或 concurrency 约束。静态确认的条件性风险，不将其写为已发生的 CI 事故。

**建议方案**：容器名按 run/attempt/matrix 唯一、端口动态且仅回环、只清理本 job 资源；或实施覆盖矩阵与跨 run 的整体串行。仅 max-parallel=1 不能防跨 workflow run 交叉清理。见 [准入审查报告](AiFoundationMainlineReadinessReview20261022.md) §2。

**整改（2026-10-22）**：backend（含 facts 双矩阵）、postgres-integration、ai-postgres 三个 job 的数据库容器名改为 `ci-pg-<用途>-$(date +%s)-$$-$RANDOM`，
宿主端口改为 `-p 127.0.0.1::5432` 动态分配，`DATABASE_URL` 由启动步骤写入
`$GITHUB_ENV`，清理只用本 job 的 `$CI_PG_NAME`。多个 run 重叠时不再互删数据库或抢端口。
未引入 concurrency 串行约束（按 job 唯一资源已消除互删条件）。

### Q138: CI 未显式启用 AI_TEST_DATABASE_URL，AI PostgreSQL 车道仍默认跳过（P2，2026-10-22）

**现象**：workflow 无 AI_TEST_DATABASE_URL 声明，已有默认记录 764 passed/135 skipped；本轮另建符合 guard 的 AI 库并启用后为 876 passed/23 skipped，多执行 112 项。引用/审批并发、资料刷新等真库用例没有对应的持续 CI 保护。

**诊断**：现有 DATABASE_URL 为主系统 CI 库，不满足 AI guard 的精确库名和显式启用条件；workflow 迁移步骤还位于 pytest 之后，不能只补一个变量就认为真库车道已就绪。上述为仓库配置与实测覆盖差异，不声称已经读取 Gitea 最新 run 全量日志。

**建议方案**：增加独立 AI PostgreSQL job/步骤，使用回环、精确 exam_system_ai_test 库名与独立资源，先 upgrade head 后注入 AI_TEST_DATABASE_URL 执行真库及全量回归，记录并约束这些车道的 skip 数。见 [准入审查报告](AiFoundationMainlineReadinessReview20261022.md) §2。

**整改（2026-10-22）**：新增 `ai-postgres` job：独立实例、库名精确
`exam_system_ai_test`（回环）、先 `alembic upgrade head` 迁移主库与 AI 库，再注入
`AI_TEST_DATABASE_URL` 跑 `pytest -q`。实测 **881 passed / 23 skipped / 255 subtests**
（默认车道 135 skipped，真库车道多执行 112 项 AI 用例 + 本轮新增 5 项）。skip 基线
从此可对照：默认 135、真库 23。

### Q133: MCP 工具契约仍有自描述缺口，Agent 需跨工具反推（P2，新增，2026-10-21）

**现象**：仿真题库端到端实测中，外部 Agent **仅凭 `tools/list` 的 `inputSchema`** 完成 32 次调用、**零 `INVALID_INPUT`**（Q126 的提交契约修复有效），但仍记录 15 条歧义（完整清单见 [仿真实测报告](AiFoundationMcpSimulation20261021.md) §8），其中实质项：

1. `validate_question_candidate` 的 `candidate` / `citations` 只有 `{"type":"object"}` / `{"type":"array"}`，元素契约仅靠描述「与 submit 相同」指向另一个工具，必须先读 `submit_audit_proposals` 才能构造；
2. `answer` 的取值形态未定义（选项字母 `B` 还是选项原文 `F=ma`）——实测题库现网存**选项原文**，服务端原样接受、不归一化为字母；这是最容易产生存量不一致的一处；
3. `kind` 枚举中 `answer_fix` 与 `factual_fix` 语义重叠，无选择指引；
4. `candidate.required` 要求 `base_question_hash`+`after`，而 `suspected_issue` 又描述为「禁止携带 candidate」，两者自相矛盾；
5. `excerpt` 的省略号规则不精确（字符集 `...`/`…`/`……`、是否两端可带、与正文的匹配算法均未定义）；
6. `search_bank_sources` 的 `semantic` 失效响应信封与 keyword/hybrid **结构不同**（缺 `bank_id`/`mode`/`degraded_reason`），错误信息塞进 `unavailable`，统一解析会取不到字段；
7. 两级 `idempotency_key`（批次/条目）的作用域未说明，「批次键相同但条目集合不同」的行为未定义；`validate_question_candidate` 又没有该参数，校验与提交契约不对称；
8. `get_audit_page.limit` 与 `start_bank_audit.page_size` 的关系未定义（不一致时以谁为准）；
9. `finish_bank_audit.summary` 是无 `properties` 的裸 object，且服务端接受后不回显；
10. `rule_issues` 在 `get_audit_page.items[]` 与 `validate_question_candidate` 顶层同名却语义不同（题目规则问题 vs 候选引入的规则问题）。

**第二轮补充（同日「解析生成」实测）**：① `submit_audit_proposals.citations.items.required` 只含 `chunk_id`，而 `excerpt` 的描述写「必填（缺失报 `CITATION_EXCERPT_EMPTY`）」——**schema 与描述矛盾**，依赖 `required` 的客户端会漏传摘录（服务端仍会拒，但契约自相矛盾）；② `generate_explanation` / `revise_explanation` 没有独立工具，只是 `kind` 枚举值（设计如此），但 `validate_question_candidate` 的 `candidate`/`citations` 仍是空壳，契约只能跨工具拼装；③ `after` 无 `minProperties`，能否只传 `explanation` 未声明（实测合法）；④ `kind` 与题目现状不联动（`generate_explanation` 能否覆盖已有解析、`revise_explanation` 能否写空解析均未约束）；⑤ `summary` 只存在于 submit 的 `items[]`，`validate` 却回显 `null`；⑥ `can_batch_accept` 只在 `validate` 输出，没有对应的提交入口；⑦ `degraded` / `requested_mode` / `unavailable` / `staged_count` / `replayed` 等响应字段均未在 schema 声明，只能从实测推断。

**诊断**：Q126 只补齐了 `submit_audit_proposals` 的元素级契约，`validate_question_candidate` 仍靠文字指回另一工具；`answer` 形态由题库现网数据决定（`answers.py` 写入口径为选项原文），但工具契约未声明；其它多属描述精度问题。Agent 本次凭经验与实测规避了全部歧义，但换一个模型/提示词未必能一次到位。

**建议方案**：① `validate_question_candidate` 内联 `$ref`/`items`（或与 submit 共用同一 schema 常量）；② `answer` 描述明确「填选项原文，与题库存量一致」，或服务端接受字母并归一化后再校验；③ `kind` 枚举补一句边界（改 `answer` 用 `answer_fix`，改题干/选项/解析用 `factual_fix`）；④ 用 `oneOf`/条件约束表达「`suspected_issue` 不携带 candidate」；⑤ 明确省略号字符集与匹配算法，或直接禁止省略号（要求完整逐字摘录）；⑥ 统一 `search_bank_sources` 响应信封，`unavailable` 只作附加字段；⑦ 其余按需补。均无需新迁移。

**整改（2026-10-21，第二十七轮）**：
- **契约共用**：新增 `_KIND_SCHEMA` / `_AFTER_SCHEMA` / `_CANDIDATE_SCHEMA` / `_CITATION_ITEM_SCHEMA` / `_CITATIONS_SCHEMA`，`submit_audit_proposals` 与 `validate_question_candidate` **引用同一份定义**（测试用 `assertIs` 钉住同一性）；`validate` 不再是空壳。
- **`excerpt` 必填**：`citations.items.required` 补 `excerpt`，与描述一致；省略号规则明确为**单个 `…`（U+2026）仅可出现在首/尾**，不支持 `...`，中间不得出现（与 `_excerpt_issue` 的实现对齐）。
- **`answer` 形态**：描述明确「判断题填 `对`/`错`；选择题填**选项原文**（与题库现网一致），也接受选项字母；多选可用 JSON 数组或英文逗号分隔文本」。
- **`kind` 边界**：描述说明「只改 `answer` 用 `answer_fix`；改题干/选项/解析等事实性内容用 `factual_fix`；纯排版/结构/语言用另外三种；生成/修订解析用 `generate_explanation`/`revise_explanation`；只提问不改动题目用 `suspected_issue`（此时不要传 candidate）」。
- **部分载荷**：`after` 增加 `minProperties: 1` 并说明「可以只传要改的字段（只传 explanation 生成/修订解析是合法的）」。
- **`suspected_issue` 矛盾**：`candidate` 描述改为「suspected_issue 时**不要传** candidate；不传时候选内部 required 不生效」，消除 required 与「禁止携带」的表述冲突。
- **分页语义**：`start_bank_audit.page_size` 注明「同时是 `get_audit_page.limit` 的上限」；`limit` 注明「不得超过 page_size，超出报 `INVALID_PAGE_SIZE`，不传则等于 page_size」。
- **`summary` 回显**：`finish_bank_audit.summary` 补描述；`_run_view` 增加 `summary` 字段，start/status/finish 响应原样回显（此前只落库不回显）。
- **检索信封**：`search_bank_sources_tool` 的三个 `unavailable` 分支统一为与成功同一套字段（`bank_id`/`mode`/`requested_mode`/`degraded`/`degraded_reason`/`source_status`/`embedding_ms`/`search_ms`/`total_ms`/`results`），`unavailable` 只作附加字段；未知 `mode` 改报结构化 `INVALID_INPUT`（此前会落到 `ValueError`）。
- **幂等键作用域**：批次键描述补「同键重放**原样返回首次结果**、不处理本次新增条目；批次键与条目键是两套独立命名空间」，条目键描述同步标注独立。
- **其余**：`read_source_chunks.chunk_ids` 补 `minItems: 1`；`get_audit_page` 与 `validate` 的描述写明 `rule_issues` 同名不同域；`can_batch_accept` 说明「只是提示，submit 不接受该字段」。
- **用例**：新增 14 项（`Q133ContractSelfDescriptionTests` 11 项 + 检索信封/未知 mode 3 项），并在既有 finish 用例补 `summary` 回显断言。
- **门禁（实测）**：后端 `pytest -q` **764 passed / 135 skipped / 210 subtests**（基线 750 + 新增 14）；`ruff`、`compileall` 通过；`alembic heads` 唯一 `044 (head)`；前端无改动（Vitest 129 passed 复核）。无新迁移。

### Q134: 无 embedding 时中文查询检索英文资料返回 0 结果（P2，新增，2026-10-21）

**现象**：仿真中 Agent 用中文查询「作者离开家乡的原因」检索英文原文块返回 0 条；改用英文 `hometown` 才命中。`keyword` 走 `ilike` 字面子串匹配，中英文无共享字符，**跨语言召回必然为 0**。本环境 `AI_EMBEDDING_ENABLED=false`，`hybrid` 自动降级为 keyword（`degraded=true` / `EMBEDDING_PROFILE_MISSING`）。

**诊断**：跨语言检索依赖语义向量；无 embedding 时字面检索对「中文提问 × 英文原文」的题库（英语阅读、翻译类）存在系统性盲区。Q125 的脚本门控只解决了「引用被误拒」，没有解决「检索不到」。

**建议方案**：① 在 `search_bank_sources` 描述与审核指引中明确「原文为英文时请改用英文关键词检索」，并建议中英双语各查一次；② 题库若含英文资料，在 `get_bank_ai_context` 或审核页提示该语种；③ 中期用 embedding 语义检索解决（与容量规划一并考虑）；④ 不建议内网首发做词典/转写类补丁（成本高、效果差）。

**缓解（2026-10-21）**：`search_bank_sources` 的工具描述与 `mode` 描述已补「keyword 是字面匹配，原文为英文时请改用英文关键词检索；无 embedding 时 hybrid 降级 keyword、无法跨语言召回」。这是**提示层**缓解，不改变字面检索的事实；②③ 仍未做，Q134 保持打开。

### Q132: 宿主重启后前后端容器丢失网络挂载崩溃循环约 23 小时，且无可用性监控告警（P1，新增，2026-10-21）

**现象**：2026-10-21 08:30 排查发现生产 `exampracticesystem-backend-1`（exit 3）与 `exampracticesystem-frontend-1`（exit 1）处于崩溃重启循环，分别已重启 **1364 / 1376 次**；`docker ps` 显示两者 Restarting，`db-1` 正常 Up（healthy）。backend 日志根因：`could not translate host name "db" to address: Temporary failure in name resolution`。按重启退避估算（约 60s/次），崩溃自 **2026-10-20 09:17（宿主/WSL 重启，db 容器同刻启动）** 起持续约 23 小时，期间前后端对局域网完全不可达，无人发现。2026-10-21 08:42 经 `docker compose up -d --force-recreate backend frontend` 恢复（db 与数据卷未动），三容器 Up、backend `/docs` 200、frontend 4074 返回 SPA、`backend:8000` 业务接口 401（鉴权与 DB 连接正常）。

**诊断**：容器以 restart 策略在宿主重启后自动拉起，但 **Docker 网络端点损坏**——backend `NetworkSettings.Networks={}`（完全未挂网），frontend 网络条目存在但 `EndpointID` 为空；每轮自动重启均未能重建网络沙箱，与 §3.72 记录的 WSL 非正常重启风险同类环境故障。另两个次生观察：① frontend nginx entrypoint 的 `apk manifest` 首次执行耗时约 2 分钟（冷缓存 IO，自愈，未再复现）；② 宿主自身 curl 局域网 IP（192.168.5.5:4074/8000）会收到 RST，但容器经宿主 IP 的 DNAT 路径（等价真实局域网客户端路径）实测 200 正常，前者是 WSL mirrored 网络下宿主 hairpin 的伪象，**不能用宿主 curl 自测局域网可达性**。系统性缺口：**无任何可用性监控/告警**，23 小时故障零发现。

**建议方案**：① 增加最小可用性监控——定时探测 `4074`/`8000`（可在局域网另一节点或本机 cron 跑 `scripts/smoke-api.py`），连续失败即告警（邮件/IM/webhook），或部署 Uptime Kuma 类工具；② 运维手册补「宿主重启后标准恢复动作」：`docker compose ps` 检查 + 必要时 `docker compose up -d --force-recreate`；③ 在 WSL 侧评估 systemd 单元在 boot 完成后主动执行一次 compose 状态校验，把「restart 策略拉起但无网络」这类状态兜住；④ 勿用宿主 curl 局域网 IP 作为发布/巡检探针（会误报 RST），探针须从容器或外部节点发起（现有 `release_check.py` 的容器内探针口径已正确）。

### Q131: 隔离库已执行本地旧 043，与合并后上游 043 的迁移履历不一致（2026-10-13）

**环境范围确认（2026-10-13，所有者说明）**：上游隔离库用于实机测试 Agent 生成题目解析，相关 AI 改动尚未融入生产环境。本地 Q131 也仅记录隔离测试库迁移履历差异，不是生产故障，不阻断本次代码提交；后续测试前仍须处理该库履历或建立新隔离库。

**现象**：上游代码与本地未提交合并后，代码迁移单链为 `042 → 043`（解析来源）`→ 044`（引用算法）。只读检查 `127.0.0.1:55436/exam_system_ai_test`：`alembic_version=043`，`ai_proposal_citations.chunk_content_hash_algo` 存在，`questions.explanation_origin` 不存在。直接按标准上游 043 升级会重复添加引用算法列，并遗漏解析来源列。

**诊断**：该隔离库执行过合并前本地引用算法迁移 043；与上游同编号修订改动不同表。代码侧已将未提交本地迁移改为 044 并接在上游 043 后，数据库历史履历不会随文件改名自动改变。当前只确认该隔离库状态，不能推定业务库也处于此状态；未进行数据库写操作。

**建议方案**：优先保留旧隔离库证据，在新隔离库按完整 `042 → 043 → 044` 链验证，再做合并回归。必须沿用旧库时，先备份、核对已有列与历史候选/解析，制定并审定履历修复和回填方案；不得只 stamp 到新 head 跳过缺失的解析来源字段或证据回填。见 [上游合并记录](AiFoundationUpstreamMerge20261013.md) §3、台账 §3.74。

### 2026-09-29 AI P5 审核链独立验收

见 [P5 验收报告](AiFoundationP5AcceptanceReport.md)：隔离库独立复现 Q98～Q100，静态核实 Q101～Q103；全量 769 passed / 23 skipped，容量合成基线 2/2 PASS，预设 HTTP 客户端恢复 6/6 PASS。**P5 整体不签收**。

**整改（2026-09-29 施工方）**：Q98～Q103 已全部落地（见各条「整改」段与台账 §3.41），无新迁移（head 保持 `041`）。SQLite 车道 22 项、真库车道 9 项（含双会话双顺序并发与解绑/重建交错）全绿；判定权在审计方。

### Q98: 并发审批同题候选会双双接受并覆盖先提交结果（P1）

**现象**：PostgreSQL 双会话同时审批同题两个候选，两边都返回 accepted，后提交题干覆盖先提交题干。

**诊断**：ai_review.decide_proposal() 用普通 db.get 读取候选和题目，哈希比较前没有行锁；需求 §11.3 的「锁定题目」未实现。

**建议方案**：按固定顺序锁定候选和题目，锁后刷新状态与哈希；补双连接双顺序和同候选竞争用例。

**整改（2026-09-29 施工方）**：`decide_proposal` 改为固定锁序——先对题目行 `SELECT … FOR UPDATE`，再在锁内以 `with_for_update` 重读候选行，状态检查、run 归属校验（Q100）与 base hash 比对全部在锁内完成；批量入口的处理顺序按题目 ID 排序（结果仍按入参顺序返还），任意两个并发事务加锁顺序全序一致，不会互等死锁。真库新增双会话双线程屏障用例（两轮分别让 A/B 先拿锁）：恰好一个 accepted、另一个锁内重算哈希得 `QUESTION_CHANGED`，最终题干与被接受会话一致——丢失更新路径被钉死。

### Q99: 资料解绑后仍可接受候选并写正式引用（P1）

**现象**：真库提交带 citation 候选后停用题库资料绑定，审批仍返回 ok=True、citations_copied=1，正式引用新增一行。

**诊断**：_copy_citations() 只复制暂存引用，未执行 §11.3 的运行快照归属与当前资料状态复核。

**建议方案**：接受事务内复核 chunk/version 与 run 快照、当前资料状态；覆盖解绑、重建和审批交错。

**整改（2026-09-29 施工方）**：新增 `_ensure_citations_current()`——逐条复核 ① chunk 仍存在且归属版本未变、② 版本仍在 `ai_audit_runs.source_version_ids` 快照内、③ 题库绑定当前启用（绑定行 `FOR UPDATE`，与并发解绑串行化）。**复核前置到改题之前**：失败抛 `CITATION_STALE`（REST 409）时零部分写入——首版实现把校验放在 `_apply_to_question` 之后，失败时会话残留已改题目的脏对象，实测暴露后重排；`_copy_citations` 只剩复制与去重。真库用例覆盖禁用、解绑、chunk 重挂版本、恢复后可接受四态；SQLite 车道另有快照清空用例。

### Q100: 批量审核可越过 URL 的 run 边界处理其他运行候选（P2）

**现象**：以 runs/2/batch-decision 传入 run 1 的 item，返回 run_id=2、accepted_count=1，run 1 候选被接受。

**诊断**：batch_decide() 仅确认 run 存在，逐项未比较 item.run_id。

**建议方案**：在 SAVEPOINT 内逐项核对归属；跨 run 项返回失败码，补混合批次用例。

**整改（2026-09-29 施工方）**：`decide_proposal` 增加 `require_run_id` 参数，批量入口传入并在锁内逐项校验 `item.run_id == run_id`，不匹配按 `RUN_ITEM_MISMATCH` 失败且候选不被消耗；SQLite 与真库各有跨 run 用例。

### Q101: 审核页编辑数组字段会被当成字符串提交（P2）

**现象**：编辑 tags 为合法 JSON 数组如 ["物理"]，accept_edited 仍收到 422。

**诊断**：AdminAiReview.vue 的 parseEdited() 只解析以 { 开头的输入，数组原样作字符串提交。

**建议方案**：按字段类型解析数组和对象，补交互用例。

**整改（2026-09-29 施工方）**：解析逻辑抽到 `frontend/src/utils/proposalEdit.ts`（`AFTER_CONTAINER_FIELDS` 与后端 `_AFTER_FIELD_TYPES` 的容器字段同源）——`options/tags` 一律 JSON.parse、字符串字段原样提交（含以 `{`/`[` 开头的正文字段）；组件 `parseEdited()` 改用该工具并按字段报错。Vitest 新增 5 项用例（容器解析、字符串原样、非法 JSON 指明字段、空输入、混合载荷）。

### Q102: 正式题目引用缺少读取和展示路径（P2）

**现象**：接受后 question_source_citations 有行，但题目详情/API 和管理页面只显示候选的暂存引用。

**诊断**：QuestionSourceCitation 仅在 ai_review.py 写入链使用；模型文档中的「题目详情/审核页读这里」与代码不符。

**建议方案**：增加受权题目级正式引用读取与定位展示，区分暂存与正式引用。

**整改（2026-09-29 施工方）**：新增 `GET /ai-review/citations?question_id=`（仅管理员，`ai_review.list_question_citations`，带 chunk locator/预览，题目不存在返回 404）；审核页详情弹窗增加「当前正式引用」区，与候选的暂存引用分表展示并注明语义区别。SQLite 用例覆盖接受前为空、接受后有行、题目不存在报 `QUESTION_NOT_FOUND`。

### Q103: AI 审核筛选与分页未达到需求（P2）（已关闭）

**现象**：§11.2 要求题库、批次、kind、风险、状态筛选；页面只有 run/status、API 只有 run/status/question，页面无翻页控件。

**诊断**：P5 只实现首屏列表，需求文档却标记页面为「已实现」；默认上限后的记录不可到达。

**建议方案**：补过滤参数、总数驱动的分页控件与大量待审记录覆盖。

**整改（2026-09-29 施工方）**：服务端 `list_proposals` 增加 `bank_id`/`kind`/`risk_flag` 参数（风险过滤用 JSON cast 文本后按带引号元素子串匹配，PG/SQLite 双方言一致；kind/风险值非法报 `INVALID_KIND`/`INVALID_RISK_FLAG`），REST 层同步暴露；前端补 kind/风险下拉筛选（组合状态筛选，变化回第一页）与 runs（20/页）、proposals（50/页）两处 `el-pagination`，全部由服务端 total 驱动。SQLite 用例覆盖 kind/风险/题库单独与组合过滤及非法值拒绝。

**审计复核（2026-09-29）**：第十三轮整改的指定用例已落地，但 [独立审计报告](AiFoundationThirteenthAuditReport.md) 真库复现 Q104/Q105，SQLite 复现 Q106；Q103 的批次和页面题库筛选仍缺。Q98/Q99 原复现场景代码侧关闭，AC-AI-30～32 与 P5 整体仍不签收。全量 782 passed / 23 skipped、前端 94 passed 不能覆盖这些边界。

**整改（2026-09-29 施工方）**：Q103 残余补齐——API/服务层增加 `batch_id` 等值筛选、`GET /ai-review/batches?run_id=` 批次列表端点（含 item_count/pending_count，作下拉数据源）、候选视图补 `batch_id` 字段；页面加批次下拉、题库 ID 输入（填了跨 run 按题库查，批量按钮在此模式禁用——批量地址的 run 语义只在单 run 视图下成立）与表格批次列。§11.1 的「候选列表已带 run/batch 筛选」自此与代码一致。

### Q104: 同一候选并发审批可把 accepted 终态覆盖为 conflict（P1）

**现象**：专用 PostgreSQL 双会话交错：首会话接受并提交题目修改，第二会话随后报 QUESTION_CHANGED，候选最终为 conflict；首会话的成功结果甚至可能读取到 conflict 状态。

**诊断**：decide_proposal() 在题目锁之前把 item 的 pending 状态载入 Session；锁后 db.get(item, with_for_update=True) 没有强制刷新 identity map 已载对象。现有 Q98 用例只竞争不同 item。

**建议方案**：锁后强制刷新候选状态再判定；用确定性双连接屏障覆盖同 item 的接受/接受、接受/驳回和单项/批量双顺序，断言首次终态不被覆盖。

**整改（2026-09-29 施工方）**：锁后候选读取改为 `select(...).execution_options(populate_existing=True).with_for_update()` 强制刷新 identity map 中的旧对象；返回值 `status` 改在 commit **前**捕获（commit 默认 expire，之后重读会与并发终态竞跑）。真库用例四形态：会话 B 预读旧 pending 后（缺陷输入状态），accept/accept、accept/reject 两轮（B 均得 `PROPOSAL_ALREADY_REVIEWED`，终态保持 accepted/rejected 不被改写）、双线程 barrier 竞速（恰好一个成功）、单项后批量（批量折算失败且不改写）。

### Q105: 引用校验后至审批提交前 chunk 可变化（P1）

**现象**：真库双会话把审批停在引用检查后，另一会话原地修改 chunk 正文或重挂版本并提交；审批仍成功，正式引用指向已变化的 chunk，保留旧摘录/版本。

**诊断**：_ensure_citations_current() 普通读取 chunk，只锁题库绑定；source_documents.store_chunks() 可原地更新 chunk 正文与定位。引用校验和正式写入不处于对 chunk 的同一锁保护中，也未比对提交候选时的内容哈希。

**建议方案**：按 ID 稳定顺序锁定引用 chunk，在锁内核对版本与内容快照；与绑定锁共同持有至审批提交，补重抽取、重挂版本及解绑双顺序用例。

**整改（2026-09-29 施工方，迁移 `041`→`042`）**：① 迁移 042 给 `ai_proposal_citations` 增加
`chunk_content_hash`（提交时记录 chunk 当时正文哈希；041 旧行为 NULL，决策侧跳过正文比对）；②
`_ensure_citations_current()` 按 chunk ID 稳定排序逐一 `FOR UPDATE` 锁行后再校验版本归属/快照/绑定，
新增哈希比对——版本没变但正文被重建原地改写也能发现；锁持有至审批提交，检查结果即提交时状态。
真库用例：先改后审（正文改写/重挂版本两变体，均 `CITATION_STALE` 零写入）、先审后改（审批持锁提交成功，
正式引用为接受时快照，变更随后生效不被永久阻塞）。SQLite 用例：提交存哈希、改哈希拒绝、旧行 NULL 放行。

**证据补强（2026-09-30 施工方）**：先审后改/先改后审不再用睡眠猜时序——新增 `_wait_for_blocking`
（AUTOCOMMIT 探测连接轮询 `pg_blocking_pids`）钉住锁等待方向，change_first 分支由变更线程持锁屏障、
审批发起后观测阻塞，review_first 分支 monkeypatch `_apply_to_question` 在持锁点暂停审批、观测变更会话
等待；线程异常统一收集并断言为空。⚠️ 首版把被探测 PID 一次性取值，线程未就绪时被误判"未阻塞"——
改为轮询内实时解析 pid 字典后 4 个子用例（正文/重挂 × 两顺序）全绿。NULL 哈希旧行的旁路同时被 Q107 关闭。

### Q106: 批量重复 item ID 使响应漏报成功并跳过缓存失效（P1）

**现象**：批量 item_ids=[id,id] 返回 accepted_count=0、两项 PROPOSAL_ALREADY_REVIEWED，但库内 item 已 accepted，题目/引用已写入；统计缓存失效条件未触发。

**诊断**：batch_decide() 的 results_by_id 以 item ID 为键，第二次处理覆盖第一次成功结果，accepted_count 从错误的返回数组计算；API 未禁止重复 ID。

**建议方案**：入口拒绝重复 ID，或按输入位置保留独立结果；缓存失效依据真实成功写入，补重复/混合 ID 与缓存 spy 用例。

**整改（2026-09-29 施工方）**：采用入口拒绝——`batch_decide` 在业务校验前检测重复（按整数归一化），重复抛 `DUPLICATE_ITEM_IDS`（422），纯重复与混合重复/唯一都整批拒绝、不产生任何写入与缓存失效；SQLite 用例覆盖纯重复、混合重复与「合法批次正常接受 + 缓存失效由真实成功数触发」三断言。

### Q107: 迁移 042 前的旧候选可在 chunk 正文变化后接受（P1）

**现象**：专用 PostgreSQL 复现：041 旧引用行 `chunk_content_hash=NULL`；同一 chunk 改写正文及哈希后仍返回 accepted，正式引用写入旧摘录；新候选则返回 `CITATION_STALE`。

**诊断**：迁移不能还原提交时哈希，审批对 NULL 跳过正文比对；版本、运行快照、题库绑定不变时无法识别证据失效。

**建议方案**：拒绝直接接受该类旧候选，提供重新提交或管理员核对当前原文后重新建立证据快照的流程；不可将升级时的当前哈希伪装为提交时哈希。补 041→042 升级真库回归。详见 [第十四轮审计报告](AiFoundationFourteenthAuditReport.md)。

**整改（2026-09-30 施工方）**：审批侧 `_ensure_citations_current` 对 `chunk_content_hash IS NULL` 的引用不再跳过正文比对，抛 `CITATION_HASH_MISSING`（REST 409）——候选保持 `pending`、零正式引用、不改题；受控流程为「驳回后重新提交候选」（新候选记录提交时哈希，走既有哈希/摘录防线），坚持不把升级时当前哈希回填成"提交时哈希"。真库回归 `test_legacy_null_hash_citation_refused_then_resubmit_on_postgres`：改写 chunk → 引用哈希置 NULL → 接受被拒；驳回 + 重提交 → 接受成功（`citations_copied=1`）且正式引用为新摘录。

### Q108: 审核页题库筛选依赖选中 run 且残留旧批次条件（P2）

**现象**：未选 run 时题库筛选栏不可见；先在 run A 选批次，再输入其他题库 B，请求同时带 B 的 `bank_id` 和 A 的 `batch_id`，出现错误空结果。

**诊断**：筛选卡片受 `v-if="activeRun"` 控制；题库视图省略 `run_id` 却保留 `batchFilter`，切换 run 也未重置 `bankFilter`。

**建议方案**：让题库筛选在未选 run 时可用，切换到跨 run 视图时清除/禁用旧批次；补组件交互和浏览器验收。详见 [第十四轮审计报告](AiFoundationFourteenthAuditReport.md)。

**整改（2026-09-30 施工方）**：题库输入移到运行列表卡片头部（未选 run 也可用）；题库视图与运行视图互斥——`bankFilter` 有值时隐藏批次下拉、请求不带 `run_id`/`batch_id`、批量按钮禁用（批量端点需要 run）；选中运行行清空题库筛选；无 run 且无题库时清空列表；Q107/Q110 三个新错误码在 `handleApiError` 明确提示并刷新。新增 `frontend/src/pages/admin/AdminAiReview.test.ts` 3 项组件交互用例：未选 run 按题库跨运行查询（带 bank_id、不带 run_id/batch_id）、先选批次再切题库（批次条件清空且不再发送）、选运行清题库回运行视图。浏览器点击验收留给审计方。

### Q109: 同一题目再次接受同一 chunk 时正式引用保留旧摘录（P1）

**现象**：专用 PostgreSQL 中，第一次接受后改写同一 chunk 的正文/哈希，按新题目基线提交带新版摘录的第二候选并接受；题目已二次修改，第二次审批返回 accepted、citations_copied=0，正式引用仍是第一次的旧摘录。

**诊断**：`_copy_citations()` 以 `(question_id, chunk_id, ordinal)` 查重，存在即跳过，不比较新旧版本/摘录。新候选哈希非空且匹配，故独立于 Q107。

**建议方案**：定义当前正式引用的替换规则，在审批事务中更新/替换旧行，历史证据另存不可变接受记录；补二次接受真库回归，核对正式读取结果。详见 [第十五轮审计报告](AiFoundationFifteenthAuditReport.md)。

**整改（2026-09-30 施工方）**：`_copy_citations` 对已存在的 `(question_id, chunk_id, ordinal)` 行改为**替换** `excerpt` 与 `source_version_id`（不新增、不静默保留旧摘录）；`ReviewOutcome` 与单项/批量 REST 响应新增 `citations_updated`（新插入计 `citations_copied`，替换计 `citations_updated`）。真库 `test_second_accept_replaces_formal_citation_on_postgres`：首次接受 copied=1 → 改写正文/哈希后按新基线提交第二候选 → 二次接受 `copied=0, updated=1`、库内 1 行、正式读取接口与题目内容同步为最新摘录。

### Q110: 可将伪造原文摘录写入正式引用（P1）

**现象**：带真实 chunk ID 但摘录内容与 chunk 正文完全不符的事实纠错候选，真库提交 staged、审批 accepted，伪造文本原样成为正式引用。

**诊断**：`_parse_item()` 接受任意字符串摘录；`_validate_item()` 只核对 chunk 版本是否属于运行快照；审批校验版本/哈希/绑定，不核对摘录；审核页只展示摘录与 locator，未显示已有的 chunk_preview。

**建议方案**：服务端核实摘录来自所引用的 chunk，或由服务端生成可信片段；审批前复核，拒绝不匹配的证据；审核页提供原文预览/读取。补伪造、空摘录及省略号场景的真库用例。详见 [第十五轮审计报告](AiFoundationFifteenthAuditReport.md)。

**整改（2026-09-30 施工方）**：新增共享核实 `_excerpt_issue`（`ai_audit`），提交侧 `_validate_item` 与审批侧 `_ensure_citations_current` **同源双防线**——剥掉首尾省略号（`build_excerpt` 截断标记）后，核心必须是 chunk 正文逐字连续子串；空核心 → `CITATION_EXCERPT_EMPTY`，核心含内部省略号或非子串 → `CITATION_EXCERPT_MISMATCH`（message 附正文开头便于定位）；REST 映射 409。审核页候选/正式两个引用表新增「原文预览」列（接口既有 `chunk_preview`）。SQLite 覆盖伪造/空/None/首尾省略号放行/内部省略号拒绝与 submit 层同源拒绝；真库 `test_legacy_forged_excerpt_refused_at_accept`（存储侧伪造摘录在审批时被拒、零写入）。

### Q111: 改用不同 chunk 的二次接受仍并列保留旧正式引用（P2）

**现象**：专用 PostgreSQL 独立复现：第一次接受 chunk 93151 的证据；第二次候选依据 chunk 93152 把同题正式答案改为 B 并接受，最终正式引用表同时含旧、新两行，审核页均标为“当前正式引用”。

**诊断**：Q109 整改仅替换相同 `(question_id, chunk_id, ordinal)` 组合；不同组合只追加。当前读取面未区分历次接受的来源历史与当前题目依据，可能把相互矛盾的证据并列呈现。

**建议方案**：明确正式引用集合语义。若表示当前依据，接受时在同一事务替换该题引用集合；若保留历史，将引用关联至接受记录或题目版本并在页面区分。补改用不同 chunk 的真库和读取测试。详见 [第十六轮审计报告](AiFoundationSixteenthAuditReport.md)。

**整改（2026-09-30 施工方）**：语义定案为**当前依据集合**——`question_source_citations` 整表即题目当前依据。`_copy_citations` 改为**替换整题引用集合**（同一审批事务内）：本次未使用的旧行删除（不同 chunk 组合）、同 `(question_id, chunk_id, ordinal)` 行替换版本/摘录（即 Q109 语义）、新键插入；历次接受的行级历史不保留（溯源走审计记录）。`ReviewOutcome` 与单项/批量 REST 响应新增 `citations_removed`。真库回归 `test_switch_to_another_chunk_replaces_citation_set_on_postgres`：第一次接受 chunk 93151（copied=1、removed=0）→ 第二候选改用 93152 并接受 → `copied=1 / updated=0 / removed=1`、库内仅 1 行为 93152、`GET /ai-review/citations` 与题目内容同步；SQLite 侧 `test_switch_to_another_chunk_replaces_whole_citation_set` 同场景钉形状。

### Q112: 审核页旧筛选请求晚返回覆盖当前视图（P2）

**现象**：一次性 Vitest 组件复现中，先发题库 #7 请求，再切运行 #11 并先返回 CURRENT_RUN；随后旧题库请求返回 OLD_BANK，页面标题仍为运行 #11，列表却变为题库 #7 的 item。

**诊断**：`loadProposals()` 每次响应后无条件写 `proposals` 与 `proposalsTotal`；没有请求序号、取消机制或当前筛选参数复核。Q108 新增组件测试均立即返回，未覆盖乱序响应。

**建议方案**：只应用当前视图和筛选条件对应的最新请求，清空视图时使旧请求失效；补慢旧请求与运行/题库/分页/刷新交错测试。一次性复现文件已删除。详见 [第十六轮审计报告](AiFoundationSixteenthAuditReport.md)。

**整改（2026-09-30 施工方）**：`loadProposals()` 增递增请求序号（`proposalsRequestSeq`）——每次调用（发请求或清空视图）都推进序号；响应回来仅在序号匹配时写 `proposals`/`proposalsTotal` 并清空选中，`loading` 归最新请求管控；`selectRun(null)` 清空路径同样推进序号，使在途旧请求统一失效。组件用例 `AdminAiReview.test.ts` 增 2 项：审计复现场景（题库 #7 慢请求晚于运行 #11 返回，列表保持 CURRENT_RUN、不含 OLD_BANK）与清空视图失效（取消选中后旧请求晚返回不写列表）；该文件共 5 项全绿。

### Q113: 无引用格式修正接受后清空原有正式来源（P1）

**现象**：专用 PostgreSQL 复现：带引用的事实候选接受后正式引用 1 行；随后同题不带 citation 的 format_fix 仅改题干标点/格式并接受，返回 `citations_removed=1`，正式引用变为 0 行。

**诊断**：Q111 整组替换把本次候选的空引用集合视作题目的全部当前依据，`_copy_citations()` 删除所有不在集合中的旧行；格式/语言/结构类允许无引用，原文依据并未因排版调整而失效。

**建议方案**：明确无引用非事实性修改的引用继承规则；格式等不改变事实含义时保留既有正式来源，事实/答案/解析变化时按独立规则替换或复核。补真库格式修正、结构/语言及编辑后接受回归。详见 [第十七轮审计报告](AiFoundationSeventeenthAuditReport.md)。

**整改（2026-09-30 施工方）**：引用继承规则落地——`_copy_citations` 对**空引用候选早退**（`return 0, 0, 0`）：本次候选未主张新依据时原引用集合零写入、原样保留；事实/答案/解析类候选在提交时强制携带 citation（`CITATION_REQUIRED_KINDS`，incoming 必非空），仍走 Q111 整组替换。即：无新证据 + 仅格式/结构/语言修改 = 保留既有正式来源；事实/答案/解析变化 = 替换规则。SQLite `test_accept_without_citations_keeps_existing_citation_set` 覆盖 accept/accept_edited × format/structural/language 四形态（`removed=0`、库内原行保留、读取接口一致）；真库 `test_accept_format_fix_without_citations_keeps_citation_set_on_postgres`（先建 1 行正式引用 → 无引用格式修正接受 → `removed=0`、93151 仍在、`GET /ai-review/citations` 一致）。

### Q114: 审核页旧运行批次响应晚返回覆盖当前批次（P2）

**现象**：一次性组件交错实验中，运行 B 的批次先返回 `[6]`，运行 A 的旧请求晚返回后，页面仍是 B 的标题，批次状态却变成 `[5]`；保护断言失败。

**诊断**：Q112 的递增序号只保护候选列表；`loadBatches()` 对响应无条件赋值，未核对当前 run ID，也没有清空视图时失效机制。

**建议方案**：批次请求绑定当前 run ID/序号，只应用最新匹配响应；补 A/B 乱序和取消选择后的组件测试。一次性复现文件已删除。详见 [第十七轮审计报告](AiFoundationSeventeenthAuditReport.md)。

**整改（2026-09-30 施工方）**：`loadBatches()` 增递增请求序号（`batchesRequestSeq`）——响应仅在序号匹配时写 `batches` 与结束加载态；`selectRun(null)` 清空路径 `batchesRequestSeq += 1` 使在途批次请求失效。同时按审计建议核对运行列表：`loadRuns()` 加同款 `runsRequestSeq` 守卫（刷新/翻页交错时旧响应不改写当前分页）。组件用例 `AdminAiReview.test.ts` 增 3 项（A/B 批次乱序：B 的 `[6]` 不被 A 晚到的 `[5]` 覆盖；清空运行后旧批次响应不写回；运行列表刷新交错旧响应不改写分页），该文件共 8 项全绿。

### Q115: 无引用格式候选可修改答案并继承旧答案的正式来源（P1）

**现象**：专用 PostgreSQL 独立复现：原题答案 A 对应正式引用“牛顿第二定律：F = m·a”；无引用 `format_fix` 经普通 `accept` 或 `accept_edited` 把答案改成 B，审批均返回 `accepted`，正式引用却仍为支持 A 的旧 chunk。

**诊断**：提交侧只按候选 `kind` 判断强制 citation，`format_fix` 可空引用；`candidate.after` 和 `edited_after` 的字段白名单允许改 `answer` 等事实字段，未按实际变更字段重新判断证据要求；Q113 的 `_copy_citations()` 对所有空引用候选保留旧引用。

**建议方案**：提交和审批复用同一套基于实际变更的证据规则；无引用候选至少不得改变答案或解析，对题干、选项等可能改变事实含义的变更定义可核验边界。补普通接受、编辑后接受、批量路径的真库回归，验证拒绝时题目及正式来源零部分写入。详见 [第十八轮审计报告](AiFoundationEighteenthAuditReport.md)。

**整改（2026-10-01 施工方）**：同源证据规则落地——`ai_audit.EVIDENCE_REQUIRED_FIELDS = ("answer", "explanation", "options")` + 共享判定 `_changed_evidence_fields`（after 值与当前题目值实际不等才算变更；值相等视为未变），提交侧 `_validate_item` 与审批侧 `decide_proposal` 共用同一判定：无引用候选改动任一证据字段即 `CITATION_REQUIRED_FOR_EVIDENCE`；`accept` 取候选载荷、`accept_edited` 取 `edited_after` 最终载荷重新判定。检查点位于 after 白名单校验之后、改题与引用写入之前——拒绝时题目、正式引用、候选终态零部分写入（单项抛 `ToolInputError` 不改态，批量由 SAVEPOINT 逐项隔离）。`content`/`tags` 无引用仍可修改（Q113 保留语义，管理员 diff 复核）；选项（options）已纳入机械边界（值不等即需引用）。前端 `handleApiError` 增该错误码分支。测试：SQLite `test_ai_review.py::EvidenceRequirementTests` 4 项（提交侧拒绝与放行、审批侧编辑后接受被拒 + 绕过提交校验的普通接受拦截、带引用改答案后引用整组替换、批量 SAVEPOINT 隔离）；真库 `test_ai_review_live.py::test_no_citation_format_fix_cannot_change_answer_on_postgres` 四步（先建 93151 支撑 A → 无引用改 B 提交侧拒 → content-only 候选编辑后接受改 B 被拒且零写入、原载荷接受通过 → 带 93152 引用的 answer_fix 接受、`copied=1 / removed=1`）。全量 803 passed / 23 skipped / 239 subtests、前端 102 passed，详见台账 §3.52。

### Q116: 无引用题干变更可改事实并继承旧正式来源（P1）

**现象**：专用 PostgreSQL 复现：原题问牛顿第二定律，答案 A=`F=ma`，正式来源为牛顿定律 chunk 93151；无引用 `format_fix` 将题干改为“爱因斯坦质能方程 E=mc² 对应哪个选项？”，提交与接受均成功，答案仍为 A，正式来源仍为牛顿定律。

**诊断**：Q115 的 `EVIDENCE_REQUIRED_FIELDS` 只包含 `answer`/`explanation`/`options`，把可能承载事实内容的 `content` 当成展示字段。提交与审批均仅按该名单检查无引用改动；Q113 空引用候选则保留既有正式来源。`format_fix` 类型标签不约束题干实际变更。

**建议方案**：对无引用 `content` 修改定义服务端可核对的纯排版范围；其他题干变化要求有效引用或不能直接接受的人工待核状态。提交与审批共用规则，覆盖普通接受、编辑后接受、批量路径和旧候选，验证拒绝时题目及正式来源零部分写入。详见 [第十九轮审计报告](AiFoundationNineteenthAuditReport.md)。

**整改（2026-10-01 施工方）**：`_changed_evidence_fields(question, after)` 把 `content` 按**潜在事实字段**处理——无引用候选仅当题干变化是服务端可机械判定的**纯排版变换** `_is_typography_only(before, after)` 时才放行，否则与 `answer`/`explanation`/`options` 同等要求 citation。判据：两侧 `NFKC` 折叠 → 去掉全部空白 → 去掉标点（Unicode `P*`，数学/单位符号 `S*` **保留**以拦截 `=`→`*`）后，比较**信息字符序列**与**数字串切分**（`re.findall(r"\d+", core)`）是否完全一致，堵住标点搬运改数值（`0.5`→`05`、`1/2`→`12`）。两层同源：提交侧 `_validate_item` 与审批侧 `decide_proposal`（accept 取候选载荷、accept_edited 取 `edited_after` 终稿）共用判定，错误码复用 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点在 after 白名单校验之后、`_ensure_citations_current`/`_apply_to_question`/`_copy_citations` 之前 ⇒ 拒绝时题目、正式引用、候选终态零部分写入，批量 SAVEPOINT 逐项隔离。**能力收窄**：无原文运行下题干字符级改写（错别字、语言改写）不再能经 AI 流程自动接受，需管理员在题目编辑页人工完成。测试：SQLite 提交/普通接受/编辑后接受/批量/旧候选五路径；真库 `test_no_citation_cannot_rewrite_stem_on_postgres` 三形态。全量 804 passed / 23 skipped / 247 subtests、前端 102 passed，详见台账 §3.54。

### Q117: 纯排版判据误删负号、折叠上标数字（P1）

**现象**：独立纯函数核对：`-5°C`→`5°C`、`2²=4`→`22=4` 均被 `_is_typography_only()` 判为纯排版。专用 PostgreSQL 进一步复现：已有 `-5°C` 正式来源的题目，无引用 `format_fix` 删除负号后提交 `staged_count=1`、审批 `accepted`；答案 A=“是”与旧 `-5°C` 来源不变，题干已变为 `5°C`。

**诊断**：`_typography_shape()` 删除全部 Unicode `P*` 标点，ASCII 负号 `-` 属于 `Pd`，会被消除；先执行广义 NFKC 又把平方上标 `²` 折叠成普通 `2`。比较信息字符序列与数字串切分仍无法区分上述语义变化。

**建议方案**：无引用可接受的排版变化使用明确的安全变换白名单；负号、上标/下标、数学式、单位及数值分隔符保留语义或按上下文判定，避免整类标点丢弃及广义兼容折叠。提交与审批继续共用判定，补正反回归及拒绝时零部分写入的真库证据。详见 [第二十轮审计报告](AiFoundationTwentiethAuditReport.md)。

**整改（2026-10-03 施工方）**：`_typography_shape()`/`_is_typography_only()` 重写为**安全变换白名单**（返回值由 tuple 简化为 `str`），不再广义 NFKC、不再整类丢弃 `P*` 标点：①宽度折叠仅全角 ASCII 变体（U+FF01–U+FF5E→ASCII），其余字符原样保留；②空白按 run 折叠删除，唯左右最近非空白邻居均为数字时按数值分隔符保留标记 `" "`（`1 000`≠`1000`）；③句读装饰：`。` 仅两侧均为数字时保留（`0。5`≠`05`），`！？!?` 仅当两侧均非 ASCII 字母/数字时忽略（`n!`、`a?b:c` 保留符号语义）。负号、小数点、斜杠、百分号、乘号、逗号、℃、上下标（`²`/`₂`）一律保留语义：`-5°C`≠`5°C`、`2²=4`≠`22=4`、`H₂O`≠`H2O`、`0.5`≠`05`、`1,000`≠`1000`、`20℃`≠`20°C`；既有正样本（追加 `。`、`？`→`?`、`1`→`１`、空白删除、宽度折叠）保持放行。提交与审批继续共用 `_changed_evidence_fields`（错误码 `CITATION_REQUIRED_FOR_EVIDENCE`），检查点保持改题/写引用之前 ⇒ 拒绝零部分写入。测试：SQLite `test_typography_whitelist_keeps_semantic_characters` 13 例白名单表 + `test_minus_sign_stem_rewrite_without_citations_rejected` 审计复现路径（validate/submit 拒、legacy 候选 accept 拒且题干/答案/引用零写入、排版变换放行）；真库 `test_no_citation_minus_sign_stem_rewrite_rejected_on_postgres` 三形态（提交侧拒 `staged_count=0`、旧候选 accept 拒零部分写入、白名单变换接受且 `citations_removed=0`）。全量 807 passed / 23 skipped / 260 subtests、前端 102 passed，详见台账 §3.56。

### Q118: 括号后的阶乘符号被排版白名单忽略（P1）

**现象**：纯函数将 `求 (5)! 的值。`→`求 (5) 的值。` 判为纯排版；非 ASCII 数字 `٥!`→`٥` 同样误判，而 `n!`→`n` 被拦。专用 PostgreSQL 复现：原题答案 A=120，正式来源为“阶乘定义：(5)! = 120。”；无引用 `format_fix` 删除括号后的 `!`，提交 `staged_count=1`、审批 `accepted`，答案与旧来源均不变。

**诊断**：`_IGNORABLE_IF_SENTENCE` 包含 ASCII `!`；`_typography_shape()` 仅在最近非空白邻居是 ASCII 字母/数字时保留它。括号后的 `)` 与非 ASCII 数字都不满足条件，阶乘符号被当作句读删除。Q117 负号/上标指定反例已修，但该上下文仍能改变数学语义并继承旧依据。

**建议方案**：默认保留 ASCII `!` 或将其忽略限制在服务端能确认的句末用法；数学表达式中的括号、上下标及非 ASCII 数字邻接应要求引用。提交与审批共用修正后的判据，补纯函数与真库零部分写入回归，并让真库夹具的初始原文与题干一致。详见 [第二十一轮审计报告](AiFoundationTwentyFirstAuditReport.md)。

**整改（2026-10-04 施工方）**：`_typography_shape()` 的 `！？!?` 保留条件由「仅紧邻 ASCII 字母/数字」扩展为 `_expression_context(char, left, right)`（邻居取最近非空白字符）——①任一邻居为 ASCII 字母/数字（`n!`）、**任意**数字（含非 ASCII 数字 `٥` 与上标/下标 `²`/`₂`）、或非 CJK 字母（`α`）即按符号保留（`٥!`、`α!` 不再被误删）；②**仅对 `!`** 追加表达式符号规则：邻居命中括号与比较/数学运算符 `)]}=<>+-*/^%`（frozenset）即保守保留——阶乘 `(5)!`、不等号 `(5)!=120`、句中括注后 `！`（`（见解析）！`）均保留。**非对称设计**：`?` 不套用表达式符号规则（中文括注后的 `（已修正）？` 仍是断句装饰；`?` 的运算符用法右侧本就是操作数，由默认分支覆盖）。CJK 邻接与句末/空白照旧忽略；既有正样本保持放行。提交与审批继续共用 `_changed_evidence_fields`（错误码 `CITATION_REQUIRED_FOR_EVIDENCE`），检查点保持改题/写引用之前 ⇒ 拒绝零部分写入。测试：SQLite `test_typography_whitelist_keeps_semantic_characters` 白名单表补 6 反例（`(5)!`/`（5）！`/`٥!`/`α!`/`(5)!=120`/`（已修正）！`）与 3 正例，新增 `test_factorial_stem_rewrite_without_citations_rejected`（validate/submit 拒且 `staged_count=0`、legacy 候选 accept 拒且题干/答案/引用零写入、白名单变换放行）；真库 `test_no_citation_factorial_stem_rewrite_rejected_on_postgres` 三形态（提交侧拒、旧候选 accept 拒零写入、白名单变换接受且 `citations_removed=0`），Q117 真库夹具初始来源改用 chunk 93153 与题干对齐。全量 810 passed / 23 skipped / 275 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.59）。

### Q119: 正则可选量词与前置否定符号仍可被无引用排版修正删除（P1）（已关闭）

**现象**：独立纯函数核对，题干中的正则 `(a)?`→`(a)`、表达式 `!(x)`→`(x)` 均被 `_is_typography_only()` 判为纯排版。专用 PostgreSQL 进一步复现：先建立支持“`(a)?` 可以匹配空串”的正式来源与答案 A，再用空引用 `format_fix` 删除 `?`；候选成功暂存并被普通审批接受，答案 A、旧正式来源不变，题干已变为不带可选量词的 `(a)`。

**诊断**：Q118 的 `_expression_context()` 刻意不让 `?` 命中符号邻居，且 `!` 的符号邻居集合只含闭括号；正则量词左邻 `)`、右邻汉字，前置否定符右邻 `(`，均落入句读忽略分支。提交与审批共用此判据，因此同源误放行。Q118 的指定阶乘反例已通过，但表达式边界尚未封闭。

**建议方案**：优先默认保留可能具有表达式语义的 ASCII `?`/`!`；中文句读只对可机械确认的全角句末场景放行，注意现有宽度折叠会先消除全角与 ASCII 的区别。补 `(a)?`、`!(x)`、`（已修正）？` 的正反用例，以及提交、旧候选普通接受、编辑后接受、批量路径的真库拒绝与零部分写入证据。详见 [第二十二轮审计报告](AiFoundationTwentySecondAuditReport.md)。

**整改（2026-10-04 施工方）**：`！？!?` 判定**翻转为默认保留**——未命中表达式语境的字符不再一律当句读丢弃，可检验的断句装饰例外只剩两条：①左邻 CJK 汉字（`什么？`/`对的！`）；②全角 `？` 且左邻全角 `）`（`（已修正）？` 的中文句末括注）。三项配套：`!`/`！` 的表达式符号邻接集合补入**开括号**（`_EXPRESSION_NEIGHBORS` 扩为 `()[]{}<>+-*/^%="`，`!(x)` 的右邻 `(` 由此命中）；判定一律基于**原字符**（`_typography_shape()` 改为逐字符迭代原文，不再先做宽度折叠——折叠会抹掉 ASCII `)` 与全角 `）` 的区别），保留字符在输出时才 `_fold_width` 折叠。正则量词 `(a)?`（左邻 ASCII `)`、右邻汉字）与前置否定 `!(x)`（右邻 `(`）由此落入默认保留 ⇒ 删除/改写需引用。测试：SQLite 白名单表补 3 反例（`(a)?`→`(a)`、`!(x)`→`(x)`、`a?b:c`→`ab:c`）与 3 正例（表达式碎片原样保留时的删空白折叠、`（已修正）？` 全角句末例外），新增 `test_regex_quantifier_and_negation_stem_rewrites_rejected`（validate/submit 拒且 `staged_count=0`、legacy 候选 accept 拒且题干/答案/引用零写入、两类放行样本）；真库新增 `test_no_citation_regex_quantifier_rewrite_rejected_on_postgres` 六形态——a) 提交侧拒；b) 旧候选普通 accept 拒且题干/答案/引用零写入；c) `accept_edited` 按最终载荷（删量词版）拒；d) 批量 accept 拒且 `accepted_count=0`；e) `!(x)` 在提交与普通接受两侧双拒；f) 白名单变换（删空白 + 句末 `？`→`?`）无引用 accept 成功且 93155 保留（`citations_removed=0`）。全量 812 passed / 23 skipped / 281 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.61）。

### Q120: 汉字后的 ASCII 正则量词仍可被无引用排版修正删除（P1）（已关闭）

**现象**：独立纯函数核对，“正则表达式 `汉?` 可以匹配空串吗？”→“正则表达式 `汉` 可以匹配空串吗？”被 `_is_typography_only()` 判为纯排版。专用 PostgreSQL 进一步复现：先建立支持“`汉?` 可以匹配空串”的正式来源与答案 A，再用空引用 `format_fix` 删除 `?`；候选 `staged_count=1` 且普通审批成功，答案 A、旧正式来源不变，题干已变为不带可选量词的 `汉`。

**诊断**：Q119 的 `_expression_context()` 虽对未命中的表达式符号默认保留，但“左邻是 CJK 汉字”仍无条件视为断句例外。正则量词可紧跟汉字，此时左邻 `汉`、右邻最近非空白字符 `可` 均为 CJK，`?` 被丢弃；提交与审批共用该错误判据。Q119 指定的 `(a)?`、`!(x)` 路径已通过，CJK 字符后量词尚未封闭。

**建议方案**：默认保留 ASCII `?`/`!`；中文句读放行限定到明确的全角标点与可验证位置。若必须放行 ASCII 句末问号，先提供排除正则/代码表达式的判据。补 `汉?`→`汉` 纯函数与真库提交、旧候选普通接受、编辑后接受、批量接受拒绝及零部分写入回归，同时保留中文句末标点正例。详见 [第二十三轮审计报告](AiFoundationTwentyThirdAuditReport.md)。

**整改（2026-10-04 施工方）**：`_expression_context()` 的 CJK 分支改为**默认保留 ASCII**（`return char in "?!"`）——汉字在正则/代码里也是普通字符（`汉?` 量词、`值!` 逻辑非的书写变体），ASCII `?`/`!` 不再当断句丢弃；可忽略句读只剩两条：①左邻 CJK 汉字的**全角** `！？`（`什么？`/`对的！`）；②全角 `？` 且左邻全角 `）`（`（已修正）？`）。按审计裁决**弃用 `？`→`?` 换算正例、保全角句读正例**（两者与「全角句读可忽略」逻辑不可共存）。提交与审批继续共用 `_changed_evidence_fields`（错误码 `CITATION_REQUIRED_FOR_EVIDENCE`），检查点保持改题/写引用之前 ⇒ 拒绝零部分写入。测试：SQLite `test_typography_whitelist_keeps_semantic_characters` 白名单表负例补 3 条（`汉?`→`汉`、整句删量词、`？`→`?` 换算）并翻转 1 条（`。`→`?` 换算），正例收窄为删全角 `？`，新增 `test_cjk_char_regex_quantifier_stem_rewrite_rejected`（validate/submit 拒且 `staged_count=0`、legacy 候选 accept 与 `accept_edited` 双拒且题干/答案/引用零写入、删全角 `？` 正例可提交）；真库新增 `test_no_citation_cjk_quantifier_rewrite_rejected_on_postgres` 五形态（提交拒、旧候选 accept 拒零写入、`accept_edited` 按终稿拒、批量拒且 `accepted_count=0`、删全角 `？` 候选无引用 accept 成功且 93156 保留）；Q117/Q118/Q119 真库正例同步收窄。全量 814 passed / 23 skipped / 286 subtests、前端 102 passed、Ruff/compileall/vue-tsc 通过（台账 §3.63）。

### 2026-10-04 AI 第二十五轮审计

Q121 无引用字面量改写已通过独立真库复核并关闭，记录移至 [第二十五轮审计报告 §1](AiFoundationTwentyFifthAuditReport.md#1-q121-关闭归档与整改评价) 与 `AiFoundationProgress.md` §3.66。本轮新增 Q122，业务代码与既有测试未修改。

### 2026-10-05 AI 第二十六轮审计

Q122 正文刷新遗漏的指定路径通过，关闭记录移至 [第二十六轮审计报告 §1](AiFoundationTwentySixthAuditReport.md#1-本轮整改评价与-q122-指定问题归档) 与 `AiFoundationProgress.md` §3.68。哈希升级后的引用时效缺口新增为 Q123。

### Q123: 旧规范化哈希与新逐字哈希同值，原文刷新后三条审批路径误接受（P1）（已关闭）

**现象**：旧算法真实摘要下，原文“请判断下方示例的字符宽度。示例:Ａ。”同版本刷新为半角 `A`，`store_chunks()` 已写入并返回 `(1, 0)`，但提交时快照与新逐字哈希仍相同。独立 PostgreSQL 普通接受、编辑后接受、批量接受均成功，候选 accepted、题目答案从 B=否改为旧全角依据的 A=是，并新增 1 条正式引用；逐字口径初始化的对照正确返回 `CITATION_STALE` 且零部分写入。摘录为未变化的完整句子，逐字存真检查仍通过。

**诊断**：`store_chunks()` 正文不变时保留旧口径哈希，`submit_proposals()` 直接复制 `chunk_row.content_hash`，`_ensure_citations_current()` 只比较裸摘要。旧 `SHA256(宽度/空白规范化正文)` 必然等于规范化结果新正文的逐字 `SHA256`，跨口径同值并非密码学碰撞。当前新提交也可继承未升级分块的旧摘要，问题不限于历史 pending 候选。现有测试用 `"0" * 64` 模拟旧摘要，引用失效回归从逐字哈希初始化，均未覆盖真实旧口径→新口径同值方向。

**建议方案**：明确哈希算法身份/正文版本及升级边界；当前新提交基于实际正文取得可信逐字快照，不复制旧规范化裸摘要。既有候选无法证明逐字一致的旧快照显式拒绝并走驳回重提流程，不回填提交时快照。仅重算当前 chunk 哈希、保留旧候选裸摘要仍可能在后续刷新中再次同值，需同时处理旧候选有效性或算法身份。补真实旧摘要的宽度/空白跨口径同值、三条审批路径拒绝与零部分写入、新候选不继承弱快照、新口径引用正常接受回归。见 [第二十六轮审计报告](AiFoundationTwentySixthAuditReport.md)。

**整改（2026-10-05 施工方）**：按上述首选方向落地，新增迁移 `043`（head 前进到 `043`）。`source_extract.LITERAL_HASH_ALGO = "literal-sha256-v1"` 作为逐字哈希算法身份；`AiProposalCitation` 新增 `chunk_content_hash_algo`（nullable，旧行 NULL = 口径不可证明，**不回填**）。提交侧 `ai_audit.submit_proposals` 不再复制 `chunk_row.content_hash`，改为对 `chunk_row.content` 现场取 `content_hash_of()` 逐字哈希并连同算法身份落库。审批侧 `ai_review._ensure_citations_current` 改三段判定：NULL → `CITATION_HASH_MISSING`；算法身份 ≠ 逐字 → `CITATION_HASH_LEGACY`（显式拒绝、驳回重提、不落终态、不改写快照）；再以 `content_hash_of(chunk.content)` 锁内重算比对 → `CITATION_STALE`（不读 chunk 行可能仍是历史口径的 `content_hash`，避免反向误杀）。测试：`fixtures.legacy_folded_hash()` 复刻真实旧算法（U+FF01–FF5E 宽度折叠 + 空白折叠）；SQLite 覆盖提交现场快照、跨口径同值拒绝、编辑后/批量拒绝、未刷新旧行不继承弱快照；真库 `test_q123_legacy_folded_snapshot_refused_on_all_paths_on_postgres`（真实 `store_chunks()` 刷新后旧快照与新逐字摘要同值，普通/编辑后/批量 `CITATION_HASH_LEGACY`、候选 pending、零正式引用）与 `test_q123_fresh_submit_literal_snapshot_from_legacy_row_on_postgres`（旧行新提交正常接受）；`test_source_documents_live.py` 旧摘要占位改为真实旧摘要并断言跨口径同值。门禁：后端全量 823 passed / 23 skipped / 255 subtests（较上轮 +5 项）、前端 102 passed，Ruff/compileall/vue-tsc 通过（台账 §3.69）。判定权在审计方。

### 2026-09-29 AI P4 第十二轮审计复核

[第十二轮审计报告](AiFoundationTwelfthAuditReport.md) 复核 `c470269`：Q96 的条件 UPDATE 与刷新机制已阻止旧过期判定覆盖并发终态/活动更新；Q97 的取页/提交/收尾双顺序锁竞争已通过事件与锁等待观测补证，但 Q95 移库线程 `len(moves)>0` 不证明移库提交穿插在任一次 `start_run` 中。**后续验收（2026-09-29）**：`ff1d0aa` 的 Q97 补证通过，见 [验收报告](AiFoundationTwelfthFixAcceptanceReport.md)；本次在隔离库独立运行 18 项 P4 真库用例及全量 753 项通过。P4 其他 AC 与 AC-AI-36 真实 Agent 自主恢复仍单独验收。

### 2026-09-28 AI P4 第十一轮审计发现

复核 `5135c79` 的 Q93～Q95 整改，详见 [AiFoundationEleventhAuditReport.md](AiFoundationEleventhAuditReport.md)。三项指定代码路径均有实现；施工归档最终门禁为默认 pytest 666 passed / 108 skipped、隔离库 751 passed / 23 skipped、MCP harness 22 项 PASS。本轮未独立运行测试或连接数据库。新增 Q96～Q97，AC-AI-21～28 整体与 AC-AI-36 真实 Agent 自主恢复判定继续暂缓。

**整改（2026-09-28 施工方）**：Q96 代码侧关闭（惰性过期改条件 UPDATE，锁外路径不再可能覆盖并发终态/活动更新，真库三分支用例取证）；Q97 已补证（并发用例全部改为事件 + `pg_blocking_pids` 锁等待观测的确定性交错、两种获锁顺序覆盖、工作线程异常显式收集、移库账目记录，见下条状态）。无新迁移（head 保持 `040`）。门禁归档 `~/acceptance-archive/exam-system/2026-09-28-ai-eleventh-fix/`：tests/ai 真库 **17 项全绿**（新增 Q96 用例），其余车道见台账 §3.36。判定权在审计方：P4 逐条判定、AC-AI-36 真实 Agent 续跑、AC-AI-14 容量基线仍待复验/取证。

### Q96: 惰性过期在 run 行锁外写入并提交，可覆盖并发终态或活动更新（P1）（已关闭）

**现象**：`_own_run` 先通过 `_refresh_run` 判断并提交 expired，取页/收尾/候选提交随后才调用 `_lock_run`。并发完成或活动刷新可先提交，而旧请求再依据过期的 running/活动时间把 run 错误写成 expired。

**诊断**：`_refresh_run` 用普通读取判断，`run.status = "expired"; db.commit()` 没有当前状态和活动时间条件。新共享行锁只覆盖后续业务路径，不覆盖惰性过期；status、同键重放也可触发。静态高置信度，未独立双连接复现。

**建议方案**：在同一 run 行锁内按最新状态/活动时间判过期，或改条件 UPDATE 并在冲突后刷新；补 completed 不被覆盖、活跃 run 不误过期及同键重放/status 的双连接屏障用例。

**状态（2026-09-28）：代码侧关闭。** `_refresh_run` 的盲写改为**条件 UPDATE**：`UPDATE ai_audit_runs SET status='expired' WHERE id=:id AND status='running' AND last_activity_at=:读到的值`——并发收尾已提交 completed/expired 或并发取页/提交刚推进活动时间时 WHERE 不再匹配（rowcount=0），提交后 `db.refresh` 按**最新状态**判断。锁外的这条路径（取页/收尾/提交/status/同键重放全部经由 `_own_run`）从此不可能把并发写入的终态覆盖回 expired，也不会误过期刚恢复活跃的运行。真库用例 `test_stale_expiry_never_overwrites_concurrent_writer_on_postgres` 三分支：① 旧 running 快照 + 另一会话终态提交 → 过期路径返回 completed、落库仍 completed；② 旧 running 快照 + 另一会话活动时间提交 → 保持 running 不误杀；③ 无并发时真过期仍落 expired（功能不回退）。

### Q97: 新增并发用例未证明全部预期交错与获锁顺序（P2）（已关闭）

**现象**：收尾先持锁用例仅通过事件确认 finisher 持锁，再睡眠 0.3 秒；没有确认请求方已进入锁等待。反向顺序是普通顺序调用。并发移库用例靠时间碰撞，未记录实际穿插或收集线程异常。

**诊断**：顺序执行也可满足现有断言，因此施工方隔离库绿灯不能单独证明 Q93～Q95 所声明的所有竞态场景都被确定性验证。此项是证据覆盖缺口，当前实现不因此被判为错误。

**建议方案**：以事件/屏障或锁等待观测证明双方进入临界点，逐一覆盖两种提交顺序；记录实际移库交错与成员集合，显式断言工作线程无异常。

**状态（2026-09-28，施工记录）：已补证。** 三项取证改造（`test_ai_mcp_audit_live.py`）：① 新增 `_wait_for_blocked_session`（轮询 `pg_stat_activity` 的 `pg_blocking_pids`）——两个"后到者"用例都先观测到另一方**真实阻塞在 run 行锁上**（即已读旧状态并进入锁等待）才释放先持锁者，替换原先的 `sleep(0.3)` 碰时间；② Q93 时序 B（取页先提交、收尾后获锁）与 Q94 的"提交先完成"分支改为同样的确定性并发构造（持锁方等待观测信号、后到者锁后按最新状态行动，真实客户端重试模式：旧 cursor 收尾得 `AUDIT_INCOMPLETE` 后重读再收尾）；③ 工作线程全部经 `_run_in_thread` 包装，join 后统一断言零异常；Q95 移库线程记录每次已提交的归属变更（`moves` 账目）并断言 `len(moves)>0`、成员 ID 集合 ⊆ 已知题集、93001（从未移动）恒在成员内。

**复核（2026-09-29）：部分补证，启动快照场景仍待解决。** 四个取页/提交/收尾分支已实际观测阻塞并覆盖两种获锁顺序；阻塞查询尚未绑定目标会话 PID。Q95 用例仅要求至少一次移库提交，未证明提交与六次 `start_run` 中任一次的成员插入相交，也未逐次核对边界题成员归属或要求移入/移出两个方向都发生。建议以双连接屏障控制提交在成员插入前、后，断言精确成员集合与冻结总数/上界；锁等待观测绑定目标 PID。详见 [第十二轮审计报告](AiFoundationTwelfthAuditReport.md)。

**整改（2026-09-29，施工记录）：启动快照缺口已补证。** 两项（`test_ai_mcp_audit_live.py`）：① `_wait_for_blocked_session` 升级为返回等待者 PID 并支持**双身份绑定**——`expected_blocker_pid` 要求 `pg_blocking_pids` 包含持锁方连接的 `pg_backend_pid()`（证明阻塞方/持锁方确实是这一对会话），`blocked_table` 要求等待者的未授予锁落在目标表上（证明阻塞点即预期临界资源）；Q93 两个时序与 Q94 两个分支的四处调用点全部改为绑定持锁方 PID。② 新增 `test_start_snapshot_move_commit_barriers_on_postgres`（三场景确定性双连接屏障，替换 `len(moves)>0` 时间碰撞取证）：场景 1 以 `LOCK TABLE ai_audit_runs IN SHARE MODE` 挡住 start_run 首条写语句（阻塞方 PID 绑定），移库在该窗口内提交 → 成员精确等于**移库后**完整快照 {93001}；场景 2 以非成员题 93999 的行锁开启并发事务（独立连接核实 `idle in transaction`，事务横跨 start_run 全程），start_run 完整落库后才提交移库 → 成员保持启动快照 {93001, 93005}，移库不回溯改写成员；场景 3 以 `LOCK TABLE ai_audit_run_questions IN SHARE MODE` 挡住成员 INSERT…SELECT 本身（`blocked_table` 绑定等待落点），移库在语句执行中提交 → 成员集合必为**某一个完整快照**（语句级快照原子性，绝不混杂前后两态），总数/上界从成员行派生逐项相等。工作线程经 `_run_in_thread` 收集异常、join 后断言零异常且不卡死。

**验收（2026-09-29）：Q97 按第十二轮补证判据通过。** 独立复核 `ff1d0aa` 并在重置、迁移到 head `040` 的隔离 PostgreSQL 上运行 P4 真库文件 **18 passed**、全量回归 **753 passed / 23 skipped**；Ruff、后端编译、前端类型检查通过。移库在插入前/后的精确成员集合、总数、上界及锁等待 PID 绑定均满足判据。语句中场景只有一题变动，不能单凭该测试证明一般多题情况下无混合快照；此限度见 [验收报告](AiFoundationTwelfthFixAcceptanceReport.md)。

**证据限度收口（2026-09-29，施工记录）**：按验收 §3 建议把场景 3 升级为**双题反向移库**——屏障事务在成员 `INSERT … SELECT` 等待窗口内同一事务提交 93005 移出 BANK、93999（id 更大）移入 BANK（成为新上界），成员集合**精确断言**为 {93001, 93005}（启动快照）与 {93001, 93999}（移库后快照）二者之一，任何混杂形态（如 {93001, 93005, 93999} 或 {93001}）直接失败——多题并发变动下的「无混合快照」不再只靠 PG 语句快照语义背书，有了独立的确定性证据。

### 2026-09-28 AI P4 第十轮审计发现

复核 `35124c9` 的 Q88～Q92 整改，详见 [AiFoundationTenthAuditReport.md](AiFoundationTenthAuditReport.md)。终态门控、取页行锁、失败事务回滚、迁移 `040` 成员快照和预设客户端真实 HTTP 断线取证均有实现与施工归档；新增 Q93～Q95。AC-AI-21～28 整体及 AC-AI-36 真实 Agent 自主恢复仍暂缓。本轮未独立运行测试或连接数据库。

**整改（2026-09-28 施工方）**：Q93～Q95 已全部代码侧关闭——取页/收尾/候选提交统一到 `_lock_run`（run 行 `FOR UPDATE`）事务边界下、锁后重检状态；启动快照单语句化、总数从成员行派生（无新迁移，head 保持 `040`）。门禁归档 `~/acceptance-archive/exam-system/2026-09-28-ai-tenth-fix/`：ruff/compileall rc0、pytest 默认 666+、注入隔离库 747+（tests/ai 真库 16 项全绿，新增 Q93/Q94/Q95 共 4 项）、unittest OK、DRILL PASSED（head 040）、迁移车道 4 passed、MCP harness 22 项 PASS（T11 断线续跑不回退）。AC 判定权在审计方：P4 逐条判定、AC-AI-36 真实 Agent 续跑与 AC-AI-14 容量基线仍待审计方/外部取证。

### Q93: 取页加锁前检查运行状态，收尾并发后仍可能交付页（P1）（已关闭）

**现象**：取页先读 run.status 并确认 running，之后才等待 `FOR UPDATE`；获锁刷新 run 后没有重检状态。并发 finish 在此期间提交 completed，取页仍继续交付并改游标。

**诊断**：Q88 门控与 Q89 行锁分属锁前、锁后，`finish_run` 也未与取页共用锁。现有真库用例只并发两个取页，不覆盖取页/收尾竞态。静态高置信度，未独立双连接复现。

**建议方案**：在同一 run 行锁下完成取页和收尾的状态判定、游标及状态写入；锁后重检 running。补两种获锁顺序的双连接屏障和最终状态核对。

**状态（2026-09-28）：代码侧关闭。** 新增 `_lock_run`（run 行 `FOR UPDATE` + `db.refresh`）作为取页/收尾/提交共用的串行化原语：`get_audit_page` 改为**先锁后判**——锁后重检 `running`，等锁期间被并发收尾的运行同样 `RUN_CLOSED`，不再交付题目、改写游标或刷新活动时间；`finish_run` 也在 `_own_run` 之后先取同一 run 行锁，状态判定与终态写入全部在锁后进行（并发双 finish 恰有一个真正写终态，另一个看到 completed 走重放）。真库用例：`test_page_after_concurrent_finish_is_closed_on_postgres`（收尾线程先持锁并 partial 收尾提交，取页阻塞在锁上、锁后重检到 completed → `RUN_CLOSED`，全新会话核对 status=completed 且两游标不变）与 `test_finish_after_page_delivery_includes_page_on_postgres`（取页先提交、收尾后获锁 → 整库交付被确认，completed 且 checked=2）。

### Q94: 候选提交与收尾无互斥，已关闭运行可能落入新 pending 候选（P1）（已关闭）

**现象**：submit 与 finish 均先读 running，随后独立执行；finish 可先提交 completed，较慢的 submit 仍将新 batch/item 暂存并返回 staged，最终统计可能漏掉它。

**诊断**：`submit_proposals` 仅入口检查 run.status，写候选前后没有与 finish 共用 run 锁/版本条件。现有并发用例只覆盖双 submit，不覆盖 submit/finish。静态高置信度，未独立双连接复现。

**建议方案**：让新批次提交与 finish 在同一 run 锁或条件版本下串行；收尾先完成时新键 RUN_CLOSED，提交先完成时最终汇总包含新候选。补双顺序真库用例，并保留关闭后的同键重放。

**状态（2026-09-28）：代码侧关闭。** `submit_proposals` 在 `_own_run` 之后、重放检查之前取**同一 run 行锁**并刷新：收尾先提交时，提交侧锁后重检看到 completed，新键 `RUN_CLOSED` 且**零落库**（批次行也不留）；提交先完成时，收尾锁后读到的统计必然包含先落库的批次；锁后重放查询能看到并发提交者的批次——同键幂等重放在 closed 后仍然可用（AC-AI-28）。真库用例 `test_submit_and_finish_race_serialized_on_postgres`：收尾线程持锁 partial 收尾 → 提交侧锁后 `RUN_CLOSED` 且 `ai_proposal_batches` 无该键行；另一 run 先提交（1 候选）后收尾 → `candidate_count=1`；completed 后同键重放 `replayed=true`。

### Q95: 启动时总数与成员表读取不同快照，并发移库会造成不一致（P2）（已关闭）

**现象**：`start_run` 分别执行 max ID 查询、COUNT，再执行 `INSERT … SELECT` 写成员。若在 COUNT 后、INSERT 前有低 ID 题移入/移出，保存的 `snapshot_question_count` 与实际成员行数可不同；进度可超过分母或 missing 被掩盖。

**诊断**：迁移 `040` 固定了启动后成员范围，但多语句启动过程没有统一快照/锁。现有移库用例都在 start 返回后修改题库，没有覆盖启动中的并发写入。静态高置信度，未独立并发复现。

**建议方案**：从实际插入成员行数计算冻结总数，并明确 max ID/成员的同一快照时点，或在可证明的隔离/锁边界内完成；补 COUNT 与 INSERT 之间移入/移出的双连接用例。

**状态（2026-09-28）：代码侧关闭。** `start_run` 重构为：run 先以 `max_question_id=0`/`snapshot_question_count=0` 占位 flush，随后**单条** `INSERT … SELECT` 同时定上界（`id <= (SELECT max(id) …)` 子查询与成员行在同一条语句、PG 语句级快照）并冻结成员；`snapshot_question_count` 与 `max_question_id` 改从**实际插入的成员行**派生（`count(*)`/`max(question_id)`）——冻结总数恒等于成员行数，COUNT 与成员之间不再有可被并发移库穿插的窗口，进度永不超分母。真库用例 `test_start_snapshot_matches_member_rows_on_postgres`：并发移库线程反复在两库间移动边界题 93005 制造穿插窗口，6 次 `start_run` 逐一断言 `snapshot_question_count == 成员行数`、`max_question_id == 成员行上界`，收尾取页交付数 ≤ 冻结分母。

### 2026-09-26 AI P4 第九轮审计发现

复核 `23a4801` 的 Q82～Q87 整改，详见 [AiFoundationNinthAuditReport.md](AiFoundationNinthAuditReport.md)。指定修复及归档门禁有对应实现/日志；新增 Q88～Q92。AC-AI-21～28 整体判定与 AC-AI-36 真实续跑验收仍暂缓。本轮未独立运行测试或连接数据库。

**整改（2026-09-26 施工方）**：Q88～Q92 已全部代码侧关闭（迁移 `040` 成员快照；终态门控、并发行锁、失败事务回滚、真实 HTTP 断线续跑取证，见下各条状态）。门禁归档 `~/acceptance-archive/exam-system/2026-09-26-ai-ninth-fix/`：ruff/compileall rc0、pytest 默认 **666 passed / 104 skipped / 185 subtests**、注入隔离库 **747 passed / 23 skipped / 222 subtests**、unittest **OK (skipped=102)**、迁移演练 **DRILL PASSED（head 040）**、迁移车道 4 passed、全链路演练 rc0、MCP harness **22 项 PASS**（含 T11 真实 HTTP 断线续跑）。AC 判定权在审计方：P4 整体判定、AC-AI-36 真实 Agent 续跑与 Q86 容量基线（归 AC-AI-14）仍待审计方复验。

### Q88: 已完成或过期的 run 仍可取页并改写游标（P1）（已关闭）

**现象**：`get_audit_page` 没有 run.status 门控；completed/expired run 仍可取页并更新交付/确认游标和活动时间。部分收尾后继续取页还可能破坏 finish 同游标重放条件。

**诊断**：`_own_run` 只校验属主并执行惰性过期；取页直接进入游标分支和 `db.commit()`。现有用例没有终态后取页的负向断言。静态高置信度，未独立复现。

**建议方案**：取页只接受 running；completed/expired 只读保留 status/既有结果，不能推进状态。补部分收尾、过期后取页及重放稳定性用例。

**状态（2026-09-26）：代码侧关闭。** `get_audit_page` 开头强制 `run.status == "running"` 门控：completed/expired（含惰性过期转出的 expired）取页一律 `RUN_CLOSED`，结束的运行经 get_audit_status 只读查看进度与统计，不再交付题目、推进游标或刷新活动时间。用例：SQLite `test_terminal_run_page_gated_and_finish_replay_stable`（部分收尾后取页 RUN_CLOSED、两游标与 status 不变、同游标 finish 重放 `replayed=true`）、`test_expired_run_page_gated`（超期转 expired 后取页 RUN_CLOSED）；原 `test_closed_run_stays_readable_without_rewind` 的期望由 INVALID_CURSOR 改为 RUN_CLOSED。

### Q89: 同一 run 并发取页可互相覆盖交付游标（P1）（已关闭）

**现象**：两个会话同时从 cursor=0 分别以 limit=1/2 取页，可各自返回不同 next_cursor；最后提交者覆盖交付游标，另一客户端回传已收到的 next_cursor 会得 INVALID_CURSOR。

**诊断**：`_own_run` 普通读取，`get_audit_page` 判读状态后无条件写回，没有 run 行锁或条件更新。当前真库 Q82 用例仅顺序重试，无同 run 双连接并发。静态高置信度，未独立并发复现。

**建议方案**：同一事务锁住 run 或用版本比较交换；并发相同 cursor 应返回同一页或可恢复结果。补不同 limit、乱序应答和超时重试的双连接用例。

**状态（2026-09-26）：代码侧关闭。** `get_audit_page` 在游标判定前对 run 行 `SELECT … FOR UPDATE` 并 `db.refresh`（SQLite 车道忽略 FOR UPDATE，行为退化为顺序执行、语义不变）：后到者在锁上等待，读到的 confirmed/delivered 已包含先到者的交付，未确认页的幂等重取语义保证**任一成功响应的 cursor 都不失效**。用例：真库 `test_concurrent_page_fetch_same_cursor_on_postgres`（双连接 Barrier 同 cursor=0、不同 limit=1/2 → 同一已交付页、其一 redelivered=true、next_cursor 一致；回传后按剩余成员推进直至空页，全程无 INVALID_CURSOR；断言以实际交付页为基准、不依赖线程调度顺序）。

### Q90: 收尾失败后的游标变更会随 MCP 审计提交（P2）（已关闭）

**现象**：`finish_run` 在检测未读题目前已改写两个游标，随后抛 `AUDIT_INCOMPLETE`；MCP 分发层捕获业务错误后写审计并 `db.commit()`，可能把失败收尾的状态改动一并持久化。

**诊断**：完整性检查晚于 run 字段赋值；工具错误路径没有回滚，`record_audit` 使用同一 Session 提交。静态高置信度，未独立连库复现。

**建议方案**：先完成只读校验再改状态，或业务错误后回滚再写审计；补真实 MCP 请求错误前后游标及 status 不变的断言。

**状态（2026-09-26）：代码侧关闭。** 双保险：① `finish_run` 重排为「先 prospective 只读校验（完整性判定发生在会话尚无任何 run 变更时）、后赋值游标并 completed」；② MCP 分发层 `except ToolInputError` 分支在写审计前 `db.rollback()`，失败工具留下的状态改动不再被审计提交夹带落库。用例：SQLite `test_failed_finish_keeps_cursors_unchanged`（AUDIT_INCOMPLETE 后 `db.expire_all()` 验证两游标与 status 不变）；真库 `test_incomplete_finish_via_mcp_keeps_cursors_on_postgres`（经 `_handle_payload` 请求入口断言 isError 信封 `error.code=AUDIT_INCOMPLETE`，全新 Session 核对 confirmed=0、delivered=首页 next_cursor、status=running）。

### Q91: 冻结题目总数但未冻结成员，移入低 ID 题可进入旧 run（P2）（已关闭）

**现象**：run 只存最大 ID 与启动时 COUNT。运行中把别库的低 ID 题移入本库，旧 run 会分页到新成员；已查数可超过冻结总数，`missing_question_count` 的 `max(0, ...)` 掩盖变化。

**诊断**：分页、进度与完整性仍按当前 `bank_id` + ID 上界过滤，数量快照不能识别成员交换。Q87 用例仅覆盖删除/移出，不覆盖移入。

**建议方案**：明确题目成员的快照语义；持久化成员或归属版本并据此分页/统计。补低 ID 移入、移出与移入同时发生、总数不变但成员替换用例。

**状态（2026-09-26）：代码侧关闭。** 新增**成员快照**：迁移 `040` 建 `ai_audit_run_questions`（`(run_id, question_id)` 复合 PK；question_id 无题目外键——删除/移库后成员行保留供 missing 披露；随 run CASCADE 删除），`start_run` 以 `INSERT … SELECT` 一次性冻结启动时成员（旧行回填）；取页、`checked_count` 与 `_live_counts` 全部改按「成员快照 ∩ 现存题目」查询——移入者（无论 ID 高低）不在成员内，永远进不了旧 run。用例：SQLite `test_move_in_low_id_never_enters_run`、`test_move_out_and_move_in_together`（移出+移入同时发生：missing=1、remaining=1、checked=1）；真库 `test_membership_freezes_scope_on_postgres`（成员 93001 移出 + 别库 93999 移入 → 重取页只显 93005、missing=1、remaining=1、finish 完整且 checked=1）。

### Q92: Q82 丢包用例未经过真实 HTTP 传输（P2）（已关闭）

**现象**：`test_redelivery_and_finish_replay_on_postgres` 通过同进程 `_handle_payload` 直接调用并忽略第一次返回，随后顺序重调；真实 HTTP harness 16 项没有取页丢包/续跑。

**诊断**：现有用例证明协议/数据库层可按旧 cursor 重取，但没有连接断开、客户端重连和真实 Agent 恢复证据。第八轮审计要求的真实 HTTP 故障注入尚未满足。

**建议方案**：在隔离 PostgreSQL + 回环 uvicorn 下做提交后断线、重连、status 与旧 cursor 重取的端到端演练，归档请求/审计/题目 ID 集合；AC-AI-36 另需真实 Agent 续跑。

**状态（2026-09-26）：代码侧关闭（真实 Agent 续跑仍待 AC-AI-36 验收）。** `scripts/mcp_agent_live_test.py` 新增 `phase_audit_resume`（T11a～T11f）：回环 uvicorn + 隔离 PostgreSQL 上，`_send_and_drop` 以原始 socket 发送 get_audit_page 后**不读响应即断开**（发送后短暂等待，确保服务端读完请求体并提交——立即关闭会让 uvicorn 在读 body 阶段撞 ClientDisconnect、工具从未执行，注入失真）；随后新连接按 status 轮询确认点前移 → 旧 cursor 幂等重取丢失页（`redelivered=true`）→ 确认后取空页 → finish completed 且 checked=交付题目数；各步 cursor 与最终题目 ID 集合写入报告 JSON `audit_resume` 证据。harness 配套升级：seed 改双令牌（`sources:read` 供 T6/T7 资料检索、`proposals:write` 供审计链——取页要求 ≥ questions:read，单一令牌会被 SCOPE_NOT_ALLOWED 拒绝）；工具级错误负载直接打到 stdout 便于取证排障。实测 22 项全 PASS（含 T11 六步断线续跑）。

### 2026-09-25 AI P4 第八轮审计发现

复核 `ad2bf66` 的 Q75～Q81 整改，详见 [AiFoundationEighthAuditReport.md](AiFoundationEighthAuditReport.md)。Q75/Q76/Q78/Q79/Q80 指定路径有实现与归档证据；Q77 的丢页恢复和 Q81 的完整清理尚未收口。Ruff 归档有 3 个 F401。本轮未独立运行测试或连接数据库。

### Q82: 分页响应丢失后旧游标被拒且题目不可重取（P1）（已关闭）

**现象**：`get_audit_page` 在返回题目之前提交新游标；响应丢失后以旧 cursor 重试得 `INVALID_CURSOR`，status 只给新 cursor，不提供丢失页。

**诊断**：服务端把“已查询”当成“Agent 已收到并检查”；进度随游标前移，AC-AI-36 的续传会跳题。静态高置信度，未故障注入实测。

**建议方案**：幂等重取相同页或增加独立确认检查点；补数据库提交成功但响应丢失后的真实 HTTP 续跑用例。

**状态（2026-09-25）：代码侧关闭。** 游标改**确认制**：`ai_audit_runs` 新增 `confirmed_cursor_question_id`（迁移 `039`，旧行回填为原游标）。回传上一页 `next_cursor` = 确认已处理并交付下一页；响应丢失时重传旧游标（= 已确认边界）**幂等重取同一页**（按 `(confirmed, delivered]` 确定性 ID 区间重放，`redelivered=true`，进度不动）；倒退越过确认点/跳页仍 `INVALID_CURSOR`。`checked_count` 与 finish 完整性均基于已确认游标；finish 传最后交付游标自动确认，运行完成后同游标重试幂等返回原终态（`replayed=true`）。故障注入用例：SQLite `test_redelivery_after_response_loss_is_idempotent` / `test_finish_replay_after_response_loss`，真库 `test_ai_mcp_audit_live.py::test_redelivery_and_finish_replay_on_postgres`（重取同页 → status 续跑 → finish → 重放）。终态/并发/失败事务及真实 HTTP 取证边界另见 Q88～Q90、Q92。

### Q83: Ruff 原始日志失败但施工台账称门禁全绿（P1）（已关闭）

**现象**：`gate-ruff-compileall.log` 报 3 个 F401：新真库测试文件的两个 SQLAlchemy 导入与一个 guard 导入未使用；台账 §3.31 原记 Ruff 全绿。

**诊断**：日志仅显示后续 compileall 的 `rc0`，不能证明 Ruff 成功；pytest/迁移通过记录可独立保留。

**建议方案**：去掉未用导入，独立重跑 Ruff 并归档退出码；更正原台账结果，追加新日志，不覆盖原始证据。

**状态（2026-09-25）：代码侧关闭。** 三个未用导入已删除；隔离环境重跑原命令 `ruff check app tests ../scripts`，**独立退出码 rc=0**（新日志 `~/acceptance-archive/exam-system/2026-09-25-ai-eighth-fix/gate-ruff.log`，与 compileall 分开归档）。第七轮原始失败日志保留在 `2026-09-24-ai-seventh-fix/gate-ruff-compileall.log` 未覆盖；台账 §3.31 的 Ruff 行已更正为"失败 + 修复记录"。

### Q84: MCP 演练清理未覆盖同属主外部令牌和 P4 暂存外键（P2）（已关闭）

**现象**：`purge_script_owned` 删除固定管理员用户名下全部令牌，且先删题目、未处理其 proposal。相同管理员的其他令牌会误删；已有候选时 `ai_proposal_items.question_id` 的 `RESTRICT` 会阻断清理。无候选时旧 run 也因 token/bank 被删而留无属主记录。

**诊断**：用户名和题库名前缀不是单次脚本创建实体的精确 ID；现有测试只有不同管理员的外部数据，没有 run/proposal。外键阻断为静态推断，未独立真库复现。

**建议方案**：记录脚本创建的 ID 或专属运行标记，按依赖顺序清理 run/候选/引用与题目；补同名管理员令牌、已有候选后重跑、旧 run 不残留的隔离库用例。Q81 的全表删除已消除，完整关闭暂缓。

**状态（2026-09-25）：代码侧关闭。** 令牌清理改「属主 + 前缀标记」双条件：实测令牌由脚本自建、明文以 `mcp_live_` 开头（`TOKEN_OWNER_MARKER` 命名空间，正常签发渠道的随机前缀不会撞上），同名管理员的未标记令牌/审计不再被误删。候选链按引用依赖**先**清 citations → items → batches → runs 再删题目/绑定/题库（RESTRICT 外键不再阻断，旧 run 不残留）。用例：SQLite `test_purge_clears_proposal_chain_before_questions` + 同名管理员未标记令牌幸存断言；真库 `test_mcp_agent_live_seed.py::PurgeScriptOwnedPostgresTests`（RESTRICT 强制下的属主边界、已有候选后重跑清理、旧 run 不残留，幂等预清理可重复执行）。

### Q85: 候选 after 的 options/tags 嵌套值未做结构校验（P2）（已关闭）

**现象**：`after={"tags":[1,"x"]}` 或选项值为嵌套对象时，顶层类型检查可通过；规则层不查标签元素，选项值先转字符串。其余字段有效时候选可得到 `can_submit=true`、`can_batch_accept=true`。

**诊断**：白名单只限定 dict/list 容器；正式读取 schema 使用 `list[str]` 标签，哈希函数会排序标签。P5 尚未实现，当前未写坏正式题目。

**建议方案**：按题型校验 `options` 键/值与 `tags: list[str]`，validate/submit 共用；P5 接受前复核，补非法嵌套与合法结构用例。

**状态（2026-09-25）：代码侧关闭。** `_validate_item` 在顶层白名单/类型检查后增加嵌套结构校验 `_after_structure_issues`（`AFTER_FIELD_STRUCTURE_INVALID`）：`options` 键须为非空字符串、值须为字符串，`tags` 元素须为字符串 —— validate 与 submit 共用同一入口。P5 接受前的复核属 P5 范围（实现时须再校验）。用例：`test_after_nested_structure_is_checked`（对象选项值/列表选项值/混合类型标签/None 标签全部拒绝 + 合法字符串选项与标签放行 + submit 层同样拒绝）。

### Q86: P4 状态统计无界加载运行的全部候选（P2）（已关闭）

**现象**：`_live_counts` 每次 status/finish 用 `.all()` 取回一个 run 的全部候选风险标记。单批有上限，批次数无上限。

**诊断**：Q75 的 PostgreSQL JSON 分组错误已修复；服务层统计成本仍随累计候选线性增长。少量候选真库用例不能证明容量目标。

**建议方案**：改为 PostgreSQL 可用的聚合或持久计数；在 AC-AI-14 容量基线中记录大量批次下的时延和内存。

**状态（2026-09-25）：代码侧关闭（容量取证归 AC-AI-14）。** `_live_counts` 在 PostgreSQL 上改为**单条聚合 SQL**（`count(*) FILTER (WHERE kind=…)` + `risk_flags::jsonb @>` 包含判断），不再把该 run 的候选行物化进应用内存；SQLite 测试车道保留有界流式循环，两车道返回形状一致。真库证据：`test_ai_mcp_audit_live.py::test_aggregate_counts_many_batches_on_postgres`（4 批次 × 3 项累计 12 候选，status/finish 计数与逐行口径一致，含 0/1/双标记组合）。大量批次下的时延/内存基线仍按审计建议归入 AC-AI-14 容量取证（未执行项）。

**补充（2026-09-29）：容量取证已执行（AC-AI-14，§3.39）。** 隔离库单 run 累计 200 批 × 5 项 = 1,000 候选：`get_audit_status` 30 次 P50 13.31ms / P95 15.92ms / max 20.62ms，**tracemalloc 峰值 ≤0.057MB、RSS 增量 ≤0.31MB**（单条聚合路径、无逐行物化的直接证据）；`finish_bank_audit` 34.5ms、completed、candidate_count=1000。工具 `scripts/ai_capacity_baseline.py` 可复跑，报告归档 `~/acceptance-archive/exam-system/2026-09-29-ai-capacity-baseline/`。同轮顺带实测并修复了 `_semantic_candidates` 的两个查询规划器坑（见台账 §3.39），语义腿 30 倍提速。

### Q87: 题目数量快照未持久化，运行中删题会缩小完整性分母（P2）（已关闭）

**现象**：run 只存 `max_question_id`；`snapshot_question_count` 和 `checked_count` 按当前题目重新 COUNT。运行中删题/移库会改写总数与已查数，可在未读取该题时判完整。

**诊断**：ID 上界只排除后来新增题目，不冻结启动时的题目成员/数量；现有用例只检验静态稀疏 ID。

**建议方案**：持久化启动时总数/成员或记录运行中消失的题目；在 status/finish 披露变更，补并发删除/移库用例。

**状态（2026-09-25）：代码侧关闭。** `start_run` 把快照题目总数**冻结**进 `ai_audit_runs.snapshot_question_count`（迁移 `039`，旧行按 `(bank_id, id <= max_question_id)` 回填 COUNT）；status/finish 的分母不再实时 COUNT，运行中删除/移库以 `missing_question_count = 快照总数 - 范围内存存题目数` 单独披露，finish 完整性改按「快照内尚未确认读取的**现存**题目数（`remaining_question_count`）」判定 —— 现存未读为 0 即完整，消失计数照报，不再静默缩小分母。用例：SQLite `test_missing_questions_disclosed_not_silent`（运行中删 1 题 + 移库 1 题 → 分母冻结、missing=2、finish 完整且披露）；真库 `test_deleted_question_disclosed_on_postgres`。题目成员未冻结的移入边界另见 Q91。

### 2026-09-24 AI P4 第七轮审计发现

审计基线 `0cf9c1c`，完整证据与整改顺序见 [AiFoundationSeventhAuditReport.md](AiFoundationSeventhAuditReport.md)。Q72～Q74 的指定整改维持关闭；Q75～Q81 已按报告 §4 顺序完成代码侧整改（先 Q75/Q76 → 再 Q77～Q79 → 隔离 PG 真实闭环复验 → Q80/Q81），逐项证据见各条状态；AC-AI-21～28 的完整判定权在审计方。

### Q75: PostgreSQL 对 JSON 风险标记分组导致状态与收尾失败（P1）（已关闭）

**现象**：迁移 `037` 将 `ai_proposal_items.risk_flags` 建为 `sa.JSON()`；`ai_audit._live_counts()` 用 `GROUP BY kind, risk_flags`，`get_audit_status` 与 `finish_bank_audit` 均调用该查询。

**诊断**：PostgreSQL 的 `json` 不具备 GROUP BY 所需的相等比较运算符；SQLite 用例可通过，但 P4 新增测试均是 SQLite，既有真库用例只覆盖 run 创建和 search/read，没有执行状态/收尾写链。此为静态高置信度运行风险，本轮未独立连库复现。

**建议方案**：改为不按 JSON 列分组的统计 SQL 或可比较的持久化结构；隔离 PostgreSQL 对 0/1/多种风险标记的候选实跑 status/finish 并核对计数。

**状态（2026-09-24）：代码侧关闭。** `_live_counts()` 改为按行取回 `(kind, risk_flags)` 后在服务层计数，不再按 `json` 列 GROUP BY（SQLite 与 PG 同一条代码路径）；隔离 PG 上 0/1/多种风险标记组合的 status/finish 计数实跑核对（`test_ai_mcp_audit_live.py::test_risk_flag_counts_on_postgres`），全链闭环含混合批次统计。累计候选的无界物化另见 Q86。

### Q76: run 快照检索在排序后过滤且停用语义不一致（P1）（已关闭）

**现象**：`search_bank_sources_tool()` 调检索服务时未传 `snapshot_version_ids`，只对已截断的 top_k 结果做快照过滤；新绑资料占据前 k 名时旧运行可返回不足 k 条甚至空结果。旧资料停用后 search 重新按当前绑定范围判 unavailable，而 read 仍按旧 run 快照允许读取。

**诊断**：检索服务已有 `snapshot_version_ids` 参数，但工具层未使用。当前实现与“停用资料只影响新运行”的 P4 快照口径不一致，两种读取工具互相矛盾。

**建议方案**：明确停用后的访问策略，并在候选检索/排序前收窄快照；让 search/read 使用统一策略。补新版本高分挤占 top_k、旧版本停用、后来新增绑定的双工具用例。

**状态（2026-09-24）：代码侧关闭。** `resolve_scope()` 新增 `snapshot_strict` 语义：快照即范围、在候选检索与排名前生效、不回查实时绑定；`search_bank_sources_tool` 传入快照并移除排序后过滤，响应 `source_status` 以运行快照为准 —— search/read 对停用资料语义一致（停用不影响已启动运行，新运行两者都 unavailable）。补 `top_k=1` 新版本高分不挤占、停用后双工具一致性两组用例（SQLite 车道 `test_ai_mcp_audit.py`）。

### Q77: 审计游标可伪造完成，检查数误用最大题目 ID（P1）（已关闭）

**现象**：未读任何页的运行可直接 `finish_bank_audit(cursor=max_question_id)` 并被标记完整；从旧 cursor 重读还会倒退服务端游标。统计以 `cursor_question_id` 作为 `checked_count`、以 `max_question_id` 作为无原文跳过解析数，题目 ID 不连续时虚高。

**诊断**：`finish_run()` 只校验调用者游标的范围，不与服务端分页进度核对；`get_audit_page()` 每次覆盖游标而非单调推进；`_live_counts()` 混用了 ID 值和题目数量。`bool(partial)` 对字符串 `"false"` 也判 true。

**建议方案**：服务端维护单调游标与真实已遍历数量，finish 只认服务端分页记录；严格校验 partial 的布尔类型，使用题库快照真实题目数统计跳过解析。补稀疏 ID、未读页直接 finish、重复页和非法 partial 用例。

**状态（2026-09-24）：代码侧关闭。** `get_audit_page` 的 cursor 必须等于服务端单调游标（倒退/跳页 `INVALID_CURSOR`）；`finish_run` 只接受与服务端一致的游标、完整性判定基于 `checked_count` vs `snapshot_question_count`（真实 COUNT）、`partial` 严格布尔校验；无原文跳过数与已读数均基于快照题目计数。补未读页 finish、重读旧页、稀疏 ID（含另一题库占位更高 ID）、非法 partial 四组用例，并在隔离 PG 复验。响应丢失后的续跑和题目数量快照漂移另见 Q82/Q87。

### Q78: 候选提交并发幂等未覆盖 flush 冲突且重放丢逐项结果（P1）（已关闭）

**现象**：批次与 item 的唯一约束冲突可在 `db.flush()` 阶段发生，但异常处理只包住后面的 `db.commit()`；同键并发可能返回 `INTERNAL_ERROR`。顺序重放时只从已暂存行重建 `staged` 结果，原调用的 rejected/duplicate 项消失。

**诊断**：`submit_proposals()` 的两处 flush 位于 try 之外；`_batch_result()` 未持久化完整批次响应。现有单条成功重放用例不能覆盖混合批次与真库双连接并发。

**建议方案**：将 flush 纳入可回滚、可辨认的唯一冲突处理；分别处理批次与条目键冲突，并持久化逐项提交结果以原样重放。补隔离 PostgreSQL 并发屏障和成功/拒绝/重复混合批次用例。

**状态（2026-09-24）：代码侧关闭。** 批次 flush 与逐项 flush 均纳入明确冲突处理：批次键冲突回滚后整体重放；条目键冲突用 SAVEPOINT 隔离单条、改报 duplicate（指向并发赢家的 proposal），批次与条目分别处理。逐项结果（含 rejected/duplicate）持久化到 `ai_proposal_batches.item_results`（迁移 `038`），同键重放原样返回。隔离 PG 双连接屏障：同批次键并发（赢家落库/输家 replayed=true、结果逐项一致）与同条目键跨批次并发（duplicate 指向同一 proposal、库内仅一行）均有用例；混合"成功＋拒绝"批次重放用例在两条车道落地。

### Q79: 候选内容与修改前快照未由服务端验证（P2）（已关闭）

**现象**：带正确 base hash 的 `candidate.after={"content":""}`、无效答案或未知字段可通过当前校验并成为 pending；`can_batch_accept` 可能仍为 true。`candidate.before` 可为空或由 Agent 伪造，入库前未和真实题目核对。

**诊断**：`_validate_item()` 只验证 after 为非空对象，确定性规则运行于原题而非候选；`submit_proposals()` 直接把客户端 before 存入 `before_snapshot`。这无法保证 §5.8 的“修改前完整快照”，也会给 P5 审核传递错误的候选有效性信号。

**建议方案**：定义可修改字段白名单与题型结构，组合 after 后运行确定性校验；before 快照由服务端生成。补空题干、非法答案、未知字段和伪造 before 的 validate/submit 双层用例，P5 不直接信任现有 `can_batch_accept`。

**状态（2026-09-24）：代码侧关闭。** `candidate.after` 白名单（`content/options/answer/explanation/tags`）+ 逐字段类型检查（`AFTER_UNKNOWN_FIELD` / `AFTER_FIELD_TYPE_INVALID`）；after 应用到原题副本后复检确定性规则 —— 引入新问题为 error（`AFTER_RULE_VIOLATION`），未修掉的原有问题降为 `AFTER_PREEXISTING_ISSUE` 警告；`candidate.before` 由服务端从当前题目构造（含当前基线哈希），客户端伪造值被忽略。空题干/答案不在选项/未知字段/伪造 before 的 validate/submit 双层用例已补。嵌套结构校验缺口另见 Q85。

### Q80: P4 API 与迁移变更未同步工程文档（P2）（已关闭）

**现象**：`docs/DEVELOPMENT.md` 仍描述 MCP 为 P3 四个只读工具、`search/read` 输入是 `bank_id`、P4 run 快照属未来阶段，且 AI 分支迁移 head 记录停在 `035`；当前代码已是 10 工具、`run_id` 输入与迁移 `037`。

**诊断**：P4 是 API、数据模型与架构变更，但对应提交未同步工程文档，违反 `AGENTS.md` 的文档同步要求。读者可能按过时契约接入 MCP 或准备迁移。

**建议方案**：在 P4 整改提交中同步 `docs/DEVELOPMENT.md` 的当前 MCP 工具、scope、run 快照、迁移 head 与发布边界，并在需求台账中留变更记录；不改写旧阶段的历史实测。

**状态（2026-09-24）：代码侧关闭。** `docs/DEVELOPMENT.md` 新增 P4 章节：10 工具面与 scope 层级、`search/read` 的 `run_id` 快照语义（Q76 收口后）、服务端游标契约、迁移 head `038` 与发布边界；不改写旧阶段历史记录。

### Q81: MCP 实测驱动全表清理测试库令牌和审计记录（P2）（已关闭）

**现象**：`scripts/mcp_agent_live_test.py::seed()` 在通过测试库目标守卫后，无条件执行 `db.query(McpAuditEvent).delete()` 和 `db.query(McpAccessToken).delete()`；固定题库 ID 已存在时还改名并删除其全部资料绑定。

**诊断**：守卫保证不接触生产库，但不保证隔离测试库只有该脚本的数据。复用共享测试库运行脚本会删除其它用例/Agent 的令牌与审计历史，并覆盖同 ID 题库的绑定；迁移 `037` 的既有 run 还可能因令牌被删变成无属主、无法续跑。

**建议方案**：运行前要求专用空库或专用 namespace，并在脚本层强制检测；更稳妥的是只清理本次脚本创建的 token、audit、题库绑定等实体，不使用全表删除。增加“预置外部令牌与审计行后运行，外部行不变”的隔离库用例。

**状态（2026-09-24）：代码侧关闭。** `seed()` 改为 `purge_script_owned()` 定向清理：只删 harness 管理员用户名（`mcp-agent-live-admin`）名下的令牌及其前缀对应的审计事件、名称命中前缀的实测题库及其题目/绑定；每轮创建带随机后缀的新题库，不再全表删除、不再覆盖固定 ID 题库。「预置外部令牌/审计/题库后清理，外部行不变」用例落在 `tests/ai/test_mcp_agent_live_seed.py`（含无脚本数据时的空操作用例）。同名属主与 P4 暂存外键缺口另见 Q84。

### 2026-09-24 AI 双 worker 演练复评发现

对 `d75b9e3` 的新增脚本、归档日志与项目发布前置复评，详见 [AiFoundationRoundAssessment.md](AiFoundationRoundAssessment.md)。Q72～Q74 均待处理；已通过的 10 项实际路径证据保留，演练宣称的持锁冻结分支尚未取得证据。

### Q72: 全链路演练 Python 入口没有测试库目标守卫（P0）（已关闭）

**现象**：`ai_fullchain_drill.py` 直接从 `DATABASE_URL` 创建 engine，`main()` 只检查变量非空；随后创建资料/profile/任务、启动 worker，并以全表 UPDATE 拨旧所有 `running` 任务心跳。脚本文档给出直接 Python 调用方式。

**诊断**：shell wrapper 从受控 `ai_test_env.sh` 取测试库 URL，因此已有成功日志没有生产连接迹象；但直接入口未调用 `tests.ai.guard.check_database_target()`/`require_ai_test_target()`，误传生产 URL 时会先连接并写入，违反 AC-AI-03“测试环境不能连接生产库”的要求。全表心跳更新还会触及目标库的其它运行任务。

**建议方案**：Python 入口在 `create_engine()` 之前校验实际 `DATABASE_URL` 的回环主机和精确测试库名，并校验存储根；负向用例断言错误目标零连接、零 worker 启动。把拨过期 UPDATE 限定到本轮冻结 job ID。

**状态（2026-09-24）：已关闭（代码侧）。** `ai_fullchain_drill.py` 的 `main()` 在创建 engine、启动任何 worker **之前**强制调用 `tests.ai.guard.check_database_target()`（回环地址 + 精确测试库名 + 生产库名黑名单），存储根在创建后、任何连接前过 `check_storage_root`；校验不过退出码 3，零连接零写入。app/guard 依赖全部**惰性导入**，负向用例在默认 SQLite 车道加载驱动模块不触发 Settings。`force_stale()` 限定到**本轮冻结的单个 job ID**（`WHERE id = :id AND status = 'running'`），不再全表 UPDATE。负向用例：`tests/ai/test_fullchain_drill_guard.py::DrillTargetValidationTests`（缺失 URL/生产库名/局域网主机/错误库名四类拒绝 + 隔离库 URL 通过）与 `DrillCheckRecordingTests`（Q74 的 `check(False)` 记录）。

### Q73: 持锁冻结时演练无法走到击杀后二次回收（P1）（已关闭）

**现象**：阶段 1 `SIGSTOP` A 后立即执行全表 `force_stale()`；若 A 正持任务行锁，该 UPDATE 会等待冻结进程释放锁。即使该步返回，脚本还在“若仍 running 则 SIGKILL”判断之前调用 `wait_all_terminal(300)`，冻结任务不可能终态，判断不可达。

**诊断**：代码注释和施工记录声称“冻结时持锁/不持锁两分支都收敛”，实际归档只记录 A 冻结在 extract 后由 B 直接接管，没有进入 SIGKILL 后二次回收分支。因此 10 项 PASS 不能证明持锁冻结场景。若真命中持锁点，脚本可能无期限等待 SQL 锁，或先等 300 秒后异常退出。

**建议方案**：将冻结 job 的探测/拨旧限定到单行并加数据库语句超时；识别持锁时先击杀 A 释放锁，再拨旧并等待 B 接管。把持锁与非持锁场景各做成确定性演练并分别归档。

**状态（2026-09-24）：已关闭（代码侧）。** 持锁/非持锁拆成**两条确定性演练**（阶段 1a/1b），不再依赖 SIGSTOP 时机随机命中：**1a 非持锁**——桩服务挂起 embedding 请求，worker 必然停在 embed 调用里（Q70 的持锁核验在 embed 之后，该窗口无行锁），带 `lock_timeout=2s` 的单行拨过期立即成功（反证不持锁），worker-b 重领收尾；**1b 持锁**——driver 先以独立会话 `claim_next` **真实领取**并提交（等价冻结 worker 已提交的 claim），再用第二条连接 `FOR UPDATE` 持住该行（等价冻结在 `assert_leased(lock=True)` 窗口），带 `lock_timeout=2s` 的拨过期**实测被锁阻塞 2.0s**（`LockNotAvailable`，锁保护直接证据），释放锁（= worker 死亡）后拨过期成功、worker-b 接管收尾、业务行精确。upload→claim 的竞态用 SIGSTOP/SIGCONT 冻结 b 消除。14 项判定全 PASS，归档 `~/acceptance-archive/exam-system/2026-09-24-ai-fullchain-drill/fullchain-drill.log`。

### Q74: 判定 FAIL 仍删除 worker 日志与临时现场（P2）（已关闭）

**现象**：`self.check()` 仅记录 False；`run()` 在汇总 False 之前先执行 `shutil.rmtree(self.tmp)`，随后才输出 `DRILL FAILED`。

**诊断**：普通判定失败不会进入 `except` 的“保留现场”路径；用于排查的 worker 日志先被删除，与脚本注释和演练可复核要求不符。

**建议方案**：先汇总判定，全部 PASS 才清理；FAIL 时保留并归档 worker 日志路径。补 `check(False)` 的本地负向用例。

**状态（2026-09-24）：已关闭（代码侧）。** `run()` 改为**先汇总全部判定再决定清理**：全部 PASS 才 `rmtree` 临时现场；FAIL/异常一律保留（`traceback.print_exc()` 即时可见），并把 worker 日志拷贝进 `--archive-dir` 归档目录（wrapper 已传入）。负向用例 `tests/ai/test_fullchain_drill_guard.py::DrillCheckRecordingTests` 断言 `check(False)` 只记录不抛异常。排障实战验证：首轮 1b 阶段异常退出时现场完整保留（`/tmp/ai-fullchain-9gg0mw3w`），worker 日志可直接查证。

### 2026-09-24 AI 基础建设第四轮审计发现

第四轮报告见 [AiFoundationFourthAuditReport.md](AiFoundationFourthAuditReport.md)，复核整改提交 `79c3222`。Q70～Q71 为本轮静态审计发现，**均已关闭（代码侧）**（2026-09-24 整改，隔离 PostgreSQL 双连接用例与 SQLite/API 车道同步落地）。Q65/Q66 的指定场景测试已落地，本轮发现的并发交错与合法交接窗口也已补测。

### Q70: 租约核验不锁任务行，核验后仍可被接管并提交业务写入（P1）（已关闭）

**现象**：`assert_leased()` 是普通 `SELECT`；抽取与索引任务核验通过后到业务 `commit` 前，另一连接可以重新领取并替换 token。`index_chunks()` 在耗时嵌入调用前核验，调用后直接 upsert；`_mark_failed()` 甚至在核验后先 `rollback()` 再写失败状态。

**诊断**：同一事务中的非锁定读取不为任务行建立排他权。A 检查有效 → 心跳过期 → B 重新领取 → A 提交 chunk/向量/版本状态，是可达时序；`finish()` 拒绝 A 时已无法撤回业务提交。现有真库测试只覆盖 B 接管已完成后 A 才开始检查，没有在检查与提交之间插入接管。

**建议方案**：在每次业务写入事务中取得并持有任务行锁或使用带 token 条件的写入栅栏直到提交；耗时模型调用后、向量 upsert 前再取得保护。失败落账应先回滚，再在新事务中重新核验并保护。补隔离 PostgreSQL 双连接同步屏障测试，分别覆盖 chunk、向量、失败状态的检查后接管时序。

**状态（2026-09-24）：已关闭（代码侧）。** `assert_leased()` 新增 `lock=True` 变体：`SELECT … FOR UPDATE`（token + running 谓词不变），**行锁持有到本事务提交** —— `claim_next()` 走 `FOR UPDATE SKIP LOCKED`，本事务开着期间该行对任何 worker 都不可领取，「核验通过后、提交前被接管」的时序从根上消除。接入点：`process_extract()` 四个业务事务边界全部改持锁核验；`process_index()` 双层 —— 批前 `lease_check`（普通 SELECT 廉价早停，不跨越嵌入调用）+ 嵌入结束之后、每批 upsert 之前 `lease_lock`（持锁核验，随批次提交释放；**锁不能提前到嵌入调用之前**，否则长时间持有会挡住心跳线程对同一行的 UPDATE，让合法长任务显得失租）；置 indexing、置 ready 前同样持锁。失败落账重构：`_mark_failed()` 不再内部 `rollback()`（会顺手放掉刚拿到的行锁，正是审计点名的直接窗口），调用方先 `db.rollback()` 回滚失败事务，再在新事务里 `assert_leased(lock=True)` 持锁核验后才写失败状态。SQLite 忽略 `FOR UPDATE`，锁变体在单写者串行化下退化为普通检查，语义成立。用例：`test_ai_jobs.py::LeaseGuardTests`（锁变体正反两例，SQLite）；`test_ai_jobs_live.py::test_a_lease_locked_job_cannot_be_reclaimed_until_commit`（真库双连接双屏障：A 持锁 → B `claim_next` 必须 `None` → A 提交后 B 才领得走；第二道屏障保证 A 等到 B 的领取真正发出后才提交，消除"提交跑赛建连接"的竞态）；`test_source_documents_live.py::test_a_takeover_during_embedding_stops_the_vector_write`（嵌入调用**期间**被接管，断言零向量写入、chunk 完好）。排障备注：真库用例的类 setUp 现统一 `DELETE FROM ai_jobs` —— `claim_next` 领"最老候选"，前序用例遗留任务会插队导致假通过/假失败。

### Q71: 合法抽取→索引交接时，reindex 被错误复用而跳过 409（P2）（已关闭）

**现象**：抽取完成业务写入并排好 index 后，extract 仍短暂处于 `running`。此时 `reindex` 入队先命中抽取族复用，尚未检查在途 index 就返回 `reused=True`。

**诊断**：`_resolve_existing()` 的查询顺序为先 `reuse_types()`、后 `conflicting_types()`。合法交接窗口内两类任务同时在途，API 返回成功和已完成业务写入的旧 extract 任务，既没有重新抽取，也没有按 Q66 契约返回 409。现有真库测试分开构造“只有 index”和“只有 extract”，未覆盖两者并存。

**建议方案**：明确交接窗口的 `reindex` 语义；若 index 在途应返回 409，先检查硬冲突再考虑同族复用。补完整 handoff 的路由及隔离真库用例，核对响应、任务 ID 和实际处理次数。

**状态（2026-09-24）：已关闭（代码侧）。** `_resolve_existing()` 查询顺序对调：**先查硬冲突**（`conflicting_types()`，抽取族 × index 的跨型冲突）→ 命中即抛 `AiJobConflictError`（API 层 409 `AI_JOB_CONFLICT`，响应带 `conflicting_job_type`/`conflicting_job_id`），**再判同族复用** —— 交接窗口（extract running + index 在途）里 reindex 不再被旧 extract 任务抢先复用而静默吞掉 409 契约。排 index 的抽取任务本身仍由 `ignore_job_ids` 豁免（前置不是对手）。用例：`test_ai_jobs.py::EnqueueConflictTests::test_reindex_during_the_handoff_window_conflicts_too`（SQLite 单元，交接窗口双在途）；`test_source_documents_api.py::ProcessEndpointTests::test_reindex_during_the_handoff_window_is_a_409`（API 路由，reindex 与 process 端点均 409 且 `conflicting_job_type == "index"`，活跃任务数不变）；`test_ai_jobs_live.py::test_reindex_during_the_handoff_window_conflicts_on_real_db`（真库，`conflicting.id == index_id` 且非 extract 自己）。

### 2026-09-24 AI 基础建设第三轮审计发现

第三轮报告见 [AiFoundationThirdAuditReport.md](AiFoundationThirdAuditReport.md)，复核提交 `c359979`。Q65～Q69 为本轮静态审计发现，均待处理；并发时序和 SQL 异常路径需在隔离 PostgreSQL 上复验。

### Q65: 任务租约只保护 ai_jobs 行，旧 worker 仍可写业务数据（P1）（已关闭）

**现象**：重新领取会替换 `claim_token`，旧 worker 的心跳、进度和 `finish()` 更新会被拒；但 `process_extract()` 仍直接提交 chunk 和版本状态，`process_index()` 仍直接提交向量与版本状态，均不核验租约。

**诊断**：旧 worker 在耗时抽取或模型调用期间失联，任务被新 worker 领取后再恢复，仍可落业务写入。最终任务行收尾被拒也不能回滚此前的业务提交。现有“失租不能写”的测试只用无业务写入的 lambda handler。

**建议方案**：在业务写入事务内按领取代号核验任务归属；长批次逐批检查，失租立即停止。补真库旧 worker 失租后继续处理的测试，断言 chunk、向量和版本状态不被它改写。

**状态（2026-09-24）：已关闭（代码侧）。** 新增 `ai_jobs.assert_leased()`（同事务 `SELECT … WHERE claim_token = :token AND status = 'running'`）与 `LeaseLostError`；`process_extract()` 在**每个业务事务边界前**核验租约（开抽、失败落账、落 chunk、置 ready 四处），`process_index()` 在置 indexing、逐批向量写入（`index_chunks` 新增 `lease_check` 回调，每批一次）、失败落账、置 ready 前核验，失租即抛 `LeaseLostError`，`execute_claimed()` 捕获后回滚并不收尾（任务行归新领取者，任何 finish 都命中 0 行）。`claim_token` 在任务体入口快照（identity-map 陷阱：回滚后 ORM 重读会拿到新认领方的 token）。用例：`test_ai_jobs.py::LeaseGuardTests`、`test_ai_worker.py::VersionBusyGuardTests::test_an_old_worker_cannot_write_business_rows_after_a_reclaim`（SQLite）、`test_source_documents_live.py::ExtractLeaseLiveTests`（真库双连接，断言旧 worker 零 chunk、版本状态未动，接管者照常跑完）。

**第四轮审计补充（2026-09-24）**：上述关闭判定仅覆盖接管已经完成后旧 worker 才核验的场景。核验通过后、业务提交前被接管的缺口见 Q70（已关闭（代码侧）：持锁核验 `assert_leased(lock=True)`）。

### Q66: index 与 reindex 分组不互斥但会写同一版本（P1）（已关闭）

**现象**：`index` 单独成互斥组，`reindex` 属抽取组；管理员可在索引任务 queued/running 时触发重抽取，两名 worker 因任务 ID 不同分别领取并发执行。

**诊断**：索引读取 chunk 并写向量和版本状态，重抽取更新/删除 chunk 并写版本状态；两者并行可用不同数据快照，最终 ready/failed 状态和向量覆盖可能不一致。当前测试只覆盖同组互斥和抽取后排索引，没有跨组执行交错验收。

**建议方案**：允许后继索引排队，但同版本的实际处理必须串行；或等抽取任务落终态再入索引，reindex 遇在途索引时排队/冲突。补隔离真库双 worker 交错测试。

**状态（2026-09-24）：已关闭（代码侧，设计改为「复用/冲突」两类关系）。** 冲突组模型替换为：抽取族 `{extract, reindex}` 互为**同义请求**（在途时复用，同 Q60）；`index` 与抽取族互为**硬冲突**（`conflicting_types()`，`enqueue_exclusive()` 查到即抛新异常 `AiJobConflictError`，API 层翻译为结构化 **409** `AI_JOB_CONFLICT`）——复用对 index↔reindex 是张冠李戴，只能显式拒绝。「抽取成功 → 排索引」的合法交接由 `enqueue_exclusive()` 新增的 `ignore_job_ids` 放行（排 index 的抽取任务自己还在 running，它是前置不是对手，业务写入已全部提交）。另加**执行层忙碌守卫**：`process_index()` 开跑时若同版本有在途抽取族任务且版本状态 ≠ `ready`（抽取正在改写 chunk），以 `AI_JOB_VERSION_BUSY` 带码重试让位（入队层为第一道，此为第二道；交接窗口内版本状态恰为 ready，不受影响）。数据库层无新迁移：reindex×index 的跨型冲突在应用层拒绝（管理路径持有版本行锁），执行层由忙碌守卫串行化。用例：`test_ai_jobs.py::EnqueueConflictTests`、`test_source_documents_api.py::ProcessEndpointTests::test_reindex_while_an_index_is_inflight_is_a_409`、`test_ai_worker.py::VersionBusyGuardTests`（SQLite）、`test_ai_jobs_live.py::test_reindex_on_an_inflight_index_conflicts_on_real_db` 与 `test_handoff_index_enqueue_survives_the_running_family_job`（真库）。

**第四轮审计补充（2026-09-24）**：通常的单一在途任务冲突已实现；合法抽取→索引交接时两类同时在途，`reindex` 会被旧抽取任务优先复用，见 Q71（已关闭（代码侧）：`_resolve_existing()` 先查冲突后判复用）。

### Q67: 并发新建资料输家的 UploadValidationError 未经 API 转换（P2）（已关闭）

**现象**：新建上传接口的第二段调用 `create_document_with_version()` 只捕获 `SourceStorageError`；服务层在跨资料归属竞争失败时会抛 `UploadValidationError`。

**诊断**：前置查重是快路径，不能覆盖并发；竞争发生在其后时，服务层虽整体回滚文档与版本，路由却让业务异常冒出，没有全局处理器，接口可能返回 500 而不是带 `SOURCE_CONTENT_ALREADY_EXISTS` 的 422。真库竞态测试只直调服务函数。

**建议方案**：第二段路由也捕获 `UploadValidationError` 并转换为 `upload_http_exception()`；通过 HTTP 入口做并发验收，核对 422、归属上下文和零孤儿资料。

**状态（2026-09-24）：已关闭（代码侧）。** `upload_source_document()` 的第二段 `try` 补捕 `UploadValidationError` 并经 `upload_http_exception()` 转换：并发新建的输家现在拿到 **422** `SOURCE_CONTENT_ALREADY_EXISTS`（含归属上下文），不再是未处理异常/500。数据库侧零孤儿已由 Q61 的同事务保证；本条补齐的是 HTTP 错误契约。用例：`test_source_documents_api.py::UploadEndpointTests::test_a_race_loser_in_new_document_creation_gets_a_structured_422`（打桩模拟「查重通过、唯一约束裁决时输掉」的时序）；真库并发建档的零孤儿证据见 §3.17 / Q61 的 `AtomicDocumentCreationTests`。

### Q68: MCP 匿名请求的 method 可写入审计 tool 字段（P2）（已关闭）

**现象**：鉴权失败时 `_best_effort_method()` 从未认证 JSON 中直接取任意 method 字符串前 50 字符，`record_audit()` 将其保存为 tool。

**诊断**：匿名调用者仍可向审计表写自选文本，甚至嵌入敏感片段；这与该函数注释及拒绝审计不保留调用者可控内容的意图矛盾。

**建议方案**：未认证路径只记录固定占位或白名单内协议方法；未知字符串统一用 `(unparsed)`。加哨兵文本用例，断言审计行不包含请求自选内容。

**状态（2026-09-24）：已关闭（代码侧）。** `_best_effort_method()` 改为**白名单制**：未认证路径的审计 `tool` 只可能是四个协议方法名（`initialize` / `ping` / `tools/list` / `tools/call`，不含请求可控部分），其余任何字符串（含截断后看似无害的）一律落固定占位 `(unparsed)`。用例：`test_mcp_endpoint.py::PayloadEntryTests::test_an_anonymous_method_string_never_reaches_the_audit`（哨兵文本断言整张审计表不含）、`test_an_anonymous_whitelisted_method_name_is_kept`。

### Q69: MCP 工具 SQL 错误后，审计沿用 aborted 会话可能返回 500（P2）（已关闭）

**现象**：`_dispatch()` 捕获工具异常后构造 `INTERNAL_ERROR`，随后直接用同一个 Session 写审计，没有对 PostgreSQL SQL 错误导致的失败事务执行 rollback。

**诊断**：事务处于 aborted 状态时，审计 INSERT/commit 也会失败，因此兜底无法保证结构化响应与数据库审计。现有兜底测试未注入使真库事务 aborted 的 SQL 错误。

**建议方案**：异常兜底先回滚再写审计；连接不可用时提供独立会话或运维日志，并明确数据库审计的可用性边界。补真库 SQL 异常后审计仍可写的测试。

**状态（2026-09-24）：已关闭（代码侧）。** `_dispatch()` 的工具兜底路径现在**先 `db.rollback()` 再审计**（SQL 错误会让 PostgreSQL 事务进入 aborted 状态，不回滚则审计 INSERT 必然 `InFailedSqlTransaction`）；同会话的 `record_audit()` / `touch_last_used()` 整体加保护 —— 审计写不进去（连接级故障）时记明确的「不可审计」运维日志并回滚，结构化结果照常返回调用者，不把 500 冒上去。用例：`test_ai_mcp_live.py::McpAuditResilienceLiveTests`（真库：工具内执行 `SELECT 1/0` 把事务打进 aborted，断言 isError 结构化结果、异常消息不泄露、同会话审计落库成功）。

### 2026-09-24 AI 基础建设第二轮审计发现

第二轮报告见 [AiFoundationReauditReport.md](AiFoundationReauditReport.md)，范围为整改提交 `36bb039`。以下 Q59～Q64 均为待处理；这是静态复核，尚未对并发路径做运行复现。

### Q59: 失联任务重新领取后缺少执行归属隔离（P1）（已关闭）

**现象**：`claim_next()` 可在心跳过期后把 running 任务分配给新 worker；原 worker 的心跳线程只查 `status == running`，恢复后仍会继续续租，`finish()` 也没有核对 `locked_by` 或领取代号。

**诊断**：短暂数据库故障或进程暂停超过 300 秒时，两名 worker 可对同一 job 执行业务写入，完成状态可能互相覆盖。定时心跳降低概率，但没有形成失联后的 fencing。

**建议方案**：领取时生成单调 lease/generation 或 claim token；心跳、进度、完成均按该标识条件更新，旧领取者失去归属后停止写入。通过隔离真库的双 worker 故障注入验收。

**状态（2026-09-24）：已关闭（代码侧）。** `ai_jobs.claim_next()` 每次领取发不可复用的 `claim_token`（迁移 `036` 加列），`heartbeat()` / `record_progress()` / `finish()` 全部按 token 条件更新：失联回收重领后，旧领取者续不了租、写不进进度、落不了终态（命中 0 行即丢弃）；重队时清空 token。用例：`test_ai_jobs.py::ClaimLeaseTests`（SQLite）、`test_ai_jobs_live.py::test_reclaimed_job_rejects_the_previous_claimants_writes`（真库双连接）、`test_ai_worker.py::test_a_revoked_lease_stops_the_writeback`。双 worker 故障注入的全链路复验仍属启用验收侧。

### Q60: 同一资料版本可以同时排入多个抽取或重建任务（P1）（已关闭）

**现象**：process/reindex 接口每次都新建任务；上传自动 extract 与手动 reindex 也可并存。两个 worker 可分别领取不同 job，却同时修改同一版本与 chunk。

**诊断**：队列只保证“同一 job 不被重复领取”，没有保证“同一版本一次只被一个处理任务修改”；chunk 的 `(source_version_id, ordinal)` 唯一约束会把其中一条并发插入变成失败，版本状态亦可能互相覆盖。

**建议方案**：按版本加锁并复用在途任务或返回明确冲突；必要时增加数据库部分唯一索引。补真库双 worker 同版本处理验收。

**状态（2026-09-24）：已关闭（代码侧）。** 新增 `ai_jobs.enqueue_exclusive()`：入队前对目标版本行 `SELECT … FOR UPDATE`（`source_documents.lock_version_row()`），已有**同冲突组**在途任务就原样复用（`reused=True`），并发撞 `IntegrityError` 也翻译成复用而不是 500；数据库层兜底是冲突组部分唯一索引 `uq_ai_jobs_active_extract` / `uq_ai_jobs_active_index`（迁移 `036`；`{extract, reindex}` 同组互斥，`index` 单独一组以免挡住抽取→索引衔接）。process/reindex 与上传入队统一走它，worker 排索引同步改道。用例：`test_source_documents_api.py::ProcessEndpointTests`（连点复用）、`test_ai_worker.py::test_reindex_while_extract_is_inflight_reuses_the_job`、`test_ai_jobs_live.py::test_concurrent_exclusive_enqueue_produces_a_single_active_job`（真库双连接并发入队，实测恰好一新一复用）。

### Q61: 新建资料与版本登记分开提交，失败可能留下孤儿资料（P1）（已关闭）

**现象**：上传接口先查全库哈希，再独立提交新 document，之后才登记带唯一 storage key 的版本；两请求并发查重均未命中时，竞争失败的一方已留下空 document；后续原件持久化失败也会留下空 document。

**诊断**：Q54 的“先查再建”只覆盖顺序场景；Q58 的行锁按各自 document ID 工作，不能保护跨 document 的同内容归属。现有真库测试没有覆盖并发创建两份新资料或落盘失败后的回滚。

**建议方案**：新 document 与版本在同一事务提交，冲突时整体回滚；或先对内容归属取得可序列化锁。并发验收须断言失败请求不留下 `current_version_id = NULL` 的资料。

**状态（2026-09-24）：已关闭（代码侧）。** 新增 `source_documents.create_document_with_version()`：document 与首个版本**同一事务**落库（`add_document_version(commit=False)`），唯一冲突整体回滚 ——并发新建与落盘失败都不再留下 `current_version_id = NULL` 的孤儿资料；上传接口改走它（原 `create_document()` 保留给非上传场景并在 docstring 里标注禁止用于上传）。用例：`test_source_documents_live.py::AtomicDocumentCreationTests`（真库 5 轮并发新建：恰好一个赢家、输家零残留）与 `test_source_documents_api.py`（落盘失败零残留）。

### Q62: MCP 通知与非法请求在 Bearer 鉴权前返回（P2）（已关闭）

**现象**：`/mcp` 在解析错误、通知或非法 JSON-RPC 请求时直接返回 400/202，未到 Bearer 校验；无令牌通知可得到 202，也不会写拒绝审计。

**诊断**：端点实际顺序与模块声明的“闸门→Bearer→协议处理”及 AC-AI-15 的无令牌拒绝口径不一致。当前不返回业务内容，但鉴权边界不完整。

**建议方案**：功能闸门后先做 Bearer 认证，再分类协议请求；为无令牌通知、非法 JSON 和非法请求补端点与审计用例。

**状态（2026-09-24）：已关闭（代码侧）。** `/mcp` 端点改为 `_handle_payload()`：Bearer 校验提前到**一切协议分类之前** —— 无令牌的通知、非法 JSON、非法 JSON-RPC 一律 401 + 匿名 `(anonymous)` `denied` 审计（AC-AI-15 的旁路封死）；已认证调用者的协议级 400 同样补 `denied` 审计；已认证通知仍 202 且不留审计。用例：`test_mcp_endpoint.py::PayloadEntryTests`。

### Q63: MCP 畸形 params 或 bank_id 可能返回 500 且漏审计（P2）（已关闭）

**现象**：`params` 为非空数组/字符串时，分发直接调用 `.get()`；`bank_id` 缺失或非数字时，工具内直接 `int()`。异常没有统一翻译，也发生在调用审计写入之前。

**诊断**：新增的 `arguments` 类型错误审计用例仅覆盖一条路径，其他 JSON-RPC 入参形状仍可触发 `AttributeError`、`TypeError` 或 `ValueError`，结果为非结构化 500 与审计缺口。

**建议方案**：分发前验证 `params`、`name`、`arguments` 及必需字段；工具层将转换异常统一转成 `ToolInputError`，返回 `-32602` 并落审计。补畸形请求矩阵用例。

**状态（2026-09-24）：已关闭（代码侧）。** 分发前校验 `params`/`name`/`arguments` 的形状（非法 → JSON-RPC `-32602`/`-32601` + `denied` 审计）；工具层新增 `_int_arg()` 把 `int()` 转换异常统一翻成 `ToolInputError`（`INVALID_INPUT`），`bool` 也不当整数用；`_call_tool` 兜底未预期异常 → `isError` 结果（`INTERNAL_ERROR`，不回显内部消息）+ `error` 审计 —— 不存在「调用过但审计里没有」或未审计 500 的路径。用例：`test_mcp_endpoint.py::PayloadEntryTests`。

### Q64: AC-AI-05 的无文本资料验收口径与异步实现不一致（P2）（已关闭）

**现象**：需求与施工进度仍写“无文本资料返回 413/422 且不落行”；现代码先接受上传并创建版本/任务，再由 worker 把无文本资料标为 `SOURCE_TEXT_NOT_FOUND` 失败。

**诊断**：Q53 把正文抽取迁入后台后，原 AC 的同步 HTTP 判据没有同步修订，导致 AC-AI-05 的通过结论缺少一致标准。

**建议方案**：拆分上传期 413/422 与处理期带码失败状态两项验收；同步需求、台账和用例映射，再重新判定 AC-AI-05。

**状态（2026-09-24）：已关闭（文档侧）。** AC-AI-05 拆为两条判据：上传期结构错误（超限、伪造 MIME、损坏文件、ZIP 炸弹）413/422 且不落任何行；无文本资料由 worker 在处理期落成版本与任务同带的 `SOURCE_TEXT_NOT_FOUND` 结构化失败。`AiMcpIntegration.md` §16.2 与本台账 AC 表（§4）已同步修订（§3.18）。

### 2026-09-23 AI 接入 P1～P3 只读复审发现

本组问题由对 `feature/ai-foundation` 最近几轮实现的静态审计发现。当前三个 AI 开关默认关闭，且该分支尚非发布候选；以下问题应在启用或合并前处理。此处未运行测试，判断依据为代码与 Compose 配置。

### Q51: AI 原件存储目录未挂载持久化卷（P1）（已关闭）

**现象**：生产 `docker-compose.yml` 将 `SOURCE_STORAGE_ROOT` 设为 `/data/source_documents`，但 `backend` 没有该路径的 bind mount 或 named volume；顶层仅声明 PostgreSQL 的 `pgdata` 卷。应用写入容器文件系统的 PDF/DOCX 原件会随容器替换或重建丢失，而数据库仍保留版本、chunk 与 storage key。

**诊断**：这与 `AiMcpIntegration.md` §6.1「原件保存在独立 Docker named volume」不符。开关关闭时不会影响现有业务，但启用资料库后会造成不可恢复的原件缺失，并使后续重处理失败。

**建议方案**：为原件单独声明并挂载持久化卷，补充备份/恢复说明；在 Compose 配置验收中断言该挂载存在且不与数据库卷混用。
**状态（2026-09-23）：已关闭（代码侧）。** 顶层新增独立具名卷 `source_documents`；
`backend` 与新的 `worker` 服务都把该卷挂到 `SOURCE_STORAGE_ROOT` 所指的**同一个路径**，
且挂载目标与配置项由**同一个变量**插值，配置与挂载不可能各自漂移。
新增 `scripts/ai_compose_assert.sh`，断言的是 `docker compose config --profile ai-worker`
的**渲染结果**（不是文件原文）：每个声明了 `SOURCE_STORAGE_ROOT` 的服务都有该路径的挂载、
挂载类型合法、具名卷已在顶层声明、**不与 db 的卷重叠**、存在 `app.ai_worker` 消费者。
已接进 `scripts/ai_switch_off_smoke.sh` 的收尾判据。
反向自测三例（删掉挂载 / 复用 `pgdata` / 挂载点与 `SOURCE_STORAGE_ROOT` 不一致）均能让断言失败。
⚠️ 注意 `docker compose config` **不渲染 profile 门控的服务**：守卫必须带 `--profile`，
否则第 1、5 条判断会静默变成空操作。

### Q52: AI 任务没有运行消费者，抽取也未衔接向量索引（P1）（已关闭）

**现象**：资料 API 会创建 `queued` 任务；仓库中 `run_worker()` 目前只有定义和测试调用，没有应用 lifespan、命令入口或 Compose worker 服务调用它。P2 的 `process_index()` 也没有生产调用方；抽取任务结束即将版本设为 `ready`，没有接着排入向量索引任务。

**诊断**：按当前仓库运行配置，任务不会自动离开 `queued`，资料无法处理完成；即使单独运行抽取 handler，也不会生成 `chunk_embeddings`，因此语义/混合检索缺少可用向量。另 `claim_next()` 会在心跳超过 300 秒时回收任务，但抽取/索引 handler 执行中没有心跳更新，长任务可能被另一 worker 重复领取。

**建议方案**：增加明确的 worker 命令或独立 Compose 服务，按 `job_type` 分派 handler；抽取成功后排入索引任务，并在长批次中更新心跳/真实进度。补一条从上传到 `ready`、向量可检索的运行链路验收。
**状态（2026-09-23）：已关闭（代码侧）。** 新增 `backend/app/ai_worker.py`：按 `job_type`
分派 `extract` / `index` / `reindex`，抽取成功后按功能开关与 active profile 决定是否排索引任务
（在途任务去重），并提供 `drain_queue()`（一次性）与 `run_forever()`（常驻，SIGTERM/SIGINT 只置标志、
不打断在跑的任务）。Compose 新增 `worker` 服务挂在 `ai-worker` profile 下，与 backend 同镜像、
同六个 `EMBEDDING_*`、同原件卷。心跳由 `ai_jobs.supervise_heartbeat()` 用**独立会话**的守护线程
每 30 秒更新一次（`HEARTBEAT_STALE_SECONDS=300`，10× 余量），任务不再因为"跑得久"被回收重做。
新增 `tests/ai/test_ai_worker.py`：全链路到 `ready` + 每个 chunk 都有向量、
开关关闭/无 profile/在途去重三种"不排索引"、心跳保持、warnings 落库、入口点 `--once`。
⚠️ `patch.object(ai_worker, "SessionLocal", …)` 能生效的前提是 `session_factory` 默认为
`None`、在**调用时**才回落 —— 写成默认参数会在定义时求值，测试就换不掉它。

### Q53: 处理接口在 HTTP 请求内完整抽取后又重复执行（P2）（已关闭）

**现象**：`POST .../process` 与 `.../reindex` 在创建任务前调用完整 `extract_source()`，worker 执行时又读取并完整抽取同一文件。

**诊断**：最多 2000 页的解析工作被同步放在 API 请求内，可能占住请求线程；随后后台任务重复做相同解析。该路径与 §5.6「长任务」及 §6 对正文抽取应进入后台任务的约束不一致。

**建议方案**：请求内只保留大小、容器和页数等有界廉价探针；正文抽取、无文本判定和 warnings 由 worker 完成并写入任务/版本结果，前端通过真实状态读取。
**状态（2026-09-23）：已关闭（代码侧）。** `POST .../process` 与 `.../reindex` 现在只跑
`probe_source_structure()`（开容器 + 数页的廉价探针），正文抽取一行都不做；
响应字段由 `warnings` 改为 `probed_page_or_block_count`，名字就是"探针数"而不是"抽取结果"。
warnings 有了真正的落点：迁移 **`035`** 给 `ai_jobs` 加 JSON 列 `warnings`，
链路是 `JobOutcome.warnings` → `finish()` → `AiJobOut.warnings` → 前端「AI 资料库」的提示面板
（`jobLabel()` 也会带上"（N 条提示）"）。用 JSON 列而不是分隔符拼接的 Text：警告里可能出现分隔符。
"无文本资料"的判定移到 worker，落到版本 `status='failed'` + `error_code=SOURCE_TEXT_NOT_FOUND`。

### Q54: 跨逻辑资料的同哈希去重会返回不属于新资料的版本（P1）（已关闭）

**现象**：新建资料接口先提交 `SourceDocument`，随后按全库 SHA-256 查重。若相同文件已属于另一逻辑资料，接口会返回新建但没有 current version 的 document，同时把另一资料的 version 放进响应；新 document 成为孤儿。现有去重测试只覆盖同一 document 内重复上传。

**诊断**：`SourceDocumentVersion.document_id` 只允许该版本归属一份逻辑资料，因此「全库共用一个版本行」与 API 的 document/version 关系不兼容。数据库也不会把新逻辑资料关联到被复用版本。

**建议方案**：明确去重范围。可以将版本去重限制在同一 document；若要跨资料复用原件，应单独抽象共享 blob 存储记录，同时为每份逻辑资料创建自己的版本元数据行。避免在创建新 document 后直接返回别的 document 的版本。
**状态（2026-09-23）：已关闭（代码侧）。** 去重边界收紧到**一份逻辑资料**：
新建资料接口在**创建 `SourceDocument` 之前**调用 `assert_content_unowned()`，命中即拒绝，
所以不会再留下没有 `current_version_id` 的孤儿资料；给既有资料加版本时，
`add_document_version()` 按 `document_id` 判定复用，跨资料一律结构化拒绝
（`SOURCE_CONTENT_ALREADY_EXISTS`，context 里带上 `existing_document_id` / `existing_version_id` /
`requested_document_id`，让管理员知道这份内容已经属于谁，而不是反复重试）。
全库查哈希的 `find_version_by_sha256()` 保留下来，但只用于**归属判定与冲突归因**，
不再参与"能不能复用"。真要与跨资料共享原件，需要独立抽象共享 blob 记录（每份资料仍各有版本行），
那属数据模型变更，不在本轮范围。

### Q55: MCP 可读取已停用或未就绪资料的 chunk（P1）（已关闭）

**现象**：`read_source_chunks` 仅按 `bank_id` 查询所有绑定版本 ID，再按 chunk ID 返回全文，没有检查绑定的 `is_active` 或版本 `status == ready`。把绑定停用后，已知 chunk ID 仍能经 MCP 读出正文。

**诊断**：关键词/向量检索使用 active 且 ready 的范围，但按 ID 读取绕过了这层可用性策略。管理员停用资料不能立即阻止 Agent 读取它；失败或处理中但留有旧 chunk 的版本也可能继续暴露。

**建议方案**：读取范围与检索一致，必须同时满足当前 bank binding active、版本 ready；P4 接入 run snapshot 后再与快照版本取交集。越界、停用和未就绪版本继续统一返回无内容的 `out_of_scope`。
**状态（2026-09-23）：已关闭（代码侧）。** `read_source_chunks()` 不再自己拼 SQL 过滤绑定，
改为直接取 `ai_search.bank_source_state()` 的 `retrievable_version_ids` —— 读取与检索
**共用同一个可用范围函数**，两处口径不可能再各自漂移（这正是本问题的根因）。
它刻意**不传 `profile_id`**：按 ID 读的是原文，不需要向量，所以换过 profile 没重建（`stale`）
不影响读取，但 `is_active` 与 `ready` 必须满足。
新增 4 项用例：停用绑定、未就绪各状态（`extracting`/`indexing` → `SOURCE_PROCESSING`、
`failed` → `SOURCE_FAILED`、`stale` → `SOURCE_STALE`）、不可用载荷与 `bank_source_state()` 逐字段一致、
以及 ready 绑定仍能正常读取的回归守卫。

### Q56: MCP 拒绝审计写入调用者提交的令牌前缀且部分工具调用漏审计（P1）（已关闭）

**现象**：Bearer 校验失败时，`/mcp` 把请求中的前 12 个字符写入 `mcp_audit_events.token_prefix`；对撤销/过期令牌这会保存真实令牌前缀，对任意未知令牌则保存攻击者可控内容。另 `tools/call` 的 `arguments` 类型错误分支在返回前没有写审计事件。

**诊断**：这与 P3 文档中「鉴权失败的审计不回显令牌任何部分」的口径冲突；审计记录也不再是已验证调用者的可靠标识。无效入参调用缺审计会形成操作审计盲区。

**建议方案**：失败鉴权一律用固定匿名标记，不保存 bearer 的任何子串；仅成功鉴权后记录数据库内已知 token prefix。将工具调用的参数校验失败也写入 `denied`/ `error` 审计，并覆盖未知、撤销、过期和畸形参数路径。
**状态（2026-09-23）：已关闭（代码侧）。** 鉴权失败不再写 bearer 的任何子串，
一律写固定匿名标记 `ai_mcp_tokens.ANONYMOUS_TOKEN_PREFIX`（`(anonymous)`）：
未通过校验的调用者**没有名字**，把调用者可控内容写进审计字段会让审计记录失去可信度。
`tools/call` 的 `arguments` 类型错误与未知方法两条拒答路径也各补一条 `denied` 审计。
新增用例：未知 43 字符令牌与已撤销的真实令牌都**不得**在审计快照里出现任何片段；
`arguments` 形状错误返回 `-32602` 且带真实 `mcp_` 前缀；未知方法返回 `-32601` 且记 `denied`。

### Q57: 激活不完整 Embedding profile 后仍可能报告资料 ready（P1）（已关闭）

**现象**：`activate_profile()` 只检查 profile 是否存在，没有验证该 profile 是否完成重建；`bank_source_state()` 只要所有 ready 版本中存在任意一条向量，就把全部 ready 版本判为可检索。

**诊断**：空 profile 可被直接激活；部分索引 profile 也会被报告为 `source_status=ready`。语义检索实际只能召回有向量的 chunk，遗漏被静默包装成完整结果，违反 §5.5「全量重建并验收后再原子切换」。

**建议方案**：激活前核验目标 profile 对每个可检索版本的全部当前 chunk 都有向量且 `text_hash` 与当前模板文本一致；覆盖不完整时拒绝激活。资料状态按版本/块核验完整覆盖，不能用单条向量的存在性代表全部资料 ready。
**状态（2026-09-23）：已关闭（代码侧）。** 两处都改了，粒度是**逐版本 → 每一条 chunk**：

- `bank_source_state()` 用 `_versions_missing_vectors()`（一条带索引的 GROUP BY）逐版本比对
  "当前 chunk 数 == 该 profile 下有向量行的 chunk 数"；不完整的版本**不进可检索集合**，
  因此既不会被检索到，也不会被按 ID 直读取走（两处共用本函数）。有完整覆盖的版本仍然是可检索的，
  整体状态报 `stale` 并给出"只使用覆盖完整的 N 份"。**空版本不算覆盖完整** ——
  "一条 chunk 都没有"不等于"每条都覆盖了"。
- `activate_profile()` 增加启用闸门：逐条比 `text_hash` 与**当前模板渲染出来的文本**
  （改了模板却沿用旧向量，检索照常返回结果、只是语义全错，这是唯一能探到它的地方），
  不完整即 `EMBEDDING_PROFILE_INCOMPLETE` 拒绝启用。于是 §5.5 的正确顺序
  `create_profile()` → `rebuild_profile()` → `activate_profile()` 被机制强制住。
  首次启用前没有可检索版本时判为"完整"（空集上的覆盖核验没有意义），不会把第一次启用锁死。
  ⚠️ 一处**刻意的不对称**：热路径只比条数（AC-AI-14 要求 P95 < 500ms），
  哈希新鲜度放在启用这个**冷路径**上把关，两者的分工写在两处函数文档串里。

### Q58: 同一逻辑资料并发上传不同版本可能分配相同版本号（P2）（已关闭）

**现象**：版本号通过 `MAX(version_number) + 1` 计算，随后依靠 `(document_id, version_number)` 唯一约束兜底；并发管理员同时为同一资料上传不同文件时可能都读到同一最大值。

**诊断**：先落盘后插入版本行，竞争失败的一方会收到数据库异常，且可能留下无元数据引用的原件。当前代码没有对 document 行加锁或对唯一冲突做受控重试。

**建议方案**：在 PostgreSQL 事务内锁定对应 document 行后分配版本号，或采用可原子更新的版本计数器；对并发冲突提供确定的重试/结构化响应，并清理失败登记遗留的临时对象。
**状态（2026-09-23）：已关闭（代码侧）。** 取号前先 `SELECT … FOR UPDATE` 锁住对应的
`source_documents` 行（`lock_document_row()`，只在 PostgreSQL 上发语句；SQLite 由单写者语义兜住），
第二个上传等第一个提交后再读 `MAX(version_number)`，自然拿到 +1。
登记阶段包了 `IntegrityError → _translate_integrity_error()`：内容是同一份 → `SOURCE_CONTENT_ALREADY_EXISTS`，
否则 → `SOURCE_VERSION_CONFLICT`（都是带码的结构化错误，可由上层映射成 4xx，不再是 500）。
**冲突时不删除内容寻址的文件** —— 赢家正引用着同一个文件（`persist_source_payload` 是幂等的），
删了会把赢家的原件一起弄丢。新增真库车道 `tests/ai/test_source_documents_live.py`：
5 轮并发上传不同内容必须拿到 `{1,2}`；摘掉行锁并让两个事务读到同一个 MAX，
验证兜底网把它翻译成带码冲突且只留一行；跨资料同内容在真库上被拒；同资料同内容仍幂等复用。
⚠️ 该文件用**记账式清理**（记录本用例创建的 document id），不能用"id 下界"——
原件是内容寻址的，漏删一行会让下一次跑到同一份内容时撞上"这份内容已经属于另一份资料"，
失败信息看着像 Q54 坏了。


### 2026-09-15 第四轮 S3～S5 施工后的问题状态（历史记录，已被第五轮纠偏）

- **Q22（facts 排行榜漏算白卷）：代码已修复并通过逐题库对账，待归档。** 新增 `backend/app/services/attempt_scope.py` 统一 Attempt→题库归属（不可变 `bank_id_snapshot` 为准，仅旧空值回退现存 Exam），旧路径与 facts 路径共同使用；白卷计入考试次数、总分与平均分分母。`bank_id=553` 现两条路径均为“共2次考试”，verifier 在当前业务库得到 `match=true`、`total_differences=0`、`scopes_checked=517`。归档前仍需在发布候选上重跑一次全题库对账。
- **Q23（历史名称参与分组导致拆行）：已关闭。** 本轮新增 `backend/app/services/display_names.py`（`UserNames` / `BankNames`）作为唯一展示名称解析器，排行榜（旧路径 + facts v2）、学情分析（旧路径 + facts）、管理员看板和个人看板全部改为共用同一解析器：现存实体显示当前名称（含改名后立即生效），已删除实体按“事件时间最新 → 不可变行 ID 最大 → 名称字典序”回退最新历史快照，无历史且无现存实体时使用显式占位符。新增 `test_display_names.py`（15 项）与 `test_statistics_display_names.py`（9 项，逐卡片断言两条读路径一致）。AC-REV4-13 已通过。
- **Q24（facts 新读路径未进入有效 CI 对账）：已关闭。** verifier 默认遍历全局及全部当前/历史题库（本轮实测 517 个 scope），退出码由差异总数决定，任一范围差异即非零；CI 增加非空确定性 fixture 并在对账前断言至少 2 个题库、1 个白卷、1 个改名实体和 1 个删除实体历史；变异守卫证明恢复旧错误规则时回归会失败。
- **Q25（统计 SQL 路径仍有大表 Python 物化）：已关闭（AC-REV4-14～15 通过）。** facts 路径错题用户数/活跃用户数使用 SQL `COUNT(DISTINCT ...)`，考试来源 ID 并集在 SQL 完成；排行榜与个人看板不再物化整表 ORM 或全量 ID 集合，聚合并入 `func.max(answered_at)` / `func.max(id)` 供并列决胜，现存名称只按**已观察到的 ID** 批量投影；个人看板原先两次重复的 Attempt 全量扫描合并为一次。隔离库端到端对账 `scopes_checked=4`、`failed_scopes=[]`。生产副本 `EXPLAIN (ANALYZE, BUFFERS)`/RSS/P95/P99 与 10 倍规模内存曲线仍属 S6（AC-REV4-27）。
- **Q26（Playwright 冷启动误报）：代码已修复，待 CI 复验。** 本轮未新增变化；仍需 GitHub Ubuntu `install --with-deps` 三浏览器矩阵给出运行证据。
- **Q27（Playwright 核心业务回归缺失）：Vitest 部分已关闭，Playwright 未完成。** 新增 `frontend/src/utils/examDraft.ts` 纯函数状态机与 `examDraft.test.ts`，并把 `ExamDetail.vue` 的草稿/标记决策改为委托调用，Vitest 现为 3 文件 53 项全部通过（AC-REV4-22 通过）；Playwright 的标记/revision/1000-10000 题/375px/真实页面时间场景（AC-REV4-23～25）仍缺失。

**新增发现（本轮修复）**：`backend/app/api/v1/users.py` 两处“已删除题库”常量被写入为 GBK 误读的 UTF-8 字节，已删除题库在个人看板会显示为乱码；已按字节修正并全仓库扫描确认无其他同类损坏。该缺陷未登记为独立 Q 项，直接随 S3 修复并记录在 `ExamPracticeSystem.md` 变更记录。

### Q22: facts 排行榜漏算白卷考试

**现象**：第四轮只读对账确认 `bank_id=553` 的总分、平均分和 activity 三张榜卡新旧不一致。旧路径显示 2 次考试，facts 路径显示 6 次；旧 activity 返回 10 名用户，facts 路径仅 1 名。

**诊断**：facts 考试卡已改用 `Attempt.bank_id_snapshot`，能计入题库白卷；旧路径仍要求该 Attempt 存在命中题库的已答题目，导致当前 reads=false 的生产路径漏计白卷。facts activity 依赖 AnswerFact 题库快照，bank 553 的历史事实覆盖/归属仍不足。全局 `match=true` 不能代表每题库正确。当前运行容器 writes=true、reads=false。

**建议方案**：统一旧/facts 的题库归属表达式和白卷语义；诊断并修复 AnswerFact 历史题库快照；全局及每题库逐字段对账通过前保持 facts 双写、关闭读取。对应 `Review4ConstructionPlan.md` S0/S1、AC-REV4-1～8。

### Q23: 历史名称参与分组导致同一用户或题库拆行（已关闭，2026-09-15）

**现象**：用户或题库改名后，管理员看板和个人题库看板可能出现相同 ID 的多条记录。

**诊断与修复进展**：新增 `backend/app/services/display_names.py`（`UserNames` / `BankNames`）后，排行榜、活跃用户与题库卡片已按稳定 ID 合并，并能确定性回退删除实体名称；相关单元测试继续有效。第五轮审计发现 `analysis._compute_admin_dashboard_from_facts` 的 `recent_submissions` 仍直接返回 `Attempt.username_snapshot`，未经过 `UserNames`，白卷和改名用户可能继续显示旧名。故 AC-REV4-13 调整为部分通过。

**建议方案**：最近提交的 20 条 Attempt 也应先观察稳定用户 ID/历史名称、批量投影现存用户，再由统一解析器输出；增加“改名用户白卷最近提交”在旧/facts 两条路径上的契约测试。

**修复（2026-09-15）**：两条读路径都已把最近提交纳入**观察阶段**（先查询、先 `observe_row`，再解析任何名称），随后统一经 `UserNames` 输出；`user_id` 改由共享的 `_recent_user_id` 按不可变快照优先解析——facts 路径原先用 `uid or uid_snapshot`，偏好 live id，与旧路径相反，属于潜在分歧；排序补 `Attempt.id DESC` 作为时间并列的确定性决胜。新增 5 项测试，其中「只有白卷的已改名 live 用户」是可证伪用例：该用户既无 AnswerFact 也不在 history 流中，修复前会回退到旧快照名。**同类未覆盖点见 Q30**（`exams.py` 的试卷排名与导出）。

### Q24: facts 新读路径未进入有效 CI 对账（已关闭）

**现象**：CI 已增加 facts off/on 矩阵且默认全局对账通过，但仍无法发现当前 `bank_id=553` 的三张榜卡差异。

**诊断与修复进展**：verifier 已改为默认遍历全局及全部当前/历史题库（当前业务库实测 517 个 scope），退出码由差异**总数**决定，达到 `--max-diffs` 不会把失败变成成功；CI 在对账前使用非空确定性 fixture 并加入旧错误 mutation probe。第五轮审计发现 `_shape()` 和 `failed_scopes` 仍无完整输出上界，因此数据矩阵相关 AC-REV4-9～11 保留通过，AC-REV4-12 调整为部分通过并转 Q29。

### Q25: 统计 SQL 路径仍有大表 Python 物化（重新打开，2026-09-15）

**现象**：历史 JSON 解析虽已减少，但冷缓存统计仍会加载全部错题用户组合、活跃用户、Attempt/fact source ID；个人看板查询用户全部 Attempt 后才在 Python 截取前 20，并重复读取全题库名称。

**诊断与修复进展**：错题用户数、活跃用户数和部分 Attempt/fact source 并集已下推 SQL，且不再读取部分大 JSON；这些改进继续有效。第五轮审计确认剩余路径仍无界：排行榜对所有用户/历史名称分组 `.all()` 后在 Python 排序截取 Top 10；管理员看板按每个 `source_id` 拉回全历史并构造全量 ID 集合；个人看板按 source 拉回 facts 且加载该用户全部 Attempt 后才截取最近 20。它们仍会随历史明细线性增长，AC-REV4-14～15 调整为未通过。

**建议方案**：Top N 在 PostgreSQL 排序并 LIMIT；管理员活动直接按稳定用户 ID 聚合；个人最近成绩使用窗口函数或每题库有界查询；禁止把全部 source ID 拉回 Python。以 1×/10× 代表数据保存 EXPLAIN、返回行数、RSS 与 P95/P99。

**本批状态（2026-09-15）：未施工，保持打开。** 施工方未改动上述 6 处，理由与下一步见 `Review5AuditReport.md` §9.2 与本文 Q31：AC-REV4-14/15 的另一半要求是「规模扩大 10 倍时内存不随历史明细线性增长」的 1×/10× 证据，只改查询不补该证据仍不能通过验收，却会引入跨三个统计模块且必须维持 `match=true` 的重构风险，因此单独成批更稳妥。AC-REV4-14～15 维持未通过。

### Q4 归档：统计页面频繁请求导致服务阻塞（止血已完成，底层性能转 Q19）（已关闭）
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

### Q6 归档：考试活动会话和到期结算不可靠（核心场景已解决，边界转 Q17/Q18）（已关闭）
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

### Q18: 到期 worker 多实例事务验收（已关闭，2026-09-15）
**现象**：原批量锁与循环 commit 问题已重构，但真实双 worker、多到期会话和单条数据库故障的自动化证据仍不完整。

**修复**：两处缺口均已补上。`test_two_workers_finalize_twenty_sessions_once` 不再关闭 `STATISTICS_FACT_WRITES`，20 个会话按 10 对 10 错构造，断言每会话恰一条 Attempt、恰一条 AnswerFact（`(source_id, question_id_snapshot)` 不重复）、Wrong 仅覆盖答错用户且 `wrong_count=1`，并验证重复 sweep 零写入。新增 `test_retryable_failure_recovers_on_the_next_sweep`：在 settlement 接缝注入一次 `sqlalchemy.exc.OperationalError`（可重试类，而非永久畸形数据），断言该会话保持 `active`、不被隔离为 `expired`，同批其它会话照常结算，**下一轮** sweep 将其结算成功且只产生一条 Attempt。

**证据**：隔离 PostgreSQL `test_postgres_*` `Ran 9 tests, OK`；日志中可见 worker 记录该瞬时故障并继续的预期输出。AC-REV4-17、AC-REV4-18 通过。

### Q20: 练习会话并发准入（已关闭，2026-09-15）
**现象**：用户级准入锁和 20 路同/不同用户测试已实现，但 advisory lock 使用裸 `user_id`，且该套 PostgreSQL 测试没有覆盖同题作答的 PracticeAttempt/Wrong/AnswerFact 幂等。

**诊断与修复**：新增 `backend/app/services/postgres_locks.py`，把 advisory lock 收敛为单一入口 `acquire_advisory_xact_lock(db, namespace, key)`，命名空间集中注册在 `ADVISORY_LOCK_NAMESPACES`，练习会话使用 `PRACTICE_SESSION_LOCK_NAMESPACE`（由 `"PRCS"` 打包为 int4 = 1347568467）。`backend/app/api/v1/practice_sessions.py` 不再直接拼写 `pg_advisory_xact_lock`。隔离 PostgreSQL 实测：`test_advisory_lock_uses_the_declared_namespace` 断言实际持有 `(命名空间, user_id, objsubid=2)` 且不存在裸单键锁；`test_same_question_answered_concurrently_is_recorded_once` 在 facts 写入开启下 20 路同题作答只写 1 条 PracticeAttempt、1 条 Wrong、1 条 AnswerFact；`test_advisory_lock_namespace.py` 提供静态守卫，禁止任何业务模块再次直接调用 `pg_advisory*`。AC-REV4-20 通过。

### Q21: 唯一 Attempt 迁移演练（已关闭，2026-09-15）
**现象**：迁移已增加重复预检并完成一次人工隔离库演练，但 CI 的 PostgreSQL job 不运行迁移专项；`test_migration_024.py` 仍是 SQLite + fake operations。

**诊断与修复进展**：`test_postgres_migration_lanes.py` 已证明正常车道可升级，重复 `session_id` 会在 024 处安全阻断并保留升级前数据；CI 能发现该测试。第五轮审计确认其恢复步骤将 88+77 求和为一条 165 分 Attempt、覆盖 `score/total_score` 并删除另一条 Attempt。这保留了数值和，却破坏了两次历史成绩、答案快照和单次考试语义，与“只解除错误关联、不删除或覆盖历史成绩”冲突。AC-REV4-21 调整为部分通过。

**建议方案**：重复车道保留两条 Attempt 的原始分数、答案、快照和时间，只解除或修正错误 `session_id` 关联；升级后逐字段断言两条历史记录都存在且未变化。

**修复（2026-09-15）**：已按上述要求实现。`session_id` 可空，`uq_attempts_session_id` 是 `WHERE session_id IS NOT NULL` 的部分唯一索引，因此把冗余行 `session_id` 置 `NULL` 即可满足约束；两行 Attempt 与 88/77 原始分数、答案、快照、时间全部保留。测试在裁决前后**逐列**比较两条记录（除 `session_id` 外不得有任何差异），断言恰一条保留关联、分数和仍为 165、并可升级到 head。迁移 024 的报错信息同步补上该无损指引（禁止求和合并后删除）。**证据**：隔离 PostgreSQL `Ran 9 tests, OK`。

### Q19: 事实统计正确性与有界 SQL（部分重新打开，2026-09-15）（已关闭）
**现象**：三类入口已经切到 AnswerFact 聚合，但排行榜漏算白卷，部分路径仍有大表 Python 物化。

**诊断与修复进展**：Q22 的白卷/题库归属和 Q24 的非空逐题库 CI 已取得有效成果；Q23 的主要统计卡片和部分 COUNT DISTINCT 查询也已修复。第五轮审计重新打开 Q23 的最近提交名称缺口和 Q25 的历史线性物化问题，因此 Q19 不能整体关闭，AC-REV4-13 部分通过、AC-REV4-14～15 未通过。

**建议方案**：保持 facts 双写、关闭 facts 读取，按 S6 完成生产副本容量基线与具名签字后再开启读取。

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

### Q16/Q15 归档说明（已关闭）
Q16（答题事实表对账与统计 SQL 切换）和 Q15（上传边界与内存保护）已按上述归档完成代码、Docker 运行验收及文档同步；后续仅保留生产副本演练和容量基线，不再作为当前待解决 Bug。

## 当前验收风险

当前已确认问题见“新增待解决问题”；除这些问题外，仍有以下验收风险。

- 浏览器验收：正式支持范围为 Edge/Chrome（Chromium）。历史 Edge canary 有标记、revision 和大题量通过记录，但当前 Playwright 没有自动化这些业务场景；需补当前发布候选的 Chromium 真实页面证据。Firefox/WebKit 暂缓，不作为当前上线阻断。
- 并发压力：AC-REV4-17/18 的 facts 开启双 worker 与一次 `OperationalError` 下一轮恢复测试已补入，并有第五轮施工批隔离 PostgreSQL 记录；第六轮本机未配置隔离库，9 项专项按设计跳过。仍缺的是几十人混合容量、连接池/RSS/P95-P99和 worker 积压恢复的发布候选证据。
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
### Q26: Playwright 开发服务器冷启动造成导航误报（代码已修复，完整矩阵后移）

**现象**：三浏览器回归在临时 Debian 容器中全部于默认 30 秒 `page.goto` 超时，未进入断言。

**诊断**：Vite 首次依赖优化请求实测约 106 秒；问题来自开发服务器冷启动和并行工作区 IO，不是业务页面断言或 API 错误。

**建议方案**：Playwright `webServer` 先构建生产 bundle，再用 `vite preview` 提供静态资源；导航等待使用 commit/DOMContentLoaded，并设置显式超时。代码已落地。按第七轮支持范围决策，下一轮只要求在本地/容器 Chromium 真实业务链中复验；GitHub Ubuntu 三浏览器矩阵后移。

### Q27: Playwright 已接入但核心业务回归缺失（Vitest 已关闭，Playwright 仍打开）

**现象**：当前 E2E 仅包含未登录跳转和直接调用浏览器 `Intl.DateTimeFormat`，没有覆盖考试标记、双标签页 revision、1000/5000/10000题导航、375px 溢出或应用页面时间。

**诊断**：三个浏览器 project 只会将现有两个 smoke 各运行一次；“配置列出6个用例”不能证明 AC-REV3-21/22 的真实业务场景。

**修复进展（Vitest，AC-REV4-22 通过）**：新增 `frontend/src/utils/examDraft.ts` 纯函数状态机（草稿 revision、标记/取消标记、409 冲突上下文、恢复决策、交卷门禁），`frontend/src/utils/examDraft.test.ts` 覆盖上述行为，`ExamDetail.vue` 已把内联决策改为委托调用该模块（页面只保留 ref、定时器、HTTP 与 sessionStorage）。Vitest 现为 3 文件 53 项全部通过，`vue-tsc -b --noEmit` 与生产构建退出码 0。

**剩余（Playwright）**：需要以 Chromium 运行真实页面与大题量矩阵（登录、考试恢复、多选全选及交卷判分、标记/revision、1000+ 题、375px、非北京时间宿主下的页面北京时间），并归档报告、trace 与失败截图；Edge/Chrome 安装版各执行一次 smoke。Firefox/WebKit 暂缓，不作为当前上线阻断。

**第六轮补充诊断（2026-09-16）**：当前 frontend CI job 只构建并启动 Vite preview，没有 FastAPI、PostgreSQL、测试用户或考试 fixture，无法直接执行服务端草稿/交卷/判分业务闭环；workflow 也没有上传 Playwright `test-results`/trace 的 artifact 步骤。后续不能只增加 spec，必须同时补隔离后端环境、确定性数据和失败证据归档。

**第七轮支持范围调整（2026-09-16）**：当前正式支持 Edge/Chrome（Chromium）；原三浏览器 AC 不再整体作为上线门禁。完整 GitHub CI 同步后移，下一轮先建设本地/容器一键 `release-check` 和 Chromium 真实业务链，失败即停并归档；Firefox/WebKit 与完整 CI 作为后续防回归优化恢复。

### Q28: parity fixture 误连业务库可能删除真实数据（已关闭，2026-09-16）

**现象**：`scripts/seed_parity_fixture.py` 运行时会先删除多个模型中所有 `id >= 9000` 的行，再写入固定 ID 测试数据。

**诊断**：脚本直接使用应用 `SessionLocal`，没有检查数据库名或 Schema 是否为隔离环境，也没有 `--allow-reset` 等显式破坏性参数。CI 当前使用一次性 PostgreSQL 服务，但人工误用、环境变量配置错误或后续 workflow 复用仍可能让脚本连接业务库。

**修复**：新增纯函数 `target_guard_problems(database, schema, *, allow_reset, expect_database)`，默认拒绝 reset，要求**同时**满足「显式 `--allow-reset`」与「数据库名/Schema 含隔离标识（`parity`/`_r4`/`review`/`fixture`/`_ci`/`_test`/`sandbox`）」，可选 `--expect-database` 作第三重断言。校验在任何 DML 之前完成，被拒绝时打印**全部**原因并以退出码 `3` 结束，目标库零写入。CI `backend` job 数据库名改为 `exam_system_ci` 并在 seed 步骤传入 `--allow-reset --expect-database exam_system_ci`。

**证据**：`backend/tests/test_seed_fixture_guard.py` 8 项通过，覆盖错误库名、缺参数、两条件同时缺失、正确隔离库、Schema 单独命中、大小写不敏感，以及「没有任何标识匹配业务库名 `exam_system`」的守护。隔离库实测：无 `--allow-reset` → 退出 3 且六张表预留区计数全为 0；`--expect-database` 不匹配 → 退出 3；两条件满足 → `parity fixture ready`。

**第六轮重新打开原因**：`current_schema()` 只表明 `search_path` 中第一个现存 Schema，不证明每个未限定表名实际属于该 Schema。若 `search_path=parity_fixture,public`、前者无目标表而后者存在业务表，现有 guard 会因 Schema 名含 `parity` 放行，随后 ORM DML 仍可能落到 `public`。纯函数还会放行 `production_review.public`，说明 marker 是宽松子串而非严格隔离身份。修复必须取消 Schema-only 放行或锁定 search path 并逐表校验 namespace，同时把 `--expect-database` 变为强制精确确认。

**修复（2026-09-16，按第六轮要求）**：三项要求全部落地。

1. **Schema-only 放行取消**：只有**数据库名**含隔离标识才可能放行；拒绝信息明确说明"Schema 名含标识不被接受，未限定的表名会沿 search_path 落到 public"。
2. **`--expect-database` 强制精确确认**：改为 argparse 必填，且须与连接的数据库完全一致，消除"过期的 DATABASE_URL 恰好含标识"的可能。
3. **锁定 search path + 逐表 namespace 校验**：连接成功后先 `set_config('search_path', <schema>)`，再通过 `pg_class`/`pg_namespace` 逐表核验每个将被删除的表都**唯一**归属于该 Schema；`RESET_MODELS` 同时供守卫与 `_reset` 使用，避免两处清单漂移。

**证据**：单测 `backend/tests/test_seed_fixture_guard.py` 9 项（含「Schema 标识单独命中必须拒绝」「缺 `--expect-database` 必须拒绝」）；真实 PostgreSQL 双 Schema 测试 `backend/tests/test_postgres_fixture_guard.py` 4 项（`parity_fixture` 无表 + `public` 有表的场景被拒，且拒绝后预留区行数为 0）。隔离库端到端：以业务库名 `exam_system` 运行 → 退出 3、同时报出"无标识"与"库名不一致"两个原因、六张表预留区计数保持 0。隔离库 parity 复跑 `match=true`、`total_differences=0`、`scopes_checked=4`。

### Q29: facts verifier 差异报告没有完整输出上界（已关闭，2026-09-15）

**现象**：`--max-diffs` 生效后，差异报告在大规模失败时仍可能随题库、用户或响应字典大小持续膨胀。

**诊断**：`_shape()` 递归保留字典全部 key，`Reporter.failed_scopes` 无上限追加；参数只限制 `samples`。

**修复**：`_shape()` 限制 key 数（`SHAPE_MAX_KEYS=20`）与递归深度（`SHAPE_MAX_DEPTH=3`），超限输出 `__truncated_keys__` 计数与 `<type depth limit>`；`_Reporter.failed_scopes` 有上限（`FAILED_SCOPE_LIMIT=50`），并用规范化身份集合去重，同时给出精确的 `distinct_failed_scopes` 与 `failed_scopes_truncated`——顺带修掉了「scope 被挤出上限列表后被重复计数」的缺陷。`bank_ids_sample` 统一用 `BANK_ID_SAMPLE_LIMIT`。报告新增 `report_bounds`。

**证据**：`backend/tests/test_verify_answer_facts_bounds.py` 14 项通过，含 5000 key 的截断标记、40 层嵌套的深度上限、**500 vs 50000 key 输入下负载差值 ≤10 字符且 <2000**（证明不随数据线性增长）、`failed_scopes` 上限但计数精确、上限内不置截断标志、以及「`--max-diffs` 不能掩盖失败」。隔离库实跑报告含 `report_bounds` 与 `distinct_failed_scopes`，`match=true`。

### Q30: 试卷成绩排名与 CSV 导出未走统一展示名解析（已关闭，2026-09-16）

**现象**：`backend/app/api/v1/exams.py` 的 `GET /exams/{id}/rankings`（约 1011 行）与 `GET /exams/{id}/export`（约 1192 行）仍用 `attempt.username_snapshot or f"用户#{attempt.user_id or '已删除'}"` 直接取历史快照名，未经过 `app/services/display_names.py`。

**诊断**：这是 AUD5-06 的同类问题，只是发生在考试域而不是统计看板域——用户改名后，管理员数据看板/最近提交已显示当前名称，而试卷成绩弹窗与导出 CSV 仍显示旧名；且兜底字面量是 `用户#N`，与统一规则约定的 `已删除用户` 不一致。

**影响范围**：目前 `verify_answer_facts.py` 只对账统计入口，因此这条不一致不会被 parity 门禁捕获。

**建议方案**：与 `recent_submissions` 同样处理——把排名/导出涉及的 Attempt 纳入观察阶段后用 `UserNames` 解析，并把兜底改为 `USER_FALLBACK`。需同时补充考试域的两路径/改名契约测试，并注意导出 CSV 是外部交付物，变更前确认前端与使用者对名称列的预期。本批未改动。

**修复（2026-09-16）**：`exams.py` 新增共享接缝 `_attempt_display_names(db, attempts)` / `_attempt_display_name(names, attempt)`，排名与 CSV 导出都改为经 `UserNames` 解析：现存实体显示当前名称（改名立即生效）、删除实体回退最新快照、无 ID 用 `USER_FALLBACK`（替代原先的 `用户#N`）。现存用户只按 Attempt **实际引用的 ID** 投影，替代原先 `db.query(User).all()` 的全表读取。

**证据**：`backend/tests/test_exam_display_names.py` 5 项通过——改名用户显示当前名称且旧名不出现、删除用户显示最新快照、无 ID 行用 `已删除用户`、live 查询**必须**带 `IN` 过滤且只查一次（有界性断言）、行序无关性。

**注意**：导出 CSV 是外部交付物，名称列语义从"历史快照优先"变为"当前名称优先"，与看板一致；如线下有依赖旧名称列的对账流程需同步知会。

### Q31: AUD5-02 统计路径有界化（保留，含 10× 证据要求）

**现象**：`rankings.py` 全量分组后 Python 排序截 Top10；`analysis.py` 全量 source 分组、Python 构造全量 `exam_source_ids` 再发大 `IN` 查询、一次性加载全部无法归属练习来源；`users.py` 按 source 分组加载全部事实行、加载用户全部历史 Attempt 后才在 Python 截取 20。

**诊断**：审计已给出逐行证据（`Review5AuditReport.md` §4 AUD5-02）。本批未施工的原因不是不可施工，而是无法同时提供 AC-REV4-14/15 要求的另一半证据——「代表数据规模扩大 10 倍时应用内存不随历史明细线性增长」需要 1×/10× 数据集的 `EXPLAIN (ANALYZE, BUFFERS)`、实际返回行、RSS 与 P95/P99 归档；只改查询不补规模证据仍只能判部分通过，却会引入跨三个统计模块且必须维持 `match=true` 的重构风险。

**建议方案**：单独成批。先建 1×/10× 数据集与测量脚本，再逐入口把 Top N、排名与个人历史改为 PostgreSQL 排序/窗口/LIMIT，每一步都用 `verify_answer_facts.py` 的 `match=true` 与 10× 内存曲线双重验证。对应 AUD5-02、AC-REV4-14～15、AC-REV4-27。

**2026-09-16 施工进展**：管理员看板的「Python 构造全量 `exam_source_ids` 再发大 `IN`」改为数据库端半连接；「一次性加载全部无法归属练习来源并在 Python 求残差」改为单标量聚合（用 `case` 表达式保持跨方言）。施工批隔离库 parity 复跑 `match=true`、`total_differences=0`、`scopes_checked=4`。

**第七轮纠偏**：只能把未知练习残差计为 1 处真正有界化。半连接后的 exam score 查询仍对所有带 fact 的 Attempt执行 `.all()` 并构造全量 `exam_scores`字典；同函数 `activity_rows` 仍按全部 source 分组拉回 Python，因此只是消除了巨大 `IN` 参数列表，没有消除历史规模线性内存。`rankings.py` Top10、`users.py` facts/Attempt 全量加载等其余缺口也仍存在，且无 1×/10× 容量证据。AC-REV4-14～15 维持未通过。

**2026-09-16 第七轮施工结果（代码侧完成，附 1×/10× 证据）**：管理员看板改为 per-source 两级 SQL 聚合（`MAX(case … Attempt.score)` 保证 Attempt 分数只计一次，只读身份级行），`exam_scores` 全量字典与 `activity_rows` 全量物化删除；`users.py` 个人看板 facts 读路径全部 SQL 化（fact 题库名分组、`MIN(bank_id_snapshot)` 决定性事实归属、`COALESCE(attempt 快照, 现存 Exam.bank_id, fact 推导)` 三级归属、`ROW_NUMBER` 窗口每题库最新 20 条 + 全局 LIMIT 20 且保持 NULLS-last 与 `round(…,1)` 语义）；`rankings.py` facts v2 路径经核验本就有界，无需改动。新增守卫式基准脚本 `scripts/bench_statistics.py`（隔离库实测，`--runs 5`）：facts **2005 → 20005（10×）** 时管理员看板 P50 **12.12 → 41.21ms（3.4×，亚线性）**、个人看板 P50 **17.48 → 18.76ms（持平）**、返回行恒定、**进程峰值 RSS 104164 → 104328 KB（+0.16%）**；隔离 fixture 全链复跑 `match=true`、`total_differences=0`、`scopes_checked=4`。AC-REV4-14～15 更新为**有条件通过**：本地规模证据已归档，生产数据副本的规模演练证据归入 R7-S3。详见 `Review7AcceptanceReport.md` §10.3。

### Q32: 考试多选草稿没有统一归一化（部分修复，重新打开，2026-09-16）（已关闭）

**现象**：`multipleChoice.ts` 已有 `normalizeMultipleAnswer()`，但 `ExamDetail.vue` 的 `getArrAnswer()` 仍只接受数组。服务端或旧本地草稿若保存 `"A,C"`、`"A，C"` 或 JSON 字符串，导航会把非空字符串视为已答，复选框却显示为全未选。`isEveryOptionSelected()` 只比较选项数和已选数，等长但内容错误时还可能禁用“全选”。

**诊断**：第五轮新增的 18 项 Vitest 验证了纯函数，但归一化函数只用于提交后的正确答案高亮，没有接入考试草稿恢复或 `getArrAnswer()`；也没有组件/API/Playwright 覆盖“恢复→全选→同步→交卷→服务端判分”。因此不能据纯函数测试关闭用户反馈的偶发链路问题。

**建议方案**：恢复草稿时按题目类型和当前 options 将多选值规范为结构化数组；选项文本含逗号时只接受 JSON 数组，禁止猜测拆分；全选状态改为集合包含关系；补 Vue 组件测试、后端契约测试和三浏览器真实交卷回归。

**修复（2026-09-16）**：
- 新增 `selectionForQuestion(question, answer)`：按当前题目的 options 把草稿值归一化为**结构化数组**，兼容 `"A,C"`、`"A，C"`、JSON 字符串、重复值与已不存在的选项；`ExamDetail.vue` 的 `getArrAnswer()` 改为调用它，修复"导航显示已答但复选框全空"的不一致。
- `isEveryOptionSelected()` 改为**集合包含**判断而非长度相等：等长但含重复值或过期选项时不再错误禁用"全选"。
- 零选项题保持禁用（与抽取前 `0 === 0` 行为一致），避免纯抽取改变行为。

**证据**：`multipleChoice.test.ts` 由 18 项扩至 **25 项**（归一化、去重、过期选项剔除、集合判断、空选项题）；前端 `vue-tsc -b --noEmit` 退出 0、Vitest 4 文件 78 项通过、`vite build` 退出 0。

**尚未覆盖**：Vue 组件级测试与 Chromium 真实"恢复→全选→同步→交卷→判分"回归，依赖 Q27 的 E2E 环境，仍开放。另注：审计建议"选项文本含逗号时只接受 JSON 数组、禁止猜测拆分"未实现——当前归一化仍会按逗号拆分，若存量题目选项本身含逗号，可能把一个选项拆成两个。该风险依赖 F5 的 58 条逗号选项 warning 处置结论，需管理员决定后再收紧。

**第七轮纠偏**：`getArrAnswer()` 只返回供 checkbox 显示的临时数组，并没有规范化 `answers.value`。`isAnswered()`、`persistLocalDraft()`、`syncServerDraft()` 和 `doSubmit()` 仍读取原始值；例如旧值 `"X"` 或只包含已删除选项时，导航仍显示已答、复选框为空，且原始值继续进入 PUT/POST payload。因此合法 `"A,C"` 的显示修复和集合全选成果保留，但 Q32 不能关闭。下一步应在草稿恢复边界按题目一次性规范化整个状态，并补组件/API/E2E。

**2026-09-16 第七轮施工结果（状态层闭环，代码侧关闭）**：新增 `examDraft.normalizeAnswerForQuestion()` / `normalizeAnswersState()` 纯函数，并在 `ExamDetail.vue` 的两个恢复边界（`restoreDraft()`——含本地题目列表覆盖场景——与 `acceptServerDraft()` 冲突接受路径）接线：整个 `answers` 状态按题目类型与当前 options 一次性规范化，导航、复选框、`persistLocalDraft()`、草稿 PUT 与交卷 payload 从第一次渲染起消费同一份归一化状态。单选/判断采用**精确匹配优先**规则：原始值精确等于某选项时优先保留（选项文本本身含逗号时不再被误拆），否则解析旧多选式草稿取第一个合法选项，无合法值则丢弃键；多选值归一为选项序结构化数组；不属于当前试卷的陈旧键直接丢弃。组件测试 `ExamDetail.draft.test.ts`（真实 element-plus 挂载 + mock 路由/store/http）覆盖三个恢复场景并断言 PUT 载荷、导航状态、sessionStorage 持久值；纯函数测试 `examDraft.test.ts` 扩充 9 例。前端 `vue-tsc` 退出 0、Vitest **89 项通过**、`vite build` 退出 0。仍开放的部分：Chromium 真实"恢复→全选→同步→交卷→判分"回归依赖 R7-S3 的 E2E 环境；Q32 的代码侧缺口关闭，E2E 归档后 Q32 整体关闭。

### Q33: 线上 014→030 发布迁移车道不完整（新增，2026-09-16）（已关闭）

**现象**：线上业务数据库当前为 Alembic 014，但 CI 的真实 PostgreSQL 迁移测试只从 023 升级到 head。README 的已有实例流程启动新 backend 后即视为自动迁移，未串联迁移前预检、历史快照 dry-run/回填、answer facts 回填、逐题库对账与失败即停。

**诊断**：第七轮在一次性 PostgreSQL 数据库证明小样本 014→030 正常车道可保持用户/题库/题目/试卷/成绩/练习/补充记录和分值快照；重复 session 会在 024 处让整个升级事务回滚到 014，2 条 Attempt/165 分不变，无损解除错误关联后可重试成功。但 `backfill_attempt_bank_snapshots.py` 在 backend 容器直接运行会因缺少 `/app` fallback 报 `ModuleNotFoundError: app`，普通 shell 又可能在该步骤失败后继续 facts 和 verifier。迁移 017/018 还会全量加载并逐行更新历史数据，尚无线上备份副本的耗时、RSS、锁等待和恢复证据。

**建议方案**：新增 014 正常/重复 PostgreSQL 自动化车道与单一发布编排入口，先纳入本地/容器 `release-check`，默认失败即停并输出有界 JSON 报告；完整 CI 恢复后再接入。统一所有脚本的容器导入路径；从线上 014 备份恢复隔离副本，验证迁移前后表行数、成绩和、快照、FK/索引、unresolved、全局/逐题库 parity、耗时/RSS/锁等待及备份恢复。017/018 不支持安全 downgrade，生产回滚必须依赖已演练的数据库备份。

**2026-09-16 第七轮施工结果（代码侧关闭）**：`backend/tests/test_postgres_migration_lanes.py` 新增 014 双车道自动化——正常车道在 **013 播种**（还原 013/014 时代 schema）使真实 `014._backfill_attempt_snapshots` 在升级途中执行，重复车道验证 024 拒绝回滚整条升级事务后无损解除、两条 Attempt/165 分保持到 030；隔离库容器实测 `Ran 4 tests, OK`。新增单一编排入口 `scripts/release_check.py`：prechecks（版本/重复 session 有界采样/磁盘余量）→ Alembic → 快照 dry-run+回填 → facts 回填 → 进程内 parity verifier → final_revision，固定顺序失败即停，PostgreSQL-only + `--expect-database` 精确匹配 + `--confirm-backup-taken` 守卫，退出码契约 0/1/3，有界 JSON 报告；端到端实测一次性 014 库升级到 030 六步骤全 `ok`（退出码 0）、守卫拒绝路径实测退出码 3。五个维护脚本统一 `Path("/app")` 容器 fallback 并由 `test_release_check_gates.py` 静态钉住（AUD7-02 的 `ModuleNotFoundError` 复现路径关闭）。剩余开放部分：生产备份副本的恢复/升级/回滚演练与耗时/RSS/锁等待归档，归入 R7-S3。详见 `Review7AcceptanceReport.md` §10.1。

**第八轮纠偏**：上述代码和隔离容器证据保留为历史施工记录，但标准 backend 镜像未打包根目录 scripts，README 命令的时序与解释器也不可用；Q33 重新打开，当前状态见 Q34/Q35 和 `Review8AuditReport.md`。

### Q34: release-check 未进入正式镜像且升级手册会绕过门禁（新增，2026-09-16）

**现象**：Compose backend 以 `./backend` 为构建上下文，根目录 `scripts/release_check.py` 不在镜像中；开发容器的 `/app/scripts` 经 `docker diff` 证实为容器新增层。README 又在加载新镜像/源码之前执行脚本，使用的系统 `python` 无项目依赖；Linux 路径未执行 release-check，后续直接启动 backend 自动迁移。

**诊断**：第七轮端到端验证依赖人工复制脚本/代码后的开发容器，测试只扫描宿主源码字符串，没有验证全新镜像交付物。手册也没有先停止写流量，备份后新增业务数据可能在回滚时丢失。

**建议方案**：把发布脚本固定打进镜像并新增镜像级 `--help` 测试；Windows/Linux 都改为停流量→备份→加载产物→只启动 DB→一次性容器 `uv run python` 执行并归档 release-check→成功后启动服务→health/smoke。禁止依赖 `docker cp`。

### Q35: release-check 可假绿且失败报告不可处置（新增，2026-09-16）

**现象**：当前版本只报告、不强制起点 014；`max_unresolved=-1` 默认放行任意 unresolved，且阈值在正式回填后才检查；重复组先全量 `.all()`，发生失败时 sample/report 又被异常丢弃。verifier/unresolved 失败也只留下概括 reason。

**诊断**：退出码 0 不能证明从 014 出发或全部快照已裁决；退出码 1 的 JSON 又缺少 duplicate IDs、unresolved IDs 和 diff 样本。数值参数可传负数关闭部分门禁，README 未持久化报告，脚本也未包含 health/smoke/E2E。

**建议方案**：强制 `--expect-revision 014` 与连接后 `current_database()`；默认 unresolved=0 且 dry-run 先阻断；SQL count+LIMIT 采样；异常携带 bounded report；校验参数；报告落盘失败即失败；明确数据库 phase 与应用 health/smoke/E2E phase 的 fail-stop 组合。

### Q36: 统计 Top N 与错题计数仍无界，10× 基准不能证明关闭（新增，2026-09-16）

**现象**：管理员 facts 看板把全部身份组 `.all()` 后在 Python 排序取 20；个人 facts 看板把全部 distinct `(bank, name, question_id)` 错题行拉回再用 set 计数。每题库历史窗口也可能返回 `20 × 题库数`。

**诊断**：现有 benchmark 只观察最终 API list 长度，天然看不到内部全量行；`ru_maxrss` 混入建表/清库/seed 峰值，没有 SQL 实际行数和 `EXPLAIN (ANALYZE, BUFFERS)`。Q31 与 AC-REV4-14～15 的关闭证据不足。

**建议方案**：Top 20 完全下推 SQL；错题按 bank ID `COUNT(DISTINCT question_id)`；历史分页或设题库上限；分别放大历史和用户，外部预置数据后用新进程测请求 RSS、SQL 实际行、P95/P99、连接池与 EXPLAIN。

**R8 施工结果**：管理员 Top20 已在 SQL 内排序/LIMIT，个人错题改为按 bank 的 `COUNT(DISTINCT question_id_snapshot)`，每题库历史限定最近 20 个题库；两轴 20,005 facts 报告已产生。Q36 的代码物化缺口关闭，bench 工具质量转 Q40，生产混合容量继续作为发布签字。

### Q37: 生产 service smoke 改写业务配置并残留测试数据（P0，新增，2026-09-16）（已关闭）

**现象**：`release_check --phase service` 直接执行完整 `smoke-api.py`。脚本创建用户、题库、题目、试卷、考试/练习记录、错题、通知、反馈等数据，还把全部现有题库倒序并更换默认题库；结束时没有完整清理或恢复原配置。

**诊断**：这不是生产健康探针。任何中途失败都会留下已提交写入；即使成功，也会改变全局题库顺序/默认值。现有测试只断言脚本存在和被调用，没有零写入契约。

**建议方案**：完整 smoke 仅在生产备份恢复出的隔离副本执行；生产 service phase 改为专用只读探针，并以业务表计数、题库配置和用户安全状态前后完全一致作为验收。

**处置（R9-S0，2026-09-16，已关闭）**：service phase 已重写为严格只读探针（`PROBE_REQUEST_CONTRACT` 钉死请求面：未认证 401 + 纯读登录 + identity + 3 个只读 GET）；登录确认无 `last_login`/`token_version` 副作用；遇强制改密状态明确失败而非清标志。契约测试审计每一次出站请求（`test_release_check_gates.py::ServicePhaseTests`）。

### Q38: 离线包遗漏 release-check 镜像（P0，新增，2026-09-16）

**现象**：Compose 的 release-tools profile 需要独立 `exampracticesystem-release-check` 镜像，但 `export-images.ps1` 只导出 postgres/backend/frontend 三个 tar；README 加载三份镜像后就运行 release-check。

**诊断**：离线目标机只能现场 build 或直接失败，不能证明运行的是已验收不可变产物。现有镜像门禁没有覆盖 export/load/Compose 链路。

**建议方案**：backend/release-check 共用同一固定 image tag/digest，或显式导出第四镜像；新增 build→export→load→`compose run --no-build` 包级演练和 SHA-256 manifest。

**处置（R9-S1，2026-09-16，部分通过，转 Q42）**：compose 中 backend 与 release-check 已复用同一 `exampracticesystem-backend:${RELEASE_IMAGE_TAG:-latest}`，导出脚本也会生成 manifest；但 runner 尚未强制校验 artifact SHA/image ID/baked commit，包级演练验证的是本机 `latest` 的另存副本而非真实 `migration_package`。单镜像设计保留，完整性闭环由 Q42 接续。

### Q39: service 目标身份、runbook 失败传播和构建身份未闭环（P1，新增，2026-09-16）

**现象**：service phase 不调用数据库 guard，`--expect-database` 只写报告；health 不返回数据库名/revision/commit。PowerShell 不检查 `$LASTEXITCODE`，Linux 的 `echo $?` 会把最终状态重置为 0。`RELEASE_BUILD_COMMIT` 可空，镜像也无 Git commit label。

**诊断**：操作者可对错误实例运行 service check；脚本化执行可能在失败后继续；database/service/源码归档可能来自不同构建而报告仍显示通过。

**建议方案**：增加管理员 release identity 并精确核验；提供 PowerShell/bash 一键 fail-stop runner；构建时写入非空 release ID/commit，manifest 与两阶段报告记录并比对 image digest。

**处置（R9-S0/S2，2026-09-16，部分通过，转 Q41/Q43）**：`GET /about/release-identity` 与 service phase 的库名/revision/commit 精确比对成立；两个 runner 也已显式检查主要外部命令退出码。但 database phase 写入前不核验 baked commit，Windows build 未传递 `RELEASE_BUILD_COMMIT`，外置路径与 frontend 流量窗口仍存在。service 身份检查保留关闭，其余由 Q41/Q43 接续。

### Q40: 两轴统计 bench 报告污染且不会按阈值失败（P2，新增，2026-09-16）（已关闭）

**现象**：request recorder 未停止就执行 EXPLAIN，导致 EXPLAIN 自身进入 `sql_profiles`；`run_measure()` 不检查 EXPLAIN error/root null、SQL 返回行、RSS 或连接池阈值，最终无条件 `passed=true`。

**诊断**：本次 80/22 在重放前计算，既有 R8 数值可保留，但报告 SQL 清单不纯，脚本也只是采证器而非自动门禁。

**建议方案**：停止 recorder 后重放或使用独立 engine；分开 request/explain profiles；把缺失字段、计划错误、返回行超限、连接未归还与容量阈值转为失败退出码。

**处置（R9-S2b，2026-09-16，已关闭）**：`run_measure` 先 `recorder.stop()` 再做 EXPLAIN 重放（request profiles 不再含 EXPLAIN 语句，explain 独立成段）；新增 `_self_judge` 自判定（EXPLAIN error/root null、`sql_returns_max_rows` 超 200 行契约、连接泄漏、报告字段缺失均转失败退出码 1）。首轮实跑即抓到 gauge 先于 session.close 定格的时序 bug，修正后两轴 10× 复跑全绿（history P50 48.29ms/max_rows 80、users P50 37.65ms/max_rows 22、`current_checked_out=0`）。混合容量阈值本身仍归 R9-S3 签字。

### Q41: database phase 写入前未核验镜像真实构建身份（P0，新增，2026-09-16）

**现象**：database phase 只校验 PostgreSQL、库名和备份确认，不读取镜像内 `/app/release_build_commit.txt`。Windows runner 取得 `$BuildCommit` 后直接执行 Compose build，没有设置 `RELEASE_BUILD_COMMIT`；本机现有 backend 镜像实测烧录值为 `development`。

**诊断**：错误或陈旧镜像可以先对线上 014 执行 Alembic、回填和对账，直到 backend 启动后的 service phase 才因 commit 不匹配失败。这不是写前保护，备份可恢复也不能替代产物身份门禁。

**建议方案**：两 phase 共用数据库访问前的 baked commit guard；生产拒绝空值、`development`、`unknown`；database 报告同时记录 expected/actual；修复 PowerShell 环境变量传递，并以错 commit 反向测试断言 engine/Alembic/backfill 零调用。

### Q42: manifest 与真实离线包没有被发布入口强制消费（P1，新增，2026-09-16）（已关闭）

**现象**：manifest 虽记录 commit、image ID 和 SHA-256，runner 却只读取 commit；`verify_release_package.ps1` 自行另存本机 `latest`，没有直接消费 export 生成的 tar/manifest。`-NoBuild` 不检查镜像 commit，export 也不拒绝脏工作树。

**诊断**：源码归档、manifest 与镜像可来自不同内容，现有演练仍会通过；目标机 load 后也没有自动确认 artifact SHA、image ID 和 baked commit。

**建议方案**：export 默认要求工作树干净，NoBuild 强制镜像 commit=HEAD；runner 停业务前验证 manifest 和全部 artifact SHA，load 后核对 image ID/baked commit；包级演练直接消费真实 `migration_package` 并消除原 tag/缓存造成的假阳性。

**处置（R10-S1，2026-09-16，已关闭）**：`export-images.ps1` 默认拒绝脏工作树（`-AllowDirty` 例外且 manifest 记 `worktree_dirty=true`/`production_candidate=false`），`-NoBuild` 先读镜像内 baked commit 且必须等于 HEAD 否则拒绝导出陈旧镜像。新增 `scripts/verify_release_manifest.py`（纯标准库）：结构/`worktree_dirty`/全部 artifact SHA-256/40-hex commit 校验，被 bash runner 与包级演练消费；`release.ps1` 内联等价校验（`ConvertFrom-Json` + `Get-FileHash`）。两 runner 在停业务/备份**之前**完成包校验，`-SkipBuild` 路径强制比对 `backend_image_id`，构建/加载后读取镜像内 baked commit 必须等于 manifest commit。`verify_release_package.ps1` 重写为直接消费真实 `migration_package`（manifest 校验 → 移除本机目标 tag → load 真实 `exam-backend.tar` → 断言 image ID 与 baked commit → 临时 Compose `--pull never` 跑 `release_check --help`）。

### Q43: runner 外置路径与 frontend 流量门禁未闭环（P1，新增，2026-09-16）

**现象**：PowerShell 推荐命令没有传外置 manifest，Linux runner 固定读取仓库内路径；report 参数与 Compose `/reports` 挂载可能分离。service 探针前同时启动 backend/frontend，4074 会在探针失败前短暂开放。

**诊断**：离线源码通常没有 `.git`，路径 fallback 不可靠；“失败即下线”并不等于“验收前不开放流量”。现有 runner 测试主要扫描字符串，没有动态执行失败分支。

**建议方案**：两 runner 统一 package/manifest/report 参数与解析规则；先只启动 backend，在 Compose 内网完成 service probe 后再启动 frontend；使用 fake docker/backup shim 动态断言 database/service 失败时的命令序列。

### Q44: 生产只读 probe 缺少真实零变化和响应语义证据（P2，新增，2026-09-16）（已关闭）

**现象**：当前请求面代码确实无业务写入，但测试只 mock HTTP 方法/path；`/banks` 是全量列表，响应截断或 health 返回 `degraded` 时仍可能因 HTTP 200 被判成功，管理员身份不符也只记录。

**诊断**：源代码“看起来只读”不能证明真实 PostgreSQL 与全局题库配置在登录和列表请求后完全不变，也不能证明探针读取到完整且语义健康的响应。

**建议方案**：在真实隔离 PostgreSQL 上比较 probe 前后业务表、题库排序/默认值和用户安全字段快照；改用有界摘要或限制列表，并强制断言未截断、管理员身份和 `health.status=healthy`。

**处置（R10-S2，2026-09-16，代码侧关闭；真实库快照归 R10-S3）**：`_probe_request` 对截断 body 打 `body_truncated` 标记；`_step_probe_read_only` 升级为语义断言——响应未截断、`/users/me` 必须管理员身份、`/about/health` 必须 `status=healthy`、`/banks` 必须为 JSON 列表且 ≤ `PROBE_MAX_BANKS`（100），任一不满足即 fail。新增 ProbeResponseSemanticsTests 5 项（happy path 语义记录 + degraded/non-admin/truncated/超界各反向分支）。真实隔离 PostgreSQL 前后快照比较需要完整应用栈，归入 R10-S3 外部验收执行。

### Q45: runner 校验后重建使错误内容可冒充正确 commit（P0，新增，2026-09-16）（已关闭）

**现象**：两个 runner 都先验证当前 backend 镜像，随后在默认非 SkipBuild 路径执行 `docker compose build` 覆盖同一 tag；image ID 只在 SkipBuild 路径比较，build 后直接进入 database phase。

**诊断**：runner 把 manifest commit 烧进目标机当前源码。源码未正确解包、被修改或与 source archive 不同时，错误镜像仍携带正确 baked commit，release-check 写前 guard 无法分辨并会执行迁移。现有动态测试固定走 `--skip-build`，没有覆盖默认路径。

**建议方案**：生产 runner 强制 SkipBuild/`--pull never`，只接受已 load 且 image ID 精确匹配的导出镜像；在线 build 移到非生产开发入口。补 build 后身份不同则 database 零调用的反向测试。

**处置（R11-S0，2026-09-16，代码侧关闭）**：两个生产 runner 彻底删除构建能力——`release.ps1` 去掉 `-SkipBuild` 与 `$env:RELEASE_BUILD_COMMIT` 注入，`release.sh` 去掉 `SKIP_BUILD` 分支（旧 `--skip-build` 显式退出 2）。runner 从 manifest 的 `backend_image`/`frontend_image` 解析 tag 并导出 `RELEASE_IMAGE_TAG`，使 compose 实际运行的镜像就是被验证的镜像；`docker image inspect --format {{.Id}}` 与镜像内 baked commit 双重比对，`up --no-build` + `run --pull never` 贯穿全程，身份不符时在任何 `compose stop`/`compose run` 之前中止。开发构建仍由 `verify_release_image.py`（构建侧门禁，非生产入口）承担。反向测试：bash 与 PowerShell 各断言 backend/frontend image ID 错配、baked commit 陈旧时 `compose run` 零调用；静态钉「无 `compose build`」。

### Q46: manifest 未强制完整发布 Schema 与 frontend 身份（P1，新增，2026-09-16）（已关闭）

**现象**：校验器只哈希 `artifacts` 中已列出的文件，不要求 source/backend/frontend/postgres 四项，不拒绝空 image ID 或 `production_candidate=false`；NoArchive 仍可标为生产候选，NoBuild 只验证 backend commit。

**诊断**：不完整包、缺源码包或当前 backend + 陈旧 frontend 的拼装包可以通过。PowerShell runner 又复制了一套更宽松的内联校验；包级 drill 只 load backend。

**建议方案**：版本化 schema、固定 required artifacts、安全 basename、production candidate 和 backend/frontend image ID/commit 全部强制；NoArchive 禁止生产，NoBuild 验双镜像；三个入口共用校验器并实际消费两份应用 tar。

**处置（R11-S1，2026-09-16，代码侧关闭）**：`verify_release_manifest.py` 重写为版本化 Schema v1，强制 `schema_version=1`、固定四个 required artifacts（多一个少一个都拒）、artifact 名路径安全、`worktree_dirty=false`、`production_candidate=true`、backend/frontend 非空引用与 `sha256:<64hex>` image ID、`frontend_build_commit==build_commit`、全量 SHA-256；单测 17 项覆盖全部分支。`export-images.ps1` 写 `schema_version`/`frontend_image`/`frontend_image_id`/`frontend_build_commit`，frontend tar 改用 manifest tag，构建后重新核验两个镜像，`-NoArchive` 记 `production_blockers=[no_source_archive]` 且 `production_candidate=false`，`-NoBuild` 校验两个应用镜像。两个 runner 与包级 drill 全部改用该单一校验器（不再有宽松内联实现）；drill 实际 `docker load` 并核验 backend+frontend 两份真实 tar。`verify_release_image.py` 增加 `--frontend-image`。

### Q47: service 探针前仍有 backend 8000 与已有 frontend 流量（P1，新增，2026-09-16）（已关闭）

**现象**：Compose backend 始终发布宿主机 8000；runner 启动 backend 后才做 probe。单独 service 分支不会先停止已有 frontend，故“frontend 从未启动”只对刚执行完 database 的初始状态成立。

**诊断**：局域网可绕过 4074 直接访问 API；service-only 重跑期间已有前端也可继续请求。测试只断言命令文本顺序，没有模拟初始运行状态或端口可达性。

**建议方案**：发布探针 backend 使用不发布宿主端口的 Compose override；service 分支先停止 frontend；补已有 frontend 与 8000 不可达的动态验收。

**处置（R11-S2，2026-09-16，代码侧关闭）**：compose backend 端口改为 `${BACKEND_BIND_HOST:-0.0.0.0}:${BACKEND_PORT:-8000}:8000`；service 分支无条件先 `docker compose stop frontend`，探针 backend 以 `BACKEND_BIND_HOST=127.0.0.1` 启动（探针走 Compose 内网，宿主/LAN 的 8000 在验收前不可达），验收通过后才以默认绑定重建 backend 并启动 frontend，失败立即 `stop backend frontend`。静态钉四段顺序（stop frontend < 回环 up backend < `--base-url` 探针 < 默认 up backend < up frontend）；动态车道同时记录 `BACKEND_BIND_HOST` 的探针期 `127.0.0.1` 与切流后 `<unset>`，并新增「单独 service 阶段且前端已在运行」场景。另新增 `scripts/verify_probe_zero_change.sh`（AC-R11-08）：自建 network/容器/数据库 → lifespan 迁移到 030 并播种管理员 → 清除强制改密 → `pg_dump`+全表行数快照 → 真实执行只读探针 → 重新快照比对；本机实跑 `DRILL_RESULT=PASS`（探针退出 0、`passed=true`，数据库归一化后逐字节相同）。

### Q48: PowerShell runner 缺少动态失败分支证据（P2，新增，2026-09-16）（已关闭）

**现象**：动态 fake docker/python/backup 测试只执行 bash runner；PowerShell 只有字符串静态断言，而且没有复用 Python manifest 校验器。

**诊断**：Windows 是当前主要施工环境，静态包含某个字符串不能证明实际参数解析、退出码传播、已有服务状态和 build 后替换路径正确。

**建议方案**：收敛共享校验器，为 `release.ps1` 增加可注入命令 shim，动态覆盖 manifest/backup/database/service/build identity 失败及已有 frontend 场景。

**处置（R11-S2，2026-09-16，代码侧关闭）**：manifest 判定已收敛为 `verify_release_manifest.py` 单点（Windows/Linux/drill 共用）。新增 `PowerShellRunnerDynamicTests`：临时项目携带真实 `release.ps1`，PATH 前置假 `docker.cmd`（转发到 `docker_shim.py`）、假 `python.cmd`、假 `backup.ps1`，真实执行脚本并记录每次 docker 调用，覆盖 happy、service-only（前端已运行）、manifest 失效、backup 失败、database 失败、service 失败、backend/frontend image ID 错配、baked commit 陈旧；`Get-PythonInterpreter` 的 Store 空壳探测也在该路径上被真实走到（只提供 `python.cmd`，`py`/`python` 缺失时逐级回退）。

**2026-09-21 跨平台补强（AUD11-04 延伸，bash 车道，仅测试改动）**：在 WSL/Linux 上执行时发现 `BashRunnerDynamicTests` 的四个动态用例必然失败（happy path、database 失败、service 失败、service-only 且前端已在运行），报错统一为 `AssertionError: 1 != 0 : []`。
- **根因在测试夹具而非 runner**：`_write_sh()` 只做 `write_text`，没给假 `docker`/`python3` shim 加可执行位；POSIX 下 bash 会跳过不可执行的 PATH 条目并**静默回退到系统真实 docker**，真实镜像 ID 与夹具 manifest 不符后 `release.sh` 按设计 `FAIL-STOP`，docker 调用日志因此为空。另一处 `env["PATH"].split(";")` 用了 Windows 分隔符（Linux 下整条 PATH 退化为单个条目）。
- **修复**：`_write_sh()` 追加 `chmod 0o755`；两处 PATH 切分改为 `os.pathsep`。`release.sh`、`release.ps1`、`verify_release_manifest.py` 等生产逻辑**零改动**。
- **对照实验（判据）**：手工 `chmod 755` 后重跑同一流程得到 `RC=0`、记录 **16 次 docker 调用**，完整走完 stop → backup → 无 build → database → service probe → 开 LAN 入口，证明缺陷在夹具。
- **修复后 WSL 门禁**：pytest **227 passed / 23 skipped / 93 subtests**；unittest **246 项 OK（21 skipped）**；`ruff` 与 `compileall` 全绿；前端 `vue-tsc -b --noEmit` 退出 0、Vitest **89 项通过**。与 Windows 基线（235 passed / 15 skipped / 95 subtests）的差值全部来自 8 个 PowerShell 车道的按设计跳过（`PowerShell is not available on this host`）。
- **判定影响**：不改变发布判定。R11-S3 外部验收（线上 014 备份副本、Chromium/Edge/Chrome、混合容量、灰度/回滚与具名签字）仍是唯一剩余阻断。

**2026-09-21 POSIX 出包车道补齐（R11-S3 §2 工程缺口 1 关闭）**：上一条把 bash 车道修绿了，但**发布链本身仍是 Windows-only**——`export-images.ps1`（生成最终不可变包）与 `verify_release_package.ps1`（包级演练）只有 PowerShell 实现，而 Windows 侧 `C:\Users\aster\projects\ExamPracticeSystem` 只是一份落后多个提交的旧快照，不可用于出包。即"代码侧全绿"与"能产出可交付的不可变包"之间仍缺一环。
- **施工**：新增 `scripts/export-images.sh` 与 `scripts/verify_release_package.sh`，与 `.ps1` 逐条对齐（脏树默认拒绝、`--no-archive` 记 `production_blockers` 且非生产候选、构建后重读两个镜像的 baked commit 并与 HEAD 比对、frontend tar 用 manifest 记录的 tag），并共用 `scripts/verify_release_manifest.py`——**没有第二套 Schema**，Linux 车道不得比 Windows 宽松。
- **额外收紧**：bash 导出器在写出**生产候选** manifest 后立即用共享校验器自检自身输出，不通过即 `FAIL-STOP`；演练脚本在 `docker rmi` 前先检测是否有运行中容器占用镜像，占用时明确要求先 `docker compose down`（不带 `-v`），避免把 tag 冲突误判为包缺陷。
- **踩坑记录（非 Linux 独有，但只在 Git Bash 上暴露）**：把项目内的 POSIX 绝对路径传给原生 Python 会被 MSYS 改写成 Windows 形式，校验器收到 `\tmp\...` 报 `manifest not found`。两条新脚本统一改传**项目内相对路径**；Linux 上行为不变。
- **门禁证据**：新增静态 pin（四条车道都必须委托同一校验器）与动态车道 `BashExportLaneDynamicTests`（假 git/docker/python3 真实执行导出脚本，覆盖干净树成功、脏树提前拒绝且不留半成品、dirty+no-archive 记两个 blocker 并被子校验器拒绝、陈旧 frontend 在 `docker save` 前被拒、`--no-build` 不构建但双镜像都验）。WSL 基线更新为 pytest **238 passed / 23 skipped / 97 subtests**、unittest **257 项 OK（21 skipped）**，`ruff check app tests ../scripts` 与 `compileall app` 全绿。
- **判定影响**：不改变发布判定，但把 S3-0 从"只能在 Windows 做"变成"WSL/Windows 等价可做"，主开发环境与发布链重新合并。R11-S3 其余五项外部验收仍是唯一剩余阻断。

### Q49: release.sh 把裸相对报告目录交给 Compose，service/database 阶段无法启动（P0，新增，2026-09-22）（已关闭）

**现象**：WSL/Linux 上 `bash scripts/release.sh --phase service` 必然失败——release-check 服务直接报
`service "release-check" refers to undefined volume release-reports: invalid compose project`，容器根本不被创建；
`--phase database` 同样不可用，S3-1 与 S3-4 同时被堵死。

**诊断**：`release.sh` 的 `REPORT_DIR` 默认值是**裸相对名** `release-reports`，被导出为 `RELEASE_REPORTS_DIR` 后交给
`docker-compose.yml` 的 `${RELEASE_REPORTS_DIR:-./release-reports}:/reports`。Compose 只把以 `.` 或 `/` 开头的挂载源
当作 bind mount，其余一律按**具名卷**解析，而顶层 `volumes:` 里并没有 `release-reports` ⇒ 在配置解析期就失败。
`release.ps1` 用 `Join-Path $ProjectRoot` 生成绝对路径，因此只有 POSIX 车道踩到，属**双实现漂移**（非误用）。
当时 238 项测试全绿也抓不到：bash 动态车道用假 docker shim，从不解析真实 compose 配置。

**建议方案**：`release.sh` 在解析参数后把 `REPORT_DIR` 归一化为绝对路径（`--report-dir` 传相对路径同样归一化），
与 `.ps1` 的 `Join-Path` 对齐；补一条动态 pin，断言 runner 导出的 `RELEASE_REPORTS_DIR` 以 `/` 开头且不等于裸名。

**处置（2026-09-22，代码侧关闭）**：`release.sh` 在 `STAMP` 处插入 `case "$REPORT_DIR" in /*) ;; *) REPORT_DIR="$PROJECT_ROOT/$REPORT_DIR" ;; esac`
（不改默认目录名，只改解析方式，既有报告路径不变）；`test_release_runner.py` 的假 docker shim 增加 `ENV:RELEASE_REPORTS_DIR=` 记账行，
新增 `test_runner_hands_compose_an_absolute_reports_dir` 钉住。实跑证据：`bash scripts/release.sh --phase service` 在修复后
release-check 容器可被正常创建（不再需要 `--report-dir` 临时绕过）。详见 `R11S3AcceptancePlan.md` §8.5；**重出包后的实跑验证**见同文档 §9（`attempts: 3`）。

### Q50: service 探针与 backend 就绪竞争，发布门禁随环境冷热漂移（P1，新增，2026-09-22）（已关闭）

**现象**：`release.sh` 在 `BACKEND_BIND_HOST=127.0.0.1 docker compose up -d --no-build backend` 之后**立即**执行探针，
`api_reachable` 拿到 `Connection refused` 即 FAIL-STOP，整个 service 阶段被误判为失败并自动下线应用。

**诊断**：`docker compose up -d` 只保证容器**被创建**，不保证应用已绑定端口；`depends_on` 只覆盖 db（`condition: service_healthy`）。
backend 冷启动先跑一轮 `uv run` 依赖解析（日志含 `Downloading ruff (9.9MiB)`），实测 uvicorn 约 **13 秒**才绑定；
同机依赖已暖时**仅 2 秒**就绪。同一份不可变包在同一台机器上会因冷热而通过或失败 —— 这是**不稳定的门禁**，
不是环境问题。（探针本体没问题：回环 backend 就绪后从同一 compose 网络内访问 `http://backend:8000/api/v1/questions` 稳定 401，
正是期望值；DNS 解析为 `172.19.0.3`。）

**建议方案**：把就绪等待放进**探针**而不是 compose（等待责任不该落在配置里，且对 `--no-build` 的既有镜像同样有效），
两条车道、两个平台行为必须一致；等待必须**有界**且只对**传输层**失败重试，一旦拿到任何 HTTP 响应就立即按原判据判定。

**处置（2026-09-22，代码侧关闭）**：`scripts/release_check.py` 新增 `READY_WAIT_SECONDS = 60` /
`READY_POLL_INTERVAL_SECONDS = 1`；`_step_api_reachable()` 增加 `wait_seconds` / `sleep` / `clock` 注入点，
只在传输层失败时重试，报告新增 `attempts` 与 `wait_seconds`；新增 CLI `--wait-ready-seconds`（默认 60，`0` 关闭，负数 `parser.error` 拒绝）。
**判据零放宽**：可达的 API 仍必须回 401（`5xx`/`404` 不重试），等待期间**不打开任何入口**（等待发生在 5b 之后、5d 之前）。
因为探针脚本由 bash 与 PowerShell 两条车道共用，本修复**一次生效于两边**。`test_release_check_gates.py::ReadyWaitTests` 5 项钉住
（慢启动成功、有界放弃并报尝试次数、`0` 预算退回单次行为、应答但状态码错不重试、默认预算有界）。
⚠️ 该脚本被 `backend/Dockerfile` 烧进 backend 镜像，**必须重新出包**才会在 release-check 容器内生效。详见 `R11S3AcceptancePlan.md` §8.5；**重出包后的实跑验证**见同文档 §9（`attempts: 3`）。

### Q124: `OPTIONS_EMPTY` 对所有选择题恒定误报（P2，新增，2026-10-12）（已关闭）

**现象**：AI 接入实测中两条独立链路（无原文题库 / 有原文题库）都报告同一件事——所有 `single` / `multiple`
题目都被确定性规则报「选择题缺少选项」，而题目选项齐全；设计上的「干净对照题」同样中招。该误报还会以
`AFTER_PREEXISTING_ISSUE` 的形式**传染进候选校验的 warnings**，让 Agent 误以为是自己候选引入的新问题。

**诊断**：`backend/app/services/ai_audit.py::rule_issues()` 用
`options = question.options if isinstance(question.options, dict) else None` 取选项，而 `questions.options`
是 SQLAlchemy `JSON` 列、**实际存储与读回都是 `list`**（如 `["北京","上海","广州","深圳"]`）——判定恒假，
`options` 恒为 `None`，于是恒报 `OPTIONS_EMPTY`。隔离库 8 题实测复现：q1/q2/q3/q5/q6/q7 全部报该码，
判断题（不在 `_OPTIONS_TYPES`）不受影响。同批还发现规则**覆盖缺口**：`100 ℃`（数值与单位间空格）
`rule_issues()` 完全漏报，由 Agent 自检才发现。

**建议方案**：规则层接受 `list` 形态（按 index→字母映射）或在读取处统一规范化；补 `list`/`dict` 双形态
正反用例与「数值+单位空格」用例。在误报关闭前，`suspected_count` 与候选 warnings 的语义**不可作为验收依据**。

**整改记录（2026-10-21）**：按建议方案第一条落地——`ai_audit.py` 新增 `_options_view()`（dict 形态键值
原样；list 形态按下标映射为字母键 0→A、1→B…，26 之后 AA/AB…）与 `_list_answer_option_keys()`（list 形态
答案按现网写入口径解析：字母键串 → JSON 数组选项文本 → 逗号/顿号分隔文本，选项文本忽略首尾空白与大小写），
`rule_issues()` 两种形态跑同一套检查；空键检查只对 dict 形态生效（list 的键是生成的字母，不可能为空），
`TYPE_STRUCTURE_MISMATCH` 维持**仅 dict 形态**报告（整改前 list 根本读不出来，本整改不扩大报告面；
非选择题挂 list 选项是否算问题属 `question_integrity` 职责）。新增 4 项规则用例：齐全 list 选择题零报告
（文本/字母/JSON 数组答案各一）、空选项按 `options.B` 字母键定位报 `OPTION_EMPTY`、空白选项按 `options.A`
报既有 `WHITESPACE_EDGE`、list 形态「选项内容重复」不漏报；「100 ℃」场景经评估**有意不收编**为规则——
中文语境内数字与单位/汉字间的单空格是常见合法排版，机械化规则区分不了「100 ℃」与「第 1 题」「3 个学生」，
新增 SPACE 类规则会重新扩大误报面（正是本条教训），补钉住现状的用例并在 `AiFoundationProgress.md` §3.75
记录决策，未来收紧须显式改用例与文档。完整判定待审计方复核。

### Q125: 引用相关性未被校验，「张冠李戴」可为任意事实修改背书（P1，新增，2026-10-12）（已关闭）

**现象**：隔离库实测（题库 2，有原文）。把**地理**段落摘录「中华人民共和国的首都是北京。」作为**生物**题
「判断：海龟是哺乳动物」答案修改（正确→错误）的引用提交，服务端返回 `staged`（proposal 10）；反向
（用生物摘录支持地理题答案修改）同样 `staged`（proposal 9）。数据库里可直接看到 `ai_proposal_citations.chunk_id`
与题目所属领域不匹配。

**诊断**：服务端只校验两件事——摘录**逐字**属于该 chunk（缺失/编造分别返回 `CITATION_EXCERPT_EMPTY` /
`CITATION_EXCERPT_MISMATCH`）、chunk 属于本次运行资料快照（`CITATION_OUT_OF_SNAPSHOT`）；**不校验引用与
题目/被改字段的相关性**。因此任何 Agent（含被提示注入影响的）都能用一段真实但语义不相干的原文给任意
事实性改动提供「证据」并进入人工审核队列；审核者若只确认「摘录在原文里存在」就会被误导。与需求 §18
风险 5/6 的防线预期存在落差。

**建议方案**：在证据规则层加最低相关性判据（例如被改字段/题目的关键实体须出现在引用片段或其相邻 chunk），
或在审核页对被改字段与引用做「域不匹配」提示；至少把「引用只证明原文存在、不证明支持结论」写进工具描述
与审核提示。需补负向用例：**excerpt 逐字正确但语义不相干**必须被拦或至少被标记。

**整改记录（2026-10-21）**：按建议方案第一、三条落地最低相关性判据。新增共享判定
`ai_audit.citation_relevance_issue()`（提交侧 `_validate_item` 与审批侧 `_ensure_citations_current` 共用，
与 `_excerpt_issue` 同一共享模式）：主题文本取「应用 after 之后」的题目全文（题干+答案+解析+选项文本+标签，
`evidence_subject_text()`；审批侧按最终载荷构造，`accept_edited` 用 edited_after，两层同源），证据文本取
**摘录 ∪ chunk 正文**的并集（保守设计：摘录只是正文的截取窗口，窗口用词可能与题干不同，证据归属是整个
chunk）。判据机械且保守：NFKC+casefold 后，CJK 连续段取字符 bigram、ASCII 字母数字段整段（长度 ≥2）作为
内容片段；**两侧片段完全零重叠**（既无共享 bigram、也无共享字母数字段）才判为无关，返回新错误码
`CITATION_IRRELEVANT`；任一侧片段少于 3 个（`_RELEVANCE_MIN_FRAGMENTS=3`）不判定。比例带阈值（如重叠率
<x%）被否决：重叠率对短文本方差极大，误伤面不可控——本判据只拦「明显无关」（跨域张冠李戴），不试图判定
语义支撑关系，逐字正确且同域弱相关的引用仍放行、由人工审核把关。检查点在改题/写引用之前 ⇒ 零部分写入
（候选保持 pending、题目与正式引用未动）。工具描述同步写入「引用只证明原文存在，不证明支持结论」。用例：
地理摘录×生物题提交拒绝零写入、反向在审批侧（旧候选直接落库形状）拒绝保持 pending 零写入、摘录与题干
零重叠但 chunk 正文同域时放行（并集正例）、主题无片段时跳过判定；既有引用用例夹具同步改为同域原文
（原夹具本身是张冠李戴形状，见 §3.75 夹具说明）。完整判定待审计方复核。

**复验补充（2026-10-21，脚本一致性门控与英文虚词过滤）**：主题文本与全部证据文本分属不同书写系统时
（一方含 CJK、另一方完全不含，按 NFKC 后扫描判定）**跳过判定**——跨脚本词面片段不可比（中文题干/指令
引用英文原文是英语阅读、翻译类题型的常见形态），与「宁漏过、不误杀」的取向一致；同脚本场景（中文×中文、
英文×英文）**照常判定**，拦截能力不变。同脚本英文另加 `_RELEVANCE_EN_STOPWORDS` 虚词表（the/is/of/and/
to/in 等 33 个功能词，ASCII 片段命中即不计入内容片段）——虚词只连接句子结构、不承载内容证据，否则两侧
共享一个 `the` 就会把无关引用误判为相关；中文侧不加停用词，双字 bigram 粒度已天然稀释高频虚词组合。
对应测试 3 项（中文题×英文块放行、英文题×英文无关块拦截且零写入、英文题×英文同域块照常放行），
Q125 用例合计 7 项。

### Q126: 候选与提交契约不自描述，Agent 只能靠试错拼出（P2，新增，2026-10-12）（已关闭）

**现象**：两个独立 Agent 一致反馈——`submit_audit_proposals.items` 在 `inputSchema` 里只有
`{"type":"array","maxItems":50}`，条目结构与**条目级 `idempotency_key`** 均未声明（首次提交即
`INVALID_INPUT`）；`candidate` 只声明 `type:object`，实际需要 `base_question_hash` + `after`，而
`base_question_hash` **不在 schema 却必填**、且必须嵌在 `candidate` **内部**（放顶层报同一个
`BASE_HASH_REQUIRED`）；citation 字段名 `excerpt` 无从得知（按常见约定试 `quote` 被**静默忽略**）；
**读写形态不对称**：`after.options` 必须是 `dict`，而 `get_audit_page` 返回的 `options` 是 `list`。
另有文案与行为不一致：`CITATION_REQUIRED_FOR_EVIDENCE` 称「纯排版修正可无引用」，但无原文题库中
`explanation` 的**纯空白**修正仍被拒（与 `revise_explanation=false` 一致）；错误形态也不统一
（批次级顶层 `error` 对象 vs 条目级 `results[].status="rejected"`）。

**诊断**：`backend/app/api/mcp.py` 的工具 schema 只描述到容器层，未描述元素契约；服务端校验
（`CITATION_REQUIRED_FOR_EVIDENCE`、`BASE_HASH_REQUIRED`、`PAYLOAD_REQUIRED`）能拦住错误，但不提供正向契约，
Agent 只能靠错误码反推（实测其中一个 Agent 用 6 次探测调用才拼出契约）。

**建议方案**：把 `items` / `candidate` / `citations` 的元素 schema 写进 `inputSchema`（含条目级幂等键与
`base_question_hash` 的位置），统一 `options` 的读写形态；修正 `CITATION_REQUIRED_FOR_EVIDENCE` 文案
（写明无原文题库的 `explanation` 一律不可改）；统一错误形态；补一项 JSON Schema 自描述性断言。

**整改记录（2026-10-21）**：按建议方案全部落地（错误形态「统一」除外，见下）。
①`submit_audit_proposals` 的 `inputSchema` 写入元素级契约：items 元素必填
`question_id/kind/idempotency_key`（kind 全枚举）；citations 元素必填 `chunk_id`、`excerpt` 标注必填并
列出四个错误码（`CITATION_EXCERPT_EMPTY`/`CITATION_EXCERPT_MISMATCH`/`CITATION_OUT_OF_SNAPSHOT`/
`CITATION_IRRELEVANT`）；candidate 必填 `base_question_hash+after` 并写明「必须嵌在 candidate 内部，
放顶层无效」；after 白名单五字段 + `additionalProperties:false`，工具描述写明批次级顶层 error 对象与
条目级 `results[].status="rejected"` 的分工（行为未变，只补文档）。②`options` 写入侧同时接受 dict 与
list：list 按下标 0→A、1→B… 映射为字母键参与校验，**落库保持提交形态**（不悄悄转 dict），读取侧
（get_audit_page）恒返回题库存储形态（现网 list）——即「读写形态不对称」按现网口径收口为
「写入宽、读取窄」，schema 与 after 描述均写明该口径。③`CITATION_REQUIRED_FOR_EVIDENCE` 两处文案
（提交 `_validate_item` 与审批 `decide_proposal`）补写「无原文题库的 explanation 一律不可修改，纯空白
修正同样被拒」。④错误形态**不统一**为有意保留：批次级整体失败（如 `INVALID_INPUT`）整批不落库，必须
用顶层 error 对象表达；条目级失败不影响其余条目，天然属于 `results[]`——两种形态对应两种失败粒度，
schema 文案写清分工而非强行合并。⑤新增 6 项 schema 自描述断言（`tests/ai/test_mcp_endpoint.py`
`SubmitSchemaSelfDescriptionTests`：关键契约名可寻、条目必填、candidate 内嵌哈希、options 双形态与
读写口径、citations 错误码清单、工具描述批次/条目分工），另补 list 形态 options 写入→暂存→接受落库
保持 list 的端到端用例（`tests/ai/test_ai_review.py` `OptionsWriteShapeTests`）。完整判定待审计方复核。

### 2026-09-15 第四轮复审施工基线

- 新增 `Review4ConstructionPlan.md`，以 S0～S6、AC-REV4-1～28 取代第三轮文档中的当前发布判断。
- 当前发布结论为不可发布；facts 双写开启、读取关闭继续作为止血配置。
- 本轮基础门禁通过：compileall、Ruff、unittest 64项（61通过/3跳过）、pytest 61 passed/3 skipped、pip-audit、前后端生产构建和 Vitest 3项。
- 发布阻断：bank 553 分题库三榜不一致、CI全局/空数据盲区、无界统计集合、并发/迁移证据缺口、核心Playwright场景缺失，以及数据/容量/签字未完成。

### 2026-09-15 第四轮 S3～S5 施工结果

- **S3 已闭环**：新增 `backend/app/services/display_names.py` 统一展示名称解析（两条读路径共用），排行/分析/管理员看板/个人看板改为有界投影；`test_display_names.py` 15 项 + `test_statistics_display_names.py` 9 项通过；隔离库逐题库对账 `match=true`、`total_differences=0`、`scopes_checked=4`、`failed_scopes=[]`。Q23、Q25 关闭，AC-REV4-13～16 通过。
- **S4 已闭环**：新增 `backend/app/services/postgres_locks.py` 命名空间 advisory lock 与 `test_advisory_lock_namespace.py` 静态守卫；`test_postgres_concurrency.py` 增加手动/worker 单次结算、锁三元组断言与 20 路同题幂等；新增 `test_postgres_migration_lanes.py` 覆盖 023→head 正常/重复车道。隔离库 `test_postgres_*` `Ran 8 tests, OK`。Q20、Q21 关闭，AC-REV4-19～21 通过；AC-REV4-17/18 保留两项已知限缩（见 Q18）。
- **S5 Vitest 已闭环**：`frontend/src/utils/examDraft.ts` + `ExamDetail.vue` 委托改造，Vitest 3 文件 53 项通过、`vue-tsc`/`vite build` 退出 0。Q27 的 Vitest 部分关闭，AC-REV4-22 通过。
- **当前剩余阻断（第七轮决策覆盖历史范围）**：Chromium 真实业务回归、本地/容器 `release-check`、S6 数据/容量/灰度/签字（AC-REV4-26～28）。Firefox/WebKit 和完整 GitHub CI 后移，不阻断当前上线。本批未新增数据库迁移，head 仍为 030；所有回填与迁移破坏性验证只在一次性隔离库执行，业务库零写入。
- **2026-09-16 第七轮施工追加**：`release-check` 编排入口已施工（`scripts/release_check.py`）；014 正常/重复车道自动化；统计三条路径有界化与 1×/10× 证据；多选状态闭环。剩余阻断收敛为：Chromium 真实业务回归、生产备份副本演练与 S6 数据/容量/灰度/签字（AC-REV4-26～28）。

最后更新：2026-10-21
