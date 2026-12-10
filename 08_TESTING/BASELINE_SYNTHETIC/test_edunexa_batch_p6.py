# -*- coding: utf-8 -*-
"""Synthetic ID card, marksheet, and admit card tests. No live store is opened."""
from __future__ import annotations

import json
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
from EDUNEXA_PLATFORM.document_engine.common.document_contracts import load_template, pixels  # noqa: E402
from EDUNEXA_PLATFORM.document_engine.idcard.idcard_batch import placements  # noqa: E402
from EDUNEXA_PLATFORM.document_engine.idcard.idcard_layout import qr_modules  # noqa: E402
from EDUNEXA_PLATFORM.document_engine.marksheet.marksheet_rules import calculate  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class DocumentHarness(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.root = Path(tempfile.mkdtemp())
        self.output = self.root / "out"
        self.assets = self.root / "assets"
        self.output.mkdir()
        self.assets.mkdir()
        Image.new("RGB", (24, 30), (180, 30, 30)).save(self.assets / "photo.png")
        self.config = load_config(
            {
                "EDUNEXA_ROOT": str(self.root),
                "EDUNEXA_ENV": "trial",
                "EDUNEXA_TRIAL_PASSWORD": "synthetic-pass",
                "EDUNEXA_SESSION_SECRET": "synthetic-secret",
                "EDUNEXA_TRIAL_DAYS": "7",
            }
        )
        self.app = create_app(self.config)
        self.app.config["EDUNEXA_DOCUMENT_OUTPUT"] = self.output
        self.app.config["EDUNEXA_DOCUMENT_ASSETS"] = self.assets
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        current = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.assertEqual(current, self._marker_snapshot)
        register_dir = self.root / "06_CONFIG" / "SCHOOL_MASTER"
        workbooks = [path for path in self.root.rglob("*.xlsx") if register_dir not in path.parents]
        self.assertEqual(workbooks, [])

    def teacher(self) -> str:
        accepted = self.client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(accepted.status_code, 200)
        return self.client.get("/api/home").get_json()["csrf_token"]

    def records_school(self, token: str, code: str = "SCH01") -> None:
        created = self.client.post(
            "/api/records-domain/schools",
            json={"csrf_token": token, "school_code": code, "school_name": "North School"},
        )
        self.assertEqual(created.status_code, 201)

    def release(self, **extra) -> dict[str, object]:
        payload = {
            "school_code": "SCH01",
            "student_name": "Asha",
            "father_name": "Ram",
            "class": "III",
            "roll_number": "R1",
            "STUDENT_PHOTO_PATH": "photo.png",
        }
        payload.update(extra)
        return self.app.config["EDUNEXA_STUDENTS"].place_released_fixture(self.app.config["EDUNEXA_DOMAINS"], payload)


class IdCardTests(DocumentHarness):
    def test_card_sheet_photo_and_qr(self) -> None:
        token = self.teacher()
        self.records_school(token)
        released = self.release()
        before = released["fingerprint"]
        preview = self.client.post(
            "/api/documents/id-cards/preview",
            json={"csrf_token": token, "synthetic_id": released["synthetic_id"], "template_id": "idcard-legacy-85x55"},
        )
        self.assertEqual(preview.status_code, 200)
        shown = preview.get_json()
        self.assertFalse(shown["writes_file"])
        self.assertEqual(shown["width_mm"], 85.0)
        self.assertEqual(shown["dpi"], 300)
        self.assertNotIn("Asha", shown["qr_payload"])
        modules = qr_modules(shown["qr_payload"])
        self.assertTrue(all(modules[0][:7]))
        created = self.client.post(
            "/api/documents/id-cards",
            json={"csrf_token": token, "synthetic_id": released["synthetic_id"], "template_id": "idcard-legacy-85x55"},
        )
        self.assertEqual(created.status_code, 201)
        body = created.get_json()
        self.assertEqual(body["status"], "generated")
        self.assertNotIn("Asha", json.dumps(body["audit"]))
        front = self.output / f"synthetic-idcard-{released['synthetic_id']}-front.png"
        with Image.open(front) as image:
            self.assertEqual(image.size, (pixels(85), pixels(55)))
        reader = PdfReader(str(self.output / f"synthetic-idcard-{released['synthetic_id']}-sheet.pdf"))
        self.assertEqual(len(reader.pages), 2)
        self.assertIn(str(released["synthetic_id"]), reader.pages[0].extract_text())
        after = self.client.get("/api/students/" + str(released["synthetic_id"])).get_json()
        self.assertEqual(after["fingerprint"], before)
        self.assertEqual(after["student_name"], "Asha")
        downloaded = self.client.get("/api/documents/files/" + front.name)
        self.assertEqual(downloaded.status_code, 200)
        self.assertTrue(downloaded.data.startswith(b"\x89PNG"))
        downloaded.close()
        template = load_template("idcard-legacy-85x55")
        self.assertEqual(len(placements(template, 10)), 10)
        with self.assertRaises(ValueError):
            placements(template, 11)

    def test_missing_photo_draft_and_cr80(self) -> None:
        token = self.teacher()
        self.records_school(token)
        bare = self.release(student_name="Meera", father_name="Dev", roll_number="R2", STUDENT_PHOTO_PATH="")
        missing = self.client.post(
            "/api/documents/id-cards",
            json={"csrf_token": token, "synthetic_id": bare["synthetic_id"], "template_id": "idcard-legacy-85x55"},
        )
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.get_json()["error"], "photo is required")
        self.assertEqual(list(self.output.glob("*.png")), [])
        failed = self.client.get("/api/documents/audit").get_json()["events"][-1]
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["files"], {})
        draft = self.client.post(
            "/api/students",
            json={"csrf_token": token, "school_code": "SCH01", "student_name": "Draft", "father_name": "Dev"},
        ).get_json()
        refused = self.client.post(
            "/api/documents/id-cards",
            json={"csrf_token": token, "synthetic_id": draft["synthetic_id"], "template_id": "idcard-cr80-54x86"},
        )
        self.assertEqual(refused.status_code, 409)
        portrait = self.release(student_name="Nita", father_name="Lal", roll_number="R3")
        cr80 = self.client.post(
            "/api/documents/id-cards",
            json={"csrf_token": token, "synthetic_id": portrait["synthetic_id"], "template_id": "idcard-cr80-54x86"},
        )
        self.assertEqual(cr80.status_code, 201)
        with Image.open(self.output / f"synthetic-idcard-{portrait['synthetic_id']}-front.png") as image:
            self.assertEqual(image.size, (pixels(54), pixels(86)))
        page = self.client.get("/documents/id-cards")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Not a live record", page.get_data(as_text=True))
        self.assertNotIn("synthetic-secret", page.get_data(as_text=True))


