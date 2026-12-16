# 第十一轮代码审查与发布链不可变性复核报告

最后更新：2026-09-16

> **2026-12-16 放行更新**：真实环境已上线最新迁移包 `build_commit=5a5e7d2`（046），真实环境测试通过（负责人确认）；
> R11-S3 按真实环境测试闭环，批准 `feature/ai-foundation` 合入 `main`。本文历史“不可发布/冻结”结论为当时状态。

## 1. 审查目标与结论

本轮以提交 `2de338e fix(review10): pre-write image identity guard, enforced manifest, traffic gate`（基线 `4f51f40`）为对象，复核 Review10 的 R10-S0～S2 施工关闭结论，重点检查“被验证的产物是否就是最终执行 014→030 迁移的产物”。

**结论：R10 的 release-check 写前 baked commit guard、当前真实迁移包、只读 probe 语义断言和 bash 失败分支均可以保留；但默认非 SkipBuild 路径会在完成身份校验后重新构建并替换已验证镜像，产物不可变链仍存在 P0 缺口，当前不可发布。**

本轮新增：

- `AUD11-01 / Q45（P0）`：两个 runner 都先验证旧镜像，随后在默认非 SkipBuild 路径用目标机当前源码重新构建；构建后不再比对 manifest image ID。不同源码可被烧录同一个 manifest commit，并通过 release-check 写前 guard。
- `AUD11-02 / Q46（P1）`：manifest 校验只验证“列出来的文件”，不强制完整交付物集合、production candidate、backend image ID/引用；`-NoArchive` 仍可产生生产候选，`-NoBuild` 只绑定 backend，无法拒绝陈旧 frontend。
- `AUD11-03 / Q47（P1）`：流量门禁只延迟 frontend 启动；backend 的宿主机 8000 端口仍在探针前开放，单独 `--phase service` 也不会先停止可能已在运行的 frontend。
- `AUD11-04 / Q48（P2）`：动态故障注入只覆盖 bash 且固定走 `--skip-build`；PowerShell 使用另一套内联 manifest 校验，默认 build 分支与 Windows 失败传播仍只有字符串静态断言。
- R10-S3 外部门禁继续开放：线上 014 备份副本、Chromium/Edge/Chrome、混合容量、恢复/灰度和具名签字。

继续保持：

- `STATISTICS_FACT_WRITES=true`
- `STATISTICS_FACT_READS=false`
- 线上业务数据库在正式维护窗口前保持 Alembic `014`
- 目标版本为 `030 (head)`
- AI 接入冻结；当前版本安全上线并稳定观察后再启动
- Firefox/WebKit 与完整 GitHub CI 继续后移，不作为本次上线阻断

## 2. 范围与安全边界

- 审查提交：`2de338ef5a6f0d38d5c4169530b92e5163426a33`；工作区在审查开始时干净。
- 重点文件：`release_check.py`、`verify_release_manifest.py`、`verify_release_image.py`、`export-images.ps1`、Windows/Linux runner、真实 migration package、Compose 端口、发布契约测试及 Review10 关闭记录。
- 未执行 release runner、backup、migration、backfill、fixture、smoke 或 bench；没有连接或写入业务数据库。
- Docker 仅用于只读镜像门禁：当前 backend 镜像的 baked commit、发布工具存在性和 `release_check --help`。
- 未配置 `INTEGRATION_DATABASE_URL`，真实 PostgreSQL 专项按设计跳过；不把此前隔离库结果冒充为本轮实测。

## 3. 审查发现

### AUD11-01（P0）：默认 build 在校验后替换镜像，写前身份可被同值重标

两个 runner 的实际顺序都是：

1. 从 manifest 读取 `build_commit`；
2. 检查当前 `exampracticesystem-backend:<tag>` 存在，并读取其 baked commit；
3. 仅在 SkipBuild 路径比较当前 image ID 与 manifest；
4. 停止服务并备份；
5. 默认路径执行 `docker compose build`，用目标机当前工作树重新构建并覆盖同一 tag；
6. 不再比较新镜像的 image ID，直接运行 database phase。

`release_check._guard_build_identity()` 能证明“镜像里的字符串等于参数”，却不能证明“镜像内容属于这个 commit”。runner 会把 manifest commit 主动作为 build arg 烧进目标机当前源码；若源码未正确解包、被本地改动或与 package source archive 不一致，错误内容仍携带正确 commit。database phase 随后会把它视为已验证镜像并执行 Alembic/回填。

当前动态 runner 测试固定调用 `--skip-build`，没有覆盖这一默认分支；静态测试只证明环境变量设置发生在 build 之前，没有断言 build 之后重新验证 image ID/digest。

