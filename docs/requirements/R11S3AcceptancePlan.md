# R11-S3 外部验收执行计划

最后更新：2026-09-21

> 本计划只安排 `Review11AuditReport.md` §5 定义的 **R11-S3（唯一剩余阻断）**。
> 代码侧 R11-S0～S2 已关闭，执行期间不得改变已冻结项：
> `STATISTICS_FACT_WRITES=true`、`STATISTICS_FACT_READS=false`、线上库停留 Alembic `014`、
> 目标 `030 (head)`、AI 接入冻结。全部通过并稳定观察后，才启动 AI 接入。

## 1. 阻断分解与本机可完成度

| # | 阻断项 | 定义 | 能否在 WSL/本机完成 | 外部依赖 |
|---|---|---|---|---|
| 1 | 线上 014 备份副本演练 | 用最终不可变包在真实线上 014 备份副本上演练升级与恢复 | 部分（需副本） | **线上 014 的备份文件** |
| 2 | Chromium 核心链 | 发布候选上跑真实浏览器核心业务链 | 是（需先补用例） | 无 |
| 3 | Edge/Chrome 安装版 smoke | 真实安装版浏览器冒烟 | 部分 | Windows 侧安装版浏览器 |
| 4 | 混合容量 | 几十人并发：连接池 / RSS / P95-P99 / worker 积压恢复 | 部分（需隔离库 + 候选包） | 数据规模基线 |
| 5 | 灰度/回滚 | 分阶段切流与回滚演练 | 是 | 无 |
| 6 | 具名签字 | 验收人签署 | 否 | **人工** |

**产物盘点（2026-09-22 核查）**：发布链的脚本与工具齐备，但证据产物处于**零起点** ——
`migration_package/`、`release-reports/`、`backup_*.sql` 与历史 `.tar` 在 WSL 侧和 Windows 旧快照侧
**都不存在**（均为 gitignore 产物，未随仓库保留）。`Review11AuditReport.md` §9.3 记录的包级演练
PASSED 与零变化演练 PASS 属于当时的临时产物。因此 S3-0～S3-5 的证据**全部需要重新生成**，
不存在"复用上次包"的捷径。
另注：manifest 要求 `worktree_dirty=false`，**导出前工作树必须干净**（含文档改动一并提交）。

## 2. 必须先解决的三个工程缺口

| 缺口 | 影响 | 建议 |
|---|---|---|
| `export-images.ps1` 与 `verify_release_package.ps1` **只有 PowerShell 实现**（Linux 侧只有 `release.sh`/`backup.sh`/`restore.sh`/`verify_probe_zero_change.sh`） | "生成最终不可变包"和"包级演练"这两个关键环节在 WSL 里做不了，主开发环境与发布链分裂 | 短期继续在 Windows 侧打包（已验证路径）；中期补 bash 实现，或在 WSL 安装 pwsh 让 `.ps1` 可跑 |
| `frontend/e2e/` 只有 `smoke.spec.ts`（Q27） | 阻断项 2 没有对应用例，`smoke.spec.ts` 只能证明页面可达 | 补核心业务链 e2e：登录 → 题库管理 → 组卷 → 考试 → 交卷 → 看板/错题本 |
| 没有线上 014 备份副本 | 阻断项 1、4 无法启动 | 由运维提供备份文件、线上 schema 确认（`alembic_version=014`）与耗时基线 |

## 3. 分阶段执行

### S3-0 候选冻结与包生成

前置：工作树完全干净（`git status` 无输出）。

1. 在干净发布树上构建并导出：Windows 侧执行 `scripts/export-images.ps1`。
2. 校验：`python scripts/verify_release_manifest.py migration_package/manifest.json`。
3. 包级演练：`scripts/verify_release_package.ps1`（实际 `docker load` backend + frontend 两份真实 tar）。

产出：`migration_package/`（4 个 artifact + `manifest.json`）、演练日志。
判据：`schema_version=1`、`worktree_dirty=false`、`production_candidate=true`、四个 artifact SHA-256 全通过、包级演练 PASSED。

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

1. 正常切流：`./scripts/release.sh --phase service`，探针期间从**另一台机器**确认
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
- **不得**：为通过验收而放宽 `verify_release_manifest.py` 的 Schema 判定、恢复任何 build 路径、
  或在未演练的情况下直接对线上 014 执行迁移。
- 017/018 迁移不支持安全 downgrade ⇒ 生产回滚**只能**依赖已演练的备份恢复。
- 容量数值只认**候选包 + 隔离副本**上的结果；本机开发态的既有数字仅作参考，不用于签字。
- 若线上备份不可得，S3-1/S3-3 无法完成 ⇒ 维持不可发布，不得降级判定。
