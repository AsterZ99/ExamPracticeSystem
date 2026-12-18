# 真实业务链浏览器 E2E 施工计划（P0 + P1，2026-12-18）

> **状态：设计稿，未施工。** 本文只定方案、数据、场景、断言与验收映射，不改任何业务代码。
> 来源：[`ExternalReview20261218.md`](./ExternalReview20261218.md) §2 的 P0/P1 路线图、
> [`R11S3AcceptancePlan.md`](./R11S3AcceptancePlan.md) 的 `AC-R11-09-d`、
> [`FutureImprovements.md`](./FutureImprovements.md) 仍打开的 Q27。
> 实施时按 §9 分阶段落地，并把每项转成需求池问题单（Q163～Q167，见 §10）。

---

## 0. 结论与范围

**结论**：新增一条**真实业务链 E2E 车道**——隔离 PostgreSQL（pgvector）+ 真实 FastAPI + `vite preview` + Playwright Chromium，
用确定性夹具覆盖「登录 → 选卷 → 答题 → 交卷 → 成绩」全链路，并补齐 Chromium 门禁要求的 1000+ 题、375px、北京时间，
再覆盖 P1 的管理员导题/自动组卷与 AI 审核候选审批。

**范围内**

| 编号 | 场景 | 来源 |
|---|---|---|
| P0-1 | 登录 → 选卷 → 答题 → 交卷 → 查成绩 | 路线图 P0 |
| P0-2 | 多选判分（全对得分 / 少选 0 分）与错题本写入 | 路线图 P0 |
| P0-3 | 考试中刷新恢复、断网后草稿重连同步 | 路线图 P0 |
| P0-4 | 双标签页同时改草稿（revision 冲突）两条分支 | 路线图 P0 |
| G-1 | 1000+ 题导航（练习会话跳到第 1000 题） | AC-R11-09-d / Q27 |
| G-2 | 375px 移动端作答，无横向溢出 | AC-R11-09-d / Q27 |
| G-3 | 非北京时间宿主下页面显示北京时间 | AC-R11-09-d / Q27 |
| P1-1 | 管理员导题（CSV）与自动组卷（预览 → 创建） | 路线图 P1 |
| P1-2 | AI 审核候选：提交（造数）/ 接受 / 编辑后接受 / 驳回 / 删除 | 路线图 P1 |

**范围外（明确不做）**

- Firefox / WebKit（`R11S3AcceptancePlan.md:146` 已定不纳入本门禁）。
- Edge / Chrome **安装版** smoke（`AC-R11-09-e`）：仍需在 Windows 侧人工执行并归档截图，本计划不覆盖。
- 压力、容量、安全测试；AI 资料库上传/抽取/向量检索链路（另有 `scripts/ai_fullchain_drill.py`）。
- 任何业务代码行为变更；本计划只允许**新增测试代码、脚本、CI job 与选择器属性**。

---

## 1. 现状与硬约束（事实核对）

| 事实 | 证据 | 对设计的影响 |
|---|---|---|
| `frontend/e2e/` 只有 2 条 smoke（未登录跳转、时区 `Intl`） | `frontend/e2e/smoke.spec.ts` | 业务链零覆盖 |
| CI `frontend` job 只起 `vite preview`，无后端/数据库 | `.github/workflows/quality-gates.yml`（frontend job） | 现有 chromium 通过**不能**当业务链证据 |
| Vite 8.0.13 的 preview 继承 `server.proxy` | `node_modules/vite/dist/node/chunks/node.js:33730`（`proxy: preview?.proxy ?? server.proxy`）、`:33793` 挂载 `proxyMiddleware` | `vite preview` + 后端 `127.0.0.1:8000` 即可**同源**访问 `/api/v1`，不必构建 nginx 镜像，也不必设 `VITE_API_BASE` |
| 后端启动自动迁移到 head `047` 并建 `admin`（`must_change_password=true`） | `backend/app/main.py:59-63,94-107` | E2E 只需给 `DATABASE_URL` 起 uvicorn；管理员首次必须改密 |
| 迁移 `032` 执行 `CREATE EXTENSION vector` | `backend/alembic/versions/032_*.py` | 隔离库必须用 pgvector 镜像，普通 postgres 起不来 |
| 抽题按题型 `func.random()` 随机 | `backend/app/services/exam_content.py:73-91` | 题集与题序都不确定 → 夹具必须「题库每题型题数 = 组卷题数」，断言按**题干内容**定位 |
| 组卷总分必须恰为 100，`score_per_question ≥ 1` | `exam_composition.py:297-302`、`schemas/exam.py:12` | **考试卷最多 100 题**，1000+ 题只能走自由练习（`limit ≤ 10000`） |
| 自动组卷在最优前 20 个分布里随机取；≥3 题型时单题型占比 >60% 拒绝 | `exam_composition.py:232-244` | 断言只能校验「总分 100 + 与预览分布一致」，不能写死题数 |
| 判分全对才得分，无部分分；错题在判分同一事务写入 | `services/answers.py:157-172,201-202`、`services/exam_sessions.py:147-158` | 多选场景断言可写死 |
| 草稿保存必须带 `expected_revision`，冲突返回 409 `DRAFT_CONFLICT` | `api/v1/exams.py:400-437`、`schemas/exam.py:109-115` | 双标签页场景可确定性构造 |
| 现有 9xxx 夹具不可登录、无多选题、固定卷缺分值配置 | `scripts/seed_parity_fixture.py:250-328` | **不能复用**，需新写 E2E seeder |
| 全站几乎无 `data-testid`，无静态 `id` | `frontend/src`（仅 Home/ExamList/Feedback/EmptyState 有少量） | 选择器靠 role+文案+class；建议补少量 testid（§6） |
| 破坏性夹具三道闸：库名含 marker + `--allow-reset` + `--expect-database` 精确匹配 | `docs/DEVELOPMENT.md` 隔离守卫段、`scripts/seed_parity_fixture.py:97-249` | 新 seeder 必须照抄同一守卫；E2E 库名取 `exam_system_e2e_test` |
| 失败必须归档 report / trace / 截图 | Q27 诊断、`Review6AcceptanceReport.md` AUD6-03 | CI job 必须 `upload-artifact`（`always()`） |

