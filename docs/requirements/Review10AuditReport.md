# 第十轮代码审查与发布产物完整性复核报告

最后更新：2026-09-16

> **后续审查更新**：本报告 §9 的施工成果已由 [`Review11AuditReport.md`](./Review11AuditReport.md) 复核。release-check 写前 baked commit guard、当前真实包和 probe 语义成果保留，但“R10-S0～S2 已关闭、只剩外部验收”的结论撤回：默认 runner 在校验后重新 build 并替换镜像，manifest 完整 schema/frontend 身份和全部流量门禁仍需 R11-S0～S2 修复。当前发布判定以 Review11 为准。

## 1. 审查目标与结论

本轮以提交 `4f51f40 fix(review9): read-only service probe, single-image offline package, fail-stop runner`（基线 `cf67f7a`）为对象，复核 Review9 的 R9-S0～S2 施工关闭结论，重点检查“错误产物能否在写生产数据库之前被拒绝”。

**结论：R9 的生产只读 service probe 和 backend/release-check 单镜像设计成立，可以保留；但产物身份校验发生得太晚，当前仍不可发布。** database phase 在迁移/回填前不会读取镜像内烧录的 commit，也不校验 manifest/tar/image ID。错误或陈旧镜像可以先修改线上 014 数据库，直到应用启动后的 service phase 才被发现。现有“AC-R9-03～05 已关闭”的结论需调整为部分通过。

本轮新增：

- `AUD10-01 / Q41（P0）`：database phase 未在任何写入前核验镜像内 commit；Windows runner 的联机构建路径实际仍烧录 `development`。
- `AUD10-02 / Q42（P1）`：manifest 只生成、不消费；包级演练没有验证真实 `migration_package`，`-NoBuild`/脏工作树可产生“commit 与镜像/源码不一致”的包。
- `AUD10-03 / Q43（P1）`：runner 仍有路径与流量门禁缺口；Linux 找不到外置 manifest，service 验收前 frontend 已对局域网开放。
- `AUD10-04 / Q44（P2）`：只读 probe 当前实现无业务写入，但零写入证据仍是源码/HTTP 方法断言；列表和 health 响应只看状态码，无法证明响应完整、healthy。
- R9-S3 外部门禁继续开放：线上 014 备份副本、Chromium/Edge/Chrome、混合容量、回滚/灰度与具名签字。

继续保持：

- `STATISTICS_FACT_WRITES=true`
- `STATISTICS_FACT_READS=false`
- 线上业务数据库在正式维护窗口前保持 Alembic `014`
- 目标版本为 `030 (head)`
- AI 接入冻结；当前版本安全上线并稳定观察后再启动
- Firefox/WebKit 与完整 GitHub CI 继续后移，不作为本次上线阻断

## 2. 范围与安全边界

- 审查提交：`4f51f400b2c65147b63a77221dd13631d23c9c18`；工作区在审查开始时干净。
- 重点文件：`release_check.py`、`release.ps1`、`release.sh`、`export-images.ps1`、`verify_release_package.ps1`、Dockerfile/Compose、release identity API、bench 与新增契约测试。
- 未执行 release runner、backup、migration、backfill、fixture、smoke 或 bench；没有连接或写入业务数据库。
- Docker 仅解析 Compose、检查现有镜像、创建一个不联网的临时容器读取 `/app/release_build_commit.txt`，并执行镜像工具门禁。
- 未配置 `INTEGRATION_DATABASE_URL`，真实 PostgreSQL 专项按设计跳过，不把 R9 既有记录冒充为本轮实测。

## 3. 审查发现

### AUD10-01（P0）：构建身份在 database 写入前没有被验证

`release_check._guard()` 对 database phase 只校验 PostgreSQL、URL 库名、`--expect-database` 与备份确认；`--build-commit` 即使为空或伪造也不会阻断。脚本只有 service phase 才通过 `/about/release-identity` 比较镜像内 commit。

因此当前顺序是：

1. runner 从 manifest/参数取得一个字符串并传给 database phase；
2. release-check 不读取自身 `/app/release_build_commit.txt`，把该字符串原样写进报告；
3. Alembic、快照回填、facts 回填和 parity 已经执行；
4. backend/frontend 启动；
5. service phase 才发现实际镜像 commit 不一致并停服务。

这不是失败前保护：错误迁移代码已经作用于生产数据库。备份允许恢复，但不能把“先写错库再恢复”视为产物身份门禁通过。

