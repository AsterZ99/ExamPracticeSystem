# AI 基础建设第十八轮独立审计报告：第十七轮整改复核

- 日期：2026-09-30
- 复核对象：工作树中尚未提交的 Q113/Q114 整改；HEAD 为 `807765f`
- 范围：无引用候选的正式来源继承、审核页请求乱序守卫及相关回归
- 判定：**Q113、Q114 的指定复现场景通过；新增 Q115（P1），AC-AI-32 与 P5 整体仍不签收。**

## 1. 上轮问题复核

| 项目 | 代码和独立检查 | 判定 |
|---|---|---|
| Q113：格式修正清空既有正式来源 | `_copy_citations()` 对空引用集合零写入；真 PostgreSQL 用例先建 1 条正式来源，再接受无引用 `format_fix`，断言 `removed=0` 且来源仍在；SQLite 覆盖接受和编辑后接受。 | **指定路径通过**。继承条件只看引用集合是否为空，未约束实际修改字段，见 Q115。 |
| Q114：旧运行批次响应覆盖当前批次 | `loadBatches()` 用请求序号守卫写入与加载态，清空运行时使旧请求失效；运行列表也加入同类守卫。组件测试覆盖 A/B 乱序、清空运行、列表刷新交错。 | **指定路径通过**。 |

## 2. 新发现

### Q115（P1）：无引用的格式候选可改答案，并继承旧答案的正式来源

[提交校验](../../backend/app/services/ai_audit.py#L1127)按候选 `kind` 判断是否必须携带 citation：`format_fix` 不在强制名单中；`candidate.after` 的[字段白名单](../../backend/app/services/ai_audit.py#L932)却允许任意候选修改 `answer`、`explanation` 等字段，未按 `kind` 限制。[审批](../../backend/app/services/ai_review.py#L625)的 `accept_edited` 同样只核对字段类型和题目结构，未核对编辑后的实际字段是否需要新引用。Q113 的 [`_copy_citations()`](../../backend/app/services/ai_review.py#L426) 又对所有空引用候选保留原正式来源。因此“类型标为格式修正、实质修改答案”的候选可以通过，原来源仍被显示为当前依据。

在专用 PostgreSQL 独立复现：题目为“牛顿第二定律的公式是什么”，选项 A=`F=ma`、B=`E=mc^2`。先接受带 chunk `93151`（摘录“牛顿第二定律：F = m·a”）的事实候选，形成 1 条正式引用；再提交不带引用的 `format_fix`，以 `accept_edited` 设置 `edited_after={"answer":"B"}`。审批返回 `accepted`，`applied_fields=["answer"]`；题目答案变为 B，但正式引用仍是 chunk `93151` 的 A 依据。另独立复现普通路径：`candidate.after={"answer":"B"}` 的无引用 `format_fix` 提交为 `pending`，执行 `accept` 后同样得到答案 B 与旧 A 引用。两次复现均由测试固有的清理流程清空隔离库夹具数据。

这是 AC-AI-32 的语义一致性缺口，普通接受与编辑后接受均已复现；批量接受也调用同一决策函数，但本轮未单独复现。建议在提交与审批两处根据**实际变更字段和变更后内容**执行同源证据策略；至少禁止无引用候选改变答案或生成、改写解析，并对 `accept_edited` 重新判定。结构、语言、题干或选项变化也可能改变事实含义，需定义可机械核对的边界，无法判定时要求新证据或人工明确处理。增加真库回归：先有 A 的正式来源，再以无引用 `format_fix` 把答案改 B；普通接受与编辑后接受均须拒绝或提供匹配 B 的有效引用，且拒绝时题目与正式引用零部分写入。

## 3. 独立执行记录

专用 `epcs-ai-test` PostgreSQL 仅绑定 `127.0.0.1:55436`，生产容器未被连接或修改。本轮无新迁移，隔离库 Alembic 版本为 `042`。

| 检查 | 结果 |
|---|---|
| 后端全量 pytest（注入专用真库） | **798 passed / 23 skipped / 234 subtests passed**；1 条既有 Pydantic 弃用警告 |
| Ruff、compileall | **通过** |
| 前端 type-check、全量 Vitest | **通过，102 passed**；既有 npm/Element Plus 弃用提示 |
| Q115 独立真库复现 | **普通接受与编辑后接受均成功但来源不一致**：答案 A → B，正式引用仍为支持 A 的 chunk `93151` |
| `git diff --check` | **通过** |

执行命令：后端 `.venv/bin/python -m pytest -q`（注入隔离 `AI_TEST_DATABASE_URL`）、`.venv/bin/ruff check app tests ../scripts`、`.venv/bin/python -m compileall -q app`、`.venv/bin/alembic current`；前端 `npm run type-check`、`npm run test -- --run`。两次 Q115 复现为一次性脚本，均使用 `AiReviewLiveTests` 夹具和清理流程，未写入业务文件。

本轮交付文件：`AiFoundationEighteenthAuditReport.md`（新增），`FutureImprovements.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md`、`docs/DEVELOPMENT.md`（同步审计结论）。业务代码和既有测试文件没有由本轮审计修改。

## 4. 验收映射与后续

- AC-AI-29：Q114 批次/运行列表的指定乱序场景通过；浏览器交互验收仍待完成。
- AC-AI-30/31：本轮未发现改变此前指定路径结论的证据。
- AC-AI-32：Q113 无引用纯格式修正的指定路径通过；Q115 可把答案改为 B 却保留 A 的正式依据，**完整判定不通过**。
- AC-AI-14 真实模型延迟、AC-AI-36 真实 Agent 续跑仍受前轮外部证据边界约束；生产 AI 开关继续关闭。

优先修复 Q115 的候选类型、实际修改字段与证据规则脱节，再用普通接受、编辑后接受和批量路径验证拒绝时零部分写入及有新证据时的引用替换。本轮只交付审计文档，不修改业务代码和既有测试。
