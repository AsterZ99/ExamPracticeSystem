# AI 基础建设施工进度

> - 文档状态：**P0 已完成**（AC-AI-01 前半句 ✅、AC-AI-03 ✅、AC-AI-02 待 P1）；
>   生产 db 底座**已选型并验证**（§3.10、§5.1）
> - 施工分支：`feature/ai-foundation`（自 `main@f6b47cd` 切出，当前 HEAD `1e058e0`）
> - 施工基线：`AiMcpIntegration.md`（本文件只记录**实际做了什么、实测到什么**）
> - 最后更新：2026-09-23

---

## 1. 本文件的作用

`AiMcpIntegration.md` 是施工基线（应该做成什么样），本文件是施工台账（实际做成什么样、证据在哪）。
每个阶段收工时同步更新：改动文件清单、检查命令与结果、AC 映射、风险与未解决问题。

施工权限与边界见 `AiMcpIntegration.md` §1.1；本分支上的所有改动**不进入发布候选**，
`main` 的 `R11-S3` 冻结项与 Alembic head `030` 保持不变（见 §6.4 实测复核）。

---

## 2. P0 范围与完成度

P0 定义见 `AiMcpIntegration.md` §15（完成条件 AC-AI-01～03）。

| P0 事项 | 状态 | 证据 / 缺口 |
|---|---|---|
| pgvector 测试环境 | **已完成** | 独立 compose 项目 + 入口守卫脚本，实跑通过（§3.4） |
| PostgreSQL 16 数据目录兼容 | **已验证** | 现有 pgdata 的一致性物理副本在 pgvector 镜像上 2 秒就绪（§3.1） |
| 扩展安装 | **已完成** | `CREATE EXTENSION vector` 成功，pgvector `0.8.6`（§3.2、§3.5） |
| 向量维度前置条件 | **已验证** | `halfvec` 类型与 `hnsw` 索引 AM 均存在（§3.2），2560 维可存 |
| 隔离数据库保护（AC-AI-03） | **已完成** | compose 级隔离 + 三层脚本守卫 + 35 项单测（含负路径）；生产库未发布到宿主（§3.4、§3.6） |
| 迁移 / downgrade 策略 | **已完成（口径内）** | `030 → 029 → 030` 往返 + 扩展与哨兵数据无损，判据 a/b/c/d 全过（§3.5） |
| 文件存储临时目录与测试清理 | **已完成** | `storage.py` 临时根 + 断言式清理，9 项单测（§3.6） |
| **换底座后的文本排序语义**（新发现） | **风险已定性，处置未决** | §3.3、§5.1 |

P0 的「完成」是**口径内完成**，不是 AC 全绿：
`AC-AI-01` 的后半句（真实数据不变化）与 `AC-AI-02`（关闭开关后仍可运行）都需要
**真实数据副本**和**首次 AI 迁移**才能验，二者的前置都在 P0 之外（见 §4、§9）。

---

## 3. 实测记录（WSL 侧）

### 3.1 现有数据目录跨底座接管（2026-09-22，§14.2 的核心动作）

做法：**不停源实例**，用 `pg_basebackup` 从运行中的 `exampracticesystem-db-1`
取一份崩溃一致性物理副本，放进隔离卷，用 `pgvector/pgvector:pg16` 直接启动。

| 项 | 源 | 副本/隔离实例 |
|---|---|---|
| 镜像 | `postgres:16-alpine` | `pgvector/pgvector:pg16`（`sha256:ccc6e83d…`） |
| 底座 | `x86_64-pc-linux-musl`（Alpine 15.2.0 编译） | `x86_64-pc-linux-gnu`（Debian 12.2.0 编译） |
| 版本 | PostgreSQL 16.15 | PostgreSQL 16.15 |
| 数据目录大小 | 47.2 MB（`pg_basebackup`） | 48 MB |
| 就绪耗时 | — | **2 秒** |
| 迁移版本 | `alembic=030` | `alembic=030` |
| 启动告警 | — | 仅一条启动瞬间的 `FATAL: the database system is starting up`（正常）；**无 collation/locale 告警** |

判据：隔离实例能启动且迁移版本一致 ⇒ 数据目录格式跨底座兼容，`§14.2` 的
「现有 pgdata 升级启动」在本机开发数据上**机制可用**。

