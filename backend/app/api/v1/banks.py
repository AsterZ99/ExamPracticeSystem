from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user_id, require_admin
from app.models.question_bank import QuestionBank
from app.models.exam import Exam
from app.models.question import Question
from app.schemas.question_bank import BankCreate, BankUpdate, BankOut

router = APIRouter(prefix="/banks", tags=["banks"])


@router.get("", response_model=list[BankOut])
def list_banks(db: Session = Depends(get_db), _user_id: int = Depends(get_current_user_id)):
    return db.query(QuestionBank).order_by(QuestionBank.id).all()


@router.get("/{bank_id}", response_model=BankOut)
def get_bank(bank_id: int, db: Session = Depends(get_db), _user_id: int = Depends(get_current_user_id)):
    bank = db.query(QuestionBank).filter(QuestionBank.id == bank_id).first()
    if not bank:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bank not found")
    return bank


@router.post("", response_model=BankOut, status_code=status.HTTP_201_CREATED)
def create_bank(body: BankCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    bank = QuestionBank(name=body.name, description=body.description)
    db.add(bank)
    db.commit()
    db.refresh(bank)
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
    db.commit()
    db.refresh(bank)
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
    db.delete(bank)
    db.commit()
