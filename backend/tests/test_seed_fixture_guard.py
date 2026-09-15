"""Refusal-path tests for the parity fixture's destructive reset guard.

``scripts/seed_parity_fixture.py`` deletes every row with ``id >= 9000`` before
seeding.  AUD5-01 found that it would happily do that against a business
database, so the target is now vetted twice over (explicit ``--allow-reset``
plus an isolation marker in the database/schema name) before any DML runs.

These tests pin the three outcomes the audit asked for - wrong database name,
missing destructive flag, and a correctly identified isolated database - as
well as the marker table itself, so adding a marker that accidentally matches
the business database name (``exam_system``) fails here instead of in a
production incident.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import unittest

# The script imports ``app.core.database`` at module scope, which builds the
# settings object and therefore needs these to exist.  Keep the module
# runnable as a single file, mirroring the repository-wide pytest defaults.
os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/exam_system_parity")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-at-least-32-characters")
os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

SCRIPT_NAME = "seed_parity_fixture.py"


def _script_path() -> Path:
    """Locate the fixture script in both supported layouts.

    In the repository it lives at ``<repo>/scripts/`` (three levels up from
    ``backend/tests``), while the container image runs the tests from
    ``/app/tests`` with the script at ``/app/scripts`` (one level up).  Try both
    rather than assuming one, so the same file works in CI and locally.
    """

    candidates = (
        Path(__file__).parents[2] / "scripts" / SCRIPT_NAME,
        Path(__file__).parents[1] / "scripts" / SCRIPT_NAME,
        Path("/app/scripts") / SCRIPT_NAME,
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise RuntimeError(f"unable to locate {SCRIPT_NAME} in {[str(item) for item in candidates]}")


# The real business database name.  Nothing in the marker table may match it.
BUSINESS_DATABASE = "exam_system"
BUSINESS_SCHEMA = "public"


def _load_script():
    spec = importlib.util.spec_from_file_location("seed_parity_fixture_under_test", _script_path())
    if spec is None or spec.loader is None:  # pragma: no cover - importlib guard
        raise RuntimeError("unable to load seed_parity_fixture")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SEED = _load_script()


class FixtureTargetGuardTests(unittest.TestCase):
    def test_business_database_is_refused_even_with_allow_reset(self) -> None:
        problems = SEED.target_guard_problems(
            BUSINESS_DATABASE, BUSINESS_SCHEMA, allow_reset=True
        )
        self.assertTrue(problems, "a business database must never be seeded")
        self.assertTrue(
            any("isolation marker" in problem for problem in problems),
            f"the refusal must name the missing isolation marker, got {problems}",
        )

    def test_missing_allow_reset_is_refused_on_an_isolated_database(self) -> None:
        problems = SEED.target_guard_problems(
            "exam_system_parity", BUSINESS_SCHEMA, allow_reset=False
        )
        self.assertTrue(problems, "the destructive reset needs explicit confirmation")
        self.assertTrue(
            any("--allow-reset" in problem for problem in problems),
            f"the refusal must tell the operator which flag to pass, got {problems}",
        )

    def test_isolated_database_with_confirmation_is_allowed(self) -> None:
        self.assertEqual(
            SEED.target_guard_problems("exam_system_parity", BUSINESS_SCHEMA, allow_reset=True),
            [],
        )
        self.assertEqual(
            SEED.target_guard_problems("exam_system_r4", BUSINESS_SCHEMA, allow_reset=True),
            [],
        )

    def test_expect_database_mismatch_is_refused(self) -> None:
        problems = SEED.target_guard_problems(
            "exam_system_parity",
            BUSINESS_SCHEMA,
            allow_reset=True,
            expect_database="exam_system_r4",
        )
        self.assertTrue(problems)
        self.assertTrue(any("expected database" in problem for problem in problems))

    def test_schema_marker_alone_is_enough(self) -> None:
        """A throwaway schema on a shared server is also a valid target."""

        self.assertEqual(
            SEED.target_guard_problems("scratch", "parity_fixture", allow_reset=True),
            [],
        )

    def test_marker_matching_is_case_insensitive(self) -> None:
        self.assertEqual(
            SEED.target_guard_problems("EXAM_SYSTEM_PARITY", BUSINESS_SCHEMA, allow_reset=True),
            [],
        )

    def test_no_marker_matches_the_business_database(self) -> None:
        """Guard the marker table itself against a catastrophic addition."""

        haystack = f"{BUSINESS_DATABASE}.{BUSINESS_SCHEMA}"
        matching = [marker for marker in SEED.ISOLATION_MARKERS if marker in haystack]
        self.assertEqual(
            matching,
            [],
            f"marker(s) {matching} would treat the business database as disposable",
        )

    def test_both_missing_conditions_are_reported_together(self) -> None:
        """An operator should see every reason at once, not fix them one at a time."""

        problems = SEED.target_guard_problems(
            BUSINESS_DATABASE, BUSINESS_SCHEMA, allow_reset=False
        )
        self.assertEqual(len(problems), 2, problems)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
