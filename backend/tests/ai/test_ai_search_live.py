"""P2：向量检索与迁移 033 在**真 PostgreSQL + pgvector** 上的语义。

为什么这些用例不能放 SQLite 车道：

- `<=>` 是 pgvector 的算子，SQLite 上根本不存在，语义腿在那边一律降级（测不到东西）；
- HNSW 索引、`halfvec(2560)` 的维度约束、部分唯一索引、`ON DELETE CASCADE` ——
  全是 PostgreSQL 的行为，换到 SQLite 上验等于验了个别的数据库；
- 余弦距离的真实数值只有在真库上才算得出来。

默认**跳过**；设置 `AI_TEST_DATABASE_URL`（`bash scripts/ai_test_env.sh url` 的输出）
后才执行。目标库身份由 `tests/ai/guard.py` 在建立连接前校验（AC-AI-03）。
"""

from __future__ import annotations

import os
import unittest

from sqlalchemy import NullPool, create_engine, text
from sqlalchemy.orm import Session

from app.models.bank_source_version import BankSourceVersion
from app.models.embedding import EMBEDDING_DIMENSION, ChunkEmbedding, EmbeddingProfile
from app.models.question_bank import QuestionBank
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.services import ai_indexing, ai_search
from app.services.upload_limits import UploadValidationError

from .guard import AI_TEST_DATABASE_URL_ENV, require_ai_test_target

SKIP_REASON = (
    f"设置 {AI_TEST_DATABASE_URL_ENV}（bash scripts/ai_test_env.sh url 的输出）后才会跑真库用例"
)

BANK_A = 9001
BANK_B = 9002

#: 迁移 033 建出的两张表。
_EMBEDDING_TABLES = ("embedding_profiles", "chunk_embeddings")

#: 写在 `pg_constraint` 里的约束。
_EMBEDDING_CONSTRAINTS = (
    "uq_chunk_embeddings_chunk_profile",
    "ck_embedding_profiles_dimension_positive",
    "ck_embedding_profiles_distance_metric",
)

#: 「至多一个 active profile」是**唯一索引**而不是约束（`create_index(unique=True)`），
#: 所以它出现在 `pg_indexes` 里，`pg_constraint` 里找不到 —— 查错表就会得到
#: 一个看着像漏建的假红灯。
_EMBEDDING_INDEXES = (
    "uq_embedding_profiles_single_active",
    "ix_chunk_embeddings_hnsw",
    "ix_chunk_embeddings_profile",
    "ix_embedding_profiles_created_at",
)


