# -*- coding: utf-8 -*-
"""Verified projection reads for new code.

Live Mode E still reads Google Drive first and still uses its existing
non-empty-file fallback. This module is the development boundary: a projection
is readable only when its sidecar says complete and the hash matches.
"""
from __future__ import annotations

import json
from pathlib import Path

from .safety import ValidationError, layout, school_code, sha256_file

ID_CARD_SOURCE = "student_workbook_only"


def mode_e_development_fallback(root: Path, code: str) -> bytes:
    """Return one complete projection. Incomplete or stale files fail closed."""
    paths = layout(root)
    checked = school_code(code)
    destination = paths["PROCESSED"] / f"{checked}.csv"
    sidecar = destination.with_name(destination.name + ".meta.json")
    if not destination.is_file() or not sidecar.is_file():
        raise ValidationError("projection is not a verified snapshot")
    try:
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError("projection sidecar is unreadable") from exc
    if meta.get("status") != "complete" or meta.get("headers_ok") is not True:
        raise ValidationError("projection is not a verified snapshot")
    digest = sha256_file(destination)
    if meta.get("sha256") != digest or meta.get("school_code") != checked:
        raise ValidationError("projection sidecar does not match the file")
    return destination.read_bytes()
