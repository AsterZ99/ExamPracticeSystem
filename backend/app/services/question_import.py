"""题目导入/校验的纯业务规则（从 `api.v1.questions` 拆出）。

文件解析（CSV/TXT/XLSX）、字段归一化、行级校验、答案选项校验与
XLSX 预览都在这里；路由层只负责上传、鉴权与响应。
"""

from __future__ import annotations

import csv
import io
import json
import re

import openpyxl
from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.question import Question
from app.models.question_bank import QuestionBank
from app.services.answers import (
    ChoiceAnswerValidationError,
    normalize_judge,
    validate_choice_answer,
    validate_choice_options,
)
from app.services.upload_limits import (
    UploadValidationError,
    read_limited,
    upload_http_exception,
    validate_row_count,
    validate_zip_archive,
)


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
