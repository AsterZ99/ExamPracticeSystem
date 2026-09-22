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

#: A full 40-hex commit the tests use as the release identity (AUD10-01:
#: the preflight only accepts full 40-hex commits - "development" or short
#: hashes are refused).
TEST_COMMIT = "4f51f400b2c65147b63a77221dd13631d23c9c18"
OTHER_COMMIT = "0123456789abcdef0123456789abcdef01234567"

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
        "build_commit": TEST_COMMIT,
        "report_file": None,
        "wait_ready_seconds": 0,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class _BakedCommit:
    """Context manager: pretend release_check runs inside an image baked
    for ``commit`` (AUD10-01 preflight)."""

    def __init__(self, commit: str | None) -> None:
        self._commit = commit

    def __enter__(self) -> "_BakedCommit":
        self._patcher = mock.patch.object(RELEASE, "_read_baked_commit", return_value=self._commit)
        self._patcher.start()
        return self

    def __exit__(self, *_exc: object) -> bool:
        self._patcher.stop()
        return False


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
        with _BakedCommit(TEST_COMMIT):
            with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                   "postgresql://user:pass@db:5432/exam_system"):
                exit_code, report = RELEASE.run_release_check(_args(expect_database="other_db"))
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertFalse(report["passed"])
        self.assertIn("does not match", report["refusal"])
        self.assertIn("exam_system", report["refusal"])

    def test_refuses_when_backup_not_confirmed(self) -> None:
        with _BakedCommit(TEST_COMMIT):
            with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                   "postgresql://user:pass@db:5432/exam_system_release"):
                exit_code, report = RELEASE.run_release_check(
                    _args(confirm_backup_taken=False)
                )
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertIn("--confirm-backup-taken", report["refusal"])

    def test_refuses_non_postgresql_target(self) -> None:
        with _BakedCommit(TEST_COMMIT):
            with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                   "sqlite:///./local.db"):
                exit_code, report = RELEASE.run_release_check(_args())
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertIn("PostgreSQL", report["refusal"])

    def test_refusal_report_names_the_expectation(self) -> None:
        with _BakedCommit(TEST_COMMIT):
            with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                   "postgresql://user:pass@db:5432/exam_system"):
                _exit_code, report = RELEASE.run_release_check(_args())
        self.assertEqual(report["expect_database"], "exam_system_release")
        self.assertTrue(report["confirm_backup_taken"])

    def test_service_phase_has_its_own_build_identity_guard(self) -> None:
        # The service phase never opens a database connection, so the
        # database guards do not apply - but it must refuse to start
        # without a build identity to bind the probed instance to
        # (AUD9-03).
        with _BakedCommit(TEST_COMMIT):
            with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                   "postgresql://user:pass@db:5432/exam_system"):
                exit_code, report = RELEASE.run_release_check(
                    _args(phase="service", base_url="http://backend:8000/api/v1", build_commit=None)
                )
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertFalse(report["passed"])
        self.assertIn("--build-commit", report["refusal"])

    def test_service_phase_fails_stoppable_against_no_server(self) -> None:
        with _BakedCommit(TEST_COMMIT):
            with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                   "postgresql://user:pass@db:5432/exam_system"):
                exit_code, report = RELEASE.run_release_check(
                    _args(phase="service", base_url="http://backend:8000/api/v1")
                )
        self.assertEqual(exit_code, RELEASE.EXIT_STEP_FAILED)  # api_reachable fails against no server
        self.assertEqual(report["phase"], "service")

    def test_exit_code_contract(self) -> None:
        self.assertEqual(RELEASE.EXIT_OK, 0)
        self.assertEqual(RELEASE.EXIT_STEP_FAILED, 1)
        self.assertEqual(RELEASE.EXIT_GUARD_REFUSED, 3)
        self.assertNotEqual(
            RELEASE.EXIT_GUARD_REFUSED,
            RELEASE.EXIT_STEP_FAILED,
            "a refusal and a failed step must not be distinguishable only by prose",
        )


