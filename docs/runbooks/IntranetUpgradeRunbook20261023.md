# 内网升级实操线路图：Alembic `014` → `044`（跟随当前候选，含 pgvector 底座更换）

- **适用对象**：已有内网实例，数据库当前 Alembic 起点为 **`014`**，要升级到当前候选（`feature/ai-foundation`，head **`044`**）。
- **交付形态**：离线迁移包 `migration_package/`，Schema **v2**，四个制品：
  `exam-backend.tar`、`exam-frontend.tar`、`postgres-pgvector-16-alpine.tar`、`exam-system-source.tar` + `manifest.json`。
- **镜像来源**：只 `docker load` 包内 tar；**目标机禁止 build / pull**。
- **数据库底座**：`epcs-postgres-pgvector:16-alpine-0.8.6`（官方 `postgres:16-alpine` 同底座 + pgvector 0.8.6，体积只多约 300 KB）。**不要**用 stock `postgres:16-alpine`——`032` 会因缺扩展失败。
- **数据安全目标**：全过程不丢数据；任何写入前都有可恢复备份；失败即停且应用不启动。

> 版本号请以你手上这个包的 `manifest.json` 为准（示例：`build_commit=a0b54e2…`）。下文所有 `<...>` 都要替换成实际值。

---

> **命名约定**：下文命令里的 `exampracticesystem-*`（镜像/容器名）以默认 Compose 项目名
> `exampracticesystem` 为例。若目标机 `COMPOSE_PROJECT_NAME` 不同，请用
> `docker compose ps -q backend` / `docker compose config --images` 动态获取实际名称后再替换前缀。

## 0. 一页路线图

```text
T-1 天  ① 确认起点 014 + 记录数据基线 + 资源/窗口检查
        ② 线上**原地**副本演练（数据不出机）：scripts/onsite_014_copy_drill.sh   ← 见 §3.5

T 日    A 包内校验器校验 + 保存旧镜像（回滚用）+ 解包源码 + load 新镜像 + 身份核对
        B 手工备份 + 备份恢复演练（独立容器，不碰生产卷）
        C 换 db 容器到 pgvector 镜像（--force-recreate，保留 pgdata 卷）
        D release.sh 全流程：
             manifest/身份门禁 → 停 backend+frontend → 自动备份
             → release-check --phase database（014→044 + 回填 + 对账）
             → backend 只绑回环做只读探针 → 通过后才开放 LAN
        E 验收：SQL 核对 + 业务冒烟 + AI 开关仍为关 + 归档证据

异常    按 §8 回滚预案处置；随时可用 §7 的备份恢复回 014
```

预计窗口：**60～90 分钟**（取决于数据量与回填规模）；数据量大时预留 2 小时。

---

## 1. 八条铁律（数据库安全红线）

1. **禁止** `docker compose down -v`、`--volumes`、`docker volume rm`、`docker system prune --volumes`——`pgdata` 卷是全部数据。
2. **任何写操作前必须有备份**；备份必须**先做过恢复验证**（§5），否则视为没有备份。
3. **不 build、不 pull**：目标机只从包内 tar `docker load`。
4. **镜像身份不符立即停**：`release.sh` 会核对 backend/frontend/database 三个镜像的 image ID 与 baked commit；不符会拒绝。
5. **迁移失败绝不启动应用**：`release.sh` 在 database 阶段失败时不会启动 backend/frontend。
6. **不手工改 `alembic_version`**、不手工 `create/drop extension` 绕过迁移——那会让版本号与真实 schema 分叉。
7. **维护窗口内操作**，先停业务写入；考试/练习期间不动。
8. **全程留证**：`release-reports/*.json`、SQL 输出、备份 sha256、控制台输出全部归档。

---

## 2. 前置条件清单（T-1 天完成）

### 2.1 确认起点（最重要）

```bash
cd /opt/exam-practice-system          # 你的 Compose 项目目录
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"'
```

- 期望输出：**`014`**
- 若是 `030` 或其它值：**停下**。本候选的 `release.sh` database 阶段**默认只接受起点 `014`**（见 §9.2），需要先确认口径再动。

### 2.2 记录数据基线（升级后逐项对比）

```bash
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "
select ''users=''||count(*) from users
union all select ''banks=''||count(*) from question_banks
union all select ''questions=''||count(*) from questions
union all select ''exams=''||count(*) from exams
union all select ''attempts=''||count(*) from attempts
union all select ''practice=''||count(*) from practice_attempts
union all select ''wrongs=''||count(*) from wrongs"'
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select pg_size_pretty(pg_database_size(current_database()))"'
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from pg_extension where extname=''vector''"'
```

