# -*- coding: utf-8 -*-
"""Immutable OCR batch files. This module never opens a Google projection."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Callable

from .safety import (
    ConflictError,
    ValidationError,
    atomic_write,
    batch_id,
    exclusive_lock,
    layout,
    school_code,
    sha256_bytes,
    stamp,
    utc_now,
    write_json,
)
from .workbook_guard import apply_ocr_to_workbook

_COLUMNS = (
    "school_code",
    "student_unique_id",
    "student_name",
    "father_name",
    "class",
    "address",
    "mob_number",
    "source",
    "batch_id",
)


def payload_digest(rows: list[dict[str, object]]) -> str:
    body = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256_bytes(body.encode("utf-8"))


def _normalize(school: str, chosen_batch: str, rows: list[dict[str, object]]) -> list[dict[str, str]]:
    if not rows:
        raise ValidationError("OCR batch has no rows")
    normalized = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        row_school = str(row.get("school_code") or school).strip().upper()
        uid = str(row.get("student_unique_id") or "").strip().upper()
        if row_school != school or not uid:
            raise ValidationError("OCR row identity does not match the batch")
        key = (row_school, uid)
        if key in seen:
            raise ConflictError("OCR batch repeats an identity")
        seen.add(key)
        normalized.append(
            {
                "school_code": row_school,
                "student_unique_id": uid,
                "student_name": str(row.get("student_name") or "").strip(),
                "father_name": str(row.get("father_name") or "").strip(),
                "class": str(row.get("class") or "").strip(),
                "address": str(row.get("address") or "").strip(),
                "mob_number": str(row.get("mob_number") or "").strip(),
                "source": str(row.get("source") or "").strip(),
                "batch_id": chosen_batch,
            }
        )
    return normalized


def _render(rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _parse(payload: bytes) -> list[dict[str, str]]:
    text = payload.decode("utf-8")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None or tuple(reader.fieldnames) != _COLUMNS:
        raise ValidationError("OCR batch header does not match the contract")
    return [{column: (row.get(column) or "") for column in _COLUMNS} for row in reader]


def write_batch_file(root: Path, code: str, chosen_batch: str, rows: list[dict[str, object]]) -> dict[str, object]:
    """Write one OCR batch file. The Google projection is only read for a drift check."""
    paths = layout(root)
    checked = school_code(code)
    checked_batch = batch_id(chosen_batch)
    normalized = _normalize(checked, checked_batch, rows)
    digest = payload_digest(normalized)
    destination = paths["OCR_STAGING"] / checked / f"{checked_batch}.csv"
    projection = paths["PROCESSED"] / f"{checked}.csv"
    before = projection.read_bytes() if projection.is_file() else None
    with exclusive_lock(paths["OCR_STAGING"] / "locks" / f"{checked}.lock"):
        if destination.is_file():
            existing = _parse(destination.read_bytes())
            if payload_digest(existing) != digest:
                raise ConflictError("batch id already exists with different content")
            status = "already_verified"
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(destination, _render(normalized))
            if payload_digest(_parse(destination.read_bytes())) != digest:
                raise ConflictError("OCR batch read-back did not match")
            status = "committed"
    after = projection.read_bytes() if projection.is_file() else None
    if before != after:
        raise ConflictError("OCR batch write changed a Google projection")
    return {"status": status, "path": str(destination), "sha256": digest, "batch_id": checked_batch}


def commit_ocr_batch(
    root: Path,
    code: str,
    chosen_batch: str,
    rows: list[dict[str, object]],
    approval_fingerprint: str,
    workbook: Path,
    *,
    correction: bool = False,
    correction_fields: Callable[[dict[str, object]], set[str]] | None = None,
    before_workbook_save: Callable[[], None] | None = None,
) -> dict[str, object]:
    """Write one immutable batch, then the workbook, after the approval fingerprint matches."""
    paths = layout(root)
    checked = school_code(code)
    checked_batch = batch_id(chosen_batch)
    normalized = _normalize(checked, checked_batch, rows)
    digest = payload_digest(normalized)
    if approval_fingerprint != digest:
        raise ValidationError("approval fingerprint does not match the OCR payload")
    destination = paths["OCR_STAGING"] / checked / f"{checked_batch}.csv"
    journal = paths["OCR_STAGING"] / "journals" / f"{checked_batch}.json"
    projection = paths["PROCESSED"] / f"{checked}.csv"
    before = projection.read_bytes() if projection.is_file() else None
    with exclusive_lock(paths["OCR_STAGING"] / "locks" / f"{checked}.lock"):
        if destination.is_file():
            existing = _parse(destination.read_bytes())
            if payload_digest(existing) != digest:
                raise ConflictError("batch id already exists with different content")
            return {"status": "already_verified", "batch_id": checked_batch, "sha256": digest}
        write_json(
            journal,
            {
                "state": "PREPARED",
                "batch_id": checked_batch,
                "school_code": checked,
                "content_fingerprint": digest,
                "prepared_at": utc_now(),
                "csv_path": str(destination),
                "projection_path": str(projection),
            },
        )
        try:
            workbook_result = apply_ocr_to_workbook(
                workbook,
                checked,
                normalized,
                correction=correction,
                correction_fields=correction_fields,
                before_save=before_workbook_save,
            )
            payload = _render(normalized)
            destination.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(destination, payload)
            reread = _parse(destination.read_bytes())
            if payload_digest(reread) != digest:
                raise ConflictError("OCR batch read-back did not match the approval")
        except Exception as exc:
            write_json(
                journal,
                {
                    "state": "RECOVERY_REQUIRED",
                    "batch_id": checked_batch,
                    "school_code": checked,
                    "content_fingerprint": digest,
                    "reason": str(exc),
                    "recorded_at": utc_now(),
                },
            )
            raise
        write_json(
            journal,
            {
                "state": "COMPLETE",
                "batch_id": checked_batch,
                "school_code": checked,
                "content_fingerprint": digest,
                "completed_at": utc_now(),
                "workbook": workbook_result,
            },
        )
    after = projection.read_bytes() if projection.is_file() else None
    if before != after:
        raise ConflictError("OCR commit changed a Google projection")
    return {"status": "committed", "batch_id": checked_batch, "sha256": digest, "workbook": workbook_result}