---

## 2. 总体方案

### 2.1 运行形态

```text
Playwright (chromium)
      │  http://127.0.0.1:${E2E_PORT}
      ▼
vite preview（生产构建产物；preview 继承 server.proxy）
      │  /api → http://127.0.0.1:8000（同源，无 CORS）
      ▼
uvicorn app.main:app（真实 FastAPI，启动自动迁移到 047）
      │
      ▼
隔离 PostgreSQL（pgvector/pgvector:pg16，库名 exam_system_e2e_test，只绑回环）
```

选择该形态的理由：与现有 `frontend` job 结构一致、不构建镜像、CI 增量最小；同源访问避免 `allow_origins=["*"] + credentials` 的跨域不确定性；
`PLAYWRIGHT_BASE_URL` 模式（打 nginx 4074）留作后续「生产形态复验」，不在本轮。

### 2.2 关键决策

| 决策 | 理由 | 备选（未采纳原因） |
|---|---|---|
| 用 `vite preview` + 真实后端，不用 nginx 镜像 | Vite 8 preview 继承 `server.proxy`（已核源码）；省掉两次镜像构建 | docker compose 全栈：最贴近生产，但 CI 每次多构建两个镜像 |
| 新 seeder 走**后端服务层/ORM**（`uv run python scripts/e2e_seed.py`） | 1000 题批量造数快；AI 候选只有服务层能造（无 REST 写入口） | 纯 HTTP 造数：1000 题逐条 POST 太慢；AI 候选无 HTTP 写入口 |
| 每场景**独立账号 + 独立试卷** | 会话/草稿/错题本按用户隔离，避免 spec 互相污染 | 共用账号：并行时 `/start` 会复用同一会话，必冲突 |
| 业务链 spec 放 `frontend/e2e/business/`，新增 `business-chain` project | 现有 `frontend` job（无后端）不能跑到新 spec | 混在同一 project：frontend job 会红 |
| CI 里业务链 `--workers=1` 串行 | 时序敏感（500ms 防抖、虚拟化窗口、弹层 teleport） | 并行： flaky 风险高，且掩盖真实缺陷 |
| 失败证据用 `upload-artifact`（report + test-results） | Q27 明确要求 | 只看日志：无法复盘 |
| 显式补 `preview.proxy`（不再依赖 Vite 隐式继承） | 消除 Vite 升级时的隐式行为依赖 | 保持现状：省一行，但升级可能静默失效 |

---

## 3. 改动清单

**新增**

| 文件 | 作用 |
|---|---|
| `docs/requirements/E2EBusinessChainPlan.md` | 本文 |
| `scripts/e2e_seed.py` | 确定性夹具：隔离守卫 → 账号/题库/题目/试卷/大题量题库/AI 候选 → 输出 manifest |
| `scripts/e2e_env.sh` | 本地一键：`up`（起库+后端+造数）/ `test`（跑 spec）/ `down`（清理） |
| `frontend/e2e/business/manifest.ts` | 读取 `frontend/e2e/.fixture/manifest.json` + 账号环境变量 |
| `frontend/e2e/business/auth.ts` | UI 登录 helper（含首次强制改密弹窗处理） |
| `frontend/e2e/business/api.ts` | 带 token 的 `page.request` 封装（读 `localStorage.token`） |
| `frontend/e2e/business/p0-chain.spec.ts` | P0-1 登录→交卷→成绩 |
| `frontend/e2e/business/p0-grading.spec.ts` | P0-2 多选判分与错题本 |
| `frontend/e2e/business/p0-draft.spec.ts` | P0-3 刷新/断网恢复 + P0-4 双标签页冲突 |
| `frontend/e2e/business/gate-coverage.spec.ts` | G-1 1000+ 题 / G-2 375px / G-3 北京时间 |
| `frontend/e2e/business/p1-import-compose.spec.ts` | P1-1 导题与自动组卷 |
| `frontend/e2e/business/p1-ai-review.spec.ts` | P1-2 AI 审核候选审批 |
| `frontend/e2e/.fixture/manifest.json` | 运行时生成（gitignore），只含 ID/题干/答案/分值，**不含密码** |

