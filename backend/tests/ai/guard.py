"""AI 测试环境的隔离守卫。

对应 `docs/requirements/AiMcpIntegration.md` AC-AI-03：
「测试环境无法连接生产数据库或生产原文目录」。

这里的做法不是"靠人记住别连错"，而是把**目标身份**写成可断言的规则，
让连错目标这件事在建立连接之前就失败：

- 数据库：主机必须是回环地址、库名必须精确等于测试库名、
  且不得命中已知的生产库名（`exam_system`）。
- 存储根：不得等于配置里的生产存储根（`SOURCE_STORAGE_ROOT`），
  也不得落在容器专用路径 `/data/...` 上 —— 测试一律用临时目录。

守卫只做纯字符串/路径判断，不建立任何连接，因此可以在没有数据库的
机器上单测（见 `test_isolation_guard.py`）。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

AI_TEST_DATABASE_URL_ENV = "AI_TEST_DATABASE_URL"

#: 测试库名。`docker-compose.ai-test.yml` 里的 POSTGRES_DB 必须与它一致。
EXPECTED_DATABASE_NAME = "exam_system_ai_test"

#: 测试库只允许出现在回环地址上（容器名 `db`、局域网地址一律拒绝）。
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

#: 已知的生产库名，命中即拒绝。
PRODUCTION_DATABASE_NAMES = frozenset({"exam_system"})

#: 容器内的生产原文目录前缀，测试不得使用。
CONTAINER_ONLY_PATH_PREFIX = "/data/"

_ALLOWED_SCHEMES = frozenset({"postgresql", "postgres"})


@dataclass(frozen=True)
class DatabaseTarget:
    """从 DATABASE_URL 解析出来的目标身份。"""

    scheme: str
    host: str
    port: int | None
    database: str
    user: str


def parse_database_url(url: str) -> DatabaseTarget:
    """解析 DATABASE_URL；不可解析的部分返回空字符串而不是抛异常。"""

    parts = urlsplit(url.strip())
    return DatabaseTarget(
        scheme=parts.scheme,
        host=parts.hostname or "",
        port=parts.port,
        database=(parts.path or "").lstrip("/"),
        user=parts.username or "",
    )


def check_database_target(
    url: str,
    *,
    expected_database: str = EXPECTED_DATABASE_NAME,
) -> list[str]:
    """返回拒绝理由列表；空列表表示"这个目标是允许的隔离测试库"。"""

    problems: list[str] = []
    if not url or not url.strip():
        problems.append(f"{AI_TEST_DATABASE_URL_ENV} 为空；AI 测试必须显式指定隔离测试库")
        return problems

    target = parse_database_url(url)
    if target.scheme not in _ALLOWED_SCHEMES:
        problems.append(f"scheme 必须是 postgresql，实际是 '{target.scheme or '<空>'}'")
    if not target.host:
        problems.append("URL 里没有主机")
    elif target.host not in ALLOWED_HOSTS:
        problems.append(
            f"主机必须是回环地址 {sorted(ALLOWED_HOSTS)}，实际是 '{target.host}'"
            "（容器名 db 或局域网地址都说明它不是隔离测试库）"
        )
    if not target.database:
        problems.append("URL 里没有库名")
    else:
        if target.database in PRODUCTION_DATABASE_NAMES:
            problems.append(f"库名 '{target.database}' 是已知的生产库名，拒绝连接")
        if target.database != expected_database:
            problems.append(f"库名必须是 '{expected_database}'，实际是 '{target.database}'")
    return problems


def check_storage_root(candidate: str | Path, *, production_root: str | Path) -> list[str]:
    """返回拒绝理由列表；空列表表示"这个存储根可以作为测试临时根"。"""

    problems: list[str] = []
    raw = str(candidate).strip()
    if not raw:
        problems.append("存储根为空")
        return problems

    if raw.startswith(CONTAINER_ONLY_PATH_PREFIX):
        problems.append(
            f"存储根 '{raw}' 是容器内路径（{CONTAINER_ONLY_PATH_PREFIX}…），"
            "测试环境不可能挂载到它，按隔离要求拒绝"
        )

    resolved = Path(raw)
    prod = Path(str(production_root))
    if resolved == prod:
        problems.append(f"存储根等于生产存储根 '{prod}'，拒绝")
    else:
        # 生产根的父目录同样危险：往上一级写就可能落进生产目录树。
        for parent in prod.parents:
            if resolved == parent:
                problems.append(f"存储根 '{resolved}' 是生产存储根 '{prod}' 的父目录，拒绝")
                break
    return problems


def require_ai_test_target(
    url: str | None = None,
    *,
    environ: dict[str, str] | None = None,
) -> DatabaseTarget:
    """取出并校验 AI 测试库目标；不合格时抛 RuntimeError（附全部理由）。"""

    import os

    env = environ if environ is not None else dict(os.environ)
    effective = url if url is not None else env.get(AI_TEST_DATABASE_URL_ENV, "")
    problems = check_database_target(effective)
    if problems:
        raise RuntimeError(
            f"AI 测试环境的目标不合格（{AI_TEST_DATABASE_URL_ENV}）：\n  - " + "\n  - ".join(problems)
        )
    return parse_database_url(effective)