class MarksheetTests(DocumentHarness):
    def test_totals_percentage_and_unresolved_grade(self) -> None:
        self.assertEqual(calculate([{"subject": "MATH", "status": "PRESENT", "obtained": 1, "maximum": 3, "minimum": 1}])["percentage"], "33.33")
        self.assertEqual(calculate([{"subject": "MATH", "status": "PRESENT", "obtained": 2, "maximum": 3, "minimum": 1}])["percentage"], "66.67")
        mixed = calculate(
            [
                {"subject": "MATH", "status": "PRESENT", "obtained": 40, "maximum": 50, "minimum": 17},
                {"subject": "HINDI", "status": "EXEMPT"},
                {"subject": "SCIENCE", "status": "ABSENT", "maximum": 40},
            ]
        )
        self.assertEqual(mixed["obtained"], 40)
        self.assertEqual(mixed["maximum"], 50)
        self.assertEqual(mixed["result"], "incomplete")
        self.assertEqual(mixed["grade"], "unresolved")
        token = self.teacher()
        self.records_school(token)
        released = self.release()
        subjects = [
            {"subject": "MATH", "status": "PRESENT", "obtained": 40, "maximum": 50, "minimum": 17},
            {"subject": "HINDI", "status": "PRESENT", "obtained": 30, "maximum": 40, "minimum": 13},
        ]
        preview = self.client.post(
            "/api/documents/marksheets/preview",
            json={"csrf_token": token, "synthetic_id": released["synthetic_id"], "template_id": "marksheet-synthetic-a4", "subjects": subjects},
        ).get_json()
        self.assertEqual(preview["percentage"], "77.78")
        self.assertEqual(preview["grade"], "unresolved")
        self.assertFalse(preview["writes_file"])
        created = self.client.post(
            "/api/documents/marksheets",
            json={"csrf_token": token, "synthetic_id": released["synthetic_id"], "template_id": "marksheet-synthetic-a4", "subjects": subjects},
        )
        self.assertEqual(created.status_code, 201)
        text = PdfReader(str(self.output / created.get_json()["files"][0])).pages[0].extract_text()
        for line in ("percentage 77.78", "grade not declared", "result pass", str(released["synthetic_id"])):
            self.assertIn(line, text)
        self.assertIn("percentage 77.78", preview["lines"])
        blocked = self.client.post(
            "/api/documents/marksheets",
            json={
                "csrf_token": token,
                "synthetic_id": released["synthetic_id"],
                "template_id": "marksheet-synthetic-a4",
                "subjects": subjects,
                "declare_grade": True,
            },
        )
        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(blocked.get_json()["error"], "grading rule is unresolved")
        self.assertEqual(len(list(self.output.glob("*.pdf"))), 1)

    def test_invalid_marks_are_rejected(self) -> None:
        token = self.teacher()
        self.records_school(token)
        released = self.release()
        cases = [
            [{"subject": "MATH", "status": "PRESENT", "obtained": 51, "maximum": 50, "minimum": 1}],
            [{"subject": "MATH", "status": "ABSENT", "obtained": 0, "maximum": 50}],
            [{"subject": "MATH", "status": "PRESENT", "obtained": True, "maximum": 50}],
            [{"subject": "MATH", "status": "PRESENT", "obtained": 10, "maximum": 20}, {"subject": "MATH", "status": "PRESENT", "obtained": 10, "maximum": 20}],
        ]
        for subjects in cases:
            response = self.client.post(
                "/api/documents/marksheets",
                json={"csrf_token": token, "synthetic_id": released["synthetic_id"], "template_id": "marksheet-synthetic-a4", "subjects": subjects},
            )
            self.assertEqual(response.status_code, 400, subjects)
        self.assertEqual(list(self.output.glob("*.pdf")), [])
        below = calculate([{"subject": "MATH", "status": "PRESENT", "obtained": 5, "maximum": 50, "minimum": 17}])
        self.assertEqual(below["result"], "below_minimum")
        open_rule = calculate([{"subject": "MATH", "status": "PRESENT", "obtained": 20, "maximum": 50}])
        self.assertEqual(open_rule["result"], "not_declared")