**修改**

| 文件 | 改动 |
|---|---|
| `frontend/vite.config.ts` | 代理目标改为 `process.env.VITE_API_TARGET ?? 'http://127.0.0.1:8000'`，并**显式**增加 `preview.proxy`（与 `server.proxy` 同源） |
| `frontend/playwright.config.ts` | `chromium` project 加 `testIgnore: '**/business/**'`；新增 `business-chain` project（`testMatch: '**/business/**/*.spec.ts'`，`fullyParallel: false`） |
| `.github/workflows/quality-gates.yml` | 新增 `e2e` job（§7） |
| `.gitignore` | 忽略 `frontend/e2e/.fixture/`、`frontend/test-results/`、`frontend/playwright-report/` |
| `frontend/src/**`（可选，Phase 0） | 补少量 `data-testid`（§6.2），不改行为 |
| `docs/DEVELOPMENT.md` / `docs/requirements/ExamPracticeSystem.md` / `FutureImprovements.md` / `ExternalReview20261218.md` | 变更记录 + 需求池建单 + 路线图补记（§12） |

**不改**：后端业务代码、数据库迁移、compose 文件、`scripts/seed_parity_fixture.py`（9xxx 夹具保持原样，E2E 数据**不落 9xxx 区**）。

---

## 4. 确定性夹具设计（`scripts/e2e_seed.py`）

### 4.1 隔离守卫（照抄 `seed_parity_fixture.py` 三道闸）

1. 必须显式 `--allow-reset`；
2. `--expect-database <name>` 必填且与 `DATABASE_URL` 库名**完全一致**；
3. 库名必须含 marker（`parity` / `_r4` / `review` / `fixture` / `_ci` / `_test` / `sandbox`）——E2E 固定用 `exam_system_e2e_test`；
4. DML 前 `set_config('search_path')` + `pg_class/pg_namespace` 逐表核验；任一不满足 → 退出码 3 且**零写入**；
5. 只删自己造的数据（用户名前缀 `e2e_`、题库/试卷名前缀 `E2E-`），**绝不触碰 `id >= 9000` 保留区**。

### 4.2 数据矩阵

| 实体 | 标识 | 内容 | 用途 |
|---|---|---|---|
| 管理员 | `admin` | 首次登录强制改密：`ADMIN_PASSWORD` → `E2E_ADMIN_PASSWORD`（seeder 走 `PUT /users/me/password`） | P1 全部、造数 |
| 用户 | `e2e_must_change` | 建后由管理员 reset-password 置 `must_change_password=true` | 强制改密弹窗 UI 回归 |
| 用户 | `e2e_chain` / `e2e_grading` / `e2e_draft` / `e2e_conflict` / `e2e_mobile` / `e2e_large` | `POST /users/create`，`must_change_password=false` | 各 spec 独立账号 |
| 题库 | `E2E-核心题库` | single×2、multiple×2、judge×1（**题数 = 组卷题数**） | P0 全部 |
| 试卷 | `E2E-核心试卷`（official, 30 分钟, `shuffle_options=false`） | single 2×20 + multiple 2×20 + judge 1×20 = **100 分** | P0 全部 |
| 题库 | `E2E-导入题库` | 空 | P1-1 导题 + 自动组卷 |
| 题库 | `E2E-大题量题库` | 1000 道 single（4 选项），seeder 生成 CSV 后走 `POST /questions/import` 批量导入 | G-1 |
| AI | 1 条 pending 候选 | 见 §4.4 | P1-2 |

题目题干统一唯一前缀（`E2E-S1 …` / `E2E-M1 …` / `E2E-J1 …`），manifest 记录 `content → {id, type, answer, score, options}`。
**多选题答案写成 JSON 数组字符串**（`answers.py:132-147`），如 `["A","C"]`。

### 4.3 manifest 结构（`frontend/e2e/.fixture/manifest.json`）

