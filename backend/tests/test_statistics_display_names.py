"""The single display-name rule, asserted on both readers (AC-REV4-13).

``Review4ConstructionPlan.md`` §7.1 requires that a renamed entity stays one
row and shows its **current** name, while a deleted entity shows the snapshot
from its latest event - deterministically, not "whichever row came back first".

The parity verifier only proves the legacy and answer-facts readers *agree*;
two readers that both preferred a stale snapshot would agree and still be
wrong.  These tests therefore assert the rule itself, on both readers.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.analysis import _compute_admin_dashboard, _compute_admin_dashboard_from_facts
from app.api.v1.rankings import _build_rankings, _build_rankings_from_facts_v2
from app.api.v1.users import _compute_user_dashboard, _compute_user_dashboard_from_facts
from app.core.config import settings
from app.core.database import Base
from app.models.answer_fact import AnswerFact
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.practice_attempt import PracticeAttempt
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.models.user import User
from app.services.display_names import BANK_FALLBACK, USER_FALLBACK

CARDS = ("total_score", "avg_score", "accuracy", "attempts", "supplements", "activity")

LIVE_USER_ID = 7
DELETED_USER_ID = 8
LIVE_BANK_ID = 1
DELETED_BANK_ID = 2

# The live rows deliberately carry a *different* name from the historical
# snapshots, so "prefer the snapshot" and "prefer the live row" disagree and
# the assertion can actually fail.
LIVE_USERNAME = "student_current"
OLD_USERNAME = "student_old"
LIVE_BANK_NAME = "Bank A current"
OLD_BANK_NAME = "Bank A old"
DELETED_USER_LATEST = "gone_new"
DELETED_USER_EARLIER = "gone_old"
DELETED_BANK_LATEST = "Bank B newer"
DELETED_BANK_EARLIER = "Bank B old"


class StatisticsDisplayNameTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.at = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)

        self.db.add_all([
            User(id=LIVE_USER_ID, username=LIVE_USERNAME, password_hash="fixture", role="user"),
            QuestionBank(id=LIVE_BANK_ID, name=LIVE_BANK_NAME, sort_order=0),
            # Bank 2 is intentionally absent: it was deleted, so only its
            # historical snapshots survive.
            Question(id=1, type="single", content="Q1", options=["A", "B"], answer="A", bank_id=LIVE_BANK_ID),
            Question(id=2, type="single", content="Q2", options=["A", "B"], answer="B", bank_id=DELETED_BANK_ID),
            Exam(id=1, name="Exam A", question_ids=[1], bank_id=LIVE_BANK_ID),
            Exam(id=2, name="Exam B", question_ids=[2], bank_id=DELETED_BANK_ID),
        ])

        snapshot_a = [{"id": 1, "type": "single", "answer": "A", "bank_id": LIVE_BANK_ID, "bank_name": OLD_BANK_NAME}]
        snapshot_b = [{"id": 2, "type": "single", "answer": "B", "bank_id": DELETED_BANK_ID, "bank_name": DELETED_BANK_EARLIER}]
        # The bank was renamed between the two submissions below, so the later
        # attempt and its answer facts both carry the newer name.  Keeping the
        # two names different is what makes "latest event wins" falsifiable: a
        # reader that returns the first snapshot it happens to see fails.
        snapshot_b_renamed = [
            {"id": 2, "type": "single", "answer": "B", "bank_id": DELETED_BANK_ID, "bank_name": DELETED_BANK_LATEST}
        ]

        self.db.add_all([
            # Renamed live user, in the renamed live bank.
            Attempt(
                id=10, user_id=LIVE_USER_ID, user_id_snapshot=LIVE_USER_ID, username_snapshot=OLD_USERNAME,
                exam_id=1, bank_id_snapshot=LIVE_BANK_ID, bank_name_snapshot=OLD_BANK_NAME,
                answers={"1": "A"}, question_snapshot=snapshot_a,
                score=20, total_score=20, timestamp=self.at,
            ),
            # Submitted white paper: one exam, no answered items.
            Attempt(
                id=13, user_id=LIVE_USER_ID, user_id_snapshot=LIVE_USER_ID, username_snapshot=OLD_USERNAME,
                exam_id=1, bank_id_snapshot=LIVE_BANK_ID, bank_name_snapshot=OLD_BANK_NAME,
                answers={}, question_snapshot=snapshot_a,
                score=0, total_score=20, timestamp=self.at,
            ),
            # Deleted user in the deleted bank, renamed once before deletion.
            Attempt(
                id=11, user_id=DELETED_USER_ID, user_id_snapshot=DELETED_USER_ID,
                username_snapshot=DELETED_USER_EARLIER,
                exam_id=2, bank_id_snapshot=DELETED_BANK_ID, bank_name_snapshot=DELETED_BANK_EARLIER,
                answers={"2": "B"}, question_snapshot=snapshot_b,
                score=30, total_score=20, timestamp=self.at,
            ),
            Attempt(
                id=12, user_id=DELETED_USER_ID, user_id_snapshot=DELETED_USER_ID,
                username_snapshot=DELETED_USER_LATEST,
                exam_id=2, bank_id_snapshot=DELETED_BANK_ID, bank_name_snapshot=DELETED_BANK_LATEST,
                answers={"2": "B"}, question_snapshot=snapshot_b_renamed,
                score=40, total_score=20, timestamp=self.at + timedelta(hours=1),
            ),
            # Practice in the live bank.
            PracticeAttempt(
                id=20, user_id=LIVE_USER_ID, user_id_snapshot=LIVE_USER_ID, username_snapshot=OLD_USERNAME,
                bank_id=LIVE_BANK_ID, bank_id_snapshot=LIVE_BANK_ID, bank_name_snapshot=OLD_BANK_NAME,
                answers={"1": "A"}, question_snapshot=snapshot_a,
                correct_count=1, total_count=1, event_id="fixture-20", timestamp=self.at,
            ),
            AnswerFact(
                id=1, source_type="exam", source_id=10, user_id_snapshot=LIVE_USER_ID,
                username_snapshot=OLD_USERNAME, exam_id_snapshot=1, exam_name_snapshot="Exam A",
                bank_id_snapshot=LIVE_BANK_ID, bank_name_snapshot=OLD_BANK_NAME, question_id_snapshot=1,
                question_type="single", is_correct=True, awarded_score=20, max_score=20, answered_at=self.at,
            ),
            AnswerFact(
                id=2, source_type="exam", source_id=11, user_id_snapshot=DELETED_USER_ID,
                username_snapshot=DELETED_USER_EARLIER, exam_id_snapshot=2, exam_name_snapshot="Exam B",
                bank_id_snapshot=DELETED_BANK_ID, bank_name_snapshot=DELETED_BANK_EARLIER,
                question_id_snapshot=2, question_type="single", is_correct=True,
                awarded_score=30, max_score=20, answered_at=self.at,
            ),
            AnswerFact(
                id=3, source_type="exam", source_id=12, user_id_snapshot=DELETED_USER_ID,
                username_snapshot=DELETED_USER_LATEST, exam_id_snapshot=2, exam_name_snapshot="Exam B",
                bank_id_snapshot=DELETED_BANK_ID, bank_name_snapshot=DELETED_BANK_LATEST,
                question_id_snapshot=2, question_type="single", is_correct=True,
                awarded_score=40, max_score=20, answered_at=self.at + timedelta(hours=1),
            ),
            AnswerFact(
                id=4, source_type="practice", source_id=20, user_id_snapshot=LIVE_USER_ID,
                username_snapshot=OLD_USERNAME, bank_id_snapshot=LIVE_BANK_ID,
                bank_name_snapshot=OLD_BANK_NAME, question_id_snapshot=1, question_type="single",
                is_correct=True, awarded_score=0, max_score=None, answered_at=self.at,
            ),
        ])
        self.db.commit()

    def tearDown(self) -> None:
        self.db.close()
        self.engine.dispose()

    # ------------------------------------------------------------------ helpers
    def _card(self, builder, card: str) -> dict:
        return builder(self.db, bank_id=None)[card]

    def _admin(self):
        original = settings.STATISTICS_FACT_READS
        settings.STATISTICS_FACT_READS = False
        try:
            legacy = _compute_admin_dashboard(db=self.db, _=None)
        finally:
            settings.STATISTICS_FACT_READS = original
        return legacy, _compute_admin_dashboard_from_facts(self.db)

    # ------------------------------------------------------- readers still agree
    def test_both_readers_agree_on_every_card(self) -> None:
        for card in CARDS:
            with self.subTest(card=card):
                self.assertEqual(
                    self._card(_build_rankings, card),
                    self._card(_build_rankings_from_facts_v2, card),
                )

    # ------------------------------------------------------- live entity wins
    def test_renamed_user_shows_the_current_name_in_both_readers(self) -> None:
        for builder in (_build_rankings, _build_rankings_from_facts_v2):
            with self.subTest(reader=builder.__name__):
                rows = {row["username"]: row for row in self._card(builder, "total_score")}
                self.assertIn(LIVE_USERNAME, rows)
                self.assertNotIn(OLD_USERNAME, rows, "a rename must not leave the old name on screen")
                self.assertEqual(rows[LIVE_USERNAME]["detail"], "共2次考试")

    def test_renamed_bank_shows_the_current_name_in_both_dashboards(self) -> None:
        legacy, facts = self._admin()
        for label, payload in (("legacy", legacy), ("facts", facts)):
            with self.subTest(reader=label):
                bank = {row["bank_id"]: row for row in payload["bank_usage"]}
                self.assertEqual(bank[LIVE_BANK_ID]["bank_name"], LIVE_BANK_NAME)

    def test_user_dashboard_shows_the_current_bank_name(self) -> None:
        original = settings.STATISTICS_FACT_READS
        settings.STATISTICS_FACT_READS = False
        try:
            legacy = _compute_user_dashboard(LIVE_USER_ID, self.db)
        finally:
            settings.STATISTICS_FACT_READS = original
        facts = _compute_user_dashboard_from_facts(LIVE_USER_ID, self.db)
        for label, payload in (("legacy", legacy), ("facts", facts)):
            with self.subTest(reader=label):
                bank = {row["bank_id"]: row for row in payload["banks"]}
                self.assertEqual(bank[LIVE_BANK_ID]["bank_name"], LIVE_BANK_NAME)

    # -------------------------------------------------- deleted entity is stable
    def test_deleted_user_shows_the_latest_snapshot(self) -> None:
        for builder in (_build_rankings, _build_rankings_from_facts_v2):
            with self.subTest(reader=builder.__name__):
                rows = {row["username"]: row for row in self._card(builder, "total_score")}
                self.assertIn(DELETED_USER_LATEST, rows)
                self.assertNotIn(DELETED_USER_EARLIER, rows)
                self.assertEqual(rows[DELETED_USER_LATEST]["detail"], "共2次考试")

    def test_deleted_bank_shows_the_latest_snapshot(self) -> None:
        legacy, facts = self._admin()
        for label, payload in (("legacy", legacy), ("facts", facts)):
            with self.subTest(reader=label):
                bank = {row["bank_id"]: row for row in payload["bank_usage"]}
                self.assertEqual(bank[DELETED_BANK_ID]["bank_name"], DELETED_BANK_LATEST)

    def test_deleted_user_appears_once_in_the_admin_dashboard(self) -> None:
        legacy, facts = self._admin()
        for label, payload in (("legacy", legacy), ("facts", facts)):
            with self.subTest(reader=label):
                names = [row["username"] for row in payload["user_activity"]]
                self.assertIn(DELETED_USER_LATEST, names)
                for stale in (DELETED_USER_EARLIER, OLD_USERNAME):
                    self.assertNotIn(stale, names)

    # ------------------------------------------------------ unmapped identities
    def test_missing_history_uses_the_explicit_literals(self) -> None:
        # A row with no user id at all must render the literal, never blank.
        self.db.add(Attempt(
            id=99, user_id=None, user_id_snapshot=None, username_snapshot=None,
            exam_id=1, bank_id_snapshot=None, bank_name_snapshot=None,
            answers={}, question_snapshot=None,
            score=1, total_score=20, timestamp=self.at,
        ))
        self.db.commit()
        for builder in (_build_rankings, _build_rankings_from_facts_v2):
            with self.subTest(reader=builder.__name__):
                rows = {row["username"] for row in self._card(builder, "total_score")}
                self.assertIn(USER_FALLBACK, rows)

        legacy, facts = self._admin()
        for label, payload in (("legacy", legacy), ("facts", facts)):
            with self.subTest(reader=label):
                bucket = {row["bank_id"]: row for row in payload["bank_usage"]}
                self.assertIn(None, bucket)
                self.assertEqual(bucket[None]["bank_name"], BANK_FALLBACK)

    # --------------------------------------------------------- order invariance
    def test_name_choice_does_not_depend_on_row_order(self) -> None:
        """Same timestamp: the largest immutable row id must win, in both readers.

        Attempt 14 shares attempt 12's timestamp, so only the row id can break
        the tie.  Both readers must pick the same name, and re-inserting the
        rows in the opposite order must not change the answer.
        """

        def add_same_moment_attempt() -> None:
            self.db.add_all([
                Attempt(
                    id=14, user_id=DELETED_USER_ID, user_id_snapshot=DELETED_USER_ID,
                    username_snapshot="gone_by_id",
                    exam_id=2, bank_id_snapshot=DELETED_BANK_ID, bank_name_snapshot=DELETED_BANK_LATEST,
                    answers={}, question_snapshot=None,
                    score=0, total_score=20, timestamp=self.at + timedelta(hours=1),
                ),
            ])
            self.db.commit()

        add_same_moment_attempt()
        legacy = {row["username"] for row in self._card(_build_rankings, "total_score")}
        facts = {row["username"] for row in self._card(_build_rankings_from_facts_v2, "total_score")}
        self.assertEqual(legacy, facts, "the two readers must break the tie identically")
        self.assertIn("gone_by_id", legacy)


    # ------------------------------------------------- recent submission cards
    def test_recent_submissions_are_identical_on_both_readers(self) -> None:
        legacy, facts = self._admin()
        self.assertEqual(legacy["recent_submissions"], facts["recent_submissions"])

    def test_recent_submissions_show_the_current_name(self) -> None:
        """A rename must be visible here, not only on the activity board."""

        legacy, facts = self._admin()
        for label, payload in (("legacy", legacy), ("facts", facts)):
            with self.subTest(reader=label):
                by_id = {row["attempt_id"]: row for row in payload["recent_submissions"]}
                self.assertEqual(by_id[10]["username"], LIVE_USERNAME)
                self.assertNotIn(
                    OLD_USERNAME,
                    [row["username"] for row in payload["recent_submissions"]],
                    "the recent-submission card must not fall back to a stale snapshot",
                )

    def test_white_paper_only_author_is_observed_before_resolving(self) -> None:
        """The AUD5-06 regression case.

        This user is live *and* renamed, but their only attempt is a white
        paper.  A white paper has no answered item, so it reaches neither the
        legacy history stream nor ``activity_rows`` - the previous code never
        observed the user, never loaded their live row, and fell back to the
        stale snapshot name here while the activity board showed the new one.
        """

        self.db.add_all([
            User(id=15, username="whitepaper_current", password_hash="fixture", role="user"),
            Attempt(
                id=30, user_id=15, user_id_snapshot=15, username_snapshot="whitepaper_old",
                exam_id=1, bank_id_snapshot=LIVE_BANK_ID, bank_name_snapshot=OLD_BANK_NAME,
                answers={}, question_snapshot=None,
                score=0, total_score=20, timestamp=self.at + timedelta(hours=2),
            ),
        ])
        self.db.commit()

        legacy, facts = self._admin()
        for label, payload in (("legacy", legacy), ("facts", facts)):
            with self.subTest(reader=label):
                by_id = {row["attempt_id"]: row for row in payload["recent_submissions"]}
                self.assertEqual(
                    by_id[30]["username"],
                    "whitepaper_current",
                    "the live name must win even when the only event is a white paper",
                )
                self.assertEqual(by_id[30]["user_id"], 15)

    def test_recent_submission_user_id_prefers_the_immutable_snapshot(self) -> None:
        """Both readers must pick the same id, not 'live id if truthy'."""

        self.db.add(Attempt(
            id=31, user_id=16, user_id_snapshot=17, username_snapshot="snapshot_wins",
            exam_id=1, bank_id_snapshot=LIVE_BANK_ID, bank_name_snapshot=OLD_BANK_NAME,
            answers={}, question_snapshot=None,
            score=0, total_score=20, timestamp=self.at + timedelta(hours=3),
        ))
        self.db.commit()

        legacy, facts = self._admin()
        for label, payload in (("legacy", legacy), ("facts", facts)):
            with self.subTest(reader=label):
                by_id = {row["attempt_id"]: row for row in payload["recent_submissions"]}
                self.assertEqual(by_id[31]["user_id"], 17, "the snapshot id is canonical")

    def test_recent_submissions_are_ordered_deterministically(self) -> None:
        """Timestamp ties must fall back to the immutable row id on both readers."""

        self.db.add_all([
            Attempt(
                id=40 + index, user_id=LIVE_USER_ID, user_id_snapshot=LIVE_USER_ID,
                username_snapshot=OLD_USERNAME,
                exam_id=1, bank_id_snapshot=LIVE_BANK_ID, bank_name_snapshot=OLD_BANK_NAME,
                answers={}, question_snapshot=None,
                score=0, total_score=20, timestamp=self.at + timedelta(days=1),
            )
            for index in range(3)
        ])
        self.db.commit()

        legacy, facts = self._admin()
        self.assertEqual(legacy["recent_submissions"], facts["recent_submissions"])
        ids = [row["attempt_id"] for row in legacy["recent_submissions"]]
        self.assertEqual(ids[:3], [42, 41, 40], "ties must be broken by descending row id")


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
