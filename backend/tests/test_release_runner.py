"""Contract tests for the release runner and the offline package
(AUD9-02/03 + AUD10-01/02/03 + AUD11-01/02/03, AC-R10-02..06, AC-R11-01..07).

The runners are thin fail-stop orchestrators over docker compose.  Three
layers of evidence are pinned here:

* **static source pins** - every docker compose step is followed by an
  exit-code check; the production lane never builds an image; the traffic
  gate stops the frontend unconditionally, starts the probe backend bound to
  loopback only and opens the LAN entry only after the probe passes; the
  manifest is mandatory and is judged by the shared validator (no
  ``git rev-parse`` fallback on the target machine);
* **dynamic bash command-sequence tests** - a fake ``docker``/``python3``
  shim executes the real bash runner and records every call, proving that a
  database failure never reaches ``up``, that a service failure never starts
  the frontend, that an image whose ID differs from the manifest never
  reaches the database phase, and that the happy path runs
  stop -> backup -> database -> loopback backend -> probe -> default
  backend -> frontend in order (AUD11-01/03);
* **dynamic PowerShell tests** - the Windows runner is executed for real
  against fake ``docker``/``backup``/``python`` commands in a throwaway
  project, covering the same failure branches plus the "a frontend was
  already running" initial state (AUD11-04 / AC-R11-07).

The package chain must also prove that the exported tar/manifest pair is
consumed directly (the drill loads the real ``exam-backend.tar``,
``exam-frontend.tar`` *and* ``postgres-pgvector-16-alpine.tar`` and matches
image IDs and baked commits), and ``verify_release_manifest.py`` must refuse
structurally broken, incomplete, dirty or non-production packages.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/exam_system_release")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-at-least-32-characters")
os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")

TEST_COMMIT = "4f51f400b2c65147b63a77221dd13631d23c9c18"

#: The backend image ID recorded in the fixtures' manifest, and the value the
#: fake docker reports for a *verified* image (AUD11-01).
BACKEND_IMAGE_ID = "sha256:" + "a" * 64
FRONTEND_IMAGE_ID = "sha256:" + "b" * 64
DATABASE_IMAGE_ID = "sha256:" + "e" * 64
BACKEND_IMAGE_REF = "exampracticesystem-backend:latest"
FRONTEND_IMAGE_REF = "exampracticesystem-frontend:latest"
DATABASE_IMAGE_REF = "epcs-postgres-pgvector:16-alpine-0.8.6"

REQUIRED_ARTIFACTS = (
    "exam-backend.tar",
    "exam-frontend.tar",
    "postgres-pgvector-16-alpine.tar",
    "exam-system-source.tar",
)


def _repo_root() -> Path:
    candidates = (Path(__file__).parents[2], Path(__file__).parents[1])
    for candidate in candidates:
        if (candidate / "docker-compose.yml").exists():
            return candidate
    raise RuntimeError("unable to locate the repository root")


def _script_source(name: str) -> str:
    return (_repo_root() / "scripts" / name).read_text(encoding="utf-8")


def _executable_source(name: str) -> str:
    """The script with comments stripped.

    Positional assertions must talk about the code that runs, not about the
    usage headers or the explanatory prose (both runners document the very
    commands the assertions look for).
    """

    text = re.sub(r"<#.*?#>", "", _script_source(name), flags=re.DOTALL)
    lines = [line for line in text.splitlines() if not line.strip().startswith("#")]
    return "\n".join(lines)


def _package_manifest(
    *,
    build_commit: str = TEST_COMMIT,
    schema_version: int = 2,
    worktree_dirty: bool = False,
    production_candidate: bool | None = None,
    backend_image: str = BACKEND_IMAGE_REF,
    backend_image_id: str = BACKEND_IMAGE_ID,
    frontend_image: str = FRONTEND_IMAGE_REF,
    frontend_image_id: str = FRONTEND_IMAGE_ID,
    database_image: str = DATABASE_IMAGE_REF,
    database_image_id: str = DATABASE_IMAGE_ID,
    frontend_build_commit: str | None = None,
    artifacts: dict[str, str] | None = None,
) -> dict[str, object]:
    """A manifest that satisfies the versioned production schema (Schema v2, Q140)."""

    manifest: dict[str, object] = {
        "schema_version": schema_version,
        "build_commit": build_commit,
        "worktree_dirty": worktree_dirty,
        "production_candidate": (not worktree_dirty) if production_candidate is None else production_candidate,
        "backend_image": backend_image,
        "backend_image_id": backend_image_id,
        "frontend_image": frontend_image,
        "frontend_image_id": frontend_image_id,
        "database_image": database_image,
        "database_image_id": database_image_id,
        "frontend_build_commit": build_commit if frontend_build_commit is None else frontend_build_commit,
        "artifacts": {} if artifacts is None else artifacts,
    }
    return manifest


def _write_package(package: Path, manifest: dict[str, object]) -> None:
    """Materialise the four required artifacts and the manifest."""

    package.mkdir(parents=True, exist_ok=True)
    for name in REQUIRED_ARTIFACTS:
        (package / name).write_bytes(("payload-" + name).encode())
    artifacts = manifest.get("artifacts")
    if isinstance(artifacts, dict) and not artifacts:
        manifest["artifacts"] = {
            name: hashlib.sha256(("payload-" + name).encode()).hexdigest()
            for name in REQUIRED_ARTIFACTS
        }
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


class ReleaseRunnerFailStopTests(unittest.TestCase):
    """Static pins: every failure point stops the lane before the next step."""

    def test_both_runners_expose_expect_revision_defaulting_to_014(self) -> None:
        # Q145：非 014 起点实例需要能显式声明起点，但默认必须仍是 014，
        # 且不能变成一个放宽校验的开关（真正的比对在 release_check 里）。
        for name in ("release.sh", "release.ps1"):
            with self.subTest(runner=name):
                self.assertIn("--expect-revision", _executable_source(name))
        self.assertIn('EXPECT_REVISION="014"', _script_source("release.sh"))
        self.assertIn('$ExpectRevision = "014"', _script_source("release.ps1"))

    def test_powershell_runner_checks_every_exit_code(self) -> None:
        source = _script_source("release.ps1")
        self.assertIn("function Assert-LastExit", source)
        self.assertIn('$LASTEXITCODE -ne 0', source)
        lines = source.splitlines()
        for index, line in enumerate(lines):
            if not line.strip().startswith("docker compose"):
                continue
            window = "\n".join(lines[index + 1: index + 9])
            with self.subTest(step=line.strip()):
                self.assertTrue(
                    "Assert-LastExit" in window or "$LASTEXITCODE" in window,
                    f"no exit-code check after: {line.strip()}",
                )
        # The service-failure branch stops the application (no traffic).
        self.assertIn("service phase FAILED", source)

    def test_powershell_runner_never_starts_after_a_database_failure(self) -> None:
        source = _executable_source("release.ps1")
        first_up = source.index("up -d --no-build")
        database_phase = source.index("--phase database")
        self.assertLess(database_phase, first_up,
                        "the database phase must run before any `up -d`")
        between = source[database_phase:first_up]
        self.assertIn("Assert-LastExit", between)

    def test_production_lanes_never_build_an_image(self) -> None:
        # AUD11-01 / AC-R11-01: the runner used to verify the old image and
        # then rebuild over the same tag, which baked the manifest commit into
        # whatever the target worktree happened to contain.
        for name in ("release.ps1", "release.sh"):
            source = _executable_source(name)
            with self.subTest(runner=name):
                self.assertIn("--no-build", source)
                self.assertNotIn("compose build", source,
                                 "the production lane must not build images")
        ps1 = _script_source("release.ps1")
        self.assertNotIn("-SkipBuild", ps1, "the build switch was removed with the build path")
        self.assertNotIn("$env:RELEASE_BUILD_COMMIT = $BuildCommit", ps1)
        sh = _executable_source("release.sh")
        self.assertNotIn("SKIP_BUILD", sh, "the skip-build branch was removed with the build path")
        # Old flags must fail loudly instead of being silently ignored.
        self.assertIn("--skip-build was removed", _script_source("release.sh"))

    def test_bash_runner_sets_pipefail_and_checks_the_service_phase(self) -> None:
        source = _script_source("release.sh")
        self.assertIn("set -euo pipefail", source)
        self.assertIn("SERVICE_EXIT=$?", source)
        # The final exit code must not be masked by an echo.
        self.assertNotIn('echo "... exit code: $?"', source)

    def test_both_runners_bind_the_build_identity_from_the_manifest(self) -> None:
        for name in ("release.ps1", "release.sh"):
            source = _executable_source(name)
            with self.subTest(runner=name):
                self.assertIn("--build-commit", source)
                self.assertIn("--expect-database", source)
                self.assertIn("manifest.json", source)
                self.assertIn("--confirm-backup-taken", source)
                # compose v2 `run` has no --no-build flag; the never-build
                # discipline is `--pull never` (missing image -> hard fail).
                self.assertIn("--pull never", source)
                # AUD10-03: the manifest is MANDATORY - a target checkout
                # without .git must never fall back to `git rev-parse HEAD`.
                self.assertNotIn("git rev-parse", source)
                self.assertIn("refuses to guess", source)

    def test_both_runners_use_the_shared_manifest_validator(self) -> None:
        # AUD11-02/04: one versioned judge for Windows, Linux and the drill.
        for name in ("release.ps1", "release.sh"):
            source = _executable_source(name)
            with self.subTest(runner=name):
                self.assertIn("verify_release_manifest.py", source)
                self.assertIn("backend_image_id", source)
                self.assertIn("frontend_image_id", source)
                self.assertIn("release_build_commit.txt", source)

    def test_runners_bind_both_application_images(self) -> None:
        # AUD11-02 / AC-R11-04: a current backend must not be able to ride
        # along with a stale frontend.
        for name in ("release.ps1", "release.sh"):
            source = _executable_source(name)
            with self.subTest(runner=name):
                self.assertIn("exampracticesystem-frontend", source)
                self.assertIn("release_build_commit.txt", source)
                self.assertIn("exampracticesystem-backend", source)

    def test_traffic_gate_closes_the_lan_before_the_probe(self) -> None:
        # AUD11-03 / AC-R11-06: stop the frontend unconditionally, run the
        # probe with a loopback-only backend, then open the LAN entry.
        for name in ("release.ps1", "release.sh"):
            source = _executable_source(name)
            with self.subTest(runner=name):
                stop_frontend = source.index("stop frontend")
                loopback_up = source.index("up -d --no-build backend")
                service_probe = source.index("--base-url")
                default_up = source.rindex("up -d --no-build backend")
                frontend_up = source.rindex("up -d --no-build frontend")
                self.assertLess(stop_frontend, loopback_up)
                self.assertLess(loopback_up, service_probe)
                self.assertLess(service_probe, default_up)
                self.assertLess(default_up, frontend_up)
                self.assertIn("BACKEND_BIND_HOST", source)
                self.assertIn("127.0.0.1", source)

    def test_service_phase_never_runs_smoke_in_the_runners(self) -> None:
        for name in ("release.ps1", "release.sh"):
            source = _script_source(name)
            with self.subTest(runner=name):
                self.assertNotIn("smoke-api.py", source)


class OfflinePackageClosureTests(unittest.TestCase):
    """AC-R10-03/04, AC-R11-04/05: one image pair, an enforced versioned
    manifest, and a drill that consumes both real tars."""

    def _compose(self) -> str:
        return (_repo_root() / "docker-compose.yml").read_text(encoding="utf-8")

    def test_compose_wires_backend_and_release_check_to_one_image(self) -> None:
        compose = self._compose()
        self.assertIn("exampracticesystem-backend:${RELEASE_IMAGE_TAG:-latest}", compose)
        release_block = compose[compose.index("release-check:"):]
        self.assertNotIn("dockerfile: backend/Dockerfile", release_block,
                         "release-check must reuse the backend image, not build its own")
        self.assertIn("exampracticesystem-backend:${RELEASE_IMAGE_TAG:-latest}", release_block)

    def test_compose_gives_the_frontend_an_image_and_a_build_identity(self) -> None:
        # AUD11-02: without a named image and a baked commit the frontend half
        # of the package cannot be verified or pinned.
        compose = self._compose()
        self.assertIn("exampracticesystem-frontend:${RELEASE_IMAGE_TAG:-latest}", compose)
        self.assertIn("RELEASE_BUILD_COMMIT: ${RELEASE_BUILD_COMMIT:-development}", compose)

    def test_compose_backend_bind_host_is_overridable(self) -> None:
        # AUD11-03: the probe backend must be startable on loopback only.
        compose = self._compose()
        self.assertIn('"${BACKEND_BIND_HOST:-0.0.0.0}:${BACKEND_PORT:-8000}:8000"', compose)

    def test_dockerfiles_bake_the_release_build_commit(self) -> None:
        backend = (_repo_root() / "backend" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("ARG RELEASE_BUILD_COMMIT", backend)
        self.assertIn("/app/release_build_commit.txt", backend)
        frontend = (_repo_root() / "frontend" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("ARG RELEASE_BUILD_COMMIT", frontend)
        self.assertIn("/usr/share/nginx/html/release_build_commit.txt", frontend)

    def test_package_drill_consumes_the_real_export(self) -> None:
        # AC-R10-04 / AC-R11-04: the drill must exercise the delivered package
        # itself - manifest validation, the real backend *and* frontend tars,
        # the loaded images' IDs and baked commits - not a retagged :latest.
        # Q140: the pgvector database tar is a third delivered image and must
        # be loaded and identity-checked too.
        source = _script_source("verify_release_package.ps1")
        self.assertIn("migration_package", source)
        self.assertIn("verify_release_manifest.py", source)
        self.assertIn("exam-backend.tar", source)
        self.assertIn("exam-frontend.tar", source)
        self.assertIn("postgres-pgvector-16-alpine.tar", source)
        self.assertIn("docker load -i", source)
        self.assertIn("backend_image_id", source)
        self.assertIn("frontend_image_id", source)
        self.assertIn("database_image_id", source)
        self.assertIn("release_build_commit.txt", source)
        self.assertNotIn("pkg-verify\" tag of the local latest", source)

    def test_export_refuses_a_dirty_worktree_by_default(self) -> None:
        source = _script_source("export-images.ps1")
        self.assertIn("worktree is dirty", source)
        self.assertIn("AllowDirty", source)
        self.assertIn("git status --porcelain", source)
        self.assertIn("worktree_dirty", source)
        self.assertIn("production_candidate", source)

    def test_export_marks_an_archiveless_package_non_production(self) -> None:
        # AUD11-02: `-NoArchive` used to still claim production_candidate=true.
        source = _script_source("export-images.ps1")
        self.assertIn("no_source_archive", source)
        self.assertIn("production_blockers", source)

    def test_export_verifies_both_application_images(self) -> None:
        # AUD10-02/AUD11-02: -NoBuild must read both baked commits and refuse
        # a stale image being labelled with the current HEAD; a build must be
        # re-verified afterwards rather than trusted.
        source = _script_source("export-images.ps1")
        self.assertIn("Assert-ImageMatchesHead", source)
        self.assertIn('Assert-ImageMatchesHead "backend"', source)
        self.assertIn('Assert-ImageMatchesHead "frontend"', source)
        self.assertIn("frontend_build_commit", source)
        self.assertIn("frontend_image_id", source)
        self.assertIn("schema_version", source)

    def test_exporters_ship_the_pgvector_database_image(self) -> None:
        # Q140: the offline package must carry the database image Compose runs,
        # never the stock postgres:16-alpine tar (no `vector` extension).
        for name in ("export-images.ps1", "export-images.sh"):
            source = _script_source(name)
            with self.subTest(exporter=name):
                self.assertIn("POSTGRES_IMAGE", source)
                self.assertIn("epcs-postgres-pgvector:16-alpine-0.8.6", source)
                self.assertIn("docker/pgvector-pg16-alpine/build.sh", source)
                self.assertIn("postgres-pgvector-16-alpine.tar", source)
                self.assertIn("database_image", source)
                self.assertIn("database_image_id", source)
                # Q142：数据库镜像必须取最终 Compose 渲染（services.db.image），
                # 不是脚本自己解析 `.env`。
                self.assertIn("compose config", source)
                self.assertIn("services", source)
                # Comments may explain the old name; the executable lane must
                # never save or load it again.
                self.assertNotIn("postgres-16-alpine.tar", _executable_source(name))
        compose = self._compose()
        self.assertIn("${POSTGRES_IMAGE:-epcs-postgres-pgvector:16-alpine-0.8.6}", compose)

    def test_image_gate_covers_the_frontend_half(self) -> None:
        source = _script_source("verify_release_image.py")
        self.assertIn("--frontend-image", source)
        self.assertIn("frontend_baked_commit_matches_expectation", source)
        self.assertIn("/usr/share/nginx/html/release_build_commit.txt", source)

    def test_bash_export_lane_exists_and_is_the_posix_twin(self) -> None:
        # The migration package used to be producible only on a Windows host
        # with PowerShell, so no immutable package could be built from WSL/Linux.
        # The POSIX lane closes that gap with the same schema, not a looser one.
        path = _repo_root() / "scripts" / "export-images.sh"
        self.assertTrue(path.is_file(), "scripts/export-images.sh is missing")
        self.assertTrue(path.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash"))

    def test_bash_export_refuses_a_dirty_worktree_by_default(self) -> None:
        source = _script_source("export-images.sh")
        self.assertIn("worktree is dirty", source)
        self.assertIn("--allow-dirty", source)
        self.assertIn("git status --porcelain", source)
        self.assertIn("worktree_dirty", source)
        self.assertIn("production_candidate", source)

    def test_bash_export_marks_an_archiveless_package_non_production(self) -> None:
        # AUD11-02: --no-archive may never still claim production_candidate=true.
        source = _script_source("export-images.sh")
        self.assertIn("no_source_archive", source)
        self.assertIn("production_blockers", source)

    def test_bash_export_verifies_both_application_images(self) -> None:
        # AUD10-02/AUD11-02: --no-build must read both baked commits, and a build
        # must be re-verified afterwards instead of trusted.
        source = _script_source("export-images.sh")
        self.assertIn("assert_image_matches_head", source)
        self.assertIn('assert_image_matches_head "backend"', source)
        self.assertIn('assert_image_matches_head "frontend"', source)
        self.assertIn("frontend_build_commit", source)
        self.assertIn("frontend_image_id", source)
        self.assertIn("schema_version", source)

    def test_bash_package_drill_consumes_the_real_export(self) -> None:
        # AC-R10-04 / AC-R11-04 on the POSIX side: the drill must exercise the
        # delivered package itself - manifest validation, the real backend *and*
        # frontend tars, the loaded images' IDs and baked commits.
        # Q140: the pgvector database tar is a third delivered image.
        path = _repo_root() / "scripts" / "verify_release_package.sh"
        self.assertTrue(path.is_file(), "scripts/verify_release_package.sh is missing")
        self.assertTrue(path.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash"))
        source = _script_source("verify_release_package.sh")
        self.assertIn("migration_package", source)
        self.assertIn("verify_release_manifest.py", source)
        self.assertIn("exam-backend.tar", source)
        self.assertIn("exam-frontend.tar", source)
        self.assertIn("postgres-pgvector-16-alpine.tar", source)
        self.assertIn("docker load -i", source)
        self.assertIn("backend_image_id", source)
        self.assertIn("frontend_image_id", source)
        self.assertIn("database_image_id", source)
        self.assertIn("release_build_commit.txt", source)
        self.assertIn("--pull never", source)

    def test_every_export_and_drill_lane_delegates_the_manifest_judgement(self) -> None:
        # AUD11-04: no lane may carry its own, looser manifest schema.  Both
        # exporters record the same versioned fields, and both drills hand the
        # manifest to the single shared validator instead of judging it themselves.
        for name in ("export-images.ps1", "export-images.sh"):
            source = _script_source(name)
            with self.subTest(exporter=name):
                for field in (
                    "schema_version",
                    "worktree_dirty",
                    "production_candidate",
                    "production_blockers",
                    "backend_image_id",
                    "frontend_image_id",
                    "database_image_id",
                    "frontend_build_commit",
                ):
                    self.assertIn(field, source)
        self.assertIn("verify_release_manifest.py", _script_source("export-images.sh"))
        for name in ("verify_release_package.ps1", "verify_release_package.sh"):
            source = _script_source(name)
            with self.subTest(drill=name):
                self.assertIn("verify_release_manifest.py", source)
                self.assertIn("database_image", source)
                self.assertIn("database_image_id", source)
                self.assertIn("postgres-pgvector-16-alpine.tar", source)


class ProbeZeroChangeDrillTests(unittest.TestCase):
    """AC-R11-08: the read-only probe needs real-database evidence, and the
    drill that produces it must be safe to run on a developer machine - its
    own network/containers/database, an isolation-marked database name, and a
    teardown that never reaches the project's compose project or pgdata."""

    def test_drill_exists_and_is_a_bash_script(self) -> None:
        path = _repo_root() / "scripts" / "verify_probe_zero_change.sh"
        self.assertTrue(path.is_file())
        self.assertTrue(path.read_text(encoding="utf-8").startswith("#!/usr/bin/env bash"))

    def test_drill_guards_its_target(self) -> None:
        source = _executable_source("verify_probe_zero_change.sh")
        self.assertIn("^[0-9a-f]{40}$", source)
        self.assertIn("isolation marker", source)
        self.assertIn("exit 3", source)

    def test_drill_cannot_touch_the_project_compose_project(self) -> None:
        # Only the executable body matters here: the header explains why the
        # drill stays away from compose/pgdata, and that prose must not be
        # mistaken for a call.
        source = _executable_source("verify_probe_zero_change.sh")
        self.assertNotIn("docker compose", source)
        self.assertNotIn("pgdata", source)
        self.assertIn("docker network create", source)
        self.assertIn("cleanup", source)

    def test_drill_runs_the_read_only_service_phase_and_compares_dumps(self) -> None:
        source = _script_source("verify_probe_zero_change.sh")
        self.assertIn("--phase service", source)
        self.assertIn("--expect-database", source)
        self.assertIn("--build-commit", source)
        self.assertIn("pg_dump", source)
        # The random \restrict session token PostgreSQL 16.10+ writes into
        # plain dumps must be filtered, otherwise identical databases compare
        # unequal and the drill cries wolf.
        self.assertIn("restrict", source)
        self.assertIn("DRILL_RESULT=PASS", source)


