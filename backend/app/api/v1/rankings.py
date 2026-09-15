from __future__ import annotations

import logging
from typing import Any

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
from app.services.history import (
    historical_answered_items,
    item_correct,
    record_bank_id,
    record_user_id,
    record_username,
)
from app.services.statistics_cache import statistics_cache
from app.services.attempt_scope import attempt_bank_condition, scoped_attempt_ids_query

router = APIRouter(prefix="/pk", tags=["rankings"])
logger = logging.getLogger(__name__)


# The summary and legacy single-card endpoints intentionally share one cache
# key.  Both responses are projections of the same full ranking snapshot; a
# shared key prevents a burst that mixes old and new clients from launching
# two identical history scans.
def _cached_rankings(db: Session, bank_id: int | None) -> dict[str, list[dict[str, Any]]]:
    return statistics_cache.get_or_compute(
        ("pk/rankings", bank_id),
        lambda: _build_rankings_from_facts_v2(db, bank_id) if settings.STATISTICS_FACT_READS else _build_rankings(db, bank_id),
    )


# Deprecated: this first-generation path grouped the exam cards out of
# ``AnswerFact`` rows, so a submitted white paper never appeared in total or
# average score.  Nothing calls it any more - the cache and the facts/legacy
# parity verifier both use ``_build_rankings_from_facts_v2``, which aggregates
# Attempt scalar columns.  Kept only until the dead-code cleanup batch; do not
# add a new caller.
def _build_rankings_from_facts(db: Session, bank_id: int | None = None) -> dict[str, list[dict[str, Any]]]:
    """Build ranking cards from compact answer-fact aggregates.

    Facts are one row per answered question, so this path never materialises
    Attempt/PracticeAttempt JSON snapshots.  Source-level grouping restores
    exam-attempt semantics for total/average score cards while the remaining
    cards aggregate directly by user and question events.
    """
    scoped = db.query(AnswerFact)
    if bank_id is not None:
        scoped = scoped.filter(AnswerFact.bank_id_snapshot == bank_id)
    user_names = {uid: name for uid, name in db.query(User.id, User.username).all()}

    def display_name(uid: int | None, snapshot: str | None) -> str:
        return snapshot or user_names.get(uid, f"用户#{uid or '已删除'}")

    source_rows = scoped.with_entities(
        AnswerFact.source_type,
        AnswerFact.source_id,
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
        func.sum(AnswerFact.awarded_score).label("score"),
        func.count(AnswerFact.id).label("items"),
        func.min(AnswerFact.answered_at).label("first_at"),
    ).group_by(
        AnswerFact.source_type,
        AnswerFact.source_id,
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
    ).all()

    total_grouped: dict[object, dict[str, Any]] = {}
    for source_type, _source_id, uid, username, score, _items, first_at in source_rows:
        if source_type != "exam":
            continue
        key = uid or username
        row = total_grouped.setdefault(key, {
            "username": display_name(uid, username),
            "value": 0,
            "count": 0,
            "first_timestamp": first_at,
        })
        row["value"] += int(score or 0)
        row["count"] += 1
        if first_at and (row["first_timestamp"] is None or first_at < row["first_timestamp"]):
            row["first_timestamp"] = first_at

    def sort_rows(grouped: dict[object, dict[str, Any]], value_key: str = "value") -> list[dict[str, Any]]:
        rows = list(grouped.values())
        rows.sort(key=lambda row: (-row[value_key], row["first_timestamp"] is None, row["first_timestamp"], row["username"]))
        return rows

    total_score = [
        {"rank": i + 1, "username": row["username"], "value": int(row["value"]),
         "detail": f"共{row['count']}次考试", "suffix": "分"}
        for i, row in enumerate(sort_rows(total_grouped)[:10])
    ]
    avg_rows = sorted(
        total_grouped.values(),
        key=lambda row: (-(row["value"] / row["count"] if row["count"] else 0),
                         row["first_timestamp"] is None, row["first_timestamp"], row["username"]),
    )
    avg_score = [
        {"rank": i + 1, "username": row["username"],
         "value": round(float(row["value"]) / row["count"], 1) if row["count"] else 0,
         "detail": f"共{row['count']}次考试", "suffix": "分"}
        for i, row in enumerate(avg_rows[:10])
    ]

    user_stats = scoped.with_entities(
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
        func.count(AnswerFact.id).label("total"),
        func.sum(case((AnswerFact.is_correct.is_(True), 1), else_=0)).label("correct"),
        func.min(AnswerFact.answered_at).label("first_at"),
    ).group_by(AnswerFact.user_id_snapshot, AnswerFact.username_snapshot).all()
    accuracy_rows = [
        {"username": display_name(uid, username), "correct": int(correct or 0),
         "total": int(total or 0), "first_timestamp": first_at}
        for uid, username, total, correct, first_at in user_stats
        if int(total or 0) >= 10
    ]
    accuracy_rows.sort(key=lambda row: (-row["correct"] / row["total"], row["first_timestamp"] is None,
                                       row["first_timestamp"], row["username"]))
    accuracy = [
        {"rank": i + 1, "username": row["username"], "value": round(row["correct"] / row["total"] * 100, 1),
         "detail": f"共{row['total']}题", "suffix": "%"}
        for i, row in enumerate(accuracy_rows[:10])
    ]

    count_rows = scoped.with_entities(
        AnswerFact.source_type,
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
        func.count(AnswerFact.id).label("total"),
        func.min(AnswerFact.answered_at).label("first_at"),
    ).group_by(AnswerFact.source_type, AnswerFact.user_id_snapshot, AnswerFact.username_snapshot).all()
    attempts_grouped: dict[object, dict[str, Any]] = {}
    activity_grouped: dict[object, dict[str, Any]] = {}
    for source_type, uid, username, total, first_at in count_rows:
        key = uid or username
        activity = activity_grouped.setdefault(key, {"username": display_name(uid, username), "total": 0, "first_timestamp": first_at})
        activity["total"] += int(total or 0)
        if first_at and (activity["first_timestamp"] is None or first_at < activity["first_timestamp"]):
            activity["first_timestamp"] = first_at
        if source_type == "practice":
            practice = attempts_grouped.setdefault(key, {"username": display_name(uid, username), "total": 0, "first_timestamp": first_at})
            practice["total"] += int(total or 0)
            if first_at and (practice["first_timestamp"] is None or first_at < practice["first_timestamp"]):
                practice["first_timestamp"] = first_at

    def count_result(grouped: dict[object, dict[str, Any]], detail_prefix: str) -> list[dict[str, Any]]:
        rows = [row for row in grouped.values() if row["total"] > 0]
        rows.sort(key=lambda row: (-row["total"], row["first_timestamp"] is None, row["first_timestamp"], row["username"]))
        return [{"rank": i + 1, "username": row["username"], "value": row["total"],
                 "detail": f"{detail_prefix}{row['total']}题", "suffix": "题"}
                for i, row in enumerate(rows[:10])]

    supplements_grouped: dict[object, dict[str, Any]] = {}
    for supplement in db.query(KnowledgeSupplement).filter(KnowledgeSupplement.status == "approved").all():
        uid = getattr(supplement, "user_id_snapshot", None) or supplement.user_id
        key = uid or supplement.username_snapshot
        row = supplements_grouped.setdefault(key, {"username": supplement.username_snapshot or user_names.get(uid, f"用户#{uid or '已删除'}"), "value": 0, "first_timestamp": supplement.created_at})
        row["value"] += 1
        if supplement.created_at and (row["first_timestamp"] is None or supplement.created_at < row["first_timestamp"]):
            row["first_timestamp"] = supplement.created_at
    supplement_rows = sorted(supplements_grouped.values(), key=lambda row: (-row["value"], row["first_timestamp"] is None, row["first_timestamp"], row["username"]))
    supplements = [{"rank": i + 1, "username": row["username"], "value": row["value"], "suffix": "次"}
                   for i, row in enumerate(supplement_rows[:10])]
    return {
        "total_score": total_score,
        "avg_score": avg_score,
        "accuracy": accuracy,
        "attempts": count_result(attempts_grouped, "练习"),
        "supplements": supplements,
        "activity": count_result(activity_grouped, "共"),
    }


