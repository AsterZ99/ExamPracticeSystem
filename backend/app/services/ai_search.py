"""资料检索服务（`AiMcpIntegration.md` §7；AC-AI-11、AC-AI-12）。

P2 里检索**没有 REST 接口** —— §11.1 的端点清单里没有它，能力经 MCP 的
`search_bank_sources` / `read_source_chunks` 暴露（P3/P4）。所以这一层的产出是
**服务函数**，路由与令牌由 P3 接。

三种模式（§7.1）：

- `keyword`：`ilike` 子串匹配。沿用仓库既有的文本检索口径（`questions.py` 就是这么查的），
  不为了这一处引入 `pg_trgm` / `tsvector` 这类需要额外迁移与调优的东西。
- `semantic`：`halfvec` 余弦距离走 HNSW。
- `hybrid`（默认）：两条腿按排名做 Reciprocal Rank Fusion。

**范围限定是这个模块最重要的一件事**：检索必须同时限定 bank ID 与
「该次审计运行快照里的 source version IDs」。`resolve_scope()` 做的是
**交集，永不并集** —— 快照里后来被解绑的版本查不到，题库后来新绑的版本也查不到
（§7.1「防止跨题库泄露或引用后来新增的资料」，§8.3「旧运行不能自动扩大可访问资料范围」）。

**不可用时不许伪造结果**（§8.3）：没有任何可用资料时抛 `SourceUnavailable`
（码 `BANK_SOURCE_NOT_CONFIGURED` 或对应处理状态），而不是返回空列表让调用方
误以为"查过了，没有证据"。

**降级的三条线，刻意不一样**（AC-AI-12）：

| 请求的模式 | Embedding 不可用时的行为 |
| --- | --- |
| `keyword` | 不需要向量，`degraded=false`，正常返回 |
| `hybrid` | 降级成 keyword，`degraded=true` + 原因码 |
| `semantic` | **抛结构化错误**。调用方明确要语义结果，静默换成关键词等于骗它 |

`degraded_reason` 的取值是错误码字符串：`EMBEDDING_*`（见 `ai_embedding.py`）、
`EMBEDDING_PROFILE_MISSING`（没有 active profile）、`VECTOR_SEARCH_UNSUPPORTED`（方言不支持）。

**一处刻意的不对称，别当成 bug**：`keyword` 模式完全不看 Embedding profile
（它本来就不需要向量），所以 profile 没建好、向量被清空都不影响它；
`hybrid` / `semantic` 则会因为「有 active profile 但某份资料的向量覆盖不完整」
（§8.1 的 `stale`）抛 `SourceUnavailable`。让默认模式在 `stale` 时继续返回关键词结果，
调用方就分不清手里的是语义结果还是降级结果。要纯文本结果就**显式**用 `keyword`。

**覆盖判定的粒度是「版本 → 每一条 chunk」**（Q57/AUD-AI-07）：`ready_source_count`
数的是**完整覆盖**的版本数，不是"有向量就算"的版本数。一个题库绑了三份资料、
其中一份缺向量时，`stale` 但那份缺的**不会**被检索到 —— 缺行的检索结果比明确的
不可用更危险，因为调用方看不出少了一半证据。
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import Float, case, func, literal, or_, select, text
from sqlalchemy.orm import Session

from app.models.bank_source_version import BankSourceVersion
from app.models.embedding import (
    EMBEDDING_DIMENSION,
    ChunkEmbedding,
    EmbeddingProfile,
    HalfVector,
    coerce_vector,
    to_pgvector_literal,
)
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services import ai_embedding
from app.services.ai_embedding import EmbeddingError

MODE_KEYWORD = "keyword"
MODE_SEMANTIC = "semantic"
MODE_HYBRID = "hybrid"
MODES = (MODE_KEYWORD, MODE_SEMANTIC, MODE_HYBRID)

#: §7.2：默认 8 项，最大 20 项。上限是硬约束，传更大值会被夹到 20。
DEFAULT_LIMIT = 8
MAX_LIMIT = 20

#: 摘录上限。§7.2 明确「不得返回整份文档」，所以每项都有硬上限。
MAX_EXCERPT_CHARS = 320

#: RRF 的平滑常数（原论文取 60）。融合只用**排名**，不用原始分数：
#: "命中 5 次"和"余弦距离 0.12"不可比，硬拼权重需要一套没有标注集可调的参数。
RRF_K = 60

#: 单条腿的候选数 = limit × 这个倍数。RRF 只看排名靠前的部分，
#: 取太多徒增扫描量，取太少融合就没意义了。
CANDIDATE_MULTIPLIER = 4

#: 单次查询最多用多少个词做 `ilike`，防止超长查询把 SQL 拼成上百个 OR。
MAX_QUERY_TERMS = 8

#: §8.1 的 `source_status` 取值。
SOURCE_NONE = "none"
SOURCE_PROCESSING = "processing"
SOURCE_READY = "ready"
SOURCE_FAILED = "failed"
SOURCE_STALE = "stale"

BANK_SOURCE_NOT_CONFIGURED = "BANK_SOURCE_NOT_CONFIGURED"

#: 降级原因码：没有启用的 profile / 方言不支持向量算子。
EMBEDDING_PROFILE_MISSING = "EMBEDDING_PROFILE_MISSING"
VECTOR_SEARCH_UNSUPPORTED = "VECTOR_SEARCH_UNSUPPORTED"

#: `ilike` 的转义符。用户输入里的 `%` `_` `\` 必须转义，
#: 否则一个 `%` 就能把检索变成"全表返回"。
_LIKE_ESCAPE = "\\"

#: 版本状态里「还在路上」的那几个（§8.1 的 processing）。
_PENDING_VERSION_STATUSES = ("uploaded", "extracting", "indexing")


class SourceUnavailable(RuntimeError):
    """没有可检索的资料来源。带 §8.1 的处理状态，便于调用方区分原因。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: str,
        context: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.context = context or {}

    def as_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": str(self),
            "status": self.status,
            "context": self.context,
        }


