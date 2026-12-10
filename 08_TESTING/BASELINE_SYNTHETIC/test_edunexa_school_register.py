# -*- coding: utf-8 -*-
"""Synthetic tests for the common school register. No live school row is used."""
from __future__ import annotations

import hashlib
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
from EDUNEXA_PLATFORM.school_register.register import workbook_codes  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


def _marker_hash() -> str | None:
    if not REAL_MARKER.exists():
        return None
    return hashlib.sha256(REAL_MARKER.read_bytes()).hexdigest()


class SchoolRegisterTests(unittest.TestCase):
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
        self.workbook = (
            self.app.config["EDUNEXA_CONFIG"].root
            / "06_CONFIG"
            / ("SCHOOL" + "_MASTER")
            / ("EDUNEXA_" + "SCHOOL" + "_MASTER" + ".xlsx")
        )
        self.backups = self.workbook.parent / "backups"

    def tearDown(self) -> None:
        self.assertEqual(_marker_hash(), self.marker)

    def teacher(self) -> str:
        self.assertEqual(self.client.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        return self.client.get("/api/home").get_json()["csrf_token"]

    def create_school(self, token: str, code: str, name: str, password: str = "school-pass-1") -> dict:
        response = self.client.post(
            "/api/schools",
            json={
                "csrf_token": token,
                "school_name": name,
                "city": "Hisar",
                "school_code": code,
                "password": password,
            },
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        return response.get_json()

    def test_one_workbook_holds_every_school_without_duplicate_codes(self) -> None:
        token = self.teacher()
        self.create_school(token, "SCH01", "North School")
        self.create_school(token, "SCH02", "South School")
        duplicate = self.client.post(
            "/api/schools",
            json={
                "csrf_token": token,
                "school_name": "North Copy",
                "city": "Hisar",
                "school_code": "SCH01",
                "password": "school-pass-1",
            },
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(workbook_codes(self.workbook), ["SCH01", "SCH02"])
        self.assertEqual(len(set(workbook_codes(self.workbook))), 2)

    def test_bsm_stays_draft_and_keeps_its_hash_after_restart(self) -> None:
        token = self.teacher()
        created = self.create_school(token, "BSM", "BSM Trial School", "bsm-pass-1")
        self.assertEqual(created["status"], "DRAFT")
        self.assertEqual(created["activated"], 0)
        original = self.app.config["EDUNEXA_ACCOUNTS"].stored_password_hash_for_test("BSM")
        self.assertNotIn(original, self.workbook.read_text(encoding="latin1"))
        restarted = create_app(self.config)
        client = restarted.test_client()
        self.assertEqual(client.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        listed = client.get("/api/schools").get_json()["schools"]
        self.assertEqual([row["school_code"] for row in listed], ["BSM"])
        self.assertEqual(listed[0]["status"], "DRAFT")
        self.assertEqual(listed[0]["activated"], 0)
        self.assertEqual(restarted.config["EDUNEXA_ACCOUNTS"].stored_password_hash_for_test("BSM"), original)
        login = client.get("/api/school-login").get_json()["csrf_token"]
        refused = client.post(
            "/api/school-login",
            json={"csrf_token": login, "school_code": "BSM", "password": "bsm-pass-1"},
        )
        self.assertEqual(refused.status_code, 403)

    def test_password_reset_changes_the_hash_and_keeps_the_school(self) -> None:
        token = self.teacher()
        self.create_school(token, "SCH01", "North School", "school-pass-1")
        before = self.app.config["EDUNEXA_ACCOUNTS"].stored_password_hash_for_test("SCH01")
        reset = self.client.post(
            "/api/school-register/password",
            json={"csrf_token": token, "school_code": "SCH01", "password": "school-pass-2"},
        )
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(reset.get_json()["school_code"], "SCH01")
        self.assertEqual(reset.get_json()["school_name"], "North School")
        self.assertNotIn("password_hash", reset.get_json())
        after = self.app.config["EDUNEXA_ACCOUNTS"].stored_password_hash_for_test("SCH01")
        self.assertNotEqual(before, after)
        self.assertEqual(len(self.app.config["EDUNEXA_ACCOUNTS"].list_schools()), 1)
        self.client.post("/api/portal/staff/entry", json={"csrf_token": token, "school_code": "SCH01"})
        self.client.post("/logout")
        school_token = self.client.get("/api/school-login").get_json()["csrf_token"]
        old = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(old.status_code, 401)
        school_token = self.client.get("/api/school-login").get_json()["csrf_token"]
        new = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-2"},
        )
        self.assertEqual(new.status_code, 200)

    def test_workbook_never_contains_a_password_or_hash(self) -> None:
        token = self.teacher()
        self.create_school(token, "SCH01", "North School", "school-pass-1")
        blob = self.workbook.read_bytes()
        stored = self.app.config["EDUNEXA_ACCOUNTS"].stored_password_hash_for_test("SCH01")
        self.assertNotIn(b"school-pass-1", blob)
        self.assertNotIn(stored.encode("ascii"), blob)
        self.assertNotIn(b"pbkdf2_sha256", blob)
        book = load_workbook(self.workbook, read_only=True, data_only=True)
        try:
            headers = [cell.value for cell in next(book.active.iter_rows(max_row=1))]
        finally:
            book.close()
        self.assertEqual(
            headers,
            [
                "School Code",
                "School Name",
                "City",
                "Account Status",
                "Activated",
                "Password Set",
                "Created At",
                "Updated At",
                "Last Password Reset",
                "Last Login",
                "Account ID",
                "Role",
            ],
        )

    def test_draft_school_cannot_enter_and_active_school_can(self) -> None:
        token = self.teacher()
        self.create_school(token, "SCH01", "North School")
        self.client.post("/logout")
        school_token = self.client.get("/api/school-login").get_json()["csrf_token"]
        blocked = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(self.client.post("/login", data={"password": "synthetic-pass"}).status_code, 200)
        token = self.client.get("/api/home").get_json()["csrf_token"]
        opened = self.client.post("/api/portal/staff/entry", json={"csrf_token": token, "school_code": "SCH01"})
        self.assertEqual(opened.get_json()["status"], "ACTIVE")
        self.client.post("/logout")
        school_token = self.client.get("/api/school-login").get_json()["csrf_token"]
        accepted = self.client.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(self.client.get("/portal").status_code, 200)

    def test_school_user_cannot_activate_or_reset_a_password(self) -> None:
        token = self.teacher()
        self.create_school(token, "SCH01", "North School")
        self.client.post("/api/portal/staff/entry", json={"csrf_token": token, "school_code": "SCH01"})
        self.client.post("/logout")
        school_token = self.client.get("/api/school-login").get_json()["csrf_token"]
        self.client.post(
            "/api/school-login",
            json={"csrf_token": school_token, "school_code": "SCH01", "password": "school-pass-1"},
        )
        school_csrf = self.client.get("/portal")
        self.assertEqual(school_csrf.status_code, 200)
        before = self.app.config["EDUNEXA_ACCOUNTS"].stored_password_hash_for_test("SCH01")
        token_value = school_token
        login = self.client.get("/api/school-login")
        if login.status_code == 200 and login.is_json:
            token_value = login.get_json().get("csrf_token", school_token)
        denied_reset = self.client.post(
            "/api/school-register/password",
            json={"csrf_token": token_value, "school_code": "SCH01", "password": "school-pass-9"},
        )
        self.assertEqual(denied_reset.status_code, 401)
        denied_entry = self.client.post(
            "/api/portal/staff/entry",
            json={"csrf_token": token_value, "school_code": "SCH01"},
        )
        self.assertEqual(denied_entry.status_code, 401)
        self.assertEqual(self.app.config["EDUNEXA_ACCOUNTS"].stored_password_hash_for_test("SCH01"), before)
        self.assertEqual(self.app.config["EDUNEXA_ACCOUNTS"].public_school("SCH01")["status"], "ACTIVE")

    def test_repeat_export_matches_and_backs_up_the_previous_workbook(self) -> None:
        token = self.teacher()
        self.create_school(token, "SCH01", "North School")
        first = hashlib.sha256(self.workbook.read_bytes()).hexdigest()
        again = self.client.post(
            "/api/school-register/export",
            json={"csrf_token": token, "reconcile": "no"},
        )
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.get_json()["backed_up"])
        self.assertEqual(hashlib.sha256(self.workbook.read_bytes()).hexdigest(), first)
        self.assertEqual(workbook_codes(self.workbook), ["SCH01"])
        self.assertGreaterEqual(len(list(self.backups.glob("*.xlsx"))), 1)

    def test_local_workbook_edits_stay_until_reconciliation(self) -> None:
        token = self.teacher()
        self.create_school(token, "SCH01", "North School")
        book = load_workbook(self.workbook)
        book.active["C2"] = "Edited City"
        book.save(self.workbook)
        book.close()
        held = self.client.post(
            "/api/school-register/export",
            json={"csrf_token": token, "reconcile": "no"},
        )
        self.assertEqual(held.status_code, 200)
        self.assertFalse(held.get_json()["replaced"])
        self.assertTrue(held.get_json()["backed_up"])
        kept = load_workbook(self.workbook, read_only=True, data_only=True)
        try:
            city = kept.active["C2"].value
        finally:
            kept.close()
        self.assertEqual(city, "Edited City")
        replaced = self.client.post(
            "/api/school-register/export",
            json={"csrf_token": token, "reconcile": "yes"},
        )
        self.assertTrue(replaced.get_json()["replaced"])
        restored = load_workbook(self.workbook, read_only=True, data_only=True)
        try:
            city = restored.active["C2"].value
        finally:
            restored.close()
        self.assertEqual(city, "Hisar")

    def test_register_page_shows_the_workbook_path_to_the_teacher_only(self) -> None:
        anonymous = self.client.get("/admin/school-register")
        self.assertEqual(anonymous.status_code, 401)
        token = self.teacher()
        self.create_school(token, "SCH01", "North School")
        page = self.client.get("/admin/school-register?q=north&status=DRAFT")
        html = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn("SCH01", html)
        self.assertIn(str(self.workbook), html)
        self.assertNotIn("school-pass-1", html)
        self.assertNotIn("pbkdf2", html)
