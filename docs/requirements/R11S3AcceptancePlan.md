# R11-S3 外部验收执行计划

最后更新：2026-10-23

> 本计划只安排 `Review11AuditReport.md` §5 定义的 **R11-S3（唯一剩余阻断）**。
> 代码侧 R11-S0～S2 已关闭，执行期间不得改变已冻结项：
> `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`、线上库停留 Alembic `014`、
> 目标 `030 (head)`、AI 接入冻结。全部通过并稳定观察后，才启动 AI 接入。

> **2026-10-23 候选检核补充**：`feature/ai-foundation@f220685` 仍有 Q141 多选规范化漂移、Q142 数据库镜像未绑定最终 Compose/发布两项 P1。v2 制品接线测试通过不等于真实包终验；先关闭工程缺口，再冻结并生成最终包，当前候选尚未获主线/上线测试准入。独立预发布取证可继续，本计划既有主线签收边界维持。见 [检核报告](AiFoundationPreReleaseReview20261023.md)、进度 §3.82。

> **1948006 复核补充（2026-10-23，更新上方 f220685 状态）**：Q141 指定回归已关闭；Q142 原四拒绝通过，但 `.env` 合法语法/空进程覆盖仍不等价于实际 Compose，P1 尚未整体关闭。先收口实际配置解析，再冻结/重出真包并按本计划验收；独立预发布可继续，主线和真实数据切流未放行。见 [最新复核](AiFoundationFixVerification1948006_20261023.md)、进度 §3.84。

> **2de2705 复核补充（2026-10-23）**：Q142 配置/身份 P1 按本轮范围关闭；冻结正式候选前补齐 Q143 / P2 的渲染失败拒绝。真实 v2 包与目标环境终验未完成，其余发布验收边界维持。独立预发布可继续，未放行真实数据上线测试或主线合并。见 [最新复核](AiFoundationFixVerification2de2705_20261023.md)、进度 §3.85。

## 1. 阻断分解与本机可完成度

| # | 阻断项 | 定义 | 能否在 WSL/本机完成 | 外部依赖 |
|---|---|---|---|---|
| 1 | 线上 014 备份副本演练 | 用最终不可变包在真实线上 014 备份副本上演练升级与恢复 | 部分（需副本） | **线上 014 的备份文件** |
| 2 | Chromium 核心链 | 发布候选上跑真实浏览器核心业务链 | 是（需先补用例） | 无 |
| 3 | Edge/Chrome 安装版 smoke | 真实安装版浏览器冒烟 | 部分 | Windows 侧安装版浏览器 |
| 4 | 混合容量 | 几十人并发：连接池 / RSS / P95-P99 / worker 积压恢复 | 部分（需隔离库 + 候选包） | 数据规模基线 |
| 5 | 灰度/回滚 | 分阶段切流与回滚演练 | 是 | 无 |
| 6 | 具名签字 | 验收人签署 | 否 | **人工** |

**（2026-12-16 补充：线上实例已成功开启 `STATISTICS_FACT_READS=true`，统计以 v2 facts 路径运行；
backfill/parity 校验通过，负责人确认。2026-12-18 补充：`STATISTICS_FACT_WRITES` 线上同样为 `true`。）**

**（2026-12-16 更新：真实环境已上线最新迁移包 `build_commit=5a5e7d2`（迁移 head `046`），真实环境测试通过（负责人确认）。
据此记录：**S3-1 通过**（真实实例升级与运行）；**S3-2 浏览器 / S3-3 容量**以真实环境测试覆盖；**S3-5 具名签字/放行**由负责人 2026-12-16 批准。**R11-S3 验收闭环**，进入合入主线流程。）**

**产物盘点（2026-09-22 核查）**：发布链的脚本与工具齐备，但证据产物处于**零起点** ——
（2026-09-21 更新：S3-0 已在 WSL 侧完成并留下可复核记录，见 §7；**S3-1～S3-5 的证据仍为零起点**，§7 的包只能作为 S3-1 起点的候选，一旦代码/脚本再改动必须重新导出。）
****（2026-11-29 更新：自 9 月候选 `4b49a99` 后，代码又经历 Q147 备份恢复、统计口径 A/B 修复与多轮审计修复，`migration_package/` 现有制品为 2026-11-26，均已过期；S3-0/S3-4 需基于最新 head 重新出包重跑，S3-1/S3-2/S3-3/S3-5 仍为零起点。Q147 的启动自动备份 + 页面化恢复已可用，S3-1 的副本升级/恢复演练可直接复用。）**

