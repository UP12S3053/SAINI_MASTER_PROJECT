# -*- coding: utf-8 -*-
"""Enrollment checks taken from the legacy wizard. No database is opened."""
from __future__ import annotations

import re

from .contracts import (
    ALLOWED_CONTENT_TYPES,
    ALLOWED_TEMPLATE_POLICIES,
    is_blank,
)
from .errors import ConflictError, ValidationError
from .question_bank import BOARD_CODE, class_name, subject_name

_FROZEN = frozenset({"status", "activated", "password", "password_hash"})
_EDITABLE = frozenset({"board_code", "class_level", "subject", "content_type", "template_policy"})


def normalize_new(payload: dict[str, object]) -> dict[str, str]:
    if _FROZEN.intersection(payload):
        raise ValidationError("field cannot be changed")
    _reject_bool(payload)
    board_code = str(payload.get("board_code", "")).strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{2,16}", board_code):
        raise ValidationError("Invalid board code")
    if board_code != BOARD_CODE:
        raise ValidationError(f"Active board not found: {board_code}")
    cls = class_name(str(payload.get("class_level", "")))
    subject = subject_name(str(payload.get("subject", "")))
    content_type = str(payload.get("content_type", "worksheet_images"))
    template_policy = str(payload.get("template_policy", "separate_master"))
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise ValidationError("Unsupported content type")
    if template_policy not in ALLOWED_TEMPLATE_POLICIES:
        raise ValidationError("Unsupported template policy")
    return {
        "board_code": board_code,
        "class_level": cls,
        "subject": subject,
        "subject_code": f"{cls}-{subject}",
        "content_type": content_type,
        "template_policy": template_policy,
    }


def changes_for_edit(current: dict[str, object], payload: dict[str, object]) -> dict[str, str]:
    """Blank values stay. A different non-empty value is refused."""
    if _FROZEN.intersection(payload):
        raise ValidationError("field cannot be changed")
    _reject_bool(payload)
    unknown = set(payload) - _EDITABLE - {"csrf_token"}
    if unknown:
        raise ValidationError("invalid payload")
    changes: dict[str, str] = {}
    for key in _EDITABLE:
        if key not in payload or is_blank(payload.get(key)):
            continue
        incoming = str(payload.get(key)).strip()
        if key in {"board_code", "class_level", "subject"}:
            incoming = incoming.upper()
        if incoming != str(current[key]):
            raise ConflictError("field is protected")
    return changes


def _reject_bool(payload: dict[str, object]) -> None:
    for key in ("board_code", "class_level", "subject", "content_type", "template_policy"):
        if isinstance(payload.get(key), bool):
            raise ValidationError("invalid field type")
