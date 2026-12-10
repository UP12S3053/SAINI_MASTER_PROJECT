# -*- coding: utf-8 -*-
"""Field permissions for one synthetic student.

Ordinary enrollment may fill a blank field. It must not replace a stored value.
"""
from __future__ import annotations

from .contracts import is_blank
from .errors import ConflictError, ValidationError

FILLABLE = (
    "student_name",
    "father_name",
    "class",
    "mob_number",
    "address",
    "roll_number",
    "STUDENT_PHOTO_PATH",
    "GOOGLE_FILE_ID",
)
IMMUTABLE = ("school_code", "synthetic_id")
_TOKEN = ("STUDENT_PHOTO_PATH", "GOOGLE_FILE_ID")
CONSUMERS = {
    "id_card": ("synthetic_id", "school_code", "class", "photo_status"),
    "marksheet": ("synthetic_id", "school_code", "class"),
    "admit_card": ("synthetic_id", "school_code", "class", "student_name"),
}
SOURCE_FIELDS = {
    "id_card": ("synthetic_id", "school_code", "class", "student_name", "roll_number"),
    "marksheet": ("synthetic_id", "school_code", "class", "student_name"),
    "admit_card": ("synthetic_id", "school_code", "class", "student_name", "roll_number"),
}


def plan_fill(current: dict[str, str], updates: dict[str, object]) -> dict[str, str]:
    """Return fills. A conflicting non-empty value rejects the whole update."""
    if "school_code" in updates and not is_blank(updates.get("school_code")):
        raise ConflictError("school code cannot be changed")
    if "synthetic_id" in updates or "student_unique_id" in updates or "uid" in updates:
        raise ConflictError("uid cannot be changed")
    changes: dict[str, str] = {}
    for key, value in updates.items():
        if key in {"csrf_token", "fingerprint"}:
            continue
        if key not in FILLABLE:
            raise ValidationError("column is not allowed")
        if isinstance(value, bool) or not isinstance(value, str):
            raise ValidationError("invalid field type")
        text = " ".join(value.split())
        if is_blank(text):
            continue
        if _unsafe(text) or (key in _TOKEN and not _safe_token(text)):
            raise ValidationError("filesystem paths are not accepted")
        if len(text) > 120:
            raise ValidationError("invalid field type")
        stored = current.get(key, "")
        if stored and stored != text:
            raise ConflictError("field is protected")
        if not stored:
            changes[key] = text
    return changes


def consumer_view(record: dict[str, object], consumer: str) -> dict[str, object]:
    if consumer not in CONSUMERS:
        raise ValidationError("document consumer is not confirmed")
    if record.get("status") != "ACTIVE":
        raise ConflictError("draft record is not available")
    allowed = CONSUMERS[consumer]
    view = {key: record[key] for key in allowed if key in record}
    if "photo_status" in allowed:
        view["photo_status"] = "declared" if record.get("STUDENT_PHOTO_PATH") else "not_declared"
    view["consumer"] = consumer
    view["synthetic"] = True
    return view


def document_source_view(record: dict[str, object], document_type: str) -> dict[str, object]:
    """Copy the fields one document may read. The stored record is not changed."""
    if document_type not in SOURCE_FIELDS:
        raise ValidationError("document type is not confirmed")
    if record.get("status") != "ACTIVE":
        raise ConflictError("draft record is not available")
    view = {key: record[key] for key in SOURCE_FIELDS[document_type]}
    token = str(record.get("STUDENT_PHOTO_PATH") or "")
    view["photo_status"] = "declared" if token else "not_declared"
    view["photo_token"] = token if document_type in {"id_card", "admit_card"} else ""
    view["fingerprint"] = record["fingerprint"]
    view["document_type"] = document_type
    view["synthetic"] = True
    return view


def _unsafe(value: str) -> bool:
    if ".." in value or "\\" in value or "/" in value or "://" in value.lower():
        return True
    return len(value) >= 2 and value[1] == ":"


def _safe_token(value: str) -> bool:
    return value.replace(".", "").replace("_", "").replace("-", "").isalnum()
