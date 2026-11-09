# -*- coding: utf-8 -*-
"""Isolated guards for order-desk folder refusal and inactive subject drafts.

Imports order_desk and subject_wizard_core only. Does not import the Flask app.
Uses temporary directories and one temporary SQLite file.
"""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WIZARD = (
    ROOT
    / "02_SOURCE_CODE"
    / "DEVELOPING"
    / "TEACHER_TRIAL"
    / "DEVELOPMENT_SUBJECT_WIZARD"
).resolve()
if not WIZARD.is_dir():
    raise RuntimeError(
        "EDUNEXA wizard directory was not found at "
        f"{WIZARD}. Derived repository root: {ROOT}."
    )

# A cached import from another tree must not satisfy this test.
for _module_name in ("order_desk", "subject_wizard_core"):
    _loaded = sys.modules.get(_module_name)
    if _loaded is None:
        continue
    _origin = getattr(_loaded, "__file__", None)
    if _origin is None or Path(_origin).resolve().parent != WIZARD:
        del sys.modules[_module_name]

sys.path.insert(0, str(WIZARD))

import order_desk  # noqa: E402
import subject_wizard_core  # noqa: E402


def _require_wizard_module(module):
    origin = Path(module.__file__).resolve()
    if origin.parent != WIZARD:
        raise RuntimeError(
            f"{module.__name__} resolved to {origin}, outside the EDUNEXA wizard directory {WIZARD}"
        )


_require_wizard_module(order_desk)
_require_wizard_module(subject_wizard_core)

REFUSAL = "REFUSED: order desk writes only inside the development folder"


class FoundationGuardTests(unittest.TestCase):
    def test_wrong_folder_is_refused(self):
        with tempfile.TemporaryDirectory(prefix="edunexa_guard_") as temporary:
            folder = Path(temporary) / "NOT_THE_WIZARD"
            folder.mkdir()
            with self.assertRaises(RuntimeError) as caught:
                order_desk.root_of(folder)
            self.assertEqual(str(caught.exception), REFUSAL)

    def test_correct_folder_is_accepted(self):
        with tempfile.TemporaryDirectory(prefix="edunexa_guard_") as temporary:
            folder = Path(temporary) / "DEVELOPMENT_SUBJECT_WIZARD"
            folder.mkdir()
            expected = folder.resolve()
            self.assertEqual(order_desk.root_of(folder), expected)

    def test_draft_enrollment_stays_inactive(self):
        with tempfile.TemporaryDirectory(prefix="edunexa_guard_") as temporary:
            database = Path(temporary) / "foundation_guard.sqlite"
            self.assertNotEqual(database.name, "paper_bank.db")
            resolved = database.resolve()
            blocked = (
                "SAINI_TEACHER_TRIAL",
                "SHRI_JAI_SHRI_RAM",
                "paper_bank.db",
            )
            self.assertFalse(any(part in resolved.parts for part in blocked))

            connection = sqlite3.connect(database)
            try:
                connection.execute(
                    """CREATE TABLE boards (
                        id INTEGER PRIMARY KEY,
                        code TEXT NOT NULL,
                        active INTEGER NOT NULL
                    )"""
                )
                connection.execute(
                    "INSERT INTO boards (code, active) VALUES (?, ?)",
                    ("SYN", 1),
                )
                subject_wizard_core.ensure_schema(connection)
                created = subject_wizard_core.create_draft_enrollment(
                    connection,
                    board_code="SYN",
                    class_level="UKG",
                    subject="MATH",
                )
                row = connection.execute(
                    """SELECT status, activated
                       FROM subject_enrollments
                       WHERE id = ?""",
                    (created["id"],),
                ).fetchone()
            finally:
                connection.close()

            self.assertEqual(created["status"], "DRAFT")
            self.assertEqual(created["activated"], False)
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "DRAFT")
            self.assertEqual(row[1], 0)


if __name__ == "__main__":
    unittest.main()
