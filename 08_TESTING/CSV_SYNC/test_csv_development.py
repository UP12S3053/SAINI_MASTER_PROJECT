# -*- coding: utf-8 -*-
"""Synthetic tests for the EDUNEXA CSV development writers."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

PACKAGE = Path(__file__).resolve().parents[2] / "02_SOURCE_CODE" / "RUNTIME" / "CSV_SYNC"
sys.path.insert(0, str(PACKAGE))

from edunexa_csv.ocr_batch import commit_ocr_batch, payload_digest  # noqa: E402
from edunexa_csv.projection import ID_CARD_SOURCE, mode_e_development_fallback  # noqa: E402
from edunexa_csv.safety import (  # noqa: E402
    ConflictError,
    LockContention,
    LockUnreadable,
    PathRefusal,
    ValidationError,
    exclusive_lock,
    sha256_file,
)
from edunexa_csv.sync_writer import (  # noqa: E402
    publish_projection,
    record_failed_fetch,
    rollback_projection,
    stage_unfinished_download,
)

FROZEN = {
    "sync_school_csv.py": "35bb89434a468edbf730a16a78a06110c4fc4e93d1cf45f7d54252e4c062d006",
    "sync_school_csv.bat": "abc85c021a3ef9def0fcc31a775ca901da0d99e01faaf7dba944052b0e4b4723",
}
LIVE_CSV = Path(r"D:\SHRI_JAI_SHRI_RAM\project_panels\ID_CARD_PROJECT\CSV")
STUDENT = Path(r"D:\SHRI_JAI_SHRI_RAM\project_panels\student_data.xlsx")


def _csv(school: str, rows: list[tuple[str, str]]) -> bytes:
    lines = ["school_code,student_unique_id,student_name"]
    lines.extend(f"{school},{uid},{name}" for uid, name in rows)
    return ("\n".join(lines) + "\n").encode("utf-8")


def _workbook(path: Path, rows: list[tuple[str, str, str, str]]) -> None:
    book = Workbook()
    sheet = book.active
    sheet.append(
        ["timestamp", "school_code", "student_unique_id", "student_name", "father_name", "class", "address", "mob_number", "source"]
    )
    for school, uid, name, father in rows:
        sheet.append(["", school, uid, name, father, "", "", "", ""])
    book.save(path)
    book.close()


def _father(path: Path) -> str:
    book = load_workbook(path, read_only=True, data_only=False)
    try:
        sheet = book.active
        return str(sheet.cell(2, 5).value or "")
    finally:
        book.close()


class CsvDevelopmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_frozen_baseline_hashes_are_unchanged(self) -> None:
        for name, digest in FROZEN.items():
            self.assertEqual(sha256_file(PACKAGE / name), digest)

    def test_new_code_has_no_network_client_or_sheet_id(self) -> None:
        banned = ("docs.google", "1YBdVdNm", "urllib", "app.run", "gspread")
        for path in (PACKAGE / "edunexa_csv").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            for token in banned:
                self.assertNotIn(token, text, path.name)

    def test_identical_sync_does_not_archive(self) -> None:
        payload = _csv("SYN01", [("U1", "A")])
        first = publish_projection(self.root, "SYN01", payload)
        second = publish_projection(self.root, "syn01", payload)
        self.assertEqual(first["status"], "replaced")
        self.assertEqual(second["status"], "unchanged")
        self.assertEqual(list((self.root / "ARCHIVE").rglob("*.csv")), [])
        self.assertEqual(sha256_file(self.root / "PROCESSED" / "SYN01.csv"), first["sha256"])

    def test_changed_sync_archives_the_previous_bytes(self) -> None:
        first = publish_projection(self.root, "SYN01", _csv("SYN01", [("U1", "A")]))
        second = publish_projection(self.root, "SYN01", _csv("SYN01", [("U1", "B")]))
        archives = list((self.root / "ARCHIVE").rglob("*.csv"))
        self.assertEqual(len(archives), 1)
        self.assertEqual(sha256_file(archives[0]), first["sha256"])
        self.assertEqual(sha256_file(self.root / "PROCESSED" / "SYN01.csv"), second["sha256"])

    def test_bad_downloads_preserve_the_previous_projection(self) -> None:
        publish_projection(self.root, "SYN01", _csv("SYN01", [("U1", "A")]))
        before = (self.root / "PROCESSED" / "SYN01.csv").read_bytes()
        cases = [
            b"",
            b"   \n",
            b"<html>please sign in</html>",
            b"name,class\nA,1\n",
            b"school_code,student_unique_id\nOTHER,U1\n",
            b"\xff\xfe",
        ]
        for payload in cases:
            with self.assertRaises(ValidationError):
                publish_projection(self.root, "SYN01", payload)
        self.assertEqual((self.root / "PROCESSED" / "SYN01.csv").read_bytes(), before)
        self.assertGreaterEqual(len(list((self.root / "FAILED").glob("*.json"))), len(cases))

    def test_failed_fetch_and_partial_download_do_not_publish(self) -> None:
        publish_projection(self.root, "SYN01", _csv("SYN01", [("U1", "A")]))
        before = (self.root / "PROCESSED" / "SYN01.csv").read_bytes()
        record_failed_fetch(self.root, "SYN01", "timeout")
        partial = stage_unfinished_download(self.root, "SYN01", b"school_code,student_unique_id\nSYN01,U9\n")
        self.assertTrue(partial.name.endswith(".partial"))
        self.assertEqual((self.root / "PROCESSED" / "SYN01.csv").read_bytes(), before)
        with self.assertRaises(ValidationError):
            mode_e_development_fallback(self.root / "missing-sidecar", "SYN01")

    def test_lock_contention_and_stale_reclaim(self) -> None:
        lock = self.root / "held.lock"
        lock.write_text(json.dumps({"pid": os.getpid(), "token": "held"}), encoding="utf-8")
        with self.assertRaises(LockContention):
            with exclusive_lock(lock):
                pass
        self.assertTrue(lock.is_file())
        lock.write_text(json.dumps({"pid": 2147483646, "token": "dead"}), encoding="utf-8")
        with exclusive_lock(lock):
            self.assertTrue(lock.is_file())
        self.assertFalse(lock.is_file())
        lock.write_text("{", encoding="utf-8")
        with self.assertRaises(LockUnreadable):
            with exclusive_lock(lock):
                pass
        self.assertEqual(lock.read_text(encoding="utf-8"), "{")

    def test_sidecar_mismatch_is_not_a_verified_projection(self) -> None:
        publish_projection(self.root, "SYN01", _csv("SYN01", [("U1", "A")]))
        verified = mode_e_development_fallback(self.root, "SYN01")
        self.assertIn(b"SYN01", verified)
        sidecar = self.root / "PROCESSED" / "SYN01.csv.meta.json"
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
        meta["sha256"] = "0" * 64
        sidecar.write_text(json.dumps(meta), encoding="utf-8")
        with self.assertRaises(ValidationError):
            mode_e_development_fallback(self.root, "SYN01")

    def test_rollback_restores_the_archived_projection(self) -> None:
        first = publish_projection(self.root, "SYN01", _csv("SYN01", [("U1", "A")]))
        publish_projection(self.root, "SYN01", _csv("SYN01", [("U1", "B")]))
        restored = rollback_projection(self.root, "SYN01")
        self.assertEqual(restored["sha256"], first["sha256"])
        self.assertEqual(mode_e_development_fallback(self.root, "SYN01"), _csv("SYN01", [("U1", "A")]))

    def test_ocr_batch_is_idempotent_and_does_not_touch_the_projection(self) -> None:
        publish_projection(self.root, "SYN01", _csv("SYN01", [("U1", "GOOGLE")]))
        projection = (self.root / "PROCESSED" / "SYN01.csv").read_bytes()
        workbook = self.root / "students.xlsx"
        _workbook(workbook, [])
        rows = [{"school_code": "SYN01", "student_unique_id": "U1", "student_name": "ADA", "father_name": "SAM"}]
        digest = payload_digest(
            [
                {
                    "school_code": "SYN01",
                    "student_unique_id": "U1",
                    "student_name": "ADA",
                    "father_name": "SAM",
                    "class": "",
                    "address": "",
                    "mob_number": "",
                    "source": "",
                    "batch_id": "batch-1",
                }
            ]
        )
        first = commit_ocr_batch(self.root, "SYN01", "batch-1", rows, digest, workbook)
        second = commit_ocr_batch(self.root, "SYN01", "batch-1", rows, digest, workbook)
        self.assertEqual(first["status"], "committed")
        self.assertEqual(second["status"], "already_verified")
        self.assertEqual((self.root / "PROCESSED" / "SYN01.csv").read_bytes(), projection)
        batch = self.root / "OCR_STAGING" / "SYN01" / "batch-1.csv"
        self.assertEqual(sha256_file(batch), hashlib.sha256(batch.read_bytes()).hexdigest())
        rows[0]["student_name"] = "OTHER"
        other = payload_digest(
            [
                {
                    **{
                        "school_code": "SYN01",
                        "student_unique_id": "U1",
                        "student_name": "OTHER",
                        "father_name": "SAM",
                        "class": "",
                        "address": "",
                        "mob_number": "",
                        "source": "",
                        "batch_id": "batch-1",
                    }
                }
            ]
        )
        with self.assertRaises(ConflictError):
            commit_ocr_batch(self.root, "SYN01", "batch-1", rows, other, workbook)
        self.assertEqual((self.root / "PROCESSED" / "SYN01.csv").read_bytes(), projection)

    def test_projection_replacement_leaves_the_ocr_batch_unchanged(self) -> None:
        workbook = self.root / "students.xlsx"
        _workbook(workbook, [])
        rows = [{"school_code": "SYN01", "student_unique_id": "U2", "student_name": "BEV"}]
        normalized = {
            "school_code": "SYN01",
            "student_unique_id": "U2",
            "student_name": "BEV",
            "father_name": "",
            "class": "",
            "address": "",
            "mob_number": "",
            "source": "",
            "batch_id": "batch-2",
        }
        commit_ocr_batch(self.root, "SYN01", "batch-2", rows, payload_digest([normalized]), workbook)
        batch = self.root / "OCR_STAGING" / "SYN01" / "batch-2.csv"
        before = batch.read_bytes()
        publish_projection(self.root, "SYN01", _csv("SYN01", [("U9", "NEW")]))
        publish_projection(self.root, "SYN01", _csv("SYN01", [("U9", "NEWER")]))
        self.assertEqual(batch.read_bytes(), before)

    def test_correction_mode_and_manual_cells(self) -> None:
        workbook = self.root / "students.xlsx"
        _workbook(workbook, [("SYN01", "U1", "", "MANUAL")])
        rows = [{"school_code": "SYN01", "student_unique_id": "U1", "student_name": "ADA", "father_name": "CHANGED"}]
        normalized = {
            "school_code": "SYN01",
            "student_unique_id": "U1",
            "student_name": "ADA",
            "father_name": "CHANGED",
            "class": "",
            "address": "",
            "mob_number": "",
            "source": "",
            "batch_id": "fill-1",
        }
        commit_ocr_batch(self.root, "SYN01", "fill-1", rows, payload_digest([normalized]), workbook)
        self.assertEqual(_father(workbook), "MANUAL")
        book = load_workbook(workbook, read_only=True)
        try:
            self.assertEqual(book.active.cell(2, 4).value, "ADA")
        finally:
            book.close()
        missing = [{"school_code": "SYN01", "student_unique_id": "NOPE", "student_name": "ZED"}]
        missing_norm = {
            "school_code": "SYN01",
            "student_unique_id": "NOPE",
            "student_name": "ZED",
            "father_name": "",
            "class": "",
            "address": "",
            "mob_number": "",
            "source": "",
            "batch_id": "corr-1",
        }
        with self.assertRaises(ValidationError):
            commit_ocr_batch(
                self.root,
                "SYN01",
                "corr-1",
                missing,
                payload_digest([missing_norm]),
                workbook,
                correction=True,
                correction_fields=lambda _row: {"student_name"},
            )
        self.assertFalse((self.root / "OCR_STAGING" / "SYN01" / "corr-1.csv").exists())

    def test_workbook_hash_change_cancels_the_save(self) -> None:
        workbook = self.root / "students.xlsx"
        _workbook(workbook, [("SYN01", "U1", "", "")])
        original = workbook.read_bytes()

        def mutate() -> None:
            with workbook.open("ab") as handle:
                handle.write(b"changed-on-disk")

        rows = [{"school_code": "SYN01", "student_unique_id": "U1", "student_name": "INMEMORY"}]
        normalized = {
            "school_code": "SYN01",
            "student_unique_id": "U1",
            "student_name": "INMEMORY",
            "father_name": "",
            "class": "",
            "address": "",
            "mob_number": "",
            "source": "",
            "batch_id": "race-1",
        }
        with self.assertRaises(ConflictError):
            commit_ocr_batch(
                self.root,
                "SYN01",
                "race-1",
                rows,
                payload_digest([normalized]),
                workbook,
                before_workbook_save=mutate,
            )
        self.assertNotIn(b"INMEMORY", workbook.read_bytes())
        self.assertTrue(workbook.read_bytes().startswith(original[:2]))
        self.assertFalse((self.root / "OCR_STAGING" / "SYN01" / "race-1.csv").exists())
        journal = json.loads((self.root / "OCR_STAGING" / "journals" / "race-1.json").read_text(encoding="utf-8"))
        self.assertEqual(journal["state"], "RECOVERY_REQUIRED")

    def test_approval_fingerprint_and_path_escape_are_refused(self) -> None:
        workbook = self.root / "students.xlsx"
        _workbook(workbook, [])
        rows = [{"school_code": "SYN01", "student_unique_id": "U1", "student_name": "ADA"}]
        with self.assertRaises(ValidationError):
            commit_ocr_batch(self.root, "SYN01", "batch-9", rows, "0" * 64, workbook)
        with self.assertRaises(PathRefusal):
            publish_projection(self.root, "..\\SCHOOL_MASTER", _csv("SYN01", [("U1", "A")]))
        with self.assertRaises(PathRefusal):
            publish_projection(LIVE_CSV, "SYN01", _csv("SYN01", [("U1", "A")]))
        self.assertFalse((LIVE_CSV / "SYN01.csv").exists())
        accepted = payload_digest(
            [
                {
                    "school_code": "SYN01",
                    "student_unique_id": "U1",
                    "student_name": "ADA",
                    "father_name": "",
                    "class": "",
                    "address": "",
                    "mob_number": "",
                    "source": "",
                    "batch_id": "batch-live",
                }
            ]
        )
        with self.assertRaises(PathRefusal):
            commit_ocr_batch(
                self.root,
                "SYN01",
                "batch-live",
                [{"school_code": "SYN01", "student_unique_id": "U1", "student_name": "ADA"}],
                accepted,
                STUDENT,
            )

    def test_id_card_source_remains_the_student_workbook(self) -> None:
        self.assertEqual(ID_CARD_SOURCE, "student_workbook_only")


if __name__ == "__main__":
    unittest.main()
