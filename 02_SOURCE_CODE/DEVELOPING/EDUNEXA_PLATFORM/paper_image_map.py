# -*- coding: utf-8 -*-
"""Synthetic question-image mapping check.

A stored path is resolved only inside the configured asset root. This module
does not open a live question bank and does not read a live image folder.
Live question-to-file links stay blocked until a separate evidence export exists.
"""
from __future__ import annotations

from pathlib import Path

from .errors import ValidationError
from .paper_assets import classify_asset, resolve_asset

LIVE_MAPPING_STATUS = "BLOCKED"


def live_mapping_block() -> dict[str, str]:
    return {
        "status": LIVE_MAPPING_STATUS,
        "reason": "per-question image links were not established",
        "required_evidence": "an exported question id and stored relative image path, without opening the live question bank or copying image files",
    }


def inspect_question(question: dict[str, object], asset_root: str | None) -> dict[str, object]:
    question_id = int(question["id"])
    stored = question.get("asset_name") if isinstance(question.get("asset_name"), str) else ""
    row: dict[str, object] = {
        "question_id": question_id,
        "stored_path": stored,
        "resolved_relative": "",
        "exists": False,
        "valid": False,
        "status": "not_declared",
        "evidence": "synthetic-question",
    }
    if not stored.strip():
        return row
    try:
        state = classify_asset(question, asset_root)
    except ValidationError as exc:
        text = str(exc)
        row["evidence"] = "configured-asset-root"
        if "path" in text:
            row["status"] = "outside_root"
        elif "format" in text:
            row["status"] = "unsupported"
        else:
            row["exists"] = "corrupt" in text
            row["status"] = "invalid"
        return row
    if state == "unsupported":
        row["status"] = "unsupported"
        row["evidence"] = "configured-asset-root"
        return row
    if state == "unresolved":
        row["status"] = "missing" if asset_root else "root_not_configured"
        row["evidence"] = "configured-asset-root" if asset_root else "root-not-configured"
        return row
    if state != "resolved" or not asset_root:
        row["status"] = "missing"
        return row
    resolved = resolve_asset(asset_root, stored)
    root = Path(asset_root).resolve()
    row["resolved_relative"] = resolved.resolve().relative_to(root).as_posix()
    row["exists"] = True
    row["valid"] = True
    row["status"] = "resolved"
    row["evidence"] = "configured-asset-root"
    return row


def build_image_manifest(questions: list[dict[str, object]], asset_root: str | None) -> dict[str, object]:
    return {
        "live_integration": live_mapping_block(),
        "rows": [inspect_question(question, asset_root) for question in questions],
    }
