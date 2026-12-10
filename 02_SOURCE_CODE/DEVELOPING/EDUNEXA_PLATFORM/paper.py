# -*- coding: utf-8 -*-
"""Paper Setter routes.

Question rows come from the synthetic bank. These routes do not open a
live question bank and do not write a paper workbook.
"""
from __future__ import annotations

from html import escape

from datetime import date
from pathlib import Path

from flask import Flask, jsonify, request, send_file, session

from .auth import require_csrf, require_teacher
from .contracts import reject_untrusted_paths
from .errors import AuthorizationError, ValidationError
from .pages import json_error, presented_token, shell, wants_json
from .paper_builder import PaperStore
from .paper_output_manifest import ManifestWriteError, OutputManifest
from .paper_register import PaperRegister, RegisterWriteError
from .paper_validator import PaperValidationError, coerce_question_ids
from .question_bank_adapter import live_source_block, school_scope_block
from .question_bank_import import public_question_preview
from .question_image_manifest import build_image_mapping_manifest
from .question_bank import (
    BOARD_CODE,
    BOARD_ID,
    BOARD_NAME,
    class_name as _class_name,
    subject_name as _subject_name,
)

__all__ = ["BOARD_CODE", "BOARD_ID", "BOARD_NAME", "PaperStore", "register"]


