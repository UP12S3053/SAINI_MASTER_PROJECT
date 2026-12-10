# -*- coding: utf-8 -*-
"""Number a worksheet image without changing its pixel size.

This follows the legacy worksheet rule: draw the question number and marks
on a copy, keep the original dimensions, and scale the text from the
2172 by 598 reference. The worksheet itself is not resized or cropped.
"""
from __future__ import annotations

from pathlib import Path

from .errors import ValidationError
from .paper_assets import inspect_image

WORKSHEET_CLASSES = frozenset({"LKG", "UKG"})
_REFERENCE_WIDTH = 2172
_REFERENCE_HEIGHT = 598
_FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\BOOKOSB.TTF"),
    Path(r"C:\Windows\Fonts\BOOKOS.TTF"),
)


def composite_worksheet(
    source: Path,
    directory: Path,
    *,
    number: int,
    question_id: int,
    marks: int,
    paper_code: str,
) -> Path:
    width, height = inspect_image(source)
    font_path = next((candidate for candidate in _FONT_CANDIDATES if candidate.is_file()), None)
    if font_path is None:
        raise ValidationError("question image is corrupt")
    target = directory / paper_code
    target.mkdir(parents=True, exist_ok=True)
    destination = target / f"{number:02d}_Q{question_id}_NUMBERED.png"
    try:
        from PIL import Image, ImageDraw, ImageFont

        with Image.open(source) as original:
            original.load()
            canvas = original.convert("RGB")
            if canvas.size != (width, height):
                raise ValidationError("question image is corrupt")
            draw = ImageDraw.Draw(canvas)
            question_font = ImageFont.truetype(str(font_path), max(12, round(width * 90 / _REFERENCE_WIDTH)))
            marks_font = ImageFont.truetype(str(font_path), max(12, round(width * 71 / _REFERENCE_WIDTH)))
            draw.text(
                (round(width * 170 / _REFERENCE_WIDTH), round(height * 123 / _REFERENCE_HEIGHT)),
                f"Q{number}",
                font=question_font,
                fill=(0, 0, 0),
                anchor="mm",
            )
            label = f"{marks} Mark" if marks == 1 else f"{marks} Marks"
            draw.text(
                (round(width * 1935 / _REFERENCE_WIDTH), round(height * 105 / _REFERENCE_HEIGHT)),
                label,
                font=marks_font,
                fill=(0, 0, 0),
                anchor="mm",
            )
            canvas.save(destination, format="PNG", dpi=(300, 300))
        with Image.open(destination) as verify:
            if verify.size != (width, height):
                raise ValidationError("question image is corrupt")
    except ValidationError:
        if destination.exists():
            destination.unlink()
        raise
    except Exception as exc:
        if destination.exists():
            destination.unlink()
        raise ValidationError("question image is corrupt") from exc
    return destination
