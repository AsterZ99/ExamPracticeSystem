import unittest
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.answer_fact import AnswerFact
from app.models.attempt import Attempt
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.api.v1.rankings import _build_rankings_from_facts_v2
from app.services.statistics_facts import collect_statistics_from_facts


class StatisticsFactsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.db.add_all([
            QuestionBank(id=1, name="Bank A"),
            Question(id=1, type="single", content="Q1", answer="A", bank_id=1),
        ])
        timestamp = datetime.now(timezone.utc)
        self.db.add_all([
            # A white paper has no answer facts, but remains an exam-level
            # attempt and must be counted by the facts reader.
            Attempt(
                id=99,
                user_id_snapshot=9,
                username_snapshot="blank",
                exam_id=3,
                answers={},
                score=0,
                total_score=20,
                bank_id_snapshot=1,
                bank_name_snapshot="Bank A",
                timestamp=timestamp,
            ),
            Attempt(
                id=10,
                user_id_snapshot=7,
                username_snapshot="student",
                exam_id=3,
                answers={"1": "A"},
                score=20,
                total_score=20,
                bank_id_snapshot=1,
                bank_name_snapshot="Bank A",
                timestamp=timestamp,
            ),
            AnswerFact(
                id=1,
                source_type="exam", source_id=10, user_id_snapshot=7,
                username_snapshot="student", exam_id_snapshot=3,
                exam_name_snapshot="Exam", bank_id_snapshot=1,
                bank_name_snapshot="Bank A", question_id_snapshot=1,
                content_snapshot="Historical Q1",
                question_type="single", is_correct=True, awarded_score=20,
                max_score=20, answered_at=timestamp,
            ),
            AnswerFact(
                id=2,
                source_type="practice", source_id=11, user_id_snapshot=8,
                username_snapshot="alice", bank_id_snapshot=1,
                bank_name_snapshot="Bank A", question_id_snapshot=1,
                question_type="single", is_correct=False, awarded_score=0,
                max_score=None, answered_at=timestamp,
            ),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_grouped_counts_and_distinct_users(self):
        result = collect_statistics_from_facts(self.db, bank_id=1)

        self.assertEqual(result["total_count"], {1: 2})
        self.assertEqual(result["correct_count"], {1: 1})
        self.assertEqual(result["wrong_user_counts"][1], 1)
        self.assertEqual(result["type_stats"]["single"], {"total": 2, "correct": 1})
        self.assertEqual(result["exam_attempts"], 2)
        self.assertEqual(result["practice_items"], 1)
        self.assertEqual(result["active_user_count"], 2)
        self.assertEqual(result["metadata"][1]["content"], "Historical Q1")

    def test_distinct_user_count_matches_the_legacy_key_classes(self):
        """The SQL count must equal ``len({id or name})`` for the same rows."""

        timestamp = datetime.now(timezone.utc)
        # A second wrong answer from the same user must not raise the count.
        self.db.add(AnswerFact(
            id=3, source_type="practice", source_id=12, user_id_snapshot=8,
            username_snapshot="alice", bank_id_snapshot=1,
            bank_name_snapshot="Bank A", question_id_snapshot=1,
            question_type="single", is_correct=False, awarded_score=0,
            max_score=None, answered_at=timestamp,
        ))
        # A legacy row with no immutable id is identified by its name.
        self.db.add(AnswerFact(
            id=4, source_type="practice", source_id=13, user_id_snapshot=None,
            username_snapshot="legacy", bank_id_snapshot=1,
            bank_name_snapshot="Bank A", question_id_snapshot=1,
            question_type="single", is_correct=False, awarded_score=0,
            max_score=None, answered_at=timestamp,
        ))
        # Two id-less, nameless rows share one anonymous key.
        for fact_id, source_id in ((5, 15), (6, 16)):
            self.db.add(AnswerFact(
                id=fact_id, source_type="practice", source_id=source_id, user_id_snapshot=None,
                username_snapshot=None, bank_id_snapshot=1,
                bank_name_snapshot="Bank A", question_id_snapshot=1,
                question_type="single", is_correct=False, awarded_score=0,
                max_score=None, answered_at=timestamp,
            ))
        self.db.commit()

        result = collect_statistics_from_facts(self.db, bank_id=1)

        # {8, "legacy", None} - the id, the name and the anonymous bucket.
        self.assertEqual(result["wrong_user_counts"][1], 3)
        # Active users cover every fact, so the correct answer's user 7 joins
        # the three wrong-answer identities above.
        self.assertEqual(result["active_user_count"], 4)

    def test_ranking_facts_path_counts_white_exam_from_scalar_attempt(self):
        result = _build_rankings_from_facts_v2(self.db, bank_id=1)
        by_name = {row["username"]: row for row in result["total_score"]}
        self.assertEqual(by_name["student"]["value"], 20)
        self.assertEqual(by_name["blank"]["value"], 0)
        self.assertIn("共1次考试", by_name["student"]["detail"])

    def test_exam_score_cards_group_scalar_attempts_without_json_projection(self):
        self.db.add(Attempt(
            id=11,
            user_id_snapshot=7,
            username_snapshot="student",
            exam_id=3,
            answers={},
            score=10,
            total_score=20,
            bank_id_snapshot=1,
            bank_name_snapshot="Bank A",
            timestamp=datetime.now(timezone.utc),
        ))
        self.db.commit()

        result = _build_rankings_from_facts_v2(self.db, bank_id=1)
        total = {row["username"]: row for row in result["total_score"]}
        average = {row["username"]: row for row in result["avg_score"]}
        self.assertEqual(total["student"]["value"], 30)
        self.assertEqual(average["student"]["value"], 15.0)


if __name__ == "__main__":
    unittest.main()
