# -*- coding: utf-8 -*-
"""Image-mapping manifest for questions the caller already holds.

A row is produced only for a supplied question. Files that are not named by
a question stay unmapped. The live image library is not listed or copied.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from .errors import ValidationError
from .paper_assets import classify_asset, resolve_asset
from .paper_image_map import live_mapping_block

_ROOT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,48}")
_STATUSES = {"VERIFIED", "MISSING", "INVALID", "UNRESOLVED", "NOT_REQUIRED"}


def build_image_mapping_manifest(
    questions: list[dict[str, object]],
    *,
    asset_root: str | None,
    asset_root_id: str,
    verified_at: str | None = None,
) -> dict[str, object]:
    root_id = _root_identifier(asset_root_id)
    stamp = verified_at.strip() if isinstance(verified_at, str) and verified_at.strip() else _stamp()
    if not isinstance(questions, list):
        raise ValidationError("question record is not valid")
    seen: set[int] = set()
    rows = []
    for question in questions:
        if not isinstance(question, dict) or isinstance(question.get("id"), bool):
            raise ValidationError("question identity is not valid")
        try:
            question_id = int(question["id"])
        except (KeyError, TypeError, ValueError):
            raise ValidationError("question identity is not valid") from None
        if question_id <= 0 or question_id in seen:
            raise ValidationError("question identity is duplicated")
        seen.add(question_id)
        rows.append(_row(question, question_id, asset_root, root_id, stamp))
    rows.sort(key=lambda item: int(item["question_id"]))
    if any(item["mapping_status"] not in _STATUSES for item in rows):
        raise ValidationError("question record is not valid")
    return {
        "live_mapping": live_mapping_block(),
        "asset_root_id": root_id,
        "verified_at": stamp,
        "rows": rows,
    }


def _row(
    question: dict[str, object],
    question_id: int,
    asset_root: str | None,
    root_id: str,
    stamp: str,
) -> dict[str, object]:
    stored = question.get("asset_name") if isinstance(question.get("asset_name"), str) else ""
    if not stored and isinstance(question.get("image_path"), str):
        stored = str(question.get("image_path"))
    evidence = question.get("source_evidence")
    source = evidence.strip() if isinstance(evidence, str) and evidence.strip() else "synthetic-fixture"
    row: dict[str, object] = {
        "question_id": question_id,
        "stored_path": stored,
        "normalized_relative": "",
        "asset_root_id": root_id,
        "existence": "not_applicable",
        "validation_status": "not_checked",
        "evidence": source,
        "verified_at": stamp,
        "mapping_status": "NOT_REQUIRED",
    }
    if not stored.strip():
        if str(question.get("question_type") or "").strip().lower() == "image":
            row["mapping_status"] = "UNRESOLVED"
            row["existence"] = "absent"
            row["evidence"] = "image-path-not-stored"
        return row
    probe = {"asset_name": stored}
    try:
        state = classify_asset(probe, asset_root)
    except ValidationError as exc:
        text = str(exc)
        row["mapping_status"] = "INVALID"
        row["validation_status"] = "invalid"
        row["existence"] = "present" if "corrupt" in text or "oversized" in text else "absent"
        row["evidence"] = "path-rejected" if "path" in text else "image-validation"
        return row
    if state == "unsupported":
        row["mapping_status"] = "INVALID"
        row["validation_status"] = "invalid"
        row["existence"] = "absent"
        row["evidence"] = "image-validation"
        return row
    if state == "unresolved" and not asset_root:
        row["mapping_status"] = "UNRESOLVED"
        row["existence"] = "absent"
        row["evidence"] = "root-not-configured"
        return row
    if state != "resolved" or not asset_root:
        row["mapping_status"] = "MISSING"
        row["existence"] = "absent"
        row["evidence"] = "configured-asset-root"
        return row
    resolved = resolve_asset(asset_root, stored)
    root = Path(asset_root).resolve()
    row["normalized_relative"] = resolved.resolve().relative_to(root).as_posix()
    row["existence"] = "present"
    row["validation_status"] = "valid"
    row["mapping_status"] = "VERIFIED"
    row["evidence"] = "configured-asset-root"
    return row


def _root_identifier(value: str) -> str:
    if not isinstance(value, str) or not _ROOT_ID.fullmatch(value):
        raise ValidationError("asset root identifier is not valid")
    return value


def _stamp() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
