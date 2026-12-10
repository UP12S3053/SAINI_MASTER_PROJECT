# -*- coding: utf-8 -*-
"""Synthetic paper-domain and records-domain directories.

The two directories are separate. This module does not open a workbook,
a database, or a network service. Ordinary edits cannot overwrite a
non-empty field and cannot activate a record.
"""
from __future__ import annotations

import re
from threading import Lock

from flask import Flask, jsonify, request, session

from .auth import require_csrf, require_teacher
from .contracts import is_blank, reject_untrusted_paths
from .errors import AuthorizationError, ConflictError, ValidationError
from .pages import json_error, presented_token

_CODE = re.compile(r"[A-Z0-9]{2,20}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,64}")
_PAPER_FIELDS = (
    "school_code",
    "school_name",
    "mobile",
    "principal",
    "board",
    "email",
    "address",
    "city",
    "state",
    "pincode",
)
_RECORDS_FIELDS = (
    "school_code",
    "school_name",
    "sheet_id",
    "active",
    "mobile",
    "principal",
    "address",
)
_SHARED = ("school_name", "mobile", "principal", "address")
_FIELDS = {"paper": _PAPER_FIELDS, "records": _RECORDS_FIELDS}
_LIMIT = 120


def _text(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid field type")
    text = value.strip()
    if len(text) > _LIMIT:
        raise ValidationError("invalid field type")
    if text and _unsafe(text):
        raise ValidationError("filesystem paths are not accepted")
    if label == "email" and text and "@" not in text:
        raise ValidationError("invalid field type")
    if label == "sheet_id" and text and not _TOKEN.fullmatch(text):
        raise ValidationError("invalid field type")
    return text


def _unsafe(value: str) -> bool:
    if ".." in value or "\\" in value or "/" in value:
        return True
    lowered = value.lower()
    if "://" in lowered:
        return True
    return len(value) >= 2 and value[1] == ":"


def _code(value: object) -> str:
    text = _text(value, "school_code").upper()
    if not _CODE.fullmatch(text):
        raise ValidationError("school code is not valid")
    return text


class DomainStore:
    """In-memory directories. Each domain owns its own fields."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._rows: dict[str, dict[str, dict[str, object]]] = {"paper": {}, "records": {}}

    def create(self, domain: str, payload: dict[str, object]) -> dict[str, object]:
        self._check_domain(domain)
        self._check_payload(domain, payload, creating=True)
        code = _code(payload.get("school_code", ""))
        name = _text(payload.get("school_name", ""), "school_name")
        if not name:
            raise ValidationError("school code and school name are required")
        with self._lock:
            if code in self._rows[domain]:
                raise ConflictError("school code already exists")
            row = self._blank(domain, code, name)
            self._fill_new(domain, row, payload)
            self._rows[domain][code] = row
            return self._public(domain, row)

    def update(self, domain: str, code: str, payload: dict[str, object]) -> dict[str, object]:
        self._check_domain(domain)
        normalized = _code(code)
        self._check_payload(domain, payload, creating=False)
        with self._lock:
            row = self._rows[domain].get(normalized)
            if row is None:
                raise ValidationError("school was not found")
            changes = self._protected_changes(domain, row, payload)
            row.update(changes)
            return self._public(domain, row)

    def get(self, domain: str, code: str) -> dict[str, object] | None:
        self._check_domain(domain)
        normalized = _code(code)
        with self._lock:
            row = self._rows[domain].get(normalized)
            return None if row is None else self._public(domain, row)

    def list(self, domain: str) -> list[dict[str, object]]:
        self._check_domain(domain)
        with self._lock:
            return [self._public(domain, row) for row in self._rows[domain].values()]

    def identity(self, code: str) -> dict[str, object]:
        """Report whether one code is present in both domains. Never copies fields."""
        normalized = _code(code)
        with self._lock:
            paper = self._rows["paper"].get(normalized)
            records = self._rows["records"].get(normalized)
            present = [name for name, row in (("paper", paper), ("records", records)) if row]
            conflicts = []
            if paper and records:
                for field in _SHARED:
                    left = str(paper[field])
                    right = str(records[field])
                    if left and right and left != right:
                        conflicts.append(field)
            if conflicts:
                mapping = "CONFLICT"
            elif len(present) == 2:
                mapping = "ALIGNED"
            elif len(present) == 1:
                mapping = "SINGLE_DOMAIN"
            else:
                mapping = "ABSENT"
            return {
                "synthetic": True,
                "school_code": normalized,
                "mapping": mapping,
                "domains": present,
                "conflict_fields": conflicts,
            }

    def _check_domain(self, domain: str) -> None:
        if domain not in _FIELDS:
            raise ValidationError("invalid payload")

    def _check_payload(self, domain: str, payload: dict[str, object], *, creating: bool) -> None:
        if not isinstance(payload, dict):
            raise ValidationError("invalid payload")
        reject_untrusted_paths(payload)
        allowed = set(_FIELDS[domain]) | {"csrf_token"}
        for key, value in payload.items():
            if key not in allowed:
                if key in {"status", "activated"}:
                    raise ValidationError("activation is not available")
                raise ValidationError("invalid payload")
            if key == "csrf_token":
                continue
            if not isinstance(value, str):
                raise ValidationError("invalid field type")
        if creating and (is_blank(payload.get("school_code")) or is_blank(payload.get("school_name"))):
            raise ValidationError("school code and school name are required")
        if "active" in payload and not is_blank(payload.get("active")):
            raise ValidationError("activation is not available")

    def _blank(self, domain: str, code: str, name: str) -> dict[str, object]:
        row: dict[str, object] = {field: "" for field in _FIELDS[domain]}
        row["school_code"] = code
        row["school_name"] = name
        row["status"] = "DRAFT"
        row["activated"] = 0
        if domain == "records":
            row["active"] = "NO"
        return row

    def _fill_new(self, domain: str, row: dict[str, object], payload: dict[str, object]) -> None:
        for field in _FIELDS[domain]:
            if field in {"school_code", "school_name", "active"}:
                continue
            if field not in payload or is_blank(payload.get(field)):
                continue
            row[field] = _text(payload.get(field), field)

    def _protected_changes(
        self, domain: str, row: dict[str, object], payload: dict[str, object]
    ) -> dict[str, str]:
        if "school_code" in payload and not is_blank(payload.get("school_code")):
            if _code(payload.get("school_code")) != row["school_code"]:
                raise ConflictError("field is protected")
        changes: dict[str, str] = {}
        for field in _FIELDS[domain]:
            if field not in payload or field in {"school_code", "active"}:
                continue
            incoming = _text(payload.get(field), field)
            if is_blank(incoming) or incoming == row[field]:
                continue
            if row[field]:
                raise ConflictError("field is protected")
            changes[field] = incoming
        return changes

    def _public(self, domain: str, row: dict[str, object]) -> dict[str, object]:
        visible = {field: row[field] for field in _FIELDS[domain]}
        visible.update(
            {
                "synthetic": True,
                "domain": domain,
                "status": "DRAFT",
                "activated": 0,
            }
        )
        return visible


def register(app: Flask) -> None:
    def store() -> DomainStore:
        return app.config["EDUNEXA_DOMAINS"]

    def guard(action):
        try:
            require_teacher(session)
            return action()
        except AuthorizationError as exc:
            status = 401 if str(exc) == "teacher session required" else 403
            return json_error(str(exc), status)
        except ValidationError as exc:
            status = 404 if str(exc) == "school was not found" else 400
            return json_error(str(exc), status)
        except ConflictError as exc:
            return json_error(str(exc), 409)

    def write(action):
        def wrapped():
            require_csrf(session, presented_token(request))
            body = request.get_json(silent=True)
            if not isinstance(body, dict):
                raise ValidationError("invalid payload")
            return action(body)

        return guard(wrapped)

    @app.get("/api/paper-domain/schools")
    def list_paper():
        return guard(lambda: jsonify({"synthetic": True, "domain": "paper", "schools": store().list("paper")}))

    @app.post("/api/paper-domain/schools")
    def create_paper():
        return write(lambda body: (jsonify(store().create("paper", body)), 201))

    @app.get("/api/paper-domain/schools/<code>")
    def get_paper(code: str):
        return guard(lambda: _one(store().get("paper", code)))

    @app.post("/api/paper-domain/schools/<code>")
    def update_paper(code: str):
        return write(lambda body: jsonify(store().update("paper", code, body)))

    @app.get("/api/records-domain/schools")
    def list_records():
        return guard(lambda: jsonify({"synthetic": True, "domain": "records", "schools": store().list("records")}))

    @app.post("/api/records-domain/schools")
    def create_records():
        return write(lambda body: (jsonify(store().create("records", body)), 201))

    @app.get("/api/records-domain/schools/<code>")
    def get_records(code: str):
        return guard(lambda: _one(store().get("records", code)))

    @app.post("/api/records-domain/schools/<code>")
    def update_records(code: str):
        return write(lambda body: jsonify(store().update("records", code, body)))

    @app.get("/api/domains/identity")
    def identity():
        return guard(lambda: jsonify(store().identity(request.args.get("school_code", ""))))

    @app.post("/api/domains/sync")
    def refuse_sync():
        def refused(body: dict[str, object]) -> None:
            reject_untrusted_paths(body)
            raise ConflictError("domains are not synchronized")

        return write(refused)


def _one(row: dict[str, object] | None):
    if row is None:
        return json_error("school was not found", 404)
    return jsonify(row)
