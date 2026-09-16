"""Fail-stop release orchestration for the 014 -> head upgrade (AUD7-02).

One entry point runs, in order, with a stop on the first failure:

1. prechecks - target database guard, free disk space, current vs head
   Alembic revision, duplicate ``attempts.session_id`` precheck (the same
   condition migration 024 refuses, checked *before* the upgrade so the
   problem can no longer surface as a backend that never boots);
2. ``alembic upgrade head``;
3. Attempt bank-snapshot backfill, dry-run first, then a real pass;
4. ``answer_facts`` backfill (exam + practice);
5. the read-only legacy/facts parity verifier;
6. final revision check (``current == head``).

Every step contributes a bounded JSON report; the whole run prints one JSON
document and returns

* ``0`` - every step passed,
* ``1`` - a step failed (the report names the failing step and reason),
* ``3`` - a guard refused to run (wrong/missing ``--expect-database``,
  non-PostgreSQL target, missing ``--confirm-backup-taken``).

The tool never deletes, merges or rewrites business rows: backfills are
additive and idempotent, and a refused precheck leaves the database exactly
as it was.  Any non-zero exit means the application must NOT be started on
this database until the report's failing step is resolved.

Usage (inside the backend container/venv, ``DATABASE_URL`` pointing at the
upgrade target)::

    python scripts/release_check.py \
        --expect-database <exact database name> \
        --confirm-backup-taken \
        [--report-file /path/release_report.json] \
        [--max-unresolved -1] [--min-free-bytes 1073741824]

``--expect-database`` must match the database name of ``DATABASE_URL``
exactly (the same protection ``seed_parity_fixture.py`` uses); the match is
case-sensitive and compared against the URL-parsed name, never the schema.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import shutil
import sys
import time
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

EXIT_OK = 0
EXIT_STEP_FAILED = 1
EXIT_GUARD_REFUSED = 3


class _StepFailure(Exception):
    """Raised to stop the run at the first failing step."""


def _bounded(rows: list[Any], limit: int = DUPLICATE_SAMPLE_LIMIT) -> dict[str, Any]:
    return {
        "sample": rows[:limit],
        "total": len(rows),
        "truncated": len(rows) > limit,
    }


def _alembic_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return config


def _current_revision(connection: Any) -> str | None:
    return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


def _head_revision() -> str:
    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def _guard(args: argparse.Namespace) -> str | None:
    """Return a refusal reason, or ``None`` when the run may proceed."""

    url = make_url(settings.DATABASE_URL)
    if not url.drivername.startswith("postgresql"):
        return (
            f"release_check targets PostgreSQL only (got driver {url.drivername!r}); "
            "the production upgrade lane is PostgreSQL-specific"
        )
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


def _step_prechecks(engine: Any, min_free_bytes: int) -> dict[str, Any]:
    with engine.connect() as connection:
        current = _current_revision(connection)
        head = _head_revision()
        duplicates = [
            {"session_id": int(session_id), "attempt_count": int(count)}
            for session_id, count in connection.execute(
                text(
                    "SELECT session_id, COUNT(*) FROM attempts "
                    "WHERE session_id IS NOT NULL "
                    "GROUP BY session_id HAVING COUNT(*) > 1 ORDER BY session_id"
                )
            ).all()
        ]
    # The disk check covers the filesystem this process runs on (the backend
    # container).  The database host's own capacity must be covered by the
    # backup/maintenance procedure; release_check can only attest its own side.
    free_bytes = shutil.disk_usage("/").free
    report: dict[str, Any] = {
        "current_revision": current,
        "head_revision": head,
        "duplicate_session_ids": _bounded(duplicates),
        "free_bytes": int(free_bytes),
        "min_free_bytes": int(min_free_bytes),
    }
    if duplicates:
        raise _StepFailure(
            "duplicate attempts.session_id precheck failed; run the documented "
            "reconciliation (set the redundant attempt's session_id to NULL, never "
            "merge scores) before upgrading"
        )
    if free_bytes < min_free_bytes:
        raise _StepFailure(
            f"only {free_bytes} bytes free on the application filesystem "
            f"(minimum {min_free_bytes}); free space before upgrading"
        )
    return report


def _step_alembic_upgrade() -> dict[str, Any]:
    command.upgrade(_alembic_config(), "head")
    return {"upgraded_to": "head"}


def _step_backfill_bank_snapshots(batch_size: int, max_unresolved: int) -> dict[str, Any]:
    import backfill_attempt_bank_snapshots as snapshot_backfill

    dry_run_report = snapshot_backfill.run(batch_size, 0, True)
    real_report = snapshot_backfill.run(batch_size, 0, False)
    report = {
        "dry_run": dry_run_report,
        "run": real_report,
        "max_unresolved": max_unresolved,
    }
    if max_unresolved >= 0 and real_report["unresolved"] > max_unresolved:
        raise _StepFailure(
            f"bank-snapshot backfill left {real_report['unresolved']} unresolved attempts "
            f"(threshold {max_unresolved}); review unresolved_ids in the report"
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
        raise _StepFailure("parity verifier reported differences; see the verifier report")
    return {"verifier": parsed}


def _step_final_revision(engine: Any) -> dict[str, Any]:
    with engine.connect() as connection:
        current = _current_revision(connection)
        head = _head_revision()
    if current != head:
        raise _StepFailure(f"final revision check failed: current={current!r} head={head!r}")
    return {"current_revision": current, "head_revision": head}


def run_release_check(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    refusal = _guard(args)
    if refusal is not None:
        return EXIT_GUARD_REFUSED, {
            "passed": False,
            "refusal": refusal,
            "expect_database": args.expect_database,
            "confirm_backup_taken": args.confirm_backup_taken,
        }

    engine = create_engine(settings.DATABASE_URL)
    steps: list[dict[str, Any]] = []
    passed = True
    try:
        plan = (
            ("prechecks", lambda: _step_prechecks(engine, args.min_free_bytes)),
            ("alembic_upgrade", _step_alembic_upgrade),
            (
                "backfill_attempt_bank_snapshots",
                lambda: _step_backfill_bank_snapshots(args.batch_size, args.max_unresolved),
            ),
            ("backfill_answer_facts", lambda: _step_backfill_answer_facts(args.batch_size)),
            ("verify_parity", _step_verify),
            ("final_revision", lambda: _step_final_revision(engine)),
        )
        for name, function in plan:
            started = time.perf_counter()
            entry: dict[str, Any] = {"step": name}
            try:
                entry["report"] = function()
                entry["status"] = "ok"
            except _StepFailure as exc:
                entry["status"] = "failed"
                entry["reason"] = str(exc)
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
        engine.dispose()

    report = {
        "passed": passed,
        "steps": steps,
        "failed_step": next((entry["step"] for entry in steps if entry["status"] == "failed"), None),
        "expect_database": args.expect_database,
    }
    return (EXIT_OK if passed else EXIT_STEP_FAILED), report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--expect-database",
        required=True,
        help="exact database name of DATABASE_URL; refuse to run otherwise",
    )
    parser.add_argument(
        "--confirm-backup-taken",
        action="store_true",
        help="attest a verified backup exists before migrating (required)",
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
        default=-1,
        help=(
            "fail when the bank-snapshot backfill leaves more than this many "
            "unresolved attempts; -1 (default) reports without failing"
        ),
    )
    parser.add_argument(
        "--report-file",
        type=str,
        default=None,
        help="also write the JSON report to this path",
    )
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 5000:
        parser.error("--batch-size must be between 1 and 5000")

    exit_code, report = run_release_check(args)
    rendered = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    print(rendered)
    if args.report_file:
        Path(args.report_file).write_text(rendered, encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
