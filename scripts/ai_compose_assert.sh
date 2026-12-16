#!/usr/bin/env bash
# Q51 / AUD-AI-01 + Q52 / AUD-AI-02：断言**生效的**生产 compose 配置满足两条 AI 前提。
#
# 为什么校验"渲染结果"而不是 compose 文件原文：注释里出现卷名、或者某个服务名恰好
# 相似，都会让 grep 原文产生假阳性/假阴性。只有 `docker compose config` 的输出才是
# 真正会跑起来的那份配置。（同口径的先例：scripts/ai_test_env.sh 的 assert_compose_file。）
#
# 判据：
#   1. 每个声明了 SOURCE_STORAGE_ROOT 的服务（backend、以及 profile 下的 worker），
#      都在该路径上**确实有挂载**；配置的存储根与实际挂载点分叉是这条要抓的典型事故。
#   2. 该挂载是持久的 —— 具名卷（named volume）或宿主 bind mount，二者都可；
#      落在容器可写层（即"没有 volumes 条目"）就是 Q51 说的那种会丢原件的配置。
#   3. 该挂载与 db 服务使用的卷**不是同一个** —— 原件不可再生，不能和数据库卷混用。
#   4. 具名卷必须在顶层 `volumes:` 里声明过。
#   5. 任务消费者服务存在（Q52）：没有它，资料任务永远停在 queued。
#
# 注意 `--profile ai-worker`：`docker compose config` 默认**不渲染** profile 隔离的
# 服务，不带上这个 flag 就正好把 worker 漏掉 —— 也就是把第 1、5 条判据变成空转。
#
# 用法：bash scripts/ai_compose_assert.sh
set -u

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

#: worker 所在的 compose profile（见 docker-compose.yml）。
AI_PROFILE="ai-worker"
#: 任务消费者服务的入口命令必须指向这个模块。
WORKER_MODULE="app.ai_worker"

ok()   { printf '  [ok]   %s\n' "$1"; }
note() { printf '  [note] %s\n' "$1"; }
fail() { printf '  [FAIL] %s\n' "$1" >&2; exit 1; }

command -v docker >/dev/null || fail "缺少 docker"
command -v python3 >/dev/null || fail "缺少 python3（用于解析 compose 渲染结果）"

printf '\n=== AI compose 生效配置断言（Q51/AUD-AI-01、Q52/AUD-AI-02）===\n'
note "项目根: $PROJECT_ROOT"

RENDERED=""
if RENDERED="$(docker compose --profile "$AI_PROFILE" config --format json 2>/dev/null)" \
  && [ -n "$RENDERED" ]; then
  ok "docker compose config 渲染成功（含 profile $AI_PROFILE）"
else
  # 没有 .env（例如干净的开发机上）时用占位值渲染：本脚本只校验挂载结构，
  # 不需要任何真实凭据，也不连接任何容器。
  RENDERED="$(POSTGRES_DB=placeholder POSTGRES_USER=placeholder POSTGRES_PASSWORD=placeholder \
    DATABASE_URL=placeholder SECRET_KEY=placeholder ADMIN_PASSWORD=placeholder \
    docker compose --profile "$AI_PROFILE" config --format json 2>/dev/null)" \
    || fail "docker compose config 渲染失败；先确认 docker 可用且仓库根有可渲染的 compose"
  [ -n "$RENDERED" ] || fail "docker compose config 输出为空"
  note "未找到可用的 .env，已用占位值渲染（只校验挂载结构，不读真实凭据）"
fi

# 渲染结果落成临时文件再交给 python：**不能**用 `printf ... | python3 - <<'PY'` ——
# heredoc 会顶掉管道，python 的脚本与数据会抢同一个 stdin。
CONFIG_JSON="$(mktemp -t ai-compose-config-XXXXXX.json)"
trap 'rm -f "$CONFIG_JSON"' EXIT
printf '%s' "$RENDERED" > "$CONFIG_JSON"

python3 - "$CONFIG_JSON" "$WORKER_MODULE" <<'PY'
import json
import sys

