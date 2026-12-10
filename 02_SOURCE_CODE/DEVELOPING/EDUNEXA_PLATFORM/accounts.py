# -*- coding: utf-8 -*-
"""Synthetic school accounts, subject drafts, and the signed-in profile.

Nothing in this module opens a database file. A new school stays DRAFT and
cannot enter. Password hashes are stored and are never placed in a response.

The legacy portal function created a session after a correct password without
checking DRAFT. This module follows the feature register and the acceptance
rule that a DRAFT school cannot enter. That difference is intentional.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from html import escape
from threading import Lock

from flask import Flask, jsonify, redirect, request, session

from .auth import begin_school_session, new_session_token, require_csrf, require_school, require_teacher, tokens_match
from .contracts import (
    draft_state,
    is_blank,
    keep_existing_on_blank,
    reject_untrusted_paths,
)
from .errors import AuthorizationError, ConflictError, ValidationError
from .logging_setup import log_event
from .pages import json_error, presented_token, shell, wants_json
from .school_register.register import SchoolRegister
from .subject_drafts import EnrollmentDrafts

_FROZEN = frozenset({"status", "activated", "password", "password_hash"})
_PASSWORD_ROUNDS = 200000
_DUMMY_HASH = "pbkdf2_sha256$200000$" + ("ab" * 16) + "$" + ("cd" * 32)
_LABEL = re.compile(r"[A-Za-z0-9 .,'-]{1,40}")


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PASSWORD_ROUNDS)
    return "pbkdf2_sha256$" + str(_PASSWORD_ROUNDS) + "$" + salt.hex() + "$" + digest.hex()


def password_matches(stored: str, password: str) -> bool:
    if not isinstance(password, str) or not password.isascii():
        return False
    parts = str(stored).split("$")
    if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
        return False
    try:
        rounds = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = parts[3]
        if rounds != _PASSWORD_ROUNDS or len(expected) != 64:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


def _public_school(row: dict[str, object]) -> dict[str, object]:
    return {
        "school_code": row["school_code"],
        "school_name": row["school_name"],
        "city": row["city"],
        "status": row["status"],
        "activated": row["activated"],
    }


class AccountStore:
    def __init__(self, register: SchoolRegister | None = None) -> None:
        self._lock = Lock()
        self._register = register if register is not None else SchoolRegister.open_memory()
        self._enrollments = EnrollmentDrafts()

    def create_school(self, name: str, city: str, school_code: str, password: str) -> dict[str, object]:
        school_name = " ".join(name.split())
        city_name = " ".join(city.split())
        if len(school_name) < 3 or len(city_name) < 2:
            raise ValidationError("School name and city are required")
        if not password.isascii() or len(password) < 8:
            raise ValidationError("Password must be at least 8 English letters or digits")
        with self._lock:
            existing = {str(row["school_code"]) for row in self._register.public_rows()}
            code = school_code.strip().upper() or _suggest_code(school_name, city_name, existing)
            if not re.fullmatch(r"[A-Z0-9]{3,12}", code):
                raise ValidationError("School code must be 3 to 12 letters or digits")
            state = draft_state()
            public = self._register.insert(
                code,
                school_name,
                city_name,
                hash_password(password),
                str(state["status"]),
                int(state["activated"]),
            )
            self._refresh_report()
        log_event("school_created")
        return public

    def list_schools(self) -> list[dict[str, object]]:
        with self._lock:
            return self._register.public_rows()

    def search_schools(self, text: str, status: str) -> list[dict[str, object]]:
        with self._lock:
            return self._register.search(text, status)

    def school_details(self, school_code: str) -> dict[str, object] | None:
        with self._lock:
            return self._register.extended_by_code(school_code.strip().upper())

    def workbook_path(self) -> str:
        return str(self._register.workbook_path)

    def export_register(self, *, reconcile: bool) -> dict[str, object]:
        with self._lock:
            return self._register.export(reconcile=reconcile)

    def authenticate(self, school_code: str, password: str) -> str:
        code = (school_code or "").strip().upper()
        with self._lock:
            row = self._register.secret_by_code(code)
            if row is None:
                password_matches(_DUMMY_HASH, password or "invalid")
                self._register.record_login(code, "SCHOOL", "FAILED", "refused")
                self._refresh_report()
                return "refused"
            if not password_matches(str(row["password_hash"]), password or ""):
                self._register.record_login(code, "SCHOOL", "FAILED", "refused")
                self._refresh_report()
                return "refused"
            if row["status"] == "DRAFT" or row["activated"] != 1:
                self._register.record_login(code, "SCHOOL", "FAILED", "inactive")
                self._refresh_report()
                return "inactive"
            self._register.mark_login(code)
            self._register.record_login(code, "SCHOOL", "SUCCESS", "accepted")
            self._refresh_report()
            return "ok"

    def public_school(self, school_code: str) -> dict[str, object] | None:
        with self._lock:
            row = self._register.secret_by_code(school_code)
            if row is None:
                return None
            row.pop("password_hash", None)
            return row

    def entry_allowed(self, school_code: str) -> bool:
        with self._lock:
            row = self._register.secret_by_code(school_code)
            return bool(row) and row["status"] != "DRAFT" and row["activated"] == 1

    def update_school(self, school_code: str, payload: dict[str, object]) -> dict[str, object]:
        if not school_can_write(school_code, payload):
            raise AuthorizationError("cannot change another school")
        frozen = _FROZEN.intersection(payload)
        if frozen:
            raise ValidationError("field cannot be changed")
        with self._lock:
            row = self._register.secret_by_code(school_code)
            if row is None:
                raise AuthorizationError("school session required")
            name = keep_existing_on_blank(row["school_name"], payload.get("school_name", None))
            city = keep_existing_on_blank(row["city"], payload.get("city", None))
            if "school_name" in payload and not is_blank(payload.get("school_name")):
                name = " ".join(str(name).split())
                if len(name) < 3:
                    raise ValidationError("School name and city are required")
            if "city" in payload and not is_blank(payload.get("city")):
                city = " ".join(str(city).split())
                if len(str(city)) < 2:
                    raise ValidationError("School name and city are required")
            saved = self._register.update_profile(school_code, str(name), str(city))
            self._refresh_report()
            return saved

    def allow_entry_for_synthetic_test(self, school_code: str) -> None:
        """Open one synthetic school for a test. No route calls this method."""
        with self._lock:
            self._register.set_entry(school_code, "ACTIVE", 1)

    def authorize_portal_entry(self, school_code: str) -> dict[str, object]:
        """Staff opens portal entry. This does not authorize printing or dispatch."""
        code = (school_code or "").strip().upper()
        with self._lock:
            if self._register.secret_by_code(code) is None:
                raise ValidationError("school was not found")
            saved = self._register.set_entry(code, "ACTIVE", 1)
            self._refresh_report()
            return saved

    def reset_school_password(self, school_code: str, password: str) -> dict[str, object]:
        code = (school_code or "").strip().upper()
        if not password.isascii() or len(password) < 8:
            raise ValidationError("Password must be at least 8 English letters or digits")
        with self._lock:
            if self._register.secret_by_code(code) is None:
                raise ValidationError("school was not found")
            saved = self._register.reset_password(code, hash_password(password))
            self._refresh_report()
        log_event("school_password_reset", school_code=code)
        return saved

    def deactivate_school(self, school_code: str) -> dict[str, object]:
        """Keep the school row and close its sign-in. The row is not deleted."""
        code = (school_code or "").strip().upper()
        with self._lock:
            if self._register.secret_by_code(code) is None:
                raise ValidationError("school was not found")
            saved = self._register.set_entry(code, "INACTIVE", 0)
            self._refresh_report()
        log_event("school_deactivated", school_code=code)
        return saved

    def create_teacher(self, name: str, password: str, account_id: str = "") -> dict[str, object]:
        display_name = " ".join(name.split())
        if len(display_name) < 3:
            raise ValidationError("Teacher name is required")
        if not password.isascii() or len(password) < 8:
            raise ValidationError("Password must be at least 8 English letters or digits")
        with self._lock:
            existing = {str(row["account_id"]) for row in self._register.teacher_rows()}
            code = account_id.strip().upper() or _suggest_teacher_id(existing)
            if code == "TRIAL" or not re.fullmatch(r"[A-Z0-9]{3,12}", code):
                raise ValidationError("Teacher account id must be 3 to 12 letters or digits")
            state = draft_state()
            saved = self._register.insert_teacher(
                code,
                display_name,
                hash_password(password),
                str(state["status"]),
            )
            self._refresh_report()
        log_event("teacher_created", account_id=code)
        return saved

    def list_teachers(self) -> list[dict[str, object]]:
        with self._lock:
            return self._register.extended_teachers()

    def activate_teacher(self, account_id: str) -> dict[str, object]:
        code = (account_id or "").strip().upper()
        with self._lock:
            if self._register.secret_teacher(code) is None:
                raise ValidationError("teacher was not found")
            saved = self._register.set_teacher_status(code, "ACTIVE")
            self._refresh_report()
        log_event("teacher_activated", account_id=code)
        return saved

    def deactivate_teacher(self, account_id: str) -> dict[str, object]:
        """Keep the teacher row and mark it inactive. The row is not deleted."""
        code = (account_id or "").strip().upper()
        with self._lock:
            if self._register.secret_teacher(code) is None:
                raise ValidationError("teacher was not found")
            saved = self._register.set_teacher_status(code, "INACTIVE")
            self._refresh_report()
        log_event("teacher_deactivated", account_id=code)
        return saved

    def reset_teacher_password(self, account_id: str, password: str) -> dict[str, object]:
        code = (account_id or "").strip().upper()
        if not password.isascii() or len(password) < 8:
            raise ValidationError("Password must be at least 8 English letters or digits")
        with self._lock:
            if self._register.secret_teacher(code) is None:
                raise ValidationError("teacher was not found")
            saved = self._register.reset_teacher_password(code, hash_password(password))
            self._refresh_report()
        log_event("teacher_password_reset", account_id=code)
        return saved

    def record_trial_login(self, result: str, reason: str) -> None:
        """Record the trial sign-in. This does not create a teacher account."""
        with self._lock:
            self._register.record_login("TRIAL", "TEACHER", result, reason)
            self._refresh_report()

    def login_history(self) -> list[dict[str, object]]:
        with self._lock:
            return self._register.login_events()

    def stored_teacher_hash_for_test(self, account_id: str) -> str:
        row = self._register.secret_teacher(account_id)
        if row is None:
            raise KeyError(account_id)
        return str(row["password_hash"])

    def preserve_account(self, row: dict[str, object]) -> bool:
        """Keep an existing account row. A present code is left unchanged."""
        with self._lock:
            return self._register.preserve_missing(row)

    def stored_password_hash_for_test(self, school_code: str) -> str:
        row = self._register.secret_by_code(school_code)
        if row is None:
            raise KeyError(school_code)
        return str(row["password_hash"])

    def replace_stored_hash_for_test(self, school_code: str, password_hash: str) -> None:
        with self._lock:
            self._register.replace_hash_for_test(school_code, password_hash)

    def _refresh_report(self) -> None:
        if str(self._register.database_path) == ":memory:":
            return
        self._register.export(reconcile=False)

    def create_enrollment(
        self,
        payload: dict[str, object],
        owner: str,
        template_root: str | None = None,
    ) -> dict[str, object]:
        return self._enrollments.create(payload, owner, template_root)

    def list_enrollments(self, owner: str) -> list[dict[str, object]]:
        return self._enrollments.visible(owner)

    def get_enrollment(self, owner: str, draft_id: int) -> dict[str, object] | None:
        return self._enrollments.get(owner, draft_id)

    def update_enrollment(
        self,
        owner: str,
        draft_id: int,
        payload: dict[str, object],
    ) -> dict[str, object] | None:
        return self._enrollments.update(owner, draft_id, payload)


def school_can_write(session_school: str, payload: dict[str, object]) -> bool:
    requested = payload.get("school_code")
    if is_blank(requested):
        return True
    return str(requested).strip().upper() == session_school


def _suggest_teacher_id(existing: set[str]) -> str:
    number = 1
    while True:
        code = f"TCH{number:03d}"
        if code not in existing and code != "TRIAL":
            return code
        number += 1


def _suggest_code(school_name: str, city: str, existing: set[str]) -> str:
    words = re.findall(r"[A-Za-z0-9]+", school_name + " " + city)
    base = "".join(word[0] for word in words).upper()[:8] or "SCH"
    code = base
    number = 1
    while code in existing:
        code = base + str(number)
        number += 1
    return code


def _register_page(app: Flask) -> str:
    store = _store(app)
    text = request.args.get("q", "")
    status = request.args.get("status", "")
    selected = request.args.get("school", "").strip().upper()
    rows = store.search_schools(text, status)
    listing = "".join(
        "<tr>"
        f"<td><a href=\"/admin/school-register?school={escape(str(row['school_code']))}\">"
        f"{escape(str(row['school_code']))}</a></td>"
        f"<td>{escape(str(row['school_name']))}</td>"
        f"<td>{escape(str(row['city']))}</td>"
        f"<td>{escape(str(row['status']))}</td>"
        f"<td>{int(row['activated'])}</td>"
        f"<td>{escape(str(row['password_set']))}</td>"
        "</tr>"
        for row in rows
    ) or "<tr><td colspan=\"6\">No schools match this search.</td></tr>"
    detail = store.school_details(selected) if selected else None
    detail_html = "<p>Select a school code to see its register row.</p>"
    if detail is not None:
        detail_html = (
            f"<h2>{escape(str(detail['school_code']))}</h2>"
            f"<p>Name {escape(str(detail['school_name']))}. City {escape(str(detail['city']))}. "
            f"Status {escape(str(detail['status']))}. Activated {int(detail['activated'])}. "
            f"Password set {escape(str(detail['password_set']))}.</p>"
            f"<p>Created {escape(str(detail['created_at']))}. Updated {escape(str(detail['updated_at']))}. "
            f"Last password reset {escape(str(detail['password_reset_at']) or 'none')}. "
            f"Last login {escape(str(detail['last_login_at']) or 'none')}.</p>"
            + (
                '<form class="stack" method="post" action="/admin/school-register/activate">'
                f"{_csrf_field()}<input type=\"hidden\" name=\"school_code\" value=\"{escape(str(detail['school_code']))}\">"
                "<p>Activation lets this school sign in. It does not start printing or dispatch.</p>"
                '<button type="submit">Activate school</button></form>'
                if detail["status"] != "ACTIVE"
                else "<p>Portal entry is already active.</p>"
            )
            + (
                '<form class="stack" method="post" action="/admin/school-register/deactivate">'
                f"{_csrf_field()}<input type=\"hidden\" name=\"school_code\" value=\"{escape(str(detail['school_code']))}\">"
                "<p>Deactivation keeps this school and closes its sign-in.</p>"
                '<button type="submit">Deactivate school</button></form>'
                if detail["status"] != "INACTIVE"
                else "<p>This school is inactive.</p>"
            )
            + '<form class="stack" method="post" action="/admin/school-register/password">'
            f"{_csrf_field()}<input type=\"hidden\" name=\"school_code\" value=\"{escape(str(detail['school_code']))}\">"
            '<label for="new_password">New password</label>'
            '<input id="new_password" name="password" type="password" autocomplete="new-password">'
            '<button type="submit">Reset password</button></form>'
        )
    elif selected:
        detail_html = "<p>That school code is not in the register.</p>"
    body = (
        f"<p>Common workbook: {escape(store.workbook_path())}</p>"
        "<p>The workbook is a report. It does not store a password or a password hash.</p>"
        '<form method="get" action="/admin/school-register">'
        '<label for="q">School code or name</label><input id="q" name="q" value="'
        f'{escape(text)}">'
        '<label for="status">Status</label><select id="status" name="status">'
        f'<option value="">All</option>'
        f'<option value="DRAFT"{" selected" if status.upper() == "DRAFT" else ""}>DRAFT</option>'
        f'<option value="ACTIVE"{" selected" if status.upper() == "ACTIVE" else ""}>ACTIVE</option>'
        "</select><button type=\"submit\">Search</button></form>"
        "<table class=\"portal-table\"><thead><tr><th>School Code</th><th>School Name</th>"
        f"<th>City</th><th>Account Status</th><th>Activated</th><th>Password Set</th></tr></thead>"
        f"<tbody>{listing}</tbody></table>{detail_html}"
        f"{_teacher_section(store)}"
        '<form method="post" action="/admin/school-register/export">'
        f"{_csrf_field()}"
        '<label for="reconcile">Replace a locally edited workbook after backup</label>'
        '<select id="reconcile" name="reconcile"><option value="no">No</option>'
        '<option value="yes">Yes, reconcile</option></select>'
        '<button type="submit">Refresh common Excel register</button></form>'
    )
    return shell("School Master Register", body, csrf=str(session.get("edunexa_csrf", "")), mode="teacher")


def _teacher_section(store: AccountStore) -> str:
    rows = store.list_teachers()
    listing = "".join(
        "<tr>"
        f"<td>{escape(str(row['account_id']))}</td>"
        f"<td>{escape(str(row['display_name']))}</td>"
        f"<td>{escape(str(row['role']))}</td>"
        f"<td>{escape(str(row['status']))}</td>"
        f"<td>{escape(str(row['password_set']))}</td>"
        "</tr>"
        for row in rows
    ) or "<tr><td colspan=\"5\">No teacher accounts registered.</td></tr>"
    return (
        "<h2>Teacher accounts</h2>"
        "<p>A teacher account is a register record. The trial sign-in password is separate and is not stored here.</p>"
        "<table class=\"portal-table\"><thead><tr><th>Account ID</th><th>Name</th><th>Role</th>"
        f"<th>Status</th><th>Password Set</th></tr></thead><tbody>{listing}</tbody></table>"
        '<form class="stack" method="post" action="/admin/teachers">'
        f"{_csrf_field()}"
        '<label for="teacher_name">Teacher name</label><input id="teacher_name" name="display_name">'
        '<label for="teacher_account">Account ID</label><input id="teacher_account" name="account_id">'
        '<label for="teacher_password">Password</label>'
        '<input id="teacher_password" name="password" type="password" autocomplete="new-password">'
        '<button type="submit">Register teacher</button></form>'
        '<form class="stack" method="post" action="/admin/teachers/activate">'
        f"{_csrf_field()}"
        '<label for="activate_teacher">Account ID</label><input id="activate_teacher" name="account_id">'
        '<button type="submit">Activate teacher</button></form>'
        '<form class="stack" method="post" action="/admin/teachers/deactivate">'
        f"{_csrf_field()}"
        '<label for="deactivate_teacher">Account ID</label><input id="deactivate_teacher" name="account_id">'
        '<button type="submit">Deactivate teacher</button></form>'
        '<form class="stack" method="post" action="/admin/teachers/password">'
        f"{_csrf_field()}"
        '<label for="reset_teacher">Account ID</label><input id="reset_teacher" name="account_id">'
        '<label for="reset_teacher_password">New password</label>'
        '<input id="reset_teacher_password" name="password" type="password" autocomplete="new-password">'
        '<button type="submit">Reset teacher password</button></form>'
    )


def _csrf_field() -> str:
    token = str(session.get("edunexa_csrf", ""))
    return f'<input type="hidden" name="csrf_token" value="{escape(token)}">'


def _store(app: Flask) -> AccountStore:
    return app.config["EDUNEXA_ACCOUNTS"]


def _teacher_write() -> None:
    require_teacher(session)
    require_csrf(session, presented_token(request))


def _payload() -> dict[str, object]:
    if request.is_json or request.path.startswith("/api/"):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise ValidationError("invalid payload")
        return body
    return {key: request.form.get(key, "") for key in request.form}


def register(app: Flask) -> None:
    @app.get("/admin/schools")
    def schools_page():
        try:
            require_teacher(session)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        rows = _store(app).list_schools()
        listing = (
            "<ul class='clean'>"
            + "".join(
                f"<li>{escape(str(item['school_code']))} {escape(str(item['school_name']))} "
                f"{escape(str(item['status']))}</li>"
                for item in rows
            )
            + "</ul>"
            if rows
            else '<p class="empty">No schools registered.</p>'
        )
        csrf = str(session.get("edunexa_csrf", ""))
        body = (
            "<p>Registration creates a DRAFT school. The password is not shown again.</p>"
            '<p><a href="/admin/school-register">Open the common school register</a></p>'
            f"{listing}"
            '<form class="stack" method="post" action="/admin/schools">'
            f'<input type="hidden" name="csrf_token" value="{escape(csrf)}">'
            '<label for="school_name">School name</label><input id="school_name" name="school_name">'
            '<label for="city">City</label><input id="city" name="city">'
            '<label for="school_code">School code</label><input id="school_code" name="school_code">'
            '<label for="password">Password</label><input id="password" name="password" type="password" autocomplete="new-password">'
            '<button type="submit">Register school</button></form>'
        )
        return shell("School Registration", body, csrf=csrf, mode="teacher")

    @app.post("/admin/schools")
    @app.post("/api/schools")
    def create_school_route():
        try:
            _teacher_write()
            payload = _payload()
            reject_untrusted_paths(payload)
            if {"status", "activated", "password_hash"}.intersection(payload):
                raise ValidationError("field cannot be changed")
            saved = _store(app).create_school(
                _as_text(payload.get("school_name", "")),
                _as_text(payload.get("city", "")),
                _as_text(payload.get("school_code", "")),
                _as_text(payload.get("password", "")),
            )
        except AuthorizationError as exc:
            status = 401 if str(exc) == "teacher session required" else 403
            return json_error(str(exc), status)
        except (ValidationError, ConflictError) as exc:
            return _form_error(exc, "/admin/schools")
        if wants_json(request):
            return jsonify(saved), 201
        return redirect("/admin/schools")

    @app.get("/api/schools")
    def schools_api():
        try:
            require_teacher(session)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        return jsonify({"schools": _store(app).list_schools()})

    @app.get("/admin/school-register")
    def school_register_page():
        try:
            require_teacher(session)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        return _register_page(app)

    @app.get("/api/school-register")
    def school_register_api():
        try:
            require_teacher(session)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        store = _store(app)
        return jsonify(
            {
                "schools": store.search_schools(request.args.get("q", ""), request.args.get("status", "")),
                "workbook_path": store.workbook_path(),
            }
        )

    @app.post("/admin/school-register/password")
    @app.post("/api/school-register/password")
    def school_register_password():
        try:
            _teacher_write()
            payload = _payload()
            saved = _store(app).reset_school_password(
                _as_text(payload.get("school_code", "")),
                _as_text(payload.get("password", "")),
            )
        except AuthorizationError as exc:
            status = 401 if str(exc) == "teacher session required" else 403
            return json_error(str(exc), status)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        if wants_json(request):
            return jsonify(saved)
        return redirect("/admin/school-register?school=" + str(saved["school_code"]))

    @app.post("/admin/school-register/activate")
    def school_register_activate():
        try:
            _teacher_write()
            payload = _payload()
            saved = _store(app).authorize_portal_entry(_as_text(payload.get("school_code", "")))
        except AuthorizationError as exc:
            status = 401 if str(exc) == "teacher session required" else 403
            return json_error(str(exc), status)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        if wants_json(request):
            return jsonify(saved)
        return redirect("/admin/school-register?school=" + str(saved["school_code"]))

    @app.post("/admin/school-register/export")
    @app.post("/api/school-register/export")
    def school_register_export():
        try:
            _teacher_write()
            payload = _payload()
            reconcile = str(payload.get("reconcile", "")).strip().lower() in {"yes", "1", "true"}
            saved = _store(app).export_register(reconcile=reconcile)
        except AuthorizationError as exc:
            status = 401 if str(exc) == "teacher session required" else 403
            return json_error(str(exc), status)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        if wants_json(request):
            return jsonify(saved)
        return redirect("/admin/school-register")

    @app.post("/admin/school-register/deactivate")
    @app.post("/api/school-register/deactivate")
    def school_register_deactivate():
        try:
            _teacher_write()
            payload = _payload()
            saved = _store(app).deactivate_school(_as_text(payload.get("school_code", "")))
        except AuthorizationError as exc:
            status = 401 if str(exc) == "teacher session required" else 403
            return json_error(str(exc), status)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        if wants_json(request):
            return jsonify(saved)
        return redirect("/admin/school-register?school=" + str(saved["school_code"]))

    @app.get("/api/teachers")
    def teachers_api():
        try:
            require_teacher(session)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        return jsonify({"teachers": _store(app).list_teachers()})

    @app.post("/admin/teachers")
    @app.post("/api/teachers")
    def create_teacher_route():
        try:
            _teacher_write()
            payload = _payload()
            reject_untrusted_paths(payload)
            if {"status", "activated", "password_hash", "role"}.intersection(payload):
                raise ValidationError("field cannot be changed")
            saved = _store(app).create_teacher(
                _as_text(payload.get("display_name", "")),
                _as_text(payload.get("password", "")),
                _as_text(payload.get("account_id", "")),
            )
        except AuthorizationError as exc:
            status = 401 if str(exc) == "teacher session required" else 403
            return json_error(str(exc), status)
        except (ValidationError, ConflictError) as exc:
            return _form_error(exc, "/admin/school-register")
        if wants_json(request):
            return jsonify(saved), 201
        return redirect("/admin/school-register")

    @app.post("/admin/teachers/activate")
    @app.post("/api/teachers/activate")
    def activate_teacher_route():
        return _teacher_status_route(app, "ACTIVE")

    @app.post("/admin/teachers/deactivate")
    @app.post("/api/teachers/deactivate")
    def deactivate_teacher_route():
        return _teacher_status_route(app, "INACTIVE")

    @app.post("/admin/teachers/password")
    @app.post("/api/teachers/password")
    def teacher_password_route():
        try:
            _teacher_write()
            payload = _payload()
            saved = _store(app).reset_teacher_password(
                _as_text(payload.get("account_id", "")),
                _as_text(payload.get("password", "")),
            )
        except AuthorizationError as exc:
            status = 401 if str(exc) == "teacher session required" else 403
            return json_error(str(exc), status)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        if wants_json(request):
            return jsonify(saved)
        return redirect("/admin/school-register")

    @app.get("/school-login")
    def school_login_page():
        _ensure_school_csrf()
        token = str(session.get("edunexa_school_csrf", ""))
        body = (
            "<p>A DRAFT or inactive school cannot enter. Records and ID cards are not available here.</p>"
            '<form class="stack" method="post" action="/school-login">'
            f'<input type="hidden" name="csrf_token" value="{escape(token)}">'
            '<label for="school_code">School code</label><input id="school_code" name="school_code" maxlength="12">'
            '<label for="password">Password</label><input id="password" name="password" type="password">'
            '<button type="submit">School login</button></form>'
        )
        return shell("School Portal", body, csrf=token, mode="public")

    @app.get("/api/school-login")
    def school_login_token():
        _ensure_school_csrf()
        return jsonify({"csrf_token": session.get("edunexa_school_csrf", "")})

    @app.post("/school-login")
    @app.post("/api/school-login")
    def school_login():
        try:
            if not tokens_match(session.get("edunexa_school_csrf"), presented_token(request)):
                raise AuthorizationError("security token expired")
            payload = _payload()
            _reject_non_text(payload, ("school_code", "password"))
            result = _store(app).authenticate(
                _as_text(payload.get("school_code", "")),
                _as_text(payload.get("password", "")),
            )
        except AuthorizationError as exc:
            return json_error(str(exc), 403)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        if result == "inactive":
            log_event("school_login_refused")
            if wants_json(request):
                return json_error("A DRAFT school cannot enter.", 403)
            return _school_login_error("A DRAFT school cannot enter."), 403
        if result != "ok":
            log_event("school_login_refused")
            if wants_json(request):
                return json_error("School code or password is wrong.", 401)
            return _school_login_error("School code or password is wrong."), 401
        code = _as_text(payload.get("school_code", "")).strip().upper()
        token = begin_school_session(session, code)
        log_event("school_login_accepted")
        if wants_json(request):
            return jsonify({"status": "accepted", "school_code": code, "csrf_token": token})
        return redirect("/portal")

    @app.get("/portal")
    def portal_page():
        try:
            code = require_school(session)
        except AuthorizationError:
            return json_error("school session required", 401)
        if not _store(app).entry_allowed(code):
            session.pop("edunexa_school", None)
            return json_error("A DRAFT school cannot enter.", 403)
        school = _store(app).public_school(code)
        if school is None:
            return json_error("school session required", 401)
        from .school_portal import dashboard_body

        csrf = str(session.get("edunexa_school_csrf", ""))
        return shell(
            "School Dashboard",
            dashboard_body(school, app.config["EDUNEXA_PORTAL"]),
            csrf=csrf,
            mode="school",
        )

    @app.post("/school-logout")
    def school_logout():
        try:
            require_school(session)
            require_csrf(session, presented_token(request), key="edunexa_school_csrf")
        except AuthorizationError as exc:
            status = 401 if str(exc) == "school session required" else 403
            return json_error(str(exc), status)
        session.pop("edunexa_school", None)
        session.pop("edunexa_school_csrf", None)
        log_event("school_logout")
        return jsonify({"status": "cleared"})

    @app.get("/account")
    def account_page():
        try:
            body, csrf, mode = _account_view(app)
        except AuthorizationError as exc:
            return json_error(str(exc), 401)
        return shell("Account", body, csrf=csrf, mode=mode)

    @app.get("/api/account")
    def account_api():
        try:
            return jsonify(_account_facts(app))
        except AuthorizationError as exc:
            return json_error(str(exc), 401)

    @app.post("/api/account")
    @app.post("/account")
    def account_update():
        try:
            saved = _update_account(app)
        except AuthorizationError as exc:
            text = str(exc)
            status = 403 if text in {"security token expired", "cannot change another school"} else 401
            return json_error(text, status)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        if wants_json(request):
            return jsonify(saved)
        return redirect("/account")


def _teacher_status_route(app: Flask, status: str):
    try:
        _teacher_write()
        payload = _payload()
        code = _as_text(payload.get("account_id", ""))
        if status == "ACTIVE":
            saved = _store(app).activate_teacher(code)
        else:
            saved = _store(app).deactivate_teacher(code)
    except AuthorizationError as exc:
        code_status = 401 if str(exc) == "teacher session required" else 403
        return json_error(str(exc), code_status)
    except ValidationError as exc:
        return json_error(str(exc), 400)
    if wants_json(request):
        return jsonify(saved)
    return redirect("/admin/school-register")


def _ensure_school_csrf() -> None:
    if not session.get("edunexa_school_csrf"):
        session["edunexa_school_csrf"] = new_session_token()


def _school_login_error(message: str) -> str:
    _ensure_school_csrf()
    token = str(session.get("edunexa_school_csrf", ""))
    body = (
        f'<p class="error">{escape(message)}</p>'
        '<form class="stack" method="post" action="/school-login">'
        f'<input type="hidden" name="csrf_token" value="{escape(token)}">'
        '<label for="school_code">School code</label><input id="school_code" name="school_code">'
        '<label for="password">Password</label><input id="password" name="password" type="password">'
        '<button type="submit">School login</button></form>'
    )
    return shell("School Portal", body, csrf=token, mode="public")


def _form_error(exc: Exception, back: str):
    status = 409 if isinstance(exc, ConflictError) else 400
    if wants_json(request):
        return json_error(str(exc), status)
    csrf = str(session.get("edunexa_csrf", ""))
    body = f'<p class="error">{escape(str(exc))}</p><p><a href="{escape(back)}">Back</a></p>'
    return shell("Not saved", body, csrf=csrf, mode="teacher"), status


def _account_facts(app: Flask) -> dict[str, object]:
    if session.get("edunexa_teacher") is True:
        config = app.config["EDUNEXA_CONFIG"]
        return {
            "role": "teacher",
            "display_label": session.get("display_label") or "Teacher trial",
            "environment": config.environment,
            "trial_days": config.trial_days,
            "secrets_configured": config.secrets_configured,
        }
    if not session.get("edunexa_school"):
        raise AuthorizationError("teacher session required")
    code = require_school(session)
    if not _store(app).entry_allowed(code):
        raise AuthorizationError("school session required")
    school = _store(app).public_school(code)
    if school is None:
        raise AuthorizationError("school session required")
    school["role"] = "school"
    return school


def _account_view(app: Flask) -> tuple[str, str, str]:
    facts = _account_facts(app)
    if facts["role"] == "teacher":
        csrf = str(session.get("edunexa_csrf", ""))
        body = (
            "<dl>"
            f"<dt>Name</dt><dd>{escape(str(facts['display_label']))}</dd>"
            f"<dt>Environment</dt><dd>{escape(str(facts['environment']))}</dd>"
            f"<dt>Trial days</dt><dd>{int(facts['trial_days'])}</dd>"
            "</dl>"
            '<form class="stack" method="post" action="/account">'
            f'<input type="hidden" name="csrf_token" value="{escape(csrf)}">'
            '<label for="display_label">Display label</label>'
            f'<input id="display_label" name="display_label" value="{escape(str(facts["display_label"]))}">'
            '<button type="submit">Save label</button></form>'
        )
        return body, csrf, "teacher"
    csrf = str(session.get("edunexa_school_csrf", ""))
    body = (
        "<dl>"
        f"<dt>Code</dt><dd>{escape(str(facts['school_code']))}</dd>"
        f"<dt>Name</dt><dd>{escape(str(facts['school_name']))}</dd>"
        f"<dt>City</dt><dd>{escape(str(facts['city']))}</dd>"
        f"<dt>Status</dt><dd>{escape(str(facts['status']))}</dd>"
        "</dl>"
        "<p>An empty city or name is kept. Status and the password cannot be changed here.</p>"
        '<form class="stack" method="post" action="/account">'
        f'<input type="hidden" name="csrf_token" value="{escape(csrf)}">'
        '<label for="school_name">School name</label>'
        f'<input id="school_name" name="school_name" value="{escape(str(facts["school_name"]))}">'
        '<label for="city">City</label>'
        f'<input id="city" name="city" value="{escape(str(facts["city"]))}">'
        '<button type="submit">Save profile</button></form>'
    )
    return body, csrf, "school"


def _as_text(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError("invalid payload")
    return value


def _reject_non_text(payload: dict[str, object], keys: tuple[str, ...]) -> None:
    for key in keys:
        if key not in payload or payload[key] is None:
            continue
        if not isinstance(payload[key], str):
            raise ValidationError("invalid payload")


def _update_account(app: Flask) -> dict[str, object]:
    if session.get("edunexa_teacher") is True:
        require_csrf(session, presented_token(request))
        school_code = ""
    else:
        school_code = require_school(session)
        require_csrf(session, presented_token(request), key="edunexa_school_csrf")
        if not _store(app).entry_allowed(school_code):
            raise AuthorizationError("school session required")
    payload = _payload()
    reject_untrusted_paths(payload)
    _reject_non_text(payload, ("school_name", "city", "school_code", "display_label"))
    if session.get("edunexa_teacher") is True:
        if _FROZEN.intersection(payload):
            raise ValidationError("field cannot be changed")
        if "display_label" not in payload or is_blank(payload.get("display_label")):
            facts = _account_facts(app)
            facts["kept_existing"] = True
            return facts
        label = " ".join(str(payload.get("display_label", "")).split())
        if not _LABEL.fullmatch(label):
            raise ValidationError("display label is not valid")
        session["display_label"] = label
        facts = _account_facts(app)
        facts["kept_existing"] = False
        return facts
    before = _store(app).public_school(school_code)
    saved = _store(app).update_school(school_code, payload)
    saved["role"] = "school"
    saved["kept_existing"] = before == {key: saved[key] for key in before} if before else False
    return saved
