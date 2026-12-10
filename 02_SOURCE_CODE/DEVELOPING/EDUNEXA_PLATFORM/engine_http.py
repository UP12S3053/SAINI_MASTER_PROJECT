# -*- coding: utf-8 -*-
"""Versioned HTTP boundary for the limited development engines.

Routes call adapters that were already constructed at startup. They do not
import a desktop assistant, a printer manager, or an OCR script. Callers
cannot choose a filesystem path.
"""
from __future__ import annotations

import re
import secrets
import sys
import time
from io import BytesIO
from pathlib import Path

from flask import Flask, jsonify, request, session
from PIL import Image
from werkzeug.exceptions import RequestEntityTooLarge

from .auth import require_csrf, require_teacher
from .contracts import reject_untrusted_paths
from .document_engine.common.document_audit import GenerationLog
from .errors import (
    AuthorizationError,
    ConfigurationError,
    ConflictError,
    PathRefusal,
    ValidationError,
)
from .logging_setup import log_event
from .pages import json_error, presented_token

_SCHOOL = re.compile(r"^[A-Z0-9]{2,20}$")
_BATCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_PDF_NAME = re.compile(r"^synthetic-idcard-SYN-[0-9]{6}-sheet\.pdf$")
_HEX = re.compile(r"^[0-9a-f]{64}$")
_MAX_JSON = 256 * 1024
_MAX_IMAGE = 2_000_000
_MAX_EDGE = 2000
_MAX_ROWS = 40
_RATE_LIMIT = 180
_RATE_WINDOW = 60.0
_ROW_FIELDS = (
    "school_code",
    "student_unique_id",
    "student_name",
    "father_name",
    "class",
    "address",
    "mob_number",
    "source",
)
_DRIVE_FIELDS = ("school_code", "student_unique_id", "student_name")


