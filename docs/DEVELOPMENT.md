# DEVELOPMENT.md  
开发文档 – 局域网考试练习系统

> **当前状态（2026-12-16，放行）**：已上线迁移包 `build_commit=5a5e7d2`（迁移 head `046`）已上线真实环境；
**真实环境测试通过**（负责人 2026-12-16 确认：升级与核心业务链运行正常）。据此 **R11-S3 验收闭环**（S3-1 真实实例升级/运行通过；S3-2 浏览器、S3-3 容量以真实环境测试覆盖；S3-5 由负责人批准），**批准 `feature/ai-foundation` 合入 `main`**。以下历史“未放行/不可发布”结论为当时状态，以此块为准。`STATISTICS_FACT_READS` 代码/包默认仍 `false`；**线上实例已于 2026-12-16 成功开启 `true`（v2 facts 路径运行，
backfill/parity 已通过，负责人确认）**。新部署仍按升级卡 §3.1 判定后开启。

> **2026-12-17 重出包**：在 `build_commit=263041f`（迁移 head `047`）上重出内网迁移升级包
> （`production_candidate=true`，包身份见 `migration_package/manifest.json` 与升级卡 §0）。
> 此包为**最新候选包**；上一条 `5a5e7d2`（046）的已上线结论保持不变。
>
> **2026-12-18 线上状态更新（负责人确认）**：
> ① **线上实例已运行 `263041f`（047）包**，本条原先「尚未经过真实环境验收」的表述已过期。
> ② **线上 `STATISTICS_FACT_READS` 与 `STATISTICS_FACT_WRITES` 均为 `true`** —— 统计读走 facts（v2）、写侧交卷与练习均双写 `answer_facts`（`exam_sessions.py:200`、`analysis.py:1118`）。此前文档只记录了 READS，遗漏 WRITES。
> ③ **AI 审核与 AI 资料库线上已投入使用**。三个 AI 开关的线上取值以运维 `.env` 为准；仓库内 `.env` 与代码默认值不代表线上状态。
> ④ 代码/compose 默认仍为 `false`，**新部署仍按升级卡 §3.1 判定后开启**；legacy 读路径保留为回滚兜底，收敛计划见需求池 Q170。

> **当前状态补充（2026-10-23，2de2705 复核）**：Q142 配置/身份 P1 按本轮范围关闭；新增 Q143 / P2（Bash 渲染非零退出码被吞）。可继续独立预发布，真实包及发布验收未完成，未放行真实数据上线测试。见 [最新复核](requirements/AiFoundationFixVerification2de2705_20261023.md)；R11-S3 与生产 AI 开关边界维持。

> **历史发布状态（2026-09-16；Q140 于 2026-10-22 更新 Schema v2）**：最新判定以 [`requirements/Review11AuditReport.md`](./requirements/Review11AuditReport.md) 为准——系统仍**不可发布**，AI 接入继续冻结。R11-S0～S2 已代码侧关闭：生产 runner 删除全部构建路径、只认 manifest 指定已 load 镜像（image ID + baked commit 双比对）、manifest 为版本化 Schema v2（Q140 起强制 backend+frontend+database 三镜像身份，数据库制品为 `postgres-pgvector-16-alpine.tar`）、探针前无条件停 frontend 且 backend 只绑回环、新增 PowerShell 动态故障注入车道。剩余阻断为 R11-S3 外部验收（线上 014 备份副本、Chromium/Edge/Chrome、容量、恢复/灰度与具名签字）。下文历史结论冲突时以本块为准。

## 2026-12-18 架构与工程债审计（只读，无代码改动）

- 新增 [requirements/ArchitectureReview20261218.md](./requirements/ArchitectureReview20261218.md)：七路取证后的审计报告，覆盖架构简洁性、技术债、性能、前端成熟度、同类对比、功能合并与 AI 过度工程化。所有数字可由报告 §10 的命令复算。
- **核心结论**：工程质量高于同类（离线升级回滚、草稿并发设计、判分严谨度、AI 审核闸门是实际资产）。AI 宽口径后端 11,348 行（app 的 49%）、测试 17,632 行（tests 的 66.5%）、24 份 AI 审计报告集中在 2026-09-24 → 10-13（约 19 天）——这些是事实，但**是否「过度」需生产使用数据支撑，本轮未取得，故对 AI 子系统不作定论**。
- **⚠️ 已更正**：初稿断言「AI 能力生产零启用、零真实用户」，**该断言错误**——负责人确认线上版本的 AI 审核与 AI 资料库均已投入使用。错因是依据仓库内 `.env` 与代码默认值推断生产状态，属推断越界。详见报告顶部更正说明。
- 仍然成立的关键事实（均与 AI 无关，已独立复算）：统计双路径缺收敛日（**线上已开 `STATISTICS_FACT_READS=true`，但代码/包默认仍 `false`，新部署会落到 legacy**）；统计缓存失效粒度过粗（练习每答一题即清空全局统计缓存）；错题重练不写答题事实，重练成绩不进学情与排行榜；`word_parser` 的判断题同义词是权威集合的子集；2 个接口无调用方。
- **2026-12-18 补充（负责人确认）**：线上 `STATISTICS_FACT_READS` 与 `STATISTICS_FACT_WRITES` **均为 `true`**，统计读走 facts（v2）、写侧交卷与练习均写 `answer_facts`。上一条「只记录了 READS」不完整，已更正；完整状态见本文件顶部「2026-12-18 线上状态更新」。
- **统计路径方向已确认（尚未施工）**：只保留 facts，移除 legacy 读路径与两个开关。施工前必须满足 Q170 的四项前置（parity 基准换独立实现、升级流程内置回填、facts 不完整时显式报错、写侧 flush 位置）。
- 配套建单：需求池新增 Q169～Q176（缓存失效粒度、双路径收敛、错题重练事实、同义词漂移、死代码、可访问性与移动端、归档、**AI 测试体量与 CI 成本**）；**Q168 已撤回**。
- 建议优先级：立即项 3 个（缓存失效粒度、删死代码、`lang`/弹窗宽度/移除确认），均 1～2 人天且零数据风险。**已撤回**：隐藏 AI 菜单、AI 栈「冻结 + 隔离」。
- 本轮**无代码、无迁移、无 CI 改动**；报告不改任何既有验收或审计结论。

## 2026-12-18 真实业务链浏览器 E2E 施工计划（设计稿，无代码改动）

- 新增 [requirements/E2EBusinessChainPlan.md](./requirements/E2EBusinessChainPlan.md)：按外部评审路线图的 P0 + P1 全量设计一条**真实业务链 E2E 车道**（隔离 pgvector + 真实 FastAPI + `vite preview` + Playwright Chromium），覆盖登录→选卷→答题→交卷→成绩、多选判分与错题、刷新/断网草稿恢复、双标签页 revision 冲突，以及门禁要求的 1000+ 题、375px、北京时间，再加管理员导题/自动组卷与 AI 审核候选审批。
- 关键事实（已核源码）：Vite 8.0.13 的 preview 继承 `server.proxy`，故 `vite preview` + 后端 `127.0.0.1:8000` 即可同源打真实 `/api/v1`，无需 nginx 镜像；后端启动自动迁移到 head `047` 并建 `admin`（首次强制改密）；迁移 `032` 需要 pgvector 扩展。
- 两条硬约束写进设计：抽题按题型 `func.random()` 随机 → 夹具必须「题库每题型题数 = 组卷题数」且断言按题干内容定位；组卷总分必须恰为 100 且单题分 ≥1 → **考试卷最多 100 题**，1000+ 题导航改走自由练习会话（`limit ≤ 10000`）。
- AI 审核候选无 REST 写入口（唯一写入链是 MCP → `ai_audit.submit_proposals`），设计采用服务层造数（不需要 AI 开关 / worker / embedding），并受 Q121 规则限制：无原文资料时候选只能改 `tags`。
- 配套建单：需求池新增 Q163～Q167（业务链缺失、隔离环境与夹具、导题与自动组卷、AI 审核、失败证据归档）。
- 本轮**无代码、无迁移、无 CI 改动**；实施按计划 §9 的 Phase 0～4 分阶段落地。

## 2026-12-18 视觉增强（页面转场/粘性顶栏/滚动条/焦点环/首页 Hero）

- `App.vue`：`router-view` 包 `<transition name="page-fade">`（150ms 淡入上移，`prefers-reduced-motion` 下由 tokens 归零）；顶栏 `position: sticky` + 轻阴影。
- `styles/tokens.css`：主题化滚动条（Firefox `scrollbar-color` + WebKit）、`:focus-visible` 键盘焦点环、`body` 顶部径向底色层次（跟随三套主题）。
- `Home.vue`：Hero 增加圆角渐变面板（`--primary-soft` 径向渐变 + 装饰性柔光圆），不增加区块数量。
- 门禁：`pnpm run type-check` 通过；`pnpm test -- --run` 179 passed / 22 files；`pnpm run build` 通过；`git diff --check` 通过。无后端/迁移改动。

## 2026-12-18 后端大模块拆分（模块瘦身，无行为变化）

- 从 `api/v1/exams.py`（52,356 B）拆出三个 service：
  - `services/exam_composition.py`（13.4 KB）：组卷规则（总分/库存校验、`_auto_compose_counts` 自动组卷数量搜索）、组卷预览凭证签发/校验、`_resolve_exam_sections`。
  - `services/exam_content.py`（6.1 KB）：`_select_exam_questions`、`_snapshot_question`、`_session_out`、`_session_question_ids`。
  - `services/exam_results.py`（5.3 KB）：`_attempt_result_from_record`、`_ensure_exam_visible`、`_attempt_display_names`、`_compute_exam_rankings`。
  - `api/v1/exams.py` 52,356 → 30,049 B（-43%）；原私有辅助函数名经 import 保留，测试与其它模块的调用不变。
- 从 `api/v1/questions.py`（36,458 B）拆出 `services/question_import.py`（17.9 KB）：文件解析、字段归一化、行级校验、答案/选项校验、XLSX 预览（含 `VALID_TYPES` / `TYPE_ALIASES`）。
  - `api/v1/questions.py` 36,458 → 19,571 B（-46%）；`practice_sessions.py` 改从新 service import。
- `core/security.py`（7.6 KB）不动：职责聚焦、处于认证依赖链上，不属于体积热点。
- 无行为变化：接口、Schema、迁移 head 均未改。
- 门禁：`compileall app` 通过；`ruff check app tests ../scripts` 通过；pytest **893 passed / 135 skipped / 462 subtests**；unittest **1024 OK (133 skipped)**。

## 2026-12-18 外部评审回应（路线图，无代码改动）

- 新增 [requirements/ExternalReview20261218.md](./requirements/ExternalReview20261218.md)：对外部静态评审做事实核对（E2E 只有 2 条 smoke、exams.py 52KB / questions.py 36KB 等属实），确认 P0→P3 排序与 XZS / SurveyKing 借鉴清单。无代码改动。

## 2026-12-18 实机反馈三项 UI 修复（Q162）

- **首页色块收敛**：`Home.vue` 统计卡去掉多色图标底块（统一中性图标底 `--el-fill-color-light`）与白色卡片底/边框/阴影，只留数字与标签。
- **AI 审核候选列表可直接删除**：列表行新增「删除」按钮（`DELETE /ai-review/proposals/{id}`，仅 pending；确认后刷新），此前只在详情弹窗可删。补列表删除组件回归 2 项。
- **自由练习配置页布局**：`PracticeConfig.vue` 改为 960px 两列网格（基础设置 / 专项过滤）；题目数量滑块自适应、计数标签可换行——大数字量不再被卡片裁切，页面不再被单列拉长。
- 门禁：`pnpm run type-check` 通过；`pnpm test -- --run` 179 passed / 22 files；`git diff --check` 通过。无后端与迁移改动。

## 2026-12-17 文档刷新：README 重写 + 系统更新日志 + 重出包

- **README 重写为成熟项目主页**：新增目录、项目简介、功能特性、系统架构、技术栈、快速开始、
  质量门禁、部署与升级入口、项目结构、文档导航与参与贡献，补齐 CI / 许可证信息；
  原「离线部署与迁移」长章节拆分到 [DEPLOYMENT.md](./DEPLOYMENT.md)（内容无损，README 只留简介与入口）。
- **新增 [LICENSE](../LICENSE)**（MIT）。
- **系统内更新日志**：`frontend/src/data/changelog.ts` 顶部新增 `2026.12.17`（AI 题库助手与全新界面）
  与 `2026.10.13`（解析来源标记与题目查看）两条记录；`/changelog` 页「当前版本」随之更新。
- **重出包**：在最新主线（迁移 head `047`）上按 POSIX 车道重新导出内网迁移升级包并做包级演练。
  包身份以 `migration_package/manifest.json` 为准；升级卡 §0 已由出包脚本自动同步。
- **门禁**：`pnpm run type-check` 通过；前端 Vitest 通过；`git diff --check` 通过。

## 2026-12-16 CI action 升级（Node24）与 Python 3.14 评估

- GitHub Actions 的 action 升级到 Node24 版本：`actions/checkout@v7.0.1`、`actions/setup-node@v7.2.0`、
  `astral-sh/setup-uv@v10.4.2`、`pnpm/action-setup@v6.1.1`（均为 2026-12 最新 release）；消除 Node20 deprecated warning（CI 全绿、无 annotation）。
- **Python 3.14 暂不升级**：当前 `pydantic-core 2.27.1`（pydantic 2.10.3）无 cp314 wheel 且源码构建失败
  （GitHub ubuntu-latest 3.14 已复现）；`psycopg2-binary 2.9.10` 也无 cp314 wheel（需源码编译 libpq）。
  升级到 3.14 需同步：`pydantic>=2.12`（pydantic-core≥2.41）、`psycopg2-binary>=2.9.11`、Docker 基础镜像
  `python:3.14-slim-trixie`、`uv lock` 重锁、`.python-version`/`UV_PYTHON` 改 3.14、ruff target py314，
  并做全量测试与真机验证。当前 Docker/CI 均固定 3.13。

## 2026-12-16 实机反馈集中修复（Q161）

- 练习模式：`待查` 按钮 + 导航筛选联动；修复横向滚动条、选项换行截断、暗色解析对比度。
- AI 审核：单条完成后自动打开下一条待审；新增「接受全部待审」（跨页分批）、单条删除、MCP `withdraw_audit_proposal`。
- 错题重练按 `bank_id` 过滤（前后端）；题目去重支持 `type/tag/search`；学情分析易错题库支持按题型 `thresholds`。
- 本轮不包含 `.doc` 导入（用户决定保留 `.pdf/.docx`）。
- 本地门禁：后端 883 passed / 135 skipped / 462 subtests；前端 type-check + 138 vitest + build。

## 2026-12-16 CI 托管切换（GitHub Actions 运行，Gitea 仅托管）

- CI 由 **GitHub Actions** 运行：`https://github.com/AsterZ99/ExamPracticeSystem/actions`；workflow 仍为 `.github/workflows/quality-gates.yml`。
- Gitea 仓库已设置 `has_actions=false`：**只做仓库托管，不再运行 Actions**（禁用前已触发的 run 已取消）。
- GitHub `ubuntu-latest` 默认 Python 3.14 与 `pydantic-core 2.27.1`（pyo3 0.22.6）不兼容；通过 `backend/.python-version=3.13` 固定 uv 使用的 Python 版本（不改 workflow 文件）。
- 远端：`origin`=Gitea（托管）、`github`=GitHub（CI）——提交后需手工 push 这两个；`gitee`=Gitee（已设自动同步，**不手工 push**，本地 push URL 已禁用防误推）。

---

## 2026-10-23 2de2705 整改独立复核（最新）

独立复核 `2de2705`，本地与远端 feature 一致。AI 真库全量 **909 passed / 23 skipped / 266 subtests**，发布链 **70 passed / 8 skipped / 54 subtests**；Ruff、compileall、type-check、bash 语法与唯一 head 044 通过。八类真实 Compose 配置分别执行 exporter/runner，共 16 个正向场景通过；实际渲染与 manifest 不同会在停机前拒绝。**Q142 配置解析与数据库身份绑定 P1 按本轮范围关闭。**

新增 **Q143 / P2**：`release.sh` 的渲染管道末尾 `|| true` 会吞掉非零退出码；故障注入“真实配置 JSON + 强制退出 17”时，exporter 正确拒绝，runner 却继续停机/数据库/开放前端命令序列并返回 0。未观测到真实 Compose 自然产生该组合，未实际切流；不提升为新 P1。建议先独立检查渲染退出码，再解析 JSON，并补拒绝用例。

可继续独立预发布、准备候选；**真实数据上线测试与生产切流仍未放行，也未批准主线合并**。先补 Q143，再冻结/重出 v2 真包并完成无预装目标环境的 vector/迁移/用户保留与恢复，以及当前候选浏览器、容量、Q132 监控、灰度和签字。PowerShell 与真包未实跑；CI #51 全绿来自所有者。本轮未触碰生产或 Q131 旧库，未提交、推送、合并、部署。 详见 [报告](requirements/AiFoundationFixVerification2de2705_20261023.md)、进度 §3.85。本轮仅文档更新。

## 2026-10-23 1948006 整改独立复核（历史）

独立复核 `1948006`，fetch 后本地/远端 feature 一致。AI 真库全量 **905 passed / 23 skipped / 266 subtests**，发布测试 **66 passed / 8 skipped / 54 subtests**，Ruff、compileall、type-check、bash 语法、唯一 head 044 通过。Q141 多选幂等和 9 个独立审批服务链场景通过（单选 3、多选 6），真实改答案无引用拒绝且零写入，按指定范围关闭。Q142 原四拒绝分支及普通 `.env` 出包路径通过。

**Q142 仍有 P1 配置解析缺口，暂不整体关闭**：POSIX 脚本只匹配 `^POSTGRES_IMAGE=`，合法 `.env` 的等号空白、前导空白、export 前缀会被忽略；真实仓库 Compose 取 custom 镜像，exporter/runner 却按缺省导出并对账通过。空进程变量也会与 Compose 覆盖语义不同。真实 Compose 渲染 + 隔离命令序列已复现；不是实际生产上线故障。

**可继续独立预发布测试，仍不放行合入主线作为真实数据上线测试候选。** 先从最终 Compose 渲染取 db.image 并保留身份拒绝保护，再冻结/重出 v2 真包，补目标机终验、真实副本升级恢复、核心浏览器、容量、Q132 监控、灰度与签字。PowerShell 与真实包未实跑；CI #50 全绿来自所有者，未独立读取全日志；未触碰生产或 Q131 旧库，未提交、推送、合并或部署。 详见 [报告](requirements/AiFoundationFixVerification1948006_20261023.md)、进度 §3.84。本轮仅文档更新。

## 2026-10-23 上线测试准入检核（f220685 历史）

独立复核 `f220685`（fetch 后本地/远端 feature 一致）。后端 AI 真库全量 **894 passed / 23 skipped / 266 subtests**，发布链 **62 passed / 8 skipped / 54 subtests**，Ruff、compileall、前端 type-check、bash 语法和唯一 head 044 检查通过。Q139 单选三审批路径均保留 A 且判对；Q140 Schema v2/三镜像导出加载指定路径已落实。

新增 **Q141/Q142（P1）**：多选 JSON 答案仍按字母键解析，审批重复规范化，真库普通/批量接受写错选项，编辑后接受可零引用将正确 A/B 改为 B/C；数据库镜像只绑定包，出包不解析 `.env`、两平台 runner 不核数据库引用/ID，实际 Compose 可运行另一镜像。

**暂不放行合入主线作为上线测试候选或真实数据切流；可继续独立预发布整改和验收。** 先修 Q141/Q142，再冻结候选、重出真实离线包并补副本升级/恢复、核心浏览器链、容量、监控、灰度和签字。CI #49 为所有者报告，未独立读取完整日志；PowerShell/真实包终验仍未完成。未触碰生产与 Q131 旧库，未提交、推送、合并或部署。 详见 [本轮检核报告](./requirements/AiFoundationPreReleaseReview20261023.md)、进度 §3.82。本轮仅文档更新。

## 2026-10-22 Q139 正式答案规范化幂等（审批不再改错答案）

> 来源：主线准入整改复核（[报告](requirements/AiFoundationMainlineFixReview20261022.md)）。分支
> `feature/ai-foundation`，无新迁移（head 保持 `044`）。

- **原文优先且幂等**：`ai_audit._formal_answer()` 先按选项原文匹配（忽略大小写/空白），匹配失败才按
  字母键解析 —— 选项正文本身是 `A`/`B`/`C` 时不会被再当成位置键。规范化结果再喂回自身保持不变。
- **保留 dict 原键**：新增 `_option_items()`，dict 选项转 list 时保留原始键（非 A 起始、不连续键也按
  原键映射答案），不再先拍平再按新下标解释。
- **只转换一次**：`formal_choice_payload()` 不再 `formalize_after` + `_formal_answer` 连转两次；
  `decide_proposal()` 在证据差异、引用主题、规则复核和实际写入**之前**先算出唯一最终载荷，后续全部
  使用它；批量模式下规范化失败折算为单项失败。预览、暂存、审批写入由此一致。
- **用例**：新增 6 项（乱序字母正文幂等、无引用 no-op 普通接受、accept_edited、批量接受、真正改答案
  无引用必须拒绝、dict 非连续键映射）；真库 11 项复核（普通/编辑后/批量 + `is_correct_answer` +
  零写入）全 PASS。
- **门禁（实测）**：默认 `pytest -q` **782 passed / 135 skipped / 221 subtests**（含 Q140 新增 7 项）；
  AI 真库车道见 §3.81；`ruff` / `compileall` 通过；`alembic heads` 唯一 `044 (head)`。

## 2026-11-26 出包构建：frontend 镜像改用 npm 安装固定版本 pnpm

- **现象**：重新出包时 `docker compose build` 在 frontend 的
  `RUN corepack enable && corepack prepare pnpm@10.15.1 --activate` 失败：
  `Internal Error: Error when performing the request to https://registry.npmjs.org/pnpm/-/pnpm-10.15.1.tgz`。
  同一网络下容器内 `wget` 该 URL 正常、`npm install -g pnpm@10.15.1` 正常——只是 corepack 的
  fetch 网络栈在受限环境不可用。
- **修复**：`frontend/Dockerfile` 改为 `npm install -g pnpm@10.15.1 --registry="${NPM_REGISTRY}"`，
  `ARG NPM_REGISTRY` 默认 `https://registry.npmmirror.com`（可用 `--build-arg` 覆盖）。版本仍钉死
  为 `10.15.1`，可复现性不变；后续 `pnpm install --frozen-lockfile` 仍按 `.npmrc` 镜像与锁文件执行。
- 不影响 CI（CI 的 frontend job 用宿主 pnpm，不构建 Docker 镜像）；仅影响出包构建。

## 2026-11-26 依赖升级（CVE 修复）

- 后端（`53cd5fd`）：`pypdf 6.21.1 → 6.21.4`、`filelock 3.32.6 → 4.3.1`（仅开发依赖）、
  `msgpack 1.2.2 → 1.2.4`；`pip-audit --strict` 恢复干净。
- 前端（`7a309e8`）：`follow-redirects 1.16.1 → 1.16.3`（修复 high CVE）。
- 说明：lock 文件变更仅包含上述包及其传递依赖，无夹带。

**容器名说明**：下文故障排查记录里的 `exampracticesystem-backend-1` 等以默认 Compose 项目名为例；
实际名称请用 `docker compose ps -q` 获取，避免项目名不同导致命令失效。

## 2026-12-10 uv 离线补齐（应用/worker/release-check）+ 卡面校验接入出包

- `backend/Dockerfile` 增加 `ENV UV_NO_SYNC=1`：同一镜像的 backend CMD / worker / release-check
  默认 `uv run` 不 sync，离线目标机不再尝试联网解析 dev 依赖（此前只改了 release.sh 等发布脚本）。
- compose backend/worker 亦显式 `UV_NO_SYNC: "1"`（保险，release-check 继承镜像 ENV）。
- 新增 `scripts/update_upgrade_card_manifest.py`：出包生成 manifest 后把升级卡 §0 同步为实际身份；
  `export-images.sh` 末尾调用 update + `verify_upgrade_card_manifest.py`（fail-stop），杜绝卡面漂移。
- `verify_upgrade_card_manifest.py` 选卡改为按 mtime 最新（避免字典序在 014to100/014to99 时选错）。

## 2026-12-14 统计优化复核修复（Q159 P1/P2）

- facts 判据抽 `statistics_facts.answer_facts_ready`，四处读路径统一回退 legacy。
- `list_questions` 分页补 `order_by(Question.id)`；`.env.example` 同步 TTL/wait/enqueue 新默认。
- 删题/去重失效前缀补 `users/dashboard`；`user_ids=[]` 改为 no-op。
- 升级卡注明：全局面板（学情/排行榜/管理员）改善依赖开 READS。

## 2026-12-14 单选答案含分隔符的前端显示修复

- `utils/answers.ts`：`answerValues(answer, options?)` 整串原文优先（整串等于某选项文本时不按
  `，/、/,` 拆分）；`formatAnswerLines` 及 `QuestionReviewDialog`、`Questions.vue` 调用处传 `options`。
- 修复背题/详情页「正确答案」被截断、正确选项匹配失效；多选分隔解析不变；补 4 条 vitest。

## 2026-12-14 统计面板性能优化（Q159，046 基线）

- 缓存失效收窄（WP-1）：考试过期清扫按被结算 `user_ids`、交卷/错题按 `user_id`、题目/题库按
  `prefixes`；TTL 15→60s、wait 5→15s、enqueue 0.2→2s；Home 轮询 5s→30s。
- 列表真分页（WP-3）：`/questions` 无答案过滤时 `count()+offset/limit`；`/questions/practice`
  顺序/随机改 SQL 排序+limit。
- facts 运行时保护（WP-5）：`READS=true` 但 `answer_facts` 为空时回退 legacy 并记 error。
- 未做：`load_only`（收益有限）、考试按 attempt bank 下推（破坏 item-bank parity）、047 迁移（不需要）。
- 口径澄清：代码/compose 默认 `STATISTICS_FACT_WRITES=false`；文档旧句「生产保持 writes=true」
  为历史口径，线上实际值以运维 `.env` 为准。

## 2026-12-10 发布链 uv 离线修复

- 目标机/容器内发布链（`release.sh`/`release.ps1`、`release_check.py`、`onsite_014_copy_drill.sh`、
  `verify_probe_zero_change.sh`、`verify_release_image.py` 文档）的 `uv run` 改为 **`uv run --no-sync`**：
  镜像 `.venv` 已由 `uv sync --frozen --no-dev` 构建，离线无需再解析/同步（尤其 dev 依赖）。
- CI 的 `uv run --directory backend` 改为 **`uv run --frozen --directory backend`**（用锁定版本、不更新锁）。
- 真实验证：`docker run --network none <backend> uv run --no-sync python -c 'import fastapi,alembic,sqlalchemy'` → ok。
- `database_image_id` 由 `export-images.sh` 用 `docker image inspect` 生成（非硬编码），当前 manifest 与实际镜像一致。

## 2026-12-10 审核编辑 P1/P2 修复（Q153 复核）

- 前端编辑预填：容器字段 null→`[]`，只提交**实际改动**字段（避免 NULL→'' 的 JSON 解析失败与假证据变更）。
- `_apply_to_question`：judge 用 `normalize_judge` 归一化；`explanation_origin` 仅在解析实际改变时标 `ai`。
- 迁移 `046`：`ai_proposal_items.applied_payload` 记录最终应用载荷（含人工编辑）；`decide_proposal` 写入。
- 审核详情「rule_issues」标题澄清为「当前题目已有的规则问题（与本候选无关）」。

## 2026-12-10 审核页问题分类与直接编辑题目（Q153）

- `get_proposal` 详情新增 `rule_issues`（当前题目的自动校验问题 code/field/message）。
- 审核页详情新增「自动校验发现的问题」表格；「编辑后接受」列出全部可编辑字段
  （content/options/answer/explanation/tags），候选无建议字段时以当前题目值为初值，可直接改题保存。
- 证据字段改动仍按 `_changed_evidence_fields` 要求 citation（不绕过）。

## 2026-12-10 规则校验器单选误报与判断题口径修复（Q152）

- `ai_audit` 单选分支先整串原文匹配选项文本，再回退字母键/拆分；`ANSWER_NOT_IN_OPTIONS` 的 message
  不再嵌 `keys`（避免改 options 被误判为新问题而阻断提交）。
- `_changed_evidence_fields` 对 `judge` 用 `normalize_judge` 同义比较（`对`≈`正确`，不算证据变更）。
- MCP 工具描述：判断题填 `正确`/`错误`（也接受 `对`/`错`）；多选分隔符补 `,`/`，`/`、`。

## 2026-12-07 仓库历史重写通告（团队必读）

2026-12-07 因误提交 245 MB 离线包（`exam-upgrade-7ef5cc1.tar.gz`），已用 `git filter-branch`
重写历史并清理对象（本地 2.87 MiB；随后仓库被删除重建，Gitea `size` 247 MB → 3.5 MB）。

**所有协作者必须**：

```bash
git fetch --force --prune
git reset --hard origin/feature/ai-foundation   # 或直接重新 clone
```

**旧 clone 不得直接 push**：旧历史仍含该 blob，一旦推送会把它带回远端并造成分叉。
CI runner / Windows 旧快照 / 构建机缓存同样需要重新同步。

## 2026-12-07 上线测试（044）问题修复

- **MCP 接入**：`nginx.conf` 增加 `location = /mcp` 转发；管理页「连接方式」卡片；新增
  `docs/McpClientGuide.md`。令牌复制改为 `utils/clipboard.ts` 降级（HTTP 内网可用），明文用只读输入框。
- **令牌删除**：新增 `DELETE /mcp-tokens/{id}/purge`（仅已撤销/已过期，仍可用 409）。
- **scope**：UI 放开 `questions:read`/`proposals:write`；审核运行类工具（start/status/finish）提到 level 2。
- **统计性能**：迁移 `045` 加 6 组索引（PG CONCURRENTLY）；`user_id_snapshot` 单列查询替代 OR；
  统计缓存按用户细粒度失效（练习提交不清空他人看板）；`max_entries=1024`、`max_concurrent=8`。
- 待办（P2，登记 Q151）：legacy 作用域下推、load_only、错题本下推、题目列表分页、/about 降频。

## 2026-11-30 审计补充修复（恢复轮询/备份复用/认证 503）

- **恢复后轮询 401**：恢复的备份可能来自旧版本，其中管理员账号/令牌版本与当前不一致，轮询会 401。
  前端 `http.ts` 对 `/admin/database/restore/` 的 401 **不刷新令牌、不跳登录**，恢复页提示
  「恢复可能已完成，但登录状态已失效，请重新登录后刷新」；恢复本身不受影响。
- **迁移前备份复用取舍**：`AUTO_BACKUP_REUSE`（默认 true）在同一 from→to 已有完整 pre-migration
  备份时复用，避免迁移失败重启循环反复全量 dump。代价：若上次失败后有人手工改过数据，回退点不含
  这些改动；需要每次取新快照时置 false（启动日志会 warning 提示）。
- **认证查库错误的 503 区分**：仅**维护模式**下返回 503（让恢复轮询继续）；非维护模式的数据库错误
  记录完整堆栈并按 500 抛出，不再伪装成“暂不可用”。

## 2026-11-29 运维：可用性探针与宿主重启恢复（Q132）

- 新增 `scripts/health_watch.sh`：cron 定时探测**未鉴权的**后端 `/health`（进程级存活）与前端首页，
  连续 `HEALTH_FAIL_THRESHOLD`（正整数，默认 3）次失败写 `ALERT` 日志并以退出码 2 结束；恢复时写
  `RECOVERED`。ALERT 去重（长时间故障只写一次），日志超 5MiB 轮转为 `.1`；状态目录不可写或阈值非法
  时直接报错（64/65），不静默降级。**仅本地日志，无 webhook**；外部工具（Uptime Kuma 等）可读日志或独立探测。
  cron 示例：`*/2 * * * * HEALTH_STATE_DIR=/var/log/exam-health /opt/exam-practice-system/scripts/health_watch.sh`
  注意：**不要**用 `/api/v1/about/health`（挂 require_admin，未带令牌恒 401）；`/health` 只证明进程存活，
  不覆盖数据库/业务可用性；维护模式（数据库恢复）期间业务接口按设计返回 503，探针会判失败，属预期。
- 探针必须从容器或**外部节点**发起；宿主 `curl` 局域网 IP 在 WSL mirrored 网络下会收到伪 RST（Q132），
  不可作为可达性判据。
- **宿主重启后标准恢复**：`docker compose ps` 检查三容器是否 `Up`；若出现 `Restarting` 或容器未挂网络，
  执行 `docker compose up -d --force-recreate backend frontend`（db 与卷不动），必要时
  `docker network connect --alias backend|frontend <project>_default <container>`。
- Dockerfile 基础镜像钉为 `python:3.13-slim-trixie`，与 PGDG `trixie` 源一致（此前 `python:3.13-slim`
  会随上游漂移到别的发行版导致 apt 源 404）。

## 2026-11-27 审计复审修复（Q148 P1 + 后台清扫 + A2 契约）

- **pre-restore 备份失败不再锁死系统**：数据库在 `restore_backup` 之前未被改动时，任何失败都退出维护模式、
  清除恢复标记，并提示「恢复未开始：未改动数据库」。
- **后台考试过期清扫在恢复期间暂停**：`expire_loop` 每轮先检查维护模式，避免与 `psql` 的 DDL 争锁。
- **AI worker 任务之间也检查恢复标记**：`ai_jobs.run_worker` 新增 `should_stop` 回调，长任务跑完后不再领取新任务。
- **A2 契约化**：缺 `event_id` 的练习记录返回 400（`EVENT_ID_REQUIRED`），不再用派生键猜测幂等。
- **其它**：恢复标记写入后 `fsync`；`protect_ids` 先 `strip`；SQL 侧判断题答案先去掉 `\r\n` 再 `trim`（与 Python `strip()` 对称）；
  `ExamDetail.vue` 导航器未作答不再算 `wrong`；删除无用的 `_timestamp()`。

## 2026-11-27 数据库升级与页面化恢复（Q147）

- **启动前自动备份**：`app/main.py` 的 lifespan 改为 `_prepare_database_on_startup()`。空库直接迁移；
  已是 head 跳过；**落后于 head 时先用 `pg_dump` 备份**（plain SQL，校验非空+完成标记+磁盘空间），
  成功后才 `alembic upgrade head`；备份失败 `fail-stop`（不迁移、启动失败）。
  开关 `AUTO_BACKUP_BEFORE_MIGRATION`、保留 `DB_BACKUP_KEEP`（默认 5）。sqlite 环境跳过。
- **备份卷与镜像**：compose 新增 `db_backups` 卷并挂到 backend（`DB_BACKUP_DIR` 默认
  `/data/db_backups`）；`backend/Dockerfile` 安装 `postgresql-client`（17.12，可 dump/restore PG16）。
- **管理页面** `/admin/database`：状态（当前/目标版本、是否需升级、维护模式）、备份列表（来源/版本/
  完整性）、一键恢复（确认词「恢复」+ 真实阶段进度轮询）。
- **恢复编排**：pre-restore 备份 → 维护模式（白名单外 503）→ dispose 连接池 → psql 回放 →
  自动 `alembic upgrade head` → 校验 → 退出维护；失败自动回退 pre-restore，双失败保持维护模式。
- **API**：`/api/v1/admin/database/{status,backups,restore,restore/{task_id}}`，均需管理员。
- **边界**：换 pgvector db 镜像仍需命令行一次（032 依赖）；恢复=数据回退+自动重迁，不用于降级程序版本。
- **实测踩坑（已修）**：① `pg_dump` 必须为 **16**（17 的 dump 含 PG17 专属 `SET transaction_timeout`，
  回放 16 服务端报 `unrecognized configuration parameter`），Dockerfile 从 PGDG 装 `postgresql-client-16`；
  ② 恢复前必须 `DROP SCHEMA public CASCADE; CREATE SCHEMA public` —— `--clean` 只删旧 dump 内对象，
  新版本新增表的 FK 会阻塞旧版 DROP。
- 测试：`tests/test_admin_database.py` 21 项；后端 841 passed；前端 type-check/build/vitest 通过。

## 2026-11-26 统计/数据口径审计修复（A1-A3/A5-A8）

- 审计方式：静态阅读 + 用 `scripts/verify_answer_facts.py` 在临时隔离库跑 parity 矩阵，主路径两套实现 0 差异；问题集中在边界与写入路径。
- **A1** 统一判断题归一化 `answers.normalize_judge()`（正确/对/√/✓/✔/T/TRUE/是/Y/YES/1 …），判分/导入/题目筛选/练习筛选四处复用。
- **A2** 练习提交缺 `event_id` 时派生确定性幂等键（`auto-<sha256>`），消除重复写入 / 重复 `wrong_count` / 重复分母。
- **A3** 管理看板活跃榜跳过无已答项记录（白卷不进 activity）。
- **A5** `attempts.py` 详情 `total` 兜底改用 `sum(max_score)`（与 `exams.py` 一致）。
- **A6** `users.py` `score_history` 对 NULL 时间戳加保护，避免 500。
- **A7** 练习 `total_count` 只计有答案项（与 `answer_present` 一致）。
- **A8** `AttemptDetail.vue` 未作答显示中性「未作答」，不再标红为「错误」。
- 回归：`tests/test_answers.py::JudgeAnswerNormalizationTests`、`tests/test_statistics_regressions.py`。
- **A4** 个人看板"错题数"改为"当前待复习错题"= `Wrong` 表 `mastered=false` 且题目存在的 distinct 题数，
  与错题本 / 可重练同源；legacy 与 facts 两版统一走新增 `users._pending_wrong_counts()`，parity 0 差异。
- B1/B2/B4 已修、B5 排序已修、B3 以门禁约束，见 `FutureImprovements.md` Q146。
- 门禁：后端 **813 passed / 135 skipped / 433 subtests**、`ruff`/`compileall` 通过；前端 `type-check` 通过、`vitest 129 passed`。

## 2026-11-26 统计口径 B 类（切 facts 读前 parity）修复

- **B1** `build_answer_facts`：item 的 `bank_id`/`bank_name` 显式为 `None` 时回退事件级 bank；backfill
  `_attempt_facts` 传 `bank_id_snapshot`，`_practice_facts` 按 legacy 顺序（live `bank_id` 优先）。
- **B2** `statistics_facts`：考试数只在「无 Attempt 行的孤儿 fact」时按题目 bank 兜底（`NOT EXISTS Attempt`），
  有 Attempt 行按 attempt 级归属，消除跨库组卷误算。
- **B4** `build_answer_facts` 缺 `correct` 时用 `history.item_correct` 重判（与 backfill 一致）。
- **B5** facts 版 `banks` 按 `(sort_order, bank_id)` 排序与 legacy 对齐；其余边界（无题库白卷卡/缺 type/20 题库上限）文档化。
- **B3** 以发布门禁处理：开启 facts 读前须 100% 回填 + `verify_answer_facts` 0 差异。
- 回归：`test_answer_facts` B1/B4、`test_statistics_regressions` B2；parity match 0 差异。

## 2026-11-26 CI 前端 e2e 端口稳定性修复

- **现象**：Gitea run #59/#60 的 `frontend → Browser regression tests` 连续失败，
  报 `Timed out waiting 120000ms from config.webServer`。
