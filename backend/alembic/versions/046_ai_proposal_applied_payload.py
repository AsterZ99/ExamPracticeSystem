"""Q153：记录候选实际应用到题目的最终载荷（含人工编辑）

Revision ID: 046
Revises: 045
Create Date: 2026-12-10

`ai_proposal_items.after_payload` 是 Agent 的原始提案；「编辑后接受」允许人工改
全部字段，但最终写入内容此前不留痕。新增 `applied_payload` 记录真正应用到题目的
载荷，供审计追溯。
"""

from alembic import op
import sqlalchemy as sa


revision = "046"
down_revision = "045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_proposal_items", sa.Column("applied_payload", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_proposal_items", "applied_payload")