（2026-09-22 更新：S3-0 已按此要求在修复提交 `4b49a99` 上重跑 —— 新包 manifest 记 `build_commit=4b49a99…`、`worktree_dirty=false`、`production_candidate=true`、4 artifact 全通过，包级演练 `PASSED in 10s`，见 §9；**S3-4 两个分支（正常切流 + 失败注入）均已取得实测证据，本阶段完成**，见 §8.1 与 §9。仍为零起点的是 S3-1、S3-2、S3-3、S3-5。）**
`migration_package/`、`release-reports/`、`backup_*.sql` 与历史 `.tar` 在 WSL 侧和 Windows 旧快照侧
**都不存在**（均为 gitignore 产物，未随仓库保留）。`Review11AuditReport.md` §9.3 记录的包级演练
PASSED 与零变化演练 PASS 属于当时的临时产物。因此 S3-0～S3-5 的证据**全部需要重新生成**，
不存在"复用上次包"的捷径。
另注：manifest 要求 `worktree_dirty=false`，**导出前工作树必须干净**（含文档改动一并提交）。

## 2. 必须先解决的工程缺口

| 缺口 | 影响 | 状态 |
|---|---|---|
| ~~`export-images.ps1` 与 `verify_release_package.ps1` **只有 PowerShell 实现**（Linux 侧只有 `release.sh`/`backup.sh`/`restore.sh`/`verify_probe_zero_change.sh`）~~ | "生成最终不可变包"和"包级演练"在 WSL 里做不了，主开发环境与发布链分裂 | **已关闭（2026-09-21）**：补齐 `scripts/export-images.sh` 与 `scripts/verify_release_package.sh`，与 `.ps1` 逐条对齐并共用 `verify_release_manifest.py`；新增静态 pin + `BashExportLaneDynamicTests` 动态车道 |
| `frontend/e2e/` 只有 `smoke.spec.ts`（Q27） | 阻断项 2 没有对应用例，`smoke.spec.ts` 只能证明页面可达 | 未开始（代码侧）：补核心业务链 e2e —— 登录 → 题库管理 → 组卷 → 考试 → 交卷 → 看板/错题本 |
| 没有线上 014 备份副本 | 阻断项 1、4 无法启动 | 等待运维（索取单见 §6）：备份文件、`alembic_version=014` 确认与耗时基线 |

## 3. 分阶段执行

### S3-0 候选冻结与包生成

前置：工作树完全干净（`git status` 无输出）。

两条等价车道任选其一，产出必须完全一致（同一 Schema v2、同一校验器）：

1. 在干净发布树上构建并导出：
   - WSL/Linux：`./scripts/export-images.sh`（脚本自带生产候选自检）
   - Windows：`scripts\export-images.ps1`
2. 校验：`python3 scripts/verify_release_manifest.py migration_package/manifest.json`。
3. 包级演练（实际 `docker load` backend + frontend + pgvector 数据库三份真实 tar）：
   - WSL/Linux：先 `docker compose down`（**不带 `-v`**，保留 pgdata 卷）再 `./scripts/verify_release_package.sh`
   - Windows：`scripts\verify_release_package.ps1`

产出：`migration_package/`（4 个 artifact + `manifest.json`）、演练日志。
判据：`schema_version=2`、`worktree_dirty=false`、`production_candidate=true`、四个 artifact SHA-256 全通过、`database_image_id` 与加载后的数据库镜像 ID 一致、包级演练 PASSED。

> **Q140（2026-10-22）更新**：数据库制品由旧 `postgres-16-alpine.tar` 改为
> `postgres-pgvector-16-alpine.tar`（`database_image` 缺省
> `epcs-postgres-pgvector:16-alpine-0.8.6`，可用 `POSTGRES_IMAGE` 覆盖）。旧 Schema v1 包会被
> 校验器拒绝，S3-0 起的最终不可变包必须按 v2 重新导出；演练也会 untag/load/核对数据库镜像。

> 演练会先移除本机两个应用 tag（模拟目标机没有镜像），再从交付 tar 重新 `load`。因此必须先停栈；
> 演练结束用 `docker compose up -d` 恢复。这不会删除 pgdata 卷。

### S3-1 数据库升级与恢复演练（隔离副本）

前置：拿到线上 014 备份文件；隔离 PostgreSQL 实例（独立 network/volume，库名带隔离标识）。

1. 恢复备份到隔离实例，确认起点 `alembic_version=014`，记录基线行数/成绩和/快照数。
2. 解包 + `docker load` 候选镜像，在解包目录执行 `./scripts/release.sh`。
3. 记录迁移耗时、进程 RSS、锁等待，以及迁移后各表行数/成绩和/快照/FK/索引/unresolved 与
   parity 对账（`verify_answer_facts.py` 的 `match=true`、`total_differences=0`）。
4. 回滚演练：**只能用备份恢复**（017/018 不支持安全 downgrade），恢复到新实例后逐项比对。

产出：`release-reports/` 下的 release-check JSON 报告、迁移前后对账表、回滚比对记录。
判据：runner 退出 0、报告 `passed=true`、parity 全等、回滚后数据与升级前一致。

### S3-2 浏览器验收

1. **Chromium 核心链**（先补用例）：
   `PLAYWRIGHT_BASE_URL=http://127.0.0.1:4074 pnpm exec playwright test --project=chromium`
   —— `playwright.config.ts` 已支持 `PLAYWRIGHT_BASE_URL`，直接打真实 Nginx 前端，不再起本地 dev server。
