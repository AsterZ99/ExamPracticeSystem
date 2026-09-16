# 第九轮代码审查与发布就绪复核报告

最后更新：2026-09-16

> **后续审查更新**：本报告 §9 的 R9-S0～S2 施工成果已由 [`Review10AuditReport.md`](./Review10AuditReport.md) 复核。只读 service probe 与单镜像设计保留，但“产物身份闭环”和“只剩 R9-S3”的结论已撤回：database phase 写入前不验 baked commit，manifest/package 与 runner 路径/流量门禁仍需 R10-S0～S2 修复。当前发布判定以 Review10 为准。

## 1. 审查目标与结论

本轮以提交 `cf67f7a fix(review8): image release lane, exit codes, Q31 two-axis closure`（基线 `69cc50c`）为对象，复核 R8 的 014→030 发布车道、离线交付物、服务阶段检查、统计查询与两轴基准，目标是尽快收敛到可上线版本，再开始 AI 接入。

**结论：R8 的 014 迁移编排、镜像内工具集和 Q31 SQL 下推成果可以保留，但当前版本仍不可发布，也不能开始 AI 接入。** “剩余唯一阻断 R8-S3”的结论需要撤回：本轮发现 3 组仍在仓库内、无需外部环境即可证实的发布链缺陷，其中前两组为 P0。

- `AUD9-01 / Q37（P0）`：生产 service phase 直接执行破坏性完整 smoke，会改写题库顺序/默认题库并残留大量测试业务数据。
- `AUD9-02 / Q38（P0）`：离线迁移包没有导出 Compose 实际使用的 `release-check` 镜像，目标机发布车道不闭合。
- `AUD9-03 / Q39（P1）`：service phase 未核验目标实例身份，runbook 也没有机器级失败即停；构建提交与镜像摘要未绑定。
- `AUD9-04 / Q40（P2）`：两轴统计结果本身可保留，但 bench 报告被 EXPLAIN 重放语句污染，且没有把边界/错误转为失败退出码。
- 原 R8-S3 仍需完成：线上 014 备份副本演练、Chromium 真实 E2E、Edge/Chrome 安装版 smoke、混合容量、回滚/灰度和具名签字。Firefox/WebKit 与完整 GitHub CI 继续暂缓，不作为本次上线阻断。

发布前继续保持：

- `STATISTICS_FACT_WRITES=true`
- `STATISTICS_FACT_READS=false`
- 线上原库保持 Alembic `014`，只在维护窗口按受控车道升级到 `030 (head)`
- AI 功能代码冻结，待当前版本上线并完成稳定观察后启动

## 2. 范围与安全边界

- 审查提交：`cf67f7a`，基线：`69cc50c`；工作区在审查开始时干净。
- 重点文件：`scripts/release_check.py`、`scripts/smoke-api.py`、`scripts/export-images.ps1`、`scripts/verify_release_image.py`、`scripts/bench_statistics.py`、`docker-compose.yml`、`backend/Dockerfile`、统计读路径、014 迁移车道测试和 Windows/Linux runbook。
- 本轮没有执行 migration、backfill、fixture、smoke、压测或任何业务数据库查询/写入。
- Docker 操作仅解析 Compose、检查现有镜像元数据，并在临时容器中执行 `release_check.py --help`；没有启动应用或数据库服务。
- 未配置 `INTEGRATION_DATABASE_URL`，13 项 PostgreSQL 专项按设计跳过；既有 R8 隔离 PostgreSQL 证据不冒充为本轮复跑。
- 当前宿主机没有 Node/npm/pnpm/Corepack；前端 type-check、Vitest、构建和 Chromium E2E 本轮未复跑。

## 3. 审查发现

### AUD9-01（P0）：service phase 会污染生产数据和业务配置

`scripts/release_check.py --phase service` 在可达性探针后直接运行完整 `scripts/smoke-api.py`。该脚本是开发/隔离环境的全业务回归，不是生产只读 smoke：

