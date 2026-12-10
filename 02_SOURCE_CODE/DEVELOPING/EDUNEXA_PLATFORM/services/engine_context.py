# -*- coding: utf-8 -*-
"""Explicit runtime locations for development adapters. The working directory is not used."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .startup_guard import assert_development_root


@dataclass(frozen=True)
class EngineContext:
    root: Path
    csv_root: Path
    log_dir: Path
    workbook: Path
    photo_intake: Path
    photo_output: Path
    document_output: Path
    print_output: Path

    @classmethod
    def from_root(cls, root: Path) -> "EngineContext":
        checked = assert_development_root(root)
        return cls(
            root=checked,
            csv_root=checked / "06_CONFIG" / "CSV",
            log_dir=checked / "10_LOGS" / "engines",
            workbook=checked / "synthetic" / "students.xlsx",
            photo_intake=checked / "06_MEDIA" / "STUDENT_PHOTOS" / "INTAKE",
            photo_output=checked / "06_MEDIA" / "STUDENT_PHOTOS" / "OUTPUT",
            document_output=checked / "06_MEDIA" / "ID_CARDS",
            print_output=checked / "06_MEDIA" / "PRINT",
        )

    def log(self, engine: str, message: str) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        with (self.log_dir / "engines.log").open("a", encoding="utf-8") as handle:
            handle.write(engine + " " + message + "\n")
