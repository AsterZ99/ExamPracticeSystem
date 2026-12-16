"""P1：AI 任务队列语义（`AiMcpIntegration.md` §5.6；AC-AI-08）。

这里验证的是**状态机与失败隔离**，不依赖 PostgreSQL；
真正的并发领取（`FOR UPDATE SKIP LOCKED`）在 `test_ai_jobs_live.py` 里对真库跑。
"""

from __future__ import annotations

import unittest
from datetime import timedelta

from app.core.time import now_utc
from app.models.ai_job import AiJob
from app.services.ai_jobs import (
    HEARTBEAT_STALE_SECONDS,
    UNEXPECTED_ERROR_CODE,
    AiJobConflictError,
    JobOutcome,
    LeaseLostError,
    assert_leased,
    cancel,
    claim_next,
    enqueue,
    enqueue_exclusive,
    execute_claimed,
    finish,
    heartbeat,
    record_progress,
    run_worker,
)
from app.services.upload_limits import UploadValidationError
from tests.ai.fixtures import sqlite_session


class JobOutcomeTests(unittest.TestCase):
    def test_success_when_every_unit_completed(self) -> None:
        self.assertEqual(JobOutcome(3, 3).status, "succeeded")

    def test_partial_failure_when_some_units_failed(self) -> None:
        self.assertEqual(JobOutcome(3, 2, failed_units=1).status, "partial_failed")

    def test_failed_when_nothing_completed(self) -> None:
        self.assertEqual(JobOutcome(3, 0, failed_units=3).status, "failed")

    def test_failed_when_error_code_present(self) -> None:
        self.assertEqual(JobOutcome(0, 0, error_code="X").status, "failed")


class JobQueueTests(unittest.TestCase):
    def setUp(self) -> None:
        self._context = sqlite_session()
        self.db = self._context.__enter__()

    def tearDown(self) -> None:
        self._context.__exit__(None, None, None)

    def _enqueue(self, **kwargs) -> AiJob:
        params = {"job_type": "extract", "target_id": 7, "max_retries": 0}
        params.update(kwargs)
        return enqueue(self.db, **params)

    def test_enqueue_starts_queued(self) -> None:
        job = self._enqueue()
        self.assertEqual(job.status, "queued")
        self.assertEqual(job.total_units, 0)
        self.assertEqual(job.retry_count, 0)
        self.assertIsNone(job.locked_by)

    def test_claim_returns_none_on_empty_queue(self) -> None:
        self.assertIsNone(claim_next(self.db, worker_id="w1"))

    def test_claim_marks_running_and_stamps_lease(self) -> None:
        job = self._enqueue()
        claimed = claim_next(self.db, worker_id="w1")
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed.id, job.id)
        self.assertEqual(claimed.status, "running")
        self.assertEqual(claimed.locked_by, "w1")
        self.assertIsNotNone(claimed.locked_at)
        self.assertIsNotNone(claimed.heartbeat_at)
        self.assertIsNotNone(claimed.started_at)

    def test_claim_skips_a_freshly_running_job(self) -> None:
        self._enqueue()
        first = claim_next(self.db, worker_id="w1")
        self.assertIsNotNone(first)
        self.assertIsNone(claim_next(self.db, worker_id="w2"), "不应重复领取同一条任务")

    def test_claim_reclaims_a_job_whose_heartbeat_expired(self) -> None:
        self._enqueue()
        claim_next(self.db, worker_id="w1")
        # 把"现在"推到心跳过期之后，模拟原 worker 掉线。
        later = now_utc() + timedelta(seconds=HEARTBEAT_STALE_SECONDS + 30)
        reclaimed = claim_next(self.db, worker_id="w2", now=later)
        self.assertIsNotNone(reclaimed)
        self.assertEqual(reclaimed.locked_by, "w2")

    def test_finish_success_is_terminal(self) -> None:
        job = self._enqueue(max_retries=3)
        claim_next(self.db, worker_id="w1")
        done = finish(self.db, job, JobOutcome(4, 4))
        self.assertEqual(done.status, "succeeded")
        self.assertEqual(done.completed_units, 4)
        self.assertIsNotNone(done.finished_at)
        self.assertEqual(done.retry_count, 0)

    def test_finish_failure_requeues_while_budget_remains(self) -> None:
        job = self._enqueue(max_retries=2)
        claim_next(self.db, worker_id="w1")
        requeued = finish(self.db, job, JobOutcome(0, 0, error_code="BOOM"))
        self.assertEqual(requeued.status, "queued")
        self.assertEqual(requeued.retry_count, 1)
        self.assertIsNone(requeued.locked_by)
        self.assertIsNone(requeued.finished_at)
        self.assertEqual(requeued.error_code, "BOOM")

    def test_finish_failure_is_terminal_once_budget_is_spent(self) -> None:
        job = self._enqueue(max_retries=1)
        claim_next(self.db, worker_id="w1")
        finish(self.db, job, JobOutcome(0, 0, error_code="BOOM"))
        self.assertEqual(job.status, "queued")
        claim_next(self.db, worker_id="w2")
        final = finish(self.db, job, JobOutcome(0, 0, error_code="BOOM"))
        self.assertEqual(final.status, "failed")
        self.assertEqual(final.retry_count, 1)
        self.assertIsNotNone(final.finished_at)

    def test_partial_failure_is_terminal(self) -> None:
        job = self._enqueue(max_retries=5)
        claim_next(self.db, worker_id="w1")
        done = finish(self.db, job, JobOutcome(3, 2, failed_units=1))
        self.assertEqual(done.status, "partial_failed")
        self.assertEqual(done.retry_count, 0, "部分失败不自动重试，避免重复计算已完成单元")

    def test_cancel_only_affects_queued_jobs(self) -> None:
        job = self._enqueue()
        cancelled = cancel(self.db, job)
        self.assertEqual(cancelled.status, "cancelled")
        self.assertIsNotNone(cancelled.finished_at)

        running = self._enqueue()
        claim_next(self.db, worker_id="w1")
        self.assertEqual(cancel(self.db, running).status, "running")


