"""Two-axis timing and boundedness evidence for the statistics read paths.

R8-S2 (AUD8-03) requires the benchmark to prove the two bounds *separately*
and to record what the SQL actually did, not just the final API list sizes:

* axis ``history`` - a fixed set of users with a per-user event volume that
  grows with ``--scale`` (bound: one user's whole history must not make the
  dashboards unbounded);
* axis ``users`` - a fixed per-user history with a user count that grows
  with ``--scale`` (bound: the identity collapse must not return more rows
  as historical identities accumulate);

both axes produce the same total fact count for the same ``--scale``, so the
only variable between them is the distribution shape.

The run is split into two processes: ``--seed-only`` prepares the dataset
(destructive, guarded exactly like ``seed_parity_fixture.py``) and exits;
``--request-only`` runs in a **fresh process** against the prepared data and
only measures requests.  That split keeps the seeding allocations out of the
measured process, so the recorded RSS delta is request memory, not seed
memory (the old single-process ``ru_maxrss`` included create-all, the table
wipe and the bulk seed).

Every measured request is recorded by engine event listeners: per-statement
call counts, wall times and *actual SQL return rows* (not the API list
length, which the old script recorded and which hid the unbounded reads
behind the final ``[:20]``), representative ``EXPLAIN (ANALYZE, BUFFERS)``
plans with their bind parameters archived, connection-pool checkout counts
and peak occupancy, and the process RSS before/after the measured runs.

Discipline (mirrors ``seed_parity_fixture.py``):

* PostgreSQL only - the whole point is the production-shaped plans;
* the **database name** must carry an isolation marker (a schema marker is
  not accepted, per AUD6-01);
* ``--expect-database`` names the connected database exactly;
* ``--allow-reset`` (seed mode only) acknowledges that **every row of every
  application table** in that database is deleted before seeding; the
  measurement mode never writes and never needs it.

Examples (inside the backend container, isolated database)::

    DATABASE_URL=postgresql://.../exam_system_bench \
        python scripts/bench_statistics.py --seed-only --axis history \
        --scale 10 --expect-database exam_system_bench --allow-reset

    DATABASE_URL=postgresql://.../exam_system_bench \
        python scripts/bench_statistics.py --request-only --axis history \
        --scale 10 --expect-database exam_system_bench --runs 5 \
        --report-file /reports/bench_history_10x.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import event, text

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if not BACKEND_DIR.exists() and (Path("/app") / "app").exists():
    BACKEND_DIR = Path("/app")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

ISOLATION_MARKERS = ("parity", "_r4", "review", "fixture", "_ci", "_test", "sandbox", "bench")
SEED = 20260915
BANK_COUNT = 4
QUESTIONS_PER_EVENT = 5
#: Fixed per-user volumes for the ``users`` axis; the ``history`` axis
#: multiplies both by ``--scale`` while keeping the user count fixed.
BASE_ATTEMPTS_PER_USER = 10
BASE_PRACTICE_PER_USER = 10
BASE_USERS = 20
BASE_EXAMS = 8
GHOST_USERNAME = "bench_ghost"
#: Bounds for the report itself - the evidence must not grow unbounded either.
MAX_PROFILED_STATEMENTS = 40
MAX_EXPLAIN_PLANS = 8
MAX_PLAN_LINES = 60

#: Contract bound for the statistics read paths (AUD9-04): no single SQL
#: statement in the measured phase may return more rows than this.  The 10x
#: two-axis evidence measured 80/22 actual rows; the contract keeps headroom
#: for legitimate growth while failing an unbounded regression outright
#: (an unbounded read would return thousands of rows here).
MAX_CONTRACT_ROWS = 200


def dataset_shape(axis: str, scale: int) -> dict[str, int]:
    """Row counts per table for one axis/scale combination.

    Both axes seed ``users x per_user_events x QUESTIONS_PER_EVENT`` facts,
    so a same-scale comparison isolates the distribution shape.
    """

    if axis == "history":
        return {
            "users": BASE_USERS,
            "attempts_per_user": BASE_ATTEMPTS_PER_USER * scale,
            "practice_per_user": BASE_PRACTICE_PER_USER * scale,
            "exams": BASE_EXAMS,
        }
    return {
        "users": BASE_USERS * scale,
        "attempts_per_user": BASE_ATTEMPTS_PER_USER,
        "practice_per_user": BASE_PRACTICE_PER_USER,
        "exams": BASE_EXAMS * scale,
    }


def guard_problems(
    database: str,
    *,
    dialect: str,
    allow_reset: bool,
    expect_database: str,
    destructive: bool = True,
) -> list[str]:
    """Pure refusal logic: empty list means the target is acceptable.

    ``destructive=False`` is the measurement mode: it never writes or deletes
    application rows, so the ``--allow-reset`` acknowledgement is not
    required there - but the PostgreSQL and isolation-marker guards always
    are, because the evidence must come from a production-shaped throwaway
    database.
    """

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
    if destructive and not allow_reset:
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


def _rss_kb() -> int | None:
    """Peak RSS in KiB (Linux), or ``None`` on hosts without ``resource``."""

    try:
        import resource

        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    except ImportError:  # pragma: no cover - non-POSIX host
        return None


def _replay_parameters(statement: str, parameters: Any) -> Any:
    """Adapt the captured bind values to what ``exec_driver_sql`` accepts.

    The psycopg2 dialect executes compiled statements with a **name -> value
    mapping** (pyformat).  The mapping passes through unchanged - it is
    exactly what the driver expects.  Positional captures (other dialects)
    only work for non-pyformat statements; for pyformat the names are lifted
    from the statement itself, in order of appearance, and zipped with the
    values.  A mismatch aborts loudly instead of silently replaying a wrong
    parameter set.
    """

    if not parameters:
        return None
    if isinstance(parameters, dict):
        return dict(parameters)
    if re.search(r"%\(\w+\)s", statement) is None:
        return tuple(parameters)
    names = re.findall(r"%\((\w+)\)s", statement)
    # SQLAlchemy never reuses a compiled param name, so distinct names must
    # match the captured values exactly.  A handwritten statement *may*
    # repeat one name; ``zip`` then pairs every occurrence until the values
    # run out, which is exactly the repeat-name semantics.
    if len(set(names)) != len(parameters):
        raise ValueError(
            f"{len(set(names))} distinct pyformat placeholders in statement but "
            f"{len(parameters)} positional captured values; refusing a misaligned replay"
        )
    return dict(zip(names, parameters))


def _clear_all_tables(engine: Any) -> None:
    """Delete every row of every mapped table, children before parents."""

    from app.core.database import Base

    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(text(f'DELETE FROM "{table.name}"'))


def _seed_dataset(session: Any, shape: dict[str, int]) -> dict[str, int]:
    """Seed the deterministic dataset described by ``shape``."""

    from app.models import (
        AnswerFact,
        Attempt,
        Exam,
        PracticeAttempt,
        QuestionBank,
        User,
    )

    rng = random.Random(SEED)
    base_time = datetime.now(timezone.utc) - timedelta(days=365)
    clock = {"tick": 0}

    def next_time() -> datetime:
        clock["tick"] += 1
        return base_time + timedelta(seconds=clock["tick"])

    banks: list[int] = []
    for index in range(BANK_COUNT):
        bank = QuestionBank(name=f"r8-bench-bank{index}", description="bench", sort_order=index)
        session.add(bank)
        session.flush()
        banks.append(int(bank.id))

    regular_count = shape["users"]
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
    for index in range(shape["exams"]):
        bank_id = banks[index % BANK_COUNT]
        exam = Exam(
            name=f"r8-bench-exam{index:05d}",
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
        for attempt_index in range(shape["attempts_per_user"]):
            exam_id, live_bank, exam_name = exam_rows[(user_index + attempt_index) % len(exam_rows)]
            legacy = attempt_index % 20 == 0  # ~5% pre-backfill rows: snapshot NULL
            attempt = Attempt(
                user_id=user_id,
                exam_id=exam_id,
                user_id_snapshot=user_id,
                username_snapshot=username,
                exam_name_snapshot=exam_name,
                bank_id_snapshot=None if legacy else live_bank,
                bank_name_snapshot=None if legacy else f"r8-bench-bank{live_bank % BANK_COUNT}",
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
                    bank_name_snapshot=f"r8-bench-bank{live_bank % BANK_COUNT}",
                    question_id_snapshot=9000 + offset,
                    question_type="single",
                    is_correct=correct_flags[offset],
                    awarded_score=2 if correct_flags[offset] else 0,
                    max_score=2,
                    answered_at=next_time(),
                ))
                counts["answer_facts"] += 1
        for practice_index in range(shape["practice_per_user"]):
            unknown = practice_index % 20 == 0  # exercise the unknown-bank bucket
            practice = PracticeAttempt(
                user_id=user_id,
                user_id_snapshot=user_id,
                username_snapshot=username,
                bank_id=None if unknown else banks[practice_index % BANK_COUNT],
                bank_id_snapshot=None if unknown else banks[practice_index % BANK_COUNT],
                bank_name_snapshot=None if unknown else f"r8-bench-bank{practice_index % BANK_COUNT}",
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
                    bank_name_snapshot=None if unknown else f"r8-bench-bank{practice_index % BANK_COUNT}",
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
            bank_name_snapshot="r8-bench-bank0",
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


class _SqlRecorder:
    """Engine listener that profiles every statement the requests issue.

    The profiles are per distinct SQL statement head: call count, wall-time
    maximum and the **actual SQL row counts** (``cursor.rowcount`` after each
    execute).  This is the evidence AUD8-03 asked for: the final API list
    length is bounded by construction, the SQL rows are what proves the
    reads are bounded.
    """

    def __init__(self, engine: Any) -> None:
        self._engine = engine
        self._t0 = 0.0
        self._listening = False
        self.profiles: list[dict[str, Any]] = []
        self._samples: dict[str, tuple[str, tuple | list]] = {}
        self._head_by_sql: dict[str, str] = {}

    def start(self) -> None:
        event.listen(self._engine, "before_cursor_execute", self._before)
        event.listen(self._engine, "after_cursor_execute", self._after)
        self._listening = True

    def stop(self) -> None:
        if not self._listening:
            return  # idempotent: the measured phase stops the recorder itself
        event.remove(self._engine, "before_cursor_execute", self._before)
        event.remove(self._engine, "after_cursor_execute", self._after)
        self._listening = False

    def _profile_for(self, statement: str) -> dict[str, Any] | None:
        head = self._head_by_sql.get(statement)
        if head is not None:
            return next((p for p in self.profiles if p["sql"] == head), None)
        head = " ".join(statement.split())[:160]
        self._head_by_sql[statement] = head
        if len(self.profiles) >= MAX_PROFILED_STATEMENTS:
            return None
        profile = {"sql": head, "calls": 0, "total_rows": 0, "max_rows": 0, "max_ms": 0.0}
        self.profiles.append(profile)
        return profile

    def _before(self, _conn: Any, _cursor: Any, statement: str,
                parameters: Any, _context: Any, _executemany: bool) -> None:
        self._t0 = time.perf_counter()
        self._profile_for(statement)  # register the head before the row lands
        # Keep the DBAPI-native shape: the psycopg2 dialect passes a
        # name->value mapping, other dialects a positional sequence.
        # Flattening a mapping with tuple() would capture its *keys*.
        if isinstance(parameters, dict):
            sample_params: Any = dict(parameters)
        else:
            sample_params = tuple(parameters) if parameters else ()
        self._samples.setdefault(
            self._head_by_sql[statement], (statement, sample_params)
        )

    def _after(self, _conn: Any, cursor: Any, statement: str,
               _parameters: Any, _context: Any, _executemany: bool) -> None:
        elapsed = (time.perf_counter() - self._t0) * 1000
        profile = next(
            (p for p in self.profiles if p["sql"] == self._head_by_sql.get(statement)), None
        )
        if profile is None:
            return
        try:
            rowcount = int(cursor.rowcount)
        except Exception:  # noqa: BLE001 - drivers may refuse rowcount on some statements
            rowcount = 0
        profile["calls"] += 1
        profile["total_rows"] += max(rowcount, 0)
        profile["max_rows"] = max(profile["max_rows"], max(rowcount, 0))
        profile["max_ms"] = round(max(profile["max_ms"], elapsed), 3)

    def explain_plans(self) -> list[dict[str, Any]]:
        """Archive ``EXPLAIN (ANALYZE, BUFFERS)`` for representative SELECTs.

        The captured statements are re-executed with their real bind
        parameters, so the plans carry production-shaped limits.  Only
        SELECT statements are explained, and the plan text is bounded.

        Every plan runs on its own connection and transaction: a failing
        replay must not poison the caller's session (an aborted PostgreSQL
        transaction silently refuses every later statement).
        """

        plans: list[dict[str, Any]] = []
        for profile in self.profiles:
            if len(plans) >= MAX_EXPLAIN_PLANS:
                break
            sample = self._samples.get(profile["sql"])
            if sample is None:
                continue
            statement, parameters = sample
            if not statement.lstrip().upper().startswith("SELECT"):
                continue
            try:
                with self._engine.connect() as replay_connection:
                    transaction = replay_connection.begin()
                    try:
                        rows = replay_connection.exec_driver_sql(
                            f"EXPLAIN (ANALYZE, BUFFERS) {statement}",
                            _replay_parameters(statement, parameters),
                        ).fetchall()
                        transaction.commit()
                    except Exception:
                        transaction.rollback()
                        raise
                lines = [str(row[0]) for row in rows][:MAX_PLAN_LINES]
            except Exception as error:  # noqa: BLE001 - one bad plan must not sink the run
                plans.append({"sql": profile["sql"], "error": repr(error)[:200]})
                continue
            # ``rows=N`` appears twice per node line (planner estimate first,
            # actual after ``actual time=a..b``); only the actual one is
            # evidence of what the query really returned.  EXPLAIN text
            # format lists the root node first, so the first actual row
            # count is what the statement finally handed back.
            root_actual_rows = None
            for line in lines:
                match = re.search(r"actual time=[\d.]+\.\.[\d.]+ rows=(\d+)", line)
                if match:
                    root_actual_rows = int(match.group(1))
                    break
            if isinstance(parameters, dict):
                params_sample = [
                    f"{key}={repr(value)[:48]}"
                    for key, value in list(parameters.items())[:8]
                ]
            else:
                params_sample = [repr(value)[:60] for value in tuple(parameters)[:8]]
            plans.append({
                "sql": profile["sql"],
                "params_sample": params_sample,
                "root_actual_rows": root_actual_rows,
                "plan_lines": lines,
            })
        return plans

    @property
    def sql_returns_max_rows(self) -> int | None:
        return max((p["max_rows"] for p in self.profiles), default=None)


class _PoolGauge:
    """Connection-pool occupancy during the measured runs."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine
        self._listening = False
        self.checkouts = 0
        self.checkins = 0
        self.current = 0
        self.peak_checked_out = 0

    def start(self) -> None:
        event.listen(self._engine, "checkout", self._on_checkout)
        event.listen(self._engine, "checkin", self._on_checkin)
        self._listening = True

    def stop(self) -> None:
        if not self._listening:
            return
        event.remove(self._engine, "checkout", self._on_checkout)
        event.remove(self._engine, "checkin", self._on_checkin)
        self._listening = False

    def _on_checkout(self, *_args: Any) -> None:
        self.current += 1
        self.checkouts += 1
        self.peak_checked_out = max(self.peak_checked_out, self.current)

    def _on_checkin(self, *_args: Any) -> None:
        self.current = max(self.current - 1, 0)
        self.checkins += 1

    def report(self) -> dict[str, Any]:
        return {
            "checkouts": self.checkouts,
            "checkins": self.checkins,
            "current_checked_out": self.current,
            "peak_checked_out": self.peak_checked_out,
            "status_after": str(self._engine.pool.status()),
            "note": "requests are issued serially from one thread, so checkout waits "
                    "only appear if the pool is exhausted; peak occupancy is the evidence",
        }