把结果抄进变更单（升级后必须一致，`vector` 会从 0 变成 1）。

### 2.3 资源与配置

| 检查 | 要求 |
|---|---|
| 磁盘（宿主） | ≥ 5 GB（包 226 MB + 备份 + 新镜像层 + 旧镜像回滚留存量） |
| backend 容器所在文件系统 | 空闲 ≥ **1 GiB**（`release_check` 的 precheck 阈值） |
| 内存/CPU | 能同时跑 backend + release-check 容器 |
| `.env` | `POSTGRES_DB/USER/PASSWORD`、`DATABASE_URL`、`SECRET_KEY`、`ADMIN_PASSWORD` 齐全 |
| `.env` 的 `POSTGRES_IMAGE` | **留空**，或与 manifest 的 `database_image` 完全一致（不一致会被 `release.sh` 拒绝） |
| 卷名 | `docker volume ls` 记下 pgdata 卷全名 |
| 通知 | 已通知用户停考，窗口内无业务写入 |

### 2.4 演练机可选但强烈建议

把线上**逻辑副本**（`pg_dump` 出来的 `.sql`）拉到演练机，按本线路图先跑一遍 `014→044` 与回滚。这是 R11-S3-1「线上 014 备份副本升级/恢复演练」的直接证据。

---

## 3. 阶段 A：包校验 + 旧镜像保全 + 新镜像导入

> 顺序很重要：**先保存旧镜像**（回滚要用），**先解包源码**（`release.sh` 等脚本在源码包里，必须是新版本）。

```bash
cd /opt/exam-practice-system
PACKAGE=/opt/upgrade-20261023/migration_package
BACKUP_DIR=/opt/exam-practice-backups
TS=$(date +%Y%m%d-%H%M%S)
mkdir -p "$BACKUP_DIR"
```

### 3.1 用**包内自带**校验器校验（先于任何停机/写入）

> 目标机仓库里的 `scripts/verify_release_manifest.py` 可能是旧版（Schema v1），会误拒 Schema v2 包。
> 正确做法：先把包内源码里的校验器解到临时目录，用它来校验包，**不改动目标机仓库**。

```bash
mkdir -p /tmp/pkgcheck
tar -xf "$PACKAGE/exam-system-source.tar" -C /tmp/pkgcheck scripts/verify_release_manifest.py
python3 /tmp/pkgcheck/scripts/verify_release_manifest.py "$PACKAGE/manifest.json"
```

期望：输出一段 JSON，包含 `"artifacts_verified": 4`、
`build_commit` 为 40 位十六进制、`database_image` / `database_image_id` 非空。
校验器会逐字节核对四个 tar 的 SHA-256，并拒绝缺失/多余制品、路径穿越、Schema v1 旧包。

### 3.2 保存旧镜像（回滚保险）

```bash
docker image inspect --format '{{.Id}}' exampracticesystem-backend:latest exampracticesystem-frontend:latest | tee "$BACKUP_DIR/old-image-ids-$TS.txt"
docker save exampracticesystem-backend:latest exampracticesystem-frontend:latest -o "$BACKUP_DIR/rollback-app-images-$TS.tar"
docker inspect --format '{{.Config.Image}} {{.Image}}' $(docker compose ps -q db) | tee "$BACKUP_DIR/old-db-image-$TS.txt"
```

（旧 app 镜像的 tar 是回滚到旧版本应用时最省事的凭据；数据库镜像不必存，包里有。）

### 3.3 解包源码 + load 三个镜像

> 解包源码会更新目标机的 `scripts/`（含新 `release.sh`、`verify_release_manifest.py`、`verify_release_package.sh`）
> 与 `docker-compose.yml`（db 默认镜像已指向 pgvector）。必须在调用 `release.sh` 之前完成。

```bash
tar -xf "$PACKAGE/exam-system-source.tar" -C .          # 更新 scripts/ 等；.env 不在包内，不会被覆盖
docker load -i "$PACKAGE/postgres-pgvector-16-alpine.tar"
docker load -i "$PACKAGE/exam-backend.tar"
docker load -i "$PACKAGE/exam-frontend.tar"
```

### 3.4 核对镜像身份（与 manifest 三方一致）

```bash
python3 - "$PACKAGE/manifest.json" <<'PY'
import json, subprocess, sys
m = json.load(open(sys.argv[1]))
for role in ("backend", "frontend", "database"):
    ref, expect = m[f"{role}_image"], m[f"{role}_image_id"]
    got = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", ref], text=True).strip()
    print(f"{role:9s} {'OK ' if got == expect else 'MISMATCH'} {ref} {got}")
PY
```

