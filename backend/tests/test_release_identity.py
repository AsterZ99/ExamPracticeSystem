"""Read-only release identity endpoint (AUD9-03 / AC-R9-02).

``GET /about/release-identity`` is the binding the release service probe
uses to prove it is talking to the instance that just finished the database
phase.  The endpoint must be strictly read-only and expose the connected
database name, the current Alembic revision and the immutable build commit
baked into the image at build time.  These tests call the collector
directly against an in-memory SQLite engine (no HTTP server needed).
"""

from __future__ import annotations

import os
import unittest
import unittest.mock

from sqlalchemy import create_engine, text

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-at-least-32-characters")
os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

from app.api.v1 import about  # noqa: E402


class ReleaseIdentityCollectorTests(unittest.TestCase):
    """``_collect_release_identity`` is a pure-read snapshot of identity."""

    def test_reports_revision_and_commit_on_a_real_engine(self) -> None:
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('030')"))
        with unittest.mock.patch.object(about, "engine", engine):
            identity = about._collect_release_identity(db=None)
        self.assertEqual(identity["database"]["revision"], "030")
        # SQLite is not PostgreSQL: current_database() is not queried, the
        # name stays None instead of erroring.
        self.assertIsNone(identity["database"]["name"])
        self.assertEqual(identity["backend"]["version"], about._BACKEND_VERSION)

    def test_survives_a_missing_alembic_table(self) -> None:
        engine = create_engine("sqlite:///:memory:")  # no alembic_version
        with unittest.mock.patch.object(about, "engine", engine):
            identity = about._collect_release_identity(db=None)
        self.assertIsNone(identity["database"]["revision"])
        self.assertIsNone(identity["database"]["name"])

    def test_build_commit_is_read_from_the_image_file(self) -> None:
        with unittest.mock.patch("builtins.open", unittest.mock.mock_open(read_data="cf67f7a\n")):
            self.assertEqual(about._read_release_commit(), "cf67f7a")
        # Outside a release image the file does not exist: the value must
        # say "development" instead of pretending to be a build (AUD9-03).
        with unittest.mock.patch("builtins.open", side_effect=OSError):
            self.assertEqual(about._read_release_commit(), "development")


if __name__ == "__main__":
    unittest.main()