@dataclass(frozen=True)
class BankSourceState:
    """题库的资料状态（§8.1）。P3 的 `get_bank_ai_context` 复用这里的判定。"""

    bank_id: int
    status: str
    #: 绑定的资料**版本**数（可检索性按版本判定，所以按版本计）。
    source_count: int
    ready_source_count: int
    #: 绑定且可检索的版本 ID。
    retrievable_version_ids: tuple[int, ...]
    #: 绑定但不可检索的版本 ID（处理中、失败或 stale）。
    unavailable_version_ids: tuple[int, ...]
    message: str

    def as_dict(self) -> dict[str, object]:
        return {
            "bank_id": self.bank_id,
            "source_status": self.status,
            "source_count": self.source_count,
            "ready_source_count": self.ready_source_count,
            "message": self.message,
        }


@dataclass(frozen=True)
class SearchScope:
    """一次检索被允许触达的范围。构造它的唯一入口是 `resolve_scope()`。"""

    bank_id: int
    source_version_ids: tuple[int, ...]
    profile_id: int | None
    #: 请求的版本里被排除掉的那些（未绑定或未就绪），留档以便排查"为什么没搜到"。
    excluded_version_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class SearchHit:
    """§7.2 的检索项，字段就是规格里列的那些。"""

    document_id: int
    source_version_id: int
    title: str
    chunk_id: int
    locator: dict
    excerpt: str
    keyword_score: float | None
    semantic_score: float | None
    #: 最终排序分。取值随模式变：keyword 是命中词比例，semantic 是余弦相似度，
    #: hybrid 是 RRF 融合分。三者量纲不同，所以**不要跨模式比较这个数**。
    score: float
    rank: int
    #: §7.2 是按**每项**列出 `degraded` 的，所以每项各带一份；
    #: 整体判断用 `SearchOutcome.degraded`。
    degraded: bool
    degraded_reason: str | None

    def as_dict(self) -> dict[str, object]:
        return {
            "document_id": self.document_id,
            "source_version_id": self.source_version_id,
            "title": self.title,
            "chunk_id": self.chunk_id,
            "locator": self.locator,
            "excerpt": self.excerpt,
            "keyword_score": self.keyword_score,
            "semantic_score": self.semantic_score,
            "score": self.score,
            "rank": self.rank,
            "degraded": self.degraded,
            "degraded_reason": self.degraded_reason,
        }


