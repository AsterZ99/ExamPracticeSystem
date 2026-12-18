# 内网升级操作卡：`014 → 047`（迁移包以 `manifest.json` 为准）

> **本卡用途**：把迁移包部署到仍是 `014` 的内网实例并升级到最新版本（`047`），供运维 / 内网 Agent 直接按步骤执行。
> **每次重出包后，包的具体身份以包内 `manifest.json` 为准**，本卡第 0 节的 SHA 是当前包的快照。

## 0. 包信息

> **⚠️ 请以包内 `manifest.json` 为准**：本卡随 `exam-system-source.tar` 分发时，下表显示的是
> **生成该包时**的 build_commit / 镜像 ID / 制品 SHA。由于卡面本身也被打进包，包内卡会**落后一代**
> （下一代身份要等打下一个包时才写入，属自指悖论，无法消除）。升级核对请以包内 `manifest.json`
> 的值为准，切勿仅凭解压出来的卡面判定“包身份不符”。

| 项 | 值 |
|---|---|
| schema_version | 2 |
| build_commit | `263041fdee362b8609e3627253a8d47dbe90b139`（= 263041f） |
| worktree_dirty / production_candidate | `false` / `true` |
| backend_image / id | `exampracticesystem-backend:latest` / `sha256:024834f32d8d4b1b14eed62a7cbe48d535ea50103d2b26682f9bd177dbb20f85` |
| frontend_image / id | `exampracticesystem-frontend:latest` / `sha256:5246b9e8ccbc5a6ffce4b414699c18c4d7e8c88bebcc97196bf08d0150251b16` |
| database_image / id | `epcs-postgres-pgvector:16-alpine-0.8.6` / `sha256:41eb2d49f8bc3850b737628c8dc63fdca4f0074ddeec999b033f45101809f7c4` |

制品与 SHA-256（在 `migration_package/`）：

| 文件 | 大小 | SHA-256 |
|---|---|---|
| `postgres-pgvector-16-alpine.tar` | 111 MB | `a7a3637a935023044a2dab62bc7a08bd6fe8026ce7c95640cd660c6818970ac7` |
| `exam-backend.tar` | 104 MB | `e24bde6139ab1be5d7a2e9ee7dd846189fcb4b1aaae80bef23c4f4ff4f8f45bf` |
| `exam-frontend.tar` | 28 MB | `803ccea24ac9d82fed6a010ec0cc21a127827d9609afdcd3739e13c4aff2abef` |
| `exam-system-source.tar` | 6 MB | `d4c10db4ff3ccab85982996ef0bcb9afd57cf664a734f5cb3f0724c1e0f11b76` |

> 包**不含**真实 `.env`、不含数据库数据。已有实例升级必须沿用目标机自己的 `.env`、Compose 项目名与 `pgdata` 卷。

## 1. 包内 `014 → 047` 迁移流程

包内含完整迁移链与发布工具：

- `alembic/versions/014_… → … → 032_ai_enable_pgvector_extension.py → … → 044_… → 045_statistics_query_indexes.py → 046_ai_proposal_applied_payload.py → 047_ai_proposal_deletions.py`
- `scripts/release.sh`、`scripts/release_check.py`、`scripts/backfill_attempt_bank_snapshots.py`、`scripts/verify_answer_facts.py`
- `scripts/onsite_014_copy_drill.sh`（副本预演，数据不出机）、`scripts/verify_release_package.sh`（包级演练）、`scripts/backup.sh` / `restore.sh`、`scripts/health_watch.sh`

`bash scripts/release.sh --phase database` 默认起点就是 `014`，依次执行：

1. 读 `manifest` 并核对 backend/frontend/database 三镜像身份（image ID / baked commit）
2. 停止 backend/frontend，**自动备份**
3. `release-check --phase database`：precheck(014) → `alembic upgrade head`（014→…→047）→ 回填 → 只读对账 → 047 复核
4. 失败即 **fail-stop**，不写库；通过后才进入 `--phase service`（只绑回环探针 → 开放 LAN）

