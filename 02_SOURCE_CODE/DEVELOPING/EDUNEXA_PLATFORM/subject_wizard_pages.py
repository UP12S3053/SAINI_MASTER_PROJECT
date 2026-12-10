# -*- coding: utf-8 -*-
"""Subject Enrollment Wizard pages. The live catalog and workbook are not used."""
from __future__ import annotations

from html import escape

from flask import Flask, jsonify, redirect, request, session

from .auth import require_csrf, require_teacher
from .contracts import reject_untrusted_paths
from .errors import AuthorizationError, ConflictError, ValidationError
from .pages import json_error, presented_token, shell, wants_json
from .paper_validator import coerce_question_ids
from .subject_catalog import catalog
from .subject_wizard import describe_catalog, edit_draft, handoff, reopen_draft, save_draft


def register(app: Flask) -> None:
    def drafts():
        return app.config["EDUNEXA_ACCOUNTS"]._enrollments

    def papers():
        return app.config["EDUNEXA_PAPER"]

    @app.get("/admin/subjects")
    def subjects_page():
        try:
            owner = _owner(write=False)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        return shell(
            "Subject Enrollment Wizard",
            _wizard_body(drafts().visible(owner), str(session.get("edunexa_csrf", ""))),
            csrf=str(session.get("edunexa_csrf", "")),
            mode="teacher",
        )

    @app.post("/admin/subjects")
    @app.post("/api/subjects")
    def create_subject():
        try:
            owner = _owner(write=True)
            payload = _payload()
            reject_untrusted_paths(payload)
            saved = save_draft(drafts(), payload, owner, _template_root(app))
        except (AuthorizationError, ValidationError, ConflictError) as exc:
            return _failure(exc)
        if wants_json(request):
            return jsonify(saved), 201
        return redirect("/admin/subjects")

    @app.get("/api/subjects")
    def subjects_api():
        try:
            owner = _owner(write=False)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        facts = describe_catalog()
        facts["enrollments"] = drafts().visible(owner)
        return jsonify(facts)

    @app.get("/admin/subjects/<int:draft_id>")
    @app.get("/api/subjects/<int:draft_id>")
    def read_subject(draft_id: int):
        try:
            owner = _owner(write=False)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        found = reopen_draft(drafts(), owner, draft_id)
        if found is None:
            return json_error("enrollment was not found", 404)
        if wants_json(request):
            return jsonify(found)
        return shell(
            "Enrollment draft",
            _review_body(found, papers(), str(session.get("edunexa_csrf", ""))),
            csrf=str(session.get("edunexa_csrf", "")),
            mode="teacher",
        )

    @app.post("/admin/subjects/<int:draft_id>")
    @app.post("/api/subjects/<int:draft_id>")
    def update_subject(draft_id: int):
        try:
            owner = _owner(write=True)
            payload = _payload()
            reject_untrusted_paths(payload)
            saved = edit_draft(drafts(), owner, draft_id, payload)
        except (AuthorizationError, ValidationError, ConflictError) as exc:
            return _failure(exc)
        if saved is None:
            return json_error("enrollment was not found", 404)
        if wants_json(request):
            return jsonify(saved)
        return redirect(f"/admin/subjects/{draft_id}")

    @app.post("/admin/subjects/<int:draft_id>/paper")
    @app.post("/api/subjects/<int:draft_id>/paper")
    def open_paper(draft_id: int):
        try:
            owner = _owner(write=True)
            payload = _payload()
            reject_untrusted_paths(payload)
            opened = handoff(
                drafts(),
                papers(),
                owner,
                draft_id,
                school_code=str(payload.get("school_code", "")),
                question_ids=coerce_question_ids(payload.get("question_ids")),
                asset_root=_asset_root(app),
            )
        except (AuthorizationError, ValidationError, ConflictError) as exc:
            return _failure(exc)
        if opened is None:
            return json_error("enrollment was not found", 404)
        if wants_json(request):
            return jsonify(opened), 201
        paper = opened["paper"]
        body = (
            "<p>Synthetic paper draft only. The live question bank was not opened.</p>"
            f"<p>Draft {int(paper['id'])} for {escape(str(opened['subject_code']))}.</p>"
            f'<p><a href="/paper/drafts/{int(paper["id"])}/preview">Preview</a></p>'
        )
        return shell("Paper draft", body, csrf=str(session.get("edunexa_csrf", "")), mode="teacher"), 201


def _owner(*, write: bool) -> str:
    require_teacher(session)
    if write:
        require_csrf(session, presented_token(request))
    owner = session.get("edunexa_session_id")
    if not isinstance(owner, str) or not owner:
        raise AuthorizationError("teacher session required")
    return owner


