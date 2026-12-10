# -*- coding: utf-8 -*-
"""School dashboard for one authenticated school.

Records stay in this process. A school sees only its own rows. Staff
approval does not print, dispatch, or collect a payment.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from threading import Lock

from flask import Flask, Response, jsonify, request, session
from PIL import Image
from werkzeug.utils import secure_filename

from .accounts import AccountStore
from .auth import require_csrf, require_school, require_teacher
from .contracts import ALLOWED_CLASSES, ALLOWED_SUBJECTS, reject_untrusted_paths
from .errors import AuthorizationError, ConflictError, ValidationError
from .logging_setup import log_event
from .pages import json_error, presented_token, shell, wants_json
from .paper_validator import MAX_QUESTIONS, PaperValidationError
from .student_master import StudentDirectory

_TOKEN = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
_MOBILE = re.compile(r"^[0-9]{10}$")
_PATTERNS = {"quarterly": 3, "monthly": 4}
_QUANTITIES = {10, 20, 30}
_REPEATS = {1, 2, 3}
_MODES = ("by_hand", "courier")
_WORK = ("id_cards", "photo_lab", "exam_paper", "admit_cards", "marksheet_files")
_PHOTO_BYTES = 2 * 1024 * 1024
_PHOTO_EDGE = 2000
_MODULES = (
    ("/portal/school-data", "School Data", "Name, city, and entry status."),
    ("/portal/paper-data", "Paper Data", "Class, subject, strength, and maximum marks."),
    ("/portal/id-cards", "ID Card Data", "Student identity, photo, and saved records."),
    ("/portal/results", "Result Data", "Obtained marks for a saved student."),
    ("/portal/output", "Final Output", "Plans, card jobs, marksheets, and delivery."),
    ("/portal/ledger", "School Account", "Charges, claims, and balance due."),
    ("/portal/shipping", "Shipping Address", "Recipient and delivery mode."),
    ("/portal/production", "Production Line", "Join a queue. Status stays with Saini staff."),
)


def dashboard_body(school: dict[str, object], portal: SchoolPortalStore | None = None) -> str:
    cards = "".join(
        f'<a class="card" href="{escape(href)}"><h2>{escape(title)}</h2><p>{escape(detail)}</p></a>'
        for href, title, detail in _MODULES
    )
    counts = ""
    if portal is not None:
        code = str(school["school_code"])
        ledger = portal.ledger(code)
        counts = (
            "<ul class='clean'>"
            f"<li>Paper plans: {len(portal.plans(code))}</li>"
            f"<li>Final-output jobs: {len(portal.jobs(code))}</li>"
            f"<li>Saved marks: {len(portal.results(code))}</li>"
            f"<li>Queue rows: {len(portal.queue(code))}</li>"
            f"<li>Balance due: {int(ledger['balance_due'])}</li>"
            f"<li>Pending payment claims: {int(ledger['pending_payments'])}</li>"
            "</ul>"
        )
    return (
        f"<p>Signed in as {escape(str(school['school_code']))}. "
        f"Status {escape(str(school['status']))}.</p>"
        '<p class="note">Trial requests stay here until Saini staff authorizes the next step. '
        "Saving a form does not print, dispatch, or approve a payment.</p>"
        f"{counts}<div class='cards'>{cards}</div>"
    )


class SchoolPortalStore:
    """Process-local portal rows. The question bank is not stored here."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.card_rate = 20
        self._plan_seq = 0
        self._job_seq = 0
        self._pay_seq = 0
        self._queue_seq = 0
        self._plans: dict[str, list[dict[str, object]]] = {}
        self._results: dict[tuple[str, str, str, str], dict[str, object]] = {}
        self._jobs: dict[int, dict[str, object]] = {}
        self._payments: dict[int, dict[str, object]] = {}
        self._shipping: dict[str, dict[str, object]] = {}
        self._queue: dict[int, dict[str, object]] = {}

    def save_plan(self, school: str, payload: dict[str, object]) -> dict[str, object]:
        plan = {
            "id": 0,
            "school_code": school,
            "class_level": _choice(payload.get("class_level"), ALLOWED_CLASSES, "class"),
            "subject": _choice(payload.get("subject"), ALLOWED_SUBJECTS, "subject"),
            "students_strength": _count(payload.get("students_strength"), 1, 500, "students strength"),
            "maximum_marks": _count(payload.get("maximum_marks"), 1, 100, "maximum marks"),
            "online_status": "not_started",
            "draft_id": 0,
            "question_count": 0,
        }
        with self._lock:
            self._plan_seq += 1
            plan["id"] = self._plan_seq
            self._plans.setdefault(school, []).append(plan)
        log_event("portal_plan_saved", school_code=school, plan_id=plan["id"])
        return dict(plan)

    def plans(self, school: str) -> list[dict[str, object]]:
        with self._lock:
            return [dict(row) for row in self._plans.get(school, [])]

    def plan(self, school: str, plan_id: int) -> dict[str, object]:
        with self._lock:
            for row in self._plans.get(school, []):
                if row["id"] == plan_id:
                    return row
        raise AuthorizationError("school session cannot read another school")

    def mark_online(self, school: str, plan_id: int, *, draft_id: int, question_count: int, status: str) -> None:
        row = self.plan(school, plan_id)
        row["draft_id"] = draft_id
        row["question_count"] = question_count
        row["online_status"] = status

    def save_result(self, school: str, payload: dict[str, object], student_class: str, maximum: int) -> dict[str, object]:
        pattern = _choice(payload.get("pattern"), tuple(_PATTERNS), "examination pattern")
        needed = _PATTERNS[pattern]
        marks = []
        for index in range(1, 5):
            raw = payload.get(f"mark_{index}", "")
            if index > needed:
                if str(raw).strip():
                    raise ValidationError("this pattern uses fewer marks fields")
                continue
            marks.append(_count(raw, 0, maximum, "obtained marks"))
        student_id = _token(payload.get("synthetic_id"), "student unique id")
        subject = _choice(payload.get("subject"), ALLOWED_SUBJECTS, "subject")
        key = (school, student_id, subject, pattern)
        row = {
            "school_code": school,
            "synthetic_id": student_id,
            "class_level": student_class,
            "subject": subject,
            "pattern": pattern,
            "marks": marks,
            "maximum_marks": maximum,
        }
        with self._lock:
            if key in self._results:
                raise ConflictError("marks are already saved")
            self._results[key] = row
        return dict(row)

    def results(self, school: str) -> list[dict[str, object]]:
        with self._lock:
            return [dict(row) for key, row in self._results.items() if key[0] == school]

    def create_card_job(self, school: str, payload: dict[str, object]) -> dict[str, object]:
        quantity = _count(payload.get("quantity"), 10, 30, "job quantity")
        if quantity not in _QUANTITIES:
            raise ValidationError("job quantity must be 10, 20, or 30 cards")
        repeat = _count(payload.get("repeat"), 1, 3, "repeat count")
        if repeat not in _REPEATS:
            raise ValidationError("a student card can be repeated 1, 2, or 3 times")
        if quantity % repeat != 0:
            raise ValidationError("job quantity must be a multiple of the repeat count")
        student_id = _token(payload.get("synthetic_id"), "student unique id")
        with self._lock:
            rate = int(self.card_rate)
            self._job_seq += 1
            row = {
                "id": self._job_seq,
                "school_code": school,
                "kind": "id_card_a4",
                "synthetic_id": student_id,
                "quantity": quantity,
                "repeat": repeat,
                "slots": _repeated_slots(student_id, quantity, repeat),
                "columns": 2,
                "rows": 5,
                "cards_per_sheet": 10,
                "sheets": quantity // 10,
                "rate": rate,
                "amount": rate * quantity,
                "charge_status": "PENDING",
                "job_status": "REQUESTED",
                "delivery_status": "not_dispatched",
            }
            self._jobs[row["id"]] = row
        log_event("portal_job_requested", school_code=school, job_id=row["id"])
        return dict(row)

    def request_output(self, school: str, kind: str) -> dict[str, object]:
        if kind not in {"marksheet", "photostat"}:
            raise ValidationError("output type is not available")
        with self._lock:
            self._job_seq += 1
            row = {
                "id": self._job_seq,
                "school_code": school,
                "kind": kind,
                "quantity": 0,
                "rate": 0,
                "amount": 0,
                "charge_status": "NOT_A_CHARGE",
                "job_status": "REQUESTED",
                "delivery_status": "not_dispatched",
            }
            self._jobs[row["id"]] = row
        return dict(row)

    def jobs(self, school: str) -> list[dict[str, object]]:
        with self._lock:
            return [dict(row) for row in self._jobs.values() if row["school_code"] == school]

    def job(self, school: str, job_id: int) -> dict[str, object]:
        with self._lock:
            row = self._jobs.get(job_id)
            if row is None or row["school_code"] != school:
                raise AuthorizationError("school session cannot read another school")
            return row

    def approve_charge(self, job_id: int) -> dict[str, object]:
        with self._lock:
            row = self._jobs.get(job_id)
            if row is None:
                raise ValidationError("job was not found")
            if row["charge_status"] != "PENDING":
                raise ConflictError("charge is not pending")
            row["charge_status"] = "APPROVED"
            return dict(row)

    def claim_payment(self, school: str, job_id: int, proof_name: str) -> dict[str, object]:
        job = self.job(school, job_id)
        with self._lock:
            self._pay_seq += 1
            row = {
                "id": self._pay_seq,
                "school_code": school,
                "job_id": job["id"],
                "amount": job["amount"],
                "proof_name": proof_name,
                "status": "CLAIMED",
            }
            self._payments[row["id"]] = row
        log_event("portal_payment_claimed", school_code=school, payment_id=row["id"])
        return dict(row)

    def approve_payment(self, payment_id: int) -> dict[str, object]:
        with self._lock:
            row = self._payments.get(payment_id)
            if row is None:
                raise ValidationError("payment was not found")
            if row["status"] != "CLAIMED":
                raise ConflictError("payment is not a claim")
            row["status"] = "APPROVED"
        log_event("portal_payment_approved", school_code=str(row["school_code"]), payment_id=payment_id)
        return dict(row)

    def payments(self, school: str) -> list[dict[str, object]]:
        with self._lock:
            return [dict(row) for row in self._payments.values() if row["school_code"] == school]

    def ledger(self, school: str) -> dict[str, object]:
        jobs = self.jobs(school)
        payments = self.payments(school)
        approved_charges = sum(int(row["amount"]) for row in jobs if row["charge_status"] == "APPROVED")
        pending_charges = sum(int(row["amount"]) for row in jobs if row["charge_status"] == "PENDING")
        approved_payments = sum(int(row["amount"]) for row in payments if row["status"] == "APPROVED")
        pending_payments = sum(int(row["amount"]) for row in payments if row["status"] == "CLAIMED")
        return {
            "card_rate": self.card_rate,
            "jobs": jobs,
            "payments": payments,
            "approved_charges": approved_charges,
            "pending_charges": pending_charges,
            "approved_payments": approved_payments,
            "pending_payments": pending_payments,
            "balance_due": approved_charges - approved_payments,
        }

    def set_rate(self, rate: int) -> int:
        value = _count(rate, 1, 1000, "card rate")
        with self._lock:
            self.card_rate = value
        return value

    def save_shipping(self, school: str, payload: dict[str, object]) -> dict[str, object]:
        recipient = _words(payload.get("recipient"), 3, 80, "recipient")
        mobile = _mobile(payload.get("mobile"))
        address = _words(payload.get("address"), 8, 240, "full address")
        mode = _choice(payload.get("delivery_mode"), _MODES, "delivery mode")
        row = {
            "school_code": school,
            "recipient": recipient,
            "mobile": mobile,
            "address": address,
            "delivery_mode": mode,
            "confirmation": "CONFIRMED_BY_SCHOOL",
            "dispatch_status": "BLOCKED",
        }
        with self._lock:
            current = self._shipping.get(school)
            if current and payload.get("confirm_replace") != "yes":
                raise ConflictError("shipping address is already saved")
            self._shipping[school] = row
        log_event("portal_shipping_saved", school_code=school)
        return dict(row)

    def shipping(self, school: str) -> dict[str, object] | None:
        with self._lock:
            row = self._shipping.get(school)
            return dict(row) if row else None

    def clear_dispatch(self, school: str) -> dict[str, object]:
        with self._lock:
            row = self._shipping.get(school)
            if row is None or row["confirmation"] != "CONFIRMED_BY_SCHOOL":
                raise ConflictError("shipping address is not confirmed")
            row["dispatch_status"] = "CLEARED_NOT_SENT"
            return dict(row)

    def join_queue(self, school: str, work_type: str) -> dict[str, object]:
        kind = _choice(work_type, _WORK, "work type")
        moment = datetime.now(timezone.utc)
        with self._lock:
            if any(row["school_code"] == school and row["work_type"] == kind for row in self._queue.values()):
                raise ConflictError("this queue already has the school")
            position = 1 + sum(1 for row in self._queue.values() if row["work_type"] == kind)
            self._queue_seq += 1
            row = {
                "id": self._queue_seq,
                "school_code": school,
                "work_type": kind,
                "status": "WAITING",
                "position": position,
                "joined_at": moment.isoformat(),
                "estimated_start": (moment + timedelta(minutes=15 * position)).isoformat(),
            }
            self._queue[row["id"]] = row
        log_event("portal_queue_joined", school_code=school, work_type=kind)
        return dict(row)

    def queue(self, school: str) -> list[dict[str, object]]:
        with self._lock:
            return [dict(row) for row in self._queue.values() if row["school_code"] == school]

    def all_queue(self) -> list[dict[str, object]]:
        with self._lock:
            return [dict(row) for row in self._queue.values()]

    def set_queue_status(self, queue_id: int, status: str) -> dict[str, object]:
        if status not in {"WAITING", "HELD", "STARTED"}:
            raise ValidationError("queue status is not available")
        with self._lock:
            row = self._queue.get(queue_id)
            if row is None:
                raise ValidationError("queue row was not found")
            row["status"] = status
            return dict(row)


