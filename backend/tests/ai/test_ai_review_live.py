"""P5 审核的真 PostgreSQL 车道：409 冲突、批量 SAVEPOINT 部分失败、
正式引用外键与级联 —— 这些只有真库才算数（SQLite 连 SAVEPOINT 的
并发回滚语义都复现不出来）。"""

from __future__ import annotations

import os
import unittest

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.models.ai_audit import AiProposalBatch, AiProposalItem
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
#: Q111：第二块证据 —— "改用不同 chunk 再次接受"回归用。
CHUNK_ID_B = 93152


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
        content_b = "本题正确答案为 B。"
        db.add(
            SourceChunk(
                id=CHUNK_ID_B, source_version_id=VERSION_ID, ordinal=1,
                content=content_b, content_hash="cp5b",
                locator={"page": 2}, char_count=len(content_b),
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
        excerpt: str = "牛顿第二定律：F = m·a",
        chunk_id: int = CHUNK_ID,
        after_override: dict | None = None,
    ) -> AiProposalItem:
        question = db.get(Question, question_id)
        after = (
            after_override
            if after_override is not None
            else {"content": question.content + content_suffix}
        )
        item = {
            "question_id": question_id,
            "kind": kind,
            "idempotency_key": key,
            "summary": "真库候选",
            "citations": (
                [{"chunk_id": chunk_id, "excerpt": excerpt}]
                if with_citation
                else []
            ),
            "candidate": {
                "base_question_hash": base_question_hash(question),
                "after": after,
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

    def _wait_for_blocking(
        self, blocked: dict[str, int], blocker: dict[str, int],
        timeout: float = 10.0,
    ) -> bool:
        """轮询 `pg_blocking_pids` 直到 blocked 会话的阻塞者包含 blocker 会话。

        AUTOCOMMIT 探测连接不参与任何事务，读到的是当前锁等待实时状态
        （Q105：不再用 sleep 猜"锁应该已拿到"，直接观测等待方向）。
        传 pid 字典而不是一次性取值：被观测线程可能还没把 pid 写进字典，
        每轮在循环内重新解析，避免未就绪被误判成"没有阻塞"。
        """

        import time

        deadline = time.monotonic() + timeout
        with self.engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            while time.monotonic() < deadline:
                blocked_pid = blocked.get("pid")
                blocker_pid = blocker.get("pid")
                if blocked_pid and blocker_pid:
                    blockers = connection.execute(
                        text("SELECT pg_blocking_pids(:pid)"),
                        {"pid": int(blocked_pid)},
                    ).scalar_one()
                    if int(blocker_pid) in {int(b) for b in blockers}:
                        return True
                time.sleep(0.05)
        return False

    def test_citation_chunk_change_window_closed_on_postgres(self) -> None:
        """Q105 真库：引用 chunk 的变更与审批交错，用 `pg_blocking_pids`
        钉住锁等待方向（不再靠睡眠猜时序，线程异常显式回收断言为空）。

        先审后改：审批持 chunk 行锁并在改题前暂停，变更事务 flush 后阻塞
        在该行锁上（观测到 blocker=审批 pid）；释放后审批提交成功、变更
        随后生效、正式引用是接受时快照。先改后审：变更 flush 持锁暂停，
        审批发起后阻塞（观测到 blocker=变更 pid）；释放后审批锁内读到
        变更 → CITATION_STALE 且零写入。覆盖原地改正文（哈希变，迁移
        042）与重挂版本两个变体。"""

        import threading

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

                    errors: list[BaseException] = []

                    def mutate(chunk: ChunkModel) -> None:
                        if variant == "content":
                            chunk.content = "重建后完全不同的新原文。"
                            chunk.content_hash = "rewritten-hash"
                        else:
                            chunk.source_version_id = VERSION_ID + 1

                    def backend_pid(session: Session) -> int:
                        return int(
                            session.execute(text("SELECT pg_backend_pid()")).scalar_one()
                        )

                    approval_pid: dict[str, int] = {}

                    if order == "change_first":
                        # 变更事务先 flush 持锁并暂停；审批线程发起后必须
                        # 阻塞在该行锁上（探测等待者），释放后锁内读到变更。
                        holder_ready = threading.Event()
                        release_holder = threading.Event()
                        holder_pid: dict[str, int] = {}
                        approval_exc: dict[str, ToolInputError] = {}

                        def holder() -> None:
                            try:
                                with Session(self.engine) as session:
                                    holder_pid["pid"] = backend_pid(session)
                                    mutate(session.get(ChunkModel, CHUNK_ID))
                                    session.flush()  # UPDATE 发出并持行锁
                                    holder_ready.set()
                                    self.assertTrue(release_holder.wait(15))
                                    session.commit()
                            except BaseException as exc:  # noqa: BLE001 线程异常统一回收
                                errors.append(exc)

                        def approver() -> None:
                            try:
                                with Session(self.engine) as session:
                                    approval_pid["pid"] = backend_pid(session)
                                    try:
                                        ai_review.decide_proposal(
                                            session, item_id=item_id,
                                            admin_user_id=ADMIN_ID, decision="accept",
                                        )
                                    except ToolInputError as exc:
                                        approval_exc["exc"] = exc
                            except BaseException as exc:  # noqa: BLE001
                                errors.append(exc)

                        t_holder = threading.Thread(target=holder, daemon=True)
                        t_holder.start()
                        self.assertTrue(
                            holder_ready.wait(15), "变更事务必须已持住 chunk 行锁"
                        )
                        t_approval = threading.Thread(target=approver, daemon=True)
                        t_approval.start()
                        self.assertTrue(
                            self._wait_for_blocking(approval_pid, holder_pid),
                            "审批必须阻塞在变更事务持有的 chunk 行锁上",
                        )
                        release_holder.set()
                        for thread in (t_holder, t_approval):
                            thread.join(30)
                        self.assertFalse(
                            t_holder.is_alive() or t_approval.is_alive(), "不得卡死"
                        )
                        self.assertEqual(errors, [])
                        self.assertIn("exc", approval_exc, "审批必须以结构化拒绝收场")
                        self.assertEqual(approval_exc["exc"].code, "CITATION_STALE")
                    else:
                        # 审批先拿锁：在 _apply_to_question（引用复核之后、
                        # 提交之前）暂停；变更事务 flush 后阻塞在审批的
                        # chunk 行锁上，释放后两边依次提交。
                        locked = threading.Event()
                        release = threading.Event()
                        change_pid: dict[str, int] = {}
                        original_apply = ai_review._apply_to_question

                        def patched_apply(question, after):  # noqa: ANN001, ANN202
                            locked.set()  # 此刻审批已持有 chunk 行锁
                            self.assertTrue(release.wait(15))
                            return original_apply(question, after)

                        def reviewer() -> None:
                            try:
                                with Session(self.engine) as session:
                                    approval_pid["pid"] = backend_pid(session)
                                    ai_review.decide_proposal(
                                        session, item_id=item_id,
                                        admin_user_id=ADMIN_ID, decision="accept",
                                    )
                            except BaseException as exc:  # noqa: BLE001
                                errors.append(exc)

                        def changer() -> None:
                            try:
                                with Session(self.engine) as session:
                                    change_pid["pid"] = backend_pid(session)
                                    mutate(session.get(ChunkModel, CHUNK_ID))
                                    session.flush()  # 阻塞在审批持有的行锁上
                                    session.commit()
                            except BaseException as exc:  # noqa: BLE001
                                errors.append(exc)

                        ai_review._apply_to_question = patched_apply
                        try:
                            t_review = threading.Thread(target=reviewer, daemon=True)
                            t_review.start()
                            self.assertTrue(locked.wait(15), "审批必须到达持锁点")
                            t_change = threading.Thread(target=changer, daemon=True)
                            t_change.start()
                            self.assertTrue(
                                self._wait_for_blocking(change_pid, approval_pid),
                                "变更事务必须等待审批持有的 chunk 行锁",
                            )
                            release.set()
                            for thread in (t_review, t_change):
                                thread.join(30)
                        finally:
                            ai_review._apply_to_question = original_apply
                        self.assertFalse(
                            t_review.is_alive() or t_change.is_alive(), "不得卡死"
                        )
                        self.assertEqual(errors, [])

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

    def test_legacy_null_hash_citation_refused_then_resubmit_on_postgres(self) -> None:
        """Q107 真库：041 旧行（`chunk_content_hash` 为 NULL）在资料被原地
        改写后仍拒绝接受（CITATION_HASH_MISSING、pending、零正式引用）；
        走"驳回 + 按当前资料重新提交"的受控流程后新候选可接受。"""

        from app.models.ai_audit import AiProposalCitation
        from app.models.source_chunk import SourceChunk as ChunkModel

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            item = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q107-a"
            )
            # 资料原地改写（版本不变、正文与哈希都变），再把引用哈希置空
            # 模拟 041 留存行 —— 审计复现的输入状态。
            chunk = db.get(ChunkModel, CHUNK_ID)
            chunk.content = "新版原文：合外力为零时物体保持匀速直线运动。"
            chunk.content_hash = "cp5-new"
            db.commit()
            citation = (
                db.query(AiProposalCitation)
                .filter_by(item_id=int(item.id)).one()
            )
            citation.chunk_content_hash = None
            db.commit()

            content_before = db.get(Question, QUESTION_A).content
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item.id), admin_user_id=ADMIN_ID,
                    decision="accept",
                )
            self.assertEqual(ctx.exception.code, "CITATION_HASH_MISSING")
            db.expire(item)
            self.assertEqual(item.status, "pending", "旧候选拒绝不落终态")
            self.assertEqual(db.query(QuestionSourceCitation).count(), 0)
            self.assertEqual(db.get(Question, QUESTION_A).content, content_before)

            # 受控流程：驳回旧候选 → 按当前资料重新提交 → 接受成功。
            ai_review.decide_proposal(
                db, item_id=int(item.id), admin_user_id=ADMIN_ID,
                decision="reject", review_comment="缺提交时哈希，重新提交",
            )
            fresh = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q107-b",
                excerpt="合外力为零时物体保持匀速直线运动。",
            )
            outcome = ai_review.decide_proposal(
                db, item_id=int(fresh.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.citations_copied, 1)
            row = db.query(QuestionSourceCitation).one()
            self.assertIn("合外力为零", row.excerpt)

    def test_second_accept_replaces_formal_citation_on_postgres(self) -> None:
        """Q109 真库：同题同 chunk 的第二次接受**替换**正式引用 ——
        citations_updated=1、不新增行、读取接口给新摘录、题目已更新。"""

        from app.models.source_chunk import SourceChunk as ChunkModel

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            item1 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q109-a"
            )
            first = ai_review.decide_proposal(
                db, item_id=int(item1.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertEqual(first.citations_copied, 1)
            self.assertEqual(first.citations_updated, 0)

            # 资料原地改写（版本不变）；按新题目基线提交第二候选。
            chunk = db.get(ChunkModel, CHUNK_ID)
            chunk.content = "新版原文：合外力为零时物体保持匀速直线运动。"
            chunk.content_hash = "cp5-new"
            db.commit()
            item2 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q109-b",
                excerpt="合外力为零时物体保持匀速直线运动。",
            )
            second = ai_review.decide_proposal(
                db, item_id=int(item2.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(second.ok)
            self.assertEqual(second.citations_copied, 0, "同组合不新增行")
            self.assertEqual(second.citations_updated, 1, "替换既有正式引用行")
            rows = db.query(QuestionSourceCitation).all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].source_version_id, VERSION_ID)
            self.assertIn("合外力为零", rows[0].excerpt, "正式引用换成新摘录")
            view = ai_review.list_question_citations(db, question_id=QUESTION_A)
            self.assertIn("合外力为零", view["citations"][0]["excerpt"])
            self.assertIn("（真库修正）", db.get(Question, QUESTION_A).content)

    def test_switch_to_another_chunk_replaces_citation_set_on_postgres(self) -> None:
        """Q111 真库：改用**不同 chunk** 再次接受时替换整题引用集合 ——
        citations_removed=1、最终只剩新 chunk 一行、读取接口一致。
        第十六轮审计复现：两次接受后 93151/93152 不允许并列展示为
        "当前正式引用"（旧依据随本次接受退出）。"""

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            item1 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q111-a",
            )
            first = ai_review.decide_proposal(
                db, item_id=int(item1.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertEqual(first.citations_copied, 1)
            self.assertEqual(first.citations_removed, 0)

            # 第二候选改用另一块资料（审计场景：依据从"牛顿定律"换到"答案 B"）。
            item2 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q111-b",
                chunk_id=CHUNK_ID_B, excerpt="本题正确答案为 B。",
            )
            second = ai_review.decide_proposal(
                db, item_id=int(item2.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(second.ok)
            self.assertEqual(second.citations_copied, 1, "新 chunk 新增一行")
            self.assertEqual(second.citations_updated, 0)
            self.assertEqual(second.citations_removed, 1, "旧 chunk 的行被移除")
            rows = db.query(QuestionSourceCitation).all()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].chunk_id, CHUNK_ID_B)
            view = ai_review.list_question_citations(db, question_id=QUESTION_A)
            self.assertEqual(
                [c["chunk_id"] for c in view["citations"]], [CHUNK_ID_B]
            )

    def test_accept_format_fix_without_citations_keeps_citation_set_on_postgres(
        self,
    ) -> None:
        """Q113 真库：先接受带证据的事实候选，再接受不带 citation 的格式
        修正 —— 正式引用不被清空（removed=0、原行仍在、读取接口一致）。
        第十七轮审计复现：空引用候选按 Q111 整组替换会 removed=1、
        正式引用 1 → 0 行。"""

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            # 第一步：带证据的事实候选建立正式引用（1 行）。
            item1 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q113-a"
            )
            first = ai_review.decide_proposal(
                db, item_id=int(item1.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertEqual(first.citations_copied, 1)
            self.assertEqual(first.citations_removed, 0)

            # 第二步：无 citation 的格式修正（只加句末标点 —— Q116 起无引用
            # 候选能动的题干只剩纯排版变换，信息字符不变）。
            before_second = db.get(Question, QUESTION_A).content
            item2 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q113-b",
                kind="format_fix", with_citation=False,
                content_suffix="。",
            )
            second = ai_review.decide_proposal(
                db, item_id=int(item2.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(second.ok)
            self.assertEqual(second.citations_copied, 0)
            self.assertEqual(second.citations_updated, 0)
            self.assertEqual(second.citations_removed, 0, "无引用候选不得删除旧来源")
            rows = db.query(QuestionSourceCitation).all()
            self.assertEqual(len(rows), 1, "原正式引用保留")
            self.assertEqual(rows[0].chunk_id, CHUNK_ID)
            view = ai_review.list_question_citations(db, question_id=QUESTION_A)
            self.assertEqual([c["chunk_id"] for c in view["citations"]], [CHUNK_ID])
            self.assertEqual(db.get(Question, QUESTION_A).content, before_second + "。")


    def test_no_citation_format_fix_cannot_change_answer_on_postgres(self) -> None:
        """Q115 真库：先有 A 的正式来源，再以无引用 format_fix 把答案改 B ——
        提交侧直接拒绝（不落暂存区）；accept_edited 按最终载荷拒绝（答案仍
        A、引用仍 93151、零部分写入）；带 93152 引用的改答案候选接受后整题
        引用集合被替换。第十八轮审计复现：答案变 B 而正式引用仍是支持 A
        的 93151。"""

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            # a) 带证据的事实候选建立 A 的正式来源（1 行 93151）。
            item1 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q115-a"
            )
            first = ai_review.decide_proposal(
                db, item_id=int(item1.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertEqual(first.citations_copied, 1)

            # b) 无引用 format_fix after.answer="B"：提交侧拒绝。
            question = db.get(Question, QUESTION_A)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=token_id, idempotency_key="q115-b",
                items=[{
                    "question_id": QUESTION_A, "kind": "format_fix",
                    "idempotency_key": "q115-b-item", "summary": "无引用改答案",
                    "citations": [],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"answer": "B"},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"],
                "CITATION_REQUIRED_FOR_EVIDENCE",
            )

            # c) content-only 无引用候选：accept_edited 改答案 B → 拒绝且
            #    题目与正式引用零部分写入；原载荷接受不受影响。
            item2 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q115-c",
                kind="format_fix", with_citation=False,
                content_suffix="。",
            )
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(item2.id), admin_user_id=ADMIN_ID,
                    decision="accept_edited", edited_after={"answer": "B"},
                )
            self.assertEqual(ctx.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE")
            db.expire(item2)
            self.assertEqual(item2.status, "pending", "拒绝不落终态")
            self.assertEqual(db.get(Question, QUESTION_A).answer, "A")
            rows = (
                db.query(QuestionSourceCitation)
                .filter_by(question_id=QUESTION_A).all()
            )
            self.assertEqual([r.chunk_id for r in rows], [CHUNK_ID], "旧来源原样保留")
            accepted = ai_review.decide_proposal(
                db, item_id=int(item2.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(accepted.ok)

            # d) 带 93152 引用改 answer=B → 接受，引用替换为 93152。
            item3 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q115-d",
                kind="answer_fix", chunk_id=CHUNK_ID_B,
                excerpt="本题正确答案为 B。",
                after_override={"answer": "B"},
            )
            outcome = ai_review.decide_proposal(
                db, item_id=int(item3.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(outcome.ok)
            self.assertEqual(outcome.applied_fields, ["answer"])
            self.assertEqual(outcome.citations_copied, 1)
            self.assertEqual(outcome.citations_removed, 1, "旧答案的依据退出")
            self.assertEqual(db.get(Question, QUESTION_A).answer, "B")
            rows = (
                db.query(QuestionSourceCitation)
                .filter_by(question_id=QUESTION_A).all()
            )
            self.assertEqual(
                [(r.chunk_id, r.source_version_id) for r in rows],
                [(CHUNK_ID_B, VERSION_ID)],
            )

    def test_no_citation_cannot_rewrite_stem_on_postgres(self) -> None:
        """Q116 真库：先有 A 的正式来源（93151），无引用候选不得改写题干
        事实。第十九轮审计复现：以 format_fix、空 citations 把题干换成
        "爱因斯坦质能方程 E=mc² 对应哪个选项？"，题干考点已换而正式来源
        仍是支持旧题的 93151。

        三形态：a) 提交侧直接拒绝（不落暂存区）；b) 提交侧防线之前落库的
        旧候选普通 accept 被拒、题干与正式引用零部分写入；c) 无引用纯排版
        改题干接受成功且 93151 保留（removed=0）。"""

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            # a) 带证据的事实候选建立 A 的正式来源（1 行 93151）。
            item1 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q116-a"
            )
            first = ai_review.decide_proposal(
                db, item_id=int(item1.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertEqual(first.citations_copied, 1)
            original_content = db.get(Question, QUESTION_A).content

            # b) 无引用 format_fix 改题干考点：提交侧拒绝。
            question = db.get(Question, QUESTION_A)
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=token_id, idempotency_key="q116-b",
                items=[{
                    "question_id": QUESTION_A, "kind": "format_fix",
                    "idempotency_key": "q116-b-item", "summary": "无引用改题干",
                    "citations": [],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {
                            "content": "爱因斯坦质能方程 E=mc² 对应哪个选项？"
                        },
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"],
                "CITATION_REQUIRED_FOR_EVIDENCE",
            )

            # c) 提交侧防线之前落库的旧候选（无引用、改题干）：普通 accept
            #    被拒，题干与正式引用零部分写入，候选保持 pending。
            legacy_batch = AiProposalBatch(
                run_id=run_id, token_id=token_id,
                idempotency_key="q116-legacy-batch", item_count=1,
            )
            db.add(legacy_batch)
            db.flush()
            legacy = AiProposalItem(
                batch_id=int(legacy_batch.id), run_id=run_id, bank_id=BANK,
                question_id=QUESTION_A, kind="format_fix",
                base_question_hash=base_question_hash(db.get(Question, QUESTION_A)),
                after_payload={
                    "content": "爱因斯坦质能方程 E=mc² 对应哪个选项？"
                },
                risk_flags=[], agent_idempotency_key="q116-legacy",
                status="pending", validation_result={},
            )
            db.add(legacy)
            db.commit()
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(legacy.id), admin_user_id=ADMIN_ID,
                    decision="accept",
                )
            self.assertEqual(ctx.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE")
            db.expire(legacy)
            self.assertEqual(legacy.status, "pending", "拒绝不落终态")
            self.assertEqual(db.get(Question, QUESTION_A).content, original_content)
            rows = (
                db.query(QuestionSourceCitation)
                .filter_by(question_id=QUESTION_A).all()
            )
            self.assertEqual([r.chunk_id for r in rows], [CHUNK_ID], "旧来源原样保留")

            # d) 无引用纯排版改题干：接受成功，题干更新且 93151 保留。
            item2 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q116-d",
                kind="format_fix", with_citation=False, content_suffix="。",
            )
            accepted = ai_review.decide_proposal(
                db, item_id=int(item2.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(accepted.ok)
            self.assertEqual(accepted.citations_copied, 0)
            self.assertEqual(accepted.citations_removed, 0, "无引用候选不得删除旧来源")
            self.assertEqual(
                db.get(Question, QUESTION_A).content, original_content + "。"
            )
            rows = (
                db.query(QuestionSourceCitation)
                .filter_by(question_id=QUESTION_A).all()
            )
            self.assertEqual([r.chunk_id for r in rows], [CHUNK_ID])

    def test_no_citation_minus_sign_stem_rewrite_rejected_on_postgres(
        self,
    ) -> None:
        """Q117 真库：题干 "气温为 -5°C，是否低于零度？"（正式来源 93151）
        下，无引用候选把负号删掉改成 "气温为 5°C..."。第二十轮审计复现：
        提交 staged_count=1、接受 accepted 曾均成功，答案 A 与 -5°C 旧摘录
        不变 —— 题干/答案/正式来源互相矛盾。修复后三形态：a) 提交侧拒绝
        （不落暂存区）；b) 旧候选普通 accept 被拒，题目、候选终态、正式
        引用零部分写入；c) 白名单内的排版变换（？→?）无引用接受成功且
        93151 保留（removed=0）。"""

        with Session(self.engine) as db:
            token_id = self._seed(db)
            run_id = int(
                ai_audit.start_run(db, token_id=token_id, bank_id=BANK)["run_id"]
            )
            # 先接受带证据候选，建立 93151 正式来源（旧摘录支持 -5°C 题干）。
            item1 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q117-a"
            )
            first = ai_review.decide_proposal(
                db, item_id=int(item1.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertEqual(first.citations_copied, 1)
            minus_stem = "气温为 -5°C，是否低于零度？"
            question = db.get(Question, QUESTION_A)
            question.content = minus_stem
            db.commit()
            question = db.get(Question, QUESTION_A)

            # a) 无引用删负号：提交侧拒绝。
            batch = ai_audit.submit_proposals(
                db, run_id=run_id, token_id=token_id, idempotency_key="q117-b",
                items=[{
                    "question_id": QUESTION_A, "kind": "format_fix",
                    "idempotency_key": "q117-b-item", "summary": "无引用删负号",
                    "citations": [],
                    "candidate": {
                        "base_question_hash": base_question_hash(question),
                        "after": {"content": "气温为 5°C，是否低于零度？"},
                    },
                }],
            )
            self.assertEqual(batch["staged_count"], 0)
            self.assertEqual(
                batch["results"][0]["errors"][0]["code"],
                "CITATION_REQUIRED_FOR_EVIDENCE",
            )

            # b) 提交侧防线之前落库的旧候选（无引用、删负号）：普通 accept
            #    被拒，零部分写入。
            legacy_batch = AiProposalBatch(
                run_id=run_id, token_id=token_id,
                idempotency_key="q117-legacy-batch", item_count=1,
            )
            db.add(legacy_batch)
            db.flush()
            legacy = AiProposalItem(
                batch_id=int(legacy_batch.id), run_id=run_id, bank_id=BANK,
                question_id=QUESTION_A, kind="format_fix",
                base_question_hash=base_question_hash(db.get(Question, QUESTION_A)),
                after_payload={"content": "气温为 5°C，是否低于零度？"},
                risk_flags=[], agent_idempotency_key="q117-legacy",
                status="pending", validation_result={},
            )
            db.add(legacy)
            db.commit()
            with self.assertRaises(ToolInputError) as ctx:
                ai_review.decide_proposal(
                    db, item_id=int(legacy.id), admin_user_id=ADMIN_ID,
                    decision="accept",
                )
            self.assertEqual(ctx.exception.code, "CITATION_REQUIRED_FOR_EVIDENCE")
            db.expire(legacy)
            self.assertEqual(legacy.status, "pending", "拒绝不落终态")
            self.assertEqual(db.get(Question, QUESTION_A).content, minus_stem)
            self.assertEqual(db.get(Question, QUESTION_A).answer, "A")
            rows = (
                db.query(QuestionSourceCitation)
                .filter_by(question_id=QUESTION_A).all()
            )
            self.assertEqual(
                [(r.chunk_id, r.source_version_id) for r in rows],
                [(CHUNK_ID, VERSION_ID)],
                "旧摘录原样保留",
            )

            # c) 白名单内的排版变换（？→?）无引用接受成功，旧来源保留。
            item2 = self._submit(
                db, token_id, run_id, question_id=QUESTION_A, key="q117-d",
                kind="format_fix", with_citation=False,
                after_override={"content": "气温为 -5°C，是否低于零度?"},
            )
            accepted = ai_review.decide_proposal(
                db, item_id=int(item2.id), admin_user_id=ADMIN_ID, decision="accept"
            )
            self.assertTrue(accepted.ok)
            self.assertEqual(accepted.citations_copied, 0)
            self.assertEqual(accepted.citations_removed, 0, "无引用候选不得删除旧来源")
            self.assertEqual(
                db.get(Question, QUESTION_A).content, "气温为 -5°C，是否低于零度?"
            )
            rows = (
                db.query(QuestionSourceCitation)
                .filter_by(question_id=QUESTION_A).all()
            )
            self.assertEqual([r.chunk_id for r in rows], [CHUNK_ID])


if __name__ == "__main__":
    unittest.main()
