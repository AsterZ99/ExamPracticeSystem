# AI 基础建设第十二轮整改验收报告：Q97 启动快照取证

- 日期：2026-09-29
- 验收提交：`feature/ai-foundation@ff1d0aa`（相对 `c470269`）
- 范围：Q97 的锁等待身份绑定、启动快照三场景双连接屏障及本轮质量门禁
- 依据：[第十二轮审计报告](AiFoundationTwelfthAuditReport.md) §2 的补证判据
- 判定：**本轮 Q97 整改通过验收**；P4 其余 AC 按既定计划逐条签收

## 1. 验收结论与证据

| 判据 | 实际证据 | 判定 |
|---|---|---|
| 等待者与目标持锁会话绑定 | [`_wait_for_blocked_session`](../../backend/tests/ai/test_ai_mcp_audit_live.py#L753) 要求 `pg_blocking_pids` 包含预先记录的持锁方 PID；Q93/Q94 四个分支均传入该 PID。成员插入场景还核对目标表的未授予锁。 | 通过 |
| 移库提交在成员插入前 | `test_start_snapshot_move_commit_barriers_on_postgres` 场景 1 用 `ai_audit_runs` 表锁阻挡启动写入，观测到目标会话阻塞后提交移库，再释放锁；成员精确为 `{93001}`，总数和上界等于成员表。 | 通过 |
| 移库提交在成员插入后 | 场景 2 在另一连接保持事务横跨启动过程，run 完整提交后才移库；成员精确为 `{93001, 93005}`，总数和上界一致。 | 通过；该场景的题目 UPDATE 本身在启动后执行 |
| 成员插入语句受锁阻挡时的归属变化 | 场景 3 把等待者的未授予锁定位在 `ai_audit_run_questions`，移库在语句等待期间提交；成员落在允许的前/后集合之一，冻结总数和上界从成员行派生。 | 通过已断言的范围；见 §3 的证据限度 |
| 工作线程结束且无异常 | 新场景的线程在 join 后断言 `is_alive == false` 且异常列表为空。 | 通过 |

本轮只改测试与文档，业务服务层、数据库迁移和前端功能未变。Q95 的 `INSERT … SELECT` 单语句冻结成员、再从成员行计算总数/上界的机制由上一轮代码复核和本次真库用例共同支持。

## 2. 独立执行记录

验收前用项目脚本 `bash scripts/ai_test_env.sh status` 确认测试库为回环地址 `127.0.0.1:55436` 上的 `epcs-ai-test`。通过同一脚本 `reset` **只重建** `epcs-ai-test_ai_test_pgdata`，随后在该库执行 `alembic upgrade head`，`alembic current` 返回 `040 (head)`。全量回归使用 `AI_TEST_DATABASE_URL` 指向该隔离库，应用 `DATABASE_URL` 使用不同的不可达占位地址，避免测试环境隔离断言失真；禁用当前环境代理对 `.invalid` 域名负向用例的干扰。

| 检查 | 本轮独立结果 |
|---|---|
| `python -m pytest -q tests/ai/test_ai_mcp_audit_live.py` | **18 passed** |
| `python -m pytest -q`（全新隔离库，应用库地址与测试库分离） | **753 passed / 23 skipped / 222 subtests passed**；1 条既有 Pydantic 配置弃用警告 |
| `ruff check app tests ../scripts` | **All checks passed** |
| `python -m compileall -q app` | **通过** |
| `npm run type-check` | **通过**；npm 提示既有 `node-linker` 配置将来不再支持 |

首次全量执行有 **3 failed**：应用 `DATABASE_URL` 被设成测试库，直接触发环境隔离用例；代理把 `.invalid` 域名请求改成 HTTP 响应；profile 覆盖检查遇到非空测试库中的其他资料。修正为“应用库占位地址与隔离测试库分离、`NO_PROXY=*`、重置专用测试卷并迁移”后，目标 DNS 用例及全量回归均通过。首次失败是验收环境配置/测试数据状态所致，未归为本次提交的产品回归；原失败和修正过程在本验收记录保留。

施工方另有 `~/acceptance-archive/exam-system/2026-09-29-ai-twelfth-fix/` 门禁归档：默认 pytest 666/110、隔离库 753/23、迁移演练 `DRILL PASSED`、MCP harness 22 项 PASS。本轮独立结果与其隔离库 pytest 计数一致。

## 3. 证据限度与后续

场景 3 只移动 **一** 道边界题，允许集合恰好覆盖它在库/不在库两种结果。因此该断言能证明等待位置、提交时序和最终计数一致，**单靠这项测试不能证明一般情况下多题并发变动绝无混合快照**。该语义由 PostgreSQL 单语句快照和 Q95 的单条 `INSERT … SELECT` 机制支撑；如需把“无混合成员”做成独立压力证据，可让两道题反向移库并精确断言成员集合。本限度不影响第十二轮报告要求的“提交在插入前/后、精确成员/总数/上界、PID 绑定”验收判据。

**本次签收边界**：Q97 整改与上述门禁通过。AC-AI-21～28 的 P4 能力项仍按原需求逐条签收；AC-AI-36 真实 Agent 自主恢复、AC-AI-14 容量基线、P5 审核及 R11-S3 外部发布验收不由本次测试结果代替。生产 AI 开关继续关闭。
