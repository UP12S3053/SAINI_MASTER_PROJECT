# -*- coding: utf-8 -*-
"""Synthetic tests for the student-master writer.

Uses temporary workbooks only. Does not import an application or open a
database.
"""
from __future__ import annotations

import ast
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.pagebreak import Break

MODULE_DIR = (
    Path(__file__).resolve().parents[2]
    / "02_SOURCE_CODE"
    / "DEVELOPING"
    / "STUDENT_MASTER"
)
sys.path.insert(0, str(MODULE_DIR))

import student_master_writer as writer  # noqa: E402

real_replace = writer.os.replace
real_copy = writer._copy_file
real_remove_backup = writer._remove_owned_backup
real_verify = writer._verify_saved_workbook
real_open = writer._lock_open_exclusive
real_write = writer._lock_write_record
real_fsync = writer._lock_fsync
real_save = writer._save_workbook

HEADERS = (
    "school_code",
    "student_unique_id",
    "student_name",
    "father_name",
    "mother_name",
    "class",
    "mob_number",
    "address",
    "roll_number",
    "STUDENT_PHOTO_PATH",
    "GOOGLE_FILE_ID",
)

CHILD = r"""
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import student_master_writer as writer

mode = sys.argv[2]
workbook = Path(sys.argv[3])
request_id = sys.argv[4]
ready = Path(sys.argv[5])
writer.acquire_workbook_lock(workbook, request_id=request_id)
ready.write_text("held", encoding="utf-8")
if mode == "crash":
    raise SystemExit(2)
release = Path(sys.argv[6])
deadline = time.time() + 30
while time.time() < deadline and not release.exists():
    time.sleep(0.05)
writer.release_workbook_lock(workbook, request_id=request_id)
"""


