# 第八轮代码审查与上线门禁复核报告

最后更新：2026-09-16

> **后续审查提示**：本报告 §8 的施工成果已由 [`Review9AuditReport.md`](./Review9AuditReport.md) 复核。014 database phase、镜像工具集与 Q31 SQL 下推成果保留；“剩余唯一阻断 R8-S3”已被撤回，新增生产写入型 smoke、离线包遗漏 release-check 镜像以及 service 身份/fail-stop/commit 绑定问题。当前发布判定以 Review9 为准。

## 1. 审查目标与结论

本轮以提交 `69cc50c`（R7-S0～S2）和 `Review7AcceptanceReport.md` 为基线，复核 014→030 发布编排、统计查询有界化、多选草稿闭环，以及按业务决策保留的 Edge/Chrome（Chromium）上线门禁。

**结论：当前仍不可发布，且不能开始 AI 接入施工。** R7-S1 的多选状态层修复和 014 双迁移车道测试成果可以保留，但 R7-S0 的正式部署入口在标准镜像/README 流程中不可执行，R7-S2 仍存在明确的无界 Python 物化；因此 Q33、Q31 的“代码侧关闭”结论需要重新打开。继续保持：

- `STATISTICS_FACT_WRITES=true`
- `STATISTICS_FACT_READS=false`
- 线上数据库在发布前保持 Alembic `014`
- 目标版本仍为 Alembic `030 (head)`
- Firefox/WebKit 与完整 GitHub CI 继续后移，不作为本次上线阻断

## 2. 范围与安全边界

- 审查提交：`69cc50c fix(review7): R7-S0/S1/S2 014 migration lanes, fail-stop release-check, bounded statistics, multi-select closure`。
- 重点代码：`scripts/release_check.py`、`scripts/bench_statistics.py`、014/023 PostgreSQL 迁移车道、`analysis.py`、`users.py`、`examDraft.ts`、`ExamDetail.vue`、Dockerfile/Compose 和升级 README。
- 本轮没有修改业务代码、数据库结构、容器数据或运行配置。
- Docker 检查仅查看容器文件层、解释器和 `--help` 启动结果；没有执行迁移、回填、造数、压测或业务数据库查询。
- 当前宿主机无 Node/Corepack；前端 89 项 Vitest、type-check 和构建仅保留施工批既有证据，本轮没有冒充为独立复跑。
- 未配置 `INTEGRATION_DATABASE_URL`，15 项 PostgreSQL 专项按设计跳过；本轮不在业务数据库创建临时对象。

## 3. 审查发现

### AUD8-01（P0）：`release_check` 没有进入正式镜像，升级手册顺序也无法执行它

**代码与运行证据**：

1. `docker-compose.yml` 的 backend 构建上下文是 `./backend`，`backend/Dockerfile` 执行 `COPY . .`，因此仓库根目录的 `scripts/release_check.py`、两个 backfill 和 verifier 不会进入标准 backend 镜像。
2. 当前开发容器里虽然存在 `/app/scripts`，但 `docker diff exampracticesystem-backend-1` 明确显示 `A /app/scripts` 及其中脚本，证明它们是施工时复制到容器可写层的文件，不是镜像交付物。`test_release_check_gates.py` 只扫描宿主源码中的 `Path("/app")` 字符串，没有构建镜像并断言文件存在，无法发现此问题。
3. README 在“加载新镜像”和“更新源码”之前就要求对旧 backend 执行 `python scripts/release_check.py`；线上 014 的旧容器不含该脚本。即使在当前被人工复制过脚本的容器内，原样执行 `python scripts/release_check.py --help` 也因系统 Python 不含项目依赖而失败：`ImportError: cannot import name 'command' from 'alembic'`；只有 `uv run python ...` 使用项目虚拟环境。
4. Linux 升级段完全没有调用 `release_check`；Windows/Linux 后续仍直接 `docker compose up -d --no-build`，而 `app.main` lifespan 会立即执行 `alembic upgrade head`。这会绕过 024 重复预检、快照/facts 回填和 parity 编排。
5. 手册没有在备份前停止 backend/frontend 写流量。备份完成至迁移之间新增的答题/成绩不在回滚备份中；若在旧服务仍运行时执行回填，也没有维护模式或数据库锁阻止并发写入。

