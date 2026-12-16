"""P1：AI 任务队列在**真 PostgreSQL** 上的并发语义（`AiMcpIntegration.md` §5.6；AC-AI-08）。

为什么这些用例不能放 SQLite 车道跑：

- `SELECT … FOR UPDATE SKIP LOCKED` 是 PostgreSQL 的行锁语义，SQLite 会**静默忽略**
  `with_for_update()`；在没有行锁的库上跑"两个 worker 只领一次"，测出来的
  "通过"毫无意义。
- `heartbeat_at` 是 `TIMESTAMPTZ`。SQLite 把 aware datetime 存成不带时区的字符串，
  「`now - 300s` 与心跳比较」这种判断只有在真库上才验得到时区是否对齐。

默认**跳过**；设置 `AI_TEST_DATABASE_URL`（`bash scripts/ai_test_env.sh url` 的输出）
后才执行。目标库的身份由 `tests/ai/guard.py` 在建立连接前校验（AC-AI-03）。
"""

from __future__ import annotations

import os
import threading
import unittest
from datetime import timedelta
from pathlib import Path

from sqlalchemy import NullPool, create_engine, text
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.models.ai_job import AiJob
from app.services.ai_jobs import (
    HEARTBEAT_STALE_SECONDS,
    UNEXPECTED_ERROR_CODE,
    AiJobConflictError,
    JobOutcome,
    assert_leased,
    claim_next,
    enqueue,
    enqueue_exclusive,
    execute_claimed,
    finish,
    heartbeat,
)
from app.services.upload_limits import UploadValidationError

from .guard import AI_TEST_DATABASE_URL_ENV, require_ai_test_target

SKIP_REASON = (
    f"设置 {AI_TEST_DATABASE_URL_ENV}（bash scripts/ai_test_env.sh url 的输出）后才会跑真库用例"
)

#: 一旦 SKIP LOCKED 失效，被测查询会阻塞在行锁上；给语句加超时，
#: 让它**失败**而不是把测试进程挂死。
_STATEMENT_TIMEOUT_MS = 3000

#: 迁移 031 建出的五张表（§5）。模型改了但迁移没跟上时，这条会先红。
_AI_TABLES = (
    "source_documents",
    "source_document_versions",
    "bank_source_versions",
    "source_chunks",
    "ai_jobs",
)