```json
{
  "database": "exam_system_e2e_test",
  "users": { "chain": 101, "grading": 102, "draft": 103, "conflict": 104, "mobile": 105, "large": 106, "mustChange": 107 },
  "banks": { "core": 201, "import": 202, "large": 203 },
  "exams": { "core": 301 },
  "questions": [
    { "id": 401, "type": "single",   "content": "E2E-S1 …", "answer": "B",        "score": 20 },
    { "id": 403, "type": "multiple", "content": "E2E-M1 …", "answer": ["A","C"],  "score": 20 },
    { "id": 404, "type": "multiple", "content": "E2E-M2 …", "answer": ["A","B","D"], "score": 20 }
  ],
  "largeBank": { "bankId": 203, "questionCount": 1000 },
  "aiReview": { "runId": 501, "proposalIds": [601, 602, 603, 604], "questionId": 401 }
}
```

账号密码**不进 manifest**，由环境变量注入：`E2E_ADMIN_PASSWORD`、`E2E_USER_PASSWORD`（所有 `e2e_*` 共用一个测试密码）。

### 4.4 AI 候选的造法（P1-2 的关键前置）

仓库里**没有 REST 写候选接口**，唯一写入链是 MCP 工具 → `ai_audit.submit_proposals`（`services/ai_audit.py:1849`）。
按代价排序：

| 方案 | 做法 | 需要 | 取舍 |
|---|---|---|---|
| **① 服务层造数（本轮采用）** | seeder 内：`ai_mcp_tokens.create_token(scope='proposals:write', owner_admin_id=admin.id)` → `ai_audit.start_run(db, token_id, bank_id)` → `ai_audit.submit_proposals(db, run_id, token_id, idempotency_key, items=[…])` | 只要 DB + 迁移；**不需要**任何 AI 开关、worker、embedding | 最小且不绕过业务校验；`/api/v1/ai-review` 不挂 AI 开关，管理员 UI 可直接审批 |
| ② MCP 真实链路（后续增量） | 后端起 `MCP_ENABLED=true`；`POST /api/v1/mcp-tokens` 发令牌；`POST /mcp` 走 initialize → `start_bank_audit` → `get_audit_page` → `submit_audit_proposals` | 需 `MCP_ENABLED=true`（不需要 `AI_SOURCE_ENABLED` / `AI_EMBEDDING_ENABLED`） | 最贴近生产，但要处理协议与游标；建议作为 Phase 3 的可选增量 |
| ③ 直接 ORM 插行 | 手插 run/batch/item | 无 | **绕过提交校验**，不采用 |

**硬限制（必须写进 spec 的断言预期）**：

- 无原文资料（`source_status='none'`）时，候选**只能改 `tags`**（或 `suspected_issue` 无 after）；改题干/答案/解析会被 `CITATION_REQUIRED_FOR_EVIDENCE` 拒（Q121 规则）。因此本轮候选统一用 **tags-only 的 `format_fix`**。
- `base_question_hash` 必须等于当前题；种子后若改题，accept 会 409 `QUESTION_CHANGED`。
- run 必须保持 `status='running'`，否则 `RUN_CLOSED`。
- 带 `risk_flags` 的候选**不能批量接受**（`BATCH_RISK_FLAG_BLOCKED`），只能逐条决策。
- `DELETE` 仅允许 pending。
- ⚠️ `scripts/mcp_agent_recovery_drill.py`、`scripts/ai_capacity_baseline.py` 里「无引用改正文」的旧口径在现行规则下会被拒，**不可照抄**。

---

## 5. 场景与断言

> 通用约定：登录走 UI；断言优先 `getByRole` + 可见文案；Element Plus 弹层 teleport 到 body，用 `.el-message-box` / `.el-dialog` 定位；
> 草稿同步状态标签 `.draft-sync-tag` **仅在非 synced 时渲染**，因此「已同步」= 该元素不存在。

### 5.1 P0-1 登录 → 选卷 → 答题 → 交卷 → 成绩（`p0-chain.spec.ts`，账号 `e2e_chain`）

| 步骤 | 操作 | 断言 |
|---|---|---|
| 1 | 访问 `/` → 未登录跳 `/login` | URL `/login` |
| 2 | 填用户名/密码，点「登录」 | 进入 `/`（Home），顶栏显示用户名 |
| 3 | 进入 `/exams`，在「官方」表定位 `E2E-核心试卷` 行，点「开始练习」 | URL `/exams/{id}`，`.exam-title` 显示试卷名 |
| 4 | 逐题作答（按 `.q-content` 文本匹配 manifest，**不依赖题号顺序**） | 「已答 N / M 题」计数递增 |
| 5 | 点「提交答案」→ 确认框「确定提交答案吗？未答 0 题，待查 0 题。」→「确定」 | `.exam-score` 显示 `得分: X / Y`；每题出现 `.correct-option` / `.wrong-option` |
| 6 | 进入 `/dashboard` → 成绩历史行 → 点击进入 `/attempts/{id}` | 详情页得分与交卷页一致；逐题「正确/错误」与解析可见 |

### 5.2 P0-2 多选判分与错题本（`p0-grading.spec.ts`，账号 `e2e_grading`）