def _build_rankings_from_facts_v2(db: Session, bank_id: int | None = None) -> dict[str, list[dict[str, Any]]]:
    """Build rankings from facts plus scalar Attempt exam aggregates.

    ``AnswerFact`` deliberately omits unanswered questions.  Consequently
    an exam-level ranking cannot be reconstructed from facts alone: a white
    paper still contributes one attempt and its scalar score (usually zero).
    This implementation reads only projected Attempt columns for exam cards,
    while all answered-item cards stay SQL ``GROUP BY`` aggregates.
    """

    scoped = db.query(AnswerFact)
    if bank_id is not None:
        scoped = scoped.filter(AnswerFact.bank_id_snapshot == bank_id)

    fact_user_rows = scoped.with_entities(
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
    ).distinct().all()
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
    ).outerjoin(Exam, Attempt.exam_id == Exam.id)
    attempt_condition = attempt_bank_condition(bank_id)
    if attempt_condition is not None:
        attempt_query = attempt_query.filter(attempt_condition)
    attempt_rows = attempt_query.group_by(
        Attempt.user_id,
        Attempt.user_id_snapshot,
        Attempt.username_snapshot,
    ).all()

    user_ids = {
        int(row[0]) for row in fact_user_rows if row[0] is not None
    }
    user_ids.update(int(row[0]) for row in attempt_rows if row[0] is not None)
    user_names = {
        int(uid): username
        for uid, username in db.query(User.id, User.username)
        .filter(User.id.in_(user_ids))
        .all()
    } if user_ids else {}

    def identity(uid: int | None, snapshot: str | None) -> tuple[object, str, tuple[int, object]]:
        stable_id = int(uid) if uid is not None else None
        key: object = stable_id if stable_id is not None else (snapshot or "")
        name = snapshot or (user_names.get(stable_id) if stable_id is not None else None) or (
            f"用户#{stable_id or '已删除'}"
        )
        return key, name, (0, stable_id) if stable_id is not None else (1, name)

    def sort_rows(rows: list[dict[str, Any]], metric: str = "value") -> list[dict[str, Any]]:
        rows.sort(key=lambda row: (
            -row[metric],
            row["first_timestamp"] is None,
            row["first_timestamp"],
            row["stable_key"],
        ))
        return rows

    # Exam-level score cards always use Attempt scalar score and count every
    # submitted exam, including rows with an empty answer map.
    exam_grouped: dict[object, dict[str, Any]] = {}
    for uid, uid_snapshot, username_snapshot, score, count, first_timestamp in attempt_rows:
        key, name, stable_key = identity(uid_snapshot or uid, username_snapshot)
        item = exam_grouped.setdefault(key, {
            "username": name,
            "value": 0,
            "count": 0,
            "first_timestamp": first_timestamp,
            "stable_key": stable_key,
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
        row["stable_key"],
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

    user_stats = scoped.with_entities(
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
        func.count(AnswerFact.id).label("total"),
        func.sum(case((AnswerFact.is_correct.is_(True), 1), else_=0)).label("correct"),
        func.min(AnswerFact.answered_at).label("first_at"),
    ).group_by(AnswerFact.user_id_snapshot, AnswerFact.username_snapshot).all()
    accuracy_by_user: dict[object, dict[str, Any]] = {}
    for uid, username, total, correct, first_at in user_stats:
        total_int = int(total or 0)
        key, name, stable_key = identity(uid, username)
        row = accuracy_by_user.setdefault(key, {
            "username": name,
            "correct": 0,
            "total": 0,
            "first_timestamp": first_at,
            "stable_key": stable_key,
        })
        row["correct"] += int(correct or 0)
        row["total"] += total_int
        if first_at and (row["first_timestamp"] is None or first_at < row["first_timestamp"]):
            row["first_timestamp"] = first_at
        # Prefer an explicit historical snapshot for display, while the map
        # key remains the immutable user ID.
        if username:
            row["username"] = username
    accuracy_rows = [row for row in accuracy_by_user.values() if row["total"] >= 10]
    accuracy_rows.sort(key=lambda row: (
        -(row["correct"] / row["total"]),
        row["first_timestamp"] is None,
        row["first_timestamp"],
        row["stable_key"],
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

    count_rows = scoped.with_entities(
        AnswerFact.source_type,
        AnswerFact.user_id_snapshot,
        AnswerFact.username_snapshot,
        func.count(AnswerFact.id).label("total"),
        func.min(AnswerFact.answered_at).label("first_at"),
    ).group_by(AnswerFact.source_type, AnswerFact.user_id_snapshot, AnswerFact.username_snapshot).all()
    practice_grouped: dict[object, dict[str, Any]] = {}
    activity_grouped: dict[object, dict[str, Any]] = {}
    for source_type, uid, username, total, first_at in count_rows:
        key, name, stable_key = identity(uid, username)
        activity = activity_grouped.setdefault(key, {
            "username": name, "value": 0, "first_timestamp": first_at, "stable_key": stable_key,
        })
        activity["value"] += int(total or 0)
        if first_at and (activity["first_timestamp"] is None or first_at < activity["first_timestamp"]):
            activity["first_timestamp"] = first_at
        if source_type == "practice":
            practice = practice_grouped.setdefault(key, {
                "username": name, "value": 0, "first_timestamp": first_at, "stable_key": stable_key,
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

    supplement_rows = db.query(
        KnowledgeSupplement.user_id,
        KnowledgeSupplement.username_snapshot,
        func.count(KnowledgeSupplement.id).label("total"),
        func.min(KnowledgeSupplement.created_at).label("first_at"),
    ).filter(
        KnowledgeSupplement.status == "approved",
    ).group_by(
        KnowledgeSupplement.user_id,
        KnowledgeSupplement.username_snapshot,
    ).all()
    supplements_by_user: dict[object, dict[str, Any]] = {}
    for uid, username, total, first_at in supplement_rows:
        key, name, stable_key = identity(uid, username)
        row = supplements_by_user.setdefault(key, {
            "username": name,
            "value": 0,
            "first_timestamp": first_at,
            "stable_key": stable_key,
        })
        row["value"] += int(total or 0)
        if first_at and (row["first_timestamp"] is None or first_at < row["first_timestamp"]):
            row["first_timestamp"] = first_at
        if username:
            row["username"] = username
    supplements_data = list(supplements_by_user.values())
    supplements_data.sort(key=lambda row: (
        -row["value"], row["first_timestamp"] is None, row["first_timestamp"], row["stable_key"],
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


def _username(record: Any, user_names: dict[int, str]) -> str:
    snapshot = record_username(record, "")
    if snapshot and not snapshot.startswith("用户#"):
        return snapshot
    user_id = record_user_id(record)
    return user_names.get(user_id, snapshot or f"用户#{user_id or '已删除'}")


def _user_key(record: Any) -> object:
    return record_user_id(record) or record_username(record)


def _load_history(db: Session) -> tuple[list[Attempt], list[PracticeAttempt], list[tuple[Any, list[Any]]]]:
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
    return attempts, practice_attempts, history


def _scoped_items(record: Any, items: list[Any], bank_id: int | None) -> list[Any]:
    if bank_id is None:
        return items
    return [entry for entry in items if record_bank_id(record, entry[1]) == bank_id]


def _build_rankings(db: Session, bank_id: int | None = None) -> dict[str, list[dict[str, Any]]]:
    """Build every global ranking from one history snapshot.

    The response keys match the existing ``type`` query values, so the legacy
    single-ranking endpoint and the combined endpoint share one path.
    """
    user_names = {
        user_id: username
        for user_id, username in db.query(User.id, User.username).all()
    }
    attempts, _, history = _load_history(db)

    # A scoped exam card must count every submitted exam in the bank, including
    # a white paper.  Scope by the shared Attempt->bank attribution (immutable
    # ``bank_id_snapshot``; live ``Exam.bank_id`` only for legacy NULL rows)
    # instead of "does this attempt contain an answered question from the
    # bank".  The latter silently dropped white papers and made the card
    # disagree with the answer-facts path.
    scoped_attempt_ids: set[int] | None = None
    if bank_id is not None:
        scoped_attempt_ids = {
            int(attempt_id)
            for (attempt_id,) in scoped_attempt_ids_query(db, bank_id).all()
        }

    total_grouped: dict[object, dict[str, Any]] = {}
    for record in attempts:
        if scoped_attempt_ids is not None and int(record.id) not in scoped_attempt_ids:
            continue
        key = _user_key(record)
        row = total_grouped.setdefault(key, {
            "username": _username(record, user_names),
            "value": 0,
            "count": 0,
            "first_timestamp": record.timestamp,
        })
        row["value"] += record.score or 0
        row["count"] += 1
        if record.timestamp and (row["first_timestamp"] is None or record.timestamp < row["first_timestamp"]):
            row["first_timestamp"] = record.timestamp

    total_rows = sorted(
        total_grouped.values(),
        key=lambda row: (-row["value"], row["first_timestamp"] is None, row["first_timestamp"], row["username"]),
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
            row["username"],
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
        key = _user_key(record)
        row = accuracy_grouped.setdefault(key, {
            "username": _username(record, user_names),
            "correct": 0,
            "total": 0,
            "first_timestamp": record.timestamp,
        })
        for _, item, answer, fallback_correct in scoped_items:
            row["total"] += 1
            row["correct"] += int(item_correct(item, answer) if item.get("answer") is not None else fallback_correct)
        if record.timestamp and (row["first_timestamp"] is None or record.timestamp < row["first_timestamp"]):
            row["first_timestamp"] = record.timestamp

    accuracy_rows = [row for row in accuracy_grouped.values() if row["total"] >= 10]
    accuracy_rows.sort(key=lambda row: (
        -(row["correct"] / row["total"]),
        row["first_timestamp"] is None,
        row["first_timestamp"],
        row["username"],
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
        if isinstance(record, PracticeAttempt) and scoped_items:
            key = _user_key(record)
            row = attempts_grouped.setdefault(key, {
                "username": _username(record, user_names),
                "total": 0,
                "first_timestamp": record.timestamp,
            })
            row["total"] += len(scoped_items)
            if record.timestamp and (row["first_timestamp"] is None or record.timestamp < row["first_timestamp"]):
                row["first_timestamp"] = record.timestamp

        if scoped_items:
            key = _user_key(record)
            row = activity_grouped.setdefault(key, {
                "username": _username(record, user_names),
                "total": 0,
                "first_timestamp": record.timestamp,
            })
            row["total"] += len(scoped_items)
            if record.timestamp and (row["first_timestamp"] is None or record.timestamp < row["first_timestamp"]):
                row["first_timestamp"] = record.timestamp

    def _sort_count_rows(grouped: dict[object, dict[str, Any]]) -> list[dict[str, Any]]:
        rows = [row for row in grouped.values() if row["total"] > 0]
        rows.sort(key=lambda row: (-row["total"], row["first_timestamp"] is None, row["first_timestamp"], row["username"]))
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
    supplements = db.query(KnowledgeSupplement).filter(KnowledgeSupplement.status == "approved").all()
    for supplement in supplements:
        # Older deployments only have ``user_id`` and ``username_snapshot``.
        # Keep ranking history compatible with both old and newer rows/models.
        supplement_user_id = getattr(supplement, "user_id_snapshot", None)
        key = supplement_user_id or supplement.user_id or supplement.username_snapshot
        name = supplement.username_snapshot or user_names.get(supplement.user_id, f"用户#{supplement.user_id or '已删除'}")
        row = supplement_grouped.setdefault(key, {
            "username": name,
            "value": 0,
            "first_timestamp": supplement.created_at,
        })
        row["value"] += 1
        if supplement.created_at and (row["first_timestamp"] is None or supplement.created_at < row["first_timestamp"]):
            row["first_timestamp"] = supplement.created_at
    supplement_rows = sorted(
        supplement_grouped.values(),
        key=lambda row: (-row["value"], row["first_timestamp"] is None, row["first_timestamp"], row["username"]),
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