def register(app: Flask) -> None:
    def portal() -> SchoolPortalStore:
        return app.config["EDUNEXA_PORTAL"]

    def accounts() -> AccountStore:
        return app.config["EDUNEXA_ACCOUNTS"]

    def students() -> StudentDirectory:
        return app.config["EDUNEXA_STUDENTS"]

    def school() -> str:
        code = require_school(session)
        if not accounts().entry_allowed(code):
            raise AuthorizationError("school session required")
        return code

    def school_write() -> str:
        code = school()
        require_csrf(session, presented_token(request), key="edunexa_school_csrf")
        return code

    def staff_write() -> None:
        require_teacher(session)
        require_csrf(session, presented_token(request))

    def payload() -> dict[str, object]:
        if request.files or (request.form and not request.is_json):
            body = {key: request.form.get(key, "") for key in request.form}
        elif request.is_json or request.path.startswith("/api/"):
            body = request.get_json(silent=True)
        else:
            body = {key: request.form.get(key, "") for key in request.form}
        if not isinstance(body, dict):
            raise ValidationError("invalid payload")
        reject_untrusted_paths(body)
        return body

    def guard(action):
        try:
            return action()
        except AuthorizationError as exc:
            text = str(exc)
            status = 401 if "required" in text else 403
            return json_error(text, status)
        except ValidationError as exc:
            status = 409 if isinstance(exc, PaperValidationError) and exc.code == "unresolved_asset" else 400
            return json_error(str(exc), status)
        except ConflictError as exc:
            return json_error(str(exc), 409)

    def page(title: str, body: str, *, mode: str = "school") -> str:
        key = "edunexa_school_csrf" if mode == "school" else "edunexa_csrf"
        return shell(title, _style() + body, csrf=str(session.get(key, "")), mode=mode)

    @app.get("/portal/school-data")
    def school_data_page():
        def action():
            code = school()
            facts = accounts().public_school(code) or {}
            body = (
                "<p>School data</p>"
                f"<p>Code {escape(code)}. Status {escape(str(facts.get('status', '')))}. "
                "A school cannot change its status.</p>"
                f"<form class='stack' method='post' action='/portal/school-data'>{_csrf('school')}"
                f"<label for='school_name'>School name</label><input id='school_name' name='school_name' value='{escape(str(facts.get('school_name', '')))}'>"
                f"<label for='city'>City</label><input id='city' name='city' value='{escape(str(facts.get('city', '')))}'>"
                "<button type='submit'>Save school data</button></form>"
            )
            return page("School Data", body)

        return guard(action)

    @app.post("/portal/school-data")
    @app.post("/api/portal/school-data")
    def school_data_save():
        def action():
            code = school_write()
            saved = accounts().update_school(code, payload())
            if wants_json(request):
                return jsonify(saved)
            return page("School Data", f"<p>Saved {escape(str(saved['school_name']))}.</p><p><a href='/portal/school-data'>Back</a></p>")

        return guard(action)

    @app.get("/portal/paper-data")
    def paper_data_page():
        def action():
            code = school()
            return page("Paper Data", _plan_form() + _plan_table(portal().plans(code)))

        return guard(action)

    @app.post("/portal/paper-data")
    @app.post("/api/portal/paper-plans")
    def paper_data_save():
        def action():
            code = school_write()
            saved = portal().save_plan(code, payload())
            if wants_json(request):
                return jsonify(saved), 201
            return page("Paper Data", "<p>Paper plan saved.</p>" + _plan_table(portal().plans(code)))

        return guard(action)

    @app.post("/portal/paper-data/<int:plan_id>/online")
    @app.post("/api/portal/paper-plans/<int:plan_id>/online")
    def paper_online(plan_id: int):
        def action():
            code = school_write()
            result = _prepare_online_paper(app, portal(), code, plan_id)
            if wants_json(request):
                return jsonify(result)
            return page("Paper Data", f"<p>Online paper status: {escape(str(result['online_status']))}.</p>")

        return guard(action)

    @app.get("/portal/id-cards")
    def id_card_page():
        def action():
            code = school()
            rows = [students().get(str(item["synthetic_id"]), code) for item in students().list_school(code)]
            return page("ID Card Data", _id_form() + _student_table(rows))

        return guard(action)

    @app.post("/portal/id-cards")
    @app.post("/api/portal/id-cards")
    def id_card_save():
        def action():
            code = school_write()
            photo = request.files.get("photo") or request.files.get("source_photo")
            saved = _save_id_student(app, code, payload(), photo)
            if wants_json(request):
                return jsonify(saved), 201
            return page("ID Card Data", f"<p>Saved {escape(str(saved['synthetic_id']))}.</p>")

        return guard(action)

    @app.get("/portal/id-cards/photos/<token>")
    def id_photo(token: str):
        def action():
            code = school()
            path = _photo_file(app, code, token)
            if not path.is_file():
                return json_error("student photo was not found", 404)
            return Response(path.read_bytes(), mimetype="image/png")

        return guard(action)

    @app.get("/portal/results")
    def results_page():
        def action():
            code = school()
            shown = _shown_student(app, portal(), code, request.args.get("synthetic_id", ""))
            return page("Result Data", _result_lookup() + shown + _result_form() + _result_table(portal().results(code)))

        return guard(action)

    @app.get("/api/portal/students/<student_id>")
    def show_student(student_id: str):
        def action():
            code = school()
            return jsonify(_student_facts(app, portal(), code, student_id))

        return guard(action)

    @app.post("/portal/results")
    @app.post("/api/portal/results")
    def results_save():
        def action():
            code = school_write()
            body = payload()
            student = students().get(_token(body.get("synthetic_id"), "student unique id"), code)
            maximum = _maximum_for(portal(), code, str(student["class"]), str(body.get("subject", "")))
            saved = portal().save_result(code, body, str(student["class"]), maximum)
            if wants_json(request):
                return jsonify(saved), 201
            return page("Result Data", "<p>Marks saved.</p>" + _result_table(portal().results(code)))

        return guard(action)

    @app.get("/portal/output")
    def output_page():
        def action():
            code = school()
            return page("Final Output", _output_body(portal(), code))

        return guard(action)

    @app.post("/portal/output/cards")
    @app.post("/api/portal/output/cards")
    def output_cards():
        def action():
            code = school_write()
            body = payload()
            students().get(_token(body.get("synthetic_id"), "student unique id"), code)
            saved = portal().create_card_job(code, body)
            if wants_json(request):
                return jsonify(saved), 201
            return page("Final Output", f"<p>A4 job {saved['id']} requested. Nothing was sent to production.</p>")

        return guard(action)

    @app.post("/portal/output/<kind>")
    @app.post("/api/portal/output/<kind>")
    def output_request(kind: str):
        def action():
            code = school_write()
            saved = portal().request_output(code, kind)
            if wants_json(request):
                return jsonify(saved), 201
            return page("Final Output", f"<p>{escape(kind)} request {saved['id']} recorded. No file was produced.</p>")

        return guard(action)

    @app.get("/portal/ledger")
    def ledger_page():
        def action():
            code = school()
            return page("School Account", _ledger_body(portal().ledger(code)))

        return guard(action)

    @app.get("/api/portal/ledger")
    def ledger_api():
        return guard(lambda: jsonify(portal().ledger(school())))

    @app.post("/portal/ledger/<int:job_id>/proof")
    @app.post("/api/portal/payments")
    def payment_claim(job_id: int = 0):
        def action():
            code = school_write()
            body = payload()
            chosen = job_id or int(body.get("job_id", 0) or 0)
            proof = request.files.get("proof")
            name = _store_proof(app, code, proof)
            saved = portal().claim_payment(code, chosen, name)
            if wants_json(request):
                return jsonify(saved), 201
            return page("School Account", "<p>Payment claim recorded. It is not approved.</p>")

        return guard(action)

    @app.get("/portal/shipping")
    def shipping_page():
        def action():
            code = school()
            return page("Shipping Address", _shipping_body(portal().shipping(code)))

        return guard(action)

    @app.post("/portal/shipping")
    @app.post("/api/portal/shipping")
    def shipping_save():
        def action():
            code = school_write()
            saved = portal().save_shipping(code, payload())
            if wants_json(request):
                return jsonify(saved)
            return page("Shipping Address", "<p>Address confirmed by the school. Dispatch is blocked.</p>")

        return guard(action)

    @app.get("/portal/production")
    def production_page():
        def action():
            code = school()
            return page("Production Line", _queue_body(portal().queue(code)))

        return guard(action)

    @app.post("/portal/production")
    @app.post("/api/portal/production")
    def production_join():
        def action():
            code = school_write()
            saved = portal().join_queue(code, str(payload().get("work_type", "")))
            if wants_json(request):
                return jsonify(saved), 201
            return page("Production Line", "<p>Joined the queue. Production status was not changed.</p>")

        return guard(action)

    @app.post("/api/portal/staff/entry")
    def staff_entry():
        def action():
            staff_write()
            saved = accounts().authorize_portal_entry(str(payload().get("school_code", "")))
            log_event("portal_entry_authorized", school_code=str(saved["school_code"]))
            return jsonify(saved)

        return guard(action)

    @app.post("/api/portal/staff/charges/<int:job_id>")
    def staff_charge(job_id: int):
        def action():
            staff_write()
            return jsonify(portal().approve_charge(job_id))

        return guard(action)

    @app.post("/api/portal/staff/payments/<int:payment_id>")
    def staff_payment(payment_id: int):
        def action():
            staff_write()
            return jsonify(portal().approve_payment(payment_id))

        return guard(action)

    @app.post("/api/portal/staff/card-rate")
    def staff_rate():
        def action():
            staff_write()
            return jsonify({"card_rate": portal().set_rate(payload().get("card_rate", 0))})

        return guard(action)

    @app.post("/api/portal/staff/shipping/<code>")
    def staff_shipping(code: str):
        def action():
            staff_write()
            return jsonify(portal().clear_dispatch(code.strip().upper()))

        return guard(action)

    @app.get("/api/portal/staff/production")
    def staff_queue():
        def action():
            require_teacher(session)
            return jsonify({"queue": portal().all_queue()})

        return guard(action)

    @app.post("/api/portal/staff/production/<int:queue_id>")
    def staff_queue_status(queue_id: int):
        def action():
            staff_write()
            saved = portal().set_queue_status(queue_id, str(payload().get("status", "")))
            log_event("portal_queue_status", queue_id=queue_id, status=str(saved["status"]))
            return jsonify(saved)

        return guard(action)

    @app.post("/api/portal/production/<int:queue_id>")
    def school_cannot_control_queue(queue_id: int):
        def action():
            school_write()
            raise AuthorizationError("school cannot change production status")

        return guard(action)


