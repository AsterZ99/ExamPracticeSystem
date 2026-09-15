"""Real-PostgreSQL 023 -> head migration lanes (AC-REV4-21).

``Review4ConstructionPlan.md`` §7.4 requires two lanes to be exercised on a
throwaway PostgreSQL database:

* the *normal* lane walks ``023 -> head`` on ordinary data and must keep every
  historical score;
* the *duplicate* lane walks ``023 -> head`` on a database that still holds two
  attempts for one ``session_id``.  Migration 024 refuses to add its partial
  unique index in that state, so the lane must stop with an explicit,
  actionable error, leave every score intact, and then succeed after the
  operator merges the duplicates **without deleting a historical score**.

The lanes create and drop their own databases, so the business database and
the integration database used by ``test_postgres_concurrency.py`` are never
touched.  Creating a database needs superuser rights; when the configured role
cannot do that the suite skips with an explicit reason instead of failing.
"""

from __future__ import annotations

import os
from pathlib import Path
import unittest
import uuid

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError

from app.core.config import settings


BACKEND_ROOT = Path(__file__).parents[1]
ALEMBIC_INI = BACKEND_ROOT / "alembic.ini"
ALEMBIC_DIR = BACKEND_ROOT / "alembic"
BASE_REVISION = "023"

#: Every NOT NULL column without a server default, as of revision 023.  The
#: lane asserts this against ``information_schema`` before seeding: if a future
#: migration adds a required column the seed fails loudly here instead of
#: producing a misleading "scores changed" failure.
NOT_NULL_LANE_COLUMNS: dict[str, set[str]] = {
    "users": {"username", "password_hash"},
    "exams": {"name", "question_ids"},
    "exam_sessions": {"user_id", "exam_id", "question_ids", "question_snapshot", "expires_at"},
    "attempts": {"answers"},
}


def _integration_url() -> str | None:
    return os.getenv("INTEGRATION_DATABASE_URL")


def _alembic_config(url: str) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(ALEMBIC_DIR))
    config.set_main_option("sqlalchemy.url", url)
    return config


def _head_revision(url: str) -> str:
    return ScriptDirectory.from_config(_alembic_config(url)).get_current_head()


def _upgrade(url: str, revision: str) -> None:
    # ``alembic/env.py`` injects ``settings.DATABASE_URL`` over whatever the
    # Config carries, so the lane has to point the application settings at its
    # own throwaway database for the duration of the call.
    original = settings.DATABASE_URL
    settings.DATABASE_URL = url
    try:
        command.upgrade(_alembic_config(url), revision)
    finally:
        settings.DATABASE_URL = original