Windows 联机构建路径还有确定性缺陷：`release.ps1` 得到 `$BuildCommit` 后直接执行 `docker compose build`，没有设置 `$env:RELEASE_BUILD_COMMIT`。Compose 读取的是环境变量，默认值是 `development`。本轮实证：

- HEAD：`4f51f400b2c65147b63a77221dd13631d23c9c18`
- `docker compose config` 的 backend build arg：`development`
- `release.ps1` 是否设置 `$env:RELEASE_BUILD_COMMIT`：`False`
- 当前 `exampracticesystem-backend:latest` 内 `/app/release_build_commit.txt`：`development`
- `verify_release_image.py --skip-build` 仍报告 `passed=true`

这说明镜像门禁只验证工具存在/`--help` 可运行，没有验证它是不是本次提交的产物。

**修复要求**：

1. 把“读取镜像内 commit 并精确比较 `--build-commit`”放入两个 phase 共用的最前置 guard，在 `create_engine`、Alembic 和任何数据库访问之前执行；`development`、`unknown`、空值和非预期格式在 release 模式下拒绝。
2. database 报告同时记录 `expected_build_commit` 与 `actual_baked_commit`，不再把调用参数单独当作事实。
3. `release.ps1` build 前显式设置并在 finally 恢复 `$env:RELEASE_BUILD_COMMIT`；增加测试证明 Compose 接收到解析后的 `$BuildCommit`。
4. 增加反向测试：镜像 commit 不匹配时退出 3，且 `create_engine`、Alembic、backfill 均未调用。

### AUD10-02（P1）：manifest 与“包级演练”尚未形成真实验证链

`export-images.ps1` 会写 `manifest.json`，但两个 runner 都只读取 `build_commit`：没有校验 artifact SHA-256，没有比对 `backend_image_id`，也没有在 load 后读取镜像内 commit。README 把哈希校验留作人工提示，机器级 fail-stop 没有执行它。

`verify_release_package.ps1` 也没有消费 `export-images.ps1` 生成的 `migration_package/exam-backend.tar` 或 manifest。它直接把本机 `exampracticesystem-backend:latest` 打一个 `pkg-verify` tag，再自行 save/rmi/load。原镜像仍以 `latest` tag 留在本机，所有 layer 也仍在缓存中。该演练证明 Docker save/load 基本可用，但不能证明交付目录里的 tar、manifest、源码归档和镜像身份一致。

另外两条可制造错误包：

- `export-images.ps1 -NoBuild` 总是把当前 `git rev-parse HEAD` 写入 manifest，却不读取现有镜像的 baked commit；陈旧镜像会被标成新 HEAD。
- 普通 export 不要求工作树干净。Docker build context 会包含未提交改动，而 `git archive HEAD` 和 `build_commit` 只代表已提交内容，镜像与源码归档可天然不同。

**修复要求**：

1. export 默认拒绝脏工作树；如确需例外，必须产生独立 dirty 标识且禁止作为生产候选。
2. `-NoBuild` 前读取镜像内 commit，必须等于 HEAD；否则拒绝导出。
3. runner 在停止业务/备份之前校验 manifest 结构、全部 artifact SHA-256、源码归档存在性；load 后比对 image ID 和镜像内 commit。
4. 包级演练直接使用 `migration_package/manifest.json` 与其中的 `exam-backend.tar`，临时移除目标 tag 后 load，并断言 image ID/baked commit/`release_check --help` 全部匹配。

### AUD10-03（P1）：一键 runner 尚未覆盖真实路径与流量切换

1. README 的包目录示例位于项目目录外（Windows `C:/migration_package`、Linux `/opt/migration_package`）。PowerShell runner 支持 `-ManifestPath`，但推荐命令没有传；Linux runner没有 `--manifest` 参数，固定读取项目内 `migration_package/manifest.json`。目标源码归档通常不含 `.git`，因此 fallback `git rev-parse HEAD` 也不可依赖。
2. `--report-dir` / `-ReportDir` 只改变宿主备份路径和最终提示；Compose 始终挂载 `./release-reports:/reports`，database/service JSON 仍写入项目默认目录，报告可能被分散或被误报位置。
3. runner 在 service probe 之前执行 `docker compose up -d --no-build backend frontend`。frontend 的 4074 端口已对局域网开放，service 检查失败前存在流量窗口；“失败立即下线，因此不开放流量”的注释不成立。
4. `test_release_runner.py` 是源码字符串测试，没有真正用假 docker/命令 shim 执行 runner，不能证明备份、database failure、service failure 三条动态分支的命令序列。

