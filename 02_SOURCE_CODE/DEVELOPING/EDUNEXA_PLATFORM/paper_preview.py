# -*- coding: utf-8 -*-
"""Preview model. It describes the paper that generation would write."""
from __future__ import annotations

from .paper_layout import build_layout
from .paper_validator import issue_list, preview_state


def build_preview(draft: dict[str, object]) -> dict[str, object]:
    public = public_draft(draft)
    layout = build_layout(draft)
    issues = issue_list(list(draft["questions"]))  # type: ignore[arg-type]
    state = preview_state(list(draft["questions"]), draft.get("document"))  # type: ignore[arg-type]
    public.update(
        {
            "preview_state": state,
            "issues": issues,
            "total_marks": layout["total_marks"],
            "time_label": layout["time_label"],
            "paper_code": layout["paper_code"],
            "sections": [
                {
                    "name": group["name"],
                    "questions": [
                        {
                            "number": item["number"],
                            "id": item["id"],
                            "stem": item["stem"],
                            "marks": item["marks"],
                            "asset_status": item["asset_status"],
                        }
                        for item in group["questions"]
                    ],
                }
                for group in layout["sections"]
            ],
            "images": image_flag(list(draft["questions"])),  # type: ignore[arg-type]
            "document": draft.get("document"),
        }
    )
    if draft.get("pdf"):
        public["pdf"] = draft["pdf"]
    if draft.get("outputs"):
        public["outputs"] = draft["outputs"]
    return public


def public_draft(draft: dict[str, object]) -> dict[str, object]:
    questions = []
    for item in draft["questions"]:  # type: ignore[union-attr]
        visible = dict(item)
        visible.pop("asset_name", None)
        questions.append(visible)
    return {
        "id": draft["id"],
        "school_code": draft["school_code"],
        "board_id": draft["board_id"],
        "class_level": draft["class_level"],
        "subject": draft["subject"],
        "questions": questions,
        "review_status": draft["review_status"],
        "document": draft.get("document"),
        "kept_existing": bool(draft.get("kept_existing")),
        "preview_state": preview_state(questions, draft.get("document")),
        "total_marks": sum(int(item["marks"]) for item in questions),
        "synthetic": True,
        "images": image_flag(questions),
    }


def image_flag(questions: list[dict[str, object]]) -> str:
    declared = [item for item in questions if item.get("asset_status") not in (None, "not_declared")]
    if not declared or any(item.get("asset_status") != "resolved" for item in declared):
        return "unresolved"
    return "resolved"
