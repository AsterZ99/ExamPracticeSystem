"""Refusal-path tests for the parity fixture's destructive reset guard.

``scripts/seed_parity_fixture.py`` deletes every row with ``id >= 9000`` before
seeding.  AUD5-01 found that it would happily do that against a business
database; AUD6-01 then showed that accepting an isolation marker from the
*schema* name was still unsafe, because an unqualified table name follows
``search_path`` and can fall through to ``public``.

The guard now requires a marker in the **database** name plus an exact
``--expect-database`` match, and separately verifies table ownership via
``pg_class``/``pg_namespace``.  These tests pin every refusal path as a pure
function of strings; the real-PostgreSQL dual-schema scenario lives in
``test_postgres_fixture_guard.py``.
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
ISOLATED_DATABASE = "exam_system_parity"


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
            BUSINESS_DATABASE, BUSINESS_SCHEMA, allow_reset=True, expect_database=BUSINESS_DATABASE
        )
        self.assertTrue(problems, "a business database must never be seeded")
        self.assertTrue(
            any("isolation marker" in problem for problem in problems),
            f"the refusal must name the missing isolation marker, got {problems}",
        )

    def test_missing_allow_reset_is_refused_on_an_isolated_database(self) -> None:
        problems = SEED.target_guard_problems(
            ISOLATED_DATABASE, BUSINESS_SCHEMA, allow_reset=False, expect_database=ISOLATED_DATABASE
        )
        self.assertTrue(problems, "the destructive reset needs explicit confirmation")
        self.assertTrue(
            any("--allow-reset" in problem for problem in problems),
            f"the refusal must tell the operator which flag to pass, got {problems}",
        )

    def test_isolated_database_with_confirmation_is_allowed(self) -> None:
        self.assertEqual(
            SEED.target_guard_problems(
                ISOLATED_DATABASE, BUSINESS_SCHEMA, allow_reset=True, expect_database=ISOLATED_DATABASE
            ),
            [],
        )
        self.assertEqual(
            SEED.target_guard_problems(
                "exam_system_r4", BUSINESS_SCHEMA, allow_reset=True, expect_database="exam_system_r4"
            ),
            [],
        )

    def test_schema_marker_alone_is_not_enough(self) -> None:
        """AUD6-01: a schema called ``parity_fixture`` must not unlock the reset.

        The database name carries no marker, so the reset must be refused even
        though the schema does: an unqualified table name follows search_path
        and can fall through to ``public``.
        """

        problems = SEED.target_guard_problems(
            BUSINESS_DATABASE, "parity_fixture", allow_reset=True, expect_database=BUSINESS_DATABASE
        )
        self.assertTrue(problems, "a schema-only marker must not be accepted")
        self.assertTrue(
            any("isolation marker" in problem for problem in problems),
            f"the refusal must name the missing database marker, got {problems}",
        )

    def test_expect_database_is_mandatory(self) -> None:
        problems = SEED.target_guard_problems(
            ISOLATED_DATABASE, BUSINESS_SCHEMA, allow_reset=True, expect_database=""
        )
        self.assertTrue(problems)
        self.assertTrue(
            any("--expect-database" in problem for problem in problems),
            f"the refusal must demand the exact database name, got {problems}",
        )

    def test_expect_database_mismatch_is_refused(self) -> None:
        problems = SEED.target_guard_problems(
            ISOLATED_DATABASE, BUSINESS_SCHEMA, allow_reset=True, expect_database="exam_system_r4"
        )
        self.assertTrue(problems)
        self.assertTrue(any("expected database" in problem for problem in problems))

    def test_marker_matching_is_case_insensitive(self) -> None:
        """Case differences must not break the marker check itself.

        ``EXAM_SYSTEM_PARITY`` carries the marker, so the only remaining reason
        is the exact-name mismatch with ``exam_system_parity``.
        """

        problems = SEED.target_guard_problems(
            "EXAM_SYSTEM_PARITY", BUSINESS_SCHEMA, allow_reset=True, expect_database="exam_system_parity"
        )
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("expected database", problems[0])

    def test_no_marker_matches_the_business_database(self) -> None:
        """Guard the marker table itself against a catastrophic addition."""

        matching = [marker for marker in SEED.ISOLATION_MARKERS if marker in BUSINESS_DATABASE]
        self.assertEqual(
            matching,
            [],
            f"marker(s) {matching} would treat the business database as disposable",
        )

    def test_every_reason_is_reported_at_once(self) -> None:
        """An operator should see every reason at once, not fix them one at a time."""

        problems = SEED.target_guard_problems(
            BUSINESS_DATABASE, BUSINESS_SCHEMA, allow_reset=False, expect_database=BUSINESS_DATABASE
        )
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(any("--allow-reset" in problem for problem in problems))
        self.assertTrue(any("isolation marker" in problem for problem in problems))


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