2. **Edge/Chrome 安装版 smoke**：在 Windows 侧用安装版浏览器访问 `http://192.168.5.5:4074`，
   按核心业务 checklist 人工或 CDP 自动化取证（截图/录屏归档）。

判据：核心链 chromium 项目全绿；安装版浏览器 smoke 通过并归档证据。
注：Firefox/WebKit 继续后移，不作为本次上线阻断。

### S3-3 混合容量

在**候选包 + 隔离副本**上（不是开发态）执行：

- 只读统计并发：`scripts/stress-statistics.py`（30 / 100 并发）
- 混合业务写入：`scripts/smoke-api.py`（含 `--business-body-file`）
- 规模对比：`scripts/bench_statistics.py`（1× / 10× 数据集，含 `EXPLAIN (ANALYZE, BUFFERS)`）

判据：全程无 5xx；统计 P95 在门禁（500ms）内；连接池 `current_checked_out=0` 无泄漏；
10× 放大后进程 RSS 与返回行不随历史线性增长；到期 worker 积压可恢复。

### S3-4 灰度与回滚演练

本项目为局域网单实例，切流即 runner 的 service 阶段（回环 backend → 探针 → 开 LAN）。

1. 正常切流：`bash scripts/release.sh --phase service`（⚠️ 该脚本在仓库里是 `100644`，
   不能 `./` 直调，否则 `Permission denied`），探针期间从**另一台机器**确认
   `http://<目标机>:8000` 不可达（frontend 已停、backend 只绑回环）。
2. 失败注入：让 service 探针失败，断言自动 `stop backend frontend`，LAN 入口保持关闭且无残留容器。

判据：探针期 LAN 不可达有实测记录；失败分支零残留；切流顺序与 `AGENTS.md`/`DEVELOPMENT.md`
钉住的顺序一致。

### S3-5 签字与归档

汇总 S3-0～S3-4 的证据（包 manifest 与 SHA、迁移报告、容量报告、浏览器录屏、回滚比对），
交验收人具名签字。签字后才允许对线上 014 执行升级；发布后稳定观察，再启动 AI 接入。

## 4. 判据汇总

| 验收项 | 判据 | 证据位置 |
|---|---|---|
| AC-R11-09-a 不可变包 | manifest Schema v1 全通过 + 包级演练 PASSED | `migration_package/`、`release-reports/` |
| AC-R11-09-b 线上副本升级 | runner 退出 0、`passed=true`、parity 全等 | `release-reports/` |
| AC-R11-09-c 恢复/回滚 | 备份恢复后逐项与升级前一致 | 回滚比对记录 |
| AC-R11-09-d Chromium 核心链 | chromium 项目全绿 | Playwright 报告 |
| AC-R11-09-e 安装版 smoke | Edge/Chrome 双浏览器通过 | 截图/录屏 |
| AC-R11-09-f 混合容量 | 无 5xx、P95 达标、无泄漏、积压恢复 | 容量报告 |
| AC-R11-09-g 灰度/回滚 | 探针期 LAN 不可达、失败零残留 | 演练日志 |
| AC-R11-09-h 签字 | 具名签字文件 | 验收单 |

## 5. 风险与边界

- **不做**：Firefox/WebKit、完整 GitHub CI、任何 AI 接入相关工作。
  （2026-09-22 补记：AI 基础建设已在**独立分支 `feature/ai-foundation`** 上开工，
  `main` 发布线仍然不做任何 AI 相关工作、Alembic head 保持 `030`；授权记录与边界见
  `AiMcpIntegration.md` §1.1。本发布线的 S3-1～S3-5 演练与取证**必须在 `main` 上进行**，
  不得切到该分支，也不得把分支上的迁移并回 `main` 后再签字。）
- **不得**：为通过验收而放宽 `verify_release_manifest.py` 的 Schema 判定、恢复任何 build 路径、
  或在未演练的情况下直接对线上 014 执行迁移。
- 017/018 迁移不支持安全 downgrade ⇒ 生产回滚**只能**依赖已演练的备份恢复。
- 容量数值只认**候选包 + 隔离副本**上的结果；本机开发态的既有数字仅作参考，不用于签字。
- 若线上备份不可得，S3-1/S3-3 无法完成 ⇒ 维持不可发布，不得降级判定。

## 6. 附录：线上 014 备份索取单（可直接转发给运维）

为完成 R11-S3 的数据库升级与恢复演练，需要一份线上业务库的**只读备份副本**。
**请勿在生产实例上直接执行任何迁移、回填或演练。**

### 6.1 需要提供的文件

1. **数据库全量备份（唯一必需项）**

   在线上机、Compose 项目目录下执行：

   ```bash
   ./scripts/backup.sh -o backup_$(date +%Y%m%d_%H%M%S).sql
   ```

   该脚本默认走 Docker 模式（对 `docker compose` 的 db 容器执行 `pg_dump`）。
   若数据库不在 Compose 内，改用：
   `./scripts/backup.sh --local -U <用户> -d exam_system -o <输出文件>`。
   产出的 `backup_*.sql` 即演练输入。

