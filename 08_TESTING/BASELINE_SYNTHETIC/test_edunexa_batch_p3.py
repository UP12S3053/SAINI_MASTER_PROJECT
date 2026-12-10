# -*- coding: utf-8 -*-
"""Synthetic paper-engine tests. No live question bank or workbook is opened."""
from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

PLATFORM = (
    Path(__file__).resolve().parents[2]
    / "02_SOURCE_CODE"
    / "DEVELOPING"
    / "EDUNEXA_PLATFORM"
)
sys.path.insert(0, str(PLATFORM.parent))

from EDUNEXA_PLATFORM.app import create_app  # noqa: E402
from EDUNEXA_PLATFORM.config import load_config  # noqa: E402
from EDUNEXA_PLATFORM.paper_document import write_docx  # noqa: E402
from EDUNEXA_PLATFORM.paper_domain import PAPER_SCHOOL_HEADERS, apply_header_update  # noqa: E402
from EDUNEXA_PLATFORM.errors import ValidationError  # noqa: E402
from EDUNEXA_PLATFORM.paper_validator import PaperValidationError  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class PaperEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.root = Path(tempfile.mkdtemp())
        self.output = self.root / "paper_out"
        self.output.mkdir()
        self.assets = self.root / "assets"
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
        token = active.get("/api/home").get_json()["csrf_token"]
        self.assertTrue(token)
        return token

    def draft(self, token: str, question_ids: object, **extra: object):
        payload = {
            "csrf_token": token,
            "school_code": "SCH01",
            "board": "1",
            "class_level": "III",
            "subject": "MATH",
            "question_ids": question_ids,
        }
        payload.update(extra)
        return self.client.post("/api/paper/drafts", json=payload)

    def test_authentication_ownership_and_school_isolation(self) -> None:
        denied = self.client.get("/api/paper/questions?board=1&class=III&subject=MATH")
        self.assertEqual(denied.status_code, 401)
        token = self.teacher()
        created = self.draft(token, [{"id": 2, "marks": 5}, {"id": 1, "marks": 2}])
        self.assertEqual(created.status_code, 200)
        draft_id = created.get_json()["id"]
        other = self.app.test_client()
        self.teacher(other)
        self.assertEqual(other.get(f"/api/paper/drafts/{draft_id}").status_code, 404)
        self.assertEqual(
            other.post(
                f"/api/paper/drafts/{draft_id}/generate",
                json={"csrf_token": other.get("/api/home").get_json()["csrf_token"]},
            ).status_code,
            404,
        )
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
        self.assertEqual(self.client.get("/api/paper/questions?board=1&class=III&subject=MATH").status_code, 401)
        self.assertEqual(self.client.get(f"/api/paper/drafts/{draft_id}").status_code, 401)
        self.assertEqual(self.app.config["EDUNEXA_DOMAINS"].list("records"), [])
        self.assertEqual(self.app.config["EDUNEXA_DOMAINS"].list("paper"), [])

    def test_selection_rules_total_and_empty_edit(self) -> None:
        token = self.teacher()
        cases = (
            ([], "Please select at least one question."),
            ([1, 1], "The same question cannot be selected more than once."),
            ([True], "invalid"),
            ([{"id": 1, "marks": 21}], "Question selection or marks are invalid."),
            ([3], "do not belong"),
            ([{"id": 1, "marks": True}], "invalid"),
        )
        for question_ids, expected in cases:
            response = self.draft(token, question_ids)
            self.assertEqual(response.status_code, 400, response.get_data(as_text=True))
            self.assertIn(expected, response.get_json()["error"])
        created = self.draft(token, [{"id": 2, "marks": 5}, {"id": 1, "marks": 2}])
        body = created.get_json()
        self.assertEqual([item["id"] for item in body["questions"]], [2, 1])
        self.assertEqual(body["total_marks"], 7)
        self.assertEqual([item["marks"] for item in body["questions"]], [5, 2])
        kept = self.client.post(
            f"/api/paper/drafts/{body['id']}",
            json={"csrf_token": token, "question_ids": ""},
        )
        self.assertTrue(kept.get_json()["kept_existing"])
        self.assertEqual([item["marks"] for item in kept.get_json()["questions"]], [5, 2])
        found = self.client.get("/api/paper/questions/2")
        self.assertEqual(found.status_code, 200)
        self.assertEqual(found.get_json()["stem"], "Synthetic merit five")
        self.assertEqual(found.get_json()["synthetic"], True)
        chapter = self.client.get("/api/paper/questions?board=1&class=III&subject=MATH&chapter=1")
        self.assertEqual(chapter.status_code, 400)
        self.assertEqual(chapter.get_json()["error"], "chapter is not a confirmed field")
        typed = self.client.get("/api/paper/questions?board=1&class=III&subject=MATH&question_type=mcq")
        self.assertEqual(typed.get_json()["questions"], [])
        topic = self.client.get("/api/paper/questions?board=1&class=III&subject=MATH&topic=Algebra")
        self.assertEqual(topic.get_json()["questions"], [])
        difficulty = self.client.get("/api/paper/questions?board=1&class=III&subject=MATH&difficulty=easy")
        self.assertEqual(difficulty.get_json()["questions"], [])
        bank = self.app.config["EDUNEXA_PAPER"].bank
        for question_id, seen, stem in (
            (100021, "2026-01-01T00:00:00", "Older synthetic"),
            (100022, "2026-02-01T00:00:00", "Newer synthetic"),
        ):
            bank.add_synthetic(
                {
                    "id": question_id,
                    "board_id": 1,
                    "class_level": "III",
                    "subject": "MATH",
                    "stem": stem,
                    "merit": 3,
                    "last_selected_at": seen,
                }
            )
        ordered = [
            item["id"]
            for item in self.client.get("/api/paper/questions?board=1&class=III&subject=MATH").get_json()["questions"]
        ]
        self.assertEqual(ordered, [2, 100022, 100021, 1])

    def test_header_mapping_cannot_put_address_in_board(self) -> None:
        current = ["SCH01", "North", "900", "Asha", "HB", "office@example.test", "Old Lane", "Hisar", "Haryana", "125001"]
        updated = apply_header_update(list(PAPER_SCHOOL_HEADERS), current, {"Address": "Lane 1"})
        self.assertEqual(updated[PAPER_SCHOOL_HEADERS.index("Board")], "HB")
        self.assertEqual(updated[PAPER_SCHOOL_HEADERS.index("Address")], "Lane 1")
        self.assertNotEqual(updated[4], "Lane 1")
        self.assertEqual(PAPER_SCHOOL_HEADERS[4], "Board")
        preserved = ["SCH01", "North", "900", "Asha", "HB", "office@example.test", "Old Lane", "Hisar", "Haryana", "125001", "keep-me"]
        headers = list(PAPER_SCHOOL_HEADERS) + ["Legacy Note"]
        kept = apply_header_update(headers, preserved, {"City": "Rohtak"})
        self.assertEqual(kept[-1], "keep-me")
        self.assertEqual(kept[headers.index("Board")], "HB")
        with self.assertRaises(ValidationError):
            apply_header_update(list(PAPER_SCHOOL_HEADERS) + ["Board"], current, {"Address": "Lane 1"})
        with self.assertRaises(ValidationError):
            apply_header_update(["School Code", "School Name"], current, {"Address": "Lane 1"})

    def test_assets_sections_template_and_malformed_questions(self) -> None:
        token = self.teacher()
        bank = self.app.config["EDUNEXA_PAPER"].bank
        bank.add_synthetic(
            {
                "id": 100001,
                "board_id": 1,
                "class_level": "III",
                "subject": "MATH",
                "stem": "Needs a picture",
                "merit": 0,
                "question_type": "image",
                "asset_name": "missing.png",
            }
        )
        missing = self.draft(token, [100001])
        self.assertEqual(missing.status_code, 200)
        preview = self.client.get(f"/api/paper/drafts/{missing.get_json()['id']}/preview")
        self.assertEqual(preview.get_json()["preview_state"], "VALIDATION_FAILED")
        self.assertEqual(preview.get_json()["images"], "unresolved")
        self.assertNotIn("missing.png", preview.get_data(as_text=True))
        self.app.config["EDUNEXA_PAPER_OUTPUT"] = str(self.output)
        blocked = self.client.post(
            f"/api/paper/drafts/{missing.get_json()['id']}/generate",
            json={"csrf_token": token},
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(list(self.output.glob("*.docx")), [])
        bank.add_synthetic(
            {
                "id": 100002,
                "board_id": 1,
                "class_level": "III",
                "subject": "MATH",
                "stem": "Outside",
                "merit": 0,
                "asset_name": r"..\secret.png",
            }
        )
        escaped = self.draft(token, [100002])
        self.assertEqual(escaped.status_code, 400)
        self.assertEqual(escaped.get_json()["error"], "asset path is not valid")
        self.assertNotIn("secret.png", escaped.get_data(as_text=True))
        gif = self.assets / "note.gif"
        gif.write_bytes(b"GIF89a")
        bank.add_synthetic(
            {
                "id": 100003,
                "board_id": 1,
                "class_level": "III",
                "subject": "MATH",
                "stem": "Wrong format",
                "merit": 0,
                "asset_name": "note.gif",
            }
        )
        unsupported = self.draft(token, [100003])
        self.assertEqual(unsupported.status_code, 400)
        self.assertEqual(unsupported.get_json()["error"], "asset format is not supported")
        self.assertIsNotNone(bank.get(100003))
        bank.add_synthetic(
            {
                "id": 100004,
                "board_id": 1,
                "class_level": "III",
                "subject": "MATH",
                "stem": "Broken later",
                "merit": 0,
            }
        )
        bank._rows[100004]["stem"] = None
        malformed = self.draft(token, [100004])
        self.assertEqual(malformed.status_code, 400)
        self.assertEqual(malformed.get_json()["error"], "question text is missing")
        self.assertIsNotNone(bank.get(100004))
        sections = self.draft(
            token,
            [1, 2],
            sections=[{"name": "Section A", "question_ids": [1]}],
        )
        self.assertEqual(sections.status_code, 400)
        self.assertEqual(sections.get_json()["error"], "section structure is invalid")
        regrouped = self.draft(
            token,
            [1, 2],
            sections=[
                {"name": "Section B", "question_ids": [2]},
                {"name": "Section A", "question_ids": [1]},
            ],
        )
        self.assertEqual(regrouped.status_code, 200)
        self.assertEqual([item["id"] for item in regrouped.get_json()["questions"]], [2, 1])
        template = self.draft(token, [1], template="missing.docx")
        self.assertEqual(template.status_code, 400)
        self.assertEqual(template.get_json()["error"], "template is not configured")
        named = self.draft(token, [1], examination="Annual")
        self.assertEqual(named.status_code, 400)

    def test_docx_generation_order_and_cleanup(self) -> None:
        token = self.teacher()
        unconfigured = self.draft(token, [{"id": 2, "marks": 5}, {"id": 1, "marks": 2}])
        draft_id = unconfigured.get_json()["id"]
        refused = self.client.post(
            f"/api/paper/drafts/{draft_id}/generate",
            json={"csrf_token": token},
        )
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(list(self.root.rglob("*.docx")), [])
        preview = self.client.get(f"/api/paper/drafts/{draft_id}/preview").get_json()
        self.assertEqual(preview["preview_state"], "READY_FOR_GENERATION")
        self.assertIsNone(preview["document"])
        self.assertEqual(preview["total_marks"], 7)
        self.assertEqual(preview["sections"][0]["questions"][0]["number"], 1)
        self.assertEqual(preview["sections"][0]["questions"][0]["id"], 2)
        self.app.config["EDUNEXA_PAPER_OUTPUT"] = str(self.output)
        generated = self.client.post(
            f"/api/paper/drafts/{draft_id}/generate",
            json={"csrf_token": token, "filename": r"..\outside.docx"},
        )
        self.assertEqual(generated.status_code, 400)
        ready = self.client.post(f"/api/paper/drafts/{draft_id}/generate", json={"csrf_token": token})
        self.assertEqual(ready.status_code, 200, ready.get_data(as_text=True))
        body = ready.get_json()
        self.assertEqual(body["preview_state"], "GENERATED")
        self.assertTrue(str(body["document"]).endswith(".docx"))
        self.assertNotIn(str(self.output), ready.get_data(as_text=True))
        self.assertNotIn("D:\\", ready.get_data(as_text=True))
        package = self.output / str(body["document"])
        self.assertTrue(package.is_file())
        with zipfile.ZipFile(package) as archive:
            names = archive.namelist()
            xml = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("[Content_Types].xml", names)
        self.assertIn("word/document.xml", names)
        self.assertLess(xml.index("Synthetic merit five"), xml.index("Synthetic merit two"))
        self.assertLess(xml.index("Q1."), xml.index("Q2."))
        self.assertIn("Total Marks: 7", xml)
        self.assertIn("[5]", xml)
        self.assertIn("[2]", xml)
        self.assertNotIn(".pdf", "".join(names))
        image = self.assets / "figure.png"
        Image.new("RGB", (8, 8), "white").save(image)
        self.app.config["EDUNEXA_PAPER"].bank.add_synthetic(
            {
                "id": 100010,
                "board_id": 1,
                "class_level": "III",
                "subject": "MATH",
                "stem": "Picture question",
                "merit": 0,
                "question_type": "image",
                "asset_name": "figure.png",
            }
        )
        self.app.config["EDUNEXA_PAPER_ASSETS"] = str(self.assets)
        pictured = self.draft(token, [100010])
        self.assertEqual(pictured.get_json()["questions"][0]["asset_status"], "resolved")
        pictured_id = pictured.get_json()["id"]
        written = self.client.post(
            f"/api/paper/drafts/{pictured_id}/generate",
            json={"csrf_token": token},
        )
        self.assertEqual(written.status_code, 200, written.get_data(as_text=True))
        with zipfile.ZipFile(self.output / written.get_json()["document"]) as archive:
            self.assertTrue(any(name.startswith("word/media/") for name in archive.namelist()))
        layout = {
            "school_label": "SCH01",
            "class_level": "III",
            "subject": "MATH",
            "time_label": "1 Hour",
            "total_marks": 1,
            "paper_code": "SYNTHETIC-X",
            "sections": [
                {
                    "name": "",
                    "questions": [
                        {
                            "number": 1,
                            "id": 1,
                            "stem": "Broken write",
                            "marks": 1,
                            "asset_status": "not_declared",
                        }
                    ],
                }
            ],
        }
        missing_dir = self.root / "absent" / "paper.docx"
        with self.assertRaises(PaperValidationError):
            write_docx(layout, missing_dir, None)
        self.assertFalse(missing_dir.exists())
        self.assertEqual(list(self.root.rglob("*.partial")), [])


if __name__ == "__main__":
    unittest.main()