- **根因**：`playwright.config.ts` 的 webServer 用 `vite preview --port ${port}`，**未加 `--strictPort`**。
  端口被占用时 vite 会静默改用下一个端口（如 4174→4175），而 Playwright 仍探测原端口 → 必然 120s 超时；
  超时后残留的 preview 进程还会占用端口，导致后续 run 连锁失败。
- **修复**：webServer command 增加 `--strictPort`（端口冲突立即失败而非静默漂移）；
  CI 的 `E2E_PORT` 从 `4174` 改为冷门端口 `5317`（宿主大量 4xxxx 临时端口易碰撞）。
  本地验证：`vite preview --port 5317 --strictPort` 启动后 2 秒内 HTTP 200 可探测。
- 说明：本地 Playwright 浏览器缺系统库时会出现 `exitCode=127`，那是本机依赖问题；
  CI 有独立的 “Install Playwright browsers” 步骤，不受影响。

## 2026-11-26 Q145：发布入口支持 `--expect-revision`（默认 014）

- `release.sh` / `release.ps1` 新增 `--expect-revision` / `-ExpectRevision`，默认 `014`，
  透传给 `release_check --phase database`；与库内实际版本不一致时仍由 precheck 拒绝
  （未放宽校验，只是允许显式声明真实起点）。
- `release.sh` 对起点做字符白名单校验（`^[0-9A-Za-z_.]+$`），可疑输入启动前 `exit 2`。
- 用例：两平台静态 pin + 动态透传（`030` / 默认 `014` / 可疑输入停机前拒绝）共 4 项。
- 门禁：`test_release_runner.py` **76 passed / 8 skipped / 56 subtests**；默认 `pytest -q`
  **803 passed / 135 skipped / 223 subtests**；`ruff` / `compileall` 通过。
- 线路图 §9.2「已知边界 1」解除：本机 `030` 实例可用 `--expect-revision 030` 走同一车道。

## 2026-11-26 运维事故处置：Docker daemon 重启后容器脱离 Compose 网络

**症状**：`docker ps` 显示 backend/frontend 长期 `Restarting`，日志分别是
`could not translate host name "db"`（backend）与 `host not found in upstream "backend"`（frontend）；
db 容器正常。`docker inspect ... .NetworkSettings.Networks` 为空，说明容器**没有加入**
`<project>_default` 网络。

**根因**：宿主机 Docker daemon 重启（本例 11-24 23:46）后，部分容器未重新挂到 Compose 网络。
仅 `docker network connect <net> <容器>` **还不够** —— Compose 内互相解析靠 **service 别名**
（`db` / `backend` / `frontend`），手动 connect 不会带别名，必须 `--alias`。

**处置（最小侵入：不重建容器、不换镜像、不动数据卷）**：

```bash
cd <项目目录>
for c in exampracticesystem-backend-1 exampracticesystem-frontend-1; do
  docker stop "$c" || true
  docker network disconnect exampracticesystem_default "$c" 2>/dev/null || true
done
docker network connect --alias backend  exampracticesystem_default exampracticesystem-backend-1
docker network connect --alias frontend exampracticesystem_default exampracticesystem-frontend-1
docker start exampracticesystem-backend-1 exampracticesystem-frontend-1
```

**验证**：`docker exec exampracticesystem-frontend-1 getent hosts backend` 能解析到 IP；
`curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:<前端端口>/` 为 `200`；
`.../api/v1/about/health` 为 `401`（未认证，属正常）。

**注意**：不要用 `docker compose up -d --force-recreate backend frontend` 应急——当前
`latest` tag 可能已指向更新的镜像，重建会把实例换到新代码并要求更高 Alembic 版本。
确需重建时先确认 `docker image inspect` 的 ID 与库版本匹配。也**禁止** `down -v` / 删卷。

**预防**：daemon 重启后先 `docker compose ps` 检查状态；或重启后执行一次
`docker compose up -d --no-build --no-deps --force-recreate backend frontend`（镜像 tag 与库版本一致时；必须带 `--force-recreate`，否则脱离网络的容器可能被当作 up-to-date 而不重建）。

## 2026-10-23 内网升级实操线路图（014 → 044）

- 新增 [docs/runbooks/IntranetUpgradeRunbook20261023.md](runbooks/IntranetUpgradeRunbook20261023.md)：面向已有内网实例的
  完整升级线路图（包校验 → 旧镜像保全 → load → 手工备份与恢复演练 → db 容器换 pgvector 镜像并保留 pgdata 卷
  → `release.sh` 全流程 → 验收 → 回滚预案），含八条数据库安全铁律、失败处置矩阵与可直接复制的命令序列。
- 线路图明确记录两条硬约束：① `release_check` 起点预检默认只接受 `014`，而 `release.sh` 目前不转发
  `--expect-revision`（非 014 实例不能直接套用，已登记 Q145）；② 真实线上 014 副本升级/恢复演练仍待执行。
- 目标机只 `docker load` 包内 tar，**禁止 build/pull**；`release.sh` 会核对 backend/frontend/database
  三个镜像身份，并在迁移失败时拒绝启动应用。
- 新增 [scripts/onsite_014_copy_drill.sh](../scripts/onsite_014_copy_drill.sh) 对应的**线上原地副本演练**（线路图 §3.5）：
  只读 `pg_dump` 到本机临时目录 → 灌进独立临时容器 → 跑 `release_check --phase database`（起点→head 全套
  预检/回填/对账）→ 行数与版本核对 → 同一副本恢复到起点（回滚可行性）→ 清理临时容器/网络/副本。
  **生产数据不出机**，报告只含版本/计数/镜像 ID，可外发评审；已在本机 `030` 实例实跑通过。

## 2026-10-23 Q143 发布渲染失败码不再被吞掉

> 来源：[2de2705 整改独立复核](requirements/AiFoundationFixVerification2de2705_20261023.md) §3。
> 分支 `feature/ai-foundation`，无新迁移（head 保持 `044`）。

- `release.sh` 原先把 `docker compose config` 与 Python 解析放在同一条管道后 `|| true`，
  Compose 先输出完整 JSON 再以非零退出时会被当成成功。现改为：先独立捕获渲染输出并显式检查
  退出码（失败 `exit 3`），成功后单独解析 `services.db.image`，解析失败/为空同样拒绝。
- `export-images.sh` 原本已是「先捕获、再解析」结构，本次只补回归用例确认行为一致。
- 用例新增 2 条（runner + exporter 各一条「完整 JSON + 渲染 rc 17」），断言未停机/备份、
  未进入数据库阶段、未执行 `docker save`。
- 门禁（实测）：发布链 **72 passed / 8 skipped / 54 subtests**；默认 `pytest -q` **799 passed /
  135 skipped / 221 subtests**；AI 真库 **911 passed / 23 skipped / 266 subtests**；`ruff` /
  `compileall` 通过；`alembic heads` 唯一 `044 (head)`。

## 2026-10-23 上线测试准入复核整改：Q141 多选答案幂等 + Q142 数据库镜像贯穿发布

> 来源：[上线测试准入检核](requirements/AiFoundationPreReleaseReview20261023.md)。分支 `feature/ai-foundation`，
> 无新迁移（head 保持 `044`）。

- **Q141 多选规范化**：新增 `_multiple_tokens()`，多选答案按 JSON 数组 / 逗号顿号 / 整串正文拆条，
  逐项**原文优先**（忽略大小写与空白），只有整条既不是正文也不是分隔文本时才把纯字母串展开成键
  序列；去重后按正式 JSON 输出。`["A","B"]` 在 `options=["B","C","D","A"]` 下连续规范化保持
  不变；`AC` 字母输入、`F=ma，W=Fs` 分隔文本、dict 非连续键 `BD` 均按预期映射。审批仍在
  `decide_proposal` 先算唯一载荷，写入阶段只做幂等复核。
- **Q142-A 出包配置源**：`export-images.sh` / `.ps1` 不再手写解析 `.env`，直接读取最终 Compose
  渲染的 `services.db.image`（`docker compose config --format json`）；空白、`export` 前缀、引号、
  插值、空进程覆盖与 override 文件全部交给 Compose，渲染失败即拒绝出包。
- **Q142-B 发布入口**：`release.sh` / `.ps1` 读取 `database_image` / `database_image_id`，在停机
  备份之前核对**目标机最终 Compose 渲染**的 `services.db.image`、镜像已加载、已加载 ID、运行中
  db 容器真实 ID；任一不符即拒绝，并给出 `docker compose up -d --force-recreate db`（保留 pgdata 卷）
  的显式升级指令。
- **用例**：新增 7 项多选契约用例 + 6 条发布/出包动态用例（缺镜像、ID 不符、Compose 漂移、运行容器
  仍旧镜像均在停机前失败；带空白 `.env` 与空进程覆盖均跟随 Compose 渲染），静态 pin 改为断言两平台
  必须调用 `docker compose config`。
- **门禁（实测）**：默认 `pytest -q` **797 passed / 135 skipped / 221 subtests**；AI 真库
  **909 passed / 23 skipped / 266 subtests**；`test_release_runner.py` **70 passed / 8 skipped /
  54 subtests**；真库多选复核 9/9；`ruff` / `compileall` 通过；
  `alembic heads` 唯一 `044 (head)`；`bash -n` 通过。PowerShell 未在 Windows 实跑。

## 2026-10-22 Q140 离线包携带 pgvector 镜像

> 分支 `feature/ai-foundation`。只改发布/出包链、测试与文档；未改业务代码、`docker-compose.yml`、`migrations`，未提交/推送/部署。

- **Schema v2**：`scripts/verify_release_manifest.py` 的 `SCHEMA_VERSION = 2`。新增必填
  `database_image`（非空引用）与 `database_image_id`（`sha256:<64hex>`）；固定制品集合改为
  `exam-backend.tar` / `exam-frontend.tar` / `postgres-pgvector-16-alpine.tar` /
  `exam-system-source.tar`（缺一个、多一个、旧 `postgres-16-alpine.tar` 都拒绝）；stdout 身份 JSON
  增加 `database_image` / `database_image_id`（包级演练直接消费）。Schema v1 包被明确拒绝并提示重出包。
- **两平台出包**：`export-images.sh` / `.ps1` 的数据库镜像取 `POSTGRES_IMAGE`，缺省
  `epcs-postgres-pgvector:16-alpine-0.8.6`；先 `docker image inspect` 证明镜像存在，缺失时报错并提示
  `bash docker/pgvector-pg16-alpine/build.sh`（或设置 `POSTGRES_IMAGE`）；`docker save` 到
  `postgres-pgvector-16-alpine.tar`；manifest 写 `database_image` / `database_image_id`，并把新 tar
  放入 artifacts。原固定 `docker save postgres:16-alpine` 路径删除。
- **包级演练**：`verify_release_package.sh` / `.ps1` 从 manifest 读 `database_image` /
  `database_image_id`，连同 backend/frontend 一起 untag → `docker load` 三个 tar → 逐一核对 image ID
  （应用镜像另核 baked commit），任一不一致即失败；日志明确 `database id=...`。数据库 tar 缺失或 ID
  不符不会再“加载两个应用镜像就通过”。
- **release 入口**：`release.sh` / `.ps1` 原本没有数据库镜像/制品假设，流程语义不变；只同步注释中的
  Schema v1→v2 与三镜像身份说明。目标机仍需先按 README 加载包内数据库 tar；若 `.env` 覆盖
  `POSTGRES_IMAGE`，必须与 manifest 的 `database_image` 一致。
- **测试**（`backend/tests/test_release_runner.py`）：固定制品集合、schema 默认值和 PowerShell 失效
  夹具同步到 v2；新增 Schema 负向用例（缺 `database_image` / 非法 `database_image_id`、缺
  `postgres-pgvector-16-alpine.tar`、旧 `postgres-16-alpine.tar` 被拒）与 bash 出包动态用例（记录
  `database_image`/ID、缺镜像时在 save 前失败并提示 build.sh、`POSTGRES_IMAGE` 覆盖生效）。既有断言
  未删除，只按新契约更新。
- **实测**：`env DATABASE_URL=... .venv/bin/python -m pytest -q tests/test_release_runner.py` →
  **62 passed / 8 skipped / 54 subtests passed**（8 项为 Windows-only PowerShell 动态车道，本机非
  Windows 按设计跳过）；`ruff check app tests ../scripts` → All checks passed；`bash -n` 三个 `.sh`
  与校验器 `py_compile` 通过。
- **未覆盖风险**：未在 Windows 上实跑 `export-images.ps1` / `verify_release_package.ps1`；未在本机重出
  真实迁移包或跑完整包级演练（工作树有未提交改动，且演练会 untag 本机镜像、可能影响开发栈）。真实离线
  验证仍需按 Q140 建议在无预装镜像的目标机只靠包内制品完成 vector、迁移与用户保留验收。

## 2026-10-22 主线准入整改独立复核

独立复核 `9651fe1` / `e180438`，fetch 后本地与远端 feature 均为 `e180438`。后端 AI 真库全量 **881 passed / 23 skipped / 255 subtests**，Ruff、compileall、前端 type-check 通过。Q135 的 Compose 接线及 Alpine/musl 镜像全关迁移通过（独立空库、030 + 1 夹具用户均到 044，vector 0.8.6）；Q136 上轮 list/字母与 dict 两个反例均修复（正式答案北京、学生判分 true、题目实际 GET 200）。**仍不放行合入 main 作为上线测试候选**：新 Q139（P1）规范化不幂等，选项正文为乱序字母时，无引用候选暂存/编辑答案 A，普通、编辑后、批量接受均写 C 并导致判错；新 Q140（P1）两平台出包仍固定导出原版 PostgreSQL，与新 Compose 依赖不一致，仅重出包仍会缺数据库镜像。Q137/Q138 常规工作流配置已整改；CI #48 全绿为所有者报告，本轮未独立读取远端完整日志。先修 Q139/Q140，再按最终不可变包补真实副本升级/恢复、核心浏览器链、容量、监控/告警与签字。Q132 仍未落地；旧包 `4b49a99` 不代表当前候选；未触碰生产或 Q131 旧库，未合并、提交、推送或部署。 详见 [整改复核报告](./requirements/AiFoundationMainlineFixReview20261022.md)、进度 §3.80。本轮仅文档变更。

## 2026-10-22 主线合并与上线测试准入独立审查

复核候选 `feature/ai-foundation@4cc3f23`（与 origin 一致）。独立新 pgvector 库迁移到 044，后端全量 **876 passed / 23 skipped / 255 subtests**、主系统 PostgreSQL 集成 **15 tests OK**、前端 **129 passed** 与 type-check/build 通过、Chromium 既有 smoke **2 passed**。**暂不放行按现有生产 Compose 合入主线上线测试；可以继续独立预发布验证。** Q135（P1）：生产 Compose 仍为原版 Alpine PostgreSQL，AI 全关仍在迁移 032 缺 vector 失败；Q136（P1）：AI 正式写入未转换字母答案/dict 选项，独立复现正确答案判错与题目 GET 500；Q137/Q138（P2）：host CI 共享固定容器/端口，以及未显式启用 AI 真库车道。 详见 [准入审查报告](./requirements/AiFoundationMainlineReadinessReview20261022.md)、台账 §3.78。生产底座缺口是既有发布前置尚未接线，并非已对生产执行 AI 迁移；Q131 旧隔离库与现有生产库均未触碰。现有 manifest/service 报告绑定 `4b49a99`，不能用于当前候选；须修复后重新出包、补真实副本升级/恢复、核心浏览器链、容量、灰度和签字。CI 的 2 条浏览器 smoke 不覆盖登录组卷交卷链。Q123 指定真库回归通过，整体 AI 正式写入仍被 Q136 阻断；生产开关与 R11-S3 边界不变。本轮只更新审查文档。

## 2026-10-21 第二十六轮整改：Q124～Q126（options 双形态、引用相关性判据、MCP 契约自描述）

> 分支 `feature/ai-foundation`。生产 AI 开关保持关闭；无新迁移（head 保持 `044`）。判定权在审计方。详细施工记录见 [`requirements/AiFoundationProgress.md`](./requirements/AiFoundationProgress.md) §3.75，问题登记见 [`requirements/FutureImprovements.md`](./requirements/FutureImprovements.md) Q124～Q126 的「整改记录（2026-10-21）」。

- **Q124（P2）`OPTIONS_EMPTY` 恒定误报**：AI 审计规则层 `_options_view()` 统一 options 读写视图——dict
  （AI 内部契约）键值原样，list（`questions.options` 现网存储/读取形态）按下标映射为字母键
  0→A、1→B…（26 之后 AA/AB…），两种形态跑同一套空键/空值/重复/答案检查；list 形态答案按现网写入口径
  解析（字母键串 / JSON 数组选项文本 / 逗号顿号分隔文本，文本忽略首尾空白与大小写）。空键检查只对 dict
  形态生效；`TYPE_STRUCTURE_MISMATCH` 维持仅 dict 形态报告（不扩大报告面）。「100 ℃」数值与单位间空格
  经评估**有意不收编**为规则（中文排版合法形态，机械化规则无法与「第 1 题」区分，避免重新扩大误报面），
  补钉住现状的用例。
- **Q125（P1）引用相关性最低判据（新错误码）**：新增共享判定 `citation_relevance_issue()`，提交侧
  `_validate_item` 与审批侧 `_ensure_citations_current` 两层同源（与 `_excerpt_issue` 同一共享模式）。
  主题文本 = 应用 after 之后的题目全文（题干+答案+解析+选项文本+标签）；证据文本 = **摘录 ∪ chunk 正文**
  并集。NFKC+casefold 后 CJK 连续段取字符 bigram、ASCII 字母数字段（长度 ≥2）作内容片段；**两侧片段
  完全零重叠**才判无关，错误码 **`CITATION_IRRELEVANT`**（结构化 `{code,message}`，REST 映射沿用
  `ToolInputError` 通道）；任一侧片段少于 3 个不判定（保守放行）。检查点在改题/写引用之前 ⇒ 零部分写入。
  工具描述补「引用只证明原文存在，不证明支持结论」。判据只拦「明显无关」的跨域引用，不判定语义支撑
  关系；逐字正确且同域弱相关的引用仍由人工审核把关。复验补充**脚本一致性门控**：主题与全部证据分属
  不同书写系统（一方含 CJK、另一方完全不含）时跳过判定（跨脚本词面不可比），同脚本（中×中、英×英）
  照常判定；同脚本英文另滤 `_RELEVANCE_EN_STOPWORDS` 虚词（the/is/of 等 33 个功能词不计入内容片段），
  避免共享 `the` 的伪重叠，中文侧不加停用词（双字 bigram 已天然缓解）。
- **Q126（P2）MCP 契约自描述与文案修正**：`submit_audit_proposals` 的 `inputSchema` 补齐元素级契约
  （items 必填 `question_id/kind/idempotency_key`；citations 必填 `chunk_id`、`excerpt` 必填并列出
  `CITATION_EXCERPT_EMPTY`/`CITATION_EXCERPT_MISMATCH`/`CITATION_OUT_OF_SNAPSHOT`/`CITATION_IRRELEVANT`；
  candidate 必填 `base_question_hash+after` 且写明必须嵌在 candidate 内部；after 白名单五字段 +
  `additionalProperties:false`）。`options` 写入侧同时接受 dict 与 list：list 按下标映射为字母键参与
  校验，**落库保持提交形态**，读取侧（`get_audit_page`）恒返回题库存储形态（现网 list）。`after.options`
  类型错误消息随类型元组可读化（`dict 或 list`）。批次级顶层 error 对象与条目级
  `results[].status="rejected"` 的分工写入工具描述（行为未变）；`CITATION_REQUIRED_FOR_EVIDENCE`
  两处文案补「无原文题库的 explanation 一律不可修改，纯空白修正同样被拒」。
- **用例**：新增 19 项——Q124 规则双形态 4 项（含「100 ℃」钉住）、Q125 两层拦截、零误伤与脚本门控
  7 项、Q126 schema 自描述 6 项 + options list 写入端到端 2 项；既有引用夹具因原值本身是张冠李戴形状
  而同步改为同域原文（逐项说明见 §3.75 夹具调整说明；真库车道为静态修改、本环境未执行）。
- **门禁（实测）**：后端 `pytest -q` **750 passed / 135 skipped / 210 subtests**（整改前基线 731 passed，
  新增 19 项后零失败）；`ruff check app tests ../scripts` 通过；`compileall -q app tests` rc 0；
  `alembic heads` 唯一 `044 (head)`。前端无改动。完整判定待审计方复核。

## 2026-10-21 第二十七轮整改：Q133 契约收口（schema 共用、检索信封统一、summary 回显）

> 分支 `feature/ai-foundation`。无新迁移（head 保持 `044`）。来源为两轮仿真实测（[报告](requirements/AiFoundationMcpSimulation20261021.md)）。

- **候选契约共用**：`app/api/mcp.py` 新增 `_KIND_SCHEMA` / `_AFTER_SCHEMA` / `_CANDIDATE_SCHEMA` /
  `_CITATION_ITEM_SCHEMA` / `_CITATIONS_SCHEMA`，`validate_question_candidate` 与
  `submit_audit_proposals` 引用**同一份**对象（测试用 `assertIs` 钉住），validate 不再是
  `{"type":"object"}` 空壳。`citations.items.required` 补 `excerpt`（与描述一致）；省略号规则明确为
  单个 `…`（U+2026）仅可出现在首/尾、不支持 `...`、中间不得出现。
- **语义澄清**：`answer` 形态（判断题 `对`/`错`、选择题填选项原文、也接受字母、多选 JSON 数组或逗号
  分隔）；`kind` 的 `answer_fix` / `factual_fix` / 三种修复类 / `generate_explanation` /
  `revise_explanation` / `suspected_issue` 边界；`suspected_issue` 不传 candidate（required 不生效）；
  `after` 加 `minProperties: 1` 并说明可只传部分字段；`rule_issues` 同名不同域；`can_batch_accept`
  只是提示、submit 不接受；`limit` 不得超过 `page_size`（超出 `INVALID_PAGE_SIZE`）。
- **`summary` 回显**：`ai_audit._run_view()` 增加 `summary`，start/status/finish 响应原样回显 finish
  传入的摘要（此前只落库不回显）。
- **检索信封统一**：`ai_mcp_tools.search_bank_sources_tool` 的三个 `unavailable` 分支改为与成功同一套
  字段（`bank_id`/`mode`/`requested_mode`/`degraded`/`degraded_reason`/`source_status`/三段耗时/
  `results`），`unavailable` 只作附加字段；未知 `mode` 改报结构化 `INVALID_INPUT`（此前落到
  `ValueError`）。工具描述补「keyword 是字面匹配、英文原文请用英文关键词」（Q134 提示层缓解）。
- **幂等键作用域**：批次键描述补「同键重放原样返回首次结果、不处理新增条目；批次键与条目键独立命名空间」。
- **用例**：新增 14 项（schema 自描述 11 + 检索信封/未知 mode 3），既有 finish 用例补 summary 回显断言。
- **门禁（实测）**：后端 `pytest -q` **764 passed / 135 skipped / 210 subtests**（基线 750 + 14）；
  `ruff check app tests ../scripts` 通过；`compileall -q app tests` rc 0；`alembic heads` 唯一
  `044 (head)`；前端无改动（Vitest 129 passed 复核）。完整判定待审计方复核。

## 2026-10-22 主线准入 P1 整改：Q135 生产底座 + Q136 正式选择题契约

> 来源：主线准入审查（[报告](requirements/AiFoundationMainlineReadinessReview20261022.md)）。分支 `feature/ai-foundation`，
> 无新迁移（head 保持 `044`）。**未部署**：生产运行库与容器未动。

- **Q135 生产底座**：`docker-compose.yml` 的 `db.image` 改为
  `${POSTGRES_IMAGE:-epcs-postgres-pgvector:16-alpine-0.8.6}`（与生产同底座 postgres:16-alpine 的
  pgvector 0.8.6 等效镜像，构建见 `docker/pgvector-pg16-alpine/build.sh`）。验证：生产库逻辑副本
  （`pg_dump`/restore，030、1 用户、0 题）在新镜像上升级到 `044`、`vector 0.8.6`、用户数据保留；
  空库 + AI 三开关全关升级同样到 `044`。CI 在 repository job 加静态断言（`docker-compose.yml` 必须引用
  `epcs-postgres-pgvector`、不得回退 `postgres:16-alpine`）；镜像构建 + 空库全关迁移验证
  放在发布期执行（self-hosted runner 下载 Alpine 包过慢，不适合每次 CI 跑）。
- **Q136 正式选择题契约**：`ai_audit` 新增 `formalize_after()` / `formal_choice_payload()`，复用
  `answers.validate_choice_options` / `validate_choice_answer`。提交侧在暂存前把选项字母转成选项原文、
  多选转成 JSON 文本数组、dict 选项按键序转文本数组，`validate` 回显规范化后的 `after`；不可表示时
  报 `AFTER_FORMAL_CONTRACT_VIOLATION`（同时保留规则层定位）且零写入。审批侧对 `accept` /
  `accept_edited` 再规范化一次（覆盖历史暂存行）；`_changed_evidence_fields` 按正式形态比较 options，
  dict/list 形态差异不再凭空要求 citation。
- **CI 资源隔离（Q137）**：backend（含双矩阵）、postgres-integration、ai-postgres 的数据库容器名按 job 唯一（`ci-pg-*-<时间戳>-<pid>-<随机>`）、端口 `-p 127.0.0.1::5432` 动态分配、
  `DATABASE_URL` 由启动步骤写入 `$GITHUB_ENV`，清理只删本 job 的 `$CI_PG_NAME`。
- **CI AI 真库车道（Q138）**：新增 `ai-postgres` job，独立实例、精确 `exam_system_ai_test` 库名、
  先迁移主库与 AI 库再注入 `AI_TEST_DATABASE_URL` 跑 `pytest -q`。
- **用例**：新增 5 项端到端回归（单选字母、dict 选项、多选字母、accept_edited、不可表示零写入），
  断言落库 options/answer、`is_correct_answer` 判分与 `QuestionOut` 读取。
- **门禁（实测）**：默认 `pytest -q` **769 passed / 135 skipped / 210 subtests**；AI 真库车道
  **881 passed / 23 skipped / 255 subtests**；`unittest discover -s tests` **900 项 OK**；`ruff` /
  `compileall` 通过；`alembic heads` 唯一 `044 (head)`。前端无改动。

## 2026-10-22 CI 首次实跑与适配（Gitea Actions，自托管 host-mode runner）

> 仓库的 `.github/workflows/quality-gates.yml` 此前从未真正跑通（历史 run 全部 `cancelled`，runner 于 10-16 才注册）。本轮推送触发首跑（run 125）后逐个修掉失败点；**无新迁移（head 保持 `044`）**。

- **测试自身的两处缺陷**：
  - `backend/tests/test_explanation_origin.py` 用相对导入 `from .ai.fixtures import ...`；CI 的
    `python -m unittest discover -s tests` 把顶层模块当无包模块加载，`ImportError`。改为
    `from tests.ai.fixtures import ...`（pytest 与 discover 两条路径都成立）。
  - `test_dns_failure_is_unreachable_not_timeout` 依赖 DNS 失败，但宿主/CI 的 `HTTP_PROXY` 会把
    `.invalid` 交给代理、拿回 HTTP 错误；更隐蔽的是 `urllib.request.urlopen` **缓存**首次调用时
    构建的全局 opener，事后清环境变量无效。修复放在客户端：`ai_embedding` 用私有
    `build_opener(ProxyHandler({}))`，Embedding 请求**显式不走环境代理**（内网服务本就不该走）。
- **依赖升级（`pip-audit --strict` 与 `pnpm audit` 归零）**：后端 `PyJWT 2.14.0→2.15.0`、
  `pypdf 6.19.0→6.21.1`、`certifi 2026.7.22→2026.10.19`、`urllib3 2.7.0→2.8.0`（pyproject + uv.lock）；
  前端 `vue 3.5.34→3.5.44`、`md-editor-v3 6.5.1→6.5.6`，并用 `pnpm.overrides` 固定
  `markdown-it 14.3.3`、`follow-redirects 1.16.1`、`source-map-js 1.2.2`。
- **workflow 适配自托管 runner**：
  - `services:` 在 host-mode runner 下**不启动**（日志无 service 初始化，5432/5433 无监听）
    → 改为 `docker run` 起 Postgres，`pg_isready` 轮询就绪，`if: always()` 清理；镜像用项目同款
    `pgvector/pgvector:pg16`（`postgres:16-alpine` 不含 `vector` 扩展，`alembic upgrade` 会失败）。
  - `playwright install --with-deps` 需要 sudo，host runner 无免密 sudo → 无 sudo 时用
    `apt-get download libnss3 libnspr4` 解包到工作区本地前缀并写入 `LD_LIBRARY_PATH`，再
    `playwright install chromium`（Firefox/WebKit 另需 GTK/GStreamer 等库，装齐后再放开矩阵）。
  - e2e 预览端口参数化（`E2E_PORT`，CI 用 5317）：避开宿主 4xxxx 临时端口段。
  - `pnpm audit` 在 `.npmrc` 指向的 npmmirror 上没有 audit 端点 → 审计步骤显式
    `--registry=https://registry.npmjs.org`。
  - repository job 的 `git diff --check A...B` 在浅克隆下报 `Invalid symmetric difference
    expression` → checkout `fetch-depth: 0`，并在 base 不可用时回退整树检查。
- **门禁（本地按 CI 命令实测）**：后端 `pytest -q` **764 passed / 135 skipped / 210 subtests**；
  `unittest discover -s tests` **895 tests OK**；`ruff` 通过；`pip-audit --strict` 无漏洞；
  迁移 `044 (head)`；parity 夹具 + 回填 + `verify_answer_facts` exit 0；postgres 集成 15 tests OK。
  前端 `type-check` / `build` 通过、Vitest 129 passed、e2e（chromium）2 passed、`pnpm audit` 0 漏洞。
- **环境前置（需一次性 sudo，未自动执行）**：若要把 e2e 扩到 Firefox/WebKit，需在 runner 上执行
  `pnpm exec playwright install-deps`（或 `sudo apt-get install -y libnss3 libnspr4 libdbus-glib-1-2
  libwoff1 libavif16 libgstreamer-plugins-bad1.0-0 libmanette-0.2-0 libflite1`）。

## 2026-10-13 上游与本地未提交工作合并

**环境范围确认（2026-10-13，所有者说明）**：上游隔离库用于实机测试 Agent 生成题目解析，相关 AI 改动尚未融入生产环境。本地 Q131 也仅记录隔离测试库迁移履历差异，不是生产故障，不阻断本次代码提交；后续测试前仍须处理该库履历或建立新隔离库。

当前功能分支已快进至 `origin/feature/ai-foundation@57ac2b3`，合入上游 10 个提交并恢复本地未提交改动。三处文档冲突已合并，双方功能与审计记录均保留；合并后的代码与文档纳入本次提交。迁移单链为 `042 → 043`（解析来源）`→ 044`（本地引用算法身份），本地合并前引用算法迁移编号 `043` 已改为 `044`。 详见 [上游合并记录](./requirements/AiFoundationUpstreamMerge20261013.md)。上游原 Q118～Q124 映射为 Q124～Q130，进度章节 §3.58～§3.61 映射为 §3.70～§3.73；本次记录为 §3.74。Ruff、compileall、前端 type-check、迁移单 head 与差异检查通过，本轮未执行功能回归或迁移升降级。**Q131**：现有隔离测试库的 `alembic_version=043` 是本地合并前的引用算法版本，缺少 `questions.explanation_origin`，不能直接当作上游 043 升级；需新隔离库验证或审定履历修复。数据库仅只读检查。Q123 整改及整体发布仍待对应验收，生产 AI 开关与 R11-S3 边界不变。历史施工门禁中的 043 保留当时口径，当前合并代码以唯一 head 044 为准。

## 2026-10-13（续）修复练习/背题会话页：[AI生成] 标记缺失 + 侧栏布局过于紧凑

纯前后端小修，无迁移（head 保持 `043`）。来源：所有者实测「背题模式解析没有 `[AI生成]` 标记」与「练习/背题模式布局过于紧凑，考试模式正常」。

**一、会话题目接口漏传解析来源（标记不显示）**

- **根因**：`GET /practice-sessions/{id}/items` 由 `_item()` 逐字段拼装，没有返回 `explanation_origin`；前端两个页面又都是**逐字段重建**题目对象，于是标记永远不显示（练习页只有在「提交答案」的响应里见过该字段，所以刷新或背题时就没有了）。
- **修复**：`PracticeSessionItem` 增加 `explanation_origin`；`_item()` 按「与解析同进同出」返回（练习模式未作答时不返回解析，也就不返回来源）；两个页面的映射带出该字段。
- **测试**：新增后端 `tests/test_practice_item_origin.py` 4 项（背题揭示来源、练习作答前隐藏、作答后揭示、`human` 透传）；前端背题页新增断言（`AiOriginTag` 参与真实渲染）。
- **浏览器实测**：背题模式解析旁出现 `[AI生成]`；练习模式初始态不显示（作答后才显示），符合设计。

**二、题目列表侧栏布局过于紧凑**

- **根因**：考试页 `.nav-panel` 是 `el-card`（自带内边距）+ `overflow-y: auto`，而背题/练习是裸 div + `overflow: hidden` + 无内边距 —— 内容贴边、超出即被压缩裁剪。实测（视口 2536×602）：侧栏 402 宽 / 274 高 / `hidden` / gap 20px，考试为 422 宽 / 364 高 / `auto` / gap 12px。
- **修复**：两个页面的侧栏改用 `el-card` + `<template #header>`；宽度 `clamp(220px, 28vw, 420px)`、`max-height: calc(100vh - 160px)`、`overflow-y: auto`、布局 `gap: 12px`，与考试页同口径；移除废弃的 `.sidebar-header` 样式。
- **浏览器实测（修复后）**：侧栏 422 宽 / 334 高 / `auto` / gap 12px，与考试页一致（高度差来自考试页多一行「下一道标记题」）。
- **门禁**：前端 `type-check` 通过、`pnpm test -- --run` **129 passed / 13 files**；后端 `ruff` 通过、新增 4 项测试通过。

## 2026-10-13（续）修复 CORS 未暴露分页总数头（题目数量永远是 1 题）

后端一行修复（`backend/app/main.py`），无迁移。来源：排查配置页白屏时，实测练习配置页显示「题库共 1 题」，而该题库实际有 5 题。

- **根因**：分页总数走响应头 `x-total-count`，而 `CORSMiddleware` 未配置 `expose_headers` —— 浏览器的 CORS **默认不暴露**非安全列表里的响应头，前端 `res.headers['x-total-count']` 永远是 `undefined`，`total` 因此恒为 0；配置页再用 `Math.max(total, 1)` 兜底，于是「题目数量」永远显示 1 题，**练习一次只能练 1 道题**。
- **修复**：`CORSMiddleware(..., expose_headers=["x-total-count", "x-total"])`。实测响应头由无 → `access-control-expose-headers: x-total-count, x-total`，浏览器端配置页显示「题库共 5 题」。
- **注意**：这是**主系统**缺陷（生产同样受影响，`main.py` 为共用文件），不是 AI 分支引入；本次在 `feature/ai-foundation` 上修复，合入主干后即生效。
- **测试**：新增 `tests/test_cors_expose_headers.py`（断言应用注册的 CORS 中间件暴露了该头）。
- **门禁**：后端 `ruff` 通过、新测试通过；前端 `type-check` 通过、`pnpm test -- --run` **128 passed / 13 files**；head 保持 `043`。

## 2026-10-13（续）修复练习/背题配置页 el-slider 崩溃（页面白屏真因，已浏览器实测）

纯前端修复。**这是所有者所见「页面白屏」的真正原因**（前一轮按"滚动位置"处理的那次判断有误，已在下方对应记录中更正）。

- **根因**：`PracticeConfig.vue` 的 `maxCount` 初值为 `0`，而滑块写死 `:min="1"` —— **首帧**即 `min(1) > max(0)`，Element Plus 抛 `[Slider] min should not be greater than max.`，该组件渲染失败并进一步**让整个应用失去响应**：此后点击任何导航都白屏，只有刷新能恢复；而练习页刷新后仍然白屏（再次崩溃）。该初值可追溯到自由练习模式的引入提交 `1c61858`（历史遗留，非本轮改动引入）。
- **浏览器实测证据**（Windows 侧 Edge；修复前 → 修复后）：练习配置页可见文本 `117 → 291` 且出现「自由练习」；在练习页之后再点「首页」`117 → 873`、点「考试模式」`117 → 245`；控制台错误由 `[Slider] min should not be greater than max.` + `Cannot read properties of null (reading 'parentNode')` → **清空**。
- **修复**：两个配置页的滑块 `:max` 兜底为 `Math.max(1, maxCount)`，无题时 `:disabled`；`maxCount` 改为记录**真实题量**（可为 0），无题时提示「该题库暂无符合条件的题目」；`canStart` / 开始按钮 / `start()` 增加题量判断，避免创建没有题目的空会话。
- **加固**：`main.ts` 增加 `app.config.errorHandler` —— 单个页面渲染出错不再让整个应用失去响应（记录日志 + 提示用户），即使将来再出现同类渲染错误，用户仍可继续导航而不必刷新。
- **测试**：新增 `PracticeConfig.test.ts` / `BrowseConfig.test.ts` 共 4 项。**先在未修复代码上运行这 4 项会失败 3 项**（报错即 `[Slider] min should not be greater than max.`），证明用例确实钉住了该缺陷。
- **门禁**：前端 `pnpm run type-check` 通过，`pnpm test -- --run` **128 passed / 13 files**。无后端与迁移改动（head 保持 `043`）。

## 2026-10-13（续）修复路由切换不重置滚动位置（点击白屏、刷新才可见）

纯前端修复，无后端改动、无迁移（head 保持 `043`）。来源：所有者实测「首页/考试模式点击后白屏，刷新才可见；练习模式刷新仍不可见」。

- **根因**：`router/index.ts` 未配置 `scrollBehavior` —— vue-router 默认**不改变滚动位置**。从长页面（首页、管理页等）切到较短页面时，视口停在下方空白区，看起来就是白屏；重新加载会回到顶部，所以表现为「刷新才可见」。截图证据：页面右侧滚动条滑块停在页面中部。
- **修复**：`scrollBehavior` 返回 `savedPosition ?? { top: 0 }` —— 普通导航回到顶部，浏览器前进/后退恢复原位置。
- **门禁**：前端 `pnpm run type-check` 通过，`pnpm test -- --run` **124 passed / 11 files**（新增 2 项路由滚动行为用例）。无后端与迁移改动。
- **环境说明**：已下载 Playwright Chromium 到 `~/.cache/ms-playwright`（供 e2e 使用），但本机缺少运行库（`libnspr4` 等）且 `sudo` 需要密码，故本次未做浏览器实测。
- **⚠️ 归因更正（2026-10-13 续，经 Windows 侧真实浏览器实测）**：本文所述的滚动位置**并非**所有者所见白屏的成因 —— 那些页面自身并没有滚动条（实测 `window.scrollY` 恒为 0），**真因是下一节的 `el-slider` 渲染抛错**。`scrollBehavior` 作为正确的 SPA 行为予以保留，但它不是该缺陷的修复。

## 2026-10-13（续）修复练习/背题会话泄漏（活跃会话配额被占满）

