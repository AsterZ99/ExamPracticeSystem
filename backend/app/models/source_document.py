"""原文资料与资料版本（`AiMcpIntegration.md` §5.1、§5.2）。

`source_documents` 只表示一份**逻辑资料**，本身不保存任何二进制；
每次上传落在 `source_document_versions` 上，原件字节存在内容寻址的
文件存储里（`storage_key`），数据库只保留元数据与哈希。

版本不可覆盖：新版本是**新增行**，旧版本只允许停用或标记 `stale`，
被题目引用时禁止物理删除（§5.2 约束）。
"""

from sqlalchemy import (
    BigInteger,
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
)

from app.core.database import Base

#: 版本状态机（§5.2）。`uploaded` 表示"已落盘、尚未抽取"。
SOURCE_VERSION_STATUSES = ("uploaded", "extracting", "indexing", "ready", "failed", "stale")

_STATUS_IN = ", ".join(f"'{value}'" for value in SOURCE_VERSION_STATUSES)


class SourceDocument(Base):
    """一份逻辑资料。当前有效版本单独用 `current_version_id` 指向，便于原子切换。"""

    __tablename__ = "source_documents"

    id = Column(BigInteger, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    # 与 source_document_versions.document_id 构成**循环外键**：建表时必须先建两张表
    # 再补这条约束（迁移 031 用 op.create_foreign_key 后置添加）。
    current_version_id = Column(
        BigInteger,
        ForeignKey(
            "source_document_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_source_documents_current_version_id",
        ),
        nullable=True,
    )
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SourceDocumentVersion(Base):
    """一次上传形成的不可变版本。`storage_key` 由服务端按内容哈希生成。"""

    __tablename__ = "source_document_versions"

    __table_args__ = (
        UniqueConstraint("document_id", "version_number", name="uq_source_document_versions_number"),
        CheckConstraint(f"status IN ({_STATUS_IN})", name="ck_source_document_versions_status"),
        Index("ix_source_document_versions_sha256", "sha256"),
        Index("ix_source_document_versions_status", "status"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    document_id = Column(
        BigInteger, ForeignKey("source_documents.id", ondelete="CASCADE"), nullable=False
    )
    version_number = Column(Integer, nullable=False)
    original_filename = Column(String(255), nullable=False)
    # 服务端生成的内容寻址存储键；**绝不**用用户文件名拼磁盘路径（§6.1）。
    storage_key = Column(String(500), nullable=False, unique=True)
    sha256 = Column(String(64), nullable=False)
    mime_type = Column(String(100), nullable=False)
    byte_size = Column(BigInteger, nullable=False)
    status = Column(String(20), nullable=False, server_default="uploaded")
    extracted_char_count = Column(BigInteger, nullable=False, server_default="0")
    page_or_block_count = Column(Integer, nullable=False, server_default="0")
    error_code = Column(String(100), nullable=True)
    # 结构化失败摘要：只写错误码与说明，**不得写入原文正文**（§13）。
    error_message = Column(Text, nullable=True)
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ready_at = Column(DateTime(timezone=True), nullable=True)
