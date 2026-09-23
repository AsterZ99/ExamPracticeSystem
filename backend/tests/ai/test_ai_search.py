"""P2：检索服务的范围限定、排序与降级（`AiMcpIntegration.md` §7、§8.1；AC-AI-11、AC-AI-12）。

这一文件跑在 **SQLite 内存库**上，所以：

- 覆盖的是「范围怎么算、关键词怎么排、快照怎么做交集、降级怎么报」这些**逻辑**；
- 语义腿在 SQLite 上没有 pgvector 算子，因此会走降级分支 —— 这本身就是要验的行为之一
  （宁可降级并说明原因，也不能假造一个相似度）。真实的语义/混合检索由
  `test_ai_search_live.py` 在真 PostgreSQL 上验。

数据是手工造的：两套资料分属两个题库，用来夹住"跨题库泄露"这一类问题。
"""

from __future__ import annotations

import unittest

from app.models.bank_source_version import BankSourceVersion
from app.models.embedding import ChunkEmbedding, EmbeddingProfile
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services import ai_search
from app.services.ai_embedding import EMBEDDING_DISABLED, EmbeddingError
from sqlalchemy.orm import Session

from .fixtures import sqlite_session

BANK_A = 1
BANK_B = 2


def seed(db: Session) -> None:
    """两个题库各绑一份资料；A 的版本 11 里三条 chunk，B 的版本 22 里一条。"""

    db.add(SourceDocument(id=1, title="高中物理错题集"))
    db.add(
        SourceDocumentVersion(
            id=11, document_id=1, version_number=1, original_filename="a.pdf",
            storage_key="k11", sha256="h11", mime_type="application/pdf", byte_size=1,
            status="ready",
        )
    )
    db.add(SourceDocument(id=2, title="另一个题库的资料"))
    db.add(
        SourceDocumentVersion(
            id=22, document_id=2, version_number=1, original_filename="b.pdf",
            storage_key="k22", sha256="h22", mime_type="application/pdf", byte_size=1,
            status="ready",
        )
    )
    db.add(BankSourceVersion(bank_id=BANK_A, source_version_id=11, is_active=True, priority=0))
    db.add(BankSourceVersion(bank_id=BANK_B, source_version_id=22, is_active=True, priority=0))

    rows = [
        (101, 11, 0, "第 3 题 关于牛顿第二定律的常见错法：把合力当成某一个力。"),
        (102, 11, 1, "第 4 题 电场强度与电势的关系。"),
        (103, 11, 2, "牛顿第二定律 F=ma 只适用于惯性参考系。"),
        (201, 22, 0, "牛顿第二定律 —— 这是另一个题库的资料。"),
    ]
    for chunk_id, version_id, ordinal, content in rows:
        db.add(
            SourceChunk(
                id=chunk_id, source_version_id=version_id, ordinal=ordinal,
                content=content, content_hash=f"c{chunk_id}",
                locator={"page": ordinal + 1}, char_count=len(content),
            )
        )
    db.commit()


def make_profile(db: Session, *, profile_id: int = 1, active: bool = True) -> EmbeddingProfile:
    profile = EmbeddingProfile(
        id=profile_id, provider="llama.cpp", model_name="probe",
        model_fingerprint=f"fp{profile_id}", dimension=2560, distance_metric="cosine",
        query_template="{text}", document_template="{text}", is_active=active,
    )
    db.add(profile)
    db.commit()
    return profile


class QueryTermTests(unittest.TestCase):
    def test_terms_are_split_deduped_and_capped(self) -> None:
        self.assertEqual(ai_search.query_terms("  牛顿   第二定律  "), ["牛顿", "第二定律"])
        self.assertEqual(ai_search.query_terms("牛顿 牛顿"), ["牛顿"])
        terms = ai_search.query_terms(" ".join(f"w{i}" for i in range(30)))
        self.assertEqual(len(terms), ai_search.MAX_QUERY_TERMS)

    def test_punctuation_only_terms_are_dropped(self) -> None:
        self.assertEqual(ai_search.query_terms("... ？？？"), [])

    def test_cjk_without_spaces_becomes_one_phrase_term(self) -> None:
        """中文没有词边界：整句成为一个词，退化成整句子串匹配（§7.1 的定位）。"""

        self.assertEqual(ai_search.query_terms("牛顿第二定律"), ["牛顿第二定律"])