- `E2E-M1`（答案 `A,C`）**全选** → 判对，得 20 分；选项顺序大小写/顺序无关（`normalize_answer` 归一化为集合）。
- `E2E-M2`（答案 `A,B,D`）**只选 A,B** → 判错，**0 分**（无部分分），并在结果页显示正确答案。
- 交卷后进入 `/wrongs`：该题出现，`错误次数 = 1`、`连续答对 0 / 3`、状态「未掌握」；答对的题**不**进错题本。
- 点「重练错题 (1)」→ 页内重练 → 提交后 `streak` 变为 `1 / 3`。

### 5.3 P0-3 刷新恢复 + 断网重连（`p0-draft.spec.ts`，账号 `e2e_draft`）

| 步骤 | 操作 | 断言 |
|---|---|---|
| 1 | 开考，作答 2 题 + 标记 1 题「标记待查」 | `.draft-sync-tag` 出现后消失（已同步） |
| 2 | `page.reload()` | 会话复用（`/start` 返回 `reused=true`）；2 题答案与标记**仍在** |
| 3 | `context.setOffline(true)` → 再改 1 题 | `.draft-sync-tag` 显示「同步失败」；本地草稿仍在 sessionStorage |
| 4 | `context.setOffline(false)`（触发 `window online`） | 标签回到已同步；`page.reload()` 后新答案仍在 |

### 5.4 P0-4 双标签页 revision 冲突（`p0-draft.spec.ts`，账号 `e2e_conflict`）

1. 同一 context 开两个 page，**都在任何编辑前**进入同一试卷（两页 revision 相同）；
2. 页 A 改第 1 题 → 等其同步完成（revision+1）；
3. 页 B 改第 2 题 → 其 `expected_revision` 已过期 → 后端 409 `DRAFT_CONFLICT`；
4. 断言 `.draft-conflict-alert` 出现，标题「草稿冲突：请选择保留哪个版本」；
5. **分支一**：点「使用服务器草稿」→ B 的本地修改被丢弃，刷新后只剩 A 的答案；
6. **分支二**（重开一页重做）：点「保留本地并重试」→ 以服务器 revision 重提 → 同步成功，刷新后 A、B 的答案**都在**；
7. 冲突未决时「提交答案」被 `draftSubmitGate` 拦截（`ExamDetail.vue:727-734`）——断言此时不产生成绩。

### 5.5 门禁补齐（`gate-coverage.spec.ts`）

- **G-1（1000+ 题）**：账号 `e2e_large`；用 `page.request` 调 `POST /api/v1/practice-sessions {bank_id, limit:1000, mode:'practice', order:'sequential'}`（**不用 UI 滑块**，`PracticeConfig.vue` 只有 `el-slider`，拖到精确 1000 不可靠）→ `goto('/practice/session?session_id=…')` →
  断言 `.navigator-summary` 含「共 1000 题」；在「跳转题号」输入 `1000` 回车 → `.q-position` 为「第 1000/1000 题」且题目内容已加载；
  断言 DOM 中 `button.navigator-cell` 数量 **< 120**（虚拟化生效，实测约 85～119）。
- **G-2（375px）**：`setViewportSize({width:375,height:812})`，在考试页与练习页各跑一遍最小作答；
  断言 `document.documentElement.scrollWidth <= window.innerWidth`（无横向溢出）；「提交答案」可点；题号导航可用。
- **G-3（北京时间）**：Playwright `timezoneId` 保持 `America/New_York`；交卷后到 `/dashboard`，
  读取成绩历史行时间文本，与 `GET /attempts/{id}` 的 `timestamp` 用 `Intl(Asia/Shanghai)` 计算的期望值比对（格式 `YYYY-MM-DD HH:mm:ss`），
  并断言该文本**不等于**按 `America/New_York` 渲染的结果（证明不是宿主时区）。

### 5.6 P1-1 管理员导题与自动组卷（`p1-import-compose.spec.ts`，账号 `admin`）

- **导题**：`/admin/banks/{importBankId}/questions` → `input.el-upload__input` `setInputFiles('scripts/sample-questions.csv')`（15 行，表头可直接自动映射）
  → 列映射弹窗「列映射 - 将文件列对应到系统字段」→ 点「预校验」→ 断言「校验结果：15 条有效，0 条有错误」→ 点「确认导入」
  → 断言提示「成功导入 15 条题目」且题目列表/题库题数增加。
- **自动组卷**：`/exams` → 「创建官方试卷」→ 选 `E2E-导入题库`、填名称、切「自动组卷」、勾题型并设每题分值 →
  点「预览组卷」→ 断言预览表出现且「共 N 题，100 分」→ 点「创建」→ 断言试卷出现在官方列表；
  打开「组卷详情」断言各题型题数与预览表一致、总分 100（**不断言具体题数**，自动组卷在最优前 20 个分布中随机）。