1. 创建至少两名长期保留的测试用户，并创建题库、题目、试卷、考试会话、成绩、练习事实、错题、反馈、通知和密码重置请求等记录；脚本末尾只有两个练习会话和一个专门用于“删除用户”场景的用户被删除，没有全局 `finally` cleanup。
2. `smoke-api.py:541-580` 读取全部现有题库，按反序调用 `PUT /banks/settings`，把 smoke 题库设为默认；随后创建临时默认题库、再删除它。删除后系统把“当前第一项”提升为默认，原有题库顺序与原默认题库均未恢复。
3. 当管理员仍处于首次强制改密状态时，脚本会用相同的新旧密码调用改密接口，清除 `must_change_password` 并使旧 token 失效；这也是持久状态变更。
4. 中途任一断言失败都会直接退出，之前已提交的 API 写入不会回滚；即使最终退出 0，也代表测试数据已写入，而不是“生产零变更”。

README 又明确要求在正式 backend 启动后对生产地址执行这个 service phase。因此按当前手册升级会主动污染线上数据，且最敏感的是全局题库排序/默认值，而不只是带 `smoke_` 前缀的孤立测试行。

现有 `ServicePhaseTests` 只检查 `ADMIN_PASSWORD` 存在以及源码中出现 `smoke-api.py`，没有“生产只读”“完整清理”或“原配置恢复”测试。`FutureImprovements.md` 早已记录 smoke 会造数且不自动清理，但 R8 把同一脚本接入生产发布车道时没有把这一已知事实提升为阻断。

**发布要求**：

- 完整 `smoke-api.py` 只能在恢复出的隔离副本/一次性环境运行。
- 生产 service phase 改为专用只读探针：未认证 401、管理员认证、health、数据库身份/revision/build identity、关键只读列表的有界响应；不调用任何业务写接口。
- 增加测试，比较探针前后业务表计数、题库 `sort_order/is_default`、用户 token_version/强制改密状态，必须零变化。
- 如果未来确需写探针，必须使用独立命名空间并提供可重复、失败安全的完整清理；不建议把它作为本次最短上线方案。

### AUD9-02（P0）：离线迁移包遗漏 release-check 镜像

`docker compose --profile release-tools config --images` 当前解析出 4 个镜像：

- `postgres:16-alpine`
- `exampracticesystem-backend`
- `exampracticesystem-frontend`
- `exampracticesystem-release-check`

但 `scripts/export-images.ps1` 普通 `docker compose build` 没有启用 `release-tools` profile，且 `$images` 只保存 postgres、backend、frontend 三个 tar。README 目标机只加载这三份 tar，随后直接 `docker compose run release-check ...`。

在离线目标机上，`release-check` 标签不存在时 Compose 要么尝试重新构建，要么失败；临时构建又可能因没有基础镜像标签/网络而失败，并且不再是已验收的不可变产物。`verify_release_image.py` 只验证本机现有的单个 tag 内含工具集，未验证 `export tar → 删除本地 tag → load tar → compose run --no-build` 的真实包级链路。

本轮现有镜像只读检查还显示：`release-check` 与 `backend` 是不同摘要（分别为 `sha256:0e77...b60` 与 `sha256:30ae...dbe`），创建时间也不同；即使 Dockerfile 相同，也不能据此声称两阶段一定运行同一构建产物。

**发布要求**：优先让 backend 与 release-check 显式引用同一个带版本的 `image:`，release-check 只覆盖 command/environment/volume；迁移包只需导出这一个后端镜像。若保留双镜像，则必须导出第四个 tar。新增包级门禁：构建 → 导出 → 在隔离 tag/临时 Compose 项目中 load → `docker compose run --no-deps --no-build release-check ... --help`，全过程禁止现场 build/pull。

### AUD9-03（P1）：目标实例、失败传播和构建身份没有形成闭环

#### 3.1 service phase 没有验证 `--expect-database`

`run_release_check()` 只有 `phase == database` 时调用 `_guard()`；service phase 不连接数据库，也不校验 `--expect-database`。该参数仅被写入报告。`--base-url` 可指向任意可登录的实例，因此操作者可能填入正确库名，却对另一套系统执行 AUD9-01 的破坏性 smoke。

当前 `/about/health` 只返回数据库连接状态、时区、固定后端版本 `1.0.0` 等信息，不返回 `current_database()`、Alembic revision、镜像内构建 commit/digest，无法把 base URL 绑定到刚完成 database phase 的实例。

#### 3.2 runbook 不是机器级失败即停