def _payload() -> dict[str, object]:
    if request.is_json or request.path.startswith("/api/"):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise ValidationError("invalid payload")
        return body
    payload: dict[str, object] = {key: request.form.get(key, "") for key in request.form}
    if request.form.getlist("question_ids"):
        payload["question_ids"] = request.form.getlist("question_ids")
    return payload


def _template_root(app: Flask) -> str | None:
    value = app.config.get("EDUNEXA_TEMPLATE_ROOT")
    return value if isinstance(value, str) and value else None


def _asset_root(app: Flask) -> str | None:
    value = app.config.get("EDUNEXA_PAPER_ASSETS")
    return value if isinstance(value, str) and value else None


def _failure(exc: Exception):
    if isinstance(exc, AuthorizationError):
        status = 401 if str(exc) == "teacher session required" else 403
        return json_error(str(exc), status)
    status = 409 if isinstance(exc, ConflictError) else 400
    if wants_json(request):
        return json_error(str(exc), status)
    csrf = str(session.get("edunexa_csrf", ""))
    body = f'<p class="error">{escape(str(exc))}</p><p><a href="/admin/subjects">Back</a></p>'
    return shell("Subject Enrollment Wizard", body, csrf=csrf, mode="teacher"), status


def _options(values: list[str] | tuple[str, ...], selected: str = "") -> str:
    return "".join(
        f'<option value="{escape(value)}"{" selected" if value == selected else ""}>{escape(value)}</option>'
        for value in values
    )


def _wizard_body(rows: list[dict[str, object]], csrf: str) -> str:
    facts = catalog()
    boards = facts["boards"]
    board_code = str(boards[0]["code"]) if isinstance(boards, list) and boards else ""
    listing = (
        "<ul class='clean'>"
        + "".join(
            f'<li><a href="/admin/subjects/{int(item["id"])}">{escape(str(item["subject_code"]))}</a> '
            f'{escape(str(item["status"]))} activated {int(item["activated"])}</li>'
            for item in rows
        )
        + "</ul>"
        if rows
        else '<p class="empty">No subject enrollments yet.</p>'
    )
    return (
        "<ol>"
        "<li>Choose the synthetic board, class, and subject.</li>"
        "<li>Choose content type and template policy.</li>"
        "<li>Review and save a DRAFT. Activation is not available.</li>"
        "</ol>"
        '<p class="note">Synthetic catalog only. The live board list is not connected. '
        "Saving does not activate a subject or open the live question bank.</p>"
        f"{listing}"
        '<form class="stack" method="post" action="/admin/subjects">'
        f'<input type="hidden" name="csrf_token" value="{escape(csrf)}">'
        f'<label for="board_code">Board</label><select id="board_code" name="board_code">{_options([board_code], board_code)}</select>'
        f'<label for="class_level">Class</label><select id="class_level" name="class_level">{_options(facts["classes"], "III")}</select>'
        f'<label for="subject">Subject</label><select id="subject" name="subject">{_options(facts["subjects"], "MATH")}</select>'
        f'<label for="content_type">Content type</label><select id="content_type" name="content_type">{_options(facts["content_types"])}</select>'
        f'<label for="template_policy">Template policy</label><select id="template_policy" name="template_policy">{_options(facts["template_policies"])}</select>'
        "<p>Review: this saves one inactive DRAFT for the selected board, class, and subject.</p>"
        '<button type="submit">Create draft enrollment</button></form>'
    )


def _review_body(enrollment: dict[str, object], papers, csrf: str) -> str:
    questions = papers.list_questions("1", str(enrollment["class_level"]), str(enrollment["subject"]))
    choices = "".join(
        f'<label><input type="checkbox" name="question_ids" value="{int(row["id"])}"> '
        f'{escape(str(row["stem"]))}</label>'
        for row in questions
    ) or '<p class="empty">No synthetic questions for this subject.</p>'
    return (
        "<ol><li>Draft</li><li>Review</li><li>Paper setter</li></ol>"
        f"<p>Code {escape(str(enrollment['subject_code']))}. "
        f"Status {escape(str(enrollment['status']))}. Activated {int(enrollment['activated'])}.</p>"
        '<p class="note">This is a synthetic draft. It is not a live enrollment.</p>'
        f'<form class="stack" method="post" action="/admin/subjects/{int(enrollment["id"])}">'
        f'<input type="hidden" name="csrf_token" value="{escape(csrf)}">'
        '<label for="class_level">Class</label><input id="class_level" name="class_level" value="">'
        '<button type="submit">Keep draft</button></form>'
        f'<form class="stack" method="post" action="/admin/subjects/{int(enrollment["id"])}/paper">'
        f'<input type="hidden" name="csrf_token" value="{escape(csrf)}">'
        '<label for="school_code">School code</label><input id="school_code" name="school_code">'
        f"{choices}"
        '<button type="submit">Open paper draft</button></form>'
    )