- 反向用例（可选）：不预览直接创建 → 提示「请先预览组卷分布」，不产生试卷。

### 5.7 P1-2 AI 审核候选（`p1-ai-review.spec.ts`，账号 `admin`）

- seeder 造 4 条 pending（tags-only `format_fix`，同一 run）。
- `/admin/ai-review` → 选中 run → 断言 4 条 pending 列表。
- **接受**（第 1 条）→ 断言题目 `tags` 已更新（用 `GET /api/v1/questions/{id}` 或题库管理页核对），候选状态变为已接受。
- **编辑后接受**（第 2 条）→ 弹窗标题「编辑候选 #N 后接受」→ 改 tags → 「保存编辑并接受」→ 断言落库值为编辑后的值。
- **驳回**（第 3 条）→ 断言题目**未**变化，候选状态为已驳回。
- **删除**（第 4 条，仅 pending）→ 断言列表不再包含该条，题目未变化。
- 覆盖「审核完成后自动打开下一条 pending」的行为（Q161 已实现）。

---

## 6. 选择器与稳定性约定

### 6.1 现状可用选择器

| 元素 | 选择器 |
|---|---|
| 登录按钮 | `getByRole('button', { name: '登录' })` |
| 首次改密弹窗 | 标题「首次登录请修改密码」，按钮「确认修改」 |
| 试卷行 | `.el-table__row` + `hasText: 'E2E-核心试卷'` → `getByRole('button', { name: '开始练习' })` |
| 答题页 | `.exam-title` / `.exam-timer` / `.exam-progress-full` / `.q-content` / `.option-item` / `.draft-sync-tag` / `.draft-conflict-alert` / `.exam-score` |
| 交卷 | `getByRole('button', { name: '提交答案' })` → `.el-message-box` → 「确定」 |
| 冲突分支 | 「使用服务器草稿」/「保留本地并重试」 |
| 题号导航 | `button.navigator-cell[aria-label^="第 N 题"]`、`.navigator-viewport`、「跳转题号」number input |
| 错题本 | `/wrongs` 行内「查看错题」/「移除」，顶部「重练错题 (N)」 |
| AI 审核 | 行内「接受」/「编辑后接受」/「驳回」/「删除」；弹窗「接受候选内容」/「保存编辑并接受」/「驳回」/「删除候选」 |

### 6.2 建议补的 `data-testid`（Phase 0，纯属性、无行为变化）

`login-username`、`login-password`、`login-submit`、`exam-submit`、`exam-conflict-alert`、`exam-conflict-use-server`、
`exam-conflict-keep-local`、`exam-mark-toggle`、`exam-score`、`draft-sync-tag`、`exam-start-{id}`、`wrongs-retry`、
`score-history-row`、`q-position`、`question-content`、`import-file-input`、`import-prevalidate`、`import-confirm`、
`proposal-row-{id}`。

若团队不愿动 `src/`，则全部退回 §6.1 的 role/文案/class 选择器——代价是文案改动会打断 spec（需在 PR 模板里提示）。

---

## 7. CI 接线（新增 `e2e` job）

```yaml
  e2e:
    runs-on: ubuntu-latest
    timeout-minutes: 40
    env:
      E2E_PORT: "5318"
      E2E_API_TARGET: "http://127.0.0.1:8000"
      E2E_DB_NAME: exam_system_e2e_test
      SECRET_KEY: <从 CI secrets 注入，≥32 位>
      ADMIN_PASSWORD: <从 CI secrets 注入，≥6 位>
      E2E_ADMIN_PASSWORD: <从 CI secrets 注入；admin 首次强制改密后的新密码>
      E2E_USER_PASSWORD: <从 CI secrets 注入；所有 e2e_* 账号共用>
      STATISTICS_FACT_WRITES: "false"
      STATISTICS_FACT_READS: "false"
      AI_SOURCE_ENABLED: "false"
      AI_EMBEDDING_ENABLED: "false"
      MCP_ENABLED: "false"          # 方案①；Phase 3 可选增量置 true
    steps:
      - uses: actions/checkout@v7.0.1
        with: { fetch-depth: 0 }
      # 1) 隔离 PG（pgvector 镜像，库名带 _test marker，只绑回环，容器名按 job 唯一）
      - name: Start PostgreSQL            # 复用 backend job 的写法：同时把 DATABASE_URL 写入 $GITHUB_ENV
      - uses: astral-sh/setup-uv@v10.4.2  # 固定版本 0.12.16
      - run: uv sync --directory backend --frozen
      - uses: pnpm/action-setup@v6.1.1
      - uses: actions/setup-node@v7.2.0   # node 22 + pnpm cache
      - run: pnpm install --frozen-lockfile   # working-directory: frontend
      - name: Install Playwright browsers     # 复用 frontend job 的 sudo 兜底逻辑
      - name: Start backend
        run: |
          uv run --frozen --directory backend uvicorn app.main:app --host 127.0.0.1 --port 8000 \
            > backend.log 2>&1 &
          for _ in $(seq 1 60); do curl -fsS http://127.0.0.1:8000/health && exit 0; sleep 2; done
          cat backend.log; exit 1
      - name: Seed deterministic fixture
        run: uv run --frozen --directory backend python ../scripts/e2e_seed.py \
              --allow-reset --expect-database "$E2E_DB_NAME" \
              --manifest ../frontend/e2e/.fixture/manifest.json
      - name: Business chain E2E
        working-directory: frontend
        run: pnpm exec playwright test --project=business-chain --workers=1
      - name: Upload evidence            # if: always()
        uses: actions/upload-artifact@v4
        with:
          name: e2e-evidence
          path: |
            frontend/playwright-report/
            frontend/test-results/
            backend.log
          if-no-files-found: warn
      - name: Stop PostgreSQL / backend  # if: always()
```

