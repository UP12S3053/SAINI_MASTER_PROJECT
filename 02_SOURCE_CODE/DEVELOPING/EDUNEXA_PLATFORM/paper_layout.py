# -*- coding: utf-8 -*-
"""Layout facts for one paper. Question rows stay separate from these labels."""
from __future__ import annotations

from .paper_validator import CONFIRMED_TIME, ordered_questions


def _school_name(draft: dict[str, object]) -> str:
    name = draft.get("school_name")
    code = str(draft["school_code"])
    if not isinstance(name, str):
        return ""
    cleaned = name.strip()
    if not cleaned or cleaned == code:
        return ""
    return cleaned


def build_layout(draft: dict[str, object]) -> dict[str, object]:
    questions = ordered_questions(
        list(draft["questions"]),  # type: ignore[arg-type]
        list(draft["sections"]),  # type: ignore[arg-type]
    )
    total = sum(int(item["marks"]) for item in questions)
    sections: list[dict[str, object]] = []
    by_id = {int(item["id"]): item for item in questions}
    number = 1
    for section in draft["sections"]:  # type: ignore[union-attr]
        rows = []
        for qid in section["question_ids"]:
            row = dict(by_id[int(qid)])
            row["number"] = number
            number += 1
            rows.append(row)
        sections.append({"name": str(section["name"]), "questions": rows})
    return {
        "school_label": str(draft["school_code"]),
        "school_name": _school_name(draft),
        "class_level": str(draft["class_level"]),
        "subject": str(draft["subject"]),
        "time_label": CONFIRMED_TIME,
        "total_marks": total,
        "sections": sections,
        "paper_code": f"SYN-DRAFT-{int(draft['id'])}",
        "synthetic": True,
    }
