from datetime import datetime, timezone
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import and_, case, func, or_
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
from app.models.wrong import Wrong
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


def _pending_wrong_counts(db: Session, user_id: int) -> tuple[int, dict[int | None, int]]:
    """A4（甲）：当前"待复习错题数" = Wrong 表 mastered=false 且题目仍存在的去重题数。

    与错题本（`/wrongs`）和可重练（`/wrongs/retry`）保持同一口径：掌握后下降、
    经"记录错题/错题重练"产生但无答题事件的错题也计入；题目已删除的错题不计
    （与错题本只显示现存题一致）。返回 (全局数, {bank_id: 该库待复习错题数})。
    """

    rows = (
        db.query(Wrong.question_id, Question.bank_id)
        .join(Question, Question.id == Wrong.question_id)
        .filter(Wrong.user_id == user_id, Wrong.mastered.is_(False))
        .distinct()
        .all()
    )
    by_bank: dict[int | None, int] = {}
    seen: set[int] = set()
    for question_id, bank_id in rows:
        qid = int(question_id)
        if qid in seen:
            continue
        seen.add(qid)
        key = int(bank_id) if bank_id is not None else None
        by_bank[key] = by_bank.get(key, 0) + 1
    return len(seen), by_bank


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
    # A4（甲）：错题数改为“待复习错题”（Wrong.mastered=false 且题目存在），
    # 与错题本/可重练一致；下面的 wrong_by_bank 仅保留给类型统计循环，不再用于计数。
    pending_global_wrong, pending_wrong_by_bank = _pending_wrong_counts(db, user_id)
    global_wrong_count = pending_global_wrong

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
            "wrong_count": int(pending_wrong_by_bank.get(bank_id, 0)),
            "accuracy": round(total_correct / total_questions * 100, 1) if total_questions else 0.0,
            "avg_score": round(sum(scores) / len(scores), 1) if scores else 0.0,
            "highest_score": max(scores) if scores else 0,
            "total_score": sum(scores),
            "type_stats": type_stats,
            "score_history": [
                {"attempt_id": record.id, "exam_id": record.exam_id, "score": record.score, "time": record.timestamp.isoformat() if record.timestamp else None}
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
            "score_history": [{"attempt_id": a.id, "exam_id": a.exam_id, "score": a.score, "time": a.timestamp.isoformat() if a.timestamp else None} for a in all_exam_attempts[:20]],
        },
        "banks": bank_stats,
    }


