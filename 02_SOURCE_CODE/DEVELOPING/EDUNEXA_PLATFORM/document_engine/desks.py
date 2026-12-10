# -*- coding: utf-8 -*-
"""ID card, marksheet, and admit card desks.

These pages are synthetic. They do not replace the blocked home card.
"""
from __future__ import annotations

import json
import re

from flask import Flask, jsonify, request, send_file, session

from ..auth import require_csrf, require_school
from ..contracts import reject_untrusted_paths
from ..errors import AuthorizationError, ConflictError, ValidationError
from ..pages import json_error, presented_token, shell, wants_json
from .admitcard.admitcard_service import generate_admit_card, preview_admit_card
from .common.document_audit import GenerationLog
from .common.document_contracts import list_templates, reject_student_overrides
from .idcard.idcard_service import generate_id_cards, preview_id_cards
from .marksheet.marksheet_service import generate_marksheet, preview_marksheet

_FILE = re.compile(r"^synthetic-(?:idcard|marksheet|admitcard)-SYN-[0-9]{6}(?:-front|-back|-sheet)?\.(?:png|pdf)$")


def register(app: Flask) -> None:
    def log() -> GenerationLog:
        return app.config["EDUNEXA_DOCUMENTS"]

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
            status = 401 if str(exc) == "teacher session required" else 403
            return json_error(str(exc), status)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        except ConflictError as exc:
            return json_error(str(exc), 409)

    def payload() -> dict[str, object]:
        if request.is_json:
            body = request.get_json(silent=True)
        else:
            body = {key: request.form.get(key, "") for key in request.form}
            if "subjects_json" in body:
                try:
                    body["subjects"] = json.loads(str(body["subjects_json"]))
                except json.JSONDecodeError as exc:
                    raise ValidationError("invalid payload") from exc
            if "schedule_json" in body:
                try:
                    body["schedule"] = json.loads(str(body["schedule_json"]))
                except json.JSONDecodeError as exc:
                    raise ValidationError("invalid payload") from exc
        if not isinstance(body, dict):
            raise ValidationError("invalid payload")
        reject_untrusted_paths(body)
        reject_student_overrides(body)
        return body

    def csrf(role: str) -> None:
        key = "edunexa_csrf" if role == "teacher" else "edunexa_school_csrf"
        require_csrf(session, presented_token(request), key=key)

    def page(title: str, kind: str):
        def view():
            role, _school = actor()
            token = session.get("edunexa_csrf" if role == "teacher" else "edunexa_school_csrf", "")
            form = (
                '<p class="note">Synthetic document desk. Draft records are refused. Not a live record.</p>'
                f'<form class="stack" method="post" action="/documents/{kind}">'
                f'<input type="hidden" name="csrf_token" value="{token}">'
                '<label>Synthetic student<input name="synthetic_id" autocomplete="off"></label>'
                '<label>Template<input name="template_id" autocomplete="off"></label>'
                '<button type="submit">Generate</button></form>'
            )
            return shell(title, form, csrf=str(token), mode=role)

        return guard(view)

    @app.get("/documents/id-cards")
    def id_page():
        return page("ID Card Desk", "id-cards")

    @app.get("/documents/marksheets")
    def mark_page():
        return page("Marksheet Desk", "marksheets")

    @app.get("/documents/admit-cards")
    def admit_page():
        return page("Admit Card Desk", "admit-cards")

    @app.get("/api/documents/templates")
    def templates():
        return guard(lambda: actor() and jsonify({"synthetic": True, "templates": list_templates()}))

    @app.get("/api/documents/audit")
    def audit():
        def action():
            _role, school = actor()
            return jsonify({"synthetic": True, "events": log().visible(school)})

        return guard(action)

    @app.post("/api/documents/id-cards/preview")
    def id_preview():
        def action():
            role, school = actor()
            csrf(role)
            return jsonify(preview_id_cards(app.config["EDUNEXA_STUDENTS"], app.config["EDUNEXA_DOMAINS"], payload(), school))

        return guard(action)

    @app.post("/api/documents/id-cards")
    @app.post("/documents/id-cards")
    def id_generate():
        def action():
            role, school = actor()
            csrf(role)
            result = generate_id_cards(
                app.config["EDUNEXA_STUDENTS"],
                app.config["EDUNEXA_DOMAINS"],
                payload(),
                school,
                app.config.get("EDUNEXA_DOCUMENT_OUTPUT"),
                app.config.get("EDUNEXA_DOCUMENT_ASSETS"),
                log(),
            )
            if wants_json(request):
                return jsonify(result), 201
            return shell("ID Card Desk", "<p class='note'>Generated " + " ".join(result["files"]) + "</p>", csrf=None, mode=role), 201

        return guard(action)

    @app.post("/api/documents/marksheets/preview")
    def mark_preview():
        def action():
            role, school = actor()
            csrf(role)
            return jsonify(preview_marksheet(app.config["EDUNEXA_STUDENTS"], app.config["EDUNEXA_DOMAINS"], payload(), school))

        return guard(action)

    @app.post("/api/documents/marksheets")
    @app.post("/documents/marksheets")
    def mark_generate():
        def action():
            role, school = actor()
            csrf(role)
            result = generate_marksheet(
                app.config["EDUNEXA_STUDENTS"],
                app.config["EDUNEXA_DOMAINS"],
                payload(),
                school,
                app.config.get("EDUNEXA_DOCUMENT_OUTPUT"),
                log(),
            )
            if wants_json(request):
                return jsonify(result), 201
            return shell("Marksheet Desk", "<p class='note'>Generated " + " ".join(result["files"]) + "</p>", csrf=None, mode=role), 201

        return guard(action)

    @app.post("/api/documents/admit-cards/preview")
    def admit_preview():
        def action():
            role, school = actor()
            csrf(role)
            return jsonify(preview_admit_card(app.config["EDUNEXA_STUDENTS"], app.config["EDUNEXA_DOMAINS"], payload(), school))

        return guard(action)

    @app.post("/api/documents/admit-cards")
    @app.post("/documents/admit-cards")
    def admit_generate():
        def action():
            role, school = actor()
            csrf(role)
            result = generate_admit_card(
                app.config["EDUNEXA_STUDENTS"],
                app.config["EDUNEXA_DOMAINS"],
                payload(),
                school,
                app.config.get("EDUNEXA_DOCUMENT_OUTPUT"),
                log(),
            )
            if wants_json(request):
                return jsonify(result), 201
            return shell("Admit Card Desk", "<p class='note'>Generated " + " ".join(result["files"]) + "</p>", csrf=None, mode=role), 201

        return guard(action)

    @app.get("/api/documents/files/<name>")
    def download(name: str):
        def action():
            _role, school = actor()
            if not _FILE.fullmatch(name):
                raise ValidationError("filesystem paths are not accepted")
            if not log().allows(name, school):
                raise AuthorizationError("school session cannot read another school")
            root = app.config.get("EDUNEXA_DOCUMENT_OUTPUT")
            if not hasattr(root, "joinpath"):
                raise ValidationError("output directory is not configured")
            path = root.joinpath(name).resolve()
            if path.parent != root.resolve() or not path.is_file():
                raise ValidationError("output document is invalid")
            return send_file(path, as_attachment=True, download_name=name)

        return guard(action)
