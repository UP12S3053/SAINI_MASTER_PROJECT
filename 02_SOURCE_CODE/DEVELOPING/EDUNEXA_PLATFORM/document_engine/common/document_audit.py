# -*- coding: utf-8 -*-
"""Generation attempts. Student names and file paths are not stored."""
from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock


class GenerationLog:
    def __init__(self) -> None:
        self._lock = Lock()
        self._rows: list[dict[str, object]] = []

    def add(self, event: dict[str, object]) -> dict[str, object]:
        with self._lock:
            self._rows.append(event)
            return event

    def visible(self, school_code: str) -> list[dict[str, object]]:
        with self._lock:
            if not school_code:
                return list(self._rows)
            return [row for row in self._rows if row["school_code"] == school_code]

    def allows(self, name: str, school_code: str) -> bool:
        with self._lock:
            for row in self._rows:
                if row["status"] != "generated":
                    continue
                if school_code and row["school_code"] != school_code:
                    continue
                if name in row["files"]:
                    return True
            return False


def generation_event(
    *,
    document_type: str,
    synthetic_id: str,
    school_code: str,
    template_id: str,
    template_version: int,
    status: str,
    files: dict[str, str],
) -> dict[str, object]:
    return {
        "document_type": document_type,
        "source": "synthetic",
        "synthetic_id": synthetic_id,
        "school_code": school_code,
        "template_id": template_id,
        "template_version": template_version,
        "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "validation": "passed" if status == "generated" else "failed",
        "status": status,
        "files": files,
        "synthetic": True,
    }
