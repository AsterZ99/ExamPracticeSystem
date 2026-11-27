import json
import os
import unittest
from types import SimpleNamespace

from fastapi import HTTPException

# The application settings require an admin password even for modules that do
# not open a database connection.  Keep the test-only value in the process
# environment and never persist it in a repository .env file.
os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

from app.api.v1.analysis import PracticeAnswerItem
from app.api.v1.questions import _normalize_answer, _validate_and_normalize_answer, _validate_option_values, _validate_row
from app.services.answers import (
    is_correct_answer,
    normalize_answer,
    normalize_judge,
    update_wrong_on_correct,
    update_wrong_on_incorrect,
    validate_choice_answer,
)

from app.services.question_integrity import audit_question


class AnswerContractTests(unittest.TestCase):
    def test_multiple_array_preserves_commas_inside_option_text(self) -> None:
        selected = ["甲,乙", "丙，丁"]
        expected = json.dumps(selected, ensure_ascii=False)

        self.assertEqual(normalize_answer(selected, "multiple"), ["丙，丁".upper(), "甲,乙".upper()])
        self.assertTrue(is_correct_answer(selected, expected, "multiple"))

    def test_multiple_selection_order_is_ignored(self) -> None:
        expected = json.dumps(["A", "C"], ensure_ascii=False)
        self.assertTrue(is_correct_answer(["C", "A"], expected, "multiple"))
        self.assertFalse(is_correct_answer(["A"], expected, "multiple"))

    def test_multiple_duplicate_and_empty_values_are_explicitly_normalized(self) -> None:
        self.assertEqual(normalize_answer([" A ", "a", ""], "multiple"), ["A"])
        self.assertTrue(is_correct_answer([" A ", "a", ""], '["A"]', "multiple"))

    def test_practice_schema_keeps_multiple_answer_as_array(self) -> None:
        item = PracticeAnswerItem(question_id=1, user_answer=["甲,乙", "丙"])

        self.assertEqual(item.user_answer, ["甲,乙", "丙"])

    def test_correct_answer_updates_wrong_streak(self) -> None:
        wrong = SimpleNamespace(streak=2, mastered=False, last_attempt=None)

        update_wrong_on_correct(1, 2, wrong, None)

        self.assertEqual(wrong.streak, 3)
        self.assertTrue(wrong.mastered)
        self.assertIsNotNone(wrong.last_attempt)

    def test_correct_answer_without_wrong_record_is_noop(self) -> None:
        update_wrong_on_correct(1, 2, None, None)

    def test_incorrect_answer_resets_existing_wrong_record(self) -> None:
        wrong = SimpleNamespace(streak=2, mastered=True, wrong_count=1, last_attempt=None)

        update_wrong_on_incorrect(1, 2, wrong, None)

        self.assertEqual(wrong.streak, 0)
        self.assertFalse(wrong.mastered)
        self.assertEqual(wrong.wrong_count, 2)
        self.assertIsNotNone(wrong.last_attempt)

    def test_wrong_streak_mastered_after_three_and_resets_on_next_error(self) -> None:
        wrong = SimpleNamespace(streak=0, mastered=False, wrong_count=1, last_attempt=None)

        for _ in range(3):
            update_wrong_on_correct(1, 2, wrong, None)
        self.assertTrue(wrong.mastered)
        self.assertEqual(wrong.streak, 3)

        update_wrong_on_incorrect(1, 2, wrong, None)
        self.assertFalse(wrong.mastered)
        self.assertEqual(wrong.streak, 0)


