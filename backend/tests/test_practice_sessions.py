import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from app.api.v1.practice_sessions import answer_practice_session_question, create_practice_session
from app.models.practice_session import PracticeSession
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.schemas.practice_session import PracticeAnswerCreate, PracticeSessionCreate


class _Query:
    def __init__(self, *, first_value=None, all_value=None, count_value=0):
        self.first_value = first_value
        self.all_value = all_value
        self.count_value = count_value
        self.locked = False
        self.updated = False

    def filter(self, *_args, **_kwargs):
        return self

    def with_for_update(self, *_args, **_kwargs):
        self.locked = True
        return self

    def update(self, *_args, **_kwargs):
        self.updated = True
        return 0

    def first(self):
        return self.first_value

    def all(self):
        return self.all_value if self.all_value is not None else []

    def count(self):
        return self.count_value


class _CreateDb:
    def __init__(self, candidates):
        self.candidates = candidates
        self.question_columns = None
        self.added = None
        self.commits = 0

    def query(self, model, *_columns):
        model_class = getattr(model, "class_", model)
        if model_class is QuestionBank:
            return _Query(first_value=SimpleNamespace(id=1))
        if model_class is PracticeSession:
            return _Query(count_value=0)
        if model_class is Question:
            self.question_columns = (model, *_columns)
            return _Query(all_value=self.candidates)
        raise AssertionError(f"unexpected query model: {model!r}")

    def add(self, value):
        self.added = value
        value.id = 101

    def commit(self):
        self.commits += 1

    def refresh(self, _value):
        return None


class _AnswerDb:
    def __init__(self, session, question):
        self.session = session
        self.question = question
        self.commits = 0
        self.rollbacks = 0
        self.session_query = _Query(first_value=session)
        self.question_query = _Query(first_value=question)

    def query(self, model, *_columns):
        model_class = getattr(model, "class_", model)
        if model_class is PracticeSession:
            return self.session_query
        if model_class is Question:
            return self.question_query
        raise AssertionError(f"unexpected query model: {model!r}")

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class PracticeSessionContractTests(unittest.TestCase):
    def test_create_default_session_does_not_select_options_or_answer(self):
        candidates = [SimpleNamespace(id=index, type="single") for index in range(1, 101)]
        db = _CreateDb(candidates)

        result = create_practice_session(
            body=PracticeSessionCreate(limit=50),
            user_id=7,
            db=db,
        )

        self.assertEqual(result.total, 50)
        self.assertIsNotNone(db.question_columns)
        selected_names = {
            getattr(column, "key", None)
            for column in db.question_columns
            if hasattr(column, "key")
        }
        self.assertNotIn("options", selected_names)
        self.assertNotIn("answer", selected_names)

    def test_single_answer_filter_keeps_metadata_out_of_candidate_query(self):
        candidates = [SimpleNamespace(id=index, type="single") for index in range(1, 11)]
        db = _CreateDb(candidates)

        create_practice_session(
            body=PracticeSessionCreate(limit=5, single_answer=["A"]),
            user_id=7,
            db=db,
        )

        selected_names = {
            getattr(column, "key", None)
            for column in db.question_columns
            if hasattr(column, "key")
        }
        self.assertNotIn("options", selected_names)
        self.assertNotIn("answer", selected_names)

    def test_session_answer_uses_server_event_id_and_one_commit(self):
        session = SimpleNamespace(
            id=12,
            user_id=7,
            mode="practice",
            status="active",
            expires_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
            question_ids=[9],
            config={"bank_id": None},
            answers={},
            last_access_at=None,
        )
        question = SimpleNamespace(
            id=9,
            type="single",
            answer="A",
            options=["A", "B"],
            explanation=None,
            # 模型新增解析来源列后，假对象必须同步，否则响应构造会 AttributeError。
            explanation_origin=None,
        )
        db = _AnswerDb(session, question)
        captured = {}
        fake_attempt = SimpleNamespace(
            answers={"9": "A"},
            question_snapshot=[{"id": 9, "correct": True}],
        )

        def fake_record(body, user_id, _db, *, event_id, commit):
            captured.update({"body": body, "user_id": user_id, "event_id": event_id, "commit": commit})
            return fake_attempt, True

        with patch("app.api.v1.analysis._record_practice_attempt", side_effect=fake_record), patch(
            "app.services.statistics_cache.invalidate_statistics_cache"
        ) as invalidate:
            result = answer_practice_session_question(
                session_id=12,
                body=PracticeAnswerCreate(question_id=9, user_answer="A", event_id="client-replaced"),
                user_id=7,
                db=db,
            )

        self.assertEqual(captured["event_id"], "practice-session-12-9")
        self.assertFalse(captured["commit"])
        self.assertEqual(db.commits, 1)
        self.assertEqual(db.rollbacks, 0)
        self.assertEqual(session.answers["9"], {"user_answer": "A", "correct": True})
        self.assertEqual(result.user_answer, "A")
        invalidate.assert_called_once()

    def test_session_answer_rolls_back_when_commit_fails(self):
        session = SimpleNamespace(
            id=13,
            user_id=7,
            mode="practice",
            status="active",
            expires_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
            question_ids=[10],
            config={"bank_id": None},
            answers={},
            last_access_at=None,
        )
        question = SimpleNamespace(
            id=10,
            type="single",
            answer="A",
            options=["A", "B"],
            explanation=None,
        )

        class FailingCommitDb(_AnswerDb):
            def commit(self):
                self.commits += 1
                raise RuntimeError("simulated transaction failure")

        db = FailingCommitDb(session, question)
        fake_attempt = SimpleNamespace(answers={"10": "A"}, question_snapshot=[{"id": 10, "correct": True}])
        with patch("app.api.v1.analysis._record_practice_attempt", return_value=(fake_attempt, True)), patch(
            "app.services.statistics_cache.invalidate_statistics_cache"
        ):
            with self.assertRaises(RuntimeError):
                answer_practice_session_question(
                    session_id=13,
                    body=PracticeAnswerCreate(question_id=10, user_answer="A"),
                    user_id=7,
                    db=db,
                )

        self.assertEqual(db.commits, 1)
        self.assertEqual(db.rollbacks, 1)


if __name__ == "__main__":
    unittest.main()