⚠️ 本次源库是**空库**（`questions=0 / attempts=0 / banks=0`），因此只证明了
「结构兼容 + 机制跑通」，**没有**证明有真实数据量时的索引与排序等价性 ——
后者必须等 S3-1 拿到线上 014 副本后在同一套流程上补证。

### 3.2 扩展与向量维度前置条件（AC-AI-01 核心）

在隔离实例内执行 `create extension if not exists vector;`：

```
CREATE EXTENSION
ext=vector 0.8.6
halfvec_type_count=1
hnsw_index_am=1
```

结论：`pgvector 0.8.6` 可用，`halfvec` 类型与 `hnsw` 索引 AM 均存在。
这直接落实了 `AiMcpIntegration.md` §18 风险 3 的前置确认 —— `EMBEDDING_DIMENSION=2560`
超出 `vector` 的 2000 维上限，**必须用 `halfvec`**（上限 4000），而 `halfvec` 在本镜像上已确认可用。

### 3.3 ⚠️ 新发现：换底座会**静默**改变文本排序语义

两个底座都自报 `datcollate = en_US.utf8`，但同一批比较表达式的实测结果**不一致**：

| 表达式 | `postgres:16-alpine`（musl） | `pgvector/pgvector:pg16`（glibc） |
|---|---|---|
| `'a' < 'B'` | `false` | `true` |
| `'Z' < 'a'` | `true` | `false` |
| `'ä' < 'z'` | `false` | `true` |
| `'A' < 'a'` | `true` | `false` |
| `datcollversion` | `NULL` | `2.36` |

即：musl 侧的 `en_US.utf8` **实际表现为字节序（C 语义）**，glibc 侧才是真正的 `en_US.utf8` 排序。

为什么这条重要：

1. 现有 pgdata（本机与线上同源，都是 `postgres:16-alpine`）里的**文本 btree 索引**
   是按字节序建的。换到 glibc 底座后，查询的排序语义变了而索引没变 ⇒
   **索引扫描可能给出错误结果**（漏行 / 唯一约束判定漂移），不只是性能问题。
2. 源库 `datcollversion = NULL`，PostgreSQL 因此**不会**报
   `WARNING: database has a collation version mismatch` —— 这是一个**静默**失效：
   不做专项检查就发现不了。

因此「把 db 镜像换成官方 Debian 版 pgvector 镜像」不是一个纯技术细节，
而是**会改变既有文本索引语义**的变更。处置见 §5。

> **注**：P0 的**测试库**用的正是官方 Debian 版 pgvector 镜像，这与「生产换镜像」是两件事 ——
> 测试库每次 `reset` 都是全新空库，没有任何既有文本索引，排序语义无副作用。
> 生产底座选型仍是未决项（§5.1）。

### 3.4 隔离测试库与入口守卫（AC-AI-03 的主体）

`docker-compose.ai-test.yml` —— **独立 compose 项目**，与生产零引用关系：

| 项 | 值 |
|---|---|
| compose 项目 | `epcs-ai-test` |
| 容器 | `epcs-ai-test-db` |
| 卷 | `epcs-ai-test_ai_test_pgdata` |
| 端口 | `127.0.0.1:55436 -> 5432/tcp`（只绑回环） |
| 镜像 | `pgvector/pgvector:pg16@sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b` |
| 库 / 用户 | `exam_system_ai_test` / `ai_test`（口令是明文的非机密占位，只在本机回环可达） |

即使有人对该文件误执行 `down -v`，也碰不到 `exampracticesystem_pgdata`。

`scripts/ai_test_env.sh`（`up`/`down`/`reset`/`status`/`url`/`psql`）把隔离做成**机制**而不是口头约定：

1. `assert_compose_file` —— 校验**渲染后的**配置（`docker compose config`），项目名与卷名必须精确匹配、
   不得出现生产标识（`exampracticesystem_pgdata` / `exampracticesystem-db-1`）、
   端口必须 `host_ip: 127.0.0.1` 且不得为 `0.0.0.0`；
2. `assert_volume_name` —— 删卷前卷名**逐字符**比对，不做前缀/模糊匹配；
3. 所有 compose 调用显式带 `-f docker-compose.ai-test.yml`，永不读项目根 `docker-compose.yml`。

