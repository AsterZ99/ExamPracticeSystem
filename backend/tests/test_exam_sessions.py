import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.exam_session import ExamSession
from app.models.user import User
from app.models.wrong import Wrong
from app.services.exam_sessions import expire_active_sessions_once, finalize_exam_session
from app.api.v1.exams import save_exam_draft
from app.schemas.exam import ExamSessionDraft
from app.schemas.attempt import AttemptSubmit
from pydantic import ValidationError


class _Query:
    def __init__(self, result=None):
        self.result = result

    def filter(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def with_for_update(self, *_args, **_kwargs):
        return self

    def first(self):
        return self.result

    def all(self):
        return self.result if isinstance(self.result, list) else [self.result]

    def count(self):
        if isinstance(self.result, list):
            return len(self.result)
        return 1 if self.result is not None else 0


class _Db:
    def __init__(self, existing_attempt=None, wrong=None):
        self.existing_attempt = existing_attempt
        self.wrong = wrong
        self.added = []

    def query(self, model):
        if model is Attempt:
            return _Query(self.existing_attempt)
        if model is Wrong:
            return _Query(self.wrong)
        raise AssertionError(f"unexpected model: {model}")

    def add(self, value):
        self.added.append(value)

    def flush(self):
        for value in self.added:
            if isinstance(value, Attempt) and value.id is None:
                value.id = 42


class _WorkerDb(_Db):
    def __init__(self, session, exam, user):
        super().__init__()
        self.session = session
        self.exam = exam
        self.user = user
        self.commits = 0

    def query(self, model):
        if model is ExamSession:
            return _Query([self.session] if self.session.status == "active" else [])
        if model is ExamSession.id:
            return _Query([self.session] if self.session.status == "active" else [])
        if model is Exam:
            return _Query(self.exam)
        if model is User:
            return _Query(self.user)
        return super().query(model)

    def commit(self):
        self.commits += 1

    def rollback(self):
        return None

    def close(self):
        return None


class _DraftDb:
    def __init__(self, session):
        self.session = session
        self.commits = 0

    def query(self, _model):
        return _Query(self.session)

    def commit(self):
        self.commits += 1


class ExamSessionFinalizationTests(unittest.TestCase):
    def _session(self):
        return SimpleNamespace(
            id=9,
            exam_id=3,
            user_id=7,
            status="active",
            submitted_at=None,
            submission_reason=None,
            draft_answers={"1": "A"},
            question_ids=[1, 2],
            question_snapshot=[
                {
                    "id": 1,
                    "type": "single",
                    "content": "single",
                    "options": ["A", "B"],
                    "answer": "A",
                    "score": 40,
                    "explanation": None,
                },
                {
                    "id": 2,
                    "type": "multiple",
                    "content": "multiple",
                    "options": ["A", "B", "C"],
                    "answer": '["A", "C"]',
                    "score": 60,
                    "explanation": None,
                },
            ],
        )

    def test_finalized_answers_are_used_for_attempt_and_snapshot(self):
        db = _Db()
        session = self._session()
        exam = SimpleNamespace(id=3, name="Exam")
        user = SimpleNamespace(id=7, username="student")
        answers = {"1": "A", "2": ["C", "A"]}

        attempt = finalize_exam_session(
            db,
            session,
            exam=exam,
            user=user,
            submitted_answers=answers,
            reason="manual",
        )

        self.assertEqual(attempt.answers, answers)
        self.assertEqual(attempt.question_snapshot[0]["user_answer"], "A")
        self.assertEqual(attempt.question_snapshot[1]["user_answer"], ["C", "A"])
        self.assertEqual(attempt.score, 100)
        self.assertEqual(attempt.total_score, 100)
        self.assertEqual(session.status, "submitted")
        self.assertEqual(session.submission_reason, "manual")

    def test_finalization_is_idempotent_for_existing_attempt(self):
        existing = SimpleNamespace(
            id=11,
            timestamp=None,
            score=40,
            total_score=100,
            question_snapshot=[],
        )
        db = _Db(existing_attempt=existing)
        session = self._session()
        result = finalize_exam_session(
            db,
            session,
            exam=SimpleNamespace(id=3, name="Exam"),
            user=SimpleNamespace(id=7, username="student"),
            submitted_answers={"1": "A"},
            reason="timeout",
        )

        self.assertIs(result, existing)
        self.assertEqual(session.status, "submitted")
        self.assertEqual(session.submission_reason, "timeout")
        self.assertEqual(db.added, [])

    def test_legacy_multiple_answer_string_is_still_graded(self):
        db = _Db()
        session = self._session()
        attempt = finalize_exam_session(
            db,
            session,
            exam=SimpleNamespace(id=3, name="Exam"),
            user=SimpleNamespace(id=7, username="student"),
            submitted_answers={"2": "A,C"},
            reason="timeout",
        )

        self.assertEqual(attempt.score, 60)
        self.assertEqual(attempt.answers["2"], "A,C")

    def test_fact_dual_write_is_opt_in_and_uses_finalized_snapshot(self):
        db = _Db()
        session = self._session()
        with patch("app.services.exam_sessions.settings.STATISTICS_FACT_WRITES", True):
            finalize_exam_session(
                db,
                session,
                exam=SimpleNamespace(id=3, name="Exam"),
                user=SimpleNamespace(id=7, username="student"),
                submitted_answers={"1": "A", "2": ["C", "A"]},
                reason="manual",
            )

        facts = [item for item in db.added if item.__class__.__name__ == "AnswerFact"]
        self.assertEqual(len(facts), 2)
        self.assertEqual({fact.question_id_snapshot for fact in facts}, {1, 2})
        self.assertTrue(all(fact.source_type == "exam" for fact in facts))

    def test_expiry_worker_finalizes_due_session(self):
        session = self._session()
        db = _WorkerDb(
            session,
            SimpleNamespace(id=3, name="Exam"),
            SimpleNamespace(id=7, username="student"),
        )

        # The canary enables facts dual-write globally; this contract test
        # only asserts worker Attempt/lifecycle behaviour.
        with patch("app.services.exam_sessions.settings.STATISTICS_FACT_WRITES", False), patch(
            "app.services.exam_sessions.SessionLocal", return_value=db
        ):
            finalized = expire_active_sessions_once()

        self.assertEqual(finalized, 1)
        self.assertEqual(session.status, "submitted")
        self.assertEqual(session.submission_reason, "timeout")
        self.assertEqual(len(db.added), 1)

    def test_stale_draft_revision_returns_conflict_without_overwrite(self):
        session = self._session()
        session.revision = 4
        session.expires_at = datetime(2099, 1, 1, tzinfo=timezone.utc)
        original_answers = dict(session.draft_answers)
        original_marks = [2]
        session.marked_question_ids = original_marks
        db = _DraftDb(session)

        with self.assertRaises(HTTPException) as raised:
            save_exam_draft(
                exam_id=3,
                session_id=9,
                body=ExamSessionDraft(
                    answers={"1": "B"},
                    marked_question_ids=[],
                    expected_revision=3,
                ),
                user_id=7,
                db=db,
            )

        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(raised.exception.detail["code"], "DRAFT_CONFLICT")
        self.assertEqual(raised.exception.detail["context"]["server_revision"], 4)
        self.assertEqual(session.draft_answers, original_answers)
        self.assertEqual(session.marked_question_ids, original_marks)
        self.assertEqual(db.commits, 0)

    def test_successful_draft_replaces_payload_and_increments_revision(self):
        session = self._session()
        session.revision = 4
        session.expires_at = datetime(2099, 1, 1, tzinfo=timezone.utc)
        db = _DraftDb(session)

        result = save_exam_draft(
            exam_id=3,
            session_id=9,
            body=ExamSessionDraft(
                answers={"2": ["A", "C"]},
                marked_question_ids=[2],
                expected_revision=4,
            ),
            user_id=7,
            db=db,
        )

        self.assertEqual(result.revision, 5)
        self.assertEqual(session.draft_answers, {"2": ["A", "C"]})
        self.assertEqual(session.marked_question_ids, [2])
        self.assertEqual(db.commits, 1)

    def test_submit_revision_is_required_and_non_negative(self):
        with self.assertRaises(ValidationError):
            AttemptSubmit(session_id=9, question_ids=[1], answers={})
        with self.assertRaises(ValidationError):
            AttemptSubmit(session_id=9, question_ids=[1], answers={}, expected_revision=-1)
        payload = AttemptSubmit(session_id=9, question_ids=[1], answers={}, expected_revision=0)
        self.assertEqual(payload.expected_revision, 0)


if __name__ == "__main__":
    unittest.main()
