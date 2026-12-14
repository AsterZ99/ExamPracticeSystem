from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_ready_user_id, require_admin
from app.models.question_bank import QuestionBank
from app.models.exam import Exam
from app.models.question import Question
from app.schemas.question_bank import BankCreate, BankSettingsUpdate, BankUpdate, BankOut
from app.services.statistics_cache import invalidate_statistics_cache

router = APIRouter(prefix="/banks", tags=["banks"])


@router.get("", response_model=list[BankOut])
def list_banks(db: Session = Depends(get_db), _user_id: int = Depends(get_ready_user_id)):
    return db.query(QuestionBank).order_by(QuestionBank.sort_order, QuestionBank.id).all()


@router.put("/settings", response_model=list[BankOut])
def update_bank_settings(
    body: BankSettingsUpdate,
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    banks = db.query(QuestionBank).with_for_update().all()
    bank_ids = {bank.id for bank in banks}
    if len(body.bank_order) != len(set(body.bank_order)) or set(body.bank_order) != bank_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="bank_order 必须包含所有题库且不能重复",
        )
    if body.default_bank_id is not None and body.default_bank_id not in bank_ids:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="默认题库不存在")

    bank_by_id = {bank.id: bank for bank in banks}
    for sort_order, bank_id in enumerate(body.bank_order):
        bank_by_id[bank_id].sort_order = sort_order

    # Clear first so the partial unique index never sees two default banks.
    db.query(QuestionBank).update(
        {QuestionBank.is_default: False},
        synchronize_session=False,
    )
    if body.default_bank_id is not None:
        bank_by_id[body.default_bank_id].is_default = True

    db.commit()
    invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings"))
    return db.query(QuestionBank).order_by(QuestionBank.sort_order, QuestionBank.id).all()


@router.get("/{bank_id}", response_model=BankOut)
def get_bank(bank_id: int, db: Session = Depends(get_db), _user_id: int = Depends(get_ready_user_id)):
    bank = db.query(QuestionBank).filter(QuestionBank.id == bank_id).first()
    if not bank:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bank not found")
    return bank


@router.post("", response_model=BankOut, status_code=status.HTTP_201_CREATED)
def create_bank(body: BankCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    max_sort_order = db.query(func.max(QuestionBank.sort_order)).scalar()
    has_default = db.query(QuestionBank.id).filter(QuestionBank.is_default.is_(True)).first() is not None
    bank = QuestionBank(
        name=body.name,
        description=body.description,
        source_config=body.source_config,
        sort_order=(max_sort_order if max_sort_order is not None else -1) + 1,
        is_default=not has_default,
    )
    db.add(bank)
    db.commit()
    db.refresh(bank)
    invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings"))
    return bank


@router.put("/{bank_id}", response_model=BankOut)
def update_bank(bank_id: int, body: BankUpdate, db: Session = Depends(get_db), _=Depends(require_admin)):
    bank = db.query(QuestionBank).filter(QuestionBank.id == bank_id).first()
    if not bank:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bank not found")
    if body.name is not None:
        bank.name = body.name
    if body.description is not None:
        bank.description = body.description
    if body.source_config is not None:
        bank.source_config = body.source_config
    db.commit()
    db.refresh(bank)
    invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings"))
    return bank


@router.delete("/{bank_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_bank(bank_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    bank = db.query(QuestionBank).filter(QuestionBank.id == bank_id).first()
    if not bank:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bank not found")

    exam_count = db.query(Exam.id).filter(Exam.bank_id == bank_id).count()
    question_count = db.query(Question.id).filter(Question.bank_id == bank_id).count()
    if exam_count or question_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"题库仍被使用，无法删除（{exam_count} 套试卷、{question_count} 道题目）；请先删除或迁移关联数据",
        )
    was_default = bank.is_default
    db.delete(bank)
    db.flush()
    if was_default:
        replacement = db.query(QuestionBank).order_by(QuestionBank.sort_order, QuestionBank.id).first()
        if replacement:
            replacement.is_default = True
    db.commit()
    invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings"))
