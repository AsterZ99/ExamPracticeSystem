# AI 基础建设第十三轮整改审计报告：Q98～Q103

- 日期：2026-09-29
- 复核提交：`feature/ai-foundation@a0708ea`（相对已收编的上轮验收 `3573b98`）
- 范围：P5 审批行锁、引用有效性、批量归属与结果、正式引用读取、前端编辑和筛选分页
- 判定：**Q100～Q102 的指定路径通过；Q98/Q99 只关闭上一轮复现场景，Q103 部分关闭；P5 整体仍不签收。** 新增 Q104～Q106，其中 Q104/Q106 直接影响已接受状态或缓存一致性。

## 1. 整改逐项复核

| 上轮问题 | 本轮实现与证据 | 判定 |
|---|---|---|
| Q98 同题不同候选并发覆盖 | `decide_proposal()` 先锁题目，再比较 base hash；真库新增两个不同 run 的同题候选竞争用例，两轮交换线程启动标签并断言恰好一个接受、一个冲突；测试未观测实际题目锁获锁顺序。本轮定向 29 项通过。 | **原复现场景关闭；同一候选竞争仍失败，见 Q104** |
| Q99 解绑资料后接受旧引用 | `_ensure_citations_current()` 在改题前检查 chunk 版本、run 快照与当前启用绑定；禁用/解绑后拒绝并保持候选 pending 的真库用例通过。 | **原复现场景关闭；校验后至提交前的 chunk 变更仍可写旧引用，见 Q105** |
| Q100 跨 run 批量接受 | `require_run_id` 在逐项事务内核对归属，跨 run item 返回 `RUN_ITEM_MISMATCH`，真库用例通过。 | **通过指定判据** |
| Q101 `tags` 数组编辑 | 前端 `proposalEdit.ts` 按字段解析 `tags/options`，字符串字段原样提交；Vitest 5 项及 vue-tsc 通过。 | **代码与工具测试通过；浏览器交互未在本轮复跑** |
| Q102 正式引用不可读取 | 新增仅管理员可用的 `/ai-review/citations`，审核详情把正式与暂存引用分表展示；SQLite 用例通过。 | **管理审核读取路径通过** |
| Q103 筛选分页 | runs 与 proposals 已有 total 驱动分页，kind/风险服务端筛选和页面控件已补。**批次筛选仍不存在**：API 没有 `batch_id` 参数，页面也没有批次选择；页面没有题库筛选控件，只能看当前 run 的 bank ID。需求 §11.2 仍要求按题库、批次、kind、风险、状态筛选，§11.1 的“候选列表已带 run/batch 筛选”与代码不符。 | **部分通过，Q103 保持打开** |

## 2. 新发现的问题

### Q104（P1）：同一候选双管理员并发时，已接受状态可被覆写为 conflict