def register(app: Flask) -> None:
    app.config.setdefault("EDUNEXA_API_HITS", {})
    app.config.setdefault("EDUNEXA_PHOTO_TOKENS", {})

    def guard(action):
        try:
            _limit(app)
            return action()
        except AuthorizationError as exc:
            status = 401 if str(exc) == "teacher session required" else 403
            log_event("engine_api_refused", status=status)
            return json_error(str(exc), status)
        except ValidationError as exc:
            status = 413 if str(exc) == "request is too large" else 400
            log_event("engine_api_refused", status=status)
            return json_error(str(exc), status)
        except ConflictError as exc:
            log_event("engine_api_refused", status=409)
            return json_error(str(exc), 409)
        except PathRefusal as exc:
            log_event("engine_api_refused", status=403)
            return json_error(str(exc), 403)
        except ConfigurationError as exc:
            log_event("engine_api_refused", status=403)
            return json_error(str(exc), 403)
        except _LockHeld:
            log_event("engine_api_refused", status=409)
            return json_error("batch lock is held", 409)
        except RequestEntityTooLarge:
            return json_error("request is too large", 413)
        except _Down:
            log_event("engine_api_refused", status=503)
            return json_error("engine is not initialized", 503)

    def teacher() -> None:
        require_teacher(session)

    def write_token() -> None:
        teacher()
        require_csrf(session, presented_token(request))

    @app.get("/api/v1/system")
    def system_status():
        def action():
            teacher()
            config = app.config["EDUNEXA_CONFIG"]
            return jsonify(
                {
                    "environment": config.environment,
                    "secrets_configured": config.secrets_configured,
                    "root_policy": "explicit-non-production",
                    "listener": "in-process",
                }
            )

        return guard(action)

    @app.get("/api/v1/engines")
    def engines():
        def action():
            teacher()
            records = app.config.get("EDUNEXA_ENGINES")
            if records is None:
                return json_error("engine is not initialized", 503)
            return jsonify({"engines": [_public_record(record) for record in records]})

        return guard(action)

    @app.post("/api/v1/engines/<name>/<operation>")
    def blocked_operation(name: str, operation: str):
        def action():
            write_token()
            record = _record(app, name)
            if operation not in record["blocked_operations"]:
                raise ValidationError("operation is not blocked")
            log_event("engine_api_blocked", engine=name, operation=operation)
            return jsonify({"error": "operation is blocked", "status": "BLOCKED", "operation": operation}), 403

        return guard(action)

    @app.get("/api/v1/csv/<school>/status")
    def csv_status(school: str):
        def action():
            teacher()
            code = _school(school)
            return jsonify(_public(_need(app, "EDUNEXA_CSV").projection_status(code)))

        return guard(action)

    @app.get("/api/v1/csv/<school>")
    def csv_read(school: str):
        def action():
            teacher()
            code = _school(school)
            result = _need(app, "EDUNEXA_CSV").read_projection(code)
            return jsonify(
                {
                    "school_code": result["school_code"],
                    "sha256": result["sha256"],
                    "body": result["body"].decode("utf-8"),
                }
            )

        return guard(action)

    @app.post("/api/v1/csv/<school>")
    def csv_publish(school: str):
        def action():
            write_token()
            code = _school(school)
            body = _json_object()
            text = body.get("csv")
            if not isinstance(text, str) or len(text.encode("utf-8")) > _MAX_JSON:
                raise ValidationError("csv body is invalid")
            result = _need(app, "EDUNEXA_CSV").publish(code, text.encode("utf-8"))
            log_event("engine_api_csv", status=str(result.get("status", "")))
            return jsonify(_public(result))

        return guard(action)

    @app.post("/api/v1/assistant/source")
    def assistant_source():
        def action():
            write_token()
            body = _json_object()
            code = _school(body.get("school_code", ""))
            rows = _drive_rows(body.get("drive_rows"))
            result = _need(app, "EDUNEXA_ASSISTANT").select_enrollment_source(code, rows)
            log_event("engine_api_assistant", source=str(result.get("source", "")))
            return jsonify(_public(result))

        return guard(action)

    @app.post("/api/v1/assistant/workbook")
    def assistant_workbook():
        def action():
            write_token()
            body = _json_object()
            if body.get("check") != "configured":
                raise ValidationError("workbook check is not authorized")
            adapter = _need(app, "EDUNEXA_ASSISTANT")
            checked = adapter.require_workbook(adapter.context.workbook)
            log_event("engine_api_assistant", source="configured-workbook")
            return jsonify({"check": "configured", "present": checked.is_file()})

        return guard(action)

    @app.post("/api/v1/option-c/batches")
    def option_c_submit():
        def action():
            write_token()
            body = _json_object()
            code = _school(body.get("school_code", ""))
            batch = _batch(body.get("batch_id", ""))
            rows = _batch_rows(body.get("rows"), code)
            fingerprint = body.get("fixture_fingerprint")
            if not isinstance(fingerprint, str) or not _HEX.fullmatch(fingerprint):
                raise ValidationError("fixture fingerprint is invalid")
            adapter = _need(app, "EDUNEXA_OPTION_C")
            try:
                result = adapter.submit_fixture_batch(
                    code, batch, rows, fingerprint, adapter.context.workbook
                )
            except _lock_type() as exc:
                raise _LockHeld() from exc
            if result.get("approval_kind") != "test_fixture_not_audio":
                raise ConfigurationError("fixture approval label is missing")
            log_event("engine_api_option_c", status=str(result.get("status", "")))
            return jsonify(_public(result)), 201

        return guard(action)

    @app.get("/api/v1/option-c/batches/<batch_id>")
    def option_c_status(batch_id: str):
        def action():
            teacher()
            batch = _batch(batch_id)
            return jsonify(_public(_need(app, "EDUNEXA_OPTION_C").inspect_batch(batch)))

        return guard(action)

    @app.get("/api/v1/photo/capabilities")
    def photo_capabilities():
        def action():
            teacher()
            return jsonify(_need(app, "EDUNEXA_PHOTO").capabilities())

        return guard(action)

    @app.post("/api/v1/photo/images")
    def photo_upload():
        def action():
            write_token()
            uploaded = request.files.get("image")
            if uploaded is None:
                raise ValidationError("image is missing")
            payload = uploaded.read(_MAX_IMAGE + 1)
            if len(payload) > _MAX_IMAGE:
                return json_error("request is too large", 413)
            image = _decode_image(payload)
            token = secrets.token_hex(8) + ".png"
            context = app.config["EDUNEXA_ENGINE_CONTEXT"]
            destination = context.photo_intake / token
            destination.parent.mkdir(parents=True, exist_ok=True)
            image.save(destination, format="PNG")
            width, height = image.size
            image.close()
            app.config["EDUNEXA_PHOTO_TOKENS"][token] = token
            log_event("engine_api_photo", operation="inspect")
            return jsonify(
                {
                    "token": token,
                    "width": width,
                    "height": height,
                    "background_removed": False,
                    "ai": _need(app, "EDUNEXA_PHOTO").capabilities(),
                }
            ), 201

        return guard(action)

    @app.post("/api/v1/photo/images/<token>/resize")
    def photo_resize(token: str):
        def action():
            write_token()
            stored = app.config["EDUNEXA_PHOTO_TOKENS"].get(token)
            if stored != token or not _image_token(token):
                raise ValidationError("image was not found")
            body = _json_object()
            width = _edge(body.get("width"))
            height = _edge(body.get("height"))
            context = app.config["EDUNEXA_ENGINE_CONTEXT"]
            result = _need(app, "EDUNEXA_PHOTO").resize_image(
                context.photo_intake / token,
                context.photo_output / token,
                (width, height),
            )
            log_event("engine_api_photo", operation="resize")
            return jsonify(
                {
                    "token": token,
                    "width": result["width"],
                    "height": result["height"],
                    "background_removed": result["background_removed"],
                }
            )

        return guard(action)

    @app.post("/api/v1/id-cards")
    def id_cards():
        def action():
            write_token()
            body = _json_object()
            code = _school(body.get("school_code", ""))
            name = _label(body.get("student_name"), "student name")
            father = _label(body.get("father_name"), "father name")
            class_name = _label(body.get("class"), "class")
            roll = _label(body.get("roll_number"), "roll number")
            template_id = body.get("template_id", "idcard-legacy-85x55")
            if not isinstance(template_id, str) or "/" in template_id or "\\" in template_id:
                raise ValidationError("template was not found")
            context = app.config["EDUNEXA_ENGINE_CONTEXT"]
            photo_name = _asset_photo(app, body.get("photo_token"), context)
            domains = app.config["EDUNEXA_DOMAINS"]
            if domains.get("records", code) is None:
                domains.create("records", {"school_code": code, "school_name": "Synthetic School"})
            released = app.config["EDUNEXA_STUDENTS"].place_released_fixture(
                domains,
                {
                    "school_code": code,
                    "student_name": name,
                    "father_name": father,
                    "class": class_name,
                    "roll_number": roll,
                    "STUDENT_PHOTO_PATH": photo_name,
                },
            )
            output_token = secrets.token_hex(8)
            output = context.document_output / output_token
            generated = _need(app, "EDUNEXA_ID_CARD").generate(
                app.config["EDUNEXA_STUDENTS"],
                domains,
                str(released["synthetic_id"]),
                code,
                context.root / "06_MEDIA" / "ID_CARD_ASSETS",
                output,
                GenerationLog(),
                template_id,
            )
            pdf_name = next(name for name in generated["files"] if str(name).endswith(".pdf"))
            prepared = _pdf_facts(output / pdf_name)
            log_event("engine_api_id_card", status="generated")
            return jsonify(
                {
                    "synthetic": True,
                    "status": generated["status"],
                    "template_id": generated["template_id"],
                    "synthetic_id": released["synthetic_id"],
                    "files": generated["files"],
                    "output_token": output_token,
                    "tk_launched": generated["tk_launched"],
                    "pdf": prepared,
                }
            ), 201

        return guard(action)

    @app.post("/api/v1/print/prepare")
    def print_prepare():
        def action():
            write_token()
            body = _json_object()
            source_name = body.get("source_name")
            output_token = body.get("output_token")
            if not isinstance(source_name, str) or not _PDF_NAME.fullmatch(source_name):
                raise ValidationError("PDF name is not an authorized output")
            if not isinstance(output_token, str) or not re.fullmatch(r"[0-9a-f]{16}", output_token):
                raise ValidationError("PDF was not found")
            context = app.config["EDUNEXA_ENGINE_CONTEXT"]
            source = (context.document_output / output_token / source_name).resolve()
            if source.parent != (context.document_output / output_token).resolve() or not source.is_file():
                raise ValidationError("PDF was not found")
            result = _need(app, "EDUNEXA_PRINT").prepare_pdf(source, context.print_output)
            log_event("engine_api_print", status="prepared")
            return jsonify(result)

        return guard(action)

    @app.post("/api/v1/print/physical")
    def print_physical():
        def action():
            write_token()
            try:
                _need(app, "EDUNEXA_PRINT").physical_print()
            except ConfigurationError as exc:
                log_event("engine_api_blocked", engine="print", operation="physical_print")
                return jsonify(
                    {"error": str(exc), "status": "BLOCKED", "operation": "physical_print"}
                ), 403
            raise ConfigurationError("physical printing is disabled")

        return guard(action)