- PowerShell 两个 `docker compose run` 后没有立即检查 `$LASTEXITCODE` 并 `throw/exit`；`$ErrorActionPreference = "Stop"` 也不会自动把外部程序非零退出码变为异常。
- Linux 代码块没有 `set -euo pipefail`，且命令后执行 `echo "... exit code: $?"` 会把整段 shell 的最终退出码重置为 0。复制到自动化脚本时，上游可能把失败误判为成功。
- README 对退出码 3 的说明也混入“迁移起点不是 014”和“缺少隔离标识”；实际 revision 不符在 prechecks 中是步骤失败（退出 1），生产 release-check 也没有隔离库名标识要求。

#### 3.3 构建提交只记录、不校验

Compose 中 `RELEASE_BUILD_COMMIT` 默认空；`--build-commit` 允许空值且只是写入 JSON。现有两个镜像只有 Compose project/service/version 标签，没有 Git commit/source manifest。database/service 两阶段也不比较 commit 或镜像 digest，源码归档、backend、release-check 可来自不同构建。

**发布要求**：

- 管理员 health/release identity 返回数据库名、当前 revision、构建 commit 和不可变 release ID；service phase 精确校验期望值。
- 提供仓库内 `release.ps1` / `release.sh` 单一入口，每步立即捕获退出码，非零即停；以故障注入测试证明后续步骤不会运行。
- 构建时写入非空 commit/release ID，报告记录 image digest；database/service 报告必须一致，空值或不匹配直接拒绝。

### AUD9-04（P2）：统计修复可保留，但 bench 还不是自判定门禁

R8 的管理员 Top20 SQL `LIMIT`、个人错题 `COUNT(DISTINCT ...)`、最近 20 个题库历史窗口均已接入真实读路径；171 项普通后端测试通过，本轮没有发现恢复到 R8 前明确无界 Python 明细物化的回归。两份 20,005 facts 报告也都存在，8 个 EXPLAIN root row 均非空且无 error。因此 Q31 的代码侧关闭可以保留，生产副本混合容量仍属于最终发布签字。

证据工具仍有两点缺口：

1. `report["sql_profiles"] = recorder.profiles` 保存的是可变列表引用，随后在 recorder 尚启用时执行 `explain_plans()`；EXPLAIN 自身又被 listener 记录。两份报告各 28 个 profile，其中含 EXPLAIN profile，报告不再是纯业务请求 SQL 清单。`sql_returns_max_rows` 恰好在重放前计算，所以本次 80/22 数值未被污染。
2. `run_measure()` 无论 `sql_returns_max_rows` 多大、EXPLAIN 是否 error/root null、RSS/池指标是否越界，最后都设置 `passed=true`。它是采证脚本，不是可以自动阻断发布的门禁；5 次采样的 P95/P99 也只能作开发基线。

**建议**：停止 recorder 后再做 EXPLAIN，或为重放使用独立 engine/listener；报告分开保存 request profiles 与 explain profiles。新增显式阈值和失败原因，至少拒绝 EXPLAIN error/root null、返回行超过契约、连接未归还与报告字段缺失。该项不应延误 AUD9-01～03 的修复，但应在最终容量签字前完成。

### AUD9-05（既有外部门禁）：R8-S3 仍未完成

- 本轮普通单测中的 13 项真实 PostgreSQL 用例按设计跳过；014 小样本和 R8 演练证据保留，但不能替代线上 `014` 备份恢复副本的同规模升级/恢复。
- 仍没有当前 `cf67f7a` 发布候选的 Chromium 真业务链：登录、恢复、多选全选、标记/revision/双标签冲突、交卷判分、1000+ 题、375px 与北京时间页面。
- Edge/Chrome 是正式支持范围，至少各做一次安装版 smoke；Firefox/WebKit 和完整 GitHub CI 按已确认决策后移。
- 仍需几十人混合读写容量、连接池/RSS/P95-P99、错误率、worker 积压恢复、灰度观察、备份恢复和具名签字。

## 4. R8 成果复核

