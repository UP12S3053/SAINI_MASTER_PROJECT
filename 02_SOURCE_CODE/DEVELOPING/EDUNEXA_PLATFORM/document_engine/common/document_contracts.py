# -*- coding: utf-8 -*-
"""Versioned templates owned by this project. Callers cannot choose a path."""
from __future__ import annotations

import json
from pathlib import Path

from ...errors import ValidationError

_ROOT = Path(__file__).resolve().parents[1] / "templates"
_FILES = {
    "idcard-legacy-85x55": _ROOT / "idcard" / "legacy-85x55.json",
    "idcard-cr80-54x86": _ROOT / "idcard" / "cr80-54x86.json",
    "marksheet-synthetic-a4": _ROOT / "marksheet" / "synthetic-a4.json",
    "admitcard-synthetic-a4": _ROOT / "admitcard" / "synthetic-a4.json",
}
NAVY = (23, 54, 93)
GOLD = (196, 163, 90)
CYAN = (42, 167, 184)
WHITE = (255, 255, 255)
POINTS_PER_MM = 72 / 25.4


def pixels(mm: float, dpi: int = 300) -> int:
    return int(round(mm * dpi / 25.4))


def points(mm: float) -> float:
    return mm * POINTS_PER_MM


def load_template(template_id: object) -> dict[str, object]:
    if not isinstance(template_id, str) or template_id not in _FILES:
        raise ValidationError("template was not found")
    path = _FILES[template_id]
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("template_id") != template_id or not isinstance(payload.get("version"), int):
        raise ValidationError("template is invalid")
    return payload


def list_templates() -> list[dict[str, object]]:
    listed = []
    for template_id in _FILES:
        item = load_template(template_id)
        listed.append(
            {
                "template_id": item["template_id"],
                "document_type": item["document_type"],
                "version": item["version"],
                "synthetic": True,
            }
        )
    return listed


def reject_student_overrides(payload: dict[str, object]) -> None:
    blocked = {
        "address",
        "mob_number",
        "father_name",
        "student_unique_id",
        "uid",
        "photo_path",
        "template_path",
        "output",
        "fields",
    }
    for key in payload:
        if key.lower() in blocked:
            raise ValidationError("column is not allowed")
