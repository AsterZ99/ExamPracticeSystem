"""Real-PostgreSQL migration lanes from the real production baseline (AUD7-01).

``Review4ConstructionPlan.md`` §7.4 requires two lanes to be exercised on a
throwaway PostgreSQL database, and ``Review7AcceptanceReport.md`` AUD7-01
extends the baseline down to revision ``014`` - the actual version of the
online database - because a ``023`` baseline never exercised the data
backfills, foreign-key rebuilds and question-score moves of migrations
``015~023``.

Two classes share one harness:

* ``PostgresMigrationLane023Tests`` walks ``023 -> head`` (AC-REV4-21).
* ``PostgresMigrationLane014Tests`` walks ``014 -> head`` on a small but
  complete business sample (2 users, 2 banks, 3 questions, 2 exams, 2 exam
  sessions, 2 attempts, 1 practice attempt, 1 supplement) and asserts
  row counts, scores and every snapshot field survive the whole chain.

Each class also runs a *duplicate* lane: two attempts sharing one
``session_id`` must stop the upgrade with an explicit, actionable error,
leave every score intact and every intermediate migration rolled back, and
then succeed after the operator detaches the redundant association **without
deleting a historical score**.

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


class _MigrationLaneHarness(unittest.TestCase):
    """Shared database/lane machinery; subclasses supply seed + assertions."""

    BASE_REVISION: str = ""

    @classmethod
    def setUpClass(cls) -> None:
        cls.integration_url = _integration_url()
        if not cls.integration_url:
            # Plain unittest discovery (SQLite, no integration environment)
            # must skip the lanes, never error on them: the harness creates
            # and drops throwaway databases and is meaningless without one.
            raise unittest.SkipTest(
                "INTEGRATION_DATABASE_URL is required: the lanes create their own "
                "throwaway databases and must not run against the application database"
            )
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
    def _revision(connection) -> str | None:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()

    @staticmethod
    def _score_sum(connection) -> int:
        return int(connection.execute(text("SELECT COALESCE(SUM(score), 0) FROM attempts")).scalar_one())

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

    @staticmethod
    def _table_names(connection) -> set[str]:
        return {
            str(row[0])
            for row in connection.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
            ).all()
        }

    @staticmethod
    def _column_names(connection, table: str) -> set[str]:
        return {
            str(row[0])
            for row in connection.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = :table"
                ),
                {"table": table},
            ).all()
        }

    @staticmethod
    def _count(connection, table: str) -> int:
        return int(connection.execute(text(f'SELECT COUNT(*) FROM "{table}"')).scalar_one())

    @staticmethod
    def _insert_attempt(
        connection,
        *,
        session_id: int,
        score: int,
        total_score: int = 100,
        user_id: int | None = None,
        exam_id: int | None = None,
    ) -> int:
        # ``user_id``/``exam_id`` are optional because the 023+ schema relaxed
        # them; the 014-era lanes MUST pass real values, the columns were
        # still NOT NULL there.
        return int(
            connection.execute(
                text(
                    "INSERT INTO attempts (user_id, exam_id, session_id, answers, score, total_score, timestamp) "
                    "VALUES (:user_id, :exam_id, :session_id, '{}', :score, :total, now()) RETURNING id"
                ),
                {
                    "user_id": user_id,
                    "exam_id": exam_id,
                    "session_id": session_id,
                    "score": score,
                    "total": total_score,
                },
            ).scalar_one()
        )

    @staticmethod
    def _assert_lane_schema_is_known(
        connection, required: dict[str, set[str]], revision: str
    ) -> None:
        """Fail loudly when the baseline schema grew a new required column.

        Every NOT NULL column without a server default must be seeded
        explicitly; an unseeded one would fail the INSERT with a confusing
        error instead of pointing at the migration that added it.
        """

        rows = connection.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND is_nullable = 'NO' "
                "AND column_default IS NULL AND is_identity = 'NO' "
                "AND table_name = ANY(:tables)"
            ),
            {"tables": list(required)},
        ).all()
        actual: dict[str, set[str]] = {}
        for table, column in rows:
            actual.setdefault(str(table), set()).add(str(column))
        for table, expected in required.items():
            unexpected = actual.get(table, set()) - expected
            if unexpected:
                raise AssertionError(
                    f"revision {revision} added required column(s) {sorted(unexpected)} "
                    f"to {table}; update the migration-lane seed before trusting this test"
                )


class PostgresMigrationLane023Tests(_MigrationLaneHarness):
    """AC-REV4-21 evidence: 023 -> head on ordinary and duplicated data."""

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

    # -------------------------------------------------------------------- tests
    def test_normal_lane_upgrades_023_to_head_without_score_loss(self) -> None:
        _name, url = self._create_database("r4_normal")
        _upgrade(url, self.BASE_REVISION)

        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                self._assert_lane_schema_is_known(connection, self.NOT_NULL_LANE_COLUMNS, self.BASE_REVISION)
                self.assertEqual(self._revision(connection), self.BASE_REVISION)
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
        _upgrade(url, self.BASE_REVISION)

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
                    self.BASE_REVISION,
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


class PostgresMigrationLane014Tests(_MigrationLaneHarness):
    """AUD7-01: 014 -> head on the real production baseline.

    The online database is at revision 014, so its rows already carry the
    snapshots that migration 014 backfilled.  The lane reproduces that
    history faithfully: it builds the throwaway database to ``013``, seeds
    the smallest complete business sample in the *legacy* shape (2 users,
    2 banks, 3 questions with the legacy ``score`` column, 2 fixed/empty
    exams, 2 exam sessions, 2 attempts with empty snapshot columns,
    1 practice attempt, 1 supplement), and then walks ``014 -> head``.  That
    way the real 014 snapshot backfill, 017's historical snapshots, 018's
    score move and 028's bank snapshots all execute on lane data instead of
    being assumed.

    The duplicate lane proves the 024 refusal still rolls the whole journey
    back to 014 when it starts there.
    """

    BASE_REVISION = "014"
    #: The business sample is seeded at 013 so the journey includes the real
    #: 014 snapshot backfill, exactly like the production upgrade will.
    SEED_REVISION = "013"

    #: Every NOT NULL column without a server default, as of revision 013/014.
    #: ``attempts.user_id``/``exam_id`` are still NOT NULL here (017 relaxes
    #: them), and ``questions.score`` still exists (018 drops it).
    NOT_NULL_LANE_COLUMNS: dict[str, set[str]] = {
        "users": {"username", "password_hash"},
        "exams": {"name", "question_ids"},
        "exam_sessions": {"user_id", "exam_id", "question_ids", "question_snapshot", "expires_at"},
        "attempts": {"user_id", "exam_id", "answers"},
        "practice_attempts": {"user_id", "answers"},
        "knowledge_supplements": {"question_id", "user_id", "content"},
        "questions": {"type", "content", "answer"},
    }

    def _seed_legacy_sample(self, url: str) -> dict[str, int]:
        """Seed the legacy-shaped business sample at revision 013."""
        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                self._assert_lane_schema_is_known(
                    connection, self.NOT_NULL_LANE_COLUMNS, self.SEED_REVISION
                )
                self.assertEqual(self._revision(connection), self.SEED_REVISION)

                def scalar(sql: str, **params: object) -> int:
                    return int(connection.execute(text(sql), params).scalar_one())

                ids: dict[str, int] = {}
                ids["user1"] = scalar(
                    "INSERT INTO users (username, password_hash, role) "
                    "VALUES ('r7_mig_user1', 'integration-test-only', 'user') RETURNING id"
                )
                ids["user2"] = scalar(
                    "INSERT INTO users (username, password_hash, role) "
                    "VALUES ('r7_mig_user2', 'integration-test-only', 'user') RETURNING id"
                )
                ids["bank1"] = scalar(
                    "INSERT INTO question_banks (name, description) VALUES ('r7_bank1', 'lane') RETURNING id"
                )
                ids["bank2"] = scalar(
                    "INSERT INTO question_banks (name, description) VALUES ('r7_bank2', 'lane') RETURNING id"
                )
                ids["q301"] = scalar(
                    "INSERT INTO questions (type, content, options, answer, score, tags, bank_id) "
                    "VALUES ('single', 'r7_q301_content', '[\"A\",\"B\",\"C\",\"D\"]', 'A', 2, '[]', :bank) "
                    "RETURNING id",
                    bank=ids["bank1"],
                )
                ids["q302"] = scalar(
                    "INSERT INTO questions (type, content, options, answer, score, tags, bank_id) "
                    "VALUES ('judge', 'r7_q302_content', NULL, '正确', 3, '[]', :bank) "
                    "RETURNING id",
                    bank=ids["bank1"],
                )
                ids["q303"] = scalar(
                    "INSERT INTO questions (type, content, options, answer, score, tags, bank_id) "
                    "VALUES ('single', 'r7_q303_content', '[\"A\",\"B\"]', 'B', 1, '[]', :bank) "
                    "RETURNING id",
                    bank=ids["bank2"],
                )
                ids["exam1"] = scalar(
                    "INSERT INTO exams (name, question_ids, creator_id, bank_id, visibility) "
                    "VALUES ('r7 固定试卷', :qids, :creator, :bank, 'official') RETURNING id",
                    qids=f"[{ids['q301']},{ids['q302']}]",
                    creator=ids["user1"],
                    bank=ids["bank1"],
                )
                ids["exam2"] = scalar(
                    "INSERT INTO exams (name, question_ids, creator_id, bank_id, visibility) "
                    "VALUES ('r7 空卷', '[]', :creator, :bank, 'official') RETURNING id",
                    creator=ids["user1"],
                    bank=ids["bank2"],
                )
                # exam_sessions at 013/014 has no status/draft columns yet (022).
                ids["session1"] = scalar(
                    "INSERT INTO exam_sessions (user_id, exam_id, question_ids, question_snapshot, expires_at) "
                    "VALUES (:user_id, :exam_id, :qids, '[]', now() + interval '1 hour') RETURNING id",
                    user_id=ids["user1"],
                    exam_id=ids["exam1"],
                    qids=f"[{ids['q301']},{ids['q302']}]",
                )
                ids["session2"] = scalar(
                    "INSERT INTO exam_sessions (user_id, exam_id, question_ids, question_snapshot, expires_at) "
                    "VALUES (:user_id, :exam_id, '[]', '[]', now() + interval '1 hour') RETURNING id",
                    user_id=ids["user2"],
                    exam_id=ids["exam2"],
                )
                # A fully answered fixed-paper attempt (2 + 3 = 5 points) and a
                # white paper.  Snapshot columns stay NULL: migration 014's
                # backfill must fill them during the journey, exactly as it did
                # on the production data.
                ids["attempt1"] = scalar(
                    "INSERT INTO attempts (user_id, exam_id, session_id, answers, score, timestamp) "
                    "VALUES (:user_id, :exam_id, :session_id, :answers, 5, now()) RETURNING id",
                    user_id=ids["user1"],
                    exam_id=ids["exam1"],
                    session_id=ids["session1"],
                    answers='{"%d": "A", "%d": "正确"}' % (ids["q301"], ids["q302"]),
                )
                ids["attempt2"] = scalar(
                    "INSERT INTO attempts (user_id, exam_id, session_id, answers, score, timestamp) "
                    "VALUES (:user_id, :exam_id, :session_id, '{}', 0, now()) RETURNING id",
                    user_id=ids["user2"],
                    exam_id=ids["exam2"],
                    session_id=ids["session2"],
                )
                ids["practice1"] = scalar(
                    "INSERT INTO practice_attempts (user_id, bank_id, answers, correct_count, total_count) "
                    "VALUES (:user_id, :bank, :answers, 1, 1) RETURNING id",
                    user_id=ids["user2"],
                    bank=ids["bank2"],
                    answers='{"%d": "B"}' % ids["q303"],
                )
                ids["supplement1"] = scalar(
                    "INSERT INTO knowledge_supplements (question_id, user_id, content) "
                    "VALUES (:question, :user_id, 'r7_supplement') RETURNING id",
                    question=ids["q301"],
                    user_id=ids["user1"],
                )
                return ids
        finally:
            engine.dispose()

    # -------------------------------------------------------------------- tests
    def test_normal_lane_upgrades_014_to_head_keeping_rows_and_snapshots(self) -> None:
        _name, url = self._create_database("r7_normal")
        _upgrade(url, self.SEED_REVISION)
        ids = self._seed_legacy_sample(url)
        _upgrade(url, self.BASE_REVISION)

        # The 014 backfill must have produced the production shape already:
        # snapshots filled, legacy score columns untouched.
        engine = create_engine(url)
        try:
            with engine.connect() as connection:
                self.assertEqual(self._revision(connection), self.BASE_REVISION)
                first = self._attempt_rows(connection)[ids["attempt1"]]
                self.assertEqual(int(first["total_score"]), 5)
                self.assertEqual([int(qid) for qid in first["question_ids"]], [ids["q301"], ids["q302"]])
                self.assertIn("score", self._column_names(connection, "questions"))
        finally:
            engine.dispose()

        expected_counts = {
            "users": 2,
            "question_banks": 2,
            "questions": 3,
            "exams": 2,
            "exam_sessions": 2,
            "attempts": 2,
            "practice_attempts": 1,
            "knowledge_supplements": 1,
        }

        _upgrade(url, "head")

        engine = create_engine(url)
        try:
            with engine.connect() as connection:
                self.assertEqual(self._revision(connection), _head_revision(url))

                # 1. Every business row survived the whole chain.
                for table, expected in expected_counts.items():
                    self.assertEqual(
                        self._count(connection, table),
                        expected,
                        f"table {table} lost rows during 014 -> head",
                    )

                # 2. Scores are preserved: 5 for the answered paper, 0 white paper.
                self.assertEqual(self._score_sum(connection), 5)
                attempt_rows = self._attempt_rows(connection)
                self.assertEqual(set(attempt_rows), {ids["attempt1"], ids["attempt2"]})
                first = attempt_rows[ids["attempt1"]]
                self.assertEqual(int(first["score"]), 5)
                self.assertEqual(int(first["total_score"]), 5)
                self.assertEqual([int(qid) for qid in first["question_ids"]], [ids["q301"], ids["q302"]])
                snapshot = first["question_snapshot"]
                self.assertIsInstance(snapshot, list)
                self.assertEqual(len(snapshot), 2)
                by_qid = {int(item["id"]): item for item in snapshot}
                self.assertEqual(int(by_qid[ids["q301"]]["score"]), 2)
                self.assertEqual(int(by_qid[ids["q302"]]["score"]), 3)
                self.assertTrue(all(item["correct"] for item in snapshot))
                self.assertEqual(by_qid[ids["q301"]]["user_answer"], "A")
                self.assertEqual(by_qid[ids["q302"]]["user_answer"], "正确")

                # 3. Identity snapshots (014/017) are filled deterministically.
                self.assertEqual(int(first["user_id_snapshot"]), ids["user1"])
                self.assertEqual(first["username_snapshot"], "r7_mig_user1")
                self.assertEqual(first["exam_name_snapshot"], "r7 固定试卷")

                # 4. Legacy question scores moved to the exam (018) and the
                #    column itself is gone.
                self.assertNotIn("score", self._column_names(connection, "questions"))
                score_map = connection.execute(
                    text("SELECT question_score_map FROM exams WHERE id = :exam"),
                    {"exam": ids["exam1"]},
                ).scalar_one()
                self.assertEqual(score_map, {str(ids["q301"]): 2, str(ids["q302"]): 3})
                sections = set(
                    connection.execute(
                        text(
                            "SELECT question_type, question_count, score_per_question "
                            "FROM exam_sections WHERE exam_id = :exam"
                        ),
                        {"exam": ids["exam1"]},
                    ).all()
                )
                self.assertEqual(sections, {("single", 1, 2), ("judge", 1, 3)})

                # 5. Attempt bank snapshots (028, from the live exam relation).
                self.assertEqual(int(first["bank_id_snapshot"]), ids["bank1"])
                self.assertEqual(first["bank_name_snapshot"], "r7_bank1")

                # 6. Practice event snapshots (017) survived.
                practice = connection.execute(
                    text(
                        "SELECT user_id_snapshot, username_snapshot, bank_id_snapshot, "
                        "bank_name_snapshot, question_snapshot FROM practice_attempts WHERE id = :id"
                    ),
                    {"id": ids["practice1"]},
                ).mappings().one()
                self.assertEqual(int(practice["user_id_snapshot"]), ids["user2"])
                self.assertEqual(practice["username_snapshot"], "r7_mig_user2")
                self.assertEqual(int(practice["bank_id_snapshot"]), ids["bank2"])
                self.assertEqual(practice["bank_name_snapshot"], "r7_bank2")
                practice_snapshot = practice["question_snapshot"]
                self.assertIsInstance(practice_snapshot, list)
                self.assertEqual(len(practice_snapshot), 1)
                self.assertEqual(int(practice_snapshot[0]["id"]), ids["q303"])
                self.assertTrue(practice_snapshot[0]["correct"])

                # 7. Supplement snapshots (017) survived.
                supplement = connection.execute(
                    text(
                        "SELECT question_id_snapshot, question_content_snapshot, username_snapshot "
                        "FROM knowledge_supplements WHERE id = :id"
                    ),
                    {"id": ids["supplement1"]},
                ).mappings().one()
                self.assertEqual(int(supplement["question_id_snapshot"]), ids["q301"])
                self.assertEqual(supplement["question_content_snapshot"], "r7_q301_content")
                self.assertEqual(supplement["username_snapshot"], "r7_mig_user1")

                # 8. The chain really added the later structures.
                self.assertIn("practice_sessions", self._table_names(connection))
                self.assertIn("status", self._column_names(connection, "exam_sessions"))
                self.assertIn("token_version", self._column_names(connection, "users"))
                self.assertIsNotNone(
                    connection.execute(
                        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_attempts_session_id'")
                    ).scalar()
                )
        finally:
            engine.dispose()

    def test_duplicate_lane_from_014_stops_then_recovers_without_score_loss(self) -> None:
        _name, url = self._create_database("r7_duplicate")
        _upgrade(url, self.SEED_REVISION)

        engine = create_engine(url)
        try:
            with engine.begin() as connection:
                user_id = int(
                    connection.execute(
                        text(
                            "INSERT INTO users (username, password_hash, role) "
                            "VALUES ('r7_mig_dup', 'integration-test-only', 'user') RETURNING id"
                        )
                    ).scalar_one()
                )
                exam_id = int(
                    connection.execute(
                        text(
                            "INSERT INTO exams (name, question_ids, creator_id, visibility) "
                            "VALUES ('r7_dup_exam', '[]', :creator, 'official') RETURNING id"
                        ),
                        {"creator": user_id},
                    ).scalar_one()
                )
                session_id = int(
                    connection.execute(
                        text(
                            "INSERT INTO exam_sessions (user_id, exam_id, question_ids, question_snapshot, expires_at) "
                            "VALUES (:user_id, :exam_id, '[]', '[]', now() + interval '1 hour') RETURNING id"
                        ),
                        {"user_id": user_id, "exam_id": exam_id},
                    ).scalar_one()
                )
                canonical = self._insert_attempt(connection, session_id=session_id, score=88, user_id=user_id, exam_id=exam_id)
                detached = self._insert_attempt(connection, session_id=session_id, score=77, user_id=user_id, exam_id=exam_id)
                before = self._score_sum(connection)
                self.assertEqual(before, 165)

            _upgrade(url, self.BASE_REVISION)

            # The refusal must roll the *whole* journey back to 014: no 015
            # table may exist and the 018 column drop must not have happened.
            with self.assertRaises(RuntimeError) as caught:
                _upgrade(url, "head")
            message = str(caught.exception)
            self.assertIn("uq_attempts_session_id", message)
            self.assertIn(f"session_id={session_id}", message)
            self.assertIn("count=2", message)

            with engine.connect() as connection:
                self.assertEqual(
                    self._revision(connection),
                    self.BASE_REVISION,
                    "a refused 014 -> head journey must roll back to the online version",
                )
                self.assertNotIn("notifications", self._table_names(connection))
                self.assertIn("score", self._column_names(connection, "questions"))
                self.assertEqual(self._score_sum(connection), before, "a refused migration must not lose a score")
                self.assertEqual(self._count(connection, "attempts"), 2)

            # Same non-destructive reconciliation as the 023 lane: detach the
            # redundant association, never merge or delete a score.
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE attempts SET session_id = NULL WHERE id = :detached"),
                    {"detached": detached},
                )

            _upgrade(url, "head")

            with engine.connect() as connection:
                self.assertEqual(self._revision(connection), _head_revision(url))
                final_rows = self._attempt_rows(connection)
                self.assertEqual(set(final_rows), {canonical, detached})
                self.assertEqual(int(final_rows[canonical]["score"]), 88)
                self.assertEqual(int(final_rows[detached]["score"]), 77)
                self.assertEqual(self._score_sum(connection), before)
                self.assertIsNotNone(
                    connection.execute(
                        text("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_attempts_session_id'")
                    ).scalar()
                )
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