def _prepare_online_paper(app: Flask, portal: SchoolPortalStore, school: str, plan_id: int) -> dict[str, object]:
    plan = portal.plan(school, plan_id)
    papers = app.config["EDUNEXA_PAPER"]
    rows = papers.list_questions("1", str(plan["class_level"]), str(plan["subject"]))
    if not rows:
        raise ValidationError("no questions are available for this class and subject")
    selected = [{"id": int(row["id"]), "marks": 1} for row in rows[:MAX_QUESTIONS]]
    owner = "portal-" + school
    root = app.config.get("EDUNEXA_PAPER_ASSETS")
    asset_root = root if isinstance(root, str) and root else None
    draft = papers.create_draft(
        owner,
        school_code=school,
        board="1",
        class_level=str(plan["class_level"]),
        subject=str(plan["subject"]),
        question_ids=selected,
        asset_root=asset_root,
    )
    output = app.config.get("EDUNEXA_PAPER_OUTPUT")
    if not isinstance(output, str) or not output:
        portal.mark_online(school, plan_id, draft_id=int(draft["id"]), question_count=len(selected), status="draft_ready")
        return {"online_status": "draft_ready", "draft_id": draft["id"], "question_count": len(selected)}
    generated = papers.generate(owner, int(draft["id"]), output, asset_root)
    portal.mark_online(school, plan_id, draft_id=int(draft["id"]), question_count=len(selected), status="generated")
    return {
        "online_status": "generated",
        "draft_id": generated["id"],
        "pdf": generated.get("pdf"),
        "question_count": len(selected),
    }