def register(app: Flask) -> None:
    def store() -> PaperStore:
        return app.config["EDUNEXA_PAPER"]

    def register_store() -> PaperRegister:
        return app.config["EDUNEXA_PAPER_REGISTER"]

    def manifest_store() -> OutputManifest:
        return app.config["EDUNEXA_PAPER_MANIFEST"]

    @app.get("/paper")
    def paper_page():
        board, cls, subject = "1", "III", "MATH"
        rows: list[dict[str, object]] = []
        error = ""
        try:
            _teacher_owner(write=False)
            if request.args:
                board, cls, subject = _filters(request.args.to_dict())
                rows = store().list_questions(board, cls, subject)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        except ValidationError as exc:
            rows = []
            error = str(exc)
        csrf = str(session.get("edunexa_csrf", ""))
        message = f'<p class="error">{escape(error)}</p>' if error else ""
        create = '<p class="empty">No synthetic questions for this filter.</p>'
        if rows and not error:
            choices = "".join(
                f'<label><input type="checkbox" name="question_ids" value="{int(row["id"])}"> '
                f'{escape(str(row["stem"]))}</label>'
                for row in rows
            )
            create = (
                f'<form class="stack" method="post" action="/paper/drafts">{choices}'
                f'<input type="hidden" name="csrf_token" value="{escape(csrf)}">'
                '<label for="school_code">School code</label><input id="school_code" name="school_code">'
                f'<input type="hidden" name="board" value="{escape(board)}">'
                f'<input type="hidden" name="class_level" value="{escape(cls)}">'
                f'<input type="hidden" name="subject" value="{escape(subject)}">'
                '<button type="submit">Create draft</button></form>'
            )
        body = (
            '<p>Synthetic questions stay in this desk. The live question bank is not open, and live image links stay unresolved.</p>'
            f"{message}"
            '<form class="stack" method="get" action="/paper">'
            f'<label for="board">Board</label><input id="board" name="board" value="{escape(board)}">'
            f'<label for="class">Class</label><input id="class" name="class" value="{escape(cls)}">'
            f'<label for="subject">Subject</label><input id="subject" name="subject" value="{escape(subject)}">'
            '<button type="submit">Show questions</button></form>'
            f"{create}"
        )
        return shell("Paper Setter", body, csrf=csrf, mode="teacher")

    @app.get("/api/paper/questions")
    def questions_api():
        try:
            _teacher_owner(write=False)
            board, cls, subject = _filters(request.args.to_dict())
            rows = store().list_questions(board, cls, subject, **_extra_filters(request.args.to_dict()))
        except AuthorizationError:
            return json_error("teacher session required", 401)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        return jsonify(
            {
                "board_id": BOARD_ID,
                "board_code": BOARD_CODE,
                "board_name": BOARD_NAME,
                "fixture": True,
                "live_source": live_source_block(),
                "questions": rows,
            }
        )

    @app.post("/api/paper/questions/import")
    def import_questions():
        try:
            _teacher_owner(write=True)
            payload = _draft_payload()
            reject_untrusted_paths(payload)
            _reject_client_paths(payload)
            evidence = payload.get("evidence", "")
            imported = store().import_questions(payload.get("records"), evidence if isinstance(evidence, str) else "")
        except (AuthorizationError, ValidationError) as exc:
            return _draft_failure(exc)
        return jsonify(
            {
                "imported": imported,
                "live_source": live_source_block(),
                "school_scope": school_scope_block(),
            }
        )

    @app.post("/api/paper/questions/import-preview")
    def import_preview():
        try:
            _teacher_owner(write=True)
            payload = _draft_payload()
            _reject_import_request(payload)
            preview = store().preview_question_import(
                _configured_question_source(app),
                enabled=_question_import_enabled(app),
                asset_root=_asset_root(app),
                asset_root_id="configured-question-source",
            )
        except (AuthorizationError, ValidationError) as exc:
            return _import_failure(exc)
        return jsonify(public_question_preview(preview))

    @app.post("/api/paper/questions/import-commit")
    def import_commit():
        try:
            _teacher_owner(write=True)
            payload = _draft_payload()
            _reject_import_request(payload)
            import_id = payload.get("import_id", "")
            result = store().commit_question_import(
                _configured_question_source(app),
                import_id if isinstance(import_id, str) else "",
                enabled=_question_import_enabled(app),
                asset_root=_asset_root(app),
                asset_root_id="configured-question-source",
            )
        except (AuthorizationError, ValidationError) as exc:
            return _import_failure(exc)
        return jsonify(result)

    @app.get("/api/paper/questions/image-manifest")
    def image_manifest():
        try:
            _teacher_owner(write=False)
            manifest = build_image_mapping_manifest(
                store().question_snapshot(),
                asset_root=_asset_root(app),
                asset_root_id=request.args.get("asset_root_id", ""),
            )
        except AuthorizationError:
            return json_error("teacher session required", 401)
        except ValidationError as exc:
            return json_error(str(exc), 400)
        return jsonify(manifest)

    @app.get("/api/paper/questions/<int:question_id>")
    def question_api(question_id: int):
        try:
            _teacher_owner(write=False)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        row = store().bank.get(question_id)
        if row is None:
            return json_error("question was not found", 404)
        return jsonify(row)

    @app.post("/paper/drafts")
    @app.post("/api/paper/drafts")
    def create_draft():
        try:
            owner = _teacher_owner(write=True)
            payload = _draft_payload()
            reject_untrusted_paths(payload)
            _reject_client_paths(payload)
            _reject_unconfirmed(payload)
            draft = store().create_draft(
                owner,
                school_code=str(payload.get("school_code", "")),
                board=str(payload.get("board", payload.get("board_id", ""))),
                class_level=str(payload.get("class_level", payload.get("class", ""))),
                subject=str(payload.get("subject", "")),
                question_ids=coerce_question_ids(payload.get("question_ids")),
                asset_root=_asset_root(app),
                sections=payload.get("sections"),
                time_label=payload.get("time_label"),
            )
        except (AuthorizationError, ValidationError) as exc:
            return _draft_failure(exc)
        if wants_json(request):
            return jsonify(draft)
        return _draft_html(draft, str(session.get("edunexa_csrf", "")))

    @app.get("/paper/drafts/<int:draft_id>")
    @app.get("/api/paper/drafts/<int:draft_id>")
    def read_draft(draft_id: int):
        try:
            owner = _teacher_owner(write=False)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        draft = store().get_draft(owner, draft_id)
        if draft is None:
            return json_error("draft not found", 404)
        if wants_json(request):
            return jsonify(draft)
        return _draft_html(draft, str(session.get("edunexa_csrf", "")))

    @app.post("/paper/drafts/<int:draft_id>")
    @app.post("/api/paper/drafts/<int:draft_id>")
    def edit_draft(draft_id: int):
        try:
            owner = _teacher_owner(write=True)
            payload = _draft_payload()
            reject_untrusted_paths(payload)
            _reject_client_paths(payload)
            draft = store().update_draft(owner, draft_id, payload, _asset_root(app))
        except (AuthorizationError, ValidationError) as exc:
            return _draft_failure(exc)
        if draft is None:
            return json_error("draft not found", 404)
        if wants_json(request):
            return jsonify(draft)
        return _draft_html(draft, str(session.get("edunexa_csrf", "")))

    @app.get("/paper/drafts/<int:draft_id>/preview")
    @app.get("/api/paper/drafts/<int:draft_id>/preview")
    def preview_draft(draft_id: int):
        try:
            owner = _teacher_owner(write=False)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        draft = store().preview(owner, draft_id)
        if draft is None:
            return json_error("draft not found", 404)
        if wants_json(request):
            return jsonify(draft)
        return _draft_html(draft, str(session.get("edunexa_csrf", "")))

    @app.post("/api/paper/drafts/<int:draft_id>/generate")
    def generate_draft(draft_id: int):
        try:
            owner = _teacher_owner(write=True)
            payload = _draft_payload()
            reject_untrusted_paths(payload)
            _reject_client_paths(payload)
            if store().get_draft(owner, draft_id) is None:
                return json_error("draft not found", 404)
            supplied_date = _paper_date(payload)
            student_quantity = _student_quantity(payload)
            output = app.config.get("EDUNEXA_PAPER_OUTPUT")
            if not isinstance(output, str) or not output:
                raise PaperValidationError("document output is not configured", "output_unconfigured")
            confirmed_name = _optional_school_name(app, str(store().get_draft(owner, draft_id)["school_code"]))
            draft = store().generate(owner, draft_id, output, _asset_root(app), confirmed_name)
        except (AuthorizationError, ValidationError) as exc:
            return _draft_failure(exc)
        if draft is None:
            return json_error("draft not found", 404)
        code = str(draft["paper_code"])
        paper_date = supplied_date
        if paper_date is None and register_store().find(Path(output), code) is None:
            paper_date = date.today().strftime("%d-%m-%Y")
        try:
            row = register_store().record(
                Path(output),
                paper_code=code,
                school_code=str(draft["school_code"]),
                school_name=_school_name(app, str(draft["school_code"])),
                class_level=str(draft["class_level"]),
                subject=str(draft["subject"]),
                paper_date=paper_date,
                student_quantity=student_quantity,
                status="generated",
            )
            manifest_store().record(
                Path(output),
                draft_id=int(draft["id"]),
                paper_code=code,
                school_code=str(draft["school_code"]),
                owner=owner,
                docx_name=str(draft["document"]),
                docx_sha256=str(draft["outputs"][0]["sha256"]),
                pdf_name=str(draft["pdf"]),
                pdf_sha256=str(draft["outputs"][1]["sha256"]),
                status="completed",
                registration_status="recorded",
            )
        except (RegisterWriteError, ManifestWriteError) as exc:
            saved = {
                "error": (
                    f"Demo file created ({draft['document']}), but PAPER REGISTER could not be updated."
                    if isinstance(exc, RegisterWriteError)
                    else f"Demo file created ({draft['document']}), but the output manifest could not be updated."
                ),
                "file": draft["document"],
                "pdf": draft.get("pdf"),
                "outputs": draft.get("outputs", []),
                "code": code,
            }
            store().withhold_publication(owner, int(draft["id"]))
            return jsonify(saved), 500
        draft["register"] = {"paper_code": row["paper_code"], "status": "recorded"}
        return jsonify(draft)

    @app.get("/download/<filename>")
    def download_paper(filename: str):
        try:
            _teacher_owner(write=False)
        except AuthorizationError:
            return json_error("teacher session required", 401)
        output = app.config.get("EDUNEXA_PAPER_OUTPUT")
        if not isinstance(output, str) or not output:
            return json_error("File not found.", 404)
        if not direct_download_name(filename):
            return json_error("Invalid filename.", 400)
        if Path(filename).suffix.lower() not in {".docx", ".pdf"}:
            return json_error("Invalid filename.", 400)
        session_owner = session.get("edunexa_session_id")
        if not isinstance(session_owner, str):
            return json_error("File not found.", 404)
        record = manifest_store().verify(Path(output), filename, session_owner)
        owner = store().output_owner(filename)
        if record is None or owner != session_owner:
            return json_error("File not found.", 404)
        target = (Path(output) / filename).resolve()
        root = Path(output).resolve()
        if target.parent != root or not target.is_file():
            return json_error("File not found.", 404)
        return send_file(target, as_attachment=True)


