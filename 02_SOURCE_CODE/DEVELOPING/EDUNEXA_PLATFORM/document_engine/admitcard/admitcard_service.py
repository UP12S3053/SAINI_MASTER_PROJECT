# -*- coding: utf-8 -*-
"""Admit-card generation. It does not invent a roll number or a center."""
from __future__ import annotations

from ...errors import ConflictError, ValidationError
from ..common.document_audit import GenerationLog, generation_event
from ..common.document_contracts import load_template
from ..common.document_output import require_directory, sha256_file
from ..common.document_validation import school_label, synthetic_ids
from .admitcard_layout import admit_lines
from .admitcard_renderer import write_admit_card
from .admitcard_schedule import examination


def preview_admit_card(directory, domains, payload: dict[str, object], school_scope: str) -> dict[str, object]:
    template, student, school_name, exam = _prepare(directory, domains, payload, school_scope)
    return {
        "synthetic": True,
        "document_type": "admit_card",
        "template_id": template["template_id"],
        "template_version": template["version"],
        "lines": admit_lines(student, school_name, exam),
        "writes_file": False,
    }


def generate_admit_card(directory, domains, payload: dict[str, object], school_scope: str, output_root: object, log: GenerationLog) -> dict[str, object]:
    template, student, school_name, exam = _prepare(directory, domains, payload, school_scope)
    lines = admit_lines(student, school_name, exam)
    try:
        path = write_admit_card(
            f"synthetic-admitcard-{student['synthetic_id']}.pdf",
            lines,
            require_directory(output_root),
        )
    except (ValidationError, ConflictError):
        _fail(log, student, template)
        raise
    digest = sha256_file(path)
    event = generation_event(
        document_type="admit_card",
        synthetic_id=str(student["synthetic_id"]),
        school_code=str(student["school_code"]),
        template_id=str(template["template_id"]),
        template_version=int(template["version"]),
        status="generated",
        files={path.name: digest},
    )
    log.add(event)
    return {"synthetic": True, "status": "generated", "files": [path.name], "lines": lines, "audit": event}


def _prepare(directory, domains, payload: dict[str, object], school_scope: str):
    template = load_template(payload.get("template_id"))
    if template["document_type"] != "admit_card":
        raise ValidationError("template was not found")
    sid = synthetic_ids(payload.get("synthetic_id"))[0]
    student = directory.document_source(sid, school_scope, "admit_card")
    if not str(student["roll_number"]).strip():
        raise ValidationError("roll number is not on the student record")
    if not directory.roll_is_unique(str(student["school_code"]), str(student["roll_number"]), str(student["synthetic_id"])):
        raise ConflictError("roll number is ambiguous")
    school = domains.get("records", student["school_code"])
    if school is None:
        raise ValidationError("school is not in the records directory")
    return template, student, school_label(school["school_name"]), examination(payload)


def _fail(log: GenerationLog, student: dict[str, object], template: dict[str, object]) -> None:
    log.add(
        generation_event(
            document_type="admit_card",
            synthetic_id=str(student["synthetic_id"]),
            school_code=str(student["school_code"]),
            template_id=str(template["template_id"]),
            template_version=int(template["version"]),
            status="failed",
            files={},
        )
    )