**修复要求**：生产发布入口应只接受已导出并演练过的不可变镜像，强制 SkipBuild/`--pull never`，禁止在目标机重建。若保留开发用 build 模式，必须明确标记为非生产，并在 build 后重新验证内容来源与产物身份，不能仅比较自报 commit。

### AUD11-02（P1）：manifest 是“列出项哈希表”，不是完整发布 Schema

`verify_release_manifest.py` 只要求 `artifacts` 是非空字典，然后校验其中列出的路径与哈希；它没有要求以下生产必需项：

- `exam-system-source.tar`
- `exam-backend.tar`
- `exam-frontend.tar`
- `postgres-16-alpine.tar`
- 非空且格式正确的 `backend_image_id` / `backend_image`
- `production_candidate=true`

其 docstring 声称 source archive 必须存在，但实现没有对应断言。现有“有效 manifest”单测也只放 backend/source 两个假文件；动态 bash 测试甚至使用空 `backend_image_id` 并正常通过。PowerShell runner 没有调用共享校验器，而是重复实现更宽松的内联逻辑，空 artifact 集合也可能继续执行。

另外，`export-images.ps1 -NoArchive` 在工作树干净时仍写 `production_candidate=true`；`-NoBuild` 只读取 backend baked commit，不验证 frontend 对应 HEAD。一个当前 backend 加陈旧 frontend 的组合仍可被打包、哈希并通过现有门禁。真实包级演练也只 load/运行 backend，没有证明 frontend tar 的构建身份。

本轮磁盘上的真实 `migration_package` 恰好包含四个预期 artifact，哈希校验通过；本发现针对门禁可接受不完整或拼装包的能力，不表示当前这份包已经损坏。

**修复要求**：定义版本化 manifest schema 与固定 required artifacts；拒绝额外路径穿越、缺字段、空/非法 image ID、`production_candidate != true`。backend/frontend 都记录 image ID 和 build commit；生产包禁止 NoArchive，NoBuild 必须验证两个应用镜像；Windows/Linux/package drill 共用同一校验器并覆盖全部应用镜像。

### AUD11-03（P1）：探针前仍可能存在真实业务流量

R10 已把 `up backend frontend` 拆为 backend → probe → frontend，这能关闭 4074 的首次启动窗口，但尚有两条旁路：

1. Compose 的 backend 仍发布 `${BACKEND_PORT:-8000}:8000` 到宿主机。启动 backend 后、service probe 通过前，局域网客户端可直接访问 API 并产生业务读写。
2. runner 支持单独 `--phase service` / `-Phase service`，该分支不会先停止 frontend。若 frontend 原本已运行，它在整个探针期间继续开放；“frontend 从未启动”的断言只对刚走过 database phase 的理想初始状态成立。

现有测试只搜索 `up backend < probe < up frontend`，fake docker 也没有“frontend 初始已运行”状态，因而无法发现这两条路径。

**修复要求**：生产 service 验收使用不发布宿主端口的 backend override，或至少只绑定 `127.0.0.1`；正式切流前再开放 API/前端。进入 service 分支时无条件停止 frontend，并增加“初始 frontend 已运行”和“直接访问 8000 不可达”的动态验收。

### AUD11-04（P2）：主力 Windows runner 仍缺动态失败注入

新增动态测试确实执行了真实 bash runner，并覆盖 happy/database failure/service failure；该成果可保留。但 PowerShell runner 只有源码字符串检查，没有使用 fake docker/backup 执行真实脚本。与此同时 Windows 路径没有复用 `verify_release_manifest.py`，已经出现与 bash 校验规则漂移的事实。

**建议**：把 manifest 判定收敛为单一跨平台程序；为 `release.ps1` 增加可注入命令适配器或独立 PowerShell 测试，至少动态覆盖 manifest 失败、backup 失败、database 失败、service 失败、已有 frontend、build 后身份错配。

### AUD11-05：R10 可保留成果

- `_guard_build_identity` 确实先于 `_guard`、`create_engine` 和 HTTP probe 执行；错 baked commit 的零数据库调用单测成立。
- 当前真实 backend 镜像的 baked commit 等于 HEAD，镜像发布工具存在且 `release_check --help` 可运行。
- 当前真实 migration package 的四个 artifact SHA-256 全部匹配 manifest。
- probe 已从只看 HTTP 状态码提升到管理员、未截断、bank 上界和 `health=healthy` 语义断言。
- bench `_self_judge` 反向单测成立；Q31 不据此重新打开。

## 4. Review10 关闭结论复核