class _Down(Exception):
    """An adapter was removed from the application configuration."""


def _need(app: Flask, key: str):
    service = app.config.get(key)
    if service is None:
        raise _Down()
    return service


class _LockHeld(Exception):
    """A school batch lock is already held. No batch file is written."""


def _limit(app: Flask) -> None:
    identity = str(session.get("edunexa_session_id") or "anonymous")
    now = time.monotonic()
    bucket: dict[str, list[float]] = app.config["EDUNEXA_API_HITS"]
    recent = [stamp for stamp in bucket.get(identity, []) if now - stamp < _RATE_WINDOW]
    if len(recent) >= _RATE_LIMIT:
        raise AuthorizationError("rate limit exceeded")
    recent.append(now)
    bucket[identity] = recent


def _record(app: Flask, name: str) -> dict[str, object]:
    for record in app.config.get("EDUNEXA_ENGINES") or ():
        public = _public_record(record)
        if public["name"] == name:
            return public
    raise ValidationError("engine was not found")


def _public_record(record: object) -> dict[str, object]:
    data = {
        "name": record.name,
        "version": record.version,
        "availability": record.availability,
        "operations": list(record.operations),
        "blocked_operations": list(record.blocked_operations),
        "safety": record.safety,
        "integration": record.integration,
    }
    return data


