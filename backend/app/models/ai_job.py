"""AI 长任务队列（`AiMcpIntegration.md` §5.6）。

用于 `extract` / `index` / `reindex` 三类任务。目标恒为一个**资料版本**
（`source_document_versions.id`），所以只需要 `job_type` + `target_id`。

并发语义（AC-AI-08）：

- worker 用 `SELECT … FOR UPDATE SKIP LOCKED` 逐条领取，同一 job 只会被一个 worker 拿到；
- 每条任务**独立事务**，单条失败不得终止整个 worker 轮次；
- 进度是服务端的真实计数（`completed_units` / `failed_units`），前端不得造假增长。
"""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)

from app.core.database import Base

#: 任务类型。目标恒为资料版本 ID。
AI_JOB_TYPES = ("extract", "index", "reindex")

#: 任务状态机（§5.6）。
AI_JOB_STATUSES = (
    "queued",
    "running",
    "succeeded",
    "partial_failed",
    "failed",
    "cancelled",
)

#: 已经结束、不再被 worker 领取的状态。
AI_JOB_TERMINAL_STATUSES = ("succeeded", "partial_failed", "failed", "cancelled")

#: 还没跑完的状态（= 队列中或正在跑）。用来判断"这个目标上是否已有在途任务"，
#: 避免同一份内容被重复排队。由上面两个常量推导，新增状态时不会漏改。
AI_JOB_ACTIVE_STATUSES = tuple(
    status for status in AI_JOB_STATUSES if status not in AI_JOB_TERMINAL_STATUSES
)

_TYPES_IN = ", ".join(f"'{value}'" for value in AI_JOB_TYPES)
_STATUSES_IN = ", ".join(f"'{value}'" for value in AI_JOB_STATUSES)


class AiJob(Base):
    __tablename__ = "ai_jobs"

    __table_args__ = (
        CheckConstraint(f"job_type IN ({_TYPES_IN})", name="ck_ai_jobs_job_type"),
        CheckConstraint(f"status IN ({_STATUSES_IN})", name="ck_ai_jobs_status"),
        # 领取查询固定按 (status, created_at) 过滤并排序。
        Index("ix_ai_jobs_queue", "status", "created_at"),
        Index("ix_ai_jobs_target", "job_type", "target_id"),
    )

    id = Column(BigInteger, primary_key=True, index=True)
    job_type = Column(String(20), nullable=False)
    target_id = Column(BigInteger, nullable=False)
    status = Column(String(20), nullable=False, server_default="queued")
    total_units = Column(Integer, nullable=False, server_default="0")
    completed_units = Column(Integer, nullable=False, server_default="0")
    failed_units = Column(Integer, nullable=False, server_default="0")
    retry_count = Column(Integer, nullable=False, server_default="0")
    max_retries = Column(Integer, nullable=False, server_default="3")
    #: 领取者标识（worker 实例名），便于排查"任务卡在谁手里"。
    locked_by = Column(String(100), nullable=True)
    locked_at = Column(DateTime(timezone=True), nullable=True)
    heartbeat_at = Column(DateTime(timezone=True), nullable=True)
    error_code = Column(String(100), nullable=True)
    error_message = Column(Text, nullable=True)
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
