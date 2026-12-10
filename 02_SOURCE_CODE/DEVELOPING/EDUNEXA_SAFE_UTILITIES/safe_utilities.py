# -*- coding: utf-8 -*-
"""Isolated, read-only utilities transferred from the R23 development launcher.

No database access, student-record writes, enrollment, promotion, or legacy
program execution is performed by this module.
"""

import csv
from pathlib import Path
import openpyxl


class IdentityError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def read_table(path):
    """Read CSV/XLSX files only from the fixed APPROVED_INPUTS directory."""
    try:
        module_root = Path(__file__).resolve().parent
        expected_root = module_root / "APPROVED_INPUTS"

        def is_reparse(item):
            junction_check = getattr(item, "is_junction", lambda: False)
            return item.is_symlink() or junction_check()

        if is_reparse(expected_root):
            raise IdentityError("table_path_refused")

        approved_root = expected_root.resolve(strict=True)
        if approved_root != expected_root.resolve() or not approved_root.is_dir():
            raise IdentityError("table_path_refused")

        raw_path = str(path)
        if raw_path.replace("/", "\\").startswith("\\\\"):
            raise IdentityError("table_path_refused")

        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = approved_root / candidate

        resolved = candidate.resolve(strict=True)
        resolved.relative_to(approved_root)

        if resolved == approved_root or not resolved.is_file():
            raise IdentityError("table_path_refused")

        current = candidate
        while True:
            if is_reparse(current):
                raise IdentityError("table_path_refused")
            if current.resolve(strict=True) == approved_root:
                break
            if current.parent == current:
                raise IdentityError("table_path_refused")
            current = current.parent

        if resolved.suffix.lower() == ".csv":
            with resolved.open(newline="", encoding="utf-8") as handle:
                return list(csv.DictReader(handle))

        if resolved.suffix.lower() == ".xlsx":
            book = openpyxl.load_workbook(resolved, read_only=True, data_only=True)
            try:
                sheet = book.active
                rows = list(sheet.iter_rows(values_only=True))
            finally:
                book.close()
            if not rows:
                return []
            header = [
                str(cell).strip() if cell is not None else ""
                for cell in rows[0]
            ]
            parsed = []
            for raw in rows[1:]:
                if raw is None or all(
                    cell is None or str(cell).strip() == "" for cell in raw
                ):
                    continue
                parsed.append({
                    header[index]: (
                        "" if index >= len(raw) or raw[index] is None
                        else raw[index]
                    )
                    for index in range(len(header))
                })
            return parsed

        raise IdentityError("table_invalid")

    except IdentityError:
        raise
    except (OSError, RuntimeError, ValueError):
        raise IdentityError("table_path_refused")

def roll_number(value):
    if isinstance(value, bool):
        raise IdentityError("roll_invalid")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    raise IdentityError("roll_invalid")


def prepare_generator_input(created, raw):
    return {
        "school_code": created["school_code"],
        "student_unique_id": created["visible_id"],
        "student_name": created["student_name"],
        "father_name": created["father_name"],
        "class": created["class_name"],
        "roll_number": created["roll_number"],
        "STUDENT_PHOTO_PATH": created.get("photo_path") or "",
        "mob_number": str(raw.get("mob_number") or ""),
        "address": str(raw.get("address") or ""),
    }

