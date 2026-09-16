"""Guard tests for the release orchestration entry point (AUD7-02).

``scripts/release_check.py`` is the single fail-stop 014 -> head release
lane.  Two classes of invariant are pinned here without a database:

* the guard refuses to run against anything but the exact, operator-named
  PostgreSQL database with a confirmed backup - the same refusal discipline
  ``seed_parity_fixture.py`` applies to destructive jobs, because a release
  orchestration that runs Alembic against the wrong database is worse than
  no orchestration;
* every maintenance script the orchestration calls must keep its container
  import fallback, so ``python scripts/<name>.py`` works both from the
  repository and from ``/app/scripts`` inside the production image (the
  ``ModuleNotFoundError: No module named 'app'`` regression of AUD7-02).

The full end-to-end run is exercised on a throwaway PostgreSQL database by
the Review7 acceptance procedure; these tests only pin the refusal paths.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path
from unittest import mock
import unittest

os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/exam_system_release")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-at-least-32-characters")
os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

SCRIPT_NAME = "release_check.py"

CONTAINER_FALLBACK_SCRIPTS = (
    "backfill_attempt_bank_snapshots.py",
    "backfill_answer_facts.py",
    "verify_answer_facts.py",
    "release_check.py",
    "bench_statistics.py",
)


def _script_path(name: str) -> Path:
    """Locate a maintenance script in both supported layouts.

    Repository: ``<repo>/scripts/`` (three levels up from ``backend/tests``);
    container: ``/app/scripts`` (one level up).  Try both rather than
    assuming one, so the same file works in CI and locally.
    """

    candidates = (
        Path(__file__).parents[2] / "scripts" / name,
        Path(__file__).parents[1] / "scripts" / name,
        Path("/app/scripts") / name,
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise RuntimeError(f"unable to locate {name} in {[str(item) for item in candidates]}")


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(
        f"release_check_under_test_{name.replace('.', '_')}", _script_path(name)
    )
    if spec is None or spec.loader is None:  # pragma: no cover - importlib guard
        raise RuntimeError(f"unable to load {name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RELEASE = _load_script(SCRIPT_NAME)


def _args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {
        "expect_database": "exam_system_release",
        "confirm_backup_taken": True,
        "batch_size": 500,
        "min_free_bytes": 0,
        "max_unresolved": -1,
        "report_file": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class ReleaseCheckGuardTests(unittest.TestCase):
    """The orchestration must refuse anything but its named target."""

    def test_refuses_when_expect_database_mismatches(self) -> None:
        with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                               "postgresql://user:pass@db:5432/exam_system"):
            exit_code, report = RELEASE.run_release_check(_args(expect_database="other_db"))
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertFalse(report["passed"])
        self.assertIn("does not match", report["refusal"])
        self.assertIn("exam_system", report["refusal"])

    def test_refuses_when_backup_not_confirmed(self) -> None:
        with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                               "postgresql://user:pass@db:5432/exam_system_release"):
            exit_code, report = RELEASE.run_release_check(
                _args(confirm_backup_taken=False)
            )
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertIn("--confirm-backup-taken", report["refusal"])

    def test_refuses_non_postgresql_target(self) -> None:
        with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                               "sqlite:///./local.db"):
            exit_code, report = RELEASE.run_release_check(_args())
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertIn("PostgreSQL", report["refusal"])

    def test_refusal_report_names_the_expectation(self) -> None:
        with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                               "postgresql://user:pass@db:5432/exam_system"):
            _exit_code, report = RELEASE.run_release_check(_args())
        self.assertEqual(report["expect_database"], "exam_system_release")
        self.assertTrue(report["confirm_backup_taken"])

    def test_exit_code_contract(self) -> None:
        self.assertEqual(RELEASE.EXIT_OK, 0)
        self.assertEqual(RELEASE.EXIT_STEP_FAILED, 1)
        self.assertEqual(RELEASE.EXIT_GUARD_REFUSED, 3)
        self.assertNotEqual(
            RELEASE.EXIT_GUARD_REFUSED,
            RELEASE.EXIT_STEP_FAILED,
            "a refusal and a failed step must not be distinguishable only by prose",
        )


class MaintenanceScriptContainerFallbackTests(unittest.TestCase):
    """Every orchestrated script must stay runnable inside /app (AUD7-02).

    AUD7-02 found ``backfill_attempt_bank_snapshots.py`` raising
    ``ModuleNotFoundError`` in the backend container because only some of the
    maintenance scripts carried the ``/app`` fallback.  Pin the fallback for
    all of them as a static source invariant.
    """

    def test_every_orchestrated_script_keeps_the_app_fallback(self) -> None:
        for name in CONTAINER_FALLBACK_SCRIPTS:
            with self.subTest(script=name):
                source = _script_path(name).read_text(encoding="utf-8")
                self.assertIn('Path("/app")', source, f"{name} lost the /app import fallback")

    def test_bench_script_keeps_its_destructive_job_guards(self) -> None:
        source = _script_path("bench_statistics.py").read_text(encoding="utf-8")
        for expected in ("--expect-database", "--allow-reset", "ISOLATION_MARKERS"):
            self.assertIn(expected, source)

    def test_orchestration_plan_covers_the_release_lane(self) -> None:
        source = _script_path(SCRIPT_NAME).read_text(encoding="utf-8")
        for expected in (
            "alembic_upgrade",
            "backfill_attempt_bank_snapshots",
            "backfill_answer_facts",
            "verify_parity",
            "final_revision",
            "duplicate_session_ids",
            "--confirm-backup-taken",
            "--expect-database",
        ):
            self.assertIn(expected, source)


if __name__ == "__main__":
    unittest.main()
