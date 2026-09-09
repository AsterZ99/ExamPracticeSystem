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


def _iter_records(db: Session, bank_id: int | None = None):
    records = [
        *db.query(Attempt).filter(Attempt.answers.isnot(None)).all(),
        *db.query(PracticeAttempt).all(),
    ]
    for record in records:
        items = []
        for qid, item, answer, correct in historical_answered_items(record):
            if bank_id is not None and record_bank_id(record, item) != bank_id:
                continue
            items.append((qid, item, answer, correct))
        if items:
            yield record, items


@router.get("/rankings")
def global_rankings(
    type: str = Query("total_score"),
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_current_user_id),
):
    user_names = {u.id: u.username for u in db.query(User).all()}

    if type in {"total_score", "avg_score"}:
        grouped: dict[object, dict[str, Any]] = {}
        for record in db.query(Attempt).filter(Attempt.answers.isnot(None)).all():
            if bank_id is not None and not any(
                record_bank_id(record, item) == bank_id
                for _, item, _, _ in historical_answered_items(record)
            ):
                continue
            key = _user_key(record)
            row = grouped.setdefault(key, {
                "username": _username(record, user_names),
                "value": 0,
                "count": 0,
                "first_timestamp": record.timestamp,
            })
            row["value"] += record.score or 0
            row["count"] += 1
            if record.timestamp and (row["first_timestamp"] is None or record.timestamp < row["first_timestamp"]):
                row["first_timestamp"] = record.timestamp
        for row in grouped.values():
            if type == "avg_score":
                row["value"] = row["value"] / row["count"] if row["count"] else 0
        rows = sorted(
            grouped.values(),
            key=lambda row: (-row["value"], row["first_timestamp"] is None, row["first_timestamp"], row["username"]),
        )
        return [
            {
                "rank": i + 1,
                "username": row["username"],
                "value": round(float(row["value"]), 1) if type == "avg_score" else int(row["value"]),
                "detail": f"共{row['count']}次考试",
                "suffix": "分",
            }
            for i, row in enumerate(rows[:10])
        ]

    if type == "accuracy":
        grouped: dict[object, dict[str, Any]] = {}
        for record, items in _iter_records(db, bank_id):
            key = _user_key(record)
            row = grouped.setdefault(key, {
                "username": _username(record, user_names),
                "correct": 0,
                "total": 0,
                "first_timestamp": record.timestamp,
            })
            for _, item, answer, fallback_correct in items:
                row["total"] += 1
                row["correct"] += int(item_correct(item, answer) if item.get("answer") is not None else fallback_correct)
            if record.timestamp and (row["first_timestamp"] is None or record.timestamp < row["first_timestamp"]):
                row["first_timestamp"] = record.timestamp
        rows = [row for row in grouped.values() if row["total"] >= 10]
        rows.sort(key=lambda row: (
            -(row["correct"] / row["total"]),
            row["first_timestamp"] is None,
            row["first_timestamp"],
            row["username"],
        ))
        return [
            {
                "rank": i + 1,
                "username": row["username"],
                "value": round(row["correct"] / row["total"] * 100, 1),
                "detail": f"共{row['total']}题",
                "suffix": "%",
            }
            for i, row in enumerate(rows[:10])
        ]

    if type == "supplements":
        grouped: dict[object, dict[str, Any]] = {}
        supplements = db.query(KnowledgeSupplement).filter(KnowledgeSupplement.status == "approved").all()
        for supplement in supplements:
            key = supplement.user_id_snapshot or supplement.user_id or supplement.username_snapshot
            name = supplement.username_snapshot or user_names.get(supplement.user_id, f"用户#{supplement.user_id or '已删除'}")
            row = grouped.setdefault(key, {"username": name, "value": 0, "first_timestamp": supplement.created_at})
            row["value"] += 1
            if supplement.created_at and (row["first_timestamp"] is None or supplement.created_at < row["first_timestamp"]):
                row["first_timestamp"] = supplement.created_at
        rows = sorted(grouped.values(), key=lambda row: (-row["value"], row["first_timestamp"] is None, row["first_timestamp"], row["username"]))
        return [
            {"rank": i + 1, "username": row["username"], "value": row["value"], "suffix": "次"}
            for i, row in enumerate(rows[:10])
        ]

    if type in {"attempts", "activity"}:
        grouped: dict[object, dict[str, Any]] = {}
        for record, items in _iter_records(db, bank_id if type == "attempts" else None):
            if type == "attempts" and not isinstance(record, PracticeAttempt):
                continue
            key = _user_key(record)
            row = grouped.setdefault(key, {"username": _username(record, user_names), "total": 0, "first_timestamp": record.timestamp})
            row["total"] += len(items)
            if record.timestamp and (row["first_timestamp"] is None or record.timestamp < row["first_timestamp"]):
                row["first_timestamp"] = record.timestamp
        rows = [row for row in grouped.values() if row["total"] > 0]
        rows.sort(key=lambda row: (-row["total"], row["first_timestamp"] is None, row["first_timestamp"], row["username"]))
        return [
            {
                "rank": i + 1,
                "username": row["username"],
                "value": row["total"],
                "detail": f"练习{row['total']}题" if type == "attempts" else f"共{row['total']}题",
                "suffix": "题",
            }
            for i, row in enumerate(rows[:10])
        ]

    return []