@dataclass(frozen=True)
class SearchOutcome:
    """一次检索的完整结果，含降级状态与分段耗时（§7.2、§7.3）。"""

    bank_id: int
    #: 实际生效的模式。降级时它会变成 `keyword`，`requested_mode` 保留原请求。
    mode: str
    requested_mode: str
    degraded: bool
    degraded_reason: str | None
    source_status: str
    results: list[SearchHit]
    #: 查询向量那一段的耗时（§7.3 要求与 `search_ms` 分开记录）。
    embedding_ms: float
    #: **数据库检索部分**的耗时 —— AC-AI-14 的 P95 < 500ms 说的就是这个数。
    search_ms: float
    total_ms: float
    scope_version_ids: tuple[int, ...] = ()
    excluded_version_ids: tuple[int, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "bank_id": self.bank_id,
            "mode": self.mode,
            "requested_mode": self.requested_mode,
            "degraded": self.degraded,
            "degraded_reason": self.degraded_reason,
            "source_status": self.source_status,
            "embedding_ms": round(self.embedding_ms, 3),
            "search_ms": round(self.search_ms, 3),
            "total_ms": round(self.total_ms, 3),
            "results": [hit.as_dict() for hit in self.results],
        }


# --------------------------------------------------------------------- 范围与状态


def active_profile(db: Session) -> EmbeddingProfile | None:
    """当前的 active profile。§5.5 保证至多一条（部分唯一索引兜底）。"""

    return (
        db.query(EmbeddingProfile)
        .filter(EmbeddingProfile.is_active.is_(True))
        .order_by(EmbeddingProfile.id)
        .first()
    )


def retrievable_version_ids(db: Session) -> tuple[int, ...]:
    """全库「可检索版本」：**已被启用绑定 且 抽取完成**（§8.1 的口径）。

    单独提出来是因为"什么算可检索"有两个消费者：本题库的检索范围
    （`bank_source_state`）与 profile 启用前的覆盖核验
    （`ai_indexing.profile_coverage`，Q57/AUD-AI-07）。放一处，两处口径不会各漂各的。
    """

    rows = (
        db.query(SourceDocumentVersion.id)
        .join(
            BankSourceVersion,
            BankSourceVersion.source_version_id == SourceDocumentVersion.id,
        )
        .filter(
            BankSourceVersion.is_active.is_(True),
            SourceDocumentVersion.status == "ready",
        )
        .distinct()
        .order_by(SourceDocumentVersion.id)
        .all()
    )
    return tuple(int(row[0]) for row in rows)


def bank_source_state(
    db: Session, bank_id: int, *, profile_id: int | None = None
) -> BankSourceState:
    """判定题库的资料状态（§8.1）。

    `profile_id` 给出时，语义腿的可用性也纳入判定：一个版本虽然抽取完成（`ready`），
    但在当前 profile 下的向量**覆盖不完整**，那就不算可检索（Q57/AUD-AI-07）。

    这里的判据是**逐版本、逐块**的：一个版本的每一条当前 chunk 都要有该 profile 的
    向量行，条数不齐就不算覆盖 —— 三条 chunk 只索引了一条，检索会静默缺行，
    状态却报 `ready`，这正是 Q57 修掉的假象。不完整的版本不进 `retrievable`，
    因此它既不会出现在检索范围里，也不会被"按 ID 直读"取走（两处共用本函数）。
    给出 `profile_id` 但一个版本都不完整时，`retrievable` 为空 → 状态 `stale`。

    不给 `profile_id`（纯关键词检索、以及按 ID 读原文）时不做这层判断 ——
    那两条路径本来就不需要向量。
    """

    bindings = (
        db.query(BankSourceVersion)
        .filter(BankSourceVersion.bank_id == bank_id, BankSourceVersion.is_active.is_(True))
        .all()
    )
    if not bindings:
        return BankSourceState(
            bank_id=bank_id,
            status=SOURCE_NONE,
            source_count=0,
            ready_source_count=0,
            retrievable_version_ids=(),
            unavailable_version_ids=(),
            message="该题库未绑定原文资料，可以执行格式和结构检查，但不能生成原文解析。",
        )

    version_ids = sorted({row.source_version_id for row in bindings})
    by_status: dict[str, list[int]] = {}
    for version in (
        db.query(SourceDocumentVersion)
        .filter(SourceDocumentVersion.id.in_(version_ids))
        .all()
    ):
        by_status.setdefault(version.status, []).append(version.id)

    ready = sorted(by_status.get("ready", []))
    pending = sorted(
        version_id
        for status in _PENDING_VERSION_STATUSES
        for version_id in by_status.get(status, [])
    )
    stale = sorted(by_status.get("stale", []))

    if ready and profile_id is not None:
        short = _versions_missing_vectors(db, ready, profile_id)
        retrievable: list[int] = [version_id for version_id in ready if version_id not in short]
        if not short:
            status = SOURCE_READY
            message = "该题库已绑定可检索的原文资料。"
        else:
            status = SOURCE_STALE
            if retrievable:
                message = (
                    f"有 {len(short)} 份资料的向量覆盖不完整，"
                    f"本次只使用覆盖完整的 {len(retrievable)} 份；等待重建后再完整检索。"
                )
            else:
                message = (
                    f"已绑定资料，但当前 Embedding profile 下没有完整的向量覆盖"
                    f"（{len(short)} 份资料待重建），暂时不能生成原文解析。"
                )
    elif ready:
        retrievable = ready
        status = SOURCE_READY
        message = "该题库已绑定可检索的原文资料。"
    elif pending:
        retrievable = []
        status = SOURCE_PROCESSING
        message = "已绑定资料，但抽取或索引尚未完成，暂时不能生成原文解析。"
    elif stale:
        retrievable = []
        status = SOURCE_STALE
        message = "资料或 Embedding profile 已变化，等待重建。"
    else:
        retrievable = []
        status = SOURCE_FAILED
        message = "绑定的资料全部处理失败，不能生成原文解析。"

    allowed = set(retrievable)
    return BankSourceState(
        bank_id=bank_id,
        status=status,
        source_count=len(version_ids),
        ready_source_count=len(retrievable),
        retrievable_version_ids=tuple(retrievable),
        unavailable_version_ids=tuple(v for v in version_ids if v not in allowed),
        message=message,
    )


