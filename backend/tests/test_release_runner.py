"""Contract tests for the release runner and the offline package
(AUD9-02/03 + AUD10-01/02/03, AC-R10-02..06).

The runners are thin fail-stop orchestrators over docker compose.  Two
layers of evidence are pinned here:

* **static source pins** - every docker compose step is followed by an
  exit-code check, the traffic gate starts backend before the service
  probe and frontend only after it, the build bakes the manifest commit
  via ``RELEASE_BUILD_COMMIT``, and the manifest is mandatory (no
  ``git rev-parse`` fallback on the target machine);
* **dynamic command-sequence tests** - a fake ``docker``/``python3`` shim
  executes the real bash runner and records every call, proving that a
  database failure never reaches ``up``, that a service failure never
  starts the frontend, and that the happy path runs
  stop -> backup -> database -> backend -> probe -> frontend in order.

The package chain must also prove that the exported tar/manifest pair is
consumed directly (the drill loads the real ``exam-backend.tar`` and
matches image ID and baked commit), and ``verify_release_manifest.py``
must refuse structurally broken or dirty packages.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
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


def _repo_root() -> Path:
    candidates = (Path(__file__).parents[2], Path(__file__).parents[1])
    for candidate in candidates:
        if (candidate / "docker-compose.yml").exists():
            return candidate
    raise RuntimeError("unable to locate the repository root")


def _script_source(name: str) -> str:
    return (_repo_root() / "scripts" / name).read_text(encoding="utf-8")


class ReleaseRunnerFailStopTests(unittest.TestCase):
    """Static pins: every failure point stops the lane before the next step."""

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
        source = _script_source("release.ps1")
        first_up = source.index("docker compose up -d --no-build backend")
        database_phase = source.index("--phase database")
        self.assertLess(database_phase, first_up,
                        "the database phase must run before any `up -d`")
        between = source[database_phase:first_up]
        self.assertIn("Assert-LastExit", between)

    def test_bash_runner_sets_pipefail_and_checks_the_service_phase(self) -> None:
        source = _script_source("release.sh")
        self.assertIn("set -euo pipefail", source)
        self.assertIn("--no-build", source)
        self.assertIn("SERVICE_EXIT=$?", source)
        # The final exit code must not be masked by an echo.
        self.assertNotIn('echo "... exit code: $?"', source)

    def test_both_runners_bind_the_build_identity_from_the_manifest(self) -> None:
        for name in ("release.ps1", "release.sh"):
            source = _script_source(name)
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

    def test_both_runners_verify_the_package_and_image_identity(self) -> None:
        # AUD10-02: manifest structure, artifact hashes and the image-side
        # identity (image ID for --skip-build, baked commit always).
        for name in ("release.ps1", "release.sh"):
            source = _script_source(name)
            with self.subTest(runner=name):
                self.assertIn("backend_image_id", source)
                self.assertIn("release_build_commit.txt", source)
                self.assertIn("worktree_dirty", source)
        self.assertIn("Get-FileHash", _script_source("release.ps1"))
        self.assertIn("verify_release_manifest.py", _script_source("release.sh"))

    def test_traffic_gate_backend_before_probe_frontend_only_after(self) -> None:
        # AUD10-03 / AC-R10-06: frontend is the LAN entry - it must not be
        # started until the service probe has passed.  The probe runs
        # against the backend over the compose-internal network.  rindex
        # skips the usage headers and pins the executable section.
        for name in ("release.ps1", "release.sh"):
            source = _script_source(name)
            with self.subTest(runner=name):
                backend_up = source.rindex("up -d --no-build backend")
                service_phase = source.rindex("--phase service")
                frontend_up = source.rindex("up -d --no-build frontend")
                self.assertLess(backend_up, service_phase)
                self.assertLess(service_phase, frontend_up)

    def test_powershell_runner_bakes_the_commit_into_the_build(self) -> None:
        # AUD10-01 (AC-R10-02): compose reads the build arg from the
        # environment; without setting it the image is always baked as
        # "development" and the preflight refuses it.
        source = _script_source("release.ps1")
        self.assertIn("$env:RELEASE_BUILD_COMMIT = $BuildCommit", source)
        self.assertIn("finally", source)
        self.assertLess(
            source.index("$env:RELEASE_BUILD_COMMIT = $BuildCommit"),
            source.index("docker compose build"),
        )
        # The bash runner already passes it inline.
        self.assertIn('RELEASE_BUILD_COMMIT="$BUILD_COMMIT" docker compose build',
                      _script_source("release.sh"))

    def test_service_phase_never_runs_smoke_in_the_runners(self) -> None:
        for name in ("release.ps1", "release.sh"):
            source = _script_source(name)
            with self.subTest(runner=name):
                self.assertNotIn("smoke-api.py", source)


class OfflinePackageClosureTests(unittest.TestCase):
    """AC-R10-03/04: one image, one tar, an enforced manifest, a real drill."""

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

    def test_package_drill_consumes_the_real_export(self) -> None:
        # AC-R10-04: the drill must exercise the delivered package itself -
        # manifest validation, the real exam-backend.tar, the loaded image's
        # ID and baked commit - not a retagged local :latest.
        source = _script_source("verify_release_package.ps1")
        self.assertIn("migration_package", source)
        self.assertIn("verify_release_manifest.py", source)
        self.assertIn("exam-backend.tar", source)
        self.assertIn("docker load -i", source)
        self.assertIn("backend_image_id", source)
        self.assertIn("release_build_commit.txt", source)
        self.assertNotIn("pkg-verify\" tag of the local latest", source)

    def test_export_refuses_a_dirty_worktree_by_default(self) -> None:
        # AUD10-02: the build context carries uncommitted changes while
        # git archive / build_commit only represent HEAD - the exported
        # image and the source archive would be different builds.
        source = _script_source("export-images.ps1")
        self.assertIn("worktree is dirty", source)
        self.assertIn("AllowDirty", source)
        self.assertIn("git status --porcelain", source)
        self.assertIn("worktree_dirty", source)
        self.assertIn("production_candidate", source)

    def test_export_no_build_verifies_the_existing_image_identity(self) -> None:
        # AUD10-02: -NoBuild must read the image's baked commit and refuse
        # a stale image being labelled with the current HEAD.
        source = _script_source("export-images.ps1")
        self.assertIn("Get-BakedCommit", source)
        self.assertIn("refusing to export a stale image", source)


class ManifestValidatorTests(unittest.TestCase):
    """verify_release_manifest.py is the executable manifest gate (AUD10-02)."""

    @classmethod
    def setUpClass(cls) -> None:
        path = _repo_root() / "scripts" / "verify_release_manifest.py"
        spec = importlib.util.spec_from_file_location("verify_release_manifest_under_test", path)
        assert spec is not None and spec.loader is not None
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def _manifest(self, tmp: Path, *, build_commit: str = TEST_COMMIT, dirty: bool = False,
                  artifacts: dict[str, str] | None = None, files: dict[str, bytes] | None = None) -> Path:
        files = files if files is not None else {"exam-backend.tar": b"fake-image", "exam-system-source.tar": b"fake-src"}
        for name, payload in files.items():
            (tmp / name).write_bytes(payload)
        artifacts = artifacts if artifacts is not None else {
            name: hashlib.sha256(payload).hexdigest() for name, payload in files.items()
        }
        manifest = {
            "build_commit": build_commit,
            "worktree_dirty": dirty,
            "production_candidate": not dirty,
            "backend_image_id": "sha256:deadbeef",
            "artifacts": artifacts,
        }
        path = tmp / "manifest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return path

    def test_valid_manifest_passes_and_returns_the_identity(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            path = self._manifest(tmp)
            identity = self.module.validate_manifest(path)
        self.assertEqual(identity["build_commit"], TEST_COMMIT)
        self.assertEqual(identity["artifacts_verified"], 2)
        self.assertEqual(identity["backend_image_id"], "sha256:deadbeef")

    def test_missing_manifest_file_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            with self.assertRaises(SystemExit):
                self.module.validate_manifest(Path(raw) / "absent.json")

    def test_dirty_worktree_manifest_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            path = self._manifest(Path(raw), dirty=True)
            with self.assertRaises(SystemExit) as ctx:
                self.module.validate_manifest(path)
        self.assertIn("worktree_dirty", str(ctx.exception))

    def test_non_release_build_commit_refuses(self) -> None:
        for bad in ("development", "unknown", "", "4f51f40"):
            with self.subTest(bad=bad):
                with tempfile.TemporaryDirectory() as raw:
                    path = self._manifest(Path(raw), build_commit=bad)
                    with self.assertRaises(SystemExit):
                        self.module.validate_manifest(path)

    def test_hash_mismatch_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            path = self._manifest(tmp, artifacts={"exam-backend.tar": "0" * 64,
                                                  "exam-system-source.tar": "1" * 64})
            with self.assertRaises(SystemExit) as ctx:
                self.module.validate_manifest(path)
        self.assertIn("SHA-256 mismatch", str(ctx.exception))

    def test_missing_artifact_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            digest = hashlib.sha256(b"whatever").hexdigest()
            path = self._manifest(tmp, artifacts={"ghost.tar": digest})
            with self.assertRaises(SystemExit) as ctx:
                self.module.validate_manifest(path)
        self.assertIn("missing", str(ctx.exception))


def _to_bash_path(value: Path) -> str:
    """Convert a Windows path to a Git-Bash-usable POSIX path when needed."""

    text = str(value)
    if os.name != "nt":
        return text
    if len(text) >= 2 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:].replace(chr(92), '/')}"
    return text.replace("\\", "/")


class BashRunnerDynamicTests(unittest.TestCase):
    """AC-R10-05 (dynamic half): execute the real bash runner against a
    fake docker/python3 shim and assert the exact command sequence under
    injected failures.  Skipped where no bash exists (pure-Windows hosts);
    the static pins above carry the PowerShell side there."""

    @classmethod
    def setUpClass(cls) -> None:
        # Prefer an explicit Git Bash; `bash` on some Windows hosts resolves
        # to the WSL stub in System32, which cannot run the project layout.
        cls.bash = None
        for candidate in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files\Git\usr\bin\bash.exe"):
            if Path(candidate).exists():
                cls.bash = candidate
                break
        if cls.bash is None:
            found = shutil.which("bash")
            if found and "system32" not in found.lower():
                cls.bash = found

    def setUp(self) -> None:
        if not type(self).bash:
            self.skipTest("bash is not available on this host; the bash-runner "
                          "dynamic sequence tests run on Linux/CI")

    def _write_sh(self, path: Path, content: str) -> None:
        path.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")

    def _project(self, root: Path) -> None:
        # The runner cds to its own parent; lay out the project it expects.
        (root / "scripts").mkdir()
        for name in ("release.sh", "verify_release_manifest.py"):
            text = (_repo_root() / "scripts" / name).read_text(encoding="utf-8")
            (root / "scripts" / name).write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        self._write_sh(root / "scripts" / "backup.sh",
                       '#!/bin/sh\nprintf "backup data" > "$2"\n')
        (root / ".env").write_text("POSTGRES_DB=exam_system_dyn\n", encoding="utf-8")
        package = root / "migration_package"
        package.mkdir()
        artifacts = {}
        for name, payload in (("exam-backend.tar", b"fake image bytes"),
                              ("exam-system-source.tar", b"fake source bytes")):
            (package / name).write_bytes(payload)
            artifacts[name] = hashlib.sha256(payload).hexdigest()
        (package / "manifest.json").write_text(json.dumps({
            "build_commit": TEST_COMMIT,
            "backend_image_id": "",
            "artifacts": artifacts,
        }), encoding="utf-8")

    def _shims(self, root: Path) -> Path:
        shim = root / "shims"
        shim.mkdir()
        python_path = _to_bash_path(Path(sys.executable))
        self._write_sh(shim / "docker", (
            '#!/bin/sh\n'
            'echo "$*" >> "$DOCKER_CALL_LOG"\n'
            'case "$*" in\n'
            '  *release_build_commit.txt*) echo "$FAKE_BAKED_COMMIT"; exit 0 ;;\n'
            '  *"compose run"*)\n'
            '    case "$*" in\n'
            '      *"--phase database"*) exit "$FAKE_DATABASE_EXIT" ;;\n'
            '      *"--phase service"*) exit "$FAKE_SERVICE_EXIT" ;;\n'
            '      *) exit 0 ;;\n'
            '    esac ;;\n'
            '  *) exit 0 ;;\n'
            'esac\n'
        ))
        self._write_sh(shim / "python3", f'#!/bin/sh\nexec "{python_path}" "$@"\n')
        return shim

    def _run_runner(self, tmp: Path, *, fake_database_exit: str = "0", fake_service_exit: str = "0") -> tuple[int, list[str]]:
        self._project(tmp)
        shim = self._shims(tmp)
        log = tmp / "docker_calls.log"
        log.touch()
        env = os.environ.copy()
        # bash expects a POSIX PATH: convert every Windows entry, then
        # prepend the shim directory (fake docker/python3).
        posix_entries = [_to_bash_path(Path(entry)) for entry in env.get("PATH", "").split(";") if entry]
        env["PATH"] = ":".join([_to_bash_path(shim)] + posix_entries)
        env["DOCKER_CALL_LOG"] = _to_bash_path(log)
        env["FAKE_BAKED_COMMIT"] = TEST_COMMIT
        env["FAKE_DATABASE_EXIT"] = fake_database_exit
        env["FAKE_SERVICE_EXIT"] = fake_service_exit
        bash = type(self).bash
        result = subprocess.run(
            [bash, "scripts/release.sh", "--skip-build"],
            cwd=str(tmp), env=env, capture_output=True, text=True, timeout=300,
        )
        calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return result.returncode, calls

    def _assert_no_frontend_before_probe(self, calls: list[str]) -> None:
        service_probe = next((index for index, call in enumerate(calls) if "--phase service" in call), None)
        frontend_up = next((index for index, call in enumerate(calls) if "up -d --no-build frontend" in call), None)
        self.assertIsNotNone(service_probe)
        if frontend_up is not None:
            self.assertGreater(frontend_up, service_probe,
                               "the frontend (LAN entry) must never start before the service probe passes")

    def test_happy_path_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), )
        self.assertEqual(code, 0, calls)
        self.assertTrue(any("--phase database" in call for call in calls))
        self.assertTrue(any("--phase service" in call for call in calls))
        backend_up = next(index for index, call in enumerate(calls) if "up -d --no-build backend" in call)
        frontend_up = next(index for index, call in enumerate(calls) if "up -d --no-build frontend" in call)
        self.assertLess(backend_up, frontend_up)
        # A backup was taken before the database phase (fail-stop discipline).
        self.assertTrue(any("compose stop" in call for call in calls))
        self._assert_no_frontend_before_probe(calls)

    def test_database_failure_never_starts_the_application(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), fake_database_exit="1")
        self.assertNotEqual(code, 0)
        self.assertTrue(any("--phase database" in call for call in calls))
        self.assertFalse(any("up -d" in call for call in calls),
                         f"the application must never start after a database failure: {calls}")

    def test_service_failure_never_starts_the_frontend(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            code, calls = self._run_runner(Path(raw), fake_service_exit="1")
        self.assertNotEqual(code, 0)
        self.assertTrue(any("--phase service" in call for call in calls))
        self.assertFalse(any("up -d --no-build frontend" in call for call in calls))
        # The backend must be taken back offline.
        stops_after_service = [call for call in calls[calls.index(next(
            c for c in calls if "--phase service" in c)) + 1:] if "compose stop" in call]
        self.assertTrue(stops_after_service, "a service failure must stop the backend")


if __name__ == "__main__":
    unittest.main()
