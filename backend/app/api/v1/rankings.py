from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user_id
from app.models.attempt import Attempt
from app.models.practice_attempt import PracticeAttempt
from app.models.knowledge_supplement import KnowledgeSupplement
from app.models.user import User
from app.services.history import (
    historical_answered_items,
    item_correct,
    record_bank_id,
    record_user_id,
    record_username,
)

router = APIRouter(prefix="/pk", tags=["rankings"])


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
    history_by_record = {id(record): items for record, items in history}

    total_grouped: dict[object, dict[str, Any]] = {}
    for record in attempts:
        items = history_by_record[id(record)]
        if bank_id is not None and not _scoped_items(record, items, bank_id):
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
        if isinstance(record, PracticeAttempt):
            scoped_items = _scoped_items(record, items, bank_id)
            if scoped_items:
                key = _user_key(record)
                row = attempts_grouped.setdefault(key, {
                    "username": _username(record, user_names),
                    "total": 0,
                    "first_timestamp": record.timestamp,
                })
                row["total"] += len(scoped_items)
                if record.timestamp and (row["first_timestamp"] is None or record.timestamp < row["first_timestamp"]):
                    row["first_timestamp"] = record.timestamp

        if items:
            key = _user_key(record)
            row = activity_grouped.setdefault(key, {
                "username": _username(record, user_names),
                "total": 0,
                "first_timestamp": record.timestamp,
            })
            row["total"] += len(items)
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
    _user_id: int = Depends(get_current_user_id),
):
    """Return all ranking cards from one history scan."""
    return _build_rankings(db, bank_id)


@router.get("/rankings")
def global_rankings(
    type: str = Query("total_score"),
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_current_user_id),
):
    return _build_rankings(db, bank_id).get(type, [])
