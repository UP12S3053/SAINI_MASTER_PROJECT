# -*- coding: utf-8 -*-
"""Text lines shared by the preview and the PDF."""
from __future__ import annotations


def marksheet_lines(student: dict[str, object], school_name: str, result: dict[str, object]) -> list[str]:
    lines = [
        "SYNTHETIC MARKSHEET",
        school_name,
        str(student["student_name"]),
        str(student["synthetic_id"]),
        str(student["school_code"]),
        "Class " + str(student["class"]),
        "rule " + str(result["rule_version"]),
    ]
    for row in result["rows"]:
        if row["status"] == "PRESENT":
            lines.append(f"{row['subject']} {row['obtained']} / {row['maximum']}")
        else:
            lines.append(f"{row['subject']} {row['status']}")
    lines.extend(
        [
            f"total {result['obtained']} / {result['maximum']}",
            "percentage " + str(result["percentage"]),
            "result " + str(result["result"]),
            "grade not declared",
            "division not declared",
        ]
    )
    return lines
