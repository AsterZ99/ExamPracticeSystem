# AI 基础建设第九轮审计报告：确认制游标与 P4 收尾

- 日期：2026-09-26
- 审计基线：`feature/ai-foundation@23a4801`，对比第八轮整改前基线 `ad2bf66`
- 范围：Q82～Q87 整改、迁移 `039`、MCP 运行生命周期、候选统计、演练清理及施工归档
- 方法：代码、用例源码、需求与归档日志静态复核；**未独立运行测试、迁移或演练，未连接数据库**
- 问题台账：[FutureImprovements.md](FutureImprovements.md) Q88～Q92

## 1. 总体判定

Q82～Q87 的指定路径均有实际整改。确认制游标允许按旧 cursor 重取未确认页；Ruff 三个 F401 已删除，新归档的 `gate-ruff.log` 写有 `All checks passed!`；演练清理增加令牌标记与候选链顺序，隔离 PostgreSQL 用例覆盖外键；`after` 嵌套类型校验和 PostgreSQL 聚合统计已落地；迁移 `039` 冻结题目数量。施工方归档显示默认 pytest `661 passed / 101 skipped`、注入隔离库 `739 passed / 23 skipped`、迁移演练 `DRILL PASSED`、MCP harness 16 项 PASS。本轮只核对了代码与日志，不把这些结果称为独立复验。

**P4 完整判定继续暂缓**。确认制游标仍有终态写入与并发覆盖两个 P1 风险；失败的 finish 可被同一 MCP 请求的审计提交顺带落库；冻结总数没有冻结题目成员，后来移入的低 ID 题目可进入旧 run。Q82 的“故障注入”是同进程调用协议处理函数并丢弃返回值，尚未取得真实 HTTP 丢包及 Agent 恢复证据。因此 AC-AI-21～28 保留已测路径，不做整体通过判定；AC-AI-36 仍需续跑与并发边界复验。生产三个 AI 开关和主线 R11-S3 发布边界维持原状态。

## 2. 发现的问题

### Q88（P1）：已完成或过期的 run 仍可取页并改写游标

