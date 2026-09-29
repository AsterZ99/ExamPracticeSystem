"""Q105：暂存引用记录提交时的 chunk 内容哈希（决策时比对，正文重建改写可发现）

Revision ID: 042
Revises: 041
Create Date: 2026-09-29

Q105 的窗口缺口：`store_chunks()` 重建资料时可**原地**更新同一 chunk 的
正文与 content_hash（版本归属不变），引用校验只比版本归属抓不住这种
变更——审计真库复现「审批停在校验后、另一事务改正文提交，审批仍成功
且正式引用带旧原文」。

本迁移给 `ai_proposal_citations` 增加 `chunk_content_hash`：

- **提交时**（`submit_proposals`）记录该 chunk 当时的 content_hash；
- **决策时**（`_ensure_citations_current`）在 chunk 行锁内比对——不一致
  即引用所依据的原文已被重建改写，抛 `CITATION_STALE` 拒绝接受。

列为 nullable：041 期间落库的既有暂存引用没有该值（无法比对），决策侧
对 NULL 跳过正文比对（版本归属 / 快照 / 绑定检查仍然生效）——不阻断
历史候选的审核。锁定 chunk 行后，任何后续变更都要等本事务提交，「检查
结果即提交时状态」由锁保证，哈希比对负责发现锁前已发生的改写。
"""

from alembic import op
import sqlalchemy as sa


revision = "042"
down_revision = "041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_proposal_citations",
        sa.Column("chunk_content_hash", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ai_proposal_citations", "chunk_content_hash")
