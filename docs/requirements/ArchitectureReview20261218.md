# 架构与工程债审计报告（2026-12-18）

> **性质**：只读审计。本文只陈述经复现的事实与带置信度的判断，**不改任何业务代码**。
> **对象**：`main` 分支 `03dffdc`（工作区干净）。
> **方法**：七路并行取证（架构 / 技术债 / 性能 / 前端体验 / 同类对比 / 功能盘点 / AI 专项），
> 报告中所有数字均由文末 §10 的命令复算；带 **【事实】** 的为命令直接输出，带 **【判断】** 的为推断并附置信度。
> **范围边界**：未启动系统、未做压测与安全测试、未逐行读同类项目源码（对比部分基于其公开文档）。

> ## ⚠️ 2026-12-18 更正（请先读）
>
> 初稿断言「AI 能力生产零启用、零真实用户」。**该断言错误**：负责人确认线上版本的 **AI 审核与 AI 资料库均已投入使用**。
>
> **错在哪**：初稿依据「仓库内 `.env` 未设置三个开关 + 代码默认 `false` + compose/CI 无覆盖」推断生产状态。这些只能说明**仓库默认值与开发机配置**；生产环境有独立配置，本次审计从未接触，据此推断属越界。
>
> **已修订**：§0 结论 2～4、§2.2、§2.4 判断、§2.5 评级、§8.2 F1、§9.1 第 1 项、§9.3 第 9 项、§9.4；需求池 Q168 撤回、Q176 重写。
> **未受影响**（均独立复算，与 AI 无关）：§3 架构、§4 技术债（含统计双路径）、§5 性能、§6 前端、§7 同类对比、Q169～Q175。

---

## 0. 结论

1. **工程质量高于同类项目**：离线升级与回滚链路、考试草稿并发设计、判分严谨度、AI 审核闸门都是这个项目的实际资产，不属过度工程。
2. **代码体量与审计节奏值得复核，但「过度」与否需要使用数据**：24 份 AI 审计报告的首次提交日期跨 2026-09-24 → 10-13（约 19 天，其中 10-01 与 10-13 为批量提交）；AI 宽口径后端 11,348 行（app 的 49%）、测试 17,632 行（tests 的 66.5%）。这些是仓库内可复算的事实，但**是否过度取决于实际使用强度**，本轮未取得生产使用数据，故对 AI 子系统**不作「过度」定论**（见 §2.2）。
3. **最该先做的两件事**（均与 AI 无关）：收窄统计缓存失效粒度（Q169，约 1 人天）、修错题重练不写答题事实（Q171，实质功能缺陷）。
4. **AI 栈不存在「去留」问题**：线上已在使用，冻结或删除都不是选项。本轮对 AI 站得住的结论只有两条——测试体量占 66.5% 带来的 CI 成本，以及审计文档与演练脚本的归档（Q175）。

---

## 1. 规模基线【事实】

| 口径 | 文件数 | 行数 |
|---|---|---|
| `backend/app` | 101 | 23,223 |
| `backend/tests` | 66 | 26,499 |
| `frontend/src` | 33 `.vue` + 37 `.ts` | 16,558 |
| `scripts` | 44（`.py`/`.sh`/`.ps1`） | 12,362 |
| `docs` | 57 | 19,391（其中 `docs/requirements` 52 份 / 15,196 行） |
| Alembic 迁移 | 47 | head `047` |
| 后端路由 | — | 117 条（含 `/mcp`） |
| 前端路由 | — | 28 条 `path` |
| 配置项（`core/config.py`） | — | 40 |
| Git 提交 | — | 333（其中 `fix` 类 130，占 39%） |

**测试多于业务代码**（26,499 vs 23,223，比值 1.14）。这本身不是问题，但结合下一节的分布看，测试量与风险不匹配。

---

## 2. AI 子系统的投入产出

### 2.1 规模【事实】

