# -*- coding: utf-8 -*-
"""Open a P3 paper draft from one enrollment. No workbook or database is written."""
from __future__ import annotations

from .paper_builder import PaperStore
from .subject_selection import paper_context


def open_paper_draft(
    papers: PaperStore,
    enrollment: dict[str, object],
    owner: str,
    *,
    school_code: str,
    question_ids: list[dict[str, int]],
    asset_root: str | None = None,
) -> dict[str, object]:
    context = paper_context(enrollment)
    draft = papers.create_draft(
        owner,
        school_code=school_code,
        board=context["board"],
        class_level=context["class_level"],
        subject=context["subject"],
        question_ids=question_ids,
        asset_root=asset_root,
    )
    return {
        "synthetic": True,
        "enrollment_id": enrollment["id"],
        "subject_code": context["subject_code"],
        "paper": draft,
    }