⚠️ **守卫的第一版是假阳性**：最初 grep 的是 compose **文件原文**，而文件注释里为了说明隔离关系
写了 `exampracticesystem_pgdata` 这个词，于是守卫被自己的注释误伤、直接拒绝启动。
改为校验 `docker compose config` 输出后才正确。
**教训：「生效配置」和「文件里出现过什么词」是两回事，守卫要盯前者。**
第二处同类修正：渲染后 ports 会展开成长语法（`host_ip` / `published` / `target`），
文件里那行 `127.0.0.1:` 字符串在渲染结果中**并不存在**，所以检查的是 `host_ip` 字段本身。

### 3.5 迁移 / 降级演练（§14.2 的判定口径）

`scripts/ai_migration_drill.sh`：`reset → create extension vector → upgrade head → 放哨兵数据
→ downgrade -1 → upgrade head`。

判定口径按 §14.2（**回滚靠功能开关，不是"能降回 0"**），因此判据是四条而非"降级成功"：

| 判据 | 要求 | 实测 |
|---|---|---|
| a | 最新一步 downgrade 必须能执行 | ✅ `030 → 029` |
| b | downgrade **不得**删除 extension | ✅ `vector 0.8.6` 不变 |
| c | 往返不得破坏无关数据 | ✅ 哨兵表 1 行进/出均为 1 |
| d | 往返后版本**精确**回到 head | ✅ `029 → 030` |

实测结果（2026-09-23，**全新空库**）：

```
隔离库       : exam_system_ai_test @127.0.0.1
server       : PostgreSQL 16.15 (Debian 16.15-1.pgdg12+2) x86_64-pc-linux-gnu
collation_actual: 2.36
vector 扩展  : 0.8.6
head         : 030（空库 upgrade ✓ / downgrade -1 ✓ / 再 upgrade ✓）
public 表数  : 19
判据 a/b/c/d : 全部通过
=== DRILL PASSED ===
```

安全边界：脚本 `cwd` 固定为 `backend/`、`DATABASE_URL` 由脚本显式注入、用独立口令与独立 `SECRET_KEY`
起 alembic，**不读仓库根的 `.env`**；执行前先按 `postgresql://*@127.0.0.1:*/exam_system_ai_test`
做身份断言，不匹配立即退出。

这一条同时完成了 AC-AI-01 的前半句「隔离 PostgreSQL 16 可启用 pgvector 并完成 upgrade」。

### 3.6 测试隔离守卫与文件存储临时根

`backend/tests/ai/guard.py`（AC-AI-03 的代码化）：

- 目标数据库必须是**回环主机**（`127.0.0.1` / `localhost` / `::1`）+ 精确库名 `exam_system_ai_test`；
- 命中生产库名 `exam_system`、compose 服务名 `db`、局域网地址一律拒绝；
- 存储根不得等于生产根 `SOURCE_STORAGE_ROOT`、**不得是它的父目录**、不得是容器内 `/data/...` 路径。

守卫是纯字符串/路径判断，**不需要数据库就能单测**，所以负路径可以逐条钉住。

`backend/tests/ai/storage.py`：临时根**先过守卫**（不过则抛错并自行清理），
退出上下文后删除并**断言已删除** —— 删不掉抛 `StorageRootCleanupError`，不允许静默残留；
测试体本身抛异常时同样执行清理。

### 3.7 门禁基线

新增 35 项 AI 测试（`test_isolation_guard.py` 19 + `test_storage_temp_root.py` 9 +
`test_ai_test_env_live.py` 7 项共 8 个用例），全部用 `unittest.TestCase` 风格写，
**pytest 与 `unittest discover` 两条车道都能收集**。

**默认口径**（不注入 `AI_TEST_DATABASE_URL`，真库用例按设计跳过）：

| 车道 | 本次（2026-09-23） | 上一条基线 | 增量 |
|---|---|---|---|
| pytest | **271 passed / 31 skipped / 97 subtests** | 244 / 23 / 97 | +27 / +8 / 0 |
| unittest discover | **298 OK（29 skipped）** | 263 OK（21 skipped） | +35 / +8 |
| ruff（`check app tests ../scripts`） | All checks passed | — | — |
| compileall app | rc 0 | — | — |
| vue-tsc | rc 0 | rc 0 | 前端零改动 |
| Vitest | 89 passed | 89 passed | 前端零改动 |

