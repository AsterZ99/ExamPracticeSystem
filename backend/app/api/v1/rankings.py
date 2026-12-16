from __future__ import annotations

import logging
from typing import Any, Hashable

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import case, func

from app.core.database import get_db
from app.core.config import settings
from app.core.security import get_ready_user_id
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.practice_attempt import PracticeAttempt
from app.models.knowledge_supplement import KnowledgeSupplement
from app.models.user import User
from app.models.answer_fact import AnswerFact
from app.services.statistics_facts import answer_facts_ready
from app.services.display_names import UserNames
from app.services.history import (
    historical_answered_items,
    item_correct,
    record_bank_id,
)
from app.services.statistics_cache import statistics_cache
from app.services.attempt_scope import attempt_bank_condition

router = APIRouter(prefix="/pk", tags=["rankings"])
logger = logging.getLogger(__name__)


# The summary and legacy single-card endpoints intentionally share one cache
# key.  Both responses are projections of the same full ranking snapshot; a
# shared key prevents a burst that mixes old and new clients from launching
# two identical history scans.
def _cached_rankings(db: Session, bank_id: int | None) -> dict[str, list[dict[str, Any]]]:
    def compute() -> dict[str, list[dict[str, Any]]]:
        if settings.STATISTICS_FACT_READS:
            if answer_facts_ready(db):
                return _build_rankings_from_facts_v2(db, bank_id)
            logger.error("STATISTICS_FACT_READS=true 但 answer_facts 为空：排行榜回退 legacy")
        return _build_rankings(db, bank_id)

    return statistics_cache.get_or_compute(("pk/rankings", bank_id), compute)


def _sort_key(key: Hashable) -> tuple[int, object]:
    """Total order used as the final tie-break in every ranking card.

    A live user sorts by its immutable id and an anonymous row by its name.
    Both readers call this one function, so the rendered order cannot drift
    apart while ``STATISTICS_FACT_READS`` is being flipped.
    """

    if isinstance(key, tuple) and len(key) == 2:
        kind, value = key
        if kind == "user":
            return (0, int(value))
        return (1, str(value or ""))
    return (1, "")