**影响**：R7-S0 的端到端证据依赖被 `docker cp` 改造过的开发容器，不能代表离线迁移包或标准 Compose 部署。按当前 README，正式 014 实例要么在 release-check 处立即失败、无法升级，要么直接启动新 backend 并绕过发布门禁。Q33 和 AUD7-01/02 的代码侧关闭结论撤回。

### AUD8-02（P1）：`release_check` 仍可假绿，失败报告也丢失关键处置证据

**证据**：

- `_step_prechecks()` 只报告当前 Alembic 版本，不要求必须是线上起点 `014`；任何存在 `attempts` 表且无重复 session 的版本都可能继续升级，未验证的 013/015～022 路径没有被挡住。
- `--max-unresolved` 默认是 `-1`，README 示例也没有传入阈值，因此任意数量的 Attempt 题库快照无法解析仍可得到成功退出码。传入阈值时，代码又先执行正式回填，再检查 `real_report["unresolved"]`，dry-run 没有承担写入前阻断作用。
- 重复 session 查询先 `.all()` 拉取全部重复组，再用 `_bounded()` 截断输出，内存仍随异常数据增长；更严重的是发现重复后抛出 `_StepFailure`，已经计算出的 sample/total report 不会写入最终步骤，操作者看不到需要处置的 `session_id`。
- 快照 unresolved 超阈值和 parity 失败同样在返回 report 前抛异常，最终 JSON 只有概括性 reason，没有 `unresolved_ids` 或 verifier 差异样本，与“失败报告可用于处置”的文档描述不符。
- `--min-free-bytes` 接受负数，`--max-unresolved` 接受任意小于 `-1` 的值；参数可以意外关闭门禁。目标库校验只比较 URL 文本，未在连接后记录 `current_database()`。
- `release_check` 的六步只到 `final_revision`，没有 `docs/DEVELOPMENT.md` 要求的 backend 健康、API smoke、Chromium E2E，也没有强制 `--report-file`。README 示例不会把报告持久化到宿主机。

**影响**：即使解决镜像打包，退出码 0 也不能证明“从 014 出发、无未裁决快照、报告已归档、服务健康”。AC-R7-CI-1 仍只能算“迁移脚本原型部分完成”，不能标为发布门禁完成。

### AUD8-03（P1）：Q31/AC-REV4-14～15 被再次过早关闭

**管理员看板**：`analysis._compute_admin_dashboard_from_facts()` 的两级聚合减少了每事件物化，但外层仍对全部 `(user_id_snapshot, username_snapshot)` 身份组执行 `.all()`，随后在 Python 构造 `user_activity_map`、排序并 `[:20]`。这直接违反 Review4 §7.2“所有 Top N 榜单在数据库端排序和 LIMIT”的既定标准；用户数/历史名称数增加时应用返回行数仍无上限。

**个人看板**：`users._compute_user_dashboard_from_facts()` 仍执行：

```python
wrong_rows = scoped.filter(...).with_entities(
    bank_id_snapshot, bank_name_snapshot, question_id_snapshot
).distinct().all()
```

再在 Python set 中统计每题库错题数。该结果集随用户历史错题明细线性增长，本应由数据库 `GROUP BY bank_id + COUNT(DISTINCT question_id)` 返回标量。

此外，每题库历史使用 `ROW_NUMBER <= 20` 后对**所有题库** `.all()`；在大量历史/删除题库场景下可达到 `20 × 题库数`，需要明确产品上限或分页，而不能笼统称为“返回行恒定”。

