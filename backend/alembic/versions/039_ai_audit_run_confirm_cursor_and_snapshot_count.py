"""confirmation-cursor and frozen snapshot count on ai_audit_runs

Revision ID: 039
Revises: 038
Create Date: 2026-09-25

第八轮审计 Q82 / Q87 的整改（expand-only，§14.2）：

- `confirmed_cursor_question_id`：确认制分页的已确认游标。服务端进度
  （checked_count、finish 完整性）只在确认点推进；旧行回填为
  `cursor_question_id`（旧语义下交付即进度，按已确认解释是单调且诚实的）。
- `snapshot_question_count`：启动时冻结的快照题目总数。旧行回填为当前
  `(bank_id, id <= max_question_id)` 的真实 COUNT；bank 为 NULL 的历史行
  记 0。此后分母不再随运行中的删除/移库缩水（Q87）。

两列都可由旧数据确定性推导，不需要停机窗口；回滚直接删列（MCP 域
`MCP_ENABLED=false` 整块停用，删列不伤正式题目）。
"""

from alembic import op
import sqlalchemy as sa


revision = "039"
down_revision = "038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_audit_runs",
        sa.Column(
            "confirmed_cursor_question_id",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "ai_audit_runs",
        sa.Column(
            "snapshot_question_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.execute(
        "UPDATE ai_audit_runs SET confirmed_cursor_question_id = cursor_question_id"
    )
    op.execute(
        "UPDATE ai_audit_runs SET snapshot_question_count = COALESCE(("
        " SELECT count(*) FROM questions q"
        " WHERE q.bank_id = ai_audit_runs.bank_id"
        " AND q.id <= ai_audit_runs.max_question_id), 0)"
    )


def downgrade() -> None:
    op.drop_column("ai_audit_runs", "snapshot_question_count")
    op.drop_column("ai_audit_runs", "confirmed_cursor_question_id")