**注入 `AI_TEST_DATABASE_URL="$(bash scripts/ai_test_env.sh url)"` 后**：

| 车道 | 结果 |
|---|---|
| `pytest tests/ai` | **35 passed**（8 项真库用例真实执行） |
| pytest 全量 | 279 passed / 23 skipped / 97 subtests |
| unittest discover | 298 OK（21 skipped） |

增量自洽：244 + 27 = 271（默认口径），271 + 8 = 279（注入后）；
skipped 31 = 23 + 8，注入后回落到 23。

### 3.8 生产侧零影响复核

| 复核项 | 结果 |
|---|---|
| 生产容器 | `backend-1` / `frontend-1` / `db-1` 全程 Up 10 小时，未重启 |
| `main` 分支 | 仍为 `f6b47cd`，本轮零提交 |
| 生产卷 | `exampracticesystem_pgdata` 存在且未被动过 |
| 生产库端口 | `docker port exampracticesystem-db-1` **输出为空**（未向宿主发布端口） |
| AI 迁移 | 无（`main` 的 Alembic head 仍是 `030`） |
| 生产 compose | 仅 backend 服务增加 4 个默认 `false` 的变量 |

### 3.9 一处环境坑（已记入 `docs/DEVELOPMENT.md`）

⚠️ **env 前缀只作用于同一条命令**：写成
`DATABASE_URL=… python -m compileall app && python -m pytest` 时，`pytest` 拿不到那几个变量，
收集阶段直接报 2 个 Settings 校验错误（缺 `DATABASE_URL` 与 `SECRET_KEY`，
`ADMIN_PASSWORD` 由 `tests/conftest.py` 兜底）。每条命令各自带前缀，或先 `set -a; . .env; set +a`。

---

### 3.10 生产底座选型：自建 Alpine 等效 pgvector 镜像（2026-09-23）

§3.3 的结论是「换到 glibc 底座会**静默**改变文本排序语义」。既然不能换底座，
就让 pgvector **长在原来的底座上**：`docker/pgvector-pg16-alpine/` 走多阶段构建，
builder 在 `postgres:16-alpine` 里编译 pgvector 0.8.6，final 用**同一个**镜像、只拷产物。

| 项 | 值 |
|---|---|
| 镜像 tag | `epcs-postgres-pgvector:16-alpine-0.8.6` |
| 镜像 ID | `sha256:4853d463…`（**跨构建恒定**，见下） |
| 底座 | `postgres@sha256:721873c3…`（与生产 `postgres:16-alpine` 同一摘要） |
| PostgreSQL | 16.15 on `x86_64-pc-linux-musl` |
| pgvector | 0.8.6（源码 tarball sha256 `10bf9938…` 固定） |
| 体积 | **420MB，与底座完全相同**（官方 Debian 版 pgvector 是 621MB） |
| 编译工具残留 | 无（多阶段，final 里没有 gcc / make / clang） |

底座是 `--with-llvm` 编的，所以 builder 里额外装了 `clang21` + `llvm21-dev`，否则 PGXS
不产 bitcode、会与官方镜像产生差异；实测 bitcode 已按 PG 约定装到 `lib/postgresql/bitcode/vector/src/`。

**A/B 对照**（`scripts/pg_base_image_ab.sh`，源库全程只读）：取一份 `pg_basebackup`
一致性副本 → 分别挂给「生产底座镜像」和「候选镜像」两个隔离实例 → 两边建**完全相同**的
文本数据与 btree 索引 → 逐项比对：

| 对照项 | 生产底座 | 候选镜像 | 源库 |
|---|---|---|---|
| `a<B / Z<a / A<a / ä<z / _<a / 1<9` | false/true/true/false/true/true | 同上 | 同上 |
| `datcollate / datctype` | en_US.utf8 / en_US.utf8 | 同上 | 同上 |
| `datcollversion / actual` | NULL / NULL | NULL / NULL | NULL / NULL |
| `ORDER BY t` | `-,1,A,AB,B,Z,_,a,ab,z,Ö,ß,ä` | 完全相同 | — |
| `t > 'M'` / `t between 'A' and 'z'` | 一致 | 一致 | — |
| **索引路径 vs 顺序扫描** | 一致 | 一致 | — |
| public 表数 / `alembic_version` | 20 / `030` | 20 / `030` | `030` |

