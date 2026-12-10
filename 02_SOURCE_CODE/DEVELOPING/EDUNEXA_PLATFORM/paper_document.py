# -*- coding: utf-8 -*-
"""Write one DOCX from a layout. The destination directory must already exist."""
from __future__ import annotations

from pathlib import Path

from .errors import ValidationError
from .paper_assets import DISPLAY_WIDTH_INCHES, inspect_image, resolve_asset
from .paper_composite import WORKSHEET_CLASSES, composite_worksheet
from .paper_validator import PaperValidationError


def write_docx(
    layout: dict[str, object],
    destination: Path,
    asset_root: str | None,
    image_cache: dict[tuple[str, int, int, int, str], Path] | None = None,
    composite_root: Path | None = None,
) -> None:
    partial = destination.with_name(destination.name + ".partial")
    created: list[Path] = []
    try:
        document = _document(layout, asset_root, destination.parent, created, image_cache, composite_root)
        document.save(str(partial))
        partial.replace(destination)
    except (PaperValidationError, ValidationError):
        _remove(partial)
        for path in created:
            _remove(path)
        raise
    except Exception:
        _remove(partial)
        for path in created:
            _remove(path)
        raise PaperValidationError("document was not written", "generation_failed") from None


def _document(
    layout: dict[str, object],
    asset_root: str | None,
    output_dir: Path,
    created: list[Path],
    image_cache: dict[tuple[str, int, int, int, str], Path] | None,
    composite_root: Path | None,
):
    try:
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Inches, Pt
    except ImportError:
        raise PaperValidationError("document library is unavailable", "library_unavailable") from None
    document = Document()
    section = document.sections[0]
    section.page_width = Pt(595)
    section.page_height = Pt(842)
    section.left_margin = Pt(36)
    section.right_margin = Pt(36)
    section.top_margin = Pt(36)
    section.bottom_margin = Pt(36)
    _page_border(section, OxmlElement, qn)
    _style(document, qn, Pt)
    _title(document, str(layout["school_label"]), str(layout.get("school_name") or ""), Pt)
    _summary(document, layout, Pt)
    _rule(document, OxmlElement, qn, Pt)
    for group in layout["sections"]:  # type: ignore[union-attr]
        name = str(group["name"])
        if name:
            heading = document.add_paragraph()
            run = heading.add_run(name)
            run.bold = True
            run.font.name = "Bookman Old Style"
            run.font.size = Pt(17)
        for question in group["questions"]:
            _question(
                document,
                question,
                asset_root,
                str(layout["paper_code"]),
                output_dir,
                created,
                image_cache,
                composite_root,
                Pt,
                Inches,
            )
    _footer(section, str(layout["paper_code"]), OxmlElement, qn, Pt)
    return document


def _question(
    document,
    question: dict[str, object],
    asset_root: str | None,
    paper_code: str,
    output_dir: Path,
    created: list[Path],
    image_cache: dict[tuple[str, int, int, int, str], Path] | None,
    composite_root: Path | None,
    pt,
    inches,
) -> None:
    status = str(question.get("asset_status") or "not_declared")
    if status in {"unresolved", "unsupported"}:
        raise PaperValidationError("question image is unresolved", "unresolved_asset")
    number = int(question["number"])
    marks = int(question["marks"])
    table = document.add_table(rows=1, cols=2)
    left = table.cell(0, 0).paragraphs[0]
    stem = left.add_run(f"Q{number}. {question['stem']}")
    stem.font.name = "Bookman Old Style"
    stem.font.size = pt(17)
    right = table.cell(0, 1).paragraphs[0]
    right.alignment = 2
    mark = right.add_run(f"[{marks}]")
    mark.bold = True
    mark.font.name = "Bookman Old Style"
    mark.font.size = pt(17)
    options = question.get("options")
    if isinstance(options, list) and options:
        labels = []
        for index, option in enumerate(options):
            if not isinstance(option, str):
                raise PaperValidationError("question text is missing", "missing_text")
            labels.append(f"{chr(65 + index)}) {option}")
        line = document.add_paragraph()
        run = line.add_run("   ".join(labels))
        run.font.name = "Bookman Old Style"
        run.font.size = pt(17)
    if status == "resolved":
        if not asset_root:
            raise PaperValidationError("question image is unresolved", "unresolved_asset")
        path = resolve_asset(asset_root, str(question.get("asset_name") or ""))
        if not path.is_file():
            raise PaperValidationError("question image is unresolved", "unresolved_asset")
        inspect_image(path)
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
            created=created,
        )
        document.add_picture(str(picture), width=inches(DISPLAY_WIDTH_INCHES))


