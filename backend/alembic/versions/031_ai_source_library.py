"""add AI source library tables

Revision ID: 031
Revises: 030
Create Date: 2026-09-23

P1 的首个 AI 迁移，按 `AiMcpIntegration.md` §5.1～5.4、§5.6 建立资料库骨架。

**Expand-only**（§14.2）：只新增表、约束和索引，不修改任何既有题目/成绩表，
因此 `main` 上的旧应用代码在迁移后仍可运行；应用回滚通过关功能开关完成，
不在回滚路径里删除这些表。
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "031"
down_revision = "030"
branch_labels = None
depends_on = None


_STATUS_IN = "'uploaded', 'extracting', 'indexing', 'ready', 'failed', 'stale'"
_JOB_TYPES_IN = "'extract', 'index', 'reindex'"
_JOB_STATUSES_IN = (
    "'queued', 'running', 'succeeded', 'partial_failed', 'failed', 'cancelled'"
)


def upgrade() -> None:
    # source_documents 与 source_document_versions 互相引用（当前版本 vs 所属资料），
    # 所以先建两张表、最后补 source_documents.current_version_id 这条外键。
    op.create_table(
        "source_documents",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("current_version_id", sa.BigInteger(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_source_documents_created_by",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_source_documents_id", "source_documents", ["id"])
    op.create_index("ix_source_documents_created_by", "source_documents", ["created_by"])

    op.create_table(
        "source_document_versions",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default="uploaded", nullable=False
        ),
        sa.Column(
            "extracted_char_count", sa.BigInteger(), server_default="0", nullable=False
        ),
        sa.Column(
            "page_or_block_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            f"status IN ({_STATUS_IN})", name="ck_source_document_versions_status"
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["source_documents.id"],
            name="fk_source_document_versions_document_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_source_document_versions_created_by",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "document_id", "version_number", name="uq_source_document_versions_number"
        ),
        sa.UniqueConstraint("storage_key", name="uq_source_document_versions_storage_key"),
    )
    op.create_index(
        "ix_source_document_versions_id", "source_document_versions", ["id"]
    )
    op.create_index(
        "ix_source_document_versions_sha256", "source_document_versions", ["sha256"]
    )
    op.create_index(
        "ix_source_document_versions_status", "source_document_versions", ["status"]
    )
    op.create_index(
        "ix_source_document_versions_created_by",
        "source_document_versions",
        ["created_by"],
    )

    op.create_foreign_key(
        "fk_source_documents_current_version_id",
        "source_documents",
        "source_document_versions",
        ["current_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "bank_source_versions",
        sa.Column("bank_id", sa.Integer(), primary_key=True),
        sa.Column("source_version_id", sa.BigInteger(), primary_key=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("priority", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["bank_id"],
            ["question_banks.id"],
            name="fk_bank_source_versions_bank_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_version_id"],
            ["source_document_versions.id"],
            name="fk_bank_source_versions_source_version_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_bank_source_versions_created_by",
            ondelete="SET NULL",
        ),
    )
    op.create_index(
        "ix_bank_source_versions_active",
        "bank_source_versions",
        ["bank_id", "is_active"],
    )
    op.create_index(
        "ix_bank_source_versions_version", "bank_source_versions", ["source_version_id"]
    )

    op.create_table(
        "source_chunks",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("source_version_id", sa.BigInteger(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("locator", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["source_version_id"],
            ["source_document_versions.id"],
            name="fk_source_chunks_source_version_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "source_version_id", "ordinal", name="uq_source_chunks_ordinal"
        ),
    )
    op.create_index("ix_source_chunks_id", "source_chunks", ["id"])
    op.create_index(
        "ix_source_chunks_content_hash", "source_chunks", ["source_version_id", "content_hash"]
    )

    op.create_table(
        "ai_jobs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("job_type", sa.String(length=20), nullable=False),
        sa.Column("target_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="queued", nullable=False),
        sa.Column("total_units", sa.Integer(), server_default="0", nullable=False),
        sa.Column("completed_units", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed_units", sa.Integer(), server_default="0", nullable=False),
        sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_retries", sa.Integer(), server_default="3", nullable=False),
        sa.Column("locked_by", sa.String(length=100), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"job_type IN ({_JOB_TYPES_IN})", name="ck_ai_jobs_job_type"),
        sa.CheckConstraint(f"status IN ({_JOB_STATUSES_IN})", name="ck_ai_jobs_status"),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_ai_jobs_created_by",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_ai_jobs_id", "ai_jobs", ["id"])
    op.create_index("ix_ai_jobs_queue", "ai_jobs", ["status", "created_at"])
    op.create_index("ix_ai_jobs_target", "ai_jobs", ["job_type", "target_id"])


def downgrade() -> None:
    op.drop_index("ix_ai_jobs_target", table_name="ai_jobs")
    op.drop_index("ix_ai_jobs_queue", table_name="ai_jobs")
    op.drop_index("ix_ai_jobs_id", table_name="ai_jobs")
    op.drop_table("ai_jobs")

    op.drop_index("ix_source_chunks_content_hash", table_name="source_chunks")
    op.drop_index("ix_source_chunks_id", table_name="source_chunks")
    op.drop_table("source_chunks")

    op.drop_index("ix_bank_source_versions_version", table_name="bank_source_versions")
    op.drop_index("ix_bank_source_versions_active", table_name="bank_source_versions")
    op.drop_table("bank_source_versions")

    op.drop_constraint(
        "fk_source_documents_current_version_id", "source_documents", type_="foreignkey"
    )
    op.drop_index(
        "ix_source_document_versions_created_by", table_name="source_document_versions"
    )
    op.drop_index(
        "ix_source_document_versions_status", table_name="source_document_versions"
    )
    op.drop_index(
        "ix_source_document_versions_sha256", table_name="source_document_versions"
    )
    op.drop_index("ix_source_document_versions_id", table_name="source_document_versions")
    op.drop_table("source_document_versions")

    op.drop_index("ix_source_documents_created_by", table_name="source_documents")
    op.drop_index("ix_source_documents_id", table_name="source_documents")
    op.drop_table("source_documents")