| 范围 | 文件 | 行数 |
|---|---|---|
| `services/ai_*.py` | 8 | 6,426 |
| `api/mcp.py` + `v1/ai_review.py` + `v1/source_documents.py` + `v1/mcp_tokens.py` | 4 | 1,872 |
| 关联模型（`ai_audit` / `ai_job` / `embedding` / `source_*` / `mcp_token` / `question_citation` / `bank_source_version`） | 8 | 1,241 |
| **窄口径合计**（手工圈定） | 20 | **9,539（app 的 41%）** |
| **宽口径**（含 `source_*`/`embedding`/worker，文件名匹配 `ai_|mcp|embedding|source_`） | 24 | **11,348（app 的 49%）** |
| `backend/tests/ai/` | 29 | **17,632（tests 的 66.5%）** |
| `scripts/ai_*` + `mcp_*` | 10 | 3,996 |
| `docs/requirements/Ai*` | 37 | 6,761 |
| 前端 AI 页面 + 测试 | 5 | 约 2,755 |
| AI 相关迁移 | 16（`031`–`044`、`046`、`047`） | — |

### 2.2 仓库默认值与生产实际（2026-12-18 更正）

**仓库内可复算的事实**：

- `AI_SOURCE_ENABLED` / `AI_EMBEDDING_ENABLED` / `MCP_ENABLED` 代码默认 `false`（`core/config.py`）。
- 仓库内 `.env` 未设置这三项；`docker-compose.yml` 与 CI 无覆盖。
- `EMBEDDING_BASE_URL` 默认空。

**生产实际（负责人确认）**：线上版本的 **AI 审核与 AI 资料库均已投入使用**。

**初稿的错误**：以上仓库事实只能说明**默认值与开发机配置**，不能推断生产状态——生产环境有独立配置，本次审计从未接触。初稿据此断言「零真实用户、生产关闭」，属推断越界，已作废。

**仍然成立的部分**：代码体量、测试体量、错误码数量、引用校验层数、审计轮次密度都是仓库内可复算的事实（§2.1、§2.3、§2.4），与是否启用无关。**是否「过度」需要生产使用数据**——开关实际取值、是否有真实 embedding 服务、候选量与审核频率——本轮未取得，故不作定论。

### 2.3 复杂度证据【事实】

- `services/ai_audit.py` 2,108 行 / 46 个顶层定义；最大函数 `submit_proposals` 213 行、`_validate_item` 182 行。
- `services/ai_review.py` 1,095 行；`decide_proposal` 202 行、`_ensure_citations_current` 130 行。
- 两个文件共 **60 个不同的大写错误码字面量**。
- 引用校验为 8 道闸的串联：chunk 存在 → 在本次 run 快照内 → 题库绑定未禁 → 哈希非空 → 算法身份 → 正文逐字比对 → 摘录逐字子串 → 相关性。

### 2.4 多轮修复的膨胀【事实 + 判断】

- `docs/requirements/AiFoundation*AuditReport.md` **24 份**（序号第 1～26 轮，含复审），时间集中在 2026-09-24 → 10-13。
- **案例 A｜为并发移库引入成员表**：Q91/Q95「审计运行中题目被移库导致成员漂移」→ 迁移 `040`（新增成员表）+ 重写 `start_run` 的 `INSERT…SELECT`。
  **【判断｜低】** 线上已投入使用，该并发窗口是否真实发生取决于使用方式，本轮无数据，不作定论。
- **案例 B｜为一个字形碰撞引入算法版本列**：Q123「全角 `Ａ` 与半角 `A` 规范化后同哈希」→ 迁移 `044`（新增 `chunk_content_hash_algo`）+ `CITATION_HASH_LEGACY` 拒绝分支。
  **【判断｜中】** 触发条件是构造出来的极端样例（代码 docstring 自述）；但线上在用，是否有真实数据命中该分支未知。
- **案例 C｜防丢页协议**：迁移 `039` 新增 `confirmed_cursor_question_id` + `snapshot_question_count`，`get_audit_page` 三态游标重放。
  **【判断｜中】** 若 MCP 面向外部 Agent，属真实防御；复杂度偏高。