@unittest.skipUnless(
    _integration_url(),
    "set INTEGRATION_DATABASE_URL to run PostgreSQL migration-lane tests",
)
class PostgresMigrationLaneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.integration_url = _integration_url()
        assert cls.integration_url is not None
        cls.base = make_url(cls.integration_url)
        if not cls.base.drivername.startswith("postgresql"):
            raise unittest.SkipTest("R4 migration lanes require PostgreSQL")
        cls.admin_url = cls.base.set(database="postgres").render_as_string(hide_password=False)
        cls.admin_engine = create_engine(cls.admin_url, isolation_level="AUTOCOMMIT")
        try:
            with cls.admin_engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except ProgrammingError as exc:  # pragma: no cover - environment guard
            raise unittest.SkipTest(f"cannot connect to the PostgreSQL admin database: {exc}") from exc
        cls.databases: list[str] = []

    @classmethod
    def tearDownClass(cls) -> None:
        for name in cls.databases:
            try:
                cls._drop_database(name)
            except ProgrammingError:  # pragma: no cover - best-effort cleanup
                pass
        cls.admin_engine.dispose()

    # ------------------------------------------------------------------ helpers
    @classmethod
    def _drop_database(cls, name: str) -> None:
        with cls.admin_engine.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))

    @classmethod
    def _create_database(cls, lane: str) -> tuple[str, str]:
        name = f"{cls.base.database}_{lane}_{uuid.uuid4().hex[:8]}"
        try:
            cls._drop_database(name)
            with cls.admin_engine.connect() as connection:
                connection.execute(text(f'CREATE DATABASE "{name}"'))
        except ProgrammingError as exc:  # pragma: no cover - superuser guard
            raise unittest.SkipTest(
                f"the integration role cannot create databases; run the lanes as a superuser: {exc}"
            ) from exc
        cls.databases.append(name)
        return name, cls.base.set(database=name).render_as_string(hide_password=False)

    @staticmethod
    def _assert_lane_schema_is_known(connection) -> None:
        rows = connection.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND is_nullable = 'NO' "
                "AND column_default IS NULL AND is_identity = 'NO' "
                "AND table_name = ANY(:tables)"
            ),
            {"tables": list(NOT_NULL_LANE_COLUMNS)},
        ).all()
        actual: dict[str, set[str]] = {}
        for table, column in rows:
            actual.setdefault(str(table), set()).add(str(column))
        for table, expected in NOT_NULL_LANE_COLUMNS.items():
            # ``attempts.score`` and friends have server defaults, so only the
            # columns that genuinely need an explicit value are compared.
            unexpected = actual.get(table, set()) - expected
            if unexpected:
                raise AssertionError(
                    f"revision {BASE_REVISION} added required column(s) {sorted(unexpected)} "
                    f"to {table}; update the migration-lane seed before trusting this test"
                )

    @staticmethod
    def _seed(connection) -> dict[str, int]:
        """Insert one user/exam/session and return the ids the lane needs."""
        user_id = int(
            connection.execute(
                text(
                    "INSERT INTO users (username, password_hash, role, must_change_password) "
                    "VALUES ('r4_mig_user', 'integration-test-only', 'user', false) RETURNING id"
                )
            ).scalar_one()
        )
        exam_id = int(
            connection.execute(
                text(
                    "INSERT INTO exams (name, question_ids, creator_id, visibility) "
                    "VALUES ('r4_mig_exam', '[]', :creator, 'official') RETURNING id"
                ),
                {"creator": user_id},
            ).scalar_one()
        )
        session_id = int(
            connection.execute(
                text(
                    "INSERT INTO exam_sessions "
                    "(user_id, exam_id, question_ids, question_snapshot, expires_at, status, draft_answers) "
                    "VALUES (:user_id, :exam_id, '[]', '[]', now(), 'submitted', '{}') RETURNING id"
                ),
                {"user_id": user_id, "exam_id": exam_id},
            ).scalar_one()
        )
        return {"user_id": user_id, "exam_id": exam_id, "session_id": session_id}

    @staticmethod
    def _insert_attempt(connection, *, session_id: int, score: int, total_score: int = 100) -> int:
        return int(
            connection.execute(
                text(
                    "INSERT INTO attempts (session_id, answers, score, total_score, timestamp) "
                    "VALUES (:session_id, '{}', :score, :total, now()) RETURNING id"
                ),
                {"session_id": session_id, "score": score, "total": total_score},
            ).scalar_one()
        )

    @staticmethod
    def _score_sum(connection) -> int:
        return int(connection.execute(text("SELECT COALESCE(SUM(score), 0) FROM attempts")).scalar_one())

    @staticmethod
    def _revision(connection) -> str | None:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()

    @staticmethod
    def _attempt_rows(connection) -> dict[int, dict[str, object]]:
        """Return every attempt row with *all* of its columns, keyed by id.

        The column list is read from the catalogue rather than hard-coded so a
        field-by-field comparison cannot silently miss a column added by an
        earlier migration (AUD5-03).
        """

        columns = [
            row[0]
            for row in connection.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'attempts' ORDER BY column_name"
                )
            ).all()
        ]
        quoted = ", ".join(f'"{name}"' for name in columns)
        rows = connection.execute(text(f"SELECT {quoted} FROM attempts ORDER BY id")).mappings().all()
        return {int(row["id"]): dict(row) for row in rows}

    # -------------------------------------------------------------------- tests
    def test_normal_lane_upgrades_023_to_head_without_score_loss(self) -> None:
        _name, url = self._create_database("r4_normal")
        _upgrade(url, BASE_REVISION)

        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                self._assert_lane_schema_is_known(connection)
                self.assertEqual(self._revision(connection), BASE_REVISION)
                ids = self._seed(connection)
                self._insert_attempt(connection, session_id=ids["session_id"], score=88)
                before = self._score_sum(connection)
                self.assertEqual(before, 88)

            _upgrade(url, "head")

            with engine.connect() as connection:
                self.assertEqual(self._revision(connection), _head_revision(url))
                self.assertEqual(self._score_sum(connection), before, "the normal lane must not lose a score")
                self.assertEqual(
                    int(connection.execute(text("SELECT COUNT(*) FROM attempts")).scalar_one()),
                    1,
                )
                index = connection.execute(
                    text("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_attempts_session_id'")
                ).scalar()
                self.assertIsNotNone(index, "migration 024 must add the partial unique index")
                self.assertIn("UNIQUE", str(index).upper())
        finally:
            engine.dispose()

    def test_duplicate_lane_stops_then_recovers_without_score_loss(self) -> None:
        _name, url = self._create_database("r4_duplicate")
        _upgrade(url, BASE_REVISION)

        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                ids = self._seed(connection)
                canonical = self._insert_attempt(connection, session_id=ids["session_id"], score=88)
                detached = self._insert_attempt(connection, session_id=ids["session_id"], score=77)
                before = self._score_sum(connection)
                self.assertEqual(before, 165)

            # The duplicate lane must stop at 024 with an actionable message
            # instead of discarding an attempt.
            with self.assertRaises(RuntimeError) as caught:
                _upgrade(url, "head")
            message = str(caught.exception)
            self.assertIn("uq_attempts_session_id", message)
            self.assertIn(f"session_id={ids['session_id']}", message)
            self.assertIn("count=2", message)

            with engine.connect() as connection:
                self.assertEqual(
                    self._revision(connection),
                    BASE_REVISION,
                    "a refused migration must roll back, leaving the operator a retriable database",
                )
                self.assertEqual(self._score_sum(connection), before, "a refused migration must not lose a score")
                self.assertEqual(
                    int(connection.execute(text("SELECT COUNT(*) FROM attempts")).scalar_one()),
                    2,
                )

            # Operator reconciliation must only correct the erroneous
            # association: both attempts keep their own identity, score and
            # snapshots.  ``session_id`` is nullable and the 024 index is partial
            # (``WHERE session_id IS NOT NULL``), so detaching the redundant row
            # is enough to satisfy the constraint without deleting history.
            with engine.connect() as connection:
                before_rows = self._attempt_rows(connection)
            self.assertEqual(set(before_rows), {canonical, detached})

            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE attempts SET session_id = NULL WHERE id = :detached"),
                    {"detached": detached},
                )
                after_rows = self._attempt_rows(connection)
                score_sum_after = self._score_sum(connection)

            self.assertEqual(
                set(after_rows),
                {canonical, detached},
                "reconciliation must not remove either historical attempt",
            )
            for attempt_id, before_row in before_rows.items():
                for column, value in before_row.items():
                    if column == "session_id":
                        continue
                    self.assertEqual(
                        after_rows[attempt_id][column],
                        value,
                        f"attempt {attempt_id} column {column} was modified by reconciliation",
                    )

            # Exactly the association changed; both original scores survive and
            # neither row was merged into a synthetic total.
            self.assertEqual(after_rows[canonical]["session_id"], ids["session_id"])
            self.assertIsNone(after_rows[detached]["session_id"])
            self.assertEqual(int(after_rows[canonical]["score"]), 88)
            self.assertEqual(int(after_rows[detached]["score"]), 77)
            self.assertEqual(score_sum_after, before)

            _upgrade(url, "head")

            with engine.connect() as connection:
                self.assertEqual(self._revision(connection), _head_revision(url))
                final_rows = self._attempt_rows(connection)
                self.assertEqual(
                    set(final_rows),
                    {canonical, detached},
                    "the head upgrade must not drop a historical attempt",
                )
                self.assertEqual(int(final_rows[canonical]["score"]), 88)
                self.assertEqual(int(final_rows[detached]["score"]), 77)
                self.assertEqual(
                    self._score_sum(connection),
                    before,
                    "the recovered lane must not lose a score",
                )
                live_sessions = [row["session_id"] for row in final_rows.values() if row["session_id"] is not None]
                self.assertEqual(
                    len(live_sessions),
                    1,
                    "exactly one attempt may keep the session association",
                )
                self.assertIsNotNone(
                    connection.execute(
                        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_attempts_session_id'")
                    ).scalar()
                )
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