三项都必须是 `OK`；任何 `MISMATCH` 立即停（不要继续，`release.sh` 也会拒绝）。

### 3.5 线上原地副本演练（**数据不出机**，强烈建议）

生产库敏感、不能导出时用这个：脚本在本机做一次只读 `pg_dump`，灌进**临时容器**跑一遍
「起点 → head」的完整 database 阶段与「从副本恢复回起点」，然后删除临时容器/网络/副本文件。
报告只有版本号、行数、镜像 ID 与步骤状态，**不含题目/答案/用户内容**，可以安全外发评审。

```bash
bash scripts/onsite_014_copy_drill.sh                      # 线上 014 起点
bash scripts/onsite_014_copy_drill.sh --report /tmp/drill.json
bash scripts/onsite_014_copy_drill.sh --max-unresolved 0   # 默认 0：回填有无法归属的记录就失败
```

数据边界与副作用：

| 项 | 行为 |
|---|---|
| 读生产库 | 只读查询（版本/计数）+ 一次 `pg_dump`，**不写生产库** |
| 副本落盘 | 本机临时目录、权限 600，演练结束删除（`--keep-dump` 才保留） |
| 副本去向 | 仅临时容器（独立网络、独立卷、**不挂生产卷、不发布端口**） |
| 生产容器 | 不停、不动 |
| 报告 | `--report` 指定；默认演练目录下 `drill-report.json`，无业务内容 |
| 清理 | 临时容器、网络、副本文件自动删除；报告保留 |

它会顺带给出这些**真升级前必须知道**的结论：

1. 副本能否从 `014` 恢复到起点（备份可用性）
2. `release_check --phase database` 是否全绿（含 024 的重复 `session_id` 预检、回填 dry-run 与只读对账）
3. 回填无法归属的记录数（`unresolved`，默认阈值 0；有值就要先处理或书面接受风险）
4. 升级后版本是否 `044`、`vector` 版本、各表行数是否与基线一致
5. 同一副本能否恢复到 `014`（回滚可行性）

> 脚本按 `--expected-revision` 校验起点（默认 `014`），起点不符会以退出码 3 拒绝、不开始演练。

---

## 4. 阶段 B：停机与手工备份

```bash
docker compose stop backend frontend          # 停业务写入；db 保持运行
bash scripts/backup.sh --output "$BACKUP_DIR/before-upgrade-manual-$TS.sql"
test -s "$BACKUP_DIR/before-upgrade-manual-$TS.sql" && echo "备份非空 OK"
tail -3 "$BACKUP_DIR/before-upgrade-manual-$TS.sql"    # 应能看到 "PostgreSQL database dump complete"
sha256sum "$BACKUP_DIR/before-upgrade-manual-$TS.sql" | tee "$BACKUP_DIR/before-upgrade-manual-$TS.sql.sha256"
```

> `release.sh` 之后还会**再做一次**自己的备份（`release-reports/before-upgrade-<时间戳>.sql`）。两层备份是刻意的：手工备份用于人工回滚，自动备份是发布流程的凭据。

### 4.1 备份恢复演练（可选但强烈建议）

用**独立容器、独立端口、不挂生产卷**把刚做的手工备份恢复一次，核对行数与 §2.2 基线一致：

```bash
docker run -d --name restore-drill -e POSTGRES_DB=exam_system -e POSTGRES_USER=postgres \
  -e POSTGRES_PASSWORD=drill-only-password -p 127.0.0.1:15432:5432 \
  epcs-postgres-pgvector:16-alpine-0.8.6
# 等待 ready（docker exec restore-drill pg_isready -U postgres -d exam_system）
docker exec -i restore-drill psql -U postgres -d exam_system < "$BACKUP_DIR/before-upgrade-manual-$TS.sql"
docker exec restore-drill psql -U postgres -d exam_system -tAc "select count(*) from users"
docker rm -f restore-drill      # 演练容器用完即删；与生产卷无任何关系
```

---

## 5. 阶段 C：更换数据库容器到 pgvector 镜像（保留数据卷）

这一步只换**镜像**，不动数据：

```bash
# 确认 .env 里 POSTGRES_IMAGE 为空，或等于 manifest 的 database_image
grep -E '^POSTGRES_IMAGE=' .env || echo "未设置（使用 compose 默认 pgvector 镜像，OK）"

docker compose up -d --no-build --force-recreate db
# ↑ 只重建 db 容器，pgdata 卷原样挂载，数据不动
```

验证：

```bash
docker compose ps db
docker inspect --format '{{.Image}}' $(docker compose ps -q db)     # 必须等于 manifest 的 database_image_id
docker compose exec -T db pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from users"'   # 与基线一致
```