要点：

- 后端启动会自动迁移到 `047`（空库直接 upgrade），无需单独跑 alembic；但 seeder 依赖迁移已完成，故**先等 `/health` 再造数**。
- `--project=business-chain` 只跑业务链 spec；`frontend` job 继续只跑 `chromium`（smoke），两者互不影响。
- 端口 `8000` / `5318` 在自托管 runner 上可能冲突 → `E2E_API_TARGET`、`E2E_PORT` 可配，且 `vite preview --strictPort` 保证冲突立即失败而不是静默漂移。
- 预估耗时：uv sync + pnpm install + build + 1000 题导入 + 6 个 spec ≈ **8～15 分钟**。

---

## 8. 门禁与验收映射（L3）

本任务跨模块（前端 spec + 脚本 + CI + 文档），按 `AGENTS.md` 走 **L3**：L1 `pnpm run type-check` → L2 `python -m compileall app` → L3 补验收映射。
新增脚本还必须过 `ruff check app tests ../scripts`（CI backend job 会扫 `../scripts`）。

| AC | 内容 | 验证方式 | 证据 |
|---|---|---|---|
| AC-E2E-01 | 登录→选卷→答题→交卷→成绩全链路 | `p0-chain.spec.ts` | Playwright 报告 |
| AC-E2E-02 | 多选全对得分 / 少选 0 分；错题本写入与重练 | `p0-grading.spec.ts` | 同上 |
| AC-E2E-03 | 刷新恢复会话与草稿；断网失败 → 重连同步 | `p0-draft.spec.ts` | 同上 + trace |
| AC-E2E-04 | 双标签页 409 冲突两条分支；冲突未决不可交卷 | `p0-draft.spec.ts` | 同上 |
| AC-E2E-05 | 1000+ 题导航可跳到第 1000 题且虚拟化生效 | `gate-coverage.spec.ts` | 同上 |
| AC-E2E-06 | 375px 无横向溢出且可完成作答 | `gate-coverage.spec.ts` | 同上 + 截图 |
| AC-E2E-07 | 页面时间按北京时间渲染（与 API 时间戳一致） | `gate-coverage.spec.ts` | 同上 |
| AC-E2E-08 | 管理员导题（预校验 → 确认导入 → 题数增加） | `p1-import-compose.spec.ts` | 同上 |
| AC-E2E-09 | 自动组卷预览 → 创建，总分 100 且与预览一致 | `p1-import-compose.spec.ts` | 同上 |
| AC-E2E-10 | AI 候选 接受/编辑后接受/驳回/删除 四种行为 | `p1-ai-review.spec.ts` | 同上 |
| AC-E2E-11 | 无论成败归档 report / trace / 失败截图 | CI `upload-artifact`（`always()`） | artifact |

**与既有验收的关系**

- `AC-R11-09-d`（Chromium 核心链全绿）：AC-E2E-01～07 全部落地后可判定；**判据不放宽**。
- `AC-R11-09-e`（Edge/Chrome 安装版 smoke）：本计划**不覆盖**，仍需 Windows 侧人工执行并归档。
- Q27：AC-E2E-01～07 + AC-E2E-11 齐备后可从「打开」转为「Chromium 部分关闭」，Firefox/WebKit 与安装版 smoke 仍保留为后续项。

---

## 9. 分阶段实施顺序

| 阶段 | 内容 | 交付判据 | 可回滚 |
|---|---|---|---|
| **Phase 0** | `e2e_env.sh` + `e2e_seed.py` + manifest + `vite.config.ts` 显式 `preview.proxy` + playwright project 拆分 + 可选 testid；先写 1 条「登录 → 看到试卷列表」冒烟 | 本地一键跑通；`pnpm run type-check` 通过 | 纯新增，删文件即可 |
| **Phase 1** | P0 四场景（AC-E2E-01～04） | 本地全绿；CI `e2e` job 接入并归档证据 | 同上 |
| **Phase 2** | 门禁补齐：1000+ 题 / 375px / 北京时间（AC-E2E-05～07） | 全绿；可判定 `AC-R11-09-d` | 同上 |
| **Phase 3** | P1：导题 + 自动组卷（AC-E2E-08/09）、AI 审核（AC-E2E-10）；可选增量：MCP 真实提交链路 | 全绿 | 同上 |
| **Phase 4** | 收口：文档同步、验收映射、证据归档复核；提醒 Windows 侧补 `AC-R11-09-e` | 文档与代码同一提交 | — |

