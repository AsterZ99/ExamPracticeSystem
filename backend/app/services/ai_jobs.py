"""AI 长任务队列的领取与推进（`AiMcpIntegration.md` §5.6；AC-AI-08）。

三条并发语义，一条都不能少：

1. **同一 job 只被领一次** —— 领取走 `SELECT … FOR UPDATE SKIP LOCKED`：
   两个 worker 同时来领，后到者的查询会**跳过**被锁住的行，而不是等锁或重复执行。
   真正的保证来自「`queued` → `running` 的状态跃迁在同一事务里提交」这件事本身。
2. **单条失败不拖垮整轮** —— 每条 job 在自己的事务里跑；异常被限制在它自己身上，
   记成结构化错误后按重试次数决定「重新排队」还是「终态 failed」。
3. **进度是真实计数** —— `total_units` / `completed_units` / `failed_units` 由任务自己写，
   前端直接读；这里不提供任何"看起来在动"的假进度。
4. **长任务期间心跳不断**（Q52/AUD-AI-02）—— `supervise_heartbeat()` 在任务体执行期间
   定期刷新 `heartbeat_at`，否则超过 `HEARTBEAT_STALE_SECONDS` 的合法长任务会被
   第二个 worker 当成"掉线的残局"重新领走，同一份工作被做两遍。
5. **领取要有租约，写入要带 token**（Q59/RA-AI-01）—— 心跳过期后任务可以被第二个
   worker 领走，这是设计内行为；但**原 worker 恢复后不能继续写**。每次
   `claim_next()` 都发一个不可复用的 `claim_token`，心跳、进度、收尾全部带
   这个 token 条件更新：任务已被别人领走时旧 token 更新 0 行，续不了租也
   收不了尾。光有 30 秒心跳只降低撞车概率，不提供归属保证。

本模块**不含业务知识**：任务体由调用方以 handler 形式注入。
"""

from __future__ import annotations

import logging
import secrets
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import and_, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.models.ai_job import (
    AI_JOB_ACTIVE_STATUSES,
    AiJob,
    coerce_warnings,
    conflict_group,
)
from app.services.upload_limits import UploadValidationError

logger = logging.getLogger(__name__)

#: 心跳超过这个时长仍停在 `running` 的任务，视为 worker 已经掉线，允许被重新领取。
HEARTBEAT_STALE_SECONDS = 300

#: 长任务执行期间刷心跳的间隔（Q52/AUD-AI-02）。
#: 必须远小于 `HEARTBEAT_STALE_SECONDS`，否则"还活着的任务"会被自己人回收 ——
#: 300 / 30 = 10 倍余量，够容忍几次数据库抖动。
HEARTBEAT_INTERVAL_SECONDS = 30.0

#: 默认重试上限。
DEFAULT_MAX_RETRIES = 3

#: 任务体意外崩溃时使用的错误码（与业务错误区分开）。
UNEXPECTED_ERROR_CODE = "AI_JOB_UNEXPECTED"


@dataclass(frozen=True)
class JobOutcome:
    """任务体汇报的结果。状态不再单独传，由计数**推导**，避免自相矛盾。"""

    total_units: int
    completed_units: int
    failed_units: int = 0
    error_code: str | None = None
    error_message: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.error_code or self.completed_units == 0:
            return "failed"
        if self.failed_units:
            return "partial_failed"
        return "succeeded"


#: 任务体签名：拿到会话与已领取的 job，返回结果；抛异常即视为该任务失败。
JobHandler = Callable[[Session, AiJob], JobOutcome]