2. **三行环境信息（用于确认副本可用）**

   ```sql
   SELECT version();                    -- PostgreSQL 版本
   SELECT * FROM alembic_version;       -- 必须是 014
   SELECT count(*) FROM users;          -- 另附 attempts / questions / exams 行数
   ```

   其中 `alembic_version` 是硬要求：`release_check` 强制升级起点为 **014**，起点不对会直接拒绝。

3. **（可选但强烈建议）独立的全表行数快照** —— 作为升级前后比对的基线，不用来替代演练结果。

### 6.2 传输与保管

- 备份含真实用户数据（账号、成绩、答案），**必须走加密/受控通道**（内网共享、scp、加密压缩包），
  不要走公开链接或聊天工具。
- 放进项目根目录时注意：`.gitignore` 已忽略 `backup_*.sql`，**绝不要提交进仓库**。
- 演练结束后按既有数据保留策略处置副本。

### 6.3 我方边界（供运维确认）

- 只在**隔离实例**（独立 network / volume，数据库名带隔离标识）上恢复与升级，全程不触碰生产。
- 演练产出 `release-reports/` 下的 JSON 报告、迁移前后对账表与回滚比对记录，可供查阅。
- 回滚演练**同样只用备份恢复**：迁移 017/018 不支持安全 downgrade，不会在生产上尝试降级。

### 6.4 还需确认的两个问题

1. 线上库当前**数据量**（行数级、备份文件大小）—— 用于预估演练时长与容量基线。
2. 线上可接受的**维护窗口**（升级需要停写，具体时长以演练实测结果反推）。

## 7. S3-0 实际执行记录（2026-09-21，WSL 侧首跑）

首次在 WSL/Linux 上独立完成出包与包级演练（此前只能走 Windows 侧）。

- **冻结提交**：`f21e2bd892a22f50e18208103469a04051723931`（导出时工作树干净）
- **出包**：`./scripts/export-images.sh`，17 秒完成。两个 Dockerfile 都把 `ARG RELEASE_BUILD_COMMIT` 放在最后一层，除身份层外全部命中缓存，因此换 HEAD 重建只多花约 1 秒。
- **包级演练**：先 `docker compose down`（**不带 `-v`**，`exampracticesystem_pgdata` 卷保留），再 `./scripts/verify_release_package.sh` → **PASSED in 13s**。

manifest（`migration_package/manifest.json`，Schema v1）：

> **历史证据**：本节记录的是 2026-09-21 的 Schema v1 包（旧 `postgres-16-alpine.tar`），早于
> Q140；当前出包为 Schema v2，数据库制品为 `postgres-pgvector-16-alpine.tar`，见 §3 S3-0 的
> Q140 注。下表数值仅作为当时包的留存证据，不得当作当前候选的 manifest 字段集合。

| 字段 | 值 |
|---|---|
| `schema_version` | `1` |
| `build_commit` / `frontend_build_commit` | `f21e2bd892a22f50e18208103469a04051723931` |
| `worktree_dirty` / `production_candidate` / `production_blockers` | `false` / `true` / `[]` |
| `backend_image` / `backend_image_id` | `exampracticesystem-backend:latest` / `sha256:ad7a5f9e88ffe28d80f86fbdd7c93aa4520e1488507b48ddc55b186314f20d15` |
| `frontend_image` / `frontend_image_id` | `exampracticesystem-frontend:latest` / `sha256:35082641e2f120013b6b8dc8181a28887a30b91ac0a7adfb9602bb3ee6ae661b` |

| artifact | 大小 | SHA-256（前 16 位） |
|---|---|---|
| `postgres-16-alpine.tar` | 116.7 MB | `896b4b0976ae21f1` |
| `exam-backend.tar` | 89.5 MB | `d78d018a3bd4ac80` |
| `exam-frontend.tar` | 27.6 MB | `5023d01dd1faec47` |
| `exam-system-source.tar` | 3.6 MB | `70d8637b8095f7dc` |

合计 226 MB。以上为**信息性记录**，权威来源始终是 `migration_package/manifest.json` 本身（gitignored，不入库）。

- **独立校验**：`python3 scripts/verify_release_manifest.py migration_package/manifest.json` → 退出 0，`artifacts_verified=4`。
- **演练实际证明**：共享校验器判定 manifest → 移除本机两个应用 tag → `docker load` 两份真实 tar → 两个 image ID 与 baked commit 均与 manifest 一致 → frontend 镜像内 `/usr/share/nginx/html/index.html` 非空（不是空壳 nginx）→ 临时 Compose 项目 `run --pull never` 成功执行 `release_check.py --help`。
- **恢复**：`docker compose up -d` 后 db `healthy`、backend `/health` 200、frontend 200；两个运行中容器内的 baked commit 均为 `f21e2bd…`，即本包镜像。

> **边界**：本包是提交 `f21e2bd` 的产物。该提交之后仅追加了本段记录（纯文档，未改任何脚本、测试或应用代码）。若代码或脚本再有改动，S3-1 起使用的"最终不可变包"必须**重新导出**，不得沿用本包。

