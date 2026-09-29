"""P5 审核的真 PostgreSQL 车道：409 冲突、批量 SAVEPOINT 部分失败、
正式引用外键与级联 —— 这些只有真库才算数（SQLite 连 SAVEPOINT 的
并发回滚语义都复现不出来）。"""

from __future__ import annotations

import os
import unittest

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.models.ai_audit import AiProposalItem
from app.models.bank_source_version import BankSourceVersion
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.question_citation import QuestionSourceCitation
from app.models.source_chunk import SourceChunk
from app.models.source_document import SourceDocument, SourceDocumentVersion
from app.models.user import User
from app.services import ai_audit, ai_review
from app.services.ai_audit import ToolInputError, base_question_hash

from .guard import AI_TEST_DATABASE_URL_ENV
from .test_ai_mcp_live import ADMIN_ID

SKIP_REASON = f"设置 {AI_TEST_DATABASE_URL_ENV} 后才会跑真库用例"

BANK = 9301
TOKEN_SCOPE = "proposals:write"
QUESTION_A = 93101
QUESTION_B = 93102
DOC_ID = 93101
VERSION_ID = 93111
CHUNK_ID = 93151


@unittest.skipUnless(os.getenv(AI_TEST_DATABASE_URL_ENV), SKIP_REASON)
class AiReviewLiveTests(unittest.TestCase):
    def _clean(self) -> None:
        with self.engine.begin() as connection:
            for statement in (
                # 令牌挂在 users(9901) 上且 FK 无级联：先删令牌才能删用户。
                "DELETE FROM mcp_access_tokens WHERE owner_admin_id = :u",
                "DELETE FROM question_source_citations WHERE question_id IN (:a, :b)",
                "DELETE FROM ai_proposal_citations WHERE item_id IN ("
                " SELECT i.id FROM ai_proposal_items i"
                " JOIN ai_audit_runs r ON r.id = i.run_id WHERE r.bank_id = :bank)",
                "DELETE FROM ai_proposal_items WHERE run_id IN ("
                " SELECT id FROM ai_audit_runs WHERE bank_id = :bank)",
                "DELETE FROM ai_proposal_batches WHERE run_id IN ("
                " SELECT id FROM ai_audit_runs WHERE bank_id = :bank)",
                "DELETE FROM ai_audit_runs WHERE bank_id = :bank",
                "DELETE FROM source_chunks WHERE source_version_id = :ver",
                "DELETE FROM bank_source_versions WHERE bank_id = :bank",
                "DELETE FROM source_document_versions WHERE document_id = :doc",
                "DELETE FROM source_documents WHERE id = :doc",
                "DELETE FROM questions WHERE id IN (:a, :b)",
                "DELETE FROM question_banks WHERE id = :bank",
                "DELETE FROM users WHERE id = :u",
            ):
                connection.execute(
                    text(statement),
                    {"bank": BANK, "doc": DOC_ID, "ver": VERSION_ID,
                     "a": QUESTION_A, "b": QUESTION_B, "u": ADMIN_ID},
                )

    def setUp(self) -> None:
        self.engine = create_engine(
            os.environ[AI_TEST_DATABASE_URL_ENV], poolclass=NullPool
        )
        self._clean()

    def tearDown(self) -> None:
        self._clean()
        self.engine.dispose()

    def _seed(self, db: Session) -> int:
        """题库 + ready 资料（版本/块）+ 两道题；返回令牌 ID。"""

        from app.services import ai_mcp_tokens

        # mcp_access_tokens.owner_admin_id 有真 FK（SQLite 车道感知不到），
        # 建令牌前必须先确保属主用户存在。
        if db.get(User, ADMIN_ID) is None:
            db.add(
                User(
                    id=ADMIN_ID,
                    username="ai-review-live-admin",
                    password_hash="x",
                    role="admin",
                )
            )
            db.flush()
        db.add(QuestionBank(id=BANK, name="P5 真库审核题库", sort_order=0, is_default=False))
        db.flush()
        db.add(
            SourceDocument(id=DOC_ID, title="P5 真库资料")
        )
        db.flush()
        db.add(
            SourceDocumentVersion(
                id=VERSION_ID, document_id=DOC_ID, version_number=1,
                original_filename="p5.pdf", storage_key="kp5", sha256="hp5",
                mime_type="application/pdf", byte_size=1, status="ready",
            )
        )
        db.flush()
        db.add(
            BankSourceVersion(bank_id=BANK, source_version_id=VERSION_ID,
                              is_active=True, priority=0)
        )
        content = "牛顿第二定律：F = m·a，加速度与合外力成正比。"
        db.add(
            SourceChunk(
                id=CHUNK_ID, source_version_id=VERSION_ID, ordinal=0,
                content=content, content_hash="cp5",
                locator={"page": 1}, char_count=len(content),
            )
        )
        for qid in (QUESTION_A, QUESTION_B):
            db.add(
                Question(
                    id=qid, bank_id=BANK, type="single",
                    content=f"题 {qid}：牛顿第二定律的公式是什么？",
                    options={"A": "F=ma", "B": "E=mc^2"}, answer="A",
                )
            )
        db.commit()
        _, row = ai_mcp_tokens.create_token(
            db, owner_admin_id=ADMIN_ID, scope=TOKEN_SCOPE, expires_at=None
        )
        db.commit()
        return int(row.id)

    def _submit(
        self, db: Session, token_id: int, run_id: int, *, question_id: int,
        key: str, kind: str = "factual_fix", with_citation: bool = True,
        content_suffix: str = "（真库修正）",
    ) -> AiProposalItem:
        question = db.get(Question, question_id)
        item = {
            "question_id": question_id,
            "kind": kind,
            "idempotency_key": key,
            "summary": "真库候选",
            "citations": (
                [{"chunk_id": CHUNK_ID, "excerpt": "牛顿第二定律：F = m·a"}]
                if with_citation
                else []
            ),
            "candidate": {
                "base_question_hash": base_question_hash(question),
                "after": {"content": question.content + content_suffix},
            },
        }
        ai_audit.submit_proposals(
            db, run_id=run_id, token_id=token_id,
            idempotency_key=f"batch-{key}", items=[item],
        )
        return (
            db.query(AiProposalItem)
            .filter(AiProposalItem.run_id == run_id)
            .order_by(AiProposalItem.id.desc())
            .first()
        )

    def test_accept_copies_citations_on_postgres(self) -> None:
        """AC-AI-32 真库：接受事务里正式题与正式引用一致落库，级联键在位。"""

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            item = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="acc-1"
            )
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.citations_copied, 1)
            row = db.query(QuestionSourceCitation).one()
            self.assertEqual(row.question_id, QUESTION_A)
            self.assertEqual(row.chunk_id, CHUNK_ID)
            self.assertEqual(row.source_version_id, VERSION_ID)
            self.assertIn("牛顿", row.excerpt)
            # 级联键在位：正式引用跟题目走（CASCADE）。用无候选引用的
            # 第二题验证 —— 有候选引用的题被 ai_proposal_items 的
            # RESTRICT 正确拦住（那是暂存链的语义，不是本表的）。
            db.add(
                QuestionSourceCitation(
                    question_id=QUESTION_B, chunk_id=CHUNK_ID,
                    source_version_id=VERSION_ID, ordinal=9, excerpt="级联验证",
                )
            )
            db.commit()
            db.delete(db.get(Question, QUESTION_B))
            db.commit()
            remaining = db.query(QuestionSourceCitation).all()
            self.assertEqual(len(remaining), 1)
            self.assertEqual(remaining[0].question_id, QUESTION_A)

    def test_conflict_marks_and_refuses_on_postgres(self) -> None:
        """AC-AI-30 真库：题目被改后决策 → conflict 落库 + QUESTION_CHANGED，
        当前内容不被旧载荷覆盖。"""

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            item = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="cf-1"
            )
            db.get(Question, QUESTION_A).answer = "B"
            db.commit()
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=ADMIN_ID,
                    decision="accept",
                )
            self.assertEqual(ctx.exception.code, "QUESTION_CHANGED")
            db.expire(item)
            self.assertEqual(item.status, "conflict")
            self.assertIn("B", db.get(Question, QUESTION_A).answer)
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)

    def test_batch_partial_failure_on_postgres(self) -> None:
        """AC-AI-31 真库：批量接受逐项 SAVEPOINT —— 冲突项失败不回滚
        成功项，成功项的题目修改与引用行都在。"""

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            ok_item = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="b-1"
            )
            conflict_item = self._submit(
                db, token_id, run_id, question_id=QUESTION_B, key="b-2"
            )
            db.get(Question, QUESTION_B).answer = "B"
            db.commit()
            result = ai_review.batch_decide(
                db, run_id=run_id,
                item_ids=[int(ok_item.id), int(conflict_item.id)],
                admin_user_id=ADMIN_ID, decision="accept",
            )
            self.assertEqual(result["accepted_count"], 1)
            self.assertEqual(result["failed_count"], 1)
            by_id = {r["item_id"]: r for r in result["results"]}
            self.assertTrue(by_id[int(ok_item.id)]["ok"])
            self.assertFalse(by_id[int(conflict_item.id)]["ok"])
            self.assertEqual(by_id[int(conflict_item.id)]["code"], "QUESTION_CHANGED")
            # 成功项的两侧产物都在；失败项零残留。
            self.assertIn("（真库修正）", db.get(Question, QUESTION_A).content)
            self.assertEqual(
                db.query(QuestionSourceCitation)
                .filter_by(question_id=QUESTION_A).count(),
                1,
            )
            db.expire(conflict_item)
            self.assertEqual(conflict_item.status, "conflict")

    def test_concurrent_accepts_on_same_question_serialize_on_postgres(self) -> None:
        """Q98 真库：两个会话在双线程屏障后同时接受同题两个候选 ——
        题目行锁把决策串行化：先到者接受，后到者在锁内重算哈希必冲突。
        两个都 accepted（后写覆盖先写）就是 Q98 的丢失更新，本用例钉死。
        双顺序 = 两轮分别让 A/B 先拿锁（每轮全新种子），任一顺序都不得
        死锁、不得双 accepted。"""

        import threading

        for round_no, (first, second) in enumerate((("a", "b"), ("b", "a"))):
            with self.subTest(round=round_no, order=(first, second)):
                # 每轮全新种子：_seed 的 ID 固定，上一轮的候选/引用/令牌
                # 残留会让第二轮的落库撞主键。
                self._clean()
                with Session(self.engine) as db:
                    token_id = self._seed(db)
                    suffixes = {"a": f"（A轮{round_no}修正）", "b": f"（B轮{round_no}修正）"}
                    item_ids: dict[str, int] = {}
                    for name in ("a", "b"):
                        run_id = int(
                            ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
                        )
                        item = self._submit(
                            db, token_id, run_id, question_id=QUESTION_A,
                            key=f"q98-{round_no}-{name}",
                            content_suffix=suffixes[name],
                        )
                        item_ids[name] = int(item.id)

                barrier = threading.Barrier(2)
                outcomes: dict[str, object] = {}

                def make_worker(name: str, item_id: int):
                    def run() -> None:
                        with Session(self.engine) as session:
                            barrier.wait()
                            try:
                                outcomes[name] = ai_review.decide_proposal(
                                    session, item_id=item_id, admin_user_id=ADMIN_ID,
                                    decision="accept",
                                )
                            except ToolInputError as exc:
                                # 单项模式把结构化失败抛成异常（REST 映射 409）；
                                # 测试里捕获记账，语义等价于"该项冲突"。
                                outcomes[name] = exc
                    return run

                threads = [
                    threading.Thread(target=make_worker(first, item_ids[first])),
                    threading.Thread(target=make_worker(second, item_ids[second])),
                ]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(30)
                self.assertFalse(
                    any(t.is_alive() for t in threads), "决策不得卡死（死锁）"
                )
                ok_names = [
                    n for n, o in outcomes.items() if getattr(o, "ok", False)
                ]
                conflict_names = [
                    n for n, o in outcomes.items() if isinstance(o, ToolInputError)
                ]
                self.assertEqual(len(ok_names), 1, f"恰好一个接受，实际 {outcomes}")
                self.assertEqual(len(conflict_names), 1)
                self.assertEqual(
                    getattr(outcomes[conflict_names[0]], "code"), "QUESTION_CHANGED"
                )
                with Session(self.engine) as check:
                    self.assertIn(
                        suffixes[ok_names[0]], check.get(Question, QUESTION_A).content,
                        "最终题干必须是被接受会话的内容（无覆盖丢失）",
                    )

    def test_same_item_concurrent_decisions_keep_first_terminal_state_on_postgres(
        self,
    ) -> None:
        """Q104 真库：同一候选的并发决策——锁后 populate_existing 强制
        刷新，第二请求必须 PROPOSAL_ALREADY_REVIEWED，首次终态不可被
        覆写为 conflict（审计复现：第二会话带旧 pending 把已接受候选
        改写为 conflict，同时返回值也可能读到并发终态）。

        三形态：accept/accept、accept/reject、单项后批量；外加一轮真
        双线程 barrier 竞速（不再先预读，靠锁序保证恰好一个成功）。"""

        import threading

        for round_no, (first_decision, second_decision) in enumerate(
            (("accept", "accept"), ("accept", "reject"))
        ):
            with self.subTest(round=round_no, decisions=(first_decision, second_decision)):
                self._clean()
                with Session(self.engine) as db:
                    token_id = self._seed(db)
                    run_id = int(
                        ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
                    )
                    item = self._submit(
                        db, token_id, run_id, question_id=QUESTION_A,
                        key=f"q104-{round_no}",
                    )
                    item_id = int(item.id)
                    run_id_val = run_id
                # 会话 B 预读：旧 pending 进入 identity map —— 正是 Q104
                # 缺陷的输入状态（锁前的普通读取）。
                session_b = Session(self.engine)
                self.assertEqual(
                    session_b.get(AiProposalItem, item_id).status, "pending"
                )
                try:
                    with Session(self.engine) as session_a:
                        outcome_a = ai_review.decide_proposal(
                            session_a, item_id=item_id, admin_user_id=ADMIN_ID,
                            decision=first_decision,
                        )
                    self.assertTrue(outcome_a.ok)
                    self.assertEqual(outcome_a.status, first_decision and (
                        "accepted" if first_decision == "accept" else "rejected"
                    ))
                    # 会话 B 带旧快照决策：锁后刷新必须看到已决状态。
                    with self.assertRaises(ToolInputError) as ctx:
                        ai_review.decide_proposal(
                            session_b, item_id=item_id, admin_user_id=ADMIN_ID,
                            decision=second_decision,
                        )
                    self.assertEqual(ctx.exception.code, "PROPOSAL_ALREADY_REVIEWED")
                finally:
                    session_b.close()
                with Session(self.engine) as check:
                    self.assertEqual(
                        check.get(AiProposalItem, item_id).status,
                        "accepted" if first_decision == "accept" else "rejected",
                        "首次终态不可被第二请求改写（覆写为 conflict 即 Q104）",
                    )

        # 双线程 barrier 竞速：两者都 accept —— 恰好一个成功，另一个
        # ALREADY_REVIEWED，最终 accepted（无论谁先拿到题目行锁）。
        self._clean()
        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            item = self._submit(db, token_id, run_id, question_id=QUESTION_A, key="q104-race")
            item_id = int(item.id)
        barrier = threading.Barrier(2)
        results: dict[str, object] = {}

        def make_worker(name: str) -> None:
            def run() -> None:
                with Session(self.engine) as session:
                    barrier.wait()
                    try:
                        results[name] = ai_review.decide_proposal(
                            session, item_id=item_id, admin_user_id=ADMIN_ID,
                            decision="accept",
                        )
                    except ToolInputError as exc:
                        results[name] = exc
            return run

        threads = [threading.Thread(target=make_worker("a")),
                   threading.Thread(target=make_worker("b"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertFalse(any(t.is_alive() for t in threads), "不得卡死")
        ok_names = [n for n, o in results.items() if getattr(o, "ok", False)]
        refused = [n for n, o in results.items() if isinstance(o, ToolInputError)]
        self.assertEqual(len(ok_names), 1, f"恰好一个接受，实际 {results}")
        self.assertEqual(len(refused), 1)
        self.assertEqual(
            getattr(results[refused[0]], "code"), "PROPOSAL_ALREADY_REVIEWED"
        )
        with Session(self.engine) as check:
            self.assertEqual(check.get(AiProposalItem, item_id).status, "accepted")

        # 批量顺序：第二请求走 batch_decide —— 失败折算且不改写终态。
        self._clean()
        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            item = self._submit(db, token_id, run_id, question_id=QUESTION_A, key="q104-batch")
            item_id = int(item.id)
            run_id_val = run_id
        session_b = Session(self.engine)
        try:
            session_b.get(AiProposalItem, item_id)  # 旧 pending 进 identity map
            with Session(self.engine) as session_a:
                self.assertTrue(
                    ai_review.decide_proposal(
                        session_a, item_id=item_id, admin_user_id=ADMIN_ID,
                        decision="accept",
                    ).ok
                )
            result = ai_review.batch_decide(
                session_b, run_id=run_id_val, item_ids=[item_id],
                admin_user_id=ADMIN_ID, decision="accept",
            )
            self.assertEqual(result["accepted_count"], 0)
            self.assertEqual(result["results"][0]["code"], "PROPOSAL_ALREADY_REVIEWED")
        finally:
            session_b.close()
        with Session(self.engine) as check:
            self.assertEqual(
                check.get(AiProposalItem, item_id).status, "accepted",
                "批量第二请求不得把已接受候选改写",
            )

    def test_citation_chunk_change_window_closed_on_postgres(self) -> None:
        """Q105 真库：引用 chunk 的变更与审批交错（两种获锁顺序）。

        先审后改：审批持 chunk 行锁先提交，成功且正式引用是接受时快照，
        变更随后生效（不被永久阻塞）；先改后审：锁后哈希/版本比对失败，
        CITATION_STALE 且零写入。覆盖原地改正文（哈希变，迁移 042）与
        重挂版本两个变体。"""

        import threading
        import time

        from app.models.source_document import SourceDocumentVersion
        from app.models.source_chunk import SourceChunk as ChunkModel

        variants = ("content", "version")
        for variant in variants:
            for order in ("review_first", "change_first"):
                with self.subTest(variant=variant, order=order):
                    self._clean()
                    with Session(self.engine) as db:
                        token_id = self._seed(db)
                        if variant == "version":
                            # 重挂目标版本必须真实存在（FK）。
                            db.add(
                                SourceDocumentVersion(
                                    id=VERSION_ID + 1, document_id=DOC_ID,
                                    version_number=2, original_filename="v2.pdf",
                                    storage_key="kv2", sha256="hv2",
                                    mime_type="application/pdf", byte_size=1,
                                    status="ready",
                                )
                            )
                            db.commit()
                        run_id = int(
                            ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
                        )
                        item = self._submit(
                            db, token_id, run_id, question_id=QUESTION_A,
                            key=f"q105-{variant}-{order}",
                        )
                        item_id = int(item.id)

                    if order == "change_first":
                        # 变更先提交（顺序执行，构造性确定）；审批随后在
                        # chunk 行锁内读到已变更状态 → CITATION_STALE。
                        with Session(self.engine) as session:
                            chunk = session.get(ChunkModel, CHUNK_ID)
                            if variant == "content":
                                chunk.content = "重建后完全不同的新原文。"
                                chunk.content_hash = "rewritten-hash"
                            else:
                                chunk.source_version_id = VERSION_ID + 1
                            session.commit()
                        with Session(self.engine) as session:
                            with self.assertRaises(ToolInputError) as ctx:
                                ai_review.decide_proposal(
                                    session, item_id=item_id, admin_user_id=ADMIN_ID,
                                    decision="accept",
                                )
                            self.assertEqual(ctx.exception.code, "CITATION_STALE")
                    else:
                        # 先审后改：审批线程先拿题目/绑定/chunk 行锁，变更
                        # 事务被行锁阻塞到审批提交之后才生效 —— 「校验通过
                        # 到提交」之间的窗口被锁关闭，正式引用是接受时快照。
                        started = threading.Event()

                        def reviewer() -> None:
                            with Session(self.engine) as session:
                                started.set()
                                ai_review.decide_proposal(
                                    session, item_id=item_id, admin_user_id=ADMIN_ID,
                                    decision="accept",
                                )

                        t_review = threading.Thread(target=reviewer, daemon=True)
                        t_review.start()
                        self.assertTrue(started.wait(10))
                        time.sleep(0.15)  # 给审批时间拿齐行锁（毫秒级路径）
                        with Session(self.engine) as session:
                            chunk = session.get(ChunkModel, CHUNK_ID)
                            if variant == "content":
                                chunk.content = "重建后完全不同的新原文。"
                                chunk.content_hash = "rewritten-hash"
                            else:
                                chunk.source_version_id = VERSION_ID + 1
                            session.commit()
                        t_review.join(30)
                        self.assertFalse(t_review.is_alive(), "审批不得卡死")

                    with Session(self.engine) as check:
                        final_item = check.get(AiProposalItem, item_id)
                        final_chunk = check.get(ChunkModel, CHUNK_ID)
                        citation_rows = (
                            check.query(QuestionSourceCitation)
                            .filter_by(question_id=QUESTION_A).all()
                        )
                        if order == "change_first":
                            # 变更已提交 → 审批必须拒绝且零写入。
                            self.assertEqual(final_item.status, "pending")
                            self.assertEqual(citation_rows, [])
                            self.assertEqual(
                                check.get(Question, QUESTION_A).content,
                                f"题 {QUESTION_A}：牛顿第二定律的公式是什么？",
                                "载荷未应用，题目保持原状",
                            )
                            if variant == "content":
                                self.assertEqual(final_chunk.content_hash, "rewritten-hash")
                            else:
                                self.assertEqual(
                                    final_chunk.source_version_id, VERSION_ID + 1
                                )
                        else:
                            # 审批先拿锁：成功且引用是接受时快照；变更随后生效。
                            self.assertEqual(final_item.status, "accepted")
                            self.assertEqual(len(citation_rows), 1)
                            self.assertEqual(
                                citation_rows[0].source_version_id, VERSION_ID,
                                "正式引用记录接受时的版本快照",
                            )
                            if variant == "content":
                                self.assertEqual(final_chunk.content_hash, "rewritten-hash",
                                                 "变更在审批提交后正常生效")
                            else:
                                self.assertEqual(
                                    final_chunk.source_version_id, VERSION_ID + 1
                                )

    def test_accept_refuses_when_source_unbound_on_postgres(self) -> None:
        """Q99 真库：提交候选后资料被禁用，接受必须 CITATION_STALE 且零残留；
        绑定恢复后同一候选可正常接受（解绑/恢复交错两半都覆盖）。"""

        from app.models.bank_source_version import BankSourceVersion

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            item = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q99-a"
            )
            binding = (
                db.query(BankSourceVersion)
                .filter_by(bank_id=BANK, source_version_id=VERSION_ID).one()
            )
            binding.is_active = False
            db.commit()
            content_before = db.get(Question, QUESTION_A).content
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=ADMIN_ID,
                    decision="accept",
                )
            self.assertEqual(ctx.exception.code, "CITATION_STALE")
            db.expire(item)
            self.assertEqual(item.status, "pending", "引用失效不落终态")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            self.assertEqual(db.get(Question, QUESTION_A).content, content_before)
            # 恢复绑定 → 同一候选可接受（引用复核通过）。
            binding.is_active = True
            db.commit()
            outcome = ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.citations_copied, 1)

    def test_accept_refuses_when_chunk_moved_on_postgres(self) -> None:
        """Q99 真库：资料重建把 chunk 重挂到别的版本 → 版本归属不一致，
        接受拒绝（RESTRICT 挡物理删除，重挂版本是重建的真实形态）。"""

        from app.models.source_chunk import SourceChunk as ChunkModel
        from app.models.source_document import SourceDocumentVersion

        with Session(self.engine) as db:
            token_id = self._seed(db)
            # 目标版本必须真实存在（source_chunks 对 source_document_versions
            # 有 FK），先造一个"重建后的新版本"再重挂 chunk。
            db.add(
                SourceDocumentVersion(
                    id=VERSION_ID + 1, document_id=DOC_ID, version_number=2,
                    original_filename="p5-v2.pdf", storage_key="kp5v2", sha256="hp5v2",
                    mime_type="application/pdf", byte_size=1, status="ready",
                )
            )
            db.commit()
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            item = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q99-b"
            )
            db.get(ChunkModel, CHUNK_ID).source_version_id = VERSION_ID + 1
            db.commit()
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=ADMIN_ID,
                    decision="accept",
                )
            self.assertEqual(ctx.exception.code, "CITATION_STALE")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)

    def test_batch_refuses_items_from_other_run_on_postgres(self) -> None:
        """Q100 真库：跨 run 的批量 item 只能失败，候选不被消耗。"""

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_a = int(ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"])
            item = self._submit(
                db, token_id, run_a, question_id=QUESTION_A, key="q100-a"
            )
            run_b = int(ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"])
            result = ai_review.batch_decide(
                db, run_id=run_b, item_ids=[int(item.id)],
                admin_user_id=ADMIN_ID, decision="accept",
            )
            self.assertEqual(result["accepted_count"], 0)
            self.assertEqual(result["results"][0]["code"], "RUN_ITEM_MISMATCH")
            db.expire(item)
            self.assertEqual(item.status, "pending")


if __name__ == "__main__":
    unittest.main()
