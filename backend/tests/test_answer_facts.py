import os
import unittest
from datetime import datetime, timezone

os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

from app.services.answer_facts import build_answer_facts


class AnswerFactsTests(unittest.TestCase):
    def test_unanswered_items_are_not_counted(self):
        rows = build_answer_facts(
            source_type="exam",
            source_id=10,
            items=[
                {"id": 1, "type": "single", "user_answer": "", "correct": False, "score": 20},
                {"id": 2, "type": "single", "user_answer": "A", "correct": True, "score": 20},
            ],
            answered_at=datetime.now(timezone.utc),
            user_id=7,
            username="student",
            exam_id=3,
            exam_name="Exam",
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].question_id_snapshot, 2)
        self.assertEqual(rows[0].awarded_score, 20)
        self.assertEqual(rows[0].max_score, 20)

    def test_duplicate_question_snapshot_is_ignored(self):
        rows = build_answer_facts(
            source_type="practice",
            source_id=12,
            items=[
                {"id": 9, "type": "multiple", "user_answer": ["A"], "correct": False, "bank_id": 2},
                {"id": 9, "type": "multiple", "user_answer": ["A", "B"], "correct": True, "bank_id": 2},
            ],
            answered_at=datetime.now(timezone.utc),
        )

        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0].is_correct)
        self.assertIsNone(rows[0].max_score)

    def test_bank_and_identity_snapshots_are_copied(self):
        rows = build_answer_facts(
            source_type="practice",
            source_id=13,
            items=[{"id": 4, "type": "judge", "user_answer": "A", "correct": True}],
            answered_at=datetime.now(timezone.utc),
            user_id=5,
            username="alice",
            bank_id=8,
            bank_name="History",
        )

        self.assertEqual(rows[0].user_id_snapshot, 5)
        self.assertEqual(rows[0].username_snapshot, "alice")
        self.assertEqual(rows[0].bank_id_snapshot, 8)
        self.assertEqual(rows[0].bank_name_snapshot, "History")

    def test_legacy_string_boolean_is_parsed_safely(self):
        rows = build_answer_facts(
            source_type="exam",
            source_id=14,
            items=[{"id": 5, "type": "judge", "user_answer": "A", "correct": "false", "score": 5}],
            answered_at=datetime.now(timezone.utc),
        )

        self.assertFalse(rows[0].is_correct)
        self.assertEqual(rows[0].awarded_score, 0)


if __name__ == "__main__":
    unittest.main()
