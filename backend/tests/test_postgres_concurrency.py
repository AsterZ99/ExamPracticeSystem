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

from app.api.v1.practice_sessions import create_practice_session
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.time import now_beijing
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.exam_session import ExamSession
from app.models.practice_session import PracticeSession
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.user import User
from app.schemas.practice_session import PracticeSessionCreate
from app.services.exam_sessions import expire_active_sessions_once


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
        cls.bank = QuestionBank(name=f"{cls.prefix}_bank", description="R4 isolated")
        cls.db.add_all([cls.user, *cls.other_users, cls.bank])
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
        cls.db.commit()
        cls.user_id = int(cls.user.id)
        cls.other_user_ids = [int(user.id) for user in cls.other_users]
        cls.bank_id = int(cls.bank.id)
        cls.question_id = int(cls.question.id)
        cls.exam_id = int(cls.exam.id)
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

    def _session(self, user_id: int, *, malformed: bool = False) -> ExamSession:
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
            draft_answers={} if malformed else {str(self.question_id): "A"},
            expires_at=now - timedelta(minutes=1),
        )

    def test_two_workers_finalize_twenty_sessions_once(self):
        db = self._new_db()
        # Migration 022 deliberately allows one active session per
        # user/exam, so use 20 isolated users while still exercising two
        # workers claiming rows concurrently.
        sessions = [self._session(user_id) for user_id in self.other_user_ids]
        db.add_all(sessions)
        db.commit()
        session_ids = [int(session.id) for session in sessions]
        db.close()

        original_writes = settings.STATISTICS_FACT_WRITES
        settings.STATISTICS_FACT_WRITES = False
        try:
            barrier = threading.Barrier(2)

            def worker() -> int:
                barrier.wait(timeout=10)
                return expire_active_sessions_once(now=now_beijing())

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = [future.result(timeout=30) for future in (pool.submit(worker), pool.submit(worker))]
        finally:
            settings.STATISTICS_FACT_WRITES = original_writes

        db = self._new_db()
        attempts = db.query(Attempt).filter(Attempt.session_id.in_(session_ids)).all()
        statuses = db.query(ExamSession.status).filter(ExamSession.id.in_(session_ids)).all()
        self.assertEqual(sum(results), 20)
        self.assertEqual(len(attempts), 20)
        self.assertEqual(len({attempt.session_id for attempt in attempts}), 20)
        self.assertTrue(all(status == "submitted" for (status,) in statuses))
        db.close()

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