def run_seed(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    """Destructive seed phase: guard, wipe, seed, report counts and exit."""

    # Registering every model on Base.metadata must happen *before* create_all,
    # otherwise an empty metadata silently creates zero tables.
    import app.models  # noqa: F401
    from app.core.config import settings
    from app.core.database import Base, SessionLocal, engine
    from sqlalchemy.engine import make_url

    url = make_url(settings.DATABASE_URL)
    database = url.database or ""
    problems = guard_problems(
        database,
        dialect=(url.get_backend_name() or ""),
        allow_reset=bool(args.allow_reset),
        expect_database=str(args.expect_database or ""),
        destructive=True,
    )
    shape = dataset_shape(str(args.axis), int(args.scale))
    report: dict[str, Any] = {
        "script": "bench_statistics",
        "mode": "seed",
        "axis": str(args.axis),
        "scale": int(args.scale),
        "expect_database": str(args.expect_database or ""),
        "connected_database": database,
        "shape": shape,
        "expected_facts": shape["users"] * shape["attempts_per_user"] * QUESTIONS_PER_EVENT
                          + shape["users"] * shape["practice_per_user"] * QUESTIONS_PER_EVENT
                          + QUESTIONS_PER_EVENT,
    }
    if problems:
        report.update({"passed": False, "refusal": "; ".join(problems)})
        return 3, report

    Base.metadata.create_all(engine)
    _clear_all_tables(engine)

    session = SessionLocal()
    try:
        counts = _seed_dataset(session, shape)
    finally:
        session.close()

    report.update({
        "passed": True,
        "seeded": {**counts, "users": shape["users"] + 2, "exams": shape["exams"]},
        "note": "dataset prepared; run this script again with --request-only in a fresh "
                "process to measure the statistics reads",
    })
    return 0, report


def _self_judge(report: dict[str, Any]) -> list[str]:
    """Turn the collected evidence into explicit pass/fail reasons (AUD9-04).

    The bench is not just a sampling tool: a report whose EXPLAIN replays
    errored, whose root row counts are missing, whose SQL rows breach the
    contract or whose pool did not fully return must fail the run so it can
    gate a release instead of decorating one.
    """

    problems: list[str] = []
    plans = report.get("explain_plans") or []
    if not plans:
        problems.append("no EXPLAIN plans were collected")
    for plan in plans:
        head = str(plan.get("sql", ""))[:80]
        if plan.get("error"):
            problems.append(f"EXPLAIN replay failed for {head!r}: {plan['error']}")
        elif plan.get("root_actual_rows") is None:
            problems.append(f"EXPLAIN plan has no root actual rows for {head!r}")
    max_rows = report.get("sql_returns_max_rows")
    if max_rows is None:
        problems.append("sql_returns_max_rows missing from the report")
    elif int(max_rows) > MAX_CONTRACT_ROWS:
        problems.append(
            f"sql_returns_max_rows={max_rows} breaches the {MAX_CONTRACT_ROWS}-row read contract"
        )
    pool = report.get("pool") or {}
    # "Leaked connection" = a connection still checked out after the
    # measured session closed.  checkout/checkin *totals* legitimately drift
    # (the session may check in early on an internal commit and re-checkout
    # later), so the count difference alone is not evidence of a leak.
    if int(pool.get("current_checked_out") or 0) != 0:
        problems.append(
            f"connection pool did not fully return: {pool.get('current_checked_out')} "
            f"connection(s) still checked out (checkouts={pool.get('checkouts')} "
            f"checkins={pool.get('checkins')})"
        )
    for field in ("admin_dashboard", "user_dashboard_worst", "rss"):
        if field not in report:
            problems.append(f"report field {field!r} missing")
    return problems


def run_measure(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    """Measurement phase: read-only requests in this fresh process only."""

    import app.models  # noqa: F401
    from app.core.config import settings
    from app.core.database import SessionLocal, engine
    from sqlalchemy.engine import make_url

    url = make_url(settings.DATABASE_URL)
    database = url.database or ""
    problems = guard_problems(
        database,
        dialect=(url.get_backend_name() or ""),
        allow_reset=True,  # irrelevant: this mode never writes or deletes
        expect_database=str(args.expect_database or ""),
        destructive=False,
    )
    shape = dataset_shape(str(args.axis), int(args.scale))
    report: dict[str, Any] = {
        "script": "bench_statistics",
        "mode": "measure",
        "axis": str(args.axis),
        "scale": int(args.scale),
        "runs": int(args.runs),
        "expect_database": str(args.expect_database or ""),
        "connected_database": database,
        "shape": shape,
    }
    if problems:
        report.update({"passed": False, "refusal": "; ".join(problems)})
        return 3, report

    from app.api.v1.analysis import _compute_admin_dashboard_from_facts
    from app.api.v1.users import _compute_user_dashboard_from_facts

    recorder = _SqlRecorder(engine)
    pool_gauge = _PoolGauge(engine)
    pool_gauge.start()

    session = SessionLocal()
    try:
        # Sample the users *before* the recorder starts: picking ids is bench
        # bookkeeping, not a statistics read, and must not inflate the
        # "max SQL return rows" evidence on the users axis (LIKE over all
        # seeded users returns hundreds of rows there).
        sample_ids = [row[0] for row in session.execute(
            text("SELECT id FROM users WHERE username LIKE 'bench_user%' ORDER BY id")
        ).fetchall()]
        if not sample_ids:
            return 1, {**report, "passed": False,
                       "error": "no bench users found; run --seed-only first"}
        picks = sorted({sample_ids[0], sample_ids[len(sample_ids) // 2], sample_ids[-1]})
        report["sampled_user_ids"] = picks
        recorder.start()

        # Warm-up (page cache + SQLAlchemy statement cache) - not reported,
        # and excluded from the RSS window by taking the baseline after it.
        _compute_admin_dashboard_from_facts(session)
        for user_id in picks:
            _compute_user_dashboard_from_facts(user_id, session)
        rss_before = _rss_kb()  # baseline right before the measured runs

        admin_samples: list[float] = []
        admin_sizes: dict[str, int] = {}
        for _ in range(int(args.runs)):
            started = time.perf_counter()
            result = _compute_admin_dashboard_from_facts(session)
            admin_samples.append((time.perf_counter() - started) * 1000)
            admin_sizes = {key: len(value) for key, value in result.items() if isinstance(value, list)}

        worst_user: dict[str, Any] = {"runs": 0, "p50_ms": 0.0, "p95_ms": 0.0,
                                      "p99_ms": 0.0, "max_ms": 0.0}
        user_sizes: dict[str, int] = {}
        for user_id in picks:
            samples: list[float] = []
            for _ in range(int(args.runs)):
                started = time.perf_counter()
                result = _compute_user_dashboard_from_facts(user_id, session)
                samples.append((time.perf_counter() - started) * 1000)
                user_sizes = {
                    "banks": len(result.get("banks", [])),
                    "global_history": len(result.get("global", {}).get("score_history", [])),
                }
            summary = _timings_summary(samples)
            if summary["p95_ms"] > worst_user["p95_ms"]:
                worst_user = summary
        rss_after = _rss_kb()
        report["admin_dashboard"] = {**_timings_summary(admin_samples), "returned": admin_sizes}
        report["user_dashboard_worst"] = {**worst_user, "returned": user_sizes}

        # The SQL evidence is read after the runs finished.  AUD9-04: stop
        # the recorder FIRST, so the EXPLAIN replays below are never recorded
        # as if they were business requests (the two-axis reports must be a
        # pure request-profile list plus a separate explain section).
        report["sql_profiles"] = recorder.profiles
        report["sql_returns_max_rows"] = recorder.sql_returns_max_rows
        recorder.stop()
        report["explain_plans"] = recorder.explain_plans()
        report["rss"] = {
            "before_kb": rss_before,
            "after_kb": rss_after,
            "growth_kb": (rss_after - rss_before) if (rss_after is not None and rss_before is not None) else None,
            "note": "peak-RSS delta of this fresh process around the measured runs; "
                    "seeding happened in a separate --seed-only process",
        }
    finally:
        recorder.stop()
        # The session connection must check in BEFORE the pool counts freeze,
        # otherwise the session's own checkout looks like a leak (first run
        # of the self-check caught exactly that ordering bug).
        session.close()
        pool_gauge.stop()

    report["pool"] = pool_gauge.report()
    # AUD9-04: self-judge the evidence; any problem fails the run.
    problems = _self_judge(report)
    report["self_check"] = {
        "passed": not problems,
        "max_contract_rows": MAX_CONTRACT_ROWS,
        "failures": problems,
    }
    report["passed"] = not problems
    return (0 if report.get("passed") else 1), report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="R8-S2 statistics boundedness bench (two axes)")
    parser.add_argument("--axis", choices=("history", "users"), default="history",
                        help="history: fixed users, per-user events grow with scale; "
                             "users: fixed per-user history, user count grows with scale")
    parser.add_argument("--scale", type=int, default=1, help="dataset multiplier (1 or 10)")
    parser.add_argument("--runs", type=int, default=5, help="timed repetitions per target")
    parser.add_argument("--expect-database", required=True, help="exact throwaway database name")
    parser.add_argument("--allow-reset", action="store_true",
                        help="(seed mode) acknowledge deletion of every application table in the target")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--seed-only", action="store_true",
                      help="prepare the dataset and exit; measure later in a fresh process")
    mode.add_argument("--request-only", action="store_true",
                      help="measure requests against an already-seeded dataset (read-only)")
    parser.add_argument("--report-file", default=None, help="optional path for the JSON report")
    args = parser.parse_args(argv)

    try:
        exit_code, report = run_seed(args) if args.seed_only else run_measure(args)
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
