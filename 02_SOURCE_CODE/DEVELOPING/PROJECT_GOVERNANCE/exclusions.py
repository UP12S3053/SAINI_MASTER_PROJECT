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
        # MASTER R1–R9 completion evidence (isolate-local; not project source).
        "_MASTER_R1_R9_EVIDENCE",
        # Collective R1–R9 closure evidence dumps (isolate-local; not project source).
        "_COLLECTIVE_R1_R9_EVIDENCE",
        "COLLECTIVE_R1_R9_DELIVERABLES",
    }
)

SKIP_FILE_SUFFIXES = (".pyc", ".pyo")
