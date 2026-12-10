# -*- coding: utf-8 -*-
"""Synthetic paper PDF and download tests. No live workbook or image library is opened."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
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
from EDUNEXA_PLATFORM.paper import direct_download_name  # noqa: E402
from EDUNEXA_PLATFORM.paper_pdf import _readable, fitted_size  # noqa: E402
from EDUNEXA_PLATFORM.paper_validator import PaperValidationError  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class PaperPdfTests(unittest.TestCase):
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

    def teacher(self, client=None) -> str:
        active = self.client if client is None else client
        self.assertEqual(active.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        return active.get("/api/home").get_json()["csrf_token"]

    def test_pdf_matches_the_draft_and_download_stays_with_the_teacher(self) -> None:
        width, height = fitted_size(80, 40)
        self.assertAlmostEqual(width / height, 2.0, places=2)
        bank = self.app.config["EDUNEXA_PAPER"].bank
        for number in range(100200, 100220):
            bank.add_synthetic(
                {
                    "id": number,
                    "board_id": 1,
                    "class_level": "III",
                    "subject": "MATH",
                    "stem": ("Synthetic line " + str(number) + " ") * 40,
                    "merit": 1,
                }
            )
        Image.new("RGB", (80, 40), "white").save(self.assets / "sheet.png")
        bank.add_synthetic(
            {
                "id": 100240,
                "board_id": 1,
                "class_level": "LKG",
                "subject": "MATH",
                "stem": "Worksheet line",
                "merit": 1,
                "asset_name": "sheet.png",
            }
        )
        token = self.teacher()
        created = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": [{"id": 2, "marks": 5}, {"id": 1, "marks": 2}],
            },
        )
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        generated = self.client.post(
            f"/api/paper/drafts/{created.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(generated.status_code, 200, generated.get_data(as_text=True))
        body = generated.get_json()
        self.assertTrue(str(body["document"]).endswith(".docx"))
        self.assertTrue(str(body["pdf"]).endswith(".pdf"))
        self.assertNotIn("examination", generated.get_data(as_text=True).lower())
        pdf_path = self.output / body["pdf"]
        docx_path = self.output / body["document"]
        self.assertTrue(pdf_path.is_file())
        self.assertTrue(docx_path.is_file())
        reader = PdfReader(str(pdf_path))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        self.assertIn("SCH01", text)
        self.assertIn("III(MATH)", text)
        self.assertIn("Total Marks: 7", text)
        self.assertIn("1 Hour", text)
        self.assertLess(text.index("Q1."), text.index("Q2."))
        self.assertLess(text.index("Synthetic merit five"), text.index("Synthetic merit two"))
        self.assertIn("[5]", text)
        self.assertIn("[2]", text)
        self.assertEqual(body["outputs"][1]["kind"], "pdf")
        self.assertEqual(len(body["outputs"][1]["sha256"]), 64)
        self.assertNotIn("Synthetic merit", str(body["outputs"]))
        long_token = token
        long_draft = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": long_token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": list(range(100200, 100220)),
            },
        )
        long_pdf = self.client.post(
            f"/api/paper/drafts/{long_draft.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(long_pdf.status_code, 200, long_pdf.get_data(as_text=True))
        self.assertGreaterEqual(len(PdfReader(str(self.output / long_pdf.get_json()["pdf"])).pages), 2)
        pictured = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "LKG",
                "subject": "MATH",
                "question_ids": [100240],
            },
        )
        pictured_body = self.client.post(
            f"/api/paper/drafts/{pictured.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(pictured_body.status_code, 200, pictured_body.get_data(as_text=True))
        source = (self.assets / "sheet.png").read_bytes()
        picture_pdf = PdfReader(str(self.output / pictured_body.get_json()["pdf"]))
        self.assertIn("/XObject", picture_pdf.pages[0]["/Resources"].keys())
        self.assertEqual((self.assets / "sheet.png").read_bytes(), source)
        downloaded = self.client.get(f"/download/{body['pdf']}")
        self.assertEqual(downloaded.status_code, 200)
        self.assertTrue(downloaded.data.startswith(b"%PDF"))
        downloaded.close()
        docx_download = self.client.get(f"/download/{body['document']}")
        self.assertEqual(docx_download.status_code, 200)
        docx_download.close()
        stray = self.output / "stray.docx"
        stray.write_bytes(b"PK")
        self.assertEqual(self.client.get("/download/stray.docx").status_code, 404)
        self.assertEqual(stray.read_bytes(), b"PK")
        self.assertFalse(direct_download_name("../outside.pdf"))
        self.assertEqual(self.client.get("/download/C:outside.pdf").status_code, 400)
        self.assertEqual(self.client.get("/download/notes.txt").status_code, 400)
        other = self.app.test_client()
        other_token = self.teacher(other)
        self.assertTrue(other_token)
        self.assertEqual(other.get(f"/download/{body['pdf']}").status_code, 404)
        school = self.app.test_client()
        self.client.post(
            "/api/schools",
            json={
                "csrf_token": token,
                "school_name": "North Synthetic",
                "city": "Trial",
                "school_code": "SCH01",
                "password": "school-pass-1",
            },
        )
        self.app.config["EDUNEXA_ACCOUNTS"].allow_entry_for_synthetic_test("SCH01")
        signed = school.post(
            "/api/school-login",
            json={
                "csrf_token": school.get("/api/school-login").get_json()["csrf_token"],
                "school_code": "SCH01",
                "password": "school-pass-1",
            },
        )
        self.assertEqual(signed.status_code, 200, signed.get_data(as_text=True))
        self.assertEqual(school.get(f"/download/{body['pdf']}").status_code, 401)

    def test_failures_keep_completed_files_and_reject_a_bad_pdf(self) -> None:
        token = self.teacher()
        created = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": [1],
            },
        )
        self.app.config["EDUNEXA_PAPER"].fail_pdf = True
        failed = self.client.post(
            f"/api/paper/drafts/{created.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(failed.status_code, 409)
        docx_files = list(self.output.glob("*.docx"))
        self.assertEqual(len(docx_files), 1)
        self.assertEqual(list(self.output.glob("*.pdf")), [])
        self.assertEqual(self.client.get(f"/download/{docx_files[0].name}").status_code, 404)
        self.app.config["EDUNEXA_PAPER_REGISTER"].fail_next = True
        second = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": [2],
            },
        )
        registered = self.client.post(
            f"/api/paper/drafts/{second.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(registered.status_code, 500)
        saved = registered.get_json()
        self.assertTrue((self.output / saved["file"]).is_file())
        self.assertTrue((self.output / saved["pdf"]).is_file())
        self.assertFalse((self.output / "paper-register.json").exists())
        self.assertEqual(self.client.get(f"/download/{saved['pdf']}").status_code, 404)
        withheld = self.client.get(f"/api/paper/drafts/{second.get_json()['id']}")
        self.assertEqual(withheld.get_json()["review_status"], "draft")
        self.assertIsNone(withheld.get_json()["document"])
        self.app.config["EDUNEXA_PAPER"].bank.add_synthetic(
            {
                "id": 100241,
                "board_id": 1,
                "class_level": "LKG",
                "subject": "MATH",
                "stem": "Missing worksheet",
                "merit": 1,
                "asset_name": "missing.png",
            }
        )
        missing = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "LKG",
                "subject": "MATH",
                "question_ids": [100241],
            },
        )
        pdf_count = len(list(self.output.glob("*.pdf")))
        refused = self.client.post(
            f"/api/paper/drafts/{missing.get_json()['id']}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(len(list(self.output.glob("*.pdf"))), pdf_count)
        invalid = self.output / "invalid.pdf"
        invalid.write_bytes(b"%PDF-1.4\nbroken")
        with self.assertRaises(PaperValidationError):
            _readable(invalid)
        self.assertTrue(invalid.is_file())
