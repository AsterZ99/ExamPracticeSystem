"""AI 长任务的消费者（Q52/AUD-AI-02；`AiMcpIntegration.md` §5.6、§6.3）。

**为什么必须存在这个模块。** P1 的资料 API 会把任务写进 `ai_jobs`（`queued`），
但仓库里没有任何东西去领它 —— `run_worker()` 当时只有定义和测试调用。
后果不是"任务慢"，而是**任务永远不动**：资料停在 `uploaded`，
`chunk_embeddings` 一行都不会出现，语义/混合检索拿到的是
`EMBEDDING_PROFILE_MISSING` 或空范围。§6.3 的
「上传 → 抽取 → 索引 → 可检索」在机制上是断的，断在这一环。

本模块只做三件事，都不是业务逻辑：

1. **按 `job_type` 派发** 到 `source_documents.process_extract`
   （`extract` / `reindex`）或 `ai_indexing.process_index`（`index`）；
2. **抽取成功后把索引任务排进队列** —— 这是 §6.3 的衔接点。关着
   `AI_EMBEDDING_ENABLED` 或还没有 active profile 时**不排**，
   而是把原因写进任务的 `warnings`：排一条注定失败的任务只会把一个
   本来健康的版本打成 `failed`；
3. **给长任务挂心跳监护**（`ai_jobs.supervise_heartbeat`）：抽取/索引都可能在
   一个任务里跑几分钟，不刷心跳就会被第二个 worker 当成掉线的残局重新领走。

**入口形态**（语义相同，`--once` 给测试与运维"把这批任务清掉"用）：

    docker compose --profile ai-worker up -d worker     # 常驻
    uv run python -m app.ai_worker --once               # 跑一轮就退出

**边界**：worker 不做任何判定策略（不改范围、不改状态机、不重试策略）——
这些都在服务层，它只负责"谁来跑"。
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import socket
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.logging_config import setup_logging
from app.models.ai_job import AiJob
from app.services import ai_indexing, ai_jobs, ai_search
from app.services.ai_embedding import EmbeddingConfig
from app.services.ai_jobs import JobHandler, JobOutcome
from app.services.db_backup import restore_in_progress
from app.services.source_documents import process_extract
from app.services.upload_limits import UploadValidationError

logger = logging.getLogger(__name__)

#: 队列空时的轮询间隔。任务队列是 DB 表，轮询本身就够用；
#: 引入消息中间件在这个规模上只会多一个要运维的东西。
DEFAULT_POLL_INTERVAL_SECONDS = 3.0

#: 未知 `job_type` 的错误码。走到这里说明入队方与派发表脱节了 ——
#: 不能静默丢弃（那会让任务永远 `queued`），要以带码失败落账。
JOB_TYPE_UNKNOWN = "AI_JOB_TYPE_UNKNOWN"

#: 索引未排队的原因码，写进任务的 warnings，便于运维从任务行直接看出"为什么没有向量"。
INDEX_SKIPPED_EMBEDDING_DISABLED = "AI_EMBEDDING_ENABLED=false"
INDEX_SKIPPED_PROFILE_MISSING = "尚无 active embedding profile"
INDEX_ALREADY_QUEUED = "该版本上已有在途的索引任务"


def build_handlers(
    *,
    embedder: ai_indexing.Embedder | None = None,
    embedding_config: EmbeddingConfig | None = None,
) -> dict[str, JobHandler]:
    """任务体派发表。`job_type` 的取值由 `AI_JOB_TYPES` 定义，这里是它的消费者。

    注入点只影响**怎么得到向量**（测试替身 vs 真实 llama.cpp），
    不影响状态机、重试与范围判定 —— 那些都在各自的服务层里。
    """

    def handle_extract(db: Session, job: AiJob) -> JobOutcome:
        return _extract_then_schedule_index(db, job)

    def handle_reindex(db: Session, job: AiJob) -> JobOutcome:
        # P1 的语义：reindex = 重跑抽取与分块；抽取完成后同样要接索引。
        return _extract_then_schedule_index(db, job)

    def handle_index(db: Session, job: AiJob) -> JobOutcome:
        return ai_indexing.process_index(
            db, job, config=embedding_config, embedder=embedder
        )

    return {"extract": handle_extract, "reindex": handle_reindex, "index": handle_index}


def _extract_then_schedule_index(db: Session, job: AiJob) -> JobOutcome:
    """抽取（或重建抽取产物）成功后排入索引任务。"""

    outcome = process_extract(db, job)
    if outcome.status == "failed":
        # 抽取本身就没成：没有任何东西可索引，也不要给失败的任务再添一条任务。
        return outcome

    scheduled, reason = _schedule_index(db, job)
    note = "已排入索引任务" if scheduled else f"索引未排队：{reason}"
    return replace(outcome, warnings=[*outcome.warnings, note])


def _schedule_index(db: Session, job: AiJob) -> tuple[bool, str | None]:
    """为刚抽取好的版本排一条 `index` 任务。返回 (是否排队, 未排的原因)。

    三道闸门，顺序有讲究：先看 embedding 总开关（关着就根本不该排），
    再看有没有 active profile（没有的话 `process_index` 必然带码失败，
    会把一个健康的版本打成 `failed`），最后看在途任务去重。
    """

    if not settings.AI_EMBEDDING_ENABLED:
        return False, INDEX_SKIPPED_EMBEDDING_DISABLED
    if ai_search.active_profile(db) is None:
        return False, INDEX_SKIPPED_PROFILE_MISSING

    # enqueue_exclusive（Q60/Q66）：`index` 与抽取族互为冲突，但排这条
    # index 的抽取任务（job 自己）是**前置**而非对手 —— 它的业务写入已在
    # 入队前全部提交，`ignore_job_ids` 把它从冲突检查里排除，衔接才不会被
    # 自己人挡死。除此之外的同版本冲突（如管理员在索引在途时触发的
    # reindex）会以 AiJobConflictError 被显式拒绝；同型在途则复用
    # （reused=True，按"已在途"记原因）。并发竞态由部分唯一索引兜底。
    _, reused = ai_jobs.enqueue_exclusive(
        db,
        job_type="index",
        target_id=job.target_id,
        created_by=job.created_by,
        ignore_job_ids=(job.id,),
    )
    if reused:
        return False, INDEX_ALREADY_QUEUED
    return True, None


class JobDispatcher:
    """把一个 `Mapping[job_type, handler]` 变成 `ai_jobs` 认得的单个任务体。

    这样 `ai_jobs.run_worker()` 不必知道"派发"这回事 —— 它拿到的仍然是一个
    `(db, job) -> JobOutcome`，循环、心跳、失败隔离全都不用改。
    """

    def __init__(
        self,
        handlers: Mapping[str, JobHandler],
        *,
        session_factory: Callable[[], Session] | None = None,
    ) -> None:
        self._handlers = dict(handlers)
        # 默认值取 None 而不是 `SessionLocal`：把 `SessionLocal` 写成默认参数会在
        # **定义时**求值并永久绑定，之后 patch 模块属性也换不掉它（Q52 自测踩到过）。
        self.session_factory = session_factory

    @property
    def job_types(self) -> tuple[str, ...]:
        return tuple(sorted(self._handlers))

    def __call__(self, db: Session, job: AiJob) -> JobOutcome:
        handler = self._handlers.get(job.job_type)
        if handler is None:
            # 不能静默跳过：静默 = 任务永远 queued，比失败更难排查。
            raise UploadValidationError(
                JOB_TYPE_UNKNOWN,
                f"没有 job_type={job.job_type!r} 的处理器（已注册：{self.job_types}）",
                context={"job_type": job.job_type, "registered": list(self.job_types)},
            )
        return handler(db, job)


def default_worker_id() -> str:
    """worker 标识：`<主机名>-<pid>`。写进 `ai_jobs.locked_by`，用于排查"卡在谁手里"。"""

    return f"{socket.gethostname()}-{os.getpid()}"


def drain_queue(
    *,
    handler: JobHandler | JobDispatcher,
    worker_id: str,
    max_jobs: int | None = None,
    session_factory: Callable[[], Session] | None = None,
) -> int:
    """跑完当前队列里可领取的任务，返回处理条数。"""

    factory = session_factory or SessionLocal
    db: Session = factory()
    try:
        return ai_jobs.run_worker(
            db,
            handler,
            worker_id=worker_id,
            max_jobs=max_jobs,
            session_factory=factory,
            should_stop=lambda: restore_in_progress() is not None,
        )
    finally:
        db.close()


def _install_signal_handlers(stop: threading.Event) -> None:
    """SIGTERM/SIGINT 只设置停止标志：**不打断正在跑的任务**。

    运维执行 `docker compose stop worker` 时，正确行为是把当前这条任务跑完
    （任务表里的心跳会继续刷新），而不是留下一条 `running` 的僵尸行等
    `HEARTBEAT_STALE_SECONDS` 之后被别人回收重做。
    """

    def handler(signum, _frame) -> None:  # pragma: no cover - 需要真实信号
        logger.info("收到信号 %s，跑完当前任务后退出", signum)
        stop.set()

    for name in ("SIGTERM", "SIGINT"):
        sig = getattr(signal, name, None)
        if sig is None:  # pragma: no cover - Windows 没有 SIGTERM
            continue
        try:
            signal.signal(sig, handler)
        except (ValueError, OSError):  # pragma: no cover - 非主线程
            logger.warning("无法安装 %s 处理器（不在主线程？）", name, exc_info=True)


def run_forever(
    *,
    handler: JobHandler | JobDispatcher,
    worker_id: str,
    poll_interval: float = DEFAULT_POLL_INTERVAL_SECONDS,
    max_jobs: int | None = None,
    session_factory: Callable[[], Session] | None = None,
    stop: threading.Event | None = None,
) -> int:
    """常驻轮询：有任务就跑，没任务就等 `poll_interval` 秒。返回跑过的轮数。

    空转是有意的：队列是数据库表，没有"新任务到达"的事件可订阅。
    轮询间隔 3 秒意味着任务最多多等 3 秒 —— 对分钟级的抽取/索引任务无感。
    """

    factory = session_factory or SessionLocal
    stopper = stop if stop is not None else threading.Event()
    if stop is None:
        _install_signal_handlers(stopper)

    rounds = 0
    while not stopper.is_set():
        # Q148：数据库恢复期间 backend 会 DROP/CREATE 整个 public schema，
        # worker 若继续轮询会阻塞 DDL 或写进半恢复的库。恢复标记由 backend
        # 写在共享的备份卷上，worker 只读检查并暂停。
        if restore_in_progress() is not None:
            logger.warning("检测到数据库恢复标记，AI worker 暂停本轮")
            if stopper.wait(poll_interval):
                break
            continue
        handled = drain_queue(
            handler=handler,
            worker_id=worker_id,
            max_jobs=max_jobs,
            session_factory=factory,
        )
        rounds += 1
        if handled:
            logger.info("本轮处理 %s 条任务", handled)
        # 收到停止信号后：已经把手上的活干完，不再等下一轮。
        if stopper.is_set():
            break
        if handled == 0 and stopper.wait(poll_interval):
            break
    return rounds


def _log_startup(worker_id: str, handler: JobDispatcher) -> None:
    logger.info("AI worker 启动：worker_id=%s，已注册任务类型=%s", worker_id, handler.job_types)
    if not settings.AI_SOURCE_ENABLED:
        # 不是错误：存量实例上 AI 功能默认关闭，worker 空转是预期行为。
        # 但它必须显眼 —— "worker 在跑却什么都不做"最常见的解释就是这个开关。
        logger.warning(
            "AI_SOURCE_ENABLED=false：资料库接口被闸门拦住，队列不会产生新任务"
        )
    if not settings.AI_EMBEDDING_ENABLED:
        logger.warning(
            "AI_EMBEDDING_ENABLED=false：抽取完成后不会自动排入索引任务，"
            "检索将没有向量可用"
        )


def main(argv: Sequence[str] | None = None) -> int:
    """命令行入口：`python -m app.ai_worker [--once] [--max-jobs N] [--poll-interval S]`。"""

    parser = argparse.ArgumentParser(
        prog="python -m app.ai_worker",
        description="AI 长任务消费者（抽取 / 索引 / 重建）。",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="跑一轮就退出（队列清空即返回），用于测试与运维把当前这批任务清掉",
    )
    parser.add_argument(
        "--max-jobs", type=int, default=None, help="一轮最多处理多少条（默认不限）"
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=DEFAULT_POLL_INTERVAL_SECONDS,
        help="队列空时的轮询间隔秒数（默认 3）",
    )
    parser.add_argument("--worker-id", default=None, help="覆盖 worker 标识（默认 <主机名>-<pid>）")
    args = parser.parse_args(argv)

    setup_logging()
    worker_id = args.worker_id or default_worker_id()
    handler = JobDispatcher(build_handlers())
    _log_startup(worker_id, handler)

    if args.once:
        handled = drain_queue(
            handler=handler, worker_id=worker_id, max_jobs=args.max_jobs
        )
        logger.info("--once 结束：处理 %s 条任务", handled)
        return 0

    run_forever(
        handler=handler,
        worker_id=worker_id,
        poll_interval=args.poll_interval,
        max_jobs=args.max_jobs,
    )
    logger.info("AI worker 退出：worker_id=%s", worker_id)
    return 0


if __name__ == "__main__":  # pragma: no cover - 命令行入口
    raise SystemExit(main())
