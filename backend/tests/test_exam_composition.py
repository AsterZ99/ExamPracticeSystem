import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from app.api.v1.exams import _auto_compose_counts


def section(question_type: str, score: int):
    return SimpleNamespace(question_type=question_type, score_per_question=score)


class AutoCompositionTests(unittest.TestCase):
    def test_balanced_random_space_is_not_extreme(self):
        sections = [section(kind, 2) for kind in ("single", "multiple", "judge", "fill")]
        distributions = {
            tuple(_auto_compose_counts(sections, {kind: 100 for kind in ("single", "multiple", "judge", "fill")}))
            for _ in range(100)
        }
        self.assertGreaterEqual(len(distributions), 3)
        for vector in distributions:
            self.assertEqual(sum(count * 2 for count in vector), 100)
            self.assertLessEqual(max(count * 2 for count in vector), 60)

    def test_metadata_reports_single_solution(self):
        sections = [section("single", 50), section("multiple", 50)]
        counts, candidate_count, randomized = _auto_compose_counts(
            sections,
            {"single": 10, "multiple": 10},
            with_metadata=True,
        )
        self.assertEqual(counts, [1, 1])
        self.assertEqual(candidate_count, 1)
        self.assertFalse(randomized)

    def test_impossible_total_has_machine_code(self):
        with self.assertRaises(HTTPException) as ctx:
            _auto_compose_counts([section("fill", 3)], {"fill": 100})
        self.assertEqual(ctx.exception.detail.get("code"), "NO_EXACT_TOTAL")

    def test_insufficient_inventory_has_machine_code(self):
        with self.assertRaises(HTTPException) as ctx:
            _auto_compose_counts(
                [section("single", 2), section("multiple", 2)],
                {"single": 0, "multiple": 10},
            )
        self.assertEqual(ctx.exception.detail.get("code"), "INSUFFICIENT_QUESTIONS")

    def test_three_types_reject_single_type_over_sixty_percent(self):
        with self.assertRaises(HTTPException) as ctx:
            _auto_compose_counts(
                [section("single", 70), section("multiple", 15), section("judge", 15)],
                {"single": 2, "multiple": 2, "judge": 2},
            )
        self.assertEqual(ctx.exception.detail.get("code"), "COMPOSITION_IMBALANCED")


if __name__ == "__main__":
    unittest.main()