def unit_vector(hot: int, *, length: int = EMBEDDING_DIMENSION) -> list[float]:
    """第 `hot` 维为 1、其余为 0 的单位向量。

    用它算余弦相似度是解析解：两个只在第 `hot` 维上重合的向量，相似度为 0；
    完全相同的向量相似度为 1。所以"排名对不对"可以精确断言，不依赖浮点运气。
    """

    vector = [0.0] * length
    vector[hot % length] = 1.0
    return vector


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class RealVectorBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        require_ai_test_target()
        cls.engine = create_engine(os.environ[AI_TEST_DATABASE_URL_ENV], poolclass=NullPool)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        self._clean()

    def tearDown(self) -> None:
        self._clean()

    def _clean(self) -> None:
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM chunk_embeddings"))
            connection.execute(text("DELETE FROM embedding_profiles"))
            connection.execute(
                text("DELETE FROM bank_source_versions WHERE bank_id IN (:a, :b)"),
                {"a": BANK_A, "b": BANK_B},
            )
            connection.execute(
                text("DELETE FROM source_chunks WHERE source_version_id >= 90000")
            )
            connection.execute(
                text("DELETE FROM source_document_versions WHERE id >= 90000")
            )
            connection.execute(text("DELETE FROM source_documents WHERE id >= 90000"))
            # bank_source_versions.bank_id 有外键指向 question_banks，所以题库行必须先建、
            # 也必须最后删（顺序反了会被外键拦下）。
            connection.execute(
                text("DELETE FROM question_banks WHERE id IN (:a, :b)"),
                {"a": BANK_A, "b": BANK_B},
            )

    def _ensure_banks(self, db: Session) -> None:
        for bank_id, name in ((BANK_A, "P2 向量检索测试题库"), (BANK_B, "P2 隔离测试题库")):
            if db.get(QuestionBank, bank_id) is None:
                db.add(QuestionBank(id=bank_id, name=name, sort_order=0, is_default=False))
        db.commit()

    def seed(self, db: Session, *, vectors: dict[int, int] | None = None) -> EmbeddingProfile:
        """BANK_A 绑版本 90011（三条 chunk），BANK_B 绑版本 90022（一条）。

        `vectors` 给出 chunk_id -> 单位向量热维；同时会建好 active profile。
        """

        self._ensure_banks(db)
        db.add(SourceDocument(id=90001, title="向量检索测试资料"))
        db.add(SourceDocument(id=90002, title="另一个题库的资料"))
        for document_id, version_id in ((90001, 90011), (90002, 90022)):
            db.add(
                SourceDocumentVersion(
                    id=version_id, document_id=document_id, version_number=1,
                    original_filename=f"{version_id}.pdf", storage_key=f"k{version_id}",
                    sha256=f"h{version_id}", mime_type="application/pdf", byte_size=1,
                    status="ready",
                )
            )
        # BankSourceVersion 与 SourceDocumentVersion 之间没有 ORM relationship，
        # 同一批发 flush 单元OfWork 排不出拓扑序，必须先落版本行再绑题库
        # （否则 PostgreSQL 先看到引用、报 fk_bank_source_versions_source_version_id）。
        db.flush()
        for document_id, version_id in ((90001, 90011), (90002, 90022)):
            db.add(
                BankSourceVersion(
                    bank_id=BANK_A if version_id == 90011 else BANK_B,
                    source_version_id=version_id, is_active=True, priority=0,
                )
            )
        rows = [
            (90101, 90011, 0, "牛顿第二定律的受力分析"),
            (90102, 90011, 1, "电场强度与电势关系"),
            (90103, 90011, 2, "动量守恒的适用条件"),
            (90201, 90022, 0, "牛顿第二定律 —— 另一个题库"),
        ]
        for chunk_id, version_id, ordinal, content in rows:
            db.add(
                SourceChunk(
                    id=chunk_id, source_version_id=version_id, ordinal=ordinal,
                    content=content, content_hash=f"c{chunk_id}",
                    locator={"page": ordinal + 1}, char_count=len(content),
                )
            )
        profile = EmbeddingProfile(
            provider="llama.cpp", model_name="Qwen3-Embedding-4B-f16.gguf",
            model_fingerprint="live-fp", dimension=EMBEDDING_DIMENSION,
            distance_metric="cosine", query_template="{text}", document_template="{text}",
            is_active=True,
        )
        db.add(profile)
        db.commit()

        for chunk_id, hot in (vectors or {}).items():
            db.add(
                ChunkEmbedding(
                    chunk_id=chunk_id, profile_id=profile.id, text_hash=f"t{chunk_id}",
                    embedding=unit_vector(hot),
                )
            )
        db.commit()
        return profile


