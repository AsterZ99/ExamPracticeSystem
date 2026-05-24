from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, Response, status
from sqlalchemy.orm import Session
from sqlalchemy import func
import openpyxl
import csv
import io
import json
import re

from app.core.database import get_db
from app.core.security import get_current_user_id, require_admin
from app.models.question import Question
from app.models.exam import Exam
from app.models.question_bank import QuestionBank
from app.schemas.question import QuestionCreate, QuestionOut

router = APIRouter(prefix="/questions", tags=["questions"])


def _ensure_bank_exists(db: Session, bank_id: int | None) -> None:
    if bank_id is None:
        return
    if not db.query(QuestionBank).filter(QuestionBank.id == bank_id).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bank not found")


def _parse_ids(ids: str) -> list[int]:
    try:
        return [int(x) for x in ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid question IDs")


@router.get("", response_model=list[QuestionOut])
def list_questions(
    response: Response,
    type: str | None = Query(None),
    tag: str | None = Query(None),
    difficulty: int | None = Query(None),
    bank_id: int | None = Query(None),
    ids: str | None = Query(None, description="Comma-separated question IDs"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_current_user_id),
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
    if ids:
        id_list = _parse_ids(ids)
        if id_list:
            q = q.filter(Question.id.in_(id_list))
    response.headers["X-Total-Count"] = str(q.count())
    return q.offset(skip).limit(limit).all()


@router.get("/practice", response_model=list[QuestionOut])
def practice_questions(
    types: str = Query("", description="comma-separated question types, e.g. 'single,multiple'"),
    order: str = Query("sequential", pattern="^(sequential|random)$"),
    limit: int = Query(50, ge=1, le=200),
    bank_id: int | None = Query(None),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_current_user_id),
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
def get_question(question_id: int, db: Session = Depends(get_db), _user_id: int = Depends(get_current_user_id)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    return q


@router.post("", response_model=QuestionOut, status_code=status.HTTP_201_CREATED)
def create_question(body: QuestionCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    _ensure_bank_exists(db, body.bank_id)
    q = Question(**body.model_dump())
    db.add(q)
    db.commit()
    db.refresh(q)
    return q


@router.put("/{question_id}", response_model=QuestionOut)
def update_question(question_id: int, body: QuestionCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    _ensure_bank_exists(db, body.bank_id)
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    for k, v in body.model_dump().items():
        setattr(q, k, v)
    db.commit()
    db.refresh(q)
    return q


@router.post("/import/preview")
def import_preview(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename else ""
    raw = file.file.read()

    if ext == "csv":
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        headers = reader.fieldnames or []
        sample = []
        for i, row in enumerate(reader):
            if i >= 5:
                break
            sample.append(row)
        return {"headers": headers, "sample": sample, "total": reader.line_num - 1}
    elif ext in ("xlsx", "xls"):
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True)
        ws = wb.active
        headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
        sample = []
        total = 0
        for row in ws.iter_rows(min_row=2, values_only=True):
            if all(v is None for v in row):
                break
            total += 1
            if len(sample) < 5:
                sample.append(dict(zip(headers, row)))
        return {"headers": headers, "sample": sample, "total": total}
    elif ext == "txt":
        text = raw.decode("utf-8-sig")
        blocks = re.split(r"\n\s*\n", text.strip())
        rows = []
        for block in blocks:
            lines = block.strip().splitlines()
            if not lines:
                continue
            row: dict[str, str] = {}
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                if "=" in line:
                    k, _, v = line.partition("=")
                elif ":" in line:
                    k, _, v = line.partition(":")
                else:
                    continue
                row[k.strip().lower()] = v.strip()
            if row.get("type") and row.get("content"):
                rows.append(row)
        headers = list(set(k for r in rows for k in r))
        return {"headers": headers, "sample": rows[:5], "total": len(rows)}
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported file format")


@router.delete("/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(question_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    db.delete(q)
    db.commit()


def _apply_mapping(rows: list[dict], mapping: dict[str, str]) -> list[dict]:
    if not mapping:
        return rows
    result = []
    for r in rows:
        mapped = {}
        for k, v in r.items():
            target = mapping.get(k, k)
            mapped[target] = v
        result.append(mapped)
    return result


@router.post("/import", response_model=list[QuestionOut], status_code=status.HTTP_201_CREATED)
def import_questions(
    file: UploadFile = File(...),
    exam_name: str | None = Form(None),
    bank_id: int | None = Form(None),
    column_mapping: str | None = Form(None, description="JSON dict mapping source columns to target fields"),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename else ""
    raw = file.file.read()
    try:
        mapping = json.loads(column_mapping) if column_mapping else {}
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid column_mapping JSON")
    if not isinstance(mapping, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="column_mapping must be a JSON object")

    _ensure_bank_exists(db, bank_id)

    rows: list[dict] = []
    if ext == "csv":
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        rows = _apply_mapping(list(reader), mapping)
    elif ext in ("xlsx", "xls"):
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True)
        ws = wb.active
        headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
        raw_rows = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            raw_rows.append(dict(zip(headers, row)))
        rows = _apply_mapping(raw_rows, mapping)
    elif ext == "txt":
        text = raw.decode("utf-8-sig")
        for block in re.split(r"\n\s*\n", text.strip()):
            lines = block.strip().splitlines()
            if not lines:
                continue
            row: dict[str, str] = {}
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                if "=" in line:
                    k, _, v = line.partition("=")
                elif ":" in line:
                    k, _, v = line.partition(":")
                else:
                    continue
                row[k.strip().lower()] = v.strip()
            if row.get("type") and row.get("content"):
                rows.append(row)
        rows = _apply_mapping(rows, mapping)
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported file format")

    questions = []
    for index, r in enumerate(rows, start=1):
        missing = [field for field in ("type", "content", "answer") if not r.get(field)]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Row {index} missing required fields: {', '.join(missing)}",
            )
        if r["type"] not in {"single", "multiple", "judge", "fill", "essay"}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Row {index} has invalid question type")
        opts = None
        if r.get("options"):
            try:
                opts = json.loads(r["options"])
            except json.JSONDecodeError:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Row {index} has invalid options JSON")
        elif r.get("option_a"):
            opts = [v for k, v in r.items() if k.startswith("option_") and v]

        try:
            difficulty = int(r.get("difficulty", 1))
        except (TypeError, ValueError):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Row {index} has invalid difficulty")

        q = Question(
            type=r["type"],
            content=r["content"],
            options=opts,
            answer=r["answer"],
            tags=r.get("source", "").split(",") if r.get("source") else (r.get("tags", "").split(",") if r.get("tags") else []),
            difficulty=difficulty,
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
