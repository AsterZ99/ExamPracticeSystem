"""Q54 / Q58：版本登记的**归属边界**与**版本号分配**在真 PostgreSQL 上的语义。

为什么这些用例不能放 SQLite 车道跑：

- `SELECT … FOR UPDATE` 是 PostgreSQL 的行锁语义，SQLite 会**静默忽略**
  `with_for_update()`。在没有行锁的库上跑"两个并发上传拿到不同版本号"，
  测出来的"通过"毫无意义（Q58 的缺陷正是在这种"看起来通过了"的环境里藏住的）。
- `uq_source_document_versions_number` 真的被触发、`IntegrityError` 真的抛出来，
  才能在真库上验到 `_translate_integrity_error()` 把冲突翻成了带码的结构化错误 ——
  SQLite 车道上那一行代码永远走不到。

**清理必须精确**：原件是**内容寻址**的（`sha256` 唯一），同一个字节序列在整个库里
只能有一个版本行。所以本文件不能用"id 下界"这种粗粒度清理 —— 漏掉一行，
下次跑到同一份内容时就会撞上"这份内容已经属于另一份资料"，
失败信息看着像 Q54 的功能坏了，其实是测试自己没扫干净。
这里改为记账：每个用例创建的资料 id 都记下来，退出时按 id 精确删除。

默认**跳过**；设置 `AI_TEST_DATABASE_URL`（`bash scripts/ai_test_env.sh url` 的输出）
后才执行。目标库的身份由 `tests/ai/guard.py` 在建立连接前校验（AC-AI-03）。
"""

from __future__ import annotations

import hashlib
import os
import threading
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from sqlalchemy import NullPool, create_engine, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.time import now_utc
from app.models.ai_job import AiJob
from app.models.embedding import EMBEDDING_DIMENSION, EmbeddingProfile
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services import ai_indexing
from app.services import source_documents as sources
from app.services.ai_jobs import (
    LeaseLostError,
    assert_leased,
    claim_next,
    enqueue,
    execute_claimed,
)
from app.services.source_documents import process_extract
from app.services.source_extract import ExtractedBlock, chunk_blocks, content_hash_of
from app.services.upload_limits import UploadValidationError

from .fixtures import build_pdf, legacy_folded_hash
from .guard import AI_TEST_DATABASE_URL_ENV, require_ai_test_target
from .storage import temporary_storage_root

SKIP_REASON = (
    f"设置 {AI_TEST_DATABASE_URL_ENV}（bash scripts/ai_test_env.sh url 的输出）后才会跑真库用例"
)

#: 并发轮数。单轮的竞态是概率性的，多跑几轮让"没加锁"这件事稳定地暴露出来。
CONCURRENT_ROUNDS = 5

#: 版本号冲突后的两种合法归宿：内容是同一份（被别人先占了）或不是（纯版本号撞车）。
CONFLICT_CODES = ("SOURCE_CONTENT_ALREADY_EXISTS", "SOURCE_VERSION_CONFLICT")


