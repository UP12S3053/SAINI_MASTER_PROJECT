# -*- coding: utf-8 -*-
"""Authoritative school-account register and its administrative workbook.

The database holds password hashes. The workbook is a generated report and
never receives a password, a hash, or a session token.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook, load_workbook

from ..errors import ConflictError, ValidationError

_FOLDER = "SCHOOL" + "_MASTER"
_WORKBOOK = "EDUNEXA_" + _FOLDER + ".xlsx"
_SHEET = _FOLDER
_TEACHER_SHEET = "TEACHER_MASTER"
_HISTORY_SHEET = "LOGIN_HISTORY"
_COLUMNS = (
    "School Code",
    "School Name",
    "City",
    "Account Status",
    "Activated",
    "Password Set",
    "Created At",
    "Updated At",
    "Last Password Reset",
    "Last Login",
    "Account ID",
    "Role",
)
_TEACHER_COLUMNS = (
    "Account ID",
    "Name",
    "Role",
    "Status",
    "Password Set",
    "Created At",
    "Last Login",
    "Last Password Reset",
)
_HISTORY_COLUMNS = (
    "Event ID",
    "Occurred At",
    "Account ID",
    "Role",
    "Result",
    "Reason",
)
_EVENT_ACCOUNT = re.compile(r"[A-Z0-9]{3,12}")
_EVENT_RESULTS = frozenset({"SUCCESS", "FAILED"})
_EVENT_REASONS = frozenset({"accepted", "refused", "inactive", "expired", "unreadable", "setup"})
_FIXED = datetime(2026, 1, 1, tzinfo=timezone.utc)


def register_directory(root: Path) -> Path:
    folder = Path(root) / "06_CONFIG" / _FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "backups").mkdir(exist_ok=True)
    return folder


def open_account_register(root: Path) -> "SchoolRegister":
    folder = register_directory(root)
    return SchoolRegister(folder / "school_master.db", folder / _WORKBOOK, folder / "backups")


class SchoolRegister:
    def __init__(self, database: Path | str, workbook: Path | None = None, backups: Path | None = None) -> None:
        self.database_path = Path(database)
        self.workbook_path = Path(workbook) if workbook is not None else self.database_path.with_name(_WORKBOOK)
        self.backup_dir = Path(backups) if backups is not None else self.workbook_path.parent / "backups"
        if str(database) != ":memory:":
            self.database_path.parent.mkdir(parents=True, exist_ok=True)
            self.backup_dir.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(database, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._prepare()

    @classmethod
    def open_memory(cls) -> "SchoolRegister":
        return cls(":memory:")

    def close(self) -> None:
        self._connection.close()

    def _prepare(self) -> None:
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS schools (
                school_code TEXT PRIMARY KEY,
                school_name TEXT NOT NULL,
                city TEXT NOT NULL,
                status TEXT NOT NULL,
                activated INTEGER NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                password_reset_at TEXT,
                last_login_at TEXT
            );
            CREATE TABLE IF NOT EXISTS register_meta (
                meta_key TEXT PRIMARY KEY,
                meta_value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS teachers (
                account_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL,
                status TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                password_reset_at TEXT,
                last_login_at TEXT
            );
            CREATE TABLE IF NOT EXISTS login_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at TEXT NOT NULL,
                account_id TEXT NOT NULL,
                role TEXT NOT NULL,
                result TEXT NOT NULL,
                reason TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS customer_links (
                link_id TEXT PRIMARY KEY,
                school_code TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                replaced_by TEXT,
                last_redeemed_at TEXT
            );
            """
        )
        self._connection.commit()

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _public(self, row: sqlite3.Row) -> dict[str, object]:
        return {
            "school_code": row["school_code"],
            "school_name": row["school_name"],
            "city": row["city"],
            "status": row["status"],
            "activated": int(row["activated"]),
        }

    def _extended(self, row: sqlite3.Row) -> dict[str, object]:
        body = self._public(row)
        body.update(
            {
                "password_set": "YES" if row["password_hash"] else "NO",
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "password_reset_at": row["password_reset_at"] or "",
                "last_login_at": row["last_login_at"] or "",
            }
        )
        return body

    def insert(
        self,
        code: str,
        name: str,
        city: str,
        password_hash: str,
        status: str,
        activated: int,
    ) -> dict[str, object]:
        moment = self._now()
        try:
            self._connection.execute(
                """
                INSERT INTO schools (
                    school_code, school_name, city, status, activated, password_hash,
                    created_at, updated_at, password_reset_at, last_login_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)
                """,
                (code, name, city, status, int(activated), password_hash, moment, moment),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError("School code already exists: " + code) from exc
        self._connection.commit()
        return self.public_by_code(code)

    def preserve_missing(self, row: dict[str, object]) -> bool:
        """Insert one existing account when its code is absent. Never overwrite it."""
        code = str(row["school_code"])
        if self.secret_by_code(code) is not None:
            return False
        self.insert(
            code,
            str(row["school_name"]),
            str(row["city"]),
            str(row["password_hash"]),
            str(row["status"]),
            int(row["activated"]),
        )
        created = row.get("created_at")
        if isinstance(created, str) and created:
            self._connection.execute(
                "UPDATE schools SET created_at = ?, updated_at = ? WHERE school_code = ?",
                (created, str(row.get("updated_at") or created), code),
            )
            self._connection.commit()
        return True

    def public_rows(self) -> list[dict[str, object]]:
        query = self._connection.execute("SELECT * FROM schools ORDER BY school_code")
        return [self._public(row) for row in query]

    def search(self, text: str, status: str) -> list[dict[str, object]]:
        needle = " ".join(text.lower().split())
        wanted = status.strip().upper()
        rows = []
        for row in self._connection.execute("SELECT * FROM schools ORDER BY school_code"):
            if wanted in {"DRAFT", "ACTIVE"} and row["status"] != wanted:
                continue
            extended = self._extended(row)
            haystack = (str(extended["school_code"]) + " " + str(extended["school_name"])).lower()
            if needle and needle not in haystack:
                continue
            rows.append(extended)
        return rows

    def public_by_code(self, code: str) -> dict[str, object]:
        row = self._one(code)
        return self._public(row)

    def extended_by_code(self, code: str) -> dict[str, object] | None:
        row = self._connection.execute("SELECT * FROM schools WHERE school_code = ?", (code,)).fetchone()
        if row is None:
            return None
        return self._extended(row)

    def secret_by_code(self, code: str) -> dict[str, object] | None:
        row = self._connection.execute("SELECT * FROM schools WHERE school_code = ?", (code,)).fetchone()
        if row is None:
            return None
        return {"password_hash": row["password_hash"], **self._public(row)}

    def update_profile(self, code: str, name: str, city: str) -> dict[str, object]:
        self._one(code)
        self._connection.execute(
            "UPDATE schools SET school_name = ?, city = ?, updated_at = ? WHERE school_code = ?",
            (name, city, self._now(), code),
        )
        self._connection.commit()
        return self.public_by_code(code)

    def set_entry(self, code: str, status: str, activated: int) -> dict[str, object]:
        self._one(code)
        self._connection.execute(
            "UPDATE schools SET status = ?, activated = ?, updated_at = ? WHERE school_code = ?",
            (status, int(activated), self._now(), code),
        )
        self._connection.commit()
        return self.public_by_code(code)

    def replace_hash_for_test(self, code: str, password_hash: str) -> None:
        self._one(code)
        self._connection.execute(
            "UPDATE schools SET password_hash = ? WHERE school_code = ?",
            (password_hash, code),
        )
        self._connection.commit()

    def reset_password(self, code: str, password_hash: str) -> dict[str, object]:
        self._one(code)
        moment = self._now()
        self._connection.execute(
            """
            UPDATE schools
            SET password_hash = ?, password_reset_at = ?, updated_at = ?
            WHERE school_code = ?
            """,
            (password_hash, moment, moment, code),
        )
        self._connection.commit()
        return self.public_by_code(code)

    def mark_login(self, code: str) -> None:
        self._connection.execute(
            "UPDATE schools SET last_login_at = ? WHERE school_code = ?",
            (self._now(), code),
        )
        self._connection.commit()

    def insert_teacher(
        self,
        account_id: str,
        display_name: str,
        password_hash: str,
        status: str,
    ) -> dict[str, object]:
        moment = self._now()
        try:
            self._connection.execute(
                """
                INSERT INTO teachers (
                    account_id, display_name, role, status, password_hash,
                    created_at, updated_at, password_reset_at, last_login_at
                ) VALUES (?, ?, 'TEACHER', ?, ?, ?, ?, NULL, NULL)
                """,
                (account_id, display_name, status, password_hash, moment, moment),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError("Teacher account already exists: " + account_id) from exc
        self._connection.commit()
        return self.public_teacher(account_id)

    def teacher_rows(self) -> list[dict[str, object]]:
        query = self._connection.execute("SELECT * FROM teachers ORDER BY account_id")
        return [self._public_teacher(row) for row in query]

    def extended_teachers(self) -> list[dict[str, object]]:
        query = self._connection.execute("SELECT * FROM teachers ORDER BY account_id")
        return [self._extended_teacher(row) for row in query]

    def public_teacher(self, account_id: str) -> dict[str, object]:
        return self._public_teacher(self._teacher(account_id))

    def secret_teacher(self, account_id: str) -> dict[str, object] | None:
        row = self._connection.execute(
            "SELECT * FROM teachers WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        if row is None:
            return None
        return {"password_hash": row["password_hash"], **self._public_teacher(row)}

    def set_teacher_status(self, account_id: str, status: str) -> dict[str, object]:
        self._teacher(account_id)
        self._connection.execute(
            "UPDATE teachers SET status = ?, updated_at = ? WHERE account_id = ?",
            (status, self._now(), account_id),
        )
        self._connection.commit()
        return self.public_teacher(account_id)

    def reset_teacher_password(self, account_id: str, password_hash: str) -> dict[str, object]:
        self._teacher(account_id)
        moment = self._now()
        self._connection.execute(
            """
            UPDATE teachers
            SET password_hash = ?, password_reset_at = ?, updated_at = ?
            WHERE account_id = ?
            """,
            (password_hash, moment, moment, account_id),
        )
        self._connection.commit()
        return self.public_teacher(account_id)

    def record_login(self, account_id: str, role: str, result: str, reason: str) -> None:
        if role not in {"TEACHER", "SCHOOL"} or result not in _EVENT_RESULTS or reason not in _EVENT_REASONS:
            raise ValidationError("login event is not valid")
        self._connection.execute(
            """
            INSERT INTO login_events (occurred_at, account_id, role, result, reason)
            VALUES (?, ?, ?, ?, ?)
            """,
            (self._now(), _event_account(account_id), role, result, reason),
        )
        self._connection.commit()

    def insert_customer_link(
        self,
        link_id: str,
        school_code: str,
        token_hash: str,
        expires_at: str,
    ) -> dict[str, object]:
        moment = self._now()
        try:
            self._connection.execute(
                """
                INSERT INTO customer_links (
                    link_id, school_code, token_hash, created_at, expires_at,
                    revoked_at, replaced_by, last_redeemed_at
                ) VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL)
                """,
                (link_id, school_code, token_hash, moment, expires_at),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError("customer link already exists") from exc
        self._connection.commit()
        return self._public_link(self._link_row(link_id))

    def customer_link_by_hash(self, token_hash: str) -> dict[str, object] | None:
        row = self._connection.execute(
            "SELECT * FROM customer_links WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None:
            return None
        return self._secret_link(row)

    def customer_link_by_id(self, link_id: str) -> dict[str, object] | None:
        row = self._link_row(link_id)
        if row is None:
            return None
        return self._public_link(row)

    def revoke_customer_link(self, link_id: str, replaced_by: str = "") -> dict[str, object]:
        row = self._link_row(link_id)
        if row is None:
            raise ValidationError("customer link was not found")
        if row["revoked_at"]:
            return self._public_link(row)
        moment = self._now()
        self._connection.execute(
            "UPDATE customer_links SET revoked_at = ?, replaced_by = ? WHERE link_id = ?",
            (moment, replaced_by or None, link_id),
        )
        self._connection.commit()
        return self._public_link(self._link_row(link_id))

    def replace_customer_link(
        self,
        link_id: str,
        new_id: str,
        token_hash: str,
        expires_at: str,
    ) -> dict[str, object]:
        row = self._link_row(link_id)
        if row is None:
            raise ValidationError("customer link was not found")
        if row["revoked_at"]:
            raise ValidationError("customer link is revoked")
        moment = self._now()
        try:
            self._connection.execute("BEGIN")
            self._connection.execute(
                """
                INSERT INTO customer_links (
                    link_id, school_code, token_hash, created_at, expires_at,
                    revoked_at, replaced_by, last_redeemed_at
                ) VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL)
                """,
                (new_id, row["school_code"], token_hash, moment, expires_at),
            )
            self._connection.execute(
                "UPDATE customer_links SET revoked_at = ?, replaced_by = ? WHERE link_id = ?",
                (moment, new_id, link_id),
            )
            self._connection.commit()
        except sqlite3.IntegrityError as exc:
            self._connection.rollback()
            raise ConflictError("customer link already exists") from exc
        except Exception:
            self._connection.rollback()
            raise
        return self._public_link(self._link_row(new_id))

    def mark_customer_link_redeemed(self, link_id: str) -> None:
        self._connection.execute(
            "UPDATE customer_links SET last_redeemed_at = ? WHERE link_id = ?",
            (self._now(), link_id),
        )
        self._connection.commit()

    def customer_link_hash_for_test(self, link_id: str) -> str:
        row = self._link_row(link_id)
        if row is None:
            raise ValidationError("customer link was not found")
        return str(row["token_hash"])

    def _link_row(self, link_id: str) -> sqlite3.Row | None:
        return self._connection.execute(
            "SELECT * FROM customer_links WHERE link_id = ?",
            (link_id,),
        ).fetchone()

    def _public_link(self, row: sqlite3.Row | None) -> dict[str, object]:
        if row is None:
            raise ValidationError("customer link was not found")
        return {
            "link_id": row["link_id"],
            "school_code": row["school_code"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "revoked_at": row["revoked_at"] or "",
            "replaced_by": row["replaced_by"] or "",
            "last_redeemed_at": row["last_redeemed_at"] or "",
        }

    def _secret_link(self, row: sqlite3.Row) -> dict[str, object]:
        body = self._public_link(row)
        body["token_hash"] = row["token_hash"]
        return body

    def login_events(self) -> list[dict[str, object]]:
        query = self._connection.execute(
            "SELECT event_id, occurred_at, account_id, role, result, reason FROM login_events ORDER BY event_id"
        )
        return [
            {
                "event_id": int(row["event_id"]),
                "occurred_at": row["occurred_at"],
                "account_id": row["account_id"],
                "role": row["role"],
                "result": row["result"],
                "reason": row["reason"],
            }
            for row in query
        ]

    def export(self, *, reconcile: bool) -> dict[str, object]:
        target = self.workbook_path
        backed_up = False
        if target.exists():
            current = _sha256(target)
            recorded = self._meta("last_export_sha256")
            if recorded and current != recorded and not reconcile:
                self._backup(target)
                return {
                    "path": str(target),
                    "replaced": False,
                    "backed_up": True,
                    "rows": len(self.public_rows()),
                    "reason": "workbook has local edits",
                }
            self._backup(target)
            backed_up = True
        payload = _workbook_bytes(self.extended_teachers(), self.search("", ""), self.login_events())
        if b"pbkdf2_sha256" in payload:
            raise ValidationError("workbook contains a secret")
        partial = target.with_name(target.name + ".partial")
        partial.write_bytes(payload)
        os.replace(partial, target)
        digest = _sha256(target)
        self._set_meta("last_export_sha256", digest)
        return {
            "path": str(target),
            "replaced": True,
            "backed_up": backed_up,
            "rows": len(self.public_rows()),
            "sha256": digest,
        }

    def _teacher(self, account_id: str) -> sqlite3.Row:
        row = self._connection.execute(
            "SELECT * FROM teachers WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        if row is None:
            raise ValidationError("teacher was not found")
        return row

    def _public_teacher(self, row: sqlite3.Row) -> dict[str, object]:
        return {
            "account_id": row["account_id"],
            "display_name": row["display_name"],
            "role": row["role"],
            "status": row["status"],
        }

    def _extended_teacher(self, row: sqlite3.Row) -> dict[str, object]:
        body = self._public_teacher(row)
        body.update(
            {
                "password_set": "YES" if row["password_hash"] else "NO",
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "password_reset_at": row["password_reset_at"] or "",
                "last_login_at": row["last_login_at"] or "",
            }
        )
        return body

    def _one(self, code: str) -> sqlite3.Row:
        row = self._connection.execute("SELECT * FROM schools WHERE school_code = ?", (code,)).fetchone()
        if row is None:
            raise ValidationError("school was not found")
        return row

    def _meta(self, key: str) -> str:
        row = self._connection.execute(
            "SELECT meta_value FROM register_meta WHERE meta_key = ?",
            (key,),
        ).fetchone()
        return "" if row is None else str(row["meta_value"])

    def _set_meta(self, key: str, value: str) -> None:
        self._connection.execute(
            """
            INSERT INTO register_meta (meta_key, meta_value) VALUES (?, ?)
            ON CONFLICT(meta_key) DO UPDATE SET meta_value = excluded.meta_value
            """,
            (key, value),
        )
        self._connection.commit()

    def _backup(self, target: Path) -> None:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination = self.backup_dir / f"register-{stamp}.xlsx"
        shutil.copy2(target, destination)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _event_account(value: str) -> str:
    code = "".join(str(value).split()).upper()
    if _EVENT_ACCOUNT.fullmatch(code):
        return code
    return "(none)"


def _workbook_bytes(
    teachers: list[dict[str, object]],
    schools: list[dict[str, object]],
    events: list[dict[str, object]],
) -> bytes:
    book = Workbook()
    teacher_sheet = book.active
    teacher_sheet.title = _TEACHER_SHEET
    teacher_sheet.append(list(_TEACHER_COLUMNS))
    for row in teachers:
        teacher_sheet.append(
            [
                row["account_id"],
                row["display_name"],
                row["role"],
                row["status"],
                row["password_set"],
                row["created_at"],
                row["last_login_at"],
                row["password_reset_at"],
            ]
        )
    school_sheet = book.create_sheet(_SHEET)
    school_sheet.append(list(_COLUMNS))
    for row in schools:
        school_sheet.append(
            [
                row["school_code"],
                row["school_name"],
                row["city"],
                row["status"],
                int(row["activated"]),
                row["password_set"],
                row["created_at"],
                row["updated_at"],
                row["password_reset_at"],
                row["last_login_at"],
                row["school_code"],
                "SCHOOL",
            ]
        )
    history = book.create_sheet(_HISTORY_SHEET)
    history.append(list(_HISTORY_COLUMNS))
    for row in events:
        history.append(
            [
                int(row["event_id"]),
                row["occurred_at"],
                row["account_id"],
                row["role"],
                row["result"],
                row["reason"],
            ]
        )
    book.active = school_sheet
    book.properties.creator = "EDUNEXA"
    book.properties.created = _FIXED
    book.properties.modified = _FIXED
    from io import BytesIO
    import zipfile

    raw = BytesIO()
    book.save(raw)
    stable = BytesIO()
    with zipfile.ZipFile(BytesIO(raw.getvalue())) as source, zipfile.ZipFile(stable, "w") as output:
        for info in source.infolist():
            info.date_time = (2026, 1, 1, 0, 0, 0)
            output.writestr(info, source.read(info.filename))
    return stable.getvalue()


def workbook_codes(path: Path) -> list[str]:
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book[_SHEET]
        values = []
        for index, row in enumerate(sheet.iter_rows(values_only=True)):
            if index == 0:
                continue
            if row and row[0]:
                values.append(str(row[0]))
        return values
    finally:
        book.close()
