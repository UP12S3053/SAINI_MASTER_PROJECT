# -*- coding: utf-8 -*-
"""School dashboard tests. No live workbook or question bank is opened."""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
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

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class SchoolPortalTests(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.root = Path(tempfile.mkdtemp())
        self.output = self.root / "papers"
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

    def teacher(self) -> str:
        self.assertEqual(self.client.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        return self.client.get("/api/home").get_json()["csrf_token"]

    def _account_and_records(self, token: str, code: str) -> None:
        created = self.client.post(
            "/api/schools",
            json={
                "csrf_token": token,
                "school_name": "North School",
                "city": "Hisar",
                "school_code": code,
                "password": "school-pass-1",
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        records = self.client.post(
            "/api/records-domain/schools",
            json={
                "csrf_token": token,
                "school_code": code,
                "school_name": "North School",
                "mobile": "9000000001",
                "principal": "Asha",
                "address": "Lane 1",
            },
        )
        self.assertEqual(records.status_code, 201, records.get_json())
        opened = self.client.post(
            "/api/portal/staff/entry",
            json={"csrf_token": token, "school_code": code},
        )
        self.assertEqual(opened.status_code, 200, opened.get_json())

    def school(self, code: str = "SCH01") -> str:
        token = self.teacher()
        self._account_and_records(token, code)
        self.assertEqual(self.client.post("/logout").status_code, 200)
        csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        signed = self.client.post(
            "/api/school-login",
            json={"csrf_token": csrf, "school_code": code, "password": "school-pass-1"},
        )
        self.assertEqual(signed.status_code, 200, signed.get_json())
        return signed.get_json()["csrf_token"]

    def test_dashboard_lists_eight_modules_for_a_school(self) -> None:
        self.school()
        page = self.client.get("/portal")
        self.assertEqual(page.status_code, 200)
        text = page.get_data(as_text=True)
        for label in (
            "School Data",
            "Paper Data",
            "ID Card Data",
            "Result Data",
            "Final Output",
            "School Account",
            "Shipping Address",
            "Production Line",
        ):
            self.assertIn(label, text)
        self.assertEqual(self.client.get("/portal/paper-data").status_code, 200)
        self.assertEqual(self.client.get("/paper").status_code, 401)

    def test_anonymous_and_other_school_are_refused(self) -> None:
        self.assertEqual(self.client.get("/portal/paper-data").status_code, 401)
        first = self.school("SCH01")
        self.client.post("/logout")
        token = self.teacher()
        self._account_and_records(token, "SCH02")
        self.client.post("/logout")
        csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        signed = self.client.post(
            "/api/school-login",
            json={"csrf_token": csrf, "school_code": "SCH02", "password": "school-pass-1"},
        )
        self.assertEqual(signed.status_code, 200)
        second = signed.get_json()["csrf_token"]
        saved = self.client.post(
            "/api/portal/paper-plans",
            json={
                "csrf_token": second,
                "class_level": "LKG",
                "subject": "MATH",
                "students_strength": "30",
                "maximum_marks": "20",
            },
        )
        self.assertEqual(saved.status_code, 201)
        self.client.post("/logout")
        csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        self.client.post(
            "/api/school-login",
            json={"csrf_token": csrf, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(self.client.get("/api/portal/ledger").get_json()["jobs"], [])
        self.assertNotEqual(first, second)

    def test_paper_plan_and_existing_questions(self) -> None:
        csrf = self.school()
        saved = self.client.post(
            "/api/portal/paper-plans",
            json={
                "csrf_token": csrf,
                "class_level": "III",
                "subject": "MATH",
                "students_strength": "25",
                "maximum_marks": "20",
            },
        )
        self.assertEqual(saved.status_code, 201)
        online = self.client.post(f"/api/portal/paper-plans/{saved.get_json()['id']}/online", json={"csrf_token": csrf})
        self.assertEqual(online.status_code, 200, online.get_json())
        self.assertEqual(online.get_json()["online_status"], "generated")
        self.assertTrue((self.output / str(online.get_json()["pdf"])).is_file())

    def test_id_card_photo_and_protected_identity(self) -> None:
        csrf = self.school()
        photo = io.BytesIO()
        Image.new("RGB", (12, 16), "red").save(photo, format="PNG")
        photo.seek(0)
        saved = self.client.post(
            "/api/portal/id-cards",
            data={
                "csrf_token": csrf,
                "class_level": "LKG",
                "student_name": "Asha Devi",
                "father_name": "Ram Lal",
                "mobile": "9000000001",
                "address": "Lane 1 Hisar",
                "photo": (photo, "student.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(saved.status_code, 201, saved.get_data(as_text=True))
        student = saved.get_json()
        self.assertTrue(student["synthetic_id"].startswith("SYN-"))
        preview = self.client.get("/portal/id-cards/photos/" + student["synthetic_id"])
        self.assertEqual(preview.status_code, 200)
        self.assertTrue(preview.data.startswith(b"\x89PNG"))
        again = self.client.post(
            "/api/portal/id-cards",
            json={
                "csrf_token": csrf,
                "class_level": "LKG",
                "student_name": "Asha Devi",
                "father_name": "Ram Lal",
                "mobile": "9000000002",
                "address": "Lane 2 Hisar",
            },
        )
        self.assertEqual(again.status_code, 409)

    def test_results_validate_and_do_not_replace_marks(self) -> None:
        csrf = self.school()
        self.client.post(
            "/api/portal/paper-plans",
            json={
                "csrf_token": csrf,
                "class_level": "LKG",
                "subject": "MATH",
                "students_strength": "10",
                "maximum_marks": "20",
            },
        )
        student = self.client.post(
            "/api/portal/id-cards",
            json={
                "csrf_token": csrf,
                "class_level": "LKG",
                "student_name": "Asha Devi",
                "father_name": "Ram Lal",
                "mobile": "9000000001",
                "address": "Lane 1 Hisar",
            },
        ).get_json()
        high = self.client.post(
            "/api/portal/results",
            json={
                "csrf_token": csrf,
                "synthetic_id": student["synthetic_id"],
                "subject": "MATH",
                "pattern": "quarterly",
                "mark_1": "21",
                "mark_2": "1",
                "mark_3": "1",
            },
        )
        self.assertEqual(high.status_code, 400)
        saved = self.client.post(
            "/api/portal/results",
            json={
                "csrf_token": csrf,
                "synthetic_id": student["synthetic_id"],
                "subject": "MATH",
                "pattern": "quarterly",
                "mark_1": "10",
                "mark_2": "11",
                "mark_3": "12",
            },
        )
        self.assertEqual(saved.status_code, 201, saved.get_json())
        self.assertEqual(saved.get_json()["marks"], [10, 11, 12])
        replaced = self.client.post(
            "/api/portal/results",
            json={
                "csrf_token": csrf,
                "synthetic_id": student["synthetic_id"],
                "subject": "MATH",
                "pattern": "quarterly",
                "mark_1": "1",
                "mark_2": "1",
                "mark_3": "1",
            },
        )
        self.assertEqual(replaced.status_code, 409)

    def test_card_job_ledger_payment_and_staff_approval(self) -> None:
        csrf = self.school()
        student = self.client.post(
            "/api/portal/id-cards",
            json={
                "csrf_token": csrf,
                "class_level": "UKG",
                "student_name": "Asha Devi",
                "father_name": "Ram Lal",
                "mobile": "9000000001",
                "address": "Lane 1 Hisar",
            },
        ).get_json()
        job = self.client.post(
            "/api/portal/output/cards",
            json={"csrf_token": csrf, "synthetic_id": student["synthetic_id"], "quantity": "10", "repeat": "2"},
        )
        self.assertEqual(job.status_code, 201, job.get_json())
        body = job.get_json()
        self.assertEqual(body["columns"], 2)
        self.assertEqual(body["rows"], 5)
        self.assertEqual(body["amount"], 200)
        self.assertEqual(len(body["slots"]), 10)
        self.assertEqual(body["slots"][:2], [student["synthetic_id"], student["synthetic_id"]])
        self.assertEqual(body["charge_status"], "PENDING")
        self.assertEqual(body["delivery_status"], "not_dispatched")
        proof = io.BytesIO(b"%PDF-1.4 claim")
        claimed = self.client.post(
            "/api/portal/payments",
            data={"csrf_token": csrf, "job_id": str(body["id"]), "proof": (proof, "claim.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(claimed.status_code, 201, claimed.get_data(as_text=True))
        self.assertEqual(claimed.get_json()["status"], "CLAIMED")
        self.assertEqual(self.client.get("/api/portal/ledger").get_json()["balance_due"], 0)
        denied = self.client.post(
            f"/api/portal/staff/payments/{claimed.get_json()['id']}",
            json={"csrf_token": csrf},
        )
        self.assertEqual(denied.status_code, 401)
        self.client.post("/logout")
        token = self.teacher()
        approved_charge = self.client.post(f"/api/portal/staff/charges/{body['id']}", json={"csrf_token": token})
        approved_payment = self.client.post(
            f"/api/portal/staff/payments/{claimed.get_json()['id']}",
            json={"csrf_token": token},
        )
        self.assertEqual(approved_charge.status_code, 200)
        self.assertEqual(approved_payment.get_json()["status"], "APPROVED")

    def test_shipping_and_production_stay_with_staff(self) -> None:
        csrf = self.school()
        saved = self.client.post(
            "/api/portal/shipping",
            json={
                "csrf_token": csrf,
                "recipient": "North Office",
                "mobile": "9000000001",
                "address": "Lane 1 Hisar",
                "delivery_mode": "by_hand",
            },
        )
        self.assertEqual(saved.status_code, 200, saved.get_json())
        self.assertEqual(saved.get_json()["dispatch_status"], "BLOCKED")
        again = self.client.post(
            "/api/portal/shipping",
            json={
                "csrf_token": csrf,
                "recipient": "Other Office",
                "mobile": "9000000002",
                "address": "Lane 2 Hisar",
                "delivery_mode": "courier",
            },
        )
        self.assertEqual(again.status_code, 409)
        joined = self.client.post("/api/portal/production", json={"csrf_token": csrf, "work_type": "id_cards"})
        self.assertEqual(joined.status_code, 201)
        self.assertEqual(joined.get_json()["status"], "WAITING")
        blocked = self.client.post(
            f"/api/portal/production/{joined.get_json()['id']}",
            json={"csrf_token": csrf, "status": "STARTED"},
        )
        self.assertEqual(blocked.status_code, 403)
        denied = self.client.post("/api/portal/staff/shipping/SCH01", json={"csrf_token": csrf})
        self.assertEqual(denied.status_code, 401)
        self.client.post("/logout")
        token = self.teacher()
        changed = self.client.post(
            f"/api/portal/staff/production/{joined.get_json()['id']}",
            json={"csrf_token": token, "status": "STARTED"},
        )
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.get_json()["status"], "STARTED")

    def test_show_student_stays_inside_the_school(self) -> None:
        csrf = self.school()
        self.client.post(
            "/api/portal/paper-plans",
            json={
                "csrf_token": csrf,
                "class_level": "LKG",
                "subject": "MATH",
                "students_strength": "12",
                "maximum_marks": "20",
            },
        )
        student = self.client.post(
            "/api/portal/id-cards",
            json={
                "csrf_token": csrf,
                "class_level": "LKG",
                "student_name": "Asha Devi",
                "father_name": "Ram Lal",
                "mobile": "9000000001",
                "address": "Lane 1 Hisar",
            },
        ).get_json()
        shown = self.client.get("/api/portal/students/" + student["synthetic_id"])
        self.assertEqual(shown.status_code, 200)
        self.assertEqual(shown.get_json()["class_level"], "LKG")
        self.assertEqual(shown.get_json()["subjects"][0]["subject"], "MATH")
        page = self.client.get("/portal")
        self.assertIn("Paper plans: 1", page.get_data(as_text=True))
        self.client.post("/logout")
        token = self.teacher()
        self._account_and_records(token, "SCH02")
        self.client.post("/logout")
        login = self.client.get("/api/school-login").get_json()["csrf_token"]
        self.client.post(
            "/api/school-login",
            json={"csrf_token": login, "school_code": "SCH02", "password": "school-pass-1"},
        )
        hidden = self.client.get("/api/portal/students/" + student["synthetic_id"])
        self.assertEqual(hidden.status_code, 403)


if __name__ == "__main__":
    unittest.main()
