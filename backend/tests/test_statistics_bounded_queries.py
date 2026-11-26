"""Bounded-query contract for the statistics readers (AUD8-03 / Q31).

The R8 audit re-opened Q31 because the facts readers still had unbounded
reads: the admin Top-20 was merged, sorted and truncated in Python after
pulling every identity row, and the user dashboard dumped one row per
distinct wrongly-answered question and kept one windowed read per bank in
the user's whole history.  These tests pin the replacement contract:

* the admin activity ranking collapses identities, orders and LIMITs inside
  SQL and still agrees with the legacy reader row for row;
* anonymous ties keep the frozen display-name order even though the sort
  now happens before display names are resolved;
* the user dashboard counts distinct wrong questions in SQL and covers at
  most ``USER_DASHBOARD_MAX_HISTORY_BANKS`` bank identities in its history;
* the sources no longer contain the merge/sort/truncate or per-question
  ``DISTINCT`` patterns.
"""

from __future__ import annotations

import inspect
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from app.api.v1 import users as users_module
from app.api.v1.analysis import (
    ADMIN_ACTIVITY_TOP,
    _admin_activity_top_query,
    _compute_admin_dashboard,
    _compute_admin_dashboard_from_facts,
)
from app.api.v1.users import (
    USER_DASHBOARD_MAX_HISTORY_BANKS,
    _compute_user_dashboard_from_facts,
)
from app.core.config import settings
from app.core.database import Base
from app.models.answer_fact import AnswerFact
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.practice_attempt import PracticeAttempt
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.wrong import Wrong
from app.models.user import User
from app.services.display_names import USER_FALLBACK


def _legacy_admin(db: Session):
    """Run the legacy admin reader regardless of the deployment flag."""

    original = settings.STATISTICS_FACT_READS
    settings.STATISTICS_FACT_READS = False
    try:
        return _compute_admin_dashboard(db=db, _=None)
    finally:
        settings.STATISTICS_FACT_READS = original


class AdminTopQueryCompilationTests(unittest.TestCase):
    """The LIMIT and the collapse must exist in the SQL itself, not Python."""

    def setUp(self) -> None:
        # A session without a live connection is enough: only the statement
        # is compiled, never executed.
        self.engine = create_engine("sqlite://")
        self.session = Session(self.engine)

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def _compiled(self, dialect: object) -> tuple[str, set]:
        statement = _admin_activity_top_query(self.session).statement
        compiled = statement.compile(dialect=dialect)
        return str(compiled).upper(), set(compiled.params.values())

    def test_limit_is_part_of_the_sql_on_both_dialects(self) -> None:
        for dialect in (postgresql.dialect(), sqlite.dialect()):
            with self.subTest(dialect=dialect.name):
                sql, params = self._compiled(dialect)
                self.assertIn(" LIMIT ", sql)
                self.assertIn(ADMIN_ACTIVITY_TOP, params)

    def test_identity_collapse_is_a_sql_group_by(self) -> None:
        sql, _params = self._compiled(postgresql.dialect())
        self.assertIn("GROUP BY", sql)
        self.assertIn("CASE", sql)


