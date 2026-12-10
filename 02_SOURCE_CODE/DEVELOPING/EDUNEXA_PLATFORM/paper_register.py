# -*- coding: utf-8 -*-
"""Synthetic paper register.

The seven stored fields match the agreed register layout. This store is a
JSON file in the configured paper-output directory. It does not open a
workbook, and it does not call a network service.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import Lock

from .errors import EdunexaError, ValidationError

REGISTER_FIELDS = (
    "paper_date",
    "paper_code",
    "school_code",
    "school_name",
    "class_level",
    "subject",
    "student_quantity",
)


class RegisterWriteError(EdunexaError):
    """The register file was not updated. An already written document stays."""


class PaperRegister:
    def __init__(self) -> None:
        self._lock = Lock()
        self.fail_next = False

    def record(
        self,
        directory: Path,
        *,
        paper_code: str,
        school_code: str,
        school_name: str,
        class_level: str,
        subject: str,
        paper_date: str | None,
        student_quantity: int | None,
        status: str,
    ) -> dict[str, object]:
        self._check(paper_code, school_code, school_name, class_level, subject, paper_date, student_quantity, status)
        with self._lock:
            if self.fail_next:
                self.fail_next = False
                raise RegisterWriteError("PAPER REGISTER could not be updated")
            path = directory / "paper-register.json"
            payload = self._load(path)
            rows = payload["rows"]
            current = next((row for row in rows if row["paper_code"] == paper_code), None)
            if current is None:
                current = {
                    "paper_date": paper_date,
                    "paper_code": paper_code,
                    "school_code": school_code,
                    "school_name": school_name,
                    "class_level": class_level,
                    "subject": subject,
                    "student_quantity": student_quantity,
                }
                rows.append(current)
            else:
                if paper_date is not None:
                    current["paper_date"] = paper_date
                if student_quantity is not None:
                    current["student_quantity"] = student_quantity
                current["school_code"] = school_code
                current["school_name"] = school_name
                current["class_level"] = class_level
                current["subject"] = subject
            payload["events"].append(
                {
                    "paper_code": paper_code,
                    "school_code": school_code,
                    "class_level": class_level,
                    "subject": subject,
                    "paper_date": paper_date or current["paper_date"],
                    "status": status,
                }
            )
            self._save(path, payload)
            return dict(current)

    def read(self, directory: Path) -> dict[str, list[dict[str, object]]]:
        with self._lock:
            return self._load(directory / "paper-register.json")

    def find(self, directory: Path, paper_code: str) -> dict[str, object] | None:
        for row in self.read(directory)["rows"]:
            if row.get("paper_code") == paper_code:
                return dict(row)
        return None

    def _check(
        self,
        paper_code: str,
        school_code: str,
        school_name: str,
        class_level: str,
        subject: str,
        paper_date: str | None,
        student_quantity: int | None,
        status: str,
    ) -> None:
        if not paper_code or not school_code or not school_name or not class_level or not subject or not status:
            raise ValidationError("register fields are incomplete")
        if paper_date is not None and (len(paper_date) != 10 or paper_date[2] != "-" or paper_date[5] != "-"):
            raise ValidationError("paper date is not valid")
        if student_quantity is not None and (isinstance(student_quantity, bool) or not isinstance(student_quantity, int) or student_quantity < 0):
            raise ValidationError("student quantity is not valid")

    def _load(self, path: Path) -> dict[str, list[dict[str, object]]]:
        if not path.exists():
            return {"rows": [], "events": []}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RegisterWriteError("PAPER REGISTER could not be updated") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list) or not isinstance(payload.get("events"), list):
            raise RegisterWriteError("PAPER REGISTER could not be updated")
        return payload

    def _save(self, path: Path, payload: dict[str, list[dict[str, object]]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.partial")
        try:
            temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(temporary, path)
        except OSError as exc:
            if temporary.exists():
                temporary.unlink()
            raise RegisterWriteError("PAPER REGISTER could not be updated") from exc