#: 031 里几处"容易被漏掉"的完整性约束：循环外键、复合唯一、状态枚举。
_AI_CONSTRAINTS = (
    "fk_source_documents_current_version_id",
    "uq_source_document_versions_number",
    "ck_source_document_versions_status",
)


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class AiJobQueueLiveTests(unittest.TestCase):
    """真库上的领取互斥、心跳回收与失败隔离。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.target = require_ai_test_target()
        cls.url = os.environ[AI_TEST_DATABASE_URL_ENV]
        # NullPool：每个 Session 独占一条连接，才能造出真正的"两个 worker"。
        cls.engine = create_engine(cls.url, poolclass=NullPool)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        # 队列语义依赖"只有我这两条任务"，先清空队列再开跑。
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM ai_jobs"))

    # ------------------------------------------------------------------ helpers
    def _enqueue(self, *, target_id: int, max_retries: int = 0) -> int:
        with Session(self.engine) as db:
            return enqueue(
                db, job_type="extract", target_id=target_id, max_retries=max_retries
            ).id

    def _status_of(self, job_id: int) -> str:
        with self.engine.begin() as connection:
            return str(
                connection.execute(
                    text("SELECT status FROM ai_jobs WHERE id = :id"), {"id": job_id}
                ).scalar_one()
            )

    # ------------------------------------------------------------------ 领取互斥
    def test_concurrent_claim_hands_the_job_to_exactly_one_worker(self) -> None:
        """AC-AI-08 的核心：两个 worker 同时来领，同一条任务只能落到一个人手里。"""

        job_id = self._enqueue(target_id=101)
        barrier = threading.Barrier(2)
        claimed: dict[str, int | None] = {}
        errors: list[BaseException] = []

        def worker(name: str) -> None:
            try:
                with Session(self.engine) as db:
                    # 让两边的 SELECT 尽量同时发出，真正去撞同一行。
                    barrier.wait(timeout=15)
                    job = claim_next(db, worker_id=name)
                    claimed[name] = None if job is None else job.id
            except BaseException as exc:  # noqa: BLE001 - 测试线程里的异常要带回主线程
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(f"racer-{i}",)) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(errors, [], f"worker 线程抛异常：{errors}")
        winners = [job_id_ for job_id_ in claimed.values() if job_id_ is not None]
        self.assertEqual(len(claimed), 2, f"两个 worker 都应返回结果：{claimed}")
        self.assertEqual(
            winners,
            [job_id],
            f"同一条任务必须且只能被领取一次，实际领取记录：{claimed}",
        )

    def test_claim_skips_a_row_locked_by_another_transaction(self) -> None:
        """直接验证 SKIP LOCKED 本身：行被别的事务锁住时应当**跳过**而不是等锁。"""

        self._enqueue(target_id=102)

        with self.engine.connect() as holder:
            holder.execute(
                text(
                    "SELECT id FROM ai_jobs WHERE status = 'queued' "
                    "ORDER BY created_at, id LIMIT 1 FOR UPDATE"
                )
            )
            # 此刻该行仍被 holder 锁着（未提交）。若 SKIP LOCKED 缺失，
            # 下面这句会阻塞到 statement_timeout 才报错，测试失败而非假通过。
            with Session(self.engine) as other:
                other.execute(text(f"SET statement_timeout = {_STATEMENT_TIMEOUT_MS}"))
                self.assertIsNone(
                    claim_next(other, worker_id="blocked"),
                    "被别的事务锁住的行应当被跳过，而不是被重复领取",
                )
            holder.rollback()

        # holder 放弃锁之后，同一行必须重新可领 —— 证明刚才返回 None 是"跳过"而非"丢失"。
        with Session(self.engine) as db:
            reclaimed = claim_next(db, worker_id="after-release")
        self.assertIsNotNone(reclaimed, "锁释放后任务应当重新可领")

    # ------------------------------------------------------------------ 心跳回收
    def test_stale_heartbeat_is_reclaimed_across_connections(self) -> None:
        """心跳过期的 `running` 任务允许被别的 worker 接管（原 worker 掉线）。"""

        self._enqueue(target_id=103)
        with Session(self.engine) as first:
            claimed = claim_next(first, worker_id="worker-a")
            self.assertIsNotNone(claimed)

        later = now_utc() + timedelta(seconds=HEARTBEAT_STALE_SECONDS + 30)
        with Session(self.engine) as second:
            self.assertIsNone(
                claim_next(second, worker_id="worker-b"),
                "心跳还新鲜时不该被抢走",
            )
            taken = claim_next(second, worker_id="worker-b", now=later)
            self.assertIsNotNone(taken, "心跳过期后应当被重新领取")
            self.assertEqual(taken.locked_by, "worker-b")

    def test_heartbeat_comparison_survives_the_timezone_round_trip(self) -> None:
        """TIMESTAMPTZ 往返之后，心跳仍必须是**带时区**的、可比较的值。"""

        job_id = self._enqueue(target_id=104)
        with Session(self.engine) as db:
            claimed = claim_next(db, worker_id="worker-a")
            self.assertIsNotNone(claimed)
            # 重新从库里读一次，确认经过 PostgreSQL 往返后时区信息没丢。
        with Session(self.engine) as db:
            stored = db.get(AiJob, job_id)
            self.assertIsNotNone(stored.heartbeat_at)
            self.assertIsNotNone(
                stored.heartbeat_at.tzinfo,
                "从 TIMESTAMPTZ 读回的心跳丢了时区，过期判断会静默失效",
            )
            self.assertLess(stored.heartbeat_at, now_utc())

    # ------------------------------------------------------------------ 失败隔离
    def test_one_failed_job_does_not_block_the_next_on_real_transactions(self) -> None:
        """被隔离的异常必须回滚到干净的会话，后续任务照常跑完（AC-AI-08）。"""

        bad_id = self._enqueue(target_id=105)
        good_id = self._enqueue(target_id=106)

        def dirty_then_raise(db: Session, _job: AiJob) -> JobOutcome:
            # 模拟任务体执行了半截、把事务搞成 aborted 状态之后才抛异常：
            # PostgreSQL 会拒绝后续任何语句，只有真正的 ROLLBACK 才救得回来。
            try:
                db.execute(text("SELECT * FROM table_that_does_not_exist"))
            except Exception:  # noqa: BLE001 - 故意制造 aborted transaction
                pass
            raise UploadValidationError("SOURCE_EXTRACT_FAILED", "抽取失败")

        with Session(self.engine) as db:
            bad = claim_next(db, worker_id="worker-a")
            self.assertEqual(bad.id, bad_id)
            failed = execute_claimed(db, bad, dirty_then_raise)
            self.assertEqual(failed.status, "failed")
            self.assertEqual(failed.error_code, "SOURCE_EXTRACT_FAILED")
            self.assertEqual(failed.retry_count, 0, "max_retries=0 应当直接落终态")

        # 上一条失败之后，队列必须还能继续工作。
        with Session(self.engine) as db:
            good = claim_next(db, worker_id="worker-a")
            self.assertIsNotNone(good, "一条任务失败后队列不该卡死")
            self.assertEqual(good.id, good_id)
            done = finish(db, good, JobOutcome(2, 2))
            self.assertEqual(done.status, "succeeded")

        self.assertEqual(self._status_of(bad_id), "failed")
        self.assertEqual(self._status_of(good_id), "succeeded")

    def test_unexpected_error_from_the_handler_is_isolated_too(self) -> None:
        """非业务异常（谁也预料不到的 bug）同样只影响它自己那条任务。"""

        bad_id = self._enqueue(target_id=107)
        good_id = self._enqueue(target_id=108)

        def explode(_db: Session, job: AiJob) -> JobOutcome:
            if job.target_id == 107:
                raise RuntimeError("unexpected edge case")
            return JobOutcome(1, 1)

        with Session(self.engine) as db:
            bad = claim_next(db, worker_id="worker-a")
            self.assertEqual(execute_claimed(db, bad, explode).error_code, UNEXPECTED_ERROR_CODE)

        with Session(self.engine) as db:
            good = claim_next(db, worker_id="worker-a")
            self.assertEqual(good.id, good_id)
            self.assertEqual(execute_claimed(db, good, explode).status, "succeeded")

        self.assertEqual(self._status_of(bad_id), "failed")
        self.assertEqual(self._status_of(good_id), "succeeded")

    # ------------------------------------------------------------------ 领取租约（Q59/RA-AI-01）
    def test_reclaimed_job_rejects_the_previous_claimants_writes(self) -> None:
        """回收重领后，原 worker 的心跳、进度与收尾都必须命中 0 行。

        这条在真库上跑才有意义：两个独立的连接、真实的事务隔离 ——
        "旧 worker 恢复后不得覆盖新领取者"正是靠条件更新跨连接成立。
        """

        job_id = self._enqueue(target_id=109)
        with Session(self.engine) as first:
            claimed = claim_next(first, worker_id="worker-a")
            assert claimed is not None
            stale_token = claimed.claim_token

        later = now_utc() + timedelta(seconds=HEARTBEAT_STALE_SECONDS + 30)
        with Session(self.engine) as second:
            taken = claim_next(second, worker_id="worker-b", now=later)
            assert taken is not None
            self.assertIsNotNone(taken.claim_token)
            self.assertNotEqual(taken.claim_token, stale_token)

        with Session(self.engine) as zombie:
            row = zombie.get(AiJob, job_id)
            self.assertFalse(
                heartbeat(zombie, row, claim_token=stale_token),
                "旧 token 的续租必须失败",
            )
        with Session(self.engine) as zombie:
            row = zombie.get(AiJob, job_id)
            current = finish(zombie, row, JobOutcome(9, 9), claim_token=stale_token)
            self.assertEqual(current.locked_by, "worker-b")
            self.assertEqual(current.status, "running")
            self.assertIsNone(current.finished_at)
            self.assertEqual(int(current.completed_units), 0)

        self.assertEqual(self._status_of(job_id), "running", "旧 worker 不得落终态")

        # 新领取者用自己的 token 一切照常。
        with Session(self.engine) as fresh:
            row = fresh.get(AiJob, job_id)
            self.assertTrue(heartbeat(fresh, row, claim_token=row.claim_token))
            done = finish(fresh, row, JobOutcome(9, 9), claim_token=row.claim_token)
            self.assertEqual(done.status, "succeeded")
        self.assertEqual(self._status_of(job_id), "succeeded")

    # ------------------------------------------------------------------ 在途任务互斥（Q60/RA-AI-02）
    def test_exclusive_enqueue_reuses_the_inflight_job(self) -> None:
        """同目标已有在途任务时返回它（reused=True），不再排第二条。"""

        job_id = self._enqueue(target_id=110)
        with Session(self.engine) as db:
            job, reused = enqueue_exclusive(db, job_type="reindex", target_id=110)
            self.assertTrue(reused)
            self.assertEqual(job.id, job_id)

        # 任务落终态之后，同一目标可以再排新任务（部分唯一索引只约束在途行）。
        with Session(self.engine) as db:
            row = db.get(AiJob, job_id)
            self.assertEqual(finish(db, row, JobOutcome(1, 1)).status, "succeeded")
        with Session(self.engine) as db:
            job, reused = enqueue_exclusive(db, job_type="reindex", target_id=110)
            self.assertFalse(reused)
            self.assertNotEqual(job.id, job_id)

    def test_concurrent_exclusive_enqueue_produces_a_single_active_job(self) -> None:
        """两个连接同时入队同一目标：恰好一条新建、一条复用，撞索引也不 500。"""

        barrier = threading.Barrier(2)
        results: dict[int, tuple[int, bool]] = {}
        errors: list[BaseException] = []

        def racer(index: int) -> None:
            try:
                with Session(self.engine) as db:
                    barrier.wait(timeout=15)
                    job, reused = enqueue_exclusive(
                        db, job_type="extract", target_id=111
                    )
                    results[index] = (int(job.id), reused)
            except BaseException as exc:  # noqa: BLE001 - 测试线程里的异常要带回主线程
                errors.append(exc)

        threads = [threading.Thread(target=racer, args=(i,)) for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(errors, [], f"并发入队抛异常：{errors}")
        self.assertEqual(len(results), 2, f"两个请求都应有结果：{results}")
        ids = {job_id for job_id, _ in results.values()}
        self.assertEqual(
            len(ids),
            1,
            f"同一目标只能有一条在途任务，实际：{results}",
        )
        self.assertEqual(
            sorted(reused for _, reused in results.values()),
            [False, True],
            "必须恰好一条新建、一条复用",
        )

    # ------------------------------------------------------------------ 跨型冲突（Q66/TA-AI-02）
    def test_reindex_on_an_inflight_index_conflicts_on_real_db(self) -> None:
        """index 在途（另一个连接持有）时触发 reindex：真库上必须显式冲突。

        旧冲突组模型允许两者并存 —— 可它们改写的是同一版本的 chunk / 向量 /
        状态，两个 worker 会各拿各的数据快照交错写。审计（第三轮 Q66）点名
        的就是这条；复用是张冠李戴，唯一正确的答案是拒绝。
        """

        with Session(self.engine) as db:
            job, reused = enqueue_exclusive(db, job_type="index", target_id=120)
            self.assertFalse(reused)
            index_job_id = int(job.id)
        with Session(self.engine) as db:
            claimed = claim_next(db, worker_id="index-worker")
            assert claimed is not None and claimed.id == index_job_id

        with Session(self.engine) as db:
            with self.assertRaises(AiJobConflictError) as ctx:
                enqueue_exclusive(db, job_type="reindex", target_id=120)
            self.assertEqual(ctx.exception.conflicting.id, index_job_id)

    def test_handoff_index_enqueue_survives_the_running_family_job(self) -> None:
        """「抽取成功 → 排索引」衔接：排这条 index 的抽取任务自己对同一版本
        仍是 running —— 它是前置不是对手，`ignore_job_ids` 必须放行。"""

        with Session(self.engine) as db:
            job, _ = enqueue_exclusive(db, job_type="extract", target_id=121)
            extract_id = int(job.id)
        with Session(self.engine) as db:
            claimed = claim_next(db, worker_id="extract-worker")
            assert claimed is not None and claimed.id == extract_id

        # 对照：不排除前置自身时，index 入队必须被冲突拒绝（此刻还没有 index 在途，
        # 复用轮不到 —— 冲突检查真的在挡）。
        with Session(self.engine) as db:
            with self.assertRaises(AiJobConflictError):
                enqueue_exclusive(db, job_type="index", target_id=121)

        # 排除前置自身后：同一入队真的排出 index（守卫放行了衔接）。
        with Session(self.engine) as db:
            job, reused = enqueue_exclusive(
                db,
                job_type="index",
                target_id=121,
                ignore_job_ids=(extract_id,),
            )
            self.assertFalse(reused, "排除前置自身后应当真的排出 index")
            self.assertEqual(job.job_type, "index")

    # ------------------------------------------------------------------ 租约持锁（Q70/FA-AI-01）
    def test_a_lease_locked_job_cannot_be_reclaimed_until_commit(self) -> None:
        """持锁核验的核心机制：`assert_leased(lock=True)` 把任务行锁持有到
        提交，`claim_next` 的 `SKIP LOCKED` 在此期间必须跳过这条行 ——
        「核验通过后、提交之前被接管」的时序从根上不存在。

        时序：A 领取 → 心跳被拨过期（任务成为可回收候选）→ A 持锁核验
        （行锁到手，事务未提交）→ 屏障放行后 B 尝试领取 → 必须 None；
        A **等到 B 的领取已经发出**（第二道屏障）才提交 —— 否则 A 的提交
        （本地库微秒级）会跑赢 B 建连接 + 发查询（毫秒级），锁"看起来"没拦住人。
        A 提交释放锁之后，B 才领得走。
        """

        job_id = self._enqueue(target_id=130)
        with Session(self.engine) as db:
            claimed = claim_next(db, worker_id="worker-a")
            assert claimed is not None and claimed.id == job_id
            token = claimed.claim_token
        # 让任务成为"可回收候选"（心跳过期），但不动行锁相关的东西。
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE ai_jobs SET heartbeat_at = now() - interval '400 seconds' "
                    "WHERE id = :id"
                ),
                {"id": job_id},
            )

        locked = threading.Barrier(2)  # A 持锁 / B 就位 —— 之后才允许 B 领取
        claimed_attempted = threading.Barrier(2)  # B 的领取已发出 —— 之后 A 才准提交
        b_first: list[int | None] = []
        errors: list[BaseException] = []

        def worker_a() -> None:
            try:
                with Session(self.engine) as db:
                    # 持锁核验：FOR UPDATE 到手，事务保持打开。
                    assert_leased(db, job_id, claim_token=token, lock=True)
                    locked.wait(timeout=15)
                    # 等 B 的 claim_next 真正执行过：证明"锁在提交前一直有效"，
                    # 而不是"提交快到 B 还没来得及查"。
                    claimed_attempted.wait(timeout=15)
                    # 模拟业务写入（不动心跳，别影响"仍是候选"这个前提）。
                    db.execute(
                        text("UPDATE ai_jobs SET completed_units = 1 WHERE id = :id"),
                        {"id": job_id},
                    )
                    db.commit()  # 锁随提交释放
            except BaseException as exc:  # noqa: BLE001 - 测试线程里的异常要带回主线程
                errors.append(exc)

        def worker_b() -> None:
            try:
                with Session(self.engine) as db:
                    locked.wait(timeout=15)
                    job = claim_next(db, worker_id="worker-b")
                    b_first.append(None if job is None else int(job.id))
                    # SKIP LOCKED 不会阻塞（这正是被测语义），到这里不会死锁。
                    claimed_attempted.wait(timeout=15)
            except BaseException as exc:  # noqa: BLE001 - 测试线程里的异常要带回主线程
                errors.append(exc)

        threads = [threading.Thread(target=worker_a), threading.Thread(target=worker_b)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(errors, [], f"线程抛异常：{errors}")
        self.assertEqual(
            b_first,
            [None],
            "A 持锁期间 B 的领取必须被 SKIP LOCKED 跳过 —— 否则核验后仍可能被接管",
        )
        # 锁释放之后 B 才领得走（任务仍是过期心跳的可回收候选）。
        with Session(self.engine) as db:
            job = claim_next(db, worker_id="worker-b")
            self.assertIsNotNone(job)
            assert job is not None
            self.assertEqual(job.id, job_id)

    def test_reindex_during_the_handoff_window_conflicts_on_real_db(self) -> None:
        """Q71/FA-AI-02：交接双在途窗口（extract running + index 在途）里，
        reindex 必须撞硬冲突 —— 复用优先级不得吞掉 409 契约。"""

        with Session(self.engine) as db:
            job, _ = enqueue_exclusive(db, job_type="extract", target_id=122)
            extract_id = int(job.id)
        with Session(self.engine) as db:
            claimed = claim_next(db, worker_id="extract-worker")
            assert claimed is not None and claimed.id == extract_id
        with Session(self.engine) as db:
            job, reused = enqueue_exclusive(
                db, job_type="index", target_id=122, ignore_job_ids=(extract_id,)
            )
            self.assertFalse(reused)
            index_id = int(job.id)

        with Session(self.engine) as db:
            with self.assertRaises(AiJobConflictError) as ctx:
                enqueue_exclusive(db, job_type="reindex", target_id=122)
            self.assertEqual(ctx.exception.conflicting.job_type, "index")
            self.assertEqual(ctx.exception.conflicting.id, index_id)


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class AiSourceLibrarySchemaLiveTests(unittest.TestCase):
    """迁移 031 的产物在真库上确实存在（模型与迁移漂移时的第一道红灯）。"""

    @classmethod
    def setUpClass(cls) -> None:
        require_ai_test_target()
        cls.engine = create_engine(os.environ[AI_TEST_DATABASE_URL_ENV], poolclass=NullPool)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def _scalar(self, sql: str, **params: object) -> object:
        with self.engine.begin() as connection:
            return connection.execute(text(sql), params).scalar_one()

    def test_migration_031_tables_exist(self) -> None:
        for table in _AI_TABLES:
            with self.subTest(table=table):
                self.assertEqual(
                    int(
                        self._scalar(
                            "select count(*) from information_schema.tables "
                            "where table_schema = 'public' and table_name = :name",
                            name=table,
                        )
                    ),
                    1,
                    f"迁移 031 应建出表 {table}",
                )

    def test_migration_031_constraints_exist(self) -> None:
        for constraint in _AI_CONSTRAINTS:
            with self.subTest(constraint=constraint):
                self.assertEqual(
                    int(
                        self._scalar(
                            "select count(*) from pg_constraint where conname = :name",
                            name=constraint,
                        )
                    ),
                    1,
                    f"迁移 031 应建出约束 {constraint}",
                )

    def test_database_is_at_the_migration_head(self) -> None:
        """测试库必须停在 head，否则上面的表断言可能在验一个过期结构。"""

        from alembic.config import Config
        from alembic.script import ScriptDirectory

        backend_root = Path(__file__).parents[2]
        config = Config(str(backend_root / "alembic.ini"))
        config.set_main_option("script_location", str(backend_root / "alembic"))
        head = ScriptDirectory.from_config(config).get_current_head()
        self.assertEqual(str(self._scalar("select version_num from alembic_version")), head)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
