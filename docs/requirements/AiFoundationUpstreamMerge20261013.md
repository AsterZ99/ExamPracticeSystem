# AI 分支上游与本地未提交改动合并记录

- 日期：2026-10-13（Asia/Shanghai）
- 分支：`feature/ai-foundation`
- 合并前 HEAD：`d337ad7`
- 拉取并快进后的 HEAD：`57ac2b3`，与 `origin/feature/ai-foundation` 一致。
- 结果：上游 10 个提交与本地未提交工作已合入当前工作区；合并后的代码与文档按所有者指示提交至本地功能分支。
- 范围：代码与文档合并、编号适配、静态门禁；不构成 Q123 整改或整体发布的独立功能验收。

## 1. 上游最新改动

**环境范围确认（2026-10-13，所有者说明）**：上游隔离库用于实机测试 Agent 生成题目解析，相关 AI 改动尚未融入生产环境。本地 Q131 也仅记录隔离测试库迁移履历差异，不是生产故障，不阻断本次代码提交；后续测试前仍须处理该库履历或建立新隔离库。

已分别 fetch `origin` 与 `github`。当前分支跟踪的 `origin/feature/ai-foundation` 从 `d337ad7` 前进到 `57ac2b3`；GitHub 镜像仅有 `main@f6b47cd`，没有该功能分支的新提交。

| 提交 | 改动 |
|---|---|
| `7d8d6f2` | 审核页展示完整题目上下文，补充决策文案 |
| `9723834` | 原文定位可读化，预览围绕摘录取上下文 |
| `a62daa2` | 管理端题目列表显示答案与解析，新增只读查看弹窗 |
| `59d0cfe` | 登记 MCP 实测问题，补解析生成实测记录 |
| `34a8c31` | 解析来源字段与 `[AI生成]` 标记，新增上游迁移 `043` |
| `47209ab` | 离开练习/背题页面时释放会话 |
| `8f08237` | 路由导航重置滚动位置 |
| `ad68ab5` | 配置页滑块范围修正，渲染错误兜底 |
| `f622e32` | CORS 暴露分页总数响应头 |
| `57ac2b3` | 会话页返回解析来源、补标记，调整侧栏布局 |

上游关于滚动位置造成白屏的早期归因及后续浏览器纠正记录均保留，未把历史判断合并成单一成功结论。

## 2. 本地保全与合并过程

合并前保存了 23 个修改/未跟踪文件的内容、SHA-256 清单、HEAD、状态及二进制差异补丁：

- 文件备份：`/tmp/eps-upstream-merge-20261013-mx_cl9wi/`
- Git stash：`3350462bed7efd0c1fe154997560268f91fa3421`，说明为 `pre-upstream-merge-20261013 local audit and Q123 remediation`。

随后 `git merge --ff-only origin/feature/ai-foundation` 快进，再恢复 stash。业务代码与测试自动合并；`docs/DEVELOPMENT.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md` 三处文档冲突手工合并，保留双方记录。

本地保留内容包括 Q118～Q123 整改、引用算法身份、逐字快照与审批旧口径拒绝、资料正文刷新，以及第二十一至二十六轮审计报告。`ai_review.py` 同时保留上游原文预览和解析来源写入、本地引用安全检查；未覆盖任一方的功能。

## 3. 迁移冲突处理

双方都新增了编号 `043`，但修改不同表。保留上游已提交编号，将本地未提交迁移重编号并串接：

| 修订 | 文件 | 内容 | 父修订 |
|---|---|---|---|
| `042` | `042_proposal_citation_chunk_hash.py` | 暂存引用内容哈希 | `041` |
| `043` | `043_question_explanation_origin.py` | `questions.explanation_origin` 与历史解析来源证据回填 | `042` |
| `044` | `044_proposal_citation_hash_algo.py` | `ai_proposal_citations.chunk_content_hash_algo` | `043` |

模型与审批服务中的迁移注释同步改为 `044`。本地历史施工记录所写的 `043` 是合并前编号及当时实测结果，保留原记录；当前引用算法迁移以本表与台账 §3.74 为准。静态 `alembic heads` 确认唯一 head 为 `044`。

### 已确认的数据库履历问题：Q131

只读检查既有隔离库 `127.0.0.1:55436/exam_system_ai_test`：

```text
alembic_version = 043
ai_proposal_citations.chunk_content_hash_algo = 存在
questions.explanation_origin = 不存在
```