def _save_id_student(app: Flask, school: str, body: dict[str, object], photo) -> dict[str, object]:
    class_level = _choice(body.get("class_level"), ALLOWED_CLASSES, "class")
    saved = app.config["EDUNEXA_STUDENTS"].enroll(
        app.config["EDUNEXA_DOMAINS"],
        {
            "school_code": school,
            "student_name": _words(body.get("student_name"), 2, 80, "student name"),
            "father_name": _words(body.get("father_name"), 2, 80, "father name"),
            "class": class_level,
            "mob_number": _mobile(body.get("mobile")),
            "address": _words(body.get("address"), 8, 120, "address"),
        },
        "school",
    )
    if photo is not None and photo.filename:
        token = str(saved["synthetic_id"])
        _store_photo(app, school, token, photo)
        saved = app.config["EDUNEXA_STUDENTS"].update(
            token,
            {"fingerprint": saved["fingerprint"], "STUDENT_PHOTO_PATH": token},
            "school",
            school,
        )
    return saved


def _store_photo(app: Flask, school: str, token: str, photo) -> None:
    if not _TOKEN.fullmatch(token):
        raise ValidationError("student photo name is not valid")
    raw = photo.read(_PHOTO_BYTES + 1)
    if not raw or len(raw) > _PHOTO_BYTES:
        raise ValidationError("student photo is too large")
    destination = _photo_file(app, school, token)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(".partial")
    partial.write_bytes(raw)
    try:
        with Image.open(partial) as image:
            image.load()
            if image.format not in {"PNG", "JPEG"}:
                raise ValidationError("student photo must be a png or jpeg")
            if max(image.size) > _PHOTO_EDGE:
                raise ValidationError("student photo is too large")
            image.convert("RGB").save(destination, format="PNG")
    except ValidationError:
        partial.unlink(missing_ok=True)
        raise
    except Exception as exc:
        partial.unlink(missing_ok=True)
        raise ValidationError("student photo is not a valid image") from exc
    partial.unlink(missing_ok=True)