此时 `vector` 扩展**还不存在**（要到迁移 `032` 才创建），这是正常的。

> 若这一步失败：数据卷未动，可回退为 `POSTGRES_IMAGE=postgres:16-alpine docker compose up -d --force-recreate db` 恢复旧容器，再排查。**此时尚未迁移，回退安全。**

---

## 6. 阶段 D：执行迁移（`release.sh` 全流程）

```bash
bash scripts/release.sh --package-dir "$PACKAGE"
```

它会按顺序做（失败即停）：

| 步骤 | 动作 | 失败后果 |
|---|---|---|
| 0 | manifest 校验 + 三镜像身份核对（含**运行中 db 容器真实 image ID**） | 未停机、未写库，直接退出 |
| 1 | 停 backend + frontend | — |
| 2 | 自动备份到 `release-reports/before-upgrade-<ts>.sql` 并校验非空 | 不迁移 |
| 3 | 明确不构建镜像（只用包内已 load 镜像） | — |
| 4 | `release-check --phase database`：镜像内 baked commit 预检 → 库名/起点 `014`/磁盘/重复 session 预检 → `alembic upgrade head`（014→044）→ attempt bank 快照回填（先 dry-run）→ `answer_facts` 回填 → 只读对账 → 终点 `044` 复核 | **应用不会被启动**；按报告定位 |
| 5 | 流量门禁：`frontend` 保持停止，`backend` 只绑 `127.0.0.1` 做只读探针（401→管理员纯读登录→身份绑定→只读列表） | 应用下线，LAN 入口从未打开 |
| 5d | 探针通过后才恢复默认绑定并开放 LAN | — |

关心的输出行：

```text
[release] database image identity verified: ...
[release] 1/5 stopping backend/frontend...
[release] 2/5 database backup...
[release] 4/5 release-check --phase database...
[release] service probe passed - opening the LAN entry...
[release] DONE
```

报告落在 `release-reports/`：`release-database-<ts>.json`、`release-service-<ts>.json`。**两个 JSON 必须留存归档。**

常见可预期拒绝（都不是事故）：

| 报错 | 含义 | 处理 |
|---|---|---|
| `database image ... is not loaded` | 包内 db 镜像没 load | 回 §3.3 |
| `running db container uses image ...` | 还没换 db 容器 | 回 §5 |
| `database is at '014' ...` 之外 | 起点不是 014 | 停，见 §9.2 |
| `duplicate_session_ids` | 024 迁移会拒绝的历史重复数据 | 按报告样本修数据后再跑 |
| `unresolved attempts ... threshold 0` | 回填无法归属的记录数 > 0 | 按报告 `unresolved_ids` 处理；确需容忍要有书面风险接受 |

---

## 7. 阶段 E：验收

### 7.1 数据库口径

```bash
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "
select ''alembic=''||version_num from alembic_version
union all select ''vector=''||extversion from pg_extension where extname=''vector''
union all select ''users=''||count(*) from users
union all select ''questions=''||count(*) from questions
union all select ''attempts=''||count(*) from attempts
union all select ''practice=''||count(*) from practice_attempts
union all select ''wrongs=''||count(*) from wrongs"'
```

期望：`alembic=044`、`vector=0.8.6`，其余行数与 §2.2 基线**逐项一致**。

### 7.2 服务与业务

- 登录页可打开、能登录（LAN 已开放）
- 题库/题目列表可读
- 做一次真实练习提交（维护窗口内一次冒烟即可），确认判分与错题记录正常
- **AI 开关保持关闭**：确认 `.env` 中相关开关仍为关（本次升级不启用 AI）
- `docker compose logs --tail=100 backend` 无异常堆栈
- 检查 `about/health` 类只读接口返回正常

### 7.3 归档

```bash
mkdir -p ~/acceptance-archive/exam-system/$TS
cp -a release-reports/*.json "$PACKAGE/manifest.json" "$BACKUP_DIR"/*"$TS"* ~/acceptance-archive/exam-system/$TS/
```

---

## 8. 回滚预案

### R1 迁移前失败（包/镜像/备份/身份检查）

**零写入**。修复后重跑即可；数据库仍是 `014`，应用容器没动。

### R2 迁移中失败（`release_check` 非 0）

应用不会被启动。先看报告定位，再选：

```bash
# 1) 看当前实际版本（判断是否已部分升级）
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"'
```

- 若仍是 `014`：按报告修数据/参数后重跑 `release.sh`。
- 若已是中间版本：**不要手工改版本号**。按下面恢复：

