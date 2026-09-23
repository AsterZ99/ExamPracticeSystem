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

本模块**不含业务知识**：任务体由调用方以 handler 形式注入。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.models.ai_job import AiJob, coerce_warnings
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
    """把一个任务放进队列并提交。"""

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


def claim_next(db: Session, *, worker_id: str, now: datetime | None = None) -> AiJob | None:
    """领取下一条可执行任务；没有就返回 None。

    可领取 = 队列里排在最前的 `queued`，或心跳已经过期的 `running`（原 worker 掉线）。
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
    if job.started_at is None:
        job.started_at = moment
    db.commit()
    db.refresh(job)
    return job


def heartbeat(db: Session, job: AiJob, *, now: datetime | None = None) -> None:
    """刷新心跳，让别的 worker 知道这条任务还活着。"""

    job.heartbeat_at = now or now_utc()
    db.commit()


@contextmanager
def supervise_heartbeat(
    job_id: int,
    *,
    session_factory: Callable[[], Session],
    interval: float = HEARTBEAT_INTERVAL_SECONDS,
) -> Iterator[None]:
    """任务体执行期间在**另一个会话**里定期刷心跳（Q52/AUD-AI-02）。

    为什么要单独的会话：任务体的会话在长批次里可能长时间处于"开着事务"的状态，
    心跳的 UPDATE 走同一个会话要么被卷入它的事务，要么在它回滚时一起消失。
    用独立会话刷心跳，语义就是"另一个连接看到这条任务还在动"——正是
    `claim_next()` 判断"原 worker 是否掉线"时看到的那个视角。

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
                job = session.get(AiJob, job_id)
                # 任务已经不在这条 worker 手里（跑完、被撤销、被回收）：停手。
                if job is None or job.status != "running":
                    return
                job.heartbeat_at = now_utc()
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
) -> None:
    """写入真实进度（前端读到的就是这些数，不做假增长）。"""

    if total_units is not None:
        job.total_units = total_units
    if completed_units is not None:
        job.completed_units = completed_units
    if failed_units is not None:
        job.failed_units = failed_units
    job.heartbeat_at = now_utc()
    db.commit()


def finish(
    db: Session, job: AiJob, outcome: JobOutcome, *, now: datetime | None = None
) -> AiJob:
    """按结果收尾：整体失败且还有重试额度就重新排队，否则落终态。"""

    moment = now or now_utc()
    job.total_units = outcome.total_units
    job.completed_units = outcome.completed_units
    job.failed_units = outcome.failed_units
    job.error_code = outcome.error_code
    job.error_message = outcome.error_message
    # 警告落账（Q53/AUD-AI-03）：正文抽取挪进后台之后，这些提示没有别的落点。
    # 只在这里写，不参与状态推导 —— 有警告不等于失败。
    job.warnings = coerce_warnings(outcome.warnings) or None

    status = outcome.status
    if status == "failed" and job.retry_count < job.max_retries:
        # 重新排队：清掉领取者信息，让下一条查询能再次看到它。
        job.status = "queued"
        job.retry_count += 1
        job.locked_by = None
        job.locked_at = None
        job.heartbeat_at = None
    else:
        job.status = status
        job.finished_at = moment
    db.commit()
    db.refresh(job)
    return job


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
    try:
        if session_factory is None:
            outcome = handler(db, job)
        else:
            with supervise_heartbeat(
                job_id, session_factory=session_factory, interval=heartbeat_interval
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
        )
    return finish(db, job, outcome)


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