class EmbeddingSchemaLiveTests(RealVectorBase):
    """迁移 033 的产物在真库上确实存在（模型与迁移漂移时的第一道红灯）。"""

    def _scalar(self, sql: str, **params: object) -> object:
        with self.engine.begin() as connection:
            return connection.execute(text(sql), params).scalar_one()

    def test_tables_exist(self) -> None:
        for table in _EMBEDDING_TABLES:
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
                )

    def test_embedding_column_is_halfvec_2560(self) -> None:
        """§5.5 要的是 `halfvec(2560)`；换成 `vector(2560)` 就建不出 HNSW。"""

        self.assertEqual(
            str(
                self._scalar(
                    "select udt_name from information_schema.columns "
                    "where table_name = 'chunk_embeddings' and column_name = 'embedding'"
                )
            ),
            "halfvec",
        )

    def test_hnsw_index_uses_the_cosine_operator_class(self) -> None:
        row = (
            self._scalar(
                "select indexdef from pg_indexes where indexname = 'ix_chunk_embeddings_hnsw'",
            )
        )
        definition = str(row)
        self.assertIn("hnsw", definition)
        self.assertIn("halfvec_cosine_ops", definition)

    def test_constraints_exist(self) -> None:
        for constraint in _EMBEDDING_CONSTRAINTS:
            with self.subTest(constraint=constraint):
                self.assertEqual(
                    int(
                        self._scalar(
                            "select count(*) from pg_constraint where conname = :name",
                            name=constraint,
                        )
                    ),
                    1,
                )

    def test_indexes_exist(self) -> None:
        for index in _EMBEDDING_INDEXES:
            with self.subTest(index=index):
                self.assertEqual(
                    int(
                        self._scalar(
                            "select count(*) from pg_indexes where indexname = :name",
                            name=index,
                        )
                    ),
                    1,
                )

    def test_database_is_at_the_migration_head(self) -> None:
        from pathlib import Path

        from alembic.config import Config
        from alembic.script import ScriptDirectory

        backend_root = Path(__file__).parents[2]
        config = Config(str(backend_root / "alembic.ini"))
        config.set_main_option("script_location", str(backend_root / "alembic"))
        head = ScriptDirectory.from_config(config).get_current_head()
        self.assertEqual(str(self._scalar("select version_num from alembic_version")), head)

    def test_column_rejects_a_vector_of_the_wrong_length(self) -> None:
        """§5.5「禁止截断或补零」在数据库层的兜底。"""

        with self.engine.begin() as connection:
            connection.execute(
                text("INSERT INTO source_documents (id, title) VALUES (90001, 'x') ON CONFLICT DO NOTHING")
            )
            connection.execute(
                text(
                    "INSERT INTO source_document_versions (id, document_id, version_number, "
                    "original_filename, storage_key, sha256, mime_type, byte_size, status) "
                    "VALUES (90011, 90001, 1, 'a.pdf', 'k90011', 'h90011', 'application/pdf', 1, 'ready') "
                    "ON CONFLICT DO NOTHING"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO source_chunks (id, source_version_id, ordinal, content, "
                    "content_hash, locator, char_count) VALUES "
                    "(90101, 90011, 0, 'x', 'c90101', '{}'::jsonb, 1) ON CONFLICT DO NOTHING"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO embedding_profiles (id, provider, model_name, model_fingerprint, "
                    "dimension, distance_metric, query_template, document_template, is_active) "
                    "VALUES (99001, 'llama.cpp', 'm', 'f', 2560, 'cosine', '{text}', '{text}', false) "
                    "ON CONFLICT DO NOTHING"
                )
            )
        with self.assertRaises(Exception) as ctx:
            with self.engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO chunk_embeddings (chunk_id, profile_id, text_hash, embedding) "
                        "VALUES (90101, 99001, 't', (select array_fill(0.5::real, array[2000])::halfvec))"
                    )
                )
        self.assertIn("2560 dimensions", str(ctx.exception))


