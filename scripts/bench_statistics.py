"""Reproducible timing evidence for the AUD7-03 statistics pushdown.

The audit required proof that the dashboard read paths stay responsive when
the facts volume grows: the previous implementation materialised one Python
row per source event (and, for the admin board, one entry per scored
attempt), so a 10x dataset meant 10x Python work.  The pushed-down paths
aggregate in SQL and return bounded rows; this script measures exactly that.

Discipline (mirrors ``seed_parity_fixture.py``):

* PostgreSQL only - the whole point is the production-shaped engine;
* the **database name** must carry an isolation marker (a schema marker is
  not accepted, per AUD6-01);
* ``--expect-database`` names the connected database exactly;
* ``--allow-reset`` acknowledges that **every row of every application
  table** in that database is deleted before seeding.

The dataset scales **linearly** with ``--scale N``: users, exams, attempts,
practice attempts and facts all multiply by N.  Each invocation seeds one
scale factor and reports P50/P95/P99 wall times for the admin dashboard and
three sampled user dashboards, plus the row counts each call returned.  The
Review7 evidence run calls it twice (``--scale 1`` then ``--scale 10``) and
compares the two reports; production-copy evidence remains a documented gap.

Example (inside the backend container, isolated database)::

    DATABASE_URL=postgresql://.../exam_system_bench \
        python scripts/bench_statistics.py --allow-reset \
        --expect-database exam_system_bench --scale 1 --runs 5
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if not BACKEND_DIR.exists() and (Path("/app") / "app").exists():
    BACKEND_DIR = Path("/app")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

ISOLATION_MARKERS = ("parity", "_r4", "review", "fixture", "_ci", "_test", "sandbox", "bench")
SEED = 20260915
BANK_COUNT = 4
QUESTIONS_PER_EVENT = 5
ATTEMPTS_PER_USER = 10  # fixed, so the total event volume scales with N only
PRACTICE_PER_USER = 10
GHOST_USERNAME = "bench_ghost"


def guard_problems(
    database: str,
    *,
    dialect: str,
    allow_reset: bool,
    expect_database: str,
) -> list[str]:
    """Pure refusal logic: empty list means the target is disposable."""

    problems: list[str] = []
    if dialect != "postgresql":
        problems.append(
            f"only PostgreSQL is supported (connected via {dialect!r}); the bench "
            "measures the production-shaped aggregate plans"
        )
    haystack = database.lower()
    if not any(marker in haystack for marker in ISOLATION_MARKERS):
        problems.append(
            f"database {database!r} carries no isolation marker "
            f"(expected one of: {', '.join(ISOLATION_MARKERS)}); the bench deletes "
            "every row of this database, so it must never point at a database "
            "that holds real data"
        )
    if not expect_database:
        problems.append("--expect-database is required: name the exact throwaway database")
    elif database != expect_database:
        problems.append(f"expected database {expect_database!r} but connected to {database!r}")
    if not allow_reset:
        problems.append(
            "destructive reset not confirmed: pass --allow-reset to acknowledge that "
            "every row of every application table in this database will be deleted"
        )
    return problems


def _percentile(sorted_values: list[float], pct: float) -> float:
    """Nearest-rank percentile on a pre-sorted list (small sample sizes)."""

    if not sorted_values:
        return 0.0
    rank = max(1, math.ceil(pct / 100 * len(sorted_values)))
    return sorted_values[min(rank, len(sorted_values)) - 1]


def _timings_summary(samples_ms: list[float]) -> dict[str, Any]:
    ordered = sorted(samples_ms)
    return {
        "runs": len(ordered),
        "p50_ms": round(_percentile(ordered, 50), 2),
        "p95_ms": round(_percentile(ordered, 95), 2),
        "p99_ms": round(_percentile(ordered, 99), 2),
        "max_ms": round(ordered[-1], 2) if ordered else 0.0,
    }


def _clear_all_tables(engine: Any) -> None:
    """Delete every row of every mapped table, children before parents."""

    from app.core.database import Base

    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(text(f'DELETE FROM "{table.name}"'))


def _seed_dataset(session: Any, scale: int) -> dict[str, int]:
    """Seed a deterministic linear-in-N dataset and return its row counts."""

    from app.models import AnswerFact, Attempt, Exam, PracticeAttempt, QuestionBank, User

    rng = random.Random(SEED)
    base_time = datetime.now(timezone.utc) - timedelta(days=365)
    clock = {"tick": 0}

    def next_time() -> datetime:
        clock["tick"] += 1
        return base_time + timedelta(seconds=clock["tick"])

    banks: list[int] = []
    for index in range(BANK_COUNT):
        bank = QuestionBank(name=f"r7-bench-bank{index}", description="bench", sort_order=index)
        session.add(bank)
        session.flush()
        banks.append(int(bank.id))

    regular_count = 20 * scale
    users: list[int] = []
    for index in range(regular_count + 2):  # + admin + ghost
        if index == regular_count:
            name, role = "bench_admin", "admin"
        elif index == regular_count + 1:
            name, role = GHOST_USERNAME, "user"
        else:
            name, role = f"bench_user{index:05d}", "user"
        user = User(username=name, password_hash="bench-not-a-login", role=role)
        session.add(user)
        session.flush()
        users.append(int(user.id))
    regular_ids = users[:regular_count]
    ghost_id = users[-1]

    question_score_map = {str(9000 + offset): 2 for offset in range(QUESTIONS_PER_EVENT)}
    exam_rows: list[tuple[int, int, str]] = []  # (exam_id, bank_id, name)
    for index in range(8 * scale):
        bank_id = banks[index % BANK_COUNT]
        exam = Exam(
            name=f"r7-bench-exam{index:05d}",
            question_ids=[9000 + offset for offset in range(QUESTIONS_PER_EVENT)],
            question_score_map=question_score_map,
            bank_id=bank_id,
        )
        session.add(exam)
        session.flush()
        exam_rows.append((int(exam.id), bank_id, exam.name))

    counts = {"answer_facts": 0, "attempts": 0, "practice_attempts": 0}

    for user_index, user_id in enumerate(regular_ids):
        username = f"bench_user{user_index:05d}"
        for attempt_index in range(ATTEMPTS_PER_USER):
            exam_id, live_bank, exam_name = exam_rows[(user_index + attempt_index) % len(exam_rows)]
            legacy = attempt_index % 20 == 0  # ~5% pre-backfill rows: snapshot NULL
            attempt = Attempt(
                user_id=user_id,
                exam_id=exam_id,
                user_id_snapshot=user_id,
                username_snapshot=username,
                exam_name_snapshot=exam_name,
                bank_id_snapshot=None if legacy else live_bank,
                bank_name_snapshot=None if legacy else f"r7-bench-bank{live_bank % BANK_COUNT}",
                answers={},
                score=rng.randint(0, QUESTIONS_PER_EVENT * 2),
                total_score=QUESTIONS_PER_EVENT * 2,
                question_ids=list(question_score_map.keys()),
                timestamp=next_time(),
            )
            session.add(attempt)
            session.flush()
            counts["attempts"] += 1
            correct_flags = [rng.random() < 0.7 for _ in range(QUESTIONS_PER_EVENT)]
            for offset in range(QUESTIONS_PER_EVENT):
                session.add(AnswerFact(
                    source_type="exam",
                    source_id=int(attempt.id),
                    user_id_snapshot=user_id,
                    username_snapshot=username,
                    exam_id_snapshot=exam_id,
                    exam_name_snapshot=exam_name,
                    bank_id_snapshot=live_bank,
                    bank_name_snapshot=f"r7-bench-bank{live_bank % BANK_COUNT}",
                    question_id_snapshot=9000 + offset,
                    question_type="single",
                    is_correct=correct_flags[offset],
                    awarded_score=2 if correct_flags[offset] else 0,
                    max_score=2,
                    answered_at=next_time(),
                ))
                counts["answer_facts"] += 1
        for practice_index in range(PRACTICE_PER_USER):
            unknown = practice_index % 20 == 0  # exercise the unknown-bank bucket
            practice = PracticeAttempt(
                user_id=user_id,
                user_id_snapshot=user_id,
                username_snapshot=username,
                bank_id=None if unknown else banks[practice_index % BANK_COUNT],
                bank_id_snapshot=None if unknown else banks[practice_index % BANK_COUNT],
                bank_name_snapshot=None if unknown else f"r7-bench-bank{practice_index % BANK_COUNT}",
                answers={},
                correct_count=3,
                total_count=QUESTIONS_PER_EVENT,
                event_id=f"bench-{user_id}-{practice_index}",
                timestamp=next_time(),
            )
            session.add(practice)
            session.flush()
            counts["practice_attempts"] += 1
            for offset in range(QUESTIONS_PER_EVENT):
                session.add(AnswerFact(
                    source_type="practice",
                    source_id=int(practice.id),
                    user_id_snapshot=user_id,
                    username_snapshot=username,
                    bank_id_snapshot=None if unknown else banks[practice_index % BANK_COUNT],
                    bank_name_snapshot=None if unknown else f"r7-bench-bank{practice_index % BANK_COUNT}",
                    question_id_snapshot=9500 + offset,
                    question_type="single",
                    is_correct=rng.random() < 0.6,
                    awarded_score=0,
                    max_score=1,
                    answered_at=next_time(),
                ))
                counts["answer_facts"] += 1

    # A deleted account: facts keep the identity, the user row goes away, so
    # the dashboards must show the explicit placeholder instead of a live name.
    for offset in range(QUESTIONS_PER_EVENT):
        session.add(AnswerFact(
            source_type="exam",
            source_id=exam_rows[0][0],
            user_id_snapshot=ghost_id,
            username_snapshot=GHOST_USERNAME,
            exam_id_snapshot=exam_rows[0][0],
            exam_name_snapshot=exam_rows[0][2],
            bank_id_snapshot=banks[0],
            bank_name_snapshot="r7-bench-bank0",
            question_id_snapshot=9800 + offset,
            question_type="single",
            is_correct=False,
            awarded_score=0,
            max_score=2,
            answered_at=next_time(),
        ))
        counts["answer_facts"] += 1
    session.flush()
    session.query(User).filter(User.id == ghost_id).delete()
    session.commit()
    return counts


def run_bench(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    """Return ``(exit_code, report)``; guard refusals exit 3, failures 1."""

    from sqlalchemy.engine import make_url

    from app.core.config import settings
    from app.core.database import Base, SessionLocal, engine
    # Registering every model on Base.metadata must happen *before* create_all,
    # otherwise an empty metadata silently creates zero tables.
    import app.models  # noqa: F401

    url = make_url(settings.DATABASE_URL)
    database = url.database or ""
    problems = guard_problems(
        database,
        dialect=(url.get_backend_name() or ""),
        allow_reset=bool(args.allow_reset),
        expect_database=str(args.expect_database or ""),
    )
    report: dict[str, Any] = {
        "script": "bench_statistics",
        "expect_database": str(args.expect_database or ""),
        "connected_database": database,
        "scale": int(args.scale),
        "runs": int(args.runs),
    }
    if problems:
        report.update({"passed": False, "refusal": "; ".join(problems)})
        return 3, report

    Base.metadata.create_all(engine)
    _clear_all_tables(engine)

    session = SessionLocal()
    try:
        counts = _seed_dataset(session, int(args.scale))
    finally:
        session.close()

    from app.api.v1.analysis import _compute_admin_dashboard_from_facts
    from app.api.v1.users import _compute_user_dashboard_from_facts

    sampled_session = SessionLocal()
    try:
        sample_ids = [row[0] for row in sampled_session.execute(
            text("SELECT id FROM users WHERE username LIKE 'bench_user%' ORDER BY id")
        ).fetchall()]
        if not sample_ids:
            return 1, {**report, "passed": False, "error": "no bench users seeded"}
        picks = sorted({sample_ids[0], sample_ids[len(sample_ids) // 2], sample_ids[-1]})
        report["sampled_user_ids"] = picks

        # Warm-up (page cache + SQLAlchemy statement cache) - not reported.
        _compute_admin_dashboard_from_facts(sampled_session)
        for user_id in picks:
            _compute_user_dashboard_from_facts(user_id, sampled_session)

        admin_samples: list[float] = []
        admin_sizes: dict[str, int] = {}
        for _ in range(int(args.runs)):
            started = time.perf_counter()
            result = _compute_admin_dashboard_from_facts(sampled_session)
            admin_samples.append((time.perf_counter() - started) * 1000)
            admin_sizes = {key: len(value) for key, value in result.items() if isinstance(value, list)}

        worst_user: dict[str, Any] = {"runs": 0, "p50_ms": 0.0, "p95_ms": 0.0,
                                      "p99_ms": 0.0, "max_ms": 0.0}
        user_sizes: dict[str, int] = {}
        for user_id in picks:
            samples: list[float] = []
            for _ in range(int(args.runs)):
                started = time.perf_counter()
                result = _compute_user_dashboard_from_facts(user_id, sampled_session)
                samples.append((time.perf_counter() - started) * 1000)
                user_sizes = {
                    "banks": len(result.get("banks", [])),
                    "global_history": len(result.get("global", {}).get("score_history", [])),
                }
            summary = _timings_summary(samples)
            if summary["p95_ms"] > worst_user["p95_ms"]:
                worst_user = summary
        report["admin_dashboard"] = {**_timings_summary(admin_samples), "returned": admin_sizes}
        report["user_dashboard_worst"] = {**worst_user, "returned": user_sizes}
    finally:
        sampled_session.close()

    report.update({
        "passed": True,
        "seeded": {**counts, "users": 20 * int(args.scale) + 2, "exams": 8 * int(args.scale)},
        "max_rss_kb": None,
        "scaling_note": "users/exams/attempts/practice/facts all grow linearly with --scale; "
                        "returned rows must stay bounded (<=20 history, one card per bank)",
    })
    try:
        import resource

        # Peak RSS (KB on Linux) after both measurement loops: the AC-REV4-14/15
        # memory evidence - the process must not grow with the history size.
        report["max_rss_kb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except ImportError:  # pragma: no cover - non-POSIX host
        pass
    return 0, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AUD7-03 statistics pushdown timing bench")
    parser.add_argument("--scale", type=int, default=1, help="linear dataset multiplier (1 or 10)")
    parser.add_argument("--runs", type=int, default=5, help="timed repetitions per target")
    parser.add_argument("--expect-database", required=True, help="exact throwaway database name")
    parser.add_argument("--allow-reset", action="store_true",
                        help="acknowledge deletion of every application table in the target")
    parser.add_argument("--report-file", default=None, help="optional path for the JSON report")
    args = parser.parse_args(argv)

    try:
        exit_code, report = run_bench(args)
    except Exception as error:  # noqa: BLE001 - report any seed/measure failure as exit 1
        print(json.dumps({"script": "bench_statistics", "passed": False, "error": repr(error)},
                         ensure_ascii=False))
        return 1
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    print(payload)
    if args.report_file:
        Path(args.report_file).write_text(payload + "\n", encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