[`decide_proposal()`](../../backend/app/services/ai_review.py#L445) 在题目锁前用 `db.get(AiProposalItem, item_id)` 把 `pending` 候选放入 Session identity map；锁后 [`db.get(..., with_for_update=True)`](../../backend/app/services/ai_review.py#L478) 取得行锁，但未强制刷新已有对象的属性。第二会话在等题目锁前读到旧 `pending`，首会话接受并提交后，第二会话仍按旧状态进入 base hash 检查，随后以 `QUESTION_CHANGED` 把**同一条已接受候选**改成 `conflict`。

独立真库复现：首会话持题目锁并停在应用载荷前；第二会话先读候选再等锁；释放首会话后，第二会话返回 `QUESTION_CHANGED`，数据库最终 `item.status='conflict'`，虽然首会话已经提交了题目修改。本次输出还观察到首会话返回 `ok=True,status='conflict'`，说明返回值读取 ORM 对象时也可能与并发终态竞跑。现有 Q98 新用例只使用**两个不同 item**，未覆盖同一 item。

建议：锁后对候选执行强制刷新（如 `select(...).execution_options(populate_existing=True).with_for_update()`），再检查状态；用确定性双连接屏障覆盖同一 item 的 accept/accept、accept/reject、单项/批量两种顺序，断言首次终态不可被第二请求改写。

### Q105（P1）：引用校验与正式写入之间仍有 chunk 变更窗口

[`_ensure_citations_current()`](../../backend/app/services/ai_review.py#L336) 用普通 `db.get(SourceChunk)` 检查版本，锁住的是题库绑定行，未锁 chunk 行，也未比较 chunk 内容快照；[`source_documents.store_chunks()`](../../backend/app/services/source_documents.py#L360) 可原地更新同一 chunk 的正文和定位。独立真库复现将审批停在引用检查之后、应用载荷之前，在另一事务把该 chunk 正文改为“完全不同的新原文”并提交；审批仍返回 `ok=True`，正式引用 `excerpt` 是旧原文。另一轮把 chunk 改属新版本并提交，审批也成功，正式引用的版本值仍为旧版本。两轮线程均结束、无异常。

这说明“接受前检查”尚不能保证**接受提交时**引用有效。建议在同一事务中锁住引用涉及的 chunk（按 ID 稳定排序），并保存/比较提交候选时的 chunk 内容哈希；锁后检查 chunk/version/正文以及绑定当前状态，再写题目和正式引用。补双连接屏障用例，覆盖重抽取原地改正文、重挂版本与解绑的两种获锁顺序。

### Q106（P1）：批量重复 item ID 导致成功写入被报告为全失败，且缓存不失效

新排序实现把逐项结果放在以 item ID 为键的 [`results_by_id`](../../backend/app/services/ai_review.py#L648) 中。输入 `[id, id]` 时第一轮接受成功，第二轮因已决返回 `PROPOSAL_ALREADY_REVIEWED` 并覆盖字典中的成功结果。最后按原输入取同一个失败结果两次，得到 `accepted_count=0, failed_count=2`，但库内 item 已是 `accepted`，题目内容与正式引用已写入；[`invalidate_statistics_cache()`](../../backend/app/services/ai_review.py#L702) 因 `accepted_count=0` 被跳过。SQLite 独立复现得到上述完全一致的返回与库内状态；对 `invalidate_statistics_cache` 加 spy 的复跑记录为 `cache_invalidations=[]`。API 的 `item_ids: list[int]` 未禁止重复，正常客户端以外的合法请求即可触发。

建议：入口拒绝重复 ID 并返回结构化 422，或按每次出现的位置保存结果且由真实成功决策数触发缓存失效；补重复 ID、混合重复/唯一 ID 和缓存失效断言。

## 3. 独立执行记录

验收前工作树干净。`scripts/ai_test_env.sh status/reset` 确认并只重建专用 `epcs-ai-test_ai_test_pgdata`，生产容器未连接或修改；从空库升级到 `041 (head)`。后端全量回归把 `AI_TEST_DATABASE_URL` 指向专用库、应用 `DATABASE_URL` 指向不同的不可达占位库，并设置 `NO_PROXY=*`。

| 检查 | 结果 |
|---|---|
| `alembic upgrade head`、`alembic current` | 通过，`041 (head)` |
| `pytest -q tests/ai/test_ai_review.py tests/ai/test_ai_review_live.py` | **29 passed / 2 subtests passed** |
| `pytest -q`（全量、隔离 PostgreSQL） | **782 passed / 23 skipped / 224 subtests passed**，1 条既有 Pydantic 弃用警告 |
| `ruff check app tests ../scripts`、`python -m compileall -q app` | 均通过 |
| `npm run type-check` | 通过；有既有 npm `node-linker` 提示 |
| `npm run test -- --run src/utils/proposalEdit.test.ts` | **5 passed** |
| `npm run test -- --run` | **94 passed**；有既有 Element Plus radio 弃用提示 |
| 额外交错复现（临时脚本仅写专用真库/内存 SQLite） | Q104 同 item 状态覆写、Q105 两种 chunk 变更窗口、Q106 重复 ID 结果与持久状态不符，均复现 |

现有全绿测试证明已覆盖路径正常，不能替代上述交错/重复输入判据。本轮未修改业务代码或测试代码。AC-AI-14 的真实模型延迟、AC-AI-36 的 Codex/OpenCode 本体续跑仍沿用上轮“待证”结论；生产三个 AI 开关保持 `false`。

## 4. 后续顺序

先处理 Q104 与 Q106，防止已接受状态覆写和缓存失效漏触发；再处理 Q105 的 chunk 内容/版本提交一致性；最后补完 Q103 的批次与题库筛选。完成后应在专用 PostgreSQL 上独立复跑同 item 双管理员、引用变更交错和重复批量 ID，用返回值、题目/候选/引用最终行与缓存调用一起验收。真实 Agent 与模型性能另按原 AC 单独取证。

## 5. 本轮文档交付

新增本报告；同步 `docs/requirements/FutureImprovements.md`（Q103 残余、Q104～Q106）、`docs/requirements/AiFoundationProgress.md`（§3.42 与 AC 映射）、`docs/requirements/AiMcpIntegration.md`（当前判定与筛选契约）及 `docs/DEVELOPMENT.md`（工程状态）。本轮没有改动业务或测试代码；`git diff --check` 通过。
