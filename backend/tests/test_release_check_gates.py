"""Guard tests for the release orchestration entry point (AUD7-02, AUD8-02).

``scripts/release_check.py`` is the single fail-stop 014 -> head release
lane.  Three classes of invariant are pinned here without a database:

* the guard refuses to run against anything but the exact, operator-named
  PostgreSQL database with a confirmed backup - the same refusal discipline
  ``seed_parity_fixture.py`` applies to destructive jobs, because a release
  orchestration that runs Alembic against the wrong database is worse than
  no orchestration;
* the prechecks must verify the *server-side* database name and the exact
  start revision, and every failing step must carry its bounded diagnostic
  payload (duplicate samples, unresolved ids, verifier diffs) so the report
  is actionable (AUD8-02);
* every maintenance script the orchestration calls must keep its container
  import fallback (AUD7-02), and the release toolset must be part of the
  image build itself - never ``docker cp``-ed into a writable layer
  (AUD8-01).

The full end-to-end run is exercised on a throwaway PostgreSQL database by
the acceptance procedure; these tests pin the refusal and abort paths.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path
from types import ModuleType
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

#: The image must ship the whole release toolset (AUD8-01).  The bench and
#: the parity fixture seeder belong here too: the R8-S2 boundedness evidence
#: and the parity fixture both run inside release-check containers, so a
#: build that omits them breaks the evidence lane (R8-S0c drill finding).
IMAGE_RELEASE_TOOLSET = (
    "scripts/release_check.py",
    "scripts/backfill_attempt_bank_snapshots.py",
    "scripts/backfill_answer_facts.py",
    "scripts/verify_answer_facts.py",
    "scripts/smoke-api.py",
    "scripts/bench_statistics.py",
    "scripts/seed_parity_fixture.py",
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
        "max_unresolved": 0,
        "expect_revision": "014",
        "phase": "database",
        "base_url": None,
        "build_commit": None,
        "report_file": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class _FakeResult:
    def __init__(self, scalar_value: object = None, rows: list[tuple] | None = None) -> None:
        self._scalar_value = scalar_value
        self._rows = rows or []

    def scalar(self) -> object:
        return self._scalar_value

    def all(self) -> list[tuple]:
        return self._rows


class _FakeConnection:
    """Executes canned responses in clause order and records the SQL text."""

    def __init__(self, responses: list[_FakeResult]) -> None:
        self._responses = list(responses)
        self.queries: list[str] = []

    def execute(self, clause: object) -> _FakeResult:
        self.queries.append(str(clause))
        return self._responses.pop(0)

    def __enter__(self) -> "_FakeConnection":
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False


class _FakeEngine:
    def __init__(self, connection: _FakeConnection) -> None:
        self._connection = connection

    def connect(self) -> _FakeConnection:
        return self._connection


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

    def test_service_phase_skips_the_database_guard(self) -> None:
        # The service phase never opens a database connection, so refusing it
        # on database-identity grounds would be meaningless (AUD8-02).
        with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                               "postgresql://user:pass@db:5432/exam_system"):
            exit_code, _report = RELEASE.run_release_check(
                _args(phase="service", base_url="http://backend:8000/api/v1")
            )
        self.assertEqual(exit_code, RELEASE.EXIT_STEP_FAILED)  # api_reachable fails against no server
        self.assertEqual(_report["phase"], "service")

    def test_exit_code_contract(self) -> None:
        self.assertEqual(RELEASE.EXIT_OK, 0)
        self.assertEqual(RELEASE.EXIT_STEP_FAILED, 1)
        self.assertEqual(RELEASE.EXIT_GUARD_REFUSED, 3)
        self.assertNotEqual(
            RELEASE.EXIT_GUARD_REFUSED,
            RELEASE.EXIT_STEP_FAILED,
            "a refusal and a failed step must not be distinguishable only by prose",
        )


class PrecheckGateTests(unittest.TestCase):
    """AUD8-02: server-side database identity + exact start revision."""

    def _engine(self, responses: list[_FakeResult]) -> _FakeEngine:
        return _FakeEngine(_FakeConnection(responses))

    def test_refuses_server_side_database_mismatch(self) -> None:
        # The URL check passed, but current_database() says otherwise: the
        # precheck must refuse before anything is written (AUD8-02).
        engine = self._engine([
            _FakeResult(scalar_value="some_other_db"),
            _FakeResult(scalar_value="014"),
            _FakeResult(scalar_value=0),
            _FakeResult(rows=[]),
        ])
        with self.assertRaises(RELEASE._StepFailure) as ctx:
            RELEASE._step_prechecks(engine, 0, "014", "exam_system_release")
        self.assertIn("server-side name did not", str(ctx.exception))
        self.assertEqual(ctx.exception.report["current_database"], "some_other_db")
        self.assertEqual(ctx.exception.report["expect_database"], "exam_system_release")

    def test_refuses_unexpected_start_revision(self) -> None:
        # Any revision other than the documented 014 lane start must be
        # refused, so unverified 013/015..022 paths stay out (AUD8-02).
        engine = self._engine([
            _FakeResult(scalar_value="exam_system_release"),
            _FakeResult(scalar_value="022"),
            _FakeResult(scalar_value=0),
            _FakeResult(rows=[]),
        ])
        with self.assertRaises(RELEASE._StepFailure) as ctx:
            RELEASE._step_prechecks(engine, 0, "014", "exam_system_release")
        self.assertIn("documented upgrade lane starts at revision '014'", str(ctx.exception))
        self.assertEqual(ctx.exception.report["current_revision"], "022")
        self.assertEqual(ctx.exception.report["expected_start_revision"], "014")

    def test_duplicate_check_counts_in_sql_and_bounds_the_sample(self) -> None:
        engine = self._engine([
            _FakeResult(scalar_value="exam_system_release"),
            _FakeResult(scalar_value="014"),
            _FakeResult(scalar_value=25),
            _FakeResult(rows=[(1, 2), (2, 3), (3, 2)]),
        ])
        with self.assertRaises(RELEASE._StepFailure) as ctx:
            RELEASE._step_prechecks(engine, 0, "014", "exam_system_release")
        bounded = ctx.exception.report["duplicate_session_ids"]
        self.assertEqual(bounded["total"], 25)
        self.assertEqual(bounded["sample"], [{"session_id": 1, "attempt_count": 2},
                                             {"session_id": 2, "attempt_count": 3},
                                             {"session_id": 3, "attempt_count": 2}])
        self.assertTrue(bounded["truncated"])
        # The counting must happen in SQL; the sample query carries a LIMIT.
        self.assertIn("LIMIT", engine._connection.queries[-1])
        self.assertIn("COUNT(*)", engine._connection.queries[-2])

    def test_precheck_passes_on_a_clean_014_target(self) -> None:
        engine = self._engine([
            _FakeResult(scalar_value="exam_system_release"),
            _FakeResult(scalar_value="014"),
            _FakeResult(scalar_value=0),
            _FakeResult(rows=[]),
        ])
        report = RELEASE._step_prechecks(engine, 0, "014", "exam_system_release")
        self.assertEqual(report["current_revision"], "014")
        self.assertEqual(report["duplicate_session_ids"]["total"], 0)


class BankSnapshotGateTests(unittest.TestCase):
    """AUD8-02: the dry-run must stop the run before any write."""

    @staticmethod
    def _fake_backfill_module(calls: list[bool], unresolved: int) -> ModuleType:
        module = ModuleType("backfill_attempt_bank_snapshots")

        def _run(batch_size: int, after_id: int, dry_run: bool) -> dict:
            calls.append(dry_run)
            return {
                "processed": 1,
                "updated": 0,
                "unresolved": unresolved,
                "last_id": 1,
                "unresolved_ids": [{"attempt_id": 1, "reason": "missing"}],
                "dry_run": dry_run,
            }

        module.run = _run  # type: ignore[attr-defined]
        return module

    def test_dry_run_over_threshold_aborts_before_the_real_pass(self) -> None:
        calls: list[bool] = []
        module = self._fake_backfill_module(calls, unresolved=2)
        with mock.patch.dict("sys.modules", {"backfill_attempt_bank_snapshots": module}):
            with self.assertRaises(RELEASE._StepFailure) as ctx:
                RELEASE._step_backfill_bank_snapshots(500, 0)
        self.assertEqual(calls, [True], "the real pass must not run after a failing dry-run")
        self.assertEqual(ctx.exception.report["stage"], "dry_run")
        self.assertIn("nothing was written", str(ctx.exception))

    def test_real_pass_over_threshold_carries_both_reports(self) -> None:
        calls: list[bool] = []
        module = self._fake_backfill_module(calls, unresolved=0)
        # Dry-run clean, real pass leaves one unresolved row.
        original_run = module.run

        def _run(batch_size: int, after_id: int, dry_run: bool) -> dict:
            report = original_run(batch_size, after_id, dry_run)
            if not dry_run:
                report["unresolved"] = 1
            return report

        module.run = _run  # type: ignore[assignment]
        with mock.patch.dict("sys.modules", {"backfill_attempt_bank_snapshots": module}):
            with self.assertRaises(RELEASE._StepFailure) as ctx:
                RELEASE._step_backfill_bank_snapshots(500, 0)
        self.assertEqual(calls, [True, False])
        self.assertIn("dry_run", ctx.exception.report)
        self.assertIn("run", ctx.exception.report)
        self.assertEqual(ctx.exception.report["max_unresolved"], 0)


class ServicePhaseTests(unittest.TestCase):
    """AUD8-02: phase 2 = reachability probe + smoke-api.py."""

    def test_api_smoke_requires_admin_password(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ADMIN_PASSWORD", None)
            with self.assertRaises(RELEASE._StepFailure) as ctx:
                RELEASE._step_api_smoke("http://backend:8000/api/v1")
        self.assertIn("ADMIN_PASSWORD", str(ctx.exception))

    def test_smoke_script_must_ship_next_to_release_check(self) -> None:
        # Static pin: the orchestration references smoke-api.py from its own
        # directory, which the image must therefore deliver (AUD8-01).
        source = _script_path(SCRIPT_NAME).read_text(encoding="utf-8")
        self.assertIn("smoke-api.py", source)
        self.assertIn("api_reachable", source)
        self.assertIn("api_smoke", source)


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
            "--expect-revision",
            "current_database()",
            "api_reachable",
            "api_smoke",
        ):
            self.assertIn(expected, source)


class ReleaseImagePackagingTests(unittest.TestCase):
    """AUD8-01: the image build itself must deliver the release toolset.

    The dev container had /app/scripts only because the files were docker
    cp-ed into its writable layer.  These pins make the packaging contract
    static and visible without building an image; ``verify_release_image.py``
    proves it live.
    """

    def _repo_root(self) -> Path:
        candidates = (Path(__file__).parents[2], Path(__file__).parents[1])
        for candidate in candidates:
            if (candidate / "docker-compose.yml").exists():
                return candidate
        raise RuntimeError("unable to locate the repository root")

    def test_compose_builds_backend_from_the_root_context(self) -> None:
        compose = (self._repo_root() / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("dockerfile: backend/Dockerfile", compose)
        self.assertIn("release-check", compose)
        self.assertIn("./release-reports:/reports", compose)

    def test_dockerfile_copies_the_release_toolset(self) -> None:
        dockerfile = (self._repo_root() / "backend" / "Dockerfile").read_text(encoding="utf-8")
        for entry in IMAGE_RELEASE_TOOLSET:
            self.assertIn(entry, dockerfile, f"{entry} is not copied by backend/Dockerfile")
        self.assertIn("backend/pyproject.toml", dockerfile)
        self.assertIn("backend/alembic", dockerfile)
        # COPY copies a directory's *contents*; without the explicit trailing
        # slash on the destination the alembic files land flat in /app and
        # ``alembic upgrade`` cannot find script_location (R8-S0c drill).
        self.assertIn("COPY backend/alembic/ ./alembic/", dockerfile)
        self.assertNotIn("COPY backend/alembic.ini backend/alembic ./", dockerfile)

    def test_image_gate_script_exists(self) -> None:
        self.assertTrue(_script_path("verify_release_image.py").exists())


if __name__ == "__main__":
    unittest.main()
