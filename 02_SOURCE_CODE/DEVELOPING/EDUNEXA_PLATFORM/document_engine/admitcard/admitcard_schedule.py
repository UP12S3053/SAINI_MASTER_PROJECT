# -*- coding: utf-8 -*-
"""Validate an examination schedule supplied by the caller."""
from __future__ import annotations

from datetime import date, datetime

from ...errors import ValidationError

_TIME = set("0123456789:-")


def examination(payload: dict[str, object]) -> dict[str, object]:
    title = _label(payload.get("examination_title"), "examination title is required")
    session = _label(payload.get("academic_session"), "academic session is required")
    center = _label(payload.get("exam_center"), "exam center is required")
    instructions = payload.get("instructions")
    if not isinstance(instructions, list) or not instructions:
        raise ValidationError("instructions are required")
    clean_instructions = [_label(item, "instructions are required") for item in instructions]
    subjects = payload.get("schedule")
    if not isinstance(subjects, list) or not subjects:
        raise ValidationError("schedule is required")
    seen: set[str] = set()
    slots: set[tuple[str, str]] = set()
    rows: list[dict[str, str]] = []
    for item in subjects:
        if not isinstance(item, dict):
            raise ValidationError("invalid field type")
        subject = _label(item.get("subject"), "schedule is required")
        exam_date = _date(item.get("date"))
        exam_time = _span(item.get("time"))
        key = subject.casefold()
        slot = (exam_date, exam_time)
        if key in seen or slot in slots:
            raise ValidationError("duplicate schedule")
        seen.add(key)
        slots.add(slot)
        rows.append({"subject": subject, "date": exam_date, "time": exam_time})
    return {
        "examination_title": title,
        "academic_session": session,
        "exam_center": center,
        "instructions": clean_instructions,
        "schedule": rows,
    }


def _label(value: object, message: str) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid field type")
    text = " ".join(value.split())
    if not text or len(text) > 80 or ".." in text or "/" in text or "\\" in text:
        raise ValidationError(message)
    return text


def _date(value: object) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid field type")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError("exam date is invalid") from exc
    if parsed.isoformat() != value:
        raise ValidationError("exam date is invalid")
    return value


def _span(value: object) -> str:
    if not isinstance(value, str) or len(value) != 11 or any(char not in _TIME for char in value):
        raise ValidationError("exam time is invalid")
    start, _, end = value.partition("-")
    if not _clock(start) or not _clock(end) or start >= end:
        raise ValidationError("exam time is invalid")
    return value


def _clock(value: str) -> bool:
    try:
        parsed = datetime.strptime(value, "%H:%M")
    except ValueError:
        return False
    return parsed.strftime("%H:%M") == value
