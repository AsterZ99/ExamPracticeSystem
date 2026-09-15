from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.time import now_beijing
from app.core.security import (
    hash_password,
    verify_password,
    create_token,
    create_refresh_token,
    decode_token_payload,
    require_admin,
    get_current_user,
    require_password_ready,
    require_self_or_admin,
)
from app.models.user import User
from app.models.attempt import Attempt
from app.models.exam import Exam
from app.models.practice_attempt import PracticeAttempt
from app.models.question_bank import QuestionBank
from app.models.question import Question
from app.models.answer_fact import AnswerFact
from app.models.password_reset_request import PasswordResetRequest
from app.schemas.user import UserCreate, AdminUserCreate, UserRoleUpdate, UserLogin, RefreshTokenRequest, UserOut, ChangePassword, ForgotPassword, ResetPassword
from app.services.notifications import create_notification
from app.services.history import historical_answered_items, item_correct, record_bank_id, record_bank_name
from app.services.display_names import BankNames
from app.services.statistical_identity import HistoricalName, resolve_display_name
from app.services.statistics_cache import statistics_cache
from app.services.statistics_cache import invalidate_statistics_cache
from app.core.config import settings

router = APIRouter(prefix="/users", tags=["users"])
logger = logging.getLogger(__name__)


def _token_response(user: User) -> dict:
    """Issue a fresh access/refresh pair for the current token version."""
    version = int(user.token_version or 0)
    return {
        "access_token": create_token(user.id, token_version=version),
        "refresh_token": create_refresh_token(user.id, token_version=version),
        "token_type": "bearer",
        "user_id": user.id,
        "role": user.role,
        "must_change_password": bool(user.must_change_password),
    }


