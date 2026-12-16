from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import DataError
import openpyxl
import csv
import io
import json
import random
import re

from app.core.database import get_db
from app.core.security import get_ready_user_id, require_admin
from app.core.config import settings
from app.models.question import Question
from app.models.exam import Exam
from app.models.question_bank import QuestionBank
from app.schemas.question import QuestionCreate, QuestionOut

from app.utils.word_parser import parse_word, reparse_single_question
from app.services.answers import (
    normalize_judge,
    ChoiceAnswerValidationError,
    validate_choice_answer,
    validate_choice_options,
)
from app.services.statistics_cache import invalidate_statistics_cache
from app.services.upload_limits import (
    UploadValidationError,
    read_limited,
    upload_http_exception,
    validate_row_count,
    validate_zip_archive,
)

router = APIRouter(prefix="/questions", tags=["questions"])

VALID_TYPES = {"single", "multiple", "judge", "fill", "essay"}

TYPE_ALIASES = {
    "单选题": "single", "单选": "single", "单项选择": "single",
    "多选题": "multiple", "多选": "multiple", "多项选择": "multiple",
    "判断题": "judge", "判断": "judge",
    "填空题": "fill", "填空": "fill",
    "简答题": "essay", "简答": "essay",
}


def _validate_option_values(question_type: str, options: list[str] | None) -> None:
    """Reject ambiguous option sets before they can be used for answering.

    Answers are matched against option text (rather than a generated DOM
    index), so duplicate values make it impossible to represent a user's
    selection reliably.  Case-insensitive comparison mirrors the answer
    normalisation rules used by the grading service.
    """
    if question_type not in ("single", "multiple"):
        return
    try:
        validate_choice_options(options)
    except ChoiceAnswerValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": exc.code,
                "message": str(exc),
                "context": {"field": "options", "question_type": question_type},
            },
        )


def _validate_and_normalize_answer(question_type: str, options: list[str] | None, answer):
    """Validate choice answers and return the canonical database value."""

    if question_type not in ("single", "multiple"):
        return _cell_text(answer)
    try:
        return validate_choice_answer(question_type, options, answer)
    except ChoiceAnswerValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": exc.code,
                "message": str(exc),
                "context": {"field": "answer", "question_type": question_type},
            },
        )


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


def _read_import_bytes(file: UploadFile, ext: str) -> bytes:
    try:
        allowed_types = {
            "csv": {"text/csv", "text/plain", "application/csv", "application/octet-stream"},
            "txt": {"text/plain", "application/octet-stream"},
            "xlsx": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "application/vnd.ms-excel",
                "application/zip",
                "application/octet-stream",
            },
            "docx": {
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "application/zip",
                "application/octet-stream",
            },
        }
        content_type = (file.content_type or "").lower().split(";", 1)[0].strip()
        if content_type and ext in allowed_types and content_type not in allowed_types[ext]:
            invalid = UploadValidationError(
                "INVALID_UPLOAD",
                "上传文件 MIME 类型与扩展名不匹配",
                context={"extension": ext, "content_type": content_type},
            )
            raise upload_http_exception(invalid)
        raw = read_limited(file.file, settings.UPLOAD_MAX_BYTES)
        if ext in {"xlsx", "docx"}:
            validate_zip_archive(
                raw,
                max_uncompressed_bytes=settings.UPLOAD_MAX_UNCOMPRESSED_BYTES,
                max_members=settings.UPLOAD_MAX_ARCHIVE_MEMBERS,
                label=ext.upper(),
            )
        return raw
    except UploadValidationError as exc:
        raise upload_http_exception(exc) from exc


