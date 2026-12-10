# -*- coding: utf-8 -*-
"""The wizard selects a subject context. It does not copy question rows."""
from __future__ import annotations

from .errors import ValidationError
from .question_bank import BOARD_ID, class_name, subject_name


def paper_context(enrollment: dict[str, object]) -> dict[str, str]:
    """Map one synthetic enrollment onto the paper setter's board id."""
    if enrollment.get("status") != "DRAFT" or enrollment.get("activated") not in (0, False):
        raise ValidationError("enrollment is not a draft")
    cls = class_name(str(enrollment.get("class_level", "")))
    subject = subject_name(str(enrollment.get("subject", "")))
    if cls != enrollment.get("class_level") or subject != enrollment.get("subject"):
        raise ValidationError("Unsupported subject")
    return {
        "board": str(BOARD_ID),
        "class_level": cls,
        "subject": subject,
        "subject_code": str(enrollment["subject_code"]),
    }