class ClaimLeaseTests(unittest.TestCase):
    """Q59/RA-AI-01：领取租约（`claim_token`）的归属语义。

    SQLite 车道钉的是**条件更新本身的形状**；「两个真连接并发回收」
    在 `test_ai_jobs_live.py` 里对真库跑。
    """

    def setUp(self) -> None:
        self._context = sqlite_session()
        self.db = self._context.__enter__()

    def tearDown(self) -> None:
        self._context.__exit__(None, None, None)

    def _claimed(self, *, worker_id: str = "w1", target_id: int = 7, **kwargs) -> AiJob:
        params = {"max_retries": 0}
        params.update(kwargs)
        enqueue(self.db, job_type="extract", target_id=target_id, **params)
        claimed = claim_next(self.db, worker_id=worker_id)
        assert claimed is not None
        return claimed

    def test_every_claim_gets_a_fresh_lease_token(self) -> None:
        first = self._claimed()
        # ⚠️ 同一会话里 ORM 是同一身份实例：回收重领后 `first` 的属性会被
        # 新领取覆盖，token 必须**先快照成局部变量**再比较。
        stale_token = first.claim_token
        self.assertIsNotNone(stale_token)
        # 心跳过期被回收后，新的领取必须拿到**不同的** token ——
        # 可复用的 token 等于没有租约。
        later = now_utc() + timedelta(seconds=HEARTBEAT_STALE_SECONDS + 30)
        reclaimed = claim_next(self.db, worker_id="w2", now=later)
        assert reclaimed is not None
        self.assertNotEqual(reclaimed.claim_token, stale_token)

    def test_a_stale_lease_cannot_renew_the_heartbeat(self) -> None:
        first = self._claimed()
        stale_token = first.claim_token
        later = now_utc() + timedelta(seconds=HEARTBEAT_STALE_SECONDS + 30)
        claim_next(self.db, worker_id="w2", now=later)
        baseline = first.heartbeat_at

        self.assertFalse(
            heartbeat(self.db, first, claim_token=stale_token),
            "旧 token 的续租必须被拒绝并返回 False",
        )
        self.db.expire_all()
        current = self.db.get(AiJob, first.id)
        self.assertEqual(current.locked_by, "w2")
        self.assertEqual(current.heartbeat_at, baseline, "心跳不得被旧 token 改写")

    def test_a_stale_lease_cannot_write_progress_or_finish(self) -> None:
        first = self._claimed()
        stale_token = first.claim_token
        later = now_utc() + timedelta(seconds=HEARTBEAT_STALE_SECONDS + 30)
        claim_next(self.db, worker_id="w2", now=later)

        self.assertFalse(
            record_progress(
                self.db, first, total_units=9, completed_units=9,
                claim_token=stale_token,
            ),
            "旧 token 的进度写入必须被拒绝",
        )
        current = finish(self.db, first, JobOutcome(9, 9), claim_token=stale_token)
        self.assertEqual(current.locked_by, "w2", "收尾后领取者必须还是接管者")
        self.assertEqual(current.status, "running", "旧 token 落不了终态")
        self.assertIsNone(current.finished_at)
        self.assertEqual(int(current.completed_units), 0)

    def test_the_current_lease_still_writes_normally(self) -> None:
        first = self._claimed()
        self.assertTrue(
            heartbeat(self.db, first, claim_token=first.claim_token),
            "在位领取者的心跳必须照常成功",
        )
        self.assertTrue(
            record_progress(self.db, first, total_units=3, completed_units=1)
        )
        self.db.expire_all()
        current = self.db.get(AiJob, first.id)
        self.assertEqual((current.total_units, current.completed_units), (3, 1))
        done = finish(self.db, first, JobOutcome(3, 3))
        self.assertEqual(done.status, "succeeded")

    def test_requeue_clears_the_lease(self) -> None:
        first = self._claimed(max_retries=3)
        requeued = finish(self.db, first, JobOutcome(0, 0, error_code="BOOM"))
        self.assertEqual(requeued.status, "queued")
        self.assertIsNone(
            requeued.claim_token, "重队必须清空租约，否则旧 token 还能匹配"
        )