class AdminActivityTopTwentyTests(unittest.TestCase):
    """Twenty-five identities must yield exactly the ranked top twenty."""

    USER_COUNT = 25

    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.at = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)
        self.db.add_all([
            User(id=i, username=f"user_{i:02d}", password_hash="fixture", role="user")
            for i in range(1, self.USER_COUNT + 1)
        ])
        self.db.add_all([
            QuestionBank(id=1, name="Bank A", sort_order=0),
            Exam(id=10, name="Shared Exam", question_ids=[], bank_id=1),
        ])
        # Identity i answers i questions, so every attempt_count is distinct
        # and the expected top twenty is exactly identities 25..6 in order.
        fact_id = 1
        for i in range(1, self.USER_COUNT + 1):
            snapshot = [
                {"id": q, "type": "single", "answer": "A", "bank_id": 1, "bank_name": "Bank A"}
                for q in range(1, i + 1)
            ]
            self.db.add(Attempt(
                id=100 + i, user_id=i, user_id_snapshot=i, username_snapshot=f"user_{i:02d}",
                exam_id=10, bank_id_snapshot=1, bank_name_snapshot="Bank A",
                answers={str(q): "A" for q in range(1, i + 1)},
                question_snapshot=snapshot,
                score=i, total_score=100, timestamp=self.at,
            ))
            for q in range(1, i + 1):
                self.db.add(AnswerFact(
                    id=fact_id, source_type="exam", source_id=100 + i,
                    user_id_snapshot=i, username_snapshot=f"user_{i:02d}",
                    exam_id_snapshot=10, exam_name_snapshot="Shared Exam",
                    bank_id_snapshot=1, bank_name_snapshot="Bank A",
                    question_id_snapshot=q, question_type="single", is_correct=True,
                    awarded_score=1, max_score=1, answered_at=self.at,
                ))
                fact_id += 1
        self.db.commit()

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    def test_exactly_twenty_rows_and_they_are_the_top(self) -> None:
        payload = _compute_admin_dashboard_from_facts(self.db)
        rows = payload["user_activity"]
        self.assertEqual(len(rows), 20)
        self.assertEqual(
            [row["attempt_count"] for row in rows],
            list(range(self.USER_COUNT, self.USER_COUNT - 20, -1)),
        )
        usernames = {row["username"] for row in rows}
        self.assertIn("user_25", usernames)
        for dropped in ("user_05", "user_01"):
            self.assertNotIn(dropped, usernames)

    def test_matches_the_legacy_reader_row_for_row(self) -> None:
        facts = _compute_admin_dashboard_from_facts(self.db)
        self.assertEqual(_legacy_admin(self.db)["user_activity"], facts["user_activity"])


class AnonymousTieOrderTests(unittest.TestCase):
    """Count-tied anonymous rows keep the display-name order in SQL.

    The frozen Python ranking ordered anonymous ties by display name.  The
    SQL sort runs before display names exist, so the fourth ordering key has
    to reproduce that order from the username snapshots - including the
    explicit placeholder for the nameless bucket.
    """

    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.at = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)
        snapshot = [{"id": 1, "type": "single", "answer": "A", "bank_id": None, "bank_name": None}]
        for pid, uname in ((30, "anon_b"), (31, "anon_a"), (32, None)):
            self.db.add(PracticeAttempt(
                id=pid, user_id=None, user_id_snapshot=None, username_snapshot=uname,
                bank_id=None, bank_id_snapshot=None, bank_name_snapshot=None,
                answers={"1": "A"}, question_snapshot=snapshot,
                correct_count=0, total_count=1, event_id=f"fx-{pid}", timestamp=self.at,
            ))
            self.db.add(AnswerFact(
                id=pid, source_type="practice", source_id=pid,
                user_id_snapshot=None, username_snapshot=uname,
                bank_id_snapshot=None, bank_name_snapshot=None,
                question_id_snapshot=1, question_type="single", is_correct=False,
                awarded_score=0, max_score=None, answered_at=self.at,
            ))
        self.db.commit()

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    def test_anonymous_ties_rank_by_display_name_in_both_readers(self) -> None:
        facts = _compute_admin_dashboard_from_facts(self.db)
        self.assertEqual(
            [row["username"] for row in facts["user_activity"]],
            ["anon_a", "anon_b", USER_FALLBACK],
        )
        self.assertEqual(_legacy_admin(self.db)["user_activity"], facts["user_activity"])