纯前端修复，无后端改动、无迁移（head 保持 `043`）。来源：所有者在本机隔离环境实测时，背题模式持续报 409 `Too many active practice sessions`。

- **缺陷**：`PRACTICE_SESSION_MAX_ACTIVE`（默认 3）按用户统计所有 `active` 会话且**不分模式**（`practice_sessions.py` 创建入口），而前端四个入口（`BrowseConfig` / `BrowseSession` / `PracticeConfig` / `PracticeSession`）每次都新建会话、**从不调用已存在的 `DELETE /practice-sessions/{id}`**（离开页面只摘掉键盘监听）。后果：进 3 次背题/练习后，**练习模式与背题模式一起 409**，且没有任何回收入口，只能等 2 小时 TTL。隔离库实测到连续 3 条 browse 活跃会话（09:24:34 / 09:24:40 / 09:50:26）为直接证据。
- **安全性依据**：`practice_attempts` 与 `practice_sessions` 之间**没有外键**，删除会话不影响练习记录（统计、错题）；前端也没有任何「续做旧会话」的入口（配置页创建后带 `session_id` 跳转，离开即无法返回）。因此「离开即释放」不损失任何可用状态。
- **修复**：`BrowseSession.vue` / `PracticeSession.vue` 在 `onUnmounted` 调用 `DELETE /practice-sessions/{id}`（best-effort，失败由 TTL 兜底）；会话加载失败（已被释放或 TTL 到期）改为**退回新建**而不是显示「题目加载失败」，因此浏览器后退/刷新仍然可用。
- **残余风险（未修，待定）**：直接关闭标签页/浏览器不触发 `onUnmounted`，该会话仍占用配额直到 TTL；且仍**没有回收活跃会话的入口**。彻底解法是后端把 `browse` 排除在配额之外，或同一用户同模式复用活跃会话。
- **门禁**：前端 `pnpm run type-check` 通过，`pnpm test -- --run` **122 passed / 10 files**（新增 3 项 `BrowseSession` 会话生命周期用例）。

## 2026-10-13 解析来源标记 [AI生成]（迁移 043）

分支 `feature/ai-foundation`，三个 AI 开关继续 `false`，判定权在审计方。

**新增迁移 `043`（head `042` → `043`）**。需求来源：所有者要求「AI 生成的解析要有 `[AI生成]` 标识」，并明确**所有页面（含学生端）**都要显示。

- **数据模型**：新增 `questions.explanation_origin`（`'ai'` / `'human'` / NULL）与只读输出字段 `QuestionOut.explanation_origin`（加在 `QuestionOut` 而非 `QuestionCreate`，客户端不能自行声明来源）。
- **写入语义**：
  - AI 候选经审批写入解析 → `'ai'`（`ai_review._apply_to_question`，**仅当 `explanation` 出现在候选 after 里**时才打标）；
  - 管理员新建 / 编辑 / 导入题目、知识补充被采纳 → `'human'`；解析被清空 → NULL。
  - `PUT /questions/{id}` 是**全量提交**，因此更新时按「解析正文是否真的变化」判定——解析原样回传不会把 `ai` 误刷成 `human`。
- **历史数据（证据回填）**：043 带一次回填——已接受且 `after_payload.explanation` 与当前题目解析**逐字一致**的 `generate_explanation` / `revise_explanation` 候选，回填 `'ai'`；没有这条证据的历史数据保持 NULL（不猜来源）。
- **快照一致性**：考试提交详情、练习记录详情读的是**不可变快照**，因此 `_snapshot_question`、练习快照（`analysis` 落库处）、`QuestionResult` / `QuestionDetail` / `PracticeAnswerResult` 三个响应模型都带上 `explanation_origin` —— 标记与快照里的解析文本同源，**不回查实时题目**（历史快照未改写，只是新写入的带该字段）。生成题库时克隆题目也保留该字段。
- **前端**：新增共用组件 `AiOriginTag.vue`（仅 `origin === 'ai'` 时渲染 `[AI生成]`，人工与历史数据不占位），接入 **9 处**解析展示：练习、考试、背题、练习记录、错题重做、复习弹窗、管理端题目列表、管理端查看弹窗、知识补充页。
- **门禁**：后端 `ruff` / `compileall` 通过，`pytest`（隔离库）**823 passed / 23 skipped / 266 subtests**；前端 `pnpm run type-check` 通过、`pnpm test -- --run` **119 passed / 9 files**（+3 标签组件用例、+2 管理端用例、+9 后端来源语义用例）。迁移 `042 → 043` 升级与 `043 → 042` 降级均通过，**head 现为 `043`**。

## 2026-10-12（续）管理端题目列表显示答案与解析（Q130）

分支 `feature/ai-foundation`。前端改动，无后端与迁移变更（head 保持 `042`），三个 AI 开关继续 `false`。来源：实测审批流程后「查看原题看不到解析」的反馈。

- **Q130 列表看不到答案与解析**：管理端题目列表只有「编号/题干/题型/操作」四列，无答案列、无解析列，确认某题有没有解析必须点「编辑」进表单——实测中已被误判成「解析丢了」。现列表新增「答案」列（多选逐行 `A. 鲸鱼`，与练习页同用 `formatAnswerLines`）与「解析」列（省略 + hover 全文，空解析显示「无解析」标签），并新增「查看」只读弹窗（题型/标签/题干/选项含正确答案标记/答案/解析，可转编辑）。
- **排查结论（非缺陷）**：审批接受链路本身正常——被接受候选的字段均已落库（Q1/Q2/Q4 题干、Q6/Q8 答案），正式引用也已写入（Q6→chunk2、Q8→chunk5）；`_apply_to_question()` 对 `after` 每个键 `setattr`，带 `explanation` 的候选同样会写入。题目没有解析的原因是**此前没有任何候选包含 `explanation` 字段**（10 条候选只有 `format_fix` / `answer_fix`），解析不会在接受时自动生成，须由 Agent 显式提交 `generate_explanation` 候选。
- **门禁**：前端 `pnpm run type-check` 通过，`pnpm test -- --run` **114 passed / 8 files**（+4 项 `Questions` 组件用例）。未改后端，故未跑 `pytest` 车道。

## 2026-10-12（续）AI 审核页原文定位可读化 + 预览围绕摘录（Q129）

分支 `feature/ai-foundation`。无新迁移（head 保持 `042`），三个 AI 开关继续 `false`，判定权在审计方。来源：项目所有者实测反馈「原文定位显示不完全、存在被折叠部位」。

- **Q129 原文定位显示不完全**：引用表的「定位」列原样输出 locator JSON（docx 多 span 撑出十几行，整列被折叠成 JSON 墙），「原文预览」固定 `content[:200]` 头部截断 + `show-overflow-tooltip` 单行省略号——摘录在 chunk 后段时预览中没有被引用的那句话。现：后端 `ai_review._chunk_preview()` 以摘录为中心取窗口（前 60 / 后 140 字符，裁剪补 `…`；找不到摘录退回头部、不猜），候选暂存引用与题目正式引用两处同时切换；前端新增 `locatorText()` 输出可读定位（PDF 页码 / DOCX 块区间，按 `source_extract` 口径换算 0 基索引），预览多行展示并 `<mark>` 高亮摘录，预览不含摘录时显式提示，弹窗加宽至 960px。
- **门禁**：后端 `ruff`/`compileall` 通过，`pytest`（注入隔离库）**814 passed / 23 skipped / 266 subtests**；前端 `pnpm run type-check` 通过，`pnpm test -- --run` **110 passed / 7 files**。无新迁移（head `042`）。详见台账 §3.71。

## 2026-10-12 AI 审核页可用性修复：完整题目上下文 + 决策文案（Q127/Q128）

分支 `feature/ai-foundation`。**不涉后端与迁移**（Alembic head 保持 `042`），三个 AI 开关继续 `false`，判定权在审计方。来源：项目所有者在本机隔离环境实测审核页的反馈。

- **Q127 题目详情显示不完全**：`AdminAiReview.vue` 的详情弹窗原按 `after_payload` 的键生成 diff 行，`question_current` 只用于填「当前值」，候选只改一个字段时（如仅 `answer`）审阅者看不到题干、选项、解析与标签。现新增「题目当前内容」区块固定渲染 `question_current` 全量字段（题型、标签、题干、选项含当前正确答案标记、当前答案、当前解析），字段 diff 退为「本次候选的字段 diff」附在其后；题目已删除时显式提示；多选答案的 JSON 数组字符串与逗号分隔文本统一归一化。
- **Q128 审批表述不明确**：`按载荷接受` 属开发术语，且「接受」模式渲染可编辑输入框却没有提交编辑的按钮（与「编辑后接受」行为不一致）。现改为「接受候选内容」/「保存编辑并接受」，「接受」模式字段只读（`canEditField`）；弹窗内写明后果（接受 = 写入正式题库 + 落正式引用 + 失效统计缓存；驳回 = 仅关闭候选），并说明候选尚未写入题库；批量按钮加 `title` 标注逐项独立处理。
- **门禁（前端）**：`pnpm run type-check` 通过；`pnpm test -- --run` **107 passed / 7 files**（新增 5 项组件用例）。未改后端，故未跑 `pytest` 车道，迁移 head 保持 `042`。详见台账 §3.70。
## 2026-10-05 第二十六轮独立审计

Q122 正文刷新、chunk ID 保持、向量重算及新口径引用失效的指定路径通过；新增 Q123（P1）：旧规范化哈希与新正文逐字哈希可确定性同值，普通/编辑后/批量审批均漏判 `CITATION_STALE`。隔离 PostgreSQL 全量 **818 passed / 23 skipped / 255 subtests**、前端 **102 passed**，Ruff/compileall/type-check 通过，Alembic `042`。 详见 [第二十六轮审计报告](./requirements/AiFoundationTwentySixthAuditReport.md)。独立真库使用真实旧算法摘要：正文全角“Ａ”刷新为半角“A”已写入且返回 `(1, 0)`，但提交快照与刷新后的逐字哈希相同，三条审批路径接受并把题目答案写为旧全角依据的 A；逐字口径初始化的对照正确拒绝且零部分写入。新提交候选也会复制未升级分块的旧摘要，问题不限于历史候选。需明确哈希算法身份/正文版本和旧候选处理策略，当前完整性值与历史候选快照分开，不能回填提交时快照。**AC-AI-32 完整引用时效不通过**，生产 AI 开关与 R11-S3 发布边界不变。本轮只更新审计文档。

## 2026-10-05 第二十六轮审计整改：Q123

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第二十六轮审计报告](./requirements/AiFoundationTwentySixthAuditReport.md)（Q123（P1）：旧 `SHA256(宽度折叠 U+FF01–FF5E + 空白折叠)` 必然等于"规范化后新正文"的逐字 `SHA256`（非同值碰撞），`store_chunks()` 同文不回填旧哈希 → `submit_proposals()` 直接复制 `chunk_row.content_hash` → `_ensure_citations_current()` 只比裸摘要，三者相连使普通/编辑后/批量三路径都误判新鲜。§2.3 验收：①快照须有可区分算法身份/正文版本；②新提交须基于实际正文取可信逐字快照，不得复制未升级摘要；③既有不可证旧快照显式拒绝重提、**不得改写快照**；④仅重算当前块哈希、保留旧候选裸哈希不够；⑤回归须用真实旧算法摘要，覆盖跨口径同值、普通/编辑后/批量拒绝+零部分写入、新提交不继承弱快照、新口径正常接受）。

- **Q123（P1）引用快照补算法身份、提交取现场逐字快照、审批拒绝旧口径快照**——`source_extract.LITERAL_HASH_ALGO = "literal-sha256-v1"` 作为逐字哈希的算法身份（未来再改口径递增版本号，旧快照自然失效）；`AiProposalCitation` 新增 `chunk_content_hash_algo`（迁移 `043`，nullable，旧行 NULL = 口径不可证明）。提交侧 `ai_audit.submit_proposals` 不再复制 `chunk_row.content_hash`，改为对 `chunk_row.content` 现场 `content_hash_of()` 取逐字哈希并连同算法身份落库（chunk 行仍是历史口径时也不继承）。审批侧 `ai_review._ensure_citations_current` 改三段判定：NULL → `CITATION_HASH_MISSING`；算法身份 ≠ 逐字 → **`CITATION_HASH_LEGACY`**（显式拒绝不可证旧快照，走驳回重提，不落终态、**不改写快照**）；再以 `content_hash_of(chunk.content)` 在锁内重算比对 → `CITATION_STALE`。审批**不读** chunk 行可能仍是历史口径的 `content_hash`（否则反向误杀），也不回填旧行。
- **测试**：`fixtures.legacy_folded_hash()` 复刻真实旧算法（U+FF01–FF5E 宽度折叠 + 空白折叠）供构造历史候选快照。SQLite：`test_citation_records_submit_time_literal_snapshot`（提交现场取逐字哈希 + 算法身份）、`test_legacy_folded_snapshot_refused_even_on_cross_algo_collision`（旧摘要与新逐字摘要同值时仍拒、零部分写入）、`test_legacy_folded_snapshot_refused_on_edited_and_batch`（编辑后/批量同拒）、`test_fresh_submit_takes_literal_snapshot_from_legacy_chunk`（未刷新旧行不继承弱快照、正文未变正常接受）。真库：`test_q123_legacy_folded_snapshot_refused_on_all_paths_on_postgres`（`store_chunks()` 真实刷新后旧快照与新逐字摘要同值，普通/编辑后/批量三路径 `CITATION_HASH_LEGACY`、候选 pending、零正式引用）、`test_q123_fresh_submit_literal_snapshot_from_legacy_row_on_postgres`（旧行新提交正常接受）；`test_source_documents_live.py` 的旧摘要占位改为真实旧摘要并断言跨口径同值。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：后端全量 **823 passed / 23 skipped / 255 subtests**（较上轮 +5 项用例）；`ruff check app tests ../scripts`、`compileall -q app tests` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**（无前端改动）。新增迁移 `043`（head 前进到 `043`）。

完整判定待审计复核（「快照带算法身份、旧口径快照一律驳回重提、不回填」的口径按审计 §2.3 首选方向落地，供审计方复核）。

## 2026-10-04 第二十五轮独立审计

Q121 排版豁免移除通过独立复核并关闭；新增 Q122（P2）：原文哈希仍折叠全角字面量，同版本刷新“Ａ”→“A”时哈希相同，`store_chunks()` 返回 `(0, 0)` 并保留旧正文。本轮无新 P1。隔离 PostgreSQL 全量 **815 passed / 23 skipped / 255 subtests**、前端 **102 passed**，Ruff/compileall/type-check 通过，Alembic `042`。 详见 [第二十五轮审计报告](./requirements/AiFoundationTwentyFifthAuditReport.md)。原始句号反例在提交、旧候选接受、编辑后接受、批量路径均被 `CITATION_REQUIRED_FOR_EVIDENCE` 拒绝，题目与正式引用零部分写入；tags 正例及匹配新原文的题干/答案修改与引用替换另行取证通过。Q122 限于同版本重抽取输出变化的保存路径，不将普通新版本上传判为失败；建议落库正文完整性哈希与检索规范化分开。AC-AI-32 的 Q121 指定子项通过，原文刷新完整性仍待 Q122 收口；真实浏览器、模型/Agent 与 R11-S3 外部验收维持既有边界。业务代码与既有测试未修改。

## 2026-10-04 第二十五轮审计整改：Q122

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第二十五轮审计报告](./requirements/AiFoundationTwentyFifthAuditReport.md)（Q122（P2）：`content_hash` 旧口径折叠全角 ASCII（U+FF01～U+FF5E）与空白 ⇒ `store_chunks()` 只看哈希 ⇒ 同版本重抽取正文仅宽度不同时保留旧正文、引用时效误判新鲜、向量不刷新。审计首选方向：以落库正文的**逐字哈希**判断更新与引用时效，检索需要的规范化独立处理；旧候选提交时哈希不能回填成当前证据；报告 §3 要求把「引用匹配目标字面量、审批后题干/答案/正式摘录一致更新」的审批正例补强）。

- **Q122（P2）内容哈希改逐字 SHA-256，刷新以正文逐字比较为准**——`source_extract.content_hash_of()` 删除 `_WIDTH_FOLD`/`_WHITESPACE_RUN`/`normalize_for_hash`，直接对落库正文取 `sha256`（docstring 写明：检索若需宽度/空白规范化必须独立实现、用独立哈希）；`source_documents.store_chunks()` 更新判定改为 `row.content != chunk.content` 逐字比较——正文变了（哪怕只差一个全/半角）整行换新（正文+哈希+locator+char_count，**chunk ID 保持不动**，引用挂在 ID 上），正文相同零写（**哈希口径升级的行也不回填**——"旧候选提交时快照"不得被改写成当前证据，旧候选引用新正文走驳回重提流程），正文不变仅 locator 变化仍只补定位。引用时效（提交时快照 → 审批锁内比对）随逐字哈希自然拦截宽度刷新。
- **测试**：SQLite `test_source_extract.py::test_hash_is_literal_any_whitespace_or_width_change_counts`（原「宽度/空白等价」契约翻转为「任何差异都换哈希」，含 sha256 直接背书与空串）；真库新增 `ChunkRefreshLiteralHashLiveTests` 两用例——①全角首存 → 相同正文幂等零写 → 半角重存 `(1,0)` 且 chunk ID 稳定、哈希换新 → 重跑索引向量重算；②旧口径哈希行正文不变时零写不回填（历史哈希原样保留）、正文一变整行换新。真库引用时效新增 `test_citation_stale_after_width_only_refresh_on_postgres`（提交后原文仅宽度刷新并按逐字哈希重算 → 普通 accept `CITATION_STALE`、候选保持 pending、题干不变、零正式引用）；按审计 §3 补强 `test_no_citation_literal_stem_rewrite_rejected_on_postgres` e) 正例：引用匹配新字面量的 93158 原文（`字符串“好”只有一个字符。`）、题干与答案同改，审批通过后题干/答案/正式摘录一致更新（旧版仅断言 `staged_count=1`，证明不了引用支撑新内容）。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：后端全量 **818 passed / 23 skipped / 255 subtests**（较上轮 +3 项用例）；`ruff check app tests ../scripts` 与 `compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**。无新迁移（head 保持 `042`）。

完整判定待审计复核（「正文完整性哈希逐字、检索规范化独立、同文零写不回填」的口径按审计首选方向落地，供审计方复核）。

## 2026-10-04 第二十四轮审计整改：Q121

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第二十四轮审计报告](./requirements/AiFoundationTwentyFourthAuditReport.md)（Q121：`_typography_shape()` 的句读/空白忽略与全角宽度折叠不区分排版与题干中的**被考察字面量**——引号内 `“好。”→“好”`、`“好？”→“好”`、`“a b”→“ab”`、全角 `“Ａ”→“A”` 均被 `_is_typography_only()` 误判为纯排版；真库复现句号路径：无引用提交与审批成功后仍继承答案 2 与支持 `好。` 的正式来源。审计首选方向：对 `content` 的任何无引用改写默认要求有效 citation；无原文场景由管理员在题目编辑页人工处理）。

- **Q121（P1）排版豁免机制整体移除**——`ai_audit._typography_shape()`/`_is_typography_only()`/`_expression_context()`/`_nearest_non_space()`/`_fold_width()`/`_is_cjk()`/`_ascii_alnum()` 及全部白名单常量（`_CJK_RANGES`/`_WIDTH_FOLD`/`_IGNORABLE_ALWAYS`/`_IGNORABLE_IF_SENTENCE`/`_EXPRESSION_NEIGHBORS`）删除；`_changed_evidence_fields()` 简化为「`content` 任何改变即证据变更」——引号内的句读/空白/宽度差异证明不了字符不属于字符串、正则、代码或公式字面量，`content` 与 `answer`/`explanation`/`options` 同等要求 citation；无引用候选可修改的只剩 `tags`（Q113 非事实字段语义保留）。无原文题库的纯排版需求由管理员在题目编辑页（`Questions.vue`「编辑题目」）人工处理。两层同源不变：提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选、批量 SAVEPOINT）共用 `_changed_evidence_fields`，检查点保持改题/写引用之前 ⇒ 拒绝零部分写入。
- **测试**：SQLite 删除白名单表用例（判定通道整体移除后无纯函数可测，审计要求的「纯函数反例」**适配为端到端用例**）；`test_ai_review.py` 新增 `test_literal_stem_rewrites_require_citations_zero_write`（四字面量对：`“好。”`/`“好？”`/`“a b”`/`“Ａ”`；validate/submit 拒且 `staged_count=0`、旧候选 accept 与 `accept_edited` 双拒且候选保持 pending、批量 SAVEPOINT 逐项隔离、题干/答案/引用零写入、带 citation 正例可提交）；minus/factorial/regex/CJK 四个既有用例的放行正例全部翻转为拒绝；`test_ai_mcp_audit.py` 无引用候选取材改为 `tags` 载荷。真库新增 `test_no_citation_literal_stem_rewrite_rejected_on_postgres`（专用 chunk 93157，先经带引用候选把答案改为 A 并建立支持 `好。` 的正式来源）五形态：a) 提交拒（`staged_count=0`）；b) 旧候选 accept 拒零写入且引用保持 93157；c) `tags` 候选 + `accept_edited` 改 content 拒；d) 批量 accept 拒（`accepted_count=0`）；e) 携带 93157 引用的同一改写 `staged_count=1`（正例对照）。Q113/Q115/stem/minus/factorial/regex/CJK 七个既有真库用例的放行步骤翻转为提交拒绝或改 `tags` 载荷；`test_ai_mcp_audit_live.py` 两处候选改 `tags`。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：真库双车道 **38 passed / 8 subtests**；`tests/ai` **570 passed / 158 subtests**（1 条 embedding DNS 用例红）；后端全量 **814 passed / 23 skipped / 255 subtests**（1 failed 为同一环境项——WSL DNS 将 `.invalid` 解析为可连接地址导致 `EMBEDDING_HTTP_ERROR != EMBEDDING_UNREACHABLE`，与 Q121 无关）；`ruff check app tests ../scripts` 与 `compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**。无新迁移（head 保持 `042`）。

完整判定待审计复核（「`content` 任何无引用改写一律要求 citation、无引用候选只剩 `tags`」的口径按审计首选方向划定，供审计方复核）。

## 2026-10-04 第二十四轮独立审计

复核工作树中的 Q120 整改，详见 [第二十四轮审计报告](./requirements/AiFoundationTwentyFourthAuditReport.md)。专用隔离 PostgreSQL 全量 814 passed / 23 skipped / 286 subtests，前端 102 passed，Ruff/compileall/vue-tsc 通过，Alembic `042`。Q120 指定 `汉?`→`汉` 路径已正确拒绝；新增 Q121（P1）：引号内句读、空白与宽度变化可无引用改变被考察的字面量；真库复现“好。”→“好”后仍继承答案 2 与旧正式来源。**AC-AI-32 与 P5 整体仍不签收**；生产 AI 开关保持关闭。本轮仅更新审计文档，业务代码与既有测试不变。

## 2026-10-04 第二十三轮审计整改：Q120

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第二十三轮审计报告](./requirements/AiFoundationTwentyThirdAuditReport.md)（Q120：`_expression_context()` 的「左邻 CJK 汉字即断句」例外仍把正则 `汉?`→`汉` 判为纯排版；要求默认保留 ASCII `?`/`!`，中文句读放行限定到明确的全角标点与可验证位置；补 `汉?`→`汉` 纯函数与真库提交、旧候选普通接受、编辑后接受、批量接受拒绝及零部分写入回归，同时保留中文句末标点正例。审计裁决：`？`→`?` 换算正例与「全角句读可忽略」逻辑不可共存 ⇒ 弃换算正例、保全角句读正例）。

