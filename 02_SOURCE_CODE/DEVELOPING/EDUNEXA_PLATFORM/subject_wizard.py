# -*- coding: utf-8 -*-
"""Wizard steps that stay inside the synthetic enrollment store."""
from __future__ import annotations

from .subject_catalog import catalog
from .subject_drafts import EnrollmentDrafts
from .subject_paper_adapter import open_paper_draft
from .paper_builder import PaperStore


def save_draft(
    drafts: EnrollmentDrafts,
    payload: dict[str, object],
    owner: str,
    template_root: str | None = None,
) -> dict[str, object]:
    return drafts.create(payload, owner, template_root)


def reopen_draft(drafts: EnrollmentDrafts, owner: str, draft_id: int) -> dict[str, object] | None:
    return drafts.get(owner, draft_id)


def edit_draft(
    drafts: EnrollmentDrafts,
    owner: str,
    draft_id: int,
    payload: dict[str, object],
) -> dict[str, object] | None:
    return drafts.update(owner, draft_id, payload)


def handoff(
    drafts: EnrollmentDrafts,
    papers: PaperStore,
    owner: str,
    draft_id: int,
    *,
    school_code: str,
    question_ids: list[dict[str, int]],
    asset_root: str | None = None,
) -> dict[str, object] | None:
    enrollment = drafts.get(owner, draft_id)
    if enrollment is None:
        return None
    return open_paper_draft(
        papers,
        enrollment,
        owner,
        school_code=school_code,
        question_ids=question_ids,
        asset_root=asset_root,
    )


def describe_catalog() -> dict[str, object]:
    return catalog()