这表示该库执行的是本地合并前的引用算法迁移 `043`，并未执行上游解析来源迁移 `043`。不能把它当成合并后的标准 `043` 数据库直接 `upgrade head`：`044` 会重复添加已存在的引用算法列，解析来源列仍缺失。

建议优先在新的隔离数据库按 `042 → 043 → 044` 验证完整链路；保留旧隔离库作为历史证据。如必须沿用旧库，先备份并审定迁移履历修复方案，核对两个新增列与历史解析回填，不能只 `stamp` 到新 head 掩盖缺失。此次只读取了该库，未修正其履历或执行迁移。问题登记为 `FutureImprovements.md` Q131。

## 4. 文档编号冲突处理

本地审计已经使用 Q118～Q123；上游实测又独立使用 Q118～Q124。为保留既有审计链接，调整上游新增记录的编号，并同步其新增代码/测试注释中的引用：

| 上游原编号 | 合并后编号 | 含义 |
|---|---|---|
| Q118 | Q124 | 选择题 `OPTIONS_EMPTY` 误报 |
| Q119 | Q125 | 引用相关性缺少检查或提示 |
| Q120 | Q126 | MCP 候选与提交契约不自描述 |
| Q121 | Q127 | 审核页完整题目上下文 |
| Q122 | Q128 | 审核决策文案 |
| Q123 | Q129 | 原文定位与摘录预览 |
| Q124 | Q130 | 管理端题目答案/解析展示 |

进度台账保留本地 §3.58～§3.69，将上游新增 §3.58～§3.61 映射为 §3.70～§3.73，相关交叉引用同步；本次合并记录为 §3.74。问题标题与台账章节无重复编号。

## 5. 检查与验收映射

| 检查 | 结果 |
|---|---|
| 后端 `.venv/bin/ruff check app tests ../scripts` | 通过 |
| 后端 `.venv/bin/python -m compileall -q app tests` | 通过 |
| 前端 `npm run type-check` | 通过；既有 npm `node-linker` 提示 |
| 后端 `.venv/bin/alembic heads`，dummy DATABASE_URL | 唯一 `044 (head)`，未连接数据库 |
| 迁移 ID/父修订静态检查 | `042 → 043 → 044` 单链，无重复修订 |
| 原文件备份与合并内容对照 | 未重叠文件保留；改名迁移、合并服务/测试和文档变更均有对应适配 |
| 冲突标记、未合并索引、问题/章节编号检查 | 通过 |
| `git diff --check` | 通过 |
| 功能回归、迁移升降级、浏览器验收 | 本轮未执行；历史测试结果不作为合并后回归结果 |

| AC | 本次验收重点 | 证据 |
|---|---|---|
| AC-MERGE-01 | 上游最新提交进入当前分支 | HEAD 与 origin 均为 `57ac2b3`，10 个提交快进 |
| AC-MERGE-02 | 本地工作保留并与上游功能并存 | 内容备份/stash，三方合并，安全检查/原文预览/解析来源写入均保留 |
| AC-MERGE-03 | 修订图与文档索引明确 | 唯一迁移 head `044`，Q 编号及 §3.70～§3.74 映射 |
| AC-MERGE-04 | 静态可编译、可交接 | Ruff/compileall/type-check/diff 检查通过；Q131 履历风险具体记录 |

## 6. 改动文件与后续

本地原代码/测试保留：`backend/app/models/ai_audit.py`，服务 `ai_audit.py`、`ai_review.py`、`source_documents.py`、`source_extract.py`，`backend/tests/ai` 中 fixtures、MCP 审计、审核、资料刷新与抽取测试，六份既有审计报告。原本地迁移改名为 `044_proposal_citation_hash_algo.py`。

合并适配涉及 `docs/DEVELOPMENT.md`、`AiFoundationProgress.md`、`AiMcpIntegration.md`、`FutureImprovements.md`、`ExamPracticeSystem.md`；上游新 Q 编号同步到 `ai_review.py`、其测试及前端 `AdminAiReview` / `Questions` 的注释。新增本合并记录。

下一步先处理 Q131 的隔离数据库履历或建立新测试库，再做合并后的后端/前端回归与迁移链验收。Q123 的整改仍待独立复核，主线 R11-S3 与生产 AI 开关边界沿用既有文档，不由本次 Git 合并签收。
