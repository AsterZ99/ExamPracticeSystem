"""Regression tests for the non-destructive 024 migration preflight."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

from sqlalchemy import create_engine, text


MIGRATION_PATH = Path(__file__).parents[1] / "alembic" / "versions" / "024_unique_attempt_per_session.py"


class _FakeOperations:
    def __init__(self, connection) -> None:
        self.connection = connection
        self.index_created = False

    def get_bind(self):
        return self.connection

    def create_index(self, *_args, **_kwargs):
        self.index_created = True


def _load_migration():
    spec = importlib.util.spec_from_file_location("migration_024_under_test", MIGRATION_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - importlib guard
        raise RuntimeError("unable to load migration 024")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Migration024PreflightTests(unittest.TestCase):
    def test_duplicate_session_ids_stop_before_index_without_mutating_attempts(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE attempts (session_id INTEGER, score INTEGER)"))
            connection.execute(text("INSERT INTO attempts (session_id, score) VALUES (7, 88), (7, 77)"))

            migration = _load_migration()
            operations = _FakeOperations(connection)
            migration.op = operations

            with self.assertRaisesRegex(RuntimeError, r"session_id=7 count=2"):
                migration.upgrade()

            attempts, score_sum = connection.execute(
                text("SELECT COUNT(*), COALESCE(SUM(score), 0) FROM attempts")
            ).one()
            self.assertEqual((attempts, score_sum), (2, 165))
            self.assertFalse(operations.index_created)


if __name__ == "__main__":
    unittest.main()