| Review10 项目 | 第十一轮判定 |
|---|---|
| AUD10-01 / release-check 写前 guard | **代码本体保留关闭**；默认 runner build 可重标不同内容，产物链由 Q45 重新打开 |
| AUD10-02 / manifest enforcement | **部分通过**；当前包有效，但 schema/required artifacts/frontend 身份不完整，转 Q46 |
| AUD10-03 / runner 路径与流量 | **部分通过**；路径和报告卷修复保留，8000 与 service-only 初始状态转 Q47 |
| AUD10-04 / probe 语义 | **代码侧保留关闭**；真实 PG 零变化仍属外部验收 |
| AUD10-05 / bench 反向单测 | **保留关闭**；生产容量继续开放 |
| “只剩 R10-S3” | **撤回**；先完成 R11-S0～S2 |

## 5. 最短上线施工顺序

### R11-S0（P0）：生产车道禁止目标机重建

1. 正式 runner 强制使用 manifest 对应已 load 镜像，校验 image ID 与 baked commit 后只运行 `--no-build --pull never`。
2. 把在线 build 移出生产 runner，另设开发命令；若暂时保留，build 后必须重新验证且不得直接进入 database phase。
3. 补默认分支反向测试：构建结果与 manifest image ID 不同，database 命令必须零调用。

### R11-S1（P1）：收紧 manifest 与全部应用镜像

1. required artifacts/schema/production candidate/path 安全/非空 image identity 全部强制。
2. backend 与 frontend 都绑定 build commit 和 image ID；NoArchive 不得生成生产候选，NoBuild 验证两个应用镜像。
3. Windows/Linux/package drill 共用验证器；演练 load 并检查 backend/frontend 两份真实 tar。

### R11-S2（P1/P2）：真正关闭流量并补 Windows 动态测试

1. service 分支先确保 frontend 已停止；探针 backend 不对局域网发布 8000。
2. PowerShell 动态故障注入覆盖与 bash 等价的命令序列和初始状态。
3. 补真实隔离 PostgreSQL probe 前后零变化证据。

### R11-S3（最终外部验收）

使用最终不可变包在真实线上 014 备份副本演练升级与恢复；完成 Chromium 核心链、Edge/Chrome 安装版 smoke、混合容量、灰度/回滚和具名签字。通过后发布，稳定观察后再启动 AI 接入。

## 6. 验收标准

| 验收项 | 标准 | 当前 |
|---|---|---|
| AC-R11-01 immutable production image | 生产 runner 无 build；只运行 manifest image ID 对应镜像 | 未通过 |
| AC-R11-02 post-build refusal | 任一开发 build 结果身份不符时 database 零调用 | 未通过 |
| AC-R11-03 manifest schema | required artifacts、candidate、路径、image 字段严格校验 | 未通过 |
| AC-R11-04 frontend identity | frontend tar 的 commit/image ID 可验证且 drill 实际消费 | 未通过 |
| AC-R11-05 cross-platform validator | Windows/Linux/package drill 使用同一判定 | 未通过 |
| AC-R11-06 closed traffic | 探针前 frontend 停止且宿主/LAN 不可访问 backend API | 未通过 |
| AC-R11-07 PowerShell dynamic lanes | Windows happy/failure/已有 frontend 分支真实执行 | 未通过 |
| AC-R11-08 probe zero-change | 隔离 PG 前后业务数据与全局配置快照完全相等 | 未通过 |
| AC-R11-09 final release | 014 副本、浏览器、容量、恢复/灰度与签字通过 | 未通过 |

## 7. 本轮实测

| 检查 | 结果 |
|---|---|
| `python -m compileall app tests ../scripts` | 通过 |
| `ruff check app tests ../scripts` | `All checks passed!` |
| unittest | **218 OK，13 skipped** |
| pytest | **207 passed，15 skipped，73 subtests passed**；2 条既有 warning |
| `docker compose config --quiet` | 退出 0；仅 Docker config 权限 warning |
| 当前真实 manifest | 四个 artifact SHA-256 全部通过，commit=`2de338e...` |
| 当前 backend 镜像门禁 | `passed=true`；baked commit 精确等于 `2de338e...` |
| 前端 type-check / Vitest | 未完成：现有 `node_modules` 缺 `vue-tsc` / `vitest` 可执行文件 |
| PostgreSQL 专项 | 未配置隔离连接，按设计跳过；业务数据库零连接/零写入 |
| 工作区 | 审查开始及生成文档前干净 |

## 8. 发布判定

