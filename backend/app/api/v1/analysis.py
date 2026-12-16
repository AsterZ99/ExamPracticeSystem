from typing import Any
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session
from sqlalchemy import and_, case, func
from sqlalchemy.exc import IntegrityError
from app.core.database import get_db
from app.core.config import settings
from app.core.time import now_beijing
from app.core.security import get_ready_user_id, require_admin
from app.models.question import Question
from app.models.attempt import Attempt
from app.models.practice_attempt import PracticeAttempt
from app.models.wrong import Wrong
from app.models.question_bank import QuestionBank
from app.models.user import User
from app.models.answer_fact import AnswerFact
from app.schemas.question_bank import BankOut
from app.services.answers import (
    is_correct_answer,
    normalize_answer,
    normalize_judge,
    update_wrong_on_correct,
    update_wrong_on_incorrect,
)
from app.services.history import (
    answer_present,
    historical_answered_items,
    item_correct,
    record_bank_id,
    record_bank_name,
    record_user_id,
    record_username,
)
from app.services.statistics_cache import invalidate_statistics_cache, statistics_cache
from app.services.answer_facts import add_answer_facts, build_answer_facts
from app.services.display_names import USER_FALLBACK, BankNames, UserNames
from app.services.statistics_facts import answer_facts_ready, collect_statistics_from_facts
from app.services.attempt_scope import scoped_attempt_count

router = APIRouter(prefix="/analysis", tags=["analysis"])
logger = logging.getLogger(__name__)


def _recent_user_id(user_id_snapshot: Any, user_id: Any) -> int | None:
    """The ``user_id`` shown on a recent-submission card.

    Immutable snapshot first, matching ``record_user_id`` and
    ``stable_user_key``.  Both read paths call this, because they previously
    disagreed (the facts path preferred the live ``user_id``) and emitted a
    different id for the same attempt (AUD5-06).
    """

    for candidate in (user_id_snapshot, user_id):
        if candidate is not None:
            return int(candidate)
    return None


def _question_dict(question: Question) -> dict[str, Any]:
    return {
        "id": question.id,
        "type": question.type,
        "content": question.content,
        "options": question.options,
        "answer": question.answer,
        "explanation": question.explanation,
        "tags": list(question.tags or []),
        "bank_id": question.bank_id,
    }


def _historical_item(item: dict[str, Any], question: Question | None) -> dict[str, Any]:
    """Merge a legacy/current question fallback without overwriting snapshots."""
    merged = _question_dict(question) if question else {"id": item.get("id")}
    merged.update(item)
    return merged


def _collect_statistics(db: Session, bank_id: int | None = None) -> dict[str, Any]:
    """Aggregate answered historical events, including deleted questions/banks."""
    if settings.STATISTICS_FACT_READS:
        # WP-5：运行时保护——answer_facts 为空（未回填/回填失败）时若直接走 facts，
        # 面板会静默显示 0。此时回退 legacy 并记录 error，等待人工修复回填。
        if answer_facts_ready(db):
            return collect_statistics_from_facts(db, bank_id)
        logger.error(
            "STATISTICS_FACT_READS=true 但 answer_facts 为空：已回退 legacy。"
            "请先完成 backfill_answer_facts 并通过 verify_answer_facts 对账后再开启 reads"
        )
    current_questions = {q.id: q for q in db.query(Question).all()}
    bank_names = {bank.id: bank.name for bank in db.query(QuestionBank).all()}
    total_count: dict[int, int] = {}
    correct_count: dict[int, int] = {}
    wrong_users: dict[int, set[object]] = {}
    metadata: dict[int, dict[str, Any]] = {}
    type_stats: dict[str, dict[str, int]] = {}
    active_users: set[object] = set()
    exam_attempts = 0
    practice_items = 0
    aggregate_records = 0

    def consume(record: Any, is_exam: bool) -> None:
        nonlocal exam_attempts, practice_items, aggregate_records
        matched = False
        user_key: object = record_user_id(record) or record_username(record)
        for qid, raw_item, user_answer, fallback_correct in historical_answered_items(record):
            item = _historical_item(raw_item, current_questions.get(qid))
            if not isinstance(item.get("type"), str):
                continue
            if not item.get("bank_name") and item.get("bank_id") in bank_names:
                item["bank_name"] = bank_names[item["bank_id"]]
            item_bank_id = record_bank_id(record, item)
            if bank_id is not None and item_bank_id != bank_id:
                continue
            matched = True
            metadata[qid] = item
            total_count[qid] = total_count.get(qid, 0) + 1
            correct = item_correct(item, user_answer) if item.get("answer") is not None else fallback_correct
            if correct:
                correct_count[qid] = correct_count.get(qid, 0) + 1
            else:
                wrong_users.setdefault(qid, set()).add(user_key)
            question_type = str(item["type"])
            stats = type_stats.setdefault(question_type, {"total": 0, "correct": 0})
            stats["total"] += 1
            if correct:
                stats["correct"] += 1
            if not is_exam:
                practice_items += 1
        if matched:
            aggregate_records += 1
            active_users.add(user_key)
            if is_exam:
                exam_attempts += 1

    for attempt in db.query(Attempt).filter(Attempt.answers.isnot(None)).all():
        consume(attempt, True)
    for practice in db.query(PracticeAttempt).all():
        consume(practice, False)

    # Exam-level metrics include submitted white papers even though they have
    # no answered-item facts. Counting Attempt scalar rows directly keeps this
    # legacy fallback identical to the facts path, including the shared bank
    # attribution that decides which exams exist inside a bank.
    exam_attempts = scoped_attempt_count(db, bank_id)

    logger.info(
        "statistics aggregate bank_id=%s records=%d answered_items=%d",
        bank_id,
        aggregate_records,
        sum(total_count.values()),
    )

    # Both providers expose bounded counts rather than per-entity id sets, so a
    # dashboard response cannot grow with the number of distinct users.  The
    # legacy path still needs the sets while it walks the historical records,
    # but they are discarded at this boundary.
    return {
        "total_count": total_count,
        "correct_count": correct_count,
        "wrong_user_counts": {
            qid: len(users) for qid, users in wrong_users.items()
        },
        "metadata": metadata,
        "type_stats": type_stats,
        "active_user_count": len(active_users),
        "current_question_ids": set(current_questions),
        "exam_attempts": exam_attempts,
        "practice_items": practice_items,
    }


