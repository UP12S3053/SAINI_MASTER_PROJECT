# -*- coding: utf-8 -*-
"""Create one synthetic enrollment. The record stays DRAFT."""
from __future__ import annotations

import hashlib

from .errors import ConflictError
from .student_identity import allocate_synthetic_id, identity_key, normalize_label, optional_label, reject_production_uid
from .student_records import plan_fill


def new_record(
    *,
    sequence: int,
    school_code: str,
    payload: dict[str, object],
    existing_keys: set[tuple[str, str, str]],
) -> dict[str, object]:
    reject_production_uid(payload)
    name = normalize_label(payload.get("student_name", ""), "student name")
    father = optional_label(payload.get("father_name", ""))
    key = identity_key(school_code, name, father)
    if key in existing_keys:
        raise ConflictError("student identity is ambiguous")
    record = {
        "synthetic_id": allocate_synthetic_id(sequence),
        "school_code": school_code,
        "student_name": name,
        "father_name": father,
        "class": "",
        "mob_number": "",
        "address": "",
        "roll_number": "",
        "STUDENT_PHOTO_PATH": "",
        "GOOGLE_FILE_ID": "",
        "status": "DRAFT",
        "activated": 0,
        "version": 1,
    }
    fills = plan_fill(record, {key: value for key, value in payload.items() if key not in {"student_name", "father_name", "school_code"}})
    record.update(fills)
    record["fingerprint"] = fingerprint(record)
    return record


def fingerprint(record: dict[str, object]) -> str:
    material = "|".join(
        [
            str(record["school_code"]),
            str(record["synthetic_id"]),
            str(record["version"]),
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()
