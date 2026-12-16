# AI 基础建设第十九轮独立审计报告：第十八轮整改复核

- 日期：2026-10-01
- 复核对象：尚未提交的 Q115 整改工作树；HEAD 仍为 `807765f`
- 范围：无引用候选的提交与审批证据规则、正式来源一致性及相关回归
- 判定：**Q115 无引用改答案的指定路径通过；新增 Q116（P1），AC-AI-32 与 P5 整体仍不签收。**

## 1. Q115 整改复核

提交侧 `_validate_item()` 与审批侧 `decide_proposal()` 共用 `_changed_evidence_fields()`，以当前题目和最终 `after` 的实际值比较 `answer`、`explanation`、`options`。无引用候选改变这些字段时，提交侧返回 `CITATION_REQUIRED_FOR_EVIDENCE`，审批侧在改题前复拦；`accept_edited` 按最终载荷重判。旧候选绕过新提交校验的普通接受也被拦。带新引用的答案变更仍走整题正式引用替换。新增 SQLite 用例覆盖提交、单项审批、批量 SAVEPOINT 与带引用变更；真 PostgreSQL 用例覆盖先有 A 来源、无引用改 B 被拒、编辑后接受被拒且零部分写入、带 B 来源改答案成功。**上轮 Q115 的答案/解析/选项字段边界按指定场景通过。**

## 2. 新发现

### Q116（P1）：题干被当作展示字段，无引用候选可改事实并继承旧来源

[证据字段名单](../../backend/app/services/ai_audit.py#L942)只包含 `answer`、`explanation`、`options`。`content` 被标为“展示性字段”，即使全文含有考点和正确答案所依据的事实，也没有任何“只改格式”的约束。[提交校验](../../backend/app/services/ai_audit.py#L1145)对无引用的 `content` 变更放行；[审批校验](../../backend/app/services/ai_review.py#L631)同样放行，随后空引用候选[继承原正式引用](../../backend/app/services/ai_review.py#L461)。候选类型 `format_fix` 是调用方提供的标签，不能证明题干实际只改了格式。

独立专用 PostgreSQL 复现：原题问“牛顿第二定律的公式是什么”，选项 A=`F=ma`、B=`E=mc^2`，先接受带 chunk `93151`（“牛顿第二定律：F = m·a”）的候选，形成 1 条正式来源。随后以 `format_fix`、空 citations 提交 `after.content="题 93101：爱因斯坦质能方程 E=mc² 对应哪个选项？"`。提交结果 `staged_count=1`，普通接受返回 `accepted`；正式题干已换考点，答案仍为 A，正式来源仍是牛顿定律 chunk `93151`。既有确定性题目规则没有发现该语义变化。夹具数据在复现后清理。

这再次破坏“正式引用是当前题目依据集合”的语义。相同的字段规则用于无原文运行，因此“只允许格式/结构/语言纠错”的边界也有同类风险；本轮未单独复现无原文运行。建议将 `content` 视为潜在事实字段：无引用时仅允许服务端能确定的纯排版变换，其余题干变化要求有效引用或进入不能直接接受的人工待核状态；提交与审批使用同一规则，并覆盖普通接受、编辑后接受、批量接受和旧候选。管理员查看 diff 是必要复核，但不能代替服务端对无引用自动修改范围的约束。

## 3. 独立执行记录

专用 `epcs-ai-test` PostgreSQL 健康且仅绑定 `127.0.0.1:55436`；生产容器未被连接或修改。隔离库 Alembic 为 `042 (head)`。

| 检查 | 结果 |
|---|---|
| 后端全量 pytest（注入专用真库） | **803 passed / 23 skipped / 239 subtests passed**；1 条既有 Pydantic 弃用警告 |
| Ruff、compileall | **通过** |
| 前端 type-check、全量 Vitest | **通过，102 passed**；既有 npm/Element Plus 提示 |
| Q116 一次性真库复现 | **提交和接受均成功**；题干改为质能方程，答案 A 和牛顿定律正式来源保持不变 |
| `git diff --check` | **通过** |

执行命令：后端 `.venv/bin/python -m pytest -q`（注入隔离 `AI_TEST_DATABASE_URL`）、`.venv/bin/ruff check app tests ../scripts`、`.venv/bin/python -m compileall -q app`、`.venv/bin/alembic current`；前端 `npm run type-check`、`npm run test -- --run`。Q116 使用现有 `AiReviewLiveTests` 真库夹具的一次性脚本复现，未修改业务或测试文件。

## 4. 验收映射与后续

- AC-AI-29：本轮未重新做浏览器交互验收；原组件测试 8 项随全量前端测试通过。
- AC-AI-30/31：本轮未发现改变此前指定路径结论的证据。
- AC-AI-32：Q115 的答案/解析/选项指定路径通过；Q116 可让事实性题干和正式来源不一致，**完整判定不通过**。
- AC-AI-14 真实模型延迟、AC-AI-36 真实 Agent 续跑仍需外部证据；生产 AI 开关继续关闭。

优先收紧无引用 `content` 的可接受变换，再用专用真库复验来源继承与零部分写入。改动文件清单：本报告新增；`FutureImprovements.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md`、`docs/DEVELOPMENT.md` 同步审计结论。本轮没有修改业务代码或既有测试。