class AdmitCardTests(DocumentHarness):
    def test_schedule_roll_and_output(self) -> None:
        token = self.teacher()
        self.records_school(token)
        released = self.release()
        schedule = [
            {"subject": "MATH", "date": "2026-03-02", "time": "09:00-12:00"},
            {"subject": "HINDI", "date": "2026-03-03", "time": "09:00-12:00"},
        ]
        payload = {
            "csrf_token": token,
            "synthetic_id": released["synthetic_id"],
            "template_id": "admitcard-synthetic-a4",
            "examination_title": "Annual Examination",
            "academic_session": "2026-2027",
            "exam_center": "Hall A",
            "instructions": ["Arrive 15 minutes early"],
            "schedule": schedule,
        }
        preview = self.client.post("/api/documents/admit-cards/preview", json=payload)
        self.assertEqual(preview.status_code, 200)
        self.assertFalse(preview.get_json()["writes_file"])
        created = self.client.post("/api/documents/admit-cards", json=payload)
        self.assertEqual(created.status_code, 201)
        text = PdfReader(str(self.output / created.get_json()["files"][0])).pages[0].extract_text()
        for line in ("Roll R1", "Center Hall A", "PHOTO DECLARED", "Signature", "Annual Examination"):
            self.assertIn(line, text)
        no_photo = self.release(student_name="Una", father_name="Dev", roll_number="R8", STUDENT_PHOTO_PATH="")
        without = dict(payload)
        without["synthetic_id"] = no_photo["synthetic_id"]
        plain = self.client.post("/api/documents/admit-cards", json=without)
        self.assertEqual(plain.status_code, 201)
        plain_text = PdfReader(str(self.output / plain.get_json()["files"][0])).pages[0].extract_text()
        self.assertIn("PHOTO NOT SUPPLIED", plain_text)
        duplicate = dict(payload)
        duplicate["schedule"] = [
            {"subject": "MATH", "date": "2026-03-02", "time": "09:00-12:00"},
            {"subject": "SCIENCE", "date": "2026-03-02", "time": "09:00-12:00"},
        ]
        self.assertEqual(self.client.post("/api/documents/admit-cards", json=duplicate).status_code, 400)
        missing_center = dict(payload)
        missing_center["exam_center"] = " "
        self.assertEqual(self.client.post("/api/documents/admit-cards", json=missing_center).status_code, 400)
        blank_roll = self.release(student_name="Om", father_name="Dev", roll_number="", STUDENT_PHOTO_PATH="")
        no_roll = dict(payload)
        no_roll["synthetic_id"] = blank_roll["synthetic_id"]
        self.assertEqual(self.client.post("/api/documents/admit-cards", json=no_roll).status_code, 400)
        self.assertEqual(self.client.get("/documents/admit-cards").status_code, 200)
        self.assertEqual(self.client.get("/documents/marksheets").status_code, 200)