class ManifestValidatorTests(unittest.TestCase):
    """verify_release_manifest.py is the executable manifest gate
    (AUD11-02 / AC-R11-03: versioned schema, not a bag of hashes)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = _load_manifest_validator()

    def _manifest(self, tmp: Path, **overrides: object) -> Path:
        manifest = _package_manifest(**overrides)  # type: ignore[arg-type]
        _write_package(tmp, manifest)
        return tmp / "manifest.json"

    def _refuse(self, path: Path) -> str:
        with self.assertRaises(SystemExit) as ctx:
            self.module.validate_manifest(path)
        return str(ctx.exception)

    def test_valid_manifest_passes_and_returns_all_identities(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = self._manifest(Path(raw))
            identity = self.module.validate_manifest(path)
        self.assertEqual(identity["build_commit"], TEST_COMMIT)
        self.assertEqual(identity["artifacts_verified"], len(REQUIRED_ARTIFACTS))
        self.assertEqual(identity["backend_image_id"], BACKEND_IMAGE_ID)
        self.assertEqual(identity["frontend_image_id"], FRONTEND_IMAGE_ID)
        self.assertEqual(identity["database_image"], DATABASE_IMAGE_REF)
        self.assertEqual(identity["database_image_id"], DATABASE_IMAGE_ID)
        self.assertEqual(identity["schema_version"], 2)

    def test_missing_manifest_file_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            with self.assertRaises(SystemExit):
                self.module.validate_manifest(Path(raw) / "absent.json")

    def test_dirty_worktree_manifest_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            reason = self._refuse(self._manifest(Path(raw), worktree_dirty=True))
        self.assertIn("worktree_dirty", reason)

    def test_non_production_candidate_refuses(self) -> None:
        # AUD11-02: a dirty-worktree or archiveless export is marked
        # non-production and must never enter the release lane.
        with tempfile.TemporaryDirectory() as raw:
            reason = self._refuse(self._manifest(Path(raw), production_candidate=False))
        self.assertIn("production_candidate", reason)

    def test_non_release_build_commit_refuses(self) -> None:
        for bad in ("development", "unknown", "", "4f51f40"):
            with self.subTest(bad=bad):
                with tempfile.TemporaryDirectory() as raw:
                    self._refuse(self._manifest(Path(raw), build_commit=bad))

    def test_wrong_schema_version_refuses(self) -> None:
        # Schema v2 is the only accepted contract: the old v1 package (stock
        # postgres tar, no database identity) must be re-exported (Q140).
        for bad in (0, 1, 3, "2", None):
            with self.subTest(schema_version=bad):
                with tempfile.TemporaryDirectory() as raw:
                    reason = self._refuse(self._manifest(Path(raw), schema_version=bad))
                self.assertIn("schema_version", reason)

    def test_empty_or_malformed_image_identity_refuses(self) -> None:
        cases = (
            {"backend_image_id": ""},
            {"backend_image_id": "sha256:deadbeef"},
            {"backend_image_id": "deadbeef"},
            {"frontend_image_id": ""},
            {"frontend_image_id": "sha256:short"},
            {"backend_image": ""},
            {"frontend_image": ""},
            {"database_image": ""},
            {"database_image": "   "},
            {"database_image_id": ""},
            {"database_image_id": "sha256:deadbeef"},
            {"database_image_id": "e" * 64},
        )
        for override in cases:
            with self.subTest(override=override):
                with tempfile.TemporaryDirectory() as raw:
                    self._refuse(self._manifest(Path(raw), **override))

    def test_missing_database_image_reference_refuses(self) -> None:
        # Q140: a schema-v2 manifest without the database role is incomplete.
        for override in (
            {"database_image": ""},
            {"database_image_id": ""},
            {"database_image": "epcs-postgres-pgvector:16-alpine-0.8.6", "database_image_id": "not-a-digest"},
        ):
            with self.subTest(override=override):
                with tempfile.TemporaryDirectory() as raw:
                    reason = self._refuse(self._manifest(Path(raw), **override))
                self.assertIn("database_image", reason)

    def test_stale_frontend_commit_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            reason = self._refuse(
                self._manifest(Path(raw), frontend_build_commit="0123456789abcdef0123456789abcdef01234567")
            )
        self.assertIn("frontend_build_commit", reason)

    def test_missing_required_artifact_refuses(self) -> None:
        # AUD11-02: a package without the frontend (or the source archive) is
        # not a release; the old validator happily verified what was listed.
        for missing in REQUIRED_ARTIFACTS:
            with self.subTest(missing=missing):
                with tempfile.TemporaryDirectory() as raw:
                    artifacts = {
                        name: hashlib.sha256(("payload-" + name).encode()).hexdigest()
                        for name in REQUIRED_ARTIFACTS
                        if name != missing
                    }
                    reason = self._refuse(self._manifest(Path(raw), artifacts=artifacts))
                self.assertIn(missing, reason)

    def test_unknown_artifact_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            artifacts = {
                name: hashlib.sha256(("payload-" + name).encode()).hexdigest()
                for name in REQUIRED_ARTIFACTS
            }
            artifacts["extra.tar"] = hashlib.sha256(b"extra").hexdigest()
            reason = self._refuse(self._manifest(Path(raw), artifacts=artifacts))
        self.assertIn("extra.tar", reason)

    def test_path_traversal_artifact_name_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            artifacts = {
                name: hashlib.sha256(("payload-" + name).encode()).hexdigest()
                for name in REQUIRED_ARTIFACTS
            }
            artifacts["../escape.tar"] = hashlib.sha256(b"escape").hexdigest()
            reason = self._refuse(self._manifest(Path(raw), artifacts=artifacts))
        self.assertIn("basename", reason)

    def test_hash_mismatch_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            artifacts = {name: "0" * 64 for name in REQUIRED_ARTIFACTS}
            reason = self._refuse(self._manifest(Path(raw), artifacts=artifacts))
        self.assertIn("SHA-256 mismatch", reason)

    def test_missing_artifact_file_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            artifacts = {
                name: hashlib.sha256(("payload-" + name).encode()).hexdigest()
                for name in REQUIRED_ARTIFACTS
            }
            path = self._manifest(tmp, artifacts=artifacts)
            (tmp / "exam-frontend.tar").unlink()
            reason = self._refuse(path)
        self.assertIn("missing", reason)

    def test_missing_database_tar_refuses(self) -> None:
        # Q140: a manifest that lists the pgvector tar but ships no file is not
        # a package - the target would load two images and then find no database.
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            artifacts = {
                name: hashlib.sha256(("payload-" + name).encode()).hexdigest()
                for name in REQUIRED_ARTIFACTS
            }
            path = self._manifest(tmp, artifacts=artifacts)
            (tmp / "postgres-pgvector-16-alpine.tar").unlink()
            reason = self._refuse(path)
        self.assertIn("postgres-pgvector-16-alpine.tar", reason)

    def test_legacy_stock_postgres_artifact_is_not_a_release(self) -> None:
        # Q140: the old postgres-16-alpine.tar (no vector extension) is not a
        # required artifact any more; it is refused as unknown *and* the new
        # pgvector artifact is reported missing.
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            artifacts = {
                "exam-backend.tar": hashlib.sha256(b"payload-exam-backend.tar").hexdigest(),
                "exam-frontend.tar": hashlib.sha256(b"payload-exam-frontend.tar").hexdigest(),
                "exam-system-source.tar": hashlib.sha256(b"payload-exam-system-source.tar").hexdigest(),
                "postgres-16-alpine.tar": hashlib.sha256(b"payload-postgres-16-alpine.tar").hexdigest(),
            }
            reason = self._refuse(self._manifest(tmp, artifacts=artifacts))
        self.assertIn("postgres-pgvector-16-alpine.tar", reason)


def _to_bash_path(value: Path) -> str:
    """Convert a Windows path to a Git-Bash-usable POSIX path when needed."""

    text = str(value)
    if os.name != "nt":
        return text
    if len(text) >= 2 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:].replace(chr(92), '/')}"
    return text.replace("\\", "/")


#: Fake docker for the bash lane: records every invocation, answers the image
#: identity probes, and lets the tests inject database/service exit codes.
FAKE_DOCKER_SH = """#!/bin/sh
printf '%s\\n' "$*" >> "$DOCKER_CALL_LOG"
case "$*" in
  *"--phase database"*) exit "${FAKE_DATABASE_EXIT:-0}" ;;
  *"--phase service"*)
    printf 'ENV:RELEASE_REPORTS_DIR=%s\\n' "${RELEASE_REPORTS_DIR-<unset>}" >> "$DOCKER_CALL_LOG"
    exit "${FAKE_SERVICE_EXIT:-0}" ;;
  *"compose up"*)
    printf 'ENV:BACKEND_BIND_HOST=%s\\n' "${BACKEND_BIND_HOST-<unset>}" >> "$DOCKER_CALL_LOG"
    exit 0 ;;
  *"compose config --format json"*)
    printf '{"services":{"db":{"image":"%s"}}}\\n' "${FAKE_COMPOSE_DB_IMAGE:-epcs-postgres-pgvector:16-alpine-0.8.6}"
    exit "${FAKE_COMPOSE_EXIT:-0}" ;;
  *"compose ps -q db"*) printf '%s\\n' "${FAKE_DB_CONTAINER_ID:-}"; exit 0 ;;
  *"{{.Image}}"*) printf '%s\\n' "${FAKE_DB_RUNNING_ID:-}"; exit 0 ;;
  *"image inspect"*)
    if [ "${FAKE_DATABASE_MISSING:-0}" = "1" ]; then
      case "$*" in
        *"${FAKE_DATABASE_MISSING_IMAGE}"*) exit 1 ;;
      esac
    fi
    case "$*" in
      *exampracticesystem-backend*) printf 'sha256:%s\\n' "$FAKE_BACKEND_ID" ;;
      *exampracticesystem-frontend*) printf 'sha256:%s\\n' "$FAKE_FRONTEND_ID" ;;
      *postgres*|*pgvector*)
        case "$*" in
          *"--format"*) printf 'sha256:%s\\n' "${FAKE_DATABASE_ID:-}" ;;
        esac
        exit 0 ;;
      *) exit 1 ;;
    esac
    exit 0 ;;
  *release_build_commit.txt*) printf '%s\\n' "$FAKE_BAKED_COMMIT"; exit 0 ;;
  *) exit 0 ;;
