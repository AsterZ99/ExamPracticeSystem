"""Q52/Q53：AI 任务消费者与「抽取 → 索引」衔接（AUD-AI-02、AUD-AI-03）。

这一组用例回答的问题是"资料上传之后到底会不会自己变成可检索的向量"——
在 Q52 之前，答案是**不会**：任务进了 `ai_jobs` 却没有人领。

刻意不 mock 派发表：`build_handlers()` 是生产入口本身，测试用注入式 embedder
替掉**怎么得到向量**，其余（状态机、派发、缺省闸门）走真实代码路径。
"""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, func
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401  # 把全部表注册进 Base.metadata
from app import ai_worker
from app.api.v1 import source_documents as api
from app.core.config import settings
from app.core.database import Base
from app.core.time import now_utc
from app.models.ai_job import AI_JOB_TYPES, AiJob, coerce_warnings
from app.models.embedding import EMBEDDING_DIMENSION, ChunkEmbedding
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.schemas.source_document import AiJobOut
from app.services import ai_indexing, ai_jobs
from app.services.ai_jobs import JobOutcome, LeaseLostError
from app.services.source_documents import process_extract
from app.services.upload_limits import UploadValidationError
from tests.ai import sqlite_compat  # noqa: F401  # isort: skip - 必须在建 engine 之前导入
from tests.ai.fixtures import FakeAdmin, build_pdf, make_upload, sqlite_session
from tests.ai.storage import temporary_storage_root

PDF_TWO_PAGES = build_pdf([["Alpha page one. " * 4], ["Alpha page two. " * 4]])
PDF_NO_TEXT = build_pdf([[]])
ADMIN = FakeAdmin(7)


def stub_embedder(dimension: int = EMBEDDING_DIMENSION):
    """测试替身：按文本长度给一个确定性向量。走的是生产同一个注入点。"""

    calls: list[str] = []

    def embed(text: str):
        calls.append(text)
        return [0.125] * dimension, 1.0

    return embed, calls


