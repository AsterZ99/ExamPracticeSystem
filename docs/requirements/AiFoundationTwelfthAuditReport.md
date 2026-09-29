# AI 基础建设第十二轮审计报告：过期条件更新与并发证据复核

- 日期：2026-09-29
- 审计基线：`feature/ai-foundation@c470269`，对比第十一轮基线 `5135c79`
- 范围：Q96～Q97 整改、P4 运行状态与快照用例、施工归档
- 方法：代码、测试源码、需求与归档日志静态复核；**未独立运行测试、迁移、演练或连接数据库**
- 施工证据：`~/acceptance-archive/exam-system/2026-09-28-ai-eleventh-fix/`
- 问题台账：[FutureImprovements.md](FutureImprovements.md) Q96～Q97

## 1. 总体判定

**Q96 的指定缺陷已在代码侧收口。** [`_refresh_run`](../../backend/app/services/ai_audit.py#L321) 对过期写入增加 `status='running'` 和原 `last_activity_at` 两个条件，随后提交并刷新 run。并发完成或活动更新先提交时，旧请求的条件更新不再匹配；归档的真库用例覆盖旧快照遇到 completed、活动时间更新及正常过期三种结果。

**Q97 部分补证。** 取页与收尾、候选提交与收尾的两种获锁顺序，已由事件协调并观测数据库锁等待；工作线程异常也被收集。启动快照的移库用例仍未证明题库变更穿插在任一次 `start_run` 的成员插入前后，故不能称其为确定性并发取证。这里是测试证据的边界，**未发现 Q95 新实现的高置信度代码缺陷**。

施工归档的最终结果为默认 pytest **666 passed / 109 skipped**、隔离 PostgreSQL pytest **752 passed / 23 skipped**、迁移演练 `DRILL PASSED`（head `040`）、迁移车道 **4 passed**、Ruff 通过、MCP harness **22 项 PASS**。这些是施工方执行结果，本轮没有独立复跑。P4 已测代码路径可继续推进逐条验收；**整体判定仍暂缓**，Q97 的启动并发证据、AC-AI-36 真实 Agent 自主恢复和既定外部前置仍待完成。生产 AI 开关保持关闭。

## 2. 复核结果

### Q96（P1）：过期写入不再覆盖并发状态，代码侧关闭

旧版 `_refresh_run` 依赖普通读取结果盲写 `expired`。现在的 [`UPDATE`](../../backend/app/services/ai_audit.py#L339) 要求数据库当前行同时满足 `status='running'` 与 `last_activity_at=:读到的值`；并发请求已更新状态或活动时间时，PostgreSQL 更新条件按当前行重新判定，提交后的 `db.refresh(run)` 返回最新状态。相应[真库用例](../../backend/tests/ai/test_ai_mcp_audit_live.py#L1065)分别验证 completed 不被覆盖、活动恢复后不误过期，以及无竞争时仍可过期。静态控制流与归档结果支持关闭 Q96 的原缺陷。

该用例用另一连接直接提交数据库更新来模拟并发写入，没有走完整 `finish_run`/取页接口；它能验证条件更新本身，不能替代完整 HTTP 竞态演练。此限度已在判定中保留。

### Q97（P2）：锁竞争补证有效，启动移库交错仍未被证明

[`_wait_for_blocked_session`](../../backend/tests/ai/test_ai_mcp_audit_live.py#L753) 轮询 `pg_stat_activity` 的 `pg_blocking_pids`，四个取页/提交与收尾分支在释放先持锁会话前等待阻塞信号（L774～1047）；两种提交顺序和最终状态都有断言。较上一轮的 `sleep(0.3)` 与顺序调用，这是实质补强。查询目前只按数据库筛选，未绑定预期的会话 PID 或 run；隔离库串行运行降低误判机会，但归档通过本身不证明信号一定来自目标 run。

[`test_start_snapshot_matches_member_rows_on_postgres`](../../backend/tests/ai/test_ai_mcp_audit_live.py#L1136) 只断言 `len(moves)>0`，即移库线程曾有一次提交；六次 `start_run` 可能全部发生在该次提交之前或之后。`moves` 没有被用来逐次核对成员归属，也未断言两个方向都发生；`member_ids ⊆ 已知题集` 与恒在库中的题存在，并不能证明边界题在某次插入时取到了预期快照。因此 Q97 的取页/提交/收尾部分可接受，**Q95 并发取证部分仍待补**。Q95 服务层从实际成员行派生总数/上界的机制本身仍成立。

**补证判据**：针对目标 run 记录连接 PID，锁等待观测核对阻塞方与持锁方；启动快照用双连接可控屏障分别安排移库提交在成员 `INSERT … SELECT` 前、后，断言成员 ID 集合及总数/上界各自对应一个完整快照，并确认工作线程退出且无异常。

## 3. AC 与推进顺序

| 范围 | 本轮判定 |
|---|---|
| Q96 | 条件更新与真库三分支证据对应；原覆盖并发终态的问题代码侧关闭。 |
| Q97 | Q93/Q94 的双顺序锁竞争证据已补强；Q95 启动移库交错仍未确定性取证。 |
| AC-AI-21～28 | 已测路径与归档保留；P4 逐条判定继续，整体判定暂缓。 |
| AC-AI-36、AC-AI-14、P5、R11-S3 | 真实 Agent 自主续跑、容量基线、审核与主线外部验收仍按各自计划推进；生产 AI 开关保持 `false`。 |

下一步集中补 Q97 的启动快照双连接时序与会话绑定；通过后逐条签收 P4。继续单独验收 AC-AI-36 与容量基线，再推进 P5。

## 4. 交付与检查

- 本轮文档：本报告、`FutureImprovements.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md`、`docs/DEVELOPMENT.md`；无业务代码改动。
- 已核对：`5135c79..c470269` 的服务层、真库用例与文档差异，施工最终归档；文档链接及补丁格式。
- 未执行：自动化测试、迁移、演练或数据库连接。本轮结论基于静态复核及施工归档。

## 5. 后续验收（2026-09-29）

本报告指出的 Q97 补证缺口由 `ff1d0aa` 的测试改动处理，并在 [第十二轮整改验收报告](AiFoundationTwelfthFixAcceptanceReport.md) 中独立执行隔离 PostgreSQL 验收：P4 真库文件 18 passed、全量后端 753 passed / 23 skipped，Q97 按本报告 §2 的补证判据通过。上文保留对 `c470269` 的原始审计结论；本段记录其后的验收结果与证据限度。
