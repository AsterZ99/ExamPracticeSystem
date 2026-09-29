# AI 基础建设新一轮验收：P5 审核链、恢复演练与容量基线

- 日期：2026-09-29
- 验收基线：`feature/ai-foundation@328be3c`，相对上轮验收 `ff1d0aa`；工作树验收前干净
- 范围：迁移 `041`、P5 管理审核、AC-AI-36 恢复演练、AC-AI-14 容量基线及本轮门禁
- 总判定：**P5 不通过整体签收**；隔离库容量阈值与预设客户端断线恢复路径通过，完整 AC-AI-14/36 仍需真实模型/真实外部 Agent 证据

## 1. 验收映射

| 验收项 | 本轮证据 | 判定 |
|---|---|---|
| AC-AI-29 管理员查看 diff、引用并决策 | 服务层单项接受、编辑后接受、驳回及详情测试通过；前端 `parseEdited()` 仅解析 `{` 开头的 JSON，`tags` 数组会按字符串提交并收到 422（Q101）；页面缺 kind/风险/批次筛选（Q103） | **部分通过** |
| AC-AI-30 题目变更返回 409 | 顺序修改的真库用例通过；双会话同时审批同题两个候选时，两个决策均返回 accepted，后提交内容覆盖先提交内容（Q98，见 §2） | **不通过** |
| AC-AI-31 批量逐项事务 | 真库 SAVEPOINT 部分成功用例通过；`runs/{run_b}/batch-decision` 接受 `run_a` 的 item 并返回 `run_id=run_b`（Q100） | **部分通过** |
| AC-AI-32 题目、正式引用与缓存 | 接受后题目和正式引用同事务落库、提交后失效统计缓存的既有用例通过；资料解绑后仍可批准并复制引用（Q99）；正式引用没有任何应用读取路径（Q102） | **部分通过** |
| AC-AI-33 旧快照不变 | 服务只写当前 `questions`，既有 `Attempt` 快照用例通过；本轮未独立做实际考试会话和未来练习的端到端验证 | **代码路径通过，完整场景待验** |
| AC-AI-36 中断续跑 | 独立跑 `mcp_agent_recovery_drill.py`：真实 HTTP 两处丢响应、status/cursor 续跑、幂等重取和数据库去重，6/6 PASS；客户端为脚本内预设 `RecoveryAgent`，未让 Codex/OpenCode 本体中断后继续 | **协议路径通过，真实 Agent 判定暂缓** |
| AC-AI-14 容量 | 独立在隔离库 10,000 资料 / 100,000 chunks 跑 50 次语义检索，`search_ms` P95 **14.028 ms**，低于 500 ms；模型部分使用 stub，记录的是 5.432 ms P95 下界；1,000 候选聚合/收尾通过 | **合成数据阈值通过，真实模型端到端口径待验** |

## 2. 阻断与待整改问题

