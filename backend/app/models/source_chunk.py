"""资料版本的文本块（`AiMcpIntegration.md` §5.4）。

每个 chunk 都带 `locator`，让引用可以从 chunk 一路追回原件位置：
PDF 记页码，DOCX 记段落号或表格号 + 行列位置。引用必须指向 chunk ID 与
资料版本，**不能**只保存易变化的文件名或页码字符串。
"""

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.core.database import Base

#: PostgreSQL 上用 spec 指定的 JSONB；sqlite 上退化为通用 JSON，
#: 这样 `Base.metadata.create_all` 在内存库里仍可用于单元测试。
LOCATOR_TYPE = JSONB().with_variant(JSON(), "sqlite")


class SourceChunk(Base):
    __tablename__ = "source_chunks"

    __table_args__ = (
        UniqueConstraint("source_version_id", "ordinal", name="uq_source_chunks_ordinal"),
        # 文档更新时靠这个索引比对内容哈希，只重建文本真正变化的 chunk（§6.3）。
        Index("ix_source_chunks_content_hash", "source_version_id", "content_hash"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    source_version_id = Column(
        BigInteger,
        ForeignKey("source_document_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    #: 版本内稳定顺序，从 0 开始。
    ordinal = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=False)
    locator = Column(LOCATOR_TYPE, nullable=False)
    char_count = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