path = sys.argv[1]
worker_module = sys.argv[2]
with open(path, encoding="utf-8") as handle:
    raw = handle.read()
try:
    config = json.loads(raw)
except json.JSONDecodeError as exc:
    print(f"  [FAIL] 渲染结果不是合法 JSON：{exc}")
    raise SystemExit(1)

failures: list[str] = []


def fail(message: str) -> None:
    failures.append(message)


services = config.get("services") or {}
# 凡是声明了 SOURCE_STORAGE_ROOT 的服务都会读写原件，因此都必须挂到同一个持久化卷上
# —— 少一个就会出现"backend 写进去、worker 读不到"的静默故障。
targets = {
    name: (service.get("environment") or {}).get("SOURCE_STORAGE_ROOT")
    for name, service in services.items()
    if isinstance(service, dict)
    and (service.get("environment") or {}).get("SOURCE_STORAGE_ROOT")
}
if not targets:
    fail("没有任何服务声明 SOURCE_STORAGE_ROOT，无法确定原件目录")
    print("\n".join(f"  [FAIL] {m}" for m in failures))
    raise SystemExit(1)

db_volumes = {
    m.get("source")
    for m in (services.get("db") or {}).get("volumes") or []
    if isinstance(m, dict)
}
declared_volumes = set(config.get("volumes") or {})

for name, root in sorted(targets.items()):
    service = services[name]
    mounts = service.get("volumes") or []
    print(f"  [ok]   {name}: SOURCE_STORAGE_ROOT = {root}")
    hit = next(
        (m for m in mounts if isinstance(m, dict) and m.get("target") == root),
        None,
    )
    if hit is None:
        rendered = [m.get("target") for m in mounts if isinstance(m, dict)]
        fail(
            f"{name} 在 {root} 上没有任何挂载（现有挂载点：{rendered}）；"
            "原件会落在容器可写层，容器重建即丢失"
        )
        continue

    kind = hit.get("type")
    source = hit.get("source")
    print(f"  [ok]   {name}: {root} <- ({kind}) {source}")
    if kind not in ("volume", "bind"):
        fail(f"{name} 的 {root} 挂载类型是 {kind!r}，既不是具名卷也不是 bind mount")
        continue
    if kind == "volume":
        if source not in declared_volumes:
            fail(f"具名卷 {source!r} 没有在顶层 volumes 里声明")
        else:
            print(f"  [ok]   {name}: 顶层 volumes 已声明 {source!r}")
        if source in db_volumes:
            fail(
                f"{name} 的原件卷 {source!r} 与数据库服务的卷混用；"
                "原件不可再生，必须与数据库卷分开"
            )
        else:
            print(f"  [ok]   {name}: 与 db 卷不重叠（db: {sorted(v for v in db_volumes if v)}）")
    else:
        print(f"  [note] {name}: bind mount 到宿主路径 {source!r}；请确认它在宿主上有备份")

# ---- Q52：任务消费者必须存在 ----
# 判据取"哪个服务的 command 里出现 app.ai_worker"，而不是服务名 ——
# 服务名可以改，入口模块是真正决定"谁去领队列"的东西。
consumers = []
for name, service in services.items():
    if not isinstance(service, dict):
        continue
    command = service.get("command")
    rendered = " ".join(command) if isinstance(command, list) else str(command or "")
    if worker_module in rendered:
        consumers.append(name)
if not consumers:
    fail(
        f"没有任何服务的入口指向 {worker_module}：ai_jobs 里的任务不会有消费者，"
        "资料会永远停在 queued（Q52/AUD-AI-02）"
    )
else:
    print(f"  [ok]   任务消费者: {sorted(consumers)} → {worker_module}")

if failures:
    for message in failures:
        print(f"  [FAIL] {message}", file=sys.stderr)
    raise SystemExit(1)
PY
STATUS=$?

if [ "$STATUS" -ne 0 ]; then
  printf '\n=== COMPOSE ASSERT FAILED ===\n' >&2
  exit 1
fi
printf '\n=== COMPOSE ASSERT PASSED ===\n'
