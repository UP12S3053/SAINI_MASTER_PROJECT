# -*- coding: utf-8 -*-
"""Google projection publisher. It never reads or writes a student workbook."""
from __future__ import annotations

import csv
import io
import os
from pathlib import Path

from .safety import (
    ValidationError,
    atomic_write,
    exclusive_lock,
    layout,
    school_code,
    sha256_bytes,
    sha256_file,
    stamp,
    utc_now,
    write_json,
)

_REQUIRED = ("school_code", "student_unique_id")


def validate_projection(payload: bytes, code: str) -> dict[str, object]:
    """Reject HTML, empty bodies, bad encoding, and missing identity headers."""
    if not payload or not payload.strip():
        raise ValidationError("download is empty")
    head = payload[:400].lower()
    if b"<html" in head or b"<!doctype html" in head or b"sign in" in head:
        raise ValidationError("download is an HTML page, not a CSV")
    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("download is not UTF-8") from exc
    try:
        reader = csv.reader(io.StringIO(text))
        header = next(reader)
    except (StopIteration, csv.Error) as exc:
        raise ValidationError("download is not a CSV") from exc
    normalized = [cell.strip().lower() for cell in header]
    if len(normalized) != len(set(normalized)):
        raise ValidationError("CSV header contains a duplicate name")
    missing = [name for name in _REQUIRED if name not in normalized]
    if missing:
        raise ValidationError("CSV is missing identity headers")
    school_index = normalized.index("school_code")
    uid_index = normalized.index("student_unique_id")
    rows = 0
    seen_ids: set[str] = set()
    for record in reader:
        if not any(cell.strip() for cell in record):
            continue
        rows += 1
        if school_index >= len(record) or uid_index >= len(record):
            raise ValidationError("CSV row is shorter than its header")
        row_school = record[school_index].strip().upper()
        row_uid = record[uid_index].strip().upper()
        if row_school != code or not row_uid:
            raise ValidationError("CSV row identity does not match the school")
        if row_uid in seen_ids:
            raise ValidationError("CSV row repeats a student id")
        seen_ids.add(row_uid)
    if rows == 0:
        raise ValidationError("CSV has no student rows")
    return {"headers_ok": True, "row_count": rows}


def _failed(paths: dict[str, Path], code: str, reason: str) -> None:
    write_json(
        paths["FAILED"] / f"{stamp()}-{code}-{sha256_bytes(os.urandom(8))[:8]}.json",
        {"school_code": code, "reason": reason, "recorded_at": utc_now(), "projection_preserved": True},
    )


def _sidecar(path: Path, code: str, digest: str, payload: bytes, info: dict[str, object]) -> None:
    write_json(
        path.with_name(path.name + ".meta.json"),
        {
            "school_code": code,
            "sha256": digest,
            "bytes": len(payload),
            "status": "complete",
            "headers_ok": True,
            "row_count": info["row_count"],
            "fetched_at": utc_now(),
        },
    )


def stage_unfinished_download(root: Path, code: str, payload: bytes) -> Path:
    """Leave a partial download beside the projection without publishing it."""
    paths = layout(root)
    checked = school_code(code)
    destination = paths["PROCESSED"] / f"{checked}.csv.partial"
    atomic_write(destination, payload)
    return destination


def publish_projection(root: Path, code: str, payload: bytes) -> dict[str, object]:
    """Publish one school projection. Identical bytes do not create an archive."""
    paths = layout(root)
    checked = school_code(code)
    try:
        info = validate_projection(payload, checked)
    except ValidationError as exc:
        _failed(paths, checked, str(exc))
        raise
    destination = paths["PROCESSED"] / f"{checked}.csv"
    digest = sha256_bytes(payload)
    with exclusive_lock(paths["LOGS"] / "locks" / "sync.lock"):
        with exclusive_lock(paths["LOGS"] / "locks" / f"{checked}.lock"):
            archive_path = None
            status = "replaced"
            if destination.is_file() and sha256_file(destination) == digest:
                status = "unchanged"
            elif destination.is_file():
                previous = sha256_file(destination)
                archive_path = paths["ARCHIVE"] / checked / f"{stamp()}-{previous[:12]}.csv"
                archive_path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(archive_path, destination.read_bytes())
                atomic_write(destination, payload)
            else:
                atomic_write(destination, payload)
            _sidecar(destination, checked, digest, payload, info)
    return {
        "status": status,
        "school_code": checked,
        "sha256": digest,
        "archive": None if archive_path is None else str(archive_path),
        "row_count": info["row_count"],
    }


def record_failed_fetch(root: Path, code: str, reason: str) -> None:
    """Record a transport failure and leave any existing projection in place."""
    paths = layout(root)
    _failed(paths, school_code(code), reason)


def rollback_projection(root: Path, code: str, archive_name: str | None = None) -> dict[str, object]:
    """Restore one archived projection over the current file."""
    paths = layout(root)
    checked = school_code(code)
    folder = paths["ARCHIVE"] / checked
    if archive_name:
        source = folder / archive_name
        if source.parent.resolve() != folder.resolve() or not source.is_file():
            raise ValidationError("archive snapshot was not found")
    else:
        snapshots = sorted(folder.glob("*.csv")) if folder.is_dir() else []
        if not snapshots:
            raise ValidationError("archive snapshot was not found")
        source = snapshots[-1]
    payload = source.read_bytes()
    info = validate_projection(payload, checked)
    destination = paths["PROCESSED"] / f"{checked}.csv"
    digest = sha256_bytes(payload)
    with exclusive_lock(paths["LOGS"] / "locks" / "sync.lock"):
        with exclusive_lock(paths["LOGS"] / "locks" / f"{checked}.lock"):
            atomic_write(destination, payload)
            _sidecar(destination, checked, digest, payload, info)
            write_json(
                paths["LOGS"] / f"rollback-{checked}-{stamp()}.json",
                {"school_code": checked, "restored_from": source.name, "sha256": digest, "restored_at": utc_now()},
            )
    return {"school_code": checked, "sha256": digest, "restored_from": source.name}