esac
"""


def _find_bash() -> str | None:
    """Locate a bash that can run the project layout.

    Prefer an explicit Git Bash; ``bash`` on some Windows hosts resolves to the
    WSL stub in System32, which cannot run these lanes.
    """

    for candidate in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe"):
        if Path(candidate).exists():
            return candidate
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        return found
    return None


def _bash_env(shim: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for a bash lane: POSIX PATH with the shim directory first.

    bash expects a POSIX PATH, so every Windows entry is converted and the fake
    ``docker``/``git``/``python3`` shims are prepended.
    """

    env = os.environ.copy()
    posix_entries = [_to_bash_path(Path(entry)) for entry in env.get("PATH", "").split(os.pathsep) if entry]
    env["PATH"] = ":".join([_to_bash_path(shim)] + posix_entries)
    env.update(extra or {})
    return env


def _load_manifest_validator():
    """Import the single shared manifest validator under a private name."""

    path = _repo_root() / "scripts" / "verify_release_manifest.py"
    spec = importlib.util.spec_from_file_location("verify_release_manifest_shared", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BashRunnerDynamicTests(unittest.TestCase):
    """AC-R11-01/03/06 (dynamic half): execute the real bash runner against a
    fake docker/python3 shim and assert the exact command sequence under
    injected failures.  Skipped where no bash exists (pure-Windows hosts);
    the PowerShell lane below carries the Windows side."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.bash = _find_bash()

    def setUp(self) -> None:
        if not type(self).bash:
            self.skipTest("bash is not available on this host; the bash-runner "
                          "dynamic sequence tests run on Linux/CI")

    def _write_sh(self, path: Path, content: str) -> None:
        path.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        # The shim must carry the executable bit: on POSIX hosts bash skips a
        # non-executable PATH entry, silently falls back to the real
        # ``docker``/``python3`` and the dynamic lanes then assert against the
        # host instead of the recorded fake command sequence (AUD11-04
        # cross-platform gap, 2026-09-21).  On Windows the bit is harmless.
        path.chmod(0o755)

    def _project(self, root: Path) -> None:
        # The runner cds to its own parent; lay out the project it expects.
        (root / "scripts").mkdir()
        for name in ("release.sh", "verify_release_manifest.py"):
            text = (_repo_root() / "scripts" / name).read_text(encoding="utf-8")
            (root / "scripts" / name).write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        self._write_sh(root / "scripts" / "backup.sh",
                       '#!/bin/sh\nprintf "backup data" > "$2"\n')
        (root / ".env").write_text("POSTGRES_DB=exam_system_dyn\n", encoding="utf-8")
        _write_package(root / "migration_package", _package_manifest())

    def _shims(self, root: Path) -> Path:
        shim = root / "shims"
        shim.mkdir()
        python_path = _to_bash_path(Path(sys.executable))
        self._write_sh(shim / "docker", FAKE_DOCKER_SH)
        self._write_sh(shim / "python3", f'#!/bin/sh\nexec "{python_path}" "$@"\n')
        return shim

    def _run_runner(
        self,
        tmp: Path,
        *,
        fake_database_exit: str = "0",
        fake_service_exit: str = "0",
        fake_backend_id: str = BACKEND_IMAGE_ID.split(":", 1)[1],
        fake_frontend_id: str = FRONTEND_IMAGE_ID.split(":", 1)[1],
        fake_baked_commit: str = TEST_COMMIT,
        phase: str = "all",
        fake_database_id: str = DATABASE_IMAGE_ID.split(":", 1)[1],
        db_container_id: str = "",
        db_running_id: str = "",
        database_missing: bool = False,
        compose_db_image: str = DATABASE_IMAGE_REF,
        env_extra: dict[str, str] | None = None,
        process_env: dict[str, str] | None = None,
        compose_exit: str = "0",
        extra_args: list[str] | None = None,
    ) -> tuple[int, list[str]]:
        self._project(tmp)
        if env_extra:
            env_file = tmp / ".env"
            env_file.write_text(
                env_file.read_text(encoding="utf-8")
                + "".join(f"{key}={value}\n" for key, value in env_extra.items()),
                encoding="utf-8",
            )
        shim = self._shims(tmp)
        log = tmp / "docker_calls.log"
        log.touch()
        env = _bash_env(shim, {
            "DOCKER_CALL_LOG": _to_bash_path(log),
            "FAKE_BAKED_COMMIT": fake_baked_commit,
            "FAKE_BACKEND_ID": fake_backend_id,
            "FAKE_FRONTEND_ID": fake_frontend_id,
            "FAKE_DATABASE_ID": fake_database_id,
            "FAKE_DB_CONTAINER_ID": db_container_id,
            "FAKE_DB_RUNNING_ID": db_running_id,
            "FAKE_DATABASE_MISSING": "1" if database_missing else "0",
            "FAKE_DATABASE_MISSING_IMAGE": DATABASE_IMAGE_REF,
            "FAKE_COMPOSE_DB_IMAGE": compose_db_image,
            "FAKE_COMPOSE_EXIT": compose_exit,
            "FAKE_DATABASE_EXIT": fake_database_exit,
            "FAKE_SERVICE_EXIT": fake_service_exit,
            **(process_env or {}),
        })
        bash = type(self).bash
        result = subprocess.run(
            [bash, "scripts/release.sh", "--phase", phase, *(extra_args or [])],
            cwd=str(tmp), env=env, capture_output=True, text=True,
            errors="replace", timeout=300,
        )
        calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return result.returncode, calls

    @staticmethod
    def _index(calls: list[str], needle: str) -> int:
        for index, call in enumerate(calls):
            if needle in call:
                return index
        raise AssertionError(f"no call matching {needle!r} in {calls}")

    def _assert_traffic_gate(self, calls: list[str]) -> None:
        stop_frontend = self._index(calls, "stop frontend")
        loopback = self._index(calls, "up -d --no-build backend")
        probe = self._index(calls, "--phase service")
        frontend_up = self._index(calls, "up -d --no-build frontend")
        self.assertLess(stop_frontend, loopback,
                        "the LAN entry must be closed before the probe backend starts")
        self.assertLess(loopback, probe)
        self.assertLess(probe, frontend_up)
        # The probe backend binds loopback only; the LAN bind is restored after.
        env_lines = [call for call in calls if call.startswith("ENV:BACKEND_BIND_HOST=")]
        self.assertEqual(env_lines[0], "ENV:BACKEND_BIND_HOST=127.0.0.1",
                         f"the probe backend must bind loopback only: {calls}")
        self.assertEqual(env_lines[-1], "ENV:BACKEND_BIND_HOST=<unset>",
                         "the default (LAN) bind must be restored after acceptance")

    def _assert_no_build(self, calls: list[str]) -> None:
        self.assertFalse([call for call in calls if "compose build" in call],
                         f"the production lane must never build: {calls}")

    def test_runner_refuses_missing_database_image(self) -> None:
        """Q142：数据库镜像没 load 时，停机/备份之前就必须拒绝。"""

        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), database_missing=True)
        self.assertNotEqual(code, 0, calls)
        self.assertFalse(
            [call for call in calls if "stop backend frontend" in call],
            f"the runner must verify the database image before downtime: {calls}",
        )

    def test_runner_refuses_database_image_id_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(
                Path(raw), fake_database_id="f" * 64,
            )
        self.assertNotEqual(code, 0, calls)
        self.assertFalse(
            [call for call in calls if "stop backend frontend" in call], calls
        )

    def test_runner_refuses_env_database_image_drift(self) -> None:
        """Q142：目标机 .env 指向别的数据库镜像时拒绝发布。"""

        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(
                Path(raw),
                compose_db_image="registry.local:5000/other:1",
                env_extra={"POSTGRES_IMAGE": "registry.local:5000/other:1"},
            )
        self.assertNotEqual(code, 0, calls)
        self.assertFalse(
            [call for call in calls if "stop backend frontend" in call], calls
        )

    def test_runner_rejects_a_failed_render_with_parseable_output(self) -> None:
        """Q143：Compose 先输出完整 JSON 再以非零退出，runner 也必须拒绝。"""

        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), compose_exit="17")
        self.assertNotEqual(code, 0, calls)
        self.assertFalse(
            [call for call in calls if "stop backend frontend" in call], calls
        )
        self.assertFalse(
            [call for call in calls if "--phase database" in call], calls
        )

    def test_runner_uses_the_compose_render_for_a_spaced_env_line(self) -> None:
        """Q142：`.env` 的 `POSTGRES_IMAGE = custom`（Compose 合法）必须按渲染值
        对账，而不是手写解析后当成缺省。"""

        custom = "registry.local/pgvector:custom"
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(
                Path(raw),
                compose_db_image=custom,
                env_extra={"POSTGRES_IMAGE": f" {custom}"},
            )
        self.assertNotEqual(code, 0, calls)
        self.assertFalse(
            [call for call in calls if "stop backend frontend" in call], calls
        )

    def test_runner_uses_the_compose_render_with_an_empty_process_override(self) -> None:
        """Q142：进程变量为空、`.env` 为 custom 时，Compose 渲染回缺省；
        runner 必须跟随渲染值（manifest 缺省）并放行，而不是拿 `.env` 的 custom 拒绝。"""

        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(
                Path(raw),
                compose_db_image=DATABASE_IMAGE_REF,
                env_extra={"POSTGRES_IMAGE": "registry.local/pgvector:ignored"},
                process_env={"POSTGRES_IMAGE": ""},
            )
        self.assertEqual(code, 0, calls)

    def test_runner_forwards_expect_revision(self) -> None:
        """Q145：显式传入的起点必须原样透传给 release_check。"""

        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(
                Path(raw), extra_args=["--expect-revision", "030"],
            )
        self.assertEqual(code, 0, calls)
        db_calls = [call for call in calls if "--phase database" in call]
        self.assertTrue(db_calls, calls)
        self.assertIn("--expect-revision 030", db_calls[0])

    def test_runner_defaults_expect_revision_to_014(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw))
        self.assertEqual(code, 0, calls)
        db_calls = [call for call in calls if "--phase database" in call]
        self.assertTrue(db_calls, calls)
        self.assertIn("--expect-revision 014", db_calls[0])

    def test_runner_rejects_a_suspicious_expect_revision(self) -> None:
        """Q145：起点只接受版本号字符，任何可疑输入在启动前就应该退出 2。"""

        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(
                Path(raw), extra_args=["--expect-revision", "030; rm -rf /"],
            )
        self.assertEqual(code, 2, calls)
        self.assertFalse(
            [call for call in calls if "stop backend frontend" in call], calls
        )

    def test_runner_refuses_running_old_database_container(self) -> None:
        """Q142：本地 tag 对但运行中的 db 容器仍是旧镜像时拒绝。"""

        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(
                Path(raw), db_container_id="old-db-container",
                db_running_id="sha256:" + "f" * 64,
            )
        self.assertNotEqual(code, 0, calls)
        self.assertFalse(
            [call for call in calls if "stop backend frontend" in call], calls
        )

    def test_runner_hands_compose_an_absolute_reports_dir(self) -> None:
        # Q49: compose parses a bind source that does not start with "." or
        # "/" as a *named volume*; the bare default "release-reports" was not
        # declared in the top-level volumes, so every --phase service/database
        # run died with "invalid compose project" before the container was even
        # created.  Whatever the runner exports must therefore be absolute.
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw))
        self.assertEqual(code, 0, calls)
        env_lines = [call for call in calls if call.startswith("ENV:RELEASE_REPORTS_DIR=")]
        self.assertTrue(env_lines, f"the runner must export the reports dir: {calls}")
        for line in env_lines:
            value = line.split("=", 1)[1]
            self.assertTrue(
                value.startswith("/"),
                f"compose needs an absolute bind source, got {value!r} in {calls}",
            )
            self.assertNotEqual(
                value, "release-reports",
                "the bare relative name is parsed as a named volume and is refused",
            )

    def test_happy_path_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw))
        self.assertEqual(code, 0, calls)
        self.assertTrue(any("--phase database" in call for call in calls))
        self.assertTrue(any("--phase service" in call for call in calls))
        database = self._index(calls, "--phase database")
        backend_up = self._index(calls, "up -d --no-build backend")
        self.assertLess(database, backend_up)
        self.assertTrue(any("compose stop" in call for call in calls))
        self._assert_traffic_gate(calls)
        self._assert_no_build(calls)

    def test_database_failure_never_starts_the_application(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), fake_database_exit="1")
        self.assertNotEqual(code, 0)
        self.assertTrue(any("--phase database" in call for call in calls))
        self.assertFalse(any("up -d" in call for call in calls),
                         f"the application must never start after a database failure: {calls}")

    def test_service_failure_never_opens_the_lan_entry(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), fake_service_exit="1")
        self.assertNotEqual(code, 0)
        self.assertTrue(any("--phase service" in call for call in calls))
        self.assertFalse(any("up -d --no-build frontend" in call for call in calls))
        # The backend must be taken back offline.
        service_run = self._index(calls, "--phase service")
        self.assertTrue([call for call in calls[service_run + 1:] if "compose stop" in call],
                        "a service failure must stop the backend")

    def test_wrong_backend_image_id_never_reaches_the_database(self) -> None:
        # AC-R11-02: the pre-verification must be about the image *content*,
        # so a different image ID stops the lane before any docker compose
        # mutation or database call.
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), fake_backend_id="c" * 64)
        self.assertNotEqual(code, 0)
        self.assertFalse([call for call in calls if "compose run" in call],
                         f"the database phase must not run under a mismatched identity: {calls}")
        self.assertFalse([call for call in calls if "compose stop" in call])

    def test_stale_frontend_image_id_never_reaches_the_database(self) -> None:
        # AUD11-02: a current backend plus a stale frontend is not a release.
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), fake_frontend_id="d" * 64)
        self.assertNotEqual(code, 0)
        self.assertFalse([call for call in calls if "compose run" in call],
                         f"the frontend identity must be checked before any write: {calls}")

    def test_wrong_baked_commit_never_reaches_the_database(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), fake_baked_commit="deadbeef")
        self.assertNotEqual(code, 0)
        self.assertFalse([call for call in calls if "compose run" in call])

    def test_invalid_manifest_makes_no_docker_call_at_all(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            self._project(tmp)
            failed = tmp / "migration_package" / "manifest.json"
            manifest = json.loads(failed.read_text(encoding="utf-8"))
            manifest["artifacts"].pop("exam-frontend.tar")
            failed.write_text(json.dumps(manifest), encoding="utf-8")
            shim = self._shims(tmp)
            log = tmp / "docker_calls.log"
            log.touch()
            env = os.environ.copy()
            posix_entries = [_to_bash_path(Path(entry)) for entry in env.get("PATH", "").split(os.pathsep) if entry]
            env["PATH"] = ":".join([_to_bash_path(shim)] + posix_entries)
            env["DOCKER_CALL_LOG"] = _to_bash_path(log)
            result = subprocess.run(
                [type(self).bash, "scripts/release.sh", "--phase", "all"],
                cwd=str(tmp), env=env, capture_output=True, text=True,
                errors="replace", timeout=300,
            )
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, [], "an invalid package must not touch docker at all")

    def test_service_only_phase_still_closes_the_lan_first(self) -> None:
        # AUD11-03: the frontend may already be running when only the service
        # phase is re-run; it must be stopped before the probe.
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), phase="service")
        self.assertEqual(code, 0, calls)
        self.assertFalse(any("--phase database" in call for call in calls))
        self._assert_traffic_gate(calls)
        self._assert_no_build(calls)


#: Fake git for the bash export lane: records every invocation, answers the
#: status/identity probes and materialises the archive the exporter asks for.
FAKE_GIT_SH = """#!/bin/sh
printf 'git %s\\n' "$*" >> "$GIT_CALL_LOG"
case "$1" in
  rev-parse) printf '%s\\n' "$FAKE_HEAD" ;;
  status)
    if [ "${FAKE_DIRTY:-0}" = "1" ]; then printf ' M docs/changed.md\\n'; fi ;;
  archive)
    out=""
    for arg in "$@"; do
      case "$arg" in --output=*) out="${arg#--output=}" ;; esac
    done
    if [ -n "$out" ]; then printf 'fake source archive\\n' > "$out"; fi ;;
