from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, Response, status
from sqlalchemy.orm import Session
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import DataError
import openpyxl
import csv
import io
import json
import random
import re

from app.core.database import get_db
from app.core.security import get_current_user_id, require_admin
from app.models.question import Question
from app.models.exam import Exam
from app.models.question_bank import QuestionBank
from app.schemas.question import QuestionCreate, QuestionOut

from app.utils.word_parser import parse_word, reparse_single_question

router = APIRouter(prefix="/questions", tags=["questions"])

VALID_TYPES = {"single", "multiple", "judge", "fill", "essay"}

TYPE_ALIASES = {
    "单选题": "single", "单选": "single", "单项选择": "single",
    "多选题": "multiple", "多选": "multiple", "多项选择": "multiple",
    "判断题": "judge", "判断": "judge",
    "填空题": "fill", "填空": "fill",
    "简答题": "essay", "简答": "essay",
}


def _cell_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _decode_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb2312"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _parse_file(file: UploadFile, skip_rows: int = 0) -> tuple[list[dict], str]:
    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename else ""
    raw = file.file.read()
    rows: list[dict] = []
    if ext == "csv":
        lines = _decode_text(raw).splitlines()
        if skip_rows > 0:
            lines = lines[skip_rows:]
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        rows = list(reader)
    elif ext == "xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True)
        ws = wb.active
        header_row = skip_rows + 1
        headers = [_cell_text(c.value) for c in next(ws.iter_rows(min_row=header_row, max_row=header_row))]
        for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
            parsed = {header: value for header, value in zip(headers, row) if header}
            if any(value is not None and _cell_text(value) for value in parsed.values()):
                rows.append(parsed)
    elif ext == "txt":
        text = _decode_text(raw)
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
    elif ext == "xls":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=".xls 文件不受支持，请另存为 .xlsx 后再导入",
        )
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported file format")
    file.file.seek(0)
    return rows, ext


def _normalize_type(raw: str) -> str:
    normalized = _cell_text(raw)
    return TYPE_ALIASES.get(normalized, normalized)


def _get_options(r: dict) -> list[str] | None:
    """Extract options list from a row dict."""
    if r.get("options"):
        raw_options = r["options"]
        if isinstance(raw_options, list):
            return [_cell_text(item) for item in raw_options if _cell_text(item)]
        try:
            parsed = json.loads(_cell_text(raw_options))
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, list):
            return [_cell_text(item) for item in parsed if _cell_text(item)]
        return None
    opt_keys = sorted(k for k in r if k.startswith("option_") and r[k])
    if opt_keys:
        return [_cell_text(r[k]) for k in opt_keys if _cell_text(r[k])]
    return None


def _normalize_answer(r: dict) -> None:
    """Convert option-letter answers (A/B/C) to actual content, and judge symbols (√/×) to Chinese."""
    answer = _cell_text(r.get("answer"))
    qtype = _cell_text(r.get("type"))
    r["answer"] = answer
    r["type"] = qtype
    if not answer or not qtype:
        return

    if qtype == "judge":
        if answer in ("√", "✔", "✓"):
            r["answer"] = "正确"
        elif answer in ("×", "✗", "✘", "X", "x"):
            r["answer"] = "错误"
        return

    if qtype in ("single", "multiple"):
        opts = _get_options(r)
        if not opts:
            return

        if qtype == "single":
            if re.fullmatch(r"[A-Za-z]", answer):
                idx = ord(answer.upper()) - ord("A")
                if 0 <= idx < len(opts):
                    r["answer"] = opts[idx]
        else:
            cleaned = re.sub(r"[\s,，、]+", "", answer)
            letters = re.findall(r"[A-Z]", answer.upper())
            if letters and re.fullmatch(r"[A-Z]+", cleaned):
                converted = []
                for letter in letters:
                    idx = ord(letter) - ord("A")
                    if 0 <= idx < len(opts):
                        converted.append(opts[idx])
                if converted:
                    r["answer"] = json.dumps(converted, ensure_ascii=False)


def _validate_row(r: dict, index: int) -> list[str]:
    errors = []
    for field in ("type", "content", "answer"):
        if field in r:
            r[field] = _cell_text(r.get(field))
    missing = [field for field in ("type", "content", "answer") if not r.get(field)]
    if missing:
        errors.append(f"缺少必填字段: {', '.join(missing)}")
    if r.get("type") and r["type"] not in VALID_TYPES:
        errors.append(f"非法题型: '{r['type']}'")
    if r.get("options"):
        if isinstance(r["options"], list):
            return errors
        try:
            parsed = json.loads(_cell_text(r["options"]))
            if not isinstance(parsed, list):
                errors.append("非法 options JSON")
        except json.JSONDecodeError:
            errors.append("非法 options JSON")
    if r.get("score") not in (None, ""):
        try:
            score = float(_cell_text(r["score"]))
            if not score.is_integer() or score < 1:
                errors.append("score 必须是正整数")
            else:
                r["score"] = int(score)
        except (TypeError, ValueError):
            errors.append("score 必须是正整数")
    return errors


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


