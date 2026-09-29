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
                "after": {"content": question.content + "（真库修正）"},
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


if __name__ == "__main__":
    unittest.main()