## 8. S3-4 首跑记录（2026-09-22，WSL 侧；**判定：未完成**）

本次想验证「正常切流」，结果被发布车道自身的两个缺陷挡住（§8.3）。
**失败分支**与**探针期 LAN 不可达**两项证据已取到；成功分支（`5d 开放 LAN`）**尚未取到**，
因此 S3-4 记未完成，不得据此放行。

### 8.1 已取到的证据

**（a）流量门禁四步顺序与磁盘实况一致**（宿主机 `ss -ltnH` 采样，0.2s 一次）：

| 时间 | 实际监听端口 | 对应阶段 |
|---|---|---|
| 20:51:21–56 | `0.0.0.0:8000` + `0.0.0.0:4074` | 切流前（LAN 全开） |
| 20:51:57 | `0.0.0.0:8000` | **5a** `compose stop frontend` 已生效 |
| 20:51:59 | 无 | backend 重建的短暂空窗 |
| 20:52:0x–5x | **`127.0.0.1:8000`** | **5b** `BACKEND_BIND_HOST=127.0.0.1` 生效 |
| 20:52:5x 起 | 无 | **5c** 失败 → `stop backend frontend` |

**（b）探针期 LAN 不可达——外部观察点实测**（Windows 主机侧 `curl http://192.168.5.5`，0.5s 一次）：

```
20:51:51 8000=200 4074=200      <- 基线：LAN 全开
20:51:57 8000=200 4074=000      <- 前端入口先黑（5a）
20:51:59 8000=000 4074=000      <- 双端口全不可达（探针即在此期间执行）
   ... 连续 65 秒保持 000 ...
20:53:04 8000=000 4074=000
20:53:07 8000=000 4074=200      <- 以下为人工 docker compose up -d 恢复
20:53:13 8000=200 4074=200
```

> ⚠️ **观察点说明**：WSL 自身 `curl http://192.168.5.5:8000` 恒为 `000`（本机视角不可用，
> 与容器端口发布有关），因此该项证据只能取自宿主机或另一台设备。
> **具名签字前应由第三方设备再补一次记录。**

**（c）失败分支零残留**：日志出现
`service phase FAILED - taking the application offline (the LAN entry was never opened)`
→ `stop backend frontend` → `FAIL-STOP at step 'release-check --phase service' (exit code 1)`；
**退出码 1**；`docker compose ps -a` 显示 backend `Exited (143)`、frontend `Exited (0)`、db 仍 `healthy`；
8000/4074 均无监听；`--rm` 的 release-check 容器无残留；
日志中**不出现** `opening the LAN entry`（LAN 入口确实从未打开）。

**（d）包身份前置检查通过**：`0/5 package verified: schema v1, 4 artifacts, backend+frontend identity`，
两个镜像的 baked commit 均等于 manifest 的 `f21e2bd…`。

**（e）探针本体可用**（诊断实测）：backend 就绪后，从同一 compose 网络内的 release-check 容器
访问 `http://backend:8000/api/v1/questions` → **401**（正是探针期望值），DNS 解析为 `172.19.0.3`。
⇒ 探针逻辑与网络本身没问题，Run B 的失败纯属时序（见 §8.3 缺陷 2）。

### 8.2 未完成的部分

`5d 探针通过 → 开放 LAN` 的成功分支**没有证据**，被 §8.3 的缺陷 1、2 阻断；
此外探针需要当前有效的 admin 密码（本机 `.env` 的 `ADMIN_PASSWORD` 已被更换，登录返回 401）。

### 8.3 本次发现的三个缺陷（均可复现）

> **2026-09-22 更新：缺陷 1（建档 Q49）、缺陷 2（建档 Q50）已修复，缺陷 3 随文修正。
> 修复内容、刻意保持的边界与门禁见 §8.5。**


1. **`scripts/release.sh` 使 release-check 服务无法启动（阻断级）。**
   `release.sh:41` 默认 `REPORT_DIR="release-reports"`（**裸相对名**），第 81 行把它导出为
   `RELEASE_REPORTS_DIR`；而 `docker-compose.yml:105` 是
   `${RELEASE_REPORTS_DIR:-./release-reports}:/reports`——Compose 只把以 `.` 或 `/` 开头的源当作
   bind mount，裸名会被解析成**未声明的具名卷**，报
   `service "release-check" refers to undefined volume release-reports: invalid compose project`。
   **`scripts/release.ps1` 无此问题**（第 129 行用 `Join-Path $ProjectRoot` 生成绝对路径）。
   影响：WSL/Linux 上 `--phase service` 与 `--phase database` 都跑不起来，**S3-1 与 S3-4 同时受阻**。
   **临时绕过**：`bash scripts/release.sh --phase service --report-dir <绝对路径>`（本次即用此法取证）。
   ⚠️ 现有 238 项测试抓不到它——bash 动态车道用的是**假 docker shim**，从不解析真实 compose 配置。
