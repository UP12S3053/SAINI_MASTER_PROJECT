# -*- coding: utf-8 -*-
"""Directories and files the register does not treat as project source."""
from __future__ import annotations

SKIP_DIR_NAMES = frozenset(
    {
        ".git",
        "__pycache__",
        ".pytest_cache",
        ".venv",
        "venv",
        "node_modules",
        # TASK129 isolate working dirs: evidence/import mirrors, not project source.
        "_TASK129_EVIDENCE",
        "_TASK129_IMPORT",
    }
)

SKIP_FILE_SUFFIXES = (".pyc", ".pyo")