- **Q120（P1）ASCII `?`/`!` 在汉字后翻转为默认保留**——`ai_audit._expression_context()` 的 CJK 分支改为 `return char in "?!"`：汉字在正则/代码里也是普通字符（`汉?` 量词、`值!` 逻辑非的书写变体），ASCII `?`/`!` 不再当断句丢弃，中文断句只由**全角**标点承担（`什么？`/`对的！`）。可忽略句读只剩两条：①左邻 CJK 汉字的**全角** `！？`；②全角 `？` 且左邻全角 `）`（`（已修正）？`）。两层同源不变：提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选、批量）共用 `_changed_evidence_fields`，错误码 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点保持改题/写引用之前 ⇒ 拒绝零部分写入。
- **测试**：SQLite 白名单表负例补 3 条（`汉?`→`汉`、整句删量词、`？`→`?` 换算）并翻转 1 条（`求 (5)! 的值。`→`求 (5)! 的值?`），正例收窄替换为删全角 `？`；新增 `test_cjk_char_regex_quantifier_stem_rewrite_rejected`（validate/submit 拒且 `staged_count=0`、旧候选 accept 与 `accept_edited` 双拒且候选保持 pending、题干/答案/引用零写入；删全角 `？` 无引用可提交），三处既有用例放行样本同步收窄（含 Q116 用例的换算样本改为删除）。真库新增 `test_no_citation_cjk_quantifier_rewrite_rejected_on_postgres`（专用 chunk 93156 先行建立 `汉?` 来源）五形态：提交拒、旧候选 accept 拒零写入、`accept_edited` 按终稿拒、批量拒（`accepted_count=0`）、删全角 `？` 候选无引用 accept 成功且 93156 保留（`citations_copied=0`、`removed=0`）；Q117/Q118/Q119 真库正例 c 同步收窄。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **814 passed / 23 skipped / 286 subtests**；`ruff check app tests ../scripts` 与 `compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**。无新迁移（head 保持 `042`）。

完整判定待审计复核（「ASCII `?`/`!` 一律保留、可忽略句读只剩全角两条例外」的口径按审计方向划定，供审计方复核）。

## 2026-10-04 第二十三轮独立审计

复核工作树中的 Q119 整改，详见 [第二十三轮审计报告](./requirements/AiFoundationTwentyThirdAuditReport.md)。专用隔离 PostgreSQL 全量 812 passed / 23 skipped / 281 subtests，前端 102 passed，Ruff/compileall/vue-tsc 通过，Alembic `042`。Q119 指定正则 `(a)?` 与前置否定 `!(x)` 路径已正确拒绝；新增 Q120（P1）：白名单仍将汉字后的 ASCII 正则量词 `汉?`→`汉` 判为纯排版。真库复现无引用候选删除 `?` 后获接受，答案与支持 `汉?` 的正式来源不变。**AC-AI-32 与 P5 整体仍不签收**；生产 AI 开关保持关闭。本轮仅更新审计文档，业务代码与既有测试不变。

## 2026-10-04 第二十二轮审计整改：Q119

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第二十二轮审计报告](./requirements/AiFoundationTwentySecondAuditReport.md)（Q119：`_expression_context()` 让正则可选量词 `(a)?`→`(a)`、前置否定 `!(x)`→`(x)` 仍被无引用排版白名单误放行；要求 ASCII `?`/`!` 默认按表达式语义保留、中文句读只留可机械确认的全角句末例外，并注意宽度折叠会先抹掉 ASCII/全角区别；补正反样本与真库拒绝/零部分写入回归）。

- **Q119（P1）`！？!?` 翻转为默认保留**——`ai_audit._expression_context()` 的兜底分支改为**默认保留**（未命中不再当句读丢弃），可忽略例外只剩两条：①左邻 CJK 汉字（`什么？`/`对的！`）；②全角 `？` 且左邻全角 `）`（`（已修正）？`）。配套：`!`/`！` 的表达式符号邻接集合补**开括号**（`_EXPRESSION_NEIGHBORS` = `()[]{}<>+-*/^%="`，`!(x)` 右邻 `(` 命中）；`_typography_shape()` 改为逐字符迭代**原文本**（邻居取自原文本，保留字符输出时才 `_fold_width`）——判定不再建立在先折叠的字符上，ASCII `)` 与全角 `）` 的区别得以保留（`(a)?` 的正则量词与 `（已修正）？` 的断句装饰分流）。两层同源不变：提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选、批量）共用 `_changed_evidence_fields`，错误码 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点保持改题/写引用之前 ⇒ 拒绝零部分写入。既有正反样本全部保持（`…零度？`→`…零度?` 放行、`（已修正）？` 放行、`（已修正）！` 拒绝）。
- **测试**：SQLite 白名单表补 3 反例（`(a)?`/`!(x)`/`a?b:c`）与 3 正例，新增 `test_regex_quantifier_and_negation_stem_rewrites_rejected`（validate/submit 拒且 `staged_count=0`、旧候选 accept 拒且题干/答案/引用零写入、放行样本无引用通过）。真库新增 `test_no_citation_regex_quantifier_rewrite_rejected_on_postgres`（专用 chunk 93155，先经带引用候选把答案 B→A 建立与题干匹配的来源）六形态：提交拒、旧候选拒零写入、`accept_edited` 按终稿拒、批量拒（`accepted_count=0`）、`!(x)` 双拒、白名单变换接受成功且 93155 保留（`citations_removed=0`）。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **812 passed / 23 skipped / 281 subtests**；`ruff check app tests ../scripts` 与 `compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、Vitest **102 passed**。无新迁移（head 保持 `042`）。

完整判定待审计复核（「全角 `？` 紧跟全角 `）`」例外口径按审计方向划定，供审计方复核）。

## 2026-10-04 第二十二轮独立审计

复核工作树中的 Q118 整改，详见 [第二十二轮审计报告](./requirements/AiFoundationTwentySecondAuditReport.md)。专用隔离 PostgreSQL 全量 810 passed / 23 skipped / 275 subtests，前端 102 passed，Ruff/compileall/vue-tsc 通过，Alembic `042`。Q118 指定阶乘反例 `(5)!`→`(5)` 已正确拒绝，Q117 真库夹具初始来源与题干对齐；新增 Q119（P1）：排版白名单仍将正则可选量词 `(a)?`→`(a)` 与前置否定 `!(x)`→`(x)` 判为纯排版。真库复现无引用候选删除 `?` 后获接受，答案与支持旧正则的正式来源不变。**AC-AI-32 与 P5 整体仍不签收**；生产 AI 开关保持关闭。本轮仅更新审计文档，业务代码与既有测试不变。首次全量测试的保留域名用例受环境代理影响失败，清除代理后全量通过。

## 2026-10-04 第二十一轮审计整改：Q118

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第二十一轮审计报告](./requirements/AiFoundationTwentyFirstAuditReport.md)（Q118：`_IGNORABLE_IF_SENTENCE` 含 `!`，`_typography_shape()` 仅在最近非空白邻居是 ASCII 字母/数字时保留它——括号后阶乘 `(5)!`→`(5)`、非 ASCII 数字 `٥!`→`٥` 被当句读删除；要求默认保留 ASCII `!` 或把忽略限制在可确认的句末用法，补数学式正反边界与初始来源匹配的真库回归）。

- **Q118（P1）句读保留条件补表达式符号语境**——`ai_audit._typography_shape()` 的 `！？!?` 分支改调
  `_expression_context(char, left, right)`（邻居取最近非空白字符）：①任一邻居为 ASCII 字母/数字
  （`n!`）、**任意**数字（含非 ASCII 数字 `٥` 与上标/下标 `²`/`₂`）、或非 CJK 字母（`α`）即保留
  （`٥!`、`α!` 不再被误删）；②**仅 `!`** 追加表达式符号规则——邻居命中 `)]}=<>+-*/^%`
  （`_EXPRESSION_NEIGHBORS`，frozenset）即保守保留：阶乘 `(5)!`、不等号 `(5)!=120`、句中括注后 `！`。
  **非对称设计**：`?` 不套用表达式符号规则（中文括注后的 `（已修正）？` 是断句装饰，`?` 的运算符
  用法右侧本就是操作数）。CJK 邻接（`什么？`/`对的！`）与句末/空白照旧忽略；既有正样本保持放行。
  两层同源不变：提交侧 `_validate_item` 与审批侧 `decide_proposal`（含 `accept_edited` 终稿、旧候选）
  共用 `_changed_evidence_fields`，错误码 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点保持改题/写引用
  之前 ⇒ 拒绝零部分写入。
- **测试**：SQLite `test_ai_review.py` 白名单表补 6 反例（`(5)!`/`（5）！`/`٥!`/`α!`/`(5)!=120`/
  `（已修正）！`）与 3 正例，新增 `test_factorial_stem_rewrite_without_citations_rejected`
  （validate/submit 拒且 `staged_count=0`、legacy 候选 accept 拒且题干/答案/引用零写入、白名单变换
  放行）。真库新增 `test_no_citation_factorial_stem_rewrite_rejected_on_postgres` 三形态（提交侧拒、
  旧候选 accept 拒零写入、白名单变换接受且 `citations_removed=0`）；Q117 真库夹具按要求调整——
  初始来源改用专用温度 chunk 93153 且先设题干再建引用，初始原文与题干一致。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **810 passed / 23 skipped / 275 subtests**；
  `ruff check app tests ../scripts` 与 `compileall -q app` 通过；前端 `vue-tsc -b --noEmit` rc 0、
  Vitest **102 passed**。无新迁移（head 保持 `042`）。

完整判定待审计复核（`!`/`?` 非对称保留为施工方语义决策，供审计方复核）。

## 2026-10-04 第二十一轮独立审计

复核 `eece863` 的 Q117 整改和 `d337ad7` 的哈希归一化加固，见 [第二十一轮审计报告](./requirements/AiFoundationTwentyFirstAuditReport.md)。独立门禁：专用真库全量 808 passed / 23 skipped / 266 subtests，前端 102 passed，Ruff/compileall/vue-tsc 通过，隔离库 Alembic `042`。Q117 的负号、上标指定路径通过，哈希收窄方向合理；新增 Q118（P1）：括号后的阶乘符号被排版白名单忽略，真库复现无引用候选把 `(5)!` 改成 `(5)` 后获接受并继承旧正式来源。AC-AI-32 与 P5 整体不签收；生产 AI 开关保持关闭。本轮仅更新审计文档，业务代码与既有测试不变。

## 2026-10-04 复核前自查加固：同类 NFKC 扫雷 + 边界用例

非审计要求，属复核前主动加固（判定权在审计方）。同类扫雷发现哈希归一化 `source_extract.normalize_for_hash` 仍在做广义 NFKC（`2²`≡`22`、`℃`≡`°C`），已收窄为与 Q117 同一条白名单（全角 ASCII 宽度折叠 U+FF01–FF5E + 空白折叠）；`_excerpt_issue`/`_changed_evidence_fields`/`_typography_shape` 核对无同类漏拦。Q117 白名单边界用例 13→19 例（U+2212 减号、U+2010/U+2011 连字符、NBSP 数值分隔、U+00D7 乘号、U+FF0D/U+FF05 宽度折叠），哈希补 3 例兼容折叠反例与表意空格容差。门禁：pytest **808 passed / 23 skipped / 266 subtests**、`ruff`/`compileall` 通过；无新迁移（head 保持 `042`）。详见台账 §3.57。

## 2026-10-03 第二十轮审计整改：Q117

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第二十轮审计报告](./requirements/AiFoundationTwentiethAuditReport.md)（Q117：`_typography_shape()`/`_is_typography_only()` 先广义 NFKC 再删全部 `P*` 标点——ASCII 负号（`Pd`）被删（`-5°C`≡`5°C`）、上标 `²` 经 NFKC→`2`（`2²=4`≡`22=4`）；要求改用明确的安全变换白名单）。

- **Q117（P1）纯排版判据改为安全变换白名单**——`ai_audit._typography_shape(text)` 重写为单遍
  扫描（返回值由 tuple 简化为 `str`），仅保留三类可机械判定且不丢语义的变换：
  1. **宽度折叠**仅覆盖全角 ASCII 变体（U+FF01–U+FF5E → 对应 ASCII）；其余字符原样保留，
     不再做广义 NFKC；
  2. **空白**按 run 折叠删除，唯一例外：左右最近非空白邻居均为数字时按**数值分隔符**保留
     标记 `" "`（`1 000`≠`1000`）；
  3. **句读装饰**：`。` 仅两侧均为数字时保留（`0。5`≠`05`），其余忽略；`！？!?` 仅当两侧均
     非 ASCII 字母/数字时忽略（`n!`、`a?b:c` 保留符号语义）。
  负号、小数点、斜杠、百分号、乘号、逗号、℃、上下标（`²`/`₂`）等一律**保留语义**：
  `-5°C`≠`5°C`、`2²=4`≠`22=4`、`H₂O`≠`H2O`、`0.5`≠`05`、`1,000`≠`1000`、`20℃`≠`20°C`；
  既有正样本（追加 `。`、`？`→`?`、`1`→`１`、空白删除、宽度折叠）保持放行。
  两层同源不变：提交侧 `_validate_item`（validate/submit 共用）与审批侧 `decide_proposal`
  （accept 取载荷、`accept_edited` 取 `edited_after` 终稿）共用 `_changed_evidence_fields`，
  错误码 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点保持改题/写引用之前 ⇒ 拒绝零部分写入。
- **测试**：SQLite `test_ai_review.py` 新增两项——
  `test_typography_whitelist_keeps_semantic_characters`（13 例正反白名单表：负号/平方上标/下标/
  小数点/千分位/数值空格/阶乘/℃ 均不等价，宽度折叠/空白/句读装饰等价）与
  `test_minus_sign_stem_rewrite_without_citations_rejected`（审计复现路径：改题干为 `-5°C` 后
  validate/submit 拒、legacy 候选普通 accept 拒且题干/答案/引用零写入、`？`→`?` 排版变换无引用
  放行）。真库新增 `test_no_citation_minus_sign_stem_rewrite_rejected_on_postgres` 三形态——
  先建 93151 正式引用 → 无引用删负号提交侧拒（`staged_count=0`）→ 旧候选普通 accept 被拒且
  题干/答案/引用零部分写入 → 白名单排版变换（`？`→`?`）无引用接受成功且 `citations_removed=0`、
  93151 保留。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **807 passed / 23 skipped /
  260 subtests**（较上轮 +3 项、子测试 +13）；`ruff check app tests ../scripts` 与
  `compileall -q app` 通过；`vue-tsc -b --noEmit` rc 0；Vitest **102 passed**（7 文件）。
- 无新迁移（head 保持 `042`）。

## 2026-10-03 第二十轮独立审计

复核 `e0bb132` 的 Q116 整改，见 [第二十轮审计报告](./requirements/AiFoundationTwentiethAuditReport.md)。独立门禁：专用真库全量 804 passed / 23 skipped / 247 subtests，前端 102 passed，Ruff/compileall/vue-tsc 通过，隔离库 Alembic `042`。Q116 普通改字/改考点指定路径通过；新增 Q117（P1）：纯排版判据删除负号、折叠平方上标，真库复现无引用候选把 `-5°C` 改为 `5°C` 后获接受并继承旧正式来源。AC-AI-32 与 P5 整体不签收，生产 AI 开关保持关闭。本轮仅更新审计文档，业务代码与既有测试不变。

## 2026-10-01 第十九轮审计整改：Q116

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第十九轮审计报告](./requirements/AiFoundationNineteenthAuditReport.md)（把 `content` 视为潜在事实字段：无引用时仅允许服务端可确定的纯排版变换，其余题干变化要求有效引用；提交与审批同一规则，覆盖普通接受、编辑后接受、批量接受和旧候选）。

- **Q116（P1）题干纳入同源证据判定**——`ai_audit._changed_evidence_fields(question, after)`
  把 `content` 按**潜在事实字段**处理：无引用候选仅当题干变化是服务端可机械判定的**纯排版
  变换** `_is_typography_only(before, after)` 时才放行，否则与 `answer`/`explanation`/`options`
  同等要求 citation。判据：两侧先 `NFKC` 宽度折叠 → 去掉全部空白 → 去掉标点（Unicode 类别
  `P*`，数学/单位符号 `S*` **保留**以拦截 `=`→`*` 之类的运算符改写），再比较**信息字符序列**
  与**数字串切分**（`re.findall(r"\d+", core)`）是否完全一致——标点搬运改数值（`0.5`→`05`、
  `1/2`→`12`）因数字串不同被拒。两层同源：提交侧 `_validate_item`（validate 与 submit 共用）
  与审批侧 `decide_proposal`（accept 取候选载荷、`accept_edited` 取 `edited_after` 终稿）共用
  判定，错误码复用 `CITATION_REQUIRED_FOR_EVIDENCE`；检查点位于 after 白名单校验之后、
  `_ensure_citations_current`/`_apply_to_question`/`_copy_citations` 之前 ⇒ 拒绝时题目、正式
  引用、候选终态**零部分写入**，批量由 SAVEPOINT 逐项隔离。**能力收窄（已文档化）**：无原文
  运行下题干字符级改写（错别字、语言改写等）不再能经 AI 流程自动接受，需管理员在题目编辑页
  人工完成。
- **测试**：SQLite `test_ai_review.py::EvidenceRequirementTests` —— 提交侧题干改考点、单字
  改写、数字串切分三类无引用拒绝样本 + 整项拒绝（`staged_count=0`），放行样本收敛为值未变
  `answer`、纯展示 `tags`、题干纯排版（追加句末标点、`？`→`?`、宽度折叠）；审批侧
  `accept_edited` 题干改写被拒、旧候选（直接插入、无引用、改题干）在 accept 与 `accept_edited`
  两路径均被拒且题干零写入；批量用例增无引用改题干非法项，断言 `failed_count=2`、
  `CITATION_REQUIRED_FOR_EVIDENCE`、题干与答案零写入。既有用例同步改为纯排版载荷
  （`fix_candidate`、`test_before_snapshot_is_server_built`、真库 Q113/Q115 后缀）。真库新增
  `test_ai_review_live.py::test_no_citation_cannot_rewrite_stem_on_postgres` 三形态——先建
  93151 正式引用 → 无引用改题干提交侧拒（`staged_count=0`）→ 直接插入的旧候选普通 accept 被拒
  且题干/引用零写入 → 无引用纯排版改题干接受成功且 93151 保留（`removed=0`）。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **804 passed / 23 skipped /
  247 subtests**（注入 `AI_TEST_DATABASE_URL`，较上轮 +1 项真库用例、子测试 +8）；
  `ruff check app tests ../scripts` 与 `compileall -q app` 通过；`vue-tsc -b --noEmit`
  rc 0；Vitest **102 passed**（7 文件）；`git diff --check` 通过。
- 无新迁移（head 保持 `042`）。

## 2026-10-01 第十九轮独立审计

复核尚未提交的第十八轮工作树整改，见 [第十九轮审计报告](./requirements/AiFoundationNineteenthAuditReport.md)。独立门禁：专用真库全量 803 passed / 23 skipped / 239 subtests，前端 102 passed，Ruff/compileall/vue-tsc 通过，隔离库 Alembic `042`。Q115 对答案、解析、选项的指定路径通过；新增 Q116（P1）：无引用 `format_fix` 可将题干考点从牛顿定律改成质能方程，仍继承牛顿定律正式来源。AC-AI-32 与 P5 整体不签收，生产 AI 开关保持关闭。本轮仅更新审计文档，业务代码与既有测试不变。

## 2026-10-01 第十八轮审计整改：Q115

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第十八轮审计报告](./requirements/AiFoundationEighteenthAuditReport.md)（提交与审批两处按实际变更字段与变更后内容执行同源证据策略；补普通接受、编辑后接受与批量路径的零部分写入回归）。

- **Q115（P1）两层同源证据规则**——`ai_audit` 新增 `EVIDENCE_REQUIRED_FIELDS = ("answer",
  "explanation", "options")` 与共享判定 `_changed_evidence_fields(question, after)`
  （after 值与当前题值**实际不等**才算变更，值相等视为未变）。提交侧 `_validate_item`：非
  `suspected_issue` 候选无 citation 且改动证据字段 → `CITATION_REQUIRED_FOR_EVIDENCE`；
  审批侧 `decide_proposal` 在 after 白名单校验后、引用有效性复核与改题前用同一判定复拦
  （accept 取候选载荷、accept_edited 取 `edited_after` 终稿）。拒绝时题目、正式引用、候选
  终态**零部分写入**：单项抛 `ToolInputError` 不改态、批量折算逐项失败由 SAVEPOINT 隔离。
  `content`/`tags` 无引用仍可修改（Q113 保留语义，管理员 diff 复核）。前端
  `handleApiError` 增该错误码分支（提示 + 刷新列表）。
- **测试**：SQLite `test_ai_review.py::EvidenceRequirementTests` 4 项（提交侧三类证据字段拒绝 +
  值未变 answer 与 content/tags 放行；审批侧 `accept_edited` 改答案被拒且零写入、绕过提交
  校验直接插入的候选普通 accept 同样被拦；带引用改答案接受后引用整组替换；批量合法项成功 +
  非法项 SAVEPOINT 隔离）；真库
  `test_ai_review_live.py::test_no_citation_format_fix_cannot_change_answer_on_postgres`
  四步（先建 93151 支撑 A → 无引用改 B 提交侧拒 → content-only 候选编辑后接受改 B 被拒且
  零写入、原载荷 accept 通过 → 带 93152 引用的 answer_fix 接受、`copied=1 / removed=1`）。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **803 passed / 23 skipped /
  239 subtests**（注入 `AI_TEST_DATABASE_URL`，较上轮 +5 = 4 项 SQLite + 1 项真库用例）；
  `ruff check app tests ../scripts` 与 `compileall -q app` 通过；`vue-tsc -b --noEmit`
  rc 0；Vitest **102 passed**（7 文件）；`git diff --check` 通过。
- 无新迁移（head 保持 `042`）。

## 2026-09-30 第十八轮独立审计

复核尚未提交的第十七轮工作树整改，见 [第十八轮审计报告](./requirements/AiFoundationEighteenthAuditReport.md)。专用真库全量 798 passed / 23 skipped / 234 subtests，前端 102 passed，Ruff/compileall/vue-tsc 通过，隔离库 Alembic `042`。Q113/Q114 指定复现场景通过；新增 Q115（P1）：无引用 `format_fix` 可在普通接受或编辑后接受时改答案，却继承支持旧答案的正式引用。AC-AI-32 与 P5 整体不签收；生产 AI 开关保持关闭。本轮只更新审计文档，业务代码与既有测试不变。

## 2026-09-30 第十七轮审计整改：Q113 + Q114

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第十七轮审计报告](./requirements/AiFoundationSeventeenthAuditReport.md)（顺序：先明确无引用非事实性修改的引用继承规则并修 Q113，再让批次加载遵守当前 run 的响应序号以关闭 Q114）。

- **Q113（P1）引用继承规则**——`_copy_citations` 对**空引用候选早退**（`return 0, 0, 0`）：
  非事实类候选允许不带 citation，此时视为「本次不主张新依据」，原引用集合零写入、
  原样保留；事实/答案/解析类候选提交时强制携带 citation（`CITATION_REQUIRED_KINDS`），
  仍走 Q111 整组替换。SQLite `test_accept_without_citations_keeps_existing_citation_set`
  （accept/accept_edited × format/structural/language 四形态：`removed=0`、库内原行保留、
  读取接口一致）；真库 `test_accept_format_fix_without_citations_keeps_citation_set_on_postgres`
  （事实候选先建 1 行 → 无引用格式修正接受 → `removed=0`、93151 仍在、`GET /ai-review/citations` 一致）。
- **Q114（P2）批次/运行列表乱序守卫**：`loadBatches()` 增递增请求序号（`batchesRequestSeq`）——
  响应仅在序号匹配时写 `batches` 与 `loading`；`selectRun(null)` 清空路径推进序号使在途批次请求
  失效。按审计建议核对运行列表：`loadRuns()` 加同款 `runsRequestSeq` 守卫（刷新/翻页交错时
  旧响应不改写当前分页）。组件用例 `AdminAiReview.test.ts` 增 3 项（A/B 批次乱序复现场景、
  清空运行失效、运行列表刷新交错），该文件共 8 项。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **798 passed / 23 skipped /
  234 subtests**（注入 `AI_TEST_DATABASE_URL`，较上轮 +2 = 新增两项 Q113 用例）；
  `ruff check app tests ../scripts` 与 `compileall -q app` 通过；`vue-tsc -b --noEmit`
  rc 0；Vitest **102 passed**（7 文件，较上轮 +3 = 新增三项 Q114 用例）；定向真库
  `test_ai_review_live.py` 13 passed / 8 subtests。
- 无新迁移（head 保持 `042`）。

## 2026-09-30 第十七轮独立审计

复核尚未提交的第十六轮工作树整改，见 [第十七轮审计报告](./requirements/AiFoundationSeventeenthAuditReport.md)。独立门禁：专用真库全量 796 passed / 23 skipped / 230 subtests，前端 99 passed，Ruff/compileall/vue-tsc 通过。Q111 换 chunk 与 Q112 候选列表乱序指定路径通过；新增 Q113（无引用格式修正清空既有正式来源）和 Q114（旧运行批次响应晚返回覆盖当前批次）。P5 整体不签收；本轮仅更新审计文档，生产 AI 开关保持关闭。

## 2026-09-30 第十六轮审计整改：Q111 + Q112

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第十六轮审计报告](./requirements/AiFoundationSixteenthAuditReport.md)（顺序：先定 Q111 正式引用集合语义并补事务与读取契约，再修 Q112 请求响应守卫）。

- **Q111（P2）正式引用集合语义定案：当前依据集合**——`question_source_citations`
  整表即题目的**当前依据集合**；接受候选在同一审批事务内**替换整题引用集合**：
  本次未使用的旧行删除（不同 `(question_id, chunk_id)` 组合）、同
  `(question_id, chunk_id, ordinal)` 行替换版本/摘录（Q109 语义）、新键插入；
  历次接受的来源溯源走审计记录，不保留行级历史。`ReviewOutcome`、单项与批量
  REST 响应新增 `citations_removed`；模型与服务 docstring 同步契约。真库回归
  `test_switch_to_another_chunk_replaces_citation_set_on_postgres`：先接受
  chunk 93151（copied=1）→ 第二候选改用 93152 并接受 → `copied=1 / updated=0 /
  removed=1`、库内仅 1 行为 93152、`GET /ai-review/citations` 同步；SQLite 侧
  `test_switch_to_another_chunk_replaces_whole_citation_set` 同场景钉形状。
- **Q112（P2）乱序响应守卫**：`AdminAiReview.vue::loadProposals()` 增递增请求
  序号（`proposalsRequestSeq`）——发请求与清空视图都推进序号；响应仅在序号匹配时
  写列表/总数并清空选中，`loading` 归最新请求管控；`selectRun(null)` 清空路径同样
  推进序号使在途旧请求失效。组件用例 `AdminAiReview.test.ts` 增 2 项（审计复现：
  旧题库响应晚返回不覆盖运行视图；清空视图后晚返回不写列表），该文件共 5 项。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **796 passed / 23 skipped /
  230 subtests**（注入 `AI_TEST_DATABASE_URL`，较上轮 +2 = 新增两项 Q111 用例）；
  `ruff check app tests ../scripts` 与 `compileall -q app` 通过；`vue-tsc -b --noEmit`
  rc 0；Vitest **99 passed**（7 文件，较上轮 +2 = 新增两项 Q112 用例）；定向真库
  `test_ai_review_live.py` 12 passed / 8 subtests。
- 无新迁移（head 保持 `042`）。

## 2026-09-30 第十六轮独立审计

复核尚未提交的第十五轮工作树整改，见 [第十六轮审计报告](./requirements/AiFoundationSixteenthAuditReport.md)。独立门禁：专用真库全量 794 passed / 23 skipped / 230 subtests，前端 97 passed，Ruff/compileall/vue-tsc 通过。Q107～Q110 指定场景与 Q105 锁等待证据通过。新增 Q111（换用不同 chunk 后旧、新正式引用仍并列显示为当前）和 Q112（旧筛选请求晚返回覆盖新视图），P5 整体不签收。本轮只更新审计文档，生产 AI 开关保持关闭。

## 2026-09-30 第十五轮审计整改：Q107～Q110 + Q105 证据补强

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[第十五轮审计报告](./requirements/AiFoundationFifteenthAuditReport.md)、
> [第十四轮审计报告](./requirements/AiFoundationFourteenthAuditReport.md)（整改顺序 Q107→Q110→Q109→Q108→Q105）。

- **Q107（P1）旧候选 NULL 哈希放行**：审批对 `chunk_content_hash IS NULL` 的引用不再跳过正文比对，
  直接抛 `CITATION_HASH_MISSING`（409）——候选保持 pending、零部分写入；受控流程是「驳回后重新
  提交候选」（新候选带提交时哈希）。不采用升级时回填当前哈希（会把已变更内容伪装成旧证据）。
  真库：改写 chunk → 引用哈希置 NULL → 拒绝；驳回 + 重提交 → 接受成功、正式引用为新摘录。
- **Q110（P1）伪造摘录进正式引用**：新增共享核实 `_excerpt_issue`（剥首尾省略号后必须是 chunk
  正文逐字连续子串；空 → `CITATION_EXCERPT_EMPTY`，内部省略号或非子串 →
  `CITATION_EXCERPT_MISMATCH`），提交侧 `_validate_item` 与审批侧 `_ensure_citations_current`
  同源双防线；REST 映射 409。审核页两个引用表新增「原文预览」列（接口既有 `chunk_preview`）。
- **Q109（P1）二次接受保留旧摘录**：`_copy_citations` 对已存在的
  `(question_id, chunk_id, ordinal)` 行**替换** `excerpt` 与 `source_version_id`（不新增、
  不静默保留旧摘录）；`ReviewOutcome` 与单项/批量 REST 响应增加 `citations_updated`
  （新插入计 `citations_copied`，替换计 `citations_updated`）。真库：copied=1 → 改写正文/哈希
  → 二次接受 copied=0/updated=1、正式引用为最新摘录。
- **Q108（P2）审核页题库筛选依赖 run**：题库输入移到运行列表卡片头部（始终可见）；题库视图
  （`bankFilter`）与运行视图互斥——批次下拉隐藏、请求不带 `run_id`/`batch_id`、批量按钮禁用；
  选中运行行清空题库筛选；无 run 且无题库时清空列表。新增 3 项组件交互测试
  （`AdminAiReview.test.ts`：未选 run 跨运行查询、先选批次再切题库、选运行清题库）。
- **Q105 证据补强**：真库并发用例不再用睡眠猜时序——审批线程持锁后暂停 / 变更线程持锁后用
  `pg_blocking_pids`（AUTOCOMMIT 探测连接轮询；被探测 pid 在线程就绪前被一次性取值会误判
  "未阻塞"，改为循环内实时解析）钉住等待方向，两顺序 × 两变体共 4 个子用例；线程异常
  `BaseException` 统一收集并断言为空。
- **门禁（WSL，专用 `epcs-ai-test` PostgreSQL）**：pytest **794 passed / 23 skipped / 230
  subtests**（注入 `AI_TEST_DATABASE_URL`，含全部真库车道）；`ruff check app tests ../scripts`
  与 `compileall -q app` 通过；`vue-tsc -b --noEmit` rc 0；Vitest **97 passed**（7 文件，含新增 3）。
  定向真库 `test_ai_review_live.py` 11 passed / 8 subtests。
- ⚠️ **代理变量大小写坑**：本机 WSL 有小写 `no_proxy` 与 http(s)_proxy，只设大写 `NO_PROXY=*`
  会被小写变量覆盖，`.invalid` DNS 用例被代理接住误报 `EMBEDDING_HTTP_ERROR`；真库/全量跑法改为
  `env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u no_proxy -u NO_PROXY ...`。

## 2026-09-29 第十五轮独立审计：正式引用真实性

代码仍为 `807765f`，无新业务提交。定向真库审批 36 passed / 8 subtests；独立复现 Q109（同题同 chunk 二次接受后保留旧正式摘录）与 Q110（伪造摘录可被接受并写入正式引用）。Q107/Q108 未整改，Q105 锁等待证据待补；P5 整体不签收。详见 [第十五轮审计报告](./requirements/AiFoundationFifteenthAuditReport.md)。上轮对同一 HEAD 的全量结果为 793 passed / 23 skipped、前端 94 passed，本轮未重跑；生产 AI 开关保持关闭。

## 2026-09-29 第十四轮整改独立审计

复核 `807765f`，见 [第十四轮审计报告](./requirements/AiFoundationFourteenthAuditReport.md)。隔离库从空库升级至 `042`，pytest 793 passed / 23 skipped / 230 subtests，Vitest 94，Ruff/compileall/vue-tsc 通过。Q104/Q106 指定路径关闭；Q105 新候选通过，但旧 041 候选哈希 NULL 可在 chunk 改写后接受并写旧摘录（Q107，P1）。审核页跨 run 题库筛选依赖选中 run，且可携带旧批次条件（Q108，P2）。Q105 先审后改测试尚需确定性锁等待证据。P5 整体不签收；本轮只更新审计文档，生产 AI 开关保持关闭。

## 2026-09-29 第十四轮审计整改：Q104～Q106 + Q103 残余（迁移 041→042）

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。判定权在审计方。
> 审计依据：[AiFoundationThirteenthAuditReport.md](./requirements/AiFoundationThirteenthAuditReport.md)。

- **Q104（P1）同候选并发终态覆写**：锁后候选读取改
  `select(...).execution_options(populate_existing=True).with_for_update()`——锁前普通
  `db.get` 已把旧 pending 放进 identity map，不强制刷新的话第二会话会把已接受候选覆写为
  conflict。⚠️ 次生坑：`db.commit()` 默认 expire 属性，之后读 `item.status` 会重新 SELECT、
  与并发终态竞跑（审计观察到 `ok=True,status='conflict'`）——返回值 status 改在 commit **前**
  捕获。真库四形态：预读旧 pending 后 accept/accept、accept/reject、双线程 barrier 竞速、
  单项后批量。
- **Q105（P1）引用校验与提交间的 chunk 变更窗口**：**迁移 042**——
  `ai_proposal_citations.chunk_content_hash`（String(64) nullable），提交时记录 chunk 正文
  哈希；`_ensure_citations_current` 按 chunk ID 稳定排序逐一 `FOR UPDATE` 锁行后再校验
  （版本归属 + 快照 + 新增哈希比对 + 绑定行锁），锁持有至审批提交——`store_chunks` 原地
  改正文/重挂版本的窗口被锁+哈希双保险关闭。041 旧行为 NULL 跳过正文比对。真库用例：
  先改后审（正文/重挂 → `CITATION_STALE` 零写入）、先审后改（持锁提交成功，引用为接受时
  快照，变更随后生效）。
- **Q106（P1）批量重复 ID**：入口按整数归一化判重，重复抛 `DUPLICATE_ITEM_IDS`（422）；
  否则 results_by_id 归并会让第二轮的 ALREADY_REVIEWED 覆盖第一轮成功结果 → 报告全失败
  而库内已写入、缓存不失效。SQLite：纯重复/混合整批拒绝 + 合法批次缓存 spy 断言。
- **Q103 残余**：`batch_id` 筛选（服务层 + REST）、`GET /ai-review/batches?run_id=`、
  候选视图补 `batch_id`；页面批次下拉、题库 ID 筛选（跨 run 模式批量按钮禁用）与批次列。
- 第十五轮门禁全绿（归档 `2026-09-29-ai-fifteenth/`）：pytest 默认 693/119/185、注入
  789/23/230、unittest OK(117)、DRILL head 042、迁移车道 4、fullchain rc0、harness 22 项、
  vue-tsc rc0、Vitest 94。

---

## 2026-09-29 第十三轮审计整改：Q98～Q103（无新迁移，head 保持 041）

> 分支 `feature/ai-foundation`。生产三个 AI 开关保持 `false`。完整判定权在审计方。

- **Q98（P1）审批行锁**：`decide_proposal` 固定锁序——题目行 `SELECT … FOR UPDATE` →
  锁内 `with_for_update` 重读候选 → 状态 / run 归属 / base hash 全在锁内判定；
  `batch_decide` 按题目 ID 排序处理（结果按入参顺序返还），并发事务加锁全序一致。
  真库双会话双线程屏障用例（双轮换先手）：恰好一个 accepted、另一个锁内 `QUESTION_CHANGED`，
  最终题干与被接受会话一致。
- **Q99（P1）引用有效性前置复核**：`_ensure_citations_current()` 在改题**之前**逐条复核
  ① chunk 存在且版本归属未变、② 版本在运行快照 `ai_audit_runs.source_version_ids` 内、
  ③ 题库绑定当前启用（绑定行 `FOR UPDATE` 与并发解绑串行化）；失败 `CITATION_STALE`→409
  且零部分写入。⚠️ 首版把校验放在 `_apply_to_question` 之后，SQLite 实测暴露「失败后题目
  脏对象残留、二次决策哈希漂移」——部分写入必须排在所有校验之后，已重排。真库四态用例：
  禁用 / 解绑 / chunk 重挂版本 / 恢复后可接受。
- **Q100（P2）**：`require_run_id` 逐项校验 `item.run_id`，跨 run 失败 `RUN_ITEM_MISMATCH`
  且候选不消耗。
- **Q101（P2）**：`frontend/src/utils/proposalEdit.ts`——容器字段（options/tags，与后端
  `_AFTER_FIELD_TYPES` 同源）一律 JSON.parse，字符串字段原样；Vitest 5 项。
- **Q102（P2）**：`GET /api/v1/ai-review/citations?question_id=`（仅管理员）+
  审核页「当前正式引用」独立展示区。
- **Q103（P2）**：服务端 `bank_id`/`kind`/`risk_flag` 筛选（风险过滤 = JSON cast 文本后
  带引号元素子串匹配，PG/SQLite 一致）+ 前端 kind/风险下拉 + runs/proposals 双分页
  （20/页、50/页，服务端 total 驱动）。
- 定向回归：`test_ai_review.py` 22 passed、`test_ai_review_live.py` 7 passed + 2 subtests、
  Vitest 94 passed、vue-tsc rc 0、ruff 全绿。

---

## 2026-09-29 AI P5 审核链 + 自主恢复演练 + 容量基线（迁移 041，head 040→041）

> **2026-09-29 第十三轮整改独立审计**：本轮 P5 整改仍未整体签收。真库复现同一候选并发终态覆写 Q104、引用检查后的 chunk 变更窗口 Q105；重复批量 ID 使成功写入漏报并跳过缓存失效 Q106；批次/题库筛选 Q103 仍不完整。全量回归 782 passed / 23 skipped、前端 94 passed。详见 [第十三轮审计报告](./requirements/AiFoundationThirteenthAuditReport.md)。

> **2026-09-29 独立验收**：上述 P5 施工结果未获整体签收。真库双会话复现同题审批双成功并覆盖（Q98），资料解绑后仍可接受引用（Q99），批量跨 run 误接受（Q100）；前端数组编辑、正式引用读取和筛选分页另有 Q101～Q103。合成容量阈值与预设 HTTP 客户端恢复演练通过，真实模型/真实外部 Agent 证据待补。完整记录见 [P5 验收报告](./requirements/AiFoundationP5AcceptanceReport.md)。

> 分支 `feature/ai-foundation`，不进入发布候选。生产三个 AI 开关保持 `false`。

**P5 审核链（代码侧完成）**：

- 迁移 `041`：正式引用表 `question_source_citations`（题目/分块双 CASCADE，
  `(question_id, chunk_id, ordinal)` 唯一）——与暂存引用（RESTRICT）语义相反。
- 服务层 `ai_review.py` + REST `/api/v1/ai-review/*`（runs / proposals / decision /
  batch-decision；`QUESTION_CHANGED`→409；不挂 AI 开关）+ 前端 `AdminAiReview.vue`
  （路由 `/admin/ai-review`，后台菜单已加「AI 审核」）。
- 语义：base hash 冲突→409/conflict 不覆盖现题；批量 SAVEPOINT 逐项部分成功；
  风险标记候选拒绝批量接受；接受后同事务写题目+citations+状态，提交后失效统计缓存。
- 测试：SQLite 13 项 + 隔离库真库 3 项全绿。

**AC-AI-36 自主恢复演练**（`scripts/mcp_agent_recovery_drill.py`，6/6 PASS）：真实 HTTP
客户端两处断线注入（取页/提交响应丢失），仅凭 status + 客户端已知游标自主恢复 ×2，
页面 redelivered 幂等重放 + 丢失批次原样重放，DB 级 (question_id, kind) 零重复。
注意：`submit_audit_proposals` 的逐项 rejection **不是**工具级错误，客户端必须检查
`results[].status`（首跑静默吞掉全部 BASE_HASH_REQUIRED 的教训，已加留痕）。

**AC-AI-14 容量基线**（`scripts/ai_capacity_baseline.py`，2/2 PASS）：隔离库 10,000 资料 /
100,000 chunks / halfvec(2560) + HNSW，semantic 检索部分 **P95 15.93ms**（阈值 500ms），
keyword P95 353ms、hybrid P95 401ms；Q86 大批次（1,000 候选）status P95 15.9ms、
tracemalloc 峰值 ≤0.057MB、finish 34.5ms。

**性能坑（查询规划器，半精度向量检索通用）**：

1. `ORDER BY distance` 里加**任何第二排序键（tie-break）都会让 HNSW 索引序匹配失效**
   —— 纯单表查询也会退回全表 Seq Scan（10 万行 × 2560 维实测 550~640ms）。
   需要确定 tie 顺序时在应用层处理，不要写进 SQL。
2. 范围过滤与距离排序同条 SQL（宽 IN 列表 / IN 子查询 / EXISTS+ANY 均试过）同样会
   放弃索引路径。解法：单表索引序前缀 + PK 批量取归属 + 应用层过滤 + 单调加宽，
   并把 `hnsw.ef_search` 提到与批大小同档（默认 40，超过它索引只返回截断前缀）。

门禁与归档：`~/acceptance-archive/exam-system/2026-09-29-ai-capacity-baseline/`、
`2026-09-29-ai-recovery-drill/`。Alembic head 分支上为 `041`（`main` 仍 030）。

---

## 2026-09-29 AI P4 场景 3 双题反向移库加强（验收证据限度收口，无新迁移）

[第十二轮整改验收报告](./requirements/AiFoundationTwelfthFixAcceptanceReport.md) §3 指出：语句中场景只移动一道边界题，允许集合恰好覆盖其在库/不在库两种结果，单靠该测试不能证明多题并发变动下绝无混合快照。本段按其建议收口：

- 屏障事务在成员 `INSERT … SELECT` 等待窗口内**同一事务**提交两道边界题的**反向移库**：
  93005 移出 BANK、93999（id 更大）移入 BANK（成为新上界）。
- 成员集合改为**精确断言**两个完整快照之一：`{93001, 93005}`（启动快照）或
  `{93001, 93999}`（移库后快照）——两集合恰好是同一次提交的前/后形态，
  任何混杂形态（如 `{93001, 93005, 93999}` 或 `{93001}`）直接失败。
- 「多题并发变动下无混合快照」由此获得独立确定性证据，不再只由
  PostgreSQL 单语句快照语义背书；恢复函数同步覆盖 93999（回 OTHER_BANK）。

门禁归档 `~/acceptance-archive/exam-system/2026-09-29-ai-twelfth-fix2/` 全绿
（各项结果与第十二轮整改归档一致）。生产 AI 开关仍关闭，Alembic head 保持 `040`。

---

## 2026-09-29 AI P4 第十二轮整改验收（无新迁移）

[第十二轮整改验收报告](./requirements/AiFoundationTwelfthFixAcceptanceReport.md) 对 `ff1d0aa` 的 Q97 补证给出通过结论：隔离库真库文件 18 passed、全量回归 753 passed / 23 skipped，Ruff、后端编译及前端类型检查通过。移库提交在成员插入前/后的精确快照与锁等待 PID 绑定满足前轮判据。下文“语句中绝不混杂”的施工表述由单条 SQL 的语句快照语义支持；当前只有一道边界题变化，该测试本身不足以证明多题并发变动下绝无混合。生产 AI 开关仍关闭。

---

## 2026-09-29 AI P4 第十二轮审计复核（无新迁移）

[第十二轮审计报告](./requirements/AiFoundationTwelfthAuditReport.md) 确认 Q96 的条件过期更新收口原竞态；Q97 的 Q93/Q94 锁竞争证据有效，Q95 的移库账目仅证明线程曾提交，未证明提交穿插在某次启动的成员插入前后。下文第十一轮整改段保留施工记录；其“全部确定性交错”“实际发生过移入/移出”是当时施工判断，最新验收以本段及第十二轮报告为准。AI 开关继续关闭，Alembic head 保持 `040`。

---

## 2026-09-29 AI P4 第十二轮审计整改：启动快照确定性屏障与锁等待身份绑定（无新迁移，Q97）

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。生产三个 AI 开关保持 `false`，
> Alembic head 保持 `040`（本轮无新迁移，全部改动在 `backend/tests/ai/test_ai_mcp_audit_live.py`）。

第十二轮审计（§ 上方复核段）接受 Q96 收口与 Q93/Q94 锁竞争补证，指出 Q97 的两个证据缺口：
锁等待观测只按数据库筛选、未绑定目标会话；Q95 启动快照用例的移库账目只证明线程曾提交，
未证明提交穿插在任一次 `start_run` 的成员 `INSERT … SELECT` 前后。本轮整改：

1. **锁等待观测双身份绑定**：`_wait_for_blocked_session` 返回等待者 PID（超时 `None`），
   新增 `expected_blocker_pid`（等待者的 `pg_blocking_pids` 必须包含持锁方连接的
   `pg_backend_pid()`，测试里持锁线程先记 PID 再取 `FOR UPDATE`）与 `blocked_table`
   （等待者的**未授予锁**必须落在目标表上）。Q93 时序 A/B 与 Q94 两个分支的四处调用点
   全部绑定持锁方 PID——阻塞方/持锁方与阻塞点都有身份证据，不再可能是库里其他阻塞。
2. **启动快照三场景确定性屏障**（`test_start_snapshot_move_commit_barriers_on_postgres`，
   替换 `len(moves)>0` 时间碰撞取证）：
   - **提交在成员插入前**：屏障会话 `LOCK TABLE ai_audit_runs IN SHARE MODE` 挡住
     start_run 首条写语句（run 行 INSERT 需 RowExclusive），阻塞方 PID 绑定后移库提交
     → 成员精确等于移库后完整快照 `{93001}`，总数/上界从成员行派生逐项相等；
   - **提交在成员插入后**：屏障会话以非成员题 93999 的行锁开启并发事务（独立连接核实
     `idle in transaction`，事务横跨 start_run 全程），start_run 完整落库后才提交移库
     → 成员保持启动快照 `{93001, 93005}`，移库不回溯改写成员；
   - **提交落在成员插入语句中**：屏障会话 `LOCK TABLE ai_audit_run_questions IN SHARE MODE`
     挡住成员 INSERT…SELECT 本身（`blocked_table` 绑定等待落点，证明 run 行已插入），
     移库在该窗口内提交 → 成员集合必为**某一个完整快照**（语句级快照原子性，绝不混杂
     前后两态）。
   三场景工作线程经 `_run_in_thread` 收集异常，join 后断言零异常且 `is_alive` 为假。
3. 原 Q95 持续移库压力用例保留为不变量抽查（docstring 注明确定性取证已由屏障用例承担）。

**教训**：在一条连接上查询自己的 `pg_stat_activity.state` 恒为 `active`
（查询执行中）——要核实某会话的事务状态，必须用**另一条连接**探测。

---

## 2026-09-28 AI P4 第十一轮审计整改：惰性过期条件化与并发取证补强（无新迁移，Q96～Q97）

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。
> **无新迁移——Alembic head 保持 `040`**（Q96 是代码级过期写入语义修复、
> Q97 是测试取证补强）。`main` 仍是 `f6b47cd`、head 仍 `030`。
> 施工台账见 [`requirements/AiFoundationProgress.md`](./requirements/AiFoundationProgress.md) §3.36，
> 审计结论见 [`requirements/AiFoundationEleventhAuditReport.md`](./requirements/AiFoundationEleventhAuditReport.md)。

- **惰性过期改条件 UPDATE**（Q96）：`_refresh_run` 原先基于普通读取的
  旧快照盲写 `status='expired'` 并提交——这条路径在 `_own_run` 内、
  **run 行锁之前**，取页/收尾/候选提交/status/同键重放全部会经过，
  在 READ COMMITTED 下可能把并发提交的 completed 覆盖回 expired、
  或误过期刚恢复活跃的运行。现改为
  `UPDATE … WHERE id=:id AND status='running' AND last_activity_at=:读到的值`
  ——并发写入使 WHERE 不再匹配（rowcount=0），提交后 `db.refresh`
  按最新状态判断；锁外路径从此不可能覆盖并发终态或活动更新。
  真库用例三分支：① 旧 running 快照 + 并发终态提交 → 过期路径返回
  completed、落库仍 completed；② 旧 running 快照 + 并发活动时间提交 →
  保持 running 不误杀；③ 无并发时真过期仍落 expired（功能不回退）。
  用例注记：finish_run 自身的 `_own_run` 在活动时间越限后调用会先行
  过期——那是另一条正确路径（真过期优先于收尾），不属本竞态。
- **并发取证改为确定性交错**（Q97）：
  - 新增 `_wait_for_blocked_session`：轮询 `pg_stat_activity` 的
    `pg_blocking_pids`，确认当前库存在**真实阻塞在行锁上**的会话——
    Q93 时序 A 与 Q94 时序 1 的"后到者"都先被观测到已读旧状态并进入
    锁等待，主线程才释放先持锁者（替换原先 `sleep(0.3)` 碰时间）。
  - Q93 时序 B 与 Q94 时序 2（"先完成"分支）改为同样的构造：持锁方
    等待观测信号再提交，后到者锁后按最新状态行动；Q93 时序 B 用真实
    客户端重试模式——旧 cursor 收尾锁后得 `AUDIT_INCOMPLETE`（Q90
    语义顺带取证），重读 status 后按新 delivered 完整收尾（checked=2）。
  - 全部工作线程经 `_run_in_thread` 包装，join 后统一断言零异常。
  - Q95 移库线程记录每次已提交的归属变更（`moves` 账目），断言实际
    发生过移入/移出、成员 ID 集合 ⊆ 已知题集、从未移动的 93001 恒在
    成员内。
- **门禁归档** `~/acceptance-archive/exam-system/2026-09-28-ai-eleventh-fix/`：
  ruff/compileall rc0、pytest 默认、注入隔离库（tests/ai 真库 **17 项
  全绿**——新增 Q96 三分支用例）、unittest、迁移演练 **DRILL PASSED
  （head 040）**、迁移车道 **4 passed**、全链路演练 rc0、MCP harness
  **22 项 PASS**（T11 真实 HTTP 断线续跑复跑不回退）。

---

## 2026-09-28 AI P4 第十轮审计整改：run 事务边界统一与启动快照原子性（无新迁移，Q93～Q95）

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。
> **无新迁移——Alembic head 保持 `040`**（Q93～Q95 全部是代码级事务边界/快照语义修复）。
> `main` 仍是 `f6b47cd`、head 仍 `030`。
> 施工台账见 [`requirements/AiFoundationProgress.md`](./requirements/AiFoundationProgress.md) §3.35，
> 审计结论见 [`requirements/AiFoundationTenthAuditReport.md`](./requirements/AiFoundationTenthAuditReport.md)。

- **run 事务边界统一**（Q93/Q94）：新增 `_lock_run`（run 行
  `SELECT … FOR UPDATE` + `db.refresh`）作为取页/收尾/候选提交共用的
  串行化原语（SQLite 车道忽略 FOR UPDATE，退化为顺序执行、语义不变）。
  - `get_audit_page` 改**先锁后判**：状态判定移到锁后——等锁期间被
    并发收尾的运行在锁后重检到 completed/expired，同样 `RUN_CLOSED`，
    不再交付题目、改写游标或刷新活动时间（Q88 的门控从只覆盖顺序
    调用升级为覆盖并发语义）。
  - `finish_run` 在 `_own_run` 后先取同一行锁：并发双 finish 恰有一个
    真正写终态，另一个锁后看到 completed 走幂等重放。
  - `submit_proposals` 在重放检查之前取同一行锁：收尾先提交时新键
    `RUN_CLOSED` 且**零落库**（批次行也不留）；提交先完成时收尾锁后
    统计必然包含先落库的批次；锁后重放查询可见并发提交者的批次，
    同键幂等重放在 closed 后仍然可用（AC-AI-28）。
- **启动快照原子化**（Q95）：`start_run` 重构——run 先以
  `max_question_id=0`/`snapshot_question_count=0` 占位 flush，随后
  **单条** `INSERT … SELECT` 同时定上界（`id <= (SELECT max(id) …)`
  子查询与成员行同一条语句、PG 语句级快照）并冻结成员；
  `snapshot_question_count` 与 `max_question_id` 从**实际插入的成员行**
  派生（`count(*)`/`max(question_id)`）——冻结总数恒等于成员行数，
  原先「COUNT → INSERT」之间可被并发移库穿插出不一致的窗口不复存在，
  进度永不超分母。
- **真库新增 4 项双连接/并发用例**（`test_ai_mcp_audit_live.py`，
  tests/ai 真库 16 项全绿）：
  `test_page_after_concurrent_finish_is_closed_on_postgres`（收尾线程
  先持锁并 partial 收尾提交 → 取页锁后重检 `RUN_CLOSED`、两游标不变）、
  `test_finish_after_page_delivery_includes_page_on_postgres`（取页先
  提交 → 收尾确认整库交付 checked=2）、
  `test_submit_and_finish_race_serialized_on_postgres`（收尾持锁 →
  提交 `RUN_CLOSED` 且无批次行；先提交后收尾 `candidate_count=1`；
  completed 后同键重放 `replayed=true`）、
  `test_start_snapshot_matches_member_rows_on_postgres`（并发移库线程
  反复移动边界题 93005 制造穿插窗口，6 次 start_run 逐一断言
  总数==成员行数、上界==成员上界、交付 ≤ 分母）。
- **门禁归档** `~/acceptance-archive/exam-system/2026-09-28-ai-tenth-fix/`：
  ruff/compileall rc0、pytest 默认 **666 passed / 108 skipped / 185
  subtests**（新增 4 项在默认车道 skip）、注入隔离库 **751 passed /
  23 skipped / 222 subtests**、unittest **OK (skipped=106)**、迁移演练
  **DRILL PASSED（head 040）**、迁移车道 **4 passed**、全链路演练 rc0、
  MCP harness **22 项 PASS**（T11 真实 HTTP 断线续跑复跑不回退）。

---

## 2026-09-26 AI P4 第九轮审计整改：终态门控、并发行锁、失败事务、成员快照与真实 HTTP 断线（迁移 040，Q88～Q92）

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。
> **分支上的 Alembic head 已前进到 `040`**（新增 `ai_audit_run_questions`
> 成员快照表：`(run_id, question_id)` 复合 PK、旧行确定性回填、expand-only）。
> `main` 仍是 `f6b47cd`、head 仍 `030`。
> 施工台账见 [`requirements/AiFoundationProgress.md`](./requirements/AiFoundationProgress.md) §3.34，
> 审计结论见 [`requirements/AiFoundationNinthAuditReport.md`](./requirements/AiFoundationNinthAuditReport.md)。

- **终态取页门控**（Q88）：`get_audit_page` 开头强制 `run.status == "running"`，
  completed/expired（含惰性过期）取页一律 `RUN_CLOSED`——结束的运行只读保留，
  进度与统计走 `get_audit_status`，不再交付题目、推进游标或刷新活动时间；
  部分收尾后取页不再破坏 finish 同游标幂等重放。
- **同 run 并发取页行锁**（Q89）：游标判定前 `SELECT … FOR UPDATE` +
  `db.refresh`（SQLite 车道忽略 FOR UPDATE，行为退化为顺序执行、语义不变）。
  后到者在锁上等待，读到的 confirmed/delivered 已含先到者的交付；配合
  未确认页的幂等重取语义，**任一成功响应的 cursor 都不失效**。真库用例：
  双连接 Barrier 同 `cursor=0`、不同 `limit=1/2` → 同一已交付页、其一
  `redelivered=true`，回传后按剩余成员推进直至空页，全程无 `INVALID_CURSOR`
  （断言以实际交付页为基准，不依赖线程调度顺序）。
- **失败收尾不改状态**（Q90）：`finish_run` 重排为「prospective **只读**
  完整性校验 → 之后才赋值游标并 completed」，校验发生在会话尚无任何 run
  变更时；MCP 分发层 `except ToolInputError` 分支补 `db.rollback()`，失败
  工具的残留状态不再被审计提交夹带落库。SQLite 用 `db.expire_all()` 断言
  错误前后两游标与 status 不变；真库用例经 `_handle_payload` 请求入口断言
  isError 信封 `error.code=AUDIT_INCOMPLETE`，再开全新 Session 核对持久状态。
- **快照从冻结总数升级为冻结成员**（Q91）：迁移 `040` 建
  `ai_audit_run_questions`（`question_id` 无题目外键——删除/移库后成员行
  保留供 missing 披露；随 run CASCADE）。`start_run` 以 `INSERT … SELECT`
  一次性冻结启动时成员；取页、`checked_count`、`_live_counts` 全部改按
  「成员快照 ∩ 现存题目」查询——运行中移入的题目（无论 ID 高低）不在
  成员内，永远进不了旧 run；SQLite 低 ID 移入、移出+移入同时发生两用例，
  真库用例验证 missing/remaining 与 finish 完整性。
- **真实 HTTP 断线续跑取证**（Q92）：实测 harness `mcp_agent_live_test.py`
  新增 `phase_audit_resume`（T11a～T11f）：`_send_and_drop` 以原始 socket
  发送 `get_audit_page` 后**不读响应即断开**（发送后等待 0.5s 确保服务端
  读完 body 并提交——立即关闭会让 uvicorn 在读 body 阶段撞
  `ClientDisconnect`，工具从未执行，注入失真）；随后新连接按 status 轮询
  确认点前移 → 旧 cursor 幂等重取丢失页（`redelivered=true`）→ 确认后取
  空页 → finish completed 且 `checked=2`；各步 cursor 与最终题目 ID 集合
  写入报告 JSON `audit_resume`。harness 配套：seed 改**双令牌**
  （`sources:read` 供资料检索、`proposals:write` 供审计链——取页要求
  ≥ `questions:read`，单一令牌被 `SCOPE_NOT_ALLOWED` 拒绝）；工具级错误
  负载直接打到 stdout 便于取证排障。
- **门禁归档** `~/acceptance-archive/exam-system/2026-09-26-ai-ninth-fix/`：
  ruff/compileall rc0、pytest 默认 **666 passed / 104 skipped / 185 subtests**、
  注入隔离库 **747 passed / 23 skipped / 222 subtests**、unittest **OK
  (skipped=102)**、迁移演练 **DRILL PASSED（head 040）**、迁移车道
  **4 passed**（`014→head`、`023→head`）、全链路演练 rc0、MCP harness
  **22 项 PASS**。首轮归档保留三处失败现场不覆盖（注入车道 2 failed、
  harness 守卫拒生产库目标 rc=3），修因见台账 §3.34 与 §8。

---

## 2026-09-25 AI P4 第八轮审计整改：确认制游标、冻结分母、聚合统计与清理属主（迁移 039，Q82～Q87）

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。
> **分支上的 Alembic head 已前进到 `039`**（`ai_audit_runs` 加
> `confirmed_cursor_question_id` 与 `snapshot_question_count` 两列，旧行
> 确定性回填）。`main` 仍是 `f6b47cd`、head 仍 `030`。
> 施工台账见 [`requirements/AiFoundationProgress.md`](./requirements/AiFoundationProgress.md) §3.32，
> 审计结论见 [`requirements/AiFoundationEighthAuditReport.md`](./requirements/AiFoundationEighthAuditReport.md)。

- **游标改确认制**（Q82，AC-AI-36 的丢包恢复）：服务端进度只在**可恢复的
  确认点**推进。回传上一页 `next_cursor` = 确认已处理并索取下一页；
  提交成功但响应丢失时，重传手里已有的旧游标（= 已确认边界）会**幂等
  重取同一页**（`redelivered=true`，按 `(confirmed, delivered]` 的确定性
  ID 区间重放，进度不动）；倒退越过确认点/跳页仍被 `INVALID_CURSOR` 拒绝。
  `checked_count`、finish 完整性均基于已确认游标；`finish` 传最后交付
  游标时自动确认最后一页，运行完成后同游标重试幂等返回原终态
  （`replayed=true`，与批次重放同一语义）。
- **快照分母冻结**（Q87）：`start_run` 把快照题目总数冻结进行里
  （`snapshot_question_count`），运行中删除/移库不再静默缩小分母；
  消失的题目以 `missing_question_count` 单独披露，finish 完整性改为按
  「快照范围内尚未确认读取的**现存**题目数（`remaining_question_count`）」
  判定 —— 现存未读为 0 即完整，消失计数照报。
- **统计走 PG 聚合**（Q86）：`status`/`finish` 的候选计数在 PostgreSQL 上
  是单条聚合 SQL（`count(*) FILTER` + `risk_flags::jsonb @>`），不再把该
  run 的全部候选行物化进应用内存（批次键无数量上限，累计候选无界）；
  SQLite 测试车道保留有界流式循环，返回形状两车道一致。
- **after 嵌套结构校验**（Q85）：顶层类型之外，`options` 的键/值与
  `tags` 元素按题型结构检查（`AFTER_FIELD_STRUCTURE_INVALID`）——
  `{"tags":[1,"x"]}`、`{"options":{"A":{"nested":"x"}}}` 这类容器类型对
  但嵌套值错的载荷进不了暂存区；validate 与 submit 共用同一校验。
- **harness 清理属主边界**（Q84）：`purge_script_owned` 的令牌清理改为
  「harness 管理员属主 + `mcp_live_` 前缀标记」双条件（实测令牌由脚本
  自建、明文带标记；同名管理员签发给其他演练的令牌不再被误删）；候选链
  citations → items → batches → runs 按引用依赖**先**于题目/题库清理，
  RESTRICT 外键不再阻断、旧 run 不残留；真库用例
  （含同名管理员外部令牌不变、已有候选后重跑清理）在
  `tests/ai/test_mcp_agent_live_seed.py` 的 `PurgeScriptOwnedPostgresTests`。
- **门禁证据更正**（Q83）：第七轮归档 `gate-ruff-compileall.log` 实际含
  3 个 F401（台账当时误记"全绿"）。已删未用导入，重跑原 ruff 命令并记
  **独立退出码**（`gate-ruff.log`，rc=0）；原始失败日志保留在
  `2026-09-24-ai-seventh-fix/` 不覆盖，台账 §3.31 已更正并指向新证据。

---

## 2026-09-24 AI P4：MCP 审计运行与候选暂存（迁移 037/038，第七轮审计整改 Q75～Q81）

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。
> **分支上的 Alembic head 已前进到 `038`**（`037` 建审计运行与候选暂存四张表，
> `038` 给 `ai_proposal_batches` 加逐项结果存档列）。`main` 仍是 `f6b47cd`、head 仍 `030`。
> 施工台账见 [`requirements/AiFoundationProgress.md`](./requirements/AiFoundationProgress.md) §3.27～§3.31，
> 审计结论见 [`requirements/AiFoundationSeventhAuditReport.md`](./requirements/AiFoundationSeventhAuditReport.md)。

**MCP 从"四个只读工具"变成"十个工具"**（`/mcp` 的 `tools/list` 与白名单都以
`ai_mcp_tools.TOOL_NAMES` 为准）：

- 四个只读工具的 `search_bank_sources` / `read_source_chunks` 输入从 `bank_id`
  **收紧为 `run_id`**：可访问范围 = 审计运行启动时冻结的资料版本快照
  （AC-AI-26）。快照在**候选检索与排名之前**生效（`resolve_scope(snapshot_strict=True)`，
  Q76）——运行启动后新绑定的资料即使得分更高也不占 top_k 名额；
  快照即范围、不回查实时绑定：旧资料被停用不影响已启动的运行，
  search 与 read 对停用资料的语义一致；停用后**新开**的运行快照为空，
  两个工具都返回结构化 `unavailable`。
- 新增六个审计运行工具：`start_bank_audit` / `get_audit_page` /
  `validate_question_candidate` / `submit_audit_proposals` / `get_audit_status` /
  `finish_bank_audit`，全部只写暂存区（`ai_proposal_*`），正式写题/审批不存在
  （AC-AI-17 的 P4 收窄口径）。scope 层级：`proposals:write(3) ⊃ questions:read(2)
  ⊃ sources:read(1)`，validate/submit 需要 `proposals:write`。
- **游标是服务端状态**（Q77）：`get_audit_page` 的 cursor 必须等于服务端已推进
  到的游标（首次传 0，之后用 `next_cursor`），倒退/跳页被 `INVALID_CURSOR` 拒绝；
  `finish_bank_audit` 只接受与服务端一致的游标，完整性判定基于真实题目计数
  （`checked_count` vs `snapshot_question_count`），不用最大 ID 冒充题目数 ——
  题目 ID 有空洞时统计不漂移。`partial` 必须是严格布尔值。
- **统计与幂等在 PostgreSQL 上才算数**（Q75/Q78）：`risk_flags` 是 `json` 列
  （无相等运算符），统计走"按行取回 + 服务层计数"，两条车道同一条代码路径；
  批次/条目唯一约束冲突在 flush 阶段就有明确的冲突处理（条目用 SAVEPOINT
  隔离，冲突项改报 duplicate），逐项结果（含 rejected/duplicate）持久化在
  `ai_proposal_batches.item_results`，同键重放**原样**返回 —— 真库双连接屏障
  并发用例见 `tests/ai/test_ai_mcp_audit_live.py`。
- **候选载荷受白名单约束**（Q79）：`candidate.after` 只允许
  `content/options/answer/explanation/tags` 且逐字段类型检查；after 应用到原题
  副本后复检确定性规则 —— 引入新问题是 error，没修掉的原有问题降为
  `AFTER_PREEXISTING_ISSUE` 警告留人工复核；`candidate.before` 由服务端从当前
  题目构造，客户端伪造值被忽略。
- **实测 harness 的数据范围**（Q81）：`scripts/mcp_agent_live_test.py` 的种子
  改为按属主定向清理（`purge_script_owned`：管理员用户名 + 题库名前缀），
  每轮创建带随机后缀的新题库，不再全表删令牌/审计、不再覆盖固定 ID 题库；
  外部行不变由 `tests/ai/test_mcp_agent_live_seed.py` 钉住。

**门禁（本轮整改实测）**：迁移 `037 → 038` 于隔离测试库实跑；真库闭环
（start → 分页 → search/read → validate → 混合批次 submit → status → finish →
重放）+ 双连接并发幂等 6 项全绿（`test_ai_mcp_audit_live.py`）；
全量门禁数字见 `AiFoundationProgress.md` §3.31。

---

## 2026-09-23 AI 审计整改：持久化、worker、边界与覆盖核验（Q51～Q58）

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。
> **分支上的 Alembic head 已从 `034` 前进到 `035`**（新增 `ai_jobs.warnings`）。
> `main` 仍是 `f6b47cd`、head 仍 `030`，R11-S3 冻结项未动。
> 本轮起点是一次**静态**审计（[`requirements/AiFoundationAuditReport.md`](./requirements/AiFoundationAuditReport.md)），
> 结论是"不具备生产启用条件"；8 项发现（`AUD-AI-01～08` ↔ 需求池 Q51～Q58）已在代码侧全部关闭。
> 施工台账与逐条判据见 [`requirements/AiFoundationProgress.md`](./requirements/AiFoundationProgress.md) §3.16。

**运行形态新增了第二个进程：worker。**

- **`backend/app/ai_worker.py`**：`python -m app.ai_worker` 是任务消费者入口。
  `JobDispatcher` 按 `job_type` 分派 `extract` / `index` / `reindex`；抽取成功后**按功能开关与
  active profile** 决定是否排索引任务（并做在途去重，同一份工作不排两次）。
  `--once` 跑完队列即退出（CI/演练用），`--max-jobs`、`--poll-interval`、`--worker-id` 可调。
  `run_forever()` 的 SIGTERM/SIGINT **只置停止标志，不打断在跑的任务** ——
  被打断的任务会被心跳超时回收，等于白跑一遍。
- **Compose 新增 `worker` 服务**，挂在 `ai-worker` profile 下（`docker compose --profile ai-worker up -d`），
  与 backend 同镜像、同六个 `EMBEDDING_*`、同三个开关、**挂同一个原件卷**，
  `depends_on: db(service_healthy)`、`restart: unless-stopped`。
  只跑 backend 不带 profile 时，队列会一直停在 `queued` —— 这是刻意的：资料库与 worker 可以分开上。
- **心跳**：`ai_jobs.supervise_heartbeat()` 起一个**独立会话**的守护线程，每 30 秒把
  `heartbeat_at` 推到当前时间（`HEARTBEAT_STALE_SECONDS=300`，10× 余量）。
  独立会话是必须的：任务自己的会话可能长时间持着事务，用它去写心跳会把锁时间拉长。

**原件持久化（Q51）与备份/恢复。**

- 顶层新增独立具名卷 `source_documents`；`backend` 与 `worker` 都挂到
  `${SOURCE_STORAGE_ROOT:-/data/source_documents}`。**挂载目标与配置项由同一个变量插值**，
  所以"配置改了、挂载忘了改"这种漂移在结构上不可能发生。
- **备份/恢复要成对做**：`pgdata` 与 `source_documents` 必须同一批次备份/恢复。
  只恢复数据库会留下指向不存在原件的 `storage_key`，重处理与按页追溯都会失败；
  只恢复原件则库里没有版本行，等于文件被遗弃。原件的键是内容寻址的
  （`sha256/<前2位>/<64位>.<ext>`），所以**只增不改**，增量备份是安全的。
- **`scripts/ai_compose_assert.sh`** 把这个要求变成可执行断言：它读的是
  `docker compose --profile ai-worker config --format json` 的**渲染结果**（不是文件原文），
  逐条检查"每个声明了 `SOURCE_STORAGE_ROOT` 的服务都有该路径的挂载、挂载类型合法、
  具名卷已在顶层声明、**不与 db 的 `pgdata` 重叠**、存在 `app.ai_worker` 消费者"。
  已接进 `scripts/ai_switch_off_smoke.sh` 的收尾判据。
  ⚠️ **`docker compose config` 不渲染 profile 门控的服务**：不加 `--profile` 时
  worker 根本不在渲染结果里，那两条判断会静默变成空操作 —— 守卫的渲染口径必须与部署口径一致。

**任务提示与真实进度（Q53）。**

- `POST …/process` 与 `…/reindex` 现在**只做廉价探针**（`probe_source_structure()`：开容器 + 数页），
  正文抽取一行都不在 HTTP 请求里做。响应字段由 `warnings` 改成 `probed_page_or_block_count` ——
  名字就是"探针数"，不要把它当抽取结果读。
- 抽取期的提示（含"该项由 worker 完成"这类说明）落到迁移 **`035`** 新增的
  `ai_jobs.warnings`（JSON 列，`MAX_WARNING_CHARS=500` 截断，`MAX_WARNINGS=20` 上限）。
  用 JSON 而不是分隔符拼接的 Text：提示里可能出现任何分隔符。
  管理端「AI 资料库」页在失败框下方渲染这些提示，任务标题上带"（N 条提示）"。

**四条边界口径（Q54/Q55/Q56/Q57），评审会问。**

- **去重边界是"一份逻辑资料"，不是"整个库"**：新建资料接口在**创建 `SourceDocument` 之前**
  调用 `assert_content_unowned()`，命中即拒绝（`SOURCE_CONTENT_ALREADY_EXISTS`，
  context 里带 `existing_document_id`），因此不会留下没有 current version 的孤儿资料；
  给既有资料加版本时按 `document_id` 判定复用，跨资料一律拒绝。
- **按 ID 读原文与检索共用同一个可用范围函数**（`ai_search.bank_source_state()`）：
  停用绑定、未就绪版本一律读不到。读取**不传 `profile_id`** —— 读的是原文，不需要向量，
  所以"换过 profile 没重建"不影响按 ID 读。
- **鉴权失败不写 bearer 的任何子串**，一律写固定匿名标记 `(anonymous)`；
  `arguments` 形状错误与未知方法也各记一条 `denied` 审计。
- **profile 启用前核验覆盖度**：目标 profile 必须对每个可检索版本的**全部**当前 chunk
  都有向量，且 `text_hash` 与当前模板渲染出来的文本一致，否则
  `EMBEDDING_PROFILE_INCOMPLETE` 拒绝启用。于是 §5.5 的顺序被机制强制住：
  `create_profile()` → **`rebuild_profile()`** → `activate_profile()`。
  检索热路径只比向量**条数**（一条带索引的 GROUP BY，AC-AI-14 要求 P95 < 500ms），
  `text_hash` 的新鲜度放在启用这个**冷路径**上把关 —— 这处不对称写在两处函数文档串里。
- **版本号并发（Q58）**：取号前 `SELECT … FOR UPDATE` 锁住对应 `source_documents` 行
  （`lock_document_row()`，只在 PostgreSQL 上发语句），并发上传依次拿到 1、2；
  真撞上唯一约束时翻成带码的 `SOURCE_VERSION_CONFLICT` / `SOURCE_CONTENT_ALREADY_EXISTS`，
  不再是 500，且**不删内容寻址的文件**（赢家正引用着同一个文件）。

**门禁（本轮实测，原始输出归档于 `~/acceptance-archive/exam-system/2026-09-23-ai-audit-fix/`）**

| 车道 | 结果 |
|---|---|
| `pytest`（默认） | **566 passed / 79 skipped / 148 subtests** |
| `pytest`（注入隔离测试库） | **378 passed / 83 subtests** |
| `pytest tests/ai`（含 39 项真库） | 全绿 |
| `unittest discover` | **Ran 641 — OK (skipped=77)** |
| `ruff check app tests ../scripts` / `compileall` | `All checks passed!` / rc 0 |
| 前端 `type-check` / `test` / `build` | vue-tsc 退出 0 / **89 passed** / 构建成功 |
| `ai_migration_drill.sh` | **DRILL PASSED**（head `035`、`035 ↔ 034` 往返、判据 a/b/c/d 全过、public 表 28） |
| `ai_switch_off_smoke.sh` | **SMOKE PASSED**（判据甲/乙 + 本轮新增的原件卷断言） |
| `ai_compose_assert.sh` | **COMPOSE ASSERT PASSED** |

- **生产影响为零**：未接线 pgvector 镜像到 compose、未动 `exampracticesystem_pgdata`、
  未改 `main`、未启用任何 AI 开关；实测全部发生在隔离测试库与一次性临时目录。
- ⚠️ **真库车道的清理必须记账式**：原件内容寻址，漏删一行会让下一次跑到同一份内容时
  撞上 `SOURCE_CONTENT_ALREADY_EXISTS` —— 失败信息指向 Q54，实际是测试没扫干净。
  写新真库用例时照 `tests/ai/test_source_documents_live.py` 的做法记 document id 精确删除。

---

## 2026-09-23 AI 接入 P3：MCP 令牌、`/mcp` 只读端点与审计

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。**分支上的 Alembic head 已从 `033`
> 前进到 `034`。** 台账见 `requirements/AiFoundationProgress.md` §3.14。

- **迁移 `034_ai_mcp_tokens.py`**：§5.9 的 `mcp_access_tokens`（只存 **SHA-256 哈希** +
  展示前缀 + 所有者 + scope + 过期/撤销/最后使用）与 `mcp_audit_events`
  （调用者 / 工具名 / 资源 ID / 状态 / 耗时 / 返回条数 —— **字段就是白名单**，
  query 全文、chunk 正文、令牌明文想记也塞不进去，AC-AI-19 的形状保证）。
  审计事件与令牌行是 `ondelete=SET NULL` 的弱关联 + 冗余 `token_prefix`：
  物理删除令牌时审计历史必须幸存。
- **为什么手写 JSON-RPC 而不引官方 `mcp` SDK**：§10.1 只要求 Streamable HTTP +
  挂 FastAPI + 业务下沉 service；P3 的工具面是四个只读工具、无 SSE 推送、无会话状态，
  恰好是「无状态 JSON 应答」这一档最薄的切片。仓库一贯零新增依赖（P2 用 stdlib urllib），
  SDK 换来的 SSE/OAuth/会话管理在局域网第一阶段一样用不上，而**工具白名单（AC-AI-17）
  用一张 schema 表 + dict 分发就能逐条测试**，SDK 反而把"到底暴露了什么"藏进注册器。
  协议覆盖：`initialize` / `notifications/initialized` / `ping` / `tools/list` /
  `tools/call`，响应一律 `application/json`（规范允许 JSON 或 SSE 二选一），
  无状态服务器不维护 `Mcp-Session-Id`。
- **四个只读工具**（P3 子集）：`resolve_bank`（重名 `ambiguous` 不自动选，AC-AI-16）、
  `get_bank_ai_context`（§8.1 五态 + §8.2 能力矩阵）、`search_bank_sources`
  （委托 P2 的 `ai_search`，无资料返回结构化 `unavailable` 而非空结果，§8.3）、
  `read_source_chunks`（一次 ≤20、只读**绑定版本内**的 chunk；不存在与"属于别的题库"
  对外同报 `out_of_scope`，不给探测信号，AC-AI-18）。
  ⚠️ **run_id 与 P4 的边界**：§10.2 给 search/read 写的输入是 `run_id`（审计运行快照），
  但运行表是 P4 的；P3 以**题库绑定**收口（输入 `bank_id`），P4 落地快照后收紧为
  run_id ∩ 绑定 —— 边界只会更紧不会更松。已写进工具 service 文档串。
- **鉴权链**：`MCP_ENABLED` 闸门（503）→ Bearer 校验（401，四种稳定 reason：
  `MALFORMED` / `UNKNOWN` / `REVOKED` / `EXPIRED`）→ 协议处理 → scope 检查
  （P3 全部工具需要 `sources:read`，错 scope 得 `SCOPE_NOT_ALLOWED`）。
  **鉴权失败也写审计（`denied`），但错误响应与审计都不回显令牌的任何部分** ——
  连前缀都不给，不教别人"这把钥匙长什么样"。`expires_at` 默认 30 天，
  永不过期必须显式选择（把"这把钥匙不会过期"变成有意识的决定）。
- **令牌管理 REST**（§11.1）：`POST/GET/DELETE /api/v1/mcp-tokens`，
  管理员 + `MCP_ENABLED` 闸门（关掉 MCP 后就不应该还能发新钥匙）。
  创建响应是**明文唯一出现的一次**；`DELETE` 是撤销（`revoked_at` 留痕），不物理删除。
- **前端「MCP 访问」页**：`AdminMcpAccess.vue`（路由 `/admin/mcp-access`）——
  创建（scope/有效期）、明文一次性弹窗 + 复制、列表（前缀/状态/最后使用）、撤销确认；
  503 + `FEATURE_DISABLED` 渲染为说明而非报错。
- **坑与修复**：SQLite 车道 `DateTime(timezone=True)` 读回 **naive** datetime，
  与 aware 的当前时间比较直接 TypeError —— 在模型比较入口统一按 UTC 归一化
  （`_aware`），两条车道行为一致；`ai_switch_off_smoke.sh` 的判据乙路径清单
  沿用 P1 的 5 条资料库路径，**MCP 路径的关闸拦截由契约测试直接钉住**（503 + code）。

**门禁（本轮实测）**

| 车道 | 结果 |
|---|---|
| 迁移演练 `ai_migration_drill.sh` | **DRILL PASSED**（head `034`、public 表 26 → 28、判据 a/b/c/d 全过） |
| 关闸烟测 `ai_switch_off_smoke.sh` | **SMOKE PASSED**（空库 → `034` 由应用 lifespan 完成、判据甲乙全过） |
| `pytest`（默认） | **528 passed / 71 skipped / 144 subtests** |
| `pytest`（注入 `AI_TEST_DATABASE_URL`） | **576 passed / 23 skipped / 171 subtests**（P2 的 19 项 + P3 的 12 项真库用例全绿） |
| `pytest tests/ai/test_ai_mcp_live.py`（真库单跑） | **12 passed / 10 subtests** |
| `unittest discover` | **Ran 594 — OK (skipped=69)** |
| `ruff check app tests ../scripts` / `compileall` | `All checks passed!` / rc 0 |
| 前端 `type-check` / `test` / `build` | vue-tsc 退出 0 / **89 passed** / 构建成功 |

- **⚠️ AC 口径**：AC-AI-15（无令牌/错 scope/过期/撤销均被拒）、16（ambiguous）、
  17（白名单无写工具）、18（不跨题库/不读任意路径）、19（审计无令牌/原文/答案）
  均有自动化测试；**AC-AI-20 的"注入不扩大 scope"在 P3 落实为机制面**
  （无写路径 + 白名单 + 审计不含正文），其完整判定含 proposal 审核交互，属 P4。
  实际经 Nginx + 内部 CA HTTPS 暴露属**部署侧**，compose 未接线前只存在于测试环境。
- **生产影响为零**：未接线 pgvector 镜像、未动 `exampracticesystem_pgdata`、
  未改 `main`（仍 `f6b47cd`）、生产 `MCP_ENABLED` 等三个开关保持 `false`。

---

## 2026-09-23 AI 检索 P2：embedding 表、服务层与混合检索

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。**分支上的 Alembic head 已从 `032`
> 前进到 `033`。** 台账见 `requirements/AiFoundationProgress.md` §3.13。

- **迁移 `033_ai_embedding_tables.py`**：§5.5 的 `embedding_profiles`（部分唯一索引
  `uq_embedding_profiles_single_active`，`postgresql_where=is_active`，保证至多一个 active）
  与 `chunk_embeddings`（`halfvec(2560)`，FK 级联删除，`(chunk_id, profile_id)` 唯一）。
  HNSW 索引用**原生 SQL** 建（`op.create_index` 表达不了 `USING hnsw (列 opclass) WITH (...)`），
  opclass 绑定余弦。**为什么必须是 halfvec**：实测 `vector(2560)` 建不出 HNSW
  （`column cannot have more than 2000 dimensions for hnsw index`），`halfvec(2560)` 可以 ——
  §5.5 选 `halfvec` 不是偏好而是硬约束；半精度往返误差实测 `1.208e-04`。
- **三个新服务**（互不依赖 HTTP 框架，测试可整层替换）：
  - `ai_embedding.py` —— llama.cpp（OpenAI 兼容）客户端，stdlib `urllib`（延续仓库零新依赖选择）。
    错误全部编码化（`EMBEDDING_DISABLED / NOT_CONFIGURED / DIMENSION_MISMATCH / TIMEOUT /
    UNREACHABLE / HTTP_ERROR / INVALID_RESPONSE / COUNT_MISMATCH / NON_FINITE`），
    重试只给可重试错误（5xx/429/网络类），4xx 立即抛 —— 配置错误不能靠重试掩盖。
    `EMBEDDING_BASE_URL` **刻意无默认值**：未配置时 `require_available()` 直接
    `EMBEDDING_NOT_CONFIGURED`，而不是"看起来能用"。
  - `ai_search.py` —— keyword / semantic / hybrid（RRF k=60）。范围限定是**交集**：
    题库绑定版本 ∩ 审计快照版本，只交不并；默认 8 条、上限 20、有界摘录 ≤320 字、
    绝不返回整份文档（§7）；`degraded` 必带原因码；`embedding_ms` 与 `search_ms` 分开上报。
    **降级不对称是设计决定**：keyword 容忍 stale（关键词本就不依赖向量）、hybrid 降级带原因、
    semantic 直接抛 `SourceUnavailable` —— 语义腿永不静默变成关键词腿。
  - `ai_indexing.py` —— profile 生命周期与向量写入。`create_profile` **没有 `is_active` 参数**
    （让"同时两个 active"无法被表达，而不是靠报错解释）；`activate_profile` 先清后设、
    单事务；索引**先探针后写**、按批提交 —— 崩溃保留已完成批次，但版本只在全部成功后
    `ready`（AC-AI-10 的"无半成品 ready"落在机制上）；`rebuild_profile` **不动版本状态**，
    旧 profile 继续服务到新索引验完再原子切换（§5.5 回滚语义）。
- **§14.1 六个 `EMBEDDING_*` 配置项**完成三处同步（`config.py` / `.env.example` /
  `docker-compose.yml` / 本文件）。`AI_EMBEDDING_ENABLED` 的读取点在服务层闸门，不在路由。
- **坑与修复**（细节见台账 §3.13）：无 relationship 的两表同批 flush 在真库上必撞外键
  （版本行先 `flush()`）；`.op("<=>")` 必须传 `return_type=Float()`，否则标量距离被列类型
  反序列化；`ai_jobs` 只认 `UploadValidationError`，服务层须先把维度错误翻译成编码错误。

**门禁（本轮实测）**

| 车道 | 结果 |
|---|---|
| 迁移演练 `ai_migration_drill.sh` | **DRILL PASSED**（head `033`、public 表 24 → 26、判据 a/b/c/d 全过） |
| `pytest`（默认） | **470 passed / 59 skipped / 123 subtests** |
| `pytest`（注入 `AI_TEST_DATABASE_URL`） | **506 passed / 23 skipped / 140 subtests**（19 项真库用例全绿） |
| `pytest tests/ai/test_ai_search_live.py`（真库单跑） | **19 passed / 9 subtests** |
| `unittest discover` | **Ran 525 — OK (skipped=57)** |
| `ruff check app tests ../scripts` / `compileall` | `All checks passed!` / rc 0 |
| 前端 `type-check` / `test` / `build` | vue-tsc 退出 0 / **89 passed** / 构建成功 |

- **⚠️ AC 口径**：AC-AI-09～13 代码侧与自动化测试就绪，但 **AC-AI-09 不可判通过** ——
  llama.cpp 的 base URL 与**实测**维度仍缺（`AiMcpIntegration.md` §19、台账 §9.3），
  探针从未对过真实服务；**AC-AI-14**（10,000 资料 / ≥100,000 chunks、P95 < 500ms）
  容量基线未执行。
- **生产影响为零**：未接线 pgvector 镜像到 compose、未动 `exampracticesystem_pgdata`、
  未改 `main`（仍 `f6b47cd`）、未启用任何 AI 开关。

---

## 2026-09-23 AI 资料库 P1 收口：AC-AI-02 实测与功能开关闸门

> 同属分支 `feature/ai-foundation`，**仍不进入发布候选**。本节把 AC-AI-02 判通过，
> 并修掉实测中查出的两处「开关形同虚设」。**分支上的 Alembic head 已从 `031` 前进到 `032`。**
> 台账见 `requirements/AiFoundationProgress.md` §3.12。

- **新增迁移 `032_ai_enable_pgvector_extension.py`**：`create extension if not exists vector`，
  **`downgrade()` 有意留空**（§14.2：紧急回滚不删 extension）。
  为什么单开一个 revision 而不并进 `031`：`031` 已推送，**同版本号配不同内容**会让任何
  已经跑过旧 `031` 的库在 `alembic_version` 上说谎（版本号一致、扩展的实际状态不同），
  这类静默发散正是本项目最忌讳的。
- **为什么扩展必须由迁移来建**：§14.2 的口径是「迁移采用 expand-only：新增表、**扩展**和索引」，
  而 §16.1 的 AC-AI-02 要求应用能在「保留新增表和 extension」的前提下运行。
  在此之前 `031` 不建扩展，compose、entrypoint 和任何部署脚本也都不建 ——
  只有 `ai_p0_pgvector_precheck.sh` 与 `ai_migration_drill.sh` 在**验证流程**里手工建，
  而那句「预装扩展」恰好把「迁移到底建不建扩展」这个真问题**遮住了**。
  演练脚本已相应改为「先确认没有扩展、再由迁移建出」，判据 b 由此实测的正是
  `032` 的空操作降级不会把扩展带走。
- **⚠️ 新增发布顺序约束**：`032` 要求底座已带 pgvector 制品（§14.2 的
  `epcs-postgres-pgvector:16-alpine-0.8.6`，**尚未接线到 compose**）。所以「换镜像」与
  「跑 AI 迁移」必须同批发布，且**先换镜像、后跑迁移**；在此之前 `032` 只应出现在
  隔离测试库与未来的候选环境上。
- **功能开关闸门 `app/core/features.py`**：`AI_SOURCE_ENABLED=false` 时资料库整块接口返回
  **503 + `FEATURE_DISABLED`**（`context.setting` 指明是哪个开关）。
  闸门挂在 **router 级 `dependencies`** 上，因此是逐请求判定的 —— 测试里改 `settings` 立刻生效，
  不需要重新导入模块。**为什么不选「按开关决定要不要注册路由」**：路由保持注册可以让
  OpenAPI 里仍看得到该功能存在（运维能分辨「有但被关了」而不是「这个版本没有」），
  前端也能拿到结构化 code 做降级。**为什么用 503 而不是 403**：403 说的是「你没有权限」，
  而这里与调用者身份无关，是服务端把功能面关掉了。
- **实测到的依赖顺序**：router 级依赖排在路由级之前，所以**未认证**请求也会先撞闸门拿到 503，
  而不是先被鉴权拒成 401。不泄露任何数据，但反直觉，已写进 `features.py` 的文档串。
- **前端同步降级** `AdminSourceLibrary.vue`：识别 `503 / FEATURE_DISABLED` 后改为渲染一条
  「功能未启用」说明并**停掉轮询**（否则每 2.5 秒再撞一次），而不是当报错弹窗。
- **AC-AI-02 实测脚本 `scripts/ai_switch_off_smoke.sh`**：全新空库上让应用**自己的 lifespan**
  把迁移跑到 head，三个开关全程 `false`，断言健康检查、管理员登录与强制改密、用户/题库/公告健康
  全部可用，且五张 AI 表与 `vector` 扩展在运行结束后仍在（判据甲）；再断言关掉开关时 5 条 AI 路径
  全部 503 + `FEATURE_DISABLED`（判据乙）。脚本自带隔离库身份守卫、临时原文根与生产隔离自检。

**门禁（本轮实测）**

| 车道 | 结果 |
|---|---|
| 迁移演练 `ai_migration_drill.sh` | **DRILL PASSED**（head `032`、`vector 0.8.6` 由迁移建出、判据 a/b/c/d 全通过） |
| AC-AI-02 烟测 `ai_switch_off_smoke.sh` | **SMOKE PASSED**（判据甲、乙均通过） |
| `pytest`（默认） | **387 passed / 40 skipped / 117 subtests** |
| `pytest`（注入隔离测试库） | **404 passed / 23 skipped / 125 subtests** |
| `pytest tests/ai`（含真库） | **160 passed / 28 subtests** |
| `unittest discover` | **Ran 423 — OK (skipped=21)** |
| `ruff check app tests ../scripts` / `compileall` | `All checks passed!` / rc 0 |
| 前端 `type-check` / `test` / `build` | vue-tsc 退出 0 / **89 passed** / 构建成功 |

- **生产影响为零**：未接线 pgvector 镜像到 compose、未动 `exampracticesystem_pgdata`、
  未改 `main`（仍 `f6b47cd`）、未启用任何 AI 开关。

---

## 2026-09-23 AI 资料库 P1：抽取、分块、任务队列、REST API 与进度页

> 本节同属分支 `feature/ai-foundation`，**不进入发布候选**：`main` 的 R11-S3 冻结项未动，
> 但**分支上的 Alembic head 已从 `030` 前进到 `031`**（次节的 `032` 又把它推到 `032`，
> 涉及当前 head 的说法**以次节为准**）。合回 `main` 前必须先完成 R11-S3
> 外部验收并重新导出发布包。施工台账见 `requirements/AiFoundationProgress.md` §3.11。

- **迁移 `031_ai_source_library.py`**：建出 `source_documents` / `source_document_versions` /
  `bank_source_versions` / `source_chunks` / `ai_jobs` 五张表。
  `source_documents.current_version_id` 与版本表互为外键，用 `use_alter=True` **延后**建约束；
  `downgrade()` 与 `upgrade()` 完全对称。演练结果：head `031`、公有表 19 → **24**、
  `031 → 030 → 031` 往返干净。该迁移**自动进入**既有 `014 → head` 迁移车道，
  实测 4 项全通过（`INTEGRATION_DATABASE_URL` 指向隔离测试库即可，车道自建一次性数据库）。
- **上传期 vs 处理期的校验分工**（AC-AI-05 的判定点）：超限字节、伪造 MIME、ZIP 炸弹、
  非受支持类型、损坏文件、PDF 页数超限都在**上传期**判定并返回结构化 413/422，
  且**不落任何数据库行**；「无文本资料」（扫描件）由抽取任务或 `POST …/process` 的完整预检判定。
  正文抽取是耗时的那部分，必须留在带真实进度的任务里，所以上传期只做"开容器、数页"级别的廉价探针。
- **文件安全存储** `app/services/source_storage.py`：内容寻址键
  `sha256/<前2位>/<64位>.<ext>`（用户文件名永不进磁盘路径）、扩展名/声明 MIME/魔数与容器结构
  **三重校验**、DOCX 的 OOXML 成员校验（**换个扩展名的普通 ZIP 不是 DOCX**）、
  交给解析库之前的 ZIP 炸弹元数据检查、`os.replace` 原子写入 + 旧文件损坏时自愈。
- **抽取与分块** `app/services/source_extract.py`：PDF **按页**抽取（locator 是页码，
  **不跨页合并**，所以每页是独立的合并上下文）；DOCX 按标题/段落/**表格单元格**抽取
  （locator 含表格号与行列）。分块按 §6.3：目标 1000 字、重叠 150 字、标题强制开新块；
  重跑时用**归一化内容哈希**（全角 ASCII 宽度折叠 + 空白折叠，2026-10-04 起收窄、不再做广义 NFKC）判断，未变化的 chunk **保留原行与 ID**。
- **任务队列** `app/services/ai_jobs.py`：`SELECT … FOR UPDATE SKIP LOCKED` 领取，
  心跳超过 `HEARTBEAT_STALE_SECONDS=300` 的 `running` 任务可被重新领取；
  每条任务独立事务，异常只影响它自己；`JobOutcome.status` 由计数**推导**
  （`error_code or completed==0` → `failed`；`failed_units>0` → `partial_failed`；否则 `succeeded`），
  避免出现"状态说成功、计数说失败"的自相矛盾。
- **REST API** `app/api/v1/source_documents.py`（10 个端点，全部仅管理员）。
  除 `AiMcpIntegration.md` §11.1 既定项外，补了两个**必要**的读接口：
  `GET /source-document-versions/{id}/chunks`（核对"块 → 原件位置"可回溯）与
  `GET /banks/{bank_id}/source-versions`（`PUT` 是整体替换语义，没有它就只能在盲写，
  一次保存会顺手解绑该题库的其他资料）。
- **前端「AI 资料库」** `frontend/src/pages/admin/AdminSourceLibrary.vue`
  （路由 `/admin/source-library`，后台菜单「AI 资料库」）：上传、版本历史、失败原因与重试、
  服务端真实进度、分块 locator 查看、题库绑定。**进度百分比只由服务端真实计数计算**，
  `total_units` 还是 0 时显示"准备中（尚未确定分块数）"，绝不编一个数字出来；
  轮询仅在确有在途任务时启动，并随全部落定自动停止。
- **依赖**：新增 `pypdf==6.19.0`（BSD-3-Clause、纯 Python、无强制传递依赖）。
  `uv.lock` 必须在 `UV_DEFAULT_INDEX=https://pypi.org/simple/` 下更新 —— 本机
  `~/.config/uv/uv.toml` 配了阿里云源，直接 `uv lock` 会把 registry 全改写成镜像地址。
  即使如此 uv 仍会把 `https://pypi.org/simple` 归一化成带尾斜杠的写法（66 行噪声），
  属正常，已按名字/版本逐个核对过"只有 pypdf 变"。
- **门禁（WSL，2026-09-23）**：`compileall` rc 0；pytest 默认车道 **384 passed / 40 skipped /
  107 subtests**，注入隔离测试库 **401 passed / 23 skipped / 115 subtests**，
  `tests/ai` **157 passed**；unittest **Ran 420 — OK (21 skipped)**；
  `ruff check app tests ../scripts` 全绿；前端 `vue-tsc` rc 0、Vitest **89 passed**、`vite build` 成功。
- ⚠️ **写 sqlite 车道测试时要知道的两件事**：
  1. **SQLite 只对 `INTEGER PRIMARY KEY` 自增**（rowid 别名）。§5 规定这批表是 `bigint PK`，
     所以模型不能改成普通 `Integer`。仓库里现成的 sqlite 用例**全部显式传 id**，没踩到这个问题，
     但服务层（`enqueue` 等）不传 id ⇒ 需要测试侧垫片
     `backend/tests/ai/sqlite_compat.py`（只改 SQLite 方言的渲染，PostgreSQL 侧仍是 `BIGINT`）。
  2. **`zipfile.BadZipFile` 直接继承 `Exception`，不是 `OSError`。**
     `except (…, OSError)` 捕不到它 —— 损坏的 DOCX 会让 500 冒到接口层，
     而不是结构化的 `SOURCE_EXTRACT_FAILED`。这是一个真实修掉的 bug。
- ⚠️ **`INTEGRATION_DATABASE_URL` 不要拿来指业务库**（`Review4ConstructionPlan.md`）。
  `tests/test_postgres_concurrency.py` 用的是**应用侧 `DATABASE_URL`**（经 `SessionLocal`），
  `INTEGRATION_DATABASE_URL` 只是"允许跑集成车道"的开关。两者都指向同一个**已迁移、库名带专用标识**
  的隔离库才行；把 `DATABASE_URL` 留成 compose 形态（`…@db:5432/exam_system`）时会连接失败。
- 施工台账见 `requirements/AiFoundationProgress.md` §3.11；同步更新的还有
  `requirements/AiMcpIntegration.md` §11.1／§11.2／§19／§20 与 `.env.example`（新增 `SOURCE_MAX_PAGES`）。

## 2026-09-23 AI 基础建设 P0：隔离测试库、迁移演练与文件存储临时根

> 本节属于分支 `feature/ai-foundation`，**不进入发布候选**：`main` 的 R11-S3 冻结项、
> Alembic head `030`、`STATISTICS_FACT_*` 开关一律未动。授权与边界见
> `requirements/AiMcpIntegration.md` §1.1，施工台账见 `requirements/AiFoundationProgress.md`。

- **隔离测试库**：新增 `docker-compose.ai-test.yml` —— 独立 compose 项目（`name: epcs-ai-test`）、
  独立卷 `epcs-ai-test_ai_test_pgdata`、独立容器名 `epcs-ai-test-db`、端口只绑
  `127.0.0.1:55436`，镜像按摘要固定
  `pgvector/pgvector:pg16@sha256:ccc6e83d…`。它与生产 compose 零引用关系：误执行 `down -v`
  也碰不到 `exampracticesystem_pgdata`。
- **入口脚本** `scripts/ai_test_env.sh`（`up`/`down`/`reset`/`status`/`url`/`psql`）不做"记得别连错"的
  口头约定，而是校验**渲染后的**配置（`docker compose config`，注释不参与）：项目名与卷名必须精确匹配、
  不得出现生产标识、端口必须 `host_ip: 127.0.0.1` 且不得为 `0.0.0.0`；删卷前卷名逐字符比对。
  ⚠️ 校验必须看渲染结果而不是文件原文——第一版守卫 grep 文件原文，被自己注释里的
  `exampracticesystem_pgdata` 字样误伤而拒绝启动，是一次真实的假阳性。
- **迁移与降级演练** `scripts/ai_migration_drill.sh`：在隔离库上跑 `reset → create extension vector →
  upgrade head → 放哨兵数据 → downgrade -1 → upgrade head`。判定口径按 §14.2（回滚靠功能开关，
  不是"能降回 0"）：**a)** 最新一步 downgrade 可执行；**b)** downgrade 不得删除 extension；
  **c)** 往返不得破坏无关数据；**d)** 往返后精确回到 head。实测（2026-09-23）：全新空库 upgrade 到
  `030`、建出 19 张表；`030 → 029 → 030` 往返通过，`vector 0.8.6` 与哨兵数据全程无损
  → **DRILL PASSED**。
- **测试环境隔离守卫** `backend/tests/ai/guard.py`（对应 AC-AI-03）：目标数据库必须是**回环主机**+
  精确库名 `exam_system_ai_test`；命中生产库名、compose 服务名 `db`、局域网地址一律拒绝；
  存储根不得等于生产根、不得是其父目录、不得是容器内 `/data/...` 路径。守卫是纯字符串/路径判断，
  不需要数据库就能单测。
- **文件存储临时根与清理机制** `backend/tests/ai/storage.py`：临时根先过守卫，退出上下文后删除并
  **断言已删除**（删不掉抛 `StorageRootCleanupError`，不允许静默残留）；测试体抛异常时同样清理。
- **配置面**（§14.1 要求同步 `.env.example`、Compose 与本文）：新增 `AI_SOURCE_ENABLED`、
  `AI_EMBEDDING_ENABLED`、`MCP_ENABLED`（默认全 `false`）与 `SOURCE_STORAGE_ROOT`
  （默认 `/data/source_documents`）。其余 §14.1 项（`SOURCE_MAX_PAGES`、`EMBEDDING_*`、
  `AI_AUDIT_TTL_DAYS`）随使用它们的阶段一起落地，避免出现没有任何读取者的死配置。
  `backend` 服务只传这四个变量；**原文卷在 P1 随功能落地**，现在不挂卷，免得建出无人管理的宿主目录。
- **门禁（WSL，2026-09-23）**：pytest **271 passed / 31 skipped / 97 subtests**；
  unittest **298 项 OK（29 skipped）**；`ruff check app tests ../scripts` 与 `compileall app` 全绿。
  相对上一条基线（244 / 23 / 97、263 OK）的全部增量 = 本次新增的 35 项 AI 测试
  （其中 8 项是需要 `AI_TEST_DATABASE_URL` 才跑的真库用例，未设置时按设计跳过）。
  设 `AI_TEST_DATABASE_URL="$(bash scripts/ai_test_env.sh url)"` 时这 8 项全部通过。
  前端零改动，但 L3 门禁要求 L1 通过，故一并重跑留证：`vue-tsc` rc 0、
  Vitest **89 passed**（5 个测试文件），与上一条基线一致。
- **生产侧零影响复核（2026-09-23 实测）**：生产三容器全程 Up、`main` 仍在 `f6b47cd`、
  `exampracticesystem_pgdata` 未被触碰、`docker port exampracticesystem-db-1` 输出为空
  （生产库根本没向宿主发布端口，测试环境无从直连）。本轮无 AI 迁移，head 仍是 `030`。
- 原始日志归档在仓库外 `~/acceptance-archive/exam-system/2026-09-23-ai-p0-infra/`
  （含脚本本身 `capture.sh`）；施工台账与 AC 映射见
  `requirements/AiFoundationProgress.md` §3.4～3.8。
- ⚠️ **env 前缀只作用于同一条命令**：写成 `DATABASE_URL=… python -m compileall app && python -m pytest`
  时，`pytest` 拿不到那几个变量，收集阶段会报 2 个 Settings 校验错误（缺 `DATABASE_URL` 与
  `SECRET_KEY`，`ADMIN_PASSWORD` 由 `tests/conftest.py` 兜底）。每条命令各自带前缀，
  或先 `set -a; . .env; set +a`。

## 2026-09-23 生产 db 底座选型：自建 Alpine 等效 pgvector 镜像

> 属于分支 `feature/ai-foundation`。**该镜像尚未被任何 compose 引用** —— 把生产 db 服务切过去
> 是发布变更，要与 AI 迁移一起、在 R11-S3 之后走。台账见
> `requirements/AiFoundationProgress.md` §3.10 / §5.1。

- **为什么自建而不直接用 `pgvector/pgvector:pg16`**：那个官方镜像基于 Debian(glibc)。
  实测同一批比较表达式在两边**结果全相反**（musl 的 `en_US.utf8` 实际表现为字节序），
  而 musl 侧 `datcollversion=NULL` 使 PostgreSQL **不报** collation 版本不匹配 ——
  既有文本 btree 索引会**静默漏行**。所以不能换底座，只能让 pgvector 长在原底座上。
- **构建**：`bash docker/pgvector-pg16-alpine/build.sh`。多阶段 —— builder 在
  `postgres:16-alpine` 里编译 pgvector 0.8.6，final 用**同一个**镜像只拷产物，
  镜像里不留 gcc/make/clang。底座固定为 `@sha256:721873c3…`（可变 tag 漂移会直接构建失败），
  源码包 sha256 固定为 `10bf9938…`。底座是 `--with-llvm` 编的，故 builder 额外装
  `clang21` + `llvm21-dev`，否则 PGXS 不产 bitcode、会与官方镜像产生差异。
- **制品**：`epcs-postgres-pgvector:16-alpine-0.8.6`，体积 **420MB（与底座完全相同）**，
  PostgreSQL 16.15 on `x86_64-pc-linux-musl`。
- ⚠️ **镜像 ID 会漂的坑**：BuildKit 默认额外导出 attestation manifest（含**构建时间戳**），
  而 `docker image inspect .Id` 报的是 manifest list 摘要 ⇒ 即使层全部命中缓存、文件系统
  逐字节相同，`.Id` 每次都不一样（实测 `e26e7bd7…` → `5bd44e48…`，而 `exporting manifest`
  与 `config` 摘要两次都是 `4853d463…` / `4960a7a8…`）。
  本项目发布链要按「镜像 ID + baked commit」双比对，故构建一律加 `--provenance=false`；
  现在 `.Id == 平台 manifest 摘要`，连续两次构建恒为
  `sha256:4853d463fa1fd377527a8de82cb6c441142188e8b474be8da5efc55c2e91bb49`。
- **验证**：`bash scripts/pg_base_image_ab.sh` —— 从运行中的 db 在线取一份 `pg_basebackup`
  一致性副本（**源库全程只读、不停机**），分别挂给「生产底座镜像」与候选镜像两个隔离实例，
  两边建**相同**的文本数据与 btree 索引，比对排序 / 范围查询 / 唯一约束 /
  **索引路径 vs 顺序扫描** / `alembic_version` / collation 字段，并与源库三方对照。
  实测 **A/B PASSED、逐项一致**。脚本末尾自带容器列表复原自检（逐字符比对）与全量清理。
- ⚠️ **不要用 `ldd` 去验证 PG 扩展能不能加载**：扩展模块引用 `palloc` / `errstart` /
  `table_open` 这类**只存在于 `postgres` 可执行文件里**的服务端符号，任何动态加载器单独
  加载它都会报一屏 `symbol not found` —— 那是**预期行为**，不是缺陷。首版 Dockerfile 就是
  拿 `ldd` 当"自检"，导致构建在一个完全正常的产物上失败。能不能用只能在运行时
  （`create extension vector`）证明。

## 2026-09-22 发布车道两处缺陷修复（Q49、Q50）

S3-4 首跑（记录见 `requirements/R11S3AcceptancePlan.md` §8）暴露出发布车道两个**可复现缺陷**，
本次一并修复，**判据一律不放宽**：

- **交给 compose 的报告目录必须是绝对路径。** `release.sh` 默认的裸相对名 `release-reports` 会经
  `RELEASE_REPORTS_DIR` 传进 compose，而 compose 只把以 `.` 或 `/` 开头的挂载源当作 bind mount，
  其余按**具名卷**解析 ⇒ release-check 服务直接报 `invalid compose project`，连容器都不创建
  （`--phase service` 与 `--phase database` 全线不可用）。现已在解析参数后归一化为绝对路径，
  与 `release.ps1` 的 `Join-Path $ProjectRoot` 对齐；`--report-dir` 传相对路径同样归一化。
- **探针需要有界启动等待。** `docker compose up -d` 只保证容器**被创建**，应用可能还在做依赖同步与
  迁移；实测同一镜像冷启动约 13 秒、暖启动 2 秒才绑定端口。现在 `release_check.py` 的
  `api_reachable` 会对**传输层失败**重试，`--wait-ready-seconds` 默认 60（`0` 关闭，负数拒绝），
  报告记录 `attempts`。**服务一旦应答就立即按原判据判定**（5xx/404 不重试），等待期间不打开任何入口。
- 因为探针脚本由两条车道共用，缺陷 ② 的修复**一次生效于 bash 与 PowerShell 两边**；
  但 `scripts/release_check.py` 会被 `backend/Dockerfile` COPY 进 **backend 镜像**，而 release-check 服务只挂载
  `/reports`（不挂 `./scripts`）⇒ **修复 ② 必须重新出包并 `docker load` 之后才在容器内生效**
  （本机实测旧镜像内 `grep READY_WAIT_SECONDS` → `NOT_PRESENT_IN_IMAGE`）。修改发布脚本后，
  之前的不可变包即失效，不得继续用于取证。两条缺陷在需求池中建档为 **Q49 / Q50**。
- 门禁（WSL）：pytest 244 passed / 23 skipped / 97 subtests；unittest 263 项 OK（21 skipped）；
  `ruff check app tests ../scripts` 与 `compileall app` 全绿。
- ⚠️ **教训**：这两个缺陷在 238 项测试全绿时都没有任何报警——假 docker shim 只记录命令序列，
  不解析真实 compose 配置（权限位、路径形态、容器就绪时序同样抓不到）。
  **关键发布路径必须至少真跑一次端到端集成。**
- **修复后已实跑验证**：在 `4b49a99` 上重出包（包级演练 `PASSED in 10s`）后执行
  `bash scripts/release.sh --phase service`，runner 退出码 0、探针 `passed=true`，并走到
  `opening the LAN entry` 恢复 LAN 入口。探针 `api_reachable` 报 **`attempts: 3`** ——
  即 Q50 的有界等待在**生产路径**上真的先失败两次、再成功拿到 401（修复前该时序直接 FAIL-STOP）。
  完整取证（含外部观察点记录的约 17 秒 LAN 黑窗与恢复）见 `requirements/R11S3AcceptancePlan.md` §9。

## 2026-09-22 前端依赖安装在 WSL 侧的约束（pnpm node-linker=hoisted）

- **现象**：在 WSL 的 ext4 工作区（`~/projects/...`）上，pnpm 默认的符号链接式 `node_modules` 会让 `vite` / `vitest` 的依赖解析长时间挂住，安装与启动都推进不下去。
- **处置**：`frontend/.npmrc` 增加 `node-linker=hoisted`（提交 `ba77c4a`），让 pnpm 产出扁平的真实目录树而不是符号链接树，安装、`vue-tsc`、`vitest` 均恢复正常。这是**主开发机（WSL）的依赖安装侧约束**，不影响产物与发布判定：镜像内的前端仍是构建出的静态产物，Docker 构建路径、Compose 与后端全部未改动。
- **残留目录**：切换时旧目录树会以 `frontend/node_modules_bak/` 的名义留在工作区里，并泄漏到 `git status`。该目录**不是源码**，任何时候都不应提交；`frontend/.gitignore` 已补一条 `node_modules_bak` 规则把它挡在版本控制之外（物理删除与否由开发机自行决定，不影响仓库）。
- **本次改动范围仅 `.gitignore` 与文档**：没有触碰 `backend/`、`frontend/src/`、发布脚本、Compose 或迁移，因此**不改变发布判定**，S3-0 在 `f21e2bd` 上导出的不可变包继续有效。
- **证据**：`git ls-files frontend/node_modules_bak` 为空（该目录从未被跟踪）；加入规则后 `git status --porcelain -uall` 不再出现其中任何条目；同一提交内还还原了被本机 uv 源配置改写的 `backend/uv.lock`（812 行本地源污染，不提交）。后端与前端代码零改动，其余门禁沿用 `3861971` 的 WSL/Linux 基线（pytest 238 passed / 23 skipped、unittest 257 项 OK）。

## 2026-09-21 WSL 侧发布链闭环（POSIX 出包与包级演练）

> **2026-10-22（Q140）更新**：本节的 Schema v1、双镜像、两份 tar 描述是当时记录；当前契约已由顶部
> 「Q140 离线包携带 pgvector 镜像」取代（Schema v2、三镜像身份、三份镜像 tar）。

- 发布链最后两个 **PowerShell-only 环节已补齐 POSIX 孪生实现**：`scripts/export-images.sh`（生成最终不可变包）与 `scripts/verify_release_package.sh`（包级演练）。此前"生成最终不可变包"和"验证包可用"只能在 Windows 侧完成，主开发环境（WSL）与发布链分裂；现在两条环节在 WSL/Linux 上可独立走完。`.ps1` 版本保留，两条车道**共用** `scripts/verify_release_manifest.py`，不存在第二套更宽松的 Schema。两个新脚本在 Git 索引中带可执行位（`100755`），可直接 `./scripts/export-images.sh` 调用；仓库里既有的 `.sh` 多为 `100644`，仍按原文档用 `bash scripts/...` 调用。
- `export-images.sh` 与 PowerShell 版逐条对齐，不得任一条车道放宽：默认拒绝脏工作树（仅 `--allow-dirty` 放行并记 `worktree_dirty=true`）；`--no-archive` 记 `production_blockers=no_source_archive` 且 `production_candidate=false`；`docker compose build` 之后**重读** backend 与 frontend 两个镜像内的 baked commit 并与 HEAD 比对（`--no-build` 同样必须两个都通过，防止陈旧 frontend 冒充新 HEAD）；frontend tar 使用 manifest 记录的 tag 而非硬编码 `:latest`；manifest 固定写 `schema_version`/`backend_image_id`/`frontend_image_id`/`frontend_build_commit`/`production_blockers`。
- **导出脚本自检**：生产候选包写完 manifest 后立即用共享校验器验自己一遍，不通过即 `FAIL-STOP`（导出器的输出必须能过目标机的门禁，否则是打包缺陷而不是目标机问题）。非生产候选包**不自检**——校验器本来就会拒绝，属预期行为。
- `verify_release_package.sh` 在移除本机 tag 前会检查是否有运行中的容器占用该镜像；占用时明确要求先 `docker compose down`（**不带 `-v`**，保留 pgdata 卷），避免 `docker rmi` 的 conflict 被误读成"包有问题"。
- **bash 车道传路径给解释器时必须用项目内相对路径**：Git Bash 上 MSYS 会把 POSIX 绝对路径改写成 Windows 形式，原生解释器拿到的是错路径（实测报 `FAIL-STOP: manifest not found: \tmp\...`）。Linux 无此问题，用相对路径两边都对。
- 新增门禁证据（`backend/tests/test_release_runner.py`）：
  - **静态 pin**：两套 export/drill 都必须把 manifest 交给同一个共享校验器，禁止自建宽松内联实现；四条车道（2 export + 2 drill）的版本化字段集合一致。
  - **动态车道** `BashExportLaneDynamicTests`：假 `git`/`docker`/`python3` 真实执行 `export-images.sh`，断言①干净树产出的 manifest 被共享校验器接受（4 个 required artifact 齐备、双身份一致）；②脏工作树在**任何 docker 调用之前**被拒且不留半成品；③`--allow-dirty --no-archive` 记两个 blocker、`production_candidate=false`，并被校验器拒绝；④陈旧 frontend 在 `docker save` 之前就被拒；⑤`--no-build` 不构建但两个镜像都验。
- **WSL/Linux 门禁基线（2026-09-21 复核）**：`unittest discover` 257 项（21 skipped，其中 8 项是 PowerShell 车道按设计跳过）；`pytest` 238 passed / 23 skipped / 97 subtests；`ruff check app tests ../scripts` 全绿；`compileall app` 全绿。相对上一条基线（227/23/93、246 项）的全部增量来自本次新增的 11 项发布链契约测试，无新增跳过项。

## 2026-09-21 发布车道测试的跨平台约束（POSIX 车道假阳性修复）

- **bash 动态车道的假 shim 必须带可执行位。** `backend/tests/test_release_runner.py` 的 `_write_sh()` 原先只做 `write_text`，在 POSIX 主机上文件权限为 `0644`；bash 查找 PATH 时会**跳过不可执行条目并静默回退到系统真实的 `docker`/`python3`**，于是断言对着宿主状态而不是记录的假命令序列，四个动态用例（happy path、database 失败、service 失败、service-only 且前端已在运行）必然失败。现已在 `_write_sh()` 内追加 `chmod 0o755`（Windows 上该位无副作用）。
- **PATH 分隔符必须跨平台。** 两条 bash 车道原先用 `env["PATH"].split(";")`（Windows 分隔符），在 Linux 下整条 PATH 会退化成单个条目；现改为 `os.pathsep`，与 PowerShell 车道写法一致。
- **本次只改测试**：`scripts/release.sh`、`scripts/release.ps1`、`verify_release_manifest.py` 与全部生产逻辑未改动。对照实验（手工 `chmod 755` 后重跑同一流程）得到 `RC=0` 与 16 次 docker 调用，证明缺陷在测试夹具而非发布脚本。
- **WSL/Linux 门禁基线（2026-09-21 实测）**：`unittest discover` 246 项（21 skipped，其中 8 项是 PowerShell 车道因 `PowerShell is not available on this host` 跳过）；`pytest` 227 passed / 23 skipped / 93 subtests（**已被上方"WSL 侧发布链闭环"一节的 238 / 257 复核取代**）；`ruff` 与 `compileall` 全绿；前端 `vue-tsc -b --noEmit` 退出 0、Vitest 89 项通过。与 Windows 基线（235 passed / 15 skipped / 95 subtests）的差值全部来自那 8 个 PowerShell 车道，属设计内跳过，不构成新的跨平台缺口。
- 跑后端门禁前必须提供 `DATABASE_URL` / `SECRET_KEY` / `ADMIN_PASSWORD`（或先 `set -a; . .env; set +a`），否则 pytest 在收集阶段就会因 Settings 校验失败整批报错。

---

## 2026-09-16 第十一轮发布不可变性约束（R11-S0～S2 已施工）

> **2026-10-22（Q140）更新**：本节的 Schema v1、backend+frontend 双身份、两份 tar 描述是当时记录；
> 当前契约已由顶部「Q140 离线包携带 pgvector 镜像」取代（Schema v2、三镜像身份、三份镜像 tar）。

- 生产 runner（`scripts/release.ps1` / `scripts/release.sh`）**没有任何构建路径**：`-SkipBuild` / `SKIP_BUILD` 已删除，旧 `--skip-build` 显式退出 2。runner 从 manifest 的 `backend_image`/`frontend_image` 解析 tag 并导出 `RELEASE_IMAGE_TAG`，使 compose 实际运行的镜像就是被验证的镜像；每次启动前做 `docker image inspect --format {{.Id}}` + 镜像内 baked commit 双重比对，不符即在任何 `compose stop`/`compose run` 之前中止。
- `scripts/verify_release_manifest.py` 是 manifest 的**唯一**判定（版本化 Schema v1）：固定四个 required artifacts（多一个少一个都拒）、路径安全 basename、`worktree_dirty=false`、`production_candidate=true`、backend/frontend 非空引用 + `sha256:<64hex>` image ID、`frontend_build_commit==build_commit`、全量 SHA-256。Windows runner、Linux runner 与包级 drill 共用它，不得再写内联副本。
- `export-images.ps1` 写 `schema_version`/`frontend_image`/`frontend_image_id`/`frontend_build_commit`；frontend tar 使用 manifest 记录的 tag（不再硬编码 `:latest`）；构建后重新核验两个镜像；`-NoArchive` 记 `production_blockers` 且 `production_candidate=false`；`-NoBuild` 校验两个应用镜像。包级演练必须实际 `docker load` 并核验 backend+frontend 两份真实 tar。
- 流量门禁：service 分支无条件先 `docker compose stop frontend`；探针 backend 以 `BACKEND_BIND_HOST=127.0.0.1` 启动（compose ports 为 `${BACKEND_BIND_HOST:-0.0.0.0}:${BACKEND_PORT:-8000}:8000`），宿主/LAN 的 API 端口在验收前不可达；验收通过后才回到默认绑定并启动 frontend，失败立即 `stop backend frontend`。
- 测试要求：bash 与 PowerShell 两条动态车道都必须**真实执行** runner 并记录 docker 调用序列；PowerShell 车道以假 `docker.cmd`→`docker_shim.py`、假 `backup.ps1`、假 `python.cmd` 覆盖 happy、service-only（前端本来就在运行）、manifest 失效、backup 失败、database 失败、service 失败、image ID 错配与 baked commit 陈旧。
- 只读探针的**真实库证据**由 `scripts/verify_probe_zero_change.sh` 产生：它自建 network/容器/数据库（库名必须含隔离标识，否则 exit 3），`pg_dump`（归一化 PostgreSQL 16.10+ 的随机 `\restrict` 会话令牌）+ 全表行数前后比对，结束即清理。该脚本只允许指向一次性隔离库，禁止改指向业务库。
- 剩余阻断为 R11-S3：最终不可变包在线上 014 备份副本的升级/恢复演练、Chromium 核心链与 Edge/Chrome 安装版 smoke、混合容量、灰度/回滚与具名签字。

---

## 2026-09-16 第十一轮发布不可变性约束

- 生产 runner 禁止在目标机 build。正式车道只能使用 export/package drill 已验证的镜像：load 后 image ID 与 baked commit 必须同时匹配 manifest，后续全程 `--no-build`/`--pull never`。
- baked commit 只能作为身份的一部分，不能给任意工作树重标后当作内容证明。任何开发 build 模式必须与生产入口分离，并在 build 后重新验证；不得直接进入 database phase。
- manifest 必须有版本化 schema，并强制 `production_candidate=true`、固定 required artifacts、安全 basename、backend/frontend 非空 image 引用、image ID 与 build commit。`-NoArchive` 不得生成生产候选，`-NoBuild` 必须验证两个应用镜像。
- Windows/Linux runner 与 package drill 必须复用同一 manifest 判定，不得分别维护宽松内联实现；PowerShell 需具备与 bash 等价的动态失败注入证据。
- service 验收前不只要停止 frontend，还要阻断 backend 宿主机/LAN 端口；单独 service 分支也必须先收回已有 frontend 流量，再启动仅 Compose 内网可达的 backend 探针。
- 完成 R11-S0～S2 后，仍须使用最终不可变包完成线上 014 备份副本、Chromium/Edge/Chrome、容量、恢复、灰度与具名签字；稳定发布后再开始 AI 接入。

---

## 2026-09-16 第十轮发布产物约束

- database 与 service 两阶段必须共用最前置镜像身份 guard；在 `create_engine`、Alembic、回填和任何数据库访问前，镜像内 baked commit 必须与 manifest/调用参数精确一致。生产模式拒绝空值、`development`、`unknown` 和格式非法值。
- Windows/Linux runner 不得把调用方传入的 commit 原样写入报告后当作事实；database 报告必须同时记录 expected/actual baked commit。身份错配须退出 3，并以测试证明 engine、Alembic、backfill 零调用。
- export 默认拒绝脏工作树；`-NoBuild` 必须验证现有镜像 baked commit 等于 HEAD。runner 在停止业务和备份前验证 manifest 结构、产物 SHA-256 与源码归档，load 后验证 image ID 和 baked commit。
- 包级演练必须直接消费待交付 `migration_package` 的 manifest/tar，不得用本机 `latest` 重新 save/load 代替；无 `.git` 的离线源码必须以 manifest 为唯一身份来源。
- Windows/Linux 统一显式 package/manifest/report 路径，Compose 报告挂载与 runner 参数必须指向同一目录。service 阶段只先启动 backend，在内网探针全部通过后才启动 frontend，失败前不得开放 4074 流量。
- 生产只读 probe 继续保留，但须补真实隔离 PostgreSQL 前后零变化证据，并强制校验未截断响应、管理员身份和 `health.status=healthy`。
- Edge/Chrome（Chromium）仍是正式支持范围，Firefox/WebKit 与完整 GitHub CI 继续暂缓。完成 R10-S0～S2 后，仍须使用最终包完成线上 014 备份副本、Chromium、容量、灰度/回滚和具名签字；稳定发布后再启动 AI 接入。

---

## 2026-09-16 第十轮发布产物完整性约束（R10-S0～S2 已施工）

- `release_check` 两个阶段都在任何数据库访问之前核验镜像内烧录的构建 commit（`/app/release_build_commit.txt` 必须等于 `--build-commit`，`development`/`unknown`/空/非 40-hex 一律 exit 3 零写入）；两阶段报告必须记录 `expected_build_commit` 与 `actual_baked_commit`。
- 迁移包 `manifest.json` 是机器级门禁而不是标签：runner 在停机/备份前执行 `scripts/verify_release_manifest.py`（结构、`worktree_dirty`、全量 SHA-256），`-SkipBuild` 路径强制比对 `backend_image_id`，构建/加载后比对镜像内 baked commit；`export-images.ps1` 默认拒绝脏工作树，`-NoBuild` 拒绝 commit 不符的现有镜像。
- 流量门禁：service 探针（Compose 内网）通过前只启动 backend，frontend 在验收通过后才启动；报告目录经 `RELEASE_REPORTS_DIR` 与 Compose `/reports` 卷严格一致。
- 剩余阻断为 R10-S3：真实迁移包在线上 014 备份副本的升级/回滚演练、Chromium/Edge/Chrome 核心链、混合容量、灰度与具名签字。

## 2026-09-16 第九轮发布安全约束

- 正式生产 service check 必须只读；完整 `scripts/smoke-api.py` 只能在恢复出的隔离副本运行，不得对生产实例执行。
- service phase 必须从目标 API 核验数据库名、Alembic revision 和非空构建 release ID，不能只把 `--expect-database` 原样写入报告。
- backend 与 release-check 应复用同一固定镜像，或将 release-check 作为第四镜像显式导出；离线发布必须以 `--no-build`/禁止 pull 的包级演练证明闭环。
- Windows/Linux 发布入口必须由脚本逐步捕获外部命令退出码，任何失败立即停止；PowerShell 的 `$ErrorActionPreference` 不能替代 `$LASTEXITCODE` 检查，Linux 不得用后续 `echo` 掩盖失败码。
- 构建 commit/release ID 和镜像 digest 必须进入 manifest 与两阶段报告并互相匹配；空值不得放行。
- Edge/Chrome（Chromium）仍是本次正式支持范围；Firefox/WebKit 与完整 GitHub CI 继续后移。完成 R9-S0～S3、生产 014 备份副本演练及具名签字前不得发布；稳定观察后再开始 AI 接入。

## 2026-09-16 第八轮审查纠偏

- 当前发布判定以 `docs/requirements/Review8AuditReport.md` 为准；第七轮报告保留审计与施工历史。
- 标准 backend 镜像当前不包含仓库根目录 `scripts`；开发容器中的 `/app/scripts` 来自施工期间的容器可写层，不是可发布产物。不得用 `docker cp` 后的容器结果替代全新镜像验收。
- README 当前的 `docker compose exec ... python scripts/release_check.py` 在正式升级顺序和解释器上均不可用；修复前不得用于线上 014 升级，也不得直接启动新 backend 让 lifespan 抢先迁移。
- Q31 重新打开：管理员 Top 20 仍全量加载身份组后 Python 排序截断，个人看板仍全量加载历史 distinct 错题明细。AC-REV4-14 未通过、AC-REV4-15 部分通过。
- 下一轮顺序固定为 R8-S0（镜像+runbook）→ R8-S1（release-check 严格门禁）与 R8-S2（统计真正有界化）→ R8-S3（Chromium、生产副本、smoke/灰度/签字）。

## 2026-09-16 第七轮上线与 014 迁移约束

- 线上数据库实际起点为 Alembic `014`。现有 `test_postgres_migration_lanes.py` 的 `023 → head` 证据不得替代真实发布路径；发布前必须增加 `014 → head` 正常/重复自动化车道，先纳入本地/容器 `release-check`，完整 CI 恢复后再接入，并在生产备份恢复出的隔离副本演练。
- 第七轮小样本真实 PostgreSQL 证据：正常 `014 → 030` 保留业务样本行、成绩、试卷分值和历史快照；重复 `session_id` 在 024 处使整个升级事务回滚到 014，2 条 Attempt/165 分保持，无损解除冗余关联后可重试到 030。
- 应用 lifespan **只运行 Alembic和管理员种子**，不会自动运行 Attempt 题库快照回填、answer facts 回填或 parity verifier。不得把 backend 成功启动等同于历史统计迁移完成。
- 发布编排必须失败即停，顺序固定为：版本/重复/备份检查 → Alembic → 快照 dry-run → 快照回填 → facts 回填 → 全局及逐题库 verifier → head/健康/smoke。任何非零退出码均阻断流量切换。
- 容器执行仓库根目录 `scripts` 时必须能导入 `/app/app`。第七轮实测 `backfill_attempt_bank_snapshots.py` 直接运行会 `ModuleNotFoundError: app`，临时需 `PYTHONPATH=/app`；正式上线前应统一脚本 fallback 并以容器测试固定。
- 017/018 包含全量加载和逐行更新，且不能安全 downgrade。生产回滚依赖升级前备份恢复；必须记录生产副本耗时、RSS、锁等待和恢复耗时。
- 浏览器正式支持范围为 Microsoft Edge 与 Google Chrome（Chromium）。Firefox、Safari/WebKit 暂不承诺兼容，三浏览器矩阵后移，不作为当前上线阻断。
- 完整 GitHub CI 暂缓，不作为当前上线阻断。当前不得取消质量检查：下一轮须提供本地/容器一键 `release-check`，串联后端/前端门禁、014 迁移与回填对账、smoke 和 Chromium 真实业务 E2E；任一步骤非零即停止并归档结果。
- Chromium E2E 必须连接真实隔离 PostgreSQL、FastAPI 与确定性 fixture，覆盖登录、考试恢复、多选交卷判分、标记/revision、1000+ 题、375px 和北京时间；Edge/Chrome 安装版各保留一次 smoke。
- 第七轮发布判定与施工记录见 `docs/requirements/Review7AcceptanceReport.md`；当前结论已由第八轮审查更新。
- **2026-09-16 施工关闭（R7-S0～S2 代码侧）**：上述约束中的待施工项已完成——五个维护脚本统一 `Path("/app")` 容器 fallback 并由 `test_release_check_gates.py` 静态钉住（`PYTHONPATH=/app` 临时手段不再需要）；新增 `scripts/release_check.py` 作为失败即停发布编排入口（prechecks → Alembic → 快照回填 → facts 回填 → parity verifier → final_revision，PostgreSQL-only + `--expect-database` + `--confirm-backup-taken`，退出码 0/1/3，有界 JSON 报告）；014 正常/重复 PostgreSQL 车道已自动化。统计有界化与多选状态闭环见 `Review7AcceptanceReport.md` §10。

## 2026-09-15 第四轮 S3～S5 工程约束更新

**并发与迁移（S4）**
- PostgreSQL advisory lock 只能通过 `backend/app/services/postgres_locks.py#acquire_advisory_xact_lock` 获取，命名空间集中注册在 `ADVISORY_LOCK_NAMESPACES`。禁止业务模块直接拼写 `pg_advisory*` 或使用裸 `user_id` 单键锁；`backend/tests/test_advisory_lock_namespace.py` 会静态拒绝这类回归。练习会话命名空间为 `PRACTICE_SESSION_LOCK_NAMESPACE`（`"PRCS"` 打包为 int4 = 1347568467）。
- 事务级 advisory lock 在 PostgreSQL 中呈现为 `(classid=命名空间, objid=键, objsubid=2)`；断言“锁已持有”必须使用三元组，`objsubid=1` 表示 int8 单键形式，两者不是同一把锁。
- `backend/tests/test_postgres_migration_lanes.py` 自行创建并销毁一次性数据库（`exam_system_r4_<lane>_<uuid>`），覆盖 023→head 正常车道与含重复 `session_id` 的阻断车道。任何 PostgreSQL 测试都不得连接业务库。
- CI `postgres-integration` job 以 `-p 'test_postgres_*.py'` 发现全部 PostgreSQL 契约测试，新增该类文件无需修改 workflow。

**展示名称解析（S3）**
- 排行榜、学情分析、管理员看板和个人看板的用户/题库展示名称只能通过 `backend/app/services/display_names.py` 的 `UserNames` / `BankNames` 解析；旧 JSON 路径与 facts 路径**必须共用同一解析器**，否则改名/删除实体会在两条路径上给出不同名称。
- 两阶段协议：先 `observe_row(...)` 收集全部行的不可变 ID 与历史名称，再 `name(key)` 取值；现存实体一次性批量投影（`add_live_rows` / `from_live_rows` 只查询已观察到的 ID），禁止全表读取题库名或用户名。
- 既无历史也无现存实体时使用显式占位符 `已删除用户` / `已删除题库`，不得返回空字符串。
- 并列决胜必须显式给出：实体行用 `(0, id)`，匿名行用 `(1, 名称)`；不得依赖数据库无 `ORDER BY` 时的返回顺序。

**前端答题页状态机（S5）**
- 考试页草稿 revision 状态机与标记逻辑位于 `frontend/src/utils/examDraft.ts`，是不引用 Vue/DOM/storage/网络的纯函数模块；`ExamDetail.vue` 只保留响应式与副作用（ref、定时器、HTTP、sessionStorage）。
- 新增或修改草稿/标记行为必须先改该模块并补 `frontend/src/utils/examDraft.test.ts`，不得把决策重新写回页面内联函数。
- 存储信封校验（exam/user/session 匹配、未过期、题目非空）属于页面职责，保留在 `readLocalDraft()`；revision 决策属于 `resolveDraftRestore()`。`nextMarkedIndex` 按**题目 ID** 匹配并返回**下标**，调用方必须传入当前题目顺序。

---

## 2026-09-15 第四轮 S1～S3 统计契约更新

**统一归属表达式（必须复用）**
- Attempt 归属于哪个题库，只能通过 `backend/app/services/attempt_scope.py` 判定：不可变 `Attempt.bank_id_snapshot` 为准，**仅当其为空**时才回退现存 `Exam.bank_id`。任何按“该题库下是否存在已作答题目”判断考试是否存在的新代码都视为回归。
- 白卷（已交卷但无任何已作答题目）是一次有效考试：**计入**考试次数、总分和平均分分母；**不计入**答题正确率分母和答题量（练习数/活跃用户）。练习量统计只对已作答项计数。

**统计实体的身份与展示名称**
- 分组键只能使用不可变 `*_id_snapshot`（缺失时回退现存 `user_id` / `bank_id`）；**历史名称不得进入分组键**，否则改名或删除会把同一实体拆成多行。
- 展示名称按固定优先级解析（`backend/app/services/statistical_identity.py#resolve_display_name`）：现存实体用当前名称 → 已删除实体用历史快照，且并列时按**事件时间最新 → 事实 ID 最大 → 名称字典序**选择 → 最后才是调用方传入的显式占位符（如“已删除题库”），占位符不得为空字符串。
- 无任何 ID 的行进入显式匿名键（`("anonymous", username_snapshot)`），避免多个未知实体被误合并。

**统计聚合返回契约（已变更）**
- `analysis._collect_statistics` 与 `services/statistics_facts.collect_statistics_from_facts` 不再返回 `wrong_users: dict[int, set]` 和 `active_users: set`，改为 **`wrong_user_counts: dict[int, int]`（每题去重错答人数）** 与 **`active_user_count: int`**。旧契约会让响应内存随用户数增长。
- facts 路径的用户维度去重必须留在 SQL（`COUNT(DISTINCT ...)`）；题库名称只投影实际涉及的 ID，禁止重复全表读取题库名称。

**验证入口**
- `scripts/verify_answer_facts.py` 默认遍历全局及**全部当前与历史题库**；`--bank-id` 仅用于定向诊断。退出码由差异**总数**决定，达到 `--max-diffs` 不会把失败变成成功。
- `scripts/seed_parity_fixture.py` 提供非空确定性 fixture（含白卷、改名实体、已删除题库/试卷/用户、旧空快照）；CI 在回填前先断言非空，防止“空对空”通过。

---

## 2026-09-14 G1-G5 工程约束更新

- `POST /exams/{exam_id}/submit` 的会话请求必须携带非负 `expected_revision`；schema 缺失返回 422，revision 冲突返回 409 `DRAFT_CONFLICT`。任何兼容旧客户端的入口必须显式配置并设置下线日期，不得在主接口静默绕过。
- 到期 worker 必须使用 `FOR UPDATE SKIP LOCKED` 逐条领取并在独立事务中结算；单条异常不得终止整轮，日志不得包含答题内容。
- 统计看板在 `STATISTICS_FACT_READS=true` 时使用 `answer_facts` SQL 聚合；缓存仅为加速层，旧 JSON 路径保留为回滚开关。
- 练习会话活动数检查需在 PostgreSQL 用户级事务锁内完成；题库查询按实际 bank_id 投影，禁止单题作答加载全量题库。
- 迁移新增唯一索引前必须执行只读重复预检，发现重复时停止并保留历史成绩。

## 1. 项目概述
- **系统类型**：局域网网页考试练习平台  
- **前端技术栈**：Vue 3 + TypeScript + Pinia + Vue Router + Axios + Element Plus  
- **包管理**：前端 `pnpm`，后端 `uv`
- **后端技术栈**：Python FastAPI + SQLAlchemy + Pydantic + Alembic + PostgreSQL  
- **数据库**：PostgreSQL 16，支持多用户并发读写  
- **部署方式**：
  - Docker Compose 编排三个服务：PostgreSQL + FastAPI 后端 + Nginx 前端
  - 前端 Nginx 提供静态文件服务，反向代理 `/api/` 到后端
  - 局域网用户通过浏览器访问前端页面

### 1.1 文档职责
- `README.md`：项目简介、快速启动、默认账号和文档入口。
- `docs/DEVELOPMENT.md`：工程事实，包括架构、运行方式、接口约定、部署方式和质量门禁。
- `docs/requirements/ExamPracticeSystem.md`：业务事实，包括功能范围、验收标准、当前状态和任务变更记录。
- `AGENTS.md`：AI 协作流程与质量要求；如与本文件冲突，以本文件的工程约束为准。

---

## 1.2 快速开始

### 方式一：Docker 部署（推荐，无需本地安装）

```bash
# 前置条件：安装 Docker Desktop for Windows

# 首次启动：复制 .env.example 为 .env，并替换其中所有 replace-* 值
Copy-Item .env.example .env

# 一键启动全部服务（构建并启动）
docker compose up -d --build

# 访问 http://localhost:4074 即可使用
# 管理员账号：admin；初始密码由 .env 的 ADMIN_PASSWORD 提供，首次登录必须修改
```

Docker Compose 会自动创建 PostgreSQL 容器 + 后端 API + 前端 Nginx。数据库密码、JWT 密钥和管理员初始密码均必须通过 `.env`/环境变量提供，不能使用仓库默认值。所有后端实例必须使用同一个 `SECRET_KEY`；本地手动启动和 Docker 启动不得使用不同密钥，否则已有 JWT 会全部失效。
数据库健康检查会读取 `POSTGRES_USER` 和 `POSTGRES_DB` 环境变量；修改 PostgreSQL 用户或数据库名时无需再改 Compose 健康检查命令。

### 方式二：本地手动启动

```bash
# 前置条件：安装 PostgreSQL 并创建数据库 exam_system；在环境变量或 backend/.env 中提供 DATABASE_URL、SECRET_KEY、ADMIN_PASSWORD

# 1. 启动后端
cd backend
uv sync                              # 安装依赖
uv run uvicorn app.main:app --reload --port 8000   # 启动 API（热重载）
# API 文档 → http://127.0.0.1:8000/docs

# 2. 新开终端，启动前端
cd frontend
pnpm install                         # 安装依赖
pnpm run dev                         # 启动开发服务器 → http://127.0.0.1:5173
```

> **数据库迁移**：Docker 启动或本地 `uvicorn` 启动时，后端 lifespan 自动执行 `alembic upgrade head`，无需手动操作。
>
> **PostgreSQL 本地安装提示**：可用 `docker compose up -d db` 仅启动数据库容器，无需本地安装 PostgreSQL。

> **时间规范**：系统统一使用北京时间（`Asia/Shanghai`）。PostgreSQL 的 `timestamptz` 仍保存时间点，应用和迁移连接、Docker 数据库会话及后端日志均显式使用北京时间；前端展示也显式指定北京时间，不依赖访问者电脑时区。公告失效时间按北京时间录入。历史时间无需迁移，读取时会按北京时间呈现。

---

## 2. 项目目录结构

```
/project-root
│
├── backend/             # FastAPI 后端
│   ├── app/
│   │   ├── main.py         # FastAPI 启动入口（lifespan: Alembic 迁移 + 种子管理员；历史回填需独立执行）
│   │   ├── api/v1/         # API 路由（users, questions, banks, exams, wrongs, rankings, analysis, supplements, notifications, feedback, practice_sessions）
│   │   ├── core/           # 配置、数据库引擎、JWT 安全
│   │   ├── models/         # SQLAlchemy ORM 模型（含考试、错题、知识补充、通知、公告和反馈）
│   │   ├── schemas/        # Pydantic 请求/响应（含考试结果、知识补充、通知、反馈和导入预览）
│   │   ├── services/       # 核心业务逻辑（含答案判分、统计缓存、题目完整性审计；attempt_scope 题库归属、statistical_identity 实体身份、display_names 展示名称、postgres_locks 命名空间锁）
│   │   └── utils/          # 工具类
│   ├── alembic/            # Alembic 数据库迁移
│   │   ├── env.py          # 迁移环境配置（复用项目 engine 和 Base.metadata）
│   │   ├── script.py.mako  # 迁移模板
│   │   └── versions/       # 版本化迁移脚本
│   ├── tests/              # unittest/pytest 契约测试（test_postgres_* 为需真实 PostgreSQL 的门禁，自建隔离库）
│   ├── alembic.ini         # Alembic 配置
│   ├── Dockerfile          # 后端容器镜像（基于 python:3.13-slim + uv）
│   ├── .dockerignore
│   ├── pyproject.toml      # 依赖管理（uv）
│   └── uv.lock             # 锁定版本
│
├── frontend/            # Vue 前端
│   ├── src/
│   │   ├── components/     # 可复用组件
│   │   │   ├── SupplementSubmit.vue  # 知识补充提交组件
│   │   │   ├── QuestionReviewDialog.vue # 题目/错题详情与知识补充
│   │   │   ├── NotificationCenter.vue # 用户通知中心（未读红点与一键已读）
│   │   │   ├── QuestionNavigator.vue # 共享题号导航（大题量窗口化）
│   │   │   ├── Changelog.vue # 更新日志
│   │   │   └── Feedback.vue # 公共需求/BUG 反馈墙与留言
│   │   ├── pages/          # 页面组件
│   │   │   ├── Login.vue           # 单页面登录/注册切换
│   │   │   ├── Home.vue            # 首页
│   │   │   ├── ExamList.vue        # 组卷列表
│   │   │   ├── ExamDetail.vue      # 答题页（含交卷后结果回顾）
│   │   │   ├── PracticeConfig.vue  # 练习模式配置页
│   │   │   ├── PracticeSession.vue # 练习模式答题页（逐题即时反馈）
│   │   │   ├── BrowseConfig.vue    # 背题模式配置页
│   │   │   ├── BrowseSession.vue   # 背题模式浏览页
│   │   │   ├── Dashboard.vue       # 个人看板
│   │   │   ├── Wrongs.vue          # 错题本
│   │   │   ├── Rankings.vue        # 排行榜
│   │   │   ├── Analysis.vue        # 学情分析
│   │   │   ├── AttemptDetail.vue   # 历史答题详情
│   │   │   └── admin/
│   │   │       ├── Banks.vue           # 题库管理
│   │   │       ├── Questions.vue       # 题目管理（CRUD+导入）
│   │   │       ├── Users.vue           # 用户管理
│   │   │       ├── AdminDashboard.vue  # 管理员数据看板
│   │   │       ├── AdminHealth.vue     # 系统健康页
│   │   │       ├── AdminSupplements.vue # 知识补充审批
│   │   │       └── AdminAnnouncements.vue # 系统公告管理
│   │   ├── router/         # Vue Router 配置（含 auth/admin 路由守卫）
│   │   ├── store/          # Pinia 用户状态管理
│   │   ├── services/       # HTTP 请求封装（http.ts）
│   │   ├── utils/          # 纯函数模块（examDraft 草稿 revision/标记状态机、multipleChoice 多选集合、questionNavigator 虚拟导航、answers、time，均配 *.test.ts）
│   │   └── types/          # TypeScript 接口定义
│   ├── Dockerfile          # 前端多阶段构建镜像（node:22-alpine → nginx:alpine）
│   ├── public/architecture-diagram.html # 首页弹框使用的自包含架构图
│   ├── nginx.conf          # Nginx 反向代理 /api/ 到后端
│   ├── .dockerignore
│   └── package.json
│
├── docs/
│   ├── requirements/       # 需求文档
│   └── DEVELOPMENT.md
│
├── scripts/                # 工具脚本
│   ├── init-db.py          # 历史初始化脚本；当前默认由 main.py lifespan 自动建表/迁移
│   ├── seed.py             # 种子管理员
│   ├── sample-questions.csv  # 15题示例题库
│   ├── backup.ps1          # Windows 数据库备份
│   ├── backup.sh           # Linux 数据库备份
│   ├── restore.ps1         # Windows 数据库恢复
│   ├── restore.sh          # Linux 数据库恢复
│   ├── smoke-api.py        # API Smoke Test
│   ├── audit_question_integrity.py # 只读题目答案/选项完整性审计
│   ├── audit_time_contract.py      # 只读数据库时间列/运行时区审计
│   ├── export-images.ps1           # Windows：生成内网迁移包（build + save images + archive）
│   ├── export-images.sh            # Linux/WSL 孪生实现；共用同一 Manifest Schema v2 校验器
│   ├── verify_release_package.ps1  # Windows：离线包级演练（manifest + 三 tar + --pull never）
│   ├── verify_release_package.sh   # Linux/WSL 孪生实现（跑演练前需先 docker compose down，不带 -v）
│   ├── verify_release_manifest.py  # manifest 的唯一判定（Schema v2），四条车道共用
│   ├── release.ps1                 # Windows 发布编排（fail-stop，永不构建镜像）
│   └── release.sh                  # Linux 发布编排（fail-stop，永不构建镜像）
│
├── migration_package/      # 迁移包输出目录（gitignored）
│   ├── postgres-pgvector-16-alpine.tar
│   ├── exam-backend.tar
│   ├── exam-frontend.tar
│   └── exam-system-source.tar
│
├── docker-compose.yml      # PostgreSQL 16 + 后端 + 前端（端口4074）
└── .gitignore
```

---

## Upload safety contract (OPT-13, 2026-09-14)

Administrator CSV/XLSX/TXT/DOCX imports use the following shared defaults:

- `UPLOAD_MAX_BYTES=10485760` (10 MiB compressed/request file limit)
- `UPLOAD_MAX_UNCOMPRESSED_BYTES=52428800` (50 MiB XLSX/DOCX archive limit)
- `UPLOAD_MAX_ARCHIVE_MEMBERS=20000` (ZIP member/workbook guard)
- `UPLOAD_MAX_ROWS=100000` (CSV/XLSX/TXT question row limit)

`backend/app/services/upload_limits.py` reads multipart files in bounded
chunks, rewinds the spooled file, validates ZIP metadata before parser
expansion, and maps violations to `{detail:{code,message,context}}` with HTTP
413 (`UPLOAD_TOO_LARGE`) or 422 (`INVALID_UPLOAD`). The same 10 MiB boundary
is enforced by `frontend/nginx.conf`; the backend middleware rejects known
oversized `Content-Length` requests before multipart parsing, while the Vue
upload picker rejects an oversized file before issuing a request. Change the environment values in
`.env`/Compose together with the proxy limit; do not raise only one side.

## 3. 数据库设计

### 3.1 users
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 用户唯一ID |
| username | varchar(50) UNIQUE | 用户名 |
| password_hash | varchar | bcrypt 密码哈希 |
| role | varchar(20) | `admin` / `user` |
| must_change_password | boolean | 是否必须先修改管理员初始密码或管理员重置的密码 |
| token_version | integer | 服务端 JWT 撤销版本；密码修改或重置后递增，旧 access/refresh token 立即失效 |
| create_time | timestamp | 注册时间 |

### 3.2 questions
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 题目ID |
| type | varchar(20) | `single`/`multiple`/`judge`/`fill`/`essay` |
| content | text | 题干 |
| options | json | A-F 选项数组（选择题）；判断题 `["正确","错误"]` |
| answer | text | 正确答案（多选用 JSON 字符串） |
| tags | json | 标签/知识点数组 |
| bank_id | int FK→question_banks | 所属题库ID |
| explanation | text | 答案解析（管理员填写，知识补充审批后也会更新） |

### 3.3 exams
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 组卷ID |
| name | varchar(100) | 组卷名称 |
| question_ids | json | 题目ID数组（旧，仅兼容旧导入） |
| question_score_map | json nullable | 旧版固定题目试卷的分值配置；新试卷使用 `exam_sections` |
| duration_minutes | int | 考试时长（分钟），默认30 |
| creator_id | int FK→users | 创建者ID |
| visibility | varchar(20) | `private`/`shared`/`official`，默认 `private` |
| bank_id | int FK→question_banks | 所属题库ID；题库被题目或试卷引用时不可删除 |
| shuffle_options | boolean | 考试/练习抽题时是否打乱单选、多选选项顺序 |
| auto_compose | boolean | 是否为自动组卷；创建时按题库库存和单题分值计算题数 |
| create_time | timestamp | 创建时间 |

### 3.4 exam_sessions（考试会话）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 会话ID |
| user_id | int FK→users | 参加用户 |
| exam_id | int FK→exams | 组卷ID |
| question_ids | json | 本次考试固定的题目ID数组 |
| question_snapshot | json | 题干、选项、答案、解析和分值快照 |
| started_at | timestamp | 服务端开始时间 |
| expires_at | timestamp | 服务端截止时间 |
| submitted_at | timestamp nullable | 提交时间；未提交时为空 |
| status | varchar(20) | `active`/`submitted`/`expired`；安全结算后统一为 `submitted` |
| draft_answers | jsonb | 服务端最后成功接收的答案草稿 |
| marked_question_ids | jsonb | 会话内标记题目 ID |
| draft_updated_at | timestamptz nullable | 最近草稿保存时间 |
| submission_reason | varchar(20) nullable | `manual`/`timeout`；无法安全结算的历史会话为空 |
| revision | int | 草稿乐观锁版本，从 0 开始；每次完整草稿写入成功后递增 |

考试开始时生成会话并冻结题目集合；提交时必须使用该会话，服务端按快照和 `expires_at` 校验，避免考试期间题库修改或客户端篡改影响成绩。

### 3.5 exam_sections（试卷组成规则）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 记录ID |
| exam_id | int FK→exams | 组卷ID |
| question_type | varchar(20) | 题型（single/multiple/judge/fill/essay） |
| question_count | int | 该题型抽取题数 |
| score_per_question | int | 每题分值 |

试卷通过 sections 定义组成，答题时自动从题库中按题型随机抽取对应数量题目。总分 = sum(count × score_per_question) = 100。自动组卷时，创建请求只需提交题型和每题分值，后端按题库库存计算并持久化 `question_count`，保证之后每次考试的总分和题量稳定。

### 3.6 attempts
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 尝试记录ID |
| user_id | int nullable FK→users | 当前用户引用；用户删除后 `SET NULL` |
| exam_id | int nullable FK→exams | 当前试卷引用；试卷删除后 `SET NULL` |
| user_id_snapshot | int nullable | 提交时用户ID |
| username_snapshot | varchar(50) nullable | 提交时用户名 |
| exam_name_snapshot | varchar(100) nullable | 提交时试卷名称 |
| bank_id_snapshot | int nullable | 提交时不可变题库ID；题库范围考试统计优先使用 |
| bank_name_snapshot | varchar(100) nullable | 提交时题库名称；仅用于历史展示回退 |
| answers | json | `{question_id: user_answer}` |
| score | int | 得分 |
| total_score | int | 本次试卷总分快照 |
| question_ids | json | 本次答题题目ID数组 |
| question_snapshot | json | 本次提交时的题目、题库名称、用户答案、正确答案、判定、解析和分值快照 |
| session_id | int FK→exam_sessions nullable | 关联考试会话；迁移 024 对非空值建立唯一索引，保证每个 session 只有一条 Attempt |
| timestamp | timestamp | 提交时间 |

### 3.7 knowledge_supplements（知识补充）
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 记录ID |
| question_id | int FK→questions | 关联题目 |
| user_id | int FK→users | 提交用户 |
| content | text | 补充内容 |
| status | varchar(20) | `pending`/`approved`/`rejected` |
| review_comment | text nullable | 管理员审批意见 |
| created_at | timestamp | 提交时间 |
| reviewed_at | timestamp | 审批时间 |
| reviewer_id | int FK→users | 审批管理员 |

用户提交知识补充 → 管理员审批 → 批准时 content（或编辑后）写入 question.explanation。

### 3.8 notifications / announcements（通知与公告）
`notifications` 保存面向单个用户的站内通知，支持已读状态和关联业务对象；`announcements` 保存管理员发布的全局公告，`announcement_reads` 单独记录每个用户的已读状态，避免为全体用户复制公告记录。

通知和公告均只在登录用户可见，管理员发布公告需要管理员权限。知识补充提交会提醒管理员，采纳或驳回会通知提交用户；驳回意见保存在 `knowledge_supplements.review_comment`。

### 3.9 feedback / feedback_comments（需求与 BUG 反馈）
`feedback` 保存用户提交的功能需求和 BUG，包含描述、复现信息、严重程度、处理状态和用户身份快照；`feedback_comments` 保存所有登录用户和管理员的公开留言。反馈及留言采用历史身份快照，用户删除后仍保留内容。

所有登录用户可查看全部反馈、打开详情和发表评论；管理员可更新 `pending/in_progress/resolved/rejected` 状态并填写处理说明。新反馈通知管理员，管理员处理结果通知提报用户。

### 3.9 wrongs
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 错题记录ID |
| user_id | int FK→users | 用户ID |
| question_id | int FK→questions | 题目ID |
| last_attempt | timestamp | 最近一次练习时间 |
| wrong_count | int | 错误次数 |
| streak | int | 连续答对次数 |
| mastered | boolean | 是否已达到掌握阈值 |

`wrongs` 对 `(user_id, question_id)` 建立唯一约束；答错采用并发安全 upsert，答对会更新连续答对状态和最近练习时间。

### 3.10 practice_attempts
| 字段 | 类型 | 描述 |
|------|------|------|
| id | serial PK | 练习记录ID |
| user_id | int FK→users | 用户ID |
| bank_id | int FK→question_banks nullable | 练习题库 |
| answers | json | `{question_id: user_answer}` |
| correct_count | int | 服务端重判后的正确数 |
| total_count | int | 本次记录的题目数 |
| event_id | varchar(128) nullable | 客户端事件幂等号；同一用户重复提交相同事件只保留一条 |
| user_id_snapshot / username_snapshot | int / varchar(50) nullable | 提交时用户身份 |
| bank_id_snapshot / bank_name_snapshot | int / varchar(100) nullable | 提交时题库身份 |
| question_snapshot | json nullable | 每道题的题干、题型、答案、题库、用户答案和判定快照 |
| timestamp | timestamp | 记录时间 |

`attempts`、`practice_attempts` 和知识补充记录使用不可变身份/题目快照。删除用户、题目、试卷或题库只解除 live FK，不级联删除历史事件；统计、看板、导出和排行榜按快照优先，当前表仅作为旧数据兼容回退。

---

## 4. 后端 API 设计

所有 API 统一前缀 `/api/v1`。

### 4.0 权限访问矩阵
| 健康检查（/about/health） | 读取 | ✅ | ❌ 403 |
| 系统资源（`/about` 全端点） | 读取 | ✅ 完整响应 | ❌ 403（整端点仅管理员） |

| 资源 | 操作 | 管理员 (admin) | 普通用户 (user) |
|------|------|---------------|-----------------|
| 题目 (questions) | 读取 | ✅ 全部 | ✅ 全部 |
| 题目 (questions) | 增/改/删/导入 | ✅ | ❌ 403 |
| 试卷 (visibility=official) | 读取/答题/排行榜 | ✅ 全部 | ✅ 全部 |
| 试卷 (visibility=shared) | 读取/答题/排行榜 | ✅ 全部 | ✅ 全部 |
| 试卷 (visibility=private) | 读取/答题/排行榜 | ✅ 全部 | ✅ 仅本人创建 |
| 试卷创建 | 创建 | ✅（可选 official/shared/private） | ✅（仅 shared/private） |
| 试卷可见性变更 | 更新 | ✅ 任意试卷 | ✅ 仅本人的试卷，不可设 official |
| 答题结果 (attempts) | 查看 | ✅ 全部用户的明细 | ✅ 仅本人的明细 |
| 答题结果 | 导出 CSV | ✅ | ❌ 403 |
| 错题本 | 查看/重练/删除 | ✅ 任意用户 | ✅ 仅本人 |
| 个人看板 | 查看 | ✅ 任意用户 | ✅ 仅本人 |
| 学情分析（汇总数据） | 查看 | ✅ | ✅（仅汇总，无用户级明细） |
| 学情分析（生成易错题库） | 操作 | ✅ | ❌ 403 |
| 用户管理 | CRUD | ✅ | ❌ 403 |

权限实现方式：
- `require_admin()` — 管理员专用接口
- `require_self_or_admin()` — 用户私有资源校验
- `_ensure_exam_visible()` — 试卷可见性校验（admin 可见全部，user 仅可见官方或本人创建）
- `get_results` 对非管理员自动过滤 `user_id == current_user.id`
- `GET /about` 整端点挂 `require_admin`：响应含 `hostname`、`platform`、`python_version`、`uptime_seconds`、CPU/内存/磁盘明细、技术栈版本号与全站业务计数，属运维敏感信息；`_about_cache` 是无角色维度的进程级单槽缓存，按角色裁剪响应体存在把管理员完整响应串给普通用户的越权风险，故用依赖层门禁而非响应裁剪。

### 4.1 用户管理
- **POST /api/v1/users/register** – 注册新用户（201）
- **POST /api/v1/users/login** – 登录，返回 JWT token 和 `must_change_password` 标记
- **POST /api/v1/users/refresh** – 使用 refresh token 换取新的 access/refresh token；refresh token 必须包含正确的 `type/ver/iat` 且版本仍与用户一致，否则 401
- **GET /api/v1/users/me** – 获取当前用户信息
- **PUT /api/v1/users/me/password** – 修改密码；成功返回新的 access/refresh token 对并立即撤销旧 token
- JWT access/refresh token 均包含 `sub`、`type`、`exp`、`iat`、`ver`；所有受保护请求都会加载用户并校验 `ver == users.token_version`，失败统一返回 401。
- `must_change_password=true` 的用户仅允许登录、刷新、查看 `/users/me` 和修改密码；考试、练习、统计、题库、错题、通知、反馈等业务接口返回 403 `PASSWORD_CHANGE_REQUIRED`。
- **GET /api/v1/users/{id}/dashboard** – 个人看板数据（按题库划分的统计数据：考试次数/正确率/错题数/平均分/最高分/题型正确率/得分历史；全局练习题数；仅本人或管理员）

### 4.2 题库管理（管理员）
- **GET /api/v1/banks** – 获取按 `sort_order` 排序的题库列表，返回 `is_default` 标记
- **POST /api/v1/banks** – 创建题库；无默认题库时新建题库自动成为默认题库
- **PUT /api/v1/banks/{id}** – 编辑题库名称、描述或来源配置
- **DELETE /api/v1/banks/{id}** – 删除未被题目/试卷引用的题库；删除默认题库后自动将当前顺序第一的题库设为默认
- **PUT /api/v1/banks/settings** – 管理员批量保存题库顺序和默认题库；`bank_order` 必须完整且不重复，数据库保证最多一个默认题库
- **GET /api/v1/questions** – 查询题目（可选 type/tag/search/bank_id 筛选，skip/limit 分页）
- **POST /api/v1/questions** – 创建单题（201）
- **GET /api/v1/questions/{id}** – 获取单题
- **PUT /api/v1/questions/{id}** – 编辑题目
- **DELETE /api/v1/questions/{id}** – 删除题目（204）
- **POST /api/v1/questions/import** – 批量导入 CSV / XLSX / TXT（传统 `.xls` 需先另存为 `.xlsx`；支持 `exam_name` 表单参数自动创建固定题目组卷，题目文件中的旧 `score` 列会被忽略；支持 `column_mapping` JSON 参数映射列名）
- **POST /api/v1/questions/import/preview** – 预览文件内容，返回 headers + 前 5 条样本 + 总条数
- **POST /api/v1/questions/convert-word** – 解析 .docx 文件，返回结构化题目行 + 未解析文本（管理员）

选择题写入（手动创建/编辑、导入预览和最终导入）统一校验：单选正确答案必须恰好匹配一个 `options` 选项；多选答案必须为非空、无重复且全部属于 `options`。创建/编辑接口失败时返回结构化 `400`（`detail.code/message/context`）；导入接口在结果中逐行返回校验错误。`backend/app/services/question_integrity.py` 提供只读审计函数，`scripts/audit_question_integrity.py` 仅负责数据库遍历和 JSON 输出；阻断问题与旧客户端逗号选项 warning 分开输出，不会自动改写存量题目。

### 4.3 组卷与练习
- **GET /api/v1/exams** – 获取所有组卷列表（含 sections 配置；用户可见 official + shared + 本人创建）
- **POST /api/v1/exams/compose-preview** – 预览自动组卷分布（返回每类题数/小计、库存、候选数量、是否随机及十分钟用户绑定 `composition_token`）；配置变化或库存变化后需重新预览
- **POST /api/v1/exams** – 创建组卷（手动模式的 sections 定义题型/题数/每题分值，总分必须=100；自动模式传 `auto_compose=true`，sections 只定义题型/每题分值并提交预览返回的 `composition_token`，后端复核用户、有效期、配置和库存后持久化题数；`question_type` 不允许重复，重复返回 400；支持 `visibility` 字段）；支持 `shuffle_options` 字段（打乱选项顺序）
- **GET /api/v1/exams/{id}** – 获取组卷信息（含 sections）
- **PUT /api/v1/exams/{id}** – 更新试卷名称、时长、打乱选项或完整组卷配置；管理员可更新任意试卷，创建者可更新自己的试卷；sections 更新会重新校验题型唯一、题库库存、自动组卷和总分=100，自动模式同样必须提交有效 `composition_token`，固定题目导入卷不支持改组卷配置
- **GET /api/v1/exams/{id}/questions** – 兼容旧客户端：根据 sections 从题库随机抽取题目并返回题目/选项/分值，但不返回答案和解析；当试卷 `shuffle_options=true` 时，单选题/多选题选项顺序随机打乱。正式考试应使用 `/start`，因为该接口每次请求可能重新抽题
- **POST /api/v1/exams/{id}/start** – 创建考试会话（201），返回固定题目快照、`session_id`、`started_at`、`expires_at` 和当前草稿 `revision`；开始考试的题目响应会隐藏答案和解析，提交后由服务端结果返回
- **PUT /api/v1/exams/{id}/sessions/{session_id}/draft** – 保存完整答案/标记草稿，必须携带上次读取的 `expected_revision`；成功返回递增后的 `revision`。版本过期返回 `409`、`code=DRAFT_CONFLICT`，`context` 包含 `server_revision`、`server_answers` 和 `server_marked_question_ids`，服务端不会覆盖较新草稿。
- **PATCH /api/v1/exams/{id}/visibility** – 更新试卷可见性（创建者可切换 private↔shared，管理员可设 official）
- **POST /api/v1/exams/{id}/submit** – 提交答案，必须携带对应 `session_id` 和完整且顺序一致的 `question_ids`；新客户端同时携带 `expected_revision`，服务端按会话快照重判并拒绝越权、重复提交、版本冲突和超时请求，返回 `AttemptResult`
- **GET /api/v1/exams/{id}/results** – 获取组卷所有提交记录
- **GET /api/v1/exams/{id}/rankings** – 指定组卷排行榜（得分降序）
- **GET /api/v1/exams/{id}/export** – 导出组卷所有提交记录为 CSV（管理员，返回文件下载）
- **GET /api/v1/questions/practice**：兼容旧客户端的整批自由练习抽题（types/order/limit/bank_id 过滤；order=random 打乱题目顺序；shuffle_options=true 打乱单选/多选选项顺序）；新客户端使用会话化接口
- **POST /api/v1/practice-sessions**：创建自由练习/背题会话。服务端固定并持久化题目 ID 顺序，响应仅返回总数、分页元数据、题目 ID/题型和过期时间，不返回题目正文
- **GET /api/v1/practice-sessions/{session_id}**：读取当前用户的会话元数据（含已答/答对题 ID 以恢复导航状态）；过期会话返回 410
- **GET /api/v1/practice-sessions/{session_id}/items?offset=0&limit=50**：按索引分页返回题目；练习模式未作答题目隐藏 answer/explanation，背题模式直接返回
- **POST /api/v1/practice-sessions/{session_id}/answers**：练习模式单题即时判分，锁定会话行并以 `session_id + question_id` 生成服务端幂等键；PracticeAttempt、Wrong 与 session.answers 在同一事务提交，正确答案仅在提交后返回
- **DELETE /api/v1/practice-sessions/{session_id}**：删除当前用户的活动会话，释放活动会话配额

答题判分统一走后端答案判定逻辑：单选/判断去除空白并忽略大小写；多选题按选项集合比较，用户提交顺序不影响正确性；填空/简答去除首尾空白后比较。考试提交和练习记录均由服务端重新判分，不信任客户端传入的 `correct` 字段。

### 4.4 提交响应（AttemptResult）
```json
{
  "attempt_id": 1,
  "score": 8,
  "total": 15,
  "details": [
    { "question_id": 1, "correct": true, "user_answer": "A", "correct_answer": "A", "score": 1, "max_score": 1 },
    { "question_id": 2, "correct": false, "user_answer": "B", "correct_answer": "C", "score": 0, "max_score": 1 }
  ]
}
```

### 4.5 学情分析

- **GET /api/v1/analysis/dashboard** – 分析仪表盘：整体正确率、活跃用户数、难题Top10、高频错题Top10（可选 `bank_id`）；返回 `practice_items`（练习答题次数）、`exam_attempts`（考试提交次数）
- **GET /api/v1/analysis/questions** – 每题分析：按历史答题快照计算总次数、正确数、正确率和错误数（可选 `bank_id`/`min_attempts`/`sort`/`limit`；已删除题目仍可显示）
- **GET /api/v1/analysis/admin-dashboard** – 管理员数据看板：用户活跃排行、题库使用统计、题型正确率、最近提交记录（仅管理员）
- **POST /api/v1/analysis/generate-bank** – 生成易错题题库（`name`/`threshold`/`max_questions`/`source_bank_id`），命中题目会完整复制进新题库（原题库不变），`source_config` 记录分析源与来源题目 ID
- **POST /api/v1/analysis/record-practice-attempt** – 记录自由练习答案（`bank_id`、**必填 `event_id`**、`answers`）；服务端校验题目归属、重新判分，并在同一事务中更新错题；同一用户重复使用 `event_id` 幂等返回 204，**缺少 `event_id` 返回 400（`EVENT_ID_REQUIRED`）**
- **POST /api/v1/analysis/record-practice-mistakes** – 兼容旧客户端记录自由练习中的错题（`list[{question_id, user_answer}]`），服务端校验为错误后 upsert 到 Wrong 表；新客户端应使用 `record-practice-attempt`

### 4.6 答题记录详情
- **GET /api/v1/attempts/{attempt_id}** – 获取单次提交的完整答题详情（含题干、选项、用户答案、正确答案、每题得分和正误；仅本人或管理员）

### 4.7 错题本
- **GET /api/v1/users/{id}/wrongs** – 获取错题列表（可选 type/tag/bank_id 筛选）
- **POST /api/v1/users/{id}/wrongs/retry** – 返回所有错题用于重练
- **DELETE /api/v1/users/{id}/wrongs/{question_id}** – 删除错题记录（204）

用户私有资源（个人看板、错题本）必须校验本人或管理员权限；试卷详情、抽题、提交、结果、组卷排行榜需校验当前用户可见性（管理员可见全部，普通用户可见官方试卷和本人创建的试卷）。

### 4.8 排行榜
- **GET /api/v1/pk/rankings/summary** – 一次返回排行榜页面所需的全部类型（total_score/avg_score/accuracy/supplements/attempts/activity）；可选 `bank_id` 参数筛选题库，对 total_score/avg_score/accuracy/attempts 生效，supplements/activity 始终全局统计。排行榜页面使用该接口，避免首次加载并发扫描历史数据。
- **GET /api/v1/pk/rankings** – 兼容旧客户端的单类型排行榜（`type`: total_score/avg_score/accuracy/supplements/attempts/activity；可选 `bank_id` 参数筛选题库，对 total_score/avg_score/accuracy/attempts 生效；supplements/activity 始终全局统计）
- **GET /api/v1/exams/{id}/rankings** – 指定组卷排行榜

### 4.8.1 首页系统信息与统计接口性能

- **GET /api/v1/about** – 管理员专用（`require_admin`）的首页系统信息、资源使用率和全局统计接口，普通用户访问整端点返回 403；接口结果在后端进程内缓存 5 秒（进程级无角色维度单槽缓存，靠依赖层门禁保证不跨角色泄漏），CPU 采样使用非阻塞方式，避免首页请求被系统资源采样阻塞。
- **GET /api/v1/about/health** – 管理员健康探测：数据库连接、后端运行信息、系统资源及时间契约诊断。`database.timezone` 返回当前 PostgreSQL 会话时区；`clock` 返回应用规范时区（`Asia/Shanghai`）、带 `+08:00` 的当前时间和仅用于对照的 UTC 同一时刻。
- **GET /api/v1/about/health/logs** – 管理员读取后端进程最近日志，`limit` 范围为 1–5000，默认 200；日志仅保留内存环形缓冲中的最近 5000 条。
- **GET /api/v1/about/health/logs/export** – 管理员下载限定条数的纯文本日志，`limit` 范围为 1–5000，默认 1000。
- `/analysis/dashboard`、`/analysis/questions`、`/analysis/admin-dashboard`、`/users/{id}/dashboard` 和 `/pk/rankings/summary` 均应优先复用一次解析后的历史快照，避免按题库或用户重复扫描历史记录。
- 首页仅管理员每 30 秒轮询一次 `/about` 以更新资源指标；普通用户不请求该接口，首页个人数据改由 `/users/{id}/dashboard` 获取。短缓存只影响资源/数量展示的实时性，不影响考试、提交和历史统计数据。

后端日志输出到 stdout，并由 Docker `json-file` 驱动按 10 MB × 3 个文件轮转；应用、Uvicorn 和 PostgreSQL 日志使用 `Asia/Shanghai`。题库导入日志只记录数量和题库 ID，不记录答案、选项、解析或 SQL 参数。健康页日志来自当前后端进程，不读取宿主机日志文件，多 worker 部署时各 worker 的内存日志相互独立。健康页中的 `clock.now` 与 `clock.utc_now` 描述同一瞬时点，不能相加；服务器操作系统即使已经是北京时间，`now_beijing()` 也只进行带时区表示，不会再次增加 8 小时。

### 4.9 知识补充
- **POST /api/v1/questions/{question_id}/supplements** – 用户提交知识补充（201；练习/考试/背题模式均可）
- **GET /api/v1/admin/supplements** – 管理员查看补充列表（可选 `status` 参数：pending/approved/rejected）
- **GET /api/v1/admin/supplements/pending-count** – 管理员获取待处理知识补充数量，用于后台导航提示
- **PATCH /api/v1/supplements/{supplement_id}** – 管理员审批（`status: approved|rejected`，可选 `content` 编辑补充内容）；批准后自动更新对应题目的 `explanation` 字段

提交接口要求通过 `require_password_ready`，审批和列表仅管理员可用。强制改密用户应先完成密码修改；审批时 `content` 为空则使用原补充内容写回解析；审批必须针对 `pending` 记录，`review_comment` 用于反馈审批意见。

### 4.10 通知与公告
- **GET /api/v1/notifications/feed** – 获取当前用户的个人通知和有效全局公告，返回未读总数
- **GET /api/v1/notifications** – 获取当前用户个人通知，可用 `unread_only` 和 `limit` 筛选
- **GET /api/v1/notifications/unread-count** – 获取个人通知与全局公告合计未读数
- **POST /api/v1/notifications/{id}/read** – 标记个人通知已读
- **POST /api/v1/notifications/read-all** – 标记个人通知和当前有效系统公告全部已读
- **POST /api/v1/announcements/{id}/read** – 标记全局公告已读
- **POST /api/v1/admin/announcements** – 管理员发布全局公告（支持 `info/success/warning/danger` 和可选失效时间）
- **GET /api/v1/admin/announcements** – 管理员查看已发布公告

通知中心位于登录后顶部导航。第一阶段采用登录/页面打开时拉取，不引入 WebSocket、邮件或浏览器推送。

### 4.11 需求与 BUG 反馈
- **POST /api/v1/feedback** – 登录用户提交功能需求或 BUG（201）
- **GET /api/v1/feedback** – 登录用户查看全部提报，支持 `type` 和管理员专用 `status` 筛选
- **GET /api/v1/feedback/{id}** – 查看反馈详情及全部公开留言
- **POST /api/v1/feedback/{id}/comments** – 登录用户追加公开留言
- **GET /api/v1/feedback/pending-count** – 管理员获取待处理数量
- **PATCH /api/v1/feedback/{id}** – 管理员更新状态和处理说明；处理说明同时写入留言并通知提报用户

---

## 5. 前端架构说明

### 5.1 页面路由
| 路径 | 页面 | 权限 | 说明 |
|------|------|------|------|
| `/login` | 登录/注册 | 公开 | 单页面登录/注册切换 |
| `/` | 首页 | 登录用户 | 功能入口导航（考试/练习/背题/看板/错题/排行） |
| `/exams` | 考试模式 | 登录用户 | 组卷列表 + 创建试卷对话框（手动配置题型/题数/分值或自动配置题型/分值） |
| `/exams/:id` | 考试答题 | 登录用户 | 答题 + 交卷后结果回顾，导航网格按题型分组 |
| `/exams/:id/rankings` | 组卷排行榜 | 登录用户 |
| `/practice` | 练习模式配置 | 登录用户 | 选择题库/题型/顺序/题数 |
| `/practice/session` | 练习模式答题 | 登录用户 | 会话化分页取题、相邻页预取、逐题作答即时反馈 |
| `/browse` | 背题模式配置 | 登录用户 | 选择题库/题型/题数 |
| `/browse/session` | 背题模式浏览 | 登录用户 | 直接看题+答案+解析，可提交知识补充 |
| `/dashboard` | 个人看板 | 登录用户 |
| `/wrongs` | 错题本 | 登录用户 | 列表/筛选/移除/清空；可查看题目、答案、解析和错题记录，并提交知识补充；重练模式逐题作答即时反馈 |
| `/rankings` | 排行榜 | 登录用户 | 全局排行榜 |
| `/analysis` | 学情分析 | 登录用户 | 整体正确率/难题Top10/高频错题；可查看题目详情并提交知识补充 |
| `/admin` | 题库管理 | 管理员 |
| `/admin/dashboard` | 数据看板 | 管理员 | 用户活跃/题库使用/题型正确率 |
| `/admin/health` | 系统健康 | 管理员 | 健康探测+系统资源 |
| `/admin/supplements` | 知识审批 | 管理员 | 待审批/已采纳/已驳回三栏 |
| `/admin/announcements` | 系统公告 | 管理员 | 发布和查看全局公告 |
| `/changelog` | 更新日志 | 登录用户 | 查看结构化版本更新记录，适配三种主题 |
| `/feedback` | 需求与 BUG 反馈 | 登录用户 | 浏览全部反馈、提交提报、查看详情和留言 |
| `/admin/feedback` | 反馈处理 | 管理员 | 查看全部反馈、留言和更新处理状态 |
| `/admin/users` | 用户管理 | 管理员 |
| `/admin/banks/:bankId/questions` | 题目管理 | 管理员 | 指定题库的 CRUD + 导入 |

### 5.2 答题页面（ExamDetail.vue）
- **顶部栏**：组卷名称、得分（交卷后）/ 倒计时（交卷前）、进度统计
- **左侧面板**：由 `QuestionNavigator.vue` 提供按题型分组导航；超过 300 项将组标题和题目行统一纳入固定行高窗口化渲染，当前题滚动定位按同一行模型计算
- **大题量练习/背题**：配置页先创建 `practice_sessions` 会话，答题页仅保留题目 ID/题型元数据并按 50 题分页加载；页请求去重、相邻页预取和导航序号保护避免旧响应覆盖当前题。会话默认 120 分钟过期、单用户最多 3 个活动会话，可用 `PRACTICE_SESSION_*` 环境变量调整。
  - **2026-09-14 验收结果**：会话创建仅查询候选题 `id/type`，同题幂等键由服务端派生，PracticeAttempt/Wrong/session.answers 在单事务提交；10000 题库 50 题会话与 20 路同题并发已通过 AC-FIX-15～19。
   - 支持题号跳转、全部/未答/已标记筛选，导航项可使用键盘 Enter/Space 激活并自动滚入当前题
   - 四位及以上题号隐藏题型短徽标，标记使用独立角标/描边，避免题号和徽标重叠
   - **2026-09-14 验收结果**：虚拟模式已将题型组标题纳入统一固定行高模型；1000/5000/10000 题保留四类分组，题号跳转、键盘导航和 375px 移动端无横向溢出。
   - 交卷前：灰=未答、绿=已答、蓝=当前
  - 交卷后：绿=正确、红=错误
- **右侧面板**：单题展示，A-F 选项
  - 交卷后选项禁用，绿色高亮正确答案，红色高亮错误选择
  - 填空/简答题仅交卷后显示答案对比
- **底部栏**：提交按钮（交卷前）/ 返回按钮（交卷后）
- 倒计时归零自动交卷
- 进入考试先调用 `POST /exams/{id}/start` 获取 `session_id`、服务端截止时间和题目快照；提交时发送该会话的完整 `question_ids`，后端按快照评分
- **发布状态（2026-09-14 第二轮复验）**：统一结算、唯一 Attempt、双标签页草稿冲突等原 AC-FIX 场景仍有效，但主交卷接口允许省略 revision，且到期 worker 的“批量加锁、逐条提交”不能保证剩余对象持续持锁。考试链路重新进入待修复状态，按 `OptimizationConstructionPlan.md` 第 28 节 G1/G2 与 AC-REV2-1～8 验收后方可发布。
- **底部栏**：提交按钮（交卷前）/ 返回按钮（交卷后）
- 倒计时归零自动交卷

### 5.3 状态管理
- Pinia `useUserStore`：token、用户信息、登录/登出/注册
- `NotificationCenter.vue`：加载个人通知和全局公告、固定触发区未读红点、单条标记已读和一键全部已读；App 顶部工具区在窄屏独立成行，避免通知数量挤占导航

### 5.4 HTTP 服务封装
- `frontend/src/services/http.ts`：Axios 实例，自动附加 JWT 请求头；access token 失效时自动刷新并重试，交卷认证失败不清除考试状态；错误日志不输出请求体

---

## 6. 部署方案

### 6.1 Docker 部署（推荐）

```bash
# 构建并启动全部服务
docker compose up -d --build

# 查看日志
docker compose logs -f

# 停止并移除容器（保留数据卷）
docker compose down
```

**数据库迁移**：Docker 启动时后端 lifespan 自动执行 `alembic upgrade head`，无需手动操作。迁移 014 会回填旧考试记录的题目快照、增加练习事件幂等约束、保护题库引用和标记初始管理员必须改密；迁移 015 增加通知、公告、公告已读状态和知识补充审批意见；迁移 016 增加题库自定义顺序、默认题库及唯一默认约束；迁移 017 增加考试/练习/知识补充的历史身份与题目快照，并将历史关联 FK 改为 `SET NULL`；迁移 018 移除题目固有分值并转移旧试卷配置；迁移 019 增加自动组卷标记；迁移 020 增加反馈和公开留言表；迁移 021 增加用户 token 版本；迁移 022 增加考试会话草稿与标记字段；迁移 023 增加会话化练习；迁移 024 保证每个考试会话至多一条 Attempt；迁移 025 增加考试草稿 revision 乐观锁版本；迁移 026 增加 `answer_facts` 统计事实表及索引；迁移 027 增加事实题干快照；迁移 028 为 Attempt 增加题库ID/名称快照；迁移 029/030从事实和现存题库补充历史题库快照。OPT-06 不新增表，预览凭证为签名 JWT，默认由 `AUTO_COMPOSE_PREVIEW_REQUIRED=true` 开启。

迁移 027 在 `answer_facts` 中增加题干 `content_snapshot`，用于题目修改/删除后的历史分析展示；当前迁移 head 为 030。

#### 手动执行迁移
```bash
# 进入后端容器执行迁移
docker compose exec backend sh -c "cd /app && uv run alembic upgrade head"

# 查看当前版本
docker compose exec backend sh -c "cd /app && uv run alembic current"

# 生成新的自动迁移（本地开发环境，需先启动数据库）
cd backend
uv run alembic revision --autogenerate -m "描述变更"
```

启动后访问 `http://<局域网IP>:4074`。

### 6.2 已有内网实例升级（数据库安全要求）

内网已有数据时，升级只替换应用镜像和源码，不重建数据库。以下命令在目标机器原 Compose 项目目录执行；完整说明和变量解释见 [DEPLOYMENT.md](./DEPLOYMENT.md) 的「已有内网系统升级（保留原数据库）」。

> **发布阻断提示**：以下历史命令只说明如何保留原 pgdata，不构成 014→030 完整验收。第七轮确认当前流程缺少 014 预检、回填和 parity 的失败即停编排；在 `Review7AcceptanceReport.md` 的 R7-S0 完成前，不得直接用于正式线上升级。

~~~powershell
$ProjectDir = "C:/ExamPracticeSystem"
$PackageDir = "C:/migration_package"
$BackupDir = "C:/ExamPracticeSystem-backups"

Set-Location $ProjectDir
docker compose ps
docker volume ls | Select-String "pgdata"

New-Item -ItemType Directory -Force $BackupDir | Out-Null
$BackupPath = Join-Path $BackupDir ("before-upgrade_{0}.sql" -f (Get-Date -Format "yyyyMMdd_HHmmss"))
& (Join-Path $ProjectDir "scripts/backup.ps1") -OutputPath $BackupPath
$BackupFile = Get-Item $BackupPath -ErrorAction Stop
if ($BackupFile.Length -le 0) { throw "Database backup is empty: $BackupPath" }
$BackupFile | Select-Object FullName, Length

# 旧版本没有 .env 时，才执行下面两行；已有 .env 不要覆盖
Copy-Item (Join-Path $PackageDir ".env.example") (Join-Path $ProjectDir ".env")
notepad (Join-Path $ProjectDir ".env")

docker compose config --quiet
docker load -i (Join-Path $PackageDir "postgres-pgvector-16-alpine.tar")
docker load -i (Join-Path $PackageDir "exam-backend.tar")
docker load -i (Join-Path $PackageDir "exam-frontend.tar")
tar -xf (Join-Path $PackageDir "exam-system-source.tar") -C $ProjectDir
docker compose config --quiet
docker compose up -d --no-build
docker compose ps
docker compose logs --tail=100 backend
~~~

Ubuntu / Linux 服务器使用下面的等价流程（在原 Compose 项目目录执行）：

~~~bash
PROJECT_DIR=/opt/exam-practice-system
PACKAGE_DIR=/opt/migration_package
BACKUP_DIR=/opt/exam-practice-backups

cd "$PROJECT_DIR"
docker compose ps
docker volume ls --filter name=pgdata
mkdir -p "$BACKUP_DIR"
BACKUP_PATH="$BACKUP_DIR/before-upgrade_$(date +%Y%m%d_%H%M%S).sql"
bash "$PROJECT_DIR/scripts/backup.sh" --output "$BACKUP_PATH"
test -s "$BACKUP_PATH"

# 旧版本没有 .env 时才执行；已有 .env 不要覆盖
if [ ! -f "$PROJECT_DIR/.env" ]; then
  cp "$PACKAGE_DIR/.env.example" "$PROJECT_DIR/.env"
  nano "$PROJECT_DIR/.env"
fi

docker load -i "$PACKAGE_DIR/postgres-pgvector-16-alpine.tar"
docker load -i "$PACKAGE_DIR/exam-backend.tar"
docker load -i "$PACKAGE_DIR/exam-frontend.tar"
tar -xf "$PACKAGE_DIR/exam-system-source.tar" -C "$PROJECT_DIR"
cd "$PROJECT_DIR"
docker compose config --quiet
docker compose up -d --no-build
docker compose ps
docker compose logs --tail=100 backend
~~~

迁移包内的数据库镜像是含 pgvector 的 `epcs-postgres-pgvector:16-alpine-0.8.6`（或出包时 `POSTGRES_IMAGE` 指定的镜像）；manifest 的 `database_image` / `database_image_id` 记录其身份。目标机 `.env` 若设置 `POSTGRES_IMAGE`，必须与 manifest 一致，否则 Compose 会去找另一个未随包交付的镜像。原版 `postgres:16-alpine` 没有 `vector` 扩展，迁移 032 会失败。

如果当前用户不在 docker 用户组，备份命令也要使用 sudo bash ...，并给每条 docker compose/docker load 命令加 sudo。

Ubuntu 旧版本没有 .env 时，必须填写原数据库的 POSTGRES_DB、POSTGRES_USER、POSTGRES_PASSWORD 和 DATABASE_URL；不要使用开发机配置或模板占位符。升级已有实例不要执行 restore.sh，也不要执行 down -v、删除 pgdata 卷或带 --volumes 的清理命令。

如果旧版本没有 .env，编辑模板时必须填写原数据库的 POSTGRES_DB、POSTGRES_USER、POSTGRES_PASSWORD 和 DATABASE_URL；不要直接使用模板中的占位符。SECRET_KEY 必须至少 32 位，旧密钥不足 32 位时必须生成新值；这会使旧登录会话失效，但不会删除数据库数据。ADMIN_PASSWORD 只在数据库没有管理员时用于创建初始管理员。

后端启动时会自动执行增量 alembic upgrade head。docker load 只导入镜像，docker compose up -d --no-build 会复用原数据库容器和 pgdata 卷。不要执行 docker compose down -v、docker volume rm、docker system prune --volumes，也不要使用开发机的 .env 或执行 restore.ps1 覆盖已有数据库。升级失败时先查看日志并保留备份，由管理员决定是否恢复。

全新部署才可以从 .env.example 创建 .env。scripts/export-images.ps1 只会将 .env.example 放入迁移包，不会复制真实 .env 或数据库内容。

### 6.3 服务说明
| 服务 | 镜像 | 端口映射 | 说明 |
|------|------|---------|------|
| db | `${POSTGRES_IMAGE:-epcs-postgres-pgvector:16-alpine-0.8.6}` | — | PostgreSQL 16 + pgvector 0.8.6（与生产同 Alpine/musl 底座）；凭据由 `.env` 提供，数据持久化到 `pgdata` 卷。离线包内为 `postgres-pgvector-16-alpine.tar` |
| backend | 本地构建 | `${BACKEND_PORT:-8000}:8000` | FastAPI + Uvicorn，自动 Alembic 迁移 + 种子管理员；宿主机端口冲突时可设置 `BACKEND_PORT` |
| frontend | 本地构建 | 4074:80 | Nginx 托管前端静态文件 + 反向代理 `/api/` |

### 6.4 手动部署
- **前端**：`cd frontend && pnpm install && pnpm run build`，将 `dist/` 部署到 Nginx
- **后端**：`cd backend && uv sync && uv run uvicorn app.main:app --host 0.0.0.0 --port 8000`
- **数据库**：`docker compose up -d db` 或本地安装 PostgreSQL

### 6.5 备份与恢复

Ubuntu/Docker 使用 bash scripts/backup.sh 和 bash scripts/restore.sh，Shell 文件固定为 LF 换行。旧迁移包如果出现 $'\r': command not found，可临时执行 sed -i 's/\r$//' scripts/backup.sh scripts/restore.sh；最新迁移包已通过 .gitattributes 避免该问题。

提供 PowerShell (`.ps1`) 和 Shell (`.sh`) 两份脚本，支持 Docker 和本地 PostgreSQL 两种模式。

#### 备份
```bash
# Docker 模式（默认）
.\scripts\backup.ps1                         # 保存到 backup_<时间戳>.sql
.\scripts\backup.ps1 -OutputPath "backup.sql" # 自定义文件名

# 本地 PostgreSQL
.\scripts\backup.ps1 -Local                   # 连接 localhost:5432
.\scripts\backup.ps1 -Local -DbHost 192.168.1.5 -Port 5432 -User myuser

# Linux/Mac
./scripts/backup.sh
./scripts/backup.sh --local
```

备份文件包含 `--clean`（DROP TABLE IF EXISTS），恢复时可覆盖已有数据。

#### 恢复
```bash
# Docker 模式（默认）
.\scripts\restore.ps1 -InputPath "backup_20260525_120000.sql"

# 本地 PostgreSQL
.\scripts\restore.ps1 -InputPath "backup.sql" -Local

# Linux/Mac
./scripts/restore.sh -i backup_20260525_120000.sql
./scripts/restore.sh -i backup.sql --local
```

> **⚠️ 风险提示**：恢复操作会覆盖数据库中所有现有数据。执行前有 5 秒倒计时，可按 Ctrl+C 取消。不要在生产环境或多人同时使用期间执行恢复。
>
> **本地 PostgreSQL 密码**：脚本不内嵌密码，请通过 `~/.pgpass` 文件或 `PGPASSWORD` 环境变量提供认证。

---

## 7. 质量门禁

仓库已有 `.github/workflows/quality-gates.yml` 作为自动化基线：后端使用 PostgreSQL执行 compileall、unittest、pytest、Ruff、依赖审计、维护脚本编译和 Alembic upgrade/current；前端执行 type-check、Vitest、build、Playwright 和生产依赖审计，并检查 Compose 配置和提交范围内的 diff 空白。facts 双开关矩阵（off/off 与 on/on）已接入非空确定性 fixture 和全局+逐题库对账，`postgres-integration` job 运行 PostgreSQL 并发与迁移契约测试。但当前迁移自动化只覆盖 023→head，frontend job 也未启动真实后端/数据库业务环境。

按 2026-09-16 业务决策，完整 GitHub CI 与 Firefox/WebKit 矩阵暂缓，不作为当前上线阻断；当前发布候选必须由本地/容器一键 `release-check` 执行等价核心检查并归档，浏览器门禁限定为 Edge/Chrome（Chromium）真实业务链。CI 的作用是自动触发检查、阻止回归并留存证据，不影响线上服务本身，后续仍建议恢复。最新发布判断见 `Review7AcceptanceReport.md`。

| 等级 | 触发条件 | 检查命令 |
|------|---------|---------|
| L1 | 界面小改/纯展示 | `pnpm run type-check`（前端） |
| L2 | 业务流程/练习提交/组卷 | L1 通过 + `python -m compileall app`（后端） |
| L3 | 跨模块/全局修改 | L2 通过 + 补充验收映射 |

---

## 8. 本地调试

### 8.1 后端
```bash
cd backend
uv sync
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```
- Swagger UI：`http://127.0.0.1:8000/docs`
- 数据库表通过 Alembic 迁移自动创建，管理员自动种子，无需手动 init-db

### 8.2 前端
```bash
cd frontend
pnpm install
pnpm run dev
```
- Vite HMR 开发服务器 `http://127.0.0.1:5173`
- `vite.config.ts` 中 proxy `/api/` → 后端 8000 端口

### 8.3 Docker 调试
```bash
docker compose logs -f
docker compose exec backend sh
docker compose exec frontend sh
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

宿主机后端端口默认映射为 8000；若该端口被其他程序或 Windows 保留，可仅调整宿主机端口，容器内端口和前端反代地址保持不变：

```powershell
$env:BACKEND_PORT = "18000"
docker compose up -d --build
```

### 8.4 联调对照表
| 场景 | 后端命令 | 前端命令 | 访问地址 |
|------|---------|---------|---------|
| 前后端分离调试 | `uv run uvicorn --reload --port 8000` | `pnpm run dev` | `http://127.0.0.1:5173` |
| 后端独立测试 | `uv run uvicorn --port 8000` | — | `http://127.0.0.1:8000/docs` |
| Docker 全栈 | `docker compose up -d --build` | — | `http://localhost:4074` |

### 8.5 后端 Smoke Test
后端或 Docker 服务启动后，可运行标准库 smoke 脚本验证核心 API 链路：

```bash
python scripts/smoke-api.py
# 或指定地址
python scripts/smoke-api.py --base-url http://127.0.0.1:8000/api/v1
```

脚本覆盖登录、密码重置申请通知、管理员建题库、题库顺序/默认题库设置、建题、建卷、普通用户开始考试/提交、会话快照、服务端截止时间契约、健康接口北京时间/UTC 同一瞬时点校验、重复提交、多选顺序无关判分、服务端练习重判与事件幂等、错题、排行榜、未登录 401、跨用户看板 403、重复题型拒绝、历史答题详情、CSV 正确率导出、易错题库复制及题库筛选下活跃用户口径。`scripts/test_historical_snapshots.py` 额外验证仅删除试卷时用户个人看板和学情分析仍保留考试次数/成绩，并继续验证删除用户、试卷、题目和题库后历史成绩、题目分析和排行榜仍可读取。管理员账号为 `admin`，密码通过 `ADMIN_PASSWORD` 环境变量传入；若管理员密码已轮换，可通过 `ADMIN_TOKEN` 传入现有 JWT 仅验证业务链路。脚本会创建带时间戳的测试数据。

### 8.6 题目完整性审计（只读）

在后端环境变量可用且数据库连接正常时运行：

```bash
cd backend
python ../scripts/audit_question_integrity.py
```

脚本以流式方式扫描题目，输出选择题答案/选项完整性阻断问题及含中英文逗号选项的旧客户端兼容 warning JSON 报告；不会写入或自动修复任何数据。异常题目的修复必须由管理员逐条确认。

---

Smoke additionally verifies access-token/refresh-token type separation (401), the `PASSWORD_CHANGE_REQUIRED` gate, and old-token revocation/new-token usability after a password change.

### 8.6.1 依赖安全审计（OPT-04）

前端构建阶段使用官方 npm 审计端点（镜像 registry 不提供 audit API）：

```bash
docker build --target builder -t exampracticesystem-frontend-audit frontend
docker run --rm --entrypoint sh exampracticesystem-frontend-audit -lc \
  "pnpm audit --registry=https://registry.npmjs.org --prod --json"
```

2026-09-13 结果：`high=0`、`critical=0`。生产镜像仅包含 Nginx 静态文件，不携带 `node_modules`。

后端依赖由 `uv.lock` 固定；在可访问 PyPI/OSV 的审计节点运行：

```bash
uv export --directory backend --frozen --no-dev --format requirements-txt > /tmp/exam-practice-requirements.txt
pip-audit -r /tmp/exam-practice-requirements.txt --format json
```

本机通过 OSV `querybatch` 对锁定版本复核无已知漏洞；本机 `pip-audit` 因 PyPI 请求超时未完成，CI 必须重试并归档 JSON 报告，不得使用忽略错误参数掩盖结果。

### 8.7 统计接口缓存与并发验证

统计看板、题目分析、题库摘要、个人看板和排行榜（含兼容接口 `GET /pk/rankings`）采用进程内短 TTL 缓存。排行榜单卡和 `/pk/rankings/summary` 按题库筛选共享同一快照；相同参数请求通过 single-flight 共享一次聚合。不同参数最多同时运行 2 个聚合任务，排队超过 200ms 返回 `429 STATISTICS_BUSY` 和 `Retry-After: 1`，跟随等待超过 5 秒返回 `504 STATISTICS_SINGLE_FLIGHT_TIMEOUT`。

连接池和缓存参数可在 `.env` 中配置：`DB_POOL_PRE_PING`、`DB_POOL_SIZE`、`DB_MAX_OVERFLOW`、`DB_POOL_TIMEOUT`、`STATISTICS_CACHE_*`。执行只读并发检查：

```bash
python scripts/stress-statistics.py --base-url http://127.0.0.1:18000/api/v1 --username admin --password "$ADMIN_PASSWORD" --path "/analysis/dashboard?bank_id=1" --max-p95-seconds 0.5
```

### 8.7.1 OPT-10 时间列审计

在 backend 环境执行只读审计，确认 PostgreSQL 会话时区、Python 应用时钟和数据库时间列类型：

```bash
cd backend
python ../scripts/audit_time_contract.py
```

脚本不会输出历史行的时间值或修改数据（仅输出当前运行时的时钟对照）；若显式 `TZ` 偏离 `Asia/Shanghai`、PostgreSQL 会话时区不是 `Asia/Shanghai`，或发现有数据的 `timestamp without time zone` 列，退出码为 `2` 并要求人工核对。当前 Docker 数据库审计结果为 `status=ok`、`issues=[]`、全部时间列为 `timestamp with time zone`、`database_timezone=Asia/Shanghai`。服务器操作系统已设为北京时间时，不得再对 `now_beijing()` 或带 `+08:00` 的 API 值额外加 8 小时。

### 8.8 OPT-11 Answer facts (staged rollout)

Migration 026 creates the immutable `answer_facts` table and migration 027 adds
the immutable question-text `content_snapshot`. Each submitted
question with a non-empty answer is represented once and guarded by
`(source_type, source_id, question_id_snapshot)`. Run the bounded, restartable
backfill after upgrading the migration:

```bash
python scripts/backfill_answer_facts.py --batch-size 500 --kind all
```

Use the read-only parity check before switching reads. The verifier walks the global scope **and every current or historical bank** by default, so a release check needs no extra arguments; `--bank-id` only narrows a run for targeted diagnosis:

```bash
python scripts/verify_answer_facts.py --max-diffs 20
python scripts/verify_answer_facts.py --bank-id 553   # targeted diagnosis only
```

Exit code `0` means every checked scope matches the legacy JSON aggregation; exit
code `2` reports differences. A successful global invocation does **not** imply
that individual banks match: the 2026-09-15 review reproduced differences in
`total_score`, `avg_score`, and `activity` for bank 553 precisely because the old
gate only ran the global scope. The report names failing scopes individually in
`failed_scopes` while `checked_scopes` stays summarised, and reaching
`--max-diffs` never turns a failure into a success.

`STATISTICS_FACT_WRITES=true` enables exam/practice dual writes in the caller's
transaction. `STATISTICS_FACT_READS=true` may only be enabled after a non-empty
isolated-database check and current-data global plus every-bank parity. As of
2026-09-15 the isolated-database parity run reports `match=true`,
`total_differences=0`, `scopes_checked=4` (`analysis`, `rankings`,
`admin-dashboard`, `user-dashboard`) and `failed_scopes=[]`, so the runtime still
stays writes=true/reads=false only because the S6 data/capacity/sign-off gate
(AC-REV4-26～28) is open — not because of a known parity defect. Both flags default to `false`; rollback by disabling reads
first, then writes. The backfill uses an ID-keyset `ON CONFLICT DO UPDATE` of
derived fact columns for safe, repairable retries; source attempts are never
modified. Attempt bank-snapshot backfill is a separate bounded job and must be
run with `--dry-run` before any write pass.

脚本输出状态分布和 P95；不得出现 5xx。需要在统计压力下观察保存草稿或交卷时，可通过 `--business-path`、`--business-method`、`--business-body` 与 `--business-rounds` 并行探测业务接口；业务 P95 默认超过 500ms 即以非零退出码失败。PowerShell 等 shell 对 JSON 引号转义不一致时，改用 `--business-body-file <utf8-json-file>`（与 `--business-body` 互斥）。统计并发保护返回的 429/Retry-After 属于可预期结果，不计为 5xx。应用日志仅记录接口耗时、缓存命中/拒绝和聚合记录数，不记录答题内容。

### 8.9 2026-09-15 质量工具链确定性与迁移演练记录

- 后端 Ruff 配置位于 `backend/pyproject.toml` 的 `[tool.ruff.lint]`，当前门禁选择稳定 `F` 规则；CI 使用 `ruff check app tests`，并由 pytest 收集现有 unittest。
- 前端 `package.json`、`frontend/Dockerfile` 与 `.github/workflows/quality-gates.yml` 固定 pnpm `10.15.1`；Playwright 配置通过 `webServer` 先执行 `pnpm run build`，再以 `pnpm exec vite preview --host 127.0.0.1 --port 4074` 提供静态 bundle，避免开发服务器首次依赖优化拖慢三浏览器回归；CI 仍负责安装三浏览器及系统依赖。
- CI backend 使用 facts off/on 矩阵；facts-on lane 在 Alembic head 后运行 `backfill_answer_facts.py` 与 `verify_answer_facts.py`。当前 verifier 只检查全局且 CI 数据库缺少业务 fixture，仍需按 Review 4 增加非空白卷/改名/删除实体数据和逐题库循环。repository whitespace 检查比较 PR base/push before 到 HEAD，而不是只检查工作树。
- 024 迁移要求：先执行只读重复预检；发现重复必须停止并输出最多 20 个 `session_id/count`，人工保留成绩后再重试。隔离演练库 `exam_system_r4_migration` 已证明失败前后成绩零损失，禁止在生产迁移脚本中自动删除 Attempt。

### 2026-09-15 质量门禁补充

- facts 排行榜考试卡使用 PostgreSQL 聚合 Attempt 标量列，避免在统计请求中装载历史 JSON；白卷仍计入考试次数、总分和平均分。
- `backend/tests/conftest.py` 固定 pytest 的最小环境默认值，允许单文件测试独立运行；新增回归覆盖同用户多次考试聚合。
- 隔离数据库 `exam_system_r4_ci` 上 facts off/on 基础并发测试通过；业务库仅全局 facts 对账通过，bank 553 定向对账失败。生产开关历史上为 writes=true、reads=false（代码/compose 默认 false，线上以 .env 实测为准）。

### 8.10 2026-09-15 第四轮发布工程约束

- AC 定义和施工约束基线为 `docs/requirements/Review4ConstructionPlan.md`，当前发布验收判定为 `docs/requirements/Review7AcceptanceReport.md`；第五、六轮报告保留历史追踪和施工证据。
- facts 读取开启的必要条件是：非空隔离 fixture、全局及全部题库逐字段对账、当前数据对账、回填 unresolved 处置和灰度回滚演练全部通过。
- 统计查询不得把大表用户组合、Attempt ID或fact source ID全量物化到Python；应使用数据库聚合、窗口函数和有界返回。
- PostgreSQL并发测试必须保持facts写入开启，并覆盖可重试故障、下一轮恢复、手动交卷竞争和练习同题幂等。
- Playwright 发布门禁必须在 Chromium 操作真实业务页面；直接调用浏览器 `Intl` 或只列出浏览器 project 不等于多选交卷、题目标记、revision、大题量和北京时间验收。正式支持 Edge/Chrome；Firefox/WebKit 与完整 CI 后移。
- 破坏性 fixture 不得仅凭 `current_schema()` 名称判断隔离：若支持独立 Schema，必须固定 `search_path` 且逐表核验实际 namespace；否则强制使用具名一次性数据库并要求精确 `--expect-database`。

### 8.11 2026-09-15 第四轮 S3～S5 验收命令

以下为 S3（名称统一/有界 SQL）、S4（PostgreSQL 并发与迁移）、S5（Vitest）的实际验收命令与结果基线。

```bash
# 后端基础门禁（容器内，/app 为后端根目录）
.venv/bin/python -m compileall -q app          # OK
.venv/bin/python -m unittest discover -s tests -q   # 105 tests, OK (skipped=8)
.venv/bin/ruff check app tests                 # All checks passed!

# PostgreSQL 并发/迁移：先建隔离库，再升级到 head 后运行
export R4="${DATABASE_URL%/*}/exam_system_pg"
DATABASE_URL="$R4" INTEGRATION_DATABASE_URL="$R4" .venv/bin/alembic upgrade head
DATABASE_URL="$R4" INTEGRATION_DATABASE_URL="$R4" \
  .venv/bin/python -m unittest discover -s tests -p 'test_postgres_*.py' -v   # 8 tests, OK

# 统计对账链（隔离库；seed → 快照回填 → 事实回填 → 逐题库对账）
export PYTHONPATH=/app
.venv/bin/python scripts/seed_parity_fixture.py --allow-reset --expect-database exam_system_parity
.venv/bin/python scripts/backfill_attempt_bank_snapshots.py
.venv/bin/python scripts/backfill_answer_facts.py --batch-size 500 --kind all
.venv/bin/python scripts/verify_answer_facts.py --max-diffs 20
# => match=true, total_differences=0, scopes_checked=4, failed_scopes=[], 退出码 0

# 前端（必须在 Linux node 环境运行；Windows 工作区的 node_modules 是 Linux pnpm store）
node_modules/.bin/vue-tsc -b --noEmit   # 退出码 0
node_modules/.bin/vitest run            # 3 files, 53 tests passed
node_modules/.bin/vue-tsc -b && node_modules/.bin/vite build   # built, 退出码 0
```

注意两点：把 `scripts/*.py` 复制到容器 `/app/scripts` 后运行维护脚本时必须显式 `PYTHONPATH=/app`，因为这些脚本用 `parents[1]/"backend"` 推断后端根目录，在 `/app/scripts` 布局下不成立；`test_postgres_migration_lanes.py` 会自建 `exam_system_r4_<lane>_<uuid>` 一次性数据库，因此不需要也不得复用它所在 harness 之外的业务库。

### 8.12 2026-09-15 第五轮 AUD5 工程约束

**破坏性 fixture 的三道闸（AUD5-01，AUD6-01 收紧）**

`scripts/seed_parity_fixture.py` 会删除预留 `id >= 9000` 的全部行，因此**默认拒绝运行**。只有三个条件同时满足才会真正写入：

1. 显式传入 `--allow-reset`；
2. **数据库名**含隔离标识（`parity` / `_r4` / `review` / `fixture` / `_ci` / `_test` / `sandbox` 之一）；
3. `--expect-database <name>` 与连接的数据库**完全一致**（argparse 层面即必填）。

**AUD6-01 关键修正**：Schema 名含标识**不再**作为放行条件。PostgreSQL 解析未限定的表名时会沿 `search_path` 查找——一个叫 `parity_fixture` 但没有任何表的 Schema，后面的 `public` 里若有同名业务表，ORM 的 `DELETE FROM <table>` 仍会落到 `public`。因此连接成功后脚本会先用 `set_config('search_path', <schema>)` **钉死 search_path**，再通过 `pg_class`/`pg_namespace` **逐表核验**每个将被删除的表都唯一归属于该 Schema（`RESET_MODELS` 同时被守卫与 `_reset` 使用，避免两处清单漂移）。

校验在任何 DML 之前完成，被拒绝时打印全部原因并以退出码 `3` 结束，目标库零写入。判定逻辑是纯函数 `target_guard_problems(database, schema, *, allow_reset, expect_database)`（`backend/tests/test_seed_fixture_guard.py`，9 项），双 Schema 场景的真实 PostgreSQL 测试在 `backend/tests/test_postgres_fixture_guard.py`（4 项，已并入 `test_postgres_*` 门禁）。新增隔离标识时必须确认它**不匹配**业务库名 `exam_system`，该断言已写成测试。

CI 的 `backend` job 因此把数据库名从 `exam_system` 改为 `exam_system_ci`，使"一次性"成为显式事实而不是约定。

**verifier 报告上界（AUD5-05）**

`scripts/verify_answer_facts.py` 除 `--max-diffs` 外，新增 `SHAPE_MAX_KEYS=20`、`SHAPE_MAX_DEPTH=3`、`FAILED_SCOPE_LIMIT=50`、`BANK_ID_SAMPLE_LIMIT=10`。报告新增 `distinct_failed_scopes`、`failed_scopes_truncated` 与 `report_bounds`。`match` 与 `total_differences` 仍由**全部**比较结果决定，截断只影响归档体积，绝不把失败变成成功。

**024 重复数据的无损裁决（AUD5-03）**

`session_id` 可空，`uq_attempts_session_id` 是 `WHERE session_id IS NOT NULL` 的部分唯一索引。因此正确的人工裁决是**只解除错误关联**：

```sql
UPDATE attempts SET session_id = NULL WHERE id = <冗余 attempt id>;  -- 保留该行与原始分数
```

禁止把两条分数求和成一条再 `DELETE` 冗余行：那样会丢失一次考试实体及其答案、快照、时间与单次成绩语义。迁移报错信息已带上该指引。`backend/tests/test_postgres_migration_lanes.py` 的重复车道按此实现，并在裁决前后**逐列**比较两条历史记录（除 `session_id` 外不得有任何差异），随后验证可升级到 head。

**AC-REV4-17/18 的运行证据（AUD5-04）**

`backend/tests/test_postgres_concurrency.py` 的两个用例：

- `test_two_workers_finalize_twenty_sessions_once` 现在保持 `STATISTICS_FACT_WRITES=True`，20 个会话中 10 对 10 错，断言每个会话恰一条 Attempt、恰一条 AnswerFact（且 `(source_id, question_id_snapshot)` 不重复）、Wrong 只覆盖答错用户且 `wrong_count=1`，并验证重复 sweep 不再写入。
- `test_retryable_failure_recovers_on_the_next_sweep` 在 settlement 接缝注入一次 `sqlalchemy.exc.OperationalError`：该会话必须保持 `active`（不得被隔离为 `expired`）、同批其它会话照常结算，**下一轮** sweep 必须将其结算成功。

**管理员最近提交的展示名（AUD5-06）**

`analysis.py` 的 `recent_submissions` 曾直接返回 `username_snapshot`，改名用户会在活跃榜显示新名、在最近提交显示旧名。现在两条读路径都把最近提交纳入**观察阶段**（白卷没有 AnswerFact，否则其作者不会进入观察集合），再经 `UserNames` 解析；`user_id` 统一由 `_recent_user_id` 按不可变快照优先解析（facts 路径原先偏好 live id，与旧路径不一致）。排序加 `Attempt.id DESC` 作为时间并列的确定性决胜。

**同类未覆盖点**：`backend/app/api/v1/exams.py` 的试卷成绩排名与 CSV 导出**已在本轮（AUD6-05/Q30）改为经 `UserNames` 解析**，共享接缝是 `_attempt_display_names` / `_attempt_display_name`，现存用户只按 Attempt 实际引用的 ID 投影；覆盖测试在 `backend/tests/test_exam_display_names.py`。

**维护脚本已纳入 Ruff（AUD6-07）**：CI 改为 `ruff check app tests ../scripts`（CI 从 `backend/` 起跑，所以用 `../scripts`；容器内 `/app` 下则是 `scripts`）。此前 `scripts/smoke-api.py` 有未使用导入/局部变量，已修复。

**多选草稿归一化（AUD6-04/Q32）**：`ExamDetail.vue` 的 `getArrAnswer()` 改为 `selectionForQuestion(question, answer)`——按当前题目的 options 把草稿值归一化为数组（兼容 `"A,C"`、`"A，C"`、JSON 字符串、重复值与已不存在的选项）。此前服务端或旧本地草稿里的字符串会让导航显示"已答"而复选框全空。`isEveryOptionSelected()` 改为**集合**包含判断而非长度相等，等长但含重复/过期选项时不再错误禁用"全选"；零选项题仍保持禁用（与抽取前一致）。

**本机脚本经验**：PowerShell 脚本里不要用 `Remove-Item` 清理输出文件——该命令在本机会被拦截，且**被拦截后其后的语句会静默不执行**，表现为"脚本 exit 1 且输出文件根本没生成"。改用 `Out-File`（不加 `-Append` 即为覆盖）直接写。

最后更新：2026-09-29