2. **探针与 backend 就绪之间存在竞态。** `release.sh` 在
   `BACKEND_BIND_HOST=127.0.0.1 docker compose up -d --no-build backend` 之后**立即**执行探针，
   中途没有任何等待（`depends_on` 只覆盖 db）。本次实测：backend 容器启动后先做一轮 `uv run`
   依赖解析（日志含 `Downloading ruff (9.9MiB)` 等），**uvicorn 到 20:52:05 才绑定**，
   而探针已在其之前发出请求 → `api_reachable` 拿到 `Connection refused` → FAIL-STOP。
   同机另一次（依赖已暖）实测**仅 2 秒**就绪 ⇒ 该失败随环境冷热漂移，是**不稳定的门禁**。
3. **本文件 §3 S3-4 的命令写错**：`./scripts/release.sh` 在本仓库会 `Permission denied`
   （既有 `.sh` 多为 `100644`，只有新增的 `export-images.sh` / `verify_release_package.sh` 带 `755`）
   → 已在本节同步改为 `bash scripts/release.sh`。

### 8.4 原始证据位置（未入库，属临时采集）

- WSL 侧：`/tmp/epcs-s34/`（`p02_*`、`p03_*` 日志与端口采样）、
  `reports/release-service-20260922-205154.json`（探针报告原文）
- 外部观察点：`C:\Users\aster\AppData\Local\Temp\epcs-s34_win.log`、`epcs-s34_win_B.log`
- 可复现脚本：`p01_preflight.sh`、`p02_runA_fail.sh`、`p03_runB_probe_fail.sh`、`p04_diagnose_reachability.sh`
- **以上现场文件已于 2026-09-22 归档到 `~/acceptance-archive/exam-system/2026-09-22-S3-0-S3-4/`**（见 §9.5）。

### 8.5 缺陷修复记录（2026-09-22）

> **编号说明**：本次两条缺陷由**验收执行方**在 S3-4 首跑中发现，按需求池惯例登记为
> **Q49 / Q50**（`FutureImprovements.md`）。`AUD11-xx` 是**审计方**编号，且 `AUD11-05` 已被
> `Review11AuditReport.md` 用于「R10 可保留成果」，**不得复用**——修复代码与测试中的注释、
> 门禁记录一律引用 Q49/Q50。

#### 修复 1（Q49）：`scripts/release.sh` 报告目录归一化为绝对路径

- **位置**：参数解析之后的 `STAMP` 处（`scripts/release.sh:78` 之后、`mkdir -p` 之前）。
- **改法**：`case "$REPORT_DIR" in /*) ;; *) REPORT_DIR="$PROJECT_ROOT/$REPORT_DIR" ;; esac`，
  放在 `mkdir -p "$REPORT_DIR"` 与 `export RELEASE_REPORTS_DIR`（`:88`/`:90`）之前。
- **边界——改的是"怎么解析"，不是"报告放哪"**：
  - 默认目录名仍是 `release-reports`；
  - `docker-compose.yml:105` 的 `${RELEASE_REPORTS_DIR:-./release-reports}` 默认值**未动**；
  - `--report-dir` 语义**未动**：相对路径仍然可用，只是会被解析到仓库根（与 `.ps1` 的 `Join-Path $ProjectRoot` 一致）。

#### 修复 2（Q50）：探针加有界就绪等待（`scripts/release_check.py`）

- 新增 `READY_WAIT_SECONDS = 60`、`READY_POLL_INTERVAL_SECONDS = 1`。
- `_step_api_reachable()` 增加 `wait_seconds` / `sleep` / `clock` 注入点：**只在传输层失败时重试**，
  一旦拿到 HTTP 响应就**立即**判定；预算耗尽后 FAIL-STOP，并在报告里报出尝试次数。
- 成功报告新增 `attempts`；失败报告含 `attempts` 与 `wait_seconds`。
- 新增 CLI `--wait-ready-seconds`（默认 60，`0` 关闭等待），负值由 `parser.error` 拒绝。
- **`release.sh` 没有传这个参数**，靠默认值生效 ⇒ PowerShell 孪生车道**自动**获得同样行为，
  两条车道在此**没有分叉**（脚本本就是两车道共用的单一实现）。

> 时长标定来源：同一镜像在发布机上冷启动约 **13 秒**（先跑一轮 `uv run` 依赖解析）、
> 暖启动约 **2 秒**。60 秒相对实测值留了约 4.5 倍余量，同时仍是**有界**的。

#### 刻意没有改的边界（防止以"修缺陷"为名放宽门禁）

1. **判据一字未动**：可达的 API 仍必须回 **401**；`5xx`/`404` 属"已应答但不健康"，
   **不重试**、立即失败（新增用例 `test_an_answering_but_wrong_status_is_never_retried` 钉住）。
2. **等待期间不打开任何入口**：等待发生在 5b（回环 backend 起来）之后、5d（开 LAN 入口）之前；
   5d 仍然**只在探针通过后才执行**，流量门禁的含义不变。