| R8 项目 | 本轮判定 |
|---|---|
| 014→030 迁移脚本/小样本车道 | 保留；代码与单测未见新回归，生产备份副本仍待验 |
| 镜像内 release 工具 | 保留；现有 `release-check` 镜像检查 `passed=true` |
| release-check database phase | 保留；严格起点、当前库名、unresolved=0、失败报告等修复成立 |
| release-check service phase | 撤回关闭结论；生产破坏性 smoke 与目标身份未校验 |
| 离线包发布入口 | 撤回关闭结论；缺少 release-check 镜像/tar 链路 |
| Q31 SQL 有界化 | 代码侧保留；bench 工具质量与生产混合容量继续开放 |
| “仅剩 R8-S3” | 撤回；先完成 R9-S0～S2，再进入外部验收 |

## 5. 最短上线施工顺序

### R9-S0（P0，先做）：生产安全 service check

1. 将完整 `smoke-api.py` 从生产 service phase 移除，仅允许在隔离副本执行。
2. 新增严格只读的 production probe，并补前后状态零变化测试。
3. health/release identity 返回数据库名、revision、commit/release ID；service phase 精确匹配。
4. 加入“base URL 指向错误实例必须退出 3 且零写入”的契约测试。

### R9-S1（P0）：离线包真正闭环

1. backend/release-check 复用同一固定镜像 tag/digest，或把第四镜像纳入导出。
2. `export-images.ps1` 输出 manifest：commit、镜像名、digest、tar SHA-256、源码归档 SHA-256。
3. 新增 `export → load → compose run --no-build` 包级演练；目标机禁止 build/pull。

### R9-S2（P1）：一键失败即停与身份绑定

1. 新增 PowerShell/bash runner；备份、database phase、启动、service phase 任一非零立即退出。
2. database/service 报告强制非空 commit/release ID 和相同镜像 digest。
3. 用故障注入验证 database phase 失败后不会启动 backend，service phase 失败后不会开放流量。
4. 修正文档中的退出码语义。

### R9-S3（发布候选验收）

1. 从线上真实 `014` 备份恢复隔离副本，执行最终离线包与 runner；核对行数、成绩和、快照、unresolved、全局/逐题库 parity、耗时/RSS/锁等待。
2. 演练从升级前备份恢复，并记录恢复耗时与校验结果；017/018 不走 downgrade。
3. 在真实隔离 PostgreSQL + FastAPI + fixture 上完成 Playwright Chromium 核心链；Edge/Chrome 安装版各一次 smoke。
4. 完成混合容量、灰度、回滚与具名签字。发布时仍保持 facts writes=true/reads=false。

### R9-S4（发布稳定后）：开始 AI 接入

当前版本发布后先完成约定稳定观察窗口，确认无迁移、判分、草稿、统计、性能与回滚异常，再建立独立 AI 接入需求文档。AI 接入不得与首次 014→030 生产升级混在同一发布批次。

## 6. 验收标准

| 验收项 | 标准 | 当前 |
|---|---|---|
| AC-R9-01 生产 smoke 零写入 | 探针前后业务表、题库配置、用户安全状态无变化 | 未通过 |
| AC-R9-02 service 目标绑定 | 错库、错 revision、错 commit/release ID 均拒绝 | 未通过 |
| AC-R9-03 离线包闭环 | 全新目标环境 load 后以 `--no-build` 跑 release-check | 未通过 |
| AC-R9-04 fail-stop | Windows/Linux 每一失败点均阻止后续步骤 | 未通过 |
| AC-R9-05 产物可追溯 | 源码、镜像、两阶段报告 commit/digest 一致 | 未通过 |
| AC-R9-06 014 生产副本 | 真实备份副本升级、对账、恢复通过 | 未通过 |
| AC-R9-07 Chromium | Playwright Chromium 核心链 + Edge/Chrome 各一次 smoke | 未通过 |
| AC-R9-08 支持范围 | Firefox/WebKit、完整 CI 明确后移，不阻断本次上线 | 决策通过 |
| AC-R9-09 统计容量 | 混合负载指标达标，bench 证据无污染且可判失败 | 部分通过 |

## 7. 本轮实测

