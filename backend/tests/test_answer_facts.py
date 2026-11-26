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


class AnswerFactsContractB1B4Tests(unittest.TestCase):
    """B4：缺 correct 的快照必须重判（不能判 False）；B1：item bank_id=None 时回退事件 bank。"""

    def _build(self, items, **kw):
        from datetime import datetime, timezone
        return build_answer_facts(
            source_type="exam", source_id=1, items=items,
            answered_at=datetime.now(timezone.utc), user_id=1, username="u",
            exam_id=1, exam_name="E", **kw,
        )

    def test_missing_correct_is_regraded_not_forced_false(self) -> None:
        right = self._build([{"id": 1, "type": "single", "answer": "B", "user_answer": "B", "score": 5}])
        self.assertTrue(right[0].is_correct, "答对但缺 correct 字段不应被判错")
        wrong = self._build([{"id": 2, "type": "single", "answer": "B", "user_answer": "A", "score": 5}])
        self.assertFalse(wrong[0].is_correct)

    def test_explicit_bool_correct_takes_precedence(self) -> None:
        # 明示布尔优先，不被重判覆盖
        rows = self._build([{"id": 1, "type": "single", "answer": "B", "user_answer": "A", "correct": True, "score": 5}])
        self.assertTrue(rows[0].is_correct)

    def test_missing_item_bank_falls_back_to_event_bank(self) -> None:
        rows = self._build(
            [{"id": 1, "type": "single", "answer": "B", "user_answer": "B", "bank_id": None, "score": 5}],
            bank_id=7, bank_name="Bank7",
        )
        self.assertEqual(rows[0].bank_id_snapshot, 7)
        self.assertEqual(rows[0].bank_name_snapshot, "Bank7")

    def test_item_bank_takes_precedence_over_event_bank(self) -> None:
        rows = self._build(
            [{"id": 1, "type": "single", "answer": "B", "user_answer": "B", "bank_id": 9, "bank_name": "B9"}],
            bank_id=7, bank_name="Bank7",
        )
        self.assertEqual(rows[0].bank_id_snapshot, 9)
