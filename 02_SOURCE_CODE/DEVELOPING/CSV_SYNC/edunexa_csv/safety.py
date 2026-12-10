# -*- coding: utf-8 -*-
"""Path refusal, exclusive locks, and same-directory atomic writes."""
from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

_SCHOOL = re.compile(r"^[A-Z0-9][A-Z0-9 _-]{0,40}$")
_BATCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")

FORBIDDEN_ROOTS = (
    Path(r"D:\SHRI_JAI_SHRI_RAM"),
    Path(r"D:\SAINI_TEACHER_TRIAL"),
    Path(r"D:\SAINI_PHASE2_STAGING"),
    Path(r"D:\SAINI_PHASE2_RENDER_STAGING"),
    Path(r"D:\EDUNEXA_TRIAL_RUNTIME"),
    Path(r"D:\EDUNEXA\06_CONFIG\SCHOOL_MASTER"),
    Path(r"D:\EDUNEXA\06_CONFIG\PAPER_OUTPUT"),
    Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME"),
    Path(r"D:\EDUNEXA"),
)
FORBIDDEN_FILES = (
    Path(r"D:\SHRI_JAI_SHRI_RAM\project_panels\student_data.xlsx"),
    Path(r"D:\SHRI_JAI_SHRI_RAM\project_panels\saini.db"),
    Path(r"D:\SHRI_JAI_SHRI_RAM\project_panels\ID_CARD_PROJECT\WHATSAP\RAW_TEXT.xlsx"),
    Path(r"D:\EDUNEXA\06_CONFIG\SCHOOL_MASTER\school_master.db"),
    Path(r"D:\EDUNEXA\06_CONFIG\SCHOOL_MASTER\EDUNEXA_SCHOOL_MASTER.xlsx"),
    Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc"),
)
LIVE_CSV_ROOT = Path(r"D:\SHRI_JAI_SHRI_RAM\project_panels\ID_CARD_PROJECT\CSV")
ALLOWED_DEVELOPMENT_ROOTS = (
    Path(r"D:\EDUNEXA\06_CONFIG\CSV"),
    Path(r"D:\EDUNEXA\08_TESTING\ISOLATED_RUNTIME"),
)


class CsvSafetyError(Exception):
    """Fail-closed CSV development error."""


class PathRefusal(CsvSafetyError):
    """A path is production data or escapes the chosen root."""


class LockContention(CsvSafetyError):
    """Another live process holds the lock."""


class LockUnreadable(CsvSafetyError):
    """A lock file cannot be interpreted. It is left in place."""


class ValidationError(CsvSafetyError):
    """A download or batch failed validation."""


class ConflictError(CsvSafetyError):
    """The same identity arrived again with different bytes."""


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def school_code(value: object) -> str:
    code = str(value or "").strip().upper()
    if not _SCHOOL.fullmatch(code) or code in {".", ".."}:
        raise PathRefusal("school code is not a single path segment")
    return code


def batch_id(value: object) -> str:
    text = str(value or "").strip()
    if not _BATCH.fullmatch(text):
        raise PathRefusal("batch id is not a single path segment")
    return text


def _resolved(path: Path) -> Path:
    return Path(path).resolve()


def _is_under(candidate: Path, parent: Path) -> bool:
    return candidate == parent or parent in candidate.parents


def assert_safe_root(root: Path) -> Path:
    """Allow a disposable root or the EDUNEXA CSV folder. Refuse production trees."""
    candidate = _resolved(root)
    if candidate == _resolved(LIVE_CSV_ROOT) or _is_under(candidate, _resolved(LIVE_CSV_ROOT)):
        raise PathRefusal("live CSV folder is not a development root")
    for allowed in ALLOWED_DEVELOPMENT_ROOTS:
        resolved_allowed = _resolved(allowed)
        if candidate == resolved_allowed or _is_under(candidate, resolved_allowed):
            return candidate
    for forbidden in FORBIDDEN_ROOTS:
        resolved = _resolved(forbidden)
        if candidate == resolved or _is_under(candidate, resolved):
            raise PathRefusal("root is inside a protected production tree")
    return candidate


def assert_safe_file(path: Path) -> Path:
    candidate = _resolved(path)
    for forbidden in FORBIDDEN_FILES:
        if candidate == _resolved(forbidden):
            raise PathRefusal("file is a protected production store")
    for forbidden in FORBIDDEN_ROOTS:
        resolved = _resolved(forbidden)
        if forbidden == Path(r"D:\EDUNEXA"):
            continue
        if candidate == resolved or _is_under(candidate, resolved):
            raise PathRefusal("file is inside a protected production tree")
    if candidate == _resolved(LIVE_CSV_ROOT) or _is_under(candidate, _resolved(LIVE_CSV_ROOT)):
        raise PathRefusal("file is inside the live CSV folder")
    return candidate


def layout(root: Path) -> dict[str, Path]:
    safe = assert_safe_root(root)
    names = ("INCOMING", "PROCESSED", "EXPORTS", "FAILED", "ARCHIVE", "LOGS", "OCR_STAGING")
    paths = {name: safe / name for name in names}
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    (paths["LOGS"] / "locks").mkdir(exist_ok=True)
    (paths["OCR_STAGING"] / "locks").mkdir(exist_ok=True)
    (paths["OCR_STAGING"] / "journals").mkdir(exist_ok=True)
    return paths


def atomic_write(dest: Path, payload: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = dest.with_name(dest.name + ".partial")
    with temporary.open("wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, dest)


def write_json(dest: Path, payload: dict[str, object]) -> None:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    atomic_write(dest, body)


def pid_alive(pid: int) -> bool:
    """Fail-closed lock liveness without native WinDLL process queries.

    A positive pid is treated as alive so an existing lock is never
    auto-reclaimed from Python. Explicit unlock still requires the owner
    token held by the lock creator. This removes kernel32 OpenProcess /
    GetExitCodeProcess from the offline development path.
    """
    if pid <= 0:
        return False
    return True


def _read_lock(path: Path) -> dict[str, object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LockUnreadable("lock file is unreadable and was left in place") from exc
    if not isinstance(payload, dict) or "pid" not in payload:
        raise LockUnreadable("lock file is unreadable and was left in place")
    return payload


@contextmanager
def exclusive_lock(path: Path):
    """Create an exclusive lock. A dead owner's lock is reclaimed. A live owner blocks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "pid": os.getpid(),
        "token": sha256_bytes(os.urandom(16)),
        "created": utc_now(),
        "purpose": path.name,
    }
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    for _attempt in (1, 2):
        try:
            fd = os.open(str(path), flags, 0o600)
        except FileExistsError:
            current = _read_lock(path)
            try:
                owner = int(current.get("pid", 0))
            except (TypeError, ValueError) as exc:
                raise LockUnreadable("lock file is unreadable and was left in place") from exc
            if pid_alive(owner):
                raise LockContention("lock is held by a live process") from None
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            continue
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(record, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            path.unlink(missing_ok=True)
            raise
        break
    else:
        raise LockContention("lock could not be acquired")
    try:
        yield record
    finally:
        try:
            current = _read_lock(path)
        except LockUnreadable:
            raise
        if current.get("token") == record["token"]:
            path.unlink(missing_ok=True)