**基准证据不足**：`bench_statistics.py` 记录的是最终 API list 长度，没有记录上述 SQL 实际返回行；管理员最终 `[:20]` 天然会显示“20 行恒定”。`ru_maxrss` 包含同一进程中的建表、清库和大批量 seed 峰值，不能隔离统计请求内存；数据规模又同时放大用户数、考试数和 facts，无法分别证明“固定用户增加历史”和“固定历史增加用户”两种上界。脚本没有归档原计划要求的 `EXPLAIN (ANALYZE, BUFFERS)`。

**判定**：Q31 重新打开；AC-REV4-14 未通过，AC-REV4-15 最多部分通过。现有 SQL 聚合优化和 parity 证据保留，但“代码侧有界化完成”结论撤回。

### AUD8-04（P1，既有阻断）：R7-S3 仍没有当前发布候选证据

- 没有 Chromium 真实“登录→考试恢复→多选全选→草稿同步→标记/revision→交卷判分”链路。
- 没有 1000+ 题、375px、北京时间真实页面证据，也没有 Edge/Chrome 安装版 smoke。
- 没有由线上 014 备份恢复出的隔离副本升级、回滚、耗时、RSS、锁等待和数据对账。
- 没有发布候选 API smoke、灰度观察、恢复演练与具名签字。

R7-S1 的纯函数和组件测试成果保留，但 Q32 只有在 Chromium 真链路完成后才能整体关闭。AI 接入仍应在当前版本上线并完成稳定观察后开始。

### AUD8-05（P2）：当前状态文档互相矛盾

- `FutureImprovements.md` 顶部先写 Q31/Q32/Q33 打开，紧接着又写三项“代码侧施工关闭”。
- `ExamPracticeSystem.md` 当前进度仍写 Q31/Q32/Q33 和 release-check 未闭环，后续任务行却写代码侧关闭。
- `docs/DEVELOPMENT.md` 顶部写 R7-S0～S2 已关闭，历史升级提示仍写 R7-S0 完成前不得升级。
- `Review7AcceptanceReport.md` §8 与追加的 §10 使用相反状态，若只读取前半部分会得到过期判定。

追加式历史记录可以保留，但必须在文档首屏提供唯一的“当前状态”和新报告入口，避免下一批施工按过期结论开工。

## 4. 可保留的施工成果

- 014/023 正常与重复 session 迁移车道设计完整，小样本字段/成绩保持断言有价值；本轮没有发现测试本身伪造迁移版本。
- `normalizeAnswerForQuestion()` / `normalizeAnswersState()` 已接入页面恢复与接受服务器草稿的两个边界；合法旧多选字符串、重复/过期选项和陈旧答案 key 的代码侧修复可以保留。
- 管理员/个人统计已经消除了部分逐事件/逐 Attempt Python 物化，parity 结果对功能口径仍有价值。
- fixture namespace 防护、展示名统一、Ruff 纳入 scripts 等前轮关闭项未发现新回归。

## 5. 下一轮最短施工顺序

### R8-S0（P0）：先让发布车道成为真实交付物

1. 调整镜像构建，使发布所需的 `release_check.py`、两个 backfill 和 verifier 固定进入镜像；禁止依赖 `docker cp`。新增镜像级测试：启动全新构建镜像，断言脚本存在，并以 `uv run python scripts/release_check.py --help` 成功。
2. 重写 Windows/Linux runbook：停止 frontend/backend 写流量 → 备份并校验 → 加载新镜像/更新 Compose → 只启动数据库 → 以一次性 backend 容器运行 release-check → 报告落到宿主目录 → 成功后才启动 backend/frontend → health/API smoke。
3. 禁止新 backend lifespan 抢先迁移：发布流程必须保证应用容器在 release-check 成功前不启动；Windows 与 Linux 命令保持等价。
4. 在恢复出的线上 014 备份副本完整走一遍该手册，证明没有任何人工 `docker cp` 或容器内补丁。

### R8-S1（P1）：收紧 release-check 退出码契约

