# -*- coding: utf-8 -*-
"""Admit-card lines. Roll number and center come from the caller snapshot."""
from __future__ import annotations


def admit_lines(student: dict[str, object], school_name: str, exam: dict[str, object]) -> list[str]:
    lines = [
        "SYNTHETIC ADMIT CARD",
        str(exam["examination_title"]),
        str(exam["academic_session"]),
        school_name,
        str(student["student_name"]),
        str(student["synthetic_id"]),
        str(student["school_code"]),
        "Class " + str(student["class"]),
        "Roll " + str(student["roll_number"]),
        "Center " + str(exam["exam_center"]),
    ]
    for row in exam["schedule"]:
        lines.append(f"{row['subject']} {row['date']} {row['time']}")
    lines.extend(str(item) for item in exam["instructions"])
    photo = "PHOTO DECLARED" if student["photo_status"] == "declared" else "PHOTO NOT SUPPLIED"
    lines.extend([photo, "Signature", "Stamp"])
    return lines