⇒ **三方排序语义一致**，换底座的风险被**消除**（不是"迁就着用"，是让语义根本没变）。
其中 `index_vs_seqscan=一致` 最关键 —— 它正是「换底座后文本索引静默漏行」那个风险点。
同时确认 `vector 0.8.6` 可用、`halfvec` 与 `hnsw` 都在。

**可复现性上有个坑**：BuildKit 默认会额外导出一个 attestation manifest（内含**构建时间戳**），
而 `docker image inspect .Id` 报的正是 manifest list 摘要 ⇒ 即使所有层都命中缓存、
文件系统逐字节相同，**每次构建的 `.Id` 都不一样**。实测：两次构建的
`exporting manifest` 与 `config` 摘要完全一致（`4853d463…` / `4960a7a8…`），
但 `.Id` 从 `e26e7bd7…` 变成了 `5bd44e48…`。本项目发布链要按「镜像 ID + baked commit」
双比对，一个会漂的 ID 会直接毁掉可复现性，故构建时加 `--provenance=false`：
现在 `.Id == 平台 manifest 摘要`，连续两次构建实测恒定为
`sha256:4853d463fa1fd377527a8de82cb6c441142188e8b474be8da5efc55c2e91bb49`。

⚠️ **本次改变了什么 / 没改变什么**：只新增了一个**未被任何 compose 引用**的镜像。
`docker-compose.yml`、运行中的 db 容器、`exampracticesystem_pgdata` 全部未动
（A/B 脚本结尾自检容器列表逐字符一致）。回滚 = `docker image rm` 掉它，别处什么都不用做。

⚠️ **保留项**：A/B 用的是**合成文本数据**（源库是空库），它证明的是「排序/索引语义等价」，
**不是**「生产数据量下的表现」。S3-1 拿到线上 014 真实副本后，必须在同一脚本上再跑一次。

---

## 4. AC 映射

| AC | 要求 | 当前状态 |
|---|---|---|
| AC-AI-01 | 隔离 PostgreSQL 16 可启用 pgvector 并完成 upgrade；现有题目和成绩数据不变化 | **前半句 ✅**（§3.5：空库 upgrade 到 `030`）。**后半句未验**：「现有数据不变化」需要真实数据副本 ⇒ 待 S3-1 的线上 014 副本 |
| AC-AI-02 | 应用关闭 AI 功能开关后可在保留新增表和 extension 的情况下运行 | **未验**：三个开关与四个配置项已就位（默认全 `false`），但**还没有新增表/extension 可保留**，需要 P1 首次 AI 迁移后才能验 |
| AC-AI-03 | 测试环境无法连接生产数据库或生产原文目录 | **✅**：生产库未发布到宿主、测试库在独立 compose 网络与独立卷内、守卫在连接前就拒绝非回环/非测试库名目标；生产原文目录由 `check_storage_root` 拒绝（含父目录与 `/data/` 容器路径）。**残余**：守卫由脚本入口与测试调用，本仓库无 CI 强制 |

---

## 5. 决策与建议

1. **【2026-09-23 已决策】采用「自建 Alpine 等效镜像」，不换官方 Debian 版。**
   做法：`postgres:16-alpine`（摘要固定）内编译 pgvector 0.8.6，产物拷进**同一个**干净底座。
   依据 §3.10 的 A/B 实测 —— 候选镜像与生产底座在排序 / 范围查询 / 唯一约束 /
   索引 vs 顺序扫描上**逐项一致**，`version()` 报的仍是 `x86_64-pc-linux-musl`，
   镜像体积也与底座完全相同（420MB；官方 Debian 版是 621MB）。
   制品：`epcs-postgres-pgvector:16-alpine-0.8.6`，ID `sha256:4853d463…`（跨构建恒定）。
   ⚠️ **尚未接线到 compose**：把生产的 db 服务切到这个镜像属于**发布变更**，
   必须与 AI 迁移一起、在 R11-S3 之后走流程，并在 S3-1 的真实副本上复跑一次 A/B。
