# -*- coding: utf-8 -*-
"""Synthetic student directory.

Records stay in memory. This module does not open a workbook, allocate a
production UID, or call an external service.
"""
from __future__ import annotations

from threading import Lock

from flask import Flask, jsonify, request, session

from .auth import require_csrf, require_school, require_teacher
from .contracts import reject_untrusted_paths
from .errors import AuthorizationError, ConflictError, ValidationError
from .pages import json_error, presented_token
from .student_enrollment import fingerprint, new_record
from .student_identity import identity_key
from .student_master_adapter import refuse_live_write, writer_status
from .student_record_audit import audit_event
from .student_records import consumer_view, document_source_view, plan_fill
from .student_school_mapping import require_records_school

_REQUEST = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")


class StudentDirectory:
    """In-memory students. One lock covers enrollment and updates."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._rows: dict[str, dict[str, object]] = {}
        self._keys: set[tuple[str, str, str]] = set()
        self._sequence = 0
        self._audit: dict[str, list[dict[str, object]]] = {}

    def enroll(self, domains, payload: dict[str, object], actor: str) -> dict[str, object]:
        reject_untrusted_paths(payload)
        school = require_records_school(domains, payload.get("school_code", ""))
        with self._lock:
            self._sequence += 1
            try:
                record = new_record(
                    sequence=self._sequence,
                    school_code=school,
                    payload=payload,
                    existing_keys=self._keys,
                )
            except Exception:
                self._sequence -= 1
                raise
            self._rows[str(record["synthetic_id"])] = record
            self._keys.add(identity_key(school, str(record["student_name"]), str(record["father_name"])))
            self._record(record, action="enroll", result="created", actor=actor, payload=payload)
            return self._detail(record)

    def update(self, synthetic_id: str, payload: dict[str, object], actor: str, school_code: str) -> dict[str, object]:
        reject_untrusted_paths(payload)
        with self._lock:
            record = self._owned(synthetic_id, school_code)
            if payload.get("status") not in (None, "", "DRAFT") or payload.get("activated") not in (None, "", 0, "0"):
                raise ConflictError("activation is not available")
            presented = payload.get("fingerprint")
            if not isinstance(presented, str) or presented != record["fingerprint"]:
                self._record(record, action="update", result="conflict", actor=actor, payload=payload)
                raise ConflictError("fingerprint conflict")
            fills = plan_fill({key: str(record.get(key, "")) for key in record}, payload)
            if "father_name" in fills:
                proposed = identity_key(str(record["school_code"]), str(record["student_name"]), fills["father_name"])
                if proposed in self._keys:
                    raise ConflictError("student identity is ambiguous")
                self._keys.discard(identity_key(str(record["school_code"]), str(record["student_name"]), str(record["father_name"])))
                self._keys.add(proposed)
            if fills:
                record.update(fills)
                record["version"] = int(record["version"]) + 1
                record["fingerprint"] = fingerprint(record)
                result = "filled"
            else:
                result = "preserved"
            self._record(record, action="update", result=result, actor=actor, payload=payload)
            return self._detail(record)

    def get(self, synthetic_id: str, school_code: str) -> dict[str, object]:
        with self._lock:
            return self._detail(self._owned(synthetic_id, school_code))

    def list_school(self, school_code: str) -> list[dict[str, object]]:
        with self._lock:
            return [self._summary(row) for row in self._rows.values() if row["school_code"] == school_code]

    def place_released_fixture(self, domains, payload: dict[str, object]) -> dict[str, object]:
        """Insert one ACTIVE synthetic fixture. This is not an enrollment route."""
        reject_untrusted_paths(payload)
        school = require_records_school(domains, payload.get("school_code", ""))
        with self._lock:
            self._sequence += 1
            try:
                record = new_record(
                    sequence=self._sequence,
                    school_code=school,
                    payload=payload,
                    existing_keys=self._keys,
                )
                roll = str(record["roll_number"])
                if roll and self._roll_conflict(school, roll, ""):
                    raise ConflictError("roll number is ambiguous")
                record["status"] = "ACTIVE"
                record["activated"] = 0
            except Exception:
                self._sequence -= 1
                raise
            self._rows[str(record["synthetic_id"])] = record
            self._keys.add(identity_key(school, str(record["student_name"]), str(record["father_name"])))
            self._record(record, action="fixture", result="released", actor="teacher", payload=payload)
            return self._detail(record)

    def document_source(self, synthetic_id: str, school_code: str, document_type: str) -> dict[str, object]:
        with self._lock:
            record = self._owned(synthetic_id, school_code)
            return document_source_view(record, document_type)

    def roll_is_unique(self, school_code: str, roll_number: str, synthetic_id: str) -> bool:
        with self._lock:
            return not self._roll_conflict(school_code, roll_number, synthetic_id)

    def document(self, synthetic_id: str, consumer: object, school_code: str) -> dict[str, object]:
        if not isinstance(consumer, str):
            raise ValidationError("invalid field type")
        with self._lock:
            return consumer_view(self._owned(synthetic_id, school_code), consumer)

    def audit(self, synthetic_id: str, school_code: str) -> list[dict[str, object]]:
        with self._lock:
            self._owned(synthetic_id, school_code)
            return list(self._audit.get(synthetic_id, []))

    def _roll_conflict(self, school_code: str, roll_number: str, synthetic_id: str) -> bool:
        return any(
            row["school_code"] == school_code
            and row["roll_number"] == roll_number
            and row["synthetic_id"] != synthetic_id
            for row in self._rows.values()
        )

    def _owned(self, synthetic_id: str, school_code: str) -> dict[str, object]:
        record = self._rows.get(synthetic_id)
        if record is None:
            if school_code:
                raise AuthorizationError("school session cannot read another school")
            raise ValidationError("student was not found")
        if school_code and record["school_code"] != school_code:
            raise AuthorizationError("school session cannot read another school")
        return record

    def _record(self, record: dict[str, object], *, action: str, result: str, actor: str, payload: dict[str, object]) -> None:
        request_id = payload.get("request_id", "synthetic")
        if not isinstance(request_id, str) or not request_id or any(char not in _REQUEST for char in request_id):
            raise ValidationError("invalid field type")
        event = audit_event(
            action=action,
            result=result,
            actor=actor,
            school_code=str(record["school_code"]),
            synthetic_id=str(record["synthetic_id"]),
            request_id=request_id,
        )
        self._audit.setdefault(str(record["synthetic_id"]), []).append(event)

    def _detail(self, record: dict[str, object]) -> dict[str, object]:
        visible = dict(record)
        visible["synthetic"] = True
        visible["uid_allocation"] = "blocked"
        return visible

    def _summary(self, record: dict[str, object]) -> dict[str, object]:
        return {
            "synthetic_id": record["synthetic_id"],
            "school_code": record["school_code"],
            "class": record["class"],
            "status": record["status"],
            "activated": record["activated"],
            "fingerprint": record["fingerprint"],
            "synthetic": True,
        }


def register(app: Flask) -> None:
    def directory() -> StudentDirectory:
        return app.config["EDUNEXA_STUDENTS"]

    def actor() -> tuple[str, str]:
        if session.get("edunexa_teacher") is True:
            return "teacher", ""
        try:
            return "school", require_school(session)
        except AuthorizationError as exc:
            raise AuthorizationError("teacher session required") from exc

    def guard(action):
        try:
            return action()
        except AuthorizationError as exc:
            text = str(exc)
            status = 401 if text == "teacher session required" else 403
            return json_error(text, status)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        except ConflictError as exc:
            return json_error(str(exc), 409)

    def body() -> dict[str, object]:
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise ValidationError("invalid payload")
        return payload

    def csrf_for(role: str) -> None:
        key = "edunexa_csrf" if role == "teacher" else "edunexa_school_csrf"
        require_csrf(session, presented_token(request), key=key)

    @app.post("/api/students")
    def enroll_student():
        def action():
            role, _school = actor()
            if role != "teacher":
                raise AuthorizationError("teacher session required")
            csrf_for(role)
            payload = body()
            return jsonify(directory().enroll(app.config["EDUNEXA_DOMAINS"], payload, role)), 201

        return guard(action)

    @app.get("/api/students")
    def list_students():
        def action():
            role, school = actor()
            requested = request.args.get("school_code", "")
            if role == "school" and requested and requested != school:
                raise AuthorizationError("school session cannot read another school")
            code = school if role == "school" else requested
            if not isinstance(code, str) or not code:
                raise ValidationError("school code is required")
            return jsonify({"synthetic": True, "students": directory().list_school(code)})

        return guard(action)

    @app.get("/api/student-writer")
    def writer_boundary():
        def action():
            role, _school = actor()
            if role != "teacher":
                raise AuthorizationError("teacher session required")
            return jsonify(writer_status())

        return guard(action)

    @app.post("/api/student-writer")
    def writer_refused():
        def action():
            role, _school = actor()
            if role != "teacher":
                raise AuthorizationError("teacher session required")
            csrf_for(role)
            refuse_live_write(body())
            return jsonify(writer_status())

        return guard(action)

    @app.get("/api/students/<synthetic_id>")
    def read_student(synthetic_id: str):
        def action():
            role, school = actor()
            record = directory().get(synthetic_id, school if role == "school" else _teacher_scope(synthetic_id))
            if role == "teacher":
                return jsonify(record)
            return jsonify(record)

        return guard(action)

    def _teacher_scope(synthetic_id: str) -> str:
        found = directory().get(synthetic_id, "")
        return str(found["school_code"])

    @app.post("/api/students/<synthetic_id>")
    def update_student(synthetic_id: str):
        def action():
            role, school = actor()
            csrf_for(role)
            scope = school if role == "school" else _teacher_scope(synthetic_id)
            return jsonify(directory().update(synthetic_id, body(), role, scope))

        return guard(action)

    @app.get("/api/students/<synthetic_id>/audit")
    def read_audit(synthetic_id: str):
        def action():
            role, school = actor()
            scope = school if role == "school" else _teacher_scope(synthetic_id)
            return jsonify({"synthetic": True, "events": directory().audit(synthetic_id, scope)})

        return guard(action)

    @app.post("/api/students/<synthetic_id>/document")
    def read_document(synthetic_id: str):
        def action():
            role, school = actor()
            csrf_for(role)
            payload = body()
            scope = school if role == "school" else _teacher_scope(synthetic_id)
            return jsonify(directory().document(synthetic_id, payload.get("consumer"), scope))

        return guard(action)
