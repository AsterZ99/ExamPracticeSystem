"""会话题目接口必须返回解析来源（练习/背题页 `[AI生成]` 标记的数据来源）。

缺陷背景：`_item()` 逐字段拼装响应，漏了 `explanation_origin`，于是背题页与
"重新打开的练习会话"都拿不到来源，解析旁永远不显示 `[AI生成]`
（练习页只有在"提交答案"的响应里才见过这个字段）。
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from app.api.v1.practice_sessions import _item
from app.models.practice_session import PracticeSession
from app.models.question import Question


def _session(mode: str, answers: dict | None = None) -> PracticeSession:
    return PracticeSession(
        id=1,
        user_id=1,
        mode=mode,
        question_ids=[6],
        question_types=["single"],
        config={},
        answers=answers or {},
        shuffle_seed=1,
        total_count=1,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
    )


def _question() -> Question:
    return Question(
        id=6,
        type="single",
        content="题干",
        options=["A", "B"],
        answer="A",
        explanation="AI 写的解析",
        explanation_origin="ai",
        tags=[],
    )


class PracticeSessionItemOriginTests(unittest.TestCase):
    def test_browse_reveals_origin(self) -> None:
        item = _item(_session("browse"), _question(), 0, reveal_answer=True)
        self.assertEqual(item.explanation, "AI 写的解析")
        self.assertEqual(item.explanation_origin, "ai")

    def test_practice_hides_origin_before_answering(self) -> None:
        item = _item(_session("practice"), _question(), 0, reveal_answer=False)
        self.assertIsNone(item.explanation)
        self.assertIsNone(item.explanation_origin)

    def test_practice_reveals_origin_after_answering(self) -> None:
        session = _session("practice", {"6": {"user_answer": "A", "correct": True}})
        item = _item(session, _question(), 0, reveal_answer=False)
        self.assertEqual(item.explanation, "AI 写的解析")
        self.assertEqual(item.explanation_origin, "ai")

    def test_human_origin_is_passed_through(self) -> None:
        question = _question()
        question.explanation_origin = "human"
        item = _item(_session("browse"), question, 0, reveal_answer=True)
        self.assertEqual(item.explanation_origin, "human")