2. 若将来仍不得不换到 glibc 底座，迁移清单必须额外包含：
   `REINDEX DATABASE`（重建全部文本索引）、`ALTER DATABASE … REFRESH COLLATION VERSION`
   以及**唯一约束语义复核**，并在 S3-1 的真实副本上逐项留证。
3. ~~`§3.3` 这条发现应作为独立风险项写回 `AiMcpIntegration.md` §18~~ —— **已落实**
   （§18 风险 8）。
4. **§14.1 的 12 个配置项本轮只落地 4 个**（`AI_SOURCE_ENABLED`、`AI_EMBEDDING_ENABLED`、
   `MCP_ENABLED`、`SOURCE_STORAGE_ROOT`）。其余 8 项随**使用它们的阶段**一起落地，
   避免出现没有任何读取者的死配置 —— 这一点与 §14.1「配置必须同步」的诉求不冲突，
   因为尚未落地的项也没有任何代码在等它们。

---

## 6. 回滚与清理

### 6.1 本轮的生产影响：零

不改运行中的 db 镜像、不动 `exampracticesystem_pgdata` 卷、不产生 AI 迁移；
`docker-compose.yml` 只新增 4 个默认 `false` 的变量，即使重建容器行为也不变。
**回滚 = 什么都不用做**（或 `git revert` 本分支提交，二者都不触及数据）。

### 6.2 配置项的回滚语义

三个功能开关默认 `false`，是 §14.2「应用回滚通过关闭三个功能开关完成」的载体。
`SOURCE_STORAGE_ROOT` 目前**没有任何读取者**，原文卷在 P1 随功能一起挂载
（现在不挂卷，免得建出无人管理的宿主目录）。

### 6.3 测试环境的清理

```bash
bash scripts/ai_test_env.sh down    # 停容器，**保留卷**（本轮结束时即处于此状态）
bash scripts/ai_test_env.sh reset   # 停容器 + 只删测试卷 + 重建（全新空库）
```

卷删除前必过 `assert_volume_name`，不匹配即拒。

### 6.4 生产侧复核（2026-09-23 实测）

见 §3.8：生产三容器全程 Up 10 小时、`main` 仍在 `f6b47cd`、两个卷都在、生产库无宿主端口。

---

## 7. 本轮改动文件清单

### 7.1 已完成提交（`1e058e0`）

| 文件 | 类型 | 说明 |
|---|---|---|
| `scripts/ai_p0_pgvector_precheck.sh` | 新增 | 跨底座接管 + 扩展/维度预检（§3.1～3.3） |
| `docs/requirements/AiFoundationProgress.md` | 新增 | 本台账 |
| `docs/requirements/AiMcpIntegration.md` | 修改 | §18 风险 8（静默排序语义变化） |

### 7.2 P0 基础设施（本轮，提交 `5d4a64b`）

| 文件 | 类型 | 说明 |
|---|---|---|
| `docker-compose.ai-test.yml` | 新增 | 隔离 pgvector 测试库（独立项目/卷/容器/回环端口/摘要固定镜像） |
| `scripts/ai_test_env.sh` | 新增 | 测试库入口 + 三层守卫（`100755`） |
| `scripts/ai_migration_drill.sh` | 新增 | 迁移与降级演练，四条判据（`100755`） |
| `backend/tests/ai/__init__.py` | 新增 | 测试包说明 |
| `backend/tests/ai/guard.py` | 新增 | AC-AI-03 隔离守卫（库目标 + 存储根） |
| `backend/tests/ai/storage.py` | 新增 | 文件存储临时根 + 断言式清理 |
| `backend/tests/ai/test_isolation_guard.py` | 新增 | 19 项，含全部负路径 |
| `backend/tests/ai/test_storage_temp_root.py` | 新增 | 9 项，含"删不掉必须报错" |
| `backend/tests/ai/test_ai_test_env_live.py` | 新增 | 7 项 8 用例，需 `AI_TEST_DATABASE_URL`，默认跳过 |
| `backend/app/core/config.py` | 修改 | 新增 4 个配置项（三个开关默认 `false`） |
| `.env.example` | 修改 | 同步上述 4 项并注明"不得置 true" |
| `docker-compose.yml` | 修改 | backend 服务传递上述 4 项 |
| `docs/DEVELOPMENT.md` | 修改 | 新增「2026-09-23 AI 基础建设 P0」一节 |

