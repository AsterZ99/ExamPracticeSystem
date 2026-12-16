"""P5 审核正式引用：接受候选后题目级来源引用落正式表

Revision ID: 041
Revises: 040
Create Date: 2026-09-29

P5（管理员审核与正式引用，`AiMcpIntegration.md` §5.9）的第 041 号迁移：
`ai_proposal_citations` 是**暂存区**的引用（随候选生命周期），管理员
**接受**候选把修改写进正式题目时，结构化 citation 必须在同事务内落到
**正式**的 `question_source_citations`（AC-AI-32「接受后正式题目和结构化
citation 同事务一致」）。此后题目详情/审核页读的是这张正式表。

设计要点：

- `question_id` 带 `questions` 外键 **CASCADE**：正式引用是题目的附属
  资料，题目删除时引用随删（与暂存区 RESTRICT 语义相反 —— 暂存引用
  要保证据，正式引用跟题目走）。
- `chunk_id` 外键 **CASCADE**：原文块因资料重建/删除而消失时，指向
  它的正式引用同步失效，不留下悬空行。
- `source_version_id` 是**快照值**（无外键），记录「引用当时的版本」，
  与暂存区一致 —— 版本行本身不可变，删除资料时引用随 chunk 级联。
"""

from alembic import op
import sqlalchemy as sa


revision = "041"
down_revision = "040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "question_source_citations",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "question_id",
            sa.Integer(),
            sa.ForeignKey("questions.id", name="fk_question_source_citations_question_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "chunk_id",
            sa.Integer(),
            sa.ForeignKey("source_chunks.id", name="fk_question_source_citations_chunk_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_version_id", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "question_id",
            "chunk_id",
            "ordinal",
            name="uq_question_source_citations_position",
        ),
    )
    op.create_index(
        "ix_question_source_citations_id",
        "question_source_citations",
        ["id"],
    )
    op.create_index(
        "ix_question_source_citations_question",
        "question_source_citations",
        ["question_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_question_source_citations_question", table_name="question_source_citations")
    op.drop_index("ix_question_source_citations_id", table_name="question_source_citations")
    op.drop_table("question_source_citations")
