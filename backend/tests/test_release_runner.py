"""Static contract tests for the release runner and the offline package
(AUD9-02 / AUD9-03 / AC-R9-03..05).

The runners are thin fail-stop orchestrators over docker compose; the
package chain must prove that an exported tar can be loaded and run with
``--no-build`` on a machine that never built the image.  These tests pin
the invariants statically:

* every docker compose step in the runners is followed by an immediate
  exit-code check (PowerShell ``$LASTEXITCODE`` / bash ``set -e``), and a
  service-phase failure takes the application back offline;
* the compose file wires backend and release-check to the SAME image tag
  so the offline package only needs one backend tar;
* the Dockerfile bakes the build commit and the image gate/package drill
  scripts ship next to the runners.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/exam_system_release")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-at-least-32-characters")
os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")


def _repo_root() -> Path:
    candidates = (Path(__file__).parents[2], Path(__file__).parents[1])
    for candidate in candidates:
        if (candidate / "docker-compose.yml").exists():
            return candidate
    raise RuntimeError("unable to locate the repository root")


class ReleaseRunnerFailStopTests(unittest.TestCase):
    """AC-R9-04: every failure point stops the lane before the next step."""

    def _ps1(self) -> str:
        return (_repo_root() / "scripts" / "release.ps1").read_text(encoding="utf-8")

    def _sh(self) -> str:
        return (_repo_root() / "scripts" / "release.sh").read_text(encoding="utf-8")

    def test_powershell_runner_checks_every_exit_code(self) -> None:
        source = self._ps1()
        self.assertIn("function Assert-LastExit", source)
        self.assertIn('$LASTEXITCODE -ne 0', source)
        # Every docker compose invocation - including the failure-branch stop -
        # must be followed by an exit-code check (an Assert-LastExit call or a
        # direct $LASTEXITCODE test) within a few lines.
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
        self.assertIn("docker compose stop backend frontend", source)
        self.assertIn("service phase FAILED", source)

    def test_powershell_runner_never_starts_after_a_database_failure(self) -> None:
        source = self._ps1()
        up_index = source.index("docker compose up -d --no-build")
        database_phase = source.index("--phase database")
        self.assertLess(database_phase, up_index,
                        "the database phase must run before the only `up -d`")
        # The database-phase step throws on non-zero (Assert-LastExit between
        # the run and the up).
        between = source[database_phase:up_index]
        self.assertIn("Assert-LastExit", between)

    def test_bash_runner_sets_pipefail_and_checks_the_service_phase(self) -> None:
        source = self._sh()
        self.assertIn("set -euo pipefail", source)
        self.assertIn("--no-build", source)
        self.assertIn("SERVICE_EXIT=$?", source)
        self.assertIn("docker compose stop backend frontend", source)
        # The final exit code must not be masked by an echo.
        self.assertNotIn('echo "... exit code: $?"', source)

    def test_both_runners_bind_the_build_identity(self) -> None:
        for name in ("release.ps1", "release.sh"):
            source = (_repo_root() / "scripts" / name).read_text(encoding="utf-8")
            with self.subTest(runner=name):
                self.assertIn("--build-commit", source)
                self.assertIn("--expect-database", source)
                self.assertIn("manifest.json", source)
                self.assertIn("--confirm-backup-taken", source)
                # compose v2 `run` has no --no-build flag; the never-build
                # discipline is `--pull never` (missing image -> hard fail,
                # no pull, no build).
                self.assertIn("--pull never", source)
                self.assertNotIn("--no-deps --no-build", source)

    def test_service_phase_never_runs_smoke_in_the_runners(self) -> None:
        for name in ("release.ps1", "release.sh"):
            source = (_repo_root() / "scripts" / name).read_text(encoding="utf-8")
            with self.subTest(runner=name):
                self.assertNotIn("smoke-api.py", source)


class OfflinePackageClosureTests(unittest.TestCase):
    """AC-R9-03: one image, one tar, a manifest, and a package-level drill."""

    def test_compose_wires_backend_and_release_check_to_one_image(self) -> None:
        compose = (_repo_root() / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("exampracticesystem-backend:${RELEASE_IMAGE_TAG:-latest}", compose)
        release_block = compose[compose.index("release-check:"):]
        self.assertNotIn("dockerfile: backend/Dockerfile", release_block,
                         "release-check must reuse the backend image, not build its own")
        self.assertIn("exampracticesystem-backend:${RELEASE_IMAGE_TAG:-latest}", release_block)

    def test_dockerfile_bakes_the_release_build_commit(self) -> None:
        dockerfile = (_repo_root() / "backend" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("ARG RELEASE_BUILD_COMMIT", dockerfile)
        self.assertIn("/app/release_build_commit.txt", dockerfile)

    def test_compose_passes_the_build_arg_to_the_image_build(self) -> None:
        compose = (_repo_root() / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("RELEASE_BUILD_COMMIT: ${RELEASE_BUILD_COMMIT:-development}", compose)

    def test_package_drill_script_exists(self) -> None:
        self.assertTrue((_repo_root() / "scripts" / "verify_release_package.ps1").exists())
        export = (_repo_root() / "scripts" / "export-images.ps1").read_text(encoding="utf-8")
        # The export writes a manifest with the commit and SHA-256 sums.
        self.assertIn("manifest.json", export)
        self.assertIn("Get-FileHash", export)
        self.assertIn("build_commit", export)
        self.assertIn("backend_image_id", export)
        # The old standalone release-check tar must be gone from the export.
        self.assertNotIn("exam-release-check", export)


if __name__ == "__main__":
    unittest.main()
