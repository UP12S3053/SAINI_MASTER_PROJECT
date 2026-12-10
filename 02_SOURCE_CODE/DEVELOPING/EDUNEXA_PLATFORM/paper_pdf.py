# -*- coding: utf-8 -*-
"""Write one PDF from the same layout as the DOCX.

The page is the DOCX page size, 595 by 842 points, with 36-point margins.
No examination name is added. A question image keeps its pixel aspect ratio.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from .errors import ValidationError
from .paper_assets import DISPLAY_WIDTH_INCHES, inspect_image, resolve_asset
from .paper_document import _worksheet_copy
from .paper_validator import PaperValidationError

PAGE_SIZE = (595, 842)
PAGE_MARGIN = 36
_MAX_IMAGE_HEIGHT = PAGE_SIZE[1] - (PAGE_MARGIN * 2) - 24


def fitted_size(width: int, height: int) -> tuple[float, float]:
    """Scale a display box to the documented width without changing the ratio."""
    if width < 1 or height < 1:
        raise ValidationError("question image is corrupt")
    max_width = DISPLAY_WIDTH_INCHES * 72
    scale = min(max_width / width, _MAX_IMAGE_HEIGHT / height)
    return width * scale, height * scale


def write_pdf(
    layout: dict[str, object],
    destination: Path,
    asset_root: str | None,
    image_cache: dict[tuple[str, int, int, int, str], Path] | None = None,
    composite_root: Path | None = None,
) -> None:
    partial = destination.with_name(destination.name + ".partial")
    try:
        _render(layout, partial, asset_root, destination.parent, image_cache, composite_root)
        _readable(partial)
        partial.replace(destination)
    except (PaperValidationError, ValidationError):
        _remove(partial)
        raise
    except Exception:
        _remove(partial)
        raise PaperValidationError("document was not written", "generation_failed") from None


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _render(
    layout: dict[str, object],
    destination: Path,
    asset_root: str | None,
    output_dir: Path,
    image_cache: dict[tuple[str, int, int, int, str], Path] | None,
    composite_root: Path | None,
) -> None:
    try:
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.pdfgen import canvas
        from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        raise PaperValidationError("document library is unavailable", "library_unavailable") from None
    font, bold = _font(pdfmetrics, TTFont)
    document = SimpleDocTemplate(
        str(destination),
        pagesize=PAGE_SIZE,
        leftMargin=PAGE_MARGIN,
        rightMargin=PAGE_MARGIN,
        topMargin=PAGE_MARGIN,
        bottomMargin=PAGE_MARGIN,
        title=str(layout["paper_code"]),
    )
    styles = {
        "title": ParagraphStyle("paper-title", fontName=bold, fontSize=22, leading=26, alignment=1),
        "code": ParagraphStyle("paper-code", fontName=bold, fontSize=14, leading=18, alignment=1),
        "summary": ParagraphStyle("paper-summary", fontName=font, fontSize=14, leading=18, alignment=1),
        "summary-bold": ParagraphStyle("paper-summary-bold", fontName=bold, fontSize=18, leading=22, alignment=1),
        "total": ParagraphStyle("paper-total", fontName=bold, fontSize=14, leading=18, alignment=2),
        "section": ParagraphStyle("paper-section", fontName=bold, fontSize=17, leading=21),
        "question": ParagraphStyle("paper-question", fontName=font, fontSize=17, leading=21),
    }
    story = []
    school_name = str(layout.get("school_name") or "")
    if school_name:
        story.append(Paragraph(_xml(school_name), styles["title"]))
        story.append(Paragraph(_xml(str(layout["school_label"])), styles["code"]))
    else:
        story.append(Paragraph(_xml(str(layout["school_label"])), styles["title"]))
    content_width = PAGE_SIZE[0] - (PAGE_MARGIN * 2)
    summary = Table(
        [[
            Paragraph(_xml(f"Time: {layout['time_label']}"), styles["summary"]),
            Paragraph(_xml(f"{layout['class_level']}({layout['subject']})"), styles["summary-bold"]),
            Paragraph(_xml(f"Total Marks: {layout['total_marks']}"), styles["total"]),
        ]],
        colWidths=[content_width * 0.28, content_width * 0.40, content_width * 0.32],
    )
    summary.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (1, 0), "CENTER"),
        ("ALIGN", (2, 0), (2, 0), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    story.extend([Spacer(1, 6), summary, Spacer(1, 8)])
    for group in layout["sections"]:  # type: ignore[union-attr]
        name = str(group["name"])
        if name:
            story.append(Paragraph(_xml(name), styles["section"]))
        for question in group["questions"]:
            story.extend(
                _question(
                    question,
                    styles["question"],
                    asset_root,
                    str(layout["paper_code"]),
                    output_dir,
                    image_cache,
                    composite_root,
                    Paragraph,
                    Spacer,
                    Image,
                    Table,
                    TableStyle,
                )
            )
    document.build(story, canvasmaker=_numbered_canvas(str(layout["paper_code"]), font, canvas))


def _question(
    question,
    style,
    asset_root,
    paper_code,
    output_dir,
    image_cache,
    composite_root,
    paragraph,
    spacer,
    image_flowable,
    table,
    table_style,
):
    status = str(question.get("asset_status") or "not_declared")
    if status in {"unresolved", "unsupported"}:
        raise PaperValidationError("question image is unresolved", "unresolved_asset")
    number = int(question["number"])
    marks = int(question["marks"])
    stem = str(question["stem"])
    if not stem.strip():
        raise PaperValidationError("question text is missing", "missing_text")
    content_width = PAGE_SIZE[0] - (PAGE_MARGIN * 2)
    marks_width = 64
    line = table(
        [[paragraph(_xml(f"Q{number}. {stem}"), style), paragraph(_xml(f"[{marks}]"), style)]],
        colWidths=[content_width - marks_width, marks_width],
    )
    line.setStyle(
        table_style(
            [
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    blocks = [line]
    options = question.get("options")
    if isinstance(options, list) and options:
        labels = []
        for index, option in enumerate(options):
            if not isinstance(option, str):
                raise PaperValidationError("question text is missing", "missing_text")
            labels.append(f"{chr(65 + index)}) {option}")
        blocks.append(paragraph(_xml("   ".join(labels)), style))
    if status == "resolved":
        if not asset_root:
            raise PaperValidationError("question image is unresolved", "unresolved_asset")
        path = resolve_asset(asset_root, str(question.get("asset_name") or ""))
        if not path.is_file():
            raise PaperValidationError("question image is unresolved", "unresolved_asset")
        picture = _worksheet_copy(
            path,
            output_dir,
            number=number,
            question_id=int(question["id"]),
            marks=marks,
            paper_code=paper_code,
            class_level=str(question.get("class_level") or ""),
            image_cache=image_cache,
            composite_root=composite_root,
            created=None,
        )
        width, height = inspect_image(picture)
        display_width, display_height = fitted_size(width, height)
        blocks.append(spacer(1, 4))
        blocks.append(image_flowable(str(picture), width=display_width, height=display_height))
    blocks.append(spacer(1, 8))
    return blocks


def _font(pdfmetrics, ttfont) -> tuple[str, str]:
    regular = Path(r"C:\Windows\Fonts\BOOKOS.TTF")
    bold = Path(r"C:\Windows\Fonts\BOOKOSB.TTF")
    names = set(pdfmetrics.getRegisteredFontNames())
    if regular.is_file():
        if "BookmanPaper" not in names:
            pdfmetrics.registerFont(ttfont("BookmanPaper", str(regular)))
        if bold.is_file():
            if "BookmanPaper-Bold" not in names:
                pdfmetrics.registerFont(ttfont("BookmanPaper-Bold", str(bold)))
            return "BookmanPaper", "BookmanPaper-Bold"
        return "BookmanPaper", "BookmanPaper"
    return "Helvetica", "Helvetica-Bold"


def _numbered_canvas(paper_code: str, font: str, canvas_type):
    class PaperCanvas(canvas_type.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states: list[dict[str, object]] = []

        def showPage(self) -> None:
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            states = list(self._saved_page_states)
            count = len(states)
            for state in states:
                self.__dict__.update(state)
                self.saveState()
                self.setStrokeColorRGB(0, 0, 0)
                self.setLineWidth(1.5)
                self.rect(28, 28, PAGE_SIZE[0] - 56, PAGE_SIZE[1] - 56)
                self.setFont(font, 8)
                self.drawString(PAGE_MARGIN, 14, f"SYNTHETIC | {paper_code} | Page {self._pageNumber} of {count}")
                self.restoreState()
                canvas_type.Canvas.showPage(self)
            canvas_type.Canvas.save(self)

    return PaperCanvas


def _readable(path: Path) -> None:
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        if not reader.pages:
            raise PaperValidationError("document was not written", "generation_failed")
        reader.pages[0].extract_text()
    except PaperValidationError:
        raise
    except Exception:
        raise PaperValidationError("document was not written", "generation_failed") from None


def _xml(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _remove(path: Path) -> None:
    if path.is_file():
        path.unlink()
