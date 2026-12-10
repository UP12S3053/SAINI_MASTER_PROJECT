# -*- coding: utf-8 -*-
"""Synthetic subject catalog.

The class and subject lists are the wizard's confirmed allow-lists.
The live board table is not loaded.
"""
from __future__ import annotations

from .contracts import (
    ALLOWED_CLASSES,
    ALLOWED_CONTENT_TYPES,
    ALLOWED_SUBJECTS,
    ALLOWED_TEMPLATE_POLICIES,
)
from .question_bank import BOARD_CODE, BOARD_ID, BOARD_NAME

SYNTHETIC_BOARD = {
    "id": BOARD_ID,
    "code": BOARD_CODE,
    "name": BOARD_NAME,
    "active": 1,
    "synthetic": True,
}


def catalog() -> dict[str, object]:
    return {
        "synthetic": True,
        "boards": [dict(SYNTHETIC_BOARD)],
        "classes": list(ALLOWED_CLASSES),
        "subjects": list(ALLOWED_SUBJECTS),
        "content_types": list(ALLOWED_CONTENT_TYPES),
        "template_policies": list(ALLOWED_TEMPLATE_POLICIES),
        "live_catalog": False,
    }