def sha256_hex(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class _LiveBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        require_ai_test_target()
        # NullPool：每个 Session 独占一条连接，才能造出真正的"两个并发上传"。
        cls.engine = create_engine(os.environ[AI_TEST_DATABASE_URL_ENV], poolclass=NullPool)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        # 队列语义（claim_next 领"最老候选"）要求每个用例面对空队列：
        # 前面用例遗留的 running/queued 任务会插队，让"worker B 接管"领到
        # 别的任务、本用例的 token 原封不动 —— 失败形态是假通过（Q70 排障结论）。
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM ai_jobs"))
        self._root_context = temporary_storage_root()
        self.root = self._root_context.__enter__()
        self.document_ids: list[int] = []
        self.addCleanup(self._clean)

    def _clean(self) -> None:
        """按记账的资料 id 精确删除；顺序反了会被 `current_version_id` 的外键拦下。"""

        if self.document_ids:
            params = {"ids": self.document_ids}
            with self.engine.begin() as connection:
                # ai_jobs.target_id 指向版本行，先清任务再删版本，别让外键拦路。
                connection.execute(
                    text("DELETE FROM ai_jobs WHERE target_id = ANY(:ids)"), params
                )
                connection.execute(
                    text(
                        "UPDATE source_documents SET current_version_id = NULL "
                        "WHERE id = ANY(:ids)"
                    ),
                    params,
                )
                connection.execute(
                    text("DELETE FROM source_document_versions WHERE document_id = ANY(:ids)"),
                    params,
                )
                connection.execute(
                    text("DELETE FROM source_documents WHERE id = ANY(:ids)"), params
                )
        self._root_context.__exit__(None, None, None)

    # ------------------------------------------------------------------ helpers
    def new_document(self, title: str = "并发上传测试资料") -> int:
        with Session(self.engine) as db:
            document_id = int(sources.create_document(db, title=title).id)
        self.document_ids.append(document_id)
        return document_id

    @staticmethod
    def pdf(marker: str) -> bytes:
        """手工 PDF 用 WinAnsiEncoding，只能放 ASCII（见 `fixtures.build_pdf`）。"""

        return build_pdf([[f"{marker} " * 6]])

    def upload(self, document_id: int, marker: str) -> int:
        """上传一份内容，返回它的版本号。"""

        with Session(self.engine) as db:
            document = db.get(SourceDocument, document_id)
            assert document is not None
            ingest = sources.add_document_version(
                db,
                document,
                filename=f"{marker}.pdf",
                raw=self.pdf(marker),
                declared_content_type="application/pdf",
                storage_root=str(self.root),
            )
            # 会话关掉之前把要断言的值取出来，别依赖 detached 实例的懒加载。
            return int(ingest.version.version_number)

    def run_concurrently(self, targets: list) -> list[object]:
        """跑若干线程，返回每个线程的结果；抛出的异常也作为结果返回，供调用方断言。"""

        outcomes: list[object | None] = [None] * len(targets)
        guard = threading.Lock()

        def wrap(index: int, target) -> None:
            try:
                value: object = target()
            except Exception as exc:  # noqa: BLE001 - 异常本身就是要断言的结果
                value = exc
            with guard:
                outcomes[index] = value

        threads = [
            threading.Thread(target=wrap, args=(index, target))
            for index, target in enumerate(targets)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        for thread in threads:
            self.assertFalse(thread.is_alive(), "并发线程没有在 30 秒内结束（可能卡在行锁上）")
        assert all(value is not None for value in outcomes)
        return [value for value in outcomes if value is not None]

    def version_numbers(self, document_id: int) -> list[int]:
        with self.engine.begin() as connection:
            rows = connection.execute(
                text(
                    "SELECT version_number FROM source_document_versions "
                    "WHERE document_id = :document_id ORDER BY version_number"
                ),
                {"document_id": document_id},
            ).all()
        return [int(row[0]) for row in rows]


class VersionNumberConcurrencyTests(_LiveBase):
    """Q58/AUD-AI-08：并发上传同一份资料必须拿到 1、2，而不是两个 1 撞唯一约束。"""

    def test_concurrent_uploads_allocate_distinct_version_numbers(self) -> None:
        for round_index in range(CONCURRENT_ROUNDS):
            with self.subTest(round=round_index):
                document_id = self.new_document(f"并发上传测试资料 {round_index}")
                barrier = threading.Barrier(2)

                def upload(offset: int, *, _round: int = round_index, _doc: int = document_id):
                    barrier.wait(timeout=10)  # 两个事务尽量同时进入取号逻辑
                    return self.upload(_doc, f"round {_round} writer {offset}")

                results = self.run_concurrently([lambda: upload(0), lambda: upload(1)])
                failures = [item for item in results if isinstance(item, Exception)]
                self.assertEqual(
                    failures,
                    [],
                    f"第 {round_index} 轮出现了冲突：{[str(item) for item in failures]}",
                )
                self.assertEqual(
                    sorted(int(item) for item in results),
                    [1, 2],
                    "行锁生效时两个上传应当依次拿到 1 与 2（Q58/AUD-AI-08）",
                )
                self.assertEqual(self.version_numbers(document_id), [1, 2])

    def test_the_newer_version_becomes_current(self) -> None:
        """版本号是"按资料"从 1 开始的小整数，`current_version_id` 指向最新的那个。"""

        document_id = self.new_document()
        self.assertEqual(self.upload(document_id, "first"), 1)
        self.assertEqual(self.upload(document_id, "second"), 2)

        with self.engine.begin() as connection:
            current = connection.execute(
                text("SELECT current_version_id FROM source_documents WHERE id = :id"),
                {"id": document_id},
            ).scalar_one()
            newest = connection.execute(
                text(
                    "SELECT id FROM source_document_versions "
                    "WHERE document_id = :id AND version_number = 2"
                ),
                {"id": document_id},
            ).scalar_one()
        self.assertEqual(int(current), int(newest))


class ConflictTranslationTests(_LiveBase):
    """Q58 的兜底网：真实撞上唯一约束时，必须是带码的错误，而不是一个 500。"""

    def test_a_number_collision_is_translated_when_the_row_lock_is_bypassed(self) -> None:
        """把行锁摘掉并让两个事务读到同一个 `MAX(version_number)`，把竞态钉成确定场景。

        这一条验的是**锁失效之后**的行为：唯一约束必须把后到的那个打成带码的结构化错误
        （`SOURCE_VERSION_CONFLICT`），而不是让原始 `IntegrityError` 冒到接口层变成 500。
        行锁本身由 `VersionNumberConcurrencyTests` 验 —— 两条各管一半。
        """

        document_id = self.new_document()
        barrier = threading.Barrier(2)
        original_number = sources.next_version_number
        original_lock = sources.lock_document_row

        def synchronized_number(db: Session, document_id_: int) -> int:
            number = original_number(db, document_id_)
            # 两个事务都已经读到同一个 MAX 之后才放行 —— 竞态的窗口被撑成确定性的。
            barrier.wait(timeout=10)
            return number

        def upload(marker: str) -> int:
            return self.upload(document_id, marker)

        sources.next_version_number = synchronized_number  # type: ignore[assignment]
        sources.lock_document_row = lambda _db, _document_id: None  # type: ignore[assignment]
        try:
            results = self.run_concurrently([lambda: upload("alpha"), lambda: upload("beta")])
        finally:
            sources.next_version_number = original_number  # type: ignore[assignment]
            sources.lock_document_row = original_lock  # type: ignore[assignment]

        successes = [item for item in results if not isinstance(item, Exception)]
        failures = [item for item in results if isinstance(item, Exception)]
        self.assertEqual(len(successes), 1, f"应当恰好一个成功，实际：{results}")
        self.assertEqual(
            len(self.version_numbers(document_id)),
            1,
            "冲突的那个事务必须整个回滚，不能在库里留下第二行",
        )
        self.assertEqual(len(failures), 1, f"另一个必须抛出可断言的异常：{results}")
        conflict = failures[0]
        self.assertIsInstance(conflict, UploadValidationError)
        self.assertIn(
            conflict.code,  # type: ignore[attr-defined]
            CONFLICT_CODES,
            f"必须是带码的结构化错误，实际：{conflict!r}",
        )

    def test_the_same_content_from_another_document_is_refused(self) -> None:
        """Q54/AUD-AI-04：内容归属是"一份逻辑资料"，跨资料不借用版本行。

        真库上跑这一条才有意义：`uq_source_document_versions_storage_key` 与
        `document_id` 联立正是"一份内容只有一个版本行"的落地点。
        """

        first_document = self.new_document("原始资料")
        other_document = self.new_document("另一份资料")
        shared = self.pdf("shared content")

        with Session(self.engine) as db:
            document = db.get(SourceDocument, first_document)
            assert document is not None
            sources.add_document_version(
                db,
                document,
                filename="shared.pdf",
                raw=shared,
                declared_content_type="application/pdf",
                storage_root=str(self.root),
            )

        with Session(self.engine) as db:
            other = db.get(SourceDocument, other_document)
            assert other is not None
            with self.assertRaises(UploadValidationError) as ctx:
                sources.add_document_version(
                    db,
                    other,
                    filename="shared.pdf",
                    raw=shared,
                    declared_content_type="application/pdf",
                    storage_root=str(self.root),
                )
        self.assertEqual(ctx.exception.code, "SOURCE_CONTENT_ALREADY_EXISTS")
        self.assertEqual(ctx.exception.context["existing_document_id"], first_document)
        self.assertEqual(ctx.exception.context["requested_document_id"], other_document)

        self.assertEqual(self.version_numbers(other_document), [], "被拒的上传不落版本行")
        with self.engine.begin() as connection:
            owners = connection.execute(
                text("SELECT count(*) FROM source_document_versions WHERE sha256 = :sha"),
                {"sha": sha256_hex(shared)},
            ).scalar_one()
        self.assertEqual(int(owners), 1, "同一份内容在库里只能有一个版本行")

    def test_the_same_content_in_the_same_document_is_reused(self) -> None:
        """同一资料内重复上传仍然是幂等复用（Q54 只收紧了**跨**资料的边界）。"""

        document_id = self.new_document()
        raw = self.pdf("reuse me")
        with Session(self.engine) as db:
            document = db.get(SourceDocument, document_id)
            assert document is not None
            first = sources.add_document_version(
                db, document, filename="a.pdf", raw=raw,
                declared_content_type="application/pdf", storage_root=str(self.root),
            )
            again = sources.add_document_version(
                db, document, filename="b.pdf", raw=raw,
                declared_content_type="application/pdf", storage_root=str(self.root),
            )
            self.assertFalse(first.reused)
            self.assertTrue(again.reused, "同资料同内容应当复用既有版本行")
            self.assertEqual(again.version.id, first.version.id)

        self.assertEqual(self.version_numbers(document_id), [1])


class AtomicDocumentCreationTests(_LiveBase):
    """Q61/RA-AI-03：新建资料与首个版本必须**同一事务**，竞态零孤儿。

    为什么必须在真库上跑：竞态的裁决者是 `uq_source_document_versions_storage_key`
    这条唯一约束与 PostgreSQL 的回滚语义 —— 双方都闯过查重后，后提交者的
    `IntegrityError` 必须把 document 一起回滚掉。SQLite 车道测不出这个。
    """

    def _create(self, marker: str, title: str) -> tuple[int, int, bool]:
        with Session(self.engine) as db:
            document, ingest = sources.create_document_with_version(
                db,
                title=title,
                filename=f"{marker}.pdf",
                raw=self.pdf(marker),
                declared_content_type="application/pdf",
                storage_root=str(self.root),
            )
            return int(document.id), int(ingest.version.id), bool(ingest.reused)

    def test_a_failed_new_document_upload_leaves_nothing_behind(self) -> None:
        """串行场景：同一内容再"新建资料"被拒时，不得留下第二个 document。"""

        document_id, _version_id, reused = self._create("atomic probe", "原子性验证一号")
        self.document_ids.append(document_id)
        self.assertFalse(reused)

        with self.assertRaises(UploadValidationError) as ctx:
            self._create("atomic probe", "原子性验证二号")
        self.assertEqual(ctx.exception.code, "SOURCE_CONTENT_ALREADY_EXISTS")

        with self.engine.begin() as connection:
            documents = connection.execute(
                text("SELECT count(*) FROM source_documents WHERE title = :title"),
                {"title": "原子性验证二号"},
            ).scalar_one()
        self.assertEqual(
            int(documents), 0, "被拒的新建资料不能留下 document 行（Q61 的孤儿）"
        )

    def test_concurrent_new_documents_with_the_same_content_leave_one_winner(self) -> None:
        """核心竞态：两个"新建资料"同一份内容 —— 一个赢家，输家零残留。

        每轮跑完断言：该内容的版本行只有一行；库里"竞态资料"标题的行数
        恰好等于已完成的轮数（= 每轮只留下赢家，没有任何孤儿）。
        """

        for round_index in range(CONCURRENT_ROUNDS):
            with self.subTest(round=round_index):
                raw = self.pdf(f"race probe round {round_index}")
                barrier = threading.Barrier(2)

                def create(
                    offset: int, *, _raw: bytes = raw, _round: int = round_index
                ) -> tuple[int, int]:
                    barrier.wait(timeout=10)
                    with Session(self.engine) as db:
                        document, ingest = sources.create_document_with_version(
                            db,
                            title=f"竞态资料 {_round} 号{offset}",
                            filename=f"race-{_round}-{offset}.pdf",
                            raw=_raw,
                            declared_content_type="application/pdf",
                            storage_root=str(self.root),
                        )
                        return int(document.id), int(ingest.version.id)

                results = self.run_concurrently([lambda: create(0), lambda: create(1)])
                winners = [item for item in results if not isinstance(item, Exception)]
                losers = [item for item in results if isinstance(item, Exception)]
                self.assertEqual(
                    len(winners),
                    1,
                    f"应当恰好一个赢家，实际：{results}",
                )
                for loser in losers:
                    self.assertIsInstance(loser, UploadValidationError)
                    self.assertEqual(
                        loser.code,  # type: ignore[attr-defined]
                        "SOURCE_CONTENT_ALREADY_EXISTS",
                        f"输家必须是带码的结构化错误，实际：{loser!r}",
                    )
                self.document_ids.append(int(winners[0][0]))

                with self.engine.begin() as connection:
                    versions = connection.execute(
                        text(
                            "SELECT count(*) FROM source_document_versions "
                            "WHERE sha256 = :sha"
                        ),
                        {"sha": sha256_hex(raw)},
                    ).scalar_one()
                    documents = connection.execute(
                        text(
                            "SELECT count(*) FROM source_documents "
                            "WHERE title LIKE '竞态资料 %'"
                        )
                    ).scalar_one()
                self.assertEqual(
                    int(versions), 1, "同一份内容在库里只能有一个版本行"
                )
                self.assertEqual(
                    int(documents),
                    round_index + 1,
                    "每轮只允许留下赢家那份资料 —— 多出来的都是孤儿",
                )


class SchemaAndCleanupTests(_LiveBase):
    """Q58 依赖的两个约束必须在真库上存在；本文件的清理必须真的清干净。"""

    def test_version_number_and_storage_key_uniqueness_exist(self) -> None:
        with self.engine.begin() as connection:
            names = {
                str(row[0])
                for row in connection.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = 'source_document_versions'::regclass"
                    )
                ).all()
            }
        self.assertIn("uq_source_document_versions_number", names)
        self.assertIn("uq_source_document_versions_storage_key", names)

    def test_cleanup_removes_everything_the_case_created(self) -> None:
        """清理不彻底会让下一次跑到同一份内容时撞上"已属于另一份资料"——必须当场验。"""

        document_id = self.new_document("清理验证资料")
        self.upload(document_id, "cleanup probe")
        self.assertEqual(self.version_numbers(document_id), [1])

        self._clean()
        self.document_ids = []  # 已经手动清过，别让 addCleanup 再删一次
        with self.engine.begin() as connection:
            documents = connection.execute(
                text("SELECT count(*) FROM source_documents WHERE id = :id"),
                {"id": document_id},
            ).scalar_one()
            versions = connection.execute(
                text("SELECT count(*) FROM source_document_versions WHERE document_id = :id"),
                {"id": document_id},
            ).scalar_one()
        self.assertEqual((int(documents), int(versions)), (0, 0))


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class ExtractLeaseLiveTests(_LiveBase):
    """Q65/TA-AI-01：失租旧 worker 的**业务写入**在真库上必须被拒。

    为什么必须在真库上跑：Q59 的条件更新只锁住了 ai_jobs 行；「旧 worker
    恢复后改写 chunk 与版本状态」这条缺陷的裁决者是**业务行本身** ——
    租约核验（`assert_leased` 的 SELECT）与业务写入要落在同一条真实连接的
    事务语义里才作数。
    """

    def _create(self, marker: str, title: str) -> tuple[int, int, bool]:
        """新建资料 + 首版本（与 AtomicDocumentCreationTests 同一入口）。"""

        with Session(self.engine) as db:
            document, ingest = sources.create_document_with_version(
                db,
                title=title,
                filename=f"{marker}.pdf",
                raw=self.pdf(marker),
                declared_content_type="application/pdf",
                storage_root=str(self.root),
            )
            return int(document.id), int(ingest.version.id), bool(ingest.reused)

    def test_an_old_worker_cannot_write_business_rows_after_a_reclaim(self) -> None:
        document_id, version_id, _reused = self._create("lease probe", "租约验证资料")
        self.document_ids.append(document_id)

        # worker A 领取（拿到 token T1）。
        with Session(self.engine) as db:
            enqueue(db, job_type="extract", target_id=version_id)
            claimed = claim_next(db, worker_id="worker-a")
            assert claimed is not None
            job_id = int(claimed.id)
            stale_token = claimed.claim_token

        # worker A 掉线：心跳过期，worker B 接管（token 换成 T2）。
        later = now_utc() + timedelta(seconds=300 + 30)
        with Session(self.engine) as db:
            taken = claim_next(db, worker_id="worker-b", now=later)
            assert taken is not None and taken.claim_token != stale_token

        # worker A 恢复，带着旧 token 跑任务体：必须在第一个业务事务边界中止。
        stale_job = SimpleNamespace(
            id=job_id,
            target_id=version_id,
            claim_token=stale_token,
            total_units=0,
            completed_units=0,
            failed_units=0,
        )
        with mock.patch.object(settings, "SOURCE_STORAGE_ROOT", str(self.root)):
            with Session(self.engine) as db:
                with self.assertRaises(LeaseLostError):
                    process_extract(db, stale_job)

        # 版本状态与 chunk 分毫未动 —— 任务行的 finish 被拒撤销不了业务写入，
        # 所以唯一的防线就是业务写入前的那次核验。
        with self.engine.begin() as connection:
            status = connection.execute(
                text("SELECT status FROM source_document_versions WHERE id = :id"),
                {"id": version_id},
            ).scalar_one()
            chunks = connection.execute(
                text("SELECT count(*) FROM source_chunks WHERE source_version_id = :id"),
                {"id": version_id},
            ).scalar_one()
        self.assertEqual(status, "uploaded", "旧 worker 不得改写版本状态")
        self.assertEqual(int(chunks), 0, "旧 worker 不得写入任何 chunk")

        # 接管者（当前租约在握）照常把活干完：状态 ready、chunk 落库。
        with mock.patch.object(settings, "SOURCE_STORAGE_ROOT", str(self.root)):
            with Session(self.engine) as db:
                row = db.get(AiJob, job_id)
                finished = execute_claimed(db, row, process_extract)
                self.assertEqual(finished.status, "succeeded")
        with self.engine.begin() as connection:
            status = connection.execute(
                text("SELECT status FROM source_document_versions WHERE id = :id"),
                {"id": version_id},
            ).scalar_one()
            chunks = connection.execute(
                text("SELECT count(*) FROM source_chunks WHERE source_version_id = :id"),
                {"id": version_id},
            ).scalar_one()
        self.assertEqual(status, "ready")
        self.assertGreater(int(chunks), 0)

    def test_a_takeover_during_embedding_stops_the_vector_write(self) -> None:
        """Q70/FA-AI-01 的资金场景：嵌入调用**期间**被接管。

        旧实现只在嵌入**之前**核验（普通 SELECT）——"A 检查有效 → 嵌入期间
        心跳过期 → B 重领 → A 提交向量"完全可达。现在嵌入结束之后、upsert
        之前要过 `assert_leased(lock=True)`（FOR UPDATE，token 谓词），被接管
        的批次在这里被拦下：一个向量都不写。
        """

        document_id, version_id, _reused = self._create("embed lease", "嵌入租约验证")
        self.document_ids.append(document_id)

        # 先把抽取跑完（chunks 落库、版本 ready），再排一条 index 并领取。
        with mock.patch.object(settings, "SOURCE_STORAGE_ROOT", str(self.root)):
            with Session(self.engine) as db:
                enqueue(db, job_type="extract", target_id=version_id)
                claimed = claim_next(db, worker_id="extractor")
                assert claimed is not None
                finished = execute_claimed(db, claimed, process_extract)
                self.assertEqual(finished.status, "succeeded")
        with Session(self.engine) as db:
            profile = ai_indexing.create_profile(
                db, model_name="stub", model_fingerprint="lease-v1"
            )
            profile_id = int(profile.id)
        with Session(self.engine) as db:
            enqueue(db, job_type="index", target_id=version_id)
            index_job = claim_next(db, worker_id="indexer")
            assert index_job is not None
            index_job_id = int(index_job.id)
            token = index_job.claim_token

        def embed(_text: str) -> tuple[list[float], float]:
            # 嵌入期间掉线：另一条连接把心跳拨过期并重领（token 被替换）。
            with Session(self.engine) as other:
                other.execute(
                    text(
                        "UPDATE ai_jobs SET heartbeat_at = now() - interval '400 seconds' "
                        "WHERE id = :id"
                    ),
                    {"id": index_job_id},
                )
                other.commit()
                taken = claim_next(other, worker_id="takeover")
                assert taken is not None and taken.id == index_job_id
            return [0.125] * EMBEDDING_DIMENSION, 1.0

        with mock.patch.object(settings, "SOURCE_STORAGE_ROOT", str(self.root)):
            with Session(self.engine) as db:
                profile = db.get(EmbeddingProfile, profile_id)
                chunks = (
                    db.query(SourceChunk)
                    .filter(SourceChunk.source_version_id == version_id)
                    .order_by(SourceChunk.ordinal)
                    .all()
                )
                self.assertGreater(len(chunks), 0)

                def lease_check() -> None:
                    # 非锁早停：此刻租约仍有效（接管发生在下面的 embed 里）。
                    assert_leased(db, index_job_id, claim_token=token)

                def lease_lock() -> None:
                    # 嵌入之后的持锁核验：token 已被替换 → 必须在这里拦下。
                    assert_leased(db, index_job_id, claim_token=token, lock=True)

                with self.assertRaises(LeaseLostError):
                    ai_indexing.index_chunks(
                        db,
                        chunks=chunks,
                        profile=profile,
                        embedder=embed,
                        probe=False,
                        lease_check=lease_check,
                        lease_lock=lease_lock,
                    )

        # 接管者的批次一个向量都没有留下；chunk 本身分毫未动。
        with self.engine.begin() as connection:
            vectors = connection.execute(
                text(
                    "SELECT count(*) FROM chunk_embeddings ce "
                    "JOIN source_chunks sc ON sc.id = ce.chunk_id "
                    "WHERE sc.source_version_id = :id"
                ),
                {"id": version_id},
            ).scalar_one()
            chunk_count = connection.execute(
                text("SELECT count(*) FROM source_chunks WHERE source_version_id = :id"),
                {"id": version_id},
            ).scalar_one()
        self.assertEqual(int(vectors), 0, "被接管的批次不得写入任何向量")
        self.assertGreater(int(chunk_count), 0)


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class ChunkRefreshLiteralHashLiveTests(_LiveBase):
    """Q122（第二十五轮审计）：重抽取的正文刷新以**逐字比较**为准。

    缺陷链：`content_hash` 旧口径折叠全角 ASCII 与空白 → `store_chunks()`
    只看哈希 → "同版本重抽取正文仅宽度不同"被当成"内容未变"，库留旧正文、
    引用时效快照比对误判新鲜、向量也不会重新生成。这里在真库上验收审计
    要求的四条：全角字面量变化必须写入、完全相同正文幂等零写、chunk ID
    稳定、向量随正文刷新。
    """

    #: 全角与半角只差一个字符宽度 —— 旧口径会把两者折叠成同一哈希。
    FULLWIDTH_TEXT = "字符“Ａ”示例。"
    HALFWIDTH_TEXT = "字符“A”示例。"

    def _version_id(self, marker: str) -> int:
        document_id = self.new_document(f"Q122 刷新验证 {marker}")
        with Session(self.engine) as db:
            document = db.get(SourceDocument, document_id)
            assert document is not None
            ingest = sources.add_document_version(
                db,
                document,
                filename=f"q122-{marker}.pdf",
                raw=self.pdf(f"q122 {marker}"),
                declared_content_type="application/pdf",
                storage_root=str(self.root),
            )
            return int(ingest.version.id)

    @staticmethod
    def _blocks(text: str):
        return chunk_blocks(
            [ExtractedBlock(index=0, text=text, locator={"kind": "pdf_page", "page": 1})],
            extension="pdf",
        )

    def _store(self, version_id: int, text: str) -> tuple[int, int]:
        with Session(self.engine) as db:
            version = db.get(SourceDocumentVersion, version_id)
            assert version is not None
            return sources.store_chunks(db, version, self._blocks(text))

    def _stored(self, version_id: int) -> tuple[int, str, str]:
        with self.engine.begin() as connection:
            row = connection.execute(
                text(
                    "SELECT id, content, content_hash FROM source_chunks "
                    "WHERE source_version_id = :id AND ordinal = 0"
                ),
                {"id": version_id},
            ).one()
        return int(row[0]), str(row[1]), str(row[2])

    def _index(self, version_id: int, profile_id: int) -> ai_indexing.IndexOutcome:
        with Session(self.engine) as db:
            profile = db.get(EmbeddingProfile, profile_id)
            assert profile is not None
            chunks = (
                db.query(SourceChunk)
                .filter(SourceChunk.source_version_id == version_id)
                .order_by(SourceChunk.ordinal)
                .all()
            )
            return ai_indexing.index_chunks(
                db, chunks=chunks, profile=profile, embedder=self._embed, probe=False
            )

    @staticmethod
    def _embed(_text: str) -> tuple[list[float], float]:
        return [0.25] * EMBEDDING_DIMENSION, 1.0

    def _profile_id(self) -> int:
        """复用固定 fingerprint 的 profile，避免真库里越堆越多。"""

        with Session(self.engine) as db:
            existing = (
                db.query(EmbeddingProfile)
                .filter(EmbeddingProfile.model_fingerprint == "q122-live-v1")
                .first()
            )
            if existing is not None:
                return int(existing.id)
            profile = ai_indexing.create_profile(
                db, model_name="stub", model_fingerprint="q122-live-v1"
            )
            return int(profile.id)

    def test_width_only_change_refreshes_content_hash_and_vector(self) -> None:
        version_id = self._version_id("width")

        # 1) 首存：一行 chunk，哈希就是逐字 SHA-256。
        self.assertEqual(self._store(version_id, self.FULLWIDTH_TEXT), (1, 0))
        chunk_id, content, digest = self._stored(version_id)
        self.assertEqual(content, self.FULLWIDTH_TEXT)
        self.assertEqual(digest, content_hash_of(self.FULLWIDTH_TEXT))

        # 2) 相同正文重存：幂等零写（不写任何列、不动 ID）。
        self.assertEqual(
            self._store(version_id, self.FULLWIDTH_TEXT), (0, 0), "完全相同正文必须零写"
        )
        self.assertEqual(self._stored(version_id), (chunk_id, self.FULLWIDTH_TEXT, digest))

        # 3) 建向量：首次必是重算。
        profile_id = self._profile_id()
        first = self._index(version_id, profile_id)
        self.assertEqual((first.embedded, first.reused), (1, 0))

        # 4) 全角 → 半角重存：旧口径在这里折叠成同哈希、留旧正文；现在必须重写。
        self.assertEqual(
            self._store(version_id, self.HALFWIDTH_TEXT), (1, 0), "仅宽度不同的正文也必须重写"
        )
        after_id, after_content, after_digest = self._stored(version_id)
        self.assertEqual(after_id, chunk_id, "正文刷新必须保留 chunk ID（引用挂在 ID 上）")
        self.assertEqual(after_content, self.HALFWIDTH_TEXT)
        self.assertEqual(after_digest, content_hash_of(self.HALFWIDTH_TEXT))
        self.assertNotEqual(after_digest, digest)

        # 5) 向量刷新：正文已换、模板文本哈希随之改变 → 重跑索引必须重算。
        refreshed = self._index(version_id, profile_id)
        self.assertEqual(
            (refreshed.embedded, refreshed.reused), (1, 0), "正文变化后重跑索引必须重算向量"
        )

    def test_literal_rehash_of_unchanged_content_is_not_written_back(self) -> None:
        """旧口径哈希的行在正文不变时**不回填**（审计 §2："旧候选提交时哈希
        不能回填成当前证据"）。正文变了才整行换新；正文没变就零写，哪怕
        库里留着的哈希是历史口径产物。

        Q123：历史哈希用**真实旧算法**（d337ad7 的宽度+空白折叠）生成，
        不是占位值 —— 并验证跨口径同值：旧正文的规范化摘要恰好等于
        半角新正文的逐字摘要，回填会直接破坏证据链，零写是唯一安全解。"""

        version_id = self._version_id("keep")
        self.assertEqual(self._store(version_id, self.FULLWIDTH_TEXT), (1, 0))
        chunk_id, _, _ = self._stored(version_id)

        # 模拟"库里是旧口径哈希"：换成旧算法的**真实摘要**，正文不动。
        legacy_digest = legacy_folded_hash(self.FULLWIDTH_TEXT)
        with self.engine.begin() as connection:
            connection.execute(
                text("UPDATE source_chunks SET content_hash = :hash WHERE id = :id"),
                {"hash": legacy_digest, "id": chunk_id},
            )

        # 跨口径同值：旧全角正文的折叠摘要 == 半角正文的逐字摘要。
        self.assertEqual(legacy_digest, content_hash_of(self.HALFWIDTH_TEXT))

        # 同正文重存：逐字比较判定"没变" → 零写，历史哈希原样保留。
        self.assertEqual(self._store(version_id, self.FULLWIDTH_TEXT), (0, 0))
        self.assertEqual(self._stored(version_id), (chunk_id, self.FULLWIDTH_TEXT, legacy_digest))

        # 正文一旦变化，整行换新，哈希回到当前逐字口径。
        self.assertEqual(self._store(version_id, self.HALFWIDTH_TEXT), (1, 0))
        self.assertEqual(
            self._stored(version_id),
            (chunk_id, self.HALFWIDTH_TEXT, content_hash_of(self.HALFWIDTH_TEXT)),
        )


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
