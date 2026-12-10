# -*- coding: utf-8 -*-
"""Pure business rules for the successor. These functions open no live store."""
from __future__ import annotations

from .errors import ValidationError

BLANK_TOKENS = frozenset({"", "NAN", "NONE", "NULL", "NAT"})
ALLOWED_CLASSES = (
    "NURSERY", "LKG", "UKG", "I", "II", "III", "IV", "V",
    "VI", "VII", "VIII", "IX", "X", "XI", "XII",
)
ALLOWED_SUBJECTS = ("ENGLISH", "HINDI", "MATH", "SCIENCE", "SST", "EVS", "GK")
ALLOWED_CONTENT_TYPES = ("worksheet_images", "text_questions", "mixed")
ALLOWED_TEMPLATE_POLICIES = ("separate_master", "reuse_approved")
_PATH_FIELDS = frozenset(
    {"path", "filename", "image_path", "file", "workbook", "database", "template_root", "output"}
)


def is_blank(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, float):
        return value != value
    if isinstance(value, int):
        return False
    if isinstance(value, str):
        return value.strip().upper() in BLANK_TOKENS
    return False


def keep_existing_on_blank(existing: object, incoming: object) -> object:
    """An empty portal submission must not clear a stored value."""
    if is_blank(incoming):
        return existing
    return incoming


def draft_state() -> dict[str, object]:
    return {"status": "DRAFT", "activated": 0}


def school_can_read(record_school: str, session_school: str) -> bool:
    return bool(record_school) and record_school == session_school


def reject_untrusted_paths(payload: dict[str, object]) -> None:
    """Refuse client fields that would choose a file or a database."""
    for key in payload:
        if key.lower() in _PATH_FIELDS:
            raise ValidationError("filesystem paths are not accepted")
