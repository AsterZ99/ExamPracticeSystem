"""Exam-domain display names (Q30 / AUD6-05).

The exam ranking and the CSV export both used to prefer the immutable
``username_snapshot``, so a renamed user appeared with their old name in the
exam results while the admin dashboard already showed the current one.  Both
endpoints now resolve through the same seam, ``_attempt_display_names`` +
``_attempt_display_name``, so testing that seam covers both call sites.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.exams import _attempt_display_name, _attempt_display_names
from app.core.database import Base
from app.models.attempt import Attempt
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.user import User
from app.services.display_names import USER_FALLBACK

LIVE_USER_ID = 7
DELETED_USER_ID = 8
LIVE_USERNAME = "student_current"
OLD_USERNAME = "student_old"
DELETED_LATEST = "gone_new"
DELETED_EARLIER = "gone_old"


class ExamDisplayNameTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.at = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)

        self.db.add_all([
            # The live row deliberately carries a different name from the
            # historical snapshots, so "prefer the snapshot" and "prefer the
            # live row" disagree and the assertion can fail.
            User(id=LIVE_USER_ID, username=LIVE_USERNAME, password_hash="fixture", role="user"),
            # User 8 is intentionally absent: it was deleted.
            QuestionBank(id=1, name="Bank", sort_order=0),
            Question(id=1, type="single", content="Q1", options=["A", "B"], answer="A", bank_id=1),
        ])

        def attempt(identifier: int, user_id: int | None, snapshot_id: int | None,
                    username: str, hours: int) -> Attempt:
            return Attempt(
                id=identifier, user_id=user_id, user_id_snapshot=snapshot_id,
                username_snapshot=username, exam_id=1,
                bank_id_snapshot=1, bank_name_snapshot="Bank",
                answers={}, question_snapshot=None,
                score=10, total_score=20, timestamp=self.at + timedelta(hours=hours),
            )

        self.db.add_all([
            attempt(10, LIVE_USER_ID, LIVE_USER_ID, OLD_USERNAME, 0),
            # Deleted user, renamed once before deletion: the later event must win.
            attempt(11, DELETED_USER_ID, DELETED_USER_ID, DELETED_EARLIER, 1),
            attempt(12, DELETED_USER_ID, DELETED_USER_ID, DELETED_LATEST, 2),
            # No id at all: explicit literal, never blank.
            attempt(13, None, None, "", 3),
        ])
        self.db.commit()

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    def _resolve(self) -> dict[int, str]:
        attempts = self.db.query(Attempt).order_by(Attempt.id).all()
        names = _attempt_display_names(self.db, attempts)
        return {
            int(attempt.id): _attempt_display_name(names, attempt)
            for attempt in attempts
        }

    def test_renamed_user_shows_the_current_name(self) -> None:
        resolved = self._resolve()
        self.assertEqual(resolved[10], LIVE_USERNAME)
        self.assertNotIn(OLD_USERNAME, resolved.values())

    def test_deleted_user_shows_the_latest_snapshot(self) -> None:
        resolved = self._resolve()
        self.assertEqual(resolved[12], DELETED_LATEST)
        self.assertNotIn(DELETED_EARLIER, resolved.values())

    def test_idless_attempt_uses_the_explicit_literal(self) -> None:
        self.assertEqual(self._resolve()[13], USER_FALLBACK)

    def test_live_lookup_only_queries_referenced_users(self) -> None:
        """The live projection must stay bounded by the attempt set."""

        from sqlalchemy import event

        bind = self.db.get_bind()
        statements: list[str] = []

        def before_execute(conn, cursor, statement, parameters, context, executemany):
            statements.append(str(statement))

        event.listen(bind, "before_cursor_execute", before_execute)
        try:
            self._resolve()
        finally:
            event.remove(bind, "before_cursor_execute", before_execute)

        user_queries = [sql for sql in statements if "users" in sql and "SELECT" in sql.upper()]
        self.assertEqual(len(user_queries), 1, f"expected one bounded user lookup, got {user_queries}")
        self.assertIn("IN", user_queries[0], "the live lookup must filter to the observed ids")

    def test_result_is_independent_of_row_order(self) -> None:
        """Re-reading the rows in the opposite order must not change any name."""

        forward = self._resolve()

        attempts = self.db.query(Attempt).order_by(Attempt.id.desc()).all()
        names = _attempt_display_names(self.db, attempts)
        reverse = {
            int(attempt.id): _attempt_display_name(names, attempt)
            for attempt in attempts
        }
        self.assertEqual(forward, reverse)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
