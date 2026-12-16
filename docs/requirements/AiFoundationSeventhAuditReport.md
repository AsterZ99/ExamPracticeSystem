# AI 基础建设第七轮审计报告：P4 审计运行与候选暂存

- 日期：2026-09-24
- 审计基线：`feature/ai-foundation@0cf9c1c`，对比上轮审视基线 `d75b9e3`
- 范围：Q72～Q74 整改、MCP 真实 HTTP/自由接入证据、迁移 `037`、P4 的运行/检索/候选服务及测试
- 方法：代码与需求静态复核、施工归档日志核对；**未独立运行测试、迁移、演练，也未连接数据库**
- 问题台账：[FutureImprovements.md](FutureImprovements.md) Q75～Q81

## 1. 总体判定

本轮有实质进展。Q72 的 Python 入口在建 engine 之前校验隔离库，拨过期已限定单条 job；Q73 的非持锁真 worker 冻结与独立会话模拟持锁窗口分开演练，归档记录 14 项 PASS、持锁拨过期被 PostgreSQL 行锁阻塞 2.0 秒；Q74 的失败路径先汇总再清理，并在异常时保留现场。**Q72～Q74 的指定问题维持代码侧关闭**。持锁分支使用 driver 模拟 `assert_leased(lock=True)` 期间的连接，不是把真实 worker 随机冻结在该指令上；报告按这个证据边界表述。

MCP 的预设客户端与自由接入两轮取证分别证明了真实 uvicorn、Bearer、JSON-RPC、只读工具发现和范围内读取的运行路径；embedding 仍是桩服务，尚不证明真实模型质量或生产 HTTPS。P4 新增四张暂存表、10 个工具、run 所属权检查、无原文的两层同源限制，方向符合计划，施工归档的门禁数字和迁移结果可核对。

**P4 暂不具备 AC-AI-21～27 的完整判定**。P4 的下列 5 个问题中，Q75 会使 PostgreSQL 上的运行状态/收尾统计失败；Q76～Q79 分别影响快照检索、准确进度、并发幂等和候选有效性。P5 审核开发应在这些边界收口后衔接。生产三个 AI 开关继续为 `false`，AI 分支继续遵守 R11-S3 发布线冻结。

## 2. 发现的问题（按优先级）

### Q75（P1）：PostgreSQL 不能按 `json` 风险标记分组