def _matches_answer_filters(
    q: Question,
    single_answer: str | None,
    exclude_all_correct_multi: bool,
    judge_answer: str | None,
) -> bool:
    if q.type == "single" and single_answer:
        opts = q.options or []
        ans = q.answer.strip() if q.answer else ""
        if not opts or not ans:
            return False
        letters = [a.strip().upper() for a in single_answer.split(",") if a.strip()]
        matched = False
        for letter in letters:
            try:
                idx = ord(letter) - 65
                if 0 <= idx < len(opts) and opts[idx] == ans:
                    matched = True
                    break
            except (IndexError, TypeError):
                continue
        if not matched:
            return False

    if q.type == "multiple" and exclude_all_correct_multi:
        try:
            correct_set = set(json.loads(q.answer))
        except (json.JSONDecodeError, TypeError):
            return False
        opt_count = len(q.options) if q.options else 0
        if opt_count > 0 and len(correct_set) == opt_count:
            return False

    if q.type == "judge" and judge_answer:
        norm = q.answer.strip() if q.answer else ""
        expected = judge_answer.strip()
        is_correct = norm in ("正确", "对", "√")
        is_wrong = norm in ("错误", "错", "×")
        if expected == "正确" and not is_correct:
            return False
        if expected == "错误" and not is_wrong:
            return False

    return True


@router.get("", response_model=list[QuestionOut])
def list_questions(
    response: Response,
    type: str | None = Query(None, description="Single question type filter"),
    types: str | None = Query(None, description="Comma-separated question types, e.g. 'single,multiple'"),
    tag: str | None = Query(None),
    bank_id: int | None = Query(None),
    ids: str | None = Query(None, description="Comma-separated question IDs"),
    search: str | None = Query(None, description="Search in question content"),
    single_answer: str | None = Query(None, description="Filter single-choice by answer option(s), comma-separated for multiple e.g. A,B,C"),
    exclude_all_correct_multi: bool = Query(False, description="Exclude multiple-choice where all options are correct"),
    judge_answer: str | None = Query(None, description="Filter judge by answer (正确/错误)"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_current_user_id),
):
    q = db.query(Question)
    if types:
        type_list = [t.strip() for t in types.split(",") if t.strip()]
        q = q.filter(Question.type.in_(type_list))
    elif type:
        q = q.filter(Question.type == type)
    if tag:
        # questions.tags is JSON (not JSONB); cast it before using PostgreSQL's
        # array containment operator so a tag matches an exact array element.
        q = q.filter(Question.tags.cast(JSONB).contains([tag]))
    if bank_id:
        q = q.filter(Question.bank_id == bank_id)
    if ids:
        id_list = _parse_ids(ids)
        if id_list:
            q = q.filter(Question.id.in_(id_list))
    if search:
        q = q.filter(Question.content.ilike(f"%{search}%"))
    all_qs = q.all()
    if any([single_answer, exclude_all_correct_multi, judge_answer]):
        all_qs = [x for x in all_qs if _matches_answer_filters(x, single_answer, exclude_all_correct_multi, judge_answer)]
    response.headers["X-Total-Count"] = str(len(all_qs))
    return all_qs[skip : skip + limit]


def _shuffled_question_out(q: Question) -> QuestionOut:
    """返回选项已打乱的 QuestionOut（仅 single/multiple 且选项数 > 2 时打乱）。"""
    out = QuestionOut.model_validate(q)
    if q.type in ("single", "multiple") and q.options and len(q.options) > 2:
        shuffled = list(q.options)
        random.shuffle(shuffled)
        out.options = shuffled
    return out


@router.get("/practice", response_model=list[QuestionOut])
def practice_questions(
    types: str = Query("", description="comma-separated question types, e.g. 'single,multiple'"),
    order: str = Query("sequential", pattern="^(sequential|random)$"),
    limit: int = Query(50, ge=1, le=10000),
    bank_id: int | None = Query(None),
    single_answer: str | None = Query(None, description="Filter single-choice by answer option(s), comma-separated for multiple e.g. A,B,C"),
    exclude_all_correct_multi: bool = Query(False, description="Exclude multiple-choice where all options are correct"),
    judge_answer: str | None = Query(None, description="Filter judge by answer (正确/错误)"),
    shuffle_options: bool = Query(False, description="Shuffle the order of options for single/multiple questions"),
    db: Session = Depends(get_db),
    _user_id: int = Depends(get_current_user_id),
):
    q = db.query(Question)
    if types:
        type_list = [t.strip() for t in types.split(",") if t.strip()]
        q = q.filter(Question.type.in_(type_list))
    if bank_id:
        q = q.filter(Question.bank_id == bank_id)
    all_qs = q.all()
    if any([single_answer, exclude_all_correct_multi, judge_answer]):
        all_qs = [x for x in all_qs if _matches_answer_filters(x, single_answer, exclude_all_correct_multi, judge_answer)]
    if order == "random":
        random.shuffle(all_qs)
    else:
        all_qs.sort(key=lambda x: x.id)
    result = all_qs[:limit]
    if shuffle_options:
        return [_shuffled_question_out(q) for q in result]
    return result