def _store_proof(app: Flask, school: str, proof) -> str:
    if proof is None or not proof.filename:
        raise ValidationError("payment proof is required")
    name = secure_filename(proof.filename)
    suffix = Path(name).suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".pdf"}:
        raise ValidationError("payment proof must be a png, jpeg, or pdf")
    raw = proof.read(_PHOTO_BYTES + 1)
    if not raw or len(raw) > _PHOTO_BYTES:
        raise ValidationError("payment proof is too large")
    folder = _media(app) / "proofs" / school
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{len(list(folder.glob('*'))) + 1}{suffix}"
    target.write_bytes(raw)
    return target.name


def _photo_file(app: Flask, school: str, token: str) -> Path:
    if not _TOKEN.fullmatch(token) or not _TOKEN.fullmatch(school):
        raise ValidationError("student photo name is not valid")
    return _media(app) / "photos" / school / f"{token}.png"


def _media(app: Flask) -> Path:
    return app.config["EDUNEXA_CONFIG"].root / "06_MEDIA" / "PORTAL_PHOTOS"


def _repeated_slots(student_id: str, quantity: int, repeat: int) -> list[str]:
    pattern = [student_id] * repeat
    slots: list[str] = []
    while len(slots) < quantity:
        slots.extend(pattern)
    return slots[:quantity]


