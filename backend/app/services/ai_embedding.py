"""llama.cpp（OpenAI 兼容）Embedding 客户端与闸门（`AiMcpIntegration.md` §5.5、§7.3）。

三件事，只有这三件：

1. **闸门**：`AI_EMBEDDING_ENABLED` 的读点在这里（服务层），不在路由层 ——
   P2 不新增 REST 接口，检索能力经 MCP 暴露（P3），所以没有"整块接口 503"这种表现。
2. **契约校验**：维度、响应条数、数值有限性。任何一条不满足都返回**结构化错误**，
   并且**不写任何东西**（§7.3；§5.5「禁止截断或补零」）。
3. **重试**：超时、连接断开、5xx、条数不符、非有限数值都可重试（AC-AI-10）。
   维度不符**不可重试** —— 那是配置问题，重试只会浪费时间并掩盖它。

为什么用 `urllib` 而不是装 `httpx`：仓库至今没有任何 HTTP 客户端依赖，
接口层测试也是刻意避开 httpx 的。为一个 OpenAI 兼容的单端点引入新依赖不划算，
标准库已经够用（能设超时、能读状态码、能区分网络故障与协议故障）。

**为什么 `EMBEDDING_BASE_URL` 留空就报错而不是回落 localhost**：见 `config.py` 的注释。
"没配就悄悄连本机"在生产上极难发现。
"""

from __future__ import annotations

import http.client
import json
import math
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from app.core.config import settings
from app.models.embedding import EMBEDDING_DIMENSION

#: 显式**不走**环境代理。Embedding 服务是内网/本机进程，宿主或 CI 的
#: `HTTP_PROXY` 会把局域网请求交给代理（拿回 407/502，甚至把 DNS 失败
#: 变成 HTTP 错误）；更隐蔽的是 `urllib.request.urlopen` 会**缓存**首次
#: 调用时构建的全局 opener，之后再改环境变量对它无效 —— 用空
#: `ProxyHandler` 显式建一个私有 opener，客户端行为就与调用环境无关。
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

#: 结构化错误码。调用方（检索服务、任务体）按码分支，不解析文案。
EMBEDDING_DISABLED = "EMBEDDING_DISABLED"
EMBEDDING_NOT_CONFIGURED = "EMBEDDING_NOT_CONFIGURED"
EMBEDDING_DIMENSION_MISMATCH = "EMBEDDING_DIMENSION_MISMATCH"
EMBEDDING_TIMEOUT = "EMBEDDING_TIMEOUT"
EMBEDDING_UNREACHABLE = "EMBEDDING_UNREACHABLE"
EMBEDDING_HTTP_ERROR = "EMBEDDING_HTTP_ERROR"
EMBEDDING_INVALID_RESPONSE = "EMBEDDING_INVALID_RESPONSE"
EMBEDDING_COUNT_MISMATCH = "EMBEDDING_COUNT_MISMATCH"
EMBEDDING_NON_FINITE = "EMBEDDING_NON_FINITE"

#: 一次请求最多尝试几次（含首次）。§14.1 没有这一项：它是实现细节，
#: 不是部署参数；真需要调的时候再提上来。
MAX_ATTEMPTS = 3

#: 两次尝试之间的退避。测试注入 `sleep=lambda _: None` 跳过等待。
RETRY_BACKOFF_SECONDS: tuple[float, ...] = (0.5, 1.0)