def _teacher_owner(*, write: bool) -> str:
    require_teacher(session)
    if write:
        require_csrf(session, presented_token(request))
    owner = session.get("edunexa_session_id")
    if not isinstance(owner, str) or not owner:
        raise AuthorizationError("teacher session required")
    return owner


def _question_import_enabled(app: Flask) -> bool:
    return app.config.get("EDUNEXA_QUESTION_IMPORT") is True and isinstance(_configured_question_source(app), str) and bool(_configured_question_source(app))


def _configured_question_source(app: Flask) -> str:
    value = app.config.get("EDUNEXA_QUESTION_SOURCE")
    return value if isinstance(value, str) else ""


def _reject_import_request(payload: dict[str, object]) -> None:
    reject_untrusted_paths(payload)
    _reject_client_paths(payload)
    blocked = {"source", "source_path", "import_path", "asset_root_id"}
    if any(key in payload for key in blocked):
        raise ValidationError("filesystem paths are not accepted")


def _import_failure(exc: Exception):
    if isinstance(exc, ValidationError) and str(exc) == "question import is disabled":
        return json_error(str(exc), 409)
    if isinstance(exc, ValidationError) and str(exc) == "question import did not finish":
        return json_error(str(exc), 500)
    return _draft_failure(exc)


def _filters(source: dict[str, str]) -> tuple[str, str, str]:
    board = source.get("board", "")
    class_level = source.get("class_level", "")
    class_name = source.get("class", "")
    if class_level and class_name and class_level.strip().upper() != class_name.strip().upper():
        raise ValidationError("Unsupported class: conflicting values")
    return board, class_level or class_name, source.get("subject", "")