def _compute_analysis_questions(
    bank_id: int | None = Query(None),
    min_attempts: int = Query(3, ge=1),
    limit: int = Query(50, ge=1, le=200),
    sort: str = Query("wrongs", pattern="^(wrongs|difficulty)$"),
    db: Session = Depends(get_db),
    _=Depends(get_ready_user_id),
):
    """Per-question analysis: correct rate & wrong frequency."""
    stats = _collect_statistics(db, bank_id)
    result = []
    for qid, tc in stats["total_count"].items():
        if tc < min_attempts:
            continue
        item = stats["metadata"].get(qid, {"id": qid, "content": "（原题目已删除）", "type": "unknown"})
        cc = stats["correct_count"].get(qid, 0)
        ic = tc - cc
        uuw = stats["wrong_user_counts"].get(qid, 0)
        result.append({
            "question_id": qid,
            "content": item.get("content", "（原题目已删除）"),
            "type": item.get("type", "unknown"),
            "bank_id": item.get("bank_id"),
            "bank_name": item.get("bank_name") or "已删除题库",
            "deleted": item.get("deleted", qid not in stats["current_question_ids"]),
            "total_attempts": tc,
            "correct_count": cc,
            "correct_rate": round(cc / tc, 4),
            "wrong_count": ic,
            "unique_users_wrong": uuw,
        })

    if sort == "difficulty":
        result.sort(key=lambda r: r["correct_rate"])
    else:
        result.sort(key=lambda r: -r["wrong_count"])

    return result[:limit]


@router.get("/questions")
def analysis_questions(
    bank_id: int | None = Query(None),
    min_attempts: int = Query(3, ge=1),
    limit: int = Query(50, ge=1, le=200),
    sort: str = Query("wrongs", pattern="^(wrongs|difficulty)$"),
    db: Session = Depends(get_db),
    _=Depends(get_ready_user_id),
):
    return statistics_cache.get_or_compute(
        ("analysis/questions", bank_id, min_attempts, limit, sort),
        lambda: _compute_analysis_questions(
            bank_id=bank_id,
            min_attempts=min_attempts,
            limit=limit,
            sort=sort,
            db=db,
        ),
    )


def _compute_analysis_dashboard(
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _=Depends(get_ready_user_id),
):
    """Summary dashboard stats for analysis."""
    stats = _collect_statistics(db, bank_id)
    if not stats["total_count"]:
        return {
            "total_questions_attempted": 0,
            "exam_attempts": 0,
            "practice_items": 0,
            "total_users_active": 0,
            "overall_correct_rate": 0,
            "worst_questions": [],
            "most_wrong_questions": [],
        }

    total_count = stats["total_count"]
    correct_count = stats["correct_count"]
    total_correct = sum(correct_count.values())
    total_answered = sum(total_count.values())

    worst = []
    most_wrong = []

    for qid, tc in total_count.items():
        if tc < 3:
            continue
        item = stats["metadata"].get(qid, {})
        cc = correct_count.get(qid, 0)
        ic = tc - cc  # incorrect count derived from attempts (consistent with correct_rate)
        uuw = stats["wrong_user_counts"].get(qid, 0)
        item = {
            "question_id": qid,
            "content": item.get("content", "（原题目已删除）"),
            "type": item.get("type", "unknown"),
            "bank_id": item.get("bank_id"),
            "bank_name": item.get("bank_name") or "已删除题库",
            "total_attempts": tc,
            "correct_rate": round(cc / tc, 4),
            "wrong_count": ic,
            "unique_users_wrong": uuw,
        }
        if ic > 0:
            worst.append(item)
            most_wrong.append(item)

    worst.sort(key=lambda x: x["correct_rate"])
    most_wrong.sort(key=lambda x: -x["wrong_count"])

    type_labels = {"single": "单选题", "multiple": "多选题", "judge": "判断题", "fill": "填空题", "essay": "简答题"}
    type_accuracy = [
        {
            "type": t,
            "label": type_labels.get(t, t),
            "total": s["total"],
            "correct": s["correct"],
            "correct_rate": round(s["correct"] / s["total"], 4) if s["total"] else 0,
        }
        for t, s in sorted(stats["type_stats"].items())
    ]

    return {
        "total_questions_attempted": sum(total_count.values()),
        "exam_attempts": stats["exam_attempts"],
        "practice_items": stats["practice_items"],
        "total_users_active": stats["active_user_count"],
        "overall_correct_rate": round(total_correct / total_answered, 4) if total_answered else 0,
        "type_accuracy": type_accuracy,
        "worst_questions": worst[:10],
        "most_wrong_questions": most_wrong[:10],
    }