class EmbeddingError(RuntimeError):
    """Embedding 调用的结构化失败。`retryable` 决定调用方要不要重试。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        context: dict[str, object] | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.context = context or {}
        self.retryable = retryable

    def as_dict(self) -> dict[str, object]:
        return {"code": self.code, "message": str(self), "context": self.context}


@dataclass(frozen=True)
class EmbeddingConfig:
    """一次调用真正要用的那几项；把 settings 的读取收敛到一处，便于测试替换。"""

    base_url: str
    model: str
    dimension: int
    batch_size: int
    max_concurrent: int
    timeout_seconds: float
    enabled: bool


@dataclass(frozen=True)
class EmbeddingBatch:
    """一次批量调用的结果，带自己那段耗时（§7.3 要求单独记录 `embedding_ms`）。"""

    vectors: list[list[float]]
    embedding_ms: float


def load_config() -> EmbeddingConfig:
    return EmbeddingConfig(
        base_url=settings.EMBEDDING_BASE_URL.strip(),
        model=settings.EMBEDDING_MODEL,
        dimension=settings.EMBEDDING_DIMENSION,
        batch_size=settings.EMBEDDING_BATCH_SIZE,
        max_concurrent=settings.EMBEDDING_MAX_CONCURRENT,
        timeout_seconds=settings.EMBEDDING_TIMEOUT_SECONDS,
        enabled=settings.AI_EMBEDDING_ENABLED,
    )


def require_available(config: EmbeddingConfig | None = None) -> EmbeddingConfig:
    """闸门 + 配置自洽性检查。任何一条不满足就抛结构化错误。

    这里顺带把**配置维度与数据库列契约**对齐：`settings.EMBEDDING_DIMENSION`
    与 `app/models/embedding.py` 的 `EMBEDDING_DIMENSION` 不一致时直接拒绝，
    而不是等 PostgreSQL 报 `expected 2560 dimensions, not N`
    —— 后者的报错点离真正的原因（改配置的人改错了）隔了很远。
    """

    effective = config or load_config()
    if not effective.enabled:
        raise EmbeddingError(
            EMBEDDING_DISABLED,
            "Embedding 功能未启用（AI_EMBEDDING_ENABLED=false）",
            context={"setting": "AI_EMBEDDING_ENABLED"},
        )
    if not effective.base_url:
        raise EmbeddingError(
            EMBEDDING_NOT_CONFIGURED,
            "未配置 EMBEDDING_BASE_URL，拒绝猜测模型地址（含 /v1 的根地址）",
            context={"setting": "EMBEDDING_BASE_URL"},
        )
    if effective.dimension != EMBEDDING_DIMENSION:
        raise EmbeddingError(
            EMBEDDING_DIMENSION_MISMATCH,
            f"EMBEDDING_DIMENSION={effective.dimension} 与数据库列 halfvec({EMBEDDING_DIMENSION}) "
            "不一致；禁止截断或补零（§5.5），请改配置或迁移后重新验收",
            context={
                "setting": "EMBEDDING_DIMENSION",
                "configured": effective.dimension,
                "column": EMBEDDING_DIMENSION,
            },
        )
    return effective


# --------------------------------------------------------------------------- HTTP


def _endpoint(base_url: str) -> str:
    return f"{base_url.rstrip('/')}/embeddings"


def _post_once(url: str, payload: dict, timeout: float) -> dict:
    """发一次请求并做**协议层**校验；把不同故障翻译成带码的 `EmbeddingError`。"""

    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with _OPENER.open(request, timeout=timeout) as response:  # noqa: S310 - 地址来自配置
            raw = response.read()
    except urllib.error.HTTPError as exc:
        # 5xx / 429 是服务端侧的临时故障，值得重试；其余 4xx 是客户端问题，重试无意义。
        retryable = exc.code >= 500 or exc.code == 429
        raise EmbeddingError(
            EMBEDDING_HTTP_ERROR,
            f"Embedding 服务返回 HTTP {exc.code}",
            context={"status_code": exc.code},
            retryable=retryable,
        ) from exc
    except TimeoutError as exc:
        raise EmbeddingError(
            EMBEDDING_TIMEOUT,
            f"Embedding 请求超时（{timeout}s）",
            context={"timeout_seconds": timeout},
            retryable=True,
        ) from exc
    except (ConnectionError, http.client.HTTPException) as exc:
        # 对端在读完请求之后直接关连接时，urllib **不会**把它包成 URLError，
        # 而是让 `http.client.RemoteDisconnected` 原样冒出来（它同时是
        # ConnectionResetError 与 BadStatusLine 的子类）。这一条必须单独接住，
        # 否则"服务端进程没了"会变成一个谁也看不懂的裸异常。
        raise EmbeddingError(
            EMBEDDING_UNREACHABLE,
            f"Embedding 服务在响应前断开：{type(exc).__name__}: {exc}",
            context={"reason": type(exc).__name__},
            retryable=True,
        ) from exc
    except urllib.error.URLError as exc:
        # URLError 也包住 socket 超时（reason 是 TimeoutError），两者都要能重试。
        reason = getattr(exc, "reason", exc)
        timed_out = isinstance(reason, TimeoutError)
        raise EmbeddingError(
            EMBEDDING_TIMEOUT if timed_out else EMBEDDING_UNREACHABLE,
            f"Embedding 服务不可达：{reason}",
            context={"reason": str(reason)},
            retryable=True,
        ) from exc

    try:
        parsed = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise EmbeddingError(
            EMBEDDING_INVALID_RESPONSE,
            "Embedding 服务返回的不是合法 JSON",
            context={"body_head": raw[:200].decode("utf-8", "replace")},
            retryable=True,
        ) from exc
    if not isinstance(parsed, dict):
        raise EmbeddingError(
            EMBEDDING_INVALID_RESPONSE,
            f"Embedding 响应顶层应为对象，实际是 {type(parsed).__name__}",
            retryable=True,
        )
    return parsed


def _vectors_from_response(parsed: dict, expected_count: int, dimension: int) -> list[list[float]]:
    """从响应里取出向量，并校验条数、维度、有限性（§7.3）。"""

    data = parsed.get("data")
    if not isinstance(data, list):
        raise EmbeddingError(
            EMBEDDING_INVALID_RESPONSE,
            "Embedding 响应缺少 data 数组",
            context={"keys": sorted(parsed.keys())},
            retryable=True,
        )
    if len(data) != expected_count:
        raise EmbeddingError(
            EMBEDDING_COUNT_MISMATCH,
            f"Embedding 响应条数 {len(data)} 与请求条数 {expected_count} 不符",
            context={"expected": expected_count, "actual": len(data)},
            retryable=True,
        )

    # 服务端可能乱序返回；`index` 存在时以它为准，否则按位置。
    ordered = sorted(
        enumerate(data),
        key=lambda pair: (
            pair[1].get("index") if isinstance(pair[1], dict) and "index" in pair[1] else pair[0]
        ),
    )
    vectors: list[list[float]] = []
    for position, item in ordered:
        if not isinstance(item, dict) or not isinstance(item.get("embedding"), list):
            raise EmbeddingError(
                EMBEDDING_INVALID_RESPONSE,
                f"第 {position} 项缺少 embedding 数组",
                retryable=True,
            )
        try:
            vector = [float(value) for value in item["embedding"]]
        except (TypeError, ValueError) as exc:
            raise EmbeddingError(
                EMBEDDING_INVALID_RESPONSE,
                f"第 {position} 项含非数值元素：{exc}",
                retryable=True,
            ) from exc
        if len(vector) != dimension:
            raise EmbeddingError(
                EMBEDDING_DIMENSION_MISMATCH,
                f"第 {position} 项维度为 {len(vector)}，期望 {dimension}；"
                "禁止截断或补零（§5.5）",
                context={"expected": dimension, "actual": len(vector)},
            )
        if any(not math.isfinite(value) for value in vector):
            raise EmbeddingError(
                EMBEDDING_NON_FINITE,
                f"第 {position} 项含 NaN/Inf，不能入库",
                retryable=True,
            )
        vectors.append(vector)
    return vectors


def embed_texts(
    texts: Sequence[str],
    *,
    config: EmbeddingConfig | None = None,
    sleep: Callable[[float], None] | None = None,
    post=None,
) -> EmbeddingBatch:
    """把一批文本送去算向量；内部按 `EMBEDDING_BATCH_SIZE` 切分并**保持输入顺序**。

    `sleep` 与 `post` 只供测试注入：前者跳过退避等待，后者替换传输层。
    """

    effective = require_available(config)
    if not texts:
        return EmbeddingBatch(vectors=[], embedding_ms=0.0)

    wait = sleep or time.sleep
    send = post or _post_once
    url = _endpoint(effective.base_url)
    batches = [
        list(texts[start : start + effective.batch_size])
        for start in range(0, len(texts), effective.batch_size)
    ]

    def run_batch(batch: list[str]) -> list[list[float]]:
        last: EmbeddingError | None = None
        for attempt in range(MAX_ATTEMPTS):
            try:
                parsed = send(
                    url,
                    {"input": batch, "model": effective.model},
                    effective.timeout_seconds,
                )
                return _vectors_from_response(parsed, len(batch), effective.dimension)
            except EmbeddingError as exc:
                last = exc
                # 不可重试的错误（维度不符、配置问题）立刻上抛，不要用重试掩盖它。
                if not exc.retryable or attempt == MAX_ATTEMPTS - 1:
                    raise
                wait(RETRY_BACKOFF_SECONDS[min(attempt, len(RETRY_BACKOFF_SECONDS) - 1)])
        raise last  # pragma: no cover - 循环内必然 return 或 raise

    started = time.perf_counter()
    if effective.max_concurrent <= 1 or len(batches) == 1:
        # 并发为 1（初始值）时不必开线程池，顺序跑即可，也更容易读栈。
        vectors = [vector for batch in batches for vector in run_batch(batch)]
    else:
        # 顺序由 map 保证，与完成顺序无关 —— 向量必须与输入文本一一对应。
        with ThreadPoolExecutor(max_workers=effective.max_concurrent) as pool:
            vectors = [vector for group in pool.map(run_batch, batches) for vector in group]
    elapsed_ms = (time.perf_counter() - started) * 1000.0

    if len(vectors) != len(texts):
        raise EmbeddingError(
            EMBEDDING_COUNT_MISMATCH,
            f"汇总后条数 {len(vectors)} 与请求条数 {len(texts)} 不符",
            context={"expected": len(texts), "actual": len(vectors)},
            retryable=True,
        )
    return EmbeddingBatch(vectors=vectors, embedding_ms=elapsed_ms)


def embed_query(text: str, *, config: EmbeddingConfig | None = None, **kwargs) -> tuple[list[float], float]:
    """查询向量走**单条请求**（§7.3），返回 (向量, 耗时毫秒)。"""

    batch = embed_texts([text], config=config, **kwargs)
    return batch.vectors[0], batch.embedding_ms


def probe_dimension(*, config: EmbeddingConfig | None = None, **kwargs) -> int:
    """§5.5 的维度探针：拿模型实际输出说话。

    探针是「写索引之前的许可」——`ai_indexing` 在开始批量写向量前会先调它一次，
    而不是假设配置里的 2560 就是真的。

    注意它的语义：**只会在实测维度与配置一致时返回**，不一致时抛
    `EMBEDDING_DIMENSION_MISMATCH` 并在 context 里带上实测值。所以调用方拿到的
    不是"随便测出来的一个数"，而是"已验证与列契约一致的数" —— 这正是 AC-AI-09
    要的「探针通过后才允许写索引，维度不符明确失败」。
    """

    batch = embed_texts(["维度探针"], config=config, **kwargs)
    return len(batch.vectors[0])