def consume_generator_input(row, allowed_photo_root):
    """Validate generator fields and reject symlink/junction photo paths."""
    consumed = {
        "student_unique_id": row.get("student_unique_id", "Unknown"),
        "student_name": str(row.get("student_name", "")),
        "father_name": str(row.get("father_name", "")),
        "class": str(row.get("class", "")),
        "roll_number": str(row.get("roll_number", "")),
        "school_code": str(row.get("school_code", "")).strip(),
        "photo": str(row.get("STUDENT_PHOTO_PATH", "") or row.get("OK", "")).strip(),
        "mob_number": str(row.get("mob_number", "")),
        "address": str(row.get("address", "")),
    }
    if not consumed["student_unique_id"] or consumed["student_unique_id"] == "Unknown":
        raise IdentityError("generator_id_missing")

    def is_reparse(item):
        try:
            junction_check = getattr(item, "is_junction", lambda: False)
            return item.is_symlink() or junction_check()
        except OSError:
            return True

    try:
        module_root = Path(__file__).resolve().parent
        approved_expected = module_root / "APPROVED_PHOTOS"
        supplied_root = Path(allowed_photo_root)

        if not supplied_root.is_absolute() or supplied_root != approved_expected:
            raise IdentityError("photo_root_refused")
        if is_reparse(approved_expected):
            raise IdentityError("photo_root_refused")

        approved_root = approved_expected.resolve(strict=True)
        if approved_root != approved_expected or not approved_root.is_dir():
            raise IdentityError("photo_root_refused")
    except IdentityError:
        raise
    except (OSError, RuntimeError, ValueError):
        raise IdentityError("photo_root_refused")

    photo = consumed["photo"]
    if photo:
        if photo.replace("/", "\\").startswith("\\\\"):
            raise IdentityError("generator_photo_refused")

        candidate = Path(photo)
        if not candidate.is_absolute():
            candidate = approved_root / candidate

        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(approved_root)
            if not resolved.is_file():
                raise IdentityError("generator_photo_missing")

            current = candidate
            while True:
                if is_reparse(current):
                    raise IdentityError("generator_photo_refused")
                if current.resolve(strict=True) == approved_root:
                    break
                if current.parent == current:
                    raise IdentityError("generator_photo_refused")
                current = current.parent
        except IdentityError:
            raise
        except (OSError, RuntimeError, ValueError):
            raise IdentityError("generator_photo_refused")

        try:
            from PIL import Image
            with Image.open(resolved) as image:
                image.load()
                consumed["photo_size"] = image.size
        except Exception as exc:
            raise IdentityError("generator_photo_invalid") from exc

        consumed["photo"] = str(resolved)

    return consumed

def summary_line(item):
    """Format one teacher-visible result without exposing private identity keys."""
    if item.get("visible_id"):
        return f"{item['visible_id']} — {item['message']}"
    return item.get("message", "")


def reject_private_text(text):
    """Refuse output containing a private permanent identity key."""
    if "permanent_key" in str(text):
        raise IdentityError("key_leak_blocked")


def owner_from_identity(recorded, current):
    """Decide process identity liveness without signaling another process."""
    if current is None:
        return False
    if current == "unknown":
        return True
    recorded = str(recorded or "")
    if recorded and recorded != current:
        return False
    return True


def windows_identity_from_probe(opened, exit_code, creation, error):
    """Map a non-blocking Windows process query to an identity token."""
    error_invalid_parameter = 87
    still_active = 259
    if not opened:
        if error == error_invalid_parameter:
            return None
        return "unknown"
    if exit_code is None or creation is None:
        return "unknown"
    if int(exit_code) != still_active:
        return None
    return str(int(creation))


def canonical_class(value):
    """Normalize only the exact class tokens approved by the R23 contract."""
    tokens = {
        "NUR": "NUR", "NURSERY": "NUR", "LKG": "LKG", "UKG": "UKG",
        "I": "I", "1": "I", "II": "II", "2": "II",
        "III": "III", "3": "III", "IV": "IV", "4": "IV",
        "V": "V", "5": "V", "VI": "VI", "6": "VI",
        "VII": "VII", "7": "VII", "VIII": "VIII", "8": "VIII",
        "IX": "IX", "9": "IX", "X": "X", "10": "X",
        "XI": "XI", "11": "XI", "XII": "XII", "12": "XII"
    }
    token = str(value).strip()
    if token != value or token not in tokens:
        raise IdentityError("class_not_exact")
    return tokens[token]


def validate_session_start(session):
    """Validate a consecutive academic session such as 2026_27."""
    if not isinstance(session, str):
        raise IdentityError("session_invalid")
    if len(session) != 7 or session[4] != "_":
        raise IdentityError("session_invalid")
    year_text, end_text = session.split("_")
    if not year_text.isdigit() or len(year_text) != 4:
        raise IdentityError("session_invalid")
    if not end_text.isdigit() or len(end_text) != 2:
        raise IdentityError("session_invalid")
    start = int(year_text)
    end = int(end_text)
    if end != (start + 1) % 100:
        raise IdentityError("session_invalid")
    return start


def validate_school_code(value):
    """Validate a school code and refuse R23-protected school codes."""
    blocked = {"BSM", "NBFP", "SDV", "STVN", "BVM"}
    school = str(value).strip()
    if school != value or not (2 <= len(school) <= 6):
        raise IdentityError("school_invalid")
    if not all("A" <= char <= "Z" for char in school):
        raise IdentityError("school_invalid")
    if school in blocked:
        raise IdentityError("live_school_refused")
    return school


