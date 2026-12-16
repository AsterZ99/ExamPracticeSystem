"""add MCP access tokens and audit events

Revision ID: 034
Revises: 033
Create Date: 2026-09-23

P3 的建表迁移，按 `AiMcpIntegration.md` §5.9 建立 MCP 令牌与调用审计。

**令牌只存哈希**（§5.9）：明文只在创建响应里出现一次，库里是 SHA-256 hex。
丢库不丢凭据 —— 拿到哈希既不能还原明文，也不能直接通过校验（校验侧对
请求里的 Bearer 做同样的 SHA-256 再比较）。`token_prefix` 是给管理员列表
用的识别尾巴，**不是**安全边界：它就是明文的开头几个字符，本身不敏感。

**为什么审计事件与令牌是弱关联（`ondelete=SET NULL`）**：撤销令牌不删行
（`revoked_at` 留痕），但管理员物理删除令牌行时，审计历史必须保留 ——
审计的职责是「谁在什么时候碰了什么」，不能因为凭据被清理而一起蒸发。
所以冗余存一份 `token_prefix` 做人类可读的调用者标识。

**expand-only**（§14.2）：只新增两张表，不动任何既有表。`downgrade()`
删掉这两张表；审计表没有任何外部依赖，删了也不影响回滚（§14.2 的回滚
靠关 `MCP_ENABLED` 开关，不靠删表）。
"""

from alembic import op
import sqlalchemy as sa


revision = "034"
down_revision = "033"
branch_labels = None
depends_on = None

_SCOPES_IN = "'sources:read', 'questions:read', 'proposals:write'"
_STATUS_IN = "'ok', 'denied', 'error', 'disabled'"


def upgrade() -> None:
    op.create_table(
        "mcp_access_tokens",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        #: 明文的开头若干字符，仅用于管理员列表里「认出这是哪把钥匙」。
        sa.Column("token_prefix", sa.String(length=32), nullable=False),
        #: SHA-256 hex。唯一 —— 同一个明文令牌不允许重复入库。
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "owner_admin_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", name="fk_mcp_access_tokens_owner_admin_id"),
            nullable=False,
        ),
        #: §5.9 固定三种 scope；P3 只使用 `sources:read`，
        #: 另两种是 P4（读题/写候选）落地的占位枚举值。
        sa.Column("scope", sa.String(length=50), nullable=False),
        #: 可空 = 永不过期。service 层默认给 30 天，显式要求才发长期令牌。
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"scope IN ({_SCOPES_IN})", name="ck_mcp_access_tokens_scope"
        ),
    )
    op.create_index(
        "uq_mcp_access_tokens_hash", "mcp_access_tokens", ["token_hash"], unique=True
    )
    op.create_index(
        "ix_mcp_access_tokens_owner", "mcp_access_tokens", ["owner_admin_id"]
    )
    op.create_index("ix_mcp_access_tokens_id", "mcp_access_tokens", ["id"])

    op.create_table(
        "mcp_audit_events",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("token_id", sa.BigInteger(), nullable=True),
        sa.Column("token_prefix", sa.String(length=32), nullable=False),
        sa.Column("tool", sa.String(length=50), nullable=False),
        #: bank_id / run_id / chunk id 等，字符串化存储；
        #: P3 只会有 bank 与 chunk 标识。
        sa.Column("resource_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        #: 「数据量」= 返回的条数（结果块数/候选列表长度），**不是**字节数，
        #: 更不是内容本身 —— AC-AI-19：不记令牌、完整原文或题目答案。
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["token_id"],
            ["mcp_access_tokens.id"],
            name="fk_mcp_audit_events_token_id",
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            f"status IN ({_STATUS_IN})", name="ck_mcp_audit_events_status"
        ),
    )
    op.create_index("ix_mcp_audit_events_token", "mcp_audit_events", ["token_id"])
    op.create_index(
        "ix_mcp_audit_events_created_at", "mcp_audit_events", ["created_at"]
    )
    op.create_index("ix_mcp_audit_events_id", "mcp_audit_events", ["id"])


def downgrade() -> None:
    op.drop_index("ix_mcp_audit_events_id", table_name="mcp_audit_events")
    op.drop_index("ix_mcp_audit_events_created_at", table_name="mcp_audit_events")
    op.drop_index("ix_mcp_audit_events_token", table_name="mcp_audit_events")
    op.drop_table("mcp_audit_events")

    op.drop_index("ix_mcp_access_tokens_id", table_name="mcp_access_tokens")
    op.drop_index("ix_mcp_access_tokens_owner", table_name="mcp_access_tokens")
    op.drop_index("uq_mcp_access_tokens_hash", table_name="mcp_access_tokens")
    op.drop_table("mcp_access_tokens")