class RealSemanticSearchTests(RealVectorBase):
    """AC-AI-11：keyword / semantic / hybrid 都只能返回题库绑定的版本。"""

    QUERY_VECTOR = unit_vector(0)

    def test_semantic_ranks_by_cosine_distance(self) -> None:
        with Session(self.engine) as db:
            # 90101 与查询向量完全一致（相似度 1），90102/90103 正交（相似度 0）。
            self.seed(db, vectors={90101: 0, 90102: 1, 90103: 2})
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="随便什么", mode="semantic",
                query_vector=self.QUERY_VECTOR,
            )
            self.assertFalse(outcome.degraded)
            self.assertEqual(outcome.mode, "semantic")
            self.assertEqual(outcome.results[0].chunk_id, 90101)
            self.assertAlmostEqual(outcome.results[0].semantic_score or 0.0, 1.0, places=3)
            self.assertLessEqual(len(outcome.results), ai_search.DEFAULT_LIMIT)

    def test_semantic_never_leaves_the_bank(self) -> None:
        with Session(self.engine) as db:
            # 90201 的向量与查询完全一致，但它属于 BANK_B，绝不能出现在 BANK_A 的结果里。
            # 90011 的三条 chunk 都给向量：Q57 之后版本必须**完整覆盖**才算可检索。
            self.seed(db, vectors={90101: 5, 90102: 1, 90103: 2, 90201: 0})
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="随便什么", mode="semantic",
                query_vector=self.QUERY_VECTOR,
            )
            chunk_ids = [hit.chunk_id for hit in outcome.results]
            self.assertNotIn(90201, chunk_ids)
            self.assertTrue(all(hit.source_version_id == 90011 for hit in outcome.results))

    def test_snapshot_intersection_holds_on_the_vector_leg_too(self) -> None:
        with Session(self.engine) as db:
            # 90011 必须被完整覆盖（三条 chunk 都要有向量），否则它进不了检索范围（Q57）。
            profile = self.seed(db, vectors={90101: 0, 90102: 1, 90103: 2})
            db.add(
                SourceDocumentVersion(
                    id=90012, document_id=90001, version_number=2, original_filename="b.pdf",
                    storage_key="k90012", sha256="h90012", mime_type="application/pdf",
                    byte_size=1, status="ready",
                )
            )
            # 版本行必须先落库，绑定与 chunk 才有东西可引用（同批 flush 排不出拓扑序）。
            db.flush()
            db.add(BankSourceVersion(bank_id=BANK_A, source_version_id=90012, is_active=True, priority=1))
            db.add(
                SourceChunk(
                    id=90104, source_version_id=90012, ordinal=0, content="新绑的资料",
                    content_hash="c90104", locator={"page": 1}, char_count=6,
                )
            )
            db.commit()
            db.add(
                ChunkEmbedding(
                    chunk_id=90104, profile_id=profile.id, text_hash="t90104",
                    embedding=unit_vector(0),
                )
            )
            db.commit()

            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="随便什么", mode="semantic",
                query_vector=self.QUERY_VECTOR, snapshot_version_ids=[90011],
            )
            self.assertEqual(outcome.scope_version_ids, (90011,))
            chunk_ids = [hit.chunk_id for hit in outcome.results]
            # 90101/90102 同属快照内的 90011 且都有向量，都该回来；
            # 快照外新绑的 90104（版本 90012）绝不能出现。
            self.assertIn(90101, chunk_ids)
            self.assertIn(90102, chunk_ids)
            self.assertNotIn(90104, chunk_ids, "新绑的 90104 不该进旧快照")
            self.assertTrue(
                all(hit.source_version_id == 90011 for hit in outcome.results),
                "结果里混进了快照之外的版本",
            )

    def test_hybrid_merges_both_legs(self) -> None:
        with Session(self.engine) as db:
            self.seed(db, vectors={90101: 0, 90102: 1, 90103: 2})
            # 关键词"动量"只命中 90103；语义上只有 90101 完全相关 —— 两条腿各有所长，
            # 融合后两条都应当在结果里。
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="动量", mode="hybrid",
                query_vector=self.QUERY_VECTOR,
            )
            self.assertFalse(outcome.degraded)
            self.assertEqual(outcome.mode, "hybrid")
            chunk_ids = {hit.chunk_id for hit in outcome.results}
            self.assertIn(90103, chunk_ids, "关键词腿的命中要保留")
            self.assertIn(90101, chunk_ids, "语义腿的命中要保留")
            self.assertIsNotNone(
                next(hit for hit in outcome.results if hit.chunk_id == 90101).semantic_score
            )

    def test_keyword_mode_also_stays_inside_the_bank_on_real_data(self) -> None:
        with Session(self.engine) as db:
            # 只补一条向量是有意的：keyword 模式不碰向量，覆盖不完整也照样能检索（Q57）。
            self.seed(db, vectors={90101: 0})
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="牛顿第二定律", mode="keyword"
            )
            self.assertEqual(
                [hit.chunk_id for hit in outcome.results], [90101],
                "90201 里也有同样的词，但它属于另一个题库",
            )

    def test_partly_indexed_version_is_refused_instead_of_silently_short(self) -> None:
        """Q57/AUD-AI-07：三条 chunk 只索引了一条 ⇒ 语义腿报 `stale`，不是"结果少一点"。

        旧实现把这种版本当成可用，于是检索返回的是一个**看起来正常**的结果集，
        只是少了三分之二的证据 —— 调用方没有任何办法察觉。
        """

        with Session(self.engine) as db:
            self.seed(db, vectors={90101: 0})  # 90102/90103 没有向量

            # 关键词模式本来就与向量无关，照常工作。
            keyword = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="电场", mode="keyword"
            )
            self.assertIn(90102, [hit.chunk_id for hit in keyword.results])

            with self.assertRaises(ai_search.SourceUnavailable) as ctx:
                ai_search.search_bank_sources(
                    db, bank_id=BANK_A, query="电场", mode="hybrid",
                    query_vector=self.QUERY_VECTOR,
                )
            self.assertEqual(ctx.exception.status, ai_search.SOURCE_STALE)
            self.assertEqual(
                ctx.exception.context["source_status"], ai_search.SOURCE_STALE
            )

    def test_one_complete_version_stays_retrievable_next_to_an_incomplete_one(self) -> None:
        """覆盖判定是**逐版本**的：BANK_A 再绑一个完整覆盖的版本，它仍然可检索。"""

        with Session(self.engine) as db:
            self.seed(db, vectors={90101: 0})  # 90011 覆盖不完整
            # 90002 上已经有版本 90022（version_number=1），所以这里必须是 2 ——
            # `uq_source_document_versions_number` 是 (document_id, version_number)。
            db.add(
                SourceDocumentVersion(
                    id=90013, document_id=90002, version_number=2, original_filename="c.pdf",
                    storage_key="k90013", sha256="h90013", mime_type="application/pdf",
                    byte_size=1, status="ready",
                )
            )
            db.flush()
            db.add(
                BankSourceVersion(bank_id=BANK_A, source_version_id=90013, is_active=True, priority=1)
            )
            db.add(
                SourceChunk(
                    id=90301, source_version_id=90013, ordinal=0, content="完整覆盖的资料",
                    content_hash="c90301", locator={"page": 1}, char_count=7,
                )
            )
            db.flush()
            profile = ai_search.active_profile(db)
            db.add(
                ChunkEmbedding(
                    chunk_id=90301, profile_id=profile.id, text_hash="t90301",
                    embedding=unit_vector(0),
                )
            )
            db.commit()

            scope = ai_search.resolve_scope(db, bank_id=BANK_A, profile_id=profile.id)
            self.assertEqual(scope.source_version_ids, (90013,), "只保留覆盖完整的那份")
            state = ai_search.bank_source_state(db, BANK_A, profile_id=profile.id)
            self.assertEqual(state.status, ai_search.SOURCE_STALE, "整体仍标 stale")
            self.assertEqual(state.unavailable_version_ids, (90011,))

    def test_planner_can_use_the_hnsw_index(self) -> None:
        """索引必须真的可用：强制不走顺序扫描时应当选中它。"""

        with Session(self.engine) as db:
            self.seed(db, vectors={90101: 0, 90102: 1, 90103: 2})
        with self.engine.begin() as connection:
            connection.execute(text("SET enable_seqscan = off"))
            plan = "\n".join(
                row[0]
                for row in connection.execute(
                    text(
                        "EXPLAIN (COSTS OFF) SELECT chunk_id FROM chunk_embeddings "
                        "ORDER BY embedding <=> (select embedding from chunk_embeddings "
                        "order by id limit 1) LIMIT 5"
                    )
                ).all()
            )
        self.assertIn("ix_chunk_embeddings_hnsw", plan, f"没走上 HNSW：\n{plan}")

    def test_embedding_ms_and_search_ms_are_recorded(self) -> None:
        with Session(self.engine) as db:
            # hybrid 会算范围，所以 90011 必须完整覆盖（Q57）。
            self.seed(db, vectors={90101: 0, 90102: 1, 90103: 2})
            outcome = ai_search.search_bank_sources(
                db, bank_id=BANK_A, query="牛顿", mode="hybrid",
                # 注入一个会记时的替身，验的是"两段时间分开上报"这件事本身。
                embedder=lambda _q: (self.QUERY_VECTOR, 12.5),
            )
            self.assertAlmostEqual(outcome.embedding_ms, 12.5, places=3)
            self.assertGreaterEqual(outcome.search_ms, 0.0)
            self.assertGreaterEqual(outcome.total_ms, outcome.search_ms)