class LeaseGuardTests(unittest.TestCase):
    """Q65/TA-AI-01：业务写入的租约核验（`assert_leased`）。

    任务行的条件更新（心跳/进度/finish）只锁得住 ai_jobs 自己；
    chunk / 向量 / 版本状态要靠任务体在每个业务事务边界前主动核验。
    """

    def setUp(self) -> None:
        self._context = sqlite_session()
        self.db = self._context.__enter__()

    def tearDown(self) -> None:
        self._context.__exit__(None, None, None)

    def test_the_current_lease_passes_verification(self) -> None:
        enqueue(self.db, job_type="extract", target_id=7)
        claimed = claim_next(self.db, worker_id="w1")
        assert claimed is not None
        # 不抛即通过：在位领取者的业务写入应当畅通。
        assert_leased(self.db, claimed.id, claim_token=claimed.claim_token)

    def test_the_locked_variant_passes_for_the_current_lease(self) -> None:
        """Q70/FA-AI-01：持锁变体在 SQLite 上退化为普通检查，语义仍成立。"""

        enqueue(self.db, job_type="extract", target_id=7)
        claimed = claim_next(self.db, worker_id="w1")
        assert claimed is not None
        assert_leased(self.db, claimed.id, claim_token=claimed.claim_token, lock=True)

    def test_a_revoked_lease_fails_verification(self) -> None:
        enqueue(self.db, job_type="extract", target_id=7)
        claimed = claim_next(self.db, worker_id="w1")
        assert claimed is not None
        stale_token = claimed.claim_token
        later = now_utc() + timedelta(seconds=HEARTBEAT_STALE_SECONDS + 30)
        claim_next(self.db, worker_id="w2", now=later)

        with self.assertRaises(LeaseLostError):
            assert_leased(self.db, claimed.id, claim_token=stale_token)

    def test_a_revoked_lease_fails_the_locked_variant_too(self) -> None:
        enqueue(self.db, job_type="extract", target_id=7)
        claimed = claim_next(self.db, worker_id="w1")
        assert claimed is not None
        stale_token = claimed.claim_token
        later = now_utc() + timedelta(seconds=HEARTBEAT_STALE_SECONDS + 30)
        claim_next(self.db, worker_id="w2", now=later)

        with self.assertRaises(LeaseLostError):
            assert_leased(self.db, claimed.id, claim_token=stale_token, lock=True)

    def test_a_non_running_job_fails_verification(self) -> None:
        first = self._claimed_snapshot()
        token = first["token"]
        finish(self.db, self.db.get(AiJob, first["id"]), JobOutcome(1, 1))
        # 任务已落终态：即使 token 还"对得上"（终态行不清 token），核验也必须拒绝 ——
        # 业务写入只属于一次活着的领取。
        with self.assertRaises(LeaseLostError):
            assert_leased(self.db, first["id"], claim_token=token)

    def _claimed_snapshot(self) -> dict[str, object]:
        params = {"max_retries": 3}
        enqueue(self.db, job_type="extract", target_id=7, **params)
        claimed = claim_next(self.db, worker_id="w1")
        assert claimed is not None
        return {"id": claimed.id, "token": claimed.claim_token}