class LikeEscapeTests(unittest.TestCase):
    def test_wildcards_are_escaped(self) -> None:
        self.assertEqual(ai_search.like_pattern("100%"), "%100\\%%")
        self.assertEqual(ai_search.like_pattern("a_b"), "%a\\_b%")
        self.assertEqual(ai_search.like_pattern("c\\d"), "%c\\\\d%")


class ExcerptTests(unittest.TestCase):
    def test_short_content_is_returned_whole(self) -> None:
        self.assertEqual(ai_search.build_excerpt("很短", ["短"]), "很短")

    def test_long_content_is_bounded(self) -> None:
        content = "甲" * 2000
        excerpt = ai_search.build_excerpt(content, ["甲"])
        self.assertLessEqual(len(excerpt), ai_search.MAX_EXCERPT_CHARS + 2)

    def test_window_moves_towards_the_match(self) -> None:
        content = ("前" * 900) + "命中的词" + ("后" * 900)
        excerpt = ai_search.build_excerpt(content, ["命中的词"])
        self.assertIn("命中的词", excerpt)
        self.assertTrue(excerpt.startswith("…"), "前面确实被截掉了")

    def test_window_never_exceeds_the_hard_cap_even_if_asked_to(self) -> None:
        excerpt = ai_search.build_excerpt("甲" * 5000, [], max_chars=10**6)
        self.assertLessEqual(len(excerpt), ai_search.MAX_EXCERPT_CHARS + 2)


class RankFusionTests(unittest.TestCase):
    def test_agreement_between_legs_wins(self) -> None:
        """两条腿都排前面的，要赢过只在一条腿上排第一的。"""

        fused = ai_search.reciprocal_rank_fusion(
            {"keyword": [1, 2, 3], "semantic": [2, 4, 1]}, k=60
        )
        self.assertEqual(fused[0][0], 2, "在两条腿上都很靠前的应排第一")

    def test_single_leg_reduces_to_its_own_rank(self) -> None:
        fused = dict(ai_search.reciprocal_rank_fusion({"keyword": [7, 8]}, k=60))
        self.assertGreater(fused[7], fused[8])
        self.assertAlmostEqual(fused[7], 1 / 61)

    def test_ties_are_broken_by_chunk_id_for_determinism(self) -> None:
        left = ai_search.reciprocal_rank_fusion({"keyword": [5, 9]})
        right = ai_search.reciprocal_rank_fusion({"keyword": [9, 5]})
        self.assertEqual([item[0] for item in left], [5, 9])
        self.assertEqual([item[0] for item in right], [9, 5])
        # 分数相同（对称输入）时按 ID 升序
        symmetric = ai_search.reciprocal_rank_fusion({"keyword": [9], "semantic": [5]})
        self.assertEqual([item[0] for item in symmetric], [5, 9])


class ScopeTests(unittest.TestCase):
    def test_scope_covers_only_the_banks_own_versions(self) -> None:
        with sqlite_session() as db:
            seed(db)
            scope = ai_search.resolve_scope(db, bank_id=BANK_A)
            self.assertEqual(scope.source_version_ids, (11,))

    def test_snapshot_is_intersected_never_widened(self) -> None:
        with sqlite_session() as db:
            seed(db)
            scope = ai_search.resolve_scope(
                db, bank_id=BANK_A, snapshot_version_ids=[11, 999]
            )
            self.assertEqual(scope.source_version_ids, (11,))
            self.assertEqual(scope.excluded_version_ids, (999,))

    def test_snapshot_from_another_bank_is_rejected(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ai_search.SourceUnavailable) as ctx:
                ai_search.resolve_scope(db, bank_id=BANK_A, snapshot_version_ids=[22])
            self.assertEqual(ctx.exception.code, ai_search.BANK_SOURCE_NOT_CONFIGURED)
            self.assertEqual(ctx.exception.status, ai_search.SOURCE_READY)

    def test_newly_bound_version_never_enters_an_old_snapshot(self) -> None:
        """§8.3：后来绑定的资料不能扩大旧运行的资料范围。"""

        with sqlite_session() as db:
            seed(db)
            db.add(
                SourceDocumentVersion(
                    id=33, document_id=1, version_number=2, original_filename="c.pdf",
                    storage_key="k33", sha256="h33", mime_type="application/pdf",
                    byte_size=1, status="ready",
                )
            )
            db.add(BankSourceVersion(bank_id=BANK_A, source_version_id=33, is_active=True, priority=1))
            db.commit()
            scope = ai_search.resolve_scope(db, bank_id=BANK_A, snapshot_version_ids=[11])
            self.assertEqual(scope.source_version_ids, (11,), "新绑的 33 不该进来")
            widened = ai_search.resolve_scope(db, bank_id=BANK_A)
            self.assertEqual(widened.source_version_ids, (11, 33), "新运行才看得到")


