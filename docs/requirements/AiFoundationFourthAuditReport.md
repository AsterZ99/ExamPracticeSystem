# AI 基础建设第四轮审计报告

- 审计日期：2026-09-24
- 分支与提交：`feature/ai-foundation`，`79c32228c86e8dd63742c0787b78235b839cb26f`
- 对比基线：`c359979`；前次报告：[AiFoundationThirdAuditReport.md](AiFoundationThirdAuditReport.md)
- 问题台账：[FutureImprovements.md](FutureImprovements.md) Q70～Q71

## 1. 结论

本轮复核第三轮 Q65～Q69 的整改提交。Q67 的 HTTP 错误转换、Q68 的匿名方法白名单及 Q69 的 PostgreSQL aborted 事务回滚，在当前调用链中均有对应实现；本轮未发现这些指定路径的新缺口。Q65/Q66 的典型测试场景也已有代码和用例，但进一步检查事务与交接时序后，发现 **2 项新问题：Q70（P1）、Q71（P2）**。

**Q70 是当前最重要的阻断项。** `assert_leased()` 只执行普通 `SELECT`，在检查通过到业务事务提交之间不锁定任务行。另一个 worker 可以在这段时间重新领取并替换 token，旧 worker 仍提交 chunk、向量或版本状态。索引失败路径还会在核验后执行 `rollback()`，使“同一事务核验”的前提直接失效。现有真库用例只覆盖“接管已完成后旧 worker 才开始检查”，没有覆盖检查与提交之间发生接管。

Q71 发生在合法的“抽取已写完并排好索引，但抽取任务尚未收尾”的短窗口。此时同版本同时存在 `running extract` 和 `queued/running index`；管理员请求 `reindex` 会先复用前者，跳过后者的冲突检查，返回成功和一个已完成业务写入的旧任务。它没有排出新重抽取，也没有返回约定的 409。

因此 AC-AI-08 的业务写入隔离与同版本请求语义仍不可判完整通过。生产 AI 开关应继续关闭；真实 Embedding、容量、内部 HTTPS、等效 pgvector 底座及 P4 验收仍是既有前置。本报告是静态审计，不代表生产事故或动态复现。

## 2. 范围与证据方法

检查 `c359979..79c3222` 中的任务模型、入队/领取/执行、抽取、索引、上传路由、MCP 端点、相关测试与进度文档；沿 `claim_next → assert_leased → 业务 commit` 和 `extract → schedule index → finish → reindex API` 两条调用链推导时序。审计开始时工作区干净、HEAD 与远端分支一致。

本轮未运行自动化测试、迁移、容器，也未连接数据库或模型。`AiFoundationProgress.md` §3.20 的绿色测试数字是整改提交的施工记录，不是本轮独立复验结果。下述并发缺陷需要隔离 PostgreSQL 双连接故障注入形成动态证据。

## 3. 第三轮 Q65～Q69 复核

| 条目 | 本轮判定 | 证据边界 |
|---|---|---|
| Q65 业务写入租约 | 指定“已失租后才进入任务体”场景已覆盖；原子性未闭环 | `assert_leased()` 已接入抽取/索引，但只是普通查询；见 Q70 |
| Q66 跨型冲突 | 通常的单一在途任务 409 已覆盖；交接双在途窗口未闭环 | `enqueue_exclusive()` 先查复用再查冲突；见 Q71 |
| Q67 上传竞态错误 | 指定路由异常转换已落地 | 第二段上传 `try` 捕获 `UploadValidationError` 并转换为 422；真实 HTTP 并发仍未在本轮复验 |
| Q68 匿名审计内容 | 指定白名单已落地 | `_best_effort_method()` 只接受四个固定协议方法名，其余为 `(unparsed)` |
| Q69 工具 SQL 异常审计 | 指定 aborted 事务路径已落地 | `_dispatch()` 工具异常后先 `rollback()`，再写审计；连接不可用时数据库审计无法保证，代码记录运维日志 |

## 4. 新发现

### FA-AI-01（P1，Q70）：租约检查与业务提交之间仍可被重新领取