1. **Q98（P1）审批缺题目行锁，存在真实丢失更新。** [`decide_proposal`](../../backend/app/services/ai_review.py#L349) 用普通 `db.get` 读取候选和题目，在哈希比较后才更新。验收用 PostgreSQL 两个 Session、哈希前双线程屏障：两个不同 run 的同题候选共享原始 base hash，两边均返回 `(ok=True, status=accepted)`；最终题干只有管理员 B 的内容，管理员 A 的已接受修改被覆盖。需求 §11.3 所写「已锁定题目」与代码不符。应先以固定顺序锁定候选和题目，在锁内刷新状态与 base hash；加双会话双顺序用例。
2. **Q99（P1）接受时不复核引用仍在运行快照且资料未禁用。** [`_copy_citations`](../../backend/app/services/ai_review.py#L295) 只按 item 复制。真库复现：提交带引用候选后把题库资料绑定 `is_active=false`，审批仍返回 `ok=True, citations_copied=1`，正式引用 1 行。违反需求 §11.3 明列的审批前检查。应在同一事务校验运行快照、版本归属及当前禁用状态，并覆盖解绑/重建交错。
3. **Q100（P2）批量地址的 run ID 不约束 item。** [`batch_decide`](../../backend/app/services/ai_review.py#L462) 只检查 run 存在，逐项调用按全局 item ID 决策。SQLite 独立复现 `run_a=1, run_b=2, item.run_id=1`，以 `run_b` 地址批量接受后返回 `accepted_count=1`。应逐项要求 `item.run_id == run_id`，跨 run 项仅返回失败。
4. **Q101（P2）审核页不能编辑数组字段。** [`parseEdited`](../../frontend/src/pages/admin/AdminAiReview.vue#L390) 只对 `{` 开头的字符串做 JSON 解析，`tags` 如 `["物理"]` 被送成字符串；服务端要求 `list`。应按字段类型处理数组/对象并做前端用例。
5. **Q102（P2）正式引用落库后没有读取入口。** 全部 `backend/app` 和 `frontend/src` 中 `QuestionSourceCitation` 仅在审核接受链被使用；题目详情仍返回 `QuestionOut`，没有正式引用。模型文档声称「此后题目详情/审核页读这里」，实际不可查看或核对。应增加受控读取接口和题目级展示，区分暂存引用与正式引用。
6. **Q103（P2）审核筛选与需求不一致。** §11.2 要求按题库、批次、kind、风险、状态筛选；[`list_proposals`](../../backend/app/services/ai_review.py#L194) 仅支持 run/status/question，前端只暴露 run/status，且首屏最多 20 runs、每 run 最多 200 items，无翻页控件。应补服务端过滤参数与页面分页/筛选。

## 3. 独立执行记录与限度

先用 `scripts/ai_test_env.sh status/reset` 核对并重置专用 `epcs-ai-test_ai_test_pgdata`，未接触生产库；从空库执行 `alembic upgrade head`，`alembic current` 为 `041 (head)`。首次 Alembic 命令漏传必需的 `SECRET_KEY`/`ADMIN_PASSWORD` 而被配置校验拒绝，补齐测试专用值后升级通过，未改代码。全量 pytest 把 `AI_TEST_DATABASE_URL` 指向该隔离库、应用 `DATABASE_URL` 指向不同的不可达占位库，并设置 `NO_PROXY=*`。

| 检查 | 结果 |
|---|---|
| `alembic downgrade -1` → `current` → `upgrade head` → `current`（专用隔离库） | **041 → 040 → 041 (head) 通过**；当时正式引用表无保留数据 |
| `pytest -q tests/ai/test_ai_review.py tests/ai/test_ai_review_live.py tests/ai/test_ai_mcp_audit_live.py` | **34 passed** |
| `pytest -q`（全量、隔离 PostgreSQL） | **769 passed / 23 skipped / 222 subtests passed**；1 条既有 Pydantic 配置弃用警告 |
| `ruff check app tests ../scripts` | 通过 |
| `python -m compileall -q app` | 通过 |
| `npm run type-check` | 通过；npm 报既有 `node-linker` 配置提示 |
| `ai_capacity_baseline.py`（默认规模） | **2/2 PASS**；semantic P50 11.588 / P95 14.028 ms，keyword P95 301.257 ms，hybrid P95 261.591 ms；Q86 status P95 13.559 ms，finish 20.613 ms |
| `ai_fullchain_drill.sh`（恢复演练前置资料） | **DRILL PASSED**，14 个阶段判定均 PASS；此脚本再次只重置专用测试卷并迁移到 `041` |
| `mcp_agent_recovery_drill.py` | **6/6 PASS**；2 次断线、2 次恢复、1 次提交重放、8 道题无重复候选 |

本轮独立报告保留于 `/tmp/epcs-acceptance-capacity-20260929/capacity-report.json`、`/tmp/epcs-acceptance-fullchain-20260929/fullchain-drill.log` 与 `/tmp/epcs-acceptance-recovery-20260929/recovery-report.json`。容量数据使用合成文本、1,000 条随机向量池循环复用与本机 stub Embedding；可证明指定隔离环境中的数据库阈值，不能据此推断真实资料分布和 llama.cpp 延迟。AC-AI-36 的脚本有真实 HTTP 丢包和独立客户端，但客户端决策流程预先写在 Python 中，并非 Codex/OpenCode 接入后的真实 Agent 运行。

## 4. 下一步顺序

先修 Q98 与 Q99 并以确定性双会话测试覆盖审批、解绑交错；再修 Q100～Q103，补浏览器中的 `tags/options` 编辑、筛选分页与正式引用读取。完成后重跑 P5 真库用例、全量门禁和迁移车道。真实 Agent 恢复及真实 Embedding 延迟另按 AC-AI-36/14 的完整口径取证。生产三个 AI 开关保持 `false`；R11-S3 发布验收仍独立进行。

## 5. 本次交付文件

本轮只新增本报告，并同步 `docs/requirements/FutureImprovements.md`（Q98～Q103）、`docs/requirements/AiFoundationProgress.md`（§3.40 与 AC 状态）、`docs/requirements/AiMcpIntegration.md`（验收修正）及 `docs/DEVELOPMENT.md`（工程状态）。未修改业务代码或测试代码。文档写入后 `git diff --check` 通过。