esac
exit 0
"""

#: Fake docker for the bash export lane: records every invocation, answers the
#: two baked-commit probes, the application image-id probes, the database image
#: probe (optionally "missing") and writes the saved tars.
FAKE_EXPORT_DOCKER_SH = """#!/bin/sh
printf 'docker %s\\n' "$*" >> "$DOCKER_CALL_LOG"
case "$*" in
  "compose config --format json"*)
    printf '{"services":{"db":{"image":"%s"}}}\n' "${FAKE_COMPOSE_DB_IMAGE:-${POSTGRES_IMAGE:-epcs-postgres-pgvector:16-alpine-0.8.6}}"
    exit "${FAKE_COMPOSE_EXIT:-0}" ;;
  "image inspect "*)
    case "$*" in
      *exampracticesystem-backend*) printf 'sha256:%s\\n' "$FAKE_BACKEND_ID" ;;
      *exampracticesystem-frontend*) printf 'sha256:%s\\n' "$FAKE_FRONTEND_ID" ;;
      *)
        if [ "${FAKE_DATABASE_MISSING:-0}" = "1" ]; then exit 1; fi
        printf 'sha256:%s\\n' "$FAKE_DATABASE_ID" ;;
    esac ;;
  "run --rm --entrypoint /bin/sh exampracticesystem-backend"*)
    printf '%s\\n' "$FAKE_BACKEND_BAKED" ;;
  "run --rm --entrypoint /bin/sh exampracticesystem-frontend"*)
    printf '%s\\n' "$FAKE_FRONTEND_BAKED" ;;
  "save "*)
    out=""
    previous=""
    for arg in "$@"; do
      if [ "$previous" = "-o" ]; then out="$arg"; fi
      case "$arg" in -o=*) out="${arg#-o=}" ;; esac
      previous="$arg"
    done
    if [ -n "$out" ]; then printf 'fake tar payload for %s\\n' "$*" > "$out"; fi ;;
