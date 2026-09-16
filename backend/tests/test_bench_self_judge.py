"""Reverse unit tests for the bench self-judge (AUD9-04 / AUD10-05).

``bench_statistics._self_judge`` is what turns a bench run into a gate:
EXPLAIN replay errors, missing root row counts, a breached row contract,
a pool that did not fully return and missing report fields must all
produce explicit failure reasons (and, in ``run_measure``, exit 1).
These tests load the script the same way the container does (path-based)
and probe each failure branch without touching a database.
"""

from __future__ import annotations

import importlib.util
import os
import unittest
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/exam_system_bench_test")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-at-least-32-characters")
os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")


def _script_path(name: str) -> Path:
    candidates = (
        Path(__file__).parents[2] / "scripts" / name,
        Path(__file__).parents[1] / "scripts" / name,
        Path("/app/scripts") / name,
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise RuntimeError(f"unable to locate {name}")


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(
        f"bench_under_test_{name.replace('.', '_')}", _script_path(name)
    )
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError(f"unable to load {name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BENCH = _load_script("bench_statistics.py")


def _clean_report() -> dict[str, object]:
    return {
        "explain_plans": [{"sql": "SELECT 1", "root_actual_rows": 12}],
        "sql_returns_max_rows": 22,
        "pool": {"current_checked_out": 0, "checkouts": 5, "checkins": 5},
        "admin_dashboard": {},
        "user_dashboard_worst": {},
        "rss": {"delta_bytes": 0},
    }


class BenchSelfJudgeTests(unittest.TestCase):
    def test_clean_report_has_no_problems(self) -> None:
        self.assertEqual(BENCH._self_judge(_clean_report()), [])

    def test_every_failure_branch_is_reported(self) -> None:
        report = _clean_report()
        report["explain_plans"] = [
            {"sql": "SELECT boom", "error": "no such table"},
            {"sql": "SELECT ok"},  # root_actual_rows missing
        ]
        report["sql_returns_max_rows"] = BENCH.MAX_CONTRACT_ROWS + 1
        report["pool"] = {"current_checked_out": 2, "checkouts": 9, "checkins": 7}
        del report["rss"]
        problems = BENCH._self_judge(report)
        self.assertTrue(any("EXPLAIN replay failed" in item for item in problems))
        self.assertTrue(any("no root actual rows" in item for item in problems))
        self.assertTrue(any("breaches" in item for item in problems))
        self.assertTrue(any("did not fully return" in item for item in problems))
        self.assertTrue(any("'rss' missing" in item for item in problems))

    def test_no_plans_at_all_fails(self) -> None:
        problems = BENCH._self_judge(_clean_report() | {"explain_plans": []})
        self.assertTrue(any("no EXPLAIN plans" in item for item in problems))

    def test_missing_max_rows_fails(self) -> None:
        problems = BENCH._self_judge(_clean_report() | {"sql_returns_max_rows": None})
        self.assertTrue(any("sql_returns_max_rows missing" in item for item in problems))


if __name__ == "__main__":
    unittest.main()
