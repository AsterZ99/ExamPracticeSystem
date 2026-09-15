"""Legacy/facts parity for bank-scoped ranking cards.

The ``bank_id=553`` release blocker stayed invisible because only the
answer-facts reader had coverage, while production actually serves the legacy
JSON reader (``STATISTICS_FACT_READS=false``).  The two readers disagreed about
whether a submitted white paper belongs to a bank:

* the legacy path asked "does this attempt contain an answered question from
  the bank", so a white paper was dropped from total/average score;
* the facts path used the Attempt's immutable ``bank_id_snapshot``.

These tests pin both readers to the same bank attribution and assert they
produce identical cards.  A white paper is the discriminating case, and the
last test reproduces the old "filter the bank by answered items" mistake to
prove the assertion can actually fail.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.rankings import _build_rankings, _build_rankings_from_facts_v2
from app.core.database import Base
from app.models.answer_fact import AnswerFact
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.practice_attempt import PracticeAttempt
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.services.history import historical_answered_items, record_bank_id

CARDS = ("total_score", "avg_score", "accuracy", "attempts", "supplements", "activity")


class RankingBankScopeTests(unittest.TestCase):
    """A white paper is a real exam and must survive bank scoping."""

    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.at = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)

        self.db.add_all([
            QuestionBank(id=1, name="Bank A"),
            QuestionBank(id=2, name="Bank B"),
            Question(id=1, type="single", content="Q1", options=["A", "B"], answer="A", bank_id=1),
            Question(id=2, type="single", content="Q2", options=["A", "B"], answer="B", bank_id=2),
            Exam(id=1, name="Exam A", question_ids=[1], bank_id=1),
            Exam(id=2, name="Exam B", question_ids=[2], bank_id=2),
        ])

        answered_snapshot = [{"id": 1, "type": "single", "answer": "A", "bank_id": 1, "bank_name": "Bank A"}]
        blank_snapshot = [{"id": 1, "type": "single", "answer": "A", "bank_id": 1, "bank_name": "Bank A"}]
        bank_b_snapshot = [{"id": 2, "type": "single", "answer": "B", "bank_id": 2, "bank_name": "Bank B"}]

        self.db.add_all([
            # Answered exam in Bank A.
            Attempt(
                id=10, user_id_snapshot=7, username_snapshot="student",
                exam_id=1, bank_id_snapshot=1, bank_name_snapshot="Bank A",
                answers={"1": "A"}, question_snapshot=answered_snapshot,
                score=20, total_score=20, timestamp=self.at,
            ),
            # Submitted white paper in the same bank: one exam, zero answers.
            Attempt(
                id=11, user_id_snapshot=7, username_snapshot="student",
                exam_id=1, bank_id_snapshot=1, bank_name_snapshot="Bank A",
                answers={}, question_snapshot=blank_snapshot,
                score=0, total_score=20, timestamp=self.at,
            ),
            # Answered exam in a different bank: must not leak into Bank A.
            Attempt(
                id=12, user_id_snapshot=8, username_snapshot="other",
                exam_id=2, bank_id_snapshot=2, bank_name_snapshot="Bank B",
                answers={"2": "B"}, question_snapshot=bank_b_snapshot,
                score=5, total_score=20, timestamp=self.at,
            ),
            # Practice session in Bank A.
            PracticeAttempt(
                id=20, user_id_snapshot=7, username_snapshot="student",
                bank_id=1, bank_id_snapshot=1, bank_name_snapshot="Bank A",
                answers={"1": "A"}, question_snapshot=answered_snapshot,
                correct_count=1, total_count=1, event_id="evt-20", timestamp=self.at,
            ),
            AnswerFact(
                id=1, source_type="exam", source_id=10, user_id_snapshot=7,
                username_snapshot="student", exam_id_snapshot=1, exam_name_snapshot="Exam A",
                bank_id_snapshot=1, bank_name_snapshot="Bank A", question_id_snapshot=1,
                question_type="single", is_correct=True, awarded_score=20, max_score=20,
                answered_at=self.at,
            ),
            AnswerFact(
                id=2, source_type="exam", source_id=12, user_id_snapshot=8,
                username_snapshot="other", exam_id_snapshot=2, exam_name_snapshot="Exam B",
                bank_id_snapshot=2, bank_name_snapshot="Bank B", question_id_snapshot=2,
                question_type="single", is_correct=True, awarded_score=5, max_score=20,
                answered_at=self.at,
            ),
            AnswerFact(
                id=3, source_type="practice", source_id=20, user_id_snapshot=7,
                username_snapshot="student", bank_id_snapshot=1, bank_name_snapshot="Bank A",
                question_id_snapshot=1, question_type="single", is_correct=True,
                awarded_score=0, max_score=None, answered_at=self.at,
            ),
        ])
        self.db.commit()

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    def _card(self, cards: dict, name: str) -> dict[str, dict]:
        return {row["username"]: row for row in cards[name]}

    def test_legacy_exam_card_counts_the_white_paper(self) -> None:
        result = self._card(_build_rankings(self.db, bank_id=1), "total_score")

        self.assertEqual(set(result), {"student"})
        self.assertEqual(result["student"]["detail"], "共2次考试")
        self.assertEqual(result["student"]["value"], 20)

    def test_facts_exam_card_counts_the_white_paper(self) -> None:
        result = self._card(_build_rankings_from_facts_v2(self.db, bank_id=1), "total_score")

        self.assertEqual(result["student"]["detail"], "共2次考试")
        self.assertEqual(result["student"]["value"], 20)

    def test_activity_is_answered_volume_only(self) -> None:
        # Attempt 10 contributes one answered item and the practice session
        # contributes one; the white paper contributes nothing.
        legacy_activity = self._card(_build_rankings(self.db, bank_id=1), "activity")
        facts_activity = self._card(_build_rankings_from_facts_v2(self.db, bank_id=1), "activity")

        self.assertEqual(legacy_activity["student"]["value"], 2)
        self.assertEqual(facts_activity["student"]["value"], 2)

    def test_other_bank_is_not_leaked_into_the_scope(self) -> None:
        legacy = self._card(_build_rankings(self.db, bank_id=1), "total_score")
        facts = self._card(_build_rankings_from_facts_v2(self.db, bank_id=1), "total_score")

        self.assertNotIn("other", legacy)
        self.assertNotIn("other", facts)

        bank_b = self._card(_build_rankings(self.db, bank_id=2), "total_score")
        self.assertEqual(bank_b["other"]["value"], 5)

    def test_both_readers_agree_on_every_card(self) -> None:
        for bank_id in (None, 1, 2):
            legacy = _build_rankings(self.db, bank_id=bank_id)
            facts = _build_rankings_from_facts_v2(self.db, bank_id=bank_id)
            with self.subTest(bank_id=bank_id):
                for card in CARDS:
                    self.assertEqual(legacy[card], facts[card], f"{card} differs for bank {bank_id}")

    def test_legacy_null_bank_snapshot_falls_back_to_the_live_exam(self) -> None:
        # Pre-migration 028 rows have no bank snapshot; they must still be
        # attributed through the live Exam rather than dropped from the scope.
        self.db.add(Attempt(
            id=13, user_id_snapshot=7, username_snapshot="student",
            exam_id=1, bank_id_snapshot=None, bank_name_snapshot=None,
            answers={}, question_snapshot=None,
            score=4, total_score=20, timestamp=self.at,
        ))
        self.db.commit()

        legacy = self._card(_build_rankings(self.db, bank_id=1), "total_score")
        facts = self._card(_build_rankings_from_facts_v2(self.db, bank_id=1), "total_score")

        self.assertEqual(legacy["student"]["detail"], "共3次考试")
        self.assertEqual(facts["student"]["detail"], "共3次考试")

    def test_old_answered_item_filter_would_disagree(self) -> None:
        """Mutation guard for the pre-fix bank rule.

        Re-implements the old rule - "an attempt belongs to the bank only if the
        bank contains one of its answered items" - and shows it counts one exam
        where the fixed reader counts two.  A regression that reintroduces the
        filter therefore fails ``test_legacy_exam_card_counts_the_white_paper``
        instead of slipping through as it did for ``bank_id=553``.
        """

        def answered_in_bank(attempt: Attempt, bank_id: int) -> bool:
            return any(
                record_bank_id(attempt, item) == bank_id
                for _, item, _, _ in historical_answered_items(attempt)
            )

        attempts = self.db.query(Attempt).all()
        old_rule_count = sum(1 for attempt in attempts if answered_in_bank(attempt, 1))

        self.assertEqual(old_rule_count, 1, "the old rule drops the white paper")
        legacy = self._card(_build_rankings(self.db, bank_id=1), "total_score")
        self.assertEqual(legacy["student"]["detail"], "共2次考试")


if __name__ == "__main__":
    unittest.main()
