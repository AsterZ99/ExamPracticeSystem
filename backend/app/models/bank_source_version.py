"""题库与资料版本的绑定（`AiMcpIntegration.md` §5.3）。

检索只能使用**当前题库绑定且 `is_active=true`、版本状态为 `ready`** 的资料；
这张表就是那个"绑定"的唯一来源，也是防止跨题库引用后来新增资料的第一道约束。
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    func,
)

from app.core.database import Base


class BankSourceVersion(Base):
    __tablename__ = "bank_source_versions"

    __table_args__ = (
        Index("ix_bank_source_versions_active", "bank_id", "is_active"),
        Index("ix_bank_source_versions_version", "source_version_id"),
    )

    bank_id = Column(
        Integer, ForeignKey("question_banks.id", ondelete="CASCADE"), primary_key=True
    )
    source_version_id = Column(
        BigInteger,
        ForeignKey("source_document_versions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # 是否参与该题库检索。同等相关度时按 priority 决定资料优先级。
    is_active = Column(Boolean, nullable=False, server_default="true")
    priority = Column(Integer, nullable=False, server_default="0")
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
