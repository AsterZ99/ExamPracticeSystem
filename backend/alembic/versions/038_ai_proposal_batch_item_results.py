"""record per-item results on ai_proposal_batches for faithful replay

Revision ID: 038
Revises: 037
Create Date: 2026-09-24

Q78 的整改：批次行的 `item_results` 存档首调时的逐项结果（含 rejected /
duplicate），同键重放时原样返回 —— 不再只从 staged 行推导。

**expand-only**（§14.2）：只给 `ai_proposal_batches` 加一列。旧行由
`server_default '[]'` 兜底，读取侧把空存档按旧口径从 staged 行推导，
不需要数据回填。回滚语义不变：`MCP_ENABLED=false` 整块停用，表里只有
暂存数据，删列不伤正式题目。
"""

from alembic import op
import sqlalchemy as sa


revision = "038"
down_revision = "037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_proposal_batches",
        sa.Column(
            "item_results",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("ai_proposal_batches", "item_results")
