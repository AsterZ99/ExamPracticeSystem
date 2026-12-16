"""解析来源标记（`explanation_origin`）——人工写入语义与快照传递。

AI 接受路径的落点（`ai_review._apply_to_question`）在**只有 `explanation` 真的
被写进题目时**才打 `ai` 标记；人工路径则按「正文是否真的变了」决定是否改回
`human`（PUT 是全量提交，解析原样回传不能把 AI 标记误刷掉）。
"""

from __future__ import annotations

import unittest

from app.api.v1.exams import _snapshot_question
from app.api.v1.questions import create_question, update_question
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.schemas.question import QuestionCreate
from app.services.ai_review import _apply_to_question

from tests.ai.fixtures import FakeAdmin, sqlite_session


def _bank_id(db) -> int:
    bank = QuestionBank(name="来源标记测试题库")
    db.add(bank)
    db.commit()
    return int(bank.id)


def _body(bank_id: int, *, answer: str = "A", explanation: str | None = "人工解析") -> QuestionCreate:
    return QuestionCreate(
        type="single",
        content="题干",
        options=["A", "B"],
        answer=answer,
        explanation=explanation,
        tags=["t"],
        bank_id=bank_id,
    )


class AiAcceptOriginTests(unittest.TestCase):
    """AI 候选接受：只有解析被改写时才打 ai 标记。"""

    def test_explanation_payload_marks_ai(self) -> None:
        question = Question(
            id=1, type="single", content="题干", options=["A", "B"], answer="A", tags=[]
        )
        applied = _apply_to_question(question, {"explanation": "AI 写的解析"})
        self.assertIn("explanation", applied)
        self.assertEqual(question.explanation_origin, "ai")

    def test_other_fields_do_not_touch_origin(self) -> None:
        question = Question(
            id=1, type="single", content="题干", options=["A", "B"], answer="A", tags=[],
            explanation="人工解析", explanation_origin="human",
        )
        _apply_to_question(question, {"answer": "B"})
        self.assertEqual(question.explanation_origin, "human")


class HumanWriteOriginTests(unittest.TestCase):
    """人工路径：新建/编辑/清空的来源语义。"""

    def test_create_with_explanation_marks_human(self) -> None:
        with sqlite_session() as db:
            created = create_question(_body(_bank_id(db)), db, FakeAdmin())
            self.assertEqual(created.explanation_origin, "human")

    def test_create_without_explanation_leaves_null(self) -> None:
        with sqlite_session() as db:
            created = create_question(_body(_bank_id(db), explanation=None), db, FakeAdmin())
            self.assertIsNone(created.explanation_origin)

    def test_update_keeps_ai_mark_when_explanation_unchanged(self) -> None:
        with sqlite_session() as db:
            bank_id = _bank_id(db)
            created = create_question(_body(bank_id), db, FakeAdmin())
            created.explanation_origin = "ai"  # 模拟该解析由 AI 候选审批写入
            db.commit()

            # 前端 PUT 是全量提交：只改答案、解析原样回传 → 不能误刷成 human。
            update_question(
                created.id,
                _body(bank_id, answer="B", explanation="人工解析"),
                db,
                FakeAdmin(),
            )
            db.refresh(created)
            self.assertEqual(created.explanation_origin, "ai")

    def test_update_with_changed_explanation_marks_human(self) -> None:
        with sqlite_session() as db:
            bank_id = _bank_id(db)
            created = create_question(_body(bank_id), db, FakeAdmin())
            created.explanation_origin = "ai"
            db.commit()

            update_question(
                created.id,
                _body(bank_id, explanation="管理员改写后的解析"),
                db,
                FakeAdmin(),
            )
            db.refresh(created)
            self.assertEqual(created.explanation_origin, "human")

    def test_update_clearing_explanation_clears_origin(self) -> None:
        with sqlite_session() as db:
            bank_id = _bank_id(db)
            created = create_question(_body(bank_id), db, FakeAdmin())
            created.explanation_origin = "ai"
            db.commit()

            update_question(created.id, _body(bank_id, explanation=None), db, FakeAdmin())
            db.refresh(created)
            self.assertIsNone(created.explanation_origin)


class SnapshotOriginTests(unittest.TestCase):
    """快照必须带上来源：结果详情读快照，不能回查实时题目。"""

    def test_snapshot_question_carries_origin(self) -> None:
        question = Question(
            id=7, type="single", content="题干", options=["A", "B"], answer="A", tags=[],
            explanation="AI 解析", explanation_origin="ai",
        )
        snapshot = _snapshot_question(question, 5, False)
        self.assertEqual(snapshot["explanation"], "AI 解析")
        self.assertEqual(snapshot["explanation_origin"], "ai")

    def test_snapshot_question_without_origin(self) -> None:
        question = Question(
            id=8, type="single", content="题干", options=["A", "B"], answer="A", tags=[],
            explanation=None, explanation_origin=None,
        )
        self.assertIsNone(_snapshot_question(question, 1, False)["explanation_origin"])