def _worksheet_copy(
    path: Path,
    output_dir: Path,
    *,
    number: int,
    question_id: int,
    marks: int,
    paper_code: str,
    class_level: str,
    image_cache: dict[tuple[str, int, int, int, str], Path] | None,
    composite_root: Path | None = None,
    created: list[Path] | None = None,
) -> Path:
    if class_level not in WORKSHEET_CLASSES:
        return path
    key = (paper_code, number, question_id, marks, str(path))
    if image_cache is not None and key in image_cache:
        return image_cache[key]
    picture = composite_worksheet(
        path,
        composite_root or (output_dir / "composite_images"),
        number=number,
        question_id=question_id,
        marks=marks,
        paper_code=paper_code,
    )
    if image_cache is not None:
        image_cache[key] = picture
    if created is not None:
        created.append(picture)
    return picture


def _style(document, qn, pt) -> None:
    style = document.styles["Normal"]
    style.font.name = "Bookman Old Style"
    style.font.size = pt(17)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "Bookman Old Style")


def _title(document, label: str, school_name: str, pt) -> None:
    if school_name:
        name = document.add_paragraph()
        name.alignment = 1
        name_run = name.add_run(school_name)
        name_run.bold = True
        name_run.font.name = "Bookman Old Style"
        name_run.font.size = pt(22)
    paragraph = document.add_paragraph()
    paragraph.alignment = 1
    run = paragraph.add_run(label)
    run.bold = True
    run.font.name = "Bookman Old Style"
    run.font.size = pt(14 if school_name else 22)


def _summary(document, layout: dict[str, object], pt) -> None:
    table = document.add_table(rows=1, cols=3)
    values = (
        f"Time: {layout['time_label']}",
        f"{layout['class_level']}({layout['subject']})",
        f"Total Marks: {layout['total_marks']}",
    )
    for index, (cell, value) in enumerate(zip(table.rows[0].cells, values)):
        paragraph = cell.paragraphs[0]
        if index == 1:
            paragraph.alignment = 1
        elif index == 2:
            paragraph.alignment = 2
        run = paragraph.add_run(str(value))
        run.font.name = "Bookman Old Style"
        run.bold = index > 0
        run.font.size = pt(18 if index == 1 else 14)


def _rule(document, element, qn, pt) -> None:
    paragraph = document.add_paragraph()
    properties = paragraph._p.get_or_add_pPr()
    borders = element("w:pBdr")
    for edge in ("top", "bottom"):
        border = element(f"w:{edge}")
        border.set(qn("w:val"), "single")
        border.set(qn("w:sz"), "8")
        border.set(qn("w:space"), "0")
        border.set(qn("w:color"), "000000")
        borders.append(border)
    properties.append(borders)
    run = paragraph.add_run(" ")
    run.font.size = pt(1)


def _footer(section, paper_code: str, element, qn, pt) -> None:
    paragraph = section.footer.paragraphs[0]
    paragraph.text = ""
    lead = paragraph.add_run(f"SYNTHETIC | {paper_code} | Page ")
    lead.font.name = "Bookman Old Style"
    lead.font.size = pt(10)
    _field(lead, "PAGE", element, qn)
    middle = paragraph.add_run(" of ")
    middle.font.name = "Bookman Old Style"
    middle.font.size = pt(10)
    _field(middle, "NUMPAGES", element, qn)


def _field(run, instruction: str, element, qn) -> None:
    begin = element("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    text = element("w:instrText")
    text.set(qn("xml:space"), "preserve")
    text.text = f" {instruction} "
    end = element("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(text)
    run._r.append(end)


def _page_border(section, element, qn) -> None:
    borders = element("w:pgBorders")
    borders.set(qn("w:offsetFrom"), "page")
    for name in ("top", "left", "bottom", "right"):
        border = element(f"w:{name}")
        border.set(qn("w:val"), "single")
        border.set(qn("w:sz"), "12")
        border.set(qn("w:space"), "28")
        border.set(qn("w:color"), "000000")
        borders.append(border)
    section._sectPr.append(borders)


def _remove(path: Path) -> None:
    if path.is_file():
        path.unlink()