def _parse_file(file: UploadFile, skip_rows: int = 0) -> tuple[list[dict], str]:
    ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename else ""
    raw = _read_import_bytes(file, ext)
    rows: list[dict] = []
    if ext == "csv":
        lines = _decode_text(raw).splitlines()
        if skip_rows > 0:
            lines = lines[skip_rows:]
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        for row in reader:
            rows.append(row)
            try:
                validate_row_count(len(rows), settings.UPLOAD_MAX_ROWS)
            except UploadValidationError as exc:
                raise upload_http_exception(exc) from exc
    elif ext == "xlsx":
        wb = None
        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True)
            if len(wb.worksheets) > settings.UPLOAD_MAX_ARCHIVE_MEMBERS:
                raise UploadValidationError(
                    "UPLOAD_TOO_LARGE", "XLSX 文件包含过多工作表",
                    context={"max_worksheets": settings.UPLOAD_MAX_ARCHIVE_MEMBERS},
                )
            ws = wb.active
            header_row = skip_rows + 1
            headers = [_cell_text(c.value) for c in next(ws.iter_rows(min_row=header_row, max_row=header_row))]
            for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
                parsed = {header: value for header, value in zip(headers, row) if header}
                if any(value is not None and _cell_text(value) for value in parsed.values()):
                    rows.append(parsed)
                    validate_row_count(len(rows), settings.UPLOAD_MAX_ROWS)
        except UploadValidationError as exc:
            raise upload_http_exception(exc) from exc
        except Exception as exc:
            invalid = UploadValidationError("INVALID_UPLOAD", "XLSX 文件无法解析")
            raise upload_http_exception(invalid) from exc
        finally:
            if wb is not None:
                wb.close()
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
                try:
                    validate_row_count(len(rows), settings.UPLOAD_MAX_ROWS)
                except UploadValidationError as exc:
                    raise upload_http_exception(exc) from exc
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
        # 统一走 answers.normalize_judge：把 √/×/T/F/TRUE/是/否/1/0 等同义值都规范成
        # 正确/错误，与判分（normalize_answer）用同一套映射，避免导入与判分口径不一致。
        normalized = normalize_judge(answer)
        if normalized is not None:
            r["answer"] = normalized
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
            # Parse structured arrays before looking for legacy letter codes.
            # Otherwise option text such as ``A,B`` would be mistaken for the
            # two option letters A and B and silently change the answer.
            parsed = None
            try:
                parsed = json.loads(answer)
            except json.JSONDecodeError:
                pass
            values = parsed if isinstance(parsed, list) else None
            if values is not None:
                letter_values = [
                    _cell_text(value).upper()
                    for value in values
                ]
                if letter_values and all(re.fullmatch(r"[A-Z]", value) for value in letter_values):
                    converted = []
                    for letter in letter_values:
                        idx = ord(letter) - ord("A")
                        if 0 <= idx < len(opts):
                            converted.append(opts[idx])
                    if len(converted) == len(letter_values):
                        r["answer"] = json.dumps(converted, ensure_ascii=False)
                else:
                    r["answer"] = json.dumps(values, ensure_ascii=False)
            else:
                # Legacy ``AC``/``A,C`` forms are converted only when every
                # token is a single letter.  Actual option text remains intact
                # for the shared validator to match exactly.
                tokens = [part.strip() for part in re.split(r"[,，、]", answer) if part.strip()]
                letters = [token.upper() for token in tokens]
                compact = len(tokens) == 1 and re.fullmatch(r"[A-Za-z]+", tokens[0] or "")
                if compact:
                    letters = list(tokens[0].upper())
                if letters and all(re.fullmatch(r"[A-Z]", letter) for letter in letters):
                    converted = []
                    for letter in letters:
                        idx = ord(letter) - ord("A")
                        if 0 <= idx < len(opts):
                            converted.append(opts[idx])
                    if len(converted) == len(letters):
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
    parsed_options: list[str] | None = None
    if r.get("options"):
        if isinstance(r["options"], list):
            parsed_options = [_cell_text(item) for item in r["options"] if _cell_text(item)]
        else:
            try:
                parsed = json.loads(_cell_text(r["options"]))
                if isinstance(parsed, list):
                    parsed_options = [_cell_text(item) for item in parsed if _cell_text(item)]
                else:
                    errors.append("非法 options JSON")
            except json.JSONDecodeError:
                errors.append("非法 options JSON")
    elif r.get("option_a"):
        # Import files may provide option_a/option_b/... columns instead of a
        # JSON ``options`` column.  Reuse the same extraction path so the
        # duplicate-option guard cannot be bypassed by that format.
        parsed_options = _get_options(r)
    if parsed_options is not None and r.get("type") in ("single", "multiple"):
        try:
            # Validate the answer against the exact option set as part of the
            # same import-row contract used by manual CRUD.
            r["answer"] = validate_choice_answer(r["type"], parsed_options, r.get("answer"))
        except ChoiceAnswerValidationError as exc:
            errors.append(str(exc))
    elif r.get("type") in ("single", "multiple"):
        try:
            validate_choice_answer(r["type"], parsed_options, r.get("answer"))
        except ChoiceAnswerValidationError as exc:
            errors.append(str(exc))
    # A question has no intrinsic score.  Keep accepting legacy import files
    # with a score column, but ignore that column; scores belong to exams.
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
        expected = normalize_judge(judge_answer)
        if expected is not None and normalize_judge(q.answer) != expected:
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
    _user_id: int = Depends(get_ready_user_id),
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
    # WP-3：无“答案内容”过滤时下推分页，避免每翻一页都拉全表。
    answer_filters = any([single_answer, exclude_all_correct_multi, judge_answer])
    if not answer_filters:
        total = q.count()
        response.headers["X-Total-Count"] = str(total)
        return q.order_by(Question.id).offset(skip).limit(limit).all()
    all_qs = q.all()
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
    _user_id: int = Depends(get_ready_user_id),
):
    q = db.query(Question)
    if types:
        type_list = [t.strip() for t in types.split(",") if t.strip()]
        q = q.filter(Question.type.in_(type_list))
    if bank_id:
        q = q.filter(Question.bank_id == bank_id)
    # WP-3：无“答案内容”过滤时用 SQL 排序+limit，避免拉全表后在 Python 里 shuffle/sort。
    answer_filters = any([single_answer, exclude_all_correct_multi, judge_answer])
    if not answer_filters:
        if order == "random":
            all_qs = q.order_by(func.random()).limit(limit).all()
        else:
            all_qs = q.order_by(Question.id).limit(limit).all()
    else:
        all_qs = q.all()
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
def get_question(question_id: int, db: Session = Depends(get_db), _user_id: int = Depends(get_ready_user_id)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    return q


@router.post("", response_model=QuestionOut, status_code=status.HTTP_201_CREATED)
def create_question(body: QuestionCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    _ensure_bank_exists(db, body.bank_id)
    _validate_option_values(body.type, body.options)
    qdict = body.model_dump()
    _normalize_answer(qdict)
    qdict["answer"] = _validate_and_normalize_answer(qdict["type"], qdict.get("options"), qdict.get("answer"))
    qdict["explanation_origin"] = "human" if str(qdict.get("explanation") or "").strip() else None
    q = Question(**qdict)
    db.add(q)
    db.commit()
    db.refresh(q)
    invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings"))
    return q


@router.put("/{question_id}", response_model=QuestionOut)
def update_question(question_id: int, body: QuestionCreate, db: Session = Depends(get_db), _=Depends(require_admin)):
    _ensure_bank_exists(db, body.bank_id)
    _validate_option_values(body.type, body.options)
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    qdict = body.model_dump()
    _normalize_answer(qdict)
    qdict["answer"] = _validate_and_normalize_answer(qdict["type"], qdict.get("options"), qdict.get("answer"))
    previous_explanation = q.explanation
    for k, v in qdict.items():
        setattr(q, k, v)
    # PUT 是全量提交：只有解析正文真的变了才算「人工改写」。否则（例如只改答案、
    # 解析原样回传）不能把 AI 来源标记误刷成 human。
    if (q.explanation or None) != (previous_explanation or None):
        q.explanation_origin = "human" if str(q.explanation or "").strip() else None
    db.commit()
    db.refresh(q)
    invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings"))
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
    raw = _read_import_bytes(file, "docx")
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
    raw = _read_import_bytes(file, ext)
    sk = max(0, skip_rows)

    if ext == "csv":
        lines = _decode_text(raw).splitlines()
        if sk > 0:
            lines = lines[sk:]
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        headers = reader.fieldnames or []
        rows = []
        for row in reader:
            rows.append(row)
            try:
                validate_row_count(len(rows), settings.UPLOAD_MAX_ROWS)
            except UploadValidationError as exc:
                raise upload_http_exception(exc) from exc
        result = {"headers": headers, "sample": rows[:5], "total": len(rows)}
    elif ext == "xlsx":
        result = _preview_xlsx(raw, sk)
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
                try:
                    validate_row_count(len(rows), settings.UPLOAD_MAX_ROWS)
                except UploadValidationError as exc:
                    raise upload_http_exception(exc) from exc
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
    type: str | None = Form(None),
    tag: str | None = Form(None),
    search: str | None = Form(None),
    db: Session = Depends(get_db),
    _=Depends(require_admin),
):
    """Find and optionally remove duplicate questions (same content) in a bank.

    支持与题目列表一致的 type/tag/search 筛选：仅在筛选结果内去重。
    """
    query = db.query(Question).filter(Question.bank_id == bank_id)
    if type:
        query = query.filter(Question.type == type)
    if tag:
        query = query.filter(Question.tags.cast(JSONB).contains([tag]))
    if search:
        query = query.filter(Question.content.ilike(f"%{search}%"))
    questions = query.order_by(Question.id).all()
    groups: dict[str, list[dict]] = {}
    for q in questions:
        groups.setdefault(q.content, []).append({
            "id": q.id,
            "type": q.type,
            "content": q.content,
            "answer": q.answer,
            "options": q.options or [],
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
    invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings", "users/dashboard"))
    return {"deleted_count": len(deleted), "deleted_ids": deleted}


@router.delete("/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(question_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    db.delete(q)
    db.commit()
    invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings", "users/dashboard"))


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


def _preview_xlsx(raw: bytes, skip_rows: int) -> dict[str, object]:
    """Build a bounded XLSX preview and always close the read-only workbook."""
    wb = None
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True)
        ws = wb.active
        header_row = skip_rows + 1
        headers = [_cell_text(c.value) for c in next(ws.iter_rows(min_row=header_row, max_row=header_row))]
        sample: list[dict[str, object]] = []
        total = 0
        for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
            if all(v is None for v in row):
                break
            total += 1
            validate_row_count(total, settings.UPLOAD_MAX_ROWS)
            if len(sample) < 5:
                sample.append({header: value for header, value in zip(headers, row) if header})
        return {"headers": [header for header in headers if header], "sample": sample, "total": total}
    except UploadValidationError as exc:
        raise upload_http_exception(exc) from exc
    except HTTPException:
        raise
    except Exception as exc:
        invalid = UploadValidationError("INVALID_UPLOAD", "XLSX 文件无法解析")
        raise upload_http_exception(invalid) from exc
    finally:
        if wb is not None:
            wb.close()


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

        explanation_text = _cell_text(r.get("explanation")) or None
        q = Question(
            type=r["type"],
            content=_cell_text(r["content"]),
            options=opts,
            answer=_cell_text(r["answer"]),
            explanation=explanation_text,
            explanation_origin="human" if explanation_text else None,
            tags=tags,
            bank_id=bank_id,
        )
        db.add(q)
        questions.append(q)
    try:
        import logging
        logger = logging.getLogger(__name__)
        logger.info("Importing %d questions into bank_id=%s", len(questions), bank_id)
        db.flush()  # 先 flush 拿到题目 ID
        for q in questions:
            db.refresh(q)
        exam = None
        if exam_name and questions:
            exam = Exam(
                name=exam_name,
                question_ids=[q.id for q in questions],
                question_score_map={str(q.id): 1 for q in questions},
                visibility="official",
                bank_id=bank_id,
            )
            db.add(exam)
        db.commit()  # 题目和组卷在同一个事务中提交
        invalidate_statistics_cache(prefixes=("analysis", "pk/rankings", "exams/rankings"))
    except DataError as e:
        db.rollback()
        diag = getattr(e.orig, 'diag', None)
        col = diag.column_name if diag else '?'
        tb = diag.table_name if diag else '?'
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"数据库写入错误 (表={tb}, 列={col})",
        )

    return {
        "imported": len(questions),
        "skipped": skipped,
        "questions": questions,
        "exam_id": exam.id if exam else None,
    }
