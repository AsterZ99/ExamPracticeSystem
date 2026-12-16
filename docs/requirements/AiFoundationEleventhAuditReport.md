# AI 基础建设第十一轮审计报告：运行过期与并发取证

- 日期：2026-09-28
- 审计基线：`feature/ai-foundation@5135c79`，对比第十轮基线 `35124c9`
- 范围：Q93～Q95 整改、隔离 PostgreSQL 新增用例、施工门禁与 P4 运行状态边界
- 方法：代码、测试源码、需求文档及归档日志静态复核；**未独立运行测试、迁移、演练或连接数据库**
- 施工证据：`~/acceptance-archive/exam-system/2026-09-28-ai-tenth-fix/`
- 问题台账：[FutureImprovements.md](FutureImprovements.md) Q96～Q97

## 1. 总体判定

Q93/Q94 的正常运行路径已把取页、候选提交和收尾纳入同一个 run 行锁，三处均在锁后读取状态；Q95 改为从实际成员行派生冻结总数与上界，消除了原先独立 COUNT 与成员插入之间的快照差异。迁移 head 仍为 `040`。施工归档存在且最终记录为默认 pytest **666 passed / 108 skipped**、隔离库 pytest **751 passed / 23 skipped**、迁移演练 `DRILL PASSED`、Ruff 通过、MCP harness **22 项 PASS**。这些是施工方结果，本轮没有独立复跑。

**P4 整体判定继续暂缓。** 共用锁在 `_own_run` 之后取得，但 `_own_run` 会先做惰性过期并立即提交。过期写入仍可基于旧的 running/活动时间覆盖另一请求刚提交的终态或活动更新（Q96）。新增并发用例对预期的交错没有全部设置可验证屏障，绿灯不能单独证明两种抢锁顺序及启动过程中的并发写入都发生过（Q97）。AC-AI-36 的真实 Agent 自主续跑与 AC-AI-14 容量基线仍无新验收；生产 AI 开关保持关闭。

## 2. 本轮发现

### Q96（P1）：惰性过期在 run 行锁前提交，可覆盖并发完成或活动更新

[`_own_run`](../../backend/app/services/ai_audit.py#L335) 在返回 run 前调用 [`_refresh_run`](../../backend/app/services/ai_audit.py#L321)。后者若从普通读取看到 `running` 且 `last_activity_at` 超过七天，就直接赋值 `expired` 并 `db.commit()`（L324～332）。新引入的 [`_lock_run`](../../backend/app/services/ai_audit.py#L502) 直到取页、收尾、提交分别调用 `_own_run` **之后**才执行（L548、L778、L1177）。`audit_status`、启动同键重放等也能触发这条锁外过期路径。

可发生的时序：会话 A 先读到临界过期的 running；会话 B 持 run 锁并完成 `finish_run`，提交 `completed`；A 随后基于旧 ORM 状态发出 `UPDATE status='expired'`，等待 B 解锁后提交，从而把 completed 改成 expired。若 B 是取页或候选提交，A 还可能按旧活动时间错误过期已恢复活跃的 run。PostgreSQL 默认 READ COMMITTED 下，普通读取不锁行，后续无状态/时间条件的 UPDATE 不会自动重验业务前提。**静态高置信度；未独立双连接复现。** 现有过期用例仅覆盖顺序访问。

**整改判据**：把属主读取与过期判定拆开，过期写入在同一 run 行锁下读取最新状态和活动时间；或者使用同时约束 `status='running'` 与当前 `last_activity_at` 的条件 UPDATE，并在冲突后刷新再判断。补隔离 PostgreSQL 屏障用例：旧 running 读取后，另一会话先完成/刷新活动再释放锁，断言终态不被改成 expired、活跃 run 不误过期，同键重放与 status 路径也遵守相同语义。

### Q97（P2）：新增并发用例未证明声明的全部交错与获锁顺序

[`test_page_after_concurrent_finish_is_closed_on_postgres`](../../backend/tests/ai/test_ai_mcp_audit_live.py#L738) 和 [`test_submit_and_finish_race_serialized_on_postgres`](../../backend/tests/ai/test_ai_mcp_audit_live.py#L804) 只确认 finisher 已持锁，然后睡眠 0.3 秒；没有确认另一会话已读旧状态并进入锁等待。若调度较慢，两条用例按“先 finish，后普通请求”的顺序执行仍会通过。`test_finish_after_page_delivery_includes_page_on_postgres`（L781）及提交先完成分支（L859～878）完全顺序执行，未覆盖后到者等待锁的另一种并发顺序。Q95 的搬库线程与六次启动靠时间碰撞（L895～954），没有记录实际发生的穿插或断言线程无异常。归档 16 项真库用例通过是有效的已测路径证据，**不能推出这些特定竞态均被确定性复现**。

**整改判据**：以事件/屏障或数据库锁等待观测明确建立“两方已到达临界点”的前提，再释放先持锁者；两个获锁顺序都检查响应和最终行。启动快照用例应记录实际发生的移入/移出，并核对成员 ID 集合、冻结总数和上界；显式收集并断言工作线程异常。该项是取证覆盖缺口，不表示 Q93～Q95 的当前实现已被证明错误。

## 3. AC 与推进顺序

| 范围 | 本轮判定 |
|---|---|
| Q93～Q95 | 指定代码路径均有实现；Q93/Q94 的锁外过期边界另见 Q96，新增并发证据的覆盖范围受 Q97 限制。 |
| AC-AI-21～28 | 已测顺序路径与提交互斥路径保留；run 终态一致性尚未收口，整体判定暂缓。 |
| AC-AI-36 | T11 预设客户端真实 HTTP 断线续跑仍为 22 项 PASS；真实 Agent 自主恢复未验收。 |
| AC-AI-14、P5、R11-S3 | 容量、管理员审核和主线外部发布签收按原计划推进；生产 AI 开关保持 `false`。 |

先修 Q96 的锁外过期写入，再按 Q97 补可证明交错的双连接用例并复核 Q93～Q95；随后逐项判定 P4。P5、真实 Agent 与容量基线继续单独取证。

## 4. 交付与检查

- 本轮文档：本报告、`FutureImprovements.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md`；无业务代码改动。
- 已核对：`35124c9..5135c79` 的服务层、真库用例和文档差异，施工归档最终结果；文档链接与补丁格式。
- 未执行：自动化测试、迁移、演练或数据库连接。Q96 是事务时序推断；Q97 是测试源码覆盖范围判定。