### 2.5 分项评级【判断】

| 分项 | 评级 | 置信度 |
|---|---|---|
| AI 审核 | **待定**（需生产使用数据） | — |
| MCP | **待定**（需确认是否面向外部 Agent） | — |
| AI 检索 | **待定**（需确认是否有真实 embedding 服务） | — |
| AI 资料库 | **待定**（线上在用） | — |
| 统计双路径 | **合理但缺收敛日** | 中 |
| 发布链路 | 偏重但必要 | 中 |
| 文档体系 | **过度** | 高 |

**说明**：AI 四项在初稿中被评为「过度」，其依据是「生产零启用」这一错误前提，前提作废后评级一并作废。文档体系与统计双路径的评级不依赖该前提，维持不变。

### 2.6 必须公允指出的价值【判断｜高】

以下不是过度工程，是项目最值钱的部分：

- `tests/ai/guard.py` 对生产原文目录的隔离；
- facts 迁移的灰度与回滚设计（线上已安全切换）；
- 离线升级包的三镜像身份校验与失败即停的 `release-check`；
- 考试草稿的 revision 乐观锁、离线重连与冲突处理；
- MCP 审核闸门的强制 citation、拒绝零写入。

---

## 3. 架构

### 3.1 未发现问题的部分【事实】

- 分层方向严格：`services/` 不 import `api/`，`core/` 不 import `services/` 或 `api/`，`models/` 不 import 两者。
- 无孤儿 `.vue` / `.ts`，无未挂载的 router，无未使用的 model/schema。
- 展示名解析确为单一路径（`services/display_names.py`），legacy 与 facts 两条读者都经它。
- 前端 HTTP 统一走 `frontend/src/services/http.ts`，无分散的 axios 实例。

### 3.2 三处结构性问题

| # | 问题 | 证据【事实】 | 建议 | 预估规模 |
|---|---|---|---|---|
| A1 | 路由层仍承载大量业务逻辑 | `users.py:282` 看板 205 行 + `:496` facts 看板 403 行；`rankings.py:64` 266 行 + `:361` 243 行；`analysis.py:81/323/605/788` 共 511 行 | 下沉到 `services/statistics_read.py`，路由只解析参数 + 返回 | 路由文件各减 40～60%（约 1,200 行位移） |
| A2 | service 泄漏 HTTP 语义 | `services/` 中 **8 个文件、36 处**直接抛 `HTTPException` / `status.HTTP_*` | 改抛领域异常，由全局 handler 映射状态码 | 改 8 文件 36 处，风险低 |
| A3 | 「搬运式重构」未形成契约 | `api/` 从 `services/` 反向 import **30 个下划线私有名**（`exams.py` 15、`questions.py` 14、`practice_sessions.py` 1） | service 对外去下划线，路由只 import 公开函数 | 配合 A1 一起做 |
| A4 | 一处逻辑双向依赖 | `ai_mcp_tools.py:35` 顶层 `from app.services import ai_audit`；`ai_audit.py:746` 在函数内 `from app.services.ai_mcp_tools import _capabilities` | 抽出共享底层模块（如 `ai_capabilities.py`） | 小 |

**【判断｜高】** 上一轮 exams/questions 的拆分是「把函数搬出去再从私有名导回」，解决了文件体积，没有解决边界。

---

## 4. 技术债

### 4.1 统计双实现【事实】

| 侧 | 函数 | 行数 |
|---|---|---|
| legacy | `users._compute_user_dashboard` | 205 |
| legacy | `rankings._build_rankings` | 243 |
| legacy | `analysis._compute_admin_dashboard` | 162 |
| legacy | `analysis._collect_statistics` | 92 |
| **legacy 小计** | | **702** |
| facts | `users._compute_user_dashboard_from_facts` | 403 |
| facts | `rankings._build_rankings_from_facts_v2` | 266 |
| facts | `analysis._compute_admin_dashboard_from_facts` | 191 |
| facts | `services/statistics_facts.py` + `answer_facts.py` + `attempt_scope.py` | 444 |
| **facts 小计** | | **1,304** |