@contextmanager
def file_session_factory():
    """基于**临时文件**的会话工厂（而不是 `:memory:`）。

    心跳跑在另一个线程、另一个连接里 —— `sqlite:///:memory:` 每个连接一个库，
    那样心跳线程根本看不到要被刷新的那行。文件库才有"两个会话看同一份数据"的语义。
    """

    with tempfile.TemporaryDirectory(prefix="epcs-ai-worker-") as tmp:
        engine = create_engine(
            f"sqlite:///{tmp}/worker.db", connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        try:
            yield factory
        finally:
            engine.dispose()


class DispatcherTests(unittest.TestCase):
    def test_every_job_type_has_a_handler(self) -> None:
        """派发表与 `AI_JOB_TYPES` 必须一一对应：少一个就等于那类任务永远排不出去。"""

        handlers = ai_worker.build_handlers()
        self.assertEqual(tuple(sorted(handlers)), tuple(sorted(AI_JOB_TYPES)), handlers)

    def test_unknown_job_type_is_a_coded_failure(self) -> None:
        """未知 job_type 不能静默跳过（静默 = 任务永远 queued，比失败更难查）。"""

        handler = ai_worker.JobDispatcher(ai_worker.build_handlers())
        # 刻意不入库：job_type 有 CHECK 约束，正是为了说明"库里不会出现这种行"。
        rogue = AiJob(job_type="not-a-real-type", target_id=1)
        with sqlite_session() as db:
            with self.assertRaises(UploadValidationError) as ctx:
                handler(db, rogue)
        self.assertEqual(ctx.exception.code, ai_worker.JOB_TYPE_UNKNOWN)
        self.assertIn("not-a-real-type", str(ctx.exception))

    def test_dispatcher_reports_registered_types(self) -> None:
        handler = ai_worker.JobDispatcher(ai_worker.build_handlers())
        self.assertEqual(handler.job_types, tuple(sorted(AI_JOB_TYPES)))


class _ChainTestCase(unittest.TestCase):
    """上传 → 领取 → 执行 的真实链路（SQLite 车道，注入式 embedder）。"""

    def setUp(self) -> None:
        self._ctx = sqlite_session()
        self.db: Session = self._ctx.__enter__()
        self._root_ctx = temporary_storage_root()
        self.root = self._root_ctx.__enter__()
        self._patchers = [
            patch.object(settings, "SOURCE_STORAGE_ROOT", str(self.root)),
            patch.object(settings, "AI_SOURCE_ENABLED", True),
            # 默认打开：Q52 的衔接点要求"抽取完成后排索引"，关着就测不到。
            patch.object(settings, "AI_EMBEDDING_ENABLED", True),
        ]
        for patcher in self._patchers:
            patcher.start()
        self.addCleanup(self._teardown)

    def _teardown(self) -> None:
        for patcher in reversed(self._patchers):
            patcher.stop()
        self._root_ctx.__exit__(None, None, None)
        self._ctx.__exit__(None, None, None)

    # ------------------------------------------------------------------ helpers
    def upload(self, filename: str = "讲义.pdf", data: bytes = PDF_TWO_PAGES):
        return api.upload_source_document(
            file=make_upload(filename, data, "application/pdf"),
            title=None,
            description=None,
            db=self.db,
            admin=ADMIN,
        )

    def activate_profile(self):
        """建一个 active profile。必须在抽取**之前**建（Q57：激活要核验覆盖度）。"""

        profile = ai_indexing.create_profile(
            db=self.db, model_name="stub", model_fingerprint="stub-v1"
        )
        return ai_indexing.activate_profile(self.db, profile.id)

    def drain(self, *, embedder=None, max_jobs: int | None = None) -> int:
        dispatcher = ai_worker.JobDispatcher(ai_worker.build_handlers(embedder=embedder))
        return ai_jobs.run_worker(
            self.db, dispatcher, worker_id="test-worker", max_jobs=max_jobs
        )

    def jobs(self, job_type: str) -> list[AiJob]:
        return (
            self.db.query(AiJob)
            .filter(AiJob.job_type == job_type)
            .order_by(AiJob.id)
            .all()
        )

    def version_status(self, version_id: int) -> str:
        return str(self.db.get(SourceDocumentVersion, version_id).status)


class ExtractThenIndexTests(_ChainTestCase):
    def test_full_chain_reaches_ready_with_vectors(self) -> None:
        """AC-AI-09/10 的运行口径：上传 → 抽取 → 排索引 → 索引 → 版本 ready 且有向量。"""

        self.activate_profile()
        uploaded = self.upload()
        embedder, calls = stub_embedder()

        # 第一轮：只该跑抽取（max_jobs=1，否则同一次 drain 会把刚排出的索引一起领走）。
        self.assertEqual(self.drain(max_jobs=1), 1)
        version = self.db.get(SourceDocumentVersion, uploaded.version.id)
        self.assertEqual(version.status, "ready")
        chunk_count = int(
            self.db.query(func.count(SourceChunk.id))
            .filter(SourceChunk.source_version_id == version.id)
            .scalar()
            or 0
        )
        self.assertGreater(chunk_count, 0, "抽取应当产出分块")
        index_jobs = self.jobs("index")
        self.assertEqual(len(index_jobs), 1, "抽取成功后必须排且只排一条索引任务")
        self.assertEqual(index_jobs[0].status, "queued")
        extract_job = self.jobs("extract")[0]
        self.assertEqual(extract_job.status, "succeeded")
        self.assertIn("已排入索引任务", coerce_warnings(extract_job.warnings))

        # 第二轮：索引任务被领走，向量补齐。
        self.assertEqual(self.drain(embedder=embedder), 1)
        self.assertEqual(self.version_status(version.id), "ready")
        stored = int(
            self.db.query(func.count(ChunkEmbedding.id))
            .join(SourceChunk, SourceChunk.id == ChunkEmbedding.chunk_id)
            .filter(SourceChunk.source_version_id == version.id)
            .scalar()
            or 0
        )
        self.assertEqual(stored, chunk_count, "每个 chunk 都应当有向量")
        self.assertTrue(calls, "索引必须真的调用过 embedder")

    def test_no_index_job_when_embedding_switch_is_off(self) -> None:
        """关着 `AI_EMBEDDING_ENABLED` 时**不**排索引：排了必然带码失败，把健康版本打成 failed。"""

        with patch.object(settings, "AI_EMBEDDING_ENABLED", False):
            self.upload()
            self.assertEqual(self.drain(), 1)
        self.assertEqual(self.jobs("index"), [])
        warnings = coerce_warnings(self.jobs("extract")[0].warnings)
        self.assertTrue(
            any(ai_worker.INDEX_SKIPPED_EMBEDDING_DISABLED in item for item in warnings),
            warnings,
        )
        self.assertEqual(self.jobs("extract")[0].status, "succeeded")

    def test_no_index_job_without_an_active_profile(self) -> None:
        """没有 active profile 时同样不排：`process_index` 会以 EMBEDDING_PROFILE_MISSING 失败。"""

        self.upload()
        self.assertEqual(self.drain(), 1)
        self.assertEqual(self.jobs("index"), [])
        warnings = coerce_warnings(self.jobs("extract")[0].warnings)
        self.assertTrue(
            any(ai_worker.INDEX_SKIPPED_PROFILE_MISSING in item for item in warnings),
            warnings,
        )

    def test_in_flight_index_job_is_not_duplicated(self) -> None:
        self.activate_profile()
        uploaded = self.upload()
        ai_jobs.enqueue(
            self.db, job_type="index", target_id=uploaded.version.id, created_by=ADMIN.id
        )
        # drain 会把 extract 与上面这条 index 都跑掉；不注入 embedder 时 index 会失败，
        # 所以这里只跑一条，只关心"没有多排"。
        self.assertEqual(self.drain(max_jobs=1), 1)
        self.assertEqual(len(self.jobs("index")), 1)
        warnings = coerce_warnings(self.jobs("extract")[0].warnings)
        self.assertTrue(
            any(ai_worker.INDEX_ALREADY_QUEUED in item for item in warnings), warnings
        )

    def test_failed_extract_does_not_queue_index(self) -> None:
        """无文本资料在 worker 里落成结构化失败（Q53：判定不在 HTTP 请求里做了）。"""

        self.activate_profile()
        uploaded = self.upload("扫描件.pdf", PDF_NO_TEXT)
        # max_jobs=1：失败任务会被 `finish()` 重新排队（重试额度未用尽），
        # 不限轮数的话同一条会被重复跑到额度用尽。
        self.assertEqual(self.drain(max_jobs=1), 1)

        version = self.db.get(SourceDocumentVersion, uploaded.version.id)
        self.assertEqual(version.status, "failed")
        self.assertEqual(version.error_code, "SOURCE_TEXT_NOT_FOUND")
        extract_job = self.jobs("extract")[0]
        self.assertEqual(extract_job.error_code, "SOURCE_TEXT_NOT_FOUND")
        # 重试额度还没用尽，所以它是"重新排队"而不是终态 failed（§5.6 的重试语义）。
        self.assertEqual(extract_job.status, "queued")
        self.assertEqual(extract_job.retry_count, 1)
        self.assertEqual(self.jobs("index"), [], "抽取都失败了，不该再排索引")

    def test_reindex_while_extract_is_inflight_reuses_the_job(self) -> None:
        """Q60/RA-AI-02：同一版本至多一条在途任务。

        旧用例允许 upload 的 extract 与手动 reindex 两条并存（靠单 worker
        顺序执行掩盖了问题）——复审明确点名了这条。现在 reindex 复用在途的
        extract，队列里只有一条要跑。
        """

        self.activate_profile()
        uploaded = self.upload()
        result = api.reindex_source_version(
            version_id=uploaded.version.id, db=self.db, admin=ADMIN
        )
        self.assertTrue(result.reused)
        self.assertEqual(
            result.job.id,
            self.jobs("extract")[0].id,
            "在途的 extract 应当被原样返回",
        )
        self.assertEqual(self.jobs("reindex"), [], "不该再排出第二条任务")
        self.assertEqual(self.drain(max_jobs=1), 1)
        self.assertEqual(self.version_status(uploaded.version.id), "ready")
        self.assertEqual(len(self.jobs("index")), 1, "复用的任务照常衔接索引")


class VersionBusyGuardTests(_ChainTestCase):
    """Q66/TA-AI-02：执行层的忙碌守卫 —— index 与抽取族在**执行时**串行化。

    入队层（AiJobConflictError）挡得住管理员的显式请求；这里钉住第二道：
    index 被领走准备执行时，若同版本还有会改写抽取产物的在途任务、且版本
    状态不是 ready（抽取正在改写 chunk），它必须让位重试而不是硬闯。
    「抽取成功 → 排索引」的合法交接（版本已是 ready）不受影响。
    """

    def test_an_index_claimed_mid_extract_is_deferred(self) -> None:
        self.activate_profile()
        uploaded = self.upload()

        # 冻结一条"正在抽取"的任务：领取后手动把版本推到 extracting。
        extract = ai_jobs.claim_next(self.db, worker_id="w-extract")
        assert extract is not None
        version = self.db.get(SourceDocumentVersion, uploaded.version.id)
        version.status = "extracting"
        self.db.commit()

        ai_jobs.enqueue(
            self.db, job_type="index", target_id=uploaded.version.id, created_by=ADMIN.id
        )
        index_job = ai_jobs.claim_next(self.db, worker_id="w-index")
        assert index_job is not None and index_job.id != extract.id

        with self.assertRaises(UploadValidationError) as ctx:
            ai_indexing.process_index(self.db, index_job)
        self.assertEqual(ctx.exception.code, ai_jobs.AI_JOB_VERSION_BUSY)

        # 版本状态、chunk、向量都不曾被 index 碰过。
        self.assertEqual(
            self.db.get(SourceDocumentVersion, uploaded.version.id).status, "extracting"
        )
        self.assertEqual(int(self.db.query(func.count(SourceChunk.id)).scalar() or 0), 0)

        # 走完整收尾：带码失败 + 重试额度未用尽 → 重新排队（延后重试语义）。
        finished = ai_jobs.execute_claimed(
            self.db, self.db.get(AiJob, index_job.id), ai_indexing.process_index
        )
        self.assertEqual(finished.status, "queued")
        self.assertEqual(finished.retry_count, 1)
        self.assertEqual(finished.error_code, ai_jobs.AI_JOB_VERSION_BUSY)

    def test_an_index_claimed_after_the_handoff_commit_runs_normally(self) -> None:
        """交接窗口：抽取任务还在 running（只差收尾）时 index 就可能被领走 ——
        只要版本已是 ready（抽取方的业务写入已提交），守卫必须放行。"""

        self.activate_profile()
        uploaded = self.upload()
        embedder, _calls = stub_embedder()
        self.assertEqual(self.drain(max_jobs=1), 1)
        self.assertEqual(self.version_status(uploaded.version.id), "ready")

        # 人为把已 succeeded 的抽取任务拨回 running，模拟"index 被领取时
        # 前置还没收尾"的交接窗口。
        extract = self.jobs("extract")[0]
        extract.status = "running"
        self.db.commit()

        self.assertEqual(self.drain(embedder=embedder), 1, "交接窗口内的 index 必须照常执行")
        stored = int(
            self.db.query(func.count(ChunkEmbedding.id))
            .join(SourceChunk, SourceChunk.id == ChunkEmbedding.chunk_id)
            .filter(SourceChunk.source_version_id == uploaded.version.id)
            .scalar()
            or 0
        )
        self.assertGreater(stored, 0, "向量应当真的写入")

    def test_an_old_worker_cannot_write_business_rows_after_a_reclaim(self) -> None:
        """Q65/TA-AI-01：失租旧 worker 的**业务写入**必须被拒。

        任务行的条件更新（Q59）锁不住 chunk 与版本状态 —— 旧 worker 恢复后
        若不核验租约，仍能把过期数据提交进业务表。现在 process_extract 在
        每个业务事务边界前核验，失租即抛 LeaseLostError，一行都写不进。
        """

        self.activate_profile()
        uploaded = self.upload()
        claimed = ai_jobs.claim_next(self.db, worker_id="w1")
        assert claimed is not None
        stale_token = claimed.claim_token

        later = now_utc() + timedelta(seconds=ai_jobs.HEARTBEAT_STALE_SECONDS + 30)
        reclaimed = ai_jobs.claim_next(self.db, worker_id="w2", now=later)
        assert reclaimed is not None
        self.assertNotEqual(reclaimed.claim_token, stale_token)

        # 旧 worker 带着自己的旧 token 恢复：任务体在第一个业务事务边界就中止。
        stale_job = SimpleNamespace(
            id=claimed.id,
            target_id=uploaded.version.id,
            claim_token=stale_token,
            total_units=0,
            completed_units=0,
            failed_units=0,
        )
        with self.assertRaises(LeaseLostError):
            process_extract(self.db, stale_job)

        self.assertEqual(
            self.version_status(uploaded.version.id), "uploaded", "版本状态不得被旧 worker 改写"
        )
        self.assertEqual(int(self.db.query(func.count(SourceChunk.id)).scalar() or 0), 0)

        # 新领取者（当前租约在握）照常把活干完。
        finished = ai_jobs.execute_claimed(
            self.db, self.db.get(AiJob, claimed.id), process_extract
        )
        self.assertEqual(finished.status, "succeeded")
        self.assertGreater(
            int(self.db.query(func.count(SourceChunk.id)).scalar() or 0), 0
        )


class HeartbeatTests(unittest.TestCase):
    """Q52 的第二半：长任务期间心跳必须继续跳，否则会被别的 worker 当残局重做。"""

    def test_long_handler_keeps_the_heartbeat_fresh(self) -> None:
        with file_session_factory() as factory:
            db = factory()
            try:
                ai_jobs.enqueue(db, job_type="extract", target_id=1, created_by=7)
                claimed = ai_jobs.claim_next(db, worker_id="w1")
                self.assertIsNotNone(claimed)
                claimed_id = claimed.id
                before = claimed.heartbeat_at

                observed: list[object] = []

                def slow_handler(session: Session, job: AiJob) -> JobOutcome:
                    deadline = time.time() + 0.5
                    while time.time() < deadline:
                        time.sleep(0.05)
                    other = factory()
                    try:
                        observed.append(other.get(AiJob, job.id).heartbeat_at)
                    finally:
                        other.close()
                    return JobOutcome(total_units=1, completed_units=1)

                ai_jobs.execute_claimed(
                    db,
                    claimed,
                    slow_handler,
                    session_factory=factory,
                    heartbeat_interval=0.1,
                )
                self.assertTrue(observed, "任务体应当跑过")
                self.assertIsNotNone(observed[0], "心跳应当被刷新过")
                self.assertGreater(observed[0], before, "心跳时间必须往前走")
                self.assertEqual(db.get(AiJob, claimed_id).status, "succeeded")
            finally:
                db.close()

    def test_heartbeat_stops_when_the_handler_returns(self) -> None:
        with file_session_factory() as factory:
            db = factory()
            try:
                ai_jobs.enqueue(db, job_type="extract", target_id=1)
                claimed = ai_jobs.claim_next(db, worker_id="w1")
                ai_jobs.execute_claimed(
                    db,
                    claimed,
                    lambda session, job: JobOutcome(total_units=1, completed_units=1),
                    session_factory=factory,
                    heartbeat_interval=0.05,
                )
                # 先在"所有线程都停了"之后取一次基线，再确认它不再变化 ——
                # 直接和 claim 时的值比会依赖"心跳线程一次都没跑到"这种时序巧合。
                db.expire_all()
                after_finish = db.get(AiJob, claimed.id).heartbeat_at
                time.sleep(0.2)
                db.expire_all()
                self.assertEqual(
                    db.get(AiJob, claimed.id).heartbeat_at,
                    after_finish,
                    "任务体结束后不该还有心跳写入",
                )
            finally:
                db.close()

    def test_a_revoked_lease_stops_the_writeback(self) -> None:
        """Q59/RA-AI-01：任务被回收重领后，原 worker 恢复了也写不进任何东西。

        心跳过期 → 第二个 worker 领走（换了新 `claim_token`）→ 原 worker
        的任务体跑完来收尾：条件更新命中 0 行，状态、领取者、结果计数
        都保持新领取者的视角。这正是 30 秒心跳给不了的归属保证。
        """

        with file_session_factory() as factory:
            db = factory()
            try:
                ai_jobs.enqueue(db, job_type="extract", target_id=1)
                claimed = ai_jobs.claim_next(db, worker_id="w1")
                assert claimed is not None
                stale_token = claimed.claim_token

                # 模拟原 worker 停摆：心跳推到过期，被第二个 worker 领走。
                later = now_utc() + timedelta(
                    seconds=ai_jobs.HEARTBEAT_STALE_SECONDS + 30
                )
                with factory() as other:
                    taken = ai_jobs.claim_next(other, worker_id="w2", now=later)
                    assert taken is not None
                self.assertNotEqual(taken.claim_token, stale_token)

                # 原 worker 恢复，带着**自己的旧 token** 收尾。
                finished = ai_jobs.execute_claimed(
                    db,
                    claimed,
                    lambda _session, _job: JobOutcome(total_units=9, completed_units=9),
                    session_factory=factory,
                    heartbeat_interval=0.05,
                )
                self.assertEqual(finished.locked_by, "w2", "领取者必须还是接管者")
                self.assertEqual(finished.status, "running", "旧 token 收不了尾")
                self.assertIsNone(finished.finished_at)
                self.assertEqual(
                    int(finished.completed_units),
                    0,
                    "旧 worker 的结果计数不得留在行上",
                )
            finally:
                db.close()

    def test_heartbeat_leaves_a_job_that_is_not_running_alone(self) -> None:
        """任务已经不在 `running`（跑完/被撤销/被回收）时，心跳线程必须收手。"""

        with file_session_factory() as factory:
            db = factory()
            try:
                job = AiJob(job_type="extract", target_id=1, status="succeeded")
                db.add(job)
                db.commit()
                with ai_jobs.supervise_heartbeat(
                    job.id,
                    claim_token="not-a-real-lease",
                    session_factory=factory,
                    interval=0.05,
                ):
                    time.sleep(0.25)
                db.expire_all()
                self.assertIsNone(
                    db.get(AiJob, job.id).heartbeat_at, "非 running 的任务不该被刷心跳"
                )
            finally:
                db.close()


class WarningPersistenceTests(unittest.TestCase):
    def test_finish_persists_warnings_and_leaves_error_fields_alone(self) -> None:
        with sqlite_session() as db:
            job = ai_jobs.enqueue(db, job_type="extract", target_id=1)
            claimed = ai_jobs.claim_next(db, worker_id="w1")
            ai_jobs.finish(
                db,
                claimed,
                JobOutcome(
                    total_units=3,
                    completed_units=3,
                    warnings=["第 2 页没有可提取文本（可能是扫描页）"],
                ),
            )
            stored = db.get(AiJob, job.id)
            self.assertEqual(coerce_warnings(stored.warnings), ["第 2 页没有可提取文本（可能是扫描页）"])
            self.assertIsNone(stored.error_code, "警告不是失败")
            self.assertEqual(stored.status, "succeeded")

    def test_no_warnings_is_stored_as_null_and_reads_back_as_empty(self) -> None:
        with sqlite_session() as db:
            job = ai_jobs.enqueue(db, job_type="extract", target_id=1)
            claimed = ai_jobs.claim_next(db, worker_id="w1")
            ai_jobs.finish(db, claimed, JobOutcome(total_units=1, completed_units=1))
            stored = db.get(AiJob, job.id)
            self.assertIsNone(stored.warnings)
            self.assertEqual(AiJobOut.model_validate(stored).warnings, [])
            self.assertEqual(coerce_warnings(None), [])

    def test_schema_tolerates_unexpected_values(self) -> None:
        """库里万一存了非列表（手工改库/老版本读新库），也要退化成"没有警告"而不是抛错。"""

        self.assertEqual(coerce_warnings("不是列表"), [])
        self.assertEqual(coerce_warnings(123), [])
        self.assertEqual(len(coerce_warnings(["x" * 600])[0]), 500)


class EntryPointTests(unittest.TestCase):
    """命令行入口只验"能跑起来、能退出"，不验轮询节奏。"""

    def test_once_on_an_empty_queue_exits_zero(self) -> None:
        with file_session_factory() as factory:
            with patch.object(ai_worker, "SessionLocal", factory):
                self.assertEqual(ai_worker.main(["--once"]), 0)

    def test_once_drains_an_existing_job(self) -> None:
        with file_session_factory() as factory:
            db = factory()
            try:
                # 一条**指向真实版本**的索引任务，但没有 active profile：
                # `process_index` 先查版本再查 profile，所以这里必须造出版本行，
                # 否则失败码会停在 SOURCE_VERSION_NOT_FOUND，测不到 profile 这一层。
                db.add(SourceDocument(id=1, title="讲义"))
                db.add(
                    SourceDocumentVersion(
                        id=4242, document_id=1, version_number=1,
                        original_filename="a.pdf", storage_key="k/4242.pdf",
                        sha256="h4242", mime_type="application/pdf", byte_size=1,
                        status="ready",
                    )
                )
                db.commit()
                ai_jobs.enqueue(db, job_type="index", target_id=4242)
            finally:
                db.close()
            with patch.object(ai_worker, "SessionLocal", factory):
                self.assertEqual(ai_worker.main(["--once"]), 0)
            db = factory()
            try:
                # 没有 active profile，index 必然带码失败 —— 重点是它**被领走并落了状态**，
                # 而不是永远停在 queued。
                job = db.query(AiJob).one()
                self.assertNotEqual(job.status, "queued")
                self.assertEqual(job.error_code, "EMBEDDING_PROFILE_MISSING")
            finally:
                db.close()

    def test_run_forever_exits_on_the_stop_event(self) -> None:
        with file_session_factory() as factory:
            stop = threading.Event()
            threading.Timer(0.05, stop.set).start()
            handler = ai_worker.JobDispatcher(ai_worker.build_handlers())
            rounds = ai_worker.run_forever(
                handler=handler,
                worker_id="w-test",
                poll_interval=0.01,
                stop=stop,
                session_factory=factory,
            )
            self.assertGreaterEqual(rounds, 1, "至少轮询过一轮")
            self.assertTrue(stop.is_set())
