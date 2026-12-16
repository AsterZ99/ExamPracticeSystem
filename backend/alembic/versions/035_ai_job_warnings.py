"""add ai_jobs.warnings

Revision ID: 035
Revises: 034
Create Date: 2026-09-23

Q53/AUD-AI-03 的配套迁移：把正文抽取从 HTTP 请求挪进后台任务之后，
抽取期产生的 warnings（"第 N 页没有可提取文本""已抽取 K 张表格"…）
原来只跟着 `POST …/process` 的响应返回一次，挪走之后就没有落点了 ——
而它们正是管理员判断"这份扫描件为什么抽不出东西"的依据。

所以给任务行加一个 `warnings` 列，语义是「本条任务体自己报告的非致命提示」，
与 `error_code`/`error_message`（致命失败）严格分开：

- **存 JSON 数组**而不是把多行文本塞进 Text：warnings 是**列表**，
  用分隔符拼串会在"某条警告里恰好有分隔符"时静默变形，而 JSON 不会；
  条数本来就有上限（`MAX_WARNINGS = 20`），不存在体积问题。
- 可空：历史行与不产生警告的任务体（如 `index`）都为 NULL，
  读侧把 NULL 与 `[]` 视为同一件事。
"""

from alembic import op
import sqlalchemy as sa


revision = "035"
down_revision = "034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_jobs", sa.Column("warnings", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_jobs", "warnings")