**最终判定：不可发布。** 当前真实 package 和 backend 镜像本身看起来一致，但生产默认 runner 仍能在校验后把它替换成目标机重建镜像，并用相同 commit 字符串通过写前 guard。最短关键路径为：

`生产禁 build、只认已验 image ID` → `严格 manifest + backend/frontend 双身份` → `关闭 8000/已有 frontend 流量窗口 + Windows 动态测试` → `线上 014 副本与浏览器/容量/恢复签字` → `发布稳定观察` → `AI 接入`。

## 9. 施工关闭记录（R11-S0～S2，2026-09-16）

### 9.1 各项处置

| 项 | 处置 | 关键改动 |
|---|---|---|
| AUD11-01 / R11-S0（P0） | 代码侧关闭 | 两个生产 runner 删除全部构建路径：`release.ps1` 移除 `-SkipBuild` 与 `$env:RELEASE_BUILD_COMMIT` 注入，`release.sh` 移除 `SKIP_BUILD` 分支（旧 `--skip-build` 显式报错退出 2，不再静默）；改为只接受 manifest 指定的已 load 镜像——从 `backend_image`/`frontend_image` 解析 tag 并导出 `RELEASE_IMAGE_TAG` 交给 compose，使"被验证的镜像即实际运行的镜像"；`docker image inspect --format {{.Id}}` 与镜像内 baked commit 双重比对；`up --no-build` / `run --pull never` 贯穿全程。身份不符时在任何 `compose stop`/`compose run` 之前中止 |
| AUD11-02 / R11-S1（P1） | 代码侧关闭 | `verify_release_manifest.py` 重写为版本化 Schema v1（`schema_version=1`、固定 4 个 required artifacts、`worktree_dirty=false`、`production_candidate=true`、artifact 名路径安全、backend+frontend 非空引用与 `sha256:<64hex>` image ID、`frontend_build_commit==build_commit`、全量 SHA-256、utf-8-sig 读）；两 runner 改为调用该单一校验器（不再各写内联实现）；`export-images.ps1` 写 `schema_version`/`frontend_image`/`frontend_image_id`/`frontend_build_commit`，frontend tar 使用 manifest 记录的 tag（不再硬编码 `:latest`），构建后重新核验两个镜像身份，`-NoArchive` 记 `production_blockers=[no_source_archive]` 且 `production_candidate=false`，`-NoBuild` 校验两个应用镜像；`verify_release_package.ps1` 实际 load 并核验 backend+frontend 两份真实 tar（含 frontend `index.html` 存在性）；`verify_release_image.py` 新增 `--frontend-image` 构建门禁 |
| AUD11-03 / R11-S2（P1） | 代码侧关闭 | service 分支无条件先 `docker compose stop frontend`（覆盖单独 `--phase service` 时前端本来就在运行的初始状态）；探针 backend 以 `BACKEND_BIND_HOST=127.0.0.1` 启动（compose ports 改为 `${BACKEND_BIND_HOST:-0.0.0.0}:${BACKEND_PORT:-8000}:8000`），宿主/LAN 的 8000 在验收前不可达；验收通过后才以默认绑定重建 backend 再启动 frontend；探针或切流失败立即 `stop backend frontend`。另新增 `scripts/verify_probe_zero_change.sh`：隔离 PostgreSQL 上真实执行只读探针并比对前后 `pg_dump`/全表行数（AC-R11-08） |
| AUD11-04 / R11-S2（P2） | 代码侧关闭 | 新增 PowerShell 动态车道：临时项目 + 假 `docker.cmd`→`docker_shim.py`、假 `backup.ps1`、假 `python.cmd`，真实执行 `release.ps1`，覆盖 happy、service-only（已有 frontend）、manifest 失败、backup 失败、database 失败、service 失败、backend/frontend image ID 错配、baked commit 陈旧；bash 车道同步扩充（身份错配零 `compose run`、前端陈旧、全程无 build、回环绑定与切流顺序、非法包零 docker 调用）。`verify_release_manifest.py` 成为三入口共用判定，杜绝漂移 |
| R11-S3 | 继续开放 | 线上 014 备份副本升级/回滚演练、Chromium/Edge/Chrome、混合容量、灰度/回滚与具名签字 |

### 9.2 验收标准对照