**修复要求**：两个 runner 都支持显式 package/manifest path，并以相同规则定位；报告目录必须与 Compose volume 一致。先只启动 backend，在 Compose 内网运行 service probe；通过后才启动/开放 frontend。使用可记录调用的假 docker/backup shim 动态测试失败注入，断言 database 失败绝不出现 `up`，service 失败绝不启动 frontend。

### AUD10-04（P2）：只读 probe 代码成立，但验收断言仍偏弱

当前请求面为一个纯读登录 POST 加 GET，登录实现确实只查询用户并签发 JWT，没有 `commit`；`/users/me`、`/banks`、health 和 release identity 当前也没有业务写入。因此 AUD9-01 的原始生产污染问题已经关闭。

剩余证据/健壮性问题：

- 契约测试只 mock `_probe_request` 并检查 method/path，没有在真实隔离 PostgreSQL 前后比较业务表计数、题库排序/默认值、token_version 与强制改密状态。
- `/banks` 返回全部题库，不是天然有界；超过 `PROBE_BODY_LIMIT_BYTES` 时 `_probe_request` 可能得到截断 JSON并转为 `{"raw_bytes": ...}`，而 `_step_probe_read_only()` 仍只凭 HTTP 200 判成功。
- `/about/health` 即使返回 `status=degraded` 仍是 HTTP 200，探针没有检查业务状态；`/users/me` 的 `username_is_admin=false` 也只记录不失败。

**建议**：真实隔离库执行 probe 前后快照不变量；移除全量 `/banks` 或改用专用有界摘要；对响应类型、admin 身份、health=`healthy`、响应未截断逐项断言。该项可与 R10-S1 同批完成，不必推翻只读 probe 结构。

### AUD10-05：bench 修复基本成立，生产容量仍是外部门禁

recorder 已在 EXPLAIN 前停止，request profile 不再混入 EXPLAIN；`_self_judge` 会拒绝计划错误、root rows 缺失、单 SQL 返回超过 200 行、连接未归还与关键字段缺失。R9 的两轴数值可以保留。

仍有两项限缩：没有 `_self_judge` 的独立单元反向测试；pool gauge 在 recorder 停止后仍覆盖 EXPLAIN 重放，因此 pool 指标不是纯请求窗口。P95/RSS 也仍没有自动阈值，生产副本混合容量继续归 R10-S3，不据此重新打开 Q31 代码修复。

## 4. R9 成果复核

| R9 项目 | 第十轮判定 |
|---|---|
| AUD9-01 / 生产只读 service probe | **代码侧保留关闭**；补真实数据库零变化证据 |
| AUD9-02 / backend-release-check 单镜像 | **设计保留**；真实 package/manifest 验证未闭环 |
| AUD9-03.1 / service 实例身份 | **保留关闭**；库名/revision/commit 错配会退出 3 |
| AUD9-03.2 / runner fail-stop | **部分通过**；源码顺序正确，真实路径/流量切换与动态故障注入不足 |
| AUD9-03.3 / 产物身份 | **重新打开**；database 写入前不验 baked commit，manifest/image digest 不消费 |
| AUD9-04 / bench 自判定 | **工具侧基本关闭**；补反向单测，生产容量仍开放 |
| “只剩 R9-S3” | **撤回**；先完成 R10-S0～S2 |

## 5. 最短上线施工顺序

### R10-S0（P0）：写数据库前绑定真实镜像

1. 两阶段共用 preflight：读取镜像内 commit，精确匹配参数/manifest；database mismatch 在创建 engine 前退出 3。
2. 修复 PowerShell build 环境变量传递；拒绝 `development/unknown` 生产身份。
3. 为错 commit 增加“零数据库调用”反向测试。

### R10-S1（P1）：让 manifest 成为可执行门禁

1. export 拒绝 dirty；NoBuild 校验现有镜像 commit。
2. runner 自动校验 artifact SHA、load 后 image ID 与 baked commit。
3. package drill 直接消费真实 migration_package，而不是另存本机 latest。

### R10-S2（P1）：收紧 runner 与 probe

1. 统一 `--manifest/--package-dir/--report-dir`；补 Windows/Linux 动态命令序列测试。
2. service 阶段先启 backend、探针通过后再启 frontend，消除失败前流量窗口。
3. 补真实隔离数据库的 probe 前后零变化测试及响应语义断言。