def _student_facts(app: Flask, portal: SchoolPortalStore, school: str, student_id: str) -> dict[str, object]:
    student = app.config["EDUNEXA_STUDENTS"].get(_token(student_id, "student unique id"), school)
    class_level = str(student["class"])
    subjects = [
        {"subject": row["subject"], "maximum_marks": row["maximum_marks"]}
        for row in portal.plans(school)
        if row["class_level"] == class_level
    ]
    return {
        "synthetic_id": student["synthetic_id"],
        "class_level": class_level,
        "student_name": student["student_name"],
        "subjects": subjects,
    }


def _shown_student(app: Flask, portal: SchoolPortalStore, school: str, student_id: str) -> str:
    if not str(student_id).strip():
        return ""
    facts = _student_facts(app, portal, school, student_id)
    subjects = ", ".join(
        f"{item['subject']} maximum {item['maximum_marks']}" for item in facts["subjects"]
    ) or "no paper plan for this class"
    return (
        f"<p>Student {escape(str(facts['synthetic_id']))}, class {escape(str(facts['class_level']))}. "
        f"Subjects: {escape(subjects)}.</p>"
    )


def _result_lookup() -> str:
    return (
        "<form class='stack' method='get' action='/portal/results'>"
        "<label for='lookup_id'>Student unique ID</label><input id='lookup_id' name='synthetic_id'>"
        "<button type='submit'>Show student</button></form>"
    )


def _maximum_for(portal: SchoolPortalStore, school: str, class_level: str, subject: str) -> int:
    chosen = _choice(subject, ALLOWED_SUBJECTS, "subject")
    matches = [
        int(row["maximum_marks"])
        for row in portal.plans(school)
        if row["class_level"] == class_level and row["subject"] == chosen
    ]
    if not matches:
        raise ValidationError("save paper data for this class and subject before marks")
    return matches[-1]


def _choice(value: object, allowed: tuple[str, ...] | set[str], label: str) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid field type")
    text = value.strip().upper() if label != "delivery mode" and label != "examination pattern" and label != "work type" else value.strip().lower()
    if label in {"class", "subject"}:
        text = value.strip().upper()
    if text not in allowed and value.strip() not in allowed:
        raise ValidationError(label + " is not available")
    return text if text in allowed else value.strip()


def _count(value: object, low: int, high: int, label: str) -> int:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValidationError(label + " is not valid")
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValidationError(label + " is not valid") from exc
    if number < low or number > high:
        raise ValidationError(label + " is out of range")
    return number


def _words(value: object, low: int, high: int, label: str) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid field type")
    text = " ".join(value.split())
    if len(text) < low or len(text) > high:
        raise ValidationError(label + " is not valid")
    return text


def _mobile(value: object) -> str:
    if not isinstance(value, str) or not _MOBILE.fullmatch(value.strip()):
        raise ValidationError("mobile must be 10 digits")
    return value.strip()


def _token(value: object, label: str) -> str:
    if not isinstance(value, str) or not _TOKEN.fullmatch(value.strip()):
        raise ValidationError(label + " is not valid")
    return value.strip()


def _csrf(mode: str) -> str:
    key = "edunexa_school_csrf" if mode == "school" else "edunexa_csrf"
    return f'<input type="hidden" name="csrf_token" value="{escape(str(session.get(key, "")))}">'


def _options(values: tuple[str, ...]) -> str:
    return "".join(f'<option value="{escape(value)}">{escape(value)}</option>' for value in values)


def _style() -> str:
    return (
        "<style>.portal-table{width:100%;border-collapse:collapse;background:#fff}"
        ".portal-table th,.portal-table td{border-bottom:1px solid #d5deea;padding:8px;text-align:left}"
        ".note{background:#fff;border:1px solid #d5deea;border-radius:8px;padding:12px}"
        "@media(max-width:700px){.stack input,.stack select{width:100%}}</style>"
    )


def _plan_form() -> str:
    return (
        ""
        "<p>Maximum marks are used for result entry. Question marks in the bank stay as stored.</p>"
        f"<form class='stack' method='post' action='/portal/paper-data'>{_csrf('school')}"
        f"<label for='class_level'>Class</label><select id='class_level' name='class_level'>{_options(ALLOWED_CLASSES)}</select>"
        f"<label for='subject'>Subject</label><select id='subject' name='subject'>{_options(ALLOWED_SUBJECTS)}</select>"
        "<label for='students_strength'>Students strength</label><input id='students_strength' name='students_strength'>"
        "<label for='maximum_marks'>Maximum marks</label><input id='maximum_marks' name='maximum_marks'>"
        "<button type='submit'>Save paper data</button></form>"
    )


def _plan_table(rows: list[dict[str, object]]) -> str:
    if not rows:
        return "<p>No paper plans saved.</p>"
    body = "".join(
        "<tr>"
        f"<td>{escape(str(row['class_level']))}</td><td>{escape(str(row['subject']))}</td>"
        f"<td>{int(row['students_strength'])}</td><td>{int(row['maximum_marks'])}</td>"
        f"<td>{escape(str(row['online_status']))}</td>"
        f"<td><form method='post' action='/portal/paper-data/{int(row['id'])}/online'>{_csrf('school')}"
        "<button type='submit'>Create online paper</button></form></td></tr>"
        for row in rows
    )
    return (
        "<table class='portal-table'><thead><tr><th>Class</th><th>Subject</th><th>Strength</th>"
        "<th>Maximum marks</th><th>Online paper</th><th></th></tr></thead>"
        f"<tbody>{body}</tbody></table>"
    )


