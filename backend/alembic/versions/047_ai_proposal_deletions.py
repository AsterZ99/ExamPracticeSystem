"""Q154：记录待审候选物理删除的留痕

Revision ID: 047
Revises: 046
Create Date: 2026-12-16

`DELETE /ai-review/proposals/{item_id}` 会物理删除一条 pending 候选，其
`ai_proposal_citations` 引用随外键 CASCADE 清空，此前没有任何记录说明
「谁删的、删了哪条、删了什么」。本迁移只新增一张表 `ai_proposal_deletions`，
把被删候选的标识、内容快照与操作人固化下来。

**expand-only**（§14.2）：只新增一张表，不动任何既有表与既有列；旧版本
代码不认识这张表，照常运行。`downgrade()` 按依赖逆序删表（本表无外键）。

为什么必须新增表（而非复用现有机制）：仓库内的 `mcp_audit_events` 绑定
MCP 令牌（`token_prefix` 非空）且按 AC-AI-19 明令不存原文/答案，无法承载
管理员身份与候选内容；`notifications` 是用户可读的收件箱（`user_id` 外键
`ondelete=CASCADE`，用户注销即连带抹掉）且非不可变审计；结构化应用日志
不参与数据库事务、无法提供"留痕失败则删除回滚"的原子性。三者都无法在
零迁移前提下满足「可追溯 + 与删除同事务」。
"""

from alembic import op
import sqlalchemy as sa


revision = "047"
down_revision = "046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_proposal_deletions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("batch_id", sa.BigInteger(), nullable=True),
        sa.Column("question_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=30), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("base_question_hash", sa.String(length=64), nullable=True),
        sa.Column("agent_idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("before_snapshot", sa.JSON(), nullable=True),
        sa.Column("after_payload", sa.JSON(), nullable=True),
        sa.Column("risk_flags", sa.JSON(), nullable=True),
        sa.Column("validation_result", sa.JSON(), nullable=True),
        sa.Column("citations", sa.JSON(), nullable=True),
        sa.Column("admin_user_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "deleted_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_ai_proposal_deletions_id", "ai_proposal_deletions", ["id"]
    )
    op.create_index(
        "ix_ai_proposal_deletions_item_id", "ai_proposal_deletions", ["item_id"]
    )
    op.create_index(
        "ix_ai_proposal_deletions_run_id", "ai_proposal_deletions", ["run_id"]
    )
    op.create_index(
        "ix_ai_proposal_deletions_question_id", "ai_proposal_deletions", ["question_id"]
    )
    op.create_index(
        "ix_ai_proposal_deletions_admin_user_id",
        "ai_proposal_deletions",
        ["admin_user_id"],
    )
    op.create_index(
        "ix_ai_proposal_deletions_deleted_at",
        "ai_proposal_deletions",
        ["deleted_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_ai_proposal_deletions_deleted_at", table_name="ai_proposal_deletions")
    op.drop_index(
        "ix_ai_proposal_deletions_admin_user_id", table_name="ai_proposal_deletions"
    )
    op.drop_index("ix_ai_proposal_deletions_question_id", table_name="ai_proposal_deletions")
    op.drop_index("ix_ai_proposal_deletions_run_id", table_name="ai_proposal_deletions")
    op.drop_index("ix_ai_proposal_deletions_item_id", table_name="ai_proposal_deletions")
    op.drop_index("ix_ai_proposal_deletions_id", table_name="ai_proposal_deletions")
    op.drop_table("ai_proposal_deletions")