class OptionValidationTests(unittest.TestCase):
    def test_duplicate_options_are_rejected_for_choice_questions(self) -> None:
        with self.assertRaises(HTTPException):
            _validate_option_values("multiple", ["A", "a"])

    def test_import_row_reports_duplicate_options(self) -> None:
        errors = _validate_row(
            {
                "type": "multiple",
                "content": "选择题",
                "options": ["甲", "乙", "甲"],
                "answer": json.dumps(["甲", "乙"], ensure_ascii=False),
            },
            7,
        )

        self.assertIn("选择题选项不能重复（忽略大小写后仍需唯一）", errors)

    def test_integrity_audit_reports_out_of_options_answer(self) -> None:
        issue = audit_question(
            SimpleNamespace(
                id=9,
                bank_id=2,
                type="multiple",
                options=["甲", "乙"],
                answer=json.dumps(["甲", "丙"], ensure_ascii=False),
            )
        )

        self.assertIsNotNone(issue)
        self.assertIn("正确答案不属于 options", issue["issues"])

    def test_import_option_columns_cannot_bypass_duplicate_check(self) -> None:
        errors = _validate_row(
            {
                "type": "single",
                "content": "按列导入的选择题",
                "option_a": "甲",
                "option_b": "乙",
                "option_c": "甲",
                "answer": "甲",
            },
            8,
        )

        self.assertIn("选择题选项不能重复（忽略大小写后仍需唯一）", errors)

    def test_single_answer_must_belong_to_options(self) -> None:
        with self.assertRaises(ValueError):
            validate_choice_answer("single", ["甲", "乙"], "丙")

    def test_multiple_answer_must_be_non_empty_unique_and_in_options(self) -> None:
        for answer in ("", "[]", '["甲", "甲"]', '["甲", "丙"]', '["甲", ""]'):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                validate_choice_answer("multiple", ["甲", "乙"], answer)

    def test_crud_validator_canonicalises_letter_and_multiple_json(self) -> None:
        self.assertEqual(_validate_and_normalize_answer("single", ["甲", "乙"], "甲"), "甲")
        self.assertEqual(
            _validate_and_normalize_answer("multiple", ["甲", "乙"], '["乙", "甲"]'),
            '["乙", "甲"]',
        )

    def test_import_row_rejects_answer_outside_options(self) -> None:
        errors = _validate_row(
            {
                "type": "single",
                "content": "答案归属",
                "options": ["甲", "乙"],
                "answer": "丙",
            },
            9,
        )
        self.assertIn("单选题正确答案必须属于 options", errors)

    def test_multiple_option_text_with_comma_is_not_treated_as_letters(self) -> None:
        row = {
            "type": "multiple",
            "options": ["A,B", "C"],
            "answer": '["A,B"]',
        }
        _normalize_answer(row)
        self.assertEqual(row["answer"], '["A,B"]')
        self.assertEqual(validate_choice_answer("multiple", row["options"], row["answer"]), '["A,B"]')


class JudgeAnswerNormalizationTests(unittest.TestCase):
    """A1：判断题同义答案（TRUE/是/1/T…）判分与导入必须统一归一化。"""

    def test_x_is_recognised_as_false(self) -> None:
        # 审计回归：旧导入逻辑把 X/x 当“错误”，新集合曾漏掉导致手工录入的
        # X 原样落库、所有人必错。
        for value in ("X", "x", "X ", " x"):
            with self.subTest(value=value):
                self.assertEqual(normalize_judge(value), "错误")

    def test_judge_synonyms_grade_equal(self) -> None:
        true_family = ("正确", "对", "T", "TRUE", "是", "Y", "YES", "1", "√", "✓")
        false_family = ("错误", "错", "F", "FALSE", "否", "N", "NO", "0", "×", "✗")
        for correct in true_family:
            for user in true_family:
                with self.subTest(correct=correct, user=user):
                    self.assertTrue(is_correct_answer(user, correct, "judge"))
        for correct in false_family:
            for user in false_family:
                with self.subTest(correct=correct, user=user):
                    self.assertTrue(is_correct_answer(user, correct, "judge"))

    def test_judge_cross_polarity_is_wrong(self) -> None:
        self.assertFalse(is_correct_answer("正确", "FALSE", "judge"))
        self.assertFalse(is_correct_answer("T", "错误", "judge"))
        self.assertFalse(is_correct_answer("1", "0", "judge"))
        self.assertFalse(is_correct_answer("是", "否", "judge"))

    def test_import_normalizes_judge_variants(self) -> None:
        cases = (
            ("TRUE", "正确"), ("是", "正确"), ("1", "正确"), ("√", "正确"), ("T", "正确"),
            ("FALSE", "错误"), ("否", "错误"), ("0", "错误"), ("×", "错误"), ("F", "错误"),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                row = {"type": "judge", "answer": raw}
                _normalize_answer(row)
                self.assertEqual(row["answer"], expected)

    def test_unrecognized_judge_value_left_unchanged(self) -> None:
        from app.services.answers import normalize_judge
        self.assertIsNone(normalize_judge("自定义描述"))
        row = {"type": "judge", "answer": "自定义描述"}
        _normalize_answer(row)
        self.assertEqual(row["answer"], "自定义描述")


if __name__ == "__main__":
    unittest.main()
