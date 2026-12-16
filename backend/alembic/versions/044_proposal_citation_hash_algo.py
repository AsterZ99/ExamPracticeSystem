"""Q123：暂存引用标注提交快照的算法身份（旧口径裸摘要不可证明正文未变）

Revision ID: 044
Revises: 043
Create Date: 2026-10-05

第二十六轮审计 Q123：旧口径（宽度+空白折叠）的裸摘要可能在"刷新后新正文
恰好等于旧正文的规范化结果"时与新逐字哈希**同值**（审计真实样例：
`请判断下方示例的字符宽度。示例:Ａ。` 的旧规范化摘要 ==
`请判断下方示例的字符宽度。示例:A。` 的逐字摘要 == `222c9c2c…`），
仅凭字符串相等无法证明"正文未变"。

本迁移给 `ai_proposal_citations` 增加 `chunk_content_hash_algo`：

- **提交时**（`submit_proposals`）快照从**实际正文**现场取逐字哈希，并
  记录算法身份 `literal-sha256-v1`（`source_extract.LITERAL_HASH_ALGO`）；
  不再复制 chunk 行的历史口径哈希；
- **决策时**（`_ensure_citations_current`）要求算法身份为逐字口径，否则
  抛 `CITATION_HASH_LEGACY` 显式拒绝接受，再与锁内重算的逐字哈希比对。

列为 nullable：044 之前（含上游 043）落库的既有暂存引用为 NULL —— 其裸摘要
来自哪一版口径不可证明（逐字或折叠都可能），审批一律拒绝并走"驳回后
对照当前资料重新提交"的受控流程；**不回填**成当前正文哈希，否则会把
"提交时的证据快照"改写成"当前证据"，把已变更内容伪装成旧证据。
"""

from alembic import op
import sqlalchemy as sa


revision = "044"
down_revision = "043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_proposal_citations",
        sa.Column("chunk_content_hash_algo", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ai_proposal_citations", "chunk_content_hash_algo")