def _versions_missing_vectors(
    db: Session, version_ids: Sequence[int], profile_id: int
) -> dict[int, int]:
    """版本 ID -> 缺向量的 chunk 数；**只返回覆盖不完整的版本**（Q57/AUD-AI-07）。

    判据是 `该版本当前 chunk 数 == 该 profile 下有向量行的 chunk 数`，一条带索引的
    GROUP BY 就算完。**空版本不算覆盖完整**（值 0）："一条 chunk 都没有"不能当成
    "每条都覆盖了"，否则一份抽取出空正文的资料会被报成可检索。

    只比条数、不比 `text_hash`：这里在检索热路径上（AC-AI-14 要求 P95 < 500ms），
    而哈希比对要在 Python 里对每条 chunk 重渲染模板。哈希的新鲜度由**冷路径**
    `ai_indexing.activate_profile()` 把关 —— 模板改动本来就要求新建 profile 并全量重建。
    """

    rows = db.execute(
        select(
            SourceChunk.source_version_id,
            func.count(SourceChunk.id),
            func.count(ChunkEmbedding.id),
        )
        .outerjoin(
            ChunkEmbedding,
            (ChunkEmbedding.chunk_id == SourceChunk.id)
            & (ChunkEmbedding.profile_id == profile_id),
        )
        .where(SourceChunk.source_version_id.in_(list(version_ids)))
        .group_by(SourceChunk.source_version_id)
    ).all()

    counted = {int(version_id): (int(total), int(have)) for version_id, total, have in rows}
    missing: dict[int, int] = {}
    for version_id in version_ids:
        total, have = counted.get(int(version_id), (0, 0))
        if total == 0 or have < total:
            missing[int(version_id)] = total - have
    return missing


def resolve_scope(
    db: Session,
    *,
    bank_id: int,
    snapshot_version_ids: Iterable[int] | None = None,
    profile_id: int | None = None,
    snapshot_strict: bool = False,
) -> SearchScope:
    """算出这次检索能碰哪些版本。**只做交集，永不并集**。

    - 不给 `snapshot_version_ids`（例如 P3 的实时检索）：用该题库当前所有可检索版本。
    - 给了快照（P4 的审计运行）且 `snapshot_strict=False`：快照 ∩ 当前可检索版本。
      于是"题库后来新绑的资料"进不来，"快照里后来被解绑的资料"也出不去。
    - 给了快照且 `snapshot_strict=True`（P4 审计运行的 MCP 工具用这份）：
      **快照即范围**，不回查实时绑定 —— run 是快照不是视图（AC-AI-26），
      "资料停用只影响新运行"的语义必须与 `read_source_chunks` 一致（Q76）；
      候选检索与排名都只在快照版本内发生，不存在"排进 top_k 再被过滤掉"。
      快照为空时仍然抛 `SourceUnavailable`（§8.3 不伪造结果）。
    """

    if snapshot_strict and snapshot_version_ids is not None:
        requested = sorted({int(value) for value in snapshot_version_ids})
        if not requested:
            raise SourceUnavailable(
                BANK_SOURCE_NOT_CONFIGURED,
                f"题库 {bank_id} 的本次运行快照里没有可检索资料",
                status=SOURCE_NONE,
                context={"bank_id": bank_id, "excluded_version_ids": []},
            )
        return SearchScope(
            bank_id=bank_id,
            source_version_ids=tuple(requested),
            profile_id=profile_id,
            excluded_version_ids=(),
        )

    state = bank_source_state(db, bank_id, profile_id=profile_id)
    allowed = set(state.retrievable_version_ids)
    if snapshot_version_ids is None:
        selected = sorted(allowed)
        excluded: tuple[int, ...] = ()
    else:
        requested = {int(value) for value in snapshot_version_ids}
        selected = sorted(requested & allowed)
        excluded = tuple(sorted(requested - allowed))

    if not selected:
        raise SourceUnavailable(
            BANK_SOURCE_NOT_CONFIGURED,
            f"题库 {bank_id} 没有可用于检索的原文资料：{state.message}",
            status=state.status,
            # 只暴露 ID 与状态，不暴露原文内容、文件名或路径。
            context={
                "bank_id": bank_id,
                "source_status": state.status,
                "excluded_version_ids": list(excluded),
            },
        )
    return SearchScope(
        bank_id=bank_id,
        source_version_ids=tuple(selected),
        profile_id=profile_id,
        excluded_version_ids=excluded,
    )