---

### 7.3 生产底座等效镜像（本轮）

| 文件 | 类型 | 说明 |
|---|---|---|
| `docker/pgvector-pg16-alpine/Dockerfile` | 新增 | 多阶段：alpine 底座编译 pgvector 0.8.6，产物拷进**同一个**干净底座 |
| `docker/pgvector-pg16-alpine/build.sh` | 新增 | 取源码 + 校验 sha256 + 构建 + 镜像内自检 + 写构建清单（`--provenance=false` 保证镜像 ID 恒定） |
| `docker/pgvector-pg16-alpine/.gitignore` | 新增 | 忽略构建时取回的源码包（不入库） |
| `scripts/pg_base_image_ab.sh` | 新增 | 底座镜像 vs 候选镜像的兼容与排序语义 A/B 对照（源库只读） |
| `.gitignore` | 修改 | 忽略 `.docker-build/` 构建中间产物 |
| `docs/DEVELOPMENT.md` | 修改 | 新增「2026-09-23 生产 db 底座选型」一节 |
| `docs/requirements/AiMcpIntegration.md` | 修改 | §19 状态与 §20 变更记录同步 |
| `docs/requirements/AiFoundationProgress.md` | 修改 | 新增 §3.10、改写 §5、§9.1 与文件清单 |

---

## 8. 证据位置与复现命令

### 8.1 复现

```bash
cd /home/aster/projects/ExamPracticeSystem

# 隔离测试库：起 / 查 / 停（停不影响卷）
bash scripts/ai_test_env.sh up
bash scripts/ai_test_env.sh status
bash scripts/ai_test_env.sh down

# 迁移与降级演练（自带 reset，会自动重建全新空库）
bash scripts/ai_migration_drill.sh

# AI 测试包：默认 27 项通过 / 8 项跳过；注入环境后 35 项全过
cd backend
DATABASE_URL=… SECRET_KEY=… ADMIN_PASSWORD=… \
  .venv/bin/python -m pytest tests/ai -q
AI_TEST_DATABASE_URL="$(bash ../scripts/ai_test_env.sh url)" \
  DATABASE_URL=… SECRET_KEY=… ADMIN_PASSWORD=… \
  .venv/bin/python -m pytest tests/ai -q
```

生产底座等效镜像：

```bash
# 构建（首次会下载并校验源码包；之后可离线重复构建）
bash docker/pgvector-pg16-alpine/build.sh

# 与生产底座做 A/B（源库只读，脚本自带清理与容器列表复原自检）
bash scripts/pg_base_image_ab.sh
```

⚠️ 该镜像**尚未被任何 compose 引用**，构建它不会影响运行中的服务。

> ⚠️ 后端门禁前必须 export `DATABASE_URL` / `SECRET_KEY` / `ADMIN_PASSWORD`
> （见 §3.9），否则 collection 阶段就因 Settings 校验失败而整批报错。

### 8.2 原始日志（仓库外归档）

`~/acceptance-archive/exam-system/2026-09-23-ai-p0/`（预检，§3.1～3.3）

- `ai-p0-precheck.log`（提交版脚本实跑）
- `ai-p0-precheck-firstrun.log`（守卫假阳性的那一次，留作案底）
- `collate-probe.log`（§3.3 排序对比）
- `p0-compat-probe.firstrun.sh`、`README.md`

`~/acceptance-archive/exam-system/2026-09-23-ai-p0-infra/`（本轮，§3.4～3.8）

- `capture.sh` / `capture-default.sh` —— 产出下面各日志的脚本本身
- `ai-test-env-status.log`（隔离校验 + `docker compose ps`）
- `ai-migration-drill.log`（`DRILL PASSED`）
- `gate-pytest-ai.log`（`35 passed`）
- `gate-pytest-full.log`（注入 live 环境：279 / 23 / 97）
- `gate-pytest-default.log`（默认口径：271 / 31 / 97）← **横向比较用这个**
- `gate-unittest-full.log` / `gate-unittest-default.log`（298 OK）
- `gate-ruff.log` / `gate-compileall.log` / `gate-frontend-typecheck.log` / `gate-frontend-vitest.log`
- `prod-untouched.log`（生产侧零影响复核）
- `ai-test-env-down.log`（收敛测试库，保留卷）

