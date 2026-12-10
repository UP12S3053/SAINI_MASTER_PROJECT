# -*- coding: utf-8 -*-
"""Write one A4 admit card. Signature and stamp stay empty labeled areas."""
from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from ..common.document_output import allocate, cleanup, verify_pdf


def write_admit_card(path_name: str, lines: list[str], output_root: Path) -> Path:
    path = allocate(output_root, path_name)
    try:
        document = canvas.Canvas(str(path), pagesize=A4)
        document.setFillColorRGB(0.09, 0.21, 0.36)
        y = A4[1] - 48
        for line in lines:
            if line in {"Signature", "Stamp"}:
                document.rect(48, y - 28, 160, 40, stroke=1, fill=0)
            document.drawString(48, y, line)
            y -= 22
        document.save()
        verify_pdf(path, 1)
    except Exception:
        cleanup([path])
        raise
    return path
