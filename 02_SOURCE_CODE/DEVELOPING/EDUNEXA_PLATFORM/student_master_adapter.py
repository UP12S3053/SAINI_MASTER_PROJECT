# -*- coding: utf-8 -*-
"""Boundary in front of the unwired workbook writer.

This module does not open a workbook and does not call the writer.
"""
from __future__ import annotations

from .errors import ConflictError


def writer_status() -> dict[str, object]:
    return {
        "connected": False,
        "live_workbook": False,
        "uid_allocation": "blocked",
        "blank_fill": True,
        "row_insert": False,
        "signature_change": False,
        "synthetic": True,
    }


def refuse_live_write(payload: dict[str, object]) -> None:
    for key in payload:
        if key.lower() in {"workbook", "path", "filename", "database"}:
            raise ConflictError("writer is not connected")
    raise ConflictError("writer is not connected")