3. **没有给 `depends_on` 加 healthcheck 等待**：就绪责任放在探针侧，两个平台、两条车道行为一致，
   且对 `--no-build` 载入的既有镜像同样有效。
4. **没有做成无限等待**：60s 是上界，超时仍 FAIL-STOP。
5. **没有改 `release-reports` 目录名**，既有文档与报告路径**全部不变**。

#### 门禁（WSL 侧；跑前已 export `DATABASE_URL` / `SECRET_KEY` / `ADMIN_PASSWORD`）

| 门禁 | 修复前 | 修复后 |
|---|---|---|
| `pytest` | 238 passed / 23 skipped / 97 subtests | **244 passed / 23 skipped / 97 subtests** |
| `unittest discover` | 257 OK（21 skipped） | **263 OK（skipped=21）** |
| `ruff check app tests ../scripts` | All checks passed! | All checks passed! |
| `compileall app` | OK | OK |

新增用例（共 6 项，已用 `--collect-only -k` 确认被收集）：
`backend/tests/test_release_runner.py::RunnerDynamicTests::test_runner_hands_compose_an_absolute_reports_dir`（1 项，Q49）、
`backend/tests/test_release_check_gates.py::ReadyWaitTests`（5 项，Q50）。

#### ⚠️ 修复生效的前置条件：必须重新出包

`scripts/release_check.py` 被 `backend/Dockerfile:23` **COPY 进 backend 镜像**；release-check 容器执行的是
**镜像内**的那一份（`docker compose … run --rm --no-build release-check uv run python scripts/release_check.py`），
而 `release-check` 服务只挂载 `/reports`，**不挂载 `./scripts`**。实测当前已 load 的镜像：

```
$ docker run --rm --entrypoint sh exampracticesystem-backend:latest \
    -c "grep -n READY_WAIT_SECONDS /app/scripts/release_check.py || echo NOT_PRESENT_IN_IMAGE"
NOT_PRESENT_IN_IMAGE
```

⇒ **修复 1（宿主机脚本）立即生效；修复 2 必须重新导出并 `docker load` 包之后才能在容器内生效。**
因此 §7 记录的 `f21e2bd` 包**不得**用于 S3-4 成功分支取证，也**不得**作为 S3-1 的最终候选。

#### 缺陷 3

纯文档修正（§3 的命令改为 `bash scripts/release.sh --phase service`），**无代码改动**。

#### 修复后仍需完成

1. **重新导出不可变包**：工作树干净 → `./scripts/export-images.sh` → `docker compose down`（**不带 `-v`**）
   → `./scripts/verify_release_package.sh`。本机 `.env` 的 `ADMIN_PASSWORD` 已置为 `admin123`
   并实测登录 `POST /api/v1/users/login` 返回 **200**（探针需要当前有效的管理员密码）。
2. **在重出的包上跑通 S3-4 成功分支**（`bash scripts/release.sh --phase service`，探针期由宿主机记录
   LAN 黑窗与恢复），并把记录追加在本节之后。

> **上述两项均已于 2026-09-22 完成，记录见 §9。**

## 9. S3-4 成功分支复跑记录（2026-09-22，判定：通过）

**前置**：Q49/Q50 修复已提交（`4b49a99`），并按 §8.5 重新导出不可变包。

- 新包 manifest：`build_commit=4b49a99dc6846b657fa3f7c3717584ba0cc364af`、`worktree_dirty=false`、
  `production_candidate=true`、4 个 artifact SHA-256 全通过；两个镜像 ID 分别为
  `sha256:c2de9824…`（backend）与 `sha256:44980e12…`（frontend）。
- 包级演练：`[pkg-verify] PASSED in 10s: real backend+frontend tars -> load -> identity match -> run --pull never works end to end`
  （演练前 `docker compose down` **不带 `-v`**，`exampracticesystem_pgdata` 卷保留）。
- **容器内实测修复已生效**：`docker run --rm --entrypoint sh exampracticesystem-backend:latest -c "grep -n 'READY_WAIT_SECONDS = ' /app/scripts/release_check.py"`
  → `148:READY_WAIT_SECONDS = 60`（重出包前的旧镜像为 `NOT_PRESENT_IN_IMAGE`，见 §8.5）。

**命令**：`bash scripts/release.sh --phase service`（工作树干净，HEAD `4b49a99`）

**结论**：runner **退出码 0**，探针报告 `passed=true`，日志走到
`service probe passed - opening the LAN entry...` 并重建 backend（默认绑定）+ 启动 frontend，
LAN 入口被重新打开。

### 9.1 探针四步全部 ok（报告原文 `release-reports/release-service-20260922-211740.json`）

| 步骤 | 关键结果 | 耗时 |
|---|---|---|
| `api_reachable` | `http://backend:8000/api/v1/questions` → **401**（期望值），**`attempts: 3`** | 2.095s |
| `probe_login` | 管理员登录 **200**，`must_change_password=false` | 0.205s |
| `probe_identity` | `database=exam_system`、`revision=030`、`actual_build_commit` = `expected_build_commit` = `4b49a99…` | 0.062s |
| `probe_read_only` | `/users/me` 200 且 admin、`/banks` 200（有界）、`/about/health` healthy；**`write_requests: 0`** | 0.030s |