```bash
docker compose stop backend frontend
bash scripts/restore.sh -i "$BACKUP_DIR/before-upgrade-manual-$TS.sql"     # 交互确认后有 5 秒倒计时
# 恢复后用旧镜像起应用（旧 app 镜像在 §3.2 已保存）：
docker load -i "$BACKUP_DIR/rollback-app-images-$TS.tar"
POSTGRES_IMAGE=postgres:16-alpine docker compose up -d --no-build db backend frontend
```

> `restore.sh` 会**整库替换**，只能在确认备份可恢复后、且应用停止时使用。

### R3 迁移成功但业务异常

两种选择：

1. **只回滚应用**（推荐先试）：schema 是 expand-only（只加表/列/扩展），旧应用通常能继续跑在新 schema 上：
   ```bash
   docker load -i "$BACKUP_DIR/rollback-app-images-$TS.tar"
   docker compose up -d --no-build backend frontend   # 注意 tag 会被旧镜像重新占用
   ```
2. **连数据库一起回到 014**：执行 R2 的恢复步骤。数据会回到备份时点，请评估丢失窗口。

---

## 9. 附录

### 9.1 完整命令序列（可直接复制，注意替换变量）

```bash
cd /opt/exam-practice-system
PACKAGE=/opt/upgrade-20261023/migration_package
BACKUP_DIR=/opt/exam-practice-backups
TS=$(date +%Y%m%d-%H%M%S)
mkdir -p "$BACKUP_DIR"

# A 包校验（用包内自带校验器）+ 旧镜像保全 + 解包源码 + 导入
mkdir -p /tmp/pkgcheck
tar -xf "$PACKAGE/exam-system-source.tar" -C /tmp/pkgcheck scripts/verify_release_manifest.py
python3 /tmp/pkgcheck/scripts/verify_release_manifest.py "$PACKAGE/manifest.json"
docker save exampracticesystem-backend:latest exampracticesystem-frontend:latest -o "$BACKUP_DIR/rollback-app-images-$TS.tar"
tar -xf "$PACKAGE/exam-system-source.tar" -C .
docker load -i "$PACKAGE/postgres-pgvector-16-alpine.tar"
docker load -i "$PACKAGE/exam-backend.tar"
docker load -i "$PACKAGE/exam-frontend.tar"

# B 停机 + 手工备份
docker compose stop backend frontend
bash scripts/backup.sh --output "$BACKUP_DIR/before-upgrade-manual-$TS.sql"
test -s "$BACKUP_DIR/before-upgrade-manual-$TS.sql"

# C 换 db 容器（保留数据卷）
docker compose up -d --no-build --force-recreate db
docker inspect --format '{{.Image}}' $(docker compose ps -q db)

# D 迁移（自动备份 + release-check + 流量门禁）
bash scripts/release.sh --package-dir "$PACKAGE"
```

### 9.2 已知边界（务必先读）

1. **起点默认 `014`，可显式声明其他起点**：`release.sh` 已支持 `--expect-revision <rev>`（默认 `014`），
   它会透传给 `release_check`，与库内实际版本精确比对；不一致仍拒绝（不放宽校验）。因此：
   - 线上 `014` → 本线路图**默认参数直接适用**；
   - 本机预发布实例是 `030` → 用 `--expect-revision 030` 走同一车道（Q145 已实施）。
2. **真实副本演练在线上原地做**（数据不出机）：用 §3.5 的 `scripts/onsite_014_copy_drill.sh`。该脚本已在本机预发布实例（`030` 起点）实跑通过：副本 030→044、`vector 0.8.6`、行数一致、且备份可恢复到 030；报告不含业务内容。线上请用默认 `014` 起点跑一次。
3. **Package 演练脚本**（`scripts/verify_release_package.sh`）会临时 untag 再 load 镜像，要求业务栈已停；它适合演练机/已停机场景。
4. **PowerShell 侧未实跑**：本候选的 `.ps1` 只做了静态检查；内网 Linux 路径用 `.sh`。
5. **AI 功能本轮不启用**：升级只建 schema，不打开三个 AI 开关；启用 AI 是后续独立变更。

### 9.3 出问题时的最短处置决策

```text
现在有写入发生吗？
├─ 没有（还没跑 release.sh）        → 修问题重跑，数据未动
└─ 有（已进 release-check / 已部分迁移）
   ├─ 报告说被预检拒绝             → 数据库未写，修数据后重跑
   ├─ 中途失败、版本仍是 014       → 修问题重跑
   └─ 中途失败、版本已推进         → stop 应用 → restore.sh 回备份 → 旧镜像起服务
                                     （禁止手工改 alembic_version）
```
