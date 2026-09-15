"""Real-PostgreSQL concurrency contracts for the R4 release gate.

The suite is intentionally opt-in.  Set ``INTEGRATION_DATABASE_URL`` (and
``DATABASE_URL`` to the same isolated database) before running it; the normal
unit-test job never touches the business database.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import os
import threading
import unittest
import uuid

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.api.v1.exams import submit_exam
from app.api.v1.practice_sessions import (
    answer_practice_session_question,
    create_practice_session,
)
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.time import now_beijing
from app.models.answer_fact import AnswerFact
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.exam_session import ExamSession
from app.models.practice_attempt import PracticeAttempt
from app.models.practice_session import PracticeSession
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.user import User
from app.models.wrong import Wrong
from app.schemas.attempt import AttemptSubmit
from app.schemas.practice_session import PracticeAnswerCreate, PracticeSessionCreate
from app.services.exam_sessions import expire_active_sessions_once
from app.services.postgres_locks import (
    PRACTICE_SESSION_LOCK_NAMESPACE,
    acquire_advisory_xact_lock,
)


@unittest.skipUnless(
    os.getenv("INTEGRATION_DATABASE_URL"),
    "set INTEGRATION_DATABASE_URL to run PostgreSQL concurrency tests",
)
class PostgresConcurrencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db = SessionLocal()
        if getattr(getattr(cls.db.bind, "dialect", None), "name", None) != "postgresql":
            cls.db.close()
            raise unittest.SkipTest("R4 tests require PostgreSQL")
        cls.prefix = f"r4_{uuid.uuid4().hex[:12]}"
        cls.user = User(
            username=f"{cls.prefix}_user",
            password_hash="integration-test-only",
            must_change_password=False,
        )
        cls.other_users = [
            User(
                username=f"{cls.prefix}_other_{index}",
                password_hash="integration-test-only",
                must_change_password=False,
            )
            for index in range(20)
        ]
        # Two dedicated users keep the 20-session worker test exact: the
        # finalize/answer races below must not leave an extra active session
        # that the concurrent sweep would also claim.
        cls.race_user = User(
            username=f"{cls.prefix}_race",
            password_hash="integration-test-only",
            must_change_password=False,
        )
        cls.answer_user = User(
            username=f"{cls.prefix}_answer",
            password_hash="integration-test-only",
            must_change_password=False,
        )
        cls.bank = QuestionBank(name=f"{cls.prefix}_bank", description="R4 isolated")
        cls.db.add_all([cls.user, *cls.other_users, cls.race_user, cls.answer_user, cls.bank])
        cls.db.flush()
        cls.question = Question(
            type="single",
            content="R4 integration question",
            options=["A", "B"],
            answer="A",
            bank_id=cls.bank.id,
        )
        cls.db.add(cls.question)
        cls.db.flush()
        cls.exam = Exam(
            name=f"{cls.prefix}_exam",
            question_ids=[cls.question.id],
            question_score_map={str(cls.question.id): 100},
            bank_id=cls.bank.id,
            creator_id=cls.user.id,
            visibility="private",
        )
        cls.db.add(cls.exam)
        # ``submit_exam`` enforces exam visibility, and the manual-submit race
        # runs as another user, so the race exam is shared.
        cls.race_exam = Exam(
            name=f"{cls.prefix}_race_exam",
            question_ids=[cls.question.id],
            question_score_map={str(cls.question.id): 100},
            bank_id=cls.bank.id,
            creator_id=cls.user.id,
            visibility="shared",
        )
        cls.db.add(cls.race_exam)
        cls.db.commit()
        cls.user_id = int(cls.user.id)
        cls.other_user_ids = [int(user.id) for user in cls.other_users]
        cls.race_user_id = int(cls.race_user.id)
        cls.answer_user_id = int(cls.answer_user.id)
        cls.bank_id = int(cls.bank.id)
        cls.question_id = int(cls.question.id)
        cls.exam_id = int(cls.exam.id)
        cls.race_exam_id = int(cls.race_exam.id)
        cls.db.close()

    @classmethod
    def tearDownClass(cls) -> None:
        # Keep the isolated rows for post-run inspection.  CI's disposable
        # database is discarded with the job; local operators can diagnose
        # failed sessions by the unique ``r4_*`` prefix.
        if getattr(cls, "db", None) is not None:
            cls.db.close()

    def _new_db(self):
        return SessionLocal()

    def _session(self, user_id: int, *, malformed: bool = False, answer: str = "A") -> ExamSession:
        now = now_beijing()
        question_ids = [] if malformed else [self.question_id]
        snapshot = [] if malformed else [{
            "id": self.question_id,
            "type": "single",
            "content": "R4 integration question",
            "options": ["A", "B"],
            "answer": "A",
            "score": 100,
        }]
        return ExamSession(
            user_id=user_id,
            exam_id=self.exam_id,
            question_ids=question_ids,
            question_snapshot=snapshot,
            status="active",
            draft_answers={} if malformed else {str(self.question_id): answer},
            expires_at=now - timedelta(minutes=1),
        )

    def test_two_workers_finalize_twenty_sessions_once(self):
        """AC-REV4-17: two workers settle 20 sessions with facts writes enabled.

        The previous version forced ``STATISTICS_FACT_WRITES`` off, so it could
        not observe whether the immutable facts and the Wrong bookkeeping were
        written exactly once - it only proved 20 Attempt rows existed.  Ten
        sessions answer correctly and ten incorrectly, so both branches of the
        Wrong update are exercised, and a repeat sweep must add nothing.
        """
        db = self._new_db()
        # Migration 022 deliberately allows one active session per
        # user/exam, so use 20 isolated users while still exercising two
        # workers claiming rows concurrently.
        answers = {
            user_id: ("A" if index % 2 == 0 else "B")
            for index, user_id in enumerate(self.other_user_ids)
        }
        sessions = [self._session(user_id, answer=answers[user_id]) for user_id in self.other_user_ids]
        db.add_all(sessions)
        db.commit()
        session_ids = [int(session.id) for session in sessions]
        db.close()

        correct_users = {user_id for user_id, answer in answers.items() if answer == "A"}
        wrong_users = set(self.other_user_ids) - correct_users

        original_writes = settings.STATISTICS_FACT_WRITES
        settings.STATISTICS_FACT_WRITES = True
        try:
            barrier = threading.Barrier(2)

            def worker() -> int:
                barrier.wait(timeout=10)
                return expire_active_sessions_once(now=now_beijing())

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [future.result(timeout=60) for future in (pool.submit(worker), pool.submit(worker))]

            db = self._new_db()
            try:
                attempts = db.query(Attempt).filter(Attempt.session_id.in_(session_ids)).all()
                statuses = db.query(ExamSession.status).filter(ExamSession.id.in_(session_ids)).all()
                attempt_ids = [int(attempt.id) for attempt in attempts]
                fact_rows = (
                    db.query(AnswerFact.source_id, AnswerFact.question_id_snapshot)
                    .filter(AnswerFact.source_type == "exam", AnswerFact.source_id.in_(attempt_ids))
                    .all()
                )
                wrongs = (
                    db.query(Wrong.user_id, Wrong.wrong_count)
                    .filter(Wrong.user_id.in_(self.other_user_ids), Wrong.question_id == self.question_id)
                    .all()
                )
                counts_before = (len(attempts), len(fact_rows), len(wrongs))
            finally:
                db.close()

            # A sweep with no work left must be a true no-op.
            self.assertEqual(expire_active_sessions_once(now=now_beijing()), 0)
            db = self._new_db()
            try:
                repeat_counts = (
                    db.query(Attempt).filter(Attempt.session_id.in_(session_ids)).count(),
                    db.query(AnswerFact)
                    .filter(AnswerFact.source_type == "exam", AnswerFact.source_id.in_(attempt_ids))
                    .count(),
                    db.query(Wrong)
                    .filter(Wrong.user_id.in_(self.other_user_ids), Wrong.question_id == self.question_id)
                    .count(),
                )
            finally:
                db.close()
        finally:
            settings.STATISTICS_FACT_WRITES = original_writes

        self.assertEqual(sum(results), 20)
        self.assertEqual(len(attempts), 20)
        self.assertEqual(len({attempt.session_id for attempt in attempts}), 20, "one attempt per session")
        self.assertTrue(all(status == "submitted" for (status,) in statuses))

        # Exactly one immutable fact per answered item, and no duplicate pair.
        self.assertEqual(len(fact_rows), 20, "each answered question needs exactly one fact row")
        self.assertEqual(len(set(fact_rows)), 20, "a fact row must not be written twice")

        # Wrong bookkeeping touched exactly the users who answered incorrectly,
        # and each of them exactly once.
        self.assertEqual(
            {int(user_id) for user_id, _count in wrongs},
            wrong_users,
            "Wrong must cover the incorrect answers only",
        )
        self.assertEqual([int(count) for _user_id, count in wrongs], [1] * len(wrongs))

        self.assertEqual(repeat_counts, counts_before, "a repeat sweep must not duplicate writes")

    def test_retryable_failure_recovers_on_the_next_sweep(self):
        """AC-REV4-18: a transient database error must not quarantine a session.

        The previous evidence used a permanently malformed session, which the
        worker quarantines as ``expired`` - that proves failure isolation, not
        recovery.  Here the first settlement attempt raises a retryable
        ``OperationalError`` (injected at the finalize seam): the session must
        stay ``active`` rather than being quarantined, the rest of the batch
        must still finish, and the **next** sweep must settle it.
        """

        db = self._new_db()
        # The faulty row is inserted first so it is claimed first (the sweep
        # orders by ascending id); the batch must then continue past it.
        faulty = self._session(self.other_user_ids[2])
        db.add(faulty)
        db.flush()
        faulty_id = int(faulty.id)
        healthy = [self._session(user_id) for user_id in self.other_user_ids[:2]]
        db.add_all(healthy)
        db.commit()
        healthy_ids = [int(session.id) for session in healthy]
        db.close()

        import app.services.exam_sessions as sessions_module

        real_finalize = sessions_module.finalize_exam_session
        raised: list[int] = []

        def flaky_finalize(db_arg, exam_session, **kwargs):
            if int(exam_session.id) == faulty_id and not raised:
                raised.append(faulty_id)
                raise OperationalError(
                    "SELECT 1",
                    None,
                    Exception("simulated transient connection failure"),
                )
            return real_finalize(db_arg, exam_session, **kwargs)

        sessions_module.finalize_exam_session = flaky_finalize
        try:
            finalized = expire_active_sessions_once(now=now_beijing())
        finally:
            sessions_module.finalize_exam_session = real_finalize

        self.assertEqual(raised, [faulty_id], "the transient failure must have been injected once")
        self.assertEqual(
            finalized,
            len(healthy_ids),
            "one transient failure must not stop the rest of the sweep",
        )

        db = self._new_db()
        try:
            faulty_status = db.query(ExamSession.status).filter(ExamSession.id == faulty_id).scalar()
            healthy_attempts = db.query(Attempt).filter(Attempt.session_id.in_(healthy_ids)).count()
        finally:
            db.close()
        self.assertEqual(
            faulty_status,
            "active",
            "a retryable failure must be retried, not quarantined as expired",
        )
        self.assertEqual(healthy_attempts, len(healthy_ids))

        # Next sweep: the failed session is retried and settled.
        self.assertEqual(expire_active_sessions_once(now=now_beijing()), 1)

        db = self._new_db()
        try:
            faulty_status = db.query(ExamSession.status).filter(ExamSession.id == faulty_id).scalar()
            faulty_attempts = db.query(Attempt).filter(Attempt.session_id == faulty_id).all()
        finally:
            db.close()
        self.assertEqual(faulty_status, "submitted")
        self.assertEqual(len(faulty_attempts), 1, "recovery must settle the session exactly once")

    def test_failed_session_is_quarantined_and_next_session_recovers(self):
        db = self._new_db()
        malformed = self._session(self.other_user_ids[0], malformed=True)
        valid = self._session(self.other_user_ids[1])
        db.add_all([malformed, valid])
        db.commit()
        malformed_id, valid_id = int(malformed.id), int(valid.id)
        db.close()

        expire_active_sessions_once(now=now_beijing())
        db = self._new_db()
        self.assertEqual(db.query(ExamSession.status).filter(ExamSession.id == malformed_id).scalar(), "expired")
        self.assertEqual(db.query(ExamSession.status).filter(ExamSession.id == valid_id).scalar(), "submitted")
        self.assertIsNotNone(db.query(Attempt).filter(Attempt.session_id == valid_id).first())
        db.close()

    def test_advisory_lock_uses_the_declared_namespace(self):
        """AC-REV4-20: the lock must be taken in an explicit namespace.

        PostgreSQL reports the two-integer form in ``pg_locks`` as
        ``classid`` = namespace, ``objid`` = key and ``objsubid`` = 2, while the
        bare ``pg_advisory_xact_lock(bigint)`` form appears as
        ``objsubid`` = 1 with the key split across ``classid``/``objid``.  So a
        regression back to the bare user-id lock is detectable here, instead of
        silently sharing one key space with every other module.
        """
        db = self._new_db()
        try:
            self.assertTrue(
                acquire_advisory_xact_lock(db, PRACTICE_SESSION_LOCK_NAMESPACE, self.user_id),
                "the integration database must be PostgreSQL",
            )
            rows = db.execute(
                text(
                    "SELECT classid, objid, objsubid FROM pg_locks "
                    "WHERE locktype = 'advisory' AND pid = pg_backend_pid()"
                )
            ).all()
        finally:
            db.rollback()
            db.close()
        held = {(int(classid), int(objid), int(objsubid)) for classid, objid, objsubid in rows}
        self.assertIn(
            (PRACTICE_SESSION_LOCK_NAMESPACE, self.user_id, 2),
            held,
            "the lock must be held as (namespace, key), not as a bare key",
        )
        bare = {(classid, objid) for classid, objid, objsubid in held if objsubid == 1}
        self.assertNotIn(
            (0, self.user_id),
            bare,
            "no bare single-key advisory lock may be taken for the same user id",
        )

    def test_manual_submit_and_expiry_worker_settle_once(self):
        """AC-REV4-19: manual submit vs worker race yields one settlement."""
        db = self._new_db()
        session = ExamSession(
            user_id=self.race_user_id,
            exam_id=self.race_exam_id,
            question_ids=[self.question_id],
            question_snapshot=[{
                "id": self.question_id,
                "type": "single",
                "content": "R4 integration question",
                "options": ["A", "B"],
                "answer": "A",
                "score": 100,
            }],
            status="active",
            draft_answers={str(self.question_id): "A"},
            expires_at=now_beijing() - timedelta(minutes=1),
        )
        db.add(session)
        db.commit()
        session_id = int(session.id)
        db.close()

        barrier = threading.Barrier(2)

        def manual_submit():
            own = self._new_db()
            try:
                barrier.wait(timeout=20)
                result = submit_exam(
                    self.race_exam_id,
                    AttemptSubmit(
                        answers={str(self.question_id): "B"},
                        question_ids=[self.question_id],
                        session_id=session_id,
                        expected_revision=0,
                    ),
                    user_id=self.race_user_id,
                    db=own,
                )
                return ("ok", result.score)
            except HTTPException as exc:
                own.rollback()
                return (exc.status_code, None)
            except Exception as exc:  # pragma: no cover - surfaced via assertion
                own.rollback()
                return (type(exc).__name__, str(exc))
            finally:
                own.close()

        def worker():
            barrier.wait(timeout=20)
            return ("ok", expire_active_sessions_once(now=now_beijing()))

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = (pool.submit(manual_submit), pool.submit(worker))
            outcomes = [future.result(timeout=60) for future in futures]

        # The worker may legitimately lose the race or find nothing to do, and
        # the manual submit may legitimately observe the already-finalized
        # session; what may never happen is an unexpected error.
        for status, detail in outcomes:
            self.assertIn(status, ("ok", 409), f"unexpected outcome: {status} {detail!r}")

        db = self._new_db()
        try:
            attempts = db.query(Attempt).filter(Attempt.session_id == session_id).all()
            status, reason = db.query(
                ExamSession.status, ExamSession.submission_reason
            ).filter(ExamSession.id == session_id).one()
        finally:
            db.close()
        self.assertEqual(len(attempts), 1, "a manual/worker race must settle exactly once")
        self.assertEqual(status, "submitted")
        self.assertEqual(int(attempts[0].score or 0), 100)
        self.assertEqual(int(attempts[0].total_score or 0), 100)
        self.assertIn(reason, ("manual", "timeout"))

    def test_same_question_answered_concurrently_is_recorded_once(self):
        """AC-REV4-20: concurrent answers to one question stay idempotent."""
        db = self._new_db()
        original_writes = settings.STATISTICS_FACT_WRITES
        settings.STATISTICS_FACT_WRITES = True
        try:
            created = create_practice_session(
                PracticeSessionCreate(mode="practice", bank_id=self.bank_id, limit=1),
                user_id=self.answer_user_id,
                db=db,
            )
            session_id = created.practice_session_id
        finally:
            settings.STATISTICS_FACT_WRITES = original_writes
            db.close()

        barrier = threading.Barrier(20)
        original_writes = settings.STATISTICS_FACT_WRITES
        settings.STATISTICS_FACT_WRITES = True

        def answer(_index: int):
            own = self._new_db()
            try:
                barrier.wait(timeout=30)
                return answer_practice_session_question(
                    session_id,
                    PracticeAnswerCreate(question_id=self.question_id, user_answer="B"),
                    user_id=self.answer_user_id,
                    db=own,
                )
            except Exception as exc:  # pragma: no cover - surfaced via assertion
                own.rollback()
                return exc
            finally:
                own.close()

        try:
            with ThreadPoolExecutor(max_workers=20) as pool:
                results = list(pool.map(answer, range(20)))
        finally:
            settings.STATISTICS_FACT_WRITES = original_writes

        errors = [item for item in results if isinstance(item, Exception)]
        self.assertEqual(
            [f"{type(item).__name__}: {item}" for item in errors],
            [],
            "no concurrent answer may fail",
        )
        self.assertTrue(all(item.correct is False for item in results))

        event_id = f"practice-session-{session_id}-{self.question_id}"
        db = self._new_db()
        try:
            attempts = db.query(PracticeAttempt).filter(PracticeAttempt.event_id == event_id).all()
            wrongs = db.query(Wrong).filter(
                Wrong.user_id == self.answer_user_id,
                Wrong.question_id == self.question_id,
            ).all()
            facts = (
                db.query(AnswerFact)
                .filter(
                    AnswerFact.source_type == "practice",
                    AnswerFact.source_id == int(attempts[0].id),
                )
                .all()
                if attempts else []
            )
        finally:
            db.close()
        self.assertEqual(len(attempts), 1, "one session/question pair must produce one PracticeAttempt")
        self.assertEqual(len(wrongs), 1, "one session/question pair must produce one Wrong row")
        self.assertEqual(len(facts), 1, "one session/question pair must produce one AnswerFact")
        self.assertFalse(bool(facts[0].is_correct))

    def test_practice_session_limit_is_serialized_per_user(self):
        def create_for(user_id: int):
            db = self._new_db()
            try:
                result = create_practice_session(
                    PracticeSessionCreate(mode="practice", bank_id=self.bank_id, limit=1),
                    user_id=user_id,
                    db=db,
                )
                return ("ok", result.practice_session_id)
            except HTTPException as exc:
                db.rollback()
                return (exc.status_code, None)
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=20) as pool:
            same_user = list(pool.map(lambda _index: create_for(self.user_id), range(20)))
        successes = [item for item in same_user if item[0] == "ok"]
        conflicts = [item for item in same_user if item[0] == 409]
        self.assertLessEqual(len(successes), settings.PRACTICE_SESSION_MAX_ACTIVE)
        self.assertEqual(len(conflicts), 20 - len(successes))

        with ThreadPoolExecutor(max_workers=20) as pool:
            different_users = list(pool.map(create_for, self.other_user_ids))
        self.assertEqual(sum(item[0] == "ok" for item in different_users), 20)
        self.assertEqual(sum(item[0] == 409 for item in different_users), 0)

        db = self._new_db()
        active_by_user = db.query(PracticeSession.user_id, PracticeSession.id).filter(
            PracticeSession.user_id.in_([self.user_id, *self.other_user_ids]),
            PracticeSession.status == "active",
        ).all()
        self.assertLessEqual(sum(user_id == self.user_id for user_id, _session_id in active_by_user), settings.PRACTICE_SESSION_MAX_ACTIVE)
        db.close()


if __name__ == "__main__":
    unittest.main()
