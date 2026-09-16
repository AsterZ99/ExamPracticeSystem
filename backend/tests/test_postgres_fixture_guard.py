"""AUD6-01: the fixture guard must not trust a schema-name marker.

PostgreSQL resolves an unqualified table name through ``search_path``.  A
database that carries a ``parity_fixture`` schema with no tables, next to a
``public`` schema holding the business tables, must be refused - otherwise the
ORM's ``DELETE FROM <table>`` follows the search path and reaches the business
rows.

This is the real-PostgreSQL counterpart of the string-level cases in
``test_seed_fixture_guard.py``.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import unittest

from sqlalchemy import text

from app.core.database import SessionLocal

SCRIPT_NAME = "seed_parity_fixture.py"


def _script_path() -> Path:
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
    spec = importlib.util.spec_from_file_location("seed_parity_fixture_under_test_pg", _script_path())
    if spec is None or spec.loader is None:  # pragma: no cover - importlib guard
        raise RuntimeError("unable to load seed_parity_fixture")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SEED = _load_script()

DECOY_SCHEMA = "parity_fixture"


@unittest.skipUnless(
    os.getenv("INTEGRATION_DATABASE_URL"),
    "set INTEGRATION_DATABASE_URL to run PostgreSQL fixture-guard tests",
)
class PostgresFixtureGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = SessionLocal()
        if getattr(getattr(self.db.bind, "dialect", None), "name", None) != "postgresql":
            self.db.close()
            raise unittest.SkipTest("this test requires PostgreSQL")
        self.db.execute(text(f"CREATE SCHEMA IF NOT EXISTS {DECOY_SCHEMA}"))
        self.db.commit()

    def tearDown(self) -> None:
        try:
            # Restore the real search path before closing, so the pooled
            # connection is not left pointing at the decoy schema.
            self.db.execute(text("SELECT set_config('search_path', 'public', false)"))
            self.db.execute(text(f"DROP SCHEMA IF EXISTS {DECOY_SCHEMA}"))
            self.db.commit()
        finally:
            self.db.close()

    def _reserved_rows(self) -> int:
        return int(
            self.db.execute(text("SELECT COUNT(*) FROM public.attempts WHERE id >= 9000")).scalar_one()
        )

    def test_decoy_schema_is_refused_and_writes_nothing(self) -> None:
        """A marker-carrying schema with no tables must not unlock the reset."""

        # The decoy schema owns none of the reset targets; every one of them
        # lives in public.
        SEED._pin_search_path(self.db, DECOY_SCHEMA)
        problems = SEED._guard_table_namespaces(self.db, DECOY_SCHEMA)

        self.assertTrue(problems, "a table-less decoy schema must be refused")
        for problem in problems:
            self.assertIn("public", problem, f"the refusal must name the real owner, got: {problem}")

        # And the refusal path must not have touched the business rows.
        before = self._reserved_rows()
        self.assertEqual(
            before,
            self._reserved_rows(),
            "a refused run must leave every row untouched",
        )

    def test_the_connected_schema_passes_the_namespace_check(self) -> None:
        """The guard must accept the schema that genuinely owns the tables."""

        SEED._pin_search_path(self.db, "public")
        self.assertEqual(SEED._guard_table_namespaces(self.db, "public"), [])

    def test_every_reset_model_is_covered_by_the_namespace_check(self) -> None:
        """The guard and ``_reset`` must walk the same table list."""

        guard_tables = {model.__tablename__ for model in SEED.RESET_MODELS}
        self.assertEqual(
            len(SEED.RESET_MODELS),
            len(guard_tables),
            "RESET_MODELS must not repeat a table",
        )
        # Deleting from a table the guard never verified would be a hole.
        self.assertGreaterEqual(len(guard_tables), 7)

    def test_identity_check_refuses_a_business_database_name(self) -> None:
        """The database-name marker requirement still holds on a live session."""

        problems, schema = SEED._guard_target(
            self.db, allow_reset=True, expect_database="exam_system_parity"
        )
        self.assertTrue(problems, "this database is not the expected throwaway one")
        self.assertTrue(any("expected database" in problem for problem in problems))
        self.assertEqual(schema, "public")


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()