#: How many bank identities the per-bank score history covers.  Together
#: with the existing "newest 20 attempts per bank" window this bounds the
#: ranked read at 20 x 20 rows (AUD8-03) instead of one window per bank in
#: the user's whole history.
USER_DASHBOARD_MAX_HISTORY_BANKS = 20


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
    # Legacy practice rows created before bank snapshots may still carry
    # answered items that cannot be attributed to a bank.  Compute the
    # residual per source event.  A legacy event may already have facts
    # assigned to a historical bank; subtracting all unknown-bank facts
    # globally would then over-count that event in the unknown bucket.
    #
    # This used to load every unknown practice event and every fact count for
    # the user into Python (AUD5-02/AUD7-03); the same
    # ``max(total - facts, 0)`` residual is one scalar aggregate, mirroring
    # the admin dashboard's residual.
    unknown_fact_counts = (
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
                or_(
                    PracticeAttempt.user_id == user_id,
                    PracticeAttempt.user_id_snapshot == user_id,
                ),
            ),
        )
        .filter(
            AnswerFact.source_type == "practice",
            AnswerFact.user_id_snapshot == user_id,
        )
        .group_by(AnswerFact.source_id)
        .subquery()
    )
    unknown_practice_total = int(
        db.query(
            func.coalesce(
                func.sum(
                    case(
                        (
                            PracticeAttempt.total_count > func.coalesce(unknown_fact_counts.c.fact_count, 0),
                            PracticeAttempt.total_count - func.coalesce(unknown_fact_counts.c.fact_count, 0),
                        ),
                        else_=0,
                    )
                ),
                0,
            )
        )
        .select_from(PracticeAttempt)
        .outerjoin(unknown_fact_counts, unknown_fact_counts.c.source_id == PracticeAttempt.id)
        .filter(
            or_(PracticeAttempt.user_id == user_id, PracticeAttempt.user_id_snapshot == user_id),
            PracticeAttempt.bank_id_snapshot.is_(None),
            PracticeAttempt.bank_id.is_(None),
        )
        .scalar()
        or 0
    )
    practice_total += unknown_practice_total
    # A4（甲）：错题数改用“待复习错题”（Wrong.mastered=false 且题目存在），
    # 与错题本/可重练及 legacy 版同源。
    pending_global_wrong, pending_wrong_by_bank = _pending_wrong_counts(db, user_id)
    wrong_questions = pending_global_wrong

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
            "type_stats": {}, "score_history": [],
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
            "type_stats": {}, "score_history": [],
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
            "_correct": 0,
            "_total": 0,
        })
        unknown_bank["practice_questions"] += unknown_practice_total

    # Facts carry one row per answered item, so everything below aggregates
    # in SQL instead of materialising per-source or per-attempt rows in
    # Python (AUD7-03).  Three bounded reads replace the per-source scan and
    # the full attempt scan:
    #
    # 1. fact bank-name groups - one row per distinct bank snapshot;
    # 2. one Attempt aggregate per resolved bank identity, where the bank is
    #    COALESCE(attempt snapshot, live exam bank, fact-derived bank); the
    #    fact-derived fallback used to be a Python dict built from the
    #    per-source scan;
    # 3. the newest 20 attempts per bank via a window function plus the
    #    newest 20 overall, replacing the full attempt scan and its Python
    #    slicing.
    fact_bank_names = scoped.with_entities(
        AnswerFact.bank_id_snapshot,
        AnswerFact.bank_name_snapshot,
        func.max(AnswerFact.answered_at).label("last_at"),
        func.max(AnswerFact.id).label("last_id"),
    ).group_by(AnswerFact.bank_id_snapshot, AnswerFact.bank_name_snapshot).all()
    for bid, bname, last_at, last_id in fact_bank_names:
        historical_bank_names.consider(
            int(bid) if bid is not None else None, bname, event_at=last_at, row_id=last_id
        )

    # The fact-derived fallback only matters for legacy rows whose Attempt
    # carries neither snapshot nor live exam bank.  Exams are created for one
    # bank; MIN picks a deterministic identity where the previous dict kept
    # whichever group PostgreSQL returned first (AUD7-03 removes that order
    # dependence together with the scan).
    fact_exam_banks = (
        db.query(
            AnswerFact.source_id.label("source_id"),
            func.min(AnswerFact.bank_id_snapshot).label("bank_id"),
        )
        .filter(
            AnswerFact.source_type == "exam",
            AnswerFact.user_id_snapshot == user_id,
        )
        .group_by(AnswerFact.source_id)
        .subquery()
    )
    resolved_bank = func.coalesce(Attempt.bank_id_snapshot, Exam.bank_id, fact_exam_banks.c.bank_id)

    bank_metrics: dict = {}
    attempt_bank_rows = (
        db.query(
            resolved_bank.label("bid"),
            Attempt.bank_name_snapshot.label("bname"),
            func.count(func.distinct(Attempt.id)).label("attempt_count"),
            func.coalesce(func.sum(Attempt.score), 0).label("score_sum"),
            func.max(Attempt.score).label("score_max"),
            func.max(Attempt.timestamp).label("last_at"),
            func.max(Attempt.id).label("last_id"),
        )
        .select_from(Attempt)
        .outerjoin(Exam, Attempt.exam_id == Exam.id)
        .outerjoin(fact_exam_banks, fact_exam_banks.c.source_id == Attempt.id)
        .filter(or_(Attempt.user_id == user_id, Attempt.user_id_snapshot == user_id))
        .group_by(resolved_bank, Attempt.bank_name_snapshot)
        .all()
    )
    for bid_value, bname, attempt_count, score_sum, score_max, last_at, last_id in attempt_bank_rows:
        bid = int(bid_value) if bid_value is not None else None
        historical_bank_names.consider(bid, bname, event_at=last_at, row_id=last_id)
        metrics = bank_metrics.setdefault(bid, {"count": 0, "sum": 0, "max": 0})
        metrics["count"] += int(attempt_count or 0)
        metrics["sum"] += int(score_sum or 0)
        metrics["max"] = max(metrics["max"], int(score_max or 0))
        # Attempt-only banks (a white paper with no fact rows) still need a
        # card, exactly as the full attempt scan used to create one.
        banks.setdefault(bid, {
            "bank_id": bid, "bank_name": bname or "已删除题库", "practice_questions": 0,
            "total_attempts": 0, "wrong_count": 0, "accuracy": 0.0,
            "avg_score": 0.0, "highest_score": 0, "total_score": 0,
            "type_stats": {}, "score_history": [],
            "_correct": 0, "_total": 0, "_raw_bank_name": bname,
        })

    # The per-bank history covers the newest 20 bank identities (AUD8-03):
    # the recency aggregate picks which banks still get a history, so the
    # ranked read below can no longer return one window per bank across the
    # user's whole history.  The recency order mirrors the window order -
    # NULL timestamps last, then the newest attempt, then the largest id.
    recent_bank_rows = (
        db.query(resolved_bank.label("bid"))
        .select_from(Attempt)
        .outerjoin(Exam, Attempt.exam_id == Exam.id)
        .outerjoin(fact_exam_banks, fact_exam_banks.c.source_id == Attempt.id)
        .filter(or_(Attempt.user_id == user_id, Attempt.user_id_snapshot == user_id))
        .group_by(resolved_bank)
        .order_by(
            func.max(Attempt.timestamp).is_(None).asc(),
            func.max(Attempt.timestamp).desc(),
            func.max(Attempt.id).desc(),
        )
        .limit(USER_DASHBOARD_MAX_HISTORY_BANKS)
        .all()
    )
    recent_bank_ids = [row[0] for row in recent_bank_rows]
    history_bank_filter = resolved_bank.in_(recent_bank_ids)
    # ``IN`` never matches a NULL group, so the unattributed legacy bucket
    # must be re-added explicitly when the recency read selected it.
    if any(bid is None for bid in recent_bank_ids):
        history_bank_filter = or_(history_bank_filter, resolved_bank.is_(None))
    history_ranked = (
        db.query(
            Attempt.id.label("attempt_id"),
            Attempt.exam_id.label("exam_id"),
            Attempt.score.label("score"),
            Attempt.timestamp.label("answered_at"),
            resolved_bank.label("bid"),
            func.row_number().over(
                partition_by=resolved_bank,
                order_by=(Attempt.timestamp.is_(None).asc(), Attempt.timestamp.desc(), Attempt.id.desc()),
            ).label("rn"),
        )
        .select_from(Attempt)
        .outerjoin(Exam, Attempt.exam_id == Exam.id)
        .outerjoin(fact_exam_banks, fact_exam_banks.c.source_id == Attempt.id)
        .filter(or_(Attempt.user_id == user_id, Attempt.user_id_snapshot == user_id))
        .filter(history_bank_filter)
        .subquery()
    )
    score_history_by_bank: dict = {}
    # Querying the subquery entity yields every window column including the
    # rank itself; the rank is consumed by the WHERE above and discarded here.
    for attempt_id, exam_id, score, answered_at, bid_value, _rank in (
        db.query(history_ranked).filter(history_ranked.c.rn <= 20).all()
    ):
        bid = int(bid_value) if bid_value is not None else None
        score_history_by_bank.setdefault(bid, []).append({
            "attempt_id": int(attempt_id),
            "exam_id": exam_id,
            "score": score,
            "time": answered_at.isoformat() if answered_at else None,
        })
    # Global history is the newest 20 submissions across every bank.  Every
    # global-newest item is also its own bank's newest item, so the merged
    # per-bank result above is equivalent; the direct LIMIT keeps this read
    # bounded too.  NULL timestamps sort last, matching the old string sort.
    global_history_rows = (
        db.query(Attempt.id, Attempt.exam_id, Attempt.score, Attempt.timestamp)
        .filter(or_(Attempt.user_id == user_id, Attempt.user_id_snapshot == user_id))
        .order_by(Attempt.timestamp.is_(None).asc(), Attempt.timestamp.desc(), Attempt.id.desc())
        .limit(20)
        .all()
    )
    score_history = [
        {
            "attempt_id": int(attempt_id),
            "exam_id": exam_id,
            "score": score,
            "time": answered_at.isoformat() if answered_at else None,
        }
        for attempt_id, exam_id, score, answered_at in global_history_rows
    ]
    # A4（甲）：按库错题数与 legacy 同源（见 _pending_wrong_counts）。
    for bank in banks.values():
        metrics = bank_metrics.get(bank["bank_id"], {"count": 0, "sum": 0, "max": 0})
        bank["total_attempts"] = metrics["count"]
        bank["wrong_count"] = int(pending_wrong_by_bank.get(bank["bank_id"], 0))
        bank["accuracy"] = round(bank["_correct"] / bank["_total"] * 100, 1) if bank["_total"] else 0.0
        # Per-bank score metrics use the same Attempt scalar as global exam
        # metrics, once per submission (including exams that emitted facts).
        bank["avg_score"] = round(metrics["sum"] / metrics["count"], 1) if metrics["count"] else 0.0
        bank["highest_score"] = metrics["max"]
        bank["total_score"] = metrics["sum"]
        # One explicit rule for the display name: the live bank wins, otherwise
        # the deterministic historical snapshot, otherwise the placeholder.
        bank["bank_name"] = resolve_display_name(
            current_bank_names.get(bank["bank_id"]),
            historical_bank_names,
            bank["bank_id"],
            "已删除题库",
        )
        bank["score_history"] = score_history_by_bank.get(bank["bank_id"], [])[:20]
        for key in ("_correct", "_total", "_raw_bank_name"):
            bank.pop(key, None)

    # B5：与 legacy 一致按 (sort_order, bank_id or 0) 排序，避免切换到 facts 读后
    # 个人看板题库下拉/卡片顺序随数据库分组返回顺序漂移。
    bank_sort_order = {
        int(row.id): int(row.sort_order or 0)
        for row in db.query(QuestionBank.id, QuestionBank.sort_order).all()
    }
    banks_sorted = sorted(
        banks.values(),
        key=lambda b: (
            bank_sort_order.get(int(b["bank_id"]), 10**9) if b["bank_id"] is not None else 10**9,
            b["bank_id"] if b["bank_id"] is not None else 0,
        ),
    )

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
        "banks": banks_sorted,
    }


@router.get("/{user_id}/dashboard")
def dashboard(user_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_password_ready)):
    require_self_or_admin(user_id, current_user)
    return statistics_cache.get_or_compute(
        ("users/dashboard", user_id),
        lambda: _compute_user_dashboard(user_id, db),
    )
