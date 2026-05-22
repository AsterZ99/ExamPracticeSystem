from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, status
from sqlalchemy.orm import Session
from sqlalchemy import func
import openpyxl
import csv
import io
import json

from app.core.database import get_db
from app.core.security import require_admin
from app.models.question import Question
from app.models.exam import Exam
from app.schemas.question import QuestionCreate, QuestionOut

router = APIRouter(prefix="/questions", tags=["questions"])


@router.get("", response_model=list[QuestionOut])
def list_questions(
    type: str | None = Query(None),
    tag: str | None = Query(None),
    difficulty: int | None = Query(None),
    bank_id: int | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    q = db.query(Question)
    if type:
        q = q.filter(Question.type == type)
    if tag:
        q = q.filter(Question.tags.contains(json.dumps(tag)))
    if difficulty:
        q = q.filter(Question.difficulty == difficulty)
    if bank_id:
        q = q.filter(Question.bank_id == bank_id)
    return q.offset(skip).limit(limit).all()


@router.get("/practice", response_model=list[QuestionOut])
def practice_questions(
    types: str = Query("", description="comma-separated question types, e.g. 'single,multiple'"),
    order: str = Query("sequential", pattern="^(sequential|random)$"),
    limit: int = Query(50, ge=1, le=200),
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(Question)
    if types:
        type_list = [t.strip() for t in types.split(",") if t.strip()]
        q = q.filter(Question.type.in_(type_list))
    if bank_id:
        q = q.filter(Question.bank_id == bank_id)
    if order == "random":
        q = q.order_by(func.random())
    else:
        q = q.order_by(Question.id)
    return q.limit(limit).all()


@router.get("/{question_id}", response_model=QuestionOut)
def get_question(question_id: int, db: Session = Depends(get_db)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    return q


@router.post("", response_model=QuestionOut, status_code=status.HTTP_201_CREATED)
def create_question(body: QuestionCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    q = Question(**body.model_dump())
    db.add(q)
    db.commit()
    db.refresh(q)
    return q


@router.put("/{question_id}", response_model=QuestionOut)
def update_question(question_id: int, body: QuestionCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    for k, v in body.model_dump().items():
        setattr(q, k, v)
    db.commit()
    db.refresh(q)
    return q


@router.delete("/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(question_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    db.delete(q)
    db.commit()


@router.post("/import", response_model=list[QuestionOut], status_code=status.HTTP_201_CREATED)
def import_questions(
    file: UploadFile = File(...),
    exam_name: str | None = Form(None),
    bank_id: int | None = Form(None),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename else ""
    raw = file.file.read()

    rows: list[dict] = []
    if ext == "csv":
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        rows = list(reader)
    elif ext in ("xlsx", "xls"):
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True)
        ws = wb.active
        headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
        for row in ws.iter_rows(min_row=2, values_only=True):
            rows.append(dict(zip(headers, row)))
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported file format")

    questions = []
    for r in rows:
        opts = None
        if r.get("options"):
            opts = json.loads(r["options"])
        elif r.get("option_a"):
            opts = [v for k, v in r.items() if k.startswith("option_") and v]

        q = Question(
            type=r["type"],
            content=r["content"],
            options=opts,
            answer=r["answer"],
            score=int(r.get("score", 1)),
            tags=r.get("source", "").split(",") if r.get("source") else (r.get("tags", "").split(",") if r.get("tags") else []),
            difficulty=int(r.get("difficulty", 1)),
            bank_id=bank_id,
        )
        db.add(q)
        questions.append(q)
    db.commit()
    for q in questions:
        db.refresh(q)

    if exam_name:
        exam = Exam(name=exam_name, question_ids=[q.id for q in questions], is_official=True)
        db.add(exam)
        db.commit()

    return questions