def _id_form() -> str:
    return (
        ""
        "<p>Choose a photo, then zoom and crop before saving. A saved name or father name is kept.</p>"
        f"<form class='stack' method='post' action='/portal/id-cards' enctype='multipart/form-data'>{_csrf('school')}"
        f"<label for='class_level'>Class</label><select id='class_level' name='class_level'>{_options(ALLOWED_CLASSES)}</select>"
        "<label for='student_name'>Student name</label><input id='student_name' name='student_name' required>"
        "<label for='father_name'>Father name</label><input id='father_name' name='father_name' required>"
        "<label for='mobile'>Mobile</label><input id='mobile' name='mobile' inputmode='numeric' required>"
        "<label for='address'>Address</label><input id='address' name='address' required>"
        "<label for='source_photo'>Student photo</label><input id='source_photo' name='source_photo' type='file' accept='image/png,image/jpeg'>"
        "<label for='zoom'>Zoom</label><input id='zoom' type='range' min='1' max='3' value='1' step='0.1'>"
        "<canvas id='crop' width='240' height='300' style='max-width:100%;background:#fff;border:1px solid #d5deea'></canvas>"
        "<input id='photo' name='photo' type='file' accept='image/png'>"
        "<button type='submit'>Save student data</button></form>"
        "<script>const source=document.getElementById('source_photo'),zoom=document.getElementById('zoom'),"
        "canvas=document.getElementById('crop'),photo=document.getElementById('photo');"
        "source.addEventListener('change',draw);zoom.addEventListener('input',draw);"
        "function draw(){const file=source.files&&source.files[0];if(!file)return;const image=new Image();"
        "image.onload=function(){const scale=Number(zoom.value);const ctx=canvas.getContext('2d');"
        "ctx.clearRect(0,0,canvas.width,canvas.height);const width=image.width*scale,height=image.height*scale;"
        "ctx.drawImage(image,(canvas.width-width)/2,(canvas.height-height)/2,width,height);"
        "canvas.toBlob(function(blob){const data=new DataTransfer();data.items.add(new File([blob],'student.png',{type:'image/png'}));"
        "photo.files=data.files;});};image.src=URL.createObjectURL(file);}</script>"
    )


def _student_table(rows: list[dict[str, object]]) -> str:
    if not rows:
        return "<p>No student records saved.</p>"
    body = "".join(
        "<tr>"
        f"<td>{escape(str(row['synthetic_id']))}</td><td>{escape(str(row.get('class', '')))}</td>"
        f"<td>{escape(str(row.get('student_name', '')))}</td>"
        f"<td>{'saved' if row.get('STUDENT_PHOTO_PATH') else 'missing'}</td>"
        f"<td>{_photo_cell(str(row.get('STUDENT_PHOTO_PATH') or ''))}</td>"
        "</tr>"
        for row in rows
    )
    return (
        "<table class='portal-table'><thead><tr><th>Unique ID</th><th>Class</th><th>Student</th>"
        f"<th>Photo</th><th>Preview</th></tr></thead><tbody>{body}</tbody></table>"
    )


def _photo_cell(token: str) -> str:
    if not token:
        return ""
    return f'<img alt="Student photo preview" width="48" src="/portal/id-cards/photos/{escape(token)}">'


def _result_form() -> str:
    return (
        ""
        "<p>Quarterly uses three marks. Monthly uses four marks. Saved marks stay as entered.</p>"
        f"<form class='stack' method='post' action='/portal/results'>{_csrf('school')}"
        "<label for='synthetic_id'>Student unique ID</label><input id='synthetic_id' name='synthetic_id'>"
        f"<label for='subject'>Subject</label><select id='subject' name='subject'>{_options(ALLOWED_SUBJECTS)}</select>"
        "<label for='pattern'>Examination pattern</label><select id='pattern' name='pattern'>"
        "<option value='quarterly'>Quarterly, half-yearly, annual</option>"
        "<option value='monthly'>First monthly, half-yearly, second monthly, annual</option></select>"
        "<label for='mark_1'>Obtained marks 1</label><input id='mark_1' name='mark_1'>"
        "<label for='mark_2'>Obtained marks 2</label><input id='mark_2' name='mark_2'>"
        "<label for='mark_3'>Obtained marks 3</label><input id='mark_3' name='mark_3'>"
        "<label for='mark_4'>Obtained marks 4</label><input id='mark_4' name='mark_4'>"
        "<button type='submit'>Save marks</button></form>"
    )


def _result_table(rows: list[dict[str, object]]) -> str:
    if not rows:
        return "<p>No marks saved.</p>"
    body = "".join(
        f"<tr><td>{escape(str(row['synthetic_id']))}</td><td>{escape(str(row['class_level']))}</td>"
        f"<td>{escape(str(row['subject']))}</td><td>{escape(str(row['pattern']))}</td>"
        f"<td>{escape(', '.join(str(mark) for mark in row['marks']))}</td>"
        f"<td>{int(row['maximum_marks'])}</td></tr>"
        for row in rows
    )
    return (
        "<table class='portal-table'><thead><tr><th>Student</th><th>Class</th><th>Subject</th>"
        f"<th>Pattern</th><th>Marks</th><th>Maximum</th></tr></thead><tbody>{body}</tbody></table>"
    )


def _sheet_tables(jobs: list[dict[str, object]]) -> str:
    parts: list[str] = []
    for row in jobs:
        if row.get("kind") != "id_card_a4":
            continue
        slots = [str(item) for item in row.get("slots", [])]
        for start in range(0, len(slots), 10):
            chunk = slots[start:start + 10]
            cells = "".join(
                f"<tr><td>{escape(chunk[index])}</td><td>{escape(chunk[index + 1])}</td></tr>"
                for index in range(0, len(chunk), 2)
            )
            parts.append(
                f"<p>Job {int(row['id'])}, sheet {start // 10 + 1} of {int(row['sheets'])}. "
                f"Rate Rs {int(row['rate'])}. Amount Rs {int(row['amount'])}. "
                f"Job {escape(str(row['job_status']))}. Delivery {escape(str(row['delivery_status']))}.</p>"
                f"<table class='portal-table'><tbody>{cells}</tbody></table>"
            )
    return "".join(parts) or "<p>No ID card jobs.</p>"