def _bump_token_version(user: User) -> None:
    user.token_version = int(user.token_version or 0) + 1


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: UserCreate, db: Session = Depends(get_db)):
    if body.username == body.password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="用户名和密码不能相同")
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该用户名已被注册")
    user = User(username=body.username, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login")
def login(body: UserLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    return _token_response(user)


@router.post("/refresh")
def refresh_access_token(body: RefreshTokenRequest, db: Session = Depends(get_db)):
    payload = decode_token_payload(body.refresh_token, expected_type="refresh")
    try:
        user_id = int(payload["sub"])
        token_version = int(payload["ver"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = db.query(User).filter(User.id == user_id).first()
    if not user or int(user.token_version or 0) != token_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return _token_response(user)


@router.get("/me", response_model=UserOut)
def get_me(user: User = Depends(get_current_user)):
    return user


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _=Depends(require_admin)):
    return db.query(User).order_by(User.id).all()


@router.post("/create", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user_by_admin(body: AdminUserCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    if body.username == body.password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="用户名和密码不能相同")
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该用户名已被注册")
    user = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.put("/{user_id}/role", response_model=UserOut)
def update_user_role(
    user_id: int,
    body: UserRoleUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if user_id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot change own role")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user.role = body.role
    db.commit()
    db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if user_id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete yourself")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    db.delete(user)
    db.commit()
    invalidate_statistics_cache()


@router.post("/forgot-password")
def forgot_password(body: ForgotPassword, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    existing = db.query(PasswordResetRequest).filter(
        PasswordResetRequest.username == body.username,
        PasswordResetRequest.status == "pending",
    ).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="已有待处理的申请，请联系管理员")
    req = PasswordResetRequest(username=body.username)
    db.add(req)
    db.flush()
    admins = db.query(User).filter(User.role == "admin").all()
    for admin in admins:
        create_notification(
            db,
            user_id=admin.id,
            notification_type="password_reset_requested",
            title="收到密码重置申请",
            content=f"用户 {body.username} 提交了密码重置申请，请在用户管理中处理。",
            related_type="password_reset_request",
            related_id=req.id,
            link="/admin/users",
        )
    db.commit()
    return {"message": "申请已提交，请联系管理员重置密码", "request_id": req.id}


@router.get("/admin/password-reset-requests")
def list_reset_requests(db: Session = Depends(get_db), _=Depends(require_admin)):
    return db.query(PasswordResetRequest).order_by(PasswordResetRequest.created_at.desc()).all()


@router.put("/admin/password-reset-requests/{request_id}")
def process_reset_request(
    request_id: int,
    body: ResetPassword,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    req = db.query(PasswordResetRequest).filter(PasswordResetRequest.id == request_id).with_for_update().first()
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="申请不存在")
    if req.status != "pending":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该申请已处理")
    user = db.query(User).filter(User.username == req.username).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    user.password_hash = hash_password(body.password)
    user.must_change_password = True
    _bump_token_version(user)
    req.status = "done"
    req.reviewed_at = now_beijing()
    db.commit()
    return {"message": "密码已重置"}


@router.put("/admin/users/{user_id}/reset-password")
def admin_reset_password(
    user_id: int,
    body: ResetPassword,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="用户不存在")
    user.password_hash = hash_password(body.password)
    user.must_change_password = True
    _bump_token_version(user)
    db.commit()
    return {"message": "密码已重置"}


@router.put("/me/password")
def change_password(
    body: ChangePassword,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(body.old_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="旧密码不正确")
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    _bump_token_version(user)
    db.commit()
    db.refresh(user)
    return _token_response(user)


def _compute_user_dashboard(user_id: int, db: Session):
    from app.models.attempt import Attempt
    from app.models.practice_attempt import PracticeAttempt
    from app.models.question_bank import QuestionBank
    if settings.STATISTICS_FACT_READS:
        return _compute_user_dashboard_from_facts(user_id, db)
    practice_attempts = db.query(PracticeAttempt).filter(
        or_(PracticeAttempt.user_id == user_id, PracticeAttempt.user_id_snapshot == user_id)
    ).all()
    all_exam_attempts = db.query(Attempt).filter(
        or_(Attempt.user_id == user_id, Attempt.user_id_snapshot == user_id)
    ).order_by(Attempt.timestamp.desc()).all()
    record_items: list[tuple[Attempt | PracticeAttempt, list]] = [
        (record, list(historical_answered_items(record)))
        for record in [*all_exam_attempts, *practice_attempts]
    ]
    # Early practice rows stored only ``answers`` and therefore have no
    # question metadata in their immutable snapshot.  Backfill/facts readers
    # resolve those IDs against the current question row; do the same here so
    # the legacy and facts paths retain parity during the staged migration.
    missing_question_ids = {
        int(qid)
        for _record, items in record_items
        for qid, item, _answer, _correct in items
        if not isinstance(item.get("type"), str)
    }
    current_questions = {
        int(question.id): question
        for question in db.query(Question).filter(Question.id.in_(missing_question_ids)).all()
    } if missing_question_ids else {}
    if current_questions:
        enriched_records: list[tuple[Attempt | PracticeAttempt, list]] = []
        for record, items in record_items:
            enriched_items = []
            for qid, item, user_answer, fallback_correct in items:
                question = current_questions.get(int(qid))
                if question is None or isinstance(item.get("type"), str):
                    enriched_items.append((qid, item, user_answer, fallback_correct))
                    continue
                merged_item = {
                    "id": int(qid),
                    "type": question.type,
                    "content": question.content,
                    "options": question.options,
                    "answer": question.answer,
                    "explanation": question.explanation,
                    "tags": list(question.tags or []),
                    "bank_id": question.bank_id,
                }
                merged_item.update(item)
                enriched_items.append((
                    qid,
                    merged_item,
                    user_answer,
                    item_correct(merged_item, user_answer),
                ))
            enriched_records.append((record, enriched_items))
        record_items = enriched_records
    logger.info(
        "statistics aggregate user-dashboard user_id=%s records=%d answered_items=%d",
        user_id,
        len(record_items),
        sum(len(items) for _, items in record_items),
    )
    practice_total = sum(
        len(items) for record, items in record_items if isinstance(record, PracticeAttempt)
    )
    global_total_attempts = len(all_exam_attempts)
    global_scores = [a.score or 0 for a in all_exam_attempts]
    global_avg_score = round(sum(global_scores) / global_total_attempts, 1) if global_total_attempts else 0.0
    global_highest_score = max(global_scores) if global_scores else 0
    global_total_score = sum(global_scores)
    global_type_stats: dict[str, dict[str, int]] = {}
    wrong_by_bank: dict[int | None, set[int]] = {}
    for record, items in record_items:
        for qid, item, user_answer, fallback_correct in items:
            question_type = item.get("type")
            if not isinstance(question_type, str):
                continue
            stats = global_type_stats.setdefault(question_type, {"correct": 0, "total": 0})
            stats["total"] += 1
            correct = item_correct(item, user_answer) if item.get("answer") is not None else fallback_correct
            if correct:
                stats["correct"] += 1
            else:
                wrong_by_bank.setdefault(record_bank_id(record, item), set()).add(qid)
    global_total_correct = sum(s["correct"] for s in global_type_stats.values())
    global_total_questions = sum(s["total"] for s in global_type_stats.values())
    global_accuracy = round(global_total_correct / global_total_questions * 100, 1) if global_total_questions else 0.0
    global_wrong_count = len(set().union(*wrong_by_bank.values())) if wrong_by_bank else 0

    bank_map: dict[int | None, dict] = {
        bank.id: {"bank_id": bank.id, "bank_name": "", "sort_order": bank.sort_order}
        for bank in db.query(QuestionBank).order_by(QuestionBank.sort_order, QuestionBank.id).all()
    }
    # Names come from the shared resolver (AC-REV4-13): a live bank shows its
    # current name, a deleted bank the snapshot from its latest event.
    bank_names = BankNames.from_live_rows(db.query(QuestionBank.id, QuestionBank.name).all())
    bank_record_items: dict[int | None, dict[int, list]] = {}
    for record, items in record_items:
        for qid, item, user_answer, fallback_correct in items:
            bid = record_bank_id(record, item)
            bank_names.observe_row(
                bank_id_snapshot=bid,
                bank_name_snapshot=record_bank_name(record, item),
                event_at=getattr(record, "timestamp", None),
                row_id=getattr(record, "id", None),
            )
            if bid not in bank_map:
                bank_map[bid] = {"bank_id": bid, "bank_name": "", "sort_order": 10**9}
            record_map = bank_record_items.setdefault(bid, {})
            grouped = record_map.setdefault(id(record), [record, []])
            grouped[1].append((qid, item, user_answer, fallback_correct))

    # Attach every exam to its immutable bank card, including white papers
    # whose answered-item list is empty.  The Attempt bank snapshot is
    # preferred; the live exam relation is only a legacy fallback.
    live_exam_banks = {
        int(exam_id): bank_id
        for exam_id, bank_id in db.query(Exam.id, Exam.bank_id)
        .filter(Exam.id.in_([a.exam_id for a in all_exam_attempts if a.exam_id is not None]))
        .all()
    }
    for record in all_exam_attempts:
        bid = record.bank_id_snapshot
        if bid is None and record.exam_id is not None:
            bid = live_exam_banks.get(int(record.exam_id))
        if bid is None:
            continue
        bid = int(bid)
        bank_names.observe_row(
            bank_id_snapshot=bid,
            bank_name_snapshot=record.bank_name_snapshot,
            event_at=getattr(record, "timestamp", None),
            row_id=getattr(record, "id", None),
        )
        bank_map.setdefault(bid, {
            "bank_id": bid,
            "bank_name": "",
            "sort_order": 10**9,
        })
        bank_record_items.setdefault(bid, {}).setdefault(id(record), [record, []])

    bank_stats = []
    for bank in sorted(bank_map.values(), key=lambda value: (value["sort_order"], value["bank_id"] or 0)):
        bank_id = bank["bank_id"]
        bank_records = [
            (pair[0], pair[1])
            for pair in bank_record_items.get(bank_id, {}).values()
        ]
        type_stats: dict[str, dict[str, int]] = {}
        wrong_questions: set[int] = set()
        for _record, items in bank_records:
            for qid, item, user_answer, fallback_correct in items:
                qt = item.get("type")
                if not isinstance(qt, str):
                    continue
                stats = type_stats.setdefault(qt, {"correct": 0, "total": 0})
                stats["total"] += 1
                correct = item_correct(item, user_answer) if item.get("answer") is not None else fallback_correct
                if correct:
                    stats["correct"] += 1
                else:
                    wrong_questions.add(qid)
        exam_records = [record for record, _ in bank_records if isinstance(record, Attempt)]
        scores = [record.score or 0 for record in exam_records]
        total_correct = sum(value["correct"] for value in type_stats.values())
        total_questions = sum(value["total"] for value in type_stats.values())
        bank_stats.append({
            "bank_id": bank_id,
            "bank_name": bank_names.name(bank_id),
            "practice_questions": sum(len(items) for record, items in bank_records if isinstance(record, PracticeAttempt)),
            "total_attempts": len(exam_records),
            "wrong_count": len(wrong_questions),
            "accuracy": round(total_correct / total_questions * 100, 1) if total_questions else 0.0,
            "avg_score": round(sum(scores) / len(scores), 1) if scores else 0.0,
            "highest_score": max(scores) if scores else 0,
            "total_score": sum(scores),
            "type_stats": type_stats,
            "score_history": [
                {"attempt_id": record.id, "exam_id": record.exam_id, "score": record.score, "time": record.timestamp.isoformat()}
                for record in sorted(exam_records, key=lambda item: item.timestamp or datetime.min.replace(tzinfo=timezone.utc), reverse=True)[:20]
            ],
        })

    return {
        "practice_questions": practice_total,
        "global": {
            "practice_questions": practice_total,
            "total_attempts": global_total_attempts,
            "wrong_count": global_wrong_count,
            "accuracy": global_accuracy,
            "avg_score": global_avg_score,
            "highest_score": global_highest_score,
            "total_score": global_total_score,
            "type_stats": global_type_stats,
            "score_history": [{"attempt_id": a.id, "exam_id": a.exam_id, "score": a.score, "time": a.timestamp.isoformat()} for a in all_exam_attempts[:20]],
        },
        "banks": bank_stats,
    }


def _compute_user_dashboard_from_facts(user_id: int, db: Session) -> dict:
    """Aggregate a user's dashboard from scalar answer-fact rows only."""
    scoped = db.query(AnswerFact).filter(AnswerFact.user_id_snapshot == user_id)
    # Type-level global metrics.
    type_rows = scoped.with_entities(
        AnswerFact.question_type,
        AnswerFact.is_correct,
        func.count(AnswerFact.id).label("total"),
    ).group_by(AnswerFact.question_type, AnswerFact.is_correct).all()
    global_type_stats: dict[str, dict[str, int]] = {}
    for question_type, correct, total in type_rows:
        stats = global_type_stats.setdefault(str(question_type), {"correct": 0, "total": 0})
        stats["total"] += int(total or 0)
        if correct:
            stats["correct"] += int(total or 0)
    global_total_questions = sum(item["total"] for item in global_type_stats.values())
    global_total_correct = sum(item["correct"] for item in global_type_stats.values())
    global_accuracy = round(global_total_correct / global_total_questions * 100, 1) if global_total_questions else 0.0

    # Attempts with no answered items do not emit facts, but they still count
    # as exams in the legacy dashboard.  Recover those scalar totals without
    # loading any JSON snapshot columns.
    exam_filter = (Attempt.user_id == user_id) | (Attempt.user_id_snapshot == user_id)
    exam_total, exam_sum, exam_avg, exam_highest = db.query(
        func.count(Attempt.id),
        func.coalesce(func.sum(Attempt.score), 0),
        func.avg(Attempt.score),
        func.max(Attempt.score),
    ).filter(exam_filter).one()
    practice_total = sum(int(total or 0) for source_type, _correct, total in scoped.with_entities(
        AnswerFact.source_type, AnswerFact.is_correct, func.count(AnswerFact.id)
    ).filter(AnswerFact.source_type == "practice").group_by(AnswerFact.source_type, AnswerFact.is_correct).all())
    unknown_practice_rows = db.query(PracticeAttempt.id, PracticeAttempt.total_count).filter(
        (PracticeAttempt.user_id == user_id) | (PracticeAttempt.user_id_snapshot == user_id),
        PracticeAttempt.bank_id_snapshot.is_(None),
        PracticeAttempt.bank_id.is_(None),
    ).all()
    unknown_source_ids = [int(source_id) for source_id, _total in unknown_practice_rows]
    fact_counts_by_source = {
        int(source_id): int(count or 0)
        for source_id, count in scoped.with_entities(
            AnswerFact.source_id,
            func.count(AnswerFact.id),
        ).filter(
            AnswerFact.source_type == "practice",
            AnswerFact.source_id.in_(unknown_source_ids),
        ).group_by(AnswerFact.source_id).all()
    } if unknown_source_ids else {}
    # Subtract facts for each event, not a global unknown-bank total.  This
    # keeps partially backfilled legacy rows from being counted twice.
    unknown_practice_total = sum(
        max(int(total or 0) - fact_counts_by_source.get(int(source_id), 0), 0)
        for source_id, total in unknown_practice_rows
    )
    practice_total += unknown_practice_total
    wrong_questions = int(scoped.filter(AnswerFact.is_correct.is_(False)).with_entities(
        func.count(func.distinct(AnswerFact.question_id_snapshot))
    ).scalar() or 0)

    # Per-bank/type aggregates.  Only grouped scalar rows are loaded.  The
    # ``last_at``/``last_id`` projections exist so a *deleted* bank's display
    # name can be chosen by an explicit rule (latest event, then largest fact
    # id) instead of by whatever order PostgreSQL returned the groups in.
    bank_rows = scoped.with_entities(
        AnswerFact.bank_id_snapshot,
        AnswerFact.bank_name_snapshot,
        AnswerFact.source_type,
        AnswerFact.question_type,
        AnswerFact.is_correct,
        func.count(AnswerFact.id).label("total"),
        func.sum(AnswerFact.awarded_score).label("score"),
        func.max(AnswerFact.answered_at).label("last_at"),
        func.max(AnswerFact.id).label("last_id"),
    ).group_by(
        AnswerFact.bank_id_snapshot,
        AnswerFact.bank_name_snapshot,
        AnswerFact.source_type,
        AnswerFact.question_type,
        AnswerFact.is_correct,
    ).all()
    # Bank identity is the immutable ID; names are presentation snapshots.
    # Grouping by ``(id, name)`` would split one bank after a rename, so the
    # groups are merged back onto the id below.
    current_bank_names = {
        int(bid): name
        for bid, name in db.query(QuestionBank.id, QuestionBank.name).all()
    }
    banks: dict[int | None, dict] = {}
    # Deleted banks keep a historical name; the resolver makes that choice
    # explicit and order-independent (latest event, then largest fact id).
    historical_bank_names = HistoricalName()
    for (
        bid,
        bname,
        source_type,
        question_type,
        correct,
        total,
        score,
        last_at,
        last_id,
    ) in bank_rows:
        key = int(bid) if bid is not None else None
        historical_bank_names.consider(key, bname, event_at=last_at, row_id=last_id)
        bank = banks.setdefault(key, {
            "bank_id": bid, "bank_name": bname or "已删除题库", "practice_questions": 0,
            "total_attempts": 0, "wrong_count": 0, "accuracy": 0.0,
            "avg_score": 0.0, "highest_score": 0, "total_score": 0,
            "type_stats": {}, "score_history": [], "_exam_sources": set(), "_wrong_questions": set(),
            "_correct": 0, "_total": 0, "_raw_bank_name": bname,
        })
        bank["bank_id"] = key
        total_int = int(total or 0)
        if source_type == "practice":
            bank["practice_questions"] += total_int
        type_stat = bank["type_stats"].setdefault(str(question_type), {"correct": 0, "total": 0})
        type_stat["total"] += total_int
        bank["_total"] += total_int
        if correct:
            type_stat["correct"] += total_int
            bank["_correct"] += total_int
        else:
            # Count distinct questions below using a compact query; this set
            # is populated after the grouped pass.
            pass

    # Preserve the legacy dashboard contract by including current banks with
    # no historical answers as zero-valued rows.  Reuse the name projection
    # already loaded above instead of issuing a second full-table read.
    for bid, bname in current_bank_names.items():
        banks.setdefault(int(bid), {
            "bank_id": bid, "bank_name": bname, "practice_questions": 0,
            "total_attempts": 0, "wrong_count": 0, "accuracy": 0.0,
            "avg_score": 0.0, "highest_score": 0, "total_score": 0,
            "type_stats": {}, "score_history": [], "_exam_sources": set(), "_wrong_questions": set(),
            "_correct": 0, "_total": 0, "_raw_bank_name": bname,
        })

    if unknown_practice_total:
        unknown_bank = banks.setdefault(None, {
            "bank_id": None,
            "bank_name": "已删除题库",
            "practice_questions": 0,
            "total_attempts": 0,
            "wrong_count": 0,
            "accuracy": 0.0,
            "avg_score": 0.0,
            "highest_score": 0,
            "total_score": 0,
            "type_stats": {},
            "score_history": [],
            "_exam_sources": set(),
            "_wrong_questions": set(),
            "_correct": 0,
            "_total": 0,
        })
        unknown_bank["practice_questions"] += unknown_practice_total

    source_bank_rows = scoped.with_entities(
        AnswerFact.bank_id_snapshot,
        AnswerFact.bank_name_snapshot,
        AnswerFact.source_type,
        AnswerFact.source_id,
        func.sum(AnswerFact.awarded_score).label("score"),
        func.max(AnswerFact.answered_at).label("last_at"),
        func.max(AnswerFact.id).label("last_id"),
    ).group_by(AnswerFact.bank_id_snapshot, AnswerFact.bank_name_snapshot, AnswerFact.source_type, AnswerFact.source_id).all()
    fact_exam_bank_by_source: dict[int, int | None] = {}
    for bid, bname, source_type, source_id, _score, last_at, last_id in source_bank_rows:
        historical_bank_names.consider(
            int(bid) if bid is not None else None, bname, event_at=last_at, row_id=last_id
        )
        if source_type == "exam" and source_id is not None:
            key = int(bid) if bid is not None else None
            # Exams are created for one bank.  Preserve the first recoverable
            # immutable bank identity for legacy rows lacking the Attempt
            # snapshot.
            fact_exam_bank_by_source.setdefault(int(source_id), key)
    # White exams have no fact rows.  Add their scalar score/source to the
    # corresponding bank card so per-bank attempt counts match the global
    # exam contract even when every question was left unanswered.
    #
    # This used to be two independent scans of every Attempt belonging to the
    # user - one for the per-bank score lists and one for the score history.
    # They are now a single projected read that feeds both, which halves the
    # work (``Q25``/``AC-REV4-14``) and gives the bank-name resolver the
    # timestamp and row id it needs for a deterministic tie-break.
    scalar_exam_scores: dict[int | None, list[int]] = {}
    score_history_by_bank: dict[int | None, list[dict]] = {}
    scalar_attempt_rows = db.query(
        Attempt.id,
        Attempt.exam_id,
        Attempt.score,
        Attempt.timestamp,
        Attempt.bank_id_snapshot,
        Attempt.bank_name_snapshot,
        Exam.bank_id,
    ).outerjoin(Exam, Attempt.exam_id == Exam.id).filter(
        (Attempt.user_id == user_id) | (Attempt.user_id_snapshot == user_id)
    ).order_by(Attempt.timestamp.desc()).all()
    for (
        attempt_id,
        exam_id,
        score,
        timestamp,
        snapshot_bid,
        snapshot_name,
        live_bid,
    ) in scalar_attempt_rows:
        bid = int(snapshot_bid) if snapshot_bid is not None else (
            int(live_bid) if live_bid is not None else fact_exam_bank_by_source.get(int(attempt_id))
        )
        historical_bank_names.consider(
            bid, snapshot_name, event_at=timestamp, row_id=int(attempt_id)
        )
        bank = banks.setdefault(bid, {
            "bank_id": bid,
            "bank_name": "已删除题库",
            "practice_questions": 0,
            "total_attempts": 0,
            "wrong_count": 0,
            "accuracy": 0.0,
            "avg_score": 0.0,
            "highest_score": 0,
            "total_score": 0,
            "type_stats": {},
            "score_history": [],
            "_exam_sources": set(),
            "_wrong_questions": set(),
            "_correct": 0,
            "_total": 0,
        })
        bank["_exam_sources"].add(int(attempt_id))
        # Per-bank score metrics use the same Attempt scalar as global exam
        # metrics, once per submission (including exams that emitted facts).
        scalar_score = int(score or 0)
        scalar_exam_scores.setdefault(bid, []).append(scalar_score)
        # The single scan is ordered by timestamp descending, so each bank's
        # history is already newest-first before it is capped below.
        score_history_by_bank.setdefault(bid, []).append({
            "attempt_id": int(attempt_id),
            "exam_id": exam_id,
            "score": score,
            "time": timestamp.isoformat() if timestamp else None,
        })
    for bid, bname, source_type, source_id, score, _last_at, _last_id in source_bank_rows:
        key = int(bid) if bid is not None else None
        bank = banks.setdefault(key, {
            "bank_id": bid, "bank_name": bname or "已删除题库", "practice_questions": 0,
            "total_attempts": 0, "wrong_count": 0, "accuracy": 0.0,
            "avg_score": 0.0, "highest_score": 0, "total_score": 0,
            "type_stats": {}, "score_history": [], "_exam_sources": set(), "_wrong_questions": set(),
            "_correct": 0, "_total": 0, "_raw_bank_name": bname,
        })
        bank["bank_id"] = key
        if source_type == "exam":
            bank["_exam_sources"].add(int(source_id))
    wrong_rows = scoped.filter(AnswerFact.is_correct.is_(False)).with_entities(
        AnswerFact.bank_id_snapshot, AnswerFact.bank_name_snapshot, AnswerFact.question_id_snapshot
    ).distinct().all()
    for bid, bname, qid in wrong_rows:
        bank = banks.get(int(bid) if bid is not None else None)
        if bank is not None:
            bank["_wrong_questions"].add(int(qid))

    # Global history is the newest 20 submissions across every bank.  Its rows
    # come from the same single scan as the per-bank lists, so no second read
    # of the user's Attempt rows is needed.
    score_history = sorted(
        (item for items in score_history_by_bank.values() for item in items),
        key=lambda item: item["time"] or "",
        reverse=True,
    )[:20]
    for bank in banks.values():
        bank["total_attempts"] = len(bank["_exam_sources"])
        bank["wrong_count"] = len(bank["_wrong_questions"])
        bank["accuracy"] = round(bank["_correct"] / bank["_total"] * 100, 1) if bank["_total"] else 0.0
        scores = scalar_exam_scores.get(bank["bank_id"], [])
        bank["avg_score"] = round(sum(scores) / len(scores), 1) if scores else 0.0
        bank["highest_score"] = max(scores) if scores else 0
        bank["total_score"] = sum(scores)
        # One explicit rule for the display name: the live bank wins, otherwise
        # the deterministic historical snapshot, otherwise the placeholder.
        bank["bank_name"] = resolve_display_name(
            current_bank_names.get(bank["bank_id"]),
            historical_bank_names,
            bank["bank_id"],
            "已删除题库",
        )
        bank["score_history"] = [
            item for item in score_history_by_bank.get(bank["bank_id"], [])
            if item["attempt_id"] in bank["_exam_sources"]
        ][:20]
        for key in ("_exam_sources", "_wrong_questions", "_correct", "_total", "_raw_bank_name"):
            bank.pop(key, None)

    return {
        "practice_questions": practice_total,
        "global": {
            "practice_questions": practice_total,
            "total_attempts": int(exam_total or 0),
            "wrong_count": wrong_questions,
            "accuracy": global_accuracy,
            "avg_score": round(float(exam_avg), 1) if exam_avg is not None else 0.0,
            "highest_score": int(exam_highest or 0),
            "total_score": int(exam_sum or 0),
            "type_stats": global_type_stats,
            "score_history": score_history,
        },
        "banks": list(banks.values()),
    }


@router.get("/{user_id}/dashboard")
def dashboard(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_password_ready)):
    require_self_or_admin(user_id, current_user)
    return statistics_cache.get_or_compute(
        ("users/dashboard", user_id),
        lambda: _compute_user_dashboard(user_id, db),
    )