## 2. 执行清单（Ubuntu，原 Compose 目录）

```bash
PROJECT_DIR=/opt/exam-practice-system
PACKAGE_DIR=<上传后的 migration_package 目录>
BACKUP_DIR=/opt/exam-practice-backups; TS=$(date +%Y%m%d_%H%M%S)
cd "$PROJECT_DIR"
docker compose ps
docker volume ls --filter name=pgdata          # 确认 pgdata 卷存在
mkdir -p "$BACKUP_DIR"

# ① 用【包内】校验器核验完整性（旧机可能没有该脚本）
mkdir -p /tmp/pkgcheck
tar -xf "$PACKAGE_DIR/exam-system-source.tar" -C /tmp/pkgcheck scripts/verify_release_manifest.py
python3 /tmp/pkgcheck/scripts/verify_release_manifest.py "$PACKAGE_DIR/manifest.json"   # 期望 artifacts_verified=4

# ② 保全旧应用镜像（回滚用）
docker save "$(docker compose config --images | grep backend)" \
            "$(docker compose config --images | grep frontend)" \
            -o "$BACKUP_DIR/rollback-app-$TS.tar"

# ③ load 镜像 + 解包源码（更新 scripts/ 与 compose）
docker load -i "$PACKAGE_DIR/postgres-pgvector-16-alpine.tar"
docker load -i "$PACKAGE_DIR/exam-backend.tar"
docker load -i "$PACKAGE_DIR/exam-frontend.tar"
tar -xf "$PACKAGE_DIR/exam-system-source.tar" -C "$PROJECT_DIR"
cd "$PROJECT_DIR" && docker compose config --quiet

# ④ 停机 + 用目标机自身脚本备份（数据不出机）
docker compose stop backend frontend
bash "$PROJECT_DIR/scripts/backup.sh" --output "$BACKUP_DIR/before-upgrade-$TS.sql"
test -s "$BACKUP_DIR/before-upgrade-$TS.sql" || { echo "备份为空，停止"; exit 1; }

# ⑤ 换数据库容器到 pgvector 镜像（只换镜像，pgdata 卷原样保留）
docker compose up -d --no-build --force-recreate db
docker inspect --format '{{.Image}}' "$(docker compose ps -q db)"   # 应= manifest.database_image_id

# ⑥ 包级演练 + 升级（fail-stop 编排，含 precheck / 备份 / 回填 / 对账）
bash "$PROJECT_DIR/scripts/verify_release_package.sh" "$PACKAGE_DIR"
bash "$PROJECT_DIR/scripts/release.sh" --package-dir "$PACKAGE_DIR"

# ⑦ 验收
docker compose ps && docker compose logs --tail=100 backend
```

> **升级前强烈建议先预演**：`bash scripts/onsite_014_copy_drill.sh`（在临时容器里对副本跑完整 database 阶段，输出 `status=pass` 再动真库；数据不出机）。

## 2.1 从 044 / 045 / 046 升级（实例已升过 044、045 或 046 的走这一节）

本卡默认按 `014` 起点写。**若目标实例已经升到 `044`、`045` 或 `046`**，不要用默认
`--expect-revision 014`（`release_check` 会与库内实际版本**精确比对**，不一致直接拒绝），
而是显式声明起点：

```bash
cd "$PROJECT_DIR"
# 若第 2 节第 ⑥ 步已跑过 verify_release_package.sh，可跳过这一行（幂等）
bash scripts/verify_release_package.sh "$PACKAGE_DIR"
bash scripts/release.sh --phase all \
  --expect-revision <库内实际版本，写 044、045 或 046> \
  --build-commit "$(python3 -c "import json;print(json.load(open('$PACKAGE_DIR/manifest.json'))['build_commit'])")" \
  --package-dir "$PACKAGE_DIR" --report-dir release-reports
```