两条路径靠 `display_names.py` 手工保 parity。

**线上实际（负责人 2026-12-18 确认）**：`STATISTICS_FACT_READS` 与 `STATISTICS_FACT_WRITES` **均为 `true`**——统计读走 facts（v2），写侧交卷与练习均写 `answer_facts`。初稿只记录了 READS，遗漏 WRITES。

**代码默认仍是 `false`**：`docker-compose.yml:59-60`、升级卡 §3.1 的「本包不默认开启」都未变，所以**新部署仍会落到 legacy**。

**【判断｜高】** facts 是线上唯一现役路径，legacy 已退化为「新部署默认 + 故障回滚兜底」。在 047 口径下回退没有保护价值：备份是整库 `pg_dump`（`db_backup.py:223-232` 无表过滤），恢复 047 时期备份会一并带回 `answer_facts`；全新部署时 facts 返回 0 本就是正确结果。

**结论（2026-12-18 确认）**：只保留 facts，移除 legacy 与两个开关。但施工有四项硬前置（parity 基准换独立实现、升级流程内置回填、facts 不完整时显式报错、写侧 flush 位置），详见需求池 Q170。本报告不构成施工许可。

### 4.2 其它堆积【事实】

| 项 | 规模 | 状态 |
|---|---|---|
| 未进 CI 的脚本 | 38 个 / 11,006 行（CI 只引用 6 个 / 1,356 行） | 其中演练/压测/冒烟类 14 个 / 6,574 行；仅被历史验收文档引用 |
| 审计/评审/验收类文档 | 去重后 **40 份 / 4,894 行** | 其中 AI 轮次报告 24 份 |
| 需求池 | 154 个 Q，标题标「已修/已关闭/已解决」**94 个（61%）** | 仍开 60 个 |
| 后端 >120 行函数 | **21 个** | top：`users.py:496` 403 行、`rankings.py:64` 266 行 |
| 前端超大组件 | `AdminAiReview.vue` 1,205、`admin/Questions.vue` 1,072、`ExamDetail.vue` 871、`admin/AdminSourceLibrary.vue` 742、`PracticeSession.vue` 659 | 违反 `AGENTS.md`「超大组件需拆分」 |
| 注释中的审计编号引用 | `backend/app` 388 行 + `frontend/src` 61 行 + `scripts` 330 行 | 抽查 5 处，4 处解释行为仍必要，1 处仅为标签 |

### 4.3 判分同义词三份拷贝且已漂移【事实】

- `services/answers.py:14-15`：权威集合，真 11 个 / 假 12 个（含 `T/TRUE/是/Y/YES/1`）。
- `utils/word_parser.py:22` `JUDGE_ANSWER_SET`：**子集**，缺 `T/TRUE/是/Y/YES/1`，且多一个 `x`。
- `frontend/src/utils/answers.ts:62-63`：与后端权威集合一致。

**【判断｜中】** Word 导入时答案为 `T` / `是` / `1` 的题不会被识别为判断题；这是可触发的行为分歧，不只是重复。

### 4.4 死代码【事实】

- `GET /api/v1/questions/practice`（`questions.py:103`）与 `GET /api/v1/notifications/unread-count`（`notifications.py:128`）：前端、脚本、测试命中均为 **0**。
- `frontend/src/pages/admin/Questions.vue:627-645`：19 行被注释掉的 `readXLSXHeaders`（上方注释已说明解析迁到服务端）。

### 4.5 文档漂移三例【事实】

