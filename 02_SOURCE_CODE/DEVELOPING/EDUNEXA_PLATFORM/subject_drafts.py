# -*- coding: utf-8 -*-
"""In-memory enrollment drafts.

A draft is visible only to the teacher session that created it.
The same board, class, and subject cannot be enrolled twice.
No template file is written unless a root is supplied by the caller.
"""
from __future__ import annotations

import json
from pathlib import Path
from threading import Lock

from .contracts import draft_state
from .errors import ValidationError
from .logging_setup import log_event
from .subject_validation import changes_for_edit, normalize_new


class EnrollmentDrafts:
    def __init__(self) -> None:
        self._lock = Lock()
        self._rows: list[dict[str, object]] = []
        self._next = 1

    def create(self, payload: dict[str, object], owner: str, template_root: str | None = None) -> dict[str, object]:
        fields = normalize_new(payload)
        with self._lock:
            if self._duplicate(fields):
                from .errors import ConflictError

                raise ConflictError(
                    "This board/class/subject enrollment already exists. No duplicate was created."
                )
            state = draft_state()
            record = {
                "id": self._next,
                "owner": owner,
                "template_path": f"subject_templates/{fields['subject_code']}",
                "status": state["status"],
                "activated": state["activated"],
                **fields,
            }
            self._next += 1
            self._rows.append(record)
            try:
                if template_root:
                    _write_scaffold(template_root, record)
            except Exception:
                self._rows.remove(record)
                raise
            saved = _public(record)
        log_event("enrollment_created")
        return saved

    def visible(self, owner: str) -> list[dict[str, object]]:
        with self._lock:
            rows = [row for row in self._rows if row["owner"] == owner]
        return [_public(row) for row in reversed(rows)]

    def get(self, owner: str, draft_id: int) -> dict[str, object] | None:
        with self._lock:
            row = self._owned(owner, draft_id)
            return None if row is None else _public(row)

    def update(self, owner: str, draft_id: int, payload: dict[str, object]) -> dict[str, object] | None:
        with self._lock:
            row = self._owned(owner, draft_id)
            if row is None:
                return None
            changes_for_edit(row, payload)
            saved = _public(row)
        saved["kept_existing"] = True
        return saved

    def _duplicate(self, fields: dict[str, str]) -> bool:
        return any(
            row["board_code"] == fields["board_code"]
            and row["class_level"] == fields["class_level"]
            and row["subject"] == fields["subject"]
            for row in self._rows
        )

    def _owned(self, owner: str, draft_id: int) -> dict[str, object] | None:
        for row in self._rows:
            if row["id"] == draft_id and row["owner"] == owner:
                return row
        return None


def _public(row: dict[str, object]) -> dict[str, object]:
    visible = dict(row)
    visible.pop("owner", None)
    visible["synthetic"] = True
    return visible


def _write_scaffold(template_root: str, record: dict[str, object]) -> None:
    root = Path(template_root).resolve()
    if not root.is_dir():
        raise ValidationError("template root is not configured")
    code = str(record["subject_code"])
    target = (root / code).resolve()
    if target != root and root not in target.parents:
        raise ValidationError("Unsafe template path")
    target.mkdir(parents=True, exist_ok=True)
    metadata = target / "master_template.json"
    if metadata.exists():
        raise ValidationError("template metadata already exists")
    payload = {
        "schema_version": 1,
        "subject_code": code,
        "board_code": record["board_code"],
        "class_level": record["class_level"],
        "subject": record["subject"],
        "content_type": record["content_type"],
        "template_policy": record["template_policy"],
        "status": "DRAFT",
        "activated": False,
        "synthetic": True,
    }
    metadata.write_text(json.dumps(payload, indent=2), encoding="utf-8")
