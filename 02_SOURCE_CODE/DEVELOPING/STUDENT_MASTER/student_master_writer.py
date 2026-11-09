# -*- coding: utf-8 -*-
"""Controlled blank-fill writer for one caller-supplied workbook.

The caller passes the workbook path. This file contains no live data
location. It does not import an application, open a database, or call a
network service.

A verified save is final for this module. Secondary followers are reported
as pending and are not run here.

os.replace updates one directory entry. It does not make the save durable
across a power loss. Callers still need the verified backup.

On Windows the lock is a file created with CREATE_NEW and held open until
release. The handle allows other processes to read it and does not allow
them to write or delete it. Release deletes that held file object only
after the request id, owner token, and file index still match. This is not
protection against a privileged process. A crashed process leaves the lock
in place. Recovery is explicit, checks the stored record, and is bound to
the request id. Age and a dead-looking pid never clear a lock.

Package parts this module cannot prove it preserved are rejected before
any write. An .xlsx suffix alone is not treated as proof.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import secrets
import socket
import sys
import time
import zipfile
import xml.etree.ElementTree as ElementTree
from collections.abc import Mapping
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.workbook.workbook import Workbook

IDENTITY_COLUMNS: tuple[str, ...] = ("school_code", "student_unique_id")
FILLABLE_COLUMNS: tuple[str, ...] = (
    "student_name",
    "father_name",
    "mother_name",
    "class",
    "mob_number",
    "address",
    "roll_number",
    "STUDENT_PHOTO_PATH",
    "GOOGLE_FILE_ID",
)
BLANK_TOKENS = frozenset({"", "NAN", "NONE", "NULL", "NAT"})
SECONDARY_SYNCHRONIZATION_PENDING = "pending"
SECONDARY_SYNCHRONIZATION_NOT_STARTED = "not_started"
LOCK_SCHEMA = 1
_OWNER_TOKEN_LENGTH = 32

_REQUEST_ID_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-"
)
_SAFE_ZIP_NAME = re.compile(
    r"^(?:\[Content_Types\]\.xml"
    r"|_rels/\.rels"
    r"|docProps/(?:app|core)\.xml"
    r"|xl/workbook\.xml"
    r"|xl/_rels/workbook\.xml\.rels"
    r"|xl/styles\.xml"
    r"|xl/sharedStrings\.xml"
    r"|xl/calcChain\.xml"
    r"|xl/theme/theme1\.xml"
    r"|xl/worksheets/sheet[1-9][0-9]*\.xml)$"
)
_ALLOWED_RELATIONSHIP_SUFFIXES = (
    "/worksheet",
    "/styles",
    "/theme",
    "/sharedStrings",
    "/calcChain",
    "/officeDocument",
    "/core-properties",
    "/extended-properties",
)

_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True) if os.name == "nt" else None
_INVALID_HANDLE = 2**64 - 1
_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_DELETE = 0x00010000
_FILE_SHARE_READ = 0x00000001
_CREATE_NEW = 1
_OPEN_EXISTING = 3
_FILE_ATTRIBUTE_NORMAL = 0x80
_FILE_BEGIN = 0
_FILE_DISPOSITION_INFO = 4


class _FileDisposition(ctypes.Structure):
    _fields_ = [("DeleteFile", wintypes.BOOLEAN)]


class _ByHandleFileInformation(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", wintypes.DWORD),
        ("ftCreationTime", wintypes.FILETIME),
        ("ftLastAccessTime", wintypes.FILETIME),
        ("ftLastWriteTime", wintypes.FILETIME),
        ("dwVolumeSerialNumber", wintypes.DWORD),
        ("nFileSizeHigh", wintypes.DWORD),
        ("nFileSizeLow", wintypes.DWORD),
        ("nNumberOfLinks", wintypes.DWORD),
        ("nFileIndexHigh", wintypes.DWORD),
        ("nFileIndexLow", wintypes.DWORD),
    ]


def _bind_kernel32() -> None:
    if _KERNEL32 is None:
        return
    _KERNEL32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _KERNEL32.CreateFileW.restype = wintypes.HANDLE
    _KERNEL32.WriteFile.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    _KERNEL32.WriteFile.restype = wintypes.BOOL
    _KERNEL32.ReadFile.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    _KERNEL32.ReadFile.restype = wintypes.BOOL
    _KERNEL32.FlushFileBuffers.argtypes = [wintypes.HANDLE]
    _KERNEL32.FlushFileBuffers.restype = wintypes.BOOL
    _KERNEL32.CloseHandle.argtypes = [wintypes.HANDLE]
    _KERNEL32.CloseHandle.restype = wintypes.BOOL
    _KERNEL32.SetFilePointer.argtypes = [
        wintypes.HANDLE,
        wintypes.LONG,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _KERNEL32.SetFilePointer.restype = wintypes.DWORD
    _KERNEL32.SetEndOfFile.argtypes = [wintypes.HANDLE]
    _KERNEL32.SetEndOfFile.restype = wintypes.BOOL
    _KERNEL32.GetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_ByHandleFileInformation),
    ]
    _KERNEL32.GetFileInformationByHandle.restype = wintypes.BOOL
    _KERNEL32.SetFileInformationByHandle.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _KERNEL32.SetFileInformationByHandle.restype = wintypes.BOOL


_bind_kernel32()


class LockInitializationError(OSError):
    """Lock creation failed. The workbook was not written."""

    def __init__(self, kind: str, cleanup: str) -> None:
        super().__init__(kind)
        self.kind = kind
        self.cleanup = cleanup


@dataclass
class _HeldLock:
    path: Path
    request_id: str
    owner_token: str
    handle: int
    file_id: tuple[int, int, int]


@dataclass(frozen=True)
class _ExpectedFill:
    value: str
    data_type: str
    number_format: str


@dataclass(frozen=True)
class _Fill:
    column: str
    value: str
    coordinate: str
    number_format: str
    data_type: str


@dataclass(frozen=True)
class _Plan:
    sheet_name: str
    row_number: int
    school_code: str
    student_unique_id: str
    fills: tuple[_Fill, ...]
    fills_columns: tuple[str, ...]
    skipped: tuple[str, ...]
    rejected_empty: tuple[str, ...]

    def allowed(self) -> dict[tuple[str, str], _ExpectedFill]:
        return {
            (self.sheet_name, item.coordinate): _ExpectedFill(
                item.value,
                item.data_type,
                item.number_format,
            )
            for item in self.fills
        }


_HELD: dict[tuple[str, str], _HeldLock] = {}


@dataclass(frozen=True)
class WriteReport:
    """Result of one enrollment attempt. Cell values are not included."""

    status: str
    request_id: str
    verification_status: str
    cells_filled: tuple[str, ...]
    cells_skipped_populated: tuple[str, ...]
    conflicts: tuple[str, ...]
    rejected_fields: tuple[str, ...]
    fingerprint_before: str | None
    fingerprint_after: str | None
    backup_path: str | None
    backup_fingerprint: str | None
    save_count: int
    lock_released: bool
    secondary_synchronization: str
    master_verified: bool
    recovery: str | None
    detail: str


def workbook_fingerprint(path: str | Path) -> str:
    """Return the lowercase SHA256 hex digest of the workbook bytes."""
    return _sha256_file(Path(path))


def workbook_lock_path(workbook_path: str | Path) -> Path:
    """Return the sibling lock path for this workbook."""
    workbook = Path(workbook_path)
    return workbook.with_name(workbook.name + ".edunexa.lock")


def acquire_workbook_lock(
    workbook_path: str | Path,
    *,
    request_id: str,
    wait_timeout_seconds: float = 0.0,
) -> Path:
    """Create and hold the workbook lock, or raise FileExistsError.

    The wait is bounded. An existing lock is left in place, including a lock
    whose owner process has already exited. The returned path stays locked
    by this process until release_workbook_lock.
    """
    _validate_request_id(request_id)
    lock_path = workbook_lock_path(workbook_path)
    owner_token = secrets.token_hex(16)
    record = {
        "schema": LOCK_SCHEMA,
        "request_id": request_id,
        "owner_token": owner_token,
        "pid": os.getpid(),
        "process_name": Path(sys.executable).name,
        "hostname": socket.gethostname(),
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "started_ns": time.time_ns(),
    }
    payload = json.dumps(record, sort_keys=True).encode("utf-8")
    deadline = time.monotonic() + max(0.0, float(wait_timeout_seconds))
    while True:
        handle: int | None = None
        created = False
        try:
            handle = _lock_open_exclusive(lock_path)
            created = True
            _lock_write_record(handle, payload)
            _lock_fsync(handle)
            file_id = _lock_file_id(handle)
            _HELD[_lock_key(lock_path, request_id)] = _HeldLock(
                path=lock_path,
                request_id=request_id,
                owner_token=owner_token,
                handle=handle,
                file_id=file_id,
            )
            return lock_path
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        except OSError as exc:
            cleanup = "not_created"
            if created and handle is not None:
                cleanup = _lock_discard(handle)
            raise LockInitializationError(exc.__class__.__name__, cleanup) from exc


def held_lock_record(workbook_path: str | Path, *, request_id: str) -> dict[str, object] | None:
    """Return the lock record through the handle this process still holds."""
    held = _HELD.get(_lock_key(workbook_lock_path(workbook_path), request_id))
    if held is None:
        return None
    try:
        payload = json.loads(_lock_read(held.handle).decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def release_workbook_lock(workbook_path: str | Path, *, request_id: str) -> bool:
    """Release the lock held by this process for this request id.

    A different request id, a lock held by another process, and a replacement
    file are left in place. This does not recover a crashed lock.
    """
    try:
        _validate_request_id(request_id)
    except ValueError:
        return False
    held = _HELD.get(_lock_key(workbook_lock_path(workbook_path), request_id))
    if held is None or held.request_id != request_id:
        return False
    try:
        if _lock_file_id(held.handle) != held.file_id:
            return False
        payload = json.loads(_lock_read(held.handle).decode("utf-8"))
        if not _record_owned_by(payload, request_id, held.owner_token):
            return False
        _lock_mark_delete(held.handle)
        _lock_close(held.handle)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return False
    _HELD.pop(_lock_key(held.path, request_id), None)
    return True


def recover_workbook_lock(workbook_path: str | Path, *, request_id: str) -> bool:
    """Remove a leftover lock when its stored record matches the request id.

    The record must contain a complete owner block. Age and process liveness
    are not consulted. A lock this process still holds is not removed. A
    mismatched or incomplete record is not removed.
    """
    try:
        _validate_request_id(request_id)
    except ValueError:
        return False
    lock_path = workbook_lock_path(workbook_path)
    if _lock_key(lock_path, request_id) in _HELD:
        return False
    try:
        handle = _lock_open_existing(lock_path)
    except OSError:
        return False
    try:
        payload = json.loads(_lock_read(handle).decode("utf-8"))
        if not _metadata_complete(payload):
            return False
        if payload.get("request_id") != request_id:
            return False
        _lock_mark_delete(handle)
        return True
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return False
    finally:
        _lock_close(handle)


def apply_enrollment(
    workbook_path: str | Path,
    *,
    sheet_name: str,
    school_code: str,
    student_unique_id: str,
    updates: Mapping[str, object],
    expected_fingerprint: str,
    request_id: str,
    backup_directory: str | Path | None = None,
    wait_timeout_seconds: float = 0.0,
) -> WriteReport:
    """Fill blank cells for one existing student identity.

    The student row must already exist. This function does not allocate a
    UID, does not change a UID, and does not overwrite a non-empty cell.
    There is no correction or overwrite switch.
    """
    workbook = Path(workbook_path)
    try:
        fingerprint = _normalize_fingerprint(expected_fingerprint)
        _validate_request_id(request_id)
        school, uid, clean_updates, empty_fields = _validate_request(
            sheet_name,
            school_code,
            student_unique_id,
            updates,
        )
    except ValueError as exc:
        code = str(exc)
        fields: tuple[str, ...] = ()
        if isinstance(updates, Mapping):
            fields = tuple(str(key) for key in updates if isinstance(key, str))
        return _rejected(
            request_id=request_id if isinstance(request_id, str) else "",
            conflicts=(code,),
            rejected_fields=fields,
            detail=code,
        )

    if not workbook.is_file():
        return _rejected(
            request_id=request_id,
            conflicts=("workbook_missing",),
            detail="workbook_missing",
        )
    if workbook.suffix.lower() != ".xlsx":
        return _rejected(
            request_id=request_id,
            conflicts=("workbook_suffix",),
            detail="workbook_suffix",
        )

    try:
        acquire_workbook_lock(
            workbook,
            request_id=request_id,
            wait_timeout_seconds=wait_timeout_seconds,
        )
    except FileExistsError:
        return _rejected(
            request_id=request_id,
            conflicts=("lock_held",),
            detail="lock_held",
        )
    except LockInitializationError as exc:
        return _failed(
            request_id=request_id,
            conflicts=("lock_initialization_failed",),
            detail=(
                "lock_initialization_failed:"
                + exc.kind
                + ":cleanup="
                + exc.cleanup
            ),
            recovery=_recovery_original_preserved(),
        )

    backup_path: Path | None = None
    temp_path: Path | None = None
    save_count = 0
    replaced = False
    try:
        current = _sha256_file(workbook)
        if current != fingerprint:
            return _finish_locked(
                workbook,
                request_id,
                _rejected(
                    request_id=request_id,
                    conflicts=("fingerprint_mismatch",),
                    fingerprint_before=current,
                    detail="fingerprint_mismatch",
                ),
            )

        package_reason = _unsupported_package(workbook)
        if package_reason is not None:
            return _finish_locked(
                workbook,
                request_id,
                _rejected(
                    request_id=request_id,
                    conflicts=("unsupported_workbook",),
                    fingerprint_before=current,
                    detail=package_reason,
                ),
            )

        editing = _load_workbook(workbook)
        try:
            model_reason = _unsupported_model(editing)
            if model_reason is not None:
                return _finish_locked(
                    workbook,
                    request_id,
                    _rejected(
                        request_id=request_id,
                        conflicts=("unsupported_workbook",),
                        fingerprint_before=current,
                        detail=model_reason,
                    ),
                )
            before_snapshot = _snapshot(editing)
            plan, plan_report = _plan_updates(
                editing,
                sheet_name=sheet_name,
                school_code=school,
                student_unique_id=uid,
                updates=clean_updates,
                empty_fields=empty_fields,
            )
            if plan is None:
                return _finish_locked(workbook, request_id, plan_report)
            if not plan.fills:
                unchanged = _sha256_file(workbook)
                return _finish_locked(
                    workbook,
                    request_id,
                    WriteReport(
                        status="verified",
                        request_id=request_id,
                        verification_status="unchanged_no_write",
                        cells_filled=(),
                        cells_skipped_populated=plan.skipped,
                        conflicts=(),
                        rejected_fields=plan.rejected_empty,
                        fingerprint_before=unchanged,
                        fingerprint_after=unchanged,
                        backup_path=None,
                        backup_fingerprint=None,
                        save_count=0,
                        lock_released=False,
                        secondary_synchronization=SECONDARY_SYNCHRONIZATION_NOT_STARTED,
                        master_verified=True,
                        recovery=None,
                        detail="unchanged_no_write",
                    ),
                )

            backup_root = (
                Path(backup_directory)
                if backup_directory is not None
                else workbook.with_name(workbook.name + ".backups")
            )
            try:
                backup_path = _create_verified_backup(
                    workbook,
                    backup_root,
                    request_id=request_id,
                    expected_fingerprint=fingerprint,
                )
            except OSError as exc:
                safe_detail = str(exc)
                if not safe_detail.startswith("backup_"):
                    safe_detail = "backup_failed"
                return _finish_locked(
                    workbook,
                    request_id,
                    _failed(
                        request_id=request_id,
                        fingerprint_before=fingerprint,
                        detail=safe_detail,
                        recovery=_recovery_original_preserved(),
                        conflicts=("backup_failed",),
                    ),
                )

            if _sha256_file(workbook) != fingerprint:
                return _finish_locked(
                    workbook,
                    request_id,
                    _rejected(
                        request_id=request_id,
                        conflicts=("fingerprint_mismatch",),
                        fingerprint_before=fingerprint,
                        backup_path=str(backup_path),
                        backup_fingerprint=fingerprint,
                        detail="fingerprint_changed_after_backup",
                        recovery=_recovery_original_preserved(),
                    ),
                )

            _apply_fills(editing, plan)
            temp_path = _temp_path(workbook, request_id)
            _save_workbook(editing, temp_path)
            save_count = 1
        finally:
            editing.close()

        allowed = plan.allowed()
        _temp_fingerprint, temp_snapshot, temp_reason = _verify_saved_workbook(
            temp_path,
            before_snapshot,
            allowed,
        )
        if temp_reason is not None or temp_snapshot is None:
            _remove_if_owned(temp_path, request_id)
            temp_path = None
            return _finish_locked(
                workbook,
                request_id,
                _failed(
                    request_id=request_id,
                    fingerprint_before=fingerprint,
                    backup_path=str(backup_path),
                    backup_fingerprint=fingerprint,
                    save_count=save_count,
                    detail="temp_verification_failed:" + (temp_reason or "missing_snapshot"),
                    recovery=_recovery_original_preserved(),
                ),
            )

        if _sha256_file(workbook) != fingerprint:
            _remove_if_owned(temp_path, request_id)
            temp_path = None
            return _finish_locked(
                workbook,
                request_id,
                _rejected(
                    request_id=request_id,
                    conflicts=("fingerprint_mismatch",),
                    fingerprint_before=fingerprint,
                    backup_path=str(backup_path),
                    backup_fingerprint=fingerprint,
                    save_count=save_count,
                    detail="fingerprint_changed_before_replace",
                    recovery=_recovery_original_preserved(),
                ),
            )

        try:
            os.replace(temp_path, workbook)
        except OSError:
            _remove_if_owned(temp_path, request_id)
            temp_path = None
            return _finish_locked(
                workbook,
                request_id,
                _failed(
                    request_id=request_id,
                    fingerprint_before=fingerprint,
                    backup_path=str(backup_path),
                    backup_fingerprint=fingerprint,
                    save_count=save_count,
                    detail="replace_failed",
                    recovery=_recovery_original_preserved(),
                ),
            )
        temp_path = None
        replaced = True

        final_fingerprint, final_snapshot, final_reason = _verify_saved_workbook(
            workbook,
            before_snapshot,
            allowed,
        )
        if (
            final_reason is not None
            or final_snapshot is None
            or final_snapshot != temp_snapshot
            or final_fingerprint is None
        ):
            reason = final_reason or "snapshot_mismatch"
            return _finish_locked(
                workbook,
                request_id,
                _failed(
                    request_id=request_id,
                    fingerprint_before=fingerprint,
                    fingerprint_after=final_fingerprint,
                    backup_path=str(backup_path),
                    backup_fingerprint=fingerprint,
                    save_count=save_count,
                    detail="readback_failed:" + reason,
                    recovery=_recovery_after_replace(fingerprint),
                    master_verified=False,
                ),
            )

        return _finish_locked(
            workbook,
            request_id,
            WriteReport(
                status="verified",
                request_id=request_id,
                verification_status="verified",
                cells_filled=plan.fills_columns,
                cells_skipped_populated=plan.skipped,
                conflicts=(),
                rejected_fields=plan.rejected_empty,
                fingerprint_before=fingerprint,
                fingerprint_after=final_fingerprint,
                backup_path=str(backup_path),
                backup_fingerprint=fingerprint,
                save_count=save_count,
                lock_released=False,
                secondary_synchronization=SECONDARY_SYNCHRONIZATION_PENDING,
                master_verified=True,
                recovery=None,
                detail="verified",
            ),
        )
    except Exception as exc:
        if temp_path is not None and not replaced:
            _remove_if_owned(temp_path, request_id)
        return _finish_locked(
            workbook,
            request_id,
            _failed(
                request_id=request_id,
                fingerprint_before=fingerprint,
                backup_path=str(backup_path) if backup_path else None,
                backup_fingerprint=fingerprint if backup_path else None,
                save_count=save_count,
                detail="unexpected_" + exc.__class__.__name__,
                recovery=(
                    _recovery_after_replace(fingerprint)
                    if replaced
                    else _recovery_original_preserved()
                ),
                master_verified=False,
            ),
        )


def _plan_updates(
    workbook: Workbook,
    *,
    sheet_name: str,
    school_code: str,
    student_unique_id: str,
    updates: Mapping[str, str],
    empty_fields: tuple[str, ...],
) -> tuple[_Plan | None, WriteReport]:
    if sheet_name not in workbook.sheetnames:
        return None, _rejected(
            request_id="",
            conflicts=("sheet_missing",),
            detail="sheet_missing",
        )
    sheet = workbook[sheet_name]
    headers = _header_map(sheet)
    if headers is None:
        return None, _rejected(
            request_id="",
            conflicts=("invalid_headers",),
            detail="invalid_headers",
        )
    missing = [name for name in IDENTITY_COLUMNS if name not in headers]
    missing.extend(name for name in updates if name not in headers)
    if missing:
        return None, _rejected(
            request_id="",
            conflicts=("column_missing",),
            rejected_fields=tuple(missing),
            detail="column_missing",
        )

    school_column = headers["school_code"]
    uid_column = headers["student_unique_id"]
    by_row: dict[int, dict[int, object]] = {}
    for (row_number, column), cell in sheet._cells.items():
        if row_number >= 2:
            by_row.setdefault(row_number, {})[column] = cell.value

    matches: list[int] = []
    uid_rows = 0
    for row_number, values in by_row.items():
        row_school = _cell_text(values.get(school_column))
        row_uid = _cell_text(values.get(uid_column))
        if row_uid == student_unique_id:
            uid_rows += 1
        if row_school == school_code and row_uid == student_unique_id:
            matches.append(row_number)

    if len(matches) > 1:
        return None, _rejected(
            request_id="",
            conflicts=("ambiguous_identity",),
            detail="ambiguous_identity",
        )
    if uid_rows > 1:
        return None, _rejected(
            request_id="",
            conflicts=("duplicate_uid",),
            detail="duplicate_uid",
        )
    if len(matches) == 0:
        return None, _rejected(
            request_id="",
            conflicts=("identity_not_found",),
            detail="identity_not_found",
        )

    row_number = matches[0]
    present = by_row.get(row_number, {})
    fills: list[_Fill] = []
    skipped: list[str] = []
    for column in FILLABLE_COLUMNS:
        if column not in updates:
            continue
        column_index = headers[column]
        current = present.get(column_index)
        if _is_blank(current):
            existing = sheet._cells.get((row_number, column_index))
            number_format = existing.number_format if existing is not None else "General"
            if column == "mob_number":
                number_format = "@"
            fills.append(
                _Fill(
                    column=column,
                    value=updates[column],
                    coordinate=f"{get_column_letter(column_index)}{row_number}",
                    number_format=number_format,
                    data_type="s",
                )
            )
        else:
            skipped.append(column)

    return (
        _Plan(
            sheet_name=sheet_name,
            row_number=row_number,
            school_code=school_code,
            student_unique_id=student_unique_id,
            fills=tuple(fills),
            fills_columns=tuple(item.column for item in fills),
            skipped=tuple(skipped),
            rejected_empty=empty_fields,
        ),
        _rejected(request_id="", conflicts=(), detail="plan"),
    )


def _apply_fills(workbook: Workbook, plan: _Plan) -> None:
    sheet = workbook[plan.sheet_name]
    headers = _header_map(sheet)
    if headers is None:
        raise ValueError("invalid_headers")
    for item in plan.fills:
        cell = sheet.cell(plan.row_number, headers[item.column])
        cell.number_format = item.number_format
        cell.value = item.value


def _unsupported_package(path: Path) -> str | None:
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        return "unsupported_package"
    with archive:
        names = archive.namelist()
        if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
            return "unsupported_package"
        if not any(name.startswith("xl/worksheets/sheet") for name in names):
            return "unsupported_package"
        for name in names:
            if name.endswith("/") or "\\" in name or ".." in name.split("/"):
                return "unsupported_package"
            if _SAFE_ZIP_NAME.match(name) is None:
                return "unsupported_part"
        for rel_name in ("_rels/.rels", "xl/_rels/workbook.xml.rels"):
            if rel_name not in names:
                continue
            reason = _unsupported_relationships(archive.read(rel_name))
            if reason is not None:
                return reason
        content_types = archive.read("[Content_Types].xml")
        if b"vbaProject" in content_types or b"macroEnabled" in content_types:
            return "unsupported_macro"
    return None


def _unsupported_relationships(payload: bytes) -> str | None:
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError:
        return "unsupported_package"
    for element in root.iter():
        if not str(element.tag).endswith("Relationship"):
            continue
        if element.attrib.get("TargetMode") == "External":
            return "unsupported_external_link"
        rel_type = element.attrib.get("Type", "")
        if not any(rel_type.endswith(suffix) for suffix in _ALLOWED_RELATIONSHIP_SUFFIXES):
            return "unsupported_relationship"
    return None


def _unsupported_model(workbook: Workbook) -> str | None:
    if getattr(workbook, "vba_archive", None) is not None:
        return "unsupported_macro"
    for sheet in workbook.worksheets:
        if getattr(sheet, "_charts", None):
            return "unsupported_chart"
        if getattr(sheet, "_images", None):
            return "unsupported_drawing"
        if list(getattr(sheet, "tables", {}).values()):
            return "unsupported_table"
        if getattr(sheet, "_comments", None):
            return "unsupported_comment"
        validations = getattr(sheet, "data_validations", None)
        if validations is not None and list(validations.dataValidation):
            return "unsupported_validation"
        if getattr(sheet, "legacy_drawing", None):
            return "unsupported_drawing"
    return None


def _snapshot(workbook: Workbook) -> tuple[object, ...]:
    sheets = []
    for sheet in workbook.worksheets:
        cells = tuple(
            sorted(
                (_cell_record(sheet, cell) for cell in sheet._cells.values()),
                key=lambda item: (item[2], item[3]),
            )
        )
        rows = tuple(
            sorted(
                (index, dimension.height, dimension.hidden)
                for index, dimension in sheet.row_dimensions.items()
                if dimension.height is not None or dimension.hidden
            )
        )
        columns = tuple(
            sorted(
                (letter, dimension.width, dimension.hidden)
                for letter, dimension in sheet.column_dimensions.items()
                if dimension.width is not None or dimension.hidden
            )
        )
        merges = tuple(sorted(str(item) for item in sheet.merged_cells.ranges))
        sheets.append(
            (
                sheet.title,
                sheet.sheet_state,
                None if not sheet.freeze_panes else str(sheet.freeze_panes),
                sheet.auto_filter.ref,
                sheet.sheet_format.defaultRowHeight,
                sheet.sheet_format.defaultColWidth,
                sheet.sheet_view.showGridLines,
                sheet.sheet_view.zoomScale,
                sheet.page_setup.orientation,
                sheet.page_setup.fitToPage,
                merges,
                rows,
                columns,
                cells,
            )
        )
    names = tuple(
        sorted(
            (item.name, item.attr_text)
            for item in workbook.defined_names.values()
        )
    )
    return (tuple(sheets), names)


def _cell_record(sheet, cell) -> tuple[object, ...]:
    font = cell.font
    fill = cell.fill
    alignment = cell.alignment
    border = cell.border
    return (
        sheet.title,
        cell.coordinate,
        cell.row,
        cell.column,
        cell.value,
        cell.data_type,
        cell.number_format,
        font.name,
        font.sz,
        font.bold,
        font.italic,
        font.underline,
        _color_key(font.color),
        fill.patternType,
        _color_key(fill.fgColor),
        alignment.horizontal,
        alignment.vertical,
        alignment.wrap_text,
        _side_key(border.left),
        _side_key(border.right),
        _side_key(border.top),
        _side_key(border.bottom),
    )


def _color_key(color) -> tuple[object, ...] | None:
    if color is None or getattr(color, "type", None) is None:
        return None
    rgb = None
    if color.type == "rgb":
        try:
            rgb = color.rgb
        except Exception:
            rgb = None
    return (color.type, rgb, color.theme, color.tint, color.indexed)


def _side_key(side) -> tuple[object, ...]:
    if side is None:
        return (None, None)
    return (side.style, _color_key(side.color))


def _snapshot_difference(before: tuple[object, ...], after: tuple[object, ...], allowed: Mapping[tuple[str, str], _ExpectedFill]) -> str | None:
    if before[1] != after[1]:
        return "defined_names"
    before_sheets = before[0]
    after_sheets = after[0]
    if not isinstance(before_sheets, tuple) or not isinstance(after_sheets, tuple):
        return "sheet_structure"
    if len(before_sheets) != len(after_sheets):
        return "sheet_count"
    for left, right in zip(before_sheets, after_sheets):
        if left[:-1] != right[:-1]:
            return "sheet_structure:" + str(left[0])
        reason = _cell_difference(str(left[0]), left[-1], right[-1], allowed)
        if reason is not None:
            return reason
    return None


def _cell_difference(sheet: str, before_cells: object, after_cells: object, allowed: Mapping[tuple[str, str], _ExpectedFill]) -> str | None:
    if not isinstance(before_cells, tuple) or not isinstance(after_cells, tuple):
        return "cells:" + sheet
    before_map = {cell[1]: cell for cell in before_cells}
    after_map = {cell[1]: cell for cell in after_cells}
    for coordinate, cell in before_map.items():
        updated = after_map.get(coordinate)
        if updated is None:
            return "cell_lost:" + sheet + ":" + str(coordinate)
        expected = allowed.get((sheet, str(coordinate)))
        if expected is None:
            if updated != cell:
                return "unrelated_cell:" + sheet + ":" + str(coordinate)
            continue
        if (
            updated[4] != expected.value
            or updated[5] != expected.data_type
            or updated[6] != expected.number_format
            or updated[7:] != cell[7:]
        ):
            return "fill_mismatch:" + sheet + ":" + str(coordinate)
    for coordinate in after_map:
        if coordinate in before_map:
            continue
        expected = allowed.get((sheet, str(coordinate)))
        if expected is None:
            return "unexpected_cell:" + sheet + ":" + str(coordinate)
        created = after_map[coordinate]
        if (
            created[4] != expected.value
            or created[5] != expected.data_type
            or created[6] != expected.number_format
        ):
            return "fill_mismatch:" + sheet + ":" + str(coordinate)
    return None


def _verify_saved_workbook(
    path: Path,
    before: tuple[object, ...],
    allowed: Mapping[tuple[str, str], _ExpectedFill],
) -> tuple[str | None, tuple[object, ...] | None, str | None]:
    try:
        fingerprint = _sha256_file(path)
        workbook = _load_workbook(path)
    except Exception:
        return None, None, "reopen_failed"
    try:
        snapshot = _snapshot(workbook)
    except Exception:
        return fingerprint, None, "snapshot_failed"
    finally:
        workbook.close()
    reason = _snapshot_difference(before, snapshot, allowed)
    if reason is not None:
        return fingerprint, snapshot, reason
    return fingerprint, snapshot, None


def _create_verified_backup(
    workbook: Path,
    backup_root: Path,
    *,
    request_id: str,
    expected_fingerprint: str,
) -> Path:
    backup_root.mkdir(parents=True, exist_ok=True)
    candidate = backup_root / (
        f"{workbook.stem}.{request_id}.{os.getpid()}.{time.time_ns()}.bak.xlsx"
    )
    if candidate.exists():
        raise FileExistsError(candidate.name)
    try:
        _copy_file(workbook, candidate)
    except OSError as exc:
        cleanup = _remove_owned_backup(candidate, request_id)
        message = "backup_copy_failed"
        if cleanup is not None:
            message += ":" + cleanup
        raise OSError(message) from exc
    actual = _sha256_file(candidate)
    if actual != expected_fingerprint:
        cleanup = _remove_owned_backup(candidate, request_id)
        message = "backup_fingerprint_mismatch"
        if cleanup is not None:
            message += ":" + cleanup
        raise OSError(message)
    return candidate


def _copy_file(source: Path, destination: Path) -> None:
    with source.open("rb") as incoming, destination.open("xb") as outgoing:
        while True:
            block = incoming.read(1024 * 1024)
            if not block:
                break
            outgoing.write(block)
        outgoing.flush()
        os.fsync(outgoing.fileno())


def _remove_owned_backup(path: Path, request_id: str) -> str | None:
    if not path.exists():
        return None
    if (
        request_id not in path.name
        or ".bak." not in path.name
        or path.suffix.lower() != ".xlsx"
    ):
        return "cleanup_failed:unowned_backup"
    try:
        path.unlink()
    except OSError as exc:
        return "cleanup_failed:" + exc.__class__.__name__
    return None


def _save_workbook(workbook: Workbook, destination: Path) -> None:
    workbook.save(destination)
    with destination.open("r+b") as handle:
        handle.flush()
        os.fsync(handle.fileno())


def _load_workbook(path: Path) -> Workbook:
    return load_workbook(path, data_only=False)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _temp_path(workbook: Path, request_id: str) -> Path:
    return workbook.with_name(
        f"{workbook.name}.{request_id}.{os.getpid()}.{time.time_ns()}.tmp.xlsx"
    )


def _remove_if_owned(path: Path | None, request_id: str) -> None:
    if path is None or not path.exists():
        return
    if request_id not in path.name:
        return
    if path.suffix.lower() != ".xlsx":
        return
    if ".bak." not in path.name and ".tmp.xlsx" not in path.name:
        return
    path.unlink()


def _finish_locked(workbook: Path, request_id: str, report: WriteReport) -> WriteReport:
    released = release_workbook_lock(workbook, request_id=request_id)
    return WriteReport(
        status=report.status,
        request_id=request_id,
        verification_status=report.verification_status,
        cells_filled=report.cells_filled,
        cells_skipped_populated=report.cells_skipped_populated,
        conflicts=report.conflicts,
        rejected_fields=report.rejected_fields,
        fingerprint_before=report.fingerprint_before,
        fingerprint_after=report.fingerprint_after,
        backup_path=report.backup_path,
        backup_fingerprint=report.backup_fingerprint,
        save_count=report.save_count,
        lock_released=released,
        secondary_synchronization=report.secondary_synchronization,
        master_verified=report.master_verified,
        recovery=report.recovery,
        detail=report.detail,
    )


def _validate_request(
    sheet_name: str,
    school_code: str,
    student_unique_id: str,
    updates: Mapping[str, object],
) -> tuple[str, str, dict[str, str], tuple[str, ...]]:
    if not isinstance(sheet_name, str) or not sheet_name.strip():
        raise ValueError("sheet_name")
    if len(sheet_name) > 31 or any(char in sheet_name for char in "[]:?*/\\"):
        raise ValueError("sheet_name")
    school = _required_identity(school_code, "school_code")
    uid = _required_identity(student_unique_id, "student_unique_id")
    if not isinstance(updates, Mapping) or isinstance(updates, (str, bytes)):
        raise ValueError("updates")
    if not updates:
        raise ValueError("updates_empty")
    clean: dict[str, str] = {}
    empty: list[str] = []
    for key, value in updates.items():
        if not isinstance(key, str):
            raise ValueError("column_name")
        if key == "student_unique_id":
            raise ValueError("uid_change_refused")
        if key == "school_code":
            raise ValueError("school_code_change_refused")
        if key not in FILLABLE_COLUMNS:
            raise ValueError("column_not_allowed")
        if key in clean or key in empty:
            raise ValueError("duplicate_column")
        if _is_blank(value):
            empty.append(key)
            continue
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError("invalid_value")
        if isinstance(value, float) and not value.is_integer():
            text = str(value).strip()
        elif isinstance(value, float):
            text = str(int(value))
        elif isinstance(value, int):
            text = str(value)
        else:
            text = value.strip()
        if _is_blank(text) or len(text) > 500 or any(ord(char) < 32 for char in text):
            raise ValueError("invalid_value")
        clean[key] = text
    return school, uid, clean, tuple(empty)


def _required_identity(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(label)
    text = value.strip()
    if not text or len(text) > 64:
        raise ValueError(label)
    if any(char not in _REQUEST_ID_CHARS for char in text):
        raise ValueError(label)
    return text


def _validate_request_id(request_id: str) -> None:
    if not isinstance(request_id, str):
        raise ValueError("request_id")
    if not request_id or len(request_id) > 64:
        raise ValueError("request_id")
    if any(char not in _REQUEST_ID_CHARS for char in request_id):
        raise ValueError("request_id")


def _normalize_fingerprint(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("fingerprint")
    text = value.strip().lower()
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise ValueError("fingerprint")
    return text


def _is_blank(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, float):
        if value != value:
            return True
        return False
    if isinstance(value, int):
        return False
    if isinstance(value, str):
        return value.strip().upper() in BLANK_TOKENS
    return False


def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _header_map(sheet) -> dict[str, int] | None:
    found: dict[str, int] = {}
    for (row_number, column), cell in sheet._cells.items():
        if row_number != 1 or cell.value is None:
            continue
        name = str(cell.value).strip()
        if not name:
            continue
        if name in found:
            return None
        found[name] = column
    return found


def _lock_key(lock_path: Path, request_id: str) -> tuple[str, str]:
    return (str(lock_path.resolve()).casefold(), request_id)


def _record_owned_by(payload: object, request_id: str, owner_token: str) -> bool:
    if not isinstance(payload, dict):
        return False
    return (
        payload.get("schema") == LOCK_SCHEMA
        and payload.get("request_id") == request_id
        and payload.get("owner_token") == owner_token
    )


def _metadata_complete(payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    token = payload.get("owner_token")
    hostname = payload.get("hostname")
    started = payload.get("started_at")
    process_name = payload.get("process_name")
    request_id = payload.get("request_id")
    return (
        payload.get("schema") == LOCK_SCHEMA
        and isinstance(request_id, str)
        and _request_id_ok(request_id)
        and isinstance(token, str)
        and len(token) == _OWNER_TOKEN_LENGTH
        and all(char in "0123456789abcdef" for char in token)
        and type(payload.get("pid")) is int
        and payload.get("pid") > 0
        and isinstance(process_name, str)
        and bool(process_name)
        and isinstance(hostname, str)
        and bool(hostname)
        and isinstance(started, str)
        and bool(started)
        and type(payload.get("started_ns")) is int
    )


def _request_id_ok(request_id: str) -> bool:
    try:
        _validate_request_id(request_id)
    except ValueError:
        return False
    return True


def _recovery_original_preserved() -> str:
    return (
        "The original workbook was not replaced. Keep any verified backup. "
        "Do not delete a lock unless recover_workbook_lock is called with "
        "the request id recorded in that lock."
    )


def _recovery_after_replace(backup_fingerprint: str | None) -> str:
    return (
        "The destination may already contain the replacement. "
        "Do not treat the original workbook as unchanged. "
        "Keep the verified pre-write backup. "
        "Do not restore the backup automatically. "
        "Before restoring, compare the current destination fingerprint "
        "with the backup fingerprint "
        + (backup_fingerprint or "recorded on this report")
        + ". Restore only when that comparison identifies the pre-write backup. "
        "Do not run a secondary sync."
    )


def _rejected(
    *,
    request_id: str,
    conflicts: tuple[str, ...],
    detail: str,
    rejected_fields: tuple[str, ...] = (),
    fingerprint_before: str | None = None,
    backup_path: str | None = None,
    backup_fingerprint: str | None = None,
    recovery: str | None = None,
) -> WriteReport:
    return WriteReport(
        status="rejected",
        request_id=request_id,
        verification_status="not_written",
        cells_filled=(),
        cells_skipped_populated=(),
        conflicts=conflicts,
        rejected_fields=rejected_fields,
        fingerprint_before=fingerprint_before,
        fingerprint_after=None,
        backup_path=backup_path,
        backup_fingerprint=backup_fingerprint,
        save_count=0,
        lock_released=False,
        secondary_synchronization=SECONDARY_SYNCHRONIZATION_NOT_STARTED,
        master_verified=False,
        recovery=recovery,
        detail=detail,
    )


def _failed(
    *,
    request_id: str,
    detail: str,
    recovery: str,
    fingerprint_before: str | None = None,
    fingerprint_after: str | None = None,
    backup_path: str | None = None,
    backup_fingerprint: str | None = None,
    save_count: int = 0,
    conflicts: tuple[str, ...] = (),
    master_verified: bool = False,
) -> WriteReport:
    return WriteReport(
        status="failed",
        request_id=request_id,
        verification_status="failed",
        cells_filled=(),
        cells_skipped_populated=(),
        conflicts=conflicts,
        rejected_fields=(),
        fingerprint_before=fingerprint_before,
        fingerprint_after=fingerprint_after,
        backup_path=backup_path,
        backup_fingerprint=backup_fingerprint,
        save_count=save_count,
        lock_released=False,
        secondary_synchronization=SECONDARY_SYNCHRONIZATION_NOT_STARTED,
        master_verified=master_verified,
        recovery=recovery,
        detail=detail,
    )


def _handle_invalid(handle: int | None) -> bool:
    if handle is None:
        return True
    value = int(handle)
    return value in (-1, _INVALID_HANDLE, 2**32 - 1)


def _lock_open_exclusive(path: Path) -> int:
    if _KERNEL32 is None:
        raise OSError("lock_platform")
    handle = _KERNEL32.CreateFileW(
        str(path),
        _GENERIC_READ | _GENERIC_WRITE | _DELETE,
        _FILE_SHARE_READ,
        None,
        _CREATE_NEW,
        _FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if _handle_invalid(handle):
        error = ctypes.get_last_error()
        if error in (80, 183):
            raise FileExistsError(path)
        raise ctypes.WinError(error)
    return int(handle)


def _lock_open_existing(path: Path) -> int:
    if _KERNEL32 is None:
        raise OSError("lock_platform")
    handle = _KERNEL32.CreateFileW(
        str(path),
        _GENERIC_READ | _GENERIC_WRITE | _DELETE,
        _FILE_SHARE_READ,
        None,
        _OPEN_EXISTING,
        _FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if _handle_invalid(handle):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(handle)


def _as_handle(handle: int) -> int:
    return handle


def _lock_seek_start(handle: int) -> None:
    if _KERNEL32 is None:
        raise OSError("lock_platform")
    _KERNEL32.SetFilePointer(_as_handle(handle), 0, None, _FILE_BEGIN)


def _lock_write_raw(handle: int, payload: bytes) -> None:
    if _KERNEL32 is None:
        raise OSError("lock_platform")
    written = wintypes.DWORD(0)
    buffer = ctypes.create_string_buffer(payload)
    ok = _KERNEL32.WriteFile(
        _as_handle(handle),
        buffer,
        len(payload),
        ctypes.byref(written),
        None,
    )
    if not ok or written.value != len(payload):
        raise OSError(ctypes.get_last_error() or 0, "lock write failed")


def _lock_write_record(handle: int, payload: bytes) -> None:
    _lock_seek_start(handle)
    _lock_write_raw(handle, payload)
    if _KERNEL32 is None or not _KERNEL32.SetEndOfFile(_as_handle(handle)):
        raise OSError(ctypes.get_last_error() or 0, "lock truncate failed")


def _lock_read(handle: int) -> bytes:
    if _KERNEL32 is None:
        raise OSError("lock_platform")
    _lock_seek_start(handle)
    chunks: list[bytes] = []
    while True:
        buffer = ctypes.create_string_buffer(65536)
        read = wintypes.DWORD(0)
        ok = _KERNEL32.ReadFile(
            _as_handle(handle),
            buffer,
            65536,
            ctypes.byref(read),
            None,
        )
        if not ok:
            raise OSError(ctypes.get_last_error() or 0, "lock read failed")
        if read.value == 0:
            break
        chunks.append(buffer.raw[: read.value])
    return b"".join(chunks)


def _lock_fsync(handle: int) -> None:
    if _KERNEL32 is None or not _KERNEL32.FlushFileBuffers(_as_handle(handle)):
        raise OSError(ctypes.get_last_error() or 0, "lock fsync failed")


def _lock_file_id(handle: int) -> tuple[int, int, int]:
    if _KERNEL32 is None:
        raise OSError("lock_platform")
    info = _ByHandleFileInformation()
    if not _KERNEL32.GetFileInformationByHandle(_as_handle(handle), ctypes.byref(info)):
        raise OSError(ctypes.get_last_error() or 0, "lock identity failed")
    return (
        int(info.dwVolumeSerialNumber),
        int(info.nFileIndexHigh),
        int(info.nFileIndexLow),
    )


def _lock_mark_delete(handle: int) -> None:
    if _KERNEL32 is None:
        raise OSError("lock_platform")
    info = _FileDisposition(True)
    ok = _KERNEL32.SetFileInformationByHandle(
        _as_handle(handle),
        _FILE_DISPOSITION_INFO,
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    if not ok:
        raise OSError(ctypes.get_last_error() or 0, "lock delete failed")


def _lock_close(handle: int) -> None:
    if _KERNEL32 is None:
        return
    _KERNEL32.CloseHandle(_as_handle(handle))


def _lock_discard(handle: int) -> str:
    try:
        _lock_mark_delete(handle)
        _lock_close(handle)
    except OSError as exc:
        try:
            _lock_close(handle)
        except OSError:
            pass
        return "cleanup_failed:" + exc.__class__.__name__
    return "removed"