def identity_roll_number(value):
    """Strict R23 identity-engine roll validation; integers only."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise IdentityError("roll_invalid")
    return value



def teacher_view(record):
    """Return a teacher-safe record without exposing permanent identity keys."""
    secret = str(record.get("permanent_key") or "")
    visible = {}
    for key, value in record.items():
        if key == "permanent_key":
            continue
        if secret and secret in str(value):
            raise IdentityError("key_leak_blocked")
        visible[key] = value
    return visible


def validate_issue_allowed(klass, number):
    """Apply R23 roll limits while keeping Nursery, LKG and UKG issuance closed."""
    klass = canonical_class(klass)
    number = identity_roll_number(number)
    if number < 1 or number > 999:
        raise IdentityError("roll_out_of_range")
    if klass in {"NUR", "LKG", "UKG"}:
        raise IdentityError("roll_limit_pending_user_approval")
    return True


# R23 path-security helpers adapted for isolated EDUNEXA DEVELOPMENT use.
import os as _path_os
import re as _path_re

_PATH_SIMPLE_NAME = _path_re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\Z")
_PATH_REPARSE = 0x400


def assert_simple_filename(value):
    """Accept only one simple filename, never a path."""
    if not isinstance(value, str) or value == "" or value != value.strip():
        raise IdentityError("photo_name_refused")
    if value in {".", ".."} or ".." in value:
        raise IdentityError("photo_name_refused")
    if any(mark in value for mark in ("/", "\\", ":", "\x00")):
        raise IdentityError("photo_name_refused")
    if value.lower().startswith("\\\\") or value.startswith("//"):
        raise IdentityError("photo_name_refused")
    if Path(value).is_absolute() or Path(value).name != value:
        raise IdentityError("photo_name_refused")
    if _PATH_SIMPLE_NAME.fullmatch(value) is None:
        raise IdentityError("photo_name_refused")


def interpret_file_attributes(attrs):
    """Fail closed for missing or indeterminate Windows file attributes."""
    if attrs is None:
        raise OSError("reparse_check_indeterminate")
    value = int(attrs) & 0xFFFFFFFF
    if value == 0xFFFFFFFF:
        raise OSError("reparse_check_indeterminate")
    return bool(value & _PATH_REPARSE)


def _contained(path, root):
    """Check resolved containment; pair with reparse-chain checks for security."""
    try:
        resolved_path = Path(path).resolve()
        resolved_root = Path(root).resolve()
        resolved_path.relative_to(resolved_root)
        return True
    except (OSError, RuntimeError, ValueError):
        return False


def _reject_unc(path, code):
    """Reject Windows UNC paths."""
    text = str(path).replace("/", "\\")
    if text.startswith("\\\\"):
        raise IdentityError(code)


def _is_reparse_point(path, code, platform=None):
    """Detect symlinks and Windows reparse points; fail closed on indeterminate checks."""
    path = Path(path)
    try:
        if path.is_symlink():
            return True

        junction_check = getattr(path, "is_junction", None)
        if callable(junction_check) and junction_check():
            return True

        system = _path_os.name if platform is None else platform
        if system != "nt" or not path.exists():
            return False

        return _windows_reparse_attribute(path)

    except Exception as exc:
        raise IdentityError(code) from exc


def _windows_reparse_attribute(path):
    """Read the Windows reparse attribute without following the target."""
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_attributes = kernel.GetFileAttributesW
    get_attributes.argtypes = [ctypes.c_wchar_p]
    get_attributes.restype = ctypes.c_uint32

    attrs = get_attributes(str(path))
    if int(attrs) & 0xFFFFFFFF == 0xFFFFFFFF:
        raise OSError(ctypes.get_last_error(), "reparse_check_indeterminate")

    return interpret_file_attributes(attrs)


def _reject_reparse_chain(path, stop_at, code):
    """Reject reparse points and require the inspected chain to reach stop_at."""
    if not _contained(path, stop_at):
        raise IdentityError(code)

    try:
        stop = Path(stop_at).resolve(strict=True)
        current = Path(path)
        seen = set()

        while current not in seen:
            seen.add(current)

            if _is_reparse_point(current, code):
                raise IdentityError(code)

            current_resolved = current.resolve(strict=True)
            if current_resolved == stop:
                return True

            if current == current.parent:
                break

            current = current.parent

    except IdentityError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise IdentityError(code) from exc

    raise IdentityError(code)