# ------------------------------------------------------------------------- 关键词腿


def query_terms(query: str) -> list[str]:
    """把查询切成检索词。

    中文没有词边界，按空白切分后整句会成为一个词，于是退化成**整句子串匹配**；
    这符合 §7.1 对 keyword 模式的定位（题号、术语、精确短语），也不引入分词器依赖。
    纯标点片段丢弃，避免 `.` `%` 之类的东西变成检索词。
    """

    terms: list[str] = []
    for token in re.split(r"\s+", query.strip()):
        token = token.strip()
        if not token or not any(char.isalnum() for char in token):
            continue
        if token not in terms:
            terms.append(token)
        if len(terms) >= MAX_QUERY_TERMS:
            break
    return terms


def like_pattern(term: str) -> str:
    """把检索词包成 `LIKE` 模式，并转义 `\\` `%` `_`。"""

    escaped = (
        term.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2)
        .replace("%", f"{_LIKE_ESCAPE}%")
        .replace("_", f"{_LIKE_ESCAPE}_")
    )
    return f"%{escaped}%"


def _keyword_candidates(
    db: Session, *, scope: SearchScope, terms: Sequence[str], limit: int
) -> list[tuple[int, float]]:
    """返回 (chunk_id, 命中词比例)，按分数降序、chunk_id 升序。"""

    patterns = [like_pattern(term) for term in terms]
    matches = literal(0)
    for pattern in patterns:
        matches = matches + case(
            (SourceChunk.content.ilike(pattern, escape=_LIKE_ESCAPE), 1), else_=0
        )
    stmt = (
        select(SourceChunk.id, matches.label("matched"))
        .where(SourceChunk.source_version_id.in_(list(scope.source_version_ids)))
        .where(
            or_(
                *(
                    SourceChunk.content.ilike(pattern, escape=_LIKE_ESCAPE)
                    for pattern in patterns
                )
            )
        )
        .order_by(matches.desc(), SourceChunk.id)
        .limit(limit)
    )
    return [
        (int(row[0]), int(row[1]) / len(patterns)) for row in db.execute(stmt).all()
    ]


# ------------------------------------------------------------------------- 语义腿


def supports_vector_search(db: Session) -> bool:
    """只有 PostgreSQL 有 pgvector 的 `<=>` 算子。

    SQLite 车道（单测）没有向量能力，语义腿在那边**一律视为不可用并降级**，
    而不是造一个假的相似度让它看起来能跑。真实的语义/混合检索由真库车道验证
    （`tests/ai/test_ai_search_live.py`）。
    """

    return db.get_bind().dialect.name == "postgresql"