1. `docs/DEVELOPMENT.md:2138` 目录树列 `api/v1/` 11 个路由，实际 17 个（缺 `about`、`admin_database`、`ai_review`、`attempts`、`mcp_tokens`、`source_documents`）。
2. `docs/DEVELOPMENT.md:317` 称判断题归一化「判分/导入/题目筛选/练习筛选四处复用」，但 `utils/word_parser.py:22` 另立子集（见 §4.3）。
3. `AGENTS.md:58,61` 的门禁命令为 `npm run type-check` 与 `.venv\Scripts\python.exe -m compileall app`；而仓库为 pnpm-only（`frontend/package.json` 声明 `packageManager: pnpm@10.15.1`，无 `package-lock.json`），CI 实际执行 `pnpm run type-check` 与 `uv run --frozen --directory backend python -m compileall app`。规范命令与实际工具链不一致，且后端命令是 Windows 专属路径。

**不构成漂移的情况（已核对）**：`docs/DEVELOPMENT.md` 中多处「Alembic head 保持 `040`」位于带日期的历史轮次小节内（如 `:1161`），属当时的记录而非当前状态声明；顶部状态块与 `README.md:36` 均已写明 head `047`。

### 4.6 文档同步成本【事实】

近 150 次提交改动文档 **378 次（2.5 份/提交）**，**64 个提交（43%）**触碰 ≥3 份文档。`AGENTS.md` 要求「所有相关文档与代码同一提交更新」。

**【判断｜高】** 文档体系已是净成本：AI 会话无状态，于是把一切写下来；边际收益趋零，且已开始漂移（§4.5）。

---

## 5. 性能

### 5.1 紧急（当前规模即有实际收益）【事实 + 判断】

| # | 问题 | 证据 | 建议 | 代价 |
|---|---|---|---|---|
| P1 | 统计缓存失效粒度过粗 | `invalidate_statistics_cache(user_id)` 只保留其他用户的个人看板，`analysis/*`、`pk/rankings`、`exams/rankings` 全部清空；练习**每答一题**即调用（`practice_sessions.py:371`），交卷亦调用（`exams.py:536`） | 答题/交卷只失效该用户看板 + 置全局「脏」标记惰性失效 | 约 1 人天，无 schema 变更 |
| P2 | facts 未在代码/包默认启用 | `config.py`、`docker-compose.yml:59-60` 默认 `false`；legacy 把每份 `answers` JSON 全量解析进 Python | 完成回填与 parity 对账后，将 facts 设为新部署默认 | 中（回填 + 对账），代码已现成 |

**【判断｜高】** P1 使 60 秒 TTL 实际撑不住，排行榜与学情面板几乎次次全表重算。

### 5.2 低成本顺带项【事实】

- 交卷时逐题 `SELECT Wrong … FOR UPDATE`（`services/exam_sessions.py:148-153`）：100 题卷 200+ 次往返，可改为 `WHERE user_id=? AND question_id IN (…)` 一次锁全量。
- `GET /exams/{exam_id}/results`（`exams.py:549`）拉整行 `Attempt`（含 `answers`、`question_snapshot` 大 JSON），而响应模型 `AttemptOut` 只要 5 个字段。
- `GET /users/{user_id}/wrongs`（`wrongs.py:29-52`）无分页，且 `type` / `tag` 在 Python 侧过滤。
- `questions` 表只有 `bank_id` 单列索引（`001_initial_schema.py:59-60`），缺 `(bank_id, type)` 复合索引，而组卷与练习都按这两列过滤。
- `Home.vue:383-385` 每 30 秒轮询看板，页面隐藏时不暂停。

### 5.3 未发现问题【事实】

- 无 ORM 关系型 N+1：全库仅 2 个 `relationship()`，均为 `lazy=selectin`。
- 前端渲染层无大列表问题：答题页每次只渲染当前题；题号导航 >300 项走虚拟窗口；草稿同步有 500ms 防抖 + single-flight + revision 乐观锁；管理列表走服务端分页。
- 并发一致性设计良好：练习会话用命名空间 advisory lock、任务领取 `FOR UPDATE SKIP LOCKED`、交卷唯一性靠部分唯一索引、错题靠 `on_conflict_do_update`。
- AI 检索无 per-result 查询；其优化在功能关闭时收益为零。