- **AC-R11-01（immutable production image）**：代码侧通过。静态钉两个 runner 的可执行正文均无 `compose build`、无 `SKIP_BUILD`/`-SkipBuild`；仅使用 manifest 的 image ID。动态证据见 AC-R11-02。
- **AC-R11-02（post-build refusal）**：通过。bash 与 PowerShell 动态车道各断言：镜像 ID 与 manifest 不符（backend 或 frontend）、baked commit 陈旧时，`compose run` 零调用且零 `compose stop`。
- **AC-R11-03（manifest schema）**：通过。`verify_release_manifest.py` 单测 17 项：有效包、缺文件、脏树、非生产候选、非 release commit、错 schema_version、空/畸形 image ID、空 image 引用、frontend commit 不一致、缺 required artifact（逐个）、未知 artifact、路径穿越、哈希不符、artifact 文件缺失。
- **AC-R11-04（frontend identity）**：代码侧通过。manifest/export/两 runner/drill 五处均绑定 frontend image ID 与 commit；drill 实际 `docker load` 两份真实 tar 并断言。
- **AC-R11-05（cross-platform validator）**：通过。Windows runner、Linux runner、包级 drill 均调用同一 `verify_release_manifest.py`。
- **AC-R11-06（closed traffic）**：通过。静态钉 `stop frontend` < 回环 `up backend` < `--base-url` 探针 < 默认绑定 `up backend` < `up frontend`；动态记录证实探针期 `BACKEND_BIND_HOST=127.0.0.1`、验收后恢复 `<unset>`；单独 service 分支同样成立。
- **AC-R11-07（PowerShell dynamic lanes）**：通过（见 9.3）。
- **AC-R11-08（probe zero-change）**：通过。新增 `scripts/verify_probe_zero_change.sh` 并在本机实跑：自建网络/容器/数据库（`exam_system_probe_zero_change`）→ 启动发布镜像让 lifespan 迁移到 030 并播种管理员 → 清除首次强制改密 → `pg_dump` + 全表行数快照 → 对真实实例执行 `release_check --phase service`（退出 0、`passed=true`）→ 重新快照 → 归一化后逐字节相同、19 张表行数完全一致。证据见 9.3。
- **AC-R11-09（final release）**：R11-S3 外部验收，未通过（预期）。

### 9.3 门禁实测（施工后）

- `python -m compileall app tests ../scripts` 通过；`ruff check app tests ../scripts` `All checks passed!`。
- 后端 unittest **246 OK / 13 设计跳过**；pytest **235 passed / 15 skipped / 95 subtests**。
- `docker compose config --quiet`（含 `--profile release-tools`）退出 0。
- 严格的 Schema v1 立刻生效：磁盘上 R10 时期的真实 `migration_package` 被新校验器拒绝——
  `FAIL-STOP: manifest schema_version is None, expected 1; regenerate the package with the matching export script (AUD11-02)`（退出 1）。
- 在提交后的干净发布树上重新导出包：`export-images.ps1` 退出 0，构建后重新核验 backend/frontend 身份，manifest 为 `schema_version=1`、`worktree_dirty=false`、`production_candidate=true`、`production_blockers=[]`，四个 artifact SHA-256 全量通过（具体 commit/image ID/SHA 见 gitignore 的 `migration_package/manifest.json` 与 `release-reports/`）。
- 构建侧双镜像门禁 `verify_release_image.py --expect-commit <HEAD> --frontend-image …`：`passed=true`，7 项全绿（root context 构建、frontend 构建、镜像内发布工具集、backend/frontend baked commit 匹配、`release_check --help` 可运行、frontend `index.html` 存在）。
- 包级演练 `verify_release_package.ps1`：**PASSED in 26.3s**——manifest 校验 → 移除本机 backend/frontend tag → `docker load` 两份真实 tar → image ID/baked commit 断言 → frontend `index.html` 检查 → 临时 Compose `run --pull never release-check --help`。
- 隔离 PostgreSQL 只读探针零变化演练 `scripts/verify_probe_zero_change.sh`：**DRILL_RESULT=PASS**——探针退出 0 且 `passed=true`；`pg_dump` 归一化后逐字节相同；19 张表行数完全一致（`alembic_version=1`、`users=1`，其余全 0）；演练全程只使用自建 network/容器/数据库，结束即清理。证据落 `release-reports/probe-zero-change/`（gitignore）。

### 9.4 施工后判定

R11-S0～S2 关闭后，产物不可变链在代码侧连续：manifest 版本化校验 → 镜像 ID/commit 双身份核验 → 无构建的执行路径 → 探针前全流量隔离。**发布判定维持不可发布**，剩余阻断为 R11-S3：最终不可变包在线上 014 备份副本的升级/恢复演练、Chromium 核心链与 Edge/Chrome 安装版 smoke、混合容量、灰度/回滚与具名签字。`FACT_WRITES=true`/`FACT_READS=false`、线上 014、目标 030 (head)、AI 冻结保持不变。