class BuildIdentityPreflightTests(unittest.TestCase):
    """AUD10-01 / AC-R10-01: the image is verified before anything runs.

    The database phase used to accept any (or no) ``--build-commit`` and
    only discovered a wrong image after the migrations had already been
    applied.  The preflight runs inside the release-check container - which
    by the single-image compose is the very image being released - and must
    refuse a mismatch, a missing baked file, or placeholder identities
    before ``create_engine``/Alembic/backfill can execute at all.
    """

    def test_mismatched_baked_commit_refuses_before_any_database_call(self) -> None:
        with _BakedCommit(OTHER_COMMIT):
            with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                   "postgresql://user:pass@db:5432/exam_system_release"):
                with mock.patch.object(RELEASE, "create_engine") as fake_engine:
                    with mock.patch.object(RELEASE.command, "upgrade") as fake_upgrade:
                        exit_code, report = RELEASE.run_release_check(_args())
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertFalse(report["passed"])
        self.assertIn("before any database access", report["refusal"])
        self.assertEqual(report["expected_build_commit"], TEST_COMMIT)
        self.assertEqual(report["actual_baked_commit"], OTHER_COMMIT)
        # The whole point of the preflight: nothing touched the database.
        fake_engine.assert_not_called()
        fake_upgrade.assert_not_called()

    def test_missing_baked_commit_file_refuses(self) -> None:
        with _BakedCommit(None):
            with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                   "postgresql://user:pass@db:5432/exam_system_release"):
                exit_code, report = RELEASE.run_release_check(_args())
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertIn("not running inside a release build", report["refusal"])
        self.assertIsNone(report["actual_baked_commit"])

    def test_development_and_unknown_baked_identities_refuse(self) -> None:
        for baked in ("development", "unknown", ""):
            with self.subTest(baked=baked):
                with _BakedCommit(baked):
                    with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                           "postgresql://user:pass@db:5432/exam_system_release"):
                        exit_code, report = RELEASE.run_release_check(_args())
                self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
                self.assertIn("non-release", report["refusal"])

    def test_placeholder_expected_commit_refuses(self) -> None:
        # The runner must hand over the same full commit the image carries;
        # "development" or short hashes are not identities (AUD10-01).
        for expected in ("development", "unknown", "", "4f51f40", "cf67f7a-test-build"):
            with self.subTest(expected=expected):
                with _BakedCommit(TEST_COMMIT):
                    with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                           "postgresql://user:pass@db:5432/exam_system_release"):
                        exit_code, report = RELEASE.run_release_check(_args(build_commit=expected))
                self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
                self.assertIn("--build-commit", report["refusal"])

    def test_matching_identity_reaches_the_plan_and_is_recorded(self) -> None:
        # Database phase with matching identity: the preflight passes and the
        # first plan step (prechecks) runs - here against no server, so it
        # fails as a step (exit 1), NOT as a guard refusal (exit 3).
        with _BakedCommit(TEST_COMMIT):
            with mock.patch.object(RELEASE.settings, "DATABASE_URL",
                                   "postgresql://user:pass@db:5432/exam_system_release"):
                exit_code, report = RELEASE.run_release_check(_args())
        self.assertEqual(exit_code, RELEASE.EXIT_STEP_FAILED)
        self.assertNotIn("refusal", report)
        self.assertEqual(report["expected_build_commit"], TEST_COMMIT)
        self.assertEqual(report["actual_baked_commit"], TEST_COMMIT)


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
    """AUD9-01: phase 2 is a strictly read-only production probe.

    The full ``smoke-api.py`` business chain writes rows, reorders question
    banks and clears forced password changes - it is banned from the
    production service phase.  The probe's entire HTTP surface is pinned to
    ``PROBE_REQUEST_CONTRACT``: one pure-read login POST plus GET-only
    admin read views.
    """

    def test_probe_login_requires_admin_password(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ADMIN_PASSWORD", None)
            with self.assertRaises(RELEASE._StepFailure) as ctx:
                RELEASE._step_probe_login("http://backend:8000/api/v1")
        self.assertIn("ADMIN_PASSWORD", str(ctx.exception))

    def test_service_phase_never_calls_the_full_smoke(self) -> None:
        # Static pin: the orchestration must not invoke smoke-api.py; the
        # script stays in the image for isolated-replica drills only.  The
        # docstring is allowed to *mention* the smoke (explaining why it is
        # banned) but must not reference the script path or a smoke step.
        source = _script_path(SCRIPT_NAME).read_text(encoding="utf-8")
        self.assertNotIn("api_smoke", source)
        self.assertNotIn("scripts/smoke-api.py", source)
        self.assertIn("probe_login", source)
        self.assertIn("probe_identity", source)
        self.assertIn("probe_read_only", source)
        self.assertIn("smoke", RELEASE.SERVICE_PHASE_NOTE.lower(),
                      "the report must state that the smoke is not part of production")

    def test_probe_request_contract_is_get_only_plus_one_pure_read_login(self) -> None:
        methods = {method for method, _path in RELEASE.PROBE_REQUEST_CONTRACT}
        write_methods = methods - {"GET"}
        self.assertEqual(
            write_methods, {"POST"},
            "the probe may only add a single POST (the pure-read login) on top of GETs",
        )
        posts = [path for method, path in RELEASE.PROBE_REQUEST_CONTRACT if method == "POST"]
        self.assertEqual(posts, ["/users/login"])

    def test_probe_issues_exactly_the_contract_requests(self) -> None:
        # Audit the live request surface: run the whole service phase with
        # the HTTP entry mocked and record every outgoing request.
        issued: list[tuple[str, str]] = []

        def fake_request(method: str, url: str, **_kwargs: object):
            path = url[url.index("/api/v1/") + len("/api/v1"):] if "/api/v1/" in url else url
            issued.append((method, path))
            if (method, path) == ("GET", "/questions"):
                return 401, None
            if (method, path) == ("POST", "/users/login"):
                return 200, {"access_token": "token-1", "must_change_password": False}
            if (method, path) == ("GET", "/about/release-identity"):
                return 200, {
                    "database": {"name": "exam_system_release", "revision": RELEASE._head_revision()},
                    "backend": {"version": "1.0.0", "build_commit": TEST_COMMIT},
                }
            if (method, path) == ("GET", "/users/me"):
                return 200, {"role": "admin"}
            if (method, path) == ("GET", "/banks"):
                return 200, [{"id": 1}]
            if (method, path) == ("GET", "/about/health"):
                return 200, {"status": "healthy"}
            raise AssertionError(f"unexpected probe request {method} {path}")

        with _BakedCommit(TEST_COMMIT):
            with mock.patch.dict(os.environ, {"ADMIN_PASSWORD": "test-only-password"}):
                with mock.patch.object(RELEASE, "_probe_request", side_effect=fake_request):
                    exit_code, report = RELEASE.run_release_check(
                        _args(
                            phase="service",
                            base_url="http://backend:8000/api/v1",
                            expect_revision="999",  # not used by the service phase
                        )
                    )
        self.assertEqual(exit_code, RELEASE.EXIT_OK, report)
        self.assertTrue(report["passed"])
        self.assertEqual(
            issued, [tuple(item) for item in RELEASE.PROBE_REQUEST_CONTRACT],
            "the probe request surface drifted from the pinned contract",
        )

    def _identity_probe_run(self, identity: dict[str, object]) -> tuple[int, dict[str, object]]:
        """Run the service phase against a fake instance with this identity."""

        def fake_request(method: str, url: str, **_kwargs: object):
            if method == "GET" and url == "http://backend:8000/api/v1/questions":
                return 401, None
            if method == "POST" and url == "http://backend:8000/api/v1/users/login":
                return 200, {"access_token": "token-1", "must_change_password": False}
            if method == "GET" and url == "http://backend:8000/api/v1/about/release-identity":
                return 200, identity
            raise AssertionError(f"unexpected probe request {method} {url}")

        with _BakedCommit(TEST_COMMIT):
            with mock.patch.dict(os.environ, {"ADMIN_PASSWORD": "test-only-password"}):
                with mock.patch.object(RELEASE, "_probe_request", side_effect=fake_request):
                    return RELEASE.run_release_check(
                        _args(phase="service", base_url="http://backend:8000/api/v1")
                    )

    def test_mismatched_database_refuses_with_exit_3(self) -> None:
        # The base URL points at another system (AC-R9-02): the probe stops
        # at the identity step, refuses (exit 3) and never issues any
        # further request - zero writes by construction.
        exit_code, report = self._identity_probe_run({
            "database": {"name": "exam_system_other", "revision": RELEASE._head_revision()},
            "backend": {"version": "1.0.0", "build_commit": TEST_COMMIT},
        })
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        self.assertFalse(report["passed"])
        self.assertIn("refusal", report)
        identity_step = next(s for s in report["steps"] if s["step"] == "probe_identity")
        self.assertEqual(identity_step["status"], "refused")
        self.assertEqual(identity_step["report"]["actual_database"], "exam_system_other")

    def test_mismatched_revision_refuses_with_exit_3(self) -> None:
        exit_code, report = self._identity_probe_run({
            "database": {"name": "exam_system_release", "revision": "022"},
            "backend": {"version": "1.0.0", "build_commit": TEST_COMMIT},
        })
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        identity_step = next(s for s in report["steps"] if s["step"] == "probe_identity")
        self.assertEqual(identity_step["report"]["actual_revision"], "022")

    def test_mismatched_build_commit_refuses_with_exit_3(self) -> None:
        exit_code, report = self._identity_probe_run({
            "database": {"name": "exam_system_release", "revision": RELEASE._head_revision()},
            "backend": {"version": "1.0.0", "build_commit": OTHER_COMMIT},
        })
        self.assertEqual(exit_code, RELEASE.EXIT_GUARD_REFUSED)
        identity_step = next(s for s in report["steps"] if s["step"] == "probe_identity")
        self.assertEqual(identity_step["report"]["actual_build_commit"], OTHER_COMMIT)

    def test_probe_fails_instead_of_clearing_a_forced_password_change(self) -> None:
        # Unlike the full smoke, the probe must NEVER clear
        # must_change_password; it fails with an explicit reason instead.
        def fake_request(method: str, url: str, **_kwargs: object):
            if method == "GET" and url.endswith("/questions"):
                return 401, None
            if method == "POST" and url.endswith("/users/login"):
                return 200, {"access_token": "token-1", "must_change_password": True}
            raise AssertionError(f"unexpected probe request {method} {url}")

        with _BakedCommit(TEST_COMMIT):
            with mock.patch.dict(os.environ, {"ADMIN_PASSWORD": "test-only-password"}):
                with mock.patch.object(RELEASE, "_probe_request", side_effect=fake_request):
                    exit_code, report = RELEASE.run_release_check(
                        _args(phase="service", base_url="http://backend:8000/api/v1")
                    )
        self.assertEqual(exit_code, RELEASE.EXIT_STEP_FAILED)
        self.assertEqual(report["failed_step"], "probe_login")
        login_step = next(s for s in report["steps"] if s["step"] == "probe_login")
        self.assertIn("never changes passwords", login_step["reason"])


class ProbeResponseSemanticsTests(unittest.TestCase):
    """AUD10-04 / AC-R10-07: HTTP 200 alone is not acceptance.

    The read-only probe must check the *content* of what it gets back: a
    complete (never truncated) JSON body, the health view reporting
    ``healthy``, an administrator identity and a bounded bank list.
    """

    def _run(self, bodies: dict[str, object]) -> tuple[int, dict[str, object], list[dict[str, object]]]:
        def fake_request(method: str, url: str, **_kwargs: object):
            path = url[len("http://backend:8000/api/v1"):]
            if (method, path) == ("GET", "/questions"):
                return 401, None
            if (method, path) == ("POST", "/users/login"):
                return 200, {"access_token": "token-1", "must_change_password": False}
            if (method, path) == ("GET", "/about/release-identity"):
                return 200, {
                    "database": {"name": "exam_system_release", "revision": RELEASE._head_revision()},
                    "backend": {"version": "1.0.0", "build_commit": TEST_COMMIT},
                }
            if path in bodies:
                return 200, bodies[path]
            raise AssertionError(f"unexpected probe request {method} {path}")

        with _BakedCommit(TEST_COMMIT):
            with mock.patch.dict(os.environ, {"ADMIN_PASSWORD": "test-only-password"}):
                with mock.patch.object(RELEASE, "_probe_request", side_effect=fake_request):
                    exit_code, report = RELEASE.run_release_check(
                        _args(phase="service", base_url="http://backend:8000/api/v1")
                    )
        read_only = next((s for s in report["steps"] if s["step"] == "probe_read_only"), None)
        return exit_code, report, (read_only or {}).get("report", {}).get("checks", [])

    def test_happy_path_records_semantics(self) -> None:
        exit_code, _report, checks = self._run({
            "/users/me": {"role": "admin"},
            "/banks": [{"id": 1}, {"id": 2}],
            "/about/health": {"status": "healthy"},
        })
        self.assertEqual(exit_code, RELEASE.EXIT_OK)
        by_path = {check["path"]: check for check in checks}
        self.assertTrue(by_path["/users/me"]["username_is_admin"])
        self.assertEqual(by_path["/banks"]["bank_count"], 2)
        self.assertEqual(by_path["/about/health"]["health_status"], "healthy")

    def test_degraded_health_fails_the_probe(self) -> None:
        exit_code, report, _checks = self._run({
            "/users/me": {"role": "admin"},
            "/banks": [{"id": 1}],
            "/about/health": {"status": "degraded"},
        })
        self.assertEqual(exit_code, RELEASE.EXIT_STEP_FAILED)
        self.assertEqual(report["failed_step"], "probe_read_only")

    def test_non_admin_token_fails_the_probe(self) -> None:
        exit_code, report, _checks = self._run({
            "/users/me": {"role": "user"},
            "/banks": [{"id": 1}],
            "/about/health": {"status": "healthy"},
        })
        self.assertEqual(exit_code, RELEASE.EXIT_STEP_FAILED)
        self.assertEqual(report["failed_step"], "probe_read_only")

    def test_truncated_or_non_list_bank_body_fails_the_probe(self) -> None:
        # A body cut off by the probe limit parses into the raw_bytes marker;
        # it must never be accepted as a healthy read (AUD10-04).
        for bad_body in ({"raw_bytes": 65536, "body_truncated": True}, {"oops": True}):
            with self.subTest(bad_body=bad_body):
                exit_code, report, _checks = self._run({
                    "/users/me": {"role": "admin"},
                    "/banks": bad_body,
                    "/about/health": {"status": "healthy"},
                })
                self.assertEqual(exit_code, RELEASE.EXIT_STEP_FAILED)
                self.assertEqual(report["failed_step"], "probe_read_only")

    def test_oversized_bank_list_fails_the_probe(self) -> None:
        exit_code, report, _checks = self._run({
            "/users/me": {"role": "admin"},
            "/banks": [{"id": index} for index in range(RELEASE.PROBE_MAX_BANKS + 1)],
            "/about/health": {"status": "healthy"},
        })
        self.assertEqual(exit_code, RELEASE.EXIT_STEP_FAILED)
        self.assertEqual(report["failed_step"], "probe_read_only")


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
            # AUD10-01: the pre-write build identity preflight.
            "guard_build_identity",
            "release_build_commit.txt",
            "api_reachable",
            "probe_login",
            "probe_identity",
            "probe_read_only",
            # AUD10-04: response semantics, not just status codes.
            "body_truncated",
            "health_status",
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
        # AUD10-03: the report volume is driven by RELEASE_REPORTS_DIR so the
        # runners' --report-dir and the container's /reports stay identical.
        self.assertIn("${RELEASE_REPORTS_DIR:-./release-reports}:/reports", compose)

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


class ReadyWaitTests(unittest.TestCase):
    """Q50: the service probe must absorb container startup.

    ``docker compose up -d`` returns when the container is *created*, not when the
    application answers, and the runner starts the loopback-only backend and probes
    immediately.  Measured on the release host: ~13 s cold (dependency sync runs
    first) vs ~2 s warm for the same image, which made ``api_reachable`` fail with
    ``Connection refused`` by pure timing.  The wait is bounded, transport-only,
    and the verdict is unchanged (a reachable API must still answer 401).
    """

    @staticmethod
    def _clock(step: float = 1.0):
        state = {"now": 0.0}

        def now() -> float:
            state["now"] += step
            return state["now"]

        return now

    @staticmethod
    def _refused(method: str, url: str, **_kwargs: object):
        raise RELEASE._StepFailure(f"{method} {url} not reachable: connection refused")

    def test_waits_for_a_slow_start_then_accepts_the_401(self) -> None:
        calls = {"n": 0}
        slept: list[float] = []

        def slow_request(method: str, url: str, **_kwargs: object):
            calls["n"] += 1
            if calls["n"] < 4:
                raise RELEASE._StepFailure("connection refused")
            return 401, None

        with mock.patch.object(RELEASE, "_probe_request", side_effect=slow_request):
            report = RELEASE._step_api_reachable(
                "http://backend:8000/api/v1",
                wait_seconds=10,
                sleep=slept.append,
                clock=self._clock(),
            )
        self.assertEqual(calls["n"], 4, "the step must retry the transport failure")
        self.assertEqual(slept, [RELEASE.READY_POLL_INTERVAL_SECONDS] * 3)
        self.assertEqual(report["attempts"], 4)
        self.assertEqual(report["status"], 401)

    def test_gives_up_bounded_and_reports_the_attempt_count(self) -> None:
        slept: list[float] = []
        with mock.patch.object(RELEASE, "_probe_request", side_effect=self._refused):
            with self.assertRaises(RELEASE._StepFailure) as ctx:
                RELEASE._step_api_reachable(
                    "http://backend:8000/api/v1",
                    wait_seconds=3,
                    sleep=slept.append,
                    clock=self._clock(),
                )
        self.assertIn("never became reachable", str(ctx.exception))
        self.assertEqual(ctx.exception.report["wait_seconds"], 3)
        self.assertGreater(ctx.exception.report["attempts"], 1)
        self.assertEqual(len(slept), ctx.exception.report["attempts"] - 1,
                         "the wait must stop as soon as the budget is exhausted")

    def test_zero_budget_keeps_the_single_attempt_behaviour(self) -> None:
        slept: list[float] = []
        with mock.patch.object(RELEASE, "_probe_request", side_effect=self._refused):
            with self.assertRaises(RELEASE._StepFailure) as ctx:
                RELEASE._step_api_reachable(
                    "http://backend:8000/api/v1", wait_seconds=0, sleep=slept.append
                )
        self.assertEqual(ctx.exception.report["attempts"], 1)
        self.assertEqual(slept, [])

    def test_an_answering_but_wrong_status_is_never_retried(self) -> None:
        # A 5xx means the service *answered*: that is a finding about the
        # release candidate, not a startup delay, and the bounded wait must not
        # paper over it for a minute.
        calls = {"n": 0}
        slept: list[float] = []

        def unhealthy(method: str, url: str, **_kwargs: object):
            calls["n"] += 1
            return 503, None

        with mock.patch.object(RELEASE, "_probe_request", side_effect=unhealthy):
            with self.assertRaises(RELEASE._StepFailure) as ctx:
                RELEASE._step_api_reachable(
                    "http://backend:8000/api/v1",
                    wait_seconds=30,
                    sleep=slept.append,
                    clock=self._clock(),
                )
        self.assertEqual(calls["n"], 1)
        self.assertEqual(slept, [])
        self.assertIn("expected 401", str(ctx.exception))

    def test_default_budget_is_a_bound_shared_by_both_lanes(self) -> None:
        # Neither runner passes --wait-ready-seconds, so the default is what
        # actually protects the traffic gate: it must be a real budget
        # (not 0, not unbounded) and the poll interval must be positive.
        self.assertGreater(RELEASE.READY_WAIT_SECONDS, 0)
        self.assertLessEqual(RELEASE.READY_WAIT_SECONDS, 300)
        self.assertGreater(RELEASE.READY_POLL_INTERVAL_SECONDS, 0)


if __name__ == "__main__":
    unittest.main()
