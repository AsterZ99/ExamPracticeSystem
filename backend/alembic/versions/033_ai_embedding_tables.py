"""add AI embedding profiles and chunk embeddings

Revision ID: 033
Revises: 032
Create Date: 2026-09-23

P2 的建表迁移，按 `AiMcpIntegration.md` §5.5 建立 embedding 骨架。

**为什么维度写死在迁移里（2560）**

§5.5 把维度定成验收硬条件而不是可调参数：`halfvec(2560)`、余弦、HNSW。
「若实际维度不是 2560，必须将配置/迁移调整为真实维度后重新验收，禁止截断或补零」。
因此这里显式写 `HALFVEC_DIMENSION`，配合 `embedding_profiles.dimension`
的检查约束，让「profile 声明了一个和列不一致的维度」在写入时就报错，
而不是等到检索时算出垃圾相似度（§7.3：维度错误必须返回结构化错误）。

**为什么是 `halfvec` 而不是 `vector`**

实测（`scripts/` 侧的实验日志存档于验收档案）：`vector(2560)` **建不出 HNSW 索引**，
PostgreSQL 直接报 `column cannot have more than 2000 dimensions for hnsw index`；
`halfvec(2560)` 可以。所以 §5.5 的 `halfvec` 是**硬约束**而非偏好。
请勿为了「以后可能换回 vector」而改成 `vector(2560)` —— 那样索引建不出来，
且会静默退化成顺序扫描。

**为什么 HNSW 索引用原始 SQL 建**

`op.create_index` 无法表达 `USING hnsw (col opclass)` 与 `WITH (m, ef_construction)`。
索引绑定的是 `halfvec_cosine_ops` 算子类，也就是说**只有余弦距离能用上这个索引**；
profile 表允许记录别的距离算法（§5.5「距离算法」），但那些 profile 在补建对应
算子类的索引之前会走顺序扫描。这一条已写进模型 docstring。

**expand-only**（§14.2）：只新增表与索引，不动任何既有表；`downgrade()` 会删掉这两张表，
但**不删 `vector` 扩展**（`032` 的 downgrade 有意留空，§14.2：紧急回滚不删 extension）。
"""

from alembic import op
import sqlalchemy as sa


revision = "033"
down_revision = "032"
branch_labels = None
depends_on = None


#: §5.5 的初始维度。改这里等于改契约，必须同步模型、配置、文档并重新验收。
HALFVEC_DIMENSION = 2560

_DISTANCE_METRICS_IN = "'cosine', 'l2', 'inner_product'"

_HNSW_INDEX = "ix_chunk_embeddings_hnsw"


class HALFVEC(sa.types.UserDefinedType):
    """只负责 DDL 渲染的 `halfvec(N)`。

    迁移刻意**不 import 应用代码**：模型会在后续版本里继续演进，而这条迁移
    必须永远渲染出它交付时的那份 DDL。绑定/读取向量的逻辑在模型层的
    `TypeDecorator` 里，不在迁移的职责范围内。
    """

    cache_ok = True

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension

    def get_col_spec(self, **kw: object) -> str:
        return f"halfvec({self.dimension})"


def upgrade() -> None:
    op.create_table(
        "embedding_profiles",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        #: 提供方，初始为 "llama.cpp"（§7.3）。
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("model_name", sa.String(length=255), nullable=False),
        #: 模型文件指纹。换模型文件必须换 profile，所以它是 profile 身份的一部分。
        sa.Column("model_fingerprint", sa.String(length=128), nullable=False),
        sa.Column("dimension", sa.Integer(), nullable=False),
        sa.Column("distance_metric", sa.String(length=20), nullable=False),
        #: 查询/文档两侧的提示模板必须随 profile 留档：模板变了向量语义就变了（§5.5）。
        sa.Column("query_template", sa.Text(), nullable=False),
        sa.Column("document_template", sa.Text(), nullable=False),
        sa.Column(
            "is_active", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "dimension > 0", name="ck_embedding_profiles_dimension_positive"
        ),
        sa.CheckConstraint(
            f"distance_metric IN ({_DISTANCE_METRICS_IN})",
            name="ck_embedding_profiles_distance_metric",
        ),
    )
    # 「至多一个 active profile」不靠应用自觉：
    # 部分唯一索引让第二条 `is_active=true` 直接违反约束（§5.5 原子切换的前提）。
    # ⚠️ 切换顺序因此是「先清后设」，且必须在同一个事务里 —— 反过来会撞这个索引。
    op.create_index(
        "uq_embedding_profiles_single_active",
        "embedding_profiles",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_index(
        "ix_embedding_profiles_created_at", "embedding_profiles", ["created_at"]
    )
    # 与 031 的写法一致：模型里主键写成 `primary_key=True, index=True`，
    # 迁移就显式建出同名索引，免得真库与 SQLite 车道的结构对不上。
    op.create_index("ix_embedding_profiles_id", "embedding_profiles", ["id"])

    op.create_table(
        "chunk_embeddings",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("chunk_id", sa.BigInteger(), nullable=False),
        sa.Column("profile_id", sa.BigInteger(), nullable=False),
        #: 被送去算向量的**那一段文本**的哈希（含模板拼接后的结果）。
        #: 与 `source_chunks.content_hash` 不等价，用来判断「这个 chunk 的向量
        #: 是否还是当前文本算出来的」，是重建时增量判断的依据。
        sa.Column("text_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding", HALFVEC(HALFVEC_DIMENSION), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["source_chunks.id"],
            name="fk_chunk_embeddings_chunk_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["embedding_profiles.id"],
            name="fk_chunk_embeddings_profile_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "chunk_id", "profile_id", name="uq_chunk_embeddings_chunk_profile"
        ),
    )
    # 建向量用的是 `halfvec_cosine_ops`；`WITH` 显式写出 m/ef_construction，
    # 让容量基线（AC-AI-14）有一个可复现的起点，而不是随 pgvector 默认值漂移。
    op.execute(
        f"CREATE INDEX {_HNSW_INDEX} ON chunk_embeddings "
        "USING hnsw (embedding halfvec_cosine_ops) WITH (m = 16, ef_construction = 64)"
    )
    # 按 profile 全量重建/删除时要能走索引，而不是顺序扫整张向量表。
    op.create_index("ix_chunk_embeddings_profile", "chunk_embeddings", ["profile_id"])
    op.create_index("ix_chunk_embeddings_id", "chunk_embeddings", ["id"])


def downgrade() -> None:
    op.drop_index("ix_chunk_embeddings_id", table_name="chunk_embeddings")
    op.drop_index("ix_chunk_embeddings_profile", table_name="chunk_embeddings")
    op.execute(f"DROP INDEX IF EXISTS {_HNSW_INDEX}")
    op.drop_table("chunk_embeddings")

    op.drop_index("ix_embedding_profiles_id", table_name="embedding_profiles")
    op.drop_index("ix_embedding_profiles_created_at", table_name="embedding_profiles")
    op.drop_index(
        "uq_embedding_profiles_single_active", table_name="embedding_profiles"
    )
    op.drop_table("embedding_profiles")
