"""AI 长任务队列（`AiMcpIntegration.md` §5.6）。

用于 `extract` / `index` / `reindex` 三类任务。目标恒为一个**资料版本**
（`source_document_versions.id`），所以只需要 `job_type` + `target_id`。

并发语义（AC-AI-08；Q59/Q60/RA-AI-01/02 补强）：

- worker 用 `SELECT … FOR UPDATE SKIP LOCKED` 逐条领取，同一 job 只会被一个 worker 拿到；
- 每次领取都分配**不可复用的 `claim_token`**（Q59/RA-AI-01）：心跳、进度、收尾都带
  这个 token 条件更新，旧领取者在任务被回收重领后**更新 0 行**，写不进任何东西；
- 同一目标上的在途任务按**复用 / 冲突**两类关系管理（Q60/Q66）：
  `extract` 与 `reindex` 互为**同义请求**（在途时复用，不排第二条）；
  `index` 同型去重；而**任何**针对同一版本的 `index` 与抽取类任务都**互为冲突**
  —— 它们会交错改写同一版本的 chunk / 向量 / 状态（Q66/TA-AI-02）。
  数据库层由部分唯一索引 `uq_ai_jobs_active_extract` / `uq_ai_jobs_active_index`
  兜底同型与同族去重；跨族冲突（reindex×index）在应用层拒绝并在执行时串行化，
  见 `enqueue_exclusive()` 与 `process_index()` 的忙碌守卫。
- 每条任务**独立事务**，单条失败不得终止整个 worker 轮次；
- 进度是服务端的真实计数（`completed_units` / `failed_units`），前端不得造假增长。
"""

from sqlalchemy import (
    JSON,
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
    text,
)

from app.core.database import Base

#: 任务类型。目标恒为资料版本 ID。
AI_JOB_TYPES = ("extract", "index", "reindex")

#: Q60/Q66 的任务类型关系模型。
#: `extract` 与 `reindex` 是**同义请求**（都重写版本的 chunk 与状态）：
#: 对同一目标，一者在途时另一者**复用**在途任务，而不是并列第二条。
AI_JOB_EXTRACT_FAMILY: frozenset[str] = frozenset({"extract", "reindex"})


def reuse_types(job_type: str) -> frozenset[str]:
    """入队时可以**复用**其在途实例的任务类型集合（Q60/RA-AI-02）。

    抽取族成员互相复用（管理员连点 process/reindex 的正确结果就是拿到同一条）；
    其余类型只复用同型。
    """

    if job_type in AI_JOB_EXTRACT_FAMILY:
        return AI_JOB_EXTRACT_FAMILY
    return frozenset({job_type})


def conflicting_types(job_type: str) -> frozenset[str]:
    """入队时**必须不存在在途实例**的任务类型集合（Q66/TA-AI-02）。

    `index` 读 chunk、写向量并改写版本状态，与重写 chunk 的抽取类任务并行
    会拿到不同数据快照 —— 所以 index 与抽取族互为硬冲突。唯一例外是
    worker 的「抽取成功 → 排索引」衔接：那个在途抽取任务就是**排这条
    index 的本人**，它的业务写入已全部提交，由 `enqueue_exclusive()` 的
    `ignore_job_ids` 参数放行（见该函数）。
    """

    if job_type in AI_JOB_EXTRACT_FAMILY:
        return frozenset({"index"})
    if job_type == "index":
        return AI_JOB_EXTRACT_FAMILY
    return frozenset({job_type})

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

#: 单条警告的入库长度上限。警告是给人看的提示，不是日志通道。
MAX_WARNING_CHARS = 500


def coerce_warnings(value: object) -> list[str]:
    """把 `warnings` 列的读值规整成 `list[str]`。

    三件事：NULL 与 `[]` 等价（列可空，历史行/不产生警告的任务体都是 NULL）；
    非列表的意外值不抛错也不外泄（只当没有警告）；每条都截断，避免
    "某条警告把整个响应撑大"。写入侧仍然由任务体自己给规整的列表。
    """

    if not isinstance(value, (list, tuple)):
        return []
    return [str(item)[:MAX_WARNING_CHARS] for item in value]


class AiJob(Base):
    __tablename__ = "ai_jobs"

    __table_args__ = (
        CheckConstraint(f"job_type IN ({_TYPES_IN})", name="ck_ai_jobs_job_type"),
        CheckConstraint(f"status IN ({_STATUSES_IN})", name="ck_ai_jobs_status"),
        # 领取查询固定按 (status, created_at) 过滤并排序。
        Index("ix_ai_jobs_queue", "status", "created_at"),
        Index("ix_ai_jobs_target", "job_type", "target_id"),
        # Q60/Q66：同型与同族任务对同一目标至多一条**在途**（queued/running），
        # 终态行不占坑。复用/冲突关系见 reuse_types()/conflicting_types()：
        # {extract, reindex} 同族去重（都重写 chunk），index 自身去重。
        # index 与抽取族的跨族冲突在应用层拒绝（enqueue_exclusive）并在
        # 执行时串行化（process_index 的忙碌守卫），因为「抽取成功后排索引」
        # 的合法交接要求两者允许短暂并存。PostgreSQL 与 SQLite 都支持部分索引；
        # 不支持方言语法的库由「先查后插」在应用层兜底。
        # PostgreSQL 与 SQLite 都支持部分索引；不支持方言语法的库由
        # `ai_jobs.enqueue_exclusive()` 的「先查后插」在应用层兜底。
        Index(
            "uq_ai_jobs_active_extract",
            "target_id",
            unique=True,
            postgresql_where=text(
                "status IN ('queued', 'running') AND job_type IN ('extract', 'reindex')"
            ),
            sqlite_where=text(
                "status IN ('queued', 'running') AND job_type IN ('extract', 'reindex')"
            ),
        ),
        Index(
            "uq_ai_jobs_active_index",
            "target_id",
            unique=True,
            postgresql_where=text(
                "status IN ('queued', 'running') AND job_type = 'index'"
            ),
            sqlite_where=text(
                "status IN ('queued', 'running') AND job_type = 'index'"
            ),
        ),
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
    #: 本次领取的租约令牌（Q59/RA-AI-01）。每次 `claim_next()` 都生成新的、
    #: 不可复用的值；心跳/进度/收尾都必须带上**自己领取时拿到的那个** token
    #: 条件更新。任务被回收重领后旧 token 更新 0 行 —— 原 worker 恢复后
    #: 既续不了租，也写不进结果。重队（requeue）时必须清空。
    claim_token = Column(String(64), nullable=True)
    error_code = Column(String(100), nullable=True)
    error_message = Column(Text, nullable=True)
    #: 任务体报告的非致命提示（Q53/AUD-AI-03）。与 error_* 严格分开：
    #: 有警告不改变任务状态，`failed` 也未必是警告引起的。
    #: Python 侧默认空列表，历史行读回 NULL 时由 `coerce_warnings()` 兜平。
    warnings = Column(JSON, nullable=True, default=list)
    created_by = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