[assert_leased()](../../backend/app/services/ai_jobs.py#L99) 执行 `SELECT ai_jobs.id WHERE claim_token=:token AND status='running'`，没有 `FOR UPDATE`、条件更新或其他事务内排他保护。[抽取处理](../../backend/app/services/source_documents.py#L385) 在普通核验后写 `extracting`、chunk、`ready` 并分别提交；[索引处理](../../backend/app/services/ai_indexing.py#L397) 在每批嵌入调用**之前**核验，嵌入调用结束后直接 upsert 并提交。PostgreSQL 的普通读取不会阻止另一个连接在此间执行 [claim_next()](../../backend/app/services/ai_jobs.py#L264) 并替换 token。

可达时序：A 读取有效 token → A 停顿或进行模型调用，心跳超时 → B 重新领取并提交新 token → A 继续写 chunk/向量/状态并提交 → A 最终 `finish()` 因 token 失效被拒。最终任务行保护正确，但此前的业务提交不会被撤销。索引的 [失败落账](../../backend/app/services/ai_indexing.py#L622) 还有更直接的窗口：先 `_ensure_leased()`，后 `_mark_failed()` 中 `db.rollback()`，再更新版本为 `failed`；即使最初检查受同一事务保护，该回滚也会释放保护。

现有 [真库失租测试](../../backend/tests/ai/test_source_documents_live.py#L512) 是 B 接管**完成后**才让 A 开始 `process_extract()`；[租约单测](../../backend/tests/ai/test_ai_jobs.py#L240) 也只在核验时断言 token 是否匹配。因此这些通过结果不能证明“核验通过后被接管”安全。

**建议**：在每次业务写入事务的最后一步，用会持有到业务 `commit` 的任务行锁或带 token 条件的写入来核验；对嵌入结果，应在耗时调用**之后、upsert 之前**获取该保护。`_mark_failed()` 必须先回滚失败事务，再在新事务中重新取得保护并落账。用隔离 PostgreSQL 双连接加同步屏障固定上述顺序，断言 B 接管后 A 无法提交业务行。

### FA-AI-02（P2，Q71）：交接双在途窗口会吞掉 reindex 的 409

[抽取任务](../../backend/app/ai_worker.py#L95) 在 `process_extract()` 已提交 `ready` 后调用 `_schedule_index()`；[入队](../../backend/app/ai_worker.py#L127) 提交 `index` 时，原 `extract` 仍为 `running`，随后才由 [execute_claimed()](../../backend/app/services/ai_jobs.py#L575) 收尾。这是代码刻意允许的合法双在途窗口。

管理员此时请求 `reindex`，`enqueue_exclusive()` 的 [_resolve_existing()](../../backend/app/services/ai_jobs.py#L225) 先查 `{extract,reindex}` 并立即返回 `reused=True`，只有没查到才看 `index` 冲突。于是即使索引已 `queued/running`，路由也返回成功和旧抽取任务，不会触发 [409 翻译](../../backend/app/api/v1/source_documents.py#L394)。由于该抽取任务的业务写入在索引入队前已经完成，本次 `reindex` 请求没有产生新处理。

现有 [真库跨型测试](../../backend/tests/ai/test_ai_jobs_live.py#L361) 分别构造“仅 index 在途”和“仅 extract 在途”的情形，没有在**两者合法并存**时请求 `reindex`。

**建议**：明确交接窗口内 `reindex` 的接口语义；若契约是“index 在途则 409”，先检查硬冲突，再判同族复用。补一条完整 handoff 场景的路由及真库用例，断言响应码、任务 ID 和最终是否确实执行新重抽取。避免返回成功但请求无效。

## 5. 验收与处置

| 验收项 | 本轮意见 |
|---|---|
| AC-AI-08 | Q70 关闭前，不能认定失租 worker 无法写业务表；Q71 关闭前，不能认定跨型请求在交接窗口遵守 409 契约 |
| AC-AI-07 | Q67 的路由转换已有实现；真实 HTTP 并发请求及零孤儿仍按既有计划复验 |
| AC-AI-15/19 | Q68/Q69 指定路径已有实现和仓库测试记录；本轮没有重跑 |
| AC-AI-09/14/20 | 外部模型、容量、P4 验收仍未完成，本轮没有新增证据 |

优先修 Q70，并用双连接在核验与提交之间注入接管；再明确 Q71 的交接窗口 API 契约和测试。静态审计无需改动业务代码，整改前保持 AI 生产开关关闭。

## 6. 本轮交付与检查

新增本报告，并同步 [FutureImprovements.md](FutureImprovements.md) 的 Q70～Q71、[AiFoundationProgress.md](AiFoundationProgress.md) 的当前进度/AC 判定、[AiMcpIntegration.md](AiMcpIntegration.md) 的当前进度与变更记录。未修改业务代码、迁移或测试。

检查：`git diff --check` 与文档链接/编号静态核对；自动化测试、数据库和模型未运行。
