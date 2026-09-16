"""Image-level release gate (AUD8-01 / R8-S0).

The audit found that ``release_check.py`` and its helper scripts never
entered the standard backend image: the compose build context was
``./backend``, so the root-level ``scripts/`` directory was silently left
out, and the dev container only worked because the files had been ``docker
cp``-ed into its writable layer.  Static source tests cannot catch that
class of regression, so this script does what they cannot:

1. build the backend image from the **repository root** context exactly the
   way ``docker compose build`` does (``-f backend/Dockerfile .``);
2. assert every release tool exists inside the image;
3. run ``uv run python scripts/release_check.py --help`` inside the fresh
   image and require exit 0, proving the interpreter can import the project
   dependencies (the audit showed the bare system Python cannot).

Usage (any machine with Docker; no project dependencies needed)::

    python scripts/verify_release_image.py
    python scripts/verify_release_image.py --image my-tag --keep-image

Exit codes: ``0`` the image ships a runnable release toolset, ``1`` any
check failed, ``2`` Docker itself is unusable/missing.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = Path("backend/Dockerfile")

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


def run_gate(image_tag: str | None, keep_image: bool, skip_build: bool) -> tuple[int, dict[str, Any]]:
    docker_missing = _run(["docker", "version", "--format", "{{.Server.Version}}"], timeout=60)
    if docker_missing.returncode != 0:
        return 2, {
            "script": "verify_release_image",
            "passed": False,
            "error": "docker is not usable: " + (docker_missing.stderr or docker_missing.stdout)[-500:],
        }

    checks: list[dict[str, Any]] = []
    built_here = False
    if skip_build:
        if not image_tag:
            return 2, {"script": "verify_release_image", "passed": False, "error": "--image is required with --skip-build"}
        tag = image_tag
    else:
        tag = image_tag or f"exam-release-image-gate:{int(time.time())}"
        built_here = True
        build = _run(["docker", "build", "-f", str(DOCKERFILE), "-t", tag, "."], timeout=1800)
        _check(
            "build_image_from_root_context",
            build.returncode == 0,
            build.stderr or build.stdout,
            checks,
        )

    if all(item["ok"] for item in checks):
        ls_args = ["docker", "run", "--rm", "--entrypoint", "ls", tag, *REQUIRED_IMAGE_PATHS]
        ls_run = _run(ls_args, timeout=120)
        _check(
            "release_tools_present_in_image",
            ls_run.returncode == 0,
            ls_run.stderr or ls_run.stdout,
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

    passed = bool(checks) and all(item["ok"] for item in checks)
    report = {
        "script": "verify_release_image",
        "passed": passed,
        "image": tag,
        "built_here": built_here,
        "checks": checks,
    }

    if built_here and not keep_image:
        cleanup = _run(["docker", "rmi", "-f", tag], timeout=300)
        report["image_removed"] = cleanup.returncode == 0
    return (0 if passed else 1), report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Image-level release toolset gate (AUD8-01)")
    parser.add_argument("--image", default=None, help="use/build this image tag instead of a generated one")
    parser.add_argument("--keep-image", action="store_true", help="do not remove the image built by this run")
    parser.add_argument("--skip-build", action="store_true", help="check an existing image instead of building")
    parser.add_argument("--report-file", default=None, help="optional path for the JSON report")
    args = parser.parse_args(argv)

    try:
        exit_code, report = run_gate(args.image, args.keep_image, args.skip_build)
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