### 5.4 预留项（当前无收益）【判断】

索引补齐、无界查询收敛、AI 索引吞吐，均属「为 1000+ 题 / 10k 用户预留」；几十人局域网规模下做了几乎无感。

---

## 6. 前端 UI/UX

### 6.1 已达成熟水准【事实】

- 三套主题结构完整；颜色 100% token 化（`.vue` 硬编码色值 0 处）。
- 正文对比度达标（按 `tokens.css` 的 token 值复算，对 `--bg-page`）：暗色 `--text-secondary` 7.78:1、`--text-regular` 11.88:1；护眼 `--text-secondary` 5.00:1、`--text-regular` 8.20:1，均 ≥4.5:1。仅 `--text-disabled` 低于该阈值（暗色 3.50:1、护眼 2.20:1），WCAG 对禁用态豁免。
- `prefers-reduced-motion` 全局兜底与 `:focus-visible` 焦点环齐备。
- 考试答题流程：草稿双写、revision 冲突二选一、`visibilitychange` 落地、离线 `online` 重同步、提交确认带未答/待查计数、自动交卷。
- AI 审核页：批量接受/驳回、多维筛选、乱序响应守卫、审完自动跳下一条。

### 6.2 短板【事实】

| # | 问题 | 证据 | 优先级 |
|---|---|---|---|
| U1 | 表单零校验 | 69 个 `el-form-item`，`:rules` **0** 处；首次改密无「确认新密码」、无强度提示 | P1 |
| U2 | 可访问性结构缺失 | `index.html` 为 `lang="en"`；`aria-live` 仅 1 处（倒计时与自动交卷不播报）；`<nav>`、`<main>` 各 0 | P1 |
| U3 | 移动端仅「不崩」 | 12 个 admin 页中 **11 个无 `@media`**；断点 7 种取值；22 个 `el-dialog` 中 **18 个固定 px 宽**（仅 1 个用 `min()`）；仅 1 处 44px 触达 | P1 |
| U4 | 危险操作确认倒挂 | 错题本单条「移除」直接 DELETE 无确认，「清空错题」反而有确认 | P1 |
| U5 | 字号/间距 token 只定义不消费 | `var(--sp-*)` 6 次、`var(--fs-*)` 11 次；硬编码 `font-size` 164 处 | P2 |
| U6 | 空状态三套并存 | `EmptyState.vue` / `el-empty` / `el-table empty-text`，多个列表页无任何空态 | P2 |
| U7 | 分页不一致 | 4 个文件共 5 处分页、4 种 `layout`；**43 个 `el-table` 分布在 14 个文件，其中 10 个文件没有任何分页**（含 `UserManagement`、`BankList`、`AdminSupplements` 等管理端列表） | P2 |
| U8 | 无 lint | `package.json` 无 `lint` 脚本，质量门禁只有 `type-check` | P2 |
| U9 | 无 i18n | 无 `vue-i18n`，全中文硬编码；422 错误会暴露英文字段名 | P3 |

**补充事实**：`.vue` 中 `#hex` 硬编码色值 0 处；仅 `AdminHealth.vue:265-266` 用 `rgba(var(--success-rgb), 0.4)` 做状态点发光，属合理例外。断点取值为 560/600/640/700/760/767/1120 共 7 种。

**【判断】** 距离成熟商业软件还差四项关键能力：移动端系统性适配、表单校验、危险操作确认-撤销闭环、可访问性结构。U5～U9 属打磨，不影响可用性。

---

## 7. 同类项目对比

> 本节对方做法来自其公开文档/仓库首页（链接见文末），未逐行读源码；「值得借鉴/代价」为判断。

