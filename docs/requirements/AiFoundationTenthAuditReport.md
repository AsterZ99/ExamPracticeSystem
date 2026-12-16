# AI 基础建设第十轮审计报告：P4 运行事务边界

- 日期：2026-09-28
- 审计基线：`feature/ai-foundation@35124c9`，对比第九轮基线 `23a4801`
- 范围：Q88～Q92 整改、迁移 `040`、同 run 并发操作、真实 HTTP 断线续跑及施工归档
- 方法：代码、测试源码、需求与归档日志静态复核；**未独立运行测试、迁移、演练或连接数据库**
- 施工证据：`~/acceptance-archive/exam-system/2026-09-26-ai-ninth-fix/`（含首次失败与最终重跑日志）
- 问题台账：[FutureImprovements.md](FutureImprovements.md) Q93～Q95

## 1. 总体判定

Q88～Q92 的指定路径均有对应实现。取页新增 running 门控和 PostgreSQL run 行锁；失败收尾先核对再赋值且 MCP 业务错误先回滚；迁移 `040` 建题目成员表，分页与计数按成员查询。真实 HTTP harness T11 使用回环 uvicorn、原始 socket 发送后不读响应并断开，新连接核对服务端已确认、重取丢失页后收尾；归档报告显示 22 项 PASS。这证明了**预设客户端的传输层断线续跑路径**，真实 Agent 自主恢复仍属于 AC-AI-36 的后续验收。

施工方归档的最终门禁为默认 pytest `666 passed / 104 skipped`、注入隔离库重跑 `747 passed / 23 skipped`、迁移演练 `DRILL PASSED`（head `040`）。首次真库车道有 2 项失败，随后修正测试期望与错误信封路径并重跑通过；原失败日志和重跑日志均保留。本轮没有独立复跑，不能把施工归档当作新审计的执行结果。

**P4 整体判定继续暂缓**。Q89 的锁只覆盖取页，未与 `finish_run`、`submit_proposals` 共用运行状态的事务边界；启动 run 的题目总数和成员表也来自不同查询快照。下列三个问题可导致已关闭运行仍交付题目、关闭后暂存新候选，或总数与成员不一致。生产 AI 开关维持 `false`，主线 R11-S3 与真实模型、容量等前置不变。

## 2. 本轮发现

### Q93（P1）：取页在加锁前检查状态，收尾并发后仍可向已关闭 run 交付页

[`get_audit_page`](../../backend/app/services/ai_audit.py#L528) 先由 `_own_run` 取得 run 并判 `status == running`，之后才对 run 行 `SELECT … FOR UPDATE`，等待锁后 `db.refresh(run)`，但不重新检查状态（L528～543）。`finish_run` 没有取得同一 run 行锁再判状态。若取页读取到 running 后被锁等待，另一请求完成 `finish_run` 并提交 completed，取页会在锁释放后刷新到 completed，却继续执行游标分支与 `db.commit()`。因此 Q88 的终态门控只覆盖顺序调用，不能保证“已结束运行不再交付/改写游标”的并发语义。真库 Q89 用例只并发两个取页请求，没有取页与收尾并发。**静态高置信度，未独立双连接复现。**

**整改判据**：取页、收尾在同一 run 行锁下完成状态判定与状态写入；取页锁后必须重检 running。补“收尾先提交、取页后获锁”和“取页先提交、收尾后获锁”两个可控屏障时序，核对响应、游标和最终状态。

### Q94（P1）：候选提交与收尾无互斥，关闭后仍可能落入 pending 候选

[`submit_proposals`](../../backend/app/services/ai_audit.py#L1151) 只在事务开始时读取 run、检查一次 `status == running`，之后写批次与候选，最后才更新活动时间并提交（L1180～1310）；[`finish_run`](../../backend/app/services/ai_audit.py#L757) 也未与候选提交共用 run 行锁。两个连接都读到 running 后，finish 可先提交 completed，而较慢的 submit 仍把新 batch/item 作为 pending 落库并返回 staged。这样“新键在 RUN_CLOSED 后拒绝”的检查仅对顺序请求成立，最终汇总也可能在候选落库前生成。现有双连接用例只覆盖同批次/条目键并发和同 cursor 取页并发，没有 submit 与 finish 的交叉时序。**静态高置信度，未独立双连接复现。**

**整改判据**：让新批次提交与 finish 按同一 run 锁或条件版本串行；收尾先提交时新键必须 `RUN_CLOSED`，提交先完成时 finish 的最终候选统计必须包含它。同键幂等重放仍需在 closed 后可用。补两种提交顺序的隔离 PostgreSQL 用例。

### Q95（P2）：启动时总数与成员表分两次读取，并发移库会使两份快照不一致

[`start_run`](../../backend/app/services/ai_audit.py#L404) 先以独立查询读取 `max_qid` 和 `snapshot_count`，随后 `flush` run，再以 [`INSERT … SELECT`](../../backend/app/services/ai_audit.py#L429) 读取当前题库成员写入 `ai_audit_run_questions`。默认数据库事务下，这些语句可以在题库并发写入前后看到不同的已提交状态：例如 COUNT 得 2 后，别库的低 ID 题移入，成员插入得到 3 行。之后已查数可超过冻结总数，`missing_question_count = max(0, 2 - 3)` 把不一致隐去。迁移 `040` 的新表本身正确解决了**启动后**成员漂移，但启动过程的多语句快照没有原子化。现有移库用例都在 `start_run` 返回后修改题库，没有在 COUNT 与 INSERT 之间插入并发写入。**静态高置信度，未独立并发复现。**

**整改判据**：从实际插入的成员表行数计算并保存 `snapshot_question_count`，并明确 max ID/成员的同一快照时点；或在可证明的隔离/锁边界内一起取得。补 COUNT 与 INSERT 之间移入/移出的双连接用例，断言冻结总数恒等于成员行数且进度不超分母。

## 3. AC、证据与推进顺序

| 范围 | 本轮判定 |
|---|---|
| Q88～Q92 | 指定整改有代码、用例与归档证据；Q92 的真实 HTTP 预设客户端断线续跑已取得 22 项 PASS 报告。Q88/Q89 的跨工具并发语义仍受 Q93/Q94 影响。 |
| AC-AI-21～28 | 能力、候选暂存、幂等和顺序分页的已测路径保留；run 生命周期与快照原子性未收口，整体判定暂缓。 |
| AC-AI-36 | 传输层预设客户端续跑路径有证据；真实 Agent 自主恢复尚未验收，且 Q93/Q94 可能影响并发续跑。 |
| AC-AI-14、29～35、37、R11-S3 | 容量基线、P5 审核、真实模型与主线发布签收仍按原计划；生产 AI 开关保持 `false`。 |

先把 Q93/Q94 的 run 事务边界统一，再修 Q95 的启动快照一致性；用隔离 PostgreSQL 双连接屏障覆盖两种提交顺序、失败与重放，并核对 T11 真实 HTTP 路径不回退。之后再逐条判定 P4，推进 P5；AC-AI-36 的真实 Agent 续跑与 AC-AI-14 容量基线仍须单独取证。

## 4. 交付与检查

- 本轮改动：本报告、`FutureImprovements.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md`；无业务代码改动。
- 已核对：`23a4801..35124c9` 的迁移/服务/脚本/测试源码，最终与首次失败归档、T11 真实 HTTP 断线报告；写入后核查文档链接与 `git diff --check`。
- 未执行：自动化测试、迁移、演练或数据库连接。Q93～Q95 为静态控制流/事务快照推断；归档门禁属于施工方结果。
