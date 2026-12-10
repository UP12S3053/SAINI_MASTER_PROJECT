# -*- coding: utf-8 -*-
"""Header-name mapping for the paper-domain school sheet.

This module does not open or write a workbook. Columns are chosen by
header text, never by position.
"""
from __future__ import annotations

from .errors import ValidationError

PAPER_SCHOOL_HEADERS = (
    "School Code",
    "School Name",
    "Mobile",
    "Principal",
    "Board",
    "Email",
    "Address",
    "City",
    "State",
    "Pincode",
)


def header_index(headers: list[object]) -> dict[str, int]:
    """Map the confirmed headers. Reject missing, duplicate, or blank labels."""
    labels: list[str] = []
    for header in headers:
        if not isinstance(header, str) or not header.strip():
            raise ValidationError("paper schema is ambiguous")
        labels.append(header.strip())
    if len(labels) != len(set(labels)):
        raise ValidationError("paper schema is ambiguous")
    missing = [name for name in PAPER_SCHOOL_HEADERS if name not in labels]
    if missing:
        raise ValidationError("paper schema is ambiguous")
    return {name: labels.index(name) for name in labels}


def apply_header_update(
    headers: list[object],
    current: list[object],
    updates: dict[str, str],
) -> list[object]:
    """Return a new row. Unknown columns stay as they were."""
    index = header_index(headers)
    width = len(headers)
    row = list(current[:width]) + [""] * max(0, width - len(current))
    for field, value in updates.items():
        if field not in index:
            raise ValidationError("paper schema is ambiguous")
        if not isinstance(value, str):
            raise ValidationError("invalid field type")
        row[index[field]] = value
    return row