@router.get("/{question_id}", response_model=QuestionOut)
def get_question(question_id: int, db: Session = Depends(get_db), _user_id: int = Depends(get_current_user_id)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    return q


@router.post("", response_model=QuestionOut, status_code=status.HTTP_201_CREATED)
def create_question(body: QuestionCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    _ensure_bank_exists(db, body.bank_id)
    qdict = body.model_dump()
    _normalize_answer(qdict)
    q = Question(**qdict)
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
    qdict = body.model_dump()
    _normalize_answer(qdict)
    for k, v in qdict.items():
        setattr(q, k, v)
    db.commit()
    db.refresh(q)
    return q


@router.post("/convert-word")
def convert_word(
    file: UploadFile = File(...),
    default_type: str | None = Form(None, description="Override question type for all rows (single/multiple/judge/fill/essay)"),
    _=Depends(require_admin),
):
    """Parse a .docx file and return structured question rows for editing.
    
    If default_type is provided, all parsed rows will use that type as a hint
    (overrides auto-detection if set).
    """
    if not file.filename or not file.filename.lower().endswith(".docx"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only .docx files are supported")
    raw = file.file.read()
    try:
        result = parse_word(raw, default_type=default_type)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"无法解析 Word 文件: {e}",
        )
    file.file.seek(0)
    return result


@router.post("/reparse-single")
def reparse_single(
    content: str = Form(...),
    options_text: str | None = Form(None),
    answer: str | None = Form(None),
    default_type: str | None = Form(None, description="Question type hint"),
    _=Depends(require_admin),
):
    """Re-parse a single question's content and return updated fields.
    
    Used when user manually edits a question in the Word import table
    and clicks "re-parse" to re-extract options, re-detect type, and normalize answer.
    """
    result = reparse_single_question(
        content=content,
        options_text=options_text,
        answer=answer,
        default_type=default_type,
    )
    return result


@router.post("/import/preview")
def import_preview(
    file: UploadFile = File(...),
    column_mapping: str | None = Form(None, description="JSON dict mapping source columns to target fields"),
    skip_rows: int = Form(0, description="Number of leading rows to skip before header row"),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename else ""
    raw = file.file.read()
    sk = max(0, skip_rows)

    if ext == "csv":
        lines = _decode_text(raw).splitlines()
        if sk > 0:
            lines = lines[sk:]
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        headers = reader.fieldnames or []
        rows = list(reader)
        result = {"headers": headers, "sample": rows[:5], "total": len(rows)}
    elif ext == "xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True)
        ws = wb.active
        header_row = sk + 1
        headers = [_cell_text(c.value) for c in next(ws.iter_rows(min_row=header_row, max_row=header_row))]
        sample = []
        total = 0
        for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
            if all(v is None for v in row):
                break
            total += 1
            if len(sample) < 5:
                sample.append({header: value for header, value in zip(headers, row) if header})
        result = {"headers": [header for header in headers if header], "sample": sample, "total": total}
    elif ext == "xls":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=".xls 文件不受支持，请另存为 .xlsx 后再导入",
        )
    elif ext == "txt":
        text = _decode_text(raw)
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
        result = {"headers": headers, "sample": rows[:5], "total": len(rows)}
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported file format")

    if column_mapping:
        try:
            mapping = json.loads(column_mapping) if column_mapping else {}
        except json.JSONDecodeError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid column_mapping JSON")
        if not isinstance(mapping, dict):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="column_mapping must be a JSON object")
        file.file.seek(0)
        all_rows, _ = _parse_file(file, skip_rows=max(0, skip_rows))
        mapped = _apply_mapping(all_rows, mapping)
        for r in mapped:
            if r.get("type"):
                r["type"] = _normalize_type(r["type"])
            _normalize_answer(r)
        errors = {}
        valid_count = 0
        for i, r in enumerate(mapped, start=1):
            row_errors = _validate_row(r, i)
            if row_errors:
                errors[str(i)] = row_errors
            else:
                valid_count += 1
        result["validation"] = {"valid_count": valid_count, "error_count": len(errors), "errors": errors}

    return result


@router.post("/deduplicate")
def deduplicate_questions(
    bank_id: int = Form(...),
    confirm: bool = Form(False),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """Find and optionally remove duplicate questions (same content) in a bank."""
    questions = db.query(Question).filter(Question.bank_id == bank_id).order_by(Question.id).all()
    groups: dict[str, list[dict]] = {}
    for q in questions:
        groups.setdefault(q.content, []).append({
            "id": q.id, "type": q.type, "content": q.content, "answer": q.answer,
        })
    duplicates = [g for g in groups.values() if len(g) > 1]

    if not confirm:
        return {"duplicate_count": len(duplicates), "groups": duplicates}

    deleted = []
    for group in duplicates:
        for dup in group[1:]:
            db.query(Question).filter(Question.id == dup["id"]).delete()
            deleted.append(dup["id"])
    db.commit()
    return {"deleted_count": len(deleted), "deleted_ids": deleted}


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
            if target:
                mapped[target] = v
        result.append(mapped)
    return result


@router.post("/import", status_code=status.HTTP_201_CREATED)
def import_questions(
    file: UploadFile = File(...),
    exam_name: str | None = Form(None),
    bank_id: int | None = Form(None),
    column_mapping: str | None = Form(None, description="JSON dict mapping source columns to target fields"),
    skip_rows: int = Form(0, description="Number of leading rows to skip before header row"),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    try:
        mapping = json.loads(column_mapping) if column_mapping else {}
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid column_mapping JSON")
    if not isinstance(mapping, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="column_mapping must be a JSON object")

    _ensure_bank_exists(db, bank_id)

    rows, _ = _parse_file(file, skip_rows=max(0, skip_rows))
    mapped = _apply_mapping(rows, mapping)
    for r in mapped:
        if r.get("type"):
            r["type"] = _normalize_type(r["type"])
        _normalize_answer(r)

    questions = []
    skipped = []
    for index, r in enumerate(mapped, start=1):
        errors = _validate_row(r, index)
        if errors:
            skipped.append({"row": index, "errors": errors})
            continue
        opts = None
        if r.get("options"):
            if isinstance(r["options"], list):
                opts = [_cell_text(item) for item in r["options"] if _cell_text(item)]
            else:
                opts = json.loads(_cell_text(r["options"]))
                if isinstance(opts, list):
                    opts = [_cell_text(item) for item in opts if _cell_text(item)]
        elif r.get("option_a"):
            opt_keys = sorted(k for k in r if k.startswith("option_") and r[k])
            opts = [_cell_text(r[k]) for k in opt_keys if _cell_text(r[k])]

        tags = []
        if r.get("source"):
            tags = [tag.strip() for tag in _cell_text(r["source"]).split(",") if tag.strip()]
        elif r.get("tags"):
            tags = [tag.strip() for tag in _cell_text(r["tags"]).split(",") if tag.strip()]

        q = Question(
            type=r["type"],
            content=_cell_text(r["content"]),
            options=opts,
            answer=_cell_text(r["answer"]),
            score=int(r.get("score") or 1),
            explanation=_cell_text(r.get("explanation")) or None,
            tags=tags,
            bank_id=bank_id,
        )
        db.add(q)
        questions.append(q)
    try:
        import logging
        logger = logging.getLogger(__name__)
        for i, q in enumerate(questions):
            logger.info("Pre-flush Q%s: type=%s answer=%s score=%s options=%s tags=%s bank_id=%s expl=%s",
                        i, q.type, q.answer, q.score, q.options, q.tags, q.bank_id, q.explanation)
        db.flush()  # 先 flush 拿到题目 ID
        for q in questions:
            db.refresh(q)
        exam = None
        if exam_name and questions:
            exam = Exam(
                name=exam_name,
                question_ids=[q.id for q in questions],
                visibility="official",
                bank_id=bank_id,
            )
            db.add(exam)
        db.commit()  # 题目和组卷在同一个事务中提交
    except DataError as e:
        db.rollback()
        diag = getattr(e.orig, 'diag', None)
        col = diag.column_name if diag else '?'
        tb = diag.table_name if diag else '?'
        stmt = getattr(e, 'statement', '?')
        params = getattr(e, 'params', '?')
        logger.error(
            "DataError: stmt=%s params=%s orig=%s", stmt, params, e.orig
        )
        logger.error("All %d question data on failure: %s", len(questions),
                     [{"type": q.type, "answer": q.answer, "score": q.score,
                       "options": q.options, "tags": q.tags, "bank_id": q.bank_id,
                       "explanation": q.explanation} for q in questions])
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"数据库写入错误 (表={tb}, 列={col}, 语句={stmt[:200]}): {e.orig}",
        )

    return {
        "imported": len(questions),
        "skipped": skipped,
        "questions": questions,
        "exam_id": exam.id if exam else None,
    }
