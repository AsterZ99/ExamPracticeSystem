# AI 基础建设施工进度

> - 文档状态：P0 进行中（1/3 事项已验证）
> - 施工分支：`feature/ai-foundation`（自 `main@f6b47cd` 切出）
> - 施工基线：`AiMcpIntegration.md`（本文件只记录**实际做了什么、实测到什么**）
> - 最后更新：2026-09-22

---

## 1. 本文件的作用

`AiMcpIntegration.md` 是施工基线（应该做成什么样），本文件是施工台账（实际做成什么样、证据在哪）。
每个阶段收工时同步更新：改动文件清单、检查命令与结果、AC 映射、风险与未解决问题。

施工权限与边界见 `AiMcpIntegration.md` §1.1；本分支上的所有改动**不进入发布候选**，
`main` 的 `R11-S3` 冻结项与 Alembic head `030` 保持不变。

---

## 2. P0 范围与完成度

P0 定义见 `AiMcpIntegration.md` §15（完成条件 AC-AI-01～03）。

| P0 事项 | 状态 | 证据 / 缺口 |
|---|---|---|
| pgvector 测试环境 | **部分** | 镜像与探针脚本已落地并实跑通过（§3.1、§3.2）；尚未常驻化为可重复的 compose profile |
| PostgreSQL 16 数据目录兼容 | **已验证** | 现有 pgdata 的一致性物理副本在 pgvector 镜像上 2 秒就绪（§3.1） |
| 扩展安装 | **已验证** | `CREATE EXTENSION vector` 成功，pgvector `0.8.6`（§3.2） |
| 向量维度前置条件 | **已验证** | `halfvec` 类型与 `hnsw` 索引 AM 均存在（§3.2），2560 维可存 |
| 隔离数据库保护（AC-AI-03） | **部分** | 探针只绑 `127.0.0.1`、只挂副本，源库零副作用（§3.4）；尚未做成强制门禁 |
| downgrade 策略 | **未施工** | 无 AI 迁移 ⇒ 无对象可 downgrade；待 P1 首次迁移后补齐 |
| 文件存储临时目录与测试清理 | **未施工** | 属 P1 前置，尚未动工 |
| **换底座后的文本排序语义**（新发现） | **风险已定性，处置未决** | §3.3 |

---

## 3. 实测记录（2026-09-22，WSL 侧）

### 3.1 现有数据目录跨底座接管（§14.2 的核心动作）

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

### 3.4 隔离性（AC-AI-03 的雏形）

- 副本通过 `pg_basebackup` 生成，源实例**全程未停**（`docker ps` 前后一致，脚本自检 `containers_unchanged=yes`）。
- 探针容器端口只绑 `127.0.0.1:$PROBE_PORT`，不对局域网暴露。
- 探针只挂隔离卷（副本），**没有任何路径指向源数据目录或源原文目录**。
- 源库在实验前后复核一致：`alembic=030`、`questions=0`、`attempts=0`。

### 3.5 环境复原

脚本第 10 步自检：探针容器、隔离卷、容器内副本、宿主副本全部删除，
运行中的容器列表与实验前**逐字符一致**（`containers_unchanged=yes`）。

---

## 4. AC 映射

| AC | 要求 | 当前状态 |
|---|---|---|
| AC-AI-01 | 隔离 PostgreSQL 16 可启用 pgvector 并完成 upgrade；现有题目和成绩数据不变化 | **部分**：启用 pgvector ✅、现有数据不变化 ✅；「完成 upgrade」需要 AI 迁移存在后才能验 ⇒ 待 P1 |
| AC-AI-02 | 应用关闭 AI 功能开关后可在保留新增表和 extension 的情况下运行 | **未验**：无新增表/开关，待 P1 首次迁移后补齐 |
| AC-AI-03 | 测试环境无法连接生产数据库或生产原文目录 | **部分**：本次探针满足（§3.4），但尚未固化成强制门禁（需要像 `seed_parity_fixture` 已有的 `INTEGRATION_DATABASE_URL` + `expect_database` 那样做身份校验） |

---

## 5. 决策与建议（待确认）

1. **优先「自建 Alpine 等效镜像」而不是直接换官方 Debian 镜像。**
   理由：§3.3 表明换成 glibc 底座会静默改变全部文本排序语义；而 `postgres:16-alpine`
   + 编译 pgvector 的等效镜像**保持 musl/字节序语义不变**，迁移风险面接近零，
   且 §14.2 明确允许「构建等效内部镜像」。
2. 若最终仍选用官方 Debian 版镜像，则迁移清单必须额外包含：
   `REINDEX DATABASE`（重建全部文本索引）、`ALTER DATABASE … REFRESH COLLATION VERSION`
   以及**唯一约束语义复核**，并在 S3-1 的真实副本上逐项留证。
3. 无论选哪条路，`§3.3` 这条发现都应作为**独立风险项**写回 `AiMcpIntegration.md` §18。

---

## 6. 回滚与清理

- 本阶段**没有生产变更**：不改 `docker-compose.yml`、不换正在运行的 db 镜像、
  不动 `exampracticesystem_pgdata` 卷、不产生 AI 迁移。回滚 = 什么都不用做。
- 预检脚本自带清理（§3.5）。若中途失败中断，手工清理：
  `docker rm -f epcs-pgv-probe; docker volume rm epcs_pgv_probe; rm -rf /tmp/ai-p0-basebackup`。

---

## 7. 证据位置与复现命令

复现：

```bash
cd /home/aster/projects/ExamPracticeSystem
bash scripts/ai_p0_pgvector_precheck.sh                 # 数据目录接管 + 扩展/维度前置条件
```

原始日志（仓库外归档）：

- `~/acceptance-archive/exam-system/2026-09-23-ai-p0/ai-p0-precheck.log`（69 行，提交版脚本实跑）
- `~/acceptance-archive/exam-system/2026-09-23-ai-p0/collate-probe.log`（§3.3 排序对比）

仓库内文档为权威口径；归档日志用于追溯原始输出。