class BankSourceStateTests(unittest.TestCase):
    def test_no_binding_is_none(self) -> None:
        with sqlite_session() as db:
            seed(db)
            state = ai_search.bank_source_state(db, 99)
            self.assertEqual(state.status, ai_search.SOURCE_NONE)
            self.assertEqual(state.source_count, 0)

    def test_ready_requires_a_finished_version(self) -> None:
        with sqlite_session() as db:
            seed(db)
            self.assertEqual(ai_search.bank_source_state(db, BANK_A).status, ai_search.SOURCE_READY)

    def test_pending_version_reports_processing(self) -> None:
        with sqlite_session() as db:
            seed(db)
            db.get(SourceDocumentVersion, 11).status = "indexing"
            db.commit()
            state = ai_search.bank_source_state(db, BANK_A)
            self.assertEqual(state.status, ai_search.SOURCE_PROCESSING)
            self.assertEqual(state.retrievable_version_ids, ())

    def test_all_failed_reports_failed(self) -> None:
        with sqlite_session() as db:
            seed(db)
            db.get(SourceDocumentVersion, 11).status = "failed"
            db.commit()
            self.assertEqual(ai_search.bank_source_state(db, BANK_A).status, ai_search.SOURCE_FAILED)

    def test_ready_text_without_vectors_is_stale_when_a_profile_is_given(self) -> None:
        """抽取完成但当前 profile 下没有向量 -> stale，而不是 ready（§8.1）。"""

        with sqlite_session() as db:
            seed(db)
            profile = make_profile(db)
            self.assertEqual(
                ai_search.bank_source_state(db, BANK_A).status, ai_search.SOURCE_READY
            )
            state = ai_search.bank_source_state(db, BANK_A, profile_id=profile.id)
            self.assertEqual(state.status, ai_search.SOURCE_STALE)

    def test_full_coverage_means_ready(self) -> None:
        """Q57/AUD-AI-07：版本的**每一条** chunk 都有向量，才算可检索。"""

        with sqlite_session() as db:
            seed(db)
            profile = make_profile(db)
            for offset, chunk_id in enumerate((101, 102, 103)):
                db.add(
                    ChunkEmbedding(
                        id=1000 + offset, chunk_id=chunk_id, profile_id=profile.id,
                        text_hash="t", embedding=[0.5] * 2560,
                    )
                )
            db.commit()
            state = ai_search.bank_source_state(db, BANK_A, profile_id=profile.id)
            self.assertEqual(state.status, ai_search.SOURCE_READY)
            self.assertEqual(state.ready_source_count, 1)
            self.assertEqual(state.retrievable_version_ids, (11,))

    def test_partial_coverage_is_stale_and_narrows_the_scope(self) -> None:
        """Q57/AUD-AI-07：三条 chunk 只索引了一条 ⇒ 不能用"有任何一条向量"代表 ready。

        旧实现问的是"这批版本里有没有**任何**一条向量"，于是这种版本被报成 `ready`，
        而检索会静默少三分之二的证据。现在它进不了可检索集合，状态是 `stale`（等待重建），
        并且**明确指出**缺覆盖 —— 而不是给一个看起来正常的空结果。
        """

        with sqlite_session() as db:
            seed(db)
            profile = make_profile(db)
            db.add(
                ChunkEmbedding(
                    id=1, chunk_id=101, profile_id=profile.id, text_hash="t",
                    embedding=[0.5] * 2560,
                )
            )
            db.commit()

            state = ai_search.bank_source_state(db, BANK_A, profile_id=profile.id)
            self.assertEqual(state.status, ai_search.SOURCE_STALE)
            self.assertEqual(state.retrievable_version_ids, ())
            self.assertEqual(state.unavailable_version_ids, (11,))
            self.assertEqual(state.ready_source_count, 0)
            self.assertIn("没有完整的向量覆盖", state.message)

            with self.assertRaises(ai_search.SourceUnavailable) as ctx:
                ai_search.resolve_scope(db, bank_id=BANK_A, profile_id=profile.id)
            self.assertEqual(ctx.exception.status, ai_search.SOURCE_STALE)

    def test_a_fully_covered_version_survives_a_partly_covered_neighbour(self) -> None:
        """一份资料缺向量时只排除那一份，不是整库瘫掉 —— 覆盖判定是**逐版本**的。"""

        with sqlite_session() as db:
            seed(db)
            profile = make_profile(db)
            db.add(
                SourceDocumentVersion(
                    id=33, document_id=1, version_number=2, original_filename="c.pdf",
                    storage_key="k33", sha256="h33", mime_type="application/pdf",
                    byte_size=1, status="ready",
                )
            )
            db.flush()
            db.add(
                SourceChunk(
                    id=104, source_version_id=33, ordinal=0, content="另一份资料",
                    content_hash="c104", locator={"page": 1}, char_count=5,
                )
            )
            db.flush()
            db.add(
                BankSourceVersion(bank_id=BANK_A, source_version_id=33, is_active=True, priority=1)
            )
            # 版本 11 的三条 chunk 全有向量；版本 33 一条都没有。
            for offset, chunk_id in enumerate((101, 102, 103)):
                db.add(
                    ChunkEmbedding(
                        id=2000 + offset, chunk_id=chunk_id, profile_id=profile.id,
                        text_hash="t", embedding=[0.5] * 2560,
                    )
                )
            db.commit()

            state = ai_search.bank_source_state(db, BANK_A, profile_id=profile.id)
            self.assertEqual(state.status, ai_search.SOURCE_STALE, "有一个版本不完整，整体就是 stale")
            self.assertEqual(state.retrievable_version_ids, (11,), "只保留覆盖完整的那一份")
            self.assertEqual(state.unavailable_version_ids, (33,))
            scope = ai_search.resolve_scope(db, bank_id=BANK_A, profile_id=profile.id)
            self.assertEqual(scope.source_version_ids, (11,), "缺向量的版本不进检索范围")

    def test_a_version_without_chunks_is_not_covered(self) -> None:
        """空版本不算覆盖完整："抽不出正文"不等于"每条 chunk 都覆盖了"。"""

        with sqlite_session() as db:
            seed(db)
            profile = make_profile(db)
            db.query(SourceChunk).filter(SourceChunk.source_version_id == 11).delete()
            db.commit()
            state = ai_search.bank_source_state(db, BANK_A, profile_id=profile.id)
            self.assertEqual(state.status, ai_search.SOURCE_STALE)
            self.assertEqual(state.retrievable_version_ids, ())


