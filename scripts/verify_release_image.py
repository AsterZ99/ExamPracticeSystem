"""Image-level release gate (AUD8-01 / R8-S0, extended for AUD11-02).

The audit found that ``release_check.py`` and its helper scripts never
entered the standard backend image: the compose build context was
``./backend``, so the root-level ``scripts/`` directory was silently left
out, and the dev container only worked because the files had been ``docker
cp``-ed into its writable layer.  Static source tests cannot catch that
class of regression, so this script does what they cannot:

1. build the backend image from the **repository root** context exactly the
   way ``docker compose build`` does (``-f backend/Dockerfile .``), baking
   the current HEAD commit via ``--build-arg RELEASE_BUILD_COMMIT``;
2. assert every release tool exists inside the image;
3. read the commit baked into ``/app/release_build_commit.txt`` and require
   it to be the expected full 40-hex commit - a ``development`` or stale
   identity fails the gate (AUD10-01/AC-R10-02: the audit showed the old
   gate passed a ``development`` image);
4. run ``uv run --no-sync python scripts/release_check.py --help`` inside the fresh
   image and require exit 0, proving the interpreter can import the project
   dependencies (the audit showed the bare system Python cannot).

AUD11-02 adds the frontend half on the *build host*: passing
``--frontend-image`` also builds ``frontend/`` with the same
``RELEASE_BUILD_COMMIT`` build arg and requires the built ``index.html`` and
``/usr/share/nginx/html/release_build_commit.txt`` to carry that commit -
the export package records the same two identities, so a stale frontend can
no longer ride along with a current backend.

Usage (any machine with Docker; no project dependencies needed)::

    python scripts/verify_release_image.py
    python scripts/verify_release_image.py --image my-tag --keep-image
    python scripts/verify_release_image.py --frontend-image exam-frontend:gate

Exit codes: ``0`` the image ships a runnable release toolset, ``1`` any
check failed, ``2`` Docker itself is unusable/missing.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = Path("backend/Dockerfile")
FRONTEND_CONTEXT = Path("frontend")

#: A release identity is a full git commit - the preflight inside
#: release_check.py refuses anything else (AUD10-01).
_COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40}$")

#: Files that MUST be in the image (AUD8-01: no docker cp, no writable-layer
#: patches).  Keep this list in sync with backend/Dockerfile.
REQUIRED_IMAGE_PATHS = (
    "scripts/release_check.py",
    "scripts/backfill_attempt_bank_snapshots.py",
    "scripts/backfill_answer_facts.py",
    "scripts/verify_answer_facts.py",
    "scripts/smoke-api.py",
    "scripts/bench_statistics.py",
    "scripts/seed_parity_fixture.py",
    "app/main.py",
    "alembic.ini",
    # The alembic *directory* itself: a COPY that flattens its contents into
    # /app leaves alembic.ini in place while breaking ``alembic upgrade``
    # (R8-S0c drill finding, see backend/Dockerfile).
    "alembic/env.py",
    "alembic/versions",
)

#: AUD11-02: the frontend image must carry a built page and its own baked
#: identity, otherwise "current backend + stale frontend" is unverifiable.
FRONTEND_COMMIT_PATH = "/usr/share/nginx/html/release_build_commit.txt"
REQUIRED_FRONTEND_PATHS = (
    "usr/share/nginx/html/index.html",
    "usr/share/nginx/html/release_build_commit.txt",
)

#: Settings requires these; the help run needs a syntactically valid set.
HELP_ENV = {
    "DATABASE_URL": "postgresql://gate:gate@localhost:5432/image_gate",
    "SECRET_KEY": "image-gate-secret-key-with-at-least-32-chars",
    "ADMIN_PASSWORD": "image-gate-password",
}


def _run(command: list[str], *, timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _check(name: str, ok: bool, detail: str, checks: list[dict[str, Any]]) -> None:
    checks.append({"check": name, "ok": bool(ok), "detail": detail[-2000:]})


def _git_head() -> str:
    """The commit the gate must see baked into the image (AUD10-01)."""

    result = _run(["git", "rev-parse", "HEAD"], timeout=30)
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def _baked_commit(image: str, path: str) -> str:
    run = _run(
        ["docker", "run", "--rm", "--entrypoint", "/bin/sh", image, "-c", f"cat {path}"],
        timeout=120,
    )
    return (run.stdout or "").strip() if run.returncode == 0 else ""


def run_gate(
    image_tag: str | None,
    keep_image: bool,
    skip_build: bool,
    expect_commit: str | None = None,
    frontend_image: str | None = None,
) -> tuple[int, dict[str, Any]]:
    expected_commit = (expect_commit or "").strip() or _git_head()
    if not _COMMIT_PATTERN.match(expected_commit):
        return 2, {
            "script": "verify_release_image",
            "passed": False,
            "error": (
                "cannot determine the expected build commit: pass --expect-commit "
                "(full 40-hex) or run inside a git checkout"
            ),
        }

    docker_missing = _run(["docker", "version", "--format", "{{.Server.Version}}"], timeout=60)
    if docker_missing.returncode != 0:
        return 2, {
            "script": "verify_release_image",
            "passed": False,
            "error": "docker is not usable: " + (docker_missing.stderr or docker_missing.stdout)[-500:],
        }

    checks: list[dict[str, Any]] = []
    built_here = False
    frontend_tag = frontend_image
    frontend_built_here = False
    if skip_build:
        if not image_tag:
            return 2, {"script": "verify_release_image", "passed": False, "error": "--image is required with --skip-build"}
        tag = image_tag
    else:
        tag = image_tag or f"exam-release-image-gate:{int(time.time())}"
        built_here = True
        build = _run(
            [
                "docker", "build",
                "--build-arg", f"RELEASE_BUILD_COMMIT={expected_commit}",
                "-f", str(DOCKERFILE), "-t", tag, ".",
            ],
            timeout=1800,
        )
        _check(
            "build_image_from_root_context",
            build.returncode == 0,
            build.stderr or build.stdout,
            checks,
        )
        if frontend_tag:
            frontend_build = _run(
                [
                    "docker", "build",
                    "--build-arg", f"RELEASE_BUILD_COMMIT={expected_commit}",
                    "-t", frontend_tag, str(FRONTEND_CONTEXT),
                ],
                timeout=1800,
            )
            _check(
                "build_frontend_image",
                frontend_build.returncode == 0,
                frontend_build.stderr or frontend_build.stdout,
                checks,
            )
            frontend_built_here = True

    if all(item["ok"] for item in checks):
        ls_args = ["docker", "run", "--rm", "--entrypoint", "ls", tag, *REQUIRED_IMAGE_PATHS]
        ls_run = _run(ls_args, timeout=120)
        _check(
            "release_tools_present_in_image",
            ls_run.returncode == 0,
            ls_run.stderr or ls_run.stdout,
            checks,
        )

        # AUD10-01/AC-R10-02: the gate must prove the image is the product of
        # this very commit - a "development" or stale baked identity fails.
        baked = _baked_commit(tag, "/app/release_build_commit.txt")
        _check(
            "baked_commit_matches_expectation",
            baked == expected_commit,
            f"expected {expected_commit}, baked {baked or '<unreadable>'!r}",
            checks,
        )

        env_flags: list[str] = []
        for key, value in HELP_ENV.items():
            env_flags += ["--env", f"{key}={value}"]
        help_run = _run(
            ["docker", "run", "--rm", *env_flags, tag,
             "uv", "run", "python", "scripts/release_check.py", "--help"],
            timeout=300,
        )
        _check(
            "release_check_help_runs_with_project_deps",
            help_run.returncode == 0 and "--expect-database" in (help_run.stdout or ""),
            (help_run.stderr or "") + (help_run.stdout or ""),
            checks,
        )

        if frontend_tag:
            # AUD11-02: the frontend half of the same build is verified here,
            # so the export package can record two matching identities.
            fe_ls = _run(
                ["docker", "run", "--rm", "--entrypoint", "ls", frontend_tag, *REQUIRED_FRONTEND_PATHS],
                timeout=120,
            )
            _check(
                "frontend_build_artifacts_present",
                fe_ls.returncode == 0,
                fe_ls.stderr or fe_ls.stdout,
                checks,
            )
            fe_baked = _baked_commit(frontend_tag, FRONTEND_COMMIT_PATH)
            _check(
                "frontend_baked_commit_matches_expectation",
                fe_baked == expected_commit,
                f"expected {expected_commit}, baked {fe_baked or '<unreadable>'!r}",
                checks,
            )

    passed = bool(checks) and all(item["ok"] for item in checks)
    report: dict[str, Any] = {
        "script": "verify_release_image",
        "passed": passed,
        "image": tag,
        "built_here": built_here,
        "expected_build_commit": expected_commit,
        "checks": checks,
    }
    if frontend_tag:
        report["frontend_image"] = frontend_tag
        report["frontend_built_here"] = frontend_built_here

    if not keep_image:
        if built_here:
            cleanup = _run(["docker", "rmi", "-f", tag], timeout=300)
            report["image_removed"] = cleanup.returncode == 0
        if frontend_tag and frontend_built_here:
            fe_cleanup = _run(["docker", "rmi", "-f", frontend_tag], timeout=300)
            report["frontend_image_removed"] = fe_cleanup.returncode == 0
    return (0 if passed else 1), report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Image-level release toolset gate (AUD8-01)")
    parser.add_argument("--image", default=None, help="use/build this image tag instead of a generated one")
    parser.add_argument("--keep-image", action="store_true", help="do not remove the image built by this run")
    parser.add_argument("--skip-build", action="store_true", help="check an existing image instead of building")
    parser.add_argument(
        "--expect-commit",
        default=None,
        help="the commit the image must be baked for (default: git rev-parse HEAD)",
    )
    parser.add_argument(
        "--frontend-image",
        default=None,
        help="also build/verify the frontend image with this tag (AUD11-02)",
    )
    parser.add_argument("--report-file", default=None, help="optional path for the JSON report")
    args = parser.parse_args(argv)

    try:
        exit_code, report = run_gate(
            args.image, args.keep_image, args.skip_build, args.expect_commit, args.frontend_image
        )
    except Exception as error:  # noqa: BLE001 - any harness failure is a gate failure
        report = {"script": "verify_release_image", "passed": False, "error": repr(error)}
        exit_code = 1
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    print(payload)
    if args.report_file:
        Path(args.report_file).write_text(payload + "\n", encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
