# -*- coding: utf-8 -*-
"""Paper selection and structure checks.

Messages that already have a legacy wording are kept. An invalid question
is reported and left in place. Selected marks are not rewritten.
"""
from __future__ import annotations

import re

from .errors import ValidationError
from .paper_assets import classify_asset
from .question_bank import QuestionBank, board_id, class_name, subject_name

MAX_QUESTIONS = 20
CONFIRMED_TIME = "1 Hour"


class PaperValidationError(ValidationError):
    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


def school_code(value: str) -> str:
    code = (value or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{3,12}", code):
        raise PaperValidationError(
            "School code must be 3 to 12 letters or digits",
            "invalid_school_code",
        )
    return code


def coerce_question_ids(value: object) -> list[dict[str, int]]:
    if _ids_blank(value):
        return []
    if isinstance(value, str):
        value = [part for part in value.split(",") if part.strip()]
    if not isinstance(value, list):
        raise PaperValidationError(
            "Question selection or marks are invalid.",
            "invalid_selection",
        )
    selected: list[dict[str, int]] = []
    for item in value:
        try:
            if isinstance(item, dict):
                raw_id = item["id"]
                raw_marks = item.get("marks", 1)
            else:
                raw_id = item
                raw_marks = 1
            if isinstance(raw_id, bool) or isinstance(raw_marks, bool):
                raise ValueError
            qid = int(raw_id)
            marks = int(raw_marks)
            if qid <= 0 or marks < 0 or marks > 20:
                raise ValueError
        except (TypeError, ValueError, KeyError):
            raise PaperValidationError(
                "Question selection or marks are invalid.",
                "invalid_selection",
            ) from None
        selected.append({"id": qid, "marks": marks})
    return selected


def select_questions(
    bank: QuestionBank,
    selected: list[dict[str, int]],
    board: str,
    class_level: str,
    subject: str,
    *,
    allow_empty: bool,
    asset_root: str | None = None,
) -> list[dict[str, object]]:
    ids = [item["id"] for item in selected]
    if not ids:
        if allow_empty:
            return []
        raise PaperValidationError("Please select at least one question.", "empty_selection")
    if len(ids) > MAX_QUESTIONS:
        raise PaperValidationError("Maximum 20 questions can be selected.", "question_limit")
    if len(ids) != len(set(ids)):
        raise PaperValidationError(
            "The same question cannot be selected more than once.",
            "duplicate_question",
        )
    board_value = board_id(board)
    cls = class_name(class_level)
    sub = subject_name(subject)
    chosen: list[dict[str, object]] = []
    for item in selected:
        row = bank.internal(item["id"])
        if (
            row is None
            or row["board_id"] != board_value
            or row["class_level"] != cls
            or row["subject"] != sub
        ):
            raise PaperValidationError(
                "One or more selected questions do not belong to the chosen board, class, and subject.",
                "wrong_scope",
            )
        stem = row.get("stem")
        if not isinstance(stem, str) or not stem.strip():
            raise PaperValidationError("question text is missing", "missing_text")
        merit = row.get("merit")
        asset_status = classify_asset(row, asset_root)
        if asset_status == "unsupported":
            raise PaperValidationError("asset format is not supported", "unsupported_asset")
        public = {
            "id": int(row["id"]),
            "board_id": int(row["board_id"]),
            "class_level": str(row["class_level"]),
            "subject": str(row["subject"]),
            "stem": stem,
            "merit": merit if isinstance(merit, int) and not isinstance(merit, bool) else None,
            "image": asset_status == "resolved",
            "marks": item["marks"],
            "question_type": str(row.get("question_type") or ""),
            "asset_status": asset_status,
            "asset_name": row.get("asset_name") if isinstance(row.get("asset_name"), str) else "",
        }
        options = row.get("options")
        if isinstance(options, list) and options:
            if any(not isinstance(option, str) or not option.strip() for option in options):
                raise PaperValidationError("question text is missing", "missing_text")
            public["options"] = [option.strip() for option in options]
        chosen.append(public)
    return chosen


def organize_sections(
    questions: list[dict[str, object]],
    sections: object,
) -> list[dict[str, object]]:
    """Group the current selection. None keeps one untitled group in the same order."""
    if sections is None:
        return [{"name": "", "question_ids": [int(item["id"]) for item in questions]}]
    if not isinstance(sections, list) or not sections:
        raise PaperValidationError("section structure is invalid", "invalid_section")
    expected = [int(item["id"]) for item in questions]
    seen: list[int] = []
    grouped: list[dict[str, object]] = []
    for section in sections:
        if not isinstance(section, dict):
            raise PaperValidationError("section structure is invalid", "invalid_section")
        name = section.get("name")
        raw_ids = section.get("question_ids")
        if not isinstance(name, str) or not name.strip():
            raise PaperValidationError("section structure is invalid", "invalid_section")
        if not isinstance(raw_ids, list) or not raw_ids:
            raise PaperValidationError("section structure is invalid", "invalid_section")
        ids: list[int] = []
        for raw in raw_ids:
            if isinstance(raw, bool):
                raise PaperValidationError("section structure is invalid", "invalid_section")
            try:
                qid = int(raw)
            except (TypeError, ValueError):
                raise PaperValidationError("section structure is invalid", "invalid_section") from None
            ids.append(qid)
        if len(ids) != len(set(ids)):
            raise PaperValidationError("section structure is invalid", "invalid_section")
        seen.extend(ids)
        grouped.append({"name": name.strip(), "question_ids": ids})
    if len(seen) != len(set(seen)) or set(seen) != set(expected):
        raise PaperValidationError("section structure is invalid", "invalid_section")
    return grouped


def ordered_questions(
    questions: list[dict[str, object]],
    sections: list[dict[str, object]],
) -> list[dict[str, object]]:
    by_id = {int(item["id"]): item for item in questions}
    ordered: list[dict[str, object]] = []
    for section in sections:
        for qid in section["question_ids"]:
            ordered.append(by_id[int(qid)])
    return ordered


def issue_list(questions: list[dict[str, object]]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    for item in questions:
        if not str(item.get("stem") or "").strip():
            issues.append({"code": "missing_text", "message": "question text is missing"})
        if item.get("asset_status") == "unresolved":
            issues.append({"code": "unresolved_asset", "message": "question image is unresolved"})
        if item.get("asset_status") == "unsupported":
            issues.append({"code": "unsupported_asset", "message": "asset format is not supported"})
    return issues


def preview_state(questions: list[dict[str, object]], document: object) -> str:
    if document:
        return "GENERATED"
    if issue_list(questions):
        return "VALIDATION_FAILED"
    return "READY_FOR_GENERATION"


def confirmed_time(value: object) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        return CONFIRMED_TIME
    if value != CONFIRMED_TIME:
        raise PaperValidationError("time is not a confirmed value", "unconfirmed_time")
    return CONFIRMED_TIME


def _ids_blank(value: object) -> bool:
    if isinstance(value, list):
        return all(_ids_blank(item) for item in value)
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().upper() in {"", "NAN", "NONE", "NULL", "NAT"}
    return False
