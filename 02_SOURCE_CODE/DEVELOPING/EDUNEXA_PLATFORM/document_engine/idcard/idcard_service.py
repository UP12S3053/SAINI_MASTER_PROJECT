# -*- coding: utf-8 -*-
"""ID card generation from a student-directory snapshot."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from ...errors import ConflictError, ValidationError
from ..common.document_assets import load_photo
from ..common.document_audit import GenerationLog, generation_event
from ..common.document_contracts import load_template
from ..common.document_output import require_directory, sha256_file
from ..common.document_validation import school_label, synthetic_ids
from .idcard_layout import qr_payload
from .idcard_renderer import write_cards


def preview_id_cards(directory, domains, payload: dict[str, object], school_scope: str) -> dict[str, object]:
    template, students, school_name = _prepare(directory, domains, payload, school_scope)
    student = students[0]
    return {
        "synthetic": True,
        "document_type": "id_card",
        "template_id": template["template_id"],
        "template_version": template["version"],
        "width_mm": template["width_mm"],
        "height_mm": template["height_mm"],
        "dpi": template["dpi"],
        "school_name": school_name,
        "synthetic_id": student["synthetic_id"],
        "qr_payload": qr_payload(str(student["school_code"]), str(student["synthetic_id"]), str(template["template_id"]), int(template["version"])),
        "photo_status": student["photo_status"],
        "writes_file": False,
    }


def generate_id_cards(directory, domains, payload: dict[str, object], school_scope: str, output_root: object, asset_root: object, log: GenerationLog) -> dict[str, object]:
    template, students, school_name = _prepare(directory, domains, payload, school_scope)
    photos: list[Image.Image | None] = []
    try:
        for student in students:
            token = str(student["photo_token"])
            if template["photo_required"] and not token:
                raise ValidationError("photo is required")
            photos.append(load_photo(asset_root, token) if token else None)
        written, payloads = write_cards(template, students, school_name, photos, require_directory(output_root))
    except (ValidationError, ConflictError, ValueError) as exc:
        _fail(log, template, students, str(exc))
        if isinstance(exc, ValueError):
            raise ValidationError(str(exc)) from exc
        raise
    files = {name: sha256_file(path) for name, path in written.items()}
    event = generation_event(
        document_type="id_card",
        synthetic_id=str(students[0]["synthetic_id"]),
        school_code=str(students[0]["school_code"]),
        template_id=str(template["template_id"]),
        template_version=int(template["version"]),
        status="generated",
        files=files,
    )
    log.add(event)
    return {
        "synthetic": True,
        "status": "generated",
        "template_id": template["template_id"],
        "template_version": template["version"],
        "files": sorted(files),
        "qr_payload": payloads[0],
        "audit": event,
    }


def _prepare(directory, domains, payload: dict[str, object], school_scope: str):
    template = load_template(payload.get("template_id"))
    if template["document_type"] != "id_card":
        raise ValidationError("template was not found")
    ids = synthetic_ids(payload.get("synthetic_id", payload.get("synthetic_ids")))
    students = [directory.document_source(item, school_scope, "id_card") for item in ids]
    schools = {str(item["school_code"]) for item in students}
    if len(schools) != 1:
        raise ValidationError("batch crosses schools")
    school = domains.get("records", schools.pop())
    if school is None:
        raise ValidationError("school is not in the records directory")
    return template, students, school_label(school["school_name"])


def _fail(log: GenerationLog, template: dict[str, object], students: list[dict[str, object]], _reason: str) -> None:
    if not students:
        return
    log.add(
        generation_event(
            document_type="id_card",
            synthetic_id=str(students[0]["synthetic_id"]),
            school_code=str(students[0]["school_code"]),
            template_id=str(template["template_id"]),
            template_version=int(template["version"]),
            status="failed",
            files={},
        )
    )
