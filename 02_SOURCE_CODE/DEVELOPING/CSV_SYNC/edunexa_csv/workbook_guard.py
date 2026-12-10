# -*- coding: utf-8 -*-
"""Synthetic student-workbook rules copied from the Option C contract.

Blank cells may be filled. Non-blank cells stay unless correction mode names
that field. Correction mode cannot add a student. A changed file on disk
cancels the save.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from openpyxl import load_workbook
from openpyxl.styles import numbers

from .safety import ConflictError, ValidationError, assert_safe_file, sha256_file

FIELDS = ("student_name", "father_name", "class", "address", "mob_number", "source")
HEADERS = ("timestamp", "school_code", "student_unique_id", *FIELDS)


def _norm(value: object) -> str:
    return str(value or "").strip()


def _key(school: object, uid: object) -> tuple[str, str]:
    return (_norm(school).upper(), _norm(uid).upper())


def _headers(sheet) -> dict[str, int]:
    found: dict[str, int] = {}
    for cell in sheet[1]:
        name = _norm(cell.value).lower()
        if not name:
            continue
        if name in found:
            raise ValidationError("workbook header is duplicated")
        found[name] = cell.column
    return found


def apply_ocr_to_workbook(
    path: Path,
    school: str,
    rows: list[dict[str, object]],
    *,
    correction: bool = False,
    correction_fields: Callable[[dict[str, object]], set[str]] | None = None,
    before_save: Callable[[], None] | None = None,
) -> dict[str, int]:
    safe = assert_safe_file(path)
    if not rows:
        raise ValidationError("OCR batch has no rows")
    if correction and correction_fields is None:
        raise ValidationError("correction mode requires a field selector")
    incoming: list[tuple[tuple[str, str], dict[str, object]]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = _key(row.get("school_code") or school, row.get("student_unique_id"))
        if not all(key):
            raise ValidationError("OCR row is missing an identity")
        if key in seen:
            raise ConflictError("OCR batch repeats an identity")
        seen.add(key)
        incoming.append((key, row))
    fingerprint = sha256_file(safe)
    book = load_workbook(safe)
    try:
        sheet = book.active
        headers = _headers(sheet)
        for name in HEADERS:
            if name not in headers:
                column = sheet.max_column + 1
                sheet.cell(1, column).value = name
                headers[name] = column
        locations: dict[tuple[str, str], int] = {}
        duplicates: set[tuple[str, str]] = set()
        for row_number in range(2, sheet.max_row + 1):
            key = _key(
                sheet.cell(row_number, headers["school_code"]).value,
                sheet.cell(row_number, headers["student_unique_id"]).value,
            )
            if key == ("", ""):
                continue
            if key in locations:
                duplicates.add(key)
            else:
                locations[key] = row_number
        if duplicates.intersection(seen):
            raise ConflictError("workbook already contains an ambiguous identity")
        if correction:
            missing = [key for key, _row in incoming if key not in locations]
            if missing:
                raise ValidationError("correction mode cannot add a student")
        updated = added = 0
        for key, row in incoming:
            if key in locations:
                row_number = locations[key]
                selected = correction_fields(row) if correction else set(FIELDS)
                for field in FIELDS:
                    if correction and field not in selected:
                        continue
                    value = row.get(field)
                    if value is None or not _norm(value):
                        continue
                    cell = sheet.cell(row_number, headers[field])
                    if not correction and cell.value is not None and _norm(cell.value):
                        continue
                    if field == "mob_number":
                        cell.number_format = numbers.FORMAT_TEXT
                        cell.value = str(value)
                    else:
                        cell.value = value
                updated += 1
            else:
                row_number = sheet.max_row + 1
                values = {
                    "timestamp": row.get("timestamp", ""),
                    "school_code": key[0],
                    "student_unique_id": key[1],
                    **{field: row.get(field, "") for field in FIELDS},
                }
                for field, value in values.items():
                    cell = sheet.cell(row_number, headers[field])
                    if field == "mob_number":
                        cell.number_format = numbers.FORMAT_TEXT
                        cell.value = str(value) if _norm(value) else ""
                    else:
                        cell.value = value
                locations[key] = row_number
                added += 1
        if before_save is not None:
            before_save()
        if sha256_file(safe) != fingerprint:
            raise ConflictError("workbook changed during the write and was not saved")
        book.save(safe)
    finally:
        book.close()
    return {"updated": updated, "added": added}
