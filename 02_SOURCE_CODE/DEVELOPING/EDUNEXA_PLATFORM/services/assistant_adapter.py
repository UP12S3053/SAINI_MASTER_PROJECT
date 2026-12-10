# -*- coding: utf-8 -*-
"""Callable Mode E operations. Importing this module does not import MAIN_ASSISTANT."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from ..errors import PathRefusal, ValidationError
from .engine_context import EngineContext
from .startup_guard import assert_development_root

_RUNTIME = Path(__file__).resolve().parents[3] / "RUNTIME"
_BLOCKED = ("full_workflow", "google_network", "desktop_interface")


def describe() -> dict[str, object]:
    present = (_RUNTIME / "ASSISTANT" / "MAIN_ASSISTANT.py").is_file()
    return {
        "name": "assistant",
        "version": "development-copy",
        "entry_point": "services/assistant_adapter.py",
        "availability": "AVAILABLE" if present else "UNAVAILABLE",
        "dependencies": ("edunexa_csv", "development MAIN_ASSISTANT"),
        "configuration": ("explicit non-production root", "EDUNEXA_CSV_ROOT", "synthetic workbook"),
        "operations": ("select_enrollment_source", "require_workbook"),
        "blocked_operations": _BLOCKED,
        "safety": "mode-e-only",
        "integration": "callable-limited",
        "reason": "" if present else "development assistant file is missing",
    }


class AssistantAdapter:
    def __init__(self, context: EngineContext) -> None:
        self.context = context
        assert_development_root(context.root)

    def require_workbook(self, path: Path) -> Path:
        package = _RUNTIME / "CSV_SYNC"
        if str(package) not in sys.path:
            sys.path.insert(0, str(package))
        from edunexa_csv.safety import PathRefusal as CsvPathRefusal
        from edunexa_csv.safety import assert_safe_file

        try:
            checked = assert_safe_file(Path(path))
        except CsvPathRefusal as exc:
            self.context.log("assistant", "workbook refused")
            raise PathRefusal("workbook is a protected production store") from exc
        if not checked.is_file():
            raise ValidationError("workbook is missing")
        return checked

    def select_enrollment_source(self, school_code: str, drive_rows):
        """Drive rows win, including an empty list. None means the Drive read failed."""
        if not isinstance(school_code, str) or not school_code.strip():
            raise ValidationError("school code is required")
        previous = {
            "EDUNEXA_CSV_ROOT": os.environ.get("EDUNEXA_CSV_ROOT"),
            "EDUNEXA_LOG_ROOT": os.environ.get("EDUNEXA_LOG_ROOT"),
            "SAINI_STUDENT_DATABASE": os.environ.get("SAINI_STUDENT_DATABASE"),
            "SAINI_BASE_PROJECT": os.environ.get("SAINI_BASE_PROJECT"),
        }
        os.environ["EDUNEXA_CSV_ROOT"] = str(self.context.csv_root)
        os.environ["EDUNEXA_LOG_ROOT"] = str(self.context.log_dir)
        os.environ["SAINI_STUDENT_DATABASE"] = str(self.context.workbook)
        os.environ["SAINI_BASE_PROJECT"] = str(self.context.root / "assistant")
        try:
            assistant = _load_assistant()
            assistant.STUDENT_DATABASE = self.context.workbook
            source, rows = assistant.mode_e_select_source(school_code, drive_rows)
        finally:
            for key, value in previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        self.context.log("assistant", "select_enrollment_source " + source)
        return {
            "engine": "assistant",
            "operation": "select_enrollment_source",
            "source": source,
            "rows": [] if rows is None else rows,
            "live_google_called": False,
            "blocked_operations": _BLOCKED,
        }


def _load_assistant():
    for folder in (_RUNTIME / "ASSISTANT", _RUNTIME / "CSV_SYNC", _RUNTIME):
        text = str(folder)
        if text not in sys.path:
            sys.path.insert(0, text)
    import MAIN_ASSISTANT

    return MAIN_ASSISTANT