def _build_rankings_from_facts_v2(db: Session, bank_id: int | None = None) -> dict[str, list[dict[str, Any]]]:
    """Build rankings from facts plus scalar Attempt exam aggregates.

    ``AnswerFact`` deliberately omits unanswered questions.  Consequently
    an exam-level ranking cannot be reconstructed from facts alone: a white
    paper still contributes one attempt and its scalar score (usually zero).
    This implementation reads only projected Attempt columns for exam cards,
    while all answered-item cards stay SQL ``GROUP BY`` aggregates.

    Every aggregate is executed - and every historical name observed - before
    any name is resolved (AC-REV4-13).  Resolving while the aggregates were
    still being built would make the displayed snapshot depend on the order
    PostgreSQL happened to return rows in.
    """

    scoped = db.query(AnswerFact)
    if bank_id is not None:
        scoped = scoped.filter(AnswerFact.bank_id_snapshot == bank_id)

    names = UserNames()

    # Exam score cards need every submitted attempt, including white papers,
    # but do not need the large answers/question_snapshot JSON columns. Keep
    # the aggregation in PostgreSQL instead of materialising one row per
    # historical attempt in Python.  Scoping uses the shared Attempt->bank
    # attribution so this path and the legacy one agree on which exams exist.
    attempt_query = db.query(
        Attempt.user_id,
        Attempt.user_id_snapshot,
        Attempt.username_snapshot,
        func.coalesce(func.sum(Attempt.score), 0).label("score"),
        func.count(Attempt.id).label("count"),
        func.min(Attempt.timestamp).label("first_timestamp"),
        func.max(Attempt.timestamp).label("last_timestamp"),
        func.max(Attempt.id).label("last_row_id"),
    ).outerjoin(Exam, Attempt.exam_id == Exam.id)
    attempt_condition = attempt_bank_condition(bank_id)
    if attempt_condition is not None:
        attempt_query = attempt_query.filter(attempt_condition)
    attempt_rows = attempt_query.group_by(
        Attempt.user_id,
        Attempt.user_id_snapshot,
        Attempt.username_snapshot,
    ).all()

    user_stats = scoped.with_entities(
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
        func.count(AnswerFact.id).label("total"),
        func.sum(case((AnswerFact.is_correct.is_(True), 1), else_=0)).label("correct"),
        func.min(AnswerFact.answered_at).label("first_at"),
        func.max(AnswerFact.answered_at).label("last_at"),
        func.max(AnswerFact.id).label("last_row_id"),
    ).group_by(AnswerFact.user_id_snapshot, AnswerFact.username_snapshot).all()

    count_rows = scoped.with_entities(
        AnswerFact.source_type,
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
        func.count(AnswerFact.id).label("total"),
        func.min(AnswerFact.answered_at).label("first_at"),
        func.max(AnswerFact.answered_at).label("last_at"),
        func.max(AnswerFact.id).label("last_row_id"),
    ).group_by(
        AnswerFact.source_type,
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
    ).all()

    supplement_rows = db.query(
        KnowledgeSupplement.user_id,
        KnowledgeSupplement.username_snapshot,
        func.count(KnowledgeSupplement.id).label("total"),
        func.min(KnowledgeSupplement.created_at).label("first_at"),
        func.max(KnowledgeSupplement.created_at).label("last_at"),
        func.max(KnowledgeSupplement.id).label("last_row_id"),
    ).filter(
        KnowledgeSupplement.status == "approved",
    ).group_by(
        KnowledgeSupplement.user_id,
        KnowledgeSupplement.username_snapshot,
    ).all()

    # Observe every historical name before resolving any of them.
    observed_ids: set[int] = set()

    def observe(candidate_id: Any) -> None:
        if candidate_id is not None:
            observed_ids.add(int(candidate_id))

    for uid, uid_snapshot, username_snapshot, _score, _count, _first, last_at, last_id in attempt_rows:
        names.observe_row(
            user_id_snapshot=uid_snapshot,
            user_id=uid,
            username_snapshot=username_snapshot,
            event_at=last_at,
            row_id=last_id,
        )
        observe(uid_snapshot)
        observe(uid)
    for uid, username, _total, _correct, _first, last_at, last_id in user_stats:
        names.observe_row(user_id_snapshot=uid, username_snapshot=username, event_at=last_at, row_id=last_id)
        observe(uid)
    for _source_type, uid, username, _total, _first, last_at, last_id in count_rows:
        names.observe_row(user_id_snapshot=uid, username_snapshot=username, event_at=last_at, row_id=last_id)
        observe(uid)
    for uid, username, _total, _first, last_at, last_id in supplement_rows:
        names.observe_row(user_id=uid, username_snapshot=username, event_at=last_at, row_id=last_id)
        observe(uid)
    # Only the ids the aggregates actually produced are looked up, so the live
    # name map stays bounded by the result size instead of the user table.
    if observed_ids:
        names.add_live_rows(db.query(User.id, User.username).filter(User.id.in_(observed_ids)).all())

    def sort_rows(rows: list[dict[str, Any]], metric: str = "value") -> list[dict[str, Any]]:
        rows.sort(key=lambda row: (
            -row[metric],
            row["first_timestamp"] is None,
            row["first_timestamp"],
            row["sort_key"],
        ))
        return rows

    # Exam-level score cards always use Attempt scalar score and count every
    # submitted exam, including rows with an empty answer map.
    exam_grouped: dict[object, dict[str, Any]] = {}
    for uid, uid_snapshot, username_snapshot, score, count, first_timestamp, _last_at, _last_id in attempt_rows:
        key = names.key(uid_snapshot, uid, username_snapshot)
        item = exam_grouped.setdefault(key, {
            "username": names.name(key),
            "value": 0,
            "count": 0,
            "first_timestamp": first_timestamp,
            "sort_key": _sort_key(key),
        })
        item["value"] += int(score or 0)
        item["count"] += int(count or 0)
        if first_timestamp and (item["first_timestamp"] is None or first_timestamp < item["first_timestamp"]):
            item["first_timestamp"] = first_timestamp

    total_score_rows = sort_rows(list(exam_grouped.values()))[:10]
    total_score = [
        {
            "rank": index + 1,
            "username": row["username"],
            "value": int(row["value"]),
            "detail": f"共{row['count']}次考试",
            "suffix": "分",
        }
        for index, row in enumerate(total_score_rows)
    ]
    avg_rows = list(exam_grouped.values())
    avg_rows.sort(key=lambda row: (
        -(row["value"] / row["count"] if row["count"] else 0),
        row["first_timestamp"] is None,
        row["first_timestamp"],
        row["sort_key"],
    ))
    avg_score = [
        {
            "rank": index + 1,
            "username": row["username"],
            "value": round(float(row["value"]) / row["count"], 1) if row["count"] else 0,
            "detail": f"共{row['count']}次考试",
            "suffix": "分",
        }
        for index, row in enumerate(avg_rows[:10])
    ]

    accuracy_by_user: dict[object, dict[str, Any]] = {}
    for uid, username, total, correct, first_at, _last_at, _last_id in user_stats:
        key = names.key(uid, None, username)
        row = accuracy_by_user.setdefault(key, {
            "username": names.name(key),
            "correct": 0,
            "total": 0,
            "first_timestamp": first_at,
            "sort_key": _sort_key(key),
        })
        row["correct"] += int(correct or 0)
        row["total"] += int(total or 0)
        if first_at and (row["first_timestamp"] is None or first_at < row["first_timestamp"]):
            row["first_timestamp"] = first_at
    accuracy_rows = [row for row in accuracy_by_user.values() if row["total"] >= 10]
    accuracy_rows.sort(key=lambda row: (
        -(row["correct"] / row["total"]),
        row["first_timestamp"] is None,
        row["first_timestamp"],
        row["sort_key"],
    ))
    accuracy = [
        {
            "rank": index + 1,
            "username": row["username"],
            "value": round(row["correct"] / row["total"] * 100, 1),
            "detail": f"共{row['total']}题",
            "suffix": "%",
        }
        for index, row in enumerate(accuracy_rows[:10])
    ]

    practice_grouped: dict[object, dict[str, Any]] = {}
    activity_grouped: dict[object, dict[str, Any]] = {}
    for source_type, uid, username, total, first_at, _last_at, _last_id in count_rows:
        key = names.key(uid, None, username)
        activity = activity_grouped.setdefault(key, {
            "username": names.name(key),
            "value": 0,
            "first_timestamp": first_at,
            "sort_key": _sort_key(key),
        })
        activity["value"] += int(total or 0)
        if first_at and (activity["first_timestamp"] is None or first_at < activity["first_timestamp"]):
            activity["first_timestamp"] = first_at
        if source_type == "practice":
            practice = practice_grouped.setdefault(key, {
                "username": names.name(key),
                "value": 0,
                "first_timestamp": first_at,
                "sort_key": _sort_key(key),
            })
            practice["value"] += int(total or 0)
            if first_at and (practice["first_timestamp"] is None or first_at < practice["first_timestamp"]):
                practice["first_timestamp"] = first_at

    def count_result(grouped: dict[object, dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
        rows = sort_rows([row for row in grouped.values() if row["value"] > 0])[:10]
        return [
            {
                "rank": index + 1,
                "username": row["username"],
                "value": int(row["value"]),
                "detail": f"{prefix}{row['value']}题",
                "suffix": "题",
            }
            for index, row in enumerate(rows)
        ]

    supplements_by_user: dict[object, dict[str, Any]] = {}
    for uid, username, total, first_at, _last_at, _last_id in supplement_rows:
        key = names.key(None, uid, username)
        row = supplements_by_user.setdefault(key, {
            "username": names.name(key),
            "value": 0,
            "first_timestamp": first_at,
            "sort_key": _sort_key(key),
        })
        row["value"] += int(total or 0)
        if first_at and (row["first_timestamp"] is None or first_at < row["first_timestamp"]):
            row["first_timestamp"] = first_at
    supplements_data = list(supplements_by_user.values())
    supplements_data.sort(key=lambda row: (
        -row["value"], row["first_timestamp"] is None, row["first_timestamp"], row["sort_key"],
    ))
    supplements = [
        {"rank": index + 1, "username": row["username"], "value": row["value"], "suffix": "次"}
        for index, row in enumerate(supplements_data[:10])
    ]
    return {
        "total_score": total_score,
        "avg_score": avg_score,
        "accuracy": accuracy,
        "attempts": count_result(practice_grouped, "练习"),
        "supplements": supplements,
        "activity": count_result(activity_grouped, "共"),
    }


def _load_history(db: Session) -> list[tuple[Any, list[Any]]]:
    """Load history rows and parse each immutable snapshot exactly once."""

    attempts = db.query(Attempt).filter(Attempt.answers.isnot(None)).all()
    practice_attempts = db.query(PracticeAttempt).all()
    records: list[Any] = [*attempts, *practice_attempts]
    history = [(record, list(historical_answered_items(record))) for record in records]
    logger.info(
        "statistics aggregate rankings records=%d answered_items=%d",
        len(records),
        sum(len(items) for _, items in history),
    )
    return history


def _scoped_items(record: Any, items: list[Any], bank_id: int | None) -> list[Any]:
    if bank_id is None:
        return items
    return [entry for entry in items if record_bank_id(record, entry[1]) == bank_id]


def _record_user_key(record: Any) -> Hashable:
    return UserNames.key(
        getattr(record, "user_id_snapshot", None),
        getattr(record, "user_id", None),
        getattr(record, "username_snapshot", None),
    )


def _build_rankings(db: Session, bank_id: int | None = None) -> dict[str, list[dict[str, Any]]]:
    """Build every global ranking from one history snapshot.

    The response keys match the existing ``type`` query values, so the legacy
    single-ranking endpoint and the combined endpoint share one path.

    Names go through the same resolver as the answer-facts reader (AC-REV4-13),
    and the exam score cards use the same bank-scoped SQL aggregate instead of
    materialising every in-bank attempt id in a Python set (AC-REV4-14).
    """

    history = _load_history(db)

    names = UserNames()
    observed_ids: set[int] = set()
    for record, _items in history:
        record_id = getattr(record, "user_id_snapshot", None) or getattr(record, "user_id", None)
        names.observe_row(
            user_id_snapshot=getattr(record, "user_id_snapshot", None),
            user_id=getattr(record, "user_id", None),
            username_snapshot=getattr(record, "username_snapshot", None),
            event_at=getattr(record, "timestamp", None),
            row_id=getattr(record, "id", None),
        )
        if record_id is not None:
            observed_ids.add(int(record_id))
    supplements = (
        db.query(KnowledgeSupplement)
        .filter(KnowledgeSupplement.status == "approved")
        .all()
    )
    for supplement in supplements:
        names.observe_row(
            user_id=getattr(supplement, "user_id", None),
            username_snapshot=supplement.username_snapshot,
            event_at=supplement.created_at,
            row_id=supplement.id,
        )
        if supplement.user_id is not None:
            observed_ids.add(int(supplement.user_id))
    if observed_ids:
        names.add_live_rows(db.query(User.id, User.username).filter(User.id.in_(observed_ids)).all())

    # A scoped exam card must count every submitted exam in the bank, including
    # a white paper.  Scope by the shared Attempt->bank attribution (immutable
    # ``bank_id_snapshot``; live ``Exam.bank_id`` only for legacy NULL rows)
    # instead of "does this attempt contain an answered question from the
    # bank".  The latter silently dropped white papers and made the card
    # disagree with the answer-facts path.
    attempt_query = db.query(
        Attempt.user_id,
        Attempt.user_id_snapshot,
        Attempt.username_snapshot,
        func.coalesce(func.sum(Attempt.score), 0).label("score"),
        func.count(Attempt.id).label("count"),
        func.min(Attempt.timestamp).label("first_timestamp"),
    ).outerjoin(Exam, Attempt.exam_id == Exam.id)
    attempt_condition = attempt_bank_condition(bank_id)
    if attempt_condition is not None:
        attempt_query = attempt_query.filter(attempt_condition)
    attempt_rows = attempt_query.group_by(
        Attempt.user_id,
        Attempt.user_id_snapshot,
        Attempt.username_snapshot,
    ).all()

    total_grouped: dict[object, dict[str, Any]] = {}
    for uid, uid_snapshot, username_snapshot, score, count, first_timestamp in attempt_rows:
        key = names.key(uid_snapshot, uid, username_snapshot)
        row = total_grouped.setdefault(key, {
            "username": names.name(key),
            "value": 0,
            "count": 0,
            "first_timestamp": first_timestamp,
            "sort_key": _sort_key(key),
        })
        row["value"] += int(score or 0)
        row["count"] += int(count or 0)
        if first_timestamp and (row["first_timestamp"] is None or first_timestamp < row["first_timestamp"]):
            row["first_timestamp"] = first_timestamp

    total_rows = sorted(
        total_grouped.values(),
        key=lambda row: (-row["value"], row["first_timestamp"] is None, row["first_timestamp"], row["sort_key"]),
    )
    total_score = [
        {
            "rank": i + 1,
            "username": row["username"],
            "value": int(row["value"]),
            "detail": f"共{row['count']}次考试",
            "suffix": "分",
        }
        for i, row in enumerate(total_rows[:10])
    ]
    avg_rows = sorted(
        total_grouped.values(),
        key=lambda row: (
            -(row["value"] / row["count"] if row["count"] else 0),
            row["first_timestamp"] is None,
            row["first_timestamp"],
            row["sort_key"],
        ),
    )
    avg_score = [
        {
            "rank": i + 1,
            "username": row["username"],
            "value": round(float(row["value"]) / row["count"], 1) if row["count"] else 0,
            "detail": f"共{row['count']}次考试",
            "suffix": "分",
        }
        for i, row in enumerate(avg_rows[:10])
    ]

    accuracy_grouped: dict[object, dict[str, Any]] = {}
    for record, items in history:
        scoped_items = _scoped_items(record, items, bank_id)
        if not scoped_items:
            continue
        key = _record_user_key(record)
        row = accuracy_grouped.setdefault(key, {
            "username": names.name(key),
            "correct": 0,
            "total": 0,
            "first_timestamp": getattr(record, "timestamp", None),
            "sort_key": _sort_key(key),
        })
        for _, item, answer, fallback_correct in scoped_items:
            row["total"] += 1
            row["correct"] += int(item_correct(item, answer) if item.get("answer") is not None else fallback_correct)
        timestamp = getattr(record, "timestamp", None)
        if timestamp and (row["first_timestamp"] is None or timestamp < row["first_timestamp"]):
            row["first_timestamp"] = timestamp

    accuracy_rows = [row for row in accuracy_grouped.values() if row["total"] >= 10]
    accuracy_rows.sort(key=lambda row: (
        -(row["correct"] / row["total"]),
        row["first_timestamp"] is None,
        row["first_timestamp"],
        row["sort_key"],
    ))
    accuracy = [
        {
            "rank": i + 1,
            "username": row["username"],
            "value": round(row["correct"] / row["total"] * 100, 1),
            "detail": f"共{row['total']}题",
            "suffix": "%",
        }
        for i, row in enumerate(accuracy_rows[:10])
    ]

    attempts_grouped: dict[object, dict[str, Any]] = {}
    activity_grouped: dict[object, dict[str, Any]] = {}
    for record, items in history:
        # Both cards below are answered-item volume, so scope each record's
        # items by the item's own bank exactly once.  A bank-scoped request must
        # not count another bank's answers, and a white paper has no items at
        # all so it can never add activity.
        scoped_items = _scoped_items(record, items, bank_id)
        timestamp = getattr(record, "timestamp", None)
        if isinstance(record, PracticeAttempt) and scoped_items:
            key = _record_user_key(record)
            row = attempts_grouped.setdefault(key, {
                "username": names.name(key),
                "total": 0,
                "first_timestamp": timestamp,
                "sort_key": _sort_key(key),
            })
            row["total"] += len(scoped_items)
            if timestamp and (row["first_timestamp"] is None or timestamp < row["first_timestamp"]):
                row["first_timestamp"] = timestamp

        if scoped_items:
            key = _record_user_key(record)
            row = activity_grouped.setdefault(key, {
                "username": names.name(key),
                "total": 0,
                "first_timestamp": timestamp,
                "sort_key": _sort_key(key),
            })
            row["total"] += len(scoped_items)
            if timestamp and (row["first_timestamp"] is None or timestamp < row["first_timestamp"]):
                row["first_timestamp"] = timestamp

    def _sort_count_rows(grouped: dict[object, dict[str, Any]]) -> list[dict[str, Any]]:
        rows = [row for row in grouped.values() if row["total"] > 0]
        rows.sort(key=lambda row: (-row["total"], row["first_timestamp"] is None, row["first_timestamp"], row["sort_key"]))
        return rows

    attempts_result = [
        {
            "rank": i + 1,
            "username": row["username"],
            "value": row["total"],
            "detail": f"练习{row['total']}题",
            "suffix": "题",
        }
        for i, row in enumerate(_sort_count_rows(attempts_grouped)[:10])
    ]
    activity = [
        {
            "rank": i + 1,
            "username": row["username"],
            "value": row["total"],
            "detail": f"共{row['total']}题",
            "suffix": "题",
        }
        for i, row in enumerate(_sort_count_rows(activity_grouped)[:10])
    ]

    supplement_grouped: dict[object, dict[str, Any]] = {}
    for supplement in supplements:
        # A supplement only ever carries the live ``user_id`` plus the frozen
        # ``username_snapshot``; both readers therefore build the same key.
        key = names.key(None, supplement.user_id, supplement.username_snapshot)
        row = supplement_grouped.setdefault(key, {
            "username": names.name(key),
            "value": 0,
            "first_timestamp": supplement.created_at,
            "sort_key": _sort_key(key),
        })
        row["value"] += 1
        if supplement.created_at and (row["first_timestamp"] is None or supplement.created_at < row["first_timestamp"]):
            row["first_timestamp"] = supplement.created_at
    supplement_rows = sorted(
        supplement_grouped.values(),
        key=lambda row: (-row["value"], row["first_timestamp"] is None, row["first_timestamp"], row["sort_key"]),
    )
    supplements_result = [
        {"rank": i + 1, "username": row["username"], "value": row["value"], "suffix": "次"}
        for i, row in enumerate(supplement_rows[:10])
    ]

    return {
        "total_score": total_score,
        "avg_score": avg_score,
        "accuracy": accuracy,
        "attempts": attempts_result,
        "supplements": supplements_result,
        "activity": activity,
    }


@router.get("/rankings/summary")
def rankings_summary(
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_ready_user_id),
):
    """Return all ranking cards from one history scan."""
    return _cached_rankings(db, bank_id)


@router.get("/rankings")
def global_rankings(
    type: str = Query("total_score"),
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_ready_user_id),
):
    return _cached_rankings(db, bank_id).get(type, [])