- 第 2 节的 load 镜像/换库镜像/备份步骤不变，只是把 `release.sh` 的起点换成库内实际版本（`044`、`045` 或 `046`）。
- `045` 是纯索引迁移（`CREATE INDEX CONCURRENTLY`，大库按数据量耗时）；`046` 是 `ADD COLUMN`（nullable、无默认，很快）；`047` 是**新建一张表**（`ai_proposal_deletions`，无外键、expand-only，很快）。三者都必须走 `release.sh`
  的停机+备份+对账车道**，不要依赖应用启动自动迁移（启动迁移不做 precheck/对账/流量门禁）。
- 迁移前请先跑一次 `scripts/onsite_014_copy_drill.sh`（或等价副本演练）确认。

## 3. 验收

```bash
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "
select ''alembic=''||version_num from alembic_version
union all select ''vector=''||extversion from pg_extension where extname=''vector''
union all select ''users=''||count(*) from users
union all select ''questions=''||count(*) from questions
union all select ''attempts=''||count(*) from attempts"'
```

期望：`alembic=047`、`vector=0.8.6`，行数与升级前基线一致；随后抽查登录、题库、练习提交、错题、排行榜。

**额外验收（本轮新增）**：

```sql
-- ① 045 索引必须有效（CONCURRENTLY 中断会留下 invalid index）
SELECT indexrelid::regclass, indrelid::regclass FROM pg_index WHERE NOT indisvalid;

-- ② user_id_snapshot 单列查询的数据前提（不为 0 时这些用户的历史看板会消失，需先回填）
SELECT count(*) FROM attempts WHERE user_id IS NOT NULL AND user_id_snapshot IS NULL;
SELECT count(*) FROM practice_attempts WHERE user_id IS NOT NULL AND user_id_snapshot IS NULL;
```

## 3.1 是否开启 facts 读（`STATISTICS_FACT_READS`）——前置条件与 agent 执行清单

**本包不默认开启**（代码/compose 默认 `false`）。开启是**运维决策**，建议由目标机 Agent 在
**副本**上验证后再决定；**未通过就保持 `false`，legacy 照常可用，不影响本次升级**。

### 前置条件（缺一不可）

1. `answer_facts` 有数据：`SELECT count(*) FROM answer_facts;` → **> 0**（此前 `STATISTICS_FACT_WRITES=false`
   的实例通常为 0，需先开双写或回填）。**注意：表非空只是必要条件，不保证完整**——
   部分回填（有行但不全）时后端守卫会放行并返回**少算**的数据；**是否完整必须以下面第 2 步
   `verify_answer_facts` 的全局+逐题库 0 差异为准**，不能仅凭“有数据”就开 READS。
2. **副本**上 `python scripts/verify_answer_facts.py`（全局 + 逐题库）→ **0 差异**；
3. 容量/灰度与回滚预案确认（按团队要求）；
4. 回滚方式：把 `STATISTICS_FACT_READS` 设回 `false` 重启即可（`answer_facts` 为 expand-only，**无需回滚迁移**）。

### Agent 执行清单（在副本/临时容器，不碰生产库）

```bash
# ① 副本库确认 facts 数据量（生产实例此前 writes=false 时通常为 0）
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select count(*) from answer_facts"'

# ② 若为 0/不全：先在副本回填（回填脚本随镜像交付）
docker run --rm --network <副本网络> --entrypoint /bin/sh <backend-image> -c \
  'uv run --no-sync python scripts/backfill_answer_facts.py --kind all'

# ③ parity 对账：全局 + 逐题库都必须 0 差异
docker run --rm --network <副本网络> --entrypoint /bin/sh <backend-image> -c \
  'uv run --no-sync python scripts/verify_answer_facts.py'

# ④ 通过后：生产 .env 设 STATISTICS_FACT_READS=true 并重启 backend；未通过则保持 false
```