@router.get("/dashboard")
def analysis_dashboard(
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _=Depends(get_ready_user_id),
):
    return statistics_cache.get_or_compute(
        ("analysis/dashboard", bank_id),
        lambda: _compute_analysis_dashboard(bank_id=bank_id, db=db),
    )


def _compute_admin_dashboard(
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """Admin operational dashboard: user activity, bank usage, type accuracy, recent submissions."""

    if settings.STATISTICS_FACT_READS:
        if answer_facts_ready(db):
            return _compute_admin_dashboard_from_facts(db)
        logger.error("STATISTICS_FACT_READS=true 但 answer_facts 为空：管理员看板回退 legacy")

    # Parse each historical snapshot once.  The previous implementation
    # walked the same JSON snapshots separately for activity and bank usage,
    # which became expensive as the history grew.
    history = [
        (record, True, list(historical_answered_items(record)))
        for record in db.query(Attempt).filter(Attempt.answers.isnot(None)).all()
    ]
    history.extend(
        (record, False, list(historical_answered_items(record)))
        for record in db.query(PracticeAttempt).all()
    )
    logger.info(
        "statistics aggregate admin-dashboard records=%d answered_items=%d",
        len(history),
        sum(len(items) for _, _, items in history),
    )

    # Observe every historical name before resolving any of them, so the
    # displayed snapshot cannot depend on the order the query returned rows in
    # (AC-REV4-13).
    names = UserNames()
    bank_names = BankNames()
    observed_user_ids: set[int] = set()
    for record, _is_exam, items in history:
        names.observe_row(
            user_id_snapshot=getattr(record, "user_id_snapshot", None),
            user_id=getattr(record, "user_id", None),
            username_snapshot=getattr(record, "username_snapshot", None),
            event_at=getattr(record, "timestamp", None),
            row_id=getattr(record, "id", None),
        )
        observed_id = record_user_id(record)
        if observed_id is not None:
            observed_user_ids.add(int(observed_id))
        for _, item, _, _ in items:
            bank_names.observe_row(
                bank_id_snapshot=record_bank_id(record, item),
                bank_name_snapshot=record_bank_name(record, item),
                event_at=getattr(record, "timestamp", None),
                row_id=getattr(record, "id", None),
            )

    # The recent-submission cards are a third source of user identities.  A
    # white paper carries no answered item, so it never reaches ``history`` and
    # its author would otherwise be absent from the observation set - which is
    # how a renamed user kept showing their old name here while the activity
    # board already showed the current one (AUD5-06).  The rows are fetched and
    # observed in this phase, before any name is resolved.
    recent_attempts = (
        db.query(Attempt)
        .order_by(Attempt.timestamp.desc(), Attempt.id.desc())
        .limit(20)
        .all()
    )
    for attempt in recent_attempts:
        names.observe_row(
            user_id_snapshot=attempt.user_id_snapshot,
            user_id=attempt.user_id,
            username_snapshot=attempt.username_snapshot,
            event_at=attempt.timestamp,
            row_id=attempt.id,
        )
        recent_user_id = record_user_id(attempt)
        if recent_user_id is not None:
            observed_user_ids.add(int(recent_user_id))

    if observed_user_ids:
        names.add_live_rows(
            db.query(User.id, User.username).filter(User.id.in_(observed_user_ids)).all()
        )
    bank_names.add_live_rows(db.query(QuestionBank.id, QuestionBank.name).all())

    # 1. User activity ranking (top 20), counted from immutable events.
    activity_map: dict[object, dict[str, Any]] = {}
    for record, _is_exam, items in history:
        # 白卷（无已答项）只计入 exam 级卡片，绝不进入“活跃度/答题量”排行
        # （frozen 语义见 attempt_scope：activity 只由已答项定义）。此前会对
        # len(items)==0 的 record 也建一行，导致“只有白卷的用户”以答题量 0 上榜。
        if not items:
            continue
        key = names.key(
            getattr(record, "user_id_snapshot", None),
            getattr(record, "user_id", None),
            getattr(record, "username_snapshot", None),
        )
        item = activity_map.setdefault(key, {
            "user_id": record_user_id(record),
            "username": names.name(key),
            "attempt_count": 0,
            "total_score": 0,
        })
        item["attempt_count"] += len(items)
        if isinstance(record, Attempt):
            item["total_score"] += record.score or 0

    user_activity = sorted(
        activity_map.values(),
        key=lambda item: (
            -item["attempt_count"],
            item["user_id"] is None,
            item["user_id"] if item["user_id"] is not None else 0,
            item["username"],
        ),
    )[:20]

    # 2. Bank usage.  Historical bank names are retained even when the bank
    # row no longer exists, while a live bank always shows its current name.
    bank_usage_counts: dict[int | None, int] = {}
    for record, _is_exam, items in history:
        for _, item, _, _ in items:
            historical_bank_id = record_bank_id(record, item)
            bank_usage_counts[historical_bank_id] = bank_usage_counts.get(historical_bank_id, 0) + 1
    bank_usage_map: dict[int | None, dict[str, Any]] = {
        bank.id: {"bank_id": bank.id, "attempt_count": bank_usage_counts.pop(bank.id, 0)}
        for bank in db.query(QuestionBank).order_by(QuestionBank.sort_order, QuestionBank.id).all()
    }
    for historical_bank_id, count in bank_usage_counts.items():
        bank_usage_map.setdefault(
            historical_bank_id, {"bank_id": historical_bank_id, "attempt_count": 0}
        )["attempt_count"] += count
    # Preserve an explicit unknown/deleted-bank bucket when legacy history
    # contains events without a recoverable bank ID.
    bank_usage_map.setdefault(None, {"bank_id": None, "attempt_count": 0})
    for key, row in bank_usage_map.items():
        row["bank_name"] = bank_names.name(key)
    bank_usage = list(bank_usage_map.values())

    # 3. Recent submissions (latest 20).  The name is resolved through the
    # shared resolver, so a rename is reflected here exactly as it is on the
    # activity board (AUD5-06).  ``Attempt.id`` breaks timestamp ties so the
    # card order is deterministic and identical on both read paths.
    recent_submissions = [
        {
            "attempt_id": a.id,
            "user_id": _recent_user_id(a.user_id_snapshot, a.user_id),
            "username": names.name(
                names.key(a.user_id_snapshot, a.user_id, a.username_snapshot)
            ),
            "exam_id": a.exam_id,
            "exam_name": a.exam_name_snapshot or f"试卷#{a.exam_id or '已删除'}",
            "score": a.score,
            "timestamp": a.timestamp.isoformat() if a.timestamp else None,
        }
        for a in recent_attempts
    ]

    return {
        "user_activity": user_activity,
        "bank_usage": bank_usage,
        "recent_submissions": recent_submissions,
    }


@router.get("/admin-dashboard")
def admin_dashboard(
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    return statistics_cache.get_or_compute(
        ("analysis/admin-dashboard",),
        lambda: _compute_admin_dashboard(db=db),
    )


@router.post("/generate-bank", response_model=BankOut, status_code=status.HTTP_201_CREATED)
def generate_mistake_bank(
    name: str | None = Query(None, min_length=1, max_length=100),
    description: str = Query(""),
    source_bank_id: int | None = Query(None),
    threshold: float = Query(0.4, ge=0.0, le=1.0),
    thresholds: str | None = Query(
        None,
        description="按题型覆盖阈值的 JSON 对象，如 {\"single\":0.5,\"judge\":0.6}；未列出的题型用 threshold",
    ),
    max_questions: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """Generate a new bank from difficult questions (correct_rate <= type threshold)."""
    import json

    per_type_thresholds: dict[str, float] = {}
    if thresholds:
        try:
            raw = json.loads(thresholds)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="thresholds 必须是合法的 JSON 对象") from exc
        if not isinstance(raw, dict):
            raise HTTPException(status_code=400, detail="thresholds 必须是 JSON 对象")
        for key, value in raw.items():
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=f"thresholds[{key!r}] 必须是 0~1 的数字") from exc
            if not 0.0 <= number <= 1.0:
                raise HTTPException(status_code=400, detail=f"thresholds[{key!r}] 必须在 0~1 之间")
            per_type_thresholds[str(key)] = number

    # Auto-construct name if not provided
    if not name:
        if source_bank_id:
            src = db.query(QuestionBank).filter(QuestionBank.id == source_bank_id).first()
            name = f"{src.name}易错题集" if src else "易错题集"
        else:
            name = "易错题集"

    q_filter = []
    if source_bank_id:
        q_filter.append(Question.bank_id == source_bank_id)
    questions = db.query(Question).filter(*q_filter).all()
    q_ids = [q.id for q in questions]
    if not q_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No questions found in source bank")

    source_stats = _collect_statistics(db, source_bank_id)
    correct_count = source_stats["correct_count"]
    total_count = source_stats["total_count"]

    selected = []
    for q in questions:
        tc = total_count.get(q.id, 0)
        if tc < 3:
            continue
        cc = correct_count.get(q.id, 0)
        rate = cc / tc
        limit = per_type_thresholds.get(str(q.type), threshold)
        if rate <= limit:
            selected.append(q.id)

    if not selected:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No difficult questions found at this threshold")

    selected = selected[:max_questions]

    id_to_question = {q.id: q for q in questions}
    bank = QuestionBank(
        name=name,
        description=description,
        sort_order=(db.query(func.max(QuestionBank.sort_order)).scalar() or -1) + 1,
        source_config={
            "type": "auto_mistake",
            "question_ids": selected,
            "threshold": threshold,
            "thresholds": per_type_thresholds,
            "source_bank_id": source_bank_id,
            "generated_at": now_beijing().isoformat(),
            "total_questions": len(selected),
        },
    )
    db.add(bank)
    db.flush()  # 先拿到 bank.id

    # 将易错题目复制进新题库（原题库保持不动），否则生成的题库是空壳
    for qid in selected:
        src = id_to_question[qid]
        db.add(Question(
            type=src.type,
            content=src.content,
            options=src.options,
            answer=src.answer,
            explanation=src.explanation,
            explanation_origin=src.explanation_origin,
            tags=list(src.tags or []),
            bank_id=bank.id,
        ))
    db.commit()
    db.refresh(bank)
    invalidate_statistics_cache()
    return bank


def _compute_bank_summary(
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _=Depends(get_ready_user_id),
):
    q_filter = []
    if bank_id:
        q_filter.append(Question.bank_id == bank_id)
    questions = db.query(Question).filter(*q_filter).all()

    type_counts: dict[str, int] = {}
    single_opts: dict[str, int] = {letter: 0 for letter in "ABCDEF"}
    judge_answers: dict[str, int] = {"正确": 0, "错误": 0}
    multiple_total = 0
    multiple_all_select = 0

    for q in questions:
        type_counts[q.type] = type_counts.get(q.type, 0) + 1

        if q.type == "single":
            opts = q.options or []
            ans = q.answer.strip() if q.answer else ""
            if opts and ans:
                try:
                    idx = opts.index(ans)
                    letter = chr(65 + idx)
                    if letter in single_opts:
                        single_opts[letter] += 1
                except ValueError:
                    pass

        elif q.type == "judge":
            # 与判分/导入/筛选共用同一同义集合，避免题库统计把 X/×、TRUE/true 等漏计。
            norm = normalize_judge(q.answer)
            if norm == "正确":
                judge_answers["正确"] += 1
            elif norm == "错误":
                judge_answers["错误"] += 1

        elif q.type == "multiple":
            multiple_total += 1
            correct_set = set(normalize_answer(q.answer, "multiple"))
            opt_count = len(q.options) if q.options else 0
            if opt_count > 0 and len(correct_set) == opt_count:
                multiple_all_select += 1

    total = len(questions)
    type_pct = {t: round(c / total * 100, 1) for t, c in type_counts.items()} if total else {}
    single_total = type_counts.get("single", 0)
    single_pct = {k: round(v / single_total * 100, 1) for k, v in single_opts.items()} if single_total else {}
    judge_total = type_counts.get("judge", 0)
    judge_pct = {k: round(v / judge_total * 100, 1) for k, v in judge_answers.items()} if judge_total else {}
    multiple_all_pct = round(multiple_all_select / multiple_total * 100, 1) if multiple_total else 0.0

    logger.info("statistics aggregate bank-summary bank_id=%s records=%d", bank_id, len(questions))
    return {
        "type_counts": type_counts,
        "type_percentages": type_pct,
        "single_option_counts": single_opts,
        "single_option_percentages": single_pct,
        "judge_counts": judge_answers,
        "judge_percentages": judge_pct,
        "multiple_total": multiple_total,
        "multiple_all_select": multiple_all_select,
        "multiple_all_select_percentage": multiple_all_pct,
    }


#: How many activity rows the admin dashboard shows.  The identity collapse,
#: the ranking order and this LIMIT all happen inside SQL (AUD8-03 / Q31):
#: Python never receives more rows than the dashboard can render, so neither
#: the result size nor the memory grows with the number of distinct
#: historical identities.
ADMIN_ACTIVITY_TOP = 20


def _admin_activity_top_query(db: Session, limit: int = ADMIN_ACTIVITY_TOP):
    """Top-N activity ranking with identity collapse and LIMIT done in SQL.

    The collapse mirrors ``stable_user_key``: an immutable
    ``user_id_snapshot`` identifies the row and only id-less facts fall back
    to the username (``NULL`` and ``""`` share one anonymous bucket, exactly
    like ``uname or ""``).  Every selected non-grouped column is wrapped in an
    aggregate so the query stays valid on PostgreSQL and SQLite alike, and
    the ordering keys reproduce the frozen Python ranking:

    1. answered-item count, descending;
    2. users with an immutable id before anonymous rows;
    3. ascending user id (already unique among identified rows);
    4. display-name order for anonymous rows - a collapsed anonymous group
       carries a single username, and the id-less bucket renders
       ``USER_FALLBACK``, matching what the resolved display name would be;
    5. the largest fact row id as a final defensive tie-break.
    """

    per_source = (
        db.query(
            AnswerFact.user_id_snapshot.label("uid"),
            AnswerFact.username_snapshot.label("uname"),
            AnswerFact.source_type.label("stype"),
            AnswerFact.source_id.label("sid"),
            func.count(AnswerFact.id).label("item_count"),
            func.max(AnswerFact.answered_at).label("last_at"),
            func.max(AnswerFact.id).label("last_row_id"),
            # MAX over the joined scalar score keeps one Attempt score per
            # source (every fact row of an attempt carries the same score;
            # practice sources join nothing and stay NULL).
            func.max(case((AnswerFact.source_type == "exam", Attempt.score), else_=None)).label("exam_score"),
        )
        .select_from(AnswerFact)
        .outerjoin(Attempt, and_(AnswerFact.source_type == "exam", Attempt.id == AnswerFact.source_id))
        .group_by(
            AnswerFact.user_id_snapshot,
            AnswerFact.username_snapshot,
            AnswerFact.source_type,
            AnswerFact.source_id,
        )
        .subquery()
    )
    return (
        db.query(
            func.min(per_source.c.uid).label("uid"),
            func.min(per_source.c.uname).label("uname"),
            func.sum(per_source.c.item_count).label("attempt_count"),
            func.coalesce(func.sum(per_source.c.exam_score), 0).label("total_score"),
            func.max(per_source.c.last_at).label("last_at"),
            func.max(per_source.c.last_row_id).label("last_row_id"),
        )
        .group_by(
            # One branch is NULL per row, and GROUP BY treats NULLs as equal,
            # so identified rows collapse on the id and anonymous rows on the
            # username - one SQL group per ``stable_user_key``.
            case((per_source.c.uid.isnot(None), per_source.c.uid)),
            case((per_source.c.uid.is_(None), func.coalesce(per_source.c.uname, ""))),
        )
        .order_by(
            func.sum(per_source.c.item_count).desc(),
            case((func.min(per_source.c.uid).is_(None), 1), else_=0).asc(),
            func.min(per_source.c.uid).asc(),
            func.coalesce(func.min(per_source.c.uname), USER_FALLBACK).asc(),
            func.max(per_source.c.last_row_id).desc(),
        )
        .limit(limit)
    )


def _observe_top_activity_names(db: Session, top_rows: list[Any], names: UserNames) -> None:
    """Observe the historical snapshot names of the identified top rows.

    A deleted user renders the snapshot of its latest event; the collapse in
    :func:`_admin_activity_top_query` merged that user's rename history into
    one row, so the per-name aggregates are fetched again for exactly the
    top usernames - bounded by the rename count of at most ``limit`` users,
    never by the number of historical events.  Anonymous rows already carry
    their single username on the collapsed row itself.
    """

    top_uids = [int(row.uid) for row in top_rows if row.uid is not None]
    if not top_uids:
        return
    name_history = (
        db.query(
            AnswerFact.user_id_snapshot.label("uid"),
            AnswerFact.username_snapshot.label("uname"),
            func.max(AnswerFact.answered_at).label("last_at"),
            func.max(AnswerFact.id).label("last_row_id"),
        )
        .filter(AnswerFact.user_id_snapshot.in_(top_uids))
        .group_by(
            AnswerFact.user_id_snapshot,
            AnswerFact.username_snapshot,
        )
        .all()
    )
    for uid, uname, last_at, last_row_id in name_history:
        names.observe_row(
            user_id_snapshot=uid,
            username_snapshot=uname,
            event_at=last_at,
            row_id=last_row_id,
        )


def _compute_admin_dashboard_from_facts(db: Session) -> dict[str, Any]:
    """Compact SQL-only admin dashboard used by the facts read path.

    Activity is rebuilt by a two-level SQL aggregate: the inner level groups
    per ``(user, source)`` so an Attempt's scalar score is counted exactly
    once, the outer level collapses to one row per user identity, orders the
    rows by the frozen ranking keys and stops at :data:`ADMIN_ACTIVITY_TOP`.
    At most that many identity rows reach Python, so neither the returned row
    count nor the memory grows with the number of historical events or
    distinct identities (AUD7-03, AUD8-03: the previous implementation pulled
    every identity row into Python to merge, sort and truncate there).
    """
    names = UserNames()
    bank_names = BankNames()
    top_rows = _admin_activity_top_query(db).all()
    # Activity counts are answered-item counts (the legacy contract), while
    # exam total_score is an Attempt-level value and must not be repeated for
    # every fact row; both live on the collapsed rows now.
    _observe_top_activity_names(db, top_rows, names)
    # Anonymous top rows observe their own (single) username snapshot.
    for row in top_rows:
        if row.uid is None:
            names.observe_row(
                username_snapshot=row.uname,
                event_at=row.last_at,
                row_id=row.last_row_id,
            )
    bank_rows = db.query(
        AnswerFact.bank_id_snapshot,
        AnswerFact.bank_name_snapshot,
        func.count(AnswerFact.id).label("attempt_count"),
        func.max(AnswerFact.answered_at).label("last_at"),
        func.max(AnswerFact.id).label("last_row_id"),
    ).group_by(
        AnswerFact.bank_id_snapshot,
        AnswerFact.bank_name_snapshot,
    ).all()

    # Observe every historical name before resolving any of them, so the
    # displayed snapshot can never depend on the order PostgreSQL returned the
    # rows in (AC-REV4-13).  Only identities that reach a rendered card are
    # looked up, which keeps the live-name map bounded by the result size.
    observed_user_ids: set[int] = {int(row.uid) for row in top_rows if row.uid is not None}
    for bank_id, bank_name, _count, last_at, last_row_id in bank_rows:
        bank_names.observe_row(
            bank_id_snapshot=bank_id,
            bank_name_snapshot=bank_name,
            event_at=last_at,
            row_id=last_row_id,
        )

    # Recent submissions are a third source of user identities.  They must be
    # observed in this phase too: a white paper has no AnswerFact, so its author
    # never appears in the activity aggregate and a rename would then be
    # invisible on the recent-submission card while the activity board showed
    # the new name (AUD5-06).
    recent_rows = (
        db.query(
            Attempt.id,
            Attempt.user_id,
            Attempt.user_id_snapshot,
            Attempt.username_snapshot,
            Attempt.exam_id,
            Attempt.exam_name_snapshot,
            Attempt.score,
            Attempt.timestamp,
        )
        .order_by(Attempt.timestamp.desc(), Attempt.id.desc())
        .limit(20)
        .all()
    )
    for aid, uid, uid_snapshot, username, _exam_id, _exam_name, _score, timestamp in recent_rows:
        names.observe_row(
            user_id_snapshot=uid_snapshot,
            user_id=uid,
            username_snapshot=username,
            event_at=timestamp,
            row_id=aid,
        )
        recent_id = _recent_user_id(uid_snapshot, uid)
        if recent_id is not None:
            observed_user_ids.add(recent_id)

    if observed_user_ids:
        names.add_live_rows(
            db.query(User.id, User.username).filter(User.id.in_(observed_user_ids)).all()
        )
    bank_names.add_live_rows(db.query(QuestionBank.id, QuestionBank.name).all())

    # The rows already arrive collapsed, ranked and limited from SQL, so
    # building the payload is a straight projection - no merging, sorting or
    # truncating in Python (AUD8-03 / Q31).
    user_activity = [
        {
            "user_id": row.uid,
            "username": names.name(names.key(row.uid, None, row.uname)),
            "attempt_count": int(row.attempt_count or 0),
            "total_score": int(row.total_score or 0),
        }
        for row in top_rows
    ]

    bank_usage_map: dict[tuple[int | None, str | None], dict[str, Any]] = {
        (bank.id, bank.name): {"bank_id": bank.id, "bank_name": bank.name, "attempt_count": 0}
        for bank in db.query(QuestionBank.id, QuestionBank.name).order_by(QuestionBank.sort_order, QuestionBank.id).all()
    }
    for bid, name, count, _last_at, _last_row_id in bank_rows:
        key = (bid, name)
        row = bank_usage_map.setdefault(key, {"bank_id": bid, "bank_name": name or "", "attempt_count": 0})
        row["attempt_count"] += int(count or 0)
    normalized_bank_usage: dict[int | None, dict[str, Any]] = {}
    for row in bank_usage_map.values():
        key = int(row["bank_id"]) if row["bank_id"] is not None else None
        merged = normalized_bank_usage.setdefault(key, {"bank_id": key, "bank_name": "", "attempt_count": 0})
        merged["attempt_count"] += int(row.get("attempt_count") or 0)
    for key, row in normalized_bank_usage.items():
        row["bank_name"] = bank_names.name(key)
    # Legacy practice rows created before bank snapshots may still carry
    # answered items that cannot be attributed to a bank.  Compute the
    # residual per source event.  A legacy event may already have facts
    # assigned to a historical bank; subtracting all unknown-bank facts
    # globally would then over-count that event in the unknown bucket.
    #
    # This used to load every unattributed practice event and every fact count
    # into Python and reconcile them there (AUD5-02 / AUD6-02).  The same
    # ``max(total - facts, 0)`` residual is now one scalar aggregate; the
    # fact-count subquery is scoped to exactly those events so PostgreSQL does
    # not aggregate more than it needs.
    fact_counts = (
        db.query(
            AnswerFact.source_id.label("source_id"),
            func.count(AnswerFact.id).label("fact_count"),
        )
        .select_from(AnswerFact)
        .join(
            PracticeAttempt,
            and_(
                PracticeAttempt.id == AnswerFact.source_id,
                PracticeAttempt.bank_id_snapshot.is_(None),
                PracticeAttempt.bank_id.is_(None),
            ),
        )
        .filter(AnswerFact.source_type == "practice")
        .group_by(AnswerFact.source_id)
        .subquery()
    )
    unknown_delta = int(
        db.query(
            func.coalesce(
                func.sum(
                    case(
                        (
                            PracticeAttempt.total_count > func.coalesce(fact_counts.c.fact_count, 0),
                            PracticeAttempt.total_count - func.coalesce(fact_counts.c.fact_count, 0),
                        ),
                        else_=0,
                    )
                ),
                0,
            )
        )
        .select_from(PracticeAttempt)
        .outerjoin(fact_counts, fact_counts.c.source_id == PracticeAttempt.id)
        .filter(
            PracticeAttempt.bank_id_snapshot.is_(None),
            PracticeAttempt.bank_id.is_(None),
        )
        .scalar()
        or 0
    )
    normalized_bank_usage.setdefault(None, {
        "bank_id": None,
        "bank_name": bank_names.name(None),
        "attempt_count": 0,
    })
    normalized_bank_usage[None]["attempt_count"] += unknown_delta
    bank_usage = list(normalized_bank_usage.values())

    recent_submissions = [
        {
            "attempt_id": aid,
            "user_id": _recent_user_id(uid_snapshot, uid),
            "username": names.name(names.key(uid_snapshot, uid, username)),
            "exam_id": exam_id,
            "exam_name": exam_name or f"试卷#{exam_id or '已删除'}",
            "score": score,
            "timestamp": timestamp.isoformat() if timestamp else None,
        }
        for aid, uid, uid_snapshot, username, exam_id, exam_name, score, timestamp in recent_rows
    ]
    return {"user_activity": user_activity, "bank_usage": bank_usage, "recent_submissions": recent_submissions}


@router.get("/bank-summary")
def bank_summary(
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _=Depends(get_ready_user_id),
):
    return statistics_cache.get_or_compute(
        ("analysis/bank-summary", bank_id),
        lambda: _compute_bank_summary(bank_id=bank_id, db=db),
    )


from pydantic import BaseModel, Field


class PracticeAnswerItem(BaseModel):
    question_id: int
    # Multiple-choice answers are sent as a structured array.  Keep strings
    # for the other question types and for backwards-compatible clients.
    user_answer: str | list[str]
    # Kept as an optional compatibility field. The server always recalculates it.
    correct: bool | None = None


class PracticeRecord(BaseModel):
    bank_id: int | None = None
    event_id: str | None = Field(None, min_length=1, max_length=128)
    answers: list[PracticeAnswerItem] = Field(..., min_length=1)


class PracticeMistake(BaseModel):
    question_id: int
    user_answer: str | list[str]


def _record_practice_attempt(
    body: PracticeRecord,
    user_id: int,
    db: Session,
    *,
    event_id: str | None = None,
    commit: bool = True,
) -> tuple[PracticeAttempt | None, bool]:
    """Persist one practice event and Wrong updates.

    ``commit=False`` is used by practice sessions so the immutable event,
    Wrong state and session answer map commit atomically.  The event key is
    supplied by the server for session answers; clients cannot replace it.
    The boolean indicates whether a new event was inserted (rather than an
    idempotent retry returning an existing row).
    """
    effective_event_id = event_id if event_id is not None else body.event_id
    if not effective_event_id:
        # 没有幂等键就无法区分“重试”与“两次合法作答”：猜测（时间桶/派生键）
        # 都会在某一侧出错，因此显式要求调用方提供 event_id。
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "EVENT_ID_REQUIRED",
                "message": "练习记录必须携带 event_id（幂等键），否则无法保证重试不重复计数",
            },
        )
    existing = db.query(PracticeAttempt).filter(
        PracticeAttempt.user_id == user_id,
        PracticeAttempt.event_id == effective_event_id,
    ).first()
    if existing:
        return existing, False

    question_ids = [a.question_id for a in body.answers]
    if len(question_ids) != len(set(question_ids)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Duplicate question IDs are not allowed")

    questions = {
        q.id: q
        for q in db.query(Question).filter(Question.id.in_(question_ids)).all()
    }

    missing = [qid for qid in question_ids if qid not in questions]
    if missing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Question not found: {missing[0]}")
    if body.bank_id is not None:
        mismatched = [qid for qid in question_ids if questions[qid].bank_id != body.bank_id]
        if mismatched:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Question does not belong to the selected bank")

    answers_dict = {}
    correct_count = 0
    question_snapshot = []
    # Resolve only the banks referenced by this event.  The previous code
    # loaded every QuestionBank row for each single-question answer, which
    # made answer latency grow with the number of banks.
    bank_ids = {int(question.bank_id) for question in questions.values() if question.bank_id is not None}
    if body.bank_id is not None:
        bank_ids.add(int(body.bank_id))
    bank_rows = db.query(QuestionBank.id, QuestionBank.name).filter(QuestionBank.id.in_(bank_ids)).all() if bank_ids else []
    bank_names = {int(item_id): name for item_id, name in bank_rows}
    bank_name = bank_names.get(int(body.bank_id)) if body.bank_id is not None else None
    evaluated_answers: list[tuple[PracticeAnswerItem, Question, bool]] = []
    for a in body.answers:
        question = questions[a.question_id]
        correct = is_correct_answer(a.user_answer, question.answer, question.type)
        evaluated_answers.append((a, question, correct))
        answers_dict[str(a.question_id)] = a.user_answer
        if correct:
            correct_count += 1
        question_snapshot.append({
            "id": question.id,
            "type": question.type,
            "content": question.content,
            "options": question.options,
            "answer": question.answer,
            "explanation": question.explanation,
            "explanation_origin": question.explanation_origin,
            "tags": list(question.tags or []),
            "bank_id": question.bank_id,
            "bank_name": bank_names.get(question.bank_id) or bank_name,
            "user_answer": a.user_answer,
            "correct": correct,
        })
    pa = PracticeAttempt(
        user_id=user_id,
        user_id_snapshot=user_id,
        username_snapshot=db.query(User.username).filter(User.id == user_id).scalar(),
        bank_id=body.bank_id,
        bank_id_snapshot=body.bank_id,
        bank_name_snapshot=bank_name,
        event_id=effective_event_id,
        answers=answers_dict,
        question_snapshot=question_snapshot,
        correct_count=correct_count,
        total_count=sum(
            1 for item, question, _correct in evaluated_answers
            if answer_present(item.user_answer, question.type)
        ),
    )
    db.add(pa)
    if settings.STATISTICS_FACT_WRITES:
        # The fact source ID is the immutable PracticeAttempt ID.  Flush only
        # in the opt-in dual-write phase so the default legacy path and its
        # lightweight unit doubles remain unchanged.
        db.flush()
        add_answer_facts(
            db,
            build_answer_facts(
                source_type="practice",
                source_id=pa.id,
                items=question_snapshot,
                answered_at=now_beijing(),
                user_id=user_id,
                username=pa.username_snapshot,
                bank_id=pa.bank_id_snapshot,
                bank_name=pa.bank_name_snapshot,
            ),
        )
    # Keep practice history and the shared wrong-question state in one
    # transaction. This also removes the frontend's two-request race.
    for a, question, correct in evaluated_answers:
        existing_wrong = db.query(Wrong).filter(
            Wrong.user_id == user_id, Wrong.question_id == question.id,
        ).with_for_update().first()
        if correct:
            update_wrong_on_correct(user_id, question.id, existing_wrong, db)
        else:
            update_wrong_on_incorrect(user_id, question.id, existing_wrong, db)
    if commit:
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            if effective_event_id:
                existing = db.query(PracticeAttempt).filter(
                    PracticeAttempt.user_id == user_id,
                    PracticeAttempt.event_id == effective_event_id,
                ).first()
                if existing:
                    return existing, False
            raise
    return pa, True


@router.post("/record-practice-attempt", status_code=status.HTTP_204_NO_CONTENT)
def record_practice_attempt(
    body: PracticeRecord,
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    """Record a full practice attempt (all answers, correct + wrong)."""
    _attempt, created = _record_practice_attempt(body, user_id, db)
    if created:
        # 只失效该用户看板，不清空其他用户的统计快照。
        invalidate_statistics_cache(user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/record-practice-mistakes", status_code=status.HTTP_204_NO_CONTENT)
def record_practice_mistakes(
    body: list[PracticeMistake],
    user_id: int = Depends(get_ready_user_id),
    db: Session = Depends(get_db),
):
    """Record wrong answers from free practice into the Wrong table."""
    question_ids = [m.question_id for m in body]
    if len(question_ids) != len(set(question_ids)):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Duplicate question IDs are not allowed")
    questions = {
        q.id: q
        for q in db.query(Question).filter(Question.id.in_(question_ids)).all()
    }
    missing = [qid for qid in question_ids if qid not in questions]
    if missing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Question not found: {missing[0]}")
    for m in body:
        question = questions[m.question_id]
        if is_correct_answer(m.user_answer, question.answer, question.type):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Answer is correct for question {m.question_id}")

    for m in body:
        existing = db.query(Wrong).filter(
            Wrong.user_id == user_id, Wrong.question_id == m.question_id
        ).with_for_update().first()
        update_wrong_on_incorrect(user_id, m.question_id, existing, db)
    db.commit()
    invalidate_statistics_cache()
