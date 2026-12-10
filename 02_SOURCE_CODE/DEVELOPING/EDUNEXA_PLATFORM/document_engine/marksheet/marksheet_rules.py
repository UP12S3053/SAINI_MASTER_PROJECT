# -*- coding: utf-8 -*-
"""Synthetic mark totals. Official grades and divisions are not declared."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from ...errors import ValidationError

RULE_VERSION = "SYNTHETIC-MARKS-1"
_STATUSES = {"PRESENT", "ABSENT", "EXEMPT"}


def calculate(subjects: object) -> dict[str, object]:
    if not isinstance(subjects, list) or not subjects:
        raise ValidationError("marks are required")
    seen: set[str] = set()
    obtained = 0
    maximum = 0
    incomplete = False
    missing_minimum = False
    below = False
    rows: list[dict[str, object]] = []
    for item in subjects:
        row = _subject(item)
        key = str(row["subject"]).casefold()
        if key in seen:
            raise ValidationError("duplicate subject")
        seen.add(key)
        status = str(row["status"])
        if status == "ABSENT":
            incomplete = True
        elif status == "PRESENT":
            if row["minimum"] is None:
                missing_minimum = True
            elif int(row["obtained"]) < int(row["minimum"]):
                below = True
            obtained += int(row["obtained"])
            maximum += int(row["maximum"])
        rows.append(row)
    if maximum == 0:
        raise ValidationError("total maximum is zero")
    if incomplete:
        result = "incomplete"
    elif missing_minimum:
        result = "not_declared"
    elif below:
        result = "below_minimum"
    else:
        result = "pass"
    percent = (Decimal(obtained) * Decimal(100) / Decimal(maximum)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "rule_version": RULE_VERSION,
        "rows": rows,
        "obtained": obtained,
        "maximum": maximum,
        "percentage": format(percent, "f"),
        "result": result,
        "grade": "unresolved",
        "division": "unresolved",
        "synthetic": True,
    }


def _subject(item: object) -> dict[str, object]:
    if not isinstance(item, dict):
        raise ValidationError("invalid field type")
    subject = item.get("subject")
    status = item.get("status")
    maximum = item.get("maximum")
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 40:
        raise ValidationError("invalid field type")
    if status not in _STATUSES:
        raise ValidationError("invalid field type")
    if status != "EXEMPT" and (isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 1):
        raise ValidationError("impossible marks")
    obtained = item.get("obtained", None)
    minimum = item.get("minimum", None)
    if status == "PRESENT":
        if isinstance(obtained, bool) or not isinstance(obtained, int) or obtained < 0 or obtained > maximum:
            raise ValidationError("impossible marks")
        if minimum is not None and (isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 0 or minimum > maximum):
            raise ValidationError("impossible marks")
    else:
        if obtained not in (None, ""):
            raise ValidationError("absent mark must stay empty")
        obtained = None
        minimum = None
    return {
        "subject": " ".join(subject.split()),
        "status": status,
        "obtained": obtained,
        "maximum": maximum,
        "minimum": minimum,
    }