class KeywordSearchTests(unittest.TestCase):
    def test_only_the_banks_own_chunks_come_back(self) -> None:
        with sqlite_session() as db:
            seed(db)
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="牛顿第二定律", mode="keyword"
            )
            chunk_ids = [hit.chunk_id for hit in outcome.results]
            self.assertEqual(sorted(chunk_ids), [101, 103])
            self.assertNotIn(201, chunk_ids, "另一个题库的资料绝不能出现")
            self.assertFalse(outcome.degraded)

    def test_more_terms_hit_ranks_higher(self) -> None:
        with sqlite_session() as db:
            seed(db)
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="牛顿 F=ma", mode="keyword"
            )
            self.assertEqual(outcome.results[0].chunk_id, 103, "命中两个词的应排第一")
            self.assertAlmostEqual(outcome.results[0].keyword_score, 1.0)

    def test_default_and_max_limit(self) -> None:
        with sqlite_session() as db:
            seed(db)
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="题", mode="keyword", limit=10_000
            )
            self.assertLessEqual(len(outcome.results), ai_search.MAX_LIMIT)

    def test_result_carries_everything_the_spec_lists(self) -> None:
        with sqlite_session() as db:
            seed(db)
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="牛顿第二定律", mode="keyword"
            )
            hit = outcome.results[0]
            payload = hit.as_dict()
            for field in (
                "document_id", "source_version_id", "title", "chunk_id", "locator",
                "excerpt", "keyword_score", "semantic_score", "score", "rank",
                "degraded", "degraded_reason",
            ):
                self.assertIn(field, payload, f"§7.2 要求每项都带 {field}")
            self.assertEqual(hit.document_id, 1)
            self.assertEqual(hit.title, "高中物理错题集")
            self.assertEqual(hit.locator, {"page": 1})

    def test_wildcard_query_cannot_widen_the_search(self) -> None:
        with sqlite_session() as db:
            seed(db)
            outcome = ai_search.search_bank_sources(db, bank_id=BANK_A, query="100%", mode="keyword")
            self.assertEqual(outcome.results, [], "转义后的 %% 不该匹配任何东西")

    def test_empty_query_is_rejected(self) -> None:
        with sqlite_session() as db:
            seed(db)
            for bad in ("", "   ", "！！！", "..."):
                with self.subTest(query=bad):
                    with self.assertRaises(ValueError):
                        ai_search.search_bank_sources(db, bank_id=BANK_A, query=bad, mode="keyword")

    def test_unavailable_source_raises_instead_of_returning_nothing(self) -> None:
        """§8.3：不能用空结果冒充"查过了，没有证据"。"""

        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ai_search.SourceUnavailable) as ctx:
                ai_search.search_bank_sources(db, bank_id=99, query="牛顿", mode="keyword")
            self.assertEqual(ctx.exception.code, ai_search.BANK_SOURCE_NOT_CONFIGURED)
            self.assertEqual(ctx.exception.status, ai_search.SOURCE_NONE)

    def test_unknown_mode_is_rejected(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(ValueError):
                ai_search.search_bank_sources(db, bank_id=BANK_A, query="牛顿", mode="fuzzy")


class DegradationTests(unittest.TestCase):
    """AC-AI-12：Embedding 不可用时 keyword 可用并返回 `degraded=true`。"""

    def test_hybrid_degrades_to_keyword_with_a_reason(self) -> None:
        with sqlite_session() as db:
            seed(db)
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="牛顿第二定律", mode="hybrid"
            )
            self.assertTrue(outcome.degraded)
            self.assertEqual(outcome.mode, "keyword")
            self.assertEqual(outcome.requested_mode, "hybrid")
            self.assertEqual(outcome.degraded_reason, ai_search.VECTOR_SEARCH_UNSUPPORTED)
            self.assertTrue(outcome.results, "降级后仍然要能搜到东西")
            self.assertTrue(all(hit.degraded for hit in outcome.results))

    def test_keyword_mode_is_never_degraded(self) -> None:
        with sqlite_session() as db:
            seed(db)
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="牛顿第二定律", mode="keyword"
            )
            self.assertFalse(outcome.degraded)
            self.assertIsNone(outcome.degraded_reason)

    def test_semantic_mode_refuses_to_silently_degrade(self) -> None:
        with sqlite_session() as db:
            seed(db)
            with self.assertRaises(EmbeddingError) as ctx:
                ai_search.search_bank_sources(db, bank_id=BANK_A, query="牛顿", mode="semantic")
            self.assertEqual(ctx.exception.code, ai_search.VECTOR_SEARCH_UNSUPPORTED)

    def test_embedding_error_degrades_hybrid_and_is_propagated_for_semantic(self) -> None:
        """Embedding 服务本身报错时：hybrid 降级，semantic 原样上抛。"""

        with sqlite_session() as db:
            seed(db)
            profile = make_profile(db)
            # 必须先有**完整**向量覆盖，否则版本是 stale，检索在算范围时就会止步（见下一个用例）。
            # 只补 101 是 Q57 之前的口径；现在版本 11 有三条 chunk，缺一条就不可检索。
            for offset, chunk_id in enumerate((101, 102, 103)):
                db.add(
                    ChunkEmbedding(
                        id=1000 + offset, chunk_id=chunk_id, profile_id=profile.id,
                        text_hash="t", embedding=[0.5] * 2560,
                    )
                )
            db.commit()

            def broken(_query: str):
                raise EmbeddingError(EMBEDDING_DISABLED, "关了")

            # 先绕过 SQLite 的方言检查，才能走到"抽取查询向量"那一步。
            original = ai_search.supports_vector_search
            ai_search.supports_vector_search = lambda _db: True  # type: ignore[assignment]
            try:
                hybrid = ai_search.search_bank_sources(
                    db, bank_id=BANK_A, query="牛顿", mode="hybrid", embedder=broken
                )
                self.assertTrue(hybrid.degraded)
                self.assertEqual(hybrid.degraded_reason, EMBEDDING_DISABLED)
                with self.assertRaises(EmbeddingError) as ctx:
                    ai_search.search_bank_sources(
                        db, bank_id=BANK_A, query="牛顿", mode="semantic", embedder=broken
                    )
                self.assertEqual(ctx.exception.code, EMBEDDING_DISABLED)
            finally:
                ai_search.supports_vector_search = original  # type: ignore[assignment]

    def test_stale_source_raises_with_its_status_instead_of_keyword_only_results(self) -> None:
        """有原文但当前 profile 下没有向量 = `stale`：**依赖向量的模式**报处理状态，关键词照常。

        容易写成"向量没了就把 hybrid 降级成关键词接着用"，但 hybrid 是默认模式，
        它的结果会被当作原文依据，而 `stale` 的正确定位是"等待重建"（§8.1）。
        所以这里刻意不对称：

        - `keyword` 与 Embedding 无关，profile 坏了也不影响它 —— 它照常工作；
        - `hybrid` / `semantic` 尊重 profile 状态，`stale` 时抛 `SourceUnavailable`
          并把 `status='stale'` 带出去，让调用方知道要做的是重建而不是换模式。

        想要纯文本结果的调用方应当**显式**说 `mode="keyword"`，而不是让默认模式
        悄悄降级 —— 那样它就分不清"这是语义结果"还是"这是降级后的关键词结果"。
        """

        with sqlite_session() as db:
            seed(db)
            make_profile(db)  # 有 active profile，但一条向量都没有

            outcome = ai_search.search_bank_sources(db, bank_id=BANK_A, query="牛顿", mode="keyword")
            self.assertTrue(outcome.results, "关键词模式不该被 profile 状态牵连")

            for mode in ("hybrid", "semantic"):
                with self.subTest(mode=mode):
                    with self.assertRaises(ai_search.SourceUnavailable) as ctx:
                        ai_search.search_bank_sources(db, bank_id=BANK_A, query="牛顿", mode=mode)
                    self.assertEqual(ctx.exception.status, ai_search.SOURCE_STALE)

    def test_injected_query_vector_skips_the_model_entirely(self) -> None:
        """给了查询向量就不该再碰外部模型 —— 检索逻辑要能独立验证。"""

        with sqlite_session() as db:
            seed(db)
            make_profile(db)
            called: list[str] = []

            def never(_query: str):
                called.append(_query)
                raise AssertionError("给了 query_vector 还去调模型了")

            original = ai_search.supports_vector_search
            ai_search.supports_vector_search = lambda _db: True  # type: ignore[assignment]
            try:
                # 语义腿在这里会因为 SQLite 没有 `<=>` 而失败，但模型不该被调用。
                with self.assertRaises(Exception):
                    ai_search.search_bank_sources(
                        db, bank_id=BANK_A, query="牛顿", mode="semantic",
                        query_vector=[0.5] * 2560, embedder=never,
                    )
                self.assertEqual(called, [])
            finally:
                ai_search.supports_vector_search = original  # type: ignore[assignment]


class TimingTests(unittest.TestCase):
    def test_database_and_embedding_time_are_reported_separately(self) -> None:
        """§7.3：`embedding_ms` 与 `search_ms` 必须分开记录。"""

        with sqlite_session() as db:
            seed(db)
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="牛顿第二定律", mode="keyword"
            )
            self.assertEqual(outcome.embedding_ms, 0.0, "没走语义腿就不该有 embedding 耗时")
            self.assertGreaterEqual(outcome.search_ms, 0.0)
            self.assertGreaterEqual(outcome.total_ms, outcome.search_ms)
            payload = outcome.as_dict()
            for field in ("embedding_ms", "search_ms", "total_ms"):
                self.assertIn(field, payload)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