1. 要求精确起点 `014`（或显式 `--expect-revision`）；连接后同时核验 `current_database()`。
2. production 默认 `max_unresolved=0`；dry-run 超阈值时必须在任何回填写入前停止。若业务决定接受 unresolved，要求具名风险接受参数和报告字段，不能用负数静默关闭。
3. 重复组使用 SQL `COUNT(*)` + `LIMIT` 样本；所有失败异常携带并保留 bounded report，确保 duplicate IDs、unresolved IDs 和 verifier diff 可处置。
4. 校验所有数值参数边界；报告文件写入失败也应作为失败步骤。迁移前后报告包括 revision、实际数据库名、步骤版本和构建提交。
5. 将 health、API smoke 与 Chromium E2E 做成同一宿主级 `release-check` 的后半段，或明确拆为 fail-stop phase 1/phase 2，避免把仅数据库六步描述为完整发布检查。

### R8-S2（P1）：真正关闭 Q31

1. 管理员 Top 20 在 SQL 中完成身份归并、排序和 LIMIT；不得 `.all()` 后 Python 截断。
2. 个人错题数改为数据库 `COUNT(DISTINCT question_id_snapshot)` 按不可变 bank ID 聚合；对每题库历史总返回量设定分页/题库上限。
3. 增加静态/契约测试，断言 Top N 查询含 LIMIT、wrong_rows 不再返回题目明细。
4. 基准拆成两轴：固定用户放大历史、固定历史放大用户；外部预置数据后用新进程只测请求，记录 SQL 实际返回行、`EXPLAIN (ANALYZE, BUFFERS)`、P50/P95/P99、连接池等待和请求前后 RSS。

### R8-S3（发布前最终门禁）

按既定支持范围只做 Chromium：真实后端/隔离 PostgreSQL/fixture E2E、Edge/Chrome smoke、1000+题/375px/北京时间；再完成生产备份副本升级/恢复、混合容量、smoke、灰度、回滚与具名签字。通过前保持 facts reads 关闭，不启动 AI 功能代码施工。

## 6. 本轮实测

| 检查 | 结果 |
|------|------|
| `python -m compileall -q app ../scripts` | 通过 |
| `ruff check app tests ../scripts` | `All checks passed!` |
| unittest | **149 OK，13 skipped** |
| pytest | **138 passed，15 skipped，42 subtests passed**；Pydantic 弃用与 pytest cache 权限 warning |
| PostgreSQL 专项 | 本轮未配置集成库，按设计跳过；保留施工批既有 4 项记录，不冒充本轮复跑 |
| 前端 | 宿主无 Node/Corepack，本轮未独立复跑；保留施工批 89 项既有记录 |
| `docker compose config --quiet` | 退出 0 |
| 标准镜像/容器脚本检查 | `docker diff` 显示 `/app/scripts` 为容器新增层；Dockerfile/Compose 未打包根脚本 |
| README 原样解释器检查 | 容器内 `python scripts/release_check.py --help` 失败；系统 Python 无项目依赖，`uv run python` 才能加载 SQLAlchemy |
| 数据安全 | 业务数据库零查询、零写入；未执行迁移、回填、造数或压测 |

## 7. 验收映射与发布判定

- AUD7-01/02、Q33：由“代码侧关闭”重新打开；迁移测试通过不等于部署产物可执行。
- AUD7-03/Q31：重新打开；AC-REV4-14 未通过，AC-REV4-15 部分通过。
- AUD7-04/Q32：代码侧成果保留，整体仍等待 AC-R7-BROWSER-2。
- AC-R7-CI-1：部分通过，仅数据库编排原型存在；镜像交付、完整 fail-stop 主流程、smoke/E2E 未通过。
- AC-R7-BROWSER-1：支持范围决策通过，仍只正式支持 Edge/Chrome。
- AC-R7-BROWSER-2、AC-REV4-26～28：未通过。

**最终判定：不可发布。** 下一轮必须先完成 R8-S0，之后并行推进 R8-S1/R8-S2，最后执行 R8-S3。当前版本上线稳定前，不进入 AI 接入代码施工。

## 8. 施工关闭记录（2026-09-16，施工批追加）

本节由紧随其后的施工批追加：按 §5 顺序完成 R8-S0、R8-S1、R8-S2 与 AUD8-05，R8-S3 保持后移不阻断。以下全部证据由施工批实测产生。

