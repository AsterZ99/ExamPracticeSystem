"""Bounded-report tests for the facts parity verifier (AUD5-05).

``--max-diffs`` only capped the ``differences`` sample list.  ``_shape`` still
recursed through every key of a failing response and ``failed_scopes`` grew once
per distinct failing scope, so a large difference set could inflate the
archived report and disclose an unbounded number of field names and entity IDs.

These tests pin the two new bounds and, just as importantly, pin that bounding
the report does **not** weaken the failure signal: ``total_differences`` and
``match`` are still derived from every comparison.
"""

from __future__ import annotations

import json
import os
import importlib.util
from pathlib import Path
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/exam_system_parity")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-at-least-32-characters")
os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

SCRIPT_NAME = "verify_answer_facts.py"


def _script_path() -> Path:
    """Locate the verifier in both supported layouts (repo and container)."""

    candidates = (
        Path(__file__).parents[2] / "scripts" / SCRIPT_NAME,
        Path(__file__).parents[1] / "scripts" / SCRIPT_NAME,
        Path("/app/scripts") / SCRIPT_NAME,
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise RuntimeError(f"unable to locate {SCRIPT_NAME} in {[str(item) for item in candidates]}")


def _load_script():
    spec = importlib.util.spec_from_file_location("verify_answer_facts_under_test", _script_path())
    if spec is None or spec.loader is None:  # pragma: no cover - importlib guard
        raise RuntimeError("unable to load verify_answer_facts")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VERIFY = _load_script()


def _nesting_depth(value: object) -> int:
    if isinstance(value, dict):
        return 1 + max((_nesting_depth(item) for item in value.values()), default=0)
    return 0


class ShapeBoundsTests(unittest.TestCase):
    def test_dict_keys_are_capped_and_truncation_is_reported(self) -> None:
        shaped = VERIFY._shape({f"field_{index:05d}": index for index in range(5000)})
        self.assertEqual(len(shaped), VERIFY.SHAPE_MAX_KEYS + 1)
        self.assertEqual(shaped["__truncated_keys__"], 5000 - VERIFY.SHAPE_MAX_KEYS)

    def test_small_dicts_are_not_marked_as_truncated(self) -> None:
        shaped = VERIFY._shape({"a": 1, "b": "two"})
        self.assertNotIn("__truncated_keys__", shaped)
        self.assertEqual(shaped, {"a": "int", "b": "str"})

    def test_nesting_depth_is_capped(self) -> None:
        deep: dict[str, object] = {}
        cursor = deep
        for _ in range(40):
            child: dict[str, object] = {}
            cursor["child"] = child
            cursor = child

        shaped = VERIFY._shape(deep)
        self.assertLessEqual(
            _nesting_depth(shaped),
            VERIFY.SHAPE_MAX_DEPTH + 1,
            "the shape must stop recursing at the depth limit",
        )

    def test_payload_does_not_grow_with_response_size(self) -> None:
        """100x the input must not mean 100x the report entry."""

        def payload_for(count: int) -> str:
            value = {f"field_{index:05d}": index for index in range(count)}
            return json.dumps(VERIFY._shape(value), ensure_ascii=False, sort_keys=True)

        small, large = payload_for(500), payload_for(50_000)
        # The only residual difference is the digit count of the truncated-key
        # counter, which is itself a single bounded field.
        self.assertLessEqual(
            abs(len(small) - len(large)),
            10,
            f"payload grew with input size: {len(small)} -> {len(large)}",
        )
        self.assertLess(len(large), 2_000)

    def test_list_shape_reports_length_and_one_item(self) -> None:
        shaped = VERIFY._shape([{"a": 1}, {"a": 2}, {"a": 3}])
        self.assertEqual(shaped["list_length"], 3)
        self.assertEqual(shaped["item_shape"], {"a": "int"})

    def test_empty_list_shape_is_none(self) -> None:
        self.assertEqual(VERIFY._shape([])["item_shape"], None)


class CompactDiffBoundTests(unittest.TestCase):
    def test_compact_diff_payload_is_bounded_for_a_large_response(self) -> None:
        left = {f"field_{index:05d}": {"nested": index} for index in range(20_000)}
        right: dict[str, object] = {}

        diff = VERIFY._compact_diff(left, right)
        self.assertIsNotNone(diff)
        payload = json.dumps(diff, ensure_ascii=False)
        self.assertLess(
            len(payload),
            20_000,
            "a large failing response must not produce an unbounded report entry",
        )

    def test_identical_values_produce_no_diff(self) -> None:
        self.assertIsNone(VERIFY._compact_diff({"a": [1, 2]}, {"a": [1, 2]}))

    def test_differing_paths_are_bounded(self) -> None:
        left = {f"field_{index:05d}": index for index in range(1000)}
        right = {f"field_{index:05d}": index + 1 for index in range(1000)}
        paths = VERIFY._differing_paths(left, right)
        self.assertLessEqual(len(paths), 12)


class ReporterBoundsTests(unittest.TestCase):
    def test_failed_scopes_are_capped_while_the_count_stays_exact(self) -> None:
        reporter = VERIFY._Reporter(max_diffs=5)
        for index in range(200):
            reporter.add({"index": index}, {"scope": "user-dashboard", "user_id": index})

        self.assertEqual(reporter.total, 200, "every difference must still be counted")
        self.assertEqual(len(reporter.samples), 5)
        self.assertEqual(len(reporter.failed_scopes), VERIFY.FAILED_SCOPE_LIMIT)
        self.assertEqual(reporter.distinct_failed_scopes, 200)
        self.assertTrue(reporter.failed_scopes_truncated)

    def test_repeated_failures_in_one_scope_are_named_once(self) -> None:
        reporter = VERIFY._Reporter(max_diffs=10)
        for _ in range(3):
            reporter.add({"a": 1}, {"scope": "rankings", "bank_id": None})

        self.assertEqual(reporter.total, 3)
        self.assertEqual(reporter.distinct_failed_scopes, 1)
        self.assertEqual(len(reporter.failed_scopes), 1)
        self.assertFalse(reporter.failed_scopes_truncated)

    def test_a_scope_evicted_by_the_cap_is_not_recounted(self) -> None:
        """The old membership test broke once the emitted list was full."""

        reporter = VERIFY._Reporter(max_diffs=1, max_failed_scopes=3)
        for index in range(10):
            reporter.add({"index": index}, {"scope": "u", "user_id": index})
        # Re-report the first scope, which no longer fits inside the capped list.
        reporter.add({"index": 0}, {"scope": "u", "user_id": 0})

        self.assertEqual(reporter.distinct_failed_scopes, 10)
        self.assertEqual(len(reporter.failed_scopes), 3)
        self.assertTrue(reporter.failed_scopes_truncated)

    def test_truncation_flag_is_false_below_the_cap(self) -> None:
        reporter = VERIFY._Reporter(max_diffs=10)
        reporter.add({"a": 1}, {"scope": "analysis"})
        self.assertFalse(reporter.failed_scopes_truncated)

    def test_max_diffs_cannot_mask_a_failure(self) -> None:
        """The exit-code signal must not depend on the bounded sample."""

        reporter = VERIFY._Reporter(max_diffs=1)
        for index in range(50):
            reporter.add({"index": index}, {"scope": "user-dashboard", "user_id": index})

        self.assertEqual(len(reporter.samples), 1)
        self.assertEqual(reporter.total, 50)
        self.assertNotEqual(reporter.total, 0, "a capped sample must not look like success")


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
