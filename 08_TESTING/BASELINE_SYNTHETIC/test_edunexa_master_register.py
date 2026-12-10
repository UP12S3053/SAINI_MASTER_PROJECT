# -*- coding: utf-8 -*-
"""Teacher and school register tests. Every app uses a temporary root."""
from __future__ import annotations

import hashlib
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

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
SCHOOL_SHEET = "SCHOOL" + "_MASTER"


def _marker_hash() -> str | None:
    if not REAL_MARKER.exists():
        return None
    return hashlib.sha256(REAL_MARKER.read_bytes()).hexdigest()


class MasterRegisterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.marker = _marker_hash()
        self.root = Path(tempfile.mkdtemp())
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
        self.client = self.app.test_client()
        folder = self.app.config["EDUNEXA_CONFIG"].root / "06_CONFIG" / SCHOOL_SHEET
        self.database = folder / "school_master.db"
        self.workbook = folder / ("EDUNEXA_" + SCHOOL_SHEET + ".xlsx")

    def tearDown(self) -> None:
        self.assertEqual(_marker_hash(), self.marker)

    def teacher(self) -> str:
        response = self.client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(response.status_code, 200)
        return self.client.get("/api/home").get_json()["csrf_token"]

    def test_teacher_registration_does_not_replace_trial_login(self) -> None:
        token = self.teacher()
        created = self.client.post(
            "/api/teachers",
            json={
                "csrf_token": token,
                "display_name": "North Teacher",
                "account_id": "TCH01",
                "password": "teacher-pass-1",
            },
        )
        self.assertEqual(created.status_code, 201, created.get_json())
        body = created.get_json()
        self.assertEqual(body["account_id"], "TCH01")
        self.assertEqual(body["role"], "TEACHER")
        self.assertEqual(body["status"], "DRAFT")
        self.assertNotIn("password_hash", body)
        self.assertNotIn("password", body)
        with sqlite3.connect(self.database) as db:
            trial = db.execute("SELECT COUNT(*) FROM teachers WHERE account_id = 'TRIAL'").fetchone()[0]
            columns = [row[1] for row in db.execute("PRAGMA table_info(schools)")]
        self.assertEqual(trial, 0)
        self.assertEqual(
            columns,
            [
                "school_code",
                "school_name",
                "city",
                "status",
                "activated",
                "password_hash",
                "created_at",
                "updated_at",
                "password_reset_at",
                "last_login_at",
            ],
        )
        self.client.post("/logout")
        refused = self.client.post("/login", data={"password": "teacher-pass-1"})
        self.assertEqual(refused.status_code, 401)
        accepted = self.client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(accepted.status_code, 200)

    def test_school_and_teacher_login_history_syncs_without_secrets(self) -> None:
        token = self.teacher()
        self.client.post(
            "/api/teachers",
            json={
                "csrf_token": token,
                "display_name": "North Teacher",
                "account_id": "TCH01",
                "password": "teacher-pass-1",
            },
        )
        self.client.post(
            "/api/schools",
            json={
                "csrf_token": token,
                "school_name": "North School",
                "city": "Hisar",
                "school_code": "SCH01",
                "password": "school-pass-1",
            },
        )
        self.client.post("/logout")
        self.client.post("/login", data={"password": "wrong-pass"})
        school_token = self.client.get("/api/school-login").get_json()["csrf_token"]
        refused = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-9"},
        )
        self.assertEqual(refused.status_code, 401)
        school_token = self.client.get("/api/school-login").get_json()["csrf_token"]
        inactive = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(inactive.status_code, 403)
        self.assertEqual(self.app.config["EDUNEXA_ACCOUNTS"].school_details("SCH01")["last_login_at"], "")
        self.client.post("/login", data={"password": "synthetic-pass"})
        token = self.client.get("/api/home").get_json()["csrf_token"]
        self.client.post("/api/portal/staff/entry", json={"csrf_token": token, "school_code": "SCH01"})
        self.client.post("/logout")
        school_token = self.client.get("/api/school-login").get_json()["csrf_token"]
        accepted = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(accepted.status_code, 200)
        history = self.app.config["EDUNEXA_ACCOUNTS"].login_history()
        outcomes = [(row["role"], row["result"], row["reason"]) for row in history]
        self.assertIn(("TEACHER", "SUCCESS", "accepted"), outcomes)
        self.assertIn(("TEACHER", "FAILED", "refused"), outcomes)
        self.assertIn(("SCHOOL", "FAILED", "refused"), outcomes)
        self.assertIn(("SCHOOL", "FAILED", "inactive"), outcomes)
        self.assertIn(("SCHOOL", "SUCCESS", "accepted"), outcomes)
        book = load_workbook(self.workbook, read_only=True, data_only=True)
        try:
            self.assertEqual(book.sheetnames, ["TEACHER_MASTER", SCHOOL_SHEET, "LOGIN_HISTORY"])
            teacher_rows = list(book["TEACHER_MASTER"].iter_rows(values_only=True))
            school_rows = list(book[SCHOOL_SHEET].iter_rows(values_only=True))
            event_rows = list(book["LOGIN_HISTORY"].iter_rows(values_only=True))
        finally:
            book.close()
        self.assertEqual(teacher_rows[0][0], "Account ID")
        self.assertEqual(teacher_rows[1][0], "TCH01")
        self.assertEqual(teacher_rows[1][4], "YES")
        self.assertEqual(school_rows[1][0], "SCH01")
        self.assertEqual(school_rows[1][10], "SCH01")
        self.assertEqual(school_rows[1][11], "SCHOOL")
        self.assertGreaterEqual(len(event_rows), 5)
        blob = self.workbook.read_bytes()
        stored_school = self.app.config["EDUNEXA_ACCOUNTS"].stored_password_hash_for_test("SCH01")
        stored_teacher = self.app.config["EDUNEXA_ACCOUNTS"].stored_teacher_hash_for_test("TCH01")
        for secret in (
            b"synthetic-pass",
            b"synthetic-secret",
            b"teacher-pass-1",
            b"school-pass-1",
            b"school-pass-9",
            b"wrong-pass",
            b"pbkdf2_sha256",
            stored_school.encode("ascii"),
            stored_teacher.encode("ascii"),
        ):
            self.assertNotIn(secret, blob)

    def test_password_reset_and_deactivation_keep_the_rows(self) -> None:
        token = self.teacher()
        self.client.post(
            "/api/teachers",
            json={
                "csrf_token": token,
                "display_name": "North Teacher",
                "account_id": "TCH01",
                "password": "teacher-pass-1",
            },
        )
        self.client.post(
            "/api/schools",
            json={
                "csrf_token": token,
                "school_name": "North School",
                "city": "Hisar",
                "school_code": "SCH01",
                "password": "school-pass-1",
            },
        )
        before = self.app.config["EDUNEXA_ACCOUNTS"].stored_teacher_hash_for_test("TCH01")
        reset = self.client.post(
            "/api/teachers/password",
            json={"csrf_token": token, "account_id": "TCH01", "password": "teacher-pass-2"},
        )
        self.assertEqual(reset.status_code, 200)
        self.assertNotIn("password_hash", reset.get_json())
        after = self.app.config["EDUNEXA_ACCOUNTS"].stored_teacher_hash_for_test("TCH01")
        self.assertNotEqual(before, after)
        closed_teacher = self.client.post(
            "/api/teachers/deactivate",
            json={"csrf_token": token, "account_id": "TCH01"},
        )
        self.assertEqual(closed_teacher.get_json()["status"], "INACTIVE")
        closed_school = self.client.post(
            "/api/school-register/deactivate",
            json={"csrf_token": token, "school_code": "SCH01"},
        )
        self.assertEqual(closed_school.get_json()["school_code"], "SCH01")
        self.assertEqual(closed_school.get_json()["status"], "INACTIVE")
        self.assertEqual(closed_school.get_json()["activated"], 0)
        listed = self.client.get("/api/schools").get_json()["schools"]
        self.assertEqual(len(listed), 1)
        teachers = self.client.get("/api/teachers").get_json()["teachers"]
        self.assertEqual(len(teachers), 1)
        self.assertNotIn("password_hash", teachers[0])
        self.client.post("/api/portal/staff/entry", json={"csrf_token": token, "school_code": "SCH01"})
        self.client.post("/logout")
        school_token = self.client.get("/api/school-login").get_json()["csrf_token"]
        self.client.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-1"},
        )
        denied_teacher = self.client.post(
            "/api/teachers/deactivate",
            json={"csrf_token": school_token, "account_id": "TCH01"},
        )
        denied_reset = self.client.post(
            "/api/teachers/password",
            json={"csrf_token": school_token, "account_id": "TCH01", "password": "teacher-pass-9"},
        )
        denied_school = self.client.post(
            "/api/school-register/deactivate",
            json={"csrf_token": school_token, "school_code": "SCH01"},
        )
        self.assertEqual(denied_teacher.status_code, 401)
        self.assertEqual(denied_reset.status_code, 401)
        self.assertEqual(denied_school.status_code, 401)
        self.assertEqual(
            self.app.config["EDUNEXA_ACCOUNTS"].stored_teacher_hash_for_test("TCH01"),
            after,
        )
