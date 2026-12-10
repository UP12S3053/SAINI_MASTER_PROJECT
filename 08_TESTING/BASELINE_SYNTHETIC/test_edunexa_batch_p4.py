# -*- coding: utf-8 -*-
"""Synthetic subject-wizard tests. No live catalog or workbook is opened."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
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
from EDUNEXA_PLATFORM.contracts import ALLOWED_CLASSES, ALLOWED_SUBJECTS  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class SubjectWizardTests(unittest.TestCase):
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
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        current = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.assertEqual(current, self._marker_snapshot)
        register_dir = self.root / "06_CONFIG" / "SCHOOL_MASTER"
        workbooks = [path for path in self.root.rglob("*.xlsx") if register_dir not in path.parents]
        self.assertEqual(workbooks, [])

    def teacher(self, client=None) -> str:
        active = self.client if client is None else client
        self.assertEqual(active.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        token = active.get("/api/home").get_json()["csrf_token"]
        self.assertTrue(token)
        return token

    def enroll(self, token: str, **extra: object):
        payload = {
            "csrf_token": token,
            "board_code": "HB",
            "class_level": "III",
            "subject": "MATH",
            "content_type": "text_questions",
            "template_policy": "separate_master",
        }
        payload.update(extra)
        return self.client.post("/api/subjects", json=payload)

    def test_catalog_rejects_unknown_and_live_board_codes(self) -> None:
        self.assertEqual(self.client.get("/admin/subjects").status_code, 401)
        token = self.teacher()
        listed = self.client.get("/api/subjects")
        body = listed.get_json()
        self.assertFalse(body["live_catalog"])
        self.assertEqual(body["classes"], list(ALLOWED_CLASSES))
        self.assertEqual(body["subjects"], list(ALLOWED_SUBJECTS))
        self.assertEqual([item["code"] for item in body["boards"]], ["HB"])
        page = self.client.get("/admin/subjects")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Synthetic catalog only", html)
        self.assertIn("Create draft enrollment", html)
        self.assertNotIn("HR", html)
        for board_code, subject, expected in (
            ("HR", "MATH", "Active board not found"),
            ("HB", "COMPUTER", "Unsupported subject"),
            ("HB", True, "invalid field type"),
        ):
            response = self.enroll(token, board_code=board_code, subject=subject)
            self.assertEqual(response.status_code, 400, response.get_data(as_text=True))
            self.assertIn(expected, response.get_json()["error"])
        stale = token
        self.assertEqual(self.client.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        refused = self.client.post(
            "/api/subjects",
            json={"csrf_token": stale, "board_code": "HB", "class_level": "III", "subject": "MATH"},
        )
        self.assertEqual(refused.status_code, 403)

    def test_draft_ownership_empty_edit_and_school_denial(self) -> None:
        token = self.teacher()
        created = self.enroll(token)
        self.assertEqual(created.status_code, 201)
        enrollment = created.get_json()
        self.assertEqual(enrollment["status"], "DRAFT")
        self.assertEqual(enrollment["activated"], 0)
        self.assertTrue(enrollment["synthetic"])
        self.assertEqual(enrollment["template_path"], "subject_templates/III-MATH")
        self.assertFalse((self.root / "subject_templates").exists())
        draft_id = enrollment["id"]
        self.assertEqual(self.client.get(f"/api/subjects/{draft_id}").status_code, 200)
        kept = self.client.post(f"/api/subjects/{draft_id}", json={"csrf_token": token, "class_level": ""})
        self.assertEqual(kept.status_code, 200)
        self.assertTrue(kept.get_json()["kept_existing"])
        self.assertEqual(kept.get_json()["subject_code"], "III-MATH")
        protected = self.client.post(
            f"/api/subjects/{draft_id}",
            json={"csrf_token": token, "subject": "ENGLISH"},
        )
        self.assertEqual(protected.status_code, 409)
        self.assertEqual(self.client.get(f"/api/subjects/{draft_id}").get_json()["subject"], "MATH")
        duplicate = self.enroll(token)
        self.assertEqual(duplicate.status_code, 409)
        self.assertIn("already exists", duplicate.get_json()["error"])
        other = self.app.test_client()
        other_token = self.teacher(other)
        self.assertEqual(other.get(f"/api/subjects/{draft_id}").status_code, 404)
        self.assertEqual(other.get("/api/subjects").get_json()["enrollments"], [])
        hidden = other.post(
            "/api/subjects",
            json={
                "csrf_token": other_token,
                "board_code": "HB",
                "class_level": "III",
                "subject": "MATH",
            },
        )
        self.assertEqual(hidden.status_code, 409)
        bad = self.client.post(
            "/api/subjects",
            data="{",
            content_type="application/json",
            headers={"X-EDUNEXA-CSRF": token},
        )
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.get_json()["error"], "invalid payload")
        self.client.post("/logout")
        accounts = self.app.config["EDUNEXA_ACCOUNTS"]
        accounts.create_school("North School", "Hisar", "SCH01", "school-pass")
        accounts.allow_entry_for_synthetic_test("SCH01")
        school_csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        self.assertEqual(
            self.client.post(
                "/api/school-login",
                json={"csrf_token": school_csrf, "school_code": "SCH01", "password": "school-pass"},
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get(f"/api/subjects/{draft_id}").status_code, 401)
        self.assertEqual(self.client.delete("/api/subjects").status_code, 405)

    def test_wizard_opens_a_paper_draft_and_docx(self) -> None:
        token = self.teacher()
        created = self.enroll(token)
        draft_id = created.get_json()["id"]
        escaped = self.client.post(
            f"/api/subjects/{draft_id}/paper",
            json={"csrf_token": token, "school_code": r"..\OUT", "question_ids": [2]},
        )
        self.assertEqual(escaped.status_code, 400)
        mismatch = self.enroll(token, class_level="III", subject="ENGLISH", content_type="text_questions")
        self.assertEqual(mismatch.status_code, 201)
        wrong = self.client.post(
            f"/api/subjects/{mismatch.get_json()['id']}/paper",
            json={"csrf_token": token, "school_code": "SCH01", "question_ids": [1]},
        )
        self.assertEqual(wrong.status_code, 400)
        self.assertIn("do not belong", wrong.get_json()["error"])
        opened = self.client.post(
            f"/api/subjects/{draft_id}/paper",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "question_ids": [{"id": 2, "marks": 5}, {"id": 1, "marks": 2}],
            },
        )
        self.assertEqual(opened.status_code, 201, opened.get_data(as_text=True))
        paper = opened.get_json()["paper"]
        self.assertEqual([item["id"] for item in paper["questions"]], [2, 1])
        self.assertEqual(paper["total_marks"], 7)
        self.assertEqual(self.client.get(f"/api/subjects/{draft_id}").get_json()["activated"], 0)
        other = self.app.test_client()
        self.teacher(other)
        self.assertEqual(other.get(f"/api/paper/drafts/{paper['id']}").status_code, 404)
        refused = self.client.post(
            f"/api/paper/drafts/{paper['id']}/generate",
            json={"csrf_token": token},
        )
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(list(self.root.rglob("*.docx")), [])
        self.app.config["EDUNEXA_PAPER_OUTPUT"] = str(self.output)
        generated = self.client.post(
            f"/api/paper/drafts/{paper['id']}/generate",
            json={"csrf_token": token},
        )
        self.assertEqual(generated.status_code, 200, generated.get_data(as_text=True))
        self.assertEqual(generated.get_json()["preview_state"], "GENERATED")
        package = self.output / generated.get_json()["document"]
        with zipfile.ZipFile(package) as archive:
            xml = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("Synthetic merit five", xml)
        self.assertNotIn(str(self.output), generated.get_data(as_text=True))
        templates = self.root / "scaffolds"
        templates.mkdir()
        self.app.config["EDUNEXA_TEMPLATE_ROOT"] = str(templates)
        scaffold = self.enroll(token, class_level="IV", subject="MATH")
        self.assertEqual(scaffold.status_code, 201)
        metadata = templates / "IV-MATH" / "master_template.json"
        self.assertTrue(metadata.is_file())
        self.assertNotIn(str(self.root), metadata.read_text(encoding="utf-8"))
        stored = json.loads(metadata.read_text(encoding="utf-8"))
        self.assertTrue(stored["synthetic"])
        self.assertFalse(stored["activated"])