def _json_object() -> dict[str, object]:
    if request.content_length is not None and request.content_length > _MAX_JSON:
        raise ValidationError("request is too large")
    raw = request.get_data(cache=True, as_text=False)
    if len(raw) > _MAX_JSON:
        raise ValidationError("request is too large")
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValidationError("invalid payload")
    reject_untrusted_paths(body)
    return body


def _school(value: object) -> str:
    code = str(value or "").strip().upper()
    if not _SCHOOL.fullmatch(code):
        raise ValidationError("school code is not valid")
    return code


def _batch(value: object) -> str:
    text = str(value or "").strip()
    if not _BATCH.fullmatch(text):
        raise ValidationError("batch id is not a single path segment")
    return text


def _label(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise ValidationError(name + " is invalid")
    text = " ".join(value.split())
    if not text or len(text) > 80 or any(mark in text for mark in ("/", "\\", "..")):
        raise ValidationError(name + " is invalid")
    return text


def _edge(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError("resize dimensions are invalid")
    if value < 1 or value > _MAX_EDGE:
        raise ValidationError("resize dimensions are invalid")
    return value


def _drive_rows(value: object):
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > _MAX_ROWS:
        raise ValidationError("drive rows are invalid")
    rows = []
    for item in value:
        if not isinstance(item, dict):
            raise ValidationError("drive rows are invalid")
        reject_untrusted_paths(item)
        rows.append({key: _label(item.get(key, ""), key) for key in _DRIVE_FIELDS if key in item})
    return rows


def _batch_rows(value: object, school: str) -> list[dict[str, str]]:
    if not isinstance(value, list) or not value or len(value) > _MAX_ROWS:
        raise ValidationError("batch rows are invalid")
    rows: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ValidationError("batch rows are invalid")
        reject_untrusted_paths(item)
        row = {key: "" for key in _ROW_FIELDS}
        row["school_code"] = school
        for key in _ROW_FIELDS:
            if key == "school_code":
                continue
            if key not in item:
                continue
            if not isinstance(item[key], str):
                raise ValidationError("batch rows are invalid")
            row[key] = " ".join(item[key].split())
        if not row["student_unique_id"]:
            raise ValidationError("student id is invalid")
        rows.append(row)
    return rows


def _image_token(token: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{16}\.png", token))


def _decode_image(payload: bytes) -> Image.Image:
    if not payload:
        raise ValidationError("image is unreadable")
    previous = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = _MAX_EDGE * _MAX_EDGE
    try:
        try:
            image = Image.open(BytesIO(payload))
            image.load()
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValidationError("image is unreadable") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous
    if image.format not in {"PNG", "JPEG"}:
        image.close()
        raise ValidationError("unsupported image")
    if max(image.size) > _MAX_EDGE:
        image.close()
        raise ValidationError("image is too large")
    return image


def _asset_photo(app: Flask, token: object, context) -> str:
    assets = context.root / "06_MEDIA" / "ID_CARD_ASSETS"
    assets.mkdir(parents=True, exist_ok=True)
    if token is None:
        name = secrets.token_hex(8) + ".png"
        Image.new("RGB", (24, 30), (180, 30, 30)).save(assets / name, format="PNG")
        return name
    if not isinstance(token, str) or not _image_token(token):
        raise ValidationError("image was not found")
    if app.config["EDUNEXA_PHOTO_TOKENS"].get(token) != token:
        raise ValidationError("image was not found")
    source = context.photo_intake / token
    if not source.is_file():
        raise ValidationError("image was not found")
    destination = assets / token
    destination.write_bytes(source.read_bytes())
    return token


def _pdf_facts(path: Path) -> dict[str, object]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    page = reader.pages[0]
    return {
        "name": path.name,
        "pages": len(reader.pages),
        "width_points": round(float(page.mediabox.width), 2),
        "height_points": round(float(page.mediabox.height), 2),
    }


def _public(value: object) -> object:
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if "path" in lowered:
                continue
            if lowered == "archive":
                cleaned["archived"] = item is not None
                continue
            cleaned[key] = _public(item)
        return cleaned
    if isinstance(value, list):
        return [_public(item) for item in value]
    if isinstance(value, Path):
        raise ValidationError("response contained a filesystem path")
    return value


def _lock_type():
    package = Path(__file__).resolve().parents[2] / "RUNTIME" / "CSV_SYNC"
    if str(package) not in sys.path:
        sys.path.insert(0, str(package))
    from edunexa_csv.safety import LockContention

    return LockContention
