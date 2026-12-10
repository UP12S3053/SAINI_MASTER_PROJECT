# -*- coding: utf-8 -*-
"""Synthetic student identity. Production UIDs are not allocated."""
from __future__ import annotations

import re

from .errors import ConflictError, ValidationError

_SYNTHETIC = re.compile(r"SYN-[0-9]{6}")
_NAME = re.compile(r"[A-Za-z0-9 .'-]{1,80}")


def normalize_label(value: object, label: str) -> str:
    if isinstance(value, bool) or not isinstance(value, str):
        raise ValidationError("invalid field type")
    text = " ".join(value.split())
    if not text:
        raise ValidationError(label + " is required")
    if not _NAME.fullmatch(text):
        raise ValidationError("invalid field type")
    return text


def optional_label(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, str):
        raise ValidationError("invalid field type")
    text = " ".join(value.split())
    if text and not _NAME.fullmatch(text):
        raise ValidationError("invalid field type")
    return text


def identity_key(school_code: str, student_name: str, father_name: str) -> tuple[str, str, str]:
    return (school_code, student_name.casefold(), father_name.casefold())


def allocate_synthetic_id(sequence: int) -> str:
    if sequence < 1 or sequence > 999999:
        raise ConflictError("synthetic identity space is exhausted")
    text = f"SYN-{sequence:06d}"
    if not _SYNTHETIC.fullmatch(text):
        raise ValidationError("invalid field type")
    return text


def reject_production_uid(payload: dict[str, object]) -> None:
    if "student_unique_id" in payload or "uid" in payload:
        raise ConflictError("uid allocation is blocked")
