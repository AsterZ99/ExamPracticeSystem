# AI 基础建设第五轮审计报告

- 审计日期：2026-09-24
- 分支与提交：`feature/ai-foundation`，`74cf1734d527b3f8e1e4b431ea6d645e1a8aa9bd`
- 对比基线：`79c3222`
- 前次报告：[AiFoundationFourthAuditReport.md](AiFoundationFourthAuditReport.md)
- 问题台账：[FutureImprovements.md](FutureImprovements.md) Q70～Q71

## 1. 结论

对 Q70、Q71 的本次施工进行代码、测试和归档证据复核后，**两项指定缺口在代码侧已收口；本轮没有发现新的高置信度代码缺陷**。Q70 的业务写入核验改为 PostgreSQL `SELECT … FOR UPDATE`，与写入共用事务并持锁到提交；嵌入结果在耗时调用之后才持锁核验。Q71 的入队决策先检查跨型硬冲突，再考虑同族复用，合法抽取→索引交接窗口里的 `reindex` 会返回 409。

该结论只覆盖 `79c3222..74cf173` 的整改调用链及现有测试证据。施工归档记录默认车道 `604 passed / 91 skipped`、注入隔离库 `672 passed / 23 skipped`，相应日志文件存在且摘要一致；本轮没有独立重跑测试、迁移或模型。**AC-AI-08 仍暂缓完整验收**：双 worker 全链路故障注入演练尚未完成，不能据此把生产 AI 开关打开。

## 2. 审计范围与方法

复核 `ai_jobs.assert_leased → claim_next` 的锁竞争、抽取/索引各次业务 `commit`、索引异常回滚与失败落账、`enqueue_exclusive → API 409` 的交接窗口。逐条查看新增 SQLite、API、隔离 PostgreSQL 用例，并抽查 `~/acceptance-archive/exam-system/2026-09-24-ai-fourth-audit-fix/` 的 pytest、ruff、迁移和前端门禁日志。开始时工作区干净，HEAD 与远端分支一致。

本轮为静态复核和既有日志核对。归档日志证明施工时运行过相应命令，但不等同于本审计者独立复现。未连接生产或隔离数据库，未启动容器、模型，也未运行自动化测试。

## 3. Q70 复核：持锁租约与业务写入

| 检查点 | 判定与依据 |
|---|---|
| 事务栅栏 | [assert_leased()](../../backend/app/services/ai_jobs.py#L99) 的 `lock=True` 对带 token/running 谓词的任务行执行 `FOR UPDATE`；[claim_next()](../../backend/app/services/ai_jobs.py#L282) 使用 `FOR UPDATE SKIP LOCKED`。旧领取者持锁期间，新领取者跳过该行；若新领取者已先提交，新 token 使旧领取者核验失败。 |
| 抽取写入 | [process_extract()](../../backend/app/services/source_documents.py#L385) 在开抽、失败落账、写 chunk、置 ready 四次业务事务中均调用持锁核验，锁由同一次 `commit` 释放。 |
| 向量批次 | [index_chunks()](../../backend/app/services/ai_indexing.py#L404) 在嵌入前做非锁早停，在嵌入完成后、`_upsert_rows()` 前做持锁核验，随后提交同一批次。接管发生在嵌入期间时，旧 token 无法写该批次。 |
| 索引状态与失败 | [process_index()](../../backend/app/services/ai_indexing.py#L630) 在置 `indexing`、置 `ready` 前持锁；异常路径先回滚受污染事务，再在新事务中持锁核验，[_mark_failed()](../../backend/app/services/ai_indexing.py#L672) 不再内部回滚。 |
| 真库证据 | [任务行双屏障用例](../../backend/tests/ai/test_ai_jobs_live.py#L413) 固定“持锁 → B 领取返回 None → 提交后 B 才能领取”；[嵌入期间接管用例](../../backend/tests/ai/test_source_documents_live.py#L593) 断言旧 token 零向量写入。 |

**判定：Q70 指定竞态已在代码侧关闭。** 新增用例分别验证任务行锁机制和嵌入期间接管；它们尚未把真实 worker、独立心跳线程、长时间分块事务与外部模型合成一次完整演练。后者仍归 AC-AI-08 的启用侧验收。持锁的分块事务会暂时阻塞同一任务的心跳 UPDATE；`SKIP LOCKED` 在事务期间保护领取，仍应在容量/故障演练中观察长事务提交后的心跳与重新领取顺序。

## 4. Q71 复核：交接窗口冲突优先

[enqueue_exclusive()](../../backend/app/services/ai_jobs.py#L238) 的 `_resolve_existing()` 现在先查询 `conflicting_types()`，命中即抛 `AiJobConflictError`，之后才检查可复用任务。调度索引时传入的 `ignore_job_ids=(extract.id,)` 仍只排除前置抽取任务，不影响管理员的 `reindex` 请求。

新增 [SQLite 双在途用例](../../backend/tests/ai/test_ai_jobs.py#L372)、[API 409 用例](../../backend/tests/ai/test_source_documents_api.py#L514) 和 [隔离 PostgreSQL 用例](../../backend/tests/ai/test_ai_jobs_live.py#L493) 均构造 `running extract + 在途 index`，核对 `reindex` 冲突指向 index；API 用例也检查 `process` 与任务数量。

**判定：Q71 指定的“被旧 extract 优先复用”路径已关闭。** 测试构造了交接状态并验证决策；尚无把完整 `process_extract → _schedule_index → HTTP reindex` 并发编排在一起的端到端演练，不据此上调 AC-AI-08 的完整判定。

## 5. 门禁与剩余前置

施工归档中的 `gate-pytest-default.log` 为 `604 passed, 91 skipped, 152 subtests passed`；`gate-pytest-injected.log` 为 `672 passed, 23 skipped, 189 subtests passed`。`gate-ruff.log` 为 `All checks passed!`，迁移演练日志含 `DRILL PASSED`，迁移车道 `4 passed`，unittest `Ran 691 / OK (skipped=89)`，前端构建日志含成功结果。以上是**既有归档日志核对**，本轮未重跑。

| 项目 | 本轮判定 |
|---|---|
| Q70 / Q71 | 指定路径代码侧已整改，未发现新高置信度缺陷 |
| AC-AI-08 | 已测并发场景通过；完整判定仍待双 worker 全链路故障注入演练 |
| AC-AI-09 / 14 / 20 | 真实 Embedding、容量基线和 P4 验收仍按既有计划进行 |
| 生产启用 | 三个 AI 功能开关继续保持 `false`；内部 HTTPS 与等效 pgvector 底座接线仍是既有部署前置 |

## 6. 本轮交付

新增本报告，并同步 [AiFoundationProgress.md](AiFoundationProgress.md) 的审计进度、[AiMcpIntegration.md](AiMcpIntegration.md) 的当前进度/变更记录及 [FutureImprovements.md](FutureImprovements.md) 的第五轮复核结论。未修改业务代码、迁移或测试。文档检查为 `git diff --check` 和链接/编号静态核对；自动化测试未重跑。