def _semantic_candidates(
    db: Session,
    *,
    scope: SearchScope,
    vector: Sequence[float],
    limit: int,
) -> list[tuple[int, float]]:
    """返回 (chunk_id, 余弦相似度)，按相似度降序。

    `halfvec` 的 `<=>` 给的是余弦**距离**（1 - 相似度），这里换回相似度以便阅读。
    `.op()` 必须显式声明 `return_type`，否则 SQLAlchemy 会沿用 `halfvec` 列类型，
    把距离标量当向量交给结果处理器（该坑的成因写在 `models/embedding.py` 里）。

    **刻意不设相似度阈值**：阈值要靠一批标注好的"相关/不相关"样例调出来，
    P2 没有这样的集合，随便定一个数只会让"为什么这条没搜到"变成玄学。
    语义腿因此永远返回最近的若干条，相关性由调用方（Agent）结合关键词分数判断。

    **范围过滤走「单表索引序前缀 + 版本归属过滤 + 单调加宽」（AC-AI-14，隔离库
    10 万 chunks 实测）**：把版本范围过滤与距离排序放进同一条 SQL —— 无论是宽
    `IN` 列表、`IN (子查询)` 还是 `EXISTS + ANY(数组)` —— 规划器都会放弃 HNSW
    索引路径、退回全表距离计算（语义腿 P95 从毫秒级涨到 435~642ms，EXPLAIN
    取证）；而且 `ORDER BY distance` 里**多出一个 tie-break 排序键（chunk_id）
    时，索引序匹配直接失效**，即使纯单表查询也会全表 Seq Scan（10 万行实测
    550~640ms）。因此改为两步：第一步**单表**查 `chunk_embeddings` 只按
    `distance` 排序取前 B 行（规划器稳定走 HNSW 索引，隔离库实测 ~2ms/80 行），
    并把 `hnsw.ef_search` 提到与 B 同档（pgvector 默认 40，取页数超过它时索引
    只会返回截断的前缀）；第二步按 PK 批量取回这些 chunk 的版本归属，在应用层
    按 scope 过滤；不足 limit 且向量未穷尽时把 B 单调加宽重取。正确性：前缀按
    distance 单调扩展，凑满 limit 或穷尽时的过滤结果与「先过滤再排序取 top-k」
    语义一致（Q76 的「快照即范围、过滤先于排名」不变）；**余弦距离完全相等的
    平距候选**（如内容完全相同的重复块）在截断边界处的取舍不保证稳定 —— 任何
    一者都是「按距离最近的 k 条」的合法结果，与单条 SQL 的 tie 行为一致。

    事务语义：`SET LOCAL hnsw.ef_search` 作用于当前事务，结束即恢复，不污染
    连接池里的其他会话。
    """

    if scope.profile_id is None:
        raise ValueError("语义检索必须指定 profile_id")
    normalized = coerce_vector(vector, EMBEDDING_DIMENSION)
    distance = ChunkEmbedding.embedding.op("<=>", return_type=Float())(
        literal(to_pgvector_literal(normalized), HalfVector(EMBEDDING_DIMENSION))
    )
    scope_versions = frozenset(scope.source_version_ids)
    batch = max(limit * 4, 40)
    while True:
        # ef_search 必须覆盖本批取页数，否则索引只返回截断前缀、
        # 「len(nearest) < batch」会被误判成向量穷尽。
        db.execute(text(f"SET LOCAL hnsw.ef_search = {int(batch)}"))
        nearest = db.execute(
            select(ChunkEmbedding.chunk_id, distance.label("distance"))
            .where(ChunkEmbedding.profile_id == scope.profile_id)
            .order_by(text("distance"))
            .limit(batch)
        ).all()
        # 版本归属按 PK 批量取回（IN 列表 ≤ batch，走 source_chunks 主键索引）。
        ids = [int(row[0]) for row in nearest]
        owner = dict(
            db.execute(
                select(SourceChunk.id, SourceChunk.source_version_id).where(
                    SourceChunk.id.in_(ids)
                )
            ).all()
        ) if ids else {}
        filtered = [
            (int(cid), 1.0 - float(dist))
            for cid, dist in nearest
            if owner.get(int(cid)) in scope_versions
        ]
        if len(filtered) >= limit or len(nearest) < batch:
            return filtered[:limit]
        batch *= 8


# ----------------------------------------------------------------------------- RRF


def reciprocal_rank_fusion(
    ranked_legs: dict[str, Sequence[int]], *, k: int = RRF_K
) -> list[tuple[int, float]]:
    """把若干条已排好序的 ID 列表融合成一个排序（§7.1）。

    公式是 RRF 原式 `score(d) = Σ_legs 1 / (k + rank_leg(d))`，`rank` 从 1 开始。
    同一个 ID 在两条腿里都出现就会拿到两份贡献 —— 这正是"既命中关键词、
    语义上也接近"应当排更前的表达方式。
    """

    totals: dict[int, float] = {}
    for ids in ranked_legs.values():
        for position, chunk_id in enumerate(ids, start=1):
            totals[chunk_id] = totals.get(chunk_id, 0.0) + 1.0 / (k + position)
    # 分数相同时按 chunk_id 升序，保证同样的输入永远给同样的顺序。
    return sorted(totals.items(), key=lambda item: (-item[1], item[0]))


