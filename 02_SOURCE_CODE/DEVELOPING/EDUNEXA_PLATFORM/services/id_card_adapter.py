# -*- coding: utf-8 -*-
"""Synthetic ID cards through the platform document engine. The Tk script is not launched."""
from __future__ import annotations

from pathlib import Path

from ..errors import PathRefusal, ValidationError
from .engine_context import EngineContext
from .startup_guard import assert_development_root

_BLOCKED = ("tk_interface", "live_workbook")


def describe() -> dict[str, object]:
    renderer = Path(__file__).resolve().parents[1] / "document_engine" / "idcard" / "idcard_service.py"
    return {
        "name": "id_card",
        "version": "platform-document-engine",
        "entry_point": "services/id_card_adapter.py",
        "availability": "AVAILABLE" if renderer.is_file() else "UNAVAILABLE",
        "dependencies": ("document_engine.idcard", "Pillow", "reportlab"),
        "configuration": ("synthetic student directory", "isolated output", "photo asset directory"),
        "operations": ("generate",),
        "blocked_operations": _BLOCKED,
        "safety": "synthetic-document-engine",
        "integration": "callable",
        "reason": "SAINI_ID_CARD.py is not called.",
    }


class IdCardAdapter:
    def __init__(self, context: EngineContext) -> None:
        self.context = context
        assert_development_root(context.root)

    def generate(
        self,
        directory,
        domains,
        synthetic_id: str,
        school_code: str,
        asset_root: Path,
        output_root: Path,
        log,
        template_id: str = "idcard-legacy-85x55",
    ) -> dict[str, object]:
        output = Path(output_root).resolve()
        assets = Path(asset_root).resolve()
        if self.context.root not in output.parents or self.context.root not in assets.parents:
            raise PathRefusal("ID card paths must stay inside the configured root")
        output.mkdir(parents=True, exist_ok=True)
        if not isinstance(template_id, str) or not template_id:
            raise ValidationError("template is missing")
        from ..document_engine.idcard.idcard_service import generate_id_cards

        result = generate_id_cards(
            directory,
            domains,
            {"synthetic_id": synthetic_id, "template_id": template_id},
            school_code,
            output,
            assets,
            log,
        )
        result["tk_launched"] = False
        self.context.log("id_card", "generated")
        return result