class DocumentSecurityTests(DocumentHarness):
    def test_isolation_paths_and_images(self) -> None:
        self.assertEqual(self.client.post("/api/documents/id-cards", json={}).status_code, 401)
        token = self.teacher()
        self.records_school(token)
        self.records_school(token, "SCH02")
        released = self.release()
        self.client.post("/logout")
        accounts = self.app.config["EDUNEXA_ACCOUNTS"]
        accounts.create_school("South School", "Hisar", "SCH02", "school-pass")
        accounts.allow_entry_for_synthetic_test("SCH02")
        school_csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        entered = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_csrf, "school_code": "SCH02", "password": "school-pass"},
        )
        self.assertEqual(entered.status_code, 200)
        denied = self.client.post(
            "/api/documents/id-cards",
            json={"csrf_token": entered.get_json()["csrf_token"], "synthetic_id": released["synthetic_id"], "template_id": "idcard-legacy-85x55"},
        )
        self.assertEqual(denied.status_code, 403)
        self.client.post("/logout")
        token = self.teacher()
        bad_template = self.client.post(
            "/api/documents/id-cards",
            json={"csrf_token": token, "synthetic_id": released["synthetic_id"], "template_id": r"..\outside"},
        )
        self.assertEqual(bad_template.status_code, 400)
        hidden = self.client.post(
            "/api/documents/id-cards",
            json={"csrf_token": token, "synthetic_id": released["synthetic_id"], "template_id": "idcard-legacy-85x55", "address": "Lane"},
        )
        self.assertEqual(hidden.status_code, 400)
        Image.new("RGB", (8, 8), (0, 0, 0)).save(self.assets / "photo.gif")
        gif_student = self.release(student_name="Gita", father_name="Dev", roll_number="R9", STUDENT_PHOTO_PATH="photo.gif")
        gif = self.client.post(
            "/api/documents/id-cards",
            json={"csrf_token": token, "synthetic_id": gif_student["synthetic_id"], "template_id": "idcard-legacy-85x55"},
        )
        self.assertEqual(gif.status_code, 400)
        self.assertEqual(gif.get_json()["error"], "unsupported image")
        Image.new("RGB", (2001, 8), (1, 2, 3)).save(self.assets / "wide.png")
        wide = self.release(student_name="Hina", father_name="Dev", roll_number="R10", STUDENT_PHOTO_PATH="wide.png")
        oversized = self.client.post(
            "/api/documents/id-cards",
            json={"csrf_token": token, "synthetic_id": wide["synthetic_id"], "template_id": "idcard-legacy-85x55"},
        )
        self.assertEqual(oversized.status_code, 400)
        self.assertEqual(oversized.get_json()["error"], "image is too large")
        self.assertEqual(self.client.put("/api/documents/id-cards").status_code, 405)
        self.client.post("/logout")
        self.assertEqual(self.client.get("/api/documents/files/synthetic-idcard-SYN-000001-front.png").status_code, 401)