class StudentMasterWriterTests(unittest.TestCase):
    def _new_workbook(self, rows: list[tuple[object, ...]]) -> Path:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "synthetic_master.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.title = "Students"
        sheet.append(list(HEADERS))
        for row in rows:
            padded = list(row) + [None] * (len(HEADERS) - len(row))
            sheet.append(padded[: len(HEADERS)])
        book.save(path)
        book.close()
        self.directory = Path(directory.name)
        return path

    def _enroll(self, path: Path, **overrides):
        payload = {
            "sheet_name": "Students",
            "school_code": "SCH1",
            "student_unique_id": "1001",
            "updates": {"father_name": "Ramesh"},
            "expected_fingerprint": writer.workbook_fingerprint(path),
            "request_id": "req-a1",
            "backup_directory": self.directory / "backups",
        }
        payload.update(overrides)
        return writer.apply_enrollment(path, **payload)

    def _cell(self, path: Path, column: str, row_number: int = 2):
        book = load_workbook(path, data_only=False)
        try:
            sheet = book["Students"]
            index = HEADERS.index(column) + 1
            return sheet.cell(row_number, index).value
        finally:
            book.close()

    def _wait_ready(self, ready: Path, process: subprocess.Popen) -> None:
        deadline = time.time() + 20
        while time.time() < deadline:
            if ready.exists():
                return
            if process.poll() is not None:
                output = process.stderr.read().decode("utf-8", errors="replace")
                self.fail("lock holder exited early: " + output)
            time.sleep(0.05)
        process.kill()
        self.fail("lock holder did not become ready")

    def test_fill_blank_cell(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None, "NAN")])
        before = writer.workbook_fingerprint(path)
        report = self._enroll(
            path,
            updates={"father_name": "  Ramesh  ", "mother_name": "Meera"},
        )
        self.assertEqual(report.status, "verified")
        self.assertEqual(report.verification_status, "verified")
        self.assertEqual(report.cells_filled, ("father_name", "mother_name"))
        self.assertEqual(report.secondary_synchronization, "pending")
        self.assertTrue(report.master_verified)
        self.assertEqual(report.save_count, 1)
        self.assertNotEqual(report.fingerprint_after, before)
        self.assertEqual(self._cell(path, "father_name"), "Ramesh")
        self.assertEqual(self._cell(path, "mother_name"), "Meera")
        self.assertEqual(self._cell(path, "student_name"), "Anita")

    def test_preserve_nonempty_cell(self) -> None:
        path = self._new_workbook(
            [("SCH1", "1001", "Anita", None, None, None, None, None, None, "photo-a")]
        )
        report = self._enroll(
            path,
            updates={
                "student_name": "Other",
                "father_name": "Ramesh",
                "STUDENT_PHOTO_PATH": "photo-b",
            },
        )
        self.assertEqual(report.status, "verified")
        self.assertEqual(report.cells_filled, ("father_name",))
        self.assertEqual(
            report.cells_skipped_populated,
            ("student_name", "STUDENT_PHOTO_PATH"),
        )
        self.assertEqual(self._cell(path, "student_name"), "Anita")
        self.assertEqual(self._cell(path, "father_name"), "Ramesh")
        self.assertEqual(self._cell(path, "STUDENT_PHOTO_PATH"), "photo-a")

    def test_reject_uid_change(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = writer.workbook_fingerprint(path)
        report = self._enroll(
            path,
            updates={"student_unique_id": "2002", "father_name": "Ramesh"},
        )
        self.assertEqual(report.status, "rejected")
        self.assertIn("uid_change_refused", report.conflicts)
        self.assertEqual(writer.workbook_fingerprint(path), before)
        self.assertIsNone(self._cell(path, "father_name"))
        self.assertEqual(self._cell(path, "student_unique_id"), "1001")
        self.assertEqual(list(self.directory.glob("*.lock")), [])
        self.assertEqual(list((self.directory / "backups").glob("*")), [])

    def test_reject_wrong_fingerprint(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = writer.workbook_fingerprint(path)
        report = self._enroll(path, expected_fingerprint="0" * 64)
        self.assertEqual(report.status, "rejected")
        self.assertEqual(report.conflicts, ("fingerprint_mismatch",))
        self.assertEqual(report.save_count, 0)
        self.assertEqual(writer.workbook_fingerprint(path), before)
        self.assertFalse(writer.workbook_lock_path(path).exists())
        self.assertEqual(list((self.directory / "backups").glob("*")), [])

    def test_reject_ambiguous_identity(self) -> None:
        path = self._new_workbook(
            [
                ("SCH1", "1001", "Anita", None),
                ("SCH1", "1001", "Anita", None),
            ]
        )
        before = writer.workbook_fingerprint(path)
        report = self._enroll(path)
        self.assertEqual(report.status, "rejected")
        self.assertEqual(report.conflicts, ("ambiguous_identity",))
        self.assertEqual(writer.workbook_fingerprint(path), before)
        self.assertEqual(self._cell(path, "student_name", 2), "Anita")
        self.assertEqual(self._cell(path, "student_name", 3), "Anita")

    def test_refuse_second_writer(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = writer.workbook_fingerprint(path)
        ready = self.directory / "ready.txt"
        release = self.directory / "release.txt"
        process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                CHILD,
                str(MODULE_DIR),
                "hold",
                str(path),
                "holder-1",
                str(ready),
                str(release),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            self._wait_ready(ready, process)
            report = self._enroll(path, request_id="req-second")
            self.assertEqual(report.status, "rejected")
            self.assertEqual(report.conflicts, ("lock_held",))
            self.assertEqual(report.save_count, 0)
            self.assertEqual(writer.workbook_fingerprint(path), before)
            self.assertTrue(writer.workbook_lock_path(path).exists())
            self.assertEqual(ready.read_text(encoding="utf-8"), "held")
        finally:
            release.write_text("go", encoding="utf-8")
            process.wait(timeout=20)
            if process.stdout is not None:
                process.stdout.close()
            if process.stderr is not None:
                process.stderr.close()
        self.assertEqual(process.returncode, 0)
        self.assertFalse(writer.workbook_lock_path(path).exists())

    def test_refuse_when_backup_unverified(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = writer.workbook_fingerprint(path)
        real_hash = writer._sha256_file
        real_save = writer._save_workbook

        def fake_hash(candidate):
            if ".bak." in Path(candidate).name:
                return "ab" * 32
            return real_hash(candidate)

        def fail_save(workbook, destination):
            raise AssertionError("save was called after a bad backup")

        writer._sha256_file = fake_hash
        writer._save_workbook = fail_save
        try:
            report = self._enroll(path)
        finally:
            writer._sha256_file = real_hash
            writer._save_workbook = real_save
        self.assertEqual(report.status, "failed")
        self.assertIn("backup_failed", report.conflicts)
        self.assertEqual(writer.workbook_fingerprint(path), before)
        self.assertEqual(list((self.directory / "backups").glob("*.xlsx")), [])
        self.assertFalse(writer.workbook_lock_path(path).exists())
        self.assertEqual(report.lock_released, True)

    def test_backup_sha256_matches_original(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = writer.workbook_fingerprint(path)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified")
        self.assertIsNotNone(report.backup_path)
        backup = Path(report.backup_path)
        self.assertTrue(backup.is_file())
        digest = hashlib.sha256(backup.read_bytes()).hexdigest()
        self.assertEqual(digest, before)
        self.assertEqual(report.backup_fingerprint, before)
        self.assertNotEqual(writer.workbook_fingerprint(path), before)

    def test_exactly_one_save(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        calls: list[Path] = []
        real_save = writer._save_workbook

        def counting_save(workbook, destination):
            calls.append(Path(destination))
            real_save(workbook, destination)

        writer._save_workbook = counting_save
        try:
            report = self._enroll(path)
        finally:
            writer._save_workbook = real_save
        self.assertEqual(report.status, "verified")
        self.assertEqual(len(calls), 1)
        self.assertEqual(report.save_count, 1)
        self.assertTrue(str(calls[0]).endswith(".tmp.xlsx"))
        self.assertEqual(list(self.directory.glob("*.tmp.xlsx")), [])

    def test_reopen_saved_values(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None, None, "V")])
        report = self._enroll(path, updates={"father_name": "Ramesh"})
        self.assertEqual(report.verification_status, "verified")
        book = load_workbook(path, data_only=False)
        try:
            sheet = book["Students"]
            self.assertEqual(sheet.cell(2, 2).value, "1001")
            self.assertEqual(sheet.cell(2, 3).value, "Anita")
            self.assertEqual(sheet.cell(2, 4).value, "Ramesh")
            self.assertEqual(sheet.cell(2, 6).value, "V")
        finally:
            book.close()
        self.assertEqual(writer.workbook_fingerprint(path), report.fingerprint_after)

    def test_empty_ocr_does_not_clear(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", "Known", "Mother")])
        before = writer.workbook_fingerprint(path)
        report = self._enroll(
            path,
            updates={
                "student_name": "   ",
                "father_name": "nan",
                "mother_name": None,
            },
        )
        self.assertEqual(report.status, "verified")
        self.assertEqual(report.verification_status, "unchanged_no_write")
        self.assertEqual(report.save_count, 0)
        self.assertEqual(report.cells_filled, ())
        self.assertEqual(
            report.rejected_fields,
            ("student_name", "father_name", "mother_name"),
        )
        self.assertEqual(writer.workbook_fingerprint(path), before)
        self.assertEqual(self._cell(path, "student_name"), "Anita")
        self.assertEqual(self._cell(path, "father_name"), "Known")
        self.assertEqual(self._cell(path, "mother_name"), "Mother")

    def test_reject_duplicate_uid(self) -> None:
        path = self._new_workbook(
            [
                ("SCH1", "1001", "Anita", None),
                ("SCH2", "1001", "Other", None),
            ]
        )
        before = writer.workbook_fingerprint(path)
        report = self._enroll(path)
        self.assertEqual(report.status, "rejected")
        self.assertEqual(report.conflicts, ("duplicate_uid",))
        self.assertEqual(writer.workbook_fingerprint(path), before)
        self.assertIsNone(self._cell(path, "father_name", 2))
        self.assertIsNone(self._cell(path, "father_name", 3))

    def test_lock_released_after_success(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        report = self._enroll(path)
        self.assertEqual(report.status, "verified")
        self.assertTrue(report.lock_released)
        self.assertFalse(writer.workbook_lock_path(path).exists())

    def test_lock_survives_simulated_crash(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = writer.workbook_fingerprint(path)
        ready = self.directory / "crash-ready.txt"
        process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                CHILD,
                str(MODULE_DIR),
                "crash",
                str(path),
                "crashed-request",
                str(ready),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._wait_ready(ready, process)
        self.assertEqual(process.wait(timeout=20), 2)
        process.stdout.close()
        process.stderr.close()
        lock_path = writer.workbook_lock_path(path)
        payload = json.loads(lock_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["request_id"], "crashed-request")
        self.assertEqual(payload["pid"], process.pid)
        self.assertIn("hostname", payload)
        self.assertIn("started_at", payload)
        self.assertIn("process_name", payload)
        report = self._enroll(path, request_id="after-crash")
        self.assertEqual(report.conflicts, ("lock_held",))
        self.assertEqual(writer.workbook_fingerprint(path), before)
        self.assertFalse(
            writer.recover_workbook_lock(
                path,
                request_id="wrong-request",
                owner_token=str(payload["owner_token"]),
            )
        )
        self.assertFalse(
            writer.recover_workbook_lock(
                path,
                request_id="crashed-request",
                owner_token="ab" * 16,
            )
        )
        self.assertTrue(lock_path.exists())
        self.assertEqual(
            json.loads(lock_path.read_text(encoding="utf-8"))["request_id"],
            "crashed-request",
        )

    def test_no_database_or_external_service_imports(self) -> None:
        source = (MODULE_DIR / "student_master_writer.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertTrue(imported.isdisjoint(
            {"flask", "sqlite3", "gspread", "requests", "urllib", "http", "google"}
        ))
        for banned in (
            "MAIN_ASSISTANT",
            "school_records",
            "local_excel_sync",
            ".connect(",
            "sqlite",
            "gspread",
        ):
            self.assertNotIn(banned, source)
        parameters = writer.apply_enrollment.__code__.co_varnames
        self.assertNotIn("overwrite", parameters)
        self.assertNotIn("correction", parameters)

    def test_validation_failure_does_not_change_workbook(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()
        report = self._enroll(path, updates={"not_a_column": "value"})
        self.assertEqual(report.status, "rejected")
        self.assertEqual(report.conflicts, ("column_not_allowed",))
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(writer.workbook_lock_path(path).exists())
        self.assertFalse((self.directory / "backups").exists())

    def test_missing_student_does_not_create_row(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()
        report = self._enroll(path, student_unique_id="1002")
        self.assertEqual(report.conflicts, ("identity_not_found",))
        self.assertEqual(report.request_id, "req-a1")
        self.assertEqual(report.save_count, 0)
        self.assertEqual(path.read_bytes(), before)
        book = load_workbook(path, data_only=False)
        try:
            self.assertEqual(book["Students"].max_row, 2)
        finally:
            book.close()

    def test_readback_failure_keeps_backup_and_does_not_report_success(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = writer.workbook_fingerprint(path)
        real_replace = writer.os.replace

        def replace_then_damage(source, destination):
            real_replace(source, destination)
            with open(destination, "wb") as handle:
                handle.write(b"damaged")

        writer.os.replace = replace_then_damage
        try:
            report = self._enroll(path)
        finally:
            writer.os.replace = real_replace
        self.assertEqual(report.status, "failed")
        self.assertNotEqual(report.status, "verified")
        self.assertFalse(report.master_verified)
        self.assertTrue(report.detail.startswith("readback_failed"))
        self.assertIsNotNone(report.recovery)
        self._assert_post_replace_recovery(report.recovery, before)
        backup = Path(report.backup_path)
        self.assertEqual(hashlib.sha256(backup.read_bytes()).hexdigest(), before)
        self.assertNotEqual(path.read_bytes(), backup.read_bytes())
        self.assertTrue(report.lock_released)

    def _assert_post_replace_recovery(self, recovery: str, before: str) -> None:
        lowered = recovery.lower()
        self.assertIn("may already contain the replacement", lowered)
        self.assertIn("backup fingerprint", lowered)
        self.assertIn(before, recovery)
        self.assertIn("do not restore the backup automatically", lowered)
        self.assertNotIn("not replaced", lowered)
        self.assertNotIn("untouched", lowered)

    def _owned_lock_record(self, request_id: str) -> dict[str, object]:
        return {
            "schema": 1,
            "request_id": request_id,
            "owner_token": "ab" * 16,
            "pid": 4321,
            "process_name": "python.exe",
            "hostname": "synthetic-host",
            "started_at": "2000-01-01T00:00:00Z",
            "started_ns": 1,
        }

    def test_preserves_formula_zero_and_other_sheet(self) -> None:
        path = self._new_workbook(
            [("SCH1", "1001", "Anita", None, None, "V", None, "=1+1", 0)]
        )
        book = load_workbook(path)
        notes = book.create_sheet("Notes")
        notes["A1"] = "keep"
        notes["B1"] = 0
        notes["C1"] = "=2+2"
        book.save(path)
        book.close()
        report = self._enroll(
            path,
            updates={
                "father_name": "Ramesh",
                "address": "changed",
                "roll_number": "9",
            },
        )
        self.assertEqual(report.status, "verified", report.detail)
        self.assertEqual(report.cells_filled, ("father_name",))
        self.assertEqual(report.cells_skipped_populated, ("address", "roll_number"))
        book = load_workbook(path, data_only=False)
        try:
            sheet = book["Students"]
            self.assertEqual(sheet["D2"].value, "Ramesh")
            self.assertEqual(sheet["F2"].value, "V")
            self.assertEqual(sheet["H2"].value, "=1+1")
            self.assertEqual(sheet["H2"].data_type, "f")
            self.assertEqual(sheet["I2"].value, 0)
            self.assertEqual(sheet["I2"].data_type, "n")
            self.assertEqual(book["Notes"]["A1"].value, "keep")
            self.assertEqual(book["Notes"]["B1"].value, 0)
            self.assertEqual(book["Notes"]["C1"].value, "=2+2")
            self.assertEqual(book.sheetnames, ["Students", "Notes"])
        finally:
            book.close()

    def test_reject_school_code_change(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()
        report = self._enroll(
            path,
            updates={"school_code": "SCH2", "father_name": "Ramesh"},
        )
        self.assertEqual(report.status, "rejected")
        self.assertIn("school_code_change_refused", report.conflicts)
        self.assertEqual(path.read_bytes(), before)
        self.assertIsNone(self._cell(path, "father_name"))

    def test_reject_xlsm_and_xls_suffix(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        for suffix in (".xlsm", ".xls"):
            target = path.with_suffix(suffix)
            target.write_bytes(path.read_bytes())
            before = target.read_bytes()
            report = self._enroll(target, request_id="req-" + suffix[1:])
            self.assertEqual(report.conflicts, ("workbook_suffix",))
            self.assertEqual(target.read_bytes(), before)
            self.assertFalse(writer.workbook_lock_path(target).exists())

    def test_reject_unsupported_package_parts(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        original = path.read_bytes()
        cases = {
            "macro": "xl/vbaProject.bin",
            "drawing": "xl/drawings/drawing1.xml",
            "link": "xl/externalLinks/externalLink1.xml",
        }
        for name, member in cases.items():
            target = self.directory / (name + ".xlsx")
            target.write_bytes(original)
            with zipfile.ZipFile(target, "a") as archive:
                archive.writestr(member, b"unsupported")
            before = target.read_bytes()
            report = self._enroll(target, request_id="req-" + name)
            self.assertEqual(report.status, "rejected", report.detail)
            self.assertEqual(report.conflicts, ("unsupported_workbook",))
            self.assertEqual(target.read_bytes(), before)
            self.assertFalse(writer.workbook_lock_path(target).exists())

    def test_replace_oserror_preserves_original_bytes(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()
        fingerprint = writer.workbook_fingerprint(path)

        def fail_replace(source, destination):
            raise OSError("simulated replace")

        writer.os.replace = fail_replace
        try:
            report = self._enroll(path)
        finally:
            writer.os.replace = real_replace
        self.assertEqual(report.detail, "replace_failed")
        self.assertEqual(path.read_bytes(), before)
        self.assertIn("not replaced", report.recovery.lower())
        backup = Path(report.backup_path)
        self.assertEqual(hashlib.sha256(backup.read_bytes()).hexdigest(), fingerprint)

    def test_partial_backup_is_removed(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()
        preserved = self.directory / "backups"
        preserved.mkdir()
        kept = preserved / "preserved.keep.bak.xlsx"
        kept.write_bytes(b"KEEP")

        def partial_copy(source, destination):
            with destination.open("wb") as handle:
                handle.write(b"PARTIAL")
            raise OSError("disk full")

        writer._copy_file = partial_copy
        try:
            report = self._enroll(path)
        finally:
            writer._copy_file = real_copy
        self.assertEqual(report.status, "failed")
        self.assertIn("backup_failed", report.conflicts)
        self.assertIsNone(report.backup_path)
        self.assertIsNone(report.backup_fingerprint)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(kept.read_bytes(), b"KEEP")
        self.assertEqual(list(preserved.glob("*.req-a1*.bak.xlsx")), [])
        self.assertFalse(writer.workbook_lock_path(path).exists())

    def test_backup_cleanup_error_is_reported(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()

        def partial_copy(source, destination):
            with destination.open("wb") as handle:
                handle.write(b"PARTIAL")
            raise OSError("disk full")

        def fail_cleanup(candidate, request_id):
            return "cleanup_failed:PermissionError"

        writer._copy_file = partial_copy
        writer._remove_owned_backup = fail_cleanup
        try:
            report = self._enroll(path)
        finally:
            writer._copy_file = real_copy
            writer._remove_owned_backup = real_remove_backup
        self.assertIn("cleanup_failed:PermissionError", report.detail)
        self.assertIsNone(report.backup_fingerprint)
        self.assertEqual(path.read_bytes(), before)
        leftovers = list((self.directory / "backups").glob("*.bak.xlsx"))
        self.assertEqual(len(leftovers), 1)
        self.assertEqual(leftovers[0].read_bytes(), b"PARTIAL")

    def test_post_replace_exception_does_not_claim_original_intact(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = writer.workbook_fingerprint(path)
        calls = {"count": 0}

        def fail_on_second(saved, snapshot, allowed):
            calls["count"] += 1
            if calls["count"] >= 2:
                raise RuntimeError("simulated")
            return real_verify(saved, snapshot, allowed)

        writer._verify_saved_workbook = fail_on_second
        try:
            report = self._enroll(path)
        finally:
            writer._verify_saved_workbook = real_verify
        self.assertEqual(report.status, "failed")
        self.assertTrue(report.detail.startswith("unexpected_"))
        self._assert_post_replace_recovery(report.recovery, before)
        self.assertEqual(self._cell(path, "father_name"), "Ramesh")
        self.assertNotEqual(writer.workbook_fingerprint(path), before)
        backup = Path(report.backup_path)
        self.assertEqual(writer.workbook_fingerprint(backup), before)

    def test_lock_open_failure_does_not_change_workbook(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()

        def fail_open(target):
            raise PermissionError(13, "denied", str(target))

        writer._lock_open_exclusive = fail_open
        try:
            report = self._enroll(path)
        finally:
            writer._lock_open_exclusive = real_open
        self.assertEqual(report.status, "failed")
        self.assertIn("lock_initialization_failed:PermissionError", report.detail)
        self.assertIn("cleanup=not_created", report.detail)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(writer.workbook_lock_path(path).exists())

    def test_lock_json_write_failure_removes_partial_lock(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()

        def partial_write(handle, payload):
            writer._lock_write_raw(handle, b"{")
            raise OSError(28, "disk full")

        writer._lock_write_record = partial_write
        try:
            report = self._enroll(path)
        finally:
            writer._lock_write_record = real_write
        self.assertEqual(report.status, "failed")
        self.assertIn("lock_initialization_failed:OSError", report.detail)
        self.assertIn("cleanup=removed", report.detail)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(writer.workbook_lock_path(path).exists())

    def test_lock_fsync_failure_removes_partial_lock(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()

        def fail_fsync(handle):
            raise OSError(28, "fsync failed")

        writer._lock_fsync = fail_fsync
        try:
            report = self._enroll(path)
        finally:
            writer._lock_fsync = real_fsync
        self.assertEqual(report.status, "failed")
        self.assertIn("lock_initialization_failed:OSError", report.detail)
        self.assertIn("cleanup=removed", report.detail)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(writer.workbook_lock_path(path).exists())

    def test_release_wrong_request_id_keeps_lock(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        writer.acquire_workbook_lock(path, request_id="owner-a")
        try:
            self.assertFalse(writer.release_workbook_lock(path, request_id="other-id"))
            payload = writer.held_lock_record(path, request_id="owner-a")
            self.assertIsNotNone(payload)
            self.assertEqual(payload["request_id"], "owner-a")
            self.assertTrue(writer.release_workbook_lock(path, request_id="owner-a"))
        finally:
            writer.release_workbook_lock(path, request_id="owner-a")
        self.assertFalse(writer.workbook_lock_path(path).exists())

    def test_held_lock_cannot_be_replaced(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        writer.acquire_workbook_lock(path, request_id="owner-a")
        lock_path = writer.workbook_lock_path(path)
        try:
            with self.assertRaises(OSError):
                lock_path.unlink()
            with self.assertRaises(OSError):
                lock_path.write_text("replaced", encoding="utf-8")
            payload = writer.held_lock_record(path, request_id="owner-a")
            self.assertIsNotNone(payload)
            self.assertEqual(payload["request_id"], "owner-a")
            self.assertFalse(
                writer.recover_workbook_lock(
                    path,
                    request_id="owner-a",
                    owner_token=str(payload["owner_token"]),
                )
            )
            self.assertTrue(lock_path.exists())
        finally:
            self.assertTrue(writer.release_workbook_lock(path, request_id="owner-a"))
        self.assertFalse(lock_path.exists())

    def test_recover_requires_complete_matching_record(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        lock_path = writer.workbook_lock_path(path)
        lock_path.write_text('{"request_id":"dead-1"}', encoding="utf-8")
        self.assertFalse(
            writer.recover_workbook_lock(
                path,
                request_id="dead-1",
                owner_token="ab" * 16,
            )
        )
        self.assertTrue(lock_path.exists())
        lock_path.write_text(
            json.dumps(self._owned_lock_record("dead-1"), sort_keys=True),
            encoding="utf-8",
        )
        self.assertFalse(
            writer.recover_workbook_lock(
                path,
                request_id="other-id",
                owner_token="ab" * 16,
            )
        )
        self.assertFalse(
            writer.recover_workbook_lock(
                path,
                request_id="dead-1",
                owner_token="cd" * 16,
            )
        )
        self.assertEqual(
            json.loads(lock_path.read_text(encoding="utf-8"))["request_id"],
            "dead-1",
        )
        self.assertFalse(writer.release_workbook_lock(path, request_id="dead-1"))
        self.assertTrue(lock_path.exists())
        self.assertTrue(
            writer.recover_workbook_lock(
                path,
                request_id="dead-1",
                owner_token="ab" * 16,
            )
        )
        self.assertFalse(lock_path.exists())

    def test_stale_lock_is_not_removed_automatically(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()
        lock_path = writer.workbook_lock_path(path)
        record = self._owned_lock_record("stale-owner")
        record["pid"] = 1
        record["started_at"] = "1999-01-01T00:00:00Z"
        lock_path.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        report = self._enroll(path, request_id="new-writer")
        self.assertEqual(report.conflicts, ("lock_held",))
        self.assertEqual(path.read_bytes(), before)
        stored = json.loads(lock_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["request_id"], "stale-owner")
        self.assertEqual(stored["pid"], 1)

    def _save_book(self, path: Path, book: Workbook) -> None:
        book.save(path)
        book.close()

    def _replace_zip(self, path: Path, mutator) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(buffer, "w") as target:
            for info in source.infolist():
                payload = mutator(info.filename, source.read(info.filename))
                if payload is None:
                    continue
                target.writestr(info.filename, payload)
        path.write_bytes(buffer.getvalue())

    def _assert_feature_rejected(self, path: Path, request_id: str, detail: str) -> None:
        before = path.read_bytes()
        report = self._enroll(path, request_id=request_id)
        self.assertEqual(report.status, "rejected", report.detail)
        self.assertEqual(report.conflicts, ("unsupported_workbook",))
        self.assertIn(detail, report.detail)
        self.assertEqual(report.save_count, 0)
        self.assertIsNone(report.backup_path)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(writer.workbook_lock_path(path).exists())
        self.assertFalse((self.directory / "backups").exists())

    def test_preserves_conditional_formatting(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        book["Students"].conditional_formatting.add(
            "D2:D10",
            CellIsRule(operator="equal", formula=['"X"'], stopIfTrue=True),
        )
        self._save_book(path, book)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            rules = list(book["Students"].conditional_formatting._cf_rules.values())
            self.assertEqual(len(rules), 1)
            self.assertEqual(rules[0][0].type, "cellIs")
            self.assertEqual(rules[0][0].operator, "equal")
            self.assertEqual(tuple(rules[0][0].formula), ('"X"',))
            self.assertTrue(rules[0][0].stopIfTrue)
            self.assertEqual(book["Students"]["D2"].value, "Ramesh")
        finally:
            book.close()

    def test_preserves_header_and_footer(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        sheet = book["Students"]
        sheet.oddHeader.left.text = "SYNTHETIC"
        sheet.oddFooter.center.text = "FOOT"
        sheet.HeaderFooter.differentOddEven = True
        sheet.evenHeader.right.text = "EVEN"
        self._save_book(path, book)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            sheet = book["Students"]
            self.assertEqual(sheet.oddHeader.left.text, "SYNTHETIC")
            self.assertEqual(sheet.oddFooter.center.text, "FOOT")
            self.assertTrue(sheet.HeaderFooter.differentOddEven)
            self.assertEqual(sheet.evenHeader.right.text, "EVEN")
        finally:
            book.close()

    def test_preserves_page_margins(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        book["Students"].page_margins = PageMargins(
            left=0.4,
            right=0.5,
            top=0.6,
            bottom=0.7,
            header=0.2,
            footer=0.3,
        )
        self._save_book(path, book)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            margins = book["Students"].page_margins
            self.assertEqual(
                (margins.left, margins.right, margins.top, margins.bottom, margins.header, margins.footer),
                (0.4, 0.5, 0.6, 0.7, 0.2, 0.3),
            )
        finally:
            book.close()

    def test_preserves_sheet_protection(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        book["Students"].protection.enable()
        book["Students"].protection.password = "synthetic"
        self._save_book(path, book)
        book = load_workbook(path)
        try:
            before = book["Students"].protection.password
            self.assertTrue(book["Students"].protection.sheet)
            self.assertIsNotNone(before)
        finally:
            book.close()
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            self.assertTrue(book["Students"].protection.sheet)
            self.assertEqual(book["Students"].protection.password, before)
        finally:
            book.close()

    def test_preserves_outline_grouping(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        sheet = book["Students"]
        sheet.row_dimensions[3].outline_level = 2
        sheet.column_dimensions["D"].outline_level = 1
        sheet.sheet_properties.outlinePr.summaryBelow = False
        sheet.sheet_format.outlineLevelRow = 2
        self._save_book(path, book)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            sheet = book["Students"]
            self.assertEqual(sheet.row_dimensions[3].outline_level, 2)
            self.assertEqual(sheet.column_dimensions["D"].outline_level, 1)
            self.assertFalse(sheet.sheet_properties.outlinePr.summaryBelow)
            self.assertEqual(sheet.sheet_format.outlineLevelRow, 2)
        finally:
            book.close()

    def test_preserves_calculation_properties(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        book.calculation.calcMode = "manual"
        book.calculation.fullCalcOnLoad = True
        book.calculation.calcId = 191029
        book.properties.title = "Synthetic master"
        book.properties.creator = "EDUNEXA"
        self._save_book(path, book)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            self.assertEqual(book.calculation.calcMode, "manual")
            self.assertTrue(book.calculation.fullCalcOnLoad)
            self.assertEqual(book.calculation.calcId, 191029)
            self.assertEqual(book.properties.title, "Synthetic master")
            self.assertEqual(book.properties.creator, "EDUNEXA")
        finally:
            book.close()

    def test_preserves_hidden_and_very_hidden_sheets(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        hidden = book.create_sheet("Hidden")
        hidden.sheet_state = "hidden"
        hidden["A1"] = "keep-hidden"
        very = book.create_sheet("Very")
        very.sheet_state = "veryHidden"
        very["B2"] = 0
        self._save_book(path, book)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            self.assertEqual(book.sheetnames, ["Students", "Hidden", "Very"])
            self.assertEqual(book["Hidden"].sheet_state, "hidden")
            self.assertEqual(book["Hidden"]["A1"].value, "keep-hidden")
            self.assertEqual(book["Very"].sheet_state, "veryHidden")
            self.assertEqual(book["Very"]["B2"].value, 0)
        finally:
            book.close()

    def test_preserves_defined_names(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        book.defined_names.add(DefinedName(name="StudentAnchor", attr_text="Students!$A$1"))
        self._save_book(path, book)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            names = {item.name: item for item in book.defined_names.values()}
            self.assertEqual(names["StudentAnchor"].attr_text, "Students!$A$1")
        finally:
            book.close()

    def test_rejects_defined_name_openpyxl_drops(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])

        def mutate(name, payload):
            if name == "xl/workbook.xml":
                text = payload.decode("utf-8")
                return text.replace(
                    "<definedNames/>",
                    '<definedNames><definedName name="LocalMark" localSheetId="0" hidden="1">'
                    "Students!$B$1</definedName></definedNames>",
                ).encode("utf-8")
            return payload

        self._replace_zip(path, mutate)
        self._assert_feature_rejected(path, "req-name", "unsupported_defined_name:localSheetId")

    def test_preserves_page_breaks_and_print_titles(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        sheet = book["Students"]
        sheet.row_breaks.append(Break(id=2))
        sheet.print_title_rows = "1:1"
        sheet.freeze_panes = "A2"
        self._save_book(path, book)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            sheet = book["Students"]
            self.assertEqual([item.id for item in sheet.row_breaks.brk], [2])
            self.assertEqual(sheet.print_title_rows, "$1:$1")
            self.assertEqual(str(sheet.freeze_panes), "A2")
        finally:
            book.close()

    def test_preserves_merged_ranges(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        book = load_workbook(path)
        book["Students"].merge_cells("A3:B3")
        book["Students"]["A3"] = "merged"
        self._save_book(path, book)
        report = self._enroll(path)
        self.assertEqual(report.status, "verified", report.detail)
        book = load_workbook(path)
        try:
            self.assertEqual([str(item) for item in book["Students"].merged_cells.ranges], ["A3:B3"])
            self.assertEqual(book["Students"]["A3"].value, "merged")
        finally:
            book.close()

    def test_rejects_sparkline_extension(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        sparkline = (
            '<extLst><ext uri="{05C60535-1F16-4fd2-B633-F4F36F0B64E0}">'
            '<x14:sparklineGroups xmlns:x14="http://schemas.microsoft.com/office/spreadsheetml/2009/9/main"/>'
            "</ext></extLst>"
        )

        def mutate(name, payload):
            if name == "xl/worksheets/sheet1.xml":
                text = payload.decode("utf-8")
                return text.replace("</worksheet>", sparkline + "</worksheet>").encode("utf-8")
            return payload

        self._replace_zip(path, mutate)
        self._assert_feature_rejected(path, "req-spark", "unsupported_sparkline")

    def test_rejects_extension_list(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        extension = '<extLst><ext uri="{00000000-0000-0000-0000-000000000000}"></ext></extLst>'

        def mutate(name, payload):
            if name == "xl/worksheets/sheet1.xml":
                text = payload.decode("utf-8")
                return text.replace("</worksheet>", extension + "</worksheet>").encode("utf-8")
            return payload

        self._replace_zip(path, mutate)
        self._assert_feature_rejected(path, "req-ext", "unsupported_extension")

    def test_rejects_calc_chain(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        buffer = io.BytesIO()
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(buffer, "w") as target:
            for info in source.infolist():
                target.writestr(info.filename, source.read(info.filename))
            target.writestr("xl/calcChain.xml", b"<calcChain/>")
        path.write_bytes(buffer.getvalue())
        self._assert_feature_rejected(path, "req-calc", "unsupported_calc_chain")

    def test_rejects_unknown_relationship_type(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        extra = (
            '<Relationship Id="rId99" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/printerSettings" '
            'Target="theme/theme1.xml"/>'
        )

        def mutate(name, payload):
            if name == "xl/_rels/workbook.xml.rels":
                text = payload.decode("utf-8")
                return text.replace("</Relationships>", extra + "</Relationships>").encode("utf-8")
            return payload

        self._replace_zip(path, mutate)
        self._assert_feature_rejected(path, "req-rel", "unsupported_relationship")

    def test_rejects_external_relationship_target(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        extra = (
            '<Relationship Id="rId99" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
            'Target="https://example.invalid/synthetic" TargetMode="External"/>'
        )

        def mutate(name, payload):
            if name == "xl/_rels/workbook.xml.rels":
                text = payload.decode("utf-8")
                return text.replace("</Relationships>", extra + "</Relationships>").encode("utf-8")
            return payload

        self._replace_zip(path, mutate)
        self._assert_feature_rejected(path, "req-external", "unsupported_external_link")

    def test_rejects_unsupported_content_type(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])

        def mutate(name, payload):
            if name == "[Content_Types].xml":
                text = payload.decode("utf-8")
                text = text.replace(
                    "application/vnd.openxmlformats-officedocument.theme+xml",
                    "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
                )
                return text.encode("utf-8")
            return payload

        self._replace_zip(path, mutate)
        self._assert_feature_rejected(path, "req-content", "unsupported_content_type")

    def test_rejects_workbook_property_that_would_be_dropped(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])

        def mutate(name, payload):
            if name == "xl/workbook.xml":
                text = payload.decode("utf-8")
                return text.replace(
                    "<workbookPr/>",
                    '<fileVersion appName="xl"/><workbookPr/>',
                ).encode("utf-8")
            return payload

        self._replace_zip(path, mutate)
        self._assert_feature_rejected(path, "req-fileversion", "unsupported_workbook_property:fileVersion")

    def test_temporary_save_failure_preserves_original(self) -> None:
        path = self._new_workbook([("SCH1", "1001", "Anita", None)])
        before = path.read_bytes()
        fingerprint = writer.workbook_fingerprint(path)

        def fail_save(workbook, destination):
            raise OSError("simulated save")

        writer._save_workbook = fail_save
        try:
            report = self._enroll(path)
        finally:
            writer._save_workbook = real_save
        self.assertEqual(report.status, "failed")
        self.assertEqual(report.detail, "unexpected_OSError")
        self.assertIn("not replaced", report.recovery.lower())
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(writer.workbook_fingerprint(Path(report.backup_path)), fingerprint)
        self.assertTrue(report.lock_released)
        self.assertFalse(writer.workbook_lock_path(path).exists())


if __name__ == "__main__":
    unittest.main()
