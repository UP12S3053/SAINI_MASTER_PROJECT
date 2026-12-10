# -*- coding: utf-8 -*-
"""Shared checks for a generation request."""
from __future__ import annotations

from ...errors import ValidationError


def synthetic_ids(value: object) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not value or len(value) > 10:
        raise ValidationError("student selection is invalid")
    found: list[str] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, str) or not item.startswith("SYN-"):
            raise ValidationError("invalid field type")
        if item in found:
            raise ValidationError("student identity is ambiguous")
        found.append(item)
    return found


def school_label(value: object) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid field type")
    text = " ".join(value.split())
    if len(text) < 3 or len(text) > 80:
        raise ValidationError("school identity is incomplete")
    return text