def _extra_filters(source: dict[str, str]) -> dict[str, str]:
    if "chapter" in source:
        raise PaperValidationError("chapter is not a confirmed field", "chapter_unsupported")
    return {
        "question_type": source.get("question_type", ""),
        "topic": source.get("topic", ""),
        "marks": source.get("marks", ""),
        "difficulty": source.get("difficulty", ""),
    }


def direct_download_name(filename: str) -> bool:
    return Path(filename).name == filename and filename not in {".", ".."} and ":" not in filename and "\\" not in filename


def _paper_date(payload: dict[str, object]) -> str | None:
    if "paper_date" not in payload or payload.get("paper_date") in (None, ""):
        return None
    value = payload.get("paper_date")
    if not isinstance(value, str) or len(value) != 10 or value[2] != "-" or value[5] != "-":
        raise ValidationError("paper date is not valid")
    return value


def _student_quantity(payload: dict[str, object]) -> int | None:
    if "student_quantity" not in payload or payload.get("student_quantity") is None:
        return None
    value = payload.get("student_quantity")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValidationError("student quantity is not valid")
    return value


def _optional_school_name(app: Flask, code: str) -> str:
    try:
        name = _school_name(app, code)
    except RegisterWriteError:
        return ""
    return "" if name == code else name


def _school_name(app: Flask, code: str) -> str:
    domains = app.config["EDUNEXA_DOMAINS"]
    paper = domains.get("paper", code)
    records = domains.get("records", code)
    paper_name = str(paper["school_name"]) if paper else ""
    records_name = str(records["school_name"]) if records else ""
    if paper_name and records_name and paper_name != records_name:
        raise RegisterWriteError("school name conflicts across domains")
    return paper_name or records_name or code


