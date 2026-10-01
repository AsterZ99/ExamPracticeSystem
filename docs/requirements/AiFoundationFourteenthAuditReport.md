# AI 基础建设第十四轮整改独立审计报告：Q103～Q108

- 日期：2026-09-29
- 复核提交：`feature/ai-foundation@807765f`，基线为上轮审计归档 `96b6447`
- 范围：P5 同候选并发审批、引用一致性、批量重复 ID、审核筛选，以及迁移 `042`
- 判定：**Q104、Q106 的已测路径通过；Q105 对新候选的改写检测通过，但迁移前旧候选存在 Q107；Q103 服务端筛选已补，页面仍有 Q108。P5 整体不签收。**

## 1. 上轮问题复核

| 问题 | 本轮证据 | 判定 |
|---|---|---|
| Q104 同一候选并发终态覆写 | 题目行锁之后对候选 `populate_existing=True` 强制刷新，提交前捕获返回状态；真库用例覆盖预读旧 `pending` 后接受/接受、接受/驳回、双线程竞争和单项/批量。独立运行全量测试通过。 | **指定缺陷关闭**；已接受候选的旧状态不会再参与二次决策。 |
| Q105 引用校验到提交间 chunk 变化 | 审批按 ID 锁住 chunk 至提交，并比对新候选提交时记录的内容哈希。真库独立复现：新候选在 chunk 正文和哈希变化后返回 `CITATION_STALE`，候选仍 `pending`，正式引用 0 行。 | **新候选路径通过；旧候选仍有 Q107**。现有“先审后改”线程用例没有观测实际持锁和等待顺序，证据需补强。 |
| Q106 批量重复 item ID | 入口判重并报 `DUPLICATE_ITEM_IDS`；纯重复、混合重复及合法批次缓存失效用例通过，代码在任何逐项写入前拒绝重复。 | **指定缺陷关闭**。 |
| Q103 批次与题库筛选 | `list_proposals`/REST 已接 `batch_id`，有 `GET /ai-review/batches`；页面增加批次和题库控件。服务端组合过滤用例通过。 | **服务端通过；页面仍有 Q108**。 |

## 2. 新发现

### Q107（P1）：迁移前的旧候选可在资料正文变更后继续接受

迁移 `042` 将 `ai_proposal_citations.chunk_content_hash` 设为 nullable，旧行保持 `NULL`；[`_ensure_citations_current()`](../../backend/app/services/ai_review.py) 对 `NULL` 明确跳过正文比对。资料重建可在版本 ID 不变时原地更新 chunk 正文及哈希。于是旧候选只要版本、运行快照和题库绑定仍有效，就能在证据已变化后被接受。

独立真库复现使用与 `test_ai_review_live.py` 相同的题库/资料/候选装置：先提交带旧原文摘录的候选，将引用哈希置为 `NULL` 模拟 `041` 留存行，再把同一 chunk 的正文和哈希改为完全不同的内容。审批返回 `ok=True,status=accepted`，正式引用 1 行，`excerpt` 仍为旧原文。对照组保留非空哈希，审批返回 `CITATION_STALE`，候选保持 `pending`、正式引用 0 行。两组均在专用隔离 PostgreSQL 运行并清理。

这不是迁移失败：迁移本身和新候选防护生效。问题在于兼容策略使历史候选仍可写入失效引用，且 §11.1 允许 AI 开关关闭后继续审核历史暂存数据。**不能把升级时的当前 chunk 哈希无条件回填为“提交时哈希”**，那会把已变更内容伪装成旧证据。建议拒绝带 `NULL` 哈希的引用候选直接接受，提供重新提交候选或管理员重新核对原文后生成新证据快照的受控流程；补从 `041` 已有 pending 行升级至 `042` 后改写资料的迁移回归。

### Q108（P2）：题库筛选仍依赖选中 run，且可能被旧批次条件误限制

[`AdminAiReview.vue`](../../frontend/src/pages/admin/AdminAiReview.vue) 将整个筛选栏和候选表放在 `v-if="activeRun"` 卡片内。未选中 run 时无法输入题库 ID；运行列表翻页或切换 run 时，`bankFilter` 不随 `activeRun` 重置。填入题库 ID 后请求会省略 `run_id`，但仍发送当前 run 选出的 `batchFilter`。例如先在 run A 选批次，再输入另一个题库 B，查询同时带 `bank_id=B` 与 `batch_id=A 的批次`，页面显示空结果，即使 B 有候选。`loadProposals()` 已允许“无 activeRun、有 bankFilter”的查询，却没有可达的 UI 入口。

建议将题库筛选置于 run 选择之外，明确 run 与跨 run 两种视图；切换到题库视图时清空/禁用 run 的批次条件，或让批次选项随当前题库范围重新加载。补页面组件交互测试，覆盖未选 run、跨题库切换、先选批次后切换题库。当前结论为代码路径审查，未进行浏览器点击验收。

## 3. 执行记录与证据边界

审计前工作树干净。`scripts/ai_test_env.sh status/reset` 只重建 `epcs-ai-test_ai_test_pgdata`，生产容器保持运行且未被连接；空库升级到 `042`。后端测试的 `AI_TEST_DATABASE_URL` 指向专用库，应用 `DATABASE_URL` 指向不可达占位地址，设置 `NO_PROXY=*`。

| 检查 | 结果 |
|---|---|
| 空库 `alembic upgrade head` | **通过，最后执行 `041 → 042`** |
| `pytest -q`（隔离 PostgreSQL） | **789 passed / 23 skipped / 230 subtests passed**；1 条既有 Pydantic 弃用警告 |
| `ruff check app tests ../scripts`、`python -m compileall -q app` | **通过** |
| `npm run type-check`、`npm run test -- --run` | **通过，Vitest 94 passed**；有既有 npm 配置与 Element Plus 弃用提示 |
| 旧/新候选对照复现 | **新行拒绝、旧 `NULL` 行接受**；复现脚本未写入仓库，专用库数据已清理 |

现有 Q105 真库测试的 `review_first` 分支仅在审批线程调用决策前设置事件，再睡眠 0.15 秒；未用 `pg_blocking_pids` 或持锁屏障证明“审批已拿到 chunk 锁、变更正在等待”，也未显式收集线程中未捕获异常。其最终行断言能检出不少失败，但不能单独证明所声称的两种获锁顺序。补证时应控制审批在持锁后暂停，观测变更会话等待，再释放并核对两边结果。

AC-AI-29 的管理页筛选完整验收受 Q108 限制；AC-AI-30、31 的本轮指定整改路径通过；AC-AI-32 的新候选路径通过，旧候选受 Q107 限制。AC-AI-14 的真实模型端到端延迟、AC-AI-36 的 Codex/OpenCode 本体续跑仍沿用前轮“待证”结论。生产 AI 开关继续保持 `false`。

## 4. 后续顺序

先处理 Q107 的旧候选审批安全策略及 `041 → 042` 数据升级回归；再修 Q108 的页面筛选状态并做浏览器/组件验收；补 Q105 的确定性锁等待证据。上述完成后复跑专用真库并重新判定 P5。本文仅审计与记录，不修改业务或测试代码。
