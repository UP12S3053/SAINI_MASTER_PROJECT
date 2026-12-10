# -*- coding: utf-8 -*-
"""Synthetic question-bank adapter. No live bank or image library is opened."""
from __future__ import annotations

import ast
import hashlib
import json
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
from EDUNEXA_PLATFORM.question_bank_adapter import adapt_records, live_source_block  # noqa: E402
from EDUNEXA_PLATFORM.question_image_manifest import build_image_mapping_manifest  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class QuestionBankAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.root = Path(tempfile.mkdtemp())
        self.output = self.root / "paper_out"
        self.output.mkdir()
        self.assets = self.root / "images"
        self.assets.mkdir()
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

    def test_valid_import_preserves_identity_text_type_and_marks(self) -> None:
        token = self.teacher()
        imported = self.client.post(
            "/api/paper/questions/import",
            json={
                "csrf_token": token,
                "school_code": "SCH99",
                "owner": "forged-owner",
                "evidence": "synthetic-export",
                "records": [
                    {
                        "id": 180001,
                        "board": 1,
                        "class": "III",
                        "subject": "MATH",
                        "topic": "Shapes",
                        "type": "mcq",
                        "text": "Synthetic imported stem",
                        "marks": 4,
                        "options": ["One", "Two"],
                        "answer_key": "secret-answer",
                        "merit": 9,
                    }
                ],
            },
        )
        self.assertEqual(imported.status_code, 200, imported.get_data(as_text=True))
        body = imported.get_json()
        self.assertEqual(body["live_source"]["status"], "BLOCKED")
        self.assertEqual(body["school_scope"]["status"], "BLOCKED")
        row = body["imported"][0]
        self.assertEqual(row["id"], 180001)
        self.assertEqual(row["stem"], "Synthetic imported stem")
        self.assertEqual(row["question_type"], "mcq")
        self.assertEqual(row["bank_marks"], 4)
        self.assertEqual(row["topic"], "Shapes")
        self.assertEqual(row["difficulty"], "UNKNOWN")
        self.assertEqual(row["chapter"], "UNKNOWN")
        self.assertNotIn("answer_key", row)
        self.assertNotIn("school_code", row)
        listed = self.client.get("/api/paper/questions?board=1&class=III&subject=MATH&topic=Shapes")
        self.assertEqual([item["id"] for item in listed.get_json()["questions"]], [180001])
        ordered = [
            item["id"]
            for item in self.client.get("/api/paper/questions?board=1&class=III&subject=MATH").get_json()["questions"]
        ]
        self.assertEqual(ordered[:3], [180001, 2, 1])
        created = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": [{"id": 1, "marks": 2}, {"id": 180001, "marks": 6}],
            },
        )
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        draft = created.get_json()
        self.assertEqual([item["id"] for item in draft["questions"]], [1, 180001])
        self.assertEqual([item["marks"] for item in draft["questions"]], [2, 6])
        self.assertEqual(draft["questions"][1]["options"], ["One", "Two"])
        self.assertNotIn("secret-answer", created.get_data(as_text=True))
        wrong = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "IV",
                "subject": "MATH",
                "question_ids": [180001],
            },
        )
        self.assertEqual(wrong.status_code, 400)
        self.assertIn("do not belong", wrong.get_json()["error"])

    def test_duplicate_and_malformed_records_are_rejected(self) -> None:
        token = self.teacher()
        before = {int(row["id"]) for row in self.app.config["EDUNEXA_PAPER"].question_snapshot()}
        cases = (
            ([{"id": 180010, "board": 1, "class": "III", "subject": "MATH", "stem": "A"}, {"id": 180010, "board": 1, "class": "III", "subject": "MATH", "stem": "B"}], "duplicated"),
            ([{"id": 0, "board": 1, "class": "III", "subject": "MATH", "stem": "A"}], "not valid"),
            ([{"id": True, "board": 1, "class": "III", "subject": "MATH", "stem": "A"}], "not valid"),
            (["not-a-record"], "not valid"),
            ([{"id": 180011, "board": 2, "class": "III", "subject": "MATH", "stem": "A"}], "not confirmed"),
            ([{"id": 180012, "board": 1, "class": "III", "subject": "MATH"}], "question text is missing"),
            ([{"id": 180013, "board": 1, "class": "III", "subject": "MATH", "stem": "A", "chapter": "1"}], "chapter is not a confirmed field"),
            ([{"id": 180014, "board": 1, "class": "III", "subject": "MATH", "stem": "A", "image_path": r"..\outside.png"}], "asset path is not valid"),
            ([{"id": 180015, "board": 1, "class": "III", "subject": "MATH", "stem": "A", "asset_name": "sheet.gif"}], "asset format is not supported"),
            ([{"id": 1, "board": 1, "class": "III", "subject": "MATH", "stem": "Replacement"}], "duplicated"),
        )
        for records, expected in cases:
            response = self.client.post(
                "/api/paper/questions/import",
                json={"csrf_token": token, "evidence": "synthetic-export", "records": records},
            )
            self.assertEqual(response.status_code, 400, response.get_data(as_text=True))
            self.assertIn(expected, response.get_json()["error"])
        after = {int(row["id"]) for row in self.app.config["EDUNEXA_PAPER"].question_snapshot()}
        self.assertEqual(before, after)
        self.assertEqual(self.app.config["EDUNEXA_PAPER"].bank.get(1)["stem"], "Synthetic merit two")
        with self.assertRaises(ValidationError):
            adapt_records([], "synthetic-export")
        self.assertEqual(live_source_block()["status"], "BLOCKED")
        tree = ast.parse((PLATFORM / "question_bank_adapter.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        self.assertTrue(imported.isdisjoint({"sqlite3", "gspread", "requests"}))

    def test_missing_optional_fields_and_filters(self) -> None:
        token = self.teacher()
        response = self.client.post(
            "/api/paper/questions/import",
            json={
                "csrf_token": token,
                "evidence": "synthetic-export",
                "records": [
                    {
                        "id": 180020,
                        "board_id": 1,
                        "class_level": "IV",
                        "subject": "MATH",
                        "stem": "Class four import",
                    }
                ],
            },
        )
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        row = response.get_json()["imported"][0]
        self.assertIsNone(row["bank_marks"])
        self.assertIsNone(row["merit"])
        self.assertEqual(row["difficulty"], "UNKNOWN")
        self.assertEqual(row["chapter"], "UNKNOWN")
        self.assertEqual(row["question_type"], "")
        self.assertFalse(row["image"])
        unknown = self.client.get("/api/paper/questions?board=1&class=III&subject=MATH&difficulty=UNKNOWN")
        self.assertIn(1, [item["id"] for item in unknown.get_json()["questions"]])
        self.assertNotIn(180020, [item["id"] for item in unknown.get_json()["questions"]])
        same_class = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "IV",
                "subject": "MATH",
                "question_ids": [{"id": 180020, "marks": 3}],
            },
        )
        self.assertEqual(same_class.status_code, 200, same_class.get_data(as_text=True))
        self.assertEqual(same_class.get_json()["questions"][0]["marks"], 3)
        chapter = self.client.get("/api/paper/questions?board=1&class=IV&subject=MATH&chapter=1")
        self.assertEqual(chapter.status_code, 400)
        self.assertEqual(chapter.get_json()["error"], "chapter is not a confirmed field")

    def test_image_manifest_checks_only_named_files(self) -> None:
        Image.new("RGB", (12, 8), "white").save(self.assets / "sheet.png")
        Image.new("RGB", (4, 4), "white").save(self.assets / "orphan.png")
        (self.assets / "corrupt.png").write_bytes(b"not-an-image")
        token = self.teacher()
        imported = self.client.post(
            "/api/paper/questions/import",
            json={
                "csrf_token": token,
                "evidence": "synthetic-export",
                "records": [
                    {
                        "id": 180030,
                        "board": 1,
                        "class": "III",
                        "subject": "MATH",
                        "type": "image",
                        "stem": "Picture stem",
                        "marks": 2,
                        "image_path": "sheet.png",
                    },
                    {
                        "id": 180031,
                        "board": 1,
                        "class": "III",
                        "subject": "MATH",
                        "type": "image",
                        "stem": "Missing picture",
                        "asset_name": "missing-sheet.png",
                    },
                    {
                        "id": 180032,
                        "board": 1,
                        "class": "III",
                        "subject": "MATH",
                        "stem": "Corrupt picture",
                        "asset_name": "corrupt.png",
                    },
                ],
            },
        )
        self.assertEqual(imported.status_code, 200, imported.get_data(as_text=True))
        manifest = self.client.get("/api/paper/questions/image-manifest?asset_root_id=synthetic-assets")
        self.assertEqual(manifest.status_code, 200, manifest.get_data(as_text=True))
        body = manifest.get_json()
        self.assertEqual(body["live_mapping"]["status"], "BLOCKED")
        self.assertEqual(body["asset_root_id"], "synthetic-assets")
        self.assertIn("T", body["verified_at"])
        encoded = json.dumps(body)
        self.assertNotIn("orphan.png", encoded)
        self.assertNotIn("Picture stem", encoded)
        self.assertNotIn("secret-answer", encoded)
        rows = {item["question_id"]: item for item in body["rows"]}
        self.assertEqual(rows[1]["mapping_status"], "NOT_REQUIRED")
        self.assertEqual(rows[1]["existence"], "not_applicable")
        self.assertEqual(rows[180030]["mapping_status"], "VERIFIED")
        self.assertEqual(rows[180030]["stored_path"], "sheet.png")
        self.assertEqual(rows[180030]["normalized_relative"], "sheet.png")
        self.assertEqual(rows[180030]["existence"], "present")
        self.assertEqual(rows[180030]["validation_status"], "valid")
        self.assertEqual(rows[180030]["evidence"], "configured-asset-root")
        self.assertEqual(rows[180031]["mapping_status"], "MISSING")
        self.assertEqual(rows[180031]["existence"], "absent")
        self.assertEqual(rows[180032]["mapping_status"], "INVALID")
        self.assertEqual(rows[180032]["existence"], "present")
        self.assertEqual(rows[180032]["validation_status"], "invalid")
        refused = self.client.get("/api/paper/questions/image-manifest?asset_root_id=../images")
        self.assertEqual(refused.status_code, 400)
        direct = build_image_mapping_manifest(
            [
                {"id": 180040, "asset_name": "../outside.png", "source_evidence": "synthetic-export"},
                {"id": 180041, "asset_name": "sheet.gif"},
                {"id": 180042, "question_type": "image"},
                {"id": 180043, "asset_name": "sheet.png"},
            ],
            asset_root=None,
            asset_root_id="synthetic-assets",
            verified_at="2026-11-10T05:00:00+00:00",
        )
        direct_rows = {item["question_id"]: item for item in direct["rows"]}
        self.assertEqual(direct_rows[180040]["mapping_status"], "INVALID")
        self.assertEqual(direct_rows[180040]["evidence"], "path-rejected")
        self.assertEqual(direct_rows[180041]["mapping_status"], "INVALID")
        self.assertEqual(direct_rows[180042]["mapping_status"], "UNRESOLVED")
        self.assertEqual(direct_rows[180043]["mapping_status"], "UNRESOLVED")
        self.assertEqual(direct_rows[180043]["evidence"], "root-not-configured")
        self.assertEqual(direct["verified_at"], "2026-11-10T05:00:00+00:00")

    def test_imported_questions_generate_and_stay_with_the_owner(self) -> None:
        Image.new("RGB", (16, 8), "white").save(self.assets / "sheet.png")
        token = self.teacher()
        self.client.post(
            "/api/paper-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "North Synthetic"},
        )
        imported = self.client.post(
            "/api/paper/questions/import",
            json={
                "csrf_token": token,
                "evidence": "synthetic-export",
                "records": [
                    {
                        "id": 180050,
                        "board": 1,
                        "class_level": "III",
                        "subject": "MATH",
                        "stem": "Text only import",
                        "marks": 4,
                        "options": ["Alpha", "Beta"],
                        "answer_key": "secret-answer",
                    },
                    {
                        "id": 180051,
                        "board": 1,
                        "class_level": "III",
                        "subject": "MATH",
                        "question_type": "image",
                        "stem": "Image import",
                        "marks": 1,
                        "asset_name": "sheet.png",
                    },
                ],
            },
        )
        self.assertEqual(imported.status_code, 200, imported.get_data(as_text=True))
        created = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": [{"id": 180050, "marks": 6}, {"id": 180051, "marks": 2}],
            },
        )
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        draft = created.get_json()
        self.assertEqual([item["marks"] for item in draft["questions"]], [6, 2])
        ready = self.client.post(
            f"/api/paper/drafts/{draft['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026", "student_quantity": 5},
        )
        self.assertEqual(ready.status_code, 200, ready.get_data(as_text=True))
        body = ready.get_json()
        docx_path = self.output / body["document"]
        pdf_path = self.output / body["pdf"]
        document = Document(str(docx_path))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        for table in document.tables:
            for row in table.rows:
                text += "\n" + " | ".join(cell.text for cell in row.cells)
        pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(str(pdf_path)).pages)
        self.assertLess(text.index("Text only import"), text.index("Image import"))
        self.assertIn("[6]", text)
        self.assertIn("[2]", text)
        self.assertNotIn("[4]", text)
        self.assertNotIn("[1]", text)
        self.assertIn("A) Alpha", text)
        self.assertNotIn("secret-answer", text)
        self.assertIn("Text only import", pdf_text)
        self.assertIn("[6]", pdf_text)
        self.assertGreaterEqual(len(document.inline_shapes), 1)
        stored = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(set(stored["rows"][0]), set(REGISTER_FIELDS))
        self.assertEqual(stored["rows"][0]["paper_code"], f"SYN-DRAFT-{draft['id']}")
        self.assertEqual(stored["rows"][0]["school_name"], "North Synthetic")
        self.assertEqual(stored["rows"][0]["student_quantity"], 5)
        manifest = json.loads((self.output / "paper-output-manifest.json").read_text(encoding="utf-8"))
        current = manifest["current"][f"SYN-DRAFT-{draft['id']}"]
        self.assertEqual(current["docx_sha256"], hashlib.sha256(docx_path.read_bytes()).hexdigest())
        self.assertEqual(current["pdf_sha256"], hashlib.sha256(pdf_path.read_bytes()).hexdigest())
        self.assertEqual(current["status"], "completed")
        self.assertNotIn("student_name", json.dumps(manifest))
        self.assertNotIn("secret-answer", json.dumps(manifest))
        download = self.client.get(f"/download/{body['document']}")
        self.assertEqual(download.status_code, 200)
        download.close()
        other = self.app.test_client()
        other_token = self.teacher(other)
        visible = other.get("/api/paper/questions?board=1&class=III&subject=MATH&topic=")
        self.assertIn(180050, [item["id"] for item in visible.get_json()["questions"]])
        self.assertEqual(other.get(f"/download/{body['pdf']}").status_code, 404)
        self.assertEqual(
            other.post(
                "/api/paper/questions/import",
                json={"csrf_token": other_token, "evidence": "synthetic-export", "records": []},
            ).status_code,
            400,
        )
        self.client.post("/logout")
        self.assertEqual(self.client.get(f"/download/{body['document']}").status_code, 401)
        accounts = self.app.config["EDUNEXA_ACCOUNTS"]
        accounts.create_school("North School", "Hisar", "SCH01", "school-pass")
        accounts.allow_entry_for_synthetic_test("SCH01")
        school_csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        entered = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_csrf, "school_code": "SCH02", "password": "school-pass"},
        )
        self.assertEqual(entered.status_code, 401)
        entered_ok = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_csrf, "school_code": "SCH01", "password": "school-pass"},
        )
        self.assertEqual(entered_ok.status_code, 200)
        blocked = self.client.post(
            "/api/paper/questions/import",
            json={
                "csrf_token": school_csrf,
                "evidence": "synthetic-export",
                "school_code": "SCH01",
                "records": [{"id": 180060, "board": 1, "class": "III", "subject": "MATH", "stem": "School import"}],
            },
        )
        self.assertEqual(blocked.status_code, 401)
        self.assertEqual(self.client.get("/api/paper/questions/image-manifest?asset_root_id=synthetic-assets").status_code, 401)
        self.assertEqual(self.client.get(f"/download/{body['pdf']}").status_code, 401)
        self.assertIsNone(self.app.config["EDUNEXA_PAPER"].bank.get(180060))

    def test_anonymous_import_is_refused(self) -> None:
        response = self.client.post(
            "/api/paper/questions/import",
            json={"evidence": "synthetic-export", "records": [{"id": 180070, "board": 1, "class": "III", "subject": "MATH", "stem": "Hidden"}]},
        )
        self.assertEqual(response.status_code, 401)
        self.assertIsNone(self.app.config["EDUNEXA_PAPER"].bank.get(180070))