def _asset_root(app: Flask) -> str | None:
    value = app.config.get("EDUNEXA_PAPER_ASSETS")
    return value if isinstance(value, str) and value else None


def _reject_unconfirmed(payload: dict[str, object]) -> None:
    if payload.get("template"):
        raise PaperValidationError("template is not configured", "template_missing")
    if "examination" in payload or "logo" in payload:
        raise PaperValidationError("examination name is not a confirmed field", "unconfirmed_field")


def _reject_client_paths(payload: dict[str, object]) -> None:
    for key in payload:
        if key.lower() in {"asset_name", "asset_root", "output_dir", "destination"}:
            raise ValidationError("filesystem paths are not accepted")


def _draft_html(draft: dict[str, object], csrf: str) -> str:
    items = draft["questions"]
    if not isinstance(items, list) or not items:
        listing = '<p class="empty">No questions on this draft.</p>'
    else:
        listing = "<ol>" + "".join(
            f"<li>{escape(str(item['stem']))} ({int(item['marks'])} marks)</li>"
            for item in items
        ) + "</ol>"
    kept = "<p>Existing questions were kept.</p>" if draft.get("kept_existing") else ""
    written = "A synthetic document was written." if draft.get("document") else "No document file was written."
    body = (
        f'<article class="note" data-draft="{int(draft["id"])}">'
        f"<p>School {escape(str(draft['school_code']))} · "
        f"{escape(str(draft['class_level']))} {escape(str(draft['subject']))}</p>"
        f"<p>{written} A question image is taken only from the configured image root.</p>"
        f"{kept}{listing}</article>"
        f'<form class="stack" method="post" action="/paper/drafts/{int(draft["id"])}">'
        f'<input type="hidden" name="csrf_token" value="{escape(csrf)}">'
        '<label for="question_ids">Replacement question ids</label>'
        '<input id="question_ids" name="question_ids">'
        '<button type="submit">Update draft</button></form>'
        f'<p><a href="/paper/drafts/{int(draft["id"])}/preview">Preview</a></p>'
    )
    return shell(f"Draft {int(draft['id'])}", body, csrf=csrf, mode="teacher")


def _draft_payload() -> dict[str, object]:
    if request.is_json or request.path.startswith("/api/"):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise ValidationError("invalid payload")
        return body
    payload: dict[str, object] = {key: request.form.get(key, "") for key in request.form}
    payload["question_ids"] = request.form.getlist("question_ids") or request.form.get("question_ids", "")
    return payload


def _draft_failure(exc: Exception):
    if isinstance(exc, AuthorizationError):
        text = str(exc)
        status = 401 if text == "teacher session required" else 403
        return json_error(text, status)
    if isinstance(exc, ValidationError):
        status = 400
        if isinstance(exc, PaperValidationError) and exc.code == "library_unavailable":
            status = 503
        elif isinstance(exc, PaperValidationError) and exc.code in {
            "unresolved_asset",
            "generation_failed",
            "output_unconfigured",
            "output_conflict",
        }:
            status = 409
        if wants_json(request):
            return json_error(str(exc), status)
        csrf = str(session.get("edunexa_csrf", ""))
        body = f'<p class="error">{escape(str(exc))}</p><p><a href="/paper">Back to paper</a></p>'
        return shell("Paper Setter", body, csrf=csrf, mode="teacher"), status
    raise exc
