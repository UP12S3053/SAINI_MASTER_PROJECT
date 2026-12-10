# -*- coding: utf-8 -*-
"""Save card images and one A4 sheet."""
from __future__ import annotations

from pathlib import Path

from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from ...errors import ValidationError
from ..common.document_contracts import pixels
from ..common.document_output import allocate, cleanup, verify_pdf, verify_png
from .idcard_batch import placements
from .idcard_layout import render_pair


def write_cards(
    template: dict[str, object],
    students: list[dict[str, object]],
    school_name: str,
    photos: list[Image.Image | None],
    output_root: Path,
) -> tuple[dict[str, Path], list[str]]:
    size = (
        pixels(float(template["width_mm"]), int(template["dpi"])),
        pixels(float(template["height_mm"]), int(template["dpi"])),
    )
    created: list[Path] = []
    written: dict[str, Path] = {}
    payloads: list[str] = []
    fronts: list[Image.Image] = []
    backs: list[Image.Image] = []
    try:
        for student, photo in zip(students, photos):
            front, back, payload = render_pair(template, student, school_name, photo)
            sid = str(student["synthetic_id"])
            front_path = allocate(output_root, f"synthetic-idcard-{sid}-front.png")
            back_path = allocate(output_root, f"synthetic-idcard-{sid}-back.png")
            front.save(front_path, format="PNG")
            back.save(back_path, format="PNG")
            created.extend((front_path, back_path))
            written[front_path.name] = front_path
            written[back_path.name] = back_path
            fronts.append(front)
            backs.append(back)
            payloads.append(payload)
        sheet_path = allocate(output_root, f"synthetic-idcard-{students[0]['synthetic_id']}-sheet.pdf")
        _sheet(sheet_path, template, fronts, backs, students)
        created.append(sheet_path)
        written[sheet_path.name] = sheet_path
        for path in created:
            if path.suffix == ".png":
                verify_png(path, size)
        verify_pdf(sheet_path, 2)
    except Exception:
        cleanup(created)
        raise
    return written, payloads


def _sheet(path: Path, template: dict[str, object], fronts: list[Image.Image], backs: list[Image.Image], students: list[dict[str, object]]) -> None:
    document = canvas.Canvas(str(path), pagesize=A4)
    _page(document, template, fronts, students, "FRONT")
    _page(document, template, backs, students, "BACK")
    document.save()


def _page(document: canvas.Canvas, template: dict[str, object], images: list[Image.Image], students: list[dict[str, object]], side: str) -> None:
    label = " ".join(["SYNTHETIC", side, str(students[0]["school_code"]), str(students[0]["synthetic_id"])])
    document.setFillColorRGB(0.09, 0.21, 0.36)
    document.drawString(36, A4[1] - 24, label)
    slots = placements(template, len(images))
    for image, (x, y, width, height) in zip(images, slots):
        document.drawImage(ImageReader(image), x, y, width=width, height=height, preserveAspectRatio=False, mask="auto")
    document.showPage()