# ------------------------------------------------------------------------- 摘录裁剪


def build_excerpt(
    content: str, terms: Sequence[str], *, max_chars: int = MAX_EXCERPT_CHARS
) -> str:
    """生成有界摘录，尽量把命中位置放进窗口（§7.2）。"""

    limit = max(1, min(max_chars, MAX_EXCERPT_CHARS))
    body = content or ""
    if len(body) <= limit:
        return body

    lowered = body.lower()
    hit = -1
    for term in terms:
        hit = lowered.find(term.lower())
        if hit >= 0:
            break
    # 命中点前面留一点上下文；命中位置太靠前就直接从头截。
    start = 0 if hit <= limit // 3 else min(hit - limit // 3, len(body) - limit)
    window = body[start : start + limit]
    prefix = "…" if start > 0 else ""
    suffix = "…" if start + limit < len(body) else ""
    return f"{prefix}{window}{suffix}"


# ----------------------------------------------------------------------------- 主流程


def search_bank_sources(
    db: Session,
    *,
    bank_id: int,
    query: str,
    mode: str = MODE_HYBRID,
    limit: int = DEFAULT_LIMIT,
    snapshot_version_ids: Iterable[int] | None = None,
    snapshot_strict: bool = False,
    query_vector: Sequence[float] | None = None,
    embedder: Callable[[str], tuple[list[float], float]] | None = None,
) -> SearchOutcome:
    """在题库绑定的资料里检索。

    `query_vector` 与 `embedder` 是给测试用的注入点：给了 `query_vector` 就完全不碰
    外部模型，检索逻辑可以独立验证。默认走 `ai_embedding.embed_query()`。
    `snapshot_strict` 的语义见 `resolve_scope()`（Q76：run 快照在候选与排名前生效）。
    """

    if mode not in MODES:
        raise ValueError(f"未知检索模式：{mode}（可选 {', '.join(MODES)}）")
    effective_limit = max(1, min(int(limit), MAX_LIMIT))
    candidate_limit = effective_limit * CANDIDATE_MULTIPLIER
    terms = query_terms(query)
    if not terms:
        # 绝不能带着空检索词往下走：`%%` 会匹配全表，等于把整库当结果返回。
        raise ValueError("查询里没有任何可用的检索词（纯空白或纯标点）")
    started = time.perf_counter()

    profile = active_profile(db) if mode != MODE_KEYWORD else None
    scope = resolve_scope(
        db,
        bank_id=bank_id,
        snapshot_version_ids=snapshot_version_ids,
        profile_id=profile.id if profile is not None else None,
        snapshot_strict=snapshot_strict,
    )

    vector, embedding_ms, degraded, degraded_reason = _resolve_semantic_leg(
        db, mode=mode, query=query, profile=profile,
        query_vector=query_vector, embedder=embedder,
    )
    # 降级之后真正生效的模式是 keyword，排序与分数口径都要跟着变。
    effective_mode = MODE_KEYWORD if degraded else mode

    db_started = time.perf_counter()
    keyword_leg: list[tuple[int, float]] = []
    semantic_leg: list[tuple[int, float]] = []
    if effective_mode in (MODE_KEYWORD, MODE_HYBRID):
        keyword_leg = _keyword_candidates(
            db, scope=scope, terms=terms, limit=candidate_limit
        )
    if vector is not None:
        semantic_leg = _semantic_candidates(
            db, scope=scope, vector=vector, limit=candidate_limit
        )

    keyword_scores = dict(keyword_leg)
    semantic_scores = dict(semantic_leg)
    fused = dict(
        reciprocal_rank_fusion(
            {
                "keyword": [cid for cid, _ in keyword_leg],
                "semantic": [cid for cid, _ in semantic_leg],
            }
        )
    )

    if effective_mode == MODE_KEYWORD:
        # 只有一条腿时 RRF 分没有意义，排序直接用命中比例。
        ordered_ids = [cid for cid, _ in keyword_leg][:effective_limit]
        score_of = keyword_scores
    elif effective_mode == MODE_SEMANTIC:
        ordered_ids = [cid for cid, _ in semantic_leg][:effective_limit]
        score_of = semantic_scores
    else:
        ordered_ids = [cid for cid, _ in sorted(fused.items(), key=lambda i: (-i[1], i[0]))][
            :effective_limit
        ]
        score_of = fused

    meta = _chunk_metadata(db, ordered_ids)
    search_ms = (time.perf_counter() - db_started) * 1000.0

    results: list[SearchHit] = []
    for rank, chunk_id in enumerate(ordered_ids, start=1):
        info = meta.get(chunk_id)
        if info is None:  # pragma: no cover - 外键保证不会发生
            continue
        results.append(
            SearchHit(
                document_id=info["document_id"],
                source_version_id=info["source_version_id"],
                title=info["title"],
                chunk_id=chunk_id,
                locator=info["locator"],
                excerpt=build_excerpt(info["content"], terms),
                keyword_score=keyword_scores.get(chunk_id),
                semantic_score=semantic_scores.get(chunk_id),
                score=float(score_of.get(chunk_id, 0.0)),
                rank=rank,
                degraded=degraded,
                degraded_reason=degraded_reason,
            )
        )

    return SearchOutcome(
        bank_id=bank_id,
        mode=effective_mode,
        requested_mode=mode,
        degraded=degraded,
        degraded_reason=degraded_reason,
        source_status=bank_source_state(
            db, bank_id, profile_id=profile.id if profile is not None else None
        ).status,
        results=results,
        embedding_ms=embedding_ms,
        search_ms=search_ms,
        total_ms=(time.perf_counter() - started) * 1000.0,
        scope_version_ids=scope.source_version_ids,
        excluded_version_ids=scope.excluded_version_ids,
    )