| 检查 | 结果 |
|---|---|
| `python -m compileall app` | 通过 |
| `ruff check app tests ../scripts` | `All checks passed!` |
| unittest | **171 OK，13 skipped**；skip 为未配置隔离 PostgreSQL |
| 前端门禁 | 未复跑：宿主无 Node/npm/pnpm/Corepack；`node_modules` 存在但无运行时 |
| `docker compose config --quiet` | 退出 0 |
| Compose 镜像清单 | 4 个镜像，包含独立 `exampracticesystem-release-check` |
| `verify_release_image.py --skip-build` | `passed=true`，工具集与 `--help` 可执行 |
| 镜像身份 | backend/release-check 摘要不同；均无 Git commit label |
| 两轴报告复核 | 两份存在、8 个 EXPLAIN 均无错误；各含被重放追加的 EXPLAIN profile |
| 数据安全 | 业务数据库零查询、零写入；未运行 smoke/迁移/回填/fixture/bench |

## 8. 发布判定

**最终判定：不可发布。** 当前不是只差人工 R8-S3；必须先完成 R9-S0～S2 的仓库内修复。最短关键路径为：

`生产只读 service check + 实例身份` → `单镜像/完整离线包` → `一键 fail-stop + commit/digest` → `线上 014 备份副本与 Chromium/容量/灰度签字` → `发布稳定观察` → `AI 接入`。

本轮只正式支持 Edge/Chrome（Chromium）；Firefox/WebKit 和完整 GitHub CI 继续暂缓，不恢复为本次上线阻断。

## 9. 施工关闭记录（2026-09-16，施工批追加）

本节由紧随其后的施工批追加：R9-S0、R9-S1、R9-S2（含 AUD9-04）已全部在仓库内关闭；R9-S3（外部门禁）保持待验。以下证据均为施工批实测。

### 9.1 各项处置结果

| 项 | 处置 | 关键证据 |
|----|------|----------|
| AUD9-01 / AC-R9-01 | **关闭** | `release_check.py` service phase 重写为严格只读探针：`PROBE_REQUEST_CONTRACT` 钉死请求面（未认证 `GET /questions`=401、纯读登录 `POST /users/login`、`/about/release-identity`、`/users/me`、`/banks`、`/about/health`），契约测试拦截 mock HTTP 出口逐条比对请求序；确认登录端点无 `last_login`/`token_version` 写入；强制改密状态显式失败而非清标志；`_step_api_smoke` 删除（源码静态断言），`smoke-api.py` 仅保留于镜像供隔离副本演练。完整 smoke 运行属 R9-S3 隔离副本演练 |
| AUD9-02 / AC-R9-03 | **关闭** | compose 中 backend 与 release-check 复用 `exampracticesystem-backend:${RELEASE_IMAGE_TAG:-latest}`（release-check 移除独立 build 段）；`export-images.ps1` 生成 `manifest.json`（build_commit、backend_image_id、各 tar 与源码归档 SHA-256）；新增 `scripts/verify_release_package.ps1` 包级演练：隔离 tag `pkg-verify` save→rmi→load→临时 Compose 项目 `docker compose run --rm --no-deps --pull never release_check --help`，实跑 **PASSED（28.8s）**。事实修正：compose v2 `run` 无 `--no-build` 标志，"禁止现场构建"由 `--pull never` + 目标机无构建上下文保证（runner 同步改用该标志） |
| AUD9-03.1 / AC-R9-02 | **关闭** | 新增 `GET /about/release-identity`（require_admin，纯读 SQL）返回 `current_database()`、alembic revision、烧录 commit；service phase 将三者与 `--expect-database`、本地 head revision、`--build-commit` 精确比对，任一不匹配以 `_IdentityMismatch` 退出 **3** 且零写入（错库/错 revision/错 commit 三场景契约测试） |
| AUD9-03.2 / AC-R9-04 | **关闭** | 新增 `scripts/release.ps1` / `release.sh` 一键 fail-stop runner：备份→database 阶段→`up -d --no-build`→service 阶段，每步显式检查退出码（PowerShell `Assert-LastExit`、bash `set -euo pipefail`）；database 阶段失败绝不执行 `up`，service 阶段失败立即 `docker compose stop backend frontend`；README 移除把退出码重置为 0 的 `echo $?` 收尾、修正退出码 3 语义（隔离标识/revision 归属错误已纠正），Linux 块加 `set -euo pipefail` |
| AUD9-03.3 / AC-R9-05 | **关闭（digest 级绑定归 R9-S3 签字）** | Dockerfile `ARG RELEASE_BUILD_COMMIT` 烧入 `/app/release_build_commit.txt`；compose 两服务以 build arg 注入；runner 从 `manifest.json` 读取 commit 并强制非空（空值拒绝），database/service 两阶段报告与 identity 端点三方比对同一 commit；镜像 ID 记录于 manifest |
| AUD9-04 / AC-R9-09（工具侧） | **关闭** | `run_measure` 先 `recorder.stop()` 再 EXPLAIN 重放（request profiles 恢复纯业务请求清单）；新增 `_self_judge` 自判定门禁：EXPLAIN error/root null、`sql_returns_max_rows` 超 `MAX_CONTRACT_ROWS=200`、连接泄漏、报告字段缺失均转退出码 1；gauge 增加 `current_checked_out` 实证字段。两轴 10× 复跑全绿 |
| AUD9-05 / R9-S3 | **未变** | 线上 014 备份副本演练（改用 `release.ps1`/`release.sh` + 包级 manifest）、Chromium 真实 E2E、Edge/Chrome smoke、混合容量、回滚/灰度与具名签字，保持待验 |

