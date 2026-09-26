"""per-run question membership snapshot

Revision ID: 040
Revises: 039
Create Date: 2026-09-26

第九轮审计 Q91 的整改：`ai_audit_run_questions` 冻结运行启动时的题目
**成员**（`039` 只冻结了总数，成员仍随当前 `bank_id` 漂移 —— 运行中
移入的低 ID 题目会进旧 run）。`start_run` 用 `INSERT … SELECT` 一次性
写入成员，此后取页/计数/完整性判定全部按成员表 + 当前 bank 归属匹配。

**快照语义**：`question_id` 不带题目外键 —— 题目删除/移库后成员行保留，
由 `missing_question_count` 披露；run 删除时成员行随 `run_id` 外键级联。

旧行回填：按每个 run 的 `(bank_id, id <= max_question_id)` 当前成员
近似恢复（历史 run 的真实成员不可重建，取当前集合是确定性且单调的
近似）；`bank_id` 为 NULL 的历史行不回填。
"""

from alembic import op
import sqlalchemy as sa


revision = "040"
down_revision = "039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_audit_run_questions",
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint(
            "run_id", "question_id", name="pk_ai_audit_run_questions"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["ai_audit_runs.id"],
            name="fk_ai_audit_run_questions_run_id",
            ondelete="CASCADE",
        ),
    )
    op.execute(
        "INSERT INTO ai_audit_run_questions (run_id, question_id)"
        " SELECT r.id, q.id FROM ai_audit_runs r"
        " JOIN questions q ON q.bank_id = r.bank_id"
        " AND q.id <= r.max_question_id"
        " WHERE r.bank_id IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_table("ai_audit_run_questions")
