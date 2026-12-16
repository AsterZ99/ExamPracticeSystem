"""Q161 实机反馈修复的回归测试（SQLite 车道）。"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.api.v1.analysis import generate_mistake_bank
from app.api.v1.questions import deduplicate_questions
from app.api.v1.wrongs import retry_wrongs
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.user import User
from app.models.wrong import Wrong

from tests.ai.fixtures import sqlite_session


def _question(bank_id: int, content: str, *, type_: str = "single", answer: str = "A") -> Question:
    return Question(type=type_, content=content, options=["A", "B"], answer=answer, bank_id=bank_id)


class WrongsRetryBankTests(unittest.TestCase):
    def test_retry_filters_by_bank(self) -> None:
        with sqlite_session() as db:
            b1 = QuestionBank(name="b1", sort_order=0)
            b2 = QuestionBank(name="b2", sort_order=1)
            db.add_all([b1, b2])
            db.flush()
            q1 = _question(b1.id, "q1")
            q2 = _question(b2.id, "q2")
            db.add_all([q1, q2])
            db.add(User(username="u1", password_hash="x"))
            db.flush()
            db.add_all([Wrong(user_id=1, question_id=q1.id, mastered=False),
                        Wrong(user_id=1, question_id=q2.id, mastered=False)])
            db.commit()
            admin = SimpleNamespace(id=1, role="user")
            all_rows = retry_wrongs(user_id=1, bank_id=None, db=db, current_user=admin)
            only_b2 = retry_wrongs(user_id=1, bank_id=b2.id, db=db, current_user=admin)
            self.assertEqual({q.id for q in all_rows}, {q1.id, q2.id})
            self.assertEqual([q.id for q in only_b2], [q2.id])


class DedupFilterTests(unittest.TestCase):
    def test_dedup_respects_type_filter(self) -> None:
        with sqlite_session() as db:
            bank = QuestionBank(name="b", sort_order=0)
            db.add(bank)
            db.flush()
            db.add_all([
                _question(bank.id, "same", type_="single"),
                _question(bank.id, "same", type_="judge"),
                _question(bank.id, "same", type_="judge"),
            ])
            db.commit()
            all_groups = deduplicate_questions(bank_id=bank.id, confirm=False, type=None, tag=None, search=None, db=db, _=None)
            single_groups = deduplicate_questions(
                bank_id=bank.id, confirm=False, type="single", tag=None, search=None, db=db, _=None
            )
            judge_groups = deduplicate_questions(
                bank_id=bank.id, confirm=False, type="judge", tag=None, search=None, db=db, _=None
            )
            self.assertEqual(all_groups["duplicate_count"], 1)
            self.assertEqual(single_groups["duplicate_count"], 0)
            self.assertEqual(judge_groups["duplicate_count"], 1)


class AnalysisThresholdTests(unittest.TestCase):
    def test_generate_bank_uses_per_type_thresholds(self) -> None:
        with sqlite_session() as db:
            bank = QuestionBank(name="src", sort_order=0)
            db.add(bank)
            db.flush()
            q_single_ok = _question(bank.id, "s1", type_="single")
            q_single_no = _question(bank.id, "s2", type_="single")
            q_judge_ok = _question(bank.id, "j1", type_="judge", answer="正确")
            q_judge_no = _question(bank.id, "j2", type_="judge", answer="正确")
            db.add_all([q_single_ok, q_single_no, q_judge_ok, q_judge_no])
            db.commit()
            stats = {
                "correct_count": {q_single_ok.id: 2, q_single_no.id: 3, q_judge_ok.id: 2, q_judge_no.id: 5},
                "total_count": {q_single_ok.id: 10, q_single_no.id: 10, q_judge_ok.id: 10, q_judge_no.id: 10},
            }
            with patch("app.api.v1.analysis._collect_statistics", return_value=stats):
                created = generate_mistake_bank(
                    name="易错",
                    description="",
                    source_bank_id=bank.id,
                    threshold=0.4,
                    thresholds='{"single": 0.25, "judge": 0.45}',
                    max_questions=50,
                    db=db,
                    _=None,
                )
            selected = set(created.source_config["question_ids"])
            self.assertEqual(selected, {q_single_ok.id, q_judge_ok.id})
            self.assertEqual(created.source_config["thresholds"], {"single": 0.25, "judge": 0.45})


if __name__ == "__main__":
    unittest.main()
