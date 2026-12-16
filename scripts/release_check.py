"""Fail-stop release orchestration for the 014 -> head upgrade (AUD7-02, AUD8-02).

The tool is split into two explicit, fail-stop phases so the database-side
orchestration is never presented as a complete release check:

* ``--phase database`` (default) - the pre-start phase, run against a stopped
  application from a one-off container (``docker compose run --rm
  release-check ...``), in order, stopping at the first failure:

  0. build-identity preflight (AUD10-01) - reads the commit baked into the
     running image (``/app/release_build_commit.txt``) and requires it to
     equal ``--build-commit`` *before* ``create_engine``, Alembic or any
     backfill can run; ``development``/``unknown``/empty values and
     anything that is not a full 40-hex commit are refused (exit 3,
     zero database access);
  1. prechecks - connected-database verification (``current_database()``
     against ``--expect-database``), exact start revision (``014`` unless
     ``--expect-revision`` says otherwise), free disk space, the duplicate
     ``attempts.session_id`` precheck migration 024 refuses (counted in SQL,
     bounded sample only), all *before* anything is written;
  2. ``alembic upgrade head``;
  3. Attempt bank-snapshot backfill, dry-run first - a dry-run that would
     breach ``--max-unresolved`` stops the run **before** the real pass
     writes anything (AUD8-02);
  4. ``answer_facts`` backfill (exam + practice);
  5. the read-only legacy/facts parity verifier;
  6. final revision check (``current == head``).

* ``--phase service`` - the post-start phase, run after the application
  containers are up: a **strictly read-only production probe** (AUD9-01).
  The full ``smoke-api.py`` business chain is a development/isolated-replica
  regression that writes business rows and reorders question banks - it must
  never run against production and is no longer part of this phase.  The
  probe instead: rejects unauthenticated access (401), authenticates the
  administrator (``POST /users/login`` is a pure-read endpoint - no
  ``last_login``/``token_version`` write), reads the release identity
  endpoint and binds it to ``--expect-database`` / head revision /
  ``--build-commit`` (mismatches refuse with exit 3, AUD9-03), and finally
  exercises a bounded set of read-only list endpoints.  The probe issues
  *zero* business writes; ``PROBE_REQUEST_CONTRACT`` pins the exact request
  surface and is audited by tests (AC-R9-01).  Chromium E2E remains a
  documented release gate (R9-S3) and the report says so explicitly.

Every step contributes a bounded JSON report; failing steps carry their
partial report (duplicate samples, unresolved ids, verifier diffs) so the
operator can act on them (AUD8-02).  The whole run prints one JSON document
and returns

* ``0`` - every step of the phase passed,
* ``1`` - a step failed (the report names the failing step, reason and any
  bounded diagnostic payload),
* ``3`` - a guard refused to run (wrong/missing ``--expect-database``,
  non-PostgreSQL target, missing ``--confirm-backup-taken``, missing build
  identity, or a service-phase target whose identity does not match).

Argument validation failures exit ``2`` via argparse; negative thresholds
are refused instead of silently disabling a gate (AUD8-02).

The tool never deletes, merges or rewrites business rows: backfills are
additive and idempotent, and a refused precheck leaves the database exactly
as it was.  Any non-zero exit means the application must NOT be started on
this database until the report's failing step is resolved.

Usage (one-off container from the project directory, reports persist on the
host under ``./release-reports/``)::

    docker compose run --rm release-check uv run --no-sync python scripts/release_check.py \
        --phase database \
        --expect-database <exact database name> \
        --confirm-backup-taken \
        --report-file /reports/release-database.json

    # after `docker compose up -d backend frontend` (strictly read-only:
    # the full smoke-api.py chain must only ever run against an isolated
    # replica, never production - AUD9-01):
    docker compose run --rm release-check uv run --no-sync python scripts/release_check.py \
        --phase service \
        --expect-database <exact database name> \
        --build-commit <commit of the loaded release image> \
        --base-url http://backend:8000/api/v1 \
        --report-file /reports/release-service.json

``--expect-database`` must match the connected database exactly; the match
is case-sensitive and verified twice - against the URL-parsed name in the
guard and against ``current_database()`` after connecting (AUD8-02).

The build identity is verified against the *running image* in both phases
(AUD10-01): the lane may only execute inside the very build it releases,
so a wrong or stale image is refused before the database phase can touch
the production database - not discovered afterwards by the service probe.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if not BACKEND_DIR.exists() and (Path("/app") / "app").exists():
    BACKEND_DIR = Path("/app")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from alembic.script import ScriptDirectory  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app.core.config import settings  # noqa: E402

# Bounded-report limits.  A production release report must stay readable and
# must not enumerate unbounded identity data (AUD5-05 conventions).
DUPLICATE_SAMPLE_LIMIT = 10
DIFF_SAMPLE_LIMIT = 100

#: The documented upgrade lane starts at the production revision 014.
DEFAULT_EXPECTED_START_REVISION = "014"

#: The production probe authenticates with this account.  ``POST /users/login``
#: is a pure-read endpoint (no ``last_login`` or ``token_version`` write), so
#: authenticating leaves zero persistent state behind (AUD9-01).
PROBE_ADMIN_USERNAME = "admin"
PROBE_TIMEOUT_SECONDS = 10
PROBE_BODY_LIMIT_BYTES = 65536
#: Bounded startup wait for the service phase (Q50).  ``docker compose up -d``
#: returns as soon as the container is created, while the application may still be
#: resolving dependencies and running migrations before it binds its port - measured
#: on the release host as ~13 s cold vs ~2 s warm for the same image.  The probe
#: therefore retries a *transport* failure until this budget is exhausted.  The
#: acceptance criterion is unchanged (a reachable API must still answer 401) and no
#: LAN entry is opened while waiting.
READY_WAIT_SECONDS = 60
READY_POLL_INTERVAL_SECONDS = 1

#: The read-only list surface must stay bounded: a bank list beyond this is
#: either a seeding accident or a truncated body and fails the probe instead
#: of being accepted on the strength of an HTTP 200 (AUD10-04).
PROBE_MAX_BANKS = 100

#: AUD10-01: the release lane is only allowed to run inside the image it
#: verifies.  The Dockerfile bakes the build commit into this file; the
#: preflight reads it before any database access and refuses anything that
#: is not a full, non-development commit identity.
RELEASE_COMMIT_PATH = Path("/app/release_build_commit.txt")
_NON_RELEASE_IDENTITIES = frozenset({"", "development", "unknown"})
_COMMIT_PATTERN = re.compile(r"^[0-9a-f]{40}$")

#: The exact request surface of the production probe (AUD9-01 / AC-R9-01).
#: Every entry is strictly read-only at the endpoint level; the login POST is
#: a pure-read authentication.  Nothing else - no settings, imports, exam
#: submissions, feedback, notifications or password changes - may be called.
#: The tests audit every outgoing probe request against this contract.
PROBE_REQUEST_CONTRACT: tuple[tuple[str, str], ...] = (
    ("GET", "/questions"),               # unauthenticated, must answer 401
    ("POST", "/users/login"),            # pure-read authentication
    ("GET", "/about/release-identity"),  # identity binding
    ("GET", "/users/me"),                # admin token works
    ("GET", "/banks"),                   # bounded business list
    ("GET", "/about/health"),            # admin health surface
)

EXIT_OK = 0
EXIT_STEP_FAILED = 1
EXIT_GUARD_REFUSED = 3

PHASE_DATABASE = "database"
PHASE_SERVICE = "service"

#: AUD8-02: a database-only run must not be presented as a complete release
#: check.  The service phase adds the identity-bound read-only probe;
#: Chromium E2E is the documented remaining gap and is tracked by R9-S3.
PHASE_NOTE = (
    "phase 'database' covers migrations/backfills/parity only; run "
    "--phase service after starting the application (identity-bound "
    "read-only probe); Chromium E2E remains a documented release gate "
    "tracked by R9-S3"
)
SERVICE_PHASE_NOTE = (
    "phase 'service' is a strictly read-only production probe: unauthenticated "
    "401, admin login (pure-read), release-identity binding and bounded "
    "read-only lists. The full smoke-api.py chain writes business rows and "
    "must only ever run against an isolated replica; Chromium E2E remains a "
    "documented release gate tracked by R9-S3"
)


class _StepFailure(Exception):
    """Raised to stop the run at the first failing step.

    ``report`` carries the bounded diagnostic payload computed before the
    failure (duplicate samples, unresolved ids, verifier diffs) so the final
    JSON report is actionable instead of a prose-only reason (AUD8-02).
    """

    def __init__(self, reason: str, report: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.report: dict[str, Any] = report or {}


class _IdentityMismatch(Exception):
    """The service-phase target is not the instance the operator named.

    Raised after the probe reads ``/about/release-identity`` and finds a
    different database, an unexpected revision or a different build commit.
    Like a guard refusal this is a *refusal*, not a failed probe step: the
    run stops with exit 3 and zero writes (AUD9-03 / AC-R9-02).
    """

    def __init__(self, reason: str, report: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.report: dict[str, Any] = report or {}


def _bounded_sample(sample: list[Any], total: int, limit: int = DUPLICATE_SAMPLE_LIMIT) -> dict[str, Any]:
    return {
        "sample": sample[:limit],
        "total": int(total),
        "truncated": int(total) > limit,
    }


def _alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def _current_revision(connection: Any) -> str | None:
    return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


def _head_revision() -> str:
    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def _read_baked_commit(path: Path = RELEASE_COMMIT_PATH) -> str | None:
    """Read the build commit baked into the running image (AUD10-01).

    ``None`` means the file is missing - i.e. the tool is NOT running inside
    a release build, which is itself a refusal for the release lane.
    """

    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _is_release_commit(value: object) -> bool:
    """A release identity is a full 40-hex commit - never a placeholder."""

    return bool(
        isinstance(value, str)
        and value.lower() not in _NON_RELEASE_IDENTITIES
        and _COMMIT_PATTERN.match(value)
    )


def _guard_build_identity(args: argparse.Namespace) -> tuple[str | None, dict[str, Any]]:
    """AUD10-01 / AC-R10-01: verify the *running image* before any write.

    Both phases run inside the release-check container, which by the
    single-image compose (AUD9-02) is the very image the lane releases.
    Reading the commit baked into ``/app/release_build_commit.txt`` and
    comparing it to ``--build-commit`` proves - before ``create_engine``,
    Alembic or any backfill executes, and before the probe sends its first
    request - that the tool is running the build it was pointed at.  A
    mismatch, a missing file, or a ``development``/``unknown``/short value
    refuses with exit 3 and zero database access.
    """

    baked = _read_baked_commit()
    expected = (args.build_commit or "").strip()
    evidence: dict[str, Any] = {
        "commit_file": str(RELEASE_COMMIT_PATH),
        "expected_build_commit": expected or None,
        "actual_baked_commit": baked,
    }
    if not _is_release_commit(baked):
        return (
            "release_check is not running inside a release build: "
            f"{RELEASE_COMMIT_PATH} is missing or carries a non-release "
            f"identity ({baked!r}); refusing before any database access "
            "(AUD10-01)",
            evidence,
        )
    if not _is_release_commit(expected):
        return (
            "--build-commit must be the full 40-hex commit of this release "
            f"image; got {expected!r} (AUD10-01)",
            evidence,
        )
    if baked != expected:
        return (
            f"the running image was baked for commit {baked!r} but the lane "
            f"was started for {expected!r}; refusing before any database "
            "access - the image must come from one build with the source and "
            "the manifest (AUD10-01)",
            evidence,
        )
    return None, evidence


def _guard(args: argparse.Namespace) -> str | None:
    """Return a refusal reason, or ``None`` when the run may proceed.

    * database phase: the PostgreSQL-only, exact-name and backup-confirmed
      guards (the phase is about to write to that database).
    * service phase: the build identity must be provided - the phase binds
      the probed instance to this exact commit and must never run with an
      unknown one (AUD9-03).  It never opens a database connection, so the
      database guards do not apply; the *server-side* identity is verified
      live via the release-identity endpoint instead.
    """

    url = make_url(settings.DATABASE_URL)
    if not url.drivername.startswith("postgresql"):
        return (
            f"release_check targets PostgreSQL only (got driver {url.drivername!r}); "
            "the production upgrade lane is PostgreSQL-specific"
        )
    if args.phase == PHASE_SERVICE:
        if not (args.build_commit or "").strip():
            return (
                "--build-commit (or RELEASE_BUILD_COMMIT) is required for --phase service: "
                "the probe refuses to start without knowing which build it must bind to "
                "(AUD9-03)"
            )
        return None
    database_name = url.database
    if not database_name:
        return "DATABASE_URL does not contain a database name to verify"
    if args.expect_database != database_name:
        return (
            f"--expect-database {args.expect_database!r} does not match the DATABASE_URL "
            f"database {database_name!r}; refusing to run against an unexpected database"
        )
    if not args.confirm_backup_taken:
        return (
            "--confirm-backup-taken is required: take and verify a database backup "
            "before any migration, then re-run with this flag (AUD7-02)"
        )
    return None


def _step_prechecks(
    engine: Any,
    min_free_bytes: int,
    expect_revision: str,
    expect_database: str,
) -> dict[str, Any]:
    with engine.connect() as connection:
        connected_database = connection.execute(text("SELECT current_database()")).scalar()
        current = _current_revision(connection)
        # Count duplicate groups in SQL and fetch only a bounded sample: the
        # old query pulled every duplicate group into Python before the
        # report was truncated (AUD8-02).
        duplicate_total = int(
            connection.execute(
                text(
                    "SELECT COUNT(*) FROM ("
                    "SELECT 1 FROM attempts WHERE session_id IS NOT NULL "
                    "GROUP BY session_id HAVING COUNT(*) > 1"
                    ") AS groups"
                )
            ).scalar()
            or 0
        )
        duplicate_sample = [
            {"session_id": int(session_id), "attempt_count": int(count)}
            for session_id, count in connection.execute(
                text(
                    "SELECT session_id, COUNT(*) FROM attempts "
                    "WHERE session_id IS NOT NULL "
                    "GROUP BY session_id HAVING COUNT(*) > 1 ORDER BY session_id "
                    f"LIMIT {DUPLICATE_SAMPLE_LIMIT}"
                )
            ).all()
        ]
    # The disk check covers the filesystem this process runs on (the backend
    # container).  The database host's own capacity must be covered by the
    # backup/maintenance procedure; release_check can only attest its own side.
    free_bytes = shutil.disk_usage("/").free
    report: dict[str, Any] = {
        "current_database": connected_database,
        "expect_database": expect_database,
        "current_revision": current,
        "expected_start_revision": expect_revision,
        "head_revision": _head_revision(),
        "duplicate_session_ids": _bounded_sample(duplicate_sample, duplicate_total),
        "free_bytes": int(free_bytes),
        "min_free_bytes": int(min_free_bytes),
    }
    if connected_database != expect_database:
        raise _StepFailure(
            f"connected to database {connected_database!r} but --expect-database named "
            f"{expect_database!r}; the URL check passed, the server-side name did not "
            "(AUD8-02)",
            report,
        )
    if current != expect_revision:
        raise _StepFailure(
            f"the documented upgrade lane starts at revision {expect_revision!r} but the "
            f"database is at {current!r}; point --expect-revision at the actual start "
            "revision only after an explicit operator decision (AUD8-02)",
            report,
        )
    if duplicate_total:
        raise _StepFailure(
            "duplicate attempts.session_id precheck failed; run the documented "
            "reconciliation (set the redundant attempt's session_id to NULL, never "
            "merge scores) before upgrading",
            report,
        )
    if free_bytes < min_free_bytes:
        raise _StepFailure(
            f"only {free_bytes} bytes free on the application filesystem "
            f"(minimum {min_free_bytes}); free space before upgrading",
            report,
        )
    return report


def _step_alembic_upgrade() -> dict[str, Any]:
    command.upgrade(_alembic_config(), "head")
    return {"upgraded_to": "head"}


def _step_backfill_bank_snapshots(batch_size: int, max_unresolved: int) -> dict[str, Any]:
    import backfill_attempt_bank_snapshots as snapshot_backfill

    # Dry-run first: a dry-run that would breach the threshold must stop the
    # run *before* the real pass writes anything (AUD8-02).  ``max_unresolved``
    # is always >= 0, so the gate can no longer be silently disabled.
    dry_run_report = snapshot_backfill.run(batch_size, 0, True)
    if int(dry_run_report.get("unresolved", 0)) > max_unresolved:
        raise _StepFailure(
            f"dry-run bank-snapshot backfill would leave {dry_run_report['unresolved']} "
            f"unresolved attempts (threshold {max_unresolved}); nothing was written - "
            "resolve the attempts listed in dry_run.unresolved_ids first (AUD8-02)",
            {"max_unresolved": max_unresolved, "stage": "dry_run", "dry_run": dry_run_report},
        )
    real_report = snapshot_backfill.run(batch_size, 0, False)
    report: dict[str, Any] = {
        "dry_run": dry_run_report,
        "run": real_report,
        "max_unresolved": max_unresolved,
    }
    if int(real_report.get("unresolved", 0)) > max_unresolved:
        raise _StepFailure(
            f"bank-snapshot backfill left {real_report['unresolved']} unresolved attempts "
            f"(threshold {max_unresolved}); review unresolved_ids in the report",
            report,
        )
    return report


def _step_backfill_answer_facts(batch_size: int) -> dict[str, Any]:
    import backfill_answer_facts as facts_backfill

    report: dict[str, Any] = {}
    for kind in ("exam", "practice"):
        started = time.perf_counter()
        processed, upserted, last_id = facts_backfill._run(kind, batch_size, 0)
        report[kind] = {
            "processed": int(processed),
            "upserted": int(upserted),
            "last_id": int(last_id),
            "seconds": round(time.perf_counter() - started, 3),
        }
    return report


def _step_verify() -> dict[str, Any]:
    import verify_answer_facts as verifier

    argv_backup = sys.argv
    stdout_backup = sys.stdout
    sys.argv = ["verify_answer_facts", "--max-diffs", str(DIFF_SAMPLE_LIMIT)]
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            exit_code = verifier.main()
    finally:
        sys.argv = argv_backup
        sys.stdout = stdout_backup
    try:
        parsed = json.loads(captured.getvalue())
    except json.JSONDecodeError:
        parsed = {"raw_output_bytes": len(captured.getvalue().encode())}
    if exit_code != 0:
        # The verifier report is already bounded (AUD5-05); keeping it in the
        # failure payload makes the differences actionable (AUD8-02).
        raise _StepFailure("parity verifier reported differences; see the verifier report", {"verifier": parsed})
    return {"verifier": parsed}


def _step_final_revision(engine: Any) -> dict[str, Any]:
    with engine.connect() as connection:
        current = _current_revision(connection)
        head = _head_revision()
    if current != head:
        raise _StepFailure(
            f"final revision check failed: current={current!r} head={head!r}",
            {"current_revision": current, "head_revision": head},
        )
    return {"current_revision": current, "head_revision": head}


def _step_api_reachable(
    base_url: str,
    *,
    wait_seconds: int = READY_WAIT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """The unauthenticated API probe must be answered with 401 (AUD8-02).

    ``wait_seconds`` absorbs the container-startup race documented on
    ``READY_WAIT_SECONDS``: only a *transport* failure is retried, and any real
    answer is judged immediately - an answering-but-unhealthy 5xx is a finding,
    not a startup delay.  The verdict is unchanged (401, else failure) and
    nothing is opened while waiting, so the traffic gate keeps its meaning
    (AUD11-03/Q50).
    """

    url = base_url.rstrip("/") + "/questions"
    deadline = clock() + max(0, wait_seconds)
    attempts = 0
    last_error = ""
    while True:
        attempts += 1
        try:
            status, _body = _probe_request("GET", url)
            break
        except _StepFailure as exc:
            last_error = str(exc)
            if clock() >= deadline:
                raise _StepFailure(
                    f"{last_error}; the API never became reachable within "
                    f"{wait_seconds}s ({attempts} attempt(s) from the release lane)",
                    {"url": url, "attempts": attempts, "wait_seconds": wait_seconds},
                ) from exc
            sleep(READY_POLL_INTERVAL_SECONDS)
    report: dict[str, Any] = {
        "url": url,
        "status": int(status),
        "expected_status": 401,
        "attempts": attempts,
    }
    if int(status) != 401:
        raise _StepFailure(
            f"GET {url} returned {status}, expected 401: the unauthenticated probe "
            "must be rejected by a healthy API",
            report,
        )
    return report


def _probe_request(
    method: str,
    url: str,
    *,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
    timeout: int = PROBE_TIMEOUT_SECONDS,
) -> tuple[int, dict[str, Any] | None]:
    """The single HTTP entry of the production service probe.

    Every outgoing probe request goes through here, which is what makes the
    request surface auditable: the tests intercept this one function and
    pin the method/path set to ``PROBE_REQUEST_CONTRACT`` (AC-R9-01).
    Response bodies are bounded by ``PROBE_BODY_LIMIT_BYTES``.
    """

    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - operator-provided URL
            status = response.status
            body = response.read(PROBE_BODY_LIMIT_BYTES)
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            body = exc.read(PROBE_BODY_LIMIT_BYTES)
        except OSError:
            body = b""
    except OSError as exc:
        raise _StepFailure(
            f"{method} {url} not reachable: {exc}; start the application containers first",
            {"url": url},
        ) from exc
    parsed: dict[str, Any] | None = None
    if body:
        try:
            parsed = json.loads(body.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            # A parse failure at this size means the body was cut off by the
            # read limit (or is not JSON at all); mark it so callers can
            # refuse a truncated view instead of trusting it (AUD10-04).
            parsed = {"raw_bytes": len(body), "body_truncated": True}
    return int(status), parsed


def _step_probe_login(base_url: str) -> dict[str, Any]:
    """Authenticate the administrator and carry the token forward.

    ``POST /users/login`` is a pure-read endpoint: it neither writes
    ``last_login`` nor bumps ``token_version`` (AUD9-01).  A forced
    first-login password change is reported and fails the probe with an
    explicit reason - unlike the full smoke, the probe NEVER clears
    ``must_change_password``; the operator completes the change first and
    re-runs the phase.
    """

    password = os.environ.get("ADMIN_PASSWORD")
    if not password:
        raise _StepFailure(
            "ADMIN_PASSWORD must be set for the service probe (the probe "
            "authenticates as the administrator but never writes anything)",
            {"base_url": base_url},
        )
    url = base_url.rstrip("/") + "/users/login"
    status, body = _probe_request(
        "POST", url, payload={"username": PROBE_ADMIN_USERNAME, "password": password}
    )
    report: dict[str, Any] = {
        "url": url,
        "status": int(status),
        "must_change_password": bool(isinstance(body, dict) and body.get("must_change_password")),
    }
    if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
        raise _StepFailure(
            f"admin login at {url} returned {status}; the probe needs the "
            "administrator account to verify the release identity",
            report,
        )
    if report["must_change_password"]:
        raise _StepFailure(
            "the administrator is still in the forced first-login password-change "
            "state; complete the password change, then re-run --phase service "
            "(the probe never changes passwords on production)",
            report,
        )
    return {**report, "token": str(body["access_token"])}


def _step_probe_identity(
    base_url: str, token: str, expect_database: str, build_commit: str
) -> dict[str, Any]:
    """Bind the probed instance to the operator's expectations (AUD9-03).

    The identity endpoint is strictly read-only and returns the connected
    database name, the current Alembic revision and the immutable build
    commit baked into the image.  Any mismatch is an ``_IdentityMismatch``:
    the run refuses with exit 3 and zero writes (AC-R9-02).
    """

    url = base_url.rstrip("/") + "/about/release-identity"
    status, body = _probe_request("GET", url, token=token)
    report: dict[str, Any] = {
        "url": url,
        "status": int(status),
        "expect_database": expect_database,
        "expected_revision": _head_revision(),
        "build_commit": build_commit,
        "identity": body if isinstance(body, dict) else None,
    }
    if status != 200 or not isinstance(body, dict):
        raise _StepFailure(
            f"GET {url} returned {status}; the release image must ship the "
            "identity endpoint (AUD9-03)",
            report,
        )
    database = body.get("database") or {}
    backend = body.get("backend") or {}
    actual_db = database.get("name")
    actual_revision = database.get("revision")
    actual_commit = backend.get("build_commit")
    report.update({
        "actual_database": actual_db,
        "actual_revision": actual_revision,
        "actual_build_commit": actual_commit,
    })
    if actual_db != expect_database:
        raise _IdentityMismatch(
            f"the probed instance serves database {actual_db!r} but the release lane "
            f"was run for {expect_database!r}; refusing with zero writes (AUD9-03)",
            report,
        )
    if actual_revision != report["expected_revision"]:
        raise _IdentityMismatch(
            f"the probed instance is at Alembic revision {actual_revision!r} but the "
            f"release lane requires {report['expected_revision']!r}; refusing with "
            "zero writes (AUD9-03)",
            report,
        )
    if not actual_commit or actual_commit != build_commit:
        raise _IdentityMismatch(
            f"the probed instance reports build commit {actual_commit!r} but the lane "
            f"was started for {build_commit!r}; source, image and database phase must "
            "come from one build (AUD9-03)",
            report,
        )
    return report


def _step_probe_read_only(base_url: str, token: str) -> dict[str, Any]:
    """Exercise the bounded read-only surface of the live application.

    Every endpoint here is a GET on an administrator-only read view; the
    probe never calls any write, import, settings or deletion endpoint
    (AUD9-01).  HTTP 200 alone is not acceptance (AUD10-04): the response
    must be complete (never truncated by the body limit), the health view
    must report ``healthy``, the token must authenticate the administrator
    and the bank list must stay within ``PROBE_MAX_BANKS``.
    """

    checks: list[dict[str, Any]] = []
    for path in ("/users/me", "/banks", "/about/health"):
        url = base_url.rstrip("/") + path
        status, body = _probe_request("GET", url, token=token)
        entry: dict[str, Any] = {"method": "GET", "path": path, "status": int(status)}
        if status != 200:
            raise _StepFailure(
                f"read-only probe GET {path} returned {status}; the application "
                "must serve its admin read views after a release",
                {"checks": checks, "failed": entry},
            )
        if isinstance(body, dict) and body.get("body_truncated"):
            raise _StepFailure(
                f"read-only probe GET {path} returned a response larger than the "
                f"{PROBE_BODY_LIMIT_BYTES}-byte probe limit; refusing to accept a "
                "truncated view as evidence (AUD10-04)",
                {"checks": checks, "failed": entry},
            )
        if path == "/users/me":
            entry["username_is_admin"] = bool(isinstance(body, dict) and body.get("role") == "admin")
            if not entry["username_is_admin"]:
                raise _StepFailure(
                    "the probe token does not authenticate the administrator; the "
                    "service probe must run as the admin account it authenticated "
                    "with (AUD10-04)",
                    {"checks": checks, "failed": entry},
                )
        elif path == "/banks":
            if not isinstance(body, list):
                raise _StepFailure(
                    "GET /banks did not return a JSON list; a truncated or "
                    "unexpected payload cannot evidence a healthy read path "
                    "(AUD10-04)",
                    {"checks": checks, "failed": entry},
                )
            entry["bank_count"] = len(body)
            entry["items"] = None
            if len(body) > PROBE_MAX_BANKS:
                raise _StepFailure(
                    f"GET /banks returned {len(body)} banks (limit "
                    f"{PROBE_MAX_BANKS}); the read surface must stay bounded "
                    "(AUD10-04)",
                    {"checks": checks, "failed": entry},
                )
        elif path == "/about/health":
            entry["health_status"] = body.get("status") if isinstance(body, dict) else None
            if entry["health_status"] != "healthy":
                raise _StepFailure(
                    f"/about/health reports status={entry['health_status']!r}; the "
                    "application must be healthy after a release (AUD10-04)",
                    {"checks": checks, "failed": entry},
                )
        checks.append(entry)
    return {"checks": checks, "write_requests": 0}


def run_release_check(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    # The most frontal guard (AUD10-01): the running image itself must be
    # the build the lane names - checked before _guard, before create_engine
    # and before any probe request leaves the process.
    identity_refusal, identity_evidence = _guard_build_identity(args)
    refusal = identity_refusal or _guard(args)
    if refusal is not None:
        return EXIT_GUARD_REFUSED, {
            "passed": False,
            "phase": args.phase,
            "refusal": refusal,
            **identity_evidence,
            "expect_database": args.expect_database,
            "confirm_backup_taken": args.confirm_backup_taken,
            "build_commit": args.build_commit,
        }

    engine: Any = None
    steps: list[dict[str, Any]] = []
    passed = True
    refused = False
    try:
        if args.phase == PHASE_DATABASE:
            engine = create_engine(settings.DATABASE_URL)
            plan = (
                (
                    "prechecks",
                    lambda: _step_prechecks(engine, args.min_free_bytes, args.expect_revision, args.expect_database),
                ),
                ("alembic_upgrade", _step_alembic_upgrade),
                (
                    "backfill_attempt_bank_snapshots",
                    lambda: _step_backfill_bank_snapshots(args.batch_size, args.max_unresolved),
                ),
                ("backfill_answer_facts", lambda: _step_backfill_answer_facts(args.batch_size)),
                ("verify_parity", _step_verify),
                ("final_revision", lambda: _step_final_revision(engine)),
            )
        else:
            token_holder: dict[str, str] = {}
            plan = (
                (
                    "api_reachable",
                    lambda: _step_api_reachable(
                        args.base_url, wait_seconds=args.wait_ready_seconds
                    ),
                ),
                ("probe_login", lambda: _step_probe_login(args.base_url)),
                (
                    "probe_identity",
                    lambda: _step_probe_identity(
                        args.base_url,
                        token_holder.get("token", ""),
                        args.expect_database,
                        args.build_commit,
                    ),
                ),
                ("probe_read_only", lambda: _step_probe_read_only(args.base_url, token_holder["token"])),
            )
        for name, function in plan:
            started = time.perf_counter()
            entry: dict[str, Any] = {"step": name}
            try:
                result = function()
                if name == "probe_login":
                    token_holder["token"] = result["token"]
                    result = {k: v for k, v in result.items() if k != "token"}
                entry["report"] = result
                entry["status"] = "ok"
            except _IdentityMismatch as exc:
                entry["status"] = "refused"
                entry["reason"] = str(exc)
                if exc.report:
                    entry["report"] = exc.report
                passed = False
                refused = True
            except _StepFailure as exc:
                entry["status"] = "failed"
                entry["reason"] = str(exc)
                if exc.report:
                    # Keep the pre-failure diagnostic payload actionable.
                    entry["report"] = exc.report
                passed = False
            except Exception as exc:  # the report must name any failure
                entry["status"] = "failed"
                entry["reason"] = f"{type(exc).__name__}: {exc}"
                passed = False
            entry["seconds"] = round(time.perf_counter() - started, 3)
            steps.append(entry)
            if not passed:
                break  # fail-stop: no step runs after the first failure
    finally:
        if engine is not None:
            engine.dispose()

    report = {
        "passed": passed,
        "phase": args.phase,
        "phase_note": PHASE_NOTE if args.phase == PHASE_DATABASE else SERVICE_PHASE_NOTE,
        "steps": steps,
        "failed_step": next((entry["step"] for entry in steps if entry["status"] != "ok"), None),
        "expect_database": args.expect_database,
        "expected_start_revision": args.expect_revision,
        "build_commit": args.build_commit,
        # AUD10-01: the report records the *verified* identity pair, not
        # just the caller-provided string.
        "expected_build_commit": identity_evidence["expected_build_commit"],
        "actual_baked_commit": identity_evidence["actual_baked_commit"],
    }
    if refused:
        report["refusal"] = "the service-phase target does not match the release lane identity (AUD9-03)"
        return EXIT_GUARD_REFUSED, report
    return (EXIT_OK if passed else EXIT_STEP_FAILED), report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--phase",
        choices=(PHASE_DATABASE, PHASE_SERVICE),
        default=PHASE_DATABASE,
        help=(
            "database (default): migrations/backfills/parity against a stopped "
            "application; service: identity-bound read-only probe against a "
            "started application"
        ),
    )
    parser.add_argument(
        "--expect-database",
        required=True,
        help="exact database name of DATABASE_URL; refuse to run otherwise",
    )
    parser.add_argument(
        "--confirm-backup-taken",
        action="store_true",
        help="attest a verified backup exists before migrating (required for --phase database)",
    )
    parser.add_argument(
        "--expect-revision",
        default=DEFAULT_EXPECTED_START_REVISION,
        help=(
            "exact Alembic revision the upgrade must start from (default "
            f"{DEFAULT_EXPECTED_START_REVISION}); refusing other start points keeps "
            "unverified upgrade paths out of the release lane (AUD8-02)"
        ),
    )
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument(
        "--min-free-bytes",
        type=int,
        default=1024 * 1024 * 1024,
        help="fail the precheck when the application filesystem has less free space",
    )
    parser.add_argument(
        "--max-unresolved",
        type=int,
        default=0,
        help=(
            "fail when the bank-snapshot backfill leaves more than this many "
            "unresolved attempts; 0 (default) tolerates none - pass a positive "
            "number only as an explicit, recorded risk acceptance (AUD8-02)"
        ),
    )
    parser.add_argument(
        "--base-url",
        type=str,
        default=None,
        help="API base URL for --phase service, e.g. http://backend:8000/api/v1",
    )
    parser.add_argument(
        "--wait-ready-seconds",
        type=int,
        default=READY_WAIT_SECONDS,
        help=(
            "bounded wait for the API to start answering before api_reachable "
            "gives up (default: %(default)s; 0 disables the wait).  This covers "
            "container startup (dependency sync + migrations), not an unhealthy "
            "service: a real answer is judged immediately (Q50)"
        ),
    )
    parser.add_argument(
        "--build-commit",
        type=str,
        default=os.environ.get("RELEASE_BUILD_COMMIT"),
        help=(
            "immutable build identity (full 40-hex commit) of the release "
            "image; verified against the commit baked into the running image "
            "in BOTH phases before anything runs (required; AUD10-01)"
        ),
    )
    parser.add_argument(
        "--report-file",
        type=str,
        default=None,
        help="also write the JSON report to this path; a failed write fails the run",
    )
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 5000:
        parser.error("--batch-size must be between 1 and 5000")
    if args.min_free_bytes < 0:
        parser.error("--min-free-bytes must be non-negative")
    if args.max_unresolved < 0:
        parser.error(
            "--max-unresolved must be >= 0: negative thresholds silently disable the "
            "gate and are refused (AUD8-02)"
        )
    if args.wait_ready_seconds < 0:
        parser.error(
            "--wait-ready-seconds must be >= 0: a negative budget would silently "
            "disable the startup wait and is refused (Q50)"
        )
    if not args.expect_revision.strip():
        parser.error("--expect-revision must name the exact start revision")
    if args.phase == PHASE_SERVICE and not args.base_url:
        parser.error("--base-url is required for --phase service")

    exit_code, report = run_release_check(args)

    # A report that cannot be archived is a failed release step: the operator
    # must never be left without the persisted evidence (AUD8-02).
    report_file_error: str | None = None
    if args.report_file:
        try:
            Path(args.report_file).write_text(
                json.dumps(report, ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )
        except OSError as exc:
            report_file_error = f"{type(exc).__name__}: {exc}"
    if report_file_error is not None:
        report = {**report, "passed": False, "report_file_error": report_file_error}
        exit_code = EXIT_STEP_FAILED

    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
