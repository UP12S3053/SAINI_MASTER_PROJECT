# -*- coding: utf-8 -*-
"""Regression tests for defects found in the P1 and A1.1 review."""
from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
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
from EDUNEXA_PLATFORM.paper import PaperStore  # noqa: E402

REAL_MARKER = Path(r"D:\EDUNEXA\06_CONFIG\RUNTIME\.edunexa_trial_started_utc")


class ReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self._marker_snapshot = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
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

    def tearDown(self) -> None:
        current = REAL_MARKER.read_bytes() if REAL_MARKER.exists() else None
        self.assertEqual(current, self._marker_snapshot)

    def _teacher(self):
        accepted = self.client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(accepted.status_code, 200)
        return self.client.get("/api/home").get_json()["csrf_token"]

    def _open_school(self, code: str = "SCH01") -> None:
        token = self._teacher()
        created = self.client.post(
            "/api/schools",
            json={
                "csrf_token": token,
                "school_name": "North Synthetic",
                "city": "Trial",
                "school_code": code,
                "password": "school-pass-1",
            },
        )
        self.assertEqual(created.status_code, 201)
        self.app.config["EDUNEXA_ACCOUNTS"].allow_entry_for_synthetic_test(code)
        self.client.post("/logout")

    def test_school_login_drops_the_teacher_session(self) -> None:
        self._open_school()
        self._teacher()
        self.assertEqual(self.client.get("/paper").status_code, 200)
        csrf = self.client.get("/api/school-login").get_json()["csrf_token"]
        signed = self.client.post(
            "/api/school-login",
            json={"csrf_token": csrf, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(signed.status_code, 200)
        self.assertEqual(self.client.get("/paper").status_code, 401)
        self.assertEqual(self.client.get("/api/home").status_code, 401)
        self.assertEqual(self.client.get("/portal").status_code, 200)

    def test_teacher_login_drops_the_school_session(self) -> None:
        self._open_school()
        school = self.app.test_client()
        csrf = school.get("/api/school-login").get_json()["csrf_token"]
        signed = school.post(
            "/api/school-login",
            json={"csrf_token": csrf, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(signed.status_code, 200)
        teacher = school.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(teacher.status_code, 200)
        self.assertEqual(school.get("/portal").status_code, 401)
        self.assertEqual(school.get("/paper").status_code, 200)

    def test_truthy_teacher_flag_is_not_a_session(self) -> None:
        with self.client.session_transaction() as current:
            current["edunexa_teacher"] = "true"
            current["edunexa_session_id"] = "forged"
        response = self.client.get("/paper")
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("Synthetic merit", response.get_data(as_text=True))

    def test_forged_cookie_does_not_open_a_session(self) -> None:
        self.client.set_cookie("session", "forged-session-value")
        response = self.client.get("/")
        self.assertIn(response.status_code, {400, 401})
        self.assertNotIn("Traceback", response.get_data(as_text=True))
        self.assertNotIn("System Modules", response.get_data(as_text=True))

    def test_health_and_logs_do_not_expose_paths_or_secrets(self) -> None:
        health = self.client.get("/health")
        body = health.get_json()
        text = health.get_data(as_text=True)
        self.assertNotIn("root", body)
        self.assertNotIn("question_image_root", body)
        self.assertNotIn(str(self.root), text)
        self.assertTrue(body["paths_configured"])
        with self.assertLogs("edunexa", level="INFO") as logs:
            self.client.post("/login", data={"password": "synthetic-pass"})
        recorded = " ".join(logs.output)
        self.assertNotIn("synthetic-pass", recorded)
        self.assertNotIn("synthetic-secret", recorded)

    def test_corrupt_marker_is_refused_without_echoing_its_contents(self) -> None:
        self.config.marker_path.parent.mkdir(parents=True)
        self.config.marker_path.write_text("CANARY-MARKER-SECRET", encoding="utf-8")
        response = self.client.post("/login", data={"password": "synthetic-pass"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json()["error"], "trial clock is unreadable")
        self.assertNotIn("CANARY-MARKER-SECRET", response.get_data(as_text=True))
        self.assertEqual(self.config.marker_path.read_text(encoding="utf-8"), "CANARY-MARKER-SECRET")

    def test_unexpected_method_is_json_and_has_no_traceback(self) -> None:
        response = self.client.put("/login")
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.get_json()["error"], "method not allowed")
        self.assertNotIn("Traceback", response.get_data(as_text=True))

    def test_session_cookie_is_httponly(self) -> None:
        response = self.client.post("/login", data={"password": "synthetic-pass"})
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Secure", cookie)

    def test_non_string_school_fields_are_rejected(self) -> None:
        token = self._teacher()
        response = self.client.post(
            "/api/schools",
            json={
                "csrf_token": token,
                "school_name": ["North", "Synthetic"],
                "city": "Trial",
                "school_code": "SCH01",
                "password": "school-pass-1",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"], "invalid payload")
        self.assertEqual(self.client.get("/api/schools").get_json()["schools"], [])

    def test_low_round_password_hash_cannot_authenticate(self) -> None:
        self._open_school()
        salt = bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", b"school-pass-1", salt, 1).hex()
        self.app.config["EDUNEXA_ACCOUNTS"].replace_stored_hash_for_test(
            "SCH01",
            "pbkdf2_sha256$1$" + salt.hex() + "$" + digest,
        )
        school = self.app.test_client()
        csrf = school.get("/api/school-login").get_json()["csrf_token"]
        response = school.post(
            "/api/school-login",
            json={"csrf_token": csrf, "school_code": "SCH01", "password": "school-pass-1"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(school.get("/portal").status_code, 401)

    def test_boolean_question_id_is_not_coerced(self) -> None:
        token = self._teacher()
        response = self.client.post(
            "/api/paper/drafts",
            json={
                "csrf_token": token,
                "school_code": "SCH01",
                "board": "1",
                "class_level": "III",
                "subject": "MATH",
                "question_ids": [True],
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("invalid", response.get_json()["error"])

    def test_concurrent_drafts_keep_distinct_ids(self) -> None:
        store = PaperStore()

        def create(number: int) -> int:
            draft = store.create_draft(
                f"owner-{number % 2}",
                school_code="SCH01",
                board="1",
                class_level="III",
                subject="MATH",
                question_ids=[{"id": 1, "marks": 1}],
            )
            return int(draft["id"])

        with ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(create, range(16)))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIsNone(store.get_draft("owner-0", ids[1]))

    def test_activation_helper_is_not_a_route(self) -> None:
        source = (PLATFORM / "accounts.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("allow_entry_for_synthetic_test"), 1)
        self.assertEqual(source.count("stored_password_hash_for_test"), 1)


if __name__ == "__main__":
    unittest.main()
