# -*- coding: utf-8 -*-
"""Option C batch lifecycle without live OCR, Piper, or audio approval."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ..errors import ConflictError, PathRefusal, ValidationError
from .engine_context import EngineContext
from .startup_guard import assert_development_root

_RUNTIME = Path(__file__).resolve().parents[3] / "RUNTIME"
_BLOCKED = ("live_ocr", "audio_approval", "piper")


def describe() -> dict[str, object]:
    present = (_RUNTIME / "CSV_SYNC" / "edunexa_csv" / "ocr_batch.py").is_file()
    return {
        "name": "option_c",
        "version": "development-copy",
        "entry_point": "services/option_c_adapter.py",
        "availability": "AVAILABLE" if present else "UNAVAILABLE",
        "dependencies": ("edunexa_csv",),
        "configuration": ("explicit non-production root", "synthetic workbook"),
        "operations": ("submit_fixture_batch", "inspect_batch"),
        "blocked_operations": _BLOCKED,
        "safety": "fixture-fingerprint-not-audio",
        "integration": "callable-limited",
        "reason": "Live OCR and audio approval stay blocked.",
    }


def _engine():
    package = _RUNTIME / "CSV_SYNC"
    if str(package) not in sys.path:
        sys.path.insert(0, str(package))
    from edunexa_csv.ocr_batch import commit_ocr_batch
    from edunexa_csv.safety import ConflictError as CsvConflict
    from edunexa_csv.safety import PathRefusal as CsvPathRefusal
    from edunexa_csv.safety import ValidationError as CsvValidation

    return commit_ocr_batch, CsvConflict, CsvPathRefusal, CsvValidation


class OptionCAdapter:
    def __init__(self, context: EngineContext) -> None:
        self.context = context
        assert_development_root(context.root)

    def submit_fixture_batch(
        self,
        school_code: str,
        batch_id: str,
        rows: list[dict[str, object]],
        fixture_fingerprint: str,
        workbook: Path,
    ) -> dict[str, object]:
        """Commit one batch only when the fixture fingerprint matches.

        fixture_fingerprint is a test digest of the normalized rows. It is not
        an audio approval and it does not call the Option C gate.
        """
        commit, csv_conflict, csv_refusal, csv_validation = _engine()
        try:
            result = commit(
                self.context.csv_root,
                school_code,
                batch_id,
                rows,
                fixture_fingerprint,
                Path(workbook),
            )
        except csv_validation as exc:
            self.context.log("option_c", "batch refused")
            raise ValidationError(str(exc)) from exc
        except csv_conflict as exc:
            self.context.log("option_c", "batch conflict")
            raise ConflictError(str(exc)) from exc
        except csv_refusal as exc:
            raise PathRefusal("batch path is protected") from exc
        result["approval_kind"] = "test_fixture_not_audio"
        result["blocked_operations"] = _BLOCKED
        self.context.log("option_c", "batch " + result["status"])
        return result

    def inspect_batch(self, batch_id: str) -> dict[str, object]:
        if not isinstance(batch_id, str) or not batch_id.strip() or any(part in batch_id for part in ("/", "\\", "..")):
            raise ValidationError("batch id is not a single path segment")
        journal = self.context.csv_root / "OCR_STAGING" / "journals" / f"{batch_id}.json"
        if not journal.is_file():
            return {"batch_id": batch_id, "state": "ABSENT", "approval_kind": "test_fixture_not_audio"}
        try:
            payload = json.loads(journal.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValidationError("batch journal is unreadable") from exc
        payload["approval_kind"] = "test_fixture_not_audio"
        return payload