### 8.1 各项处置结果

| 项 | 处置 | 关键证据 |
|----|------|----------|
| AUD8-01 / R8-S0a | **关闭** | `backend/Dockerfile` 以仓库根为 context 显式 COPY 五个发布脚本 + `bench_statistics.py` + `seed_parity_fixture.py` + `alembic.ini` + `alembic/`；`scripts/verify_release_image.py` 镜像级门禁（工具集存在 + `uv run python scripts/release_check.py --help` 可执行）`passed: true`；`test_release_check_gates.py` 静态钉住 IMAGE_RELEASE_TOOLSET 与 `COPY backend/alembic/ ./alembic/` |
| R8-S0b | **关闭** | README"已有内网系统升级"重写为 9 步两阶段 runbook（停业务流量→备份校验→.env→加载镜像→只启 db→`--phase database`→`up -d --no-build`→`--phase service`→失败处置），Windows/Linux 命令等价；`--phase service` 也强制 `--expect-database` |
| R8-S0c | **关闭（暴露并修复 5 个真实缺陷）** | 见 §8.2 |
| AUD8-02 / R8-S1 | **关闭** | release_check 退出码契约收紧为 0/1/3，失败即停编排保留 bounded JSON 报告（`--report-file`），expected revision / `current_database()` 核验、数值参数边界校验、报告写入失败计为失败步骤；契约测试断言与实现文案一致 |
| AUD8-03 / R8-S2 第 1～3 点 | **关闭** | `analysis.py` 新增 `_admin_activity_top_query`：case 折叠 `GROUP BY` + 五键 ORDER BY + SQL `LIMIT`（`ADMIN_ACTIVITY_TOP=20`），删除 Python 侧 identity_rows/sort/`[:20]`；`users.py` 错题数改 `COUNT(DISTINCT question_id_snapshot)` 按 `bank_id_snapshot` 聚合，每题库历史经 recency 子查询物化 `USER_DASHBOARD_MAX_HISTORY_BANKS=20` 个 bank ID 后过滤；`test_statistics_bounded_queries.py` 10 项契约测试（编译语句含 LIMIT 与参数、25 用户恰好 20 行且与 legacy 逐行相等、匿名并列排序、wrong_count 语义、history 上限覆盖、源码静态断言防回退） |
| AUD8-03 / R8-S2 第 4 点 | **关闭** | `bench_statistics.py` 重写为两轴双进程基准：`--seed-only`（破坏性，三道闸：PG-only + 库名隔离标记 + `--expect-database` + `--allow-reset`）/ `--request-only`（新进程只读测量）。证据项：逐语句 calls/max_rows/max_ms、`sql_returns_max_rows`、`EXPLAIN (ANALYZE, BUFFERS)` 重放（真实绑定参数、独立事务、root_actual_rows）、P50/P95/P99、池 checkout 峰值、请求前后 RSS。两轴 10× 报告见 §8.3 |
| AUD8-05 | **关闭** | `FutureImprovements.md` / `ExamPracticeSystem.md` / `Review7AcceptanceReport.md` / `DEVELOPMENT.md` 首屏统一加"当前状态（2026-09-16，唯一入口）"引用块，指向本报告 |

### 8.2 014 备份副本演练（R8-S0c）暴露并修复的 5 个缺陷

演练流程：脚本生成 014 时代样本库 → Alembic 升至 014 → `pg_dump` 备份 → 恢复为 `exam_system_drill_review8` → `release_check --phase database`（014→030 + 快照/facts 回填 + parity verifier，六步全 ok）→ 一次性 backend 容器 `--phase service` 全绿 → 零残留清理。全程零 `docker cp`。演练本身暴露 5 个缺陷，全部当场修复：

