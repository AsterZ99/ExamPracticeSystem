"""解析来源标记：questions.explanation_origin（AI 生成 / 人工填写）

Revision ID: 043
Revises: 042
Create Date: 2026-10-13

需求：AI 生成的解析必须在界面上带 `[AI生成]` 标识，学生与管理端都要能看到。

043 还带一次**证据回填**：本迁移之前已被接受的 `generate_explanation` /
`revise_explanation` 候选，若当前题目解析与其 `after_payload.explanation` 逐字一致，
说明展示中的正是那条 AI 解析，回填 `'ai'`；无此证据的历史数据保持 NULL。

`questions` 表此前没有任何溯源信息——解析可能来自三条路：
  1. AI 候选经人工审批写入（`ai_review._apply_to_question`）；
  2. 管理员在题目页新建/编辑，或从 Word/Excel 导入；
  3. 学生提交「知识补充」被管理员采纳（`supplements`）。

本迁移新增 `explanation_origin`（`'ai'` / `'human'` / NULL）：

- **AI 接受**置 `'ai'`；人工路径置 `'human'`；解析被清空时置 NULL。
- **列为 nullable**：043 之前的既有题目没有溯源信息（无法回溯判定），
  保持 NULL —— 界面不显示标记，而不是猜一个来源。
- 快照（`exam_sessions` / `attempts` / `practice_attempts` 的
  `question_snapshot`）在**写入时**由 `_snapshot_question` 等复制该字段：
  结果详情读的是快照，标记必须与快照里的解析文本同源，不能回查实时题目。
"""

from alembic import op
import sqlalchemy as sa


revision = "043"
down_revision = "042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "questions",
        sa.Column("explanation_origin", sa.String(length=10), nullable=True),
    )

    # **证据回填**：本迁移之前已被接受的 AI 解析候选，如果当前题目解析与该候选
    # 的 `after_payload.explanation` 逐字一致，就说明现在展示的正是那条 AI 解析
    # ——回填 'ai'。没有这条证据的历史数据保持 NULL（不猜来源）。
    op.execute(
        """
        UPDATE questions AS q
           SET explanation_origin = 'ai'
          FROM ai_proposal_items AS i
         WHERE i.question_id = q.id
           AND i.status = 'accepted'
           AND i.kind IN ('generate_explanation', 'revise_explanation')
           AND q.explanation IS NOT NULL
           AND i.after_payload ->> 'explanation' = q.explanation
        """
    )


def downgrade() -> None:
    op.drop_column("questions", "explanation_origin")