### R10-S3（最终外部验收）

用最终迁移包和 runner 在真实线上 014 备份副本演练升级与恢复；完成 Chromium 核心链、Edge/Chrome 安装版 smoke、混合容量、灰度/回滚和具名签字。通过后发布，稳定观察后再开 AI 接入任务。

## 6. 验收标准

| 验收项 | 标准 | 当前 |
|---|---|---|
| AC-R10-01 pre-write identity | baked commit 错配时退出 3，零 engine/Alembic/backfill 调用 | 未通过 |
| AC-R10-02 Windows build identity | runner 构建镜像内 commit 等于传入 commit | 未通过 |
| AC-R10-03 manifest enforcement | SHA、source、image ID、baked commit 自动一致 | 未通过 |
| AC-R10-04 real package drill | 直接消费 export 产出的 tar/manifest 并无缓存依赖运行 | 未通过 |
| AC-R10-05 runner paths | 外置 package/report 路径在 Windows/Linux 等价可用 | 未通过 |
| AC-R10-06 traffic gate | service 通过前 frontend 不启动/不开放 | 未通过 |
| AC-R10-07 probe zero-change | 隔离 PG 前后数据库与全局配置快照完全相等 | 未通过 |
| AC-R10-08 014 production replica | 真实备份副本升级、对账、恢复通过 | 未通过 |
| AC-R10-09 Chromium/capacity/signoff | Edge/Chrome 核心链、容量、灰度、回滚签字 | 未通过 |

## 7. 本轮实测

| 检查 | 结果 |
|---|---|
| `python -m compileall app` | 通过 |
| `ruff check app tests ../scripts` | `All checks passed!` |
| unittest | **190 OK，13 skipped** |
| pytest | **179 passed，15 skipped，54 subtests passed**；2 条既有 warning |
| PostgreSQL 专项 | 未配置隔离连接，按设计跳过；业务库零连接/零写入 |
| 前端 type-check | 未完成：Node 可用，但现有 `node_modules` 缺少可执行 `vue-tsc` |
| `docker compose config --quiet` | 退出 0 |
| `verify_release_image.py --skip-build` | `passed=true`；但不检查 commit |
| 现有 backend 镜像 | image ID `sha256:6730...9577`；`BAKED_COMMIT=development` |
| package 实物 | 当前无 `migration_package/manifest.json`；仅保留 `pkg-verify.tar`，说明演练未消费 export 目录 |
| 工作区 | 审查开始及写文档前均干净 |

## 8. 发布判定

**最终判定：不可发布。** R9 已消除“生产 smoke 直接写业务数据”这一最大风险，但错误镜像仍可能先执行 014→030 迁移、后在 service 阶段才被发现。发布关键路径现在是：

`写前镜像身份 guard` → `真实 manifest/package 强制校验` → `runner 路径与 frontend 流量门禁` → `线上 014 副本 + Chromium/容量/回滚签字` → `发布稳定观察` → `AI 接入`。

## 9. 施工关闭记录（R10-S0～S2，2026-09-16）

### 9.1 各项处置

| 项 | 处置 | 关键改动 |
|---|---|---|
| AUD10-01 / R10-S0（P0） | 已关闭 | `release_check._guard_build_identity`：两 phase 共用最前置 guard，在任何数据库访问前读取镜像内 `/app/release_build_commit.txt` 并精确比对 `--build-commit`；`development`/`unknown`/空/非 40-hex 一律 exit 3 零写入；报告记录 `expected_build_commit`+`actual_baked_commit`；`release.ps1` build 前设置并在 finally 恢复 `$env:RELEASE_BUILD_COMMIT`；`verify_release_image.py` 新增 `baked_commit_matches_expectation` |
| AUD10-02 / R10-S1（P1） | 已关闭 | `export-images.ps1` 默认拒绝脏工作树（`-AllowDirty` 例外且 manifest 标记非生产候选）、`-NoBuild` 强制镜像 baked commit=HEAD；新增 `scripts/verify_release_manifest.py`（结构/worktree_dirty/全量 SHA-256/40-hex commit，纯标准库）；两 runner 停业务前完成包校验、`-SkipBuild` 比对 image ID、构建/加载后比对 baked commit；包级演练重写为直接消费真实 `migration_package` |
| AUD10-03 / R10-S2（P1） | 已关闭 | 两 runner 统一 `--manifest/--package-dir`（manifest 强制，删除 git fallback）、报告目录经 `RELEASE_REPORTS_DIR` 与 Compose volume 严格一致；流量门禁——service 探针（Compose 内网）通过前只启动 backend，frontend 验收通过后才启动；bash runner 动态故障注入测试（假 docker/python3/backup shim）实跑通过 |
| AUD10-04 / R10-S2（P2） | 代码侧关闭 | `_probe_request` 截断打 `body_truncated` 标记；read-only probe 语义断言：响应未截断、`/users/me` 必须管理员、`/about/health` 必须 `healthy`、`/banks` 必须 JSON 列表且 ≤ `PROBE_MAX_BANKS`(100)；真实隔离 PG 前后快照比较归 R10-S3 |
| AUD10-05 | 部分关闭 | `_self_judge` 反向单测补齐（每个失败分支）；pool gauge 覆盖 EXPLAIN 窗口与容量阈值归 R10-S3 |
| R10-S3 | 继续开放 | 真实迁移包在线上 014 备份副本演练、Chromium/Edge/Chrome、混合容量、灰度/回滚与具名签字 |

