# -*- coding: utf-8 -*-
"""Synthetic paper-register and download tests. No live workbook is opened."""
from __future__ import annotations

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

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
from EDUNEXA_PLATFORM.paper_register import PaperRegister  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class PaperRegisterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.root = Path(tempfile.mkdtemp())
        self.output = self.root / "paper_out"
        self.output.mkdir()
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
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        current = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.assertEqual(current, self._marker_snapshot)
        register_dir = self.root / "06_CONFIG" / "SCHOOL_MASTER"
        workbooks = [path for path in self.root.rglob("*.xlsx") if register_dir not in path.parents]
        self.assertEqual(workbooks, [])
        self.assertEqual(list(self.root.rglob("*.partial")), [])

    def teacher(self) -> str:
        self.assertEqual(self.client.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        token = self.client.get("/api/home").get_json()["csrf_token"]
        self.assertTrue(token)
        return token

    def draft(self, token: str) -> int:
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
        self.assertEqual(created.status_code, 200, created.get_data(as_text=True))
        return int(created.get_json()["id"])

    def test_generation_writes_one_register_row_and_download_stays_inside_output(self) -> None:
        anonymous = self.client.get("/download/synthetic-draft-1.docx")
        self.assertEqual(anonymous.status_code, 401)
        token = self.teacher()
        self.client.post(
            "/api/paper-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "North Synthetic"},
        )
        draft_id = self.draft(token)
        invalid = self.client.post(
            f"/api/paper/drafts/{draft_id}/generate",
            json={"csrf_token": token, "paper_date": "2026/11/10"},
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(list(self.output.glob("*.docx")), [])
        ready = self.client.post(
            f"/api/paper/drafts/{draft_id}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026", "student_quantity": 12},
        )
        self.assertEqual(ready.status_code, 200, ready.get_data(as_text=True))
        body = ready.get_json()
        self.assertEqual(body["register"]["status"], "recorded")
        self.assertEqual(body["register"]["paper_code"], f"SYN-DRAFT-{draft_id}")
        stored = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(len(stored["rows"]), 1)
        self.assertEqual(stored["rows"][0]["school_name"], "North Synthetic")
        self.assertEqual(stored["rows"][0]["student_quantity"], 12)
        self.assertEqual(stored["events"][0]["status"], "generated")
        self.assertNotIn("http", json.dumps(stored))
        again = self.client.post(
            f"/api/paper/drafts/{draft_id}/generate",
            json={"csrf_token": token, "paper_date": "11-11-2026"},
        )
        self.assertEqual(again.status_code, 200, again.get_data(as_text=True))
        updated = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(len(updated["rows"]), 1)
        self.assertEqual(updated["rows"][0]["paper_date"], "11-11-2026")
        self.assertEqual(updated["rows"][0]["student_quantity"], 12)
        filename = str(body["document"])
        downloaded = self.client.get(f"/download/{filename}")
        self.assertEqual(downloaded.status_code, 200)
        self.assertTrue(downloaded.data.startswith(b"PK"))
        downloaded.close()
        self.assertFalse(direct_download_name("../outside.docx"))
        self.assertFalse(direct_download_name("nested/file.docx"))
        self.assertFalse(direct_download_name(".."))
        self.assertTrue(direct_download_name(filename))
        self.assertEqual(self.client.get("/download/C:outside.docx").status_code, 400)
        self.assertEqual(self.client.get("/download/missing.docx").status_code, 404)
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
        school_token = school.get("/api/school-login").get_json()["csrf_token"]
        signed = school.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(signed.status_code, 200, signed.get_data(as_text=True))
        self.assertEqual(school.get(f"/download/{filename}").status_code, 401)

    def test_register_failure_keeps_the_document(self) -> None:
        token = self.teacher()
        draft_id = self.draft(token)
        self.app.config["EDUNEXA_PAPER_REGISTER"].fail_next = True
        failed = self.client.post(
            f"/api/paper/drafts/{draft_id}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(failed.status_code, 500)
        message = failed.get_json()
        self.assertIn("PAPER REGISTER could not be updated", message["error"])
        self.assertTrue((self.output / message["file"]).is_file())
        self.assertFalse((self.output / "paper-register.json").exists())
        self.assertNotIn(str(self.output), failed.get_data(as_text=True))

    def test_store_preserves_blank_updates_and_rejects_a_name_conflict(self) -> None:
        register = PaperRegister()
        register.record(
            self.output,
            paper_code="SYN-1",
            school_code="SCH01",
            school_name="North Synthetic",
            class_level="III",
            subject="MATH",
            paper_date="10-11-2026",
            student_quantity=4,
            status="generated",
        )
        register.record(
            self.output,
            paper_code="SYN-1",
            school_code="SCH01",
            school_name="North Synthetic",
            class_level="III",
            subject="MATH",
            paper_date=None,
            student_quantity=None,
            status="generated",
        )
        stored = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(stored["rows"][0]["paper_date"], "10-11-2026")
        self.assertEqual(stored["rows"][0]["student_quantity"], 4)
        self.assertEqual(len(stored["events"]), 2)
        token = self.teacher()
        self.client.post(
            "/api/paper-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "Paper Name"},
        )
        self.client.post(
            "/api/records-domain/schools",
            json={"csrf_token": token, "school_code": "SCH01", "school_name": "Records Name"},
        )
        draft_id = self.draft(token)
        conflict = self.client.post(
            f"/api/paper/drafts/{draft_id}/generate",
            json={"csrf_token": token, "paper_date": "10-11-2026"},
        )
        self.assertEqual(conflict.status_code, 500)
        self.assertTrue((self.output / conflict.get_json()["file"]).is_file())
        after = json.loads((self.output / "paper-register.json").read_text(encoding="utf-8"))
        self.assertEqual(len(after["rows"]), 1)
        self.assertEqual(after["rows"][0]["paper_code"], "SYN-1")

    def test_register_module_has_no_network_client(self) -> None:
        source = (PLATFORM / "paper_register.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertTrue(imported.isdisjoint({"requests", "sqlite3", "gspread"}))
        self.assertNotIn("http", source)
