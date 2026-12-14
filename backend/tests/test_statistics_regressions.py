"""Regression tests for the statistics / scoring data-contract fixes (A2/A3/A5/A7).

These pin the behaviour that the code audit found wrong, so a future change
cannot silently reintroduce: non-idempotent practice submits, white-paper
authors polluting the activity board, attempt-detail total falling back to the
*earned* score instead of the *max* score, and empty practice answers inflating
the denominator.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.analysis import (
    PracticeAnswerItem,
    PracticeRecord,
    _compute_admin_dashboard,
    _record_practice_attempt,
)
from app.api.v1.attempts import get_attempt_detail
from app.core.config import settings
from app.core.database import Base
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.practice_attempt import PracticeAttempt
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.user import User
from app.models.wrong import Wrong

AT = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)


def _snapshot_item(qid: int, *, user_answer: str, correct: bool, score: int, max_score: int) -> dict:
    return {
        "id": qid,
        "type": "single",
        "content": f"q{qid}",
        "options": ["A", "B"],
        "answer": "A",
        "user_answer": user_answer,
        "correct": correct,
        "score": score,
        "max_score": max_score,
        "bank_id": 1,
    }


class StatisticsRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.db.add_all([
            User(id=1, username="u1", password_hash="x", role="user"),
            User(id=2, username="u2", password_hash="x", role="user"),
            QuestionBank(id=1, name="B1", sort_order=0),
            Question(id=1, type="single", content="q1", options=["A", "B"], answer="A", bank_id=1),
            Exam(id=1, name="E1", question_ids=[1], bank_id=1),
        ])
        self.db.commit()
        self.u1 = self.db.get(User, 1)

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    def _attempt(self, **overrides) -> Attempt:
        base = dict(
            user_id=1, exam_id=1, answers={"1": "A"}, score=5, timestamp=AT, total_score=5,
            question_ids=[1],
            question_snapshot=[_snapshot_item(1, user_answer="A", correct=True, score=5, max_score=5)],
            bank_id_snapshot=1, user_id_snapshot=1, username_snapshot="u1",
        )
        base.update(overrides)
        return Attempt(**base)

    # A2 ------------------------------------------------------------------
    def test_practice_without_event_id_is_rejected(self) -> None:
        """缺 event_id 时显式 400，而不是猜测幂等键（猜测会在某一侧静默丢数据）。"""
        from fastapi import HTTPException
        record = PracticeRecord(bank_id=1, answers=[PracticeAnswerItem(question_id=1, user_answer="B")])
        with self.assertRaises(HTTPException) as ctx:
            _record_practice_attempt(record, 1, self.db, commit=True)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(ctx.exception.detail["code"], "EVENT_ID_REQUIRED")

    def test_practice_with_event_id_is_idempotent(self) -> None:
        def record() -> PracticeRecord:
            return PracticeRecord(
                bank_id=1, event_id="evt-1",
                answers=[PracticeAnswerItem(question_id=1, user_answer="B")],
            )

        # 幂等逻辑在写入最前面、与 facts 双写开关无关；这里固定 WRITES=False，
        # 避免 SQLite 对 answer_facts 自增主键的限制（CI 用真实 PG 无此问题）。
        original = settings.STATISTICS_FACT_WRITES
        settings.STATISTICS_FACT_WRITES = False
        try:
            first, created_first = _record_practice_attempt(record(), 1, self.db, commit=True)
            second, created_second = _record_practice_attempt(record(), 1, self.db, commit=True)
        finally:
            settings.STATISTICS_FACT_WRITES = original
        self.assertTrue(created_first)
        self.assertFalse(created_second, "同一 event_id 重复提交必须幂等")
        self.assertEqual(first.id, second.id)
        self.assertEqual(self.db.query(PracticeAttempt).filter_by(user_id=1).count(), 1)
        wrong = self.db.query(Wrong).filter_by(user_id=1, question_id=1).first()
        self.assertIsNotNone(wrong)
        self.assertEqual(wrong.wrong_count, 1, "幂等重试不能重复累加 wrong_count")

    # A3 ------------------------------------------------------------------
    def test_white_paper_author_not_on_activity_board(self) -> None:
        self.db.add_all([
            self._attempt(user_id=1, user_id_snapshot=1, username_snapshot="u1"),
            # 用户 2 只有白卷（无已答项）
            self._attempt(
                user_id=2, user_id_snapshot=2, username_snapshot="u2",
                answers={}, score=0, total_score=5,
                question_snapshot=[{**_snapshot_item(1, user_answer="", correct=False, score=0, max_score=5)}],
            ),
        ])
        self.db.commit()
        # A3 只涉及 legacy 读路径；facts 读路径本就不会为白卷生成行。CI 会在
        # STATISTICS_FACT_READS=true 的矩阵里跑本测试，故显式固定 legacy 读取。
        original = settings.STATISTICS_FACT_READS
        settings.STATISTICS_FACT_READS = False
        try:
            out = _compute_admin_dashboard(self.db)
        finally:
            settings.STATISTICS_FACT_READS = original
        names = [row["username"] for row in out["user_activity"]]
        self.assertIn("u1", names)
        self.assertNotIn("u2", names, "白卷作者不应出现在活跃度/答题量排行")

    # A4 ------------------------------------------------------------------
    def test_pending_wrong_counts_excludes_mastered_and_deleted(self) -> None:
        from app.api.v1.users import _pending_wrong_counts
        self.db.add_all([
            Question(id=2, type="single", content="q2", options=["A", "B"], answer="A", bank_id=1),
            Question(id=3, type="single", content="q3", options=["A", "B"], answer="A", bank_id=1),
            Wrong(user_id=1, question_id=1, mastered=False),   # 待复习
            Wrong(user_id=1, question_id=2, mastered=False),   # 待复习
            Wrong(user_id=1, question_id=3, mastered=True),    # 已掌握，不计
            Wrong(user_id=1, question_id=99, mastered=False),  # 题目已删除（无 Question），不计
        ])
        self.db.commit()
        global_count, by_bank = _pending_wrong_counts(self.db, 1)
        self.assertEqual(global_count, 2)
        self.assertEqual(by_bank.get(1), 2)

    def test_user_dashboard_wrong_count_uses_pending_wrong(self) -> None:
        from app.api.v1.users import _compute_user_dashboard_from_facts
        self.db.add(Question(id=2, type="single", content="q2", options=["A", "B"], answer="A", bank_id=1))
        self.db.add_all([
            Wrong(user_id=1, question_id=1, mastered=False),
            Wrong(user_id=1, question_id=2, mastered=True),
        ])
        self.db.commit()
        out = _compute_user_dashboard_from_facts(1, self.db)
        # 甲：错题数 = 待复习（mastered=false 且题目存在）= 1，不因已掌握题增加
        self.assertEqual(out["global"]["wrong_count"], 1)

    # B2 ------------------------------------------------------------------
    def test_facts_exam_count_uses_attempt_bank_not_question_bank(self) -> None:
        from app.models.answer_fact import AnswerFact
        from app.services.statistics_facts import collect_statistics_from_facts
        self.db.add(Exam(id=2, name="E2", question_ids=[], bank_id=2))
        # Attempt 归属 bank 1，但某题/事实属于 bank 2（跨库错配）：
        # 按 attempt 级归属，该考试不应被算进 bank 2。
        self.db.add(Attempt(
            id=99, user_id=1, user_id_snapshot=1, username_snapshot="u1", exam_id=2,
            answers={"5": "A"}, score=5, total_score=5, timestamp=AT,
            bank_id_snapshot=1, bank_name_snapshot="B1",
            question_snapshot=[{"id": 5, "type": "single", "answer": "A", "user_answer": "A", "correct": True, "bank_id": 2}],
        ))
        self.db.add(AnswerFact(
            id=901, source_type="exam", source_id=99, user_id_snapshot=1, username_snapshot="u1",
            exam_id_snapshot=2, bank_id_snapshot=2, bank_name_snapshot="B2",
            question_id_snapshot=5, question_type="single", is_correct=True,
            awarded_score=1, max_score=1, answered_at=AT,
        ))
        self.db.commit()
        self.assertEqual(collect_statistics_from_facts(self.db, bank_id=2)["exam_attempts"], 0,
                         "有 Attempt 行时必须按 attempt bank 归属，不能按题目 bank 误算进 bank 2")
        self.assertEqual(collect_statistics_from_facts(self.db, bank_id=1)["exam_attempts"], 1)

    def test_legacy_bank_wrong_count_uses_pending_wrong(self) -> None:
        """A4：legacy 版分库错题数也必须走“待复习”口径（之前无断言）。"""
        from app.api.v1.users import _compute_user_dashboard
        self._attempt()
        self.db.add_all([
            Question(id=2, type="single", content="q2", options=["A", "B"], answer="A", bank_id=1),
            Question(id=3, type="single", content="q3", options=["A", "B"], answer="A", bank_id=1),
            Wrong(user_id=1, question_id=1, mastered=False),
            Wrong(user_id=1, question_id=2, mastered=False),
            Wrong(user_id=1, question_id=3, mastered=True),
        ])
        self.db.commit()
        out = _compute_user_dashboard(1, self.db)
        bank = next(row for row in out["banks"] if row["bank_id"] == 1)
        self.assertEqual(bank["wrong_count"], 2)
        self.assertEqual(out["global"]["wrong_count"], 2)

    def test_facts_reads_falls_back_to_legacy_when_fact_table_empty(self) -> None:
        """WP-5：READS=true 但 answer_facts 为空时必须回退 legacy，不能静默 0。"""
        from unittest.mock import patch
        from app.api.v1.analysis import _collect_statistics
        self.db.add(self._attempt())
        self.db.commit()
        with patch.object(settings, "STATISTICS_FACT_READS", True):
            stats = _collect_statistics(self.db, None)
        self.assertGreater(sum(stats["total_count"].values()), 0,
                           "facts 表为空时应回退 legacy，而非返回 0")

    def test_cache_invalidation_keeps_other_users_dashboard(self) -> None:
        """WP-1：用户 A 写操作不应清掉用户 B 的看板缓存。"""
        from app.services.statistics_cache import statistics_cache, invalidate_statistics_cache
        statistics_cache.invalidate()
        statistics_cache.get_or_compute(("users/dashboard", 1), lambda: {"user": 1})
        statistics_cache.get_or_compute(("users/dashboard", 2), lambda: {"user": 2})
        invalidate_statistics_cache(user_id=1)
        self.assertNotIn(("users/dashboard", 1), statistics_cache._entries)
        self.assertIn(("users/dashboard", 2), statistics_cache._entries,
                      "其他用户的看板缓存必须保留")

    def test_user_dashboard_facts_empty_falls_back_to_legacy(self) -> None:
        from unittest.mock import patch
        from app.api.v1.users import _compute_user_dashboard
        self.db.add(self._attempt())
        self.db.commit()
        with patch.object(settings, "STATISTICS_FACT_READS", True):
            out = _compute_user_dashboard(1, self.db)
        self.assertGreater(out["global"]["total_attempts"], 0,
                           "个人看板在 facts 空时必须回退 legacy，而非 0")

    def test_rankings_facts_empty_falls_back_to_legacy(self) -> None:
        from unittest.mock import patch
        from app.api.v1.rankings import _cached_rankings
        from app.services.statistics_cache import statistics_cache
        statistics_cache.invalidate()
        self.db.add(self._attempt())
        self.db.commit()
        with patch.object(settings, "STATISTICS_FACT_READS", True):
            out = _cached_rankings(self.db, None)
        self.assertTrue(out, "排行榜在 facts 空时必须回退 legacy，而非空结果")

    def test_admin_dashboard_facts_empty_falls_back_to_legacy(self) -> None:
        from unittest.mock import patch
        from app.api.v1.analysis import _compute_admin_dashboard
        self.db.add(self._attempt())
        self.db.commit()
        with patch.object(settings, "STATISTICS_FACT_READS", True):
            out = _compute_admin_dashboard(self.db)
        self.assertTrue(out.get("user_activity"), "管理员看板在 facts 空时必须回退 legacy")

    def test_facts_reads_uses_facts_when_ready(self) -> None:
        """P3-3：answer_facts 非空时必须走 facts 实现（防止守卫被误改导致优化静默失效）。"""
        from unittest.mock import patch
        from app.api.v1.analysis import _collect_statistics
        sentinel = {"facts": True, "total_count": {1: 1}}
        with patch.object(settings, "STATISTICS_FACT_READS", True), \
             patch("app.api.v1.analysis.answer_facts_ready", return_value=True), \
             patch("app.api.v1.analysis.collect_statistics_from_facts", return_value=sentinel) as facts:
            out = _collect_statistics(self.db, None)
        facts.assert_called_once()
        self.assertEqual(out, sentinel, "facts 就绪时必须走 facts 实现，而非 legacy")

    # 审计 2026-11-27 ------------------------------------------------------
    def test_practice_judge_filter_matches_trimmed_answer(self) -> None:
        """B1/TRIM 行为：答案带 \r\n 与首尾空格时，SQL 归一化后仍能命中。"""
        from sqlalchemy import func
        from app.api.v1.practice_sessions import _normalized_answer_expr
        from app.services.answers import JUDGE_TRUE_VALUES
        self.db.add_all([
            Question(id=2, type="judge", content="j-crlf", options=[], answer=" 正确\r\n", bank_id=1),
            Question(id=3, type="judge", content="j-space", options=[], answer=" 正确 ", bank_id=1),
        ])
        self.db.commit()
        expression = _normalized_answer_expr(Question.answer)
        matched = {
            row[0]
            for row in self.db.query(Question.id)
            .filter(func.upper(expression).in_([v.upper() for v in JUDGE_TRUE_VALUES]))
            .all()
        }
        self.assertIn(2, matched, "带 \\r\\n 的答案必须命中")
        self.assertIn(3, matched, "带首尾空格的答案必须命中")

    def test_build_answer_facts_falls_back_to_event_bank(self) -> None:
        """B1 行为：item 不带 bank_id 时，facts 必须回退到事件级题库。"""
        from datetime import datetime, timezone
        from app.services.answer_facts import build_answer_facts
        rows = build_answer_facts(
            source_type="exam",
            source_id=1,
            items=[{
                "id": 1, "type": "single", "answer": "A", "user_answer": "A",
                "correct": True, "score": 5, "bank_id": None,
            }],
            answered_at=datetime.now(timezone.utc),
            user_id=1,
            username="u",
            exam_id=1,
            exam_name="E",
            bank_id=1,
            bank_name="题库A",
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].bank_id_snapshot, 1)
        self.assertEqual(rows[0].bank_name_snapshot, "题库A")

    # A5 ------------------------------------------------------------------
    def test_attempt_detail_total_uses_max_score_when_total_is_null(self) -> None:
        # 快照里的 "score" 是每题满分（make_detail 把它当 max_score），得分由 correct 决定。
        snapshot = [
            _snapshot_item(1, user_answer="A", correct=True, score=5, max_score=5),
            _snapshot_item(2, user_answer="B", correct=False, score=5, max_score=5),
        ]
        attempt = self._attempt(total_score=None, score=5, question_snapshot=snapshot, question_ids=[1, 2])
        self.db.add(attempt)
        self.db.commit()
        out = get_attempt_detail(attempt.id, self.db, self.u1)
        self.assertEqual(out.score, 5)
        # total 是满分之和（5+5），不是得分之和（5+0）
        self.assertEqual(out.total, 10)

    # A6 ------------------------------------------------------------------
    def test_user_dashboard_tolerates_null_timestamp(self) -> None:
        from sqlalchemy import text
        from app.api.v1.users import _compute_user_dashboard
        attempt = self._attempt()
        self.db.add(attempt)
        self.db.commit()
        # timestamp 列有 server_default，需显式置 NULL 才能模拟脏数据。
        self.db.execute(text("UPDATE attempts SET timestamp=NULL WHERE id=:i"), {"i": attempt.id})
        self.db.commit()
        self.db.expire_all()
        # 修复前 record.timestamp.isoformat() 会对 None 抛 AttributeError（500）。
        # 固定 legacy 路径（facts 读路径需 AnswerFact 行，本测试只建了 Attempt）。
        original = settings.STATISTICS_FACT_READS
        settings.STATISTICS_FACT_READS = False
        try:
            out = _compute_user_dashboard(1, self.db)
        finally:
            settings.STATISTICS_FACT_READS = original
        times = [row.get("time") for row in out["global"]["score_history"]]
        self.assertIn(None, times)

    # A7 ------------------------------------------------------------------
    def test_practice_empty_answer_not_counted_in_total(self) -> None:
        record = PracticeRecord(
            bank_id=1, event_id="e-empty",
            answers=[PracticeAnswerItem(question_id=1, user_answer="")],
        )
        attempt, created = _record_practice_attempt(record, 1, self.db, commit=True)
        self.assertTrue(created)
        self.assertEqual(attempt.total_count, 0, "空答案不应计入练习答题分母")
        self.assertEqual(attempt.correct_count, 0)