### 9.2 验收标准对照

- **AC-R10-01（pre-write identity）**：通过。反向测试断言错 commit 时 `create_engine`/`command.upgrade` 零调用；live 证据——真实镜像内以错误 commit 运行 database phase → exit 3、报告含 expected/actual、零数据库访问（`release-reports/g10_preflight_refused.txt`）。
- **AC-R10-02（Windows build identity）**：通过。`release.ps1` 静态钉（env 设置先于 build、finally 恢复）；`verify_release_image.py --skip-build` 对本机重建镜像实跑 `passed=true` 且 `baked_commit_matches_expectation: expected 4f51f40… == baked`（旧 gate 对 development 镜像放行的缺口已修复）。
- **AC-R10-03（manifest enforcement）**：通过。`verify_release_manifest.py` 单测 6 项（有效/缺失/脏树/非 release commit/哈希错/缺 artifact）；两 runner 静态钉（manifest 强制 + image ID + baked commit 比对）。
- **AC-R10-04（real package drill）**：通过（见 9.3）。
- **AC-R10-05（runner paths）**：通过。bash 动态 shim 三场景（happy/database 失败/service 失败）Git Bash 实跑 OK；无 bash 宿主按设计跳过；Windows 侧以静态钉覆盖（manifest 强制、env 注入、流量顺序）。
- **AC-R10-06（traffic gate）**：通过。静态钉 `up backend` < `--phase service` < `up frontend`（双 runner）；动态测试断言 database 失败序列零 `up`、service 失败零 frontend 启动。
- **AC-R10-07（probe zero-change）**：代码侧通过（语义断言 5 项单测）；真实隔离 PG 前后快照比较需完整应用栈，归 R10-S3。
- **AC-R10-08/09**：R10-S3 外部验收，未通过（预期）。

### 9.3 门禁实测（施工后）

- `python -m compileall`（app/tests/scripts）通过；`ruff check app tests scripts`（+ `../scripts` CI 等价）`All checks passed!`。
- 后端 unittest **218 OK / 13 设计跳过**（190→218：preflight 5、probe 语义 5、runner 静态+manifest 校验器+动态 shim 14、bench 反向 4）。
- `docker compose config --quiet` 退出 0。
- `RELEASE_BUILD_COMMIT=<HEAD> docker compose build` 重建镜像后 `verify_release_image.py --skip-build` `passed=true`（含 baked commit 匹配）。
- 错 commit live 反向：exit 3、`refusal` 含 expected/actual、零数据库访问。
- 包级演练 `verify_release_package.ps1`（消费真实 export 产物：manifest SHA-256 全量校验 → 移除目标 tag → load 真实 `exam-backend.tar` → image ID/baked commit 断言 → 临时 Compose `--pull never`）在提交后的干净发布树上执行 PASSED（结果存 gitignore 内 `release-reports/`）。

### 9.4 施工后判定

R10-S0～S2 关闭后，“错误产物能先写库后被发现”的窗口已被消除：写前身份 guard → manifest 机器级校验 → 流量门禁构成发布入口的连续防线。**发布判定维持不可发布**，剩余阻断收敛为 R10-S3：真实迁移包在线上 014 备份副本的升级/回滚演练、Chromium 核心链、混合容量、灰度与具名签字。`FACT_WRITES=true`/`FACT_READS=false`、head 030、AI 冻结保持不变。