class RealIndexingTests(RealVectorBase):
    """真库上的写入、幂等与原子切换。"""

    def test_end_to_end_write_read_and_switch(self) -> None:
        with Session(self.engine) as db:
            db.add(SourceDocument(id=90001, title="资料"))
            db.add(
                SourceDocumentVersion(
                    id=90011, document_id=90001, version_number=1, original_filename="a.pdf",
                    storage_key="k90011", sha256="h90011", mime_type="application/pdf",
                    byte_size=1, status="ready",
                )
            )
            # chunk 引用版本行，同批 flush 排不出拓扑序，先 flush 版本再插 chunk。
            db.flush()
            db.add(
                SourceChunk(
                    id=90101, source_version_id=90011, ordinal=0, content="牛顿第二定律",
                    content_hash="c90101", locator={"page": 1}, char_count=6,
                )
            )
            db.commit()

            calls: list[str] = []

            def embedder(text_: str):
                calls.append(text_)
                return [0.5] * EMBEDDING_DIMENSION, 3.0

            profile = ai_indexing.create_profile(
                db, model_name="Qwen3-Embedding-4B-f16.gguf", model_fingerprint="live"
            )
            first = ai_indexing.index_version(db, 90011, profile=profile, embedder=embedder)
            self.assertEqual((first.embedded, first.reused), (1, 0))

            # 真库往返：读回来的向量长度与写入一致（半精度会损失精度，长度不变）。
            with Session(self.engine) as other:
                row = other.query(ChunkEmbedding).filter(ChunkEmbedding.chunk_id == 90101).one()
                self.assertEqual(len(row.embedding), EMBEDDING_DIMENSION)
                self.assertAlmostEqual(row.embedding[0], 0.5, places=3)

            second = ai_indexing.index_version(db, 90011, profile=profile, embedder=embedder)
            self.assertEqual((second.embedded, second.reused), (0, 1), "幂等")

            # 原子切换在真库上：先清后设，两条语句一个事务。
            ai_indexing.activate_profile(db, profile.id)
            other_profile = ai_indexing.create_profile(
                db, model_name="m2", model_fingerprint="live2"
            )
            ai_indexing.activate_profile(db, other_profile.id)
            actives = [
                row.id for row in db.query(EmbeddingProfile).filter(EmbeddingProfile.is_active).all()
            ]
            self.assertEqual(actives, [other_profile.id])
            self.assertEqual(
                db.query(ChunkEmbedding).filter(ChunkEmbedding.profile_id == profile.id).count(),
                1,
                "旧 profile 的向量必须保留（AC-AI-13）",
            )

    def test_second_active_profile_is_refused_by_the_database(self) -> None:
        with Session(self.engine) as db:
            self.seed(db, vectors={})
            db.add(
                EmbeddingProfile(
                    provider="llama.cpp", model_name="dup", model_fingerprint="dup",
                    dimension=EMBEDDING_DIMENSION, distance_metric="cosine",
                    query_template="{text}", document_template="{text}", is_active=True,
                )
            )
            with self.assertRaises(Exception) as ctx:
                db.commit()
            self.assertIn("uq_embedding_profiles_single_active", str(ctx.exception))
            db.rollback()

    def test_process_index_on_real_transactions(self) -> None:
        with Session(self.engine) as db:
            self.seed(db, vectors={})
            profile = ai_search.active_profile(db)
            self.assertIsNotNone(profile)

            sent: list[str] = []

            def embedder(text_: str):
                sent.append(text_)
                return [0.25] * EMBEDDING_DIMENSION, 1.0

            original = ai_indexing.index_version

            def with_embedder(db_, version_id, **kwargs):
                kwargs.pop("embedder", None)
                return original(db_, version_id, embedder=embedder, **kwargs)

            ai_indexing.index_version = with_embedder  # type: ignore[assignment]
            try:
                job = type(
                    "Job", (), {"target_id": 90011, "total_units": 0, "completed_units": 0,
                                "failed_units": 0, "retry_count": 0, "max_retries": 3}
                )()
                outcome = ai_indexing.process_index(db, job)
            finally:
                ai_indexing.index_version = original  # type: ignore[assignment]

            self.assertEqual(outcome.status, "succeeded")
            self.assertEqual(
                db.get(SourceDocumentVersion, 90011).status, "ready"
            )
            self.assertEqual(
                db.query(ChunkEmbedding).filter(ChunkEmbedding.profile_id == profile.id).count(), 3
            )

    def test_negative_dimension_error_keeps_the_version_out_of_ready(self) -> None:
        """维度不符时版本必须停在 failed，绝不能是 ready（AC-AI-09/10）。"""

        with Session(self.engine) as db:
            self.seed(db, vectors={})
            bad = lambda _text: ([0.25] * (EMBEDDING_DIMENSION - 1), 1.0)  # noqa: E731
            original = ai_indexing.index_version

            def with_bad(db_, version_id, **kwargs):
                kwargs.pop("embedder", None)
                return original(db_, version_id, embedder=bad, **kwargs)

            ai_indexing.index_version = with_bad  # type: ignore[assignment]
            try:
                with self.assertRaises(UploadValidationError):
                    ai_indexing.process_index(
                        db,
                        type(
                            "Job", (), {"target_id": 90011, "total_units": 0,
                                        "completed_units": 0, "failed_units": 0,
                                        "retry_count": 0, "max_retries": 3}
                        )(),
                    )
            finally:
                ai_indexing.index_version = original  # type: ignore[assignment]

            version = db.get(SourceDocumentVersion, 90011)
            self.assertEqual(version.status, "failed")
            self.assertNotEqual(version.status, "ready")


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
