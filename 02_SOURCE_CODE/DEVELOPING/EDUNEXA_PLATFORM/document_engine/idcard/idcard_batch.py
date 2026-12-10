# -*- coding: utf-8 -*-
"""Place card images on one A4 sheet using the template grid."""
from __future__ import annotations

from reportlab.lib.pagesizes import A4

from ..common.document_contracts import points


def placements(template: dict[str, object], count: int) -> list[tuple[float, float, float, float]]:
    sheet = template["sheet"]
    columns = int(sheet["columns"])
    rows = int(sheet["rows"])
    if count > columns * rows:
        raise ValueError("batch is larger than one sheet")
    card_w = points(float(template["width_mm"]))
    card_h = points(float(template["height_mm"]))
    gap_x = points(float(sheet["gap_x_mm"]))
    gap_y = points(float(sheet["gap_y_mm"]))
    origin_x = points(float(sheet["margin_x_mm"]))
    origin_y = points(float(sheet["margin_y_mm"]))
    page_h = A4[1]
    found: list[tuple[float, float, float, float]] = []
    for index in range(count):
        column = index % columns
        row = index // columns
        x = origin_x + column * (card_w + gap_x)
        top = origin_y + row * (card_h + gap_y)
        y = page_h - top - card_h
        found.append((x, y, card_w, card_h))
    return found
