# 外部评审回应与下一版路线图（2026-12-18）

> 来源：用户转来的《ExamPracticeSystem 项目评估与同类开源方案对比》（2026-12-18，基于公开仓库的静态评估）。
> 本文只做事实核对、差距确认与排期建议，**不改变已有验收/审计结论**，也不代表新增功能已实现。

## 0. 结论

- 评审的核心判断成立：**工程底座**（离线发布、迁移/回滚、测试与 CI、AI 审核）是强项；**产品成熟度**（考试组织、教学管理、移动端、智能学习）是短板。
- 采纳评审的推进顺序：**P0 真实业务 E2E → P1 题库体系 → P2 体验/题型 → P3 AI 学习**。
- 不换技术栈、不从零重做（不基于 XZS / SurveyKing 重写）。
- 评审自述为静态评估（未启动系统、未做压力/安全测试），不应当作安全或性能认证。

## 1. 事实核对（2026-12-18，基于仓库快照 39a7ecf）

| 评审说法 | 仓库核对 | 判定 |
|---|---|---|
| 浏览器 E2E 只有两个场景 | `frontend/e2e/smoke.spec.ts` 仅两条：未登录跳转、时区格式 | 属实 |
| CI 含 Chromium Playwright | `.github/workflows/quality-gates.yml` 的 `frontend` job 跑 `pnpm exec playwright test --project=chromium`；但该 job 只起 `vite preview` 静态前端，不接后端/数据库（DEVELOPMENT.md 亦记「frontend job 也未启动真实后端/数据库业务环境」） | 属实，但只是 smoke |
| 后端部分模块偏大 | `backend/app/api/v1/exams.py` 52,356 B；`questions.py` 36,458 B；`core/security.py` 7,645 B | 属实 |
| 47 个数据库迁移版本 | `backend/alembic/versions/*.py` 共 47 个 | 属实 |
| CI 多道门禁 | 5 个 job：backend、frontend、postgres-integration、ai-postgres、repository | 属实 |
| 12-16 真实环境测试通过 | 维护者记录（docs/DEVELOPMENT.md 顶部「当前状态」），非外部可复验证据 | 已注明为维护者记录 |

## 2. 已确认的差距与下一版优先级

### P0 — 真实业务链浏览器 E2E（最高优先）

- 现状：只有 2 条 smoke（未登录跳转 / 时区格式），没有覆盖考试业务。
- 既有要求（R11S3AcceptancePlan）：Chromium E2E 必须连接**真实隔离 PostgreSQL + FastAPI + 确定性 fixture**，覆盖登录、考试恢复、多选交卷判分、标记/revision、1000+ 题、375px、北京时间。
- 待补场景：

| 场景 | 优先级 |
|---|---|
| 登录 → 选卷 → 答题 → 交卷 → 查成绩 | P0 |
| 多选判分与错题记录 | P0 |
| 考试中刷新 / 断网 / 草稿恢复 | P0 |
| 两个标签页同时修改草稿（revision 冲突） | P0 |
| 管理员导题与自动组卷 | P1 |
| AI 审核候选提交 / 审批 / 驳回 | P1 |
| 移动端答题与大题量导航 | P1 |

- 落地：新增独立 CI job（或扩展 frontend job）起隔离 PG + backend + preview → `PLAYWRIGHT_BASE_URL` 打真实后端；用确定性 fixture 用户/题库/试卷；沿用隔离守卫（只碰测试库、保留 9xxx ID 区）。
- 注意：只在 `vite preview` 上跑 `playwright` 不能证明业务链，必须接真实后端与数据库。

### P1 — 题库数据模型与组卷能力

- 知识点层级（课程 → 章节 → 知识点 → 试题）。
- 试题版本（题干/答案/解析修改后保留可追溯版本）。
- 难度数据化与质量分析（区分度、长期无人答对、歧义题）。
- 组卷约束（知识点覆盖、难度分布、历史重复率）。
- 参考：[学之思 XZS](https://www.mindskip.net/xzs.html)（考试管理、多端）、[sg-exam](https://github.com/wells2333/sg-exam)（课程-知识点体系）。

### P2 — 产品体验与考试组织（重点参考 SurveyKing）

- 更丰富的题型 / 题组（多级题组、材料题）。
- 试卷编辑器（题组、分值、拖拽排序）。
- 移动端作答、Word/Excel 批量导题、自动 + 人工评分、成绩单 PDF。
- 在线监考 / 防作弊（按需评估内网合规）。
- 参考：[SurveyKing](https://github.com/javahuang/surveyking) / [surveyking.cn](http://www.surveyking.cn)。

### P3 — AI 学习能力

- AI 出题（PDF/DOCX 知识点 → 待审核题目）。
- AI 错题辅导（解释每个选项，引用原文）。
- 个性化练习（FSRS 间隔重复 / IRT 能力估计）。
- 参考：[ExamCopilot](https://github.com/nobleqbit/examcopilot)。

## 3. 备选跟进

- **正式架构审计**（评审建议的下一轮）：模块耦合、数据库性能、并发一致性、鉴权与权限、前端状态管理、可简化的复杂设计。建议独立成文、先读后改。
- 本文件是建议，无代码改动；实施前把每项转成 `FutureImprovements.md` 问题单并补验收标准。

## 4. 后续（2026-12-18 补记）

- §2 的 P0 与 P1 已转成施工设计稿 [`E2EBusinessChainPlan.md`](./E2EBusinessChainPlan.md)（真实业务链 E2E 车道：隔离 pgvector + 真实 FastAPI + `vite preview` + Playwright Chromium），并建单 Q163～Q167。
- 设计阶段已核实两条会改变实施口径的事实：① 抽题按题型随机，夹具须让题库每题型题数等于组卷题数、断言按题干定位；② 组卷总分必须恰为 100 且单题分 ≥1，**考试卷最多 100 题**，因此「1000+ 题导航」只能落在自由练习会话上。
- 仍为**未施工**状态；P2（题型/题组/试卷编辑器/监考）与 P3（AI 出题/错题辅导/个性化练习）未纳入本轮。

## 5. 审计补记（2026-12-18）

- 已完成一次只读架构与工程债审计，见 [`ArchitectureReview20261218.md`](./ArchitectureReview20261218.md)，配套建单 Q168～Q176。
- 与本文件 §2 的路线图关系：P0/P1（业务链 E2E）仍然是「功能与质量」维度的最高优先；本次审计补的是「工程债与维护成本」维度，两者不冲突。**AI 栈的生命周期不是待决项**——线上 AI 审核与资料库已在使用（初稿「生产零启用」的判断有误，已更正），Q176 收敛为「AI 测试体量与 CI 成本」。
- 与 §3「正式架构审计」建议的关系：本次即为该建议的落实（模块耦合、并发一致性、前端状态管理、可简化的复杂设计），结论与建议见审计报告 §3、§4、§9。