[`get_audit_page`](../../backend/app/services/ai_audit.py#L482) 只做属主校验，没有检查 `run.status`；[`_refresh_run`](../../backend/app/services/ai_audit.py#L320) 对 completed 直接返回、对超期 running 改为 expired 后也直接返回。取页随后可更新 `confirmed_cursor_question_id`、`cursor_question_id` 和 `last_activity_at` 并提交（L488～550）。例如部分收尾后 run 为 completed 且仍有未读题；再次取页会向已完成 run 交付题目并改变游标，随后同游标 `finish_bank_audit` 的幂等重放条件也可能失效。过期运行的“只读保留”同样被突破。现有收尾重放用例没有完成/过期后再取页的负向场景。**静态高置信度，未独立执行复现。**

**整改判据**：为取页定义并强制 `running` 状态门控；completed/expired 只允许读取 status 和既有结果，不得推进游标或刷新活动时间。补部分收尾后取页、过期后取页及 finish 重放结果稳定的用例。

### Q89（P1）：同一 run 的并发取页可覆盖交付游标，使客户端无法续跑

[`_own_run`](../../backend/app/services/ai_audit.py#L334) 用普通 `db.get` 读取 run；[`get_audit_page`](../../backend/app/services/ai_audit.py#L488) 按读到的 `confirmed/delivered` 判断，再在 L533～550 查询题目并无条件写回，没有 `FOR UPDATE`、版本条件或比较交换。两个会话同时以 `cursor=0` 请求，分别取 `limit=1` 和 `limit=2`，都可读到旧状态并返回不同 `next_cursor`；后提交者覆盖 `cursor_question_id`。另一客户端回传自己刚收到的 `next_cursor` 时会得到 `INVALID_CURSOR`。并发重试、超时后原请求仍在运行都可能形成该时序；现有 Q82 真库用例为顺序调用，无同 run 双连接屏障。**静态高置信度，未独立并发复现。**

**整改判据**：在同一事务中锁住 run 再判游标与取页，或以条件更新加冲突后重读；并发同 cursor 请求应返回同一已交付页或可恢复结果，不让任一成功响应的 cursor 失效。补双连接不同 limit、响应乱序和重试并发用例。

### Q90（P2）：收尾返回 `AUDIT_INCOMPLETE` 后，游标变更仍可能被审计事务提交

[`finish_run`](../../backend/app/services/ai_audit.py#L740) 在判定剩余题目之前，先给 run 赋值 `confirmed_cursor_question_id` 和 `cursor_question_id`；若仍有未读题且未传 `partial=true`，L753～761 抛 `AUDIT_INCOMPLETE`。MCP 分发层捕获 `ToolInputError` 后直接[写审计并 `db.commit()`](../../backend/app/api/mcp.py#L358)，[`record_audit`](../../backend/app/services/ai_mcp_tokens.py#L155) 的提交会把同 Session 里失败收尾留下的 run 改动一并提交。于是工具返回业务错误，服务端进度却可能改变。现有 `finish_requires_server_cursor_and_full_read` 用例没有从 MCP 请求入口核对错误后的持久游标。**事务路径静态高置信度，未独立连库复现。**

**整改判据**：完整性检查先于任何状态赋值，或在工具业务错误路径显式回滚再写审计；用真实 MCP 请求断言 `AUDIT_INCOMPLETE` 前后两个游标和 status 不变。

### Q91（P2）：冻结了总数，却未冻结题目成员，旧 run 可读到后来移入的低 ID 题

[`start_run`](../../backend/app/services/ai_audit.py#L402) 保存最大 ID 与当时 COUNT；后续取页和统计仍按**当前** `bank_id` 与 `id <= max_question_id` 查询（L519～542、L654～675）。例如题库 A 启动时含 ID 1、3（总数 2、上界 3），题库 B 的 ID 2 运行中移入 A：旧 run 会返回三题，`checked_count` 可超过冻结的 `snapshot_question_count`；`missing_question_count = max(0, 2 - 当前 3)` 还把成员变化掩为 0。当前 Q87 用例只覆盖删除/移出，没有移入。迁移 `039` 的数量列解决了分母缩水，却不足以定义稳定的题目成员快照。**静态高置信度，未独立执行移库复现。**

**整改判据**：明确旧 run 对移入题目的处理；若“运行开始时题目范围”须稳定，应保存成员或不可变的创建/归属版本，再按该范围分页、计数与判完整。补低 ID 移入、移出与移入同时发生、总数不变但成员变化的用例。

### Q92（P2）：Q82 故障注入证据尚未覆盖真实 HTTP 传输

[真库用例 `_rpc`](../../backend/tests/ai/test_ai_mcp_audit_live.py#L123) 直接调用 `mcp_module._handle_payload(db, token, body)`，然后读取返回的 `Response.body`；[丢包场景](../../backend/tests/ai/test_ai_mcp_audit_live.py#L404) 只是客户端忽略第一次返回并以旧 cursor 顺序重调同进程函数。它有效证明“服务端提交后旧 cursor 可重取”的协议/数据库路径，但没有 HTTP 连接中断、请求乱序、客户端重连或真实 Agent 状态恢复。另一份真实 HTTP harness 的 16 项 PASS 包含 start/search/read/鉴权等，没有取页丢包与续跑。第八轮审计的整改判据明确要求真实 HTTP 故障注入，故 Q82 的**代码侧指定路径可保留**，AC-AI-36 的真实 Agent/传输层判定仍待取证。

**整改判据**：在回环 uvicorn 与隔离 PostgreSQL 上，对 `get_audit_page` 注入“服务端提交、客户端未收到响应”的断线，并用新连接按 status 与旧 cursor 重取、继续提交/收尾；记录原始请求、服务端审计、客户端 cursor 与最终题目 ID 集合。真实 Agent 续跑另按 AC-AI-36 验收。

## 3. AC 与推进顺序

| 范围 | 本轮判定 |
|---|---|
| Q82～Q87 指定整改 | 代码、迁移与归档测试均有对应；Q83 原失败日志未被覆盖，新 Ruff 日志报告通过。Q82/Q87 的完整语义另受 Q88～Q92 影响。 |
| AC-AI-21～28 | 保留已测能力和真库写链结果；终态、并发、失败事务及成员快照未收口，整体判定暂缓。 |
| AC-AI-36 | 顺序重取用例成立；真实 HTTP 丢包与 Agent 重连尚未取证，并发重试受 Q89 影响。 |
| AC-AI-14、29～35、37、R11-S3 | 容量、P5 管理员审核、真实模型/Agent 与主线发布前置按既有计划推进；生产 AI 开关保持 `false`。 |

先修 Q88/Q89 的运行状态与并发游标，随后修 Q90 的错误事务和 Q91 的题目成员语义，再以 Q92 的真实 HTTP 故障注入复验 AC-AI-36。完成这些后再进行 P4 整体判定与 P5 审核衔接。Q86 的大量批次容量基线仍属于 AC-AI-14，不能以 12 条候选的聚合用例代替容量验收。

## 4. 交付与检查

- 本轮改动：本报告、`FutureImprovements.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md`；不改业务代码。
- 已核对：`ad2bf66..23a4801` 的迁移/服务/脚本/测试源码，归档的 Ruff、pytest、迁移与 MCP harness 摘要；写入后核查文档链接与 `git diff --check`。
- 未执行：自动化测试、迁移、真实 HTTP 演练或数据库连接。Q88～Q91 为静态控制流/数据模型推断；Q92 为测试源码与验收证据范围核对。
