# -*- coding: utf-8 -*-
"""P7.3 correction checks. Synthetic files only. No live workbook or image library is opened."""
from __future__ import annotations

import ast
import json
import sys
import tempfile
import unittest
import zipfile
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
from EDUNEXA_PLATFORM.paper import direct_download_name  # noqa: E402
from EDUNEXA_PLATFORM.paper_image_map import build_image_manifest  # noqa: E402
from EDUNEXA_PLATFORM.paper_pdf import PAGE_MARGIN, PAGE_SIZE  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class PaperCorrectionTests(unittest.TestCase):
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
        self.assertEqual(list(self.root.rglob("*.previous")), [])
        self.assertFalse((self.output / "composite_images.pending").exists())

    def teacher(self, client=None) -> str:
        active = self.client if client is None else client
        self.assertEqual(active.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        return active.get("/api/home").get_json()["csrf_token"]

    def add(self, question_id: int, class_level: str, **extra: object) -> None:
        row = {
            "id": question_id,
            "board_id": 1,
            "class_level": class_level,
            "subject": "MATH",
            "stem": extra.pop("stem", f"Synthetic stem {question_id}"),
            "merit": 1,
        }
        row.update(extra)
        self.app.config["EDUNEXA_PAPER"].bank.add_synthetic(row)

    def draft(self, token: str, question_ids: list[object], school: str = "SCH01", class_level: str = "III"):
        created = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": school,
                "board": "1",
                "class_level": class_level,
                "subject": "MATH",
                "question_ids": question_ids,
            },
        )
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        return created.get_json()

    def generate(self, token: str, draft_id: int, **extra: object):
        payload = {"csrf_token": token}
        payload.update(extra)
        return self.client.post(f"/api/paper/drafts/{draft_id}/generate", json=payload)

    def test_pdf_matches_the_documented_heading_without_a_contact_line(self) -> None:
        token = self.teacher()
        self.client.post(
            "/api/paper-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "North Synthetic"},
        )
        created = self.draft(token, [{"id": 2, "marks": 5}, {"id": 1, "marks": 2}])
        ready = self.generate(token, int(created["id"]), paper_date="10-11-2026", student_quantity=4)
        self.assertEqual(ready.status_code, 200, ready.get_data(as_text=True))
        body = ready.get_json()
        document = Document(self.output / body["document"])
        section = document.sections[0]
        self.assertEqual(round(section.page_width.pt), PAGE_SIZE[0])
        self.assertEqual(round(section.left_margin.pt), PAGE_MARGIN)
        with zipfile.ZipFile(self.output / body["document"]) as archive:
            xml = archive.read("word/document.xml")
        self.assertIn(b"pgBorders", xml)
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        for table in document.tables:
            for row in table.rows:
                text += "\n" + " | ".join(cell.text for cell in row.cells)
        self.assertIn("North Synthetic", text)
        self.assertIn("SCH01", text)
        self.assertIn("Time: 1 Hour", text)
        self.assertIn("III(MATH)", text)
        self.assertIn("Total Marks: 7", text)
        self.assertLess(text.index("Q1."), text.index("Q2."))
        self.assertIn("[5]", text)
        self.assertNotIn("8059", text)
        self.assertNotIn("examination", text.lower())
        reader = PdfReader(str(self.output / body["pdf"]))
        pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
        box = reader.pages[0].mediabox
        self.assertEqual((float(box.width), float(box.height)), PAGE_SIZE)
        self.assertIn("North Synthetic", pdf_text)
        self.assertIn("Time: 1 Hour", pdf_text)
        self.assertIn("Page 1 of 1", pdf_text)
        self.assertNotIn("8059", pdf_text)
        self.assertTrue(all((page.extract_text() or "").strip() for page in reader.pages))

    def test_image_manifest_checks_synthetic_files_and_blocks_live_links(self) -> None:
        Image.new("RGB", (40, 20), "white").save(self.assets / "sheet.png")
        (self.assets / "corrupt.png").write_bytes(b"not-an-image")
        report = build_image_manifest(
            [
                {"id": 100400, "asset_name": "sheet.png"},
                {"id": 100401, "asset_name": "missing.png"},
                {"id": 100402, "asset_name": "corrupt.png"},
                {"id": 100403, "asset_name": "../outside.png"},
                {"id": 100404, "asset_name": "sheet.gif"},
                {"id": 100405},
            ],
            str(self.assets),
        )
        self.assertEqual(report["live_integration"]["status"], "BLOCKED")
        by_id = {row["question_id"]: row for row in report["rows"]}
        self.assertEqual(by_id[100400]["status"], "resolved")
        self.assertEqual(by_id[100400]["resolved_relative"], "sheet.png")
        self.assertTrue(by_id[100400]["exists"])
        self.assertTrue(by_id[100400]["valid"])
        self.assertEqual(by_id[100401]["status"], "missing")
        self.assertFalse(by_id[100401]["exists"])
        self.assertEqual(by_id[100402]["status"], "invalid")
        self.assertEqual(by_id[100403]["status"], "outside_root")
        self.assertEqual(by_id[100404]["status"], "unsupported")
        self.assertEqual(by_id[100405]["status"], "not_declared")
        source = (PLATFORM / "paper_image_map.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertTrue(imported.isdisjoint({"requests", "sqlite3", "gspread"}))

    def test_manifest_history_and_download_integrity(self) -> None:
        Image.new("RGB", (30, 30), "white").save(self.assets / "sheet.png")
        self.add(100410, "LKG", stem="Worksheet line", asset_name="sheet.png")
        token = self.teacher()
        created = self.draft(token, [{"id": 1, "marks": 2}])
        ready = self.generate(token, int(created["id"]), paper_date="10-11-2026", student_quantity=3)
        self.assertEqual(ready.status_code, 200, ready.get_data(as_text=True))
        body = ready.get_json()
        stored = json.loads((self.output / "paper-output-manifest.json").read_text(encoding="utf-8"))
        current = stored["current"][body["register"]["paper_code"]]
        self.assertEqual(current["generation_id"], f"{body['register']['paper_code']}#1")
        self.assertEqual(current["docx_name"], body["document"])
        self.assertEqual(current["pdf_name"], body["pdf"])
        self.assertEqual(current["status"], "completed")
        self.assertEqual(current["registration_status"], "recorded")
        self.assertEqual(current["school_code"], "SCH01")
        self.assertNotIn("student_name", json.dumps(stored))
        self.assertNotIn(body["questions"][0]["stem"], json.dumps(stored))
        register = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(set(register["rows"][0]), {
            "paper_date", "paper_code", "school_code", "school_name", "class_level", "subject", "student_quantity",
        })
        downloaded = self.client.get(f"/download/{body['pdf']}")
        self.assertEqual(downloaded.status_code, 200)
        self.assertTrue(downloaded.data.startswith(b"%PDF"))
        downloaded.close()
        other = self.app.test_client()
        self.assertTrue(self.teacher(other))
        self.assertEqual(other.get(f"/download/{body['pdf']}").status_code, 404)
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get(f"/download/{body['pdf']}").status_code, 401)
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
        self.assertFalse(direct_download_name("../outside.pdf"))
        self.assertEqual(self.client.get("/download/notes.txt").status_code, 400)
        stray = self.output / "stray.pdf"
        stray.write_bytes(b"%PDF")
        self.assertEqual(self.client.get("/download/stray.pdf").status_code, 404)
        pdf_path = self.output / body["pdf"]
        original = pdf_path.read_bytes()
        pdf_path.write_bytes(b"%PDF-1.4\nchanged")
        self.assertEqual(self.client.get(f"/download/{body['pdf']}").status_code, 404)
        self.assertEqual(pdf_path.read_bytes(), b"%PDF-1.4\nchanged")
        pdf_path.write_bytes(original)
        restored = self.client.get(f"/download/{body['pdf']}")
        self.assertEqual(restored.status_code, 200)
        restored.close()
        pdf_path.unlink()
        self.assertEqual(self.client.get(f"/download/{body['pdf']}").status_code, 404)
        again = self.generate(token, int(created["id"]))
        self.assertEqual(again.status_code, 200, again.get_data(as_text=True))
        updated = json.loads((self.output / "paper-output-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(updated["current"]), 1)
        self.assertEqual(updated["current"][body["register"]["paper_code"]]["generation_id"], f"{body['register']['paper_code']}#2")
        self.assertEqual(updated["history"][0]["status"], "superseded")
        self.assertEqual(len(json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))["rows"]), 1)
        pictured = self.draft(token, [100410], class_level="LKG")
        pictured_ready = self.generate(token, int(pictured["id"]), paper_date="10-11-2026")
        self.assertEqual(pictured_ready.status_code, 200, pictured_ready.get_data(as_text=True))
        composite = next((self.output / "composite_images").rglob("*.png"))
        before = composite.read_bytes()
        self.app.config["EDUNEXA_PAPER"].fail_pdf = True
        interrupted = self.generate(token, int(pictured["id"]), paper_date="11-11-2026")
        self.assertEqual(interrupted.status_code, 409)
        self.assertEqual(composite.read_bytes(), before)
        kept = self.client.get(f"/download/{pictured_ready.get_json()['pdf']}")
        self.assertEqual(kept.status_code, 200)
        kept.close()

    def test_register_manifest_and_image_failures_stay_unpublished(self) -> None:
        token = self.teacher()
        created = self.draft(token, [1])
        self.app.config["EDUNEXA_PAPER_REGISTER"].fail_next = True
        failed = self.generate(token, int(created["id"]), paper_date="10-11-2026")
        self.assertEqual(failed.status_code, 500)
        self.assertIn("PAPER REGISTER could not be updated", failed.get_json()["error"])
        self.assertTrue((self.output / failed.get_json()["file"]).is_file())
        self.assertFalse((self.output / "paper-output-manifest.json").exists())
        self.assertEqual(self.client.get(f"/download/{failed.get_json()['pdf']}").status_code, 404)
        self.app.config["EDUNEXA_PAPER_MANIFEST"].fail_next = True
        manifest_failed = self.generate(token, int(created["id"]), paper_date="10-11-2026")
        self.assertEqual(manifest_failed.status_code, 500)
        self.assertIn("output manifest could not be updated", manifest_failed.get_json()["error"])
        self.assertTrue((self.output / manifest_failed.get_json()["pdf"]).is_file())
        self.assertFalse((self.output / "paper-output-manifest.json").exists())
        self.assertEqual(self.client.get(f"/api/paper/drafts/{created['id']}").get_json()["review_status"], "draft")
        self.assertEqual(self.client.get(f"/download/{manifest_failed.get_json()['file']}").status_code, 404)
        foreign = self.output / f"synthetic-draft-{int(created['id']) + 1}.docx"
        blocked = self.draft(token, [2])
        planted = self.output / f"synthetic-draft-{blocked['id']}.docx"
        planted.write_bytes(b"PK-foreign")
        refused = self.generate(token, int(blocked["id"]), paper_date="10-11-2026")
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(planted.read_bytes(), b"PK-foreign")
        self.assertFalse(foreign.exists() and foreign.read_bytes() != b"PK-foreign")
        self.add(100420, "LKG", stem="Missing worksheet", asset_name="missing.png")
        missing = self.draft(token, [100420], class_level="LKG")
        self.assertEqual(self.generate(token, int(missing["id"]), paper_date="10-11-2026").status_code, 409)
        Image.new("RGB", (8, 8), "white").save(self.assets / "corrupt.png")
        (self.assets / "corrupt.png").write_bytes(b"not-an-image")
        self.add(100421, "LKG", stem="Corrupt worksheet", asset_name="corrupt.png")
        corrupt = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "LKG",
                "subject": "MATH",
                "question_ids": [100421],
            },
        )
        self.assertEqual(corrupt.status_code, 400)