Phase 1 与 Phase 2 建议连续完成（否则 `AC-R11-09-d` 仍不能判定）；Phase 3 可独立排期。

---

## 10. 需求池建单（`FutureImprovements.md`「新增待解决问题」）

| 单号 | 标题 | 对应阶段 |
|---|---|---|
| Q163 | Chromium 真实业务链 E2E 缺失（登录/恢复/多选判分/标记 revision/1000+ 题/375px/北京时间） | Phase 1–2 |
| Q164 | E2E 缺隔离后端环境与确定性夹具（CI frontend job 只起 `vite preview`） | Phase 0–1 |
| Q165 | 管理员导题与自动组卷无浏览器回归 | Phase 3 |
| Q166 | AI 审核候选审批链路无浏览器回归（含造候选方案与 tags-only 限制） | Phase 3 |
| Q167 | E2E 失败证据（report/trace/截图）未归档 | Phase 1（随 CI job） |

每条按 `AGENTS.md` §8 格式写「现象 / 诊断 / 建议方案」，并指向本文对应章节。

---

## 11. 风险与未决项

| 风险 | 影响 | 缓解 |
|---|---|---|
| 抽题随机（`func.random()`） | 题集/题序不确定 | 题库每题型题数 = 组卷题数；断言按题干内容定位 |
| 自动组卷在最优前 20 分布中随机 | 题数不可写死 | 只断言总分 100 + 与预览表一致 |
| 考试卷总分必须 100、单题分 ≥1 | **考试最多 100 题** | 1000+ 题改走练习会话（`limit ≤ 10000`）；`import?exam_name=` 旁路可造千题卷但不作为门禁 |
| AI 候选只有 MCP 写入口 | 造数成本 | 方案①服务层造数（无开关/无 worker）；MCP 真实链路作为可选增量 |
| Q121 规则：无原文只能改 tags | 候选内容受限 | 统一用 tags-only `format_fix`；需要改正文时须先种 ready 资料行 + chunk |
| 依赖 Vite「preview 继承 server.proxy」 | Vite 升级可能静默失效 | Phase 0 显式写 `preview.proxy` |
| 时序敏感（500ms 防抖、虚拟化窗口、teleport 弹层） | flaky | `--workers=1`；用 `expect.poll`/可见性断言而非固定 sleep；失败保留 trace |
| 端口 8000 / 5318 冲突（自托管 runner） | job 起不来 | `E2E_API_TARGET` / `E2E_PORT` 可配 + `--strictPort` |
| seeder 走服务层 | 必须在 backend 环境执行，且要过 ruff | CI 用 `uv run --frozen --directory backend`；`ruff check app tests ../scripts` |
| 首次强制改密会改 admin 密码 | 重复造数失败 | seeder 幂等：若 `E2E_ADMIN_PASSWORD` 已可登录则跳过改密；CI 每次新库 |
| 练习会话每用户最多 3 个、TTL 120 分钟 | 大题量 spec 复用账号会 409 | `e2e_large` 专用账号 |
| 未补 testid 时文案改动会打断 spec | 维护成本 | 建议 Phase 0 补 testid；否则在 PR 模板提示「改动文案需同步 e2e」 |

**未决项（需负责人拍板）**

1. 是否接受在 `frontend/src` 补 `data-testid`（§6.2）——影响生产包体积极小，但属生产代码改动。
2. Phase 3 是否纳入 MCP 真实提交链路（需 `MCP_ENABLED=true` 的隔离后端）。
3. `e2e` job 是否设为 `main` 分支必过（当前 `main` 每次 push 都会完整跑 run）。

---

## 12. 文档同步清单（与代码同一提交）

- `docs/DEVELOPMENT.md`：新增「真实业务链 E2E 车道」章节（运行形态、命令、job 说明、隔离库名）+ 变更记录。
- `docs/requirements/ExamPracticeSystem.md`：变更记录追加本计划与阶段进度。
- `docs/requirements/FutureImprovements.md`：新增 Q163～Q167；Q27 状态随阶段更新。
- `docs/requirements/ExternalReview20261218.md`：§2 P0/P1 补记「已转施工计划与问题单」。
- `AGENTS.md`：如需把「业务链 E2E」写进 L3 门禁条款，再同步修改（本轮不改）。

---

最后更新：2026-12-18（设计稿，未施工）
