"""Seed a deterministic, non-empty parity fixture for the facts gate.

The old CI lane migrated an empty database and then ran the facts/legacy
verifier against nothing, so the ``bank_id=553`` class of regression passed by
construction (``Review4ConstructionPlan.md`` §2.3, §6.2.2).  This script writes
a fixed data matrix and then *asserts* it is non-empty, so an accidental
"empty versus empty" pass fails the job instead of silently succeeding.

Covered matrix (§5.3):

* a fully answered exam, a partially answered exam and a full white paper;
* one user with several exams in the same bank, one of them a white paper;
* one user crossing two banks;
* a renamed bank (its historical snapshots keep the old name);
* a deleted exam, a deleted bank and a deleted user whose history must survive;
* an Attempt with a bank snapshot, one with only a live Exam (legacy NULL row);
* practice history alongside exam history.

Run before ``backfill_answer_facts.py``.  The seed is idempotent: rows in the
reserved 9xxx ID range are removed first, so a rerun on the same isolated
database reproduces the same state.

Safety contract (AUD5-01, hardened by AUD6-01)
----------------------------------------------

``_reset`` deletes every row with ``id >= 9000``, so pointing this script at a
business database would destroy real history.  The script therefore **refuses by
default** and only seeds when *all three* conditions hold:

1. ``--allow-reset`` is passed explicitly;
2. the **database name** carries an isolation marker
   (``parity``/``_r4``/``review``/``fixture``/``_ci``/``_test``/``sandbox``) - a
   marker in the *schema* name is not accepted, because an unqualified table
   name follows ``search_path`` and can fall through to ``public``;
3. ``--expect-database`` names the connected database exactly.

After those checks the session pins ``search_path`` to the connected schema and
verifies, table by table through ``pg_class``/``pg_namespace``, that every table
the reset touches is unambiguously owned by that schema.  The checks run before
any DML, so a refused run leaves the target untouched.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Final

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if not BACKEND_DIR.exists() and (Path("/app") / "app").exists():
    BACKEND_DIR = Path("/app")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, text  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.answer_fact import AnswerFact  # noqa: E402
from app.models.attempt import Attempt  # noqa: E402
from app.models.exam import Exam  # noqa: E402
from app.models.practice_attempt import PracticeAttempt  # noqa: E402
from app.models.question import Question  # noqa: E402
from app.models.question_bank import QuestionBank  # noqa: E402
from app.models.user import User  # noqa: E402

AT = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)

# The tables the destructive reset touches.  Both the guard and ``_reset`` read
# this list, so a model cannot be added to one and forgotten by the other.
RESET_MODELS: Final[tuple[type[Any], ...]] = (
    AnswerFact,
    PracticeAttempt,
    Attempt,
    Exam,
    Question,
    QuestionBank,
    User,
)

BANK_A = 9101
BANK_B = 9102
BANK_GONE = 9103
BANK_A_ORIGINAL_NAME = "Parity Bank A"
BANK_A_RENAMED_NAME = "Parity Bank A (renamed)"

# Only the *database name* may advertise one of these to be considered
# disposable.  The business database is ``exam_system``, which deliberately
# matches none of them.
#
# AUD6-01: a marker in the *schema* name is no longer accepted.  PostgreSQL
# resolves an unqualified table name through ``search_path``, so a schema
# called ``parity_fixture`` that holds no tables does not prove the DELETE
# statements land there - they can fall through to ``public``.  The database
# itself must be marked and confirmed by exact name.
ISOLATION_MARKERS: Final[tuple[str, ...]] = (
    "parity",
    "_r4",
    "review",
    "fixture",
    "_ci",
    "_test",
    "sandbox",
)


def target_guard_problems(
    database: str,
    schema: str,
    *,
    allow_reset: bool,
    expect_database: str,
    markers: tuple[str, ...] = ISOLATION_MARKERS,
) -> list[str]:
    """Return the reasons this target may not be seeded.

    Empty list means the target is disposable and the caller may proceed.  This
    is deliberately a pure function of strings so the refusal paths are unit
    testable without a database.

    ``expect_database`` is **required** and must match ``database`` exactly: the
    caller has to name the throwaway database it believes it is talking to, so a
    stale ``DATABASE_URL`` cannot silently satisfy the marker check.
    """

    problems: list[str] = []

    if not allow_reset:
        problems.append(
            "destructive reset not confirmed: pass --allow-reset to acknowledge that "
            "every row with id >= 9000 in this database will be deleted"
        )

    haystack = database.lower()
    if not any(marker in haystack for marker in markers):
        problems.append(
            f"database {database!r} carries no isolation marker "
            f"(expected one of: {', '.join(markers)}); it does not look like a "
            "throwaway database.  A marker in the schema name is not accepted: "
            "an unqualified table name follows search_path and may fall through "
            "to public"
        )

    if not expect_database:
        problems.append("--expect-database is required: name the exact throwaway database")
    elif database != expect_database:
        problems.append(f"expected database {expect_database!r} but connected to {database!r}")

    return problems


def _guard_target(
    db: Any,
    *,
    allow_reset: bool,
    expect_database: str,
) -> tuple[list[str], str]:
    """Read the live identity of the connected session and vet it.

    Returns the refusal reasons plus the schema the session is attached to, so
    the caller can pin ``search_path`` and verify the table namespaces.
    """

    try:
        row = db.execute(text("SELECT current_database(), current_schema()")).one()
    except Exception as error:  # pragma: no cover - dialect/connection failure
        return [f"unable to determine the target database identity: {error}"], ""
    schema = str(row[1] or "")
    problems = target_guard_problems(
        str(row[0]),
        schema,
        allow_reset=allow_reset,
        expect_database=expect_database,
    )
    return problems, schema


def _snapshot(qid: int, bank_id: int, bank_name: str, answer: str) -> list[dict[str, Any]]:
    return [
        {
            "id": qid,
            "type": "single",
            "content": f"Parity question {qid}",
            "options": ["A", "B"],
            "answer": answer,
            "bank_id": bank_id,
            "bank_name": bank_name,
        }
    ]


def _reset(db: Any) -> None:
    """Remove any previous fixture rows in the reserved ID range."""

    for model in RESET_MODELS:
        db.query(model).filter(model.id >= 9000).delete(synchronize_session=False)
    db.commit()


def _pin_search_path(db: Any, schema: str) -> None:
    """Remove any ``public`` fallback for the remainder of the session.

    Called after the identity check and before the namespace check, so neither
    the verification nor the ORM DML can resolve a table through ``public``
    (AUD6-01 requirement 2).
    """

    # ``SET search_path TO :name`` cannot take a bind parameter for the
    # identifier; ``set_config`` can.
    db.execute(text("SELECT set_config('search_path', :schema, false)"), {"schema": schema})


def _guard_table_namespaces(db: Any, schema: str) -> list[str]:
    """Prove every reset target resolves to a table owned by ``schema``.

    AUD6-01 requirement 3: a schema that merely *carries* the isolation marker
    does not prove the DML lands there.  If ``public`` also holds a table with
    the same name, the ORM's ``DELETE FROM <table>`` follows ``search_path`` and
    can reach the business rows.  Each target must therefore exist exactly once,
    inside the connected schema.
    """

    problems: list[str] = []
    for model in RESET_MODELS:
        table = model.__tablename__
        rows = db.execute(
            text(
                "SELECT n.nspname FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relname = :table AND c.relkind = 'r'"
            ),
            {"table": table},
        ).all()
        owners = {str(row[0]) for row in rows}
        if not owners:
            problems.append(
                f"table {table!r} does not exist in this database; cannot verify it "
                "belongs to the isolated schema"
            )
        elif owners != {schema}:
            problems.append(
                f"table {table!r} is not unambiguously owned by schema {schema!r} "
                f"(found in: {', '.join(sorted(owners))}); the search path could "
                "reach a different schema"
            )
    return problems


def _seed(db: Any) -> None:
    # Insert in explicit dependency order.  These rows are linked by plain FK
    # columns rather than ORM relationships, so relying on unit-of-work
    # ordering would insert questions before their bank.
    db.add_all([
        User(id=9001, username="parity_alpha", password_hash="fixture", role="user"),
        User(id=9002, username="parity_beta", password_hash="fixture", role="user"),
        QuestionBank(id=BANK_A, name=BANK_A_ORIGINAL_NAME, sort_order=0),
        QuestionBank(id=BANK_B, name="Parity Bank B", sort_order=1),
        QuestionBank(id=BANK_GONE, name="Parity Bank Deleted", sort_order=2),
    ])
    db.flush()

    db.add_all([
        Question(id=9201, type="single", content="Parity question 9201", options=["A", "B"], answer="A", bank_id=BANK_A),
        Question(id=9202, type="single", content="Parity question 9202", options=["A", "B"], answer="B", bank_id=BANK_B),
        Question(id=9203, type="single", content="Parity question 9203", options=["A", "B"], answer="A", bank_id=BANK_GONE),
        Exam(id=9301, name="Parity Exam A", question_ids=[9201], bank_id=BANK_A),
        Exam(id=9302, name="Parity Exam B", question_ids=[9202], bank_id=BANK_B),
        Exam(id=9303, name="Parity Exam Deleted", question_ids=[9203], bank_id=BANK_GONE),
    ])
    db.flush()

    db.add_all([
        # Fully answered exam in Bank A.
        Attempt(
            id=9401, user_id=9001, user_id_snapshot=9001, username_snapshot="parity_alpha",
            exam_id=9301, exam_name_snapshot="Parity Exam A",
            bank_id_snapshot=BANK_A, bank_name_snapshot=BANK_A_ORIGINAL_NAME,
            answers={"9201": "A"}, question_snapshot=_snapshot(9201, BANK_A, BANK_A_ORIGINAL_NAME, "A"),
            score=20, total_score=20, timestamp=AT,
        ),
        # White paper in the same bank: one exam, no answers at all.
        Attempt(
            id=9402, user_id=9001, user_id_snapshot=9001, username_snapshot="parity_alpha",
            exam_id=9301, exam_name_snapshot="Parity Exam A",
            bank_id_snapshot=BANK_A, bank_name_snapshot=BANK_A_ORIGINAL_NAME,
            answers={}, question_snapshot=_snapshot(9201, BANK_A, BANK_A_ORIGINAL_NAME, "A"),
            score=0, total_score=20, timestamp=AT,
        ),
        # Same user crossing into Bank B.
        Attempt(
            id=9403, user_id=9001, user_id_snapshot=9001, username_snapshot="parity_alpha",
            exam_id=9302, exam_name_snapshot="Parity Exam B",
            bank_id_snapshot=BANK_B, bank_name_snapshot="Parity Bank B",
            answers={"9202": "B"}, question_snapshot=_snapshot(9202, BANK_B, "Parity Bank B", "B"),
            score=10, total_score=20, timestamp=AT,
        ),
        # History of a bank that is deleted below.
        Attempt(
            id=9404, user_id=9002, user_id_snapshot=9002, username_snapshot="parity_beta",
            exam_id=9303, exam_name_snapshot="Parity Exam Deleted",
            bank_id_snapshot=BANK_GONE, bank_name_snapshot="Parity Bank Deleted",
            answers={"9203": "A"}, question_snapshot=_snapshot(9203, BANK_GONE, "Parity Bank Deleted", "A"),
            score=5, total_score=20, timestamp=AT,
        ),
        # Legacy row without a bank snapshot: must fall back to the live Exam.
        Attempt(
            id=9405, user_id=9002, user_id_snapshot=9002, username_snapshot="parity_beta",
            exam_id=9301, exam_name_snapshot="Parity Exam A",
            bank_id_snapshot=None, bank_name_snapshot=None,
            answers={}, question_snapshot=None,
            score=0, total_score=20, timestamp=AT,
        ),
        PracticeAttempt(
            id=9501, user_id=9001, user_id_snapshot=9001, username_snapshot="parity_alpha",
            bank_id=BANK_A, bank_id_snapshot=BANK_A, bank_name_snapshot=BANK_A_ORIGINAL_NAME,
            answers={"9201": "A"}, question_snapshot=_snapshot(9201, BANK_A, BANK_A_ORIGINAL_NAME, "A"),
            correct_count=1, total_count=1, event_id="fixture-evt-9501", timestamp=AT,
        ),
        PracticeAttempt(
            id=9502, user_id=9002, user_id_snapshot=9002, username_snapshot="parity_beta",
            bank_id=BANK_B, bank_id_snapshot=BANK_B, bank_name_snapshot="Parity Bank B",
            answers={"9202": "A"}, question_snapshot=_snapshot(9202, BANK_B, "Parity Bank B", "B"),
            correct_count=0, total_count=1, event_id="fixture-evt-9502", timestamp=AT,
        ),
    ])
    db.commit()


def _apply_history_edits(db: Any) -> None:
    """Rename one bank and delete an exam, a bank and a user.

    The immutable snapshots written by ``_seed`` must keep the original names
    and identities after these edits, which is what the name-determinism and
    deleted-entity parts of the parity matrix check.
    """

    bank = db.get(QuestionBank, BANK_A)
    if bank is not None:
        bank.name = BANK_A_RENAMED_NAME

    exam = db.get(Exam, 9303)
    if exam is not None:
        db.delete(exam)
        db.flush()

    bank_gone = db.get(QuestionBank, BANK_GONE)
    if bank_gone is not None:
        db.delete(bank_gone)
        db.flush()

    beta = db.get(User, 9002)
    if beta is not None:
        db.delete(beta)
    db.commit()


def _fixture_counts(db: Any) -> dict[str, int]:
    """Collect the fixture facts the parity job depends on.

    White papers are counted in Python rather than with ``answers = '{}'``:
    PostgreSQL's ``json`` type has no equality operator, so that predicate
    raises ``UndefinedFunction`` instead of returning zero.
    """

    fixture_attempts = db.query(Attempt.id, Attempt.answers).filter(Attempt.id >= 9000).all()
    return {
        "banks": int(db.query(func.count(QuestionBank.id)).filter(QuestionBank.id >= 9000).scalar() or 0),
        "attempts": len(fixture_attempts),
        "white_papers": sum(1 for _id, answers in fixture_attempts if not answers),
        "practice": int(
            db.query(func.count(PracticeAttempt.id)).filter(PracticeAttempt.id >= 9000).scalar() or 0
        ),
        "renamed_snapshots": int(
            db.query(func.count(Attempt.id))
            .filter(
                Attempt.id >= 9000,
                Attempt.bank_name_snapshot.isnot(None),
                Attempt.bank_name_snapshot != BANK_A_RENAMED_NAME,
            )
            .scalar() or 0
        ),
        "deleted_bank_history": int(
            db.query(func.count(Attempt.id))
            .filter(Attempt.id >= 9000, Attempt.bank_id_snapshot == BANK_GONE)
            .scalar() or 0
        ),
        "answer_facts": int(db.query(func.count(AnswerFact.id)).scalar() or 0),
    }


def _assert_non_empty(db: Any, counts: dict[str, int]) -> list[str]:
    """Return the list of missing fixture preconditions (empty when satisfied)."""

    problems: list[str] = []

    if counts["banks"] < 2:
        problems.append(f"expected at least 2 fixture banks, found {counts['banks']}")
    if counts["white_papers"] < 1:
        problems.append(f"expected at least 1 white-paper attempt, found {counts['white_papers']}")
    if counts["renamed_snapshots"] < 1:
        problems.append("expected at least 1 renamed-entity snapshot")
    if counts["deleted_bank_history"] < 1:
        problems.append("expected at least 1 deleted-bank history row")
    if counts["attempts"] < 4:
        problems.append(f"expected at least 4 fixture attempts, found {counts['attempts']}")

    if db.get(QuestionBank, BANK_GONE) is not None:
        problems.append(f"bank {BANK_GONE} should have been deleted")
    if db.get(User, 9002) is not None:
        problems.append("fixture user 9002 should have been deleted")

    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--allow-reset",
        action="store_true",
        help=(
            "required confirmation before the reserved 9xxx ID range is deleted; "
            "without it the script refuses to touch the database"
        ),
    )
    parser.add_argument(
        "--expect-database",
        required=True,
        help=(
            "exact name of the throwaway database; mandatory because the marker "
            "check must not be satisfiable by a stale DATABASE_URL"
        ),
    )
    args = parser.parse_args()

    with SessionLocal() as db:
        problems, schema = _guard_target(
            db,
            allow_reset=args.allow_reset,
            expect_database=args.expect_database,
        )
        if problems:
            for problem in problems:
                print(f"refusing to seed: {problem}", file=sys.stderr)
            # Return before any DML: the session is discarded with an implicit
            # rollback, so a business database is left byte-for-byte untouched.
            return 3

        # Pin the search path and prove the tables live in it before touching
        # any row (AUD6-01): an unqualified table name must not be able to fall
        # through to public.
        _pin_search_path(db, schema)
        table_problems = _guard_table_namespaces(db, schema)
        if table_problems:
            for problem in table_problems:
                print(f"refusing to seed: {problem}", file=sys.stderr)
            return 3

        _reset(db)
        _seed(db)
        _apply_history_edits(db)
        counts = _fixture_counts(db)
        problems = _assert_non_empty(db, counts)
        if problems:
            for problem in problems:
                print(f"fixture precondition failed: {problem}", file=sys.stderr)
            return 2

        print(
            "parity fixture ready: "
            f"banks={counts['banks']} attempts={counts['attempts']} "
            f"white_papers={counts['white_papers']} practice={counts['practice']} "
            f"renamed_snapshots={counts['renamed_snapshots']} "
            f"deleted_bank_history={counts['deleted_bank_history']} "
            f"answer_facts={counts['answer_facts']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