[迁移 `037`](../../backend/alembic/versions/037_ai_audit_runs_and_proposals.py#L159) 将 `ai_proposal_items.risk_flags` 建为 `sa.JSON()`，PostgreSQL 类型是 `json`；[运行统计](../../backend/app/services/ai_audit.py#L508) 却 `GROUP BY kind, risk_flags`。PostgreSQL 的 `json` 没有分组所需的相等比较运算符，该查询在真库执行会报错；`get_audit_status` 和 `finish_bank_audit` 都调用它。新增的 `test_ai_mcp_audit.py` 是 SQLite 车道；本次 `test_ai_mcp_live.py` 只补了 run 创建与 search/read，没有在 PostgreSQL 上执行 P4 候选提交后的状态/收尾。故“注入隔离库 pytest 全绿”不能证明此 SQL 在 PostgreSQL 可用。**静态高置信度，未由本轮独立实测复现。**

**整改判据**：避免按 `json` 列分组，改为按可比较的 kind 聚合并用 PostgreSQL JSON 运算或有界服务层计数；以隔离 PostgreSQL 对 0、1、多种风险标记候选分别实跑 status/finish，并核对计数。

### Q76（P1）：run 快照在检索排序后才过滤，且与读取工具对停用资料的语义相反

[search 工具](../../backend/app/services/ai_mcp_tools.py#L221) 没有把 `snapshot_version_ids` 传给已有的 [检索服务](../../backend/app/services/ai_search.py#L631)，只在 top_k 结果形成后按快照 ID 过滤。若运行启动后新增资料排在前 k 条，旧运行会返回不足 k 条甚至空结果，虽然旧快照资料本身仍有命中；响应中的 `scope_version_ids` 也可能仍包含新资料。另一个边界是检索服务会重新求当前绑定范围，旧版本被停用后 search 返回 unavailable，而 [read 工具](../../backend/app/services/ai_mcp_tools.py#L257) 仍允许按旧 run 快照读取该版本。需求与模型文档写的是“停用资料只影响新运行”，目前两工具不一致。

**整改判据**：先确定停用后的访问策略；按当前已批准的 run 快照语义，应在候选检索及排序**之前**限定快照，并让 search/read 对解绑、停用、后来新增资料的处理一致。补 `top_k=1` 且新版本高分、旧版本仍有命中的用例，以及旧版本停用后的双工具用例。

### Q77（P1）：游标可由调用者直接推进，统计把题目 ID 当题目数量

[get_audit_page](../../backend/app/services/ai_audit.py#L451) 接受 0～`max_question_id` 的任意客户端 cursor，并以返回行最后一个 ID 覆盖存储游标；[finish_run](../../backend/app/services/ai_audit.py#L563) 只检查调用者提交的 cursor 是否到上界，未比对服务端实际分页记录。因此一个尚未读页的运行可直接 `finish_bank_audit(cursor=max_question_id)` 并标为完整，重复从 0 读页还可倒退服务端游标。[_live_counts](../../backend/app/services/ai_audit.py#L527) 又将游标 ID 当 `checked_count`、将最大 ID 当无原文跳过解析数；题目 ID 有空洞或题库只是全局序列中的一部分时，统计会明显偏大。`bool(partial)` 还会把字符串 `"false"` 当作 true，服务端未按工具 schema 严格校验。

**整改判据**：服务端维护单调游标与真实已分页数量，finish 只接受与服务端状态一致的游标；无原文跳过数基于题库快照题目数，而非最大 ID。补“未读页直接 finish”、重复读旧页、稀疏题目 ID、非法 partial 类型用例。AC-AI-25/36 的准确汇总与续跑判定此前暂缓。

### Q78（P1）：并发幂等冲突发生在异常保护之外，重放丢失逐项结果

[submit_proposals](../../backend/app/services/ai_audit.py#L827) 在进入 `try: db.commit()` 前就执行批次和每条 proposal 的 `db.flush()`。同一 `(run_id, batch_key)` 或 `(run_id, item_key)` 并发双发时，唯一约束通常在 flush 阶段触发，当前“回滚后回读重放”的分支到不了；MCP 只能以 `INTERNAL_ERROR` 兜底。即使是顺序重放，[_batch_result](../../backend/app/services/ai_audit.py#L934) 只从已暂存的 item 还原 `staged` 行，首调中的 `rejected` 与 `duplicate` 逐项结果没有持久化，不能做到函数文档所说的“原批次结果原样返回”。现有用例只覆盖单条成功的顺序重放，缺同批含拒绝项及真库双连接并发。

**整改判据**：把唯一约束可能触发的 flush 纳入明确的事务/冲突处理，批次与条目冲突分别处理；保存可重复返回的逐项结果。隔离 PostgreSQL 用双连接屏障模拟同键并发，并检验“成功＋拒绝＋重复”混合批次的原样重放。AC-AI-28 的并发与响应契约暂缓。

### Q79（P2）：候选 `after` 与“修改前快照”缺乏服务端校验

[_validate_item](../../backend/app/services/ai_audit.py#L689) 对修改类候选只要求当前 base hash 匹配且 `candidate.after` 是非空对象；确定性规则却运行在**原题** `rule_issues(question)` 上。提交 `after={"content":""}`、无效答案或未经允许的字段，仍可能得到 `can_submit=true`、`can_batch_accept=true` 并成为 pending。[_parse_item](../../backend/app/services/ai_audit.py#L640) 接受 Agent 自带的 `candidate.before`；[落库](../../backend/app/services/ai_audit.py#L868) 直接存储该值，可以为空或与真实原题不符，不满足 §5.8“修改前完整快照”的可审核性。引用的 ID 归属校验已做，不能替代候选内容和 before 快照的校验。

**整改判据**：定义可修改字段白名单及各题型候选结构，把 after 应用到原题副本后跑确定性校验，并明确错误与人工复核警告边界；before 快照由服务端从当前题目构造，拒绝或忽略客户端伪造值。补空题干、答案不在选项、未知字段、伪造 before 的 validate/submit 双层用例。P5 不能直接信任现有 `can_batch_accept`。

## 3. AC 与阶段结论

| 范围 | 本轮判定 |
|---|---|
| AC-AI-03 / 08 | Q72～Q74 指定整改有代码和归档证据，维持关闭；14 项演练 PASS。 |
| AC-AI-15～19 | P3 既有测试加真实 HTTP/自由接入路径证据保留；仍只代表桩模型、回环环境。 |
| AC-AI-21～24 | 能力矩阵、无原文候选种类限制等指定用例已落地；不据此推定整个 P4 完成。 |
| AC-AI-25 / 26 | 状态计数与快照检索受 Q75～Q77 影响，完整判定暂缓。 |
| AC-AI-27 / 28 | 风险标记机制有测试，但候选有效性和幂等边界受 Q78/Q79 影响；28 虽列在 P5，P4 已实现的部分仍需整改。 |
| AC-AI-20 / 29～37 | 提示注入、管理员审批、真实 Agent 全流程仍未完成，不提前判通过。 |
| AC-AI-01 后半、09、14、R11-S3 | 真实 014 副本、llama.cpp、容量与主线发布签收仍是独立前置。 |

## 4. 推进顺序与文档同步

1. **先修 Q75、Q76**：让隔离 PostgreSQL 的 status/finish 可用，检索在排名前套 run 快照，并决定停用后的统一访问语义。
2. **再修 Q77～Q79**：服务端可信游标和题目数、真库并发幂等及原样重放、候选结构与 before 快照；逐项补负向用例。
3. **复验 P4**：在隔离 PostgreSQL 上完成“start → 分页 → search/read → validate → 混合批次 submit → status → finish → 重放”的真实 HTTP 闭环，再按 AC-AI-21～28 逐条判定。现有 `test_ai_mcp_audit.py` 是 SQLite 用例，`test_ai_mcp_live.py` 没有覆盖完整 P4 写链；其模块说明提到的 `test_ai_mcp_audit_live.py` 在仓库中不存在。
4. **同步工程文档（Q80）**：P4 把 MCP 从四个只读工具改为含暂存提交的十个工具、`search/read` 参数从 `bank_id` 改为 `run_id`，迁移 head 到 `037`；[docs/DEVELOPMENT.md](../DEVELOPMENT.md#L104) 仍记 P3 只读协议、P4 未来式和旧 head。按 AGENTS.md 的 API/架构文档同步要求，在整改提交中更新该文档。
5. **收紧 MCP 演练数据范围（Q81）**：[MCP 实测脚本](../../scripts/mcp_agent_live_test.py#L266) 虽在连接前校验隔离库，却全表删除 `mcp_audit_events` 与 `mcp_access_tokens`，并覆盖固定 ID 题库的绑定；共享测试库的其它运行会丢令牌/审计。改为脚本自有数据定向清理或强制专用空库，并补外部行不变的用例。
6. **保持发布边界**：R11-S3 在 `main` 独立完成 S3-1/2/3/5，AI 分支不提前合并；真实模型、容量、HTTPS、pgvector 底座接线和 P5/P6 仍按计划推进。

## 5. 交付记录与检查

- 改动文件：本报告、`FutureImprovements.md`（Q75～Q81）、`AiFoundationProgress.md`（§3.30、AC 映射和下一步）、`AiMcpIntegration.md`（当前进度与变更记录）。未修改业务实现。
- 已检查：审阅 `d75b9e3..0cf9c1c` 的改动、迁移与 P4 控制流；核对 14 项全链路演练日志、MCP 预设客户端 15 项报告及自由接入 10 行 trace、P4 pytest/迁移归档；`git diff --check` 通过，四份本轮文档本地链接无缺失。
- 验收映射见 §3；风险与整改顺序见 §2/§4。施工方归档的绿色门禁不等于本轮独立复跑。未运行自动化测试、迁移或演练，也未连接数据库。