class UserDashboardBoundedReadsTests(unittest.TestCase):
    """Wrong counts and score history must stay bounded per bank identity."""

    BANK_COUNT = 25

    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.at = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)
        self.db.add(User(id=1, username="student", password_hash="fixture", role="user"))
        for i in range(1, self.BANK_COUNT + 1):
            self.db.add(QuestionBank(id=i, name=f"Bank {i:02d}", sort_order=i))
            self.db.add(Exam(id=30 + i, name=f"Exam {i:02d}", question_ids=[], bank_id=i))
            self.db.add(Attempt(
                id=40 + i, user_id=1, user_id_snapshot=1, username_snapshot="student",
                exam_id=30 + i, bank_id_snapshot=i, bank_name_snapshot=f"Bank {i:02d}",
                answers={"1": "A"},
                question_snapshot=[
                    {"id": 1, "type": "single", "answer": "B", "bank_id": i, "bank_name": f"Bank {i:02d}"}
                ],
                score=5, total_score=10, timestamp=self.at + timedelta(minutes=i),
            ))
        # Bank 01 wrong answers come from two of its exams, three distinct
        # questions each time: six fact rows but only three distinct wrong
        # questions, so an implementation that counts rows instead of
        # distinct questions fails.
        self.db.add_all([
            Exam(id=60, name="Exam 01b", question_ids=[], bank_id=1),
            Attempt(
                id=70, user_id=1, user_id_snapshot=1, username_snapshot="student",
                exam_id=60, bank_id_snapshot=1, bank_name_snapshot="Bank 01",
                answers={"1": "A"},
                question_snapshot=[
                    {"id": 1, "type": "single", "answer": "B", "bank_id": 1, "bank_name": "Bank 01"}
                ],
                score=5, total_score=10, timestamp=self.at + timedelta(minutes=100),
            ),
        ])
        fact_id = 1
        for source_id in (41, 70):
            for q in (1, 2, 3):
                self.db.add(AnswerFact(
                    id=fact_id, source_type="exam", source_id=source_id,
                    user_id_snapshot=1, username_snapshot="student",
                    exam_id_snapshot=31 if source_id == 41 else 60,
                    exam_name_snapshot="Exam 01" if source_id == 41 else "Exam 01b",
                    bank_id_snapshot=1, bank_name_snapshot="Bank 01",
                    question_id_snapshot=q, question_type="single", is_correct=False,
                    awarded_score=0, max_score=1, answered_at=self.at,
                ))
                fact_id += 1
        self.db.commit()
        # A4（甲）：看板“错题数”现取自 Wrong 表（mastered=false 且题目存在）。
        # Bank 01 有三道不同的待复习错题，另加一道已掌握题（必须不被计入）。
        for q in (1, 2, 3):
            self.db.add(Question(id=q, type="single", content=f"q{q}", options=["A", "B"], answer="B", bank_id=1))
            self.db.add(Wrong(user_id=1, question_id=q, mastered=False))
        self.db.add(Question(id=4, type="single", content="q4", options=["A", "B"], answer="B", bank_id=1))
        self.db.add(Wrong(user_id=1, question_id=4, mastered=True))
        self.db.commit()

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    def test_wrong_count_counts_distinct_questions(self) -> None:
        payload = _compute_user_dashboard_from_facts(1, self.db)
        bank_one = next(row for row in payload["banks"] if row["bank_id"] == 1)
        self.assertEqual(bank_one["wrong_count"], 3)

    def test_score_history_covers_at_most_twenty_banks(self) -> None:
        self.assertEqual(USER_DASHBOARD_MAX_HISTORY_BANKS, 20)
        payload = _compute_user_dashboard_from_facts(1, self.db)
        covered = sorted(
            row["bank_id"] for row in payload["banks"] if row["score_history"]
        )
        self.assertEqual(len(covered), USER_DASHBOARD_MAX_HISTORY_BANKS)
        # The recency order is newest submission first.  Bank 01 submitted
        # again 100 minutes in (its wrong-question exam), so it leads the
        # list; banks 07..25 follow and the six-minute-old bank 06 is the
        # one that drops out of the twenty-identity window.
        self.assertEqual(covered, [1] + list(range(7, 26)))


class SourcePatternTests(unittest.TestCase):
    """Pin the source so the unbounded patterns cannot sneak back in."""

    def test_admin_reader_has_no_python_merge_sort_or_truncate(self) -> None:
        source = inspect.getsource(_compute_admin_dashboard_from_facts)
        for banned in ("user_activity_map", "identity_rows", ".sort(", "[:20]"):
            self.assertNotIn(banned, source)

    def test_top_query_limits_in_sql(self) -> None:
        source = inspect.getsource(_admin_activity_top_query)
        self.assertIn(".limit(", source)

    def test_user_reader_has_no_per_question_dump_or_unbounded_windows(self) -> None:
        source = inspect.getsource(_compute_user_dashboard_from_facts)
        for banned in ("_wrong_questions", ".distinct().all()"):
            self.assertNotIn(banned, source)
        module_source = inspect.getsource(users_module)
        self.assertIn("USER_DASHBOARD_MAX_HISTORY_BANKS = 20", module_source)
        self.assertIn("limit(USER_DASHBOARD_MAX_HISTORY_BANKS)", module_source)


if __name__ == "__main__":
    unittest.main()