| 能力 | 本项目现状 | 对方做法 | 结论 |
|---|---|---|---|
| 离线交付与升级回滚 | 三镜像身份 + SHA-256 manifest + 失败即停 `release-check` + 回滚 runbook | 对比项目均为常规 docker | **本项目领先** |
| 判分严谨度 | 判断题同义词归一、选项去重、练习 `event_id` 幂等、考试 revision 乐观锁 | 未见同等细节 | **本项目领先** |
| AI 审核闸门 | 强制 citation、拒绝零写入、管理员逐条审阅 | XZS / SurveyKing 的 AI 偏「生成」 | **本项目领先** |
| 判分规则 | 全对才得分，无部分分；填空仅精确匹配；无人工批改 | SurveyKing 可配评分规则；XZS 有教师批改列表 | **落后，优先借鉴** |
| 学习算法 | `streak ≥ 3` 记为已掌握 | ExamCopilot 用 FSRS 间隔重复 + IRT 自适应 | **落后** |
| 题库模型 | 单表 + 扁平 `tags`；难度字段已在迁移 `009` 删除；无知识点层级 | XZS 树形知识点；sg-exam 章节→知识点 | 落后 |
| 组卷约束 | 仅按题型定题数与分值，总分锁 100 | XZS 按题型 + 难度 | 部分落后 |
| 移动端 | 响应式 Web，无 PWA / 小程序 / 离线作答 | XZS 有 H5 / 小程序 / APP | 有差距，内网场景优先级低 |

**建议借鉴顺序**：① 判分规则可配置 + 多选部分分（代价小，判分集中一处）；② FSRS 间隔重复（代价小到中，替代线性规则）；③ 知识点树（代价中）；④ 填空同义答案与主观题人工批改（代价中）。IRT 自适应在几十人规模下不建议。

---

## 8. 功能合并、简化与删除

### 8.1 最小闭环（必须保留）

登录/用户 → 题库 + 题目导入 → 组卷/考试/判分/结果 → 练习 + 错题本 → 个人看板；后台题库/用户管理。

### 8.2 建议动作

| # | 动作 | 证据 | 规模 / 收益 |
|---|---|---|---|
| ~~F1~~ | ~~前端按开关隐藏 AI 菜单~~ **已撤回** | 初稿依据「生产关闭」这一错误前提；线上 AI 审核与资料库在用，隐藏菜单会遮蔽在用功能 | — |
| F2 | 错题重练并入练习会话 | `Wrongs.vue:58-161` 自研作答 UI；`wrongs.py` 未引用 `AnswerFact` / `PracticeAttempt` | -150 前端 / -60 后端；**顺带修复「重练成绩不进学情与排行榜」的数据盲区** |
| F3 | 练习/背题合并为单页 `mode` 切换 | 两者都 `POST /practice-sessions`（`PracticeConfig.vue:151`、`BrowseConfig.vue:120`），只差 `mode` | -约 300 行，2 页→1 页 |
| F4 | 统计三聚合器合一 | `analysis` / `rankings` / `users` 各读一遍同源数据 | -数百行重复聚合 |
| F5 | 通知/公告/反馈/知识补充合并为「消息与反馈」域 | 读取层已合并 feed；知识补充审批会产通知 | -2 表 -1 页 |
| F6 | 删更新日志页、收敛运维三页 | 纯静态内容；入口分散 | -146 行 -3 路由 |

**【判断｜高】** F2 的数据盲区是本轮发现的最实质功能缺陷：学生重练错题的结果不计入任何统计。

---

## 9. 后续实施建议

### 9.1 立即（1～2 天，零数据风险）

1. 收窄统计缓存失效粒度（P1 / Q169）。
2. 删除 2 个死接口与 19 行注释死代码（§4.4 / Q173）。
3. `index.html` 改 `lang="zh-CN"`；`el-dialog` 宽度统一为 `min(Xpx, calc(100% - 24px))`；错题本单条移除加确认（U2～U4 / Q174）。

### 9.2 本季度（1～2 周）