> ⭐ **`attempts: 3` 是 Q50 修复在生产路径上真正生效的直接证据**：探针前两次遇到传输层失败后重试，
> 第 3 次拿到 401 并按**原判据**通过。修复前同样的时序会直接 `FAIL-STOP`（对照见 §8.1）。

### 9.2 流量门禁四步顺序 —— 宿主机 `ss` 采样（0.2s，85 个样本，21:17:40–21:17:55）

```
21:17:40  0.0.0.0:8000 + 0.0.0.0:4074 (+[::]:4074)   <- 基线：LAN 全开
21:17:42  0.0.0.0:8000                                <- 5a 前端先停
21:17:43  (none)                                      <- backend 重建空窗
21:17:44  127.0.0.1:8000                              <- 5b 只绑回环，探针开始
21:17:52  (none)                                      <- 5d backend 以默认绑定重建
21:17:53  0.0.0.0:8000
21:17:55  0.0.0.0:4074 (+[::]:4074)                   <- 前端恢复，LAN 全开
```

### 9.3 探针期 LAN 不可达 —— 外部观察点（Windows 主机侧 curl，0.5s）

```
21:17:31..41  8000=200 4074=200      <- 基线
21:17:42      8000=200 4074=000      <- 5a 前端先黑（4074 先掉）
21:17:44      8000=000 4074=000      <- 双端口全不可达
21:17:49      8000=000 4074=000      <- 探针即在此期间执行
21:17:53      8000=000 4074=200      <- 切流：frontend 先回
21:18:01      8000=200 4074=200      <- LAN 完全恢复
```

- 双端口**连续不可达窗口约 17 秒**（21:17:44 → 21:18:01），完整覆盖探针执行期；
  该窗口内从外部直接访问 API 同样为 `000`。
- 观察窗口 21:17:31 → 21:19:29（190 个样本，约 2 分钟）：21:18:01 恢复后 8000/4074 持续 `200`、
  无一例回退，说明切流是**单向收敛**而非抖动。
- ⚠️ 如实记录一处**非缺陷**的时序细节：`21:17:53` 起 frontend 已可访问而 8000 仍为 `000`。
  这是 `docker compose up -d backend` 之后 backend 容器仍在做 `uv run` + 迁移、uvicorn 尚未绑定所致
  （即 Q50 描述的冷启动窗口）。此时探针**早已通过**、身份与只读检查均已完成，因此不违反
  「探针期不得开放任何入口」的门禁；前端静态资源可用而 API 短暂不可应答属预期行为。

### 9.4 判定

§3 S3-4 的三条判据逐条对照：

1. 探针期 LAN 不可达有实测记录 —— ✔（§9.2 + §9.3，外部观察点独立取证）
2. 失败分支零残留 —— ✔（§8.1 已取：退出码 1、`stop backend frontend`、db 保持 healthy、
   无 `--rm` 残留、日志不出现 `opening the LAN entry`）
3. 切流顺序与 `AGENTS.md`/`DEVELOPMENT.md` 钉住的顺序一致 —— ✔
   （21:17:42 停前端 → 21:17:44 回环 backend → 探针 → 21:17:52/53/55 恢复默认绑定与前端）

⇒ **S3-4（灰度与回滚，AC-R11-09-g）判定通过。**

### 9.5 证据位置与归档说明

| 证据 | 位置 |
|---|---|
| 探针报告（`passed=true` 原文） | `release-reports/release-service-20260922-211740.json` |
| 包级演练日志 | `/tmp/epcs-s34/drill-4b49a99.log` |
| 宿主机端口采样 | `/tmp/epcs-s34/s34b_sockets.log` |
| runner 完整日志 | `/tmp/epcs-s34/s34b_release.log` |
| 外部观察点日志 | `C:\Users\aster\AppData\Local\Temp\epcs-s34_win_C.log` |
| 旧包 manifest（对照用） | `/tmp/epcs-s34/manifest-f21e2bd.json` |

> **证据已归档（2026-09-22）**：上述现场文件（连同 §8.4 的首跑证据与全部可复现脚本）已从 `/tmp`
> 与 `%TEMP%` 抢救到持久目录
> **`~/acceptance-archive/exam-system/2026-09-22-S3-0-S3-4/`**，内含 `README.md`（逐文件说明、
> 对应提交、关键结论、签字前仍缺项）与 `repo-state.txt`（归档时刻的 git 与镜像状态快照），
> 总体积约 144 KB。该目录在仓库之外，不进入版本控制；**权威记录仍是本文件**。
> `release-reports/` 与 `migration_package/` 均为 gitignore 产物，不随仓库保留。
> 本节为**纯文档提交**，不改动任何代码/脚本，因此 `4b49a99` 导出的包继续有效
> （镜像内容只由代码决定，文档提交不影响）。