1. **Docker COPY 目录平铺**：`COPY backend/alembic ./` 复制的是内容而非目录，`/app/alembic` 不存在（env.py/versions 平铺到 /app 根）→ 改 `COPY backend/alembic/ ./alembic/`，门禁补 `alembic/env.py`、`alembic/versions` 检查并加静态测试。
2. **门禁盲区**：镜像检查只覆盖 `alembic.ini` 未覆盖迁移目录 → REQUIRED_IMAGE_PATHS 补齐。
3. **release-check 缺 SECRET_KEY**：compose 服务未注入，容器内 alembic→settings 启动即崩 → compose 增加 `SECRET_KEY` 插值。
4. **runbook service 段漏参**：`--phase service` 同样必填 `--expect-database`（argparse exit 2）→ README 两平台块补参数。
5. **bench 不在镜像**：`/app/scripts/bench_statistics.py` 缺失 → Dockerfile 增加 COPY（bench + seed_parity_fixture），IMAGE_RELEASE_TOOLSET/REQUIRED_IMAGE_PATHS 同步扩展。

### 8.3 两轴基准证据（R8-S2 第 4 点）

隔离库 `exam_system_bench_review8`，两轴 scale=10 时 facts 总量相同（20,005 行），仅分布形状不同：

| 指标 | history 轴（20 用户 × 历史放大） | users 轴（用户 ×10 放大，每用户历史固定） |
|------|------|------|
| 数据集 | 20+2 用户 / 2,000 attempts / 80 无 / 20,005 facts | 200+2 用户 / 2,000 attempts / 80 exams / 20,005 facts |
| admin 看板 P50/P95 | 43.38 / 44.64 ms | 38.32 / 40.47 ms |
| 用户看板最差 P50/P95 | 23.64 / 26.21 ms | 21.01 / 24.76 ms |
| `sql_returns_max_rows` | 80 | 22 |
| EXPLAIN root_actual_rows | 20/20/9/20/20/4/4/1，全部有界、零失败 | 20/20/9/20/22/4/4/1，全部有界、零失败 |
| 连接池 checkout 峰值 | 2 | 2 |
| RSS 增长（测量窗口） | 0 KB | 512 KB |

报告文件：`release-reports/bench_review8_history_10x.json`、`bench_review8_users_10x.json`（gitignore 内，不入库）。两份报告由同一版脚本生成；基准自身曾修复三处证据缺陷：psycopg2 pyformat 语句的绑定参数必须以 dict 重放（捕获阶段 `tuple(dict)` 会取到键名）、EXPLAIN 重放必须每条独立事务（否则首条失败污染后续全部计划）、bench 抽样查询不得计入统计读路径的 `sql_returns_max_rows`。

### 8.4 施工批门禁实测

| 检查 | 结果 |
|------|------|
| `python -m compileall -q app tests ../scripts` | 通过（exit 0） |
| `ruff check app tests ../scripts` | `All checks passed!` |
| unittest（backend） | **171 OK，13 skipped**（新增 `test_statistics_bounded_queries.py` 10 项 + R8-S1 契约测试；13 skip 为未配置 `INTEGRATION_DATABASE_URL` 的设计跳过） |
| `verify_release_image.py --skip-build` | `passed: true`（对最终镜像 `exampracticesystem-release-check:latest`） |
| `docker compose config --quiet` | 退出 0 |
| 数据安全 | 业务库 `exam_system` 零写入；演练/基准仅使用一次性隔离库并在结束后清理 |

### 8.5 施工后判定

- §1 结论中的"R7-S0 发布入口不可执行"与"R7-S2 存在无界 Python 物化"两条阻断已在代码与证据层面处置完毕；§7 中 AUD7-02/Q33、AUD7-03/Q31、AC-R7-CI-1 的对应子项按 §8.1 重新关闭。
- **剩余唯一阻断：R8-S3**（Chromium 真实 E2E、生产备份副本升级/恢复签字、混合容量、smoke、灰度、回滚与具名签字）。通过前仍保持 `STATISTICS_FACT_WRITES=true` + `STATISTICS_FACT_READS=false`、Alembic `030 (head)`、AI 接入冻结。
- Edge/Chrome 为正式支持范围；Firefox/WebKit 与完整 GitHub CI 继续后移。
