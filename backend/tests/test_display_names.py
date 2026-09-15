"""Deterministic display-name rules (AC-REV4-13).

These tests pin the three clauses of ``Review4ConstructionPlan.md`` §7.1:

1. a live entity shows its current name, so a rename never splits a row and
   never leaves a stale name on screen;
2. a deleted entity shows the snapshot from its latest event, with the largest
   immutable row id and then the name itself breaking ties, so the result is
   independent of row order;
3. an entity with no immutable id falls back to an explicit literal.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import unittest

from app.services.display_names import (
    BANK_FALLBACK,
    USER_FALLBACK,
    BankNames,
    UserNames,
)
from app.services.statistical_identity import (
    HistoricalName,
    resolve_display_name,
    stable_bank_key,
    stable_user_key,
)


class StatisticalIdentityTests(unittest.TestCase):
    def test_immutable_id_wins_over_the_live_id_and_the_name(self) -> None:
        self.assertEqual(stable_user_key(7, 99, "old"), ("user", 7))
        # A legacy row without the snapshot column falls back to the live id.
        self.assertEqual(stable_user_key(None, 99, "old"), ("user", 99))
        # Two distinct unknown entities must not be silently merged.
        self.assertEqual(stable_user_key(None, None, "a"), ("anonymous", "a"))
        self.assertNotEqual(
            stable_user_key(None, None, "a"),
            stable_user_key(None, None, None),
        )

    def test_bank_key_is_the_immutable_id(self) -> None:
        self.assertEqual(stable_bank_key(3, 9), 3)
        self.assertEqual(stable_bank_key(None, 9), 9)
        self.assertIsNone(stable_bank_key(None, None))

    def test_history_prefers_the_latest_event(self) -> None:
        history = HistoricalName()
        base = datetime(2026, 1, 1)
        history.consider(1, "early", event_at=base, row_id=10)
        history.consider(1, "late", event_at=base + timedelta(days=1), row_id=2)
        self.assertEqual(history.get(1), "late")

    def test_history_breaks_ties_by_row_id_then_name(self) -> None:
        same_moment = datetime(2026, 1, 1)
        history = HistoricalName()
        history.consider(1, "b", event_at=same_moment, row_id=5)
        history.consider(1, "a", event_at=same_moment, row_id=5)
        self.assertEqual(history.get(1), "b", "the name is the final total tie-break")

        history = HistoricalName()
        history.consider(1, "small", event_at=same_moment, row_id=5)
        history.consider(1, "big", event_at=same_moment, row_id=6)
        self.assertEqual(history.get(1), "big")

    def test_history_ignores_rows_without_key_or_name(self) -> None:
        history = HistoricalName()
        history.consider(None, "ignored", event_at=None, row_id=1)
        history.consider(1, None, event_at=None, row_id=1)
        history.consider(1, "", event_at=None, row_id=1)
        self.assertEqual(len(history), 0)

    def test_resolve_display_name_precedence(self) -> None:
        history = HistoricalName()
        history.consider(1, "snapshot", event_at=None, row_id=1)
        self.assertEqual(resolve_display_name("current", history, 1, USER_FALLBACK), "current")
        self.assertEqual(resolve_display_name(None, history, 1, USER_FALLBACK), "snapshot")
        self.assertEqual(resolve_display_name(None, history, 2, USER_FALLBACK), USER_FALLBACK)
        self.assertEqual(resolve_display_name(None, None, 2, USER_FALLBACK), USER_FALLBACK)


class UserNamesTests(unittest.TestCase):
    def test_renamed_user_shows_the_current_name_once(self) -> None:
        names = UserNames.from_live_rows([(7, "新名字")])
        base = datetime(2026, 1, 1)
        first = names.observe_row(user_id_snapshot=7, username_snapshot="旧名字", event_at=base, row_id=1)
        second = names.observe_row(user_id_snapshot=7, username_snapshot="旧名字", event_at=base, row_id=2)
        self.assertEqual(first, second, "a rename must not split the row")
        self.assertEqual(names.name(first), "新名字")

    def test_deleted_user_uses_the_latest_snapshot(self) -> None:
        names = UserNames()
        base = datetime(2026, 1, 1)
        names.observe_row(user_id_snapshot=7, username_snapshot="最早", event_at=base, row_id=9)
        names.observe_row(user_id_snapshot=7, username_snapshot="最近", event_at=base + timedelta(hours=1), row_id=1)
        self.assertEqual(names.name(UserNames.key(7)), "最近")

    def test_deleted_user_without_history_uses_the_literal(self) -> None:
        names = UserNames()
        self.assertEqual(names.name(UserNames.key(99)), USER_FALLBACK)

    def test_unknown_rows_keep_distinct_anonymous_keys(self) -> None:
        names = UserNames()
        a = names.observe_row(username_snapshot="甲", row_id=1)
        b = names.observe_row(username_snapshot="乙", row_id=2)
        self.assertNotEqual(a, b)
        self.assertEqual(names.name(a), "甲")
        self.assertEqual(names.name(b), "乙")
        self.assertEqual(names.name(names.key(None, None, None)), USER_FALLBACK)

    def test_resolution_is_independent_of_observation_order(self) -> None:
        base = datetime(2026, 1, 1)
        rows = [
            {"user_id_snapshot": 7, "username_snapshot": "旧", "event_at": base, "row_id": 3},
            {"user_id_snapshot": 7, "username_snapshot": "新", "event_at": base + timedelta(days=1), "row_id": 1},
        ]
        forward = UserNames()
        for row in rows:
            forward.observe_row(**row)
        backward = UserNames()
        for row in reversed(rows):
            backward.observe_row(**row)
        key = UserNames.key(7)
        self.assertEqual(forward.name(key), backward.name(key))
        self.assertEqual(forward.name(key), "新")

    def test_live_rows_without_a_username_are_ignored(self) -> None:
        names = UserNames.from_live_rows([(7, None), (None, "x"), (8, "有效")])
        self.assertEqual(names.name(UserNames.key(8)), "有效")
        self.assertEqual(names.name(UserNames.key(7)), USER_FALLBACK)


class BankNamesTests(unittest.TestCase):
    def test_renamed_bank_shows_the_current_name_once(self) -> None:
        names = BankNames.from_live_rows([(5, "现用题库名")])
        base = datetime(2026, 1, 1)
        first = names.observe_row(bank_id_snapshot=5, bank_name_snapshot="旧题库名", event_at=base, row_id=1)
        second = names.observe_row(bank_id_snapshot=5, bank_name_snapshot="旧题库名", event_at=base, row_id=2)
        self.assertEqual(first, second)
        self.assertEqual(names.name(first), "现用题库名")

    def test_deleted_bank_uses_the_latest_snapshot_then_the_literal(self) -> None:
        names = BankNames()
        base = datetime(2026, 1, 1)
        names.observe_row(bank_id_snapshot=5, bank_name_snapshot="旧", event_at=base, row_id=4)
        names.observe_row(bank_id_snapshot=5, bank_name_snapshot="更近", event_at=base + timedelta(days=2), row_id=1)
        self.assertEqual(names.name(BankNames.key(5)), "更近")
        self.assertEqual(names.name(BankNames.key(6)), BANK_FALLBACK)

    def test_unknown_bank_bucket_is_the_none_key(self) -> None:
        names = BankNames(live={None: "不应生效"})
        key = names.observe_row(bank_id_snapshot=None, bank_name_snapshot=None, row_id=1)
        self.assertIsNone(key)
        self.assertEqual(names.name(key), BANK_FALLBACK)


if __name__ == "__main__":
    unittest.main()
