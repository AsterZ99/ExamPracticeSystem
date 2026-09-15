import unittest
from datetime import datetime, timezone

from app.core.time import BEIJING_TZ, now_beijing, to_beijing, to_utc


class TimeContractTests(unittest.TestCase):
    def test_aware_instants_are_rendered_in_beijing_without_shifting(self) -> None:
        utc_value = datetime(2026, 9, 14, 0, 0, tzinfo=timezone.utc)
        beijing = to_beijing(utc_value)
        self.assertIsNotNone(beijing)
        self.assertEqual(beijing.tzinfo, BEIJING_TZ)
        self.assertEqual(beijing.hour, 8)
        self.assertEqual(beijing.utcoffset().total_seconds(), 8 * 3600)

    def test_beijing_conversion_is_idempotent_for_a_beijing_server_clock(self) -> None:
        """An OS already set to Beijing must not cause a second +08 shift."""
        current = now_beijing()
        converted = to_beijing(current)
        self.assertIsNotNone(converted)
        self.assertEqual(converted.tzinfo, BEIJING_TZ)
        self.assertEqual(converted, current)
        self.assertAlmostEqual(converted.timestamp(), current.timestamp(), places=6)

    def test_naive_user_input_is_interpreted_as_beijing(self) -> None:
        local_value = datetime(2026, 9, 14, 8, 0)
        utc_value = to_utc(local_value)
        self.assertIsNotNone(utc_value)
        self.assertEqual(utc_value.tzinfo, timezone.utc)
        self.assertEqual(utc_value.hour, 0)

    def test_none_is_preserved(self) -> None:
        self.assertIsNone(to_beijing(None))
        self.assertIsNone(to_utc(None))