def _output_body(portal: SchoolPortalStore, school: str) -> str:
    plans = "".join(
        f"<li>{escape(str(row['class_level']))} {escape(str(row['subject']))} {escape(str(row['online_status']))}</li>"
        for row in portal.plans(school)
    ) or "<li>No paper plans.</li>"
    jobs = portal.jobs(school)
    cards = "".join(
        f"<li>Job {int(row['id'])} {escape(str(row['kind']))} status {escape(str(row['job_status']))} "
        f"delivery {escape(str(row['delivery_status']))} amount {int(row['amount'])}</li>"
        for row in jobs
        if row.get("kind") != "id_card_a4"
    ) or "<li>No marksheet or photostat requests.</li>"
    return (
        "<p class='note'>Create a request only. No press, photo lab, or courier is contacted.</p>"
        f"<h2>Paper plans</h2><ul>{plans}</ul>"
        f"<h2>ID card A4 jobs</h2>{_sheet_tables(jobs)}"
        f"<h2>Result marksheets and exam paper photostat</h2><ul>{cards}</ul>"
        "<h2>ID card A4 job</h2><p>10 cards on one A4 sheet, 2 columns by 5 rows. Quantity 10, 20, or 30.</p>"
        f"<form class='stack' method='post' action='/portal/output/cards'>{_csrf('school')}"
        "<label for='synthetic_id'>Student unique ID</label><input id='synthetic_id' name='synthetic_id'>"
        "<label for='repeat'>Repeat this card</label><select id='repeat' name='repeat'><option>1</option><option>2</option><option>3</option></select>"
        "<label for='quantity'>Job quantity</label><select id='quantity' name='quantity'><option>10</option><option>20</option><option>30</option></select>"
        "<button type='submit'>Create A4 job</button></form>"
        f"<form method='post' action='/portal/output/marksheet'>{_csrf('school')}<button type='submit'>Result marksheets</button></form>"
        f"<form method='post' action='/portal/output/photostat'>{_csrf('school')}<button type='submit'>Exam paper photostat</button></form>"
    )


def _ledger_body(facts: dict[str, object]) -> str:
    payments = "".join(
        f"<li>Claim {int(row['id'])} for job {int(row['job_id'])} status {escape(str(row['status']))} amount {int(row['amount'])}</li>"
        for row in facts["payments"]
    ) or "<li>No payment claims.</li>"
    jobs = "".join(
        f"<li>Job {int(row['id'])} cards {int(row.get('quantity', 0))} rate {int(row.get('rate', 0))} "
        f"amount {int(row['amount'])} charge {escape(str(row['charge_status']))}</li>"
        for row in facts["jobs"]
    ) or "<li>No charges.</li>"
    proof_forms = "".join(
        f"<form class='stack' method='post' action='/portal/ledger/{int(row['id'])}/proof' enctype='multipart/form-data'>"
        f"{_csrf('school')}<label for='proof{int(row['id'])}'>Proof for job {int(row['id'])}</label>"
        f"<input id='proof{int(row['id'])}' name='proof' type='file' accept='image/png,image/jpeg,application/pdf'>"
        "<button type='submit'>Upload payment proof</button></form>"
        for row in facts["jobs"]
        if row["charge_status"] == "PENDING" or row["charge_status"] == "APPROVED"
    )
    return (
        ""
        f"<p>Trial card rate Rs {int(facts['card_rate'])}. Uploading proof records a claim only.</p>"
        f"<p>Approved charges {int(facts['approved_charges'])}. Pending charges {int(facts['pending_charges'])}.</p>"
        f"<p>Approved payments {int(facts['approved_payments'])}. Pending claims {int(facts['pending_payments'])}.</p>"
        f"<p>Balance due {int(facts['balance_due'])}.</p>"
        f"<h2>Job details</h2><ul>{jobs}</ul><h2>Payments</h2><ul>{payments}</ul>{proof_forms}"
    )


def _shipping_body(row: dict[str, object] | None) -> str:
    current = "<p>No shipping address saved.</p>"
    if row:
        current = (
            f"<p>Recipient {escape(str(row['recipient']))}. Mode {escape(str(row['delivery_mode']))}. "
            f"Confirmation {escape(str(row['confirmation']))}. Dispatch {escape(str(row['dispatch_status']))}.</p>"
        )
    return (
        ""
        "<p>By hand or courier can be recorded. Dispatch stays blocked.</p>"
        f"{current}"
        f"<form class='stack' method='post' action='/portal/shipping'>{_csrf('school')}"
        "<label for='recipient'>Recipient</label><input id='recipient' name='recipient'>"
        "<label for='mobile'>Mobile</label><input id='mobile' name='mobile'>"
        "<label for='address'>Full address</label><input id='address' name='address'>"
        "<label for='delivery_mode'>Delivery mode</label><select id='delivery_mode' name='delivery_mode'>"
        "<option value='by_hand'>By hand</option><option value='courier'>Courier</option></select>"
        "<label for='confirm_replace'>Replace a saved address</label><select id='confirm_replace' name='confirm_replace'>"
        "<option value=''>No</option><option value='yes'>Yes, replace it</option></select>"
        "<button type='submit'>Save shipping address</button></form>"
    )


def _queue_body(rows: list[dict[str, object]]) -> str:
    body = "".join(
        f"<tr><td>{escape(str(row['work_type']))}</td><td>{escape(str(row['status']))}</td>"
        f"<td>{int(row['position'])}</td><td>{escape(str(row['joined_at']))}</td>"
        f"<td>{escape(str(row['estimated_start']))}</td></tr>"
        for row in rows
    ) or "<tr><td colspan='5'>No queue rows.</td></tr>"
    return (
        ""
        "<p>Joining a queue does not start production. Another school's row is not shown.</p>"
        "<table class='portal-table'><thead><tr><th>Work type</th><th>Status</th><th>Position</th>"
        f"<th>Joined</th><th>Estimated start</th></tr></thead><tbody>{body}</tbody></table>"
        f"<form class='stack' method='post' action='/portal/production'>{_csrf('school')}"
        f"<label for='work_type'>Work type</label><select id='work_type' name='work_type'>{_options(_WORK)}</select>"
        "<button type='submit'>Join queue</button></form>"
    )