def _resolve_semantic_leg(
    db: Session,
    *,
    mode: str,
    query: str,
    profile: EmbeddingProfile | None,
    query_vector: Sequence[float] | None,
    embedder: Callable[[str], tuple[list[float], float]] | None,
) -> tuple[list[float] | None, float, bool, str | None]:
    """决定语义腿能不能跑，以及跑不了的时候怎么办。

    返回 `(查询向量, embedding_ms, degraded, degraded_reason)`。
    明确要语义结果（`mode="semantic"`）却跑不了时**抛错**，不降级 ——
    静默换成关键词会让调用方以为拿到的是语义结果。
    """

    if mode == MODE_KEYWORD:
        return None, 0.0, False, None

    problem: str | None
    exc: EmbeddingError | None = None
    if not supports_vector_search(db):
        problem = VECTOR_SEARCH_UNSUPPORTED
    elif profile is None:
        problem = EMBEDDING_PROFILE_MISSING
    elif query_vector is not None:
        return coerce_vector(query_vector, EMBEDDING_DIMENSION), 0.0, False, None
    else:
        try:
            vector, elapsed = (embedder or ai_embedding.embed_query)(query)
            return coerce_vector(vector, EMBEDDING_DIMENSION), elapsed, False, None
        except EmbeddingError as error:
            problem, exc = error.code, error

    if mode == MODE_SEMANTIC:
        if exc is not None:
            raise exc
        raise EmbeddingError(
            problem,
            f"无法执行语义检索（{problem}）：{_problem_message(problem)}",
            context={"mode": mode, "reason": problem},
        )
    return None, 0.0, True, problem


def _problem_message(problem: str) -> str:
    if problem == VECTOR_SEARCH_UNSUPPORTED:
        return "当前数据库方言不支持 pgvector 的距离算子"
    if problem == EMBEDDING_PROFILE_MISSING:
        return "尚无 active embedding profile，向量还没有建立"
    return "Embedding 服务不可用"


def _chunk_metadata(db: Session, chunk_ids: Sequence[int]) -> dict[int, dict]:
    """一次查回展示所需的元数据（避免 N+1，也不返回整份文档）。"""

    if not chunk_ids:
        return {}
    stmt = (
        select(
            SourceChunk.id,
            SourceChunk.content,
            SourceChunk.locator,
            SourceChunk.source_version_id,
            SourceDocumentVersion.document_id,
            SourceDocument.title,
        )
        .join(
            SourceDocumentVersion,
            SourceDocumentVersion.id == SourceChunk.source_version_id,
        )
        .join(SourceDocument, SourceDocument.id == SourceDocumentVersion.document_id)
        .where(SourceChunk.id.in_(list(chunk_ids)))
    )
    return {
        int(row[0]): {
            "content": row[1],
            "locator": row[2],
            "source_version_id": int(row[3]),
            "document_id": int(row[4]),
            "title": row[5],
        }
        for row in db.execute(stmt).all()
    }