esac
exit 0
"""


class BashExportLaneDynamicTests(unittest.TestCase):
    """AUD11-02 parity (dynamic half): the POSIX export lane must produce the
    same versioned production manifest as the PowerShell one, refuse the same
    inputs at the same points, and emit output the *shared* validator accepts -
    otherwise a package built from WSL would be a second, weaker contract.
    Skipped where no bash exists (pure-Windows hosts)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.bash = _find_bash()
        cls.validator = _load_manifest_validator()

    def setUp(self) -> None:
        if not type(self).bash:
            self.skipTest("bash is not available on this host; the bash export "
                          "lane dynamic tests run on Linux/CI")

    def _write_sh(self, path: Path, content: str) -> None:
        path.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        # The shim must carry the executable bit: on POSIX hosts bash skips a
        # non-executable PATH entry, silently calls the host's real binary and
        # the assertions then describe the host, not the fake (AUD11-04).
        path.chmod(0o755)

    def _sandbox(self, root: Path) -> Path:
        """A throwaway project: the export script, the shared validator, the env
        template, plus fake git/docker/python3 on PATH."""

        (root / "scripts").mkdir(parents=True)
        for name in ("export-images.sh", "verify_release_manifest.py"):
            self._write_sh(root / "scripts" / name, _script_source(name))
        (root / ".env.example").write_text("POSTGRES_DB=exam_system\n", encoding="utf-8")
        shim = root / "shims"
        shim.mkdir()
        self._write_sh(shim / "git", FAKE_GIT_SH)
        self._write_sh(shim / "docker", FAKE_EXPORT_DOCKER_SH)
        self._write_sh(shim / "python3", f'#!/bin/sh\nexec "{_to_bash_path(Path(sys.executable))}" "$@"\n')
        return shim

    def _run_export(
        self,
        tmp: Path,
        *args: str,
        dirty: bool = False,
        backend_baked: str = TEST_COMMIT,
        frontend_baked: str = TEST_COMMIT,
        database_missing: bool = False,
        postgres_image: str | None = None,
        compose_db_image: str | None = None,
        env_lines: list[str] | None = None,
        compose_exit: str = "0",
    ) -> tuple[int, str, list[str]]:
        if env_lines:
            (tmp / ".env").write_text(
                "".join(f"{line}\n" for line in env_lines), encoding="utf-8"
            )
        shim = self._sandbox(tmp)
        git_log = tmp / "git_calls.log"
        docker_log = tmp / "docker_calls.log"
        git_log.touch()
        docker_log.touch()
        env = _bash_env(shim, {
            "GIT_CALL_LOG": _to_bash_path(git_log),
            "DOCKER_CALL_LOG": _to_bash_path(docker_log),
            "FAKE_HEAD": TEST_COMMIT,
            "FAKE_DIRTY": "1" if dirty else "0",
            "FAKE_BACKEND_ID": BACKEND_IMAGE_ID.split(":", 1)[1],
            "FAKE_FRONTEND_ID": FRONTEND_IMAGE_ID.split(":", 1)[1],
            "FAKE_DATABASE_ID": DATABASE_IMAGE_ID.split(":", 1)[1],
            "FAKE_DATABASE_MISSING": "1" if database_missing else "0",
            "FAKE_COMPOSE_DB_IMAGE": (
                compose_db_image
                if compose_db_image is not None
                else (postgres_image or "epcs-postgres-pgvector:16-alpine-0.8.6")
            ),
            "FAKE_COMPOSE_EXIT": compose_exit,
            "FAKE_BACKEND_BAKED": backend_baked,
            "FAKE_FRONTEND_BAKED": frontend_baked,
            # Keep the lane deterministic: an inherited override must not turn a
            # fixture that pins the default pgvector tag into a false failure.
            "POSTGRES_IMAGE": "" if postgres_image is None else postgres_image,
        })
        result = subprocess.run(
            [type(self).bash, "scripts/export-images.sh", *args],
            cwd=str(tmp), env=env, capture_output=True, text=True,
            errors="replace", timeout=300,
        )
        calls = docker_log.read_text(encoding="utf-8").splitlines() if docker_log.exists() else []
        return result.returncode, result.stdout + result.stderr, calls

    def test_export_writes_a_manifest_the_shared_validator_accepts(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            code, output, _ = self._run_export(tmp)
            package = tmp / "migration_package"
            manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
            identity = type(self).validator.validate_manifest(package / "manifest.json")
            database_tar = (package / "postgres-pgvector-16-alpine.tar").is_file()
        self.assertEqual(code, 0, output)
        self.assertEqual(manifest["schema_version"], 2)
        self.assertIs(manifest["production_candidate"], True)
        self.assertEqual(manifest["production_blockers"], [])
        self.assertEqual(sorted(manifest["artifacts"]), sorted(REQUIRED_ARTIFACTS))
        self.assertEqual(manifest["database_image"], DATABASE_IMAGE_REF)
        self.assertEqual(manifest["database_image_id"], DATABASE_IMAGE_ID)
        self.assertTrue(database_tar, "the pgvector database tar is a required artifact")
        self.assertEqual(identity["build_commit"], TEST_COMMIT)
        self.assertEqual(identity["artifacts_verified"], len(REQUIRED_ARTIFACTS))
        self.assertEqual(identity["database_image"], DATABASE_IMAGE_REF)
        self.assertIn("Self-check passed", output)

    def test_export_refuses_a_dirty_worktree_and_leaves_no_package(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            code, output, calls = self._run_export(tmp, dirty=True)
        self.assertNotEqual(code, 0)
        self.assertIn("worktree is dirty", output)
        self.assertEqual(calls, [], "a dirty worktree must be refused before any docker call")
        self.assertFalse((tmp / "migration_package" / "manifest.json").exists())

    def test_export_marks_dirty_and_archiveless_packages_non_production(self) -> None:
        # AUD11-02: both blockers are recorded explicitly, and the shared
        # validator refuses to let such a package into the release lane.
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            code, output, _ = self._run_export(tmp, "--allow-dirty", "--no-archive", dirty=True)
            manifest_path = tmp / "migration_package" / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            with self.assertRaises(SystemExit) as ctx:
                type(self).validator.validate_manifest(manifest_path)
        self.assertEqual(code, 0, output)
        self.assertIs(manifest["worktree_dirty"], True)
        self.assertIs(manifest["production_candidate"], False)
        self.assertEqual(sorted(manifest["production_blockers"]), ["no_source_archive", "worktree_dirty"])
        self.assertNotIn("exam-system-source.tar", manifest["artifacts"])
        self.assertIn("worktree_dirty", str(ctx.exception))

    def test_export_refuses_a_stale_frontend_before_saving_anything(self) -> None:
        # AUD11-02: "current backend + stale frontend" must never be packaged.
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            code, output, calls = self._run_export(tmp, frontend_baked="deadbeef")
            leftovers = sorted(entry.name for entry in (tmp / "migration_package").iterdir())
        self.assertNotEqual(code, 0)
        self.assertIn("frontend image", output)
        self.assertFalse([call for call in calls if call.startswith("docker save")],
                         f"a stale image must be refused before any docker save: {calls}")
        self.assertEqual(leftovers, [], "a refused export must not leave a partial package")

    def test_export_no_build_still_verifies_both_images(self) -> None:
        # AUD10-02/AUD11-02: --no-build may not trust an existing tag.
        with tempfile.TemporaryDirectory() as raw:
            code, output, calls = self._run_export(Path(raw), "--no-build")
        self.assertEqual(code, 0, output)
        self.assertFalse([call for call in calls if "compose build" in call],
                         f"--no-build must not build an image: {calls}")
        reads = [call for call in calls if "release_build_commit.txt" in call]
        self.assertTrue(any("backend" in call for call in reads), calls)
        self.assertTrue(any("frontend" in call for call in reads), calls)

    def test_export_records_the_pgvector_database_image(self) -> None:
        # Q140: the database image is resolved with docker image inspect, saved
        # under the pgvector tar name and recorded (reference + ID) in the
        # manifest the shared validator accepts.
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            code, output, calls = self._run_export(tmp, "--no-build")
            manifest = json.loads(
                (tmp / "migration_package" / "manifest.json").read_text(encoding="utf-8")
            )
        self.assertEqual(code, 0, output)
        self.assertEqual(manifest["database_image"], DATABASE_IMAGE_REF)
        self.assertEqual(manifest["database_image_id"], DATABASE_IMAGE_ID)
        self.assertTrue(
            [call for call in calls if "docker save" in call and DATABASE_IMAGE_REF in call],
            f"the database image must be saved from the package: {calls}",
        )

    def test_export_refuses_a_missing_pgvector_image(self) -> None:
        # Q140: a machine without the image must get an actionable failure that
        # points at the build script, not a package missing its database.
        with tempfile.TemporaryDirectory() as raw:
            code, output, calls = self._run_export(Path(raw), "--no-build", database_missing=True)
        self.assertNotEqual(code, 0)
        self.assertIn("docker/pgvector-pg16-alpine/build.sh", output)
        self.assertIn("POSTGRES_IMAGE", output)
        self.assertFalse([call for call in calls if call.startswith("docker save")],
                         f"nothing may be saved when the database image is missing: {calls}")

    def test_export_rejects_a_failed_render_with_parseable_output(self) -> None:
        """Q143：完整 JSON + 非零退出，出包也必须拒绝且不保存。"""

        with tempfile.TemporaryDirectory() as raw:
            code, output, calls = self._run_export(
                Path(raw), "--no-build", compose_exit="17",
            )
        self.assertNotEqual(code, 0, output)
        self.assertFalse([call for call in calls if call.startswith("docker save")], calls)

    def test_export_reads_the_final_compose_render_not_a_hand_parsed_env(self) -> None:
        """Q142：`.env` 写成 `POSTGRES_IMAGE = custom`（Compose 合法）时，
        出包必须跟随 Compose 渲染值，而不是自己按 `^POSTGRES_IMAGE=` 解析。"""

        custom = "registry.local:5000/epcs-postgres-pgvector:custom"
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            code, output, calls = self._run_export(
                tmp, "--no-build",
                env_lines=["POSTGRES_DB=exam_system", f"POSTGRES_IMAGE = {custom}"],
                compose_db_image=custom,
            )
            manifest = json.loads(
                (tmp / "migration_package" / "manifest.json").read_text(encoding="utf-8")
            )
        self.assertEqual(code, 0, output)
        self.assertEqual(manifest["database_image"], custom)
        self.assertTrue(
            [call for call in calls if "docker save" in call and custom in call], calls,
        )

    def test_export_follows_compose_when_env_and_render_disagree(self) -> None:
        """Q142：`.env` 写了 custom 但最终 Compose 渲染仍是缺省（例如空进程变量
        覆盖），出包必须交付 Compose 实际会跑的那个镜像。"""

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            code, output, _ = self._run_export(
                tmp, "--no-build",
                env_lines=["POSTGRES_DB=exam_system",
                           "POSTGRES_IMAGE=registry.local:5000/ignored:1"],
                compose_db_image="epcs-postgres-pgvector:16-alpine-0.8.6",
            )
            manifest = json.loads(
                (tmp / "migration_package" / "manifest.json").read_text(encoding="utf-8")
            )
        self.assertEqual(code, 0, output)
        self.assertEqual(
            manifest["database_image"], "epcs-postgres-pgvector:16-alpine-0.8.6"
        )

    def test_export_honours_the_postgres_image_override(self) -> None:
        # Q140: the export follows POSTGRES_IMAGE (the image Compose runs), so
        # an operator override is packaged under the same identity.
        override = "registry.local:5000/epcs-postgres-pgvector:test"
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            code, output, calls = self._run_export(
                tmp, "--no-build", postgres_image=override,
            )
            manifest = json.loads(
                (tmp / "migration_package" / "manifest.json").read_text(encoding="utf-8")
            )
        self.assertEqual(code, 0, output)
        self.assertEqual(manifest["database_image"], override)
        self.assertEqual(manifest["database_image_id"], DATABASE_IMAGE_ID)
        self.assertTrue(
            [call for call in calls if "docker save" in call and override in call], calls,
        )


#: Fake docker for the PowerShell lane: a batch file delegates to this script
#: so the whole shim is plain Python (batch quoting is not worth the risk).
FAKE_DOCKER_PY = '''\
import os
import sys

args = sys.argv[1:]
joined = " ".join(args)
log_path = os.environ["DOCKER_CALL_LOG"]
with open(log_path, "a", encoding="utf-8") as handle:
    handle.write(joined + "\\n")

if "--phase database" in joined:
    sys.exit(int(os.environ.get("FAKE_DATABASE_EXIT", "0")))
if "--phase service" in joined:
    sys.exit(int(os.environ.get("FAKE_SERVICE_EXIT", "0")))
if "compose up" in joined:
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write("ENV:BACKEND_BIND_HOST=%s\\n" % os.environ.get("BACKEND_BIND_HOST", "<unset>"))
    sys.exit(0)
if "image inspect --format" in joined:
    if "exampracticesystem-backend" in joined:
        print("sha256:" + os.environ["FAKE_BACKEND_ID"])
    elif "exampracticesystem-frontend" in joined:
        print("sha256:" + os.environ["FAKE_FRONTEND_ID"])
    else:
        sys.exit(1)
    sys.exit(0)
if "release_build_commit.txt" in joined:
    print(os.environ["FAKE_BAKED_COMMIT"])
    sys.exit(0)
sys.exit(0)
'''

FAKE_BACKUP_PS1 = '''\
param([string]$OutputPath)
if ($env:FAKE_BACKUP_FAIL -eq "1") { exit 1 }
[System.IO.File]::WriteAllText($OutputPath, ("backup payload " * 100))
exit 0
'''


class PowerShellRunnerDynamicTests(unittest.TestCase):
    """AC-R11-07: the Windows runner is *executed*, not string-matched.

    A throwaway project carries the real ``release.ps1`` plus fake
    ``docker``/``backup``/``python`` commands on PATH, so parameter parsing,
    exit-code propagation, the identity gate and the "a frontend was already
    running" initial state are all exercised for real.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.powershell = None
        if os.name != "nt":
            return
        for candidate in ("powershell", "pwsh"):
            found = shutil.which(candidate)
            if found:
                cls.powershell = found
                break

    def setUp(self) -> None:
        if not type(self).powershell:
            self.skipTest("PowerShell is not available on this host")

    def _write(self, path: Path, content: str, *, crlf: bool = False) -> None:
        text = content.replace("\r\n", "\n")
        if crlf:
            text = text.replace("\n", "\r\n")
        path.write_bytes(text.encode("utf-8"))

    def _project(self, root: Path, *, manifest: dict[str, object] | None = None) -> Path:
        (root / "scripts").mkdir()
        shim = root / "shims"
        shim.mkdir()
        for name in ("release.ps1", "verify_release_manifest.py"):
            (root / "scripts" / name).write_bytes((_repo_root() / "scripts" / name).read_bytes())
        self._write(root / "scripts" / "backup.ps1", FAKE_BACKUP_PS1)
        (root / ".env").write_text("POSTGRES_DB=exam_system_dyn\n", encoding="utf-8")
        _write_package(root / "migration_package", manifest or _package_manifest())

        python = sys.executable
        self._write(shim / "docker_shim.py", FAKE_DOCKER_PY)
        self._write(shim / "docker.cmd",
                    f'@echo off\n"{python}" "{shim / "docker_shim.py"}" %*\n', crlf=True)
        # Only `python` is shimmed: Get-PythonInterpreter must skip the Windows
        # Store alias (or the real `py`) and settle on the working candidate.
        self._write(shim / "python.cmd", f'@echo off\n"{python}" %*\n', crlf=True)
        return shim

    def _run_runner(
        self,
        tmp: Path,
        *,
        manifest: dict[str, object] | None = None,
        phase: str = "all",
        fake_database_exit: str = "0",
        fake_service_exit: str = "0",
        fake_backup_fail: str = "0",
        fake_backend_id: str | None = None,
        fake_frontend_id: str | None = None,
        fake_baked_commit: str = TEST_COMMIT,
        log_name: str = "docker_calls.log",
    ) -> tuple[int, list[str], str]:
        shim = self._project(tmp, manifest=manifest)
        log = tmp / log_name
        log.touch()
        env = os.environ.copy()
        env["PATH"] = str(shim) + os.pathsep + env.get("PATH", "")
        env["DOCKER_CALL_LOG"] = str(log)
        env["FAKE_BAKED_COMMIT"] = fake_baked_commit
        env["FAKE_BACKEND_ID"] = fake_backend_id if fake_backend_id is not None else BACKEND_IMAGE_ID.split(":", 1)[1]
        env["FAKE_FRONTEND_ID"] = fake_frontend_id if fake_frontend_id is not None else FRONTEND_IMAGE_ID.split(":", 1)[1]
        env["FAKE_DATABASE_EXIT"] = fake_database_exit
        env["FAKE_SERVICE_EXIT"] = fake_service_exit
        env["FAKE_BACKUP_FAIL"] = fake_backup_fail
        result = subprocess.run(
            [
                type(self).powershell, "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass",
                "-File", str(tmp / "scripts" / "release.ps1"), "-Phase", phase,
            ],
            cwd=str(tmp), env=env, capture_output=True, text=True,
            errors="replace", timeout=300,
        )
        calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return result.returncode, calls, (result.stderr or "") + (result.stdout or "")

    @staticmethod
    def _index(calls: list[str], needle: str) -> int:
        for index, call in enumerate(calls):
            if needle in call:
                return index
        raise AssertionError(f"no call matching {needle!r} in {calls}")

    def _assert_traffic_gate(self, calls: list[str]) -> None:
        stop_frontend = self._index(calls, "stop frontend")
        loopback = self._index(calls, "up -d --no-build backend")
        probe = self._index(calls, "--phase service")
        frontend_up = self._index(calls, "up -d --no-build frontend")
        self.assertLess(stop_frontend, loopback)
        self.assertLess(loopback, probe)
        self.assertLess(probe, frontend_up)
        env_lines = [call for call in calls if call.startswith("ENV:BACKEND_BIND_HOST=")]
        self.assertEqual(env_lines[0], "ENV:BACKEND_BIND_HOST=127.0.0.1",
                         f"the probe backend must bind loopback only: {calls}")
        self.assertEqual(env_lines[-1], "ENV:BACKEND_BIND_HOST=<unset>")

    def test_happy_path_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls, output = self._run_runner(Path(raw))
        self.assertEqual(code, 0, output)
        self.assertTrue(any("--phase database" in call for call in calls))
        database = self._index(calls, "--phase database")
        self.assertLess(database, self._index(calls, "up -d --no-build backend"))
        self._assert_traffic_gate(calls)
        self.assertFalse([call for call in calls if "compose build" in call])

    def test_service_only_phase_closes_an_already_running_frontend(self) -> None:
        # AUD11-03: the frontend may already be serving the LAN when only the
        # service phase is re-run.
        with tempfile.TemporaryDirectory() as raw:
            code, calls, output = self._run_runner(Path(raw), phase="service")
        self.assertEqual(code, 0, output)
        self.assertFalse(any("--phase database" in call for call in calls))
        self._assert_traffic_gate(calls)

    def test_manifest_failure_stops_before_any_docker_call(self) -> None:
        broken = _package_manifest(schema_version=1)
        with tempfile.TemporaryDirectory() as raw:
            code, calls, _output = self._run_runner(Path(raw), manifest=broken)
        self.assertNotEqual(code, 0)
        self.assertEqual(calls, [], "an invalid package must not touch docker at all")

    def test_backup_failure_stops_before_the_database_phase(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls, _output = self._run_runner(Path(raw), fake_backup_fail="1")
        self.assertNotEqual(code, 0)
        self.assertFalse(any("--phase database" in call for call in calls))
        self.assertFalse(any("up -d" in call for call in calls))

    def test_database_failure_never_starts_the_application(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls, _output = self._run_runner(Path(raw), fake_database_exit="1")
        self.assertNotEqual(code, 0)
        self.assertTrue(any("--phase database" in call for call in calls))
        self.assertFalse(any("up -d" in call for call in calls))

    def test_service_failure_never_opens_the_lan_entry(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls, _output = self._run_runner(Path(raw), fake_service_exit="1")
        self.assertNotEqual(code, 0)
        self.assertTrue(any("--phase service" in call for call in calls))
        self.assertFalse(any("up -d --no-build frontend" in call for call in calls))
        service_run = self._index(calls, "--phase service")
        self.assertTrue([call for call in calls[service_run + 1:] if "compose stop" in call])

    def test_wrong_image_identity_never_reaches_the_database(self) -> None:
        for overrides in ({"fake_backend_id": "c" * 64}, {"fake_frontend_id": "d" * 64}):
            with self.subTest(overrides=overrides):
                with tempfile.TemporaryDirectory() as raw:
                    code, calls, _output = self._run_runner(Path(raw), **overrides)
                self.assertNotEqual(code, 0)
                self.assertFalse([call for call in calls if "compose run" in call],
                                 f"a mismatched identity must not reach the database: {calls}")

    def test_stale_baked_commit_never_reaches_the_database(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls, _output = self._run_runner(Path(raw), fake_baked_commit="deadbeef")
        self.assertNotEqual(code, 0)
        self.assertFalse([call for call in calls if "compose run" in call])


if __name__ == "__main__":
    unittest.main()
