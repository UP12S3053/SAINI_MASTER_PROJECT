# -*- coding: utf-8 -*-
"""Synthetic question bank.

The rows below are the existing fixture. They are not copies of live
question-bank rows. Live question identifiers are not allocated here.
"""
from __future__ import annotations

from .contracts import ALLOWED_CLASSES, ALLOWED_SUBJECTS
from .errors import ValidationError

BOARD_ID = 1
BOARD_CODE = "HB"
BOARD_NAME = "Haryana Board"
SYNTHETIC_ID_FLOOR = 100000

_FIXTURE: tuple[dict[str, object], ...] = (
    {"id": 1, "board_id": BOARD_ID, "class_level": "III", "subject": "MATH", "stem": "Synthetic merit two", "merit": 2},
    {"id": 2, "board_id": BOARD_ID, "class_level": "III", "subject": "MATH", "stem": "Synthetic merit five", "merit": 5},
    {"id": 3, "board_id": BOARD_ID, "class_level": "III", "subject": "ENGLISH", "stem": "Synthetic english stem", "merit": 1},
    {"id": 4, "board_id": BOARD_ID, "class_level": "IV", "subject": "MATH", "stem": "Synthetic class four stem", "merit": 0},
    {"id": 5, "board_id": BOARD_ID, "class_level": "III", "subject": "SCIENCE", "stem": "Synthetic science stem", "merit": 4},
)


def board_id(value: str) -> int:
    text = (value or "").strip()
    if text != str(BOARD_ID):
        raise ValidationError(f"Active board not found: {text}")
    return BOARD_ID


def class_name(value: str) -> str:
    cls = (value or "").strip().upper()
    if cls not in ALLOWED_CLASSES:
        raise ValidationError(f"Unsupported class: {cls!r}")
    return cls


def subject_name(value: str) -> str:
    subject = (value or "").strip().upper()
    if subject not in ALLOWED_SUBJECTS:
        raise ValidationError(f"Unsupported subject: {subject!r}")
    return subject


def displayed_difficulty(value: object) -> str:
    """A missing difficulty stays UNKNOWN. No difficulty scale is invented."""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return "UNKNOWN"


def _public(row: dict[str, object]) -> dict[str, object]:
    merit = row.get("merit")
    return {
        "id": int(row["id"]),
        "board_id": int(row["board_id"]),
        "class_level": str(row["class_level"]),
        "subject": str(row["subject"]),
        "stem": str(row["stem"]),
        "merit": merit if isinstance(merit, int) and not isinstance(merit, bool) else None,
        "image": bool(row.get("image", False)),
        "question_type": str(row.get("question_type") or ""),
        "topic": str(row.get("topic") or ""),
        "difficulty": displayed_difficulty(row.get("difficulty")),
        "chapter": "UNKNOWN",
        "bank_marks": row.get("bank_marks"),
        "asset_status": "declared" if row.get("asset_name") else str(row.get("asset_status") or "not_declared"),
        "last_selected_at": row.get("last_selected_at"),
        "synthetic": True,
    }


def _sort_key(item: dict[str, object]) -> tuple[object, ...]:
    last = item.get("last_selected_at")
    present = isinstance(last, str) and bool(last.strip())
    inverted = tuple(-ord(character) for character in str(last)) if present else ()
    merit = item.get("merit")
    if isinstance(merit, int) and not isinstance(merit, bool):
        merit_key: tuple[int, int] = (0, -merit)
    else:
        merit_key = (1, 0)
    return (*merit_key, 0 if present else 1, inverted, int(item["id"]))


class QuestionBank:
    """In-memory questions. Filtering follows the confirmed list route."""

    def __init__(self) -> None:
        self._rows = {int(row["id"]): dict(row) for row in _FIXTURE}

    def list_questions(
        self,
        board: str,
        class_level: str,
        subject: str,
        *,
        question_type: str = "",
        topic: str = "",
        marks: str = "",
        difficulty: str = "",
    ) -> list[dict[str, object]]:
        board_value = board_id(board)
        cls = class_name(class_level)
        sub = subject_name(subject)
        kind = question_type.strip().lower()
        topic_text = topic.strip()
        difficulty_text = difficulty.strip().lower()
        marks_value = _optional_marks(marks)
        rows = []
        for row in self._rows.values():
            if row["board_id"] != board_value or row["class_level"] != cls or row["subject"] != sub:
                continue
            if kind and str(row.get("question_type") or "").lower() != kind:
                continue
            if topic_text and str(row.get("topic") or "") != topic_text:
                continue
            if difficulty_text and displayed_difficulty(row.get("difficulty")).lower() != difficulty_text:
                continue
            if marks_value is not None and row.get("bank_marks") != marks_value:
                continue
            rows.append(_public(row))
        rows.sort(key=_sort_key)
        return rows

    def get(self, question_id: int) -> dict[str, object] | None:
        row = self._rows.get(question_id)
        return None if row is None else _public(row)

    def internal(self, question_id: int) -> dict[str, object] | None:
        row = self._rows.get(question_id)
        return None if row is None else dict(row)

    def add_synthetic(self, row: dict[str, object]) -> None:
        """Register one test question. The id must stay in the synthetic range."""
        try:
            question_id = int(row["id"])
        except (KeyError, TypeError, ValueError):
            raise ValidationError("question identity is not valid") from None
        if isinstance(row.get("id"), bool) or question_id < SYNTHETIC_ID_FLOOR:
            raise ValidationError("question identity is not valid")
        if question_id in self._rows:
            raise ValidationError("question identity is not valid")
        if not isinstance(row.get("stem"), str) or not row["stem"].strip():
            raise ValidationError("question text is missing")
        self._rows[question_id] = dict(row)

    def import_source(self, records: object, evidence: str) -> list[dict[str, object]]:
        """Insert one validated export. A duplicate or bad record inserts nothing."""
        from .question_bank_adapter import adapt_records

        adapted = adapt_records(records, evidence)
        if any(int(row["id"]) in self._rows for row in adapted):
            raise ValidationError("question identity is duplicated")
        for row in adapted:
            self._rows[int(row["id"])] = row
        return [_public(row) for row in adapted]

    def import_prepared(self, rows: list[dict[str, object]]) -> None:
        """Insert adapted rows or leave the bank untouched."""
        if not isinstance(rows, list):
            raise ValidationError("question record is not valid")
        staged = dict(self._rows)
        for row in rows:
            if not isinstance(row, dict) or isinstance(row.get("id"), bool):
                raise ValidationError("question identity is not valid")
            try:
                question_id = int(row["id"])
            except (KeyError, TypeError, ValueError):
                raise ValidationError("question identity is not valid") from None
            if question_id in staged:
                raise ValidationError("question identity is duplicated")
            staged[question_id] = dict(row)
        self._rows = staged

    def replace_with_catalog(self, records: object, evidence: str) -> None:
        """Replace the fixture rows with one validated catalog. A bad catalog changes nothing."""
        from .question_bank_adapter import adapt_records

        adapted = adapt_records(records, evidence)
        self._rows = {int(row["id"]): row for row in adapted}

    def snapshot(self) -> list[dict[str, object]]:
        return [dict(row) for row in self._rows.values()]


def _optional_marks(value: str) -> int | None:
    text = (value or "").strip()
    if not text:
        return None
    if isinstance(value, bool):
        raise ValidationError("Question selection or marks are invalid.")
    try:
        marks = int(text)
    except (TypeError, ValueError):
        raise ValidationError("Question selection or marks are invalid.") from None
    if marks < 0 or marks > 20:
        raise ValidationError("Question selection or marks are invalid.")
    return marks
