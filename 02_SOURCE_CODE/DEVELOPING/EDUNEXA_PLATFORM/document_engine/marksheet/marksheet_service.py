# -*- coding: utf-8 -*-
"""Marksheet generation. The student record is only read."""
from __future__ import annotations

from ...errors import ConflictError, ValidationError
from ..common.document_audit import GenerationLog, generation_event
from ..common.document_contracts import load_template
from ..common.document_output import require_directory, sha256_file
from ..common.document_validation import school_label, synthetic_ids
from .marksheet_layout import marksheet_lines
from .marksheet_renderer import write_marksheet
from .marksheet_rules import RULE_VERSION, calculate


def preview_marksheet(directory, domains, payload: dict[str, object], school_scope: str) -> dict[str, object]:
    template, student, school_name, result = _prepare(directory, domains, payload, school_scope)
    return {
        "synthetic": True,
        "document_type": "marksheet",
        "template_id": template["template_id"],
        "template_version": template["version"],
        "rule_version": RULE_VERSION,
        "lines": marksheet_lines(student, school_name, result),
        "result": result["result"],
        "percentage": result["percentage"],
        "grade": "unresolved",
        "writes_file": False,
    }


def generate_marksheet(directory, domains, payload: dict[str, object], school_scope: str, output_root: object, log: GenerationLog) -> dict[str, object]:
    template, student, school_name, result = _prepare(directory, domains, payload, school_scope)
    if payload.get("declare_grade") is True or payload.get("declare_division") is True:
        _fail(log, payload, str(template["template_id"]), int(template["version"]), student)
        raise ValidationError("grading rule is unresolved")
    lines = marksheet_lines(student, school_name, result)
    try:
        path = write_marksheet(
            f"synthetic-marksheet-{student['synthetic_id']}.pdf",
            lines,
            require_directory(output_root),
        )
    except (ValidationError, ConflictError):
        _fail(log, payload, str(template["template_id"]), int(template["version"]), student)
        raise
    digest = sha256_file(path)
    event = generation_event(
        document_type="marksheet",
        synthetic_id=str(student["synthetic_id"]),
        school_code=str(student["school_code"]),
        template_id=str(template["template_id"]),
        template_version=int(template["version"]),
        status="generated",
        files={path.name: digest},
    )
    log.add(event)
    return {
        "synthetic": True,
        "status": "generated",
        "files": [path.name],
        "lines": lines,
        "result": result,
        "audit": event,
    }


def _prepare(directory, domains, payload: dict[str, object], school_scope: str):
    template = load_template(payload.get("template_id"))
    if template["document_type"] != "marksheet":
        raise ValidationError("template was not found")
    sid = synthetic_ids(payload.get("synthetic_id"))[0]
    student = directory.document_source(sid, school_scope, "marksheet")
    school = domains.get("records", student["school_code"])
    if school is None:
        raise ValidationError("school is not in the records directory")
    result = calculate(payload.get("subjects"))
    return template, student, school_label(school["school_name"]), result


def _fail(log: GenerationLog, payload: dict[str, object], template_id: str, version: int, student: dict[str, object] | None = None) -> None:
    raw = payload.get("synthetic_id", "")
    log.add(
        generation_event(
            document_type="marksheet",
            synthetic_id=str(student["synthetic_id"]) if student else (raw if isinstance(raw, str) else ""),
            school_code=str(student["school_code"]) if student else "",
            template_id=template_id,
            template_version=version,
            status="failed",
            files={},
        )
    )