def enqueue(
    db: Session,
    *,
    job_type: str,
    target_id: int,
    created_by: int | None = None,
    total_units: int = 0,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> AiJob:
    """把一个任务放进队列并提交。

    无去重语义 —— 需要保证"同一目标至多一条在途任务"的调用方（Q60/RA-AI-02）
    应使用 `enqueue_exclusive()`。
    """

    job = AiJob(
        job_type=job_type,
        target_id=target_id,
        status="queued",
        total_units=total_units,
        max_retries=max_retries,
        created_by=created_by,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def enqueue_exclusive(
    db: Session,
    *,
    job_type: str,
    target_id: int,
    created_by: int | None = None,
    total_units: int = 0,
    max_retries: int = DEFAULT_MAX_RETRIES,
    lock: Callable[[Session, int], None] | None = None,
) -> tuple[AiJob, bool]:
    """入队一条任务，并保证**同冲突组的任务对同一目标至多一条在途**（Q60/RA-AI-02）。

    冲突组见 `AI_JOB_CONFLICT_GROUPS`：已有**同组**在途任务时不报错、也不排
    第二条，而是把既有任务原样返回（`reused=True`）—— 对管理员来说，
    "连点两次 reindex"的正确结果就是第二次拿到第一次那条。异组不互斥：
    worker 的「抽取成功 → 排索引」衔接发生在 extract 仍 `running` 的时候，
    一刀切的"同目标单任务"会把衔接挡死。

    `lock` 是可选的行锁回调（如 `source_documents.lock_version_row`），在
    「查在途 → 插任务」之前对目标行加锁，把竞态窗口收进同一事务；SQLite
    车道没有行锁语义，由它的单写者串行化兜底。真正的最后防线是部分唯一
    索引 `uq_ai_jobs_active_extract` / `uq_ai_jobs_active_index`：两个并发
    入队都闯过检查时，后提交的会撞索引，这里把它翻译成"复用赢家"而不是 500。
    """

    group = conflict_group(job_type)

    if lock is not None:
        lock(db, target_id)

    def _active() -> AiJob | None:
        return (
            db.query(AiJob)
            .filter(
                AiJob.target_id == target_id,
                AiJob.job_type.in_(sorted(group)),
                AiJob.status.in_(AI_JOB_ACTIVE_STATUSES),
            )
            .order_by(AiJob.id.desc())
            .first()
        )

    existing = _active()
    if existing is not None:
        # 回滚只为释放行锁 —— 本事务没有任何待写数据。
        db.rollback()
        return existing, True

    try:
        job = AiJob(
            job_type=job_type,
            target_id=target_id,
            status="queued",
            total_units=total_units,
            max_retries=max_retries,
            created_by=created_by,
        )
        db.add(job)
        db.commit()
    except IntegrityError:
        # 并发对手先提交了同目标的在途任务：复用它，而不是让 500 冒上去。
        db.rollback()
        winner = _active()
        if winner is None:
            raise
        return winner, True
    db.refresh(job)
    return job, False


def claim_next(db: Session, *, worker_id: str, now: datetime | None = None) -> AiJob | None:
    """领取下一条可执行任务；没有就返回 None。

    可领取 = 队列里排在最前的 `queued`，或心跳已经过期的 `running`（原 worker 掉线）。
    每次领取都发一个新的 `claim_token`（Q59/RA-AI-01）：它就是本次领取的
    租约，心跳/进度/收尾都要带上它做条件更新。
    """

    moment = now or now_utc()
    stale_before = moment - timedelta(seconds=HEARTBEAT_STALE_SECONDS)
    job = (
        db.query(AiJob)
        .filter(
            or_(
                AiJob.status == "queued",
                and_(AiJob.status == "running", AiJob.heartbeat_at < stale_before),
            )
        )
        .order_by(AiJob.created_at, AiJob.id)
        # 关键：跳过已被别的 worker 锁住的行，而不是排队等锁。
        .with_for_update(skip_locked=True)
        .first()
    )
    if job is None:
        db.rollback()
        return None

    job.status = "running"
    job.locked_by = worker_id
    job.locked_at = moment
    job.heartbeat_at = moment
    # 租约：每次领取都必须换新 token —— 这是"旧 worker 写不进来"的根据。
    job.claim_token = secrets.token_urlsafe(24)
    if job.started_at is None:
        job.started_at = moment
    db.commit()
    db.refresh(job)
    return job


def heartbeat(
    db: Session, job: AiJob, *, claim_token: str | None = None, now: datetime | None = None
) -> bool:
    """刷新心跳，让别的 worker 知道这条任务还活着。

    条件更新：只在自己仍是领取者（token 匹配且仍 `running`）时写入。
    返回 False 表示租约已失效 —— 调用方应当停止为这条任务做任何事。
    """

    token = job.claim_token if claim_token is None else claim_token
    result = db.execute(
        update(AiJob)
        .where(
            AiJob.id == job.id,
            AiJob.claim_token == token,
            AiJob.status == "running",
        )
        .values(heartbeat_at=now or now_utc())
    )
    db.commit()
    if result.rowcount == 0:
        logger.warning("AI 任务 %s 的租约已失效，心跳被丢弃", job.id)
        return False
    return True


@contextmanager
def supervise_heartbeat(
    job_id: int,
    *,
    claim_token: str,
    session_factory: Callable[[], Session],
    interval: float = HEARTBEAT_INTERVAL_SECONDS,
) -> Iterator[None]:
    """任务体执行期间在**另一个会话**里定期刷心跳（Q52/AUD-AI-02）。

    为什么要单独的会话：任务体的会话在长批次里可能长时间处于"开着事务"的状态，
    心跳的 UPDATE 走同一个会话要么被卷入它的事务，要么在它回滚时一起消失。
    用独立会话刷心跳，语义就是"另一个连接看到这条任务还在动"——正是
    `claim_next()` 判断"原 worker 是否掉线"时看到的那个视角。

    `claim_token` 必须传**本次领取**拿到的那个（Q59/RA-AI-01）：任务被回收
    重领后，条件更新命中 0 行，心跳线程立刻收手 —— 原 worker 不再续租，
    也不会在 finish 时覆盖新领取者的结果。

    `session_factory` 由调用方注入（worker 传 `SessionLocal`），本模块因此
    仍然不依赖全局会话状态，测试可以塞一个自己的工厂。

    心跳失败**绝不**让任务本身失败：它只是运维信号，出错就记一条 warning 继续。
    """

    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(interval):
            session: Session | None = None
            try:
                session = session_factory()
                result = session.execute(
                    update(AiJob)
                    .where(
                        AiJob.id == job_id,
                        AiJob.claim_token == claim_token,
                        AiJob.status == "running",
                    )
                    .values(heartbeat_at=now_utc())
                )
                if result.rowcount == 0:
                    # 已经不在这条 worker 手里（跑完、被撤销、被回收重领）：停手。
                    session.rollback()
                    return
                session.commit()
            except Exception:  # noqa: BLE001 - 心跳是运维信号，不能影响任务本身
                logger.warning("AI 任务 %s 的心跳刷新失败", job_id, exc_info=True)
                if session is not None:
                    session.rollback()
            finally:
                if session is not None:
                    session.close()

    thread = threading.Thread(target=beat, name=f"ai-job-heartbeat-{job_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        # 等它把当前这一轮做完；超时也不阻塞任务收尾（线程是 daemon）。
        thread.join(timeout=min(interval, 5.0))


def record_progress(
    db: Session,
    job: AiJob,
    *,
    total_units: int | None = None,
    completed_units: int | None = None,
    failed_units: int | None = None,
    claim_token: str | None = None,
) -> bool:
    """写入真实进度（前端读到的就是这些数，不做假增长）。

    与心跳同一条租约规则：token 不匹配（任务已被回收重领）时**什么都不写**，
    返回 False —— 旧领取者的进度数字没有资格留在行上。
    """

    token = job.claim_token if claim_token is None else claim_token
    values: dict[str, object] = {"heartbeat_at": now_utc()}
    if total_units is not None:
        values["total_units"] = total_units
    if completed_units is not None:
        values["completed_units"] = completed_units
    if failed_units is not None:
        values["failed_units"] = failed_units
    result = db.execute(
        update(AiJob)
        .where(AiJob.id == job.id, AiJob.claim_token == token, AiJob.status == "running")
        .values(**values)
    )
    db.commit()
    if result.rowcount == 0:
        logger.warning("AI 任务 %s 的租约已失效，进度写入被丢弃", job.id)
        return False
    return True


def finish(
    db: Session,
    job: AiJob,
    outcome: JobOutcome,
    *,
    claim_token: str | None = None,
    now: datetime | None = None,
) -> AiJob:
    """按结果收尾：整体失败且还有重试额度就重新排队，否则落终态。

    收尾同样受租约约束（Q59/RA-AI-01）：`claim_token` 不匹配时**丢弃本次
    结果**并返回数据库里的现状 —— 后收尾的旧 worker 不得覆盖新领取者或
    已落账的终态。`claim_token` 参数给 `execute_claimed()` 用：异常路径上
    会话已回滚、ORM 对象过期，必须用它**在领取时刻**捕获的 token，而不是
    重新从数据库读（那会读到新领取者的 token，等于把锁钥匙交给对手）。
    """

    moment = now or now_utc()
    token = job.claim_token if claim_token is None else claim_token

    values: dict[str, object] = {
        "total_units": outcome.total_units,
        "completed_units": outcome.completed_units,
        "failed_units": outcome.failed_units,
        "error_code": outcome.error_code,
        "error_message": outcome.error_message,
        # 警告落账（Q53/AUD-AI-03）：正文抽取挪进后台之后，这些提示没有别的落点。
        # 只在这里写，不参与状态推导 —— 有警告不等于失败。
        "warnings": coerce_warnings(outcome.warnings) or None,
    }

    status = outcome.status
    if status == "failed" and job.retry_count < job.max_retries:
        # 重新排队：清掉领取者信息与租约，让下一条查询能再次看到它。
        values.update(
            {
                "status": "queued",
                "retry_count": AiJob.retry_count + 1,
                "locked_by": None,
                "locked_at": None,
                "heartbeat_at": None,
                "claim_token": None,
            }
        )
    else:
        values.update({"status": status, "finished_at": moment})

    result = db.execute(
        update(AiJob)
        .where(AiJob.id == job.id, AiJob.claim_token == token)
        .values(**values)
    )
    lost = result.rowcount == 0
    db.commit()
    db.expire_all()
    current = db.get(AiJob, job.id)
    if lost:
        logger.warning(
            "AI 任务 %s 的租约已失效，本次收尾被丢弃（现状：status=%s）",
            job.id,
            current.status if current is not None else "?",
        )
    return current if current is not None else job


def cancel(db: Session, job: AiJob) -> AiJob:
    """撤销一条还没被领走的任务。"""

    if job.status == "queued":
        job.status = "cancelled"
        job.finished_at = now_utc()
        db.commit()
        db.refresh(job)
    return job


def execute_claimed(
    db: Session,
    job: AiJob,
    handler: JobHandler,
    *,
    session_factory: Callable[[], Session] | None = None,
    heartbeat_interval: float = HEARTBEAT_INTERVAL_SECONDS,
) -> AiJob:
    """跑一条已领取的任务，并把它的失败**限制在它自己身上**。

    这里刻意吞掉异常：一条任务炸了不该让整个 worker 轮次停下来，
    这正是 AC-AI-08「单任务失败不终止其他任务」的实现点。

    `session_factory` 给了就在任务体执行期间**持续刷心跳**（Q52/AUD-AI-02）；
    不给就不刷（单元测试直接调这个函数时不必起线程）。
    """

    job_id = job.id
    # 租约 token 必须在**任何事务工作之前**捕获（Q59/RA-AI-01）：handler 里的
    # rollback 会让 ORM 对象过期，之后再读 `job.claim_token` 会从数据库重新
    # 加载 —— 那可能已经是新领取者的 token 了。收尾必须用领取时刻的这一份。
    claim_token = job.claim_token
    try:
        if session_factory is None:
            outcome = handler(db, job)
        else:
            with supervise_heartbeat(
                job_id,
                claim_token=claim_token,
                session_factory=session_factory,
                interval=heartbeat_interval,
            ):
                outcome = handler(db, job)
    except UploadValidationError as exc:
        # 业务校验类失败：错误码直接透传，便于前端按码提示。
        db.rollback()
        return finish(
            db,
            db.get(AiJob, job_id),
            JobOutcome(
                total_units=job.total_units,
                completed_units=job.completed_units,
                failed_units=job.failed_units,
                error_code=exc.code,
                error_message=str(exc),
            ),
            claim_token=claim_token,
        )
    except Exception as exc:  # noqa: BLE001 - 单条任务的异常必须被隔离
        db.rollback()
        return finish(
            db,
            db.get(AiJob, job_id),
            JobOutcome(
                total_units=job.total_units,
                completed_units=job.completed_units,
                failed_units=job.failed_units,
                error_code=UNEXPECTED_ERROR_CODE,
                error_message=f"{type(exc).__name__}: {exc}",
            ),
            claim_token=claim_token,
        )
    return finish(db, job, outcome, claim_token=claim_token)


def run_worker(
    db: Session,
    handler: JobHandler,
    *,
    worker_id: str,
    max_jobs: int | None = None,
    session_factory: Callable[[], Session] | None = None,
    heartbeat_interval: float = HEARTBEAT_INTERVAL_SECONDS,
) -> int:
    """把当前可领取的任务全部跑完（或跑到 `max_jobs`），返回处理条数。

    注意：即使某条任务失败，循环也会继续 —— 失败只体现在那条任务自己的状态上。
    `handler` 可以是**单个任务体**，也可以是一个按 `job_type` 分发的可调用对象
    （生产入口 `app.ai_worker` 走后者），本函数不需要知道区别。
    """

    handled = 0
    while max_jobs is None or handled < max_jobs:
        job = claim_next(db, worker_id=worker_id)
        if job is None:
            break
        execute_claimed(
            db,
            job,
            handler,
            session_factory=session_factory,
            heartbeat_interval=heartbeat_interval,
        )
        handled += 1
    return handled
