# -*- coding: utf-8 -*-
"""Read-only question import. The live question bank is not opened."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from docx import Document
from pypdf import PdfReader

PLATFORM = (
    Path(__file__).resolve().parents[2]
    / "02_SOURCE_CODE"
    / "DEVELOPING"
    / "EDUNEXA_PLATFORM"
)
sys.path.insert(0, str(PLATFORM.parent))

from EDUNEXA_PLATFORM.app import create_app  # noqa: E402
from EDUNEXA_PLATFORM.config import load_config  # noqa: E402
from EDUNEXA_PLATFORM.errors import ValidationError  # noqa: E402
from EDUNEXA_PLATFORM.paper_register import REGISTER_FIELDS  # noqa: E402
from EDUNEXA_PLATFORM.question_bank_import import (  # noqa: E402
    REQUIRED_QUESTION_COLUMNS,
    build_question_preview,
    open_read_only_source,
)

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class QuestionBankImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.root = Path(tempfile.mkdtemp())
        self.output = self.root / "paper_out"
        self.output.mkdir()
        self.assets = self.root / "images"
        self.assets.mkdir()
        (self.assets / "images").mkdir()
        Image.new("RGB", (12, 8), "white").save(self.assets / "sheet.png")
        Image.new("RGB", (10, 10), "white").save(self.assets / "images" / "nested.png")
        Image.new("RGB", (8, 4), "white").save(self.assets / "orphan.png")
        self.source = self.root / "questions.sqlite"
        self.app = create_app(
            load_config(
                {
                    "EDUNEXA_ROOT": str(self.root),
                    "EDUNEXA_ENV": "trial",
                    "EDUNEXA_TRIAL_PASSWORD": "synthetic-pass",
                    "EDUNEXA_SESSION_SECRET": "synthetic-secret",
                    "EDUNEXA_TRIAL_DAYS": "7",
                }
            )
        )
        self.app.config["EDUNEXA_PAPER_OUTPUT"] = str(self.output)
        self.app.config["EDUNEXA_PAPER_ASSETS"] = str(self.assets)
        self.client = self.app.test_client()
        self.store = self.app.config["EDUNEXA_PAPER"]

    def tearDown(self) -> None:
        current = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.assertEqual(current, self._marker_snapshot)
        register_dir = self.root / "06_CONFIG" / "SCHOOL_MASTER"
        workbooks = [path for path in self.root.rglob("*.xlsx") if register_dir not in path.parents]
        self.assertEqual(workbooks, [])
        self.assertEqual(list(self.root.rglob("*.partial")), [])
        self.assertEqual(list(self.root.rglob("*.pending")), [])

    def teacher(self, client=None) -> str:
        active = self.client if client is None else client
        self.assertEqual(active.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        return active.get("/api/home").get_json()["csrf_token"]

    def preview(self, path: Path | None = None):
        return self.store.preview_question_import(
            str(path or self.source),
            enabled=True,
            asset_root=str(self.assets),
            asset_root_id="synthetic-assets",
        )

    def commit(self, import_id: str, path: Path | None = None):
        return self.store.commit_question_import(
            str(path or self.source),
            import_id,
            enabled=True,
            asset_root=str(self.assets),
            asset_root_id="synthetic-assets",
        )

    def test_preview_classifies_without_writing_and_commit_is_idempotent(self) -> None:
        _write_questions(self.source, _sample_rows())
        digest = _sha(self.source)
        token = self.teacher()
        created = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": [{"id": 1, "marks": 5}, {"id": 2, "marks": 3}],
            },
        )
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        draft_id = created.get_json()["id"]
        before = {int(row["id"]): row.get("stem") for row in self.store.question_snapshot()}
        report = self.preview()
        self.assertEqual(_sha(self.source), digest)
        self.assertEqual({int(row["id"]): row.get("stem") for row in self.store.question_snapshot()}, before)
        self.assertEqual(report["schema_status"], "accepted")
        self.assertEqual(report["live_import"]["status"], "BLOCKED")
        self.assertEqual(report["school_scope"]["status"], "BLOCKED")
        self.assertNotIn("orphan.png", json.dumps(report["records"]))
        counts = report["counts"]
        self.assertEqual(counts["NEW_QUESTION"], 3)
        self.assertEqual(counts["EXISTING_UNCHANGED"], 1)
        self.assertEqual(counts["EXISTING_CHANGED"], 1)
        self.assertEqual(counts["DUPLICATE_ID"], 2)
        self.assertEqual(counts["INVALID_RECORD"], 2)
        self.assertEqual(counts["MISSING_REQUIRED_FIELD"], 1)
        self.assertEqual(counts["UNKNOWN_SCHEMA_FIELD"], 1)
        self.assertEqual(counts["IMAGE_PATH_UNRESOLVED"], 1)
        self.assertEqual(counts["SOURCE_SCHEMA_MISMATCH"], 0)
        by_id = {}
        for row in report["records"]:
            by_id.setdefault(row["question_id"], []).append(row)
        self.assertEqual(by_id[1][0]["classification"], "EXISTING_UNCHANGED")
        self.assertEqual(by_id[2][0]["classification"], "EXISTING_CHANGED")
        self.assertEqual(by_id[2][0]["changed_fields"], ["stem"])
        self.assertEqual(by_id[180100][0]["classification"], "NEW_QUESTION")
        self.assertEqual(by_id[180100][0]["difficulty"], "UNKNOWN")
        self.assertEqual(by_id[180100][0]["chapter"], "UNKNOWN")
        self.assertEqual(by_id[180102][0]["classification"], "IMAGE_PATH_UNRESOLVED")
        self.assertEqual(by_id[180102][0]["mapping_status"], "MISSING")
        self.assertEqual(by_id[180101][0]["mapping_status"], "VERIFIED")
        self.assertEqual(by_id[180101][0]["stored_path"], "sheet.png")
        self.assertEqual(by_id[180107][0]["stored_path"], "images/nested.png")
        self.assertEqual(by_id[180107][0]["mapping_status"], "VERIFIED")
        self.assertTrue(all(row["classification"] == "DUPLICATE_ID" for row in by_id[180105]))
        self.assertEqual(sorted(report["importable_ids"]), [180100, 180101, 180107])
        committed = self.commit("batch-0001")
        self.assertEqual(committed["commit_status"], "completed")
        self.assertFalse(committed["idempotent"])
        self.assertEqual(committed["imported_ids"], [180100, 180101, 180107])
        self.assertEqual(committed["identities"][0]["source_id"], 180100)
        self.assertEqual(committed["identities"][0]["destination_id"], 180100)
        self.assertEqual(committed["live_import"]["status"], "BLOCKED")
        self.assertEqual(_sha(self.source), digest)
        self.assertEqual(self.store.bank.get(2)["stem"], "Synthetic merit five")
        self.assertIsNone(self.store.bank.get(180102))
        self.assertIsNone(self.store.bank.get(180104))
        self.assertIsNone(self.store.bank.get(180105))
        kept = self.client.get(f"/api/paper/drafts/{draft_id}")
        self.assertEqual([item["id"] for item in kept.get_json()["questions"]], [1, 2])
        self.assertEqual([item["marks"] for item in kept.get_json()["questions"]], [5, 3])
        repeated = self.commit("batch-0001")
        self.assertEqual(repeated["commit_status"], "completed")
        self.assertTrue(repeated["idempotent"])
        self.assertEqual(repeated["imported_ids"], [])
        self.assertEqual(repeated["identities"][0]["destination_id"], 180100)
        again = self.commit("batch-0002")
        self.assertEqual(again["imported_ids"], [])
        self.assertEqual(len([row for row in self.store.question_snapshot() if int(row["id"]) == 180100]), 1)
        listed = self.client.get("/api/paper/questions?board=1&class=III&subject=MATH&topic=Shapes")
        self.assertEqual([item["id"] for item in listed.get_json()["questions"]], [180100])
        self.store.question_imports.fail_next = True
        with self.assertRaises(ValidationError):
            self.commit("batch-0003")
        self.assertEqual(self.store.question_imports.current["batch-0003"]["status"], "failed")
        self.assertIsNone(self.store.bank.get(180199))

    def test_schema_path_and_read_only_guards(self) -> None:
        missing = self.root / "absent.sqlite"
        with self.assertRaises(ValidationError) as absent:
            self.preview(missing)
        self.assertEqual(str(absent.exception), "question source was not found")
        self.assertFalse(missing.exists())
        blocked = self.root / "legacy.db"
        blocked.write_bytes(b"do-not-open")
        with self.assertRaises(ValidationError) as suffix:
            self.preview(blocked)
        self.assertEqual(str(suffix.exception), "question source is not a verified export")
        self.assertEqual(blocked.read_bytes(), b"do-not-open")
        with self.assertRaises(ValidationError) as disabled:
            build_question_preview(str(self.source), [], enabled=False)
        self.assertEqual(str(disabled.exception), "question import is disabled")
        other = self.root / "other.sqlite"
        _write_questions(other, [(180199, 1, "III", "MATH", "", "mcq", json.dumps({"stem": "Other file"}), None, None, None, None)])
        _write_questions(self.source, _sample_rows())
        self.preview()
        self.assertIsNone(self.store.bank.get(180199))
        narrow = self.root / "narrow.sqlite"
        _write_sql(narrow, "id INTEGER, board_id INTEGER, class_level TEXT, subject TEXT, topic TEXT, question_type TEXT, content_json TEXT, marks INTEGER, answer_key_json TEXT, image_path TEXT")
        mismatched = self.preview(narrow)
        self.assertEqual(mismatched["schema_status"], "SOURCE_SCHEMA_MISMATCH")
        self.assertEqual(mismatched["missing_columns"], ["difficulty"])
        self.assertEqual(mismatched["records"], [])
        refused = self.commit("batch-0010", narrow)
        self.assertEqual(refused["commit_status"], "refused")
        self.assertEqual(refused["imported_ids"], [])
        extra = self.root / "extra.sqlite"
        _write_sql(extra, ", ".join(REQUIRED_QUESTION_COLUMNS) + ", language TEXT")
        unknown = self.preview(extra)
        self.assertEqual(unknown["schema_status"], "UNKNOWN_SCHEMA_FIELD")
        self.assertEqual(unknown["unknown_columns"], ["language"])
        self.assertEqual(self.commit("batch-0011", extra)["commit_status"], "refused")
        readable = open_read_only_source(self.source)
        with self.assertRaises(sqlite3.OperationalError):
            readable.execute("CREATE TABLE blocked (id INTEGER)")
        readable.close()
        self.assertEqual(_sha(self.source), _sha(self.source))

    def test_imported_question_keeps_teacher_marks_and_registers_the_paper(self) -> None:
        _write_questions(
            self.source,
            [
                (180120, 1, "III", "MATH", "Shapes", "mcq", json.dumps({"stem": "Imported text", "options": ["Alpha", "Beta"]}), 4, None, None, None),
                (180121, 1, "LKG", "MATH", "", "image", json.dumps({"stem": "Imported worksheet"}), 1, None, None, "sheet.png"),
            ],
        )
        committed = self.commit("batch-0020")
        self.assertEqual(committed["imported_ids"], [180120, 180121])
        token = self.teacher()
        self.client.post(
            "/api/paper-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "North Synthetic"},
        )
        created = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": [{"id": 1, "marks": 2}, {"id": 180120, "marks": 6}],
            },
        )
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        draft = created.get_json()
        self.assertEqual([item["id"] for item in draft["questions"]], [1, 180120])
        self.assertEqual([item["marks"] for item in draft["questions"]], [2, 6])
        ready = self.client.post(
            f"/api/paper/drafts/{draft['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026", "student_quantity": 4},
        )
        self.assertEqual(ready.status_code, 200, ready.get_data(as_text=True))
        body = ready.get_json()
        document = Document(str(self.output / body["document"]))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        for table in document.tables:
            for row in table.rows:
                text += "\n" + " | ".join(cell.text for cell in row.cells)
        self.assertLess(text.index("Synthetic merit two"), text.index("Imported text"))
        self.assertIn("[6]", text)
        self.assertNotIn("[4]", text)
        self.assertIn("A) Alpha", text)
        pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(str(self.output / body["pdf"])).pages)
        self.assertIn("Imported text", pdf_text)
        self.assertIn("[6]", pdf_text)
        stored = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(set(stored["rows"][0]), set(REGISTER_FIELDS))
        self.assertEqual(stored["rows"][0]["student_quantity"], 4)
        manifest = json.loads((self.output / "paper-output-manifest.json").read_text(encoding="utf-8"))
        current = manifest["current"][f"SYN-DRAFT-{draft['id']}"]
        self.assertEqual(current["status"], "completed")
        self.assertEqual(current["docx_sha256"], _sha(self.output / body["document"]))
        worksheet = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "LKG",
                "subject": "MATH",
                "question_ids": [{"id": 180121, "marks": 2}],
            },
        )
        self.assertEqual(worksheet.status_code, 200, worksheet.get_data(as_text=True))
        generated = self.client.post(
            f"/api/paper/drafts/{worksheet.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(generated.status_code, 200, generated.get_data(as_text=True))
        worksheet_doc = Document(str(self.output / generated.get_json()["document"]))
        self.assertGreaterEqual(len(worksheet_doc.inline_shapes), 1)

    def test_route_stays_disabled_and_rejects_a_request_path(self) -> None:
        _write_questions(self.source, _sample_rows())
        denied = self.client.post("/api/paper/questions/import-preview", json={"import_id": "batch-0030"})
        self.assertEqual(denied.status_code, 401)
        token = self.teacher()
        closed = self.client.post("/api/paper/questions/import-preview", json={"csrf_token": token})
        self.assertEqual(closed.status_code, 409)
        self.assertEqual(closed.get_json()["error"], "question import is disabled")
        supplied = self.client.post(
            "/api/paper/questions/import-preview",
            json={"csrf_token": token, "database": str(self.source)},
        )
        self.assertEqual(supplied.status_code, 400)
        self.assertIn("filesystem paths", supplied.get_json()["error"])
        self.app.config["EDUNEXA_QUESTION_IMPORT"] = True
        self.app.config["EDUNEXA_QUESTION_SOURCE"] = str(self.source)
        opened = self.client.post("/api/paper/questions/import-preview", json={"csrf_token": token, "school_code": "SCH99"})
        self.assertEqual(opened.status_code, 200, opened.get_data(as_text=True))
        self.assertNotIn("importable_rows", opened.get_json())
        self.assertEqual(opened.get_json()["live_import"]["status"], "BLOCKED")
        first = self.client.post(
            "/api/paper/questions/import-commit",
            json={"csrf_token": token, "import_id": "batch-0031", "school_code": "SCH99"},
        )
        self.assertEqual(first.status_code, 200, first.get_data(as_text=True))
        self.assertEqual(first.get_json()["commit_status"], "completed")
        second = self.client.post(
            "/api/paper/questions/import-commit",
            json={"csrf_token": token, "import_id": "batch-0031"},
        )
        self.assertTrue(second.get_json()["idempotent"])
        self.client.post("/logout")
        accounts = self.app.config["EDUNEXA_ACCOUNTS"]
        accounts.create_school("North School", "Hisar", "SCH01", "school-pass")
        accounts.allow_entry_for_synthetic_test("SCH01")
        school_csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        entered = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_csrf, "school_code": "SCH01", "password": "school-pass"},
        )
        self.assertEqual(entered.status_code, 200)
        blocked = self.client.post(
            "/api/paper/questions/import-commit",
            json={"csrf_token": school_csrf, "import_id": "batch-0032"},
        )
        self.assertEqual(blocked.status_code, 401)

    def test_json_export_commit_can_be_repeated(self) -> None:
        export = self.root / "questions.json"
        export.write_text(
            json.dumps(
                {
                    "records": [
                        {
                            "id": 180130,
                            "board": 1,
                            "class": "IV",
                            "subject": "MATH",
                            "text": "Json import",
                            "marks": 3,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        report = self.preview(export)
        self.assertEqual(report["records"][0]["classification"], "NEW_QUESTION")
        self.assertEqual(report["records"][0]["difficulty"], "UNKNOWN")
        self.assertEqual(report["records"][0]["chapter"], "UNKNOWN")
        first = self.commit("batch-0040", export)
        second = self.commit("batch-0040", export)
        self.assertEqual(first["imported_ids"], [180130])
        self.assertTrue(second["idempotent"])
        self.assertEqual(self.store.bank.get(180130)["stem"], "Json import")
        self.assertEqual(self.store.bank.get(180130)["bank_marks"], 3)


def _sample_rows() -> list[tuple[object, ...]]:
    return [
        (1, 1, "III", "MATH", None, None, json.dumps({"stem": "Synthetic merit two"}), None, None, None, None),
        (2, 1, "III", "MATH", None, None, json.dumps({"stem": "Changed merit five"}), None, None, None, None),
        (180100, 1, "III", "MATH", "Shapes", "mcq", json.dumps({"stem": "Imported stem", "options": ["Alpha", "Beta"]}), 4, None, None, None),
        (180101, 1, "III", "MATH", "", "image", json.dumps({"stem": "Picture stem"}), 1, None, None, "sheet.png"),
        (180102, 1, "III", "MATH", "", "image", json.dumps({"stem": "Missing picture"}), 1, None, None, "missing-sheet.png"),
        (180103, 1, "III", "MATH", "", "mcq", json.dumps({}), 1, None, None, None),
        (180104, 1, "III", "MATH", "", "mcq", json.dumps({"stem": "Too many marks"}), 21, None, None, None),
        (180108, 1, "III", "MATH", "", "image", json.dumps({"stem": "Outside"}), 1, None, None, "../out.png"),
        (180105, 1, "III", "MATH", "", "mcq", json.dumps({"stem": "First copy"}), 1, None, None, None),
        (180105, 1, "III", "MATH", "", "mcq", json.dumps({"stem": "Second copy"}), 1, None, None, None),
        (180106, 1, "III", "MATH", "", "mcq", json.dumps({"stem": "Has hint", "hint": "secret"}), 1, None, None, None),
        (180107, 1, "III", "MATH", "", "image", json.dumps({"stem": "Nested picture", "image": "nested.png"}), 1, None, None, None),
    ]


def _write_questions(path: Path, rows: list[tuple[object, ...]]) -> None:
    _write_sql(path, ", ".join(REQUIRED_QUESTION_COLUMNS), rows)


def _write_sql(path: Path, columns: str, rows: list[tuple[object, ...]] | None = None) -> None:
    if path.exists():
        path.unlink()
    connection = sqlite3.connect(path)
    try:
        connection.execute(f"CREATE TABLE questions ({columns})")
        if rows:
            placeholders = ", ".join("?" for _ in rows[0])
            connection.executemany(f"INSERT INTO questions VALUES ({placeholders})", rows)
        connection.commit()
    finally:
        connection.close()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