class EnqueueConflictTests(unittest.TestCase):
    """Q66/TA-AI-02：入队层的**复用 / 冲突**两类关系。

    冲突组模型（Q60）的缺口：`index` 与 `reindex` 分属两组、却被允许并发，
    而它们改写的是同一个版本的 chunk / 向量 / 状态。现在跨型冲突在入队时
    显式拒绝，同型/同族仍复用；「抽取 → 排索引」的合法交接由
    `ignore_job_ids` 放行。
    """

    def setUp(self) -> None:
        self._context = sqlite_session()
        self.db = self._context.__enter__()

    def tearDown(self) -> None:
        self._context.__exit__(None, None, None)

    def _inflight(self, job_type: str) -> AiJob:
        enqueue(self.db, job_type=job_type, target_id=7)
        claimed = claim_next(self.db, worker_id="w1")
        assert claimed is not None and claimed.job_type == job_type
        return claimed

    def test_reindex_on_a_version_with_inflight_index_is_a_conflict(self) -> None:
        self._inflight("index")
        with self.assertRaises(AiJobConflictError):
            enqueue_exclusive(self.db, job_type="reindex", target_id=7)

    def test_index_on_a_version_with_inflight_reindex_is_a_conflict(self) -> None:
        self._inflight("reindex")
        with self.assertRaises(AiJobConflictError):
            enqueue_exclusive(self.db, job_type="index", target_id=7)

    def test_extract_on_a_version_with_inflight_index_is_a_conflict(self) -> None:
        self._inflight("index")
        with self.assertRaises(AiJobConflictError):
            enqueue_exclusive(self.db, job_type="extract", target_id=7)

    def test_family_mates_still_reuse_instead_of_conflicting(self) -> None:
        inflight = self._inflight("extract")
        job, reused = enqueue_exclusive(self.db, job_type="reindex", target_id=7)
        self.assertTrue(reused)
        self.assertEqual(job.id, inflight.id, "reindex 应复用在途的 extract")

    def test_index_reuses_its_own_inflight_instance(self) -> None:
        inflight = self._inflight("index")
        job, reused = enqueue_exclusive(self.db, job_type="index", target_id=7)
        self.assertTrue(reused)
        self.assertEqual(job.id, inflight.id)

    def test_ignore_job_ids_exempts_the_handoff_scheduler(self) -> None:
        """「抽取成功 → 排索引」衔接：在途的抽取任务是 index 的**前置**，
        必须从冲突检查里排除，否则衔接被自己人挡死（Q60 首版的坑）。"""

        inflight = self._inflight("extract")
        job, reused = enqueue_exclusive(
            self.db,
            job_type="index",
            target_id=7,
            ignore_job_ids=(inflight.id,),
        )
        self.assertFalse(reused, "排除前置自身后应当真的排出 index")
        self.assertEqual(job.job_type, "index")

    def test_reindex_during_the_handoff_window_conflicts(self) -> None:
        """Q71/FA-AI-02：交接双在途窗口（extract running + index 在途）里，
        reindex 必须撞**硬冲突**，而不是被旧 extract 优先复用吞掉。

        旧顺序（先复用后冲突）会返回成功和一条业务写入早已完成的旧任务，
        既没有重新抽取，也没有按 Q66 契约返回 409。
        """

        inflight = self._inflight("extract")
        enqueue(self.db, job_type="index", target_id=7)
        with self.assertRaises(AiJobConflictError) as ctx:
            enqueue_exclusive(self.db, job_type="reindex", target_id=7)
        self.assertEqual(
            ctx.exception.conflicting.job_type,
            "index",
            "冲突必须指向在途的 index，而不是复用旧 extract",
        )
        self.assertNotEqual(ctx.exception.conflicting.id, inflight.id)

    def test_extract_during_the_handoff_window_conflicts_too(self) -> None:
        """同窗口的 process（extract）请求同样 409 —— index 在途是硬约束。"""

        self._inflight("extract")
        enqueue(self.db, job_type="index", target_id=7)
        with self.assertRaises(AiJobConflictError):
            enqueue_exclusive(self.db, job_type="extract", target_id=7)


class FailureIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._context = sqlite_session()
        self.db = self._context.__enter__()

    def tearDown(self) -> None:
        self._context.__exit__(None, None, None)

    def test_business_error_is_recorded_with_its_code(self) -> None:
        job = enqueue(self.db, job_type="extract", target_id=1, max_retries=0)

        def handler(_db, _job):
            raise UploadValidationError("SOURCE_TEXT_NOT_FOUND", "没有文本")

        claim_next(self.db, worker_id="w1")
        finished = execute_claimed(self.db, job, handler)
        self.assertEqual(finished.status, "failed")
        self.assertEqual(finished.error_code, "SOURCE_TEXT_NOT_FOUND")

    def test_unexpected_error_is_marked_as_such(self) -> None:
        job = enqueue(self.db, job_type="extract", target_id=1, max_retries=0)

        def handler(_db, _job):
            raise RuntimeError("edge case nobody predicted")

        claim_next(self.db, worker_id="w1")
        finished = execute_claimed(self.db, job, handler)
        self.assertEqual(finished.status, "failed")
        self.assertEqual(finished.error_code, UNEXPECTED_ERROR_CODE)
        self.assertIn("edge case nobody predicted", finished.error_message)

    def test_one_failure_does_not_stop_the_round(self) -> None:
        bad = enqueue(self.db, job_type="extract", target_id=1, max_retries=0)
        good = enqueue(self.db, job_type="extract", target_id=2, max_retries=0)

        def handler(_db, job):
            if job.target_id == 1:
                raise UploadValidationError("SOURCE_EXTRACT_FAILED", "坏了")
            return JobOutcome(2, 2)

        handled = run_worker(self.db, handler, worker_id="w1")
        self.assertEqual(handled, 2)
        self.assertEqual(bad.status, "failed")
        self.assertEqual(good.status, "succeeded")

    def test_worker_stops_at_max_jobs(self) -> None:
        for target in range(1, 4):
            enqueue(self.db, job_type="extract", target_id=target, max_retries=0)

        def handler(_db, _job):
            return JobOutcome(1, 1)

        self.assertEqual(run_worker(self.db, handler, worker_id="w1", max_jobs=2), 2)
        self.assertEqual(self.db.query(AiJob).filter(AiJob.status == "queued").count(), 1)

    def test_worker_returns_zero_on_empty_queue(self) -> None:
        def handler(_db, _job):  # pragma: no cover - 不应被调用
            raise AssertionError("空队列不该调用 handler")

        self.assertEqual(run_worker(self.db, handler, worker_id="w1"), 0)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