### 9.2 施工过程暴露并修复的真实缺陷（包级演练的价值）

1. **save/load tag 失真**：包级演练首版 save 的是 `latest` tag，load 恢复的也是 `latest`，隔离 tag 根本没有经过"删了再回来"的链路——演练立即失败暴露。修正为 save 隔离 tag 本身。
2. **compose v2 `run` 无 `--no-build`**：审计建议与 runner 初稿都用了不存在的标志（`unknown flag`）。修正为 `--pull never`（镜像缺失时硬失败，绝不拉取/构建）并写入 runbook。
3. **PS 5.1 stderr 坑**：`ErrorActionPreference=Stop` 下 `2>$null`/`2>&1` 会把 native stderr 变终止错误；演练脚本改用存在性检查代替盲目 rmi。
4. **bench 自判定时序 bug**：gauge 先于 `session.close()` 定格，session 自持连接被误判泄漏（`checkouts=9/checkins=8`、`current_checked_out=1`）。修正为 close 后定格 + 判据改用 `current_checked_out`；两轴复跑 `current_checked_out=0`。
5. **`docker compose build release-check` 静默失效**：单镜像改造后 release-check 无 build 段，按旧习惯只 build release-check 会拿旧镜像跑新脚本——门禁报告缺新字段暴露；统一改为 `docker compose build`。

### 9.3 施工批门禁实测

| 检查 | 结果 |
|------|------|
| `python -m compileall -q app tests ../scripts` | 通过 |
| `ruff check app tests ../scripts` | `All checks passed!` |
| unittest（backend） | **190 OK，13 skipped**（新增 ServicePhaseTests 探针契约 6 项、ReleaseIdentityCollectorTests 3 项、ReleaseRunnerFailStopTests/OfflinePackageClosureTests 9 项；13 skip 为未配置 `INTEGRATION_DATABASE_URL` 的设计跳过） |
| `verify_release_package.ps1` 包级演练 | **PASSED（28.8s）** |
| `verify_release_image.py --skip-build --image exampracticesystem-backend:latest` | `passed=true` |
| `docker compose config --quiet` | 退出 0 |
| 两轴 10× 复跑（含自判定） | history P50 48.29ms / max_rows 80；users P50 37.65ms / max_rows 22；`self_check.passed=true`、`current_checked_out=0`、8 条 EXPLAIN 全有界 |
| 数据安全 | 业务库 `exam_system` 零查询零写入；bench 用隔离库 `exam_system_bench_review8` 并已删除 |

### 9.4 施工后判定

- §8 关键路径前三环（生产只读 service check + 实例身份、单镜像/完整离线包、一键 fail-stop + commit 绑定）已在仓库内闭环；AC-R9-01～05 达成，AC-R9-09 的工具侧（无污染、可判失败）达成。
- **剩余待验：R9-S3 外部门禁**（AC-R9-06 线上 014 备份副本、AC-R9-07 Chromium/Edge/Chrome、混合容量、回滚/灰度与具名签字）。保持 `STATISTICS_FACT_WRITES=true` + `STATISTICS_FACT_READS=false`、Alembic `030 (head)`、AI 接入冻结（R9-S4 前不启动）。