`~/acceptance-archive/exam-system/2026-09-23-pg-base-image/`（生产底座等效镜像，§3.10）

- `build.log`（干净构建；含导出摘要与镜像内自检）
- `build-firstrun-ldd-falsefail.log`（首跑：我用 `ldd` 做自检导致的**假失败**，留作案底）
- `ab-compat.log`（`A/B PASSED` 全量输出）
- `inspect-image.log` / `inspect-image.sh`（镜像内制品布局采集）
- `pgvector-image-manifest.json`（底座摘要 / 源码 sha256 / 镜像 ID / config 摘要）
- `gate-pytest.log` / `gate-unittest.log` / `gate-ruff.log` / `gate-compileall.log` /
  `gate-bash-syntax.log`（本轮门禁复跑：pytest 271/31/97、unittest 298 OK(29 skipped)、
  ruff 全绿、compileall rc 0、新脚本 `bash -n` 通过）

**仓库内文档为权威口径**；归档日志用于追溯原始输出。

---

## 9. 未完成与下一步

### 9.1 P0 遗留（都有明确前置，不是"忘了做"）

| 项 | 前置 / 状态 |
|---|---|
| AC-AI-01 后半句「现有题目和成绩数据不变化」 | S3-1 拿到线上 014 备份副本后，在 §3.1 的同一套流程上补证 |
| AC-AI-02「关开关后仍可运行」 | P1 首次 AI 迁移产生新增表/extension 之后 |
| ~~生产 db 底座选型~~ | **已完成**（§3.10、§5.1）：选定「自建 Alpine 等效镜像」并以 A/B 证明排序语义一致 |
| 等效镜像**接线到 compose** | 属**发布变更**，与 AI 迁移一起、在 R11-S3 之后走；届时需在真实副本上复跑 A/B |
| S3-1 真实副本上的 A/B 复跑 | 拿到线上 014 副本后跑 `scripts/pg_base_image_ab.sh`（合成数据只能证语义等价） |

### 9.2 P1（下一阶段）

`source_documents` / `source_document_versions` / `bank_source_versions` / `source_chunks` /
`ai_jobs` 五张表、安全文件存储、PDF/DOCX 抽取、分块、管理侧 REST API 与真实进度页 ——
对应 AC-AI-04～08。**P1 会产出首个 AI 迁移，AC-AI-02 由此具备可验条件。**

### 9.3 需要外部输入

- 远端 llama.cpp embedding 服务的 **base URL** 与**实测维度**（AC-AI-09 / §18 风险 3）。
  维度不是"标称 2560"就算数，必须有探针实测结果才能允许写索引。

### 9.4 运维提醒

**本分支已推送到 Gitea，机器外已有备份。** 2026-09-23 由 SSH 改回 **HTTPS + 账号密码**：

| 项 | 值 |
|---|---|
| `origin` | `https://git.asterz.top:16666/aster/ExamPracticeSystem.git` |
| 认证 | 账号密码，存于 Windows 凭据管理器，由 GCM（`~/.local/bin/gcm.exe`）提供 |
| 已推送 | `main` = `f6b47cd`、`feature/ai-foundation` = `6e69df3`（均已用 `ls-remote` 复核） |

曾试过 SSH（`ssh://git@git.asterz.top:2222/…`），因公钥未在 Gitea 注册而放弃；
如需改回，公钥为 `ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIN+AJRlfmmGV46FHMqlFaIMSX48qRbcXKkdA+Mbq5Erq aster@Beelink`。

⚠️ GCM 在认证被拒时会执行 `credential reject`，把条目从 Windows 凭据管理器**直接删掉**；
若哪天 push 突然要求重新输入账号密码，就是这个原因。

⚠️ 曾尝试用 `credential.https://git.asterz.top:16666.helper=store` 给该主机单独挂明文助手，
**实测不生效**：通用 `credential.helper`（GCM）先被尝试并给出了答案，git 拿到用户名+密码后就停止，
URL 级 helper 根本没被调用（撤掉通用 helper 后才被调用，说明语法本身有效）。
故该键已移除，认证统一走 GCM。
