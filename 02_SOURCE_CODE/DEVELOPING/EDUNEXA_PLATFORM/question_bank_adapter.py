# -*- coding: utf-8 -*-
"""Accept a caller-supplied question export.

The live question bank is not opened. Missing difficulty and chapter stay
UNKNOWN. A stored image path is kept as metadata and is not matched to an
unrelated file.
"""
from __future__ import annotations

from pathlib import Path

from .contracts import ALLOWED_CLASSES, ALLOWED_SUBJECTS
from .errors import ValidationError
from .question_bank import BOARD_ID

_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg"}
_ALLOWED_KEYS = {
    "id",
    "board",
    "board_id",
    "class",
    "class_level",
    "subject",
    "topic",
    "question_type",
    "type",
    "stem",
    "text",
    "marks",
    "bank_marks",
    "difficulty",
    "chapter",
    "options",
    "answer_key",
    "image_path",
    "asset_name",
    "merit",
    "last_selected_at",
}


def live_source_block() -> dict[str, str]:
    return {
        "status": "BLOCKED",
        "reason": "the live question bank was not opened",
        "required_evidence": (
            "a caller-supplied export of question id, board, class, subject, "
            "topic, type, text, marks, and stored image path"
        ),
    }


def school_scope_block() -> dict[str, str]:
    return {
        "status": "BLOCKED",
        "reason": "a teacher session has no school identity, so a request school code is not authorization",
    }


def adapt_records(records: object, evidence: str) -> list[dict[str, object]]:
    """Validate one export. A bad record rejects the whole export."""
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValidationError("question source evidence is missing")
    if not isinstance(records, list) or not records:
        raise ValidationError("question source is empty")
    seen: set[int] = set()
    adapted: list[dict[str, object]] = []
    for record in records:
        row = _one(record, evidence.strip())
        question_id = int(row["id"])
        if question_id in seen:
            raise ValidationError("question identity is duplicated")
        seen.add(question_id)
        adapted.append(row)
    return adapted


def _one(record: object, evidence: str) -> dict[str, object]:
    if not isinstance(record, dict):
        raise ValidationError("question record is not valid")
    unknown = set(record) - _ALLOWED_KEYS
    if unknown:
        raise ValidationError("question record is not valid")
    if "chapter" in record and not _blank(record.get("chapter")):
        raise ValidationError("chapter is not a confirmed field")
    question_id = _identity(record.get("id"))
    board = _board(record)
    class_level = _choice(record, "class_level", "class", ALLOWED_CLASSES, "Unsupported class")
    subject = _choice(record, "subject", "subject", ALLOWED_SUBJECTS, "Unsupported subject")
    stem = _paired_text(record, "stem", "text")
    if not stem:
        raise ValidationError("question text is missing")
    kind = _paired_text(record, "question_type", "type")
    topic = record.get("topic", "")
    if topic is None:
        topic = ""
    if not isinstance(topic, str):
        raise ValidationError("question record is not valid")
    row: dict[str, object] = {
        "id": question_id,
        "board_id": board,
        "class_level": class_level,
        "subject": subject,
        "stem": stem,
        "question_type": kind,
        "topic": topic.strip(),
        "difficulty": _difficulty(record.get("difficulty")),
        "chapter": "UNKNOWN",
        "bank_marks": _marks(record),
        "asset_name": _image_path(record),
        "merit": _merit(record.get("merit")),
        "image": False,
        "synthetic": True,
        "source_evidence": evidence,
    }
    if row["asset_name"]:
        row["image"] = True
    options = record.get("options")
    if options is not None:
        row["options"] = _options(options)
    answer = record.get("answer_key")
    if isinstance(answer, str) and answer.strip():
        row["answer_key"] = answer.strip()
    seen = record.get("last_selected_at")
    if isinstance(seen, str) and seen.strip():
        row["last_selected_at"] = seen.strip()
    return row


def _identity(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValidationError("question identity is not valid")
    return value


def _board(record: dict[str, object]) -> int:
    present = [key for key in ("board", "board_id") if key in record]
    if not present:
        raise ValidationError("question board is not confirmed")
    values = []
    for key in present:
        value = record[key]
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValidationError("question board is not confirmed")
        text = str(value).strip()
        if text != str(BOARD_ID):
            raise ValidationError("question board is not confirmed")
        values.append(BOARD_ID)
    if len(set(values)) != 1:
        raise ValidationError("question board is not confirmed")
    return BOARD_ID


def _choice(record: dict[str, object], primary: str, alias: str, allowed: tuple[str, ...], message: str) -> str:
    keys = []
    for key in (primary, alias):
        if key in record and key not in keys:
            keys.append(key)
    if not keys:
        raise ValidationError(message)
    chosen = ""
    for key in keys:
        value = record[key]
        if not isinstance(value, str):
            raise ValidationError(message)
        text = value.strip().upper()
        if text not in allowed:
            raise ValidationError(f"{message}: {text!r}")
        if chosen and chosen != text:
            raise ValidationError(message)
        chosen = text
    return chosen


def _paired_text(record: dict[str, object], primary: str, alias: str) -> str:
    values = []
    for key in (primary, alias):
        if key not in record:
            continue
        value = record[key]
        if value is None:
            values.append("")
            continue
        if not isinstance(value, str):
            raise ValidationError("question record is not valid")
        values.append(value.strip())
    if len(values) == 2 and values[0] != values[1]:
        raise ValidationError("question record is not valid")
    return values[0] if values else ""


def _marks(record: dict[str, object]) -> int | None:
    present = [key for key in ("marks", "bank_marks") if key in record]
    if not present:
        return None
    parsed: list[int | None] = []
    for key in present:
        value = record[key]
        if _blank(value):
            parsed.append(None)
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > 20:
            raise ValidationError("question marks are not valid")
        parsed.append(value)
    if any(item != parsed[0] for item in parsed):
        raise ValidationError("question marks are not valid")
    return parsed[0]


def _difficulty(value: object) -> str:
    if _blank(value):
        return "UNKNOWN"
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("question record is not valid")
    return value.strip()


def _merit(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError("question record is not valid")
    return value


def _options(value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValidationError("question options are not valid")
    options = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValidationError("question options are not valid")
        options.append(item.strip())
    return options


def _image_path(record: dict[str, object]) -> str:
    values = []
    for key in ("image_path", "asset_name"):
        if key not in record:
            continue
        value = record[key]
        if _blank(value):
            values.append("")
            continue
        if not isinstance(value, str):
            raise ValidationError("asset path is not valid")
        raw = Path(value)
        if raw.is_absolute() or ".." in raw.parts or raw.drive or not raw.suffix:
            raise ValidationError("asset path is not valid")
        if raw.suffix.lower() not in _IMAGE_SUFFIXES:
            raise ValidationError("asset format is not supported")
        values.append(value)
    if len(values) == 2 and values[0] != values[1]:
        raise ValidationError("asset path is not valid")
    return values[0] if values else ""


def _blank(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().upper() in {"", "NAN", "NONE", "NULL", "NAT"}
    return False
