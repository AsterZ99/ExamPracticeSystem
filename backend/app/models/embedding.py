"""Embedding profile 与 chunk 向量（`AiMcpIntegration.md` §5.5）。

两张表是一组：`embedding_profiles` 描述「用哪个模型、哪套模板、什么维度、什么距离」，
`chunk_embeddings` 是「某个 chunk 在某个 profile 下的向量」。分开的好处是换模型时
不必改动任何 chunk 数据 —— 新建一个 profile 全量重建，校验通过后原子切换。

**距离度量与索引是有条件的**：迁移 033 只为 `embedding` 列建了
`halfvec_cosine_ops` 的 HNSW 索引，所以**只有 `distance_metric = "cosine"` 的 profile
能吃到索引**。记录别的距离算法不会被拒绝（§5.5 要求 profile 留档距离算法），
但在补建对应算子类的索引之前会退化为顺序扫描。当前没有别的距离算法的需求，
所以不预先建索引 —— 建了也用不上，只会拖慢写入。

**为什么用 `halfvec` 而不是 `vector`**：`vector` 的 HNSW 索引维度上限是 2000，
2560 维**建不出索引**（实测 `column cannot have more than 2000 dimensions for hnsw index`）。
`halfvec` 没有这个限制，代价是半精度存储（约 3 位有效数字），
对本用途足够且在 §5.5 里是明确指定的。
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.types import TypeDecorator, UserDefinedType

from app.core.database import Base

#: §5.5 的初始维度。它与迁移 033 的 DDL 必须一致；
#: `settings.EMBEDDING_DIMENSION` 必须等于这个值，否则启动/探针阶段就该失败。
EMBEDDING_DIMENSION = 2560

#: 允许记录的距离算法。目前只有 `cosine` 有索引，见模块 docstring。
DISTANCE_METRICS: tuple[str, ...] = ("cosine", "l2", "inner_product")

_DISTANCE_METRICS_SQL = ", ".join(f"'{metric}'" for metric in DISTANCE_METRICS)


class EmbeddingDimensionError(ValueError):
    """向量长度与列的维度不符。

    单独定义一个异常，是为了让「禁止截断或补零」（§5.5）在**写入侧**就失败，
    而不是悄悄写进去半截向量、等到检索时才出现算不准的相似度。
    """


class HalfVector(TypeDecorator):
    """pgvector 的 `halfvec(N)`。

    PostgreSQL 侧渲染成真正的 `halfvec(N)`，绑定/读取走 pgvector 的文本表示
    （`[a,b,c]`）—— psycopg2 把 str 参数作为字面量发出，PostgreSQL 会按列类型
    解释它，因此不需要 `pgvector` 这个 Python 包带来的适配器。

    SQLite 侧退化为 JSON 数组：`Base.metadata.create_all` 必须能建出这张表
    （`tests/ai/fixtures.py` 的内存库车道依赖这一点），而 SQLite 既没有
    `halfvec` 也不做相似度计算，JSON 已经足够承载「能写能读」。
    """

    impl = Text
    cache_ok = True

    def __init__(self, dimension: int, **kwargs: object) -> None:
        super().__init__(**kwargs)
        if dimension <= 0:
            raise ValueError("dimension must be positive")
        self.dimension = dimension

    def load_dialect_impl(self, dialect):  # noqa: ANN001, ANN201 - SQLAlchemy 协议
        if dialect.name == "postgresql":
            return dialect.type_descriptor(_HalfVecDDL(self.dimension))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None:
            return None
        # 允许直接绑定 pgvector 的文本表示：读回来的值原样写回去要能成立。
        # 无论走哪条路都过一遍维度/有限性校验，不存在「字面量绕过守卫」。
        candidate = from_pgvector_literal(value) if isinstance(value, str) else value
        values = coerce_vector(candidate, self.dimension)
        if dialect.name == "postgresql":
            return to_pgvector_literal(values)
        return values

    def process_result_value(self, value, dialect):  # noqa: ANN001, ANN201
        if value is None:
            return None
        if isinstance(value, str):
            return from_pgvector_literal(value)
        if isinstance(value, (list, tuple)):
            return [float(item) for item in value]
        # 走到这里几乎只有一个原因：某个表达式（最典型是距离算子 `<=>`）没有声明
        # `return_type`，于是 SQLAlchemy 沿用了本列的类型，把**距离标量**交给我们当向量解析。
        # 不返回一个"猜出来的"值，而是把根因和修法直接说清楚。
        raise TypeError(
            f"halfvec 列读回了 {type(value).__name__}（{value!r}），既不是文本也不是数值序列；"
            "若该字段是距离算子（`<=>`）的结果，请给 .op() 传 return_type=Float()"
        )


class _HalfVecDDL(UserDefinedType):
    """纯 DDL 类型：只把列类型渲染成 `halfvec(N)`。"""

    cache_ok = True

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension

    def get_col_spec(self, **kw: object) -> str:
        return f"halfvec({self.dimension})"


def coerce_vector(value: object, dimension: int) -> list[float]:
    """把任意序列规整成 `dimension` 长的浮点列表，不合规就抛错。

    模型层在绑定参数时用它兜底，服务层在**落库之前**也应当先调它一次：
    绑定期的异常会被 SQLAlchemy 包成 `StatementError(orig=EmbeddingDimensionError)`，
    而服务层需要的是自己那套结构化错误码（§7.3：维度错误返回结构化错误）。

    这里**只收数值序列**，不收 pgvector 的文本表示 —— 文本那条路是
    `HalfVector.process_bind_param` 的事，它先解析再调本函数。
    这样「模型返回了什么」和「怎么把它变成字节」两件事不会混在一起。
    """

    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise EmbeddingDimensionError(
            f"向量必须是数值序列，收到 {type(value).__name__}"
        )
    try:
        values = [float(item) for item in value]  # type: ignore[union-attr]
    except (TypeError, ValueError) as exc:
        raise EmbeddingDimensionError(f"向量包含非数值元素：{exc}") from exc
    if len(values) != dimension:
        raise EmbeddingDimensionError(
            f"向量长度为 {len(values)}，但该列是 halfvec({dimension})；"
            "禁止截断或补零（§5.5），请换 profile 或修迁移后重新验收"
        )
    for item in values:
        if not math.isfinite(item):
            raise EmbeddingDimensionError(f"向量包含非有限数值：{item!r}")
    return values


def to_pgvector_literal(values: Sequence[float]) -> str:
    """渲染成 pgvector 的文本表示（`[a,b,c]`）。

    psycopg2 会把 str 参数当**字面量**发出，PostgreSQL 再按上下文把它解释成
    `halfvec`，所以查询向量也不依赖 `pgvector` 这个 Python 包。
    """

    return "[" + ",".join(repr(item) for item in values) + "]"


def from_pgvector_literal(raw: str) -> list[float]:
    """解析 pgvector 返回的文本表示。"""

    body = raw.strip()
    if body.startswith("[") and body.endswith("]"):
        body = body[1:-1]
    if not body.strip():
        return []
    return [float(part) for part in body.split(",")]


class EmbeddingProfile(Base):
    """一套「用什么模型、以什么模板、算出多少维、按什么距离比较」的留档。"""

    __tablename__ = "embedding_profiles"

    __table_args__ = (
        CheckConstraint(
            "dimension > 0", name="ck_embedding_profiles_dimension_positive"
        ),
        CheckConstraint(
            f"distance_metric IN ({_DISTANCE_METRICS_SQL})",
            name="ck_embedding_profiles_distance_metric",
        ),
        # 「至多一个 active profile」（§5.5 原子切换）。切换时必须**先清后设**，
        # 且两步在同一个事务里；反过来写会先撞这个索引。
        Index(
            "uq_embedding_profiles_single_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
            sqlite_where=text("is_active"),
        ),
        Index("ix_embedding_profiles_created_at", "created_at"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    #: 提供方，初始为 "llama.cpp"（§7.3）。
    provider = Column(String(50), nullable=False)
    model_name = Column(String(255), nullable=False)
    #: 模型文件指纹；换模型文件必须换 profile。
    model_fingerprint = Column(String(128), nullable=False)
    dimension = Column(Integer, nullable=False)
    distance_metric = Column(String(20), nullable=False)
    #: 查询/文档两侧模板随 profile 留档：模板变了向量语义就变了。
    query_template = Column(Text, nullable=False)
    document_template = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ChunkEmbedding(Base):
    """某个 chunk 在某个 profile 下的向量。`(chunk_id, profile_id)` 唯一（§5.5）。"""

    __tablename__ = "chunk_embeddings"

    __table_args__ = (
        UniqueConstraint(
            "chunk_id", "profile_id", name="uq_chunk_embeddings_chunk_profile"
        ),
        Index("ix_chunk_embeddings_profile", "profile_id"),
        # 迁移 033 用原始 SQL 建同一个索引；这里是模型侧的等价声明，
        # 让「表的结构」在模型里是完整可读的，并有一条用例校验它编译出的 PG DDL。
        # sqlite 车道只会建出一棵普通 B 树（JSON 列），仅用于 create_all。
        Index(
            "ix_chunk_embeddings_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "halfvec_cosine_ops"},
            postgresql_with={"m": 16, "ef_construction": 64},
        ),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    chunk_id = Column(
        BigInteger,
        ForeignKey("source_chunks.id", ondelete="CASCADE"),
        nullable=False,
    )
    profile_id = Column(
        BigInteger,
        ForeignKey("embedding_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    #: 被送去做向量的那段文本（模板拼接之后）的哈希，用于判断向量是否过期。
    text_hash = Column(String(64), nullable=False)
    embedding = Column(HalfVector(EMBEDDING_DIMENSION), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
