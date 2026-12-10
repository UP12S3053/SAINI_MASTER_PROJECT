# -*- coding: utf-8 -*-
"""PDF preparation. Physical printing is disabled and no desktop viewer is launched."""
from __future__ import annotations

import json
from pathlib import Path

from ..errors import ConfigurationError, ValidationError
from .engine_context import EngineContext
from .startup_guard import assert_development_root

_BLOCKED = ("physical_print",)


def describe() -> dict[str, object]:
    return {
        "name": "print",
        "version": "preparation-only",
        "entry_point": "services/print_adapter.py",
        "availability": "AVAILABLE",
        "dependencies": ("pypdf",),
        "configuration": ("explicit output directory",),
        "operations": ("prepare_pdf",),
        "blocked_operations": _BLOCKED,
        "safety": "no-desktop-launch",
        "integration": "callable-limited",
        "reason": "Physical printing requires a separate authorization. PRINT_MANAGER is not called.",
    }


class PrintAdapter:
    def __init__(self, context: EngineContext) -> None:
        self.context = context
        assert_development_root(context.root)

    def prepare_pdf(self, pdf_path: Path, output_dir: Path) -> dict[str, object]:
        source = Path(pdf_path).resolve()
        destination = Path(output_dir).resolve()
        if self.context.root not in source.parents or self.context.root not in destination.parents:
            raise ValidationError("PDF paths must stay inside the configured root")
        if not source.is_file():
            raise ValidationError("PDF is missing")
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(str(source))
            page = reader.pages[0]
            width = float(page.mediabox.width)
            height = float(page.mediabox.height)
            count = len(reader.pages)
        except (PdfReadError, IndexError, ValueError, OSError) as exc:
            raise ValidationError("PDF is unreadable") from exc
        destination.mkdir(parents=True, exist_ok=True)
        meta_path = destination / (source.stem + ".print-prep.json")
        body = {
            "source_name": source.name,
            "pages": count,
            "width_points": round(width, 2),
            "height_points": round(height, 2),
            "physical_print": "DISABLED",
        }
        meta_path.write_text(json.dumps(body), encoding="utf-8")
        self.context.log("print", "prepared")
        return body

    def physical_print(self) -> None:
        self.context.log("print", "physical print refused")
        raise ConfigurationError("physical printing is disabled")
