"""add AI audit runs and proposal staging tables

Revision ID: 037
Revises: 036
Create Date: 2026-09-24

P4 的建表迁移，按 `AiMcpIntegration.md` §5.7/§5.8 建立审计运行与候选暂存。

**expand-only**（§14.2）：只新增四张表，不动任何既有表。`downgrade()`
按依赖逆序删表。候选引用对 `source_chunks` 用 RESTRICT —— 有正式引用
指着的内容块不允许被物理删除；运行与批次是 CASCADE（暂存链随运行消亡），
令牌与审核人用 SET NULL（凭据/人员清理不能连带撕掉暂存记录）。

回滚语义（§14.2）：关闭 `MCP_ENABLED` 开关即整块停用，不靠删表；
表里只有暂存数据，删表不伤正式题目。
"""

from alembic import op
import sqlalchemy as sa


revision = "037"
down_revision = "036"
branch_labels = None
depends_on = None

_RUN_STATUS_IN = "'running', 'completed', 'abandoned', 'expired'"
_KIND_IN = (
    "'format_fix','structural_fix','language_fix','factual_fix',"
    "'answer_fix','generate_explanation','revise_explanation','suspected_issue'"
)
_ITEM_STATUS_IN = "'pending','accepted','rejected','conflict','invalid'"


def upgrade() -> None:
    op.create_table(
        "ai_audit_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "bank_id",
            sa.Integer(),
            sa.ForeignKey(
                "question_banks.id", name="fk_ai_audit_runs_bank_id", ondelete="SET NULL"
            ),
            nullable=True,
        ),
        sa.Column(
            "owner_token_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "mcp_access_tokens.id",
                name="fk_ai_audit_runs_owner_token_id",
                ondelete="SET NULL",
            ),
            nullable=True,
        ),
        sa.Column("resume_key", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="running"),
        sa.Column("source_status", sa.String(length=20), nullable=False),
        sa.Column("source_version_ids", sa.JSON(), nullable=False),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("max_question_id", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("page_size", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("cursor_question_id", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_partial", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "last_activity_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            f"status IN ({_RUN_STATUS_IN})", name="ck_ai_audit_runs_status"
        ),
        sa.UniqueConstraint(
            "owner_token_id", "resume_key", name="uq_ai_audit_runs_resume_key"
        ),
    )
    op.create_index("ix_ai_audit_runs_id", "ai_audit_runs", ["id"])
    op.create_index("ix_ai_audit_runs_bank_id", "ai_audit_runs", ["bank_id"])
    op.create_index(
        "ix_ai_audit_runs_owner_token_id", "ai_audit_runs", ["owner_token_id"]
    )

    op.create_table(
        "ai_proposal_batches",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "run_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "ai_audit_runs.id", name="fk_ai_proposal_batches_run_id", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column(
            "token_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "mcp_access_tokens.id",
                name="fk_ai_proposal_batches_token_id",
                ondelete="SET NULL",
            ),
            nullable=True,
        ),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("item_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "run_id", "idempotency_key", name="uq_ai_proposal_batches_key"
        ),
    )
    op.create_index("ix_ai_proposal_batches_id", "ai_proposal_batches", ["id"])
    op.create_index("ix_ai_proposal_batches_run_id", "ai_proposal_batches", ["run_id"])

    op.create_table(
        "ai_proposal_items",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "batch_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "ai_proposal_batches.id",
                name="fk_ai_proposal_items_batch_id",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "ai_audit_runs.id", name="fk_ai_proposal_items_run_id", ondelete="CASCADE"
            ),
            nullable=False,
        ),
        sa.Column("bank_id", sa.Integer(), nullable=True),
        sa.Column(
            "question_id",
            sa.Integer(),
            sa.ForeignKey(
                "questions.id", name="fk_ai_proposal_items_question_id", ondelete="RESTRICT"
            ),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("base_question_hash", sa.String(length=64), nullable=True),
        sa.Column("before_snapshot", sa.JSON(), nullable=True),
        sa.Column("after_payload", sa.JSON(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("evidence_type", sa.String(length=30), nullable=True),
        sa.Column("risk_flags", sa.JSON(), nullable=False),
        sa.Column("validation_result", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("agent_idempotency_key", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "reviewed_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", name="fk_ai_proposal_items_reviewed_by", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"kind IN ({_KIND_IN})", name="ck_ai_proposal_items_kind"),
        sa.CheckConstraint(
            f"status IN ({_ITEM_STATUS_IN})", name="ck_ai_proposal_items_status"
        ),
        sa.UniqueConstraint(
            "run_id", "agent_idempotency_key", name="uq_ai_proposal_items_agent_key"
        ),
    )
    op.create_index("ix_ai_proposal_items_id", "ai_proposal_items", ["id"])
    op.create_index("ix_ai_proposal_items_batch_id", "ai_proposal_items", ["batch_id"])
    op.create_index("ix_ai_proposal_items_run_id", "ai_proposal_items", ["run_id"])
    op.create_index(
        "ix_ai_proposal_items_question_id", "ai_proposal_items", ["question_id"]
    )

    op.create_table(
        "ai_proposal_citations",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "item_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "ai_proposal_items.id",
                name="fk_ai_proposal_citations_item_id",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column(
            "chunk_id",
            sa.Integer(),
            sa.ForeignKey(
                "source_chunks.id",
                name="fk_ai_proposal_citations_chunk_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
        ),
        sa.Column("source_version_id", sa.Integer(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_ai_proposal_citations_id", "ai_proposal_citations", ["id"])
    op.create_index(
        "ix_ai_proposal_citations_item_id", "ai_proposal_citations", ["item_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_ai_proposal_citations_item_id", table_name="ai_proposal_citations")
    op.drop_index("ix_ai_proposal_citations_id", table_name="ai_proposal_citations")
    op.drop_table("ai_proposal_citations")

    op.drop_index("ix_ai_proposal_items_question_id", table_name="ai_proposal_items")
    op.drop_index("ix_ai_proposal_items_run_id", table_name="ai_proposal_items")
    op.drop_index("ix_ai_proposal_items_batch_id", table_name="ai_proposal_items")
    op.drop_index("ix_ai_proposal_items_id", table_name="ai_proposal_items")
    op.drop_table("ai_proposal_items")

    op.drop_index("ix_ai_proposal_batches_run_id", table_name="ai_proposal_batches")
    op.drop_index("ix_ai_proposal_batches_id", table_name="ai_proposal_batches")
    op.drop_table("ai_proposal_batches")

    op.drop_index("ix_ai_audit_runs_owner_token_id", table_name="ai_audit_runs")
    op.drop_index("ix_ai_audit_runs_bank_id", table_name="ai_audit_runs")
    op.drop_index("ix_ai_audit_runs_id", table_name="ai_audit_runs")
    op.drop_table("ai_audit_runs")