5. **统计双路径定收敛日**：把 facts 设为新部署默认，跑满一个周期后删除 legacy（-约 700 行）；同步加 `questions(bank_id, type)` 复合索引、交卷 Wrong 批量锁（§4.1、§5.2）。
6. 错题重练并入练习会话（F2）。
7. 归档：14 个演练/压测脚本（6,574 行）移入 `scripts/archive/`；40 份审计/评审/验收文档移入 `docs/archive/`；需求池拆出 94 条已关闭项。
8. 引入 eslint + prettier 与表单 `:rules`；拆分 5 个超大组件（约 1,500 行迁入 composable）；修 `word_parser` 同义词子集（§4.3）。

### 9.3 需负责人决策

9. **AI 测试体量与 CI 成本**。`tests/ai` 占全部测试的 66.5%（17,632 行），默认门禁每次都跑。是否改为按需/夜间执行，取决于 AI 功能的变更频率——这与「是否启用」无关，是纯粹的 CI 成本问题。
10. **判分规则可配置（多选部分分）与 FSRS 是否排期**——这是同类对比中本项目最明显的功能差距（§7）。
11. **是否调整 `AGENTS.md` 的文档同步条款**。当前「所有相关文档同一提交更新」在 2.5 份/提交的现状下成本高于收益；建议改为「只更新受影响文档 + 单一变更记录入口」。

**已撤回的建议**：初稿的「AI 栈冻结 + 隔离」与「隐藏 AI 菜单」均建立在「生产零启用」这一错误前提上，前提作废后一并撤回。

### 9.4 不建议做

- 为未来规模预留的性能优化（§5.4）；
- IRT 自适应、题组/材料题、在线监考；
- 用 AI 出题扩展 MCP 管道——初稿理由是「会抬高未启用功能的占比」，该理由不成立；是否扩展应按产品价值单独判断。

---

## 10. 复算命令

```bash
# 规模
find backend/app -name '*.py' | xargs cat | wc -l
find backend/tests -name '*.py' | xargs cat | wc -l
cat scripts/*.py scripts/*.sh scripts/*.ps1 | wc -l
find docs -name '*.md' | xargs cat | wc -l
grep -rhoE '@router\.(get|post|put|patch|delete)\(' backend/app/api/v1/*.py backend/app/api/mcp.py | wc -l

# AI 占比
find backend/app -name '*.py' | grep -Ei 'ai_|mcp|embedding|source_' | xargs cat | wc -l
cat backend/tests/ai/*.py | wc -l
ls docs/requirements/AiFoundation*AuditReport.md | wc -l
grep -rhoE '"[A-Z][A-Z_]{5,}"' backend/app/services/ai_audit.py backend/app/services/ai_review.py | sort -u | wc -l

# 架构
grep -rl HTTPException backend/app/services --include=*.py | wc -l
grep -rh HTTPException backend/app/services --include=*.py | wc -l

# 技术债
grep -r "questions/practice\|notifications/unread-count" frontend/src scripts backend/tests | wc -l
grep -n "JUDGE_ANSWER_SET" backend/app/utils/word_parser.py
ls docs/requirements | grep -cE 'Audit|Review|Acceptance'

# 前端
grep -rho '<el-form-item' frontend/src | wc -l; grep -rho ':rules=' frontend/src | wc -l
grep -o 'lang="[a-z-]*"' frontend/index.html
grep -rho 'aria-live' frontend/src | wc -l
grep -rhoE '<el-dialog[^>]*width="[0-9]+px"' frontend/src | wc -l
grep -rho 'var(--sp-' frontend/src | wc -l; grep -rho 'font-size:' frontend/src | wc -l

# 文档同步成本
git log --format=%H -150 | while read c; do git show --name-only --format= --diff-filter=ACMR "$c"; done | grep -cE '^(docs/|AGENTS.md|README.md)'
```

统计双路径函数规模、后端 >120 行函数计数用 AST 遍历 `ast.FunctionDef` 的 `end_lineno - lineno`；脚本「进/未进 CI」按 `.github/workflows/quality-gates.yml` 中的 `scripts/<name>` 出现次数判定。

---

最后更新：2026-12-18（审计报告，无代码改动）