> **线上记录（2026-12-16 首次确认，2026-12-18 更新）**：本系统线上实例已开启 `STATISTICS_FACT_READS=true`，
> 统计以 v2 facts 路径运行（已完成回填与 parity 校验，负责人确认）；**2026-12-18 补充确认线上 `STATISTICS_FACT_WRITES` 同样为 `true`**
> （交卷与练习均写 `answer_facts`）。**新部署/新实例仍按本节判定后再开启**，不要照抄线上状态。
> **已在运行且已开启的实例，升级后保持不变**；本节判定主要针对新部署或此前未开启的实例。
>
> **后续方向（2026-12-18 确认，尚未施工）**：计划只保留 facts 读路径并移除 legacy 与两个开关。施工前必须先满足
> 需求池 Q170 的四项前置（parity 换独立基准、升级流程内置回填、facts 不完整时显式报错、写侧 flush 位置）。
> **本节在施工完成前仍然有效**。

### 本包在 READS=false 下的性能边界（重要）

- **个人看板**：缓存 TTL 15→60s 且不再被他人写操作清空 → **明显改善**；
- **列表接口**（题目/练习列表）：真分页 → **明显改善**；
- **学情分析 / 排行榜 / 管理员看板**：仍为全量物化 + Python 聚合（O(全站历史)），
  **明显改善依赖开启 READS**（见本节判定）或后续 SQL 下推；不开 READS 时只有缓存 TTL 的边际改善。

### 与升级的关系

- 升级流程（`014/044/045/046 → 047`）**不依赖** `READS`，可以先升级、后评估再开；
- 运行时保护：若误开且 `answer_facts` 为空，后端会**自动回退 legacy** 并记录 error（不会静默 0，也不会比现在更慢/更错）；
- 本包在 `READS=false` 下已包含缓存失效收窄、列表真分页、facts 空回退等优化，**不开 facts 也有收益**。

## 4. 回滚

| 情形 | 动作 |
|---|---|
| R1 迁移在执行中失败（release.sh fail-stop，未提交） | 修因后重跑 `release.sh`；库通常仍在 014（或已停在前一步），以 `release-check` 报告为准 |
| R2 迁移后业务异常 | `bash scripts/restore.sh --input "$BACKUP_DIR/before-upgrade-$TS.sql"` 回放备份，再 `docker load` 旧镜像并 `docker compose up -d --force-recreate backend frontend`（保留卷） |
| R3 应用镜像问题 | 用 `$BACKUP_DIR/rollback-app-$TS.tar` 恢复旧应用镜像重建；db 与卷不动 |

## 5. 故障处置

- **`032` 报 `extension "vector" is not available`**：db 还是 stock 镜像。先换成包内 pgvector 镜像（第⑤步），再重启 backend（启动会自动重试迁移；Q147 会在迁移前自动备份）。
- **启动报“检测到未完成的数据库恢复标记”**：上次恢复/迁移异常中断。人工确认数据库状态后，删除备份卷里的 `.restore-in-progress.json` 再启动。
- **恢复/迁移期间业务返回 503**：维护模式属预期，等待完成或查看恢复任务进度。
- **宿主重启后容器 `Restarting`、容器无网络**：`docker compose up -d --force-recreate backend frontend`（db 与卷不动）；启用 AI worker 时一并 `worker`。用 `scripts/health_watch.sh` 做可用性巡检。

## 6. 红线

1. 沿用目标机原 `.env`、Compose 项目名、`pgdata` 卷；不要用包内 `.env.example` 覆盖。
2. **禁止** `docker compose down -v` / `--volumes` / 删除 `pgdata` 卷。
3. **升级场景不要跑 `restore.sh`**（仅新部署或明确恢复时用）；升级前只做 `backup.sh`。
4. 必须先换 **pgvector db 镜像**，并确认运行镜像 ID = `manifest.database_image_id`。
5. 不要手工 `stamp alembic_version`，也不要手工 `create extension` 绕过迁移。
6. 升级前务必确认 `before-upgrade-*.sql` 非空；建议先跑 `onsite_014_copy_drill.sh`。
