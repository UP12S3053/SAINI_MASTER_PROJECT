# -*- coding: utf-8 -*-
"""Draw one front and one back. A missing photo is not replaced."""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont
from reportlab.graphics.barcode.qr import QrCodeWidget

from ...errors import ValidationError
from ..common.document_contracts import CYAN, GOLD, NAVY, WHITE

_QR_PREFIX = "EDUNEXA-SYN|id_card|"


def qr_payload(school_code: str, synthetic_id: str, template_id: str, version: int) -> str:
    return f"{_QR_PREFIX}{school_code}|{synthetic_id}|{template_id}|{version}"


def qr_modules(payload: str) -> list[list[bool]]:
    widget = QrCodeWidget(payload)
    widget.qr.make()
    return [[bool(cell) for cell in row] for row in widget.qr.modules]


def render_pair(template: dict[str, object], student: dict[str, object], school_name: str, photo: Image.Image | None) -> tuple[Image.Image, Image.Image, str]:
    if template["photo_required"] and photo is None:
        raise ValidationError("photo is required")
    from ..common.document_contracts import pixels

    width = pixels(float(template["width_mm"]), int(template["dpi"]))
    height = pixels(float(template["height_mm"]), int(template["dpi"]))
    payload = qr_payload(
        str(student["school_code"]),
        str(student["synthetic_id"]),
        str(template["template_id"]),
        int(template["version"]),
    )
    front = _front(width, height, student, school_name, photo)
    back = _back(width, height, student, payload)
    return front, back, payload


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _front(width: int, height: int, student: dict[str, object], school_name: str, photo: Image.Image | None) -> Image.Image:
    card = Image.new("RGB", (width, height), WHITE)
    draw = ImageDraw.Draw(card)
    draw.rectangle((0, 0, width, max(36, height // 7)), fill=NAVY)
    draw.rectangle((0, max(36, height // 7), width, max(36, height // 7) + 6), fill=GOLD)
    draw.rectangle((0, height - 8, width, height), fill=CYAN)
    draw.text((16, 8), school_name, fill=WHITE, font=_font(22))
    draw.text((16, height // 3), str(student["student_name"]), fill=NAVY, font=_font(28))
    draw.text((16, height // 3 + 36), "Class " + str(student["class"]), fill=NAVY, font=_font(20))
    draw.text((16, height // 3 + 64), str(student["synthetic_id"]), fill=NAVY, font=_font(18))
    box = (width - width // 4 - 16, height // 3, width - 16, height // 3 + height // 3)
    if photo is not None:
        fitted = photo.resize((box[2] - box[0], box[3] - box[1]), Image.Resampling.LANCZOS)
        card.paste(fitted, (box[0], box[1]))
    else:
        draw.rectangle(box, outline=NAVY, width=2)
        draw.text((box[0] + 4, box[1] + 4), "NO PHOTO", fill=NAVY, font=_font(16))
    return card


def _back(width: int, height: int, student: dict[str, object], payload: str) -> Image.Image:
    card = Image.new("RGB", (width, height), WHITE)
    draw = ImageDraw.Draw(card)
    draw.rectangle((0, 0, 10, height), fill=NAVY)
    draw.text((24, 16), "SYNTHETIC CARD", fill=NAVY, font=_font(20))
    draw.text((24, 48), str(student["school_code"]), fill=NAVY, font=_font(18))
    modules = qr_modules(payload)
    count = len(modules)
    quiet = 2
    scale = max(2, min(width, height) // 3 // (count + quiet * 2))
    origin_x = 24
    origin_y = 90
    for row_index, row in enumerate(modules):
        for column_index, dark in enumerate(row):
            if not dark:
                continue
            x = origin_x + (column_index + quiet) * scale
            y = origin_y + (row_index + quiet) * scale
            draw.rectangle((x, y, x + scale - 1, y + scale - 1), fill=NAVY)
    return card
