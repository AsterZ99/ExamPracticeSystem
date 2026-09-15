"""Read-only question answer/option integrity checks.

The audit is shared by the administrator script and backend tests so neither
needs to import a repository-level ``scripts`` package.  This module never
writes to the database or mutates the supplied question object.
"""

from __future__ import annotations

from typing import Any


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _normalised_options(options: Any) -> list[str]:
    if not isinstance(options, list):
        return []
    return [_text(option) for option in options if _text(option)]


def audit_question(question: Any) -> dict[str, Any] | None:
    """Return one issue record, or ``None`` when the question is consistent."""

    options = _normalised_options(question.options)
    issues: list[str] = []
    warnings: list[str] = []

    if question.type in {"single", "multiple"}:
        # Keep the audit contract in lockstep with write-time validation.  It
        # deliberately does not rewrite rows, and reports each malformed
        # answer/options pair for an administrator to review.
        from app.services.answers import ChoiceAnswerValidationError, validate_choice_answer

        try:
            validate_choice_answer(question.type, question.options, question.answer)
        except ChoiceAnswerValidationError as exc:
            # Keep the audit wording stable for existing reports/automation;
            # the API exposes the more specific validation message.
            issues.append("正确答案不属于 options" if exc.code == "INVALID_CHOICE_ANSWER" else str(exc))
        if any("," in item or "，" in item for item in options):
            # Commas are safe for structured JSON answers but worth surfacing
            # as a migration warning for legacy clients that split strings.
            warnings.append("选项文本含逗号，旧客户端需使用结构化多选答案")

    if not issues and not warnings:
        return None
    return {
        "question_id": question.id,
        "bank_id": question.bank_id,
        "type": question.type,
        "issues": issues,
        "warnings": warnings,
    }
