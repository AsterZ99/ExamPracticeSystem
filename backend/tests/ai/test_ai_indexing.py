"""P2：Embedding profile 管理与向量写入（`AiMcpIntegration.md` §5.5、§6.3；AC-AI-09、AC-AI-10、AC-AI-13）。

SQLite 车道：这里验的是**流程**（探针门、幂等、断点续跑、原子切换、版本状态），
不验向量算得对不对 —— 相似度是 pgvector 的事，由真库车道验。

替身 embedder 走的是与真实客户端**同一个注入点**，所以探针那一步照样会跑，
维度守卫也不会被绕过。
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app.core.config import settings
from app.models.bank_source_version import BankSourceVersion
from app.models.embedding import EMBEDDING_DIMENSION, ChunkEmbedding, EmbeddingProfile
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services import ai_embedding, ai_indexing
from app.services.ai_embedding import (
    EMBEDDING_DIMENSION_MISMATCH,
    EmbeddingError,
)
from app.services.upload_limits import UploadValidationError
from sqlalchemy.orm import Session

from .fixtures import sqlite_session

VERSION_ID = 11
CHUNK_IDS = (101, 102, 103)
COVERAGE_BANK_ID = 1
INCOMPLETE = "EMBEDDING_PROFILE_INCOMPLETE"


def seed(db: Session, *, status: str = "ready") -> None:
    db.add(SourceDocument(id=1, title="高中物理错题集"))
    db.add(
        SourceDocumentVersion(
            id=VERSION_ID, document_id=1, version_number=1, original_filename="a.pdf",
            storage_key="k11", sha256="h11", mime_type="application/pdf", byte_size=1,
            status=status,
        )
    )
    for ordinal, chunk_id in enumerate(CHUNK_IDS):
        db.add(
            SourceChunk(
                id=chunk_id, source_version_id=VERSION_ID, ordinal=ordinal,
                content=f"第 {ordinal + 1} 题 牛顿第二定律的相关内容。",
                content_hash=f"c{chunk_id}", locator={"page": ordinal + 1}, char_count=20,
            )
        )
    db.commit()


def bind(db: Session, version_id: int = VERSION_ID) -> None:
    """把版本绑到一个题库上 —— "可检索"的前置条件。

    `ai_search.retrievable_version_ids()` 的口径是「已启用绑定 + 抽取完成」，
    所以 Q57 的覆盖核验**只看绑过的版本**。没绑的版本索引没建齐也不影响启用
    （否则第一批资料上传之后 profile 永远启用不了）。
    """

    if db.get(QuestionBank, COVERAGE_BANK_ID) is None:
        db.add(
            QuestionBank(
                id=COVERAGE_BANK_ID, name="覆盖核验测试题库", sort_order=0, is_default=False
            )
        )
    db.add(
        BankSourceVersion(
            bank_id=COVERAGE_BANK_ID, source_version_id=version_id, is_active=True, priority=0
        )
    )
    db.commit()


def embed_all(db: Session, profile: EmbeddingProfile, *, text_hash_value: str | None = None) -> None:
    """给版本 11 的每条 chunk 建一行向量；`text_hash_value` 可造"哈希过期"的情形。"""

    for chunk in db.query(SourceChunk).filter(SourceChunk.source_version_id == VERSION_ID).all():
        db.add(
            ChunkEmbedding(
                chunk_id=chunk.id,
                profile_id=profile.id,
                text_hash=(
                    text_hash_value
                    if text_hash_value is not None
                    else ai_indexing.text_hash(
                        ai_indexing.render_template(profile.document_template, chunk.content)
                    )
                ),
                embedding=[0.0] * EMBEDDING_DIMENSION,
            )
        )
    db.commit()


class FakeJob:
    def __init__(self, target_id: int = VERSION_ID) -> None:
        self.target_id = target_id
        self.total_units = 0
        self.completed_units = 0
        self.failed_units = 0
        self.retry_count = 0
        self.max_retries = 3


def counting_embedder(dimension: int = EMBEDDING_DIMENSION):
    """返回 (embedder, 调用记录)。探针那一次也会被记下来。"""

    calls: list[str] = []

    def embed(text: str):
        calls.append(text)
        return [0.125] * dimension, 5.0

    return embed, calls


class ProfileTests(unittest.TestCase):
    def test_new_profile_is_never_active(self) -> None:
        """新建即激活会撞部分唯一索引；API 干脆不提供这个开关。"""

        with sqlite_session() as db:
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            self.assertFalse(profile.is_active)

    def test_dimension_must_match_the_column(self) -> None:
        with sqlite_session() as db:
            with self.assertRaises(EmbeddingError) as ctx:
                ai_indexing.create_profile(
                    db, model_name="m", model_fingerprint="f", dimension=1024
                )
            self.assertEqual(ctx.exception.code, EMBEDDING_DIMENSION_MISMATCH)
            self.assertEqual(ctx.exception.context["column"], EMBEDDING_DIMENSION)

    def test_templates_must_carry_the_placeholder(self) -> None:
        with sqlite_session() as db:
            with self.assertRaises(ValueError):
                ai_indexing.create_profile(
                    db, model_name="m", model_fingerprint="f", query_template="没有占位符"
                )

    def test_non_cosine_metric_is_refused_until_an_index_exists(self) -> None:
        """迁移 033 只建了 `halfvec_cosine_ops` 的索引，别的距离会静默退化成顺序扫描。"""

        with sqlite_session() as db:
            with self.assertRaises(ValueError) as ctx:
                ai_indexing.create_profile(
                    db, model_name="m", model_fingerprint="f", distance_metric="l2"
                )
            self.assertIn("顺序扫描", str(ctx.exception))

    def test_activate_switches_atomically_and_keeps_old_vectors(self) -> None:
        """AC-AI-13：切换之后旧 profile 的行与向量都还在（"保留到新索引验收完成"）。"""

        with sqlite_session() as db:
            seed(db)
            old = ai_indexing.create_profile(db, model_name="old", model_fingerprint="f1")
            ai_indexing.activate_profile(db, old.id)
            embedder, _ = counting_embedder()
            ai_indexing.index_version(db, VERSION_ID, profile=old, embedder=embedder)
            old_rows = db.query(ChunkEmbedding).filter(ChunkEmbedding.profile_id == old.id).count()

            new = ai_indexing.create_profile(db, model_name="new", model_fingerprint="f2")
            ai_indexing.activate_profile(db, new.id)
            db.commit()

            actives = [
                row.id for row in db.query(EmbeddingProfile).filter(EmbeddingProfile.is_active).all()
            ]
            self.assertEqual(actives, [new.id], "至多一个 active profile")
            self.assertEqual(
                db.query(ChunkEmbedding).filter(ChunkEmbedding.profile_id == old.id).count(),
                old_rows,
                "旧向量必须一条不少",
            )
            self.assertEqual(old_rows, len(CHUNK_IDS))

    def test_activate_unknown_profile_fails_with_a_code(self) -> None:
        with sqlite_session() as db:
            with self.assertRaises(UploadValidationError) as ctx:
                ai_indexing.activate_profile(db, 4242)
            self.assertEqual(ctx.exception.code, "EMBEDDING_PROFILE_NOT_FOUND")

    def test_activating_an_already_active_profile_is_a_no_op(self) -> None:
        with sqlite_session() as db:
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            ai_indexing.activate_profile(db, profile.id)
            again = ai_indexing.activate_profile(db, profile.id)
            self.assertTrue(again.is_active)


class ProfileCoverageTests(unittest.TestCase):
    """Q57/AUD-AI-07：启用前必须核验覆盖度，不完整的 profile 一律拒绝启用。

    这一条要拦的故障**不会报错**：缺向量的版本在检索时静默少行，
    调用方看到的是一个"正常的"结果集。所以把关点只能放在启用这个唯一入口上。
    """

    def test_uncovered_retrievable_version_blocks_activation(self) -> None:
        with sqlite_session() as db:
            seed(db)
            bind(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")

            with self.assertRaises(UploadValidationError) as ctx:
                ai_indexing.activate_profile(db, profile.id)
            self.assertEqual(ctx.exception.code, INCOMPLETE)
            self.assertEqual(ctx.exception.context["retrievable_version_count"], 1)
            self.assertEqual(ctx.exception.context["incomplete_version_ids"], [VERSION_ID])
            self.assertEqual(ctx.exception.context["missing_chunks"], len(CHUNK_IDS))
            self.assertFalse(
                db.get(EmbeddingProfile, profile.id).is_active,
                "被拒的启用不能留下一个 active profile",
            )

    def test_partial_coverage_is_refused_too(self) -> None:
        """只索引了一部分 chunk 同样拒绝 —— "有任何一条向量"不是覆盖完整。"""

        with sqlite_session() as db:
            seed(db)
            bind(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            first = db.get(SourceChunk, CHUNK_IDS[0])
            db.add(
                ChunkEmbedding(
                    chunk_id=first.id,
                    profile_id=profile.id,
                    text_hash=ai_indexing.text_hash(first.content),
                    embedding=[0.0] * EMBEDDING_DIMENSION,
                )
            )
            db.commit()

            coverage = ai_indexing.profile_coverage(db, profile)
            self.assertFalse(coverage.complete)
            self.assertEqual(coverage.total_chunks, len(CHUNK_IDS))
            self.assertEqual(coverage.missing_chunks, len(CHUNK_IDS) - 1)
            self.assertEqual(coverage.outdated_chunks, 0)
            self.assertEqual(coverage.incomplete_version_ids, (VERSION_ID,))

            with self.assertRaises(UploadValidationError) as ctx:
                ai_indexing.activate_profile(db, profile.id)
            self.assertEqual(ctx.exception.context["missing_chunks"], len(CHUNK_IDS) - 1)

    def test_outdated_text_hash_blocks_activation(self) -> None:
        """有向量但 `text_hash` 与当前模板不一致 = 模板改过、向量还是旧语义。

        这是唯一能探到"模板改了却沿用旧向量"的地方：检索会照常返回结果，只是全错。
        """

        with sqlite_session() as db:
            seed(db)
            bind(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            embed_all(db, profile, text_hash_value="陈旧的哈希")

            coverage = ai_indexing.profile_coverage(db, profile)
            self.assertFalse(coverage.complete)
            self.assertEqual(coverage.missing_chunks, 0)
            self.assertEqual(coverage.outdated_chunks, len(CHUNK_IDS))

            with self.assertRaises(UploadValidationError) as ctx:
                ai_indexing.activate_profile(db, profile.id)
            self.assertEqual(ctx.exception.code, INCOMPLETE)
            self.assertEqual(ctx.exception.context["outdated_chunks"], len(CHUNK_IDS))

    def test_a_template_change_makes_the_old_vectors_outdated(self) -> None:
        """模板改了却没重建 ⇒ 旧向量当场"过期"（§5.5 要求改模板必须新建 profile 并全量重建）。

        向量行本身没有任何标记能说明它是用哪个模板算出来的，唯一能比的就是
        `text_hash`（模板渲染后的文本哈希）。所以这里是**改 profile 行上的模板**
        而不重建，模拟有人"顺手改个措辞"——检索不会报错，只会全错。
        """

        with sqlite_session() as db:
            seed(db)
            bind(db)
            profile = ai_indexing.create_profile(
                db, model_name="m", model_fingerprint="f", document_template="{text}"
            )
            embed_all(db, profile)
            self.assertTrue(
                ai_indexing.profile_coverage(db, profile).complete, "索引刚建好时是完整的"
            )

            profile.document_template = "标题：{text}"
            db.commit()

            coverage = ai_indexing.profile_coverage(db, profile)
            self.assertFalse(coverage.complete)
            self.assertEqual(coverage.missing_chunks, 0, "向量行都在，只是语义过期了")
            self.assertEqual(coverage.outdated_chunks, len(CHUNK_IDS))
            self.assertEqual(coverage.incomplete_version_ids, (VERSION_ID,))

    def test_rebuild_then_activate_is_the_working_order(self) -> None:
        """§5.5 的正确顺序：先 `rebuild_profile()` 再 `activate_profile()`。"""

        with sqlite_session() as db:
            seed(db)
            bind(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            embedder, _ = counting_embedder()

            with self.assertRaises(UploadValidationError):
                ai_indexing.activate_profile(db, profile.id)

            outcome = ai_indexing.rebuild_profile(db, profile, embedder=embedder)
            self.assertEqual(outcome.embedded, len(CHUNK_IDS))
            coverage = ai_indexing.profile_coverage(db, profile)
            self.assertTrue(coverage.complete)
            self.assertEqual(coverage.shortfall, 0)
            self.assertTrue(ai_indexing.activate_profile(db, profile.id).is_active)

    def test_versions_that_are_not_retrievable_do_not_block_activation(self) -> None:
        """没绑定、或还没 ready 的版本不参与核验，否则第一次启用永远过不去。"""

        with sqlite_session() as db:
            seed(db)  # 版本 11 是 ready，但没有任何题库绑定它
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            coverage = ai_indexing.profile_coverage(db, profile)
            self.assertTrue(coverage.complete)
            self.assertEqual(coverage.version_ids, ())
            self.assertTrue(ai_indexing.activate_profile(db, profile.id).is_active)

    def test_a_version_without_chunks_is_not_covered(self) -> None:
        """抽不出正文的版本算不完整："一条 chunk 都没有"≠"每条都覆盖了"。"""

        with sqlite_session() as db:
            seed(db)
            bind(db)
            db.query(SourceChunk).filter(SourceChunk.source_version_id == VERSION_ID).delete()
            db.commit()
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            embed_all(db, profile)
            coverage = ai_indexing.profile_coverage(db, profile)
            self.assertFalse(coverage.complete)
            self.assertEqual(coverage.total_chunks, 0)
            self.assertEqual(coverage.incomplete_version_ids, (VERSION_ID,))

    def test_deactivated_binding_drops_out_of_the_check(self) -> None:
        """解除绑定的版本不再影响启用 —— 覆盖核验跟着"可检索范围"走。"""

        with sqlite_session() as db:
            seed(db)
            bind(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            binding = db.query(BankSourceVersion).one()
            binding.is_active = False
            db.commit()
            self.assertTrue(ai_indexing.profile_coverage(db, profile).complete)
            self.assertTrue(ai_indexing.activate_profile(db, profile.id).is_active)


class IndexingTests(unittest.TestCase):
    def test_probe_runs_before_anything_is_written(self) -> None:
        with sqlite_session() as db:
            seed(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            embedder, calls = counting_embedder()
            outcome = ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=embedder)
            self.assertEqual(outcome.embedded, len(CHUNK_IDS))
            self.assertEqual(calls[0], "维度探针", "第一次调用必须是探针")
            self.assertEqual(len(calls), 1 + len(CHUNK_IDS))

    def test_probe_failure_writes_nothing(self) -> None:
        """AC-AI-09：维度不符明确失败，且不留下半截数据。"""

        with sqlite_session() as db:
            seed(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            bad, _ = counting_embedder(dimension=EMBEDDING_DIMENSION - 1)
            with self.assertRaises(EmbeddingError) as ctx:
                ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=bad)
            self.assertEqual(ctx.exception.code, EMBEDDING_DIMENSION_MISMATCH)
            self.assertEqual(db.query(ChunkEmbedding).count(), 0)

    def test_rerun_is_idempotent_and_skips_unchanged_text(self) -> None:
        """§6.3：只重算文本变了的 chunk。"""

        with sqlite_session() as db:
            seed(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            embedder, calls = counting_embedder()
            first = ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=embedder)
            self.assertEqual(first.embedded, 3)
            self.assertEqual(first.reused, 0)

            second = ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=embedder)
            self.assertEqual(second.embedded, 0, "文本没变就不该再调模型")
            self.assertEqual(second.reused, 3)
            self.assertEqual(len(calls), 2 + 3, "第二次只多跑一次探针")

    def test_changed_chunk_is_reembedded_while_the_rest_are_reused(self) -> None:
        with sqlite_session() as db:
            seed(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            embedder, _ = counting_embedder()
            ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=embedder)

            chunk = db.get(SourceChunk, 102)
            chunk.content = "第 2 题 改过之后的表述。"
            chunk.content_hash = "changed"
            db.commit()

            outcome = ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=embedder)
            self.assertEqual((outcome.embedded, outcome.reused), (1, 2))

    def test_chunk_ids_are_stable_across_reruns(self) -> None:
        """引用挂在 chunk ID 上，重跑不该换行。"""

        with sqlite_session() as db:
            seed(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            embedder, _ = counting_embedder()
            ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=embedder)
            before = {row.id: row.chunk_id for row in db.query(ChunkEmbedding).all()}
            ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=embedder)
            after = {row.id: row.chunk_id for row in db.query(ChunkEmbedding).all()}
            self.assertEqual(before, after)

    def test_failure_midway_keeps_finished_batches_and_retry_resumes(self) -> None:
        """AC-AI-10 的"可重试且不产生半成品"：已完成的批次留着，重试接着跑。"""

        with sqlite_session() as db:
            seed(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            seen = {"n": 0}

            def flaky(text: str):
                seen["n"] += 1
                # 第 1 次是探针；之后第 3 次（第 2 个 chunk）炸掉。
                if seen["n"] == 3:
                    raise EmbeddingError("EMBEDDING_TIMEOUT", "半路断了", retryable=True)
                return [0.5] * EMBEDDING_DIMENSION, 1.0

            with self.assertRaises(EmbeddingError):
                ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=flaky)
            self.assertEqual(
                db.query(ChunkEmbedding).count(), 1, "已完成的批次应当留在库里"
            )

            embedder, _ = counting_embedder()
            resumed = ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=embedder)
            self.assertEqual((resumed.embedded, resumed.reused), (2, 1), "重试应续跑而非重头来")
            self.assertEqual(db.query(ChunkEmbedding).count(), 3)

    def test_rebuild_never_touches_the_version_status(self) -> None:
        """AC-AI-13 的关键：新 profile 建成之前，老 profile 必须照常服务。"""

        with sqlite_session() as db:
            seed(db)
            old = ai_indexing.create_profile(db, model_name="old", model_fingerprint="f1")
            ai_indexing.activate_profile(db, old.id)
            new = ai_indexing.create_profile(db, model_name="new", model_fingerprint="f2")
            embedder, _ = counting_embedder()

            outcome = ai_indexing.rebuild_profile(db, new, embedder=embedder)
            self.assertEqual(outcome.total_chunks, len(CHUNK_IDS))
            self.assertEqual(
                db.get(SourceDocumentVersion, VERSION_ID).status,
                "ready",
                "重建非 active profile 时不得改动版本状态，否则老 profile 立刻不可用",
            )


class ProcessIndexTests(unittest.TestCase):
    def test_success_moves_the_version_to_indexing_then_ready(self) -> None:
        with sqlite_session() as db:
            seed(db, status="ready")
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            ai_indexing.activate_profile(db, profile.id)
            embedder, _ = counting_embedder()

            original = ai_indexing.index_version
            seen_status: list[str] = []

            def spy(db_, version_id, **kwargs):
                seen_status.append(db_.get(SourceDocumentVersion, version_id).status)
                kwargs.pop("embedder", None)
                return original(db_, version_id, embedder=embedder, **kwargs)

            ai_indexing.index_version = spy  # type: ignore[assignment]
            try:
                outcome = ai_indexing.process_index(db, FakeJob())
            finally:
                ai_indexing.index_version = original  # type: ignore[assignment]

            self.assertEqual(seen_status, ["indexing"], "写向量期间版本处于 indexing")
            self.assertEqual(db.get(SourceDocumentVersion, VERSION_ID).status, "ready")
            self.assertEqual(outcome.status, "succeeded")
            self.assertEqual(outcome.completed_units, len(CHUNK_IDS))

    def test_missing_profile_is_reported_with_a_code(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(UploadValidationError) as ctx:
                ai_indexing.process_index(db, FakeJob())
            self.assertEqual(ctx.exception.code, "EMBEDDING_PROFILE_MISSING")

    def test_missing_version_is_reported_with_a_code(self) -> None:
        with sqlite_session() as db:
            seed(db)
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            ai_indexing.activate_profile(db, profile.id)
            with self.assertRaises(UploadValidationError) as ctx:
                ai_indexing.process_index(db, FakeJob(target_id=999))
            self.assertEqual(ctx.exception.code, "SOURCE_VERSION_NOT_FOUND")

    def test_failure_lands_on_the_version_row_with_the_embedding_code(self) -> None:
        """失败必须在版本行上留下**能看懂的**错误码，而不是 AI_JOB_UNEXPECTED。"""

        with sqlite_session() as db:
            seed(db, status="ready")
            profile = ai_indexing.create_profile(db, model_name="m", model_fingerprint="f")
            ai_indexing.activate_profile(db, profile.id)
            bad, _ = counting_embedder(dimension=EMBEDDING_DIMENSION - 1)

            original = ai_indexing.index_version

            def use_bad(db_, version_id, **kwargs):
                kwargs.pop("embedder", None)
                return original(db_, version_id, embedder=bad, **kwargs)

            ai_indexing.index_version = use_bad  # type: ignore[assignment]
            try:
                with self.assertRaises(UploadValidationError) as ctx:
                    ai_indexing.process_index(db, FakeJob())
            finally:
                ai_indexing.index_version = original  # type: ignore[assignment]

            self.assertEqual(ctx.exception.code, EMBEDDING_DIMENSION_MISMATCH)
            version = db.get(SourceDocumentVersion, VERSION_ID)
            self.assertEqual(version.status, "failed")
            self.assertEqual(version.error_code, EMBEDDING_DIMENSION_MISMATCH)
            self.assertNotEqual(version.status, "ready", "半成品绝不 ready")

    def test_template_rendering_uses_the_profile_template(self) -> None:
        with sqlite_session() as db:
            seed(db)
            profile = ai_indexing.create_profile(
                db, model_name="m", model_fingerprint="f",
                document_template="标题：{text}",
            )
            embedder, calls = counting_embedder()
            ai_indexing.index_version(db, VERSION_ID, profile=profile, embedder=embedder)
            self.assertTrue(calls[1].startswith("标题："), f"模板没生效：{calls[1]!r}")

    def test_rendering_rejects_a_template_without_the_placeholder(self) -> None:
        with self.assertRaises(ValueError):
            ai_indexing.render_template("没有占位符", "正文")

    def test_full_production_path_with_a_faked_transport(self) -> None:
        """把传输层换成假的，其余全走真实代码：闸门 -> 探针 -> 批处理 -> 状态跃迁。

        这一条与上面那些"注入 embedder"的用例互补：它们精确数调用次数（快），
        这一条证明**生产代码路径**本身是通的（真 settings、真 require_available、
        真响应校验）。
        """

        sent: list[dict] = []

        def fake_post(url: str, payload: dict, timeout: float) -> dict:
            sent.append(payload)
            count = len(payload["input"])
            return {
                "object": "list",
                "data": [
                    {"index": index, "embedding": [0.25] * EMBEDDING_DIMENSION}
                    for index in range(count)
                ],
            }

        with sqlite_session() as db:
            seed(db, status="ready")
            with (
                patch.object(settings, "AI_EMBEDDING_ENABLED", True),
                patch.object(settings, "EMBEDDING_BASE_URL", "http://fake.invalid/v1"),
                patch.object(settings, "EMBEDDING_BATCH_SIZE", 2),
                patch.object(ai_embedding, "_post_once", fake_post),
            ):
                profile = ai_indexing.create_profile(
                    db, model_name="Qwen3-Embedding-4B-f16.gguf", model_fingerprint="fp"
                )
                ai_indexing.activate_profile(db, profile.id)
                outcome = ai_indexing.process_index(db, FakeJob())

            self.assertEqual(outcome.status, "succeeded")
            self.assertEqual(db.get(SourceDocumentVersion, VERSION_ID).status, "ready")
            self.assertEqual(db.query(ChunkEmbedding).count(), len(CHUNK_IDS))
            self.assertEqual(len(sent[0]["input"]), 1, "第一次请求是探针（单条）")
            self.assertEqual([len(item["input"]) for item in sent[1:]], [2, 1], "按 batch_size 切分")


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
