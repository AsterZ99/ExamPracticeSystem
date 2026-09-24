"""ai_jobs: claim_token lease + one active job per target

Revision ID: 036
Revises: 035
Create Date: 2026-09-24

第二轮审计（RA-AI-01/02，Q59/Q60）的配套迁移，两件事：

1. **`claim_token`**（Q59/RA-AI-01）：失联任务被回收重领之后，原 worker
   恢复时仍能续租、写结果、收尾 —— 因为心跳与收尾只检查 `status`，
   不核对「这条任务现在归谁」。给每次领取发一个不可复用的租约令牌，
   心跳/进度/收尾都带 token 条件更新，旧领取者更新 0 行即出局。
   可空：只有被领取过的任务才有 token；重队（requeue）时清空。

2. **部分唯一索引 `uq_ai_jobs_active_extract` / `uq_ai_jobs_active_index`**
   （Q60/RA-AI-02）：同一目标上**同冲突组**的任务至多一条 `queued`/`running`。
   冲突组按"谁会同时改同一份数据"划分：`extract` 与 `reindex` 都重写版本的
   chunk 与状态，共享一条索引；`index` 只写向量、单独一条 —— worker 的
   「抽取成功 → 排索引」衔接发生在 extract 仍 `running` 的时候，若把 index
   并进同一组，衔接会被自己人挡死。应用层「先查后插」收窄窗口，索引在
   数据库层兜底 —— 并发竞态的最后防线必须是约束，不能是时序。

迁移可重入性说明：生产上不存在「同目标同组双在途」的存量数据 —— 在此之前的
领取是单 worker 顺序执行的（`app.ai_worker` 是单进程循环），历史行最多
一条 queued/running。若确实存在脏数据，先清理再升级（索引创建会失败并明确报错）。
"""

from alembic import op
import sqlalchemy as sa


revision = "036"
down_revision = "035"
branch_labels = None
depends_on = None

_ACTIVE_EXTRACT_WHERE = "status IN ('queued', 'running') AND job_type IN ('extract', 'reindex')"
_ACTIVE_INDEX_WHERE = "status IN ('queued', 'running') AND job_type = 'index'"


def upgrade() -> None:
    op.add_column(
        "ai_jobs", sa.Column("claim_token", sa.String(length=64), nullable=True)
    )
    op.create_index(
        "uq_ai_jobs_active_extract",
        "ai_jobs",
        ["target_id"],
        unique=True,
        postgresql_where=sa.text(_ACTIVE_EXTRACT_WHERE),
        sqlite_where=sa.text(_ACTIVE_EXTRACT_WHERE),
    )
    op.create_index(
        "uq_ai_jobs_active_index",
        "ai_jobs",
        ["target_id"],
        unique=True,
        postgresql_where=sa.text(_ACTIVE_INDEX_WHERE),
        sqlite_where=sa.text(_ACTIVE_INDEX_WHERE),
    )


def downgrade() -> None:
    op.drop_index("uq_ai_jobs_active_index", table_name="ai_jobs")
    op.drop_index("uq_ai_jobs_active_extract", table_name="ai_jobs")
    op.drop_column("ai_jobs", "claim_token")
